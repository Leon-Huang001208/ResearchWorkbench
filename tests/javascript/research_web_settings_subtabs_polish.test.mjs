import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { createPluginWorkspace, renderPluginWorkspace } from '../../app/research_web/ui/plugins-workspace.mjs';
import { createAccountWorkspace, renderAccountProfile } from '../../app/research_web/ui/server/account-workspace.mjs';

const rootDir = path.resolve(new URL('../../', import.meta.url).pathname);
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');

test('M1: settings-panel.css converts all interactive primary CTAs to --action tokens and preserves indicator --accent', () => {
  const raw = readText('app/research_web/ui_frontend/src/styles/settings-panel.css');
  const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare px > 3px and zero bare hex literals
  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((value) => value > 3);
  assert.deepEqual(barePx, [], `Unexpected bare px > 3px: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `Unexpected bare hex literals: ${bareHex.join(', ')}`);

  // Primary CTA buttons in settings adopt the borderless mistless standard (transparent rest, --hover hover, --color-wash-strong active)
  for (const selectorPattern of [
    /\.rwb-sp-btn\.is-primary\s*\{[^}]*background:\s*transparent[^}]*color:\s*var\(--text\)/s,
    /\.rwb-sp-btn\.is-primary:hover:not\(:disabled\)\s*\{[^}]*background:\s*var\(--hover\)/s,
    /\.rwb-sp-btn\.is-primary:active:not\(:disabled\)\s*\{[^}]*background:\s*var\(--color-wash-strong\)/s,
    /\.connection-inline-drawer \.button\.primary[\s\S]*?background:\s*transparent[\s\S]*?color:\s*var\(--text\)/,
    /\[data-account-management-slot\] \.button\.primary\s*\{[^}]*background:\s*transparent[^}]*color:\s*var\(--text\)/s,
    /\[data-account-management-slot\] \.button\.primary:hover:not\(:disabled\)\s*\{[^}]*background:\s*var\(--hover\)/s,
    /\[data-account-management-slot\] \.button\.primary:active:not\(:disabled\)\s*\{[^}]*background:\s*var\(--color-wash-strong\)/s,
    /\.rwb-sp-plugins \.button\.primary\s*\{[^}]*background:\s*transparent[^}]*color:\s*var\(--text\)/s,
    /\.rwb-sp-plugins \.button\.primary:hover:not\(:disabled\)\s*\{[^}]*background:\s*var\(--hover\)/s,
    /\.rwb-sp-plugins \.button\.primary:active:not\(:disabled\)\s*\{[^}]*background:\s*var\(--color-wash-strong\)/s,
  ]) {
    assert.match(css, selectorPattern, `Missing borderless primary CTA rule matching ${selectorPattern}`);
  }

  // Ensure legacy --accent CTA fills are gone
  assert.doesNotMatch(css, /\.rwb-sp-btn\.is-primary\s*\{[^}]*var\(--accent\)/s);
  assert.doesNotMatch(css, /\[data-account-management-slot\] \.button\.primary\s*\{[^}]*var\(--accent\)/s);
  assert.doesNotMatch(css, /\.rwb-sp-plugins \.button\.primary\s*\{[^}]*var\(--accent\)/s);
  assert.doesNotMatch(css, /\.rwb-sp-plugin-empty-icon\b/);

  // Decorative & indicator fills keep --accent
  assert.match(css, /\.rwb-toggle input:checked \+ \.rwb-toggle-track\s*\{[^}]*background:\s*var\(--accent\)/s);
  assert.match(css, /\.rwb-sp-mode-composer-dot\s*\{[^}]*background:\s*var\(--accent\)/s);
  assert.match(css, /\.rwb-sp-ind-check\s*\{[^}]*color:\s*var\(--accent\)/s);
  assert.match(css, /\.rwb-sp-ops-range-btn\.is-active::after\s*\{[^}]*background:\s*var\(--accent\)/s);
  assert.match(css, /\.rwb-sp-prog-bar a\.rwb-sp-seg-btn\.is-active::after\s*\{[^}]*background:\s*var\(--accent\)/s);

  // @media (max-width: 42rem) responsive wrapping for narrow 390px viewports
  const narrowBlockIdx = css.indexOf('@media (max-width: 42rem)');
  assert.ok(narrowBlockIdx !== -1, 'settings-panel.css must define @media (max-width: 42rem)');
  const narrowBlock = css.slice(narrowBlockIdx);
  for (const cls of ['.account-user-row', '.rwb-sp-plugin-row', '.rwb-sp-ds-row', '.rwb-sp-inline-pair']) {
    assert.ok(narrowBlock.includes(cls), `@media (max-width: 42rem) must cover ${cls}`);
  }
  assert.ok(narrowBlock.includes('min-width: 0'), '@media (max-width: 42rem) must set min-width: 0');
  assert.ok(narrowBlock.includes('max-width: 100%'), '@media (max-width: 42rem) must set max-width: 100%');
});

test('M1: SettingsWorkbench.tsx exposes plannedAuth toggle, clear-search empty state, typed knowledgeNotice, item.error, and preserved hooks', () => {
  const settingsDir = path.join(rootDir, 'app/research_web/ui_frontend/src/settings');
  const settingsSubFiles = fs.existsSync(settingsDir)
    ? fs
        .readdirSync(settingsDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => readText(`app/research_web/ui_frontend/src/settings/${f}`))
    : [];
  const src = [readText('app/research_web/ui_frontend/src/SettingsWorkbench.tsx'), ...settingsSubFiles].join('\n');

  // DataSourcesSettingsTab planned toggle, clear search, and calm empty state
  assert.match(src, /data-toggle-planned-sources/);
  assert.match(src, /查看规划中数据源 \(\$\{plannedAuth\.length\}\)/);
  assert.match(src, /收起规划中数据源/);
  assert.match(src, /aria-label="清空数据源搜索"/);
  assert.match(src, /未找到匹配「\{q\}」的数据源/);
  assert.match(src, /清空搜索/);

  // KnowledgeAndStorageTab typed notice, item.error, and status filter pills
  assert.match(src, /type KnowledgeNoticeState = \{ tone: 'success' \| 'danger'; text: string \} \| null/);
  assert.doesNotMatch(src, /可检索 \{wkSync\?\.current_count \?\? 0\} · 等待处理 \{wkSync\?\.pending_count \?\? 0\} · 失败 \{wkSync\?\.error_count \?\? 0\}\s*\{knowledgeNotice/);
  assert.match(src, /data-knowledge-notice-tone/);
  assert.match(src, /item\.state === 'error' && item\.error/);
  assert.match(src, /rwb-sp-file-error/);
  assert.match(src, /wkItems\.length > 5/);
  assert.match(src, /data-wk-status-filter/);
  for (const label of ['全部', '可检索', '失败', '待处理']) {
    assert.ok(src.includes(label), `KnowledgeAndStorageTab must include filter label ${label}`);
  }

  // Preserved M4 / connection hooks
  for (const hook of [
    'data-model-profiles-root',
    'data-research-warehouse-root',
    'data-research-knowledge-root',
    'data-account-management-slot',
    'data-settings-delivery-channel-form',
    'data-chart-preferences-form',
    'rwb-appearance-change',
    'data-verify-source-auth',
    'data-connection-select',
    'data-connection-probe',
    'data-connection-config',
  ]) {
    assert.ok(src.includes(hook), `SettingsWorkbench.tsx must preserve ${hook}`);
  }
});

test('M1: plugins-workspace.mjs modernizes empty states, cleans raw <fieldset>/<hr>/<pre>, and adds outside-inventory search/tool filter', () => {
  const emptyHtml = renderPluginWorkspace({
    items: [],
    runtimeItems: [],
    selected: '',
    grants: new Set(),
    sessions: [],
    pending: [],
    busy: false,
    message: '',
    error: '',
    user: null,
    sourcePrefix: '/api/research/plugins',
  });
  assert.doesNotMatch(emptyHtml, /rwb-sp-plugin-empty-icon/);
  assert.match(emptyHtml, /rwb-sp-plugin-empty-state is-borderless/);
  assert.match(emptyHtml, /尚未导入扩展包/);

  const makePlugin = (idx) => ({
    digest: String(idx).repeat(64).slice(0, 64),
    name: `plugin-${idx}`,
    version: `1.0.${idx}`,
    enabled: idx === 1,
    review: { digest: String(idx).repeat(64).slice(0, 64) },
    permissions: ['skills:read'],
    components: [
      {
        kind: 'mcp',
        key: `mcp-${idx}`,
        support: 'supported',
        ready: false,
        reason: 'native_preview_confirmation_required',
        selection: { server_version: '1.0.0', remote_index: 0 },
      },
    ],
    file_inventory: [],
  });

  // 4 items triggers filter outside [data-plugin-section="inventory"]
  const populated = renderPluginWorkspace({
    items: [1, 2, 3, 4].map(makePlugin),
    runtimeItems: [],
    selected: '1'.repeat(64),
    grants: new Set(),
    sessions: [{ id: 's1', title: 'Session 1' }],
    pending: [],
    busy: false,
    message: '',
    error: '',
    user: { id: 'u1', role: 'admin' },
    sourcePrefix: '/api/server/plugins/shared',
    mcpSnapshot: {
      fingerprint: { sha: 'abc' },
      capabilities: {
        tools: [
          { name: 'alpha_tool', description: 'Alpha query', schema_sha256: 's1', risk_tier: 'read_only' },
          { name: 'beta_tool', description: 'Beta write', schema_sha256: 's2', risk_tier: 'private_data' },
        ],
      },
    },
  });
  assert.doesNotMatch(populated, /rwb-sp-plugin-empty-icon/);
  assert.doesNotMatch(populated, /<fieldset\b[^>]*>(?:(?!<\/fieldset>).)*?本版本请求的权限/s);
  assert.match(populated, /<section class="rwb-sp-plugin-section rwb-sp-plugin-grants" aria-label="本版本请求的权限">/);
  assert.doesNotMatch(populated, /<hr\b/i);
  assert.match(populated, /<details class="rwb-sp-plugin-inspect"><summary>查看安装指纹与 schema<\/summary><pre class="rwb-sp-plugin-pre">/);
  assert.match(populated, /data-plugin-filter/);

  // Filter bar sits outside [data-plugin-section="inventory"]
  const filterIdx = populated.indexOf('data-plugin-section="filter"');
  const invIdx = populated.indexOf('data-plugin-section="inventory"');
  assert.ok(filterIdx !== -1 && filterIdx < invIdx, 'Filter bar must appear before and outside [data-plugin-section="inventory"]');

  // Zero-match filter state shows clear-filter button without hiding filter bar
  const zeroMatch = renderPluginWorkspace({
    items: [1, 2, 3, 4].map(makePlugin),
    runtimeItems: [],
    selected: '1'.repeat(64),
    grants: new Set(),
    sessions: [],
    pending: [],
    busy: false,
    message: '',
    error: '',
    user: null,
    sourcePrefix: '/api/research/plugins',
    pluginQuery: 'nonexistent-xyz',
  });
  assert.match(zeroMatch, /未找到匹配「nonexistent-xyz」的插件或工具/);
  assert.match(zeroMatch, /data-plugin-action="clear-filter"/);

  // Tool filtering narrows tool cards when query matches a tool inside selected plugin
  const toolMatch = renderPluginWorkspace({
    items: [1, 2, 3, 4].map(makePlugin),
    runtimeItems: [],
    selected: '1'.repeat(64),
    grants: new Set(),
    sessions: [],
    pending: [],
    busy: false,
    message: '',
    error: '',
    user: null,
    sourcePrefix: '/api/research/plugins',
    pluginQuery: 'beta_tool',
    mcpSnapshot: {
      fingerprint: { sha: 'abc' },
      capabilities: {
        tools: [
          { name: 'alpha_tool', description: 'Alpha query', schema_sha256: 's1', risk_tier: 'read_only' },
          { name: 'beta_tool', description: 'Beta write', schema_sha256: 's2', risk_tier: 'private_data' },
        ],
      },
    },
  });
  assert.ok(toolMatch.includes('beta_tool'));
  assert.ok(!toolMatch.includes('alpha_tool'));
});

test('M1: createPluginWorkspace patches inventory on input without dropping filter focus and resets on clear-filter', async () => {
  const handlers = new Map();
  const filterInput = {
    value: 'plugin-2',
    disabled: false,
    focused: false,
    matches: (sel) => sel === '[data-plugin-filter]',
    focus() { this.focused = true; },
  };
  const clearBtn = { hidden: true };
  const filterSection = {
    querySelector: (sel) => (sel === '[data-plugin-filter]' ? filterInput : sel === '[data-plugin-action="clear-filter"]' ? clearBtn : null),
    remove() {},
  };
  const invSection = { innerHTML: '', parentNode: { insertBefore() {} } };
  const statusSection = { innerHTML: '' };
  const rootSection = {
    setAttribute() {},
    querySelector: (sel) =>
      sel === '[data-plugin-section="inventory"]'
        ? invSection
        : sel === '[data-plugin-section="status"]'
          ? statusSection
          : sel === '[data-plugin-section="filter"]'
            ? filterSection
            : sel === '[data-plugin-filter]'
              ? filterInput
              : null,
    querySelectorAll: () => [],
  };
  const panel = {
    isConnected: true,
    innerHTML: '',
    firstElementChild: rootSection,
    hasAttribute: (attr) => attr === 'data-plugin-workspace',
    contains: () => true,
    querySelector: (sel) => (sel === '[data-plugin-section="inventory"]' ? invSection : sel === '[data-plugin-filter]' ? filterInput : null),
    querySelectorAll: () => [],
  };
  const root = {
    querySelector: () => panel,
    addEventListener: (kind, handler) => handlers.set(kind, handler),
  };

  const prevDoc = Object.getOwnPropertyDescriptor(globalThis, 'document');
  Object.defineProperty(globalThis, 'document', {
    configurable: true,
    value: {
      activeElement: filterInput,
      createElement: () => {
        const tpl = { _html: '', content: {} };
        Object.defineProperty(tpl, 'innerHTML', {
          set(html) {
            this._html = html;
            const filterVisible = !html.includes('data-plugin-action="clear-filter" aria-label="清空插件搜索" hidden');
            const invMatch = html.match(/<div class="rwb-sp-group" data-plugin-section="inventory">([\s\S]*?)<\/div>\s*(?:<div class="rwb-sp-group" data-plugin-section="pending">|<\/section>)/);
            tpl.content.firstElementChild = {
              querySelector: (sel) => {
                if (sel === '[data-plugin-section="inventory"]') return { innerHTML: invMatch ? invMatch[1] : html };
                if (sel === '[data-plugin-section="status"]') return { innerHTML: '' };
                if (sel === '[data-plugin-section="filter"]') return { querySelector: () => ({ hidden: !filterVisible }) };
                return null;
              },
            };
          },
        });
        return tpl;
      },
    },
  });

  try {
    const items = [1, 2, 3, 4].map((i) => ({
      digest: String(i).repeat(64).slice(0, 64),
      name: `plugin-${i}`,
      version: '1.0.0',
      enabled: false,
      review: null,
      permissions: [],
      components: [],
      file_inventory: [],
    }));
    const fetcher = async (path) => ({
      ok: true,
      json: async () => (path === '/api/research/plugins' ? { items } : { items: [] }),
    });
    const ws = createPluginWorkspace({ root, fetcher });
    ws.sync();
    for (let i = 0; i < 50 && ws.state.busy; i++) await new Promise((r) => setImmediate(r));

    // Trigger input event -> patchOnly updates inventory without replacing panel.innerHTML
    const initialPanelHtml = panel.innerHTML;
    handlers.get('input')({ target: filterInput, stopImmediatePropagation() {} });
    assert.equal(ws.state.pluginQuery, 'plugin-2');
    assert.equal(panel.innerHTML, initialPanelHtml, 'patchOnly must not blow away panel.innerHTML');
    assert.ok(invSection.innerHTML.includes('plugin-2'));
    assert.ok(!invSection.innerHTML.includes('plugin-1'));
    assert.equal(clearBtn.hidden, false);

    // Click clear-filter -> resets pluginQuery, syncs filterInput.value, and restores focus
    handlers.get('click')({
      target: { closest: () => ({ dataset: { pluginAction: 'clear-filter' } }) },
      stopImmediatePropagation() {},
    });
    assert.equal(ws.state.pluginQuery, '');
    assert.equal(filterInput.value, '');
    assert.equal(filterInput.focused, true);
    assert.ok(invSection.innerHTML.includes('plugin-1'));
  } finally {
    if (prevDoc) Object.defineProperty(globalThis, 'document', prevDoc);
    else delete globalThis.document;
  }
});

test('M1: server/account-workspace.mjs replaces .settings-card with .rwb-sp-group/.rwb-sp-card and supports outside-list search & role filter', async () => {
  const profileHtml = renderAccountProfile({ username: 'alice', role: 'admin' });
  assert.doesNotMatch(profileHtml, /settings-card/);
  assert.match(profileHtml, /rwb-sp-group/);
  assert.match(profileHtml, /rwb-sp-card/);

  const handlers = new Map();
  let createdPanel = null;
  const slot = {
    panel: null,
    contains: (p) => slot.panel === p,
    replaceChildren: (p) => { slot.panel = p; },
  };
  const root = {
    querySelector: (s) => (s === '[data-account-management-slot]' ? slot : null),
    addEventListener: (name, fn) => handlers.set(name, fn),
  };

  const makeDomMock = () => {
    const statusEl = { textContent: '', setAttribute() {} };
    const listEl = { innerHTML: '' };
    const filterBar = { hidden: true };
    const searchInput = {
      value: '',
      readOnly: false,
      focused: false,
      matches: (s) => s === '[data-user-search]',
      focus() { this.focused = true; },
    };
    const clearBtn = { hidden: true };
    const roleBtns = ['all', 'admin', 'user'].map((role) => ({
      dataset: { userRoleFilter: role },
      disabled: false,
      active: role === 'all',
      ariaSelected: String(role === 'all'),
      classList: {
        toggle(cls, val) {
          if (cls === 'is-active') this.active = val;
        },
      },
      setAttribute(name, val) {
        if (name === 'aria-selected') this.ariaSelected = val;
      },
      _owner: null,
    }));
    for (const b of roleBtns) {
      b.classList.toggle = (cls, val) => {
        if (cls === 'is-active') b.active = val;
      };
    }
    const panel = {
      _html: '',
      statusEl,
      listEl,
      filterBar,
      searchInput,
      clearBtn,
      roleBtns,
      set innerHTML(val) { this._html = val; },
      get innerHTML() { return this._html; },
      querySelector(sel) {
        if (sel === '[data-user-message]') return statusEl;
        if (sel === '[data-user-list]') return listEl;
        if (sel === '[data-user-filter-bar]') return filterBar;
        if (sel === '[data-user-search]') return searchInput;
        if (sel === '[data-user-search-clear]') return clearBtn;
        return null;
      },
      querySelectorAll(sel) {
        if (sel === '[data-user-role-filter]') return roleBtns;
        if (sel === 'button') return [...roleBtns, clearBtn];
        if (sel === 'input') return [searchInput];
        return [];
      },
      replaceChildren() {},
      contains: () => true,
    };
    return panel;
  };

  const documentMock = {
    createElement() {
      createdPanel = makeDomMock();
      return createdPanel;
    },
    addEventListener() {},
    activeElement: null,
    body: {},
  };
  const windowMock = {
    location: { hash: '#/settings/users', assign() {} },
    addEventListener() {},
  };
  let serverUsers = [
    { id: 'u1', username: 'alice', role: 'admin', enabled: true },
    { id: 'u2', username: 'bob', role: 'user', enabled: true },
    { id: 'u3', username: 'charlie', role: 'user', enabled: false },
  ];
  const controller = createAccountWorkspace({
    root,
    user: { id: 'u1', role: 'admin' },
    document: documentMock,
    window: windowMock,
    fetcher: async () => ({
      ok: true,
      status: 200,
      json: async () => ({ items: serverUsers, primary_user_id: 'u1' }),
    }),
  });

  controller.sync();
  for (let i = 0; i < 20 && createdPanel.listEl.innerHTML === ''; i++) {
    await new Promise((r) => setImmediate(r));
  }

  // Management chrome replaces .settings-card with .rwb-sp-group / .rwb-sp-card
  assert.doesNotMatch(createdPanel.innerHTML, /settings-card/);
  assert.match(createdPanel.innerHTML, /account-management rwb-sp-group/);
  assert.match(createdPanel.innerHTML, /data-user-filter-bar/);
  assert.ok(
    createdPanel.innerHTML.indexOf('data-user-filter-bar') < createdPanel.innerHTML.indexOf('data-user-list'),
    'Filter bar must live outside and before [data-user-list]',
  );
  assert.equal(createdPanel.filterBar.hidden, false);
  assert.ok(createdPanel.listEl.innerHTML.includes('alice'));
  assert.ok(createdPanel.listEl.innerHTML.includes('bob'));
  assert.ok(createdPanel.listEl.innerHTML.includes('charlie'));

  // Search filter narrows list
  createdPanel.searchInput.value = 'bob';
  handlers.get('input')({ target: createdPanel.searchInput });
  assert.ok(createdPanel.listEl.innerHTML.includes('bob'));
  assert.ok(!createdPanel.listEl.innerHTML.includes('alice'));
  assert.equal(createdPanel.clearBtn.hidden, false);

  // Zero filter matches keeps distinct empty state with clear button (NOT '暂无用户。')
  createdPanel.searchInput.value = 'missing-user';
  handlers.get('input')({ target: createdPanel.searchInput });
  assert.match(createdPanel.listEl.innerHTML, /没有匹配当前筛选条件的用户/);
  assert.match(createdPanel.listEl.innerHTML, /data-user-clear-filter/);
  assert.doesNotMatch(createdPanel.listEl.innerHTML, /暂无用户/);

  // Clear filter restores all users
  handlers.get('click')({
    target: {
      closest: (s) => (s === '[data-user-clear-filter]' ? {} : null),
    },
  });
  assert.equal(createdPanel.searchInput.value, '');
  assert.ok(createdPanel.listEl.innerHTML.includes('alice'));

  // Role filter narrows to admin only
  handlers.get('click')({
    target: {
      closest: (s) => (s === '[data-user-role-filter]' ? createdPanel.roleBtns[1] : null),
    },
  });
  assert.ok(createdPanel.listEl.innerHTML.includes('alice'));
  assert.ok(!createdPanel.listEl.innerHTML.includes('bob'));
  assert.equal(createdPanel.roleBtns[1].active, true);
  assert.equal(createdPanel.roleBtns[1].ariaSelected, 'true');

  // True empty server list preserves '暂无用户。'
  serverUsers = [];
  handlers.get('click')({
    target: {
      closest: (s) => (s === '[data-user-reload]' ? {} : null),
    },
  });
  for (let i = 0; i < 20 && !createdPanel.listEl.innerHTML.includes('暂无用户'); i++) {
    await new Promise((r) => setImmediate(r));
  }
  assert.match(createdPanel.listEl.innerHTML, /暂无用户/);
});

function createSettingsDomShim() {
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
    addEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const key = `${type}:${cap ? 'cap' : 'bub'}`;
      if (!this[listeners].has(key)) this[listeners].set(key, []);
      this[listeners].get(key).push(fn);
    }
    removeEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const list = this[listeners].get(`${type}:${cap ? 'cap' : 'bub'}`);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i !== -1) list.splice(i, 1);
    }
    dispatchEvent(ev) {
      ev.target = ev.target || this;
      const pathNodes = [];
      let curr = this;
      while (curr) { pathNodes.push(curr); curr = curr.parentNode; }
      for (let i = pathNodes.length - 1; i >= 0; i--) {
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:cap`) || [])]) fn.call(pathNodes[i], ev);
        if (ev.cancelBubble) return true;
      }
      for (let i = 0; i < pathNodes.length; i++) {
        if (i > 0 && !ev.bubbles) break;
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:bub`) || [])]) fn.call(pathNodes[i], ev);
        if (ev.cancelBubble) break;
      }
      return true;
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
      this._value = '';
    }
    get type() { return this.getAttribute('type') || ''; }
    set type(v) { this.setAttribute('type', v); }
    get value() { return this._value; }
    set value(v) { this._value = String(v ?? ''); }
    focus() {}
    setAttribute(name, val) {
      const str = val === undefined ? '' : String(val);
      this.attributes.set(name, str);
      if (name === 'disabled') this.disabled = true;
      if (name === 'value') this._value = str;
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
  const documentObj = new DomDocument();
  const windowObj = {
    document: documentObj,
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
    Event: class { constructor(t, opts = {}) { this.type = t; this.bubbles = Boolean(opts.bubbles); this.cancelable = Boolean(opts.cancelable); } preventDefault() {} stopPropagation() { this.cancelBubble = true; } },
    MouseEvent: class { constructor(t, opts = {}) { this.type = t; this.bubbles = Boolean(opts.bubbles); this.cancelable = Boolean(opts.cancelable); } preventDefault() {} stopPropagation() { this.cancelBubble = true; } },
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    addEventListener() {},
    removeEventListener() {},
  };
  windowObj.window = windowObj;
  documentObj.defaultView = windowObj;
  return { documentObj, windowObj };
}

test('M1: SettingsWorkbench built bundle renders DataSources planned toggle, search clear, Knowledge notices, item.error, and status filters', async (t) => {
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

  const { documentObj, windowObj } = createSettingsDomShim();
  const keys = [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'MouseEvent', 'requestAnimationFrame', 'cancelAnimationFrame',
    'fetch',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    if (k !== 'fetch') {
      Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
    }
  }
  const knowledgePayload = {
    enabled: true,
    configured: true,
    connectivity: 'healthy',
    sync: {
      configured: true,
      enabled: true,
      current_count: 3,
      pending_count: 2,
      error_count: 1,
      items: [
        { path: 'a.pdf', state: 'current' },
        { path: 'b.pdf', state: 'current' },
        { path: 'c.pdf', state: 'current' },
        { path: 'd.pdf', state: 'pending' },
        { path: 'e.pdf', state: 'pending' },
        { path: 'broken.pdf', state: 'error', error: 'PDF 解析超时' },
      ],
    },
  };
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    writable: true,
    value: async (url) => {
      const href = String(url);
      if (href.includes('/api/research/knowledge/sync/scan')) {
        return { ok: true, json: async () => knowledgePayload };
      }
      if (href.includes('/api/research/knowledge')) {
        return { ok: true, json: async () => knowledgePayload };
      }
      if (href.includes('/api/research/data/warehouse')) {
        return { ok: true, json: async () => ({ configured: false, enabled: false }) };
      }
      return { ok: true, json: async () => ({}) };
    },
  });

  const flush = async () => {
    for (let i = 0; i < 4; i++) await new Promise((r) => setTimeout(r, 0));
  };
  let handle = null;
  try {
    const shell = await import(pathToFileURL(shellDistEntry).href);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'm1-data-knowledge-parity' });
    await flush();

    const baseProps = {
      section: 'data',
      sections: [
        { id: 'data', label: '数据源', description: '', refreshable: true },
        { id: 'knowledge', label: '知识库', description: '', refreshable: false },
      ],
      account: null,
      busy: false,
      appearanceFields: [],
      runtime: null,
      runtimeLabel: 'DSH',
      runtimeError: '',
      runtimeErrorCode: '',
      runtimeErrorStatus: null,
      tabbit: null,
      localCategory: 'all',
      connections: {
        sources: [
          { id: 'wind', name: 'Wind', auth_type: 'local', configured: false, integration_completed: true },
          { id: 'future_feed', name: 'Future Feed', auth_type: 'api_key', configured: false, integration_completed: false, bucket: 'not_delivered' },
          { id: 'akshare', name: 'AKShare', auth_type: 'none', configured: false },
          { id: 'ext_wgc', name: 'WGC Gold', auth_type: 'none', configured: false },
        ],
      },
      connectionsHtml: '',
      localIntegrationsHtml: '',
      hotHtml: '',
      discoveryTracking: { status: 'standalone', mode: 'standalone' },
      deliveryChannels: { items: [], loading: false, saving: false, error: '' },
      chartPreferences: { data: null, loading: false, saving: false, error: '' },
    };

    // 1. DataSourcesSettingsTab: planned toggle, clear button, and zero-match empty state
    handle.render({ children: h(shell.SettingsWorkbench, baseProps) });
    await flush();

    const plannedToggle = container.querySelector('[data-toggle-planned-sources]');
    assert.ok(plannedToggle, 'DataSourcesSettingsTab must render planned toggle');
    assert.match(plannedToggle.textContent, /查看规划中数据源 \(1\)/);
    assert.equal(container.querySelector('[data-connection-select="future_feed"]'), null);

    plannedToggle.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.match(container.querySelector('[data-toggle-planned-sources]').textContent, /收起规划中数据源/);
    const plannedRow = container.querySelector('[data-connection-select="future_feed"]');
    assert.ok(plannedRow, 'Planned source row must render when toggled open');
    assert.match(plannedRow.textContent, /计划接入/);

    const searchInput = container.querySelector('input[aria-label="搜索数据源"]');
    const rpKey = Object.keys(searchInput).find((k) => k.startsWith('__reactProps'));
    searchInput[rpKey].onChange({ target: { value: 'nonexistent-source' } });
    await flush();

    const clearBtn = container.querySelector('button[aria-label="清空数据源搜索"]');
    assert.ok(clearBtn, 'Clear search button must render when q !== ""');
    const emptyState = container.querySelector('[data-ds-empty-state]');
    assert.ok(emptyState, 'Zero-match search must render calm borderless empty state');
    assert.match(emptyState.textContent, /未找到匹配「nonexistent-source」的数据源/);
    assert.doesNotMatch(container.textContent, /暂无已配置的凭据数据源/);

    clearBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.equal(container.querySelector('[data-ds-empty-state]'), null);

    // 2. KnowledgeAndStorageTab: success notice tone, item.error, and status filter pills
    handle.render({ children: h(shell.SettingsWorkbench, { ...baseProps, section: 'knowledge' }) });
    await flush();

    const scanBtn = container.querySelectorAll('button').find((btn) => btn.textContent.includes('扫描一次'));
    assert.ok(scanBtn, 'Scan button must render');
    scanBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const noticeRow = container.querySelector('[data-knowledge-notice-tone="success"]');
    assert.ok(noticeRow, 'Successful scan notice must render with success tone');
    assert.ok(!(noticeRow.getAttribute('class') || '').includes('is-danger'));
    assert.match(noticeRow.textContent, /已完成一次目录扫描/);

    const filesTrigger = container.querySelectorAll('button').find((btn) => btn.textContent.includes('资料入库状态'));
    assert.ok(filesTrigger);
    assert.doesNotMatch(filesTrigger.textContent, /已完成一次目录扫描/);

    filesTrigger.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    assert.match(container.textContent, /PDF 解析超时/, 'Failed file error sub-line must render');
    const errorFilterBtn = container.querySelector('[data-wk-status-filter="error"]');
    assert.ok(errorFilterBtn, 'Status filter pills must render when wkItems.length > 5');
    errorFilterBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const visibleFiles = container.querySelectorAll('.rwb-sp-file-row');
    assert.equal(visibleFiles.length, 1);
    assert.match(visibleFiles[0].textContent, /broken\.pdf/);
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('M1 regression: plugins-workspace actions target the currently displayed filtered plugin rather than hidden stale selection', async () => {
  const handlers = new Map();
  const requests = [];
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
  const panel = {
    isConnected: true,
    innerHTML: '',
    hasAttribute: (a) => a === 'data-plugin-workspace',
    contains: () => true,
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  const root = {
    querySelector: () => panel,
    addEventListener: (k, h) => handlers.set(k, h),
  };
  const ws = createPluginWorkspace({
    root,
    fetcher: async (p, opts = {}) => {
      requests.push({ path: p, method: opts.method || 'GET' });
      if (p === '/api/research/plugins') return { ok: true, json: async () => ({ items }) };
      return { ok: true, json: async () => ({ items: [] }) };
    },
  });
  ws.sync();
  for (let i = 0; i < 50 && ws.state.busy; i++) await new Promise((r) => setImmediate(r));
  assert.equal(ws.state.selected, items[0].digest);

  handlers.get('input')({
    target: { value: 'plugin-2', matches: (s) => s === '[data-plugin-filter]' },
    stopImmediatePropagation() {},
  });
  assert.ok(panel.innerHTML.includes('<h3>plugin-2'), 'filtered detail pane displays plugin-2');

  handlers.get('click')({
    target: { closest: () => ({ dataset: { pluginAction: 'uninstall' } }) },
    stopImmediatePropagation() {},
  });
  for (let i = 0; i < 50 && ws.state.busy; i++) await new Promise((r) => setImmediate(r));

  const deleteReq = requests.find((r) => r.method === 'DELETE');
  assert.ok(
    deleteReq?.path?.includes(items[1].digest),
    `Expected DELETE to target displayed plugin-2 (${items[1].digest}), got ${deleteReq?.path}`,
  );
});

test('M1 regression: renderPluginWorkspace handles omitted grants/pending fields and escapes file.bytes XSS', () => {
  const html = renderPluginWorkspace({
    items: [
      {
        digest: 'a'.repeat(64),
        name: 'partial-plugin',
        version: '1.0.0',
        permissions: ['skills:read'],
        components: [],
        file_inventory: [{ path: 'a.txt', bytes: '<img src=x onerror=alert(9)>', sha256: 'abc' }],
      },
    ],
    selected: 'a'.repeat(64),
    user: { id: 'u1', role: 'admin' },
  });
  assert.ok(html.includes('partial-plugin'));
  assert.ok(!html.includes('<img src=x'), 'file.bytes must be HTML-escaped');
});

test('M1 regression: DataSourcesSettingsTab does not show empty grid when active publicCategory has zero hits for search query', async (t) => {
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
    addEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const key = `${type}:${cap ? 'cap' : 'bub'}`;
      if (!this[listeners].has(key)) this[listeners].set(key, []);
      this[listeners].get(key).push(fn);
    }
    removeEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const list = this[listeners].get(`${type}:${cap ? 'cap' : 'bub'}`);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i !== -1) list.splice(i, 1);
    }
    dispatchEvent(ev) {
      ev.target = ev.target || this;
      const pathNodes = [];
      let curr = this;
      while (curr) { pathNodes.push(curr); curr = curr.parentNode; }
      for (let i = pathNodes.length - 1; i >= 0; i--) {
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:cap`) || [])]) fn.call(pathNodes[i], ev);
        if (ev.cancelBubble) return true;
      }
      for (let i = 0; i < pathNodes.length; i++) {
        if (i > 0 && !ev.bubbles) break;
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:bub`) || [])]) fn.call(pathNodes[i], ev);
        if (ev.cancelBubble) break;
      }
      return true;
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
      this._value = '';
    }
    get type() { return this.getAttribute('type') || ''; }
    set type(v) { this.setAttribute('type', v); }
    get value() { return this._value; }
    set value(v) { this._value = String(v ?? ''); }
    focus() {}
    setAttribute(name, val) {
      const str = val === undefined ? '' : String(val);
      this.attributes.set(name, str);
      if (name === 'disabled') this.disabled = true;
      if (name === 'value') this._value = str;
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
  const documentObj = new DomDocument();
  const windowObj = {
    document: documentObj,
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
    Event: class { constructor(t, opts = {}) { this.type = t; this.bubbles = Boolean(opts.bubbles); this.cancelable = Boolean(opts.cancelable); } preventDefault() {} stopPropagation() { this.cancelBubble = true; } },
    MouseEvent: class { constructor(t, opts = {}) { this.type = t; this.bubbles = Boolean(opts.bubbles); this.cancelable = Boolean(opts.cancelable); } preventDefault() {} stopPropagation() { this.cancelBubble = true; } },
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    addEventListener() {},
    removeEventListener() {},
  };
  windowObj.window = windowObj;
  documentObj.defaultView = windowObj;

  const keys = [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'MouseEvent', 'requestAnimationFrame', 'cancelAnimationFrame',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
  }
  const flush = async () => {
    for (let i = 0; i < 4; i++) await new Promise((r) => setTimeout(r, 0));
  };
  let handle = null;
  try {
    const shell = await import(pathToFileURL(shellDistEntry).href);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'm1-regression-ds-cat' });
    await flush();

    handle.render({
      children: h(shell.SettingsWorkbench, {
        section: 'data',
        sections: [{ id: 'data', label: '数据源', description: '', refreshable: true }],
        account: null,
        busy: false,
        appearanceFields: [],
        runtime: null,
        runtimeLabel: 'DSH',
        runtimeError: '',
        runtimeErrorCode: '',
        runtimeErrorStatus: null,
        tabbit: null,
        localCategory: 'all',
        connections: {
          sources: [
            { id: 'akshare', name: 'AKShare', auth_type: 'none', configured: false },
            { id: 'ext_wgc', name: 'WGC Gold', auth_type: 'none', configured: false },
          ],
        },
        connectionsHtml: '',
        localIntegrationsHtml: '',
        hotHtml: '',
        discoveryTracking: { status: 'standalone', mode: 'standalone' },
        deliveryChannels: { items: [], loading: false, saving: false, error: '' },
        chartPreferences: { data: null, loading: false, saving: false, error: '' },
      }),
    });
    await flush();

    const commodityTab = container.querySelectorAll('[role="tab"]').find((el) => el.textContent.includes('商品'));
    assert.ok(commodityTab);
    commodityTab.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const searchInput = container.querySelector('input[aria-label="搜索数据源"]');
    const rpKey = Object.keys(searchInput).find((k) => k.startsWith('__reactProps'));
    searchInput[rpKey].onChange({ target: { value: 'akshare' } });
    await flush();

    const publicCells = container.querySelectorAll('.rwb-sp-ds-public-cell');
    assert.equal(publicCells.length, 1, 'Expected matching public source akshare to render instead of empty grid');

    // Clear search query and verify Zhiqiu multi-account pool editor renders and supports adding rows
    searchInput[rpKey].onChange({ target: { value: '' } });
    await flush();
    handle.render({
      children: h(shell.SettingsWorkbench, {
        section: 'data',
        sections: [{ id: 'data', label: '数据源', description: '', refreshable: true }],
        account: null,
        busy: false,
        appearanceFields: [],
        runtime: null,
        runtimeLabel: 'DSH',
        runtimeError: '',
        runtimeErrorCode: '',
        runtimeErrorStatus: null,
        tabbit: null,
        localCategory: 'all',
        selectedConnectionId: 'zhiqiu_reports',
        connectionDetailOpen: true,
        selectedConnectionConfiguration: {
          configured: true,
          secret_configured: true,
          accounts: [
            { id: 'account-1', username: 'reader-1@example.com', secret_configured: true },
          ],
        },
        connections: {
          sources: [
            {
              id: 'zhiqiu_reports',
              name: '知丘研报',
              auth_type: 'account',
              configured: true,
              integration_completed: true,
              actions: ['configure', 'probe', 'delete'],
            },
            { id: 'zhiqiu_wechat', name: '知丘公众号', auth_type: 'account', configured: true, integration_completed: true },
            { id: 'zhiqiu_transcript', name: '知丘纪要', auth_type: 'account', configured: true, integration_completed: true },
          ],
        },
        connectionsHtml: '',
        localIntegrationsHtml: '',
        hotHtml: '',
        discoveryTracking: { status: 'standalone', mode: 'standalone' },
        deliveryChannels: { items: [], loading: false, saving: false, error: '' },
        chartPreferences: { data: null, loading: false, saving: false, error: '' },
      }),
    });
    await flush();

    const rowsBefore = container.querySelectorAll('[data-zhiqiu-account-row]');
    assert.equal(rowsBefore.length, 1);
    const form = container.querySelector('[data-connection-config="zhiqiu_reports"]');
    assert.ok(form, 'Expected zhiqiu_reports form');
    const findInput = (name) => form.querySelectorAll('input').find((el) => (el.getAttribute('name') || el.name) === name);
    assert.equal(findInput('accounts.0.username')?.value, 'reader-1@example.com');

    const addBtn = container.querySelector('[data-zhiqiu-add-account]');
    assert.ok(addBtn, 'Expected add account button');
    addBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const rowsAfter = container.querySelectorAll('[data-zhiqiu-account-row]');
    assert.equal(rowsAfter.length, 2);
    assert.ok(findInput('accounts.1.username'));
    assert.ok(findInput('accounts.1.password'));
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});
