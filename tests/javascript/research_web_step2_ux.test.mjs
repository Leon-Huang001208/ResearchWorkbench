import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  buildEChartsThemePatch,
  readChartThemeTokens,
  refreshWorkspaceCharts,
} from '../../app/research_web/ui/chart-theme-sync.mjs';
import { createToastController } from '../../app/research_web/ui/toast.mjs';
import { createMultiSelectEnhancer } from '../../app/research_web/ui/multi-select.mjs';
import { createTooltipController } from '../../app/research_web/ui/tooltip.mjs';

const UI = new URL('../../app/research_web/ui/', import.meta.url).pathname;
const SRC = new URL('../../app/research_web/ui_frontend/src/', import.meta.url).pathname;

function createFakeElement(tag = 'div', doc = null) {
  const attrs = new Map();
  const listeners = new Map();
  const classes = new Set();
  const children = [];
  let _text = '';
  let _hidden = false;
  let _popoverOpen = false;
  const el = {
    tagName: tag.toUpperCase(),
    nodeType: 1,
    ownerDocument: doc,
    parentNode: null,
    isConnected: true,
    dataset: {},
    style: {},
    disabled: false,
    tabIndex: 0,
    multiple: false,
    options: [],
    selected: false,
    value: '',
    label: '',
    rect: { top: 120, bottom: 150, left: 200, right: 280, width: 80, height: 30 },
    get className() {
      return [...classes].join(' ');
    },
    set className(val) {
      classes.clear();
      String(val || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
    },
    classList: {
      add: (...names) => names.forEach((n) => classes.add(n)),
      remove: (...names) => names.forEach((n) => classes.delete(n)),
      contains: (n) => classes.has(n),
      toggle: (n, force) => {
        const next = force === undefined ? !classes.has(n) : Boolean(force);
        if (next) classes.add(n);
        else classes.delete(n);
        return next;
      },
    },
    get hidden() {
      return _hidden;
    },
    set hidden(val) {
      _hidden = Boolean(val);
    },
    get textContent() {
      return _text || children.map((c) => c.textContent).join('');
    },
    set textContent(val) {
      _text = String(val ?? '');
    },
    get innerHTML() {
      return '';
    },
    set innerHTML(val) {
      if (val === '') {
        children.forEach((c) => { c.parentNode = null; c.isConnected = false; });
        children.length = 0;
        _text = '';
      }
    },
    get children() {
      return children;
    },
    setAttribute(k, v) {
      attrs.set(k, String(v));
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        el.dataset[camel] = String(v);
      }
    },
    getAttribute(k) {
      if (attrs.has(k)) return attrs.get(k);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        return el.dataset[camel] ?? null;
      }
      return null;
    },
    removeAttribute(k) {
      attrs.delete(k);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        delete el.dataset[camel];
      }
    },
    appendChild(child) {
      child.parentNode = el;
      child.isConnected = el.isConnected;
      children.push(child);
      return child;
    },
    after(sibling) {
      if (!el.parentNode) return;
      const idx = el.parentNode.children.indexOf(el);
      sibling.parentNode = el.parentNode;
      sibling.isConnected = el.parentNode.isConnected;
      el.parentNode.children.splice(idx + 1, 0, sibling);
    },
    remove() {
      if (el.parentNode) {
        const idx = el.parentNode.children.indexOf(el);
        if (idx >= 0) el.parentNode.children.splice(idx, 1);
      }
      el.parentNode = null;
      el.isConnected = false;
    },
    contains(other) {
      if (!other) return false;
      if (other === el) return true;
      return children.some((c) => c.contains?.(other));
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      listeners.get(type)?.delete(fn);
    },
    dispatchEvent(event) {
      const ev = event || { type: '' };
      if (!('target' in ev) || ev.target === undefined) {
        try { ev.target = el; } catch { /* Native Event has read-only target */ }
      }
      if (typeof ev.preventDefault !== 'function') ev.preventDefault = () => {};
      if (typeof ev.stopPropagation !== 'function') ev.stopPropagation = () => {};
      for (const fn of [...(listeners.get(ev.type) || [])]) fn(ev);
      return true;
    },
    focus() {
      if (doc) doc.activeElement = el;
    },
    getBoundingClientRect() {
      return el.rect;
    },
    showPopover() {
      _popoverOpen = true;
    },
    hidePopover() {
      _popoverOpen = false;
    },
    matches(sel) {
      return sel.split(',').map((s) => s.trim()).some((part) => {
        if (part === ':popover-open') return _popoverOpen;
        if (part === 'select[multiple]:not(.rwb-sr-only)') {
          return el.tagName === 'SELECT' && el.multiple && !classes.has('rwb-sr-only');
        }
        const tagAttr = part.match(/^([a-z0-9-]+)\[([^\]=]+)(?:=(.+))?\]$/i);
        if (tagAttr) {
          if (el.tagName.toLowerCase() !== tagAttr[1].toLowerCase()) return false;
          const actual = el.getAttribute(tagAttr[2]);
          if (tagAttr[3] === undefined) return actual !== null;
          return actual === tagAttr[3].replace(/^["']|["']$/g, '');
        }
        if (part.startsWith('.')) return classes.has(part.slice(1));
        if (part.startsWith('[') && part.endsWith(']')) {
          const inner = part.slice(1, -1);
          const [k, rawVal] = inner.split('=');
          const actual = el.getAttribute(k);
          if (rawVal === undefined) return actual !== null;
          return actual === rawVal.replace(/^["']|["']$/g, '');
        }
        return el.tagName.toLowerCase() === part.toLowerCase();
      });
    },
    closest(sel) {
      let cur = el;
      while (cur) {
        if (cur.matches?.(sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = (node) => {
        for (const child of node.children || []) {
          if (child.matches?.(sel)) out.push(child);
          walk(child);
        }
      };
      walk(el);
      return out;
    },
  };
  return el;
}

function createFakeDom({ theme = 'light', marketColor = 'cn' } = {}) {
  const docListeners = new Map();
  const doc = {
    activeElement: null,
    documentElement: { dataset: { theme, marketColor, motion: '' } },
    body: null,
    announced: [],
    ariaNotify(msg) {
      doc.announced.push(msg);
    },
    createElement(tag) {
      return createFakeElement(tag, doc);
    },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, new Set());
      docListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      docListeners.get(type)?.delete(fn);
    },
    dispatchEvent(event) {
      for (const fn of [...(docListeners.get(event.type) || [])]) fn(event);
    },
    querySelectorAll(sel) {
      return doc.body.querySelectorAll(sel);
    },
  };
  doc.body = createFakeElement('body', doc);
  const winListeners = new Map();
  const win = {
    innerWidth: 1280,
    innerHeight: 800,
    matchMedia: () => ({ matches: false }),
    getComputedStyle: () => ({
      getPropertyValue: (prop) => ({
        '--text': theme === 'dark' ? '#f4f4f5' : '#111114',
        '--muted': theme === 'dark' ? '#8f8f9b' : '#6c6c78',
        '--line': theme === 'dark' ? '#232329' : '#e6e6eb',
        '--surface': theme === 'dark' ? '#141418' : '#ffffff',
        '--accent': '#6366f1',
      }[prop] || ''),
    }),
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      winListeners.get(type)?.delete(fn);
    },
    dispatchEvent(event) {
      for (const fn of [...(winListeners.get(event.type) || [])]) fn(event);
    },
  };
  return { doc, win };
}

test('chart-theme-sync reads theme + market-color tokens and updates ECharts & Chart.js in-place', () => {
  const { doc, win } = createFakeDom({ theme: 'dark', marketColor: 'intl' });
  const tokens = readChartThemeTokens(doc, win);
  assert.equal(tokens.mode, 'dark');
  assert.equal(tokens.text, '#f4f4f5');
  assert.equal(tokens.up, '#00c896');
  assert.equal(tokens.down, '#ff4d4f');

  const patch = buildEChartsThemePatch(
    {
      xAxis: [{}],
      yAxis: [{}],
      legend: [{}],
      series: [{ type: 'candlestick' }, { type: 'line' }],
    },
    tokens,
  );
  assert.equal(patch.textStyle.color, '#f4f4f5');
  assert.equal(patch.xAxis[0].axisLabel.color, '#8f8f9b');
  assert.equal(patch.yAxis[0].splitLine.lineStyle.color, '#232329');
  assert.equal(patch.series[0].itemStyle.color, '#00c896');
  assert.equal(patch.series[0].itemStyle.color0, '#ff4d4f');
  assert.deepEqual(patch.series[1], {});

  const marketEl = doc.createElement('div');
  marketEl.setAttribute('data-md-chart', '000001.SH');
  const klineEl = doc.createElement('div');
  klineEl.setAttribute('data-chart-id', 'asset-kline');
  klineEl.setAttribute('data-asset-echarts', 'true');
  const canvas = doc.createElement('canvas');
  canvas.setAttribute('data-capital-flow-canvas', '');
  doc.body.appendChild(marketEl);
  doc.body.appendChild(klineEl);
  doc.body.appendChild(canvas);

  const echartsUpdates = [];
  const echarts = {
    getInstanceByDom(node) {
      if (node === marketEl) {
        return {
          getOption: () => ({ xAxis: [{}], yAxis: [{}], series: [{ type: 'candlestick' }] }),
          setOption: (opt, notMerge) => echartsUpdates.push({ node, opt, notMerge }),
        };
      }
      if (node === klineEl) {
        return {
          getOption: () => ({}),
          setOption: () => { throw new Error('must skip asset kline'); },
        };
      }
      return null;
    },
  };

  let chartJsUpdateMode = null;
  const chartJsInstance = {
    options: {
      plugins: { legend: { labels: {} }, tooltip: {} },
      scales: { x: { ticks: {}, grid: {} }, y: { ticks: {}, grid: {} } },
    },
    update(mode) {
      chartJsUpdateMode = mode;
    },
  };
  const Chart = {
    getChart: (el) => (el === canvas ? chartJsInstance : null),
  };

  const count = refreshWorkspaceCharts(doc.body, { echarts, Chart, doc, win });
  assert.equal(count, 2);
  assert.equal(echartsUpdates.length, 1);
  assert.equal(echartsUpdates[0].notMerge, false);
  assert.equal(echartsUpdates[0].opt.series[0].itemStyle.color, '#00c896');
  assert.equal(chartJsInstance.options.plugins.legend.labels.color, '#f4f4f5');
  assert.equal(chartJsInstance.options.scales.y.ticks.color, '#8f8f9b');
  assert.equal(chartJsUpdateMode, 'none');
});

test('toast controller handles auto-dismiss, hover/focus pause, persistent errors, dedupe, and focus restore', () => {
  const { doc, win } = createFakeDom();
  const timers = new Map();
  let nextTimerId = 1;
  const setTimer = (fn, ms) => {
    const id = nextTimerId++;
    timers.set(id, { fn, ms });
    return id;
  };
  const clearTimer = (id) => timers.delete(id);

  const triggerBtn = doc.createElement('button');
  doc.body.appendChild(triggerBtn);
  triggerBtn.focus();

  const toasts = createToastController({ doc, win, defaultDuration: 3000, maxVisible: 2, setTimer, clearTimer });
  const id1 = toasts.show('已保存外观配置', { tone: 'success', dedupeKey: 'save' });
  assert.equal(toasts.size, 1);
  assert.deepEqual(doc.announced, ['已保存外观配置']);

  // Dedupe keeps the same toast ID.
  assert.equal(toasts.show('已保存外观配置', { tone: 'success', dedupeKey: 'save' }), id1);
  assert.equal(toasts.size, 1);

  // Hover pauses timer, mouseleave reschedules.
  const region = doc.body.children.find((n) => n.classList.contains('rwb-toast-region'));
  const toastEl = region.children[0];
  assert.equal(timers.size, 1);
  toastEl.dispatchEvent({ type: 'mouseenter' });
  assert.equal(timers.size, 0);
  toastEl.dispatchEvent({ type: 'mouseleave' });
  assert.equal(timers.size, 1);

  // Persistent error toast does not schedule an auto-dismiss timer.
  const errId = toasts.show('接口超时', { tone: 'error' });
  assert.equal(toasts.size, 2);
  assert.equal(timers.size, 1);

  // Fire timer for success toast -> only error remains.
  const [timerEntry] = [...timers.values()];
  timers.clear();
  timerEntry.fn();
  assert.equal(toasts.size, 1);
  assert.equal(toasts.items[0].id, errId);

  // Manual keyboard close restores focus to previous trigger.
  const errToastEl = region.children[0];
  const closeBtn = errToastEl.children[2];
  closeBtn.focus();
  closeBtn.dispatchEvent({ type: 'click' });
  assert.equal(toasts.size, 0);
  assert.equal(doc.activeElement, triggerBtn);

  toasts.dispose();
});

test('multi-select enhancer renders chips & listbox, syncs native select, and cleans up detached nodes', () => {
  const { doc } = createFakeDom();
  const select = doc.createElement('select');
  select.multiple = true;
  select.setAttribute('aria-label', '选择行业');
  const optA = { value: 'bank', textContent: '银行', selected: true, disabled: false };
  const optB = { value: 'tech', textContent: '科技', selected: false, disabled: false };
  select.options = [optA, optB];
  let changeEvents = 0;
  select.addEventListener('change', () => { changeEvents += 1; });
  doc.body.appendChild(select);

  const enhancer = createMultiSelectEnhancer({ doc });
  assert.equal(enhancer.scan(doc), 1);
  assert.equal(enhancer.size, 1);
  assert.equal(select.classList.contains('rwb-ms-native'), true);

  const wrap = doc.body.children[1];
  const trigger = wrap.children[0];
  const menu = wrap.children[1];
  assert.equal(menu.hidden, true);
  assert.equal(trigger.children[0].children.length, 1); // 1 selected chip

  // Open menu and toggle second option.
  trigger.dispatchEvent({ type: 'click' });
  assert.equal(menu.hidden, false);
  assert.equal(wrap.classList.contains('is-open'), true);
  menu.children[1].dispatchEvent({ type: 'click' });
  assert.equal(optB.selected, true);
  assert.equal(changeEvents, 1);
  assert.equal(trigger.children[0].children.length, 2);

  // Remove first chip via × button.
  const firstChipRemove = trigger.children[0].children[0].children[1];
  firstChipRemove.dispatchEvent({ type: 'click' });
  assert.equal(optA.selected, false);
  assert.equal(changeEvents, 2);
  assert.equal(trigger.children[0].children.length, 1);

  // Escape closes menu and returns focus to trigger.
  doc.dispatchEvent({ type: 'keydown', key: 'Escape', stopPropagation() {} });
  assert.equal(menu.hidden, true);
  assert.equal(doc.activeElement, trigger);

  // Detaching select cleans up widget on next scan.
  select.remove();
  enhancer.scan(doc);
  assert.equal(enhancer.size, 0);
  enhancer.dispose();
});

test('tooltip controller intercepts title, respects exclusions, cancels early pointerout, and clamps viewport', () => {
  const { doc, win } = createFakeDom();
  const timers = new Map();
  let nextId = 1;
  const setTimer = (fn, ms) => {
    const id = nextId++;
    timers.set(id, { fn, ms });
    return id;
  };
  const clearTimer = (id) => timers.delete(id);

  const btn = doc.createElement('button');
  btn.setAttribute('title', '刷新数据');
  btn.rect = { top: 4, bottom: 30, left: 2, right: 42, width: 40, height: 26 };
  const iconChild = doc.createElement('span');
  btn.appendChild(iconChild);

  const dockBtn = doc.createElement('button');
  dockBtn.className = 'rwb-dock-module-btn';
  dockBtn.setAttribute('title', '资产');

  doc.body.appendChild(btn);
  doc.body.appendChild(dockBtn);

  const tooltips = createTooltipController({ doc, win, showDelay: 150, hideDelay: 100, setTimer, clearTimer });
  tooltips.mount();

  // Dock button is excluded so its title stays untouched.
  doc.dispatchEvent({ type: 'pointerover', target: dockBtn });
  assert.equal(dockBtn.getAttribute('title'), '资产');
  assert.equal(timers.size, 0);

  // Early pointerout from child node cancels scheduled show and restores title.
  doc.dispatchEvent({ type: 'pointerover', target: iconChild });
  assert.equal(btn.getAttribute('title'), null);
  assert.equal(btn.dataset.rwbSavedTitle, '刷新数据');
  assert.equal(timers.size, 1);
  doc.dispatchEvent({ type: 'pointerout', target: iconChild, relatedTarget: doc.body });
  assert.equal(timers.size, 0);
  assert.equal(btn.getAttribute('title'), '刷新数据');

  // Full hover -> timer fires -> bubble opens and flips below because top=4 is near viewport edge.
  doc.dispatchEvent({ type: 'pointerover', target: btn });
  const [showTask] = [...timers.values()];
  timers.clear();
  showTask.fn();
  const bubble = doc.body.children.find((n) => n.id === 'rwb-unified-tooltip');
  assert.ok(bubble);
  assert.equal(bubble.hidden, false);
  assert.equal(bubble.textContent, '刷新数据');
  assert.equal(bubble.dataset.placement, 'bottom');
  assert.equal(bubble.style.left, '8px');

  // Escape dismisses tooltip and restores native title.
  doc.dispatchEvent({ type: 'keydown', key: 'Escape' });
  assert.equal(bubble.hidden, true);
  assert.equal(btn.getAttribute('title'), '刷新数据');

  // Pointerdown followed by focusin (mouse click) must NOT resurrect a stuck tooltip.
  doc.dispatchEvent({ type: 'pointerover', target: btn });
  const [showTask2] = [...timers.values()];
  timers.clear();
  showTask2.fn();
  assert.equal(bubble.hidden, false);
  doc.dispatchEvent({ type: 'pointerdown', target: btn });
  assert.equal(bubble.hidden, true);
  doc.dispatchEvent({ type: 'focusin', target: btn });
  assert.equal(bubble.hidden, true);

  // Route hashchange dismisses an active tooltip cleanly.
  doc.dispatchEvent({ type: 'pointerover', target: btn });
  const [showTask3] = [...timers.values()];
  timers.clear();
  showTask3.fn();
  assert.equal(bubble.hidden, false);
  win.dispatchEvent({ type: 'hashchange' });
  assert.equal(bubble.hidden, true);

  tooltips.dispose();
});

test('Step 2 modules are wired in app.mjs, styled in appearance.css, and synced in React charts', () => {
  const appJs = readFileSync(join(UI, 'app.mjs'), 'utf8');
  for (const symbol of [
    'refreshWorkspaceCharts',
    'createToastController',
    'createMultiSelectEnhancer',
    'createTooltipController',
    '__RWB_TOAST__',
  ]) {
    assert.ok(appJs.includes(symbol), `app.mjs must wire ${symbol}`);
  }

  const appearanceCss = readFileSync(join(UI, 'appearance.css'), 'utf8');
  for (const selector of [
    '.rwb-toast-region',
    '.rwb-toast',
    '.rwb-ms-dropdown',
    '.rwb-ms-menu',
    '.rwb-tooltip',
    ":root[data-glass='solid'] :is(.rwb-toast, .rwb-ms-menu, .rwb-tooltip)",
  ]) {
    assert.ok(appearanceCss.includes(selector), `appearance.css must define ${selector}`);
  }

  for (const file of ['AssetWorkspace.tsx', 'FinGPTWorkspace.tsx']) {
    const tsx = readFileSync(join(SRC, file), 'utf8');
    assert.ok(tsx.includes('MutationObserver'), `${file} must observe theme changes`);
    assert.ok(tsx.includes('data-market-color'), `${file} must react to data-market-color`);
  }
  const mktTsx = readFileSync(join(SRC, 'MarketWorkspace.tsx'), 'utf8');
  assert.ok(mktTsx.includes('tone-'), 'MarketWorkspace.tsx must derive up/down styling from CSS market-color tokens');
  assert.equal(mktTsx.includes('echarts.init'), false, 'MarketWorkspace.tsx must not retain legacy ECharts code');
});
