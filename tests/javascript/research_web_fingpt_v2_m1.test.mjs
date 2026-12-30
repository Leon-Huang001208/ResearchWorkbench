import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  applyHarnessEvent,
  cleanHarnessDisplayName,
  createFingptM2Client,
  formatCliErrorInfo,
  projectHarnessSession,
  unwrapToolCallMeta,
} from '../../app/research_web/ui/fingpt-harness-client.mjs';
import { terminalModel } from '../../app/research_web/ui/fingpt-terminal.mjs';
import { fingptWorkspaceModel, primaryRailModel, topbarModel } from '../../app/research_web/ui/shell-bridge.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const SHELL_DIST_ENTRY = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');

function flush(ms = 60) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function createDomEnv() {
  const listenersSymbol = Symbol('listeners');

  function matchSimpleSelector(el, selector) {
    if (!el || el.nodeType !== 1) return false;
    const sel = selector.trim();
    if (!sel || sel === '*') return true;
    const parts = sel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|:[a-zA-Z0-9_-]+(?:\([^)]*\))?|[a-zA-Z0-9_-]+)/g);
    if (!parts) return false;
    for (const part of parts) {
      if (part.startsWith('#')) {
        if (el.getAttribute('id') !== part.slice(1)) return false;
      } else if (part.startsWith('.')) {
        if (!(el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1))) return false;
      } else if (part.startsWith('[')) {
        const inner = part.slice(1, -1);
        const containsIdx = inner.indexOf('*=');
        const eq = inner.indexOf('=');
        if (containsIdx !== -1) {
          const attrName = inner.slice(0, containsIdx).trim();
          const expected = inner.slice(containsIdx + 2).trim().replace(/^['"]|['"]$/g, '');
          if (!String(el.getAttribute(attrName) || '').includes(expected)) return false;
        } else if (eq === -1) {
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
    }
    preventDefault() { if (this.cancelable) this.defaultPrevented = true; }
    stopPropagation() { this._stopped = true; }
  }

  class Node {
    constructor(nodeType, doc) {
      this.nodeType = nodeType;
      this.ownerDocument = doc;
      this.parentNode = null;
      this.childNodes = [];
      this[listenersSymbol] = new Map();
    }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes.at(-1) || null; }
    get nextSibling() {
      if (!this.parentNode) return null;
      const i = this.parentNode.childNodes.indexOf(this);
      return i >= 0 ? this.parentNode.childNodes[i + 1] || null : null;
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
      this.childNodes.splice(idx < 0 ? this.childNodes.length : idx, 0, child);
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx >= 0) this.childNodes.splice(idx, 1);
      child.parentNode = null;
      return child;
    }
    contains(other) {
      let cur = other;
      while (cur) { if (cur === this) return true; cur = cur.parentNode; }
      return false;
    }
    addEventListener(type, fn) {
      if (!this[listenersSymbol].has(type)) this[listenersSymbol].set(type, new Set());
      this[listenersSymbol].get(type).add(fn);
    }
    removeEventListener(type, fn) { this[listenersSymbol].get(type)?.delete(fn); }
    dispatchEvent(event) {
      event.target = event.target || this;
      let cur = this;
      while (cur) {
        event.currentTarget = cur;
        for (const fn of [...(cur[listenersSymbol].get(event.type) || [])]) fn.call(cur, event);
        if (!event.bubbles || event._stopped) break;
        cur = cur.parentNode;
      }
      return !event.defaultPrevented;
    }
  }

  class TextNode extends Node {
    constructor(text, doc) { super(3, doc); this.nodeValue = String(text); }
    get textContent() { return this.nodeValue; }
    set textContent(v) { this.nodeValue = String(v); }
  }

  class CommentNode extends Node {
    constructor(text, doc) { super(8, doc); this.nodeValue = String(text); }
  }

  class Element extends Node {
    constructor(tagName, doc, ns = 'http://www.w3.org/1999/xhtml') {
      super(1, doc);
      this.tagName = ns === 'http://www.w3.org/1999/xhtml' ? tagName.toUpperCase() : tagName;
      this.nodeName = this.tagName;
      this.namespaceURI = ns;
      this._attrs = new Map();
      this.style = {
        setProperty: (k, v) => { this.style[k] = v; },
        removeProperty: (k) => { delete this.style[k]; },
      };
      this.dataset = {};
      this._value = '';
      this._checked = false;
      this.disabled = false;
      this.oninput = null;
    }
    get checked() { return this._checked; }
    set checked(v) { this._checked = Boolean(v); }
    get id() { return this.getAttribute('id') || ''; }
    set id(v) { this.setAttribute('id', v); }
    get type() { return this.getAttribute('type') || ''; }
    set type(v) { this.setAttribute('type', v); }
    get className() { return this.getAttribute('class') || ''; }
    set className(v) { this.setAttribute('class', v); }
    get value() { return this._value; }
    set value(v) { this._value = v == null ? '' : String(v); }
    get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
    get options() { return this.querySelectorAll('option'); }
    setAttribute(name, val) {
      const k = String(name);
      const s = String(val);
      this._attrs.set(k, s);
      if (k === 'disabled') this.disabled = true;
      if (k === 'value') this._value = s;
      if (k.startsWith('data-')) {
        const prop = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[prop] = s;
      }
    }
    getAttribute(name) { return this._attrs.has(name) ? this._attrs.get(name) : null; }
    hasAttribute(name) { return this._attrs.has(name); }
    removeAttribute(name) {
      this._attrs.delete(name);
      if (name === 'disabled') this.disabled = false;
    }
    get textContent() {
      return this.childNodes.map((c) => (c.nodeType === 3 ? c.nodeValue : c.nodeType === 1 ? c.textContent : '')).join('');
    }
    set textContent(v) {
      this.childNodes = [];
      if (v !== '' && v != null) this.appendChild(new TextNode(v, this.ownerDocument));
    }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = v; }
    getBoundingClientRect() { return { left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0 }; }
    focus() { this.ownerDocument.activeElement = this; }
    blur() {}
    scrollIntoView() {}
    hidePopover() {}
    showModal() { this.open = true; this.setAttribute('open', ''); }
    close() { this.open = false; this.removeAttribute('open'); }
    click() {
      if (this.tagName === 'INPUT' && (this.type === 'checkbox' || this.getAttribute('type') === 'checkbox')) {
        this._checked = !this._checked;
        this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true }));
        this.dispatchEvent(new DomEvent('change', { bubbles: true }));
        return;
      }
      this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true }));
    }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) { if (matchSelector(cur, sel)) return cur; cur = cur.parentNode; }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) { if (matchSelector(c, sel)) out.push(c); walk(c); }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  class Document extends Node {
    constructor() {
      super(9, null);
      this.ownerDocument = this;
      this.documentElement = new Element('html', this);
      this.head = new Element('head', this);
      this.body = new Element('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.activeElement = this.body;
      this.defaultView = null;
      this.oninput = null;
    }
    createElement(tag) { return new Element(tag, this); }
    createElementNS(ns, tag) { return new Element(tag, this, ns); }
    createTextNode(t) { return new TextNode(t, this); }
    createComment(t) { return new CommentNode(t, this); }
    getElementById(id) { return this.documentElement.querySelector(`#${id}`); }
    querySelector(sel) { return this.documentElement.querySelector(sel); }
    querySelectorAll(sel) { return this.documentElement.querySelectorAll(sel); }
  }

  const doc = new Document();
  class HTMLIFrameElement extends Element {}
  class HTMLInputElement extends Element {}
  class HTMLTextAreaElement extends Element {}
  class HTMLSelectElement extends Element {}
  class HTMLDialogElement extends Element {}
  class SVGElement extends Element {}
  const store = new Map();
  const storage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
    removeItem: (k) => { store.delete(k); },
  };
  const timers = new Set();
  const trackTimeout = (fn, ms) => {
    const id = setTimeout(() => { timers.delete(id); fn(); }, ms);
    timers.add(id);
    return id;
  };
  const trackClearTimeout = (id) => { timers.delete(id); clearTimeout(id); };
  const winListeners = new Map();
  const win = {
    document: doc,
    location: { hash: '#/fingpt?view=ask', search: '', origin: 'http://127.0.0.1:18088' },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { winListeners.get(type)?.delete(fn); },
    dispatchEvent(evt) {
      for (const fn of [...(winListeners.get(evt.type) || [])]) fn(evt);
      return true;
    },
    requestAnimationFrame: (fn) => trackTimeout(fn, 0),
    cancelAnimationFrame: (id) => trackClearTimeout(id),
    setTimeout: trackTimeout,
    clearTimeout: trackClearTimeout,
    localStorage: storage,
    sessionStorage: storage,
    HTMLElement: Element,
    Element,
    Node,
    HTMLIFrameElement,
    HTMLInputElement,
    HTMLTextAreaElement,
    HTMLSelectElement,
    HTMLDialogElement,
    SVGElement,
    Event: DomEvent,
    CustomEvent: DomEvent,
    navigator: { clipboard: { writeText: async () => {} } },
  };
  doc.defaultView = win;

  const keys = [
    'window', 'document', 'HTMLElement', 'Element', 'Node', 'HTMLIFrameElement',
    'HTMLInputElement', 'HTMLTextAreaElement', 'HTMLSelectElement', 'HTMLDialogElement',
    'SVGElement', 'matchMedia', 'requestAnimationFrame', 'cancelAnimationFrame',
    'CustomEvent', 'localStorage', 'sessionStorage',
  ];
  const originals = {};
  for (const k of keys) originals[k] = Object.getOwnPropertyDescriptor(globalThis, k);
  const assign = (k, v) => Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
  assign('window', win);
  assign('document', doc);
  assign('HTMLElement', Element);
  assign('Element', Element);
  assign('Node', Node);
  assign('HTMLIFrameElement', HTMLIFrameElement);
  assign('HTMLInputElement', HTMLInputElement);
  assign('HTMLTextAreaElement', HTMLTextAreaElement);
  assign('HTMLSelectElement', HTMLSelectElement);
  assign('HTMLDialogElement', HTMLDialogElement);
  assign('SVGElement', SVGElement);
  assign('matchMedia', win.matchMedia);
  assign('requestAnimationFrame', win.requestAnimationFrame);
  assign('cancelAnimationFrame', win.cancelAnimationFrame);
  assign('CustomEvent', DomEvent);
  assign('localStorage', storage);
  assign('sessionStorage', storage);

  return {
    doc,
    win,
    Event: DomEvent,
    cleanup() {
      for (const id of timers) clearTimeout(id);
      timers.clear();
      for (const k of keys) {
        if (originals[k]) Object.defineProperty(globalThis, k, originals[k]);
        else delete globalThis[k];
      }
    },
  };
}

function sampleHarnesses() {
  return {
    allowed: true,
    access_allowed: true,
    preference: { harness_id: 'builtin-codex', model: 'gpt-5.4', reasoning_effort: 'high' },
    items: [
      {
        id: 'builtin-codex',
        name: 'Codex',
        kind: 'local_cli',
        builtin: true,
        enabled: true,
        fingpt_supported: true,
        available: true,
        status: 'ready',
        default_model: 'gpt-5.4',
        model_entries: [
          {
            id: 'gpt-5.4',
            label: 'GPT-5.4',
            enabled: true,
            favorite: true,
            reasoning_levels: [
              { id: 'medium', label: 'Medium' },
              { id: 'high', label: 'High' },
            ],
            default_reasoning_effort: 'high',
          },
        ],
      },
      {
        id: 'builtin-agy',
        name: 'Antigravity (agy)',
        kind: 'local_cli',
        builtin: true,
        enabled: true,
        fingpt_supported: true,
        available: true,
        status: 'ready',
        default_model: 'gemini-3-pro',
        available_models: ['gemini-3-pro'],
      },
      {
        id: 'builtin-external-dsh',
        name: 'DeepSeek Harness (dsh)',
        kind: 'external_dsh',
        builtin: true,
        enabled: true,
        fingpt_supported: true,
        available: true,
        status: 'ready',
        default_model: 'deepseek-reasoner',
        available_models: ['deepseek-reasoner'],
      },
    ],
  };
}

function sampleV2Detail(overrides = {}) {
  return {
    id: 'fg-v2-1',
    title: '中际旭创 800G 光模块深度研究',
    session_family: 'external_harness',
    execution_engine: 'external_harness',
    fingpt_terminal: true,
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    reasoning_effort: 'high',
    mode: 'agent',
    status: 'completed',
    as_of: '2025-12-31',
    can_cancel: false,
    mounted_capabilities: {
      mcp_modules: [
        { id: 'datahub', label: 'DataHub', enabled: true },
        { id: 'pit', label: 'PIT', enabled: true },
        { id: 'knowledge', label: '知识库', enabled: true },
        { id: 'intel', label: '情报日历', enabled: true },
      ],
      active_skills: [{ id: 'seth-klarman-perspective', name: '赛思·克拉曼视角', pinned: true, source: 'explicit' }],
      pinned_skills: [{ id: 'seth-klarman-perspective', name: '赛思·克拉曼视角' }],
      as_of: '2025-12-31',
    },
    organization: { pinned: false, archived: false, folder_id: 'fld-ai' },
    quality_summary: {
      source_count: 3,
      datahub_count: 1,
      web_count: 1,
      document_count: 1,
      gaps: [],
    },
    turns: [
      {
        turn_id: 'turn-1',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        reasoning_effort: 'high',
        transport_used: 'acp',
        mode: 'agent',
        status: 'completed',
        duration_ms: 272000,
        completed_at: '2026-12-25T10:25:00+08:00',
        token_usage: { input_tokens: 18000, output_tokens: 4200, cache_read_tokens: 6000 },
        timeline: [
          {
            id: 'tl-1',
            seq: 1,
            turn_id: 'turn-1',
            type: 'narration',
            kind: 'narration',
            status: 'info',
            summary: '先核对中际旭创的证券代码与最新财务快照，再拉取行业资本开支线索。',
          },
          {
            id: 'tl-2',
            seq: 2,
            turn_id: 'turn-1',
            type: 'action',
            kind: 'thinking',
            status: 'completed',
            summary: '推理思考',
            detail: '',
          },
          {
            id: 'tl-3',
            seq: 3,
            turn_id: 'turn-1',
            type: 'action',
            kind: 'tool_call',
            tool_name: 'rwb_datahub_execute_tool',
            inner_tool_name: 'search_assets',
            arguments: { tool_name: 'search_assets', arguments: { query: '中际旭创' } },
            status: 'completed',
            summary: 'rwb_datahub_execute_tool',
            duration_ms: 320,
          },
          {
            id: 'tl-4',
            seq: 4,
            turn_id: 'turn-1',
            type: 'action',
            kind: 'tool_call',
            tool_name: 'rwb_datahub_execute_tool',
            inner_tool_name: 'get_stock_financials',
            arguments: { tool_name: 'get_stock_financials', arguments: { asset: '300308.SZ' } },
            status: 'completed',
            summary: 'rwb_datahub_execute_tool',
            duration_ms: 480,
          },
          {
            id: 'tl-5',
            seq: 5,
            turn_id: 'turn-1',
            type: 'action',
            kind: 'tool_call',
            tool_name: 'mcp__rwb-datahub__get_stock_quote',
            arguments: { asset: '300308.SZ' },
            status: 'failed',
            summary: 'mcp__rwb-datahub__get_stock_quote',
            duration_ms: 210,
          },
          {
            id: 'tl-6',
            seq: 6,
            turn_id: 'turn-1',
            type: 'action',
            kind: 'skill',
            skill_id: 'seth-klarman-perspective',
            skill_name: '赛思·克拉曼视角',
            status: 'completed',
            summary: '调用技能 · 赛思·克拉曼视角',
            duration_ms: 95,
          },
          {
            id: 'tl-7',
            seq: 7,
            turn_id: 'turn-1',
            type: 'system_milestone',
            kind: 'compaction',
            status: 'info',
            summary: '上下文已压缩',
          },
          {
            id: 'tl-8',
            seq: 8,
            turn_id: 'turn-1',
            type: 'narration',
            kind: 'narration',
            status: 'info',
            summary: '已完成安全边际与自由现金流测算，开始汇总最终研报。',
          },
        ],
      },
      {
        turn_id: 'turn-2',
        harness_id: 'builtin-agy',
        harness_name: 'Antigravity (agy)',
        model: 'gemini-3-pro',
        transport_used: 'cli',
        mode: 'agent',
        status: 'completed',
        duration_ms: 37500,
        token_usage: { input_tokens: 4000, output_tokens: 1200, cache_read_tokens: 1000 },
      },
    ],
    messages: [
      { id: 'u1', turn_id: 'turn-1', role: 'user', text: '分析中际旭创 300308.SZ 估值与安全边际' },
      {
        id: 'a1',
        turn_id: 'turn-1',
        role: 'assistant',
        text: [
          '# 中际旭创估值与安全边际报告',
          '',
          '核心结论：300308.SZ 受益于 800G/1.6T 放量 [S1]。',
          '',
          '## 外部网页来源（非 DataHub）',
          '- https://example.com/optical-capex-2026',
          '- https://example.com/800g-shipments',
          '',
          '## 交付文件',
          '- artifacts/margin_sensitivity.csv',
          '- artifacts/valuation_band.png',
        ].join('\n'),
        turn_meta: {
          turn_id: 'turn-1',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          reasoning_effort: 'high',
          transport_used: 'acp',
          duration_ms: 272000,
          completed_at: '2026-12-25T10:25:00+08:00',
          token_usage: { input_tokens: 18000, output_tokens: 4200, cache_read_tokens: 6000 },
        },
      },
    ],
    plan: [],
    steps: [
      {
        id: 'st-1',
        turn_id: 'turn-1',
        kind: 'tool_call',
        tool_name: 'rwb_datahub_execute_tool',
        inner_tool_name: 'search_assets',
        arguments: { tool_name: 'search_assets', arguments: { query: '中际旭创' } },
        title: 'rwb_datahub_execute_tool',
        status: 'completed',
        duration_ms: 320,
      },
      {
        id: 'st-2',
        turn_id: 'turn-1',
        kind: 'skill',
        skill_id: 'seth-klarman-perspective',
        skill_name: '赛思·克拉曼视角',
        title: '调用技能 · 赛思·克拉曼视角',
        status: 'completed',
        duration_ms: 95,
      },
    ],
    sources: [
      { id: 'S1', turn_id: 'turn-1', source_kind: 'datahub', title: '300308.SZ 财务快照', dataset_id: 'ds-300308' },
      { id: 'S2', turn_id: 'turn-1', source_kind: 'web', title: '光模块资本开支跟踪', url: 'https://example.com/optical-capex-2026' },
      { id: 'S3', turn_id: 'turn-1', source_kind: 'document', title: '中际旭创调研纪要.pdf' },
    ],
    artifact_files: [
      {
        path: 'artifacts/valuation_band.png',
        name: 'valuation_band.png',
        category: 'artifacts',
        mime_type: 'image/png',
        preview_url: '/api/research/fingpt-harness/sessions/fg-v2-1/files/artifacts/valuation_band.png',
      },
    ],
    input_files: [],
    workspace_files: [
      {
        path: 'artifacts/valuation_band.png',
        name: 'valuation_band.png',
        category: 'artifacts',
        mime_type: 'image/png',
        preview_url: '/api/research/fingpt-harness/sessions/fg-v2-1/files/artifacts/valuation_band.png',
      },
    ],
    ...overrides,
  };
}

test('V2-M1 client helpers: cleanHarnessDisplayName, unwrapToolCallMeta, formatCliErrorInfo, SSE narration isolation & skills/context endpoints', async () => {
  assert.equal(cleanHarnessDisplayName('Antigravity (agy)'), 'Antigravity');
  assert.equal(cleanHarnessDisplayName('DeepSeek Harness (dsh)'), 'DeepSeek Harness');
  assert.equal(cleanHarnessDisplayName('Codex'), 'Codex');

  const unwrapped = unwrapToolCallMeta({
    tool_name: 'rwb_datahub_execute_tool',
    arguments: { tool_name: 'search_assets', arguments: { query: '中际旭创' } },
    title: 'rwb_datahub_execute_tool',
  });
  assert.equal(unwrapped.toolName, 'search_assets');
  assert.equal(unwrapped.innerToolName, 'search_assets');
  assert.equal(unwrapped.displaySummary, 'search_assets · 中际旭创');

  const skillMeta = unwrapToolCallMeta({
    tool_name: 'get_skill_guide',
    skill_id: 'seth-klarman-perspective',
    skill_name: '赛思·克拉曼视角',
  });
  assert.equal(skillMeta.skillName, '赛思·克拉曼视角');
  assert.equal(skillMeta.displaySummary, '调用技能 · 赛思·克拉曼视角');

  const credErr = formatCliErrorInfo('MISSING_CREDENTIAL: ANTHROPIC_API_KEY not configured');
  assert.ok(credErr && credErr.needsAgentSettings === true);
  assert.match(credErr.title, /凭据未配置/);

  // SSE narration event MUST go into timeline and NEVER pollute assistant final_answer message
  let detail = sampleV2Detail({
    status: 'running',
    active_turn_id: 'turn-live',
    messages: [{ id: 'u-live', turn_id: 'turn-live', role: 'user', text: '查询贵州茅台' }],
    turns: [{ turn_id: 'turn-live', status: 'running', timeline: [] }],
    timeline: [],
  });
  detail = applyHarnessEvent(detail, 'narration', {
    seq: 1,
    turn_id: 'turn-live',
    text: '我先检索茅台财务快照，再核对现金流。',
  });
  assert.equal(detail.messages.filter((m) => m.role === 'assistant').length, 0, 'narration must NEVER append to assistant final_answer');
  assert.equal(detail.timeline.length, 1);
  assert.equal(detail.timeline[0].type, 'narration');
  assert.equal(detail.timeline[0].summary, '我先检索茅台财务快照，再核对现金流。');

  // projectHarnessSession projects mountedCapabilities, clean brand names, and unwrapped timeline
  const proj = projectHarnessSession(sampleV2Detail());
  assert.equal(proj.mountedCapabilities.mcpModules.length, 4);
  assert.equal(proj.mountedCapabilities.pinnedSkills[0].name, '赛思·克拉曼视角');
  assert.equal(proj.turns[1].turnMeta.harnessName, 'Antigravity', 'Projected turnMeta strips (agy)');
  assert.equal(proj.turns[0].timeline[2].innerToolName, 'search_assets');
  assert.equal(proj.turns[0].timeline[2].summary, 'search_assets · 中际旭创');

  // M2 client listSkills & updateContext endpoints
  const calls = [];
  const client = createFingptM2Client('/api/research/fingpt-harness', async (url, init = {}) => {
    calls.push({ url: String(url), method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : null });
    if (String(url).includes('/skills')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          items: [
            {
              id: 'seth-klarman-perspective',
              name: '赛思·克拉曼视角',
              description: '用永久损失与安全边际判断买价',
              category: '大师视角',
            },
          ],
        }),
      };
    }
    return { ok: true, status: 200, json: async () => ({ id: 'fg-v2-1', as_of: '2025-12-31' }) };
  });
  const skills = await client.listSkills('克拉曼');
  assert.equal(skills.length, 1);
  assert.equal(skills[0].name, '赛思·克拉曼视角');
  assert.match(calls[0].url, /\/skills\?q=/);

  await client.updateContext('fg-v2-1', { pinnedSkills: ['seth-klarman-perspective'], asOf: '2025-12-31' });
  assert.equal(calls[1].method, 'PATCH');
  assert.match(calls[1].url, /\/sessions\/fg-v2-1\/context$/);
  assert.deepEqual(calls[1].body, { pinned_skills: ['seth-klarman-perspective'], as_of: '2025-12-31' });
});

test('V2-M1 FinGPT UI: T3 interleaved timeline, zero .fg-runbar/TurnMetaBar, trailing report dedup, flat Session Inspector, / Skill & as_of pickers, Chinese CLI error', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import('../../app/research_web/ui/shell-dist/shell.js');
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = shell.createWorkbench(container);

    const catalog = {
      harnesses: sampleHarnesses(),
      harnessSessions: [
        {
          id: 'fg-v2-1',
          title: '中际旭创 800G 光模块深度研究',
          harness_id: 'builtin-agy',
          harness_name: 'Antigravity (agy)',
          model: 'gemini-3-pro',
          mode: 'agent',
          status: 'completed',
          updated_at: Math.floor(Date.now() / 1000),
        },
      ],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 'fg-v2-1' };
    const detail = sampleV2Detail();
    const state = {
      route,
      detail,
      researchMode: 'agent',
      researchAsOf: '2025-12-31',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      selectedReasoningEffort: 'high',
      draft: '',
      attachments: [],
      toolIds: [],
      methodIds: [],
    };

    const sentCalls = [];
    const contextPatches = [];
    const mockM2 = {
      uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
      deleteInputFile: async () => ({ removed: '', inputFiles: [] }),
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: [] }),
      previewFile: async (p) => ({ path: p, name: p, kind: 'text', mimeType: 'text/plain', previewUrl: '', downloadUrl: '', text: 'ok' }),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [{ id: 'fld-ai', name: 'AI 算力专题', sessionCount: 1 }],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async (sid, patch) => ({ sessionId: sid, title: '', organization: { pinned: false, archived: Boolean(patch.archived), folderId: patch.folderId ?? null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [
        {
          id: 'seth-klarman-perspective',
          name: '赛思·克拉曼视角',
          description: '用永久损失与安全边际判断买价',
          category: '大师视角',
        },
        {
          id: 'paul-tudor-jones-perspective',
          name: '保罗·都铎·琼斯视角',
          description: '5:1 风险回报与 200 日均线风控',
          category: '交易纪律',
        },
      ],
      updateContext: async (payload) => {
        contextPatches.push(payload);
        return { id: 'fg-v2-1', ...payload };
      },
    };

    const makeTerminal = (curDetail, curState = state) => {
      const term = terminalModel({
        api: {},
        controller: {
          state: curState,
          setDraft(v) { curState.draft = v; },
          setResearchAsOf(v) { curState.researchAsOf = v; },
          cancel: async () => {},
        },
        catalog,
        safeLog() {},
        answerFeedback: new Map(),
        openReferences: () => {},
      });
      term.m2 = mockM2;
      term.skills = async () => [];
      term.send = async (text, opts) => { sentCalls.push({ text, opts }); };
      return term;
    };

    const paint = (curDetail, curRoute = route, curState = state) => {
      const term = makeTerminal(curDetail, curState);
      wb.paint({
        className: 'app-shell context-open',
        topbar: topbarModel({ route: curRoute, contextOpen: true }),
        rail: primaryRailModel({ route: curRoute }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: fingptWorkspaceModel({
          state: curState,
          route: curRoute,
          detail: curDetail,
          catalog,
          terminal: term,
          onResearchAsOfChange: (next) => { curState.researchAsOf = next; },
        }),
      });
    };

    // 1. Active completed session: T3 timeline, zero .fg-runbar, zero answer-footer TurnMetaBar, trailing report dedup
    paint(detail);
    await flush(100);

    assert.equal(container.querySelector('.fg-runbar'), null, 'Legacy .fg-runbar must be deleted');
    assert.equal(container.querySelector('[data-turn-meta]'), null, 'Answer footer must NOT render TurnMetaBar');
    assert.equal(container.querySelectorAll('.fg-answer-footer .fg-actions').length, 1, 'Answer footer keeps minimal icon actions');

    // Trailing appendix sections stripped from rendered body while main prose stays intact
    const bodyText = container.querySelector('.fg-assistant .fg-body').textContent;
    assert.match(bodyText, /核心结论：300308\.SZ/);
    assert.doesNotMatch(bodyText, /外部网页来源（非 DataHub）/);
    assert.doesNotMatch(bodyText, /交付文件/);
    assert.doesNotMatch(bodyText, /artifacts\/margin_sensitivity\.csv/);

    // Timeline header: completed auto-collapsed showing `工作了 4 分 32 秒` + timestamp
    const tlToggle = container.querySelector('.fg-trail-v2 .fg-tl-header');
    assert.ok(tlToggle, 'V2-M1 T3 timeline header renders');
    assert.equal(tlToggle.getAttribute('aria-expanded'), 'false', 'Completed timeline auto-collapses');
    assert.match(tlToggle.textContent, /工作了 4 分 32 秒/);
    assert.ok(container.querySelector('.fg-tl-ts'), 'Completed timeline shows right-aligned timestamp');

    // Expand timeline -> interleaved narrations, grouped 3 tool calls, skill with zap icon, compaction milestone, NO empty generic thinking spam
    tlToggle.click();
    await flush(60);
    const narrations = Array.from(container.querySelectorAll('[data-timeline-kind="narration"]'), (n) => n.textContent);
    assert.equal(narrations.length, 2);
    assert.match(narrations[0], /先核对中际旭创/);
    assert.match(narrations[1], /已完成安全边际/);
    assert.equal(container.querySelectorAll('.fg-step[data-kind="thinking"]').length, 0, 'Empty generic 推理思考 spam must be suppressed');

    const toolGroup = container.querySelector('[data-tl-group="tool"]');
    assert.ok(toolGroup, 'Consecutive tool calls collapse into a smart group');
    assert.match(toolGroup.textContent, /已调用 search_assets、get_stock_financials 等 3 项工具/);
    assert.match(toolGroup.textContent, /1 项失败/);

    // Expanding tool group reveals unwrapped real tool names + params
    toolGroup.querySelector('.fg-tl-group-trigger').click();
    await flush(60);
    const groupSteps = toolGroup.querySelectorAll('.fg-tl-group-items .fg-step');
    assert.equal(groupSteps.length, 3);
    assert.match(groupSteps[0].textContent, /search_assets · 中际旭创/);
    assert.match(groupSteps[1].textContent, /get_stock_financials · 300308\.SZ/);
    assert.equal(groupSteps[2].getAttribute('data-status'), 'failed');

    // Skill item uses bookOpen icon + real skill name
    const skillStep = container.querySelector('.fg-tl-body .fg-step[data-kind="skill"]');
    assert.ok(skillStep, 'Skill step renders cleanly in timeline');
    assert.equal(skillStep.getAttribute('data-step-icon'), 'bookOpen');
    assert.match(skillStep.textContent, /赛思·克拉曼视角/);

    // Compaction milestone
    const milestone = container.querySelector('[data-timeline-kind="compaction"]');
    assert.ok(milestone);
    assert.match(milestone.textContent, /上下文已压缩/);

    // 2. T3 Code Flat-Row Session Inspector + #212 & #221 rules
    assert.equal(container.querySelector('.fg-space-wide'), null, 'Research Space header must NOT show redundant maximize button');
    assert.equal(
      container.querySelector('.context-panel').getAttribute('data-wide'),
      'false',
      'ContextPanel must keep data-wide="false" so desktop CSS places 会话概览 in the center session header via --fg-overview-edge, never inside 研究空间 header',
    );
    const terminalCss = fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css'),
      'utf8',
    );
    const baseInspectorBlock = terminalCss.match(/#app \.fg-overview\.fg-session-inspector\s*\{([^}]*)\}/);
    assert.ok(baseInspectorBlock, 'Base .fg-session-inspector CSS rule must exist');
    assert.doesNotMatch(
      baseInspectorBlock[1],
      /\bdisplay\s*:/,
      'Base .fg-session-inspector rule must NEVER set unconditional display (breaks native [popover]:not(:popover-open))',
    );
    assert.match(
      terminalCss,
      /#app \.fg-overview\.fg-session-inspector:not\(:popover-open\)\s*\{[^}]*display:\s*none;/,
      'Closed .fg-session-inspector popover must explicitly stay display: none',
    );
    assert.match(
      terminalCss,
      /#app \.fg-overview\.fg-session-inspector:popover-open\s*\{[^}]*display:\s*flex;/,
      'Open .fg-session-inspector popover must use display: flex only on :popover-open',
    );
    const inspector = container.querySelector('[data-session-inspector="true"]');
    assert.ok(inspector, 'Session Inspector renders in active session');
    assert.equal(inspector.querySelectorAll('[data-overview-tab]').length, 0, 'Zero redundant 4-tab buttons in Session Inspector');
    assert.ok(inspector.querySelector('[data-inspector-block="config"]'), 'Minimal 2-section Inspector renders config section');
    assert.ok(inspector.querySelector('[data-inspector-block="turns"]'), 'Minimal 2-section Inspector renders turns section');
    assert.equal(inspector.querySelector('[data-inspector-mcp="true"]'), null, 'V3-M3 removes static 工作台 MCP row');
    assert.equal(inspector.querySelector('[data-inspector-caliber="true"]'), null, 'V3-M3 removes duplicate 来源口径 row');
    assert.match(inspector.textContent, /研究时点 · 2025-12-31/);
    assert.match(inspector.textContent, /赛思·克拉曼视角/);
    assert.match(inspector.textContent, /轮次与协作 · 共 2 轮/);
    assert.match(inspector.textContent, /5m 10s · 27\.4K tok/);
    assert.match(inspector.textContent, /第 1 轮 · Codex.*4m 32s/);
    assert.match(inspector.textContent, /第 2 轮 · Antigravity.*37\.5s/);
    assert.doesNotMatch(inspector.textContent, /\(agy\)|\(dsh\)/i, 'Clean brand names must NEVER leak (agy) or (dsh)');

    // History sidebar also strips (agy)
    assert.doesNotMatch(container.querySelector('.fg-m2-history').textContent, /\(agy\)/i);

    // 3. T3 Code `$` Skills upward single-line autocomplete (filtering, ArrowDown + Enter, right badge, ZERO duplicate inner search box) + Pin + Send + `/` Slash Commands
    const textarea = container.querySelector('#fingpt-question');
    // 3a. Typing `$` opens upward single-line Skills autocomplete with zero inner <input>
    textarea._value = '$';
    textarea.dispatchEvent(new env.Event('input', { bubbles: true }));
    textarea.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush(80);
    const skillPopover = container.querySelector('[data-autocomplete-popover="skill"]');
    assert.ok(skillPopover, 'Typing $ opens upward single-line Skill autocomplete popover');
    assert.equal(skillPopover.querySelector('input'), null, 'T3 Code autocomplete must NOT have duplicate inner search box');
    const skillRows = skillPopover.querySelectorAll('.fg-ac-row[data-skill-option]');
    assert.equal(skillRows.length, 2);
    assert.equal(skillRows[0].getAttribute('data-active'), 'true', 'First row highlighted by default');
    assert.ok(skillRows[0].querySelector('.fg-ac-badge'), 'Skill row displays right-side category badge');
    assert.match(skillRows[0].querySelector('.fg-ac-badge').textContent, /投资大师/);

    // ArrowDown highlights second skill (`保罗·都铎·琼斯视角`), Enter commits it and strips `$`
    const arrowDown = new env.Event('keydown', { bubbles: true, cancelable: true });
    arrowDown.key = 'ArrowDown';
    textarea.dispatchEvent(arrowDown);
    await flush(40);
    assert.equal(
      container.querySelector('[data-skill-option="paul-tudor-jones-perspective"]').getAttribute('data-active'),
      'true',
      'ArrowDown moves highlight to second skill row',
    );
    const enterKey = new env.Event('keydown', { bubbles: true, cancelable: true });
    enterKey.key = 'Enter';
    enterKey.keyCode = 13;
    textarea.dispatchEvent(enterKey);
    await flush(60);
    assert.equal(container.querySelector('[data-autocomplete-popover="skill"]'), null, 'Enter closes skill autocomplete');
    assert.equal(sentCalls.length, 0, 'Enter inside autocomplete commits item without submitting message');
    assert.ok(
      textarea.querySelector('[data-inline-token="skill"][data-token-id="paul-tudor-jones-perspective"]'),
      'Selecting $ skill inserts borderless inline atomic token inside composer',
    );
    assert.equal(container.querySelector('[data-skill-chip]'), null, 'Clunky top gray skill chip bar removed in V3-M2');
    assert.ok(container.querySelector('[data-asof-chip="true"]'), 'Configured session as_of renders removable chip when not inline');

    // 3b. Typing `/` opens V3 Slash Commands autocomplete (NO /mode)
    textarea._value = '/';
    textarea.dispatchEvent(new env.Event('input', { bubbles: true }));
    textarea.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush(60);
    const slashPopover = container.querySelector('[data-autocomplete-popover="slash"]');
    assert.ok(slashPopover, 'Typing / opens upward Slash Commands autocomplete popover');
    assert.equal(slashPopover.querySelector('input'), null, 'Slash Commands popover has zero inner search box');
    const slashCmds = Array.from(slashPopover.querySelectorAll('[data-slash-option]'), (b) => b.getAttribute('data-slash-option'));
    assert.deepEqual(slashCmds, ['deep', 'plan', 'compare', 'collab', 'model', 'asof', 'attach', 'export', 'clear']);

    // Filter `/as` -> `/asof` -> Enter opens `/asof` presets popover
    textarea._value = '/as';
    textarea.dispatchEvent(new env.Event('input', { bubbles: true }));
    textarea.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush(40);
    assert.equal(container.querySelectorAll('[data-slash-option]').length, 1);
    const enterSlash = new env.Event('keydown', { bubbles: true, cancelable: true });
    enterSlash.key = 'Enter';
    enterSlash.keyCode = 13;
    textarea.dispatchEvent(enterSlash);
    await flush(60);
    assert.ok(
      container.querySelector('[data-asof-presets-popover="true"]') || container.querySelector('[data-asof-popover="true"]'),
      '/asof command opens historical date presets popover',
    );

    // Submit a question -> forwards selectedSkills, pinnedSkills & asOf
    textarea._value = '继续评估回撤保护位';
    textarea.dispatchEvent(new env.Event('input', { bubbles: true }));
    textarea.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush(40);
    container.querySelector('button[aria-label="发送"]').click();
    await flush(80);
    assert.equal(sentCalls.length, 1);
    assert.ok(sentCalls[0].opts.selectedSkills.includes('paul-tudor-jones-perspective'));
    assert.equal(sentCalls[0].opts.asOf, '2025-12-31');

    // 4. Running state: live timer header `正在工作 · 00:`, expanded, ZERO .fg-runbar, ZERO `--` in inspector
    const runningDetail = sampleV2Detail({
      status: 'running',
      active_turn_id: 'turn-1',
      can_cancel: true,
      turns: [
        {
          turn_id: 'turn-1',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          status: 'running',
          timeline: [
            { id: 'tl-run-1', seq: 1, turn_id: 'turn-1', type: 'narration', kind: 'narration', status: 'info', summary: '正在拉取最新财报数据…' },
          ],
        },
      ],
      messages: [{ id: 'u1', turn_id: 'turn-1', role: 'user', text: '分析中际旭创' }],
    });
    paint(runningDetail, route, { ...state, detail: runningDetail });
    await flush(80);
    assert.equal(container.querySelector('.fg-runbar'), null, 'Running Agent session must NEVER render legacy .fg-runbar');
    const liveHeader = container.querySelector('.fg-trail-v2 .fg-tl-header');
    assert.equal(liveHeader.getAttribute('aria-expanded'), 'true', 'Running timeline is expanded by default');
    assert.match(liveHeader.textContent, /正在工作 · \d{2}:\d{2}/);
    const liveMetrics = container.querySelector('[data-inspector-summary-metrics="true"]');
    assert.ok(liveMetrics, 'Running inspector renders live summary metrics in Section 2 header');
    assert.match(liveMetrics.textContent, /工作中/);
    assert.doesNotMatch(liveMetrics.textContent, /--/, 'Running inspector must NEVER show -- token/duration placeholder');

    // 5. Chinese CLI error banner with direct #/settings/agents link
    const errorDetail = sampleV2Detail({
      status: 'failed',
      error: 'MISSING_CREDENTIAL: ANTHROPIC_API_KEY missing in environment',
    });
    paint(errorDetail, route, { ...state, detail: errorDetail });
    await flush(80);
    const errBanner = container.querySelector('.fg-run-error[data-cli-error="true"]');
    assert.ok(errBanner, 'Structured Chinese CLI error banner renders');
    assert.match(errBanner.textContent, /外部 Agent 凭据未配置或已失效/);
    const settingsBtn = errBanner.querySelector('[data-cli-error-settings="true"]');
    assert.ok(settingsBtn && settingsBtn.getAttribute('href') === '#/settings/agents');

    // 6. Blank FinGPT home page keeps 会话概览 button visible for pre-send as_of / settings inspection,
    //    while omitting the turns/collaborators section until a session actually starts.
    const homeRoute = { page: 'fingpt', terminal: true };
    const homeState = { ...state, route: homeRoute, detail: null };
    paint(null, homeRoute, homeState);
    await flush(80);
    const homeOverviewBtn = container.querySelector('button[aria-label="会话概览"]');
    assert.ok(homeOverviewBtn, 'Blank FinGPT home page renders 会话概览 button in top-right tools');
    const homeInspector = container.querySelector('[data-session-inspector="true"]');
    assert.ok(homeInspector, 'Blank FinGPT home page mounts Session Inspector popover');
    const homeAsOfBtn = homeInspector.querySelector('[data-inspector-asof="true"]');
    assert.ok(homeAsOfBtn, 'Blank FinGPT home page exposes 研究时点 setting in Session Inspector');
    assert.equal(homeInspector.querySelector('[data-inspector-block="turns"]'), null, 'Blank FinGPT home page must not fabricate a completed turn before any message is sent');

    // Editing 研究时点 keeps the date input mounted while editing and commits on 完成
    homeAsOfBtn.click();
    await flush(40);
    const asOfEditor = homeInspector.querySelector('[data-inspector-asof-editor="true"]');
    assert.ok(asOfEditor, 'Clicking 研究时点 opens inline date editor');
    const dateInput = asOfEditor.querySelector('input[type="date"]');
    assert.ok(dateInput, 'Inline editor renders native date input');
    dateInput._value = '2025-06-30';
    dateInput.dispatchEvent(new env.Event('input', { bubbles: true }));
    dateInput.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush(30);
    assert.ok(homeInspector.querySelector('[data-inspector-asof-editor="true"]'), 'Typing/picking a date keeps editor open until confirmed');
    const doneBtn = Array.from(asOfEditor.querySelectorAll('button')).find((b) => b.textContent.trim() === '完成');
    assert.ok(doneBtn, 'Inline editor renders 完成 button');
    doneBtn.click();
    await flush(40);
    assert.equal(homeInspector.querySelector('[data-inspector-asof-editor="true"]'), null, 'Clicking 完成 closes inline editor');
    assert.equal(homeState.researchAsOf, '2025-06-30', 'Confirming 研究时点 updates draft researchAsOf state');

    // Guard against .fg-overview button { width: 100% } crushing inline buttons/date input
    const inspectorCss = fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css'),
      'utf8',
    );
    assert.match(inspectorCss, /#app \.fg-overview\.fg-session-inspector \.fg-inspector-inline-btn\s*\{[^}]*width:\s*auto;/);
    assert.match(inspectorCss, /#app \.fg-overview\.fg-session-inspector \.fg-inspector-date-input\s*\{[^}]*min-width:\s*8\.5rem;/);
    // Guard T3 Code flush-left expanded timeline (zero left border line & zero nested max-height scroll trap)
    assert.match(inspectorCss, /#app \.app-shell #main \.fg-trail-v2 \.fg-tl-body\s*\{[^}]*border-inline-start:\s*0;/);
    assert.match(inspectorCss, /#app \.app-shell #main \.fg-trail-v2 \.fg-tl-body\s*\{[^}]*max-height:\s*none;/);

    wb.unmount?.();
  } finally {
    env.cleanup();
  }
});
