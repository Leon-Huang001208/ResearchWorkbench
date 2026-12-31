import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import {
  accountHistoryWorkspaceModel,
  operationsWorkspaceModel,
  overlaysHostModel,
} from '../../app/research_web/ui/ops-bridge.mjs';
import { topbarModel } from '../../app/research_web/ui/shell-bridge.mjs';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const read = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
const readSkillsBundle = () => {
  const skillsDir = path.join(rootDir, 'app/research_web/ui_frontend/src/skills');
  const subFiles = fs.existsSync(skillsDir)
    ? fs
        .readdirSync(skillsDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => fs.readFileSync(path.join(skillsDir, f), 'utf8'))
    : [];
  return [read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx'), ...subFiles].join('\n');
};
const stripComments = (css) => css.replace(/\/\*[\s\S]*?\*\//g, '');
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');

test('M4 OperationsWorkspace refactors Bots & Claw to borderless hairline sections with search filters and preserves invariants', () => {
  const opsSrc = read('app/research_web/ui_frontend/src/OperationsWorkspace.tsx');

  // Borderless Linear-style parity across ResearchBotsSection & ClawViewsSection
  assert.equal(opsSrc.includes('<GlassCard'), false, 'OperationsWorkspace.tsx must not nest GlassCard boxes');
  assert.ok(opsSrc.includes('rwb-sp-ops-editorial'), 'OperationsWorkspace.tsx must share .rwb-sp-ops-editorial');
  assert.ok(opsSrc.includes('rwb-sp-ops-section'), 'OperationsWorkspace.tsx must use .rwb-sp-ops-section');
  assert.ok(opsSrc.includes('rwb-sp-row'), 'OperationsWorkspace.tsx must use .rwb-sp-row hairline rows');

  // Search/filter controls when Claw lists grow
  for (const attr of [
    'data-claw-project-filter',
    'data-claw-session-filter',
    'data-claw-run-filter',
    'data-claw-skill-filter',
  ]) {
    assert.ok(opsSrc.includes(attr), `OperationsWorkspace.tsx must provide ${attr} filter`);
  }

  // Preserved multi-select bindings
  assert.ok(opsSrc.includes('name="approved_tools"'));
  assert.ok(opsSrc.includes('name="skills"'));
  assert.ok(opsSrc.includes('draftState.approvedTools'));
  assert.ok(opsSrc.includes('draftState.skills'));

  // Critical attribute & table accessibility contracts
  assert.ok(opsSrc.includes('data-rwb-react-claw-views'));
  assert.equal(opsSrc.includes('data-rwb-react-fingpt'), false, 'OperationsWorkspace MUST NEVER emit data-rwb-react-fingpt');
  assert.ok(opsSrc.includes('tabIndex={0}'));
  assert.ok(opsSrc.includes('role="region"'));
  assert.ok(opsSrc.includes('aria-label="已确认日程"'));
  assert.ok(opsSrc.includes('scope="col"'));
});

test('M4 AccountHistoryWorkspace replaces literal ⌕ with ShellIcon, adds clear/reset controls, and preserves selectors', () => {
  const ahSrc = read('app/research_web/ui_frontend/src/AccountHistoryWorkspace.tsx');

  assert.equal(ahSrc.includes('⌕'), false, 'AccountHistoryWorkspace.tsx must replace literal Unicode ⌕');
  assert.ok(ahSrc.includes('<ShellIcon name="search" />'), 'AccountHistoryWorkspace.tsx must use <ShellIcon name="search" />');
  assert.ok(ahSrc.includes('data-history-filter-clear=""'), 'AccountHistoryWorkspace.tsx must include search clear button');
  assert.ok(ahSrc.includes('data-history-clear-empty=""'), 'AccountHistoryWorkspace.tsx must include empty-state reset button');
  assert.ok(ahSrc.includes('variant="empty"'), 'AccountHistoryWorkspace.tsx must use borderless StateView variant="empty"');

  for (const attr of [
    'rwb-sticky-page-head',
    'rwb-history-tabs',
    'data-history-workspace',
    'data-history-filter',
    'data-account-profile',
    'data-account-action',
  ]) {
    assert.ok(ahSrc.includes(attr), `AccountHistoryWorkspace.tsx must preserve ${attr}`);
  }
});

test('M4 Topbar Command-K includes clear & reset buttons synced via native input event + refocus while preserving contracts', () => {
  const topbarSrc = read('app/research_web/ui_frontend/src/Topbar.tsx');

  for (const attr of [
    'rwb-cmdk-footer',
    'id="global-search"',
    'data-global-search=""',
    'data-close-search=""',
    'data-global-result=',
    'data-retry-native-search=""',
    'hasSidebarControl',
    'data-clear-global-search=""',
    'data-reset-global-search=""',
  ]) {
    assert.ok(topbarSrc.includes(attr), `Topbar.tsx must include ${attr}`);
  }

  assert.match(topbarSrc, /input\.value\s*=\s*''/);
  assert.match(topbarSrc, /new Event\('input',\s*\{\s*bubbles:\s*true\s*\}\)/);
  assert.match(topbarSrc, /input\.focus\(/);
});

test('M4 OverlaysHost, SkillsWorkspace Plans/DataCatalog & FinGPTWorkspace summary cards uphold polish & preservation invariants', () => {
  const ovSrc = read('app/research_web/ui_frontend/src/OverlaysHost.tsx');
  for (const attr of [
    'setShellInert',
    'trapContainerTabKey',
    'captureFocusTarget',
    'restoreCapturedFocus',
    'data-scenario-clear-query=""',
    'data-scenario-field="query"',
    'data-scenario-freeze=""',
    'id="rename-form"',
    'id="delete-session-form"',
    'id="document-create-form"',
    'id="document-edit-form"',
  ]) {
    assert.ok(ovSrc.includes(attr), `OverlaysHost.tsx must preserve ${attr}`);
  }

  const skillsSrc = readSkillsBundle();
  assert.ok(skillsSrc.includes('rwb-plans-section'), 'SkillsWorkspace PlansSection must use calm hairline .rwb-plans-section');
  assert.ok(skillsSrc.includes('rwb-plan-row'), 'SkillsWorkspace PlansSection must flatten nested cards into .rwb-plan-row');
  assert.ok(skillsSrc.includes('rwb-truth-strip'), 'SkillsWorkspace DataCatalogSection must preserve .rwb-truth-strip');
  assert.ok(skillsSrc.includes('rwb-skills-pinned-head'), 'SkillsWorkspace must preserve .rwb-skills-pinned-head');
  assert.ok(skillsSrc.includes('data-cap-import=""'), 'SkillsWorkspace must preserve import-only CTA');
  assert.equal(skillsSrc.includes('data-cap-create="manual"'), false, 'SkillsWorkspace must not restore manual-create CTA');

  const fgSrc = read('app/research_web/ui_frontend/src/FinGPTWorkspace.tsx');
  assert.ok(fgSrc.includes('rwb-fingpt-calm-card'), 'FinGPTWorkspace must align summary/landing cards with calm styling');
  for (const hook of [
    'id="composer"',
    'id="prompt"',
    'className="stream"',
    'data-cancel=""',
    'onCompositionStart',
    'onCompositionEnd',
    'data-specialist-budget=""',
    'data-specialist-confirm=""',
    'data-research-recipe=',
  ]) {
    assert.ok(fgSrc.includes(hook), `FinGPTWorkspace.tsx must leave ${hook} intact`);
  }
});

test('M4 CSS files (phase3-ops-overlays.css, workspace-polish.css, shell.css) enforce token hygiene and responsive rules', () => {
  const tokensCss = read('app/research_web/ui/tokens.css');
  const stylesCss = read('app/research_web/ui/styles.css');
  const definedBaseTokens = new Set();
  for (const baseSheet of [tokensCss, stylesCss]) {
    for (const m of baseSheet.matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)) {
      definedBaseTokens.add(m[1]);
    }
  }

  for (const rel of [
    'app/research_web/ui_frontend/src/styles/phase3-ops-overlays.css',
    'app/research_web/ui_frontend/src/styles/workspace-polish.css',
    'app/research_web/ui_frontend/src/styles/shell.css',
  ]) {
    const css = stripComments(read(rel));
    const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
      .map((m) => Number(m[1]))
      .filter((v) => v > 3);
    assert.deepEqual(barePx, [], `${rel}: Unexpected bare px > 3px: ${barePx.join(', ')}`);
    const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
    assert.deepEqual(bareHex, [], `${rel}: Unexpected bare hex literals: ${bareHex.join(', ')}`);
  }

  const opsCss = stripComments(read('app/research_web/ui_frontend/src/styles/phase3-ops-overlays.css'));
  const unresolvedOps = [];
  for (const m of opsCss.matchAll(/var\((--[a-zA-Z0-9_-]+)\s*(,)?/g)) {
    if (!m[2] && !definedBaseTokens.has(m[1])) {
      unresolvedOps.push(m[1]);
    }
  }
  assert.deepEqual(unresolvedOps, [], `phase3-ops-overlays.css unresolved vars without fallback: ${unresolvedOps.join(', ')}`);
  for (const forbidden of ['--action', '--on-action', '--action-hover', '--action-pressed', '--accent']) {
    const bareRe = new RegExp(`var\\(${forbidden}\\s*\\)`);
    assert.equal(bareRe.test(opsCss), false, `phase3-ops-overlays.css must not reference bare ${forbidden}`);
  }
  assert.match(opsCss, /@media\s*\(max-width:\s*42rem\)/, 'phase3-ops-overlays.css must define 42rem responsive rules');
  assert.match(opsCss, /\.rwb-history-tabs\s+a\.active/, 'phase3-ops-overlays.css must style .rwb-history-tabs a.active');

  const historyTabsSection = opsCss.slice(opsCss.indexOf('.rwb-history-tabs'), opsCss.indexOf('.rwb-history-controls'));
  assert.equal(historyTabsSection.includes('--blue-soft'), false, '.rwb-history-tabs must not use legacy --blue-soft pill');
  assert.equal(historyTabsSection.includes('--blue'), false, '.rwb-history-tabs must not use legacy --blue pill');

  const shellCss = stripComments(read('app/research_web/ui_frontend/src/styles/shell.css'));
  assert.ok(shellCss.includes('2.9375rem'));
  assert.ok(shellCss.includes('pointer: coarse'));
  assert.ok(shellCss.includes('.rwb-cmdk-clear-btn'));
  assert.ok(shellCss.includes('.rwb-cmdk-reset-btn'));
});

test('M4 bridge models project Bots, Claw views, History, Overlays & Topbar without regressions', () => {
  const ops = operationsWorkspaceModel({
    section: 'claw-views',
    route: { page: 'claw', clawView: 'plans' },
    catalog: {
      automations: [
        { id: 'a1', name: '早盘跟踪', enabled: true, schedule: { kind: 'daily', hour: 9, minute: 0, timezone: 'Asia/Shanghai' } },
      ],
      automationRuns: [
        { id: 'r1', automation_id: 'a1', automation_name: '早盘跟踪', trigger: 'manual', research_status: 'completed' },
      ],
    },
  });
  assert.equal(ops.section, 'claw-views');
  assert.equal(ops.clawViews.view, 'plans');
  assert.equal(ops.clawViews.automations.length, 1);

  const hist = accountHistoryWorkspaceModel({
    section: 'history',
    route: { historyView: 'active', historyMode: 'all' },
    historyFilter: '不存在的词',
    sessions: [{ id: 's1', mode: 'claw', title: '半导体', status: 'completed', updated_at: '2026-12-03T08:00:00Z' }],
  });
  assert.equal(hist.history.sessions.length, 0);
  assert.equal(hist.history.filter, '不存在的词');

  const tb = topbarModel({
    route: { page: 'market' },
    page: 'market',
    search: 'nonexistent-query',
    searchOpen: true,
    sessions: [],
    skills: [],
  });
  assert.equal(tb.searchOpen, true);
  assert.equal(tb.searchQuery, 'nonexistent-query');

  const ov = overlaysHostModel({
    scenarioState: {
      open: true,
      selected: 'sc1',
      query: 'abc',
      items: [{ id: 'sc1', name: '场景一', coverage: [], steps: [], examples: [], expected_artifacts: [], required_inputs: [], capabilities: [] }],
      inputs: { subject: { kind: 'stock', identity: '600519.SH' }, as_of: '2026-12-03', question: '', material_ids: [] },
      datasets: [],
    },
  });
  assert.equal(ov.scenarioPanel.open, true);
  assert.equal(ov.scenarioPanel.query, 'abc');
});

test('M4 Topbar Command-K clear button resets #global-search value, dispatches input event, and restores focus (when shell-dist is built)', async (t) => {
  const topbarTsxPath = path.join(rootDir, 'app/research_web/ui_frontend/src/Topbar.tsx');
  if (!fs.existsSync(shellDistEntry) || fs.statSync(shellDistEntry).mtimeMs < fs.statSync(topbarTsxPath).mtimeMs) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail('shell-dist/shell.js missing or stale while RWB_REQUIRE_SHELL_DIST=1');
    }
    t.skip('shell-dist/shell.js is not built/fresh in Wave-1 pre-build lane');
    return;
  }

  const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
  const h = (type, props, ...children) => {
    const normalizedProps = props ? { ...props } : {};
    if (children.length === 1) normalizedProps.children = children[0];
    else if (children.length > 1) normalizedProps.children = children;
    return { $$typeof: REACT_ELEMENT_TYPE, type, key: normalizedProps.key ?? null, props: normalizedProps };
  };

  function createTopbarDomShim() {
    const listenersSymbol = Symbol('listeners');
    const matchSimple = (el, sel) => {
      if (!el || el.nodeType !== 1) return false;
      const parts = sel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g);
      if (!parts) return false;
      return parts.every((p) => {
        if (p.startsWith('#')) return el.getAttribute('id') === p.slice(1);
        if (p.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(p.slice(1));
        if (p.startsWith('[')) {
          const inner = p.slice(1, -1);
          const eq = inner.indexOf('=');
          if (eq === -1) return el.hasAttribute(inner);
          const k = inner.slice(0, eq).trim();
          const v = inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
          return el.getAttribute(k) === v;
        }
        return el.tagName.toLowerCase() === p.toLowerCase();
      });
    };
    const matchSelector = (el, selGroup) =>
      selGroup
        .split(',')
        .map((s) => s.trim())
        .some((sel) => {
          const tokens = sel.split(/\s+/).filter(Boolean);
          if (!tokens.length || !matchSimple(el, tokens[tokens.length - 1])) return false;
          let curr = el;
          for (let i = tokens.length - 2; i >= 0; i -= 1) {
            let anc = curr.parentNode;
            while (anc && !matchSimple(anc, tokens[i])) anc = anc.parentNode;
            if (!anc) return false;
            curr = anc;
          }
          return true;
        });

    class DomEvent {
      constructor(type, init = {}) {
        this.type = type;
        this.bubbles = Boolean(init.bubbles);
        this.cancelable = Boolean(init.cancelable);
        this.defaultPrevented = false;
        this.target = null;
        this.currentTarget = null;
        this._stopped = false;
      }
      preventDefault() {
        this.defaultPrevented = true;
      }
      stopPropagation() {
        this._stopped = true;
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
      get firstChild() { return this.childNodes[0] ?? null; }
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
      appendChild(child) { return this.insertBefore(child, null); }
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
        const i = list.findIndex((item) => item.handler === handler && item.capture === capture);
        if (i !== -1) list.splice(i, 1);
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
          if (event._stopped) break;
          const target = path[i];
          event.currentTarget = target;
          for (const { handler, capture } of [...(target[listenersSymbol]?.get(event.type) || [])]) {
            if (capture && typeof handler === 'function') handler.call(target, event);
          }
        }
        if (!event._stopped) {
          event.currentTarget = this;
          for (const { handler } of [...(this[listenersSymbol]?.get(event.type) || [])]) {
            if (typeof handler === 'function') handler.call(this, event);
          }
        }
        if (event.bubbles) {
          for (let i = 1; i < path.length; i += 1) {
            if (event._stopped) break;
            const target = path[i];
            event.currentTarget = target;
            for (const { handler, capture } of [...(target[listenersSymbol]?.get(event.type) || [])]) {
              if (!capture && typeof handler === 'function') handler.call(target, event);
            }
          }
        }
        return !event.defaultPrevented;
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
      get nodeValue() { return this._data; }
      set nodeValue(v) { this._data = String(v ?? ''); }
      get data() { return this._data; }
      set data(v) { this._data = String(v ?? ''); }
    }

    class DomComment extends DomNode {
      constructor(data, doc) {
        super(8, '#comment', doc);
        this._data = String(data ?? '');
      }
    }

    class DomElement extends DomNode {
      constructor(tag, doc, ns = 'http://www.w3.org/1999/xhtml') {
        super(1, tag.toUpperCase(), doc);
        this.tagName = tag.toUpperCase();
        this.namespaceURI = ns;
        this._attrs = new Map();
        this._value = '';
        this._dirtyValue = false;
        this.style = { setProperty() {}, removeProperty() {} };
        this.dataset = new Proxy(
          {},
          {
            get: (_, prop) => this._attrs.get('data-' + String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)),
            set: (_, prop, val) => {
              const attr = 'data-' + String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
              if (val === undefined) this._attrs.delete(attr);
              else this._attrs.set(attr, String(val));
              return true;
            },
          },
        );
      }
      get id() { return this.getAttribute('id') || ''; }
      set id(v) { this.setAttribute('id', v); }
      get className() { return this.getAttribute('class') || ''; }
      set className(v) { this.setAttribute('class', v); }
      get defaultValue() { return this.getAttribute('value') || ''; }
      set defaultValue(v) {
        this.setAttribute('value', v);
      }
      get value() { return this._dirtyValue ? this._value : (this.getAttribute('value') || ''); }
      set value(v) {
        this._dirtyValue = true;
        this._value = String(v ?? '');
      }
      get disabled() { return this.hasAttribute('disabled'); }
      set disabled(v) {
        if (v) this.setAttribute('disabled', '');
        else this.removeAttribute('disabled');
      }
      get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
      setAttribute(name, val) {
        const k = String(name).toLowerCase();
        this._attrs.set(k, String(val ?? ''));
        if (k === 'value' && !this._dirtyValue) this._value = String(val ?? '');
      }
      getAttribute(name) {
        const v = this._attrs.get(String(name).toLowerCase());
        return v === undefined ? null : v;
      }
      hasAttribute(name) { return this._attrs.has(String(name).toLowerCase()); }
      removeAttribute(name) { this._attrs.delete(String(name).toLowerCase()); }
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
      querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
      focus() { this.ownerDocument.activeElement = this; }
      click() {
        if (!this.disabled) {
          this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true }));
        }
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
      }
      createElement(tag) { return new DomElement(tag, this); }
      createElementNS(ns, tag) { return new DomElement(tag, this, ns); }
      createTextNode(d) { return new DomText(d, this); }
      createComment(d) { return new DomComment(d, this); }
      createDocumentFragment() { return new DomNode(11, '#document-fragment', this); }
    }

    const document = new DomDocument();
    const windowObj = {
      document,
      location: { hash: '#/market' },
      Node: DomNode,
      Element: DomElement,
      HTMLElement: DomElement,
      SVGElement: DomElement,
      HTMLInputElement: DomElement,
      HTMLButtonElement: DomElement,
      HTMLIFrameElement: class HTMLIFrameElement extends DomElement {},
      HTMLTextAreaElement: DomElement,
      HTMLSelectElement: DomElement,
      Document: DomDocument,
      Text: DomText,
      Comment: DomComment,
      Event: DomEvent,
      MouseEvent: DomEvent,
      KeyboardEvent: DomEvent,
      matchMedia: () => ({ matches: false }),
      setTimeout: globalThis.setTimeout.bind(globalThis),
      clearTimeout: globalThis.clearTimeout.bind(globalThis),
      requestAnimationFrame: (fn) => globalThis.setTimeout(fn, 0),
      cancelAnimationFrame: (id) => globalThis.clearTimeout(id),
      fetch: async () => ({ ok: true, json: async () => ({ items: [] }) }),
      history: { back() {}, forward() {} },
      addEventListener() {},
      removeEventListener() {},
    };
    windowObj.window = windowObj;
    document.defaultView = windowObj;
    return { document, window: windowObj, DomEvent };
  }

  const dom = createTopbarDomShim();
  const keys = [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'SVGElement',
    'HTMLInputElement', 'HTMLButtonElement', 'HTMLIFrameElement', 'HTMLTextAreaElement', 'HTMLSelectElement', 'Document', 'Text', 'Comment',
    'Event', 'MouseEvent', 'KeyboardEvent', 'requestAnimationFrame', 'cancelAnimationFrame',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: dom.window[k] });
  }

  const flush = async () => {
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setTimeout(r, 10));
    await new Promise((r) => setImmediate(r));
  };

  let handle = null;
  try {
    const bundle = await import(pathToFileURL(shellDistEntry).href);
    const container = dom.document.createElement('div');
    dom.document.body.appendChild(container);
    const delegatedInputs = [];
    container.addEventListener('input', (ev) => {
      delegatedInputs.push({ target: ev.target, value: ev.target?.value, bubbles: ev.bubbles });
    });

    handle = bundle.mountResearchShell(container, { marker: 'm4-topbar-cmdk-clear' });
    const makeTopbarProps = (searchQuery) => ({
      secondaryOpen: false,
      searchOpen: true,
      searchQuery,
      breadcrumb: { moduleLabel: '市场' },
      hasContextControl: false,
      hasSidebarControl: true,
      contextOpen: false,
      runtimeStatus: null,
      searchResults: {
        isClawNative: false,
        pending: false,
        error: '',
        unavailableCount: 0,
        hasMore: false,
        heading: '',
        emptyText: '未找到匹配的页面、会话或能力',
        sessions: [],
        capabilities: [],
      },
    });

    handle.render({ children: h(bundle.Topbar, makeTopbarProps('zzzz-no-match-query')) });
    await flush();

    const searchInput = container.querySelector('#global-search');
    assert.ok(searchInput, '#global-search must render');
    assert.equal(searchInput.value, 'zzzz-no-match-query');

    const clearBtn = container.querySelector('[data-clear-global-search]');
    assert.ok(clearBtn, 'clear button must render when query is non-empty');
    clearBtn.click();
    await flush();

    assert.equal(searchInput.value, '');
    assert.equal(delegatedInputs.length, 1);
    assert.equal(delegatedInputs[0].target, searchInput);
    assert.equal(delegatedInputs[0].value, '');
    assert.equal(delegatedInputs[0].bubbles, true);
    assert.equal(dom.document.activeElement, searchInput);

    for (const [query, state] of [
      ['', {}],
      ['市场全景', {}],
      ['another-miss-xyz', { pending: true }],
      ['another-miss-xyz', { error: '搜索失败' }],
    ]) {
      const props = makeTopbarProps(query);
      Object.assign(props.searchResults, state);
      handle.render({ children: h(bundle.Topbar, props) });
      await flush();
      assert.equal(container.querySelector('[data-reset-global-search]'), null);
    }

    // Simulate user typing a new unmatched query and verify empty-state reset button behaves identically
    dom.document.activeElement = dom.document.body;
    searchInput.value = 'another-miss-xyz';
    handle.render({ children: h(bundle.Topbar, makeTopbarProps('another-miss-xyz')) });
    await flush();
    assert.equal(searchInput.value, 'another-miss-xyz');

    assert.ok(container.querySelector('[data-ask-fingpt]'));
    const resetBtn = container.querySelector('[data-reset-global-search]');
    assert.ok(resetBtn, 'empty-state reset button must render when unmatched query is non-empty');
    resetBtn.click();
    await flush();

    assert.equal(searchInput.value, '');
    assert.equal(delegatedInputs.length, 2);
    assert.equal(delegatedInputs[1].target, searchInput);
    assert.equal(delegatedInputs[1].value, '');
    assert.equal(delegatedInputs[1].bubbles, true);
    assert.equal(dom.document.activeElement, searchInput);
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});
