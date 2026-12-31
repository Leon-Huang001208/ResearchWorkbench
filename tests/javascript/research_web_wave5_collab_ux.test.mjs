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
const SHELL_DIST_ENTRY = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');

const OWNED_TSX_FILES = [
  'app/research_web/ui_frontend/src/components/CommandPaletteModal.tsx',
  'app/research_web/ui_frontend/src/components/OnboardingGuideCard.tsx',
  'app/research_web/ui_frontend/src/components/UndoToastHost.tsx',
  'app/research_web/ui_frontend/src/components/CollaborationPanels.tsx',
];
const OWNED_CSS_FILE = 'app/research_web/ui_frontend/src/styles/wave5-collab-ux.css';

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
      this.style = {};
      this.dataset = {};
      this.disabled = false;
      this.checked = false;
      this.open = false;
      this.oninput = null;
      this._value = '';
    }
    get className() {
      return this.getAttribute('class') || '';
    }
    set className(v) {
      this.setAttribute('class', v);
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
    focus() {
      if (this.ownerDocument) this.ownerDocument.activeElement = this;
    }
    blur() {
      if (this.ownerDocument?.activeElement === this) {
        this.ownerDocument.activeElement = this.ownerDocument.body;
      }
    }
    showModal() {
      this.open = true;
      this.setAttribute('open', '');
    }
    close() {
      this.open = false;
      this.removeAttribute('open');
    }
    closest(sel) {
      const parts = sel.split(',').map((s) => parseSel(s.trim()));
      let curr = this;
      while (curr && curr.nodeType === 1) {
        if (parts.some((pred) => pred(curr))) return curr;
        curr = curr.parentNode;
      }
      return null;
    }
    setAttribute(name, val) {
      const str = val === undefined ? '' : String(val);
      this.attributes.set(name, str);
      if (name === 'disabled') this.disabled = true;
      if (name === 'open') this.open = true;
      if (name === 'value') this._value = str;
      if (name.startsWith('data-')) {
        const camel = name
          .slice(5)
          .replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = str;
      }
    }
    getAttribute(name) {
      return this.attributes.has(name) ? this.attributes.get(name) : null;
    }
    removeAttribute(name) {
      this.attributes.delete(name);
      if (name === 'disabled') this.disabled = false;
      if (name === 'open') this.open = false;
    }
    hasAttribute(name) {
      return this.attributes.has(name);
    }
    querySelectorAll(sel) {
      const preds = sel.split(',').map((s) => parseSel(s.trim()));
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (preds.some((pred) => pred(c))) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) {
      return this.querySelectorAll(sel)[0] ?? null;
    }
    click() {
      if (this.disabled) return;
      this.dispatchEvent({ type: 'click', bubbles: true, cancelable: true, button: 0 });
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
      this.appendChild(this.documentElement);
      this.activeElement = this.body;
      this.oninput = null;
      this.defaultView = null;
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
    querySelector(sel) {
      return this.documentElement.querySelector(sel);
    }
    querySelectorAll(sel) {
      return this.documentElement.querySelectorAll(sel);
    }
  }

  const document = new DomDocument();
  const winListeners = new Map();
  const storage = new Map();
  const windowObj = {
    document,
    navigator: {
      userAgent: 'Mozilla/5.0 RWB-Test',
      clipboard: {
        written: [],
        async writeText(text) {
          this.written.push(text);
        },
      },
    },
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    },
    matchMedia: () => ({ matches: true }),
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    setInterval: globalThis.setInterval.bind(globalThis),
    clearInterval: globalThis.clearInterval.bind(globalThis),
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = winListeners.get(type);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i !== -1) list.splice(i, 1);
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
    HTMLElement: DomElement,
    Element: DomElement,
    Node: DomNode,
    HTMLInputElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLDialogElement: DomElement,
    HTMLIFrameElement: class HTMLIFrameElement extends DomElement {},
    ShadowRoot: class ShadowRoot extends DomNode {},
    DocumentFragment: class DocumentFragment extends DomNode {},
    Event: class Event {
      constructor(type, init = {}) {
        this.type = type;
        this.bubbles = Boolean(init.bubbles);
        this.cancelable = Boolean(init.cancelable);
      }
    },
  };
  document.defaultView = windowObj;
  return { window: windowObj, document };
}

function resolveFrontendNodeModules() {
  const candidates = [
    process.env.RWB_FRONTEND_NODE_MODULES,
    path.join(UI_FRONTEND, 'node_modules'),
    path.join(os.homedir(), '.research-workbench-dev', 'frontend-cache', 'ui_frontend', 'node_modules'),
  ].filter(Boolean);
  for (const dir of candidates) {
    if (fs.existsSync(path.join(dir, 'esbuild', 'lib', 'main.js'))) {
      return dir;
    }
  }
  return null;
}

async function compileWave5Bundle(nodeModulesDir) {
  const esbuildPath = path.join(nodeModulesDir, 'esbuild/lib/main.js');
  const esbuild = await import(pathToFileURL(esbuildPath).href);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-wave5-collab-ux-'));
  const entryFile = path.join(tmpDir, 'harness.tsx');
  const outFile = path.join(tmpDir, 'bundle.mjs');

  fs.writeFileSync(
    entryFile,
    `
    export * as React from 'react';
    export * as ReactDOMClient from 'react-dom/client';
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/CommandPaletteModal.tsx'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/OnboardingGuideCard.tsx'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/UndoToastHost.tsx'))};
    export * from ${JSON.stringify(path.join(UI_FRONTEND, 'src/components/CollaborationPanels.tsx'))};
    `,
    'utf8',
  );

  await esbuild.build({
    entryPoints: [entryFile],
    outfile: outFile,
    bundle: true,
    format: 'esm',
    platform: 'browser',
    jsx: 'automatic',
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

test('Wave 5 UI hygiene: shell-dist present, zero innerHTML/inline-svg, zero bare px/color', () => {
  if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
    assert.equal(fs.existsSync(SHELL_DIST_ENTRY), true, 'shell-dist/shell.js must be built');
  }

  const css = readRel(OWNED_CSS_FILE);
  const cssNoComments = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...cssNoComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !allowedPx.has(v));
  assert.deepEqual(barePx, [], `wave5-collab-ux.css must have zero bare px > 3px, found: ${barePx.join(', ')}`);

  const bareHex = cssNoComments.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
  assert.deepEqual(bareHex, [], `wave5-collab-ux.css must have zero bare hex colors, found: ${bareHex.join(', ')}`);
  assert.equal(/\brgba?\s*\(/i.test(cssNoComments), false, 'wave5-collab-ux.css must not use bare rgb/rgba');
  assert.equal(/@media\s*\(prefers-reduced-motion:\s*reduce\)/.test(cssNoComments), true);
  assert.equal(/:root\[data-motion='reduced'\]/.test(cssNoComments), true);

  for (const rel of OWNED_TSX_FILES) {
    const src = readRel(rel);
    assert.equal(/dangerouslySetInnerHTML/.test(src), false, `${rel} must not use dangerouslySetInnerHTML`);
    assert.equal(/\.innerHTML\b/.test(src), false, `${rel} must not use .innerHTML`);
    assert.equal(/<svg\b/i.test(src), false, `${rel} must not contain inline <svg>`);
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(src), false, `${rel} must not contain bare hex colors`);
    assert.equal(/ShellIcon/.test(src), true, `${rel} should use ShellIcon`);
  }
});

test('Wave 5 React UX & Collaboration components: live rendering, keyboard, timers, and zero-secret MCP copy', async (t) => {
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

  t.after(() => {
    for (const [k, v] of Object.entries(prevGlobals)) {
      if (v === undefined) delete globalThis[k];
      else Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
    }
  });

  const { mod, cleanup } = await compileWave5Bundle(nodeModulesDir);
  t.after(cleanup);

  const { React, ReactDOMClient } = mod;
  const h = React.createElement;

  // --- 1. CommandPaletteModal: Cmd/Ctrl+K + search + keyboard ArrowDown/Enter/Escape ---
  {
    const container = dom.document.createElement('div');
    dom.document.body.appendChild(container);
    const root = ReactDOMClient.createRoot(container);
    const selected = [];
    const items = [
      { id: 'asset-600519', category: 'asset', title: '贵州茅台 600519.SH', subtitle: '白酒龙头 F9' },
      { id: 'skill-f9', category: 'skill', title: '个股 F9 诊断', keywords: ['f9', 'finance'] },
      { id: 'route-reports', category: 'route', title: '研报中心', subtitle: '#/reports' },
      { id: 'action-export', category: 'action', title: '导出只读快照', shortcut: '⇧⌘S' },
    ];

    root.render(
      h(mod.CommandPaletteModal, {
        items,
        onSelectItem: (item) => selected.push(item.id),
      }),
    );
    await flushReact();

    // Closed initially; Cmd+K opens
    const dialog = container.querySelector('dialog');
    assert.ok(dialog);
    assert.equal(dialog.open, false);

    dom.window.dispatchEvent({ type: 'keydown', key: 'k', metaKey: true, ctrlKey: false, altKey: false, shiftKey: false });
    await flushReact();
    assert.equal(dialog.open, true);

    // ArrowDown moves from index 0 -> index 1, Enter executes index 1 and closes
    const input = container.querySelector('[data-cmdk-input="true"]');
    assert.ok(input);
    input.dispatchEvent({ type: 'keydown', key: 'ArrowDown', bubbles: true, cancelable: true });
    await flushReact();
    const activeAfterDown = container.querySelector('[role="option"][aria-selected="true"]');
    assert.equal(activeAfterDown?.getAttribute('data-cmdk-item-id'), 'skill-f9');

    input.dispatchEvent({ type: 'keydown', key: 'Enter', bubbles: true, cancelable: true });
    await flushReact();
    assert.deepEqual(selected, ['skill-f9']);
    assert.equal(dialog.open, false);

    // Ctrl+K reopens, Escape closes
    dom.window.dispatchEvent({ type: 'keydown', key: 'k', metaKey: false, ctrlKey: true, altKey: false, shiftKey: false });
    await flushReact();
    assert.equal(dialog.open, true);
    input.dispatchEvent({ type: 'keydown', key: 'Escape', bubbles: true, cancelable: true });
    await flushReact();
    assert.equal(dialog.open, false);

    // Pure filter helper test
    const filtered = mod.filterCommandPaletteItems(items, '600519');
    assert.equal(filtered.length, 1);
    assert.equal(filtered[0].id, 'asset-600519');

    root.unmount();
    await flushReact();
  }

  // --- 2. OnboardingGuideCard: readiness + 3 starters + dismiss ---
  {
    const container = dom.document.createElement('div');
    dom.document.body.appendChild(container);
    const root = ReactDOMClient.createRoot(container);
    const clickedStarters = [];
    let dismissedCount = 0;

    root.render(
      h(mod.OnboardingGuideCard, {
        readiness: { ready: true, coverageCount: 5320, latestTradeDate: '2026-12-30' },
        storageKey: 'rwb_test_onboarding_dismissed',
        onSelectStarter: (starter) => clickedStarters.push(starter.title),
        onDismiss: () => {
          dismissedCount += 1;
        },
      }),
    );
    await flushReact();

    const starterButtons = container.querySelectorAll('[data-starter-id]');
    assert.equal(starterButtons.length, 3);
    assert.deepEqual(
      starterButtons.map((b) => b.querySelector('.rwb-onboarding-starter-title')?.textContent),
      ['中证红利全收益择时', '个股 F9 诊断', '行业深度研报'],
    );
    starterButtons[0].click();
    starterButtons[1].click();
    starterButtons[2].click();
    assert.deepEqual(clickedStarters, ['中证红利全收益择时', '个股 F9 诊断', '行业深度研报']);

    const dismissBtn = container.querySelector('[data-onboarding-dismiss="true"]');
    assert.ok(dismissBtn);
    dismissBtn.click();
    await flushReact();
    assert.equal(dismissedCount, 1);
    assert.equal(container.querySelector('[data-onboarding-guide="true"]'), null);
    assert.equal(dom.window.localStorage.getItem('rwb_test_onboarding_dismissed'), '1');

    root.unmount();
    await flushReact();
  }

  // --- 3. UndoToastHost: 5s default, undo click cancels expiry, unmount clears timers ---
  {
    assert.equal(mod.DEFAULT_UNDO_TOAST_DURATION_MS, 5000);
    const container = dom.document.createElement('div');
    dom.document.body.appendChild(container);
    const root = ReactDOMClient.createRoot(container);

    let undone = 0;
    let expired = 0;
    const dismissed = [];

    root.render(
      h(mod.UndoToastHost, {
        items: [
          {
            id: 'undo-1',
            message: '已归档研报《红利择时复盘》',
            durationMs: 600,
            onUndo: () => {
              undone += 1;
            },
            onExpire: () => {
              expired += 1;
            },
          },
        ],
        onDismiss: (id) => dismissed.push(id),
      }),
    );
    await flushReact();

    const undoBtn = container.querySelector('[data-undo-action="undo-1"]');
    assert.ok(undoBtn);
    undoBtn.click();
    await flushReact();
    assert.equal(undone, 1);
    assert.deepEqual(dismissed, ['undo-1']);

    // Render a second toast and unmount BEFORE it expires to prove timer cleanup
    let leakedExpire = 0;
    root.render(
      h(mod.UndoToastHost, {
        items: [
          {
            id: 'undo-2',
            message: '已删除自选池',
            durationMs: 500,
            onUndo: () => {},
            onExpire: () => {
              leakedExpire += 1;
            },
          },
        ],
        onDismiss: () => {},
      }),
    );
    await flushReact();
    root.unmount();
    await new Promise((resolve) => globalThis.setTimeout(resolve, 650));
    assert.equal(expired, 0);
    assert.equal(leakedExpire, 0, 'Unmounting UndoToastHost must clear active expiry timers');
  }

  // --- 4. CollaborationPanels: RoleBadge, VersionConflictBanner, SoftDeleteRecycleBin, OffboardUserModal, OfflineReadOnlyBanner, McpConfigCopyCard ---
  {
    const container = dom.document.createElement('div');
    dom.document.body.appendChild(container);
    const root = ReactDOMClient.createRoot(container);

    const events = [];
    const recycleItems = [
      { id: 'del-1', title: '2026Q4 化工行业池', kind: '自选池', deletedAt: '2026-12-30 10:00', deletedBy: 'alice' },
    ];
    const offboardPayloads = [];
    const copiedConfigs = [];

    root.render(
      h(
        'div',
        null,
        h(mod.RoleBadge, { role: 'owner' }),
        h(mod.RoleBadge, { role: 'Editor' }),
        h(mod.RoleBadge, { role: 'unknown-fallback' }),
        h(mod.VersionConflictBanner, {
          resourceName: '晨会核心池',
          currentVersion: 7,
          expectedVersion: 5,
          serverUpdatedBy: 'bob',
          onOverwrite: () => events.push('overwrite'),
          onSaveCopy: () => events.push('save-copy'),
        }),
        h(mod.SoftDeleteRecycleBin, {
          items: recycleItems,
          onRestore: (item) => events.push(`restore:${item.id}`),
        }),
        h(mod.OffboardUserModal, {
          open: true,
          onClose: () => events.push('offboard-close'),
          targetUser: { id: 'u1', username: 'alice', displayName: 'Alice', ownedCount: 4 },
          successors: [
            { id: 'u1', username: 'alice', enabled: true },
            { id: 'u2', username: 'bob', displayName: 'Bob', enabled: true },
            { id: 'u3', username: 'disabled_user', enabled: false },
          ],
          onConfirmOffboard: (payload) => offboardPayloads.push(payload),
        }),
        h(mod.OfflineReadOnlyBanner, {
          offline: true,
          networkQuality: 'weak',
          localLakeReady: true,
          lastSyncedAt: '2026-12-30 09:30',
          onRetry: () => events.push('retry-network'),
        }),
        h(mod.McpConfigCopyCard, {
          endpointUrl: 'https://user:secret_pass@rwb.local:8088/mcp/readonly?token=sk-leak1234567890',
          onCopied: (client, json) => copiedConfigs.push({ client, json }),
        }),
      ),
    );
    await flushReact();

    // RoleBadge assertions
    const roleBadges = container.querySelectorAll('[data-workspace-role]');
    assert.deepEqual(
      roleBadges.map((el) => el.getAttribute('data-workspace-role')),
      ['owner', 'editor', 'viewer'],
    );

    // VersionConflictBanner assertions
    const conflictBanner = container.querySelector('[data-version-conflict-banner="true"]');
    assert.ok(conflictBanner);
    assert.equal(conflictBanner.getAttribute('data-http-status'), '409');
    container.querySelector('[data-conflict-action="save-copy"]')?.click();
    container.querySelector('[data-conflict-action="overwrite"]')?.click();

    // SoftDeleteRecycleBin assertions
    container.querySelector('[data-recycle-restore="del-1"]')?.click();

    // OffboardUserModal assertions (only eligible successor u2 listed)
    const successorSelect = container.querySelector('[data-offboard-successor="true"]');
    assert.ok(successorSelect);
    const optionValues = successorSelect.querySelectorAll('option').map((o) => o.getAttribute('value'));
    assert.deepEqual(optionValues, ['u2']);
    container.querySelector('[data-offboard-submit="true"]')?.click();
    await flushReact();
    assert.equal(offboardPayloads.length, 1);
    assert.equal(offboardPayloads[0].targetUserId, 'u1');
    assert.equal(offboardPayloads[0].successorUserId, 'u2');
    assert.equal(offboardPayloads[0].revokeSessions, true);
    assert.equal(offboardPayloads[0].revokeShareLinks, true);

    // OfflineReadOnlyBanner assertions
    assert.ok(container.querySelector('[data-offline-readonly-banner="true"]'));
    container.querySelector('[data-offline-retry="true"]')?.click();
    assert.deepEqual(events, ['save-copy', 'overwrite', 'restore:del-1', 'retry-network']);

    // McpConfigCopyCard assertions (Cursor, Claude, Codex + zero raw secrets)
    for (const target of ['cursor', 'claude', 'codex']) {
      const cfg = mod.buildReadonlyMcpConfig(target, {
        endpointUrl: 'https://admin:topsecret@127.0.0.1:8088/mcp/readonly?api_key=sk-1234567890abcdef',
      });
      assert.equal(mod.assertZeroRawSecretsInConfig(cfg), true, `${target} MCP config must contain zero raw secrets`);
      assert.equal(cfg.includes('topsecret'), false);
      assert.equal(cfg.includes('sk-1234567890abcdef'), false);
      const parsed = JSON.parse(cfg);
      assert.ok(parsed.mcpServers || parsed.mcp_servers);
    }
    container.querySelector('[data-mcp-copy-btn="true"]')?.click();
    await flushReact();
    assert.equal(copiedConfigs.length, 1);
    assert.equal(copiedConfigs[0].client, 'cursor');
    assert.equal(mod.assertZeroRawSecretsInConfig(copiedConfigs[0].json), true);
    assert.equal(dom.window.navigator.clipboard.written.length, 1);

    root.unmount();
    await flushReact();
  }
});
