/* Shared presentation metadata; routes and permissions remain authoritative. */
export const PRIMARY_NAVIGATION = [
  { page: 'fingpt', glyph: 'chat', title: '问答', name: 'FinGPT', href: '#/fingpt?view=ask' },
  { page: 'today', glyph: 'calendarClock', title: '今日', href: '#/today' },
  { page: 'market', glyph: 'globe', title: '市场', href: '#/market' },
  { page: 'assets', glyph: 'candles', title: '资产', href: '#/assets' },
  { page: 'intel', glyph: 'radar', title: '情报', href: '#/intel/discovery' },
  { page: 'frameworks', glyph: 'network', title: '逻辑', href: '#/frameworks' },
  { page: 'simulation', glyph: 'flask', title: '策略', href: '#/simulation/macro' },
  { page: 'reports', glyph: 'document', title: '报告', href: '#/reports' },
  { page: 'delivery', glyph: 'archive', title: '成果', href: '#/delivery' },
  { page: 'topics', glyph: 'layers', title: '专题', href: '#/topics' },
  { page: 'skills', glyph: 'grid', title: '能力', href: '#/skills' },
];

/**
 * R30.1C Primary IA consolidation metadata (backwards-compatible with PRIMARY_NAVIGATION):
 * 6 persistent core business workspaces + Capabilities + unified Management entry
 * + optional Today overview + pinable shortcuts.
 */
export const PRIMARY_IA_GROUPS = Object.freeze({
  coreBusinessPages: Object.freeze(['market', 'assets', 'intel', 'frameworks', 'simulation', 'reports']),
  extendedBusinessPages: Object.freeze(['fingpt', 'delivery', 'topics']),
  capabilitiesPage: 'skills',
  managementEntry: Object.freeze({
    page: 'settings',
    title: '管理中心',
    href: '#/settings/general',
    icon: 'settings',
    routes: Object.freeze([
      { id: 'general', label: '管理概览', href: '#/settings/general', icon: 'slidersHorizontal' },
      { id: 'data', label: '数据源与质量', href: '#/settings/data', icon: 'database' },
      { id: 'channels', label: '通知渠道', href: '#/settings/channels', icon: 'send' },
      { id: 'operations', label: '运行与用量', href: '#/settings/operations', icon: 'gauge' },
      { id: 'model', label: '模型服务', href: '#/settings/model', icon: 'cpu' },
    ]),
  }),
});

export const OPTIONAL_WORKSPACE_ROUTES = Object.freeze([
  Object.freeze({
    page: 'today',
    glyph: 'calendarClock',
    title: '今日',
    label: '今日总览',
    href: '#/today',
    optional: true,
  }),
]);

export const PINNABLE_SHORTCUT_CATALOG = Object.freeze([
  Object.freeze({ id: 'today', label: '今日总览', href: '#/today', icon: 'calendar', category: 'business' }),
  Object.freeze({ id: 'market', label: '市场全景', href: '#/market', icon: 'navMarket', category: 'business' }),
  Object.freeze({ id: 'assets', label: '自选终端', href: '#/assets', icon: 'navAssets', category: 'business' }),
  Object.freeze({ id: 'intel-discovery', label: '实时资讯', href: '#/intel/discovery', icon: 'navIntel', category: 'business' }),
  Object.freeze({ id: 'frameworks', label: '今日裁决', href: '#/frameworks', icon: 'navLogic', category: 'business' }),
  Object.freeze({ id: 'simulation-journal', label: '持仓与风控', href: '#/simulation/journal', icon: 'listChecks', category: 'business' }),
  Object.freeze({ id: 'reports', label: '报告工作台', href: '#/reports', icon: 'navReports', category: 'business' }),
  Object.freeze({ id: 'skills', label: '能力中心', href: '#/skills', icon: 'navCapability', category: 'capability' }),
  Object.freeze({ id: 'mgmt-data', label: '数据源与质量', href: '#/settings/data', icon: 'database', category: 'management' }),
  Object.freeze({ id: 'mgmt-channels', label: '通知渠道', href: '#/settings/channels', icon: 'send', category: 'management' }),
  Object.freeze({ id: 'mgmt-operations', label: '运行与用量', href: '#/settings/operations', icon: 'gauge', category: 'management' }),
  Object.freeze({ id: 'mgmt-model', label: '模型服务', href: '#/settings/model', icon: 'cpu', category: 'management' }),
  Object.freeze({ id: 'mgmt-general', label: '管理中心', href: '#/settings/general', icon: 'settings', category: 'management' }),
]);

export const QA_NAVIGATION = [];

export const settingsSections = Object.freeze([
  { id: 'general', label: '通用', group: '', icon: 'slidersHorizontal', eyebrow: 'GENERAL', description: '管理本机运行状态、项目文档入口与账号授权。' },
  { id: 'appearance', label: '外观', group: '', icon: 'palette', eyebrow: 'APPEARANCE', description: '自定义主题模式、玻璃质感、界面密度、字体缩放与动效偏好。' },
  { id: 'chart', label: '图表偏好', group: '', icon: 'candles', eyebrow: 'CHART PREFERENCES', description: '管理资产 K 线默认副图、指标计算参数与筹码分布估算参数。' },
  { id: 'users', label: '用户管理', group: '', icon: 'user', eyebrow: 'USER MANAGEMENT', description: '邀请用户，并管理账号和研究实例。', adminOnly: true },
  { id: 'security', label: '安全与审计', group: '', icon: 'shield', eyebrow: 'SECURITY & AUDIT', description: '查看封禁、异常登录与审计事件。', adminOnly: true },
  { id: 'data', label: '数据源', group: '连接与数据', icon: 'database', eyebrow: 'DATA CONNECTIONS', description: '管理专业数据源、API 数据源与公开来源。', refreshable: true },
  { id: 'knowledge', label: '知识库与数据仓', group: '连接与数据', icon: 'book', eyebrow: 'KNOWLEDGE & STORAGE', description: '管理 WeKnora 研报知识库、本地研究数据仓库与外部 MySQL 连接。' },
  { id: 'channels', label: '通知渠道', group: '连接与数据', icon: 'send', eyebrow: 'NOTIFICATION CHANNELS', description: '管理飞书、企业微信、钉钉、邮件与签名 Webhook 外发通知渠道。', refreshable: true },
  { id: 'local', label: '本机应用', group: '连接与数据', icon: 'plug', eyebrow: 'LOCAL APPS', description: '诊断当前服务设备上的 Office、浏览器与本机自动化能力。', refreshable: true },
  { id: 'hot', label: '热点与事件', group: '连接与数据', icon: 'flame', eyebrow: 'HOT EVENTS', description: '配置持续采集、事件与频道的独立服务。' },
  { id: 'model', label: '模型服务', group: '运行时与协作', icon: 'cpu', eyebrow: 'MODEL & RUNTIME', description: '管理页面内轻量 AI 辅助模型服务商与默认模型。', refreshable: true },
  { id: 'operations', label: '运行与用量', group: '运行时与协作', icon: 'gauge', eyebrow: 'OPERATIONS & USAGE', description: '查看本机服务健康、DataHub 缓存与本地存储占用。' },
  { id: 'agents', label: '外部 Agent', group: '运行时与协作', icon: 'robot', eyebrow: 'EXTERNAL AGENTS', description: '管理可接入的外部 Agent、默认 Agent 与连接探测。' },
  { id: 'plugins', label: '插件与沙箱', group: '运行时与协作', icon: 'grid', eyebrow: 'PLUGINS & SANDBOX', description: '导入固定版本扩展包，逐项审核权限、指纹与沙箱状态。' },
  { id: 'progress', label: '研发进展', group: '项目', icon: 'milestones', eyebrow: 'PRODUCT PROGRESS', description: '查看项目研发里程碑概览与更新日志。' },
  { id: 'legacy', label: '历史归档', group: '项目', icon: 'archive', eyebrow: 'LEGACY ARCHIVE', description: '集中收纳已退出主流程的旧版工作区与历史记录入口，仅作归档回看与兼容保留。' },
]);

export const intelTabs = [
  ['timeline', '财经日历'],
];

export const intelPrimaryTabs = [
  ['discovery', '实时资讯', '#/intel/discovery'],
  ['search', '研究洞察', '#/intel/search'],
  ['chain', '产业图谱', '#/intel/chain'],
  ['timeline', '财经日历', '#/intel/timeline'],
];

export const assetTabs = [
  ['search', '全市场看盘', '#/assets/search'],
  ['assets', '自选终端', '#/assets'],
  ['indexes', '指数', '#/assets/indexes'],
  ['funds', '基金', '#/assets/funds'],
  ['bonds', '债券', '#/assets/bonds'],
];
export function activeAssetTab(route = {}) {
  if (['indexes', 'funds', 'bonds'].includes(route.section)) return route.section;
  return route.landingMode === 'search' ? 'search' : 'assets';
}
export function renderAssetTabs(active) {
  return `<nav class="workbench-tabs" aria-label="资产观察视图">${assetTabs.map(([id, title, href]) => `<a href="${href}" class="${id === active ? 'active' : ''}" ${id === active ? 'aria-current="page"' : ''}>${title}</a>`).join('')}</nav>`;
}

export const marketTabs = [
  ['dashboard', '市场全景', '#/market'],
  ['ranking', '综合排名', '#/market?view=ranking'],
  ['sectors', '板块与情绪', '#/market?view=sectors'],
];

export const cockpitMarketTab = ['cockpit', '框架与轮动', '#/simulation/cockpit'];

export const logicTabs = [
  ['pulse', '今日裁决', '#/frameworks'],
  ['themes', '主线图谱', '#/frameworks/themes'],
  ['entities', '标的库', '#/frameworks/entities'],
];

export const simulationTabs = [
  ['macro', '宏观与配置', '#/simulation/macro'],
  ['cockpit', '框架与轮动', '#/simulation/cockpit'],
  ['journal', '持仓与风控', '#/simulation/journal'],
  ['etf', 'ETF 组合模拟', '#/simulation/etf'],
  ['methods', '方法论', '#/simulation/methods'],
];

export const topicsTabs = [
  ['embeds', '研究看板', '#/topics'],
];
