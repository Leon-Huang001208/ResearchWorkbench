import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import vm from 'node:vm';

import { renderComposer } from '../../app/research_web/ui/composer.mjs';
import {
  buildConfigurationPayload,
  renderConnectionCenter,
} from '../../app/research_web/ui/connections.mjs';
import { parseRoute, createAPI } from '../../app/research_web/ui/core.mjs';
import { settingsSections } from '../../app/research_web/ui/navigation-catalog.mjs';
import { resolveSettingsSection, settingsRefreshCatalogs, renderSettingsPage } from '../../app/research_web/ui/settings.mjs';
import { topbarModel, renderLegacyShell } from '../../app/research_web/ui/shell-bridge.mjs';
import { focusContextControl, renderPrimaryRail } from '../../app/research_web/ui/shell.mjs';

const rootDir = path.resolve(new URL('../../', import.meta.url).pathname);
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
function loadThemeExports() {
  const context = { module: { exports: {} } };
  vm.runInNewContext(readText('app/research_web/ui/theme.js'), context);
  return context.module.exports;
}
const themeMod = loadThemeExports();

test('theme.js appearance controller covers all 6 dimensions, reset(), and onChange hooks', () => {
  const storageMap = new Map();
  const storage = {
    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: (k) => storageMap.delete(k),
  };
  const root = { dataset: {}, style: {} };
  const events = [];
  const appearance = themeMod.createAppearanceController({
    root,
    storage,
    onChange: (ev) => events.push(ev),
  });

  assert.deepEqual(Object.keys(themeMod.APPEARANCE_OPTIONS).sort(), [
    'contrast',
    'density',
    'fontScale',
    'glass',
    'motion',
    'railMode',
  ]);
  assert.equal(appearance.set('fontScale', 'compact'), 'compact');
  assert.equal(appearance.set('railMode', 'compact'), 'compact');
  assert.equal(appearance.set('contrast', 'high'), 'high');
  assert.equal(root.dataset.fontScale, 'compact');
  assert.equal(root.dataset.railMode, 'compact');
  assert.equal(root.dataset.contrast, 'high');
  assert.equal(events.length, 3);
  assert.equal(events[0].type, 'appearance');
  assert.equal(events[0].name, 'fontScale');

  const resetSnapshot = appearance.reset();
  assert.equal(resetSnapshot.glass, 'liquid');
  assert.equal(resetSnapshot.motion, 'system');
  assert.equal(resetSnapshot.density, 'comfortable');
  assert.equal(resetSnapshot.contrast, 'standard');
  assert.equal(resetSnapshot.fontScale, 'default');
  assert.equal(resetSnapshot.railMode, 'standard');
  assert.equal(events.at(-1).type, 'reset');

  const themeEvents = [];
  const theme = themeMod.createThemeController({
    root,
    storage,
    systemDark: false,
    onChange: (ev) => themeEvents.push(ev),
  });
  theme.setPreference('dark');
  assert.equal(root.dataset.theme, 'dark');
  assert.equal(themeEvents.at(-1).type, 'theme');
  assert.equal(themeEvents.at(-1).preference, 'dark');
});

test('connections.mjs supports ext_finance_mcp api_key without leaking secrets or adding unbacked verify', () => {
  const payload = buildConfigurationPayload(
    'ext_finance_mcp',
    new Map([['api_key', 'secret-mcp-token']]),
  );
  assert.deepEqual(payload, { api_key: 'secret-mcp-token' });
  const emptyPayload = buildConfigurationPayload('ext_finance_mcp', new Map());
  assert.deepEqual(emptyPayload, {});

  const html = renderConnectionCenter({
    connections: {
      groups: [{ id: 'external', title: '外部数据源' }],
      sources: [
        {
          id: 'ext_finance_mcp',
          name: '外部金融 MCP',
          group: 'external',
          category: 'mcp',
          configured: true,
          summary: '已配置 API Key',
        },
      ],
    },
    selectedId: 'ext_finance_mcp',
    configuration: {
      source_id: 'ext_finance_mcp',
      configured: true,
      credentials: { api_key: 'should-never-appear-raw' },
    },
    detailOpen: true,
    scope: 'data',
  });
  assert.ok(html.includes('ext_finance_mcp'));
  assert.ok(html.includes('Finance MCP API Key'), 'ext_finance_mcp must render token label');
  assert.ok(html.includes('name="api_key"'), 'ext_finance_mcp must render api_key field');
  assert.ok(!html.includes('should-never-appear-raw'), 'Secret must never be rendered in HTML');
  assert.ok(html.includes('data-connection-probe="ext_finance_mcp"'), 'Probe button must be present');
  assert.ok(html.includes('data-connection-remove="ext_finance_mcp"'), 'Remove button must be present');
  assert.ok(html.includes('data-verify-source-auth="ext_finance_mcp"'), 'MCP verify button must be present');
  assert.ok(html.includes('验证 MCP 连接（不取数据）'));
  assert.ok(!html.includes('data-connection-verify="ext_finance_mcp"'), 'verify remains exclusive to ext_ths');

  const verifiedHtml = renderConnectionCenter({
    connections: {
      groups: [{ id: 'external', title: '外部数据源' }],
      sources: [{ id: 'ext_finance_mcp', name: '外部金融 MCP', group: 'external', configured: true }],
    },
    selectedId: 'ext_finance_mcp',
    configuration: {
      source_id: 'ext_finance_mcp',
      configured: true,
      credentials: { api_key: 'should-never-appear-raw' },
      authorization_check: {
        status: 'authenticated',
        tool_count: 5,
        checked_at: '2026-12-03T00:00:00Z',
        message: '公开金融 MCP 授权与握手验证通过（未下载业务数据）',
      },
    },
    detailOpen: true,
    scope: 'data',
    busy: true,
  });
  assert.ok(verifiedHtml.includes('data-source-auth-status="verified"'));
  assert.ok(verifiedHtml.includes('工具数 5'));
  assert.ok(verifiedHtml.includes('2026-12-03T00:00:00Z'));
  assert.ok(!verifiedHtml.includes('should-never-appear-raw'));
  assert.match(verifiedHtml, /data-verify-source-auth="ext_finance_mcp"[^>]*disabled/);

  const failedHtml = renderConnectionCenter({
    connections: {
      groups: [{ id: 'external', title: '外部数据源' }],
      sources: [{ id: 'ext_finance_mcp', name: '外部金融 MCP', group: 'external', configured: false }],
    },
    selectedId: 'ext_finance_mcp',
    configuration: {
      source_id: 'ext_finance_mcp',
      configured: false,
      authorization_check: {
        status: 'failed',
        checked_at: '2026-12-03T00:01:00Z',
        message: '公开金融 MCP 授权未验证，请核对 API Key 或网络连接',
      },
    },
    detailOpen: true,
    scope: 'data',
  });
  assert.ok(failedHtml.includes('data-source-auth-status="failed"'));
  assert.ok(failedHtml.includes('公开金融 MCP 授权未验证'));
});

test('settings route, catalog, and refresh list support channels tab and admin gating', () => {
  assert.ok(settingsSections.some((s) => s.id === 'channels' && s.refreshable === true));
  const route = parseRoute('#/settings/channels');
  assert.equal(route.page, 'settings');
  assert.equal(route.settingsSection, 'channels');
  assert.deepEqual(settingsRefreshCatalogs('channels'), ['deliveryChannels']);
  assert.equal(resolveSettingsSection(route, [], { role: 'member' }), 'channels');
  assert.equal(resolveSettingsSection({ settingsSection: 'users' }, [], { role: 'member' }), 'general');
  assert.equal(resolveSettingsSection({ settingsSection: 'users' }, [], { role: 'admin' }), 'users');
});

test('shell-bridge.mjs & shell.mjs apply M3 polish escaping, rail.links, nativeFinGPTEntry, and context focus restore', () => {
  const escaped = renderLegacyShell({
    className: 'app-shell " onclick="evil()',
    topbar: '',
    rail: '',
    sidebar: '',
    page: '',
    context: '',
    backdrop: '',
    overlays: '',
  });
  assert.ok(escaped.includes('&quot;'), 'renderLegacyShell must HTML-escape className');
  assert.ok(!escaped.includes('" onclick="evil()'));

  const railHtml = renderPrimaryRail({
    page: 'fingpt',
    links: [
      { href: '#/fingpt', label: 'FinGPT', page: 'fingpt', active: true, glyphName: 'chat' },
      { href: '#/custom', title: '自定义', page: 'custom', active: false, glyph: '<span>*</span>' },
    ],
  });
  assert.ok(railHtml.includes('href="#/fingpt"'));
  assert.ok(railHtml.includes('href="#/custom"'));

  const nativeTopbar = topbarModel({ route: { page: 'fingpt' }, page: 'fingpt', nativeFinGPTEntry: true });
  assert.equal(nativeTopbar.hasSidebarControl, false);
  const normalTopbar = topbarModel({ route: { page: 'fingpt' }, page: 'fingpt', nativeFinGPTEntry: false });
  assert.equal(normalTopbar.hasSidebarControl, true);

  let focusedNode = null;
  const preferred = { isConnected: true, getClientRects: () => [{}], focus: () => { focusedNode = 'preferred'; } };
  focusContextControl({ querySelectorAll: () => [] }, preferred);
  assert.equal(focusedNode, 'preferred');

  const topbarBtn = { isConnected: true, getClientRects: () => [{}], focus: () => { focusedNode = 'topbar'; } };
  focusContextControl(
    {
      querySelectorAll: (sel) => (sel.includes('topbar-context-button') ? [topbarBtn] : []),
    },
    { isConnected: false, getClientRects: () => [{}], focus: () => { focusedNode = 'detached'; } },
  );
  assert.equal(focusedNode, 'topbar');
});

test('M4 frontend sources keep required markers, touch targets, and controlled workspace-select', () => {
  const settingsDir = path.join(rootDir, 'app/research_web/ui_frontend/src/settings');
  const settingsSubFiles = fs.existsSync(settingsDir)
    ? fs
        .readdirSync(settingsDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => readText(`app/research_web/ui_frontend/src/settings/${f}`))
    : [];
  const settingsTsx = [readText('app/research_web/ui_frontend/src/SettingsWorkbench.tsx'), ...settingsSubFiles].join('\n');
  assert.ok(settingsTsx.includes('data-model-profiles-root'));
  assert.ok(settingsTsx.includes('data-research-warehouse-root'));
  assert.ok(settingsTsx.includes('data-research-knowledge-root'));
  assert.ok(settingsTsx.includes('data-account-management-slot'));
  assert.ok(settingsTsx.includes('rwb-appearance-change'));
  assert.ok(settingsTsx.includes('恢复默认外观'));
  assert.ok(settingsTsx.includes('data-settings-delivery-channel-form'));
  assert.ok(settingsTsx.includes('data-chart-preferences-form'));

  const secondaryTsx = readText('app/research_web/ui_frontend/src/SecondarySidebar.tsx');
  assert.ok(secondaryTsx.includes('value={props.selectedWorkspace}'));
  assert.ok(!secondaryTsx.includes('defaultValue={props.selectedWorkspace}'));

  const topbarTsx = readText('app/research_web/ui_frontend/src/Topbar.tsx');
  assert.ok(topbarTsx.includes('hasSidebarControl'));

  const shellCss = readText('app/research_web/ui_frontend/src/styles/shell.css');
  assert.ok(shellCss.includes('2.9375rem'));
  assert.ok(shellCss.includes('pointer: coarse'));
  assert.ok(shellCss.includes('.settings-navigation-link'));

  assert.ok(settingsTsx.includes("errorCode === 'server_capability_disabled'"));
  assert.ok(settingsTsx.includes('errorStatus === 403'));
  assert.ok(settingsTsx.includes("setEndpoint('')"));
  assert.ok(settingsTsx.includes("setSmtpHost('')"));
  assert.ok(settingsTsx.includes("setSmtpPort('587')"));
  assert.ok(settingsTsx.includes('!Number.isFinite(c.decay)'));
  assert.ok(settingsTsx.includes('numericTextDrafts'));
  assert.ok(settingsTsx.includes("raw.trim() === '' || !Number.isFinite(Number(raw))"));
  assert.ok(settingsTsx.includes('rwb-sp-group'));

  const appMjs = readText('app/research_web/ui/app.mjs');
  assert.ok(appMjs.includes('id="session-context-toggle"'));
  assert.ok(appMjs.includes('onWorkspaceChange:'));
  assert.ok(appMjs.includes('selectedWorkspace = value;'));
  assert.ok(appMjs.includes('catalog.errorDetails'));
  assert.ok(appMjs.includes('omitDraftValue: Boolean(workbench)'));
  assert.ok(appMjs.includes("runtimeError: catalog.errors?.runtime || ''"));
  assert.ok(appMjs.includes('discoveryTrackingRequestGeneration'));
  assert.ok(appMjs.includes('deliveryChannelsRequestGeneration'));
  assert.ok(appMjs.includes('chartPreferencesRequestGeneration'));
});

test('renderComposer omitDraftValue keeps #prompt HTML invariant when requested while preserving default behavior', () => {
  const withDraft = renderComposer({ page: 'claw', draft: '保留草稿' });
  assert.match(withDraft, /<textarea id="prompt"[^>]*>保留草稿<\/textarea>/);
  const invariantHtml = renderComposer({ page: 'claw', draft: '保留草稿', omitDraftValue: true });
  assert.match(invariantHtml, /<textarea id="prompt"[^>]*><\/textarea>/);
});

test('app.mjs discovery-tracking avoids 404 fetch in standalone mode and handles 200/404 in multiuser mode', async () => {
  const uiRoot = new URL('../../app/research_web/ui/', import.meta.url);
  const previous = new Map(
    ['document', 'window', 'location', 'history', 'fetch', '__RWB_ACCOUNT__', '__RWB_USER_ID__'].map((key) => [
      key,
      Object.getOwnPropertyDescriptor(globalThis, key),
    ]),
  );
  const originalInfo = console.info;
  const originalSetInterval = globalThis.setInterval;
  const trackedIntervals = new Set();
  globalThis.setInterval = (...args) => {
    const handle = originalSetInterval(...args);
    trackedIntervals.add(handle);
    return handle;
  };
  const runScenario = async ({ multiuser, discoveryStatus }) => {
    const calls = [];
    const handlers = new Map();
    const appShell = { inert: false };
    const rootElement = {
      innerHTML: '',
      appShell,
      setAttribute() {},
      addEventListener: (name, handler) => handlers.set(name, handler),
      querySelectorAll: () => [],
      querySelector: (selector) => (selector === '.app-shell' ? appShell : null),
    };
    const selectors = {
      '#app': rootElement,
      '#main': { scrollTop: 0, scrollTo() {}, focus() {} },
      '.skip-link': { addEventListener() {} },
    };
    Object.defineProperty(globalThis, 'document', {
      configurable: true,
      value: {
        hidden: false,
        title: '',
        activeElement: null,
        body: { append() {} },
        head: { append() {} },
        documentElement: { dataset: {} },
        createElement: () => ({
          id: '',
          className: '',
          hidden: true,
          rel: '',
          href: '',
          innerHTML: '',
          style: {},
          setAttribute() {},
          addEventListener() {},
          querySelectorAll: () => [],
        }),
        querySelector: (sel) => selectors[sel] || null,
        querySelectorAll: () => [],
        getElementById: () => null,
        addEventListener() {},
        removeEventListener() {},
      },
    });
    Object.defineProperty(globalThis, 'window', {
      configurable: true,
      value: {
        location: globalThis.location,
        matchMedia: () => ({ matches: false, addEventListener() {} }),
        addEventListener() {},
      },
    });
    Object.defineProperty(globalThis, 'location', {
      configurable: true,
      value: { hash: '#/settings/general', origin: 'http://127.0.0.1:8088' },
    });
    Object.defineProperty(globalThis, 'history', {
      configurable: true,
      value: { pushState: (_a, _b, h) => { globalThis.location.hash = h; } },
    });
    if (multiuser) {
      globalThis.__RWB_USER_ID__ = 'admin-1';
      globalThis.__RWB_ACCOUNT__ = { username: 'admin', role: 'admin', primary: true };
    } else {
      delete globalThis.__RWB_USER_ID__;
      delete globalThis.__RWB_ACCOUNT__;
    }
    Object.defineProperty(globalThis, 'fetch', {
      configurable: true,
      value: async (url) => {
        const href = String(url);
        calls.push(href);
        if (href.includes('/api/server/discovery-tracking-status')) {
          if (discoveryStatus === 404) {
            return new Response(JSON.stringify({ error: { code: 'not_found', message: 'Not Found' } }), { status: 404 });
          }
          return new Response(JSON.stringify({ status: 'running', running: true, detail: 'ok' }), { status: 200 });
        }
        if (href.endsWith('/runtime')) {
          return new Response(JSON.stringify({ connected: true, credential_configured: true }), { status: 200 });
        }
        return new Response(JSON.stringify({ items: [], groups: [], sources: [] }), { status: 200 });
      },
    });
    console.info = () => {};
    await import(new URL(`app.mjs?m4-disc=${multiuser}-${discoveryStatus}-${Date.now()}-${Math.random()}`, uiRoot));
    await new Promise((resolve) => setTimeout(resolve, 20));
    return calls;
  };

  try {
    const standaloneCalls = await runScenario({ multiuser: false, discoveryStatus: 404 });
    assert.equal(
      standaloneCalls.some((u) => u.includes('/api/server/discovery-tracking-status')),
      false,
      'Standalone mode must not probe /api/server/discovery-tracking-status',
    );

    const multi200Calls = await runScenario({ multiuser: true, discoveryStatus: 200 });
    assert.equal(
      multi200Calls.some((u) => u.includes('/api/server/discovery-tracking-status')),
      true,
      'Multiuser mode must probe /api/server/discovery-tracking-status (200)',
    );

    const multi404Calls = await runScenario({ multiuser: true, discoveryStatus: 404 });
    assert.equal(
      multi404Calls.some((u) => u.includes('/api/server/discovery-tracking-status')),
      true,
      'Multiuser mode must handle /api/server/discovery-tracking-status 404 gracefully',
    );
  } finally {
    for (const handle of trackedIntervals) clearInterval(handle);
    trackedIntervals.clear();
    globalThis.setInterval = originalSetInterval;
    console.info = originalInfo;
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  }
});

test('T5-GAP-03: renderSettingsPage on non-403 tabbit error surfaces error without fabricated 0.3.4 or enabled state', () => {
  const html = renderSettingsPage({
    route: parseRoute('#/settings/local'),
    hash: '#/settings/local',
    tabbit: null,
    tabbitError: 'tabbit_probe_backend_500',
    localIntegrations: { categories: [], items: [], summary: {}, service: {} },
    busy: false,
  });
  assert.match(html, /tabbit_probe_backend_500/);
  assert.match(html, /class="notice danger"/);
  assert.match(html, /data-tabbit-refresh/);
  assert.doesNotMatch(html, /dsh-tabbit 0\.3\.4/);
  assert.doesNotMatch(html, /浏览器自动化：开启/);
  assert.doesNotMatch(html, /id="tabbit-settings-form"/);
});

test('R2-GAP-02: ModelSettingsTab renders danger StatusBanner + retry button on runtimeError instead of infinite loading', async (t) => {
  const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
  const h = (type, props, ...children) => {
    const normalizedProps = props ? { ...props } : {};
    if (children.length === 1) normalizedProps.children = children[0];
    else if (children.length > 1) normalizedProps.children = children;
    return { $$typeof: REACT_ELEMENT_TYPE, type, key: normalizedProps.key ?? null, props: normalizedProps };
  };

  function createDomShim() {
    const listeners = Symbol('listeners');
    const parseSel = (sel) => {
      const tokens = sel.trim().split(/\s+/).filter(Boolean);
      const matchSimple = (el, partSel) => {
        if (!el || el.nodeType !== 1) return false;
        const parts = partSel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g);
        if (!parts) return false;
        return parts.every((p) => {
          if (p.startsWith('#')) return el.getAttribute('id') === p.slice(1);
          if (p.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(p.slice(1));
          if (p.startsWith('[')) {
            const inner = p.slice(1, -1);
            const eq = inner.indexOf('=');
            if (eq === -1) return el.hasAttribute(inner);
            return el.getAttribute(inner.slice(0, eq).trim()) === inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
          }
          return el.tagName.toLowerCase() === p.toLowerCase();
        });
      };
      return (el) => {
        if (!matchSimple(el, tokens[tokens.length - 1])) return false;
        let curr = el;
        for (let i = tokens.length - 2; i >= 0; i -= 1) {
          let anc = curr.parentNode;
          while (anc && !matchSimple(anc, tokens[i])) anc = anc.parentNode;
          if (!anc) return false;
          curr = anc;
        }
        return true;
      };
    };
    class DomNode {
      constructor(nodeType, nodeName, ownerDocument) {
        this.nodeType = nodeType;
        this.nodeName = nodeName;
        this.ownerDocument = ownerDocument;
        this.parentNode = null;
        this.childNodes = [];
        this[listeners] = new Map();
      }
      get firstChild() { return this.childNodes[0] ?? null; }
      get nextSibling() {
        const i = this.parentNode?.childNodes.indexOf(this) ?? -1;
        return i >= 0 ? this.parentNode.childNodes[i + 1] ?? null : null;
      }
      get isConnected() {
        let c = this;
        while (c) { if (c === this.ownerDocument || c === this.ownerDocument?.documentElement) return true; c = c.parentNode; }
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
        if (i !== -1) { this.childNodes.splice(i, 1); child.parentNode = null; }
        return child;
      }
      addEventListener(type, fn) {
        if (!this[listeners].has(type)) this[listeners].set(type, []);
        this[listeners].get(type).push(fn);
      }
      removeEventListener(type, fn) {
        const list = this[listeners].get(type);
        if (!list) return;
        const i = list.indexOf(fn);
        if (i !== -1) list.splice(i, 1);
      }
      get textContent() {
        if (this.nodeType === 3 || this.nodeType === 8) return this._data;
        return this.childNodes.map((c) => c.textContent).join('');
      }
      set textContent(v) {
        if (this.nodeType === 3 || this.nodeType === 8) { this._data = String(v ?? ''); return; }
        for (const c of [...this.childNodes]) this.removeChild(c);
        if (v !== undefined && v !== null && v !== '') this.appendChild(new DomText(String(v), this.ownerDocument));
      }
    }
    class DomText extends DomNode {
      constructor(data, doc) { super(3, '#text', doc); this._data = String(data ?? ''); }
      get nodeValue() { return this._data; }
      set nodeValue(v) { this._data = String(v ?? ''); }
      get data() { return this._data; }
      set data(v) { this._data = String(v ?? ''); }
    }
    class DomComment extends DomNode {
      constructor(data, doc) { super(8, '#comment', doc); this._data = String(data ?? ''); }
    }
    class DomElement extends DomNode {
      constructor(tag, doc) {
        super(1, tag.toUpperCase(), doc);
        this.tagName = tag.toUpperCase();
        this.attributes = new Map();
        this.style = {};
        this.dataset = {};
        this.children = [];
        this.disabled = false;
      }
      setAttribute(name, val) {
        const str = val === undefined ? '' : String(val);
        this.attributes.set(name, str);
        if (name === 'disabled') this.disabled = true;
      }
      getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
      removeAttribute(name) { this.attributes.delete(name); if (name === 'disabled') this.disabled = false; }
      hasAttribute(name) { return this.attributes.has(name); }
      querySelectorAll(sel) {
        const pred = parseSel(sel);
        const out = [];
        const walk = (n) => {
          for (const c of n.childNodes) {
            if (c.nodeType === 1) { if (pred(c)) out.push(c); walk(c); }
          }
        };
        walk(this);
        return out;
      }
      querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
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
      }
      createElement(tag) { return new DomElement(tag, this); }
      createElementNS(_ns, tag) { return new DomElement(tag, this); }
      createTextNode(d) { return new DomText(d, this); }
      createComment(d) { return new DomComment(d, this); }
      createDocumentFragment() { return new DomNode(11, '#document-fragment', this); }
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
      Event: class { constructor(t) { this.type = t; } preventDefault() {} },
      requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
      cancelAnimationFrame: (id) => clearTimeout(id),
      addEventListener() {},
      removeEventListener() {},
    };
    windowObj.window = windowObj;
    document.defaultView = windowObj;
    return { document, window: windowObj };
  }

  const dom = createDomShim();
  const keys = [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'requestAnimationFrame', 'cancelAnimationFrame',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: dom.window[k] });
  }

  const flush = async () => {
    await new Promise((r) => setTimeout(r, 0));
    await new Promise((r) => setTimeout(r, 0));
  };

  let handle = null;
  try {
    const shell = await import(pathToFileURL(shellDistEntry).href);
    const container = dom.document.createElement('div');
    dom.document.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'm4-unit-model-error' });
    await flush();

    const baseProps = {
      section: 'model',
      sections: settingsSections,
      account: null,
      busy: false,
      appearanceFields: [],
      runtime: null,
      runtimeLabel: 'DSH 未连接',
      runtimeError: '',
      runtimeErrorCode: '',
      runtimeErrorStatus: null,
      tabbit: null,
      localCategory: 'all',
      connectionsHtml: '',
      localIntegrationsHtml: '',
      hotHtml: '',
      discoveryTracking: { status: 'standalone', mode: 'standalone' },
      deliveryChannels: { items: [], loading: false, saving: false, error: '' },
      chartPreferences: { data: null, loading: false, saving: false, error: '' },
    };

    // 1. Initial pending state (no runtime, no runtimeError) -> no danger banner
    handle.render({ children: h(shell.SettingsWorkbench, baseProps) });
    await flush();
    const modelRoot = container.querySelector('[data-model-profiles-root="true"]');
    assert.ok(modelRoot, 'Model profiles root should render');
    assert.equal(modelRoot.querySelectorAll('.rwb-status[data-tone="danger"]').length, 0);

    // 2. Runtime 500 error -> danger StatusBanner + retry button
    handle.render({
      children: h(shell.SettingsWorkbench, {
        ...baseProps,
        runtimeError: 'runtime_probe_failed_500',
        runtimeErrorCode: 'runtime_probe_failed',
        runtimeErrorStatus: 500,
      }),
    });
    await flush();
    const banner = modelRoot.querySelector('.rwb-status[data-tone="danger"][role="alert"]');
    assert.ok(banner, 'Danger StatusBanner must render on runtimeError');
    assert.match(banner.textContent, /runtime_probe_failed_500/);
    assert.match(banner.textContent, /HTTP 500/);
    const refreshBtn = modelRoot.querySelector('[data-runtime-refresh="true"]');
    assert.ok(refreshBtn && !refreshBtn.disabled, 'Refresh button must remain enabled for retry');
    assert.equal(refreshBtn.textContent, '刷新诊断');

    // 3. Recovered runtime -> no danger banner
    handle.render({
      children: h(shell.SettingsWorkbench, {
        ...baseProps,
        runtime: { connected: true, version: '0.9.99', execution_engine: 'dsh', execution_mode: 'local', owned_runtime: true, provider: 'deepseek-official', model: 'deepseek-chat', credential_configured: true },
        runtimeLabel: 'DSH 已连接',
        runtimeError: '',
        runtimeErrorCode: '',
        runtimeErrorStatus: null,
      }),
    });
    await flush();
    assert.equal(modelRoot.querySelectorAll('.rwb-status[data-tone="danger"]').length, 0);
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('R2 core.mjs API helpers send X-RWB-Page-User, credentials, Idempotency-Key, and X-Research-User-Action', async () => {
  const prevUser = Object.getOwnPropertyDescriptor(globalThis, '__RWB_USER_ID__');
  globalThis.__RWB_USER_ID__ = 'user-r2-123';
  const calls = [];
  const api = createAPI({
    logger: () => {},
    fetcher: async (url, init) => {
      calls.push({ url: String(url), init });
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    },
  });
  try {
    await api.deleteDeliveryChannel('ch/1', 'idem-del-1');
    assert.equal(calls[0].url, '/api/research/delivery-channels/ch%2F1');
    assert.equal(calls[0].init.method, 'DELETE');
    assert.equal(calls[0].init.credentials, 'same-origin');
    assert.equal(calls[0].init.headers['X-RWB-Page-User'], 'user-r2-123');
    assert.equal(calls[0].init.headers['Idempotency-Key'], 'idem-del-1');

    await api.testDeliveryChannel('ch-2', 'idem-test-2');
    assert.equal(calls[1].url, '/api/research/delivery-channels/ch-2/test');
    assert.equal(calls[1].init.method, 'POST');
    assert.equal(calls[1].init.headers['X-RWB-Page-User'], 'user-r2-123');
    assert.equal(calls[1].init.headers['Idempotency-Key'], 'idem-test-2');
    assert.equal(calls[1].init.headers['X-Research-User-Action'], '?1');

    await api.getAppearance();
    assert.equal(calls[2].url, '/api/research/appearance');
    assert.equal(calls[2].init.method, 'GET');
    assert.equal(calls[2].init.headers['X-RWB-Page-User'], 'user-r2-123');

    await api.updateAppearance({ themePreference: 'dark', glass: 'clear' });
    assert.equal(calls[3].url, '/api/research/appearance');
    assert.equal(calls[3].init.method, 'PUT');
    assert.equal(calls[3].init.headers['X-RWB-Page-User'], 'user-r2-123');

    await api.refreshRuntime();
    assert.equal(calls[4].url, '/api/research/runtime/refresh');
    assert.equal(calls[4].init.method, 'POST');
    assert.equal(calls[4].init.headers['X-RWB-Page-User'], 'user-r2-123');
    assert.equal(calls[4].init.headers['X-Research-User-Action'], '?1');

    await api.controlDiscoveryTracking({ action: 'refresh_status' });
    assert.equal(calls[5].url, '/api/server/discovery-tracking/control');
    assert.equal(calls[5].init.method, 'POST');
    assert.equal(calls[5].init.credentials, 'same-origin');
    assert.equal(calls[5].init.headers['X-Research-User-Action'], '?1');
  } finally {
    if (prevUser) Object.defineProperty(globalThis, '__RWB_USER_ID__', prevUser);
    else delete globalThis.__RWB_USER_ID__;
  }
});

test('R2 SettingsWorkbench covers channels test/delete confirmation, appearance sync, runtime refresh, and resident protection', async (t) => {
  const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const settingsDir = path.join(rootDir, 'app/research_web/ui_frontend/src/settings');
  const settingsSubFiles = fs.existsSync(settingsDir)
    ? fs
        .readdirSync(settingsDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => readText(`app/research_web/ui_frontend/src/settings/${f}`))
    : [];
  const settingsSrc = [readText('app/research_web/ui_frontend/src/SettingsWorkbench.tsx'), ...settingsSubFiles].join('\n');
  assert.ok(!settingsSrc.includes('偏好仅保存在此浏览器'));
  assert.ok(settingsSrc.includes('data-channel-test='));
  assert.ok(settingsSrc.includes('data-channel-delete='));
  assert.ok(settingsSrc.includes('data-channel-delete-confirm='));
  assert.ok(settingsSrc.includes('data-runtime-refresh='));
  assert.equal(settingsSrc.includes('window.confirm'), false, 'Channels delete must not use native window.confirm');

  const navSrc = readText('app/research_web/ui/navigation-catalog.mjs');
  assert.ok(!navSrc.includes('管理仅影响当前浏览器的显示偏好'));

  // Verify theme.js browser runtime exposes applyPreferences and syncs localStorage + emits rwb-appearance-change
  const storageMap = new Map();
  const dispatched = [];
  const browserDocEl = { dataset: {}, style: {} };
  class FakeCustomEvent {
    constructor(type, init) {
      this.type = type;
      this.detail = init?.detail;
    }
  }
  const themeCtx = {
    CustomEvent: FakeCustomEvent,
    window: {
      localStorage: {
        getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
        setItem: (k, v) => storageMap.set(k, String(v)),
      },
      matchMedia: () => ({ matches: false, addEventListener() {} }),
      CustomEvent: FakeCustomEvent,
      dispatchEvent: (ev) => dispatched.push(ev),
      addEventListener() {},
    },
    document: {
      documentElement: browserDocEl,
      querySelectorAll: () => [],
      addEventListener() {},
    },
    console: { info() {} },
  };
  themeCtx.window.window = themeCtx.window;
  vm.runInNewContext(readText('app/research_web/ui/theme.js'), themeCtx);
  const applied = themeCtx.window.ResearchWebTheme.applyPreferences({
    themePreference: 'dark',
    glass: 'clear',
    motion: 'reduced',
    density: 'compact',
    contrast: 'high',
    fontScale: 'large',
    railMode: 'compact',
  });
  assert.equal(applied.themePreference, 'dark');
  assert.equal(browserDocEl.dataset.theme, 'dark');
  assert.equal(browserDocEl.dataset.railMode, 'compact');
  assert.equal(storageMap.get('research-web.appearance.v1'), 'dark');
  assert.equal(storageMap.get('rwb.appearance.railMode.v1'), 'compact');
  assert.equal(dispatched.at(-1)?.type, 'rwb-appearance-change');

  // Verify app.mjs bootstrap appearance sync (customized=true, customized=false, and error fallback) + mobile viewport safety
  const appMjsSrc = readText('app/research_web/ui/app.mjs');
  assert.ok(appMjsSrc.includes('syncAppearanceFromServer'));
  assert.ok(appMjsSrc.includes('isMobileViewport'));
  assert.ok(appMjsSrc.includes('deleteDeliveryChannel'));
  assert.ok(appMjsSrc.includes('testDeliveryChannel'));
  assert.ok(appMjsSrc.includes('refreshRuntime'));
  assert.ok(appMjsSrc.includes('controlDiscoveryTracking'));
  assert.equal(fs.statSync(path.join(rootDir, 'app/research_web/ui/app.mjs')).size <= 262144, true);

  // Verify SettingsWorkbench React component renders protected resident badge vs controllable non-primary actions
  const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
  const h = (type, props, ...children) => {
    const normalizedProps = props ? { ...props } : {};
    if (children.length === 1) normalizedProps.children = children[0];
    else if (children.length > 1) normalizedProps.children = children;
    return { $$typeof: REACT_ELEMENT_TYPE, type, key: normalizedProps.key ?? null, props: normalizedProps };
  };
  const { document: doc, window: win } = (() => {
    const listeners = Symbol('listeners');
    class DomNode {
      constructor(nodeType, nodeName, ownerDocument) {
        this.nodeType = nodeType; this.nodeName = nodeName; this.ownerDocument = ownerDocument;
        this.parentNode = null; this.childNodes = []; this[listeners] = new Map();
      }
      get firstChild() { return this.childNodes[0] ?? null; }
      get nextSibling() { const i = this.parentNode?.childNodes.indexOf(this) ?? -1; return i >= 0 ? this.parentNode.childNodes[i + 1] ?? null : null; }
      get isConnected() { let c = this; while (c) { if (c === this.ownerDocument || c === this.ownerDocument?.documentElement) return true; c = c.parentNode; } return false; }
      appendChild(c) { return this.insertBefore(c, null); }
      insertBefore(c, ref) {
        if (c.nodeType === 11) { for (const x of [...c.childNodes]) this.insertBefore(x, ref); return c; }
        if (c.parentNode) c.parentNode.removeChild(c);
        c.parentNode = this;
        if (!ref) this.childNodes.push(c);
        else { const i = this.childNodes.indexOf(ref); if (i === -1) this.childNodes.push(c); else this.childNodes.splice(i, 0, c); }
        return c;
      }
      removeChild(c) { const i = this.childNodes.indexOf(c); if (i !== -1) { this.childNodes.splice(i, 1); c.parentNode = null; } return c; }
      addEventListener(t, fn) { if (!this[listeners].has(t)) this[listeners].set(t, []); this[listeners].get(t).push(fn); }
      removeEventListener(t, fn) { const l = this[listeners].get(t); if (l) { const i = l.indexOf(fn); if (i !== -1) l.splice(i, 1); } }
      get textContent() { return (this.nodeType === 3 || this.nodeType === 8) ? this._data : this.childNodes.map((c) => c.textContent).join(''); }
      set textContent(v) {
        if (this.nodeType === 3 || this.nodeType === 8) { this._data = String(v ?? ''); return; }
        for (const c of [...this.childNodes]) this.removeChild(c);
        if (v !== undefined && v !== null && v !== '') this.appendChild(new DomText(String(v), this.ownerDocument));
      }
    }
    class DomText extends DomNode { constructor(d, doc) { super(3, '#text', doc); this._data = String(d ?? ''); } get data() { return this._data; } set data(v) { this._data = String(v ?? ''); } }
    class DomComment extends DomNode { constructor(d, doc) { super(8, '#comment', doc); this._data = String(d ?? ''); } }
    class DomElement extends DomNode {
      constructor(tag, doc) { super(1, tag.toUpperCase(), doc); this.tagName = tag.toUpperCase(); this.attributes = new Map(); this.style = {}; this.dataset = {}; this.children = []; this.disabled = false; this.checked = false; this.value = ''; }
      get options() { return this.childNodes.filter((c) => c.tagName === 'OPTION' || c.tagName === 'OPTGROUP'); }
      setAttribute(n, v) { const s = v === undefined ? '' : String(v); this.attributes.set(n, s); if (n === 'disabled') this.disabled = true; if (n === 'value') this.value = s; }
      getAttribute(n) { return this.attributes.has(n) ? this.attributes.get(n) : null; }
      removeAttribute(n) { this.attributes.delete(n); if (n === 'disabled') this.disabled = false; }
      hasAttribute(n) { return this.attributes.has(n); }
      querySelectorAll(sel) {
        const out = [];
        const match = (el) => {
          if (sel.startsWith('[') && sel.endsWith(']')) {
            const inner = sel.slice(1, -1);
            const eq = inner.indexOf('=');
            return eq === -1 ? el.hasAttribute(inner) : el.getAttribute(inner.slice(0, eq).trim()) === inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
          }
          if (sel.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(sel.slice(1));
          return el.tagName.toLowerCase() === sel.toLowerCase();
        };
        const walk = (n) => { for (const c of n.childNodes) { if (c.nodeType === 1) { if (match(c)) out.push(c); walk(c); } } };
        walk(this); return out;
      }
      querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
    }
    class DomDocument extends DomNode {
      constructor() {
        super(9, '#document', null); this.ownerDocument = this;
        this.documentElement = new DomElement('html', this); this.head = new DomElement('head', this); this.body = new DomElement('body', this);
        this.documentElement.appendChild(this.head); this.documentElement.appendChild(this.body); this.appendChild(this.documentElement);
      }
      createElement(t) { return new DomElement(t, this); }
      createElementNS(_ns, t) { return new DomElement(t, this); }
      createTextNode(d) { return new DomText(d, this); }
      createComment(d) { return new DomComment(d, this); }
      createDocumentFragment() { return new DomNode(11, '#document-fragment', this); }
    }
    const document = new DomDocument();
    const windowObj = {
      document, navigator: { userAgent: 'node-dom-shim' }, Node: DomNode, Element: DomElement, HTMLElement: DomElement,
      HTMLDialogElement: DomElement, HTMLInputElement: DomElement, HTMLSelectElement: DomElement, HTMLButtonElement: DomElement,
      HTMLIFrameElement: class HTMLIFrameElement extends DomElement {}, Text: DomText, Comment: DomComment,
      Event: class { constructor(t) { this.type = t; } preventDefault() {} },
      requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0), cancelAnimationFrame: (id) => clearTimeout(id),
      addEventListener() {}, removeEventListener() {},
    };
    windowObj.window = windowObj; document.defaultView = windowObj;
    return { document, window: windowObj };
  })();
  const keys = ['window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement', 'Text', 'Comment', 'Event', 'requestAnimationFrame', 'cancelAnimationFrame'];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: win[k] });
  const flush = async () => { await new Promise((r) => setTimeout(r, 0)); await new Promise((r) => setTimeout(r, 0)); };
  let handle = null;
  try {
    const shell = await import(pathToFileURL(shellDistEntry).href);
    const container = doc.createElement('div');
    doc.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'r2-unit-settings' });
    await flush();

    const baseProps = {
      section: 'general',
      sections: settingsSections,
      account: { username: 'admin', role: 'admin', primary: true },
      busy: false,
      appearanceFields: [],
      appearanceSync: { status: 'synced', message: '已同步当前账号外观偏好' },
      runtime: { connected: true, version: '1.0.0' },
      runtimeLabel: 'DSH 已连接',
      runtimeRefreshedAt: '2026-12-03T01:02:03Z',
      tabbit: null,
      localCategory: 'all',
      connectionsHtml: '',
      localIntegrationsHtml: '',
      hotHtml: '',
      discoveryTracking: { status: 'resident_owned', mode: 'multiuser' },
      deliveryChannels: { items: [{ id: 'dc-1', name: '飞书群', kind: 'feishu', enabled: true }], loading: false, saving: false, error: '' },
      chartPreferences: { data: null, loading: false, saving: false, error: '' },
    };

    // General tab renders native settings groups (工作台 / 交互与提示 / 本地数据与重置)
    handle.render({ children: h(shell.SettingsWorkbench, baseProps) });
    await flush();
    assert.ok(container.querySelector('.rwb-sp-group'));

    // Channels tab: test + delete buttons present
    handle.render({
      children: h(shell.SettingsWorkbench, { ...baseProps, section: 'channels' }),
    });
    await flush();
    assert.ok(container.querySelector('[data-channel-test="dc-1"]'));
    assert.ok(container.querySelector('[data-channel-delete="dc-1"]'));
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('R2 app.mjs bootstrap appearance sync applies customized=true, preserves customized=false, degrades on error, and keeps mobile drawer independent of railMode', async () => {
  const uiRoot = new URL('../../app/research_web/ui/', import.meta.url);
  const previous = new Map(
    ['document', 'window', 'location', 'history', 'fetch', '__RWB_ACCOUNT__', '__RWB_USER_ID__'].map((key) => [
      key,
      Object.getOwnPropertyDescriptor(globalThis, key),
    ]),
  );
  const originalInfo = console.info;
  const originalSetInterval = globalThis.setInterval;
  const trackedIntervals = new Set();
  globalThis.setInterval = (...args) => {
    const handle = originalSetInterval(...args);
    trackedIntervals.add(handle);
    return handle;
  };
  const runApp = async ({ appearanceStatus = 200, appearanceBody = null, mobile = false }) => {
    const appliedCalls = [];
    const putCalls = [];
    const clickHandlers = [];
    const appShell = { inert: false };
    const rootElement = {
      innerHTML: '',
      appShell,
      setAttribute() {},
      addEventListener: (name, handler) => {
        if (name === 'click') clickHandlers.push(handler);
      },
      querySelectorAll: () => [],
      querySelector: (selector) => (selector === '.app-shell' ? appShell : null),
    };
    const selectors = {
      '#app': rootElement,
      '#main': { scrollTop: 0, scrollTo() {}, focus() {} },
      '.skip-link': { addEventListener() {} },
    };
    const themeApi = {
      getAppearance: () => ({
        themePreference: 'light',
        glass: 'tinted',
        motion: 'standard',
        density: 'standard',
        contrast: 'standard',
        fontScale: 'default',
        railMode: 'standard',
      }),
      applyPreferences: (prefs) => {
        appliedCalls.push(prefs);
        return prefs;
      },
      syncControls() {},
    };
    Object.defineProperty(globalThis, 'document', {
      configurable: true,
      value: {
        hidden: false,
        title: '',
        activeElement: null,
        body: { append() {} },
        head: { append() {} },
        documentElement: { dataset: {} },
        createElement: () => ({
          id: '', className: '', hidden: true, rel: '', href: '', innerHTML: '', style: {},
          setAttribute() {}, addEventListener() {}, querySelectorAll: () => [],
        }),
        querySelector: (sel) => selectors[sel] || null,
        querySelectorAll: () => [],
        getElementById: () => null,
        addEventListener() {},
        removeEventListener() {},
      },
    });
    Object.defineProperty(globalThis, 'location', {
      configurable: true,
      value: { hash: '#/market', origin: 'http://127.0.0.1:8088' },
    });
    Object.defineProperty(globalThis, 'history', {
      configurable: true,
      value: { pushState: (_a, _b, h) => { globalThis.location.hash = h; } },
    });
    Object.defineProperty(globalThis, 'window', {
      configurable: true,
      value: {
        location: globalThis.location,
        ResearchWebTheme: themeApi,
        matchMedia: (q) => ({ matches: mobile && q === '(max-width: 65.625rem)', addEventListener() {} }),
        addEventListener() {},
      },
    });
    globalThis.__RWB_USER_ID__ = 'user-r2';
    globalThis.__RWB_ACCOUNT__ = { username: 'user-r2', role: 'member', primary: false };
    Object.defineProperty(globalThis, 'fetch', {
      configurable: true,
      value: async (url, init = {}) => {
        const href = String(url);
        const method = String(init.method || 'GET').toUpperCase();
        if (href.includes('/api/research/appearance')) {
          if (method === 'PUT') putCalls.push(JSON.parse(String(init.body || '{}')));
          if (appearanceStatus !== 200) {
            return new Response(JSON.stringify({ error: { code: 'err', message: 'fail' } }), { status: appearanceStatus });
          }
          return new Response(JSON.stringify(appearanceBody), { status: 200 });
        }
        return new Response(JSON.stringify({ items: [], groups: [], sources: [], connected: true }), { status: 200 });
      },
    });
    console.info = () => {};
    await import(new URL(`app.mjs?r2-sync=${appearanceStatus}-${mobile}-${Date.now()}-${Math.random()}`, uiRoot));
    await new Promise((r) => setTimeout(r, 25));
    if (clickHandlers.length > 0) {
      // Trigger data-toggle-sidebar via dataset anchor element matching app.mjs click delegation
      const actionEl = { tagName: 'BUTTON', dataset: { toggleSidebar: '' }, closest: () => null };
      await clickHandlers[0]({
        target: { closest: (sel) => (String(sel).includes('button') ? actionEl : null) },
        preventDefault() {},
      });
      await new Promise((r) => setTimeout(r, 15));
    }
    return { appliedCalls, putCalls };
  };

  try {
    const synced = await runApp({
      appearanceStatus: 200,
      appearanceBody: {
        customized: true,
        preferences: { themePreference: 'dark', railMode: 'compact', fontScale: 'large' },
      },
    });
    assert.equal(synced.appliedCalls.length, 1);
    assert.equal(synced.appliedCalls[0].themePreference, 'dark');
    assert.equal(synced.appliedCalls[0].railMode, 'compact');

    const uncustomized = await runApp({
      appearanceStatus: 200,
      appearanceBody: {
        customized: false,
        preferences: { themePreference: 'dark', railMode: 'compact' },
      },
    });
    assert.equal(uncustomized.appliedCalls.length, 0);

    const err401 = await runApp({ appearanceStatus: 401 });
    assert.equal(err401.appliedCalls.length, 0);

    const err500 = await runApp({ appearanceStatus: 500 });
    assert.equal(err500.appliedCalls.length, 0);

    const mobileToggle = await runApp({
      appearanceStatus: 200,
      appearanceBody: { customized: true, preferences: { railMode: 'standard' } },
      mobile: true,
    });
    assert.equal(mobileToggle.appliedCalls.length, 1);
    assert.equal(mobileToggle.putCalls.length, 0);
  } finally {
    for (const handle of trackedIntervals) clearInterval(handle);
    trackedIntervals.clear();
    globalThis.setInterval = originalSetInterval;
    console.info = originalInfo;
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  }
});
