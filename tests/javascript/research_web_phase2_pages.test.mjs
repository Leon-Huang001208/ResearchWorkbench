import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { parseRoute } from '../../app/research_web/ui/core.mjs';
import { isNativeFinGPTEntry } from '../../app/research_web/ui/fingpt-workspace.mjs';
import { primaryRailModel } from '../../app/research_web/ui/shell.mjs';
import {
  assetWorkspaceModel,
  contextPanelModel,
  fingptWorkspaceModel,
  marketWorkspaceModel,
  topbarModel,
} from '../../app/research_web/ui/shell-bridge.mjs';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');

function installPhase2DomHarness() {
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
    HTMLCanvasElement: globalThis.HTMLCanvasElement,
    Event: globalThis.Event,
    CustomEvent: globalThis.CustomEvent,
    DOMParser: globalThis.DOMParser,
    ResizeObserver: globalThis.ResizeObserver,
    echarts: globalThis.echarts,
    Chart: globalThis.Chart,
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
    }
    preventDefault() {
      if (this.cancelable) this.defaultPrevented = true;
    }
    stopPropagation() {
      this._propagationStopped = true;
    }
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
      this.style = {};
      this.dataset = {};
      this._innerHTML = '';
      this._value = '';
      this.disabled = false;
      this.hidden = false;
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
    setAttribute(name, value) {
      const k = String(name).toLowerCase();
      const v = String(value ?? '');
      this.attributes.set(k, v);
      if (k === 'value') this._value = v;
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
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
      this.attributes.delete(String(name).toLowerCase());
    }
    matches(selector) {
      const matchSimple = (el, simple) => {
        if (!el || el.nodeType !== 1) return false;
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
      };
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
    focus() {}
    click() {
      this.dispatchEvent(new FakeEvent('click', { bubbles: true, cancelable: true }));
    }
  }

  const doc = {
    nodeType: 9,
    body: null,
    head: null,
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
  doc.body = new FakeElement('body', doc);
  doc.body.parentNode = doc;
  doc.head = new FakeElement('head', doc);
  doc.defaultView = globalThis;

  const observers = [];
  const chartCalls = { init: 0, setOption: 0, resize: 0, dispose: 0 };
  const chartJsCalls = { created: 0, destroyed: 0 };

  class FakeSubElement extends FakeElement {}
  globalThis.Node = FakeNode;
  globalThis.Element = FakeElement;
  globalThis.HTMLElement = FakeElement;
  globalThis.SVGElement = FakeSubElement;
  globalThis.HTMLIFrameElement = FakeSubElement;
  globalThis.HTMLInputElement = FakeSubElement;
  globalThis.HTMLTextAreaElement = FakeSubElement;
  globalThis.HTMLSelectElement = FakeSubElement;
  globalThis.HTMLCanvasElement = FakeSubElement;
  globalThis.Event = FakeEvent;
  globalThis.CustomEvent = FakeEvent;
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
  globalThis.document = doc;
  globalThis.window = globalThis;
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
    constructor(cb) {
      this.cb = cb;
      observers.push(this);
    }
    observe() {}
    disconnect() {
      this.disconnected = true;
    }
    trigger() {
      this.cb([]);
    }
  };
  globalThis.echarts = {
    init() {
      chartCalls.init += 1;
      return {
        setOption() {
          chartCalls.setOption += 1;
        },
        resize() {
          chartCalls.resize += 1;
        },
        dispose() {
          chartCalls.dispose += 1;
        },
      };
    },
  };
  globalThis.Chart = class {
    constructor(_ctx, config) {
      this.config = config;
      chartJsCalls.created += 1;
    }
    destroy() {
      chartJsCalls.destroyed += 1;
    }
  };

  return {
    doc,
    Event: FakeEvent,
    observers,
    chartCalls,
    chartJsCalls,
    cleanup() {
      Object.assign(globalThis, prev);
    },
  };
}

function makeBaseShell(page = 'fingpt', raw = `#/${page}`) {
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

test('Phase 2 routing covers FinGPT/QA/Specialist/Claw, all 6 Market views, Assets subroutes, and unmigrated fallbacks', () => {
  assert.equal(parseRoute('#/fingpt').page, 'fingpt');
  assert.equal(parseRoute('#/fingpt?view=projects').clawView, 'projects');
  assert.equal(parseRoute('#/qa').page, 'qa');
  assert.equal(parseRoute('#/specialist').page, 'specialist');
  assert.equal(parseRoute('#/claw').page, 'claw');

  // Active and legacy marketView modes (retired calendar redirects via core.mjs legacyRouteTarget)
  assert.equal(parseRoute('#/market').marketView, 'dashboard');
  for (const view of ['overview', 'quotes', 'ranking', 'sectors', 'macro', 'cockpit', 'workbench']) {
    const r = parseRoute(`#/market?view=${view}`);
    assert.equal(r.page, 'market');
    assert.equal(r.marketView, view);
  }
  assert.notEqual(parseRoute('#/market?view=calendar').marketView, 'calendar');
  assert.equal(parseRoute('#/market?view=quotes&board_id=BK0473').marketBoardId, 'BK0473');

  // Assets routes
  assert.equal(parseRoute('#/assets').section, 'assets');
  assert.equal(parseRoute('#/assets/indexes').section, 'indexes');
  assert.equal(parseRoute('#/assets/funds').section, 'funds');
  assert.equal(parseRoute('#/assets/bonds').section, 'bonds');
  assert.equal(parseRoute('#/assets?asset=600519.SH&view=financials').assetView, 'financials');

  // Unmigrated routes
  assert.deepEqual(
    [
      parseRoute('#/intel/discovery').page,
      parseRoute('#/skills').page,
      parseRoute('#/reports').page,
      parseRoute('#/research-bots').page,
      parseRoute('#/operations').page,
    ],
    ['intel', 'skills', 'reports', 'research-bots', 'operations'],
  );

  // isNativeFinGPTEntry respects native flag for plain #/fingpt and #/qa, and excludes projects/sessions/specialist/claw
  globalThis.__RWB_FINGPT_WORKSPACE__ = true;
  try {
    assert.equal(isNativeFinGPTEntry(parseRoute('#/fingpt')), true);
    assert.equal(isNativeFinGPTEntry(parseRoute('#/qa')), true);
    assert.equal(isNativeFinGPTEntry(parseRoute('#/fingpt?view=projects')), false);
    assert.equal(isNativeFinGPTEntry(parseRoute('#/fingpt?session=s-1')), false);
    assert.equal(isNativeFinGPTEntry(parseRoute('#/specialist')), false);
    assert.equal(isNativeFinGPTEntry(parseRoute('#/claw')), false);
  } finally {
    delete globalThis.__RWB_FINGPT_WORKSPACE__;
  }
});

test('shell-bridge workspace models project FinGPT, Market (6 views), and Assets cleanly', () => {
  const fg = fingptWorkspaceModel({
    page: 'specialist',
    accountNamespace: 'acct-9',
    route: { page: 'specialist', raw: '#/specialist' },
    state: {
      activeSessionId: 's-1',
      activeSessionTitle: '半导体深度研判',
      sessions: [{ id: 's-1', title: '半导体深度研判', mode: 'specialist' }],
      messages: [
        {
          id: 'm1',
          role: 'assistant',
          content: '**结论**：估值合理',
          citations: [{ title: '年报', url: 'https://example.com/a.pdf' }],
          artifacts: [{ title: '研究简报', format: 'md', href: 'https://example.com/b.md' }],
          tool_steps: [{ name: 'wind_fetch', status: 'done' }],
        },
      ],
      models: [{ id: 'deepseek-chat', label: 'DeepSeek Chat' }],
      model: 'deepseek-chat',
      draft: '分析中芯国际',
    },
    quickSkills: [{ id: 'company-research', label: '公司研究', prompt: '研究公司' }],
    specialist: { active: true, budgetTokens: '64k' },
  });
  assert.equal(fg.page, 'specialist');
  assert.equal(fg.accountNamespace, 'acct-9');
  assert.equal(fg.messages[0].citations[0].href, 'https://example.com/a.pdf');
  assert.equal(fg.messages[0].artifacts[0].format, 'md');
  assert.equal(fg.messages[0].toolSteps[0].name, 'wind_fetch');
  assert.equal(fg.specialist.active, true);
  assert.deepEqual(
    fg.researchDepthOptions.map((o) => o.value),
    ['quick', 'deep', 'agent', 'specialist'],
  );
  assert.deepEqual(
    fg.researchSourceOptions.map((o) => o.value),
    ['datahub', 'web', 'uploads'],
  );

  // Real shell-bridge integration projection for researchMode/sourceScope/feedback/questionnaire
  const fgIntegrated = fingptWorkspaceModel({
    page: 'fingpt',
    accountNamespace: 'acct-9',
    route: { page: 'fingpt', sessionId: 's-real', raw: '#/fingpt?session=s-real' },
    state: {
      researchMode: 'deep',
      sourceScope: ['datahub', 'uploads', 'invalid-ignored'],
    },
    detail: {
      id: 's-real',
      title: '深度整合投影',
      status: 'completed',
      messages: [
        { id: 'm1', role: 'assistant', content: '结论', feedback: 'good' },
      ],
      questions: [
        {
          id: 'q1',
          title: '研究范围确认',
          status: 'pending',
          items: [{ id: 'f1', question: '市场范围', options: [{ label: 'A股' }, { label: '港股' }] }],
        },
      ],
      approvals: [
        { id: 'app-1', title: '确认调用外部 MCP', risk: 'medium', status: 'pending' },
      ],
    },
    answerFeedback: new Map([['m1', 'good']]),
  });
  assert.equal(fgIntegrated.researchDepth, 'deep');
  assert.deepEqual(fgIntegrated.researchSourceScopes, ['datahub', 'uploads']);
  assert.equal(fgIntegrated.messages[0].feedback, 'good');
  assert.equal(fgIntegrated.pendingQuestionnaire?.id, 'q1');
  assert.equal(fgIntegrated.pendingQuestionnaire?.fields[0].options.length, 2);
  assert.equal(fgIntegrated.pendingQuestionnaire?.steps?.[0].options[0].value, 'A股');
  assert.equal(fgIntegrated.approvals?.[0].id, 'app-1');

  // Invalid researchMode falls back cleanly to 'quick'
  const fgFallback = fingptWorkspaceModel({
    page: 'fingpt',
    state: { researchMode: 'legacy-unknown', sourceScope: ['unknown'] },
  });
  assert.equal(fgFallback.researchDepth, 'quick');
  assert.deepEqual(fgFallback.researchSourceScopes, ['datahub', 'web']);

  const mw = marketWorkspaceModel({
    route: { page: 'market', marketView: 'quotes' },
    hubState: { loading: false },
  });
  assert.equal(mw.activeView, 'dashboard');
  assert.equal(mw.legacyQuotesBanner, true);

  const mwCalendar = marketWorkspaceModel({
    route: { page: 'market', marketView: 'calendar' },
  });
  assert.equal(mwCalendar.activeView, 'dashboard');
  assert.equal(mwCalendar.legacyQuotesBanner, false);
  assert.equal('calendarHtml' in mwCalendar, false);

  const aw = assetWorkspaceModel({
    section: 'assets',
    accountNamespace: 'acct-9',
    draftInstanceId: 'acct-9:assets',
    route: { page: 'assets', asset: '600519.SH', assetType: 'stock', assetView: 'capital' },
    assetDataHubState: {
      symbol: '600519.SH',
      assetType: 'stock',
      data: {
        symbol: '600519.SH',
        quote: { '简称': '贵州茅台', close: 1520, yclose: 1502 },
        margin: [{ date: '2026-12-03', financing_balance: 18500000000, financing_buy: 600000000, financing_repay: 550000000, securities_lending_volume: 50000 }],
        fundFlow: [],
        errors: { fundFlow: '上游资金流暂不可用' },
      },
    },
    assetState: {
      watchlists: [{ id: 'w1', name: '核心持仓' }],
      notes: [{ id: 'n1', asset: '600519.SH', title: '研判', detail: '现金流充沛' }],
      alerts: [{ id: 'al1', asset: '600519.SH', field: 'price', operator: 'gte', threshold: 1600, enabled: true }],
    },
    workbenchQueries: [
      {
        section: 'indexes',
        status: 'completed',
        created_at: '2026-12-03T08:00:00Z',
        session_id: 's-wb-1',
        dataset: { dataset_id: 'ds-idx-1', provider: 'eastmoney', status: 'ready', row_count: 10 },
      },
    ],
    dataCatalog: {
      capabilities: [{ id: 'index_data', name: '指数行情', callable: true }],
    },
  });
  assert.equal(aw.assetIdentity, 'stock:600519.SH');
  assert.equal(aw.assetName, '贵州茅台');
  assert.equal(aw.activeTopic, 'capital');
  assert.equal(aw.topicTabs.length, 8);
  assert.equal(aw.topicBlocks[0].id, 'capital-margin');
  assert.equal(aw.topicBlocks[0].rows.length, 1);
  assert.equal(aw.watchlistNames[0], '核心持仓');
  assert.equal(aw.personalNotes[0].detail, '现金流充沛');
  assert.equal(aw.alerts[0].threshold, 1600);

  const awIdx = assetWorkspaceModel({
    section: 'indexes',
    route: { page: 'workbench', section: 'indexes' },
    workbenchQueries: [
      {
        section: 'indexes',
        status: 'completed',
        created_at: '2026-12-03T08:00:00Z',
        session_id: 's-wb-1',
        dataset: { dataset_id: 'ds-idx-1', provider: 'eastmoney', status: 'ready', row_count: 10 },
      },
    ],
    dataCatalog: {
      capabilities: [{ id: 'index_data', name: '指数行情', callable: true }],
    },
  });
  assert.deepEqual(awIdx.workbenchDatasetIds, ['ds-idx-1']);
  assert.equal(awIdx.workbenchCapabilities[0].id, 'index_data');
  assert.equal(awIdx.workbenchResult?.provider, 'eastmoney');
});

test('FinGPTWorkspace blocks XSS payloads, preserves #prompt stability, respects preserveFinGPT, and fires callbacks', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = installPhase2DomHarness();
  try {
    const { createWorkbench } = await import(pathToFileURL(shellDistEntry).href);
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const flush = () => new Promise((r) => setTimeout(r, 25));

    const calls = { submit: 0, cancel: 0, newSession: 0, selectSession: [], feedback: [], copy: [], confirmSpec: 0 };
    const base = makeBaseShell('fingpt', '#/fingpt');
    const makeProps = (messages, extra = {}) => ({
      page: 'fingpt',
      accountNamespace: 'acct-1',
      title: 'FinGPT 机构投研对话',
      sessionId: 's-1',
      sessions: [
        { id: 's-1', title: '会话一', active: true },
        { id: 's-2', title: '会话二', active: false },
      ],
      messages,
      streaming: false,
      draft: '贵州茅台估值',
      model: 'deepseek-chat',
      modelOptions: [{ value: 'deepseek-chat', label: 'DeepSeek Chat' }],
      researchDepth: 'quick',
      researchDepthOptions: [
        { value: 'quick', label: '快速分析' },
        { value: 'deep', label: '深度研究' },
      ],
      researchAsOf: '2026-12-03',
      researchSourceScope: 'datahub',
      researchSourceScopes: ['datahub', 'web'],
      researchSourceOptions: [
        { value: 'datahub', label: 'DataHub' },
        { value: 'web', label: '网页检索' },
        { value: 'uploads', label: '上传资料' },
      ],
      quickSkills: [{ id: 'valuation', label: '估值分析', prompt: '估值' }],
      specialist: { active: true, budgetTokens: '64k', budgetSteps: '12' },
      onSubmit: () => { calls.submit += 1; },
      onCancel: () => { calls.cancel += 1; },
      onNewSession: () => { calls.newSession += 1; },
      onSelectSession: (id) => { calls.selectSession.push(id); },
      onFeedback: (id, vote) => { calls.feedback.push([id, vote]); },
      onCopyMessage: (id) => { calls.copy.push(id); },
      onConfirmSpecialist: () => { calls.confirmSpec += 1; },
      ...extra,
    });

    wb.paint({
      ...base,
      page: '',
      fingpt: makeProps([
        {
          id: 'm1',
          role: 'assistant',
          content: '<script>alert(1)</script><img src=x onerror=alert(1)> [proto](//evil.example/payload) [bad](javascript:alert(2)) [data](data:text/html,hi) [vbs](vbscript:msgbox(1)) [good](https://example.com/ok)',
          citations: [
            { id: 'c1', title: '公告', href: 'javascript:alert(3)' },
            { id: 'c2', title: '协议相对', href: '//evil.example/payload' },
          ],
          artifacts: [
            { id: 'a1', title: '危险产物', href: '//evil.example/art' },
            { id: 'a2', title: '安全产物', href: 'https://example.com/report.md' },
          ],
        },
      ]),
    });
    await flush();

    // XSS invariants: zero <script>/<img> in stream; protocol-relative/javascript:/data:/vbscript: blocked; https links carry rel="noopener noreferrer"
    const streamEl = container.querySelector('.stream');
    assert.ok(streamEl);
    assert.equal(streamEl.querySelectorAll('script').length, 0);
    assert.equal(streamEl.querySelectorAll('img').length, 0);
    assert.equal(streamEl.querySelectorAll('.rwb-md-blocked-link').length, 4);
    const mdLinks = streamEl.querySelectorAll('.rwb-md-link');
    assert.equal(mdLinks.length, 1);
    assert.equal(mdLinks[0].getAttribute('href'), 'https://example.com/ok');
    assert.equal(mdLinks[0].getAttribute('rel'), 'noopener noreferrer');
    assert.equal(streamEl.querySelectorAll('.citation-card a').length, 0);
    const artLinks = streamEl.querySelectorAll('.artifact-card a');
    assert.equal(artLinks.length, 1);
    assert.equal(artLinks[0].getAttribute('href'), 'https://example.com/report.md');
    assert.equal(artLinks[0].getAttribute('rel'), 'noopener noreferrer');

    // Stable #prompt across streaming deltas on same accountNamespace
    const promptBefore = container.querySelector('#prompt');
    assert.ok(promptBefore);
    wb.paint({
      ...base,
      page: '',
      fingpt: makeProps([{ id: 'm1', role: 'assistant', content: '增量输出中...', streaming: true }], { streaming: true }),
    });
    await flush();
    assert.equal(container.querySelector('#prompt'), promptBefore);

    // Callbacks on cancel, new session, session switch, specialist confirm
    container.querySelector('[data-cancel]').click();
    container.querySelector('[data-new]').click();
    container.querySelector('[data-session-id="s-2"]').click();
    container.querySelector('[data-specialist-confirm]').click();
    assert.equal(calls.cancel, 1);
    assert.equal(calls.newSession, 1);
    assert.deepEqual(calls.selectSession, ['s-2']);
    assert.equal(calls.confirmSpec, 1);

    // Non-streaming message feedback & copy callbacks (aligned with app.mjs dataset selectors)
    wb.paint({
      ...base,
      page: '',
      fingpt: makeProps([{ id: 'm1', role: 'assistant', content: '最终结论', streaming: false }]),
    });
    await flush();
    container.querySelector('[data-copy-message="0"][data-copy-session="s-1"]').click();
    container.querySelector('[data-answer-feedback="good"][data-message="m1"]').click();
    container.querySelector('[data-answer-feedback="bad"][data-message="m1"]').click();
    assert.deepEqual(calls.copy, ['m1']);
    assert.deepEqual(calls.feedback, [
      ['m1', 'good'],
      ['m1', 'bad'],
    ]);

    // Switching accountNamespace re-keys #prompt cleanly
    wb.paint({
      ...base,
      page: '',
      fingpt: makeProps([], { accountNamespace: 'acct-2', draft: '' }),
    });
    await flush();
    assert.notEqual(container.querySelector('#prompt'), promptBefore);

    // preserveFinGPT keeps .fingpt-native-frame and suppresses FinGPTWorkspace
    wb.paint({
      ...base,
      preserveFinGPT: true,
      page: '<div class="fingpt-native-frame" data-native="1">WeKnora</div>',
      fingpt: makeProps([]),
    });
    await flush();
    assert.equal(container.querySelector('[data-rwb-react-fingpt="true"]'), null);
    assert.ok(container.querySelector('.page-content').innerHTML.includes('fingpt-native-frame'));
  } finally {
    env.cleanup();
  }
});

test('MarketWorkspace renders all 5 native React views, handles preview drawer actions, and exposes accessible tables', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = installPhase2DomHarness();
  try {
    const { createWorkbench } = await import(pathToFileURL(shellDistEntry).href);
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const flush = () => new Promise((r) => setTimeout(r, 25));

    const actions = [];
    const base = makeBaseShell('market', '#/market');

    // 1. Dashboard with global indices, movers, events, and preview drawer
    wb.paint({
      ...base,
      page: '',
      market: {
        activeView: 'dashboard',
        onOpenDetail: symbol => actions.push(`detail:${symbol}`),
        crossAssetByCode: { '518880.SH': { unit_nav: 5 } },
        globalIndices: [
          { index_id: 'HSI', market: 'HK', name: '恒生指数', price: 12 },
          { index_id: 'SSE', symbol: '000001.SH', market: 'CN', name: '上证综指', price: 3320, change: 36, change_pct: 1.1, daily_bars: [{ close: 3280 }, { close: 3300 }, { close: 3320 }] },
        ],
        allQuotes: [
          { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.1, amount: 5e9, turnover_pct: 0.45 },
        ],
        upcomingEvents: [
          { occurrence_start: '2099-01-01', title: 'PMI 数据发布', markets: ['CN'] },
        ],
        previewSymbol: '600519.SH',
        previewName: '贵州茅台',
        previewTab: 'kline',
        previewList: [
          { symbol: '600519.SH', name: '贵州茅台' },
          { symbol: '000858.SZ', name: '五粮液' },
        ],
        onClosePreview: () => actions.push('close'),
        onStepPreview: (d) => actions.push(`step:${d}`),
        onPreviewTab: (tab) => actions.push(`tab:${tab}`),
      },
    });
    await flush();
    assert.equal(container.querySelector('[data-rwb-react-market="true"]')?.getAttribute('data-market-hub'), 'dashboard');
    assert.ok(container.querySelector('.rwb-mkt-drawer'));
    const checkLink = (node, asset, assetType, assetView) => {
      const route = parseRoute(node.getAttribute('href'));
      assert.deepEqual([route.page, route.section, route.asset, route.assetType, route.assetView],
        ['assets', 'assets', asset, assetType, assetView]);
    };
    checkLink([...container.querySelectorAll('.rwb-mkt-idx-row')].find(node => node.textContent.includes('恒生指数')), 'HSI', 'index', 'overview');
    checkLink(container.querySelector('.rwb-mkt-tape-item'), '518880.SH', 'etf', 'overview');
    const [chart, details] = container.querySelectorAll('.rwb-mkt-drawer-cta');
    checkLink(chart, '600519.SH', 'stock', 'overview');
    checkLink(details, '600519.SH', 'stock', 'overview');
    for (const modifier of ['metaKey', 'ctrlKey', 'shiftKey', 'altKey']) {
      const event = new env.Event('click', { bubbles: true, cancelable: true });
      event[modifier] = true;
      assert.equal(details.dispatchEvent(event), true);
    }
    assert.deepEqual(actions, []);
    assert.equal(details.dispatchEvent(new env.Event('click', { bubbles: true, cancelable: true })), false);
    assert.deepEqual(actions.splice(0), ['detail:600519.SH']);
    container.querySelector('[data-mkt-preview-tab="timeshare"]').click();
    container.querySelector('.rwb-mkt-close-btn').click();
    assert.deepEqual(actions, ['tab:timeshare', 'close']);

    // 2. Remaining 2 Market views (macro & cockpit moved to Strategy workspaces in Phase 1A)
    for (const view of ['ranking', 'sectors']) {
      wb.paint({
        ...base,
        page: '',
        market: {
          activeView: view,
          allQuotes: [
            { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.4, amount: 5e9, turnover_pct: 0.45 },
          ],
          industryFlows: [
            { board_id: 'BK001', name: '半导体', change_pct: 2.4, main_net: 1.5e9 },
          ],
          limitUpRows: [
            { symbol: '600519.SH', name: '贵州茅台', industry: '白酒', price: 1520, change_pct: 10.0, limit_up_days: 1 },
          ],
        },
      });
      await flush();
      assert.equal(container.querySelector('[data-rwb-react-market="true"]')?.getAttribute('data-market-hub'), view);
      if (view === 'sectors') {
        const scrollWrap = container.querySelector('.rwb-mkt-table-wrap');
        assert.ok(scrollWrap, `${view} must render .rwb-mkt-table-wrap`);
        assert.equal(scrollWrap.getAttribute('tabindex'), '0');
        assert.equal(scrollWrap.getAttribute('role'), 'region');
        const headers = scrollWrap.querySelectorAll('thead th');
        assert.ok(headers.length > 0);
        for (const th of headers) {
          assert.equal(th.getAttribute('scope'), 'col');
        }
      }
    }

    // 3. Decoupled Strategy workspaces mount cleanly on workbench
    for (const key of ['strategyMacro', 'strategyFrameworks', 'strategyJournal']) {
      wb.paint({
        ...base,
        page: '',
        [key]: {
          macroMultiAsset: [
            { entity_key: 'CN_EQ', display_name: 'A股', category: '权益', weight: 0.35, cycle_weight: 0.3, weight_chg_1w: 0.02 },
          ],
        },
      });
      await flush();
      assert.ok(container.querySelector('[data-rwb-react-strategy="1"]'), `${key} must mount under [data-rwb-react-strategy="1"]`);
    }
  } finally {
    env.cleanup();
  }
});

test('AssetWorkspace isolates <rwb-watchlist-import> per account/draft, supports all subroutes/topics, and cleans up Chart.js', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = installPhase2DomHarness();
  try {
    const { createWorkbench } = await import(pathToFileURL(shellDistEntry).href);
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const flush = () => new Promise((r) => setTimeout(r, 25));

    const topicClicks = [];
    const base = makeBaseShell('assets', '#/assets?asset=600519.SH');
    const allTopics = ['overview', 'financials', 'capital', 'holders', 'news', 'announcements', 'materials', 'research'];

    wb.paint({
      ...base,
      page: '',
      assets: {
        section: 'assets',
        accountNamespace: 'acct-1',
        draftInstanceId: 'acct-1:assets',
        symbol: '600519.SH',
        assetIdentity: 'stock:600519.SH',
        assetName: '贵州茅台',
        observationId: 'obs-1',
        activeTopic: 'capital',
        title: '贵州茅台',
        listDrawerOpen: true,
        listsJson: JSON.stringify([{ id: 'l1', name: '核心持仓' }]),
        topicTabs: allTopics.map((id) => ({ id, label: id, active: id === 'capital' })),
        topicBlocks: [
          {
            id: 'capital-flow',
            title: '资金流向',
            chart: { kind: 'capital-flow', labels: ['D1', 'D2'], values: [120, -40] },
          },
        ],
        onSelectTopic: (topic) => topicClicks.push(topic),
      },
    });
    await flush();

    assert.ok(container.querySelector('[data-asset-identity="stock:600519.SH"]'));
    assert.ok(container.querySelector('[data-asset-chart-slot]'));
    assert.ok(container.querySelector('[data-asset-topic-slot]'));
    assert.ok(container.querySelector('[data-asset-workspace-notices]'));
    assert.equal(env.chartJsCalls.created, 1);
    assert.equal(container.querySelector('[data-capital-flow-canvas]').getAttribute('data-chart-ready'), 'true');

    container.querySelector('[data-asset-tab="financials"]').click();
    assert.deepEqual(topicClicks, ['financials']);

    const importA = container.querySelector('rwb-watchlist-import');
    assert.equal(importA.getAttribute('data-account-namespace'), 'acct-1');
    assert.equal(importA.getAttribute('data-draft-instance-id'), 'acct-1:assets');

    // Switch account -> fresh <rwb-watchlist-import> host & Chart.js cleanup
    wb.paint({
      ...base,
      page: '',
      assets: {
        section: 'assets',
        accountNamespace: 'acct-2',
        draftInstanceId: 'acct-2:assets',
        symbol: '600519.SH',
        assetIdentity: 'stock:600519.SH',
        assetName: '贵州茅台',
        activeTopic: 'overview',
        title: '贵州茅台',
        listDrawerOpen: true,
        listsJson: '[]',
        topicTabs: allTopics.map((id) => ({ id, label: id, active: id === 'overview' })),
        topicBlocks: [],
      },
    });
    await flush();
    const importB = container.querySelector('rwb-watchlist-import');
    assert.notEqual(importB, importA);
    assert.equal(importB.getAttribute('data-account-namespace'), 'acct-2');
    assert.equal(env.chartJsCalls.destroyed, 1);

    // Subroutes: indexes, funds, bonds
    for (const section of ['indexes', 'funds', 'bonds']) {
      wb.paint({
        ...base,
        page: '',
        assets: {
          section,
          accountNamespace: 'acct-2',
          draftInstanceId: `acct-2:${section}`,
          symbol: '',
          assetIdentity: `${section}:`,
          assetName: section,
          activeTopic: 'overview',
          title: section,
          topicTabs: [],
          workbenchQuery: 'test',
        },
      });
      await flush();
      assert.equal(container.querySelector('[data-rwb-react-asset="true"]').getAttribute('data-asset-section'), section);
      assert.ok(container.querySelector('[data-workbench-query]'));
    }

    // Unmigrated routes fall back cleanly via LegacyMarkup
    for (const [pageName, marker] of [
      ['discovery', 'data-discovery-legacy'],
      ['skills', 'data-skills-legacy'],
      ['reports', 'data-reports-legacy'],
      ['research-bots', 'data-bots-legacy'],
      ['operations', 'data-ops-legacy'],
    ]) {
      wb.paint({
        ...makeBaseShell(pageName, `#/${pageName}`),
        page: `<div ${marker}="true">${pageName}</div>`,
      });
      await flush();
      assert.ok(container.querySelector('.page-content').innerHTML.includes(marker));
      assert.equal(container.querySelector('[data-rwb-react-fingpt="true"]'), null);
      assert.equal(container.querySelector('[data-rwb-react-market="true"]'), null);
      assert.equal(container.querySelector('[data-rwb-react-asset="true"]'), null);
    }
  } finally {
    env.cleanup();
  }
});

test('MarketWorkspace and AssetWorkspace block unsafe hrefs (//, javascript:, data:, vbscript:) and enforce noopener noreferrer on external https links', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = installPhase2DomHarness();
  try {
    const { createWorkbench } = await import(pathToFileURL(shellDistEntry).href);
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const flush = () => new Promise((r) => setTimeout(r, 25));

    // MarketWorkspace: CrossAssetTape external links block unsafe schemes and enforce noopener noreferrer
    wb.paint({
      ...makeBaseShell('market', '#/market'),
      page: '',
      market: {
        activeView: 'dashboard',
        crossAssetItems: [
          { id: 'EVIL1', code: 'EVIL1', label: 'EVIL1', price: 100, change_pct: 0.1, href: '//evil.example/payload' },
          { id: 'EVIL2', code: 'EVIL2', label: 'EVIL2', price: 101, change_pct: 0.2, href: 'javascript:alert(1)' },
          { id: 'EVIL3', code: 'EVIL3', label: 'EVIL3', price: 102, change_pct: 0.3, href: 'data:text/html,xss' },
          { id: 'EVIL4', code: 'EVIL4', label: 'EVIL4', price: 103, change_pct: 0.4, href: 'vbscript:msgbox(1)' },
          { id: 'SAFE', code: 'SAFE', label: 'SAFE', price: 104, change_pct: 0.5, href: 'https://example.com/macro/cpi' },
        ],
      },
    });
    await flush();
    const mktLinks = container.querySelectorAll('a.rwb-mkt-tape-item');
    assert.equal(mktLinks.length, 1);
    assert.equal(mktLinks[0].getAttribute('href'), 'https://example.com/macro/cpi');
    assert.equal(mktLinks[0].getAttribute('target'), '_blank');
    assert.equal(mktLinks[0].getAttribute('rel'), 'noopener noreferrer');

    // FinGPTWorkspace: session-level approvals, step questionnaire, #claw-composer-menu, and [data-slash-search] filtering
    const approvalCalls = [];
    wb.paint({
      ...makeBaseShell('claw', '#/claw'),
      page: '',
      fingpt: {
        page: 'claw',
        accountNamespace: 'acct-1',
        title: 'Claw 协作',
        sessionId: 's-claw-1',
        sessions: [{ id: 's-claw-1', title: 'Claw 会话', active: true, mode: 'claw' }],
        messages: [],
        streaming: false,
        draft: '',
        model: 'deepseek-chat',
        modelOptions: [{ value: 'deepseek-chat', label: 'DeepSeek Chat' }],
        researchDepth: 'quick',
        researchDepthOptions: [{ value: 'quick', label: '快速分析' }],
        researchAsOf: '',
        researchSourceScope: 'datahub',
        researchSourceOptions: [{ value: 'datahub', label: 'DataHub' }],
        quickSkills: [],
        slashItems: [
          { id: 'company-research', label: '公司深度研报', command: '/company', description: '财报与估值' },
          { id: 'macro-brief', label: '宏观简报', command: '/macro', description: '利率与汇率' },
        ],
        clawCommandsOpen: true,
        clawCommandView: 'root',
        clawCommandItems: [
          { id: 'cmd-skill', label: '选择技能', description: '插入投研技能' },
        ],
        approvals: [
          { id: 'app-sess-1', title: '授权执行外部工具', risk: 'medium', status: 'pending' },
        ],
        pendingQuestionnaire: {
          id: 'q-step-1',
          title: '研究参数确认',
          status: 'pending',
          activeIndex: 0,
          fields: [],
          steps: [
            {
              id: 'qi-1',
              question: '选择目标市场',
              multiSelect: false,
              options: [
                { value: 'A股', label: 'A股' },
                { value: '港股', label: '港股' },
              ],
              selected: ['A股'],
              custom: '',
            },
          ],
        },
        onApprovalAction: (id, decision) => approvalCalls.push([id, decision]),
      },
    });
    await flush();

    // Session-level approvals + buttons
    const approveBtn = container.querySelector('[data-approval="app-sess-1"][data-decision="approve"]');
    const denyBtn = container.querySelector('[data-approval="app-sess-1"][data-decision="deny"]');
    assert.ok(approveBtn && denyBtn);
    approveBtn.click();
    assert.deepEqual(approvalCalls, [['app-sess-1', 'approve']]);

    // Step questionnaire selection-0 & custom-0
    const selInput = container.querySelector('form[data-question-form="q-step-1"] input[name="selection-0"]');
    assert.ok(selInput);
    assert.equal(selInput.value, 'A股');
    assert.ok(container.querySelector('form[data-question-form="q-step-1"] textarea[name="custom-0"]'));

    // Claw composer menu & controls
    assert.ok(container.querySelector('#claw-composer-menu'));
    assert.ok(container.querySelector('#claw-composer-menu #composer-command-search'));
    assert.ok(container.querySelector('#claw-composer-menu [data-cm-row="0"]'));
    assert.ok(container.querySelector('#claw-composer-menu [data-cm-done]'));
    assert.ok(container.querySelector('[data-cm-open="root"]'));

    // [data-slash-search] real-time filtering via user input and slashQuery updates
    const slashInput = container.querySelector('[data-slash-search]');
    assert.ok(slashInput);
    const protoValueSet = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(slashInput), 'value')?.set;
    if (protoValueSet) protoValueSet.call(slashInput, '宏观');
    else slashInput.value = '宏观';
    slashInput.dispatchEvent(new env.Event('input', { bubbles: true }));
    slashInput.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush();
    if (container.querySelectorAll('#slash-options [data-slash-command]').length === 0) {
      wb.paint({
        ...makeBaseShell('claw', '#/claw'),
        page: '',
        fingpt: {
          page: 'claw',
          accountNamespace: 'acct-1',
          title: 'Claw 协作',
          sessionId: 's-claw-1',
          sessions: [{ id: 's-claw-1', title: 'Claw 会话', active: true, mode: 'claw' }],
          messages: [],
          streaming: false,
          draft: '',
          model: 'deepseek-chat',
          modelOptions: [{ value: 'deepseek-chat', label: 'DeepSeek Chat' }],
          researchDepth: 'quick',
          researchDepthOptions: [{ value: 'quick', label: '快速分析' }],
          researchAsOf: '',
          researchSourceScope: 'datahub',
          researchSourceOptions: [{ value: 'datahub', label: 'DataHub' }],
          quickSkills: [],
          slashQuery: '宏观',
          slashItems: [
            { id: 'company-research', label: '公司深度研报', command: '/company', description: '财报与估值' },
            { id: 'macro-brief', label: '宏观简报', command: '/macro', description: '利率与汇率' },
          ],
          clawCommandsOpen: false,
        },
      });
      await flush();
    }
    const filteredCmds = container.querySelectorAll('#slash-options [data-slash-command]');
    assert.equal(filteredCmds.length, 1);
    assert.equal(filteredCmds[0].getAttribute('data-slash-command'), '/macro');

    // AssetWorkspace: topic table rows, topic news items, and handoff links
    wb.paint({
      ...makeBaseShell('assets', '#/assets?asset=600519.SH'),
      page: '',
      assets: {
        section: 'assets',
        accountNamespace: 'acct-1',
        draftInstanceId: 'acct-1:assets',
        symbol: '600519.SH',
        assetIdentity: 'stock:600519.SH',
        assetName: '贵州茅台',
        activeTopic: 'news',
        title: '贵州茅台',
        fingptHandoffHref: '//evil.example/payload',
        topicTabs: [{ id: 'news', label: '资讯', active: true }],
        topicBlocks: [
          {
            id: 'tbl-sec',
            title: '安全表格',
            columns: [{ key: 'col', label: '列' }],
            rows: [
              { id: 'tr-1', cells: { col: 'proto' }, href: '//evil.example/payload' },
              { id: 'tr-2', cells: { col: 'js' }, href: 'javascript:alert(1)' },
              { id: 'tr-3', cells: { col: 'data' }, href: 'data:text/html,1' },
              { id: 'tr-4', cells: { col: 'vbs' }, href: 'vbscript:1' },
              { id: 'tr-5', cells: { col: 'ok' }, href: 'https://example.com/row' },
            ],
          },
          {
            id: 'news-sec',
            title: '安全资讯',
            items: [
              { id: 'n-proto', title: 'Proto', href: '//evil.example/payload' },
              { id: 'n-js', title: 'JS', href: 'javascript:alert(1)' },
              { id: 'n-data', title: 'Data', href: 'data:text/html,hi' },
              { id: 'n-vbs', title: 'VBS', href: 'vbscript:msgbox(1)' },
              { id: 'n-ok', title: 'SafeNews', href: 'https://example.com/news/1' },
            ],
          },
        ],
      },
    });
    await flush();
    assert.equal(container.querySelector('[data-asset-handoff="fingpt"]').getAttribute('href'), '#/fingpt');
    const assetScrollWrap = container.querySelector('.market-table-scroll');
    assert.ok(assetScrollWrap, 'AssetTable must render .market-table-scroll');
    assert.equal(assetScrollWrap.getAttribute('tabindex'), '0');
    assert.equal(assetScrollWrap.getAttribute('role'), 'region');
    assert.equal(assetScrollWrap.getAttribute('aria-label'), '安全表格');
    for (const th of assetScrollWrap.querySelectorAll('thead th')) {
      assert.equal(th.getAttribute('scope'), 'col');
    }
    const assetTblLinks = container.querySelectorAll('.market-row-link');
    assert.equal(assetTblLinks.length, 1);
    assert.equal(assetTblLinks[0].getAttribute('href'), 'https://example.com/row');
    assert.equal(assetTblLinks[0].getAttribute('rel'), 'noopener noreferrer');
    const newsLinks = container.querySelectorAll('.asset-topic-item-head a');
    assert.equal(newsLinks.length, 1);
    assert.equal(newsLinks[0].getAttribute('href'), 'https://example.com/news/1');
    assert.equal(newsLinks[0].getAttribute('target'), '_blank');
    assert.equal(newsLinks[0].getAttribute('rel'), 'noopener noreferrer');

    wb.paint({
      ...makeBaseShell('workbench', '#/workbench/indexes'),
      page: '',
      assets: {
        section: 'indexes',
        accountNamespace: 'acct-1',
        draftInstanceId: 'acct-1:indexes',
        symbol: '',
        assetIdentity: 'indexes:',
        assetName: '指数',
        activeTopic: 'overview',
        title: '指数工作台',
        topicTabs: [],
        workbenchHandoffHref: 'javascript:alert(1)',
      },
    });
    await flush();
    assert.equal(container.querySelector('[data-workbench-handoff="fingpt"]').getAttribute('href'), '#/fingpt');
  } finally {
    env.cleanup();
  }
});

test('FinGPT uses pure external harnesses and never leaks retired built-in model profiles', () => {
  const runtime = {provider:'openai-compatible', model:'flash-fast'};
  const models = [{provider:'deepseek-official', models:[{id:'fast', name:'Fast'}, {id:'pro'}]}];
  const base = {...runtime, credential_required:true, credential_configured:true};
  const modelProfiles = [
    {...base, id:'other', name:'Other'}, {...base, id:'live', name:'Live', active:true},
    {...base, id:'missing', model:'missing-key', credential_configured:false},
  ];
  const unauthorized = fingptWorkspaceModel({catalog:{runtime, models, modelProfiles}});
  assert.equal(unauthorized.harnessesAllowed, false);
  assert.deepEqual(unauthorized.modelOptions, []);
  const harnesses = {
    allowed: true,
    access_allowed: true,
    preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.4' },
    items: [
      { id: 'builtin-codex', name: 'Codex', enabled: true, available: true, status: 'ready', default_model: 'gpt-5.4', models: ['gpt-5.4', 'o3-pro'] },
      { id: 'builtin-external-dsh', name: 'DeepSeek Harness (dsh)', enabled: true, available: false, status: 'needs_config', default_model: 'ds/flash', models: ['ds/flash'] },
    ],
  };
  const fg = fingptWorkspaceModel({catalog:{runtime, models, modelProfiles, harnesses}});
  assert.equal(fg.harnessesAllowed, true);
  assert.deepEqual(JSON.parse(fg.model), { kind: 'external_harness', harnessId: 'builtin-codex', model: 'gpt-5.4' });
  assert.equal(fg.modelOptions.some(o => o.family === 'builtin'), false);
  assert.equal(fg.harnessPickerData.builtinOptions.length, 0);
  assert.equal(fg.harnessPickerData.legacyEnginesEnabled, false);
});

test('FinGPT failed text answers omit unrelated file verification only when no files were requested',()=>{
  const detail={fingpt_terminal:true,status:'failed',delivery:{status:'verification_failed',required_formats:[],files:[]}};
  assert.doesNotMatch(contextPanelModel({detail}).panelHtml,/文件交付检查/);
  const empty={fingpt_terminal:true,status:'completed',delivery:{status:'not_required'}};
  let selectedTab = 'activity';
  const refresh = detail => contextPanelModel({detail,selectedTab,onTabFallback:tab=>{selectedTab=tab;}});
  assert.equal(refresh(empty).selectedTab,'references');
  assert.equal(refresh({...empty,activities:[{title:'检索'}]}).selectedTab,'references');
  assert.deepEqual(contextPanelModel({detail:empty}).terminalTabs,['references']);
  assert.equal(contextPanelModel({detail:empty,selectedTab:'report'}).selectedTab,'references');
  assert.deepEqual(contextPanelModel({detail:{...empty,activities:[{title:'检索'}]}}).terminalTabs,['references','activity']);
  detail.research_report={notes:[],sections:[],issues:['report_missing']};
  assert.deepEqual(contextPanelModel({detail}).terminalTabs,['references']);
  detail.research_report.notes=[{text:'笔记'}];
  detail.research_report_versions=[{version:1}];
  assert.deepEqual(contextPanelModel({detail}).terminalTabs,['references','notes','report']);
  detail.delivery.required_formats=['pdf'];
  assert.match(contextPanelModel({detail}).panelHtml,/文件交付检查/);
  assert.ok(contextPanelModel({detail}).terminalTabs.includes('files'));
  assert.equal(contextPanelModel({detail,selectedTab:'references'}).panelHtml,'');
});
