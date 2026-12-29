import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  ASOF_INVALID_ERROR,
  applyHarnessEvent,
  computeAsOfPresets,
  createFingptM2Client,
  normalizeCollaborationPayload,
  parseAsOfDateInput,
  projectHarnessSession,
  startTurnStream,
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
      this.keyCode = init.keyCode || 0;
      this.shiftKey = Boolean(init.shiftKey);
      this.isComposing = Boolean(init.isComposing);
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
    get previousSibling() {
      if (!this.parentNode) return null;
      const i = this.parentNode.childNodes.indexOf(this);
      return i > 0 ? this.parentNode.childNodes[i - 1] || null : null;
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
      if (this.disabled) return;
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
      const results = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (matchSelector(c, sel)) results.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return results;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  class Document extends Node {
    constructor() {
      super(9, null);
      this.ownerDocument = this;
      this.documentElement = new Element('html', this);
      this.body = new Element('body', this);
      this.documentElement.appendChild(this.body);
      this.appendChild(this.documentElement);
      this.activeElement = this.body;
      this.hidden = false;
    }
    createElement(tag) { return new Element(tag, this); }
    createElementNS(ns, tag) { return new Element(tag, this, ns); }
    createTextNode(text) { return new TextNode(text, this); }
    createComment(text) { return new CommentNode(text, this); }
    getElementById(id) { return this.documentElement.querySelector(`#${id}`); }
    querySelector(sel) { return this.documentElement.querySelector(sel); }
    querySelectorAll(sel) { return this.documentElement.querySelectorAll(sel); }
  }

  const document = new Document();
  class HTMLIFrameElement extends Element {}
  class HTMLInputElement extends Element {}
  class HTMLTextAreaElement extends Element {}
  class HTMLSelectElement extends Element {}
  class HTMLDialogElement extends Element {}
  class SVGElement extends Element {}
  const root = document.createElement('div');
  root.id = 'app';
  document.body.appendChild(root);
  const winListeners = new Map();
  const win = {
    document,
    location: { hash: '#/fingpt?view=ask', search: '', pathname: '/', origin: 'http://127.0.0.1:18088' },
    history: { pushState() {}, replaceState() {} },
    navigator: { clipboard: { writeText: async () => {} } },
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { winListeners.get(type)?.delete(fn); },
    dispatchEvent(evt) {
      for (const fn of [...(winListeners.get(evt.type) || [])]) fn(evt);
    },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    requestAnimationFrame: (fn) => setTimeout(fn, 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    getComputedStyle: () => ({ getPropertyValue: () => '' }),
    ResizeObserver: class { observe() {} disconnect() {} },
    Event: DomEvent,
    CustomEvent: class extends DomEvent { constructor(t, init = {}) { super(t, init); this.detail = init.detail; } },
    HTMLElement: Element,
    HTMLIFrameElement,
    HTMLInputElement,
    HTMLTextAreaElement,
    HTMLSelectElement,
    HTMLDialogElement,
    SVGElement,
    Element,
    Node,
  };
  win.window = win;
  win.self = win;
  document.defaultView = win;

  const saved = new Map();
  const setGlobal = (k, v) => {
    saved.set(k, Object.getOwnPropertyDescriptor(globalThis, k));
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: v });
  };
  for (const [k, v] of Object.entries({
    window: win,
    document,
    navigator: win.navigator,
    HTMLElement: Element,
    HTMLIFrameElement,
    HTMLInputElement,
    HTMLTextAreaElement,
    HTMLSelectElement,
    HTMLDialogElement,
    SVGElement,
    Element,
    Node,
    Event: DomEvent,
    CustomEvent: win.CustomEvent,
    ResizeObserver: win.ResizeObserver,
    requestAnimationFrame: win.requestAnimationFrame,
    cancelAnimationFrame: win.cancelAnimationFrame,
    IS_REACT_ACT_ENVIRONMENT: true,
  })) {
    setGlobal(k, v);
  }

  return {
    root,
    document,
    window: win,
    Event: DomEvent,
    restore() {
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
    items: [
      {
        id: 'builtin-codex',
        name: 'Codex',
        status: 'ready',
        available: true,
        default_model: 'gpt-5.4',
        model_entries: [{ id: 'gpt-5.4', label: 'GPT-5.4', enabled: true }],
      },
      {
        id: 'builtin-claude',
        name: 'Claude Code',
        status: 'ready',
        available: true,
        default_model: 'claude-sonnet-4-6',
        model_entries: [{ id: 'claude-sonnet-4-6', label: 'Claude Sonnet 4.6', enabled: true }],
      },
    ],
    preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.4' },
  };
}

function sampleV3M2Detail() {
  return {
    id: 'fg_v3_m2',
    title: '贵州茅台深度研究',
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    mode: 'agent',
    deep_research: true,
    status: 'completed',
    can_cancel: false,
    messages: [
      {
        id: 'u1',
        turn_id: 'turn_1',
        role: 'user',
        text: '用 $赛思·克拉曼视角 分析 贵州茅台 (600519.SH) 结合 @brief.pdf',
        inline_tokens: [
          { kind: 'plan', id: 'plan', label: '/plan' },
          { kind: 'text', text: ' 用 ' },
          { kind: 'skill', id: 'seth-klarman-perspective', label: '赛思·克拉曼视角' },
          { kind: 'text', text: ' 分析 ' },
          { kind: 'ticker', id: '600519.SH', symbol: '600519.SH', label: '贵州茅台', market: 'CN' },
          { kind: 'text', text: ' 结合 ' },
          { kind: 'file', id: 'uploads/brief.pdf', path: 'uploads/brief.pdf', label: 'brief.pdf', ext: 'pdf' },
          { kind: 'text', text: ' ' },
          { kind: 'asof', id: '2024-09-30', date: '2024-09-30', label: '截至 2024-09-30' },
        ],
      },
      {
        id: 'a1',
        turn_id: 'turn_1',
        role: 'assistant',
        text: '## 贵州茅台安全边际与现金流分析\n\n截至 2024-09-30，现金流充裕。',
        turn_meta: {
          turn_id: 'turn_1',
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          mode: 'agent',
          status: 'completed',
          duration_ms: 14200,
        },
      },
    ],
    turns: [
      {
        turn_id: 'turn_1',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        mode: 'agent',
        status: 'completed',
        duration_ms: 14200,
        timeline: [],
      },
    ],
    todo_tree: [
      {
        id: 'topic-1',
        number: '1',
        title: '行业格局与竞争壁垒',
        done: true,
        completed_count: 2,
        total_count: 2,
        children: [
          { id: 'topic-1-1', number: '1.1', title: '高端白酒市占率拆解', done: true, note_path: 'artifacts/notes/1.1_market.md' },
          { id: 'topic-1-2', number: '1.2', title: '渠道库存与批价趋势', done: true, note_path: 'artifacts/notes/1.2_channel.md' },
        ],
      },
      {
        id: 'topic-2',
        number: '2',
        title: '财务质量与估值安全边际',
        done: false,
        completed_count: 1,
        total_count: 2,
        children: [
          { id: 'topic-2-1', number: '2.1', title: '近 5 年自由现金流核验', done: true, note_path: 'artifacts/notes/2.1_fcf.md' },
          { id: 'topic-2-2', number: '2.2', title: 'DCF 敏感性矩阵测算', done: false },
        ],
      },
    ],
    todo_progress: {
      path: 'artifacts/todo.md',
      total: 4,
      completed: 3,
      items: [
        { id: 'topic-1-1', text: '高端白酒市占率拆解', checked: true, level: 1, group: '行业格局与竞争壁垒' },
      ],
    },
    ai_note_groups: [
      {
        id: 'topic-1',
        number: '1',
        title: '行业格局与竞争壁垒',
        done: true,
        completed_count: 2,
        total_count: 2,
        todo_items: [],
        notes: [{ path: 'artifacts/notes/1.1_market.md', name: '1.1_market.md', title: '高端白酒市占率拆解' }],
      },
    ],
    input_files: [
      { path: 'uploads/brief.pdf', name: 'brief.pdf', category: 'uploads', size_bytes: 20480, included_in_turn: true },
    ],
    artifact_files: [
      { path: 'artifacts/model.py', name: 'model.py', category: 'artifacts', size_bytes: 4096 },
      { path: 'artifacts/valuation.xlsx', name: 'valuation.xlsx', category: 'artifacts', size_bytes: 16384 },
      { path: 'artifacts/margin.chart.json', name: 'margin.chart.json', category: 'artifacts', size_bytes: 2048 },
      { path: 'artifacts/AGENTS.md', name: 'AGENTS.md', category: 'artifacts', size_bytes: 1024 },
    ],
    workspace_files: [
      { path: 'uploads/brief.pdf', name: 'brief.pdf', category: 'uploads', size_bytes: 20480, included_in_turn: true },
      { path: 'artifacts/model.py', name: 'model.py', category: 'artifacts', size_bytes: 4096 },
      { path: 'artifacts/valuation.xlsx', name: 'valuation.xlsx', category: 'artifacts', size_bytes: 16384 },
      { path: 'artifacts/margin.chart.json', name: 'margin.chart.json', category: 'artifacts', size_bytes: 2048 },
      { path: 'artifacts/AGENTS.md', name: 'AGENTS.md', category: 'artifacts', size_bytes: 1024 },
    ],
    sources: [],
    steps: [],
    plan: [],
    timeline: [],
    user_notes: { content: '', inject_to_context: true, updated_at: 0 },
    ai_notes: [],
  };
}

test('V3-M2 client contracts: /asof validator, relaxed collaboration, mentions API, todo_tree & inline_tokens projection', async () => {
  const refNow = new Date(2026, 11, 26); // 2026-12-26

  // 1. Strict /asof date parsing & validation
  assert.deepEqual(parseAsOfDateInput('2024-09-30', refNow), { ok: true, date: '2024-09-30', label: '截至 2024-09-30' });
  assert.deepEqual(parseAsOfDateInput('20240930', refNow), { ok: true, date: '2024-09-30', label: '截至 2024-09-30' });
  assert.deepEqual(parseAsOfDateInput('2024/9/30', refNow), { ok: true, date: '2024-09-30', label: '截至 2024-09-30' });
  for (const bad of ['2024-13-45', '2024-02-30', '2099-01-01', 'invalid', '']) {
    const res = parseAsOfDateInput(bad, refNow);
    assert.equal(res.ok, false, `Expected invalid date for ${bad}`);
    assert.equal(res.error, ASOF_INVALID_ERROR);
  }
  const presets = computeAsOfPresets(refNow);
  assert.deepEqual(presets.map((p) => p.name), ['上月末', '上季末', '去年底']);
  assert.equal(presets[0].date, '2026-11-30');
  assert.equal(presets[1].date, '2026-09-30');
  assert.equal(presets[2].date, '2025-12-31');

  // 2. Relaxed collaboration: allowed in quick / deep / agent when explicitly opted in, default OFF
  assert.equal(normalizeCollaborationPayload({ enabled: false, workers: [{ harnessId: 'builtin-claude' }] }, 'quick'), undefined);
  assert.deepEqual(
    normalizeCollaborationPayload({ enabled: true, workers: [{ harnessId: 'builtin-claude', model: 'claude-sonnet-4-6' }] }, 'quick'),
    { enabled: true, workers: [{ harness_id: 'builtin-claude', model: 'claude-sonnet-4-6' }] },
  );
  assert.deepEqual(
    normalizeCollaborationPayload({ enabled: true, workers: [{ harnessId: 'builtin-claude' }] }, 'deep'),
    { enabled: true, workers: [{ harness_id: 'builtin-claude' }] },
  );

  // 3. Mentions API & startTurnStream V3-M2 payload forwarding
  const calls = [];
  const fakeFetch = async (url, init = {}) => {
    calls.push({ url, init });
    if (url.includes('/mentions')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          query: '茅台',
          tickers: [{ kind: 'ticker', id: '600519.SH', symbol: '600519.SH', code: '600519', name: '贵州茅台', market: 'CN', asset_type: 'stock', subtitle: '600519.SH · CN' }],
          session_files: [{ kind: 'session_file', id: 'artifacts/todo.md', path: 'artifacts/todo.md', name: 'todo.md', title: 'todo.md', category: 'artifacts', size_bytes: 512, subtitle: 'artifacts/todo.md' }],
          knowledge: [{ kind: 'knowledge', id: 'kb-1', source_id: 'kb-1', title: '白酒渠道调研', version: 'v1', kb_name: '消费组', format: 'pdf', subtitle: '消费组' }],
          reports: [{ kind: 'report', id: 'rpt-1', source_id: 'rpt-1', title: '白酒季度复盘', version: 'v1', period_label: '2026Q3', format: 'md', subtitle: '2026Q3' }],
        }),
      };
    }
    return {
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      json: async () => ({ status: 'running', last_event_seq: 1 }),
    };
  };

  const m2 = createFingptM2Client('/api/research/fingpt-harness', fakeFetch);
  const mentions = await m2.searchMentions('茅台', { sessionId: 'fg_v3_m2', limit: 8 });
  assert.equal(mentions.tickers[0].symbol, '600519.SH');
  assert.equal(mentions.sessionFiles[0].path, 'artifacts/todo.md');
  assert.equal(mentions.knowledge[0].sourceId, 'kb-1');
  assert.equal(mentions.reports[0].periodLabel, '2026Q3');
  assert.match(calls[0].url, /\/mentions\?q=.*session_id=fg_v3_m2&limit=8/);

  await startTurnStream('fg_v3_m2', {
    prompt: '分析贵州茅台',
    harnessId: 'builtin-codex',
    mode: 'agent',
    deepResearch: true,
    planFirst: true,
    asOf: '2024-09-30',
    referencedTickers: [{ symbol: '600519.SH', name: '贵州茅台', market: 'CN' }],
    referencedMaterials: [{ source_type: 'session_file', id: 'uploads/brief.pdf', path: 'uploads/brief.pdf', title: 'brief.pdf' }],
    inlineTokens: [{ kind: 'ticker', id: '600519.SH', symbol: '600519.SH', label: '贵州茅台', market: 'CN' }],
    collaboration: { enabled: true, workers: [{ harnessId: 'builtin-claude' }] },
    fetcher: fakeFetch,
  });
  const turnBody = JSON.parse(calls.at(-1).init.body);
  assert.equal(turnBody.deep_research, true);
  assert.equal(turnBody.plan_first, true);
  assert.equal(turnBody.as_of, '2024-09-30');
  assert.equal(turnBody.referenced_tickers[0].symbol, '600519.SH');
  assert.equal(turnBody.referenced_materials[0].source_type, 'session_file');
  assert.equal(turnBody.inline_tokens[0].kind, 'ticker');
  assert.deepEqual(turnBody.collaboration, { enabled: true, workers: [{ harness_id: 'builtin-claude' }] });

  // 4. Projection & SSE reducer for 2-level todo_tree and inline_tokens
  const projected = projectHarnessSession(sampleV3M2Detail());
  assert.equal(projected.deepResearch, true);
  assert.equal(projected.todoTree.length, 2);
  assert.equal(projected.todoTree[0].completedCount, 2);
  assert.equal(projected.todoTree[0].children[0].notePath, 'artifacts/notes/1.1_market.md');
  assert.equal(projected.todoProgress.tree.length, 2);
  assert.equal(projected.messages[0].inlineTokens.length, 9);
  assert.equal(projected.messages[0].inlineTokens[4].symbol, '600519.SH');

  const updatedDetail = applyHarnessEvent(sampleV3M2Detail(), 'todo_tree', {
    todo_tree: [{ id: 't9', number: '1', title: '新专题', done: true, completed_count: 1, total_count: 1, children: [] }],
  });
  assert.equal(updatedDetail.todo_tree.length, 1);
  assert.equal(updatedDetail.todo_tree[0].title, '新专题');
});

test('V3-M2 mounted UI: composer overhaul, deep-research pill, 2-item + menu, inline atomic tokens, /asof guard, IME safety, FileTypeIcon & 2-level todo.md', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m2=${Date.now()}`);
    const wb = shell.createWorkbench(env.root);
    const sentCalls = [];
    const contextPatches = [];
    const detail = sampleV3M2Detail();
    const catalog = {
      harnesses: sampleHarnesses(),
      harnessSessions: [
        {
          id: detail.id,
          title: detail.title,
          harness_id: 'builtin-codex',
          harness_name: 'Codex',
          model: 'gpt-5.4',
          mode: 'agent',
          deep_research: true,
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
    const route = { page: 'fingpt', terminal: true, sessionId: detail.id };
    const state = {
      route,
      detail,
      researchMode: 'quick',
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
          sentCalls.push({ sid, payload });
          return { ok: true };
        },
      },
      controller: {
        state,
        setDraft(v) { state.draft = v; },
        setResearchAsOf(v) { state.researchAsOf = v; },
        setResearchMode(v) { state.researchMode = v; },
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
      searchSessions: async ({ q } = {}) => ({
        total: q && q.includes('茅台') ? 1 : 0,
        items: q && q.includes('茅台')
          ? [{
              id: 'fg_prev_mt',
              title: '贵州茅台2026Q2批价与渠道库存复盘',
              href: '#/fingpt?session=fg_prev_mt',
              running: false,
              mode: 'agent',
              time: Math.floor(Date.now() / 1000) - 86400,
              harnessName: 'Codex',
              status: 'completed',
            }]
          : [],
      }),
      listSkills: async () => [
        { id: 'seth-klarman-perspective', name: '赛思·克拉曼视角', description: '安全边际与风险规避', category: '投资大师' },
      ],
      searchMentions: async (q) => ({
        query: q,
        tickers: q === 'hjetf'
          ? [{ kind: 'ticker', id: '518880.SH', symbol: '518880.SH', code: '518880', name: '黄金ETF', market: 'CN', assetType: 'etf', subtitle: '518880.SH · CN' }]
          : [{ kind: 'ticker', id: '600519.SH', symbol: '600519.SH', code: '600519', name: '贵州茅台', market: 'CN', assetType: 'stock', subtitle: '600519.SH · CN' }],
        sessionFiles: [
          { kind: 'session_file', id: 'artifacts/model.py', path: 'artifacts/model.py', name: 'model.py', title: 'model.py', category: 'artifacts', sizeBytes: 4096, subtitle: 'artifacts/model.py' },
        ],
        knowledge: [
          { kind: 'knowledge', id: 'kb-1', sourceId: 'kb-1', title: '白酒渠道调研纪要', version: 'v1', kbName: '消费组', format: 'pdf', subtitle: '消费组' },
        ],
        reports: [
          { kind: 'report', id: 'rpt-1', sourceId: 'rpt-1', title: '高端白酒季报点评', version: 'v1', periodLabel: '2026Q3', format: 'md', subtitle: '2026Q3' },
        ],
      }),
      updateContext: async (patch) => {
        contextPatches.push(patch);
        return { id: detail.id };
      },
    };
    term.skills = async () => [];

    const paintApp = () => {
      wb.paint({
        className: 'app-shell context-open',
        topbar: topbarModel({ route, contextOpen: true }),
        rail: primaryRailModel({ route }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: fingptWorkspaceModel({ route, state, detail, catalog, terminal: term }),
      });
    };
    const origSetResearchMode = term.m2 ? null : null;
    void origSetResearchMode;

    paintApp();
    await flush(120);

    // 1. Composer layout overhaul: NO 3-mode dropdown, NO permanent 深度研究 pill (toggled via `/deep` -> active-only chip), 2-item + menu, exact placeholder, circular send button
    assert.equal(env.root.querySelector('select.fg-mode'), null, '3-mode dropdown must be completely removed');
    assert.equal(env.root.querySelector('[data-deep-research-toggle="true"]'), null, 'Permanent 深度研究 bottom pill must be removed (toggled via /deep)');
    assert.equal(env.root.querySelector('[data-deep-research-chip="true"]'), null, '深度研究 active chip must stay hidden while OFF');

    const editor = env.root.querySelector('#fingpt-question');
    assert.ok(editor && editor.getAttribute('data-rich-composer') === 'true');
    assert.equal(editor.getAttribute('data-placeholder'), '想问什么都可以。@ 标的或文件，$ 使用技能，/ 输入命令');

    // Toggle 深度研究 ON via `/deep`, verify removable chip appears, dismiss via chip, then re-enable via `/deep` for submit check
    editor._value = '/deep';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(40);
    const deepOpt = env.root.querySelector('[data-slash-option="deep"]');
    assert.ok(deepOpt, '/deep slash option appears');
    deepOpt.click();
    await flush(40);
    const deepChip = env.root.querySelector('[data-deep-research-chip="true"]');
    assert.ok(deepChip, 'Activating /deep reveals removable 深度研究 chip');
    deepChip.click();
    await flush(40);
    assert.equal(env.root.querySelector('[data-deep-research-chip="true"]'), null, 'Clicking 深度研究 chip turns it OFF');
    editor._value = '/deep';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(40);
    env.root.querySelector('[data-slash-option="deep"]').click();
    await flush(40); // leave ON for submit assertion below

    const addMenuButtons = Array.from(env.root.querySelectorAll('.fg-add-menu button'));
    assert.equal(addMenuButtons.length, 2, '+ menu must be trimmed to ONLY 2 items');
    assert.match(addMenuButtons[0].textContent, /添加材料/);
    assert.match(addMenuButtons[1].textContent, /多底座协同/);
    assert.equal(env.root.querySelector('.fg-add-menu small'), null, '+ menu must have zero verbose subtitles');
    assert.equal(addMenuButtons.some((b) => /研究设置|选择投研技能|设定研究时点/.test(b.textContent)), false);

    const sendBtn = env.root.querySelector('.fg-send-btn[aria-label="发送"]');
    assert.ok(sendBtn, 'High-visibility circular send button must exist');
    assert.equal(sendBtn.getAttribute('data-send-state'), 'empty', 'Empty composer shows legible circular empty state');

    // 2. Sent user message bubble restores colored inline tokens identically
    const userBubble = env.root.querySelector('.fg-user [data-user-inline-tokens="true"]');
    assert.ok(userBubble, 'Sent user bubble must render inline token flow');
    assert.ok(userBubble.querySelector('[data-inline-token="plan"]'));
    assert.ok(userBubble.querySelector('[data-inline-token="skill"]'));
    const bubbleTicker = userBubble.querySelector('[data-inline-token="ticker"][data-token-symbol="600519.SH"]');
    assert.ok(bubbleTicker);
    assert.equal(bubbleTicker.getAttribute('data-ticker-interactive'), 'true', 'Ticker pill in user bubble must be interactive');
    assert.match(bubbleTicker.getAttribute('href') || '', /#\/assets\?asset=600519\.SH/);
    assert.ok(userBubble.querySelector('[data-inline-token="file"] [data-file-type-icon="pdf"]'));
    assert.ok(userBubble.querySelector('[data-inline-token="asof"][data-token-date="2024-09-30"]'));

    // 3. Minimalist monochrome `任务 X/Y` checklist in main chat stream & full tree in right Research Space
    const trailToggleBtn = env.root.querySelector('.fg-trail-v2 .fg-tl-header');
    if (trailToggleBtn && trailToggleBtn.getAttribute('aria-expanded') === 'false') {
      trailToggleBtn.click();
      await flush(30);
    }
    const streamTree = env.root.querySelector('[data-todo-tree-stream="true"]');
    assert.ok(streamTree, 'Main chat stream must render collapsible monochrome task checklist');
    assert.equal(streamTree.getAttribute('data-expanded'), 'true', 'Compact Level-1 task checklist starts open cleanly');
    assert.equal(streamTree.querySelectorAll('[data-todo-topic]').length, 2);
    assert.equal(streamTree.querySelectorAll('[data-todo-subitem]').length, 0, 'Subitems stay collapsed until clicked');
    // Click both topics to expand all 4 subitems on demand
    for (const btn of streamTree.querySelectorAll('[data-todo-topic] .fg-stream-todo-topic-btn')) {
      btn.click();
    }
    await flush(30);
    assert.equal(streamTree.querySelectorAll('[data-todo-subitem]').length, 4);
    assert.match(streamTree.textContent, /行业格局与竞争壁垒/);
    assert.match(streamTree.textContent, /1\.1/);
    // Clicking header collapses cleanly to 1 line
    const streamToggle = streamTree.querySelector('[data-todo-stream-toggle="true"]');
    assert.ok(streamToggle, 'Checklist header toggle button renders');
    streamToggle.click();
    await flush(30);
    assert.equal(streamTree.getAttribute('data-expanded'), 'false', 'Checklist collapses cleanly on click');

    const notesTabBtn = env.root.querySelector('[data-panel-tab="notes"]');
    notesTabBtn.click();
    await flush(50);
    assert.ok(env.root.querySelector('[data-panel-view="notes"] .fg-user-notes-editor'), 'Notes tab stays focused on personal notes');
    assert.equal(env.root.querySelector('[data-panel-view="notes"] [data-todo-tree="true"]'), null, 'Notes tab omits duplicate todo tree');

    const filesTabBtn = env.root.querySelector('[data-panel-tab="files"]');
    filesTabBtn.click();
    await flush(50);
    const filesView = env.root.querySelector('[data-panel-view="files"]');
    assert.ok(filesView.querySelector('[data-file-type-icon="python"]'), 'Files tab renders Python FileTypeIcon');
    assert.ok(filesView.querySelector('[data-file-type-icon="spreadsheet"]'), 'Files tab renders Excel FileTypeIcon');
    assert.ok(filesView.querySelector('[data-file-type-icon="chart"]'), 'Files tab renders .chart.json FileTypeIcon');
    assert.ok(filesView.querySelector('[data-file-type-icon="agent"]'), 'Files tab renders AGENTS.md FileTypeIcon');
    assert.ok(filesView.querySelector('[data-file-type-icon="pdf"]'), 'Files tab renders PDF FileTypeIcon');

    // 4. `@` mentions autocomplete ordering (non-empty query -> 标的 FIRST) + Chinese-adjacent `@gzmt` & multi-asset badge + IME live trigger
    editor._value = 'user@example.com';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(160);
    assert.equal(env.root.querySelector('[data-autocomplete-popover="mention"]'), null, 'Email address must NOT trigger @ mention popup');

    editor._value = '对比一下@hjetf';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(180);
    const etfPopover = env.root.querySelector('[data-autocomplete-popover="mention"]');
    assert.ok(etfPopover, 'Chinese-adjacent @hjetf without preceding space opens mention popup');
    assert.ok(etfPopover.querySelector('[data-mention-badge="ETF"]'), 'ETF mention shows explicit ETF category badge');
    assert.ok(etfPopover.querySelector('[data-ticker-asset-type="etf"]'), 'ETF mention renders dedicated ETF stacked-layers icon');

    editor._value = '分析一下@gzmt';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(180);
    const mentionPopover = env.root.querySelector('[data-autocomplete-popover="mention"]');
    assert.ok(mentionPopover, 'Typing 分析一下@gzmt opens upward mention popup');
    const mentionKinds = Array.from(mentionPopover.querySelectorAll('[data-mention-kind]'), (el) => el.getAttribute('data-mention-kind'));
    assert.equal(mentionKinds[0], 'ticker', 'Non-empty query with ticker matches MUST show 标的 FIRST');
    assert.ok(mentionPopover.querySelector('[data-mention-badge="股票"]'), 'Stock mention shows explicit 股票 category badge');
    assert.ok(mentionPopover.querySelector('[data-ticker-asset-type="stock"]'), 'Stock mention renders dedicated candlestick icon');
    assert.ok(mentionPopover.querySelector('[data-mention-filter-bar="true"]'), 'Multi-category mention results show category filter strip');
    assert.ok(mentionPopover.querySelector('[data-file-type-icon="python"]'), 'Mention popup renders FileTypeIcon for files');
    mentionPopover.querySelector('[data-mention-kind="ticker"]').click();
    await flush(50);
    assert.ok(editor.querySelector('[data-inline-token="ticker"][data-token-symbol="600519.SH"]'), 'Selected ticker turns into inline atomic token');

    // 5. `$` skill -> inline purple token (NO clunky top gray skill chip bar!)
    editor._value = '$';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(80);
    const skillOpt = env.root.querySelector('[data-skill-option="seth-klarman-perspective"]');
    assert.ok(skillOpt);
    skillOpt.click();
    await flush(50);
    assert.ok(editor.querySelector('[data-inline-token="skill"][data-token-id="seth-klarman-perspective"]'), 'Selected skill turns into inline atomic token');
    assert.equal(env.root.querySelector('[data-skill-chip]'), null, 'Clunky top gray skill chip bar must NOT exist');

    // 6. `/` V3 command set (NO /mode!, includes /compare!) + `/plan` bottom-bar mode chip next to `+`
    editor._value = '/';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(50);
    const slashIds = Array.from(env.root.querySelectorAll('[data-slash-option]'), (el) => el.getAttribute('data-slash-option'));
    assert.deepEqual(slashIds, ['deep', 'plan', 'compare', 'collab', 'model', 'asof', 'attach', 'export', 'clear']);
    assert.equal(slashIds.includes('mode'), false, '/mode must be removed');
    env.root.querySelector('[data-slash-option="plan"]').click();
    await flush(50);
    assert.ok(env.root.querySelector('.fg-bar [data-plan-mode-chip="true"]'), '/plan activates removable Plan chip next to + in bottom bar');
    assert.equal(editor.querySelector('[data-inline-token="plan"]'), null, '/plan stays in bottom bar next to + instead of inside text area');

    // 6b. Cross-session memory recall bar appears automatically for 600519.SH, expands list, and mounts as context
    await flush(280);
    const recallBar = env.root.querySelector('[data-memory-recall-bar="true"]');
    assert.ok(recallBar, 'Inserting @gzmt triggers cross-session historical research memory recall bar');
    assert.match(recallBar.textContent, /贵州茅台/);
    recallBar.querySelector('[data-memory-recall-toggle="true"]').click();
    await flush(30);
    const recallList = env.root.querySelector('[data-memory-recall-list="true"]');
    assert.ok(recallList && recallList.textContent.includes('贵州茅台2026Q2批价与渠道库存复盘'));
    recallBar.querySelector('[data-memory-recall-attach="true"]').click();
    await flush(40);
    assert.ok(env.root.querySelector('[data-memory-chip="fg_prev_mt"]'), '1-click attach mounts historical session chip');
    assert.equal(env.root.querySelector('[data-memory-recall-bar="true"]'), null, 'Recall bar hides once all matched memories are mounted');

    // 7. `/asof` invalid date guard (blocks send, never creates token) + valid date auto-converts to amber token
    editor._value = '/asof 2024-13-45';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(50);
    assert.equal(editor.querySelector('[data-inline-token="asof"]'), null, 'Invalid date must NEVER turn into a token');
    assert.ok(env.root.querySelector('[data-asof-error="true"]'), 'Invalid /asof date must show inline validation error');
    const enterBlocked = new env.Event('keydown', { bubbles: true, cancelable: true, key: 'Enter', keyCode: 13 });
    editor.dispatchEvent(enterBlocked);
    await flush(50);
    assert.equal(sentCalls.length, 0, 'Invalid /asof date must block accidental send');

    editor._value = '/asof 20240930';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(60);
    assert.equal(env.root.querySelector('[data-asof-error="true"]'), null, 'Valid /asof date clears error');
    assert.ok(editor.querySelector('[data-inline-token="asof"][data-token-date="2024-09-30"]'), 'Valid /asof date turns into amber calendar token');
    assert.ok(contextPatches.some((p) => p.asOf === '2024-09-30'), 'Valid /asof syncs with session context');

    // 7b. Regression (#316): Parent re-renders (e.g. toggling 深度研究 or syncing state.researchAsOf + state.draft) MUST preserve ALL inline atomic tokens!
    state.researchAsOf = '2024-09-30';
    state.researchMode = 'agent';
    paintApp();
    await flush(60);
    env.root.querySelector('[data-deep-research-chip="true"]')?.click();
    state.researchMode = 'quick';
    paintApp();
    await flush(60);
    state.researchMode = 'agent';
    paintApp();
    await flush(60);
    assert.ok(
      editor.querySelector('[data-inline-token="ticker"][data-token-symbol="600519.SH"]'),
      'Parent re-render & 深度研究 toggle MUST preserve inline ticker token',
    );
    assert.ok(
      editor.querySelector('[data-inline-token="skill"][data-token-id="seth-klarman-perspective"]'),
      'Parent re-render & 深度研究 toggle MUST preserve inline skill token',
    );
    assert.ok(
      editor.querySelector('[data-inline-token="asof"][data-token-date="2024-09-30"]'),
      'Parent re-render & 深度研究 toggle MUST preserve inline amber /asof token',
    );
    assert.equal(
      env.root.querySelector('[data-asof-chip="true"]'),
      null,
      'Inline /asof token must NOT trigger duplicate top fallback as_of chip on parent re-render',
    );

    // 8. Chinese IME safety: Enter during compositionstart MUST NOT submit!
    editor._value = '深度分析自由现金流';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(40);
    editor.dispatchEvent(new env.Event('compositionstart', { bubbles: true }));
    const imeEnter = new env.Event('keydown', { bubbles: true, cancelable: true, key: 'Enter', keyCode: 229, isComposing: true });
    editor.dispatchEvent(imeEnter);
    await flush(40);
    assert.equal(sentCalls.length, 0, 'Enter during Chinese IME composition must NEVER submit');
    editor.dispatchEvent(new env.Event('compositionend', { bubbles: true }));
    await flush(40);

    // 9. Ready circular button & submit forwards deep_research, plan_first, referenced_tickers, selected_skills, as_of & inline_tokens
    const readySendBtn = env.root.querySelector('.fg-send-btn[aria-label="发送"]');
    assert.equal(readySendBtn.getAttribute('data-send-state'), 'ready');
    readySendBtn.click();
    await flush(80);
    assert.equal(sentCalls.length, 1);
    const sentPayload = sentCalls[0].payload;
    assert.equal(sentPayload.deep_research, true);
    assert.equal(sentPayload.plan_first, true);
    assert.equal(sentPayload.as_of, '2024-09-30');
    assert.equal(sentPayload.referenced_tickers[0].symbol, '600519.SH');
    assert.ok(sentPayload.selected_skills.includes('seth-klarman-perspective'));
    assert.ok(Array.isArray(sentPayload.inline_tokens) && sentPayload.inline_tokens.length > 0);
    assert.match(sentPayload.prompt, /\[已挂载历史研究记忆\]/);
    assert.ok(sentPayload.referenced_materials.some((m) => m.id === 'rpt-1'), 'Mounted report memory forwards into referenced_materials');

    // 9b. `/compare` workflow: 2 tickers surface contextual quick-trigger chip, activating injects structured comparison workflow
    editor._value = '@茅台';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(180);
    env.root.querySelector('[data-mention-kind="ticker"]').click();
    await flush(50);
    editor._value = '@hjetf';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(180);
    env.root.querySelector('[data-mention-kind="ticker"]').click();
    await flush(60);
    const compareSuggest = env.root.querySelector('[data-compare-suggest-chip="true"]');
    assert.ok(compareSuggest, 'Having >= 2 tickers surfaces contextual quick-compare suggestion chip');
    assert.match(compareSuggest.textContent, /横向对比 2 只标的/);
    compareSuggest.click();
    await flush(40);
    assert.ok(env.root.querySelector('[data-compare-mode-chip="true"]'), 'Clicking compare suggestion activates removable 横向对比 mode chip');
    const compareSendBtn = env.root.querySelector('.fg-send-btn[aria-label="发送"]');
    compareSendBtn.click();
    await flush(80);
    assert.equal(sentCalls.length, 2);
    assert.doesNotMatch(
      sentCalls[1].payload.prompt,
      /\[横向对比工作流\]/,
      'Compare workflow prompt must NEVER pollute user prompt/bubble with raw [横向对比工作流] boilerplate',
    );
    assert.match(sentCalls[1].payload.prompt, /600519\.SH/);
    assert.match(sentCalls[1].payload.prompt, /518880\.SH/);
    assert.equal(env.root.querySelector('[data-compare-mode-chip="true"]'), null, 'Compare mode resets cleanly after submit');

    // 9b2. First-class compare_mode & chapter_specs[].subtasks forwarding via terminal.send + startTurnStream + projectHarnessSession
    await term.send('对比茅台与五粮液毛利率与估值', {
      compareMode: true,
      confirmedOutline: {
        chapters: ['盈利质量', '估值对比'],
        chapterSpecs: [{ title: '盈利质量', subtasks: ['ROE 拆解', '现金流质量'] }],
      },
    });
    assert.equal(sentCalls.length, 3);
    assert.equal(sentCalls[2].payload.compare_mode, true, 'terminal.send forwards first-class compare_mode: true');
    assert.equal(sentCalls[2].payload.prompt, '对比茅台与五粮液毛利率与估值');
    assert.deepEqual(sentCalls[2].payload.confirmed_outline.chapter_specs, [
      { title: '盈利质量', subtasks: ['ROE 拆解', '现金流质量'] },
    ]);

    const { startTurnStream, projectHarnessSession } = await import(
      pathToFileURL(path.join(ROOT, 'app/research_web/ui/fingpt-harness-client.mjs')).href
    );
    let capturedBody = null;
    await startTurnStream('sess-cmp', {
      prompt: '横向对比两只 ETF',
      compareMode: true,
      confirmedOutline: {
        chapters: ['费率与流动性', '跟踪误差'],
        chapterSpecs: [{ title: '费率与流动性', subtasks: ['管理费与托管费', '日均成交额'] }],
      },
      fetcher: async (_url, opts) => {
        capturedBody = JSON.parse(opts.body);
        return {
          ok: true,
          status: 202,
          headers: new Map([['content-type', 'application/json']]),
          json: async () => ({ status: 'running', last_event_seq: 1 }),
        };
      },
    });
    assert.equal(capturedBody.compare_mode, true, 'startTurnStream sends compare_mode: true');
    assert.deepEqual(capturedBody.confirmed_outline.chapter_specs, [
      { title: '费率与流动性', subtasks: ['管理费与托管费', '日均成交额'] },
    ]);
    const projCmp = projectHarnessSession({
      id: 'sess-cmp',
      session_family: 'external_harness',
      turns: [
        {
          turn_id: 't-cmp',
          mode: 'quick',
          status: 'completed',
          compare_mode: true,
          confirmed_outline: {
            chapters: ['费率与流动性'],
            chapter_specs: [{ title: '费率与流动性', subtasks: ['管理费与托管费'] }],
          },
        },
      ],
      messages: [],
    });
    assert.equal(projCmp.turns[0].turnMeta?.compareMode, true, 'projectTurnMeta projects compare_mode -> compareMode');
    assert.deepEqual(projCmp.turns[0].turnMeta?.confirmedOutline?.chapterSpecs, [
      { title: '费率与流动性', subtasks: ['管理费与托管费'] },
    ]);

    // 9c. Inline [S1] citation hover provenance card renders on focus/hover & locates source
    const citeLink = env.root.querySelector('.fg-body a[href="#fg-source-1"]');
    if (citeLink) {
      citeLink.dispatchEvent(new env.Event('focus', { bubbles: true }));
      await flush(40);
      const citeCard = env.document.body.querySelector('[data-citation-hover-card="S1"]');
      assert.ok(citeCard, 'Focusing inline [S1] citation opens floating provenance card');
      assert.match(citeCard.textContent, /S1/);
      const locateBtn = citeCard.querySelector('[data-citation-locate-btn="true"]');
      assert.ok(locateBtn, 'Citation hover card provides 1-click locate-in-sources button');
      locateBtn.click();
      await flush(40);
      assert.equal(env.document.body.querySelector('[data-citation-hover-card="S1"]'), null, 'Locating source closes hover card');
    }

    // 10. Single-Backspace atomic token deletion
    editor._value = '@茅台';
    editor.dispatchEvent(new env.Event('input', { bubbles: true }));
    await flush(180);
    env.root.querySelector('[data-mention-kind="ticker"]').click();
    await flush(50);
    assert.ok(editor.querySelector('[data-inline-token="ticker"]'));
    editor.dispatchEvent(new env.Event('keydown', { bubbles: true, cancelable: true, key: 'Backspace', keyCode: 8 }));
    await flush(50);
    assert.equal(editor.querySelector('[data-inline-token="ticker"]'), null, 'Single Backspace must atomically delete inline token');

    wb.destroy?.();
  } finally {
    env.restore();
  }
});

test('V3-M2 hard gates: zero bare hex/px, FileTypeIcon coverage, A-share RED ticker token, fade mask & app.mjs <= 262,144 B', () => {
  const appSize = fs.statSync(path.join(ROOT, 'app/research_web/ui/app.mjs')).size;
  assert.ok(appSize <= 262144, `app.mjs must stay <= 262,144 bytes, got ${appSize}`);

  const tokensCss = fs.readFileSync(path.join(ROOT, 'app/research_web/ui/tokens.css'), 'utf8');
  assert.match(tokensCss, /--fg-token-ticker:\s*var\(--color-up\)/i, 'Ticker token must follow global --color-up (red-up/green-down & green-up/red-down linkage)');
  assert.match(tokensCss, /--color-up:\s*#dc2626/i, 'Light red-up theme --color-up must be A-share auspicious RED');
  assert.match(tokensCss, /--color-up:\s*#f87171/i, 'Dark red-up theme --color-up must be bright A-share RED');
  assert.match(tokensCss, /:root\[data-market-color='intl'\][\s\S]*--color-up:\s*#15803d/i, 'Light green-up (intl) --color-up must switch to green');
  assert.match(tokensCss, /--fg-token-skill:/);
  assert.match(tokensCss, /--fg-token-asof:/);
  assert.match(tokensCss, /--fg-send-bg:/);
  assert.match(tokensCss, /--fg-send-empty-bg:/);

  const terminalCss = fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css'), 'utf8');
  const v3m2Section = terminalCss.slice(terminalCss.indexOf('FinGPT V3-M2'));
  assert.ok(v3m2Section.length > 500, 'V3-M2 CSS section must exist');
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(v3m2Section), false, 'V3-M2 CSS must have ZERO bare #hex literals');
  assert.match(v3m2Section, /mask-image:\s*linear-gradient/, 'Autocomplete popups must have CSS mask-image scroll-edge fade');
  assert.match(v3m2Section, /\.fg-send-btn\.rwb-button/, 'Circular send button style must exist');

  const ftiSrc = fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/FileTypeIcon.tsx'), 'utf8');
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(ftiSrc), false, 'FileTypeIcon.tsx must use tokens.css variables with ZERO bare #hex');
  for (const kind of [
    'python', 'notebook', 'markdown', 'spreadsheet', 'csv', 'parquet', 'json', 'chart',
    'yaml', 'toml', 'xml', 'js', 'ts', 'react', 'css', 'html', 'rust', 'go', 'java', 'cpp',
    'agent', 'pdf', 'word', 'ppt', 'text', 'image', 'svg', 'audio', 'video',
    'sql', 'shell', 'env', 'docker', 'git', 'lock', 'archive', 'knowledge', 'report',
  ]) {
    assert.ok(
      ftiSrc.includes(`case '${kind}':`) || ftiSrc.includes(`\n  ${kind}:`),
      `FileTypeIcon.tsx must handle kind=${kind}`,
    );
  }
});
