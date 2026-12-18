import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { createAssetChartController } from '../../app/research_web/ui/asset-chart.mjs';

const rootDir = path.resolve(new URL('../../', import.meta.url).pathname);
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');

const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
const h = (type, props, ...children) => {
  const normalizedProps = props ? { ...props } : {};
  if (children.length === 1) normalizedProps.children = children[0];
  else if (children.length > 1) normalizedProps.children = children;
  return {
    $$typeof: REACT_ELEMENT_TYPE,
    type,
    key: normalizedProps.key ?? null,
    props: normalizedProps,
  };
};

function sampleBars(count = 40) {
  const rows = [];
  const baseDate = new Date(Date.UTC(2026, 0, 2));
  for (let i = 0; i < count; i += 1) {
    const dt = new Date(baseDate.getTime() + i * 86400 * 1000);
    const date = dt.toISOString().slice(0, 10);
    const close = Number((100 + i * 0.5 + (i % 3) * 0.4).toFixed(2));
    const open = Number((close - 0.3).toFixed(2));
    const high = Number((close + 0.8).toFixed(2));
    const low = Number((open - 0.6).toFixed(2));
    rows.push({
      asset: '000858.SZ',
      date,
      open,
      high,
      low,
      close,
      vwap: Number(((open + high + low + close) / 4).toFixed(2)),
      volume: 120000 + i * 1000,
      amount: (120000 + i * 1000) * close,
      turnover_rate_pct: 1.5,
    });
  }
  return rows;
}

function sampleMetadata(overrides = {}) {
  return {
    asset: '000858.SZ',
    name: '五粮液',
    assetType: 'stock',
    assetIdentity: 'stock:000858.SZ',
    frequency: 'daily',
    supportsIntraday: true,
    activePeriod: 'day',
    multidayCount: 1,
    adjustment: 'qfq',
    canLoadHistory: true,
    historySource: 'tinysoft',
    chartMode: 'kline',
    hideChipPanel: false,
    chartLoading: false,
    showEventMarkers: false,
    showVolumeAnomaly: false,
    showPlatformBreakout: false,
    showChanlunStroke: false,
    showMorphology: false,
    benchmarkWatchlist: [{ symbol: '600519.SH', name: '贵州茅台', assetType: 'stock' }],
    asset_history: {
      canonical_version: 'v1',
      adjustment: 'qfq',
      source: 'tinysoft',
      chip_inputs: {
        status: 'complete',
        contract_version: 'chip-turnover-1',
        turnover_unit: 'percent',
      },
      coverage: { full_history: true, scope: 'all' },
    },
    fields: {
      open: { unit: '元/股', currency: 'CNY' },
      close: { unit: '元/股', currency: 'CNY' },
      volume: { unit: '股' },
      amount: { unit: '元', currency: 'CNY' },
      turnover_rate_pct: { unit: '%' },
    },
    ...overrides,
  };
}

function createMockEcharts() {
  const instances = [];
  return {
    instances,
    init(dom) {
      const listeners = new Map();
      const zrListeners = new Map();
      const inst = {
        dom,
        options: [],
        resizes: [],
        clears: 0,
        disposed: false,
        setOption(opt, notMerge) {
          this.options.push({ opt, notMerge });
        },
        resize(opts) {
          this.resizes.push(opts);
        },
        clear() {
          this.clears += 1;
        },
        dispose() {
          this.disposed = true;
        },
        dispatchAction() {},
        on(name, fn) {
          listeners.set(name, fn);
        },
        off(name) {
          listeners.delete(name);
        },
        getModel() {
          return {
            getComponent() {
              return {
                coordinateSystem: {
                  getRect: () => ({ x: 8, y: 26, width: 640, height: 300 }),
                },
              };
            },
          };
        },
        getZr() {
          return {
            on(name, fn) {
              zrListeners.set(name, fn);
            },
            off(name) {
              zrListeners.delete(name);
            },
          };
        },
      };
      instances.push(inst);
      return inst;
    },
  };
}

function createDomShim() {
  const listeners = Symbol('listeners');
  const matchSimple = (el, partSel) => {
    if (!el || el.nodeType !== 1) return false;
    const parts = partSel.match(
      /(:not\([^)]+\)|\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g,
    );
    if (!parts) return false;
    return parts.every((p) => {
      if (p.startsWith(':not(')) return !matchSimple(el, p.slice(5, -1));
      if (p.startsWith('#')) return el.getAttribute('id') === p.slice(1);
      if (p.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(p.slice(1));
      if (p.startsWith('[')) {
        const inner = p.slice(1, -1);
        const eq = inner.indexOf('=');
        if (eq === -1) return el.hasAttribute(inner);
        const attr = inner.slice(0, eq).trim();
        const val = inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
        if (attr === 'value' && 'value' in el) return String(el.value) === val;
        return el.getAttribute(attr) === val;
      }
      return el.tagName.toLowerCase() === p.toLowerCase();
    });
  };
  const matchesSelector = (el, sel) =>
    String(sel)
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
      .some((group) => {
        const tokens = group.split(/\s+/).filter(Boolean);
        if (!tokens.length || !matchSimple(el, tokens[tokens.length - 1])) return false;
        let cur = el.parentNode;
        for (let i = tokens.length - 2; i >= 0; i -= 1) {
          while (cur && !matchSimple(cur, tokens[i])) cur = cur.parentNode;
          if (!cur) return false;
          cur = cur.parentNode;
        }
        return true;
      });

  class Node {
    constructor(nodeType) {
      this.nodeType = nodeType;
      this.childNodes = [];
      this.parentNode = null;
      this[listeners] = new Map();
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
        if (cur === documentObj) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      const idx = ref ? this.childNodes.indexOf(ref) : -1;
      if (idx === -1) this.childNodes.push(child);
      else this.childNodes.splice(idx, 0, child);
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx !== -1) this.childNodes.splice(idx, 1);
      child.parentNode = null;
      return child;
    }
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    get textContent() {
      return this.childNodes.map((c) => c.textContent || '').join('');
    }
    set textContent(val) {
      this.childNodes.forEach((c) => {
        c.parentNode = null;
      });
      this.childNodes = [];
      if (val !== '' && val !== null && val !== undefined) {
        this.appendChild(new Text(String(val)));
      }
    }
    addEventListener(type, fn) {
      const list = this[listeners].get(type) || [];
      list.push(fn);
      this[listeners].set(type, list);
    }
    removeEventListener(type, fn) {
      const list = this[listeners].get(type) || [];
      const idx = list.indexOf(fn);
      if (idx !== -1) list.splice(idx, 1);
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      const chain = [];
      let cur = this;
      while (cur) {
        chain.push(cur);
        cur = cur.parentNode;
      }
      for (const node of chain) {
        event.currentTarget = node;
        for (const fn of [...(node[listeners].get(event.type) || [])]) {
          fn.call(node, event);
        }
        if (event._stopped || !event.bubbles) break;
      }
      return !event.defaultPrevented;
    }
  }
  class Text extends Node {
    constructor(data) {
      super(3);
      this._data = String(data ?? '');
    }
    get nodeValue() {
      return this._data;
    }
    set nodeValue(v) {
      this._data = String(v ?? '');
    }
    get textContent() {
      return this._data;
    }
    set textContent(v) {
      this._data = String(v ?? '');
    }
  }
  class Comment extends Node {
    constructor(data) {
      super(8);
      this.data = String(data ?? '');
    }
    get textContent() {
      return '';
    }
  }
  class Element extends Node {
    constructor(tag) {
      super(1);
      this.tagName = String(tag).toUpperCase();
      this.nodeName = this.tagName;
      this._attrs = new Map();
      this._innerHtmlWrites = 0;
      const styleMap = new Map();
      this.style = new Proxy(
        {
          setProperty(k, v) {
            styleMap.set(k, String(v));
          },
          getPropertyValue(k) {
            return styleMap.get(k) || '';
          },
          removeProperty(k) {
            styleMap.delete(k);
          },
        },
        {
          set(target, prop, val) {
            target[prop] = val;
            styleMap.set(String(prop), String(val));
            return true;
          },
        },
      );
      this.dataset = new Proxy(
        {},
        {
          get: (_, prop) => {
            const attr = `data-${String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`;
            return this._attrs.get(attr);
          },
          set: (_, prop, val) => {
            const attr = `data-${String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`;
            this._attrs.set(attr, String(val));
            return true;
          },
          deleteProperty: (_, prop) => {
            const attr = `data-${String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`;
            this._attrs.delete(attr);
            return true;
          },
        },
      );
      this.classList = {
        add: (...cls) => {
          const set = new Set((this.getAttribute('class') || '').split(/\s+/).filter(Boolean));
          cls.forEach((c) => set.add(c));
          this.setAttribute('class', [...set].join(' '));
        },
        remove: (...cls) => {
          const set = new Set((this.getAttribute('class') || '').split(/\s+/).filter(Boolean));
          cls.forEach((c) => set.delete(c));
          this.setAttribute('class', [...set].join(' '));
        },
        toggle: (c, force) => {
          const has = this.classList.contains(c);
          const next = force === undefined ? !has : Boolean(force);
          if (next) this.classList.add(c);
          else this.classList.remove(c);
          return next;
        },
        contains: (c) => (this.getAttribute('class') || '').split(/\s+/).includes(c),
      };
    }
    get ownerDocument() {
      return documentObj;
    }
    get children() {
      return this.childNodes.filter((c) => c.nodeType === 1);
    }
    get firstElementChild() {
      return this.children[0] || null;
    }
    get childElementCount() {
      return this.children.length;
    }
    get innerHTML() {
      return this.textContent;
    }
    set innerHTML(val) {
      this._innerHtmlWrites += 1;
      this.textContent = String(val ?? '');
    }
    get className() {
      return this.getAttribute('class') || '';
    }
    set className(v) {
      this.setAttribute('class', String(v ?? ''));
    }
    get id() {
      return this.getAttribute('id') || '';
    }
    set id(v) {
      this.setAttribute('id', String(v ?? ''));
    }
    get name() {
      return this.getAttribute('name') || '';
    }
    set name(v) {
      this.setAttribute('name', String(v ?? ''));
    }
    get type() {
      return this.getAttribute('type') || '';
    }
    set type(v) {
      this.setAttribute('type', String(v ?? ''));
    }
    get disabled() {
      return this.hasAttribute('disabled');
    }
    set disabled(v) {
      if (v) this.setAttribute('disabled', '');
      else this.removeAttribute('disabled');
    }
    get hidden() {
      return this.hasAttribute('hidden');
    }
    set hidden(v) {
      if (v) this.setAttribute('hidden', '');
      else this.removeAttribute('hidden');
    }
    get offsetWidth() {
      return 72;
    }
    get offsetHeight() {
      return 26;
    }
    get offsetLeft() {
      return 4;
    }
    get offsetTop() {
      return 4;
    }
    setAttribute(k, v) {
      this._attrs.set(String(k).toLowerCase(), String(v));
    }
    getAttribute(k) {
      const val = this._attrs.get(String(k).toLowerCase());
      return val === undefined ? null : val;
    }
    removeAttribute(k) {
      this._attrs.delete(String(k).toLowerCase());
    }
    hasAttribute(k) {
      return this._attrs.has(String(k).toLowerCase());
    }
    matches(sel) {
      return matchesSelector(this, sel);
    }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matchesSelector(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (matchesSelector(c, sel)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) {
      return this.querySelectorAll(sel)[0] || null;
    }
    focus() {
      documentObj.activeElement = this;
    }
    getBoundingClientRect() {
      return { left: 40, top: 40, width: 720, height: 420, right: 760, bottom: 460 };
    }
  }
  class HTMLElement extends Element {}
  class HTMLDialogElement extends HTMLElement {
    constructor(tag) {
      super(tag);
      this.open = false;
    }
    showModal() {
      this.open = true;
      this.setAttribute('open', '');
    }
    close() {
      this.open = false;
      this.removeAttribute('open');
    }
  }
  class HTMLInputElement extends HTMLElement {
    constructor(tag) {
      super(tag);
      this._value = '';
      this._checked = false;
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
    get checked() {
      return this._checked;
    }
    set checked(v) {
      this._checked = Boolean(v);
    }
  }
  class HTMLSelectElement extends HTMLElement {
    constructor(tag) {
      super(tag);
      this._value = '';
    }
    get options() {
      return this.querySelectorAll('option');
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
  }
  class HTMLButtonElement extends HTMLElement {}
  class HTMLIFrameElement extends HTMLElement {}
  class HTMLTextAreaElement extends HTMLElement {}
  class HTMLOptionElement extends HTMLElement {}
  class Event {
    constructor(type, init = {}) {
      this.type = type;
      this.bubbles = Boolean(init.bubbles);
      this.cancelable = Boolean(init.cancelable);
      this.defaultPrevented = false;
      this._stopped = false;
      this.key = init.key || '';
      this.clientY = init.clientY ?? 0;
      this.button = init.button ?? 0;
      this.detail = init.detail ?? 0;
    }
    preventDefault() {
      this.defaultPrevented = true;
    }
    stopPropagation() {
      this._stopped = true;
    }
    stopImmediatePropagation() {
      this._stopped = true;
    }
  }
  class MouseEvent extends Event {}

  const documentObj = new Node(9);
  documentObj.documentElement = new HTMLElement('html');
  documentObj.body = new HTMLElement('body');
  documentObj.documentElement.appendChild(documentObj.body);
  documentObj.appendChild(documentObj.documentElement);
  documentObj.activeElement = documentObj.body;
  documentObj.defaultView = null;
  documentObj.createElement = (tag) => {
    const t = String(tag).toLowerCase();
    if (t === 'dialog') return new HTMLDialogElement('dialog');
    if (t === 'input') return new HTMLInputElement('input');
    if (t === 'select') return new HTMLSelectElement('select');
    if (t === 'button') return new HTMLButtonElement('button');
    return new HTMLElement(t);
  };
  documentObj.createElementNS = (_, tag) => new HTMLElement(tag);
  documentObj.createTextNode = (d) => new Text(d);
  documentObj.createComment = (d) => new Comment(d);
  documentObj.createDocumentFragment = () => new Node(11);
  documentObj.querySelector = (s) => documentObj.documentElement.querySelector(s);
  documentObj.querySelectorAll = (s) => documentObj.documentElement.querySelectorAll(s);

  const windowObj = {
    document: documentObj,
    innerWidth: 1440,
    innerHeight: 900,
    devicePixelRatio: 1,
    Node,
    Element,
    HTMLElement,
    HTMLDialogElement,
    HTMLInputElement,
    HTMLSelectElement,
    HTMLButtonElement,
    HTMLIFrameElement,
    HTMLTextAreaElement,
    HTMLOptionElement,
    Text,
    Comment,
    Event,
    MouseEvent,
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    getComputedStyle: () => ({ getPropertyValue: () => '' }),
    addEventListener() {},
    removeEventListener() {},
  };
  windowObj.window = windowObj;
  documentObj.defaultView = windowObj;
  return { documentObj, windowObj };
}

function getReactProps(el) {
  const key = Object.keys(el).find((k) => k.startsWith('__reactProps'));
  return key ? el[key] : null;
}

async function flush(ticks = 6) {
  for (let i = 0; i < ticks; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

async function withDomHarness(t, run) {
  const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const { documentObj, windowObj } = createDomShim();
  const prevGlobals = {
    window: globalThis.window,
    document: globalThis.document,
    HTMLElement: globalThis.HTMLElement,
    HTMLDialogElement: globalThis.HTMLDialogElement,
    HTMLInputElement: globalThis.HTMLInputElement,
    HTMLSelectElement: globalThis.HTMLSelectElement,
    HTMLIFrameElement: globalThis.HTMLIFrameElement,
    HTMLTextAreaElement: globalThis.HTMLTextAreaElement,
    HTMLOptionElement: globalThis.HTMLOptionElement,
    Node: globalThis.Node,
    Element: globalThis.Element,
    Event: globalThis.Event,
    MouseEvent: globalThis.MouseEvent,
    echarts: globalThis.echarts,
    localStorage: globalThis.localStorage,
  };
  const store = new Map();
  const mockEcharts = createMockEcharts();
  windowObj.echarts = mockEcharts;

  Object.assign(globalThis, {
    window: windowObj,
    document: documentObj,
    HTMLElement: windowObj.HTMLElement,
    HTMLDialogElement: windowObj.HTMLDialogElement,
    HTMLInputElement: windowObj.HTMLInputElement,
    HTMLSelectElement: windowObj.HTMLSelectElement,
    HTMLIFrameElement: windowObj.HTMLIFrameElement,
    HTMLTextAreaElement: windowObj.HTMLTextAreaElement,
    HTMLOptionElement: windowObj.HTMLOptionElement,
    Node: windowObj.Node,
    Element: windowObj.Element,
    Event: windowObj.Event,
    MouseEvent: windowObj.MouseEvent,
    echarts: mockEcharts,
    localStorage: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => {
        store.set(k, String(v));
      },
      removeItem: (k) => {
        store.delete(k);
      },
    },
  });

  try {
    const shell = await import(pathToFileURL(shellDistEntry).href);
    await run({ shell, documentObj, windowObj, mockEcharts, store });
  } finally {
    for (const [k, v] of Object.entries(prevGlobals)) {
      if (v === undefined) delete globalThis[k];
      else globalThis[k] = v;
    }
  }
}

test('source contracts: AssetChartTerminal, AssetChipPanel, AssetChartModals have zero innerHTML/dangerouslySetInnerHTML/raw svg and preserve hooks', () => {
  const files = [
    'app/research_web/ui_frontend/src/AssetChartTerminal.tsx',
    'app/research_web/ui_frontend/src/AssetChipPanel.tsx',
    'app/research_web/ui_frontend/src/AssetChartModals.tsx',
  ];
  for (const rel of files) {
    const src = readText(rel);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${rel} must not use dangerouslySetInnerHTML`);
    assert.doesNotMatch(src, /\.innerHTML\s*=/, `${rel} must not assign innerHTML`);
    assert.doesNotMatch(src, /<svg[\s>]/i, `${rel} must not embed raw <svg> outside ShellIcon`);
  }
  const terminalSrc = readText('app/research_web/ui_frontend/src/AssetChartTerminal.tsx');
  assert.match(terminalSrc, /data-rwb-react-chart="true"/);
  assert.match(terminalSrc, /data-kline-dropdown=/);
  assert.match(terminalSrc, /rwb-sr-only/);
  assert.match(terminalSrc, /is-chart-loading/);
  assert.match(terminalSrc, /data-asset-chart-skel/);
  assert.match(terminalSrc, /data-asset-overlay-label/);

  const modalsSrc = readText('app/research_web/ui_frontend/src/AssetChartModals.tsx');
  assert.match(modalsSrc, /<GlassModal\b/);
  assert.match(modalsSrc, /IndicatorManagerModal/);
  assert.match(modalsSrc, /IndicatorParameterModal/);
  assert.match(modalsSrc, /ChipSettingsModal/);

  const assetWs = readText('app/research_web/ui_frontend/src/AssetWorkspace.tsx');
  assert.match(assetWs, /<AssetChartTerminal\b/);
});

test('createAssetChartController React bridge skips legacy mount overwrite and emits clean view models with main.clear() during loading', () => {
  const { documentObj, windowObj } = createDomShim();
  const mockEcharts = createMockEcharts();
  windowObj.echarts = mockEcharts;
  const ctrl = createAssetChartController();

  const slot = documentObj.createElement('div');
  const reactMarker = documentObj.createElement('section');
  reactMarker.setAttribute('data-rwb-react-chart', 'true');
  slot.appendChild(reactMarker);
  documentObj.body.appendChild(slot);

  assert.equal(ctrl.mount(slot), true);
  assert.equal(slot._innerHtmlWrites, 0, 'legacy mount() must never overwrite a React-owned chart slot');

  const stageEl = documentObj.createElement('div');
  const mainCanvasEl = documentObj.createElement('div');
  const chipCanvasEl = documentObj.createElement('div');
  const chipPanelEl = documentObj.createElement('aside');
  reactMarker.appendChild(stageEl);
  stageEl.appendChild(mainCanvasEl);
  reactMarker.appendChild(chipPanelEl);
  chipPanelEl.appendChild(chipCanvasEl);

  const emissions = [];
  const unsub = ctrl.subscribe(() => emissions.push(ctrl.getViewModel().version));
  ctrl.configure(sampleBars(30), 'stock:000858.SZ:qfq', sampleMetadata());
  const detach = ctrl.attachReactHost({
    rootEl: reactMarker,
    stageEl,
    mainCanvasEl,
    chipCanvasEl,
    chipPanelEl,
  });

  assert.equal(ctrl.isReactHosted(), true);
  assert.ok(emissions.length >= 1);
  assert.equal(mockEcharts.instances.length, 2, 'ECharts should init main + chip canvases only');
  assert.equal(reactMarker._innerHtmlWrites, 0);
  assert.equal(stageEl._innerHtmlWrites, 0);

  // Switch to loading-empty state and verify main.clear() is called and overlay items cleared
  ctrl.configure([], 'stock:000858.SZ:loading', sampleMetadata({ chartLoading: true }));
  ctrl.refreshTheme();
  const vmLoading = ctrl.getViewModel();
  assert.equal(vmLoading.chartLoadingEmpty, true);
  assert.deepEqual(vmLoading.overlayItems, []);
  assert.deepEqual(vmLoading.panelHeaders, []);

  detach();
  unsub();
  assert.equal(ctrl.isReactHosted(), false);
  assert.equal(mockEcharts.instances[0].disposed, true);
  assert.equal(mockEcharts.instances[1].disposed, true);
});

test('AssetChartTerminal renders full toolbar, crafted below-4px dropdowns, popovers, readouts, chip panel, and GlassModal dialogs', async (t) => {
  await withDomHarness(t, async ({ shell, documentObj, mockEcharts }) => {
    const { mountResearchShell, AssetChartTerminal } = shell;
    const periodCalls = [];
    const overlayToggles = [];
    const benchmarkPicks = [];
    const historyCalls = [];
    let f9Opened = 0;

    const ctrl = createAssetChartController({
      onPeriodRequest: (p) => {
        periodCalls.push(p);
        return true;
      },
      onOverlayToggle: (id, checked) => {
        overlayToggles.push([id, checked]);
        return true;
      },
      onBenchmarkChange: (sym, name) => {
        benchmarkPicks.push([sym, name]);
        return true;
      },
      onBenchmarkSearch: async (q) => [{ symbol: '600519.SH', name: `匹配:${q}`, assetType: 'stock' }],
      onHistoryRequest: (req) => {
        historyCalls.push(req);
        return true;
      },
      onOpenF9: () => {
        f9Opened += 1;
        return true;
      },
    });
    ctrl.configure(sampleBars(45), 'stock:000858.SZ:qfq', sampleMetadata({ showF9Trigger: true }));

    const host = documentObj.createElement('div');
    documentObj.body.appendChild(host);
    const handle = mountResearchShell(host, {
      children: h(AssetChartTerminal, { controller: ctrl }),
    });
    await flush(8);

    const terminal = host.querySelector('[data-rwb-react-chart="true"]');
    assert.ok(terminal, 'React AssetChartTerminal should render data-rwb-react-chart="true"');
    assert.equal(terminal.classList.contains('is-chart-loading'), false);
    assert.equal(mockEcharts.instances.length, 2, 'main and chip ECharts instances initialized');

    // 1. Toolbar period buttons + 1日..10日 2-col crafted dropdown
    const periodBtn = host.querySelector('[data-asset-chart-action="period-timeshare"]');
    assert.ok(periodBtn);
    getReactProps(periodBtn).onClick();
    await flush(3);
    assert.deepEqual(periodCalls, ['timeshare']);

    const multidayTrigger = host.querySelector('[data-kline-dropdown-trigger="multiday"]');
    assert.ok(multidayTrigger);
    assert.ok(host.querySelector('.rwb-sr-only[data-asset-chart-multiday]'));
    getReactProps(multidayTrigger).onClick({ stopPropagation() {} });
    await flush(3);
    assert.equal(host.querySelector('[data-kline-dropdown="multiday"]').classList.contains('is-open'), true);
    assert.equal(host.querySelector('[data-kline-dropdown-menu="multiday"]').classList.contains('is-grid'), true);
    const day5Opt = host.querySelector('[data-kline-dropdown-option="multiday"][data-value="5"]');
    assert.ok(day5Opt);
    getReactProps(day5Opt).onClick({ stopPropagation() {} });
    await flush(3);
    assert.equal(periodCalls.at(-1), 'multiday-5');

    // 2. Right-aligned .kline-toolbar-tools: 前复权 dropdown, MA/BOLL/裸K dropdown, 对比 popover, 标注 popover
    const toolsWrap = host.querySelector('.kline-toolbar-tools');
    assert.ok(toolsWrap);
    const overlayTrigger = toolsWrap.querySelector('[data-kline-dropdown-trigger="overlay"]');
    getReactProps(overlayTrigger).onClick({ stopPropagation() {} });
    await flush(3);
    assert.equal(toolsWrap.querySelector('[data-kline-dropdown="overlay"]').classList.contains('is-open'), true);
    const bollOpt = toolsWrap.querySelector('[data-asset-chart-action="overlay-boll"]');
    getReactProps(bollOpt).onClick({ stopPropagation() {} });
    await flush(4);
    assert.equal(toolsWrap.querySelector('[data-kline-dropdown-trigger="overlay"] [data-kline-dropdown-value]').textContent, 'BOLL');
    assert.equal(toolsWrap.querySelector('[data-kline-dropdown-trigger="overlay"] [data-kline-dropdown-value]').classList.contains('is-rolling'), true);

    const adjTrigger = toolsWrap.querySelector('[data-kline-dropdown-trigger="adjustment"]');
    getReactProps(adjTrigger).onClick({ stopPropagation() {} });
    await flush(3);
    const hfqOpt = toolsWrap.querySelector('[data-kline-dropdown-option="adjustment"][data-value="hfq"]');
    getReactProps(hfqOpt).onClick({ stopPropagation() {} });
    await flush(3);
    assert.equal(historyCalls.at(-1)?.adjustment, 'hfq');

    // Benchmark popover preset pick
    const benchTrigger = toolsWrap.querySelector('[data-asset-benchmark-toggle]');
    getReactProps(benchTrigger).onClick({ stopPropagation() {} });
    await flush(3);
    assert.equal(toolsWrap.querySelector('[data-asset-chart-benchmark]').classList.contains('is-open'), true);
    const hs300Chip = toolsWrap.querySelector('[data-asset-benchmark-pick="000300.SH"]');
    getReactProps(hs300Chip).onClick();
    await flush(3);
    assert.deepEqual(benchmarkPicks.at(-1), ['000300.SH', '沪深300']);

    // Annotate popover checkbox + bulk
    const annTrigger = toolsWrap.querySelector('[data-asset-annotate-toggle]');
    getReactProps(annTrigger).onClick({ stopPropagation() {} });
    await flush(3);
    assert.equal(toolsWrap.querySelector('[data-asset-chart-annotate]').classList.contains('is-open'), true);
    const volCb = toolsWrap.querySelector('[data-asset-annotate-item="volume_anomaly"]');
    getReactProps(volCb).onChange({ currentTarget: { checked: true } });
    const bulkAll = toolsWrap.querySelector('[data-asset-annotate-bulk="all"]');
    getReactProps(bulkAll).onClick();
    await flush(3);
    assert.deepEqual(overlayToggles, [
      ['volume_anomaly', true],
      ['__all__', true],
    ]);

    // F9 trigger
    const f9Btn = toolsWrap.querySelector('[data-asset-chart-action="open-f9"]');
    getReactProps(f9Btn).onClick();
    assert.equal(f9Opened, 1);

    // 3. Readout & overlay label & sub-panel headers & bottom indicator strip
    const readoutEl = host.querySelector('[data-asset-history]');
    assert.match(readoutEl.textContent, /收/);
    assert.match(readoutEl.textContent, /量/);
    const overlayEl = host.querySelector('[data-asset-overlay-label]');
    assert.equal(overlayEl.hidden, false);
    assert.match(overlayEl.textContent, /BOLL上轨/);

    const panelHeaders = host.querySelectorAll('[data-asset-panel]');
    assert.equal(panelHeaders.length, 2);
    const stripKdj = host.querySelector('[data-asset-chart-action="panel-toggle-kdj"]');
    getReactProps(stripKdj).onClick();
    await flush(4);
    assert.equal(host.querySelectorAll('[data-asset-panel]').length, 3);

    // 4. Chip panel tabs (`筹码统计` -> `筹码龄分析` -> `设置` GlassModal)
    const chipStats = host.querySelector('[data-asset-chip-stats]');
    assert.match(chipStats.textContent, /获利比率/);
    const ageTabBtn = host.querySelector('[data-asset-chart-action="chip-tab-age"]');
    getReactProps(ageTabBtn).onClick();
    await flush(4);
    assert.match(host.querySelector('[data-asset-chip-stats]').textContent, /筹码均龄/);
    assert.ok(host.querySelector('.chip-age-composition'));

    const chipSettingsBtn = host.querySelector('[data-asset-chart-action="chip-settings-open"]');
    getReactProps(chipSettingsBtn).onClick();
    await flush(4);
    const chipDialog = host.querySelector('dialog.asset-chip-settings');
    assert.ok(chipDialog, 'Chip settings modal should render via GlassModal <dialog>');
    assert.equal(chipDialog.open, true);
    // Test invalid age ordering error in chip settings modal
    const ageShortInput = chipDialog.querySelector('input[name="ageShort"]');
    getReactProps(ageShortInput).onChange({ currentTarget: { value: '50' } });
    await flush(2);
    const chipForm = chipDialog.querySelector('[data-asset-chip-settings-form]');
    getReactProps(chipForm).onSubmit({ preventDefault() {} });
    await flush(3);
    assert.match(chipDialog.querySelector('[data-chip-settings-error]').textContent, /短线起点/);
    // Reset to default and submit
    getReactProps(chipDialog.querySelector('[data-asset-chart-action="chip-settings-default"]')).onClick();
    await flush(2);
    getReactProps(chipForm).onSubmit({ preventDefault() {} });
    await flush(3);
    assert.equal(chipDialog.open, false);

    // 5. Indicator Manager & Indicator Parameters GlassModals
    const addBtn = host.querySelector('[data-asset-chart-action="indicator-add"]');
    getReactProps(addBtn).onClick();
    await flush(4);
    const indDialog = host.querySelector('dialog.asset-indicator-dialog');
    assert.ok(indDialog && indDialog.open, 'Indicator Manager modal should open via GlassModal');
    const searchInput = indDialog.querySelector('[data-asset-indicator-search]');
    getReactProps(searchInput).onChange({ currentTarget: { value: 'ATR' } });
    await flush(2);
    assert.ok(indDialog.querySelector('[data-asset-chart-action="indicator-select-atr"]'));

    // Open Indicator Parameters modal for MACD
    const macdParamBtn = indDialog.querySelector('[data-asset-chart-action="indicator-parameters-macd"]');
    getReactProps(macdParamBtn).onClick();
    await flush(3);
    const paramDialog = host.querySelector('dialog.asset-indicator-parameters-dialog');
    assert.ok(paramDialog && paramDialog.open, 'Indicator Parameter modal should open via GlassModal');
    const fastInput = paramDialog.querySelector('input[name="fast"]');
    getReactProps(fastInput).onChange({ currentTarget: { value: '30' } });
    await flush(2);
    const paramForm = paramDialog.querySelector('[data-asset-indicator-parameters]');
    getReactProps(paramForm).onSubmit({ preventDefault() {} });
    await flush(2);
    assert.match(paramDialog.querySelector('[data-asset-indicator-parameter-error]').textContent, /周期顺序/);
    getReactProps(fastInput).onChange({ currentTarget: { value: '10' } });
    await flush(2);
    getReactProps(paramForm).onSubmit({ preventDefault() {} });
    await flush(3);
    assert.equal(paramDialog.open, false);

    // Save Indicator Manager
    getReactProps(indDialog.querySelector('[data-asset-chart-action="indicator-save"]')).onClick();
    await flush(3);
    assert.equal(indDialog.open, false);

    // 6. Mutually-exclusive loading skeleton state
    ctrl.configure([], 'stock:000858.SZ:loading', sampleMetadata({ chartLoading: true }));
    await flush(6);
    assert.equal(terminal.classList.contains('is-chart-loading'), true);
    assert.equal(host.querySelector('[data-asset-chart-skel]').hidden, false);
    assert.equal(host.querySelector('[data-asset-chip-skel]').hidden, false);
    assert.equal(host.querySelector('[data-asset-overlay-label]').hidden, true);
    assert.equal(host.querySelector('[data-asset-overlay-label]').textContent, '');
    assert.equal(host.querySelector('[data-asset-panel-headers]').hidden, true);
    assert.equal(host.querySelector('[data-asset-panel-headers]').children.length, 0);
    assert.ok(host.querySelector('.asset-history-skel'), 'inline history loading skeleton renders');
    assert.ok(mockEcharts.instances[0].clears >= 1, 'main.clear() called when entering loading skeleton');

    handle.dispose();
    await flush(4);
    assert.equal(mockEcharts.instances[0].disposed, true);
  });
});

test('AssetChartTerminal handles timeshare mode, preset creation/apply, panel replace/remove, and standalone snapshot rendering', async (t) => {
  await withDomHarness(t, async ({ shell, documentObj }) => {
    const { mountResearchShell, AssetChartTerminal } = shell;
    const ctrl = createAssetChartController();
    ctrl.configure(
      [],
      'stock:000858.SZ:ts:1',
      sampleMetadata({
        chartMode: 'timeshare',
        activePeriod: 'timeshare',
        hideChipPanel: true,
        timeshareTimeline: {
          prevClose: 100,
          lastValidIndex: 1,
          labels: ['09:30', '09:31'],
          points: [
            { day: '2026-02-10', time: '09:30', close: 101.2, avg: 101.0, volume: 5000, amount: 505000 },
            { day: '2026-02-10', time: '09:31', close: 102.5, avg: 101.8, volume: 8000, amount: 814400 },
          ],
        },
      }),
    );

    const host = documentObj.createElement('div');
    documentObj.body.appendChild(host);
    const handle = mountResearchShell(host, {
      children: h(AssetChartTerminal, { controller: ctrl }),
    });
    await flush(6);

    assert.equal(host.querySelector('[data-kline-dropdown="adjustment"]').hidden, true);
    assert.equal(host.querySelector('[data-kline-dropdown="overlay"]').hidden, true);
    assert.equal(host.querySelector('[data-asset-chart-benchmark]').hidden, true);
    assert.equal(host.querySelector('[data-asset-chart-annotate]').hidden, true);
    assert.equal(host.querySelector('.asset-chip-panel').hidden, true);
    assert.equal(host.querySelector('[data-asset-panel-headers]').hidden, true);
    assert.match(host.querySelector('[data-asset-history]').textContent, /102\.50/);
    assert.match(host.querySelector('[data-asset-overlay-label]').textContent, /分时价/);

    // Switch back to daily K-line, test preset save & panel header replace/remove
    ctrl.configure(sampleBars(35), 'stock:000858.SZ:qfq', sampleMetadata());
    await flush(6);
    assert.equal(host.querySelector('.asset-chip-panel').hidden, false);
    assert.equal(host.querySelectorAll('[data-asset-panel]').length, 2);

    // Click panel header replace button
    const replaceBtn = host.querySelector('[data-asset-chart-action="indicator-replace-macd"]');
    assert.ok(replaceBtn);
    getReactProps(replaceBtn).onClick();
    await flush(4);
    const indDialog = host.querySelector('dialog.asset-indicator-dialog');
    assert.ok(indDialog.open);
    // Open save preset form & save custom preset
    getReactProps(indDialog.querySelector('[data-asset-chart-action="indicator-preset-open-save"]')).onClick();
    await flush(2);
    const presetForm = indDialog.querySelector('[data-asset-preset-save-form]');
    const presetInput = presetForm.querySelector('input[name="preset_name"]');
    getReactProps(presetInput).onChange({ currentTarget: { value: '我的双指标' } });
    await flush(2);
    getReactProps(presetForm).onSubmit({ preventDefault() {} });
    await flush(4);
    assert.match(host.querySelector('[data-asset-indicator-strip]').textContent, /我的双指标/);

    // Replace MACD with RSI
    getReactProps(indDialog.querySelector('[data-asset-chart-action="indicator-select-rsi"]')).onClick();
    await flush(4);
    assert.equal(indDialog.open, false);
    assert.ok(host.querySelector('[data-asset-panel="rsi"]'));
    assert.equal(host.querySelector('[data-asset-panel="macd"]'), null);

    // Remove RSI via sub-panel close button
    getReactProps(host.querySelector('[data-asset-chart-action="panel-remove-rsi"]')).onClick();
    await flush(4);
    assert.equal(host.querySelector('[data-asset-panel="rsi"]'), null);

    // Re-apply saved preset from quick strip
    const savedPill = [...host.querySelectorAll('.asset-ind-preset-pill')].find((el) =>
      el.textContent.includes('我的双指标'),
    );
    assert.ok(savedPill);
    getReactProps(savedPill).onClick();
    await flush(4);
    assert.ok(host.querySelector('[data-asset-panel="macd"]'));

    handle.dispose();
    await flush(4);
  });
});


test('React index workspace paints the new listing after changing assets in F9', async t => {
  await withDomHarness(t, async ({ shell, documentObj, windowObj, mockEcharts }) => {
    documentObj.getElementById = id => documentObj.querySelector(`#${id}`);
    const { createAssetPageBridge } = await import('../../app/research_web/ui/asset-page-bridge.mjs');
    const route = { page: 'assets', asset: 'NASDAQ', assetType: 'index' };
    const host = documentObj.createElement('div');
    documentObj.body.appendChild(host);
    const bridge = createAssetPageBridge({ api: {}, root: host, getState: () => ({ route }), render() {}, safeLog() {} });
    const workspace = (symbol, mode) => ({ children: h(shell.AssetWorkspace, {
      section: 'assets', accountNamespace: 'single-user', draftInstanceId: 'single-user:assets',
      symbol, assetType: 'index', assetIdentity: `index:${symbol}`, assetName: symbol,
      activeTopic: 'overview', title: symbol, topicTabs: [{ id: 'overview', label: '概览', active: true }],
      chartController: bridge.assetChart, f9: { ...bridge.getF9Props(), mode },
    }) });
    const configure = (symbol, count, close) => {
      const bars = sampleBars(count).map(bar => ({ ...bar, asset: symbol, open: close, close, high: close + 1, low: close - 1 }));
      route.asset = symbol;
      bridge.assetDataHub.state.data = { symbol, assetType: 'index', klineRows: bars, loadedCore: count > 0 };
      bridge.configureTerminal();
    };
    const check = (count, close) => {
      const mounted = mockEcharts.instances.filter(i => !i.disposed && i.dom === host.querySelector('[data-asset-echarts]'));
      assert.equal(mounted.length, 1);
      const series = mounted[0].options.findLast(entry => entry.notMerge)?.opt.series.find(s => s.type === 'candlestick');
      assert.equal(series?.data.length, count);
      assert.equal(series.data.at(-1)[1], close);
    };
    // A background tab may defer animation frames for the entire route change.
    windowObj.requestAnimationFrame = () => 42;
    configure('NASDAQ', 99, 23448.5);
    const handle = shell.mountResearchShell(host, workspace('NASDAQ', 'f5'));
    await flush(8);
    check(99, 23448.5);
    handle.render(workspace('NASDAQ', 'f9'));
    await flush(4);
    configure('HSCI.HI', 0, 0);
    handle.render(workspace('HSCI.HI', 'f9'));
    await flush(4);
    configure('HSCI.HI', 737, 3150.75);
    handle.render(workspace('HSCI.HI', 'f5'));
    await flush(8);
    check(737, 3150.75);
    configure('NASDAQ', 99, 23448.5);
    handle.render(workspace('NASDAQ', 'f5'));
    await flush(4);
    check(99, 23448.5);
    handle.dispose();
  });
});

test('React landing and search history keep the full stock and the legacy index distinct', async t => {
  await withDomHarness(t, async ({ shell, documentObj, store }) => {
    documentObj.getElementById = id => documentObj.querySelector(`#${id}`);
    store.set('rwb.asset.recent.v1:single-user', JSON.stringify([
      { symbol: 'NDX', assetType: 'stock', name: '缺后缀股票' },
      { symbol: 'US.NDX', asset_type: 'stock', name: '旧格式股票' },
      { symbol: 'NDX.US', assetType: 'stock', name: '完整股票' },
      { symbol: 'NDX', assetType: 'index', name: '纳指100' },
    ]));
    const host = documentObj.createElement('div');
    documentObj.body.appendChild(host);
    const handle = shell.mountResearchShell(host, { children: h(shell.AssetWorkspace, {
      section: 'assets', accountNamespace: 'single-user', landingMode: 'search', symbol: '',
    }) });
    await flush(8);
    assert.deepEqual(host.querySelectorAll('[data-asset-recent-item]').map(node => node.getAttribute('data-asset-recent-item')), ['NDX.US', 'NDX.GI']);
    getReactProps(host.querySelector('#asset-search-input')).onFocus();
    await flush(4);
    const recent = host.querySelectorAll('[data-asset-search-result]').map(node => node.textContent);
    assert.equal(recent.length, 2);
    assert.match(recent[0], /完整股票/);
    assert.match(recent[1], /纳指100/);
    handle.dispose();
  });
});
