import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire, stripTypeScriptTypes } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import { parseRoute } from '../../app/research_web/ui/core.mjs';
import { primaryRailModel } from '../../app/research_web/ui/shell.mjs';
import { fileURLToPath, pathToFileURL } from 'node:url';

const rootDir = path.resolve(fileURLToPath(new URL('../../', import.meta.url)));
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');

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

    const parts = sel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|:[a-zA-Z0-9_-]+(?:\([^)]*\))?|[a-zA-Z0-9_-]+)/g);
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
      } else if (part.startsWith(':not(')) {
        const inner = part.slice(5, -1);
        if (matchSimpleSelector(el, inner)) return false;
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
      this.code = init.code ?? '';
      this.shiftKey = Boolean(init.shiftKey);
      this.ctrlKey = Boolean(init.ctrlKey);
      this.altKey = Boolean(init.altKey);
      this.metaKey = Boolean(init.metaKey);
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
    get previousSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx > 0 ? this.parentNode.childNodes[idx - 1] ?? null : null;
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
        for (const item of [...child.childNodes]) {
          this.insertBefore(item, referenceNode);
        }
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      if (!referenceNode) {
        this.childNodes.push(child);
      } else {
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
      const path = [];
      let curr = this;
      while (curr) {
        path.push(curr);
        curr = curr.parentNode;
      }
      for (let i = path.length - 1; i >= 1; i -= 1) {
        if (event._propagationStopped) break;
        const target = path[i];
        event.currentTarget = target;
        const handlers = target[listenersSymbol]?.get(event.type);
        if (handlers) {
          for (const { handler, capture } of [...handlers]) {
            if (!capture) continue;
            if (typeof handler === 'function') handler.call(target, event);
            else if (handler && typeof handler.handleEvent === 'function') handler.handleEvent(event);
          }
        }
      }
      if (!event._propagationStopped) {
        event.currentTarget = this;
        const selfHandlers = this[listenersSymbol]?.get(event.type);
        if (selfHandlers) {
          for (const { handler } of [...selfHandlers]) {
            if (typeof handler === 'function') handler.call(this, event);
            else if (handler && typeof handler.handleEvent === 'function') handler.handleEvent(event);
          }
        }
      }
      if (event.bubbles) {
        for (let i = 1; i < path.length; i += 1) {
          if (event._propagationStopped) break;
          const target = path[i];
          event.currentTarget = target;
          const handlers = target[listenersSymbol]?.get(event.type);
          if (handlers) {
            for (const { handler, capture } of [...handlers]) {
              if (capture) continue;
              if (typeof handler === 'function') handler.call(target, event);
              else if (handler && typeof handler.handleEvent === 'function') handler.handleEvent(event);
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
    get nodeValue() { return this._data; }
    set nodeValue(v) { this._data = String(v ?? ''); }
    get data() { return this._data; }
    set data(v) { this._data = String(v ?? ''); }
  }

  class DomComment extends DomNode {
    constructor(data, ownerDocument) {
      super(8, '#comment', ownerDocument);
      this._data = String(data ?? '');
    }
    get nodeValue() { return this._data; }
    set nodeValue(v) { this._data = String(v ?? ''); }
  }

  class DomElement extends DomNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase(), ownerDocument);
      this.tagName = tagName.toUpperCase();
      this.namespaceURI = 'http://www.w3.org/1999/xhtml';
      this._attrs = new Map();
      this._value = '';
      this._checked = false;
      this.style = {
        setProperty() {},
        removeProperty() {},
      };
      this.dataset = new Proxy({}, {
        get: (_, prop) => {
          const attr = 'data-' + String(prop).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
          return this._attrs.get(attr);
        },
        set: (_, prop, val) => {
          const attr = 'data-' + String(prop).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
          if (val === undefined) this._attrs.delete(attr);
          else this._attrs.set(attr, String(val));
          return true;
        },
      });
    }
    get id() { return this.getAttribute('id') || ''; }
    set id(v) { this.setAttribute('id', v); }
    get className() { return this.getAttribute('class') || ''; }
    set className(v) { this.setAttribute('class', v); }
    get htmlFor() { return this.getAttribute('for') || ''; }
    set htmlFor(v) { this.setAttribute('for', v); }
    get hidden() { return this.hasAttribute('hidden'); }
    set hidden(v) { if (v) this.setAttribute('hidden', ''); else this.removeAttribute('hidden'); }
    get disabled() { return this.hasAttribute('disabled'); }
    set disabled(v) { if (v) this.setAttribute('disabled', ''); else this.removeAttribute('disabled'); }
    get type() {
      if (this.hasAttribute('type')) return this.getAttribute('type');
      return this.tagName === 'BUTTON' ? 'submit' : 'text';
    }
    set type(v) { this.setAttribute('type', v); }
    get options() {
      return this.querySelectorAll('option');
    }
    get selected() {
      return Boolean(this._selected);
    }
    set selected(v) {
      this._selected = Boolean(v);
    }
    get defaultSelected() {
      return this.hasAttribute('selected');
    }
    set defaultSelected(v) {
      if (v) this.setAttribute('selected', '');
      else this.removeAttribute('selected');
    }
    get defaultValue() {
      return this.getAttribute('value') || '';
    }
    set defaultValue(v) {
      this.setAttribute('value', v);
    }
    get value() {
      if (this.tagName === 'SELECT') {
        const opts = this.querySelectorAll('option');
        const selected = opts.find((o) => o._selected);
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
    get checked() { return Boolean(this._checked); }
    set checked(v) { this._checked = Boolean(v); }
    get defaultChecked() { return this.hasAttribute('checked'); }
    set defaultChecked(v) {
      if (v) this.setAttribute('checked', '');
      else this.removeAttribute('checked');
      this._checked = Boolean(v);
    }
    get open() { return this.hasAttribute('open'); }
    set open(v) { if (v) this.setAttribute('open', ''); else this.removeAttribute('open'); }
    get tabIndex() {
      const raw = this.getAttribute('tabindex');
      return raw === null ? -1 : Number(raw);
    }
    set tabIndex(v) { this.setAttribute('tabindex', String(v)); }
    get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = v; }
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
    createElement(tag) { return new DomElement(tag, this); }
    createElementNS(_ns, tag) { return new DomElement(tag, this); }
    createTextNode(data) { return new DomText(data, this); }
    createComment(data) { return new DomComment(data, this); }
    createDocumentFragment() { return new DomNode(11, '#document-fragment', this); }
    getElementById(id) { return this.documentElement.querySelector(`#${id}`); }
    querySelector(sel) { return this.documentElement.querySelector(sel); }
    querySelectorAll(sel) { return this.documentElement.querySelectorAll(sel); }
  }

  const document = new DomDocument();
  const windowObj = {
    document,
    navigator: { userAgent: 'node-dom-shim' },
    Node: DomNode,
    Element: DomElement,
    HTMLElement: DomElement,
    HTMLDialogElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLSelectElement: DomElement,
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
    addEventListener() {},
    removeEventListener() {},
  };
  windowObj.window = windowObj;
  document.defaultView = windowObj;
  return { document, window: windowObj, DomEvent };
}

async function flushReact() {
  await new Promise((resolve) => setTimeout(resolve, 0));
  await new Promise((resolve) => setTimeout(resolve, 0));
}

test('all 13 shell primitives are exported and shell.css obeys strict token rules', () => {
  const componentsSrc = readText('app/research_web/ui_frontend/src/components.tsx');
  const entrySrc = readText('app/research_web/ui_frontend/src/entry.tsx');
  const shellCss = readText('app/research_web/ui_frontend/src/styles/shell.css').replace(/\/\*[\s\S]*?\*\//g, '');
  const tokensCss = readText('app/research_web/ui/tokens.css');
  const appearanceCss = readText('app/research_web/ui/appearance.css');

  for (const name of [
    'GlassSurface',
    'GlassCard',
    'GlassModal',
    'Button',
    'Badge',
    'Field',
    'SecretInput',
    'Select',
    'ToggleSwitch',
    'SegmentedControl',
    'Tabs',
    'StatusBanner',
    'StateView',
  ]) {
    assert.match(componentsSrc, new RegExp(`export function ${name}\\b`), `components.tsx missing ${name}`);
    assert.match(entrySrc, new RegExp(`\\b${name}\\b`), `entry.tsx missing ${name}`);
  }

  const barePx = [...shellCss.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `shell.css has bare px > 3: ${barePx.join(', ')}`);
  assert.deepEqual([...shellCss.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]), []);
  assert.match(shellCss, /@media\s*\(max-width:\s*40rem\)\s*\{[\s\S]*?\.rwb-tabs\[data-orientation='vertical'\]\s*\{[\s\S]*?grid-template-columns:\s*minmax\(0,\s*1fr\);/);

  const definedVars = new Set(
    [...`${tokensCss}\n${appearanceCss}\n${shellCss}`.matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)].map((m) => m[1]),
  );
  for (const match of shellCss.matchAll(/var\((--[a-zA-Z0-9_-]+)\s*(,)?/g)) {
    if (!match[2]) {
      assert.ok(definedVars.has(match[1]), `Unresolved CSS variable without fallback in shell.css: ${match[1]}`);
    }
  }

  // Option A (Linear/macOS borderless raised keycap glider) SegmentedControl standard
  assert.match(componentsSrc, /export function SegmentedControl\([\s\S]*?gliding\s*=\s*true/);
  assert.match(shellCss, /\.rwb-segments\s*>\s*div\s*\{[\s\S]*?border-radius:\s*var\(--radius-md\);/);
  assert.match(shellCss, /\.rwb-glider-pill\s*\{[\s\S]*?border-radius:\s*var\(--radius-sm\);[\s\S]*?border:\s*0;/);
  assert.match(shellCss, /\.rwb-segments input:checked \+ span\s*\{[\s\S]*?color:\s*var\(--text\);[\s\S]*?border:\s*0;/);
});

test('all 13 shell primitives mount in React 19 with full ARIA, className merging, and keyboard behavior', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const dom = createMinimalDom();
  const prevGlobals = {};
  const patchedKeys = [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'KeyboardEvent', 'MouseEvent', 'FocusEvent',
    'requestAnimationFrame', 'cancelAnimationFrame',
  ];
  for (const key of patchedKeys) {
    prevGlobals[key] = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, {
      configurable: true,
      writable: true,
      value: dom.window[key],
    });
  }

  const container = dom.document.createElement('div');
  dom.document.body.appendChild(container);

  const shell = await import(pathToFileURL(shellDistEntry).href);
  let handle = null;
  try {
    handle = shell.mountResearchShell(container, { marker: 'unit-test-shell' });
    await flushReact();

    // 1-4: GlassSurface, GlassCard, Button, Badge
    let buttonClicks = 0;
    handle.render({
      children: h(
        'div',
        null,
        h(shell.GlassSurface, { elevation: 'raised', interactive: true, className: 'custom-surface', 'aria-label': '表面' }, '表面内容'),
        h(
          shell.GlassCard,
          {
            title: '卡片标题',
            subtitle: '卡片副标题',
            glass: true,
            elevated: true,
            compact: true,
            className: 'custom-card',
            actions: h(shell.Badge, { tone: 'success', size: 'sm', className: 'custom-badge' }, '正常'),
            footer: h('span', { className: 'card-foot' }, '页脚'),
          },
          h('p', null, '卡片正文'),
        ),
        h(shell.Button, { variant: 'primary', size: 'lg', pressed: true, className: 'custom-btn', onClick: () => { buttonClicks += 1; } }, '主操作'),
        h(shell.Button, { pending: true, className: 'pending-btn', onClick: () => { buttonClicks += 1; } }, '处理中'),
      ),
    });
    await flushReact();

    const surface = container.querySelector('.rwb-shell-surface');
    assert.ok(surface.className.includes('custom-surface'));
    assert.equal(surface.getAttribute('data-elevation'), 'raised');
    assert.equal(surface.getAttribute('data-interactive'), 'true');

    const card = container.querySelector('.rwb-card');
    assert.ok(card.className.includes('custom-card'));
    assert.equal(card.getAttribute('data-glass'), 'true');
    assert.equal(card.getAttribute('data-elevated'), 'true');
    assert.equal(card.getAttribute('data-compact'), 'true');
    assert.equal(card.querySelector('.rwb-card-subtitle')?.textContent, '卡片副标题');
    assert.equal(card.querySelector('.rwb-card-footer .card-foot')?.textContent, '页脚');
    assert.ok(card.querySelector('.rwb-badge')?.className.includes('custom-badge'));
    assert.equal(card.querySelector('.rwb-badge')?.getAttribute('data-tone'), 'success');

    const primaryBtn = container.querySelector('.custom-btn');
    assert.ok(primaryBtn.className.includes('rwb-button'));
    assert.equal(primaryBtn.getAttribute('data-variant'), 'primary');
    assert.equal(primaryBtn.getAttribute('data-size'), 'lg');
    assert.equal(primaryBtn.getAttribute('aria-pressed'), 'true');
    primaryBtn.click();
    assert.equal(buttonClicks, 1);

    const pendingBtn = container.querySelector('.pending-btn');
    assert.equal(pendingBtn.disabled, true);
    assert.equal(pendingBtn.getAttribute('aria-busy'), 'true');
    pendingBtn.click();
    assert.equal(buttonClicks, 1);

    // 5-7: Field, SecretInput, Select
    handle.render({
      children: h(
        'div',
        null,
        h(
          shell.Field,
          { id: 'api-token', label: '访问密钥', description: '仅保存在系统凭据库', error: '密钥格式无效', required: true },
          (attrs) => h(shell.SecretInput, { ...attrs, className: 'custom-secret', defaultValue: 'sk-123' }),
        ),
        h(
          shell.Select,
          { className: 'custom-select', invalid: true, 'aria-label': '模式选择', defaultValue: 'clear' },
          h('option', { value: 'frosted' }, '磨砂'),
          h('option', { value: 'clear' }, '通透'),
        ),
      ),
    });
    await flushReact();

    const secretInput = container.querySelector('#api-token');
    assert.ok(secretInput.className.includes('rwb-secret-field'));
    assert.ok(secretInput.className.includes('custom-secret'));
    assert.equal(secretInput.getAttribute('type'), 'password');
    assert.equal(secretInput.getAttribute('autocomplete'), 'off');
    assert.equal(secretInput.getAttribute('aria-invalid'), 'true');
    assert.equal(secretInput.getAttribute('aria-required'), 'true');
    assert.equal(secretInput.getAttribute('aria-describedby'), 'api-token-description api-token-error');
    assert.equal(container.querySelector('#api-token-error')?.getAttribute('role'), 'alert');

    const secretToggle = container.querySelector('.rwb-secret-input button');
    assert.equal(secretToggle.getAttribute('aria-pressed'), 'false');
    secretToggle.click();
    await flushReact();
    assert.equal(secretInput.getAttribute('type'), 'text');
    assert.equal(secretToggle.getAttribute('aria-pressed'), 'true');

    const selectEl = container.querySelector('.custom-select');
    assert.ok(selectEl.className.includes('rwb-select'));
    assert.equal(selectEl.getAttribute('aria-invalid'), 'true');

    // 8-10: ToggleSwitch, SegmentedControl, Tabs
    let toggleEvents = [];
    let segValue = 'frosted';
    let tabValue = 'a';
    const renderInteractiveControls = () => {
      handle.render({
        children: h(
          'div',
          null,
          h(shell.ToggleSwitch, {
            label: '高对比度',
            description: '增强边框与文本对比度',
            defaultChecked: false,
            onChange: (e) => toggleEvents.push(e.target.checked),
          }),
          h(shell.SegmentedControl, {
            label: '玻璃层级',
            options: [
              { value: 'frosted', label: '磨砂' },
              { value: 'solid', label: '不透明', disabled: true },
              { value: 'clear', label: '通透' },
            ],
            value: segValue,
            onChange: (next) => {
              segValue = next;
              renderInteractiveControls();
            },
          }),
          h(shell.Tabs, {
            label: '设置分类',
            orientation: 'vertical',
            items: [
              { value: 'a', label: '常规', panel: h('div', null, '常规内容') },
              { value: 'b', label: '禁用项', disabled: true, panel: h('div', null, '禁用内容') },
              { value: 'c', label: '高级', panel: h('div', null, '高级内容') },
            ],
            value: tabValue,
            onChange: (next) => {
              tabValue = next;
              renderInteractiveControls();
            },
          }),
        ),
      });
    };
    renderInteractiveControls();
    await flushReact();

    const switchEl = container.querySelector('input[role="switch"]');
    assert.equal(switchEl.getAttribute('aria-checked'), 'false');
    const enterEvent = new dom.DomEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
    switchEl.dispatchEvent(enterEvent);
    assert.equal(enterEvent.defaultPrevented, true);
    await flushReact();
    assert.equal(switchEl.getAttribute('aria-checked'), 'true');
    assert.deepEqual(toggleEvents, [true]);

    const radioGroup = container.querySelector('[role="radiogroup"]');
    assert.ok(radioGroup);
    const segRadios = radioGroup.querySelectorAll('input[type="radio"]');
    assert.equal(segRadios[1].disabled, true);
    segRadios[0].focus();
    segRadios[0].dispatchEvent(new dom.DomEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }));
    await flushReact();
    assert.equal(segValue, 'clear');
    assert.equal(dom.document.activeElement, segRadios[2]);

    const tablist = container.querySelector('[role="tablist"]');
    assert.equal(tablist.getAttribute('aria-orientation'), 'vertical');
    const tabBtns = tablist.querySelectorAll('[role="tab"]');
    assert.equal(tabBtns[1].disabled, true);
    tabBtns[0].focus();
    tabBtns[0].dispatchEvent(new dom.DomEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }));
    await flushReact();
    assert.equal(tabValue, 'c');
    assert.equal(dom.document.activeElement, tabBtns[2]);
    assert.equal(container.querySelectorAll('[role="tabpanel"]')[2].hidden, false);

    // 11-13: GlassModal (focus trap, Escape, backdrop click, focus restoration), StatusBanner, StateView
    let modalOpen = false;
    let dismissed = 0;
    const renderModalScene = () => {
      handle.render({
        children: h(
          'div',
          null,
          h(shell.Button, { id: 'open-modal-btn', onClick: () => { modalOpen = true; renderModalScene(); } }, '打开弹窗'),
          h(
            shell.GlassModal,
            {
              title: '验证弹窗',
              open: modalOpen,
              size: 'lg',
              onClose: () => {
                modalOpen = false;
                renderModalScene();
              },
              footer: h(shell.Button, { id: 'modal-confirm-btn', variant: 'primary' }, '确认'),
            },
            h('input', { id: 'modal-input', type: 'text', placeholder: '输入值' }),
          ),
          h(shell.StatusBanner, { tone: 'danger', title: '连接失败', onDismiss: () => { dismissed += 1; } }, '请检查配置'),
          h(shell.StateView, { title: '正在加载', variant: 'loading', action: h(shell.Button, null, '重试') }),
          h(shell.StateView, { title: '加载错误', variant: 'error' }),
        ),
      });
    };
    renderModalScene();
    await flushReact();

    const triggerBtn = container.querySelector('#open-modal-btn');
    triggerBtn.focus();
    assert.equal(dom.document.activeElement, triggerBtn);

    triggerBtn.click();
    await flushReact();
    const dialogEl = container.querySelector('dialog.rwb-dialog');
    assert.equal(dialogEl.open, true);
    assert.equal(dialogEl.getAttribute('aria-modal'), 'true');
    assert.equal(dialogEl.getAttribute('data-size'), 'lg');

    const closeBtn = dialogEl.querySelector('header button');
    const confirmBtn = dialogEl.querySelector('#modal-confirm-btn');
    assert.equal(dom.document.activeElement, closeBtn);

    // Tab wrap backward from first -> last
    closeBtn.dispatchEvent(new dom.DomEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true }));
    assert.equal(dom.document.activeElement, confirmBtn);

    // Tab wrap forward from last -> first
    confirmBtn.dispatchEvent(new dom.DomEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }));
    assert.equal(dom.document.activeElement, closeBtn);

    // Clicking inside surface must NOT close modal
    dialogEl.querySelector('.rwb-dialog-surface').dispatchEvent(new dom.DomEvent('click', { bubbles: true }));
    await flushReact();
    assert.equal(modalOpen, true);

    // Clicking dialog backdrop MUST close modal and restore focus
    dialogEl.dispatchEvent(new dom.DomEvent('click', { bubbles: true }));
    await flushReact();
    assert.equal(modalOpen, false);
    assert.equal(dialogEl.open, false);
    assert.equal(dom.document.activeElement, triggerBtn);

    // Reopen and close via Escape
    triggerBtn.click();
    await flushReact();
    assert.equal(dialogEl.open, true);
    dialogEl.dispatchEvent(new dom.DomEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    await flushReact();
    assert.equal(dialogEl.open, false);
    assert.equal(dom.document.activeElement, triggerBtn);

    // StatusBanner & StateView
    const statusBanner = container.querySelector('.rwb-status');
    assert.equal(statusBanner.getAttribute('role'), 'alert');
    statusBanner.querySelector('.rwb-status-actions button').click();
    assert.equal(dismissed, 1);

    const stateViews = container.querySelectorAll('.rwb-state');
    assert.equal(stateViews[0].getAttribute('role'), 'status');
    assert.equal(stateViews[0].getAttribute('aria-busy'), 'true');
    assert.equal(stateViews[1].getAttribute('role'), 'alert');

    // Hardening edge cases:
    // 1. All-disabled Tabs: none selected, none tabIndex=0, all panels hidden
    // 2. Single-enabled SegmentedControl & Tabs: ArrowRight/Home/End do not fire redundant onChange
    // 3. GlassModal: tabIndex=-1 on dialog, [inert] excluded from focus trap, closeOnEscape=false respected
    let redundantSegCalls = 0;
    let redundantTabCalls = 0;
    let lockedEscapeCalls = 0;
    handle.render({
      children: h(
        'div',
        null,
        h(shell.Tabs, {
          label: '全部禁用标签',
          items: [
            { value: 'd1', label: '禁用1', disabled: true, panel: h('div', null, '面板1') },
            { value: 'd2', label: '禁用2', disabled: true, panel: h('div', null, '面板2') },
          ],
          value: 'd1',
          onChange: () => { redundantTabCalls += 1; },
        }),
        h(shell.SegmentedControl, {
          label: '单可用分段',
          options: [
            { value: 'only', label: '唯一可用' },
            { value: 'off', label: '禁用', disabled: true },
          ],
          value: 'only',
          onChange: () => { redundantSegCalls += 1; },
        }),
        h(shell.Tabs, {
          label: '单可用标签',
          items: [
            { value: 'only-tab', label: '唯一标签', panel: h('div', null, '唯一面板') },
            { value: 'off-tab', label: '禁用标签', disabled: true, panel: h('div', null, '禁用面板') },
          ],
          value: 'only-tab',
          onChange: () => { redundantTabCalls += 1; },
        }),
        h(
          shell.GlassModal,
          {
            title: '不可Escape关闭弹窗',
            open: true,
            closeOnEscape: false,
            onClose: () => { lockedEscapeCalls += 1; },
            footer: h('div', { inert: true }, h(shell.Button, { id: 'inert-btn' }, '惰性按钮')),
          },
          h('input', { id: 'active-modal-input', type: 'text' }),
        ),
      ),
    });
    await flushReact();

    const tablists = container.querySelectorAll('[role="tablist"]');
    const allDisabledTabs = tablists[0].querySelectorAll('[role="tab"]');
    assert.equal(allDisabledTabs[0].getAttribute('aria-selected'), 'false');
    assert.equal(allDisabledTabs[0].getAttribute('tabindex'), '-1');
    assert.equal(container.querySelectorAll('[role="tabpanel"]')[0].hidden, true);
    assert.equal(container.querySelectorAll('[role="tabpanel"]')[1].hidden, true);

    const singleSegRadio = container.querySelector('.rwb-segments input[type="radio"]');
    singleSegRadio.dispatchEvent(new dom.DomEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }));
    assert.equal(redundantSegCalls, 0);

    const singleTabBtn = tablists[1].querySelector('[role="tab"]');
    singleTabBtn.dispatchEvent(new dom.DomEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }));
    assert.equal(redundantTabCalls, 0);

    const lockedDialog = container.querySelector('dialog.rwb-dialog');
    assert.equal(lockedDialog.getAttribute('tabindex'), '-1');
    const modalCloseBtn = lockedDialog.querySelector('header button');
    const modalInput = lockedDialog.querySelector('#active-modal-input');
    modalInput.focus();
    // Tab from modalInput must skip inert #inert-btn and wrap back to header close button
    modalInput.dispatchEvent(new dom.DomEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }));
    assert.equal(dom.document.activeElement === modalCloseBtn, true);

    lockedDialog.dispatchEvent(new dom.DomEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    lockedDialog.dispatchEvent(new dom.DomEvent('cancel', { bubbles: false, cancelable: true }));
    await flushReact();
    assert.equal(lockedEscapeCalls, 0);
  } finally {
    handle?.dispose();
    await flushReact();
    for (const key of patchedKeys) {
      if (prevGlobals[key]) Object.defineProperty(globalThis, key, prevGlobals[key]);
      else delete globalThis[key];
    }
  }
});


function installR1DomHarness() {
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
    Event: globalThis.Event,
    CustomEvent: globalThis.CustomEvent,
    DOMParser: globalThis.DOMParser,
    ResizeObserver: globalThis.ResizeObserver,
    echarts: globalThis.echarts,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
    addEventListener: globalThis.addEventListener,
    removeEventListener: globalThis.removeEventListener,
    dispatchEvent: globalThis.dispatchEvent,
  };

  class FakeEvent {
    constructor(type, opts = {}) {
      this.type = type;
      this.bubbles = Boolean(opts.bubbles);
      this.cancelable = Boolean(opts.cancelable);
      this.defaultPrevented = false;
      this.target = null;
      this.currentTarget = null;
    }
    preventDefault() {
      if (this.cancelable) this.defaultPrevented = true;
    }
    stopPropagation() {}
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
    replaceWith(...nodes) {
      const parent = this.parentNode;
      if (!parent) return;
      for (const n of nodes) {
        parent.insertBefore(typeof n === 'string' ? this.ownerDocument.createTextNode(n) : n, this);
      }
      parent.removeChild(this);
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
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, new Set());
      this._listeners.get(type).add(fn);
    }
    removeEventListener(type, fn) {
      this._listeners.get(type)?.delete(fn);
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      let cur = this;
      while (cur) {
        event.currentTarget = cur;
        for (const fn of cur._listeners.get(event.type) || []) {
          fn.call(cur, event);
        }
        if (!event.bubbles) break;
        cur = cur.parentNode;
      }
      return !event.defaultPrevented;
    }
  }

  class FakeElement extends FakeNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase());
      this.tagName = tagName.toUpperCase();
      this.ownerDocument = ownerDocument;
      this.attributes = new Map();
      this.style = {};
      this.dataset = {};
      this._innerHTML = '';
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
        toggle: (name, force) => {
          const has = this.classList.contains(name);
          const next = force === undefined ? !has : Boolean(force);
          if (next) this.classList.add(name);
          else this.classList.remove(name);
          return next;
        },
      };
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
      this.setAttribute('class', v);
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = v == null ? '' : String(v);
    }
    get options() {
      return this.tagName === 'SELECT' ? this.querySelectorAll('option') : undefined;
    }
    get innerHTML() {
      if (this.childNodes.length > 0) {
        const serialize = (n) => {
          if (n.nodeType === 3) return n.nodeValue ?? '';
          if (n.nodeType === 1) {
            const tag = n.tagName.toLowerCase();
            const attrs = [...n.attributes.entries()].map(([k, v]) => ` ${k}="${v}"`).join('');
            return `<${tag}${attrs}>${n.childNodes.map(serialize).join('')}</${tag}>`;
          }
          return '';
        };
        return this.childNodes.map(serialize).join('');
      }
      return this._innerHTML;
    }
    set innerHTML(v) {
      this._innerHTML = String(v ?? '');
      this.childNodes = [];
    }
    setAttribute(name, value) {
      const k = String(name);
      const v = String(value ?? '');
      this.attributes.set(k, v);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[camel] = v;
      }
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
    closest(selector) {
      for (let node = this; node; node = node.parentElement) {
        if (selector.split(',').some(part => node.matches(part))) return node;
      }
      return null;
    }
    matches(selector) {
      const s = selector.trim();
      if (s.startsWith('#')) return this.id === s.slice(1);
      if (s.startsWith('.')) return this.classList.contains(s.slice(1));
      const compound = /^([a-z]+)(\[.+\])$/i.exec(s);
      if (compound) return this.matches(compound[1]) && this.matches(compound[2]);
      const attrMatch = /^\[([a-z0-9_-]+)(?:="([^"]*)")?\]$/i.exec(s);
      if (attrMatch) {
        if (!this.hasAttribute(attrMatch[1])) return false;
        return attrMatch[2] === undefined || this.getAttribute(attrMatch[1]) === attrMatch[2];
      }
      return this.tagName === s.toUpperCase();
    }
    querySelectorAll(selector) {
      const parts = selector.split(',').map((p) => p.trim()).filter(Boolean);
      const out = [];
      const walk = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (parts.some((p) => child.matches(p))) out.push(child);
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
    focus() {}
    click() {
      this.dispatchEvent(new FakeEvent('click', { bubbles: true, cancelable: true }));
    }
  }

  const doc = {
    nodeType: 9,
    body: null,
    head: null,
    activeElement: null,
    createElement(tag) {
      return new FakeElement(tag, doc);
    },
    createElementNS(_ns, tag) {
      return new FakeElement(tag, doc);
    },
    createTextNode(text) {
      const n = new FakeNode(3, '#text');
      n.nodeValue = String(text ?? '');
      n.ownerDocument = doc;
      return n;
    },
    createComment(text) {
      const n = new FakeNode(8, '#comment');
      n.nodeValue = String(text ?? '');
      n.ownerDocument = doc;
      return n;
    },
    createDocumentFragment() {
      const n = new FakeNode(11, '#document-fragment');
      n.ownerDocument = doc;
      return n;
    },
    addEventListener() {},
    removeEventListener() {},
    getElementById(id) {
      return doc.body.querySelector(`#${id}`);
    },
    querySelector(sel) {
      return doc.body.querySelector(sel);
    },
    querySelectorAll(sel) {
      return doc.body.querySelectorAll(sel);
    },
  };
  doc.body = new FakeElement('body', doc);
  doc.head = new FakeElement('head', doc);
  doc.defaultView = globalThis;

  const observers = [];
  const chartCalls = { init: 0, setOption: 0, resize: 0, dispose: 0 };

  class FakeSubElement extends FakeElement {}
  globalThis.Node = FakeNode;
  globalThis.Element = FakeElement;
  globalThis.HTMLElement = FakeElement;
  globalThis.SVGElement = FakeSubElement;
  globalThis.HTMLIFrameElement = FakeSubElement;
  globalThis.HTMLInputElement = FakeSubElement;
  globalThis.HTMLTextAreaElement = FakeSubElement;
  globalThis.HTMLSelectElement = FakeSubElement;
  globalThis.Event = FakeEvent;
  globalThis.CustomEvent = FakeEvent;
  globalThis.DOMParser = class FakeDOMParser {
    parseFromString(markup) {
      const body = doc.createElement('body');
      const raw = String(markup ?? '').trim();
      const m = /^<([a-zA-Z0-9-]+)([^>]*)>([\s\S]*)<\/\1>$/.exec(raw);
      if (m) {
        const el = doc.createElement(m[1]);
        for (const am of m[2].matchAll(/([a-zA-Z0-9_-]+)=["']([^"']*)["']/g)) {
          el.setAttribute(am[1], am[2]);
        }
        el.textContent = m[3];
        body.appendChild(el);
      } else if (raw) {
        body.appendChild(doc.createTextNode(raw));
      }
      return { body };
    }
  };
  globalThis.document = doc;
  globalThis.window = globalThis;
  const winListeners = new Map();
  globalThis.addEventListener = (t, fn) => {
    if (!winListeners.has(t)) winListeners.set(t, new Set());
    winListeners.get(t).add(fn);
  };
  globalThis.removeEventListener = (t, fn) => {
    winListeners.get(t)?.delete(fn);
  };
  globalThis.dispatchEvent = (ev) => {
    for (const fn of winListeners.get(ev?.type) || []) fn(ev);
    return true;
  };
  globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0);
  globalThis.cancelAnimationFrame = (id) => clearTimeout(id);
  globalThis.ResizeObserver = class {
    constructor(cb) {
      this.cb = cb;
      observers.push(this);
    }
    observe() {}
    disconnect() {
      this.disconnected = true;
    }
    trigger() {
      this.cb([]);
    }
  };
  globalThis.echarts = {
    init() {
      chartCalls.init += 1;
      return {
        setOption() {
          chartCalls.setOption += 1;
        },
        resize() {
          chartCalls.resize += 1;
        },
        dispose() {
          chartCalls.dispose += 1;
        },
      };
    },
  };

  return {
    doc,
    Event: FakeEvent,
    hasWindowListener: type => Boolean(winListeners.get(type)?.size),
    observers,
    chartCalls,
    cleanup() {
      Object.assign(globalThis, prev);
    },
  };
}

test('R1 createWorkbench mounts FinGPTWorkspace, MarketWorkspace, AssetWorkspace, preserves preserveFinGPT & LegacyMarkup', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const path = await import('node:path');
  const url = await import('node:url');
  const root = path.resolve(path.dirname(url.fileURLToPath(import.meta.url)), '../..');
  const env = installR1DomHarness();
  try {
    const { createWorkbench } = await import(url.pathToFileURL(shellDistEntry).href);
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);

    const flush = async () => {
      await new Promise((r) => setTimeout(r, 30));
    };

    const { primaryRailModel } = await import(url.pathToFileURL(path.join(root, 'app/research_web/ui/shell.mjs')).href);
    const { topbarModel } = await import(url.pathToFileURL(path.join(root, 'app/research_web/ui/shell-bridge.mjs')).href);
    const baseShell = {
      className: 'app-shell',
      topbar: topbarModel({
        route: { page: 'fingpt', raw: '#/fingpt' },
        activePage: 'fingpt',
        title: 'FinGPT',
        searchQuery: '',
        runtimeBadge: null,
        accountSummary: { label: '单用户', userId: 'acct-1' },
      }),
      rail: primaryRailModel({
        page: 'fingpt',
        brandHref: '#/fingpt',
        items: [],
        engine: { isClawNative: false, modeLabel: 'Native', statusLabel: '已连接' },
        accountSummary: { label: '单用户', userId: 'acct-1' },
      }),
      sidebar: null,
      context: null,
      overlays: '',
      preserveFinGPT: false,
      appearance: null,
    };

    // 1. FinGPTWorkspace mount + XSS safety + stable #prompt across streaming tokens
    let submitted = null;
    wb.paint({
      ...baseShell,
      page: '',
      fingpt: {
        page: 'fingpt',
        accountNamespace: 'acct-1',
        title: 'FinGPT',
        sessionId: 's-1',
        messages: [
          {
            id: 'm1',
            role: 'assistant',
            content: '看 [JS](javascript:alert(1)) 与 [协议相对](//evil.example/payload) 与 [安全内链](/assets/600519) 与 **核心结论**',
            citations: [{ id: 'c1', title: '一季报', source: 'Wind', href: 'https://example.com/r' }],
            approvals: [{ id: 'ap-1', title: '确认导入', status: 'pending' }],
          },
        ],
        streaming: true,
        draft: '初稿问题',
        model: 'm-fast',
        modelOptions: [{ value: 'm-fast', label: 'Fast' }],
        researchDepth: 'quick',
        researchDepthOptions: [
          { value: 'quick', label: '快速' },
          { value: 'deep', label: '深度' },
          { value: 'agent', label: 'Agent' },
          { value: 'specialist', label: '专家' },
        ],
        researchAsOf: '2026-10-01',
        researchSourceScope: 'datahub',
        researchSourceScopes: ['datahub', 'web'],
        researchSourceOptions: [
          { value: 'datahub', label: 'DataHub' },
          { value: 'web', label: '网页' },
          { value: 'uploads', label: '上传' },
        ],
        quickSkills: [{ id: 's1', label: '财报速读', prompt: '速读财报' }],
        specialist: { active: true, title: '专家研究', budgetTokens: '64k' },
        pendingQuestionnaire: {
          id: 'q-1',
          title: '参数确认',
          status: 'pending',
          fields: [{ id: 'f1', label: '口径', type: 'text', value: 'TTM' }],
        },
        onSubmit: (p) => {
          submitted = p;
        },
      },
    });
    await flush();
    const prompt1 = container.querySelector('#prompt');
    assert.ok(prompt1);
    assert.ok(container.querySelector('[data-specialist-budget]'));
    assert.ok(container.querySelector('[data-specialist-confirm]'));
    assert.ok(container.querySelector('[data-cancel]'));
    assert.ok(container.querySelector('[data-upload]'));
    assert.ok(container.querySelector('[data-slash-search]'));
    assert.ok(container.querySelector('[data-skill-shortcut]'));
    assert.ok(container.querySelector('[data-new]'));
    const copyBtn = container.querySelector('[data-copy-message="0"]');
    assert.ok(copyBtn);
    assert.equal(copyBtn.getAttribute('data-copy-session'), 's-1');
    const fbGood = container.querySelector('[data-answer-feedback="good"]');
    assert.ok(fbGood);
    assert.equal(fbGood.getAttribute('data-message'), 'm1');
    const apApprove = container.querySelector('[data-approval="ap-1"]');
    assert.ok(apApprove);
    assert.equal(apApprove.getAttribute('data-decision'), 'approve');
    const qForm = container.querySelector('[data-question-form="q-1"]');
    assert.ok(qForm);
    assert.equal(qForm.getAttribute('data-q-session'), 's-1');
    assert.equal(container.querySelectorAll('[data-research-source]').length, 3);
    const mdLinks = container.querySelectorAll('.rwb-md-link');
    assert.equal(mdLinks.length, 1);
    assert.equal(mdLinks[0].getAttribute('href'), '/assets/600519');
    assert.equal(container.querySelectorAll('.rwb-md-blocked-link').length, 2);

    // Re-paint streaming token update on same account: #prompt node identity stays stable
    wb.paint({
      ...baseShell,
      page: '',
      fingpt: {
        page: 'fingpt',
        accountNamespace: 'acct-1',
        title: 'FinGPT',
        messages: [{ id: 'm1', role: 'assistant', content: '流式追加文本', streaming: true }],
        streaming: true,
        draft: '初稿问题',
        model: 'm-fast',
        modelOptions: [{ value: 'm-fast', label: 'Fast' }],
        researchDepth: 'quick',
        researchDepthOptions: [{ value: 'quick', label: '快速' }],
        researchAsOf: '2026-10-01',
        researchSourceScope: 'datahub',
        researchSourceScopes: ['datahub'],
        researchSourceOptions: [{ value: 'datahub', label: 'DataHub' }],
        quickSkills: [],
        onSubmit: (p) => {
          submitted = p;
        },
      },
    });
    await flush();
    assert.equal(container.querySelector('#prompt'), prompt1);
    container.querySelector('#composer').dispatchEvent(new env.Event('submit', { bubbles: true, cancelable: true }));
    assert.deepEqual(submitted, { prompt: '初稿问题', sessionId: undefined });

    // 1b. #/qa coexists [data-qa-app], session toolbar, [data-reload-session], and #composer/#prompt
    wb.paint({
      ...baseShell,
      page: '',
      fingpt: {
        page: 'qa',
        accountNamespace: 'acct-1',
        title: 'QA',
        sessionId: 's-qa-1',
        error: '读取失败',
        contextExpanded: false,
        messages: [],
        streaming: false,
        draft: '',
        model: 'm-fast',
        modelOptions: [{ value: 'm-fast', label: 'Fast' }],
        researchDepth: 'quick',
        researchDepthOptions: [{ value: 'quick', label: '快速' }],
        researchAsOf: '',
        researchSourceScope: 'datahub',
        researchSourceOptions: [{ value: 'datahub', label: 'DataHub' }],
        quickSkills: [],
      },
    });
    await flush();
    assert.ok(container.querySelector('[data-qa-app]'));
    assert.ok(container.querySelector('[data-reload-session]'));
    const qaToolbar = container.querySelector('.session-toolbar');
    assert.ok(qaToolbar?.querySelector('[data-toggle-context]'));
    assert.ok(container.querySelector('#composer'));
    assert.ok(container.querySelector('#prompt'));

    // 1c. #/claw session-level approvals, stepped QuestionnaireCard, claw composer menu & data-cm-open
    wb.paint({
      ...baseShell,
      page: '',
      fingpt: {
        page: 'claw',
        accountNamespace: 'acct-1',
        title: 'Claw',
        sessionId: 's-claw-9',
        messages: [],
        streaming: false,
        draft: '',
        model: 'm-fast',
        modelOptions: [{ value: 'm-fast', label: 'Fast' }],
        researchDepth: 'quick',
        researchDepthOptions: [{ value: 'quick', label: '快速' }],
        researchAsOf: '',
        researchSourceScope: 'datahub',
        researchSourceOptions: [{ value: 'datahub', label: 'DataHub' }],
        quickSkills: [],
        clawCommandsOpen: true,
        clawCommandView: 'root',
        clawCommandItems: [{ id: 'cmd-1', label: '选择技能', description: 'desc' }],
        approvals: [{ id: 'apr-s1', title: '会话审批', detail: '请确认', status: 'pending' }],
        pendingQuestionnaire: {
          id: 'qs-1',
          title: '分步问卷',
          status: 'pending',
          activeIndex: 0,
          fields: [],
          steps: [{ id: 'st-0', question: '请选择口径', options: [{ value: 'TTM', label: 'TTM' }], selected: ['TTM'] }],
        },
      },
    });
    await flush();
    assert.ok(container.querySelector('[data-approval="apr-s1"]'));
    assert.equal(container.querySelector('[data-question-form="qs-1"]')?.getAttribute('data-q-index'), '0');
    assert.ok(container.querySelectorAll('input').some((el) => el.name === 'selection-0'));
    assert.ok(
      container.querySelectorAll('textarea').some((el) => (el.name || el.getAttribute('name')) === 'custom-0'),
    );
    assert.ok(container.querySelector('#claw-composer-menu'));
    assert.equal(container.querySelector('#composer-add')?.getAttribute('data-cm-open'), 'root');
    assert.equal(container.querySelector('#composer-model')?.getAttribute('data-cm-open'), 'models');

    // busy=true disables controls, then busy=false cleanly clears disabled (no sticky disabled)
    wb.paint({
      ...baseShell,
      page: '',
      fingpt: {
        page: 'claw',
        accountNamespace: 'acct-1',
        title: 'Claw',
        sessionId: 's-claw-9',
        messages: [],
        streaming: false,
        busy: true,
        draft: '',
        model: 'm-fast',
        modelOptions: [{ value: 'm-fast', label: 'Fast' }],
        researchDepth: 'quick',
        researchDepthOptions: [{ value: 'quick', label: '快速' }],
        researchAsOf: '',
        researchSourceScope: 'datahub',
        researchSourceOptions: [{ value: 'datahub', label: 'DataHub' }],
        quickSkills: [],
        approvals: [{ id: 'apr-s1', title: '会话审批', detail: '请确认', status: 'pending' }],
        pendingQuestionnaire: {
          id: 'qs-1',
          title: '分步问卷',
          status: 'pending',
          activeIndex: 0,
          fields: [],
          steps: [{ id: 'st-0', question: '请选择口径', options: [{ value: 'TTM', label: 'TTM' }], selected: ['TTM'] }],
        },
      },
    });
    await flush();
    const isBtnDisabled = (el) => Boolean(el && (el.disabled || el.hasAttribute('disabled')));
    assert.equal(isBtnDisabled(container.querySelector('[data-approval="apr-s1"]')), true);
    assert.equal(isBtnDisabled(container.querySelector('[data-questionnaire-submit="qs-1"]')), true);
    assert.equal(isBtnDisabled(container.querySelector('#composer-add')), true);
    assert.equal(isBtnDisabled(container.querySelector('#composer-model')), true);

    wb.paint({
      ...baseShell,
      page: '',
      fingpt: {
        page: 'claw',
        accountNamespace: 'acct-1',
        title: 'Claw',
        sessionId: 's-claw-9',
        messages: [],
        streaming: false,
        busy: false,
        draft: '',
        model: 'm-fast',
        modelOptions: [{ value: 'm-fast', label: 'Fast' }],
        researchDepth: 'quick',
        researchDepthOptions: [{ value: 'quick', label: '快速' }],
        researchAsOf: '',
        researchSourceScope: 'datahub',
        researchSourceOptions: [{ value: 'datahub', label: 'DataHub' }],
        quickSkills: [],
        approvals: [{ id: 'apr-s1', title: '会话审批', detail: '请确认', status: 'pending' }],
        pendingQuestionnaire: {
          id: 'qs-1',
          title: '分步问卷',
          status: 'pending',
          activeIndex: 0,
          fields: [],
          steps: [{ id: 'st-0', question: '请选择口径', options: [{ value: 'TTM', label: 'TTM' }], selected: ['TTM'] }],
        },
      },
    });
    await flush();
    assert.equal(isBtnDisabled(container.querySelector('[data-approval="apr-s1"]')), false);
    assert.equal(isBtnDisabled(container.querySelector('[data-questionnaire-submit="qs-1"]')), false);
    assert.equal(isBtnDisabled(container.querySelector('#composer-add')), false);
    assert.equal(isBtnDisabled(container.querySelector('#composer-model')), false);

    // 2. preserveFinGPT native iframe frame takes precedence over fingpt model
    wb.paint({
      ...baseShell,
      preserveFinGPT: true,
      page: '<div class="fingpt-native-frame">native</div>',
      fingpt: {
        page: 'fingpt',
        accountNamespace: 'acct-1',
        title: 'FinGPT',
        messages: [],
        streaming: false,
        draft: '',
        model: 'm-fast',
        modelOptions: [{ value: 'm-fast', label: 'Fast' }],
        researchDepth: 'standard',
        researchDepthOptions: [{ value: 'standard', label: '标准' }],
        researchAsOf: '',
        researchSourceScope: 'all',
        researchSourceOptions: [{ value: 'all', label: '全源' }],
        quickSkills: [],
      },
    });
    await flush();
    assert.equal(container.querySelector('[data-rwb-react-fingpt="true"]'), null);
    assert.ok(container.querySelector('.page-content').innerHTML.includes('fingpt-native-frame'));

    // 3. MarketWorkspace native React 3-view hub + preview drawer (macro & cockpit moved to Strategy workspaces)
    for (const view of ['dashboard', 'ranking', 'sectors']) {
      wb.paint({
        ...baseShell,
        page: '',
        market: {
          activeView: view,
          globalIndices: [
            { index_id: 'SSE', symbol: '000001.SH', market: 'CN', name: '上证综指', price: 3300, change: 38, change_pct: 1.2, daily_bars: [{ close: 3260 }, { close: 3300 }] },
          ],
          allQuotes: [
            { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 1.2, amount: 4e9, turnover_pct: 0.4 },
          ],
          industryFlows: [
            { board_id: 'BK001', name: '白酒', change_pct: 2.1, main_net: 1.2e9 },
          ],
          limitUpRows: [
            { symbol: '600519.SH', name: '贵州茅台', industry: '白酒', price: 1520, change_pct: 10.0, limit_up_days: 1 },
          ],
          crossAssetItems: [
            { id: 'FTSE_A50', code: 'FTSE_A50', label: '富时A50', category: 'equity_fx', price: 13200, change_pct: 0.45, href: 'https://example.com/a50' },
          ],
          holdingsBySymbol: {
            '600519.SH': { symbol: '600519.SH', name: '贵州茅台', trade_date: '2026-12-20' },
          },
        },
      });
      await flush();
      const hubNode = container.querySelector('[data-rwb-react-market="true"]');
      assert.ok(hubNode, `MarketWorkspace must mount for ${view}`);
      assert.equal(hubNode.getAttribute('data-market-hub'), view);
      if (view === 'dashboard') {
        const tapeLink = container.querySelector('.rwb-mkt-tape-item');
        assert.ok(tapeLink);
        assert.equal(tapeLink.tagName, 'A');
        assert.equal(tapeLink.getAttribute('target'), '_blank');
        assert.equal(tapeLink.getAttribute('rel'), 'noopener noreferrer');
        assert.ok(container.querySelector('[data-mkt-slot="dash-holdings-watchlist"]'));
      }
      if (view === 'sectors') {
        const tableWrap = container.querySelector('.rwb-mkt-table-wrap');
        assert.ok(tableWrap);
        assert.equal(tableWrap.getAttribute('tabindex'), '0');
        assert.equal(tableWrap.getAttribute('role'), 'region');
      }
    }

    // 4. AssetWorkspace: <rwb-watchlist-import> namespace/draft isolation + indexes workbench view
    wb.paint({
      ...baseShell,
      page: '',
      assets: {
        section: 'assets',
        accountNamespace: 'acct-A',
        draftInstanceId: 'draft-A',
        symbol: '600519.SH',
        assetIdentity: 'stock:600519.SH',
        assetName: '贵州茅台',
        activeTopic: 'overview',
        title: '贵州茅台',
        listDrawerOpen: true,
        listsJson: JSON.stringify([{ id: 'l1', name: '核心持仓' }]),
        topicTabs: [{ id: 'overview', label: '概览', active: true }],
      },
    });
    await flush();
    const importElA = container.querySelector('rwb-watchlist-import');
    assert.ok(importElA);
    assert.equal(importElA.getAttribute('data-account-namespace'), 'acct-A');

    wb.paint({
      ...baseShell,
      page: '',
      assets: {
        section: 'assets',
        accountNamespace: 'acct-B',
        draftInstanceId: 'draft-B',
        symbol: '600519.SH',
        assetIdentity: 'stock:600519.SH',
        assetName: '贵州茅台',
        activeTopic: 'news',
        title: '贵州茅台',
        listDrawerOpen: true,
        listsJson: '[]',
        watchlists: [{ id: 'wl-1', name: '核心持仓' }],
        topicTabs: [{ id: 'news', label: '资讯', active: true }],
        topicBlocks: [
          {
            id: 'news-items',
            title: '相关资讯',
            items: [
              { id: 'n-bad', title: '恶意协议相对', href: '//evil.example/payload' },
              { id: 'n-ok', title: '官方公告', href: 'https://example.com/ok' },
            ],
          },
        ],
      },
    });
    await flush();
    const importElB = container.querySelector('rwb-watchlist-import');
    assert.ok(importElB);
    assert.notEqual(importElB, importElA);
    assert.equal(importElB.getAttribute('data-account-namespace'), 'acct-B');
    assert.ok(container.querySelector('[data-asset-select]'));
    assert.ok(container.querySelector('[data-asset-observation]'));
    assert.ok(container.querySelector('[data-watchlist-item]'));
    assert.ok(container.querySelector('[data-asset-note]'));
    assert.ok(container.querySelector('[data-asset-alert]'));
    assert.ok(container.querySelector('[data-asset-news-slot]'));
    const topicLinks = container.querySelector('.asset-topic-list')?.querySelectorAll('a') || [];
    assert.equal(topicLinks.length, 1);
    assert.equal(topicLinks[0].getAttribute('href'), 'https://example.com/ok');
    assert.equal(topicLinks[0].getAttribute('rel'), 'noopener noreferrer');

    wb.paint({
      ...baseShell,
      page: '',
      assets: {
        section: 'assets',
        landingMode: 'search',
        accountNamespace: 'acct-B',
        draftInstanceId: 'draft-search',
        symbol: '',
        assetIdentity: '',
        assetName: '全市场看盘',
        activeTopic: 'overview',
        title: '全市场看盘',
        topicTabs: [],
      },
    });
    await flush();
    assert.equal(container.querySelector('[data-workbench-query]'), null);

    // 5. Unmigrated modules continue rendering via LegacyMarkup
    wb.paint({
      ...baseShell,
      page: '<div data-legacy-intel="true">Discovery Intel</div>',
    });
    await flush();
    assert.ok(container.querySelector('.page-content').innerHTML.includes('data-legacy-intel="true"'));
  } finally {
    env.cleanup();
  }
});

async function checkFlyoutKeyboard(env, trigger, items, menu) {
  const links = new Map(items.map(el => [el.getAttribute('href'), el]));
  const failures = [];
  function press(from, key, expected, profile) {
    links.get(from).focus();
    const event = Object.assign(new env.Event('keydown', { bubbles: true, cancelable: true }), { key });
    env.doc.activeElement.dispatchEvent(event);
    const actual = env.doc.activeElement.getAttribute('href');
    if (!event.defaultPrevented || actual !== expected) failures.push({ profile, from, key, expected, actual });
  }
  // Verify keyboard cycling skips hidden menu items via both checkVisibility and getClientRects.
  const hiddenHrefs = [menu[1], menu[2]];
  for (const profile of ['all', 'filtered', 'filtered-rects']) {
    const visible = menu.filter(url => profile === 'all' || !hiddenHrefs.includes(url));
    for (const [url, el] of links) {
      const shown = visible.includes(url);
      el.checkVisibility = profile === 'filtered-rects' ? undefined : () => shown;
      el.getClientRects = () => shown ? [{}] : [];
      el.focus = () => { if (shown) env.doc.activeElement = el; };
    }
    visible.forEach((from, i) => {
      press(from, 'ArrowDown', visible[(i + 1) % visible.length], profile);
      press(from, 'ArrowUp', visible.at(i - 1), profile);
    });
    press(visible.at(-1), 'Home', visible[0], profile);
    press(visible[0], 'End', visible.at(-1), profile);
  }
  trigger.focus = () => { env.doc.activeElement = trigger; };
  press(visibleFirst(menu), 'Escape', trigger.getAttribute('href'), 'filtered');
  assert.ok(env.doc.activeElement === trigger, 'Escape returns to the dock trigger');
  await flushReact();
  assert.equal(env.doc.querySelectorAll('.rwb-dock-flyout-item').length, 0);
  env.doc.activeElement = null;
  assert.deepEqual(failures, []);
}

function visibleFirst(menu) {
  return menu[0];
}

test('site Dock renders permitted business destinations without duplicating topbar settings/account', async t => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') assert.fail('build-ui required');
    return t.skip('unbuilt checkout');
  }
  const { siteCases, connectionCases, archivedDockCases } = await import('./helpers/site-navigation.mjs');
  const env = installR1DomHarness();
  t.after(env.cleanup);
  const host = env.doc.createElement('div');
  env.doc.body.appendChild(host);
  for (const [key, value] of Object.entries({ location: { hash: '' }, innerHeight: 900 })) {
    const before = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { value, configurable: true });
    t.after(() => before ? Object.defineProperty(globalThis, key, before) : delete globalThis[key]);
  }
  const shell = await import(pathToFileURL(shellDistEntry).href);
  const href = el => el.getAttribute('href');
  const active = links => links.filter(el => el.getAttribute('aria-current') === 'page').map(href);
  const cases = [...siteCases(), ...connectionCases(), ...archivedDockCases()];
  for (const { account, hash, parent, menu, current, dockMenu, dockCurrent, rail: appRail } of cases) {
    const context = `${account?.id || 'guest'} ${hash}`;
    location.hash = hash;
    const rail = appRail ?? primaryRailModel({ route: parseRoute(hash), account });
    const handle = shell.mountResearchShell(host, { children: h(shell.PrimaryRail, rail) });
    try {
      // The initial hash sync closes any open flyout. Focus only after the mount effect has run.
      await t.waitFor(() => assert.ok(env.hasWindowListener('hashchange')), { interval: 1, timeout: 1000 });
      const links = host.querySelectorAll('.rwb-dock-module-btn');
      const expected = ['#/fingpt?view=ask', '#/institute', '#/overview', '#/market', '#/assets/search', '#/intel/discovery', '#/frameworks',
        '#/simulation/macro', '#/delivery', '#/topics', '#/skills',
        account && !account.primary ? '#/reports?view=local' : '#/reports'];
      assert.deepEqual(links.map(href).sort(), expected.sort(), context);
      const isTopbarManagement = parent === '#/settings/general' || parent === '#/account';
      if (isTopbarManagement) {
        globalThis.sessionStorage?.removeItem('rwb.last_non_settings_hash');
        handle.render({ children: h(shell.PrimaryRail, { ...rail }) });
        await flushReact();
        assert.deepEqual(active(host.querySelectorAll('.rwb-dock-module-btn')), [], context);
        if (hash === '#/settings/general' && account?.id === 'owner') {
          globalThis.sessionStorage?.setItem('rwb.last_non_settings_hash', '#/fingpt?view=ask');
          handle.render({ children: h(shell.PrimaryRail, { ...rail }) });
          await flushReact();
          assert.deepEqual(active(host.querySelectorAll('.rwb-dock-module-btn')), ['#/fingpt?view=ask'], `${context} keeps background module active`);
          globalThis.sessionStorage?.removeItem('rwb.last_non_settings_hash');
        }
        continue;
      }
      assert.deepEqual(active(links), [parent], context);
      const expectedMenu = dockMenu === undefined ? menu : dockMenu;
      const expectedCurrent = dockMenu === undefined ? current : dockCurrent;
      if (!expectedMenu) continue;
      const trigger = links.find(el => href(el) === parent);
      trigger.getBoundingClientRect = () => ({ top: 32, right: 50 });
      trigger.closest = () => null;
      trigger.dispatchEvent(new env.Event('focusin', { bubbles: true }));
      await flushReact();
      const items = env.doc.querySelectorAll('.rwb-dock-flyout-item');
      assert.deepEqual(items.map(href).sort(), [...expectedMenu].sort(), context);
      assert.deepEqual(active(items), expectedCurrent ? [expectedCurrent] : [], context);
      if (account?.id === 'member' && hash === '#/simulation/macro') {
        await t.test('dock flyout keyboard cycles visible links across hidden items', () =>
          checkFlyoutKeyboard(env, trigger, items, expectedMenu));
      }
    } finally {
      handle.dispose();
    }
  }
});

test('FinGPT mounts the actual pure-external terminal with a task, inline evidence, note count and safe clickable citations', async t=>{
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST==='1') assert.fail('build-ui required');
    t.skip('unbuilt checkout');return;
  }
  const originalMatch = globalThis.matchMedia;
  const env=installR1DomHarness();
  const create = env.doc.createElement;
  env.doc.createElement=(tag)=>{
    const el=create(tag);
    el.getBoundingClientRect=()=>({left:0,right:0,top:0,bottom:0,width:0,height:0});
    el.style.setProperty=(k,v)=>{el.style[k]=v;};
    el.style.removeProperty=k=>delete el.style[k];
    return el;
  };
  globalThis.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
  try {
    const {createWorkbench}=await import(pathToFileURL(shellDistEntry).href);
    const {terminalModel}=await import('../../app/research_web/ui/fingpt-terminal.mjs');
    const {fingptWorkspaceModel,topbarModel}=await import('../../app/research_web/ui/shell-bridge.mjs');
    const {primaryRailModel}=await import('../../app/research_web/ui/shell.mjs');
    const container=env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb=createWorkbench(container);
    const route={page:'fingpt',terminal:true,sessionId:'ext-test-1',sessionFamily:'external_harness'};
    const detail={
      id:route.sessionId,
      title:'测试研究',
      mode:'agent',
      research_mode:'agent',
      status:'completed',
      session_family:'external_harness',
      execution_engine:'external_harness',
      harness_id:'builtin-codex',
      harness_name:'Codex',
      model:'gpt-5.4',
      fingpt_terminal:true,
      messages:[
        {id:'u-1',turn_id:'t-1',role:'user',text:'测试研究'},
        {
          id:'a-1',turn_id:'t-1',role:'assistant',
          text:'## 核心观点\n\n样本结论 [S1]\n\n|指标|数值|\n|---|---|\n|样本|3|\n\n不构成投资建议。',
          turn_meta:{turn_id:'t-1',harness_id:'builtin-codex',harness_name:'Codex',model:'gpt-5.4',mode:'agent',status:'completed',duration_ms:2100},
        },
      ],
      plan:[{id:'p1',title:'测试子问题',status:'completed'}],
      steps:[{id:'s1',turn_id:'t-1',kind:'tool',tool_name:'get_stock_kline',title:'get_stock_kline',args:'{"asset":"300308.SZ"}',status:'completed',duration_ms:310}],
      sources:[{id:'S1',turn_id:'t-1',source_kind:'datahub',title:'日线证据',provider:'测试源',dataset_id:'abc',as_of:'2026-01-01'}],
      ai_notes:[{id:'n1',turn_id:'t-1',title:'测试笔记',content:'已确认范围'}],
      datasets:[{dataset_id:'abc',as_of:'2026-01-01'}],
      updated_at:1770000000,
    };
    const state={route,detail,draft:'',selectedHarnessId:'builtin-codex',selectedHarnessModel:'gpt-5.4',sourceScope:['datahub','uploads'],toolIds:[],methodIds:[],expectedFormats:null,researchMode:'agent'};
    const catalog={
      runtime:{connected:true,execution_mode:'external_harness',execution_engine:'external_harness',health_check_passed:true},
      harnesses:{
        allowed:true,
        access_allowed:true,
        preference:{harness_id:'builtin-codex',model:'gpt-5.4',effective_harness_id:'builtin-codex',effective_model:'gpt-5.4'},
        items:[
          {
            id:'builtin-codex',name:'Codex',enabled:true,available:true,status:'ready',default_model:'gpt-5.4',
            model_entries:[{id:'gpt-5.4',label:'GPT 5.4',enabled:true}],
          },
          {
            id:'builtin-external-dsh',name:'DeepSeek Harness (dsh)',enabled:true,available:true,status:'ready',default_model:'ds/flash',
            model_entries:[{id:'ds/flash',label:'DeepSeek Flash',enabled:true}],
          },
        ],
      },
      harnessSessions:[detail],
      sessions:[],
      capabilities:[],
      tools:[],
    };
    let stops=0;
    const paintStudy=async (snapshot,context=null,contextOpen=false)=>{
      const terminal=terminalModel({api:{executeDataTool:async()=>({data_success:false})},controller:{state:{...state,detail:snapshot},cancel:async()=>{stops++;}},catalog,safeLog(){},answerFeedback:new Map()});
      terminal.setDraft=q=>drafts.push(q);
      terminal.send=async q=>sends.push(q);
      if(context)terminal.openReferences=()=>{};
      wb.paint({className:'app-shell',context,topbar:topbarModel({route,contextOpen}),rail:primaryRailModel({route}),page:'',fingpt:fingptWorkspaceModel({state,route,detail:snapshot,catalog,terminal})});
      await new Promise(r=>setTimeout(r,90));
    };
    const homeRoute={page:'fingpt',terminal:true};
    const drafts=[], sends=[], modes=[];
    for (const draft of ['', '原有问题']) {
      const fresh={...state,route:homeRoute,detail:null,draft};
      const terminal=terminalModel({api:{executeDataTool:async()=>({data_success:false})},controller:{state:fresh,setDraft:q=>drafts.push(q)},catalog,safeLog(){},answerFeedback:new Map()});
      terminal.send=async q=>sends.push(q);
      wb.paint({className:'app-shell',topbar:topbarModel({route:homeRoute}),rail:primaryRailModel({route:homeRoute}),page:'',fingpt:fingptWorkspaceModel({state:fresh,route:homeRoute,detail:null,catalog,terminal,onResearchDepthChange:v=>modes.push(v)})});
      await new Promise(r=>setTimeout(r,90));
      assert.equal(container.querySelectorAll('.fg-example').length,0);
      const welcome=container.querySelector('.fg-welcome');
      assert.equal(welcome.querySelector('h1').textContent,'今天想在FinGPT研究什么');
      const brand=welcome.querySelector('.brand-mark');
      assert.ok(brand,'use the same theme mask as the primary rail');
      assert.equal(brand.querySelector('img').getAttribute('alt'),'华安');
      assert.equal(brand.querySelector('img').getAttribute('src'),'/static/assets/brand/brand-mark.png');
      assert.doesNotMatch(container.querySelector('.fg-terminal').textContent,/研究模板|回放|精选|研究库未连接|过渡内置/);
      assert.equal(container.querySelector('.fg-search').querySelector('input').getAttribute('aria-label'),'搜索研究标题');
      const pickerTrigger=container.querySelector('.fg-picker-trigger');
      assert.ok(pickerTrigger,'Pure-external FinGPTModelPicker must render on home');
      assert.equal(container.querySelector('[data-fingpt-no-harness]'),null,'No empty-harness guide when external harnesses are ready');
      const row=container.querySelector('.fg-study');
      assert.equal(row.querySelector('.fg-history-title').querySelector('strong').textContent,'测试研究');
      assert.equal(row.getAttribute('data-session-family'),'external_harness');
      assert.equal(container.querySelector('#fingpt-question').value,draft);
      assert.deepEqual(drafts,[]);
      assert.deepEqual(modes,[]);
      assert.deepEqual(sends,[]);
    }
    const barAction=()=>Array.from(container.querySelector('.fg-bar').querySelectorAll('button')).at(-1);
    assert.equal(barAction().getAttribute('aria-label'),'发送');
    barAction().click();
    await new Promise(r=>setTimeout(r,45));
    assert.deepEqual(sends,['原有问题']);
    await paintStudy({...detail,status:'running',active_turn_id:'t-1',can_cancel:true});
    assert.equal(container.querySelector('.fg-home'),null);
    assert.ok(container.querySelector('.fg-feed'));
    assert.ok(container.querySelector('.fg-compose'));
    assert.equal(barAction().getAttribute('aria-label'),'停止');
    barAction().click();
    await new Promise(r=>setTimeout(r,45));
    assert.equal(stops,1);
    await paintStudy(detail);
    assert.equal(container.querySelectorAll('.rwb-md-table').length,1);
    assert.equal(container.querySelector('.rwb-md-link').getAttribute('href'),'#fg-source-1');
    assert.equal(container.querySelectorAll('.fg-msg').length,2);
    assert.match(container.querySelector('.fg-desk').textContent,/日线证据.*测试源/);
    const context={terminalTabs:['references'],mobileOpen:false,selectedTab:'references',panelHtml:'',badgeLabel:'FINGPT'};
    await paintStudy(detail,context);
    assert.equal(container.querySelectorAll('.fg-desk').length,0);
    assert.equal(container.querySelectorAll('.context-panel').length,1);
    assert.equal(container.querySelector('.fg-session-title').querySelector('strong').textContent,'测试研究');
    await paintStudy({...detail,status:'failed',error:'模型服务返回 HTTP 403，本轮未成稿。'},context);
    assert.match(container.querySelector('.fg-run-error').textContent,/HTTP 403.*模型权限/);
    wb.unmount?.();
  } finally {
    if(originalMatch===undefined)delete globalThis.matchMedia;
    else globalThis.matchMedia=originalMatch;
    env.cleanup();
  }
});

test('FinGPT research panes expose failures before disclosure and preserve protected file actions', async () => {
  const { contextPanelModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const detail = {
    qa_events: [{ event: 'update', data: { id: 'work_note' } }],
    id: 'session', fingpt_terminal: {}, research_quality: { status: 'invalid' },
    datasets: [{ name: '历史快照', status: 'partial', row_count: 0 }],
    files: [{ name: 'report.md', kind: 'outputs', url: '/api/research/sessions/a/files/b/download' }],
    research_sources: [{ title: '示例', id: 'dataset:<ref>', state: 'failed' }],
    activities: [{ title: '检索', status: 'failed', error: '超时' }],
  };
  const pane = selectedTab => contextPanelModel({ detail, selectedTab }).panelHtml;
  assert.equal(contextPanelModel({terminalEntry:true, selectedTab:null}).showLauncher, true);
  assert.equal(contextPanelModel({terminalEntry:true, selectedTab:'references'}).showLauncher, false);
  assert.equal(contextPanelModel({detail, selectedTab:null}).showLauncher, true);
  assert.equal(contextPanelModel({detail, selectedTab:'workNotes'}).selectedTab, 'workNotes');
  assert.match(pane('datasets'), /资料不完整.*role="alert".*<summary>0 条记录 · 详情与下载/);
  assert.match(pane('evidence'), /获取失败[\s\S]*<summary>资料标识<\/summary><code>dataset:&lt;ref&gt;/);
  assert.match(pane('activity'), /<details open>.*超时/);
  assert.match(pane('files'), /新建文档.*暂不可导出/);
  assert.doesNotMatch(pane('files'), /href=/);
  delete detail.fingpt_terminal;
  assert.doesNotMatch(pane('datasets'), /fg-disclosure/);
});

test('M1 mounted shell honors homepage, settings persistence and independent dock selection', async (t) => {
  if (!fs.existsSync(shellDistEntry) && process.env.RWB_REQUIRE_SHELL_DIST !== '1') {
    return t.skip('shell-dist/shell.js is not built in pre-build unit lane');
  }
  const env = installR1DomHarness();
  const account = { id: 'user-A', username: 'alice', role: 'member' };
  const values = new Map();
  const storage = {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
  };
  const history = { state: {}, replaceState(state, _, url) { this.state = state; if (url) location.hash = url; } };
  const globals = { location: { hash: '' }, history, localStorage: storage, __RWB_ACCOUNT__: account, innerHeight: 900 };
  for (const [key, value] of Object.entries(globals)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { value, configurable: true, writable: true });
    t.after(() => previous ? Object.defineProperty(globalThis, key, previous) : delete globalThis[key]);
  }
  t.after(env.cleanup);
  const host = env.doc.createElement('div');
  env.doc.body.appendChild(host);
  const entry = pathToFileURL(shellDistEntry).href;
  for (const [home, hash, expected] of [
    ['', '', '#/market'], ['#/overview', '', '#/overview'], ['#/today', '', '#/overview'], ['#/overview', '#/reports?view=local', '#/reports?view=local'],
    ['#/assets', '#/', '#/assets/search'], ['#/fingpt', '', '#/fingpt?view=ask'], ['#/simulation/etf', '', '#/simulation/macro'],
  ]) {
    await t.test(`mountResearchShell ${home || 'unset'} ${hash || 'empty'}`, async () => {
      values.clear();
      if (home) storage.setItem('rwb_default_home', home);
      location.hash = hash;
      const shell = await import(`${entry}?boot=${encodeURIComponent(home + hash)}`);
      const handle = shell.mountResearchShell(host);
      try { assert.equal(location.hash || '#/market', expected); } finally { handle.dispose(); }
    });
  }
  const shell = await import(entry);
  await t.test('General settings save Today and preserve it when another setting changes', async () => {
    values.clear();
    location.hash = '#/settings/general';
    const settings = h(shell.SettingsWorkbench, {
      section: 'general', sections: [{ id: 'general', label: '通用' }], account, appearanceFields: [],
      discoveryTracking: { status: 'standalone', mode: 'standalone' },
    });
    const handle = shell.mountResearchShell(host, { children: settings });
    try {
      await flushReact();
      const choice = () => host.querySelectorAll('[role="option"]').find(el => el.textContent.includes('总览'));
      assert.ok(choice(), 'Today is selectable as default homepage');
      choice().click();
      await flushReact();
      assert.equal(storage.getItem('rwb_default_home'), '#/overview');
      handle.render({});
      await flushReact();
      handle.render({ children: settings });
      await flushReact();
      assert.equal(choice().getAttribute('aria-selected'), 'true');
      const sidebar = host.querySelector('#general-sidebar-expanded');
      sidebar.checked = !sidebar.checked;
      sidebar.click();
      await flushReact();
      assert.equal(shell.readAccountPreferences(account.username).startup.defaultHome, '#/overview');
      assert.equal(shell.readAccountPreferences('bob').startup.defaultHome, '#/market');
      assert.equal(storage.getItem('rwb_default_home'), '#/overview');
    } finally { handle.dispose(); }
  });
  // Execute both production startup blocks. The first case reuses the actual saved settings.
  const app = readText('app/research_web/ui/app.mjs');
  const mount = app.slice(app.indexOf('const workbench = await importWorkbenchShell'), app.indexOf('const qaActive ='));
  const boot = app.slice(app.lastIndexOf('void syncAppearanceFromServer();'));
  for (const [name, home, hash, bridgeRequired, navigation, expected, reportWorkflowsAllowed = true] of [
    ['saved settings', null, '', false, '', '#/overview'],
    ['unset', '', '', false, '', '#/market'],
    ['explicit Overview', '#/overview', '', false, '', '#/overview'],
    ['legacy Today alias', '#/today', '', false, '', '#/overview'],
    ['explicit assets', '#/assets/search', '#/', false, '', '#/assets/search'],
    ['allowed report home', '#/reports', '', false, '', '#/reports'],
    ['denied report home', '#/reports', '', false, '', '#/market', false],
    ['deep link', '#/overview', '#/reports?view=local', true, '', '#/reports?view=local'],
    ['bridge first', '#/overview', '', true, '', '#/settings/data'],
    ['navigation during bridge check', '#/overview', '', true, '#/market?view=ranking', '#/market?view=ranking'],
  ]) {
    await t.test(`app.mjs ${name}`, async () => {
      if (home !== null) values.clear();
      if (home) storage.setItem('rwb_default_home', home);
      location.hash = hash;
      const routes = [];
      history.state = {};
      const bundle = await import(`${entry}?app=${encodeURIComponent(name)}`);
      const context = {
        root: env.doc.createElement('div'), importWorkbenchShell: async () => bundle,
        document: { createElement: env.doc.createElement, head: { append: css => css.dispatchEvent(new env.Event('load')) } },
        window: { setTimeout: cb => cb() }, history, location, parseRoute, reportWorkflowsAllowed,
        defaultCatalogNames: [], syncAppearanceFromServer() {}, safeLog: assert.fail,
        fetch: async () => {
          if (navigation) location.hash = navigation;
          return { ok: true, json: async () => ({ required: bridgeRequired, connected: false }) };
        },
        showRoute: async () => routes.push(location.hash || '#/market'), loadCatalog: async () => {},
      };
      await vm.runInNewContext(`(async () => {${mount}\n${boot}})()`, context);
      assert.deepEqual(routes, [expected]);
      if (name === 'bridge first') assert.equal(history.state.rwbBridgeLandingSeen, true);
    });
  }
  for (const [label, href] of [
    ['市场全景', '#/market'], ['总览', '#/overview'],
    ['策略研究', '#/fingpt?view=projects&rsi=evidence'],
    ['研究项目', '#/fingpt?view=projects'], ['本机报告', '#/reports?view=local'],
  ]) {
    await t.test(`Command palette finds ${label}`, async () => {
      const children = h(shell.Topbar, {
        searchOpen: true, searchQuery: label, searchResults: { sessions: [], capabilities: [] },
      });
      const handle = shell.mountResearchShell(host, { children });
      try {
        await flushReact();
        const commands = host.querySelectorAll('[data-global-result="command"]');
        assert.deepEqual(commands.map(el => [el.querySelector('strong').textContent, el.getAttribute('href')]), [[label, href]]);
      } finally { handle.dispose(); }
    });
  }
  await t.test('Restricted account cannot enter report workflows from the Dock', async () => {
    location.hash = '#/market';
    const model = primaryRailModel({ route: parseRoute(location.hash), account });
    const handle = shell.mountResearchShell(host, { children: h(shell.PrimaryRail, model) });
    try {
      await flushReact();
      assert.ok(host.querySelector('[href="#/overview"]'));
      assert.equal(host.querySelector('[href="#/reports"]'), null);
      assert.ok(host.querySelector('[href="#/reports?view=local"]'));
    } finally { handle.dispose(); }
  });
  const activeHrefs = items => items.filter(el => el.getAttribute('aria-current') === 'page').map(el => el.getAttribute('href'));
  for (const [hash, parent, selected] of [
    ['#/overview', '#/overview'], ['#/today', '#/overview'], ['#/market', '#/market'],
    ['#/market?view=ranking', '#/market', '#/market?view=ranking'],
    ['#/fingpt?view=ask', '#/fingpt?view=ask', '#/fingpt?view=ask'],
    ['#/fingpt?view=projects&rsi=coverage', '#/fingpt?view=ask', '#/fingpt?view=projects&rsi=evidence'],
    ['#/fingpt?project=default&view=projects', '#/fingpt?view=ask', '#/fingpt?view=ask'],
    ['#/reports', '#/reports'],
    ['#/reports?source_id=dividend-sample&view=local&version=A', '#/reports'],
    ['#/reports/local?source_id=dividend-sample&version=A', '#/reports'],
  ]) {
    await t.test(`Dock ${hash}`, async () => {
      location.hash = hash;
      const model = primaryRailModel({ route: parseRoute(hash) });
      const handle = shell.mountResearchShell(host, { children: h(shell.PrimaryRail, model) });
      try {
        await t.waitFor(() => assert.ok(env.hasWindowListener('hashchange')), { interval: 1, timeout: 1000 });
        const links = host.querySelectorAll('.rwb-dock-module-btn');
        assert.deepEqual(activeHrefs(links), [parent]);
        if (!selected) return;
        const link = links.find(el => el.getAttribute('href') === parent);
        link.getBoundingClientRect = () => ({ top: 32, right: 50 });
        link.closest = () => null;
        link.dispatchEvent(new env.Event('focusin', { bubbles: true }));
        await flushReact();
        assert.equal(link.getAttribute('aria-expanded'), 'true');
        assert.deepEqual(activeHrefs(env.doc.querySelectorAll('.rwb-dock-flyout-item')), [selected]);
      } finally { handle.dispose(); }
    });
  }
});

test('VirtualList: zero-dep windowing contract, passthrough <=80, virtualized >80, and scroll windowing in IntelNewsWorkspace', async (t) => {
  const virtualSrc = readText('app/research_web/ui_frontend/src/components/VirtualList.tsx');
  assert.equal(virtualSrc.includes('dangerouslySetInnerHTML'), false);
  assert.equal(/\.innerHTML\b/.test(virtualSrc), false);
  assert.equal(/<svg\b/i.test(virtualSrc), false, 'VirtualList.tsx must have zero inline <svg>');
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(virtualSrc), false, 'VirtualList.tsx must have zero bare hex colors');
  assert.equal(/\d+px\b/.test(virtualSrc), false, 'VirtualList.tsx must have zero bare px literals');
  assert.match(virtualSrc, /data-virtual-list=/);
  assert.match(virtualSrc, /DEFAULT_THRESHOLD\s*=\s*80/);

  // Verify pure computeVirtualWindow math directly via stripTypeScriptTypes
  const fnBodyStart = virtualSrc.indexOf('export function computeVirtualWindow(');
  const fnBodyEnd = virtualSrc.indexOf('\nexport interface VirtualListProps');
  assert.ok(fnBodyStart > 0 && fnBodyEnd > fnBodyStart);
  const strippedFn = stripTypeScriptTypes(virtualSrc.slice(fnBodyStart, fnBodyEnd))
    .replace(/^export\s+/, '');
  const computeVirtualWindow = vm.runInNewContext(`(${strippedFn})`);

  const emptyRange = computeVirtualWindow({ totalCount: 0, scrollTop: 0, viewportHeight: 600, itemHeight: 100, overscan: 4 });
  assert.deepEqual({ ...emptyRange }, { startIndex: 0, endIndex: 0, topSpacer: 0, bottomSpacer: 0, totalHeight: 0 });

  const topRange = computeVirtualWindow({ totalCount: 200, scrollTop: 0, viewportHeight: 500, itemHeight: 100, overscan: 3 });
  assert.equal(topRange.startIndex, 0);
  assert.equal(topRange.endIndex, 8);
  assert.equal(topRange.topSpacer, 0);
  assert.equal(topRange.bottomSpacer, 192 * 100);
  assert.equal(topRange.totalHeight, 200 * 100);

  const midRange = computeVirtualWindow({ totalCount: 200, scrollTop: 5000, viewportHeight: 500, itemHeight: 100, overscan: 3 });
  assert.equal(midRange.startIndex, 47);
  assert.equal(midRange.endIndex, 58);
  assert.equal(midRange.topSpacer, 4700);
  assert.equal(midRange.bottomSpacer, 14200);

  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail('RWB_REQUIRE_SHELL_DIST=1 requires built shell-dist/shell.js');
    }
    t.skip('shell-dist not built');
    return;
  }

  const dom = createMinimalDom();
  dom.window.setTimeout = setTimeout;
  dom.window.clearTimeout = clearTimeout;
  dom.window.setInterval = setInterval;
  dom.window.clearInterval = clearInterval;
  dom.window.location = { hash: '#/intel/news', href: 'http://localhost/#/intel/news' };
  const prevGlobals = {
    window: globalThis.window,
    document: globalThis.document,
    navigator: globalThis.navigator,
    HTMLElement: globalThis.HTMLElement,
    Element: globalThis.Element,
    Node: globalThis.Node,
    Event: globalThis.Event,
    fetch: globalThis.fetch,
  };
  Object.defineProperty(globalThis, 'window', { value: dom.window, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'document', { value: dom.document, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'HTMLElement', { value: dom.window.HTMLElement, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'Element', { value: dom.window.Element, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'Node', { value: dom.window.Node, configurable: true, writable: true });
  Object.defineProperty(globalThis, 'Event', { value: dom.window.Event, configurable: true, writable: true });

  let activeDigestItems = [];
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    writable: true,
    value: async (url) => {
      const u = String(url || '');
      if (u.includes('/api/research/hot/aihot/summary')) {
        return {
          ok: true,
          json: async () => ({ available: true, daily_date: '2026-12-31', hot_topics: [] }),
        };
      }
      if (u.includes('/api/research/hot/aihot/digest')) {
        return {
          ok: true,
          json: async () => ({
            kind: 'daily',
            date: '2026-12-31',
            sections: [{ label: '大模型动态', items: activeDigestItems }],
          }),
        };
      }
      if (u.includes('/api/research/logic/themes')) {
        return { ok: true, json: async () => ({ items: [] }) };
      }
      return {
        ok: true,
        json: async () => ({
          asOf: '2026-12-31T00:00:00Z',
          total: 0,
          raw: 0,
          today: 0,
          todayImportant: 0,
          cats: [],
          sources: [],
          events: [],
          hot: [],
          trend: [],
          words: [],
          digest: {},
          holdings_stats: [],
          watchlist_stats: [],
        }),
      };
    },
  });

  try {
    const shell = await import(`${pathToFileURL(shellDistEntry).href}?virtual-list-test=${Date.now()}`);

    const makeIntelProps = () => ({
      view: 'discovery',
      navTabs: [],
      discovery: {
        feedView: 'news',
        query: '',
        watchlistItems: [],
      },
    });

    // 1. <= 80 items: transparent passthrough render
    activeDigestItems = Array.from({ length: 20 }, (_, i) => ({
      id: `short-${i}`,
      title: `短列表条目 ${i + 1}`,
      summary: `摘要 ${i + 1}`,
      source_name: 'AIHOT',
    }));
    const hostShort = dom.document.createElement('div');
    dom.document.body.appendChild(hostShort);
    const handleShort = shell.mountResearchShell(hostShort, {
      children: h(shell.IntelWorkspace, makeIntelProps()),
    });
    try {
      await flushReact();
      const aihotBtn = hostShort.querySelector('[data-news-mode-btn="aihot"]');
      assert.ok(aihotBtn, 'AI 资讯 toggle button must exist');
      aihotBtn.click();
      await flushReact();
      await flushReact();
      const listEl = hostShort.querySelector('[data-virtual-list]');
      assert.ok(listEl, 'VirtualList container must mount for AI news stream');
      assert.equal(listEl.getAttribute('data-virtual-list'), 'passthrough');
      assert.equal(listEl.getAttribute('data-virtual-total'), '20');
      assert.equal(listEl.getAttribute('data-virtual-rendered'), '20');
      assert.equal(hostShort.querySelectorAll('[data-aihot-card]').length, 20);
      assert.equal(hostShort.querySelector('[data-virtual-spacer]'), null);
    } finally {
      handleShort.dispose();
    }

    // 2. > 80 items (120 items): virtualized windowing + scroll updates visible slice
    activeDigestItems = Array.from({ length: 120 }, (_, i) => ({
      id: `long-${i}`,
      title: `长列表条目 ${i + 1}`,
      summary: `详细内容 ${i + 1}`,
      source_name: 'AIHOT',
    }));
    const hostLong = dom.document.createElement('div');
    dom.document.body.appendChild(hostLong);
    const handleLong = shell.mountResearchShell(hostLong, {
      children: h(shell.IntelWorkspace, makeIntelProps()),
    });
    try {
      await flushReact();
      const aihotBtn = hostLong.querySelector('[data-news-mode-btn="aihot"]');
      aihotBtn.click();
      await flushReact();
      await flushReact();
      const listEl = hostLong.querySelector('[data-virtual-list="virtualized"]');
      assert.ok(listEl, 'VirtualList must switch to virtualized mode when items > 80');
      assert.equal(listEl.getAttribute('data-virtual-total'), '120');
      const renderedInitial = Number(listEl.getAttribute('data-virtual-rendered'));
      assert.ok(renderedInitial > 0 && renderedInitial < 40, `Expected windowed render (<40), got ${renderedInitial}`);
      assert.equal(listEl.getAttribute('data-virtual-start'), '0');
      assert.ok(listEl.querySelector('[data-virtual-spacer="bottom"]'), 'Bottom spacer must exist at top scroll');

      // Simulate scroll down and verify window advances
      listEl.clientHeight = 720;
      listEl.scrollTop = 3240;
      listEl.dispatchEvent(new dom.DomEvent('scroll', { bubbles: false }));
      await flushReact();
      const scrolledStart = Number(listEl.getAttribute('data-virtual-start'));
      assert.ok(scrolledStart >= 20, `Expected window start >= 20 after scrollTop=3240, got ${scrolledStart}`);
      assert.ok(listEl.querySelector('[data-virtual-spacer="top"]'), 'Top spacer must appear after scrolling down');
    } finally {
      handleLong.dispose();
    }
  } finally {
    for (const [k, v] of Object.entries(prevGlobals)) {
      if (v === undefined) delete globalThis[k];
      else Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
    }
  }
});

test('useLocalDraft: debounced auto-save, hasDraft, restoreDraft, clearDraft, and quota/private-mode safety', async () => {
  const hookSrc = readText('app/research_web/ui_frontend/src/hooks/useLocalDraft.ts');
  const stripped = stripTypeScriptTypes(hookSrc)
    .replace(/import\s+\{[^}]*\}\s+from\s+['"]react['"];?/, '')
    .replace(/export\s+function\s+useLocalDraft/g, 'function useLocalDraft')
    .replace(/^export\s+/gm, '');

  // Minimal deterministic React hook runtime for unit-testing useLocalDraft without external packages
  function createHookRunner(hookFn) {
    let states = [];
    let refs = [];
    let effects = [];
    let callbacks = [];
    let stateIdx = 0;
    let refIdx = 0;
    let effectIdx = 0;
    let cbIdx = 0;
    let latestArgs = [];
    let latestResult = null;

    const reactRuntime = {
      useState(init) {
        const idx = stateIdx++;
        if (states.length <= idx) {
          states.push(typeof init === 'function' ? init() : init);
        }
        const setState = (next) => {
          const prev = states[idx];
          const resolved = typeof next === 'function' ? next(prev) : next;
          if (!Object.is(prev, resolved)) {
            states[idx] = resolved;
            render(...latestArgs);
          }
        };
        return [states[idx], setState];
      },
      useRef(init) {
        const idx = refIdx++;
        if (refs.length <= idx) refs.push({ current: init });
        return refs[idx];
      },
      useCallback(fn, deps) {
        const idx = cbIdx++;
        const prev = callbacks[idx];
        if (!prev || !deps || !prev.deps || deps.length !== prev.deps.length || deps.some((d, i) => !Object.is(d, prev.deps[i]))) {
          callbacks[idx] = { fn, deps };
        }
        return callbacks[idx].fn;
      },
      useEffect(fn, deps) {
        const idx = effectIdx++;
        const prev = effects[idx];
        const changed = !prev || !deps || !prev.deps || deps.length !== prev.deps.length || deps.some((d, i) => !Object.is(d, prev.deps[i]));
        effects[idx] = { fn, deps, cleanup: prev?.cleanup, pending: changed };
      },
    };

    const compiledHook = vm.runInNewContext(
      `(function(useCallback, useEffect, useRef, useState) { ${stripped}\n return useLocalDraft; })`,
      { setTimeout, clearTimeout, Date, JSON, Number, Math, Object, globalThis },
    )(reactRuntime.useCallback, reactRuntime.useEffect, reactRuntime.useRef, reactRuntime.useState);

    function flushEffects() {
      for (const eff of effects) {
        if (eff && eff.pending) {
          eff.pending = false;
          if (typeof eff.cleanup === 'function') eff.cleanup();
          eff.cleanup = eff.fn();
        }
      }
    }

    function render(...args) {
      latestArgs = args;
      stateIdx = 0;
      refIdx = 0;
      effectIdx = 0;
      cbIdx = 0;
      latestResult = compiledHook(...args);
      flushEffects();
      return latestResult;
    }

    function unmount() {
      for (const eff of effects) {
        if (eff && typeof eff.cleanup === 'function') eff.cleanup();
      }
    }

    return {
      render,
      unmount,
      get current() {
        return latestResult;
      },
    };
  }

  function makeMemoryStorage() {
    const map = new Map();
    let setCalls = 0;
    return {
      map,
      get setCalls() { return setCalls; },
      getItem: (k) => (map.has(k) ? map.get(k) : null),
      setItem: (k, v) => {
        setCalls += 1;
        map.set(k, String(v));
      },
      removeItem: (k) => {
        map.delete(k);
      },
    };
  }

  // 1. Debounced auto-save, restoreDraft, and clearDraft
  const mem = makeMemoryStorage();
  const restored = [];
  const runner = createHookRunner();
  runner.render('rwb.draft.test.1', '', {
    debounceMs: 25,
    storage: mem,
    onRestore: (v) => restored.push(v),
  });
  assert.equal(runner.current.hasDraft, false);
  assert.equal(mem.setCalls, 0);

  // Rapid edits coalesce into a single debounced write
  runner.render('rwb.draft.test.1', '草稿 1', { debounceMs: 25, storage: mem, onRestore: (v) => restored.push(v) });
  runner.render('rwb.draft.test.1', '草稿 2 完整版', { debounceMs: 25, storage: mem, onRestore: (v) => restored.push(v) });
  assert.equal(mem.setCalls, 0, 'Debounced write must not fire synchronously');

  await new Promise((r) => setTimeout(r, 55));
  assert.equal(mem.setCalls, 1, 'Rapid edits must coalesce into one storage write');
  assert.equal(runner.current.hasDraft, true);
  assert.equal(runner.current.draftValue, '草稿 2 完整版');
  assert.equal(typeof runner.current.savedAt, 'number');

  // Restore draft returns stored value and invokes onRestore
  const val = runner.current.restoreDraft();
  assert.equal(val, '草稿 2 完整版');
  assert.deepEqual(restored, ['草稿 2 完整版']);

  // Clear draft removes entry and resets hasDraft
  runner.current.clearDraft();
  assert.equal(runner.current.hasDraft, false);
  assert.equal(mem.getItem('rwb.draft.test.1'), null);

  // saveDraftNow writes immediately
  assert.equal(runner.current.saveDraftNow('立即保存内容'), true);
  assert.equal(runner.current.hasDraft, true);
  assert.equal(runner.current.restoreDraft(), '立即保存内容');
  runner.unmount();

  // 2. Corrupt JSON in storage is purged safely without throwing
  const corruptStorage = makeMemoryStorage();
  corruptStorage.map.set('rwb.draft.corrupt', '{not-valid-json');
  const corruptRunner = createHookRunner();
  corruptRunner.render('rwb.draft.corrupt', '', { debounceMs: 10, storage: corruptStorage });
  assert.equal(corruptRunner.current.hasDraft, false);
  assert.equal(corruptStorage.getItem('rwb.draft.corrupt'), null, 'Corrupt payload should be auto-purged');
  corruptRunner.unmount();

  // 3. QuotaExceededError and private-mode SecurityError never throw
  const failingStorage = {
    getItem() {
      throw new Error('SecurityError: blocked in private mode');
    },
    setItem() {
      throw new Error('QuotaExceededError: storage full');
    },
    removeItem() {
      throw new Error('SecurityError: read-only');
    },
  };
  const safeRunner = createHookRunner();
  assert.doesNotThrow(() => {
    safeRunner.render('rwb.draft.private', 'abc', { debounceMs: 10, storage: failingStorage });
    safeRunner.render('rwb.draft.private', 'abcdef', { debounceMs: 10, storage: failingStorage });
  });
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(safeRunner.current.hasDraft, false);
  assert.equal(safeRunner.current.restoreDraft(), null);
  assert.equal(safeRunner.current.saveDraftNow('xyz'), false);
  assert.doesNotThrow(() => safeRunner.current.clearDraft());
  safeRunner.unmount();
});
