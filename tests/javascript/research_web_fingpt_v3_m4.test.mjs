import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  createFingptM2Client,
  projectHarnessSession,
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
        const m = rem.match(/^\[([a-zA-Z0-9_-]+)(?:(\^=|\*=|=)(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\]/);
        if (!m) return false;
        const attrVal = el.getAttribute(m[1]);
        if (attrVal === null) return false;
        const op = m[2];
        const expected = m[3] ?? m[4] ?? m[5];
        if (op === '^=' && !attrVal.startsWith(expected ?? '')) return false;
        if (op === '*=' && !attrVal.includes(expected ?? '')) return false;
        if (op === '=' && attrVal !== expected) return false;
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
      this.clientX = init.clientX ?? 0;
      this.clientY = init.clientY ?? 0;
      this.deltaY = init.deltaY ?? 0;
      this.touches = init.touches;
      this.detail = init.detail;
      this.isComposing = Boolean(init.isComposing);
      this.shiftKey = Boolean(init.shiftKey);
      this.ctrlKey = Boolean(init.ctrlKey);
      this.altKey = Boolean(init.altKey);
      this.metaKey = Boolean(init.metaKey);
    }
    preventDefault() {
      if (this.cancelable) this.defaultPrevented = true;
    }
    stopPropagation() {
      this._stopped = true;
    }
  }

  class DomNode {
    constructor(nodeType, ownerDocument) {
      this.nodeType = nodeType;
      this.ownerDocument = ownerDocument;
      this.parentNode = null;
      this.childNodes = [];
      this[listenersSymbol] = new Map();
    }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes.at(-1) || null; }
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
        if (cur === this.ownerDocument || cur === this.ownerDocument?.documentElement) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    appendChild(child) {
      if (child.nodeType === 11) {
        while (child.childNodes.length) this.appendChild(child.childNodes[0]);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (!ref) return this.appendChild(child);
      if (child.nodeType === 11) {
        while (child.childNodes.length) this.insertBefore(child.childNodes[0], ref);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      child.parentNode = this;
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
    remove() {
      if (this.parentNode) this.parentNode.removeChild(this);
    }
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    addEventListener(type, fn, opts) {
      const capture = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      if (capture) return;
      const list = this[listenersSymbol].get(type) || [];
      if (!list.includes(fn)) list.push(fn);
      this[listenersSymbol].set(type, list);
    }
    removeEventListener(type, fn, opts) {
      const capture = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      if (capture) return;
      const list = this[listenersSymbol].get(type) || [];
      this[listenersSymbol].set(type, list.filter((entry) => entry !== fn));
    }
    dispatchEvent(event) {
      if (!event.target) event.target = this;
      let cur = this;
      while (cur) {
        event.currentTarget = cur;
        for (const fn of [...(cur[listenersSymbol]?.get(event.type) || [])]) {
          fn.call(cur, event);
        }
        if (event._stopped || !event.bubbles) break;
        cur = cur.parentNode;
      }
      if (!event._stopped && event.bubbles && this.ownerDocument && cur !== this.ownerDocument) {
        event.currentTarget = this.ownerDocument;
        for (const fn of [...(this.ownerDocument[listenersSymbol]?.get(event.type) || [])]) {
          fn.call(this.ownerDocument, event);
        }
      }
      return !event.defaultPrevented;
    }
  }

  class DomText extends DomNode {
    constructor(data, doc) {
      super(3, doc);
      this._data = String(data ?? '');
    }
    get nodeValue() { return this._data; }
    set nodeValue(v) { this._data = String(v ?? ''); }
    get data() { return this._data; }
    set data(v) { this._data = String(v ?? ''); }
    get textContent() { return this._data; }
    set textContent(v) { this._data = String(v ?? ''); }
  }

  class DomElement extends DomNode {
    constructor(tagName, doc, ns = null) {
      super(1, doc);
      this.tagName = ns ? tagName : tagName.toUpperCase();
      this.nodeName = this.tagName;
      this.namespaceURI = ns;
      this._attrs = new Map();
      this.style = {
        setProperty(k, v) { this[k] = v; },
        removeProperty(k) { delete this[k]; },
      };
      this.dataset = {};
      this.scrollTop = 0;
      this.scrollHeight = 0;
      this.clientHeight = 0;
      this.scrollLeft = 0;
      this.clientWidth = 600;
      this.offsetWidth = 200;
      this.offsetLeft = 0;
      this.offsetTop = 0;
      this._value = '';
      this._checked = false;
      this.oninput = null;
    }
    get id() { return this._attrs.get('id') || ''; }
    set id(v) { this.setAttribute('id', String(v ?? '')); }
    get type() { return this._attrs.get('type') || ''; }
    set type(v) { this.setAttribute('type', String(v ?? '')); }
    get className() { return this._attrs.get('class') || ''; }
    set className(v) { this.setAttribute('class', String(v ?? '')); }
    get classList() {
      const self = this;
      const getSet = () => new Set(String(self.className || '').split(/\s+/).filter(Boolean));
      const commit = (s) => { self.className = [...s].join(' '); };
      return {
        add(...xs) { const s = getSet(); xs.forEach((x) => s.add(x)); commit(s); },
        remove(...xs) { const s = getSet(); xs.forEach((x) => s.delete(x)); commit(s); },
        contains(x) { return getSet().has(x); },
        toggle(x, force) {
          const s = getSet();
          const on = force === undefined ? !s.has(x) : Boolean(force);
          if (on) s.add(x); else s.delete(x);
          commit(s);
          return on;
        },
      };
    }
    get value() { return this._value; }
    set value(v) { this._value = String(v ?? ''); }
    get checked() { return this._checked; }
    set checked(v) { this._checked = Boolean(v); }
    get disabled() { return this._attrs.has('disabled'); }
    set disabled(v) { if (v) this._attrs.set('disabled', ''); else this._attrs.delete('disabled'); }
    get hidden() { return this._attrs.has('hidden'); }
    set hidden(v) { if (v) this._attrs.set('hidden', ''); else this._attrs.delete('hidden'); }
    get rowSpan() { return Number(this._attrs.get('rowspan') || 1); }
    set rowSpan(v) { this.setAttribute('rowspan', String(v)); }
    get colSpan() { return Number(this._attrs.get('colspan') || 1); }
    set colSpan(v) { this.setAttribute('colspan', String(v)); }
    get textContent() { return this.childNodes.map((c) => c.textContent).join(''); }
    set textContent(v) {
      this.childNodes.forEach((c) => { c.parentNode = null; });
      this.childNodes = [];
      if (v !== '' && v != null) this.appendChild(new DomText(v, this.ownerDocument));
    }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = String(v ?? ''); }
    get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
    get options() { return this.querySelectorAll('option'); }
    get attributes() { return Array.from(this._attrs, ([name, value]) => ({ name, value })); }
    setAttribute(name, value) {
      const k = name.toLowerCase();
      this._attrs.set(k, String(value));
      if (k === 'value') this._value = String(value);
      if (k === 'checked') this._checked = true;
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = String(value);
      }
    }
    getAttribute(name) {
      const k = name.toLowerCase();
      return this._attrs.has(k) ? this._attrs.get(k) : null;
    }
    hasAttribute(name) { return this._attrs.has(name.toLowerCase()); }
    removeAttribute(name) { this._attrs.delete(name.toLowerCase()); }
    getBoundingClientRect() {
      return { top: 0, left: 0, right: 720, bottom: 320, width: 720, height: 320 };
    }
    focus() { if (this.ownerDocument) this.ownerDocument.activeElement = this; }
    blur() {}
    scrollIntoView() {}
    scrollTo(arg1, arg2) {
      const opts = typeof arg1 === 'object' && arg1 !== null ? arg1 : { left: arg1, top: arg2 };
      if (typeof opts.top === 'number') this.scrollTop = opts.top;
    }
    showModal() { this.open = true; this.setAttribute('open', ''); }
    close() { this.open = false; this.removeAttribute('open'); }
    showPopover() {}
    hidePopover() {}
    click() {
      if (this.disabled) return;
      if (this.tagName === 'INPUT' && this.getAttribute('type') === 'checkbox') {
        this._checked = !this._checked;
      }
      this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true }));
      if (this.tagName === 'INPUT' && this.getAttribute('type') === 'checkbox') {
        this.dispatchEvent(new DomEvent('change', { bubbles: true }));
      }
    }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matchSelector(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (matchSelector(c, sel)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  class DomDocument extends DomNode {
    constructor() {
      super(9, null);
      this.ownerDocument = this;
      this.documentElement = new DomElement('html', this);
      this.head = new DomElement('head', this);
      this.body = new DomElement('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.activeElement = this.body;
      this.oninput = null;
    }
    createElement(tag) { return new DomElement(tag, this); }
    createElementNS(ns, tag) { return new DomElement(tag, this, ns); }
    createTextNode(text) { return new DomText(text, this); }
    createDocumentFragment() { return new DomNode(11, this); }
    getElementById(id) { return this.documentElement.querySelector(`#${id}`); }
    querySelector(sel) { return this.documentElement.querySelector(sel); }
    querySelectorAll(sel) { return this.documentElement.querySelectorAll(sel); }
  }

  const doc = new DomDocument();
  const root = doc.createElement('div');
  root.id = 'app';
  doc.body.appendChild(root);

  const clipboardWrites = [];
  const winListeners = new Map();
  const activeTimers = new Set();
  const nativeSetTimeout = globalThis.setTimeout.bind(globalThis);
  const nativeClearTimeout = globalThis.clearTimeout.bind(globalThis);
  const trackedSetTimeout = (fn, ms, ...args) => {
    const id = nativeSetTimeout(() => {
      activeTimers.delete(id);
      fn(...args);
    }, ms);
    activeTimers.add(id);
    return id;
  };
  const trackedClearTimeout = (id) => {
    activeTimers.delete(id);
    nativeClearTimeout(id);
  };
  const win = {
    document: doc,
    innerWidth: 1440,
    innerHeight: 900,
    location: { hash: '#/fingpt', href: 'http://localhost:18088/#/fingpt' },
    navigator: {
      clipboard: {
        writeText: async (text) => {
          clipboardWrites.push(String(text));
        },
      },
    },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    getComputedStyle: () => ({ getPropertyValue: () => '' }),
    getSelection: () => null,
    requestAnimationFrame: (cb) => trackedSetTimeout(() => cb(Date.now()), 0),
    cancelAnimationFrame: (id) => trackedClearTimeout(id),
    setTimeout: trackedSetTimeout,
    clearTimeout: trackedClearTimeout,
    addEventListener(type, fn) {
      const list = winListeners.get(type) || [];
      list.push(fn);
      winListeners.set(type, list);
    },
    removeEventListener(type, fn) {
      const list = winListeners.get(type) || [];
      winListeners.set(type, list.filter((f) => f !== fn));
    },
    dispatchEvent(event) {
      for (const fn of [...(winListeners.get(event.type) || [])]) fn.call(win, event);
      return true;
    },
    Event: DomEvent,
    CustomEvent: DomEvent,
    MouseEvent: DomEvent,
    KeyboardEvent: DomEvent,
    HTMLElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLTextAreaElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLButtonElement: DomElement,
    HTMLIFrameElement: DomElement,
    Element: DomElement,
    Node: DomNode,
    SVGElement: DomElement,
  };
  doc.defaultView = win;

  const saved = new Map();
  const setGlobal = (key, value) => {
    if (!saved.has(key)) saved.set(key, Object.getOwnPropertyDescriptor(globalThis, key));
    Object.defineProperty(globalThis, key, { value, configurable: true, writable: true });
  };
  setGlobal('window', win);
  setGlobal('document', doc);
  setGlobal('navigator', win.navigator);
  setGlobal('Node', DomNode);
  setGlobal('Element', DomElement);
  setGlobal('HTMLElement', DomElement);
  setGlobal('HTMLInputElement', DomElement);
  setGlobal('HTMLTextAreaElement', DomElement);
  setGlobal('HTMLSelectElement', DomElement);
  setGlobal('HTMLButtonElement', DomElement);
  setGlobal('HTMLIFrameElement', DomElement);
  setGlobal('SVGElement', DomElement);
  setGlobal('Event', DomEvent);
  setGlobal('CustomEvent', DomEvent);
  setGlobal('MouseEvent', DomEvent);
  setGlobal('KeyboardEvent', DomEvent);
  setGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  setGlobal('setTimeout', trackedSetTimeout);
  setGlobal('clearTimeout', trackedClearTimeout);
  setGlobal('requestAnimationFrame', win.requestAnimationFrame);
  setGlobal('cancelAnimationFrame', win.cancelAnimationFrame);
  setGlobal('IS_REACT_ACT_ENVIRONMENT', true);

  return {
    doc,
    win,
    root,
    DomEvent,
    clipboardWrites,
    restore() {
      for (const id of activeTimers) nativeClearTimeout(id);
      activeTimers.clear();
      for (const [key, desc] of saved.entries()) {
        if (desc) Object.defineProperty(globalThis, key, desc);
        else delete globalThis[key];
      }
    },
  };
}

function makeDenseNavSeries(count = 1000) {
  const categories = [];
  const strat = [];
  const bench = [];
  const start = new Date(2022, 0, 4);
  for (let i = 0; i < count; i += 1) {
    const dt = new Date(start.getTime() + i * 86400000);
    categories.push(dt.toISOString().slice(0, 10));
    strat.push(Number((1 + i * 0.0011 + Math.sin(i / 24) * 0.04).toFixed(4)));
    bench.push(Number((1 + i * 0.00032 + Math.cos(i / 31) * 0.03).toFixed(4)));
  }
  return { categories, strat, bench };
}

function makeSampleChartV2() {
  const dense = makeDenseNavSeries(1000);
  return {
    version: 2,
    title: '宏观择时策略净值与信号监控',
    subtitle: '2022–2026 日频回测与阈值信号',
    default_view: 'post_release',
    footnote: '注：日频净值含双边千分之二交易成本；-0.05 为风险退出阈值。',
    views: [
      {
        id: 'post_release',
        label: '发布后',
        type: 'line',
        x_axis: { categories: dense.categories },
        y_axis: { unit: '净值' },
        series: [
          { name: '纯宏观', badge: '114.28%', data: dense.strat },
          { name: '沪深300', badge: '32.10%', data: dense.bench },
        ],
        reference_lines: [
          { value: 1.0, label: '基准线 1.00', style: 'dashed' },
        ],
      },
      {
        id: 'score',
        label: '得分',
        type: 'bar',
        show_data_labels: true,
        x_axis: { categories: ['2024Q1', '2024Q2', '2024Q3', '2024Q4', '2025Q1', '2025Q2'] },
        y_axis: { unit: '得分' },
        series: [
          { name: '综合得分', badge: '+0.42', data: [-0.08, 0.12, 0.35, -0.02, 0.28, 0.42] },
        ],
        reference_lines: [
          { value: -0.05, label: '退出阈值 -0.05', style: 'dashed' },
        ],
      },
      {
        id: 'cpi_impact',
        label: 'CPI 影响',
        type: 'line',
        x_axis: { categories: ['T-2', 'T-1', 'T0', 'T+1', 'T+2'] },
        y_axis: { unit: '%' },
        series: [
          {
            name: '超额收益',
            badge: '+4.80%',
            data: [0.5, 1.2, 2.8, 3.9, 4.8],
            data_labels: [null, null, '拐点 2.8%', null, '+4.8%'],
          },
        ],
      },
    ],
  };
}

function makeSampleXlsxPreview(sheet = '总览看板') {
  if (sheet === '月度明细') {
    return {
      path: 'artifacts/raw/weights.xlsx',
      name: 'weights.xlsx',
      kind: 'table',
      tableFormat: 'xlsx',
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      sizeBytes: 38912,
      previewUrl: '/api/research/fingpt-harness/sessions/s-v3m4/files/artifacts/raw/weights.xlsx',
      downloadUrl: '/api/research/fingpt-harness/sessions/s-v3m4/files/artifacts/raw/weights.xlsx?download=1',
      columns: ['月份', '纯宏观收益', '基准收益'],
      rows: [['2025-01', '+3.42%', '+1.10%'], ['2025-02', '+2.88%', '-0.45%']],
      totalRows: 24,
      totalCols: 3,
      truncated: false,
      sheetNames: ['总览看板', '月度明细', '行业权重'],
      sheetCount: 3,
      activeSheet: '月度明细',
      grid: {
        rowCount: 3,
        colCount: 3,
        totalRows: 24,
        totalCols: 3,
        truncatedRows: false,
        truncatedCols: false,
        columnWidths: [110, 120, 120],
        rowHeights: [28, 24, 24],
        mergedCells: [],
        rows: [
          [
            { v: '月份', bold: true, bg: '#1F4E79', fg: '#FFFFFF', align: 'center' },
            { v: '纯宏观收益', bold: true, bg: '#1F4E79', fg: '#FFFFFF', align: 'right' },
            { v: '基准收益', bold: true, bg: '#1F4E79', fg: '#FFFFFF', align: 'right' },
          ],
          [
            { v: '2025-01', align: 'center' },
            { v: '+3.42%', isNum: true, align: 'right' },
            { v: '+1.10%', isNum: true, align: 'right' },
          ],
          [
            { v: '2025-02', align: 'center' },
            { v: '+2.88%', isNum: true, align: 'right' },
            { v: '-0.45%', isNum: true, align: 'right' },
          ],
        ],
      },
    };
  }
  return {
    path: 'artifacts/raw/weights.xlsx',
    name: 'weights.xlsx',
    kind: 'table',
    tableFormat: 'xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    sizeBytes: 38912,
    previewUrl: '/api/research/fingpt-harness/sessions/s-v3m4/files/artifacts/raw/weights.xlsx',
    downloadUrl: '/api/research/fingpt-harness/sessions/s-v3m4/files/artifacts/raw/weights.xlsx?download=1',
    columns: ['指标', '策略值', '基准值'],
    rows: [['年化收益', '18.6%', '6.2%'], ['夏普比率', '1.92', '0.54']],
    totalRows: 42,
    totalCols: 3,
    truncated: false,
    sheetNames: ['总览看板', '月度明细', '行业权重'],
    sheetCount: 3,
    activeSheet: '总览看板',
    grid: {
      rowCount: 4,
      colCount: 3,
      totalRows: 42,
      totalCols: 3,
      truncatedRows: false,
      truncatedCols: false,
      columnWidths: [140, 120, 120],
      rowHeights: [32, 26, 24, 24],
      mergedCells: [{ r: 0, c: 0, rowSpan: 1, colSpan: 3 }],
      rows: [
        [
          { v: '宏观轮动策略 KPI 看板', bold: true, bg: '#1F4E79', fg: '#FFFFFF', align: 'center' },
          { v: '' },
          { v: '' },
        ],
        [
          { v: '指标', bold: true, bg: '#E8EEF5', fg: '#111114' },
          { v: '策略值', bold: true, bg: '#E8EEF5', fg: '#111114', align: 'right' },
          { v: '基准值', bold: true, bg: '#E8EEF5', fg: '#111114', align: 'right' },
        ],
        [
          { v: '年化收益', fg: '#000000' },
          { v: '18.6%', bold: true, isNum: true, bg: '#FFF2CC', align: 'right' },
          { v: '6.2%', isNum: true, fg: '#111827', align: 'right' },
        ],
        [
          { v: '夏普比率', fg: '#DC2626' },
          { v: '1.92', isNum: true, align: 'right' },
          { v: '0.54', isNum: true, align: 'right' },
        ],
      ],
    },
  };
}

function makeSampleCsvPreview() {
  return {
    path: 'artifacts/raw/summary.csv',
    name: 'summary.csv',
    kind: 'table',
    tableFormat: 'csv',
    mimeType: 'text/csv',
    sizeBytes: 2048,
    previewUrl: '/api/research/fingpt-harness/sessions/s-v3m4/files/artifacts/raw/summary.csv',
    downloadUrl: '/api/research/fingpt-harness/sessions/s-v3m4/files/artifacts/raw/summary.csv?download=1',
    columns: ['代码', '行业', '权重', '收益'],
    headers: ['代码', '行业', '权重', '收益'],
    rows: [
      ['600519.SH', '食品饮料', '18.5%', '+12.4%'],
      ['300750.SZ', '电力设备', '15.2%', '+9.8%'],
      ['601318.SH', '非银金融', '12.0%', '-1.3%'],
    ],
    totalRows: 3,
    totalCols: 4,
    truncated: false,
    sheetNames: [],
    activeSheet: '',
    rawText: '代码,行业,权重,收益\n600519.SH,食品饮料,18.5%,+12.4%\n300750.SZ,电力设备,15.2%,+9.8%\n601318.SH,非银金融,12.0%,-1.3%',
    rawTruncated: false,
  };
}

// ---------------------------------------------------------------------------
// 1. Pure Client Tests (ALWAYS run, even on clean checkouts without shell-dist)
// ---------------------------------------------------------------------------

test('V3-M4 client: previewFile projects xlsx styled grid, csv raw_text, chart v2 views, and listFiles normalizes paths', async () => {
  const fetchedUrls = [];
  const fakeFetch = async (url) => {
    fetchedUrls.push(String(url));
    if (String(url).includes('/files/artifacts/raw/weights.xlsx/preview')) {
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            path: 'artifacts/raw/weights.xlsx',
            name: 'weights.xlsx',
            kind: 'table',
            table_format: 'xlsx',
            mime_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            size_bytes: 38912,
            columns: ['指标', '策略值'],
            rows: [['年化收益', '18.6%']],
            total_rows: 42,
            total_cols: 2,
            truncated: false,
            truncated_cols: false,
            sheet_names: ['总览看板', '月度明细'],
            sheet_count: 2,
            active_sheet: '总览看板',
            grid: {
              row_count: 2,
              col_count: 2,
              total_rows: 42,
              total_cols: 2,
              truncated_rows: false,
              truncated_cols: false,
              column_widths: [140, 120],
              row_heights: [30, null],
              merged_cells: [{ r: 0, c: 0, row_span: 1, col_span: 2 }],
              rows: [
                [{ v: 'KPI 看板', bold: true, bg: '#1F4E79', fg: '#FFFFFF', align: 'center' }, { v: '' }],
                [{ v: '年化收益' }, { v: '18.6%', is_num: true, num_fmt: '0.0%' }],
              ],
            },
          };
        },
      };
    }
    if (String(url).includes('/files/artifacts/raw/summary.csv/preview')) {
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            path: 'artifacts/raw/summary.csv',
            name: 'summary.csv',
            kind: 'table',
            table_format: 'csv',
            size_bytes: 2048,
            columns: ['代码', '收益'],
            headers: ['代码', '收益'],
            rows: [['600519.SH', '+12.4%']],
            total_rows: 1,
            total_cols: 2,
            raw_text: '代码,收益\n600519.SH,+12.4%',
            raw_truncated: false,
          };
        },
      };
    }
    if (String(url).includes('/files/artifacts/nav.chart.json/preview')) {
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            path: 'artifacts/nav.chart.json',
            name: 'nav.chart.json',
            kind: 'text',
            text: JSON.stringify({
              version: 2,
              title: '多视图净值',
              views: [{ id: 'v1', label: '得分', series: [{ name: 'S1', data: [1, 2] }] }],
            }),
          };
        },
      };
    }
    if (String(url).endsWith('/sessions/s-1/files')) {
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            items: [
              { path: 'artifacts/notes/macro_report.md', name: 'macro_report.md', category: 'artifacts', size_bytes: 4096 },
              { path: 'artifacts/raw/weights.xlsx', name: 'weights.xlsx', category: 'artifacts', size_bytes: 38912 },
            ],
          };
        },
      };
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const m2 = createFingptM2Client('/api/research/fingpt-harness', fakeFetch);

  const xlsx = await m2.previewFile('s-1', 'artifacts/raw/weights.xlsx', { sheet: '总览看板', maxRows: 200, maxCols: 60 });
  assert.ok(fetchedUrls[0].includes('sheet=%E6%80%BB%E8%A7%88%E7%9C%8B%E6%9D%BF'));
  assert.ok(fetchedUrls[0].includes('max_rows=200'));
  assert.ok(fetchedUrls[0].includes('max_cols=60'));
  assert.equal(xlsx.kind, 'table');
  assert.equal(xlsx.tableFormat, 'xlsx');
  assert.equal(xlsx.sheetCount, 2);
  assert.equal(xlsx.grid.rowCount, 2);
  assert.deepEqual(xlsx.grid.mergedCells, [{ r: 0, c: 0, rowSpan: 1, colSpan: 2 }]);
  assert.equal(xlsx.grid.rows[0][0].bg, '#1F4E79');
  assert.equal(xlsx.grid.rows[1][1].isNum, true);
  assert.equal(xlsx.grid.rows[1][1].numFmt, '0.0%');

  const csv = await m2.previewFile('s-1', 'artifacts/raw/summary.csv');
  assert.equal(csv.tableFormat, 'csv');
  assert.deepEqual(csv.headers, ['代码', '收益']);
  assert.equal(csv.rawText, '代码,收益\n600519.SH,+12.4%');
  assert.equal(csv.rawTruncated, false);

  const chart = await m2.previewFile('s-1', 'artifacts/nav.chart.json');
  assert.equal(chart.kind, 'chart');
  assert.equal(chart.chartSpec.views.length, 1);

  const files = await m2.listFiles('s-1');
  assert.equal(files.length, 2);
  assert.equal(files[0].path, 'artifacts/notes/macro_report.md');
  assert.equal(files[1].sizeBytes, 38912);
});

// ---------------------------------------------------------------------------
// 2. Mounted UI Tests (Guarded for pre-build CI checkouts without shell-dist)
// ---------------------------------------------------------------------------

test('V3-M4 mounted UI: chart v2 multi-view/badges/reflines/1000pt-NAV, in-body links, table copy, file tree, multi-file tabs, styled xlsx & pro csv', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  let wb = null;
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4=${Date.now()}`);
    const chartV2 = makeSampleChartV2();
    const previewCalls = [];
    let listFilesCalls = 0;

    const initialWorkspaceFiles = [
      { path: 'uploads/brief.pdf', name: 'brief.pdf', category: 'uploads', size_bytes: 14200, included_in_turn: true },
      { path: 'artifacts/notes/macro_report.md', name: 'macro_report.md', category: 'artifacts', size_bytes: 3400 },
      { path: 'artifacts/raw/weights.xlsx', name: 'weights.xlsx', category: 'artifacts', size_bytes: 38912 },
      { path: 'artifacts/raw/summary.csv', name: 'summary.csv', category: 'artifacts', size_bytes: 2048 },
      { path: 'artifacts/review/audit.md', name: 'audit.md', category: 'artifacts', size_bytes: 1200 },
      { path: 'artifacts/nav.chart.json', name: 'nav.chart.json', category: 'artifacts', size_bytes: 18000 },
    ];

    const answerMd = [
      '## 核心结论',
      '',
      '详见 [宏观策略研报](artifacts/notes/macro_report.md)、[行业权重表](artifacts/raw/weights.xlsx) 与 [回测明细](artifacts/raw/summary.csv)，数据口径参考 [Wind 官网](https://www.wind.com.cn)。',
      '',
      '![宏观择时净值](artifacts/nav.chart.json)',
      '',
      '| 策略 | 年化收益 | 最大回撤 | 夏普比率 |',
      '| --- | --- | --- | --- |',
      '| 纯宏观 | +18.60% | -8.42% | 1.92 |',
      '| 沪深300 | +6.20% | -24.15% | 0.54 |',
    ].join('\n');

    const rawSession = {
      id: 's-v3m4',
      title: '宏观择时策略复盘',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex CLI',
      model: 'gpt-5.3-codex',
      mode: 'deep',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [initialWorkspaceFiles[0]],
      artifact_files: initialWorkspaceFiles.slice(1),
      workspace_files: initialWorkspaceFiles,
      sources: [
        { id: 'S1', title: 'DataHub 宏观指标库', source_kind: 'datahub', provider: 'datahub' },
      ],
      turns: [
        {
          id: 'turn-1',
          turn_id: 'turn-1',
          round_number: 1,
          question: '复盘宏观择时策略并输出多视图活图与底表',
          mode: 'deep',
          status: 'completed',
          answer: answerMd,
          sources: [
            { id: 'S1', title: 'DataHub 宏观指标库', source_kind: 'datahub', provider: 'datahub' },
          ],
          turn_meta: {
            turn_id: 'turn-1',
            harness_id: 'builtin-codex',
            harness_name: 'Codex CLI',
            model: 'gpt-5.3-codex',
            duration_ms: 12400,
          },
        },
      ],
      messages: [
        { id: 'u1', role: 'user', text: '复盘宏观择时策略并输出多视图活图与底表', turn_id: 'turn-1' },
        { id: 'a1', role: 'assistant', text: answerMd, turn_id: 'turn-1' },
      ],
      plan: [],
      steps: [],
    };

    const projected = projectHarnessSession(rawSession);
    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex CLI',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'gpt-5.3-codex', label: 'GPT-5.3 Codex', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.3-codex' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-v3m4' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'deep',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.3-codex',
      selectedReasoningEffort: '',
      toolIds: [],
      methodIds: [],
    };

    const mockM2 = {
      previewFile: async (relPath, opts = {}) => {
        previewCalls.push({ sid: 's-v3m4', relPath, sheet: opts.sheet || '' });
        if (relPath === 'artifacts/nav.chart.json') {
          return {
            path: relPath,
            name: 'nav.chart.json',
            kind: 'chart',
            mimeType: 'application/json',
            previewUrl: `/api/research/fingpt-harness/sessions/s-v3m4/files/${relPath}`,
            downloadUrl: `/api/research/fingpt-harness/sessions/s-v3m4/files/${relPath}?download=1`,
            chartSpec: chartV2,
          };
        }
        if (relPath === 'artifacts/raw/weights.xlsx') {
          return makeSampleXlsxPreview(opts.sheet || '总览看板');
        }
        if (relPath === 'artifacts/raw/summary.csv') {
          return makeSampleCsvPreview();
        }
        if (relPath === 'artifacts/notes/macro_report.md') {
          return {
            path: relPath,
            name: 'macro_report.md',
            kind: 'text',
            mimeType: 'text/markdown',
            sizeBytes: 3400,
            previewUrl: `/api/research/fingpt-harness/sessions/s-v3m4/files/${relPath}`,
            downloadUrl: `/api/research/fingpt-harness/sessions/s-v3m4/files/${relPath}?download=1`,
            text: '# 宏观策略研报\n\n参见 [底表汇总](artifacts/raw/summary.csv)。',
          };
        }
        return {
          path: relPath,
          name: relPath.split('/').pop(),
          kind: 'text',
          mimeType: 'text/plain',
          previewUrl: '',
          downloadUrl: '',
          text: 'ok',
        };
      },
      listFiles: async () => {
        listFilesCalls += 1;
        return [
          ...projected.workspaceFiles,
          {
            path: 'artifacts/collab/worker_summary.md',
            name: 'worker_summary.md',
            category: 'artifacts',
            sizeBytes: 980,
          },
        ];
      },
      uploadFiles: async () => ({ uploaded: [], inputFiles: projected.inputFiles }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: projected.inputFiles }),
      deleteInputFile: async () => ({ removed: '', inputFiles: projected.inputFiles }),
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: projected.inputFiles }),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 's-v3m4', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [],
      searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      updateContext: async () => ({}),
    };

    const term = terminalModel({
      api: {},
      controller: {
        state,
        setDraft() {},
        cancel: async () => {},
        setModel() {},
      },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
    });
    term.skills = async () => [];
    term.methods = async () => [];
    term.m2 = mockM2;

    wb = shell.createWorkbench(env.root);
    const ws = fingptWorkspaceModel({ state, route, detail: rawSession, catalog, terminal: term });
    wb.paint({
      className: 'app-shell context-open',
      topbar: topbarModel({ route, contextOpen: true }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: ws,
    });
    await flush(120);

    // ---- 1. `.chart.json` v2 Multi-View Interactive Chart ----
    const chartEl = env.root.querySelector('[data-interactive-chart="true"]');
    assert.ok(chartEl, 'v2 .chart.json should render interactive chart');
    assert.equal(chartEl.getAttribute('data-active-view'), 'post_release');

    const viewsBar = chartEl.querySelector('[data-chart-views="true"]');
    assert.ok(viewsBar, 'multi-view switcher bar must render');
    const viewBtns = viewsBar.querySelectorAll('[data-chart-view-id]');
    assert.equal(viewBtns.length, 3, 'should render 3 view buttons');

    // Inline legend metric badge
    assert.ok(chartEl.querySelector('[data-chart-badge="114.28%"]'), 'should render inline legend badge 114.28%');
    assert.ok(chartEl.querySelector('[data-chart-badge="32.10%"]'), 'should render inline legend badge 32.10%');

    // Reference line on default view
    assert.ok(chartEl.querySelector('[data-reference-line="1"]'), 'should render horizontal dashed reference line');

    // Footnote
    const footnoteEl = chartEl.querySelector('[data-chart-footnote="true"]');
    assert.ok(footnoteEl && /退出阈值/.test(footnoteEl.textContent), 'should render chart footnote');

    // High-density 1,000-point daily NAV: zero <circle> DOM bloat before hover, hover shows dot + crosshair + tooltip
    const svgEl = chartEl.querySelector('svg.fg-ichart-svg');
    assert.ok(svgEl);
    assert.equal(svgEl.querySelectorAll('circle').length, 0, '1000-point dense NAV must NOT render 1000 <circle> DOM nodes');
    svgEl.dispatchEvent(new env.DomEvent('mousemove', { bubbles: true, clientX: 320, clientY: 140 }));
    await flush(40);
    assert.ok(chartEl.querySelector('[data-chart-crosshair="true"]'), 'hover crosshair renders on dense NAV');
    assert.ok(svgEl.querySelector('[data-chart-hover-dot="true"]'), 'single active hover dot renders on dense NAV');
    assert.ok(chartEl.querySelector('[data-chart-tooltip="true"]'), 'floating tooltip renders on dense NAV');

    // Switch to `得分` view -> bar chart with -0.05 exit threshold reference line + data_labels
    viewsBar.querySelector('[data-chart-view-id="score"]').click();
    await flush(40);
    assert.equal(chartEl.getAttribute('data-active-view'), 'score');
    assert.equal(chartEl.getAttribute('data-chart-type'), 'bar');
    assert.ok(chartEl.querySelector('[data-reference-line="-0.05"]'), 'score view renders -0.05 exit threshold line');
    assert.ok(chartEl.querySelectorAll('[data-chart-data-label="true"]').length >= 4, 'score view renders data_labels');
    assert.ok(chartEl.querySelector('[data-chart-badge="+0.42"]'), 'score view renders updated legend badge');

    // Switch to `CPI 影响` view -> custom sparse data_labels array
    viewsBar.querySelector('[data-chart-view-id="cpi_impact"]').click();
    await flush(40);
    assert.equal(chartEl.getAttribute('data-active-view'), 'cpi_impact');
    const cpiLabels = Array.from(chartEl.querySelectorAll('[data-chart-data-label="true"]')).map((n) => n.textContent);
    assert.deepEqual(cpiLabels, ['拐点 2.8%', '+4.8%']);

    // ---- 2. Markdown Table Right-Aligned Numeric Columns & One-Click Copy ----
    const mdTableWrap = env.root.querySelector('[data-md-table-wrap="true"]');
    assert.ok(mdTableWrap, 'Markdown table wrapper must render');
    const numericCells = mdTableWrap.querySelectorAll('td.is-num');
    assert.ok(numericCells.length >= 6, 'numeric columns must receive .is-num class');
    const copyTableBtn = mdTableWrap.querySelector('[data-md-table-copy="true"]');
    assert.ok(copyTableBtn, 'Markdown table copy button must render');
    assert.equal(copyTableBtn.getAttribute('data-tooltip'), null, 'Visible table copy button must not render duplicate hover tooltip');
    copyTableBtn.click();
    await flush(40);
    assert.equal(copyTableBtn.getAttribute('data-copied'), 'true');
    assert.match(copyTableBtn.textContent, /已复制/);
    assert.ok(env.clipboardWrites.some((t) => t.includes('纯宏观\t+18.60%\t-8.42%\t1.92')), 'clean TSV copied to clipboard');

    // ---- 3. In-Body Workspace File Links -> Open Right Panel Tab & Styled Excel Viewer ----
    const mdLinkBtn = env.root.querySelector('[data-workspace-file-link="artifacts/notes/macro_report.md"]');
    const xlsxLinkBtn = env.root.querySelector('[data-workspace-file-link="artifacts/raw/weights.xlsx"]');
    assert.ok(mdLinkBtn && mdLinkBtn.querySelector('[data-file-type-icon="markdown"]'), 'in-body .md link renders FileTypeIcon');
    assert.ok(xlsxLinkBtn && xlsxLinkBtn.querySelector('[data-file-type-icon="spreadsheet"]'), 'in-body .xlsx link renders FileTypeIcon');
    // External link stays a normal anchor
    const extLink = env.root.querySelector('a.rwb-md-link[href="https://www.wind.com.cn"]');
    assert.ok(extLink, 'external URL remains normal anchor');

    // Click in-body `.xlsx` link -> opens centered preview modal first with styled Excel viewer &「在面板中打开」
    xlsxLinkBtn.click();
    await flush(80);
    const previewModal = env.root.querySelector('[data-file-preview-modal="true"]');
    assert.ok(previewModal, 'clicking in-body file link opens centered preview modal first');
    const dockBtn = env.root.querySelector('[data-preview-open-in-panel="true"]');
    assert.ok(dockBtn && dockBtn.textContent.includes('在面板中打开'), 'preview modal provides 在面板中打开 action');
    dockBtn.click();
    await flush(80);
    assert.equal(env.root.querySelector('[data-file-preview-modal="true"]'), null, 'clicking 在面板中打开 closes modal');
    const tabsBar = env.root.querySelector('[data-file-tabs-bar="true"]');
    assert.ok(tabsBar, 'Multi-File Tab Bar renders when docked into right panel');
    assert.ok(tabsBar.querySelector('[data-file-tab="artifacts/raw/weights.xlsx"][data-active="true"]'));

    // ---- 4. Styled Multi-Sheet `.xlsx` Excel Viewer ----
    const xlsxViewer = env.root.querySelector('[data-spreadsheet-viewer="true"][data-spreadsheet-kind="xlsx"]');
    assert.ok(xlsxViewer, 'styled Excel viewer must render for .xlsx');
    assert.ok(xlsxViewer.querySelector('[data-excel-col="A"]'), 'Excel A column header renders');
    assert.ok(xlsxViewer.querySelector('[data-excel-col="C"]'), 'Excel C column header renders');
    assert.ok(xlsxViewer.querySelector('[data-excel-row="1"]'), 'Excel row 1 header renders');
    const mergedCell = xlsxViewer.querySelector('[data-merged="1x3"]');
    assert.ok(mergedCell, 'merged cell with colSpan=3 renders');
    assert.equal(mergedCell.getAttribute('colspan'), '3');
    assert.equal(mergedCell.getAttribute('data-cell-bg'), '#1F4E79');
    assert.equal(mergedCell.style.color, '#FFFFFF', 'colored banner cell preserves explicit white contrast ink');
    // Dark Mode contrast regression: uncolored cells with default Excel `#000000` / `#111827` fg must NOT force inline black text
    const allCells = xlsxViewer.querySelectorAll('td.fg-sheet-cell');
    const uncoloredDefaultFgCell = allCells.find((td) => td.textContent === '年化收益');
    const uncoloredSlateFgCell = allCells.find((td) => td.textContent === '6.2%');
    const uncoloredChromaticCell = allCells.find((td) => td.textContent === '夏普比率');
    assert.ok(uncoloredDefaultFgCell && !uncoloredDefaultFgCell.style.color, 'uncolored cell with fg:#000000 must defer to var(--text) for Dark Mode contrast');
    assert.ok(uncoloredSlateFgCell && !uncoloredSlateFgCell.style.color, 'uncolored cell with near-black fg:#111827 must defer to var(--text)');
    assert.equal(uncoloredChromaticCell?.style.color, '#DC2626', 'uncolored cell with explicit chromatic ink preserves its hue');
    assert.match(xlsxViewer.querySelector('[data-sheet-summary="true"]').textContent, /3 个工作表 · 38\.0 KB/);

    // Bottom multi-sheet tab bar switching
    const sheetTabs = xlsxViewer.querySelector('[data-sheet-tabs="true"]');
    assert.ok(sheetTabs, 'bottom multi-sheet tab bar renders');
    const sheet2Btn = sheetTabs.querySelector('[data-sheet-tab="月度明细"]');
    assert.ok(sheet2Btn);
    sheet2Btn.click();
    await flush(80);
    assert.ok(previewCalls.some((c) => c.relPath === 'artifacts/raw/weights.xlsx' && c.sheet === '月度明细'));
    assert.match(env.root.querySelector('[data-spreadsheet-kind="xlsx"]').textContent, /2025-01/);

    // ---- 5. Open Second & Third Files in Multi-File Tab Bar + Pro `.csv` Viewer ----
    const csvLinkBtn = env.root.querySelector('[data-workspace-file-link="artifacts/raw/summary.csv"]');
    csvLinkBtn.click();
    await flush(80);
    env.root.querySelector('[data-preview-open-in-panel="true"]').click();
    await flush(80);
    const csvViewer = env.root.querySelector('[data-spreadsheet-viewer="true"][data-spreadsheet-kind="csv"]');
    assert.ok(csvViewer, 'pro CSV viewer renders for .csv');
    assert.match(csvViewer.querySelector('[data-sheet-summary="true"]').textContent, /3 行 · 4 列 · 2\.0 KB/);
    assert.ok(csvViewer.querySelector('[data-csv-row="1"]'), 'CSV viewer renders row numbers');
    assert.equal(csvViewer.getAttribute('data-csv-mode'), 'table');

    // Toggle CSV </> Table <-> Raw source view
    const csvToggleBtn = csvViewer.querySelector('[data-csv-mode-toggle="true"]');
    assert.ok(csvToggleBtn);
    csvToggleBtn.click();
    await flush(40);
    assert.equal(csvViewer.getAttribute('data-csv-mode'), 'raw');
    const rawPre = csvViewer.querySelector('[data-csv-raw="true"]');
    assert.ok(rawPre && rawPre.textContent.includes('600519.SH,食品饮料,18.5%,+12.4%'));
    csvToggleBtn.click();
    await flush(40);
    assert.equal(csvViewer.getAttribute('data-csv-mode'), 'table');

    // Copy CSV
    const csvCopyBtn = csvViewer.querySelector('[data-sheet-copy="true"]');
    csvCopyBtn.click();
    await flush(40);
    assert.equal(csvCopyBtn.getAttribute('data-copied'), 'true');

    // Open `.md` file too -> now 3 file tabs open side-by-side!
    mdLinkBtn.click();
    await flush(80);
    env.root.querySelector('[data-preview-open-in-panel="true"]').click();
    await flush(80);
    const openTabs = env.root.querySelectorAll('[data-file-tabs-bar="true"] .fg-file-tab');
    assert.equal(openTabs.length, 3, 'should hold 3 open file tabs simultaneously');

    // Close `macro_report.md` tab -> cleanly switches to remaining tab
    env.root.querySelector('[data-file-tab-close="artifacts/notes/macro_report.md"]').click();
    await flush(40);
    assert.equal(env.root.querySelectorAll('[data-file-tabs-bar="true"] .fg-file-tab').length, 2);

    // ---- 6. Collapsible File Tree: Fold/Expand, Live Search & Refresh ----
    env.root.querySelector('[data-file-tab="__tree__"]').click();
    await flush(40);
    assert.equal(Boolean(env.root.querySelector('[data-drill-reader="true"]')), false, 'clicking [文件] returns to file tree');
    const treeEl = env.root.querySelector('[data-file-tree="true"]');
    assert.ok(treeEl, 'collapsible file tree renders');

    const rawDirBtn = treeEl.querySelector('[data-tree-dir="artifacts/raw"]');
    assert.ok(rawDirBtn);
    assert.equal(rawDirBtn.getAttribute('aria-expanded'), 'true');
    rawDirBtn.click();
    await flush(30);
    assert.equal(rawDirBtn.getAttribute('aria-expanded'), 'false');
    assert.equal(Boolean(treeEl.querySelector('[data-workspace-file="artifacts/raw/weights.xlsx"]')), false, 'collapsing folder hides its files');
    rawDirBtn.click();
    await flush(30);
    assert.ok(treeEl.querySelector('[data-workspace-file="artifacts/raw/weights.xlsx"]'), 'expanding folder restores its files');

    // Collapse all / expand all toggle button
    const toggleAllBtn = env.root.querySelector('[data-file-tree-toggle-all="true"]');
    assert.ok(toggleAllBtn);
    toggleAllBtn.click();
    await flush(30);
    assert.equal(toggleAllBtn.getAttribute('data-all-collapsed'), 'true');
    assert.equal(Boolean(treeEl.querySelector('[data-workspace-file="artifacts/raw/weights.xlsx"]')), false);
    toggleAllBtn.click();
    await flush(30);
    assert.equal(toggleAllBtn.getAttribute('data-all-collapsed'), 'false');
    assert.ok(treeEl.querySelector('[data-workspace-file="artifacts/raw/weights.xlsx"]'));

    // Live search filter
    const searchInput = env.root.querySelector('[data-file-tree-search="true"]');
    assert.ok(searchInput);
    searchInput._value = 'audit';
    searchInput.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    searchInput.dispatchEvent(new env.DomEvent('change', { bubbles: true }));
    await flush(40);
    assert.ok(env.root.querySelector('[data-workspace-file="artifacts/review/audit.md"]'), 'matching file stays visible');
    assert.equal(Boolean(env.root.querySelector('[data-workspace-file="artifacts/raw/weights.xlsx"]')), false, 'non-matching file filtered out');
    searchInput._value = '';
    searchInput.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    searchInput.dispatchEvent(new env.DomEvent('change', { bubbles: true }));
    await flush(40);

    // Refresh button calls m2.listFiles() and renders newly added file in collab folder
    const refreshBtn = env.root.querySelector('[data-file-tree-refresh="true"]');
    assert.ok(refreshBtn);
    refreshBtn.click();
    await flush(60);
    assert.equal(listFilesCalls, 1, 'refresh button invokes m2.listFiles()');
    assert.ok(env.root.querySelector('[data-workspace-file="artifacts/collab/worker_summary.md"]'), 'refreshed tree displays newly discovered file');

  } finally {
    wb?.unmount?.();
    env.restore();
  }
});

test('V3-M4 regression: in-body file link opens shared Research Space once via openReferences without double-toggling .fg-space-toggle', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_toggle=${Date.now()}`);
    let spaceOpen = false;
    let openRefCalls = 0;
    let toggleClicks = 0;

    const rawSession = {
      id: 's-v3m4-toggle',
      title: '面板防双击回归',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex CLI',
      model: 'gpt-5.3-codex',
      mode: 'deep',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [],
      artifact_files: [
        { path: 'artifacts/notes/report.md', name: 'report.md', category: 'artifacts', size_bytes: 512 },
      ],
      workspace_files: [
        { path: 'artifacts/notes/report.md', name: 'report.md', category: 'artifacts', size_bytes: 512 },
      ],
      sources: [],
      turns: [
        {
          id: 'turn-1',
          turn_id: 'turn-1',
          round_number: 1,
          question: '测试链接打开右侧栏',
          mode: 'deep',
          status: 'completed',
          answer: '请查看 [研报正文](artifacts/notes/report.md)。',
          sources: [],
        },
      ],
      messages: [
        { id: 'u1', role: 'user', text: '测试链接打开右侧栏', turn_id: 'turn-1' },
        { id: 'a1', role: 'assistant', text: '请查看 [研报正文](artifacts/notes/report.md)。', turn_id: 'turn-1' },
      ],
      plan: [],
      steps: [],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex CLI',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'gpt-5.3-codex', label: 'GPT-5.3 Codex', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.3-codex' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-v3m4-toggle' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'deep',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.3-codex',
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
      openReferences: () => {
        openRefCalls += 1;
        spaceOpen = true;
      },
    });
    term.skills = async () => [];
    term.methods = async () => [];
    term.m2 = {
      previewFile: async (relPath) => ({
        path: relPath,
        name: 'report.md',
        kind: 'text',
        mimeType: 'text/markdown',
        previewUrl: '',
        downloadUrl: '',
        text: '# 研报正文',
      }),
      listFiles: async () => [],
      uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
      deleteInputFile: async () => ({ removed: '', inputFiles: [] }),
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: [] }),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 's-v3m4-toggle', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [],
      searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      updateContext: async () => ({}),
    };

    const wb = shell.createWorkbench(env.root);
    const ws = fingptWorkspaceModel({ state, route, detail: rawSession, catalog, terminal: term });
    ws.researchSpaceOpen = false;
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route, contextOpen: false }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: ws,
    });
    await flush(60);

    // Mount a simulated shell `.fg-space-toggle` button mirroring app.mjs toggle behavior
    const toggleBtn = env.doc.createElement('button');
    toggleBtn.className = 'fg-space-toggle';
    toggleBtn.setAttribute('aria-expanded', 'false');
    toggleBtn.addEventListener('click', () => {
      toggleClicks += 1;
      spaceOpen = !spaceOpen;
      toggleBtn.setAttribute('aria-expanded', String(spaceOpen));
    });
    env.root.appendChild(toggleBtn);

    const link = env.root.querySelector('[data-workspace-file-link="artifacts/notes/report.md"]');
    assert.ok(link, 'in-body workspace file link must render');
    link.click();
    await flush(60);
    assert.ok(env.root.querySelector('[data-file-preview-modal="true"]'), 'in-body link opens centered preview modal first');
    assert.equal(openRefCalls, 0, 'opening preview modal must not force-open shared Research Space yet');
    const dockBtn = env.root.querySelector('[data-preview-open-in-panel="true"]');
    assert.ok(dockBtn, 'preview modal exposes 在面板中打开 button');
    dockBtn.click();
    await flush(60);

    assert.equal(openRefCalls, 1, 'openReferences must be called once when docking into shared Research Space');
    assert.equal(toggleClicks, 0, '.fg-space-toggle must NOT be double-clicked back to closed');
    assert.equal(spaceOpen, true, 'shared Research Space must remain open after docking file from modal');
    assert.equal(env.root.querySelector('[data-depth-pill="artifacts"]'), null, 'boxed depth pills remain removed from minimalist answer footer');
  } finally {
    env.restore();
  }
});

test('Research Space omits redundant heading row & composer image attachment renders thumbnail card with zoom lightbox', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_img=${Date.now()}`);
    let deletedPath = '';

    const rawSession = {
      id: 's-v3m4-img',
      title: '图片预览与精简顶栏验证',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex CLI',
      model: 'gpt-5.3-codex',
      mode: 'deep',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [
        {
          path: 'uploads/pasted-shot.png',
          name: 'pasted-shot.png',
          mime_type: 'image/png',
          category: 'uploads',
          size_bytes: 24576,
          included_in_turn: true,
          preview_url: '/api/research/fingpt-harness/sessions/s-v3m4-img/files/uploads/pasted-shot.png',
          download_url: '/api/research/fingpt-harness/sessions/s-v3m4-img/files/uploads/pasted-shot.png?download=1',
        },
      ],
      artifact_files: [],
      workspace_files: [],
      sources: [],
      turns: [
        {
          id: 'turn-1',
          turn_id: 'turn-1',
          round_number: 1,
          question: '看下这张截图',
          mode: 'deep',
          status: 'completed',
          answer: '已收到图片。',
          sources: [],
        },
      ],
      messages: [
        { id: 'u1', role: 'user', text: '看下这张截图', turn_id: 'turn-1', created_at: 1798228092 },
        { id: 'a1', role: 'assistant', text: '已收到图片。', turn_id: 'turn-1', created_at: 1798228100 },
      ],
      plan: [],
      steps: [],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex CLI',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'gpt-5.3-codex', label: 'GPT-5.3 Codex', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.3-codex' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-v3m4-img' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'deep',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.3-codex',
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
    term.m2 = {
      previewFile: async () => ({ path: '', name: '', kind: 'text', text: '' }),
      listFiles: async () => [],
      uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
      deleteInputFile: async (relPath) => {
        deletedPath = relPath;
        return { removed: relPath, inputFiles: [] };
      },
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: [] }),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 's-v3m4-img', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [],
      searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      updateContext: async () => ({}),
    };

    const wb = shell.createWorkbench(env.root);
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
    await flush(60);

    // 1. Right panel omits redundant "研究空间" header row and keeps tabs directly on top row
    const aside = env.root.querySelector('.context-panel');
    assert.equal(aside?.getAttribute('data-m2-space'), 'true', 'M2 Research Space marks data-m2-space="true"');
    assert.equal(env.root.querySelector('.fg-space-heading'), null, 'Redundant 研究空间 title row must NOT render');
    assert.equal(aside?.querySelector('.context-header'), null, 'M2 Research Space omits extra context-header row');
    assert.ok(env.root.querySelector('.fg-m2-panel > .fg-m2-tabs [data-panel-tab="sources"]'), 'Tabs sit directly at top of Research Space');

    // 2. Pasted/uploaded image renders 64x64 thumbnail card, opens full-screen lightbox on click, and removes cleanly
    const thumb = env.root.querySelector('[data-composer-image-thumb="uploads/pasted-shot.png"]');
    assert.ok(thumb, 'Image input renders as composer thumbnail card');
    const thumbImg = thumb.querySelector('img.fg-composer-thumb-img');
    assert.ok(thumbImg, 'Thumbnail card renders preview <img>');
    assert.match(thumbImg.getAttribute('src') || '', /pasted-shot\.png/);

    // Empty text composer with uploaded image stays sendable
    const sendBtn = env.root.querySelector('.fg-send-btn');
    assert.equal(sendBtn?.getAttribute('data-send-state'), 'ready', 'Image attachment makes composer sendable');

    // Click thumbnail -> opens dark-backdrop lightbox in document.body
    thumb.querySelector('.fg-composer-thumb-trigger').click();
    await flush(40);
    const lightbox = env.doc.body.querySelector('[data-image-lightbox="true"]');
    assert.ok(lightbox, 'Clicking thumbnail opens full-image lightbox');
    assert.match(lightbox.textContent || '', /pasted-shot\.png/);
    assert.ok(lightbox.querySelector('img.fg-image-lightbox-img'), 'Lightbox renders full preview image');

    // Close lightbox
    lightbox.querySelector('[data-image-lightbox-close="true"]').click();
    await flush(40);
    assert.equal(env.doc.body.querySelector('[data-image-lightbox="true"]'), null, 'Clicking close dismisses lightbox');

    // Remove thumbnail calls deleteInputFile without opening lightbox
    thumb.querySelector('[data-composer-image-remove="uploads/pasted-shot.png"]').click();
    await flush(40);
    assert.equal(deletedPath, 'uploads/pasted-shot.png', 'Remove button deletes uploaded image');
    assert.equal(env.doc.body.querySelector('[data-image-lightbox="true"]'), null, 'Remove click does not trigger lightbox');
  } finally {
    env.restore();
  }
});

test('Plan outline card filters out tool/methodology noise, supports supplement note, omits redundant report header & preserves <ol start>', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_plan=${Date.now()}`);
    const planMarkdown = [
      '**轻量核查**',
      '- 行情：603986.SH 较 6 月高点回撤 76.2%。',
      '- 基本面：2026 前三季度营收 202.97 亿元。',
      '',
      '**研究提纲**',
      '',
      '1. **事实层：到底跌了多少、从哪一天开始**',
      '',
      '1.1 分别测算 6 月 1 日与 6 月 29 日高点至今的回撤幅度。',
      '',
      '2. **定价层：主要杀的是估值，还是盈利预期**',
      '',
      '2.1 拆解 EPS 与 PE 变化。',
      '',
      '3. **基本面层：高景气是否已经充分定价**',
      '',
      '4. **结论与前瞻判断**',
      '',
      '**数据来源与取数方案**',
      '- 优先调用 DataHub：`get_stock_kline`、`get_stock_quote`、`get_stock_financials`',
      '- 公开资料用于核验公司公告与行业同业',
      '',
      '**关键口径与约束**',
      '- 主口径采用前复权、人民币价格',
      '',
      '**待您确认的问题**',
      '1. 最终是否需要情景估值表或 Excel 模型？',
      '2. 数据截止日是否按 2026-12-25？',
    ].join('\n');

    let sentPayload = null;
    const rawSession = {
      id: 's-v3m4-plan',
      session_id: 's-v3m4-plan',
      title: '分析为什么 兆易创新 (603986.SH) 杀得这么狠',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'ds/flash-fast',
      mode: 'agent',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [],
      artifact_files: [],
      workspace_files: [],
      sources: [],
      turns: [
        {
          id: 'turn-1',
          turn_id: 'turn-1',
          round_number: 1,
          question: '分析为什么 兆易创新 (603986.SH) 杀得这么狠',
          mode: 'agent',
          status: 'completed',
          answer: planMarkdown,
          sources: [],
        },
      ],
      messages: [
        {
          id: 'u1',
          role: 'user',
          text: '/plan 分析为什么 兆易创新 (603986.SH) 杀得这么狠',
          inline_tokens: [{ kind: 'plan', label: 'Plan' }],
          turn_id: 'turn-1',
        },
        { id: 'a1', role: 'assistant', text: planMarkdown, turn_id: 'turn-1' },
      ],
      plan: [],
      steps: [],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'ds/flash-fast', label: 'DeepSeek Flash', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'ds/flash-fast' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-v3m4-plan' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'agent',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'ds/flash-fast',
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
    term.send = async (prompt, opts) => {
      sentPayload = { prompt, opts };
    };
    term.skills = async () => [];
    term.methods = async () => [];

    const wb = shell.createWorkbench(env.root);
    const ws = fingptWorkspaceModel({ state, route, detail: rawSession, catalog, terminal: term });
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: ws,
    });
    await flush(60);

    // 1. Redundant `.fg-report > header` ("最终报告 | 全屏 | Markdown | 导出") must NOT render
    assert.equal(env.root.querySelector('.fg-report'), null, 'Redundant legacy .fg-report wrapper header must be removed');
    const assistantMsg = env.root.querySelector('.fg-assistant');
    assert.ok(assistantMsg, 'Assistant message renders');
    assert.doesNotMatch(assistantMsg.textContent || '', /最终报告/, 'Bogus 最终报告 header must not appear in assistant reply');

    // Fullscreen reader is pinned in main action bar; 转为报告 & 摘录到笔记 live inside `···` menu
    const fsBtn = env.root.querySelector('.fg-actions button[aria-label="全屏阅读"]');
    assert.ok(fsBtn, 'Fullscreen reader is directly visible in main action bar');
    fsBtn.click();
    await flush(30);
    assert.ok(env.root.querySelector('.fg-report-reader'), 'Clicking 全屏阅读 opens report reader modal');

    // 2. Markdown ordered list preserves start="2" after interrupted paragraph `1.1 ...`
    const olists = Array.from(env.root.querySelectorAll('ol.rwb-md-olist'));
    assert.ok(olists.some((ol) => ol.getAttribute('start') === '2'), 'Interrupted ordered list must preserve start="2"');

    // 3. Plan outline card extracts ONLY the 4 true chapters (zero DataHub tools / methodology / confirmation questions)
    const card = env.root.querySelector('[data-plan-outline-card="true"]');
    assert.ok(card, 'Plan outline card renders for /plan turn');
    assert.equal(card.getAttribute('data-outline-origin'), 'plan', '/plan card declares plan origin');
    assert.match(card.querySelector('.fg-plan-outline-title')?.textContent || '', /提纲规划/, '/plan card header shows 提纲规划');
    assert.match(card.querySelector('.fg-plan-outline-pill')?.textContent || '', /单轮直出/, '/plan card pill shows 单轮直出');
    assert.equal(card.querySelector('[data-plan-outline-templates-trigger]'), null, '/plan card hides template dropdown');
    assert.equal(card.querySelector('.fg-plan-outline-mode-seg'), null, '/plan card hides 单轮执行/深度并行 mode toggle');
    assert.match(card.querySelector('[data-plan-outline-run="true"]')?.textContent || '', /开始执行/, '/plan card CTA shows 开始执行');
    assert.equal(card.querySelector('[data-plan-outline-config-trigger]'), null, 'Per-chapter config drawer trigger is removed');
    const rows = Array.from(card.querySelectorAll('[data-plan-outline-row]'));
    assert.equal(rows.length, 4, 'Must extract only the 4 real outline chapters, ignoring tools/methodology/questions');
    const outlineListText = card.querySelector('.fg-plan-outline-list')?.textContent || '';
    assert.doesNotMatch(outlineListText, /get_stock_kline|前复权|Excel 模型/, 'Technical noise must not pollute outline items');
    const questionsBar = card.querySelector('[data-plan-outline-questions="true"]');
    assert.ok(questionsBar, 'Clarification questions render inside collapsible optional disclosure');
    assert.equal(questionsBar.getAttribute('data-open'), 'false', 'Optional questions start collapsed by default');
    assert.match(questionsBar.textContent || '', /可选口径补充 · 2 项（不填将按默认执行）/);
    assert.equal(card.querySelector('[data-plan-outline-question]'), null, 'Questions are hidden until expanded');
    const questionsToggle = card.querySelector('[data-plan-outline-questions-toggle="true"]');
    assert.ok(questionsToggle, 'Collapsible questions disclosure button renders');
    questionsToggle.click();
    await flush(20);
    assert.equal(questionsBar.getAttribute('data-open'), 'true');
    assert.equal((card.querySelector('[data-plan-outline-question="1"]')?.textContent || '').trim(), '01');
    assert.equal((card.querySelector('[data-plan-outline-question="2"]')?.textContent || '').trim(), '02');

    // Smart bottom composer placeholder while outline blueprint awaits confirmation
    const composerEditor = env.root.querySelector('.fg-rich-editor');
    assert.equal(
      composerEditor?.getAttribute('data-placeholder'),
      '可直接调整上方提纲并点「开始执行」，或在此补充要求…',
      'Composer placeholder guides user to confirm outline above while blueprint is pending',
    );

    // Inline edit: clearing text and blurring reverts to prior non-empty chapter title
    const firstEditBtn = card.querySelector('[data-plan-outline-edit]');
    const originalTitle = firstEditBtn.textContent;
    firstEditBtn.click();
    await flush(20);
    const editor = card.querySelector('.fg-plan-outline-editor');
    assert.ok(editor, 'Clicking chapter text opens inline textarea editor');
    editor.value = '   ';
    editor._valueTracker?.setValue?.(originalTitle);
    editor.dispatchEvent(new Event('input', { bubbles: true }));
    editor.dispatchEvent(new Event('focusout', { bubbles: true }));
    await flush(20);
    assert.equal(
      card.querySelector('[data-plan-outline-edit]').textContent,
      originalTitle,
      'Blank commit must revert to prior non-empty text rather than leaving an invisible row',
    );

    // Supplement note placeholder acknowledges detected confirmation questions & survives removing rows down to 1
    const noteBox = card.querySelector('[data-plan-outline-note="true"]');
    assert.ok(noteBox, 'Supplement note textarea renders');
    assert.match(noteBox.getAttribute('placeholder') || '', /2 项待确认问题/);
    noteBox.value = '需要 Excel 情景估值表；截止日按 2026-12-25。';
    noteBox._valueTracker?.setValue?.('');
    noteBox.dispatchEvent(new Event('input', { bubbles: true }));
    await flush(20);

    // Removing 3 of 4 chapters leaves 1 remaining item WITHOUT unmounting the card or losing supplementNote
    for (let k = 0; k < 3; k += 1) {
      const remBtns = card.querySelectorAll('.fg-plan-outline-remove');
      remBtns[remBtns.length - 1].click();
      await flush(15);
    }
    assert.ok(env.root.querySelector('[data-plan-outline-card="true"]'), 'Removing items down to 1 keeps card mounted');
    assert.equal(card.querySelectorAll('[data-plan-outline-row]').length, 1, '1 chapter remains selectable');
    assert.match(
      card.querySelector('[data-plan-outline-note="true"]').value,
      /需要 Excel 情景估值表/,
      'Supplement note survives pruning chapters down to 1',
    );

    card.querySelector('[data-plan-outline-run="true"]').click();
    await flush(40);
    assert.ok(sentPayload, 'Clicking 开始执行 sends compact prompt + structured confirmedOutline');
    assert.equal(sentPayload.opts?.deepResearch, false, '/plan card always submits with deepResearch: false');
    assert.match(sentPayload.prompt, /按已确认的 1 项研究提纲开始研究/);
    assert.match(sentPayload.prompt, /需要 Excel 情景估值表/);
    assert.deepEqual(
      sentPayload.opts?.confirmedOutline?.chapters,
      ['事实层：到底跌了多少、从哪一天开始'],
      'Structured confirmedOutline carries confirmed chapters cleanly',
    );
    assert.equal(sentPayload.opts?.confirmedOutline?.supplementNote, '需要 Excel 情景估值表；截止日按 2026-12-25。');
    assert.ok(env.root.querySelector('[data-plan-outline-confirmed="true"]'), 'Post-submit collapses into calm 1-line receipt');
  } finally {
    env.restore();
  }
});

test('Subagent progress track drills straight into T3-Code-style right panel subagent execution trace', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_subagent=${Date.now()}`);
    const rawSession = {
      id: 's-v3m4-subagent',
      session_id: 's-v3m4-subagent',
      title: '兆易创新分章并行研究',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'ds/flash-fast',
      mode: 'agent',
      deep_research: true,
      status: 'completed',
      fingpt_terminal: true,
      input_files: [],
      artifact_files: [
        {
          path: 'artifacts/subagents/ch-01-facts/summary.md',
          name: 'summary.md',
          category: 'artifacts',
          size_bytes: 640,
        },
      ],
      workspace_files: [
        {
          path: 'artifacts/subagents/ch-01-facts/summary.md',
          name: 'summary.md',
          category: 'artifacts',
          size_bytes: 640,
        },
      ],
      sources: [],
      turns: [
        {
          id: 'turn-sub-1',
          turn_id: 'turn-sub-1',
          round_number: 1,
          question: '按已确认的 3 项研究提纲启动分章并行深度研究',
          mode: 'agent',
          status: 'completed',
          duration_ms: 92000,
          turn_kind: 'collaboration',
          collaboration_meta: {
            enabled: true,
            dispatch_mode: 'outline_parallel',
            max_concurrency: 5,
            stage: 'completed',
            synthesis_status: 'completed',
            lead: {
              harness_id: 'builtin-codex',
              harness_name: 'Codex',
              model_id: 'ds/flash-fast',
              status: 'completed',
              elapsed_ms: 18000,
            },
            branches: [
              {
                subagent_id: 'sa-01',
                collab_branch_id: 'ch-01-facts',
                agent_label: '01 事实层：到底跌了多少',
                role: '第 1 章专项研究',
                task_title: '01 事实层：到底跌了多少',
                task_prompt: '测算 603986.SH 自 6 月高点至今的回撤与超额跌幅。',
                harness_id: 'builtin-codex',
                harness_name: 'Codex',
                model_id: 'ds/flash-fast',
                status: 'completed',
                step_count: 2,
                elapsed_ms: 34000,
                artifact_dir: 'artifacts/subagents/ch-01-facts',
                artifact_paths: ['artifacts/subagents/ch-01-facts/summary.md'],
                summary_excerpt: '较 6 月 29 日收盘 840.00 元回撤 76.2%，跑输半导体指数 41.8pct。',
              },
              {
                subagent_id: 'sa-02',
                collab_branch_id: 'ch-02-valuation',
                agent_label: '02 定价层：估值还是盈利',
                role: '第 2 章专项研究',
                task_title: '02 定价层：估值还是盈利',
                task_prompt: '拆分 EPS 与 PE 变动贡献。',
                harness_id: 'builtin-codex',
                harness_name: 'Codex',
                model_id: 'ds/flash-fast',
                status: 'completed',
                step_count: 1,
                elapsed_ms: 41000,
                artifact_dir: 'artifacts/subagents/ch-02-valuation',
                artifact_paths: [],
                summary_excerpt: '本轮杀跌以估值回归主导，前瞻 PE 从高点回落至 18x。',
              },
            ],
          },
          answer: '# 兆易创新深度研报\n\n已完成 2 路分章并行研究与总智能体汇总。',
          sources: [],
        },
      ],
      messages: [
        {
          id: 'u1',
          role: 'user',
          text: '按已确认的 3 项研究提纲启动分章并行深度研究',
          turn_id: 'turn-sub-1',
        },
        {
          id: 'a1',
          role: 'assistant',
          text: '# 兆易创新深度研报\n\n已完成 2 路分章并行研究与总智能体汇总。',
          turn_id: 'turn-sub-1',
          turn_kind: 'collaboration',
        },
      ],
      plan: [],
      steps: [
        {
          id: 'st-ch1-1',
          turn_id: 'turn-sub-1',
          kind: 'tool_call',
          tool_name: 'get_stock_kline',
          title: 'get_stock_kline · 603986.SH',
          status: 'completed',
          collab_branch_id: 'ch-01-facts',
          agent_label: '01 事实层：到底跌了多少',
        },
        {
          id: 'st-ch2-1',
          turn_id: 'turn-sub-1',
          kind: 'tool_call',
          tool_name: 'get_stock_financials',
          title: 'get_stock_financials · 603986.SH',
          status: 'completed',
          collab_branch_id: 'ch-02-valuation',
          agent_label: '02 定价层：估值还是盈利',
        },
      ],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'ds/flash-fast', label: 'DeepSeek Flash', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'ds/flash-fast' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-v3m4-subagent' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'agent',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'ds/flash-fast',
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
    term.m2 = {
      previewFile: async (relPath) => ({
        path: relPath,
        name: 'summary.md',
        kind: 'text',
        mimeType: 'text/markdown',
        previewUrl: '',
        content: '# 事实层\n回撤 76.2%',
      }),
      listFiles: async () => rawSession.workspace_files,
      downloadFileUrl: () => '',
      uploadFile: async () => ({}),
      deleteInputFile: async () => ({}),
      toggleInputFile: async () => ({}),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 's-v3m4-subagent', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [],
      searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      updateContext: async () => ({}),
    };

    const wb = shell.createWorkbench(env.root);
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

    // 1. Completed outline_parallel trail auto-collapses cleanly so the final report owns the first viewport
    const trail = env.root.querySelector('.fg-trail-v2');
    assert.ok(trail, 'Main chat renders v2 research trail');
    const trailToggle = trail.querySelector('.fg-tl-header');
    assert.ok(trailToggle, 'Main chat renders trail toggle button');
    assert.equal(trailToggle.getAttribute('aria-expanded'), 'false', 'Completed subagent trail starts collapsed');
    const trailHeaderText = trailToggle.textContent || '';
    assert.match(trailHeaderText, /分章并行研究/, 'Trail header uses 分章并行研究 instead of 多底座协同');
    assert.match(trailHeaderText, /2 个子智能体/, 'Collapsed header shows subagent count');
    assert.doesNotMatch(trailHeaderText, /多底座协同/, 'Single-harness subagent mode must not say 多底座协同');

    // Expand trail -> renders outline_parallel progress track with 2 clickable subagent rows and zero duplicate child steps
    trailToggle.click();
    await flush(40);
    assert.equal(trailToggle.getAttribute('aria-expanded'), 'true');
    const trailBodySteps = trail.querySelectorAll('.fg-step-line, .fg-tl-group');
    assert.equal(trailBodySteps.length, 0, 'Child branch steps should not duplicate below subagent track in main chat');

    const track = env.root.querySelector('[data-collab-timeline="true"]');
    assert.ok(track, 'Subagent Swarm checklist renders in main chat when expanded');
    assert.equal(track.getAttribute('data-collab-mode'), 'outline_parallel');
    assert.match(track.textContent || '', /分章协作/);
    assert.match(track.textContent || '', /2\/2/);
    assert.doesNotMatch(track.textContent || '', /并发 5/, 'Main stream Swarm checklist omits telemetry clutter like 并发 5');

    // Session Inspector holds the flat single-line subagent roster & concurrency telemetry
    const inspectorTurns = env.root.querySelector('[data-inspector-turns="true"]');
    assert.ok(inspectorTurns, 'Session Inspector renders turns & subagent roster');
    assert.match(inspectorTurns.textContent || '', /并发 5/, 'Concurrency metadata lives in Session Inspector');
    const inspectorCh1 = inspectorTurns.querySelector('[data-inspector-collaborator="ch-01-facts"]');
    assert.ok(inspectorCh1, 'Subagent row renders inside Session Inspector');
    assert.match(inspectorCh1.textContent || '', /01 事实层：到底跌了多少/);

    const ch1Btn = track.querySelector('[data-collab-branch="ch-01-facts"] button');
    assert.ok(ch1Btn, 'Subagent row in main chat Swarm checklist is clickable');
    ch1Btn.click();
    await flush(60);

    // 2. Clicking ch-01-facts drills right panel straight into that subagent's dedicated execution trace
    const detailView = env.root.querySelector('[data-subagent-detail="true"]');
    assert.ok(detailView, 'Right panel drills straight into subagent execution trace');
    assert.equal(detailView.getAttribute('data-subagent-id'), 'ch-01-facts');
    assert.match(detailView.textContent || '', /01 事实层：到底跌了多少/);
    assert.match(detailView.textContent || '', /603986\.SH/);
    assert.match(detailView.textContent || '', /summary\.md/);
    assert.ok(
      detailView.querySelector('[data-open-full-summary="artifacts/subagents/ch-01-facts/summary.md"]'),
      'Detail view provides direct jump button to full summary.md',
    );
    assert.match(detailView.textContent || '', /回撤 76\.2%/);
    assert.doesNotMatch(detailView.textContent || '', /财务报表/, 'Only ch-01-facts steps appear in ch-01-facts trace');

    // 3. Clicking back returns to T3-Code-style subagent list inside Activity tab
    detailView.querySelector('[data-subagent-back="true"]').click();
    await flush(40);
    assert.equal(env.root.querySelector('[data-subagent-detail="true"]'), null);
    const subList = env.root.querySelector('[data-subagent-list="true"]');
    assert.ok(subList, 'Activity tab renders T3-Code-style subagent list');
    assert.equal(subList.querySelectorAll('[data-subagent-row]').length, 2);

    // 4. Re-open detail and switch sessionId -> subagent drilldown resets cleanly
    subList.querySelector('[data-subagent-row="ch-01-facts"]').click();
    await flush(40);
    assert.ok(env.root.querySelector('[data-subagent-detail="true"]'), 'Subagent detail reopened');
    const otherSession = { ...rawSession, id: 's-v3m4-other', session_id: 's-v3m4-other', turns: [], messages: [], steps: [] };
    const route2 = { ...route, sessionId: 's-v3m4-other' };
    const ws2 = fingptWorkspaceModel({ state: { ...state, route: route2, detail: otherSession }, route: route2, detail: otherSession, catalog, terminal: term });
    ws2.researchSpaceOpen = true;
    wb.paint({
      className: 'app-shell context-open',
      topbar: topbarModel({ route: route2, contextOpen: true }),
      rail: primaryRailModel({ route: route2 }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: ws2,
    });
    await flush(60);
    assert.equal(env.root.querySelector('[data-subagent-detail="true"]'), null, 'Switching session clears subagent detail view');
  } finally {
    env.restore();
  }
});

test('Plan outline parser handles bold/deep/keyword-bearing headings, Chinese punctuation, mismatched fences & <ol start> bounds', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_plan_edge=${Date.now()}`);
    const edgePlanMd = [
      '**轻量核查**',
      '0. 零起点有序列表',
      '',
      '9999999999999999999999. 超大数字不应生成科学计数法 start',
      '',
      '1. 研究提纲',
      '',
      '**1. 事实层：复盘区间涨跌幅**',
      '### **2. 定价层：估值与盈利拆解**',
      '##### 3. 风险提示与下行边界',
      '4、资金与交易结构验证',
      '```markdown',
      '~~~',
      '9. 代码块内假章节不应被抓出',
      '```',
      '',
      '2. 待您确认的问题',
      '1. 是否纳入港股同业对比？',
    ].join('\n');

    const rawSession = {
      id: 's-v3m4-plan-edge',
      session_id: 's-v3m4-plan-edge',
      title: '边缘格式与未完成草稿测试',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'ds/flash-fast',
      mode: 'agent',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [],
      artifact_files: [],
      workspace_files: [],
      sources: [],
      turns: [
        {
          id: 'turn-1',
          turn_id: 'turn-1',
          round_number: 1,
          question: '/plan 边缘格式',
          mode: 'agent',
          status: 'completed',
          answer: edgePlanMd,
          sources: [],
        },
      ],
      messages: [
        {
          id: 'u1',
          role: 'user',
          text: '/plan 边缘格式',
          inline_tokens: [{ kind: 'plan', label: 'Plan' }],
          turn_id: 'turn-1',
        },
        { id: 'a1', role: 'assistant', text: edgePlanMd, turn_id: 'turn-1' },
      ],
      plan: [],
      steps: [],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'ds/flash-fast', label: 'DeepSeek Flash', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'ds/flash-fast' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-v3m4-plan-edge' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'agent',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'ds/flash-fast',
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

    const wb = shell.createWorkbench(env.root);
    const ws = fingptWorkspaceModel({ state, route, detail: rawSession, catalog, terminal: term });
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: ws,
    });
    await flush(60);

    const card = env.root.querySelector('[data-plan-outline-card="true"]');
    assert.ok(card, 'Plan outline card renders for bold/deep/Chinese-numbered markdown');
    const rowTexts = Array.from(card.querySelectorAll('[data-plan-outline-edit]')).map((el) => el.textContent);
    assert.deepEqual(
      rowTexts,
      [
        '事实层：复盘区间涨跌幅',
        '定价层：估值与盈利拆解',
        '风险提示与下行边界',
        '资金与交易结构验证',
      ],
      'All 4 bold/deep/keyword-bearing/Chinese-punctuated chapters extracted without fence leakage',
    );
    assert.match(
      card.querySelector('[data-plan-outline-note="true"]').getAttribute('placeholder') || '',
      /1 项待确认问题/,
      'Numbered `2. 待您确认的问题` switches to questions section cleanly',
    );

    const olists = Array.from(env.root.querySelectorAll('ol.rwb-md-olist'));
    assert.ok(olists.some((ol) => ol.getAttribute('start') === '0'), 'Zero-based list preserves start="0"');
    assert.ok(
      olists.every((ol) => !String(ol.getAttribute('start') || '').includes('e+')),
      'Oversized integer must never emit scientific-notation start attribute',
    );
  } finally {
    env.restore();
  }
});

test('Activity panel localizes newly added DataHub/plan tool labels & interactive chart keeps refline pill clear of tall right bars', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }
  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_labels_refline=${Date.now()}`);
    const barChartSpec = {
      version: 2,
      type: 'bar',
      title: '龙头制造业 PE 估值对比',
      x_axis: { categories: ['标的A', '标的B', '标的C', '龙头D'] },
      y_axis: { unit: '倍' },
      series: [{ name: 'PE(TTM)', data: [18, 22, 25, 48] }],
      reference_lines: [{ value: 30, label: '高成长制造业参考线', style: 'dashed' }],
    };

    const rawSession = {
      id: 's-v3m4-polish',
      session_id: 's-v3m4-polish',
      title: '中文标签与图表参考线打磨',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'ds/flash-fast',
      mode: 'agent',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [],
      artifact_files: [
        {
          path: 'artifacts/valuation_compare.chart.json',
          name: 'valuation_compare.chart.json',
          category: 'artifacts',
          size_bytes: 512,
        },
      ],
      workspace_files: [
        {
          path: 'artifacts/valuation_compare.chart.json',
          name: 'valuation_compare.chart.json',
          category: 'artifacts',
          size_bytes: 512,
        },
      ],
      sources: [],
      turns: [
        {
          id: 'turn-p1',
          turn_id: 'turn-p1',
          round_number: 1,
          question: '对比估值并核查宏观与 ETF 数据',
          mode: 'agent',
          status: 'completed',
          answer: '![估值对比](artifacts/valuation_compare.chart.json)\n\n已完成对比分析。',
          sources: [],
        },
      ],
      messages: [
        { id: 'u1', role: 'user', text: '对比估值并核查宏观与 ETF 数据', turn_id: 'turn-p1' },
        {
          id: 'a1',
          role: 'assistant',
          text: '![估值对比](artifacts/valuation_compare.chart.json)\n\n已完成对比分析。',
          turn_id: 'turn-p1',
        },
      ],
      plan: [],
      steps: [
        { id: 'st-1', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'update_plan', title: 'update_plan', status: 'completed' },
        { id: 'st-2', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'rwb_datahub_status', title: 'rwb_datahub_status', status: 'completed' },
        { id: 'st-3', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'get_stock_risk_metrics', title: 'get_stock_risk_metrics · 300750.SZ', status: 'completed' },
        { id: 'st-4', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'get_economic_series', title: 'get_economic_series · PMI', status: 'completed' },
        { id: 'st-5', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'get_etf_kline', title: 'get_etf_kline · 510300.SH', status: 'completed' },
        { id: 'st-6', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'get_etf_quote', title: 'get_etf_quote · 510300.SH', status: 'completed' },
        { id: 'st-7', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'search_fund_info', title: 'search_fund_info · 沪深300', status: 'completed' },
        { id: 'st-8', turn_id: 'turn-p1', kind: 'tool_call', tool_name: 'get_fund_nav', title: 'get_fund_nav · 110020', status: 'completed' },
      ],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'ds/flash-fast', label: 'DeepSeek Flash', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'ds/flash-fast' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-v3m4-polish' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'agent',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'ds/flash-fast',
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
    term.m2 = {
      previewFile: async (relPath) => ({
        path: relPath,
        name: 'valuation_compare.chart.json',
        kind: 'text',
        mimeType: 'application/json',
        previewUrl: '',
        chartSpec: barChartSpec,
        text: JSON.stringify(barChartSpec),
      }),
      listFiles: async () => rawSession.workspace_files,
      downloadFileUrl: () => '',
      uploadFile: async () => ({}),
      deleteInputFile: async () => ({}),
      toggleInputFile: async () => ({}),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 's-v3m4-polish', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [],
      searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      updateContext: async () => ({}),
    };

    const wb = shell.createWorkbench(env.root);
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
    await flush(100);

    // 1. Check Activity tab renders all 8 localized Chinese tool labels cleanly
    const activityTabBtn = Array.from(env.root.querySelectorAll('[role="tab"]')).find((el) =>
      (el.textContent || '').includes('活动'),
    );
    assert.ok(activityTabBtn, 'Activity tab button renders');
    activityTabBtn.click();
    await flush(40);
    const activityView = env.root.querySelector('[data-panel-view="activity"]');
    assert.ok(activityView, 'Activity view renders');
    const activityText = activityView.textContent || '';
    for (const expectedLabel of [
      '更新研究计划',
      '数据中心状态',
      '个股风险指标',
      '宏观经济序列',
      'ETF K 线',
      'ETF 行情',
      '基金检索',
      '基金净值',
    ]) {
      assert.ok(activityText.includes(expectedLabel), `Activity view must display Chinese label: ${expectedLabel}`);
    }

    // 2. Check interactive bar chart reference line renders pill + label ABOVE bars and flips away from tall right bar
    const chartEl = env.root.querySelector('[data-interactive-chart="true"]');
    assert.ok(chartEl, 'Bar chart renders');
    const svgEl = chartEl.querySelector('svg.fg-ichart-svg');
    assert.ok(svgEl, 'Bar chart SVG renders');
    const barGroup = svgEl.querySelector('g[data-series-name="PE(TTM)"]');
    const refGroup = svgEl.querySelector('g[data-chart-reference-lines="true"]');
    assert.ok(barGroup && refGroup, 'Both bar group and reference line group exist');
    const svgChildren = Array.from(svgEl.children);
    assert.ok(
      svgChildren.indexOf(refGroup) > svgChildren.indexOf(barGroup),
      'Reference line + label pill must paint AFTER bar series so bars never cover the label',
    );
    const pill = refGroup.querySelector('[data-reference-line-pill="30"]');
    const label = refGroup.querySelector('[data-reference-line-label="30"]');
    assert.ok(pill, 'Reference line renders token-based readable background pill');
    assert.ok(label, 'Reference line renders label text');
    assert.equal(label.textContent, '高成长制造业参考线');
    assert.equal(
      label.getAttribute('text-anchor'),
      'start',
      'Tall right bar collides with default right anchor, so reference line label flips cleanly to left side (start)',
    );
    assert.equal(pill.style.fill, 'var(--surface)', 'Reference line pill uses design token var(--surface)');
    assert.equal(pill.style.stroke, 'var(--line)', 'Reference line pill uses design token var(--line)');
  } finally {
    env.restore();
  }
});

test('FinGPT suppresses initial 本地检索 flash, omits 外置 Harness 执行中 jargon, and collapses deep todo bar cleanly', async () => {
  const {
    emptyHarnessesCatalog,
    harnessesCatalogLoading,
    applyHarnessesCatalog,
    handleHarnessesCatalogError,
    projectHarnessSession,
  } = await import('../../app/research_web/ui/fingpt-harness-client.mjs');

  const initCatalog = { harnesses: emptyHarnessesCatalog(), pending: new Set() };
  assert.equal(harnessesCatalogLoading(initCatalog), true, 'Unloaded emptyHarnessesCatalog is still loading');
  const errCatalog = { harnesses: emptyHarnessesCatalog(), pending: new Set(), errors: {}, errorDetails: {} };
  handleHarnessesCatalogError({ name: 'harnesses', catalog: errCatalog, error: { status: 403 }, safeLog: () => {} });
  assert.equal(harnessesCatalogLoading(errCatalog), false, 'Resolved 403 harnesses catalog is no longer loading');
  const okCatalog = { harnesses: emptyHarnessesCatalog(), pending: new Set(['harnesses']), harnessSessions: [] };
  applyHarnessesCatalog({
    catalog: okCatalog,
    state: { route: {} },
    data: { allowed: true, items: [{ id: 'codex-cli', name: 'Codex CLI', available: true, status: 'ready' }] },
    loadCatalog: () => {},
  });
  assert.equal(harnessesCatalogLoading(okCatalog), false, 'Authorized harnesses catalog is ready');

  const runningProj = projectHarnessSession({
    id: 's-running-stage',
    title: '半导体景气度追踪',
    session_family: 'external_harness',
    harness_id: 'codex-cli',
    harness_name: 'Codex CLI',
    model: 'gpt-5.4',
    mode: 'deep',
    status: 'running',
    active_turn_id: 'turn-1',
    fingpt_terminal: true,
    messages: [{ id: 'u1', role: 'user', text: '半导体景气度怎么样', turn_id: 'turn-1' }],
    turns: [{ id: 'turn-1', turn_id: 'turn-1', round_number: 1, status: 'running', question: '半导体景气度怎么样' }],
    plan: [],
    steps: [],
  });
  assert.equal(runningProj.turns[0].stage, '', 'Running turn must not hardcode 外置 Harness 执行中');

  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    return;
  }

  const env = createDomEnv();
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_init_flash=${Date.now()}`);
    const route = { page: 'fingpt', view: 'ask', sessionId: '', terminal: true, raw: '#/fingpt?view=ask' };
    const state = {
      route,
      loading: false,
      busy: false,
      streaming: false,
      draft: '',
      researchMode: 'deep',
      researchDepth: 'deep',
      sourceScope: ['datahub'],
      toolIds: [],
      methodIds: [],
      expectedFormats: null,
      detail: null,
    };
    const baseTerm = {
      engine: 'external_harness',
      sessionFamily: 'external_harness',
      ready: true,
      model: '',
      lastMode: 'deep',
      running: false,
      canStop: false,
      status: 'idle',
      duration: 0,
      skillName: '',
      messages: [],
      runError: '',
      errorReading: false,
      history: [],
      sources: [],
      steps: [],
      plan: [],
      notes: [],
      report: '',
      issues: [],
      files: [],
      tools: [],
      capabilities: [],
      toolIds: [],
      methodIds: [],
      formats: null,
      options: () => {},
      skills: async () => [],
      methods: async () => [],
      directory: async () => [],
      summarize: () => ({ question: '', answer: '', sources: [], steps: [], questions: [], suggestions: [] }),
      lookup: async () => ({ rows: [], tool_name: '', source: '', provider: '', as_of: '', retrieved_at: '', limitations: [] }),
      query: async () => ({ rows: [], tool_name: '', source: '', provider: '', as_of: '', retrieved_at: '', limitations: [] }),
      send: async () => {},
      cancel: async () => {},
      reset: async () => {},
      prefill: () => 'applied',
      setDraft: () => {},
      upload: async () => {},
      remove: () => {},
      rename: async () => {},
      trash: async () => {},
      choose: () => {},
      format: () => {},
      vote: () => {},
      save: async () => {},
      track: () => {},
      log: () => {},
      reopen: async () => {},
      queryRows: async () => [],
      refreshHistory: async () => {},
    };

    const wb = shell.createWorkbench(env.root);

    // 1. Unloaded harnesses catalog shows 加载模型…, never flashes 本地检索
    const wsLoading = fingptWorkspaceModel({
      state,
      route,
      detail: null,
      catalog: { harnesses: emptyHarnessesCatalog(), pending: new Set(['harnesses']), harnessSessions: [] },
      terminal: baseTerm,
    });
    assert.equal(wsLoading.harnessesLoading, true);
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route, contextOpen: false }),
      rail: primaryRailModel({ route }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: wsLoading,
    });
    await flush(60);
    const loadingBtn = env.root.querySelector('[data-harnesses-loading="true"]');
    assert.ok(loadingBtn, 'Loading placeholder trigger renders while harnesses catalog loads');
    assert.ok(loadingBtn.textContent.includes('加载模型…'), 'Shows 加载模型… instead of 本地检索');
    assert.equal(env.root.querySelector('select.fg-model'), null, 'Does not flash native <select> with 本地检索');

    // 2. Running deep-research session shows compact 1-line todo bar + friendly narration (no 外置 Harness 执行中 / 两级研究进度)
    const activeRoute = { page: 'fingpt', view: 'ask', sessionId: 's-running-stage', terminal: true, raw: '#/fingpt?session=s-running-stage' };
    const sampleTodoTree = [
      {
        id: 'topic-1',
        number: '1',
        title: '行情、量价与启动信号',
        done: false,
        completedCount: 0,
        totalCount: 2,
        children: [
          { id: 'c-1-1', number: '1.1', title: '核对最新价与换手率', done: false },
          { id: 'c-1-2', number: '1.2', title: '检验均线与突破位', done: false },
        ],
      },
      {
        id: 'topic-2',
        number: '2',
        title: '公司基本面与估值锚',
        done: false,
        completedCount: 0,
        totalCount: 2,
        children: [
          { id: 'c-2-1', number: '2.1', title: '拆分存量现金流', done: false },
          { id: 'c-2-2', number: '2.2', title: '交叉估算合理价格区间', done: false },
        ],
      },
    ];
    const detailRunning = { id: 's-running-stage', title: '半导体景气度追踪', status: 'running', mode: 'deep', session_family: 'external_harness', harness_id: 'codex-cli', model: 'gpt-5.4' };
    const wsRunning = fingptWorkspaceModel({
      state: { ...state, route: activeRoute },
      route: activeRoute,
      detail: detailRunning,
      catalog: okCatalog,
      terminal: {
        ...baseTerm,
        running: true,
        status: 'running',
        model: 'Codex · gpt-5.4',
        messages: runningProj.messages,
        turns: runningProj.turns,
        todoTree: sampleTodoTree,
      },
    });
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: activeRoute, contextOpen: false }),
      rail: primaryRailModel({ route: activeRoute }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: wsRunning,
    });
    await flush(60);
    const trailText = env.root.querySelector('.fg-trail-v2')?.textContent || '';
    assert.ok(!trailText.includes('外置 Harness 执行中'), 'Never exposes 外置 Harness 执行中 jargon');
    assert.ok(!trailText.includes('两级研究进度'), 'Removes 两级研究进度 jargon');
    const todoCard = env.root.querySelector('[data-todo-tree-stream="true"]');
    assert.ok(todoCard, 'Monochrome task checklist renders');
    assert.equal(todoCard.getAttribute('data-expanded'), 'true', 'Compact Level-1 task checklist renders open cleanly');
    assert.ok(todoCard.textContent.includes('任务') && todoCard.textContent.includes('0/4'));
    assert.ok(todoCard.textContent.includes('行情、量价与启动信号'));
    assert.equal(todoCard.querySelectorAll('[data-todo-topic]').length, 2);
    assert.equal(todoCard.querySelectorAll('[data-todo-subitem]').length, 0, 'Subitems stay collapsed until user clicks a topic');
    assert.equal(todoCard.querySelector('[data-todo-topic="topic-1"]')?.getAttribute('data-active'), 'true');

    // Clicking active topic reveals its subitems on demand; clicking header collapses the checklist cleanly
    todoCard.querySelector('[data-todo-topic="topic-1"] .fg-stream-todo-topic-btn').click();
    await flush(40);
    assert.equal(todoCard.querySelectorAll('[data-todo-subitem]').length, 2, 'Clicked topic expands its subitems on demand');
    todoCard.querySelector('[data-todo-stream-toggle="true"]').click();
    await flush(40);
    assert.equal(todoCard.getAttribute('data-expanded'), 'false', 'Header click collapses checklist to 1 quiet line');

    // 2b. When subagent/collab branches are present, suppress duplicate TodoTreeStreamCard in middle stream
    const parallelProj = projectHarnessSession({
      id: 's-running-stage',
      title: '半导体景气度追踪',
      session_family: 'external_harness',
      harness_id: 'codex-cli',
      harness_name: 'Codex',
      model: 'gpt-5.4',
      mode: 'deep',
      status: 'running',
      active_turn_id: 'turn-1',
      fingpt_terminal: true,
      messages: [{ id: 'u1', role: 'user', text: '半导体景气度怎么样', turn_id: 'turn-1' }],
      turns: [
        {
          id: 'turn-1',
          turn_id: 'turn-1',
          round_number: 1,
          status: 'running',
          question: '半导体景气度怎么样',
          turn_kind: 'collaboration',
          collaboration_meta: {
            enabled: true,
            dispatch_mode: 'outline_parallel',
            stage: 'branches',
            max_concurrency: 5,
            lead: { harness_id: 'codex-cli', harness_name: 'Codex' },
            branches: [
              {
                collab_branch_id: 'b1',
                harness_id: 'codex-cli',
                harness_name: 'Codex',
                task_title: '01 行情与启动信号',
                status: 'running',
                step_count: 12,
              },
            ],
          },
        },
      ],
      plan: [],
      steps: [],
    });
    const wsParallelRunning = fingptWorkspaceModel({
      state: { ...state, route: activeRoute },
      route: activeRoute,
      detail: detailRunning,
      catalog: okCatalog,
      terminal: {
        ...baseTerm,
        running: true,
        status: 'running',
        model: 'Codex · gpt-5.4',
        messages: parallelProj.messages,
        turns: parallelProj.turns,
        todoTree: sampleTodoTree,
      },
    });
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: activeRoute, contextOpen: false }),
      rail: primaryRailModel({ route: activeRoute }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: wsParallelRunning,
    });
    await flush(60);
    assert.ok(env.root.querySelector('[data-collab-timeline="true"]'), 'Subagent parallel track renders');
    assert.equal(
      env.root.querySelector('[data-todo-tree-stream="true"]'),
      null,
      'Duplicate TodoTreeStreamCard is suppressed when subagent branches track is active',
    );

    // 3. Completing the turn stops the live timer and auto-collapses ResearchTrail so the report owns the viewport
    const wsCompleted = fingptWorkspaceModel({
      state: { ...state, route: activeRoute },
      route: activeRoute,
      detail: { ...detailRunning, status: 'completed' },
      catalog: okCatalog,
      terminal: {
        ...baseTerm,
        running: false,
        status: 'completed',
        model: 'Codex · gpt-5.4',
        messages: runningProj.messages,
        turns: [{ ...runningProj.turns[0], status: 'completed' }],
        todoTree: sampleTodoTree,
      },
    });
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: activeRoute, contextOpen: false }),
      rail: primaryRailModel({ route: activeRoute }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: wsCompleted,
    });
    await flush(60);
    assert.equal(
      env.root.querySelector('.fg-trail-v2 .fg-tl-header')?.getAttribute('aria-expanded'),
      'false',
      'ResearchTrail auto-collapses once deep-research turn completes',
    );
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('Deep Research acts as upgraded Plan mode: /deep & /plan are mutually exclusive, Turn 1 auto-plans with deep default ON, and follow-ups skip re-planning', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }
  const {
    emptyHarnessesCatalog,
    applyHarnessesCatalog,
    projectHarnessSession,
  } = await import('../../app/research_web/ui/fingpt-harness-client.mjs');
  const env = createDomEnv();
  let wb;
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?v3m4_deep_upgrade=${Date.now()}`);
    const sentCalls = [];
    const okCatalog = { harnesses: emptyHarnessesCatalog(), pending: new Set(['harnesses']), harnessSessions: [] };
    applyHarnessesCatalog({
      catalog: okCatalog,
      state: { route: {} },
      data: {
        allowed: true,
        items: [{ id: 'builtin-codex', name: 'Codex', available: true, status: 'ready', default_model: 'gpt-5.4' }],
      },
      loadCatalog: () => {},
    });
    const route = { page: 'fingpt', view: 'ask', sessionId: '', terminal: true, raw: '#/fingpt?view=ask' };
    const state = {
      route,
      loading: false,
      busy: false,
      streaming: false,
      draft: '',
      researchMode: 'quick',
      researchDepth: 'quick',
      sourceScope: ['datahub'],
      toolIds: [],
      methodIds: [],
      expectedFormats: null,
      detail: null,
    };
    const baseTerm = {
      engine: 'external_harness',
      sessionFamily: 'external_harness',
      ready: true,
      running: false,
      canStop: false,
      status: 'idle',
      duration: 0,
      skillName: '',
      model: 'Codex · gpt-5.4',
      lastMode: 'quick',
      messages: [],
      turns: [],
      runError: '',
      errorReading: false,
      history: [],
      sources: [],
      steps: [],
      plan: [],
      notes: [],
      report: '',
      issues: [],
      files: [],
      tools: [],
      capabilities: [],
      toolIds: [],
      methodIds: [],
      formats: null,
      workspaceFiles: [],
      inputFiles: [],
      artifactFiles: [],
      options: () => {},
      skills: async () => [],
      methods: async () => [],
      directory: async () => [],
      summarize: () => ({ question: '', answer: '', sources: [], steps: [], questions: [], suggestions: [] }),
      lookup: async () => ({ rows: [], tool_name: '', source: '', provider: '', as_of: '', retrieved_at: '', limitations: [] }),
      query: async () => ({ rows: [], tool_name: '', source: '', provider: '', as_of: '', retrieved_at: '', limitations: [] }),
      send: async (q, opts) => {
        sentCalls.push({ q, opts });
      },
      cancel: async () => {},
      reset: async () => {},
      prefill: () => 'applied',
      setDraft: () => {},
      upload: async () => {},
      remove: () => {},
      rename: async () => {},
      trash: async () => {},
      choose: () => {},
      format: () => {},
      vote: () => {},
      save: async () => {},
      track: () => {},
      log: () => {},
      reopen: async () => {},
      queryRows: async () => [],
      refreshHistory: async () => {},
      m2: {
        listSkills: async () => [],
        listFolders: async () => [],
        searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      },
    };
    wb = shell.createWorkbench(env.root);
    const paint = (detail, terminalOverride, routeOverride = route) => {
      const ws = fingptWorkspaceModel({
        state: { ...state, route: routeOverride, detail },
        route: routeOverride,
        detail,
        catalog: okCatalog,
        terminal: { ...baseTerm, ...terminalOverride },
      });
      ws.onResearchDepthChange = (nextDepth) => {
        state.researchMode = nextDepth;
        state.researchDepth = nextDepth;
      };
      wb.paint({
        className: 'app-shell',
        topbar: topbarModel({ route: routeOverride, contextOpen: false }),
        rail: primaryRailModel({ route: routeOverride }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: ws,
      });
    };

    // 1. Fresh session: /plan and /deep are mutually exclusive in the bottom composer bar
    paint(null, {});
    await flush(60);
    const editor = env.root.querySelector('#fingpt-question');
    assert.ok(editor, 'Composer renders on fresh session');

    const typeRich = (el, text) => {
      el.textContent = text;
      el._value = text;
      el.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    };

    typeRich(editor, '/plan');
    await flush(40);
    env.root.querySelector('[data-slash-option="plan"]').click();
    await flush(40);
    assert.ok(env.root.querySelector('[data-plan-mode-chip="true"]'), '/plan shows Plan chip');
    assert.equal(env.root.querySelector('[data-deep-research-chip="true"]'), null, 'Deep chip is absent when Plan is active');

    typeRich(editor, '/deep');
    await flush(40);
    env.root.querySelector('[data-slash-option="deep"]').click();
    await flush(40);
    assert.ok(env.root.querySelector('[data-deep-research-chip="true"]'), '/deep shows 深度研究 chip');
    assert.equal(env.root.querySelector('[data-plan-mode-chip="true"]'), null, 'Enabling /deep clears Plan chip (mutually exclusive)');

    typeRich(editor, '/plan');
    await flush(40);
    env.root.querySelector('[data-slash-option="plan"]').click();
    await flush(40);
    assert.ok(env.root.querySelector('[data-plan-mode-chip="true"]'), 'Re-enabling /plan shows Plan chip');
    assert.equal(env.root.querySelector('[data-deep-research-chip="true"]'), null, 'Enabling /plan clears 深度研究 chip (mutually exclusive)');

    // Switch back to /deep and submit Turn 1 in fresh session -> automatically passes planFirst: true without fake Plan inline token
    typeRich(editor, '/deep');
    await flush(40);
    env.root.querySelector('[data-slash-option="deep"]').click();
    await flush(40);

    typeRich(editor, '深度分析宁德时代盈利周期与估值');
    await flush(40);
    env.root.querySelector('.fg-send-btn[aria-label="发送"]').click();
    await flush(60);

    assert.equal(sentCalls.length, 1);
    assert.equal(sentCalls[0].opts.deepResearch, true, 'Turn 1 sends deepResearch: true');
    assert.equal(sentCalls[0].opts.planFirst, true, 'Fresh-session Deep Research Turn 1 automatically enables planFirst: true');
    assert.equal(
      sentCalls[0].opts.inlineTokens?.some((tk) => tk.kind === 'plan') || false,
      false,
      'Auto-plan for Deep Research does not pollute user bubble with a redundant Plan inline token',
    );

    // 2. Backend returns turn_meta { plan_first: true, deep_research: true } -> Plan outline card renders with Deep Research ON by default
    const outlineMd = [
      '### 研究提纲',
      '1. 行业周期与市占率格局',
      '2. 财务质量与现金流拆解',
      '3. 估值锚与核心风险',
    ].join('\n');
    const activeRoute = { page: 'fingpt', view: 'ask', sessionId: 's-deep-auto-plan', mode: 'agent' };
    const planDetail = {
      id: 's-deep-auto-plan',
      session_id: 's-deep-auto-plan',
      title: '宁德时代盈利周期与估值',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'gpt-5.4',
      mode: 'agent',
      status: 'completed',
      fingpt_terminal: true,
      messages: [
        { id: 'u1', role: 'user', text: '深度分析宁德时代盈利周期与估值', turn_id: 'turn-1' },
        { id: 'a1', role: 'assistant', text: outlineMd, turn_id: 'turn-1' },
      ],
      turns: [
        {
          id: 'turn-1',
          turn_id: 'turn-1',
          round_number: 1,
          question: '深度分析宁德时代盈利周期与估值',
          mode: 'agent',
          deep_research: true,
          plan_first: true,
          status: 'completed',
          answer: outlineMd,
          sources: [],
        },
      ],
      plan: [],
      steps: [],
    };
    const projected = projectHarnessSession(planDetail);
    assert.equal(projected.turns[0].turnMeta?.planFirst, true, 'projectTurnMeta projects plan_first -> planFirst');
    assert.equal(projected.turns[0].turnMeta?.deepResearch, true, 'projectTurnMeta projects deep_research -> deepResearch');

    paint(planDetail, {
      messages: projected.messages,
      turns: projected.turns,
      status: 'completed',
    }, activeRoute);
    await flush(60);

    const outlineCard = env.root.querySelector('[data-plan-outline-card="true"]');
    assert.ok(outlineCard, 'Deep Research auto-plan Turn 1 renders FinGPTPlanOutlineCard automatically via turnMeta.planFirst');
    const deepSwitch = outlineCard.querySelector('input[type="checkbox"][role="switch"]');
    assert.ok(deepSwitch, 'Outline card renders Deep Research switch');
    assert.equal(deepSwitch.checked, true, 'Deep Research switch defaults ON for Deep Research auto-plan');

    // Reorder row 2 up -> order updates & Reset button appears, clicking Reset restores initial order
    const moveUpBtn = outlineCard.querySelectorAll('[data-plan-outline-move-up]')[1];
    assert.ok(moveUpBtn, 'Outline row renders reorder-up button');
    moveUpBtn.click();
    await flush(30);
    const reorderedTitles = Array.from(outlineCard.querySelectorAll('[data-plan-outline-edit]'), (el) => el.textContent);
    assert.equal(reorderedTitles[0], '财务质量与现金流拆解', 'Moving row 2 up promotes it to first chapter');
    const resetBtn = outlineCard.querySelector('[data-plan-outline-reset="true"]');
    assert.ok(resetBtn, 'Dirty outline reveals 1-click Reset button');
    resetBtn.click();
    await flush(30);
    assert.equal(
      outlineCard.querySelector('[data-plan-outline-edit]').textContent,
      '行业周期与市占率格局',
      'Reset restores original AI outline order',
    );

    // Feature #3: Duplicate outline markdown is collapsed into quiet disclosure above the card
    assert.ok(env.root.querySelector('[data-plan-raw-collapse="true"]'), 'Duplicate outline markdown collapses cleanly into disclosure');

    // Feature #2: Streamlined chapter rows omit per-chapter config drawer (only edit + remove hover icons), and /deep shows flagship blueprint controls
    assert.equal(outlineCard.querySelector('[data-plan-outline-config-trigger]'), null, 'Per-chapter slider/config trigger is removed');
    assert.equal(outlineCard.getAttribute('data-outline-origin'), 'deep');
    assert.match(outlineCard.querySelector('.fg-plan-outline-title')?.textContent || '', /深度研究/);
    assert.match(outlineCard.querySelector('.fg-plan-outline-pill')?.textContent || '', /分章并行/);
    assert.match(outlineCard.querySelector('[data-plan-outline-run="true"]')?.textContent || '', /开始研究/);

    // Feature #4: Outline template menu applies built-in institutional template & saves custom template
    outlineCard.querySelector('[data-plan-outline-templates-trigger="true"]').click();
    await flush(30);
    const tplMenu = outlineCard.querySelector('[data-plan-outline-templates-menu="true"]');
    assert.ok(tplMenu, 'Outline template popover opens from card header');
    tplMenu.querySelector('[data-plan-outline-save-template-trigger="true"]').click();
    await flush(20);
    const tplInput = tplMenu.querySelector('[data-plan-outline-save-template-input="true"]');
    tplInput.value = '我的新能源深度';
    tplInput._valueTracker?.setValue?.('');
    tplInput.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    await flush(20);
    tplMenu.querySelector('[data-plan-outline-save-template-confirm="true"]').click();
    await flush(30);
    assert.match(tplMenu.textContent || '', /我的新能源深度/, 'Saved custom template appears under 我的模板');
    tplMenu.querySelector('[data-plan-outline-template="builtin-industry-cycle"]').click();
    await flush(30);
    assert.equal(outlineCard.querySelectorAll('[data-plan-outline-row]').length, 4, 'Applying built-in template populates 4 chapters');
    outlineCard.querySelector('[data-plan-outline-reset="true"]').click();
    await flush(30);

    // Feature #1: 「再改一版」 stays disabled until outline is modified or supplement note is filled, then sends planFirst: true
    const reviseBtn = outlineCard.querySelector('[data-plan-outline-revise="true"]');
    assert.ok(reviseBtn, '再改一版 button renders beside primary CTA');
    assert.equal(reviseBtn.disabled, true, '再改一版 is disabled when outline is unchanged and supplement note is empty');
    assert.equal(reviseBtn.getAttribute('data-tooltip'), '先修改章节或在上方填写补充要求');
    const reviseNote = outlineCard.querySelector('[data-plan-outline-note="true"]');
    reviseNote.value = '请补充一章海外出货拆解';
    reviseNote._valueTracker?.setValue?.('');
    reviseNote.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    await flush(20);
    assert.equal(reviseBtn.disabled, false, '再改一版 enables once supplement note is entered');
    reviseBtn.click();
    await flush(60);
    assert.equal(sentCalls.length, 2, 'Clicking 再改一版 submits an outline revision turn');
    assert.equal(sentCalls[1].opts.planFirst, true, '再改一版 keeps planFirst: true');
    assert.equal(sentCalls[1].opts.deepResearch, true, '再改一版 preserves current deepResearch mode');

    // 3. Follow-up turn in existing session (messages.length > 0) with Deep Research ON does NOT repeat auto-plan
    const followEditor = env.root.querySelector('#fingpt-question');
    typeRich(followEditor, '顺便补充一下储能业务的毛利率变化');
    await flush(40);
    env.root.querySelector('.fg-send-btn[aria-label="发送"]').click();
    await flush(60);

    assert.equal(sentCalls.length, 3);
    assert.equal(sentCalls[2].opts.deepResearch, true, 'Follow-up turn keeps deepResearch: true');
    assert.equal(Boolean(sentCalls[2].opts.planFirst), false, 'Follow-up turn in existing session does NOT force planFirst: true');

    // 4. Relative sidebar time never renders "0 年" for 360–364 day old sessions
    const nowSec = Math.floor(Date.now() / 1000);
    paint(planDetail, {
      messages: projected.messages,
      turns: projected.turns,
      status: 'completed',
      history: [
        { id: 'h-362d', title: '一年前边缘会话', href: '#/fingpt?session=h-362d', running: false, mode: 'agent', time: nowSec - 362 * 86400 },
        { id: 'h-365d', title: '整一年会话', href: '#/fingpt?session=h-365d', running: false, mode: 'agent', time: nowSec - 365 * 86400 },
      ],
    }, activeRoute);
    await flush(60);
    const timeTexts = Array.from(env.root.querySelectorAll('.fg-history-title time'), (el) => el.textContent);
    assert.ok(timeTexts.includes('11 个月'), '362-day session renders 11 个月 instead of 0 年');
    assert.ok(timeTexts.includes('1 年'), '365-day session renders 1 年');
    assert.equal(timeTexts.includes('0 年'), false, 'Relative time must never output 0 年');
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('FinGPT UI polish: activity retry/thinking noise reduction, snapshot blank-column & -0.00% cleanup, inline-code tickers & lightweight history grouping', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }
  const env = createDomEnv();
  let wb = null;
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?ui_polish_noise=${Date.now()}`);

    // 1. Pure helper contracts: classifyActivityFailures
    const stepsMixed = [
      { seq: 1, callId: 'c1', turnId: 't1', name: 'tool_search', title: 'tool_search', status: 'failed', reason: 'probe miss' },
      { seq: 2, callId: 'c2', turnId: 't1', name: 'exec', title: 'python calc.py', status: 'failed', reason: 'SyntaxError' },
      { seq: 3, callId: 'c3', turnId: 't1', name: 'exec', title: 'python calc.py', status: 'completed' },
      { seq: 4, callId: 'c4', turnId: 't1', name: 'get_stock_quote', title: 'get_stock_quote · 300750.SZ', status: 'failed', reason: 'timeout' },
      { seq: 5, callId: 'c5', turnId: 't1', name: 'get_stock_quote', title: 'get_stock_quote · 300750.SZ', status: 'completed' },
      { seq: 6, callId: 'c6', turnId: 't1', name: 'get_stock_consensus', title: 'get_stock_consensus · 300750.SZ', status: 'failed', reason: '403 forbidden' },
    ];
    const classified = shell.classifyActivityFailures(stepsMixed);
    assert.equal(classified.terminalCount, 1, 'Only unresolved terminal failure counts as terminal failure');
    assert.equal(classified.recoveredCount, 3, 'Probe noise + retried exec/quote count as recovered failures');
    assert.equal(classified.terminalFailed.has(stepsMixed[5]), true);
    assert.equal(classified.recoveredFailed.has(stepsMixed[0]), true);
    assert.equal(classified.recoveredFailed.has(stepsMixed[1]), true);
    assert.equal(classified.recoveredFailed.has(stepsMixed[3]), true);

    // 2. Pure helper contracts: pickSnapshotColumns hides empty columns & formatSnapshotCell normalizes -0.00%
    const akRows = [
      { code: '300750.SZ', name: '', close: 268.5, pct_chg: -0.004, blank_col: null, dash_col: '--' },
      { code: '002594.SZ', name: null, close: 312.0, pct_chg: 1.85, blank_col: '  ', dash_col: '—' },
    ];
    const pickedCols = shell.pickSnapshotColumns(akRows);
    assert.equal(pickedCols.includes('name'), false, 'Completely blank name column must be hidden');
    assert.equal(pickedCols.includes('blank_col'), false, 'Completely null/whitespace column must be hidden');
    assert.equal(pickedCols.includes('dash_col'), false, 'Completely dash-only column must be hidden');
    assert.ok(pickedCols.includes('code') && pickedCols.includes('close') && pickedCols.includes('pct_chg'));

    const negZeroTiny = shell.formatSnapshotCell('pct_chg', -0.004);
    assert.equal(negZeroTiny.text, '0.00%', 'Negative tiny pct (-0.004) normalizes to neutral 0.00%');
    assert.equal(negZeroTiny.tone, undefined, 'Normalized 0.00% must NOT carry down tone');
    const negZeroExact = shell.formatSnapshotCell('change_pct', -0);
    assert.equal(negZeroExact.text, '0.00%');
    assert.equal(negZeroExact.tone, undefined);
    const negZeroStr = shell.formatSnapshotCell('pct_chg', '-0.00%');
    assert.equal(negZeroStr.text, '0.00%');
    assert.equal(negZeroStr.tone, undefined);
    const negZeroRatio = shell.formatSnapshotCell('ret_1m', -0.00003);
    assert.equal(negZeroRatio.text, '0.00%');
    assert.equal(negZeroRatio.tone, undefined);
    const realDown = shell.formatSnapshotCell('pct_chg', -0.05);
    assert.equal(realDown.text, '-0.05%');
    assert.equal(realDown.tone, 'down');

    // 3. Pure helper contracts: bundled linkifyTickersInMarkdown converts standalone inline-code tickers only
    const linked = shell.linkifyTickersInMarkdown(
      '重点跟踪 `300750.SZ`、`002594.SZ`、`TSLA.US`、`00700.HK`，忽略 `get_quote("300750.SZ")`、`API` 与 [S1]。',
    );
    assert.match(linked, /\[300750\.SZ\]\(#\/assets\?asset=300750\.SZ&view=overview\)/);
    assert.match(linked, /\[002594\.SZ\]\(#\/assets\?asset=002594\.SZ&view=overview\)/);
    assert.match(linked, /\[TSLA\.US\]\(#\/assets\?asset=TSLA\.US&view=overview\)/);
    assert.match(linked, /\[00700\.HK\]\(#\/assets\?asset=00700\.HK&view=overview\)/);
    assert.match(linked, /`get_quote\("300750\.SZ"\)`/);
    assert.match(linked, /`API`/);
    assert.doesNotMatch(linked, /\[S1\]\(#\/assets/);

    // 4. Pure helper contracts: isLightweightQuickSession
    assert.equal(
      shell.isLightweightQuickSession({ id: 'q1', title: '研究台 · market', href: '#', running: false, mode: 'quick', status: 'completed', time: 1 }),
      true,
    );
    assert.equal(
      shell.isLightweightQuickSession({ id: 'q2', title: '临时问答', href: '#', running: false, mode: 'quick', status: 'idle', turnCount: 0, time: 1 }),
      true,
    );
    assert.equal(
      shell.isLightweightQuickSession({ id: 'q3', title: '新研究', href: '#', running: false, mode: 'quick', status: 'completed', turnCount: 1, time: 1 }),
      true,
    );
    assert.equal(
      shell.isLightweightQuickSession({ id: 'r1', title: '宁德时代三季报深度研究', href: '#', running: false, mode: 'deep', deepResearch: true, status: 'completed', turnCount: 1, time: 1 }),
      false,
    );
    assert.equal(
      shell.isLightweightQuickSession({ id: 'r2', title: '研究台 · market', href: '#', running: false, mode: 'quick', status: 'completed', turnCount: 3, time: 1 }),
      false,
      'Multi-turn conversation must remain in main history list even if seeded from workbench',
    );
    assert.equal(
      shell.isLightweightQuickSession({ id: 'r3', title: '研究台 · market', href: '#', running: false, mode: 'quick', status: 'completed', pinned: true, time: 1 }),
      false,
      'Pinned session must remain in pinned section',
    );

    // 5. Mounted UI verification: Activity tab (recovered retries + collapsed thinking), Source detail table, and History sidebar quick-stubs collapse
    const nowSec = Math.floor(Date.now() / 1000);
    const detail = {
      id: 's-ui-polish-1',
      title: '宁德时代深度复盘',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex',
      model: 'gpt-5.4',
      mode: 'deep',
      deep_research: true,
      status: 'completed',
      fingpt_terminal: true,
      sources: [
        {
          id: 'S1',
          title: 'get_stock_quote（300750.SZ）',
          provider: 'akshare',
          sourceKind: 'datahub',
          datasetId: 'ds-ak-blank-name',
          excerpt: '返回 2 条 DataHub 记录 · 字段: code, name, close, pct_chg',
        },
      ],
      turns: [
        {
          id: 't-polish-1',
          turn_id: 't-polish-1',
          round_number: 1,
          question: '分析 `300750.SZ` 估值',
          mode: 'deep',
          status: 'completed',
          answer: '核心标的 `300750.SZ` 与 `TSLA.US` 对比见 [S1]。',
          sources: [],
        },
      ],
      messages: [
        { id: 'u-p1', role: 'user', text: '分析 `300750.SZ` 估值', turn_id: 't-polish-1' },
        { id: 'a-p1', role: 'assistant', text: '核心标的 `300750.SZ` 与 `TSLA.US` 对比见 [S1]。', turn_id: 't-polish-1' },
      ],
      plan: [],
      steps: [
        { id: 'th-1', turn_id: 't-polish-1', kind: 'thinking', title: 'Let me inspect the revenue breakdown first...', detail: 'Detailed English chain of thought 1', status: 'completed' },
        { id: 'th-2', turn_id: 't-polish-1', kind: 'thinking', title: 'Now cross-checking gross margin trend...', detail: 'Detailed English chain of thought 2', status: 'completed' },
        { id: 'r-1', turn_id: 't-polish-1', kind: 'command', tool_name: 'exec', title: 'python fetch.py', status: 'failed', reason: 'retry timeout' },
        { id: 'r-2', turn_id: 't-polish-1', kind: 'command', tool_name: 'exec', title: 'python fetch.py', status: 'failed', reason: 'retry timeout' },
        { id: 'r-3', turn_id: 't-polish-1', kind: 'command', tool_name: 'exec', title: 'python fetch.py', status: 'completed' },
        { id: 'd-1', turn_id: 't-polish-1', kind: 'tool_call', tool_name: 'get_stock_quote', title: 'get_stock_quote · 300750.SZ', status: 'completed' },
      ],
    };

    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'gpt-5.4', label: 'GPT-5.4', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.4' },
      },
      harnessSessions: [
        { id: 's-ui-polish-1', title: '宁德时代深度复盘', harness_id: 'builtin-codex', harness_name: 'Codex', model: 'gpt-5.4', mode: 'deep', deep_research: true, status: 'completed', turn_count: 2, updated_at: nowSec - 60 },
        { id: 's-stub-market', title: '研究台 · market', harness_id: 'builtin-codex', harness_name: 'Codex', model: 'gpt-5.4', mode: 'quick', deep_research: false, status: 'completed', turn_count: 1, updated_at: nowSec - 120 },
        { id: 's-stub-empty', title: '新研究会话', harness_id: 'builtin-codex', harness_name: 'Codex', model: 'gpt-5.4', mode: 'quick', deep_research: false, status: 'idle', turn_count: 0, updated_at: nowSec - 180 },
      ],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-ui-polish-1', sessionFamily: 'external_harness' };
    const state = {
      route,
      detail,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'deep',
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
    term.queryRows = async () => akRows;
    term.m2 = {
      previewFile: async () => ({ path: '', name: '', kind: 'text', mimeType: 'text/plain', previewUrl: '', downloadUrl: '', text: '' }),
      listFiles: async () => [],
      uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
      deleteInputFile: async () => ({ removed: '', inputFiles: [] }),
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: [] }),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: '', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
    };

    wb = shell.createWorkbench(env.root);
    const ws = fingptWorkspaceModel({
      route,
      state,
      detail,
      catalog,
      terminal: term,
      session: null,
      isStandalone: true,
    });
    wb.paint({
      className: 'app-shell context-open',
      rail: primaryRailModel({ route }),
      topbar: topbarModel({ route, contextOpen: true }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: ws,
    });
    await flush(80);

    // Verify 4: History sidebar collapses lightweight/system-seeded sessions behind quiet toggle
    const quickToggle = env.root.querySelector('[data-quick-sessions-toggle="true"]');
    assert.ok(quickToggle, 'Quiet 快速查询 toggle renders at bottom of history sidebar');
    assert.match(quickToggle.textContent || '', /快速查询\s*2/);
    assert.equal(quickToggle.getAttribute('aria-expanded'), 'false');
    assert.equal(env.root.querySelector('[data-quick-sessions-list="true"]'), null, 'Quick stubs are collapsed by default');
    const mainHistoryText = env.root.querySelector('.fg-history-list')?.textContent || '';
    assert.match(mainHistoryText, /宁德时代深度复盘/, 'Real deep research study stays in main history list');
    assert.doesNotMatch(mainHistoryText, /研究台 · market/, 'System-seeded stub stays hidden until toggle is expanded');
    quickToggle.click();
    await flush(40);
    assert.equal(quickToggle.getAttribute('aria-expanded'), 'true');
    const quickList = env.root.querySelector('[data-quick-sessions-list="true"]');
    assert.ok(quickList, 'Clicking toggle expands quick stubs list');
    assert.match(quickList.textContent || '', /研究台 · market/);
    assert.match(quickList.textContent || '', /新研究会话/);

    // Verify 3: Inline-code tickers in assistant markdown rendered as asset links
    const assetLinks = Array.from(env.root.querySelectorAll('.fg-body a'))
      .filter((el) => String(el.getAttribute('href') || '').startsWith('#/assets?asset='))
      .map((el) => el.textContent);
    assert.ok(assetLinks.includes('300750.SZ'), 'Inline-code `300750.SZ` renders as clickable asset link');
    assert.ok(assetLinks.includes('TSLA.US'), 'Inline-code `TSLA.US` renders as clickable asset link');

    // Verify 2: Right-panel source detail table hides blank `名称` column & normalizes -0.00%
    const srcOpenBtn = env.root.querySelector('[data-source-open="1"]');
    assert.ok(srcOpenBtn, 'Source S1 row renders');
    srcOpenBtn.click();
    await flush(80);
    const detailTable = env.root.querySelector('[data-source-detail-view="true"] table.fg-mini-table');
    assert.ok(detailTable, 'Source detail table renders');
    const headerTexts = Array.from(detailTable.querySelectorAll('thead th'), (th) => (th.textContent || '').trim());
    assert.equal(headerTexts.includes('名称'), false, 'Completely blank 名称 column is hidden in source detail table');
    assert.ok(headerTexts.includes('代码') && headerTexts.includes('收盘') && headerTexts.includes('涨跌幅'));
    const zeroCell = Array.from(detailTable.querySelectorAll('tbody td')).find((td) => (td.textContent || '').trim() === '0.00%');
    assert.ok(zeroCell, '-0.004 pct_chg renders as neutral 0.00%');
    assert.equal(zeroCell.getAttribute('data-tone'), null, '0.00% cell carries no green down-tone');
    assert.doesNotMatch(detailTable.textContent || '', /-0\.00%/, 'No -0.00% text appears in snapshot table');

    // Verify 2b: CitationHoverCard mini-table also hides blank `名称` column & normalizes -0.00%
    const citeLink = Array.from(env.root.querySelectorAll('.fg-body a')).find((a) => a.getAttribute('href') === '#fg-source-1');
    assert.ok(citeLink, 'Citation [1] link renders in assistant body');
    citeLink.dispatchEvent(new env.DomEvent('mouseover', { bubbles: true }));
    await flush(220);
    const hoverCard = globalThis.document.body.querySelector('[data-citation-hover-card="S1"]');
    assert.ok(hoverCard, 'CitationHoverCard opens on citation hover');
    const snapBtn = hoverCard.querySelector('[data-citation-snapshot-btn="true"]');
    assert.ok(snapBtn, 'CitationHoverCard snapshot button renders');
    snapBtn.click();
    await flush(60);
    const hoverTable = hoverCard.querySelector('table.fg-citation-hover-table');
    assert.ok(hoverTable, 'CitationHoverCard renders formatted snapshot mini-table');
    const hoverHeaders = Array.from(hoverTable.querySelectorAll('thead th'), (th) => (th.textContent || '').trim());
    assert.equal(hoverHeaders.includes('名称'), false, 'Completely blank 名称 column is hidden in CitationHoverCard mini-table');
    assert.ok(hoverHeaders.includes('代码') && hoverHeaders.includes('收盘') && hoverHeaders.includes('涨跌幅'));
    const hoverZeroCell = Array.from(hoverTable.querySelectorAll('tbody td')).find((td) => (td.textContent || '').trim() === '0.00%');
    assert.ok(hoverZeroCell, 'CitationHoverCard normalizes -0.004 to neutral 0.00%');
    assert.equal(hoverZeroCell.getAttribute('data-tone'), null, 'CitationHoverCard 0.00% cell has no down-tone');
    assert.doesNotMatch(hoverTable.textContent || '', /-0\.00%/, 'No -0.00% text appears in CitationHoverCard mini-table');

    // Verify 1: Activity tab suppresses false terminal failure badge & collapses thinking traces by default
    const actTab = env.root.querySelector('[data-panel-tab="activity"]');
    assert.ok(actTab, 'Activity tab button renders');
    actTab.click();
    await flush(60);
    const actPanel = env.root.querySelector('[data-panel-view="activity"]');
    assert.ok(actPanel, 'Activity panel renders');
    assert.equal(actPanel.querySelector('[data-activity-terminal-failures]'), null, 'No red terminal failure badge when all failures were recovered retries');
    const retryToggle = actPanel.querySelector('[data-activity-retry-toggle="true"]');
    assert.ok(retryToggle, 'Quiet retry toggle renders for recovered retries');
    assert.match(retryToggle.textContent || '', /显示 2 次重试/);
    assert.equal(actPanel.querySelectorAll('[data-retry-failure="true"]').length, 0, 'Recovered retry rows hidden by default');
    retryToggle.click();
    await flush(40);
    assert.equal(actPanel.querySelectorAll('[data-retry-failure="true"]').length, 2, 'Clicking retry toggle reveals recovered retries');
    assert.match(actPanel.textContent || '', /已重试/);

    const thinkingToggle = actPanel.querySelector('[data-thinking-toggle="true"]');
    assert.ok(thinkingToggle, 'Quiet thinking collapse toggle renders');
    assert.match(thinkingToggle.textContent || '', /展开 2 条思考记录/);
    assert.equal(thinkingToggle.getAttribute('aria-expanded'), 'false');
    assert.equal(actPanel.querySelector('[data-thinking-list="true"]'), null, 'Raw thinking traces are collapsed by default');
    thinkingToggle.click();
    await flush(40);
    assert.equal(thinkingToggle.getAttribute('aria-expanded'), 'true');
    const thinkingList = actPanel.querySelector('[data-thinking-list="true"]');
    assert.ok(thinkingList, 'Clicking thinking toggle expands thinking traces');
    assert.match(thinkingList.textContent || '', /Let me inspect the revenue breakdown/);

    // Verify 1b: Dynamic mid-stream recovery never traps user in failure-only filter when terminalFailedCount drops to 0
    const detailWithTerminal = {
      ...detail,
      steps: [
        ...detail.steps,
        { id: 'c-fail', turn_id: 't-polish-1', kind: 'tool_call', tool_name: 'get_stock_consensus', title: 'get_stock_consensus · 300750.SZ', status: 'failed', reason: 'upstream error' },
      ],
    };
    const repaintWithDetail = (nextDetail) => {
      const nextState = { ...state, detail: nextDetail };
      const nextTerm = terminalModel({
        api: {},
        controller: { state: nextState, setDraft() {}, cancel: async () => {}, setModel() {} },
        catalog,
        safeLog() {},
        answerFeedback: new Map(),
        openReferences: () => {},
      });
      nextTerm.skills = async () => [];
      nextTerm.methods = async () => [];
      nextTerm.queryRows = async () => akRows;
      nextTerm.m2 = term.m2;
      wb.paint({
        className: 'app-shell context-open',
        rail: primaryRailModel({ route }),
        topbar: topbarModel({ route, contextOpen: true }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: fingptWorkspaceModel({
          route,
          state: nextState,
          detail: nextDetail,
          catalog,
          terminal: nextTerm,
          session: null,
          isStandalone: true,
        }),
      });
    };
    repaintWithDetail(detailWithTerminal);
    await flush(60);
    const termFailBtn = actPanel.querySelector('[data-activity-terminal-failures="1"]');
    assert.ok(termFailBtn, 'Terminal failure filter renders when unresolved failure exists');
    termFailBtn.click();
    await flush(40);
    assert.equal(termFailBtn.getAttribute('aria-pressed'), 'true');
    // Now simulate mid-stream retry succeeding for get_stock_consensus -> terminalFailedCount drops from 1 to 0
    repaintWithDetail({
      ...detailWithTerminal,
      steps: [
        ...detailWithTerminal.steps,
        { id: 'c-ok', turn_id: 't-polish-1', kind: 'tool_call', tool_name: 'get_stock_consensus', title: 'get_stock_consensus · 300750.SZ', status: 'completed' },
      ],
    });
    await flush(60);
    assert.equal(actPanel.querySelector('[data-activity-terminal-failures]'), null, 'Terminal failure badge disappears once retry succeeds');
    assert.doesNotMatch(actPanel.textContent || '', /该轮无未解决失败步骤/, 'User is never trapped in empty failure-only view after mid-stream recovery');
    assert.match(actPanel.textContent || '', /一致预期与盈利预测/, 'Recovered action step renders normally in main activity stream');
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('FinGPT Terminal & Research Panel are isolated from app.mjs legacy DOM listeners and suppress placeholder during IME composition', () => {
  const appSrc = fs.readFileSync(path.join(ROOT, 'app/research_web/ui/app.mjs'), 'utf8');
  const termSrc = fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/FinGPTTerminal.tsx'), 'utf8');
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
  const composerSrc = fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/FinGPTRichComposer.tsx'), 'utf8');
  const cssSrc = fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/styles/fingpt-terminal.css'), 'utf8');

  assert.match(termSrc, /className="fg-terminal"\s+data-rwb-react-fingpt-terminal="true"/, 'FinGPTTerminal root must declare React ownership');
  assert.doesNotMatch(termSrc, /className="fg-compose"[^>]*data-dropzone/, 'FinGPTTerminal composer must not emit legacy data-dropzone');
  assert.doesNotMatch(termSrc, /className="fg-compose"[^>]*data-paste-support/, 'FinGPTTerminal composer must not emit legacy data-paste-support');
  assert.match(panelSrc, /className="fg-desk-content fg-m2-panel"[^>]*data-rwb-react-fingpt-terminal="true"/, 'FinGPTResearchPanel root must declare React ownership');
  assert.match(panelSrc, /data-drill-tree-splitter="true"/, 'FinGPTResearchPanel file reader must render resizable side file tree splitter');
  assert.match(panelSrc, /onQuoteLines=\{onQuoteFromFile\}/, 'FinGPTResearchPanel must wire file line quoting into FinGPTCodeViewer');
  assert.match(panelSrc, /data-drill-selection-quote="true"/, 'FinGPTResearchPanel must support Markdown text selection quoting');
  assert.match(appSrc, /const REACT_WORKSPACE_SELECTOR = '\[data-rwb-react-fingpt-terminal\]/, 'app.mjs REACT_WORKSPACE_SELECTOR must isolate FinGPT Terminal');
  assert.match(appSrc, /const REACT_SHELL_PASSTHROUGH_SELECTOR = '[^']*\[data-toggle-context\]/, 'app.mjs must keep narrow shell passthrough for [data-toggle-context]');
  assert.match(appSrc, /root\.addEventListener\('dragover',\s*\(event\)\s*=>\s*\{\s*if \(inReactPhase3OwnedDom\(event\.target\)\) return;/s);
  assert.match(appSrc, /root\.addEventListener\('drop',\s*\(event\)\s*=>\s*\{\s*if \(event\.defaultPrevented \|\| inReactPhase3OwnedDom\(event\.target\)\) return;/s);
  assert.match(appSrc, /root\.addEventListener\('paste',\s*\(event\)\s*=>\s*\{\s*if \(event\.defaultPrevented \|\| inReactPhase3OwnedDom\(event\.target\)\) return;/s);
  assert.match(appSrc, /root\.addEventListener\('pointerdown',\s*event\s*=>\s*\{\s*if \(inReactPhase3OwnedDom\(event\.target\)\) return;/s);
  assert.match(composerSrc, /data-composing/, 'FinGPTRichComposer must toggle data-composing during IME composition');
  assert.match(cssSrc, /\.fg-rich-editor\[data-empty='true'\]:not\(\[data-composing='true'\]\)::before/, 'CSS placeholder must hide while IME is composing');
});

test('User bubbles render T3-Code paired quote cards with context highlight and projectHarnessSession preserves quote fields', async (t) => {
  const { projectHarnessSession } = await import('../../app/research_web/ui/fingpt-harness-client.mjs');
  const projected = projectHarnessSession({
    id: 's-quote-bubble',
    title: '引用气泡投影测试',
    status: 'completed',
    messages: [
      { id: 'u1', turn_id: 't1', role: 'user', text: '测试' },
      { id: 'a1', turn_id: 't1', role: 'assistant', text: '1 2 3 4 5' },
      {
        id: 'u2',
        turn_id: 't2',
        role: 'user',
        text: '1. 测试，回答1\n2. 测试，回答2',
        inline_tokens: [
          { kind: 'quote', id: 'q1', text: '1', suffix: ' 2 3 4 5...', note: '测试，回答1', turn_id: 't1', heading: '结论' },
          { kind: 'text', text: ' ' },
          { kind: 'quote', id: 'q2', text: '2', prefix: '...1 ', suffix: ' 3 4 5...', note: '测试，回答2', turn_id: 't1' },
        ],
      },
    ],
    turns: [],
    steps: [],
    sources: [],
  });
  const u2 = projected.messages.find((m) => m.id === 'u2');
  assert.ok(u2 && Array.isArray(u2.inlineTokens), 'projectHarnessSessionDetail preserves inlineTokens on user turn');
  const quoteToks = u2.inlineTokens.filter((tok) => tok.kind === 'quote');
  assert.equal(quoteToks.length, 2, 'projectHarnessSessionDetail keeps quote tokens');
  assert.equal(quoteToks[0].note, '测试，回答1');
  assert.equal(quoteToks[0].suffix, ' 2 3 4 5...');
  assert.equal(quoteToks[0].turn_id, 't1');
  assert.equal(quoteToks[0].heading, '结论');
  assert.equal(quoteToks[1].prefix, '...1 ');
  assert.equal(quoteToks[1].note, '测试，回答2');

  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  let wb = null;
  try {
    const { createWorkbench } = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?quote-bubble=${Date.now()}`);
    wb = createWorkbench(env.root);
    const route = { page: 'fingpt', sessionId: 's-quote-bubble', terminal: true };
    const detail = {
      ...projected,
      id: 's-quote-bubble',
      title: '引用气泡投影测试',
      session_family: 'external_harness',
      fingpt_terminal: true,
      status: 'completed',
      turns: [],
      steps: [],
      sources: [],
    };
    const state = {
      detail,
      draft: '',
      busy: false,
      loading: false,
      route,
      toolIds: [],
      methodIds: [],
      sourceScope: ['all'],
      attachments: [],
      tabbitTabs: [],
    };
    const catalog = { runtime: { connected: true, model: 'gpt-5.4' }, models: [], sessions: [], capabilities: [], tools: [], harnesses: { allowed: true, access_allowed: true, items: [] }, harnessSessions: [] };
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
    term.messages = projected.messages;
    wb.paint({
      className: 'app-shell',
      rail: primaryRailModel({ route }),
      topbar: topbarModel({ route, contextOpen: false }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ route, state, detail, catalog, terminal: term, session: null, isStandalone: true }),
    });
    await flush(60);
    const cards = env.root.querySelectorAll('[data-user-quote-card="true"]');
    const marks = env.root.querySelectorAll('.fg-user-quote-mark');
    const notes = env.root.querySelectorAll('[data-user-quote-note="true"]');
    assert.equal(cards.length, 2, 'renders 2 rounded inner quote cards in user bubble');
    assert.equal(marks.length, 2, 'highlights quoted fragment with <mark> when surrounding context exists');
    assert.equal(notes.length, 2, 'renders paired comment directly beneath each quote card');
    assert.equal((notes[0].textContent || '').trim(), '测试，回答1');
    assert.equal((notes[1].textContent || '').trim(), '测试，回答2');
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('Plan outline parser handles 待确认 status tag on H1 title, pre-check ignore blocks before numbered chapters, and nested bullets under sub-numbered details', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const { parsePlanOutline, extractPlanMarkdownLead } = await import(
    `${pathToFileURL(SHELL_DIST_ENTRY).href}?plan-pending-tag=${Date.now()}`
  );

  const realWorldOutline = [
    '# 中际旭创（300308.SZ）研究提纲｜待确认',
    '',
    '**核查状态（截至 2026-12-29）**  ',
    '已通过 DataHub 确认标的为 **中际旭创（300308.SZ，深交所）**。',
    '',
    '## 1. 公司画像、业绩拆解与盈利质量',
    '',
    '1.1 业务与产品结构：高速光模块 400G/800G/1.6T 占比演变',
    '1.2 历史增长与周期：季度营收与毛利率波动复盘',
    '**拟用数据与口径**：',
    '- DataHub 财务报表与券商一致预期',
    '',
    '## 2. AI 算力需求、客户资本开支与行业景气',
    '2.1 北美云厂商 CapEx 节奏与光模块配比',
    '',
    '## 3. 技术路线、竞争格局与产业链壁垒',
    '3.1 硅光、LPO 与 CPO 演进路径对比',
    '',
    '## 4. 财务预测、估值区间与情景分析',
    '4.1 核心盈利驱动拆解',
    '4.2 情景假设：  ',
    '- 悲观情景：AI 资本开支放缓、价格竞争加剧',
    '- 基准情景：行业按公开指引稳健放量',
    '- 乐观情景：1.6T 及高速产品提前放量超预期',
    '4.3 历史估值分位与可比公司对标',
    '',
    '## 5. 风险、治理与跟踪框架',
    '5.1 客户集中度、关税与供应链风险',
    '',
    '## 关键待确认问题',
    '1. **研究用途**：偏重深度投资报告还是快速跟踪纪要？',
    '2. **时间范围**：重点覆盖 2025-2027 年预测还是近 5 年复盘？',
    '3. **财务基准**：是否统一采用归母净利润与扣非净利润双口径？',
    '4. **估值偏好**：优先使用 PE 还是 EV/EBITDA 作为主估值锚？',
    '5. **重点专题**：是否需要单列 1.6T 硅光与 CPO 专题拆解？',
  ].join('\n');

  const parsed = parsePlanOutline(realWorldOutline);
  assert.deepEqual(
    parsed.items.map((item) => item.text),
    [
      '公司画像、业绩拆解与盈利质量',
      'AI 算力需求、客户资本开支与行业景气',
      '技术路线、竞争格局与产业链壁垒',
      '财务预测、估值区间与情景分析',
      '风险、治理与跟踪框架',
    ],
    'Must extract exact 5 top-level chapters without flipping into questions or leaking nested scenario bullets',
  );
  assert.equal(parsed.items.length, 5);
  assert.deepEqual(
    parsed.items[0].subtasks?.map((s) => s.text),
    [
      '业务与产品结构：高速光模块 400G/800G/1.6T 占比演变',
      '历史增长与周期：季度营收与毛利率波动复盘',
    ],
    'Chapter 1 captures 1.1 and 1.2 subtasks cleanly',
  );
  assert.deepEqual(
    parsed.items[3].subtasks?.map((s) => s.text),
    ['核心盈利驱动拆解', '情景假设', '历史估值分位与可比公司对标'],
    'Chapter 4 captures 4.1/4.2/4.3 subtasks without leaking nested scenario bullets',
  );
  assert.equal(
    parsed.items.some((item) => /悲观情景|基准情景|乐观情景|DataHub/.test(item.text)),
    false,
    'Sub-bullets under 4.2 or ignore block must never leak into outline chapters',
  );
  assert.equal(
    parsed.items.some((item) =>
      (item.subtasks || []).some((sub) => /悲观情景|基准情景|乐观情景|DataHub/.test(sub.text)),
    ),
    false,
    'Sub-bullets under 4.2 or ignore block must never leak into subtasks either',
  );
  assert.equal(parsed.questions.length, 5, 'Must extract all 5 confirmation questions under ## 关键待确认问题');
  assert.match(parsed.questions[0], /研究用途/);
  assert.match(parsed.questions[4], /重点专题/);

  const leadSplit = extractPlanMarkdownLead(realWorldOutline);
  assert.equal(leadSplit.hasCollapsedBody, true, 'Must collapse duplicate outline body below lead');
  assert.match(leadSplit.lead, /中际旭创（300308\.SZ）研究提纲｜待确认/, 'Lead keeps document title');
  assert.match(leadSplit.lead, /核查状态（截至 2026-12-29）/, 'Lead keeps pre-check status paragraph');
  assert.doesNotMatch(leadSplit.lead, /公司画像、业绩拆解与盈利质量/, 'Lead must stop before chapter 1');

  // Also verify explicit ignore heading (`## 轻量核查`) directly before numbered chapters (`## 1. ...`)
  const precheckIgnoreOutline = [
    '# 宁德时代研究大纲（待确认）',
    '',
    '## 轻量核查',
    '- 已确认标的 300750.SZ',
    '',
    '## 1. 动力与储能出货及份额',
    '- **1.1 全球装机量与海外市占率**：追踪 Europe / US 渗透率',
    '- 1.2 储能大电芯出货节奏',
    '## 2. 单位盈利与碳酸锂周期韧性',
    '- **2.1 单 Wh 净利拆解**：复盘原材料波动传导',
    '',
    '### 需要你确认',
    '1. 是否包含钠电池与固态电池专项测算？',
    '2. 是否保留上述可比公司池？',
  ].join('\n');
  const parsed2 = parsePlanOutline(precheckIgnoreOutline);
  assert.deepEqual(
    parsed2.items.map((item) => item.text),
    ['动力与储能出货及份额', '单位盈利与碳酸锂周期韧性'],
    'Numbered chapter headings must resume outline extraction after a pre-check ignore block and ignore bulleted 1.1/2.1 sub-items',
  );
  assert.deepEqual(
    parsed2.items[0].subtasks?.map((s) => s.text),
    ['全球装机量与海外市占率：追踪 Europe / US 渗透率', '储能大电芯出货节奏'],
    'Bulleted 1.1 / 1.2 lines attach as subtasks under Chapter 1',
  );
  assert.deepEqual(
    parsed2.items[1].subtasks?.map((s) => s.text),
    ['单 Wh 净利拆解：复盘原材料波动传导'],
    'Bulleted 2.1 line attaches as subtask under Chapter 2',
  );
  assert.equal(parsed2.questions.length, 2, 'Must detect 需要你确认 heading and extract questions');

  // Verify AlphaEngine 2-level collapsible subtasks in /deep vs pure 1-level /plan
  const treeEnv = createDomEnv();
  let treeWb = null;
  try {
    const { createWorkbench } = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?deep-tree-card=${Date.now()}`);
    treeWb = createWorkbench(treeEnv.root);
    const sentOutlineCalls = [];
    const mountOutlineCard = async (isDeep) => {
      const route = { page: 'fingpt', sessionId: isDeep ? 's-deep-tree' : 's-plan-flat', terminal: true };
      const detail = {
        id: route.sessionId,
        title: '研究提纲测试',
        session_family: 'external_harness',
        fingpt_terminal: true,
        deep_research: isDeep,
        status: 'completed',
        turns: [],
        steps: [],
        sources: [],
      };
      const state = {
        detail,
        draft: '',
        busy: false,
        loading: false,
        route,
        toolIds: [],
        methodIds: [],
        sourceScope: ['all'],
        attachments: [],
        tabbitTabs: [],
      };
      const catalog = {
        runtime: { connected: true, model: 'gpt-5.4' },
        models: [],
        sessions: [],
        capabilities: [],
        tools: [],
        harnesses: { allowed: true, access_allowed: true, items: [] },
        harnessSessions: [],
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
      term.send = async (q, opts) => {
        sentOutlineCalls.push({ q, opts });
      };
      term.messages = [
        { id: `u-${isDeep ? 'd' : 'p'}`, role: 'user', text: '研究宁德时代' },
        {
          id: `a-${isDeep ? 'd' : 'p'}`,
          role: 'assistant',
          text: precheckIgnoreOutline,
          turn: {
            turnId: `t-${isDeep ? 'd' : 'p'}`,
            status: 'completed',
            steps: [],
            plan: [],
            sources: [],
            suggestions: [],
            turnMeta: {
              turnId: `t-${isDeep ? 'd' : 'p'}`,
              status: 'completed',
              deepResearch: isDeep,
              planFirst: true,
            },
          },
        },
      ];
      treeWb.paint({
        className: 'app-shell',
        rail: primaryRailModel({ route }),
        topbar: topbarModel({ route, contextOpen: false }),
        page: '',
        context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
        fingpt: fingptWorkspaceModel({ route, state, detail, catalog, terminal: term, session: null, isStandalone: true }),
      });
      await flush(60);
    };

    // 1. /plan stays pure 1-level (NO subtask toggle or tree)
    await mountOutlineCard(false);
    const planCard = treeEnv.root.querySelector('[data-plan-outline-card="true"]');
    assert.ok(planCard && planCard.getAttribute('data-outline-origin') === 'plan');
    assert.equal(planCard.querySelector('[data-plan-outline-subtasks-toggle]'), null, '/plan card must stay 1-level with NO subtask toggle');
    planCard.querySelector('[data-plan-outline-run="true"]').click();
    await flush(40);
    assert.equal(sentOutlineCalls.length, 1);
    assert.equal(sentOutlineCalls[0].opts.confirmedOutline?.chapterSpecs, undefined, '/plan confirm stays 1-level without subtask specs');

    // 2. /deep shows collapsed subtask count + chevron, expands on click, supports toggle/edit/add/remove & forwards chapterSpecs[].subtasks
    await mountOutlineCard(true);
    const deepCard = treeEnv.root.querySelector('[data-plan-outline-card="true"]');
    assert.ok(deepCard && deepCard.getAttribute('data-outline-origin') === 'deep');
    const toggle1 = deepCard.querySelector('[data-plan-outline-subtasks-toggle="plan-item-1"]');
    assert.ok(toggle1, '/deep chapter with subtasks shows compact count + chevron toggle');
    assert.equal(toggle1.getAttribute('aria-expanded'), 'false', 'Subtasks start collapsed by default');
    assert.match(toggle1.textContent || '', /2 项/);
    assert.equal(deepCard.querySelector('[data-plan-outline-subtasks="plan-item-1"]'), null, 'Subtask tree hidden while collapsed');

    toggle1.click();
    await flush(30);
    const subTree = deepCard.querySelector('[data-plan-outline-subtasks="plan-item-1"]');
    assert.ok(subTree, 'Clicking toggle expands indented 2-level subtask tree');
    assert.equal(subTree.querySelectorAll('[data-plan-subtask-row]').length, 2);

    // Inline edit subtask 1.1
    subTree.querySelector('[data-plan-subtask-edit="plan-sub-1-1"]').click();
    await flush(20);
    const subEditInput = subTree.querySelector('[data-plan-subtask-input="plan-sub-1-1"]');
    assert.ok(subEditInput, 'Clicking subtask switches into sleek inline input');
    subEditInput.value = '全球装机量与欧洲市占率复盘';
    subEditInput._valueTracker?.setValue?.('');
    subEditInput.dispatchEvent(new treeEnv.DomEvent('input', { bubbles: true }));
    subEditInput.dispatchEvent(new treeEnv.DomEvent('keydown', { bubbles: true, cancelable: true, key: 'Enter' }));
    await flush(20);

    // Uncheck subtask 1.2
    const subCheck2 = subTree.querySelector('[data-plan-subtask-check="plan-sub-1-2"]');
    subCheck2.click();
    await flush(20);

    // Add subtask 1.3 via + 添加子任务
    subTree.querySelector('[data-plan-subtask-add-trigger="plan-item-1"]').click();
    await flush(20);
    const subAddInput = subTree.querySelector('[data-plan-subtask-add-input="plan-item-1"]');
    subAddInput.value = '北美储能订单放量节奏';
    subAddInput._valueTracker?.setValue?.('');
    subAddInput.dispatchEvent(new treeEnv.DomEvent('input', { bubbles: true }));
    subTree.querySelector('[data-plan-subtask-add-confirm="plan-item-1"]').click();
    await flush(20);

    // Confirm run -> sends checked subtasks on chapterSpecs
    deepCard.querySelector('[data-plan-outline-run="true"]').click();
    await flush(40);
    assert.equal(sentOutlineCalls.length, 2);
    assert.deepEqual(sentOutlineCalls[1].opts.confirmedOutline?.chapterSpecs, [
      {
        title: '动力与储能出货及份额',
        subtasks: ['全球装机量与欧洲市占率复盘', '北美储能订单放量节奏'],
      },
      {
        title: '单位盈利与碳酸锂周期韧性',
        subtasks: ['单 Wh 净利拆解：复盘原材料波动传导'],
      },
    ]);
  } finally {
    try { treeWb?.dispose?.(); } catch { /* ignore */ }
    treeEnv.restore();
  }

  // Also verify compact collapsible confirmed-outline user bubble in FinGPTMessageFeed
  const env = createDomEnv();
  let wb = null;
  try {
    const { createWorkbench } = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?confirmed-bubble=${Date.now()}`);
    wb = createWorkbench(env.root);
    const route = { page: 'fingpt', sessionId: 's-confirmed-outline', terminal: true };
    const detail = {
      id: 's-confirmed-outline',
      title: '分析中际旭创',
      session_family: 'external_harness',
      fingpt_terminal: true,
      status: 'completed',
      turns: [],
      steps: [],
      sources: [],
    };
    const state = {
      detail,
      draft: '',
      busy: false,
      loading: false,
      route,
      toolIds: [],
      methodIds: [],
      sourceScope: ['all'],
      attachments: [],
      tabbitTabs: [],
    };
    const catalog = { runtime: { connected: true, model: 'gpt-5.4' }, models: [], sessions: [], capabilities: [], tools: [], harnesses: { allowed: true, access_allowed: true, items: [] }, harnessSessions: [] };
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
    term.messages = [
      {
        id: 'u-confirm',
        role: 'user',
        text: '请按以下确认的研究提纲执行：\n1. 公司基本面与盈利质量\n2. 行业景气与竞争格局\n3. 盈利预测与估值区间\n补充要求：重点覆盖 1.6T 硅光进展',
        turn: {
          turnId: 't-confirm',
          status: 'completed',
          steps: [],
          plan: [],
          sources: [],
          suggestions: [],
          turnMeta: {
            turnId: 't-confirm',
            status: 'completed',
            deepResearch: true,
          },
        },
      },
      {
        id: 'a-confirm',
        role: 'assistant',
        text: '已完成 3 章深度研究结论汇总。',
        turn: {
          turnId: 't-confirm',
          status: 'completed',
          steps: [],
          plan: [],
          sources: [],
          suggestions: [],
          turnMeta: { turnId: 't-confirm', status: 'completed', deepResearch: true },
        },
      },
    ];
    wb.paint({
      className: 'app-shell',
      rail: primaryRailModel({ route }),
      topbar: topbarModel({ route, contextOpen: false }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ route, state, detail, catalog, terminal: term, session: null, isStandalone: true }),
    });
    await flush(60);

    const bubble = env.root.querySelector('[data-confirmed-outline-bubble="true"]');
    assert.ok(bubble, 'Confirmed-outline user turn renders as compact collapsible bubble');
    assert.equal(bubble.getAttribute('data-open'), 'false', 'Confirmed-outline bubble starts collapsed');
    assert.match(bubble.textContent || '', /已确认研究提纲 · 3 章深度并行/);
    assert.match(bubble.textContent || '', /重点覆盖 1\.6T 硅光进展/);
    assert.equal(env.root.querySelector('[data-confirmed-outline-body="true"]'), null);
    env.root.querySelector('[data-confirmed-outline-toggle="true"]').click();
    await flush(20);
    assert.equal(bubble.getAttribute('data-open'), 'true');
    const bodyText = env.root.querySelector('[data-confirmed-outline-body="true"]')?.textContent || '';
    assert.match(bodyText, /公司基本面与盈利质量/);
    assert.match(bodyText, /盈利预测与估值区间/);
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('FinGPTPlanOutlineCard step-by-step question stepper answers one question at a time, strips backticks, and merges structured answers cleanly', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const env = createDomEnv();
  let wb = null;
  try {
    const { createWorkbench } = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?step-q=${Date.now()}`);
    wb = createWorkbench(env.root);
    const route = { page: 'fingpt', sessionId: 's-step-q', terminal: true };
    const planMarkdown = [
      '## 研究提纲',
      '1. 公司定位与行业格局',
      '   1.1 梳理 DRAM 全球份额与产能爬坡',
      '2. 财务质量与盈利弹性',
      '3. 估值锚与核心风险',
      '',
      '## 待确认问题',
      '1. 是否确认以 `688825.SH` 长鑫科技集团股份有限公司 作为唯一研究标的？',
      '2. 投资期限希望偏 12 个月交易视角，还是 3—5 年产业成长视角？',
      '3. HBM 是否需要作为重点专题单列？',
    ].join('\n');
    const detail = {
      id: 's-step-q',
      title: '长鑫科技逐题回答测试',
      session_family: 'external_harness',
      fingpt_terminal: true,
      status: 'completed',
      messages: [
        { id: 'u1', turn_id: 't1', role: 'user', text: '/deep 分析长鑫科技' },
        { id: 'a1', turn_id: 't1', role: 'assistant', text: planMarkdown },
      ],
      turns: [{ turn_id: 't1', status: 'completed', plan_first: true, deep_research: true }],
      steps: [],
      sources: [],
    };
    const state = {
      detail,
      draft: '',
      busy: false,
      loading: false,
      route,
      toolIds: [],
      methodIds: [],
      sourceScope: ['all'],
      attachments: [],
      tabbitTabs: [],
    };
    const catalog = {
      runtime: { connected: true, model: 'ds/flash-fast' },
      models: [],
      sessions: [],
      capabilities: [],
      tools: [],
      harnesses: { allowed: true, access_allowed: true, items: [] },
      harnessSessions: [],
    };
    let sentPayload = null;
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
    term.send = async (prompt, opts) => {
      sentPayload = { prompt, opts };
      return true;
    };
    term.messages = [
      { id: 'u1', role: 'user', text: '/deep 分析长鑫科技' },
      {
        id: 'a1',
        role: 'assistant',
        text: planMarkdown,
        turn: {
          turnId: 't1',
          status: 'completed',
          steps: [],
          plan: [],
          sources: [],
          suggestions: [],
          turnMeta: { turnId: 't1', status: 'completed', planFirst: true, deepResearch: true },
        },
      },
    ];
    wb.paint({
      className: 'app-shell',
      rail: primaryRailModel({ route }),
      topbar: topbarModel({ route, contextOpen: false }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ route, state, detail, catalog, terminal: term, session: null, isStandalone: true }),
    });
    await flush(60);

    const card = env.root.querySelector('[data-plan-outline-card="true"]');
    assert.ok(card, 'Plan outline card mounts');
    const questionsBar = card.querySelector('[data-plan-outline-questions="true"]');
    assert.equal(questionsBar.getAttribute('data-open'), 'false');
    assert.match(questionsBar.textContent || '', /可选口径补充 · 3 项（不填将按默认执行）/);
    assert.equal(card.querySelector('[data-plan-outline-stepper="true"]'), null);

    // Open stepper -> shows ONLY Q1 prompt with backticks stripped
    card.querySelector('[data-plan-outline-questions-toggle="true"]').click();
    await flush(20);
    assert.equal(questionsBar.getAttribute('data-open'), 'true');
    assert.ok(card.querySelector('[data-plan-outline-stepper="true"]'));
    const q1Prompt = card.querySelector('[data-plan-outline-question-prompt="1"]');
    assert.ok(q1Prompt, 'Q1 prompt renders individually');
    assert.doesNotMatch(q1Prompt.textContent || '', /`/, 'Inline backticks are stripped from question text');
    assert.match(q1Prompt.textContent || '', /688825\.SH 长鑫科技集团股份有限公司/);
    assert.equal(card.querySelector('[data-plan-outline-question-prompt="2"]'), null, 'Q2 is hidden until stepped');

    // Type Q1 answer and press Enter -> advances to Q2 without polluting bottom supplement note
    const q1Input = card.querySelector('[data-plan-outline-question-input="1"]');
    assert.ok(q1Input, 'Dedicated Q1 input renders');
    q1Input.value = '确认，仅聚焦长鑫科技';
    q1Input._valueTracker?.setValue?.('');
    q1Input.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    await flush(15);
    assert.equal(card.querySelector('[data-plan-outline-note="true"]').value, '', 'Bottom note stays clean');
    q1Input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    await flush(20);

    // Now on Q2; Q1 tab marked answered; leaving Q2 blank and clicking 下一题 skips cleanly to Q3
    assert.equal(card.querySelector('[data-plan-outline-question="1"]')?.getAttribute('data-answered'), 'true');
    assert.ok(card.querySelector('[data-plan-outline-question-prompt="2"]'), 'Enter advances cleanly to Q2');
    card.querySelector('[data-plan-outline-question-next="true"]').click();
    await flush(20);

    // Now on Q3 (last question); answer and click 完成 -> collapses with live summary
    assert.ok(card.querySelector('[data-plan-outline-question-prompt="3"]'), 'Skip advances to Q3');
    const q3Input = card.querySelector('[data-plan-outline-question-input="3"]');
    q3Input.value = '需要单列 HBM 技术路线';
    q3Input._valueTracker?.setValue?.('');
    q3Input.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    await flush(15);
    card.querySelector('[data-plan-outline-question-next="true"]').click();
    await flush(20);

    assert.equal(questionsBar.getAttribute('data-open'), 'false', 'Completing last question collapses stepper');
    assert.match(questionsBar.textContent || '', /可选口径补充 · 已答 2 \/ 3 项/);
    assert.equal(card.querySelector('[data-plan-outline-revise="true"]').disabled, false, 'Answering questions enables 再改一版');

    // Add optional bottom general note and run -> structured Q&A + general note both submitted
    const noteBox = card.querySelector('[data-plan-outline-note="true"]');
    noteBox.value = '附带可比公司估值表';
    noteBox._valueTracker?.setValue?.('');
    noteBox.dispatchEvent(new env.DomEvent('input', { bubbles: true }));
    await flush(15);
    card.querySelector('[data-plan-outline-run="true"]').click();
    await flush(40);

    assert.ok(sentPayload, 'Submitting sends structured prompt + confirmedOutline');
    const note = sentPayload.opts?.confirmedOutline?.supplementNote || '';
    assert.match(note, /问题1（是否确认以 688825\.SH 长鑫科技集团股份有限公司 作为唯一研究标的？）：确认，仅聚焦长鑫科技/);
    assert.doesNotMatch(note, /问题2（/, 'Skipped Q2 is omitted cleanly');
    assert.match(note, /问题3（HBM 是否需要作为重点专题单列？）：需要单列 HBM 技术路线/);
    assert.match(note, /附带可比公司估值表/);
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('Compare Studio: borderless CompareBar options & native CompareCard chart/matrix tabs, best-in-row highlight, missing -- and copy', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }

  const env = createDomEnv();
  let wb = null;
  const previewCompareCalls = [];
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?cmp_studio=${Date.now()}`);
    const sampleBundle = {
      version: 1,
      window: '6m',
      window_label: '近6月',
      dimensions: ['performance', 'profitability', 'risk'],
      pairwise_correlation: 0.86,
      date_range: { start: '2026-06-29', end: '2026-12-29', trading_days: 126, alignment_mode: 'exact_intersection' },
      assets: [
        {
          symbol: '300308.SZ',
          name: '中际旭创',
          market: 'CN',
          latest_price: 382.32,
          period_return_pct: 18.4,
          max_drawdown_pct: -14.2,
          market_cap_yi: 4221.9,
          revenue_yoy_pct: 178.13,
          roe_pct: 44.26,
          report_date: '2026-09-30',
        },
        {
          symbol: '300502.SZ',
          name: '新易盛',
          market: 'CN',
          latest_price: 161.0,
          period_return_pct: -5.6,
          max_drawdown_pct: -22.5,
          market_cap_yi: 2020.11,
          revenue_yoy_pct: 92.97,
          roe_pct: null,
          report_date: '2026-09-30',
        },
      ],
      metrics: [
        {
          key: 'period_return_pct',
          dimension: 'performance',
          label: '区间涨跌幅',
          format: 'signed_pct',
          unit: '%',
          better: 'high',
          values: { '300308.SZ': 18.4, '300502.SZ': -5.6 },
          best_symbols: ['300308.SZ'],
        },
        {
          key: 'roe_pct',
          dimension: 'profitability',
          label: 'ROE',
          format: 'pct',
          unit: '%',
          better: 'high',
          values: { '300308.SZ': 44.26, '300502.SZ': null },
          best_symbols: [],
        },
      ],
      chart_path: 'artifacts/compare_nav.chart.json',
      bundle_path: 'artifacts/compare_bundle.json',
      chart_spec: {
        version: 2,
        type: 'line',
        title: '中际旭创 vs 新易盛 相对走势对比',
        default_view: 'nav',
        x_axis: { categories: ['2026-06-29', '2026-09-30', '2026-12-29'] },
        y_axis: { label: '净值指数', unit: '' },
        series: [
          { name: '中际旭创', data: [100, 112.5, 118.4], badge: '+18.4%' },
          { name: '新易盛', data: [100, 96.2, 94.4], badge: '-5.6%' },
        ],
        reference_lines: [{ value: 100, label: '基期 100', style: 'dashed' }],
        views: [
          {
            id: 'nav',
            label: '归一化走势',
            type: 'line',
            x_axis: { categories: ['2026-06-29', '2026-09-30', '2026-12-29'] },
            series: [
              { name: '中际旭创', data: [100, 112.5, 118.4], badge: '+18.4%' },
              { name: '新易盛', data: [100, 96.2, 94.4], badge: '-5.6%' },
            ],
          },
          {
            id: 'return_drawdown',
            label: '收益与回撤',
            type: 'bar',
            x_axis: { categories: ['中际旭创', '新易盛'] },
            series: [
              { name: '区间涨跌幅', data: [18.4, -5.6], unit: '%' },
              { name: '最大回撤', data: [-14.2, -22.5], unit: '%' },
            ],
          },
          {
            id: 'relative_strength',
            label: '相对强弱',
            type: 'line',
            x_axis: { categories: ['2026-06-29', '2026-09-30', '2026-12-29'] },
            series: [{ name: '中际旭创 / 新易盛', data: [100, 116.9, 125.4], badge: '+25.4%' }],
          },
        ],
      },
      providers: ['akshare', 'ext_eastmoney'],
      gaps: ['新易盛(300502.SZ) ROE 暂缺'],
    };

    const rawSession = {
      id: 's-cmp-studio',
      title: '光模块双雄横向对比',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex CLI',
      model: 'gpt-5.4',
      mode: 'quick',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [],
      artifact_files: [
        { path: 'artifacts/compare_nav.chart.json', name: 'compare_nav.chart.json', category: 'artifacts', size_bytes: 1200 },
        { path: 'artifacts/compare_bundle.json', name: 'compare_bundle.json', category: 'artifacts', size_bytes: 2400 },
      ],
      workspace_files: [
        { path: 'artifacts/compare_nav.chart.json', name: 'compare_nav.chart.json', category: 'artifacts', size_bytes: 1200 },
        { path: 'artifacts/compare_bundle.json', name: 'compare_bundle.json', category: 'artifacts', size_bytes: 2400 },
      ],
      sources: [],
      turns: [
        {
          id: 't-cmp-1',
          turn_id: 't-cmp-1',
          round_number: 1,
          question: '对比中际旭创和新易盛',
          harness_id: 'builtin-codex',
          harness_name: 'Codex CLI',
          model: 'gpt-5.4',
          mode: 'quick',
          status: 'completed',
          answer: '核心分化源于 1.6T 放量节奏与客户结构差异。',
          sources: [],
          compare_mode: true,
          compare_options: { window: '6m', dimensions: ['performance', 'profitability', 'risk'] },
          compare_bundle: sampleBundle,
        },
      ],
      messages: [
        { id: 'u-cmp-1', role: 'user', text: '对比中际旭创和新易盛', turn_id: 't-cmp-1' },
        { id: 'a-cmp-1', role: 'assistant', text: '核心分化源于 1.6T 放量节奏与客户结构差异。', turn_id: 't-cmp-1' },
      ],
      plan: [],
      steps: [],
    };

    const projected = projectHarnessSession(rawSession);
    assert.equal(projected.turns[0].turnMeta.compareMode, true);
    assert.equal(projected.turns[0].turnMeta.compareOptions.window, '6m');
    assert.equal(projected.turns[0].turnMeta.compareBundle.assets.length, 2);

    const route = { page: 'fingpt', terminal: true, sessionId: 's-cmp-studio' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'quick',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      selectedReasoningEffort: '',
      toolIds: [],
      methodIds: [],
    };
    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex CLI',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'gpt-5.4', label: 'GPT-5.4', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.4' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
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
    term.m2 = {
      previewFile: async () => ({ path: '', name: '', kind: 'text', text: '' }),
      listFiles: async () => [],
      uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
      deleteInputFile: async () => ({ removed: '', inputFiles: [] }),
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: [] }),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 's-cmp-studio', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [],
      searchMentions: async () => ({ query: '', tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
      previewCompare: async (payload) => {
        previewCompareCalls.push(payload);
        return {
          ...sampleBundle,
          window: payload.window,
          window_label: payload.window === '1y' ? '近1年' : '近6月',
          date_range: { start: '2025-12-29', end: '2026-12-29', trading_days: 244, alignment_mode: 'exact_intersection' },
        };
      },
      updateContext: async () => ({}),
    };

    wb = shell.createWorkbench(env.root);
    wb.paint({
      className: 'app-shell',
      rail: primaryRailModel({ route }),
      topbar: topbarModel({ route, contextOpen: false }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ route, state, detail: rawSession, catalog, terminal: term }),
    });
    await flush(80);

    // 1. Native CompareCard renders KPI strip + borderless embedded interactive chart (3 views incl. relative_strength)
    const studio = env.root.querySelector('[data-compare-studio="true"]');
    assert.ok(studio, 'Compare Studio card must render above /compare answer');
    assert.ok(studio.querySelector('[data-compare-kpi="300308.SZ"]'), 'KPI cell renders for 300308.SZ');
    assert.ok(studio.querySelector('[data-compare-kpi="300502.SZ"]'), 'KPI cell renders for 300502.SZ');
    assert.equal(studio.querySelector('[data-compare-return="300308.SZ"]')?.textContent, '+18.40%');
    const embeddedChart = studio.querySelector('[data-compare-pane="chart"] [data-interactive-chart="true"]');
    assert.ok(embeddedChart, 'Default chart tab embeds FinGPTInteractiveChart');
    assert.equal(embeddedChart.getAttribute('data-chart-embedded'), 'true', 'Studio chart renders in embedded Swiss mode');
    assert.equal(embeddedChart.querySelector('.fg-ichart-title'), null, 'Embedded chart omits duplicate title');
    assert.ok(embeddedChart.querySelector('[data-chart-view-id="relative_strength"]'), 'Relative strength view tab renders');
    assert.match(studio.querySelector('.fg-compare-studio-foot')?.textContent || '', /日收益相关系数 0\.86/);
    assert.match(studio.querySelector('[data-compare-gaps="true"]')?.textContent || '', /新易盛\(300502\.SZ\) ROE 暂缺/);
    assert.ok(studio.querySelector('[data-compare-export-csv="true"]'), 'CSV export button renders');

    // 1b. Zero-LLM in-card live window switching via unified date trigger popover (`近1年`)
    assert.equal(
      studio.querySelector('[data-compare-card-window="1y"]'),
      null,
      'De-cluttered header hides inline preset tabs until date trigger popover opens',
    );
    const dateTrigger = studio.querySelector('[data-compare-card-custom-trigger="true"]');
    assert.ok(dateTrigger, 'Unified YY-MM-DD ~ YY-MM-DD (N日) date trigger renders');
    assert.match(dateTrigger.textContent || '', /26-06-29 ~ 26-12-29 \(126日\)/);
    dateTrigger.click();
    await flush(30);
    studio.querySelector('[data-compare-card-window="1y"]').click();
    await flush(50);
    assert.equal(previewCompareCalls.length, 1, 'In-card popover preset triggers zero-LLM previewCompare');
    assert.equal(previewCompareCalls[0].window, '1y');
    assert.equal(studio.getAttribute('data-compare-active-window'), '1y');

    // 2. Switch to Core Matrix tab -> best-in-row highlight, missing --, and 1-click Markdown copy
    studio.querySelector('[data-compare-tab="matrix"]').click();
    await flush(30);
    const matrixTable = studio.querySelector('[data-compare-matrix-table="true"]');
    assert.ok(matrixTable, 'Core Matrix table renders on tab click');
    const retRow = matrixTable.querySelector('[data-compare-metric="period_return_pct"]');
    assert.equal(retRow.querySelectorAll('[data-compare-best="true"]').length, 1, 'Best-in-row marks leading ticker');
    const roeRow = matrixTable.querySelector('[data-compare-metric="roe_pct"]');
    assert.match(roeRow.textContent || '', /44\.26%/);
    assert.match(roeRow.textContent || '', /--/);

    studio.querySelector('[data-compare-copy="true"]').click();
    await flush(30);
    assert.ok(
      env.clipboardWrites.some((txt) => txt.includes('| 区间涨跌幅 | +18.40% | -5.60% |')),
      'Copy button writes clean Markdown comparison table',
    );
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('Compare Studio V2: client previewCompare V2 params, layered tabs (chart+benchmark/base, grouped matrix, annual, N×N correlation), in-card add/remove, cross-asset units & CSV export', async (t) => {
  // 1. Client wiring test for createFingptM2Client().previewCompare
  const fetchedRequests = [];
  const mockM2 = createFingptM2Client('/api/research/fingpt-harness', async (url, init) => {
    fetchedRequests.push({ url, body: JSON.parse(init.body) });
    return {
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      json: async () => ({ compare_bundle: { version: 2, assets: [], metrics: [] } }),
      text: async () => JSON.stringify({ compare_bundle: { version: 2, assets: [], metrics: [] } }),
    };
  });
  await mockM2.previewCompare('sid-v2', {
    tickers: [
      { symbol: '300308.SZ', name: '中际旭创', market: 'CN', asset_type: 'stock' },
      { symbol: '300502.SZ', name: '新易盛', market: 'CN', asset_type: 'stock' },
    ],
    window: 'custom',
    startDate: '2024-01-02',
    endDate: '2026-12-29',
    benchmark_symbol: '000300.SH',
    base_symbol: '300502.SZ',
  });
  assert.equal(fetchedRequests.length, 1);
  assert.equal(fetchedRequests[0].url, '/api/research/fingpt-harness/sessions/sid-v2/compare-preview');
  assert.equal(fetchedRequests[0].body.benchmark_symbol, '000300.SH');
  assert.equal(fetchedRequests[0].body.base_symbol, '300502.SZ');
  assert.equal(fetchedRequests[0].body.start_date, '2024-01-02');
  assert.equal(fetchedRequests[0].body.end_date, '2026-12-29');

  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }

  const env = createDomEnv();
  let wb = null;
  const previewCompareCalls = [];
  const capturedBlobs = [];
  const origCreateObjectURL = globalThis.URL?.createObjectURL;
  const origRevokeObjectURL = globalThis.URL?.revokeObjectURL;
  if (globalThis.URL) {
    globalThis.URL.createObjectURL = (blob) => {
      capturedBlobs.push(blob);
      return 'blob:compare-v2-csv';
    };
    globalThis.URL.revokeObjectURL = () => {};
  }

  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?cmp_v2=${Date.now()}`);

    const makeV2StockBundle = ({
      tickers,
      benchmarkSymbol = null,
      baseSymbol = null,
    }) => {
      const baseSym = baseSymbol || tickers[0].symbol;
      const assets = tickers.map((tk, idx) => ({
        symbol: tk.symbol,
        name: tk.name,
        market: tk.market || 'CN',
        asset_type: tk.asset_type || 'stock',
        asset_class: tk.asset_type || 'stock',
        currency: 'CNY',
        unit: '元',
        latest_price: 100 + idx * 80,
        period_return_pct: 42.5 - idx * 14,
        annualized_return_pct: 18.2 - idx * 4,
        annualized_vol_pct: 45.2 + idx * 3,
        max_drawdown_pct: -18.5 - idx * 4,
        sharpe_ratio: 1.45 - idx * 0.25,
        calmar_ratio: 0.98 - idx * 0.15,
        win_rate_pct: 54.2 - idx * 1.5,
        market_cap_yi: 4200 - idx * 900,
        pe_ttm: 28.4 + idx * 4,
        pb: 8.2 + idx * 1.1,
        ps_ttm: 9.5 + idx * 0.8,
        dividend_yield_pct: null,
        ocf_yi: 52.3 - idx * 12,
        ocf_to_net_profit: 1.12 - idx * 0.1,
        debt_to_asset_pct: 31.4 + idx * 5,
        net_inflow_yi: 12.6 - idx * 18,
        report_date: '2026-09-30',
      }));
      const navSeries = assets.map((a, idx) => ({
        name: a.name,
        data: [100, 950 - idx * 200, 4800 - idx * 1400],
        badge: `+${(42.5 - idx * 14).toFixed(1)}%`,
      }));
      const benchmarkObj = benchmarkSymbol
        ? {
            symbol: benchmarkSymbol,
            name: benchmarkSymbol === '000300.SH' ? '沪深300' : benchmarkSymbol,
            normalized_series: [100, 106.5, 111.2],
            total_return_pct: 11.2,
            max_drawdown_pct: -9.4,
            start_date: '2024-01-02',
            end_date: '2026-12-29',
            trading_days: 720,
          }
        : null;
      if (benchmarkObj) {
        navSeries.push({
          name: `${benchmarkObj.name} (基准)`,
          data: benchmarkObj.normalized_series,
          badge: '+11.2%',
          is_benchmark: true,
          style: 'dashed',
        });
      }
      const syms = assets.map((a) => a.symbol);
      const corrMatrix =
        syms.length >= 3
          ? {
              symbols: syms,
              matrix: syms.map((_, r) =>
                syms.map((__, c) => (r === c ? 1.0 : Number((0.82 - Math.abs(r - c) * 0.12).toFixed(2)))),
              ),
            }
          : null;
      return {
        version: 2,
        compare_profile: 'stock',
        window: '5y',
        window_label: '近5年',
        dimensions: ['performance', 'profitability', 'valuation', 'risk'],
        base_symbol: baseSym,
        benchmark_symbol: benchmarkSymbol,
        risk_free_rate_pct: 2.0,
        pairwise_correlation: 0.82,
        date_range: { start: '2022-01-04', end: '2026-12-29', trading_days: 1200, alignment_mode: 'exact_intersection' },
        assets,
        metrics: [
          {
            key: 'period_return_pct',
            dimension: 'performance',
            group: 'market_liquidity',
            group_label: '行情与流动性',
            label: '区间涨跌幅',
            format: 'signed_pct',
            unit: '%',
            better: 'high',
            values: Object.fromEntries(assets.map((a) => [a.symbol, a.period_return_pct])),
            best_symbols: [assets[0].symbol],
          },
          {
            key: 'net_inflow_yi',
            dimension: 'performance',
            group: 'market_liquidity',
            group_label: '行情与流动性',
            label: '主力净流入',
            format: 'signed_yi',
            unit: '亿',
            better: 'high',
            values: Object.fromEntries(assets.map((a) => [a.symbol, a.net_inflow_yi])),
            best_symbols: [assets[0].symbol],
          },
          {
            key: 'sharpe_ratio',
            dimension: 'risk',
            group: 'risk',
            group_label: '风险与夏普',
            label: '年化夏普',
            format: 'ratio',
            unit: '',
            better: 'high',
            values: Object.fromEntries(assets.map((a) => [a.symbol, a.sharpe_ratio])),
            best_symbols: [assets[0].symbol],
          },
          ...(benchmarkObj
            ? [
                {
                  key: 'excess_return_pct',
                  dimension: 'risk',
                  group: 'risk',
                  group_label: '风险与夏普',
                  label: '超额收益 (vs 基准)',
                  format: 'signed_pct',
                  unit: '%',
                  better: 'high',
                  values: Object.fromEntries(assets.map((a, idx) => [a.symbol, 31.3 - idx * 14])),
                  best_symbols: [assets[0].symbol],
                },
                {
                  key: 'beta',
                  dimension: 'risk',
                  group: 'risk',
                  group_label: '风险与夏普',
                  label: 'Beta (vs 基准)',
                  format: 'ratio',
                  unit: '',
                  better: null,
                  values: Object.fromEntries(assets.map((a, idx) => [a.symbol, 1.35 - idx * 0.12])),
                  best_symbols: [],
                },
                {
                  key: 'information_ratio',
                  dimension: 'risk',
                  group: 'risk',
                  group_label: '风险与夏普',
                  label: '信息比率 (IR)',
                  format: 'ratio',
                  unit: '',
                  better: 'high',
                  values: Object.fromEntries(assets.map((a, idx) => [a.symbol, 1.18 - idx * 0.25])),
                  best_symbols: [assets[0].symbol],
                },
              ]
            : []),
          {
            key: 'dividend_yield_pct',
            dimension: 'valuation',
            group: 'valuation',
            group_label: '估值与预期',
            label: '股息率',
            format: 'pct',
            unit: '%',
            better: 'high',
            values: Object.fromEntries(assets.map((a) => [a.symbol, null])),
            best_symbols: [],
          },
          {
            key: 'ocf_to_net_profit',
            dimension: 'profitability',
            group: 'quality',
            group_label: '盈利与现金流质量',
            label: '收现比',
            format: 'ratio',
            unit: 'x',
            better: 'high',
            values: Object.fromEntries(assets.map((a) => [a.symbol, a.ocf_to_net_profit])),
            best_symbols: [assets[0].symbol],
          },
        ],
        annual_returns: [
          {
            year: 2021,
            trading_days: 4,
            is_partial: true,
            label_suffix: '4日',
            values: Object.fromEntries(assets.map((a, idx) => [a.symbol, 2.1 - idx * 0.5])),
            best_symbols: [assets[0].symbol],
          },
          {
            year: 2024,
            trading_days: 242,
            is_partial: false,
            label_suffix: null,
            values: Object.fromEntries(assets.map((a, idx) => [a.symbol, 36.2 - idx * 8])),
            best_symbols: [assets[0].symbol],
          },
          {
            year: 2025,
            trading_days: 243,
            is_partial: false,
            label_suffix: null,
            values: Object.fromEntries(assets.map((a, idx) => [a.symbol, -6.4 + idx * 14])),
            best_symbols: [assets[assets.length - 1].symbol],
          },
          {
            year: 2026,
            trading_days: 241,
            is_partial: true,
            label_suffix: '今年以来',
            values: Object.fromEntries(assets.map((a, idx) => [a.symbol, 18.4 - idx * 5])),
            best_symbols: [assets[0].symbol],
          },
        ],
        correlation_matrix: corrMatrix,
        benchmark: benchmarkObj,
        chart_path: 'artifacts/compare_nav.chart.json',
        bundle_path: 'artifacts/compare_bundle.json',
        chart_spec: {
          version: 2,
          type: 'line',
          title: '三股对比',
          default_view: 'nav',
          x_axis: { categories: ['2024-01-02', '2025-06-30', '2026-12-29'] },
          y_axis: { label: '净值指数', unit: '' },
          series: navSeries,
          reference_lines: [{ value: 100, label: '基期 100', style: 'dashed' }],
          views: [
            {
              id: 'nav',
              label: '归一化走势',
              type: 'line',
              x_axis: { categories: ['2024-01-02', '2025-06-30', '2026-12-29'] },
              series: navSeries,
            },
            {
              id: 'return_drawdown',
              label: '收益与回撤',
              type: 'bar',
              x_axis: { categories: assets.map((a) => a.name) },
              series: [
                { name: '区间涨跌幅', data: assets.map((a) => a.period_return_pct), unit: '%' },
                { name: '最大回撤', data: assets.map((a) => a.max_drawdown_pct), unit: '%' },
              ],
            },
            {
              id: 'relative_strength',
              label: '相对强弱',
              type: 'line',
              x_axis: { categories: ['2024-01-02', '2025-06-30', '2026-12-29'] },
              series: assets
                .filter((a) => a.symbol !== baseSym)
                .map((a) => ({ name: `${a.name} / ${baseSym}`, data: [100, 108, 114], badge: '+14.0%' })),
            },
          ],
        },
        providers: ['akshare', 'ext_eastmoney'],
        gaps: [],
      };
    };

    const initialTickers = [
      { symbol: '300308.SZ', name: '中际旭创', market: 'CN', asset_type: 'stock' },
      { symbol: '300502.SZ', name: '新易盛', market: 'CN', asset_type: 'stock' },
      { symbol: '300394.SZ', name: '天孚通信', market: 'CN', asset_type: 'stock' },
    ];
    const initialBundle = makeV2StockBundle({ tickers: initialTickers });

    const crossAssetBundle = {
      version: 2,
      compare_profile: 'mixed',
      window: '1y',
      window_label: '近1年',
      base_symbol: 'XAUUSD',
      date_range: { start: '2025-12-30', end: '2026-12-29', trading_days: 242 },
      assets: [
        {
          symbol: 'XAUUSD',
          name: '伦敦金现',
          market: 'GLOBAL',
          asset_type: 'commodity',
          asset_class: 'commodity',
          currency: 'USD',
          unit: 'USD/盎司',
          latest_price: 2685.5,
          period_return_pct: 26.4,
          annualized_vol_pct: 14.8,
          max_drawdown_pct: -7.2,
          sharpe_ratio: 1.65,
        },
        {
          symbol: '300750.SZ',
          name: '宁德时代',
          market: 'CN',
          asset_type: 'stock',
          asset_class: 'stock',
          currency: 'CNY',
          unit: '元',
          latest_price: 268.0,
          period_return_pct: 18.2,
          annualized_vol_pct: 32.1,
          max_drawdown_pct: -15.4,
          sharpe_ratio: 0.52,
          pe_ttm: 21.5,
        },
      ],
      metrics: [
        {
          key: 'period_return_pct',
          dimension: 'performance',
          group: 'market_liquidity',
          group_label: '行情与流动性',
          label: '区间涨跌幅',
          format: 'signed_pct',
          unit: '%',
          better: 'high',
          values: { XAUUSD: 26.4, '300750.SZ': 18.2 },
          best_symbols: ['XAUUSD'],
        },
        {
          key: 'pe_ttm',
          dimension: 'valuation',
          group: 'valuation',
          group_label: '估值与预期',
          label: 'PE (TTM)',
          format: 'ratio',
          unit: 'x',
          better: 'low',
          values: { XAUUSD: null, '300750.SZ': 21.5 },
          best_symbols: [],
        },
      ],
      annual_returns: [{ year: 2026, values: { XAUUSD: 26.4, '300750.SZ': 18.2 }, best_symbols: ['XAUUSD'] }],
      correlation_matrix: null,
      chart_spec: null,
      providers: ['ext_global_commodity', 'akshare'],
      gaps: [],
    };

    const rawSession = {
      id: 's-cmp-v2',
      title: '光模块三巨头 V2 对比',
      session_family: 'external_harness',
      harness_id: 'builtin-codex',
      harness_name: 'Codex CLI',
      model: 'gpt-5.4',
      mode: 'quick',
      status: 'completed',
      fingpt_terminal: true,
      input_files: [],
      artifact_files: [],
      workspace_files: [],
      sources: [],
      turns: [
        {
          id: 't-v2-1',
          turn_id: 't-v2-1',
          round_number: 1,
          question: '对比中际旭创、新易盛和天孚通信近5年表现',
          harness_id: 'builtin-codex',
          harness_name: 'Codex CLI',
          model: 'gpt-5.4',
          mode: 'quick',
          status: 'completed',
          answer: '三者均受益于 AI 算力网络升级。',
          sources: [],
          compare_mode: true,
          compare_options: { window: '5y' },
          compare_bundle: initialBundle,
        },
        {
          id: 't-v2-2',
          turn_id: 't-v2-2',
          round_number: 2,
          question: '对比伦敦金现和宁德时代',
          harness_id: 'builtin-codex',
          harness_name: 'Codex CLI',
          model: 'gpt-5.4',
          mode: 'quick',
          status: 'completed',
          answer: '黄金具备避险与低波优势。',
          sources: [],
          compare_mode: true,
          compare_options: { window: '1y' },
          compare_bundle: crossAssetBundle,
        },
      ],
      messages: [
        { id: 'u-v2-1', role: 'user', text: '对比中际旭创、新易盛和天孚通信近5年表现', turn_id: 't-v2-1' },
        { id: 'a-v2-1', role: 'assistant', text: '三者均受益于 AI 算力网络升级。', turn_id: 't-v2-1' },
        { id: 'u-v2-2', role: 'user', text: '对比伦敦金现和宁德时代', turn_id: 't-v2-2' },
        { id: 'a-v2-2', role: 'assistant', text: '黄金具备避险与低波优势。', turn_id: 't-v2-2' },
      ],
      plan: [],
      steps: [],
    };

    const route = { page: 'fingpt', terminal: true, sessionId: 's-cmp-v2' };
    const state = {
      route,
      detail: rawSession,
      draft: '',
      busy: false,
      running: false,
      researchMode: 'quick',
      researchAsOf: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      selectedReasoningEffort: '',
      toolIds: [],
      methodIds: [],
    };
    const catalog = {
      harnesses: {
        allowed: true,
        access_allowed: true,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex CLI',
            available: true,
            status: 'ready',
            model_entries: [{ id: 'gpt-5.4', label: 'GPT-5.4', enabled: true }],
          },
        ],
        preference: { effective_harness_id: 'builtin-codex', effective_model: 'gpt-5.4' },
      },
      harnessSessions: [rawSession],
      sessions: [],
      tools: [],
      capabilities: [],
      modelProfiles: [],
      models: [],
      runtime: { connected: true, credential_configured: true },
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
    term.m2 = {
      previewFile: async () => ({ path: '', name: '', kind: 'text', text: '' }),
      listFiles: async () => [],
      uploadFiles: async () => ({ uploaded: [], inputFiles: [] }),
      toggleInputInclusion: async () => ({ item: null, inputFiles: [] }),
      deleteInputFile: async () => ({ removed: '', inputFiles: [] }),
      searchKnowledge: async () => [],
      searchReports: async () => [],
      addReference: async () => ({ item: null, inputFiles: [] }),
      getNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      saveNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      excerptToNotes: async () => ({ userNotes: { content: '', injectToContext: true, updatedAt: 0 }, aiNotes: [] }),
      notesExportUrl: () => '',
      listFolders: async () => [],
      createFolder: async () => ({ item: null, items: [] }),
      renameFolder: async () => ({ item: null, items: [] }),
      deleteFolder: async () => ({ deleted: '', unboundSessionIds: [], items: [] }),
      updateOrganization: async () => ({ sessionId: 's-cmp-v2', title: '', organization: { pinned: false, archived: false, folderId: null } }),
      searchSessions: async () => ({ total: 0, items: [] }),
      listSkills: async () => [],
      searchMentions: async () => ({
        query: '',
        tickers: [
          { kind: 'ticker', id: '300476.SZ', symbol: '300476.SZ', code: '300476', name: '胜宏科技', market: 'CN', assetType: 'stock' },
        ],
        sessionFiles: [],
        knowledge: [],
        reports: [],
      }),
      previewCompare: async (payload) => {
        previewCompareCalls.push(payload);
        return makeV2StockBundle({
          tickers: payload.tickers,
          benchmarkSymbol: payload.benchmark_symbol || payload.benchmarkSymbol || null,
          baseSymbol: payload.base_symbol || payload.baseSymbol || null,
        });
      },
      updateContext: async () => ({}),
    };

    wb = shell.createWorkbench(env.root);
    wb.paint({
      className: 'app-shell',
      rail: primaryRailModel({ route }),
      topbar: topbarModel({ route, contextOpen: false }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ route, state, detail: rawSession, catalog, terminal: term }),
    });
    await flush(80);

    const studios = env.root.querySelectorAll('[data-compare-studio="true"]');
    assert.equal(studios.length, 2, 'Both 3-stock V2 studio and cross-asset mixed studio render');
    const stockStudio = studios[0];
    const mixedStudio = studios[1];

    // 2. Layered Swiss tabs auto-visibility + PNG export button on chart tab + clean Y-axis & Log scale
    assert.ok(stockStudio.querySelector('[data-compare-tab="chart"]'), '3-stock shows chart tab');
    assert.ok(stockStudio.querySelector('[data-compare-tab="matrix"]'), '3-stock shows matrix tab');
    assert.ok(stockStudio.querySelector('[data-compare-tab="annual"]'), '3-stock shows 分年度 tab (>=2 years)');
    assert.ok(stockStudio.querySelector('[data-compare-tab="correlation"]'), '3-stock shows 相关性 tab (>=3 assets)');
    const pngBtn = stockStudio.querySelector('[data-compare-export-png="true"]');
    assert.ok(pngBtn, 'Chart view renders one-click PNG export button');
    assert.equal(pngBtn.getAttribute('data-tooltip'), '导出 PNG 图表');
    const compareCardSrc = fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/fingpt/FinGPTCompareCard.tsx'),
      'utf8',
    );
    assert.match(
      compareCardSrc,
      /data:image\/svg\+xml;charset=utf-8,\$\{encodeURIComponent\(svgMarkup\)\}/,
      'PNG export must load SVG via data: URI to comply with CSP img-src self data:',
    );
    assert.doesNotMatch(
      compareCardSrc,
      /image\/svg\+xml[\s\S]{0,120}createObjectURL/,
      'PNG export must never load SVG via blob: URL blocked by CSP',
    );

    // 2b. Clean round Y-axis ticks clamped >= 0 (no negative -309) + refline behind line curves (zero occlusion)
    const chartFig = stockStudio.querySelector('[data-compare-pane="chart"] [data-interactive-chart="true"]');
    const linearTicks = Array.from(chartFig.querySelectorAll('[data-chart-ytick]')).map((el) =>
      Number(el.getAttribute('data-chart-ytick')),
    );
    assert.ok(linearTicks.length >= 4 && linearTicks.length <= 7, `Expected 4-7 nice linear ticks, got ${linearTicks}`);
    assert.ok(
      linearTicks.every((v) => Number.isFinite(v) && v >= 0 && v % 500 === 0),
      `Positive NAV ticks must be clean round non-negative numbers, got ${linearTicks}`,
    );
    const chartSvg = chartFig.querySelector('svg.fg-ichart-svg');
    const refGroup = chartSvg.querySelector('g[data-chart-reference-lines="true"]');
    const firstLineGroup = chartSvg.querySelector('g[data-series-name="中际旭创"]');
    assert.ok(refGroup && firstLineGroup, 'Reference line group and data line group render');
    const chartSvgKids = Array.from(chartSvg.children);
    assert.ok(
      chartSvgKids.indexOf(refGroup) < chartSvgKids.indexOf(firstLineGroup),
      'Reference line paints BEFORE line curves so curves are never occluded',
    );
    assert.equal(
      refGroup.querySelector('[data-reference-line-pill]'),
      null,
      'Embedded line chart omits opaque reference-line pill rect',
    );

    // 2c. Inline 线性 | 对数 scale toggle switches cleanly to log ticks
    assert.equal(chartFig.getAttribute('data-chart-scale'), 'linear');
    const logBtn = chartFig.querySelector('[data-chart-scale-btn="log"]');
    assert.ok(logBtn, 'Log scale toggle renders on positive NAV chart');
    logBtn.click();
    await flush(30);
    assert.equal(chartFig.getAttribute('data-chart-scale'), 'log');
    const logTicks = Array.from(chartFig.querySelectorAll('[data-chart-ytick]')).map((el) =>
      Number(el.getAttribute('data-chart-ytick')),
    );
    assert.ok(logTicks.includes(100) && logTicks.includes(1000), `Expected clean log ticks incl. 100 & 1000, got ${logTicks}`);
    chartFig.querySelector('[data-chart-scale-btn="linear"]').click();
    await flush(20);
    assert.equal(chartFig.getAttribute('data-chart-scale'), 'linear');

    // 3. Benchmark overlay toggle triggers previewCompare and renders dashed benchmark series
    const bmBtn = stockStudio.querySelector('[data-compare-benchmark="000300.SH"]');
    assert.ok(bmBtn, 'Benchmark overlay button for 沪深300 renders');
    bmBtn.click();
    await flush(50);
    assert.equal(previewCompareCalls.length, 1);
    assert.equal(previewCompareCalls[0].benchmark_symbol, '000300.SH');
    assert.equal(stockStudio.getAttribute('data-compare-active-benchmark'), '000300.SH');
    assert.ok(
      stockStudio.querySelector('[data-chart-series-benchmark="true"]'),
      'Dashed benchmark series renders on interactive chart',
    );
    assert.match(stockStudio.querySelector('[data-compare-benchmark-summary="true"]')?.textContent || '', /沪深300 \+11\.20%/);

    // 4. Relative strength base_symbol live switcher
    stockStudio.querySelector('[data-chart-view-id="relative_strength"]').click();
    await flush(40);
    const baseBtn = stockStudio.querySelector('[data-compare-base-select="300502.SZ"]');
    assert.ok(baseBtn, 'Relative strength view reveals base_symbol switcher');
    baseBtn.click();
    await flush(50);
    assert.equal(previewCompareCalls.length, 2);
    assert.equal(previewCompareCalls[1].base_symbol, '300502.SZ');
    assert.equal(stockStudio.getAttribute('data-compare-base-symbol'), '300502.SZ');

    // 5. Core Matrix grouped V2 rows, signed_yi, unitless Sharpe/Beta/IR, excess_return_pct, and strict --
    stockStudio.querySelector('[data-compare-tab="matrix"]').click();
    await flush(30);
    assert.equal(stockStudio.querySelector('[data-compare-export-png="true"]'), null, 'PNG button hidden on matrix tab');
    assert.ok(stockStudio.querySelector('[data-compare-group="market_liquidity"]'));
    assert.ok(stockStudio.querySelector('[data-compare-group="risk"]'));
    assert.ok(stockStudio.querySelector('[data-compare-group="valuation"]'));
    assert.ok(stockStudio.querySelector('[data-compare-group="quality"]'));
    assert.match(stockStudio.querySelector('[data-compare-metric="net_inflow_yi"]')?.textContent || '', /\+12\.60亿/);
    assert.match(stockStudio.querySelector('[data-compare-metric="sharpe_ratio"]')?.textContent || '', /1\.45/);
    assert.doesNotMatch(stockStudio.querySelector('[data-compare-metric="sharpe_ratio"]')?.textContent || '', /1\.45x/);
    assert.match(stockStudio.querySelector('[data-compare-metric="excess_return_pct"]')?.textContent || '', /\+31\.30%/);
    assert.match(stockStudio.querySelector('[data-compare-metric="beta"]')?.textContent || '', /1\.35/);
    assert.doesNotMatch(stockStudio.querySelector('[data-compare-metric="beta"]')?.textContent || '', /1\.35x/);
    assert.match(stockStudio.querySelector('[data-compare-metric="information_ratio"]')?.textContent || '', /1\.18/);
    assert.match(stockStudio.querySelector('[data-compare-metric="dividend_yield_pct"]')?.textContent || '', /--/);

    // 6. Annual returns tab with partial-year annotations
    stockStudio.querySelector('[data-compare-tab="annual"]').click();
    await flush(30);
    const annualTable = stockStudio.querySelector('[data-compare-annual-table="true"]');
    assert.ok(annualTable, '分年度 table renders');
    const row2021 = annualTable.querySelector('[data-compare-annual-year="2021"]');
    assert.ok(row2021, 'Partial start year 2021 renders');
    assert.match(row2021.querySelector('[data-compare-annual-partial="true"]')?.textContent || '', /4日/);
    assert.ok(annualTable.querySelector('[data-compare-annual-year="2024"]'));
    assert.equal(annualTable.querySelector('[data-compare-annual-year="2024"] [data-compare-annual-partial="true"]'), null);
    assert.ok(annualTable.querySelector('[data-compare-annual-year="2025"]'));
    const row2026 = annualTable.querySelector('[data-compare-annual-year="2026"]');
    assert.ok(row2026);
    assert.match(row2026.querySelector('[data-compare-annual-partial="true"]')?.textContent || '', /今年以来/);

    // 7. Correlation matrix tab (3×3 symmetric)
    stockStudio.querySelector('[data-compare-tab="correlation"]').click();
    await flush(30);
    const corrTable = stockStudio.querySelector('[data-compare-corr-table="true"]');
    assert.ok(corrTable, '相关性 N×N table renders');
    const diagCell = corrTable.querySelector('[data-corr-cell="300308.SZ:300308.SZ"]');
    assert.equal(diagCell?.textContent, '1.00');
    assert.equal(diagCell?.getAttribute('data-corr-band'), 'diag');
    const offCell = corrTable.querySelector('[data-corr-cell="300308.SZ:300502.SZ"]');
    assert.equal(offCell?.textContent, '0.70');
    assert.equal(offCell?.getAttribute('data-corr-band'), 'high-pos');

    // 8. Enhanced CSV export includes core matrix, 分年度收益, 相关性矩阵, and UTF-8 BOM
    stockStudio.querySelector('[data-compare-export-csv="true"]').click();
    await flush(30);
    assert.equal(capturedBlobs.length, 1, 'CSV export creates Blob');
    const csvBytes = new Uint8Array(await capturedBlobs[0].arrayBuffer());
    assert.deepEqual(Array.from(csvBytes.slice(0, 3)), [0xef, 0xbb, 0xbf], 'CSV starts with UTF-8 BOM bytes');
    const csvText = await capturedBlobs[0].text();
    assert.match(csvText, /超额收益 \(vs 基准\)/);
    assert.match(csvText, /Beta \(vs 基准\)/);
    assert.match(csvText, /信息比率 \(IR\)/);
    assert.match(csvText, /分年度收益/);
    assert.match(csvText, /2021 \(4日\)/);
    assert.match(csvText, /相关性矩阵/);
    assert.match(csvText, /沪深300 \(基准\)/);

    // 9. In-card + 标的 add 4th ticker & hover × remove ticker via zero-LLM previewCompare
    const addBtn = stockStudio.querySelector('[data-compare-card-add-ticker="true"]');
    assert.ok(addBtn, 'In-card + 标的 button renders');
    addBtn.click();
    await flush(60);
    const option4 = stockStudio.querySelector('[data-compare-search-option="300476.SZ"]');
    assert.ok(option4, 'In-card ticker search lists 胜宏科技 (300476.SZ)');
    option4.dispatchEvent(new env.DomEvent('mousedown', { bubbles: true, cancelable: true }));
    await flush(60);
    assert.equal(previewCompareCalls.length, 3);
    assert.equal(previewCompareCalls[2].tickers.length, 4);
    assert.ok(stockStudio.querySelector('[data-compare-kpi="300476.SZ"]'), '4th ticker KPI renders');

    const removeBtn = stockStudio.querySelector('[data-compare-card-remove="300476.SZ"]');
    assert.ok(removeBtn, 'Hover × remove button renders when >2 tickers');
    removeBtn.click();
    await flush(60);
    assert.equal(stockStudio.querySelector('[data-compare-kpi="300476.SZ"]'), null, 'Removed 4th ticker disappears');

    // 10. Cross-asset mixed bundle: currency/unit tags, collapsible stock-only group, strict --, hides annual/corr tabs
    assert.equal(mixedStudio.querySelector('[data-compare-tab="annual"]'), null, 'Hides 分年度 when <2 years');
    assert.equal(mixedStudio.querySelector('[data-compare-tab="correlation"]'), null, 'Hides 相关性 when <3 assets');
    assert.equal(mixedStudio.querySelector('[data-compare-card-remove="XAUUSD"]'), null, 'Minimum 2 tickers hides remove ×');
    assert.ok(mixedStudio.querySelector('[data-compare-kpi-unit="USD/盎司"]'), 'Cross-asset KPI shows USD/盎司');
    assert.ok(mixedStudio.querySelector('[data-compare-asset-unit="USD/盎司"]'), 'Cross-asset matrix header shows USD/盎司');
    assert.ok(mixedStudio.querySelector('[data-compare-asset-unit="CNY"]'), 'Cross-asset matrix header shows CNY');
    const peRow = mixedStudio.querySelector('[data-compare-metric="pe_ttm"]');
    assert.match(peRow?.textContent || '', /--/);
    assert.match(peRow?.textContent || '', /21\.50x/);
    const valToggle = mixedStudio.querySelector('[data-compare-group-toggle="valuation"]');
    assert.ok(valToggle, 'Mixed profile provides collapsible toggle for stock-only group');
    valToggle.click();
    await flush(30);
    assert.equal(mixedStudio.querySelector('[data-compare-metric="pe_ttm"]'), null, 'Collapsing stock-only group hides rows');
  } finally {
    if (globalThis.URL) {
      globalThis.URL.createObjectURL = origCreateObjectURL;
      globalThis.URL.revokeObjectURL = origRevokeObjectURL;
    }
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});

test('FinGPTResearchPanel incremental windowing caps initial Activity (>80) and Snapshot (>100) DOM rows with instant expand', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build lane');
    return;
  }

  const env = createDomEnv();
  let wb = null;
  try {
    const { createWorkbench } = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?windowing=${Date.now()}`);
    wb = createWorkbench(env.root);

    // 95 distinct non-grouped tool steps (> 80 activity window)
    const manySteps = Array.from({ length: 95 }, (_, idx) => ({
      id: `step-win-${idx + 1}`,
      turnId: 't-win-1',
      kind: 'tool',
      toolName: `tool_alpha_${idx + 1}`,
      title: `工具调用 #${idx + 1}`,
      status: 'completed',
      summary: `完成数据查询 #${idx + 1}`,
      durationMs: 120 + idx,
    }));

    // Snapshot source with 125 rows (> 100 snapshot table window)
    const manyRows = Array.from({ length: 125 }, (_, idx) => ({
      symbol: `${String(600000 + idx).padStart(6, '0')}.SH`,
      name: `标的${idx + 1}`,
      close: Number((10 + idx * 0.5).toFixed(2)),
    }));
    const bigSource = {
      id: 'src-snap-big',
      datasetId: 'snap-big',
      sourceKind: 'datahub',
      turnId: 't-win-1',
      title: '全市场批量行情快照',
      provider: 'datahub',
      citationKey: '[S1]',
      excerpt: '125 rows',
    };

    const route = { page: 'fingpt', sessionId: 's-windowing', terminal: true };
    const detail = {
      id: 's-windowing',
      title: '长轨迹窗口渲染测试',
      session_family: 'external_harness',
      fingpt_terminal: true,
      status: 'completed',
      turns: [{ turnId: 't-win-1', status: 'completed', steps: manySteps, sources: [bigSource], plan: [], suggestions: [] }],
      steps: manySteps,
      sources: [bigSource],
    };
    const state = {
      detail,
      draft: '',
      busy: false,
      loading: false,
      route,
      toolIds: [],
      methodIds: [],
      sourceScope: ['all'],
      attachments: [],
      tabbitTabs: [],
    };
    const catalog = {
      runtime: { connected: true, model: 'gpt-5.4' },
      models: [],
      sessions: [],
      capabilities: [],
      tools: [],
      harnesses: { allowed: true, access_allowed: true, items: [] },
      harnessSessions: [],
    };
    const term = terminalModel({
      api: {
        listFiles: async () => ({ files: [] }),
      },
      controller: { state, setDraft() {}, cancel: async () => {}, setModel() {} },
      catalog,
      safeLog() {},
      answerFeedback: new Map(),
      openReferences: () => {},
    });
    term.skills = async () => [];
    term.methods = async () => [];
    term.queryRows = async () => manyRows;
    term.messages = [
      { id: 'u-win-1', role: 'user', text: '全市场扫描' },
      {
        id: 'a-win-1',
        role: 'assistant',
        text: '已完成扫描。',
        turn: detail.turns[0],
      },
    ];
    term.panelOpen = true;
    term.panelTab = 'activity';

    wb.paint({
      className: 'app-shell context-open',
      rail: primaryRailModel({ route }),
      topbar: topbarModel({ route, contextOpen: true }),
      page: '',
      context: { terminalTabs: ['references'], mobileOpen: false, selectedTab: 'references', panelHtml: '', badgeLabel: 'FINGPT' },
      fingpt: fingptWorkspaceModel({ route, state, detail, catalog, terminal: term, session: null, isStandalone: true }),
    });
    await flush(80);

    // 1. Activity timeline renders initial 80 rows + "显示更多" button
    const moreActivityBtn = env.root.querySelector('[data-activity-window-more]');
    assert.ok(moreActivityBtn, 'Activity timeline with 95 steps must render [data-activity-window-more]');
    assert.match(moreActivityBtn.textContent || '', /显示更多.*15/);
    const initialStepBtns = env.root.querySelectorAll('.fg-panel-step');
    assert.equal(initialStepBtns.length, 80, 'Initial activity slice must cap at 80 rows');

    moreActivityBtn.click();
    await flush(60);
    assert.equal(env.root.querySelector('[data-activity-window-more]'), null, 'Expanding remaining 15 steps hides window button');
    assert.equal(env.root.querySelectorAll('.fg-panel-step').length, 95, 'All 95 activity rows render after click');

    // 2. Switch to Sources tab, open big snapshot source, verify 100-row initial cap + expand to 125
    const sourcesTab = env.root.querySelector('[data-panel-tab="sources"]');
    assert.ok(sourcesTab, 'Sources panel tab must exist');
    sourcesTab.click();
    await flush(60);

    const srcOpenBtn = env.root.querySelector('[data-source-open="1"]');
    assert.ok(srcOpenBtn, 'Big snapshot source S1 row must exist');
    srcOpenBtn.click();
    await flush(80);

    const moreSnapBtn = env.root.querySelector('[data-snapshot-window-more]');
    assert.ok(moreSnapBtn, 'Snapshot table with 125 rows must render [data-snapshot-window-more]');
    assert.match(moreSnapBtn.textContent || '', /显示更多.*25/);
    const initialSnapRows = env.root.querySelectorAll('[data-source-detail-view="true"] table.fg-mini-table tbody tr');
    assert.equal(initialSnapRows.length, 100, 'Initial snapshot slice must cap at 100 rows');

    moreSnapBtn.click();
    await flush(60);
    assert.equal(env.root.querySelector('[data-snapshot-window-more]'), null, 'Expanding remaining 25 rows hides window button');
    assert.equal(env.root.querySelectorAll('[data-source-detail-view="true"] table.fg-mini-table tbody tr').length, 125, 'All 125 snapshot rows render after click');
  } finally {
    try { wb?.dispose?.(); } catch { /* ignore */ }
    env.restore();
  }
});
