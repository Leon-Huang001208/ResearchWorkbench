import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_FRONTEND = path.join(ROOT, 'app/research_web/ui_frontend');
const SHELL_DIST_JS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const SHELL_DIST_CSS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.css');

const OWNED_TSX_FILES = [
  'app/research_web/ui_frontend/src/entry.tsx',
  'app/research_web/ui_frontend/src/workbench.tsx',
  'app/research_web/ui_frontend/src/components/CommandPaletteModal.tsx',
  'app/research_web/ui_frontend/src/components/OnboardingGuideCard.tsx',
  'app/research_web/ui_frontend/src/components/UndoToastHost.tsx',
  'app/research_web/ui_frontend/src/components/CollaborationPanels.tsx',
  'app/research_web/ui_frontend/src/components/WorkspaceErrorBoundary.tsx',
];

function readRel(relPath) {
  return fs.readFileSync(path.join(ROOT, relPath), 'utf8');
}

function createDomShim() {
  const listeners = Symbol('listeners');

  const parseSel = (sel) => {
    const tokens = sel.trim().split(/\s+/).filter(Boolean);
    const matchSimple = (el, partSel) => {
      if (!el || el.nodeType !== 1) return false;
      const parts = partSel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g);
      if (!parts) return false;
      return parts.every((p) => {
        if (p.startsWith('#')) return el.getAttribute('id') === p.slice(1);
        if (p.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(p.slice(1));
        if (p.startsWith('[')) {
          const inner = p.slice(1, -1);
          const eq = inner.indexOf('=');
          if (eq === -1) return el.hasAttribute(inner);
          const attrName = inner.slice(0, eq).trim();
          const attrVal = inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
          return el.getAttribute(attrName) === attrVal;
        }
        return el.tagName.toLowerCase() === p.toLowerCase();
      });
    };
    return (el) => {
      if (!matchSimple(el, tokens[tokens.length - 1])) return false;
      let curr = el;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
        let anc = curr.parentNode;
        while (anc && !matchSimple(anc, tokens[i])) anc = anc.parentNode;
        if (!anc) return false;
        curr = anc;
      }
      return true;
    };
  };

  class DomNode {
    constructor(nodeType, nodeName, ownerDocument) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.ownerDocument = ownerDocument;
      this.parentNode = null;
      this.childNodes = [];
      this[listeners] = new Map();
    }
    get firstChild() {
      return this.childNodes[0] ?? null;
    }
    get nextSibling() {
      const i = this.parentNode?.childNodes.indexOf(this) ?? -1;
      return i >= 0 ? this.parentNode.childNodes[i + 1] ?? null : null;
    }
    get isConnected() {
      let c = this;
      while (c) {
        if (c === this.ownerDocument || c === this.ownerDocument?.documentElement) return true;
        c = c.parentNode;
      }
      return false;
    }
    contains(other) {
      let c = other;
      while (c) {
        if (c === this) return true;
        c = c.parentNode;
      }
      return false;
    }
    appendChild(child) {
      return this.insertBefore(child, null);
    }
    insertBefore(child, ref) {
      if (child.nodeType === 11) {
        for (const item of [...child.childNodes]) this.insertBefore(item, ref);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      if (!ref) this.childNodes.push(child);
      else {
        const i = this.childNodes.indexOf(ref);
        if (i === -1) this.childNodes.push(child);
        else this.childNodes.splice(i, 0, child);
      }
      return child;
    }
    removeChild(child) {
      const i = this.childNodes.indexOf(child);
      if (i !== -1) {
        this.childNodes.splice(i, 1);
        child.parentNode = null;
      }
      return child;
    }
    addEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const key = `${type}:${cap ? 'cap' : 'bub'}`;
      if (!this[listeners].has(key)) this[listeners].set(key, []);
      this[listeners].get(key).push(fn);
    }
    removeEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const list = this[listeners].get(`${type}:${cap ? 'cap' : 'bub'}`);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i !== -1) list.splice(i, 1);
    }
    dispatchEvent(ev) {
      ev.target = ev.target || this;
      if (typeof ev.preventDefault !== 'function') {
        ev.defaultPrevented = false;
        ev.preventDefault = () => {
          ev.defaultPrevented = true;
        };
      }
      if (typeof ev.stopPropagation !== 'function') {
        ev.stopPropagation = () => {
          ev.cancelBubble = true;
        };
      }
      const pathNodes = [];
      let curr = this;
      while (curr) {
        pathNodes.push(curr);
        curr = curr.parentNode;
      }
      for (let i = pathNodes.length - 1; i >= 0; i -= 1) {
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:cap`) || [])]) {
          fn.call(pathNodes[i], ev);
        }
        if (ev.cancelBubble) return true;
      }
      for (let i = 0; i < pathNodes.length; i += 1) {
        if (i > 0 && !ev.bubbles) break;
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:bub`) || [])]) {
          fn.call(pathNodes[i], ev);
        }
        if (ev.cancelBubble) break;
      }
      return true;
    }
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this._data;
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(v) {
      if (this.nodeType === 3 || this.nodeType === 8) {
        this._data = String(v ?? '');
        return;
      }
      for (const c of [...this.childNodes]) this.removeChild(c);
      if (v !== undefined && v !== null && v !== '') {
        this.appendChild(new DomText(String(v), this.ownerDocument));
      }
    }
  }

  class DomText extends DomNode {
    constructor(data, doc) {
      super(3, '#text', doc);
      this._data = String(data ?? '');
    }
    get nodeValue() {
      return this._data;
    }
    set nodeValue(v) {
      this._data = String(v ?? '');
    }
    get data() {
      return this._data;
    }
    set data(v) {
      this._data = String(v ?? '');
    }
  }

  class DomComment extends DomNode {
    constructor(data, doc) {
      super(8, '#comment', doc);
      this._data = String(data ?? '');
    }
  }

  class DomElement extends DomNode {
    constructor(tag, doc, namespaceURI = 'http://www.w3.org/1999/xhtml') {
      super(1, tag.toUpperCase(), doc);
      this.tagName = tag.toUpperCase();
      this.namespaceURI = namespaceURI;
      this.attributes = new Map();
      this.style = {
        setProperty: (k, v) => {
          this.style[k] = v;
        },
        removeProperty: (k) => {
          delete this.style[k];
        },
      };
      this.dataset = {};
      this.disabled = false;
      this.checked = false;
      this.open = false;
      this.hidden = false;
      this.oninput = null;
      this._value = '';
    }
    get className() {
      return this.getAttribute('class') || '';
    }
    set className(v) {
      this.setAttribute('class', v);
    }
    get classList() {
      const getTokens = () => (this.getAttribute('class') || '').split(/\s+/).filter(Boolean);
      return {
        contains: (token) => getTokens().includes(token),
        add: (...tokens) => {
          const next = new Set([...getTokens(), ...tokens]);
          this.setAttribute('class', [...next].join(' '));
        },
        remove: (...tokens) => {
          const next = getTokens().filter((t) => !tokens.includes(t));
          this.setAttribute('class', next.join(' '));
        },
      };
    }
    get type() {
      return this.getAttribute('type') || '';
    }
    set type(v) {
      this.setAttribute('type', v);
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
    get options() {
      return this.querySelectorAll('option');
    }
    getBoundingClientRect() {
      return { top: 0, left: 0, right: 120, bottom: 32, width: 120, height: 32 };
    }
    focus() {
      if (this.ownerDocument) this.ownerDocument.activeElement = this;
    }
    blur() {
      if (this.ownerDocument?.activeElement === this) {
        this.ownerDocument.activeElement = this.ownerDocument.body;
      }
    }
    setAttribute(name, value) {
      const val = String(value);
      this.attributes.set(name, val);
      if (name === 'disabled') this.disabled = true;
      if (name === 'open') this.open = true;
      if (name === 'value') this._value = val;
      if (name.startsWith('data-')) {
        const camel = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[camel] = val;
      }
    }
    removeAttribute(name) {
      this.attributes.delete(name);
      if (name === 'disabled') this.disabled = false;
      if (name === 'open') this.open = false;
      if (name.startsWith('data-')) {
        const camel = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        delete this.dataset[camel];
      }
    }
    getAttribute(name) {
      return this.attributes.has(name) ? this.attributes.get(name) : null;
    }
    hasAttribute(name) {
      return this.attributes.has(name);
    }
    matches(selector) {
      return selector.split(',').some((s) => parseSel(s)(this));
    }
    closest(selector) {
      let curr = this;
      while (curr && curr.nodeType === 1) {
        if (curr.matches(selector)) return curr;
        curr = curr.parentNode;
      }
      return null;
    }
    querySelectorAll(selector) {
      const predicates = selector.split(',').map((s) => parseSel(s));
      const hits = [];
      const walk = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (predicates.some((p) => p(child))) hits.push(child);
            walk(child);
          }
        }
      };
      walk(this);
      return hits;
    }
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] ?? null;
    }
    showModal() {
      this.open = true;
      this.setAttribute('open', '');
    }
    close() {
      this.open = false;
      this.removeAttribute('open');
      this.dispatchEvent({ type: 'close', bubbles: false, cancelable: false });
    }
    click() {
      if (this.disabled) return;
      this.dispatchEvent({ type: 'click', bubbles: true, cancelable: true, button: 0 });
    }
    replaceChildren(...nodes) {
      for (const c of [...this.childNodes]) this.removeChild(c);
      for (const n of nodes) this.appendChild(n);
    }
  }

  class DomDocument extends DomNode {
    constructor() {
      super(9, '#document', null);
      this.ownerDocument = this;
      this.documentElement = new DomElement('html', this);
      this.head = new DomElement('head', this);
      this.body = new DomElement('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.childNodes.push(this.documentElement);
      this.activeElement = this.body;
      this.defaultView = null;
      this.oninput = null;
    }
    createElement(tag) {
      return new DomElement(tag, this);
    }
    createElementNS(ns, tag) {
      return new DomElement(tag, this, ns);
    }
    createTextNode(text) {
      return new DomText(text, this);
    }
    createComment(text) {
      return new DomComment(text, this);
    }
    createDocumentFragment() {
      return new DomNode(11, '#document-fragment', this);
    }
    querySelector(sel) {
      return this.documentElement.querySelector(sel);
    }
    querySelectorAll(sel) {
      return this.documentElement.querySelectorAll(sel);
    }
  }

  const document = new DomDocument();
  const winListeners = new Map();
  const storageMap = new Map();
  const sessionMap = new Map();
  const clipboardWritten = [];

  const mkStorage = (map) => ({
    getItem: (k) => (map.has(String(k)) ? map.get(String(k)) : null),
    setItem: (k, v) => map.set(String(k), String(v)),
    removeItem: (k) => map.delete(String(k)),
    clear: () => map.clear(),
  });

  const windowObj = {
    document,
    location: { hash: '#/market', href: 'http://127.0.0.1:8088/#/market', origin: 'http://127.0.0.1:8088' },
    HTMLElement: DomElement,
    Element: DomElement,
    Node: DomNode,
    HTMLIFrameElement: class HTMLIFrameElement {},
    ShadowRoot: class ShadowRoot {},
    localStorage: mkStorage(storageMap),
    sessionStorage: mkStorage(sessionMap),
    navigator: {
      userAgent: 'rwb-node-test',
      onLine: true,
      clipboard: {
        written: clipboardWritten,
        writeText: async (text) => {
          clipboardWritten.push(String(text));
        },
      },
    },
    matchMedia: () => ({
      matches: false,
      addEventListener: () => {},
      removeEventListener: () => {},
    }),
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const arr = winListeners.get(type);
      if (!arr) return;
      const idx = arr.indexOf(fn);
      if (idx !== -1) arr.splice(idx, 1);
    },
    dispatchEvent(ev) {
      if (typeof ev.preventDefault !== 'function') {
        ev.defaultPrevented = false;
        ev.preventDefault = () => {
          ev.defaultPrevented = true;
        };
      }
      for (const fn of [...(winListeners.get(ev.type) || [])]) {
        fn.call(windowObj, ev);
      }
      return true;
    },
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    setInterval: globalThis.setInterval.bind(globalThis),
    clearInterval: globalThis.clearInterval.bind(globalThis),
  };
  document.defaultView = windowObj;
  return { document, window: windowObj, storageMap };
}

function resolveFrontendNodeModules() {
  const candidates = [
    process.env.RWB_FRONTEND_NODE_MODULES,
    path.join(UI_FRONTEND, 'node_modules'),
    path.join(os.homedir(), '.research-workbench-dev', 'frontend-cache', 'ui_frontend', 'node_modules'),
    path.join(os.homedir(), '.research-workbench', 'ui-frontend-build-cache', 'node_modules'),
  ].filter(Boolean);
  for (const dir of candidates) {
    if (fs.existsSync(path.join(dir, 'esbuild/lib/main.js')) && fs.existsSync(path.join(dir, 'react/index.js'))) {
      return dir;
    }
  }
  return null;
}

async function compileWave6Bundle(nodeModulesDir) {
  const esbuild = await import(pathToFileURL(path.join(nodeModulesDir, 'esbuild/lib/main.js')).href);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-wave6-ux-wire-'));
  const entryFile = path.join(tmpDir, 'harness.tsx');
  const outFile = path.join(tmpDir, 'harness.mjs');

  fs.writeFileSync(
    entryFile,
    `
    export * as React from 'react';
    export * as ReactDOMClient from 'react-dom/client';
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/utils/routePrefetch.ts'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/WorkspaceErrorBoundary.tsx'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/CommandPaletteModal.tsx'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/OnboardingGuideCard.tsx'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/UndoToastHost.tsx'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/CollaborationPanels.tsx'))};
    export { createWorkbench } from ${JSON.stringify(path.join(UI_FRONTEND, 'src/workbench.tsx'))};
    `,
    'utf8',
  );

  await esbuild.build({
    entryPoints: [entryFile],
    outfile: outFile,
    bundle: true,
    format: 'esm',
    platform: 'browser',
    target: 'es2022',
    jsx: 'automatic',
    define: { 'process.env.NODE_ENV': '"production"' },
    nodePaths: [nodeModulesDir],
    plugins: [
      {
        name: 'stub-css',
        setup(build) {
          build.onLoad({ filter: /\.css$/ }, () => ({ contents: '', loader: 'js' }));
        },
      },
    ],
  });

  const mod = await import(pathToFileURL(outFile).href);
  return {
    mod,
    cleanup: () => fs.rmSync(tmpDir, { recursive: true, force: true }),
  };
}

async function flushReact(ticks = 4) {
  for (let i = 0; i < ticks; i += 1) {
    await new Promise((resolve) => globalThis.setTimeout(resolve, 0));
  }
}

test('Wave 6 Track A static & shell-dist contract: wave5-collab-ux.css ships, zero bare px/color, zero innerHTML/svg', () => {
  const entrySrc = readRel('app/research_web/ui_frontend/src/entry.tsx');
  assert.match(entrySrc, /import '\.\/styles\/wave5-collab-ux\.css';/);
  assert.match(entrySrc, /CommandPaletteModal/);
  assert.match(entrySrc, /OnboardingGuideCard/);
  assert.match(entrySrc, /UndoToastHost/);
  assert.match(entrySrc, /CollaborationCenterDrawer/);
  assert.match(entrySrc, /WorkspaceErrorBoundary/);
  assert.match(entrySrc, /createRoutePrefetcher/);

  const cssFiles = [
    'app/research_web/ui_frontend/src/styles/wave5-collab-ux.css',
    'app/research_web/ui_frontend/src/styles/shell.css',
  ];
  for (const rel of cssFiles) {
    const css = readRel(rel).replace(/\/\*[\s\S]*?\*\//g, '');
    const barePx = [...css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
      .filter((m) => Number(m[1]) > 3)
      .map((m) => m[0]);
    assert.deepEqual(barePx, [], `${rel} must have zero bare px > 3px, found: ${barePx.join(', ')}`);
    const bareHex = css.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
    assert.deepEqual(bareHex, [], `${rel} must have zero bare hex colors, found: ${bareHex.join(', ')}`);
    assert.match(css, /\.rwb-tabular-nums/);
    assert.match(css, /@media \(max-width:\s*26rem\)/);
    assert.match(css, /@media print\s*\{[\s\S]*?break-inside:\s*avoid;/);
  }

  for (const rel of OWNED_TSX_FILES) {
    const src = readRel(rel);
    assert.equal(/dangerouslySetInnerHTML/.test(src), false, `${rel} must not use dangerouslySetInnerHTML`);
    assert.equal(/\.innerHTML\b/.test(src), false, `${rel} must not use .innerHTML`);
    assert.equal(/<svg\b/i.test(src), false, `${rel} must not contain inline <svg>`);
  }

  if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
    assert.equal(fs.existsSync(SHELL_DIST_JS), true, 'shell-dist/shell.js must be built');
    assert.equal(fs.existsSync(SHELL_DIST_CSS), true, 'shell-dist/shell.css must be built');
    const distCss = fs.readFileSync(SHELL_DIST_CSS, 'utf8');
    for (const marker of [
      '.rwb-cmdk-dialog',
      '.rwb-onboarding-card',
      '.rwb-undo-toast-host',
      '.rwb-collab-drawer',
      '.rwb-shell-ux-dock',
      '.rwb-tabular-nums',
      '.rwb-workspace-error-request-row',
      'break-inside:avoid',
    ]) {
      assert.ok(distCss.includes(marker), `shell-dist/shell.css must include ${marker}`);
    }
  }
});

test('Wave 6 Track A runtime: routePrefetch, WorkspaceErrorBoundary, and live Workbench UX wiring (zero stray timers)', async (t) => {
  const nodeModulesDir = resolveFrontendNodeModules();
  if (!nodeModulesDir) {
    t.skip('frontend node_modules (esbuild/react) not installed in bare node-only lane');
    return;
  }

  const dom = createDomShim();
  const prevGlobals = {
    window: globalThis.window,
    document: globalThis.document,
    navigator: globalThis.navigator,
    fetch: globalThis.fetch,
    HTMLElement: globalThis.HTMLElement,
    Element: globalThis.Element,
    Node: globalThis.Node,
    HTMLIFrameElement: globalThis.HTMLIFrameElement,
    ShadowRoot: globalThis.ShadowRoot,
    IS_REACT_ACT_ENVIRONMENT: globalThis.IS_REACT_ACT_ENVIRONMENT,
  };
  Object.defineProperty(globalThis, 'window', { value: dom.window, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'document', { value: dom.document, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true, writable: true });
  globalThis.HTMLElement = dom.window.HTMLElement;
  globalThis.Element = dom.window.Element;
  globalThis.Node = dom.window.Node;
  globalThis.HTMLIFrameElement = dom.window.HTMLIFrameElement;
  globalThis.ShadowRoot = dom.window.ShadowRoot;
  globalThis.IS_REACT_ACT_ENVIRONMENT = false;

  const fetchCalls = [];
  globalThis.fetch = async (url) => {
    const href = String(url);
    fetchCalls.push(href);
    if (href.includes('/api/research/assets/search') && href.includes('tftx')) {
      return {
        ok: true,
        json: async () => ({
          status: 'ready',
          items: [
            { asset: '300394.SZ', name: '天孚通信', exchange: 'SZ', asset_type: 'stock', pinyin: 'tftx' },
          ],
        }),
      };
    }
    if (href.includes('/api/research/fingpt-harness/mentions') && href.includes('tftx')) {
      return {
        ok: true,
        json: async () => ({
          tickers: [
            { symbol: '300394.SZ', name: '天孚通信', market: 'SZ', asset_type: 'stock' },
          ],
        }),
      };
    }
    return { ok: true, json: async () => ({ items: [], tickers: [] }) };
  };

  t.after(() => {
    for (const [k, v] of Object.entries(prevGlobals)) {
      if (v === undefined) delete globalThis[k];
      else Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
    }
  });

  const { mod, cleanup } = await compileWave6Bundle(nodeModulesDir);
  t.after(cleanup);

  const { React, ReactDOMClient } = mod;
  const h = React.createElement;

  // --- 1. routePrefetch.ts: saveData / SSR / FakeDOM / idle / hover deduplication ---
  {
    assert.equal(mod.shouldSkipPrefetch({ connection: { saveData: true } }, () => true), true);
    assert.equal(mod.shouldSkipPrefetch({ connection: { effectiveType: '2g' } }, () => true), true);
    assert.equal(mod.shouldSkipPrefetch({ onLine: false }, () => true), true);
    assert.equal(mod.shouldSkipPrefetch({ onLine: true }, () => false), true);
    assert.equal(mod.shouldSkipPrefetch({ onLine: true }, () => true), false);

    let marketLoads = 0;
    let assetsLoads = 0;
    const entries = {
      '#/market': { isResolved: () => false, preload: async () => { marketLoads += 1; } },
      '#/assets': { isResolved: () => false, preload: async () => { assetsLoads += 1; } },
    };
    const prefetcher = mod.createRoutePrefetcher((href) => entries[href] ?? null, {
      navigator: { onLine: true },
      isBrowserEnv: () => true,
      idleHost: {}, // No requestIdleCallback -> must be a clean no-op with zero timers
    });

    assert.equal(prefetcher.prefetchHref('#/market'), true);
    assert.equal(prefetcher.prefetchHref('#/market'), false, 'duplicate hover must be deduplicated');
    assert.equal(prefetcher.scheduleIdlePrefetch(['#/assets'])(), undefined);
    await flushReact(2);
    assert.equal(marketLoads, 1);
    assert.equal(assetsLoads, 0);

    // Idle callback host schedules up to maxCount and supports cancel
    let idleCb = null;
    let cancelledHandle = null;
    const idlePrefetcher = mod.createRoutePrefetcher((href) => entries[href] ?? null, {
      navigator: { onLine: true },
      isBrowserEnv: () => true,
      idleHost: {
        requestIdleCallback: (cb) => {
          idleCb = cb;
          return 42;
        },
        cancelIdleCallback: (id) => {
          cancelledHandle = id;
        },
      },
    });
    const cancel = idlePrefetcher.scheduleIdlePrefetch(['#/assets'], { maxCount: 2 });
    assert.equal(typeof idleCb, 'function');
    idleCb({ didTimeout: false, timeRemaining: () => 25 });
    await flushReact(2);
    assert.equal(assetsLoads, 1);
    cancel();
    assert.equal(cancelledHandle, 42);
  }

  // --- 2. WorkspaceErrorBoundary: isolates crash with Request-Id + secret redaction + retry ---
  {
    const container = dom.document.createElement('div');
    dom.document.body.appendChild(container);
    const root = ReactDOMClient.createRoot(container);

    const prevConsoleError = console.error;
    console.error = () => {};
    t.after(() => {
      console.error = prevConsoleError;
    });

    mod.recordWorkspaceRequestId('req-wave6-9981');
    let shouldThrow = true;
    function FlakyWorkspace() {
      if (shouldThrow) {
        throw new Error('Upstream failed Bearer super_secret_token_123 sk-abc123456789');
      }
      return h('div', { 'data-recovered': 'yes' }, 'Recovered Workspace');
    }

    root.render(
      h(
        'div',
        null,
        h('aside', { 'data-sidebar-alive': 'true' }, 'Sidebar Still Alive'),
        h(
          mod.WorkspaceErrorBoundary,
          { moduleKey: 'market', moduleLabel: '市场全景' },
          h(FlakyWorkspace),
        ),
      ),
    );
    await flushReact();

    assert.ok(container.querySelector('[data-sidebar-alive="true"]'), 'Sidebar must survive workspace crash');
    const boundary = container.querySelector('[data-workspace-error-boundary="market"]');
    assert.ok(boundary, 'ErrorBoundary recovery panel must render');
    assert.equal(boundary.getAttribute('data-error-request-id'), 'req-wave6-9981');
    assert.ok(boundary.textContent.includes('req-wave6-9981'));
    assert.equal(boundary.textContent.includes('super_secret_token_123'), false, 'Secrets must be redacted');
    assert.equal(boundary.textContent.includes('sk-abc123456789'), false, 'API keys must be redacted');

    shouldThrow = false;
    const retryBtn = container.querySelector('[data-workspace-error-retry]');
    assert.ok(retryBtn);
    retryBtn.click();
    await flushReact();
    assert.ok(container.querySelector('[data-recovered="yes"]'), 'Clicking retry must recover workspace');

    root.unmount();
    await flushReact();
  }

  // --- 3. Live Workbench integration: Cmd+K (pinyin tftx + Copilot) + UndoToast + Onboarding + CollabDrawer ---
  {
    const host = dom.document.createElement('div');
    dom.document.body.appendChild(host);
    const workbench = mod.createWorkbench(host);

    const baseProps = {
      className: 'app-shell',
      topbar: {
        secondaryOpen: false,
        searchOpen: false,
        searchQuery: '',
        breadcrumb: { moduleLabel: '市场' },
        hasContextControl: false,
        contextOpen: false,
        runtimeStatus: null,
        searchResults: {
          isClawNative: false,
          pending: false,
          error: '',
          unavailableCount: 0,
          hasMore: false,
          heading: '',
          emptyText: '',
          sessions: [],
          capabilities: [],
        },
      },
      rail: {
        page: 'market',
        links: [{ href: '#/market', title: '市场', glyphName: 'navMarket', active: true }],
        account: { username: 'alice', role: 'owner', primary: true },
      },
      sidebar: null,
      page: '<section data-live-main="1">Market Stub</section>',
      context: null,
      backdropOpen: false,
      overlays: '',
      preserveFinGPT: false,
      appearance: null,
      notices: [],
    };

    workbench.paint(baseProps);
    await flushReact();

    // 3a. OnboardingGuideCard renders live, dismisses & persists to localStorage
    const onboarding = host.querySelector('[data-onboarding-guide="true"]');
    assert.ok(onboarding, 'OnboardingGuideCard should render in live shell before dismissal');
    host.querySelector('[data-onboarding-dismiss="true"]')?.click();
    await flushReact();
    assert.equal(host.querySelector('[data-onboarding-guide="true"]'), null);
    assert.equal(dom.window.localStorage.getItem(mod.DEFAULT_ONBOARDING_STORAGE_KEY), '1');

    // 3b. Global Cmd+K opens CommandPaletteModal + async pinyin search (tftx -> 天孚通信) + Copilot entry
    dom.window.dispatchEvent({
      type: 'keydown',
      key: 'k',
      metaKey: true,
      ctrlKey: false,
      altKey: false,
      shiftKey: false,
    });
    await flushReact();

    const cmdkInput = host.querySelector('[data-cmdk-input="true"]');
    assert.ok(cmdkInput, 'Cmd+K must open live CommandPaletteModal');

    // Verify searchShellAssetsForPalette resolves PR #695 pinyin query tftx -> 天孚通信
    const pinyinHits = await mod.searchShellAssetsForPalette('tftx');
    assert.equal(pinyinHits.length, 1);
    assert.equal(pinyinHits[0].id, 'asset:300394.SZ');
    assert.ok(pinyinHits[0].title.includes('天孚通信'));
    assert.equal(pinyinHits[0].payload?.href, '#/assets?asset=300394.SZ&type=stock');
    assert.ok(fetchCalls.some((u) => u.includes('/api/research/assets/search?q=tftx')));

    // Press Escape to close CommandPaletteModal
    cmdkInput.dispatchEvent({ type: 'keydown', key: 'Escape', bubbles: true, cancelable: true });
    await flushReact();
    assert.equal(host.querySelector('[data-cmdk-input="true"]'), null);

    // Verify standalone CommandPaletteModal live async pinyin search + AI Copilot quick entry
    const paletteHost = dom.document.createElement('div');
    dom.document.body.appendChild(paletteHost);
    const paletteRoot = ReactDOMClient.createRoot(paletteHost);
    const copilotQueries = [];
    const selectedAssets = [];
    paletteRoot.render(
      h(mod.CommandPaletteModal, {
        open: true,
        items: [],
        asyncSearch: mod.searchShellAssetsForPalette,
        queryDebounceMs: 0,
        onCopilotQuery: (q) => copilotQueries.push(q),
        onSelectItem: (item) => selectedAssets.push(item),
      }),
    );
    await flushReact();
    const standaloneInput = paletteHost.querySelector('[data-cmdk-input="true"]');
    assert.ok(standaloneInput);
    const protoValueDesc = Object.getOwnPropertyDescriptor(
      Object.getPrototypeOf(standaloneInput),
      'value',
    );
    protoValueDesc?.set?.call(standaloneInput, 'tftx');
    standaloneInput.dispatchEvent({ type: 'input', bubbles: true, cancelable: true });
    await flushReact(6);
    const assetOption = paletteHost.querySelector('[data-cmdk-item-id="asset:300394.SZ"]');
    assert.ok(assetOption, 'CommandPaletteModal must render async pinyin result 300394.SZ 天孚通信');
    const copilotOption = paletteHost.querySelector('[data-cmdk-item-id="copilot-query:tftx"]');
    assert.ok(copilotOption, 'CommandPaletteModal must render AI Copilot quick entry for query');
    copilotOption.click();
    await flushReact();
    assert.deepEqual(copilotQueries, ['tftx']);
    paletteRoot.unmount();
    await flushReact();

    // 3c. UndoToastHost wired via window.__rwbUndoToast imperative hook
    assert.equal(typeof dom.window.__rwbUndoToast?.show, 'function');
    let undoCalled = 0;
    const toastId = dom.window.__rwbUndoToast.show({
      message: '已归档研究笔记',
      durationMs: 5000,
      onUndo: () => {
        undoCalled += 1;
      },
    });
    await flushReact();
    const undoBtn = host.querySelector(`[data-undo-action="${toastId}"]`);
    assert.ok(undoBtn, 'window.__rwbUndoToast.show must render live UndoToastHost item');
    undoBtn.click();
    await flushReact();
    assert.equal(undoCalled, 1);
    assert.equal(host.querySelector('[data-undo-toast-host="true"]'), null);

    // 3d. CollaborationCenterDrawer opens via shell chrome trigger & exposes RoleBadge + MCP copy
    const collabTrigger = host.querySelector('[data-open-collab-drawer="true"]');
    assert.ok(collabTrigger, 'Shell chrome must expose accessible Collaboration Drawer trigger');
    collabTrigger.click();
    await flushReact();
    const collabBody = host.querySelector('[data-collab-drawer-body="true"]');
    assert.ok(collabBody, 'Clicking trigger must open CollaborationCenterDrawer');
    assert.ok(collabBody.querySelector('[data-workspace-role="owner"]'));

    // Close drawer cleanly so no dialog/tabs timers linger
    dom.window.__rwbCollabDrawer?.close();
    await flushReact();
    assert.equal(host.querySelector('[data-collab-drawer-body="true"]'), null);
  }
});
