import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { primaryRailModel } from '../../app/research_web/ui/shell.mjs';
import { assetWorkspaceModel, topbarModel } from '../../app/research_web/ui/shell-bridge.mjs';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const read = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
const uiFrontendDir = path.join(rootDir, 'app/research_web/ui_frontend');
const esbuildEntry = path.join(uiFrontendDir, 'node_modules/esbuild/lib/main.js');

function countBarePx(css) {
  const allowed = new Set(['0px', '1px', '2px', '3px']);
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const hits = [];
  for (const m of stripped.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!allowed.has(m[0])) hits.push(m[0]);
  }
  return hits;
}

function countBareColors(css) {
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const hits = [];
  for (const block of stripped.matchAll(/\{([^{}]*)\}/g)) {
    for (const decl of block[1].split(';')) {
      if (/^\s*--[a-z0-9-]+\s*:/.test(decl)) continue;
      if (/var\(/.test(decl)) continue;
      const found = decl.match(/#[0-9a-fA-F]{3,8}\b/g);
      if (found) hits.push(...found);
    }
  }
  return hits;
}

function installM2DomHarness(initialStorage = {}) {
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
    HTMLCanvasElement: globalThis.HTMLCanvasElement,
    Event: globalThis.Event,
    CustomEvent: globalThis.CustomEvent,
    localStorage: globalThis.localStorage,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
    addEventListener: globalThis.addEventListener,
    removeEventListener: globalThis.removeEventListener,
    dispatchEvent: globalThis.dispatchEvent,
  };

  const store = new Map(Object.entries(initialStorage));
  const fakeStorage = {
    getItem: (k) => (store.has(String(k)) ? store.get(String(k)) : null),
    setItem: (k, v) => store.set(String(k), String(v)),
    removeItem: (k) => store.delete(String(k)),
    clear: () => store.clear(),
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
      this.isComposing = Boolean(opts.isComposing);
      this._propagationStopped = false;
    }
    preventDefault() {
      if (this.cancelable) this.defaultPrevented = true;
    }
    stopPropagation() {
      this._propagationStopped = true;
    }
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
    get isConnected() {
      let cur = this;
      while (cur) {
        if (cur === this.ownerDocument || cur === this.ownerDocument?.body) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    appendChild(child) {
      if (child.nodeType === 11) {
        for (const c of [...child.childNodes]) this.appendChild(c);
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
        for (const c of [...child.childNodes]) this.insertBefore(c, ref);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      child.parentNode = this;
      child.ownerDocument = this.ownerDocument;
      if (idx < 0) this.childNodes.push(child);
      else this.childNodes.splice(idx, 0, child);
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
    contains(target) {
      let cur = target;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this.nodeValue ?? '';
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(val) {
      if (this.nodeType === 3 || this.nodeType === 8) {
        this.nodeValue = String(val ?? '');
        return;
      }
      this.childNodes = [];
      if (val !== '' && val != null) {
        this.appendChild(this.ownerDocument.createTextNode(String(val)));
      }
    }
    addEventListener(type, fn, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      const list = this._listeners.get(type);
      if (!list.some((item) => item.fn === fn && item.capture === capture)) {
        list.push({ fn, capture });
      }
    }
    removeEventListener(type, fn, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      const list = this._listeners.get(type);
      if (!list) return;
      const idx = list.findIndex((item) => item.fn === fn && item.capture === capture);
      if (idx !== -1) list.splice(idx, 1);
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      const path = [];
      let cur = this;
      while (cur) {
        path.push(cur);
        cur = cur.parentNode;
      }
      for (let i = path.length - 1; i >= 1; i -= 1) {
        if (event._propagationStopped) break;
        const target = path[i];
        event.currentTarget = target;
        for (const { fn, capture } of [...(target._listeners.get(event.type) || [])]) {
          if (capture) fn.call(target, event);
        }
      }
      if (!event._propagationStopped) {
        event.currentTarget = this;
        for (const { fn } of [...(this._listeners.get(event.type) || [])]) {
          fn.call(this, event);
        }
      }
      if (event.bubbles) {
        for (let i = 1; i < path.length; i += 1) {
          if (event._propagationStopped) break;
          const target = path[i];
          event.currentTarget = target;
          for (const { fn, capture } of [...(target._listeners.get(event.type) || [])]) {
            if (!capture) fn.call(target, event);
          }
        }
      }
      return !event.defaultPrevented;
    }
  }

  function matchSimpleSelector(el, token) {
    if (!token || el.nodeType !== 1) return false;
    let rest = token.trim();
    const tagMatch = /^([a-zA-Z0-9_-]+)/.exec(rest);
    if (tagMatch) {
      if (el.tagName.toLowerCase() !== tagMatch[1].toLowerCase()) return false;
      rest = rest.slice(tagMatch[0].length);
    }
    while (rest.length > 0) {
      if (rest[0] === '#') {
        const m = /^#([a-zA-Z0-9_-]+)/.exec(rest);
        if (!m || el.id !== m[1]) return false;
        rest = rest.slice(m[0].length);
      } else if (rest[0] === '.') {
        const m = /^\.([a-zA-Z0-9_-]+)/.exec(rest);
        if (!m || !String(el.className || '').split(/\s+/).includes(m[1])) return false;
        rest = rest.slice(m[0].length);
      } else if (rest[0] === '[') {
        const m = /^\[([a-zA-Z0-9_-]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\]/.exec(rest);
        if (!m) return false;
        const attrName = m[1];
        const expected = m[2] ?? m[3] ?? m[4];
        const actual = el.getAttribute(attrName);
        if (expected === undefined) {
          if (actual === null) return false;
        } else if (actual !== expected) {
          return false;
        }
        rest = rest.slice(m[0].length);
      } else {
        return false;
      }
    }
    return true;
  }

  function matchesSelector(el, selector) {
    return selector
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean)
      .some((part) => {
        const tokens = part.split(/\s+/).filter(Boolean);
        if (!tokens.length) return false;
        if (!matchSimpleSelector(el, tokens[tokens.length - 1])) return false;
        let cur = el.parentElement;
        for (let i = tokens.length - 2; i >= 0; i -= 1) {
          while (cur && !matchSimpleSelector(cur, tokens[i])) {
            cur = cur.parentElement;
          }
          if (!cur) return false;
          cur = cur.parentElement;
        }
        return true;
      });
  }

  class FakeElement extends FakeNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase());
      this.tagName = tagName.toUpperCase();
      this.ownerDocument = ownerDocument;
      this.attributes = new Map();
      this.style = {};
      this.dataset = {};
      this._value = '';
      this.disabled = false;
      this.hidden = false;
      this.classList = {
        add: (...names) => {
          const cur = new Set(String(this.className || '').split(/\s+/).filter(Boolean));
          names.forEach((n) => cur.add(n));
          this.className = [...cur].join(' ');
        },
        remove: (...names) => {
          const cur = new Set(String(this.className || '').split(/\s+/).filter(Boolean));
          names.forEach((n) => cur.delete(n));
          this.className = [...cur].join(' ');
        },
        contains: (name) => String(this.className || '').split(/\s+/).includes(name),
      };
    }
    get id() {
      return this.attributes.get('id') || '';
    }
    set id(v) {
      this.setAttribute('id', v);
    }
    get name() {
      return this.attributes.get('name') || '';
    }
    set name(v) {
      this.setAttribute('name', v);
    }
    get type() {
      return this.attributes.get('type') || '';
    }
    set type(v) {
      this.setAttribute('type', v);
    }
    get className() {
      return this.attributes.get('class') || '';
    }
    set className(v) {
      this.setAttribute('class', v);
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
    get defaultValue() {
      return this.attributes.get('value') || '';
    }
    set defaultValue(v) {
      this.setAttribute('value', v);
    }
    get selected() {
      return this.hasAttribute('selected');
    }
    set selected(v) {
      if (v) this.setAttribute('selected', '');
      else this.removeAttribute('selected');
    }
    get form() {
      return this.closest('form');
    }
    get children() {
      return this.childNodes.filter((n) => n.nodeType === 1);
    }
    setAttribute(name, value) {
      const strVal = String(value);
      this.attributes.set(name, strVal);
      if (name === 'value') this._value = strVal;
      if (name === 'disabled') this.disabled = true;
      if (name === 'hidden') this.hidden = true;
      if (name.startsWith('data-')) {
        const camel = name
          .slice(5)
          .replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = strVal;
      }
    }
    getAttribute(name) {
      return this.attributes.has(name) ? this.attributes.get(name) : null;
    }
    removeAttribute(name) {
      this.attributes.delete(name);
      if (name === 'disabled') this.disabled = false;
      if (name === 'hidden') this.hidden = false;
    }
    hasAttribute(name) {
      return this.attributes.has(name);
    }
    closest(selector) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matchesSelector(cur, selector)) return cur;
        cur = cur.parentElement;
      }
      return null;
    }
    querySelectorAll(selector) {
      const out = [];
      const walk = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (matchesSelector(child, selector)) out.push(child);
            walk(child);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] || null;
    }
    focus() {
      if (this.ownerDocument) this.ownerDocument.activeElement = this;
    }
    scrollIntoView() {}
    scrollTo() {}
    click() {
      if (this.disabled) return;
      const ev = new FakeEvent('click', { bubbles: true, cancelable: true });
      this.dispatchEvent(ev);
      if (!ev.defaultPrevented && this.tagName === 'BUTTON' && this.getAttribute('type') === 'submit') {
        this.form?.dispatchEvent(new FakeEvent('submit', { bubbles: true, cancelable: true }));
      }
    }
  }

  class FakeInputElement extends FakeElement {
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
  }
  class FakeSelectElement extends FakeElement {
    get options() {
      return this.querySelectorAll('option');
    }
  }
  class FakeTextAreaElement extends FakeElement {}
  class FakeIFrameElement extends FakeElement {}
  class FakeCanvasElement extends FakeElement {}

  const doc = new FakeNode(9, '#document');
  doc.ownerDocument = doc;
  doc.documentElement = new FakeElement('html', doc);
  doc.documentElement.parentNode = doc;
  doc.body = new FakeElement('body', doc);
  doc.documentElement.appendChild(doc.body);
  doc.activeElement = doc.body;
  doc.createElement = (tag) => {
    const lower = String(tag).toLowerCase();
    if (lower === 'input') return new FakeInputElement('input', doc);
    if (lower === 'select') return new FakeSelectElement('select', doc);
    if (lower === 'textarea') return new FakeTextAreaElement('textarea', doc);
    return new FakeElement(tag, doc);
  };
  doc.createElementNS = (_ns, tag) => new FakeElement(tag, doc);
  doc.createTextNode = (text) => {
    const n = new FakeNode(3, '#text');
    n.ownerDocument = doc;
    n.nodeValue = String(text ?? '');
    return n;
  };
  doc.createComment = (text) => {
    const n = new FakeNode(8, '#comment');
    n.ownerDocument = doc;
    n.nodeValue = String(text ?? '');
    return n;
  };
  doc.createDocumentFragment = () => {
    const n = new FakeNode(11, '#document-fragment');
    n.ownerDocument = doc;
    return n;
  };
  doc.querySelector = (sel) => doc.body.querySelector(sel);
  doc.querySelectorAll = (sel) => doc.body.querySelectorAll(sel);
  doc.oninput = null;
  doc.onchange = null;

  const win = {
    document: doc,
    location: { hash: '#/market' },
    Node: FakeNode,
    Element: FakeElement,
    HTMLElement: FakeElement,
    SVGElement: FakeElement,
    HTMLIFrameElement: FakeIFrameElement,
    HTMLInputElement: FakeInputElement,
    HTMLTextAreaElement: FakeTextAreaElement,
    HTMLSelectElement: FakeSelectElement,
    HTMLCanvasElement: FakeCanvasElement,
    Event: FakeEvent,
    CustomEvent: FakeEvent,
    addEventListener: doc.addEventListener.bind(doc),
    removeEventListener: doc.removeEventListener.bind(doc),
    dispatchEvent: doc.dispatchEvent.bind(doc),
    localStorage: fakeStorage,
  };
  doc.defaultView = win;

  globalThis.window = win;
  globalThis.document = doc;
  globalThis.Node = FakeNode;
  globalThis.Element = FakeElement;
  globalThis.HTMLElement = FakeElement;
  globalThis.SVGElement = FakeElement;
  globalThis.HTMLIFrameElement = FakeIFrameElement;
  globalThis.HTMLInputElement = FakeInputElement;
  globalThis.HTMLTextAreaElement = FakeTextAreaElement;
  globalThis.HTMLSelectElement = FakeSelectElement;
  globalThis.HTMLCanvasElement = FakeCanvasElement;
  globalThis.Event = FakeEvent;
  globalThis.CustomEvent = FakeEvent;
  globalThis.localStorage = fakeStorage;
  const activeTimers = new Set();
  const activeRafs = new Set();
  const origSetTimeout = globalThis.setTimeout;
  const origClearTimeout = globalThis.clearTimeout;
  globalThis.requestAnimationFrame = (fn) => {
    const id = origSetTimeout(() => {
      activeRafs.delete(id);
      fn();
    }, 0);
    activeRafs.add(id);
    return id;
  };
  globalThis.cancelAnimationFrame = (id) => {
    activeRafs.delete(id);
    origClearTimeout(id);
  };
  globalThis.setTimeout = (fn, ms, ...args) => {
    const id = origSetTimeout(() => {
      activeTimers.delete(id);
      fn(...args);
    }, ms);
    activeTimers.add(id);
    return id;
  };
  globalThis.clearTimeout = (id) => {
    activeTimers.delete(id);
    origClearTimeout(id);
  };
  globalThis.addEventListener = win.addEventListener;
  globalThis.removeEventListener = win.removeEventListener;
  globalThis.dispatchEvent = win.dispatchEvent;

  return {
    doc,
    win,
    FakeEvent,
    storage: fakeStorage,
    cleanup() {
      for (const id of activeTimers) origClearTimeout(id);
      for (const id of activeRafs) origClearTimeout(id);
      activeTimers.clear();
      activeRafs.clear();
      globalThis.setTimeout = origSetTimeout;
      globalThis.clearTimeout = origClearTimeout;
      for (const [key, val] of Object.entries(prev)) {
        if (val === undefined) delete globalThis[key];
        else globalThis[key] = val;
      }
    },
  };
}

async function loadShellExports() {
  if (process.env.RWB_REQUIRE_SHELL_DIST === '1' && fs.existsSync(shellDistEntry)) {
    return { mod: await import(pathToFileURL(shellDistEntry).href), cleanup: () => {} };
  }
  if (fs.existsSync(esbuildEntry)) {
    const esbuild = await import(pathToFileURL(esbuildEntry).href);
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-m2-test-'));
    const outfile = path.join(tmpDir, 'entry.mjs');
    await esbuild.build({
      entryPoints: [path.join(uiFrontendDir, 'src/entry.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'browser',
      outfile,
      plugins: [
        {
          name: 'stub-css',
          setup(build) {
            build.onLoad({ filter: /\.css$/ }, () => ({ contents: '', loader: 'css' }));
          },
        },
      ],
    });
    return {
      mod: await import(pathToFileURL(outfile).href),
      cleanup() {
        fs.rmSync(tmpDir, { recursive: true, force: true });
      },
    };
  }
  if (fs.existsSync(shellDistEntry)) {
    return { mod: await import(pathToFileURL(shellDistEntry).href), cleanup: () => {} };
  }
  return null;
}

test('market.css is retired from index.html into shell.css and market-dashboard.css strictly reduces token debt', () => {
  const debt = JSON.parse(read('app/research_web/ui/.token-debt.json'));
  assert.equal(read('app/research_web/ui/index.html').includes('market.css'), false, 'index.html must no longer load legacy market.css');
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');
  const mdCss = read('app/research_web/ui/market-dashboard.css');

  for (const hex of ['#bb8229', '#c14c50', '#0002', '#086aa6']) {
    assert.equal(mdCss.includes(hex), false, `market-dashboard.css must not contain ${hex}`);
  }

  assert.match(shellCss, /\.market-up\s*\{[^}]*var\(--market-up\)/);
  assert.match(shellCss, /\.market-down\s*\{[^}]*var\(--market-down\)/);
  assert.match(shellCss, /\.market-table-wrap\s*\{/);
  assert.match(shellCss, /\.market-panel\s*\{/);

  assert.match(mdCss, /\.rwb-mkt-hub/);
  assert.match(mdCss, /\.rwb-mkt-drawer/);
  assert.match(mdCss, /@media\s*\(max-width:/);

  const mdPx = countBarePx(mdCss);
  assert.ok(mdPx.length <= debt.barePx['market-dashboard.css'], `market-dashboard.css barePx (${mdPx.length}) must be <= ${debt.barePx['market-dashboard.css']}`);

  const mdColors = countBareColors(mdCss);
  assert.equal(mdColors.length, 0, `market-dashboard.css bare colors expected 0, got ${mdColors.join(', ')}`);
});

test('batch4-research-depth.css keeps zero >3px bare px / bare hex and adds M2 resonance & search sticky rules', () => {
  const css = read('app/research_web/ui_frontend/src/styles/batch4-research-depth.css');
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...stripped.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `Unexpected bare px > 3px: ${barePx.join(', ')}`);
  const bareHex = [...stripped.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `Unexpected bare hex: ${bareHex.join(', ')}`);

  for (const selector of [
    '.asset-landing-sticky-head',
    '.asset-wl-filter-empty',
    '.rwb-resonance-autosave',
    '.rwb-resonance-confirm',
    '.rwb-resonance-grid',
    '.rwb-resonance-item',
    '.rwb-stance-group',
  ]) {
    assert.ok(css.includes(selector), `batch4-research-depth.css must define ${selector}`);
  }
  assert.match(css, /@media\s*\(max-width:\s*48rem\)\s*\{[\s\S]*?\.rwb-resonance-grid\s*\{[\s\S]*?minmax\(0,\s*1fr\)/);
});

test('MarketWorkspace.tsx, AssetWorkspace.tsx, and StockResonancePanel.tsx static contracts & defensive guards hold', () => {
  const mktSrc = read('app/research_web/ui_frontend/src/MarketWorkspace.tsx');
  assert.ok(mktSrc.includes('data-rwb-react-market="true"'));
  assert.ok(mktSrc.includes('rwb-sticky-page-head'));
  assert.ok(mktSrc.includes('tabIndex={0}'));
  assert.ok(mktSrc.includes('role="region"'));
  assert.ok(mktSrc.includes('scope="col"'));
  assert.ok(mktSrc.includes('sanitizeHref'));
  assert.ok(mktSrc.includes('MarketPreviewDrawer'));
  assert.equal(mktSrc.includes('md-drawer-backdrop'), false, 'MarketWorkspace.tsx must not retain legacy .md-drawer markup');

  const assetSrc = read('app/research_web/ui_frontend/src/AssetWorkspace.tsx');
  const searchBlock = assetSrc.slice(assetSrc.indexOf("landingMode === 'search'"), assetSrc.indexOf('is-watchlist-mode'));
  assert.ok(searchBlock.includes('rwb-sticky-page-head'));
  assert.ok(assetSrc.includes('data-asset-list-filter-clear=""'));
  assert.ok(assetSrc.includes('useLayoutEffect'));

  const resSrc = read('app/research_web/ui_frontend/src/StockResonancePanel.tsx');
  assert.ok(resSrc.includes('normalizeDimensionEntry'));
  assert.ok(resSrc.includes('loadResonanceState'));
  assert.ok(resSrc.includes('已同步逻辑底座') && resSrc.includes('离线暂存本机'));
  assert.ok(resSrc.includes('data-resonance-reset-confirm=""'));
  assert.ok(resSrc.includes('data-resonance-undo=""'));
});

test('M2 live runtime regression: drawer Escape/backdrop without onMdAction, quotes clear DOM events, Asset drawer filter reset, and corrupt localStorage', async (t) => {
  const env = installM2DomHarness({
    'rwb.stock.resonance:600519.SH': JSON.stringify({
      fundamental: { stance: 'unknown' },
      prosperity: { stance: 'bullish', note: 123 },
      capital: null,
      policy: { stance: 'invalid_stance', note: 'keep-text' },
    }),
    'rwb.stock.resonance:999999.SH': '[]',
  });

  let loaded = null;
  try {
    loaded = await loadShellExports();
    if (!loaded) {
      if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
        assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
      }
      t.skip('Neither shell-dist/shell.js nor ui_frontend/node_modules/esbuild is present');
      return;
    }
    const { createWorkbench } = loaded.mod;
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const flush = () => new Promise((r) => setTimeout(r, 30));

    const baseShell = {
      className: 'app-shell',
      topbar: topbarModel({
        route: { page: 'market', raw: '#/market' },
        page: 'market',
        runtime: { connected: true, credential_configured: true },
        account: { id: 'acct-1', username: 'alice', role: 'admin', primary: true },
      }),
      rail: primaryRailModel({
        route: { page: 'market' },
        account: { id: 'acct-1', username: 'alice', role: 'admin', primary: true },
        runtime: { connected: true, credential_configured: true },
      }),
      sidebar: null,
      page: '',
      context: null,
      overlays: '',
      preserveFinGPT: false,
      appearance: null,
    };

    // 1. MarketWorkspace preview drawer Escape, ArrowUp/ArrowDown step, and close button
    const previewEvents = [];
    wb.paint({
      ...baseShell,
      market: {
        activeView: 'dashboard',
        previewSymbol: '600519.SH',
        previewName: '贵州茅台',
        previewTab: 'kline',
        previewList: [
          { symbol: '600519.SH', name: '贵州茅台' },
          { symbol: '000858.SZ', name: '五粮液' },
        ],
        allQuotes: [
          { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 1.2 },
          { symbol: '000858.SZ', name: '五粮液', price: 135, change_pct: -0.5 },
        ],
        onClosePreview: () => previewEvents.push('close'),
        onStepPreview: (d) => previewEvents.push(`step:${d}`),
        onPreviewTab: (t) => previewEvents.push(`tab:${t}`),
      },
    });
    await flush();

    const drawer = container.querySelector('.rwb-mkt-drawer');
    assert.ok(drawer, 'MarketPreviewDrawer must render when previewSymbol is set');
    env.doc.dispatchEvent(new env.FakeEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }));
    env.doc.dispatchEvent(new env.FakeEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    assert.deepEqual(previewEvents, ['step:1', 'close']);

    container.querySelector('.rwb-mkt-close-btn').click();
    assert.deepEqual(previewEvents, ['step:1', 'close', 'close']);

    // 2. MarketWorkspace ranking & sectors subviews + StrategyFrameworksWorkspace render cleanly
    wb.paint({
      ...baseShell,
      market: {
        activeView: 'ranking',
        allQuotes: [
          { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.3, amount: 5e9, turnover_pct: 0.45 },
        ],
      },
    });
    await flush();
    assert.equal(container.querySelector('[data-rwb-react-market="true"]')?.getAttribute('data-market-hub'), 'ranking');

    wb.paint({
      ...baseShell,
      market: {
        activeView: 'sectors',
      },
    });
    await flush();
    assert.equal(container.querySelector('[data-rwb-react-market="true"]')?.getAttribute('data-market-hub'), 'sectors');

    wb.paint({
      ...baseShell,
      strategyFrameworks: {},
    });
    await flush();
    assert.ok(container.querySelector('[data-rwb-react-strategy="1"]'));

    env.storage.setItem('rwb.asset.recent.v1:u1', JSON.stringify([
      { symbol: '00700.HK', name: '腾讯控股' }, { symbol: 'AAPL.US', name: '苹果' },
    ]));
    // 3. AssetWorkspace #/assets/search sticky head + watchlist drawer filter + StockResonancePanel corrupt localStorage
    wb.paint({
      ...baseShell,
      assets: {
        section: 'assets',
        landingMode: 'search',
        accountNamespace: 'u1',
        draftInstanceId: 'd1',
        symbol: '',
        assetIdentity: '',
        assetName: '搜索',
        activeTopic: 'overview',
        title: '全市场资产看盘',
        topicTabs: [],
      },
    });
    await flush();
    assert.ok(container.querySelector('.asset-landing-page.is-search-mode .rwb-sticky-page-head .asset-subnav-bar'));

    // A filter or sort can move the highlight without any row click.
    const dailyRequests = [];
    const assertPreview = (symbol) => {
      assert.equal(container.querySelector('.asset-wl-row.is-selected')?.getAttribute('data-watchlist-symbol'), symbol);
      assert.equal(dailyRequests.at(-1), symbol, 'daily request must follow the visible highlight');
    };
    const aliasRows = assetWorkspaceModel({ assetState: { watchlists: [{ id: 'other', name: '其他', items: [
      { asset: 'NASDAQ', asset_type: 'index', name: '纳斯达克综合指数' },
      { asset: 'NDX.GI', asset_type: 'index', name: '纳斯达克100指数' },
      { asset: '09988.HK', asset_type: 'stock', name: '阿里巴巴-W', pinyin_abbr: 'albbw' },
      { asset: 'BABA.US', asset_type: 'stock', name: '阿里巴巴', pinyin_abbr: 'albb' },
    ] }] } }).watchlistItems;
    wb.paint({
      ...baseShell,
      assets: {
        section: 'assets', landingMode: 'watchlist', accountNamespace: 'u1',
        symbol: '', assetIdentity: '', activeTopic: 'overview', topicTabs: [],
        watchlists: [{ id: 'main', name: '我的自选' }, { id: 'other', name: '其他' }],
        watchlistItems: [
          { listId: 'main', symbol: '600519.SH', name: '贵州茅台' },
          { listId: 'main', symbol: '09988.HK', name: '阿里巴巴-W' },
          { listId: 'main', symbol: 'BABA.US', name: '阿里巴巴' },
          { listId: 'other', symbol: '89988.HK', name: '阿里巴巴-WR' },
          ...aliasRows,
        ],
        watchlistQuotesBySymbol: {
          '00700.HK': { symbol: '00700.HK', name: '00700.HK' },
          'AAPL.US': { symbol: 'AAPL.US', name: 'Apple Inc.' },
        },
        onPreviewSymbol: (symbol) => dailyRequests.push(symbol),
        onReorderWatchlistItems: () => assert.fail('filtering must not reorder members'),
      },
    });
    await flush();
    const memberQuery = container.querySelector('[data-watchlist-member-query]');
    assert.ok(memberQuery, 'member filter must be reachable on the watchlist page');
    assertPreview('600519.SH');
    const filterMembers = async (value) => {
      Object.getOwnPropertyDescriptor(env.win.HTMLInputElement.prototype, 'value').set.call(memberQuery, value);
      memberQuery.dispatchEvent(new env.FakeEvent('input', { bubbles: true }));
      await flush();
      return Array.from(container.querySelectorAll('[data-watchlist-symbol]'), row => row.getAttribute('data-watchlist-symbol'));
    };
    assert.deepEqual(await filterMembers('阿里巴巴'), ['09988.HK', 'BABA.US']);
    assertPreview('09988.HK');
    assert.notEqual(container.querySelector('[data-watchlist-symbol]').getAttribute('draggable'), 'true');
    assert.deepEqual(await filterMembers(' ｂａｂａ.us '), ['BABA.US']);
    assertPreview('BABA.US');
    assert.deepEqual(await filterMembers('9988'), ['09988.HK']);
    assert.deepEqual(await filterMembers('茅台'), ['600519.SH']);
    const beforeEmpty = dailyRequests.length;
    assert.deepEqual(await filterMembers('IXIC'), []);
    assert.deepEqual(await filterMembers('89988.HK'), []);
    assert.equal(dailyRequests.length, beforeEmpty);
    assert.match(container.querySelector('.asset-wl-empty-cell').textContent, /未匹配/);
    assert.deepEqual(await filterMembers(''), ['600519.SH', '09988.HK', 'BABA.US']);

    await filterMembers('阿里');
    container.querySelector('.asset-wl-sort').click();
    await flush();
    const visibleCodes = () => Array.from(container.querySelectorAll('[data-watchlist-symbol]'), row => row.getAttribute('data-watchlist-symbol'));
    assert.deepEqual(visibleCodes(), ['BABA.US', '09988.HK']);
    assertPreview('BABA.US');
    const composingEscape = new env.FakeEvent('keydown', { key: 'Escape', bubbles: true, isComposing: true });
    memberQuery.dispatchEvent(composingEscape);
    await flush();
    assert.equal(memberQuery.value, '阿里');
    assert.equal(composingEscape._propagationStopped, true);
    assert.equal(composingEscape.defaultPrevented, false);
    memberQuery.dispatchEvent(new env.FakeEvent('keydown', { key: 'Escape', bubbles: true }));
    await flush();
    assert.equal(memberQuery.value, '');
    assert.deepEqual(visibleCodes(), ['BABA.US', '09988.HK', '600519.SH']);
    await filterMembers('茅台');
    container.querySelectorAll('.asset-wl-group-btn')[1].click();
    await flush();
    assert.equal(memberQuery.value, '');
    assert.equal(visibleCodes().length, 5);
    const aliases = [[' ＩＸＩＣ ', ['NASDAQ']], ['us.ndx', ['NDX.GI']], ['nsdk', ['NASDAQ']], ['albb', ['09988.HK', 'BABA.US']]];
    for (const [term, expected] of aliases) {
      assert.deepEqual((await filterMembers(term)).sort(), expected, term);
      assertPreview(visibleCodes()[0]);
    }
    container.querySelector('.asset-wl-group-recent').click();
    await flush();
    assert.deepEqual(await filterMembers('腾讯'), ['00700.HK']);
    assert.deepEqual(await filterMembers('apple'), ['AAPL.US']);
    assertPreview('AAPL.US');

    // The quote view uses one canonical symbol, while the manager edits distinct saved keys.
    const rawItems = ['700.HK', '0700.HK', '00700.HK'].map(asset => ({ asset, name: '腾讯控股', asset_type: 'stock' }));
    const legacyRows = assetWorkspaceModel({ assetState: { watchlists: [{ id: 'main', name: '旧组', items: rawItems }] } }).watchlistItems;
    assert.deepEqual(legacyRows.map(row => row.symbol), ['00700.HK', '00700.HK', '00700.HK']);
    const removed = [], reordered = [];
    const paintGroup = watchlistItems => wb.paint({ ...baseShell, assets: {
      section: 'assets', landingMode: 'watchlist', accountNamespace: 'u1', symbol: '', assetIdentity: '',
      activeTopic: 'overview', topicTabs: [], watchlists: [{ id: 'main', name: '旧组' }], watchlistItems,
      onRemoveWatchlistItem: async (id, code) => { removed.push([id, code]); },
      onReorderWatchlistItems: async (id, codes) => { reordered.push([id, codes]); },
    } });
    paintGroup(legacyRows.slice(0, 1));
    await flush();
    container.querySelector('.asset-wl-group-btn').click();
    await flush();
    container.querySelector('.asset-wl-del-btn').click();
    await flush();
    assert.deepEqual(removed.shift(), ['main', '700.HK']);
    paintGroup([...legacyRows, { listId: 'main', listName: '旧组', symbol: 'AAPL.US', name: '苹果' }]);
    await flush();
    const quoteRows = container.querySelectorAll('.asset-wl-row');
    assert.equal(quoteRows.length, 2);
    const displayOrder = Array.from(quoteRows, row => row.getAttribute('data-watchlist-symbol'));
    assert.deepEqual([...displayOrder].sort(), ['00700.HK', 'AAPL.US']);
    const startDrag = new env.FakeEvent('dragstart', { bubbles: true });
    startDrag.dataTransfer = { setData() {} };
    quoteRows[1].dispatchEvent(startDrag);
    await flush();
    quoteRows[0].dispatchEvent(new env.FakeEvent('drop', { bubbles: true, cancelable: true }));
    await flush();
    const expectedOrder = displayOrder.reverse().flatMap(code => code === '00700.HK' ? ['700.HK', '0700.HK', '00700.HK'] : [code]);
    assert.deepEqual(reordered.shift(), ['main', expectedOrder]);
    const chooseRecord = container.querySelector('[data-watchlist-symbol="00700.HK"] .asset-wl-del-btn');
    chooseRecord.click();
    await flush();
    assert.deepEqual(removed, []);
    assert.match(chooseRecord.getAttribute('title'), /板块管理.*选择/);
    assert.equal(chooseRecord.getAttribute('aria-label'), chooseRecord.getAttribute('title'));
    assert.deepEqual(Array.from(env.doc.querySelectorAll('.asset-wl-mgr-code'), row => row.textContent), ['700.HK', '0700.HK', '00700.HK', 'AAPL.US']);
    env.doc.querySelectorAll('.asset-wl-mgr-stock')[1].click();
    await flush();
    env.doc.querySelector('.asset-wl-mgr-rail-btn').click();
    await flush();
    assert.deepEqual(reordered, [['main', ['0700.HK', '700.HK', '00700.HK', 'AAPL.US']]]);
    env.doc.querySelector('.asset-wl-mgr-tools-right button').click();
    await flush();
    assert.deepEqual(removed, [['main', '0700.HK']]);

    const mixedKeys = ['00700.HK', '700', '600519', '600519.SH', 'SH600519'];
    const mixedItems = mixedKeys.map(asset => ({ asset, name: asset, asset_type: asset === '700' ? 'etf' : 'stock' }));
    paintGroup(assetWorkspaceModel({ assetState: { watchlists: [{ id: 'main', name: '旧组', items: mixedItems }] } }).watchlistItems);
    await flush();
    assert.deepEqual(Array.from(env.doc.querySelectorAll('.asset-wl-mgr-code'), row => row.textContent), mixedKeys);
    env.doc.querySelectorAll('.asset-wl-mgr-stock')[1].click();
    await flush();
    env.doc.querySelector('.asset-wl-mgr-rail-btn').click();
    await flush();
    assert.deepEqual(reordered.at(-1), ['main', ['700', '00700.HK', '600519', '600519.SH', 'SH600519']]);
    env.doc.querySelector('.asset-wl-mgr-tools-right button').click();
    await flush();
    assert.deepEqual(removed.at(-1), ['main', '700']);

    // The detail star also represents membership, not a choice of a particular saved key.
    removed.length = 0;
    const indexOnly = { id: 'index-only', name: '同码指数', items: [{ asset: '0700.HK', asset_type: 'index', name: '指数' }] };
    const indexRow = assetWorkspaceModel({ assetState: { watchlists: [indexOnly] } }).watchlistItems[0];
    wb.paint({ ...baseShell, assets: {
      section: 'assets', accountNamespace: 'u1', symbol: '00700.HK', assetIdentity: '00700.HK',
      assetName: '腾讯控股', activeTopic: 'overview', topicTabs: [],
      watchlists: [{ id: 'main', name: '旧组' }, { id: 'single', name: '单条' }, indexOnly, { id: 'mixed', name: '混合' }],
      watchlistItems: [...legacyRows, { ...legacyRows[0], listId: 'single', listName: '单条' }, indexRow,
        { ...indexRow, listId: 'mixed' }, { ...legacyRows[2], listId: 'mixed' }],
      onRemoveWatchlistItem: async (id, code) => { removed.push([id, code]); },
    } });
    await flush();
    container.querySelector('.asset-star-btn').click();
    await flush();
    const starItems = container.querySelectorAll('.asset-star-pop-item');
    starItems[0].click();
    await flush();
    assert.deepEqual(removed, []);
    assert.match(container.querySelector('.asset-star-popover').textContent, /板块管理/);
    starItems[2].click();
    starItems[3].click();
    await flush();
    assert.deepEqual(removed, []);
    assert.equal(indexRow.storedSymbol, '0700.HK');
    assert.equal(starItems[2].getAttribute('aria-checked'), 'false');
    assert.equal(starItems[3].getAttribute('aria-checked'), 'true');
    starItems[1].click();
    await flush();
    assert.deepEqual(removed, [['single', '700.HK']]);

    // Detail view with listDrawerOpen + corrupt localStorage on 600519.SH
    wb.paint({
      ...baseShell,
      assets: {
        section: 'assets',
        accountNamespace: 'u1',
        draftInstanceId: 'd1',
        symbol: '600519.SH',
        assetIdentity: '600519.SH',
        assetName: '贵州茅台',
        activeTopic: 'overview',
        title: '贵州茅台',
        listDrawerOpen: true,
        watchlistItems: [
          { symbol: '600519.SH', name: '贵州茅台' },
          { symbol: '000001.SZ', name: '平安银行' },
          ...aliasRows,
        ],
        topicTabs: [{ id: 'overview', label: '概览', active: true }],
      },
    });
    await flush();

    // Verify StockResonancePanel survived corrupt localStorage & renders autosave + confirm/undo
    const panel = container.querySelector('[data-stock-resonance-panel]');
    assert.ok(panel, 'StockResonancePanel must render without crashing on corrupt localStorage');
    assert.match(panel.querySelector('[data-resonance-autosave]').textContent, /离线暂存本机|已同步至逻辑库/);
    const policyNoteInput = panel.querySelector('[data-resonance-dim="policy"] input.rwb-resonance-note');
    assert.equal(policyNoteInput.value, 'keep-text');

    // Reset confirm -> confirm -> undo flow
    panel.querySelector('[data-resonance-reset]').click();
    await flush();
    assert.ok(panel.querySelector('[data-resonance-reset-confirm]'), 'reset must show inline confirm');
    panel.querySelector('[data-resonance-reset-confirm]').click();
    await flush();
    assert.equal(panel.querySelector('[data-resonance-dim="policy"] input.rwb-resonance-note').value, '');
    const undoBtn = panel.querySelector('[data-resonance-undo]');
    assert.ok(undoBtn, 'confirmed reset must offer undo button');
    undoBtn.click();
    await flush();
    assert.equal(panel.querySelector('[data-resonance-dim="policy"] input.rwb-resonance-note').value, 'keep-text');

    // Verify AssetWorkspace watchlist drawer data-asset-list-code includes Chinese name and resets hidden on clear
    const drawerRows = container.querySelectorAll('[data-asset-list-code]');
    assert.equal(drawerRows.length, 6);
    assert.ok(drawerRows[0].getAttribute('data-asset-list-code').includes('贵州茅台'));
    drawerRows[0].hidden = true; // Simulate app.mjs:3072 legacy input handler hiding a row
    const drawerQuery = container.querySelector('[data-asset-list-query]');
    const nativeValueSetter = Object.getOwnPropertyDescriptor(env.win.HTMLInputElement.prototype, 'value').set;
    for (const [term, expected] of aliases) {
      nativeValueSetter.call(drawerQuery, term);
      drawerQuery.dispatchEvent(new env.FakeEvent('input', { bubbles: true }));
      await flush();
      const rows = container.querySelectorAll('[data-asset-watchlist-symbol]');
      assert.deepEqual(Array.from(rows, row => row.getAttribute('data-asset-watchlist-symbol')).sort(), expected, term);
    }
    nativeValueSetter.call(drawerQuery, '无匹配');
    drawerQuery.dispatchEvent(new env.FakeEvent('input', { bubbles: true }));
    drawerQuery.dispatchEvent(new env.FakeEvent('change', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('.asset-wl-filter-empty'), '0-match filter must render inline empty hint');
    container.querySelector('[data-asset-list-filter-clear]').click();
    await flush();
    assert.equal(drawerQuery.value, '');
    const restoredRows = container.querySelectorAll('[data-asset-list-code]');
    assert.equal(restoredRows.length, 6);
    assert.equal(restoredRows[0].hidden, false, 'useLayoutEffect must clear row.hidden on filter clear');
    assert.equal(env.doc.activeElement, drawerQuery, 'clearing filter must refocus query input');

    // Verify array localStorage on 999999.SH does not crash
    wb.paint({
      ...baseShell,
      assets: {
        section: 'assets',
        accountNamespace: 'u1',
        draftInstanceId: 'd1',
        symbol: '999999.SH',
        assetIdentity: '999999.SH',
        assetName: '测试',
        activeTopic: 'overview',
        title: '测试',
        topicTabs: [{ id: 'overview', label: '概览', active: true }],
      },
    });
    await flush();
    assert.ok(container.querySelector('[data-stock-resonance-panel]'));
    wb.paint({ ...baseShell });
    await flush();
  } finally {
    env.cleanup();
    loaded?.cleanup();
  }
});

test('watchlist manager preserves saved keys except backend index aliases', () => {
  const keys = ['IXIC', 'US.IXIC', 'NDX', 'US.NDX'];
  const items = ['index', 'stock'].flatMap(asset_type => keys.map(asset => ({ asset, asset_type })));
  const rows = assetWorkspaceModel({ assetState: { watchlists: [{ id: 'main', items }] } }).watchlistItems;
  assert.deepEqual(rows.map(row => row.storedSymbol || row.symbol), ['IXIC', 'US.IXIC', 'NDX.GI', 'NDX.GI', ...keys]);
});
