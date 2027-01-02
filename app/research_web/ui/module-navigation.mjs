import { PRIMARY_NAVIGATION, QA_NAVIGATION, settingsSections, intelPrimaryTabs, intelTabs, assetTabs, activeAssetTab, marketTabs, logicTabs, simulationTabs, topicsTabs } from './navigation-catalog.mjs';
import { escapeHTML as e } from './markdown.mjs';
import { icon, hasIcon } from './icons.mjs';
import { safeLog } from './core.mjs';
import { canUseReportWorkflows } from './weekly-production.mjs';

export { PRIMARY_NAVIGATION, QA_NAVIGATION } from './navigation-catalog.mjs';
// Reject bad primary glyphs rather than silently falling back to a document.
const primaryGlyphs = [...PRIMARY_NAVIGATION.map(item => item.glyph), 'settings'];
if (new Set(primaryGlyphs).size !== primaryGlyphs.length || primaryGlyphs.some(name => !hasIcon(name))) {
  safeLog('primary_navigation_icons_invalid');
  throw new Error('primary_navigation_icons_invalid');
}

export function moduleKey(route = {}) {
  if (['qa', 'specialist'].includes(route.page)) return 'fingpt';
  if (route.page === 'skills' && route.capabilityView === 'plans') return 'skills';
  if (route.page === 'aihot') return 'intel';
  if (route.page === 'operations' || route.page === 'progress') return 'settings';
  if (route.page === 'workbench') return ['market', 'industry', 'documents', 'hot'].includes(route.section) ? 'intel' : route.section === 'etf-paper' ? 'simulation' : 'assets';
  return route.page || 'market';
}
export function moduleTitle(route) {
  const key = moduleKey(route);
  if (key === 'fingpt') return 'FinGPT';
  return [...PRIMARY_NAVIGATION, ...QA_NAVIGATION].find(item => item.page === key)?.title || ({overview:'总览',today:'总览',progress:'研发进展',settings:'设置',operations:'运行与用量',account:'账号',history:'研究历史'})[key] || '导航';
}

export function secondaryEntries(route = {}, { account = null, canManageNews = true, settingsSection = '', hotReady = false, aihotReady = false } = {}) {
  const key = moduleKey(route);
  let rows = [], selected = '';
  if (route.page === 'progress' || key === 'settings') {
    const settingsRows = settingsSections
      .filter(s => (!s.accountOnly || account) && (!s.adminOnly || account?.role === 'admin'))
      .map(s => [s.id, s.label, `#/settings/${s.id}`, s.group || '', s.icon || 'settings']);
    const requested = route.page === 'progress'
      ? 'progress'
      : route.page === 'operations'
        ? 'operations'
        : (settingsSection || route.settingsSection || 'general');
    selected = settingsRows.some(([id]) => id === requested) ? requested : 'general';
    settingsRows.push(['history', '活动历史', '#/history', '项目', 'history']);
    return settingsRows.map(([id, label, href, group, iconName]) => ({
      id,
      label,
      href,
      group,
      icon: iconName,
      active: id === selected,
    }));
  } else if (key === 'fingpt') {
    const stages = [
      'evidence',
      'coverage',
      'reproduction',
      'review',
      'backtest',
      'simulation',
      'improvement',
      'inbox',
      'controls',
    ];
    const draft = route.rsiDraft ? `&draft_id=${encodeURIComponent(route.rsiDraft)}` : '';
    rows = [
      ['ask', '新建研究', '#/fingpt?view=ask'],
      ['rsi-workbench', '策略研究', `#/fingpt?view=projects&rsi=evidence${draft}`],
    ];
    selected = route.clawView === 'projects' && stages.includes(route.rsiView) ? 'rsi-workbench' : 'ask';
  } else if (key === 'assets') {
    rows = assetTabs.map(row => [...row]);
    selected = activeAssetTab(route);
  } else if (key === 'intel') {
    const base = intelPrimaryTabs.map(row => [...row]);
    if (route.intelTab === 'hot' || route.section === 'hot') {
      base.push(['hot', '旧版热点洞察', '#/intel/hot']);
    }
    if (route.intelTab === 'signals') {
      base.push(['signals', '旧版机会与风险', '#/intel/signals']);
    }
    if (route.page === 'aihot') {
      base.push(['aihot', 'AI 资讯', '#/aihot/daily']);
    }
    rows = base;
    selected = route.page === 'aihot' ? 'aihot' : (route.intelTab || (route.section === 'hot' ? 'hot' : 'discovery'));
  } else if (key === 'market') {
    const view = route.marketView || 'dashboard';
    rows = marketTabs;
    selected = view;
  } else if (key === 'frameworks') {
    rows = logicTabs;
    selected = route.logicSubView || (route.frameworkSlug ? 'themes' : 'pulse');
  } else if (key === 'simulation') {
    const legacySimTabs = {
      'etf-legacy': ['etf-legacy', '旧版 ETF 模拟', '#/simulation/etf-legacy'],
      strategies: ['strategies', '策略验证', '#/simulation/strategies'],
      events: ['events', '事件与日历研究', '#/simulation/events'],
      scores: ['scores', '六维评分', '#/simulation/scores'],
    };
    rows = simulationTabs.map(row => [...row]);
    if (route.simulationView && Object.hasOwn(legacySimTabs, route.simulationView)) {
      rows.push(legacySimTabs[route.simulationView]);
    }
    selected = route.simulationView || 'macro';
  } else if (key === 'reports') {
    const allowed = canUseReportWorkflows(globalThis.__RWB_USER_ID__, account);
    rows = [
      ['team', '团队报告', '#/reports?view=team'],
      ['local', '本机报告', '#/reports?view=local'],
      ['templates', allowed ? '模板与规则' : '团队模板', '#/reports?view=templates'],
    ];
    if (allowed) {
      rows.unshift(['reports', '我的报告', '#/reports']);
      rows.push(['library', '观点复盘', '#/reports?view=library']);
    }
    selected = rows.some(([id]) => id === route.reportView) ? route.reportView : allowed ? 'reports' : 'local';
  } else if (key === 'topics') {
    rows = topicsTabs.map(row => [...row]);
    selected = route.topicSection || 'embeds';
  } else if (key === 'skills') {
    rows = [
      ['skill', '技能', '#/skills?kind=skill'],
      ['mine', '我的技能', '#/skills?kind=skill&view=mine'],
      ['connector', '连接器', '#/skills?kind=connector'],
      ['market', '添加 MCP', '#/skills?kind=connector&view=market'],
      ['connections', '连接状态', '#/skills?kind=connector&view=connections'],
    ];
    selected = ['mine', 'market', 'connections'].includes(route.capabilityView)
      ? route.capabilityView : route.capabilityKind;
  } else if (key === 'institute') {
    rows = [
      ['dashboard', '总览', '#/institute?section=dashboard'],
      ['chat', '团队对话', '#/institute?section=chat'],
      ['tasks', '任务工单', '#/institute?section=tasks'],
      ['projects', '研究项目', '#/institute?section=projects'],
      ['org', '组织架构', '#/institute?section=org'],
      ['agents', '研究员', '#/institute?section=agents'],
      ['skills', '技能池', '#/institute?section=skills'],
    ];
    selected = route.instituteSection || 'dashboard';
  } else if (key === 'overview' || key === 'today') {
    rows = [['overview', '总览', '#/overview']];
    selected = 'overview';
  } else if (key === 'history') {
    const mode = ['claw','fingpt'].includes(route.historyMode) ? `mode=${route.historyMode}&` : '';
    rows = [['active','研究',`#/history${mode?'?'+mode.slice(0,-1):''}`],['deleted','已删除',`#/history?${mode}view=deleted`]]; selected=route.historyView || 'active';
  } else {
    const definition = [...PRIMARY_NAVIGATION, ...QA_NAVIGATION].find(item=>item.page===key);
    rows = [[key,definition?.title || moduleTitle(route),definition?.href || '#/account']]; selected=key;
  }
  if (!rows.some(([id])=>id===selected)) selected=rows[0]?.[0];
  return rows.map(([id,label,href])=>({id,label,href,active:id===selected}));
}

export function renderModuleSidebar({ route = {}, collapsed = false, mobileOpen = false, account = globalThis.__RWB_ACCOUNT__, ...options } = {}) {
  if (route?.page === 'institute') {
    return '<aside id="module-secondary-navigation" class="sidebar secondary-sidebar module-sidebar collapsed" hidden inert aria-hidden="true"></aside>';
  }
  options.account = account;
  return `<aside id="module-secondary-navigation" class="sidebar secondary-sidebar module-sidebar ${collapsed?'collapsed':''} ${mobileOpen?'mobile-open':''}" aria-label="${e(moduleTitle(route))}子页面" ${collapsed&&!mobileOpen?'inert aria-hidden="true"':''}><header class="sidebar-top"><h2>${e(moduleTitle(route))}</h2><button type="button" class="icon-button sidebar-collapse" data-collapse-sidebar aria-label="收起二级导航" aria-controls="module-secondary-navigation" aria-expanded="true">${icon('sidebar')}</button></header><nav class="module-links" aria-label="${e(moduleTitle(route))}视图">${secondaryEntries(route, options).map(item=>`<a href="${e(item.href)}" ${item.active?'aria-current="page"':''}>${e(item.label)}</a>`).join('')}</nav></aside>`;
}

export function createModulePreferences({ storage, owner = () => globalThis.__RWB_USER_ID__ || 'single-user', logger = safeLog } = {}) {
  const memory = new Map();
  const key = module => `research-web.secondary-navigation.v1.${encodeURIComponent(String(owner()))}.${module}`;
  return {
    get(module) {
      const id = key(module);
      if (memory.has(id)) return memory.get(id);
      let value = false;
      try { value = JSON.parse((storage || globalThis.localStorage)?.getItem(id) || '{}')?.collapsed === true; }
      catch { logger('module_navigation_read_failed'); }
      memory.set(id,value); return value;
    },
    set(module, collapsed) {
      const id = key(module), value = collapsed === true; memory.set(id,value);
      try { (storage || globalThis.localStorage)?.setItem(id,JSON.stringify({collapsed:value})); }
      catch { logger('module_navigation_write_failed'); }
      logger('module_navigation_view_changed', { status: value?'collapsed':'expanded' });
    },
  };
}

// The secondary drawer is modal on narrow screens; the primary rail stays visible.
export function trapSecondaryFocus(event, root) {
  if (event.key !== 'Tab') return;
  const pane = root.querySelector('.secondary-sidebar.mobile-open');
  const nodes = [...(pane?.querySelectorAll('a[href],button:not(:disabled),input,select,summary,[tabindex="0"]') || [])].filter(node=>node.getClientRects().length && !node.closest('[inert]'));
  if (!nodes.length) return;
  const first=nodes[0],last=nodes.at(-1),active=pane.ownerDocument.activeElement;
  if (!pane.contains(active) || event.shiftKey&&active===first || !event.shiftKey&&active===last) { event.preventDefault(); (event.shiftKey?last:first).focus({preventScroll:true}); }
}

export function closesSecondaryDrawer(event) {
  const link = event.target.closest?.('.secondary-sidebar a[href]');
  return Boolean(link && link.getAttribute?.('href')?.startsWith('#/') && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && (event.button === undefined || event.button === 0));
}

export function focusModuleSelection(document) {
  const candidates = document.querySelectorAll('.secondary-sidebar [aria-current="page"], .topbar .sidebar-reopen, .topbar .menu-toggle');
  [...candidates].find(node=>node.getClientRects().length && !node.closest('[inert]'))?.focus({preventScroll:true});
}
