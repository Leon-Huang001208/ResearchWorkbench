import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { createPluginWorkspace } from '../../app/research_web/ui/plugins-workspace.mjs';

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

function createDomShim() {
  const listeners = Symbol('listeners');
  const matchSimple = (el, partSel) => {
    if (!el || el.nodeType !== 1) return false;
    const parts = partSel.match(
      /(:not\([^)]+\)|\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g,
    );
    if (!parts) return false;
    return parts.every((p) => {
      if (p.startsWith(':not(')) {
        const inner = p.slice(5, -1);
        return !matchSimple(el, inner);
      }
      if (p.startsWith('#')) return el.getAttribute('id') === p.slice(1);
      if (p.startsWith('.')) {
        return (el.getAttribute('class') || '').split(/\s+/).includes(p.slice(1));
      }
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
  const matchesSelector = (el, sel) => {
    const groups = String(sel)
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    return groups.some((group) => {
      const tokens = group.split(/\s+/).filter(Boolean);
      if (!tokens.length) return false;
      if (!matchSimple(el, tokens[tokens.length - 1])) return false;
      let cur = el.parentNode;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
        while (cur && !matchSimple(cur, tokens[i])) cur = cur.parentNode;
        if (!cur) return false;
        cur = cur.parentNode;
      }
      return true;
    });
  };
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
    addEventListener(type, fn) {
      if (!this[listeners].has(type)) this[listeners].set(type, new Set());
      this[listeners].get(type).add(fn);
    }
    removeEventListener(type, fn) {
      this[listeners].get(type)?.delete(fn);
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      let cur = this;
      while (cur) {
        event.currentTarget = cur;
        for (const fn of [...(cur[listeners].get(event.type) || [])]) fn.call(cur, event);
        if (!event.bubbles || event._stopped) break;
        cur = cur.parentNode;
      }
      return !event.defaultPrevented;
    }
    get textContent() {
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(v) {
      this.childNodes.forEach((c) => {
        c.parentNode = null;
      });
      this.childNodes = [];
      if (v !== '' && v != null) this.appendChild(new Text(String(v)));
    }
  }
  class Text extends Node {
    constructor(data) {
      super(3);
      this.data = String(data);
    }
    get nodeValue() {
      return this.data;
    }
    set nodeValue(v) {
      this.data = String(v);
    }
    get textContent() {
      return this.data;
    }
    set textContent(v) {
      this.data = String(v);
    }
  }
  class Comment extends Node {
    constructor(data) {
      super(8);
      this.data = String(data);
    }
    get textContent() {
      return '';
    }
  }
  class Element extends Node {
    constructor(tagName) {
      super(1);
      this.tagName = String(tagName).toUpperCase();
      this.nodeName = this.tagName;
      this._attrs = new Map();
      this.style = {};
      this.dataset = new Proxy(
        {},
        {
          get: (_, k) =>
            this._attrs.get(
              `data-${String(k).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`,
            ),
          set: (_, k, v) => {
            this._attrs.set(
              `data-${String(k).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`,
              String(v),
            );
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
      return { left: 0, top: 0, width: 120, height: 32, right: 120, bottom: 32 };
    }
  }
  class HTMLElement extends Element {}
  class HTMLDialogElement extends HTMLElement {
    constructor(tag = 'dialog') {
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
    constructor(tag = 'input') {
      super(tag);
      this._value = '';
      this._checked = false;
      this.files = [];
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
    constructor(tag = 'select') {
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
  class Event {
    constructor(type, init = {}) {
      this.type = type;
      this.bubbles = Boolean(init.bubbles);
      this.cancelable = Boolean(init.cancelable);
      this.defaultPrevented = false;
      this._stopped = false;
    }
    preventDefault() {
      this.defaultPrevented = true;
    }
    stopPropagation() {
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
    if (t === 'iframe') return new HTMLIFrameElement('iframe');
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
    Node,
    Element,
    HTMLElement,
    HTMLDialogElement,
    HTMLInputElement,
    HTMLSelectElement,
    HTMLButtonElement,
    HTMLIFrameElement,
    Text,
    Comment,
    Event,
    MouseEvent,
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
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
  const keys = [
    'window',
    'document',
    'Node',
    'Element',
    'HTMLElement',
    'HTMLDialogElement',
    'HTMLInputElement',
    'HTMLSelectElement',
    'HTMLButtonElement',
    'HTMLIFrameElement',
    'Text',
    'Comment',
    'Event',
    'MouseEvent',
    'requestAnimationFrame',
    'cancelAnimationFrame',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
  }
  let handle = null;
  try {
    const shell = await import(pathToFileURL(shellDistEntry).href);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'plugins-react-test' });
    await flush();
    await run({ shell, container, documentObj, windowObj, handle });
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
}

test('PluginsSettingsTab source, SettingsWorkbench wiring, CSS, and legacy guard obey UI_STANDARDS and isolation contracts', () => {
  const tabSrc = readText('app/research_web/ui_frontend/src/PluginsSettingsTab.tsx');
  const settingsSrc = readText('app/research_web/ui_frontend/src/SettingsWorkbench.tsx');
  const legacySrc = readText('app/research_web/ui/plugins-workspace.mjs');
  const appSrc = readText('app/research_web/ui/app.mjs');
  const cssRaw = readText('app/research_web/ui_frontend/src/styles/settings-panel.css');
  const css = cssRaw.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero dangerouslySetInnerHTML, zero raw <svg>, zero status dots
  assert.doesNotMatch(tabSrc, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(tabSrc, /<svg\b/i);
  assert.doesNotMatch(tabSrc, /rwb-sp-dot/);

  // Uses standard components.tsx primitives & ShellIcon
  for (const sym of [
    'Badge',
    'Button',
    'CopyableCode',
    'GlassModal',
    'RefreshButton',
    'SecretInput',
    'SegmentedControl',
    'StateView',
    'StatusBanner',
    'TightSelect',
    'ShellIcon',
  ]) {
    assert.ok(tabSrc.includes(sym), `PluginsSettingsTab.tsx must use ${sym}`);
  }

  // SettingsWorkbench renders native PluginsSettingsTab without legacy pluginHostRef
  assert.match(settingsSrc, /<PluginsSettingsTab\s+currentAccount=\{account\}\s*\/>/);
  assert.doesNotMatch(settingsSrc, /pluginHostRef/);

  // Legacy plugins-workspace.mjs ignores React-owned [data-rwb-react-plugins]
  assert.match(legacySrc, /\[data-plugin-workspace\]:not\(\[data-rwb-react-plugins\]\)/);
  assert.match(appSrc, /\[data-rwb-react-plugins\]/);

  // Runtime test: createPluginWorkspace.sync() never overwrites React-owned node
  const reactNode = {
    isConnected: true,
    innerHTML: '<div id="react-owned">keep</div>',
    hasAttribute: (attr) => attr === 'data-plugin-workspace' || attr === 'data-rwb-react-plugins',
    contains: () => true,
  };
  const fakeRoot = {
    querySelector: (sel) => (sel.includes(':not([data-rwb-react-plugins])') ? null : reactNode),
    addEventListener() {},
  };
  const legacyWs = createPluginWorkspace({
    root: fakeRoot,
    fetcher: async () => {
      throw new Error('legacy fetcher must not run when only React plugins tab is mounted');
    },
  });
  legacyWs.sync();
  assert.equal(reactNode.innerHTML, '<div id="react-owned">keep</div>');

  // CSS token strictness: zero bare px > 3px and zero bare hex
  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `Unexpected bare px > 3px: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `Unexpected bare hex literals: ${bareHex.join(', ')}`);
  assert.match(css, /\.rwb-sp-plugins\[data-rwb-react-plugins='true'\] \.rwb-sp-card\s*\{[^}]*border:\s*0/s);
  assert.match(css, /\.rwb-sp-plugins\[data-rwb-react-plugins='true'\] \.rwb-sp-plugin-inventory-card\s*\{[^}]*overflow:\s*visible/s);
  assert.match(css, /\.rwb-sp-plugins select:not\(\.rwb-sr-only\)\s*\{/);
  assert.doesNotMatch(css, /\.rwb-sp-plugins select\s*\{/);

  const skillsCss = readText('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css').replace(/\/\*[\s\S]*?\*\//g, '');
  assert.doesNotMatch(skillsCss, /\.rwb-skills-workspace \.plugin-detail\s*,/);
  assert.match(skillsCss, /\.rwb-skills-workspace \.plugin-workspace:not\(\[data-rwb-react-plugins='true'\]\) \.plugin-detail/);
  const skillsTsx = readText('app/research_web/ui_frontend/src/SkillsWorkspace.tsx');
  assert.match(skillsTsx, /className="rwb-button"[\s\S]{0,120}href=\{sanitizeHref\('#\/settings\/plugins'\)\}/);
});

test('PluginsSettingsTab: mutually-exclusive skeleton, XSS safety, component support table, permissions, lifecycle, and GlassModal uninstall', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const digestA = 'a'.repeat(64);
    const digestB = 'b'.repeat(64);
    const requests = [];
    let releaseInitialLoad;
    const initialLoadGate = new Promise((resolve) => {
      releaseInitialLoad = resolve;
    });
    let items = [
      {
        digest: digestA,
        name: '<script>unsafe</script>',
        version: '1.0.0',
        enabled: false,
        review: null,
        permissions: ['skills:read', 'fs:temp'],
        components: [
          {
            kind: 'skill',
            key: 'read',
            support: 'limited',
            ready: false,
            reason: 'native_discovery_pending',
          },
          {
            kind: 'hook',
            key: 'http',
            support: 'unsupported',
            ready: false,
            reason: 'unsupported_event',
          },
        ],
        file_inventory: [
          { path: 'manifest.json', bytes: '<img src=x onerror=alert(9)>', sha256: 'deadbeef' },
        ],
      },
      {
        digest: digestB,
        name: '<script>unsafe</script>',
        version: '0.9.0',
        enabled: true,
        review: { digest: digestB },
        permissions: ['skills:read'],
        components: [],
        file_inventory: [],
      },
    ];

    const fetcher = async (url, opts = {}) => {
      const pathStr = String(url);
      const body = typeof opts.body === 'string' ? JSON.parse(opts.body) : undefined;
      requests.push({ path: pathStr, method: opts.method || 'GET', body });
      if (pathStr === '/api/research/plugins' && (!opts.method || opts.method === 'GET')) {
        await initialLoadGate;
        return { ok: true, json: async () => ({ items }) };
      }
      if (pathStr === '/api/research/sessions') {
        return { ok: true, json: async () => ({ items: [{ id: 's1', title: 'Session 1' }] }) };
      }
      if (pathStr.endsWith('/review')) {
        items = items.map((r) => (r.digest === digestA ? { ...r, review: { digest: digestA } } : r));
        return { ok: true, json: async () => ({ status: 'reviewed' }) };
      }
      if (pathStr.endsWith('/enable')) {
        items = items.map((r) => ({ ...r, enabled: r.digest === digestA }));
        return { ok: true, json: async () => ({ status: 'enabled' }) };
      }
      if (pathStr.endsWith('/disable')) {
        items = items.map((r) => (r.digest === digestA ? { ...r, enabled: false } : r));
        return { ok: true, json: async () => ({ status: 'disabled' }) };
      }
      if (opts.method === 'DELETE') {
        items = items.filter((r) => r.digest !== digestA);
        return { ok: true, json: async () => ({ status: 'deleted' }) };
      }
      return { ok: true, json: async () => ({ items: [] }) };
    };

    handle.render({ children: h(shell.PluginsSettingsTab, { currentAccount: null, fetcher }) });
    await flush();

    // Mutually-exclusive skeleton shown during first load
    const skel = container.querySelector('.rwb-state[data-variant="loading"]');
    assert.ok(skel, 'Initial load must show StateView loading skeleton');
    assert.equal(skel.getAttribute('data-loading-layout'), 'split');
    assert.equal(container.querySelector('[data-plugin-section="inventory"]'), null);

    releaseInitialLoad();
    await flush(10);

    // Skeleton gone, real content rendered
    assert.equal(container.querySelector('.rwb-state[data-variant="loading"]'), null);
    assert.ok(container.querySelector('[data-plugin-section="inventory"]'));

    // XSS safety: no <script> or <img> element injected, text preserved safely
    assert.equal(container.querySelector('script'), null);
    assert.equal(container.querySelector('img'), null);
    assert.ok(container.textContent.includes('<script>unsafe</script>'));
    assert.ok(container.textContent.includes('<img src=x onerror=alert(9)>'));

    // Component support table: pending/unsupported never marked loaded
    const reasons = [...container.querySelectorAll('[data-plugin-reason]')].map((n) =>
      n.getAttribute('data-plugin-reason'),
    );
    assert.deepEqual(reasons, ['native_discovery_pending', 'unsupported_event']);
    assert.equal(container.textContent.includes('Host 已加载并授权'), false);

    // Permissions unchecked by default -> review disabled
    const grantBoxes = container.querySelectorAll('input[data-plugin-grant]');
    assert.equal(grantBoxes.length, 2);
    assert.equal(grantBoxes[0].checked, false);
    assert.equal(grantBoxes[1].checked, false);
    assert.equal(container.querySelector('[data-plugin-action="review"]').disabled, true);

    // Select all grants -> review enabled -> POST sorted permissions
    getReactProps(container.querySelector('[data-plugin-action="select-grants"]')).onClick();
    await flush();
    assert.equal(container.querySelector('[data-plugin-action="review"]').disabled, false);

    getReactProps(container.querySelector('[data-plugin-action="review"]')).onClick();
    await flush(10);
    const reviewReq = requests.find((r) => r.path.endsWith('/review'));
    assert.deepEqual(reviewReq.body, { permissions: ['fs:temp', 'skills:read'] });

    // Because digestB of same plugin is enabled, button label shows rollback
    const enableBtn = container.querySelector('[data-plugin-action="enable"]');
    assert.match(enableBtn.textContent, /回滚到此已审版本/);
    assert.equal(enableBtn.disabled, false);

    // Enable -> Disable -> Uninstall via GlassModal
    getReactProps(enableBtn).onClick();
    await flush(10);
    assert.ok(requests.some((r) => r.path === `/api/research/plugins/${digestA}/enable`));

    getReactProps(container.querySelector('[data-plugin-action="disable"]')).onClick();
    await flush(10);
    assert.ok(requests.some((r) => r.path === `/api/research/plugins/${digestA}/disable`));

    // Uninstall opens GlassModal, does NOT immediately DELETE
    getReactProps(container.querySelector('[data-plugin-action="uninstall"]')).onClick();
    await flush();
    assert.equal(
      requests.some((r) => r.method === 'DELETE'),
      false,
      'DELETE must wait for GlassModal confirmation',
    );
    const confirmBtn = container.querySelector('[data-plugin-action="uninstall-confirm"]');
    assert.ok(confirmBtn, 'GlassModal must render uninstall confirm button');
    getReactProps(confirmBtn).onClick();
    await flush(10);
    assert.ok(
      requests.some((r) => r.method === 'DELETE' && r.path === `/api/research/plugins/${digestA}`),
    );
  });
});

test('PluginsSettingsTab: filtered selection integrity targets displayed plugin, and silent reload keeps content mounted', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const items = [1, 2, 3, 4].map((n) => ({
      digest: String(n).repeat(64).slice(0, 64),
      name: `plugin-${n}`,
      version: '1.0.0',
      enabled: false,
      review: { digest: String(n).repeat(64).slice(0, 64) },
      permissions: [`perm-${n}`],
      components: [],
      file_inventory: [],
    }));
    const requests = [];
    const fetcher = async (url, opts = {}) => {
      const p = String(url);
      requests.push({ path: p, method: opts.method || 'GET' });
      if (p === '/api/research/plugins') return { ok: true, json: async () => ({ items }) };
      return { ok: true, json: async () => ({ items: [] }) };
    };

    handle.render({ children: h(shell.PluginsSettingsTab, { currentAccount: null, fetcher }) });
    await flush(10);

    // Filter bar sits outside [data-plugin-section="inventory"]
    const filterEl = container.querySelector('[data-plugin-section="filter"]');
    const invEl = container.querySelector('[data-plugin-section="inventory"]');
    assert.ok(filterEl && invEl && !invEl.contains(filterEl));

    // Type 'plugin-2' -> selection switches to plugin-2
    const filterInput = container.querySelector('[data-plugin-filter]');
    getReactProps(filterInput).onChange({ target: { value: 'plugin-2' } });
    await flush();
    assert.match(container.querySelector('.plugin-detail h3').textContent, /plugin-2/);

    // Uninstall -> confirm must DELETE plugin-2 (NOT hidden plugin-1)
    getReactProps(container.querySelector('[data-plugin-action="uninstall"]')).onClick();
    await flush();
    getReactProps(container.querySelector('[data-plugin-action="uninstall-confirm"]')).onClick();
    await flush(10);
    const delReq = requests.find((r) => r.method === 'DELETE');
    assert.ok(delReq?.path.includes(items[1].digest), `Expected DELETE for plugin-2, got ${delReq?.path}`);

    // Zero-match filter shows calm empty state + clear-filter restores
    getReactProps(container.querySelector('[data-plugin-filter]')).onChange({
      target: { value: 'nonexistent-xyz' },
    });
    await flush();
    assert.match(container.textContent, /未找到匹配「nonexistent-xyz」的插件或工具/);
    getReactProps(container.querySelector('[data-plugin-action="clear-filter"]')).onClick();
    await flush();
    assert.match(container.querySelector('.plugin-detail h3').textContent, /plugin-1/);

    // Reload keeps inventory mounted (silent refresh, no skeleton flash)
    getReactProps(container.querySelector('[data-plugin-action="reload"]')).onClick();
    assert.equal(container.querySelector('.rwb-state[data-variant="loading"]'), null);
    assert.ok(container.querySelector('[data-plugin-section="inventory"]'));
    await flush(10);
  });
});

test('PluginsSettingsTab: server mode approvals, consumer RBAC, local MCP blocking, secret clearing, admin queue, and stale scope cancellation', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const sharedDigest = 'a'.repeat(64);
    const personalDigest = 'b'.repeat(64);
    const endpoint = 'https://seek-alpha.cn/mcp/rpc';
    const requests = [];
    const logged = [];
    let pendingCall = true;
    let releaseSlowShared = null;
    let holdNextShared = false;

    const sharedPlugin = {
      digest: sharedDigest,
      name: 'shared-mcp-plugin',
      version: '1.0.0',
      enabled: true,
      review: { digest: sharedDigest },
      permissions: [],
      components: [
        {
          kind: 'mcp',
          key: 'seek',
          support: 'supported',
          ready: false,
          reason: 'native_preview_confirmation_required',
          selection: { server_version: '1.0.0', remote_index: 0 },
          credential_support: { resource: endpoint, slot: 'static_bearer' },
        },
        {
          kind: 'mcp',
          key: 'blocked-local',
          support: 'unsupported',
          ready: false,
          sandbox_available: false,
          reason: 'mcp_managed_local_process_isolation_required',
          selection: { package_index: 0 },
        },
      ],
      file_inventory: [],
    };
    const personalPlugin = {
      digest: personalDigest,
      name: 'personal-mcp-plugin',
      version: '2.0.0',
      enabled: false,
      review: { digest: personalDigest },
      permissions: [],
      components: [
        {
          kind: 'mcp',
          key: 'personal-comp',
          support: 'supported',
          ready: false,
          selection: { server_version: '2.0.0', remote_index: 0 },
        },
      ],
      file_inventory: [],
    };

    const fetcher = async (url, opts = {}) => {
      const p = String(url);
      const body = typeof opts.body === 'string' ? JSON.parse(opts.body) : undefined;
      requests.push({ path: p, method: opts.method || 'GET', body, headers: opts.headers });
      if (p === '/api/server/plugins/shared') {
        if (holdNextShared) {
          holdNextShared = false;
          // Simulate a slow in-flight shared request that resolves AFTER scope switches to personal
          await new Promise((resolve) => {
            releaseSlowShared = resolve;
          });
        }
        return { ok: true, json: async () => ({ items: [sharedPlugin] }) };
      }
      if (p === '/api/server/plugins/personal') {
        return { ok: true, json: async () => ({ items: [personalPlugin] }) };
      }
      if (p === '/api/research/plugins') {
        return { ok: true, json: async () => ({ items: [], deferred_updates: { a: true } }) };
      }
      if (p === '/api/research/sessions') {
        return { ok: true, json: async () => ({ items: [{ id: 'session-1', title: 'Own session' }] }) };
      }
      if (p === '/api/server/plugins/reviews/pending') {
        return {
          ok: true,
          json: async () => ({
            items: [{ id: 'rev-1', owner: 'alice', component: 'seek', snapshot: { sha: 'xyz' } }],
          }),
        };
      }
      if (p === '/api/server/plugins/reviews/rev-1/approve') {
        return { ok: true, json: async () => ({ status: 'approved' }) };
      }
      if (p.endsWith('/approvals')) {
        return {
          ok: true,
          json: async () => ({
            items: pendingCall
              ? [
                  {
                    id: 'approval-1',
                    session_id: 'session-1',
                    tool_name: '<unsafe-tool>',
                    version: '1.0.0',
                    status: 'pending',
                  },
                ]
              : [],
          }),
        };
      }
      if (p.endsWith('/decide')) {
        pendingCall = false;
        return { ok: true, json: async () => ({ status: body.approve ? 'approved' : 'denied' }) };
      }
      if (p.endsWith('/credential-save')) {
        return { ok: true, json: async () => ({ configured: true, resource: endpoint, slot: 'static_bearer' }) };
      }
      return { ok: true, json: async () => ({ status: 'ok' }) };
    };

    // 1. Consumer (non-admin) mode check
    handle.render({
      children: h(shell.PluginsSettingsTab, {
        currentAccount: { id: 'user-42', username: 'bob', role: 'user' },
        fetcher,
        logger: (...args) => logged.push(args),
      }),
    });
    await flush(10);

    // Non-admin has no import/review/uninstall/pending admin queue, but has refresh-runtime + deferred banner
    assert.equal(container.querySelector('[data-plugin-import]'), null);
    assert.equal(container.querySelector('[data-plugin-action="review"]'), null);
    assert.equal(container.querySelector('[data-plugin-action="uninstall"]'), null);
    assert.equal(container.querySelector('[data-plugin-section="pending"]'), null);
    assert.ok(container.querySelector('[data-plugin-action="refresh-runtime"]'));
    assert.match(container.textContent, /仅管理员可导入、审核和分发插件/);
    assert.match(container.textContent, /插件更新等待当前 MCP 安全停用与空闲激活/);

    // Switch to blocked-local MCP component -> preview/probe/enable disabled
    const mcpSelect = container.querySelector('select[data-plugin-mcp]');
    getReactProps(mcpSelect).onChange({ target: { value: 'blocked-local' } });
    await flush();
    for (const action of ['mcp-preview', 'mcp-probe', 'mcp-enable']) {
      assert.equal(
        container.querySelector(`[data-plugin-action="${action}"]`).disabled,
        true,
        `${action} must be disabled for blocked local MCP`,
      );
    }

    // Switch back to remote 'seek' MCP component
    getReactProps(container.querySelector('select[data-plugin-mcp]')).onChange({
      target: { value: 'seek' },
    });
    await flush();

    // Personal credential submission: clears secret synchronously before await and never stores/logs it
    const credForm = container.querySelector('[data-plugin-credential]');
    const tokenInput = credForm.querySelector('input[name="token"]');
    tokenInput.value = 'super-secret-bearer-token';
    getReactProps(credForm).onSubmit({
      preventDefault() {},
      currentTarget: credForm,
    });
    assert.equal(tokenInput.value, '', 'secret input must wipe synchronously before await');
    await flush(10);
    const saveReq = requests.find((r) => r.path.endsWith('/credential-save'));
    assert.equal(saveReq.path, `/api/server/plugins/mcp/${sharedDigest}/seek/credential-save`);
    assert.equal(saveReq.headers['X-RWB-Page-User'], 'user-42');
    assert.deepEqual(saveReq.body, {
      resource: endpoint,
      slot: 'static_bearer',
      token: 'super-secret-bearer-token',
    });
    assert.equal(container.textContent.includes('super-secret-bearer-token'), false);
    assert.equal(JSON.stringify(logged).includes('super-secret-bearer-token'), false);

    // Pending tool call approval uses exact server MCP route and X-RWB-Page-User
    const sessionSelect = container.querySelector('select[data-plugin-approval-session]');
    getReactProps(sessionSelect).onChange({ target: { value: 'session-1' } });
    await flush();
    getReactProps(container.querySelector('[data-plugin-action="mcp-approvals"]')).onClick();
    await flush(10);
    assert.ok(container.textContent.includes('<unsafe-tool>'));
    assert.equal(container.querySelector('unsafe-tool'), null);

    getReactProps(container.querySelector('[data-plugin-action="mcp-call-approve"]')).onClick();
    await flush(10);
    const decideReq = requests.find((r) => r.path.endsWith('/decide'));
    assert.equal(decideReq.path, `/api/server/plugins/mcp/${sharedDigest}/seek/decide`);
    assert.deepEqual(decideReq.body, {
      session_id: 'session-1',
      approval_id: 'approval-1',
      approve: true,
    });
    assert.equal(decideReq.headers['X-RWB-Page-User'], 'user-42');
    assert.equal(requests.some((r) => r.path.startsWith('/api/research/mcp')), false);

    // Stale-response cancellation: trigger reload on shared (blocks on releaseSlowShared), then switch scope to personal
    holdNextShared = true;
    getReactProps(container.querySelector('[data-plugin-action="reload"]')).onClick();
    await flush(2);
    const personalRadio = container.querySelector('input[type="radio"][value="personal"]');
    getReactProps(personalRadio).onChange({ target: { value: 'personal' } });
    await flush(10);
    assert.match(container.querySelector('.plugin-detail h3').textContent, /personal-mcp-plugin/);

    // Now release the stale shared response -> must NOT overwrite personal view!
    if (releaseSlowShared) releaseSlowShared();
    await flush(10);
    assert.match(
      container.querySelector('.plugin-detail h3').textContent,
      /personal-mcp-plugin/,
      'Stale shared response must be discarded after switching to personal scope',
    );
  });
});

test('SettingsWorkbench section="plugins" mounts native PluginsSettingsTab with preserved data-settings-plugins-group and data-plugin-workspace hooks', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const prevFetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
    Object.defineProperty(globalThis, 'fetch', {
      configurable: true,
      writable: true,
      value: async () => ({ ok: true, json: async () => ({ items: [] }) }),
    });
    try {
      handle.render({
        children: h(shell.SettingsWorkbench, {
          section: 'plugins',
          sections: [
            { id: 'general', label: '常规', description: '', refreshable: false },
            { id: 'plugins', label: '插件与沙箱', description: '', refreshable: false },
          ],
          account: { id: 'admin-1', username: 'admin', role: 'admin', primary: true },
          busy: false,
          appearanceFields: [],
          runtime: null,
          runtimeLabel: 'DSH',
          runtimeError: '',
          runtimeErrorCode: '',
          runtimeErrorStatus: null,
          tabbit: null,
          localCategory: 'all',
          connections: null,
          connectionsHtml: '',
          localIntegrationsHtml: '',
          hotHtml: '',
          discoveryTracking: { status: 'standalone', mode: 'standalone' },
          deliveryChannels: { items: [], loading: false, saving: false, error: '' },
          chartPreferences: { data: null, loading: false, saving: false, error: '' },
        }),
      });
      await flush(10);

      const group = container.querySelector('[data-settings-plugins-group]');
      const ws = container.querySelector('[data-plugin-workspace]');
      assert.ok(group, 'SettingsWorkbench must preserve [data-settings-plugins-group]');
      assert.ok(ws, 'SettingsWorkbench must preserve [data-plugin-workspace]');
      assert.equal(ws.getAttribute('data-rwb-react-plugins'), 'true');
      assert.ok(group.contains(ws));
      assert.ok(container.querySelector('[data-plugin-section="pending"]'));
      assert.match(container.textContent, /尚未导入扩展包/);
      assert.match(container.textContent, /暂无待审快照/);
      assert.equal(
        container.querySelectorAll('.rwb-sp-plugins .rwb-state[data-variant="empty"]').length,
        0,
        'PluginsSettingsTab inline empty states must use compact Settings rows, not full-page StateView',
      );
      const emptyRows = container.querySelectorAll(
        '.rwb-sp-plugins .rwb-sp-plugin-empty-state.is-borderless',
      );
      assert.equal(emptyRows.length, 2, 'Both inventory and pending empty states must render compact rows');
      assert.ok(emptyRows[0].querySelector('.rwb-sp-row-title'));
      assert.ok(emptyRows[0].querySelector('.rwb-sp-row-desc'));
    } finally {
      if (prevFetch) Object.defineProperty(globalThis, 'fetch', prevFetch);
      else delete globalThis.fetch;
    }
  });
});

test('PluginsSettingsTab: admin ZIP preview clears prior MCP context, MCP install wipes env secrets, tool classify/authorize, fixed evaluation, and admin pending queue', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const digestA = 'a'.repeat(64);
    const digestNew = 'c'.repeat(64);
    const endpoint = 'https://seek-alpha.cn/mcp/rpc';
    const requests = [];
    let activeDigest = digestA;

    const makePlugin = (digest, key) => ({
      digest,
      name: `plugin-${key}`,
      version: '1.0.0',
      enabled: true,
      review: { digest },
      permissions: [],
      components: [
        {
          kind: 'mcp',
          key,
          support: 'supported',
          ready: false,
          selection: { server_version: '1.0.0', remote_index: 0 },
          credential_support: { resource: endpoint, slot: 'static_bearer' },
        },
      ],
      file_inventory: [],
    });

    const fetcher = async (url, opts = {}) => {
      const p = String(url);
      const body = typeof opts.body === 'string' ? JSON.parse(opts.body) : undefined;
      requests.push({ path: p, method: opts.method || 'GET', body, isForm: opts.body instanceof FormData });
      if (p === '/api/server/plugins/shared') {
        return { ok: true, json: async () => ({ items: [makePlugin(activeDigest, activeDigest === digestA ? 'seek' : 'imported')] }) };
      }
      if (p === '/api/server/plugins/shared/preview') {
        activeDigest = digestNew;
        return { ok: true, json: async () => ({ digest: digestNew }) };
      }
      if (p === '/api/research/plugins') return { ok: true, json: async () => ({ items: [] }) };
      if (p === '/api/research/sessions') return { ok: true, json: async () => ({ items: [{ id: 's1', title: 'Session One' }] }) };
      if (p === '/api/server/plugins/reviews/pending') {
        return { ok: true, json: async () => ({ items: [{ id: 'rev-1', owner: 'alice', component: 'seek', snapshot: { hash: 'h1' } }] }) };
      }
      if (p === '/api/server/plugins/reviews/rev-1/approve') {
        return { ok: true, json: async () => ({ status: 'approved' }) };
      }
      if (p.endsWith('/preview')) {
        return { ok: true, json: async () => ({ confirmation_token: 'tok-confirm-1', plan: { environment_names: ['API_SECRET'] } }) };
      }
      if (p.endsWith('/install')) {
        return { ok: true, json: async () => ({ status: 'installed' }) };
      }
      if (p.endsWith('/status')) {
        return {
          ok: true,
          json: async () => ({
            fingerprint: { sha: 'fp-1' },
            capabilities: {
              tools: [{ name: 'quote_tool', description: 'Get quotes', schema_sha256: 'schema-1', risk_tier: 'read_only' }],
            },
          }),
        };
      }
      if (p.endsWith('/classify')) return { ok: true, json: async () => ({ status: 'classified' }) };
      if (p.endsWith('/authorize')) return { ok: true, json: async () => ({ status: 'authorized' }) };
      if (p.endsWith('/evaluation-preview')) {
        return {
          ok: true,
          json: async () => ({
            cutoff: '2026-10-23',
            calls: 1,
            max_credits: 3,
            catalog_sha256: 'cat-1',
            entries: [{ subject: '600519', query: 'risk_alerts', tool_name: 'query_risk_alerts', arguments: { q: '600519' }, credits: 3 }],
          }),
        };
      }
      if (p.endsWith('/evaluation-authorize')) {
        return { ok: true, json: async () => ({ id: 'budget-1', session_id: 's1' }) };
      }
      if (p.endsWith('/evaluation-call')) {
        return { ok: true, json: async () => ({ cost: { status: 'charged' }, evidence: { dataset_id: 'ds-1' } }) };
      }
      return { ok: true, json: async () => ({ status: 'ok' }) };
    };

    handle.render({
      children: h(shell.PluginsSettingsTab, {
        currentAccount: { id: 'admin-1', username: 'admin', role: 'admin' },
        fetcher,
      }),
    });
    await flush(10);

    // 1. Server admin pending review approval
    const approveNativeBtn = container.querySelector('[data-plugin-action="approve-native"]');
    assert.ok(approveNativeBtn, 'Admin must see pending native MCP review approval button');
    getReactProps(approveNativeBtn).onClick();
    await flush(10);
    assert.ok(requests.some((r) => r.path === '/api/server/plugins/reviews/rev-1/approve'));

    // 2. MCP preview -> install confirmation clears env secret synchronously before await
    getReactProps(container.querySelector('[data-plugin-action="mcp-preview"]')).onClick();
    await flush(10);
    const installForm = container.querySelector('[data-plugin-mcp-install]');
    assert.ok(installForm, 'MCP preview must render native install confirmation form');
    const envInput = installForm.querySelector('input[name="API_SECRET"]');
    envInput.value = 'top-secret-env-val';
    getReactProps(installForm).onSubmit({ preventDefault() {}, currentTarget: installForm });
    assert.equal(envInput.value, '', 'env secret must clear synchronously before await');
    await flush(10);
    const installReq = requests.find((r) => r.path.endsWith('/install'));
    assert.deepEqual(installReq.body, {
      confirmation_token: 'tok-confirm-1',
      environment_values: { API_SECRET: 'top-secret-env-val' },
    });
    assert.equal(container.textContent.includes('top-secret-env-val'), false);

    // 3. MCP status -> risk classify -> authorize tool to session
    getReactProps(container.querySelector('[data-plugin-action="mcp-status"]')).onClick();
    await flush(10);
    const riskSelect = container.querySelector('select[data-plugin-risk="quote_tool"]');
    getReactProps(riskSelect).onChange({ target: { value: 'private_data' } });
    await flush();
    getReactProps(container.querySelector('[data-plugin-action="mcp-classify"]')).onClick();
    await flush(10);
    const classifyReq = requests.find((r) => r.path.endsWith('/classify'));
    assert.deepEqual(classifyReq.body, {
      tool_name: 'quote_tool',
      risk_tier: 'private_data',
      allow_unattended: false,
    });

    const authForm = container.querySelector('[data-plugin-authorize]');
    const authSelect = authForm.querySelector('select[name="session_id"]');
    getReactProps(authSelect).onChange({ target: { value: 's1' } });
    await flush();
    getReactProps(authForm).onSubmit({ preventDefault() {}, currentTarget: authForm });
    await flush(10);
    const authReq = requests.find((r) => r.path.endsWith('/authorize'));
    assert.deepEqual(authReq.body, {
      session_id: 's1',
      version: '1.0.0',
      tool_name: 'quote_tool',
      schema_sha256: 'schema-1',
    });

    // 4. Fixed sample evaluation: preview -> authorize -> call
    const evalPrevForm = container.querySelector('[data-plugin-evaluation-preview]');
    const cutoffInput = evalPrevForm.querySelector('input[name="cutoff"]');
    getReactProps(cutoffInput).onChange({ target: { value: '2026-10-23' } });
    await flush();
    getReactProps(evalPrevForm).onSubmit({ preventDefault() {}, currentTarget: evalPrevForm });
    await flush(10);

    const evalAuthForm = container.querySelector('[data-plugin-evaluation-authorize]');
    assert.ok(evalAuthForm, 'Evaluation preview must render explicit authorize form');
    getReactProps(evalAuthForm.querySelector('select[name="session_id"]')).onChange({ target: { value: 's1' } });
    getReactProps(evalAuthForm.querySelector('input[name="confirmed"]')).onChange({ target: { checked: true } });
    await flush();
    getReactProps(evalAuthForm).onSubmit({ preventDefault() {}, currentTarget: evalAuthForm });
    await flush(10);

    const evalCallBtn = container.querySelector('[data-plugin-action="mcp-evaluation-call"]');
    assert.ok(evalCallBtn, 'Authorized budget must unlock per-entry evaluation call button');
    getReactProps(evalCallBtn).onClick();
    await flush(10);
    const evalCallReq = requests.find((r) => r.path.endsWith('/evaluation-call'));
    assert.deepEqual(evalCallReq.body, {
      session_id: 's1',
      budget_id: 'budget-1',
      entry_id: '600519:risk_alerts',
    });

    // 5. ZIP import preview: validates >10MiB rejection, then succeeds and clears old MCP snapshot/budget
    const importForm = container.querySelector('[data-plugin-import]');
    const fileInput = importForm.querySelector('input[type="file"]');
    getReactProps(fileInput).onChange({ target: { files: [{ name: 'huge.zip', size: 11 * 1024 * 1024 }] } });
    await flush();
    getReactProps(importForm).onSubmit({ preventDefault() {}, currentTarget: importForm });
    await flush(10);
    assert.match(container.textContent, /请选择不超过 10 MiB 的插件 ZIP/);

    const validFile = new Blob(['zip-bytes'], { type: 'application/zip' });
    Object.defineProperty(validFile, 'name', { value: 'new.zip' });
    getReactProps(fileInput).onChange({ target: { files: [validFile] } });
    await flush();
    getReactProps(importForm).onSubmit({ preventDefault() {}, currentTarget: importForm });
    await flush(10);
    assert.match(container.querySelector('.plugin-detail h3').textContent, /plugin-imported/);
    assert.equal(
      container.querySelector('[data-plugin-authorize]'),
      null,
      'Successful import must clear previous plugin MCP snapshot and tools',
    );
  });
});
