import React, { type ReactNode, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Badge,
  Button,
  CopyableCode,
  Field,
  GlassCard,
  GlassModal,
  GlassSurface,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { HarnessOnboardingPanel, formatCompactRelative } from './AccountHistoryWorkspace';
import { SafeMarkdown, sanitizeHref } from './workspace-utils';
import type {
  CapabilityEditorDraftModel,
  CapabilityWorkspaceEntry,
  DataCatalogCapabilityCard,
  DataCatalogSourceCard,
  MCPServerDialogModel,
  MCPTokensListResponse,
  SharedTemplateItem,
  SkillsKindFilter,
  SkillsViewFilter,
  SkillsWorkspaceProps,
  WorkspaceNoticeTone,
} from './workspace-types';
import './styles/phase3-skills-reports.css';

export interface SkillsWorkspaceComponentProps extends SkillsWorkspaceProps {
  onMountPluginHost?: (el: HTMLElement | null) => void;
  onCapabilityVersionAction?: (
    id: string,
    action: 'versions' | 'versionDetail' | 'rollback',
    version?: number,
  ) => void;
}

const KIND_TABS: Array<{ id: 'skill' | 'connector' | 'plugin'; label: string }> = [
  { id: 'skill', label: '技能' },
  { id: 'connector', label: '连接器' },
  { id: 'plugin', label: '插件' },
];

const KIND_LABELS: Record<SkillsKindFilter, string> = {
  skill: '技能',
  connector: '连接器',
  plugin: '插件',
  method: '研究方法',
  workflow: '步骤模板',
  tool: '工具',
  data: '数据能力',
};

const SUBVIEWS: Record<'skill' | 'connector' | 'plugin', Array<{ id: SkillsViewFilter; label: string }>> = {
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

const DATA_LABELS: Record<string, string> = {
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

const STEP_TYPES = ['取数', '刷新底稿', '检索', '分析', '段落', '图表', '表格', '文件组装', '交付检查'];

function primaryKind(kind: SkillsKindFilter): 'skill' | 'connector' | 'plugin' {
  if (kind === 'method' || kind === 'workflow') return 'skill';
  if (kind === 'tool' || kind === 'data') return 'connector';
  return kind === 'connector' || kind === 'plugin' ? kind : 'skill';
}

function readSkillsBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

function withSkillsBase(path: string): string {
  const base = readSkillsBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

function formatTemplateRelativeTime(ts?: number | null): string {
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return '';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m 前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h 前`;
  return `${Math.floor(diffSec / 86400)}d 前`;
}

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function entryIconName(kind: SkillsKindFilter, id: string): string {
  if (kind === 'tool') return 'grid';
  if (kind === 'workflow') return 'layers';
  if (kind === 'data') return 'database';
  if (id === 'company-research') return 'company';
  if (id === 'industry-research') return 'industry';
  if (id === 'fund-evaluation') return 'chart';
  return 'document';
}

function skillHash(kind: SkillsKindFilter, view: SkillsViewFilter): string {
  const safeKind = primaryKind(kind);
  const params = new URLSearchParams({ kind: safeKind });
  if (kind !== safeKind && ['method', 'workflow', 'tool', 'data'].includes(kind)) {
    params.set('kind', kind);
  }
  if (view !== 'library') params.set('view', view);
  return `#/skills?${params.toString()}`;
}

const SKILL_USAGE_STORAGE_KEY = 'rwb.skill_usage.v1';

interface SkillUsageRecord {
  count?: number;
  lastUsedAt?: number;
  pinned?: boolean;
}

function readSkillUsageMap(): Record<string, SkillUsageRecord> {
  if (typeof window === 'undefined' || !window.localStorage) return {};
  try {
    const raw = JSON.parse(window.localStorage.getItem(SKILL_USAGE_STORAGE_KEY) || '{}');
    return raw && typeof raw === 'object' ? (raw as Record<string, SkillUsageRecord>) : {};
  } catch {
    return {};
  }
}

function writeSkillUsageMap(map: Record<string, SkillUsageRecord>) {
  if (typeof window === 'undefined' || !window.localStorage) return;
  try {
    window.localStorage.setItem(SKILL_USAGE_STORAGE_KEY, JSON.stringify(map));
  } catch {
    /* ignore storage errors */
  }
}

function parseExampleArguments(exampleText: string): Record<string, unknown> {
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

function buildSchemaExampleJson(schema?: Record<string, unknown>): string {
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

function formatRelativeAge(iso?: string): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  return `${Math.floor(diffSec / 86400)} 天前`;
}

function coerceDebugFieldValue(raw: string, typeHint: string): unknown {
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

interface ToolLiveDebugResult {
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

interface InstituteGroupMeta {
  id: string;
  name: string;
  shortName: string;
  division: 'macro_5' | 'industry_6' | 'foundation';
  divisionLabel: string;
  icon: string;
  description: string;
}

const INSTITUTE_GROUPS_CATALOG: InstituteGroupMeta[] = [
  { id: 'macro', name: '宏观经济', shortName: '宏观经济', division: 'macro_5', divisionLabel: '总量研究', icon: 'globe', description: '经济增长、通胀（CPI/PPI）、财政与货币政策、社融流动性与跨资产宏观传导。' },
  { id: 'geopolitics', name: '地缘政治与政策', shortName: '地缘与政策', division: 'macro_5', divisionLabel: '总量研究', icon: 'radar', description: '全球地缘冲突、大国博弈、关税制裁、选举与国内政策定调及事件时间线传导。' },
  { id: 'strategy', name: '策略研究', shortName: '策略研究', division: 'macro_5', divisionLabel: '总量研究', icon: 'navStrategy', description: '大盘择时、ERP、风格轮动、行业景气与拥挤度比较、市场心理与预期差定价。' },
  { id: 'fixed_income', name: '固定收益', shortName: '固定收益', division: 'macro_5', divisionLabel: '总量研究', icon: 'layers', description: '利率债收益率曲线、资金面、利率均线择时、信用债排雷与可转债研究。' },
  { id: 'quant', name: '金工量化', shortName: '金工量化', division: 'macro_5', divisionLabel: '总量研究', icon: 'navAssets', description: '多因子研究、形态学/缠论择时、公募基金评价、持仓穿透、组合重合度与 ETF 资金流。' },
  { id: 'tech', name: '大科技（TMT）', shortName: '大科技', division: 'industry_6', divisionLabel: '产业研究', icon: 'cpu', description: '电子行业、信息技术、通信、文化传媒及 AI 产业链。' },
  { id: 'manufacturing', name: '大制造与新能源', shortName: '制造与新能源', division: 'industry_6', divisionLabel: '产业研究', icon: 'industry', description: '机械设备、电气电力新能源、汽车零配、国防军工与机器人。' },
  { id: 'consumer', name: '大消费', shortName: '大消费', division: 'industry_6', divisionLabel: '产业研究', icon: 'flame', description: '食品饮料、家用电器、农林牧渔、纺织服装、造纸轻工、商业贸易、餐旅服劳。' },
  { id: 'healthcare', name: '医药保健', shortName: '医药保健', division: 'industry_6', divisionLabel: '产业研究', icon: 'activity', description: '化学原料药、化学制剂、中药、医疗器械、生物制品、医药流通与医疗服务。' },
  { id: 'energy_materials', name: '能源材料与基建公用', shortName: '能源与基建', division: 'industry_6', divisionLabel: '产业研究', icon: 'database', description: '煤炭开采、石油化工、基础化工、黑色金属、有色金属、建筑材料、公用事业与交运物流。' },
  { id: 'financials', name: '大金融与地产', shortName: '金融与地产', division: 'industry_6', divisionLabel: '产业研究', icon: 'company', description: '银行、非银金融（证券/保险/其他金融）与房地产。' },
  { id: 'common', name: '公共研究底座', shortName: '公共底座', division: 'foundation', divisionLabel: '底座与视角', icon: 'book', description: '跨组通用的公司财报、行业通用研究、卖方研报脱水、上传资料精读与框架补证。' },
  { id: 'investors_cn', name: '国内大师', shortName: '国内大师', division: 'foundation', divisionLabel: '底座与视角', icon: 'spark', description: '中国本土及华人买方投资大师的公开方法论视角，可叠加于各组结论交叉审视。' },
  { id: 'investors_global', name: '国外大师', shortName: '国外大师', division: 'foundation', divisionLabel: '底座与视角', icon: 'spark', description: '海外经典买方投资大师的公开方法论视角，可叠加于各组结论交叉审视。' },
];

const INSTITUTE_GROUP_BY_ID = new Map(INSTITUTE_GROUPS_CATALOG.map((g) => [g.id, g]));

const DOMESTIC_INVESTOR_IDS = new Set([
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

function isDomesticInvestor(item: CapabilityWorkspaceEntry): boolean {
  const id = (item.id || '').toLowerCase();
  if (DOMESTIC_INVESTOR_IDS.has(id)) return true;
  const hay = `${item.id} ${item.name}`;
  return /但斌|邓晓峰|段永平|冯柳|蒋锦志|李录|邱国鹭|张磊|周金涛|林园|王国斌|傅鹏博|董承非|周应波|朱少醒|张坤/.test(hay);
}

function resolveEntryInstituteGroup(item: CapabilityWorkspaceEntry): string {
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

interface DataDomainMeta {
  id: string;
  name: string;
  division: 'assets' | 'research';
  icon: string;
}

const DATAHUB_DOMAINS_CATALOG: DataDomainMeta[] = [
  { id: 'stock_data', name: '股票数据', division: 'assets', icon: 'candles' },
  { id: 'fund_data', name: '基金数据', division: 'assets', icon: 'chart' },
  { id: 'index_data', name: '指数与板块', division: 'assets', icon: 'activity' },
  { id: 'bond_data', name: '债券数据', division: 'assets', icon: 'book' },
  { id: 'financial_docs', name: '公告、资讯与研报', division: 'research', icon: 'newspaper' },
  { id: 'economic_data', name: '宏观与配置数据', division: 'research', icon: 'globe' },
  { id: 'analytics_data', name: '通用结构化取数', division: 'research', icon: 'database' },
  { id: 'derivatives_data', name: '衍生品与大宗商品', division: 'assets', icon: 'layers' },
  { id: 'industry_alt_data', name: '产业链与另类数据', division: 'research', icon: 'radar' },
  { id: 'quant_factor_data', name: '量化因子与风险模型', division: 'research', icon: 'database' },
];

const DATAHUB_DOMAIN_BY_ID = new Map(DATAHUB_DOMAINS_CATALOG.map((d) => [d.id, d]));

const DATAHUB_TOOL_TITLES: Record<string, string> = {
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
  get_index_profile: '板块列表、成分与资金流',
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

const DATAHUB_SOURCE_LABELS: Record<string, string> = {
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

function resolveSourceDisplayName(sourceId: string): string {
  const key = sourceId.trim().toLowerCase();
  return DATAHUB_SOURCE_LABELS[key] || sourceId;
}

function classifyProviderAccess(credential: string): { label: string; isFree: boolean } {
  const raw = credential.trim();
  if (!raw || /免费|公开|免密钥|无需/.test(raw)) {
    return { label: '免费公开', isFree: true };
  }
  return { label: raw.replace(/（credential_required）|\(credential_required\)/g, '').trim() || '需配置凭据', isFree: false };
}

function parseFieldChips(fieldsText: string): string[] {
  if (!fieldsText || /依上游|视来源|见返回|无/.test(fieldsText)) return [];
  return fieldsText
    .split(/[,，、;；]/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0 && s.length <= 36);
}

const RUNTIME_TOOL_META: Record<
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

function renderInlineGuideText(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith('`') && token.endsWith('`')) {
      parts.push(
        <code key={`code-${idx++}`} className="rwb-tool-doc-chip">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith('**') && token.endsWith('**')) {
      parts.push(<strong key={`strong-${idx++}`}>{token.slice(2, -2)}</strong>);
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}

function renderSkillGuideContent(markdown: string): ReactNode {
  const lines = markdown.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let listItems: Array<{ ordered: boolean; num?: string; text: string }> = [];
  let keyIdx = 0;

  const flushList = () => {
    if (!listItems.length) return;
    const isOrdered = listItems[0].ordered;
    const items = listItems;
    listItems = [];
    blocks.push(
      isOrdered ? (
        <ol key={`ol-${keyIdx++}`} className="rwb-skill-guide-list is-ordered">
          {items.map((it, i) => (
            <li key={`li-${i}`}>{renderInlineGuideText(it.text)}</li>
          ))}
        </ol>
      ) : (
        <ul key={`ul-${keyIdx++}`} className="rwb-skill-guide-list">
          {items.map((it, i) => (
            <li key={`li-${i}`}>{renderInlineGuideText(it.text)}</li>
          ))}
        </ul>
      ),
    );
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushList();
      continue;
    }
    if (/^#\s+/.test(line)) {
      flushList();
      // Skip duplicating the top H1 title already shown in modal header
      continue;
    }
    if (/^#{2,3}\s+/.test(line)) {
      flushList();
      blocks.push(
        <h4 key={`h-${keyIdx++}`} className="rwb-skill-guide-heading">
          {line.replace(/^#{2,3}\s+/, '')}
        </h4>,
      );
      continue;
    }
    const orderedMatch = line.match(/^(\d+)[.、]\s+(.*)$/);
    if (orderedMatch) {
      if (listItems.length && !listItems[0].ordered) flushList();
      listItems.push({ ordered: true, num: orderedMatch[1], text: orderedMatch[2] });
      continue;
    }
    const bulletMatch = line.match(/^[-*•]\s+(.*)$/);
    if (bulletMatch) {
      if (listItems.length && listItems[0].ordered) flushList();
      listItems.push({ ordered: false, text: bulletMatch[1] });
      continue;
    }
    flushList();
    blocks.push(
      <p key={`p-${keyIdx++}`} className="rwb-skill-guide-para">
        {renderInlineGuideText(line)}
      </p>,
    );
  }
  flushList();
  return blocks;
}

function resolveDataToolTitle(tool: { id: string; name: string }): string {
  if (DATAHUB_TOOL_TITLES[tool.id]) return DATAHUB_TOOL_TITLES[tool.id];
  if (RUNTIME_TOOL_META[tool.id]) return RUNTIME_TOOL_META[tool.id].name;
  const raw = (tool.name || tool.id).trim();
  const stripped = raw.replace(/^[^·]+·\s*/, '').trim();
  return stripped || tool.id;
}

function resolveDataToolAvailability(availability?: string): {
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

function parseParamRequirement(raw: string): {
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

function summarizeSkillCardDesc(raw: string | undefined): string {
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

function CapabilityCard({
  item,
  busy,
  pinned,
  onTogglePin,
  onPreview,
}: {
  item: CapabilityWorkspaceEntry;
  busy?: boolean;
  pinned?: boolean;
  onTogglePin?: (id: string) => void;
  onPreview?: (entry: CapabilityWorkspaceEntry) => void;
  onUse?: (entry: CapabilityWorkspaceEntry) => void;
}) {
  const detailProps =
    item.kind === 'tool'
      ? { 'data-tool-detail': item.id }
      : item.kind === 'data'
        ? { 'data-data-capability-detail': item.id }
        : { 'data-skill-detail': item.id };

  const shortcutProps =
    item.kind === 'method'
      ? { 'data-use-method': item.id, 'data-skill-shortcut': item.id }
      : item.kind === 'skill' || item.kind === 'workflow'
        ? { 'data-use-skill': item.id, 'data-skill-shortcut': item.id }
        : {};

  const isHealthy = Boolean(item.available);
  const statusTone: Tone = isHealthy
    ? 'success'
    : ['invalid', 'blocked_dependencies'].includes(item.status)
      ? 'danger'
      : 'neutral';

  const statusText = item.statusLabel || (isHealthy ? '可用' : '暂不可用');
  const shortDesc = summarizeSkillCardDesc(item.description);
  const toolCount = item.tools?.length || 0;
  const formatText = item.formats?.length
    ? item.formats
        .slice(0, 3)
        .map((f) => f.toUpperCase())
        .join(' / ')
    : '';
  const metaParts: string[] = [];
  if (item.sourceKey === 'mine') metaParts.push('自定义');
  if (toolCount > 0) metaParts.push(`${toolCount} 工具`);
  if (formatText) metaParts.push(formatText);
  if (!isHealthy) metaParts.push(statusText);

  return (
    <article
      role="button"
      tabIndex={busy ? -1 : 0}
      className={`capability-workspace-card rwb-skill-card${pinned ? ' is-pinned' : ''}`}
      data-cap-tone={statusTone}
      data-cap-preview-trigger={`${item.kind}:${item.id}`}
      {...detailProps}
      {...shortcutProps}
      onClick={() => !busy && onPreview?.(item)}
      onKeyDown={(e) => {
        if (!busy && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onPreview?.(item);
        }
      }}
    >
      <div className="rwb-skill-card-head">
        <div className="rwb-skill-card-ident">
          <h3 className="rwb-skill-card-title" data-tooltip={item.name}>
            {item.name}
          </h3>
        </div>
        <div className="rwb-skill-card-status">
          {onTogglePin ? (
            <button
              type="button"
              className={`rwb-skill-card-pin${pinned ? ' is-pinned' : ''}`}
              aria-label={pinned ? `取消收藏 ${item.name}` : `收藏 ${item.name}`}
              aria-pressed={Boolean(pinned)}
              title={pinned ? '取消收藏' : '收藏到常用'}
              onClick={(e) => {
                e.stopPropagation();
                onTogglePin(item.id);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation();
                }
              }}
            >
              <ShellIcon name="pin" />
            </button>
          ) : null}
          {statusTone !== 'success' ? (
            <span
              className={`rwb-cap-status-dot is-${statusTone}`}
              title={statusText}
              aria-label={statusText}
            />
          ) : null}
          <span className="rwb-skill-card-arrow" aria-hidden="true">
            <ShellIcon name="arrowRight" />
          </span>
        </div>
      </div>

      <p className="rwb-skill-card-desc" data-tooltip={item.description || undefined}>
        {shortDesc}
      </p>

      {metaParts.length > 0 ? (
        <div className="rwb-skill-card-meta">
          {metaParts.map((part, idx) => (
            <React.Fragment key={`${item.id}-meta-${idx}`}>
              {idx > 0 ? (
                <span className="rwb-skill-card-meta-sep" aria-hidden="true">
                  /
                </span>
              ) : null}
              <span
                className={
                  !isHealthy && idx === metaParts.length - 1
                    ? `rwb-skill-card-meta-status is-${statusTone}`
                    : item.sourceKey === 'mine' && idx === 0
                      ? 'rwb-skill-card-meta-mine'
                      : undefined
                }
              >
                {part}
              </span>
            </React.Fragment>
          ))}
        </div>
      ) : null}
    </article>
  );
}

function CapabilityEditorForm({
  draft,
  items,
  tools,
  busy,
  onSave,
  onCancel,
  onImportFile,
  onEditorAction,
}: {
  draft: CapabilityEditorDraftModel;
  items: CapabilityWorkspaceEntry[];
  tools: Array<{ id: string; name: string; description?: string; selectable?: boolean }>;
  busy?: boolean;
  onSave?: (draft: CapabilityEditorDraftModel) => void;
  onCancel?: () => void;
  onImportFile?: (file: File) => void;
  onEditorAction?: (action: string, payload?: Record<string, unknown>) => void;
}) {
  const [local, setLocal] = useState<CapabilityEditorDraftModel>(draft);
  const [announcement, setAnnouncement] = useState(draft.announcement || '');
  const [closing, setClosing] = useState(false);
  const [slugTouched, setSlugTouched] = useState(Boolean(draft.id || draft.slug));
  const closeTimerRef = useRef<number | null>(null);
  const formId = useId();
  const editorCardRef = useRef<HTMLDivElement | null>(null);
  const editorImportInputRef = useRef<HTMLInputElement | null>(null);
  const draftIdentity = `${draft.id || 'new'}:${draft.kind}`;
  const categoryOptions = useMemo(
    () => [
      ...INSTITUTE_GROUPS_CATALOG.map((g) => g.name),
      '通用研究',
    ],
    [],
  );

  const suggestSlug = (nameText: string): string =>
    nameText
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 48);

  const buildSkillTemplate = () => {
    const slugVal = local.slug.trim() || 'your-skill-slug';
    const descVal = local.description.trim() || '一句话说明该技能的核心职责';
    return [
      '---',
      `name: ${slugVal}`,
      `description: ${descVal}`,
      '---',
      '',
      '## 研究目标',
      '- 明确核心研究问题、观察口径与时间范围。',
      '',
      '## 执行步骤',
      '1. 收集并核验关键数据与原始公告/文献证据。',
      '2. 提炼核心驱动逻辑、反证与不确定性边界。',
      '3. 按结论先行的结构输出清晰交付物。',
      '',
      '## 交付要求',
      '- 区分事实、推论与未知项，注明数据时点与来源。',
      '',
    ].join('\n');
  };

  const requestClose = useCallback(() => {
    if (busy || closing || !onCancel) return;
    if (typeof window === 'undefined' || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) {
      onCancel();
      return;
    }
    setClosing(true);
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      onCancel();
    }, 170);
  }, [busy, closing, onCancel]);

  useEffect(() => () => {
    if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
  }, []);
  const inputsSig = JSON.stringify(
    draft.inputs.map((item) => `${item.name}|${item.label}|${item.type}|${Boolean(item.required)}`),
  );
  const stepsSig = JSON.stringify(draft.steps.map((item) => item.clientKey));
  const filesSig = JSON.stringify(
    draft.files.map((item) => `${item.path}|${item.sha256 || ''}|${Boolean(item.reviewed)}`),
  );
  const prevSyncRef = useRef({
    identity: draftIdentity,
    inputsSig,
    stepsSig,
    filesSig,
  });

  useEffect(() => {
    const prevSync = prevSyncRef.current;
    if (prevSync.identity !== draftIdentity) {
      setLocal(draft);
      setSlugTouched(Boolean(draft.id || draft.slug));
      setAnnouncement(draft.announcement || '');
      prevSyncRef.current = { identity: draftIdentity, inputsSig, stepsSig, filesSig };
      return;
    }
    const inputsChanged = prevSync.inputsSig !== inputsSig;
    const stepsChanged = prevSync.stepsSig !== stepsSig;
    const filesChanged = prevSync.filesSig !== filesSig;
    if (inputsChanged || stepsChanged || filesChanged) {
      setLocal((prev) => ({
        ...prev,
        ...(inputsChanged ? { inputs: draft.inputs } : {}),
        ...(stepsChanged ? { steps: draft.steps } : {}),
        ...(filesChanged ? { files: draft.files } : {}),
      }));
      prevSyncRef.current = { identity: draftIdentity, inputsSig, stepsSig, filesSig };
    }
    if (draft.announcement) setAnnouncement(draft.announcement);
  }, [draft, draftIdentity, inputsSig, stepsSig, filesSig]);

  const allToolIds = useMemo(() => {
    const knownIds = new Set(tools.map((t) => t.id));
    const extras = local.requiredTools
      .filter((id) => !knownIds.has(id))
      .map((id) => ({ id, name: `${id}（目录未声明）` }));
    return [...tools, ...extras];
  }, [tools, local.requiredTools]);

  const moveLocalStep = (index: number, dir: -1 | 1) => {
    const target = index + dir;
    if (target < 0 || target >= local.steps.length) return;
    const next = [...local.steps];
    const [moved] = next.splice(index, 1);
    next.splice(target, 0, moved);
    const nextLocal: CapabilityEditorDraftModel = { ...local, steps: next };
    setLocal(nextLocal);
    setAnnouncement(`${moved.title || `步骤 ${index + 1}`}已移动到第 ${target + 1} 步，共 ${next.length} 步`);
    onEditorAction?.('stepMove', { index, direction: dir, draft: nextLocal });
  };

  const advancedSummaryCount =
    local.requiredTools.length +
    local.files.length +
    (local.dependenciesText.trim() ? 1 : 0) +
    (local.methodRequiredText.trim() ||
    local.methodRecommendedText.trim() ||
    local.methodExcludedText.trim()
      ? 1
      : 0);
  const hasAdvancedConfig = advancedSummaryCount > 0;
  const instructionStats = useMemo(() => {
    const text = local.instructions || '';
    const chars = text.length;
    const lines = text ? text.split('\n').length : 0;
    return { chars, lines };
  }, [local.instructions]);

  useEffect(() => {
    if (busy || !onCancel) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      if (document.querySelector('.rwb-harness-drawer, .rwb-cmdk-dialog:not([hidden])')) return;
      event.preventDefault();
      requestClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [busy, onCancel, requestClose]);

  const modalContent = (
    <div
      className={`rwb-editor-backdrop${closing ? ' is-closing' : ''}`}
      data-rwb-react-skills="true"
      onPointerDown={(event) => {
        if (event.button === 0 && event.target === event.currentTarget) {
          requestClose();
        }
      }}
    >
      <div className="rwb-editor-stage" onPointerDown={(event) => {
        if (event.button === 0 && event.target === event.currentTarget) {
          requestClose();
        }
      }}>
        <div ref={editorCardRef} className={`rwb-editor-card-wrap${closing ? ' is-closing' : ''}`}>
          <GlassCard
            className="capability-editor"
            title={`${local.id ? '编辑' : '新建'}${local.kind === 'workflow' ? '工作流' : '技能'}`}
            actions={
              <div className="rwb-editor-head-actions">
                {!local.id && onImportFile ? (
                  <>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rwb-editor-import-btn"
                      disabled={busy}
                      onClick={() => editorImportInputRef.current?.click()}
                    >
                      <ShellIcon name="download" />
                      <span>导入 .md / .zip</span>
                    </Button>
                    <input
                      ref={editorImportInputRef}
                      type="file"
                      accept=".md,.zip"
                      hidden
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) onImportFile(file);
                        e.currentTarget.value = '';
                      }}
                    />
                  </>
                ) : null}
                <Button
                  variant="ghost"
                  size="sm"
                  className="rwb-editor-close-btn"
                  disabled={busy}
                  data-cap-cancel-edit=""
                  aria-label="关闭"
                  title="关闭 (Esc)"
                  onClick={requestClose}
                >
                  <ShellIcon name="close" />
                </Button>
              </div>
            }
          >
        <form
          id="cap-editor-form"
          className="rwb-editor-form"
          onSubmit={(event) => {
            event.preventDefault();
            onSave?.(local);
          }}
        >
          <fieldset disabled={busy} className="rwb-editor-body">
            <div className="rwb-editor-scroll">
              <div className="rwb-editor-group">
                <div className="rwb-editor-grid rwb-editor-grid-3">
                  <label className="rwb-field" htmlFor={`${formId}-name`}>
                    <span>名称</span>
                    <input
                      id={`${formId}-name`}
                      name="name"
                      required
                      placeholder="例如：宏观流动性周报"
                      value={local.name}
                      onChange={(e) => {
                        const nextName = e.target.value;
                        const autoSlug = !local.id && !slugTouched ? suggestSlug(nextName) : '';
                        setLocal((prev) => ({
                          ...prev,
                          name: nextName,
                          ...(autoSlug ? { slug: autoSlug } : {}),
                        }));
                      }}
                    />
                  </label>
                  <label className="rwb-field" htmlFor={`${formId}-slug`}>
                    <span>标识符 (slug)</span>
                    <input
                      id={`${formId}-slug`}
                      className="rwb-editor-mono-input"
                      name="slug"
                      required
                      placeholder="macro-liquidity-weekly"
                      value={local.slug}
                      onChange={(e) => {
                        setSlugTouched(true);
                        setLocal({ ...local, slug: e.target.value });
                      }}
                    />
                  </label>
                  <label className="rwb-field" htmlFor={`${formId}-category`}>
                    <span>分类</span>
                    <input
                      id={`${formId}-category`}
                      name="category"
                      list={`${formId}-category-list`}
                      required
                      placeholder="选择或输入分类"
                      value={local.category}
                      onChange={(e) => setLocal({ ...local, category: e.target.value })}
                    />
                    <datalist id={`${formId}-category-list`}>
                      {categoryOptions.map((cat) => (
                        <option key={cat} value={cat} />
                      ))}
                    </datalist>
                  </label>
                </div>

                <div className="rwb-editor-grid rwb-editor-grid-2">
                  <label className="rwb-field" htmlFor={`${formId}-desc`}>
                    <span>简介</span>
                    <textarea
                      id={`${formId}-desc`}
                      className="rwb-editor-compact-textarea"
                      name="description"
                      rows={2}
                      required
                      placeholder="一句话说明该技能的核心职责与适用边界"
                      value={local.description}
                      onChange={(e) => setLocal({ ...local, description: e.target.value })}
                    />
                  </label>

                  <label className="rwb-field" htmlFor={`${formId}-scenarios`}>
                    <span>适用场景</span>
                    <textarea
                      id={`${formId}-scenarios`}
                      className="rwb-editor-compact-textarea"
                      name="scenarios"
                      rows={2}
                      required
                      placeholder="每行填写一个典型研究场景"
                      value={local.scenariosText}
                      onChange={(e) => setLocal({ ...local, scenariosText: e.target.value })}
                    />
                  </label>
                </div>
              </div>

              <div className="rwb-editor-section">
                <div className="rwb-section-head">
                  <div className="rwb-editor-section-title">
                    <h3>输入参数</h3>
                    {local.inputs.length ? (
                      <span className="rwb-editor-count-badge">{local.inputs.length}</span>
                    ) : null}
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="rwb-editor-inline-add"
                    data-input-add=""
                    onClick={() => {
                      const nextLocal: CapabilityEditorDraftModel = {
                        ...local,
                        inputs: [...local.inputs, { name: '', label: '', type: 'text', required: true }],
                      };
                      setLocal(nextLocal);
                      onEditorAction?.('inputAdd', { draft: nextLocal });
                    }}
                  >
                    <ShellIcon name="plus" />
                    <span>添加输入</span>
                  </Button>
                </div>
                {local.inputs.length ? (
                  <div className="rwb-editor-input-table">
                    <div className="rwb-editor-input-head" aria-hidden="true">
                      <span>参数名</span>
                      <span>显示标签</span>
                      <span>类型</span>
                      <span>约束</span>
                      <span />
                    </div>
                    {local.inputs.map((input, idx) => (
                      <div key={`input-${idx}`} className="rwb-editor-input-row">
                        <label className="rwb-field">
                          <span className="sr-only">参数名</span>
                          <input
                            className="rwb-editor-mono-input"
                            name={`input-${idx}-name`}
                            required
                            placeholder="question"
                            value={input.name}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], name: e.target.value };
                              setLocal({ ...local, inputs: next });
                            }}
                          />
                        </label>
                        <label className="rwb-field">
                          <span className="sr-only">显示标签</span>
                          <input
                            name={`input-${idx}-label`}
                            required
                            placeholder="研究问题"
                            value={input.label}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], label: e.target.value };
                              setLocal({ ...local, inputs: next });
                            }}
                          />
                        </label>
                        <label className="rwb-field">
                          <span className="sr-only">类型</span>
                          <Select
                            name={`input-${idx}-type`}
                            value={input.type}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], type: e.target.value };
                              setLocal({ ...local, inputs: next });
                            }}
                          >
                            {['text', 'file', 'date', 'number'].map((t) => (
                              <option key={t} value={t}>
                                {t}
                              </option>
                            ))}
                          </Select>
                        </label>
                        <label className="rwb-check-label rwb-editor-required-toggle">
                          <input
                            type="checkbox"
                            name={`input-${idx}-required`}
                            checked={input.required}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], required: e.target.checked };
                              setLocal({ ...local, inputs: next });
                            }}
                          />
                          <span>{input.required ? '必填' : '可选'}</span>
                        </label>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="rwb-editor-row-remove"
                          data-input-remove={String(idx)}
                          title="移除此输入"
                          aria-label="移除此输入"
                          onClick={() => {
                            const nextLocal: CapabilityEditorDraftModel = {
                              ...local,
                              inputs: local.inputs.filter((_, i) => i !== idx),
                            };
                            setLocal(nextLocal);
                            onEditorAction?.('inputRemove', { index: idx, draft: nextLocal });
                          }}
                        >
                          <ShellIcon name="close" />
                        </Button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="rwb-editor-empty-hint">无额外输入参数，调用时直接使用对话问题。</p>
                )}
              </div>

              <div className="rwb-editor-section rwb-editor-formats-row">
                <div className="rwb-editor-section-title">
                  <h3>默认输出格式</h3>
                </div>
                <div className="rwb-check-group rwb-chip-group">
                  {['md', 'html', 'docx', 'xlsx', 'png'].map((fmt) => (
                    <label key={fmt} className="rwb-check-label rwb-check-chip">
                      <input
                        type="checkbox"
                        name="default_formats"
                        value={fmt}
                        checked={local.defaultFormats.includes(fmt)}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...local.defaultFormats, fmt]
                            : local.defaultFormats.filter((v) => v !== fmt);
                          setLocal({ ...local, defaultFormats: next });
                        }}
                      />
                      <span>{fmt.toUpperCase()}</span>
                    </label>
                  ))}
                </div>
              </div>

            {local.kind === 'workflow' ? (
              <section className="rwb-editor-section" aria-label="结构化 Workflow 步骤">
                <div className="rwb-section-head">
                  <h3>结构化步骤</h3>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-step-add=""
                    onClick={() => {
                      const key = `step-${Date.now().toString(36)}-${local.steps.length}`;
                      const nextLocal: CapabilityEditorDraftModel = {
                        ...local,
                        steps: [
                          ...local.steps,
                          { clientKey: key, type: '分析', title: '', instruction: '', skillId: '', tools: [] },
                        ],
                      };
                      setLocal(nextLocal);
                      onEditorAction?.('stepAdd', { draft: nextLocal });
                    }}
                  >
                    <ShellIcon name="plus" />
                    <span>添加步骤</span>
                  </Button>
                </div>
                {local.steps.map((step, idx) => (
                  <div key={step.clientKey} className="rwb-editor-row" data-step-key={step.clientKey}>
                    <div className="rwb-section-head">
                      <strong>步骤 {idx + 1}</strong>
                      <code className="rwb-mono-sm">{step.clientKey}</code>
                    </div>
                    <div className="rwb-editor-grid rwb-editor-grid-3">
                      <label className="rwb-field">
                        <span>步骤类型</span>
                        <Select
                          name={`step-${idx}-type`}
                          value={step.type}
                          onChange={(e) => {
                            const next = [...local.steps];
                            next[idx] = { ...next[idx], type: e.target.value };
                            setLocal({ ...local, steps: next });
                          }}
                        >
                          {STEP_TYPES.map((t) => (
                            <option key={t} value={t}>
                              {t}
                            </option>
                          ))}
                        </Select>
                      </label>
                      <label className="rwb-field">
                        <span>步骤名称</span>
                        <input
                          name={`step-${idx}-title`}
                          required
                          value={step.title}
                          onChange={(e) => {
                            const next = [...local.steps];
                            next[idx] = { ...next[idx], title: e.target.value };
                            setLocal({ ...local, steps: next });
                          }}
                        />
                      </label>
                      <label className="rwb-field">
                        <span>关联技能</span>
                        <Select
                          name={`step-${idx}-skill`}
                          value={step.skillId}
                          onChange={(e) => {
                            const next = [...local.steps];
                            next[idx] = { ...next[idx], skillId: e.target.value };
                            setLocal({ ...local, steps: next });
                          }}
                        >
                          <option value="">不关联</option>
                          {items
                            .filter((item) => item.kind === 'skill')
                            .map((item) => (
                              <option key={item.id} value={item.id}>
                                {item.name}
                                {item.version ? ` · v${item.version}` : ''}
                              </option>
                            ))}
                        </Select>
                      </label>
                    </div>
                    <label className="rwb-field">
                      <span>步骤要求</span>
                      <textarea
                        name={`step-${idx}-instruction`}
                        rows={3}
                        required
                        value={step.instruction}
                        onChange={(e) => {
                          const next = [...local.steps];
                          next[idx] = { ...next[idx], instruction: e.target.value };
                          setLocal({ ...local, steps: next });
                        }}
                      />
                    </label>
                    <div className="rwb-editor-section">
                      <span className="rwb-muted-sm">步骤工具</span>
                      <div className="rwb-check-grid rwb-chip-group">
                        {[
                          ...tools,
                          ...step.tools
                            .filter((id) => !tools.some((tool) => tool.id === id))
                            .map((id) => ({ id, name: `${id}（未声明）` })),
                        ].map((tool) => (
                          <label key={`${step.clientKey}-tool-${tool.id}`} className="rwb-check-label rwb-check-chip">
                            <input
                              type="checkbox"
                              name={`step-${idx}-tools`}
                              value={tool.id}
                              checked={step.tools.includes(tool.id)}
                              onChange={(e) => {
                                const nextTools = e.target.checked
                                  ? Array.from(new Set([...step.tools, tool.id]))
                                  : step.tools.filter((id) => id !== tool.id);
                                const next = [...local.steps];
                                next[idx] = { ...next[idx], tools: nextTools };
                                setLocal({ ...local, steps: next });
                              }}
                            />
                            <span>{tool.name}</span>
                          </label>
                        ))}
                      </div>
                    </div>
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        disabled={idx === 0}
                        data-step-move={String(idx)}
                        data-direction="-1"
                        onClick={() => moveLocalStep(idx, -1)}
                      >
                        上移
                      </Button>
                      <Button
                        size="sm"
                        disabled={idx === local.steps.length - 1}
                        data-step-move={String(idx)}
                        data-direction="1"
                        onClick={() => moveLocalStep(idx, 1)}
                      >
                        下移
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        data-step-remove={String(idx)}
                        onClick={() => {
                          const nextLocal: CapabilityEditorDraftModel = {
                            ...local,
                            steps: local.steps.filter((_, i) => i !== idx),
                          };
                          setLocal(nextLocal);
                          onEditorAction?.('stepRemove', { index: idx, draft: nextLocal });
                        }}
                      >
                        移除步骤
                      </Button>
                    </div>
                  </div>
                ))}
                <p className="sr-only" aria-live="polite" aria-atomic="true">
                  {announcement || `当前 ${local.steps.length} 个步骤`}
                </p>
              </section>
            ) : null}

            <div className="rwb-editor-section rwb-editor-code-section">
              <div className="rwb-section-head">
                <div className="rwb-editor-section-title">
                  <label htmlFor={`${formId}-instructions`} className="rwb-editor-code-label">
                    {local.kind === 'workflow' ? '补充指令' : '技能指令'}
                  </label>
                  {local.kind !== 'workflow' ? (
                    <code className="rwb-editor-file-pill">SKILL.md</code>
                  ) : null}
                </div>
                <div className="rwb-editor-code-tools">
                  {instructionStats.chars > 0 ? (
                    <span className="rwb-editor-code-meta">
                      {instructionStats.lines} 行 · {instructionStats.chars} 字
                    </span>
                  ) : null}
                  {local.kind !== 'workflow' && !local.instructions.trim() ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="rwb-editor-inline-add"
                      onClick={() => setLocal({ ...local, instructions: buildSkillTemplate() })}
                    >
                      插入模板
                    </Button>
                  ) : null}
                </div>
              </div>
              <textarea
                id={`${formId}-instructions`}
                className="rwb-editor-code"
                name="instructions"
                rows={8}
                required={local.kind !== 'workflow'}
                placeholder={'---\nname: your-skill-slug\ndescription: 一句话描述\n---\n\n在这里编写技能执行规范、核验口径与交付结构…'}
                value={local.instructions}
                onChange={(e) => setLocal({ ...local, instructions: e.target.value })}
              />
            </div>

            <details className="rwb-editor-advanced" open={hasAdvancedConfig || undefined}>
              <summary className="rwb-editor-advanced-summary">
                <div className="rwb-editor-section-title">
                  <span>高级配置</span>
                  {advancedSummaryCount > 0 ? (
                    <span className="rwb-editor-count-badge">{advancedSummaryCount}</span>
                  ) : null}
                </div>
                <div className="rwb-editor-advanced-right">
                  <span className="rwb-editor-advanced-hint">工具、依赖、方法策略与附带文件</span>
                  <ShellIcon name="chevronDown" className="ui-icon rwb-editor-advanced-chevron" />
                </div>
              </summary>
              <div className="rwb-editor-advanced-body">
                {allToolIds.length ? (
                  <div className="rwb-editor-section">
                    <h3>所需工具</h3>
                    <div className="rwb-check-group rwb-chip-group">
                      {allToolIds.map((tool) => (
                        <label key={tool.id} className="rwb-check-label rwb-check-chip">
                          <input
                            type="checkbox"
                            name="required_tools"
                            value={tool.id}
                            checked={local.requiredTools.includes(tool.id)}
                            onChange={(e) => {
                              const next = e.target.checked
                                ? [...local.requiredTools, tool.id]
                                : local.requiredTools.filter((v) => v !== tool.id);
                              setLocal({ ...local, requiredTools: next });
                            }}
                          />
                          <span>{tool.name}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                ) : null}

                <label className="rwb-field" htmlFor={`${formId}-deps`}>
                  <span>依赖项</span>
                  <textarea
                    id={`${formId}-deps`}
                    name="dependencies"
                    rows={2}
                    placeholder="每行一项（不会自动安装）"
                    value={local.dependenciesText}
                    onChange={(e) => setLocal({ ...local, dependenciesText: e.target.value })}
                  />
                </label>

                <div className="rwb-editor-section">
                  <h3>推理方法策略</h3>
                  <div className="rwb-editor-grid rwb-editor-grid-3">
                    <label className="rwb-field">
                      <span>必需方法</span>
                      <textarea
                        name="method-required"
                        rows={2}
                        value={local.methodRequiredText}
                        onChange={(e) => setLocal({ ...local, methodRequiredText: e.target.value })}
                      />
                    </label>
                    <label className="rwb-field">
                      <span>推荐方法</span>
                      <textarea
                        name="method-recommended"
                        rows={2}
                        value={local.methodRecommendedText}
                        onChange={(e) => setLocal({ ...local, methodRecommendedText: e.target.value })}
                      />
                    </label>
                    <label className="rwb-field">
                      <span>排除方法</span>
                      <textarea
                        name="method-excluded"
                        rows={2}
                        value={local.methodExcludedText}
                        onChange={(e) => setLocal({ ...local, methodExcludedText: e.target.value })}
                      />
                    </label>
                  </div>
                </div>

                <div className="rwb-editor-section">
                  <div className="rwb-section-head">
                    <h3>附带文件</h3>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-package-file-add=""
                      onClick={() => {
                        const nextLocal: CapabilityEditorDraftModel = {
                          ...local,
                          files: [...local.files, { path: '', content: '' }],
                        };
                        setLocal(nextLocal);
                        onEditorAction?.('packageFileAdd', { draft: nextLocal });
                      }}
                    >
                      <ShellIcon name="plus" />
                      <span>添加文本文件</span>
                    </Button>
                  </div>
                  {local.files.map((file, idx) => (
                    <div key={`file-${idx}`} className="rwb-editor-row">
                      <div className="rwb-section-head">
                        <label className="rwb-field rwb-editor-file-path">
                          <span>相对路径</span>
                          <input
                            name={`file-${idx}-path`}
                            required
                            placeholder="references/guide.md"
                            value={file.path}
                            onChange={(e) => {
                              const next = [...local.files];
                              next[idx] = { ...next[idx], path: e.target.value };
                              setLocal({ ...local, files: next });
                            }}
                          />
                        </label>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="rwb-editor-row-remove"
                          data-package-file-remove={String(idx)}
                          title="移除此文件"
                          aria-label="移除此文件"
                          onClick={() => {
                            const nextLocal: CapabilityEditorDraftModel = {
                              ...local,
                              files: local.files.filter((_, i) => i !== idx),
                            };
                            setLocal(nextLocal);
                            onEditorAction?.('packageFileRemove', { index: idx, draft: nextLocal });
                          }}
                        >
                          <ShellIcon name="close" />
                        </Button>
                      </div>
                      {typeof file.content === 'string' ? (
                        <label className="rwb-field">
                          <span>文件内容</span>
                          <textarea
                            className="rwb-editor-code"
                            name={`file-${idx}-content`}
                            rows={4}
                            value={file.content}
                            onChange={(e) => {
                              const next = [...local.files];
                              next[idx] = { ...next[idx], content: e.target.value, reviewed: false };
                              setLocal({ ...local, files: next });
                            }}
                          />
                        </label>
                      ) : (
                        <p className="rwb-muted-sm">二进制资源（仅原字节保留，不渲染不执行）。</p>
                      )}
                      {/^scripts\/.*\.py$/.test(file.path) ? (
                        <div className="rwb-action-row">
                          <span className="rwb-muted-sm">
                            脚本 SHA256：{file.sha256 || '点击审查后计算'}
                          </span>
                          <Button
                            size="sm"
                            data-review-script={String(idx)}
                            onClick={() => onEditorAction?.('reviewScript', { index: idx, draft: local })}
                          >
                            {file.reviewed ? '已确认审查' : '确认已审查脚本'}
                          </Button>
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            </details>
            </div>

            <div className="rwb-editor-footer">
              <span className="rwb-editor-footer-note">保存为草稿，发布前不影响当前启用版本</span>
              <div className="rwb-editor-footer-actions">
                <Button variant="ghost" disabled={busy} onClick={requestClose}>
                  取消
                </Button>
                <Button type="submit" variant="primary" disabled={busy}>
                  {busy ? '保存中…' : '保存草稿'}
                </Button>
              </div>
            </div>
          </fieldset>
        </form>
          </GlassCard>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalContent, document.body) : modalContent;
}

function DataCatalogSection({
  props,
  embedded,
}: {
  props: SkillsWorkspaceComponentProps;
  embedded?: boolean;
}) {
  const dc = props.dataCatalog;
  if (!dc) return null;
  const dataView = props.filters.dataView === 'sources' ? 'sources' : 'capabilities';

  return (
    <section className="rwb-data-catalog" aria-label="DataHub 来源与能力">
      <GlassSurface className="rwb-data-summary" elevation="base">
        <div className="rwb-summary-metric">
          <strong>{dc.summary.capabilities}</strong>
          <span>数据能力</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.sources}</strong>
          <span>数据来源</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.callableSources}</strong>
          <span>当前可调用</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.needsConfiguration}</strong>
          <span>需要配置</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.unavailable}</strong>
          <span>检测不可用</span>
        </div>
      </GlassSurface>

      <div className="rwb-data-toolbar">
        <div className="rwb-subnav" role="tablist" aria-label="数据目录视图">
          <button
            type="button"
            role="tab"
            className="rwb-subnav-tab"
            aria-selected={dataView === 'capabilities'}
            data-data-view="capabilities"
            onClick={() => props.onFilterChange?.({ dataView: 'capabilities' })}
          >
            按数据能力
          </button>
          <button
            type="button"
            role="tab"
            className="rwb-subnav-tab"
            aria-selected={dataView === 'sources'}
            data-data-view="sources"
            onClick={() => props.onFilterChange?.({ dataView: 'sources' })}
          >
            按数据来源
          </button>
        </div>

        <div className="capability-workspace-filters">
          <label className="rwb-filter-field">
            <span>数据类型</span>
            <Select
              data-data-category=""
              aria-label="数据类型"
              value={props.filters.category}
              onChange={(e) => props.onFilterChange?.({ category: e.target.value })}
            >
              <option value="">全部类型</option>
              {dc.categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>鉴权</span>
            <Select
              data-data-auth=""
              aria-label="鉴权方式"
              value={props.filters.dataAuth || ''}
              onChange={(e) => props.onFilterChange?.({ dataAuth: e.target.value })}
            >
              <option value="">全部</option>
              <option value="none">无需鉴权</option>
              <option value="api_key">API Key</option>
              <option value="account">账号授权</option>
              <option value="terminal">本机终端</option>
              <option value="local">本地数据</option>
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>市场</span>
            <Select
              data-data-market=""
              aria-label="市场范围"
              value={props.filters.dataMarket || ''}
              onChange={(e) => props.onFilterChange?.({ dataMarket: e.target.value })}
            >
              <option value="">全部市场</option>
              {dc.markets.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>状态</span>
            <Select
              data-data-status=""
              aria-label="接入状态"
              value={props.filters.dataStatus || ''}
              onChange={(e) => props.onFilterChange?.({ dataStatus: e.target.value })}
            >
              <option value="">全部状态</option>
              <option value="ready">可调用 / 已接入</option>
              <option value="disabled">未接入</option>
              <option value="blocked_config">待配置</option>
              <option value="healthy">健康</option>
              <option value="unavailable">不可用</option>
            </Select>
          </label>
        </div>
      </div>

      {!embedded ? (
        <StatusBanner tone="warning">
          目录读取不会联网或启动专业终端。“有代码”不等于“已适配”，只有“当前可调用”的来源才能被 DSH 选中。
        </StatusBanner>
      ) : null}

      {props.probe ? (
        <StatusBanner
          tone={
            props.probe.health === 'healthy'
              ? 'success'
              : props.probe.health === 'checking'
                ? 'warning'
                : 'danger'
          }
        >
          {props.probe.sourceId}：{props.probe.healthLabel}
          {props.probe.durationMs != null ? ` · ${props.probe.durationMs}ms` : ''}
          {props.probe.failureCode ? ` · ${props.probe.failureCode}` : ''}
        </StatusBanner>
      ) : null}

      {dataView === 'sources' ? (
        dc.sources.length ? (
          <div className="rwb-skills-grid">
            {dc.sources.map((src: DataCatalogSourceCard) => {
              const feeWarning = src.fee === 'possibly_metered' || src.fee === 'account';
              const tone: Tone = src.callable
                ? 'success'
                : src.health === 'unavailable'
                  ? 'danger'
                  : 'neutral';
              return (
                <GlassCard
                  key={src.id}
                  compact
                  title={src.name}
                  subtitle={`${DATA_LABELS[src.family] || src.family} · ${src.sourceType}`}
                  footer={
                    <div className="rwb-cap-card-footer">
                      <Badge tone={tone} size="sm">
                        {`${DATA_LABELS[src.integrationState] || src.integrationState} · ${
                          DATA_LABELS[src.health] || src.health
                        }`}
                      </Badge>
                      <div className="rwb-action-row">
                        <Button
                          size="sm"
                          data-data-source-detail={src.id}
                          onClick={() => props.onManageEntry?.(src.id)}
                        >
                          查看详情
                        </Button>
                        <Button
                          size="sm"
                          disabled={props.busy || src.health === 'checking'}
                          data-probe-source={src.id}
                          onClick={() => props.onProbeSource?.(src.id)}
                        >
                          {src.health === 'checking'
                            ? '检测中…'
                            : feeWarning
                              ? '检测连接 · 可能计费'
                              : '检测连接'}
                        </Button>
                      </div>
                    </div>
                  }
                >
                  <p className="rwb-cap-desc">{src.description}</p>
                  <div className="rwb-truth-strip" aria-label="来源就绪状态">
                    <Badge tone={src.codeExists ? 'success' : 'neutral'} size="sm">
                      {src.codeExists ? '● 有代码' : '○ 有代码'}
                    </Badge>
                    <Badge tone={src.integrationCompleted ? 'success' : 'neutral'} size="sm">
                      {src.integrationCompleted ? '● 已适配' : '○ 已适配'}
                    </Badge>
                    <Badge tone={src.configured ? 'success' : 'neutral'} size="sm">
                      {src.configured ? '● 已配置' : '○ 已配置'}
                    </Badge>
                    <Badge tone={src.allowed ? 'success' : 'neutral'} size="sm">
                      {src.allowed ? '● 允许' : '○ 允许'}
                    </Badge>
                  </div>
                  <div className="capability-card-meta">
                    <Badge size="sm">{DATA_LABELS[src.authType] || src.authType}</Badge>
                    <Badge size="sm">{src.markets.join('、') || '覆盖未声明'}</Badge>
                  </div>
                </GlassCard>
              );
            })}
          </div>
        ) : (
          <StateView title="没有匹配的数据来源">
            <p>调整视图或筛选；目录不会把未接入来源伪装成可用。</p>
          </StateView>
        )
      ) : dc.capabilities.length ? (
        <div className="rwb-skills-grid">
          {dc.capabilities.map((capItem: DataCatalogCapabilityCard) => {
            const ready = capItem.callableSourceCount > 0;
            return (
              <GlassCard
                key={capItem.id}
                compact
                title={capItem.name}
                subtitle={capItem.category}
                footer={
                  <div className="rwb-cap-card-footer">
                    <Badge tone={ready ? 'success' : 'danger'} size="sm">
                      {ready ? '可通过 DataHub 调用' : '暂无已适配来源'}
                    </Badge>
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        data-data-capability-detail={capItem.id}
                        data-cap-preview-trigger={`data:${capItem.id}`}
                        onClick={() =>
                          props.onPreviewEntry?.({
                            id: capItem.id,
                            kind: 'data',
                            name: capItem.name,
                            description: capItem.description,
                            category: capItem.category,
                            source: `${capItem.sourceCount} 个候选来源`,
                            sourceKey: 'builtin',
                            status: ready ? 'callable' : 'unavailable',
                            statusLabel: ready ? '当前可调用' : '暂无可调用来源',
                            available: ready,
                            toolId: capItem.toolId,
                          })
                        }
                      >
                        查看来源矩阵
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        disabled={props.busy || !ready}
                        data-use-data-tool={capItem.toolId}
                        onClick={(e) => {
                          e.stopPropagation();
                          props.onUseEntry?.({
                            id: capItem.id,
                            kind: 'data',
                            name: capItem.name,
                            description: capItem.description,
                            category: capItem.category,
                            source: `${capItem.sourceCount} 个候选来源`,
                            sourceKey: 'builtin',
                            status: ready ? 'callable' : 'unavailable',
                            statusLabel: ready ? '当前可调用' : '暂无可调用来源',
                            available: ready,
                            toolId: capItem.toolId,
                          });
                        }}
                      >
                        带入 Harness Agent
                      </Button>
                    </div>
                  </div>
                }
              >
                <p className="rwb-cap-desc">{capItem.description}</p>
                <div className="capability-card-meta">
                  <Badge size="sm">{capItem.sourceCount} 个候选来源</Badge>
                  <Badge size="sm">{capItem.callableSourceCount} 个可调用</Badge>
                </div>
              </GlassCard>
            );
          })}
        </div>
      ) : (
        <StateView title="没有匹配的数据能力">
          <p>调整视图或筛选；目录不会把未接入来源伪装成可用。</p>
        </StateView>
      )}
    </section>
  );
}

function MCPMarketSection({ props }: { props: SkillsWorkspaceComponentProps }) {
  const market = props.mcpMarketplace;
  const [searchText, setSearchText] = useState(market?.query || '');
  const [pubSource, setPubSource] = useState(market?.publisher?.source || '');
  const [closing, setClosing] = useState(false);
  const closeTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setSearchText(market?.query || '');
  }, [market?.query]);

  useEffect(() => {
    setPubSource(market?.publisher?.source || '');
  }, [market?.publisher?.source]);

  const navigateBack = useCallback(() => {
    if (props.onViewChange) {
      props.onViewChange('library');
    } else if (typeof window !== 'undefined' && window.location) {
      window.location.hash = '#/skills?kind=connector';
    }
  }, [props.onViewChange]);

  const requestClose = useCallback(() => {
    if (closing) return;
    if (
      typeof window === 'undefined' ||
      typeof window.matchMedia !== 'function' ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      document.documentElement?.dataset?.motion === 'reduced'
    ) {
      navigateBack();
      return;
    }
    setClosing(true);
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      navigateBack();
    }, 170);
  }, [closing, navigateBack]);

  useEffect(() => () => {
    if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      if (document.querySelector('dialog.rwb-dialog[open], .rwb-harness-drawer, .rwb-cmdk-dialog:not([hidden])')) {
        return;
      }
      event.preventDefault();
      requestClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [requestClose]);

  const modalNode = (
    <div
      className={`rwb-editor-backdrop${closing ? ' is-closing' : ''}`}
      data-rwb-react-skills="true"
      onPointerDown={(event) => {
        if (event.button === 0 && event.target === event.currentTarget) {
          requestClose();
        }
      }}
    >
      <div
        className="rwb-editor-stage rwb-market-modal-stage"
        onPointerDown={(event) => {
          if (event.button === 0 && event.target === event.currentTarget) {
            requestClose();
          }
        }}
      >
        <div className={`rwb-editor-card-wrap${closing ? ' is-closing' : ''}`}>
          <section
            className="mcp-marketplace capability-editor rwb-market-modal"
            role="dialog"
            aria-modal="true"
            data-mcp-workbench=""
            aria-labelledby="mcp-market-title"
          >
            <header className="rwb-market-modal-head">
              <div className="rwb-skills-hero-copy">
                <h2 id="mcp-market-title">添加 MCP</h2>
              </div>
              <button
                type="button"
                className="rwb-market-close-btn"
                aria-label="关闭添加 MCP"
                title="关闭 (ESC)"
                onClick={requestClose}
              >
                <ShellIcon name="close" />
              </button>
            </header>

            {!market ? (
              <div className="rwb-connector-empty">
                <p>MCP 市场尚未加载，请稍后重试</p>
              </div>
            ) : (
              <div className="rwb-market-modal-body">
                <div className="rwb-market-modal-bar">
                  <Select
                    id="mcp-market-registry"
                    className="rwb-market-select"
                    data-mcp-registry=""
                    aria-label="Registry"
                    disabled={market.loading || market.syncing || !market.registries.length}
                    value={market.selectedRegistryId}
                    onChange={(e) => props.onMCPAction?.('selectRegistry', { registryId: e.target.value })}
                  >
                    {market.registries.length ? (
                      market.registries.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.name}
                          {r.official ? ' · 官方' : ''}
                        </option>
                      ))
                    ) : (
                      <option value="">{market.loading ? '读取 Registry…' : '暂无可用 Registry'}</option>
                    )}
                  </Select>

                  <form
                    className="rwb-market-search-form"
                    data-mcp-search=""
                    onSubmit={(e) => {
                      e.preventDefault();
                      props.onMCPAction?.('search', { query: searchText });
                    }}
                  >
                    <div className="rwb-search-box rwb-skills-search">
                      <label className="sr-only" htmlFor="mcp-market-search">
                        搜索 MCP Server
                      </label>
                      <ShellIcon name="search" />
                      <input
                        id="mcp-market-search"
                        data-mcp-query=""
                        type="search"
                        value={searchText}
                        aria-label="搜索 MCP Server"
                        placeholder="搜索 MCP Server…"
                        onChange={(e) => {
                          setSearchText(e.target.value);
                          props.onMCPAction?.('queryChange', { query: e.target.value });
                        }}
                      />
                      {searchText ? (
                        <button
                          type="button"
                          className="rwb-skills-search-clear"
                          aria-label="清空搜索"
                          title="清空"
                          onClick={() => {
                            setSearchText('');
                            props.onMCPAction?.('queryChange', { query: '' });
                          }}
                        >
                          <ShellIcon name="close" />
                        </button>
                      ) : null}
                    </div>
                  </form>

                  <Button
                    size="sm"
                    className="rwb-skills-btn-secondary"
                    data-mcp-sync=""
                    disabled={market.loading || market.syncing || !market.selectedRegistryId}
                    onClick={() => props.onMCPAction?.('sync')}
                  >
                    {market.syncing ? '同步中…' : '同步目录'}
                  </Button>
                </div>

                {market.error ? (
                  <StatusBanner
                    tone="danger"
                    actions={
                      <Button
                        size="sm"
                        data-mcp-market-retry=""
                        disabled={market.loading}
                        onClick={() => props.onMCPAction?.('retry')}
                      >
                        重新读取
                      </Button>
                    }
                  >
                    {market.error}
                  </StatusBanner>
                ) : null}

                {market.runtimeAvailable === false ? (
                  <StatusBanner tone="warning">
                    {market.runtimeError || 'MCP Runtime 当前不可用；仍可浏览 Registry。'}
                  </StatusBanner>
                ) : null}

                {market.approvals.length ? (
                  <GlassCard compact title="待处理高风险调用" className="mcp-approval-queue">
                    <div className="rwb-stack-sm">
                      {market.approvals.map((apr) => (
                        <div key={apr.id} className="rwb-list-row">
                          <div>
                            <strong>{apr.toolName}</strong>
                            <p className="rwb-muted-sm">
                              {apr.installationId} · {apr.version}
                            </p>
                          </div>
                          <div className="rwb-action-row">
                            <Button
                              size="sm"
                              disabled={Boolean(market.approvalBusyId)}
                              data-mcp-approval-deny={apr.id}
                              onClick={() => props.onMCPAction?.('denyApproval', { approvalId: apr.id })}
                            >
                              拒绝
                            </Button>
                            <Button
                              variant="primary"
                              size="sm"
                              disabled={Boolean(market.approvalBusyId)}
                              data-mcp-approval-approve={apr.id}
                              onClick={() => props.onMCPAction?.('approveApproval', { approvalId: apr.id })}
                            >
                              {market.approvalBusyId === apr.id ? '提交中…' : '批准本次调用'}
                            </Button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </GlassCard>
                ) : null}

                {market.stale ? (
                  <StatusBanner tone="warning">
                    正在显示离线缓存{market.failureCode ? ` · ${market.failureCode}` : ''}。
                  </StatusBanner>
                ) : null}

                {(market.loading || (!market.registries.length && !market.error)) && !market.items.length ? (
                  <StateView variant="loading" layout="cards" title="正在读取 MCP 目录…" />
                ) : market.items.length ? (
                  <div className="rwb-market-card-grid">
                    {market.items.map((item) => {
                      const title = item.title || item.name;
                      const tone: Tone = item.installable ? 'success' : 'neutral';
                      return (
                        <article
                          key={`${item.registryId}:${item.name}:${item.version}`}
                          role="button"
                          tabIndex={market.loading || market.syncing ? -1 : 0}
                          className="capability-workspace-card rwb-skill-card"
                          data-cap-tone={tone}
                          data-mcp-server-detail=""
                          data-registry-id={item.registryId}
                          data-server-name={item.name}
                          data-server-version={item.version}
                          onClick={() =>
                            !market.loading &&
                            !market.syncing &&
                            props.onOpenMCPServer?.({
                              registryId: item.registryId,
                              serverName: item.name,
                              serverVersion: item.version,
                            })
                          }
                          onKeyDown={(e) => {
                            if (!market.loading && !market.syncing && (e.key === 'Enter' || e.key === ' ')) {
                              e.preventDefault();
                              props.onOpenMCPServer?.({
                                registryId: item.registryId,
                                serverName: item.name,
                                serverVersion: item.version,
                              });
                            }
                          }}
                        >
                          <div className="rwb-skill-card-head">
                            <div className="rwb-skill-card-ident">
                              <h3 className="rwb-skill-card-title" title={title}>
                                {title}
                              </h3>
                            </div>
                            <div className="rwb-skill-card-status">
                              {item.version ? <span className="rwb-market-version">{item.version}</span> : null}
                              {tone !== 'success' ? (
                                <span
                                  className={`rwb-cap-status-dot is-${tone}`}
                                  title={item.supportLabel}
                                  aria-label={item.supportLabel}
                                />
                              ) : null}
                              <span className="rwb-skill-card-arrow" aria-hidden="true">
                                <ShellIcon name="arrowRight" />
                              </span>
                            </div>
                          </div>
                          <p className="rwb-skill-card-desc" data-tooltip={item.description || undefined}>
                            {item.description || '暂无说明'}
                          </p>
                        </article>
                      );
                    })}
                  </div>
                ) : (
                  <div className="rwb-connector-empty">
                    <p>
                      {market.registries.length
                        ? searchText.trim()
                          ? '未找到匹配的 MCP Server'
                          : '当前目录为空，可立即同步最新列表'
                        : '暂无可用 Registry，请检查连接设置'}
                    </p>
                    {market.registries.length ? (
                      searchText.trim() ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setSearchText('');
                            props.onMCPAction?.('queryChange', { query: '' });
                          }}
                        >
                          清空搜索
                        </Button>
                      ) : (
                        <RefreshButton
                          size="sm"
                          label="立即同步目录"
                          loadingLabel="同步中…"
                          loading={Boolean(market.syncing)}
                          disabled={market.loading || market.syncing || !market.selectedRegistryId}
                          onClick={() => props.onMCPAction?.('sync')}
                        />
                      )
                    ) : null}
                  </div>
                )}

                <details className="rwb-editor-advanced mcp-publisher-handoff">
                  <summary className="rwb-editor-advanced-summary">
                    <span>登记到 Registry（外部 CLI）</span>
                    <div className="rwb-editor-advanced-right">
                      <span className="rwb-editor-advanced-hint">校验 server.json 并生成命令</span>
                      <ShellIcon name="chevronDown" className="ui-icon rwb-editor-advanced-chevron" />
                    </div>
                  </summary>
                  <div className="rwb-editor-advanced-body">
                    <label className="rwb-field" htmlFor="mcp-publisher-json">
                      <span>server.json</span>
                      <textarea
                        id="mcp-publisher-json"
                        className="rwb-editor-code"
                        data-mcp-publisher-source=""
                        rows={5}
                        spellCheck={false}
                        placeholder="粘贴完整 server.json"
                        value={pubSource}
                        onChange={(e) => setPubSource(e.target.value)}
                      />
                    </label>
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        disabled={market.publisher?.busy || market.loading}
                        data-mcp-publisher-action="validate"
                        onClick={() => props.onMCPPublisherAction?.('validate', pubSource)}
                      >
                        校验 JSON
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={market.publisher?.busy || market.loading}
                        data-mcp-publisher-action="preview"
                        onClick={() => props.onMCPPublisherAction?.('preview', pubSource)}
                      >
                        生成外部命令
                      </Button>
                    </div>
                    {market.publisher?.error ? (
                      <StatusBanner tone="danger">{market.publisher.error}</StatusBanner>
                    ) : market.publisher?.result ? (
                      market.publisher.result.valid === false ? (
                        <StatusBanner tone="danger" title="校验未通过">
                          <ul>
                            {(market.publisher.result.issues || []).map((iss, idx) => (
                              <li key={`iss-${idx}`}>
                                {iss.path}：{iss.message}
                              </li>
                            ))}
                          </ul>
                        </StatusBanner>
                      ) : (
                        <StatusBanner tone="success" title="校验通过">
                          {market.publisher.result.sha256 ? (
                            <p>SHA-256：{market.publisher.result.sha256}</p>
                          ) : null}
                          {market.publisher.result.validateCmd ? (
                            <p>
                              校验命令：<code>{market.publisher.result.validateCmd}</code>
                            </p>
                          ) : null}
                          {market.publisher.result.publishCmd ? (
                            <p>
                              发布命令：<code>{market.publisher.result.publishCmd}</code>
                            </p>
                          ) : null}
                        </StatusBanner>
                      )
                    ) : null}
                  </div>
                </details>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalNode, document.body) : modalNode;
}

function MCPServerModal({
  dialog,
  onClose,
  onInstallAction,
  onToolPolicySubmit,
}: {
  dialog: MCPServerDialogModel;
  onClose: () => void;
  onInstallAction?: (action: string, payload?: Record<string, unknown>) => void;
  onToolPolicySubmit?: (
    toolName: string,
    payload: { riskTier: string; allowUnattended: boolean },
  ) => void;
}) {
  const [selectedTarget, setSelectedTarget] = useState(dialog.selectedTarget || '');
  const [confirmed, setConfirmed] = useState(false);
  const envRefs = useRef<Record<string, HTMLInputElement | null>>({});

  useEffect(() => {
    setSelectedTarget(dialog.selectedTarget || '');
    setConfirmed(false);
  }, [dialog.registryId, dialog.name, dialog.version, dialog.selectedTarget]);

  const activeTarget = dialog.selectedTarget || selectedTarget;

  return (
    <GlassModal
      open
      size="lg"
      className="capability-preview-dialog mcp-server-dialog"
      title={dialog.title || dialog.name}
      onClose={onClose}
      footer={
        <div className="rwb-action-row">
          <Button data-mcp-detail-close="" onClick={onClose}>
            关闭
          </Button>
          {dialog.targets.length && !dialog.preview && dialog.installStatus !== 'installed' ? (
            <Button
              variant="primary"
              data-mcp-install-preview=""
              disabled={dialog.runtimeAvailable === false || !activeTarget || Boolean(dialog.busy)}
              onClick={() => onInstallAction?.('preview', { target: activeTarget })}
            >
              {dialog.busy === 'preview' ? '解析中…' : '生成完整安装预览'}
            </Button>
          ) : null}
        </div>
      }
    >
      <div className="rwb-stack-sm">
        <div className="rwb-action-row">
          <Badge size="sm">{`${dialog.registryId} · ${dialog.name} · ${dialog.version}`}</Badge>
          <Badge tone={dialog.targets.length ? 'success' : 'danger'} size="sm">
            {dialog.targets.length ? '存在已审查安装目标' : '没有可安装目标'}
          </Badge>
        </div>

        {dialog.stale ? (
          <StatusBanner tone="warning">
            正在显示详情离线缓存{dialog.failureCode ? ` · ${dialog.failureCode}` : ''}。
          </StatusBanner>
        ) : null}

        <p>{dialog.description || '未提供说明'}</p>

        <dl className="rwb-detail-facts">
          <div>
            <dt>版本状态</dt>
            <dd>
              {dialog.status}
              {dialog.isLatest ? ' · 当前版本' : ''}
            </dd>
          </div>
          <div>
            <dt>包与制品</dt>
            <dd>{dialog.packageFacts.join('；') || '未声明'}</dd>
          </div>
          <div>
            <dt>远程传输</dt>
            <dd>{dialog.remoteFacts.join('；') || '未声明'}</dd>
          </div>
          <div>
            <dt>源码仓库</dt>
            <dd>{dialog.repository || '未声明'}</dd>
          </div>
          <div>
            <dt>支持与验证</dt>
            <dd>{dialog.supportReason}</dd>
          </div>
        </dl>

        <ol className="mcp-install-status" aria-label="MCP 生命周期状态">
          <li className={dialog.installStatus === 'installed' ? 'complete' : ''}>
            <span>1</span>
            <div>
              <strong>安装记录</strong>
              <small>
                {dialog.installStatus === 'installed'
                  ? '已安装'
                  : dialog.preview
                    ? '待确认'
                    : '未安装'}
              </small>
            </div>
          </li>
          <li className={dialog.probeStatus === 'ready' ? 'complete' : ''}>
            <span>2</span>
            <div>
              <strong>健康探测</strong>
              <small>
                {dialog.probeStatus === 'ready'
                  ? '已通过'
                  : dialog.probeStatus === 'failed'
                    ? '失败'
                    : '未执行'}
              </small>
            </div>
          </li>
          <li className={dialog.enableStatus === 'enabled' ? 'complete' : ''}>
            <span>3</span>
            <div>
              <strong>运行时启用</strong>
              <small>{dialog.enableStatus === 'enabled' ? '已启用' : '未启用'}</small>
            </div>
          </li>
          <li className={dialog.authorizationStatus === 'authorized' ? 'complete' : ''}>
            <span>4</span>
            <div>
              <strong>研究授权</strong>
              <small>{dialog.authorizationStatus === 'authorized' ? '已授权' : '未授权'}</small>
            </div>
          </li>
        </ol>

        {dialog.error && !dialog.preview ? (
          <StatusBanner tone="danger">{dialog.error}</StatusBanner>
        ) : null}

        {dialog.installStatus !== 'installed' ? (
          <fieldset className="mcp-install-targets">
            <legend>选择一个已审查目标</legend>
            {dialog.targets.length ? (
              dialog.targets.map((target) => (
                <label
                  key={target.value}
                  className={`mcp-install-target${activeTarget === target.value ? ' selected' : ''}`}
                >
                  <input
                    type="radio"
                    name="mcp-install-target"
                    value={target.value}
                    data-mcp-install-target=""
                    checked={activeTarget === target.value}
                    disabled={target.disabled}
                    onChange={() => {
                      setSelectedTarget(target.value);
                      onInstallAction?.('selectTarget', { target: target.value });
                    }}
                  />
                  <span>
                    <strong>{target.title}</strong>
                    <small>{target.subtitle}</small>
                  </span>
                </label>
              ))
            ) : (
              <StatusBanner tone="warning">
                此版本没有客户端可安装的固定本地包或 Streamable HTTP 目标。
              </StatusBanner>
            )}
          </fieldset>
        ) : null}

        {dialog.preview ? (
          <form
            className="mcp-install-confirmation"
            data-mcp-install-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const envValues: Record<string, string> = {};
              for (const envVar of dialog.preview?.environmentVars || []) {
                const input = envRefs.current[envVar.name];
                if (input) {
                  envValues[envVar.name] = input.value;
                  input.value = '';
                }
              }
              onInstallAction?.('confirm', { confirmed, environmentValues: envValues });
            }}
          >
            <h4>核对完整安装摘要</h4>
            <p className="rwb-muted-sm">
              来源：{dialog.preview.source} · 版本：{dialog.preview.version} · SHA-256：
              <code>{dialog.preview.summarySha256}</code>
            </p>
            <section className="rwb-editor-section" aria-label="运行命令参数">
              <strong>运行 argv（逐项原样展示）</strong>
              {dialog.preview.argv.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.argv.map((arg, idx) => (
                    <li key={`argv-${idx}`}>
                      <code>{arg}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">远程目标无本地 argv</p>
              )}
            </section>
            <section className="rwb-editor-section" aria-label="安装命令参数">
              <strong>安装 argv（逐项原样展示）</strong>
              {dialog.preview.installArgv.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.installArgv.map((arg, idx) => (
                    <li key={`install-argv-${idx}`}>
                      <code>{arg}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">远程目标不执行本地安装命令</p>
              )}
            </section>
            <section className="rwb-editor-section" aria-label="已验证制品">
              <strong>全部已验证制品</strong>
              {dialog.preview.artifacts.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.artifacts.map((art, idx) => (
                    <li key={`artifact-${idx}`}>
                      <div>
                        <strong>{art.name || art.filename || '制品'}</strong>
                        <p className="rwb-muted-sm">
                          {art.version ? `v${art.version} · ` : ''}
                          {art.sizeLabel || '大小未知'}
                        </p>
                      </div>
                      <code>{art.sha256 || art.integrity || '未声明哈希'}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">无外部制品记录</p>
              )}
            </section>
            {dialog.preview.environmentVars.map((envVar) => (
              <label key={envVar.name} className="rwb-field">
                <span>
                  {envVar.name}
                  {envVar.isSecret ? '（秘密）' : ''}
                </span>
                <input
                  ref={(el) => {
                    envRefs.current[envVar.name] = el;
                  }}
                  type={envVar.isSecret ? 'password' : 'text'}
                  name={envVar.name}
                  data-mcp-env-value=""
                  data-mcp-env-name={envVar.name}
                  autoComplete="off"
                  spellCheck={false}
                  required
                />
              </label>
            ))}
            <label className="rwb-check-label">
              <input
                type="checkbox"
                data-mcp-install-confirm=""
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              <span>我已核对完整命令、固定版本、来源、全部哈希和环境变量名称，并确认安装。</span>
            </label>
            <div className="rwb-action-row">
              <Button
                data-mcp-install-reset=""
                disabled={Boolean(dialog.busy)}
                onClick={() => onInstallAction?.('reset')}
              >
                返回重选
              </Button>
              <Button
                type="submit"
                variant="primary"
                data-mcp-install-confirm-action=""
                disabled={Boolean(dialog.busy)}
              >
                {dialog.busy === 'install' ? '安装中…' : '确认并安装'}
              </Button>
            </div>
          </form>
        ) : null}

        {dialog.installStatus === 'installed' ? (
          <div className="mcp-installed-actions">
            <StatusBanner tone="success">
              安装记录已保存。不会自动探测、启用或授予研究权限。
            </StatusBanner>
            <div className="rwb-action-row">
              <Button
                data-mcp-install-probe={dialog.installationId}
                disabled={Boolean(dialog.busy)}
                onClick={() => onInstallAction?.('probe')}
              >
                {dialog.busy === 'probe' ? '探测中…' : '运行健康探测'}
              </Button>
              {dialog.enableStatus === 'enabled' ? (
                <Button
                  data-mcp-install-disable={dialog.installationId}
                  disabled={Boolean(dialog.busy)}
                  onClick={() => onInstallAction?.('disable')}
                >
                  {dialog.busy === 'disable' ? '停用中…' : '停用 Runtime'}
                </Button>
              ) : (
                <Button
                  variant="primary"
                  data-mcp-install-enable={dialog.installationId}
                  disabled={Boolean(dialog.busy) || dialog.probeStatus !== 'ready'}
                  onClick={() => onInstallAction?.('enable')}
                >
                  {dialog.busy === 'enable' ? '启用中…' : '启用 Runtime'}
                </Button>
              )}
              {(dialog as MCPServerDialogModel & { isRemote?: boolean; installType?: string; oauthSupported?: boolean }).isRemote ||
              (dialog as MCPServerDialogModel & { installType?: string }).installType === 'remote' ||
              (dialog as MCPServerDialogModel & { oauthSupported?: boolean }).oauthSupported ||
              dialog.preview?.targetKind === 'remote' ||
              (dialog.targets || []).some(
                (t) => t.kind === 'remote' && (!dialog.selectedTarget || dialog.selectedTarget === t.value),
              ) ? (
                <Button
                  data-mcp-oauth-start={dialog.installationId}
                  disabled={Boolean(dialog.busy)}
                  onClick={() => onInstallAction?.('oauth')}
                >
                  {dialog.busy === 'oauth' ? '准备授权…' : '连接 OAuth'}
                </Button>
              ) : null}
              <Button
                variant="danger"
                data-mcp-install-remove={dialog.installationId}
                disabled={Boolean(dialog.busy) || dialog.enableStatus === 'enabled'}
                onClick={() => onInstallAction?.('remove')}
              >
                移除安装
              </Button>
            </div>
            {(dialog.tools || []).map((tool) => (
              <form
                key={tool.name}
                className="mcp-tool-policy"
                data-mcp-tool-policy={tool.name}
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  onToolPolicySubmit?.(tool.name, {
                    riskTier: String(data.get('risk_tier') || 'external_write_high_risk'),
                    allowUnattended: data.get('allow_unattended') === 'on',
                  });
                }}
              >
                <div className="rwb-section-head">
                  <strong>{tool.name}</strong>
                  <code className="rwb-mono-sm">{tool.schemaSha256 || '未锁定'}</code>
                </div>
                <div className="rwb-action-row">
                  <Select name="risk_tier" defaultValue={tool.riskTier} data-mcp-risk-select="">
                    <option value="read_only">只读</option>
                    <option value="private_data">私有数据</option>
                    <option value="external_write_high_risk">外部写入 / 高风险</option>
                  </Select>
                  <label className="rwb-check-label">
                    <input
                      type="checkbox"
                      name="allow_unattended"
                      defaultChecked={tool.allowUnattended}
                    />
                    <span>允许无人值守只读调用</span>
                  </label>
                  <Button type="submit" size="sm" disabled={Boolean(dialog.busy)}>
                    保存分级
                  </Button>
                  <Button
                    size="sm"
                    data-mcp-authorize-tool={tool.name}
                    disabled={
                      Boolean(dialog.busy) ||
                      !dialog.canAuthorizeSession ||
                      tool.authorized === true
                    }
                    onClick={() => onInstallAction?.('authorizeTool', { toolName: tool.name })}
                  >
                    {tool.authorized ? '当前会话已授权' : '授权当前研究会话'}
                  </Button>
                </div>
              </form>
            ))}
          </div>
        ) : null}
      </div>
    </GlassModal>
  );
}

function PlansSection({ props }: { props: SkillsWorkspaceComponentProps }) {
  const plans = props.automations || [];
  const runs = props.automationRuns || [];
  const legacyItems = (props.reportWorkflows || []).filter((item) => item.nextRunAt);
  const channels = props.deliveryChannels || [];
  const targets = props.automationTargets || [];
  const [channelKind, setChannelKind] = useState('webhook');

  return (
    <div className="rwb-plans-stack">
      <div className="rwb-sticky-page-head">
        <div className="rwb-section-head">
          <div>
            <span className="eyebrow">AUTOMATIONS</span>
            <h2>定时任务</h2>
            <p className="rwb-muted-sm">
              通用 Automation 聚合锁定版本、最近运行、下一次执行和独立交付状态。
            </p>
          </div>
          <Button
            variant="primary"
            data-create-automation=""
            disabled={props.busy}
            onClick={() => props.onOpenAutomationForm?.(true)}
          >
            新建计划
          </Button>
        </div>
      </div>

      <StatusBanner
        tone="info"
        title="Hot 周期简报"
        actions={
          <a className="rwb-button" href={sanitizeHref('#/intel/hot?view=plans')}>
            管理频道周期简报
          </a>
        }
      >
        由 Hot 的 PostgreSQL 队列管理计划与运行，保存后另行启用。
      </StatusBanner>

      {props.automationFormOpen ? (
        <GlassCard
          title="新建 Automation"
          subtitle="创建时锁定当前版本与内容哈希；保存后默认停用。"
          actions={
            <Button
              variant="ghost"
              size="sm"
              data-close-automation-form=""
              onClick={() => props.onOpenAutomationForm?.(false)}
            >
              ×
            </Button>
          }
        >
          <form
            className="automation-form"
            data-automation-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const fd = new FormData(e.currentTarget);
              props.onSaveAutomation?.({
                name: String(fd.get('name') || ''),
                target: String(fd.get('target') || ''),
                schedule_kind: String(fd.get('schedule_kind') || 'daily'),
                timezone: String(fd.get('timezone') || 'Asia/Shanghai'),
                time: String(fd.get('time') || '09:00'),
                weekday: Number(fd.get('weekday') || 0),
                day: Number(fd.get('day') || 1),
                once_at: String(fd.get('once_at') || ''),
                channel_ids: fd.getAll('channel_id').map(String),
                include_attachments: fd.get('include_attachments') === 'on',
                input_template: String(fd.get('input_template') || ''),
              });
            }}
          >
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>任务名称</span>
                <input name="name" required maxLength={160} />
              </label>
              <label className="rwb-field">
                <span>锁定能力</span>
                <Select name="target" required>
                  {targets.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </Select>
              </label>
              <label className="rwb-field">
                <span>日程</span>
                <Select name="schedule_kind" defaultValue="daily">
                  <option value="daily">每日</option>
                  <option value="weekly">每周</option>
                  <option value="monthly">每月</option>
                  <option value="once">仅一次</option>
                </Select>
              </label>
              <label className="rwb-field">
                <span>IANA 时区</span>
                <input name="timezone" defaultValue="Asia/Shanghai" required />
              </label>
              <label className="rwb-field">
                <span>时间</span>
                <input name="time" type="time" defaultValue="09:00" required />
              </label>
              <label className="rwb-field">
                <span>周几（0=周一）</span>
                <input name="weekday" type="number" min={0} max={6} defaultValue={0} />
              </label>
              <label className="rwb-field">
                <span>每月日期</span>
                <input name="day" type="number" min={1} max={31} defaultValue={1} />
              </label>
              <label className="rwb-field">
                <span>一次执行时间</span>
                <input name="once_at" type="text" placeholder="2026-09-12T09:00:00+08:00" />
              </label>
              <label className="rwb-field">
                <span>交付渠道（可多选）</span>
                <select name="channel_id" multiple className="rwb-select">
                  {channels
                    .filter((c) => c.enabled)
                    .map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} · {c.kind}
                      </option>
                    ))}
                </select>
              </label>
            </div>
            <label className="rwb-check-label">
              <input type="checkbox" name="include_attachments" />
              <span>显式附带研究文件引用</span>
            </label>
            <label className="rwb-field">
              <span>输入模板</span>
              <textarea
                name="input_template"
                required
                maxLength={100000}
                rows={3}
                placeholder="描述每次执行时固定使用的研究目标与边界"
              />
            </label>
            <div className="rwb-action-row">
              <Button data-close-automation-form="" onClick={() => props.onOpenAutomationForm?.(false)}>
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                disabled={props.busy || !targets.length}
              >
                {props.busy ? '保存中…' : '保存计划'}
              </Button>
            </div>
          </form>
        </GlassCard>
      ) : null}

      <details className="delivery-channel-panel">
        <summary>配置外发渠道</summary>
        <div className="rwb-stack-sm">
          <p className="rwb-muted-sm">
            地址、密码、签名秘密和收件人只写入系统凭据库，不写入任务索引或日志。
          </p>
          <form
            data-delivery-channel-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const fd = new FormData(form);
              const payload: Record<string, string> = {};
              for (const [k, v] of fd.entries()) payload[k] = String(v);
              form.querySelectorAll<HTMLInputElement>('input[type="password"]').forEach((el) => {
                el.value = '';
              });
              props.onSaveDeliveryChannel?.(payload);
            }}
          >
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>名称</span>
                <input name="name" required maxLength={160} />
              </label>
              <label className="rwb-field">
                <span>类型</span>
                <Select
                  name="kind"
                  value={channelKind}
                  onChange={(e) => setChannelKind(e.target.value)}
                >
                  <option value="webhook">签名 Webhook</option>
                  <option value="smtp">SMTP</option>
                  <option value="feishu">飞书</option>
                  <option value="wecom">企业微信</option>
                  <option value="dingtalk">钉钉</option>
                </Select>
              </label>
              {channelKind === 'smtp' ? (
                <>
                  <label className="rwb-field">
                    <span>SMTP Host</span>
                    <input name="smtp_host" placeholder="smtp.example.com" />
                  </label>
                  <label className="rwb-field">
                    <span>SMTP Port</span>
                    <input name="smtp_port" type="number" min={1} max={65535} defaultValue="587" />
                  </label>
                  <label className="rwb-field">
                    <span>SMTP 用户名</span>
                    <input name="smtp_username" />
                  </label>
                  <label className="rwb-field">
                    <span>发件人</span>
                    <input name="sender" type="email" />
                  </label>
                  <label className="rwb-field">
                    <span>收件人（逗号分隔）</span>
                    <input name="recipients" placeholder="a@example.com, b@example.com" />
                  </label>
                </>
              ) : (
                <label className="rwb-field">
                  <span>Webhook 地址</span>
                  <input name="endpoint" type="url" placeholder="https://..." />
                </label>
              )}
              <label className="rwb-field">
                <span>密码 / 签名秘密</span>
                <input name="secret" type="password" autoComplete="new-password" />
              </label>
            </div>
            <div className="rwb-action-row">
              <Button type="submit" disabled={props.busy}>
                保存渠道
              </Button>
            </div>
          </form>
          {channels.length ? (
            <div className="rwb-stack-sm">
              {channels.map((ch) => (
                <div key={ch.id} className="rwb-list-row">
                  <span>
                    <strong>{ch.name}</strong> · {ch.kind}
                  </span>
                  <Badge tone={ch.enabled ? 'success' : 'neutral'} size="sm">
                    {ch.enabled ? '已启用' : '已停用'}
                  </Badge>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </details>

      <section className="rwb-plans-section" aria-label="通用 Automation">
        <div className="rwb-plans-sec-head">
          <h2>通用 Automation</h2>
          <p className="rwb-muted-sm">研究失败只允许手动重试；外发失败不会改变研究结果。</p>
        </div>
        {plans.length ? (
          <div className="rwb-plans-list">
            {plans.map((plan) => (
              <article key={plan.id} className="rwb-plan-row">
                <div className="rwb-plan-row-head">
                  <div className="rwb-plan-title-group">
                    <strong>{plan.name}</strong>
                    <span className="rwb-muted-sm">
                      {plan.targetKind} · {plan.targetId}
                    </span>
                    <Badge tone={plan.enabled ? 'success' : 'neutral'} size="sm">
                      {plan.enabled ? '已启用' : '已停用'}
                    </Badge>
                  </div>
                  <div className="rwb-action-row">
                    <Button
                      size="sm"
                      disabled={props.busy}
                      data-run-automation={plan.id}
                      onClick={() => props.onAutomationAction?.(plan.id, 'run')}
                    >
                      立即运行
                    </Button>
                    <Button
                      size="sm"
                      disabled={props.busy}
                      data-enable-automation={plan.enabled ? undefined : plan.id}
                      data-disable-automation={plan.enabled ? plan.id : undefined}
                      onClick={() =>
                        props.onAutomationAction?.(plan.id, plan.enabled ? 'disable' : 'enable')
                      }
                    >
                      {plan.enabled ? '停用' : '启用'}
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      disabled={props.busy}
                      data-delete-automation={plan.id}
                      onClick={() => props.onAutomationAction?.(plan.id, 'delete')}
                    >
                      移除
                    </Button>
                  </div>
                </div>
                <dl className="rwb-detail-facts rwb-plan-facts">
                  <div>
                    <dt>锁定版本</dt>
                    <dd>{plan.targetVersion ? `v${String(plan.targetVersion)}` : '—'}</dd>
                  </div>
                  <div>
                    <dt>下次执行</dt>
                    <dd>{plan.nextRunAt || '未安排'}</dd>
                  </div>
                  <div>
                    <dt>最近运行</dt>
                    <dd>{plan.researchStatusLabel || '尚未运行'}</dd>
                  </div>
                  <div>
                    <dt>交付状态</dt>
                    <dd>{plan.deliveryStatus || '尚未交付'}</dd>
                  </div>
                </dl>
              </article>
            ))}
          </div>
        ) : (
          <StateView title="暂无通用 Automation">
            <p>从已发布的 Skill、Workflow 或报告 Workflow 创建版本锁定的运行计划。</p>
          </StateView>
        )}
      </section>

      <section className="rwb-plans-section" aria-label="最近运行记录">
        <div className="rwb-plans-sec-head">
          <h2>最近运行记录</h2>
          <p className="rwb-muted-sm">研究状态与交付状态分别记录；失败研究仅支持显式手动重试。</p>
        </div>
        {runs.length ? (
          <div className="rwb-plans-list">
            {runs.map((run) => (
              <div key={run.id} className="rwb-list-row rwb-plan-compact-row">
                <div>
                  <strong>{run.id}</strong>
                  <p className="rwb-muted-sm">
                    {run.researchStatusLabel} · 交付 {run.deliveryStatus || '未请求'} ·{' '}
                    {run.scheduledAt || '未安排'}
                  </p>
                </div>
                {run.retryable ? (
                  <Button
                    size="sm"
                    disabled={props.busy}
                    data-retry-automation-run={run.id}
                    onClick={() => props.onAutomationAction?.(run.id, 'retry-run')}
                  >
                    手动重试
                  </Button>
                ) : null}
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">暂无运行记录。</p>
        )}
      </section>

      <section className="rwb-plans-section" aria-label="旧报告日程">
        <div className="rwb-plans-sec-head">
          <h2>旧报告日程</h2>
          <p className="rwb-muted-sm">迁移前旧接口持续可用；仅在对应 Automation 保存成功后停用旧日程。</p>
        </div>
        {legacyItems.length ? (
          <div className="rwb-plans-list">
            {legacyItems.map((item) => (
              <div key={item.id} className="rwb-list-row rwb-plan-compact-row">
                <div>
                  <strong>{item.name}</strong>
                  <p className="rwb-muted-sm">
                    v{item.currentVersion ?? '—'} · 下次 {item.nextRunAt}
                  </p>
                </div>
                <div className="rwb-action-row">
                  <a
                    className="rwb-button"
                    data-report-workflow-detail={item.id}
                    href={sanitizeHref(`#/reports/${encodeURIComponent(item.id)}`)}
                  >
                    查看
                  </a>
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={props.busy}
                    data-migrate-report-schedule={item.id}
                    onClick={() => props.onAutomationAction?.(item.id, 'migrate-legacy')}
                  >
                    迁移
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">没有待迁移的旧报告日程。</p>
        )}
      </section>
    </div>
  );
}

export function SkillsWorkspace(props: SkillsWorkspaceComponentProps) {
  const baseKind = primaryKind(props.kind);
  const subviews = SUBVIEWS[baseKind] || [];
  const kindTabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const pluginHostRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [creationGoal, setCreationGoal] = useState(props.creationDraft?.goal || '');
  const [copyName, setCopyName] = useState(props.copyDraft?.name || '');
  const initialInstituteGroup =
    props.filters.group && INSTITUTE_GROUP_BY_ID.has(props.filters.group)
      ? props.filters.group
      : 'all';
  const [selectedInstituteGroup, setSelectedInstituteGroup] = useState<string>(initialInstituteGroup);
  const [skillCatalogMode, setSkillCatalogMode] = useState<'catalog' | 'team'>('catalog');
  const currentAccount = (
    globalThis as {
      __RWB_ACCOUNT__?: {
        username?: string;
        role?: string;
        primary?: boolean;
        permissions?: { allow_mcp_harness?: boolean };
      };
    }
  ).__RWB_ACCOUNT__;
  const isAdmin = currentAccount?.role === 'admin';
  const isMultiuserSession = Boolean(currentAccount);
  const [harnessModalOpen, setHarnessModalOpen] = useState(false);
  const [harnessStatus, setHarnessStatus] = useState<{
    loaded: boolean;
    allowed: boolean;
    endpointUrl: string;
    lastConnectedAt: number | null;
    lastClientHint: string | null;
  }>(() => ({
    loaded: false,
    allowed: currentAccount?.permissions?.allow_mcp_harness ?? true,
    endpointUrl: '',
    lastConnectedAt: null,
    lastClientHint: null,
  }));
  const harnessAbortRef = useRef<AbortController | null>(null);
  const harnessReqGenRef = useRef(0);

  const loadHarnessStatus = useCallback(async () => {
    if (!isMultiuserSession || typeof fetch !== 'function') return;
    harnessAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    harnessAbortRef.current = controller;
    const reqGen = ++harnessReqGenRef.current;
    try {
      const res = await fetch(withSkillsBase('/api/server/me/mcp-tokens'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (reqGen !== harnessReqGenRef.current || controller?.signal.aborted) return;
      if (!res.ok) return;
      const data = (await res.json().catch(() => null)) as MCPTokensListResponse | null;
      if (reqGen !== harnessReqGenRef.current || controller?.signal.aborted || !data) return;
      setHarnessStatus({
        loaded: true,
        allowed: typeof data.allowed === 'boolean' ? data.allowed : (currentAccount?.permissions?.allow_mcp_harness ?? true),
        endpointUrl: typeof data.endpoint_url === 'string' ? data.endpoint_url : '',
        lastConnectedAt:
          typeof data.last_connected_at === 'number' && Number.isFinite(data.last_connected_at)
            ? data.last_connected_at
            : null,
        lastClientHint:
          typeof data.last_client_hint === 'string' && data.last_client_hint.trim()
            ? data.last_client_hint.trim()
            : null,
      });
    } catch {
      /* silent fallback */
    } finally {
      if (reqGen === harnessReqGenRef.current) {
        harnessAbortRef.current = null;
      }
    }
  }, [isMultiuserSession, currentAccount?.permissions?.allow_mcp_harness]);

  useEffect(() => {
    if (isMultiuserSession) {
      void loadHarnessStatus();
    }
    return () => {
      harnessAbortRef.current?.abort();
      harnessAbortRef.current = null;
      harnessReqGenRef.current += 1;
    };
  }, [isMultiuserSession, loadHarnessStatus]);

  useEffect(() => {
    if (harnessModalOpen && isMultiuserSession) {
      void loadHarnessStatus();
    }
  }, [harnessModalOpen, isMultiuserSession, loadHarnessStatus]);

  const allowHarness = harnessStatus.loaded
    ? harnessStatus.allowed
    : (currentAccount?.permissions?.allow_mcp_harness ?? true);
  const defaultHarnessEndpoint =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}${readSkillsBasePath()}/mcp/harness`
      : '/mcp/harness';

  const [teamTemplates, setTeamTemplates] = useState<SharedTemplateItem[]>([]);
  const [teamLoading, setTeamLoading] = useState(false);
  const [teamError, setTeamError] = useState('');
  const [teamLoaded, setTeamLoaded] = useState(false);
  const [activeTeamTemplate, setActiveTeamTemplate] = useState<SharedTemplateItem | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [publishTitle, setPublishTitle] = useState('');
  const [publishCategory, setPublishCategory] = useState('');
  const [publishSummary, setPublishSummary] = useState('');
  const [publishContent, setPublishContent] = useState('');
  const [publishBusy, setPublishBusy] = useState(false);
  const [publishError, setPublishError] = useState('');
  const [revokeTarget, setRevokeTarget] = useState<SharedTemplateItem | null>(null);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const teamAbortRef = useRef<AbortController | null>(null);
  const teamReqGenRef = useRef(0);

  const loadTeamTemplates = useCallback(async ({ silent = false }: { silent?: boolean } = {}) => {
    if (typeof fetch !== 'function') return;
    teamAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    teamAbortRef.current = controller;
    const reqGen = ++teamReqGenRef.current;
    if (!silent) setTeamLoading(true);
    setTeamError('');
    try {
      const res = await fetch(withSkillsBase('/api/server/shared-templates?kind=skill'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      const data = (await res.json().catch(() => null)) as {
        items?: SharedTemplateItem[];
        error?: { message?: string };
      } | null;
      if (reqGen !== teamReqGenRef.current || controller?.signal.aborted) return;
      if (!res.ok || !data || !Array.isArray(data.items)) {
        throw new Error(data?.error?.message || '读取团队模板失败，请稍后重试。');
      }
      setTeamTemplates(data.items);
      setTeamLoaded(true);
    } catch (err) {
      if (
        reqGen !== teamReqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setTeamError(err instanceof Error ? err.message : '读取团队模板失败，请稍后重试。');
    } finally {
      if (reqGen === teamReqGenRef.current) {
        teamAbortRef.current = null;
        setTeamLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (skillCatalogMode !== 'team') {
      teamAbortRef.current?.abort();
      teamAbortRef.current = null;
      teamReqGenRef.current += 1;
      setTeamLoading(false);
    }
  }, [skillCatalogMode]);

  useEffect(() => () => {
    teamAbortRef.current?.abort();
    teamAbortRef.current = null;
    teamReqGenRef.current += 1;
  }, []);

  useEffect(() => {
    if (skillCatalogMode === 'team' && !teamLoaded && !teamLoading) {
      void loadTeamTemplates();
    }
  }, [skillCatalogMode, teamLoaded, teamLoading, loadTeamTemplates]);

  const handlePublishTemplate = async (event: React.FormEvent) => {
    event.preventDefault();
    if (publishBusy) return;
    const title = publishTitle.trim();
    const content = publishContent.trim();
    if (!title) {
      setPublishError('请输入模板名称。');
      return;
    }
    if (!content) {
      setPublishError('请输入模板 Markdown 内容。');
      return;
    }
    setPublishBusy(true);
    setPublishError('');
    try {
      const res = await fetch(withSkillsBase('/api/server/shared-templates'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          kind: 'skill',
          title,
          category: publishCategory.trim(),
          summary: publishSummary.trim(),
          content,
        }),
      });
      const data = (await res.json().catch(() => null)) as {
        item?: SharedTemplateItem;
        error?: { message?: string };
      } | null;
      if (!res.ok) {
        setPublishError(data?.error?.message || '发布团队模板失败，请重试。');
        return;
      }
      setPublishOpen(false);
      setPublishTitle('');
      setPublishCategory('');
      setPublishSummary('');
      setPublishContent('');
      notifyToast(`已发布团队模板「${title}」`, { tone: 'success' });
      await loadTeamTemplates({ silent: true });
    } catch (err) {
      setPublishError(err instanceof Error ? err.message : '发布团队模板失败，请重试。');
    } finally {
      setPublishBusy(false);
    }
  };

  const handleRevokeTemplate = async () => {
    if (!revokeTarget || revokeBusy) return;
    setRevokeBusy(true);
    try {
      const res = await fetch(
        withSkillsBase(`/api/server/shared-templates/${encodeURIComponent(revokeTarget.id)}`),
        {
          method: 'DELETE',
          credentials: 'same-origin',
        },
      );
      const data = (await res.json().catch(() => null)) as { error?: { message?: string } } | null;
      if (!res.ok) {
        notifyToast(data?.error?.message || '撤回模板失败，请重试。', { tone: 'error' });
        setRevokeTarget(null);
        return;
      }
      if (activeTeamTemplate?.id === revokeTarget.id) {
        setActiveTeamTemplate(null);
      }
      notifyToast(`已撤回「${revokeTarget.title}」`, { tone: 'info' });
      setRevokeTarget(null);
      await loadTeamTemplates({ silent: true });
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '撤回模板失败，请重试。', { tone: 'error' });
      setRevokeTarget(null);
    } finally {
      setRevokeBusy(false);
    }
  };

  useEffect(() => {
    const synced =
      props.filters.group && INSTITUTE_GROUP_BY_ID.has(props.filters.group)
        ? props.filters.group
        : 'all';
    setSelectedInstituteGroup((prev) => (prev === synced ? prev : synced));
  }, [props.filters.group]);
  const selectInstituteGroup = (nextGroup: string) => {
    const normalized = INSTITUTE_GROUP_BY_ID.has(nextGroup) ? nextGroup : 'all';
    setSkillCatalogMode('catalog');
    setSelectedInstituteGroup(normalized);
    props.onFilterChange?.({ group: normalized, source: 'all' });
  };
  const [selectedConnectorSection, setSelectedConnectorSection] = useState<string>('all');
  const [connectorStatusFilter, setConnectorStatusFilter] = useState<'all' | 'ready' | 'pending'>('all');
  const [activeDataToolId, setActiveDataToolId] = useState<string | null>(null);
  const [toolDocTab, setToolDocTab] = useState<'overview' | 'params' | 'example'>('params');
  const [copiedExampleId, setCopiedExampleId] = useState<string | null>(null);
  const [copiedDebugResultId, setCopiedDebugResultId] = useState<string | null>(null);
  const [skillDocTab, setSkillDocTab] = useState<'guide' | 'contract' | 'tools' | 'manage'>('guide');
  const [copiedSkillGuideId, setCopiedSkillGuideId] = useState<string | null>(null);
  const [expandedProviderKeys, setExpandedProviderKeys] = useState<Record<string, boolean>>({});
  const [hideVersionSnapshot, setHideVersionSnapshot] = useState<boolean>(false);
  const copyTimerRef = useRef<number | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const triggerTransientCopy = useCallback(
    (setter: React.Dispatch<React.SetStateAction<string | null>>, id: string) => {
      setter(id);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        copyTimerRef.current = null;
        setter((prev) => (prev === id ? null : prev));
      }, 1800);
    },
    [],
  );
  useEffect(() => () => {
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
  }, []);
  const [skillUsageMap, setSkillUsageMap] = useState<Record<string, SkillUsageRecord>>(() =>
    readSkillUsageMap(),
  );
  const [harnessHasPrimarySkill, setHarnessHasPrimarySkill] = useState<boolean>(() =>
    typeof window !== 'undefined'
      ? Boolean((window as unknown as Record<string, unknown>).__RWB_HARNESS_HAS_PRIMARY_SKILL__)
      : false,
  );
  const [debugInputMode, setDebugInputMode] = useState<'form' | 'json'>('form');
  const [debugFormValues, setDebugFormValues] = useState<Record<string, string>>({});
  const [debugJsonText, setDebugJsonText] = useState<string>('{}');
  const [debugRefresh, setDebugRefresh] = useState<boolean>(false);
  const [debugBusy, setDebugBusy] = useState<boolean>(false);
  const [debugResult, setDebugResult] = useState<ToolLiveDebugResult | null>(null);
  const [debugResultView, setDebugResultView] = useState<'table' | 'json'>('table');
  const [liveTelemetryMap, setLiveTelemetryMap] = useState<
    Record<string, { lastSource: string; lastStatus: string; lastLatencyMs: number; lastCacheHit: boolean; lastAt: string }>
  >({});
  const previewDialogId = props.previewDialog?.id || null;
  const previewVersionDetailNum = props.previewDialog?.versionDetail?.version ?? null;
  useEffect(() => {
    setSkillDocTab('guide');
    setCopiedSkillGuideId(null);
    setHideVersionSnapshot(false);
  }, [previewDialogId]);
  useEffect(() => {
    if (previewVersionDetailNum != null) setHideVersionSnapshot(false);
  }, [previewVersionDetailNum]);
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onUsageUpdated = () => setSkillUsageMap(readSkillUsageMap());
    const onHarnessState = (e: Event) => {
      const detail = (e as CustomEvent<{ hasPrimarySkill?: boolean }>).detail || {};
      setHarnessHasPrimarySkill(Boolean(detail.hasPrimarySkill));
    };
    window.addEventListener('rwb:skill-usage-updated', onUsageUpdated);
    window.addEventListener('rwb:harness-state', onHarnessState);
    return () => {
      window.removeEventListener('rwb:skill-usage-updated', onUsageUpdated);
      window.removeEventListener('rwb:harness-state', onHarnessState);
    };
  }, []);
  useEffect(() => {
    if (!activeDataToolId) {
      setDebugResult(null);
      setDebugBusy(false);
      return;
    }
    const found = (props.tools || []).find((t) => t.id === activeDataToolId);
    const parsedExample = parseExampleArguments(found?.doc?.example || '');
    const initialForm: Record<string, string> = {};
    for (const p of found?.doc?.parameters || []) {
      if (p.name === 'request_id') continue;
      const val = parsedExample[p.name];
      initialForm[p.name] =
        val === undefined || val === null
          ? ''
          : typeof val === 'string'
            ? val
            : JSON.stringify(val);
    }
    setDebugFormValues(initialForm);
    setDebugJsonText(
      Object.keys(parsedExample).length
        ? JSON.stringify(parsedExample, null, 2)
        : buildSchemaExampleJson(found?.parameters),
    );
    setDebugInputMode('form');
    setDebugRefresh(false);
    setDebugResult(null);
    setDebugResultView('table');
    setDebugBusy(false);
    setExpandedProviderKeys({});
    setCopiedDebugResultId(null);
  }, [activeDataToolId]);

  const toggleSkillPin = (skillId: string) => {
    setSkillUsageMap((prev) => {
      const current = prev[skillId] || {};
      const next = {
        ...prev,
        [skillId]: {
          ...current,
          pinned: !current.pinned,
        },
      };
      writeSkillUsageMap(next);
      return next;
    });
  };
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [importClosing, setImportClosing] = useState(false);
  const [importDragActive, setImportDragActive] = useState(false);
  const [importModalError, setImportModalError] = useState('');
  const importCloseTimerRef = useRef<number | null>(null);
  const [queryDraft, setQueryDraft] = useState(props.filters.query || '');
  const queryComposingRef = useRef(false);

  const requestCloseImportModal = useCallback(() => {
    if (!importModalOpen || importClosing) return;
    setImportDragActive(false);
    setImportModalError('');
    if (
      typeof window === 'undefined' ||
      typeof window.matchMedia !== 'function' ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      document.documentElement?.dataset?.motion === 'reduced'
    ) {
      setImportModalOpen(false);
      return;
    }
    setImportClosing(true);
    importCloseTimerRef.current = window.setTimeout(() => {
      importCloseTimerRef.current = null;
      setImportClosing(false);
      setImportModalOpen(false);
    }, 170);
  }, [importModalOpen, importClosing]);

  useEffect(() => () => {
    if (importCloseTimerRef.current !== null) window.clearTimeout(importCloseTimerRef.current);
  }, []);

  const handleImportSelectedFile = useCallback(
    (file: File | null | undefined) => {
      if (!file) return;
      const lower = (file.name || '').toLowerCase();
      if (!lower.endsWith('.md') && !lower.endsWith('.zip')) {
        setImportModalError('仅支持 .md 或 .zip 格式的技能文件。');
        return;
      }
      setImportModalError('');
      setImportDragActive(false);
      setImportClosing(false);
      setImportModalOpen(false);
      props.onImportCapabilityFile?.(file);
    },
    [props.onImportCapabilityFile],
  );

  useEffect(() => {
    if (!importModalOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        requestCloseImportModal();
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => {
      window.removeEventListener('keydown', onKeyDown, true);
    };
  }, [importModalOpen, requestCloseImportModal]);

  useEffect(() => {
    if (!queryComposingRef.current) {
      setQueryDraft(props.filters.query || '');
    }
  }, [props.filters.query]);

  const handleQueryChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const next = event.target.value;
    setQueryDraft(next);
    if (!queryComposingRef.current) {
      props.onFilterChange?.({ query: next });
    }
  };

  const handleQueryCompositionStart = () => {
    queryComposingRef.current = true;
  };

  const handleQueryCompositionEnd = (event: React.CompositionEvent<HTMLInputElement>) => {
    queryComposingRef.current = false;
    const next = event.currentTarget.value;
    setQueryDraft(next);
    props.onFilterChange?.({ query: next });
  };

  useEffect(() => {
    setCreationGoal(props.creationDraft?.goal || '');
  }, [props.creationDraft?.goal]);

  useEffect(() => {
    if (props.formMode === 'copy' && props.copyDraft) {
      setCopyName(
        props.copyDraft.name ||
          (props.copyDraft.sourceName ? `${props.copyDraft.sourceName}（自定义）` : ''),
      );
    }
  }, [props.formMode, props.copyDraft?.id, props.copyDraft?.name, props.copyDraft?.sourceName]);

  const isPluginView = baseKind === 'plugin' && !props.formMode;
  useEffect(() => {
    if (!isPluginView) {
      props.onMountPluginHost?.(null);
      return;
    }
    props.onMountPluginHost?.(pluginHostRef.current);
    return () => props.onMountPluginHost?.(null);
  }, [isPluginView, props.onMountPluginHost]);

  const handleKindTabKeyDown = (event: React.KeyboardEvent, idx: number) => {
    let nextIdx = -1;
    if (event.key === 'ArrowRight') nextIdx = (idx + 1) % KIND_TABS.length;
    else if (event.key === 'ArrowLeft') nextIdx = (idx - 1 + KIND_TABS.length) % KIND_TABS.length;
    else if (event.key === 'Home') nextIdx = 0;
    else if (event.key === 'End') nextIdx = KIND_TABS.length - 1;
    if (nextIdx < 0) return;
    event.preventDefault();
    const targetKind = KIND_TABS[nextIdx].id;
    kindTabRefs.current[nextIdx]?.focus();
    props.onKindChange?.(targetKind);
  };

  const rawFormOverlay =
    props.formMode === 'editor' && props.editorDraft ? (
      <CapabilityEditorForm
        draft={props.editorDraft}
        items={props.entries}
        tools={props.tools || []}
        busy={props.busy}
        onSave={props.onSaveEditorDraft}
        onCancel={props.onCancelForm}
        onImportFile={props.onImportCapabilityFile}
        onEditorAction={props.onEditorAction}
      />
    ) : props.formMode === 'conversation' && props.creationDraft ? (
      <div
        className="rwb-editor-backdrop"
        data-rwb-react-skills="true"
        onPointerDown={(e) => {
          if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
        }}
      >
        <div
          className="rwb-editor-stage"
          onPointerDown={(e) => {
            if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
          }}
        >
          <div className="rwb-editor-card-wrap">
            <GlassCard
              className="capability-editor"
              title={`对话创建 ${props.creationDraft.kind === 'workflow' ? 'Workflow' : 'Skill'}`}
            >
              <form
                id="cap-creation-form"
                className="rwb-stack-sm"
                onSubmit={(e) => {
                  e.preventDefault();
                  props.onSubmitCreation?.(creationGoal);
                }}
              >
                <label className="rwb-field" htmlFor="cap-goal">
                  <span>描述目标、输入和希望的交付</span>
                  <textarea
                    id="cap-goal"
                    name="goal"
                    rows={4}
                    required
                    value={creationGoal}
                    onChange={(e) => setCreationGoal(e.target.value)}
                  />
                </label>
                <div className="rwb-action-row">
                  <Button type="submit" variant="primary" disabled={props.busy}>
                    创建会话并准备草稿
                  </Button>
                  <Button data-cap-cancel-edit="" disabled={props.busy} onClick={props.onCancelForm}>
                    取消
                  </Button>
                </div>
              </form>
            </GlassCard>
          </div>
        </div>
      </div>
    ) : props.formMode === 'copy' && props.copyDraft ? (
      <div
        className="rwb-editor-backdrop"
        data-rwb-react-skills="true"
        onPointerDown={(e) => {
          if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
        }}
      >
        <div
          className="rwb-editor-stage"
          onPointerDown={(e) => {
            if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
          }}
        >
          <div className="rwb-editor-card-wrap">
            <GlassCard className="capability-editor" title={`复制并定制 · ${props.copyDraft.sourceName}`}>
              <form
                id="cap-copy-form"
                className="rwb-stack-sm"
                onSubmit={(e) => {
                  e.preventDefault();
                  const trimmed = copyName.trim();
                  if (!trimmed) return;
                  props.onSubmitCopy?.({ name: trimmed, slug: '' });
                }}
              >
                <p className="rwb-muted-sm">
                  将基于「{props.copyDraft.sourceName}」创建一份属于你的独立副本，创建后立即进入编辑器自由修改指令与绑定工具。
                </p>
                {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
                <label className="rwb-field">
                  <span>新技能名称</span>
                  <input
                    name="copy-name"
                    required
                    maxLength={120}
                    placeholder="输入自定义技能名称"
                    value={copyName}
                    onChange={(e) => setCopyName(e.target.value)}
                  />
                </label>
                <div className="rwb-action-row">
                  <Button data-cap-cancel-edit="" disabled={props.busy} onClick={props.onCancelForm}>
                    取消
                  </Button>
                  <Button type="submit" variant="primary" disabled={props.busy || !copyName.trim()}>
                    {props.busy ? '创建中…' : '创建并开始编辑'}
                  </Button>
                </div>
              </form>
            </GlassCard>
          </div>
        </div>
      </div>
    ) : null;

  const formOverlay =
    rawFormOverlay && props.formMode !== 'editor' && typeof document !== 'undefined'
      ? createPortal(rawFormOverlay, document.body)
      : rawFormOverlay;

  if (props.formMode === 'manage' && props.manageDetail) {
    const md = props.manageDetail;
    const rawWrap = (md.raw || {}) as Record<string, unknown>;
    const rawDetail = ((md.kind === 'capability' ? rawWrap.detail : null) || rawWrap) as Record<string, unknown>;
    const metadata = (rawDetail.metadata || {}) as Record<string, unknown>;
    const draft = (rawDetail.draft || {}) as Record<string, unknown>;
    const checks = rawDetail.checks as
      | {
          valid?: boolean;
          status?: string;
          issues?: Array<{ code?: string; message?: string; path?: string }>;
          bindings?: Array<{ id?: string; version?: number; native_name?: string }>;
        }
      | undefined;
    const readiness = rawDetail.readiness as
      | {
          status?: string;
          missing?: Array<{ code?: string; capability?: string }>;
          omitted_sections?: string[];
        }
      | undefined;
    const reportCfg = (metadata.report_workflow || null) as Record<string, unknown> | null;
    const canEdit = md.kind === 'capability' && !rawDetail.builtin && rawDetail.kind !== 'method';
    const hasVersion = Boolean(rawDetail.version);
    const enabled = Boolean(rawDetail.enabled);
    const checksValid = Boolean(checks?.valid);
    const selectable =
      md.kind === 'capability'
        ? rawWrap.selectable !== undefined
          ? Boolean(rawWrap.selectable)
          : Boolean(rawDetail.enabled && rawDetail.version)
        : false;
    const eligibilityReason = typeof rawWrap.eligibilityReason === 'string' ? rawWrap.eligibilityReason : '';
    const versions = Array.isArray(rawWrap.versions)
      ? (rawWrap.versions as Array<{ version: number; current?: boolean }>)
      : [];
    const versionDetail = (rawWrap.versionDetail || null) as Record<string, unknown> | null;
    const runningSessionWarning = Boolean(rawWrap.running);
    const matchedEntry = props.entries.find((item) => item.id === md.id) || null;
    const capabilityInputs = Array.isArray(metadata.inputs)
      ? (metadata.inputs as Array<{ label?: string; name?: string; type?: string; required?: boolean }>)
      : [];
    const requiredTools = Array.isArray(metadata.required_tools)
      ? (metadata.required_tools as string[])
      : [];
    const workflowSteps = Array.isArray(rawDetail.steps)
      ? (rawDetail.steps as Array<{
          type?: string;
          title?: string;
          instruction?: string;
          skill_id?: string;
          tools?: string[];
        }>)
      : [];
    const draftFiles = Array.isArray(draft.files)
      ? (draft.files as Array<{ path?: string; size?: number; sha256?: string; content?: string }>)
      : [];

    const buildCapabilityExportHref = (capId: string, version: number): string | null => {
      if (!/^[a-z0-9-]{1,100}$/.test(capId) || !Number.isInteger(version) || version <= 0) {
        return null;
      }
      const url = sanitizeHref(`/api/research/capabilities/${capId}/versions/${version}/export`);
      return url && url !== '#' ? url : null;
    };

    const readinessLabelMap: Record<string, string> = {
      available: '声明范围可用',
      limited: '有限可用',
      unavailable: '不可用',
      unverified: '尚未验证',
    };
    const readinessMissingMap: Record<string, string> = {
      data_probe_required: '需完成最小数据探测',
      data_semantics_not_equivalent: '数据口径不等价',
      data_semantics_unverified: '数据口径未验证',
      data_contract_missing: '数据依赖声明待补齐',
      data_dependency_unavailable: '所需数据源当前不可用',
      model_tool_capability_unverified: '模型工具能力未验证',
      capability_disabled: '能力尚未启用',
    };
    const dataLabels: Record<string, string> = {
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
    };

    return (
      <div className="rwb-skills-workspace" data-rwb-react-skills="true">
        <GlassCard
          className="capability-detail"
          title={md.title}
          subtitle={md.subtitle}
          actions={
            <Button data-cap-close="" disabled={props.busy} onClick={props.onCancelForm}>
              关闭详情
            </Button>
          }
        >
          <div className="rwb-stack-sm">
            {md.description ? <p>{md.description}</p> : null}

            {md.kind === 'capability' ? (
              <>
                <details className="rwb-editor-section">
                  <summary>能力信息与依赖</summary>
                  <dl className="rwb-detail-facts">
                    <div>
                      <dt>技术 ID / 原生名称</dt>
                      <dd className="rwb-mono-sm">
                        {String(rawDetail.id || md.id)} / {String(rawDetail.native_name || '尚未发布')}
                      </dd>
                    </div>
                    <div>
                      <dt>分类 / 来源</dt>
                      <dd>
                        {String(rawDetail.category || '未分类')} / {String(rawDetail.source || '未知')}
                      </dd>
                    </div>
                    <div>
                      <dt>适用场景</dt>
                      <dd>
                        {Array.isArray(metadata.scenarios) && metadata.scenarios.length
                          ? metadata.scenarios.join('、')
                          : '未声明'}
                      </dd>
                    </div>
                    <div>
                      <dt>默认输出（显式格式优先）</dt>
                      <dd>
                        {Array.isArray(metadata.default_formats) && metadata.default_formats.length
                          ? metadata.default_formats.join('、')
                          : '无需文件'}
                      </dd>
                    </div>
                    <div>
                      <dt>所需工具（不授予权限）</dt>
                      <dd>
                        {requiredTools.length ? (
                          <div className="rwb-action-row">
                            {requiredTools.map((toolId) => (
                              <Button
                                key={`detail-req-tool-${toolId}`}
                                size="sm"
                                data-tool-detail={toolId}
                                onClick={() => {
                                  setToolDocTab('params');
                                  setCopiedExampleId(null);
                                  setActiveDataToolId(toolId);
                                }}
                              >
                                {DATAHUB_TOOL_TITLES[toolId] || RUNTIME_TOOL_META[toolId]?.name || toolId}
                              </Button>
                            ))}
                          </div>
                        ) : (
                          '无'
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt>依赖（不自动安装）</dt>
                      <dd>
                        {Array.isArray(metadata.dependencies) && metadata.dependencies.length
                          ? metadata.dependencies.join('、')
                          : '无额外依赖'}
                      </dd>
                    </div>
                  </dl>
                </details>

                <section className="rwb-editor-section">
                  <h3>输入与文件要求</h3>
                  {capabilityInputs.length ? (
                    <ul className="rwb-resource-list">
                      {capabilityInputs.map((input, idx) => (
                        <li key={`cap-input-item-${idx}`}>
                          <span>
                            {input.label || input.name || '参数'} · {input.name || '—'} ·{' '}
                            {input.type || 'text'}
                          </span>
                          <Badge size="sm">{input.required ? '必填' : '可选'}</Badge>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="rwb-muted-sm">无显式输入要求</p>
                  )}
                </section>

                {eligibilityReason ? (
                  <StatusBanner tone={selectable ? 'info' : 'warning'}>{eligibilityReason}</StatusBanner>
                ) : null}

                <div className="rwb-action-row">
                  <Button
                    disabled={props.busy || !selectable}
                    data-use-skill={rawDetail.kind !== 'method' ? md.id : undefined}
                    data-use-method={rawDetail.kind === 'method' ? md.id : undefined}
                    onClick={(e) => {
                      e.stopPropagation();
                      const entry: CapabilityWorkspaceEntry = matchedEntry || {
                        id: md.id,
                        kind: (rawDetail.kind === 'workflow'
                          ? 'workflow'
                          : rawDetail.kind === 'method'
                            ? 'method'
                            : 'skill') as SkillsKindFilter,
                        name: md.title,
                        description: md.description || '',
                        category: String(rawDetail.category || ''),
                        source: String(rawDetail.source || ''),
                        sourceKey: rawDetail.builtin ? 'builtin' : 'mine',
                        status: String(rawDetail.status || ''),
                        statusLabel: String(rawWrap.statusLabel || ''),
                        available: selectable,
                      };
                      props.onUseEntry?.(entry);
                    }}
                  >
                    带入 Harness Agent
                  </Button>
                  <Button
                    data-cap-copy=""
                    disabled={props.busy}
                    onClick={() => props.onCapabilityAction?.(md.id, 'copy')}
                  >
                    复制为我的能力
                  </Button>
                  {canEdit ? (
                    <>
                      <Button
                        data-cap-edit=""
                        disabled={props.busy}
                        onClick={() => props.onCapabilityAction?.(md.id, 'edit')}
                      >
                        编辑草稿
                      </Button>
                      <Button
                        data-cap-action="check"
                        disabled={props.busy}
                        onClick={() => props.onCapabilityAction?.(md.id, 'check')}
                      >
                        检查草稿
                      </Button>
                      <Button
                        variant="primary"
                        data-cap-action="publish"
                        disabled={props.busy || !checksValid}
                        onClick={() => props.onCapabilityAction?.(md.id, 'publish')}
                      >
                        发布新版本
                      </Button>
                    </>
                  ) : null}
                  {hasVersion ? (
                    <Button
                      variant={enabled ? 'danger' : 'secondary'}
                      data-cap-action={enabled ? 'disable' : 'enable'}
                      disabled={props.busy}
                      onClick={() =>
                        props.onCapabilityAction?.(md.id, enabled ? 'disable' : 'enable')
                      }
                    >
                      {enabled ? '停用' : '启用'}
                    </Button>
                  ) : null}
                  <Button
                    data-cap-versions=""
                    disabled={props.busy}
                    onClick={() => props.onCapabilityVersionAction?.(md.id, 'versions')}
                  >
                    查看版本
                  </Button>
                </div>

                {runningSessionWarning ? (
                  <StatusBanner tone="warning">
                    会话列表显示有活动回合，可能尚未刷新；可保存草稿，发布等操作由后端确认全局活动状态。
                  </StatusBanner>
                ) : null}

                <section className="cap-readiness rwb-editor-section" aria-label="数据准入范围">
                  <h3>
                    数据准入：{readiness ? readinessLabelMap[String(readiness.status || '')] || '尚未验证' : '尚未验证'}
                  </h3>
                  <p className="rwb-muted-sm">
                    该范围独立于模型凭据、服务健康和真实推理；提交与每次调用仍由后端重检。
                  </p>
                  {Array.isArray(readiness?.missing)
                    ? readiness.missing.map((item, idx) => (
                        <StatusBanner key={`readiness-miss-${idx}`} tone="warning">
                          {readinessMissingMap[String(item.code || '')] || '条件尚未满足'}
                          {item.capability ? ` · ${item.capability}` : ''}
                        </StatusBanner>
                      ))
                    : null}
                  {Array.isArray(readiness?.omitted_sections) && readiness.omitted_sections.length ? (
                    <p className="rwb-muted-sm">本次省略：{readiness.omitted_sections.join('、')}</p>
                  ) : null}
                </section>

                <section className="cap-checks rwb-editor-section" aria-label="导入与发布检查">
                  <h3>
                    {checks
                      ? `${checks.valid ? '静态检查通过' : '检查未通过'} · ${String(checks.status || '')}`
                      : '尚无检查结果。保存后执行检查。'}
                  </h3>
                  <p className="rwb-muted-sm">
                    检查不执行代码，不证明脚本或资料绝对安全。脚本需逐项人工审查，不会自动安装依赖。
                  </p>
                  {Array.isArray(checks?.issues)
                    ? checks.issues.map((issue, idx) => (
                        <StatusBanner key={`check-issue-${idx}`} tone="danger">
                          <strong>{issue.code}</strong> {issue.message}
                          {issue.path ? ` · ${issue.path}` : ''}
                        </StatusBanner>
                      ))
                    : null}
                </section>

                {reportCfg ? (
                  <section className="report-workflow-detail rwb-editor-section" aria-label="报告 Workflow 管理">
                    <div className="rwb-section-head">
                      <div>
                        <span className="eyebrow">报告 Workflow</span>
                        <h3>模板、底稿与运行约束</h3>
                      </div>
                      <Badge size="sm">包版本 v{String(reportCfg.package_version || '—')}</Badge>
                    </div>
                    <p className="rwb-muted-sm">
                      报告专属文件属于此 Workflow 版本；Claw 运行时复制母版并锁定版本，不在这里直接执行。
                    </p>
                    {Array.isArray(reportCfg.resources) && reportCfg.resources.length ? (
                      <ul className="rwb-resource-list">
                        {(reportCfg.resources as Array<{ role?: string; name?: string; path?: string }>).map(
                          (res, idx) => (
                            <li key={`rw-res-${idx}`}>
                              <span>{res.name || res.path}</span>
                              <code>{res.path}</code>
                            </li>
                          ),
                        )}
                      </ul>
                    ) : null}
                  </section>
                ) : null}

                {rawDetail.kind === 'workflow' ? (
                  <section className="workflow-plan rwb-editor-section" aria-label="Workflow 预设步骤">
                    <h3>Workflow 预设步骤 · v{String(rawDetail.version || '草稿')}</h3>
                    {workflowSteps.length ? (
                      <ol className="rwb-resource-list">
                        {workflowSteps.map((step, idx) => (
                          <li key={`wf-step-${idx}`}>
                            <div>
                              <Badge size="sm">{step.type || '步骤'}</Badge>{' '}
                              <strong>{step.title || `步骤 ${idx + 1}`}</strong>
                              <p className="rwb-muted-sm">{step.instruction}</p>
                            </div>
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p className="rwb-muted-sm">尚未载入此版本的步骤。</p>
                    )}
                  </section>
                ) : null}

                <details className="package-source rwb-editor-section">
                  <summary>
                    当前候选指令与文件{rawDetail.has_draft ? '（未发布）' : ''}
                  </summary>
                  <pre className="rwb-pre-code">
                    {String(draft.instructions || 'Workflow 将由服务端编译为原生步骤模板。')}
                  </pre>
                  {draftFiles.map((file, idx) => (
                    <details key={`pkg-file-${idx}`} className="package-file">
                      <summary>
                        {file.path} · {file.size ?? '大小未知'} B
                      </summary>
                      <p className="rwb-mono-sm">SHA256：{file.sha256 || '保存后计算'}</p>
                      {typeof file.content === 'string' ? (
                        <pre className="rwb-pre-code">{file.content}</pre>
                      ) : (
                        <p className="rwb-muted-sm">二进制资源；通过版本导出下载，不在页面执行或直接渲染。</p>
                      )}
                    </details>
                  ))}
                </details>

                {versions.length ? (
                  <section className="cap-versions rwb-editor-section">
                    <h3>不可变版本</h3>
                    <ul className="rwb-resource-list">
                      {versions.map((ver) => {
                        const exportHref = buildCapabilityExportHref(md.id, ver.version);
                        return (
                          <li key={`cap-ver-${ver.version}`} className="version-row">
                            <span>
                              v{ver.version}
                              {ver.current ? ' · 当前' : ''}
                            </span>
                            <div className="rwb-action-row">
                              <Button
                                size="sm"
                                data-cap-version={String(ver.version)}
                                disabled={props.busy}
                                onClick={() =>
                                  props.onCapabilityVersionAction?.(md.id, 'versionDetail', ver.version)
                                }
                              >
                                查看内容
                              </Button>
                              {exportHref ? (
                                <a className="rwb-button rwb-button--sm" download href={exportHref}>
                                  导出 v{ver.version} ZIP
                                </a>
                              ) : null}
                              {!ver.current ? (
                                <Button
                                  size="sm"
                                  data-cap-rollback={String(ver.version)}
                                  disabled={props.busy}
                                  onClick={() =>
                                    props.onCapabilityVersionAction?.(md.id, 'rollback', ver.version)
                                  }
                                >
                                  回滚到此版本
                                </Button>
                              ) : null}
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  </section>
                ) : null}

                {versionDetail ? (
                  <section className="version-detail rwb-editor-section">
                    <h3>只读版本 v{String(versionDetail.version || '')}</h3>
                    <pre className="rwb-pre-code">
                      {JSON.stringify(versionDetail.metadata || {}, null, 2)}
                    </pre>
                    <pre className="rwb-pre-code">{String(versionDetail.instructions || '')}</pre>
                    {Array.isArray(versionDetail.files)
                      ? (versionDetail.files as Array<{ path?: string; size?: number; sha256?: string; content?: string }>).map(
                          (file, idx) => (
                            <details key={`ver-file-${idx}`} className="package-file">
                              <summary>
                                {file.path} · {file.size ?? '大小未知'} B
                              </summary>
                              <p className="rwb-mono-sm">SHA256：{file.sha256 || '未记录'}</p>
                              {typeof file.content === 'string' ? (
                                <pre className="rwb-pre-code">{file.content}</pre>
                              ) : null}
                            </details>
                          ),
                        )
                      : null}
                  </section>
                ) : null}
              </>
            ) : null}

            {md.kind === 'tool' ? (
              <>
                <dl className="rwb-detail-facts">
                  <div>
                    <dt>技术 ID</dt>
                    <dd className="rwb-mono-sm">{String(rawDetail.id || md.id)}</dd>
                  </div>
                  <div>
                    <dt>来源</dt>
                    <dd>
                      {String(rawDetail.source || '未提供')} {String(rawDetail.source_commit || '')}
                    </dd>
                  </div>
                  <div>
                    <dt>审批</dt>
                    <dd>{String(rawDetail.approval || '未声明')}</dd>
                  </div>
                </dl>
                {Array.isArray(rawDetail.conditions) && rawDetail.conditions.length ? (
                  <ul className="rwb-resource-list">
                    {(rawDetail.conditions as string[]).map((cond, idx) => (
                      <li key={`tool-cond-${idx}`}>{cond}</li>
                    ))}
                  </ul>
                ) : null}
                <details className="rwb-editor-section">
                  <summary>参数 schema 与资料来源</summary>
                  <pre className="rwb-pre-code">
                    {JSON.stringify(rawDetail.parameters || {}, null, 2)}
                  </pre>
                  <pre className="rwb-pre-code">
                    {JSON.stringify(rawDetail.data_sources || {}, null, 2)}
                  </pre>
                </details>
                {rawDetail.selectable ? (
                  <div className="rwb-action-row">
                    <Button
                      variant="primary"
                      data-use-tool={md.id}
                      disabled={props.busy}
                      onClick={(e) => {
                        e.stopPropagation();
                        const entry: CapabilityWorkspaceEntry = matchedEntry || {
                          id: md.id,
                          kind: 'tool',
                          name: md.title,
                          description: md.description || '',
                          category: 'tool',
                          source: String(rawDetail.source || 'Tool'),
                          sourceKey: 'builtin',
                          status: 'selectable',
                          statusLabel: '可选工具',
                          available: true,
                        };
                        props.onUseEntry?.(entry);
                      }}
                    >
                      带入 Harness Agent
                    </Button>
                  </div>
                ) : (
                  <p className="rwb-muted-sm">Agent 内部控制工具，不可单独选择。</p>
                )}
              </>
            ) : null}

            {md.kind === 'data_capability' ? (
              <>
                <dl className="rwb-detail-facts">
                  <div>
                    <dt>工具 ID</dt>
                    <dd className="rwb-mono-sm">{String(rawDetail.tool_id || '')}</dd>
                  </div>
                  <div>
                    <dt>市场 / 资产</dt>
                    <dd>
                      {Array.isArray(rawDetail.markets) ? rawDetail.markets.join('、') : '—'} /{' '}
                      {Array.isArray(rawDetail.assets) ? rawDetail.assets.join('、') : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>参数</dt>
                    <dd>
                      {Array.isArray(rawDetail.parameters)
                        ? (rawDetail.parameters as Array<{ name?: string }>)
                            .map((p) => p.name || '')
                            .filter(Boolean)
                            .join('、')
                        : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>返回字段</dt>
                    <dd>{Array.isArray(rawDetail.fields) ? rawDetail.fields.join('、') : '—'}</dd>
                  </div>
                  <div>
                    <dt>候选 / 可调用来源</dt>
                    <dd>
                      {String(rawDetail.source_count ?? 0)} /{' '}
                      {String(rawDetail.callable_source_count ?? 0)}
                    </dd>
                  </div>
                </dl>
                <h3>来源矩阵</h3>
                <div className="source-matrix rwb-editor-section">
                  {Array.isArray(rawDetail.bindings) && rawDetail.bindings.length ? (
                    <ul className="rwb-resource-list">
                      {(rawDetail.bindings as Array<{
                        priority?: number;
                        datasets?: string[];
                        implemented?: boolean;
                        source?: { name?: string; readiness?: { health?: string } };
                      }>).map((binding, idx) => (
                        <li key={`dc-binding-${idx}`}>
                          <div>
                            <strong>{binding.source?.name || '来源'}</strong>
                            <p className="rwb-muted-sm">
                              优先级 {binding.priority ?? '—'} ·{' '}
                              {Array.isArray(binding.datasets) ? binding.datasets.join('、') : ''}
                            </p>
                          </div>
                          <span>
                            {binding.implemented ? '能力已适配' : '能力仅登记'} ·{' '}
                            {dataLabels[String(binding.source?.readiness?.health || '')] ||
                              String(binding.source?.readiness?.health || '')}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="rwb-muted-sm">尚无绑定来源。</p>
                  )}
                </div>
                {Number(rawDetail.callable_source_count || 0) > 0 ? (
                  <div className="rwb-action-row">
                    <Button
                      variant="primary"
                      data-use-data-tool={String(rawDetail.tool_id || '')}
                      disabled={props.busy}
                      onClick={(e) => {
                        e.stopPropagation();
                        const entry: CapabilityWorkspaceEntry = matchedEntry || {
                          id: md.id,
                          kind: 'data',
                          name: md.title,
                          description: md.description || '',
                          category: String(rawDetail.category || 'data'),
                          source: 'DataHub',
                          sourceKey: 'builtin',
                          status: 'ready',
                          statusLabel: '可调用',
                          available: true,
                          toolId: String(rawDetail.tool_id || ''),
                        };
                        props.onUseEntry?.(entry);
                      }}
                    >
                      带入 Harness Agent
                    </Button>
                  </div>
                ) : (
                  <StatusBanner tone="warning">目前没有完成适配且满足配置的来源，不能运行。</StatusBanner>
                )}
              </>
            ) : null}

            {md.kind === 'data_source' ? (
              <>
                {(() => {
                  const srcReadiness = (rawDetail.readiness || {}) as Record<string, unknown>;
                  const truthItems = [
                    ['代码存在', Boolean(srcReadiness.code_exists)],
                    ['DataHub 已适配', Boolean(srcReadiness.integration_completed)],
                    ['配置齐备', Boolean(srcReadiness.configured)],
                    ['依赖齐备', Boolean(srcReadiness.dependency_ready)],
                    ['允许调用', Boolean(srcReadiness.allowed)],
                    ['当前可调用', Boolean(srcReadiness.callable)],
                  ] as const;
                  return (
                    <>
                      {md.id === 'mysql' ? (
                        <div className="rwb-action-row">
                          <a
                            className="rwb-button rwb-button--sm"
                            href={sanitizeHref('#/settings/data?connection=mysql')}
                          >
                            配置连接
                          </a>
                        </div>
                      ) : null}
                      <div className="rwb-truth-strip" aria-label="来源就绪状态">
                        {truthItems.map(([label, val]) => (
                          <Badge key={label} size="sm" tone={val ? 'success' : 'neutral'}>
                            {val ? '● ' : '○ '}
                            {label}
                          </Badge>
                        ))}
                      </div>
                      <dl className="rwb-detail-facts">
                        <div>
                          <dt>鉴权</dt>
                          <dd>
                            {dataLabels[String(rawDetail.auth_type || '')] ||
                              String(rawDetail.auth_type || '')}
                            ；仅显示配置项名称：
                            {Array.isArray(rawDetail.config_keys) && rawDetail.config_keys.length
                              ? (rawDetail.config_keys as string[]).join('、')
                              : '无'}
                          </dd>
                        </div>
                        <div>
                          <dt>依赖</dt>
                          <dd>
                            {Array.isArray(rawDetail.dependencies) && rawDetail.dependencies.length
                              ? (rawDetail.dependencies as string[]).join('、')
                              : '无额外依赖'}
                          </dd>
                        </div>
                        <div>
                          <dt>市场</dt>
                          <dd>
                            {Array.isArray(rawDetail.markets) ? (rawDetail.markets as string[]).join('、') : '—'}
                          </dd>
                        </div>
                        <div>
                          <dt>接入 / 健康</dt>
                          <dd>
                            {dataLabels[String(srcReadiness.integration_state || '')] ||
                              String(srcReadiness.integration_state || '')}{' '}
                            /{' '}
                            {dataLabels[String(srcReadiness.health || '')] ||
                              String(srcReadiness.health || '')}
                          </dd>
                        </div>
                      </dl>
                      <h3>已登记数据集</h3>
                      <div className="source-matrix rwb-editor-section">
                        {Array.isArray(rawDetail.bindings) && rawDetail.bindings.length ? (
                          <ul className="rwb-resource-list">
                            {(rawDetail.bindings as Array<{
                              priority?: number;
                              datasets?: string[];
                              implemented?: boolean;
                              capability?: { name?: string };
                            }>).map((binding, idx) => (
                              <li key={`ds-binding-${idx}`}>
                                <div>
                                  <strong>{binding.capability?.name || '数据能力'}</strong>
                                  <p className="rwb-muted-sm">
                                    {Array.isArray(binding.datasets) ? binding.datasets.join('、') : ''}
                                  </p>
                                </div>
                                <span>
                                  优先级 {binding.priority ?? '—'} · {binding.implemented ? '已适配' : '仅登记'}
                                </span>
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <p className="rwb-muted-sm">尚无已登记数据集。</p>
                        )}
                      </div>
                      <div className="rwb-action-row">
                        <Button
                          data-probe-source={md.id}
                          disabled={props.busy}
                          onClick={() => props.onProbeSource?.(md.id)}
                        >
                          检测这个来源
                        </Button>
                      </div>
                    </>
                  );
                })()}
              </>
            ) : null}
          </div>
        </GlassCard>
      </div>
    );
  }

  const isPlans = props.view === 'plans' || props.routeMode === 'automations';
  const showSkillCatalog = baseKind === 'skill' && !isPlans;
  const showConnectorMarket = baseKind === 'connector' && props.view === 'market';
  const showConnectorInventory = baseKind === 'connector';

  return (
    <section
      className="capability-workspace rwb-skills-workspace"
      data-rwb-react-skills="true"
      aria-label={props.title}
    >
      {(props.notices || []).map((notice, idx) => (
        <StatusBanner key={notice.id || `sk-notice-${idx}`} tone={toTone(notice.tone)}>
          {notice.text}
        </StatusBanner>
      ))}
      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
      {props.message ? <StatusBanner tone="success">{props.message}</StatusBanner> : null}

      {!showSkillCatalog && !showConnectorInventory && !showConnectorMarket && !isPluginView ? (
        isPlans ? (
          <header className="capability-workspace-header">
            <div>
              <h1>{props.title}</h1>
              {props.subtitle ? <p className="rwb-muted-sm">{props.subtitle}</p> : null}
            </div>
            <div className="rwb-action-row">
              <a className="rwb-button" href={sanitizeHref('#/skills')}>
                能力中心
              </a>
            </div>
          </header>
        ) : (
          <>
            <div className="rwb-sticky-page-head">
              <header className="capability-workspace-header">
                <div>
                  <h1>{props.title}</h1>
                  {props.subtitle ? <p className="rwb-muted-sm">{props.subtitle}</p> : null}
                </div>
                <div className="rwb-action-row">
                  <a className="rwb-button" href={sanitizeHref('#/automations')}>
                    <ShellIcon name="activity" />
                    <span>定时任务</span>
                  </a>
                  <RefreshButton
                    size="sm"
                    label="刷新状态"
                    loading={Boolean(props.loading)}
                    disabled={props.busy || props.loading}
                    data-cap-refresh=""
                    onClick={props.onRefresh}
                  />
                </div>
              </header>
              {subviews.length ? (
                <nav
                  className="capability-workspace-subnav"
                  role="tablist"
                  aria-label={`${KIND_LABELS[baseKind]} 视图`}
                >
                  {subviews.map((sub) => {
                    const active = props.view === sub.id;
                    return (
                      <a
                        key={sub.id}
                        id={(baseKind as string) === 'connector' ? `capability-tool-tab-${sub.id}` : undefined}
                        role="tab"
                        aria-selected={active}
                        aria-current={active ? 'page' : undefined}
                        href={sanitizeHref(skillHash(props.kind, sub.id))}
                        className={`rwb-subnav-tab${active ? ' is-active' : ''}`}
                        data-mcp-market-tab={(baseKind as string) === 'connector' ? sub.id : undefined}
                        onClick={(e) => {
                          if (props.onViewChange) {
                            e.preventDefault();
                            props.onViewChange(sub.id);
                          }
                        }}
                      >
                        {sub.label}
                      </a>
                    );
                  })}
                </nav>
              ) : null}
            </div>
            <nav className="capability-workspace-nav" role="tablist" aria-label="能力类型">
              {KIND_TABS.map((tab, idx) => {
                const selected = baseKind === tab.id;
                return (
                  <button
                    key={tab.id}
                    ref={(el) => {
                      kindTabRefs.current[idx] = el;
                    }}
                    type="button"
                    id={`capability-kind-${tab.id}`}
                    role="tab"
                    tabIndex={selected ? 0 : -1}
                    aria-selected={selected}
                    aria-controls="capability-workspace-panel"
                    data-cap-kind-nav={tab.id}
                    className={`rwb-kind-tab${selected ? ' is-active' : ''}`}
                    onClick={() => props.onKindChange?.(tab.id)}
                    onKeyDown={(e) => handleKindTabKeyDown(e, idx)}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </nav>
          </>
        )
      ) : null}

      <div
        id="capability-workspace-panel"
        role={isPlans ? undefined : 'tabpanel'}
        aria-labelledby={isPlans ? undefined : `capability-kind-${baseKind}`}
        tabIndex={0}
      >
        {isPlans ? (
          <PlansSection key="skills-plans" props={props} />
        ) : isPluginView ? (
          <div key="skills-plugin-host" className="rwb-plugin-stage">
            <div className="rwb-sticky-page-head">
              <header className="rwb-plugin-stage-head">
                <h1>插件与沙箱</h1>
                <a className="rwb-skills-btn-secondary" href={sanitizeHref('#/settings/operations')}>
                  返回设置
                </a>
              </header>
            </div>
            <div
              ref={pluginHostRef}
              className="plugin-workspace"
              data-plugin-workspace=""
            />
          </div>
        ) : showConnectorInventory ? (() => {
          const allDataTools = (props.tools || []).filter(
            (tool) => Boolean(tool.domain) && DATAHUB_DOMAIN_BY_ID.has(tool.domain || ''),
          );
          const externalMcpTools = (props.tools || []).filter(
            (tool) =>
              !tool.domain &&
              Boolean(tool.selectable) &&
              !RUNTIME_TOOL_META[tool.id] &&
              tool.executionSurface !== 'workflow_backend',
          );
          const isToolCallableNow = (tool: (typeof allDataTools)[number]) => {
            if (Array.isArray(tool.sourceBindings) && tool.sourceBindings.length > 0) {
              return tool.sourceBindings.some((b) => b.callable);
            }
            return (
              tool.availability === 'public_ready' ||
              tool.availability === 'ready' ||
              tool.availability === 'available'
            );
          };
          const normQuery = (queryDraft || props.filters.query || '').trim().toLowerCase();
          const queryMatchedDataTools = normQuery
            ? allDataTools.filter((tool) => {
                const title = resolveDataToolTitle(tool).toLowerCase();
                const domName = (DATAHUB_DOMAIN_BY_ID.get(tool.domain || '')?.name || '').toLowerCase();
                const docSummary = (tool.doc?.summary || '').toLowerCase();
                const docOverview = (tool.doc?.overview || '').toLowerCase();
                return (
                  title.includes(normQuery) ||
                  tool.id.toLowerCase().includes(normQuery) ||
                  docSummary.includes(normQuery) ||
                  docOverview.includes(normQuery) ||
                  (tool.description || '').toLowerCase().includes(normQuery) ||
                  domName.includes(normQuery)
                );
              })
            : allDataTools;
          const pendingDataTools = queryMatchedDataTools.filter((t) => !isToolCallableNow(t));
          const pendingDataToolCount = pendingDataTools.length;
          const filteredDataTools =
            connectorStatusFilter === 'ready'
              ? queryMatchedDataTools.filter(isToolCallableNow)
              : connectorStatusFilter === 'pending'
                ? pendingDataTools
                : queryMatchedDataTools;
          const unlockBySource = (() => {
            const counts = new Map<string, { id: string; name: string; count: number }>();
            for (const tool of pendingDataTools) {
              const sources = tool.sourceBindings?.length
                ? tool.sourceBindings.filter((b) => b.implemented && !b.callable)
                : (tool.credentialSources || []).map((sid) => ({
                    sourceId: sid,
                    sourceName: resolveSourceDisplayName(sid),
                  }));
              const seen = new Set<string>();
              for (const s of sources) {
                if (!s.sourceId || seen.has(s.sourceId)) continue;
                seen.add(s.sourceId);
                const prev = counts.get(s.sourceId);
                counts.set(s.sourceId, {
                  id: s.sourceId,
                  name: resolveSourceDisplayName(s.sourceId) || s.sourceName || s.sourceId,
                  count: (prev?.count || 0) + 1,
                });
              }
            }
            return [...counts.values()].sort((a, b) => b.count - a.count).slice(0, 6);
          })();
          const filteredExternalMcpTools = normQuery
            ? externalMcpTools.filter(
                (tool) =>
                  tool.id.toLowerCase().includes(normQuery) ||
                  tool.name.toLowerCase().includes(normQuery) ||
                  (tool.description || '').toLowerCase().includes(normQuery),
              )
            : externalMcpTools;

          const domainCounts = new Map<string, number>();
          const toolsByDomain = new Map<string, typeof filteredDataTools>();
          for (const dom of DATAHUB_DOMAINS_CATALOG) {
            domainCounts.set(dom.id, 0);
            toolsByDomain.set(dom.id, []);
          }
          for (const tool of queryMatchedDataTools) {
            const domId = tool.domain || '';
            domainCounts.set(domId, (domainCounts.get(domId) || 0) + 1);
          }
          for (const tool of filteredDataTools) {
            const domId = tool.domain || '';
            toolsByDomain.get(domId)?.push(tool);
          }

          const installedMcp = props.mcpMarketplace?.installations || [];
          const filteredMcp = normQuery
            ? installedMcp.filter(
                (inst) =>
                  inst.serverName.toLowerCase().includes(normQuery) ||
                  (inst.serverVersion || '').toLowerCase().includes(normQuery),
              )
            : installedMcp;

          const isMcpTab = selectedConnectorSection === 'mcp';
          const isPendingTab = selectedConnectorSection === 'all' && connectorStatusFilter === 'pending';
          const isAllConnectorsTab = selectedConnectorSection === 'all' && connectorStatusFilter === 'all';
          const activeDomainMeta =
            !isMcpTab && selectedConnectorSection !== 'all'
              ? DATAHUB_DOMAIN_BY_ID.get(selectedConnectorSection) || null
              : null;
          const visibleDataTools =
            selectedConnectorSection === 'all' || Boolean(normQuery)
              ? filteredDataTools
              : toolsByDomain.get(selectedConnectorSection) || [];
          const showGroupedDomains = selectedConnectorSection === 'all' && !normQuery;

          const domainDivisions: Array<{ key: DataDomainMeta['division']; label: string }> = [
            { key: 'assets', label: '资产与行情' },
            { key: 'research', label: '宏观、文档与另类' },
          ];

          const renderDataToolCard = (tool: (typeof allDataTools)[number]) => {
            const avail = resolveDataToolAvailability(tool.availability);
            const title = resolveDataToolTitle(tool);
            const desc = tool.doc?.summary || summarizeSkillCardDesc(tool.description);
            const callableNow = isToolCallableNow(tool);
            const primaryBinding =
              tool.sourceBindings?.find((b) => b.isPrimary) ||
              tool.sourceBindings?.find((b) => b.callable) ||
              tool.sourceBindings?.[0] ||
              null;
            const primarySourceName = primaryBinding
              ? resolveSourceDisplayName(primaryBinding.sourceId) || primaryBinding.sourceName
              : tool.doc?.providers?.[0]?.sourceId
                ? resolveSourceDisplayName(tool.doc.providers[0].sourceId)
                : '';
            const paramCount = (tool.doc?.parameters || []).filter((p) => p.name !== 'request_id').length;
            const openDetail = () => {
              if (props.busy) return;
              setToolDocTab('params');
              setCopiedExampleId(null);
              setActiveDataToolId(tool.id);
            };
            return (
              <article
                key={tool.id}
                role="button"
                tabIndex={props.busy ? -1 : 0}
                className="capability-workspace-card rwb-skill-card"
                data-cap-tone={avail.tone}
                data-tool-detail={tool.id}
                onClick={openDetail}
                onKeyDown={(e) => {
                  if (!props.busy && (e.key === 'Enter' || e.key === ' ')) {
                    e.preventDefault();
                    openDetail();
                  }
                }}
              >
                <div className="rwb-skill-card-head">
                  <div className="rwb-skill-card-ident">
                    <h3 className="rwb-skill-card-title" data-tooltip={`${title} (${tool.id})`}>
                      {title}
                    </h3>
                  </div>
                  <div className="rwb-skill-card-status">
                    {!callableNow ? (
                      <span
                        className={`rwb-cap-status-dot is-${avail.tone}`}
                        data-tooltip={avail.label}
                        aria-label={avail.label}
                      />
                    ) : null}
                    <span className="rwb-skill-card-arrow" aria-hidden="true">
                      <ShellIcon name="arrowRight" />
                    </span>
                  </div>
                </div>
                <p className="rwb-skill-card-desc" data-tooltip={desc || undefined}>
                  {desc}
                </p>
                <div className="rwb-skill-card-meta">
                  <span className={`rwb-skill-card-meta-dot is-${callableNow ? 'success' : avail.tone}`} aria-hidden="true" />
                  <span>{callableNow ? '公开可调' : avail.label}</span>
                  {primarySourceName ? (
                    <>
                      <span className="rwb-skill-card-meta-sep" aria-hidden="true">/</span>
                      <span className="rwb-skill-card-meta-source">{primarySourceName}</span>
                    </>
                  ) : null}
                  {paramCount > 0 ? (
                    <>
                      <span className="rwb-skill-card-meta-sep" aria-hidden="true">/</span>
                      <span>{paramCount} 参</span>
                    </>
                  ) : null}
                </div>
              </article>
            );
          };

          const connectorActiveCount = isMcpTab ? filteredMcp.length : visibleDataTools.length;
          const connectorTotalCount = isMcpTab ? installedMcp.length : allDataTools.length;

          return (
            <div key="skills-connector-inventory" className="rwb-skills-split">
              <aside className="rwb-skills-rail" aria-label="数据接口与连接器分类">
                <div className="rwb-skills-rail-inner">
                  <div className="rwb-skills-rail-top">
                    <button
                      type="button"
                      className={`rwb-skills-rail-item rwb-skills-rail-all${isAllConnectorsTab ? ' is-active' : ''}`}
                      aria-pressed={isAllConnectorsTab}
                      data-rail-status="all"
                      onClick={() => {
                        setSelectedConnectorSection('all');
                        setConnectorStatusFilter('all');
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="grid" />
                        </span>
                        <span className="rwb-skills-rail-label">全部数据接口</span>
                      </span>
                      <span className="rwb-skills-rail-count">{queryMatchedDataTools.length}</span>
                    </button>
                    <button
                      type="button"
                      className={`rwb-skills-rail-item${isPendingTab ? ' is-active' : ''}${pendingDataToolCount === 0 ? ' is-empty' : ''}`}
                      aria-pressed={isPendingTab}
                      data-rail-status="pending"
                      onClick={() => {
                        setSelectedConnectorSection('all');
                        setConnectorStatusFilter('pending');
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="slidersHorizontal" />
                        </span>
                        <span className="rwb-skills-rail-label">待配置接口</span>
                      </span>
                      <span className="rwb-skills-rail-count">{pendingDataToolCount}</span>
                    </button>
                  </div>

                  <div className="rwb-skills-rail-divider" aria-hidden="true" />

                  {domainDivisions.map((sec) => {
                    const rowDomains = DATAHUB_DOMAINS_CATALOG.filter((d) => d.division === sec.key);
                    return (
                      <div key={sec.key} className="rwb-skills-rail-group">
                        <div className="rwb-skills-rail-head">{sec.label}</div>
                        {rowDomains.map((dom) => {
                          const count = domainCounts.get(dom.id) || 0;
                          const active = selectedConnectorSection === dom.id;
                          return (
                            <button
                              key={dom.id}
                              type="button"
                              className={`rwb-skills-rail-item${active ? ' is-active' : ''}${count === 0 ? ' is-empty' : ''}`}
                              aria-pressed={active}
                              onClick={() => {
                                setSelectedConnectorSection(dom.id);
                                setConnectorStatusFilter('all');
                              }}
                            >
                              <span className="rwb-skills-rail-item-main">
                                <span className="rwb-skills-rail-icon" aria-hidden="true">
                                  <ShellIcon name={dom.icon} />
                                </span>
                                <span className="rwb-skills-rail-label">{dom.name}</span>
                              </span>
                              <span className="rwb-skills-rail-count">{count}</span>
                            </button>
                          );
                        })}
                      </div>
                    );
                  })}

                  <div className="rwb-skills-rail-divider" aria-hidden="true" />

                  <div className="rwb-skills-rail-group">
                    <div className="rwb-skills-rail-head">外部扩展</div>
                    <button
                      type="button"
                      className={`rwb-skills-rail-item${isMcpTab ? ' is-active' : ''}`}
                      aria-pressed={isMcpTab}
                      onClick={() => {
                        setSelectedConnectorSection('mcp');
                        setConnectorStatusFilter('all');
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="plug" />
                        </span>
                        <span className="rwb-skills-rail-label">MCP 连接器</span>
                      </span>
                      <span className="rwb-skills-rail-count">{installedMcp.length}</span>
                    </button>
                  </div>
                </div>
              </aside>

              <div className="rwb-skills-main">
                <div className="rwb-skills-stage">
                  <div className="rwb-skills-pinned-head">
                    <header className="rwb-skills-hero">
                      <div className="rwb-skills-hero-copy">
                        <div className="rwb-skills-hero-heading">
                          <h1>
                            {isMcpTab
                              ? 'MCP 连接器'
                              : isPendingTab
                                ? '待配置接口'
                                : activeDomainMeta
                                  ? activeDomainMeta.name
                                  : '全部数据接口'}
                          </h1>
                          <span className="rwb-skills-hero-count" aria-label={`共 ${connectorActiveCount} 项`}>
                            {normQuery && connectorActiveCount !== connectorTotalCount
                              ? `${connectorActiveCount} / ${connectorTotalCount}`
                              : connectorActiveCount}
                          </span>
                        </div>
                      </div>

                      <div className="rwb-skills-hero-controls">
                        <div className="rwb-search-box rwb-skills-search">
                          <label className="sr-only" htmlFor="cap-search">
                            搜索数据接口或连接器
                          </label>
                          <ShellIcon name="search" />
                          <input
                            ref={searchInputRef}
                            id="cap-search"
                            data-cap-query=""
                            type="search"
                            aria-label="搜索数据接口或连接器"
                            value={queryDraft}
                            placeholder={isMcpTab ? '搜索 MCP…' : '搜索数据接口…'}
                            onCompositionStart={handleQueryCompositionStart}
                            onCompositionEnd={handleQueryCompositionEnd}
                            onChange={handleQueryChange}
                          />
                          {queryDraft ? (
                            <button
                              type="button"
                              className="rwb-skills-search-clear"
                              aria-label="清空搜索"
                              data-tooltip="清空"
                              onClick={() => {
                                setQueryDraft('');
                                props.onFilterChange?.({ query: '' });
                                searchInputRef.current?.focus();
                              }}
                            >
                              <ShellIcon name="close" />
                            </button>
                          ) : null}
                        </div>

                        <a
                          className="rwb-button rwb-skills-btn-primary"
                          data-variant="primary"
                          href={sanitizeHref('#/skills?kind=connector&view=market')}
                          onClick={(e) => {
                            if (props.onViewChange) {
                              e.preventDefault();
                              props.onViewChange('market');
                            }
                          }}
                        >
                          <ShellIcon name="plus" />
                          <span>添加 MCP</span>
                        </a>
                      </div>
                    </header>

                    {!isMcpTab &&
                    !(props.loading && !allDataTools.length) &&
                    visibleDataTools.length > 0 &&
                    connectorStatusFilter === 'pending' &&
                    unlockBySource.length > 0 ? (
                      <div className="rwb-connector-unlock-strip" role="status">
                        <span className="rwb-connector-unlock-label">补齐凭据解锁</span>
                        <div className="rwb-connector-unlock-items">
                          {unlockBySource.map((src) => (
                            <a
                              key={src.id}
                              className="rwb-connector-unlock-link"
                              href={sanitizeHref(`#/settings/data?connection=${encodeURIComponent(src.id)}`)}
                            >
                              {src.name} +{src.count}
                            </a>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>

                  {isMcpTab ? (
                    <section key="connector-stage-mcp" className="rwb-stage-animated" data-mcp-workbench="" aria-label="MCP 连接器">
                      {props.mcpMarketplace?.runtimeError ? (
                        <p className="rwb-muted-sm" role="status">
                          {props.mcpMarketplace.runtimeError}
                        </p>
                      ) : null}
                      {filteredMcp.length ? (
                        <div className="rwb-stack-sm">
                          {filteredMcp.map((inst) => (
                            <div key={inst.id} className="rwb-list-row">
                              <div>
                                <strong>{inst.serverName}</strong>
                                <p className="rwb-muted-sm">MCP · {inst.serverVersion}</p>
                              </div>
                              <div className="rwb-action-row">
                                <Badge tone={inst.active ? 'success' : 'neutral'} size="sm">
                                  {inst.runtimeStatus}
                                  {inst.active ? ' · 已启用' : ''}
                                </Badge>
                                <Button
                                  size="sm"
                                  data-mcp-server-detail=""
                                  data-registry-id={inst.registryId}
                                  data-server-name={inst.serverName}
                                  data-server-version={inst.serverVersion}
                                  onClick={() =>
                                    props.onOpenMCPServer?.({
                                      registryId: inst.registryId,
                                      serverName: inst.serverName,
                                      serverVersion: inst.serverVersion,
                                    })
                                  }
                                >
                                  管理
                                </Button>
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="rwb-connector-empty">
                          <p>{normQuery ? '未找到匹配的已安装 MCP' : '尚未安装外部 MCP 连接器'}</p>
                          <a
                            className="rwb-button rwb-skills-btn-primary"
                            data-variant="primary"
                            href={sanitizeHref('#/skills?kind=connector&view=market')}
                            onClick={(e) => {
                              if (props.onViewChange) {
                                e.preventDefault();
                                props.onViewChange('market');
                              }
                            }}
                          >
                            <ShellIcon name="plus" />
                            <span>浏览 MCP 市场</span>
                          </a>
                        </div>
                      )}
                    </section>
                  ) : props.loading && !allDataTools.length ? (
                    <StateView variant="loading" layout="cards" title="正在读取数据接口目录…" />
                  ) : visibleDataTools.length || (!isMcpTab && filteredExternalMcpTools.length && connectorStatusFilter !== 'pending') ? (
                    <div
                      key={`connector-stage-${selectedConnectorSection}-${connectorStatusFilter}`}
                      className="rwb-stage-animated"
                    >
                      {showGroupedDomains ? (
                        <div className="rwb-skills-section-list" data-mcp-workbench="">
                          {DATAHUB_DOMAINS_CATALOG.map((dom) => {
                            const items = toolsByDomain.get(dom.id) || [];
                            if (!items.length) return null;
                            return (
                              <section key={dom.id} className="rwb-skills-group-block">
                                <header className="rwb-skills-group-head">
                                  <div className="rwb-skills-group-title">
                                    <span className="rwb-skills-group-icon" aria-hidden="true">
                                      <ShellIcon name={dom.icon} />
                                    </span>
                                    <h2>{dom.name}</h2>
                                  </div>
                                  <span className="rwb-skills-group-count">{items.length}</span>
                                </header>
                                <div className="rwb-skills-grid rwb-skills-card-grid">
                                  {items.map((tool) => renderDataToolCard(tool))}
                                </div>
                              </section>
                            );
                          })}
                          {filteredExternalMcpTools.length > 0 && connectorStatusFilter !== 'pending' ? (
                            <section className="rwb-skills-group-block">
                              <header className="rwb-skills-group-head">
                                <div className="rwb-skills-group-title">
                                  <span className="rwb-skills-group-icon" aria-hidden="true">
                                    <ShellIcon name="plug" />
                                  </span>
                                  <h2>外部 MCP 工具</h2>
                                </div>
                                <span className="rwb-skills-group-count">{filteredExternalMcpTools.length}</span>
                              </header>
                              <div className="rwb-skills-grid rwb-skills-card-grid">
                                {filteredExternalMcpTools.map((tool) => (
                                  <article
                                    key={tool.id}
                                    role="button"
                                    tabIndex={props.busy ? -1 : 0}
                                    className="capability-workspace-card rwb-skill-card"
                                    data-cap-tone="success"
                                    data-tool-detail={tool.id}
                                    onClick={() => {
                                      if (props.busy) return;
                                      setToolDocTab('params');
                                      setCopiedExampleId(null);
                                      setActiveDataToolId(tool.id);
                                    }}
                                    onKeyDown={(e) => {
                                      if (!props.busy && (e.key === 'Enter' || e.key === ' ')) {
                                        e.preventDefault();
                                        setToolDocTab('params');
                                        setCopiedExampleId(null);
                                        setActiveDataToolId(tool.id);
                                      }
                                    }}
                                  >
                                    <div className="rwb-skill-card-head">
                                      <div className="rwb-skill-card-ident">
                                        <h3 className="rwb-skill-card-title" data-tooltip={`${tool.name} (${tool.id})`}>
                                          {tool.name}
                                        </h3>
                                      </div>
                                      <div className="rwb-skill-card-status">
                                        <span className="rwb-skill-card-arrow" aria-hidden="true">
                                          <ShellIcon name="arrowRight" />
                                        </span>
                                      </div>
                                    </div>
                                    <p className="rwb-skill-card-desc" data-tooltip={tool.description || undefined}>
                                      {summarizeSkillCardDesc(tool.description || '外部 MCP 服务器提供的扩展工具')}
                                    </p>
                                    <div className="rwb-skill-card-meta">
                                      <span className="rwb-skill-card-meta-dot is-success" aria-hidden="true" />
                                      <span>外部 MCP</span>
                                    </div>
                                  </article>
                                ))}
                              </div>
                            </section>
                          ) : null}
                        </div>
                      ) : (
                        <div className="rwb-skills-grid rwb-skills-card-grid" data-mcp-workbench="">
                          {visibleDataTools.map((tool) => renderDataToolCard(tool))}
                        </div>
                      )}
                    </div>
                  ) : isPendingTab && !normQuery ? (
                    <StateView
                      title="全部数据接口均已就绪"
                      action={
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setSelectedConnectorSection('all');
                            setConnectorStatusFilter('all');
                          }}
                        >
                          查看全部数据接口
                        </Button>
                      }
                    >
                      <p>当前所有内置数据接口均已完成配置并可直接调用。</p>
                    </StateView>
                  ) : (
                    <StateView
                      title="暂无匹配的数据接口"
                      action={
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setQueryDraft('');
                            setSelectedConnectorSection('all');
                            setConnectorStatusFilter('all');
                            props.onFilterChange?.({ query: '' });
                          }}
                        >
                          重置筛选
                        </Button>
                      }
                    >
                      <p>换个关键词，或重置业务域与状态筛选查看全部接口。</p>
                    </StateView>
                  )}
                </div>
              </div>
            </div>
          );
        })() : showSkillCatalog ? (() => {
          const railEntries = props.catalogEntries || props.entries;
          const allSkillCount = railEntries.length;
          const mineSkillCount = railEntries.filter((entry) => entry.sourceKey === 'mine').length;
          const groupCounts = new Map<string, number>();
          const entriesByGroup = new Map<string, CapabilityWorkspaceEntry[]>();
          for (const g of INSTITUTE_GROUPS_CATALOG) {
            groupCounts.set(g.id, 0);
            entriesByGroup.set(g.id, []);
          }
          for (const entry of railEntries) {
            const gid = resolveEntryInstituteGroup(entry);
            groupCounts.set(gid, (groupCounts.get(gid) || 0) + 1);
          }
          for (const entry of props.entries) {
            const gid = resolveEntryInstituteGroup(entry);
            const bucket = entriesByGroup.get(gid);
            if (bucket) bucket.push(entry);
          }

          const isTeamView = skillCatalogMode === 'team';
          const isMineView = !isTeamView && selectedInstituteGroup === 'all' && props.filters.source === 'mine';
          const isAllSkillsView = !isTeamView && selectedInstituteGroup === 'all' && props.filters.source !== 'mine';
          const activeGroupMeta =
            !isTeamView && selectedInstituteGroup !== 'all'
              ? INSTITUTE_GROUP_BY_ID.get(selectedInstituteGroup) || null
              : null;
          const activeQuery = (queryDraft || props.filters.query || '').trim();
          const normTeamQuery = activeQuery.toLowerCase();
          const filteredTeamTemplates = normTeamQuery
            ? teamTemplates.filter((tpl) =>
                `${tpl.title} ${tpl.category || ''} ${tpl.summary || ''}`
                  .toLowerCase()
                  .includes(normTeamQuery),
              )
            : teamTemplates;
          const hasSearchFilter = Boolean(
            activeQuery ||
              props.filters.category ||
              props.filters.source !== 'all' ||
              props.filters.status !== 'all',
          );
          const visibleEntries =
            selectedInstituteGroup === 'all' || Boolean(activeQuery)
              ? props.entries
              : entriesByGroup.get(selectedInstituteGroup) || [];
          const showGroupedSections = !isTeamView && selectedInstituteGroup === 'all' && !hasSearchFilter;

          const divisionSections: Array<{ key: InstituteGroupMeta['division']; label: string }> = [
            { key: 'macro_5', label: '总量研究' },
            { key: 'industry_6', label: '产业研究' },
            { key: 'foundation', label: '底座与视角' },
          ];

          return (
            <div key="skills-catalog" className="rwb-skills-split">
              <aside className="rwb-skills-rail" aria-label="研究所 Agent 能力架构">
                <div className="rwb-skills-rail-inner">
                  <div className={`rwb-skills-rail-top${isMultiuserSession ? ' is-three-col' : ''}`}>
                    <button
                      type="button"
                      className={`rwb-skills-rail-item rwb-skills-rail-all${isAllSkillsView ? ' is-active' : ''}`}
                      aria-pressed={isAllSkillsView}
                      data-rail-source="all"
                      onClick={() => selectInstituteGroup('all')}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="grid" />
                        </span>
                        <span className="rwb-skills-rail-label">全部技能</span>
                      </span>
                      <span className="rwb-skills-rail-count">{allSkillCount}</span>
                    </button>
                    <button
                      type="button"
                      className={`rwb-skills-rail-item${isMineView ? ' is-active' : ''}${mineSkillCount === 0 ? ' is-empty' : ''}`}
                      aria-pressed={isMineView}
                      data-rail-source="mine"
                      onClick={() => {
                        setSkillCatalogMode('catalog');
                        setSelectedInstituteGroup('all');
                        props.onFilterChange?.({ source: 'mine', group: 'all' });
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="user" />
                        </span>
                        <span className="rwb-skills-rail-label">我的技能</span>
                      </span>
                      <span className="rwb-skills-rail-count">{mineSkillCount}</span>
                    </button>
                    {isMultiuserSession ? (
                      <button
                        type="button"
                        className={`rwb-skills-rail-item${isTeamView ? ' is-active' : ''}`}
                        aria-pressed={isTeamView}
                        data-rail-source="team"
                        onClick={() => {
                          setSkillCatalogMode('team');
                        }}
                      >
                        <span className="rwb-skills-rail-item-main">
                          <span className="rwb-skills-rail-icon" aria-hidden="true">
                            <ShellIcon name="layers" />
                          </span>
                          <span className="rwb-skills-rail-label">团队模板</span>
                        </span>
                        {teamLoaded ? (
                          <span className="rwb-skills-rail-count">{teamTemplates.length}</span>
                        ) : null}
                      </button>
                    ) : null}
                  </div>

                  <div className="rwb-skills-rail-divider" aria-hidden="true" />

                  {divisionSections.map((sec) => {
                    const rowGroups = INSTITUTE_GROUPS_CATALOG.filter((g) => g.division === sec.key);
                    return (
                      <div key={sec.key} className="rwb-skills-rail-group">
                        <div className="rwb-skills-rail-head">{sec.label}</div>
                        {rowGroups.map((group) => {
                          const count = groupCounts.get(group.id) || 0;
                          const active = !isTeamView && selectedInstituteGroup === group.id;
                          return (
                            <button
                              key={group.id}
                              type="button"
                              className={`rwb-skills-rail-item${active ? ' is-active' : ''}${count === 0 ? ' is-empty' : ''}`}
                              aria-pressed={active}
                              title={group.description}
                              onClick={() => selectInstituteGroup(group.id)}
                            >
                              <span className="rwb-skills-rail-item-main">
                                <span className="rwb-skills-rail-icon" aria-hidden="true">
                                  <ShellIcon name={group.icon} />
                                </span>
                                <span className="rwb-skills-rail-label">{group.shortName}</span>
                              </span>
                              <span className="rwb-skills-rail-count">{count}</span>
                            </button>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              </aside>

              <div className="rwb-skills-main">
                <div className="rwb-skills-stage">
                  <div className="rwb-skills-pinned-head">
                    <header className="rwb-skills-hero">
                      <div className="rwb-skills-hero-copy">
                        <div className="rwb-skills-hero-heading">
                          <h1>
                            {isTeamView
                              ? '团队共享技能模板'
                              : isMineView
                                ? '我的技能'
                                : activeGroupMeta
                                  ? activeGroupMeta.name
                                  : '全部技能'}
                          </h1>
                          <span
                            className="rwb-skills-hero-count"
                            aria-label={`共 ${isTeamView ? filteredTeamTemplates.length : visibleEntries.length} 项`}
                          >
                            {isTeamView
                              ? filteredTeamTemplates.length
                              : activeQuery && visibleEntries.length !== allSkillCount
                                ? `${visibleEntries.length} / ${allSkillCount}`
                                : visibleEntries.length}
                          </span>
                        </div>
                        {isTeamView ? (
                          <p className="rwb-skills-hero-sub">
                            只读团队标准模板，个人自定义技能仍隔离保存在「我的技能」。
                          </p>
                        ) : activeGroupMeta ? (
                          <p className="rwb-skills-hero-sub" data-tooltip={activeGroupMeta.description}>
                            {activeGroupMeta.description}
                          </p>
                        ) : null}
                      </div>

                      <div className="rwb-skills-hero-controls">
                        <div className="rwb-search-box rwb-skills-search">
                          <label className="sr-only" htmlFor="cap-search">
                            搜索 {KIND_LABELS[props.kind]}
                          </label>
                          <ShellIcon name="search" />
                          <input
                            ref={searchInputRef}
                            id="cap-search"
                            data-cap-query=""
                            type="search"
                            aria-label={`搜索 ${KIND_LABELS[props.kind]}`}
                            value={queryDraft}
                            placeholder={isTeamView ? '搜索团队模板…' : '搜索技能…'}
                            onCompositionStart={handleQueryCompositionStart}
                            onCompositionEnd={handleQueryCompositionEnd}
                            onChange={handleQueryChange}
                          />
                          {queryDraft ? (
                            <button
                              type="button"
                              className="rwb-skills-search-clear"
                              aria-label="清空搜索"
                              data-tooltip="清空"
                              onClick={() => {
                                setQueryDraft('');
                                props.onFilterChange?.({ query: '' });
                                searchInputRef.current?.focus();
                              }}
                            >
                              <ShellIcon name="close" />
                            </button>
                          ) : null}
                        </div>

                        <div className="rwb-skills-hero-actions">
                          {isMultiuserSession ? (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="rwb-skills-harness-btn"
                              data-harness-onboarding-trigger=""
                              data-tooltip={
                                !allowHarness
                                  ? '管理员已关闭外部 Harness / MCP 接入'
                                  : harnessStatus.lastConnectedAt
                                    ? `Harness MCP 已接入 · 最近 ${formatCompactRelative(harnessStatus.lastConnectedAt)}`
                                    : '接入外部 Agent（Claude Code / Codex / Cursor）'
                              }
                              onClick={() => setHarnessModalOpen(true)}
                            >
                              <span
                                className={`rwb-skills-harness-dot${allowHarness && harnessStatus.lastConnectedAt ? ' is-online' : ''}`}
                                aria-hidden="true"
                              />
                              <span>{allowHarness ? '接入外部 Agent' : 'Harness 已禁用'}</span>
                            </Button>
                          ) : null}
                          {isTeamView ? (
                            <>
                              <RefreshButton
                                size="sm"
                                iconOnly
                                label="刷新团队模板"
                                loading={teamLoading}
                                onClick={() => void loadTeamTemplates()}
                              />
                              {isAdmin ? (
                                <Button
                                  size="sm"
                                  variant="primary"
                                  className="rwb-skills-btn-primary"
                                  onClick={() => {
                                    setPublishTitle('');
                                    setPublishCategory('');
                                    setPublishSummary('');
                                    setPublishContent('');
                                    setPublishError('');
                                    setPublishOpen(true);
                                  }}
                                >
                                  <ShellIcon name="plus" />
                                  <span>发布团队模板</span>
                                </Button>
                              ) : null}
                            </>
                          ) : (
                            <>
                              <Button
                                size="sm"
                                variant="primary"
                                className="rwb-skills-btn-primary"
                                data-cap-import=""
                                disabled={props.busy}
                                onClick={() => {
                                  setImportModalError('');
                                  setImportDragActive(false);
                                  setImportClosing(false);
                                  setImportModalOpen(true);
                                }}
                              >
                                <ShellIcon name="download" />
                                <span>导入技能</span>
                              </Button>
                              <input
                                ref={fileInputRef}
                                id="cap-import-file"
                                type="file"
                                accept=".md,.zip"
                                hidden
                                onChange={(e) => {
                                  handleImportSelectedFile(e.target.files?.[0]);
                                  e.currentTarget.value = '';
                                }}
                              />
                            </>
                          )}
                        </div>

                        <div className="sr-only" aria-hidden="true">
                          <Select
                            data-cap-source=""
                            aria-label="来源"
                            value={props.filters.source}
                            onChange={(e) => props.onFilterChange?.({ source: e.target.value })}
                          >
                            <option value="all">全部来源</option>
                            <option value="builtin">内置</option>
                            <option value="mine">我的</option>
                          </Select>
                          <Select
                            data-cap-category=""
                            aria-label="分类"
                            value={props.filters.category}
                            onChange={(e) => props.onFilterChange?.({ category: e.target.value })}
                          >
                            <option value="">全部分类</option>
                            {(props.categories || []).map((cat) => (
                              <option key={cat} value={cat}>
                                {cat}
                              </option>
                            ))}
                          </Select>
                          <Select
                            data-cap-status=""
                            aria-label="状态"
                            value={props.filters.status}
                            onChange={(e) => props.onFilterChange?.({ status: e.target.value })}
                          >
                            <option value="all">全部状态</option>
                            <option value="published">已有发布版本</option>
                            <option value="available">当前可用</option>
                            <option value="unavailable">暂不可选</option>
                          </Select>
                        </div>
                      </div>
                    </header>

                    {showGroupedSections ? (() => {
                      const quickAccessSkills = props.entries
                        .filter((entry) => {
                          const rec = skillUsageMap[entry.id];
                          return Boolean(rec && (rec.pinned || Number(rec.lastUsedAt || 0) > 0));
                        })
                        .sort((a, b) => {
                          const ra = skillUsageMap[a.id] || {};
                          const rb = skillUsageMap[b.id] || {};
                          if (Boolean(ra.pinned) !== Boolean(rb.pinned)) return ra.pinned ? -1 : 1;
                          return Number(rb.lastUsedAt || 0) - Number(ra.lastUsedAt || 0);
                        })
                        .slice(0, 6);
                      if (!quickAccessSkills.length) return null;
                      return (
                        <div className="rwb-skill-quick-strip" aria-label="最近与常用技能">
                          <span className="rwb-skill-quick-label">常用</span>
                          <div className="rwb-skill-quick-list">
                            {quickAccessSkills.map((entry) => {
                              const pinned = Boolean(skillUsageMap[entry.id]?.pinned);
                              return (
                                <button
                                  key={`quick-${entry.id}`}
                                  type="button"
                                  className={`rwb-skill-quick-pill${pinned ? ' is-pinned' : ''}`}
                                  onClick={() => !props.busy && props.onPreviewEntry?.(entry)}
                                >
                                  {pinned ? (
                                    <span className="rwb-skill-quick-dot" aria-label="已收藏" />
                                  ) : null}
                                  <span>{entry.name.replace(/（.*）/, '')}</span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })() : null}
                  </div>

                  {isTeamView ? (
                    teamLoading && teamTemplates.length === 0 ? (
                      <StateView variant="loading" layout="cards" title="正在读取团队模板…" />
                    ) : teamError && teamTemplates.length === 0 ? (
                      <StateView
                        variant="error"
                        title="读取团队模板失败"
                        action={
                          <Button size="sm" variant="secondary" onClick={() => void loadTeamTemplates()}>
                            重试
                          </Button>
                        }
                      >
                        <p>{teamError}</p>
                      </StateView>
                    ) : filteredTeamTemplates.length === 0 ? (
                      <StateView
                        variant="empty"
                        title={activeQuery ? '没有匹配的团队模板' : '暂无团队技能模板'}
                        action={
                          activeQuery ? (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                setQueryDraft('');
                                props.onFilterChange?.({ query: '' });
                              }}
                            >
                              重置搜索
                            </Button>
                          ) : isAdmin ? (
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={() => {
                                setPublishTitle('');
                                setPublishCategory('');
                                setPublishSummary('');
                                setPublishContent('');
                                setPublishError('');
                                setPublishOpen(true);
                              }}
                            >
                              发布团队模板
                            </Button>
                          ) : undefined
                        }
                      >
                        <p>
                          {activeQuery
                            ? '试试其他关键词。'
                            : isAdmin
                              ? '发布后的只读模板将对全部团队成员可见。'
                              : '管理员发布共享模板后，将在此集中展示。'}
                        </p>
                      </StateView>
                    ) : (
                      <div key="skill-stage-team" className="rwb-stage-animated">
                        <div className="rwb-skills-grid rwb-skills-card-grid">
                          {filteredTeamTemplates.map((tpl) => {
                            const clawHref = sanitizeHref(
                              `#/claw?prompt=${encodeURIComponent(tpl.content)}`,
                            );
                            const updatedText = formatTemplateRelativeTime(tpl.updated_at);
                            return (
                              <article
                                key={tpl.id}
                                className="capability-workspace-card rwb-skill-card rwb-team-tpl-card"
                                data-team-template={tpl.id}
                              >
                                <div className="rwb-skill-card-head">
                                  <div className="rwb-skill-card-ident">
                                    <h3 className="rwb-skill-card-title" data-tooltip={tpl.title}>
                                      {tpl.title}
                                    </h3>
                                  </div>
                                  <div className="rwb-skill-card-status">
                                    <Badge size="sm" tone="neutral">只读</Badge>
                                  </div>
                                </div>
                                <p
                                  className="rwb-skill-card-desc"
                                  data-tooltip={tpl.summary || undefined}
                                >
                                  {tpl.summary || '团队共享技能模板'}
                                </p>
                                <div className="rwb-team-tpl-foot">
                                  <div className="rwb-skill-card-meta">
                                    {tpl.category ? <span>{tpl.category}</span> : null}
                                    {tpl.category && updatedText ? (
                                      <span className="rwb-skill-card-meta-sep" aria-hidden="true">/</span>
                                    ) : null}
                                    {updatedText ? <span>{updatedText}</span> : null}
                                  </div>
                                  <div className="rwb-action-row">
                                    <Button
                                      size="sm"
                                      variant="secondary"
                                      onClick={() => setActiveTeamTemplate(tpl)}
                                    >
                                      查看模板
                                    </Button>
                                    {clawHref ? (
                                      <a
                                        className="rwb-button"
                                        data-variant="primary"
                                        data-size="sm"
                                        href={clawHref}
                                      >
                                        在 Claw 中使用
                                      </a>
                                    ) : null}
                                    {isAdmin ? (
                                      <Button
                                        size="sm"
                                        variant="ghost"
                                        className="rwb-team-tpl-revoke-btn"
                                        onClick={() => setRevokeTarget(tpl)}
                                      >
                                        撤回
                                      </Button>
                                    ) : null}
                                  </div>
                                </div>
                              </article>
                            );
                          })}
                        </div>
                      </div>
                    )
                  ) : props.loading && !props.entries.length ? (
                    <StateView variant="loading" layout="cards" title="正在读取技能目录…" />
                  ) : visibleEntries.length ? (
                    <div
                      key={`skill-stage-${selectedInstituteGroup}-${props.filters.source}`}
                      className="rwb-stage-animated"
                    >
                      {showGroupedSections ? (
                        <div className="rwb-skills-section-list">
                          {INSTITUTE_GROUPS_CATALOG.map((group) => {
                            const items = entriesByGroup.get(group.id) || [];
                            if (!items.length) return null;
                            return (
                              <section key={group.id} className="rwb-skills-group-block">
                                <header className="rwb-skills-group-head">
                                  <div className="rwb-skills-group-title">
                                    <span className="rwb-skills-group-icon" aria-hidden="true">
                                      <ShellIcon name={group.icon} />
                                    </span>
                                    <h2>{group.name}</h2>
                                  </div>
                                  <span className="rwb-skills-group-count">{items.length}</span>
                                </header>
                                <div className="rwb-skills-grid rwb-skills-card-grid">
                                  {items.map((entry) => (
                                    <CapabilityCard
                                      key={`${entry.kind}:${entry.id}`}
                                      item={entry}
                                      busy={props.busy}
                                      pinned={Boolean(skillUsageMap[entry.id]?.pinned)}
                                      onTogglePin={toggleSkillPin}
                                      onPreview={props.onPreviewEntry}
                                      onUse={props.onUseEntry}
                                    />
                                  ))}
                                </div>
                              </section>
                            );
                          })}
                        </div>
                      ) : (
                        <div className="rwb-skills-grid rwb-skills-card-grid">
                          {visibleEntries.map((entry) => (
                            <CapabilityCard
                              key={`${entry.kind}:${entry.id}`}
                              item={entry}
                              busy={props.busy}
                              pinned={Boolean(skillUsageMap[entry.id]?.pinned)}
                              onTogglePin={toggleSkillPin}
                              onPreview={props.onPreviewEntry}
                              onUse={props.onUseEntry}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (() => {
                    const isMineEmpty =
                      !activeGroupMeta && !activeQuery && props.filters.source === 'mine';
                    const emptyTitle = activeGroupMeta
                      ? `「${activeGroupMeta.name}」暂无专属技能`
                      : isMineEmpty
                        ? '还没有自定义技能'
                        : `暂无匹配的${KIND_LABELS[props.kind]}`;
                    const emptyCopy = activeGroupMeta?.division === 'industry_6'
                      ? '该组默认共用研究底座与大师视角，可在右上角导入行业专属技能包。'
                      : activeGroupMeta
                        ? '可在右上角导入专属技能包，或浏览公共研究底座。'
                        : isMineEmpty
                          ? '在右上角导入 .md 或 .zip 技能包，或在内置技能「管理」页复制定制。'
                          : '换个关键词，或重置筛选查看全部技能。';
                    const emptyAction = isMineEmpty ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={props.busy}
                        onClick={() => props.onFilterChange?.({ source: 'all' })}
                      >
                        查看全部技能
                      </Button>
                    ) : activeGroupMeta ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={props.busy}
                        onClick={() => selectInstituteGroup('all')}
                      >
                        查看全部技能
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={props.busy}
                        onClick={() => {
                          setQueryDraft('');
                          setSelectedInstituteGroup('all');
                          props.onFilterChange?.({
                            query: '',
                            source: 'all',
                            group: 'all',
                            category: '',
                            status: 'all',
                          });
                        }}
                      >
                        重置筛选
                      </Button>
                    );
                    return (
                      <StateView title={emptyTitle} action={emptyAction}>
                        <p>{emptyCopy}</p>
                      </StateView>
                    );
                  })()}
                </div>
              </div>
            </div>
          );
        })() : null}
      </div>

      {importModalOpen && typeof document !== 'undefined'
        ? createPortal(
            <div
              className={`rwb-editor-backdrop rwb-import-backdrop${importClosing ? ' is-closing' : ''}`}
              data-rwb-react-skills="true"
              onPointerDown={(event) => {
                if (event.button === 0 && event.target === event.currentTarget) {
                  requestCloseImportModal();
                }
              }}
            >
              <section
                className={`rwb-import-modal${importClosing ? ' is-closing' : ''}`}
                role="dialog"
                aria-modal="true"
                aria-labelledby="rwb-import-modal-title"
              >
                <header className="rwb-import-modal-head">
                  <h2 id="rwb-import-modal-title">导入技能</h2>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rwb-editor-close-btn"
                    data-cap-import-close=""
                    aria-label="关闭"
                    title="关闭 (Esc)"
                    onClick={requestCloseImportModal}
                  >
                    <ShellIcon name="close" />
                  </Button>
                </header>
                <div className="rwb-import-modal-body">
                  <div
                    role="button"
                    tabIndex={0}
                    className={`rwb-import-dropzone${importDragActive ? ' is-dragging' : ''}`}
                    onClick={() => fileInputRef.current?.click()}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        fileInputRef.current?.click();
                      }
                    }}
                    onDragEnter={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      setImportDragActive(true);
                    }}
                    onDragOver={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      if (!importDragActive) setImportDragActive(true);
                    }}
                    onDragLeave={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      if (event.currentTarget === event.target) {
                        setImportDragActive(false);
                      }
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      setImportDragActive(false);
                      const file = event.dataTransfer?.files?.[0];
                      handleImportSelectedFile(file);
                    }}
                  >
                    <span className="rwb-import-drop-icon" aria-hidden="true">
                      <ShellIcon name="shareUp" />
                    </span>
                    <strong className="rwb-import-drop-title">
                      {importDragActive ? '松开即可导入' : '拖入技能文件，或点击选择'}
                    </strong>
                    <p className="rwb-import-drop-desc">
                      支持 <code>SKILL.md</code> 单文件，或含 <code>SKILL.md</code> 的 <code>.zip</code> 包
                    </p>
                  </div>
                  {importModalError ? (
                    <p className="rwb-import-modal-error" role="alert">
                      {importModalError}
                    </p>
                  ) : null}
                  <p className="rwb-import-modal-foot">
                    导入后存为草稿，可在详情中检查并发布。
                  </p>
                </div>
              </section>
            </div>,
            document.body,
          )
        : null}

      {props.previewDialog ? (() => {
        const dlg = props.previewDialog;
        const resolvedGroup = INSTITUTE_GROUP_BY_ID.get(resolveEntryInstituteGroup(dlg));
        const scopeLabel =
          dlg.skillScopeLabel ||
          (dlg.skillScope === 'shared'
            ? '全 Agent 共用'
            : resolvedGroup
              ? `${resolvedGroup.name} Agent 专属`
              : `${KIND_LABELS[dlg.kind]} · ${dlg.source}`);
        const INPUT_TYPE_LABELS: Record<string, string> = {
          text: '文本',
          file: '文件',
          date: '日期',
          number: '数值',
        };
        const toolCatalogById = new Map((props.tools || []).map((t) => [t.id, t]));
        const boundTools = dlg.tools || [];
        const declaredInputs = props.previewDialog.inputs || [];
        const rawGuide = (dlg.instructions || '').trim();
        const cleanGuide = rawGuide
          ? rawGuide.replace(/^---\s*\n[\s\S]*?\n---\s*\n?/, '').trim()
          : '';
        const canEditSkill = !dlg.builtin && dlg.kind !== 'method' && dlg.kind !== 'tool' && dlg.kind !== 'data';
        const isCapabilityItem = ['skill', 'workflow', 'method'].includes(dlg.kind);
        const buildPreviewExportHref = (capId: string, version: number): string | null => {
          if (!/^[a-z0-9-]{1,100}$/.test(capId) || !Number.isInteger(version) || version <= 0) {
            return null;
          }
          const url = sanitizeHref(`/api/research/capabilities/${capId}/versions/${version}/export`);
          return url && url !== '#' ? url : null;
        };
        return (
          <GlassModal
            open
            size="lg"
            className="capability-preview-dialog rwb-tool-doc-dialog rwb-skill-doc-dialog"
            title={
              <span className="rwb-tool-doc-title-inline">
                <span>{dlg.name}</span>
                <CopyableCode value={dlg.id} toastMessage="已复制技能标识" className="rwb-tool-doc-title-id" />
              </span>
            }
            closeLabel="×"
            onClose={() => props.onClosePreview?.()}
            footer={
              <div className="rwb-tool-doc-footer">
                <div className="rwb-action-row">
                  {canEditSkill ? (
                    <Button
                      size="sm"
                      data-cap-edit=""
                      disabled={props.busy}
                      onClick={() => props.onCapabilityAction?.(dlg.id, 'edit')}
                    >
                      编辑草稿
                    </Button>
                  ) : null}
                  <Button
                    size="sm"
                    variant="ghost"
                    className={`rwb-skill-pin-btn${skillUsageMap[dlg.id]?.pinned ? ' is-pinned' : ''}`}
                    onClick={() => toggleSkillPin(dlg.id)}
                  >
                    <ShellIcon name="pin" />
                    <span>{skillUsageMap[dlg.id]?.pinned ? '已收藏' : '收藏'}</span>
                  </Button>
                </div>
                <div className="rwb-action-row">
                  <Button data-cap-close="" onClick={() => props.onClosePreview?.()}>
                    关闭
                  </Button>
                  <Button
                    variant="primary"
                    disabled={props.busy || !dlg.available}
                    onClick={(e) => {
                      e.stopPropagation();
                      props.onUseEntry?.(dlg);
                    }}
                  >
                    {String(dlg.instituteGroup || '').startsWith('investors') && harnessHasPrimarySkill
                      ? '叠加到当前任务'
                      : '带入 Harness Agent'}
                  </Button>
                </div>
              </div>
            }
          >
            <div className="rwb-tool-doc-body">
              <div className="rwb-tool-doc-hero">
                <div className="rwb-tool-doc-meta">
                  {!dlg.available ? (
                    <>
                      <span className="rwb-tool-doc-status is-danger">
                        <span className="rwb-cap-status-dot is-danger" aria-hidden="true" />
                        <span>{dlg.statusLabel || '暂不可用'}</span>
                      </span>
                      <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                    </>
                  ) : null}
                  <span className="rwb-tool-doc-domain">{scopeLabel}</span>
                  {dlg.version ? (
                    <>
                      <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                      <span className="rwb-tool-doc-domain">v{dlg.version}</span>
                    </>
                  ) : null}
                  {dlg.formats?.length ? (
                    <>
                      <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                      <span className="rwb-tool-doc-domain">
                        {dlg.formats.map((f) => f.toUpperCase()).join(' / ')}
                      </span>
                    </>
                  ) : null}
                </div>
                <p className="rwb-tool-doc-summary">{dlg.description || '尚未提供简介'}</p>
              </div>

              <Tabs
                label="技能详情视图"
                gliding
                className="rwb-tool-doc-tabs"
                value={skillDocTab}
                onChange={(next) => {
                  const tab = next as 'guide' | 'contract' | 'tools' | 'manage';
                  setSkillDocTab(tab);
                  if (tab === 'manage' && !dlg.versions?.length) {
                    props.onCapabilityVersionAction?.(dlg.id, 'versions');
                  }
                }}
                items={[
                  { value: 'guide', label: '说明' },
                  {
                    value: 'contract',
                    label: '输入要求',
                    badge: declaredInputs.length || undefined,
                  },
                  {
                    value: 'tools',
                    label: '绑定工具',
                    badge: boundTools.length || undefined,
                  },
                  ...(isCapabilityItem
                    ? [
                        {
                          value: 'manage',
                          label: '管理',
                          dataAttrs: { 'data-cap-manage-tab': dlg.id },
                        },
                      ]
                    : []),
                ]}
              />

              {skillDocTab === 'guide' ? (
                <div key="skill-tab-guide" className="rwb-tool-doc-section rwb-tab-panel-animated">
                  {cleanGuide ? (
                    <div className="rwb-tool-doc-code-card rwb-skill-guide-card">
                      <div className="rwb-tool-doc-example-head">
                        <span>方法论与执行步骤</span>
                        <Button
                          size="sm"
                          onClick={() => {
                            if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                              void navigator.clipboard.writeText(cleanGuide);
                              triggerTransientCopy(setCopiedSkillGuideId, dlg.id);
                              notifyToast('已复制方法论说明', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-guide' });
                            }
                          }}
                        >
                          <ShellIcon name={copiedSkillGuideId === dlg.id ? 'check' : 'copy'} />
                          <span>{copiedSkillGuideId === dlg.id ? '已复制' : '复制'}</span>
                        </Button>
                      </div>
                      <div className="rwb-skill-guide-body">{renderSkillGuideContent(cleanGuide)}</div>
                    </div>
                  ) : (
                    <p className="rwb-tool-doc-muted">暂无说明文档，可在「管理」页签查看完整包文件。</p>
                  )}
                </div>
              ) : null}

              {skillDocTab === 'contract' ? (
                <div key="skill-tab-contract" className="rwb-tool-doc-section rwb-tab-panel-animated">
                  {declaredInputs.length ? (
                    <div className="rwb-tool-doc-param-list">
                      {declaredInputs.map((input, idx) => (
                        <div key={`${input.name || 'input'}-${idx}`} className="rwb-tool-doc-param-row">
                          <div className="rwb-tool-doc-param-head">
                            <code className="rwb-tool-doc-param-name">{input.name || `input_${idx + 1}`}</code>
                            <span className="rwb-tool-doc-param-type">
                              {INPUT_TYPE_LABELS[input.type || ''] || input.type || '参数'}
                            </span>
                            <span className={`rwb-tool-doc-req-badge${input.required ? ' is-required' : ''}`}>
                              {input.required ? '必填' : '可选'}
                            </span>
                          </div>
                          <p className="rwb-tool-doc-param-desc">{input.label || input.name || '研究输入'}</p>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="rwb-tool-doc-muted">无需额外结构化表单输入，直接发送研究问题即可。</p>
                  )}

                  <div className="rwb-tool-doc-block">
                    <h3>交付与运行约定</h3>
                    <div className="rwb-tool-doc-param-list">
                      <div className="rwb-tool-doc-param-row">
                        <div className="rwb-skill-doc-kv">
                          <span className="rwb-skill-doc-row-label">适用场景</span>
                          <span className="rwb-skill-doc-row-value">
                            {dlg.scenarios?.join(' · ') || '通用研究'}
                          </span>
                        </div>
                      </div>
                      <div className="rwb-tool-doc-param-row">
                        <div className="rwb-skill-doc-kv">
                          <span className="rwb-skill-doc-row-label">默认输出</span>
                          <span className="rwb-skill-doc-row-value">
                            {dlg.formats?.length
                              ? dlg.formats.map((f) => f.toUpperCase()).join(' / ')
                              : dlg.kind === 'data'
                                ? '结构化数据'
                                : '对话正文直接交付（按需导出文件）'}
                          </span>
                        </div>
                      </div>
                      {dlg.dependencies?.length ? (
                        <div className="rwb-tool-doc-param-row">
                          <div className="rwb-skill-doc-kv">
                            <span className="rwb-skill-doc-row-label">额外依赖</span>
                            <span className="rwb-skill-doc-row-value">{dlg.dependencies.join('、')}</span>
                          </div>
                        </div>
                      ) : null}
                      {dlg.kind === 'method' ? (
                        <div className="rwb-tool-doc-param-row">
                          <div className="rwb-skill-doc-kv">
                            <span className="rwb-skill-doc-row-label">关联业务能力</span>
                            <span className="rwb-skill-doc-row-value">
                              {props.previewDialog.linkedCapabilities?.length
                                ? props.previewDialog.linkedCapabilities
                                    .map(
                                      (value) =>
                                        `${value.name}（${value.source === 'required' ? '必需' : '推荐'}）`,
                                    )
                                    .join('、')
                                : '尚未进入默认策略，可手动选择'}
                            </span>
                          </div>
                        </div>
                      ) : null}
                      {dlg.reason ? (
                        <div className="rwb-tool-doc-param-row">
                          <div className="rwb-skill-doc-kv">
                            <span className="rwb-skill-doc-row-label">
                              {dlg.available ? '数据降级说明' : '暂不可用原因'}
                            </span>
                            <span className={`rwb-skill-doc-row-value${dlg.available ? ' is-muted' : ' is-warn'}`}>
                              {dlg.reason}
                            </span>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  </div>
                </div>
              ) : null}

              {skillDocTab === 'tools' ? (
                <div key="skill-tab-tools" className="rwb-tool-doc-section rwb-tab-panel-animated">
                  {boundTools.length ? (
                    <div className="rwb-tool-doc-provider-list rwb-skill-tool-list">
                      {boundTools.map((toolId) => {
                        const matched =
                          props.entries.find((item) => item.kind === 'tool' && item.id === toolId) ||
                          null;
                        const matchedTool = toolCatalogById.get(toolId) || null;
                        const builtinMeta = RUNTIME_TOOL_META[toolId] || null;
                        const isDataHub = Boolean(matchedTool?.doc || DATAHUB_TOOL_TITLES[toolId]);
                        const isBuiltinRuntime = !isDataHub && Boolean(builtinMeta || !matchedTool);
                        const canOpenInspector = Boolean(matchedTool || builtinMeta);
                        const displayName =
                          DATAHUB_TOOL_TITLES[toolId] ||
                          builtinMeta?.name ||
                          (matchedTool ? resolveDataToolTitle(matchedTool) : null) ||
                          matched?.name ||
                          toolId;
                        const avail = isDataHub && matchedTool
                          ? resolveDataToolAvailability(matchedTool.availability)
                          : { tone: 'success' as Tone, label: builtinMeta?.access || '内置' };
                        const isFreeAccess = isDataHub && matchedTool
                          ? matchedTool.availability === 'public' || matchedTool.availability === 'available'
                          : Boolean(builtinMeta?.isFree ?? true);
                        const domainName = isDataHub && matchedTool?.domain
                          ? DATAHUB_DOMAIN_BY_ID.get(matchedTool.domain)?.name || ''
                          : builtinMeta?.domain || '';
                        const summary =
                          matchedTool?.doc?.summary ||
                          builtinMeta?.summary ||
                          matchedTool?.description ||
                          matched?.description ||
                          '';
                        const openTool = () => {
                          if (canOpenInspector) {
                            setToolDocTab('params');
                            setCopiedExampleId(null);
                            setActiveDataToolId(toolId);
                          } else if (matched) {
                            props.onPreviewEntry?.(matched);
                          } else {
                            props.onManageEntry?.(toolId);
                          }
                        };
                        return (
                          <article
                            key={`preview-tool-${toolId}`}
                            role="button"
                            tabIndex={0}
                            className={`rwb-tool-doc-provider-card rwb-skill-tool-card${canOpenInspector ? ' is-clickable' : ''}`}
                            data-tool-detail={toolId}
                            onClick={openTool}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault();
                                openTool();
                              }
                            }}
                          >
                            <div className="rwb-tool-doc-provider-head">
                              <div className="rwb-tool-doc-provider-ident">
                                <strong className="rwb-tool-doc-provider-name">{displayName}</strong>
                                <code className="rwb-tool-doc-provider-id">{toolId}</code>
                                {domainName ? (
                                  <span className="rwb-tool-doc-priority-note">{domainName}</span>
                                ) : null}
                              </div>
                              <div className="rwb-skill-tool-card-right">
                                <span
                                  className={`rwb-tool-doc-access-pill${isBuiltinRuntime ? ' is-builtin' : isFreeAccess ? ' is-free' : ''}`}
                                >
                                  {avail.label}
                                </span>
                                {canOpenInspector ? (
                                  <span className="rwb-skill-tool-card-arrow" aria-hidden="true">
                                    <ShellIcon name="arrowRight" />
                                  </span>
                                ) : null}
                              </div>
                            </div>
                            {summary ? (
                              <p className="rwb-tool-doc-provider-coverage">{summary}</p>
                            ) : null}
                          </article>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="rwb-tool-doc-muted">
                      无显式外部工具依赖，可直接结合对话上下文与用户上传资料开展分析。
                    </p>
                  )}
                </div>
              ) : null}

              {skillDocTab === 'manage' && isCapabilityItem ? (
                <div key="skill-tab-manage" className="rwb-tool-doc-section rwb-tab-panel-animated">
                  {(canEditSkill || (dlg.version && dlg.kind !== 'method') || dlg.builtin) ? (
                    <div className="rwb-tool-doc-param-list">
                      {canEditSkill ? (
                        <div className="rwb-tool-doc-param-row">
                          <div className="rwb-skill-manage-row">
                            <div className="rwb-skill-manage-info">
                              <strong>编辑与校验草稿</strong>
                              <p className="rwb-tool-doc-param-desc">
                                修改指令、输入字段与工具声明；通过静态校验后可发布为不可变新版本。
                              </p>
                            </div>
                            <div className="rwb-action-row">
                              <Button
                                size="sm"
                                data-cap-edit=""
                                disabled={props.busy}
                                onClick={() => props.onCapabilityAction?.(dlg.id, 'edit')}
                              >
                                编辑
                              </Button>
                              <Button
                                size="sm"
                                data-cap-action="check"
                                disabled={props.busy}
                                onClick={() => props.onCapabilityAction?.(dlg.id, 'check')}
                              >
                                检查
                              </Button>
                              <Button
                                size="sm"
                                variant="primary"
                                data-cap-action="publish"
                                disabled={props.busy || !dlg.checksValid}
                                onClick={() => props.onCapabilityAction?.(dlg.id, 'publish')}
                              >
                                发布
                              </Button>
                            </div>
                          </div>
                        </div>
                      ) : null}

                      <div className="rwb-tool-doc-param-row">
                        <div className="rwb-skill-manage-row">
                          <div className="rwb-skill-manage-info">
                            <strong>归属与派生</strong>
                            <p className="rwb-tool-doc-param-desc">
                              {scopeLabel} · {dlg.statusLabel || (dlg.available ? '可用' : '暂不可用')}
                            </p>
                          </div>
                          {dlg.builtin && dlg.kind !== 'method' ? (
                            <Button
                              size="sm"
                              data-cap-copy=""
                              disabled={props.busy}
                              onClick={() => props.onCapabilityAction?.(dlg.id, 'copy')}
                            >
                              复制为自定义技能
                            </Button>
                          ) : (
                            <CopyableCode value={dlg.id} toastMessage="已复制技能标识" className="rwb-tool-doc-id" />
                          )}
                        </div>
                      </div>

                      {dlg.version && dlg.kind !== 'method' ? (
                        <div className="rwb-tool-doc-param-row">
                          <div className="rwb-skill-manage-row">
                            <div className="rwb-skill-manage-info">
                              <strong>启停状态</strong>
                              <p className="rwb-tool-doc-param-desc">
                                {dlg.enabled
                                  ? '当前已启用，可在对话与 Agent 路由中直接调用。'
                                  : '当前已停用，不会被 Agent 自动加载。'}
                              </p>
                            </div>
                            <Button
                              size="sm"
                              variant={dlg.enabled ? 'danger' : 'secondary'}
                              data-cap-action={dlg.enabled ? 'disable' : 'enable'}
                              disabled={props.busy}
                              onClick={() =>
                                props.onCapabilityAction?.(dlg.id, dlg.enabled ? 'disable' : 'enable')
                              }
                            >
                              {dlg.enabled ? '停用' : '启用'}
                            </Button>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  <div className="rwb-tool-doc-block">
                    <div className="rwb-skill-manage-head">
                      <h3>历史版本与导出</h3>
                      <RefreshButton
                        size="sm"
                        label="刷新版本"
                        data-cap-versions=""
                        disabled={props.busy}
                        onClick={() => props.onCapabilityVersionAction?.(dlg.id, 'versions')}
                      />
                    </div>
                    {dlg.versions?.length ? (
                      <div className="rwb-tool-doc-param-list">
                        {dlg.versions.map((ver) => {
                          const exportHref = buildPreviewExportHref(dlg.id, ver.version);
                          return (
                            <div key={`preview-ver-${ver.version}`} className="rwb-tool-doc-param-row">
                              <div className="rwb-skill-manage-row">
                                <div className="rwb-tool-doc-param-head">
                                  <code className="rwb-tool-doc-param-name">v{ver.version}</code>
                                  {ver.current ? (
                                    <span className="rwb-tool-doc-access-pill is-free">当前版本</span>
                                  ) : null}
                                </div>
                                <div className="rwb-action-row">
                                  <Button
                                    size="sm"
                                    data-cap-version={String(ver.version)}
                                    disabled={props.busy}
                                    onClick={() => {
                                      setHideVersionSnapshot(false);
                                      props.onCapabilityVersionAction?.(
                                        dlg.id,
                                        'versionDetail',
                                        ver.version,
                                      );
                                    }}
                                  >
                                    查看快照
                                  </Button>
                                  {exportHref ? (
                                    <a
                                      className="rwb-button rwb-button--sm"
                                      download
                                      href={exportHref}
                                    >
                                      导出 ZIP
                                    </a>
                                  ) : null}
                                  {!ver.current && !dlg.builtin ? (
                                    <Button
                                      size="sm"
                                      data-cap-rollback={String(ver.version)}
                                      disabled={props.busy}
                                      onClick={() =>
                                        props.onCapabilityVersionAction?.(
                                          dlg.id,
                                          'rollback',
                                          ver.version,
                                        )
                                      }
                                    >
                                      回滚
                                    </Button>
                                  ) : null}
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="rwb-tool-doc-muted">
                        {dlg.version ? '正在读取或点击「刷新版本」加载不可变版本记录。' : '尚未发布不可变版本。'}
                      </p>
                    )}

                    {dlg.versionDetail && !hideVersionSnapshot ? (
                      <div className="rwb-tool-doc-code-card">
                        <div className="rwb-tool-doc-example-head">
                          <span>只读版本快照 v{String(dlg.versionDetail.version || '')}</span>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setHideVersionSnapshot(true)}
                          >
                            收起
                          </Button>
                        </div>
                        <pre className="rwb-tool-doc-code">
                          <code>
                            {String(
                              dlg.versionDetail.instructions ||
                                JSON.stringify(dlg.versionDetail.metadata || {}, null, 2),
                            )}
                          </code>
                        </pre>
                      </div>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </div>
          </GlassModal>
        );
      })() : null}

      {(() => {
        if (!activeDataToolId) return null;
        const catalogTool = (props.tools || []).find((t) => t.id === activeDataToolId) || null;
        const runtimeMeta = RUNTIME_TOOL_META[activeDataToolId] || null;
        if (!catalogTool && !runtimeMeta) return null;
        const activeDataTool = catalogTool || {
          id: activeDataToolId,
          name: runtimeMeta!.name,
          description: runtimeMeta!.summary,
          selectable: false,
          availability: 'available',
        };
        const isDataHubTool = Boolean(activeDataTool.doc || DATAHUB_TOOL_TITLES[activeDataTool.id]);
        const isExternalMcpTool = !isDataHubTool && !runtimeMeta;
        const activeDataToolAvail = isDataHubTool
          ? resolveDataToolAvailability(activeDataTool.availability)
          : isExternalMcpTool
            ? { tone: 'success' as Tone, label: '外部 MCP 工具' }
            : { tone: 'success' as Tone, label: runtimeMeta?.access || '内置' };
        const doc = activeDataTool.doc || null;
        const rawSchemaProps =
          !doc && catalogTool && typeof (catalogTool as { parameters?: { properties?: Record<string, { type?: string; description?: string }>; required?: string[] } }).parameters?.properties === 'object'
            ? (catalogTool as { parameters?: { properties?: Record<string, { type?: string; description?: string }>; required?: string[] } }).parameters!
            : null;
        const fallbackParams = rawSchemaProps?.properties
          ? Object.entries(rawSchemaProps.properties).map(([pName, pDef]) => ({
              name: pName,
              type: pDef?.type || 'string',
              required: (rawSchemaProps.required || []).includes(pName) ? '必填' : '可选',
              description: pDef?.description || (isExternalMcpTool ? '外部 MCP 工具参数' : '运行时工具参数'),
              constraint: '',
            }))
          : [];
        const visibleParams = doc
          ? (doc.parameters || []).filter((p) => p.name !== 'request_id')
          : fallbackParams;
        const providers = doc?.providers || [];
        const liveBindings = activeDataTool.sourceBindings || [];
        const bindingBySource = new Map(liveBindings.map((b) => [b.sourceId, b]));
        const orderedProviders = providers.length
          ? [...providers].sort((a, b) => {
              const pa = bindingBySource.get(a.sourceId)?.priority ?? (Number(a.priority.match(/^\d+/)?.[0]) || 99);
              const pb = bindingBySource.get(b.sourceId)?.priority ?? (Number(b.priority.match(/^\d+/)?.[0]) || 99);
              return pa - pb;
            })
          : [];
        const liveLastRun = liveTelemetryMap[activeDataTool.id] || activeDataTool.lastRun || null;
        const returns = doc?.returns || [];
        const domainName = isDataHubTool
          ? DATAHUB_DOMAIN_BY_ID.get(activeDataTool.domain || '')?.name || activeDataTool.domain || '数据接口'
          : isExternalMcpTool
            ? activeDataTool.source || '外部 MCP 服务器'
            : runtimeMeta?.domain || '内置能力';
        const exampleText =
          doc?.example ||
          runtimeMeta?.example ||
          (isExternalMcpTool ? buildSchemaExampleJson(activeDataTool.parameters) : '');

        const collectDebugArguments = (): { ok: true; args: Record<string, unknown> } | { ok: false; error: string } => {
          if (debugInputMode === 'json') {
            try {
              const parsed = JSON.parse(debugJsonText || '{}');
              if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
                return { ok: false, error: 'JSON 根节点必须是对象（{ ... }）' };
              }
              return { ok: true, args: parsed as Record<string, unknown> };
            } catch (err) {
              return { ok: false, error: `JSON 语法错误：${err instanceof Error ? err.message : '解析失败'}` };
            }
          }
          const built: Record<string, unknown> = {};
          for (const param of visibleParams) {
            const rawVal = debugFormValues[param.name] ?? '';
            if (rawVal.trim() === '') continue;
            built[param.name] = coerceDebugFieldValue(rawVal, param.type);
          }
          return { ok: true, args: built };
        };

        const runToolLiveTest = async () => {
          if (!isDataHubTool || debugBusy) return;
          const collected = collectDebugArguments();
          if (!collected.ok) {
            setDebugResult({
              ok: false,
              source: '',
              latencyMs: 0,
              cacheHit: false,
              rowCount: 0,
              rows: [],
              raw: null,
              limitations: [],
              exportUrl: null,
              errorMessage: collected.error,
              at: new Date().toISOString(),
            });
            return;
          }
          setDebugBusy(true);
          const t0 = typeof performance !== 'undefined' ? performance.now() : Date.now();
          try {
            const resp = await fetch(`/api/research/data/tools/${encodeURIComponent(activeDataTool.id)}/execute`, {
              method: 'POST',
              credentials: 'same-origin',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                arguments: collected.args,
                refresh: debugRefresh,
              }),
            });
            const latencyMs = Math.max(
              1,
              Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0),
            );
            const data = await resp.json().catch(() => ({}));
            const nowIso = new Date().toISOString();
            if (!resp.ok) {
              const errMsg =
                data?.error?.message || data?.detail || data?.message || `HTTP ${resp.status}`;
              setDebugResult({
                ok: false,
                source: '',
                latencyMs,
                cacheHit: false,
                rowCount: 0,
                rows: [],
                raw: data,
                limitations: [],
                exportUrl: null,
                errorMessage: String(errMsg),
                at: nowIso,
              });
              setLiveTelemetryMap((prev) => ({
                ...prev,
                [activeDataTool.id]: {
                  lastSource: '',
                  lastStatus: 'error',
                  lastLatencyMs: latencyMs,
                  lastCacheHit: false,
                  lastAt: nowIso,
                },
              }));
              return;
            }
            const rows: Array<Record<string, unknown>> = Array.isArray(data.rows) ? data.rows : [];
            const hitSource = String(data.source || data.provider || '');
            const cacheHit = Boolean(data.cache_hit);
            const okStatus = Boolean(data.data_success);
            setDebugResult({
              ok: okStatus,
              source: hitSource,
              latencyMs,
              cacheHit,
              rowCount: Number(data.row_count ?? rows.length),
              rows,
              raw: data,
              limitations: Array.isArray(data.limitations) ? data.limitations.map(String) : [],
              exportUrl: typeof data.export_url === 'string' ? data.export_url : null,
              errorMessage: okStatus ? '' : String(data.status || '数据返回为空或受限'),
              at: nowIso,
            });
            setLiveTelemetryMap((prev) => ({
              ...prev,
              [activeDataTool.id]: {
                lastSource: hitSource,
                lastStatus: okStatus ? 'ok' : 'degraded',
                lastLatencyMs: latencyMs,
                lastCacheHit: cacheHit,
                lastAt: nowIso,
              },
            }));
          } catch (err) {
            const latencyMs = Math.max(
              1,
              Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0),
            );
            setDebugResult({
              ok: false,
              source: '',
              latencyMs,
              cacheHit: false,
              rowCount: 0,
              rows: [],
              raw: null,
              limitations: [],
              exportUrl: null,
              errorMessage: err instanceof Error ? err.message : '网络请求失败',
              at: new Date().toISOString(),
            });
          } finally {
            setDebugBusy(false);
          }
        };
        const freeProviderCount = orderedProviders.filter((prov) => {
          const binding = bindingBySource.get(prov.sourceId);
          return binding ? Boolean(binding.callable) : classifyProviderAccess(prov.credential).isFree;
        }).length;
        const sortedVisibleParams = [...visibleParams].sort((a, b) => {
          const rank = (raw: string) => {
            const p = parseParamRequirement(raw);
            return p.tone === 'required' ? 0 : p.tone === 'cond' ? 1 : 2;
          };
          return rank(a.required) - rank(b.required);
        });
        return (
          <GlassModal
            open={true}
            className="capability-preview-dialog rwb-tool-doc-dialog"
            title={
              <span className="rwb-tool-doc-title-inline">
                <span>{resolveDataToolTitle(activeDataTool)}</span>
                <CopyableCode value={activeDataTool.id} toastMessage="已复制接口标识" className="rwb-tool-doc-title-id" />
              </span>
            }
            closeLabel="×"
            onClose={() => setActiveDataToolId(null)}
            footer={
              <div className="rwb-tool-doc-footer">
                {isDataHubTool ? (
                  <a
                    className="rwb-button"
                    href={sanitizeHref('#/settings/data')}
                    onClick={() => setActiveDataToolId(null)}
                  >
                    配置数据源
                  </a>
                ) : (
                  <Button onClick={() => setActiveDataToolId(null)}>关闭</Button>
                )}
                <Button
                  variant="primary"
                  disabled={props.busy || !activeDataTool.selectable}
                  onClick={(e) => {
                    e.stopPropagation();
                    const target = activeDataTool;
                    const collected = isDataHubTool ? collectDebugArguments() : null;
                    setActiveDataToolId(null);
                    props.onUseEntry?.({
                      id: target.id,
                      kind: 'tool',
                      name: resolveDataToolTitle(target),
                      description: target.doc?.summary || runtimeMeta?.summary || target.description || '',
                      source: isDataHubTool ? 'DataHub' : isExternalMcpTool ? '外部 MCP' : '运行时内置',
                      sourceKey: 'builtin',
                      category: domainName,
                      status: target.availability || 'available',
                      statusLabel: activeDataToolAvail.label,
                      available: Boolean(target.selectable),
                      formats: [],
                      toolId: target.id,
                      ...(collected && collected.ok && Object.keys(collected.args).length > 0
                        ? { sampleParams: collected.args }
                        : {}),
                    });
                  }}
                >
                  带入 Harness Agent
                </Button>
              </div>
            }
          >
            <div className="rwb-tool-doc-body">
              <div className="rwb-tool-doc-hero">
                <div className="rwb-tool-doc-meta">
                  <span className={`rwb-tool-doc-status is-${activeDataToolAvail.tone}`}>
                    <span className={`rwb-cap-status-dot is-${activeDataToolAvail.tone}`} aria-hidden="true" />
                    <span>{activeDataToolAvail.label}</span>
                  </span>
                  <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                  <span className="rwb-tool-doc-domain">{domainName}</span>
                  {isDataHubTool && orderedProviders.length ? (
                    <>
                      <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                      <span className="rwb-tool-doc-domain">{orderedProviders.length} 个数据源</span>
                    </>
                  ) : null}
                </div>
                <p className="rwb-tool-doc-summary">
                  {doc?.summary || runtimeMeta?.summary || activeDataTool.description || '暂无说明'}
                </p>
              </div>

              <Tabs
                label="接口详情视图"
                gliding
                className="rwb-tool-doc-tabs"
                value={toolDocTab}
                onChange={(next) => setToolDocTab(next as 'params' | 'overview' | 'example')}
                items={[
                  {
                    value: 'params',
                    label: '输入参数',
                    badge: visibleParams.length || undefined,
                  },
                  {
                    value: 'overview',
                    label: isDataHubTool ? '数据源' : isExternalMcpTool ? '来源' : '能力与约束',
                    badge: isDataHubTool && orderedProviders.length ? orderedProviders.length : undefined,
                  },
                  {
                    value: 'example',
                    label: isDataHubTool ? '在线调试' : '调用示例',
                  },
                ]}
              />

              {toolDocTab === 'overview' ? (
                <div key="tool-tab-overview" className="rwb-tool-doc-section rwb-tab-panel-animated">
                  {isDataHubTool && liveLastRun ? (
                    <div className="rwb-tool-telemetry-line" role="status">
                      <span
                        className={`rwb-cap-status-dot is-${liveLastRun.lastStatus === 'ok' ? 'success' : liveLastRun.lastStatus === 'degraded' ? 'neutral' : 'danger'}`}
                        aria-hidden="true"
                      />
                      <span>
                        最近调用：
                        {liveLastRun.lastSource ? `命中 ${resolveSourceDisplayName(liveLastRun.lastSource)}` : '执行异常'}
                        {liveLastRun.lastLatencyMs ? ` · ${liveLastRun.lastLatencyMs}ms` : ''}
                        {liveLastRun.lastCacheHit ? ' · 缓存命中' : ' · 实时拉取'}
                        {liveLastRun.lastAt ? ` · ${formatRelativeAge(liveLastRun.lastAt)}` : ''}
                      </span>
                    </div>
                  ) : null}
                  {orderedProviders.length ? (
                    <>
                      <p className="rwb-tool-doc-route-summary">
                        按优先级自动路由 · 共 {orderedProviders.length} 源
                        {freeProviderCount ? `（${freeProviderCount} 个当前可调）` : '（需配置凭据后调用）'}
                      </p>
                      <div className="rwb-tool-doc-provider-list">
                        {orderedProviders.map((prov, idx) => {
                          const displayName = resolveSourceDisplayName(prov.sourceId);
                          const access = classifyProviderAccess(prov.credential);
                          const chips = parseFieldChips(prov.fields);
                          const binding = bindingBySource.get(prov.sourceId);
                          const rankNum = binding ? String(binding.priority) : prov.priority.match(/^\d+/)?.[0] || String(idx + 1);
                          const rankLabel = idx === 0 ? '首选' : idx === 1 ? '备选' : '兜底';
                          const isPrimary = Boolean(binding?.isPrimary);
                          const needsConfig = binding ? !binding.callable : !access.isFree;
                          const provKey = `${activeDataTool.id}:${prov.sourceId}:${idx}`;
                          const chipsExpanded = Boolean(expandedProviderKeys[provKey]);
                          const shownChips = chipsExpanded ? chips : chips.slice(0, 10);
                          return (
                            <article key={`${prov.sourceId}-${idx}`} className="rwb-tool-doc-provider-card">
                              <div className="rwb-tool-doc-provider-head">
                                <div className="rwb-tool-doc-provider-ident">
                                  <span className="rwb-tool-doc-rank">#{rankNum}</span>
                                  <strong className="rwb-tool-doc-provider-name">{displayName}</strong>
                                  <span className="rwb-tool-doc-priority-note">{rankLabel}</span>
                                  {isPrimary ? (
                                    <span className="rwb-tool-primary-pill">当前主源</span>
                                  ) : null}
                                </div>
                                <div className="rwb-action-row">
                                  {needsConfig ? (
                                    <a
                                      className="rwb-tool-config-link"
                                      href={sanitizeHref(`#/settings/data?connection=${encodeURIComponent(prov.sourceId)}`)}
                                      onClick={() => setActiveDataToolId(null)}
                                    >
                                      去配置此源
                                    </a>
                                  ) : null}
                                  <span className={`rwb-tool-doc-access-pill${access.isFree ? ' is-free' : ''}`}>
                                    {access.label}
                                  </span>
                                </div>
                              </div>

                              {prov.coverage ? (
                                <p className="rwb-tool-doc-provider-coverage">{prov.coverage}</p>
                              ) : null}

                              {chips.length ? (
                                <div className="rwb-tool-doc-chips">
                                  {shownChips.map((field) => (
                                    <code key={field} className="rwb-tool-doc-chip">
                                      {field}
                                    </code>
                                  ))}
                                  {chips.length > 10 ? (
                                    <button
                                      type="button"
                                      className="rwb-tool-doc-chip-more"
                                      aria-expanded={chipsExpanded}
                                      onClick={() =>
                                        setExpandedProviderKeys((prev) => ({
                                          ...prev,
                                          [provKey]: !prev[provKey],
                                        }))
                                      }
                                    >
                                      {chipsExpanded ? '收起' : `+${chips.length - 10}`}
                                    </button>
                                  ) : null}
                                </div>
                              ) : prov.fields ? (
                                <p className="rwb-tool-doc-provider-note">返回字段：{prov.fields}</p>
                              ) : null}

                              {prov.limitations && prov.limitations !== '—' ? (
                                <p className="rwb-tool-doc-provider-limit">{prov.limitations}</p>
                              ) : null}
                            </article>
                          );
                        })}
                      </div>
                    </>
                  ) : isExternalMcpTool ? (
                    <div className="rwb-tool-doc-provider-list">
                      <article className="rwb-tool-doc-provider-card">
                        <div className="rwb-tool-doc-provider-head">
                          <div className="rwb-tool-doc-provider-ident">
                            <span className="rwb-tool-doc-rank">MCP</span>
                            <strong className="rwb-tool-doc-provider-name">{domainName}</strong>
                          </div>
                          <span className="rwb-tool-doc-access-pill is-free">外部 MCP 已接入</span>
                        </div>
                        <p className="rwb-tool-doc-provider-coverage">
                          此工具由已安装的外部 MCP 服务器提供，带入 Harness Agent 后按当前 MCP 审批策略执行。
                        </p>
                      </article>
                    </div>
                  ) : runtimeMeta?.capabilities.length ? (
                    <div className="rwb-tool-doc-provider-list">
                      {runtimeMeta.capabilities.map((cap, idx) => (
                        <article key={`rt-cap-${idx}`} className="rwb-tool-doc-provider-card">
                          <div className="rwb-tool-doc-provider-head">
                            <div className="rwb-tool-doc-provider-ident">
                              <span className="rwb-tool-doc-rank">{idx + 1}</span>
                              <strong className="rwb-tool-doc-provider-name">{cap.title}</strong>
                            </div>
                            <span className="rwb-tool-doc-access-pill is-builtin">{runtimeMeta.access}</span>
                          </div>
                          <p className="rwb-tool-doc-provider-coverage">{cap.coverage}</p>
                          {cap.limits ? <p className="rwb-tool-doc-provider-limit">{cap.limits}</p> : null}
                        </article>
                      ))}
                    </div>
                  ) : (
                    <dl className="rwb-detail-facts">
                      <div>
                        <dt>公开可用来源</dt>
                        <dd>
                          {activeDataTool.publicSources?.length
                            ? activeDataTool.publicSources.map(resolveSourceDisplayName).join('、')
                            : '无免密钥公开源'}
                        </dd>
                      </div>
                      <div>
                        <dt>需配置来源</dt>
                        <dd>
                          {activeDataTool.credentialSources?.length
                            ? activeDataTool.credentialSources.map(resolveSourceDisplayName).join('、')
                            : '无'}
                        </dd>
                      </div>
                    </dl>
                  )}
                </div>
              ) : null}

              {toolDocTab === 'params' ? (
                <div key="tool-tab-params" className="rwb-tool-doc-section rwb-tab-panel-animated">
                  {sortedVisibleParams.length ? (
                    <div className="rwb-tool-doc-param-list">
                      {sortedVisibleParams.map((param) => {
                        const parsed = parseParamRequirement(param.required);
                        return (
                          <div key={param.name} className="rwb-tool-doc-param-row">
                            <div className="rwb-tool-doc-param-head">
                              <code className="rwb-tool-doc-param-name">{param.name}</code>
                              <span className="rwb-tool-doc-param-type">{param.type}</span>
                              {parsed.defaultVal ? (
                                <span className="rwb-tool-doc-default-chip">默认 {parsed.defaultVal}</span>
                              ) : null}
                              <span
                                className={`rwb-tool-doc-req-badge${parsed.tone === 'required' ? ' is-required' : parsed.tone === 'cond' ? ' is-cond' : ''}`}
                              >
                                {parsed.badge}
                              </span>
                            </div>
                            <p className="rwb-tool-doc-param-desc">{param.description}</p>
                            {param.constraint ? (
                              <p className="rwb-tool-doc-param-constraint">{param.constraint}</p>
                            ) : null}
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="rwb-tool-doc-muted">该工具由 Agent 运行时按会话策略自动装配参数。</p>
                  )}

                  {returns.length ? (
                    <div className="rwb-tool-doc-block">
                      <h3>返回结构</h3>
                      <div className="rwb-tool-doc-param-list">
                        {returns.map((ret) => (
                          <div key={ret.name} className="rwb-tool-doc-param-row">
                            <div className="rwb-tool-doc-param-head">
                              <code className="rwb-tool-doc-param-name">{ret.name}</code>
                              <span className="rwb-tool-doc-param-type">{ret.type}</span>
                              {ret.unit ? <span className="rwb-tool-doc-req-badge">{ret.unit}</span> : null}
                            </div>
                            <p className="rwb-tool-doc-param-desc">{ret.description}</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {toolDocTab === 'example' ? (
                <div key="tool-tab-example" className="rwb-tool-doc-section rwb-tab-panel-animated">
                  {isDataHubTool ? (
                    <>
                      <div className="rwb-tool-doc-code-card rwb-tool-debug-card">
                        <div className="rwb-tool-debug-head">
                          <SegmentedControl
                            label="参数编辑模式"
                            hideLegend
                            gliding
                            size="sm"
                            className="rwb-skills-seg-compact"
                            value={debugInputMode}
                            onChange={(next) => {
                              if (next === 'json') {
                                const current = collectDebugArguments();
                                if (current.ok && Object.keys(current.args).length > 0) {
                                  setDebugJsonText(JSON.stringify(current.args, null, 2));
                                }
                              }
                              setDebugInputMode(next as 'form' | 'json');
                            }}
                            options={[
                              { value: 'form', label: '表单' },
                              { value: 'json', label: 'JSON' },
                            ]}
                          />
                          <div className="rwb-tool-debug-actions">
                            <label className="rwb-tool-debug-refresh">
                              <input
                                type="checkbox"
                                checked={debugRefresh}
                                onChange={(e) => setDebugRefresh(e.target.checked)}
                              />
                              <span>跳过缓存</span>
                            </label>
                            <Button
                              size="sm"
                              onClick={() => {
                                const current = collectDebugArguments();
                                const text = current.ok
                                  ? JSON.stringify(current.args, null, 2)
                                  : exampleText;
                                if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                                  void navigator.clipboard.writeText(text);
                                  triggerTransientCopy(setCopiedExampleId, activeDataTool.id);
                                  notifyToast('已复制调试参数', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-params' });
                                }
                              }}
                            >
                              <ShellIcon name={copiedExampleId === activeDataTool.id ? 'check' : 'copy'} />
                              <span>{copiedExampleId === activeDataTool.id ? '已复制' : '复制参数'}</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="primary"
                              pending={debugBusy}
                              disabled={!activeDataTool.selectable}
                              onClick={() => void runToolLiveTest()}
                            >
                              {debugBusy ? '试跑中…' : '试跑一次'}
                            </Button>
                          </div>
                        </div>

                        <div className="rwb-tool-debug-body">
                          {debugInputMode === 'form' ? (
                            sortedVisibleParams.length ? (() => {
                              const prioritizedParams = [...sortedVisibleParams].sort((a, b) => {
                                const aParsed = parseParamRequirement(a.required);
                                const bParsed = parseParamRequirement(b.required);
                                const aScore = aParsed.tone === 'required' ? 0 : aParsed.tone === 'cond' ? 1 : (debugFormValues[a.name] ?? '').trim() !== '' ? 2 : 3;
                                const bScore = bParsed.tone === 'required' ? 0 : bParsed.tone === 'cond' ? 1 : (debugFormValues[b.name] ?? '').trim() !== '' ? 2 : 3;
                                return aScore - bScore;
                              });
                              const coreParams: typeof prioritizedParams = [];
                              const extraOptionalParams: typeof prioritizedParams = [];
                              for (const param of prioritizedParams) {
                                const parsed = parseParamRequirement(param.required);
                                const hasVal = (debugFormValues[param.name] ?? '').trim() !== '';
                                if (parsed.tone !== 'optional' || hasVal || coreParams.length < 4) {
                                  coreParams.push(param);
                                } else {
                                  extraOptionalParams.push(param);
                                }
                              }
                              const renderDebugField = (param: (typeof prioritizedParams)[number]) => {
                                const parsed = parseParamRequirement(param.required);
                                const cleanType = (param.type || 'string')
                                  .replace(/\s*\|\s*(?:null|none)\b/gi, '')
                                  .trim();
                                const isWide = /^(question|query|prompt|keywords|filter|expression)$/i.test(param.name);
                                const currentVal = debugFormValues[param.name] ?? '';
                                return (
                                  <label
                                    key={`dbg-${param.name}`}
                                    className={`rwb-tool-debug-field${isWide ? ' is-wide' : ''}`}
                                  >
                                    <span className="rwb-tool-debug-field-head">
                                      <code>{param.name}</code>
                                      {parsed.tone === 'required' ? (
                                        <span className="rwb-tool-doc-req-badge is-required">必填</span>
                                      ) : parsed.tone === 'cond' ? (
                                        <span className="rwb-tool-doc-req-badge is-cond">条件</span>
                                      ) : null}
                                      <span className="rwb-tool-debug-type">{cleanType}</span>
                                    </span>
                                    <input
                                      type="text"
                                      className={currentVal.trim() ? 'is-filled' : undefined}
                                      value={currentVal}
                                      placeholder={param.description || param.name}
                                      onChange={(e) =>
                                        setDebugFormValues((prev) => ({
                                          ...prev,
                                          [param.name]: e.target.value,
                                        }))
                                      }
                                    />
                                  </label>
                                );
                              };
                              return (
                                <div className="rwb-tool-debug-form-stack">
                                  <div className="rwb-tool-debug-form">
                                    {coreParams.map(renderDebugField)}
                                  </div>
                                  {extraOptionalParams.length ? (
                                    <details className="rwb-tool-debug-more">
                                      <summary>
                                        <span>展开其余 {extraOptionalParams.length} 个可选参数</span>
                                      </summary>
                                      <div className="rwb-tool-debug-form rwb-tool-debug-form-extra">
                                        {extraOptionalParams.map(renderDebugField)}
                                      </div>
                                    </details>
                                  ) : null}
                                </div>
                              );
                            })() : (
                              <p className="rwb-tool-doc-muted">此接口无需额外参数，直接点击「试跑一次」即可。</p>
                            )
                          ) : (
                            <textarea
                              className="rwb-tool-debug-json"
                              rows={7}
                              value={debugJsonText}
                              onChange={(e) => setDebugJsonText(e.target.value)}
                              aria-label="JSON 调试参数"
                            />
                          )}
                        </div>
                      </div>

                      {debugResult ? (
                        <div className="rwb-tool-debug-result">
                          <div className="rwb-tool-debug-receipt">
                            <span className={`rwb-cap-status-dot is-${debugResult.ok ? 'success' : 'danger'}`} aria-hidden="true" />
                            <span>
                              {debugResult.ok
                                ? `命中 ${resolveSourceDisplayName(debugResult.source) || 'DataHub'}`
                                : debugResult.errorMessage || '调用受限'}
                            </span>
                            <span>· {debugResult.latencyMs}ms</span>
                            {debugResult.source ? (
                              <span>· {debugResult.cacheHit ? '缓存命中' : '实时拉取'}</span>
                            ) : null}
                            <span>· 共 {debugResult.rowCount} 行</span>
                            <div className="rwb-tool-debug-receipt-actions">
                              <button
                                type="button"
                                className="rwb-tool-config-link"
                                onClick={() => {
                                  const payload = JSON.stringify(
                                    debugResult.rows.length > 0 ? debugResult.rows.slice(0, 20) : debugResult.raw,
                                    null,
                                    2,
                                  );
                                  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                                    void navigator.clipboard.writeText(payload);
                                    triggerTransientCopy(setCopiedDebugResultId, activeDataTool.id);
                                    notifyToast('已复制调试结果 JSON', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-json' });
                                  }
                                }}
                              >
                                {copiedDebugResultId === activeDataTool.id ? '已复制 JSON' : '复制 JSON'}
                              </button>
                              {debugResult.exportUrl ? (
                                <a
                                  className="rwb-tool-config-link"
                                  href={sanitizeHref(debugResult.exportUrl)}
                                  download
                                >
                                  导出 CSV
                                </a>
                              ) : null}
                              <button
                                type="button"
                                className="rwb-tool-config-link"
                                onClick={() =>
                                  setDebugResultView((prev) => (prev === 'table' ? 'json' : 'table'))
                                }
                              >
                                {debugResultView === 'table' ? '看 JSON' : '看表格'}
                              </button>
                            </div>
                          </div>

                          {debugResult.limitations.length ? (
                            <p className="rwb-tool-doc-provider-limit">
                              口径说明：{debugResult.limitations.join('；')}
                            </p>
                          ) : null}

                          {debugResultView === 'table' && debugResult.rows.length > 0 ? (() => {
                            const sampleRows = debugResult.rows.slice(0, 20);
                            const cols = Object.keys(sampleRows[0] || {}).slice(0, 10);
                            return (
                              <div className="rwb-tool-debug-table-wrap">
                                <table className="rwb-tool-debug-table">
                                  <thead>
                                    <tr>
                                      {cols.map((col) => (
                                        <th key={col}>{col}</th>
                                      ))}
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {sampleRows.map((row, rIdx) => (
                                      <tr key={`row-${rIdx}`}>
                                        {cols.map((col) => {
                                          const v = row[col];
                                          const isNumeric = typeof v === 'number';
                                          const text =
                                            v === null || v === undefined
                                              ? '—'
                                              : typeof v === 'object'
                                                ? JSON.stringify(v)
                                                : String(v);
                                          return (
                                            <td key={col} className={isNumeric ? 'is-num' : undefined}>
                                              {text}
                                            </td>
                                          );
                                        })}
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            );
                          })() : (
                            <pre className="rwb-tool-doc-code">
                              <code>
                                {JSON.stringify(
                                  debugResult.rows.length > 0 ? debugResult.rows.slice(0, 20) : debugResult.raw,
                                  null,
                                  2,
                                )}
                              </code>
                            </pre>
                          )}
                        </div>
                      ) : null}
                    </>
                  ) : exampleText ? (
                    <div className="rwb-tool-doc-code-card">
                      <div className="rwb-tool-doc-example-head">
                        <span>JSON 请求示例</span>
                        <Button
                          size="sm"
                          onClick={() => {
                            if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                              void navigator.clipboard.writeText(exampleText);
                              triggerTransientCopy(setCopiedExampleId, activeDataTool.id);
                              notifyToast('已复制调用示例', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-example' });
                            }
                          }}
                        >
                          <ShellIcon name={copiedExampleId === activeDataTool.id ? 'check' : 'copy'} />
                          <span>{copiedExampleId === activeDataTool.id ? '已复制' : '复制'}</span>
                        </Button>
                      </div>
                      <pre className="rwb-tool-doc-code">
                        <code>{exampleText}</code>
                      </pre>
                    </div>
                  ) : (
                    <p className="rwb-tool-doc-muted">暂无调用示例。</p>
                  )}
                </div>
              ) : null}
            </div>
          </GlassModal>
        );
      })()}

      {props.mcpServerDialog ? (
        <MCPServerModal
          dialog={props.mcpServerDialog}
          onClose={() => props.onCloseMCPServer?.()}
          onInstallAction={props.onMCPInstallAction}
          onToolPolicySubmit={props.onMCPToolPolicySubmit}
        />
      ) : null}

      {showConnectorMarket ? <MCPMarketSection key="skills-connector-market" props={props} /> : null}

      <GlassModal
        title={
          activeTeamTemplate ? (
            <span className="rwb-tool-doc-title-inline">
              <span>{activeTeamTemplate.title}</span>
              <Badge size="sm" tone="neutral">只读</Badge>
            </span>
          ) : (
            '团队模板'
          )
        }
        open={Boolean(activeTeamTemplate)}
        size="lg"
        onClose={() => setActiveTeamTemplate(null)}
        footer={
          activeTeamTemplate ? (
            <div className="rwb-action-row">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                    void navigator.clipboard.writeText(activeTeamTemplate.content);
                    notifyToast('已复制模板内容', { tone: 'success' });
                  }
                }}
              >
                <ShellIcon name="copy" />
                <span>复制模板</span>
              </Button>
              <a
                className="rwb-button"
                data-variant="primary"
                data-size="sm"
                href={sanitizeHref(`#/claw?prompt=${encodeURIComponent(activeTeamTemplate.content)}`)}
              >
                在 Claw 中使用
              </a>
              <Button size="sm" variant="ghost" onClick={() => setActiveTeamTemplate(null)}>
                关闭
              </Button>
            </div>
          ) : null
        }
      >
        {activeTeamTemplate ? (
          <div className="rwb-stack-sm">
            <div className="rwb-muted-sm">
              {[
                activeTeamTemplate.category || null,
                activeTeamTemplate.published_by ? `发布人：${activeTeamTemplate.published_by}` : null,
                formatTemplateRelativeTime(activeTeamTemplate.updated_at) || null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </div>
            {activeTeamTemplate.summary ? (
              <p className="rwb-muted-sm">{activeTeamTemplate.summary}</p>
            ) : null}
            <div className="rwb-team-tpl-markdown">
              <SafeMarkdown content={activeTeamTemplate.content} />
            </div>
          </div>
        ) : null}
      </GlassModal>

      <GlassModal
        title="发布团队技能模板"
        open={publishOpen}
        size="md"
        onClose={() => {
          if (!publishBusy) {
            setPublishOpen(false);
            setPublishError('');
          }
        }}
        footer={
          <>
            <Button
              size="sm"
              variant="ghost"
              disabled={publishBusy}
              onClick={() => {
                setPublishOpen(false);
                setPublishError('');
              }}
            >
              取消
            </Button>
            <Button
              type="submit"
              form="rwb-team-skill-publish-form"
              size="sm"
              variant="primary"
              pending={publishBusy}
            >
              发布模板
            </Button>
          </>
        }
      >
        <form id="rwb-team-skill-publish-form" className="rwb-stack-sm" onSubmit={handlePublishTemplate}>
          {publishError ? <StatusBanner tone="danger">{publishError}</StatusBanner> : null}
          <Field label="模板名称" required>
            {(attrs) => (
              <input
                {...attrs}
                type="text"
                maxLength={120}
                placeholder="例如：财报点评标准框架"
                value={publishTitle}
                onChange={(e) => setPublishTitle(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="分类">
            {(attrs) => (
              <input
                {...attrs}
                type="text"
                maxLength={40}
                placeholder="例如：公司研究 / 宏观 / 行业"
                value={publishCategory}
                onChange={(e) => setPublishCategory(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="摘要说明">
            {(attrs) => (
              <input
                {...attrs}
                type="text"
                maxLength={240}
                placeholder="一句话概括适用场景"
                value={publishSummary}
                onChange={(e) => setPublishSummary(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="模板内容 (Markdown)" required>
            {(attrs) => (
              <textarea
                {...attrs}
                rows={8}
                placeholder="输入可复用的技能指令或分析步骤（Markdown）"
                value={publishContent}
                onChange={(e) => setPublishContent(e.currentTarget.value)}
              />
            )}
          </Field>
        </form>
      </GlassModal>

      <GlassModal
        title="确认撤回团队模板"
        open={Boolean(revokeTarget)}
        size="sm"
        onClose={() => {
          if (!revokeBusy) setRevokeTarget(null);
        }}
        footer={
          <>
            <Button
              size="sm"
              variant="ghost"
              disabled={revokeBusy}
              onClick={() => setRevokeTarget(null)}
            >
              取消
            </Button>
            <Button
              size="sm"
              variant="danger"
              pending={revokeBusy}
              onClick={() => void handleRevokeTemplate()}
            >
              确认撤回
            </Button>
          </>
        }
      >
        <p className="rwb-muted-sm">
          确定撤回团队模板「{revokeTarget?.title ?? ''}」？撤回后成员将无法继续在团队模板库查看。
        </p>
      </GlassModal>

      <GlassModal
        title="接入外部 Harness Agent"
        open={harnessModalOpen}
        size="md"
        onClose={() => setHarnessModalOpen(false)}
        footer={
          <div className="rwb-action-row">
            <Button size="sm" variant="ghost" onClick={() => setHarnessModalOpen(false)}>
              关闭
            </Button>
          </div>
        }
      >
        <HarnessOnboardingPanel
          allowed={allowHarness}
          endpointUrl={harnessStatus.endpointUrl || defaultHarnessEndpoint}
          lastConnectedAt={harnessStatus.lastConnectedAt}
          lastClientHint={harnessStatus.lastClientHint}
          showTokenLink
        />
      </GlassModal>

      {formOverlay}
    </section>
  );
}
