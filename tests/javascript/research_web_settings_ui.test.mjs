import assert from 'node:assert/strict';
import test from 'node:test';
import { apply as registerResearchTools } from '../../app/research_web/runtime/research-tools.mjs';

import { renderModelProfileList, renderModelProfileForm } from '../../app/research_web/ui/model-settings.mjs';
import { parseRoute } from '../../app/research_web/ui/core.mjs';
import {
  renderSettingsPage,
  resolveSettingsSection,
  settingsConnectionId,
  settingsRefreshCatalogs,
  settingsSections,
} from '../../app/research_web/ui/settings.mjs';

const groups = [
  { id: 'professional', label: '专业数据源', source_ids: ['wind', 'mysql'] },
  { id: 'api', label: 'API 数据源', source_ids: ['tavily'] },
  { id: 'public', label: '公开来源', source_ids: ['cls'] },
  { id: 'local', label: '本机集成', source_ids: ['local_cache'] },
];

const sources = [
  { id: 'wind', name: 'Wind', group: 'professional', auth_type: 'local', integration_completed: true, actions: ['probe'] },
  { id: 'mysql', name: 'MySQL', group: 'professional', auth_type: 'account', configuration_supported: true, actions: ['probe'] },
  { id: 'tavily', name: 'Tavily', group: 'api', auth_type: 'api_key', configuration_supported: true, actions: ['probe'] },
  { id: 'cls', name: '财联社', group: 'public', auth_type: 'none', integration_completed: true, actions: ['probe'] },
  { id: 'local_cache', name: 'Excel 与本机工作流', group: 'local', auth_type: 'local', integration_completed: true, actions: ['probe'] },
];

const connections = {
  groups,
  sources,
  platform: {
    excel_automation: { status: 'available', label: 'Excel 自动化' },
    wind_excel: { status: 'unverified', label: 'Wind 插件' },
    ifind_excel: { status: 'unverified', label: 'iFinD 插件' },
    report_workflow: { status: 'unverified', label: '报告工作流' },
  },
  migration: { available: true, targets: ['tavily'], conflicts: [] },
};

const localIntegrations = {
  service: { online: true, label: '本机服务在线' },
  summary: { available: 1, needs_attention: 1, total: 2 },
  categories: [
    { id: 'local_service', label: '本机服务', item_ids: ['research_web_service'] },
    { id: 'office', label: 'Office 与金融插件', item_ids: ['excel_app'] },
  ],
  items: [
    { id: 'research_web_service', category: 'local_service', label: 'Research Web 本机服务', discovery: '已发现', authorization: '无需授权', verification: '已验证', callable: true, status: '可用', message: '服务在线', detail: '', capabilities: [], actions: [], last_checked_at: '2026-09-10T00:00:00Z' },
    { id: 'excel_app', category: 'office', label: 'Microsoft Excel 应用', discovery: '已发现', authorization: '无需授权', verification: '待验证', callable: false, status: '待验证', message: '已发现应用', detail: '尚未真实调用', capabilities: [], actions: [], last_checked_at: '2026-09-10T00:00:00Z' },
  ],
};

const baseOptions = {
  runtime: { connected: true, provider: 'openai', model: 'gpt', version: '1', owned_runtime: true },
  models: [{ id: 'gpt', provider: 'openai' }],
  runtimeLabel: 'DSH 已连接',
  busy: false,
  modelFailures: [],
  connections,
  localIntegrations,
  selectedConfiguration: {},
  migrationOpen: false,
  tabbit: { status: 'ready', browser_enabled: false, web_fetch_enabled: false, saved_config: { browser_enabled: false, web_fetch_enabled: false, instance_id: null }, applied_config: { browser_enabled: true, web_fetch_enabled: false, instance_id: null }, restart_required: true, plugin_version: '0.3.4', browser_version: '1.13.23', online_instances: 1, selected_instance: 'ABCDEF0123456789', instances: [] },
};

test('model settings mounts provider workspace and keeps original form selectors in the editor', () => {
  const html = renderSettingsPage({ ...baseOptions, route: parseRoute('#/settings/model') });
  assert.match(html, /data-model-profiles-root/);
  assert.doesNotMatch(html, /DSH 与模型配置|MODEL SERVICE/);
  const form = renderModelProfileForm({item:{provider:'deepseek-official',model:'deepseek-flash',name:'DeepSeek'},runtime:{owned_runtime:true}});
  assert.match(form, /id="provider"[^>]*name="provider"/);
  assert.match(form, /value="deepseek-official"/);
  assert.match(form, /data-model-clear/);
  assert.match(form, /data-model-test/);
  assert.match(form, /提交即清空，不回填/);
});

test('research preset mounting only accesses declared DSH services', () => {
  const tools = [];
  const ctx = new Proxy({ tools: { register(tool) { tools.push(tool); } }, logger: { info() {}, warn() {}, error() {} } }, {
    get(target, key) {
      if (key === 'spawnProcess') throw new Error('cannot get property spawnProcess without inject');
      return target[key];
    },
  });
  registerResearchTools(ctx, { python: '/python', runnerPath: '/runner', researchRoot: '/research' });
  assert.ok(tools.some((tool) => tool.name === 'research_run_script'));
});

test('settings hash contract covers five canonical sections and safe fallbacks', () => {
  assert.deepEqual(parseRoute('#/settings'), { page: 'settings', sessionId: null, settingsSection: 'general' });
  for (const section of settingsSections) {
    assert.deepEqual(parseRoute(`#/settings/${section.id}`), { page: 'settings', sessionId: null, settingsSection: section.id });
  }
  assert.deepEqual(parseRoute('#/settings/unknown'), { page: 'settings', sessionId: null, settingsSection: 'general', settingsSectionFallback: true });
  assert.deepEqual(parseRoute('#/settings/data/extra'), { page: 'settings', sessionId: null, settingsSection: 'general', settingsSectionFallback: true });
  assert.deepEqual(parseRoute('#/settings/%2e%2e?connection=%3Ctoken%3E'), { page: 'settings', sessionId: null, settingsSection: 'general', settingsSectionFallback: true });
});

test('legacy connection links select the compatible data or local section', () => {
  const remote = parseRoute('#/settings?connection=mysql');
  const local = parseRoute('#/settings?connection=local_cache');
  assert.equal(resolveSettingsSection(remote, sources), 'data');
  assert.equal(resolveSettingsSection(local, sources), 'local');
  assert.equal(settingsConnectionId('#/settings?connection=mysql', sources, 'data'), 'mysql');
  assert.equal(settingsConnectionId('#/settings?connection=local_cache', sources, 'local'), 'local_cache');
});

test('settings renders exactly one active body and marks one category current', () => {
  const signatures = {
    general: 'appearance-picker',
    model: 'data-model-profiles-root',
    data: 'data-connection-scope="data"',
    local: 'data-local-integrations-console',
  };
  for (const section of Object.keys(signatures)) {
    const html = renderSettingsPage({ ...baseOptions, route: parseRoute(`#/settings/${section}`), hash: `#/settings/${section}` });
    assert.equal((html.match(/aria-current="page"/g) || []).length, 1, section);
    assert.match(html, new RegExp(`data-settings-section="${section}"`));
    assert.match(html, new RegExp(signatures[section]));
    if (section === 'general') {
      assert.match(html, /\/api\/research\/documentation\/index\.html/);
      assert.doesNotMatch(html, /href="#\/settings\/docs"/);
    }
    for (const [other, signature] of Object.entries(signatures)) {
      if (other !== section) assert.doesNotMatch(html, new RegExp(signature), `${section} must not render ${other}`);
    }
  }
  const legacyDocsHtml = renderSettingsPage({ ...baseOptions, route: parseRoute('#/settings/docs'), hash: '#/settings/docs' });
  assert.match(legacyDocsHtml, /data-settings-section="general"/);
  assert.match(legacyDocsHtml, /\/api\/research\/documentation\/index\.html/);
});

test('only live settings sections render scoped refresh controls', () => {
  assert.deepEqual(settingsRefreshCatalogs('model'), ['runtime', 'models']);
  assert.deepEqual(settingsRefreshCatalogs('data'), ['connections', 'integrations']);
  assert.deepEqual(settingsRefreshCatalogs('local'), ['localIntegrations', 'tabbit']);
  assert.deepEqual(settingsRefreshCatalogs('general'), []);
  assert.deepEqual(settingsRefreshCatalogs('docs'), []);
  assert.match(renderModelProfileList(), /data-refresh/);
  for (const section of ['data', 'local']) {
    const html = renderSettingsPage({ ...baseOptions, route: parseRoute(`#/settings/${section}`), hash: `#/settings/${section}` });
    assert.match(html, /data-refresh/);
  }
  for (const section of ['data', 'local']) {
    const html = renderSettingsPage({ ...baseOptions, route: parseRoute(`#/settings/${section}`), hash: `#/settings/${section}` });
    assert.match(html, /data-refresh[^>]*>重新检测全部</);
  }
  for (const section of ['general', 'docs']) {
    const html = renderSettingsPage({ ...baseOptions, route: parseRoute(`#/settings/${section}`), hash: `#/settings/${section}` });
    assert.doesNotMatch(html, /data-refresh/);
  }
});

test('local settings exposes independent Tabbit switches, health, and manual installation guidance', () => {
  const html = renderSettingsPage({ ...baseOptions, route: parseRoute('#/settings/local'), hash: '#/settings/local' });
  assert.match(html, /id="tabbit-settings-form"/);
  assert.doesNotMatch(html, /name="browser_enabled"[^>]*checked/);
  assert.match(html, /name="web_fetch_enabled"/);
  assert.match(html, /dsh-tabbit 0\.3\.4/);
  assert.match(html, /官方安装说明/);
  assert.match(html, /已保存配置[^]*浏览器自动化：关闭/);
  assert.match(html, /Runtime 已应用[^]*浏览器自动化：开启/);
});

test('data and local pages never mix source groups', () => {
  const data = renderSettingsPage({ ...baseOptions, route: parseRoute('#/settings/data'), hash: '#/settings/data?connection=wind' });
  assert.match(data, /data-connection-select="wind"/);
  assert.doesNotMatch(data, /data-connection-select="local_cache"/);

  const local = renderSettingsPage({ ...baseOptions, route: parseRoute('#/settings/local'), hash: '#/settings/local?connection=local_cache' });
  assert.match(local, /data-local-integrations-console/);
  assert.doesNotMatch(local, /data-selected-connection="local_cache"|data-connection-select=/);
  assert.doesNotMatch(local, /data-connection-select="wind"/);
  assert.equal((local.match(/<h1>本机应用<\/h1>/g) || []).length, 1);
  assert.match(local, /诊断当前服务设备上的 Office、浏览器与本机自动化能力/);
});

test('local settings forwards busy state to the environment probe action', () => {
  const html = renderSettingsPage({ ...baseOptions, busy: true, route: parseRoute('#/settings/local'), hash: '#/settings/local' });
  assert.match(html, /data-local-integrations-probe[^>]*disabled[^>]*aria-busy="true"[^>]*>检测中…/);
});

test('settings navigation and responsive CSS keep desktop rail and 44px mobile tabs', async () => {
  const { readFile } = await import('node:fs/promises');
  const css = await readFile(new URL('../../app/research_web/ui/appearance.css', import.meta.url), 'utf8');
  assert.match(css, /\.settings-layout\s*\{[^}]*grid-template-columns:\s*12\.5rem minmax\(0, 1fr\)/);
  assert.match(css, /@media \(max-width:\s*47\.5rem\)[\s\S]*?\.settings-navigation\s*\{[^}]*display:\s*flex/);
  assert.match(css, /\.settings-navigation-link\s*\{[^}]*min-height:\s*2\.75rem/);
  assert.match(css, /\.local-diagnosis-action \.button\s*\{[^}]*min-height:\s*2\.75rem/);
  assert.match(css, /@media \(max-width:\s*53\.75rem\)[\s\S]*?\.local-check-row\s*\{[^}]*grid-template-columns:\s*1fr/);
  assert.match(css, /@media \(prefers-reduced-motion:\s*reduce\)/);
});

test('compatible keyless payload never reads a disabled key or targets the original provider', async () => {
  const { modelConfigurationPayload } = await import('../../app/research_web/ui/settings.mjs');
  const values = new Map([['provider', 'openai-compatible'], ['model', 'local-test'], ['base_url', 'http://127.0.0.1:11434/v1'], ['credential_mode', 'none']]);
  const payload = modelConfigurationPayload(values);
  assert.equal(payload.provider, 'openai-compatible');
  assert.equal(payload.credential_mode, 'none');
  assert.equal(Object.hasOwn(payload, 'api_key'), false);
});


test('Office category does not show browser configuration and all keeps it folded', () => {
  const office = renderSettingsPage({...baseOptions, route: parseRoute('#/settings/local'), hash: '#/settings/local', localCategory: 'office'});
  assert.doesNotMatch(office, /id="tabbit-settings-form"/);
  const all = renderSettingsPage({...baseOptions, route: parseRoute('#/settings/local'), hash: '#/settings/local', localCategory: 'all'});
  assert.match(all, /<details class="local-tabbit-details">/);
  assert.match(all, /id="tabbit-settings-form"/);
});
