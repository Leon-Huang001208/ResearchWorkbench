import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { createAPI, legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import {
  MARKET_COCKPIT_VIEW,
  MARKET_HUB_VIEWS,
  resolveHubView,
} from '../../app/research_web/ui/market-hub.mjs';
import {
  STRATEGY_HUB_VIEWS,
  createStrategyHubAdapter,
  isStrategyHubRoute,
  resolveStrategyView,
} from '../../app/research_web/ui/strategy-hub.mjs';
import { renderModuleSidebar, secondaryEntries } from '../../app/research_web/ui/module-navigation.mjs';
import { cockpitMarketTab, marketTabs, simulationTabs } from '../../app/research_web/ui/navigation-catalog.mjs';
import { strategyWorkspaceModel } from '../../app/research_web/ui/shell-bridge.mjs';

const rootDir = path.resolve(new URL('../../', import.meta.url).pathname);
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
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

function createMinimalDom() {
  const listenersSymbol = Symbol('listeners');

  function matchSimpleSelector(el, selector) {
    if (!el || el.nodeType !== 1) return false;
    const sel = selector.trim();
    if (!sel) return false;
    if (sel === '*') return true;
    const parts = sel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|:[a-zA-Z0-9_-]+(?:\([^)]*\))?|[a-zA-Z0-9_-]+)/g);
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
      } else if (part === ':disabled') {
        if (!el.disabled) return false;
      } else if (part === ':not(:disabled)') {
        if (el.disabled) return false;
      } else if (part.startsWith(':not(')) {
        if (matchSimpleSelector(el, part.slice(5, -1))) return false;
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
        if (tokens.length === 1) return matchSimpleSelector(el, tokens[0]);
        let current = el;
        if (!matchSimpleSelector(current, tokens[tokens.length - 1])) return false;
        for (let i = tokens.length - 2; i >= 0; i -= 1) {
          let ancestor = current.parentNode;
          while (ancestor && !matchSimpleSelector(ancestor, tokens[i])) ancestor = ancestor.parentNode;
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
      this._propagationStopped = false;
    }
    preventDefault() { this.defaultPrevented = true; }
    stopPropagation() { this._propagationStopped = true; }
    stopImmediatePropagation() { this._propagationStopped = true; }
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
    get firstChild() { return this.childNodes[0] ?? null; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] ?? null; }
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
    get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
    get isConnected() {
      let curr = this;
      while (curr) {
        if (curr === this.ownerDocument || curr === this.ownerDocument?.documentElement) return true;
        curr = curr.parentNode;
      }
      return false;
    }
    contains(other) {
      let curr = other;
      while (curr) {
        if (curr === this) return true;
        curr = curr.parentNode;
      }
      return false;
    }
    appendChild(child) { return this.insertBefore(child, null); }
    insertBefore(child, referenceNode) {
      if (child.nodeType === 11) {
        for (const item of [...child.childNodes]) this.insertBefore(item, referenceNode);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      if (!referenceNode) this.childNodes.push(child);
      else {
        const idx = this.childNodes.indexOf(referenceNode);
        if (idx === -1) this.childNodes.push(child);
        else this.childNodes.splice(idx, 0, child);
      }
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx !== -1) {
        this.childNodes.splice(idx, 1);
        child.parentNode = null;
      }
      return child;
    }
    addEventListener(type, handler, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      if (!this[listenersSymbol].has(type)) this[listenersSymbol].set(type, []);
      const list = this[listenersSymbol].get(type);
      if (!list.some((item) => item.handler === handler && item.capture === capture)) {
        list.push({ handler, capture });
      }
    }
    removeEventListener(type, handler, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      const list = this[listenersSymbol].get(type);
      if (!list) return;
      const idx = list.findIndex((item) => item.handler === handler && item.capture === capture);
      if (idx !== -1) list.splice(idx, 1);
    }
    dispatchEvent(event) {
      event.target = this;
      const path = [];
      let curr = this;
      while (curr) {
        path.push(curr);
        curr = curr.parentNode;
      }
      for (let i = path.length - 1; i >= 1; i -= 1) {
        if (event._propagationStopped) break;
        const target = path[i];
        event.currentTarget = target;
        const handlers = target[listenersSymbol]?.get(event.type);
        if (handlers) {
          for (const { handler, capture } of [...handlers]) {
            if (!capture) continue;
            if (typeof handler === 'function') handler.call(target, event);
            else if (handler && typeof handler.handleEvent === 'function') handler.handleEvent(event);
          }
        }
      }
      if (!event._propagationStopped) {
        event.currentTarget = this;
        const selfHandlers = this[listenersSymbol]?.get(event.type);
        if (selfHandlers) {
          for (const { handler } of [...selfHandlers]) {
            if (typeof handler === 'function') handler.call(this, event);
            else if (handler && typeof handler.handleEvent === 'function') handler.handleEvent(event);
          }
        }
      }
      if (event.bubbles) {
        for (let i = 1; i < path.length; i += 1) {
          if (event._propagationStopped) break;
          const target = path[i];
          event.currentTarget = target;
          const handlers = target[listenersSymbol]?.get(event.type);
          if (handlers) {
            for (const { handler, capture } of [...handlers]) {
              if (capture) continue;
              if (typeof handler === 'function') handler.call(target, event);
              else if (handler && typeof handler.handleEvent === 'function') handler.handleEvent(event);
            }
          }
        }
      }
      return !event.defaultPrevented;
    }
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this._data;
      return this.childNodes.map((child) => child.textContent).join('');
    }
    set textContent(value) {
      if (this.nodeType === 3 || this.nodeType === 8) {
        this._data = String(value ?? '');
        return;
      }
      for (const child of [...this.childNodes]) this.removeChild(child);
      if (value !== undefined && value !== null && value !== '') {
        this.appendChild(this.ownerDocument.createTextNode(String(value)));
      }
    }
  }

  class DomText extends DomNode {
    constructor(data, ownerDocument) {
      super(3, '#text', ownerDocument);
      this._data = String(data ?? '');
    }
    get nodeValue() { return this._data; }
    set nodeValue(v) { this._data = String(v ?? ''); }
    get data() { return this._data; }
    set data(v) { this._data = String(v ?? ''); }
  }

  class DomComment extends DomNode {
    constructor(data, ownerDocument) {
      super(8, '#comment', ownerDocument);
      this._data = String(data ?? '');
    }
    get nodeValue() { return this._data; }
    set nodeValue(v) { this._data = String(v ?? ''); }
  }

  class DomElement extends DomNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase(), ownerDocument);
      this.tagName = tagName.toUpperCase();
      this.namespaceURI = 'http://www.w3.org/1999/xhtml';
      this._attrs = new Map();
      this._value = '';
      this._checked = false;
      this.style = { setProperty() {}, removeProperty() {} };
      this.dataset = new Proxy({}, {
        get: (_, prop) => this._attrs.get('data-' + String(prop).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase())),
        set: (_, prop, val) => {
          const attr = 'data-' + String(prop).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
          if (val === undefined) this._attrs.delete(attr);
          else this._attrs.set(attr, String(val));
          return true;
        },
      });
    }
    get id() { return this.getAttribute('id') || ''; }
    set id(v) { this.setAttribute('id', v); }
    get className() { return this.getAttribute('class') || ''; }
    set className(v) { this.setAttribute('class', v); }
    get htmlFor() { return this.getAttribute('for') || ''; }
    set htmlFor(v) { this.setAttribute('for', v); }
    get hidden() { return this.hasAttribute('hidden'); }
    set hidden(v) { if (v) this.setAttribute('hidden', ''); else this.removeAttribute('hidden'); }
    get disabled() { return this.hasAttribute('disabled'); }
    set disabled(v) { if (v) this.setAttribute('disabled', ''); else this.removeAttribute('disabled'); }
    get type() {
      if (this.hasAttribute('type')) return this.getAttribute('type');
      return this.tagName === 'BUTTON' ? 'submit' : 'text';
    }
    set type(v) { this.setAttribute('type', v); }
    get options() { return this.querySelectorAll('option'); }
    get selected() { return Boolean(this._selected); }
    set selected(v) { this._selected = Boolean(v); }
    get defaultSelected() { return this.hasAttribute('selected'); }
    set defaultSelected(v) { if (v) this.setAttribute('selected', ''); else this.removeAttribute('selected'); }
    get defaultValue() { return this.getAttribute('value') || ''; }
    set defaultValue(v) { this.setAttribute('value', v); }
    get value() {
      if (this.tagName === 'SELECT') {
        const opts = this.querySelectorAll('option');
        const selected = opts.find((o) => o._selected);
        return selected ? selected.getAttribute('value') ?? selected.textContent : this._value;
      }
      if (this.tagName === 'OPTION') {
        return this.hasAttribute('value') ? this.getAttribute('value') : this.textContent;
      }
      return this._value || this.getAttribute('value') || '';
    }
    set value(v) {
      this._value = String(v ?? '');
      if (this.tagName === 'SELECT') {
        for (const opt of this.querySelectorAll('option')) {
          opt._selected = (opt.getAttribute('value') ?? opt.textContent) === this._value;
        }
      }
    }
    get checked() { return Boolean(this._checked); }
    set checked(v) { this._checked = Boolean(v); }
    get defaultChecked() { return this.hasAttribute('checked'); }
    set defaultChecked(v) {
      if (v) this.setAttribute('checked', '');
      else this.removeAttribute('checked');
      this._checked = Boolean(v);
    }
    get open() { return this.hasAttribute('open'); }
    set open(v) { if (v) this.setAttribute('open', ''); else this.removeAttribute('open'); }
    get tabIndex() {
      const raw = this.getAttribute('tabindex');
      return raw === null ? -1 : Number(raw);
    }
    set tabIndex(v) { this.setAttribute('tabindex', String(v)); }
    get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = v; }
    setAttribute(name, value) {
      const key = String(name).toLowerCase();
      this._attrs.set(key, String(value ?? ''));
      if (key === 'value') this._value = String(value ?? '');
      if (key === 'checked') this._checked = true;
    }
    getAttribute(name) {
      const val = this._attrs.get(String(name).toLowerCase());
      return val === undefined ? null : val;
    }
    hasAttribute(name) { return this._attrs.has(String(name).toLowerCase()); }
    removeAttribute(name) {
      const key = String(name).toLowerCase();
      this._attrs.delete(key);
      if (key === 'checked') this._checked = false;
    }
    matches(selector) { return matchSelector(this, selector); }
    closest(selector) {
      let curr = this;
      while (curr && curr.nodeType === 1) {
        if (matchSelector(curr, selector)) return curr;
        curr = curr.parentNode;
      }
      return null;
    }
    querySelectorAll(selector) {
      const found = [];
      const walk = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (matchSelector(child, selector)) found.push(child);
            walk(child);
          }
        }
      };
      walk(this);
      return found;
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
    focus() { this.ownerDocument.activeElement = this; }
    blur() {
      if (this.ownerDocument.activeElement === this) this.ownerDocument.activeElement = this.ownerDocument.body;
    }
    showModal() { this.setAttribute('open', ''); }
    close() {
      if (!this.open) return;
      this.removeAttribute('open');
      this.dispatchEvent(new DomEvent('close', { bubbles: false }));
    }
    click() {
      if (this.disabled) return;
      if (this.tagName === 'INPUT' && (this.type === 'checkbox' || this.type === 'radio')) {
        if (this.type === 'checkbox') this._checked = !this._checked;
        else {
          const formScope = this.closest('fieldset') || this.ownerDocument.body;
          const groupName = this.getAttribute('name');
          for (const input of formScope.querySelectorAll('input')) {
            if (input.type === 'radio' && input.getAttribute('name') === groupName) {
              input._checked = input === this;
            }
          }
        }
      }
      this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true }));
    }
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
    createElement(tag) { return new DomElement(tag, this); }
    createElementNS(_ns, tag) { return new DomElement(tag, this); }
    createTextNode(data) { return new DomText(data, this); }
    createComment(data) { return new DomComment(data, this); }
    createDocumentFragment() { return new DomNode(11, '#document-fragment', this); }
    getElementById(id) { return this.documentElement.querySelector(`#${id}`); }
    querySelector(sel) { return this.documentElement.querySelector(sel); }
    querySelectorAll(sel) { return this.documentElement.querySelectorAll(sel); }
  }

  const document = new DomDocument();
  const windowObj = {
    document,
    navigator: { userAgent: 'node-dom-shim' },
    Node: DomNode,
    Element: DomElement,
    HTMLElement: DomElement,
    HTMLDialogElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLButtonElement: DomElement,
    HTMLIFrameElement: class HTMLIFrameElement extends DomElement {},
    Text: DomText,
    Comment: DomComment,
    Event: DomEvent,
    KeyboardEvent: DomEvent,
    MouseEvent: DomEvent,
    FocusEvent: DomEvent,
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    addEventListener() {},
    removeEventListener() {},
  };
  windowObj.window = windowObj;
  document.defaultView = windowObj;
  return { document, window: windowObj, DomEvent };
}

async function flushReact() {
  await new Promise((resolve) => setTimeout(resolve, 0));
  await new Promise((resolve) => setTimeout(resolve, 0));
}

test('core.mjs parses strategy routes/redirects and exposes all 15 pitCockpit* API methods with userAction guards', async () => {
  assert.deepEqual(parseRoute('#/market?view=cockpit'), {
    page: 'market',
    sessionId: null,
    marketView: 'cockpit',
    marketBoardId: null,
  });
  assert.equal(parseRoute('#/simulation').simulationView, 'macro');
  assert.equal(parseRoute('#/simulation/journal').simulationView, 'journal');
  assert.equal(parseRoute('#/simulation/etf').simulationView, 'etf');
  assert.equal(parseRoute('#/simulation/etf-legacy').simulationView, 'etf-legacy');
  assert.equal(parseRoute('#/simulation/etf-legacy').section, 'etf-paper');
  assert.equal(legacyRouteTarget('#/simulation'), '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/market?view=macro'), '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/market?view=cockpit'), '#/simulation/cockpit');
  assert.equal(legacyRouteTarget('#/workbench/etf-paper'), '#/simulation/etf-legacy');

  const calls = [];
  const api = createAPI({
    logger() {},
    fetcher: async (url, options) => {
      calls.push({ url, options });
      return { ok: true, status: 200, json: async () => ({ available: true }) };
    },
  });

  for (const methodName of [
    'pitCockpitOverview',
    'pitCockpitPatterns',
    'pitCockpitFactors',
    'pitCockpitIndustries',
    'pitCockpitVetoes',
    'pitCockpitVetoCheck',
    'pitCockpitEtfUniverse',
    'pitCockpitEtfBacktest',
    'pitCockpitJournal',
    'pitCockpitCreateJournal',
    'pitCockpitUpdateJournal',
    'pitCockpitDeleteJournal',
    'pitCockpitAlerts',
    'pitCockpitPushAlerts',
    'pitCockpitReportDraft',
  ]) {
    assert.equal(typeof api[methodName], 'function', `api.${methodName} must exist`);
  }

  await api.pitCockpitOverview('balanced');
  await api.pitCockpitPatterns({ status: 'GREEN', q: 'breakout' });
  await api.pitCockpitFactors({ category: 'quality', audit_status: 'passed', q: 'roe', sort_by: 'oos_cagr', limit: 25 });
  await api.pitCockpitIndustries({ sort_by: 'ret_5d', limit: 31 });
  await api.pitCockpitVetoes({ q: 'ST', reason: 'st_flag', limit: 50, offset: 10 });
  await api.pitCockpitVetoCheck('600519.SH');
  await api.pitCockpitEtfUniverse({ q: '510300', category: 'etf', limit: 100 });
  await api.pitCockpitEtfBacktest({ holdings: [{ symbol: '510300.SH', weight_pct: 60 }, { symbol: '511260.SH', weight_pct: 40 }], rebalance_freq: 'quarterly', benchmark: '000300.SH', fee_bps: 5 });
  await api.pitCockpitJournal({ symbol: '600519.SH', limit: 20 });
  await api.pitCockpitCreateJournal({ symbol: '600519', action: 'buy', trade_date: '2026-12-12' });
  await api.pitCockpitUpdateJournal('tdj_1', { stop_loss_price: 1450 });
  await api.pitCockpitDeleteJournal('tdj_1');
  await api.pitCockpitAlerts();
  await api.pitCockpitPushAlerts({ min_severity: 'warning', dry_run: true });
  await api.pitCockpitReportDraft({ profile: 'aggressive', include_macro: true, include_frameworks: true, include_journal: true });

  assert.equal(calls.length, 15);
  assert.equal(calls[0].url, '/api/research/pit-cockpit/overview?profile=balanced');
  assert.equal(calls[0].options.method, 'GET');

  assert.equal(calls[1].url, '/api/research/pit-cockpit/patterns?status=GREEN&q=breakout');

  assert.match(calls[2].url, /^\/api\/research\/pit-cockpit\/factors\?/);
  assert.match(calls[2].url, /category=quality/);
  assert.match(calls[2].url, /audit_status=passed/);
  assert.match(calls[2].url, /q=roe/);
  assert.match(calls[2].url, /sort_by=oos_cagr/);
  assert.match(calls[2].url, /limit=25/);

  assert.equal(calls[3].url, '/api/research/pit-cockpit/industries?sort_by=ret_5d&limit=31');
  assert.equal(calls[4].url, '/api/research/pit-cockpit/vetoes?q=ST&reason=st_flag&limit=50&offset=10');
  assert.equal(calls[5].url, '/api/research/pit-cockpit/veto-check?symbol=600519.SH');
  assert.equal(calls[6].url, '/api/research/pit-cockpit/etf-universe?q=510300&category=etf&limit=100');
  assert.equal(calls[7].url, '/api/research/pit-cockpit/etf-backtest');
  assert.equal(calls[7].options.method, 'POST');
  assert.equal(calls[8].url, '/api/research/pit-cockpit/journal?symbol=600519.SH&limit=20');

  assert.equal(calls[9].url, '/api/research/pit-cockpit/journal');
  assert.equal(calls[9].options.method, 'POST');
  assert.equal(calls[9].options.headers['X-Research-User-Action'], '?1');

  assert.equal(calls[10].url, '/api/research/pit-cockpit/journal/tdj_1');
  assert.equal(calls[10].options.method, 'PATCH');
  assert.equal(calls[10].options.headers['X-Research-User-Action'], '?1');

  assert.equal(calls[11].url, '/api/research/pit-cockpit/journal/tdj_1');
  assert.equal(calls[11].options.method, 'DELETE');
  assert.equal(calls[11].options.headers['X-Research-User-Action'], '?1');

  assert.equal(calls[12].url, '/api/research/pit-cockpit/alerts');
  assert.equal(calls[12].options.method, 'GET');

  assert.equal(calls[13].url, '/api/research/pit-cockpit/alerts/push');
  assert.equal(calls[13].options.method, 'POST');
  assert.equal(calls[13].options.headers['X-Research-User-Action'], '?1');

  assert.equal(calls[14].url, '/api/research/pit-cockpit/handoff/report-draft');
  assert.equal(calls[14].options.method, 'POST');
  assert.equal(calls[14].options.headers['X-Research-User-Action'], '?1');
});

test('navigation-catalog.mjs and module-navigation.mjs structure simulation into 5 seats and keep 3-item marketTabs intact', () => {
  assert.equal(marketTabs.length, 3);
  assert.deepEqual(cockpitMarketTab, ['cockpit', '框架与轮动', '#/simulation/cockpit']);
  assert.deepEqual(simulationTabs, [
    ['macro', '宏观与配置', '#/simulation/macro'],
    ['cockpit', '框架与轮动', '#/simulation/cockpit'],
    ['journal', '持仓与风控', '#/simulation/journal'],
    ['etf', 'ETF 组合模拟', '#/simulation/etf'],
    ['methods', '方法论', '#/simulation/methods'],
  ]);

  const regularEntries = secondaryEntries(parseRoute('#/market'));
  assert.equal(regularEntries.length, 3);
  assert.equal(regularEntries.some((x) => x.id === 'cockpit'), false);

  const cockpitRoute = parseRoute('#/simulation/cockpit');
  const cockpitEntries = secondaryEntries(cockpitRoute);
  assert.equal(cockpitEntries.length, 5);
  assert.deepEqual(
    cockpitEntries.filter((x) => x.active).map((x) => x.id),
    ['cockpit'],
  );
  const sidebarHtml = renderModuleSidebar({ route: cockpitRoute });
  assert.match(sidebarHtml, /href="#\/simulation\/cockpit" aria-current="page">框架与轮动<\/a>/);
});

test('strategy-hub.mjs and shell-bridge.mjs handle macro/cockpit/journal/etf loads, GS fallback, filters, veto check, backtest, and journal CRUD', async () => {
  assert.deepEqual(MARKET_COCKPIT_VIEW, {
    id: 'cockpit',
    label: '框架与轮动',
    href: '#/simulation/cockpit',
  });
  assert.equal(MARKET_HUB_VIEWS.length, 3);
  assert.equal(resolveHubView('cockpit'), 'dashboard');
  assert.equal(STRATEGY_HUB_VIEWS.length, 4);
  assert.equal(resolveStrategyView('cockpit'), 'cockpit');
  assert.equal(resolveStrategyView('journal'), 'journal');
  assert.equal(resolveStrategyView('etf'), 'etf');
  assert.equal(resolveStrategyView('unknown'), 'macro');
  assert.equal(isStrategyHubRoute(parseRoute('#/simulation/macro')), true);
  assert.equal(isStrategyHubRoute(parseRoute('#/simulation/cockpit')), true);
  assert.equal(isStrategyHubRoute(parseRoute('#/simulation/journal')), true);
  assert.equal(isStrategyHubRoute(parseRoute('#/simulation/etf')), true);
  assert.equal(isStrategyHubRoute(parseRoute('#/simulation/etf-legacy')), false);

  const apiLog = [];
  let journalEntries = [];
  const api = {
    async request(url, { body } = {}) {
      const m = String(url).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      const args = body?.arguments || {};
      apiLog.push(['tool', tool, args.view]);
      if (tool === 'get_quant_portfolios_signals' && args.view === 'style_latest') {
        throw new Error('gsdatabase_not_configured');
      }
      if (tool === 'get_quant_portfolios_signals' && args.view === 'industry_etf_latest') {
        return { data_success: true, rows: [{ etf_code: '512480.SH', industry: '半导体' }] };
      }
      if (tool === 'get_macro_allocation_signals') {
        return { data_success: true, rows: [{ date: '2026-12-21', stage: 6, total: 0.5, china_cds: 35.1 }] };
      }
      return { data_success: true, rows: [] };
    },
    async pitCockpitOverview(profile) {
      apiLog.push(['overview', profile]);
      return {
        available: true,
        profile,
        market_state: { regime_label: 'sideways_rotation', trend_score: 60 },
        allocation: { profile, asset_bar: { equity_pct: profile === 'balanced' ? 45 : 65, bond_pct: 20, gold_pct: 10, cash_pct: 5 } },
        veto_summary: { veto_count: 1, items: [] },
        decay_monitor: { summary: { frameworks_total: 1, frameworks_green: 1, frameworks_yellow: 0, frameworks_red: 0, patterns_total: 0, patterns_green: 0, patterns_yellow: 0, patterns_red: 0 }, frameworks: [] },
      };
    },
    async pitCockpitPatterns(filters) {
      apiLog.push(['patterns', filters]);
      return { available: true, total: 1, patterns: [{ pattern_id: 'pat_1', pattern_name: '均线突破', sample_count: 42, status: 'GREEN' }] };
    },
    async pitCockpitFactors(filters) {
      apiLog.push(['factors', filters]);
      return { available: true, total: 1, categories: ['quality'], factors: [{ factor_id: 'fac_roe', factor_name: 'ROE', category: 'quality', quant_audit_status: 'passed', oos_icir: 1.8 }] };
    },
    async pitCockpitIndustries(params) {
      apiLog.push(['industries', params]);
      return { available: true, total: 1, industries: [{ symbol: '801100.SI', name: '农林牧渔', trade_date: '2026-12-12', latest_close: 2500, ret_5d_pct: 1.2, ret_20d_pct: 3.4, ret_60d_pct: 6.5, max_dd_60d_pct: -4.1 }], alt_series: [], divergences: [] };
    },
    async pitCockpitVetoes(params) {
      apiLog.push(['vetoes', params]);
      return { available: true, total: 1, reason_counts: { st_flag: 1 }, items: [{ symbol: '600608.SH', name: 'ST沪科', reasons: ['ST退市警示'] }], journal_overlap_symbols: [] };
    },
    async pitCockpitVetoCheck(symbol) {
      apiLog.push(['veto_check', symbol]);
      return { available: true, symbol, is_vetoed: false, veto_reasons: [], latest_close: 1500 };
    },
    async pitCockpitEtfUniverse(params) {
      apiLog.push(['etf_universe', params]);
      return { available: true, total: 2, items: [{ symbol: '510300.SH', name: '沪深300ETF', return_tier: 'nav_tr' }, { symbol: '511260.SH', name: '十年国债ETF', return_tier: 'nav_tr' }] };
    },
    async pitCockpitEtfBacktest(payload) {
      apiLog.push(['etf_backtest', payload]);
      return { available: true, effective_start_date: '2021-01-04', effective_end_date: '2026-12-21', metrics: { cagr_pct: 6.8, sharpe: 0.92, max_drawdown_pct: -11.4 }, curve: [], annual_returns: [], holding_contributions: [], stress_windows: [] };
    },
    async pitCockpitJournal() {
      apiLog.push(['journal_list']);
      return { available: true, entries: [...journalEntries], stats: { total_decisions: journalEntries.length, open_count: journalEntries.length, closed_count: 0, discipline_violation_count: 0, veto_violation_count: 0, framework_red_violation_count: 0 } };
    },
    async pitCockpitCreateJournal(payload) {
      apiLog.push(['journal_create', payload]);
      const created = { entry_id: 'tdj_mock_1', ...payload, status: 'OPEN', discipline_clean: true, discipline_violations: [] };
      journalEntries = [created];
      return { created: true, entry: created };
    },
    async pitCockpitUpdateJournal(entryId, payload) {
      apiLog.push(['journal_update', entryId, payload]);
      journalEntries = journalEntries.map((item) => (item.entry_id === entryId ? { ...item, ...payload } : item));
      return { updated: true, entry: journalEntries[0] };
    },
    async pitCockpitDeleteJournal(entryId) {
      apiLog.push(['journal_delete', entryId]);
      journalEntries = journalEntries.filter((item) => item.entry_id !== entryId);
      return { deleted: true, entry_id: entryId };
    },
  };

  let renders = 0;
  let currentRoute = parseRoute('#/simulation/macro');
  const openedAssets = [];
  const navigated = [];
  const adapter = createStrategyHubAdapter({
    api,
    getState: () => ({ route: currentRoute }),
    render: () => { renders += 1; },
    onOpenAsset: (sym) => openedAssets.push(sym),
    onNavigate: (hash) => navigated.push(hash),
  });

  // 1. Macro seat load + silent GS fallback
  await adapter.activate(currentRoute);
  assert.equal(adapter.state.loaded.macro, true);
  assert.equal(adapter.state.overview.profile, 'aggressive');
  assert.equal(adapter.state.macroSixCycle.length, 1);
  assert.deepEqual(adapter.state.gsStyleRotation, []);
  assert.equal(adapter.state.error, '', 'unconfigured gs_rotation must fall back silently');
  assert.ok(renders >= 1);

  // 2. Cockpit seat load (factors default to audit_status='passed')
  currentRoute = parseRoute('#/simulation/cockpit');
  await adapter.activate(currentRoute);
  assert.equal(adapter.state.loaded.cockpit, true);
  assert.equal(adapter.state.factorAudit, 'passed');
  assert.equal(adapter.state.patterns.patterns.length, 1);
  assert.equal(adapter.state.vetoes.total, 1);
  assert.equal(adapter.state.gsIndustryEtfRotation.length, 1);

  await adapter.setProfile('balanced');
  assert.equal(adapter.state.profile, 'balanced');
  assert.equal(adapter.state.overview.profile, 'balanced');

  await adapter.filterFactors({ category: 'quality', q: 'roe', sort_by: 'factor_id' });
  assert.equal(adapter.state.factorCategory, 'quality');
  assert.equal(adapter.state.factorQuery, 'roe');

  await adapter.sortIndustries('ret_5d');
  assert.equal(adapter.state.industrySort, 'ret_5d');

  await adapter.filterVetoes({ q: 'ST', reason: 'st_flag', offset: 20 });
  assert.equal(adapter.state.vetoQuery, 'ST');
  assert.equal(adapter.state.vetoReason, 'st_flag');
  assert.equal(adapter.state.vetoOffset, 20);

  // 3. Journal seat load + vetoCheck + CRUD
  currentRoute = parseRoute('#/simulation/journal');
  await adapter.activate(currentRoute);
  assert.equal(adapter.state.loaded.journal, true);

  const vc = await adapter.vetoCheck('600519.SH');
  assert.equal(vc.is_vetoed, false);

  await adapter.createJournal({ symbol: '600519', action: 'buy', trade_date: '2026-12-12', stop_loss_price: 1450 });
  assert.equal(adapter.state.journal.entries.length, 1);

  await adapter.updateJournal('tdj_mock_1', { stop_loss_price: 1480 });
  assert.equal(adapter.state.journal.entries[0].stop_loss_price, 1480);

  await adapter.deleteJournal('tdj_mock_1');
  assert.equal(adapter.state.journal.entries.length, 0);

  const macroSlots = strategyWorkspaceModel({ route: parseRoute('#/simulation/macro'), strategyHub: adapter });
  assert.ok(macroSlots.strategyMacro);
  assert.equal(macroSlots.strategyFrameworks, null);
  assert.equal(macroSlots.strategyJournal, null);
  assert.equal(macroSlots.strategyEtf, null);
  macroSlots.strategyMacro.onOpenAsset('600519.SH');
  assert.deepEqual(openedAssets, ['600519.SH']);

  // Macro -> ETF Simulation handoff
  macroSlots.strategyMacro.onSendToEtfSim({
    name: 'PIT 当前配置',
    holdings: [{ symbol: '510300.SH', weight_pct: 60 }, { symbol: '511260.SH', weight_pct: 40 }],
  });
  assert.deepEqual(navigated, ['#/simulation/etf']);
  assert.equal(adapter.state.etfInitialDraft.name, 'PIT 当前配置');

  // 4. ETF Simulation seat load + backtest
  currentRoute = parseRoute('#/simulation/etf');
  await adapter.activate(currentRoute);
  assert.equal(adapter.state.loaded.etf, true);
  assert.equal(adapter.state.etfUniverse.total, 2);

  const etfSlots = strategyWorkspaceModel({ route: currentRoute, strategyHub: adapter });
  assert.ok(etfSlots.strategyEtf);
  assert.equal(etfSlots.strategyEtf.initialDraft.name, 'PIT 当前配置');
  const btRes = await etfSlots.strategyEtf.onRunBacktest({
    holdings: [{ symbol: '510300.SH', weight_pct: 60 }, { symbol: '511260.SH', weight_pct: 40 }],
    rebalance_freq: 'quarterly',
    benchmark: '000300.SH',
    fee_bps: 5,
  });
  assert.equal(btRes.metrics.cagr_pct, 6.8);
  assert.equal(adapter.state.etfResult.metrics.sharpe, 0.92);

  const fwSlots = strategyWorkspaceModel({ route: parseRoute('#/simulation/cockpit'), strategyHub: adapter });
  assert.equal(fwSlots.strategyMacro, null);
  assert.ok(fwSlots.strategyFrameworks);
  assert.equal(typeof fwSlots.strategyFrameworks.onFilterVetoes, 'function');

  const journalSlots = strategyWorkspaceModel({ route: parseRoute('#/simulation/journal'), strategyHub: adapter });
  assert.ok(journalSlots.strategyJournal);
  assert.equal(typeof journalSlots.strategyJournal.onVetoCheck, 'function');
  adapter.cancel();
});

test('Settings legacy archive includes retired strategy & intel entries and Intel/MarketWorkspace decouple legacy links/cards', () => {
  const settingsTsx = readText('app/research_web/ui_frontend/src/SettingsWorkbench.tsx');
  assert.ok(settingsTsx.includes('旧版策略与实验研究'));
  assert.ok(settingsTsx.includes("href: '#/simulation/etf-legacy'"));
  assert.ok(settingsTsx.includes("href: '#/simulation/strategies'"));
  assert.ok(settingsTsx.includes("href: '#/simulation/events'"));
  assert.ok(settingsTsx.includes("href: '#/simulation/scores'"));
  assert.ok(settingsTsx.includes('旧版情报与热点研究'));
  assert.ok(settingsTsx.includes("href: '#/intel/hot'"));
  assert.ok(settingsTsx.includes("href: '#/intel/signals'"));

  const intelTsx = [
    'app/research_web/ui_frontend/src/IntelWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelNewsWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelResearchWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelCalendarWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelLegacyViews.tsx',
  ]
    .map((rel) => readText(rel))
    .join('\n');
  assert.equal(intelTsx.includes('#/simulation/events'), false, 'Intel workspaces must remove obsolete #/simulation/events link');

  const marketTsx = readText('app/research_web/ui_frontend/src/MarketWorkspace.tsx');
  assert.equal(marketTsx.includes('SixCycleCard'), false, 'MarketWorkspace must decouple SixCycleCard');
  assert.equal(marketTsx.includes('ImpliedCycleCard'), false, 'MarketWorkspace must decouple ImpliedCycleCard');
  assert.equal(marketTsx.includes('GoldTimingCard'), false, 'MarketWorkspace must decouple GoldTimingCard');
  assert.equal(marketTsx.includes('MultiAssetWeightsCard'), false, 'MarketWorkspace must decouple MultiAssetWeightsCard');
  assert.equal(marketTsx.includes('PitCockpitWorkspace'), false, 'MarketWorkspace must decouple PitCockpitWorkspace');
  assert.ok(marketTsx.includes('#/simulation/macro'), 'MarketWorkspace dashboard tape must keep deep link to #/simulation/macro');
});

test('pit-cockpit.css and PitCockpitWorkspace.tsx enforce design tokens, zero status dots, and safety rules', () => {
  const cssRaw = readText('app/research_web/ui_frontend/src/styles/pit-cockpit.css');
  const css = cssRaw.replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)].map((m) => Number(m[1])).filter((v) => v > 3);
  assert.deepEqual(barePx, [], `pit-cockpit.css has bare px > 3: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `pit-cockpit.css has bare #hex colors: ${bareHex.join(', ')}`);
  assert.match(css, /font-variant-numeric:\s*tabular-nums/);

  const tsx = readText('app/research_web/ui_frontend/src/PitCockpitWorkspace.tsx');
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false);
  assert.equal(tsx.includes('LegacyMarkup'), false);
  assert.equal(/tiny-dot|status-dot|pulse-dot/.test(tsx), false, 'PitCockpitWorkspace must never render status dots');
  assert.ok(tsx.includes('data-tooltip'), 'PitCockpitWorkspace must use data-tooltip for truncated hints');
  assert.ok(tsx.includes("'--'") || tsx.includes('"--"'), 'PitCockpitWorkspace must render -- for nulls');
});

test('shell-dist PitCockpitWorkspace renders missing-lake state, all 4 panels, zero status dots, and CRUD actions', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const dom = createMinimalDom();
  const prevGlobals = {};
  for (const key of [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'KeyboardEvent', 'MouseEvent', 'FocusEvent',
    'requestAnimationFrame', 'cancelAnimationFrame',
  ]) {
    prevGlobals[key] = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value: dom.window[key] });
  }

  const container = dom.document.createElement('div');
  dom.document.body.appendChild(container);
  const shell = await import(pathToFileURL(shellDistEntry).href);
  assert.equal(typeof shell.PitCockpitWorkspace, 'function');

  let handle = null;
  try {
    handle = shell.mountResearchShell(container, { marker: 'cockpit-test' });
    await flushReact();

    // 1. Missing-lake graceful degradation
    handle.render({
      children: h(shell.PitCockpitWorkspace, {
        overview: { available: false, reason: 'pit_lake_not_found' },
        profile: 'aggressive',
      }),
    });
    await flushReact();
    assert.match(container.textContent, /尚未检测到本地 PIT 投研数据湖/);
    assert.match(container.textContent, /pit_lake_not_found/);

    // 2. Populated 4-panel workspace + CRUD interactions
    const calls = { profile: [], create: [], update: [], del: [] };
    handle.render({
      children: h(shell.PitCockpitWorkspace, {
        profile: 'aggressive',
        overview: {
          available: true,
          market_state: {
            as_of_date: '2026-12-12',
            regime_label: 'sideways_rotation',
            trend_score: 61.5,
            fan_rotation_speed: 74.2,
            bubble_temp_score: null,
            growth_vs_value_20d: 3.45,
          },
          allocation: {
            profile: 'aggressive',
            regime_headline: '震荡轮动控回撤',
            asset_bar: { equity_pct: 65, bond_pct: 19.2, gold_pct: 8.8, cash_pct: 7.0, risk_multiplier: 1.0 },
            active_frameworks: [],
            dormant_frameworks: [],
          },
          veto_summary: {
            trade_date: '2026-12-12',
            veto_count: 1,
            items: [{ symbol: '600608.SH', name: 'ST沪科', trade_date: '2026-12-12', reasons: ['ST退市警示'] }],
          },
          decay_monitor: {
            summary: {
              frameworks_total: 3, frameworks_green: 1, frameworks_yellow: 1, frameworks_red: 1,
              patterns_total: 3, patterns_green: 1, patterns_yellow: 1, patterns_red: 1,
            },
            frameworks: [
              {
                framework_id: 'fw_green',
                name: '质量护城河',
                school: '价值学派',
                as_of_date: '2026-12-12',
                status: 'GREEN_HEALTHY',
                recommended_weight_multiplier: 1.0,
                action: '绿灯健康',
                quant_audit_pass: true,
                oos_cagr_pct: 18.5,
                oos_sharpe: 1.25,
                oos_max_dd_pct: -9.0,
                with_kill_switch: { cagr_pct: 18.5, sharpe: 1.25, max_dd_pct: -9.0, calmar: 2.06 },
                always_invested: { cagr_pct: 13.1, sharpe: 0.82, max_dd_pct: -22.4 },
                dd_reduction_pct: 13.4,
              },
              {
                framework_id: 'fw_yellow',
                name: 'AI 趋势',
                school: '动量学派',
                as_of_date: '2026-12-12',
                status: 'YELLOW_DECAY_WATCH',
                recommended_weight_multiplier: 0.5,
                action: '降权观察',
                quant_audit_pass: true,
                oos_cagr_pct: 4.2,
                oos_sharpe: 0.28,
                oos_max_dd_pct: -13.5,
              },
              {
                framework_id: 'fw_red',
                name: '深度反转',
                school: '烟蒂学派',
                as_of_date: '2026-12-12',
                status: 'RED_SUSPEND',
                recommended_weight_multiplier: 0.0,
                action: '红灯停用',
                quant_audit_pass: false,
                oos_cagr_pct: -7.5,
                oos_sharpe: 0.05,
                oos_max_dd_pct: -24.0,
              },
            ],
            patterns_summary: { total: 3, green: 1, yellow: 1, red: 1 },
          },
          intake_summary: { receipt_available: true, as_of_date: '2026-12-12', status: 'ok', chart_specs_count: 2 },
        },
        factors: {
          available: true,
          total: 1,
          categories: ['quality'],
          factors: [
            {
              factor_id: 'fac_roe_ttm',
              factor_name: 'ROE(TTM)质量',
              category: 'quality',
              formula_desc: 'net_profit_ttm / avg_equity',
              oos_ic: 0.042,
              oos_rank_ic: 0.051,
              oos_icir: 1.84,
              oos_cagr_pct: 16.8,
              oos_max_dd_pct: -11.2,
              quant_audit_status: 'passed',
            },
          ],
        },
        industries: {
          available: true,
          as_of_date: '2026-12-12',
          total: 1,
          industries: [
            {
              symbol: '801770.SI',
              name: '通信',
              trade_date: '2026-12-12',
              latest_close: 3120.5,
              ret_5d_pct: 2.1,
              ret_20d_pct: 6.4,
              ret_60d_pct: 14.8,
              max_dd_60d_pct: -5.2,
            },
          ],
          alt_series: [{ series_id: 'ALT_1', domain_tag: '通信', business_date: '2026-12-12', value: 91.4, unit: '%' }],
        },
        journal: {
          available: true,
          entries: [
            {
              entry_id: 'tdj_1',
              symbol: '600519.SH',
              name: '贵州茅台',
              action: 'buy',
              trade_date: '2026-12-10',
              framework_id: 'fw_green',
              stop_loss_price: 1450.0,
              planned_price: 1500.0,
              fill_price: 1502.0,
              slippage_bps: 13.3,
              latest_close: 1560.0,
              distance_to_stop_pct: 7.05,
              status: 'OPEN',
              subsequent_ret_5d_pct: null,
              subsequent_ret_20d_pct: null,
              discipline_violations: [],
              discipline_clean: true,
              veto_triggered_at_entry: false,
              notes: '核心资产',
              created_at: '2026-12-10T09:30:00Z',
            },
          ],
          stats: {
            total_decisions: 1,
            open_count: 1,
            closed_count: 0,
            avg_slippage_bps: 13.3,
            logic_accuracy_pct: null,
            avg_closed_pnl_pct: null,
            discipline_violation_count: 0,
            veto_violation_count: 0,
            framework_red_violation_count: 0,
          },
        },
        onProfileChange: (next) => calls.profile.push(next),
        onCreateJournal: (payload) => calls.create.push(payload),
        onUpdateJournal: (id, payload) => calls.update.push([id, payload]),
        onDeleteJournal: (id) => calls.del.push(id),
      }),
    });
    await flushReact();

    const text = container.textContent;
    assert.match(text, /1\. 市场土壤 & 周度配置/);
    assert.match(text, /2\. 动态常胜框架 & 衰减监控/);
    assert.match(text, /3A\. 量化因子货架/);
    assert.match(text, /3B\. 申万 31 行业周期矩阵/);
    assert.match(text, /4\. 个人持仓与盘中止损账本/);
    assert.match(text, /GREEN_HEALTHY/);
    assert.match(text, /YELLOW_DECAY_WATCH/);
    assert.match(text, /RED_SUSPEND/);
    assert.match(text, /ROE\(TTM\)质量/);
    assert.match(text, /通信/);
    assert.match(text, /贵州茅台/);
    assert.ok(text.includes('--'), 'Null metrics like bubble_temp_score/5D return must display --');

    // Enforce zero status dots in DOM
    assert.equal(container.querySelectorAll('.tiny-dot, .status-dot, .pulse-dot').length, 0);
    // Enforce data-tooltip and tabular-nums numeric spans
    assert.ok(container.querySelectorAll('[data-tooltip]').length >= 3);
    assert.ok(container.querySelectorAll('.rwb-cockpit-num').length >= 10);

    // Switch SegmentedControl to balanced
    const radios = container.querySelectorAll('input[type="radio"]');
    const balancedRadio = radios.find((r) => r.getAttribute('value') === 'balanced');
    assert.ok(balancedRadio);
    balancedRadio.click();
    await flushReact();
    assert.deepEqual(calls.profile, ['balanced']);

    // Open inline editor and click delete on journal row
    const buttons = container.querySelectorAll('button');
    const editBtn = buttons.find((b) => b.textContent.includes('调止损/平仓'));
    assert.ok(editBtn);
    editBtn.click();
    await flushReact();
    const saveStopBtn = container.querySelectorAll('button').find((b) => b.textContent.includes('保存止损'));
    assert.ok(saveStopBtn);
    saveStopBtn.click();
    await flushReact();
    assert.equal(calls.update.length, 1);
    assert.equal(calls.update[0][0], 'tdj_1');

    const delBtn = container.querySelectorAll('button').find((b) => b.textContent === '删除');
    assert.ok(delBtn);
    delBtn.click();
    await flushReact();
    assert.deepEqual(calls.del, [], 'first delete click must only reveal inline confirmation');

    const confirmDelBtn = container.querySelectorAll('button').find((b) => b.textContent === '确认删除');
    assert.ok(confirmDelBtn);
    confirmDelBtn.click();
    await flushReact();
    assert.deepEqual(calls.del, ['tdj_1']);
  } finally {
    handle?.dispose();
    for (const [key, desc] of Object.entries(prevGlobals)) {
      if (desc) Object.defineProperty(globalThis, key, desc);
      else delete globalThis[key];
    }
  }
});

test('strategy-hub setProfile ignores stale out-of-order responses when switching profiles rapidly', async () => {
  let resolveBalanced;
  let resolveAggressive;
  let initial = true;
  const api = {
    async request() { return { data_success: true, rows: [] }; },
    pitCockpitOverview(profile) {
      if (initial) {
        initial = false;
        return Promise.resolve({ available: true, profile });
      }
      if (profile === 'balanced') {
        return new Promise((resolve) => {
          resolveBalanced = () => resolve({ available: true, profile: 'balanced' });
        });
      }
      if (profile === 'aggressive') {
        return new Promise((resolve) => {
          resolveAggressive = () => resolve({ available: true, profile: 'aggressive' });
        });
      }
      return Promise.resolve({ available: true, profile });
    },
    pitCockpitPatterns: async () => ({ available: true, total: 0, patterns: [] }),
    pitCockpitFactors: async () => ({ available: true, total: 0, categories: [], factors: [] }),
    pitCockpitIndustries: async () => ({ available: true, total: 0, industries: [], alt_series: [] }),
    pitCockpitVetoes: async () => ({ available: true, total: 0, reason_counts: {}, items: [], journal_overlap_symbols: [] }),
    pitCockpitJournal: async () => ({ available: true, entries: [], stats: {} }),
  };

  const adapter = createStrategyHubAdapter({
    api,
    getState: () => ({ route: { page: 'simulation', simulationView: 'cockpit' } }),
    render() {},
  });

  await adapter.activate({ simulationView: 'cockpit' });
  const pBalanced = adapter.setProfile('balanced');
  const pAggressive = adapter.setProfile('aggressive');
  resolveAggressive();
  await pAggressive;
  resolveBalanced();
  await pBalanced;

  assert.equal(adapter.state.profile, 'aggressive');
  assert.equal(adapter.state.overview.profile, 'aggressive');
  adapter.cancel();
});

test('StrategyEtfSimWorkspace DOM contract renders stress portfolio_max_dd_pct, formatted warnings, adj_qfq tier, and unavailable banner', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const dom = createMinimalDom();
  const prevGlobals = {};
  for (const key of [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'KeyboardEvent', 'MouseEvent', 'FocusEvent',
    'requestAnimationFrame', 'cancelAnimationFrame',
  ]) {
    prevGlobals[key] = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value: dom.window[key] });
  }

  const container = dom.document.createElement('div');
  dom.document.body.appendChild(container);
  const shell = await import(pathToFileURL(shellDistEntry).href);
  assert.equal(typeof shell.StrategyEtfSimWorkspace, 'function');

  let handle = null;
  try {
    handle = shell.mountResearchShell(container, { marker: 'strategy-etf-test' });
    await flushReact();
    const runs = [];

    const universe = {
      available: true,
      as_of_date: '2026-12-21',
      total: 1755,
      items: [
        { symbol: '510300.SH', name: '沪深300ETF', category: 'core', earliest_date: '2012-05-28', return_tier: 'nav_tr', has_nav_tr: true, warnings: [] },
        { symbol: '511260.SH', name: '十年国债ETF', category: 'bond', earliest_date: '2017-08-24', return_tier: 'adj_qfq', has_nav_tr: true, warnings: [] },
        { symbol: '513100.SH', name: '纳指ETF', category: 'overseas', earliest_date: '2013-05-15', return_tier: 'raw_close', has_nav_tr: false, warnings: ['unadjusted_raw_price_only'] },
        { symbol: 'CASH_CN', name: '现金货币（中债1Y收益）', category: 'cash', earliest_date: '2015-01-04', return_tier: 'cash_1y', has_nav_tr: true, warnings: [] },
      ],
    };

    const result = {
      available: true,
      effective_start_date: '2017-08-24',
      effective_end_date: '2026-12-18',
      trading_days: 2261,
      limiting_symbol: '511260.SH',
      missing_dates_dropped: 3,
      rebalance_freq: 'quarterly',
      benchmark: '60_40_CN',
      fee_bps: 5,
      data_warnings: [
        '513100.SH:unadjusted_raw_price_only',
        'window_clamped_to_inception:511260.SH@2017-08-24',
        'benchmark_60_40_fallback_to_000300',
      ],
      metrics: {
        total_return_pct: 61.55,
        cagr_pct: 5.28,
        annualized_vol_pct: 7.51,
        sharpe: 0.75,
        calmar: 0.41,
        max_drawdown_pct: -13.02,
        max_dd_peak_date: '2026-01-29',
        max_dd_trough_date: '2026-11-25',
        max_dd_recovery_days: null,
        benchmark_total_return_pct: 6.86,
        benchmark_cagr_pct: 0.71,
        benchmark_max_drawdown_pct: -45.6,
        excess_return_pct: 54.69,
        total_turnover_pct: 81.05,
        total_fee_drag_pct: 0.08,
      },
      curve: [
        { date: '2017-08-24', portfolio_nav: 1.0, benchmark_nav: 1.0, drawdown_pct: 0.0 },
        { date: '2026-12-18', portfolio_nav: 1.6155, benchmark_nav: 1.0686, drawdown_pct: -4.2 },
      ],
      annual_returns: [
        { year: '2025', portfolio_pct: 8.4, benchmark_pct: 4.1, excess_pct: 4.3 },
      ],
      holding_contributions: [
        { symbol: '510300.SH', name: '沪深300ETF', weight_pct: 50, total_return_pct: 25.0, contribution_pct: 12.5, return_tier: 'nav_tr', warnings: [] },
        { symbol: '511260.SH', name: '十年国债ETF', weight_pct: 50, total_return_pct: 18.0, contribution_pct: 9.0, return_tier: 'adj_qfq', warnings: [] },
      ],
      stress_windows: [
        { window_id: '2015_crash', label: '2015 股灾去杠杆', start_date: '2015-06-12', end_date: '2016-01-28', status: 'unavailable_before_inception', limiting_symbol: '511260.SH', portfolio_return_pct: null, portfolio_max_dd_pct: null, benchmark_return_pct: null, excess_return_pct: null },
        { window_id: '2018_bear', label: '2018 贸易战与去杠杆熊市', start_date: '2018-01-24', end_date: '2019-01-03', status: 'evaluated', limiting_symbol: null, portfolio_return_pct: -8.61, portfolio_max_dd_pct: -9.79, benchmark_return_pct: -32.46, excess_return_pct: 23.85 },
        { window_id: '2020_covid', label: '2020 疫情流动性冲击', start_date: '2020-01-20', end_date: '2020-03-23', status: 'outside_selected_lookback', limiting_symbol: null, portfolio_return_pct: null, portfolio_max_dd_pct: null, benchmark_return_pct: null, excess_return_pct: null },
      ],
    };

    handle.render({
      children: h(shell.StrategyEtfSimWorkspace, {
        loading: false,
        running: false,
        error: '',
        universe,
        result,
        onRunBacktest: (payload) => { runs.push(payload); },
      }),
    });
    await flushReact();

    const text = container.textContent;
    assert.match(text, /ETF 组合模拟/);
    assert.match(text, /1755/);
    assert.match(text, /复权总回报/);
    assert.match(text, /-9\.79%/, 'stress window portfolio_max_dd_pct must render');
    assert.match(text, /早于起始日（受限于 511260\.SH）/);
    assert.match(text, /超出当前回测窗口/);
    assert.match(text, /513100\.SH：仅使用原始未复权收盘价/);
    assert.match(text, /回测起点受限于 511260\.SH 上市日（已对齐至 2017-08-24）/);
    assert.match(text, /股债 60\/40 基准数据不足，已回退为沪深300/);
    assert.equal(container.querySelectorAll('.tiny-dot, .status-dot, .pulse-dot').length, 0);

    // Click run button and verify strict payload shape
    const runBtn = container.querySelector('[data-etf-sim-run]');
    assert.ok(runBtn);
    runBtn.click();
    await flushReact();
    assert.equal(runs.length, 1);
    assert.equal(runs[0].lookback, '5Y');
    assert.equal(runs[0].rebalance_freq, 'quarterly');
    assert.equal(runs[0].benchmark, '000300.SH');
    assert.equal(runs[0].fee_bps, 5);

    // Render available=false backtest response and verify explicit warning banner
    handle.render({
      children: h(shell.StrategyEtfSimWorkspace, {
        loading: false,
        running: false,
        error: '',
        universe,
        result: {
          available: false,
          reason: 'insufficient_holding_data',
          missing_symbols: ['599999.SH'],
          data_warnings: ['599999.SH:missing_bars'],
        },
      }),
    });
    await flushReact();
    assert.match(container.textContent, /本次组合回测未能生成结果/);
    assert.match(container.textContent, /599999\.SH：缺少历史日线数据/);
  } finally {
    handle?.dispose();
    for (const [key, desc] of Object.entries(prevGlobals)) {
      if (desc) Object.defineProperty(globalThis, key, desc);
      else delete globalThis[key];
    }
  }
});

test('strategy-workspace.css and Phase 3 Strategy TSX enforce zero bare px > 3, zero bare #hex, zero status dots', () => {
  const cssRaw = readText('app/research_web/ui_frontend/src/styles/strategy-workspace.css');
  const css = cssRaw.replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(?<![-\w.#])(\d+(?:\.\d+)?)px\b/g)].map((m) => Number(m[1])).filter((v) => v > 3);
  assert.deepEqual(barePx, [], `strategy-workspace.css has bare px > 3: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `strategy-workspace.css has bare #hex colors: ${bareHex.join(', ')}`);

  for (const rel of [
    'app/research_web/ui_frontend/src/StrategyEtfSimWorkspace.tsx',
    'app/research_web/ui_frontend/src/StrategyMacroWorkspace.tsx',
    'app/research_web/ui_frontend/src/StrategyJournalWorkspace.tsx',
  ]) {
    const tsx = readText(rel);
    assert.equal(tsx.includes('dangerouslySetInnerHTML'), false, `${rel} must not use dangerouslySetInnerHTML`);
    assert.equal(/tiny-dot|status-dot|pulse-dot/.test(tsx), false, `${rel} must never render status dots`);
  }
});

test('strategy-hub Phase 3 wires alerts silent fallback, pushAlerts, and createReportDraft -> localStorage + #/reports', async () => {
  const store = new Map();
  const prevLocalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    writable: true,
    value: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => { store.set(k, String(v)); },
      removeItem: (k) => { store.delete(k); },
    },
  });

  try {
    const apiLog = [];
    let alertsShouldFail = true;
    const api = {
      async request() { return { data_success: true, rows: [] }; },
      async pitCockpitOverview(profile) { return { available: true, profile }; },
      async pitCockpitJournal() { return { available: true, entries: [], stats: {} }; },
      async pitCockpitEtfUniverse() { return { available: true, total: 2, items: [] }; },
      async pitCockpitAlerts() {
        apiLog.push(['alerts']);
        if (alertsShouldFail) throw new Error('alerts_endpoint_unavailable');
        return {
          available: true,
          generated_at: '2026-12-22T01:00:00Z',
          as_of_date: '2026-12-21',
          counts: { critical: 1, warning: 1, info: 0, total: 2 },
          alerts: [
            { id: 'a1', kind: 'stop_loss_breach', severity: 'critical', title: '贵州茅台跌破止损线', detail: '跌破 1450', symbol: '600519.SH', trade_date: '2026-12-21', action_href: '#/simulation/journal' },
            { id: 'a2', kind: 'regime_shift_alert', severity: 'warning', title: '市场土壤切换', detail: '震荡轮动 -> 主升浪', symbol: null, trade_date: '2026-12-21', action_href: '#/simulation/macro' },
          ],
          channels: [{ id: 'ch_feishu', name: '投研飞书群', kind: 'feishu', enabled: true }],
        };
      },
      async pitCockpitPushAlerts(body) {
        apiLog.push(['push_alerts', body]);
        return { pushed: false, dry_run: Boolean(body.dry_run), alert_count: 2, title: '风控预警简报', markdown: '### 风控预警\n- 600519.SH 跌破止损', channel_id: body.channel_id || null };
      },
      async pitCockpitReportDraft(body) {
        apiLog.push(['report_draft', body]);
        return {
          draft_id: 'draft_strat_1',
          source: 'strategy_workbench',
          title: '2026W51 策略配置周报草稿',
          generated_at: '2026-12-22T02:00:00Z',
          as_of_date: '2026-12-21',
          summary: 'PIT 进攻配置 65% 权益预算',
          sections: [{ id: 'macro', heading: '一、宏观土壤', markdown: '主升浪' }],
          markdown: '# 2026W51 策略配置周报草稿\n\n## 一、宏观土壤\n主升浪',
        };
      },
    };

    const navigated = [];
    const adapter = createStrategyHubAdapter({
      api,
      getState: () => ({ route: parseRoute('#/simulation/macro') }),
      render() {},
      onNavigate: (hash) => navigated.push(hash),
    });

    // Silent fallback when alerts fails during macro load
    await adapter.activate(parseRoute('#/simulation/macro'));
    assert.equal(adapter.state.error, '', 'alerts failure must fall back silently');
    assert.equal(adapter.state.alerts, null);

    // Alerts succeeds on journal load
    alertsShouldFail = false;
    await adapter.activate(parseRoute('#/simulation/journal'));
    assert.equal(adapter.state.alerts.counts.total, 2);

    const journalModel = strategyWorkspaceModel({ route: parseRoute('#/simulation/journal'), strategyHub: adapter }).strategyJournal;
    assert.equal(journalModel.alerts.counts.critical, 1);
    assert.equal(typeof journalModel.onPushAlerts, 'function');
    const previewRes = await journalModel.onPushAlerts({ min_severity: 'warning', dry_run: true });
    assert.equal(previewRes.dry_run, true);
    assert.equal(previewRes.alert_count, 2);

    // Strategy -> Reports weekly draft handoff writes localStorage + navigates to #/reports
    const macroModel = strategyWorkspaceModel({ route: parseRoute('#/simulation/macro'), strategyHub: adapter }).strategyMacro;
    assert.equal(typeof macroModel.onCreateReportDraft, 'function');
    const draft = await macroModel.onCreateReportDraft({ profile: 'aggressive' });
    assert.equal(draft.source, 'strategy_workbench');
    assert.deepEqual(navigated, ['#/reports']);
    const saved = JSON.parse(store.get('rwb.reports.logic_draft_handoff.v1') || 'null');
    assert.ok(saved);
    assert.equal(saved.source, 'strategy_workbench');
    assert.equal(saved.draft_id, 'draft_strat_1');

    // ETF Sim workspace also receives onCreateReportDraft
    const etfModel = strategyWorkspaceModel({ route: parseRoute('#/simulation/etf'), strategyHub: adapter }).strategyEtf;
    assert.equal(typeof etfModel.onCreateReportDraft, 'function');
    adapter.cancel();
  } finally {
    if (prevLocalStorage) Object.defineProperty(globalThis, 'localStorage', prevLocalStorage);
    else delete globalThis.localStorage;
  }
});

test('Phase 3 DOM contracts: ETF regime_dynamic mode, Macro alert/draft, Journal alerts modal preview/push, and Reports handoff banner', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const dom = createMinimalDom();
  const localMap = new Map();
  const sessionMap = new Map();
  dom.window.localStorage = {
    getItem: (k) => (localMap.has(k) ? localMap.get(k) : null),
    setItem: (k, v) => { localMap.set(k, String(v)); },
    removeItem: (k) => { localMap.delete(k); },
  };
  dom.window.sessionStorage = {
    getItem: (k) => (sessionMap.has(k) ? sessionMap.get(k) : null),
    setItem: (k, v) => { sessionMap.set(k, String(v)); },
    removeItem: (k) => { sessionMap.delete(k); },
  };
  dom.window.location = { hash: '#/reports' };

  const prevGlobals = {};
  for (const key of [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'KeyboardEvent', 'MouseEvent', 'FocusEvent',
    'requestAnimationFrame', 'cancelAnimationFrame', 'localStorage', 'sessionStorage',
  ]) {
    prevGlobals[key] = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value: dom.window[key] });
  }

  const container = dom.document.createElement('div');
  dom.document.body.appendChild(container);
  const shell = await import(pathToFileURL(shellDistEntry).href);

  let handle = null;
  try {
    handle = shell.mountResearchShell(container, { marker: 'phase3-test' });
    await flushReact();

    // 1. StrategyEtfSimWorkspace: regime_dynamic mode + comparison strip + breakdown + switches + report draft
    const etfRuns = [];
    const etfDraftCalls = [];
    const dynamicResult = {
      available: true,
      mode: 'regime_dynamic',
      effective_start_date: '2021-01-04',
      effective_end_date: '2026-12-21',
      limiting_symbol: '511260.SH',
      missing_dates_dropped: 0,
      rebalance_freq: 'quarterly',
      benchmark: '000300.SH',
      fee_bps: 5,
      data_warnings: [],
      metrics: {
        total_return_pct: 48.2,
        cagr_pct: 8.15,
        annualized_vol_pct: 9.2,
        sharpe: 0.96,
        calmar: 0.88,
        max_drawdown_pct: -9.25,
        benchmark_total_return_pct: -5.4,
        benchmark_max_drawdown_pct: -42.1,
        excess_return_pct: 53.6,
        total_turnover_pct: 210,
        total_fee_drag_pct: 0.21,
      },
      curve: [
        { date: '2021-01-04', portfolio_nav: 1.0, benchmark_nav: 1.0, drawdown_pct: 0.0 },
        { date: '2026-12-21', portfolio_nav: 1.482, benchmark_nav: 0.946, drawdown_pct: -2.1 },
      ],
      annual_returns: [{ year: '2025', portfolio_pct: 12.1, benchmark_pct: 4.5, excess_pct: 7.6 }],
      holding_contributions: [],
      stress_windows: [],
      regime_summary: {
        profile: 'aggressive',
        assets: { equity: '510300.SH', bond: '511260.SH', gold: '518880.SH', cash: 'CASH_CN' },
        matrix_used: {},
        switch_count: 14,
        switches: [
          { date: '2025-10-08', from_regime: 'range_chop', to_regime: 'bull_main_wave' },
          { date: '2026-04-15', from_regime: 'bull_main_wave', to_regime: 'bear_defensive' },
        ],
        regime_breakdown: [
          { regime: 'bull_main_wave', label: '主升浪', days: 320, share_pct: 26.5, cumulative_return_pct: 31.4 },
          { regime: 'bear_defensive', label: '熊市防御', days: 280, share_pct: 23.2, cumulative_return_pct: 4.8 },
        ],
        static_comparison: {
          label: '静态60/40基准',
          total_return_pct: 24.5,
          cagr_pct: 4.45,
          sharpe: 0.52,
          max_drawdown_pct: -18.6,
          excess_cagr_pct: 3.7,
          max_dd_improvement_pct: 9.35,
        },
      },
    };

    handle.render({
      children: h(shell.StrategyEtfSimWorkspace, {
        universe: { available: true, total: 10, items: [] },
        result: dynamicResult,
        onRunBacktest: (payload) => { etfRuns.push(payload); },
        onCreateReportDraft: (opts) => { etfDraftCalls.push(opts); },
      }),
    });
    await flushReact();

    // Switch mode SegmentedControl to regime_dynamic
    const dynamicRadio = container.querySelectorAll('input[type="radio"]').find((r) => r.getAttribute('value') === 'regime_dynamic');
    assert.ok(dynamicRadio, 'regime_dynamic mode option must exist');
    dynamicRadio.click();
    await flushReact();

    assert.ok(container.querySelector('[data-regime-assets-picker]'), '4-bucket ETF selector must render in regime_dynamic mode');
    assert.ok(container.querySelector('[data-regime-matrix-editor]'), 'collapsible 5-state matrix editor must render');
    assert.ok(container.querySelector('[data-regime-comparison-strip]'), 'Dynamic vs Static comparison strip must render');
    assert.ok(container.querySelector('[data-regime-breakdown]'), '5-state regime breakdown table must render');
    assert.ok(container.querySelector('[data-regime-switches]'), 'collapsible switch timeline must render');
    assert.match(container.textContent, /\+3\.70%/, 'excess CAGR must render');
    assert.match(container.textContent, /\+9\.35%/, 'max DD improvement must render');
    assert.match(container.textContent, /14 次/);
    assert.match(container.textContent, /2025-10-08/);

    // Trigger dynamic run and assert payload
    const runDynamicBtn = container.querySelector('[data-etf-sim-run]');
    assert.ok(runDynamicBtn);
    runDynamicBtn.click();
    await flushReact();
    assert.equal(etfRuns.length, 1);
    assert.equal(etfRuns[0].mode, 'regime_dynamic');
    assert.equal(etfRuns[0].regime_profile, 'aggressive');
    assert.deepEqual(etfRuns[0].regime_assets, { equity: '510300.SH', bond: '511260.SH', gold: '518880.SH', cash: 'CASH_CN' });

    // Click "送入报告起草周报 →"
    const etfDraftBtn = container.querySelector('[data-etf-report-draft]');
    assert.ok(etfDraftBtn);
    etfDraftBtn.click();
    await flushReact();
    assert.equal(etfDraftCalls.length, 1);
    assert.equal(etfDraftCalls[0].etf_backtest_snapshot.mode, 'regime_dynamic');

    // 2. StrategyMacroWorkspace: urgent alert StatusBanner + weekly draft button
    const macroDraftCalls = [];
    handle.render({
      children: h(shell.StrategyMacroWorkspace, {
        profile: 'balanced',
        overview: { available: true, market_state: { regime_label: 'range_chop', as_of_date: '2026-12-21' }, allocation: { asset_bar: { equity_pct: 40, bond_pct: 32, gold_pct: 18, cash_pct: 10 } } },
        alerts: {
          available: true,
          counts: { critical: 0, warning: 1, info: 0, total: 1 },
          alerts: [{ id: 'a_shift', kind: 'regime_shift_alert', severity: 'warning', title: '市场土壤近期切换', detail: '震荡轮动 -> 主升浪', action_href: '#/simulation/macro' }],
          channels: [],
        },
        onCreateReportDraft: (opts) => { macroDraftCalls.push(opts); },
      }),
    });
    await flushReact();
    const macroBanner = container.querySelector('[data-macro-alert-banner]');
    assert.ok(macroBanner, 'Macro workspace must render StatusBanner for regime_shift_alert');
    assert.match(macroBanner.textContent, /市场土壤近期切换/);
    assert.ok(macroBanner.querySelector('a[href="#/simulation/journal"]'), 'Alert banner must link to #/simulation/journal');

    const macroDraftBtn = container.querySelector('[data-macro-report-draft]');
    assert.ok(macroDraftBtn);
    macroDraftBtn.click();
    await flushReact();
    assert.deepEqual(macroDraftCalls, [{ profile: 'balanced' }]);

    // 3. StrategyJournalWorkspace: Risk Alerts & Push Modal (preview dry_run=true + push dry_run=false channel_not_configured)
    const pushPayloads = [];
    handle.render({
      children: h(shell.StrategyJournalWorkspace, {
        journal: { available: true, entries: [], stats: {} },
        alerts: {
          available: true,
          as_of_date: '2026-12-21',
          counts: { critical: 1, warning: 1, info: 0, total: 2 },
          alerts: [
            { id: 'al_1', kind: 'stop_loss_breach', severity: 'critical', title: '600519.SH 击穿止损线', detail: '现价低于止损价', symbol: '600519.SH', trade_date: '2026-12-21', action_href: '#/simulation/journal' },
            { id: 'al_2', kind: 'near_stop_loss', severity: 'warning', title: '300750.SZ 接近止损线', detail: '距止损 1.4%', symbol: '300750.SZ', trade_date: '2026-12-21', action_href: '#/simulation/journal' },
          ],
          channels: [],
        },
        onPushAlerts: async (payload) => {
          pushPayloads.push(payload);
          if (payload.dry_run) {
            return { pushed: false, dry_run: true, alert_count: 2, title: '策略风控预警卡片', markdown: '### 风控摘要\n- **600519.SH** 击穿止损线' };
          }
          return { pushed: false, dry_run: false, reason: 'channel_not_configured', message: '尚未配置通知通道，请先在设置页启用' };
        },
      }),
    });
    await flushReact();

    const alertsTrigger = container.querySelector('[data-journal-alerts-trigger]');
    assert.ok(alertsTrigger);
    assert.match(alertsTrigger.textContent, /风控预警 & 推送/);
    assert.match(alertsTrigger.textContent, /2/);
    alertsTrigger.click();
    await flushReact();

    const alertsModal = container.querySelector('[data-journal-alerts-modal]');
    assert.ok(alertsModal);
    assert.match(alertsModal.textContent, /600519\.SH 击穿止损线/);
    assert.ok(alertsModal.querySelector('a[href="#/settings/channels"]'), 'Unconfigured channels hint must link to #/settings/channels');

    const previewBtn = alertsModal.querySelector('[data-alerts-preview-btn]');
    assert.ok(previewBtn);
    previewBtn.click();
    await flushReact();
    assert.equal(pushPayloads.length, 1);
    assert.equal(pushPayloads[0].dry_run, true);
    assert.equal(pushPayloads[0].min_severity, 'warning');
    const previewBox = alertsModal.querySelector('[data-alerts-markdown-preview]');
    assert.ok(previewBox);
    assert.match(previewBox.textContent, /风控摘要/);

    const pushBtn = alertsModal.querySelector('[data-alerts-push-btn]');
    assert.ok(pushBtn);
    pushBtn.click();
    await flushReact();
    assert.equal(pushPayloads.length, 2);
    assert.equal(pushPayloads[1].dry_run, false);
    assert.match(alertsModal.textContent, /尚未配置通知通道/);

    // 4. ReportsWorkspace: Strategy -> Reports weekly draft handoff banner + Logic OS intact
    localMap.set('rwb.reports.logic_draft_handoff.v1', JSON.stringify({
      draft_id: 'strat_draft_99',
      source: 'strategy_workbench',
      title: '2026W51 大类配置周报',
      as_of_date: '2026-12-21',
      summary: 'PIT 土壤切换至主升浪，建议提升权益预算至 65%',
      markdown: '# 2026W51 大类配置周报\n\n- 权益 65%',
      generated_at: '2026-12-22T02:00:00Z',
    }));

    handle.render({
      children: h(shell.ReportsWorkspace, {
        allowed: false,
        items: [],
        allItems: [],
        reportView: 'local',
      }),
    });
    await flushReact();

    const stratBanner = container.querySelector('[data-logic-draft-banner]');
    assert.ok(stratBanner, 'ReportsWorkspace must render strategy_workbench draft handoff banner');
    assert.equal(stratBanner.getAttribute('data-draft-source'), 'strategy_workbench');
    assert.match(stratBanner.textContent, /来自策略工作台的配置周报草稿：2026W51 大类配置周报/);
    assert.ok(stratBanner.querySelector('[data-logic-draft-preview-btn]'));
    assert.ok(stratBanner.querySelector('[data-logic-draft-copy]'));
    assert.ok(stratBanner.querySelector('[data-logic-draft-apply]'));

    // Open preview modal & confirm SafeMarkdown renders
    stratBanner.querySelector('[data-logic-draft-preview-btn]').click();
    await flushReact();
    assert.match(container.querySelector('[data-logic-draft-preview]').textContent, /权益 65%/);

    // Dismiss clears localStorage and removes banner
    const dismissBtn = stratBanner.querySelector('button[aria-label="关闭草稿提示"]');
    assert.ok(dismissBtn);
    dismissBtn.click();
    await flushReact();
    assert.equal(localMap.has('rwb.reports.logic_draft_handoff.v1'), false);
    assert.equal(container.querySelector('[data-logic-draft-banner]'), null);

    // Confirm Logic OS draft handoff via sessionStorage still renders intact
    sessionMap.set('rwb.reports.logic_draft_handoff.v1', JSON.stringify({
      draft_id: 'logic_draft_1',
      title: '光模块景气跟踪草稿',
      markdown: '## 景气跟踪\n需求超预期',
      created_at: '2026-12-22T03:00:00Z',
    }));
    handle.render({
      children: h(shell.ReportsWorkspace, {
        allowed: false,
        items: [],
        allItems: [],
        reportView: 'team',
      }),
    });
    // Trigger hashchange to resync without remounting
    dom.window.location.hash = '#/reports?from=logic';
    // Remount cleanly for deterministic read
    handle.dispose();
    handle = shell.mountResearchShell(container, { marker: 'phase3-logic-check' });
    handle.render({
      children: h(shell.ReportsWorkspace, {
        allowed: false,
        items: [],
        allItems: [],
        reportView: 'local',
      }),
    });
    await flushReact();
    const logicBanner = container.querySelector('[data-logic-draft-banner]');
    assert.ok(logicBanner);
    assert.equal(logicBanner.getAttribute('data-draft-source'), 'logic_os');
    assert.match(logicBanner.textContent, /已带入逻辑草稿：光模块景气跟踪草稿/);
    assert.equal(container.querySelectorAll('.tiny-dot, .status-dot, .pulse-dot').length, 0);
  } finally {
    handle?.dispose();
    for (const [key, desc] of Object.entries(prevGlobals)) {
      if (desc) Object.defineProperty(globalThis, key, desc);
      else delete globalThis[key];
    }
  }
});
