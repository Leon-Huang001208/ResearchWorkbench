import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { parseRoute } from '../../app/research_web/ui/core.mjs';
import { goldTestData } from '../../app/research_web/ui/frameworks/fixtures/gold-v0.mjs';
import { primaryRailModel } from '../../app/research_web/ui/shell.mjs';
import {
  accountHistoryWorkspaceModel,
  createPhase3ModelBuilders,
  intelWorkspaceModel,
  operationsWorkspaceModel,
  overlaysHostModel,
  progressWorkspaceModel,
  reportsWorkspaceModel,
  simulationWorkspaceModel,
  skillsWorkspaceModel,
  topbarModel,
} from '../../app/research_web/ui/shell-bridge.mjs';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');

function installPhase3DomHarness() {
  const prev = {
    window: globalThis.window,
    document: globalThis.document,
    Node: globalThis.Node,
    Element: globalThis.Element,
    HTMLElement: globalThis.HTMLElement,
    SVGElement: globalThis.SVGElement,
    HTMLIFrameElement: globalThis.HTMLIFrameElement,
    HTMLInputElement: globalThis.HTMLInputElement,
    HTMLTextAreaElement: globalThis.HTMLTextAreaElement,
    HTMLSelectElement: globalThis.HTMLSelectElement,
    HTMLDialogElement: globalThis.HTMLDialogElement,
    HTMLCanvasElement: globalThis.HTMLCanvasElement,
    Event: globalThis.Event,
    CustomEvent: globalThis.CustomEvent,
    KeyboardEvent: globalThis.KeyboardEvent,
    DOMParser: globalThis.DOMParser,
    ResizeObserver: globalThis.ResizeObserver,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
    addEventListener: globalThis.addEventListener,
    removeEventListener: globalThis.removeEventListener,
    dispatchEvent: globalThis.dispatchEvent,
  };

  class FakeEvent {
    constructor(type, opts = {}) {
      this.type = type;
      this.bubbles = Boolean(opts.bubbles);
      this.cancelable = Boolean(opts.cancelable);
      this.defaultPrevented = false;
      this.target = null;
      this.currentTarget = null;
      this.key = opts.key || '';
      this.shiftKey = Boolean(opts.shiftKey);
      this.ctrlKey = Boolean(opts.ctrlKey);
      this.metaKey = Boolean(opts.metaKey);
      this.altKey = Boolean(opts.altKey);
    }
    preventDefault() {
      if (this.cancelable) this.defaultPrevented = true;
    }
    stopPropagation() {
      this._propagationStopped = true;
    }
  }

  function matchSimple(el, simple) {
    if (!el || el.nodeType !== 1 || !simple) return false;
    const parts = simple.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g) || [];
    if (!parts.length) return false;
    for (const part of parts) {
      if (part.startsWith('#')) {
        if (el.id !== part.slice(1)) return false;
      } else if (part.startsWith('.')) {
        if (!el.classList.contains(part.slice(1))) return false;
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
      } else if (el.tagName !== part.toUpperCase()) {
        return false;
      }
    }
    return true;
  }

  class FakeNode {
    constructor(nodeType, nodeName) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.parentNode = null;
      this.childNodes = [];
      this.ownerDocument = null;
      this._listeners = new Map();
    }
    get parentElement() {
      return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null;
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
        if (cur === this.ownerDocument || cur === this.ownerDocument?.documentElement) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    appendChild(child) {
      if (child.nodeType === 11) {
        for (const c of [...child.childNodes]) this.appendChild(c);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      child.ownerDocument = this.ownerDocument;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (!ref) return this.appendChild(child);
      if (child.nodeType === 11) {
        for (const c of [...child.childNodes]) this.insertBefore(c, ref);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      child.parentNode = this;
      child.ownerDocument = this.ownerDocument;
      if (idx < 0) this.childNodes.push(child);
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
    replaceWith(...nodes) {
      const parent = this.parentNode;
      if (!parent) return;
      for (const n of nodes) {
        parent.insertBefore(typeof n === 'string' ? this.ownerDocument.createTextNode(n) : n, this);
      }
      parent.removeChild(this);
    }
    after(...nodes) {
      const parent = this.parentNode;
      if (!parent) return;
      const ref = this.nextSibling;
      for (const n of nodes) {
        const node = typeof n === 'string' ? this.ownerDocument.createTextNode(n) : n;
        if (ref) parent.insertBefore(node, ref);
        else parent.appendChild(node);
      }
    }
    contains(target) {
      let cur = target;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this.nodeValue ?? '';
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(val) {
      if (this.nodeType === 3 || this.nodeType === 8) {
        this.nodeValue = String(val ?? '');
        return;
      }
      this.childNodes = [];
      if (val !== '' && val != null) {
        this.appendChild(this.ownerDocument.createTextNode(String(val)));
      }
    }
    addEventListener(type, fn, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      const list = this._listeners.get(type);
      if (!list.some((item) => item.fn === fn && item.capture === capture)) {
        list.push({ fn, capture });
      }
    }
    removeEventListener(type, fn, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      const list = this._listeners.get(type);
      if (!list) return;
      const idx = list.findIndex((item) => item.fn === fn && item.capture === capture);
      if (idx !== -1) list.splice(idx, 1);
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      const path = [];
      let cur = this;
      while (cur) {
        path.push(cur);
        cur = cur.parentNode;
      }
      for (let i = path.length - 1; i >= 1; i -= 1) {
        if (event._propagationStopped) break;
        const target = path[i];
        event.currentTarget = target;
        for (const { fn, capture } of [...(target._listeners.get(event.type) || [])]) {
          if (capture) fn.call(target, event);
        }
      }
      if (!event._propagationStopped) {
        event.currentTarget = this;
        for (const { fn } of [...(this._listeners.get(event.type) || [])]) {
          fn.call(this, event);
        }
      }
      if (event.bubbles) {
        for (let i = 1; i < path.length; i += 1) {
          if (event._propagationStopped) break;
          const target = path[i];
          event.currentTarget = target;
          for (const { fn, capture } of [...(target._listeners.get(event.type) || [])]) {
            if (!capture) fn.call(target, event);
          }
        }
      }
      return !event.defaultPrevented;
    }
  }

  class FakeElement extends FakeNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase());
      this.tagName = tagName.toUpperCase();
      this.ownerDocument = ownerDocument;
      this.attributes = new Map();
      this.style = { setProperty() {}, removeProperty() {} };
      this.dataset = new Proxy(
        {},
        {
          get: (_t, prop) => {
            const attr = `data-${String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`;
            return this.attributes.get(attr);
          },
          set: (_t, prop, val) => {
            const attr = `data-${String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`;
            this.attributes.set(attr, String(val ?? ''));
            return true;
          },
        },
      );
      this._innerHTML = '';
      this._value = '';
      this.disabled = false;
      this.hidden = false;
      this.open = false;
      this.inert = false;
      this.checked = false;
      this.tabIndex = 0;
      this.classList = {
        add: (...names) => {
          const cur = new Set(String(this.className || '').split(/\s+/).filter(Boolean));
          names.forEach((n) => cur.add(n));
          this.className = [...cur].join(' ');
        },
        remove: (...names) => {
          const cur = new Set(String(this.className || '').split(/\s+/).filter(Boolean));
          names.forEach((n) => cur.delete(n));
          this.className = [...cur].join(' ');
        },
        contains: (name) => String(this.className || '').split(/\s+/).includes(name),
        toggle: (name, force) => {
          const has = this.classList.contains(name);
          const next = force === undefined ? !has : Boolean(force);
          if (next) this.classList.add(name);
          else this.classList.remove(name);
          return next;
        },
      };
    }
    get children() {
      return this.childNodes.filter((c) => c.nodeType === 1);
    }
    get id() {
      return this.attributes.get('id') || '';
    }
    set id(v) {
      this.setAttribute('id', v);
    }
    get className() {
      return this.attributes.get('class') || '';
    }
    set className(v) {
      this.setAttribute('class', v);
    }
    get name() {
      return this.attributes.get('name') || '';
    }
    set name(v) {
      this.setAttribute('name', v);
    }
    get type() {
      return this.attributes.get('type') || 'text';
    }
    set type(v) {
      this.setAttribute('type', v);
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = v == null ? '' : String(v);
    }
    get options() {
      return this.tagName === 'SELECT' ? this.querySelectorAll('option') : undefined;
    }
    get innerHTML() {
      if (this.childNodes.length > 0) {
        const serialize = (n) => {
          if (n.nodeType === 3) return n.nodeValue ?? '';
          if (n.nodeType === 1) {
            const tag = n.tagName.toLowerCase();
            const attrs = [...n.attributes.entries()].map(([k, v]) => ` ${k}="${v}"`).join('');
            return `<${tag}${attrs}>${n.childNodes.map(serialize).join('')}</${tag}>`;
          }
          return '';
        };
        return this.childNodes.map(serialize).join('');
      }
      return this._innerHTML;
    }
    set innerHTML(v) {
      this._innerHTML = String(v ?? '');
      this.childNodes = [];
    }
    get content() {
      if (this.tagName === 'TEMPLATE') {
        const frag = this.ownerDocument.createDocumentFragment();
        const raw = this._innerHTML;
        const m = /^<([a-zA-Z0-9-]+)([^>]*)>([\s\S]*)<\/\1>$/.exec(raw.trim());
        if (m) {
          const el = this.ownerDocument.createElement(m[1]);
          const attrMatches = m[2].matchAll(/([a-zA-Z0-9_-]+)=["']([^"']*)["']/g);
          for (const am of attrMatches) el.setAttribute(am[1], am[2]);
          el.textContent = m[3];
          frag.appendChild(el);
        } else if (raw) {
          frag.appendChild(this.ownerDocument.createTextNode(raw));
        }
        return frag;
      }
      return undefined;
    }
    setAttribute(name, value) {
      const k = String(name).toLowerCase();
      const v = String(value ?? '');
      this.attributes.set(k, v);
      if (k === 'value') this._value = v;
      if (k === 'open') this.open = true;
      if (k === 'disabled') this.disabled = true;
      if (k === 'inert') this.inert = true;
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
      if (k === 'open') this.open = false;
      if (k === 'disabled') this.disabled = false;
      if (k === 'inert') this.inert = false;
    }
    matches(selector) {
      return selector
        .split(',')
        .map((s) => s.trim())
        .some((partGroup) => {
          const tokens = partGroup.split(/\s+/).filter(Boolean);
          if (!tokens.length || !matchSimple(this, tokens[tokens.length - 1])) return false;
          let curr = this;
          for (let i = tokens.length - 2; i >= 0; i -= 1) {
            let anc = curr.parentNode;
            while (anc && !matchSimple(anc, tokens[i])) anc = anc.parentNode;
            if (!anc) return false;
            curr = anc;
          }
          return true;
        });
    }
    closest(selector) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (cur.matches(selector)) return cur;
        cur = cur.parentElement;
      }
      return null;
    }
    querySelectorAll(selector) {
      const out = [];
      const walk = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (child.matches(selector)) out.push(child);
            walk(child);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] || null;
    }
    focus() {
      this.ownerDocument.activeElement = this;
    }
    scrollIntoView() {}
    getBoundingClientRect() {
      return { left: 16, top: 16, right: 200, bottom: 48, width: 184, height: 32 };
    }
    showModal() {
      this.setAttribute('open', '');
    }
    close() {
      this.removeAttribute('open');
    }
    click() {
      this.dispatchEvent(new FakeEvent('click', { bubbles: true, cancelable: true }));
    }
  }

  const doc = {
    nodeType: 9,
    body: null,
    head: null,
    documentElement: null,
    activeElement: null,
    _listeners: new Map(),
    createElement(tag) {
      return new FakeElement(tag, doc);
    },
    createElementNS(_ns, tag) {
      return new FakeElement(tag, doc);
    },
    createTextNode(text) {
      const n = new FakeNode(3, '#text');
      n.nodeValue = String(text ?? '');
      n.ownerDocument = doc;
      return n;
    },
    createComment(text) {
      const n = new FakeNode(8, '#comment');
      n.nodeValue = String(text ?? '');
      n.ownerDocument = doc;
      return n;
    },
    createDocumentFragment() {
      const n = new FakeNode(11, '#document-fragment');
      n.ownerDocument = doc;
      return n;
    },
    createRange() {
      let startAfter = null;
      let endBefore = null;
      return {
        setStartAfter(node) {
          startAfter = node;
        },
        setEndBefore(node) {
          endBefore = node;
        },
        deleteContents() {
          if (!startAfter?.parentNode || startAfter.parentNode !== endBefore?.parentNode) return;
          const parent = startAfter.parentNode;
          const s = parent.childNodes.indexOf(startAfter);
          const e = parent.childNodes.indexOf(endBefore);
          if (s >= 0 && e > s + 1) {
            const removed = parent.childNodes.splice(s + 1, e - s - 1);
            removed.forEach((n) => {
              n.parentNode = null;
            });
          }
        },
      };
    },
    addEventListener(type, fn, options) {
      FakeNode.prototype.addEventListener.call(doc, type, fn, options);
    },
    removeEventListener(type, fn, options) {
      FakeNode.prototype.removeEventListener.call(doc, type, fn, options);
    },
    getElementById(id) {
      return doc.body.querySelector(`#${id}`);
    },
    querySelector(sel) {
      return doc.body.querySelector(sel);
    },
    querySelectorAll(sel) {
      return doc.body.querySelectorAll(sel);
    },
  };
  doc.documentElement = new FakeElement('html', doc);
  doc.documentElement.parentNode = doc;
  doc.head = new FakeElement('head', doc);
  doc.body = new FakeElement('body', doc);
  doc.documentElement.appendChild(doc.head);
  doc.documentElement.appendChild(doc.body);
  doc.defaultView = globalThis;

  class FakeSubElement extends FakeElement {}
  globalThis.Node = FakeNode;
  globalThis.Element = FakeElement;
  globalThis.HTMLElement = FakeElement;
  globalThis.SVGElement = FakeSubElement;
  globalThis.HTMLIFrameElement = FakeSubElement;
  globalThis.HTMLInputElement = FakeSubElement;
  globalThis.HTMLTextAreaElement = FakeSubElement;
  globalThis.HTMLSelectElement = FakeSubElement;
  globalThis.HTMLDialogElement = FakeSubElement;
  globalThis.HTMLCanvasElement = FakeSubElement;
  globalThis.Event = FakeEvent;
  globalThis.CustomEvent = FakeEvent;
  globalThis.KeyboardEvent = FakeEvent;
  globalThis.DOMParser = class FakeDOMParser {
    parseFromString(markup) {
      const body = doc.createElement('body');
      const raw = String(markup ?? '').trim();
      const m = /^<([a-zA-Z0-9-]+)([^>]*)>([\s\S]*)<\/\1>$/.exec(raw);
      if (m) {
        const el = doc.createElement(m[1]);
        for (const am of m[2].matchAll(/([a-zA-Z0-9_-]+)=["']([^"']*)["']/g)) {
          el.setAttribute(am[1], am[2]);
        }
        el.textContent = m[3];
        body.appendChild(el);
      } else if (raw) {
        body.appendChild(doc.createTextNode(raw));
      }
      return { body };
    }
  };
  globalThis.window = globalThis;
  globalThis.document = doc;
  const winListeners = new Map();
  globalThis.addEventListener = (t, fn) => {
    if (!winListeners.has(t)) winListeners.set(t, new Set());
    winListeners.get(t).add(fn);
  };
  globalThis.removeEventListener = (t, fn) => {
    winListeners.get(t)?.delete(fn);
  };
  globalThis.dispatchEvent = (ev) => {
    for (const fn of winListeners.get(ev?.type) || []) fn(ev);
    return true;
  };
  globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0);
  globalThis.cancelAnimationFrame = (id) => clearTimeout(id);
  globalThis.ResizeObserver = class {
    observe() {}
    disconnect() {}
  };

  return {
    doc,
    Event: FakeEvent,
    cleanup() {
      Object.assign(globalThis, prev);
    },
  };
}

function makeBaseShell(page = 'intel', raw = `#/${page}`) {
  return {
    className: 'app-shell',
    topbar: topbarModel({
      route: { page, raw },
      page,
      runtime: { connected: true, credential_configured: true },
      account: { id: 'acct-1', username: 'alice', role: 'admin', primary: true },
    }),
    rail: primaryRailModel({
      route: { page },
      account: { id: 'acct-1', username: 'alice', role: 'admin', primary: true },
      runtime: { connected: true, credential_configured: true },
    }),
    sidebar: null,
    context: null,
    overlays: '',
    preserveFinGPT: false,
    appearance: null,
  };
}

test('Phase 3 routing covers all Domain 1-4 routes and legacy redirects', () => {
  assert.equal(parseRoute('#/intel/overview').intelTab, 'discovery');
  assert.equal(parseRoute('#/intel/events').intelTab, 'discovery');
  assert.equal(parseRoute('#/intel/discovery').intelTab, 'discovery');
  assert.equal(parseRoute('#/intel/hot').intelTab, 'hot');
  assert.equal(parseRoute('#/intel/signals').intelTab, 'signals');
  assert.equal(parseRoute('#/assets?view=dossiers').assetView, 'dossiers');
  assert.equal(parseRoute('#/intel/timeline').intelTab, 'timeline');
  assert.equal(parseRoute('#/intel/search?kind=news').intelTab, 'search');
  assert.equal(parseRoute('#/aihot/daily').aihotTab, 'daily');
  assert.equal(parseRoute('#/frameworks').page, 'frameworks');
  assert.equal(parseRoute('#/frameworks/gold').frameworkSlug, 'gold');
  assert.equal(parseRoute('#/simulation/etf-legacy').section, 'etf-paper');
  assert.equal(parseRoute('#/simulation/strategies').simulationView, 'strategies');
  assert.equal(parseRoute('#/simulation/events').simulationView, 'events');
  assert.equal(parseRoute('#/simulation/scores').simulationView, 'scores');
  assert.equal(parseRoute('#/skills').page, 'skills');
  assert.equal(parseRoute('#/skills?kind=plugin').capabilityKind, 'plugin');
  assert.equal(parseRoute('#/automations').capabilityView, 'plans');
  assert.equal(parseRoute('#/reports').page, 'reports');
  assert.equal(parseRoute('#/research-bots').page, 'research-bots');
  assert.equal(parseRoute('#/fingpt?view=projects').clawView, 'projects');
  assert.equal(parseRoute('#/claw?view=plans').clawView, 'plans');
  assert.equal(parseRoute('#/operations').page, 'operations');
  assert.equal(parseRoute('#/progress').page, 'progress');
  assert.equal(parseRoute('#/history').page, 'history');
  assert.equal(parseRoute('#/account').page, 'account');
});

test('createPhase3ModelBuilders builds JSON-serializable Phase 3 models and wires callbacks', async () => {
  const calls = {
    render: 0,
    loadOperations: 0,
    renameApi: [],
    bindIframe: [],
    pluginSync: 0,
    scenarioClose: 0,
  };
  let historyFilter = '';
  let operationsRange = '7d';
  let success = '';
  const state = {
    route: parseRoute('#/history'),
    detail: { id: 's-1', title: '旧标题', mode: 'fingpt' },
    error: '',
    busy: false,
  };
  const catalog = {
    sessions: [{ id: 's-1', mode: 'fingpt', title: '旧标题', status: 'completed', updated_at: '2026-12-03T08:00:00Z' }],
    deletedSessions: [],
    capabilities: [{ id: 'company-research', kind: 'skill', name: '公司研究', enabled: true, builtin: true, version: 1 }],
    tools: [],
    reportWorkflows: [{ id: 'rep-1', name: 'ETF 周报', status: 'enabled', current_version: 2, delivery_formats: ['docx'] }],
    dataCatalog: { summary: {}, capabilities: [], sources: [] },
    connections: { sources: [] },
    automations: [],
    automationRuns: [],
    deliveryChannels: [],
    errors: {},
  };
  const reactOverlays = {
    rename: { sessionId: 's-1', title: '旧标题', busy: false, error: '' },
    del: null,
    purge: null,
    doc: null,
  };
  const env = installPhase3DomHarness();
  try {
    const builders = createPhase3ModelBuilders({
      root: env.doc.body,
      document: env.doc,
      window: globalThis,
      location: { hash: '#/history' },
      history: { pushState() {}, replaceState() {} },
      api: {
        async rename(id, title) {
          calls.renameApi.push([id, title]);
          return { id, title };
        },
      },
      controller: { setDraft() {} },
      state,
      catalog,
      getPageGeneration: () => 1,
      getSuccess: () => success,
      setSuccess: (v) => { success = v; },
      getHistoryFilter: () => historyFilter,
      setHistoryFilter: (v) => { historyFilter = v; },
      getWorkbenchBusy: () => false,
      setWorkbenchBusy: () => {},
      getWorkbenchQueries: () => [],
      setWorkbenchQueries: () => {},
      workbenchDrafts: new Map(),
      workbenchOwner: () => () => true,
      etfState: { readiness: null, runs: [], result: null },
      getFrameworkState: () => ({ status: 'ready', catalog: { items: [] }, data: goldTestData(), slug: 'gold', error: '' }),
      getFrameworkBot: () => ({ open: false, mode: 'explain', sessionId: '', detail: null, draft: '', busy: false, error: '', errorCode: '' }),
      setFrameworkBot: () => {},
      getCloseFrameworkStream: () => () => {},
      setCloseFrameworkStream: () => {},
      frameworkEmbedBridge: { ready: () => true },
      bindFrameworkIframe: (el, slug, rev) => calls.bindIframe.push([el, slug, rev]),
      loadFrameworkPage: async () => {},
      sendFrameworkQuestion: async () => {},
      verifyFrameworkQuestion: async () => {},
      getAutomationFormOpen: () => false,
      setAutomationFormOpen: () => {},
      getAutomationBusy: () => false,
      getOperationsRange: () => operationsRange,
      setOperationsRange: (v) => { operationsRange = v; },
      operationsData: { usage: { total_tokens: 100 }, tools: { total: 2 }, datahub: { sources: 1 }, services: { status: 'ready' }, storage: { used_bytes: 512 } },
      loadOperations: async () => { calls.loadOperations += 1; },
      getReportWorkflowDetail: () => null,
      getReportPageLoading: () => false,
      getReportPageError: () => '',
      getReportWorkflowBusy: () => false,
      reportWorkflowsAllowed: true,
      loadReportPage: async () => {},
      reportOperations: { async handle() {}, async saveSchedule() {} },
      qaActive: () => false,
      visibleSessions: (list) => list,
      isDossierRoute: (r) => r?.page === 'intel' && r?.intelTab === 'signals',
      render: () => { calls.render += 1; },
      showRoute: async () => {},
      loadCatalog: async () => {},
      loadWorkbench: async () => {},
      closeProjectEditor: () => {},
      safeLog: () => {},
      intelController: {
        state: {
          tab: 'overview',
          entries: {
            overview: {
              data: {
                reading: [{ id: 'ev-bridge-1', title: '算力资本开支验证', impact: 'high' }],
                challenges: [],
                potential: [],
                trading: [],
              },
            },
          },
        },
        cancel() {},
        closeDetail() {},
        async load() {},
      },
      discoveryController: {
        state: {
          horizon: 'medium',
          view: 'news',
          filters: {},
          feed: { news: [{ id: 'th-bridge-1', name: '储能出海', title: '储能海外高增', materials: [] }], events: [] },
        },
        async handle() {},
      },
      hotController: {
        state: { view: 'events', events: [{ id: 'hot-bridge-1', title: '热点验证' }] },
        async action() {},
        async submit() {},
        selectMaterial() {},
      },
      dossierController: {
        state: { mode: 'signals', signals: [{ id: 'sig-bridge-1', summary: '档案信号验证' }] },
        async load() {},
        async loadDetail() {},
        async handle() {},
      },
      eventLabController: { state: { view: 'timeline', events: [], filters: {}, selected: [] }, async handle() {}, async load() {} },
      strategyController: { state: { datasets: [], runs: [], draft: { rules: [] } }, async handle() {} },
      aihotController: { state: { tab: 'daily', editions: [] }, async refresh() {} },
      capabilityController: { state: { view: 'library', kindFilter: 'skill' } },
      capabilityActions: { async handleClick() {}, captureEditor() {} },
      mcpController: { state: {}, async handleClick() {}, async handleSubmit() {} },
      automationForms: { async submit() {} },
      researchBots: { state: { items: [], runs: [], models: [], tools: [], skills: [] }, async activate() {}, async handle() {} },
      clawActions: { workspace: { projects: [] }, async loadProjects() {}, async handleClick() {}, async handleSubmit() {} },
      progress: { controller: { state: { data: { features: [], releases: [] }, loading: false, error: '' }, async load() {} } },
      pluginWorkspace: { sync() { calls.pluginSync += 1; } },
      sessionActions: { sessionMenu: null },
      conversationNavigation: { state: () => null },
      scenarioController: { state: { open: true, items: [], inputs: {} }, close() { calls.scenarioClose += 1; } },
      reactOverlays,
      openSessionOverlayDialog: () => {},
    });

    for (const [label, model] of [
      ['intel', builders.buildIntelModel()],
      ['simulation', builders.buildSimulationModel()],
      ['skills', builders.buildSkillsModel()],
      ['reports', builders.buildReportsModel()],
      ['operations', builders.buildOperationsModel('operations')],
      ['progress', builders.buildProgressModel()],
      ['accountHistory', builders.buildAccountHistoryModel()],
      ['overlays', builders.buildOverlaysModel()],
    ]) {
      assert.doesNotThrow(() => JSON.stringify(model), `${label} model must be JSON-serializable`);
    }

    // Regression guard: createPhase3ModelBuilders.buildIntelModel() must forward controller states to intelWorkspaceModel
    state.route = { page: 'intel', intelTab: 'overview' };
    const builtIntel = builders.buildIntelModel();
    assert.equal(builtIntel.intel?.events?.[0]?.id, 'ev-bridge-1', 'buildIntelModel must forward intelController.state');
    state.route = parseRoute('#/intel/discovery');
    const builtDiscovery = builders.buildIntelModel();
    assert.equal(builtDiscovery.discovery?.themes?.[0]?.id, 'th-bridge-1', 'buildIntelModel must forward discoveryController.state');
    state.route = parseRoute('#/intel/hot');
    const builtHot = builders.buildIntelModel();
    assert.equal(builtHot.hot?.events?.[0]?.canonicalId, 'hot-bridge-1', 'buildIntelModel must forward hotController.state');
    state.route = parseRoute('#/intel/signals');
    const builtDossier = builders.buildIntelModel();
    assert.equal(builtDossier.dossiers?.signals?.[0]?.id, 'sig-bridge-1', 'buildIntelModel must forward dossierController.state');
    state.route = parseRoute('#/history');

    const hist = builders.buildAccountHistoryModel();
    hist.onHistoryFilterChange('旧标题');
    assert.equal(historyFilter, '旧标题');

    const ops = builders.buildOperationsModel('operations');
    ops.onOperationsRangeChange('30d');
    assert.equal(operationsRange, '30d');
    assert.equal(calls.loadOperations, 1);

    const sim = builders.buildSimulationModel();
    const fakeFrame = env.doc.createElement('iframe');
    sim.onBindFrameworkIframe(fakeFrame, 'gold', 'rev-1');
    assert.deepEqual(calls.bindIframe[0], [fakeFrame, 'gold', 'rev-1']);

    const sk = builders.buildSkillsModel();
    sk.onMountPluginHost(env.doc.createElement('div'));
    assert.equal(calls.pluginSync, 1);

    const ov = builders.buildOverlaysModel();
    await ov.onRenameSubmit('新研究标题');
    assert.deepEqual(calls.renameApi, [['s-1', '新研究标题']]);
    assert.equal(state.detail.title, '新研究标题');
    ov.onScenarioClose();
    assert.equal(calls.scenarioClose, 1);
  } finally {
    env.cleanup();
  }
});

test('createWorkbench mounts and switches all Phase 3 workspaces, preserves iframe & plugin leaf, enforces XSS safety, and falls back to LegacyMarkup', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = installPhase3DomHarness();
  try {
    const { createWorkbench } = await import(pathToFileURL(shellDistEntry).href);
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const flush = () => new Promise((r) => setTimeout(r, 30));

    // 1. IntelWorkspace across intel overview + detail drawer, discovery (.d-drawer + .inert + Escape), hot, dossiers, timeline, search, aihot
    const intelCloseCalls = [];
    wb.paint({
      ...makeBaseShell('intel', '#/intel/overview'),
      page: '',
      intel: intelWorkspaceModel({
        route: { page: 'intel', intelTab: 'overview' },
        intelController: {
          state: {
            tab: 'overview',
            detailId: 'ev-1',
            detailKind: 'event',
            detail: {
              event: {
                id: 'ev-1',
                title: '<script>alert(1)</script>算力需求爆发',
                impact: 'high',
              },
              articles: [
                { source: '财联社', url: 'javascript:alert(1)', content: '<img src=x onerror=alert(1)>' },
                { source: '上证报', url: 'https://example.com/ok', content: '安全内容' },
              ],
            },
            entries: {
              overview: {
                data: {
                  reading: [{ id: 'ev-1', title: '算力需求爆发', impact: 'high' }],
                  challenges: [],
                  potential: [],
                  trading: [],
                },
              },
            },
          },
        },
        callbacks: {
          onIntelAction: (action) => intelCloseCalls.push(action),
        },
      }),
    });
    await flush();
    const mainEl = container.querySelector('#main');
    assert.ok(mainEl.querySelector('[data-rwb-react-intel="true"]'));
    assert.ok(mainEl.querySelector('#intel-detail-title'));
    assert.equal(mainEl.querySelectorAll('script').length, 0);
    assert.equal(mainEl.querySelectorAll('img').length, 0);
    const intelLinks = [...container.querySelectorAll('.intel-detail a')];
    assert.equal(intelLinks.length, 1);
    assert.equal(intelLinks[0].getAttribute('href'), 'https://example.com/ok');
    assert.equal(intelLinks[0].getAttribute('rel'), 'noopener noreferrer');

    wb.paint({
      ...makeBaseShell('intel', '#/intel/research-reports'),
      page: '',
      intel: intelWorkspaceModel({
        route: { page: 'intel', intelTab: 'reports' },
        intelController: {
          state: {
            tab: 'reports',
            detailId: 'rep-md-1',
            detailKind: 'report',
            detail: {
              id: 'rep-md-1',
              title: '算力深度研报',
              content: '| 指标 | 数值 |\n| --- | --- |\n| 算力增速 | 45% |',
              processing: { status: 'complete', sections: [] },
            },
            entries: { reports: { data: { items: [{ id: 'rep-md-1', title: '算力深度研报' }] } } },
          },
        },
      }),
    });
    await flush();
    const mdTableScroll = mainEl.querySelector('.intel-document .market-table-scroll');
    assert.ok(mdTableScroll, 'SafeMarkdown table must render .market-table-scroll');
    assert.equal(mdTableScroll.getAttribute('tabindex'), '0');
    assert.equal(mdTableScroll.getAttribute('role'), 'region');
    assert.equal(mdTableScroll.getAttribute('aria-label'), 'Markdown 数据表格');
    assert.ok(mdTableScroll.querySelectorAll('thead th[scope="col"]').length >= 2);

    // Discovery drawer + .inert + Escape + focus restoration
    const discoveryTrigger = env.doc.createElement('button');
    discoveryTrigger.id = 'disc-open-btn';
    env.doc.body.appendChild(discoveryTrigger);
    discoveryTrigger.focus();
    const discActions = [];
    const discState = {
      horizon: 'medium',
      view: 'events',
      feed: {
        feed_id: 'f1',
        news: [],
        events: [{ id: 'th-1', name: '黄金逻辑', title: '黄金供需重塑', category: '宏观', materials: [] }],
      },
      drawer: {
        kind: 'research',
        key: 'k1',
        theme: { id: 'th-1', name: '黄金逻辑', title: '黄金供需重塑', materials: [] },
      },
      researchDrafts: { k1: { key: 'k1', theme_id: 'th-1', target_mode: 'fingpt', question: '分析黄金' } },
      trackDrafts: {},
    };
    wb.paint({
      ...makeBaseShell('intel', '#/intel/discovery'),
      page: '',
      intel: intelWorkspaceModel({
        route: parseRoute('#/intel/discovery'),
        discoveryController: { state: discState },
        callbacks: { onDiscoveryAction: (a) => discActions.push(a) },
      }),
    });
    await flush();
    const dDrawer = container.querySelector('.d-drawer');
    assert.ok(dDrawer);
    assert.ok(container.querySelector('#discovery-drawer-title'));
    assert.equal(container.querySelector('.topbar').inert, true);
    dDrawer.dispatchEvent(new env.Event('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    await flush();
    assert.ok(discActions.includes('close'));
    wb.paint({
      ...makeBaseShell('intel', '#/intel/discovery'),
      page: '',
      intel: intelWorkspaceModel({
        route: parseRoute('#/intel/discovery'),
        discoveryController: { state: { ...discState, drawer: null } },
      }),
    });
    await flush();
    assert.equal(container.querySelector('.topbar').inert, false);
    assert.equal(env.doc.activeElement, discoveryTrigger);

    // Hot, Dossiers (both #/intel/signals & #/assets?view=dossiers), Timeline, Search, AIHot
    for (const [routeHash, selector, extra] of [
      ['#/intel/hot', '[data-hot-workspace]', { hotController: { state: { view: 'events', status: { state: 'initialized' } } } }],
      ['#/intel/signals', '[data-dossier-workspace]', { dossierController: { state: { mode: 'signals', signals: [] } } }],
      ['#/assets?view=dossiers', '[data-dossier-workspace]', { dossierController: { state: { mode: 'dossiers', items: [] } } }],
      ['#/intel/timeline', '[data-event-timeline]', { eventResearch: { state: { view: 'timeline', events: [], filters: {}, selected: [] } } }],
      ['#/intel/search?kind=news', '[data-workbench-search]', {}],
      ['#/aihot/daily', '[data-aihot-page]', { aihotState: { tab: 'daily', editions: [] } }],
    ]) {
      wb.paint({
        ...makeBaseShell(routeHash.startsWith('#/aihot') ? 'aihot' : 'intel', routeHash),
        page: '',
        intel: intelWorkspaceModel({ route: parseRoute(routeHash), ...extra }),
      });
      await flush();
      assert.ok(container.querySelector(selector), `${routeHash} must mount ${selector}`);
      if (routeHash.startsWith('#/intel/search')) {
        assert.ok(container.querySelector('#workbench-query'));
      }
    }

    // 2. SimulationWorkspace: Frameworks hub, native framework iframe stability, ETF, Strategies, Events, Scores
    wb.paint({
      ...makeBaseShell('frameworks', '#/frameworks'),
      page: '',
      simulation: simulationWorkspaceModel({
        route: parseRoute('#/frameworks'),
        frameworkState: { status: 'ready', catalog: { items: [{ slug: 'gold', version: '1.0', status: '可用' }] } },
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-rwb-react-simulation="true"]'));
    assert.ok(container.querySelector('[data-frameworks-hub]'));

    const gold = goldTestData();
    gold.framework.slug = 'gold';
    gold.snapshot.revision = 'a'.repeat(64);
    wb.paint({
      ...makeBaseShell('frameworks', '#/frameworks/gold'),
      page: '',
      simulation: simulationWorkspaceModel({
        route: parseRoute('#/frameworks/gold'),
        frameworkState: { status: 'ready', data: gold },
        frameworkBot: { open: true, mode: 'explain', revision: gold.snapshot.revision, bridgeReady: true, messages: [] },
      }),
    });
    await flush();
    const iframeBefore = container.querySelector('iframe[data-native-framework]');
    assert.ok(iframeBefore);
    assert.ok(container.querySelector('[data-framework-bot-slot]'));

    // Update bot messages while keeping same framework slug -> iframe DOM element MUST remain identical
    wb.paint({
      ...makeBaseShell('frameworks', '#/frameworks/gold'),
      page: '',
      simulation: simulationWorkspaceModel({
        route: parseRoute('#/frameworks/gold'),
        frameworkState: { status: 'ready', data: gold },
        frameworkBot: {
          open: true,
          mode: 'explain',
          revision: gold.snapshot.revision,
          bridgeReady: true,
          messages: [{ id: 'm1', role: 'assistant', text: '增量解释' }],
        },
      }),
    });
    await flush();
    assert.equal(container.querySelector('iframe[data-native-framework]'), iframeBefore);

    for (const [hash, selector] of [
      ['#/simulation/etf-legacy', '[data-etf-workspace]'],
      ['#/simulation/strategies', '[data-strategy-validation]'],
      ['#/simulation/events', '[data-event-lab]'],
      ['#/simulation/scores', '[data-event-score]'],
    ]) {
      wb.paint({
        ...makeBaseShell('simulation', hash),
        page: '',
        simulation: simulationWorkspaceModel({
          route: parseRoute(hash),
          etfState: { readiness: { gaps: [] }, runs: [] },
          strategyController: { state: { datasets: [], runs: [], draft: { rules: [] } } },
          eventResearch: {
            state: {
              view: hash.endsWith('scores') ? 'scores' : 'events',
              events: [],
              studies: [{ id: 'st-1', title: '事件研究' }],
              filters: {},
              selected: [],
            },
          },
        }),
      });
      await flush();
      assert.ok(container.querySelector(selector), `${hash} must render ${selector}`);
    }

    // 3. SkillsWorkspace (incl. native React PluginsSettingsTab) & ReportsWorkspace
    wb.paint({
      ...makeBaseShell('skills', '#/skills?kind=plugin'),
      page: '',
      skills: skillsWorkspaceModel({
        route: parseRoute('#/skills?kind=plugin'),
        catalog: { capabilities: [], tools: [], reportWorkflows: [], dataCatalog: {}, connections: {} },
        callbacks: {},
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-rwb-react-skills="true"]'));
    const pluginHost = container.querySelector('[data-plugin-workspace]');
    assert.ok(pluginHost);
    assert.equal(pluginHost.getAttribute('data-rwb-react-plugins'), 'true', '[data-plugin-workspace] must be owned by native React PluginsSettingsTab');

    wb.paint({
      ...makeBaseShell('reports', '#/reports'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports'),
        reportWorkspace: {
          allowed: true,
          items: [
            {
              id: 'rep-1',
              name: '<script>alert(1)</script>ETF周报',
              status: 'enabled',
              current_version: 2,
              delivery_formats: ['docx'],
            },
          ],
        },
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-rwb-react-reports="true"]'));
    assert.ok(container.querySelector('[data-report-workspace]'));
    const reportNav = container.querySelector('[data-report-nav-shell]');
    assert.ok(reportNav);
    const reportSearchTrigger = reportNav.querySelector('[data-report-search-trigger]');
    if (reportSearchTrigger) {
      reportSearchTrigger.click();
      await flush();
    }
    assert.ok(reportNav.querySelector('input[aria-label="搜索报告和期次"]'));
    assert.equal(container.querySelector('#main').querySelectorAll('script').length, 0);

    // 4. OperationsWorkspace (research-bots, claw-views WITHOUT data-rwb-react-fingpt, operations)
    for (const [section, hash, expectedAttr, expectedChild] of [
      ['research-bots', '#/research-bots', 'data-rwb-react-operations', '[data-research-bots]'],
      ['claw-views', '#/fingpt?view=projects', 'data-rwb-react-claw-views', '[data-claw-projects]'],
      ['operations', '#/operations', 'data-rwb-react-operations', '[data-operations-workspace]'],
    ]) {
      wb.paint({
        ...makeBaseShell(section === 'claw-views' ? 'fingpt' : section, hash),
        page: '',
        operations: operationsWorkspaceModel({
          section,
          route: parseRoute(hash),
          catalog: { capabilities: [], tools: [], automations: [], automationRuns: [] },
          researchBotsState: { items: [], runs: [], models: [], tools: [], skills: [] },
          clawWorkspace: { projects: [{ id: 'p-1', name: '项目A' }] },
          operationsData: { usage: { total_tokens: 10 }, tools: { total: 1 }, datahub: { sources: 1 }, services: { status: 'ready' }, storage: { used_bytes: 100 } },
        }),
      });
      await flush();
      assert.ok(container.querySelector(`[${expectedAttr}="true"]`), `${section} must mount ${expectedAttr}`);
      assert.ok(container.querySelector(expectedChild), `${section} must render ${expectedChild}`);
      assert.equal(container.querySelector('[data-rwb-react-fingpt="true"]'), null, 'OperationsWorkspace must never emit data-rwb-react-fingpt');
    }

    // 4b. Claw schedules (#/claw?view=plans) table keyboard accessibility
    wb.paint({
      ...makeBaseShell('claw', '#/claw?view=plans'),
      page: '',
      operations: operationsWorkspaceModel({
        section: 'claw-views',
        route: parseRoute('#/claw?view=plans'),
        catalog: {
          capabilities: [],
          tools: [],
          automations: [
            {
              id: 'auto-1',
              name: '每日收盘跟踪',
              target_id: 'company-research',
              target_version: 2,
              schedule: { kind: 'daily', hour: 16, minute: 0 },
              enabled: true,
            },
          ],
          automationRuns: [],
        },
        researchBotsState: { items: [], runs: [], models: [], tools: [], skills: [] },
        clawWorkspace: { projects: [{ id: 'p-1', name: '项目A' }] },
      }),
    });
    await flush();
    const clawScheduleScroll = container.querySelector('[data-claw-schedules] .market-table-scroll');
    assert.ok(clawScheduleScroll, 'Claw schedules must render .market-table-scroll');
    assert.equal(clawScheduleScroll.getAttribute('tabindex'), '0');
    assert.equal(clawScheduleScroll.getAttribute('role'), 'region');
    assert.equal(clawScheduleScroll.getAttribute('aria-label'), '已确认日程');
    assert.equal(clawScheduleScroll.querySelectorAll('thead th[scope="col"]').length, 6);

    // 5. ProgressWorkspace & AccountHistoryWorkspace
    wb.paint({
      ...makeBaseShell('progress', '#/progress'),
      page: '',
      progress: progressWorkspaceModel({
        route: parseRoute('#/progress'),
        progressState: {
          data: {
            features: [{ id: 'f1', title: 'Phase 3', module: 'UI', status: 'delivered', summary: '完成', updated: '2026-12-03', link: 'javascript:alert(1)' }],
            releases: [],
          },
          loading: false,
          error: '',
        },
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-rwb-react-progress="true"]'));
    assert.ok(container.querySelector('[data-progress-workspace]'));
    assert.equal(container.querySelector('a[href^="javascript:"]'), null);

    wb.paint({
      ...makeBaseShell('history', '#/history'),
      page: '',
      accountHistory: accountHistoryWorkspaceModel({
        section: 'history',
        route: parseRoute('#/history'),
        sessions: [{ id: 's-1', mode: 'fingpt', title: '<img src=x>安全历史', status: 'completed', updated_at: '2026-12-03T08:00:00Z' }],
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-rwb-react-account-history="true"]'));
    assert.ok(container.querySelector('[data-history-workspace]'));
    assert.equal(container.querySelector('#main').querySelectorAll('img').length, 0);

    wb.paint({
      ...makeBaseShell('account', '#/account'),
      page: '',
      accountHistory: accountHistoryWorkspaceModel({
        section: 'account',
        route: parseRoute('#/account'),
        account: { id: 'u-1', username: 'alice', role: 'admin', display_name: 'Alice' },
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-account-profile]'));

    // 6. OverlaysHost: Rename modal + Scenario drawer (.inert, Escape, focus restore)
    const renamed = [];
    const scenarioClosed = [];
    const overlayTrigger = env.doc.createElement('button');
    overlayTrigger.id = 'ov-trigger';
    env.doc.body.appendChild(overlayTrigger);

    // 6a. Rename modal submit
    wb.paint({
      ...makeBaseShell('history', '#/history'),
      page: '',
      accountHistory: accountHistoryWorkspaceModel({ section: 'account', route: parseRoute('#/account'), account: { id: 'u-1', username: 'alice' } }),
      overlaysProps: overlaysHostModel({
        renameDialog: { open: true, sessionId: 's-1', title: '初始标题', busy: false },
        onRenameSubmit: (title) => renamed.push(title),
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-rwb-react-overlays="true"]'));
    assert.ok(container.querySelector('#rename-form #rename-title'));
    container.querySelector('#rename-form').dispatchEvent(new env.Event('submit', { bubbles: true, cancelable: true }));
    await flush();
    assert.deepEqual(renamed, ['初始标题']);

    // Close rename modal before testing Scenario drawer focus restore
    wb.paint({
      ...makeBaseShell('history', '#/history'),
      page: '',
      accountHistory: accountHistoryWorkspaceModel({ section: 'account', route: parseRoute('#/account'), account: { id: 'u-1', username: 'alice' } }),
      overlaysProps: overlaysHostModel({}),
    });
    await flush();

    // 6b. Scenario drawer (.inert, Escape, focus restore)
    overlayTrigger.focus();
    wb.paint({
      ...makeBaseShell('history', '#/history'),
      page: '',
      accountHistory: accountHistoryWorkspaceModel({ section: 'account', route: parseRoute('#/account'), account: { id: 'u-1', username: 'alice' } }),
      overlaysProps: overlaysHostModel({
        scenarioState: {
          open: true,
          selected: 'sc-1',
          query: '',
          items: [{ id: 'sc-1', name: '公司研究场景', coverage: [], steps: [], examples: [], expected_artifacts: [], required_inputs: [], capabilities: [] }],
          inputs: { subject: { kind: 'stock', identity: '600519.SH' }, as_of: '2026-12-03', question: '', material_ids: [] },
        },
        onScenarioClose: () => scenarioClosed.push(true),
      }),
    });
    await flush();
    const scenarioPanel = container.querySelector('.scenario-panel');
    assert.ok(scenarioPanel);
    assert.equal(container.querySelector('.app-shell').inert, true);
    scenarioPanel.dispatchEvent(new env.Event('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    await flush();
    assert.equal(scenarioClosed.length, 1);

    wb.paint({
      ...makeBaseShell('history', '#/history'),
      page: '',
      accountHistory: accountHistoryWorkspaceModel({ section: 'account', route: parseRoute('#/account'), account: { id: 'u-1', username: 'alice' } }),
      overlaysProps: overlaysHostModel({}),
    });
    await flush();
    assert.equal(container.querySelector('.app-shell').inert, false);
    assert.ok(env.doc.activeElement === overlayTrigger, 'Scenario drawer close must restore focus to trigger');

    // 7. LegacyMarkup fallback when Phase 3 props omitted + preserveFinGPT keeps .fingpt-native-frame
    wb.paint({
      ...makeBaseShell('legacy', '#/legacy'),
      page: '<div data-legacy-fallback="ok">legacy</div>',
    });
    await flush();
    assert.ok(container.querySelector('.page-content').innerHTML.includes('data-legacy-fallback="ok"'));

    wb.paint({
      ...makeBaseShell('fingpt', '#/fingpt'),
      preserveFinGPT: true,
      page: '<div class="fingpt-native-frame" data-native="keep">WeKnora</div>',
      fingpt: { page: 'fingpt', accountNamespace: 'a1', title: 'FinGPT', sessions: [], messages: [], model: 'm', modelOptions: [], researchDepth: 'quick', researchDepthOptions: [], researchAsOf: '', researchSourceScope: 'datahub', researchSourceOptions: [], quickSkills: [], slashItems: [], clawCommandItems: [] },
    });
    await flush();
    const pageContent = container.querySelector('.page-content');
    assert.ok(pageContent.innerHTML.includes('fingpt-native-frame'));
    const nativeFrameBefore = pageContent.querySelector('.fingpt-native-frame');
    assert.ok(nativeFrameBefore, 'DOMParser path must mount .fingpt-native-frame element');
    assert.equal(nativeFrameBefore.getAttribute('data-native'), 'keep');
    wb.paint({
      ...makeBaseShell('fingpt', '#/fingpt'),
      preserveFinGPT: true,
      page: '<div class="fingpt-native-frame" data-native="replaced">WeKnora2</div>',
      fingpt: { page: 'fingpt', accountNamespace: 'a1', title: 'FinGPT', sessions: [], messages: [], model: 'm', modelOptions: [], researchDepth: 'quick', researchDepthOptions: [], researchAsOf: '', researchSourceScope: 'datahub', researchSourceOptions: [], quickSkills: [], slashItems: [], clawCommandItems: [] },
    });
    await flush();
    assert.ok(container.querySelector('.fingpt-native-frame') === nativeFrameBefore, 'preserveFinGPT must not overwrite existing .fingpt-native-frame');
    assert.equal(nativeFrameBefore.getAttribute('data-native'), 'keep');
  } finally {
    env.cleanup();
  }
});
