import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  formatBytes,
  formatDurationSeconds,
  formatSignedBytes,
  impactReasonDisplay,
  isBusinessSnapshot,
  isRecoveryAssessment,
  isRetentionPreview,
  isVersionsImpact,
  readSystemEndpoint,
  unknownCausality,
} from '../../app/research_web/ui_frontend/src/system-diagnostics.ts';

const ROOT = path.resolve(fileURLToPath(new URL('../../', import.meta.url)));
const SHELL_DIST_ENTRY = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');

const readText = (relPath) => fs.readFileSync(path.join(ROOT, relPath), 'utf8');

function h(type, props, ...children) {
  const normalizedProps = props ? { ...props } : {};
  if (children.length === 1) normalizedProps.children = children[0];
  else if (children.length > 1) normalizedProps.children = children;
  return {
    $$typeof: REACT_ELEMENT_TYPE,
    type,
    key: normalizedProps.key ?? null,
    props: normalizedProps,
  };
}

function createMinimalDom() {
  const listenersSymbol = Symbol('listeners');

  function matchSimpleSelector(el, selector) {
    if (!el || el.nodeType !== 1) return false;
    const sel = selector.trim();
    if (!sel) return false;
    if (sel === '*') return true;
    const parts = sel.match(
      /(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|:[a-zA-Z0-9_-]+(?:\([^)]*\))?|[a-zA-Z0-9_-]+)/g,
    );
    if (!parts) return false;
    for (const part of parts) {
      if (part.startsWith('#')) {
        if (el.getAttribute('id') !== part.slice(1)) return false;
      } else if (part.startsWith('.')) {
        const classes = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
        if (!classes.includes(part.slice(1))) return false;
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
      } else if (part === ':disabled') {
        if (!el.disabled) return false;
      } else if (part === ':not(:disabled)') {
        if (el.disabled) return false;
      } else if (el.tagName.toLowerCase() !== part.toLowerCase()) {
        return false;
      }
    }
    return true;
  }

  function matchSelector(el, selectorGroup) {
    return selectorGroup
      .split(',')
      .map((s) => s.trim())
      .some((sel) => {
        const tokens = sel.split(/\s+/).filter(Boolean);
        if (tokens.length === 1) return matchSimpleSelector(el, tokens[0]);
        let current = el;
        if (!matchSimpleSelector(current, tokens[tokens.length - 1])) return false;
        for (let i = tokens.length - 2; i >= 0; i -= 1) {
          let ancestor = current.parentNode;
          while (ancestor && !matchSimpleSelector(ancestor, tokens[i])) {
            ancestor = ancestor.parentNode;
          }
          if (!ancestor) return false;
          current = ancestor;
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
      this.key = init.key ?? '';
      this._propagationStopped = false;
    }
    preventDefault() {
      this.defaultPrevented = true;
    }
    stopPropagation() {
      this._propagationStopped = true;
    }
    stopImmediatePropagation() {
      this._propagationStopped = true;
    }
  }

  class DomNode {
    constructor(nodeType, nodeName, ownerDocument) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.ownerDocument = ownerDocument;
      this.parentNode = null;
      this.childNodes = [];
      this[listenersSymbol] = new Map();
    }
    get firstChild() {
      return this.childNodes[0] ?? null;
    }
    get lastChild() {
      return this.childNodes[this.childNodes.length - 1] ?? null;
    }
    get nextSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx >= 0 ? this.parentNode.childNodes[idx + 1] ?? null : null;
    }
    get parentElement() {
      return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null;
    }
    get isConnected() {
      let curr = this;
      while (curr) {
        if (curr === this.ownerDocument || curr === this.ownerDocument?.documentElement) return true;
        curr = curr.parentNode;
      }
      return false;
    }
    contains(other) {
      let curr = other;
      while (curr) {
        if (curr === this) return true;
        curr = curr.parentNode;
      }
      return false;
    }
    appendChild(child) {
      return this.insertBefore(child, null);
    }
    insertBefore(child, referenceNode) {
      if (child.nodeType === 11) {
        for (const item of [...child.childNodes]) this.insertBefore(item, referenceNode);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      if (!referenceNode) this.childNodes.push(child);
      else {
        const idx = this.childNodes.indexOf(referenceNode);
        if (idx === -1) this.childNodes.push(child);
        else this.childNodes.splice(idx, 0, child);
      }
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx !== -1) {
        this.childNodes.splice(idx, 1);
        child.parentNode = null;
      }
      return child;
    }
    addEventListener(type, handler, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      if (!this[listenersSymbol].has(type)) this[listenersSymbol].set(type, []);
      const list = this[listenersSymbol].get(type);
      if (!list.some((item) => item.handler === handler && item.capture === capture)) {
        list.push({ handler, capture });
      }
    }
    removeEventListener(type, handler, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options?.capture);
      const list = this[listenersSymbol].get(type);
      if (!list) return;
      const idx = list.findIndex((item) => item.handler === handler && item.capture === capture);
      if (idx !== -1) list.splice(idx, 1);
    }
    dispatchEvent(event) {
      event.target = this;
      const pathNodes = [];
      let curr = this;
      while (curr) {
        pathNodes.push(curr);
        curr = curr.parentNode;
      }
      for (let i = pathNodes.length - 1; i >= 1; i -= 1) {
        if (event._propagationStopped) break;
        const target = pathNodes[i];
        event.currentTarget = target;
        const handlers = target[listenersSymbol]?.get(event.type);
        if (handlers) {
          for (const { handler, capture } of [...handlers]) {
            if (!capture) continue;
            if (typeof handler === 'function') handler.call(target, event);
          }
        }
      }
      if (!event._propagationStopped) {
        event.currentTarget = this;
        const selfHandlers = this[listenersSymbol]?.get(event.type);
        if (selfHandlers) {
          for (const { handler } of [...selfHandlers]) {
            if (typeof handler === 'function') handler.call(this, event);
          }
        }
      }
      if (event.bubbles) {
        for (let i = 1; i < pathNodes.length; i += 1) {
          if (event._propagationStopped) break;
          const target = pathNodes[i];
          event.currentTarget = target;
          const handlers = target[listenersSymbol]?.get(event.type);
          if (handlers) {
            for (const { handler, capture } of [...handlers]) {
              if (capture) continue;
              if (typeof handler === 'function') handler.call(target, event);
            }
          }
        }
      }
      return !event.defaultPrevented;
    }
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this._data;
      return this.childNodes.map((child) => child.textContent).join('');
    }
    set textContent(value) {
      if (this.nodeType === 3 || this.nodeType === 8) {
        this._data = String(value ?? '');
        return;
      }
      for (const child of [...this.childNodes]) this.removeChild(child);
      if (value !== undefined && value !== null && value !== '') {
        this.appendChild(this.ownerDocument.createTextNode(String(value)));
      }
    }
  }

  class DomText extends DomNode {
    constructor(data, ownerDocument) {
      super(3, '#text', ownerDocument);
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
    constructor(data, ownerDocument) {
      super(8, '#comment', ownerDocument);
      this._data = String(data ?? '');
    }
    get nodeValue() {
      return this._data;
    }
    set nodeValue(v) {
      this._data = String(v ?? '');
    }
  }

  class DomElement extends DomNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase(), ownerDocument);
      this.tagName = tagName.toUpperCase();
      this.namespaceURI = 'http://www.w3.org/1999/xhtml';
      this._attrs = new Map();
      this._value = '';
      this._checked = false;
      this.offsetWidth = 80;
      this.offsetLeft = 0;
      this.style = { setProperty() {}, removeProperty() {} };
      this.dataset = new Proxy(
        {},
        {
          get: (_, prop) =>
            this._attrs.get('data-' + String(prop).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase())),
          set: (_, prop, val) => {
            const attr = 'data-' + String(prop).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
            if (val === undefined) this._attrs.delete(attr);
            else this._attrs.set(attr, String(val));
            return true;
          },
        },
      );
    }
    get id() {
      return this.getAttribute('id') || '';
    }
    set id(v) {
      this.setAttribute('id', v);
    }
    get className() {
      return this.getAttribute('class') || '';
    }
    set className(v) {
      this.setAttribute('class', v);
    }
    get htmlFor() {
      return this.getAttribute('for') || '';
    }
    set htmlFor(v) {
      this.setAttribute('for', v);
    }
    get hidden() {
      return this.hasAttribute('hidden');
    }
    set hidden(v) {
      if (v) this.setAttribute('hidden', '');
      else this.removeAttribute('hidden');
    }
    get disabled() {
      return this.hasAttribute('disabled');
    }
    set disabled(v) {
      if (v) this.setAttribute('disabled', '');
      else this.removeAttribute('disabled');
    }
    get type() {
      if (this.hasAttribute('type')) return this.getAttribute('type');
      return this.tagName === 'BUTTON' ? 'submit' : 'text';
    }
    set type(v) {
      this.setAttribute('type', v);
    }
    get options() {
      return this.querySelectorAll('option');
    }
    get selected() {
      return Boolean(this._selected);
    }
    set selected(v) {
      this._selected = Boolean(v);
    }
    get defaultValue() {
      return this.getAttribute('value') || '';
    }
    set defaultValue(v) {
      this.setAttribute('value', v);
    }
    get value() {
      if (this.tagName === 'SELECT') {
        const selected = this.querySelectorAll('option').find((o) => o._selected);
        return selected ? selected.getAttribute('value') ?? selected.textContent : this._value;
      }
      if (this.tagName === 'OPTION') {
        return this.hasAttribute('value') ? this.getAttribute('value') : this.textContent;
      }
      return this._value || this.getAttribute('value') || '';
    }
    set value(v) {
      this._value = String(v ?? '');
      if (this.tagName === 'SELECT') {
        for (const opt of this.querySelectorAll('option')) {
          opt._selected = (opt.getAttribute('value') ?? opt.textContent) === this._value;
        }
      }
    }
    get checked() {
      return Boolean(this._checked);
    }
    set checked(v) {
      this._checked = Boolean(v);
    }
    get defaultChecked() {
      return this.hasAttribute('checked');
    }
    set defaultChecked(v) {
      if (v) this.setAttribute('checked', '');
      else this.removeAttribute('checked');
      this._checked = Boolean(v);
    }
    get open() {
      return this.hasAttribute('open');
    }
    set open(v) {
      if (v) this.setAttribute('open', '');
      else this.removeAttribute('open');
    }
    get children() {
      return this.childNodes.filter((n) => n.nodeType === 1);
    }
    setAttribute(name, value) {
      const key = String(name).toLowerCase();
      this._attrs.set(key, String(value ?? ''));
      if (key === 'value') this._value = String(value ?? '');
      if (key === 'checked') this._checked = true;
    }
    getAttribute(name) {
      const val = this._attrs.get(String(name).toLowerCase());
      return val === undefined ? null : val;
    }
    hasAttribute(name) {
      return this._attrs.has(String(name).toLowerCase());
    }
    removeAttribute(name) {
      const key = String(name).toLowerCase();
      this._attrs.delete(key);
      if (key === 'checked') this._checked = false;
    }
    matches(selector) {
      return matchSelector(this, selector);
    }
    closest(selector) {
      let curr = this;
      while (curr && curr.nodeType === 1) {
        if (matchSelector(curr, selector)) return curr;
        curr = curr.parentNode;
      }
      return null;
    }
    querySelectorAll(selector) {
      const found = [];
      const walk = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (matchSelector(child, selector)) found.push(child);
            walk(child);
          }
        }
      };
      walk(this);
      return found;
    }
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] ?? null;
    }
    focus() {
      this.ownerDocument.activeElement = this;
    }
    blur() {
      if (this.ownerDocument.activeElement === this) {
        this.ownerDocument.activeElement = this.ownerDocument.body;
      }
    }
    showModal() {
      this.setAttribute('open', '');
    }
    close() {
      if (!this.open) return;
      this.removeAttribute('open');
      this.dispatchEvent(new DomEvent('close', { bubbles: false }));
    }
    click() {
      if (this.disabled) return;
      if (this.tagName === 'INPUT' && (this.type === 'checkbox' || this.type === 'radio')) {
        if (this.type === 'checkbox') {
          this._checked = !this._checked;
        } else {
          const formScope = this.closest('fieldset') || this.ownerDocument.body;
          const groupName = this.getAttribute('name');
          for (const input of formScope.querySelectorAll('input')) {
            if (input.type === 'radio' && input.getAttribute('name') === groupName) {
              input._checked = input === this;
            }
          }
        }
      }
      this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true }));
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
      this.defaultView = null;
      this.oninput = null;
    }
    createElement(tag) {
      return new DomElement(tag, this);
    }
    createElementNS(_ns, tag) {
      return new DomElement(tag, this);
    }
    createTextNode(data) {
      return new DomText(data, this);
    }
    createComment(data) {
      return new DomComment(data, this);
    }
    createDocumentFragment() {
      return new DomNode(11, '#document-fragment', this);
    }
    getElementById(id) {
      return this.documentElement.querySelector(`#${id}`);
    }
    querySelector(sel) {
      return this.documentElement.querySelector(sel);
    }
    querySelectorAll(sel) {
      return this.documentElement.querySelectorAll(sel);
    }
  }

  const document = new DomDocument();
  const windowListeners = new Map();
  const windowObj = {
    document,
    navigator: { userAgent: 'node-dom-shim' },
    location: { pathname: '/', hash: '#/settings/system', origin: 'http://localhost' },
    Node: DomNode,
    Element: DomElement,
    HTMLElement: DomElement,
    HTMLDialogElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLTextAreaElement: DomElement,
    HTMLButtonElement: DomElement,
    HTMLIFrameElement: class HTMLIFrameElement extends DomElement {},
    Text: DomText,
    Comment: DomComment,
    Event: DomEvent,
    KeyboardEvent: DomEvent,
    MouseEvent: DomEvent,
    FocusEvent: DomEvent,
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout,
    clearTimeout,
    matchMedia: () => ({ matches: true, addEventListener() {}, removeEventListener() {} }),
    addEventListener(type, fn) {
      if (!windowListeners.has(type)) windowListeners.set(type, new Set());
      windowListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      windowListeners.get(type)?.delete(fn);
    },
    dispatchEvent(event) {
      for (const fn of [...(windowListeners.get(event.type) || [])]) fn(event);
      return true;
    },
  };
  windowObj.window = windowObj;
  document.defaultView = windowObj;
  return { document, window: windowObj, DomEvent };
}

async function flushReact(rounds = 4) {
  for (let i = 0; i < rounds; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

test('P2 static contracts: management-panels.css obeys strict token rules and all P1 endpoints are wired', () => {
  const css = readText('app/research_web/ui_frontend/src/styles/management-panels.css').replace(
    /\/\*[\s\S]*?\*\//g,
    '',
  );
  const tokensCss = readText('app/research_web/ui/tokens.css');
  const appearanceCss = readText('app/research_web/ui/appearance.css');
  const stylesCss = readText('app/research_web/ui/styles.css');

  // 0 bare px > 3px and 0 bare hex color literals
  const barePx = [...css.matchAll(/(?<![-\w.#])(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `management-panels.css has bare px > 3: ${barePx.join(', ')}`);
  assert.deepEqual(
    [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]),
    [],
    'management-panels.css must have 0 bare hex color literals',
  );
  assert.ok(!css.includes('z-index: 9999'), 'management-panels.css must not use arbitrary z-index');

  const definedVars = new Set(
    [...`${tokensCss}\n${appearanceCss}\n${stylesCss}\n${css}`.matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)].map(
      (m) => m[1],
    ),
  );
  for (const match of css.matchAll(/var\((--[a-zA-Z0-9_-]+)\s*(,)?/g)) {
    if (!match[2]) {
      assert.ok(definedVars.has(match[1]), `Unresolved CSS variable in management-panels.css: ${match[1]}`);
    }
  }

  // Verify app.mjs size ceiling
  const appMjsSize = fs.statSync(path.join(ROOT, 'app/research_web/ui/app.mjs')).size;
  assert.ok(appMjsSize <= 262144, `app.mjs exceeds ceiling: ${appMjsSize}`);

  // Verify all modular files exist and never use innerHTML or dangerouslySetInnerHTML
  const files = [
    'app/research_web/ui_frontend/src/SystemWorkspace.tsx',
    'app/research_web/ui_frontend/src/system-diagnostics.ts',
    'app/research_web/ui_frontend/src/management/SystemRetentionRecoveryPanel.tsx',
    'app/research_web/ui_frontend/src/management/SystemVersionsRoutingPanel.tsx',
    'app/research_web/ui_frontend/src/management/TeamHandoffPanel.tsx',
    'app/research_web/ui_frontend/src/management/EvaluationCenterPanel.tsx',
    'app/research_web/ui_frontend/src/management/AnalyticsManagementPanel.tsx',
  ];
  const combined = files
    .map((rel) => {
      const src = readText(rel);
      assert.ok(!src.includes('dangerouslySetInnerHTML'), `${rel} must not use dangerouslySetInnerHTML`);
      assert.ok(!/\.innerHTML\b/.test(src), `${rel} must not use .innerHTML`);
      return src;
    })
    .join('\n');

  // Verify every real P1 endpoint is explicitly referenced
  for (const endpoint of [
    '/api/server/system/business',
    '/api/server/system/inventory',
    '/api/server/system/retention',
    '/api/server/system/recovery',
    '/api/server/system/versions',
    '/api/server/team-handoff/projects/',
    '/api/research/analytics/metrics',
    '/api/research/analytics/splits',
    '/api/research/analytics/compare',
    '/api/research/analytics/series-changes',
    '/api/research/analytics/factors/review',
    '/api/research/analytics/impact',
    '/api/research/analytics/scores/trace',
    '/api/research/analytics/scores/replay',
    '/api/research/analytics/nav-history/drawdown',
    '/api/research/analytics/trials/audit',
    '/api/research/analytics/roe/trace',
    'X-Research-User-Action',
    '未知 (依赖链不完整)',
    '团队审批可延续',
    '个人审批/需重审',
  ]) {
    assert.ok(combined.includes(endpoint), `Missing required contract/endpoint: ${endpoint}`);
  }
});

test('system-diagnostics.ts guards, formatters, causality honesty, and endpoint reader', async (t) => {
  assert.equal(unknownCausality, '未知 (依赖链不完整)');
  assert.deepEqual(impactReasonDisplay('unknown'), {
    text: '未知 (依赖链不完整)',
    proven: false,
  });
  assert.deepEqual(impactReasonDisplay('unrecognized_code'), {
    text: '未知 (依赖链不完整)',
    proven: false,
  });
  assert.deepEqual(impactReasonDisplay('report_failed'), {
    text: '报告运行失败',
    proven: true,
  });

  assert.equal(formatBytes(null), '--');
  assert.equal(formatBytes(0), '0 B');
  assert.equal(formatBytes(2048), '2 KiB');
  assert.equal(formatSignedBytes(1024), '+1 KiB');
  assert.equal(formatSignedBytes(-1024), '-1 KiB');
  assert.equal(formatSignedBytes(0), '0 B');
  assert.equal(formatSignedBytes(null), '--');
  assert.equal(formatDurationSeconds(45), '45 秒');
  assert.equal(formatDurationSeconds(125), '2 分 5 秒');
  assert.equal(formatDurationSeconds(null), '--');

  assert.equal(
    isBusinessSnapshot({ read_only: true, environment: 'production', services: {}, business: {} }),
    true,
  );
  assert.equal(isBusinessSnapshot({ read_only: false, environment: 'production', services: {}, business: {} }), false);

  assert.equal(
    isRetentionPreview({
      read_only: true,
      inventory_bytes: 100,
      growth_bytes: { '7': 10, '30': null, '90': null },
      temporary_candidate_bytes: 20,
      review_bytes: 10,
      protected_bytes: 70,
      cache_excess_bytes: 0,
      estimates: { operations: {}, warehouse: null },
    }),
    true,
  );
  assert.equal(
    isRecoveryAssessment({
      read_only: true,
      level: 'module',
      backup: 'passed',
      coverage: 'metadata_only',
      backup_age_seconds: 120,
      drill_age_seconds: 60,
      drill_seconds: 12,
      checks: { integrity: 'passed' },
      rpo: 'passed',
      drill_rto: 'passed',
      reconciliation_required_at_backup: false,
      authorization: 'passed',
      scheduler: 'exclusive',
      needs_review: false,
    }),
    true,
  );
  assert.equal(
    isVersionsImpact({
      read_only: true,
      scope: 'visible_catalog_schedules',
      items: [{ automation_id: 'auto-1', kind: 'skill', locked_version: 2, enabled: true, lock: 'unchanged' }],
    }),
    true,
  );

  const signal = new AbortController().signal;
  const mock = t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(init.headers['X-RWB-Page-User'], 'admin-1');
    assert.equal(init.method, 'GET');
    if (String(url).endsWith('/versions')) {
      return Response.json({ read_only: true, scope: 'visible_catalog_schedules', items: [] }, { status: 200 });
    }
    return Response.json({ code: 'recovery_unavailable' }, { status: 503 });
  });

  const rejected = await readSystemEndpoint('https://evil.example/api/server/system/versions', 'admin-1', signal, isVersionsImpact);
  assert.match(rejected.error, /无效/);
  assert.equal(mock.mock.callCount(), 0);

  const okRes = await readSystemEndpoint('/api/server/system/versions', 'admin-1', signal, isVersionsImpact);
  assert.deepEqual(okRes.data, { read_only: true, scope: 'visible_catalog_schedules', items: [] });

  const unavailRes = await readSystemEndpoint('/api/server/system/recovery', 'admin-1', signal, isRecoveryAssessment);
  assert.equal(unavailRes.unavailable, true);
  assert.match(unavailRes.error, /未配置|不可用/);
});

test('mounted SystemWorkspace renders R30.4B, R28.5, R33, R31.8, and R22/R22.5 panels end-to-end', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build clean checkout');
    return;
  }

  const dom = createMinimalDom();
  const prevGlobals = {};
  const patchedKeys = [
    'window',
    'document',
    'Node',
    'Element',
    'HTMLElement',
    'HTMLDialogElement',
    'HTMLInputElement',
    'HTMLSelectElement',
    'HTMLTextAreaElement',
    'HTMLButtonElement',
    'HTMLIFrameElement',
    'Text',
    'Comment',
    'Event',
    'KeyboardEvent',
    'MouseEvent',
    'FocusEvent',
    'requestAnimationFrame',
    'cancelAnimationFrame',
  ];
  for (const key of patchedKeys) {
    prevGlobals[key] = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, {
      configurable: true,
      writable: true,
      value: dom.window[key],
    });
  }

  const calls = [];
  let handoffState = 'offered';
  let handoffRevision = 1;

  t.mock.method(globalThis, 'fetch', async (rawUrl, init = {}) => {
    const url = String(rawUrl);
    const method = (init.method || 'GET').toUpperCase();
    const headers = init.headers || {};
    calls.push({ url, method, headers, body: init.body });

    if (url.endsWith('/api/server/system/impact')) {
      return Response.json({
        tasks: [
          {
            run_id: 'automation-run-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
            stage: 'research',
            status: 'failed',
            reason: 'report_failed',
            responsible: 'alice',
            actions: ['view_report', 'retry'],
            technical: { report_link_verified: true, delivery_attempts: 2 },
          },
          {
            run_id: 'automation-run-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
            stage: 'delivery',
            status: 'failed',
            reason: 'report_failed',
            responsible: 'bob',
            actions: ['view_report'],
            technical: { report_link_verified: true, delivery_attempts: 1 },
          },
          {
            run_id: 'automation-run-cccccccccccccccccccccccccccccccc',
            stage: 'research',
            status: 'interrupted',
            reason: 'unknown',
            responsible: 'carol',
            actions: [],
            technical: { report_link_verified: false, delivery_attempts: 0 },
          },
        ],
      });
    }
    if (url.endsWith('/api/server/system/diagnostics')) {
      return Response.json({
        health: 'healthy',
        facts: {
          environment: 'production',
          bridge: 'online',
          'service.web': 'ready',
          'service.runtime': 'ready',
        },
        devices: [
          {
            platform: 'darwin',
            connection: 'online',
            grant: 'approved',
            state: 'available',
            free_bytes: 64 * 1024 ** 3,
            reports: 'mounted',
          },
          {
            platform: 'windows',
            connection: 'offline',
            grant: 'pending',
            state: 'pending',
            free_bytes: null,
            reports: 'unknown',
          },
        ],
        storage: {
          core: { state: 'verified', free_bytes: 50 * 1024 ** 3 },
        },
        impact: [
          { kind: 'report', observed: 'delayed', count: 3, possible_blockers: [] },
        ],
        check_first: [],
        unknown: ['business.report'],
      });
    }
    if (url.endsWith('/api/server/system/business')) {
      return Response.json({
        read_only: true,
        environment: 'production',
        services: { web: { ready: true } },
        business: { report: { state: 'delayed', count: 3 } },
      });
    }
    if (url.endsWith('/api/server/system/retention') || url.endsWith('/api/server/system/inventory')) {
      return Response.json({
        read_only: true,
        inventory_bytes: 10 * 1024 ** 3,
        growth_bytes: { '7': 512 * 1024 ** 2, '30': 2 * 1024 ** 3, '90': null },
        temporary_candidate_bytes: 256 * 1024 ** 2,
        review_bytes: 128 * 1024 ** 2,
        protected_bytes: 9 * 1024 ** 3,
        cache_excess_bytes: 64 * 1024 ** 2,
        estimates: {
          operations: { attachments: 1024 ** 3, logs: 64 * 1024 ** 2 },
          warehouse: {
            originals_bytes: 4 * 1024 ** 3,
            partitions_bytes: 2 * 1024 ** 3,
            catalog_bytes: 32 * 1024 ** 2,
            staging_bytes: 16 * 1024 ** 2,
          },
          account: { storage_used_bytes: 3 * 1024 ** 3, storage_quota_bytes: 20 * 1024 ** 3 },
        },
      });
    }
    if (url.endsWith('/api/server/system/recovery')) {
      return Response.json({
        read_only: true,
        level: 'module',
        backup: 'passed',
        coverage: 'event_manifest',
        backup_age_seconds: 1800,
        drill_age_seconds: 3600,
        drill_seconds: 42,
        checks: {
          integrity: 'passed',
          consistent: 'passed',
          restored: 'passed',
          originals: 'passed',
          reconciled: 'unknown',
        },
        rpo: 'passed',
        drill_rto: 'passed',
        reconciliation_required_at_backup: true,
        authorization: 'passed',
        scheduler: 'exclusive',
        needs_review: true,
      });
    }
    if (url.endsWith('/api/server/system/versions')) {
      return Response.json({
        read_only: true,
        scope: 'visible_catalog_schedules',
        items: [
          { automation_id: 'weekly-brief-job', kind: 'report_workflow', locked_version: 3, enabled: true, lock: 'unchanged' },
          { automation_id: 'macro-skill-job', kind: 'skill', locked_version: 1, enabled: true, lock: 'content_changed' },
          { automation_id: 'retired-scan', kind: 'dossier_scan', locked_version: 2, enabled: false, lock: 'removed' },
        ],
      });
    }
    if (url.includes('/api/server/team-handoff/projects/research-team/weekly-brief/inventory')) {
      return Response.json({
        team_id: 'research-team',
        project_id: 'weekly-brief',
        items: [
          {
            team_id: 'research-team',
            project_id: 'weekly-brief',
            kind: 'report_workflow',
            object_id: 'weekly-report-01',
            version: 'v1',
            author_id: 'alice',
            owner_id: 'alice',
            state: handoffState,
            assignee_id: handoffState === 'accepted' ? 'admin-1' : null,
            candidate_id: handoffState === 'offered' ? 'admin-1' : null,
            revision: handoffRevision,
          },
          {
            team_id: 'research-team',
            project_id: 'weekly-brief',
            kind: 'private_note',
            object_id: 'secret-personal-note',
            version: 'v1',
            author_id: 'alice',
            owner_id: 'alice',
            state: 'unassigned',
            assignee_id: null,
            candidate_id: null,
            revision: 0,
          },
        ],
      });
    }
    if (url.includes('/items/report_workflow/weekly-report-01/accept') && method === 'POST') {
      handoffState = 'accepted';
      handoffRevision += 1;
      return Response.json({ state: 'accepted', assignee_id: 'admin-1', candidate_id: null, revision: handoffRevision });
    }
    if (url.includes('/items/report_workflow/weekly-report-01/assignment') && method === 'GET') {
      return Response.json({ state: handoffState, assignee_id: 'admin-1', revision: handoffRevision });
    }
    if (url.endsWith('/api/research/analytics/metrics')) {
      return Response.json([
        {
          metric_id: 'risk.max_drawdown',
          version: '1.0.0',
          name: '最大回撤',
          category: 'risk',
          subjects: ['portfolio'],
          scenarios: ['report'],
          unit: 'signed_ratio',
          inputs: ['navs', 'initial_nav'],
          formula: 'min(nav / peak - 1)',
          window: 'full',
          limitations: '负向比率，未年化',
        },
      ]);
    }
    if (url.includes('/api/research/analytics/metrics/risk.max_drawdown?version=1.0.0')) {
      return Response.json({
        metric_id: 'risk.max_drawdown',
        version: '1.0.0',
        name: '最大回撤',
        category: 'risk',
        subjects: ['portfolio'],
        scenarios: ['report'],
        unit: 'signed_ratio',
        inputs: ['navs', 'initial_nav'],
        formula: 'min(nav / peak - 1)',
        window: 'full',
        limitations: '负向比率，未年化',
      });
    }
    if (url.includes('/api/research/analytics/') && method === 'POST') {
      assert.equal(headers['X-Research-User-Action'], '?1', `POST ${url} must send X-Research-User-Action: ?1`);
      if (url.endsWith('/scores/trace')) {
        return Response.json({
          scope: 'workspace:research',
          request: '{"subject":"600519.SH"}',
          result: '{"score":68}',
          implementation: 'a'.repeat(64),
          digest: 'b'.repeat(64),
        });
      }
      return Response.json({ ok: true, endpoint: url, verified: true });
    }
    return Response.json({ ok: true });
  });

  const container = dom.document.createElement('div');
  dom.document.body.appendChild(container);
  const shell = await import(pathToFileURL(SHELL_DIST_ENTRY).href);
  let handle = null;

  const baseSettingsProps = {
    section: 'system',
    sections: [
      { id: 'system', label: '管理中心', eyebrow: 'SYSTEM', description: '系统管理' },
    ],
    account: { id: 'admin-1', username: 'admin', role: 'admin' },
    appearanceFields: [],
    onSelectSection() {},
    onUpdateAppearance() {},
  };

  try {
    handle = shell.mountResearchShell(container, { marker: 'p2-system-test' });
    handle.render({
      children: h(shell.SettingsWorkbench, baseSettingsProps),
    });
    await flushReact(6);

    // 1. R30.4B Impact-First Overview: only /impact called initially; causality honesty shown
    assert.ok(container.querySelector('[data-system-workspace]'), 'SystemWorkspace should mount');
    assert.ok(container.textContent.includes('alice'), 'Responsible owner should appear first');
    assert.ok(container.textContent.includes('未知 (依赖链不完整)'), 'Unproven causality must be labeled explicitly');
    assert.ok(
      calls.some((c) => c.url.endsWith('/api/server/system/impact')),
      'Should fetch /api/server/system/impact',
    );
    assert.ok(
      !calls.some((c) => c.url.endsWith('/api/server/system/diagnostics')),
      'Diagnostics should stay lazy until expanded',
    );

    // Expand technical diagnostics drill-down -> fetches /diagnostics + /business
    const diagDetails = container.querySelector('[data-system-diagnostics-drilldown]');
    assert.ok(diagDetails, 'Admin should see diagnostics drill-down');
    diagDetails.open = true;
    diagDetails.dispatchEvent(new dom.DomEvent('toggle', { bubbles: false }));
    await flushReact(6);
    assert.ok(calls.some((c) => c.url.endsWith('/api/server/system/diagnostics')));
    assert.ok(calls.some((c) => c.url.endsWith('/api/server/system/business')));

    // 2. R28.5 Retention & Recovery tab
    container.querySelector('[data-system-tab="retention"]').click();
    await flushReact(6);
    assert.ok(container.querySelector('[data-panel="system-retention-recovery"]'));
    assert.ok(calls.some((c) => c.url.endsWith('/api/server/system/retention')));
    assert.ok(calls.some((c) => c.url.endsWith('/api/server/system/recovery')));
    assert.ok(container.textContent.includes('恢复演练需人工复核'));
    assert.ok(container.textContent.includes('备份时点存在待对账项'));

    // Trigger read-only recovery recheck
    const recoveryBefore = calls.filter((c) => c.url.endsWith('/api/server/system/recovery')).length;
    container.querySelector('[data-recovery-recheck]').click();
    await flushReact(6);
    const recoveryAfter = calls.filter((c) => c.url.endsWith('/api/server/system/recovery')).length;
    assert.equal(recoveryAfter, recoveryBefore + 1);
    assert.ok(
      calls.filter((c) => c.url.endsWith('/api/server/system/recovery')).every((c) => c.method === 'GET'),
      'Recovery recheck must remain strictly read-only GET',
    );

    // 3. R28.5 Versions & Routing tab
    container.querySelector('[data-system-tab="versions"]').click();
    await flushReact(6);
    assert.ok(container.querySelector('[data-panel="system-versions-routing"]'));
    assert.ok(calls.some((c) => c.url.endsWith('/api/server/system/versions')));
    assert.ok(container.textContent.includes('weekly-brief-job'));
    assert.ok(container.textContent.includes('Windows 终端'));

    // 4. R33 Team Handoff tab
    container.querySelector('[data-system-tab="handoff"]').click();
    await flushReact(6);
    assert.ok(container.querySelector('[data-panel="team-handoff"]'));
    assert.ok(container.textContent.includes('weekly-report-01'));
    assert.ok(
      !container.textContent.includes('secret-personal-note'),
      'Privacy boundary: private_note must never be shown in team handoff UI',
    );
    assert.equal(
      container.querySelector('[data-approval-continuity-badge]')?.textContent,
      '团队审批可延续',
    );
    // Flip approval scope to personal -> badge becomes 个人审批/需重审
    const personalRadio = container.querySelector('[data-approval-continuity] input[value="personal"]');
    assert.ok(personalRadio);
    personalRadio.click();
    await flushReact(4);
    assert.equal(
      container.querySelector('[data-approval-continuity-badge]')?.textContent,
      '个人审批/需重审',
    );
    // Accept item + verify assignment
    container.querySelector('[data-handoff-accept="weekly-report-01"]').click();
    await flushReact(6);
    assert.ok(
      calls.some((c) => c.method === 'POST' && c.url.includes('/weekly-report-01/accept')),
      'Should POST /accept',
    );
    container.querySelector('[data-handoff-verify="weekly-report-01"]').click();
    await flushReact(6);
    assert.ok(
      calls.some((c) => c.method === 'GET' && c.url.includes('/weekly-report-01/assignment?version=v1')),
      'Should GET /assignment',
    );

    // 5. R31.8 Role-Scoped Evaluation & Business Todo tab
    container.querySelector('[data-system-tab="evaluation"]').click();
    await flushReact(6);
    assert.ok(container.querySelector('[data-panel="evaluation-center"]'));
    // Team Lead default for admin: 2 report_failed items grouped into 1 expandable todo
    const reportFailedGroup = container.querySelector('[data-root-cause-group="report_failed"]');
    assert.ok(reportFailedGroup, 'report_failed tasks should group into 1 expandable todo');
    assert.ok(reportFailedGroup.textContent.includes('影响 2 份报告/任务'));
    // Service recovered (diagnostics.health === 'healthy') must NOT auto-close unresolved todos!
    assert.ok(
      container.querySelector('[data-service-recovery-guard]'),
      'Healthy service must display guard banner while unresolved report todos remain open',
    );
    // Mark 1 of 2 reports verified -> count drops to 1/2 independently
    container.querySelector('[data-toggle-report-verify="automation-run-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]').click();
    await flushReact(4);
    assert.ok(reportFailedGroup.textContent.includes('待核对 1 项'));

    // Switch to Researcher view -> original draft stays readable
    container.querySelector('[data-panel="evaluation-center"] input[value="researcher"]').click();
    await flushReact(4);
    assert.ok(container.querySelector('[data-eval-role="researcher"]'));
    assert.ok(container.textContent.includes('原稿仍可查看'));

    // Switch to Maintainer view (admin) -> sees suite versions & failed step details
    container.querySelector('[data-panel="evaluation-center"] input[value="maintainer"]').click();
    await flushReact(4);
    assert.ok(container.querySelector('[data-eval-role="maintainer"]'));
    assert.ok(container.textContent.includes('weekly-brief-job'));

    // 6. R22 / R22.5 Analytics Management tab
    container.querySelector('[data-system-tab="analytics"]').click();
    await flushReact(6);
    assert.ok(container.querySelector('[data-panel="analytics-management"]'));
    assert.ok(calls.some((c) => c.url.endsWith('/api/research/analytics/metrics')));
    container.querySelector('[data-metric-lookup-submit]').click();
    await flushReact(6);
    assert.ok(calls.some((c) => c.url.includes('/api/research/analytics/metrics/risk.max_drawdown?version=1.0.0')));
    assert.ok(container.querySelector('[data-metric-lookup-result]'));

    // Execute every POST workbench group & assert X-Research-User-Action: ?1 on ALL 10 POST endpoints
    const subtabs = [
      ['comparison', ['compare', 'series-changes']],
      ['factors_splits', ['splits', 'factors/review']],
      ['scores_impact', ['scores/trace', 'scores/replay', 'impact']],
      ['nav_trials_roe', ['nav-history/drawdown', 'trials/audit', 'roe/trace']],
    ];
    for (const [tabVal, toolKeys] of subtabs) {
      container.querySelector(`[data-panel="analytics-management"] input[value="${tabVal}"]`).click();
      await flushReact(4);
      for (const toolKey of toolKeys) {
        const runBtn = container.querySelector(`[data-analytics-run="${toolKey}"]`);
        assert.ok(runBtn, `Missing run button for ${toolKey}`);
        runBtn.click();
        await flushReact(6);
        assert.ok(
          calls.some(
            (c) =>
              c.method === 'POST' &&
              c.url.endsWith(`/api/research/analytics/${toolKey}`) &&
              c.headers['X-Research-User-Action'] === '?1',
          ),
          `Expected POST /api/research/analytics/${toolKey} with X-Research-User-Action: ?1`,
        );
      }
    }

    // Non-admin permission boundary: switch to regular member -> maintainer disabled & retention/versions blocked
    handle.render({
      children: h(shell.SettingsWorkbench, {
        ...baseSettingsProps,
        account: { id: 'member-2', username: 'bob', role: 'user' },
      }),
    });
    await flushReact(6);
    assert.equal(container.querySelector('[data-system-diagnostics-drilldown]'), null);
    container.querySelector('[data-system-tab="retention"]').click();
    await flushReact(4);
    assert.ok(container.textContent.includes('仅对管理员开放'));
    container.querySelector('[data-system-tab="evaluation"]').click();
    await flushReact(4);
    const maintainerRadio = container.querySelector('[data-panel="evaluation-center"] input[value="maintainer"]');
    assert.equal(maintainerRadio?.disabled, true, 'Non-admin must not access Maintainer view');
  } finally {
    handle?.dispose();
    for (const key of patchedKeys) {
      if (prevGlobals[key]) Object.defineProperty(globalThis, key, prevGlobals[key]);
      else delete globalThis[key];
    }
  }
});
