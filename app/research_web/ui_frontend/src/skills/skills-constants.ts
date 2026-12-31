import type { Tone } from '../components';
import { sanitizeHref } from '../workspace-utils';
import type {
  CapabilityWorkspaceEntry,
  SkillsKindFilter,
  SkillsViewFilter,
  WorkspaceNoticeTone,
} from '../workspace-types';

export const KIND_TABS: Array<{ id: 'skill' | 'connector' | 'plugin'; label: string }> = [
  { id: 'skill', label: '技能' },
  { id: 'connector', label: '连接器' },
  { id: 'plugin', label: '插件' },
];

export const KIND_LABELS: Record<SkillsKindFilter, string> = {
  skill: '技能',
  connector: '连接器',
  plugin: '插件',
  method: '研究方法',
  workflow: '步骤模板',
  tool: '工具',
  data: '数据能力',
};

export const SUBVIEWS: Record<'skill' | 'connector' | 'plugin', Array<{ id: SkillsViewFilter; label: string }>> = {
  skill: [
    { id: 'library', label: '全部技能' },
    { id: 'mine', label: '我的技能' },
  ],
  connector: [
    { id: 'library', label: '全部连接器' },
    { id: 'market', label: '添加 MCP' },
    { id: 'connections', label: '连接状态' },
  ],
  plugin: [],
};

export const DATA_LABELS: Record<string, string> = {
  ready: '已接入',
  blocked_config: '待配置',
  blocked_dependency: '缺少依赖',
  disabled: '未接入',
  error: '接入异常',
  untested: '未检测',
  checking: '检测中',
  healthy: '健康',
  degraded: '降级',
  unavailable: '不可用',
  none: '无需鉴权',
  api_key: 'API Key',
  account: '账号授权',
  terminal: '本机终端',
  local: '本地数据',
  formal: '正式来源',
  datahub: '当前 DataHub',
  legacy: '旧适配器',
};

export const STEP_TYPES = ['取数', '刷新底稿', '检索', '分析', '段落', '图表', '表格', '文件组装', '交付检查'];

export function primaryKind(kind: SkillsKindFilter): 'skill' | 'connector' | 'plugin' {
  if (kind === 'method' || kind === 'workflow') return 'skill';
  if (kind === 'tool' || kind === 'data') return 'connector';
  return kind === 'connector' || kind === 'plugin' ? kind : 'skill';
}

export function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

export function entryIconName(kind: SkillsKindFilter, id: string): string {
  if (kind === 'tool') return 'grid';
  if (kind === 'workflow') return 'layers';
  if (kind === 'data') return 'database';
  if (id === 'company-research') return 'company';
  if (id === 'industry-research') return 'industry';
  if (id === 'fund-evaluation') return 'chart';
  return 'document';
}

export function skillHash(kind: SkillsKindFilter, view: SkillsViewFilter): string {
  const safeKind = primaryKind(kind);
  const params = new URLSearchParams({ kind: safeKind });
  if (kind !== safeKind && ['method', 'workflow', 'tool', 'data'].includes(kind)) {
    params.set('kind', kind);
  }
  if (view !== 'library') params.set('view', view);
  return `#/skills?${params.toString()}`;
}

export const SKILL_USAGE_STORAGE_KEY = 'rwb.skill_usage.v1';

export interface SkillUsageRecord {
  count?: number;
  lastUsedAt?: number;
  pinned?: boolean;
}

export function readSkillUsageMap(): Record<string, SkillUsageRecord> {
  if (typeof window === 'undefined' || !window.localStorage) return {};
  try {
    const raw = JSON.parse(window.localStorage.getItem(SKILL_USAGE_STORAGE_KEY) || '{}');
    return raw && typeof raw === 'object' ? (raw as Record<string, SkillUsageRecord>) : {};
  } catch {
    return {};
  }
}

export function writeSkillUsageMap(map: Record<string, SkillUsageRecord>) {
  if (typeof window === 'undefined' || !window.localStorage) return;
  try {
    window.localStorage.setItem(SKILL_USAGE_STORAGE_KEY, JSON.stringify(map));
  } catch {
    /* ignore storage errors */
  }
}

export function parseExampleArguments(exampleText: string): Record<string, unknown> {
  if (!exampleText) return {};
  const trimmed = exampleText.trim();
  const candidates = [trimmed];
  const braceMatch = trimmed.match(/\{[\s\S]*\}/);
  if (braceMatch && braceMatch[0] !== trimmed) candidates.push(braceMatch[0]);
  for (const candidate of candidates) {
    try {
      const parsed = JSON.parse(candidate);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        const obj =
          parsed.arguments && typeof parsed.arguments === 'object' && !Array.isArray(parsed.arguments)
            ? (parsed.arguments as Record<string, unknown>)
            : (parsed as Record<string, unknown>);
        const clean: Record<string, unknown> = {};
        for (const [k, v] of Object.entries(obj)) {
          if (k !== 'request_id') clean[k] = v;
        }
        return clean;
      }
    } catch {
      /* continue */
    }
  }
  return {};
}

export function buildSchemaExampleJson(schema?: Record<string, unknown>): string {
  const props =
    schema && typeof schema.properties === 'object' && schema.properties
      ? (schema.properties as Record<string, { type?: string; default?: unknown }>)
      : null;
  if (!props || !Object.keys(props).length) return '{}';
  const sample: Record<string, unknown> = {};
  for (const [key, def] of Object.entries(props)) {
    if (key === 'request_id') continue;
    if (def?.default !== undefined) {
      sample[key] = def.default;
    } else if (def?.type === 'integer' || def?.type === 'number') {
      sample[key] = 10;
    } else if (def?.type === 'boolean') {
      sample[key] = false;
    } else if (def?.type === 'array') {
      sample[key] = [];
    } else if (def?.type === 'object') {
      sample[key] = {};
    } else {
      sample[key] = '';
    }
  }
  return JSON.stringify(sample, null, 2);
}

export function formatRelativeAge(iso?: string): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  return `${Math.floor(diffSec / 86400)} 天前`;
}

export function coerceDebugFieldValue(raw: string, typeHint: string): unknown {
  const trimmed = raw.trim();
  const low = (typeHint || '').toLowerCase();
  if (low.includes('bool')) {
    return trimmed === 'true' || trimmed === '1';
  }
  if (low.includes('int') || low.includes('num') || low.includes('float')) {
    const n = Number(trimmed);
    return Number.isFinite(n) ? n : trimmed;
  }
  if (low.includes('array') || low.includes('list') || low.includes('object') || low.includes('dict')) {
    try {
      return JSON.parse(trimmed);
    } catch {
      return low.includes('array') || low.includes('list')
        ? trimmed.split(',').map((s) => s.trim()).filter(Boolean)
        : trimmed;
    }
  }
  return trimmed;
}

export interface ToolLiveDebugResult {
  ok: boolean;
  source: string;
  latencyMs: number;
  cacheHit: boolean;
  rowCount: number;
  rows: Array<Record<string, unknown>>;
  raw: unknown;
  limitations: string[];
  exportUrl: string | null;
  errorMessage: string;
  at: string;
}

export interface ToolLiveTelemetry {
  lastSource: string;
  lastStatus: string;
  lastLatencyMs: number;
  lastCacheHit: boolean;
  lastAt: string;
}

export interface InstituteGroupMeta {
  id: string;
  name: string;
  shortName: string;
  division: 'macro_5' | 'industry_6' | 'foundation';
  divisionLabel: string;
  description: string;
}

export const INSTITUTE_GROUPS_CATALOG: InstituteGroupMeta[] = [
  { id: 'macro', name: '宏观经济', shortName: '宏观经济', division: 'macro_5', divisionLabel: '总量研究', description: '经济增长、通胀（CPI/PPI）、财政与货币政策、社融流动性与跨资产宏观传导。' },
  { id: 'geopolitics', name: '地缘政治与政策', shortName: '地缘与政策', division: 'macro_5', divisionLabel: '总量研究', description: '全球地缘冲突、大国博弈、关税制裁、选举与国内政策定调及事件时间线传导。' },
  { id: 'strategy', name: '策略研究', shortName: '策略研究', division: 'macro_5', divisionLabel: '总量研究', description: '大盘择时、ERP、风格轮动、行业景气与拥挤度比较、市场心理与预期差定价。' },
  { id: 'fixed_income', name: '固定收益', shortName: '固定收益', division: 'macro_5', divisionLabel: '总量研究', description: '利率债收益率曲线、资金面、利率均线择时、信用债排雷与可转债研究。' },
  { id: 'quant', name: '金工量化', shortName: '金工量化', division: 'macro_5', divisionLabel: '总量研究', description: '多因子研究、形态学/缠论择时、公募基金评价、持仓穿透、组合重合度与 ETF 资金流。' },
  { id: 'tech', name: '大科技（TMT）', shortName: '大科技', division: 'industry_6', divisionLabel: '产业研究', description: '电子行业、信息技术、通信、文化传媒及 AI 产业链。' },
  { id: 'manufacturing', name: '大制造与新能源', shortName: '制造与新能源', division: 'industry_6', divisionLabel: '产业研究', description: '机械设备、电气电力新能源、汽车零配、国防军工与机器人。' },
  { id: 'consumer', name: '大消费', shortName: '大消费', division: 'industry_6', divisionLabel: '产业研究', description: '食品饮料、家用电器、农林牧渔、纺织服装、造纸轻工、商业贸易、餐旅服劳。' },
  { id: 'healthcare', name: '医药保健', shortName: '医药保健', division: 'industry_6', divisionLabel: '产业研究', description: '化学原料药、化学制剂、中药、医疗器械、生物制品、医药流通与医疗服务。' },
  { id: 'energy_materials', name: '能源材料与基建公用', shortName: '能源与基建', division: 'industry_6', divisionLabel: '产业研究', description: '煤炭开采、石油化工、基础化工、黑色金属、有色金属、建筑材料、公用事业与交运物流。' },
  { id: 'financials', name: '大金融与地产', shortName: '金融与地产', division: 'industry_6', divisionLabel: '产业研究', description: '银行、非银金融（证券/保险/其他金融）与房地产。' },
  { id: 'common', name: '公共研究底座', shortName: '公共底座', division: 'foundation', divisionLabel: '底座与视角', description: '跨组通用的公司财报、行业通用研究、卖方研报脱水、上传资料精读与框架补证。' },
  { id: 'investors_cn', name: '国内大师', shortName: '国内大师', division: 'foundation', divisionLabel: '底座与视角', description: '中国本土及华人买方投资大师的公开方法论视角，可叠加于各组结论交叉审视。' },
  { id: 'investors_global', name: '国外大师', shortName: '国外大师', division: 'foundation', divisionLabel: '底座与视角', description: '海外经典买方投资大师的公开方法论视角，可叠加于各组结论交叉审视。' },
];

export const INSTITUTE_GROUP_BY_ID = new Map(INSTITUTE_GROUPS_CATALOG.map((g) => [g.id, g]));

export const DOMESTIC_INVESTOR_IDS = new Set([
  'dan-bin-perspective',
  'deng-xiaofeng-perspective',
  'duan-yongping-perspective',
  'feng-liu-perspective',
  'jiang-jinzhi-perspective',
  'li-lu-perspective',
  'qiu-guolu-perspective',
  'zhang-lei-perspective',
  'zhou-jintao-perspective',
]);

export function isDomesticInvestor(item: CapabilityWorkspaceEntry): boolean {
  const id = (item.id || '').toLowerCase();
  if (DOMESTIC_INVESTOR_IDS.has(id)) return true;
  const hay = `${item.id} ${item.name}`;
  return /但斌|邓晓峰|段永平|冯柳|蒋锦志|李录|邱国鹭|张磊|周金涛|林园|王国斌|傅鹏博|董承非|周应波|朱少醒|张坤/.test(hay);
}

export function resolveEntryInstituteGroup(item: CapabilityWorkspaceEntry): string {
  const direct = (item.instituteGroup || '').trim();
  if (direct === 'investors') {
    return isDomesticInvestor(item) ? 'investors_cn' : 'investors_global';
  }
  if (direct && INSTITUTE_GROUP_BY_ID.has(direct)) return direct;
  const hay = `${item.name} ${item.category} ${item.id}`.toLowerCase();
  if (/宏观|macro|流动性|通胀/.test(hay)) return 'macro';
  if (/地缘|政策|事件|geopolit/.test(hay)) return 'geopolitics';
  if (/策略|市场|择时|情绪|轮动|erp|心理|拥挤/.test(hay)) return 'strategy';
  if (/固收|债券|利率|信用|可转债|fixed/.test(hay)) return 'fixed_income';
  if (/量化|因子|基金|缠论|etf|组合|quant/.test(hay)) return 'quant';
  if (/大师|perspective|巴菲特|芒格|达利欧|霍华德|彼得林奇|费雪|索罗斯|克拉曼|但斌|邓晓峰|段永平|冯柳|蒋锦志|李录|邱国鹭|张磊|周金涛/.test(hay)) {
    return isDomesticInvestor(item) ? 'investors_cn' : 'investors_global';
  }
  return 'common';
}

export interface DataDomainMeta {
  id: string;
  name: string;
  division: 'assets' | 'research';
}

export const DATAHUB_DOMAINS_CATALOG: DataDomainMeta[] = [
  { id: 'stock_data', name: '股票数据', division: 'assets' },
  { id: 'fund_data', name: '基金数据', division: 'assets' },
  { id: 'index_data', name: '指数与板块', division: 'assets' },
  { id: 'bond_data', name: '债券数据', division: 'assets' },
  { id: 'financial_docs', name: '公告、资讯与研报', division: 'research' },
  { id: 'economic_data', name: '宏观与配置数据', division: 'research' },
  { id: 'analytics_data', name: '通用结构化取数', division: 'research' },
  { id: 'derivatives_data', name: '衍生品与大宗商品', division: 'assets' },
  { id: 'industry_alt_data', name: '产业链与另类数据', division: 'research' },
  { id: 'quant_factor_data', name: '量化因子与风险模型', division: 'research' },
];

export const DATAHUB_DOMAIN_BY_ID = new Map(DATAHUB_DOMAINS_CATALOG.map((d) => [d.id, d]));

export const DATAHUB_TOOL_TITLES: Record<string, string> = {
  search_assets: '跨资产代码与合约检索',
  get_trading_calendar: '权威交易日历',
  get_stock_quote: '股票实时快照与分时',
  get_stock_kline: '股票历史与近端 K 线',
  get_stock_profile: '公司档案与经营要点',
  get_stock_financials: 'A/港/美股财务报表与指标',
  get_stock_holders_events: '股东结构与停复牌分红事件',
  get_stock_flow_margin: '个股资金流向与融资融券',
  get_stock_board: '涨停池与个股龙虎榜',
  get_stock_consensus: '卖方一致预期与评级变动',
  get_stock_risk_metrics: '股票波动率与风险指标',
  get_fund_quote: '基金实时估值与 ETF 分时',
  get_fund_kline: '基金净值走势与 ETF K 线',
  get_fund_detail: '基金档案、净值、分红与持仓',
  get_index_quote: '指数快照、看板集合与分时',
  get_index_kline: '指数历史日 K 线',
  get_index_profile: '指数资料、板块列表与资金流',
  get_index_constituents: '指数成分与调整记录',
  get_industry_classification: '沪深行业分类映射',
  get_bond_market_data: '债券行情日线与估值',
  get_bond_basicinfo: '债券基本档案与条款',
  get_bond_issuer_financials: '发债主体资料与财务',
  search_announcements: '上市公司公告与正文检索',
  get_financial_news: '财经快讯、个股资讯与舆情',
  get_intel_feed: '情报雷达与事件早报流',
  search_research_reports: '卖方研报检索（知丘/岗底斯）',
  read_research_report: '研报全文、原版 PDF 与 DocQA',
  get_earnings_transcript: '业绩会/路演纪要与会议日历',
  search_wechat_articles: '投研公众号文章与正文',
  get_economic_series: '中美与全球官方宏观序列',
  get_economic_calendar: '跨市场经济与官方发布日历',
  get_macro_allocation_signals: '六周期、多资产配置与黄金择时',
  get_database_schema: '数仓库表与列结构探测',
  query_database_table: '受控只读单表查询',
  query_external_dataset: '外部受管数据集通用调用',
  get_futures_kline: '期货日线与结算价',
  get_futures_positions: '期货持仓、仓单与基差',
  get_option_chain: '期权链、IV 与希腊字母',
  get_commodity_spot: '大宗商品与黄金现货',
  get_commodity_fundamentals: '大宗商品持仓与供需库存',
  get_industry_chain_metrics: '科技供应链与知丘产业链图谱',
  get_prediction_market_odds: '预测市场事件概率',
  get_global_fund_flows: '美国 ICI 共同基金资金流',
  search_quant_factors: '多源量化因子目录检索',
  get_quant_factor_values: '因子日度/高频取值与回测',
  get_risk_model: 'Barra CNE6 多因子风险模型',
  get_quant_portfolios_signals: '指增/ETF 轮动、风格与 AI 打分',
  search_quant_papers: '金工学术论文与因子研报',
};

export const DATAHUB_SOURCE_LABELS: Record<string, string> = {
  eastmoney_market: '东方财富',
  eastmoney: '东方财富',
  ext_eastmoney: '东方财富',
  ext_eastmoney_market: '东方财富',
  ext_finance_mcp: '金融 MCP',
  finance_mcp: '金融 MCP',
  tinysoft: '天软 Tinysoft',
  wind: 'Wind 万得',
  ifind: '同花顺 iFinD',
  akshare: 'AkShare',
  baostock: 'BaoStock',
  sina: '新浪财经',
  sina_market: '新浪财经',
  ext_sina: '新浪财经',
  tencent: '腾讯证券',
  tencent_market: '腾讯证券',
  ext_tencent: '腾讯证券',
  ext_gjresearch: '国金研报 MCP',
  gjresearch: '国金研报 MCP',
  ext_weknora: 'WeKnora 知识库',
  weknora: 'WeKnora 知识库',
  cls: '财联社',
  ext_cls: '财联社',
  cninfo: '巨潮资讯',
  ext_cninfo: '巨潮资讯',
  sec_edgar: 'SEC EDGAR',
  ext_sec: 'SEC EDGAR',
  ext_sec_edgar: 'SEC EDGAR',
  ext_registry: '公开聚合源',
  eastmoney_fund: '东财基金',
  ext_daole: '道乐基金',
  ext_fed_text: '美联储纪要',
  ext_forexfactory: 'ForexFactory',
  ext_trading_economics: 'TradingEconomics',
  ext_global_commodity: '全球大宗',
  ext_golddata: '高德数据',
  ext_golddata_intel: '高德情报',
  ext_ici_fund_flows: 'ICI 资金流',
  ext_official_schedule: '官方日程',
  ext_polymarket: 'Polymarket',
  ext_rss_feeds: 'RSS 订阅',
  ext_tech_industry: '科技产业数据',
  ext_sw_crowding: '申万拥挤度',
  bea_archive: '美国 BEA',
  global_indices: '全球指数',
  planned: '规划中',
  fred: '美联储 FRED',
  ext_fred: '美联储 FRED',
  ext_nyfed: '纽约联储',
  ext_treasury: '美国财政部',
  ext_worldbank: '世界银行',
  ext_akshare: 'AkShare',
  ext_earnings_transcripts: '业绩电话会公开源',
  ext_macro: '公开宏观数据源',
  local_market_store: '本地行情库',
  market_store: '本地行情库',
  warehouse: '本地研究数据仓',
  local_postgres: '本地研究数据仓',
  mysql: '华源金工因子库（MySQL）',
  gsdatabase: '国盛金工 GSDatabase',
  zhiqiu_reports: '知丘研报',
  zhiqiu_wechat: '知丘公众号',
  zhiqiu_transcript: '知丘纪要',
  openbb: 'OpenBB',
};

export function resolveSourceDisplayName(sourceId: string): string {
  const key = sourceId.trim().toLowerCase();
  return DATAHUB_SOURCE_LABELS[key] || sourceId;
}

export function classifyProviderAccess(credential: string): { label: string; isFree: boolean } {
  const raw = credential.trim();
  if (!raw || /免费|公开|免密钥|无需/.test(raw)) {
    return { label: '免费公开', isFree: true };
  }
  return { label: raw.replace(/（credential_required）|\(credential_required\)/g, '').trim() || '需配置凭据', isFree: false };
}

export function parseFieldChips(fieldsText: string): string[] {
  if (!fieldsText || /依上游|视来源|见返回|无/.test(fieldsText)) return [];
  return fieldsText
    .split(/[,，、;；]/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0 && s.length <= 36);
}

export const RUNTIME_TOOL_META: Record<
  string,
  {
    name: string;
    domain: string;
    summary: string;
    access: string;
    isFree: boolean;
    capabilities: Array<{ title: string; coverage: string; limits?: string }>;
    example?: string;
  }
> = {
  research_run_script: {
    name: '受控 Python 沙箱计算',
    domain: '沙箱计算',
    summary: '在隔离会话沙箱中运行确定性计算脚本、数据校验与 Office/Markdown 文件生成。',
    access: '内置',
    isFree: true,
    capabilities: [
      {
        title: '受控本地沙箱执行',
        coverage: '仅可读取本会话已准入的输入材料、只读数据集与能力包脚本，向 outputs/ 生成 DOCX、HTML、XLSX、CSV 与 Markdown 交付物。',
        limits: '禁止越权访问宿主目录、禁用未授权外网请求；需遵循会话审批策略。',
      },
    ],
    example: '{\n  "code": "print(\'deterministic calculation\')"\n}',
  },
  web_search: {
    name: '公开网页检索',
    domain: '网页检索',
    summary: '检索公开权威原文、官方政策、公告与新闻线索（搜索摘要仅作定位，不替代原文）。',
    access: '内置',
    isFree: true,
    capabilities: [
      {
        title: '原生搜索提供方',
        coverage: '按关键词检索公开网页、官方发布与新闻报道线索，用于补充公告原文与交叉核验。',
        limits: '单次最多四条查询，不开放任意 URL 直接抓取；关键事实须核验原文。',
      },
    ],
    example: '{\n  "query": "美联储 FOMC 最新利率决议 声明全文"\n}',
  },
};

export function resolveDataToolTitle(tool: { id: string; name: string }): string {
  if (DATAHUB_TOOL_TITLES[tool.id]) return DATAHUB_TOOL_TITLES[tool.id];
  if (RUNTIME_TOOL_META[tool.id]) return RUNTIME_TOOL_META[tool.id].name;
  const raw = (tool.name || tool.id).trim();
  const stripped = raw.replace(/^[^·]+·\s*/, '').trim();
  return stripped || tool.id;
}

export function resolveDataToolAvailability(availability?: string): {
  tone: Tone;
  label: string;
} {
  if (availability === 'available' || availability === 'ready') {
    return { tone: 'success', label: '公开源可用' };
  }
  if (availability === 'credential_required') {
    return { tone: 'neutral', label: '需配置数据源' };
  }
  if (availability === 'qa_only') {
    return { tone: 'info', label: '仅问答通道' };
  }
  return { tone: 'neutral', label: '待接入' };
}

export function parseParamRequirement(raw: string): {
  badge: string;
  tone: 'required' | 'cond' | 'optional';
  defaultVal: string;
} {
  const text = (raw || '可选').trim();
  const defaultMatch = text.match(/[（(]?\s*默认\s*([^）)]+?)\s*[）)]?$/);
  const defaultVal = defaultMatch ? defaultMatch[1].trim() : '';
  const stripped = text
    .replace(/[，,、\s]*[（(]?\s*默认\s*[^）)]+[）)]?$/, '')
    .trim();
  const isCond = stripped.includes('条件必填');
  const isReq = !isCond && stripped.includes('必填');
  const badge = isCond ? '条件必填' : isReq ? '必填' : stripped || '可选';
  return {
    badge,
    tone: isReq ? 'required' : isCond ? 'cond' : 'optional',
    defaultVal,
  };
}

export function summarizeSkillCardDesc(raw: string | undefined): string {
  const text = (raw || '').trim();
  if (!text) return '暂无简介';
  const cleaned = text
    .replace(/[。；;]\s*(?:用户说|说「).*$/u, '')
    .replace(/[；;]\s*(?:不用于|不生成|不替代|不使用|仅用于工程|不含).*$/u, '')
    .trim();
  if (cleaned.length >= 10) {
    return /[。！？.!?]$/.test(cleaned) ? cleaned : `${cleaned}。`;
  }
  return text;
}

export function buildCapabilityExportHref(capId: string, version: number): string | null {
  if (!/^[a-z0-9-]{1,100}$/.test(capId) || !Number.isInteger(version) || version <= 0) {
    return null;
  }
  const url = sanitizeHref(`/api/research/capabilities/${capId}/versions/${version}/export`);
  return url && url !== '#' ? url : null;
}
