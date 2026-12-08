import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { createConfirmDialog } from '../../app/research_web/ui/confirm-dialog.mjs';
import { createSearchBoxEnhancer } from '../../app/research_web/ui/search-enhance.mjs';
import {
  createTableEnhancer,
  parseTableSortValue,
  serializeTableToTSV,
} from '../../app/research_web/ui/table-enhance.mjs';

const UI = new URL('../../app/research_web/ui/', import.meta.url).pathname;

function createFakeElement(tag = 'div', doc = null) {
  const attrs = new Map();
  const listeners = new Map();
  const classes = new Set();
  const children = [];
  let _text = '';
  const el = {
    tagName: tag.toUpperCase(),
    nodeType: 1,
    ownerDocument: doc,
    parentNode: null,
    isConnected: true,
    dataset: {},
    style: {},
    disabled: false,
    readOnly: false,
    hidden: false,
    open: false,
    value: '',
    colSpan: 1,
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
    get textContent() {
      return _text || children.map((c) => c.textContent).join('');
    },
    set textContent(val) {
      _text = String(val ?? '');
    },
    get children() {
      return children;
    },
    get rows() {
      return children.filter((c) => c.tagName === 'TR');
    },
    get cells() {
      return children.filter((c) => c.tagName === 'TH' || c.tagName === 'TD');
    },
    get tHead() {
      return children.find((c) => c.tagName === 'THEAD') || null;
    },
    get tBodies() {
      return children.filter((c) => c.tagName === 'TBODY');
    },
    get previousElementSibling() {
      if (!el.parentNode) return null;
      const idx = el.parentNode.children.indexOf(el);
      return idx > 0 ? el.parentNode.children[idx - 1] : null;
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
      if (child.parentNode) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = el;
      child.isConnected = el.isConnected;
      children.push(child);
      return child;
    },
    insertBefore(child, ref) {
      if (child.parentNode) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = el;
      child.isConnected = el.isConnected;
      const pos = ref ? children.indexOf(ref) : -1;
      if (pos >= 0) children.splice(pos, 0, child);
      else children.push(child);
      return child;
    },
    remove() {
      if (el.parentNode) {
        const idx = el.parentNode.children.indexOf(el);
        if (idx >= 0) el.parentNode.children.splice(idx, 1);
      }
      el.parentNode = null;
      el.isConnected = false;
    },
    showModal() {
      el.open = true;
    },
    close() {
      el.open = false;
    },
    focus() {
      if (doc) doc.activeElement = el;
    },
    blur() {
      if (doc && doc.activeElement === el) doc.activeElement = doc.body;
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
        try { ev.target = el; } catch { /* read-only on native Event */ }
      }
      if (typeof ev.preventDefault !== 'function') ev.preventDefault = () => {};
      if (typeof ev.stopPropagation !== 'function') ev.stopPropagation = () => {};
      for (const fn of [...(listeners.get(ev.type) || [])]) fn(ev);
      return true;
    },
    matches(sel) {
      return sel.split(',').map((s) => s.trim()).some((part) => {
        if (!part) return false;
        if (part.includes(':not(')) {
          const base = part.split(':not(')[0];
          if (base && el.tagName.toLowerCase() !== base.toLowerCase()) return false;
          const negs = [...part.matchAll(/:not\(([^)]+)\)/g)].map((m) => m[1]);
          return negs.every((n) => !el.matches(n));
        }
        const tagClass = part.match(/^([a-z0-9-]+)\.([a-z0-9_-]+)$/i);
        if (tagClass) {
          return el.tagName.toLowerCase() === tagClass[1].toLowerCase() && classes.has(tagClass[2]);
        }
        const tagAttr = part.match(/^([a-z0-9-]+)\[([^\]=]+)(?:=(.+))?\]$/i);
        if (tagAttr) {
          if (el.tagName.toLowerCase() !== tagAttr[1].toLowerCase()) return false;
          const actual = el.getAttribute(tagAttr[2]);
          if (tagAttr[3] === undefined) return actual !== null;
          return actual === tagAttr[3].replace(/^["']|["']$/g, '');
        }
        if (part.startsWith('.')) return classes.has(part.slice(1));
        if (part.startsWith('#')) return el.id === part.slice(1);
        if (part.startsWith('[') && part.endsWith(']')) {
          const inner = part.slice(1, -1);
          const contains = inner.match(/^([^=~*]+)\*="([^"]+)"$/);
          if (contains) return String(el.getAttribute(contains[1]) || '').includes(contains[2]);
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
    querySelector(sel) {
      return el.querySelectorAll(sel)[0] || null;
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

function createFakeDoc() {
  const doc = {
    activeElement: null,
    body: null,
    createElement(tag) {
      return createFakeElement(tag, doc);
    },
    querySelectorAll(sel) {
      return doc.body.querySelectorAll(sel);
    },
    querySelector(sel) {
      return doc.body.querySelector(sel);
    },
  };
  doc.body = createFakeElement('body', doc);
  return doc;
}

test('full-site international market-color tokens flip --color-up/down and market.css has no hardcoded overrides', () => {
  const appearanceCss = readFileSync(join(UI, 'appearance.css'), 'utf8');
  const intlBlock = appearanceCss.match(/:root\[data-market-color='intl'\]\s*\{([^}]*)\}/);
  assert.ok(intlBlock, 'appearance.css must define :root[data-market-color="intl"]');
  for (const prop of ['--market-up:', '--market-down:', '--color-up:', '--color-down:', '--color-up-soft:', '--color-down-soft:']) {
    assert.ok(intlBlock[1].includes(prop), `intl market-color block must override ${prop}`);
  }

  const marketCss = readFileSync(join(UI, 'market.css'), 'utf8');
  assert.equal(marketCss.includes('prefers-color-scheme'), false, 'market.css must not override explicit theme with prefers-color-scheme');
  assert.equal(marketCss.includes('--market-up:'), false, 'market.css must inherit --market-up from :root');
  assert.equal(marketCss.includes('--market-down:'), false, 'market.css must inherit --market-down from :root');
  assert.ok(
    marketCss.includes('.market-state-pill.active { color: var(--color-success'),
    '.market-state-pill.active must use semantic --color-success rather than --market-down',
  );
});

test('confirmDialog infers danger tone, focuses cancel safely, restores focus, and serializes calls', async () => {
  const doc = createFakeDoc();
  const originBtn = doc.createElement('button');
  doc.body.appendChild(originBtn);
  originBtn.focus();

  const modal = createConfirmDialog({ doc });
  const p1 = modal.confirm('移除此连接？');
  const p2 = modal.confirm('确认继续执行？');

  await Promise.resolve();
  const dialog = doc.body.querySelector('dialog');
  assert.ok(dialog);
  assert.equal(modal.isOpen, true);
  assert.equal(dialog.dataset.tone, 'danger');
  const cancelBtn = dialog.querySelector('.rwb-confirm-cancel');
  const okBtn = dialog.querySelector('.rwb-confirm-ok');
  assert.equal(doc.activeElement, cancelBtn, 'danger dialog should focus Cancel by default');

  // Escape stops propagation and cancels first confirmation.
  let stopped = false;
  dialog.dispatchEvent({ type: 'keydown', key: 'Escape', stopPropagation() { stopped = true; } });
  assert.equal(stopped, true);
  assert.equal(await p1, false);

  // Second queued confirmation opens with default tone & focuses Confirm button.
  await Promise.resolve();
  assert.equal(dialog.dataset.tone, 'default');
  assert.equal(doc.activeElement, okBtn);
  okBtn.dispatchEvent({ type: 'click' });
  assert.equal(await p2, true);
  assert.equal(doc.activeElement, originBtn);

  modal.dispose();
});

test('searchBoxEnhancer adds clear button, syncs has-value, handles Escape, and skips bare input wrappers', () => {
  const doc = createFakeDoc();
  const wrap = doc.createElement('div');
  wrap.className = 'rwb-search-box';
  const input = doc.createElement('input');
  input.setAttribute('type', 'search');
  wrap.appendChild(input);

  // Bare input carrying a search class directly must NOT get a child button appended to it.
  const bareInput = doc.createElement('input');
  bareInput.className = 'rwb-news-search';
  doc.body.appendChild(wrap);
  doc.body.appendChild(bareInput);

  const enhancer = createSearchBoxEnhancer({ doc });
  assert.equal(enhancer.scan(doc), 2);
  assert.equal(bareInput.children.length, 0);

  const clearBtn = wrap.querySelector('.rwb-search-clear-btn');
  assert.ok(clearBtn);
  assert.equal(clearBtn.hidden, true);

  let inputEvents = 0;
  input.addEventListener('input', () => { inputEvents += 1; });
  input.value = '茅台';
  input.dispatchEvent({ type: 'input' });
  assert.equal(wrap.classList.contains('has-value'), true);
  assert.equal(clearBtn.hidden, false);

  // First Escape clears text and stops propagation.
  let stopped = false;
  input.focus();
  input.dispatchEvent({ type: 'keydown', key: 'Escape', stopPropagation() { stopped = true; } });
  assert.equal(stopped, true);
  assert.equal(input.value, '');
  assert.equal(wrap.classList.contains('has-value'), false);
  assert.equal(clearBtn.hidden, true);
  assert.ok(inputEvents >= 2);

  // Second Escape when empty blurs the input cleanly.
  input.dispatchEvent({ type: 'keydown', key: 'Escape' });
  assert.equal(doc.activeElement, doc.body);

  enhancer.dispose();
});

test('tableEnhancer parses financial values, sorts columns with empty rows pinned at bottom, and exports TSV', async () => {
  assert.equal(parseTableSortValue('+3.45%').value, 3.45);
  assert.equal(parseTableSortValue('12.5亿').value, 1.25e9);
  assert.equal(parseTableSortValue('8,000万').value, 8e7);
  assert.equal(parseTableSortValue('¥1,502.00').value, 1502);
  assert.equal(parseTableSortValue('—').kind, 'empty');

  const doc = createFakeDoc();
  const host = doc.createElement('div');
  const table = doc.createElement('table');
  table.className = 'market-table';
  const thead = doc.createElement('thead');
  const htr = doc.createElement('tr');
  const thName = doc.createElement('th'); thName.textContent = '名称';
  const thCap = doc.createElement('th'); thCap.textContent = '总市值';
  htr.appendChild(thName); htr.appendChild(thCap);
  thead.appendChild(htr);

  const tbody = doc.createElement('tbody');
  const makeRow = (name, cap) => {
    const tr = doc.createElement('tr');
    const td1 = doc.createElement('td'); td1.textContent = name;
    const td2 = doc.createElement('td'); td2.textContent = cap;
    tr.appendChild(td1); tr.appendChild(td2);
    return tr;
  };
  tbody.appendChild(makeRow('标的A', '800万'));
  tbody.appendChild(makeRow('标的B', '—'));
  tbody.appendChild(makeRow('标的C', '2.5亿'));
  table.appendChild(thead);
  table.appendChild(tbody);
  host.appendChild(table);
  doc.body.appendChild(host);

  let copiedText = '';
  let toastMsg = '';
  const enhancer = createTableEnhancer({
    doc,
    clipboard: { writeText: async (text) => { copiedText = text; } },
    onCopied: (msg) => { toastMsg = msg; },
  });
  assert.equal(enhancer.scan(doc), 1);

  // First click on numeric column sorts descending; '—' stays pinned at bottom.
  thCap.dispatchEvent({ type: 'click' });
  assert.equal(thCap.getAttribute('aria-sort'), 'descending');
  assert.deepEqual(
    tbody.rows.map((r) => r.cells[0].textContent),
    ['标的C', '标的A', '标的B'],
  );

  // Second click sorts ascending; '—' still stays pinned at bottom.
  thCap.dispatchEvent({ type: 'click' });
  assert.equal(thCap.getAttribute('aria-sort'), 'ascending');
  assert.deepEqual(
    tbody.rows.map((r) => r.cells[0].textContent),
    ['标的A', '标的C', '标的B'],
  );

  // Third click restores original order.
  thCap.dispatchEvent({ type: 'click' });
  assert.equal(thCap.getAttribute('aria-sort'), 'none');
  assert.deepEqual(
    tbody.rows.map((r) => r.cells[0].textContent),
    ['标的A', '标的B', '标的C'],
  );

  // Copy button serializes TSV cleanly and triggers Toast callback.
  const copyBtn = host.querySelector('.rwb-table-copy-btn');
  assert.ok(copyBtn);
  copyBtn.dispatchEvent({ type: 'click' });
  await Promise.resolve();
  assert.equal(copiedText, serializeTableToTSV(table));
  assert.ok(copiedText.includes('名称\t总市值\n标的A\t800万'));
  assert.match(toastMsg, /TSV/);

  // When a preceding toolbar exists (e.g. .asset-wl-toolbar), copy button docks there cleanly instead of overlapping thead.
  const section = doc.createElement('section');
  const toolbar = doc.createElement('div');
  toolbar.className = 'asset-wl-toolbar';
  const host2 = doc.createElement('div');
  const table2 = doc.createElement('table');
  table2.className = 'asset-wl-table';
  const th2 = doc.createElement('thead');
  const htr2 = doc.createElement('tr');
  const hcell2 = doc.createElement('th'); hcell2.textContent = '代码';
  htr2.appendChild(hcell2); th2.appendChild(htr2);
  const tb2 = doc.createElement('tbody');
  tb2.appendChild(makeRow('000858.SZ', '76.59'));
  table2.appendChild(th2); table2.appendChild(tb2);
  host2.appendChild(table2);
  section.appendChild(toolbar);
  section.appendChild(host2);
  doc.body.appendChild(section);
  enhancer.scan(doc);
  const dockedBtn = toolbar.querySelector('.rwb-table-copy-btn');
  assert.ok(dockedBtn, 'copy button should dock into preceding .asset-wl-toolbar');
  assert.equal(dockedBtn.classList.contains('is-docked'), true);
  assert.equal(host2.querySelector('.rwb-table-copy-btn'), null);

  enhancer.dispose();
});

test('app.mjs, aihot.mjs, and appearance.css wire confirm dialog, search box, table tools, Toast, and Cmd+, shortcut', () => {
  const appJs = readFileSync(join(UI, 'app.mjs'), 'utf8');
  assert.equal(appJs.includes('window.confirm('), false, 'app.mjs must not call blocking window.confirm()');
  for (const marker of [
    'createConfirmDialog',
    '__RWB_CONFIRM__',
    'createSearchBoxEnhancer',
    'createTableEnhancer',
    "event.key === ','",
    'wl-create',
    'wl-add-',
  ]) {
    assert.ok(appJs.includes(marker), `app.mjs must include ${marker}`);
  }

  const aihotJs = readFileSync(join(UI, 'aihot.mjs'), 'utf8');
  assert.ok(aihotJs.includes('__RWB_TOAST__'), 'aihot.mjs copy must emit Toast feedback');

  const appearanceCss = readFileSync(join(UI, 'appearance.css'), 'utf8');
  for (const marker of [
    'dialog.rwb-confirm-dialog',
    'dialog.aihot-outline-dialog',
    '.rwb-search-clear-btn',
    ':is(:focus-within, .has-value)',
    '.rwb-table-copy-btn',
    'th.rwb-th-sortable',
    'content-visibility: auto',
    ':where(#app .app-shell #main) :where(',
  ]) {
    assert.ok(appearanceCss.includes(marker), `appearance.css must include ${marker}`);
  }
  assert.equal(
    appearanceCss.includes(') tbody td,\n#app .app-shell #main :is('),
    false,
    'table defaults must use zero-specificity :where() so tone-up/tone-down and column alignment classes always win',
  );
});
