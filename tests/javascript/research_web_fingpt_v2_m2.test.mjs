import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  createFingptM2Client,
  createFingptM3Client,
  projectHarnessSession,
  resumeHarnessTurn,
  steerHarnessTurn,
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
      this.clientX = init.clientX ?? 0;
      this.clientY = init.clientY ?? 0;
      this.key = init.key ?? '';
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
    get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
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
  Node.DOCUMENT_POSITION_FOLLOWING = 4;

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
    getBoundingClientRect() { return { left: 0, right: 640, top: 0, bottom: 320, width: 640, height: 320 }; }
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
    MouseEvent: DomEvent,
    navigator: { clipboard: { writeText: async () => {} } },
  };
  doc.defaultView = win;

  const saved = new Map();
  const setGlobal = (k, v) => {
    saved.set(k, Object.getOwnPropertyDescriptor(globalThis, k));
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: v });
  };
  setGlobal('window', win);
  setGlobal('document', doc);
  setGlobal('self', win);
  setGlobal('localStorage', storage);
  setGlobal('sessionStorage', storage);
  setGlobal('HTMLElement', Element);
  setGlobal('Element', Element);
  setGlobal('Node', Node);
  setGlobal('HTMLIFrameElement', HTMLIFrameElement);
  setGlobal('HTMLInputElement', HTMLInputElement);
  setGlobal('HTMLTextAreaElement', HTMLTextAreaElement);
  setGlobal('HTMLSelectElement', HTMLSelectElement);
  setGlobal('HTMLDialogElement', HTMLDialogElement);
  setGlobal('SVGElement', SVGElement);
  setGlobal('Event', DomEvent);
  setGlobal('CustomEvent', DomEvent);
  setGlobal('MouseEvent', DomEvent);
  setGlobal('requestAnimationFrame', win.requestAnimationFrame);
  setGlobal('cancelAnimationFrame', win.cancelAnimationFrame);
  setGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  setGlobal('IntersectionObserver', class { observe() {} unobserve() {} disconnect() {} });
  setGlobal('navigator', win.navigator);

  const root = doc.createElement('div');
  root.id = 'app';
  doc.body.appendChild(root);

  return {
    root,
    doc,
    win,
    DomEvent,
    setGlobal,
    restore() {
      for (const id of [...timers]) clearTimeout(id);
      timers.clear();
      for (const [k, desc] of saved.entries()) {
        if (desc) Object.defineProperty(globalThis, k, desc);
        else delete globalThis[k];
      }
    },
  };
}

const SAMPLE_CHART_SPEC = {
  version: 1,
  type: 'dual_axis',
  title: '茅台 vs 五粮液 PE-TTM 与营收增速',
  subtitle: '近 4 季度口径对比',
  x_axis: { label: '季度', categories: ['2025Q1', '2025Q2', '2025Q3', '2025Q4'] },
  y_axis: { label: 'PE-TTM', unit: 'x' },
  y_axis_right: { label: '营收增速', unit: '%' },
  series: [
    { name: '贵州茅台 PE', data: [24.5, 23.1, 22.8, 25.0], axis: 'left', unit: 'x', type: 'bar' },
    { name: '营收同比增速', data: [15.2, 13.8, 12.6, 14.1], axis: 'right', unit: '%', type: 'line' },
  ],
  source_note: '数据来源：DataHub PIT 财务快照',
};

function sampleHarnesses() {
  return {
    allowed: true,
    items: [
      {
        id: 'builtin-codex',
        name: 'Codex',
        kind: 'codex',
        status: 'ready',
        available: true,
        default_model: 'gpt-5.4',
        models: [{ id: 'gpt-5.4', label: 'gpt-5.4', reasoning_levels: ['medium', 'high'], default_reasoning_effort: 'high' }],
      },
      {
        id: 'builtin-claude',
        name: 'Claude Code',
        kind: 'claude_code',
        status: 'ready',
        available: true,
        default_model: 'claude-sonnet-4-6',
        models: [{ id: 'claude-sonnet-4-6', label: 'claude-sonnet-4-6', reasoning_levels: ['medium', 'high'], default_reasoning_effort: 'high' }],
      },
    ],
  };
}

function sampleV2M2Detail(overrides = {}) {
  return {
    id: 'fg_m2',
    session_family: 'external_harness',
    title: '茅台估值深度研究',
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    mode: 'deep',
    status: 'completed',
    notify_on_complete: false,
    notify_channel_ids: [],
    todo_progress: {
      path: 'artifacts/todo.md',
      total: 3,
      completed: 2,
      items: [
        { id: 't1', text: '拉取近 5 年财务与 ROE 口径', checked: true, level: 0, group: '估值与盈利拆解' },
        { id: 't2', text: '生成 PE-TTM 与营收增速双轴图', checked: true, level: 0, group: '估值与盈利拆解' },
        { id: 't3', text: '核验渠道批价风险与敏感性', checked: false, level: 0, group: '渠道与批价调研' },
      ],
    },
    ai_note_groups: [
      {
        id: 'grp_1',
        title: '估值与盈利拆解',
        todo_items: [{ id: 't1', text: '拉取近 5 年财务与 ROE 口径', checked: true, level: 0, group: '估值与盈利拆解' }],
        notes: [
          { path: 'notes/valuation_notes.md', name: 'valuation_notes.md', title: '估值分析笔记', size_bytes: 512 },
        ],
      },
      {
        id: 'grp_2',
        title: '渠道与批价调研',
        todo_items: [{ id: 't3', text: '核验渠道批价风险与敏感性', checked: false, level: 0, group: '渠道与批价调研' }],
        notes: [
          { path: 'notes/channel_check.md', name: 'channel_check.md', title: '渠道调研笔记', size_bytes: 384 },
        ],
      },
    ],
    sources: [
      {
        id: 'S1',
        title: '贵州茅台 2025 年报财务摘要',
        provider: 'Wind DataHub',
        institution: '华安研究所 · 食品饮料组',
        source_date: '2026-04-20',
        query_group: '财务与盈利质量',
        source_kind: 'datahub',
        excerpt: '归母净利润同比增长 14.1%',
      },
      {
        id: 'S2',
        title: '白酒行业批价周度跟踪',
        provider: '外部资讯',
        institution: '中信证券研报',
        source_date: '2026-04-22',
        query_group: '渠道与批价跟踪',
        source_kind: 'web',
        url: 'https://example.com/baijiu-channel',
        excerpt: '飞天茅台散瓶批价企稳回升',
      },
    ],
    workspace_files: [
      {
        path: 'artifacts/valuation.chart.json',
        name: 'valuation.chart.json',
        category: 'artifacts',
        mime_type: 'application/json',
        size_bytes: 1280,
        preview_url: '/api/research/fingpt-harness/sessions/fg_m2/files/artifacts/valuation.chart.json',
        download_url: '/api/research/fingpt-harness/sessions/fg_m2/files/artifacts/valuation.chart.json?download=1',
        lineage: {
          data_paths: ['artifacts/valuation_metrics.csv'],
          script_path: 'artifacts/build_valuation.py',
        },
      },
      {
        path: 'artifacts/valuation_metrics.csv',
        name: 'valuation_metrics.csv',
        category: 'artifacts',
        mime_type: 'text/csv',
        size_bytes: 420,
        preview_url: '/api/research/fingpt-harness/sessions/fg_m2/files/artifacts/valuation_metrics.csv',
      },
      {
        path: 'artifacts/build_valuation.py',
        name: 'build_valuation.py',
        category: 'artifacts',
        mime_type: 'text/x-python',
        size_bytes: 310,
        preview_url: '/api/research/fingpt-harness/sessions/fg_m2/files/artifacts/build_valuation.py',
      },
    ],
    user_notes: { content: '我的备忘', inject_to_context: true, updated_at: 1700000000 },
    ai_notes: [],
    turns: [
      {
        turn_id: 'turn_1',
        round_number: 1,
        question: '分析贵州茅台估值与盈利质量',
        mode: 'deep',
        status: 'completed',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        duration_ms: 4200,
        answer: '## 核心结论\n\n茅台当前 PE-TTM 处于 23.5x 低位区间，盈利现金流强劲 [S1]。\n\n![茅台估值对比](artifacts/valuation.chart.json)\n\n批价跟踪显示渠道库存健康 [S2]。',
      },
    ],
    messages: [
      { id: 'u1', role: 'user', text: '分析贵州茅台估值与盈利质量', turn_id: 'turn_1' },
      {
        id: 'a1',
        role: 'assistant',
        text: '## 核心结论\n\n茅台当前 PE-TTM 处于 23.5x 低位区间，盈利现金流强劲 [S1]。\n\n![茅台估值对比](artifacts/valuation.chart.json)\n\n批价跟踪显示渠道库存健康 [S2]。',
        turn_id: 'turn_1',
      },
    ],
    plan: [],
    steps: [],
    ...overrides,
  };
}

function makeMockApis() {
  const excerptCalls = [];
  const contextCalls = [];
  const resumeCalls = [];
  const previewCalls = [];
  const linkageCalls = [];

  const mockM2 = {
    uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
    toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
    deleteInputFile: async () => ({ removed: '', inputFiles: [] }),
    previewFile: async (filePath) => {
      previewCalls.push(filePath);
      if (filePath.endsWith('.chart.json')) {
        return {
          path: filePath,
          name: filePath.split('/').pop(),
          kind: 'chart',
          mimeType: 'application/json',
          text: JSON.stringify(SAMPLE_CHART_SPEC),
          chartSpec: SAMPLE_CHART_SPEC,
        };
      }
      if (filePath.endsWith('.py')) {
        return {
          path: filePath,
          name: filePath.split('/').pop(),
          kind: 'code',
          mimeType: 'text/x-python',
          text: 'import json\nprint("chart built")\n',
        };
      }
      return {
        path: filePath,
        name: filePath.split('/').pop(),
        kind: 'markdown',
        mimeType: 'text/markdown',
        text: '# 估值笔记\n\n茅台当前 PE-TTM 处于 5 年 25% 分位。',
      };
    },
    getUserNotes: async () => ({ content: '我的备忘', injectToContext: true, updatedAt: 1700000000 }),
    saveUserNotes: async (content, injectToContext) => ({ content, injectToContext, updatedAt: 1700000100 }),
    excerptToNotes: async (payload) => {
      excerptCalls.push(payload);
      return { content: `> ${payload.text}`, injectToContext: true, updatedAt: 1700000200 };
    },
    notesExportUrl: (fmt) => `/api/research/fingpt-harness/sessions/fg_m2/notes/export?format=${fmt}`,
    listFolders: async () => [],
    createFolder: async () => ({ id: 'fld_1', name: '新建' }),
    updateFolder: async () => ({ id: 'fld_1', name: '改名' }),
    deleteFolder: async () => ({}),
    updateSessionOrganization: async () => ({}),
    listSkills: async () => [],
    updateContext: async (patch) => {
      contextCalls.push(patch);
      return { ok: true };
    },
  };

  const mockM3 = {
    steerTurn: async () => ({ lastSeq: 1 }),
    resumeTurn: async (opts) => {
      resumeCalls.push(opts);
      return { lastSeq: 2 };
    },
    exportArtifact: async () => ({ blob: new Blob(['ok']), filename: 'out.md' }),
    listLinkageTargets: async () => {
      linkageCalls.push(Date.now());
      return [
        { id: 'ch_feishu', name: '飞书投研群', kind: 'feishu', status: 'ready' },
        { id: 'ch_wecom', name: '企微提醒', kind: 'wecom', status: 'ready' },
      ];
    },
    saveToKnowledge: async () => ({ ok: true }),
    saveToReport: async () => ({ ok: true }),
    createBotDraft: async () => ({ ok: true }),
    pushToChannel: async () => ({ ok: true }),
  };

  return { mockM2, mockM3, calls: { excerptCalls, contextCalls, resumeCalls, previewCalls, linkageCalls } };
}

test('V2-M2 client helpers project todo/notes/sources/notify, parse chartSpec, forward focus_selection and call POST /resume', async () => {
  const projected = projectHarnessSession(sampleV2M2Detail({
    status: 'failed',
    notify_on_complete: true,
    notify_channel_ids: ['ch_feishu'],
  }));

  assert.equal(projected.notifyOnComplete, true);
  assert.deepEqual(projected.notifyChannelIds, ['ch_feishu']);
  assert.equal(projected.todoProgress.completed, 2);
  assert.equal(projected.todoProgress.total, 3);
  assert.equal(projected.todoProgress.items[0].checked, true);
  assert.equal(projected.todoProgress.items[2].checked, false);
  assert.equal(projected.aiNoteGroups.length, 2);
  assert.equal(projected.aiNoteGroups[0].title, '估值与盈利拆解');
  assert.equal(projected.aiNoteGroups[0].notes[0].path, 'notes/valuation_notes.md');
  assert.equal(projected.sources[0].institution, '华安研究所 · 食品饮料组');
  assert.equal(projected.sources[0].sourceDate, '2026-04-20');
  assert.equal(projected.sources[0].queryGroup, '财务与盈利质量');

  const fetchCalls = [];
  const fakeFetch = async (url, init = {}) => {
    fetchCalls.push({ url, init });
    if (url.includes('/files/artifacts/valuation.chart.json')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          path: 'artifacts/valuation.chart.json',
          name: 'valuation.chart.json',
          kind: 'chart',
          preview_kind: 'chart_json',
          mime_type: 'application/json',
          text: JSON.stringify(SAMPLE_CHART_SPEC),
          chart_spec: SAMPLE_CHART_SPEC,
        }),
      };
    }
    if (url.includes('/context')) {
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    }
    if (url.includes('/steer') || url.includes('/resume')) {
      return {
        ok: true,
        status: 200,
        text: async () => 'id: 1\nevent: done\ndata: {"seq":1,"status":"completed"}\n\n',
      };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };

  const m2 = createFingptM2Client('/api/research/fingpt-harness', fakeFetch);
  const chartPreview = await m2.previewFile('fg_m2', 'artifacts/valuation.chart.json');
  assert.equal(chartPreview.kind, 'chart');
  assert.equal(chartPreview.chartSpec.type, 'dual_axis');
  assert.equal(chartPreview.chartSpec.series.length, 2);

  await m2.updateContext('fg_m2', { notifyOnComplete: true, notifyChannelIds: ['ch_feishu'] });
  const ctxCall = fetchCalls.find((c) => c.url.includes('/context'));
  assert.ok(ctxCall);
  assert.deepEqual(JSON.parse(ctxCall.init.body), {
    notify_on_complete: true,
    notify_channel_ids: ['ch_feishu'],
  });

  await steerHarnessTurn('fg_m2', {
    instruction: '展开分析现金流质量',
    focusSelection: { text: '归母净利润增长 14.1%', heading: '核心结论', turnId: 'turn_1' },
    fetcher: fakeFetch,
  });
  const steerCall = fetchCalls.find((c) => c.url.includes('/steer'));
  assert.ok(steerCall);
  assert.deepEqual(JSON.parse(steerCall.init.body).focus_selection, {
    text: '归母净利润增长 14.1%',
    heading: '核心结论',
    turn_id: 'turn_1',
  });

  const resumeEvents = [];
  await resumeHarnessTurn('fg_m2', {
    harnessId: 'builtin-claude',
    model: 'claude-sonnet-4-6',
    mode: 'deep',
    onEvent: (evtType) => resumeEvents.push(evtType),
    fetcher: fakeFetch,
  });
  const resumeCall = fetchCalls.find((c) => c.url.includes('/resume'));
  assert.ok(resumeCall);
  assert.equal(resumeCall.init.method, 'POST');
  assert.deepEqual(JSON.parse(resumeCall.init.body), {
    harness_id: 'builtin-claude',
    model: 'claude-sonnet-4-6',
    mode: 'deep',
  });
  assert.deepEqual(resumeEvents, ['done']);

  // Verify terminalModel passes through V2-M2 fields, exposes m3.resumeTurn, and forwards focus_selection in send()
  const submitted = [];
  const rawDetail = sampleV2M2Detail({ notify_on_complete: true, notify_channel_ids: ['ch_feishu'] });
  const tm = terminalModel({
    api: {
      sendFingptHarnessTurn: async (sid, payload) => {
        submitted.push({ sid, payload });
        return { ok: true };
      },
    },
    controller: {
      state: {
        route: { page: 'fingpt', terminal: true, sessionId: 'fg_m2' },
        detail: rawDetail,
        researchMode: 'deep',
        researchAsOf: '',
        selectedHarnessId: 'builtin-codex',
        selectedHarnessModel: 'gpt-5.4',
        draft: '',
        attachments: [],
        toolIds: [],
        methodIds: [],
      },
      setDraft() {},
      cancel: async () => {},
      refresh: async () => {},
      refreshCatalog: async () => {},
      showRoute: async () => {},
    },
    catalog: { harnesses: sampleHarnesses(), harnessSessions: [], sessions: [], tools: [], capabilities: [], modelProfiles: [], models: [], runtime: { connected: true } },
    loadCatalog: async () => {},
    safeLog() {},
    answerFeedback: new Map(),
  });
  assert.equal(tm.notifyOnComplete, true);
  assert.deepEqual(tm.notifyChannelIds, ['ch_feishu']);
  assert.equal(tm.todoProgress.completed, 2);
  assert.equal(tm.aiNoteGroups.length, 2);
  assert.equal(typeof tm.m3.resumeTurn, 'function');
  await tm.send('细化这段', { focusSelection: { text: '自由现金流', heading: '估值', turnId: 'turn_1' } });
  assert.equal(submitted.length, 1);
  assert.equal(submitted[0].sid, 'fg_m2');
  assert.deepEqual(submitted[0].payload.focus_selection, { text: '自由现金流', heading: '估值', turn_id: 'turn_1' });

  const m3Client = createFingptM3Client('/api/research/fingpt-harness', fakeFetch);
  assert.equal(typeof m3Client.resumeTurn, 'function');
});

test('V2-M2 mounted UI: Selection Floating Bar, Focus Quote Chip, Interactive SVG Chart, AlphaEngine 4-Item UX', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v2m2_ui=${Date.now()}`);
    const wb = shell.createWorkbench(env.root);
    const { mockM2, mockM3, calls } = makeMockApis();
    const sentCalls = [];

    const catalog = {
      harnesses: sampleHarnesses(),
      harnessSessions: [
        {
          id: 'fg_m2',
          title: '茅台估值深度研究',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          mode: 'deep',
          status: 'completed',
          updated_at: Math.floor(Date.now() / 1000),
        },
        {
          id: 'fg_bg_1',
          title: '半导体周期跟踪',
          harness_id: 'builtin-claude',
          harness_name: 'Claude Code',
          model: 'claude-sonnet-4-6',
          mode: 'agent',
          status: 'running',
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

    const route = { page: 'fingpt', terminal: true, sessionId: 'fg_m2' };
    const detail = sampleV2M2Detail();
    const state = {
      route,
      detail,
      researchMode: 'deep',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      selectedReasoningEffort: 'high',
      draft: '',
      attachments: [],
      toolIds: [],
      methodIds: [],
    };

    const term = terminalModel({
      api: {},
      controller: {
        state,
        setDraft(v) { state.draft = v; },
        setResearchAsOf(v) { state.researchAsOf = v; },
        cancel: async () => {},
      },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
      openReferences: () => {},
    });
    term.m2 = mockM2;
    term.m3 = mockM3;
    term.skills = async () => [];
    term.send = async (question, opts) => { sentCalls.push({ question, opts }); };

    wb.paint({
      className: 'app-shell context-open',
      topbar: topbarModel({ route, contextOpen: true }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({
        state,
        route,
        detail,
        catalog,
        terminal: term,
      }),
    });
    await flush(120);

    // 1. Interactive SVG Chart rendered inline from `![茅台估值对比](artifacts/valuation.chart.json)`
    const chartEl = env.root.querySelector('[data-interactive-chart="true"]');
    assert.ok(chartEl, 'inline .chart.json should render interactive chart');
    assert.equal(chartEl.getAttribute('data-chart-type'), 'dual_axis');
    const svgEl = chartEl.querySelector('svg.fg-ichart-svg');
    assert.ok(svgEl, 'interactive chart should render SVG');

    // Toggle legend item hides series
    const legendBtns = chartEl.querySelectorAll('[data-chart-legend-item]');
    assert.equal(legendBtns.length, 2);
    legendBtns[0].click();
    await flush(40);
    assert.equal(legendBtns[0].getAttribute('data-hidden'), 'true');
    legendBtns[0].click();
    await flush(40);

    // Hovering over SVG shows vertical crosshair and floating tooltip
    svgEl.dispatchEvent(new env.DomEvent('mousemove', { bubbles: true, clientX: 240, clientY: 120 }));
    await flush(40);
    const tooltipEl = chartEl.querySelector('[data-chart-tooltip="true"]');
    assert.ok(tooltipEl, 'hovering chart should display floating value tooltip');

    // Audit bar buttons present (zoom / data / script)
    assert.ok(chartEl.querySelector('[data-figure-action="zoom"]'));
    assert.ok(chartEl.querySelector('[data-figure-action="data"]'));
    assert.ok(chartEl.querySelector('[data-figure-action="script"]'));

    // 2. Selection Floating Bar (`引用` / `在侧聊中提问` / `摘录到笔记`), In-Place Annotation Popover & Multi-Quote Inline List
    const assistantArticle = env.root.querySelector('.fg-assistant');
    const bodyEl = assistantArticle.querySelector('.fg-body');
    assert.ok(bodyEl);
    env.setGlobal('getSelection', () => ({
      isCollapsed: false,
      anchorNode: bodyEl,
      rangeCount: 1,
      toString: () => 'PE-TTM 处于 23.5x 低位区间',
      getRangeAt: () => ({ getBoundingClientRect: () => ({ top: 140, left: 160, width: 180, height: 18 }) }),
    }));
    assistantArticle.dispatchEvent(new env.DomEvent('mouseup', { bubbles: true }));
    await flush(40);

    const selBar = env.root.querySelector('[data-selection-toolbar="true"]');
    assert.ok(selBar, 'selecting report text should show floating selection toolbar');
    assert.ok(selBar.querySelector('[data-selection-quote="true"]'), 'selection toolbar should expose 引用');
    assert.equal(selBar.querySelector('[data-selection-sidechat="true"]'), null, 'selection toolbar stays focused on 2 core actions without side chat');
    const excerptBtn = selBar.querySelector('[data-selection-excerpt="true"]');
    assert.ok(excerptBtn);
    excerptBtn.click();
    await flush(40);
    assert.equal(calls.excerptCalls.length, 1);
    assert.equal(calls.excerptCalls[0].text, 'PE-TTM 处于 23.5x 低位区间');

    // Trigger selection again, click `引用`, add annotation in popover, and save into inline composer flow
    assistantArticle.dispatchEvent(new env.DomEvent('mouseup', { bubbles: true }));
    await flush(40);
    const quoteBtn = env.root.querySelector('[data-selection-quote="true"]');
    assert.ok(quoteBtn);
    quoteBtn.click();
    await flush(40);

    const quotePopover = env.root.querySelector('[data-quote-popover="true"]');
    assert.ok(quotePopover, 'clicking 引用 should open in-place annotation popover');
    const noteInput = quotePopover.querySelector('[data-quote-note-input="true"]');
    assert.ok(noteInput);
    noteInput._value = '批注一：核对历史分位';
    noteInput.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    noteInput.dispatchEvent(new env.DomEvent('change', { bubbles: true }));
    await flush(30);
    const saveQuoteBtn = quotePopover.querySelector('[data-quote-save="true"]');
    assert.ok(saveQuoteBtn);
    saveQuoteBtn.click();
    await flush(40);

    const focusChip = env.root.querySelector('#fingpt-question [data-inline-token="quote"]');
    assert.ok(focusChip, 'saving quote annotation should insert inline quote token directly inside composer');
    assert.match(focusChip.textContent, /批注一：核对历史分位/);

    // Trigger a second selection and accumulate multiple inline quote tokens in the same flow
    env.setGlobal('getSelection', () => ({
      isCollapsed: false,
      anchorNode: bodyEl,
      rangeCount: 1,
      toString: () => '贵州茅台自由现金流覆盖率超过 120%',
      getRangeAt: () => ({ getBoundingClientRect: () => ({ top: 180, left: 160, width: 200, height: 18 }) }),
    }));
    assistantArticle.dispatchEvent(new env.DomEvent('mouseup', { bubbles: true }));
    await flush(40);
    env.root.querySelector('[data-selection-quote="true"]')?.click();
    await flush(40);
    env.root.querySelector('[data-quote-save="true"]')?.click();
    await flush(40);
    assert.equal(env.root.querySelectorAll('#fingpt-question [data-inline-token="quote"]').length, 2, 'should accumulate multiple inline quote tokens');

    // Submit follow-up and verify both `focusSelection` and `focusSelections` forwarded to `terminal.send`
    const sendBtn = env.root.querySelector('button[aria-label="发送"]');
    assert.ok(sendBtn);
    sendBtn.click();
    await flush(60);
    assert.equal(sentCalls.length, 1);
    assert.equal(sentCalls[0].opts.focusSelection.text, 'PE-TTM 处于 23.5x 低位区间');
    assert.equal(sentCalls[0].opts.focusSelection.note, '批注一：核对历史分位');
    assert.equal(sentCalls[0].opts.focusSelections.length, 2);
    assert.equal(sentCalls[0].opts.focusSelections[1].text, '贵州茅台自由现金流覆盖率超过 120%');

    // 3. Minimalist answer footer: no clunky boxed depth pills below answer; clean action bar + timestamp
    assert.equal(env.root.querySelector('[data-depth-pill="sources"]'), null, 'boxed sources depth pill removed for minimalist answer footer');
    assert.equal(env.root.querySelector('[data-depth-pill="artifacts"]'), null, 'boxed artifacts depth pill removed for minimalist answer footer');
    assert.ok(env.root.querySelector('[data-answer-footer="true"]'), 'minimalist left-aligned answer footer must render');

    // 4. Compact flat Sources list with Institution & SourceDate (zero redundant grouped headers)
    assert.equal(env.root.querySelectorAll('[data-source-group]').length, 0, 'sources render as compact flat list without redundant group headers');
    assert.match(env.root.textContent, /华安研究所 · 食品饮料组/);
    assert.match(env.root.textContent, /2026-04-20/);

    // 5. Orthogonal `笔记` tab: personal notes only (zero duplicate todo.md / AI process draft sections)
    const notesTab = env.root.querySelector('[data-panel-tab="notes"]');
    assert.ok(notesTab);
    notesTab.click();
    await flush(40);
    assert.ok(env.root.querySelector('[data-panel-view="notes"] .fg-user-notes-editor'), 'notes tab renders clean personal notes editor');
    assert.equal(env.root.querySelector('[data-todo-progress="true"]'), null, 'notes tab omits duplicate todo progress block');
    assert.equal(env.root.querySelector('[data-ai-note-groups="true"]'), null, 'notes tab omits duplicate topic note groups');

    // 6. AlphaEngine Item 1: Right-Panel Drill-In Reader (`< <filename>` back button) via Files tab
    const filesTab = env.root.querySelector('[data-panel-tab="files"]');
    assert.ok(filesTab);
    filesTab.click();
    await flush(40);
    const drillFileBtn = env.root.querySelector('[data-panel-view="files"] .fg-file-row-main');
    assert.ok(drillFileBtn, 'files tab renders workspace file row to open Drill-In Reader');
    drillFileBtn.click();
    await flush(60);
    const drillReader = env.root.querySelector('[data-drill-reader="true"]');
    assert.ok(drillReader, 'clicking workspace file should enter in-place Drill-In Reader');
    const backBtn = drillReader.querySelector('[data-drill-back="true"]');
    assert.ok(backBtn);
    backBtn.click();
    await flush(40);
    assert.equal(env.root.querySelector('[data-drill-reader="true"]'), null, 'clicking back returns to 4-tab view');

    wb.unmount?.();
  } finally {
    env.restore();
  }
});

test('V2-M2 mounted UI: Concurrency indicators, Unread Done banner, Session Inspector Notify toggle, Checkpoint Resume & 30-item Progressive Batching', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v2m2_conc=${Date.now()}`);
    const wb = shell.createWorkbench(env.root);
    const { mockM2, mockM3, calls } = makeMockApis();

    const manySources = Array.from({ length: 45 }, (_, idx) => ({
      id: `S${idx + 1}`,
      title: `来源条目 #${idx + 1}`,
      provider: 'DataHub',
      source_kind: 'datahub',
    }));

    const catalog = {
      harnesses: sampleHarnesses(),
      harnessSessions: [
        {
          id: 'fg_m2',
          title: '茅台估值深度研究',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          mode: 'deep',
          status: 'failed',
          updated_at: Math.floor(Date.now() / 1000),
        },
        {
          id: 'fg_bg_1',
          title: '半导体周期跟踪',
          harness_id: 'builtin-claude',
          harness_name: 'Claude Code',
          model: 'claude-sonnet-4-6',
          mode: 'agent',
          status: 'running',
          updated_at: Math.floor(Date.now() / 1000) + 10,
        },
      ],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 'fg_m2' };
    const detail = sampleV2M2Detail({
      status: 'failed',
      error: '执行超时（timeout）',
      sources: manySources,
      has_configured_delivery_channels: true,
    });
    const state = {
      route,
      detail,
      researchMode: 'deep',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      selectedReasoningEffort: 'high',
      draft: '',
      attachments: [],
      toolIds: [],
      methodIds: [],
    };

    const paint = (curCatalog = catalog) => {
      const term = terminalModel({
        api: {},
        controller: {
          state,
          setDraft(v) { state.draft = v; },
          setResearchAsOf(v) { state.researchAsOf = v; },
          cancel: async () => {},
        },
        catalog: curCatalog,
        safeLog() {},
        answerFeedback: new Map(),
        openReferences: () => {},
      });
      term.m2 = mockM2;
      term.m3 = mockM3;
      term.skills = async () => [];
      term.runError = '执行超时（timeout）';
      wb.paint({
        className: 'app-shell context-open',
        topbar: topbarModel({ route, contextOpen: true }),
        rail: primaryRailModel({ route }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: fingptWorkspaceModel({
          state,
          route,
          detail,
          catalog: curCatalog,
          terminal: term,
        }),
      });
    };

    paint(catalog);
    await flush(100);

    // 1. Multi-Session Concurrency: running background session shows `工作中` without redundant <progress> bar
    const workingEl = env.root.querySelector('[data-history-working="true"]');
    assert.ok(workingEl, 'concurrent running session should show 工作中 indicator');
    assert.match(workingEl.textContent, /工作中/);
    assert.equal(env.root.querySelector('progress'), null, 'running sidebar row must not render redundant horizontal progress bar');

    // Simulate background session completing (running: true -> false)
    const doneCatalog = {
      ...catalog,
      harnessSessions: catalog.harnessSessions.map((h) =>
        h.id === 'fg_bg_1' ? { ...h, status: 'completed' } : h,
      ),
    };
    paint(doneCatalog);
    await flush(80);

    const unreadDone = env.root.querySelector('[data-unread-done="true"]');
    assert.ok(unreadDone, 'background session finishing should mark row as unread done');
    const bgBanner = env.root.querySelector('[data-bg-complete-banner="true"]');
    assert.ok(bgBanner, 'background session finishing should show clickable completion banner');
    assert.match(bgBanner.textContent, /半导体周期跟踪/);

    // 2. Heavy-Session Progressive Batch Rendering (30 initial + expand button for remaining 15)
    const expandSourcesBtn = env.root.querySelector('[data-expand-batch="sources"]');
    assert.ok(expandSourcesBtn, '45 sources should render progressive batch expand button');
    assert.match(expandSourcesBtn.textContent, /展开剩余 15 条来源/);
    assert.equal(env.root.querySelectorAll('.fg-sources > li').length, 30);
    expandSourcesBtn.click();
    await flush(40);
    assert.equal(env.root.querySelectorAll('.fg-sources > li').length, 45);

    // 3. Checkpoint Resume (`从断点续跑` & `切换底座续跑`)
    const resumeBtn = env.root.querySelector('[data-resume-checkpoint="true"]');
    assert.ok(resumeBtn, 'failed external harness session should render 从断点续跑 button');
    resumeBtn.click();
    await flush(50);
    assert.equal(calls.resumeCalls.length, 1);

    const switchBtn = env.root.querySelector('[data-resume-switch="true"]');
    assert.ok(switchBtn, 'failed external harness session should render 切换底座续跑 button');
    switchBtn.click();
    await flush(40);
    const claudeResumeBtn = env.root.querySelector('[data-resume-provider="builtin-claude"]');
    assert.ok(claudeResumeBtn, 'switching harness resume menu should list ready external providers');
    claudeResumeBtn.click();
    await flush(50);
    assert.equal(calls.resumeCalls.length, 2);
    assert.equal(calls.resumeCalls[1].harnessId, 'builtin-claude');
    assert.equal(calls.resumeCalls[1].model, 'claude-sonnet-4-6');

    // 4. Session Inspector `完成通知` toggle: default OFF, zero unsolicited fetch on mount
    const notifyRow = env.root.querySelector('[data-inspector-notify="true"]');
    assert.ok(notifyRow, 'Session Inspector should render flat 完成通知 row');
    assert.equal(calls.linkageCalls.length, 0, 'mounting inspector with notify OFF must NOT fetch linkage targets');

    const notifyCheckbox = notifyRow.querySelector('input[type="checkbox"]');
    assert.ok(notifyCheckbox);
    notifyCheckbox.click();
    await flush(80);
    assert.equal(calls.linkageCalls.length, 1, 'toggling notify ON should lazily load linkage channels');
    assert.ok(calls.contextCalls.some((c) => c.notifyOnComplete === true), 'toggling notify ON should persist via updateContext');

    wb.unmount?.();
  } finally {
    env.restore();
  }
});

test('V2-M2 CSS regression: chart palette tokens bind to defined --chart-s1..s6 (never undefined --info/--success) and tooltip list clears markdown bullets', () => {
  const cssPath = path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css');
  const tokensPath = path.join(ROOT, 'app/research_web/ui/tokens.css');
  const css = fs.readFileSync(cssPath, 'utf8');
  const tokens = fs.readFileSync(tokensPath, 'utf8');

  for (let i = 1; i <= 6; i += 1) {
    assert.match(tokens, new RegExp(`--chart-s${i}\\s*:`), `tokens.css must define --chart-s${i}`);
    const propMatch = css.match(new RegExp(`--fg-chart-c${i}\\s*:([^;]+);`));
    assert.ok(propMatch, `fingpt-terminal.css must define --fg-chart-c${i}`);
    assert.doesNotMatch(propMatch[1], /var\(--(?:info|success)\)/, `--fg-chart-c${i} must not reference undefined --info/--success`);
    assert.match(propMatch[1], /var\(--chart-s[1-6]\)/, `--fg-chart-c${i} must reference calibrated --chart-s* token`);
  }

  assert.doesNotMatch(css, /--fg-chart-c[1-6]\s*:[^;]*var\(--(?:info|success)\)/);
  assert.match(css, /\.fg-ichart-tooltip-list[\s\S]*?list-style:\s*none;/);
});
