import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  buildHarnessPickerData,
  cleanHarnessDisplayName,
  createFingptM3Client,
  projectHarnessSession,
} from '../../app/research_web/ui/fingpt-harness-client.mjs';
import { terminalModel } from '../../app/research_web/ui/fingpt-terminal.mjs';
import {
  fingptWorkspaceModel,
  primaryRailModel,
  topbarModel,
} from '../../app/research_web/ui/shell-bridge.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const SHELL_DIST_ENTRY = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');

const flush = (ms = 40) => new Promise((resolve) => setTimeout(resolve, ms));

function createDomEnv() {
  const listenersSymbol = Symbol('listeners');

  function matchSimpleSelector(el, sel) {
    if (!el || el.nodeType !== 1) return false;
    let rem = sel.trim();
    if (!rem) return true;
    const tagMatch = rem.match(/^[a-zA-Z0-9_-]+/);
    if (tagMatch) {
      if (el.tagName.toLowerCase() !== tagMatch[0].toLowerCase()) return false;
      rem = rem.slice(tagMatch[0].length);
    }
    while (rem.length > 0) {
      if (rem[0] === '#') {
        const m = rem.match(/^#([a-zA-Z0-9_-]+)/);
        if (!m || el.id !== m[1]) return false;
        rem = rem.slice(m[0].length);
      } else if (rem[0] === '.') {
        const m = rem.match(/^\.([a-zA-Z0-9_-]+)/);
        if (!m) return false;
        const classes = String(el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
        if (!classes.includes(m[1])) return false;
        rem = rem.slice(m[0].length);
      } else if (rem[0] === '[') {
        const m = rem.match(/^\[([a-zA-Z0-9_-]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\]/);
        if (!m) return false;
        const attrVal = el.getAttribute(m[1]);
        if (attrVal === null) return false;
        const expected = m[2] ?? m[3] ?? m[4];
        if (expected !== undefined && attrVal !== expected) return false;
        rem = rem.slice(m[0].length);
      } else {
        break;
      }
    }
    return true;
  }

  function splitSelectorTokens(sel) {
    const tokens = [];
    let current = '';
    let bracketDepth = 0;
    for (let i = 0; i < sel.length; i += 1) {
      const ch = sel[i];
      if (ch === '[') bracketDepth += 1;
      else if (ch === ']' && bracketDepth > 0) bracketDepth -= 1;
      if (bracketDepth === 0 && ch === '>') {
        if (current.trim()) tokens.push(current.trim());
        tokens.push('>');
        current = '';
      } else if (bracketDepth === 0 && /\s/.test(ch)) {
        if (current.trim()) tokens.push(current.trim());
        current = '';
      } else {
        current += ch;
      }
    }
    if (current.trim()) tokens.push(current.trim());
    return tokens;
  }

  function matchSelector(el, selectorGroup) {
    return selectorGroup.split(',').map((s) => s.trim()).some((sel) => {
      const tokens = splitSelectorTokens(sel);
      if (tokens.length === 1) return matchSimpleSelector(el, tokens[0]);
      if (!matchSimpleSelector(el, tokens.at(-1))) return false;
      let cur = el;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
        if (tokens[i] === '>') {
          i -= 1;
          if (!cur.parentNode || !matchSimpleSelector(cur.parentNode, tokens[i])) return false;
          cur = cur.parentNode;
          continue;
        }
        let p = cur.parentNode;
        while (p && !matchSimpleSelector(p, tokens[i])) p = p.parentNode;
        if (!p) return false;
        cur = p;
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
      this.key = init.key || '';
      this.deltaY = init.deltaY ?? 0;
      this.touches = init.touches;
      this.detail = init.detail;
      this.isComposing = Boolean(init.isComposing);
      this.shiftKey = Boolean(init.shiftKey);
      this.ctrlKey = Boolean(init.ctrlKey);
      this.altKey = Boolean(init.altKey);
      this.metaKey = Boolean(init.metaKey);
    }
    preventDefault() {
      if (this.cancelable) this.defaultPrevented = true;
    }
    stopPropagation() {
      this._stopped = true;
    }
  }

  class DomNode {
    constructor(nodeType, ownerDocument) {
      this.nodeType = nodeType;
      this.ownerDocument = ownerDocument;
      this.parentNode = null;
      this.childNodes = [];
      this[listenersSymbol] = new Map();
    }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes.at(-1) || null; }
    get nextSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx >= 0 ? this.parentNode.childNodes[idx + 1] || null : null;
    }
    get previousSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx > 0 ? this.parentNode.childNodes[idx - 1] || null : null;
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
        while (child.childNodes.length) this.appendChild(child.childNodes[0]);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (!ref) return this.appendChild(child);
      if (child.nodeType === 11) {
        while (child.childNodes.length) this.insertBefore(child.childNodes[0], ref);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      child.parentNode = this;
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
    remove() {
      if (this.parentNode) this.parentNode.removeChild(this);
    }
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    addEventListener(type, fn, opts) {
      const capture = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const list = this[listenersSymbol].get(type) || [];
      list.push({ fn, capture });
      this[listenersSymbol].set(type, list);
    }
    removeEventListener(type, fn, opts) {
      const capture = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const list = this[listenersSymbol].get(type) || [];
      this[listenersSymbol].set(type, list.filter((entry) => entry.fn !== fn || entry.capture !== capture));
    }
    dispatchEvent(event) {
      if (!event.target) event.target = this;
      const chain = [];
      let cur = this;
      while (cur) {
        chain.push(cur);
        cur = cur.parentNode;
      }
      if (this.ownerDocument && !chain.includes(this.ownerDocument)) chain.push(this.ownerDocument);
      for (let i = chain.length - 1; i >= 0; i -= 1) {
        const node = chain[i];
        event.currentTarget = node;
        for (const entry of [...(node[listenersSymbol]?.get(event.type) || [])]) {
          if (entry.capture) entry.fn.call(node, event);
        }
        if (event._stopped) return !event.defaultPrevented;
      }
      for (let i = 0; i < chain.length; i += 1) {
        const node = chain[i];
        event.currentTarget = node;
        for (const entry of [...(node[listenersSymbol]?.get(event.type) || [])]) {
          if (!entry.capture) entry.fn.call(node, event);
        }
        if (event._stopped || !event.bubbles) break;
      }
      return !event.defaultPrevented;
    }
  }

  class DomText extends DomNode {
    constructor(data, doc) {
      super(3, doc);
      this._data = String(data ?? '');
    }
    get nodeValue() { return this._data; }
    set nodeValue(v) { this._data = String(v ?? ''); }
    get data() { return this._data; }
    set data(v) { this._data = String(v ?? ''); }
    get textContent() { return this._data; }
    set textContent(v) { this._data = String(v ?? ''); }
  }

  class DomElement extends DomNode {
    constructor(tagName, doc, ns = null) {
      super(1, doc);
      this.tagName = ns ? tagName : tagName.toUpperCase();
      this.nodeName = this.tagName;
      this.namespaceURI = ns;
      this._attrs = new Map();
      this.style = {
        setProperty() {},
        removeProperty() {},
      };
      this.dataset = {};
      this.scrollTop = 0;
      this.scrollHeight = 0;
      this.clientHeight = 0;
      this.scrollLeft = 0;
      this.clientWidth = 600;
      this.offsetWidth = 200;
      this.offsetLeft = 0;
      this.offsetTop = 0;
      this._value = '';
      this._checked = false;
      this._scrollToCalls = [];
    }
    get id() { return this._attrs.get('id') || ''; }
    set id(v) { this.setAttribute('id', String(v ?? '')); }
    get type() { return this._attrs.get('type') || ''; }
    set type(v) { this.setAttribute('type', String(v ?? '')); }
    get className() { return this._attrs.get('class') || ''; }
    set className(v) { this.setAttribute('class', String(v ?? '')); }
    get classList() {
      const self = this;
      const getSet = () => new Set(String(self.className || '').split(/\s+/).filter(Boolean));
      const commit = (s) => { self.className = [...s].join(' '); };
      return {
        add(...xs) { const s = getSet(); xs.forEach((x) => s.add(x)); commit(s); },
        remove(...xs) { const s = getSet(); xs.forEach((x) => s.delete(x)); commit(s); },
        contains(x) { return getSet().has(x); },
        toggle(x, force) {
          const s = getSet();
          const on = force === undefined ? !s.has(x) : Boolean(force);
          if (on) s.add(x); else s.delete(x);
          commit(s);
          return on;
        },
      };
    }
    get value() { return this._value; }
    set value(v) { this._value = String(v ?? ''); }
    get checked() { return this._checked; }
    set checked(v) { this._checked = Boolean(v); }
    get disabled() { return this._attrs.has('disabled'); }
    set disabled(v) { if (v) this._attrs.set('disabled', ''); else this._attrs.delete('disabled'); }
    get hidden() { return this._attrs.has('hidden'); }
    set hidden(v) { if (v) this._attrs.set('hidden', ''); else this._attrs.delete('hidden'); }
    get textContent() { return this.childNodes.map((c) => c.textContent).join(''); }
    set textContent(v) {
      this.childNodes.forEach((c) => { c.parentNode = null; });
      this.childNodes = [];
      if (v !== '' && v != null) this.appendChild(new DomText(v, this.ownerDocument));
    }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = String(v ?? ''); }
    get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
    get options() { return this.querySelectorAll('option'); }
    get attributes() { return Array.from(this._attrs, ([name, value]) => ({ name, value })); }
    setAttribute(name, value) {
      const k = name.toLowerCase();
      this._attrs.set(k, String(value));
      if (k === 'value') this._value = String(value);
      if (k === 'checked') this._checked = true;
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = String(value);
      }
    }
    getAttribute(name) {
      const k = name.toLowerCase();
      return this._attrs.has(k) ? this._attrs.get(k) : null;
    }
    hasAttribute(name) { return this._attrs.has(name.toLowerCase()); }
    removeAttribute(name) { this._attrs.delete(name.toLowerCase()); }
    getBoundingClientRect() {
      return { top: 0, left: 0, right: 600, bottom: 400, width: 600, height: 400 };
    }
    focus() { if (this.ownerDocument) this.ownerDocument.activeElement = this; }
    blur() {}
    scrollIntoView() {}
    scrollTo(arg1, arg2) {
      const opts = typeof arg1 === 'object' && arg1 !== null ? arg1 : { left: arg1, top: arg2 };
      this._scrollToCalls.push(opts);
      if (typeof opts.top === 'number') this.scrollTop = opts.top;
    }
    showModal() { this.open = true; this.setAttribute('open', ''); }
    close() { this.open = false; this.removeAttribute('open'); }
    showPopover() {}
    hidePopover() {}
    click() {
      if (this.disabled) return;
      if (this.tagName === 'INPUT' && this.getAttribute('type') === 'checkbox') {
        this._checked = !this._checked;
      }
      this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true }));
      if (this.tagName === 'INPUT' && this.getAttribute('type') === 'checkbox') {
        this.dispatchEvent(new DomEvent('change', { bubbles: true }));
      }
    }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matchSelector(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (matchSelector(c, sel)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  class DomDocument extends DomNode {
    constructor() {
      super(9, null);
      this.ownerDocument = this;
      this.documentElement = new DomElement('html', this);
      this.head = new DomElement('head', this);
      this.body = new DomElement('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.activeElement = this.body;
    }
    createElement(tag) { return new DomElement(tag, this); }
    createElementNS(ns, tag) { return new DomElement(tag, this, ns); }
    createTextNode(text) { return new DomText(text, this); }
    createDocumentFragment() { return new DomNode(11, this); }
    getElementById(id) { return this.documentElement.querySelector(`#${id}`); }
    querySelector(sel) { return this.documentElement.querySelector(sel); }
    querySelectorAll(sel) { return this.documentElement.querySelectorAll(sel); }
  }

  const doc = new DomDocument();
  const root = doc.createElement('div');
  root.id = 'app';
  doc.body.appendChild(root);

  const winListeners = new Map();
  let reducedMotionMatch = false;
  const win = {
    document: doc,
    innerWidth: 1440,
    innerHeight: 900,
    location: { hash: '#/fingpt', href: 'http://localhost:18088/#/fingpt' },
    navigator: { clipboard: { writeText: async () => {} } },
    addEventListener(type, fn) {
      const arr = winListeners.get(type) || [];
      arr.push(fn);
      winListeners.set(type, arr);
    },
    removeEventListener(type, fn) {
      const arr = winListeners.get(type) || [];
      winListeners.set(type, arr.filter((x) => x !== fn));
    },
    dispatchEvent(evt) {
      for (const fn of [...(winListeners.get(evt.type) || [])]) fn(evt);
      return true;
    },
    requestAnimationFrame(fn) { return setTimeout(() => fn(Date.now()), 0); },
    cancelAnimationFrame(id) { clearTimeout(id); },
    setTimeout,
    clearTimeout,
    matchMedia(query) {
      return {
        matches: query.includes('prefers-reduced-motion') ? reducedMotionMatch : false,
        addEventListener() {},
        removeEventListener() {},
      };
    },
    getComputedStyle() { return { getPropertyValue: () => '' }; },
    getSelection() { return null; },
    HTMLElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLTextAreaElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLButtonElement: DomElement,
    HTMLIFrameElement: DomElement,
    Node: DomNode,
    Element: DomElement,
    Event: DomEvent,
    CustomEvent: DomEvent,
  };
  doc.defaultView = win;

  const prev = new Map();
  const patch = {
    window: win,
    document: doc,
    HTMLElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLTextAreaElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLButtonElement: DomElement,
    HTMLIFrameElement: DomElement,
    Node: DomNode,
    Element: DomElement,
    Event: DomEvent,
    CustomEvent: DomEvent,
    requestAnimationFrame: win.requestAnimationFrame,
    cancelAnimationFrame: win.cancelAnimationFrame,
    ResizeObserver: class { observe() {} disconnect() {} },
  };
  for (const [k, v] of Object.entries(patch)) {
    prev.set(k, Object.getOwnPropertyDescriptor(globalThis, k));
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: v });
  }

  return {
    root,
    doc,
    win,
    Event: DomEvent,
    setReducedMotion(val) { reducedMotionMatch = Boolean(val); },
    restore() {
      for (const [k, desc] of prev.entries()) {
        if (desc) Object.defineProperty(globalThis, k, desc);
        else delete globalThis[k];
      }
    },
  };
}

function sampleV3M3Harnesses() {
  return {
    allowed: true,
    access_allowed: true,
    legacy_engines_enabled: false,
    preference: {
      effective_harness_id: 'builtin-external-dsh',
      effective_model: 'deepseek-flash',
      reasoning_effort: 'high',
    },
    items: [
      {
        id: 'builtin-external-dsh',
        name: 'DeepSeek Harness (dsh)',
        available: true,
        status: 'ready',
        default_model: 'deepseek-flash',
        model_entries: [
          {
            id: 'deepseek-flash',
            label: 'DeepSeek-V4.1-Flash',
            enabled: true,
            reasoning_levels: [
              { id: 'off', label: 'Off' },
              { id: 'low', label: 'Low' },
              { id: 'high', label: 'High' },
              { id: 'max', label: 'Max' },
            ],
            default_reasoning_effort: 'high',
          },
          {
            id: 'deepseek-v4-pro',
            label: 'DeepSeek-V4-Pro',
            enabled: true,
            reasoning_levels: [
              { id: 'off', label: 'Off' },
              { id: 'low', label: 'Low' },
              { id: 'high', label: 'High' },
              { id: 'max', label: 'Max' },
            ],
            default_reasoning_effort: 'high',
          },
        ],
      },
      {
        id: 'builtin-codex',
        name: 'Codex CLI',
        available: true,
        status: 'ready',
        default_model: 'gpt-5.4',
        model_entries: [
          {
            id: 'gpt-5.4',
            label: 'gpt-5.4',
            enabled: true,
            reasoning_levels: [
              { id: 'low', label: 'Low' },
              { id: 'medium', label: 'Medium' },
              { id: 'high', label: 'High' },
            ],
            default_reasoning_effort: 'high',
          },
        ],
      },
      {
        id: 'builtin-claude',
        name: 'Claude Code',
        available: true,
        status: 'ready',
        default_model: 'claude-sonnet-4-6',
        model_entries: [
          { id: 'claude-sonnet-4-6', label: 'Claude Sonnet 4.6', enabled: true },
        ],
      },
    ],
  };
}

function sampleV3M3Detail(overrides = {}) {
  return {
    id: 'fg_v3_m3',
    title: '中际旭创深度复盘',
    session_family: 'external_harness',
    harness_id: 'builtin-external-dsh',
    harness_name: 'DeepSeek Harness (dsh)',
    model: 'deepseek-flash',
    reasoning_effort: 'high',
    mode: 'deep',
    deep_research: true,
    status: 'completed',
    can_cancel: false,
    notify_on_complete: false,
    notify_channel_ids: [],
    has_configured_delivery_channels: false,
    organization: { pinned: false, archived: false, folder_id: null },
    mounted_capabilities: {
      mcp_modules: [
        { id: 'datahub', label: 'DataHub', enabled: true },
        { id: 'pit', label: 'PIT', enabled: true },
      ],
      pinned_skills: [],
      active_skills: [{ id: 'equity-research', name: '个股深度研报', source: 'explicit' }],
      as_of: '2025-12-31',
    },
    quality_summary: {
      source_count: 2,
      datahub_count: 1,
      web_count: 1,
      document_count: 0,
      gaps: ['首轮调用 DataHub 校验失败后已自动重试恢复'],
    },
    sources: [
      { id: 'S1', title: '中际旭创年报财务数据', provider: 'DataHub', source_kind: 'datahub' },
      { id: 'S2', title: '光模块行业跟踪', provider: 'Web', source_kind: 'web', url: 'https://example.com/opt' },
    ],
    turns: [
      {
        turn_id: 'turn-1',
        turn_kind: 'collaboration',
        harness_id: 'builtin-external-dsh',
        harness_name: 'DeepSeek Harness (dsh)',
        model: 'deepseek-flash',
        reasoning_effort: 'high',
        mode: 'deep',
        status: 'completed',
        duration_ms: 410000,
        token_usage: { input_tokens: 2100000, output_tokens: 300000, total_tokens: 2400000 },
        collaboration_meta: {
          enabled: true,
          stage: 'completed',
          branches: [
            {
              collab_branch_id: 'b_quant',
              harness_id: 'builtin-codex',
              harness_name: 'Codex CLI',
              role: '量化估值拆解',
              status: 'completed',
              elapsed_ms: 95000,
            },
            {
              collab_branch_id: 'b_bear',
              harness_id: 'builtin-claude',
              harness_name: 'Claude Code',
              role: '空头风险反证',
              status: 'completed',
              elapsed_ms: 82000,
            },
          ],
        },
      },
      {
        turn_id: 'turn-2',
        turn_kind: 'cross_review',
        harness_id: 'builtin-claude',
        harness_name: 'Claude Code',
        model: 'claude-sonnet-4-6',
        status: 'completed',
        duration_ms: 69000,
        token_usage: { input_tokens: 900000, output_tokens: 100000, total_tokens: 1000000 },
        cross_review_meta: {
          target_turn_id: 'turn-1',
          reviewer_harness_id: 'builtin-claude',
          reviewer_harness_name: 'Claude Code',
          reviewer_model: 'claude-sonnet-4-6',
          perspective: 'data_audit',
          perspective_label: '数据口径与数字核验',
        },
      },
    ],
    messages: [
      { id: 'u1', turn_id: 'turn-1', role: 'user', text: '全面分析中际旭创 800G/1.6T 光模块盈利弹性' },
      { id: 'a1', turn_id: 'turn-1', role: 'assistant', text: '# 中际旭创研究结论\n\n核心驱动来自 AI 算力资本开支扩张 [S1]。' },
      { id: 'a2', turn_id: 'turn-2', role: 'assistant', turn_kind: 'cross_review', text: '复核确认收入与毛利率口径一致。' },
    ],
    ...overrides,
  };
}

test('V3-M3 client contracts: DeepSeek Harness reasoning levels, clean display names & delivery channel projection', async () => {
  assert.equal(cleanHarnessDisplayName('DeepSeek Harness (dsh)'), 'DeepSeek Harness');
  assert.equal(cleanHarnessDisplayName('DeepSeek Harness (dsh) · High'), 'DeepSeek Harness · High');
  assert.equal(cleanHarnessDisplayName('Antigravity (agy) · gemini-3-pro'), 'Antigravity · gemini-3-pro');

  // 1. Picker data builds DeepSeek Harness 4-level Thinking Level pane cleanly (NO medium, NO (dsh))
  const picker = buildHarnessPickerData({
    catalog: { harnesses: sampleV3M3Harnesses() },
    state: {},
    detail: null,
    page: 'fingpt',
  });
  const dshProvider = picker.providers.find((p) => p.id === 'builtin-external-dsh');
  assert.ok(dshProvider, 'DeepSeek Harness provider present in picker');
  assert.equal(dshProvider.name, 'DeepSeek Harness', 'Provider name strips (dsh)');
  assert.equal(dshProvider.models.length, 2);
  assert.deepEqual(
    dshProvider.models[0].reasoningLevels.map((l) => l.id),
    ['off', 'low', 'high', 'max'],
    'DeepSeek-V4.1-Flash exposes exact empirical legal enum [off, low, high, max] (NO medium)',
  );
  assert.equal(dshProvider.models[0].defaultReasoningEffort, 'high');
  assert.equal(picker.active.triggerLabel, 'DeepSeek-V4.1-Flash · High');
  assert.doesNotMatch(picker.active.triggerLabel, /\(dsh\)/i);

  // 2. Fallback when model_entries omitted but model_reasoning_levels/model_default_reasoning supplied
  const fallbackPicker = buildHarnessPickerData({
    catalog: {
      harnesses: {
        allowed: true,
        items: [
          {
            id: 'builtin-external-dsh',
            name: 'DeepSeek Harness (dsh)',
            available: true,
            status: 'ready',
            default_model: 'deepseek-v4-pro',
            models: [{ id: 'deepseek-v4-pro', name: 'DeepSeek-V4-Pro' }],
            model_reasoning_levels: {
              'deepseek-v4-pro': [
                { id: 'off', label: 'Off' },
                { id: 'low', label: 'Low' },
                { id: 'high', label: 'High' },
                { id: 'max', label: 'Max' },
              ],
            },
            model_default_reasoning: { 'deepseek-v4-pro': 'high' },
          },
        ],
      },
    },
    state: {
      selectedHarnessId: 'builtin-external-dsh',
      selectedHarnessModel: 'deepseek-v4-pro',
      selectedReasoningEffort: 'max',
    },
    page: 'fingpt',
  });
  const fbModel = fallbackPicker.providers[0].models[0];
  assert.deepEqual(fbModel.reasoningLevels.map((l) => l.id), ['off', 'low', 'high', 'max']);
  assert.equal(fallbackPicker.active.triggerLabel, 'DeepSeek-V4-Pro · Max');

  // 3. projectHarnessSession projects has_configured_delivery_channels tri-state cleanly
  assert.equal(projectHarnessSession({ has_configured_delivery_channels: false }).hasConfiguredDeliveryChannels, false);
  assert.equal(projectHarnessSession({ has_configured_delivery_channels: true }).hasConfiguredDeliveryChannels, true);
  assert.equal(projectHarnessSession({}).hasConfiguredDeliveryChannels, undefined);

  // 4. listLinkageTargets preserves configured boolean on delivery channels
  const m3 = createFingptM3Client('/api/research/fingpt-harness', async () => ({
    ok: true,
    status: 200,
    async json() {
      return {
        knowledge: { enabled: false, configured: false },
        delivery_channels: [
          { id: 'ch_feishu', name: '飞书投研群', kind: 'feishu', enabled: true, configured: true },
          { id: 'ch_empty', name: '未配置邮箱', kind: 'email', enabled: true, configured: false },
        ],
        report_projects: [],
      };
    },
  }));
  const targets = await m3.listLinkageTargets();
  assert.equal(targets.deliveryChannels[0].configured, true);
  assert.equal(targets.deliveryChannels[1].configured, false);
});

test('V3-M3 mounted UI: DeepSeek Thinking Level picker, Minimal 2-Section Session Inspector, conditional 完成通知 & Sidebar archive/topic actions', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m3_insp=${Date.now()}`);
    const wb = shell.createWorkbench(env.root);

    const orgCalls = [];
    const contextCalls = [];
    const modelChanges = [];
    let mockDeliveryChannels = [];
    let linkageFetchCount = 0;

    const mockM2 = {
      listFolders: async () => [{ id: 'fld_ai', name: 'AI 算力链' }],
      createFolder: async (name) => ({ item: { id: 'fld_new', name }, items: [{ id: 'fld_ai', name: 'AI 算力链' }, { id: 'fld_new', name }] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async (sid, patch) => {
        orgCalls.push({ sid, patch });
        return { sessionId: sid, title: '中际旭创深度复盘', organization: { pinned: false, archived: Boolean(patch.archived), folderId: patch.folderId || null } };
      },
      searchSessions: async () => ({ total: 0, items: [] }),
      updateContext: async (patch) => {
        contextCalls.push(patch);
        return { ok: true };
      },
      listSkills: async () => [],
      searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      notesExportUrl: (fmt) => `/api/export.${fmt}`,
    };

    const mockM3 = {
      listLinkageTargets: async () => {
        linkageFetchCount += 1;
        return {
          knowledge: { enabled: false, configured: false, kbId: '', settingsRoute: '#/settings/knowledge' },
          deliveryChannels: mockDeliveryChannels,
          reportProjects: [],
          automationRoute: '#/automations',
        };
      },
      exportSession: async () => ({}),
      saveToKnowledge: async () => ({}),
      sendToDelivery: async () => ({ ok: true, results: [], sentAt: '' }),
      handoffToReportProject: async () => ({}),
      getAutomationPrefill: async () => ({}),
    };

    const catalog = {
      harnesses: sampleV3M3Harnesses(),
      harnessSessions: [
        {
          id: 'fg_v3_m3',
          title: '中际旭创深度复盘',
          harness_id: 'builtin-external-dsh',
          harness_name: 'DeepSeek Harness (dsh)',
          model: 'deepseek-flash',
          mode: 'deep',
          status: 'completed',
          updated_at: Math.floor(Date.now() / 1000),
          folder_id: null,
          archived: false,
        },
      ],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const paintWithDetail = (detail) => {
      const route = { page: 'fingpt', terminal: true, sessionId: detail.id };
      const state = {
        route,
        detail,
        draft: '',
        researchMode: 'deep',
        researchAsOf: detail.mounted_capabilities?.as_of || '',
        selectedHarnessId: detail.harness_id,
        selectedHarnessModel: detail.model,
        selectedReasoningEffort: detail.reasoning_effort,
        toolIds: [],
        methodIds: [],
      };
      const terminal = terminalModel({
        api: {},
        controller: {
          state,
          setDraft() {},
          cancel: async () => {},
          setModel(val) { modelChanges.push(val); },
        },
        catalog,
        safeLog() {},
        answerFeedback: new Map(),
      });
      terminal.openReferences = () => {};
      terminal.skills = async () => [];
      terminal.methods = async () => [];
      terminal.m2 = mockM2;
      terminal.m3 = mockM3;

      const ws = fingptWorkspaceModel({ state, route, detail, catalog, terminal });
      ws.onModelChange = (val) => modelChanges.push(val);
      wb.paint({
        className: 'app-shell context-open',
        topbar: topbarModel({ route, contextOpen: true }),
        rail: primaryRailModel({ route }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: ws,
      });
    };

    // 1. Minimal 2-Section Session Inspector with unconfigured delivery channels
    paintWithDetail(sampleV3M3Detail());
    await flush(80);

    const inspector = env.root.querySelector('[data-session-inspector="true"]');
    assert.ok(inspector, 'Session Inspector mounts');
    const blocks = Array.from(inspector.querySelectorAll('[data-inspector-block]'), (el) => el.getAttribute('data-inspector-block'));
    assert.deepEqual(blocks, ['config', 'turns'], 'Inspector has strictly 2 sections: config & turns');

    // Section 1: 研究时点 present; 完成通知 hidden when unconfigured; pinned skills hidden when empty
    assert.ok(inspector.querySelector('[data-inspector-asof="true"]'), '研究时点 always visible');
    assert.match(inspector.querySelector('[data-inspector-asof="true"]').textContent, /研究时点 · 2025-12-31/);
    assert.equal(inspector.querySelector('[data-inspector-notify="true"]'), null, '完成通知 auto-hidden when unconfigured');
    assert.equal(inspector.querySelector('[data-inspector-pinned-skills="true"]'), null, 'Pinned skills hidden when empty');
    assert.equal(linkageFetchCount, 0, 'Zero unsolicited linkage fetch on mount');

    // Deleted bloat strictly absent
    assert.equal(inspector.querySelector('[data-inspector-mcp="true"]'), null, 'Static 工作台 MCP deleted');
    assert.equal(inspector.querySelector('[data-inspector-add-skill="true"]'), null, '+ 挂载投研技能 deleted');
    assert.equal(inspector.querySelector('[data-inspector-skills="true"]'), null, '生效技能 duplicate row deleted');
    assert.equal(inspector.querySelector('[data-inspector-caliber="true"]'), null, '来源口径 deleted');
    assert.equal(inspector.querySelector('[data-inspector-usage="true"]'), null, 'Duplicate usage/mode row deleted');
    assert.equal(inspector.querySelector('.fg-inspector-row-warn'), null, 'Mid-run retried yellow warning deleted');
    assert.equal(inspector.querySelector('[data-inspector-archive="true"]'), null, '归档会话 moved out of Inspector');
    assert.doesNotMatch(inspector.textContent, /工作台 MCP|挂载投研技能|来源口径|所属专题|归档会话|自动重试恢复/);
    assert.doesNotMatch(inspector.textContent, /\(dsh\)|\(agy\)/i);

    // Section 2: Compact single-line header metrics (410s + 69s = 479s = 7m 59s; 2.4M + 1.0M = 3.4M tok) + turns & collaborators
    const metricsEl = inspector.querySelector('[data-inspector-summary-metrics="true"]');
    assert.ok(metricsEl, 'Section 2 header displays compact total elapsed + abbreviated tokens');
    assert.equal(metricsEl.textContent, '7m 59s · 3.4M tok');
    assert.match(inspector.textContent, /轮次与协作 · 共 2 轮 · 2 协作者/);
    assert.ok(inspector.querySelector('[data-inspector-turn-kind="collaboration"]'));
    assert.ok(inspector.querySelector('[data-inspector-turn-kind="cross_review"]'));
    assert.ok(inspector.querySelector('[data-inspector-collaborator="b_quant"]'));
    assert.ok(inspector.querySelector('[data-inspector-collaborator="b_bear"]'));

    // Opening Inspector with only unconfigured channels keeps 完成通知 hidden
    mockDeliveryChannels = [{ id: 'ch_off', name: '未配置', kind: 'email', enabled: true, configured: false }];
    env.root.querySelector('button[aria-label="会话概览"]').click();
    await flush(60);
    assert.equal(linkageFetchCount, 1);
    assert.equal(inspector.querySelector('[data-inspector-notify="true"]'), null, 'Unconfigured channel keeps 完成通知 hidden');

    // Opening Inspector after a usable channel is configured reveals 完成通知
    mockDeliveryChannels = [{ id: 'ch_feishu', name: '飞书群', kind: 'feishu', enabled: true, configured: true }];
    env.root.querySelector('button[aria-label="会话概览"]').click();
    await flush(60);
    const notifyRow = inspector.querySelector('[data-inspector-notify="true"]');
    assert.ok(notifyRow, 'Configured external channel reveals 完成通知 row');
    const notifyCheckbox = notifyRow.querySelector('input[type="checkbox"]');
    assert.equal(notifyCheckbox.checked, false, '完成通知 defaults OFF');
    notifyCheckbox.click();
    await flush(60);
    assert.ok(contextCalls.some((c) => c.notifyOnComplete === true && c.notifyChannelIds?.[0] === 'ch_feishu'));

    // 2. Dynamic pinned skills row + compact K-token abbreviation (130s = 2m 10s, 330K tok)
    paintWithDetail(
      sampleV3M3Detail({
        has_configured_delivery_channels: false,
        mounted_capabilities: {
          mcp_modules: [],
          pinned_skills: [{ id: 'seth-klarman-perspective', name: '赛思·克拉曼视角', pinned: true }],
          active_skills: [],
          as_of: '',
        },
        turns: [
          {
            turn_id: 't-k',
            harness_id: 'builtin-external-dsh',
            harness_name: 'DeepSeek Harness (dsh)',
            model: 'deepseek-v4-pro',
            status: 'completed',
            duration_ms: 130000,
            token_usage: { input_tokens: 300000, output_tokens: 30000 },
          },
        ],
        messages: [
          { id: 'uk1', turn_id: 't-k', role: 'user', text: '评估安全边际' },
          { id: 'ak1', turn_id: 't-k', role: 'assistant', text: '安全边际测算完成。' },
        ],
      }),
    );
    await flush(60);
    const metricsK = env.root.querySelector('[data-inspector-summary-metrics="true"]');
    assert.equal(metricsK.textContent, '2m 10s · 330K tok');
    const pinnedRow = env.root.querySelector('[data-inspector-pinned-skills="true"]');
    assert.ok(pinnedRow, 'Pinned skills row appears dynamically when pinnedSkills non-empty');
    const removeSkillBtn = pinnedRow.querySelector('[data-remove-pinned-skill="seth-klarman-perspective"]');
    assert.ok(removeSkillBtn);
    removeSkillBtn.click();
    await flush(50);
    assert.ok(contextCalls.some((c) => Array.isArray(c.pinnedSkills) && c.pinnedSkills.length === 0));

    // 3. Left History Sidebar session management modal exposes 所属专题 & 归档会话
    const manageBtn = Array.from(env.root.querySelectorAll('.fg-m2-history button')).find((b) =>
      String(b.getAttribute('aria-label') || '').startsWith('管理 '),
    );
    assert.ok(manageBtn, 'Sidebar session row has manage action button');
    manageBtn.click();
    await flush(60);
    const folderField = env.root.querySelector('[data-sidebar-manage-folder="true"]');
    assert.ok(folderField && folderField.textContent.includes('所属专题'), 'Sidebar modal exposes 所属专题 selector');
    const archiveBtn = env.root.querySelector('[data-sidebar-manage-archive="true"]');
    assert.ok(archiveBtn && archiveBtn.textContent.includes('归档会话'), 'Sidebar modal exposes 归档会话 action');
    archiveBtn.click();
    await flush(60);
    assert.ok(orgCalls.some((c) => c.sid === 'fg_v3_m3' && c.patch.archived === true));

    // 4. DeepSeek Harness Thinking Level Picker & clean composer model pill
    const pickerTrigger = env.root.querySelector('.fg-picker-trigger');
    assert.ok(pickerTrigger, 'Model picker trigger present');
    assert.match(pickerTrigger.textContent, /DeepSeek-V4\.1-Flash · High/);
    assert.doesNotMatch(pickerTrigger.textContent, /\(dsh\)/i);
    pickerTrigger.click();
    await flush(60);
    const dshRailBtn = env.root.querySelector('[data-rail-tab="builtin-external-dsh"]');
    assert.ok(dshRailBtn, 'DeepSeek Harness rail tab present');
    dshRailBtn.click();
    await flush(40);
    const levelsPane = env.root.querySelector('[data-picker-levels]');
    assert.ok(levelsPane, 'Thinking Level right-hand pane renders for DeepSeek Harness');
    const levelIds = Array.from(levelsPane.querySelectorAll('[data-picker-level]'), (b) => b.getAttribute('data-picker-level'));
    assert.deepEqual(levelIds, ['off', 'low', 'high', 'max']);
    levelsPane.querySelector('[data-picker-level="low"]').click();
    await flush(50);
    const lastSelection = JSON.parse(modelChanges.at(-1));
    assert.deepEqual(lastSelection, {
      kind: 'external_harness',
      harnessId: 'builtin-external-dsh',
      model: 'deepseek-flash',
      reasoningEffort: 'low',
    });

    wb.destroy?.();
  } finally {
    env.restore();
  }
});

test('V3-M3 mounted UI: T3 Code smooth ⌄ 滚动到底部 pill & overflow-aware soft edge fade masks', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m3_scroll=${Date.now()}`);
    const wb = shell.createWorkbench(env.root);
    const catalog = {
      harnesses: sampleV3M3Harnesses(),
      harnessSessions: [
        { id: 'fg_v3_m3', title: '长对话测试', harness_id: 'builtin-external-dsh', model: 'deepseek-flash', mode: 'deep', status: 'completed', updated_at: Math.floor(Date.now() / 1000) },
      ],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };
    const detail = sampleV3M3Detail();
    const route = { page: 'fingpt', terminal: true, sessionId: detail.id };
    const state = {
      route,
      detail,
      draft: '',
      researchMode: 'deep',
      researchAsOf: '',
      selectedHarnessId: detail.harness_id,
      selectedHarnessModel: detail.model,
      selectedReasoningEffort: 'high',
      toolIds: [],
      methodIds: [],
    };
    const terminal = terminalModel({
      api: {},
      controller: { state, setDraft() {}, cancel: async () => {} },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
    });
    terminal.openReferences = () => {};
    terminal.skills = async () => [];
    terminal.methods = async () => [];

    wb.paint({
      className: 'app-shell context-open',
      topbar: topbarModel({ route, contextOpen: true }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog, terminal }),
    });
    await flush(80);

    // 1. Main .fg-feed scroll pill & overflow-aware fade attributes
    const feedEl = env.root.querySelector('.fg-feed');
    const feedPill = env.root.querySelector('[data-scroll-bottom-pill="feed"]');
    assert.ok(feedEl, '.fg-feed mounted');
    assert.ok(feedPill, 'Floating circular ⌄ scroll-to-bottom button mounted inside .fg-reader');
    assert.equal(feedPill.textContent.trim(), '');
    assert.equal(feedPill.getAttribute('aria-label'), '滚动到底部');
    assert.equal(feedPill.getAttribute('data-tooltip'), '滚动到底部');
    assert.equal(feedPill.getAttribute('data-visible'), 'false', 'Hidden when resting at bottom / no overflow');

    // No overflow: both fade attributes absent
    feedEl.scrollHeight = 500;
    feedEl.clientHeight = 600;
    feedEl.scrollTop = 0;
    feedEl.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(30);
    assert.equal(feedEl.getAttribute('data-fade-top'), null, 'No top fade without overflow');
    assert.equal(feedEl.getAttribute('data-fade-bottom'), null, 'No bottom fade without overflow');

    // Overflow at top: only bottom fade active, pill visible
    feedEl.scrollHeight = 2400;
    feedEl.clientHeight = 600;
    feedEl.scrollTop = 0;
    feedEl.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(30);
    assert.equal(feedEl.getAttribute('data-fade-top'), null, 'Resting at top stays 100% crisp (no top fade)');
    assert.equal(feedEl.getAttribute('data-fade-bottom'), 'true', 'Bottom edge fades when content overflows below');
    assert.equal(feedPill.getAttribute('data-visible'), 'true', '⌄ 滚动到底部 pill appears when scrolled away');

    // Overflow partway scrolled: both top & bottom fades active
    feedEl.scrollTop = 500;
    feedEl.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(30);
    assert.equal(feedEl.getAttribute('data-fade-top'), 'true', 'Top edge fades when scrolled past top');
    assert.equal(feedEl.getAttribute('data-fade-bottom'), 'true', 'Bottom edge fades when content remains below');

    // Clicking ⌄ 滚动到底部 calls scrollTo({ top: 2400, behavior: 'smooth' })
    feedEl._scrollToCalls = [];
    feedPill.click();
    await flush(30);
    assert.equal(feedEl._scrollToCalls.length, 1);
    assert.deepEqual(feedEl._scrollToCalls[0], { top: 2400, behavior: 'smooth' });

    // Upward wheel mid-animation immediately releases auto-follow and re-shows pill on scroll
    feedEl.scrollTop = 900;
    feedEl.dispatchEvent(new env.Event('wheel', { bubbles: true, deltaY: -40 }));
    feedEl.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(30);
    assert.equal(feedPill.getAttribute('data-visible'), 'true', 'Upward wheel mid-animation releases auto-follow');

    // Reduced motion respects behavior: 'auto'
    env.setReducedMotion(true);
    feedEl._scrollToCalls = [];
    feedPill.click();
    await flush(30);
    assert.deepEqual(feedEl._scrollToCalls[0], { top: 2400, behavior: 'auto' });
    env.setReducedMotion(false);

    // Resting at bottom: only top fade active, bottom crisp, pill hidden
    feedEl.scrollTop = 1800;
    feedEl.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(30);
    assert.equal(feedEl.getAttribute('data-fade-top'), 'true');
    assert.equal(feedEl.getAttribute('data-fade-bottom'), null, 'Resting at bottom stays 100% crisp (no bottom fade)');
    assert.equal(feedPill.getAttribute('data-visible'), 'false');

    // 2. Left history list overflow-aware fade
    const historyEl = env.root.querySelector('.fg-history-list');
    assert.ok(historyEl, '.fg-history-list mounted');
    historyEl.scrollHeight = 1400;
    historyEl.clientHeight = 500;
    historyEl.scrollTop = 200;
    historyEl.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(20);
    assert.equal(historyEl.getAttribute('data-fade-top'), 'true');
    assert.equal(historyEl.getAttribute('data-fade-bottom'), 'true');
    historyEl.scrollTop = 0;
    historyEl.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(20);
    assert.equal(historyEl.getAttribute('data-fade-top'), null);
    assert.equal(historyEl.getAttribute('data-fade-bottom'), 'true');

    // 3. Right Research Space scroll container fade & smooth ⌄ 滚动到底部 pill
    const rpScroll = env.root.querySelector('.fg-m2-panel-body');
    const rpPill = env.root.querySelector('[data-scroll-bottom-pill="research"]');
    assert.ok(rpScroll, 'Research Space .fg-m2-panel-body mounted');
    assert.ok(rpPill, 'Research Space circular ⌄ scroll-to-bottom button mounted');
    assert.equal(rpPill.textContent.trim(), '');
    assert.equal(rpPill.getAttribute('aria-label'), '滚动到底部');
    assert.equal(rpPill.getAttribute('data-tooltip'), '滚动到底部');
    rpScroll.scrollHeight = 1600;
    rpScroll.clientHeight = 500;
    rpScroll.scrollTop = 250;
    rpScroll.dispatchEvent(new env.Event('scroll', { bubbles: false }));
    await flush(30);
    assert.equal(rpScroll.getAttribute('data-fade-top'), 'true');
    assert.equal(rpScroll.getAttribute('data-fade-bottom'), 'true');
    assert.equal(rpPill.getAttribute('data-visible'), 'true');
    rpScroll._scrollToCalls = [];
    rpPill.click();
    await flush(30);
    assert.deepEqual(rpScroll._scrollToCalls[0], { top: 1600, behavior: 'smooth' });

    // 4. User bubble hover metadata/action bar (time + copy + edit)
    const userTurn = env.root.querySelector('[data-user-turn="true"]');
    assert.ok(userTurn, 'User bubble wrapped in .fg-user-turn');
    const userMeta = userTurn.querySelector('[data-user-meta="true"]');
    assert.ok(userMeta, 'User hover meta bar mounted below user bubble');
    const userCopyBtn = userMeta.querySelector('[data-user-copy="true"]');
    const userEditBtn = userMeta.querySelector('[data-user-edit="true"]');
    assert.ok(userCopyBtn && userEditBtn, 'Copy and Edit buttons exist below user bubble');
    userCopyBtn.click();
    await flush(30);
    assert.equal(userCopyBtn.getAttribute('data-copied'), 'true', 'Copy button enters copied state');
    userEditBtn.click();
    await flush(40);
    const editorEl = env.root.querySelector('#fingpt-question');
    assert.ok((editorEl?.textContent || '').trim().length > 0, 'Clicking Edit refills original prompt into composer');

    wb.destroy?.();
  } finally {
    env.restore();
  }
});

test('V3-M3 hard frontend gates: app.mjs <= 262,144 B, token-only V3-M3 CSS, popover & overflow fade masks', () => {
  const appMjsSize = fs.statSync(path.join(ROOT, 'app/research_web/ui/app.mjs')).size;
  assert.ok(appMjsSize <= 262_144, `app.mjs (${appMjsSize} B) must stay <= 262,144 B`);

  const css = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css'),
    'utf8',
  );
  const v3m3Marker = css.indexOf('FinGPT V3-M3 — Overflow-Aware Soft Edge Fade');
  assert.ok(v3m3Marker > 0, 'V3-M3 CSS section must exist');
  const v3m3Css = css.slice(v3m3Marker);
  assert.doesNotMatch(v3m3Css, /#[0-9a-fA-F]{3,8}\b/, 'V3-M3 CSS must contain zero bare hex colors');
  assert.match(v3m3Css, /\.fg-feed,\s*\.fg-history-list,\s*\.fg-desk-scroll/s);
  assert.match(v3m3Css, /\[data-fade-top='true'\]:not\(\[data-fade-bottom='true'\]\)/);
  assert.match(v3m3Css, /\[data-fade-bottom='true'\]:not\(\[data-fade-top='true'\]\)/);
  assert.match(v3m3Css, /\[data-fade-top='true'\]\[data-fade-bottom='true'\]/);
  assert.match(v3m3Css, /mask-image:\s*linear-gradient\(/);

  assert.match(css, /#app \.app-shell \.fg-bottom\[data-visible='true'\]/);
  assert.match(css, /#app \.app-shell \.fg-bottom\s*\{[^}]*left:\s*0;\s*right:\s*0;\s*margin-inline:\s*auto;/s);
  assert.match(css, /#app \.app-shell \.fg-bottom\[data-visible='true'\]:active:not\(:disabled\)\s*\{[^}]*transform:\s*translate3d\(0,\s*0,\s*0\)\s*scale\(0\.96\);/s);
  assert.match(css, /#app \.fg-overview\.fg-session-inspector:not\(:popover-open\)\s*\{[^}]*display:\s*none;/);
  assert.match(css, /#app \.fg-overview\.fg-session-inspector:popover-open\s*\{[^}]*display:\s*flex;/);
});
