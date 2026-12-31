import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import { legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import { secondaryEntries } from '../../app/research_web/ui/module-navigation.mjs';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const read = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');

function installDomHarness() {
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
    ResizeObserver: globalThis.ResizeObserver,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
    localStorage: globalThis.localStorage,
    sessionStorage: globalThis.sessionStorage,
    fetch: globalThis.fetch,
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
    }
    preventDefault() {
      if (this.cancelable) this.defaultPrevented = true;
    }
    stopPropagation() {
      this._stopped = true;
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
    get previousSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx > 0 ? this.parentNode.childNodes[idx - 1] || null : null;
    }
    get isConnected() {
      let cur = this;
      while (cur) {
        if (cur === this.ownerDocument?.documentElement || cur === this.ownerDocument) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this.nodeValue ?? '';
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(val) {
      for (const child of this.childNodes) child.parentNode = null;
      this.childNodes = [];
      const text = val == null ? '' : String(val);
      if (text !== '') this.appendChild(this.ownerDocument.createTextNode(text));
    }
    appendChild(child) {
      if (child.nodeType === 11) {
        for (const item of [...child.childNodes]) this.appendChild(item);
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
        for (const item of [...child.childNodes]) this.insertBefore(item, ref);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      if (idx === -1) return this.appendChild(child);
      child.parentNode = this;
      child.ownerDocument = this.ownerDocument;
      this.childNodes.splice(idx, 0, child);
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
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, new Set());
      this._listeners.get(type).add(fn);
    }
    removeEventListener(type, fn) {
      this._listeners.get(type)?.delete(fn);
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      const chain = [];
      let cur = this;
      while (cur) {
        chain.push(cur);
        cur = cur.parentNode;
      }
      if (this.ownerDocument?.defaultView && !chain.includes(this.ownerDocument.defaultView)) {
        chain.push(this.ownerDocument.defaultView);
      }
      for (const node of chain) {
        event.currentTarget = node;
        const listeners = node._listeners?.get(event.type);
        if (listeners) {
          for (const fn of [...listeners]) fn.call(node, event);
        }
        const prop = node[`on${event.type}`];
        if (typeof prop === 'function') prop.call(node, event);
        if (!event.bubbles || event._stopped) break;
      }
      return !event.defaultPrevented;
    }
  }

  class FakeElement extends FakeNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase());
      this.tagName = this.nodeName;
      this.ownerDocument = ownerDocument;
      this.attributes = new Map();
      this.style = {};
      this.dataset = {};
      this._value = '';
      this._checked = false;
      this.disabled = false;
      this.hidden = false;
      this.open = false;
      this.inert = false;
      this.selected = false;
      this.tabIndex = 0;
      this.classList = {
        add: (...names) => {
          const cur = new Set((this.className || '').split(/\s+/).filter(Boolean));
          for (const n of names) if (n) cur.add(n);
          this.className = [...cur].join(' ');
        },
        remove: (...names) => {
          const cur = new Set((this.className || '').split(/\s+/).filter(Boolean));
          for (const n of names) cur.delete(n);
          this.className = [...cur].join(' ');
        },
        contains: (name) => (this.className || '').split(/\s+/).filter(Boolean).includes(name),
      };
    }
    get children() {
      return this.childNodes.filter((c) => c.nodeType === 1);
    }
    get options() {
      return this.tagName === 'SELECT' ? this.querySelectorAll('option') : undefined;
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
      this.attributes.set('class', String(v ?? ''));
    }
    get value() {
      if (this.tagName === 'SELECT' && this._value === '') {
        const firstOpt = this.querySelector('option');
        return firstOpt ? firstOpt.value : '';
      }
      return this._value;
    }
    set value(v) {
      this._value = v == null ? '' : String(v);
      this.attributes.set('value', this._value);
    }
    get checked() {
      return this._checked;
    }
    set checked(v) {
      this._checked = Boolean(v);
    }
    setAttribute(name, value) {
      const key = String(name);
      const val = String(value);
      this.attributes.set(key, val);
      if (key.startsWith('data-')) {
        const camel = key.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = val;
      }
      if (key === 'value') this._value = val;
      if (key === 'checked') this._checked = true;
    }
    getAttribute(name) {
      return this.attributes.has(name) ? this.attributes.get(name) : null;
    }
    hasAttribute(name) {
      return this.attributes.has(name);
    }
    removeAttribute(name) {
      this.attributes.delete(name);
    }
    getBoundingClientRect() {
      return { top: 40, left: 0, right: 48, bottom: 80, width: 48, height: 40 };
    }
    matches(selector) {
      return selector.split(',').some((part) => {
        const tokens = part.trim().split(/\s+/).filter(Boolean);
        if (!tokens.length) return false;
        if (!matchSimple(this, tokens[tokens.length - 1])) return false;
        let cur = this.parentElement;
        for (let i = tokens.length - 2; i >= 0; i -= 1) {
          while (cur && !matchSimple(cur, tokens[i])) {
            cur = cur.parentElement;
          }
          if (!cur) return false;
          cur = cur.parentElement;
        }
        return true;
      });
    }
    closest(selector) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (cur.matches(selector)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(selector) {
      const out = [];
      const visit = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (child.matches(selector)) out.push(child);
            visit(child);
          }
        }
      };
      visit(this);
      return out;
    }
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] || null;
    }
    focus() {
      this.ownerDocument.activeElement = this;
    }
    click() {
      this.dispatchEvent(new FakeEvent('click', { bubbles: true, cancelable: true }));
    }
    scrollIntoView() {}
    set innerHTML(html) {
      for (const child of this.childNodes) child.parentNode = null;
      this.childNodes = [];
      if (html) this.appendChild(this.ownerDocument.createTextNode(String(html)));
    }
    get innerHTML() {
      return this.textContent;
    }
  }

  class FakeDocument extends FakeNode {
    constructor() {
      super(9, '#document');
      this.ownerDocument = this;
      this.documentElement = new FakeElement('html', this);
      this.body = new FakeElement('body', this);
      this.head = new FakeElement('head', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.activeElement = this.body;
      this.defaultView = null;
    }
    createDocumentFragment() {
      const frag = new FakeNode(11, '#document-fragment');
      frag.ownerDocument = this;
      return frag;
    }
    createElement(tag) {
      return new FakeElement(tag, this);
    }
    createElementNS(_ns, tag) {
      return new FakeElement(tag, this);
    }
    createTextNode(text) {
      const node = new FakeNode(3, '#text');
      node.nodeValue = String(text);
      node.ownerDocument = this;
      return node;
    }
    createComment(text) {
      const node = new FakeNode(8, '#comment');
      node.nodeValue = String(text);
      node.ownerDocument = this;
      return node;
    }
    querySelectorAll(sel) {
      return this.documentElement.querySelectorAll(sel);
    }
    querySelector(sel) {
      return this.documentElement.querySelector(sel);
    }
  }

  const makeStorage = () => {
    const map = new Map();
    return {
      getItem: (k) => (map.has(k) ? map.get(k) : null),
      setItem: (k, v) => map.set(k, String(v)),
      removeItem: (k) => map.delete(k),
      clear: () => map.clear(),
    };
  };

  const doc = new FakeDocument();
  const localStore = makeStorage();
  const sessionStore = makeStorage();
  const win = {
    document: doc,
    innerHeight: 900,
    innerWidth: 1440,
    Node: FakeNode,
    Element: FakeElement,
    HTMLElement: FakeElement,
    SVGElement: FakeElement,
    HTMLIFrameElement: FakeElement,
    HTMLInputElement: FakeElement,
    HTMLTextAreaElement: FakeElement,
    HTMLSelectElement: FakeElement,
    HTMLDialogElement: FakeElement,
    HTMLCanvasElement: FakeElement,
    location: { origin: 'http://127.0.0.1:18088', hash: '#/reports' },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener(type, fn) {
      doc.addEventListener(type, fn);
    },
    removeEventListener(type, fn) {
      doc.removeEventListener(type, fn);
    },
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
    requestAnimationFrame: (fn) => globalThis.setTimeout(fn, 0),
    cancelAnimationFrame: (id) => globalThis.clearTimeout(id),
    localStorage: localStore,
    sessionStorage: sessionStore,
    Event: FakeEvent,
    CustomEvent: FakeEvent,
    KeyboardEvent: FakeEvent,
  };
  doc.defaultView = win;

  Object.assign(globalThis, {
    window: win,
    document: doc,
    Node: FakeNode,
    Element: FakeElement,
    HTMLElement: FakeElement,
    SVGElement: FakeElement,
    HTMLIFrameElement: FakeElement,
    HTMLInputElement: FakeElement,
    HTMLTextAreaElement: FakeElement,
    HTMLSelectElement: FakeElement,
    HTMLDialogElement: FakeElement,
    HTMLCanvasElement: FakeElement,
    Event: FakeEvent,
    CustomEvent: FakeEvent,
    KeyboardEvent: FakeEvent,
    ResizeObserver: class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
    requestAnimationFrame: win.requestAnimationFrame,
    cancelAnimationFrame: win.cancelAnimationFrame,
    localStorage: localStore,
    sessionStorage: sessionStore,
  });

  return {
    doc,
    win,
    localStore,
    sessionStore,
    restore() {
      for (const [k, v] of Object.entries(prev)) {
        if (v === undefined) delete globalThis[k];
        else globalThis[k] = v;
      }
    },
  };
}

test('Phase R-1 IA cleanup: removes legacy 4-item Reports hover submenu and silently maps legacy hashes', () => {
  const railSrc = read('app/research_web/ui_frontend/src/PrimaryRail.tsx');
  const topbarSrc = read('app/research_web/ui_frontend/src/Topbar.tsx');

  // Wave 10: Reports Dock is a single clean direct entry (#/reports); #/reports?view=local stays on in-page tabs.
  const reportsBlock = railSrc.match(/page:\s*'reports'[\s\S]*?page:\s*'delivery'/)?.[0] || '';
  assert.ok(reportsBlock.includes("title: '报告'"));
  assert.match(reportsBlock, /href:\s*'#\/reports'/);
  assert.doesNotMatch(reportsBlock, /href:\s*'#\/reports\?view=local'/);
  assert.doesNotMatch(reportsBlock, /工作台|固定报告|报告库|模板库/);

  // module-navigation.mjs no longer exposes legacy 4-item reports sidebar
  const entries = secondaryEntries(parseRoute('#/reports'));
  assert.deepEqual(
    entries.map((item) => [item.id, item.label, item.href, item.active]),
    [
      ['reports', '我的报告', '#/reports', true],
      ['team', '团队报告', '#/reports?view=team', false],
      ['local', '本机报告', '#/reports?view=local', false],
      ['templates', '模板与规则', '#/reports?view=templates', false],
      ['library', '观点复盘', '#/reports?view=library', false],
    ],
  );
  for (const legacyLabel of ['工作台', '固定报告', '报告库', '模板库']) {
    assert.equal(entries.some((item) => item.label === legacyLabel), false);
  }

  // Topbar QUICK_COMMANDS removes legacy 4 entries and uses 报告 / 模板与复盘
  const quickBlock = topbarSrc.match(/const QUICK_COMMANDS[\s\S]*?^\];/m)?.[0] || '';
  assert.doesNotMatch(quickBlock, /id:\s*'reports-workflows'/);
  assert.doesNotMatch(quickBlock, /id:\s*'reports-library'/);
  assert.doesNotMatch(quickBlock, /label:\s*'固定报告'/);
  assert.doesNotMatch(quickBlock, /label:\s*'报告库'/);
  assert.doesNotMatch(quickBlock, /label:\s*'模板库'/);
  assert.match(quickBlock, /id:\s*'reports',\s*label:\s*'报告'/);
  assert.match(quickBlock, /id:\s*'reports-templates',\s*label:\s*'模板与复盘'/);

  // Legacy path hashes silently map to canonical top tabs with zero dead links
  assert.equal(legacyRouteTarget('#/reports/library'), '#/reports?view=library');
  assert.equal(legacyRouteTarget('#/reports/templates'), '#/reports?view=templates');
  assert.equal(legacyRouteTarget('#/reports/workflows'), '#/reports?view=workflows');
  assert.equal(legacyRouteTarget('#/reports/desk'), '#/reports');
  assert.equal(legacyRouteTarget('#/reports/local'), '#/reports?view=local');
  assert.equal(legacyRouteTarget('#/reports/team'), '#/reports?view=team');
  assert.equal(legacyRouteTarget('#/reports/huaan-etf-weekly'), null);

  // Direct parseRoute also maps legacy segments without treating them as missing projectIds
  assert.equal(parseRoute('#/reports/library').reportProjectId, null);
  assert.equal(parseRoute('#/reports/library').reportView, 'library');
  assert.equal(parseRoute('#/reports/templates').reportProjectId, null);
  assert.equal(parseRoute('#/reports/templates').reportView, 'templates');
  assert.equal(parseRoute('#/reports/workflows').reportProjectId, null);
  assert.equal(parseRoute('#/reports/workflows').reportView, 'workflows');
  assert.equal(parseRoute('#/reports/huaan-etf-weekly').reportProjectId, 'huaan-etf-weekly');
});

test('Phase R-1 CSS contract: Reports top toolbar overrides sticky column stack to strict single-row left-right alignment with 0 token violations', () => {
  const reportsCss = read('app/research_web/ui_frontend/src/styles/reports.css');
  const cssNoComments = reportsCss.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.match(
    cssNoComments,
    /#app\s+\.app-shell\s+#main\s+\.rwb-reports-workspace\s*>\s*\.rwb-sticky-page-head\.rwb-rep-top-bar\s*\{[^}]*flex-direction:\s*row;[^}]*flex-wrap:\s*nowrap;[^}]*justify-content:\s*space-between;/s,
  );
  assert.match(cssNoComments, /\.rwb-rep-top-left\s*\{[^}]*flex-wrap:\s*nowrap;/s);
  assert.match(cssNoComments, /\.rwb-rep-top-right\s*\{[^}]*flex-wrap:\s*nowrap;/s);
  assert.match(cssNoComments, /\.rwb-rd-period-retry\s*\{/);

  const barePx = [...cssNoComments.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `reports.css must have 0 bare px > 3px: ${barePx.join(', ')}`);
  const bareHex = [...cssNoComments.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `reports.css must have 0 bare hex literals: ${bareHex.join(', ')}`);
});

test('Phase R-1 runtime via shell-dist: tab rename, single-row toolbar, error dedup/Chinese mapping, resilient rows, and 1-hop studio entry', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js not built');
    return;
  }

  const bundle = await import(pathToFileURL(shellDistEntry).href);
  const { primaryRailModel } = await import(
    pathToFileURL(path.join(rootDir, 'app/research_web/ui/shell.mjs')).href
  );
  const { reportsWorkspaceModel, topbarModel } = await import(
    pathToFileURL(path.join(rootDir, 'app/research_web/ui/shell-bridge.mjs')).href
  );

  // 1. Chinese error mapping & deduplication helpers
  assert.equal(typeof bundle.humanizeReportError, 'function');
  assert.equal(typeof bundle.mergeReportErrors, 'function');

  const storeErr = bundle.humanizeReportError('account_store_failed');
  assert.match(storeErr.message, /存储|繁忙|重试/);
  assert.doesNotMatch(storeErr.message, /account_store_failed/);

  const http503Err = bundle.humanizeReportError({ status: 503, message: 'Service Unavailable' });
  assert.match(http503Err.message, /503|繁忙|重试/);
  assert.doesNotMatch(http503Err.message, /Service Unavailable/);

  const unavailErr = bundle.humanizeReportError('report_workflows_unavailable');
  assert.match(unavailErr.message, /不可用|重试/);
  assert.doesNotMatch(unavailErr.message, /report_workflows_unavailable/);

  const netErr = bundle.humanizeReportError(new TypeError('Failed to fetch'));
  assert.match(netErr.message, /网络|未响应|重试/);
  assert.doesNotMatch(netErr.message, /Failed to fetch/);

  const rawCodeErr = bundle.humanizeReportError('unexpected_raw_snake_code');
  assert.match(rawCodeErr.message, /失败|重试/);
  assert.doesNotMatch(rawCodeErr.message, /unexpected_raw_snake_code/);

  const mergedSame = bundle.mergeReportErrors([
    'account_store_failed',
    { code: 'account_store_failed', message: 'account_store_failed', status: 503 },
  ]);
  assert.equal(mergedSame, storeErr.message);

  // 2. Mounted DOM verification: error dedup + resilient rows + tab rename + single-row toolbar + 1-hop studio
  const env = installDomHarness();
  const flush = () => new Promise((r) => setTimeout(r, 15));
  const baseShell = (hash) => ({
    className: 'app-shell',
    topbar: topbarModel({
      route: { page: 'reports', raw: hash },
      page: 'reports',
      runtime: { connected: true, credential_configured: true },
      account: { id: 'acct-1', username: 'alice', role: 'admin', primary: true },
    }),
    rail: primaryRailModel({
      route: { page: 'reports' },
      account: { id: 'acct-1', username: 'alice', role: 'admin', primary: true },
      runtime: { connected: true, credential_configured: true },
    }),
    sidebar: null,
    context: null,
    overlays: '',
    preserveFinGPT: false,
    appearance: null,
  });

  try {
    let periodsFetchCount = 0;
    let periodsMode = 'fail503';
    let workspaceRefreshCount = 0;

    globalThis.fetch = async (url) => {
      const u = String(url);
      if (u.includes('/report-runs/editor/periods')) {
        periodsFetchCount += 1;
        if (periodsMode === 'fail503') {
          return {
            ok: false,
            status: 503,
            text: async () =>
              JSON.stringify({
                error: { code: 'account_store_failed', message: 'account_store_failed' },
              }),
          };
        }
        return {
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              items: [
                {
                  id: 'a'.repeat(32),
                  workflow: 'huaan-etf-weekly',
                  period: '2026-W52',
                  updated: 1798200000,
                  status: 'awaiting_review',
                  final: 'draft',
                  missing: [],
                  notes: '本周 ETF 资金净流入跟踪',
                  artifacts: ['华安ETF周报.docx'],
                  editable: true,
                },
              ],
            }),
        };
      }
      return { ok: true, status: 200, text: async () => JSON.stringify({}) };
    };

    const host = env.doc.createElement('div');
    env.doc.body.appendChild(host);
    const wb = bundle.createWorkbench(host);

    const sampleProjects = [
      {
        id: 'huaan-etf-weekly',
        name: '华安ETF周报',
        status: 'enabled',
        current_version: 6,
        delivery_formats: ['docx'],
        is_due: false,
      },
      {
        id: 'cyb50-weekly',
        name: '创业板50周报',
        status: 'enabled',
        current_version: 3,
        delivery_formats: ['docx'],
        is_due: false,
        latest_run: {
          id: 'b'.repeat(32),
          status: 'awaiting_review',
          period_label: '2026-W51',
          updated_at: 1798100000,
        },
      },
    ];

    // Scenario A: Both workspace and /editor/periods hit 503 account_store_failed on cold start
    globalThis.__RWB_USER_ID__ = 'r1-test-cold-start';
    wb.paint({
      ...baseShell('#/reports'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports'),
        reportWorkspace: {
          allowed: true,
          items: sampleProjects,
          error: 'account_store_failed',
        },
        callbacks: {
          onRefresh: () => {
            workspaceRefreshCount += 1;
          },
        },
      }),
    });
    await flush();

    // Wave 10: single-item Reports Dock is a direct link without a redundant hover flyout.
    const railReportsBtn = host.querySelector('.rwb-dock-modules a[href="#/reports"]');
    assert.ok(railReportsBtn, 'PrimaryRail must render direct #/reports link');
    assert.equal(railReportsBtn.getAttribute('aria-label'), '报告');
    assert.equal(railReportsBtn.getAttribute('aria-expanded'), null);

    // Top bar is pure 1-page homepage (inline status filters on left, no "资产" or "模板与复盘" tab), with search, filter, view toggle, more tools (...), and create
    const topBar = host.querySelector('[data-report-top-bar]');
    assert.ok(topBar, 'Reports top bar must render');
    const statusTabs = topBar.querySelector('[data-report-status-tabs]');
    assert.ok(statusTabs, 'Reports top bar must render inline status filter group');
    assert.match(statusTabs.textContent, /全部/);
    assert.match(statusTabs.textContent, /待处理/);
    assert.equal(topBar.querySelectorAll('[role="tab"]').length, 0);
    assert.equal(topBar.textContent.includes('资产'), false);
    assert.ok(topBar.querySelector('.rwb-rep-top-right [data-report-search-trigger]'));
    assert.ok(topBar.querySelector('.rwb-rep-top-right [data-report-filter-menu]'));
    assert.ok(topBar.querySelector('.rwb-rep-top-right [data-report-view-toggle]'));
    assert.ok(topBar.querySelector('.rwb-rep-top-right [data-report-more-trigger]'));
    assert.ok(topBar.querySelector('.rwb-rep-top-right [data-report-unified-create]'));

    // Error deduplication: EXACTLY ONE Chinese error StatusBanner (never 2, never raw account_store_failed)
    const dangerBanners = host.querySelectorAll('.rwb-status[data-tone="danger"]');
    assert.equal(dangerBanners.length, 1, 'Workspace + Desk errors must deduplicate into ONE single StatusBanner');
    assert.equal(host.querySelectorAll('[data-report-error-banner]').length, 1);
    assert.doesNotMatch(dangerBanners[0].textContent, /account_store_failed/);
    assert.match(dangerBanners[0].textContent, /繁忙|重试/);

    // Resilient list rendering: row without known period shows "期次加载失败 · 点击重试" (NOT "-" or "点击进入工作室或派发首期")
    const huaanRow = host.querySelector('[data-report-stream-row="huaan-etf-weekly"]');
    assert.ok(huaanRow, 'Existing periodic series row must stay visible when periods fetch fails');
    assert.doesNotMatch(huaanRow.textContent, /点击进入工作室或派发首期/);
    assert.doesNotMatch(huaanRow.textContent, /待首期/);
    const retryRowBtn = huaanRow.querySelector('[data-retry-periods]');
    assert.ok(retryRowBtn, 'Affected row must render explicit retry control');
    assert.match(retryRowBtn.textContent, /期次加载失败 · 点击重试/);

    // Row WITH known project.latestRun preserves known period info ('2026-W51')
    const cybRow = host.querySelector('[data-report-stream-row="cyb50-weekly"]');
    assert.ok(cybRow);
    assert.match(cybRow.textContent, /2026-W51/);
    assert.doesNotMatch(cybRow.textContent, /点击进入工作室或派发首期/);

    // 1-hop studio entry hrefs on both rows
    const huaanLink = huaanRow.querySelector('a.rwb-rd-doc-link');
    assert.match(huaanLink.getAttribute('href') || '', /^#\/reports\/huaan-etf-weekly\?tab=production&view=edit/);
    const cybLink = cybRow.querySelector('a.rwb-rd-doc-link');
    assert.match(cybLink.getAttribute('href') || '', /^#\/reports\/cyb50-weekly\?tab=production&view=edit&run=b{32}/);

    // Clicking unified Retry button triggers BOTH workspace refresh AND periods re-fetch
    const waitForPeriods = (check) => t.waitFor(check, { interval: 5, timeout: 1000 });
    const fetchesBefore = periodsFetchCount;
    const refreshesBefore = workspaceRefreshCount;
    periodsMode = 'ok';
    const bannerRetryBtn = dangerBanners[0].querySelector('[data-refresh-report-workspace]');
    assert.ok(bannerRetryBtn);
    bannerRetryBtn.click();
    await waitForPeriods(() => {
      assert.ok(workspaceRefreshCount > refreshesBefore, 'Unified retry must call workspace onRefresh');
      assert.ok(periodsFetchCount > fetchesBefore, 'Unified retry must re-fetch /editor/periods');
    });

    // After recovery, period '2026-W52' renders and gets cached
    wb.paint({
      ...baseShell('#/reports'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports'),
        reportWorkspace: { allowed: true, items: sampleProjects, error: null },
      }),
    });
    await waitForPeriods(() => {
      assert.equal(host.querySelectorAll('.rwb-status[data-tone="danger"]').length, 0);
      assert.match(
        host.querySelector('[data-report-stream-row="huaan-etf-weekly"]').textContent,
        /2026-W52/,
      );
    });

    // Scenario B: Subsequent 503 failure preserves cached '2026-W52' period info (no degradation to "-")
    periodsMode = 'fail503';
    const moreTriggerBtn = host.querySelector('.rwb-rep-top-right [data-report-more-trigger]');
    assert.ok(moreTriggerBtn, 'More tools popover trigger must render');
    moreTriggerBtn.click();
    await flush();
    const refreshMenuBtn = host.querySelector('.rwb-rep-top-right [data-refresh-report-workspace]');
    assert.ok(refreshMenuBtn, 'More tools popover must provide refresh action');
    const fetchesAfterRecovery = periodsFetchCount;
    refreshMenuBtn.click();
    await waitForPeriods(() => {
      assert.ok(periodsFetchCount > fetchesAfterRecovery, 'Refresh must re-fetch /editor/periods');
      assert.equal(host.querySelectorAll('.rwb-status[data-tone="danger"]').length, 1);
    });
    const huaanAfterFail = host.querySelector('[data-report-stream-row="huaan-etf-weekly"]');
    assert.match(huaanAfterFail.textContent, /2026-W52/, 'Cached period info must survive subsequent 503');
    assert.doesNotMatch(huaanAfterFail.textContent, /点击进入工作室或派发首期/);

    // Scenario B2: Toggle between List and Gallery views cleanly
    const galleryBtn = host.querySelector('[data-report-view-toggle] [data-view-mode="gallery"]');
    assert.ok(galleryBtn, 'Gallery toggle button must render');
    galleryBtn.click();
    await flush();
    assert.ok(host.querySelector('[data-report-view-canvas="gallery"]'), 'Gallery view canvas must render');
    const listBtn = host.querySelector('[data-report-view-toggle] [data-view-mode="list"]');
    listBtn.click();
    await flush();
    assert.ok(host.querySelector('[data-report-view-canvas="list"]'), 'List view canvas must render');

    // Scenario C: Legacy hash #/reports/templates renders secondary tools view cleanly with back button and no dead link
    wb.paint({
      ...baseShell('#/reports/templates'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports/templates'),
        reportWorkspace: { allowed: true, items: sampleProjects },
      }),
    });
    await flush();
    assert.ok(host.querySelector('[data-report-back-home]'), 'Secondary tool view must provide back-to-reports link');
    assert.ok(host.textContent.includes('通用模板'));
    assert.ok(host.textContent.includes('写作规则'));
    assert.ok(host.textContent.includes('观点复盘'));
    assert.equal(host.textContent.includes('报告项目不存在'), false);

    // Scenario D: 1-hop studio entry for known periodic series even before detail finishes loading
    wb.paint({
      ...baseShell('#/reports/huaan-etf-weekly?tab=production&view=edit'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports/huaan-etf-weekly?tab=production&view=edit'),
        reportWorkspace: { allowed: true, items: sampleProjects, detail: null },
      }),
    });
    await flush();
    assert.ok(
      host.querySelector('[aria-label="研报文档工作室"]'),
      'Clicking a known periodic series must enter Document Studio directly in 1 hop',
    );
  } finally {
    delete globalThis.__RWB_USER_ID__;
    env.restore();
  }
});
