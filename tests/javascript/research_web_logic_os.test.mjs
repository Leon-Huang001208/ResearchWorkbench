import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import { MARKET_HUB_VIEWS } from '../../app/research_web/ui/market-hub.mjs';
import {
  PRIMARY_NAVIGATION,
  renderModuleSidebar,
  secondaryEntries,
} from '../../app/research_web/ui/module-navigation.mjs';
import {
  cockpitMarketTab,
  logicTabs,
  marketTabs,
  simulationTabs,
} from '../../app/research_web/ui/navigation-catalog.mjs';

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
    const parts = sel.match(
      /(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|:[a-zA-Z0-9_-]+(?:\([^)]*\))?|[a-zA-Z0-9_-]+)/g,
    );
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
      this.detail = init.detail;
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
    get open() { return this.hasAttribute('open'); }
    set open(v) { if (v) this.setAttribute('open', ''); else this.removeAttribute('open'); }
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
    getBoundingClientRect() { return { top: 0, left: 0, right: 200, bottom: 40, width: 200, height: 40 }; }
    focus() { this.ownerDocument.activeElement = this; }
    blur() { if (this.ownerDocument.activeElement === this) this.ownerDocument.activeElement = this.ownerDocument.body; }
    showModal() { this.setAttribute('open', ''); }
    close() {
      if (!this.open) return;
      this.removeAttribute('open');
      this.dispatchEvent(new DomEvent('close', { bubbles: false }));
    }
    click() {
      if (this.disabled) return;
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
  const winListeners = new Map();
  const storageMap = new Map();
  const localStorage = {
    getItem: (k) => (storageMap.has(String(k)) ? storageMap.get(String(k)) : null),
    setItem: (k, v) => { storageMap.set(String(k), String(v)); },
    removeItem: (k) => { storageMap.delete(String(k)); },
    clear: () => { storageMap.clear(); },
  };
  const windowObj = {
    document,
    localStorage,
    innerWidth: 1440,
    innerHeight: 900,
    location: { hash: '#/frameworks', href: 'http://127.0.0.1:18088/#/frameworks', origin: 'http://127.0.0.1:18088' },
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
    CustomEvent: DomEvent,
    KeyboardEvent: DomEvent,
    MouseEvent: DomEvent,
    FocusEvent: DomEvent,
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout,
    clearTimeout,
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      winListeners.get(type)?.delete(fn);
    },
    dispatchEvent(evt) {
      for (const fn of [...(winListeners.get(evt.type) || [])]) fn(evt);
      return !evt.defaultPrevented;
    },
  };
  windowObj.window = windowObj;
  document.defaultView = windowObj;
  return { document, window: windowObj, DomEvent, storageMap };
}

async function flushReact(rounds = 4) {
  for (let i = 0; i < rounds; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

test('Logic OS route parsing covers pulse, themes, entities, tabs, stage filters, and legacy framework slugs', () => {
  const pulse = parseRoute('#/frameworks');
  assert.equal(pulse.page, 'frameworks');
  assert.equal(pulse.logicSubView, 'pulse');
  assert.equal(pulse.themeSlug, null);
  assert.equal(pulse.entityId, null);

  assert.equal(parseRoute('#/frameworks/pulse').logicSubView, 'pulse');

  const themes = parseRoute('#/frameworks/themes');
  assert.equal(themes.logicSubView, 'themes');
  assert.equal(themes.themeSlug, null);

  const themeDetail = parseRoute('#/frameworks/themes/semi-memory?tab=entities');
  assert.equal(themeDetail.logicSubView, 'themes');
  assert.equal(themeDetail.themeSlug, 'semi-memory');
  assert.equal(themeDetail.themeTab, 'entities');

  const entities = parseRoute('#/frameworks/entities?stage=watchlist_triggered');
  assert.equal(entities.logicSubView, 'entities');
  assert.equal(entities.entityId, null);
  assert.equal(entities.entityStageFilter, 'watchlist_triggered');

  const entityDetail = parseRoute('#/frameworks/entities/002290.SZ?tab=forensic');
  assert.equal(entityDetail.logicSubView, 'entities');
  assert.equal(entityDetail.entityId, '002290.SZ');
  assert.equal(entityDetail.entityTab, 'forensic');

  const legacySlug = parseRoute('#/frameworks/gold?tab=positioning');
  assert.equal(legacySlug.logicSubView, 'themes');
  assert.equal(legacySlug.themeSlug, 'gold');
  assert.equal(legacySlug.frameworkSlug, 'gold');
  assert.equal(legacySlug.frameworkTab, 'positioning');
});

test('legacyRouteTarget seamlessly redirects legacy framework, dossier, market cockpit/macro, and simulation root links', () => {
  assert.equal(legacyRouteTarget('#/frameworks/gold'), '#/frameworks/themes/gold');
  assert.equal(legacyRouteTarget('#/frameworks/gold?tab=positioning'), '#/frameworks/themes/gold?tab=positioning');
  assert.equal(legacyRouteTarget('#/frameworks'), null);
  assert.equal(legacyRouteTarget('#/frameworks/pulse'), null);
  assert.equal(legacyRouteTarget('#/frameworks/themes'), null);
  assert.equal(legacyRouteTarget('#/frameworks/entities'), null);

  assert.equal(legacyRouteTarget('#/assets?view=dossiers'), '#/frameworks/entities');
  assert.equal(legacyRouteTarget('#/assets?view=dossiers&dossier=ent_123'), '#/frameworks/entities/ent_123');
  assert.equal(legacyRouteTarget('#/market?view=cockpit'), '#/simulation/cockpit');
  assert.equal(legacyRouteTarget('#/market?view=macro'), '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/simulation'), '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/simulation/cockpit'), null);
  assert.equal(legacyRouteTarget('#/simulation/macro'), null);
  assert.equal(legacyRouteTarget('#/simulation/journal'), null);
});

test('navigation realignment sets market=3, logic=3, simulation=5 (default macro) and updates Market/Intel internal links', () => {
  assert.equal(marketTabs.length, 3);
  assert.equal(MARKET_HUB_VIEWS.length, 3);
  assert.deepEqual(logicTabs, [
    ['pulse', '今日裁决', '#/frameworks'],
    ['themes', '主线图谱', '#/frameworks/themes'],
    ['entities', '标的库', '#/frameworks/entities'],
  ]);
  assert.deepEqual(simulationTabs, [
    ['macro', '宏观与配置', '#/simulation/macro'],
    ['cockpit', '框架与轮动', '#/simulation/cockpit'],
    ['journal', '持仓与风控', '#/simulation/journal'],
    ['etf', 'ETF 组合模拟', '#/simulation/etf'],
    ['methods', '方法论', '#/simulation/methods'],
  ]);
  assert.deepEqual(cockpitMarketTab, ['cockpit', '框架与轮动', '#/simulation/cockpit']);

  const simPrimary = PRIMARY_NAVIGATION.find((item) => item.page === 'simulation');
  assert.equal(simPrimary?.href, '#/simulation/macro');

  const logicEntries = secondaryEntries(parseRoute('#/frameworks/entities'));
  assert.deepEqual(logicEntries.map((x) => x.id), ['pulse', 'themes', 'entities']);
  assert.deepEqual(logicEntries.filter((x) => x.active).map((x) => x.id), ['entities']);

  const simEntries = secondaryEntries(parseRoute('#/simulation/macro'));
  assert.equal(simEntries.length, 5);
  assert.deepEqual(simEntries.filter((x) => x.active).map((x) => x.id), ['macro']);
  assert.match(renderModuleSidebar({ route: parseRoute('#/simulation/macro') }), /href="#\/simulation\/macro" aria-current="page">宏观与配置<\/a>/);

  const marketTsx = readText('app/research_web/ui_frontend/src/MarketWorkspace.tsx');
  assert.equal(marketTsx.includes('#/market?view=macro'), false, 'MarketWorkspace macro links must point to #/simulation/macro');
  assert.ok(marketTsx.includes('#/simulation/macro'));

  const intelTsx = [
    'app/research_web/ui_frontend/src/IntelWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelNewsWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelResearchWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelCalendarWorkspace.tsx',
    'app/research_web/ui_frontend/src/IntelLegacyViews.tsx',
  ]
    .map((rel) => readText(rel))
    .join('\n');
  assert.equal(intelTsx.includes('#/assets?view=dossiers'), false, 'Intel workspaces dossier links must point to #/frameworks/entities');
  assert.ok(intelTsx.includes('#/frameworks/entities'));
});

test('Logic OS CSS & TSX sources enforce UI_STANDARDS token, safety, and user-action contracts', () => {
  const cssRaw = readText('app/research_web/ui_frontend/src/styles/logic-os.css');
  const css = cssRaw.replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(?<![-\w.#])(\d+(?:\.\d+)?)px\b/g)].map((m) => Number(m[1])).filter((v) => v > 3);
  assert.deepEqual(barePx, [], `logic-os.css has bare px > 3: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `logic-os.css has raw #hex: ${bareHex.join(', ')}`);
  assert.equal(/border-left\s*:/.test(css), false, 'logic-os.css must not use colored left accent bars');

  const apiTs = readText('app/research_web/ui_frontend/src/logic-api.ts');
  assert.ok(apiTs.includes('X-Research-User-Action'), 'logic-api.ts must send X-Research-User-Action on writes');
  assert.ok(apiTs.includes('/api/research/logic'));

  for (const rel of [
    'app/research_web/ui_frontend/src/LogicWorkspace.tsx',
    'app/research_web/ui_frontend/src/LogicPulseView.tsx',
    'app/research_web/ui_frontend/src/LogicThemesView.tsx',
    'app/research_web/ui_frontend/src/LogicEntitiesView.tsx',
    'app/research_web/ui_frontend/src/LogicIntakeDrawer.tsx',
  ]) {
    const src = readText(rel);
    assert.equal(src.includes('dangerouslySetInnerHTML'), false, `${rel} must not use dangerouslySetInnerHTML`);
    assert.equal(/tiny-dot|status-dot|pulse-dot/.test(src), false, `${rel} must never render status dots`);
  }
});

test('shell-dist mounts LogicWorkspace, StockResonancePanel linked wiki_era_slot sync, and HarnessBridgeWidget committee presets', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js not built');
    return;
  }

  const dom = createMinimalDom();
  const fetchCalls = [];
  const pendingTimers = new Set();
  const realSetTimeout = globalThis.setTimeout;
  const realClearTimeout = globalThis.clearTimeout;
  const trackedSetTimeout = (fn, ms, ...args) => {
    const id = realSetTimeout(() => {
      pendingTimers.delete(id);
      fn(...args);
    }, ms);
    pendingTimers.add(id);
    return id;
  };
  const trackedClearTimeout = (id) => {
    pendingTimers.delete(id);
    return realClearTimeout(id);
  };
  const prevGlobals = {};
  const makeJsonResp = (payload, status = 200) => ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
    text: async () => JSON.stringify(payload),
  });
  const injected = {
    ...dom.window,
    setTimeout: trackedSetTimeout,
    clearTimeout: trackedClearTimeout,
    fetch: async (url, init = {}) => {
      const u = String(url);
      fetchCalls.push({ url: u, method: init.method || 'GET', headers: init.headers || {}, body: init.body });
      if (u.includes('/api/research/logic/pulse')) {
        return makeJsonResp({
          kpis: { overdue_count: 1, red_flag_count: 1, conflict_count: 1, watchlist_triggered_count: 1, pending_intake_count: 0, upcoming_events_count: 1 },
          overdue_and_redflags: [],
          conflicts: [],
          watchlist_alerts: [],
          pending_intakes: [],
          event_windows: [{ id: 'ev1', title: '存储模组厂存货窗口', event_date: '2027-01-31', severity: 'high', category: 'industry_supply', status: 'upcoming', summary: '' }],
        });
      }
      if (u.includes('/api/research/assets/pit-insights')) {
        return makeJsonResp({
          available: true,
          found: true,
          symbol: '002290.SZ',
          name: '禾盛新材',
          as_of_date: '2026-12-20',
          seven_dim_resonance: {
            composite_score: 64,
            scored_count: 5,
            total_count: 7,
            dimensions: {
              fundamental: { id: 'fundamental', score: 52, stance: 'bearish', evidence: 'L0 营收核验偏低', source: 'logic_override', user_override: true, note: '历史业绩与卖方口径差异大' },
            },
          },
          wiki_era_slot: {
            status: 'linked',
            entity_id: 'ent_hesheng',
            theme_slug: 'semi-memory',
            theme_name: '半导体与存储周期',
            beta_stage: 'resonance',
            verdict_tier: 'beta_flawed',
            lifecycle_stage: 'beta_trade_only',
            red_flag: true,
            red_flags: ['L0营收偏差1.9x'],
            valuation_anchor: 'PB历史分位 + 合约价二阶导',
            forbidden_anchor: '禁用低PE抄底',
            href: '#/frameworks/entities/ent_hesheng',
          },
        });
      }
      if (u.includes('/api/research/logic/entities/002290.SZ/resonance')) {
        return makeJsonResp({ updated: true, entity_id: 'ent_hesheng' });
      }
      return makeJsonResp({ items: [] });
    },
  };
  for (const key of [
    'window', 'document', 'fetch', 'localStorage', 'Node', 'Element', 'HTMLElement',
    'HTMLDialogElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement',
    'HTMLIFrameElement', 'Text', 'Comment', 'Event', 'CustomEvent', 'KeyboardEvent',
    'MouseEvent', 'FocusEvent', 'requestAnimationFrame', 'cancelAnimationFrame',
    'setTimeout', 'clearTimeout',
  ]) {
    prevGlobals[key] = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value: injected[key] });
  }

  const container = dom.document.createElement('div');
  dom.document.body.appendChild(container);
  const shell = await import(pathToFileURL(shellDistEntry).href);
  assert.equal(typeof shell.LogicWorkspace, 'function', 'entry.tsx must export LogicWorkspace');
  assert.equal(typeof shell.createWorkbench, 'function', 'entry.tsx must export createWorkbench');

  const baseShell = {
    className: 'app-shell',
    topbar: { secondaryOpen: false, searchOpen: false, searchQuery: '', breadcrumb: null, hasContextControl: false, contextOpen: false, runtimeStatus: null, searchResults: { isClawNative: false, pending: false, error: '', unavailableCount: 0, hasMore: false, heading: '', emptyText: '', sessions: [], capabilities: [] } },
    rail: { activePage: 'frameworks', links: [], account: null, onNavigate() {} },
    sidebar: null,
    page: '',
    context: null,
    overlays: '',
    preserveFinGPT: false,
    appearance: null,
  };

  let wb = null;
  try {
    wb = shell.createWorkbench(container);

    // 1. Mount LogicWorkspace pulse view via createWorkbench
    wb.paint({
      ...baseShell,
      logic: { subView: 'pulse', onNavigate() {} },
    });
    await flushReact(6);
    assert.ok(container.querySelector('[data-rwb-react-logic="1"]'), 'LogicWorkspace host must mount');
    assert.match(container.textContent, /投料拆解/);
    assert.match(container.textContent, /存储模组厂存货窗口/);
    assert.equal(container.querySelectorAll('.tiny-dot, .status-dot, .pulse-dot').length, 0);

    // 2. Dispatch HarnessBridgeWidget cycle-odds & value-defense committee presets
    dom.window.dispatchEvent(new dom.DomEvent('rwb:harness-open', {
      detail: {
        groupId: 'macro',
        presetPerspectiveId: 'cycle-odds',
        prompt: '请按周期赔率投委会评估存储芯片当前估值锚与风险。',
        attachTools: [{ id: 'get_stock_financials', name: '财务指标' }],
      },
    }));
    await flushReact(5);
    assert.match(container.textContent, /周期赔率组合/);
    assert.match(container.textContent, /马克斯/);
    assert.match(container.textContent, /达利欧/);
    assert.match(container.textContent, /索罗斯/);
    assert.match(container.textContent, /get_stock_financials/);

    dom.window.dispatchEvent(new dom.DomEvent('rwb:harness-open', {
      detail: {
        groupId: 'strategy',
        presetPerspectiveId: 'value-defense',
        prompt: '请执行红队做空 5 问。',
      },
    }));
    await flushReact(5);
    assert.match(container.textContent, /价值防错组合/);
    assert.match(container.textContent, /巴菲特/);
    assert.match(container.textContent, /芒格/);
    assert.match(container.textContent, /克拉曼/);

    // 3. Switch to AssetWorkspace -> StockResonancePanel renders linked wiki_era_slot & PUTs 7D override
    wb.paint({
      ...baseShell,
      rail: { ...baseShell.rail, activePage: 'assets' },
      logic: null,
      assets: {
        section: 'assets',
        accountNamespace: 'u1',
        draftInstanceId: 'd1',
        symbol: '002290.SZ',
        assetIdentity: '002290.SZ',
        assetName: '禾盛新材',
        activeTopic: 'overview',
        title: '禾盛新材',
        watchlistItems: [{ symbol: '002290.SZ', name: '禾盛新材' }],
        topicTabs: [{ id: 'overview', label: '概览', active: true }],
      },
    });
    await flushReact(8);

    const panel = container.querySelector('[data-stock-resonance-panel]');
    assert.ok(panel, 'StockResonancePanel must mount inside AssetWorkspace');
    const panelText = panel.textContent;
    assert.match(panelText, /半导体与存储周期/);
    assert.match(panelText, /主升共振/);
    assert.match(panelText, /瑕疵沾Beta·禁长拿/);
    assert.ok(panel.querySelector('a[href="#/frameworks/entities/ent_hesheng"]'), 'wiki_era_slot must link to Logic OS entity');

    const prosperityDim = panel.querySelector('[data-resonance-dim="prosperity"]');
    assert.ok(prosperityDim);
    const bullishBtn = prosperityDim.querySelectorAll('button').find((b) => b.textContent.includes('正向'));
    assert.ok(bullishBtn);
    bullishBtn.click();
    await flushReact(6);

    const putCall = fetchCalls.find((c) => c.method === 'PUT' && c.url.includes('/api/research/logic/entities/002290.SZ/resonance'));
    assert.ok(putCall, 'StockResonancePanel must PUT resonance overrides to Logic OS backend');
    assert.equal(putCall.headers['X-Research-User-Action'], '?1');
    const parsedBody = JSON.parse(putCall.body);
    assert.equal(parsedBody.replace, true);
    assert.equal(parsedBody.dimensions.prosperity.stance, 'bullish');
  } finally {
    wb?.unmount?.();
    for (const id of pendingTimers) realClearTimeout(id);
    pendingTimers.clear();
    for (const [key, desc] of Object.entries(prevGlobals)) {
      if (desc) Object.defineProperty(globalThis, key, desc);
      else delete globalThis[key];
    }
  }
});
