import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const read = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
const uiNodeModules = path.join(rootDir, 'app/research_web/ui_frontend/node_modules');

const MALFORMED_THESIS_PAYLOADS = [
  { name: 'null element array', raw: '[null]', expectFallback: true },
  { name: 'empty object array', raw: '[{}]', expectFallback: true },
  {
    name: 'missing indicators field',
    raw: '[{"id":"x","name":"X","coreThesis":"","killSwitch":"","scenarios":[]}]',
    expectFallback: false,
  },
  {
    name: 'null scenario branch',
    raw: '[{"id":"x","name":"X","coreThesis":"","killSwitch":"","scenarios":[null],"indicators":[]}]',
    expectFallback: false,
  },
  {
    name: 'null indicator item',
    raw: '[{"id":"x","name":"X","coreThesis":"","killSwitch":"","scenarios":[],"indicators":[null]}]',
    expectFallback: false,
  },
];

function installFullDomHarness() {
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

  const doc = new FakeDocument();
  const win = {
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
    location: { origin: 'http://127.0.0.1:8088', hash: '#/frameworks' },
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
    Event: FakeEvent,
    CustomEvent: FakeEvent,
    KeyboardEvent: FakeEvent,
  };
  doc.defaultView = win;

  const store = new Map();
  const storageMock = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => {
      store.set(k, String(v));
    },
    removeItem: (k) => {
      store.delete(k);
    },
    clear: () => store.clear(),
  };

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
      disconnect() {}
    },
    requestAnimationFrame: win.requestAnimationFrame,
    cancelAnimationFrame: win.cancelAnimationFrame,
    localStorage: storageMock,
  });

  return {
    doc,
    storage: storageMock,
    restore() {
      for (const [k, v] of Object.entries(prev)) {
        if (v === undefined) delete globalThis[k];
        else globalThis[k] = v;
      }
    },
  };
}

test('SimulationWorkspace.tsx implements M3 FrameworkHub search/filter, sticky detail toolbars, and flattened sections', () => {
  const src = read('app/research_web/ui_frontend/src/SimulationWorkspace.tsx');

  assert.equal(src.includes('dangerouslySetInnerHTML'), false);
  assert.equal(src.includes('LegacyMarkup'), false);
  assert.equal(/<GlassCard\b/.test(src), false, 'SimulationWorkspace.tsx must flatten redundant GlassCard wrappers');

  // FrameworkHubView search, category filter pills, and borderless clear-filter empty state
  assert.ok(src.includes('data-framework-hub-filters=""'));
  assert.ok(src.includes('data-framework-search-clear=""'));
  assert.ok(src.includes('data-framework-domain='));
  assert.ok(src.includes('data-framework-clear-filters=""'));
  assert.ok(src.includes('清空筛选'));
  assert.match(src, /<StateView[\s\S]*?variant="empty"[\s\S]*?未找到匹配的研究框架/);

  // FrameworkDetailView & FrameworkNotFound sticky toolbar parity
  const detailViewSrc = src.slice(src.indexOf('function FrameworkDetailView('), src.indexOf('function EtfPaperView('));
  const stickyHeadCount = (detailViewSrc.match(/className="rwb-sticky-page-head"/g) || []).length;
  assert.equal(stickyHeadCount, 5, 'FrameworkDetailView must wrap all 4 fallback states and main toolbar in .rwb-sticky-page-head');
  assert.ok(detailViewSrc.includes('<nav className="embedded-toolbar" aria-label="框架导航">'));

  // Iframe ref stability & bot slot preserved
  assert.match(src, /<iframe[\s\S]*?key=\{detail\.slug\}[\s\S]*?data-native-framework=/);
  assert.match(src, /\[detail\?\.slug,\s*detail\?\.revision,\s*detail\?\.native\]/);
  assert.ok(src.includes('data-framework-bot-slot=""'));

  // StrategyValidationView & EtfPaperView flattened hairline sections with preserved hooks
  assert.ok(src.includes('className="sim-ops-section"'));
  for (const attr of [
    'data-etf-workspace=""',
    'data-etf-replay=""',
    'data-etf-run=""',
    'data-strategy-validation=""',
    'data-strategy-import=""',
    'data-strategy-config=""',
    'data-strategy-history=""',
    'data-strategy-result=""',
    'data-strategy-events=""',
    'data-strategy-event-rule=""',
    'strategy-events-prev',
    'strategy-events-next',
  ]) {
    assert.ok(src.includes(attr), `SimulationWorkspace.tsx must preserve ${attr}`);
  }
});

test('ThesisSandboxPanel.tsx validates malformed localStorage payloads and supports custom indicators + reset confirm/undo', async (t) => {
  const src = read('app/research_web/ui_frontend/src/ThesisSandboxPanel.tsx');

  assert.ok(src.includes("import './styles/phase3-simulation.css';"));
  assert.ok(src.includes('export function normalizeThesesList('));
  assert.ok(src.includes('已自动保存至本机'));
  assert.ok(src.includes('data-thesis-persistence=""'));
  assert.ok(src.includes('data-thesis-add-indicator=""'));
  assert.ok(src.includes('data-thesis-remove-indicator={ind.id}'));
  assert.ok(src.includes('添加观测指标'));
  assert.ok(src.includes('重置推演'));
  assert.ok(src.includes('data-thesis-reset=""'));
  assert.ok(src.includes('data-thesis-reset-confirm=""'));
  assert.ok(src.includes('data-thesis-reset-cancel=""'));
  assert.ok(src.includes('data-thesis-reset-undo=""'));
  assert.ok(src.includes('撤销重置'));

  // Runtime render regression test across all 5 malformed localStorage payloads when node_modules is installed
  const tsPath = path.join(uiNodeModules, 'typescript/lib/typescript.js');
  const reactPath = path.join(uiNodeModules, 'react/index.js');
  const serverPath = path.join(uiNodeModules, 'react-dom/server.node.js');
  if (!fs.existsSync(tsPath) || !fs.existsSync(reactPath) || !fs.existsSync(serverPath)) {
    t.skip('ui_frontend/node_modules not installed in pre-build unit lane');
    return;
  }

  const tsMod = await import(pathToFileURL(tsPath).href);
  const ts = tsMod.default || tsMod;
  const ReactMod = await import(pathToFileURL(reactPath).href);
  const React = ReactMod.default || ReactMod;
  const ReactDomServer = await import(pathToFileURL(serverPath).href);
  const renderToStaticMarkup = ReactDomServer.renderToStaticMarkup || ReactDomServer.default?.renderToStaticMarkup;

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-thesis-sandbox-'));
  const prevStorage = globalThis.localStorage;
  try {
    fs.writeFileSync(
      path.join(tmpDir, 'package.json'),
      JSON.stringify({ type: 'commonjs' }),
      'utf8',
    );
    fs.mkdirSync(path.join(tmpDir, 'styles'), { recursive: true });
    fs.writeFileSync(path.join(tmpDir, 'styles/batch4-research-depth.css'), '', 'utf8');
    fs.writeFileSync(path.join(tmpDir, 'styles/phase3-simulation.css'), '', 'utf8');
    fs.writeFileSync(
      path.join(tmpDir, 'node_modules_bridge.cjs'),
      `module.exports = { react: require(${JSON.stringify(reactPath)}) };`,
      'utf8',
    );
    const compileFile = (fileName) => {
      const source = read(`app/research_web/ui_frontend/src/${fileName}`);
      const transpiled = ts.transpileModule(source, {
        compilerOptions: {
          module: ts.ModuleKind.CommonJS,
          target: ts.ScriptTarget.ES2022,
          jsx: ts.JsxEmit.ReactJSX,
          esModuleInterop: true,
        },
        fileName,
      });
      const outPath = path.join(tmpDir, fileName.replace(/\.tsx?$/, '.js'));
      // Rewrite react/react/jsx-runtime imports to resolve from ui_frontend/node_modules
      const rewritten = transpiled.outputText
        .replace(/require\("react\/jsx-runtime"\)/g, `require(${JSON.stringify(path.join(uiNodeModules, 'react/jsx-runtime.js'))})`)
        .replace(/require\("react"\)/g, `require(${JSON.stringify(reactPath)})`);
      fs.writeFileSync(outPath, rewritten, 'utf8');
      return outPath;
    };
    compileFile('icons.tsx');
    compileFile('components.tsx');
    const thesisOut = compileFile('ThesisSandboxPanel.tsx');

    const { ThesisSandboxPanel, normalizeThesesList } = await import(`${pathToFileURL(thesisOut).href}?t=${Date.now()}`);

    const storageMap = new Map();
    globalThis.localStorage = {
      getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
      setItem: (k, v) => storageMap.set(k, String(v)),
      removeItem: (k) => storageMap.delete(k),
      clear: () => storageMap.clear(),
    };

    for (const tc of [...MALFORMED_THESIS_PAYLOADS, { name: 'invalid json', raw: '{bad-json', expectFallback: true }]) {
      storageMap.set('rwb.living.thesis.sandbox.v1', tc.raw);
      const html = renderToStaticMarkup(React.createElement(ThesisSandboxPanel));
      assert.ok(html.includes('data-thesis-sandbox=""'), `ThesisSandboxPanel must render without crashing for ${tc.name}`);
      assert.ok(html.includes('已自动保存至本机'), `Must show persistence indicator for ${tc.name}`);
      if (tc.expectFallback) {
        assert.ok(html.includes('宏观流动性与风格轮动'), `Must restore default theses for ${tc.name}`);
      } else {
        assert.ok(html.includes('data-thesis-preset="x"'), `Must normalize valid partial thesis for ${tc.name}`);
      }
    }

    // Direct normalizeThesesList checks
    const missingIndicators = normalizeThesesList(JSON.parse(MALFORMED_THESIS_PAYLOADS[2].raw));
    assert.equal(missingIndicators.length, 1);
    assert.deepEqual(missingIndicators[0].indicators, []);
    assert.deepEqual(missingIndicators[0].scenarios, []);

    const nullScenario = normalizeThesesList(JSON.parse(MALFORMED_THESIS_PAYLOADS[3].raw));
    assert.deepEqual(nullScenario[0].scenarios, []);

    const nullIndicator = normalizeThesesList(JSON.parse(MALFORMED_THESIS_PAYLOADS[4].raw));
    assert.deepEqual(nullIndicator[0].indicators, []);
  } finally {
    if (prevStorage === undefined) delete globalThis.localStorage;
    else globalThis.localStorage = prevStorage;
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('EventLabSection.tsx styles all disclosures with chevron icons, adds filter clear, and preserves data-event-* hooks', () => {
  const src = read('app/research_web/ui_frontend/src/EventLabSection.tsx');

  assert.ok(src.includes("import './styles/phase3-simulation.css';"));
  assert.equal(/<details(?:\s*>|\s+className="(?!rwb-ev-disclosure))/.test(src), false, 'All <details> in EventLabSection.tsx must use .rwb-ev-disclosure');

  const disclosureCount = (src.match(/<details className="rwb-ev-disclosure">/g) || []).length;
  const summaryCount = (src.match(/<summary className="rwb-ev-disclosure-summary">/g) || []).length;
  const chevronCount = (src.match(/className="rwb-ev-disclosure-chevron"/g) || []).length;
  assert.ok(disclosureCount >= 10, `Expected >= 10 styled disclosures, got ${disclosureCount}`);
  assert.equal(summaryCount, disclosureCount, 'Every .rwb-ev-disclosure must have .rwb-ev-disclosure-summary');
  assert.equal(chevronCount, disclosureCount, 'Every .rwb-ev-disclosure must render .rwb-ev-disclosure-chevron');

  assert.ok(src.includes('data-event-search-clear=""'));
  assert.ok(src.includes('data-event-filter-clear=""'));
  assert.ok(src.includes('className="rwb-sticky-page-head"'));
  assert.ok(src.includes('className="event-lab-study-list"'));
  assert.ok(src.includes('className="event-lab-score-list"'));

  for (const attr of [
    'data-event-lab=',
    'data-event-timeline=',
    'data-event-score=',
    'data-event-filters=""',
    'data-event-filter="period"',
    'data-event-filter="market"',
    'data-event-filter="category"',
    'data-event-filter="q"',
    'data-event-item',
    'data-event-select=',
    'data-event-detail=',
    'data-event-revise=""',
    'data-event-split=""',
    'data-event-merge=""',
    'data-event-create=""',
    'data-event-source=""',
    'data-event-schedule=""',
    'data-event-study=""',
    'data-event-import=""',
    'data-event-calendar=""',
    'data-event-native=""',
    'data-event-links=""',
    'data-event-study-run=',
    'data-event-seal=""',
    'data-event-evaluate=""',
  ]) {
    assert.ok(src.includes(attr), `EventLabSection.tsx must preserve ${attr}`);
  }
});

test('ReportsWorkspace.tsx implements borderless editorial hairline list, MCP guide, review controls, and sticky fallback views', () => {
  const src = read('app/research_web/ui_frontend/src/ReportsWorkspace.tsx');
  const bundleSrc = [
    src,
    read('app/research_web/ui_frontend/src/ReportNavShell.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportSeriesView.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportSeriesSettingsDrawer.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportLibraryViews.tsx'),
  ].join('\n');

  assert.equal(bundleSrc.includes('dangerouslySetInnerHTML'), false);
  assert.equal(bundleSrc.includes('LegacyMarkup'), false);
  assert.equal(/<GlassCard\b/.test(bundleSrc), false, 'Reports workspace modules must flatten GlassCard wrappers into borderless hairline sections');
  assert.ok(/<GlassModal\b/.test(src), 'ReportsWorkspace.tsx uses global GlassModal primitives');

  for (const attr of [
    'data-rwb-react-reports="true"',
    'data-report-workspace=""',
    'data-report-nav-create=""',
    'data-report-workflow-detail={detail.id}',
    'data-report-run-select=""',
    'data-cancel-report-run={run.id}',
    'data-approve-report-run={run.id}',
    'data-reject-report-run={run.id}',
    'data-upload-report-artifact={run.id}',
    'data-report-schedule-form={detail.id}',
    'name="kind"',
    'name="dispatch_mode"',
    'name="once_at"',
    'name="weekday"',
    'name="hour"',
    'name="minute"',
    'data-report-trigger=""',
    'data-report-mainline=""',
    'data-report-advanced-policy=""',
  ]) {
    assert.ok(bundleSrc.includes(attr), `Reports workspace modules must preserve ${attr}`);
  }

  // Fallback states (!allowed, invalid, !detail) live inside unified 2-page top bar shell with borderless StateView (no 220px left sidebar)
  const workspaceFn = src.slice(src.indexOf('export function ReportsWorkspace('));
  assert.ok(workspaceFn.includes('data-report-top-bar=""'), 'ReportsWorkspace wraps non-editor views in clean top-bar shell');
  assert.equal(workspaceFn.includes('<ReportNavShell'), false, 'ReportsWorkspace removes 220px secondary left tree');
  assert.match(workspaceFn, /<StateView[\s\S]*?variant="empty"[\s\S]*?暂无报告工作流管理权限/);
  assert.match(workspaceFn, /<StateView[\s\S]*?variant="empty"[\s\S]*?报告地址无效/);
  assert.match(workspaceFn, /<StateView[\s\S]*?variant="empty"[\s\S]*?报告项目不存在或不可访问/);
});

test('phase3-simulation.css, phase3-skills-reports.css, and reports.css satisfy M3 styling and strict CSS token budgets', () => {
  const simCss = read('app/research_web/ui_frontend/src/styles/phase3-simulation.css');
  const skillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');
  const repCss = read('app/research_web/ui_frontend/src/styles/reports.css');

  for (const [name, raw] of [
    ['phase3-simulation.css', simCss],
    ['phase3-skills-reports.css', skillsCss],
    ['reports.css', repCss],
  ]) {
    const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');
    const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
      .map((m) => Number(m[1]))
      .filter((v) => v > 3);
    assert.deepEqual(barePx, [], `${name} must have 0 bare px > 3px, got ${barePx.join(', ')}`);
    const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
    assert.deepEqual(bareHex, [], `${name} must have 0 bare hex literals, got ${bareHex.join(', ')}`);
  }

  // phase3-simulation.css M3 rules (.framework-symbol uses borderless soft well per UI_STANDARDS)
  assert.match(simCss, /\.framework-symbol\s*\{[^}]*border:\s*0;[^}]*background:\s*color-mix\(in srgb, var\(--text\) 6%, transparent\)/s);
  assert.equal(/\.framework-symbol\s*\{[^}]*border:\s*1px solid var\(--text\)/.test(simCss), false);
  assert.ok(simCss.includes('.rwb-thesis-sandbox .rwb-indicator-list'));
  assert.ok(simCss.includes('.rwb-thesis-sandbox .rwb-indicator-row'));
  assert.match(simCss, /@media\s*\(max-width:\s*45rem\)\s*\{[\s\S]*?\.rwb-thesis-sandbox\s+\.rwb-indicator-row/);
  assert.match(simCss, /@media\s*\(max-width:\s*42rem\)\s*\{[\s\S]*?\.event-lab\s+\.event-lab-study-list/);
  assert.match(simCss, /\.event-lab\s+\.rwb-ev-disclosure\[open\]\s*>\s*\.rwb-ev-disclosure-summary\s+\.rwb-ev-disclosure-chevron\s*\{[^}]*transform:\s*rotate\(180deg\)/s);

  // reports.css M3 & Plan A Studio rules
  assert.ok(repCss.includes('.rwb-rep-studio'));
  assert.ok(repCss.includes('.rwb-rep-pipeline'));
  assert.ok(repCss.includes('.rwb-rep-rail-list'));
  assert.match(repCss, /\.report-schedule-form input\[type='datetime-local'\][\s\S]*?var\(--control-line\)/s);
  assert.match(repCss, /\.report-schedule-form input\[type='number'\][\s\S]*?var\(--space-8\)/s);
});

test('compiled shell-dist renders SimulationWorkspace, ThesisSandboxPanel (including malformed localStorage), EventLabSection, and ReportsWorkspace', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const thesisSrcPath = path.join(rootDir, 'app/research_web/ui_frontend/src/ThesisSandboxPanel.tsx');
  const shellIsStaleForThesis =
    process.env.RWB_REQUIRE_SHELL_DIST !== '1' &&
    fs.statSync(shellDistEntry).mtimeMs < fs.statSync(thesisSrcPath).mtimeMs;

  const bundle = await import(pathToFileURL(shellDistEntry).href);
  assert.equal(typeof bundle.createWorkbench, 'function');
  assert.equal(typeof bundle.SimulationWorkspace, 'function');
  assert.equal(typeof bundle.EventLabSection, 'function');
  assert.equal(typeof bundle.ReportsWorkspace, 'function');

  const { parseRoute } = await import(pathToFileURL(path.join(rootDir, 'app/research_web/ui/core.mjs')).href);
  const { primaryRailModel } = await import(pathToFileURL(path.join(rootDir, 'app/research_web/ui/shell.mjs')).href);
  const { simulationWorkspaceModel } = await import(pathToFileURL(path.join(rootDir, 'app/research_web/ui/simulation-bridge.mjs')).href);
  const { reportsWorkspaceModel, topbarModel } = await import(pathToFileURL(path.join(rootDir, 'app/research_web/ui/shell-bridge.mjs')).href);

  const env = installFullDomHarness();
  const flush = () => new Promise((r) => setTimeout(r, 0));
  const baseShell = (section, hash) => ({
    className: 'app-shell',
    topbar: topbarModel({
      route: { page: section, raw: hash },
      page: section,
      runtime: { connected: true, credential_configured: true },
      account: { id: 'acct-1', username: 'alice', role: 'admin', primary: true },
    }),
    rail: primaryRailModel({
      route: { page: section },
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
    const host = env.doc.createElement('div');
    env.doc.body.appendChild(host);

    // 1. Verify all 5 malformed localStorage payloads mount SimulationWorkspace (mode="frameworks") + ThesisSandboxPanel without crashing
    if (!shellIsStaleForThesis) {
      for (const tc of MALFORMED_THESIS_PAYLOADS) {
        env.storage.setItem('rwb.living.thesis.sandbox.v1', tc.raw);
        const itemHost = env.doc.createElement('div');
        env.doc.body.appendChild(itemHost);
        const wb = bundle.createWorkbench(itemHost);
        wb.paint({
          ...baseShell('frameworks', '#/frameworks'),
          page: '',
          simulation: simulationWorkspaceModel({
            route: parseRoute('#/frameworks'),
            frameworkState: {
              status: 'ready',
              catalog: {
                items: [
                  { slug: 'gold', version: '1.0', status: '可用' },
                  { slug: 'dollar', version: '1.0', status: '可用' },
                ],
              },
            },
          }),
        });
        await flush();
        assert.ok(itemHost.querySelector('[data-thesis-sandbox]'), `Compiled bundle must render ThesisSandboxPanel for ${tc.name}`);
        assert.ok(itemHost.querySelector('[data-thesis-persistence]'), `Must render persistence indicator for ${tc.name}`);
        if (tc.expectFallback) {
          assert.ok(itemHost.querySelector('[data-thesis-preset="macro-style-rotation"]'), `Must fall back to defaults for ${tc.name}`);
        } else {
          assert.ok(itemHost.querySelector('[data-thesis-preset="x"]'), `Must keep normalized thesis for ${tc.name}`);
        }
      }
    }

    // 2. Interactive FrameworkHub filtering + ThesisSandbox indicator add/remove + reset confirm/undo
    env.storage.clear();
    const wb = bundle.createWorkbench(host);
    wb.paint({
      ...baseShell('frameworks', '#/frameworks'),
      page: '',
      simulation: simulationWorkspaceModel({
        route: parseRoute('#/frameworks'),
        frameworkState: {
          status: 'ready',
          catalog: {
            items: [
              { slug: 'gold', version: '1.0', status: '可用' },
              { slug: 'dollar', version: '1.0', status: '可用' },
            ],
          },
        },
      }),
    });
    await flush();

    // Domain filter pill reduces rendered framework cards, then ALL restores
    const liquidityPill = host.querySelector('[data-framework-domain="LIQUIDITY"]');
    assert.ok(liquidityPill);
    liquidityPill.click();
    await flush();
    assert.equal(host.querySelectorAll('[data-framework-card]').length, 1);
    host.querySelector('[data-framework-domain="ALL"]').click();
    await flush();
    assert.ok(host.querySelectorAll('[data-framework-card]').length >= 2);

    // Add indicator & remove indicator in ThesisSandboxPanel
    const initialInds = host.querySelectorAll('[data-thesis-indicator]').length;
    host.querySelector('[data-thesis-add-indicator]').click();
    await flush();
    assert.equal(host.querySelectorAll('[data-thesis-indicator]').length, initialInds + 1);
    const removeBtns = host.querySelectorAll('[data-thesis-remove-indicator]');
    removeBtns[removeBtns.length - 1].click();
    await flush();
    assert.equal(host.querySelectorAll('[data-thesis-indicator]').length, initialInds);

    // Trigger reset confirm + confirm + undo
    host.querySelector('[data-thesis-add-indicator]').click();
    await flush();
    host.querySelector('[data-thesis-reset]').click();
    await flush();
    const confirmBtn = host.querySelector('[data-thesis-reset-confirm]');
    assert.ok(confirmBtn, 'Clicking 重置推演 must show 确认重置 button');
    confirmBtn.click();
    await flush();
    assert.equal(host.querySelectorAll('[data-thesis-indicator]').length, initialInds);
    const undoBtn = host.querySelector('[data-thesis-reset-undo]');
    assert.ok(undoBtn, 'Confirming reset must offer 撤销重置 button');
    undoBtn.click();
    await flush();
    assert.equal(host.querySelectorAll('[data-thesis-indicator]').length, initialInds + 1);

    // 3. FrameworkNotFound sticky toolbar & EventLab disclosures
    wb.paint({
      ...baseShell('frameworks', '#/frameworks/non-existent'),
      page: '',
      simulation: simulationWorkspaceModel({
        route: parseRoute('#/frameworks/non-existent'),
        frameworkState: { status: 'ready', catalog: { items: [{ slug: 'gold' }] } },
      }),
    });
    await flush();
    assert.ok(host.querySelector('.framework-not-found .rwb-sticky-page-head .embedded-toolbar'));

    wb.paint({
      ...baseShell('simulation', '#/simulation/events'),
      page: '',
      simulation: simulationWorkspaceModel({
        route: parseRoute('#/simulation/events'),
        eventResearch: { state: { view: 'studies', events: [], studies: [{ id: 'st-1', title: '研究1' }], filters: {}, selected: [] } },
      }),
    });
    await flush();
    assert.ok(host.querySelector('.rwb-ev-disclosure .rwb-ev-disclosure-summary .rwb-ev-disclosure-chevron'));

    // The desk is the default. Project management and old project links stay addressable.
    wb.paint({
      ...baseShell('reports', '#/reports'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports'),
        reportWorkspace: { allowed: true, items: [] },
      }),
    });
    await flush();
    assert.ok(host.querySelector('[aria-label="研报工作空间"]'));
    assert.ok(host.querySelector('[data-report-top-bar]'));
    assert.equal(host.querySelector('.rwb-rn-sidebar'), null);
    assert.ok(host.querySelector('[aria-label="搜索报告和期次"]'));
    wb.paint({
      ...baseShell('reports', '#/reports?view=workflows'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports?view=workflows'),
        reportWorkspace: {
          allowed: true,
          items: [
            { id: 'rep-1', name: 'ETF周报', status: 'enabled', current_version: 2, delivery_formats: ['html', 'md'], is_due: true },
            { id: 'rep-2', name: '宏观月报', status: 'draft', current_version: null, delivery_formats: ['pdf'], is_due: false },
          ],
        },
      }),
    });
    await flush();
    assert.ok(host.querySelector('[data-report-top-bar]'));
    assert.equal(host.querySelector('.rwb-rn-sidebar'), null);
    assert.ok(host.textContent.includes('ETF周报'));
    assert.ok(host.textContent.includes('宏观月报'));
    assert.ok(host.querySelector('[data-report-nav-create]'));

    wb.paint({
      ...baseShell('reports', '#/reports/huaan-etf-weekly?tab=configuration'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports/huaan-etf-weekly?tab=configuration'),
        reportWorkspace: {
          allowed: true,
          items: [],
          detail: {
            id: 'huaan-etf-weekly',
            name: '华安ETF周报',
            status: 'enabled',
            current_version: 2,
            delivery_formats: ['docx'],
            weekly_production: { enabled: true, data_source: 'wind_client_api', prepared_version: 3 },
            versions: [{ current: true, version: 2, published: true, manifest: { resources: [], blocks: [] } }],
            runs: [],
          },
        },
      }),
    });
    await flush();
    assert.ok(host.querySelector('[data-report-schedule-form="huaan-etf-weekly"]'));
    assert.ok(host.querySelector('select[name="dispatch_mode"]'));
    assert.ok(host.querySelector('input[name="hour"]'));

    wb.paint({
      ...baseShell('reports', '#/reports/missing-proj'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports/missing-proj'),
        reportWorkspace: { allowed: true, items: [], detail: null },
      }),
    });
    await flush();
    assert.ok(host.querySelector('[data-report-workspace] [data-report-top-bar]'));
    assert.ok(host.querySelector('[data-report-workspace] .rwb-state[data-variant="empty"]'));
    assert.ok(host.textContent.includes('返回全部报告'));

    wb.paint({
      ...baseShell('reports', '#/reports/a/b'),
      page: '',
      reports: reportsWorkspaceModel({
        route: parseRoute('#/reports/a/b'),
        reportWorkspace: { allowed: true, items: [] },
      }),
    });
    await flush();
    assert.ok(host.querySelector('[data-report-workspace] .rwb-state[data-variant="empty"]'));
    assert.ok(host.textContent.includes('返回全部报告'));
  } finally {
    env.restore();
  }
});
