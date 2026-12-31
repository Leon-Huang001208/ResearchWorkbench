import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  SecretInput,
  SegmentedControl,
  StateView,
  StatusBanner,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import {
  LocalDataBridgeSection,
  resolveBridgeDevices,
  withBase,
  type BridgeStatusData,
} from '../AccountHistoryWorkspace';
import { LocalBridgeStatusBar } from '../LocalBridgeStatusBar';
import { SettingsSelect } from './shared';
import type { SettingsWorkbenchProps } from './types';

const DATA_TOKEN_FIELDS: Record<string, { field: string; label: string; placeholder?: string; mcpVerify?: boolean }> = {
  tinysoft: { field: 'token', label: '天软 CJ_KEY', placeholder: '输入天软 CJ_KEY…' },
  tushare: { field: 'token', label: 'Tushare Token', placeholder: '输入 Tushare Pro Token…' },
  tavily: { field: 'api_key', label: 'Tavily API Key', placeholder: '输入 Tavily API Key（tvly-...）' },
  bocha: { field: 'api_key', label: '博查 API Key', placeholder: '输入博查 Bocha API Key（sk-...）' },
  bing: { field: 'api_key', label: 'Bing API Key' },
  ext_ths: { field: 'refresh_token', label: 'Refresh Token', placeholder: '输入同花顺 refresh_token（仅存本机）' },
  ext_daole: { field: 'api_key', label: '道乐 API Key' },
  ext_tikhub: { field: 'api_key', label: 'TikHub API Key' },
  ext_cicc: { field: 'api_key', label: '中金点睛凭据 JSON' },
  ext_finance_mcp: { field: 'api_key', label: '华安 IFD MCP Key', mcpVerify: true },
  ext_gjresearch: { field: 'api_key', label: '国金金工 MCP Key', mcpVerify: true },
};

const WIND_ADAPTER_OPTIONS = [
  ['auto', '自动选择'],
  ['client_api', 'Wind Client API'],
  ['excel', 'Wind Excel 插件'],
] as const;

const MYSQL_TLS_OPTIONS = [
  ['required_no_verify', '强制 TLS（不校验证书）'],
] as const;

const MYSQL_CHARSET_OPTIONS = [
  ['gbk', 'gbk（华源金工库推荐）'],
  ['utf8mb4', 'utf8mb4'],
  ['utf8', 'utf8'],
] as const;

const DATA_AUTH_LABELS: Record<string, string> = {
  none: '内置公开',
  api_key: 'API Key',
  account: '账号凭据',
  terminal: '本机会话',
  local: '本机能力',
};

export interface DataSourceRecord {
  id: string;
  name?: string;
  label?: string;
  group?: string;
  auth_type?: string;
  auth_kind?: string;
  description?: string;
  configured?: boolean;
  callable?: boolean;
  integration_completed?: boolean;
  bucket?: string;
  probe_status?: string;
  execution_mode?: string;
  storage?: string;
  error_code?: string;
  failure_code?: string;
  auto_probe_consent_required?: boolean;
  auto_probe_consent?: boolean;
  actions?: string[];
  stages?: Record<string, unknown>;
  execution_evidence?: Array<{ capability?: string; status?: string; completed_at?: string; failure_code?: string }>;
  readiness?: { failure_code?: string };
}

function dataSourceNeedsAuth(source: DataSourceRecord): boolean {
  const auth = source.auth_type || source.auth_kind || '';
  return auth === 'api_key' || auth === 'account' || auth === 'terminal';
}

function dataSourceAuthLabel(source: DataSourceRecord): string {
  return DATA_AUTH_LABELS[source.auth_type || source.auth_kind || ''] || '按来源要求';
}

type PublicSourceCategory = 'market' | 'macro' | 'news' | 'commodity';

const PUBLIC_SOURCE_CATEGORIES: ReadonlyArray<{ id: 'all' | PublicSourceCategory; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'market', label: '行情与基金' },
  { id: 'macro', label: '宏观与央行' },
  { id: 'news', label: '资讯与舆情' },
  { id: 'commodity', label: '大宗与商品' },
];

const PUBLIC_DUPLICATE_OR_META_IDS = new Set([
  'ext_registry',
  'cls',
  'eastmoney_fund',
  'eastmoney_market',
]);

const AUTH_SECONDARY_ALIAS_IDS = new Set(['zhiqiu_wechat', 'zhiqiu_transcript']);
const DEPRECATED_HIDDEN_SOURCE_IDS = new Set(['bing', 'ifind']);

const DATA_SOURCE_META: Record<
  string,
  {
    displayName?: string;
    badge: string;
    icon?: string;
    svgIcon?: string;
    padded?: boolean;
    tone?: string;
    category?: PublicSourceCategory;
    summary: string;
  }
> = {
  wind: { badge: 'W', icon: '/static/icons/sources/wind.png', tone: 'blue', summary: '万得金融终端 · 实时行情、财务、宏观与研报（本机会话）' },
  tinysoft: { badge: '天', icon: '/static/icons/sources/tinysoft.png', tone: 'teal', summary: '天软量化平台 · A股高频与因子数据（CJ_KEY）' },
  ifind: { badge: 'iF', icon: '/static/icons/sources/ext_ths.png', tone: 'indigo', summary: '同花顺 iFinD 桌面终端 · 行情与基本面数据（本机会话）' },
  mysql: {
    displayName: '华源金工 · 量化因子库（MySQL）',
    badge: '华源',
    icon: '/static/icons/sources/huayuan.png',
    padded: true,
    tone: 'amber',
    summary: '华源金工只读量化数仓 · 488 因子与 MFE、Barra CNE6、AI 打分、黄金择时与金工论文图谱（账号凭据）',
  },
  gsdatabase: {
    displayName: '国盛金工 · GSDatabase',
    badge: '国盛',
    icon: '/static/icons/sources/gsdatabase.png',
    padded: true,
    tone: 'indigo',
    summary: '国盛证券金工 OpenAPI · 115 高频 L2 因子簇、指增/ETF 轮动持仓权重、风格行业轮动与宏观配置（机构账号）',
  },
  ext_finance_mcp: {
    displayName: '华安基金 · 金融数据 MCP',
    badge: 'IFD',
    icon: '/static/icons/sources/ext_finance_mcp.png',
    tone: 'emerald',
    summary: '华安基金 IFD 金融 MCP · 盘面、公告与研报工具（API Key）',
  },
  ext_gjresearch: {
    displayName: '国金证券 · 金工 MCP',
    badge: 'GJ',
    icon: '/static/icons/sources/ext_gjresearch.png',
    tone: 'violet',
    summary: '国金证券金工研究 MCP · 量化指标与因子工具（API Key）',
  },
  ext_ths: { badge: '同', icon: '/static/icons/sources/ext_ths.png', tone: 'amber', summary: '同花顺官方 HTTP 接口 · 行情、财务与资讯（Refresh Token）' },
  ext_daole: { badge: '道', icon: '/static/icons/sources/ext_daole.png', tone: 'blue', summary: '道乐 / 乐数 · 基金与资管渠道数据接口（API Key）' },
  ext_tikhub: { badge: 'TH', icon: '/static/icons/sources/ext_tikhub.png', tone: 'violet', summary: 'TikHub · 社交媒体与舆情热度数据接口（API Key）' },
  ext_cicc: { badge: '中', icon: '/static/icons/sources/ext_cicc.png', tone: 'amber', summary: '中金点睛 · 中金研究报告与观点数据（API Key）' },
  tushare: { badge: 'TS', icon: '/static/icons/sources/tushare.png', padded: true, tone: 'blue', summary: 'Tushare Pro · A股日线、交易日历与财务指标（纯 HTTP Token）' },
  tavily: { badge: 'TV', icon: '/static/icons/sources/tavily.png', tone: 'teal', summary: '联网搜索 · Tavily 英文与全球实时网页/研报检索（API Key）' },
  bocha: {
    displayName: '博查搜索',
    badge: '博',
    icon: '/static/icons/sources/bocha.svg',
    padded: true,
    tone: 'blue',
    summary: '联网搜索 · 博查中文财经新闻与公开网页检索（API Key）',
  },
  bing: { badge: 'BG', icon: '/static/icons/sources/bing.svg', padded: true, tone: 'blue', summary: 'Bing Search · 已停服旧占位项（API Key）' },
  zhiqiu_reports: {
    displayName: '知丘',
    badge: '知',
    icon: '/static/icons/sources/zhiqiu.png',
    padded: true,
    tone: 'indigo',
    summary: '知丘 · 卖方研报（含原版 PDF）、公众号与业绩会/路演纪要（多账号池轮动）',
  },
  zhiqiu_wechat: { badge: '公', icon: '/static/icons/sources/zhiqiu.png', padded: true, tone: 'emerald', summary: '知丘公众号 · 投研公众号文章监控（账号凭据）' },
  zhiqiu_transcript: { badge: '纪', icon: '/static/icons/sources/zhiqiu.png', padded: true, tone: 'violet', summary: '知丘纪要 · 业绩会与路演调研纪要（账号凭据）' },
  // 行情与基金
  akshare: { badge: 'AK', icon: '/static/icons/sources/akshare.png', padded: true, category: 'market', summary: '开源 A 股、基金、期货与宏观免费数据接口' },
  baostock: { badge: 'BS', icon: '/static/icons/sources/baostock.png', padded: true, category: 'market', summary: '证券宝 · A 股历史日线与复权财务数据' },
  ext_eastmoney: { badge: '东', icon: '/static/icons/sources/ext_eastmoney.png', category: 'market', summary: 'A 股盘面、板块资金流与公募基金净值' },
  eastmoney_fund: { badge: '东', icon: '/static/icons/sources/ext_eastmoney.png', category: 'market', summary: '东方财富公募基金净值与持仓公开数据' },
  eastmoney_market: { badge: '东', icon: '/static/icons/sources/ext_eastmoney.png', category: 'market', summary: '东方财富 A 股与板块公开市场行情' },
  ext_tencent: { badge: '腾', icon: '/static/icons/sources/ext_tencent.png', padded: true, category: 'market', summary: 'A 股、港股与美股实时行情快照' },
  ext_sina: { badge: '浪', icon: '/static/icons/sources/ext_sina.png', padded: true, category: 'market', summary: '沪深港美行情、期货与财经快讯' },
  ext_yahoo: { badge: 'YF', icon: '/static/icons/sources/ext_yahoo.png', category: 'market', summary: '全球股票、ETF、指数与汇率历史行情' },
  yahoo: { badge: 'YF', icon: '/static/icons/sources/ext_yahoo.png', category: 'market', summary: '全球股票、ETF 与指数公开行情' },
  ext_nasdaq: { badge: 'NQ', icon: '/static/icons/sources/ext_nasdaq.png', padded: true, category: 'market', summary: '纳斯达克上市公司、财报日历与市场数据' },
  ext_cboe: { badge: 'CB', icon: '/static/icons/sources/ext_cboe.png', padded: true, category: 'market', summary: 'VIX 波动率指数与芝加哥期权交易所数据' },
  ext_csindex: { badge: '证', icon: '/static/icons/sources/ext_csindex.png', padded: true, category: 'market', summary: '中证系列指数成分股、权重与估值指标' },
  csindex: { badge: '证', icon: '/static/icons/sources/ext_csindex.png', padded: true, category: 'market', summary: '中证指数官方成分与估值公开数据' },
  ext_danjuan: { badge: '雪', icon: '/static/icons/sources/ext_danjuan.png', category: 'market', summary: '公募基金组合、指数估值百分位与净值' },
  ext_funddb: { badge: '韭', icon: '/static/icons/sources/ext_funddb.png', category: 'market', summary: '基金经理业绩、风格归因与指数估值' },
  ext_etfrun: { badge: 'ET', icon: '/static/icons/sources/ext_etfrun.png', padded: true, category: 'market', summary: '场内 ETF 份额变化、溢价率与资金流向' },
  ext_sw_crowding: { badge: '申', icon: '/static/icons/sources/ext_sw_crowding.png', category: 'market', summary: '申万一级 / 二级行业成交额占比与拥挤度' },
  ext_realfund: { displayName: 'realfund 基金估算', badge: 'RF', svgIcon: 'candles', tone: 'teal', category: 'market', summary: '公募基金盘中实时净值估算接口' },
  ext_moex: { badge: 'MX', svgIcon: 'company', tone: 'slate', category: 'market', summary: '俄罗斯股票、债券与商品公开市场数据' },
  global_indices: { badge: '全', svgIcon: 'globe', tone: 'blue', category: 'market', summary: '美欧亚主要股指与跨市场表现汇总' },
  // 宏观与央行
  ext_fred: { badge: 'FR', icon: '/static/icons/sources/ext_fred.png', padded: true, category: 'macro', summary: '美国利率、通胀、就业与全球宏观经济数据库' },
  ext_fed: { badge: '联', icon: '/static/icons/sources/ext_fed.png', padded: true, category: 'macro', summary: 'FOMC 利率决议、资产负债表与政策声明' },
  ext_nyfed: { badge: '纽', icon: '/static/icons/sources/ext_fed.png', padded: true, category: 'macro', summary: 'SOFR 利率、隔夜逆回购与全球供应链压力指数' },
  ext_atlantafed: { badge: '亚', icon: '/static/icons/sources/ext_atlantafed.png', padded: true, category: 'macro', summary: 'GDPNow 实时经济增速模型与薪资追踪' },
  ext_treasury: { badge: '财', icon: '/static/icons/sources/ext_treasury.png', padded: true, category: 'macro', summary: '美债收益率曲线、TGA 余额与国债拍卖数据' },
  ext_bls: { badge: 'BL', icon: '/static/icons/sources/ext_bls.png', padded: true, category: 'macro', summary: 'CPI 通胀、非农就业与失业率官方数据' },
  bea_archive: { badge: 'BE', icon: '/static/icons/sources/bea_archive.png', padded: true, category: 'macro', summary: '美国经济分析局 GDP、PCE 与国际收支档案' },
  ext_worldbank: { badge: 'WB', icon: '/static/icons/sources/ext_worldbank.png', padded: true, category: 'macro', summary: '全球各国宏观经济、人口与发展指标库' },
  ext_sec_edgar: { badge: 'SE', icon: '/static/icons/sources/ext_sec_edgar.png', padded: true, category: 'macro', summary: '美股 10-K / 10-Q 财报、13F 持仓与监管公告' },
  ext_ici_fund_flows: { badge: 'IC', svgIcon: 'layers', tone: 'blue', category: 'macro', summary: '美国投资公司协会周度 / 月度基金申赎资金流' },
  ext_trading_economics: { badge: 'TE', icon: '/static/icons/sources/ext_trading_economics.png', padded: true, category: 'macro', summary: '全球宏观数据发布日程与预期值对照' },
  ext_fed_text: { badge: '政', icon: '/static/icons/sources/ext_fed.png', padded: true, category: 'macro', summary: '美联储与欧央行官员讲话、会议纪要与政策原文' },
  ext_official_schedule: { badge: '日', svgIcon: 'calendarClock', tone: 'indigo', category: 'macro', summary: '国内外主要交易所休市与重要宏观发布日历' },
  // 资讯与舆情
  cnstock: { displayName: '中国证券网', badge: '上', svgIcon: 'newspaper', tone: 'blue', category: 'news', summary: '上海证券报新闻与快讯的本地归档，非实时' },
  ext_cls: { badge: '财', icon: '/static/icons/sources/ext_cls.png', category: 'news', summary: '7×24 小时 A 股电报快讯与盘面异动' },
  cls: { badge: '财', icon: '/static/icons/sources/ext_cls.png', category: 'news', summary: '7×24 小时 A 股电报快讯与盘面异动' },
  ext_wallstreetcn: { badge: '华', icon: '/static/icons/sources/ext_wallstreetcn.png', category: 'news', summary: '全球宏观、美股与跨市场实时快讯' },
  ext_jin10: { badge: '金', icon: '/static/icons/sources/ext_jin10.png', category: 'news', summary: '外汇、黄金与全球宏观数据即时播报' },
  ext_reuters_rss: { badge: 'RT', icon: '/static/icons/sources/ext_reuters_rss.png', padded: true, category: 'news', summary: '路透社全球财经、科技与地缘资讯订阅' },
  ext_google_news: { badge: 'GN', icon: '/static/icons/sources/ext_google_news.png', padded: true, category: 'news', summary: '按主题与标的聚合的全球公开新闻流' },
  ext_reddit: { badge: 'RD', icon: '/static/icons/sources/ext_reddit.png', category: 'news', summary: '海外投资与科技社区讨论热度追踪' },
  ext_polymarket: { badge: 'PM', icon: '/static/icons/sources/ext_polymarket.png', category: 'news', summary: '美联储降息、选举与重大事件隐含概率' },
  ext_forexfactory: { badge: 'FF', icon: '/static/icons/sources/ext_forexfactory.png', category: 'news', summary: '全球外汇与宏观高影响事件周历' },
  ext_coindesk: { badge: 'CD', icon: '/static/icons/sources/ext_coindesk.png', category: 'news', summary: '数字资产与区块链行业主流媒体资讯' },
  ext_cointelegraph: { badge: 'CT', icon: '/static/icons/sources/ext_cointelegraph.png', category: 'news', summary: '加密市场快讯与链上动态报道' },
  ext_aihot: { badge: 'AI', svgIcon: 'radar', tone: 'violet', category: 'news', summary: 'AI 领域热点事件与技术动态聚合' },
  ext_earnings_transcripts: { badge: '纪', svgIcon: 'document', tone: 'teal', category: 'news', summary: '公开渠道业绩说明会问答与管理层表态' },
  ext_tech_industry: { badge: '芯', svgIcon: 'network', tone: 'indigo', category: 'news', summary: '算力、晶圆代工与云厂商资本开支公开追踪' },
  ext_rss_feeds: { badge: 'RS', svgIcon: 'newspaper', tone: 'slate', category: 'news', summary: '白名单机构与行业媒体 RSS 聚合源' },
  // 大宗与商品
  ext_wgc: { badge: 'WG', icon: '/static/icons/sources/ext_wgc.png', padded: true, category: 'commodity', summary: '全球央行购金、黄金 ETF 持仓与供需报告' },
  ext_lbma: { badge: 'LB', icon: '/static/icons/sources/ext_lbma.png', padded: true, category: 'commodity', summary: '伦敦金银市场协会基准定价与金库库存' },
  ext_cftc: { badge: 'CF', icon: '/static/icons/sources/ext_cftc.png', padded: true, category: 'commodity', summary: '大宗商品与金融期货 COT 持仓周报' },
  ext_spdr: { badge: 'SP', icon: '/static/icons/sources/ext_spdr.png', padded: true, category: 'commodity', summary: 'GLD 全球最大黄金 ETF 每日持仓变动' },
  ext_kapsarc: { badge: 'KP', icon: '/static/icons/sources/ext_kapsarc.png', padded: true, category: 'commodity', summary: '能源、原油与关键矿产公开统计数据' },
  ext_datahub_gold: { displayName: 'DataHub 历史金价', badge: 'DH', icon: '/static/icons/sources/ext_datahub_gold.png', padded: true, category: 'commodity', summary: '长期历史黄金价格基准时间序列' },
  ext_golddata: { badge: 'GD', svgIcon: 'gauge', tone: 'amber', category: 'commodity', summary: '黄金宏观因子与多维比价公开数据' },
  ext_golddata_intel: { badge: '情', svgIcon: 'radar', tone: 'amber', category: 'commodity', summary: '贵金属市场异动与机构观点监测' },
  ext_global_commodity: { badge: '宗', svgIcon: 'layers', tone: 'amber', category: 'commodity', summary: '原油、有色与农产品官方供需平衡表' },
};

function dataSourceDisplayName(source: DataSourceRecord): string {
  return DATA_SOURCE_META[source.id]?.displayName || String(source.name || source.label || source.id || '未知来源');
}

function dataSourceVisualMeta(source: DataSourceRecord): {
  badge: string;
  icon?: string;
  svgIcon?: string;
  padded?: boolean;
  tone: string;
  category: PublicSourceCategory;
  summary: string;
} {
  const known = DATA_SOURCE_META[source.id];
  if (known) {
    return {
      badge: known.badge,
      icon: known.icon,
      svgIcon: known.svgIcon,
      padded: known.padded,
      tone: known.tone || 'slate',
      category: known.category || 'market',
      summary: known.summary,
    };
  }
  const name = dataSourceDisplayName(source);
  const badge = name.replace(/[^A-Za-z0-9\u4e00-\u9fa5]/g, '').slice(0, 2).toUpperCase() || 'DS';
  const auth = dataSourceAuthLabel(source);
  const summary = source.description ? `${source.description}（${auth}）` : `${auth}数据源`;
  return { badge, tone: 'slate', category: 'market', summary };
}

export function dataSourceStatusMeta(source: DataSourceRecord): { label: string; tone: 'live' | 'configured' | 'warning' | 'danger' | 'muted' } {
  const evidence = Array.isArray(source.execution_evidence) ? source.execution_evidence : [];
  if (evidence.some((item) => item?.status === 'success')) return { label: '已验证', tone: 'live' };
  if (source.bucket === 'checking') return { label: '检测中', tone: 'configured' };
  if (source.bucket === 'system_fault') return { label: '连接异常', tone: 'danger' };
  if (source.bucket === 'not_delivered' || source.integration_completed === false) {
    return { label: '计划接入', tone: 'muted' };
  }
  if (!dataSourceNeedsAuth(source)) {
    if (
      source.probe_status === 'unavailable' ||
      source.error_code === 'local_data_bridge_offline'
    ) {
      return { label: '本机离线', tone: 'muted' };
    }
    if (source.execution_mode === 'local_bridge' && source.callable === false) {
      return { label: '未就绪', tone: 'warning' };
    }
    return { label: '可用', tone: 'live' };
  }
  if (source.bucket === 'available') return { label: '已连接', tone: 'live' };
  if (source.configured && source.callable) return { label: '已就绪', tone: 'live' };
  if (source.configured) return { label: '已配置', tone: 'configured' };
  return { label: '未配置', tone: 'muted' };
}

type ZhiqiuAccountDraft = {
  id: string;
  username: string;
  password: string;
  secret_configured: boolean;
};

function parseZhiqiuAccounts(configuration: Record<string, unknown> | null): ZhiqiuAccountDraft[] {
  const raw = Array.isArray(configuration?.accounts) ? configuration.accounts : [];
  const rows: ZhiqiuAccountDraft[] = raw
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item, idx) => ({
      id: String(item.id || `account-${idx + 1}`),
      username: String(item.username || ''),
      password: '',
      secret_configured: Boolean(item.secret_configured),
    }));
  return rows.length
    ? rows
    : [{ id: 'account-1', username: '', password: '', secret_configured: false }];
}

function nextZhiqiuAccountId(rows: ZhiqiuAccountDraft[]): string {
  const used = new Set(rows.map((item) => item.id));
  for (let n = 1; n <= 99; n += 1) {
    const candidate = `account-${n}`;
    if (!used.has(candidate)) return candidate;
  }
  return `account-${Date.now()}`;
}

const EVIDENCE_CAPABILITY_LABELS: Record<string, string> = {
  market_bars: '行情 K 线',
  market_snapshot: '实时行情',
  market_intraday: '分时行情',
  index_data: '指数行情',
  financials: '财务数据',
  fund_data: '基金数据',
  search_news: '财经资讯',
  search_assets: '标的检索',
  trading_calendar: '交易日历',
  market_activity: '资金与两融',
  company_profile: '公司概况',
  risk_metrics: '风险指标',
  bond_data: '债券数据',
  factor_macro: '宏观与因子',
  external_data: '外部数据',
  table_query: '数据表查询',
  search_announcements: '公司公告',
  search_research: '卖方研报',
  search_web: '网页检索',
  database_schema: '库表结构',
  derivatives_data: '衍生品行情',
  industry_alt_data: '产业链与另类数据',
  quant_factor_data: '量化因子',
};

const EVIDENCE_STATUS_META: Record<string, { label: string; tone: string }> = {
  success: { label: '成功', tone: 'is-success' },
  partial: { label: '部分返回', tone: 'is-warning' },
  empty: { label: '空返回', tone: 'is-warning' },
  failed: { label: '失败', tone: 'is-danger' },
};

function formatEvidenceTime(iso?: string): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}`;
}

export function DataSourceInlineEditor({
  source,
  configuration,
  busy,
  onSaveConnectionSilent,
  onRemoveConnection,
  bridgeMode = false,
  bridgeConnected = true,
  onBridgeSave,
  onBridgeProbe,
}: {
  source: DataSourceRecord;
  configuration: Record<string, unknown> | null;
  busy: boolean;
  onSaveConnectionSilent?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onRemoveConnection?: (sourceId: string) => void;
  bridgeMode?: boolean;
  bridgeConnected?: boolean;
  onBridgeSave?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onBridgeProbe?: (sourceId: string, mode: 'probe' | 'verify') => Promise<void> | void;
}) {
  const cfg = configuration || {};
  const isConfigLoading = configuration === null;
  const isZhiqiuSource = source.id === 'zhiqiu_reports' || AUTH_SECONDARY_ALIAS_IDS.has(source.id);
  const isGsDatabaseSource = source.id === 'gsdatabase';
  const [windAdapter, setWindAdapter] = useState(
    configuration ? String(configuration.preferred_adapter || 'auto') : '',
  );
  const [mysqlLabel, setMysqlLabel] = useState(String(cfg.label || '华源金工量化因子库'));
  const [mysqlHost, setMysqlHost] = useState(String(cfg.host || ''));
  const [mysqlPort, setMysqlPort] = useState(String(cfg.port || 3306));
  const [mysqlUser, setMysqlUser] = useState(String(cfg.user || ''));
  const [mysqlPassword, setMysqlPassword] = useState('');
  const [mysqlCharset, setMysqlCharset] = useState(String(cfg.charset || 'gbk'));
  const [mysqlTls, setMysqlTls] = useState(String(cfg.tls_mode || 'required_no_verify'));
  const [secretDraft, setSecretDraft] = useState('');
  const [mysqlDirty, setMysqlDirty] = useState(false);
  const [zhiqiuAccounts, setZhiqiuAccounts] = useState<ZhiqiuAccountDraft[]>(() =>
    parseZhiqiuAccounts(configuration),
  );
  const [zhiqiuDirty, setZhiqiuDirty] = useState(false);
  const firstGsAccount = parseZhiqiuAccounts(configuration)[0];
  const [gsAccountId, setGsAccountId] = useState(firstGsAccount?.id || 'default');
  const [gsUsername, setGsUsername] = useState(firstGsAccount?.username || '');
  const [gsPassword, setGsPassword] = useState('');
  const [gsSecretConfigured, setGsSecretConfigured] = useState(Boolean(firstGsAccount?.secret_configured));
  const [gsDirty, setGsDirty] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [bridgeInlineNotice, setBridgeInlineNotice] = useState('');

  useEffect(() => {
    if (configuration) {
      setWindAdapter(String(configuration.preferred_adapter || 'auto'));
      setMysqlLabel(String(configuration.label || '华源金工量化因子库'));
      setMysqlHost(String(configuration.host || ''));
      setMysqlPort(String(configuration.port || 3306));
      setMysqlUser(String(configuration.user || ''));
      setMysqlCharset(String(configuration.charset || 'gbk'));
      setMysqlTls(String(configuration.tls_mode || 'required_no_verify'));
    } else {
      setWindAdapter('');
    }
    const parsedAccounts = parseZhiqiuAccounts(configuration);
    setZhiqiuAccounts(parsedAccounts);
    setZhiqiuDirty(false);
    const gsFirst = parsedAccounts[0];
    setGsAccountId(gsFirst?.id || 'default');
    setGsUsername(gsFirst?.username || '');
    setGsPassword('');
    setGsSecretConfigured(Boolean(gsFirst?.secret_configured));
    setGsDirty(false);
    setSecretDraft('');
    setMysqlPassword('');
    setMysqlDirty(false);
    setConfirmingRemove(false);
    setBridgeInlineNotice('');
  }, [source.id, configuration]);

  const tokenMeta = DATA_TOKEN_FIELDS[source.id];
  const actions = Array.isArray(source.actions) ? source.actions : [];
  const isVerifyAuthSource = Boolean(tokenMeta?.mcpVerify || source.id === 'ext_ths');
  const canTestConnection = isVerifyAuthSource || actions.includes('probe') || dataSourceNeedsAuth(source);
  const canRemove = Boolean(
    source.configured && (Boolean(tokenMeta) || source.id === 'mysql' || isZhiqiuSource || isGsDatabaseSource),
  );
  const rawFailureCode = String(source.error_code || source.failure_code || source.readiness?.failure_code || '');
  const failureCode = rawFailureCode === 'auto_probe_consent_required' ? '' : rawFailureCode;
  const authCheck = (cfg.authorization_check || null) as { status?: string; message?: string; tool_count?: number } | null;
  const evidence = Array.isArray(source.execution_evidence) ? source.execution_evidence : [];
  const secretConfigured = Boolean(cfg.secret_configured || source.configured);

  const renderFormRows = () => {
    if (source.id === 'wind') {
      return (
        <div className="rwb-sp-row">
          <div className="rwb-sp-row-copy">
            <span className="rwb-sp-row-title">接入偏好</span>
            <span className="rwb-sp-row-desc">
              {bridgeMode
                ? '复用你本机已登录的 Wind 终端会话（需保持「本机连接」在线）。'
                : '复用本机已登录 Wind 会话，选择后自动保存。'}
            </span>
          </div>
          <div className="rwb-sp-row-control">
            {isConfigLoading && !windAdapter ? (
              <span className="rwb-sp-select-skeleton" aria-busy="true">
                读取中…
              </span>
            ) : (
              <SettingsSelect
                id="wind-adapter-select"
                name="preferred_adapter_ui"
                label="接入偏好"
                value={windAdapter || 'auto'}
                options={WIND_ADAPTER_OPTIONS}
                onChange={(nextValue) => {
                  if (bridgeMode && !bridgeConnected) {
                    setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                    return;
                  }
                  setWindAdapter(nextValue);
                  if (bridgeMode && onBridgeSave) {
                    void onBridgeSave('wind', { preferred_adapter: nextValue });
                  } else {
                    void onSaveConnectionSilent?.('wind', { preferred_adapter: nextValue });
                  }
                }}
              />
            )}
          </div>
        </div>
      );
    }

    if (tokenMeta) {
      return (
        <div className="rwb-sp-row">
          <div className="rwb-sp-row-copy">
            <label className="rwb-sp-row-title" htmlFor={`conn-secret-${source.id}`}>
              {tokenMeta.label}
            </label>
            <span className="rwb-sp-row-desc">
              {bridgeMode
                ? secretConfigured
                  ? '已保存在本机私有目录，输入新密钥后点击保存覆盖。'
                  : '仅加密写入你的本机私有目录，服务器零留存。'
                : secretConfigured
                  ? '已保存在系统凭据库，输入新密钥后点击保存覆盖。'
                  : '仅写入本机凭据库，不进入聊天或日志。'}
            </span>
          </div>
          <div className="rwb-sp-row-control">
            <input
              id={`conn-secret-${source.id}`}
              type="password"
              name={tokenMeta.field}
              className="rwb-sp-secret-input"
              autoComplete="off"
              value={secretDraft}
              onChange={(event) => setSecretDraft(event.target.value)}
              placeholder={secretConfigured ? '••••••••（已保存）' : tokenMeta.placeholder || '粘贴密钥…'}
            />
          </div>
        </div>
      );
    }

    if (source.id === 'mysql') {
      return (
        <>
          <input type="hidden" name="charset" value={mysqlCharset} />
          <input type="hidden" name="tls_mode" value={mysqlTls} />
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="mysql-label">连接名称</label>
              <span className="rwb-sp-row-desc">如「华源金工量化因子库」，仅用于本机识别。</span>
            </div>
            <div className="rwb-sp-row-control">
              <input
                id="mysql-label"
                name="label"
                className="rwb-sp-secret-input"
                value={mysqlLabel}
                placeholder="华源金工量化因子库"
                onChange={(event) => {
                  setMysqlLabel(event.target.value);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="mysql-host">主机与端口</label>
              <span className="rwb-sp-row-desc">华源金工或自有只读量化 MySQL 实例地址（强制仅允许 SELECT 权限）。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <input
                id="mysql-host"
                name="host"
                className="rwb-sp-compact-input"
                value={mysqlHost}
                placeholder="例如 47.100.228.38"
                onChange={(event) => {
                  setMysqlHost(event.target.value);
                  setMysqlDirty(true);
                }}
              />
              <input
                name="port"
                type="number"
                className="rwb-sp-compact-input is-port"
                value={mysqlPort}
                placeholder="3306"
                onChange={(event) => {
                  setMysqlPort(event.target.value);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="mysql-user">用户名与密码</label>
              <span className="rwb-sp-row-desc">密码仅存本机系统凭据库，留空保留现有密码。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <input
                id="mysql-user"
                name="user"
                className="rwb-sp-compact-input"
                value={mysqlUser}
                placeholder="只读用户名"
                onChange={(event) => {
                  setMysqlUser(event.target.value);
                  setMysqlDirty(true);
                }}
              />
              <input
                name="password"
                type="password"
                className="rwb-sp-compact-input"
                autoComplete="new-password"
                value={mysqlPassword}
                placeholder={secretConfigured ? '••••••••（已保存，留空保留）' : '密码'}
                onChange={(event) => {
                  setMysqlPassword(event.target.value);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">字符集与 TLS</span>
              <span className="rwb-sp-row-desc">华源金工数仓需选 gbk；传输固定启用 TLS 加密。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <SettingsSelect
                id="mysql-charset-select"
                name="charset_ui"
                label="字符集"
                value={mysqlCharset}
                options={MYSQL_CHARSET_OPTIONS}
                onChange={(val) => {
                  setMysqlCharset(val);
                  setMysqlDirty(true);
                }}
              />
              <SettingsSelect
                id="mysql-tls-select"
                name="tls_mode_ui"
                label="TLS 加密"
                value={mysqlTls}
                options={MYSQL_TLS_OPTIONS}
                onChange={(val) => {
                  setMysqlTls(val);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
        </>
      );
    }

    if (isGsDatabaseSource) {
      return (
        <>
          <input type="hidden" name="accounts.0.id" value={gsAccountId || 'default'} />
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="gsdatabase-user">国盛金工机构账号</label>
              <span className="rwb-sp-row-desc">
                登录 gsdatabase.net:21985 的机构用户名（若使用长期 API Token，用户名填 token）。
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <input
                id="gsdatabase-user"
                name="accounts.0.username"
                className="rwb-sp-secret-input"
                autoComplete="off"
                value={gsUsername}
                placeholder="例如 hajj_xxx"
                onChange={(event) => {
                  setGsUsername(event.target.value);
                  setGsDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="gsdatabase-pass">登录密码 / API Token</label>
              <span className="rwb-sp-row-desc">
                {gsSecretConfigured
                  ? '已保存在本机系统凭据库，留空保留现有凭据；自动换取并缓存 Bearer Token。'
                  : '仅写入本机凭据库，不进入聊天或日志。'}
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <input
                id="gsdatabase-pass"
                name="accounts.0.password"
                type="password"
                className="rwb-sp-secret-input"
                autoComplete="new-password"
                value={gsPassword}
                placeholder={gsSecretConfigured ? '••••••••（已保存，留空保留）' : '输入密码或 API Token…'}
                onChange={(event) => {
                  setGsPassword(event.target.value);
                  setGsDirty(true);
                }}
              />
            </div>
          </div>
        </>
      );
    }

    if (isZhiqiuSource) {
      return (
        <div className="rwb-sp-account-pool" data-zhiqiu-account-pool="">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">
                账号池（{zhiqiuAccounts.length} / 20）
              </span>
              <span className="rwb-sp-row-desc">
                支持多账号自动轮动防封与失败冷却切换；密码仅存本机系统凭据库，已保存账号留空即可保留原密码。
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                data-zhiqiu-add-account=""
                disabled={busy || zhiqiuAccounts.length >= 20}
                onClick={() => {
                  setZhiqiuAccounts((prev) => [
                    ...prev,
                    {
                      id: nextZhiqiuAccountId(prev),
                      username: '',
                      password: '',
                      secret_configured: false,
                    },
                  ]);
                  setZhiqiuDirty(true);
                }}
              >
                + 添加账号
              </button>
            </div>
          </div>
          {isConfigLoading ? (
            <div className="rwb-sp-row">
              <span className="rwb-sp-row-desc">正在读取本机已保存的账号池…</span>
            </div>
          ) : (
            <div className="rwb-sp-account-pool-list">
              {zhiqiuAccounts.map((acct, index) => (
                <div key={acct.id} className="rwb-sp-account-pool-row" data-zhiqiu-account-row={index}>
                  <input type="hidden" name={`accounts.${index}.id`} value={acct.id} />
                  <span className="rwb-sp-account-index" title={acct.secret_configured ? '已保存凭据' : '待保存'}>
                    <span
                      className={`rwb-sp-dot ${acct.secret_configured ? 'is-configured' : 'is-muted'}`}
                      aria-hidden="true"
                    />
                    <span>#{index + 1}</span>
                  </span>
                  <input
                    name={`accounts.${index}.username`}
                    className="rwb-sp-compact-input is-pool-field"
                    autoComplete="off"
                    value={acct.username}
                    placeholder="知丘账号（用户名 / 邮箱）"
                    aria-label={`知丘账号 ${index + 1}`}
                    onChange={(event) => {
                      const val = event.target.value;
                      setZhiqiuAccounts((prev) =>
                        prev.map((row, idx) => (idx === index ? { ...row, username: val } : row)),
                      );
                      setZhiqiuDirty(true);
                    }}
                  />
                  <input
                    type="password"
                    name={`accounts.${index}.password`}
                    className="rwb-sp-compact-input is-pool-field"
                    autoComplete="new-password"
                    value={acct.password}
                    placeholder={acct.secret_configured ? '••••••••（已保存，留空保留）' : '登录密码'}
                    aria-label={`知丘密码 ${index + 1}`}
                    onChange={(event) => {
                      const val = event.target.value;
                      setZhiqiuAccounts((prev) =>
                        prev.map((row, idx) => (idx === index ? { ...row, password: val } : row)),
                      );
                      setZhiqiuDirty(true);
                    }}
                  />
                  <button
                    type="button"
                    className="rwb-sp-account-remove"
                    data-zhiqiu-remove-account={index}
                    aria-label={`移除账号 ${index + 1}`}
                    title="移除该账号"
                    disabled={busy || zhiqiuAccounts.length <= 1}
                    onClick={() => {
                      setZhiqiuAccounts((prev) => prev.filter((_, idx) => idx !== index));
                      setZhiqiuDirty(true);
                    }}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    return null;
  };

  const zhiqiuValid =
    zhiqiuAccounts.length >= 1 &&
    zhiqiuAccounts.every(
      (acct) => acct.username.trim().length > 0 && (acct.secret_configured || acct.password.trim().length > 0),
    );
  const mysqlValid =
    mysqlLabel.trim().length > 0 &&
    mysqlHost.trim().length > 0 &&
    mysqlUser.trim().length > 0 &&
    (secretConfigured || mysqlPassword.trim().length > 0);
  const gsValid =
    gsUsername.trim().length > 0 && (gsSecretConfigured || gsPassword.trim().length > 0);
  const hasExplicitSaveForm =
    Boolean(tokenMeta) || source.id === 'mysql' || isZhiqiuSource || isGsDatabaseSource;
  const canSave = tokenMeta
    ? secretDraft.trim().length > 0
    : source.id === 'mysql'
      ? mysqlDirty && mysqlValid
      : isZhiqiuSource
        ? zhiqiuDirty && zhiqiuValid
        : isGsDatabaseSource
          ? gsDirty && gsValid
          : false;

  const buildBridgePayload = (): Record<string, unknown> | null => {
    if (tokenMeta) {
      const trimmed = secretDraft.trim();
      if (!trimmed) return null;
      return source.id === 'ext_ths'
        ? { api_key: trimmed, refresh_token: trimmed }
        : { [tokenMeta.field]: trimmed };
    }
    if (source.id === 'mysql') {
      const payload: Record<string, unknown> = {
        label: mysqlLabel.trim(),
        host: mysqlHost.trim(),
        port: Number.parseInt(mysqlPort, 10) || 3306,
        user: mysqlUser.trim(),
        charset: mysqlCharset,
        tls_mode: mysqlTls,
      };
      if (mysqlPassword.trim()) payload.password = mysqlPassword.trim();
      return payload;
    }
    if (isGsDatabaseSource) {
      const acc: Record<string, unknown> = {
        id: gsAccountId.trim() || 'default',
        username: gsUsername.trim(),
      };
      if (gsPassword.trim()) acc.password = gsPassword.trim();
      return { accounts: [acc] };
    }
    if (isZhiqiuSource) {
      return {
        accounts: zhiqiuAccounts.map((acct, index) => {
          const item: Record<string, unknown> = {
            id: acct.id.trim() || `account-${index + 1}`,
            username: acct.username.trim(),
          };
          if (acct.password.trim()) item.password = acct.password.trim();
          return item;
        }),
      };
    }
    return null;
  };

  return (
    <div className="rwb-sp-subpanel" id="connection-detail" data-connection-drawer="">
      <h2 id="connection-title" className="rwb-sr-only" tabIndex={-1}>
        {dataSourceDisplayName(source)}
      </h2>

      {bridgeMode ? (
        <div
          className={`rwb-sp-bridge-inline-note${!bridgeConnected ? ' is-warning' : ''}`}
          role={!bridgeConnected ? 'alert' : 'note'}
        >
          {!bridgeConnected
            ? '尚未连接你的电脑：请先点击顶部「连接我的电脑」完成安装（账号仅保存在你本机，不上传服务器）。'
            : '凭据仅加密下发并保存至你的本机私有目录（~/.rwb-bridge/connections/），服务器零留存。'}
        </div>
      ) : null}

      {bridgeInlineNotice ? (
        <div className="rwb-sp-bridge-inline-note is-warning" role="alert">
          {bridgeInlineNotice}
        </div>
      ) : null}

      {failureCode && failureCode !== 'local_data_bridge_offline' ? (
        <div className="rwb-sp-substatus is-danger" data-source-failure={failureCode}>
          <span className="rwb-sp-dot is-danger" aria-hidden="true" />
          <span>上次连接异常（{failureCode}），可点击「测试连接」重试。</span>
        </div>
      ) : null}

      {authCheck?.status === 'verified' || authCheck?.status === 'authenticated' ? (
        <div className="rwb-sp-substatus is-live" data-source-auth-status="verified">
          <span className="rwb-sp-dot is-live" aria-hidden="true" />
          <span>
            {authCheck.message || '连接验证通过'}
            {Number.isInteger(authCheck.tool_count) ? ` · ${authCheck.tool_count} 个工具` : ''}
          </span>
        </div>
      ) : authCheck?.status === 'failed' ? (
        <div className="rwb-sp-substatus is-danger" data-source-auth-status="failed">
          <span className="rwb-sp-dot is-danger" aria-hidden="true" />
          <span>{authCheck.message || '连接验证失败，请检查密钥或网络。'}</span>
        </div>
      ) : null}

      <form
        className="rwb-sp-subform"
        data-connection-config={!bridgeMode && hasExplicitSaveForm ? source.id : undefined}
        autoComplete="off"
        onSubmit={(event) => {
          if (bridgeMode) {
            event.preventDefault();
            if (!bridgeConnected) {
              setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
              return;
            }
            const payload = buildBridgePayload();
            if (payload && onBridgeSave) {
              setBridgeInlineNotice('');
              void onBridgeSave(source.id, payload);
            }
            return;
          }
          if (!hasExplicitSaveForm) event.preventDefault();
        }}
      >
        {renderFormRows()}

        <div className="rwb-sp-subactions">
          {canRemove && confirmingRemove ? (
            <div className="rwb-sp-remove-confirm">
              <span className="rwb-sp-row-desc">移除本机凭据？（历史快照保留）</span>
              <button
                type="button"
                className="rwb-sp-btn is-danger-solid"
                disabled={busy}
                onClick={() => {
                  if (bridgeMode && !bridgeConnected) {
                    setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                    setConfirmingRemove(false);
                    return;
                  }
                  setConfirmingRemove(false);
                  onRemoveConnection?.(source.id);
                }}
              >
                移除
              </button>
              <button
                type="button"
                className="rwb-sp-btn is-icon"
                aria-label="取消"
                data-tooltip="取消"
                disabled={busy}
                onClick={() => setConfirmingRemove(false)}
              >
                <ShellIcon name="close" />
              </button>
            </div>
          ) : (
            <>
              {canRemove ? (
                <div className="rwb-sp-subactions-danger">
                  <button
                    type="button"
                    className="rwb-sp-btn is-icon is-danger"
                    aria-label="移除"
                    data-tooltip="移除"
                    data-connection-remove-trigger={source.id}
                    disabled={busy}
                    onClick={() => {
                      if (bridgeMode && !bridgeConnected) {
                        setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                        return;
                      }
                      setConfirmingRemove(true);
                    }}
                  >
                    <ShellIcon name="trash" />
                  </button>
                </div>
              ) : null}
              <div className="rwb-sp-subactions-left">
                {canTestConnection ? (
                  <button
                    type="button"
                    className="rwb-sp-btn is-icon"
                    aria-label={busy ? '测试中…' : '测试连接'}
                    data-tooltip={busy ? '测试中…' : '测试连接'}
                    data-verify-source-auth={!bridgeMode && isVerifyAuthSource ? source.id : undefined}
                    data-connection-probe={!bridgeMode && !isVerifyAuthSource ? source.id : undefined}
                    disabled={busy}
                    onClick={
                      bridgeMode
                        ? () => {
                            if (!bridgeConnected) {
                              setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                              return;
                            }
                            setBridgeInlineNotice('');
                            void onBridgeProbe?.(source.id, isVerifyAuthSource ? 'verify' : 'probe');
                          }
                        : undefined
                    }
                  >
                    <ShellIcon name={busy ? 'spinner' : 'share'} />
                  </button>
                ) : null}
                {hasExplicitSaveForm ? (
                  <button
                    type="submit"
                    className="rwb-sp-btn is-icon is-primary"
                    aria-label="保存"
                    data-tooltip={bridgeMode && !bridgeConnected ? '请先完成「本机连接」' : '保存'}
                    disabled={busy || !canSave}
                  >
                    <ShellIcon name="save" />
                  </button>
                ) : null}
              </div>
            </>
          )}
        </div>
      </form>

      {evidence.length ? (
        <details className="rwb-sp-subevidence">
          <summary>
            <span>最近取数记录（{evidence.length}）</span>
            <ShellIcon name="chevronDown" className="rwb-sp-subevidence-chevron" />
          </summary>
          <div className="rwb-sp-subevidence-body" data-execution-evidence="">
            <ul>
              {evidence.map((item, idx) => {
                const capKey = String(item.capability || '');
                const capLabel = EVIDENCE_CAPABILITY_LABELS[capKey] || capKey || '数据接口';
                const statusMeta = EVIDENCE_STATUS_META[String(item.status || '')] || {
                  label: item.status || '未知',
                  tone: '',
                };
                const timeText = formatEvidenceTime(item.completed_at);
                return (
                  <li key={`${capKey || idx}`} className="rwb-sp-subevidence-item">
                    <span className="rwb-sp-subevidence-main">
                      <span className="rwb-sp-subevidence-cap">{capLabel}</span>
                      <span className={`rwb-sp-subevidence-status ${statusMeta.tone}`}>
                        {statusMeta.label}
                      </span>
                    </span>
                    {timeText ? (
                      <time className="rwb-sp-subevidence-time" dateTime={item.completed_at}>
                        {timeText}
                      </time>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </div>
        </details>
      ) : null}
    </div>
  );
}

export function DataSourcesSettingsTab({
  connections,
  selectedConnectionId,
  connectionDetailOpen,
  selectedConnectionConfiguration,
  busy,
  onSaveConnectionSilent,
  onRemoveConnection,
  topSlot,
  onRefreshAll,
  onSelectSource,
  bridgeMode = false,
  bridgeConnected = true,
  onBridgeSave,
  onBridgeProbe,
}: {
  connections: NonNullable<SettingsWorkbenchProps['connections']>;
  selectedConnectionId?: string;
  connectionDetailOpen?: boolean;
  selectedConnectionConfiguration?: Record<string, unknown> | null;
  busy: boolean;
  onSaveConnectionSilent?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onRemoveConnection?: (sourceId: string) => void;
  topSlot?: ReactNode;
  onRefreshAll?: () => void;
  onSelectSource?: (sourceId: string) => void;
  bridgeMode?: boolean;
  bridgeConnected?: boolean;
  onBridgeSave?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onBridgeProbe?: (sourceId: string, mode: 'probe' | 'verify') => Promise<void> | void;
}) {
  const [query, setQuery] = useState('');
  const [showPlanned, setShowPlanned] = useState(false);
  const [showPublic, setShowPublic] = useState(false);
  const [publicCategory, setPublicCategory] = useState<'all' | PublicSourceCategory>('all');
  const dsSearchInputRef = useRef<HTMLInputElement | null>(null);

  const rawSources = ((connections?.sources || []) as unknown as DataSourceRecord[]).filter((item) => item.group !== 'local');
  const hasPrimaryZhiqiu = rawSources.some((item) => item.id === 'zhiqiu_reports');
  const allSources = hasPrimaryZhiqiu
    ? rawSources.filter((item) => !AUTH_SECONDARY_ALIAS_IDS.has(item.id))
    : rawSources;
  const q = query.trim().toLocaleLowerCase();
  const matchesQuery = (source: DataSourceRecord) => {
    if (!q) return true;
    const visual = dataSourceVisualMeta(source);
    const hay = [dataSourceDisplayName(source), source.id, dataSourceAuthLabel(source), source.description, visual.summary]
      .filter(Boolean)
      .join(' ')
      .toLocaleLowerCase();
    return hay.includes(q);
  };

  const configured = allSources.filter((s) => dataSourceNeedsAuth(s) && s.configured === true && matchesQuery(s));
  const readyToConfigure = allSources.filter(
    (s) =>
      dataSourceNeedsAuth(s) &&
      !s.configured &&
      !DEPRECATED_HIDDEN_SOURCE_IDS.has(s.id) &&
      s.integration_completed !== false &&
      s.bucket !== 'not_delivered' &&
      matchesQuery(s),
  );
  const plannedAuth = allSources.filter(
    (s) =>
      dataSourceNeedsAuth(s) &&
      !s.configured &&
      !DEPRECATED_HIDDEN_SOURCE_IDS.has(s.id) &&
      (s.integration_completed === false || s.bucket === 'not_delivered') &&
      matchesQuery(s),
  );
  const publicSources = allSources.filter((s) => {
    if (dataSourceNeedsAuth(s)) return false;
    if (s.id === 'ext_registry') return false;
    if (!q) {
      if (PUBLIC_DUPLICATE_OR_META_IDS.has(s.id)) return false;
      if (s.integration_completed === false || s.bucket === 'not_delivered' || (s.error_code === 'blocked_dependency' && s.id !== 'cnstock')) {
        return false;
      }
    }
    return matchesQuery(s);
  });
  const publicCounts: Record<string, number> = { all: publicSources.length };
  for (const cat of PUBLIC_SOURCE_CATEGORIES) {
    if (cat.id !== 'all') {
      publicCounts[cat.id] = publicSources.filter((s) => dataSourceVisualMeta(s).category === cat.id).length;
    }
  }
  const effectivePublicCategory: 'all' | PublicSourceCategory =
    publicCategory !== 'all' && (publicCounts[publicCategory] || 0) === 0 ? 'all' : publicCategory;
  const filteredPublicSources =
    effectivePublicCategory === 'all'
      ? publicSources
      : publicSources.filter((s) => dataSourceVisualMeta(s).category === effectivePublicCategory);

  const renderSourceRow = (source: DataSourceRecord, options?: { planned?: boolean }) => {
    const selected =
      source.id === selectedConnectionId ||
      (source.id === 'zhiqiu_reports' && Boolean(selectedConnectionId && AUTH_SECONDARY_ALIAS_IDS.has(selectedConnectionId)));
    const expanded = Boolean(selected && connectionDetailOpen);
    const status = dataSourceStatusMeta(source);
    const visual = dataSourceVisualMeta(source);
    return (
      <div key={source.id} className={`rwb-sp-ds-item${expanded ? ' is-open' : ''}`}>
        <button
          type="button"
          className={`rwb-sp-row rwb-sp-ds-row${options?.planned ? ' is-subtle' : ''}`}
          data-connection-select={onSelectSource ? undefined : source.id}
          data-bridge-source-select={onSelectSource ? source.id : undefined}
          onClick={onSelectSource ? () => onSelectSource(source.id) : undefined}
          aria-pressed={selected}
          aria-expanded={expanded}
        >
          <div className="rwb-sp-ds-left">
            <span
              className={`rwb-sp-ds-avatar${visual.icon ? ` has-icon${visual.padded ? ' is-padded' : ''}` : ` is-${visual.tone}`}`}
              aria-hidden="true"
            >
              {visual.icon ? (
                <img
                  src={visual.icon}
                  alt=""
                  className={`rwb-sp-ds-avatar-img${visual.padded ? ' is-contain' : ''}`}
                  loading="lazy"
                />
              ) : visual.svgIcon ? (
                <ShellIcon name={visual.svgIcon} className="rwb-sp-ds-svg-icon" />
              ) : (
                visual.badge
              )}
            </span>
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">{dataSourceDisplayName(source)}</span>
              <span className="rwb-sp-row-desc">{visual.summary}</span>
            </div>
          </div>
          <div className="rwb-sp-ds-right">
            <span className={`rwb-sp-status-pill is-${status.tone}`}>
              <span className={`rwb-sp-dot is-${status.tone}`} aria-hidden="true" />
              <span>{status.label}</span>
            </span>
            <ShellIcon
              name="chevronDown"
              className={`rwb-sp-collapsible-chevron${expanded ? ' is-rotated' : ''}`}
            />
          </div>
        </button>
        {expanded ? (
          <DataSourceInlineEditor
            source={source}
            configuration={selectedConnectionConfiguration || null}
            busy={busy}
            onSaveConnectionSilent={onSaveConnectionSilent}
            onRemoveConnection={onRemoveConnection}
            bridgeMode={bridgeMode}
            bridgeConnected={bridgeConnected}
            onBridgeSave={onBridgeSave}
            onBridgeProbe={onBridgeProbe}
          />
        ) : null}
      </div>
    );
  };

  const renderPublicTile = (source: DataSourceRecord) => {
    const selected = source.id === selectedConnectionId;
    const expanded = Boolean(selected && connectionDetailOpen);
    const status = dataSourceStatusMeta(source);
    const visual = dataSourceVisualMeta(source);
    return (
      <div key={source.id} className={`rwb-sp-ds-public-cell${expanded ? ' is-open' : ''}`}>
        <button
          type="button"
          className="rwb-sp-ds-public-tile"
          data-connection-select={onSelectSource ? undefined : source.id}
          data-bridge-source-select={onSelectSource ? source.id : undefined}
          onClick={onSelectSource ? () => onSelectSource(source.id) : undefined}
          aria-pressed={selected}
          aria-expanded={expanded}
          title={`${dataSourceDisplayName(source)} — ${visual.summary}`}
        >
          <span
            className={`rwb-sp-ds-avatar${visual.icon ? ` has-icon${visual.padded ? ' is-padded' : ''}` : ` is-${visual.tone}`}`}
            aria-hidden="true"
          >
            {visual.icon ? (
              <img
                src={visual.icon}
                alt=""
                className={`rwb-sp-ds-avatar-img${visual.padded ? ' is-contain' : ''}`}
                loading="lazy"
              />
            ) : visual.svgIcon ? (
              <ShellIcon name={visual.svgIcon} className="rwb-sp-ds-svg-icon" />
            ) : (
              visual.badge
            )}
          </span>
          <div className="rwb-sp-ds-public-copy">
            <div className="rwb-sp-ds-public-head">
              <span className="rwb-sp-ds-public-name">{dataSourceDisplayName(source)}</span>
              <span className={`rwb-sp-dot is-${status.tone}`} title={status.label} aria-label={status.label} />
            </div>
            <span className="rwb-sp-ds-public-desc">{visual.summary}</span>
          </div>
        </button>
        {expanded ? (
          <DataSourceInlineEditor
            source={source}
            configuration={selectedConnectionConfiguration || null}
            busy={busy}
            onSaveConnectionSilent={onSaveConnectionSilent}
            onRemoveConnection={onRemoveConnection}
            bridgeMode={bridgeMode}
            bridgeConnected={bridgeConnected}
            onBridgeSave={onBridgeSave}
            onBridgeProbe={onBridgeProbe}
          />
        ) : null}
      </div>
    );
  };

  const publicIds = new Set(publicSources.map((s) => s.id));
  const plannedIds = new Set(plannedAuth.map((s) => s.id));

  useEffect(() => {
    if (q) {
      if (publicSources.length > 0) setShowPublic(true);
      if (plannedAuth.length > 0) setShowPlanned(true);
    }
  }, [q, publicSources.length, plannedAuth.length]);

  useEffect(() => {
    if (!connectionDetailOpen || !selectedConnectionId) return;
    if (publicIds.has(selectedConnectionId)) setShowPublic(true);
    if (plannedIds.has(selectedConnectionId)) setShowPlanned(true);
  }, [selectedConnectionId, connectionDetailOpen]);

  const publicExpanded = showPublic;
  const plannedExpanded = showPlanned;

  const totalMatches = configured.length + readyToConfigure.length + publicSources.length + plannedAuth.length;

  return (
    <div className="rwb-settings-stack" data-connection-scope="data" data-selected-connection={selectedConnectionId || ''}>
      {topSlot}
      <div className="rwb-sp-ds-toolbar">
        <div className="rwb-sp-ds-search">
          <ShellIcon name="search" className="rwb-sp-ds-search-icon" />
          <input
            ref={dsSearchInputRef}
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索数据源名称、接口或类型…"
            aria-label="搜索数据源"
          />
          {q !== '' ? (
            <button
              type="button"
              className="rwb-sp-ds-search-clear"
              aria-label="清空数据源搜索"
              onClick={() => {
                setQuery('');
                dsSearchInputRef.current?.focus();
              }}
            >
              ×
            </button>
          ) : null}
        </div>
        <RefreshButton
          size="sm"
          label="重新检测全部"
          loadingLabel="检测中…"
          loading={Boolean(busy)}
          disabled={busy}
          data-refresh={onRefreshAll ? undefined : ''}
          onClick={onRefreshAll}
        />
      </div>

      {q !== '' && totalMatches === 0 ? (
        <div className="rwb-sp-ds-empty" data-ds-empty-state="" role="status">
          <p className="rwb-sp-ds-empty-title">未找到匹配「{q}」的数据源</p>
          <p className="rwb-sp-ds-empty-desc">可更换关键词或清空搜索条件查看全部数据源。</p>
          <button
            type="button"
            className="rwb-sp-btn"
            onClick={() => {
              setQuery('');
              dsSearchInputRef.current?.focus();
            }}
          >
            清空搜索
          </button>
        </div>
      ) : (
        <>
          {!q || configured.length > 0 ? (
            <div className="rwb-sp-group">
              <div className="rwb-sp-group-header">
                <div className="rwb-sp-title-with-count">
                  <h2 className="rwb-sp-group-title">已配置</h2>
                  <span className="rwb-sp-group-count">{configured.length}</span>
                </div>
              </div>
              <div className="rwb-sp-card">
                {configured.length ? (
                  configured.map((source) => renderSourceRow(source))
                ) : (
                  <div className="rwb-sp-row">
                    <span className="rwb-sp-row-desc">暂无已配置的凭据数据源，可从下方选择添加。</span>
                  </div>
                )}
              </div>
            </div>
          ) : null}

          {readyToConfigure.length || plannedAuth.length ? (
            <div className="rwb-sp-group">
              <div className="rwb-sp-group-header">
                <div className="rwb-sp-title-with-count">
                  <h2 className="rwb-sp-group-title">可配置的数据源</h2>
                  <span className="rwb-sp-group-count">
                    {readyToConfigure.length + (plannedExpanded ? plannedAuth.length : 0)}
                  </span>
                </div>
                {plannedAuth.length > 0 ? (
                  <button
                    type="button"
                    className="rwb-sp-ds-group-toggle"
                    data-toggle-planned-sources=""
                    aria-expanded={plannedExpanded}
                    onClick={() => setShowPlanned((prev) => !prev)}
                  >
                    <span>
                      {plannedExpanded
                        ? '收起规划中数据源'
                        : `查看规划中数据源 (${plannedAuth.length})`}
                    </span>
                    <ShellIcon
                      name="chevronDown"
                      className={`rwb-sp-collapsible-chevron${plannedExpanded ? ' is-rotated' : ''}`}
                    />
                  </button>
                ) : null}
              </div>
              {readyToConfigure.length || (plannedExpanded && plannedAuth.length) ? (
                <div className="rwb-sp-card">
                  {readyToConfigure.map((source) => renderSourceRow(source))}
                  {plannedExpanded && plannedAuth.length
                    ? plannedAuth.map((source) => renderSourceRow(source, { planned: true }))
                    : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {publicSources.length ? (
            <div className="rwb-sp-group">
              <div className="rwb-sp-group-header">
                <div className="rwb-sp-title-with-count">
                  <h2 className="rwb-sp-group-title">内置公开来源</h2>
                  <span className="rwb-sp-group-count">{publicSources.length}</span>
                </div>
              </div>
              <div className="rwb-sp-card">
                <div className="rwb-sp-ds-filter-bar" role="tablist" aria-label="公开数据源分类">
                  {PUBLIC_SOURCE_CATEGORIES.map((cat) => {
                    const count = publicCounts[cat.id] || 0;
                    if (cat.id !== 'all' && count === 0) return null;
                    const active = effectivePublicCategory === cat.id;
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        className={`rwb-sp-ds-filter-pill${active ? ' is-active' : ''}`}
                        onClick={() => setPublicCategory(cat.id)}
                      >
                        <span>{cat.label}</span>
                        <span className="rwb-sp-ds-filter-count">{count}</span>
                      </button>
                    );
                  })}
                </div>
                <div className="rwb-sp-ds-public-grid-scroll">
                  <div className="rwb-sp-ds-public-grid">{filteredPublicSources.map(renderPublicTile)}</div>
                </div>
              </div>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}

export function UnifiedBridgeDataSourcesView({
  mcpEnabled,
}: {
  mcpEnabled: boolean;
}) {
  const [catalog, setCatalog] = useState<
    (NonNullable<SettingsWorkbenchProps['connections']> & {
      bridge?: BridgeStatusData | null;
      active_client_id?: string | null;
      upgrade_required?: boolean;
    }) | null
  >(null);
  const [loading, setLoading] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [selectedSourceId, setSelectedSourceId] = useState('');
  const [detailOpen, setDetailOpen] = useState(false);
  const [selectedConfig, setSelectedConfig] = useState<Record<string, unknown> | null>(null);
  const [selectedTarget, setSelectedTarget] = useState<string>('__auto__');
  const [setupOpen, setSetupOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const reqGenRef = useRef(0);
  const configAbortRef = useRef<AbortController | null>(null);
  const configGenRef = useRef(0);

  const notify = (msg: string, tone: 'success' | 'info' | 'warning' | 'error' = 'info') => {
    const fn =
      typeof window !== 'undefined'
        ? (window as unknown as { __rwbToast?: (m: string, t?: string) => void }).__rwbToast
        : undefined;
    if (typeof fn === 'function') fn(msg, tone);
  };

  const loadSources = useCallback(async (targetOverride?: string) => {
    if (typeof fetch !== 'function') return;
    abortRef.current?.abort();
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    abortRef.current = ctrl;
    const gen = ++reqGenRef.current;
    setLoading(true);
    setErrorMessage('');
    const effectiveTarget = targetOverride ?? selectedTarget;
    const qs =
      effectiveTarget && effectiveTarget !== '__auto__' && effectiveTarget !== '__all__'
        ? `?client_id=${encodeURIComponent(effectiveTarget)}`
        : '';
    try {
      const res = await fetch(withBase(`/api/server/data-bridge/sources${qs}`), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(ctrl ? { signal: ctrl.signal } : {}),
      });
      if (gen !== reqGenRef.current || ctrl?.signal.aborted) return;
      if (!res.ok) {
        setErrorMessage('读取数据源目录失败，请稍后重试。');
        return;
      }
      const data = (await res.json()) as NonNullable<typeof catalog>;
      if (gen !== reqGenRef.current || ctrl?.signal.aborted) return;
      setCatalog(data);
    } catch (err) {
      if (gen !== reqGenRef.current || ctrl?.signal.aborted || (err instanceof Error && err.name === 'AbortError')) {
        return;
      }
      setErrorMessage('读取数据源目录失败，请检查网络连接。');
    } finally {
      if (gen === reqGenRef.current) setLoading(false);
    }
  }, [selectedTarget]);

  useEffect(() => {
    void loadSources();
    return () => {
      abortRef.current?.abort();
      reqGenRef.current += 1;
    };
  }, [loadSources]);

  const bridge = catalog?.bridge || null;
  const devices = resolveBridgeDevices(bridge);
  const bridgeConnected = Boolean(bridge?.connected) && devices.length > 0;
  const selectedDeviceStillOnline =
    selectedTarget === '__auto__' ||
    selectedTarget === '__all__' ||
    devices.some((device) => device.client_id === selectedTarget);
  const effectiveSelectedTarget = selectedDeviceStillOnline ? selectedTarget : '__auto__';
  const targetClientId =
    effectiveSelectedTarget !== '__auto__' && effectiveSelectedTarget !== '__all__'
      ? effectiveSelectedTarget
      : devices[0]?.client_id || null;
  const broadcastAll = effectiveSelectedTarget === '__all__' && devices.length > 1;

  useEffect(() => {
    if (!selectedDeviceStillOnline) {
      setSelectedTarget('__auto__');
    }
  }, [selectedDeviceStillOnline]);

  const loadSourceConfig = useCallback(
    async (sourceId: string) => {
      if (!sourceId || typeof fetch !== 'function') return;
      configAbortRef.current?.abort();
      const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
      configAbortRef.current = ctrl;
      const gen = ++configGenRef.current;
      setSelectedConfig(null);
      const qs = targetClientId ? `?client_id=${encodeURIComponent(targetClientId)}` : '';
      try {
        const res = await fetch(
          withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/configuration${qs}`),
          {
            credentials: 'same-origin',
            cache: 'no-store',
            ...(ctrl ? { signal: ctrl.signal } : {}),
          },
        );
        if (gen !== configGenRef.current || ctrl?.signal.aborted) return;
        if (res.ok) {
          const data = (await res.json()) as Record<string, unknown>;
          if (gen !== configGenRef.current || ctrl?.signal.aborted) return;
          setSelectedConfig(data);
        } else {
          setSelectedConfig({});
        }
      } catch (err) {
        if (gen !== configGenRef.current || ctrl?.signal.aborted || (err instanceof Error && err.name === 'AbortError')) {
          return;
        }
        setSelectedConfig({});
      }
    },
    [targetClientId],
  );

  useEffect(() => {
    if (detailOpen && selectedSourceId) {
      void loadSourceConfig(selectedSourceId);
    }
    return () => {
      configAbortRef.current?.abort();
      configGenRef.current += 1;
    };
  }, [detailOpen, selectedSourceId, loadSourceConfig]);

  const handleSelectSource = (sourceId: string) => {
    if (selectedSourceId === sourceId && detailOpen) {
      setDetailOpen(false);
      return;
    }
    setSelectedSourceId(sourceId);
    setDetailOpen(true);
  };

  const handleBridgeSave = async (sourceId: string, payload: Record<string, unknown>) => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
      setSetupOpen(true);
      return;
    }
    setMutating(true);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/configuration`),
        {
          method: 'PUT',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            client_id: broadcastAll ? null : targetClientId,
            broadcast: broadcastAll,
            payload,
          }),
        },
      );
      const body = (await res.json().catch(() => ({}))) as {
        configuration?: Record<string, unknown>;
        synced_devices?: Array<{ device_name?: string }>;
        failed_devices?: Array<{ device_name?: string; client_id?: string; error?: string }>;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const code = body.error?.code || '';
        const text =
          code === 'local_data_bridge_offline' || code === 'bridge_device_offline'
            ? '请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。'
            : code === 'bridge_upgrade_required'
              ? '当前电脑客户端版本较旧，请点击顶部「管理本机」升级至最新版。'
              : body.error?.message || '本机保存配置失败，请重试。';
        notify(text, 'error');
        return;
      }
      if (body.configuration) setSelectedConfig(body.configuration);
      const syncedCount = body.synced_devices?.length || 1;
      const failedCount = body.failed_devices?.length || 0;
      if (failedCount > 0) {
        notify(
          `已同步保存到 ${syncedCount} 台设备，另有 ${failedCount} 台同步失败（请检查客户端是否在线或需升级至 v2.5.0）。`,
          'warning',
        );
      } else {
        notify(
          syncedCount > 1 ? `已同步保存到 ${syncedCount} 台在线设备本机。` : '已加密保存到你的本机配置。',
          'success',
        );
      }
      await loadSources();
    } catch {
      notify('保存失败，请检查网络连接。', 'error');
    } finally {
      setMutating(false);
    }
  };

  const handleBridgeRemove = async (sourceId: string) => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
      setSetupOpen(true);
      return;
    }
    setMutating(true);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/configuration`),
        {
          method: 'DELETE',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            client_id: broadcastAll ? null : targetClientId,
            broadcast: broadcastAll,
          }),
        },
      );
      const body = (await res.json().catch(() => ({}))) as {
        synced_devices?: Array<{ device_name?: string }>;
        failed_devices?: Array<{ device_name?: string; client_id?: string; error?: string }>;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        notify(body.error?.message || '清除本机配置失败，请确认本机连接在线。', 'error');
        return;
      }
      setSelectedConfig({ source_id: sourceId, configured: false, secret_configured: false });
      const syncedCount = body.synced_devices?.length || 1;
      const failedCount = body.failed_devices?.length || 0;
      if (failedCount > 0) {
        notify(
          `已清除 ${syncedCount} 台设备的本机凭据，另有 ${failedCount} 台清除失败。`,
          'warning',
        );
      } else {
        notify(
          syncedCount > 1 ? `已清除 ${syncedCount} 台在线设备的该数据源凭据。` : '已清除本机保存的该数据源凭据。',
          'success',
        );
      }
      await loadSources();
    } catch {
      notify('清除本机配置失败，请检查网络。', 'error');
    } finally {
      setMutating(false);
    }
  };

  const handleBridgeProbe = async (sourceId: string, mode: 'probe' | 'verify') => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
      setSetupOpen(true);
      return;
    }
    setMutating(true);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/probe`),
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ client_id: targetClientId, mode }),
        },
      );
      const body = (await res.json().catch(() => ({}))) as {
        status?: string;
        message?: string;
        authorization_check?: Record<string, unknown>;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const code = body.error?.code || '';
        notify(
          code === 'bridge_upgrade_required'
            ? '当前电脑客户端版本较旧，请点击顶部「管理本机」升级后重试。'
            : body.error?.message || '本机连接测试失败。',
          'error',
        );
        return;
      }
      if (body.authorization_check) {
        setSelectedConfig((prev) => ({ ...(prev || {}), authorization_check: body.authorization_check }));
      }
      notify(body.message || (body.status === 'ok' ? '本机连接测试通过。' : '本机测试未通过，请检查配置。'), body.status === 'ok' ? 'success' : 'warning');
      await loadSources();
    } catch {
      notify('本机测试失败，请检查网络。', 'error');
    } finally {
      setMutating(false);
    }
  };

  const handleRefreshAll = () => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
    }
    void loadSources();
  };

  if (!catalog && loading) {
    return <StateView variant="loading" layout="cards" title="正在读取数据源目录…" />;
  }
  if (!catalog && errorMessage) {
    return (
      <StateView
        variant="error"
        title="无法加载数据源目录"
        action={
          <Button variant="primary" size="sm" onClick={() => void loadSources()}>
            重试
          </Button>
        }
      >
        {errorMessage}
      </StateView>
    );
  }
  if (!catalog?.sources) {
    return <StateView variant="loading" layout="cards" title="正在读取数据源目录…" />;
  }

  return (
    <DataSourcesSettingsTab
      connections={catalog}
      selectedConnectionId={selectedSourceId}
      connectionDetailOpen={detailOpen}
      selectedConnectionConfiguration={selectedConfig}
      busy={loading || mutating}
      onRemoveConnection={(id) => void handleBridgeRemove(id)}
      onSelectSource={handleSelectSource}
      onRefreshAll={handleRefreshAll}
      bridgeMode
      bridgeConnected={bridgeConnected}
      onBridgeSave={handleBridgeSave}
      onBridgeProbe={handleBridgeProbe}
      topSlot={
        <LocalBridgeStatusBar
          required
          mcpEnabled={mcpEnabled}
          bridge={bridge}
          loading={loading}
          selectedTarget={effectiveSelectedTarget}
          onSelectTarget={setSelectedTarget}
          onRefresh={() => void loadSources()}
          setupOpen={setupOpen}
          onSetupOpenChange={setSetupOpen}
        />
      }
    />
  );
}

