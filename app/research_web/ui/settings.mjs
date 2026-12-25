import { escapeHTML as e } from './markdown.mjs';
import { renderAppearancePicker } from './shell.mjs';
import { renderConnectionCenter, renderLocalIntegrationConsole, selectedConnectionId } from './connections.mjs';

export { settingsSections } from './navigation-catalog.mjs';
import { settingsSections } from './navigation-catalog.mjs';

const sectionIds = new Set(settingsSections.map((section) => section.id));
const adminSectionIds = new Set(settingsSections.filter((section) => section.adminOnly).map((section) => section.id));

export function resolveSettingsSection(route = {}, sources = [], account = null) {
  if (route.settingsSection === 'account' || route.page === 'account') {
    return account ? 'account' : 'general';
  }
  const requested = sectionIds.has(route.settingsSection) ? route.settingsSection : 'general';
  if (!account && settingsSections.some(item => item.id === requested && item.accountOnly)) return 'general';
  if (adminSectionIds.has(requested) && account?.role !== 'admin') return 'general';
  if (!route.legacySettingsConnection || !route.connectionId) return requested;
  const source = sources.find((item) => item?.id === route.connectionId);
  return source?.group === 'local' ? 'local' : 'data';
}

export function settingsConnectionId(hash, sources, section) {
  if (!['data', 'knowledge', 'local'].includes(section)) return '';
  return selectedConnectionId(hash, sources, section === 'local' ? 'local' : 'data');
}

export function settingsRefreshCatalogs(section) {
  if (section === 'model') return ['runtime', 'models'];
  if (section === 'data') return ['connections', 'integrations'];
  if (section === 'knowledge') return ['connections'];
  if (section === 'local') return ['localIntegrations', 'tabbit'];
  if (section === 'channels') return ['deliveryChannels'];
  if (section === 'chart') return [];
  return [];
}

function renderSettingsNavigation(activeSection, account) {
  return `<nav class="settings-navigation" aria-label="设置分类"><span class="settings-navigation-label">设置</span>${settingsSections.filter(section=>(!section.accountOnly||account)&&(!section.adminOnly||account?.role==='admin')).map((section) => `<a href="#/settings/${section.id}" class="settings-navigation-link ${section.id === activeSection ? 'active' : ''}" ${section.id === activeSection ? 'aria-current="page"' : ''}>${e(section.label)}</a>`).join('')}</nav>`;
}

function renderSettingsHeader(section) {
  const refreshLabel = ['data', 'local'].includes(section.id) ? '重新检测全部' : '刷新状态';
  return `<header class="settings-page-header"><div><p class="eyebrow">${e(section.eyebrow)}</p><h1>${e(section.label)}</h1><p class="muted">${e(section.description)}</p></div>${section.refreshable ? `<button class="button" type="button" data-refresh>${refreshLabel}</button>` : ''}</header>`;
}

export function modelConfigurationPayload(values, { clear = false } = {}) {
  const provider = String(values.get('provider') || '').trim();
  const model = String(values.get('model') || '').trim();
  if (!['deepseek-official', 'openai-compatible'].includes(provider) || !model) throw Error('请选择已支持服务并填写实际模型 ID');
  const payload = { provider, model };
  if (provider === 'openai-compatible') {
    payload.base_url = String(values.get('base_url') || '').trim();
    payload.protocol = 'openai-completions';
    payload.credential_mode = String(values.get('credential_mode') || 'api_key');
    if (!payload.base_url) throw Error('请填写不含认证信息的 base URL');
    if (payload.credential_mode === 'none') {
      if (clear) throw Error('无Key连接不执行凭据清除');
      return payload;
    }
  }
  if (clear) payload.clear_api_key = true;
  else { const key = String(values.get('api_key') || '').trim(); if (key) payload.api_key = key; }
  return payload;
}

export function syncModelForm(form, { clearKey = false, busy = false } = {}) {
  if (!form) return;
  form.querySelectorAll('input, select').forEach(input => { input.disabled = busy; });
  const compatible = form.querySelector('#provider').value === 'openai-compatible';
  const fields = form.querySelector('[data-compatible-settings]');
  fields.hidden = !compatible;
  fields.querySelectorAll('input, select').forEach(input => { input.disabled = busy || !compatible; });
  const keyless = compatible && form.querySelector('[name="credential_mode"]').value === 'none';
  const key = form.querySelector('#api-key');
  if (clearKey || keyless) key.value = '';
  key.disabled = busy || keyless;
  const clear = form.closest('section')?.querySelector('[data-model-clear]');
  if (clear) clear.disabled = busy || keyless;
}

export const appearanceFields = [
  { name: 'glass', label: '玻璃质感', choices: [['frosted', '磨砂'], ['solid', '不透明'], ['clear', '通透']] },
  { name: 'motion', label: '界面动效', choices: [['system', '跟随系统'], ['reduced', '减少动效']] },
  { name: 'density', label: '界面密度', choices: [['comfortable', '舒适'], ['compact', '紧凑']] },
];

function renderGeneralSettings() {
  return `<section class="settings-card appearance-settings">
    <h2>外观</h2>
    <p class="muted">偏好仅保存在此浏览器。</p>
    ${renderAppearancePicker()}
    <div class="appearance-preferences">${appearanceFields.map(({ name, label, choices }) =>
      `<label>${label}<select id="appearance-${name}" data-appearance-option="${name}">${choices.map(([value, title]) =>
        `<option value="${value}">${title}</option>`).join('')}</select></label>`).join('')}
    </div>
  </section>`;
}

function renderDocumentationSettings() {
  return '<section class="settings-card"><h2>项目文档</h2><p class="muted">快速开始、任务指南、接口参考、技能目录与 Paperclip 协作架构说明。</p><a class="button" href="/api/research/documentation/index.html" target="_blank" rel="noopener noreferrer">打开项目文档 ↗</a></section>';
}

function renderTabbitSettings(tabbit, busy, tabbitError = '') {
  const labels = {
    ready: '已就绪', disabled: '已关闭', launcher_missing: '缺少 CLI', browser_offline: '浏览器离线',
    unsupported_version: '版本过低', instance_selection_required: '请选择实例', error: '诊断失败',
  };
  const state = tabbit?.status || 'error';
  if (!tabbit) {
    const statusLine = tabbitError
      ? `<div class="notice danger" role="alert">${e(tabbitError)}</div>`
      : '<p class="muted" role="status">正在读取 Tabbit CLI 诊断状态…</p>';
    return `<section class="settings-card tabbit-settings"><div class="section-heading"><div><p class="eyebrow">浏览器自动化</p><h2>Tabbit CLI</h2></div><span class="badge danger">${e(labels.error)}</span></div><p class="muted">${tabbitError ? '诊断状态不可用' : '正在读取 Tabbit CLI 诊断…'}</p>${statusLine}<div class="button-row"><button class="button" type="button" data-tabbit-refresh ${busy ? 'disabled' : ''}>刷新诊断</button></div></section>`;
  }
  const instances = Array.isArray(tabbit.instances) ? tabbit.instances : [];
  const selected = tabbit.selected_instance || tabbit.instance_id || '';
  const saved = tabbit.saved_config || { browser_enabled: tabbit.browser_enabled !== false, web_fetch_enabled: tabbit.web_fetch_enabled === true };
  const applied = tabbit.applied_config || saved;
  const switchLabel = (value) => value ? '开启' : '关闭';
  const configTruth = `<div class="tabbit-config-truth"><p><strong>已保存配置</strong> · 浏览器自动化：${switchLabel(saved.browser_enabled)} · web_fetch：${switchLabel(saved.web_fetch_enabled)}</p><p><strong>Runtime 已应用</strong> · 浏览器自动化：${switchLabel(applied.browser_enabled)} · web_fetch：${switchLabel(applied.web_fetch_enabled)}</p></div>`;
  const instanceSelect = instances.length > 1 ? `<label>运行实例<select name="instance_id" required><option value="">请选择实例</option>${instances.map((item) => `<option value="${e(item.id)}" ${selected === item.id ? 'selected' : ''}>${e(item.name || item.id)} · ${item.online ? '在线' : '离线'} · ${e(item.id)}</option>`).join('')}</select></label>` : `<input type="hidden" name="instance_id" value="${e(selected)}">`;
  return `<section class="settings-card tabbit-settings"><div class="section-heading"><div><p class="eyebrow">浏览器自动化</p><h2>Tabbit CLI</h2></div><span class="badge ${state === 'ready' ? 'live' : 'danger'}">${e(labels[state] || labels.error)}</span></div><p class="muted">dsh-tabbit ${e(tabbit.plugin_version || '0.3.4')} · 浏览器 ${e(tabbit.browser_version || '未检测到')} · 在线实例 ${e(tabbit.online_instances ?? 0)}</p>${tabbitError ? `<div class="notice danger" role="alert">${e(tabbitError)}</div>` : ''}${configTruth}${tabbit.restart_required ? '<div class="notice warning" role="status">配置已保存，需在研究任务空闲后重启 Runtime 才会应用。</div>' : ''}<form id="tabbit-settings-form"><label class="switch-row"><span><strong>浏览器自动化</strong><small>允许 Agent 按任务使用 tabbit_browser；默认开启。</small></span><input type="checkbox" name="browser_enabled" ${saved.browser_enabled ? 'checked' : ''}></label><label class="switch-row"><span><strong>Tabbit 接管 web_fetch</strong><small>使用真实浏览器登录态获取网页；默认关闭，开启时浏览器自动化必须同时开启。</small></span><input type="checkbox" name="web_fetch_enabled" ${saved.web_fetch_enabled ? 'checked' : ''}></label>${instanceSelect}<div class="button-row"><button class="button primary" type="submit" ${busy ? 'disabled' : ''}>保存 Tabbit 配置</button><button class="button" type="button" data-tabbit-refresh ${busy ? 'disabled' : ''}>刷新诊断</button></div></form><p class="small muted">Research Workbench 不会下载或升级 Tabbit。缺少 CLI、浏览器离线或版本低于 1.9.0 时，请按 <a href="https://github.com/Tabbit-Browser/dsh-tabbit#readme" target="_blank" rel="noopener noreferrer">官方安装说明 ↗</a> 手动处理并重启 Tabbit。</p><p class="small muted">只读调用依赖调用方的 <code>read_only: true</code> 声明，并非对 Playwright 代码的静态证明；写操作会逐次请求原生审批。</p></section>`;
}

function renderSettingsBody(options) {
  if(options.section==='users')return '<div data-account-management-slot></div>';
  if(options.section==='hot')return options.hotHTML || '<p class="muted">热点设置读取中…</p>';
  const { section, runtime, tabbit, tabbitError = '', models, runtimeLabel, busy, modelFailures, connections, integrations, localIntegrations, localVerificationTarget, localCategory, officeConsentConfirmation, selectedConfiguration, migrationOpen, connectionDetailOpen, hash } = options;
  if (section === 'system') return '<section class="settings-card"><p role="alert">管理中心暂时不可用，请刷新页面。</p></section>';
  if (section === 'model') return '<section data-model-profiles-root><p class="muted" role="status">正在读取模型连接…</p></section>';
  if (section === 'local') {
    const tabbitVisible = !localCategory || ['all', 'browsers'].includes(localCategory);
    const tabbitItem = localIntegrations?.integration_status?.items?.find((item) => item.id === 'local:tabbit');
    const tabbitLabel = tabbitItem?.runtime_callable ? '可用' : tabbitItem?.bucket === 'system_fault' ? '已观察异常' : '待确认接入条件';
    const tabbitDetails = tabbitVisible ? `<details class="local-tabbit-details"><summary>Tabbit 浏览器 · ${tabbitLabel} · 设置与诊断</summary>${renderTabbitSettings(tabbit, busy, tabbitError)}</details>` : '';
    return `${renderLocalIntegrationConsole(localIntegrations, { busy, verificationTarget: localVerificationTarget, category: localCategory, officeConsentConfirmation, integrationSummary: localIntegrations?.integration_status?.summary })}${tabbitDetails}`;
  }
  if (section === 'data') {
    return '<div data-research-warehouse-root></div><div data-research-knowledge-root></div>' + renderConnectionCenter({
      connections,
      selectedId: settingsConnectionId(hash, connections?.sources || [], section),
      configuration: selectedConfiguration,
      migrationOpen,
      detailOpen: connectionDetailOpen,
      scope: 'data',
      busy,
    });
  }
  if (section === 'channels') return '<section class="settings-card"><h2>渠道与偏好</h2><p class="muted">集中管理外发交付渠道与账号级资产图表默认偏好。</p></section>';
  return (options.reactAppearance ? '<div data-workbench-appearance></div>' : renderGeneralSettings()) + renderDocumentationSettings();
}

export function renderSettingsPage(options = {}) {
  const sources = Array.isArray(options.connections?.sources) ? options.connections.sources : [];
  const section = resolveSettingsSection(options.route, sources, options.account);
  const definition = settingsSections.find((item) => item.id === section) || settingsSections[0];
  return `<div class="settings-layout">${renderSettingsNavigation(section, options.account)}<section class="settings-page" data-settings-section="${e(section)}">${section === 'model' ? '' : renderSettingsHeader(definition)}${renderSettingsBody({ ...options, section })}</section></div>`;
}
