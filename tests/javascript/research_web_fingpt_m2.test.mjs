import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');

import {
  createFingptM2Client,
  deduplicateWebSources,
  encodeRelPath,
  projectHarnessSession,
} from '../../app/research_web/ui/fingpt-harness-client.mjs';
import { terminalModel } from '../../app/research_web/ui/fingpt-terminal.mjs';
import { fingptWorkspaceModel, primaryRailModel, topbarModel } from '../../app/research_web/ui/shell-bridge.mjs';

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
    const id = setTimeout(() => {
      timers.delete(id);
      fn();
    }, ms);
    timers.add(id);
    return id;
  };
  const trackClearTimeout = (id) => {
    timers.delete(id);
    clearTimeout(id);
  };
  const win = {
    document: doc,
    location: { hash: '#/fingpt?view=ask', search: '', origin: 'http://127.0.0.1:18088' },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() { return true; },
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
    localStorageStore: store,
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

const flush = (ms = 60) => new Promise((r) => setTimeout(r, ms));

test('M2 client helpers encode rel_path safely and call all locked #105 endpoints', async () => {
  assert.equal(encodeRelPath('uploads/2026 Q4/白酒 财报.xlsx'), 'uploads/2026%20Q4/%E7%99%BD%E9%85%92%20%E8%B4%A2%E6%8A%A5.xlsx');

  const calls = [];
  const fakeFetch = async (url, init = {}) => {
    calls.push({ url, method: init.method || 'GET', body: init.body });
    const okJson = (data) => ({ ok: true, status: 200, async json() { return data; } });
    if (url.includes('/inputs/')) {
      return okJson({
        item: { path: 'uploads/a.pdf', name: 'a.pdf', category: 'uploads', included_in_turn: false },
        removed: 'uploads/a.pdf',
        input_files: init.method === 'DELETE' ? [] : [{ path: 'uploads/a.pdf', name: 'a.pdf', category: 'uploads', included_in_turn: false }],
      });
    }
    if (url.includes('/uploads')) {
      return okJson({
        uploaded: [{ path: 'uploads/a.pdf', name: 'a.pdf', category: 'uploads', size_bytes: 1024, included_in_turn: true }],
        input_files: [{ path: 'uploads/a.pdf', name: 'a.pdf', category: 'uploads', size_bytes: 1024, included_in_turn: true }],
      });
    }
    if (url.includes('/library/knowledge')) {
      return okJson({ items: [{ source_type: 'knowledge', source_id: 'kb-1', title: '白酒渠道调研', kb_name: '消费研究', version: 'v2', available: true }] });
    }
    if (url.includes('/library/reports')) {
      return okJson({ items: [{ source_type: 'report', source_id: 'rep-1', title: '贵州茅台深度', period_label: '2026Q3', format: 'md', available: true }] });
    }
    if (url.includes('/references')) {
      return okJson({
        item: { path: 'references/kb-1.md', name: 'kb-1.md', category: 'references', source_type: 'knowledge', included_in_turn: true },
        input_files: [{ path: 'references/kb-1.md', name: 'kb-1.md', category: 'references', source_type: 'knowledge', included_in_turn: true }],
      });
    }
    if (url.includes('/preview')) {
      return okJson({
        path: 'artifacts/model.xlsx', name: 'model.xlsx', kind: 'table', mime_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        columns: ['年份', '营收'], rows: [['2025', '1740']], total_rows: 250, truncated: true,
        sheet_names: ['利润表', '估值'], active_sheet: '估值',
        preview_url: '/files/model.xlsx', download_url: '/files/model.xlsx',
      });
    }
    if (url.includes('/notes/excerpt') || url.endsWith('/notes')) {
      return okJson({
        user_notes: { content: '## 摘录\n核心观点', inject_to_context: true, updated_at: 1700000000 },
        ai_notes: [{ id: 'ai-1', turn_id: 't1', title: '拆解笔记', content: '结论要点', harness_name: 'Codex' }],
      });
    }
    if (url.includes('/folders')) {
      return okJson({
        item: { id: 'fld-1', name: '白酒深度', session_count: 1 },
        deleted: 'fld-1',
        unbound_session_ids: ['ext-1'],
        items: init.method === 'DELETE' ? [] : [{ id: 'fld-1', name: '白酒深度', session_count: 1 }],
      });
    }
    if (url.includes('/organization')) {
      return okJson({ session_id: 'ext-1', title: '茅台估值', organization: { pinned: true, archived: false, folder_id: 'fld-1' } });
    }
    if (url.includes('/sessions/search')) {
      return okJson({
        total: 1,
        items: [{
          id: 'ext-1', title: '茅台估值', session_family: 'external_harness', harness_id: 'builtin-codex',
          harness_name: 'Codex', model: 'gpt-5.4', mode: 'deep', status: 'completed',
          pinned: true, archived: false, folder_id: 'fld-1', updated_at: 1700000000,
          snippet: '600519.SH PE TTM 处于 20 倍附近', match_fields: ['messages', 'sources'],
        }],
      });
    }
    return okJson({});
  };

  const client = createFingptM2Client('/api/research/fingpt-harness', fakeFetch);
  const up = await client.uploadFiles('ext-1', [new Blob(['hi'])]);
  assert.equal(up.inputFiles[0].includedInTurn, true);

  const toggled = await client.toggleInputInclusion('ext-1', 'uploads/a.pdf', false);
  assert.equal(toggled.inputFiles[0].includedInTurn, false);
  const removed = await client.deleteInputFile('ext-1', 'uploads/a.pdf');
  assert.equal(removed.inputFiles.length, 0);

  const kbs = await client.searchKnowledge('白酒');
  assert.equal(kbs[0].kbName, '消费研究');
  const reps = await client.searchReports('茅台');
  assert.equal(reps[0].periodLabel, '2026Q3');
  const ref = await client.addReference('ext-1', { sourceType: 'knowledge', sourceId: 'kb-1', title: '白酒渠道调研' });
  assert.equal(ref.inputFiles[0].sourceType, 'knowledge');

  const preview = await client.previewFile('ext-1', 'artifacts/model.xlsx', { sheet: '估值', maxRows: 200 });
  assert.equal(preview.kind, 'table');
  assert.equal(preview.activeSheet, '估值');
  assert.equal(preview.truncated, true);

  const notes = await client.saveNotes('ext-1', { content: '测试', injectToContext: true });
  assert.equal(notes.userNotes.injectToContext, true);
  const excerpted = await client.excerptToNotes('ext-1', { text: '核心观点', sourceLabel: 'S1' });
  assert.match(excerpted.userNotes.content, /核心观点/);
  assert.equal(client.notesExportUrl('ext-1', 'docx'), '/api/research/fingpt-harness/sessions/ext-1/notes/export?format=docx');

  const createdFld = await client.createFolder('白酒深度');
  assert.equal(createdFld.items[0].name, '白酒深度');
  await client.renameFolder('fld-1', '白酒专题');
  const delFld = await client.deleteFolder('fld-1');
  assert.deepEqual(delFld.unboundSessionIds, ['ext-1']);

  const org = await client.updateOrganization('ext-1', { pinned: true, folderId: 'fld-1' });
  assert.equal(org.organization.pinned, true);

  const searched = await client.searchSessions({ q: '600519', status: 'active', mode: 'deep' });
  assert.equal(searched.total, 1);
  assert.deepEqual(searched.items[0].matchFields, ['messages', 'sources']);
  assert.ok(calls.length >= 13);
});

test('projectHarnessSession projects M2 input_files, artifact_files, dual notes, organization and quality_summary', () => {
  const proj = projectHarnessSession({
    id: 'ext-m2',
    session_family: 'external_harness',
    harness_id: 'builtin-codex',
    harness_name: 'Codex',
    model: 'gpt-5.4',
    mode: 'deep',
    status: 'completed',
    sources: [
      { id: 'S1', title: '茅台行情', source_kind: 'datahub', provider: 'wind' },
      { id: 'S2', title: '海外烈酒对比', source_kind: 'web', url: 'https://example.com/a', accessed_at: '2026-12-24' },
    ],
    input_files: [
      { path: 'uploads/brief.pdf', name: 'brief.pdf', category: 'uploads', size_bytes: 2048, included_in_turn: true, source_type: 'upload' },
    ],
    artifact_files: [
      { path: 'artifacts/dcf.xlsx', name: 'dcf.xlsx', category: 'artifacts', size_bytes: 4096, download_url: '/dl/dcf.xlsx' },
    ],
    user_notes: { content: '重点核对现金流', inject_to_context: true, updated_at: 1700000000 },
    ai_notes: [{ id: 'n1', title: '财务拆解', content: '毛利率稳定 91%', harness_name: 'Codex' }],
    organization: { pinned: true, archived: false, folder_id: 'fld-1' },
    quality_summary: { source_count: 2, datahub_count: 1, web_count: 1, document_count: 0, gaps: ['缺少 2026Q4 预收款明细'] },
    messages: [{ id: 'u1', role: 'user', text: '分析茅台', turn_id: 't1' }, { id: 'a1', role: 'assistant', text: '结论 [S1]', turn_id: 't1' }],
  });

  assert.equal(proj.inputFiles.length, 1);
  assert.equal(proj.inputFiles[0].includedInTurn, true);
  assert.equal(proj.artifactFiles.length, 1);
  assert.equal(proj.userNotes.content, '重点核对现金流');
  assert.equal(proj.aiNotes[0].title, '财务拆解');
  assert.equal(proj.organization.pinned, true);
  assert.deepEqual(proj.qualitySummary.gaps, ['缺少 2026Q4 预收款明细']);
});

test('FinGPTTerminal M2 UI: 4-tab panel, fullscreen preview, dual notes autosave/excerpt, 3-tab material modal, drag/paste & enhanced history', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = await createDomEnv();
  try {
    const shell = await import('../../app/research_web/ui/shell-dist/shell.js');
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = shell.createWorkbench(container);

    const m2Calls = [];
    const mockM2 = {
      uploadFiles: async (files) => {
        m2Calls.push(['uploadFiles', files.map((f) => f.name)]);
        return { uploaded: [], inputFiles: [] };
      },
      toggleInputInclusion: async (relPath, included) => {
        m2Calls.push(['toggleInputInclusion', relPath, included]);
        return { item: null, inputFiles: [] };
      },
      deleteInputFile: async (relPath) => {
        m2Calls.push(['deleteInputFile', relPath]);
        return { removed: relPath, inputFiles: [] };
      },
      searchKnowledge: async (q) => {
        m2Calls.push(['searchKnowledge', q]);
        return [{ sourceType: 'knowledge', sourceId: 'kb-1', title: '白酒渠道调研纪要', kbName: '消费研究', version: 'v1', excerpt: '经销商库存健康', format: 'md', available: true }];
      },
      searchReports: async (q) => {
        m2Calls.push(['searchReports', q]);
        return [{ sourceType: 'report', sourceId: 'rep-1', title: '贵州茅台深度报告', periodLabel: '2026Q3', format: 'pdf', excerpt: '高端白酒护城河', available: true }];
      },
      addReference: async (payload) => {
        m2Calls.push(['addReference', payload]);
        return { item: null, inputFiles: [] };
      },
      previewFile: async (relPath, opts) => {
        m2Calls.push(['previewFile', relPath, opts?.sheet || '']);
        return {
          path: relPath,
          name: 'dcf_model.xlsx',
          kind: 'table',
          mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          sizeBytes: 12000,
          previewUrl: '/preview/dcf_model.xlsx',
          downloadUrl: '/dl/dcf_model.xlsx',
          columns: ['指标', '2026E'],
          rows: [['EPS', '78.5'], ['PE', '20.1']],
          totalRows: 240,
          truncated: true,
          sheetNames: ['利润表', '估值表'],
          activeSheet: opts?.sheet || '利润表',
        };
      },
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async (payload) => {
        m2Calls.push(['saveNotes', payload]);
        return { userNotes: { content: payload.content ?? '', injectToContext: payload.injectToContext ?? true, updatedAt: Date.now() }, aiNotes: [] };
      },
      excerptToNotes: async (payload) => {
        m2Calls.push(['excerptToNotes', payload]);
        return { userNotes: { content: payload.text, injectToContext: true, updatedAt: Date.now() }, aiNotes: [] };
      },
      notesExportUrl: (fmt) => `/api/research/fingpt-harness/sessions/ext-m2/notes/export?format=${fmt}`,
      listFolders: async () => {
        m2Calls.push(['listFolders']);
        return [{ id: 'fld-1', name: '白酒专题', sessionCount: 1 }];
      },
      createFolder: async (name) => {
        m2Calls.push(['createFolder', name]);
        return { item: { id: 'fld-2', name }, items: [{ id: 'fld-1', name: '白酒专题' }, { id: 'fld-2', name }] };
      },
      renameFolder: async (id, name) => {
        m2Calls.push(['renameFolder', id, name]);
        return { item: { id, name }, items: [{ id, name }] };
      },
      deleteFolder: async (id) => {
        m2Calls.push(['deleteFolder', id]);
        return { deleted: id, unboundSessionIds: ['ext-m2'], items: [] };
      },
      updateOrganization: async (sid, payload) => {
        m2Calls.push(['updateOrganization', sid, payload]);
        return { sessionId: sid, title: '茅台估值', organization: { pinned: Boolean(payload.pinned), archived: Boolean(payload.archived), folderId: payload.folderId ?? null } };
      },
      searchSessions: async (opts) => {
        m2Calls.push(['searchSessions', opts]);
        return {
          total: 1,
          items: [{
            id: 'ext-m2', title: '贵州茅台深度研究', href: '#/fingpt?session=ext-m2',
            running: false, mode: 'deep', time: Math.floor(Date.now() / 1000),
            model: 'Codex · gpt-5.4', sessionFamily: 'external_harness', status: 'completed',
            pinned: true, archived: false, folderId: 'fld-1',
            snippet: '匹配 600519.SH 现金流表现稳健', matchFields: ['messages', 'notes'],
          }],
        };
      },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 'ext-m2' };
    const detail = {
      id: 'ext-m2',
      title: '贵州茅台深度研究',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'gpt-5.4',
      mode: 'deep',
      status: 'completed',
      plan: [{ id: 'p1', title: '核对 600519.SH 现金流', status: 'completed', turn_id: 't1' }],
      steps: [{ id: 'st1', kind: 'tool_call', tool_name: 'get_stock_financials', title: '读取财报', status: 'completed', duration_ms: 420, turn_id: 't1' }],
      sources: [
        { id: 'S1', title: '茅台财报快照', source_kind: 'datahub', provider: 'wind', turn_id: 't1' },
        { id: 'S2', title: '海外酒企对比', source_kind: 'web', url: 'https://example.com/spirits', accessed_at: '2026-12-24 16:00', turn_id: 't1' },
        { id: 'S3', title: '渠道纪要.pdf', source_kind: 'document', turn_id: 't1' },
      ],
      input_files: [
        { path: 'uploads/brief.pdf', name: 'brief.pdf', category: 'uploads', size_bytes: 2048, included_in_turn: true, source_type: 'upload', preview_url: '/p/brief.pdf', download_url: '/d/brief.pdf' },
      ],
      artifact_files: [
        { path: 'artifacts/dcf_model.xlsx', name: 'dcf_model.xlsx', category: 'artifacts', size_bytes: 12000, preview_url: '/p/dcf.xlsx', download_url: '/d/dcf.xlsx' },
      ],
      workspace_files: [
        { path: 'uploads/brief.pdf', name: 'brief.pdf', category: 'uploads', size_bytes: 2048, included_in_turn: true },
        { path: 'artifacts/dcf_model.xlsx', name: 'dcf_model.xlsx', category: 'artifacts', size_bytes: 12000, download_url: '/d/dcf.xlsx' },
      ],
      user_notes: { content: '初始研究笔记', inject_to_context: true, updated_at: 1700000000 },
      ai_notes: [{ id: 'ai-1', turn_id: 't1', title: '盈利质量笔记', content: '经营现金流净额持续大于净利润', harness_name: 'Codex' }],
      organization: { pinned: true, archived: false, folder_id: 'fld-1' },
      quality_summary: { source_count: 3, datahub_count: 1, web_count: 1, document_count: 1, gaps: ['缺少 2026Q4 经销商打款数据'] },
      turns: [{ turn_id: 't1', harness_id: 'builtin-codex', harness_name: 'Codex', model: 'gpt-5.4', transport_used: 'acp', duration_ms: 5200, token_usage: { input_tokens: 900, output_tokens: 320 } }],
      messages: [
        { id: 'u1', role: 'user', text: '分析贵州茅台估值与现金流', turn_id: 't1' },
        { id: 'a1', role: 'assistant', text: '贵州茅台现金流稳健 [S1]，对比海外 [S2]。', turn_id: 't1' },
      ],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        items: [{ id: 'builtin-codex', name: 'Codex', available: true, status: 'ready', default_model: 'gpt-5.4', models: ['gpt-5.4'] }],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.4' },
      },
      harnessSessions: [detail],
      sessions: [],
      capabilities: [],
      tools: [],
      runtime: { connected: true },
    };

    const state = {
      route,
      detail,
      draft: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      researchMode: 'deep',
      toolIds: [],
      methodIds: [],
      expectedFormats: null,
    };

    const terminal = terminalModel({
      api: {},
      controller: { state, setDraft() {}, cancel: async () => {} },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
    });
    terminal.m2 = mockM2;
    terminal.upload = async (files) => { await mockM2.uploadFiles(files); };
    terminal.skills = async () => [];

    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog, terminal }),
    });
    await flush(100);

    // 1. 4-Tab Right Panel renders with symmetric 2-char labels (来源/活动/文件/笔记), quality strip + source filter pills + excerpt button
    const desk = container.querySelector('.fg-desk');
    assert.ok(desk, 'Right panel auto-opens when sources/files/notes exist');
    const tabBtns = Array.from(desk.querySelectorAll('[role="tab"]'), (b) => b.getAttribute('data-panel-tab'));
    assert.deepEqual(tabBtns, ['sources', 'activity', 'files', 'notes']);
    const tabLabels = Array.from(desk.querySelectorAll('[role="tab"]'), (b) => b.querySelector('span')?.textContent);
    assert.deepEqual(tabLabels, ['来源', '活动', '文件', '笔记']);
    assert.match(desk.querySelector('.fg-quality-strip').textContent, /缺少 2026Q4 经销商打款数据/);

    // Filter to DataHub only
    desk.querySelector('[data-source-filter="datahub"]').click();
    await flush();
    assert.equal(desk.querySelectorAll('.fg-sources > li').length, 1);
    desk.querySelector('[data-source-filter="all"]').click();
    await flush();
    assert.equal(desk.querySelectorAll('.fg-sources > li').length, 3);

    // Excerpt from source card
    desk.querySelector('button[aria-label="摘录 茅台财报快照 到笔记"]').click();
    await flush();
    assert.ok(m2Calls.some(([fn, p]) => fn === 'excerptToNotes' && p.sourceId === 'S1'));

    // Excerpt from assistant answer action bar
    const answerExcerptBtn = container.querySelector('.fg-actions button[aria-label="摘录到笔记"]');
    assert.ok(answerExcerptBtn, 'Assistant answer bar must expose 1-click 摘录到笔记');
    answerExcerptBtn.click();
    await flush();
    assert.ok(m2Calls.some(([fn, p]) => fn === 'excerptToNotes' && p.sourceId === 'a1'));

    // 2. Activity Tab
    desk.querySelector('[data-panel-tab="activity"]').click();
    await flush();
    const actView = desk.querySelector('[data-panel-view="activity"]');
    assert.equal(actView.hasAttribute('hidden'), false);
    assert.match(actView.textContent, /核对 600519\.SH 现金流/);
    assert.match(actView.textContent, /读取财报/);

    // 3. Files Tab: input inclusion toggle + fullscreen preview modal with sheet switching
    desk.querySelector('[data-panel-tab="files"]').click();
    await flush();
    const filesView = desk.querySelector('[data-panel-view="files"]');
    assert.equal(filesView.querySelector('input[type="checkbox"][aria-label="本轮包含 brief.pdf"]'), null, 'Input file row must not render heavy resting checkbox');
    const includeToggleBtn = filesView.querySelector('button[aria-label="本轮包含 brief.pdf"]');
    assert.ok(includeToggleBtn);
    includeToggleBtn.click();
    await flush();
    assert.ok(m2Calls.some(([fn, path, inc]) => fn === 'toggleInputInclusion' && path === 'uploads/brief.pdf' && inc === false));

    // File tree stays pure navigation (no redundant inline preview toggle inside tree rows)
    const artifactRow = filesView.querySelector('[data-workspace-file="artifacts/dcf_model.xlsx"]');
    assert.ok(artifactRow);
    assert.equal(artifactRow.querySelector('[data-inline-preview="artifacts/dcf_model.xlsx"]'), null, 'Tree file rows must not render redundant inline preview eye toggle');

    // Open fullscreen preview for Excel artifact
    filesView.querySelector('button[aria-label="全屏预览 dcf_model.xlsx"]').click();
    await flush(100);
    const previewModal = container.querySelector('.fg-file-preview-modal');
    assert.ok(previewModal, 'Fullscreen preview modal opens');
    assert.match(previewModal.textContent, /240 行.*预览前 200 行/);
    assert.match(previewModal.textContent, /78\.5/);
    // Switch sheet via bottom Excel sheet tab (no duplicate top select dropdown)
    assert.equal(previewModal.querySelector('select[aria-label="选择工作表"]'), null, 'Duplicate top sheet select must not render alongside bottom sheet tabs');
    const sheetTab = previewModal.querySelector('[data-sheet-tab="估值表"]');
    assert.ok(sheetTab, 'Bottom Excel sheet tab must render for multi-sheet workbook');
    sheetTab.click();
    await flush(80);
    assert.ok(m2Calls.some(([fn, p, sh]) => fn === 'previewFile' && p === 'artifacts/dcf_model.xlsx' && sh === '估值表'));
    // Close preview modal
    const closeBtn = previewModal.querySelector('button[aria-label="关闭"]') || previewModal.querySelector('.rwb-dialog-header button');
    assert.ok(closeBtn);
    closeBtn.click();
    await flush();

    // 4. Notes Tab: dedicated personal notes only (SW-1 inject toggle, export links, zero redundant AI process blocks)
    desk.querySelector('[data-panel-tab="notes"]').click();
    await flush();
    const notesView = desk.querySelector('[data-panel-view="notes"]');
    assert.ok(notesView.querySelector('a[href*="format=md"]'));
    assert.ok(notesView.querySelector('a[href*="format=docx"]'));
    assert.equal(notesView.querySelector('.fg-ai-notes-block'), null, 'Notes tab must not duplicate workspace AI drafts');
    assert.equal(notesView.querySelector('[data-ai-note-groups="true"]'), null, 'Notes tab must not nest redundant topic note groups');
    const injectToggle = notesView.querySelector('input[role="switch"]');
    assert.ok(injectToggle);
    injectToggle.click();
    await flush();
    assert.ok(m2Calls.some(([fn, p]) => fn === 'saveNotes' && p.injectToContext === false));

    // 5. 3-Tab Material Picker Modal (opened from Files tab "+ 添加材料")
    desk.querySelector('[data-panel-tab="files"]').click();
    await flush();
    const addMatBtn = Array.from(filesView.querySelectorAll('button')).find((b) => b.textContent.includes('添加材料'));
    assert.ok(addMatBtn);
    addMatBtn.click();
    await flush(80);
    const matModal = container.querySelector('.fg-material-modal');
    assert.ok(matModal, '3-Tab Material Picker modal opens');
    matModal.querySelector('[data-material-tab="knowledge"]').click();
    await flush(250);
    assert.match(matModal.textContent, /白酒渠道调研纪要/);
    matModal.querySelector('.fg-library-row input[type="checkbox"]').click();
    await flush();
    Array.from(matModal.querySelectorAll('button')).find((b) => b.textContent.includes('引用所选')).click();
    await flush(80);
    assert.ok(m2Calls.some(([fn, p]) => fn === 'addReference' && p.sourceType === 'knowledge' && p.sourceId === 'kb-1'));

    // 6. Composer input chip, V3-M2 ultra-clean 2-item + menu (添加材料 + 多底座协同, zero legacy 研究设置) & Paste upload
    const addMenuButtons = Array.from(container.querySelectorAll('.fg-add-menu button'), (b) => b.textContent);
    assert.equal(addMenuButtons.length, 2, 'V3-M2 composer + menu must expose ONLY 2 entries (添加材料 + 多底座协同)');
    assert.match(addMenuButtons[0], /添加材料/);
    assert.match(addMenuButtons[1], /多底座协同/);
    assert.ok(container.querySelector('[data-input-chip="uploads/brief.pdf"]'), 'Active input file renders as chip above composer');
    const textarea = container.querySelector('#fingpt-question');
    const pasteEvent = new env.Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: {
        items: [{ kind: 'file', getAsFile: () => ({ name: 'screenshot.png', size: 1200 }) }],
        files: [],
      },
    });
    textarea.dispatchEvent(pasteEvent);
    await flush(80);
    assert.ok(m2Calls.some(([fn, names]) => fn === 'uploadFiles' && names[0] === 'screenshot.png'));

    // 7. Slim T3-Style Left History Sidebar: 2-icon top bar (filter popover + new study), floating folder/archive popover, zero permanent folder bloat, zero bold 外置 tag
    const historyAside = container.querySelector('.fg-m2-history');
    assert.ok(historyAside, 'Enhanced M2 history sidebar renders');
    assert.equal(historyAside.querySelector('.fg-status-pills'), null, 'Sidebar must have 0 status segmented filter buttons');
    assert.equal(historyAside.querySelector('.fg-mode-filter'), null, 'Sidebar must have 0 mode dropdown select');
    const topBarBtns = historyAside.querySelectorAll('.fg-create > button');
    assert.equal(topBarBtns.length, 2, 'T3-style sidebar top bar must have ONLY 2 icon buttons (filter popover + new study)');
    assert.equal(historyAside.querySelector('[data-group="folders"]'), null, 'Main list must NOT show permanent empty folder bloat');
    assert.equal(historyAside.querySelector('.fg-family-tag[data-family="external"]'), null, 'External session rows must NOT show redundant bold 外置 tag');
    assert.ok(historyAside.querySelector('.fg-history-provider-icon'), 'External session rows must render ProviderIcon');

    // Open T3-style floating filter & folder popover
    const filterTrigger = historyAside.querySelector('[data-folder-filter-trigger="true"]');
    assert.ok(filterTrigger, 'Filter & topic folder popover trigger must exist');
    filterTrigger.click();
    await flush(60);
    const folderPopover = historyAside.querySelector('[data-folder-popover="true"]');
    assert.ok(folderPopover, 'Floating filter & folder popover must open');
    const folderRow = folderPopover.querySelector('[data-folder-id="fld-1"]');
    assert.ok(folderRow, 'Topic folder row renders inside popover');
    assert.match(folderRow.querySelector('.fg-folder-toggle').textContent, /白酒专题.*1/, 'Pinned session inside topic folder must keep folder count = 1');
    assert.ok(folderRow.querySelector('button[aria-label="重命名文件夹 白酒专题"]'), 'Topic folder exposes hover-revealed rename icon button');
    assert.ok(folderRow.querySelector('button[aria-label="删除文件夹 白酒专题"]'), 'Topic folder exposes hover-revealed delete icon button');

    // Toggle Archived inside popover -> closes popover, triggers backend searchSessions(status='archived'), shows compact removable active filter bar
    const archiveToggle = folderPopover.querySelector('[data-archive-toggle="true"]');
    assert.ok(archiveToggle, 'Archive toggle must live inside filter popover');
    assert.equal(archiveToggle.getAttribute('aria-pressed'), 'false');
    archiveToggle.click();
    await flush(240);
    assert.ok(historyAside.querySelector('[data-active-filter-bar="true"]'), 'Compact removable filter bar renders when archive filter is active');
    assert.ok(m2Calls.some(([fn, opts]) => fn === 'searchSessions' && opts.status === 'archived'));
    historyAside.querySelector('[data-active-filter-bar="true"] button[aria-label="清除筛选"]').click();
    await flush(100);
    assert.equal(historyAside.querySelector('[data-active-filter-bar="true"]'), null, 'Clicking clear button removes archive filter bar');

    const searchInput = historyAside.querySelector('input[aria-label="搜索研究标题"]');
    assert.equal(searchInput.getAttribute('placeholder'), '搜索');
    searchInput._value = '600519';
    searchInput.dispatchEvent(new env.Event('input', { bubbles: true }));
    searchInput.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush(260);
    assert.ok(m2Calls.some(([fn, opts]) => fn === 'searchSessions' && opts.q === '600519'));
    assert.match(historyAside.textContent, /匹配 600519\.SH 现金流表现稳健/);

    // 7b. Re-rendering with a fresh m2 object identity triggers 0 extra listFolders / searchSessions / searchReports calls (#122)
    const callsBeforeRepaint = m2Calls.length;
    const freshTerminal = { ...terminal, m2: { ...mockM2 } };
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog, terminal: freshTerminal }),
    });
    await flush(260);
    assert.equal(m2Calls.length, callsBeforeRepaint, 'Re-rendering with fresh m2 object must trigger 0 extra listFolders/searchSessions/library fetches');

    // 7c. V2-M1 Redesigned T3-Code Flat-Row 会话概览 Session Inspector (zero redundant 4-tab grid, zero .fg-space-wide maximize button)
    const sharedTerminal = { ...terminal, openReferences: () => {} };
    wb.paint({
      className: 'app-shell context-open',
      topbar: topbarModel({ route, contextOpen: true }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog, terminal: sharedTerminal }),
    });
    await flush(100);
    const overview = container.querySelector('.fg-overview-m2');
    assert.ok(overview, 'Redesigned M2 会话概览 Session Inspector renders in sharedDesk mode');
    assert.equal(overview.querySelectorAll('[data-overview-tab]').length, 0, 'Session Inspector must NOT duplicate 4 research-space quick-jump buttons');
    assert.equal(container.querySelector('.fg-space-wide'), null, 'Research Space header must NOT render redundant maximize button');
    assert.ok(overview.querySelector('[data-inspector-block="config"]'), 'Minimal 2-section Inspector renders config section');
    assert.ok(overview.querySelector('[data-inspector-asof="true"]'), 'Inspector renders 研究时点 row');
    assert.equal(overview.querySelector('[data-inspector-mcp="true"]'), null, 'V3-M3 Inspector removes static MCP row');
    assert.match(overview.textContent, /5\.2s/);
    assert.match(overview.textContent, /1\.2K tok/);
    assert.match(overview.textContent, /第 1 轮 · Codex/);
    assert.ok(overview.querySelector('[data-inspector-turns="true"]'), 'Inspector renders turns/harness roster section');

    // 8. Smart auto-hide on empty home
    const homeState = { ...state, route: { page: 'fingpt', terminal: true }, detail: null };
    const homeTerminal = terminalModel({
      api: {},
      controller: { state: homeState, setDraft() {}, cancel: async () => {} },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
    });
    homeTerminal.skills = async () => [];
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: homeState.route }),
      rail: primaryRailModel({ route: homeState.route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state: homeState, route: homeState.route, detail: null, catalog, terminal: homeTerminal }),
    });
    await flush(80);
    assert.equal(container.querySelector('.fg-desk'), null, 'Right panel auto-hides on empty FinGPT home');

    wb.unmount?.();
  } finally {
    env.cleanup();
  }
});

test('FinGPT #177 polish: multi-turn activity switcher, real CSV/PNG inline preview clearing spinner, source visitCount dedup & tucked turn-rail', async () => {
  // 1. Defensive web source deduplication (preserves datahub/document, merges web URLs & mirror domains)
  const deduped = deduplicateWebSources([
    { id: 'S1', sourceKind: 'datahub', title: '茅台财报', datasetId: 'ds-1' },
    { id: 'S2', sourceKind: 'datahub', title: '茅台财报', datasetId: 'ds-2' },
    { id: 'S3', sourceKind: 'web', title: '贵州茅台行情 - 中财网', url: 'https://quote.cfi.cn/quote_600519.html?utm_source=a#top', provider: 'quote.cfi.cn', excerpt: '短摘要', accessedAt: '2026-12-24T10:00:00Z' },
    { id: 'S4', sourceKind: 'web', title: '贵州茅台行情 - 中财网', url: 'https://quote.cfi.cn/quote_600519.html/', provider: 'quote.cfi.cn', excerpt: '更完整的估值与行情摘要信息', accessedAt: '2026-12-24T11:00:00Z' },
    { id: 'S5', sourceKind: 'web', title: '贵州茅台行情 - 中财网', url: 'https://gg.cfi.cn/quote_600519_mirror.html', provider: 'gg.cfi.cn', excerpt: '镜像', accessedAt: '2026-12-24T10:30:00Z' },
    { id: 'S6', sourceKind: 'document', title: 'notes.md' },
  ]);
  assert.equal(deduped.length, 4, '2 distinct datahub + 1 deduped web + 1 document');
  assert.equal(deduped[2].id, 'S3');
  assert.equal(deduped[2].visitCount, 3);
  assert.equal(deduped[2].excerpt, '更完整的估值与行情摘要信息');
  assert.equal(deduped[2].accessedAt, '2026-12-24T11:00:00Z');

  // 2. Live DOM test with real createFingptM2Client + 2-turn Codex -> Claude session
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    return;
  }
  const env = await createDomEnv();
  try {
    const shell = await import('../../app/research_web/ui/shell-dist/shell.js');
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = shell.createWorkbench(container);

    const previewCalls = [];
    const realClient = createFingptM2Client('/api/research/fingpt-harness', async (url) => {
      previewCalls.push(url);
      if (url.includes('/files/artifacts/valuation_metrics.csv/preview')) {
        return {
          ok: true,
          status: 200,
          async json() {
            return {
              path: 'artifacts/valuation_metrics.csv',
              name: 'valuation_metrics.csv',
              kind: 'table',
              mime_type: 'text/csv; charset=utf-8',
              size_bytes: 789,
              preview_url: '/api/research/fingpt-harness/sessions/sess-2turn/files/artifacts/valuation_metrics.csv',
              download_url: '/api/research/fingpt-harness/sessions/sess-2turn/files/artifacts/valuation_metrics.csv?download=1',
              columns: ['ticker', 'name', 'pe_ttm', 'roe_pct'],
              rows: [
                ['600519.SH', 'Moutai', '23.23', '24.47'],
                ['300750.SZ', 'CATL', '10.89', '17.64'],
              ],
              total_rows: 2,
              truncated: false,
              sheet_names: [],
              active_sheet: null,
            };
          },
        };
      }
      return { ok: true, status: 200, async json() { return { items: [] }; } };
    });

    const sid = 'sess-2turn';
    const detail = {
      id: sid,
      title: '贵州茅台与宁德时代核心财务对比',
      session_family: 'external_harness',
      harness_id: 'builtin-claude',
      harness_name: 'Claude Code',
      model: 'codex/gpt-6.3-astra',
      mode: 'agent',
      status: 'completed',
      plan: [
        { id: 'p1', title: '拉取两家公司三季报与估值', status: 'completed', turn_id: 'turn-1' },
      ],
      steps: [
        { id: 'st-1', kind: 'tool_call', tool_name: 'web_search', title: '检索贵州茅台财报', status: 'completed', duration_ms: 820, turn_id: 'turn-1' },
        { id: 'st-2', kind: 'tool_call', tool_name: 'exec', title: '运行 matplotlib 绘图脚本', status: 'completed', duration_ms: 1940, turn_id: 'turn-1' },
        { id: 'st-3', kind: 'tool_call', tool_name: 'exec', title: '导出 valuation_metrics.csv', status: 'completed', duration_ms: 310, turn_id: 'turn-1' },
        { id: 'st-4', kind: 'tool_call', tool_name: 'Read', title: 'Read valuation_metrics.csv', status: 'completed', duration_ms: 95, turn_id: 'turn-2' },
      ],
      sources: [
        {
          id: 'S1',
          title: '贵州茅台行情_中财网',
          source_kind: 'web',
          provider: 'quote.cfi.cn',
          url: 'https://quote.cfi.cn/quote_600519.html',
          accessed_at: '2026-12-24T11:09:07+00:00',
          visit_count: 11,
          turn_id: 'turn-1',
        },
        {
          id: 'S2',
          title: '茅台估值快照',
          source_kind: 'datahub',
          provider: 'wind',
          dataset_id: 'ds-600519',
          turn_id: 'turn-2',
        },
      ],
      input_files: [],
      artifact_files: [
        {
          path: 'artifacts/valuation_metrics.csv',
          name: 'valuation_metrics.csv',
          category: 'artifacts',
          size_bytes: 789,
          mime_type: 'text/csv; charset=utf-8',
          preview_url: '/api/research/fingpt-harness/sessions/sess-2turn/files/artifacts/valuation_metrics.csv',
          download_url: '/api/research/fingpt-harness/sessions/sess-2turn/files/artifacts/valuation_metrics.csv?download=1',
        },
        {
          path: 'artifacts/valuation_comparison.png',
          name: 'valuation_comparison.png',
          category: 'artifacts',
          size_bytes: 159233,
          mime_type: 'image/png',
          preview_url: '/api/research/fingpt-harness/sessions/sess-2turn/files/artifacts/valuation_comparison.png',
          download_url: '/api/research/fingpt-harness/sessions/sess-2turn/files/artifacts/valuation_comparison.png?download=1',
        },
      ],
      workspace_files: [],
      user_notes: { content: '', inject_to_context: true, updated_at: 0 },
      ai_notes: [],
      turns: [
        {
          turn_id: 'turn-1',
          harness_id: 'builtin-codex',
          harness_name: 'Codex CLI',
          model: 'codex/gpt-6.3-astra',
          transport_used: 'cli',
          mode: 'agent',
          status: 'completed',
          duration_ms: 305599,
          token_usage: { input_tokens: 949117, output_tokens: 10214, total_tokens: 959331 },
        },
        {
          turn_id: 'turn-2',
          harness_id: 'builtin-claude',
          harness_name: 'Claude Code',
          model: 'codex/gpt-6.3-astra',
          transport_used: 'cli',
          mode: 'agent',
          status: 'completed',
          handoff_applied: true,
          duration_ms: 37455,
          token_usage: { input_tokens: 64488, output_tokens: 1422, total_tokens: 65910 },
        },
      ],
      messages: [
        { id: 'u1', role: 'user', text: '对比贵州茅台和宁德时代财务与估值', turn_id: 'turn-1' },
        { id: 'a1', role: 'assistant', text: '第一轮完成报告 [S1]。', turn_id: 'turn-1' },
        { id: 'u2', role: 'user', text: '切换 Claude 给出配置建议', turn_id: 'turn-2' },
        { id: 'a2', role: 'assistant', text: '第二轮基于表格给出建议 [S2]。', turn_id: 'turn-2' },
      ],
    };

    const route = { page: 'fingpt', terminal: true, sessionId: sid };
    const catalog = {
      harnesses: {
        allowed: true,
        items: [
          { id: 'builtin-codex', name: 'Codex CLI', available: true, status: 'ready', default_model: 'codex/gpt-6.3-astra', models: ['codex/gpt-6.3-astra'] },
          { id: 'builtin-claude', name: 'Claude Code', available: true, status: 'ready', default_model: 'codex/gpt-6.3-astra', models: ['codex/gpt-6.3-astra'] },
        ],
        preference: { effective_harness_id: 'builtin-claude', effective_model: 'codex/gpt-6.3-astra' },
      },
      harnessSessions: [detail],
      sessions: [],
      capabilities: [],
      tools: [],
      runtime: { connected: true },
    };
    const state = {
      route,
      detail,
      draft: '',
      selectedHarnessId: 'builtin-claude',
      selectedHarnessModel: 'codex/gpt-6.3-astra',
      researchMode: 'agent',
      toolIds: [],
      methodIds: [],
      expectedFormats: null,
    };

    const terminal = terminalModel({
      api: {},
      controller: { state, setDraft() {}, cancel: async () => {} },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
    });
    terminal.m2 = {
      ...terminal.m2,
      previewFile: (relPath, opts) => realClient.previewFile(sid, relPath, opts),
      listFolders: async () => [],
      searchSessions: async () => ({ total: 0, items: [] }),
    };
    terminal.skills = async () => [];

    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog, terminal }),
    });
    await flush(100);

    // A. Center main carries data-both-sidebars="true" when right panel is open
    const fgMain = container.querySelector('.fg-main');
    assert.ok(fgMain);
    assert.equal(fgMain.getAttribute('data-both-sidebars'), 'true');

    // B. Sources tab renders deduped visit_count badge ("引用 11 次") & keeps both Turn 1 + Turn 2 sources
    const desk = container.querySelector('.fg-desk');
    assert.ok(desk);
    assert.equal(desk.querySelectorAll('.fg-sources > li').length, 2);
    const visitBadge = desk.querySelector('[data-visit-count="11"]');
    assert.ok(visitBadge, 'Source with visit_count=11 must display subtle visit badge');
    assert.match(visitBadge.textContent, /引用 11 次/);

    // C. Activity tab badge shows TOTAL session activity (1 plan + 4 steps = 5), not just Turn 2 (1)
    // Also verify #196 Fix 3 (Lucide semantic icons) and Fix 4 (Agent-mode ResearchTrail auto-collapsed when completed, expands on click)
    const agentTrailBtn = container.querySelector('.fg-trail .fg-think');
    assert.ok(agentTrailBtn, 'Agent-mode ResearchTrail must render collapsible toggle button');
    assert.equal(agentTrailBtn.getAttribute('aria-expanded'), 'false', 'Completed Agent-mode ResearchTrail must default to auto-collapsed');
    assert.equal(agentTrailBtn.querySelector('[data-icon="hammer"]'), null, 'Completed T3-style summary header omits leading hammer icon');
    assert.ok(agentTrailBtn.querySelector('[data-icon="chevronRight"]'), 'Collapsed T3-style summary header shows chevronRight');
    agentTrailBtn.click();
    await flush();
    assert.equal(agentTrailBtn.getAttribute('aria-expanded'), 'true', 'Clicking Agent-mode toggle expands execution steps');
    const mixedGroupTrigger = container.querySelector('.fg-think-body .fg-tl-group-trigger');
    if (mixedGroupTrigger) {
      mixedGroupTrigger.click();
      await flush();
    }
    assert.ok(container.querySelector('.fg-think-body [data-step-icon="globe"]'), 'web_search step must use Lucide globe icon');
    assert.ok(container.querySelector('.fg-think-body [data-step-icon="terminal"]'), 'exec step must use Lucide terminal icon');

    const activityTabBtn = desk.querySelector('[data-panel-tab="activity"]');
    assert.equal(activityTabBtn.querySelector('.fg-m2-tab-count')?.textContent, '5');
    activityTabBtn.click();
    await flush();
    assert.ok(desk.querySelector('[data-panel-view="activity"] [data-step-icon="eye"]'), 'Read step in Activity tab must use Lucide eye icon');

    // Verify #196 Fix 1: switching to another session while detail is null/loading NEVER flashes .fg-home welcome screen
    const switchingRoute = { page: 'fingpt', terminal: true, sessionId: 'sess-next-loading', sessionFamily: 'external_harness' };
    const switchingState = { ...state, route: switchingRoute, detail: null, loading: true };
    const switchingTerminal = terminalModel({
      api: {},
      controller: { state: switchingState, setDraft() {}, cancel: async () => {} },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
    });
    switchingTerminal.skills = async () => [];
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: switchingRoute }),
      rail: primaryRailModel({ route: switchingRoute }),
      page: '',
      fingpt: fingptWorkspaceModel({ state: switchingState, route: switchingRoute, detail: null, catalog, terminal: switchingTerminal }),
    });
    await flush(60);
    assert.equal(container.querySelector('.fg-home'), null, 'Switching to a loading session must NEVER flash blank .fg-home welcome screen');
    assert.ok(container.querySelector('[data-session-loading="true"]'), 'Switching to a loading session must display calm loading state');

    // Restore 2-turn view for remaining assertions
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog, terminal }),
    });
    await flush(60);
    desk.querySelector('[data-panel-tab="activity"]').click();
    await flush();

    const actView = desk.querySelector('[data-panel-view="activity"]');
    const roundSelect = actView.querySelector('select[data-activity-turn-select="true"]');
    assert.ok(roundSelect, 'Multi-turn switcher renders compact <Select> dropdown');
    const roundOptions = Array.from(roundSelect.querySelectorAll('option[data-activity-turn]'), (o) => ({
      key: o.getAttribute('data-activity-turn'),
      text: o.textContent,
    }));
    assert.equal(roundOptions.length, 3, 'Multi-turn dropdown renders 全部轮次 + Turn 2 + Turn 1');
    assert.equal(roundOptions[0].key, 'all');
    assert.match(roundOptions[0].text, /全部\s*2\s*轮/);
    assert.equal(roundOptions[1].key, 'turn-2');
    assert.match(roundOptions[1].text, /第 2 轮 · Claude/);
    assert.equal(roundOptions[2].key, 'turn-1');
    assert.match(roundOptions[2].text, /第 1 轮 · Codex/);

    // Newest round first, Turn 1's 3 steps & plan directly visible in default 'all' view
    const roundSections = Array.from(actView.querySelectorAll('.fg-activity-round'), (el) => el.getAttribute('data-turn-id'));
    assert.deepEqual(roundSections, ['turn-2', 'turn-1']);
    assert.match(actView.textContent, /Read valuation_metrics\.csv/);
    assert.match(actView.textContent, /运行 matplotlib 绘图脚本/);
    assert.match(actView.textContent, /5m 6s/);
    assert.match(actView.textContent, /959K tok/);

    // Switching to Turn 1 focuses solely on Turn 1
    roundSelect.value = 'turn-1';
    roundSelect.dispatchEvent(new env.Event('change', { bubbles: true }));
    await flush();
    assert.deepEqual(
      Array.from(actView.querySelectorAll('.fg-activity-round'), (el) => el.getAttribute('data-turn-id')),
      ['turn-1'],
    );
    assert.match(actView.textContent, /导出 valuation_metrics\.csv/);

    // D. Files tab: clicking valuation_metrics.csv opens the clean in-panel drill reader (no tree-inline expansion)
    desk.querySelector('[data-panel-tab="files"]').click();
    await flush();
    const filesView = desk.querySelector('[data-panel-view="files"]');
    const csvRow = filesView.querySelector('[data-workspace-file="artifacts/valuation_metrics.csv"]');
    assert.ok(csvRow);
    assert.equal(csvRow.querySelector('[data-inline-preview="artifacts/valuation_metrics.csv"]'), null, 'Tree rows stay clean without inline eye toggle');
    const csvOpenBtn = csvRow.querySelector('[data-open-file-tab="artifacts/valuation_metrics.csv"]');
    assert.ok(csvOpenBtn);
    csvOpenBtn.click();
    await flush(100);
    assert.ok(previewCalls.some((u) => u.includes('/files/artifacts/valuation_metrics.csv/preview')));
    const drillReader = desk.querySelector('[data-drill-reader="true"]');
    assert.ok(drillReader, 'Clicking CSV row opens in-panel drill reader');
    const csvTable = drillReader.querySelector('table.fg-sheet-table, table.fg-mini-table');
    assert.ok(csvTable, 'Clicking CSV row must render structured table in file detail viewer');
    assert.match(csvTable.textContent, /600519\.SH/);
    assert.match(csvTable.textContent, /300750\.SZ/);

    // Return to file tree and open PNG artifact in detail viewer
    const backTreeBtn = drillReader.querySelector('[data-drill-back="true"]');
    assert.ok(backTreeBtn, 'Back-to-tree button must be available in drill reader bar');
    backTreeBtn.click();
    await flush();
    const filesViewAgain = desk.querySelector('[data-panel-view="files"]');
    const pngRow = filesViewAgain.querySelector('[data-workspace-file="artifacts/valuation_comparison.png"]');
    assert.ok(pngRow);
    assert.equal(pngRow.querySelector('[data-inline-preview="artifacts/valuation_comparison.png"]'), null);
    const pngOpenBtn = pngRow.querySelector('[data-open-file-tab="artifacts/valuation_comparison.png"]');
    assert.ok(pngOpenBtn);
    pngOpenBtn.click();
    await flush(80);
    const pngReader = desk.querySelector('[data-drill-reader="true"]');
    assert.ok(pngReader, 'Clicking PNG row opens in-panel drill reader');
    const detailImg = pngReader.querySelector('img');
    assert.ok(detailImg, 'Clicking PNG row must show framed image in file detail viewer');
    assert.match(detailImg.getAttribute('src'), /valuation_comparison\.png$/);

    wb.unmount?.();
  } finally {
    env.cleanup();
  }
});
