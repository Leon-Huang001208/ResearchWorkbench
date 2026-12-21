import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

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
      if (this.tagName === 'INPUT' && (this.type === 'checkbox' || this.type === 'radio')) {
        this._checked = this.type === 'radio' ? true : !this._checked;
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
  const winListeners = new Map();
  const localStorageMap = new Map();
  const sessionStorageMap = new Map();
  const makeStorage = (map) => ({
    getItem: (k) => (map.has(String(k)) ? map.get(String(k)) : null),
    setItem: (k, v) => { map.set(String(k), String(v)); },
    removeItem: (k) => { map.delete(String(k)); },
    clear: () => { map.clear(); },
  });
  const clipboardWrites = [];
  const windowObj = {
    document,
    localStorage: makeStorage(localStorageMap),
    sessionStorage: makeStorage(sessionStorageMap),
    innerWidth: 1440,
    innerHeight: 900,
    location: { hash: '#/frameworks', href: 'http://127.0.0.1:18088/#/frameworks', origin: 'http://127.0.0.1:18088' },
    navigator: {
      userAgent: 'node-dom-shim',
      clipboard: {
        writeText: async (text) => { clipboardWrites.push(String(text)); },
      },
    },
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
  return { document, window: windowObj, DomEvent, localStorageMap, sessionStorageMap, clipboardWrites };
}

async function flushReact(rounds = 5) {
  for (let i = 0; i < rounds; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

function makeJsonResp(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
    text: async () => JSON.stringify(payload),
  };
}

function installDomGlobals(dom, fetchHandler) {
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
  const injected = {
    ...dom.window,
    setTimeout: trackedSetTimeout,
    clearTimeout: trackedClearTimeout,
    fetch: fetchHandler,
  };
  const keys = [
    'window', 'document', 'fetch', 'localStorage', 'sessionStorage', 'navigator',
    'Node', 'Element', 'HTMLElement', 'HTMLDialogElement', 'HTMLInputElement',
    'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement', 'Text', 'Comment',
    'Event', 'CustomEvent', 'KeyboardEvent', 'MouseEvent', 'FocusEvent',
    'requestAnimationFrame', 'cancelAnimationFrame', 'setTimeout', 'clearTimeout',
  ];
  const prevGlobals = {};
  for (const key of keys) {
    prevGlobals[key] = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value: injected[key] });
  }
  return () => {
    for (const id of pendingTimers) realClearTimeout(id);
    pendingTimers.clear();
    for (const [key, desc] of Object.entries(prevGlobals)) {
      if (desc) Object.defineProperty(globalThis, key, desc);
      else delete globalThis[key];
    }
  };
}

test('Logic OS Phase 2 CSS & TSX sources enforce strict UI_STANDARDS token, safety, and handoff contracts', () => {
  for (const cssPath of [
    'app/research_web/ui_frontend/src/styles/logic-os.css',
    'app/research_web/ui_frontend/src/styles/pit-cockpit.css',
  ]) {
    const css = readText(cssPath).replace(/\/\*[\s\S]*?\*\//g, '');
    const barePx = [...css.matchAll(/(?<![-\w.#])(\d+(?:\.\d+)?)px\b/g)]
      .map((m) => Number(m[1]))
      .filter((v) => v > 3);
    assert.deepEqual(barePx, [], `${cssPath} has bare px > 3: ${barePx.join(', ')}`);
    const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
    assert.deepEqual(bareHex, [], `${cssPath} has raw #hex: ${bareHex.join(', ')}`);
    assert.equal(/border-left\s*:/.test(css), false, `${cssPath} must not use colored left accent bars`);
  }

  for (const tsxPath of [
    'app/research_web/ui_frontend/src/LogicRadarPanel.tsx',
    'app/research_web/ui_frontend/src/LogicPulseView.tsx',
    'app/research_web/ui_frontend/src/LogicThemesView.tsx',
    'app/research_web/ui_frontend/src/LogicEntitiesView.tsx',
    'app/research_web/ui_frontend/src/LogicIntakeDrawer.tsx',
    'app/research_web/ui_frontend/src/LogicWorkspace.tsx',
  ]) {
    const src = readText(tsxPath);
    assert.equal(src.includes('dangerouslySetInnerHTML'), false, `${tsxPath} must not use dangerouslySetInnerHTML`);
    assert.equal(/tiny-dot|status-dot|pulse-dot/.test(src), false, `${tsxPath} must never render status dots`);
  }

  const logicApi = readText('app/research_web/ui_frontend/src/logic-api.ts');
  assert.ok(logicApi.includes('/api/research/logic/radar'));
  assert.ok(logicApi.includes('/api/research/logic/radar/refresh'));
  assert.ok(logicApi.includes('/api/research/logic/attribution/recompute'));
  assert.ok(logicApi.includes('/api/research/logic/handoff/report-draft'));
  assert.ok(logicApi.includes('rwb.logic.intake_handoff.v1'));
  assert.ok(logicApi.includes('rwb.reports.logic_draft_handoff.v1'));
});

test('Phase 2 shell-dist mounts Radar 4 channels, source credits attribution recompute, Intel->Logic handoff, Logic->Reports handoff, and PitCockpit alerts', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js not built');
    return;
  }

  const dom = createMinimalDom();
  const fetchCalls = [];
  const radarPayload = {
    snapshot_id: 'rad_snap_1',
    computed_at: '2026-12-21T10:00:00Z',
    cached: true,
    coverage: {
      pit_lake_available: true,
      pit_reason: 'ok',
      intake_count: 5,
      tracked_entities_count: 4,
      watchlist_entities_count: 2,
      themes_count: 13,
      honesty_note: '盘面与观察池量价读取只读 WorkDisk PIT 湖；韩股定价锚标记 manual_only 人工核验。',
    },
    summary: {
      price_anomaly_count: 1,
      keyword_mutation_count: 1,
      overseas_suppressed_count: 1,
      watchlist_dual_triggered_count: 1,
      watchlist_single_warn_count: 0,
      total_signals: 4,
      highlights: ['688525.SH 放量突破 (+7.8%)'],
    },
    price_anomalies: {
      status: 'ok',
      reason: '',
      as_of_date: '2026-12-21',
      items: [
        {
          symbol: '688525.SH',
          name: '佰维存储',
          entity_id: 'ent_biwin',
          theme_slug: 'semi-memory',
          theme_name: '半导体与存储周期',
          anomaly_type: 'price_breakout',
          anomaly_label: '放量突破',
          severity: 'high',
          pct_chg: 7.8,
          volume_ratio_5d: 2.35,
          attribution: '主线半导体与存储周期合约价上行',
        },
      ],
    },
    keyword_mutations: {
      status: 'ok',
      window_recent_days: 7,
      window_prior_days: 30,
      scanned_docs_count: 12,
      sources_scanned: ['logic_intake_batches'],
      items: [
        {
          keyword: '液冷',
          recent_7d_count: 6,
          prior_30d_count: 2,
          velocity_ratio: 12.86,
          is_surging: true,
          theme_slug: 'semi-memory',
          theme_name: '半导体与存储周期',
          sample_docs: [{ title: 'AI 服务器液冷渗透率草根纪要', date: '2026-12-20' }],
        },
      ],
    },
    overseas_anchors: {
      status: 'ok',
      suppressed_themes: ['semi-memory'],
      items: [
        {
          theme_slug: 'semi-memory',
          theme_name: '半导体与存储周期',
          symbol: '000660.KS',
          name: 'SK Hynix',
          market: 'KR',
          status: 'manual_only',
          trend: 'down',
          drawdown_60d_pct: -18.4,
          overseas_suppressed: true,
          honesty_note: '韩股数据源未覆盖，保持人工锚核验',
        },
      ],
    },
    watchlist_triggers: {
      status: 'ok',
      pit_available: true,
      items: [
        {
          entity_id: 'ent_watch_1',
          symbol: '300001.SZ',
          name: '跨界观察标的',
          theme_slug: 'humanoid-robot',
          theme_name: '人形机器人产业链',
          trigger_state: 'dual_triggered',
          event_hit: true,
          volume_hit: true,
          volume_ratio_5d: 2.1,
          event_evidence: '灵巧手送样事件命中',
          volume_evidence: '5日量比 2.1x 且站上20日线',
        },
      ],
    },
  };

  const restoreGlobals = installDomGlobals(dom, async (url, init = {}) => {
    const u = String(url);
    const method = (init.method || 'GET').toUpperCase();
    fetchCalls.push({ url: u, method, headers: init.headers || {}, body: init.body });

    if (u.includes('/api/research/logic/pulse')) {
      return makeJsonResp({
        kpis: {
          overdue_count: 0,
          red_flag_count: 0,
          conflict_count: 0,
          watchlist_triggered_count: 1,
          pending_intake_count: 0,
          upcoming_events_count: 0,
          radar_signal_count: 4,
        },
        radar_summary: radarPayload.summary,
        overdue_and_redflags: [],
        conflicts: [],
        watchlist_alerts: [],
        pending_intakes: [],
        event_windows: [],
      });
    }
    if (u.includes('/api/research/logic/sources')) {
      return makeJsonResp({
        items: [
          {
            id: 'src_broker_a',
            name: '某券商电子组',
            source_type: 'sellside',
            total_claims: 8,
            l0_mismatch_count: 2,
            supported_count: 5,
            refuted_count: 2,
            avg_alpha_60d_pct: 9.4,
            win_rate_pct: 71.4,
          },
        ],
      });
    }
    if (u.includes('/api/research/logic/radar/refresh') && method === 'POST') {
      return makeJsonResp({ ...radarPayload, cached: false, computed_at: '2026-12-21T10:05:00Z' });
    }
    if (u.includes('/api/research/logic/radar')) {
      return makeJsonResp(radarPayload);
    }
    if (u.includes('/api/research/logic/attribution/recompute') && method === 'POST') {
      return makeJsonResp({
        computed_at: '2026-12-21T10:06:00Z',
        pit_available: true,
        updated_links_count: 2,
        evaluated_claims_count: 3,
        updated_sources_count: 1,
        links: [],
        sources: [],
      });
    }
    if (u.includes('/api/research/logic/themes/semi-memory')) {
      return makeJsonResp({
        theme: {
          slug: 'semi-memory',
          name: '半导体与存储周期',
          domain: 'industry',
          origin: 'custom',
          beta_stage: 'resonance',
          question: '合约价二阶导是否延续？',
          valuation_anchor: 'PB分位 + 合约价二阶导',
          forbidden_anchor: '禁用低PE抄底',
          global_anchors: [],
        },
        entities: [],
        claims: [],
        intakes: [],
        events: [],
        linked_reports: [
          {
            id: 'rep_mem_2026w51',
            title: '半导体存储周期跟踪周报 W51',
            kind: 'report_workflow',
            updated_at: '2026-12-20',
            href: '#/reports/rep_mem_2026w51',
          },
        ],
      });
    }
    if (u.includes('/api/research/logic/themes')) {
      return makeJsonResp({
        items: [{ slug: 'semi-memory', name: '半导体与存储周期', domain: 'industry', beta_stage: 'resonance' }],
      });
    }
    if (u.includes('/api/research/logic/entities')) {
      return makeJsonResp({
        items: [
          {
            id: 'ent_hesheng',
            symbol: '002290.SZ',
            name: '禾盛新材',
            primary_theme_slug: 'semi-memory',
            verdict_tier: 'beta_flawed',
            lifecycle_stage: 'beta_trade_only',
          },
        ],
      });
    }
    if (u.includes('/api/research/logic/handoff/report-draft') && method === 'POST') {
      return makeJsonResp({
        draft_id: 'draft_semi_1',
        title: '半导体与存储周期 · 逻辑归档草稿',
        target_kind: 'theme',
        target_id: 'semi-memory',
        symbol: null,
        theme_slug: 'semi-memory',
        markdown: '# 半导体与存储周期\n\n- 估值锚：PB分位 + 合约价二阶导\n- 禁锚：禁用低PE抄底',
        sections: [{ id: 'thesis', title: '核心逻辑', content: '合约价上行' }],
        suggested_route: '#/reports?from=logic',
        created_at: '2026-12-21T10:10:00Z',
      }, 201);
    }
    if (u.includes('/api/research/logic/cockpit-links') && method === 'POST') {
      return makeJsonResp({ entry_id: 'tdj_new', symbol: '002290.SZ', entity_id: 'ent_hesheng', theme_slug: 'semi-memory' }, 201);
    }
    return makeJsonResp({ items: [] });
  });

  const container = dom.document.createElement('div');
  dom.document.body.appendChild(container);
  const shell = await import(pathToFileURL(shellDistEntry).href);

  let handle = null;
  try {
    handle = shell.mountResearchShell(container, {});

    // 1. Radar panel rendering + refresh + Source Credit Ledger recompute in LogicWorkspace (pulse)
    handle.render({
      children: h(shell.LogicWorkspace, { subView: 'pulse', onNavigate() {} }),
    });
    await flushReact(8);

    // Collapsible source credit ledger & attribution recompute button
    const ledger = container.querySelector('[data-logic-source-credits="true"]');
    assert.ok(ledger, 'LogicPulseView must render collapsible source credit ledger');
    assert.match(ledger.textContent, /某券商电子组/);
    assert.match(ledger.textContent, /\+9\.40%/);
    const recomputeBtn = container.querySelector('[data-logic-recompute-attribution="true"]');
    assert.ok(recomputeBtn, 'Source credit ledger must expose recompute attribution button');
    recomputeBtn.click();
    await flushReact(6);
    const recomputeCall = fetchCalls.find(
      (c) => c.method === 'POST' && c.url.includes('/api/research/logic/attribution/recompute'),
    );
    assert.ok(recomputeCall, 'Clicking recompute must POST /api/research/logic/attribution/recompute');
    assert.equal(recomputeCall.headers['X-Research-User-Action'], '?1');

    // Switch T2 tab to 四源共识雷达
    const radarTabBtn = container.querySelectorAll('button').find((b) => b.textContent.includes('四源共识雷达'));
    assert.ok(radarTabBtn, 'LogicPulseView must render 四源共识雷达 tab');
    radarTabBtn.click();
    await flushReact(8);

    const radarPanel = container.querySelector('[data-logic-radar-panel="true"]');
    assert.ok(radarPanel, 'LogicRadarPanel must mount when radar tab is active');
    for (const ch of ['price_anomalies', 'keyword_mutations', 'overseas_anchors', 'watchlist_triggers']) {
      assert.ok(
        radarPanel.querySelector(`[data-radar-channel="${ch}"]`),
        `Radar panel must render channel ${ch}`,
      );
    }
    assert.match(radarPanel.textContent, /佰维存储/);
    assert.match(radarPanel.textContent, /液冷/);
    assert.match(radarPanel.textContent, /SK Hynix/);
    assert.match(radarPanel.textContent, /人工核验|manual_only/);
    assert.match(radarPanel.textContent, /双触发唤醒/);
    assert.equal(radarPanel.querySelectorAll('.tiny-dot, .status-dot, .pulse-dot').length, 0);

    // Click RefreshButton inside radar panel
    const refreshBtn = radarPanel.querySelectorAll('button').find((b) => b.textContent.includes('巡检') || b.textContent.includes('刷新'));
    assert.ok(refreshBtn, 'Radar panel must expose refresh button');
    refreshBtn.click();
    await flushReact(6);
    const refreshCall = fetchCalls.find(
      (c) => c.method === 'POST' && c.url.includes('/api/research/logic/radar/refresh'),
    );
    assert.ok(refreshCall, 'Radar refresh must POST /api/research/logic/radar/refresh');
    assert.equal(refreshCall.headers['X-Research-User-Action'], '?1');

    // 2. Intel -> Logic Intake handoff
    dom.window.location.hash = '#/intel';
    handle.render({
      children: h(shell.IntelWorkspace, {
        view: 'intel',
        title: '情报中心',
        tabs: [{ id: 'overview', label: '事件总览', href: '#/intel', active: true }],
        intel: {
          tab: 'overview',
          detail: {
            id: 'evt_mem_1',
            kind: 'event',
            title: '存储大厂 Q1 合约价上调 15% 草根纪要',
            summary: '上游原厂控产导致模组厂备货加速。',
            sourceLabel: '一线产业调研',
            timeLabel: '2026-12-21',
            metaTags: ['存储芯片'],
            articles: [],
          },
        },
      }),
    });
    await flushReact(6);

    const intelHandoffBtn = container.querySelector('[data-logic-intake-handoff="evt_mem_1"]');
    assert.ok(intelHandoffBtn, 'IntelDetailDrawer must render 送入逻辑拆解 button');
    intelHandoffBtn.click();
    await flushReact(4);

    const storedIntake = JSON.parse(dom.window.sessionStorage.getItem('rwb.logic.intake_handoff.v1') || 'null');
    assert.ok(storedIntake, 'Clicking 送入逻辑拆解 must write rwb.logic.intake_handoff.v1 to sessionStorage');
    assert.equal(storedIntake.title, '存储大厂 Q1 合约价上调 15% 草根纪要');
    assert.equal(dom.window.location.hash, '#/frameworks?intake=1');

    // Mount LogicWorkspace -> consumes sessionStorage handoff & opens LogicIntakeDrawer with banner
    handle.render({
      children: h(shell.LogicWorkspace, { subView: 'pulse', onNavigate() {} }),
    });
    await flushReact(8);
    assert.equal(
      dom.window.sessionStorage.getItem('rwb.logic.intake_handoff.v1'),
      null,
      'LogicWorkspace must consume and remove rwb.logic.intake_handoff.v1',
    );
    assert.ok(container.querySelector('[data-logic-intake-drawer="true"]'), 'LogicIntakeDrawer must auto-open');
    const handoffBanner = container.querySelector('[data-logic-intake-handoff-banner="true"]');
    assert.ok(handoffBanner, 'LogicIntakeDrawer must show quiet SB-3 handoff banner');
    assert.match(handoffBanner.textContent, /已从情报载入原文，点击开始拆解即可执行 L0 撞库/);

    // 3. Logic -> Reports Draft handoff (Theme detail -> ReportsWorkspace banner & preview)
    const navigated = [];
    handle.render({
      children: h(shell.LogicWorkspace, {
        subView: 'themes',
        themeSlug: 'semi-memory',
        themeTab: 'docs',
        onNavigate: (hash) => navigated.push(hash),
      }),
    });
    await flushReact(8);

    const linkedReports = container.querySelector('[data-logic-linked-reports="theme"]');
    assert.ok(linkedReports, 'LogicThemesView docs tab must render linked_reports');
    assert.match(linkedReports.textContent, /半导体存储周期跟踪周报 W51/);

    const draftBtn = container.querySelector('[data-logic-handoff-report="theme"]');
    assert.ok(draftBtn, 'LogicThemesView detail header must render 转报告草稿 button');
    draftBtn.click();
    await flushReact(8);

    const draftPost = fetchCalls.find(
      (c) => c.method === 'POST' && c.url.includes('/api/research/logic/handoff/report-draft'),
    );
    assert.ok(draftPost, 'Clicking 转报告草稿 must POST /api/research/logic/handoff/report-draft');
    assert.equal(draftPost.headers['X-Research-User-Action'], '?1');
    assert.ok(navigated.includes('#/reports?from=logic'), 'Must navigate to #/reports?from=logic');
    const savedDraft = JSON.parse(dom.window.sessionStorage.getItem('rwb.reports.logic_draft_handoff.v1') || 'null');
    assert.equal(savedDraft?.title, '半导体与存储周期 · 逻辑归档草稿');

    // Mount ReportsWorkspace (allowed: false -> opens SafeMarkdown preview drawer cleanly)
    dom.window.location.hash = '#/reports?from=logic';
    handle.render({
      children: h(shell.ReportsWorkspace, {
        title: '研报工作空间',
        allowed: false,
        busy: false,
        items: [],
        allItems: [],
        activeTab: 'production',
        detail: null,
      }),
    });
    await flushReact(8);

    const draftBanner = container.querySelector('[data-logic-draft-banner]');
    assert.ok(draftBanner, 'ReportsWorkspace must render SB-3 logic draft handoff banner');
    assert.match(draftBanner.textContent, /半导体与存储周期 · 逻辑归档草稿/);
    const copyDraftBtn = container.querySelector('[data-logic-draft-copy]');
    assert.ok(copyDraftBtn);
    copyDraftBtn.click();
    await flushReact(4);
    assert.ok(dom.clipboardWrites.some((txt) => txt.includes('PB分位 + 合约价二阶导')));

    const applyDraftBtn = container.querySelector('[data-logic-draft-apply]');
    assert.ok(applyDraftBtn);
    applyDraftBtn.click();
    await flushReact(6);
    const previewModal = container.querySelector('[data-logic-draft-preview]');
    assert.ok(previewModal, 'Clicking 填入新建报告 when allowed=false must open SafeMarkdown preview drawer');
    assert.match(previewModal.textContent, /禁用低PE抄底/);

    // 4. PitCockpit logic alert badge, Beta/Alpha attribution display, entity selector, and recompute action
    let refreshCount = 0;
    handle.render({
      children: h(shell.PitCockpitWorkspace, {
        profile: 'balanced',
        overview: { available: true, profile: 'balanced', regime: { label: '震荡', score: 50 }, summary: {} },
        factors: { available: true, total: 0, categories: [], factors: [] },
        industries: { available: true, total: 0, industries: [], alt_series: [] },
        journal: {
          available: true,
          stats: { total: 1, open_count: 0, closed_count: 1 },
          entries: [
            {
              id: 'tdj_p2_1',
              symbol: '002290.SZ',
              name: '禾盛新材',
              action: 'buy',
              status: 'closed',
              trade_date: '2026-11-01',
              entry_price: 10.0,
              exit_price: 11.84,
              quantity: 1000,
              realized_pnl_pct: 18.4,
              discipline_clean: true,
              discipline_violations: [],
              logic_link: {
                entity_id: 'ent_hesheng',
                theme_slug: 'semi-memory',
                claim_id: 'clm_1',
                source_id: 'src_broker_a',
              },
              logic_alert: {
                tone: 'danger',
                label: '逻辑红灯 · 禁长拿',
                reasons: ['瑕疵沾Beta'],
                entity_id: 'ent_hesheng',
                href: '#/frameworks/entities/ent_hesheng',
              },
              beta_alpha: {
                stock_return_pct: 18.4,
                sector_beta_pct: 6.2,
                alpha_return_pct: 12.2,
              },
            },
          ],
        },
        loading: false,
        error: '',
        onChangeProfile() {},
        onRefresh: () => { refreshCount += 1; },
        onCreateJournal: async () => ({ id: 'tdj_new' }),
        onUpdateJournal: async () => ({}),
        onDeleteJournal: async () => ({}),
      }),
    });
    await flushReact(8);

    const alertBadge = container.querySelector('[data-logic-alert="danger"]');
    assert.ok(alertBadge, 'PitCockpit journal row must render BG-3 logic_alert badge');
    assert.match(alertBadge.textContent, /逻辑红灯 · 禁长拿/);
    const alertLink = container.querySelector('[data-logic-alert-link]');
    assert.equal(alertLink?.getAttribute('href'), '#/frameworks/entities/ent_hesheng');

    const betaAlpha = container.querySelector('[data-cockpit-beta-alpha]');
    assert.ok(betaAlpha, 'PitCockpit journal row must render compact Beta/Alpha attribution');
    assert.match(betaAlpha.textContent, /β/);
    assert.match(betaAlpha.textContent, /\+6\.2%/);
    assert.match(betaAlpha.textContent, /α/);
    assert.match(betaAlpha.textContent, /\+12\.2%/);

    const entitySelect = container.querySelector('[data-cockpit-logic-entity-select]');
    assert.ok(entitySelect, 'PitCockpit journal creation form must render 关联逻辑档案 Select');
    assert.match(entitySelect.textContent, /002290\.SZ/);

    const cockpitRecomputeBtn = container.querySelector('[data-cockpit-recompute-attribution]');
    assert.ok(cockpitRecomputeBtn, 'PitCockpit Panel 4 header must render 重算归因 button');
    cockpitRecomputeBtn.click();
    await flushReact(6);
    assert.ok(refreshCount >= 1, 'PitCockpit recompute attribution must refresh journal');
    assert.equal(container.querySelectorAll('.tiny-dot, .status-dot, .pulse-dot').length, 0);
  } finally {
    handle?.dispose?.();
    restoreGlobals();
  }
});
