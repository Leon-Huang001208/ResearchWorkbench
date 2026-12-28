import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  CROSS_REVIEW_PERSPECTIVES,
  applyHarnessEvent,
  createFingptM3Client,
  normalizeCollaborationPayload,
  projectHarnessSession,
  startCrossReviewStream,
  startTurnStream,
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
    history: { pushState() {}, replaceState() {} },
    innerWidth: 1440,
    innerHeight: 900,
    HTMLIFrameElement,
    HTMLInputElement,
    HTMLTextAreaElement,
    HTMLSelectElement,
    HTMLDialogElement,
    SVGElement,
    Event: DomEvent,
    CustomEvent: class CustomEvent extends DomEvent {
      constructor(type, init = {}) { super(type, init); this.detail = init.detail; }
    },
    Node,
  };
  doc.defaultView = win;

  const saved = new Map();
  const assignGlobal = (key, val) => {
    saved.set(key, Object.getOwnPropertyDescriptor(globalThis, key));
    Object.defineProperty(globalThis, key, { value: val, configurable: true, writable: true });
  };
  assignGlobal('window', win);
  assignGlobal('document', doc);
  assignGlobal('navigator', { userAgent: 'node-test', clipboard: { writeText: async () => {} } });
  assignGlobal('localStorage', storage);
  assignGlobal('Node', Node);
  assignGlobal('Element', Element);
  assignGlobal('HTMLElement', Element);
  assignGlobal('HTMLIFrameElement', HTMLIFrameElement);
  assignGlobal('HTMLInputElement', HTMLInputElement);
  assignGlobal('HTMLTextAreaElement', HTMLTextAreaElement);
  assignGlobal('HTMLSelectElement', HTMLSelectElement);
  assignGlobal('HTMLDialogElement', HTMLDialogElement);
  assignGlobal('SVGElement', SVGElement);
  assignGlobal('Event', DomEvent);
  assignGlobal('CustomEvent', win.CustomEvent);
  assignGlobal('history', win.history);
  assignGlobal('location', win.location);
  assignGlobal('requestAnimationFrame', win.requestAnimationFrame);
  assignGlobal('cancelAnimationFrame', win.cancelAnimationFrame);
  assignGlobal('ResizeObserver', class ResizeObserver { observe() {} disconnect() {} });

  const root = doc.createElement('div');
  root.id = 'app';
  doc.body.appendChild(root);

  return {
    doc,
    win,
    root,
    DomEvent,
    restore() {
      for (const id of timers) clearTimeout(id);
      timers.clear();
      for (const [k, desc] of saved.entries()) {
        if (desc) Object.defineProperty(globalThis, k, desc);
        else delete globalThis[k];
      }
    },
  };
}

function sampleHarnesses() {
  return {
    allowed: true,
    access_allowed: true,
    legacy_engines_enabled: false,
    preference: {
      harness_id: 'builtin-codex',
      model: 'gpt-5.4',
      reasoning_effort: 'high',
      effective_harness_id: 'builtin-codex',
      effective_model: 'gpt-5.4',
    },
    items: [
      {
        id: 'builtin-codex',
        name: 'Codex',
        status: 'ready',
        available: true,
        default_model: 'gpt-5.4',
        model_entries: [
          {
            id: 'gpt-5.4',
            label: 'GPT-5.4',
            enabled: true,
            reasoning_levels: [{ id: 'medium', label: 'Medium' }, { id: 'high', label: 'High' }],
            default_reasoning_effort: 'high',
          },
        ],
      },
      {
        id: 'builtin-claude',
        name: 'Claude Code',
        status: 'ready',
        available: true,
        default_model: 'claude-sonnet-4-6',
        model_entries: [
          { id: 'claude-sonnet-4-6', label: 'Claude Sonnet 4.6', enabled: true },
          { id: 'claude-opus-4-6', label: 'Claude Opus 4.6', enabled: true },
        ],
      },
      {
        id: 'builtin-agy',
        name: 'Antigravity (agy)',
        status: 'ready',
        available: true,
        default_model: 'gemini-2.5-pro',
        model_entries: [{ id: 'gemini-2.5-pro', label: 'Gemini 2.5 Pro', enabled: true }],
      },
      {
        id: 'builtin-external-dsh',
        name: 'DeepSeek Harness (dsh)',
        status: 'needs_config',
        available: false,
        default_model: 'deepseek-reasoner',
        model_entries: [{ id: 'deepseek-reasoner', label: 'DeepSeek Reasoner', enabled: true }],
      },
    ],
  };
}

function sampleCrossReviewDetail() {
  return {
    id: 'fg_m3_cr',
    title: '中际旭创估值与光模块竞争格局',
    session_family: 'external_harness',
    execution_engine: 'external_harness',
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    reasoning_effort: 'high',
    mode: 'deep',
    status: 'completed',
    turns: [
      {
        turn_id: 'turn_orig_1',
        turn_kind: 'standard',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        mode: 'deep',
        status: 'completed',
        duration_ms: 42300,
        token_usage: { input_tokens: 18200, output_tokens: 3400, total_tokens: 21600 },
      },
      {
        turn_id: 'turn_cr_2',
        turn_kind: 'cross_review',
        harness_id: 'builtin-claude',
        harness_name: 'Claude Code',
        model: 'claude-sonnet-4-6',
        mode: 'deep',
        status: 'completed',
        duration_ms: 14600,
        token_usage: { input_tokens: 12400, output_tokens: 1850, total_tokens: 14250 },
        cross_review_meta: {
          target_turn_id: 'turn_orig_1',
          target_harness_id: 'builtin-codex',
          target_harness_name: 'Codex',
          target_model: 'gpt-5.4',
          reviewer_harness_id: 'builtin-claude',
          reviewer_harness_name: 'Claude Code',
          reviewer_model: 'claude-sonnet-4-6',
          perspective: 'red_team',
          perspective_label: '反方质疑与逻辑漏洞',
          instructions: '重点质疑 1.6T 放量节奏与毛利率假设',
        },
        timeline: [
          {
            id: 'tl_cr_1',
            seq: 1,
            turn_id: 'turn_cr_2',
            type: 'action',
            kind: 'tool_call',
            tool_name: 'get_stock_financials',
            status: 'completed',
            summary: 'get_stock_financials · 300308.SZ',
            agent_label: '独立复核 · Claude Code',
            harness_id: 'builtin-claude',
            model_id: 'claude-sonnet-4-6',
          },
        ],
      },
    ],
    messages: [
      { id: 'u1', role: 'user', turn_id: 'turn_orig_1', text: '分析中际旭创（300308.SZ）估值与 1.6T 景气度' },
      {
        id: 'a1',
        role: 'assistant',
        turn_id: 'turn_orig_1',
        turn_kind: 'standard',
        text: '## 核心结论\n\n中际旭创 800G 份额稳固，原稿维持看好 [S1]。',
        turn_meta: {
          turn_id: 'turn_orig_1',
          turn_kind: 'standard',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          status: 'completed',
          duration_ms: 42300,
        },
      },
      {
        id: 'a2',
        role: 'assistant',
        turn_id: 'turn_cr_2',
        turn_kind: 'cross_review',
        text: '### 反方质疑与关键差异\n\n1. **1.6T 毛利率下修风险**：原稿未充分计入上游硅光芯片价格弹性。\n2. **客户集中度风险**：前两大云厂资本开支增速若回落 10%，PE 估值将承压。',
        cross_review_meta: {
          target_turn_id: 'turn_orig_1',
          target_harness_id: 'builtin-codex',
          target_harness_name: 'Codex',
          target_model: 'gpt-5.4',
          reviewer_harness_id: 'builtin-claude',
          reviewer_harness_name: 'Claude Code',
          reviewer_model: 'claude-sonnet-4-6',
          perspective: 'red_team',
          perspective_label: '反方质疑与逻辑漏洞',
        },
      },
    ],
    sources: [
      { id: 'S1', title: '300308.SZ 财务快照', source_kind: 'datahub', provider: 'Wind', turn_id: 'turn_orig_1' },
      {
        id: 'S2',
        title: '1.6T 供应链毛利敏感性复核表',
        source_kind: 'document',
        provider: '复核脚本',
        turn_id: 'turn_cr_2',
        agent_label: '独立复核 · Claude Code',
        harness_id: 'builtin-claude',
      },
    ],
    steps: [
      {
        id: 'st_cr_1',
        kind: 'tool_call',
        tool_name: 'get_stock_financials',
        title: 'get_stock_financials · 300308.SZ',
        status: 'completed',
        turn_id: 'turn_cr_2',
        agent_label: '独立复核 · Claude Code',
        harness_id: 'builtin-claude',
      },
    ],
    workspace_files: [
      {
        path: 'artifacts/review/turn_cr_2/audit_notes.md',
        name: 'audit_notes.md',
        category: 'artifacts',
        size_bytes: 1240,
        agent_label: '独立复核 · Claude Code',
        harness_id: 'builtin-claude',
      },
    ],
  };
}

function sampleCollaborationDetail() {
  return {
    id: 'fg_m3_collab',
    title: '算力光模块产业链多底座协同深研',
    session_family: 'external_harness',
    execution_engine: 'external_harness',
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    reasoning_effort: 'high',
    mode: 'agent',
    status: 'completed',
    turns: [
      {
        turn_id: 'turn_collab_1',
        turn_kind: 'collaboration',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        mode: 'agent',
        status: 'completed',
        duration_ms: 56200,
        token_usage: { input_tokens: 34000, output_tokens: 6100, total_tokens: 40100 },
        collaboration_meta: {
          enabled: true,
          stage: 'completed',
          synthesis_status: 'completed',
          failed_branches: ['branch_bear'],
          lead: {
            harness_id: 'builtin-codex',
            harness_name: 'Codex',
            model_id: 'gpt-5.4',
            status: 'completed',
            elapsed_ms: 12100,
          },
          branches: [
            {
              collab_branch_id: 'branch_quant',
              agent_label: 'Claude Code · 财务核验',
              role: '财务与估值核验',
              task_title: '复算近三年毛利率与资本开支敏感性',
              harness_id: 'builtin-claude',
              harness_name: 'Claude Code',
              model_id: 'claude-sonnet-4-6',
              status: 'completed',
              elapsed_ms: 18400,
              usage: { input_tokens: 9200, output_tokens: 1800 },
              artifact_dir: 'artifacts/collab/branch_quant/',
              artifact_paths: ['artifacts/collab/branch_quant/margins.csv'],
            },
            {
              collab_branch_id: 'branch_bear',
              agent_label: 'Antigravity (agy) · 反方风险',
              role: '反方风险压力测试',
              task_title: '评估北美云厂 CapEx 放缓与硅光替代风险',
              harness_id: 'builtin-agy',
              harness_name: 'Antigravity (agy)',
              model_id: 'gemini-2.5-pro',
              status: 'failed',
              elapsed_ms: 4200,
              error: '上游模型连接超时（4.2s），已保留已完成分支并降级汇总',
            },
          ],
        },
        timeline: [
          {
            id: 'tl_plan',
            seq: 1,
            turn_id: 'turn_collab_1',
            type: 'system_milestone',
            kind: 'collab_plan',
            status: 'info',
            summary: '主底座已拆解 2 路并行任务：财务与估值核验 / 反方风险压力测试',
          },
          {
            id: 'tl_w1',
            seq: 2,
            turn_id: 'turn_collab_1',
            type: 'action',
            kind: 'tool_call',
            tool_name: 'get_stock_financials',
            status: 'completed',
            summary: 'get_stock_financials · 300308.SZ',
            collab_branch_id: 'branch_quant',
            agent_label: 'Claude Code · 财务核验',
            harness_id: 'builtin-claude',
            model_id: 'claude-sonnet-4-6',
            duration_ms: 620,
          },
          {
            id: 'tl_synth',
            seq: 3,
            turn_id: 'turn_collab_1',
            type: 'system_milestone',
            kind: 'collab_synthesis',
            status: 'info',
            summary: '主底座已汇总成功分支结论，并显式披露 1 路失败分支',
          },
        ],
      },
    ],
    messages: [
      { id: 'u_c1', role: 'user', turn_id: 'turn_collab_1', text: '并行核验光模块财务弹性与反方风险' },
      {
        id: 'a_c1',
        role: 'assistant',
        turn_id: 'turn_collab_1',
        turn_kind: 'collaboration',
        text: '## 协同汇总研报\n\n财务核验分支确认毛利率保持稳健 [S1]；反方分支因超时降级，已在风险披露章节注明。',
      },
    ],
    sources: [
      {
        id: 'S1',
        title: '300308.SZ 季度毛利率与研发费用',
        source_kind: 'datahub',
        provider: 'Wind',
        turn_id: 'turn_collab_1',
        collab_branch_id: 'branch_quant',
        agent_label: 'Claude Code · 财务核验',
        harness_id: 'builtin-claude',
      },
    ],
    steps: [
      {
        id: 'step_c1',
        kind: 'tool_call',
        tool_name: 'get_stock_financials',
        title: 'get_stock_financials · 300308.SZ',
        status: 'completed',
        turn_id: 'turn_collab_1',
        collab_branch_id: 'branch_quant',
        agent_label: 'Claude Code · 财务核验',
        harness_id: 'builtin-claude',
      },
    ],
    workspace_files: [
      {
        path: 'artifacts/collab/branch_quant/margins.csv',
        name: 'margins.csv',
        category: 'artifacts',
        size_bytes: 880,
        collab_branch_id: 'branch_quant',
        agent_label: 'Claude Code · 财务核验',
        harness_id: 'builtin-claude',
      },
    ],
  };
}

test('V2-M3 client contracts: startCrossReviewStream, startTurnStream collaboration gating, SSE reducer & projection', async () => {
  assert.equal(CROSS_REVIEW_PERSPECTIVES.length, 3);
  assert.deepEqual(
    CROSS_REVIEW_PERSPECTIVES.map((p) => p.label),
    ['数据口径与数字核验', '反方质疑与逻辑漏洞', '综合独立复核'],
  );

  // 1. Collaboration payload normalizer enforces explicit opt-in & 1-2 workers (V3-M2: allowed in any mode when opted in)
  assert.equal(normalizeCollaborationPayload({ enabled: false, workers: [{ harnessId: 'builtin-claude' }] }, 'agent'), undefined);
  assert.deepEqual(
    normalizeCollaborationPayload({ enabled: true, workers: [{ harnessId: 'builtin-claude' }] }, 'deep'),
    { enabled: true, workers: [{ harness_id: 'builtin-claude' }] },
  );
  assert.deepEqual(
    normalizeCollaborationPayload({ enabled: true, workers: [{ harnessId: 'builtin-claude' }] }, 'quick'),
    { enabled: true, workers: [{ harness_id: 'builtin-claude' }] },
  );
  assert.equal(normalizeCollaborationPayload({ enabled: true, workers: [] }, 'agent'), undefined);
  assert.deepEqual(
    normalizeCollaborationPayload(
      {
        enabled: true,
        workers: [
          { harnessId: 'builtin-claude', model: 'claude-sonnet-4-6', role: '财务核验' },
          { harnessId: 'builtin-agy', model: 'gemini-2.5-pro' },
          { harnessId: 'builtin-external-dsh', model: 'deepseek-reasoner' },
        ],
      },
      'agent',
    ),
    {
      enabled: true,
      workers: [
        { harness_id: 'builtin-claude', model: 'claude-sonnet-4-6', role: '财务核验' },
        { harness_id: 'builtin-agy', model: 'gemini-2.5-pro' },
      ],
    },
  );

  // 2. startCrossReviewStream & startTurnStream HTTP/SSE contract
  const calls = [];
  const fakeFetch = async (url, init = {}) => {
    calls.push({ url, init });
    if (url.endsWith('/cross-review')) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'text/event-stream' },
        text: async () =>
          'id: 1\nevent: turn_meta\ndata: {"seq":1,"turn_id":"turn_cr_9","turn_kind":"cross_review","cross_review_meta":{"reviewer_harness_id":"builtin-claude","perspective":"red_team"}}\n\n' +
          'id: 2\nevent: delta\ndata: {"seq":2,"turn_id":"turn_cr_9","delta":"独立反方复核完成。"}\n\n' +
          'id: 3\nevent: done\ndata: {"seq":3,"turn_id":"turn_cr_9","status":"completed"}\n\n',
      };
    }
    if (url.endsWith('/turns')) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'text/event-stream' },
        text: async () =>
          'id: 1\nevent: collab_plan\ndata: {"seq":1,"turn_id":"turn_c9","stage":"plan","lead":{"harness_id":"builtin-codex"},"branches":[{"collab_branch_id":"b1","harness_id":"builtin-claude","status":"running"}]}\n\n' +
          'id: 2\nevent: done\ndata: {"seq":2,"turn_id":"turn_c9","status":"completed"}\n\n',
      };
    }
    return { ok: false, status: 409, json: async () => ({ detail: 'session_busy' }) };
  };

  await assert.rejects(() => startCrossReviewStream('fg_m3', { fetcher: fakeFetch }), /复核底座/);

  const crEvents = [];
  const crRes = await startCrossReviewStream('fg_m3', {
    targetTurnId: 'turn_1',
    reviewerHarnessId: 'builtin-claude',
    reviewerModel: 'claude-sonnet-4-6',
    perspective: 'red_team',
    instructions: '核查毛利率假设',
    onEvent: (evtType, payload) => crEvents.push({ evtType, payload }),
    fetcher: fakeFetch,
  });
  assert.equal(crRes.status, 'completed');
  assert.deepEqual(crEvents.map((e) => e.evtType), ['turn_meta', 'delta', 'done']);
  const crCall = calls.find((c) => c.url.endsWith('/sessions/fg_m3/cross-review'));
  assert.ok(crCall);
  assert.equal(crCall.init.headers['X-Research-User-Action'], '?1');
  assert.deepEqual(JSON.parse(crCall.init.body), {
    reviewer_harness_id: 'builtin-claude',
    perspective: 'red_team',
    target_turn_id: 'turn_1',
    reviewer_model: 'claude-sonnet-4-6',
    instructions: '核查毛利率假设',
  });

  // startTurnStream includes collaboration in agent mode, omits in deep mode
  await startTurnStream('fg_m3', {
    prompt: '深研算力光模块',
    harnessId: 'builtin-codex',
    mode: 'agent',
    collaboration: { enabled: true, workers: [{ harnessId: 'builtin-claude', model: 'claude-sonnet-4-6' }] },
    fetcher: fakeFetch,
  });
  const agentTurnBody = JSON.parse(calls.at(-1).init.body);
  assert.deepEqual(agentTurnBody.collaboration, {
    enabled: true,
    workers: [{ harness_id: 'builtin-claude', model: 'claude-sonnet-4-6' }],
  });

  // V3-M2: startTurnStream includes collaboration whenever explicitly opted in (regardless of mode)
  await startTurnStream('fg_m3', {
    prompt: '普通深度问答',
    harnessId: 'builtin-codex',
    mode: 'deep',
    collaboration: { enabled: true, workers: [{ harnessId: 'builtin-claude' }] },
    fetcher: fakeFetch,
  });
  const deepTurnBody = JSON.parse(calls.at(-1).init.body);
  assert.deepEqual(deepTurnBody.collaboration, {
    enabled: true,
    workers: [{ harness_id: 'builtin-claude' }],
  });

  const m3 = createFingptM3Client('/api/research/fingpt-harness', fakeFetch);
  assert.equal(typeof m3.startCrossReviewStream, 'function');
  assert.equal(typeof m3.startTurnStream, 'function');

  // 3. SSE reducer handles collab_plan, collab_branch_status, collab_synthesis, and cross_review without mutating original turn
  let liveDetail = {
    id: 'fg_live',
    status: 'running',
    active_turn_id: 'turn_live_c',
    messages: [
      { id: 'u1', role: 'user', turn_id: 'turn_orig', text: '原问题' },
      { id: 'a1', role: 'assistant', turn_id: 'turn_orig', text: '原报告内容不可篡改' },
    ],
    turns: [{ turn_id: 'turn_orig', turn_kind: 'standard', status: 'completed' }],
    steps: [],
    sources: [],
    timeline: [],
    workspace_files: [],
  };
  liveDetail = applyHarnessEvent(liveDetail, 'collab_plan', {
    seq: 1,
    turn_id: 'turn_live_c',
    stage: 'plan',
    lead: { harness_id: 'builtin-codex', harness_name: 'Codex', status: 'running' },
    branches: [
      { collab_branch_id: 'b1', harness_id: 'builtin-claude', harness_name: 'Claude Code', status: 'pending' },
      { collab_branch_id: 'b2', harness_id: 'builtin-agy', harness_name: 'Antigravity (agy)', status: 'pending' },
    ],
  });
  liveDetail = applyHarnessEvent(liveDetail, 'collab_branch_status', {
    seq: 2,
    turn_id: 'turn_live_c',
    stage: 'workers',
    branch: { collab_branch_id: 'b1', harness_id: 'builtin-claude', status: 'completed', elapsed_ms: 8400 },
  });
  liveDetail = applyHarnessEvent(liveDetail, 'collab_branch_status', {
    seq: 3,
    turn_id: 'turn_live_c',
    stage: 'workers',
    branch: { collab_branch_id: 'b2', harness_id: 'builtin-agy', status: 'failed', elapsed_ms: 2100, error: 'rate_limit' },
  });
  liveDetail = applyHarnessEvent(liveDetail, 'collab_synthesis', {
    seq: 4,
    turn_id: 'turn_live_c',
    stage: 'synthesis',
    status: 'completed',
    failed_branches: ['b2'],
    lead_elapsed_ms: 5200,
  });
  liveDetail = applyHarnessEvent(liveDetail, 'turn_meta', {
    seq: 5,
    turn_id: 'turn_cr_live',
    turn_kind: 'cross_review',
    status: 'running',
    cross_review_meta: {
      target_turn_id: 'turn_orig',
      reviewer_harness_id: 'builtin-claude',
      reviewer_harness_name: 'Claude Code',
      perspective: 'data_audit',
    },
  });
  liveDetail = applyHarnessEvent(liveDetail, 'delta', {
    seq: 6,
    turn_id: 'turn_cr_live',
    delta: '核验完毕，指标口径一致。',
  });

  // Original message is strictly untouched!
  assert.equal(liveDetail.messages[1].text, '原报告内容不可篡改');
  const projectedLive = projectHarnessSession(liveDetail);
  const collabTurn = projectedLive.turns.find((t) => t.turnId === 'turn_live_c');
  assert.equal(collabTurn.turnMeta.turnKind, 'collaboration');
  assert.equal(collabTurn.turnMeta.collaborationMeta.branches.length, 2);
  assert.equal(collabTurn.turnMeta.collaborationMeta.branches[1].harnessName, 'Antigravity');
  assert.equal(collabTurn.turnMeta.collaborationMeta.branches[1].error, 'rate_limit');
  assert.deepEqual(collabTurn.turnMeta.collaborationMeta.failedBranches, ['b2']);
  const crMsg = projectedLive.messages.find((m) => m.turn?.turnId === 'turn_cr_live');
  assert.equal(crMsg.turnKind, 'cross_review');
  assert.equal(crMsg.crossReviewMeta.perspectiveLabel, '数据口径与数字核验');
  assert.equal(crMsg.text, '核验完毕，指标口径一致。');

  // 4. terminalModel forwards collaboration ONLY in agent mode
  const sentPayloads = [];
  const makeTm = (mode) => terminalModel({
    api: {
      sendFingptHarnessTurn: async (sid, payload) => {
        sentPayloads.push({ sid, payload });
        return { ok: true };
      },
    },
    controller: {
      state: {
        route: { page: 'fingpt', terminal: true, sessionId: 'fg_m3_collab' },
        detail: sampleCollaborationDetail(),
        researchMode: mode,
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
      showRoute: async () => {},
    },
    catalog: { harnesses: sampleHarnesses(), harnessSessions: [], sessions: [], tools: [], capabilities: [], modelProfiles: [], models: [], runtime: { connected: true } },
    loadCatalog: async () => {},
    safeLog() {},
    answerFeedback: new Map(),
  });

  const tmAgent = makeTm('agent');
  assert.equal(typeof tmAgent.m3.startCrossReviewStream, 'function');
  assert.equal(typeof tmAgent.m3.startTurnStream, 'function');
  await tmAgent.send('并行深研', {
    collaboration: { enabled: true, workers: [{ harnessId: 'builtin-claude', model: 'claude-sonnet-4-6' }] },
  });
  assert.deepEqual(sentPayloads.at(-1).payload.collaboration, {
    enabled: true,
    workers: [{ harness_id: 'builtin-claude', model: 'claude-sonnet-4-6' }],
  });

  const tmDeep = makeTm('deep');
  await tmDeep.send('普通深研', {
    collaboration: { enabled: true, workers: [{ harnessId: 'builtin-claude' }] },
  });
  assert.deepEqual(sentPayloads.at(-1).payload.collaboration, {
    enabled: true,
    workers: [{ harness_id: 'builtin-claude' }],
  });
});

test('V2-M3 mounted UI: One-Click Cross-Review menu item, modal auto-suggestion, specialist card & Inspector row', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v2m3_cr=${Date.now()}`);
    const wb = shell.createWorkbench(env.root);
    const crossReviewCalls = [];

    const catalog = {
      harnesses: sampleHarnesses(),
      harnessSessions: [
        {
          id: 'fg_m3_cr',
          title: '中际旭创估值与光模块竞争格局',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          mode: 'deep',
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
    const route = { page: 'fingpt', terminal: true, sessionId: 'fg_m3_cr' };
    const detail = sampleCrossReviewDetail();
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
      loadCatalog: async () => {},
      openReferences() {},
      showRoute: async () => {},
      render() {},
      safeLog() {},
      answerFeedback: new Map(),
    });
    term.m3 = {
      ...term.m3,
      startCrossReviewStream: async (payload) => {
        crossReviewCalls.push(payload);
        return { lastSeq: 3, status: 'completed' };
      },
    };
    term.m2 = {
      ...term.m2,
      listFolders: async () => [],
      listSkills: async () => [],
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
    };
    term.skills = async () => [];

    wb.paint({
      className: 'app-shell context-open',
      topbar: topbarModel({ route, contextOpen: true }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({
        route,
        state,
        detail,
        catalog,
        terminal: term,
      }),
    });
    await flush(120);

    // 1. Original report card is intact & specialist Cross-Review card is appended separately
    const allMsgs = env.root.querySelectorAll('.fg-assistant');
    assert.equal(allMsgs.length, 2, 'should render both original turn and cross_review turn');
    assert.ok(allMsgs[0].textContent.includes('原稿维持看好'), 'original report must remain intact');

    const crCard = env.root.querySelector('[data-cross-review-card="true"]');
    assert.ok(crCard, 'cross-review specialist card must render');
    assert.ok(crCard.textContent.includes('独立复核 · Claude Code'), 'specialist card must badge reviewer harness');
    const perspPill = crCard.querySelector('[data-cross-review-perspective="red_team"]');
    assert.ok(perspPill && perspPill.textContent.includes('反方质疑与逻辑漏洞'), 'perspective pill must render');
    const metricsEl = crCard.querySelector('[data-cross-review-metrics="true"]');
    assert.ok(metricsEl && metricsEl.textContent.includes('14.6s') && metricsEl.textContent.includes('12,400 / 1,850'), 'real elapsed & usage must render');

    // 2. Collapsed answer footer has NO permanent 交叉复核 button; opening `…` reveals it
    assert.equal(env.root.querySelector('[data-answer-cross-review="true"]'), null, 'must NOT add permanent icon on answer footer');
    const moreBtn = env.root.querySelector('button[aria-label="更多回答操作"]');
    assert.ok(moreBtn, 'more actions button must exist on completed answer');
    moreBtn.click();
    await flush(50);

    const crMenuBtn = env.root.querySelector('[data-answer-cross-review="true"]');
    assert.ok(crMenuBtn && crMenuBtn.getAttribute('aria-label') === '交叉复核' && crMenuBtn.textContent.trim() === '', '交叉复核 icon-only item must appear inside … dropdown');

    // 3. Clicking 交叉复核 opens modal with auto-suggested different ready harness (Claude Code) & clean names (no (agy)/(dsh))
    crMenuBtn.click();
    await flush(60);

    const modal = env.doc.querySelector('[data-cross-review-modal="true"]');
    assert.ok(modal, 'FinGPTCrossReviewModal must open');
    assert.ok(!modal.textContent.includes('(agy)') && !modal.textContent.includes('(dsh)'), 'modal must never display (agy)/(dsh) suffixes');
    const suggestedBtn = modal.querySelector('[data-cr-provider="builtin-claude"]');
    assert.equal(suggestedBtn?.getAttribute('data-active'), 'true', 'should auto-suggest a different ready harness than primary Codex');
    assert.equal(modal.querySelector('[data-cr-provider="builtin-external-dsh"]'), null, 'non-ready harness must not appear as reviewer');

    const auditPerspectiveBtn = modal.querySelector('[data-cr-perspective="data_audit"]');
    assert.ok(auditPerspectiveBtn, 'data_audit perspective option must exist');
    auditPerspectiveBtn.click();
    await flush(40);

    const submitBtn = modal.querySelector('[data-cr-submit="true"]');
    assert.ok(submitBtn);
    submitBtn.click();
    await flush(80);

    assert.equal(crossReviewCalls.length, 1, 'submitting modal must invoke startCrossReviewStream');
    assert.equal(crossReviewCalls[0].targetTurnId, 'turn_orig_1');
    assert.equal(crossReviewCalls[0].reviewerHarnessId, 'builtin-claude');
    assert.equal(crossReviewCalls[0].perspective, 'data_audit');

    // 4. Session Inspector Section 3 (`轮次与协作`) shows BOTH original turn and `独立复核 · Claude Code` row
    const inspectorTurns = env.root.querySelector('[data-inspector-turns="true"]');
    assert.ok(inspectorTurns, 'Session Inspector Section 3 must exist');
    assert.ok(inspectorTurns.textContent.includes('第 1 轮 · Codex'), 'original turn row must appear');
    const crInspectorRow = inspectorTurns.querySelector('[data-inspector-turn-kind="cross_review"]');
    assert.ok(crInspectorRow && crInspectorRow.textContent.includes('独立复核 · Claude Code'), 'cross_review row must appear in Inspector Section 3');

    // 5. Research Panel shows reviewer attribution badge on cross-review sources/steps/files
    const attrBadges = env.root.querySelectorAll('[data-agent-attribution]');
    assert.ok(attrBadges.length > 0, 'Research Panel must show agent attribution badge for cross-review artifacts/sources');

    wb.destroy?.();
  } finally {
    env.restore();
  }
});

test('V2-M3 mounted UI: Agent-Mode Multi-Harness opt-in, composer chip, timeline track, Research Panel badges & Inspector collaborators', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v2m3_collab=${Date.now()}`);
    const wb = shell.createWorkbench(env.root);
    const sentTurns = [];

    const catalog = {
      harnesses: sampleHarnesses(),
      harnessSessions: [
        {
          id: 'fg_m3_collab',
          title: '算力光模块产业链多底座协同深研',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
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
    const route = { page: 'fingpt', terminal: true, sessionId: 'fg_m3_collab' };
    const detail = sampleCollaborationDetail();

    const mountWithMode = async (mode) => {
      const state = {
        route,
        detail,
        researchMode: mode,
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
        api: {
          sendFingptHarnessTurn: async (sid, payload) => {
            sentTurns.push({ sid, payload });
            return { ok: true };
          },
        },
        controller: {
          state,
          setDraft(v) { state.draft = v; },
          setResearchAsOf(v) { state.researchAsOf = v; },
          cancel: async () => {},
          refresh: async () => {},
          showRoute: async () => {},
        },
        catalog,
        loadCatalog: async () => {},
        openReferences() {},
        showRoute: async () => {},
        render() {},
        safeLog() {},
        answerFeedback: new Map(),
      });
      term.m2 = {
        ...term.m2,
        listFolders: async () => [],
        listSkills: async () => [],
      };
      term.skills = async () => [];
      wb.paint({
        className: 'app-shell context-open',
        topbar: topbarModel({ route, contextOpen: true }),
        rail: primaryRailModel({ route }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: fingptWorkspaceModel({
          route,
          state,
          detail,
          catalog,
          terminal: term,
        }),
      });
      await flush(120);
    };

    // 1. V3-M2: `+` menu surfaces `多底座协同` anytime (default OFF, zero chip initially)
    await mountWithMode('quick');
    assert.ok(env.root.querySelector('[data-add-collab="true"]'), 'V3-M2 + menu exposes 多底座协同 anytime when opted in');

    // 2. In `agent`/deep-research mode, `+` menu surfaces `多底座协同` (default OFF, zero chip initially)
    await mountWithMode('agent');
    const collabMenuBtn = env.root.querySelector('[data-add-collab="true"]');
    assert.ok(collabMenuBtn && collabMenuBtn.textContent.includes('多底座协同'), 'Agent mode + menu must show 多底座协同');
    assert.equal(env.root.querySelector('[data-collab-chip="true"]'), null, 'multi-harness must be OFF by default');

    // 3. Open popover, pick 2 ready workers (Claude Code + Antigravity), verify chip & zero (agy) suffix
    collabMenuBtn.click();
    await flush(50);
    const popover = env.root.querySelector('[data-collab-popover="true"]');
    assert.ok(popover, 'collaboration picker popover must open');
    assert.ok(!popover.textContent.includes('(agy)') && !popover.textContent.includes('(dsh)'), 'collab picker must strip (agy)/(dsh)');

    popover.querySelector('[data-collab-worker-option="builtin-claude"]').click();
    await flush(40);
    popover.querySelector('[data-collab-worker-option="builtin-agy"]').click();
    await flush(40);

    const chip = env.root.querySelector('[data-collab-chip="true"]');
    assert.ok(chip, 'removable multi-harness chip must render above composer');
    assert.ok(chip.textContent.includes('+Claude Code') && chip.textContent.includes('+Antigravity'), 'chip must display selected workers cleanly');

    // Clear chip disables collaboration
    chip.querySelector('[data-collab-clear="true"]').click();
    await flush(40);
    assert.equal(env.root.querySelector('[data-collab-chip="true"]'), null, 'clearing chip must turn collaboration OFF');

    // 4. Interleaved execution timeline displays Lead Plan -> parallel worker branches (with transparent single-branch failure) -> Lead Synthesis
    const collabTrack = env.root.querySelector('[data-collab-timeline="true"]');
    assert.ok(collabTrack, 'multi-harness timeline track must render');
    assert.ok(collabTrack.querySelector('[data-collab-milestone="plan"]'), 'Lead Plan milestone must render');
    const branchQuant = collabTrack.querySelector('[data-collab-branch="branch_quant"]');
    const branchBear = collabTrack.querySelector('[data-collab-branch="branch_bear"]');
    assert.ok(branchQuant && branchQuant.textContent.includes('已完成') && branchQuant.textContent.includes('18.4s'), 'completed worker branch must show state & elapsed');
    assert.ok(branchBear && branchBear.textContent.includes('失败降级'), 'failed worker branch must transparently show 失败降级');
    assert.ok(branchBear.querySelector('[data-branch-error="true"]')?.textContent.includes('上游模型连接超时'), 'single-branch failure error must remain visibly disclosed');
    assert.ok(collabTrack.querySelector('[data-collab-milestone="synthesis"]'), 'Lead Synthesis milestone must render');

    // 5. Session Inspector Section 3 (`轮次与协作`) upgrades to show Lead + collaborator rows with state & elapsed
    const inspectorTurns = env.root.querySelector('[data-inspector-turns="true"]');
    assert.ok(inspectorTurns.textContent.includes('主底座'), 'Lead turn row must be labeled in Inspector Section 3');
    const collabRow1 = inspectorTurns.querySelector('[data-inspector-collaborator="branch_quant"]');
    const collabRow2 = inspectorTurns.querySelector('[data-inspector-collaborator="branch_bear"]');
    assert.ok(collabRow1 && collabRow1.textContent.includes('Claude Code') && collabRow1.textContent.includes('已完成 · 18.4s'), 'Inspector must show completed collaborator state & elapsed');
    assert.ok(collabRow2 && collabRow2.textContent.includes('Antigravity') && collabRow2.textContent.includes('失败 · 4.2s'), 'Inspector must show failed collaborator state & elapsed');
    assert.ok(!inspectorTurns.textContent.includes('(agy)'), 'Inspector must never show (agy) suffix');

    // 6. Research Panel (`来源`, `活动`, `文件`) shows crisp non-truncated branch/agent attribution badges with full title tooltip
    const srcAttr = env.root.querySelector('[data-panel-view="sources"] [data-agent-attribution]');
    const actAttr = env.root.querySelector('[data-panel-view="activity"] [data-agent-attribution]');
    const fileAttr = env.root.querySelector('[data-panel-view="files"] [data-agent-attribution]');
    assert.ok(srcAttr, 'Sources tab must show worker branch attribution badge');
    assert.ok(actAttr, 'Activity tab must show worker branch attribution badge');
    assert.ok(fileAttr, 'Files tab must show worker branch attribution badge');
    assert.equal(srcAttr.textContent.trim(), 'Claude Code', 'Compact attribution badge must show crisp short harness name without truncation');
    assert.ok(srcAttr.getAttribute('title')?.includes('财务核验'), 'Full agent_label must be preserved in badge title tooltip');

    wb.destroy?.();
  } finally {
    env.restore();
  }
});

test('V2-M3 hard gates: app.mjs stays <= 262,144 bytes and M3 CSS/TSX contain zero bare hex or (agy)/(dsh) suffixes', () => {
  const appSize = fs.statSync(path.join(ROOT, 'app/research_web/ui/app.mjs')).size;
  assert.ok(appSize <= 262144, `app.mjs must stay <= 262,144 bytes, got ${appSize}`);

  const css = fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css'), 'utf8');
  const m3Section = css.slice(css.indexOf('FinGPT V2-M3'));
  assert.ok(m3Section.length > 200, 'V2-M3 CSS section must exist');
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(m3Section), false, 'V2-M3 CSS must contain zero bare #hex colors');
  assert.ok(css.includes('.fg-session-title > span { white-space:nowrap; flex-shrink:0; }'), 'FinGPT topbar crumb must keep nowrap/flex-shrink:0');
  assert.ok(css.includes('#app .fg-overview.fg-session-inspector .fg-inspector-row-main > span'), 'Session Inspector inline spans (e.g. 研究时点) must stay inline nowrap');

  const modalSrc = fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/FinGPTCrossReviewModal.tsx'), 'utf8');
  assert.equal(/\(agy\)|\(dsh\)/i.test(modalSrc), false, 'FinGPTCrossReviewModal must never hardcode (agy)/(dsh) suffixes');
});
