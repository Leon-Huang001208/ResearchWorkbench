import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

import { createAPI, parseRoute } from '../../app/research_web/ui/core.mjs';
import {
  mcpEnvironmentPayload,
  mcpInstallSelection,
  mcpMarketplaceTabKey,
  packageSupport,
  renderMCPMarketplace,
  renderMCPServerDialog,
} from '../../app/research_web/ui/mcp-marketplace.mjs';

const registries = [
  { id: 'official', name: 'Official Registry', official: true, immutable: true, auth: { type: 'none', secret_configured: false } },
  { id: 'local-private', name: '私有目录', official: false, immutable: false, auth: { type: 'bearer', secret_configured: true } },
];

const server = (extra = {}) => ({
  registry_id: 'official',
  name: 'io.example/weather',
  version: '1.2.3',
  identity: ['official', 'io.example/weather', '1.2.3'],
  title: 'Weather',
  description: 'Safe forecast tool',
  repository: { url: 'https://example.test/repo' },
  packages: [{ registry_type: 'npm', identifier: '@example/weather', version: '1.2.3', package_type_supported: true, immutable_reference: false }],
  remotes: [], status: 'active', is_latest: true,
  ...extra,
});

const installableServer = (extra = {}) => server({
  packages: [{
    registry_type: 'npm', identifier: '@example/weather', version: '1.2.3',
    package_type_supported: true, immutable_reference: true, transport_type: 'stdio',
    environment_variables: [
      { name: 'WEATHER_TOKEN', is_required: true, is_secret: true, description: '访问令牌' },
      { name: 'REGION', is_required: false, is_secret: false },
    ],
  }],
  remotes: [
    { type: 'streamable-http', url: 'https://mcp.example.test/mcp' },
    { type: 'sse', url: 'https://mcp.example.test/sse' },
  ],
  ...extra,
});

const installationPlan = {
  target_kind: 'local', registry_id: 'official', server_name: 'io.example/weather',
  server_version: '1.2.3', package_type: 'npm', package_identifier: '@example/weather',
  package_version: '1.2.3', package_source: 'https://registry.npmjs.org',
  argv: ['/private/install/bin/weather', '--stdio', '--exact-argument-that-must-not-be-truncated'],
  install_argv: ['npm', 'ci', '--ignore-scripts', '--offline'],
  environment_names: ['WEATHER_TOKEN', 'REGION'],
  artifacts: [
    { name: '@example/weather', version: '1.2.3', filename: 'weather-1.2.3.tgz', sha256: 'a'.repeat(64), integrity: 'sha512-AAAA', size_bytes: 123456 },
    { name: 'dependency', version: '4.5.6', filename: 'dependency-4.5.6.tgz', sha256: 'b'.repeat(64), integrity: 'sha512-BBBB', size_bytes: 654321 },
  ],
  summary_sha256: 'c'.repeat(64),
};

const deferred = () => {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
};

const flush = async () => {
  await new Promise(resolve => setImmediate(resolve));
  await new Promise(resolve => setImmediate(resolve));
};

async function createMarketplaceApp(fetchOverride = () => null) {
  const handlers = new Map(); const windowHandlers = new Map();
  const documentState = { activeElement: null, title: '' };
  const main = { scrollTop: 0, scrollTo() {} };
  const logs = [];
  let currentTrigger = null; let searchInput = null; let registrySelect = null; let tabs = {};
  let installInputs = []; let installConfirmation = { checked: false };
  const makeControl = (id, dataset, value = '') => ({
    id, dataset, value,
    focus() { documentState.activeElement = this; },
    closest: () => null,
  });
  const makeTab = view => ({
    id: `capability-tool-tab-${view}`, dataset: { mcpMarketTab: view },
    focus() { documentState.activeElement = this; },
    click() {
      location.hash = view === 'library' ? '#/skills?kind=tool' : `#/skills?kind=tool&view=${view}`;
      windowHandlers.get('hashchange')?.();
    },
  });
  const appShell = { inert: false };
  const root = { _html: '', appShell, addEventListener: (name, handler) => handlers.set(name, handler), querySelectorAll: () => [], querySelector: selector => selector === '.app-shell' ? appShell : null };
  Object.defineProperty(root, 'innerHTML', {
    get() { return this._html; },
    set(value) {
      this._html = value;
      tabs = Object.fromEntries(['library', 'market', 'connections'].map(view => [view, makeTab(view)]));
      searchInput = makeControl('mcp-market-search', { mcpQuery: '' });
      registrySelect = makeControl('mcp-market-registry', { mcpRegistry: '' }, 'official');
      installInputs = [...value.matchAll(/data-mcp-env-name="([^"]+)"/g)].map(match => ({
        dataset: { mcpEnvName: match[1] }, value: '',
      }));
      installConfirmation = { checked: false };
      currentTrigger = value.includes('data-mcp-server-detail')
        ? { dataset: { registryId: 'official', serverName: 'io.example/weather', serverVersion: '1.2.3', mcpServerDetail: '' }, disabled: false, getAttribute: () => null, focus() { documentState.activeElement = this; } }
        : null;
    },
  });
  const first = { focus() { documentState.activeElement = this; } }; const last = { focus() { documentState.activeElement = this; } };
  const dialog = { contains: value => value === first || value === last, querySelectorAll: () => [first, last] };
  const installForm = () => ({
    querySelectorAll: selector => selector === '[data-mcp-env-value]' ? installInputs : [],
    querySelector: selector => selector === '[data-mcp-install-confirm]' ? installConfirmation : null,
  });
  Object.assign(documentState, {
    querySelector: selector => selector === '#app' ? root : selector === '#main' ? main : selector === '.skip-link' ? { addEventListener() {} } : selector === '.mcp-server-dialog' ? dialog : selector === '.mcp-server-dialog [data-mcp-detail-close]' ? first : selector === '[data-mcp-install-form]' && root.innerHTML.includes('data-mcp-install-form') ? installForm() : selector.match(/^\[data-mcp-market-tab="(.+)"\]$/)?.[1] ? tabs[selector.match(/^\[data-mcp-market-tab="(.+)"\]$/)[1]] : null,
    querySelectorAll: selector => selector === '[data-mcp-server-detail]' && currentTrigger ? [currentTrigger] : [],
    getElementById: id => id.startsWith('capability-tool-tab-') ? tabs[id.replace('capability-tool-tab-', '')]
      : id === 'mcp-market-search' ? searchInput
        : id === 'mcp-market-registry' ? registrySelect : null,
  });
  const previous = new Map(['document', 'window', 'location', 'history', 'fetch'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const originalLog = console.info;
  Object.defineProperty(globalThis, 'document', { configurable: true, value: documentState });
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { matchMedia: () => ({ matches: true }), addEventListener: (name, handler) => windowHandlers.set(name, handler) } });
  Object.defineProperty(globalThis, 'location', { configurable: true, value: { hash: '#/skills?kind=tool&view=market' } });
  Object.defineProperty(globalThis, 'history', { configurable: true, value: { pushState(_a, _b, hash) { location.hash = hash; }, replaceState(_a, _b, hash) { location.hash = hash; } } });
  Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (url, options) => {
    const custom = fetchOverride(url, options);
    if (custom) return await custom;
    const payload = url.endsWith('/mcp/registries') ? { items: registries }
      : url.includes('/mcp/servers?') ? { items: [server()], count: 1, stale: false }
        : url.endsWith('/runtime') ? { connected: true }
          : url.endsWith('/models') ? { groups: [] } : { items: [] };
    return new Response(JSON.stringify(payload));
  } });
  console.info = (...args) => logs.push(args);
  await import(`../../app/research_web/ui/app.mjs?mcp-races=${Date.now()}-${Math.random()}`);
  return {
    handlers, windowHandlers, documentState, root, logs,
    trigger: () => currentTrigger, tab: view => tabs[view], searchInput: () => searchInput, registrySelect: () => registrySelect,
    input(dataset, value) {
      const target = 'mcpQuery' in dataset ? searchInput : { id: '', dataset, value, closest: () => null };
      target.value = value; documentState.activeElement = target;
      handlers.get('input')({ target });
    },
    changeRegistry(value) {
      registrySelect.value = value; documentState.activeElement = registrySelect;
      return handlers.get('change')({ target: registrySelect });
    },
    changeInstallTarget(value) {
      return handlers.get('change')({ target: { dataset: { mcpInstallTarget: '' }, value, closest: () => null } });
    },
    setInstallValues(values, confirmed = true) {
      installInputs.forEach(input => { input.value = values[input.dataset.mcpEnvName] || ''; });
      installConfirmation.checked = confirmed;
      return installInputs;
    },
    submit() { return handlers.get('submit')({ preventDefault() {}, target: { matches: selector => selector === '[data-mcp-search]' } }); },
    click(button) { return handlers.get('click')({ target: { matches: () => false, closest: selector => selector === 'button' ? button : null } }); },
    async navigate(hash) { location.hash = hash; windowHandlers.get('hashchange')(); await flush(); },
    cleanup() {
      console.info = originalLog;
      for (const [key, descriptor] of previous) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
    },
  };
}

test('MCP market route is valid only for Tool and keeps legacy route fallbacks', () => {
  assert.deepEqual(parseRoute('#/skills?kind=tool&view=market'), { page: 'skills', sessionId: null, capabilityView: 'market', capabilityKind: 'connector', capabilityContext: 'tool' });
  for (const kind of ['skill', 'workflow', 'data']) {
    assert.deepEqual(parseRoute(`#/skills?kind=${kind}&view=market`), { page: 'skills', sessionId: null, capabilityView: 'library', capabilityKind: kind === 'workflow' ? 'skill' : kind === 'data' ? 'connector' : kind, ...(kind !== 'skill' ? { capabilityContext: kind } : {}) });
  }
  assert.deepEqual(parseRoute('#/skills?view=market'), { page: 'skills', sessionId: null, capabilityView: 'market', capabilityKind: 'connector', capabilityContext: 'tool' });
  assert.deepEqual(parseRoute('#/skills?view=plans'), { page: 'skills', sessionId: null, capabilityView: 'plans', capabilityKind: 'skill', capabilityContext: 'workflow' });
  assert.deepEqual(parseRoute('#/skills?view=connections'), { page: 'skills', sessionId: null, capabilityView: 'connections', capabilityKind: 'connector', capabilityContext: 'tool' });
});

test('MCP API methods encode every path segment and query independently', async () => {
  const calls = [];
  const api = createAPI({ fetcher: async (url, options) => {
    calls.push([url, options]);
    return new Response(JSON.stringify({ items: [] }));
  }, logger() {} });
  await api.mcpRegistries();
  await api.mcpRegistry('private/id');
  await api.mcpServers({ registryId: 'private/id', search: 'a&b = c', cursor: 'next?/=', limit: 25 });
  await api.mcpSyncRegistry('private/id');
  await api.mcpServerVersion('private/id', 'org/name?x=1', '1.2.3+build');
  await api.mcpPublisherPreview({ name: 'server' });
  await api.mcpPublisherValidate({ server_json: { name: 'server' } });
  await api.mcpInstallationPreview({ registry_id: 'official', server_name: 'org/server', server_version: '1.2.3', package_index: 0, remote_index: null, environment_names: [] });
  await api.mcpInstall({ confirmation_token: 'confirmation-token', environment_values: {} });
  await api.mcpProbeInstallation('mcp-installation-0123456789abcdef0123456789abcdef');
  await api.mcpEnableInstallation('mcp-installation-0123456789abcdef0123456789abcdef');
  assert.deepEqual(calls.map(([url, options]) => [url, options.method]), [
    ['/api/research/mcp/registries', 'GET'],
    ['/api/research/mcp/registries/private%2Fid', 'GET'],
    ['/api/research/mcp/servers?registry_id=private%2Fid&search=a%26b+%3D+c&cursor=next%3F%2F%3D&limit=25', 'GET'],
    ['/api/research/mcp/registries/private%2Fid/sync', 'POST'],
    ['/api/research/mcp/servers/private%2Fid/org%2Fname%3Fx%3D1/versions/1.2.3%2Bbuild', 'GET'],
    ['/api/research/mcp/publisher/preview', 'POST'],
    ['/api/research/mcp/publisher/validate', 'POST'],
    ['/api/research/mcp/installations/preview', 'POST'],
    ['/api/research/mcp/installations', 'POST'],
    ['/api/research/mcp/installations/mcp-installation-0123456789abcdef0123456789abcdef/probe', 'POST'],
    ['/api/research/mcp/installations/mcp-installation-0123456789abcdef0123456789abcdef/enable', 'POST'],
  ]);
});

test('MCP API exposes installation, approval, OAuth and session management contracts', async () => {
  const calls = [];
  const api = createAPI({ fetcher: async (url, options) => {
    calls.push([url, options.method, options.body ? JSON.parse(options.body) : null]);
    return new Response(JSON.stringify({ items: [] }));
  }, logger() {} });
  const installation = 'mcp-installation/one';
  const session = 'session/one';
  const approval = 'approval/one';
  await api.mcpInstallations();
  await api.mcpInstallation(installation);
  await api.mcpClassifyTool(installation, { tool_name: 'read', risk_tier: 'read_only', allow_unattended: true });
  await api.mcpInstallationStatus(installation);
  await api.mcpInstallationCapabilities(installation);
  await api.mcpDisableInstallation(installation);
  await api.mcpUpdateInstallation(installation);
  await api.mcpStartOAuth(installation, { resource: 'https://mcp.example.test' });
  await api.mcpApprovals(session);
  await api.mcpApprove(approval, { session_id: session });
  await api.mcpDeny(approval, { session_id: session });
  await api.mcpAuthorizeSession(session, { installation_id: installation });
  await api.mcpReadResource(session, { installation_id: installation, uri: 'weather://today' });
  await api.mcpGetPrompt(session, { installation_id: installation, name: 'brief' });
  await api.mcpDeleteInstallation(installation);

  assert.deepEqual(calls, [
    ['/api/research/mcp/installations', 'GET', null],
    ['/api/research/mcp/installations/mcp-installation%2Fone', 'GET', null],
    ['/api/research/mcp/installations/mcp-installation%2Fone', 'PATCH', { tool_name: 'read', risk_tier: 'read_only', allow_unattended: true }],
    ['/api/research/mcp/installations/mcp-installation%2Fone/status', 'GET', null],
    ['/api/research/mcp/installations/mcp-installation%2Fone/capabilities', 'GET', null],
    ['/api/research/mcp/installations/mcp-installation%2Fone/disable', 'POST', {}],
    ['/api/research/mcp/installations/mcp-installation%2Fone/update', 'POST', {}],
    ['/api/research/mcp/installations/mcp-installation%2Fone/oauth/start', 'POST', { resource: 'https://mcp.example.test' }],
    ['/api/research/mcp/approvals?session_id=session%2Fone', 'GET', null],
    ['/api/research/mcp/approvals/approval%2Fone/approve', 'POST', { session_id: session }],
    ['/api/research/mcp/approvals/approval%2Fone/deny', 'POST', { session_id: session }],
    ['/api/research/sessions/session%2Fone/mcp-authorizations', 'POST', { installation_id: installation }],
    ['/api/research/sessions/session%2Fone/mcp/resources/read', 'POST', { installation_id: installation, uri: 'weather://today' }],
    ['/api/research/sessions/session%2Fone/mcp/prompts/get', 'POST', { installation_id: installation, name: 'brief' }],
    ['/api/research/mcp/installations/mcp-installation%2Fone', 'DELETE', null],
  ]);
});

test('install selection uses only trusted package or Streamable HTTP indexes', () => {
  const detail = installableServer();
  assert.deepEqual(mcpInstallSelection(detail, 'package:0'), {
    registry_id: 'official', server_name: 'io.example/weather', server_version: '1.2.3',
    package_index: 0, remote_index: null, environment_names: ['WEATHER_TOKEN', 'REGION'],
  });
  assert.deepEqual(mcpInstallSelection(detail, 'remote:0'), {
    registry_id: 'official', server_name: 'io.example/weather', server_version: '1.2.3',
    package_index: null, remote_index: 0, environment_names: [],
  });
  assert.throws(() => mcpInstallSelection(detail, 'remote:1'), /not_installable/);
  assert.throws(() => mcpInstallSelection(server(), 'package:0'), /not_installable/);
});

test('install confirmation requires an explicit second confirmation and exact values', () => {
  const fields = [{ name: 'WEATHER_TOKEN', value: 'secret' }, { name: 'REGION', value: 'CN' }];
  assert.deepEqual(mcpEnvironmentPayload(fields, ['WEATHER_TOKEN', 'REGION'], true), {
    WEATHER_TOKEN: 'secret', REGION: 'CN',
  });
  assert.throws(() => mcpEnvironmentPayload(fields, ['WEATHER_TOKEN', 'REGION'], false), /confirmation_required/);
  assert.throws(() => mcpEnvironmentPayload(fields.slice(0, 1), ['WEATHER_TOKEN', 'REGION'], true), /environment_values_invalid/);
});

test('install preview shows complete argv, sources, every artifact and separate lifecycle states', () => {
  const detail = installableServer();
  const market = renderMCPMarketplace({ registries, selectedRegistryId: 'official', page: { items: [detail], count: 1, stale: false } });
  assert.match(market, /可生成安装预览/);
  assert.match(market, /安装、健康探测、Runtime 启用和研究授权相互独立/);
  assert.doesNotMatch(market, /后续阶段|阶段 2A/);
  const selection = renderMCPServerDialog(detail, { target: 'package:0' });
  assert.match(selection, /value="package:0"/);
  assert.match(selection, /value="remote:0"/);
  assert.doesNotMatch(selection, /value="remote:1"/);

  const html = renderMCPServerDialog(detail, {
    target: 'package:0', preview: installationPlan,
    confirmationToken: 'short-lived-token', installStatus: 'preview_ready',
    probeStatus: 'not_run', enableStatus: 'disabled', authorizationStatus: 'not_authorized',
  });
  assert.match(html, /--exact-argument-that-must-not-be-truncated/);
  assert.match(html, /https:\/\/registry\.npmjs\.org/);
  assert.match(html, /weather-1\.2\.3\.tgz/);
  assert.match(html, /dependency-4\.5\.6\.tgz/);
  assert.match(html, new RegExp('a{64}'));
  assert.match(html, new RegExp('b{64}'));
  assert.match(html, /123,456 B/);
  assert.match(html, /654,321 B/);
  assert.match(html, new RegExp('c{64}'));
  assert.match(html, /WEATHER_TOKEN/);
  assert.match(html, /REGION/);
  assert.match(html, /data-mcp-install-confirm/);
  assert.match(html, /安装记录/);
  assert.match(html, /健康探测/);
  assert.match(html, /运行时启用/);
  assert.match(html, /研究授权/);
  assert.doesNotMatch(html, /short-lived-token/);
});

test('install flow clears secret inputs and keeps install, probe, enable and authorization distinct', async () => {
  const calls = [];
  const app = await createMarketplaceApp((url, options) => {
    if (url.includes('/mcp/servers/official/io.example%2Fweather/versions/1.2.3')) {
      return new Response(JSON.stringify(installableServer()));
    }
    if (url.endsWith('/mcp/installations/preview')) {
      calls.push(['preview', JSON.parse(options.body)]);
      return new Response(JSON.stringify({ plan: installationPlan, confirmation_token: 'short-lived-confirmation-token' }));
    }
    if (url.endsWith('/mcp/installations') && options.method === 'POST') {
      calls.push(['install', JSON.parse(options.body)]);
      return new Response(JSON.stringify({ installation: { id: 'mcp-installation-0123456789abcdef0123456789abcdef' }, status: 'installed' }));
    }
    if (url.endsWith('/probe')) {
      calls.push(['probe', JSON.parse(options.body)]);
      return new Response(JSON.stringify({ status: 'ready' }));
    }
    if (url.endsWith('/enable')) {
      calls.push(['enable', JSON.parse(options.body)]);
      return new Response(JSON.stringify({ status: 'enabled', active: true }));
    }
    return null;
  });
  try {
    await app.click(app.trigger());
    await app.changeInstallTarget('package:0');
    await app.click({ dataset: { mcpInstallPreview: '' }, disabled: false, getAttribute: () => null });
    assert.match(app.root.innerHTML, /--exact-argument-that-must-not-be-truncated/);
    assert.deepEqual(calls[0], ['preview', {
      registry_id: 'official', server_name: 'io.example/weather', server_version: '1.2.3',
      package_index: 0, remote_index: null, environment_names: ['WEATHER_TOKEN', 'REGION'],
    }]);

    const detachedInputs = app.setInstallValues({ WEATHER_TOKEN: 'do-not-retain', REGION: 'CN' });
    await app.click({ dataset: { mcpInstallConfirmAction: '' }, disabled: false, getAttribute: () => null });
    assert.deepEqual(calls[1], ['install', {
      confirmation_token: 'short-lived-confirmation-token',
      environment_values: { WEATHER_TOKEN: 'do-not-retain', REGION: 'CN' },
    }]);
    assert.ok(detachedInputs.every(input => input.value === ''));
    assert.doesNotMatch(app.root.innerHTML, /do-not-retain|short-lived-confirmation-token/);
    assert.doesNotMatch(JSON.stringify(app.logs), /do-not-retain|short-lived-confirmation-token/);
    assert.match(app.root.innerHTML, /安装记录[\s\S]*已安装/);
    assert.match(app.root.innerHTML, /健康探测[\s\S]*未执行/);
    assert.match(app.root.innerHTML, /运行时启用[\s\S]*未启用/);
    assert.match(app.root.innerHTML, /研究授权[\s\S]*未授权/);

    await app.click({ dataset: { mcpInstallProbe: 'mcp-installation-0123456789abcdef0123456789abcdef' }, disabled: false, getAttribute: () => null });
    assert.match(app.root.innerHTML, /健康探测[\s\S]*已通过/);
    assert.match(app.root.innerHTML, /运行时启用[\s\S]*未启用/);
    await app.click({ dataset: { mcpInstallEnable: 'mcp-installation-0123456789abcdef0123456789abcdef' }, disabled: false, getAttribute: () => null });
    assert.match(app.root.innerHTML, /运行时启用[\s\S]*已启用/);
    assert.match(app.root.innerHTML, /研究授权[\s\S]*未授权/);
    assert.deepEqual(calls.slice(2).map(([kind]) => kind), ['probe', 'enable']);
  } finally { app.cleanup(); }
});

test('installed server detail exposes persisted lifecycle, policy and session authorization controls', () => {
  const installation = {
    runtimeAvailable: true,
    installationId: 'mcp-installation-0123456789abcdef0123456789abcdef',
    installStatus: 'installed', probeStatus: 'ready', enableStatus: 'enabled', authorizationStatus: 'not_authorized',
    currentSessionId: 'session-1', busy: '', error: '',
    record: { plan: { target_kind: 'remote', endpoint: 'https://mcp.example.test/mcp', server_version: '1.2.3' }, active: true },
    capabilities: { tools: [{ name: 'read_weather', description: '<b>forecast</b>', schema_sha256: 'd'.repeat(64), risk_tier: 'read_only', allow_unattended: true }] },
  };
  const html = renderMCPServerDialog(installableServer(), installation);
  assert.match(html, /停用 Runtime/);
  assert.match(html, /连接 OAuth/);
  assert.match(html, /移除安装/);
  assert.match(html, /data-mcp-tool-policy="read_weather"/);
  assert.match(html, /允许无人值守只读调用/);
  assert.match(html, /授权当前研究会话/);
  assert.match(html, new RegExp('d{64}'));
  assert.doesNotMatch(html, /<b>forecast<\/b>/);
});

test('runtime-disabled marketplace remains browsable and blocks installation handoff', () => {
  const market = renderMCPMarketplace({
    registries, selectedRegistryId: 'official', runtimeAvailable: false,
    runtimeError: '<runtime disabled>', page: { items: [installableServer()], count: 1, stale: false },
  });
  const dialog = renderMCPServerDialog(installableServer(), { runtimeAvailable: false, installStatus: 'not_installed', target: 'package:0' });
  assert.match(market, /Weather/);
  assert.match(market, /&lt;runtime disabled&gt;/);
  assert.match(dialog, /当前只能浏览 Registry 详情/);
  assert.match(dialog, /data-mcp-install-preview disabled/);
});

test('market shows a text-only one-call approval queue without arguments', () => {
  const html = renderMCPMarketplace({
    registries, selectedRegistryId: 'official', runtimeAvailable: true,
    approvals: [{ id: 'mcp-approval-1', installation_id: 'mcp-installation-1', session_id: 'session-1', version: '1.2.3', tool_name: '<write>', status: 'pending' }],
    page: { items: [server()], count: 1, stale: false },
  });
  assert.match(html, /待处理高风险调用/);
  assert.match(html, /&lt;write&gt;/);
  assert.match(html, /data-mcp-approval-approve="mcp-approval-1"/);
  assert.match(html, /data-mcp-approval-deny="mcp-approval-1"/);
  assert.doesNotMatch(html, /arguments|<write>/);
});

test('reopening a Registry version restores its persisted installation state', async () => {
  const installationId = 'mcp-installation-0123456789abcdef0123456789abcdef';
  const record = {
    id: installationId, runtime_status: 'enabled', active: true,
    plan: { registry_id: 'official', server_name: 'io.example/weather', server_version: '1.2.3', target_kind: 'remote', endpoint: 'https://mcp.example.test/mcp' },
  };
  const app = await createMarketplaceApp((url, options) => {
    if (url.endsWith('/mcp/installations') && options.method === 'GET') return new Response(JSON.stringify({ items: [record] }));
    if (url.includes('/mcp/servers/official/io.example%2Fweather/versions/1.2.3')) return new Response(JSON.stringify(installableServer()));
    if (url.endsWith(`/${installationId}/capabilities`)) return new Response(JSON.stringify({ tools: [{ name: 'read_weather', description: 'Forecast', inputSchema: { type: 'object' }, schema_sha256: 'd'.repeat(64), risk_tier: 'read_only', allow_unattended: false }] }));
    return null;
  });
  try {
    await app.click(app.trigger());
    assert.match(app.root.innerHTML, /安装记录[\s\S]*已安装/);
    assert.match(app.root.innerHTML, /运行时启用[\s\S]*已启用/);
    assert.match(app.root.innerHTML, /read_weather/);
    assert.doesNotMatch(app.root.innerHTML, /选择一个已审查目标/);
  } finally { app.cleanup(); }
});

test('market CSS preserves the 4/3/2/1 grid, mobile dialog, theme tokens and reduced motion', async () => {
  const css = await readFile(new URL('../../app/research_web/ui/appearance.css', import.meta.url), 'utf8');
  const styles = await readFile(new URL('../../app/research_web/ui/styles.css', import.meta.url), 'utf8');
  assert.match(css, /\.mcp-market-grid\s*\{[^}]*repeat\(3,/s);
  assert.match(css, /@media \(min-width: 87\.5rem\)[\s\S]*?\.mcp-market-grid\s*\{[^}]*repeat\(4,/);
  assert.match(css, /@media \(max-width: 68\.75rem\)[\s\S]*?\.mcp-market-grid\s*\{[^}]*repeat\(2,/);
  assert.match(css, /@media \(max-width: 37\.5rem\)[\s\S]*?\.mcp-market-grid\s*\{[^}]*grid-template-columns:\s*1fr/);
  assert.match(css, /@media \(max-width: 47\.5rem\)[\s\S]*?\.capability-preview-dialog\s*\{[^}]*width:\s*100vw[^}]*height:\s*100dvh/);
  assert.match(css, /\.mcp-server-card\s*\{[^}]*var\(--line\)[^}]*var\(--surface\)/s);
  assert.match(css, /:root\[data-theme='dark'\][\s\S]*?--surface:/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)[\s\S]*?transition:\s*none !important/);
  assert.match(styles, /\.mcp-install-status\s*\{[^}]*repeat\(4,/s);
  assert.match(styles, /\.mcp-artifact-table-wrap\s*\{[^}]*overflow:\s*auto/s);
  assert.match(styles, /\.mcp-exact-list code[^\{]*\{[^}]*overflow-wrap:\s*anywhere/s);
  assert.doesNotMatch(styles.match(/\.mcp-exact-list code[^\{]*\{[^}]*\}/s)?.[0] || '', /text-overflow|-webkit-line-clamp/);
  assert.match(styles, /@media \(max-width: 47\.5rem\)[\s\S]*?\.capability-preview-dialog\.mcp-server-dialog\s*\{[^}]*width:\s*100vw[^}]*height:\s*100dvh/);
});

test('market renderer keeps third-party content text-only and never hotlinks icons', () => {
  const malicious = server({
    name: '<img src=x onerror=alert(1)>', title: '<script>alert(1)</script>',
    description: '" autofocus onfocus=alert(1)', repository: { url: 'https://evil.test/icon.svg' },
    packages: [{ registry_type: 'future-package', identifier: '<b>bad</b>', version: 'latest', package_type_supported: false, immutable_reference: false }],
  });
  const html = renderMCPMarketplace({ registries, selectedRegistryId: 'official', page: { registry_id: 'official', items: [malicious], count: 1, stale: false } });
  assert.doesNotMatch(html, /<script\b|<img\b/i);
  assert.doesNotMatch(html, /src=["']https?:/i);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(html, /客户端暂不支持此包类型/);
  assert.match(html, /official · &lt;img/);
  assert.equal(packageSupport(malicious.packages).clientSupported, false);
  assert.equal(packageSupport(malicious.packages).artifactVerified, false);
});

test('package support trusts the normalized capability fields and stays conservative when absent', () => {
  assert.deepEqual(packageSupport([{ registry_type: 'npm', supported: true, identifier: 'legacy', version: '1.0.0' }]), {
    clientSupported: false,
    artifactVerified: false,
    types: ['npm'],
    unsupported: ['npm'],
  });
  assert.deepEqual(packageSupport([{ registry_type: 'mcpb', package_type_supported: true, immutable_reference: true }]), {
    clientSupported: true,
    artifactVerified: true,
    types: ['mcpb'],
    unsupported: [],
  });
  const html = renderMCPMarketplace({ registries, selectedRegistryId: 'official', page: { items: [server()], count: 1, stale: false } });
  assert.match(html, /客户端支持包类型/);
  assert.match(html, /制品尚未验证/);
  assert.doesNotMatch(html, /支持安装|可安装/);
});

test('market renders loading, empty, error, stale and offline states without demo records', () => {
  const loading = renderMCPMarketplace({ loading: true, registries: [], page: null });
  assert.match(loading, /正在读取 MCP 目录/); assert.match(loading, /disabled/);
  const empty = renderMCPMarketplace({ registries, selectedRegistryId: 'official', page: { items: [], count: 0, stale: false } });
  assert.match(empty, /没有匹配的 MCP Server/); assert.doesNotMatch(empty, /Weather/);
  const failed = renderMCPMarketplace({ registries, selectedRegistryId: 'official', error: '功能尚未开启', page: null });
  assert.match(failed, /role="alert"/); assert.match(failed, /重新读取/);
  const stale = renderMCPMarketplace({ registries, selectedRegistryId: 'official', page: { items: [server()], count: 1, stale: true, failure_code: 'registry_timeout' } });
  assert.match(stale, /离线缓存/); assert.match(stale, /registry_timeout/); assert.match(stale, /Weather/);
});

test('real marketplace dialog traps focus and restores its card after backdrop and Escape close', async () => {
  const handlers = new Map();
  const documentState = { activeElement: null, title: '' };
  const trigger = { dataset: { registryId: 'official', serverName: 'io.example/weather', serverVersion: '1.2.3', mcpServerDetail: '' }, disabled: false, getAttribute: () => null, focus() { documentState.activeElement = this; } };
  const first = { focus() { documentState.activeElement = this; } };
  const last = { focus() { documentState.activeElement = this; } };
  const dialog = { contains: value => value === first || value === last, querySelectorAll: () => [first, last] };
  const main = { scrollTop: 0, scrollTo() {} };
  const appShell = { inert: false };
  const root = { innerHTML: '', appShell, addEventListener: (name, handler) => handlers.set(name, handler), querySelectorAll: () => [], querySelector: selector => selector === '.app-shell' ? appShell : null };
  Object.assign(documentState, {
    querySelector: selector => selector === '#app' ? root : selector === '#main' ? main : selector === '.skip-link' ? { addEventListener() {} } : selector === '.mcp-server-dialog' ? dialog : selector === '.mcp-server-dialog [data-mcp-detail-close]' ? first : null,
    querySelectorAll: selector => selector === '[data-mcp-server-detail]' ? [trigger] : [],
    getElementById: () => null,
  });
  const previous = new Map(['document', 'window', 'location', 'history', 'fetch'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const originalLog = console.info;
  try {
    Object.defineProperty(globalThis, 'document', { configurable: true, value: documentState });
    Object.defineProperty(globalThis, 'window', { configurable: true, value: { matchMedia: () => ({ matches: true }), addEventListener() {} } });
    Object.defineProperty(globalThis, 'location', { configurable: true, value: { hash: '#/skills?kind=tool&view=market' } });
    Object.defineProperty(globalThis, 'history', { configurable: true, value: { pushState(_a, _b, hash) { location.hash = hash; }, replaceState(_a, _b, hash) { location.hash = hash; } } });
    Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (url) => {
      const payload = url.endsWith('/mcp/registries') ? { items: registries }
        : url.includes('/mcp/servers/official/io%2Fexample%2Fweather/versions/1.2.3') ? server()
          : url.includes('/mcp/servers?') ? { items: [server()], count: 1, stale: false }
            : url.endsWith('/runtime') ? { connected: true }
              : url.endsWith('/models') ? { groups: [] } : { items: [] };
      return new Response(JSON.stringify(payload));
    } });
    console.info = () => {};
    await import(`../../app/research_web/ui/app.mjs?mcp-dialog=${Date.now()}`);
    assert.match(root.innerHTML, /data-mcp-server-detail/);
    assert.equal(appShell.inert, false);
    await handlers.get('click')({ target: { closest: selector => selector === 'button' ? trigger : null, matches: () => false } });
    assert.match(root.innerHTML, /class="capability-preview-dialog mcp-server-dialog"/);
    assert.equal(appShell.inert, false, 'MCP dialog keeps its existing focus-trap contract without opening a scenario');
    assert.equal(documentState.activeElement, first);
    documentState.activeElement = last;
    let trapped = false;
    handlers.get('keydown')({ key: 'Tab', shiftKey: false, target: { dataset: {} }, preventDefault() { trapped = true; } });
    assert.equal(trapped, true);
    assert.equal(documentState.activeElement, first);
    await handlers.get('click')({ target: { matches: selector => selector === '[data-mcp-dialog-backdrop]', closest: () => null } });
    assert.doesNotMatch(root.innerHTML, /mcp-server-dialog/);
    assert.equal(documentState.activeElement, trigger);
    assert.equal(appShell.inert, false);
    await handlers.get('click')({ target: { closest: selector => selector === 'button' ? trigger : null, matches: () => false } });
    let escaped = false;
    handlers.get('keydown')({ key: 'Escape', target: { dataset: {} }, preventDefault() { escaped = true; } });
    assert.equal(escaped, true);
    assert.doesNotMatch(root.innerHTML, /mcp-server-dialog/);
    assert.equal(documentState.activeElement, trigger);
    assert.equal(appShell.inert, false);
  } finally {
    console.info = originalLog;
    for (const [key, descriptor] of previous) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
  }
});

test('marketplace shell becomes inert only while the scenario panel is open', async () => {
  const app = await createMarketplaceApp();
  try {
    assert.match(app.root.innerHTML, /class="app-shell /);
    assert.equal(app.root.appShell.inert, false);
    await app.handlers.get('click')({
      target: { closest: selector => selector === '[data-scenario-open], [data-workbench-handoff]' ? { dataset: { scenarioOpen: '' } } : null },
      preventDefault() {},
    });
    assert.match(app.root.innerHTML, /class="d-drawer-backdrop scenario-panel".*role="dialog" aria-modal="true"/s);
    assert.equal(app.root.appShell.inert, true);
    app.handlers.get('keydown')({ key: 'Escape', target: { dataset: {} }, preventDefault() {} });
    assert.doesNotMatch(app.root.innerHTML, /class="d-drawer-backdrop scenario-panel"/);
    assert.equal(app.root.appShell.inert, false);
  } finally { app.cleanup(); }
});

test('market dialog is accessible, escapes details and disables unsupported install handoff', () => {
  const detail = server({ title: '<svg onload=alert(1)>', packages: [{ registry_type: 'unknown', identifier: 'bad', package_type_supported: false, immutable_reference: false }] });
  const html = renderMCPServerDialog(detail);
  assert.match(html, /role="dialog"/); assert.match(html, /aria-modal="true"/);
  assert.match(html, /data-mcp-detail-close/); assert.match(html, /data-mcp-dialog-backdrop/);
  assert.match(html, /客户端暂不支持此包类型/); assert.match(html, /disabled/);
  assert.doesNotMatch(html, /<svg\b/i);
});

test('market dialog truthfully reports an independently stale detail response', () => {
  const page = renderMCPMarketplace({ registries, selectedRegistryId: 'official', page: { items: [server()], count: 1, stale: false } });
  const html = renderMCPServerDialog(server({ stale: true, failure_code: '<detail_timeout>' }));
  assert.doesNotMatch(page, /离线缓存/);
  assert.match(html, /role="status"/);
  assert.match(html, /离线缓存/);
  assert.match(html, /&lt;detail_timeout&gt;/);
  assert.doesNotMatch(html, /<detail_timeout>/);
});

test('Tool subview tabs expose stable ids for focus restoration after route rendering', async () => {
  const source = await readFile(new URL('../../app/research_web/ui/capability-workspace.mjs', import.meta.url), 'utf8');
  assert.match(source, /id="capability-tool-tab-\$\{value\}"/);
});

test('deferred catalog results are query-bound and leaving market makes a later retry possible', async () => {
  const old = deferred(); const abandoned = deferred(); let abandonedCalls = 0;
  const app = await createMarketplaceApp(url => {
    if (url.includes('search=old')) return old.promise;
    if (url.includes('search=new')) return new Response(JSON.stringify({ items: [server({ title: 'New result' })], count: 1, stale: false }));
    if (url.includes('search=abandoned')) {
      abandonedCalls += 1;
      return abandonedCalls === 1 ? abandoned.promise : new Response(JSON.stringify({ items: [server({ title: 'Retry result' })], count: 1, stale: false }));
    }
    return null;
  });
  try {
    app.input({ mcpQuery: '' }, 'old');
    const pending = app.submit(); await flush();
    app.input({ mcpQuery: '' }, 'new');
    old.resolve(new Response(JSON.stringify({ items: [server({ title: 'Old result' })], count: 1, stale: false })));
    await pending;
    assert.doesNotMatch(app.root.innerHTML, /Old result/);
    await app.submit();
    assert.match(app.root.innerHTML, /New result/);

    app.input({ mcpQuery: '' }, 'abandoned');
    const leaving = app.submit(); await flush();
    await app.navigate('#/fingpt');
    abandoned.resolve(new Response(JSON.stringify({ items: [server({ title: 'Abandoned result' })], count: 1, stale: false })));
    await leaving;
    await app.navigate('#/skills?kind=tool&view=market');
    assert.match(app.root.innerHTML, /Retry result/);
    assert.doesNotMatch(app.root.innerHTML, /正在读取 MCP 目录/);
  } finally { app.cleanup(); }
});

test('publisher preview response is bound to the exact source revision', async () => {
  const preview = deferred();
  const app = await createMarketplaceApp(url => url.endsWith('/mcp/publisher/preview') ? preview.promise : null);
  try {
    app.input({ mcpPublisherSource: '' }, '{"name":"A"}');
    const pending = app.click({ dataset: { mcpPublisherAction: 'preview' }, disabled: false, getAttribute: () => null });
    await flush();
    app.input({ mcpPublisherSource: '' }, '{"name":"B"}');
    preview.resolve(new Response(JSON.stringify({ valid: true, sha256: 'SHA_FOR_A', canonical_json: '{"name":"A"}', argv: { validate: ['validate-A'], publish: ['publish-A'] }, executed: false })));
    await pending;
    assert.match(app.root.innerHTML, /\{&quot;name&quot;:&quot;B&quot;\}/);
    assert.doesNotMatch(app.root.innerHTML, /SHA_FOR_A|validate-A|publish-A/);
  } finally { app.cleanup(); }
});

test('late detail response cannot survive navigation away from the market', async () => {
  const detail = deferred();
  const app = await createMarketplaceApp(url => url.includes('/versions/1.2.3') ? detail.promise : null);
  try {
    const pending = app.click(app.trigger()); await flush();
    await app.navigate('#/fingpt');
    detail.resolve(new Response(JSON.stringify(server({ title: 'Late detail' }))));
    await pending;
    await app.navigate('#/skills?kind=tool&view=market');
    assert.doesNotMatch(app.root.innerHTML, /mcp-server-dialog|Late detail/);
  } finally { app.cleanup(); }
});

test('query changes invalidate a pending detail and preserve search focus', async () => {
  const detail = deferred();
  const app = await createMarketplaceApp(url => url.includes('/versions/1.2.3') ? detail.promise : null);
  try {
    const pending = app.click(app.trigger()); await flush();
    app.input({ mcpQuery: '' }, 'new context');
    assert.equal(app.documentState.activeElement, app.searchInput());
    detail.resolve(new Response(JSON.stringify(server({ title: 'Late detail' }))));
    await pending;
    assert.doesNotMatch(app.root.innerHTML, /mcp-server-dialog|Late detail|正在读取 MCP 目录/);
    assert.equal(app.documentState.activeElement, app.searchInput());
  } finally { app.cleanup(); }
});

test('registry changes invalidate a pending detail and preserve selector focus', async () => {
  const detail = deferred();
  const app = await createMarketplaceApp(url => url.includes('/versions/1.2.3') ? detail.promise : null);
  try {
    const pending = app.click(app.trigger()); await flush();
    const changing = app.changeRegistry('local-private'); await flush();
    detail.resolve(new Response(JSON.stringify(server({ title: 'Late detail' }))));
    await pending; await changing;
    assert.doesNotMatch(app.root.innerHTML, /mcp-server-dialog|Late detail|正在读取 MCP 目录/);
    assert.equal(app.documentState.activeElement, app.registrySelect());
  } finally { app.cleanup(); }
});

test('failed detail restores focus to the visible replacement card trigger', async () => {
  const app = await createMarketplaceApp(url => url.includes('/versions/1.2.3')
    ? new Response(JSON.stringify({ error: { code: 'registry_timeout', message: '读取失败' } }), { status: 503 })
    : null);
  try {
    const detached = app.trigger();
    await app.click(detached);
    assert.notEqual(app.trigger(), detached);
    assert.equal(app.documentState.activeElement, app.trigger());
  } finally { app.cleanup(); }
});

test('roving Tool tab focus lands on the newly rendered route tab', async () => {
  const routeLoad = deferred(); let deferRoute = false;
  const app = await createMarketplaceApp(url => deferRoute && url.includes('/mcp/servers?') ? routeLoad.promise : null);
  try {
    await app.navigate('#/skills?kind=tool');
    deferRoute = true;
    const oldLibrary = app.tab('library');
    app.documentState.activeElement = oldLibrary;
    app.handlers.get('keydown')({ key: 'ArrowRight', target: oldLibrary, preventDefault() {} });
    await flush();
    routeLoad.resolve(new Response(JSON.stringify({ items: [server()], count: 1, stale: false })));
    await flush();
    assert.equal(location.hash, '#/skills?kind=tool&view=market');
    assert.equal(app.documentState.activeElement, app.tab('market'));
    assert.equal(app.documentState.activeElement.id, 'capability-tool-tab-market');
  } finally { app.cleanup(); }
});

test('market tabs retain roving keyboard behavior', () => {
  assert.deepEqual(mcpMarketplaceTabKey('ArrowRight', 'library'), { handled: true, view: 'market' });
  assert.deepEqual(mcpMarketplaceTabKey('ArrowLeft', 'library'), { handled: true, view: 'connections' });
  assert.deepEqual(mcpMarketplaceTabKey('Home', 'connections'), { handled: true, view: 'library' });
  assert.deepEqual(mcpMarketplaceTabKey('End', 'market'), { handled: true, view: 'connections' });
  assert.deepEqual(mcpMarketplaceTabKey('Enter', 'market'), { handled: false });
});

test('refreshing connector library and connections reloads actual MCP installations', async () => {
  let installations = []; let inventoryReads = 0;
  const app = await createMarketplaceApp(url => {
    if (!url.endsWith('/mcp/installations')) return null;
    inventoryReads++;
    return new Response(JSON.stringify({ items: installations }));
  });
  try {
    for (const view of ['library', 'connections']) {
      await app.navigate(`#/skills?kind=connector&view=${view}`);
      const before = inventoryReads;
      installations = [{ id: `installation-${view}`, runtime_status: 'disabled', plan: { registry_id: 'official', server_name: `Added ${view}`, server_version: '1.2.3' } }];
      await app.click({ dataset: { capRefresh: '' }, disabled: false, getAttribute: () => null });
      assert.equal(inventoryReads, before + 1);
      assert.ok(app.root.innerHTML.includes(`Added ${view}`));
      installations = [];
      await app.click({ dataset: { capRefresh: '' }, disabled: false, getAttribute: () => null });
      assert.ok(!app.root.innerHTML.includes(`Added ${view}`));
    }
  } finally { app.cleanup(); }
});

test('legacy skill plans navigation reaches the existing independent timer workspace', async () => {
  const app = await createMarketplaceApp();
  try {
    await app.navigate('#/skills?kind=workflow&view=plans');
    assert.equal(location.hash, '#/automations');
    assert.match(app.root.innerHTML, /<h1>定时任务<\/h1>/);
    assert.doesNotMatch(app.root.innerHTML, /<h1>Agent 日程<\/h1>/);
  } finally { app.cleanup(); }
});
