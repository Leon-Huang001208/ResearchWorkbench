import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');

import {
  applyHarnessEvent,
  buildGroupedComposerModelOptions,
  buildHarnessPickerData,
  connectResumableHarnessStream,
  createFingptM3Client,
  fetchCatalogEntry,
  linkifyTickersInMarkdown,
  parseContentDispositionFilename,
  parseInboundFinGPTParams,
  resolveFinGPTWorkspaceHref,
  steerHarnessTurn,
} from '../../app/research_web/ui/fingpt-harness-client.mjs';
import { terminalModel } from '../../app/research_web/ui/fingpt-terminal.mjs';
import { fingptWorkspaceModel, primaryRailModel, topbarModel } from '../../app/research_web/ui/shell-bridge.mjs';

function createDomEnv(initialHash = '#/fingpt?view=ask') {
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
    const id = setTimeout(() => { timers.delete(id); fn(); }, ms);
    timers.add(id);
    return id;
  };
  const trackClearTimeout = (id) => { timers.delete(id); clearTimeout(id); };
  const win = {
    document: doc,
    location: { hash: initialHash, search: '', origin: 'http://127.0.0.1:18088' },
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
    storageMap: store,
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

test('M3 client calls all locked #151 export & linkage endpoints with X-Research-User-Action and RFC 5987 filename parsing', async () => {
  assert.equal(
    parseContentDispositionFilename("attachment; filename=\"fallback.pdf\"; filename*=UTF-8''%E8%8C%85%E5%8F%B0%E6%B7%B1%E5%BA%A6.pdf"),
    '茅台深度.pdf',
  );

  const calls = [];
  const fakeFetch = async (url, init = {}) => {
    calls.push({ url, method: init.method || 'GET', headers: init.headers || {}, body: init.body });
    if (url.endsWith('/export')) {
      return {
        ok: true,
        status: 200,
        headers: new Map([
          ['content-type', 'application/pdf'],
          ['content-disposition', "attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.pdf"],
          ['x-fingpt-export-format', 'pdf'],
          ['x-fingpt-export-charts', '2'],
          ['x-fingpt-export-sources', '3'],
        ]),
        async blob() { return new Blob(['%PDF-1.4']); },
      };
    }
    const okJson = (data) => ({ ok: true, status: 200, async json() { return data; } });
    if (url.endsWith('/linkages/targets')) {
      return okJson({
        knowledge: { enabled: true, configured: true, kb_id: 'kb-main', settings_route: '#/settings/knowledge' },
        delivery_channels: [{ id: 'ch-1', name: '投研飞书群', kind: 'feishu', enabled: true }],
        report_projects: [{ id: 'wf-1', title: '白酒月报项目', status: 'active' }],
        automation_route: '#/automations',
      });
    }
    if (url.endsWith('/linkages/save-knowledge')) return okJson({ ok: true, document_id: 'doc-1' });
    if (url.endsWith('/linkages/send-delivery')) {
      return okJson({ ok: true, results: [{ channel_id: 'ch-1', channel_name: '投研飞书群', kind: 'feishu', status: 'sent', error_code: '' }], sent_at: '2026-12-24T10:00:00Z' });
    }
    if (url.endsWith('/linkages/handoff-report-project')) {
      return okJson({ mode: 'draft', storage_key: 'rwb.reports.logic_draft_handoff.v1', target_route: '#/reports?from=fingpt', draft_handoff: { source: 'fingpt_harness', title: '茅台估值' } });
    }
    if (url.endsWith('/linkages/automation-prefill')) {
      return okJson({
        read_only: true, created: false, source_session_id: 'ext-1',
        title: '贵州茅台周度跟踪', prompt: '每周复核 600519.SH',
        symbols: ['600519.SH'], schedule_hint: { schedule_kind: 'weekly', timezone: 'Asia/Shanghai', time: '09:00', weekday: 0 },
        storage_key: 'rwb.automation.fingpt_prefill.v1', target_route: '#/automations?from=fingpt',
      });
    }
    return okJson({});
  };

  const client = createFingptM3Client('/api/research/fingpt-harness', fakeFetch);
  const exp = await client.exportSession('ext-1', { format: 'pdf', scope: 'report', title: '报告' });
  assert.equal(exp.filename, '报告.pdf');
  assert.equal(exp.chartsCount, 2);
  assert.equal(exp.sourcesCount, 3);

  const targets = await client.listLinkageTargets();
  assert.equal(targets.knowledge.kbId, 'kb-main');
  assert.equal(targets.deliveryChannels[0].name, '投研飞书群');
  assert.equal(targets.reportProjects[0].id, 'wf-1');

  await client.saveToKnowledge('ext-1', { scope: 'notes', title: '研究笔记', markdown: '重点核对现金流' });
  const kbCall = calls.find((c) => c.url.endsWith('/linkages/save-knowledge'));
  assert.equal(kbCall.headers['X-Research-User-Action'], '?1');

  const deliv = await client.sendToDelivery('ext-1', { channelIds: ['ch-1'], attachmentFormat: 'pdf' });
  assert.equal(deliv.ok, true);
  assert.equal(calls.find((c) => c.url.endsWith('/linkages/send-delivery')).headers['X-Research-User-Action'], '?1');

  const handoff = await client.handoffToReportProject('ext-1', { title: '茅台估值', markdown: '# 茅台' });
  assert.equal(handoff.mode, 'draft');
  assert.equal(calls.find((c) => c.url.endsWith('/linkages/handoff-report-project')).headers['X-Research-User-Action'], '?1');

  const prefill = await client.getAutomationPrefill('ext-1', { title: '茅台周度跟踪', prompt: '跟踪 600519.SH' });
  assert.equal(prefill.read_only, true);
  assert.equal(prefill.created, false);
  assert.equal(prefill.storage_key, 'rwb.automation.fingpt_prefill.v1');
});

test('linkifyTickersInMarkdown auto-links real tickers and standalone inline-code security tickers while skipping code blocks, multi-token snippets, URLs, citations, and acronyms', async () => {
  const input = [
    '关注 600519.SH、300750.SZ、00700.HK 与 AAPL，对比 API/PDF/GDP/ROE/USD 指标 [S1]。',
    '已有链接 [宁德时代](#/assets?asset=300750.SZ&view=overview)、[`300750.SZ`](https://example.com) 和 https://example.com/AAPL 不应重复嵌套。',
    '行内代码标的代码 `600519.SH`、`300750.SZ`、`002594.SZ`、`TSLA.US`、`00700.HK`、`920000.BJ` 应自动转链接。',
    '多词代码片段 `get_quote("300750.SZ")`、`ticker = 600519.SH`、`300750.SZ.csv` 与裸标识 `NVDA`、`API`、`CAT` 不转换。',
    '```python',
    'ticker = "600519.SH" # AAPL inside fence',
    '```',
  ].join('\n');

  const output = linkifyTickersInMarkdown(input);
  assert.match(output, /\[600519\.SH\]\(#\/assets\?asset=600519\.SH&view=overview\)/);
  assert.match(output, /\[300750\.SZ\]\(#\/assets\?asset=300750\.SZ&view=overview\)/);
  assert.match(output, /\[002594\.SZ\]\(#\/assets\?asset=002594\.SZ&view=overview\)/);
  assert.match(output, /\[TSLA\.US\]\(#\/assets\?asset=TSLA\.US&view=overview\)/);
  assert.match(output, /\[00700\.HK\]\(#\/assets\?asset=00700\.HK&view=overview\)/);
  assert.match(output, /\[920000\.BJ\]\(#\/assets\?asset=920000\.BJ&view=overview\)/);
  assert.match(output, /\[AAPL\]\(#\/assets\?asset=AAPL&view=overview\)/);
  // Standalone inline-code tickers converted cleanly without backticks
  assert.doesNotMatch(output, /`600519\.SH`/);
  assert.doesNotMatch(output, /`002594\.SZ`/);
  assert.doesNotMatch(output, /`TSLA\.US`/);
  assert.doesNotMatch(output, /`00700\.HK`/);
  assert.doesNotMatch(output, /`920000\.BJ`/);
  // Acronyms untouched
  assert.doesNotMatch(output, /\[API\]\(#\/assets/);
  assert.doesNotMatch(output, /\[PDF\]\(#\/assets/);
  assert.doesNotMatch(output, /\[GDP\]\(#\/assets/);
  assert.doesNotMatch(output, /\[ROE\]\(#\/assets/);
  assert.doesNotMatch(output, /\[USD\]\(#\/assets/);
  // Multi-token snippets, bare inline-code identifiers, existing links, URLs, and fenced code untouched
  assert.match(output, /`get_quote\("300750\.SZ"\)`/);
  assert.match(output, /`ticker = 600519\.SH`/);
  assert.match(output, /`300750\.SZ\.csv`/);
  assert.match(output, /`NVDA`/);
  assert.match(output, /`API`/);
  assert.match(output, /`CAT`/);
  assert.match(output, /\[`300750\.SZ`\]\(https:\/\/example\.com\)/);
  assert.match(output, /https:\/\/example\.com\/AAPL /);
  assert.match(output, /ticker = "600519\.SH" # AAPL inside fence/);

  assert.deepEqual(parseInboundFinGPTParams('#/fingpt?symbol=600519.SH&view=ask'), { symbol: '600519.SH', prompt: '' });
  assert.deepEqual(parseInboundFinGPTParams('#/fingpt?view=ask&prompt=%E5%88%86%E6%9E%90%E8%8C%85%E5%8F%B0'), { symbol: '', prompt: '分析茅台' });

  // Workspace relative path resolution & traversal protection (#170)
  assert.equal(
    resolveFinGPTWorkspaceHref('artifacts/valuation_comparison.png', 'ext-m3'),
    '/api/research/fingpt-harness/sessions/ext-m3/files/artifacts/valuation_comparison.png',
  );
  assert.equal(
    resolveFinGPTWorkspaceHref('./uploads/2026 Q4/brief.pdf', 'ext-m3'),
    '/api/research/fingpt-harness/sessions/ext-m3/files/uploads/2026%20Q4/brief.pdf',
  );
  assert.equal(resolveFinGPTWorkspaceHref('../../etc/passwd', 'ext-m3'), undefined);
  assert.equal(resolveFinGPTWorkspaceHref('artifacts/../secret.txt', 'ext-m3'), undefined);
  assert.equal(resolveFinGPTWorkspaceHref('other/file.png', 'ext-m3'), undefined);
  assert.equal(
    linkifyTickersInMarkdown('![600519.SH 估值对比](artifacts/valuation_comparison.png)'),
    '![600519.SH 估值对比](artifacts/valuation_comparison.png)',
    'Markdown image alt/src must not be mangled by ticker linkifier',
  );

  // Cold-load harnesses catalog uses cached discovery (refresh=false) instead of blocking on slow CLI probes (#170)
  let refreshFlag = null;
  await fetchCatalogEntry('harnesses', { harnesses: async (r) => { refreshFlag = r; return {}; } }, { route: { page: 'fingpt' } }, () => '');
  assert.equal(refreshFlag, false, 'Cold-load harnesses catalog must pass refresh=false');
});

test('FinGPTTerminal M3 UI: unified Export & Deliver modal, Notes save-to-KB, ticker links, and inbound ?symbol prefill', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const env = createDomEnv('#/fingpt?symbol=600519.SH&view=ask');
  const origCreateObjectURL = URL.createObjectURL;
  const origRevokeObjectURL = URL.revokeObjectURL;
  URL.createObjectURL = () => 'blob:mock';
  URL.revokeObjectURL = () => {};

  try {
    const shell = await import('../../app/research_web/ui/shell-dist/shell.js');
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = shell.createWorkbench(container);

    const m3Calls = [];
    const mockM3 = {
      exportSession: async (payload) => {
        m3Calls.push(['exportSession', payload]);
        return { blob: new Blob(['ok']), filename: `report.${payload.format}`, contentType: 'application/octet-stream', format: payload.format, chartsCount: 1, sourcesCount: 1 };
      },
      listLinkageTargets: async () => {
        m3Calls.push(['listLinkageTargets']);
        return {
          knowledge: { enabled: true, configured: true, kbId: 'kb-1', settingsRoute: '#/settings/knowledge' },
          deliveryChannels: [{ id: 'ch-1', name: '机构投研群', kind: 'feishu', enabled: true }],
          reportProjects: [{ id: 'wf-1', title: '白酒月报', status: 'active' }],
          automationRoute: '#/automations',
        };
      },
      saveToKnowledge: async (payload) => {
        m3Calls.push(['saveToKnowledge', payload]);
        return { ok: true };
      },
      sendToDelivery: async (payload) => {
        m3Calls.push(['sendToDelivery', payload]);
        return { ok: true, results: [{ channelId: 'ch-1', channelName: '机构投研群', kind: 'feishu', status: 'sent', errorCode: '' }], sentAt: '2026-12-24' };
      },
      handoffToReportProject: async (payload) => {
        m3Calls.push(['handoffToReportProject', payload]);
        return { mode: 'draft', storage_key: 'rwb.reports.logic_draft_handoff.v1', target_route: '#/reports?from=fingpt', draft_handoff: { source: 'fingpt_harness', title: payload.title, markdown: payload.markdown } };
      },
      getAutomationPrefill: async (payload) => {
        m3Calls.push(['getAutomationPrefill', payload]);
        return {
          read_only: true, created: false, source_session_id: 'ext-m3',
          title: '茅台周度跟踪', prompt: '核对 600519.SH',
          schedule_hint: { schedule_kind: 'weekly', timezone: 'Asia/Shanghai', time: '09:00', weekday: 0 },
          storage_key: 'rwb.automation.fingpt_prefill.v1', target_route: '#/automations?from=fingpt',
        };
      },
    };

    const catalog = {
      harnesses: {
        allowed: true,
        items: [{ id: 'builtin-codex', name: 'Codex', available: true, status: 'ready', default_model: 'gpt-5.4', models: ['gpt-5.4'] }],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.4' },
      },
      harnessSessions: [],
      sessions: [],
      capabilities: [],
      tools: [],
      runtime: { connected: true },
    };

    // 1. Inbound ?symbol=600519.SH prefill on home keeps external harness default
    let prefDraft = '';
    const homeRoute = { page: 'fingpt', terminal: true };
    const homeState = { route: homeRoute, detail: null, draft: '', selectedHarnessId: 'builtin-codex', selectedHarnessModel: 'gpt-5.4', researchMode: 'deep', toolIds: [], methodIds: [], expectedFormats: null };
    const homeTerminal = terminalModel({
      api: {},
      controller: {
        state: homeState,
        setDraft: (v) => { prefDraft = v; },
        prefillTerminal: (v) => { prefDraft = v; return 'applied'; },
        cancel: async () => {},
      },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
    });
    homeTerminal.skills = async () => [];
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: homeRoute }),
      rail: primaryRailModel({ route: homeRoute }),
      page: '',
      fingpt: fingptWorkspaceModel({ state: homeState, route: homeRoute, detail: null, catalog, terminal: homeTerminal }),
    });
    await flush(80);
    assert.match(prefDraft, /600519\.SH/, 'Inbound ?symbol=600519.SH must prefill composer prompt');

    // 2. Active external session: ticker links, unified Export & Deliver modal, and Notes save-to-KB
    const route = { page: 'fingpt', terminal: true, sessionId: 'ext-m3' };
    const detail = {
      id: 'ext-m3',
      title: '茅台估值深度',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'gpt-5.4',
      mode: 'deep',
      status: 'completed',
      steps: [
        { id: 'th-1', kind: 'thinking', title: '梳理茅台现金流逻辑', status: 'completed', turn_id: 't1' },
        { id: 'db-1', kind: 'tool_call', tool_name: 'mcp__rwb-datahub__get_stock_quote', title: '查询茅台实时行情', status: 'completed', turn_id: 't1' },
      ],
      sources: [{ id: 'S1', title: '茅台年报', source_kind: 'datahub', provider: 'wind', turn_id: 't1' }],
      user_notes: { content: '重点追踪茅台批价与 ROE', inject_to_context: true, updated_at: 1700000000 },
      ai_notes: [],
      turns: [{ turn_id: 't1', harness_id: 'builtin-codex', harness_name: 'Codex', model: 'gpt-5.4', transport_used: 'acp', duration_ms: 4200 }],
      messages: [
        { id: 'u1', role: 'user', text: '分析 600519.SH 与 AAPL', turn_id: 't1' },
        {
          id: 'a1',
          role: 'assistant',
          text: [
            '# 估值复盘',
            '',
            '核心标的 600519.SH 与 AAPL，参考 ROE 指标 [S1]。',
            '',
            '![估值与财务对比](artifacts/valuation_comparison.png)',
            '',
            '查看 [高清双子图](artifacts/valuation_comparison.png) 与恶意 ![非法图](../../etc/passwd)。',
          ].join('\n'),
          turn_id: 't1',
        },
      ],
    };
    const state = { route, detail, draft: '', selectedHarnessId: 'builtin-codex', selectedHarnessModel: 'gpt-5.4', researchMode: 'deep', toolIds: [], methodIds: [], expectedFormats: null };
    const terminal = terminalModel({
      api: {
        datasetRows: async (_sid, dsId) => ({ items: [{ dataset_id: dsId, asset: '600519.SH', price: 1526.75 }] }),
      },
      controller: { state, setDraft() {}, cancel: async () => {} },
      catalog: { ...catalog, harnessSessions: [detail] },
      safeLog() {},
      answerFeedback: new Map(),
    });
    terminal.m3 = mockM3;
    terminal.skills = async () => [];

    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog: { ...catalog, harnessSessions: [detail] }, terminal }),
    });
    await flush(100);

    // Verify auto-linked tickers & inline workspace chart/link resolution + traversal blocking (#170)
    const assistant = container.querySelector('.fg-assistant');
    assert.ok(assistant.querySelector('a[href="#/assets?asset=600519.SH&view=overview"]'), '600519.SH must auto-link to Asset detail');
    assert.ok(assistant.querySelector('a[href="#/assets?asset=AAPL&view=overview"]'), 'AAPL must auto-link to Asset detail');
    assert.equal(assistant.querySelector('a[href*="asset=ROE"]'), null, 'ROE acronym must NOT link to Asset detail');
    const chartImg = assistant.querySelector('figure.rwb-md-figure img.rwb-md-img');
    assert.ok(chartImg, 'Inline Markdown workspace chart ![alt](artifacts/...) must render as <img>');
    assert.equal(
      chartImg.getAttribute('src'),
      '/api/research/fingpt-harness/sessions/ext-m3/files/artifacts/valuation_comparison.png',
    );
    assert.equal(chartImg.getAttribute('alt'), '估值与财务对比');
    assert.ok(
      assistant.querySelector('a[href="/api/research/fingpt-harness/sessions/ext-m3/files/artifacts/valuation_comparison.png"]'),
      'Relative workspace markdown link must resolve to authenticated session files URL',
    );
    assert.equal(assistant.querySelector('img[src*="etc/passwd"]'), null, 'Traversal image must be blocked');

    // Open unified Export & Deliver modal from AnswerActions
    container.querySelector('.fg-actions button[aria-label="导出"]').click();
    await flush(100);
    const modal = container.querySelector('.fg-export-modal');
    assert.ok(modal, 'Unified Export & Deliver modal opens');
    assert.ok(modal.querySelector('[data-export-format="docx"]'));
    assert.ok(modal.querySelector('[data-export-format="pdf"]'));
    assert.ok(modal.querySelector('[data-export-format="zip"]'));
    assert.ok(modal.querySelector('[data-linkage-action="knowledge"]'));
    assert.ok(modal.querySelector('[data-linkage-action="delivery"]'));
    assert.ok(modal.querySelector('[data-linkage-action="report"]'));
    assert.ok(modal.querySelector('[data-linkage-action="automation"]'));

    // Click Server PDF export
    modal.querySelector('[data-export-format="pdf"]').click();
    await flush(80);
    assert.ok(m3Calls.some(([fn, p]) => fn === 'exportSession' && p.format === 'pdf'));

    // Reopen and test Automation read-only prefill -> writes sessionStorage & navigates
    container.querySelector('.fg-actions button[aria-label="导出"]').click();
    await flush(100);
    container.querySelector('.fg-export-modal [data-linkage-action="automation"]').click();
    await flush(80);
    assert.ok(m3Calls.some(([fn]) => fn === 'getAutomationPrefill'));
    assert.ok(env.storageMap.has('rwb.automation.fingpt_prefill.v1'), 'Automation prefill payload must be stored in sessionStorage');
    assert.equal(env.win.location.hash, '#/automations?from=fingpt');

    // Test Notes tab Save-to-Knowledge button
    const desk = container.querySelector('.fg-desk');
    desk.querySelector('[data-panel-tab="notes"]').click();
    await flush(60);
    const saveNotesKbBtn = desk.querySelector('[data-save-notes-kb="true"]');
    assert.ok(saveNotesKbBtn, 'Notes tab must expose compact 保存到知识库 icon button');
    saveNotesKbBtn.click();
    await flush(80);
    assert.ok(m3Calls.some(([fn, p]) => fn === 'saveToKnowledge' && p.scope === 'notes'));
  } finally {
    URL.createObjectURL = origCreateObjectURL;
    URL.revokeObjectURL = origRevokeObjectURL;
    env.cleanup();
  }
});

test('FinGPT 100/100 Sprint (#183): SSE after_seq reconnect/dedup, mid-run Steer API + UI button, Figure Audit Bar + [S1] highlight, and legacyEnginesEnabled=false', async () => {
  // 1. SSE sequence dedup in applyHarnessEvent
  let snap = {
    id: 'ext-100',
    session_family: 'external_harness',
    status: 'running',
    active_turn_id: 't1',
    last_event_seq: 1,
    messages: [{ id: 'a1', turn_id: 't1', role: 'assistant', text: 'A', streaming: true }],
    plan: [],
    sources: [],
    steps: [],
    workspace_files: [],
    turns: [],
  };
  // Duplicate seq=1 must be ignored
  snap = applyHarnessEvent(snap, 'delta', { seq: 1, turn_id: 't1', delta: 'DUP' });
  assert.equal(snap.messages[0].text, 'A');
  // seq=2 appends cleanly
  snap = applyHarnessEvent(snap, 'delta', { seq: 2, turn_id: 't1', delta: 'B' });
  assert.equal(snap.messages[0].text, 'AB');
  assert.equal(snap.last_event_seq, 2);
  // steered + done events
  snap = applyHarnessEvent(snap, 'steered', { seq: 3, turn_id: 't2', instruction: '补充现金流敏感性' });
  assert.equal(snap.steps.length, 1);
  assert.match(snap.steps[0].title, /纠偏/);
  snap = applyHarnessEvent(snap, 'done', { seq: 4, turn_id: 't1', status: 'completed' });
  assert.equal(snap.status, 'completed');
  assert.equal(snap.messages[0].streaming, false);

  // 2. Resumable SSE stream reconnects with ?after_seq=<lastSeq> on premature drop without duplicating events
  const streamUrls = [];
  const receivedEvents = [];
  let streamAttempt = 0;
  await new Promise((resolve, reject) => {
    connectResumableHarnessStream('ext-100', {
      afterSeq: 1,
      retryDelayMs: 5,
      maxRetries: 2,
      fetcher: async (url) => {
        streamUrls.push(url);
        streamAttempt += 1;
        if (streamAttempt === 1) {
          // Drops prematurely after seq=2 without done event
          return {
            ok: true,
            status: 200,
            async text() {
              return [
                'event: delta\nid: 1\ndata: {"seq":1,"delta":"OLD"}\n\n',
                'event: delta\nid: 2\ndata: {"seq":2,"delta":"FIRST"}\n\n',
              ].join('');
            },
          };
        }
        return {
          ok: true,
          status: 200,
          async text() {
            return [
              'event: delta\nid: 2\ndata: {"seq":2,"delta":"DUP"}\n\n',
              'event: delta\nid: 3\ndata: {"seq":3,"delta":"SECOND"}\n\n',
              'event: done\nid: 4\ndata: {"seq":4,"status":"completed"}\n\n',
            ].join('');
          },
        };
      },
      onEvent: (eventType, payload, seq) => receivedEvents.push({ eventType, payload, seq }),
      onDone: () => resolve(),
      onError: reject,
    });
  });
  assert.equal(streamUrls.length, 2, 'Should automatically reconnect after premature stream close');
  assert.match(streamUrls[0], /\/sessions\/ext-100\/stream\?after_seq=1/);
  assert.match(streamUrls[1], /\/sessions\/ext-100\/stream\?after_seq=2/);
  assert.deepEqual(
    receivedEvents.map((e) => [e.eventType, e.seq]),
    [['delta', 2], ['delta', 3], ['done', 4]],
    'Duplicate seq=1 and seq=2 must be skipped cleanly',
  );

  // 3. steerHarnessTurn sends POST /steer with X-Research-User-Action and parses SSE continuation stream
  const steerRequests = [];
  const steerEvents = [];
  const steerRes = await steerHarnessTurn('ext-100', {
    instruction: '重点对比自由现金流与分红率',
    mode: 'agent',
    fetcher: async (url, init) => {
      steerRequests.push({ url, method: init.method, headers: init.headers, body: JSON.parse(init.body) });
      return {
        ok: true,
        status: 200,
        headers: new Map([['content-type', 'text/event-stream']]),
        async text() {
          return [
            'event: steered\nid: 10\ndata: {"seq":10,"instruction":"重点对比自由现金流与分红率"}\n\n',
            'event: delta\nid: 11\ndata: {"seq":11,"delta":"已按要求补充自由现金流对比"}\n\n',
            'event: done\nid: 12\ndata: {"seq":12,"status":"completed"}\n\n',
          ].join('');
        },
      };
    },
    onEvent: (type, _p, seq) => steerEvents.push([type, seq]),
  });
  assert.equal(steerRequests[0].method, 'POST');
  assert.match(steerRequests[0].url, /\/sessions\/ext-100\/steer$/);
  assert.equal(steerRequests[0].headers['X-Research-User-Action'], '?1');
  assert.equal(steerRequests[0].body.instruction, '重点对比自由现金流与分红率');
  assert.equal(steerRes.lastSeq, 12);
  assert.deepEqual(steerEvents, [['steered', 10], ['delta', 11], ['done', 12]]);

  // 4. legacy_engines_enabled = false omits transitional built-in group in options & picker data
  const sunsetCatalog = {
    harnesses: {
      allowed: true,
      legacy_engines_enabled: false,
      items: [
        {
          id: 'builtin-codex',
          name: 'Codex CLI',
          available: true,
          status: 'ready',
          default_model: 'ds/flash-fast',
          model_entries: [{ id: 'ds/flash-fast', label: 'DeepSeek Flash', enabled: true }],
        },
      ],
      preference: { effective_harness_id: 'builtin-codex', effective_model: 'ds/flash-fast' },
    },
    modelProfiles: [{ id: 'p1', name: 'DeepSeek', provider: 'deepseek', model: 'deepseek-r1', active: true, credential_configured: true }],
    runtime: { connected: true, model: 'deepseek-r1', provider: 'deepseek' },
  };
  const groupedSunset = buildGroupedComposerModelOptions({ catalog: sunsetCatalog, state: {}, detail: null, page: 'fingpt' });
  assert.equal(groupedSunset.legacyEnginesEnabled, false);
  assert.equal(groupedSunset.modelOptions.some((o) => o.family === 'builtin'), false, 'Built-in options must be omitted when legacy_engines_enabled=false');
  const pickerSunset = buildHarnessPickerData({ catalog: sunsetCatalog, state: {}, detail: null, page: 'fingpt', modelOptions: groupedSunset.modelOptions });
  assert.equal(pickerSunset.legacyEnginesEnabled, false);
  assert.equal(pickerSunset.builtinOptions.length, 0);

  // 5. DOM UI verification: running Steer button, Figure Audit Bar (放大原图/查看数据/查看脚本 -> fullscreen modal), [S1] highlight & sunset picker
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    return;
  }
  const env = createDomEnv('#/fingpt?view=ask&session=ext-100&harness=1');
  let wb;
  try {
    const shell = await import('../../app/research_web/ui/shell-dist/shell.js');
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    wb = shell.createWorkbench(container);

    const previewedPaths = [];
    const uiSteerCalls = [];
    const mockM2 = {
      uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
      deleteInputFile: async () => ({ removed: '', inputFiles: [] }),
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: [] }),
      previewFile: async (relPath) => {
        previewedPaths.push(relPath);
        if (relPath.endsWith('.csv')) {
          return {
            path: relPath,
            name: 'valuation_metrics.csv',
            kind: 'table',
            mimeType: 'text/csv',
            previewUrl: `/api/research/fingpt-harness/sessions/ext-100/files/${relPath}`,
            downloadUrl: `/api/research/fingpt-harness/sessions/ext-100/files/${relPath}?download=1`,
            columns: ['ticker', 'pe_ttm'],
            rows: [['600519.SH', '23.23']],
            totalRows: 1,
            truncated: false,
            sheetNames: [],
            activeSheet: '',
          };
        }
        if (relPath.endsWith('.py')) {
          return {
            path: relPath,
            name: 'analyze_comparison.py',
            kind: 'text',
            mimeType: 'text/x-python',
            previewUrl: `/api/research/fingpt-harness/sessions/ext-100/files/${relPath}`,
            downloadUrl: `/api/research/fingpt-harness/sessions/ext-100/files/${relPath}?download=1`,
            text: 'import matplotlib.pyplot as plt\nprint("600519.SH")',
            truncated: false,
          };
        }
        return {
          path: relPath,
          name: 'valuation_comparison.png',
          kind: 'image',
          mimeType: 'image/png',
          previewUrl: `/api/research/fingpt-harness/sessions/ext-100/files/${relPath}`,
          downloadUrl: `/api/research/fingpt-harness/sessions/ext-100/files/${relPath}?download=1`,
        };
      },
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 'ext-100', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 'ext-100' };
    const detail = {
      id: 'ext-100',
      title: '茅台估值审计',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex CLI',
      model: 'ds/flash-fast',
      mode: 'agent',
      status: 'running',
      active_turn_id: 't1',
      can_cancel: true,
      steps: [
        { id: 'th-1', kind: 'thinking', title: '梳理茅台现金流逻辑', status: 'completed', turn_id: 't1' },
        { id: 'db-1', kind: 'tool_call', tool_name: 'mcp__rwb-datahub__get_stock_quote', title: '查询茅台实时行情', status: 'completed', turn_id: 't1' },
      ],
      sources: [
        { id: 'S1', title: '茅台估值数据', source_kind: 'datahub', provider: 'wind', dataset_id: 'ds-1', turn_id: 't1' },
      ],
      artifact_files: [
        {
          path: 'artifacts/valuation_comparison.png',
          name: 'valuation_comparison.png',
          category: 'artifacts',
          mime_type: 'image/png',
          preview_url: '/api/research/fingpt-harness/sessions/ext-100/files/artifacts/valuation_comparison.png',
          download_url: '/api/research/fingpt-harness/sessions/ext-100/files/artifacts/valuation_comparison.png?download=1',
          lineage: {
            script_path: 'artifacts/analyze_comparison.py',
            data_paths: ['artifacts/valuation_metrics.csv'],
          },
        },
        {
          path: 'artifacts/valuation_metrics.csv',
          name: 'valuation_metrics.csv',
          category: 'artifacts',
          mime_type: 'text/csv',
          preview_url: '/api/research/fingpt-harness/sessions/ext-100/files/artifacts/valuation_metrics.csv',
          download_url: '/api/research/fingpt-harness/sessions/ext-100/files/artifacts/valuation_metrics.csv?download=1',
        },
        {
          path: 'artifacts/analyze_comparison.py',
          name: 'analyze_comparison.py',
          category: 'artifacts',
          mime_type: 'text/x-python',
          preview_url: '/api/research/fingpt-harness/sessions/ext-100/files/artifacts/analyze_comparison.py',
          download_url: '/api/research/fingpt-harness/sessions/ext-100/files/artifacts/analyze_comparison.py?download=1',
        },
      ],
      workspace_files: [],
      user_notes: { content: '', inject_to_context: true, updated_at: 0 },
      ai_notes: [],
      turns: [{ turn_id: 't1', harness_id: 'builtin-codex', harness_name: 'Codex CLI', model: 'ds/flash-fast', status: 'running' }],
      messages: [
        { id: 'u1', role: 'user', text: '分析 600519.SH', turn_id: 't1' },
        {
          id: 'a1',
          role: 'assistant',
          text: '核心结论见 **600519.SH** 财报快照 [S1]。\n\n![估值与财务对比](artifacts/valuation_comparison.png)',
          turn_id: 't1',
        },
      ],
    };

    const state = {
      route,
      detail,
      draft: '请补充自由现金流敏感性',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'ds/flash-fast',
      researchMode: 'agent',
      toolIds: [],
      methodIds: [],
      expectedFormats: null,
    };
    const fullCatalog = { ...sunsetCatalog, harnessSessions: [detail], sessions: [], capabilities: [], tools: [] };
    const terminal = terminalModel({
      api: {
        datasetRows: async (_sid, dsId) => ({ items: [{ dataset_id: dsId, asset: '600519.SH', price: 1526.75 }] }),
      },
      controller: { state, setDraft() {}, cancel: async () => {} },
      catalog: fullCatalog,
      safeLog() {},
      answerFeedback: new Map(),
      showRoute: async () => {},
    });
    terminal.m2 = mockM2;
    let resumeCalled = false;
    terminal.m3 = {
      ...terminal.m3,
      resumeStream: (opts) => {
        resumeCalled = true;
        return { close() {}, getLastSeq: () => opts?.afterSeq || 0 };
      },
      steerTurn: async (payload) => {
        uiSteerCalls.push(payload);
        return { lastSeq: 15, status: 'completed' };
      },
    };
    terminal.skills = async () => [];

    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state, route, detail, catalog: fullCatalog, terminal }),
    });
    await flush(100);

    // 5a. Auto-resume SSE triggered for running external-harness session & running Agent trail starts expanded with brain/database Lucide icons
    assert.equal(resumeCalled, true, 'Opening a running external-harness session must trigger SSE auto-resume');
    const runningTrailBtn = container.querySelector('.fg-trail .fg-think');
    assert.ok(runningTrailBtn);
    assert.equal(runningTrailBtn.getAttribute('aria-expanded'), 'true', 'Running Agent-mode ResearchTrail must start expanded');
    assert.ok(container.querySelector('.fg-think-body [data-step-icon="brain"]'), 'Thinking step must use Lucide brain icon');
    assert.ok(container.querySelector('.fg-think-body [data-step-icon="database"]'), 'DataHub MCP step must use Lucide database icon');

    // 5b. Composer stays editable with steer placeholder; clicking blue queue button queues follow-up pill with ↑ 立即发送 / ✎ / ×
    const textarea = container.querySelector('#fingpt-question');
    assert.equal(
      textarea.getAttribute('data-placeholder') || textarea.getAttribute('placeholder'),
      '运行中，可输入补充要求随时纠偏…',
    );
    const queueAddBtn = container.querySelector('[data-queue-add="true"][data-send-state="queue"]');
    assert.ok(queueAddBtn, 'Blue queue button must render while running with non-empty draft');
    queueAddBtn.click();
    await flush(60);
    assert.equal(uiSteerCalls.length, 0, 'Queuing while running must NOT abruptly interrupt current turn');
    let queueCard = container.querySelector('[data-queue-card="true"]');
    assert.ok(queueCard, 'Queued follow-up card must render above composer');
    assert.match(queueCard.textContent, /请补充自由现金流敏感性/);

    // Edit restores queued item back into composer
    const queueEditBtn = container.querySelector('[data-queue-edit="true"]');
    assert.ok(queueEditBtn);
    queueEditBtn.click();
    await flush(60);
    assert.equal(container.querySelector('[data-queue-card="true"]'), null, 'Editing queued item removes card from queue');
    const reQueueBtn = container.querySelector('[data-queue-add="true"][data-send-state="queue"]');
    assert.ok(reQueueBtn, 'Restored draft re-enables blue queue button');
    reQueueBtn.click();
    await flush(60);

    // Immediate send (↑ 立即发送) triggers steerTurn right away
    const steerBtn = container.querySelector('[data-queue-send-now="true"][data-steer-turn="true"]');
    assert.ok(steerBtn, 'Queued card must provide ↑ 立即发送 immediate steer trigger');
    steerBtn.click();
    await flush(80);
    assert.equal(uiSteerCalls.length, 1);
    assert.equal(uiSteerCalls[0].instruction, '请补充自由现金流敏感性');
    assert.equal(container.querySelector('[data-queue-card="true"]'), null, 'Immediate send removes card from queue');

    // 5c. Inline Figure Audit Bar renders 放大原图, 查看数据, 查看脚本 and opens fullscreen modal for CSV & PY
    const auditBar = container.querySelector('[data-figure-audit]');
    assert.ok(auditBar, 'Inline chart must render institutional audit strip');
    assert.ok(auditBar.querySelector('[data-figure-action="zoom"]'));
    const dataBtn = auditBar.querySelector('[data-figure-action="data"]');
    const scriptBtn = auditBar.querySelector('[data-figure-action="script"]');
    assert.ok(dataBtn);
    assert.ok(scriptBtn);
    dataBtn.click();
    await flush(80);
    assert.ok(previewedPaths.includes('artifacts/valuation_metrics.csv'));
    const csvModal = container.querySelector('.fg-file-preview-modal[open]');
    assert.ok(csvModal);
    assert.match(csvModal.textContent, /600519\.SH/);
    scriptBtn.click();
    await flush(80);
    assert.ok(previewedPaths.includes('artifacts/analyze_comparison.py'));
    assert.match(container.querySelector('.fg-file-preview-modal[open]').textContent, /matplotlib/);

    // 5d. Clicking [S1] citation switches to 来源 and highlights [data-source-index="1"]; bold **600519.SH** renders as clickable link inside <strong> (#185)
    const boldTickerLink = container.querySelector('.fg-assistant strong a[href="#/assets?asset=600519.SH&view=overview"]');
    assert.ok(boldTickerLink, 'Bold **600519.SH** must render as clickable link inside <strong> without raw markdown brackets');
    assert.equal(boldTickerLink.textContent, '600519.SH');
    const mcpRows = await terminal.queryRows('ds-1');
    assert.equal(mcpRows[0].price, 1526.75, 'queryRows must allow DataHub dataset_id stored on d.sources (#185)');

    const citationLink = container.querySelector('.fg-assistant a[href="#fg-source-1"]');
    assert.ok(citationLink);
    citationLink.click();
    await flush(60);
    const sourceCard = container.querySelector('[data-source-index="1"]');
    assert.ok(sourceCard, 'Source card must carry data-source-index attribute');
    assert.equal(sourceCard.getAttribute('data-active'), 'true');

    // 5e. Model Picker hides transitional built-in rail tab when legacyEnginesEnabled=false
    const pickerTrigger = container.querySelector('.fg-picker-trigger');
    assert.ok(pickerTrigger);
    pickerTrigger.removeAttribute('disabled');
    pickerTrigger.disabled = false;
    // Render idle home state to open picker cleanly
    const idleDetail = { ...detail, status: 'completed', active_turn_id: null, can_cancel: false };
    const idleState = { ...state, detail: idleDetail, draft: '' };
    const idleTerminal = terminalModel({
      api: {},
      controller: { state: idleState, setDraft() {}, cancel: async () => {} },
      catalog: { ...fullCatalog, harnessSessions: [idleDetail] },
      safeLog() {},
      answerFeedback: new Map(),
    });
    idleTerminal.skills = async () => [];
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state: idleState, route, detail: idleDetail, catalog: fullCatalog, terminal: idleTerminal }),
    });
    await flush(80);
    container.querySelector('.fg-picker-trigger').click();
    await flush(60);
    assert.equal(container.querySelector('[data-rail-tab="builtin"]'), null, 'Transitional built-in rail tab must be hidden when legacyEnginesEnabled=false');

  } finally {
    wb?.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: { page: 'market' } }),
      rail: primaryRailModel({ route: { page: 'market' } }),
      page: '',
    });
    env.cleanup();
  }
});

test('FinGPT T3-Code queued follow-ups FIFO auto-send, cancel retention, and clean compareMode wiring', async () => {
  if (!fs.existsSync(shellDistEntry)) return;
  const env = createDomEnv('#/fingpt?view=ask&session=ext-queue-1&harness=1');
  let wb;
  try {
    const shell = await import('../../app/research_web/ui/shell-dist/shell.js');
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    wb = shell.createWorkbench(container);

    const route = { page: 'fingpt', terminal: true, sessionId: 'ext-queue-1' };
    const fullCatalog = {
      harnesses: {
        items: [
          {
            id: 'codex',
            name: 'Codex',
            available: true,
            status: 'ready',
            default_model: 'gpt-5.3-codex',
            models: [{ id: 'gpt-5.3-codex', label: 'GPT-5.3 Codex' }],
          },
        ],
      },
      sessions: [],
      harnessSessions: [],
      legacyEnginesEnabled: false,
      defaultModel: 'codex:gpt-5.3-codex',
      models: [{ value: 'codex:gpt-5.3-codex', label: 'GPT-5.3 Codex', group: 'Codex' }],
    };

    const baseDetail = {
      id: 'ext-queue-1',
      session_family: 'external_harness',
      harness_id: 'codex',
      model: 'gpt-5.3-codex',
      title: '队列与对比测试',
      status: 'running',
      active_turn_id: 'turn-run-1',
      can_cancel: true,
      mode: 'agent',
      turns: [
        {
          turn_id: 'turn-legacy-0',
          round_number: 1,
          question:
            '对比茅台和五粮液\n\n[横向对比工作流] 请严格输出：(1) 标准化横向对比表（覆盖核心财务/估值/增长）。',
          answer: '历史对比结论。',
          status: 'completed',
          mode: 'quick',
          turn_meta: {
            turn_id: 'turn-legacy-0',
            harness_id: 'codex',
            model: 'gpt-5.3-codex',
            status: 'completed',
            compare_mode: true,
          },
        },
      ],
      messages: [
        {
          id: 'u-legacy-0',
          role: 'user',
          text: '对比茅台和五粮液\n\n[横向对比工作流] 请严格输出：(1) 标准化横向对比表（覆盖核心财务/估值/增长）。',
          turn_id: 'turn-legacy-0',
          turn_meta: {
            turn_id: 'turn-legacy-0',
            harness_id: 'codex',
            model: 'gpt-5.3-codex',
            status: 'completed',
            compare_mode: true,
          },
        },
        {
          id: 'a-legacy-0',
          role: 'assistant',
          text: '历史对比结论。',
          turn_id: 'turn-legacy-0',
          turn_meta: {
            turn_id: 'turn-legacy-0',
            harness_id: 'codex',
            model: 'gpt-5.3-codex',
            status: 'completed',
            compare_mode: true,
          },
        },
      ],
      sources: [],
      workspace_files: [],
      input_files: [],
      artifact_files: [],
      user_notes: { content: '', inject_to_context: true, updated_at: 0 },
      ai_notes: [],
      organization: { archived: false, topic: '' },
      quality_summary: { status: 'unknown', issues: [] },
    };

    const sentTurns = [];
    const makeTerminal = (detailObj, draftText = '') => {
      const state = {
        route,
        detail: detailObj,
        draft: draftText,
        researchDepth: detailObj.mode === 'agent' ? 'agent' : 'quick',
        researchAsOf: '',
        busy: false,
        loading: false,
        error: '',
        model: 'codex:gpt-5.3-codex',
        harness: 'codex',
        attachments: [],
        sessionId: detailObj.id,
        accountNamespace: 'default',
      };
      const term = terminalModel({
        api: {},
        controller: { state, setDraft() {}, cancel: async () => {} },
        catalog: { ...fullCatalog, harnessSessions: [detailObj] },
        safeLog() {},
        answerFeedback: new Map(),
      });
      term.skills = async () => [];
      term.m2 = {
        listSkills: async () => [],
        searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
        updateContext: async () => ({}),
        saveUserNotes: async () => ({}),
        excerptToNotes: async () => ({}),
        deleteInputFile: async () => ({}),
        notesExportUrl: () => '',
        listFolders: async () => [],
        searchSessions: async () => ({ total: 0, items: [] }),
      };
      term.m3 = {
        resumeStream: (opts) => ({ close() {}, getLastSeq: () => opts?.afterSeq || 0 }),
        steerTurn: async () => ({ lastSeq: 1, status: 'completed' }),
      };
      term.send = async (question, opts) => {
        sentTurns.push({ question, opts });
      };
      return { state, term };
    };

    // 1. Mount running session with long draft and queue 2 items; verify legacy [横向对比工作流] is stripped in bubble & rail
    const longFollowUp =
      '第一条排队跟进：请进一步拆解高端白酒近五年现金流与分红率变化，并对比渠道库存周期影响因素';
    let ctx = makeTerminal(baseDetail, longFollowUp);
    const paint = (c, d, r = route) => {
      wb.paint({
        className: 'app-shell',
        topbar: topbarModel({ route: r }),
        rail: primaryRailModel({ route: r }),
        page: '',
        fingpt: fingptWorkspaceModel({ state: c.state, route: r, detail: d, catalog: fullCatalog, terminal: c.term }),
      });
    };
    paint(ctx, baseDetail);
    await flush(80);

    const legacyBubble = container.querySelector('.fg-user');
    assert.ok(legacyBubble);
    assert.doesNotMatch(legacyBubble.textContent, /\[横向对比工作流\]/, 'Legacy compare boilerplate must be stripped in user bubble');
    assert.match(legacyBubble.textContent, /对比茅台和五粮液/);

    // Queue item #1 (long text -> renders expand chevron)
    container.querySelector('[data-queue-add="true"][data-send-state="queue"]').click();
    await flush(60);
    assert.equal(container.querySelectorAll('[data-queue-card="true"]').length, 1);
    const expandBtn = container.querySelector('[data-queue-expand="true"]');
    assert.ok(expandBtn, 'Long queued message must render expand chevron');
    expandBtn.click();
    await flush(40);
    assert.equal(expandBtn.getAttribute('aria-expanded'), 'true');

    // Queue item #2 by painting draft #2 while still running
    ctx = makeTerminal(baseDetail, '第二条排队跟进：补充估值分位');
    paint(ctx, baseDetail);
    await flush(60);
    container.querySelector('[data-queue-add="true"][data-send-state="queue"]').click();
    await flush(60);
    assert.equal(container.querySelectorAll('[data-queue-card="true"]').length, 2);

    // Remove item #2 via ×
    const removeBtns = container.querySelectorAll('[data-queue-remove="true"]');
    removeBtns[1].click();
    await flush(50);
    assert.equal(container.querySelectorAll('[data-queue-card="true"]').length, 1);

    // 2. Cancelled transition must NOT auto-fire and must keep queued card intact
    const cancelledDetail = { ...baseDetail, status: 'cancelled', active_turn_id: null, can_cancel: false };
    ctx = makeTerminal(cancelledDetail, '');
    paint(ctx, cancelledDetail);
    await flush(80);
    assert.equal(sentTurns.length, 0, 'Cancelled turn must NOT auto-dequeue');
    assert.equal(container.querySelectorAll('[data-queue-card="true"]').length, 1, 'Queued card stays intact after stop/cancel');

    // 3. Re-enter running then complete naturally -> FIFO auto-sends queued item #1
    ctx = makeTerminal(baseDetail, '');
    paint(ctx, baseDetail);
    await flush(60);
    const completedDetail = { ...baseDetail, status: 'completed', active_turn_id: null, can_cancel: false };
    ctx = makeTerminal(completedDetail, '');
    paint(ctx, completedDetail);
    await flush(100);
    assert.equal(sentTurns.length, 1, 'Natural completion must FIFO auto-send first queued item');
    assert.equal(sentTurns[0].question, longFollowUp);
    assert.equal(container.querySelectorAll('[data-queue-card="true"]').length, 0, 'Auto-sent item removed from queue');

    // 4. Editing legacy compare turn restores clean prose + activates compareMode (and disables deepResearch) + shows compare placeholder
    const editBtn = container.querySelector('[data-user-edit="true"]');
    assert.ok(editBtn);
    editBtn.click();
    await flush(60);
    assert.ok(container.querySelector('[data-compare-mode-chip="true"]'), 'Editing compare turn restores 横向对比 chip');
    assert.equal(container.querySelector('[data-deep-research-chip="true"]'), null, 'Enabling compareMode turns off deepResearch');
    const editor = container.querySelector('#fingpt-question');
    assert.equal(
      editor.getAttribute('data-placeholder') || editor.getAttribute('placeholder'),
      '横向对比模式：用 @ 选中 2 只及以上标的，或补充对比维度…',
    );
    assert.doesNotMatch(editor.textContent || '', /\[横向对比工作流\]/, 'Edited compare turn strips legacy boilerplate');

    // Submitting compareMode sends clean prose with compareMode: true (zero boilerplate)
    const sendBtn = container.querySelector('.fg-send-btn[data-send-state="ready"]');
    assert.ok(sendBtn);
    sendBtn.click();
    await flush(80);
    assert.equal(sentTurns.length, 2);
    assert.equal(sentTurns[1].question, '对比茅台和五粮液');
    assert.equal(sentTurns[1].opts?.compareMode, true);
    assert.equal(sentTurns[1].opts?.planFirst, undefined, 'Compare mode must NOT trigger planFirst');

    // 5. Session switch resets active compareMode cleanly (no cross-session leak)
    editBtn.click();
    await flush(40);
    assert.ok(container.querySelector('[data-compare-mode-chip="true"]'));
    const otherDetail = { ...completedDetail, id: 'ext-queue-2', title: '另一会话', messages: [], turns: [] };
    const otherRoute = { page: 'fingpt', terminal: true, sessionId: 'ext-queue-2' };
    ctx = makeTerminal(otherDetail, '');
    paint(ctx, otherDetail, otherRoute);
    await flush(60);
    assert.equal(container.querySelector('[data-compare-mode-chip="true"]'), null, 'Switching session resets compareMode');
  } finally {
    wb?.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: { page: 'market' } }),
      rail: primaryRailModel({ route: { page: 'market' } }),
      page: '',
    });
    env.cleanup();
  }
});
