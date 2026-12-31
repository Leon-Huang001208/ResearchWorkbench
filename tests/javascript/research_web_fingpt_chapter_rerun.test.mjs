import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  applyHarnessEvent,
  createFingptM3Client,
  projectHarnessSession,
  rerunBranch,
} from '../../app/research_web/ui/fingpt-harness-client.mjs';
import { terminalModel } from '../../app/research_web/ui/fingpt-terminal.mjs';
import {
  fingptWorkspaceModel,
  primaryRailModel,
  topbarModel,
} from '../../app/research_web/ui/shell-bridge.mjs';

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
        const eq = inner.indexOf('=');
        if (eq === -1) {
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

  function matchSelector(el, selectorGroup) {
    return selectorGroup.split(',').map((s) => s.trim()).some((sel) => {
      const tokens = sel.split(/\s+/).filter(Boolean);
      if (tokens.length === 1) return matchSimpleSelector(el, tokens[0]);
      if (!matchSimpleSelector(el, tokens.at(-1))) return false;
      let cur = el;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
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
  const nativeSetInterval = globalThis.setInterval;
  const nativeClearInterval = globalThis.clearInterval;
  const timers = new Set();
  const intervals = new Set();
  const trackTimeout = (fn, ms) => {
    const id = setTimeout(() => { timers.delete(id); fn(); }, ms);
    timers.add(id);
    return id;
  };
  const trackClearTimeout = (id) => { timers.delete(id); clearTimeout(id); };
  const trackInterval = (fn, ms) => {
    const id = nativeSetInterval(fn, ms);
    intervals.add(id);
    return id;
  };
  const trackClearInterval = (id) => { intervals.delete(id); nativeClearInterval(id); };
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
    setInterval: trackInterval,
    clearInterval: trackClearInterval,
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
  assignGlobal('requestAnimationFrame', win.requestAnimationFrame);
  assignGlobal('cancelAnimationFrame', win.cancelAnimationFrame);
  assignGlobal('setInterval', trackInterval);
  assignGlobal('clearInterval', trackClearInterval);
  assignGlobal('Event', DomEvent);
  assignGlobal('CustomEvent', win.CustomEvent);
  assignGlobal('Node', Node);
  assignGlobal('Element', Element);
  assignGlobal('HTMLElement', Element);
  assignGlobal('HTMLIFrameElement', HTMLIFrameElement);
  assignGlobal('HTMLInputElement', HTMLInputElement);
  assignGlobal('HTMLTextAreaElement', HTMLTextAreaElement);
  assignGlobal('HTMLSelectElement', HTMLSelectElement);
  assignGlobal('HTMLDialogElement', HTMLDialogElement);
  assignGlobal('SVGElement', SVGElement);
  assignGlobal('ResizeObserver', class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  });

  const root = doc.createElement('div');
  root.id = 'app';
  doc.body.appendChild(root);

  return {
    root,
    window: win,
    document: doc,
    DomEvent,
    restore() {
      for (const id of timers) clearTimeout(id);
      timers.clear();
      for (const id of intervals) clearInterval(id);
      intervals.clear();
      for (const [k, desc] of saved.entries()) {
        if (desc) Object.defineProperty(globalThis, k, desc);
        else delete globalThis[k];
      }
    },
  };
}

test('Chapter rerun client contract: rerunBranch HTTP/SSE request, headers, errors & reducer', async () => {
  const requests = [];
  const fakeFetch = async (url, opts) => {
    requests.push({ url, opts });
    if (url.includes('missing-branch')) {
      return {
        ok: false,
        status: 404,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () => ({ error: { code: 'branch_not_found', message: '目标轮次中未找到子智能体分支' } }),
      };
    }
    if (url.includes('busy-session')) {
      return {
        ok: false,
        status: 409,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () => ({ error: { code: 'session_busy', message: '当前会话已有运行中的轮次' } }),
      };
    }
    return {
      ok: true,
      status: 200,
      headers: new Headers({ 'content-type': 'text/event-stream' }),
      text: async () =>
        'id: 10\nevent: collab_branch_started\ndata: {"seq":10,"turn_id":"t1","branch_id":"ch-02-val","collab_branch_id":"ch-02-val","branch":{"collab_branch_id":"ch-02-val","status":"running","current_action":"正在重新执行本章节…"}}\n\n' +
        'id: 11\nevent: collab_branch_progress\ndata: {"seq":11,"turn_id":"t1","branch_id":"ch-02-val","current_action":"正在执行 财务报表 · 300750.SZ","step_count":2}\n\n' +
        'id: 12\nevent: collab_branch_completed\ndata: {"seq":12,"turn_id":"t1","branch_id":"ch-02-val","branch":{"collab_branch_id":"ch-02-val","status":"completed","summary_excerpt":"重跑后毛利率28.4%","rerun_count":1}}\n\n' +
        'id: 13\nevent: collab_synthesis\ndata: {"seq":13,"turn_id":"t1","stage":"synthesis","status":"running","reset_answer":true}\n\n' +
        'id: 14\nevent: delta\ndata: {"seq":14,"turn_id":"t1","text":"# 刷新终稿\\n更新28.4%"}\n\n' +
        'id: 15\nevent: done\ndata: {"seq":15,"turn_id":"t1","status":"completed","text":"# 刷新终稿\\n更新28.4%"}\n\n',
    };
  };

  await assert.rejects(() => rerunBranch('', 'ch-02-val', { fetcher: fakeFetch }), /会话 ID/);
  await assert.rejects(() => rerunBranch('s1', '', { fetcher: fakeFetch }), /分支 ID/);

  await assert.rejects(
    () => rerunBranch('s1', 'missing-branch', { fetcher: fakeFetch }),
    (err) => err.status === 404 && /未找到子智能体分支/.test(err.message),
  );
  await assert.rejects(
    () => rerunBranch('busy-session', 'ch-02-val', { fetcher: fakeFetch }),
    (err) => err.status === 409 && /运行中/.test(err.message),
  );

  const m3 = createFingptM3Client('/api/research/fingpt-harness', fakeFetch);
  assert.equal(typeof m3.rerunBranch, 'function');

  let liveDetail = {
    id: 's1',
    status: 'completed',
    last_event_seq: 5,
    turns: [
      {
        turn_id: 't1',
        turn_kind: 'collaboration',
        status: 'completed',
        collaboration_meta: {
          enabled: true,
          dispatch_mode: 'outline_parallel',
          stage: 'completed',
          branches: [
            { collab_branch_id: 'ch-01-facts', task_title: '01 事实层', status: 'completed', summary_excerpt: '保留兄弟结论' },
            { collab_branch_id: 'ch-02-val', task_title: '02 估值层', status: 'completed', summary_excerpt: '旧估值结论' },
          ],
        },
      },
    ],
    messages: [
      { id: 'u1', turn_id: 't1', role: 'user', text: '分析宁德时代' },
      { id: 'a1', turn_id: 't1', role: 'assistant', text: '# 旧终稿' },
    ],
    steps: [],
    timeline: [],
    sources: [],
    workspace_files: [],
    plan: [],
  };

  const seenEvents = [];
  const res = await m3.rerunBranch('s1', 'ch-02-val', {
    turnId: 't1',
    instruction: '补充毛利率对比',
    refreshSynthesis: true,
    onEvent: (eventType, payload, seq) => {
      seenEvents.push(eventType);
      liveDetail = applyHarnessEvent(liveDetail, eventType, payload);
      if (seq === 13) {
        assert.equal(liveDetail.messages[1].text, '');
        assert.equal(liveDetail.messages[1].streaming, true);
      }
    },
  });

  assert.equal(res.status, 'completed');
  assert.deepEqual(seenEvents, [
    'collab_branch_started',
    'collab_branch_progress',
    'collab_branch_completed',
    'collab_synthesis',
    'delta',
    'done',
  ]);

  const lastReq = requests.at(-1);
  assert.equal(lastReq.url, '/api/research/fingpt-harness/sessions/s1/branches/ch-02-val/rerun');
  assert.equal(lastReq.opts.method, 'POST');
  assert.equal(lastReq.opts.headers['X-Research-User-Action'], '?1');
  assert.deepEqual(JSON.parse(lastReq.opts.body), {
    turn_id: 't1',
    instruction: '补充毛利率对比',
    refresh_synthesis: true,
  });

  const projected = projectHarnessSession(liveDetail);
  const branches = projected.turns[0].turnMeta.collaborationMeta.branches;
  assert.equal(branches[0].summaryExcerpt, '保留兄弟结论');
  assert.equal(branches[1].summaryExcerpt, '重跑后毛利率28.4%');
  assert.equal(branches[1].rerunCount, 1);
  assert.equal(liveDetail.messages[1].text, '# 刷新终稿\n更新28.4%');
  assert.equal(liveDetail.messages[1].streaming, false);
});

test('Chapter rerun UI source contracts hold without shell-dist', () => {
  const panelDir = path.join(ROOT, 'app/research_web/ui_frontend/src/fingpt/panel');
  const panelSubFiles = fs.existsSync(panelDir)
    ? fs
        .readdirSync(panelDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => fs.readFileSync(path.join(panelDir, f), 'utf8'))
    : [];
  const panelSrc = [
    fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/FinGPTResearchPanel.tsx'), 'utf8'),
    ...panelSubFiles,
  ].join('\n');
  const terminalSrc = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/FinGPTTerminal.tsx'),
    'utf8',
  );
  const cssSrc = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css'),
    'utf8',
  );
  assert.match(panelSrc, /data-subagent-rerun=/);
  assert.match(panelSrc, /data-subagent-detail-rerun=/);
  assert.match(panelSrc, /data-subagent-rerun-bar=/);
  assert.match(panelSrc, /data-subagent-rerun-submit=/);
  assert.match(panelSrc, /\(rerunEditor\.turnId\s*\|\|\s*''\)\s*!==\s*\(turnId\s*\|\|\s*''\)/);
  assert.match(terminalSrc, /submitRerunBranch/);
  assert.match(terminalSrc, /setProblem/);
  assert.match(cssSrc, /\.fg-subagent-rerun-btn/);
  assert.match(cssSrc, /@media\s*\(hover:\s*none\)/);
});

test('Chapter rerun UI: Activity row hover trigger, detail header trigger, disabled while running & click submission', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in clean-checkout pre-build lane');
    return;
  }
  const env = createDomEnv();
  t.after(() => env.restore());

  const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?chapter_rerun=${Date.now()}`);
  const rawSession = {
    id: 's-rerun-ui',
    session_id: 's-rerun-ui',
    title: '单章重跑 UI 验收',
    session_family: 'external_harness',
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    mode: 'agent',
    deep_research: true,
    status: 'completed',
    can_cancel: false,
    messages: [
      { id: 'u-1', turn_id: 'turn-r1', role: 'user', text: '研究宁德时代' },
      { id: 'a-1', turn_id: 'turn-r1', role: 'assistant', text: '# 初始报告正文' },
    ],
    turns: [
      {
        turn_id: 'turn-r1',
        turn_kind: 'collaboration',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        mode: 'agent',
        deep_research: true,
        status: 'completed',
        duration_ms: 42000,
        collaboration_meta: {
          enabled: true,
          dispatch_mode: 'outline_parallel',
          stage: 'completed',
          branches: [
            {
              subagent_id: 'sa-01',
              collab_branch_id: 'ch-01-facts',
              agent_label: '01 事实核查',
              task_title: '01 事实核查',
              harness_id: 'builtin-codex',
              harness_name: 'Codex',
              model_id: 'gpt-5.4',
              status: 'completed',
              elapsed_ms: 14000,
              step_count: 2,
              summary_excerpt: '事实核查完成',
              artifact_paths: ['artifacts/subagents/ch-01-facts/summary.md'],
            },
            {
              subagent_id: 'sa-02',
              collab_branch_id: 'ch-02-valuation',
              agent_label: '02 估值对比',
              task_title: '02 估值对比',
              harness_id: 'builtin-codex',
              harness_name: 'Codex',
              model_id: 'gpt-5.4',
              status: 'failed',
              elapsed_ms: 9000,
              step_count: 1,
              error: '上次取数超时',
              artifact_paths: [],
            },
          ],
        },
      },
    ],
    steps: [
      {
        id: 'st-1',
        turn_id: 'turn-r1',
        kind: 'tool_call',
        tool_name: 'get_stock_quote',
        title: 'get_stock_quote · 300750.SZ',
        status: 'completed',
        collab_branch_id: 'ch-01-facts',
        agent_label: '01 事实核查',
      },
    ],
    timeline: [],
    sources: [],
    workspace_files: [],
    input_files: [],
    artifact_files: [],
  };

  const catalog = {
    harnesses: {
      allowed: true,
      access_allowed: true,
      loaded: true,
      items: [
        {
          id: 'builtin-codex',
          name: 'Codex',
          status: 'ready',
          available: true,
          enabled: true,
          fingpt_supported: true,
          default_model: 'gpt-5.4',
          models: ['gpt-5.4'],
        },
      ],
    },
    harnessSessions: [rawSession],
    sessions: [],
    tools: [],
    capabilities: [],
    modelProfiles: [],
    models: [],
    runtime: { connected: true, credential_configured: true },
  };

  const route = { page: 'fingpt', terminal: true, sessionId: 's-rerun-ui' };
  const rerunCalls = [];
  const wb = shell.createWorkbench(env.root);
  t.after(() => { wb?.unmount?.(); wb?.destroy?.(); });

  const paintWithRunning = (isRunning) => {
    const curDetail = {
      ...rawSession,
      status: isRunning ? 'running' : 'completed',
      can_cancel: Boolean(isRunning),
    };
    const state = {
      route,
      detail: curDetail,
      draft: '',
      busy: false,
      running: Boolean(isRunning),
      researchMode: 'agent',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      selectedReasoningEffort: '',
      toolIds: [],
      methodIds: [],
    };
    const term = terminalModel({
      api: {},
      controller: { state, setDraft() {}, cancel: async () => {}, setModel() {} },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
      openReferences: () => {},
    });
    term.skills = async () => [];
    term.methods = async () => [];
    term.reopen = async () => {};
    term.m3 = {
      rerunBranch: async (branchId, payload) => {
        rerunCalls.push({ branchId, payload });
        return { lastSeq: 20, status: 'completed' };
      },
    };
    const ws = fingptWorkspaceModel({ state, route, detail: curDetail, catalog, terminal: term });
    ws.researchSpaceOpen = true;
    wb.paint({
      className: 'app-shell context-open',
      topbar: topbarModel({ route, contextOpen: true }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: ws,
    });
  };

  // 1. Idle state: Activity tab row renders enabled 重跑本章 button
  paintWithRunning(false);
  await flush(80);

  const activityTab = env.root.querySelector('[role="tab"][data-tab="activity"]') ||
    Array.from(env.root.querySelectorAll('[role="tab"]')).find((el) => /活动/.test(el.textContent || ''));
  assert.ok(activityTab, 'Activity tab exists');
  activityTab.click();
  await flush(40);

  const rowRerunBtn = env.root.querySelector('[data-subagent-rerun="ch-02-valuation"]');
  assert.ok(rowRerunBtn, 'Activity subagent row renders frameless 重跑本章 trigger');
  assert.equal(rowRerunBtn.disabled, false, 'Row trigger is enabled when session is idle');
  assert.match(rowRerunBtn.getAttribute('aria-label') || '', /重跑本章/);
  assert.match(rowRerunBtn.getAttribute('data-tooltip') || '', /重跑本章/);

  // 2. Clicking row 重跑本章 opens inline bar WITHOUT opening subagent detail view
  rowRerunBtn.click();
  await flush(40);
  assert.equal(env.root.querySelector('[data-subagent-detail="true"]'), null, 'Clicking 重跑本章 must not drill into detail view');
  const inlineBar = env.root.querySelector('[data-subagent-rerun-bar="ch-02-valuation"]');
  assert.ok(inlineBar, 'Inline instruction bar opens below row');

  const submitBtn = env.root.querySelector('[data-subagent-rerun-submit="ch-02-valuation"]');
  assert.ok(submitBtn, 'Inline submit button renders');
  submitBtn.click();
  await flush(60);

  assert.equal(rerunCalls.length, 1, 'Submitting row rerun invokes m3.rerunBranch once');
  assert.equal(rerunCalls[0].branchId, 'ch-02-valuation');
  assert.equal(rerunCalls[0].payload.turnId, 'turn-r1');
  assert.equal(rerunCalls[0].payload.refreshSynthesis, true);

  // 3. Clicking subagent row opens detail view with header 重跑本章 button
  const subRow = env.root.querySelector('[data-subagent-row="ch-02-valuation"]');
  assert.ok(subRow, 'Subagent row button remains clickable');
  subRow.click();
  await flush(40);

  const detailView = env.root.querySelector('[data-subagent-detail="true"]');
  assert.ok(detailView, 'Subagent detail view opens cleanly');
  const detailRerunBtn = detailView.querySelector('[data-subagent-detail-rerun="ch-02-valuation"]');
  assert.ok(detailRerunBtn, 'Subagent detail header renders 重跑本章 button');
  assert.equal(detailRerunBtn.disabled, false);

  detailRerunBtn.click();
  await flush(40);
  const detailSubmitBtn = detailView.querySelector('[data-subagent-rerun-submit="ch-02-valuation"]');
  assert.ok(detailSubmitBtn, 'Detail inline rerun bar opens');
  detailSubmitBtn.click();
  await flush(60);

  assert.equal(rerunCalls.length, 2, 'Detail header trigger invokes m3.rerunBranch');
  assert.equal(rerunCalls[1].branchId, 'ch-02-valuation');
  assert.equal(rerunCalls[1].payload.turnId, 'turn-r1');
  assert.equal(rerunCalls[1].payload.refreshSynthesis, true);

  // 4. Running state: both detail header and row triggers are disabled
  paintWithRunning(true);
  await flush(60);
  const disabledDetailBtn = env.root.querySelector('[data-subagent-detail-rerun="ch-02-valuation"]');
  assert.ok(disabledDetailBtn, 'Detail rerun button remains mounted while running');
  assert.equal(disabledDetailBtn.disabled, true, 'Detail rerun button is disabled while session is running');

  env.root.querySelector('[data-subagent-back="true"]').click();
  await flush(40);
  const disabledRowBtn = env.root.querySelector('[data-subagent-rerun="ch-02-valuation"]');
  assert.ok(disabledRowBtn, 'Row rerun button remains mounted while running');
  assert.equal(disabledRowBtn.disabled, true, 'Row rerun button is disabled while session is running');
});

test('Chapter rerun UI regressions: multi-turn same branchId scopes inline bar to clicked turn & failed rerun surfaces error', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in clean-checkout pre-build lane');
    return;
  }
  const env = createDomEnv();
  t.after(() => env.restore());

  const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?chapter_rerun_reg=${Date.now()}`);
  const rawSession = {
    id: 's-rerun-multi',
    session_id: 's-rerun-multi',
    title: '多轮同名分支与失败提示回归',
    session_family: 'external_harness',
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    mode: 'agent',
    deep_research: true,
    status: 'completed',
    can_cancel: false,
    messages: [
      { id: 'u-1', turn_id: 'turn-1', role: 'user', text: '第一轮' },
      { id: 'a-1', turn_id: 'turn-1', role: 'assistant', text: '# 第一轮报告' },
      { id: 'u-2', turn_id: 'turn-2', role: 'user', text: '第二轮' },
      { id: 'a-2', turn_id: 'turn-2', role: 'assistant', text: '# 第二轮报告' },
    ],
    turns: [
      {
        turn_id: 'turn-1',
        turn_kind: 'collaboration',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        mode: 'agent',
        deep_research: true,
        status: 'completed',
        collaboration_meta: {
          enabled: true,
          dispatch_mode: 'outline_parallel',
          stage: 'completed',
          branches: [
            { collab_branch_id: 'ch-01-shared', task_title: '01 第一轮章', harness_id: 'builtin-codex', status: 'completed' },
          ],
        },
      },
      {
        turn_id: 'turn-2',
        turn_kind: 'collaboration',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        mode: 'agent',
        deep_research: true,
        status: 'completed',
        collaboration_meta: {
          enabled: true,
          dispatch_mode: 'outline_parallel',
          stage: 'completed',
          branches: [
            { collab_branch_id: 'ch-01-shared', task_title: '01 第二轮章', harness_id: 'builtin-codex', status: 'completed' },
          ],
        },
      },
    ],
    steps: [],
    timeline: [],
    sources: [],
    workspace_files: [],
    input_files: [],
    artifact_files: [],
  };

  const catalog = {
    harnesses: {
      allowed: true,
      access_allowed: true,
      loaded: true,
      items: [{ id: 'builtin-codex', name: 'Codex', status: 'ready', available: true, enabled: true, fingpt_supported: true, default_model: 'gpt-5.4', models: ['gpt-5.4'] }],
    },
    harnessSessions: [rawSession],
    sessions: [],
    tools: [],
    capabilities: [],
    modelProfiles: [],
    models: [],
    runtime: { connected: true, credential_configured: true },
  };
  const route = { page: 'fingpt', terminal: true, sessionId: 's-rerun-multi' };
  const state = {
    route,
    detail: rawSession,
    draft: '',
    busy: false,
    running: false,
    researchMode: 'agent',
    researchAsOf: '',
    selectedHarnessId: 'builtin-codex',
    selectedHarnessModel: 'gpt-5.4',
    selectedReasoningEffort: '',
    toolIds: [],
    methodIds: [],
  };
  const term = terminalModel({
    api: {},
    controller: { state, setDraft() {}, cancel: async () => {}, setModel() {} },
    catalog,
    safeLog() {},
    answerFeedback: new Map(),
    openReferences: () => {},
  });
  term.skills = async () => [];
  term.methods = async () => [];
  term.reopen = async () => {};
  term.m3 = {
    rerunBranch: async (_branchId, payload) => {
      payload?.onEvent?.('collab_branch_failed', { turn_id: payload.turnId, error: '数据源限流失败' }, 31);
      return { lastSeq: 31, status: 'failed' };
    },
  };

  const wb = shell.createWorkbench(env.root);
  t.after(() => { wb?.unmount?.(); wb?.destroy?.(); });
  const ws = fingptWorkspaceModel({ state, route, detail: rawSession, catalog, terminal: term });
  ws.researchSpaceOpen = true;
  wb.paint({
    className: 'app-shell context-open',
    topbar: topbarModel({ route, contextOpen: true }),
    rail: primaryRailModel({ route }),
    page: '',
    context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
    fingpt: ws,
  });
  await flush(80);

  const activityTab = env.root.querySelector('[role="tab"][data-tab="activity"]') ||
    Array.from(env.root.querySelectorAll('[role="tab"]')).find((el) => /活动/.test(el.textContent || ''));
  activityTab.click();
  await flush(40);

  // Clicking 重跑本章 on turn-2 only opens 1 inline bar (not under turn-1)
  const turn2Round = env.root.querySelector('[data-turn-id="turn-2"]');
  assert.ok(turn2Round, 'Turn 2 activity section exists');
  const turn2Trigger = turn2Round.querySelector('[data-subagent-rerun="ch-01-shared"]');
  assert.ok(turn2Trigger, 'Turn 2 rerun trigger exists');
  turn2Trigger.click();
  await flush(40);

  const openBars = env.root.querySelectorAll('[data-subagent-rerun-bar="ch-01-shared"]');
  assert.equal(openBars.length, 1, 'Inline rerun bar must open only for the clicked turn, not duplicate across turns');
  assert.ok(turn2Round.querySelector('[data-subagent-rerun-bar="ch-01-shared"]'), 'Inline rerun bar is scoped inside turn-2');

  // Submitting a failed rerun surfaces the failure message (never a silent success)
  turn2Round.querySelector('[data-subagent-rerun-submit="ch-01-shared"]').click();
  await flush(80);
  assert.match(env.root.textContent || '', /数据源限流失败/, 'Failed rerun surfaces failure text in terminal UI');
});
