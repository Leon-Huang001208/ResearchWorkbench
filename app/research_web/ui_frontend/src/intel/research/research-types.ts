export type ResearchRailTab =
  | 'all'
  | 'watchlist'
  | 'report'
  | 'announcement'
  | 'transcript'
  | 'charts'
  | 'wechat'
  | 'quant'
  | 'overseas'
  | 'local';

export type ResearchReportSubFilter = 'all' | 'report' | 'brief';

export interface ResearchDocItem {
  id: string;
  doc_type: string;
  tab_key: 'report' | 'announcement' | 'transcript' | 'brief' | 'wechat' | 'quant' | 'overseas' | 'local';
  sub_type?: string;
  source_channel?: string;
  source_label?: string;
  attach_obj_id?: string | null;
  title: string;
  source: string;
  broker?: string;
  industry?: string;
  stock_code: string;
  stock_name: string;
  published_at: string | null;
  pages: number | null;
  has_pdf?: boolean;
  is_deep: boolean;
  is_holding?: boolean;
  is_watchlist: boolean;
  tags?: string[];
  status_label: string;
  summary: string;
  body_preview?: string;
  url: string | null;
  detail_kind: string;
  detail_id: string;
}

export interface ResearchDocAttachment {
  attach_obj_id?: string | null;
  filename?: string;
  url?: string | null;
  download_url?: string | null;
  pages?: number | null;
  size_bytes?: number | null;
}

export interface ResearchDocDetail {
  status: string;
  title?: string;
  author?: string;
  published_at?: string | null;
  body: string;
  sections: Array<{ title: string; text: string }>;
  attachments?: ResearchDocAttachment[];
  attach_obj_id?: string | null;
  analysts?: string[];
  pdf_url?: string | null;
  url?: string | null;
  note?: string;
}

export interface ResearchDocsCounts {
  all: number;
  holding?: number;
  watchlist: number;
  portfolio?: number;
  report: number;
  announcement: number;
  transcript: number;
  brief?: number;
  wechat?: number;
  quant?: number;
  overseas?: number;
  local: number;
}

export interface ResearchDocsPayload {
  items: ResearchDocItem[];
  featured: ResearchDocItem[];
  counts: ResearchDocsCounts;
  channel_counts?: Record<string, number>;
  query_text?: string;
  active_source?: string;
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  knowledge_status: { configured: boolean; enabled: boolean };
  holding_assets?: Array<{ asset: string; name: string }>;
  watchlist_assets: Array<{ asset: string; name: string }>;
  retrieved_at?: string;
}

export interface ParsedQaItem {
  badge: string;
  question: string;
  answer: string;
}

export interface ResearchChartItem {
  chart_id: string;
  pic_id: string;
  source_doc_id: string | null;
  title: string;
  org: string;
  authors: string[];
  doc_category: string;
  published_at: string;
  preview_url: string;
  excel_download_url: string;
  source_channel?: string;
  source_label?: string;
}

export interface ResearchChartsPayload {
  items: ResearchChartItem[];
  total: number;
  query: string;
  status: string;
  note?: string;
  retrieved_at?: string;
}

export interface ResearchDocRailItem {
  key: ResearchRailTab;
  label: string;
  count: number | null;
  isHoldingAccent?: boolean;
}

export interface ResearchDocRailGroup {
  group: string;
  items: ResearchDocRailItem[];
}

export interface ResearchQuickPortfolioAsset {
  asset: string;
  name: string;
  isHolding: boolean;
}

export interface ResearchDocqaTurn {
  question: string;
  answer: string;
}

export interface ResearchExcelFeedback {
  picId: string;
  tone: 'info' | 'danger';
  text: string;
}

export const EMPTY_RESEARCH_COUNTS: ResearchDocsCounts = {
  all: 0,
  holding: 0,
  watchlist: 0,
  portfolio: 0,
  report: 0,
  announcement: 0,
  transcript: 0,
  brief: 0,
  wechat: 0,
  local: 0,
};

export const RESEARCH_DATE_RANGE_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: '7d', label: '7天' },
  { value: '30d', label: '30天' },
] as const;

export const RESEARCH_CHANNEL_LABELS: Record<string, string> = {
  all: '全部来源',
  zhiqiu: '知丘',
  gangtise: '岗底斯',
  gjresearch: '国金',
  eastmoney: '东财',
  golddata: 'GoldData',
  public: '海外公开',
  huayuan_quant: '金工论文',
  guosheng_quant: '高频因子',
  sec_edgar: 'SEC EDGAR',
  fed_ecb: '美联储/欧央行',
  local: '本地',
};

export const RESEARCH_QUANT_SORT_OPTIONS = [
  { value: 'date', label: '按日期' },
  { value: 'citations', label: '引用数' },
] as const;

export const RESEARCH_REPORT_SUBFILTERS: Array<{
  key: ResearchReportSubFilter;
  label: string;
}> = [
  { key: 'all', label: '全部研报' },
  { key: 'report', label: '深度与点评' },
  { key: 'brief', label: '晨会' },
];

export const RESEARCH_RAIL_TAB_KEYS = new Set<string>([
  'all',
  'watchlist',
  'report',
  'transcript',
  'announcement',
  'charts',
  'wechat',
  'quant',
  'overseas',
  'local',
]);

export const RESEARCH_QUANT_PRESETS = ['因子', '深度学习', '高频', '组合', '择时', '机器学习'];

export const RESEARCH_OVERSEAS_TICKERS = [
  { asset: 'NVDA.US', label: 'NVDA' },
  { asset: 'AAPL.US', label: 'AAPL' },
  { asset: 'MSFT.US', label: 'MSFT' },
  { asset: 'TSLA.US', label: 'TSLA' },
  { asset: 'META.US', label: 'META' },
  { asset: 'BRK.US', label: 'BRK' },
] as const;

export const RESEARCH_DOCQA_PRESETS = [
  '用3点总结核心观点与增量变化',
  '报告中的核心盈利预测、估值与目标价是什么？',
  '有哪些主要风险提示与潜在证伪条件？',
] as const;

export const RESEARCH_CHART_PRESETS = ['AI算力', '光模块', '半导体', '储能', '白酒', '宏观利率'];

export function formatDocDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso.slice(0, 10) || '—';
  const d = new Date(parsed);
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${d.getFullYear()}-${mm}-${dd} ${hh}:${mi}`;
}

export function formatCompactDocDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso.slice(0, 10) || '—';
  const d = new Date(parsed);
  const now = new Date();
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  if (
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  ) {
    return `${hh}:${mi}`;
  }
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  if (d.getFullYear() === now.getFullYear()) {
    return `${mm}-${dd} ${hh}:${mi}`;
  }
  return `${d.getFullYear()}-${mm}-${dd}`;
}

export function formatSyncClock(ts: number | null): string {
  if (!ts) return '';
  const d = new Date(ts);
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${mi}`;
}

export function parseResearchQaContent(
  rawText: string,
): { preface: string; items: ParsedQaItem[] } | null {
  const text = String(rawText || '').trim();
  if (!text) return null;
  const qHeaderRe =
    /(?:^|[\s\n])(?:\*\*|__)?((?:问题|问|Q)\s*(\d{1,3}))\s*[：:.．]\s*/g;
  const matches: Array<{ index: number; end: number; num: string }> = [];
  let m: RegExpExecArray | null = null;
  while ((m = qHeaderRe.exec(text)) !== null) {
    matches.push({
      index: m.index,
      end: m.index + m[0].length,
      num: m[2],
    });
  }
  if (!matches.length) return null;
  const hasExplicitAnswer = /(?:\*\*|__)?(?:回答|答|A\d*)\s*[：:]/.test(text);
  if (matches.length < 2 && !hasExplicitAnswer) return null;

  const cleanMdEdge = (s: string) =>
    s
      .trim()
      .replace(/^(?:\*\*|__)+/, '')
      .replace(/(?:\*\*|__)+$/, '')
      .trim();

  const preface = text.slice(0, matches[0].index).trim();
  const items: ParsedQaItem[] = [];
  for (let i = 0; i < matches.length; i += 1) {
    const start = matches[i].end;
    const end = i + 1 < matches.length ? matches[i + 1].index : text.length;
    const chunk = text.slice(start, end).trim();
    if (!chunk) continue;
    const ansMatch = chunk.match(
      /(?:(?:\*\*|__)\s*)?(?:^|\s+)(?:\*\*|__)?(?:回答|答|A\d*)(?:\*\*|__)?\s*[：:]\s*(?:\*\*|__)?\s*/,
    );
    let question = chunk;
    let answer = '';
    if (ansMatch && typeof ansMatch.index === 'number') {
      question = chunk.slice(0, ansMatch.index);
      answer = chunk.slice(ansMatch.index + ansMatch[0].length).trim();
    }
    items.push({
      badge: `Q${matches[i].num}`,
      question: cleanMdEdge(question) || `问题 ${matches[i].num}`,
      answer: answer.replace(/^(?:\*\*|__)\s*/, '').trim(),
    });
  }
  if (!items.length) return null;
  return { preface, items };
}

export function parseResearchHashParams(rawHash: string): {
  q: string;
  asset: string;
  tab: string;
} {
  const hash = String(rawHash || '');
  const qIdx = hash.indexOf('?');
  if (qIdx < 0) return { q: '', asset: '', tab: '' };
  const routePath = hash.slice(0, qIdx).toLowerCase();
  if (!routePath.includes('/intel/search')) return { q: '', asset: '', tab: '' };
  const params = new URLSearchParams(hash.slice(qIdx + 1));
  return {
    q: (params.get('q') || '').trim(),
    asset: (params.get('asset') || '').trim().toUpperCase(),
    tab: (params.get('tab') || '').trim().toLowerCase(),
  };
}

export function isTickerLike(raw: string): boolean {
  const s = raw.trim().toUpperCase();
  return /^(\d{6}(\.(SH|SZ|BJ))?|[A-Z]{1,6}\.US)$/.test(s);
}

export function buildResearchChartHarnessPrompt(chart: ResearchChartItem): string {
  const meta = [
    chart.org,
    chart.doc_category,
    chart.authors?.length ? `作者：${chart.authors.join('、')}` : '',
    formatDocDate(chart.published_at),
  ]
    .filter(Boolean)
    .join(' · ');
  return `【研报图表深度解读】\n图表标题：${chart.title}\n来源信息：${meta}\n图表编号：${chart.pic_id}${chart.source_doc_id ? `（所属研报 ID：${chart.source_doc_id}）` : ''}\n\n请结合相关行业与最新数据：\n1. 解读该图表反映的核心行业趋势或定量拐点\n2. 核验关键口径与同类数据是否一致\n3. 给出对应的投资逻辑推演与重点跟踪指标`;
}

export function buildResearchDocHarnessPrompt(
  doc: ResearchDocItem,
  detail: ResearchDocDetail | null,
): string {
  const excerpt = (
    detail?.body ||
    detail?.sections?.map((s) => `${s.title}：${s.text}`).join('\n') ||
    doc.body_preview ||
    doc.summary
  ).slice(0, 2600);
  const attachId = detail?.attach_obj_id || doc.attach_obj_id || '';
  const refUrl = detail?.url || doc.url || '';
  const header = [
    `请基于以下【${doc.doc_type}】进行买方深度解读：`,
    `标题：${doc.title}`,
    `来源：${doc.broker || doc.source}${doc.stock_code ? ` · 标的：${doc.stock_name || ''} ${doc.stock_code}` : ''}${doc.is_holding ? '（当前持仓股）' : ''}`,
    detail?.analysts?.length
      ? `分析师：${detail.analysts.join('、')}`
      : detail?.author
        ? `作者：${detail.author}`
        : '',
    doc.published_at ? `发布时间：${formatDocDate(doc.published_at)}` : '',
    `文档引用：doc_id=${doc.id} · kind=${doc.detail_kind} · detail_id=${doc.detail_id}${attachId ? ` · attach_id=${attachId}` : ''}`,
    attachId
      ? `知丘原版 PDF 附件编号（attach_obj_id）：${attachId}（可用 read_research_report(source='zhiqiu', view='docqa'/'pdf', report_id='${attachId}') 读取全文）`
      : '',
    refUrl ? `原文链接：${refUrl}` : '',
    excerpt ? `\n文档摘录/正文：\n${excerpt}` : '',
  ]
    .filter(Boolean)
    .join('\n');
  return `${header}\n\n请按买方研究框架输出：\n1. 核心增量事实与关键数据口径（3~5 条）\n2. 预期差、多空分歧点及对相关标的/产业链的实质影响\n3. 关键跟踪指标、验证时间窗口与潜在证伪条件`;
}

export function buildBatchCompareHarnessPrompt(docs: ResearchDocItem[]): string {
  const lines = docs.map((d, i) => {
    const meta = [
      d.broker || d.source,
      d.stock_code ? `${d.stock_name ? `${d.stock_name} ` : ''}${d.stock_code}` : '',
      d.is_holding ? '当前持仓' : '',
      formatDocDate(d.published_at),
    ]
      .filter(Boolean)
      .join(' · ');
    const refParts = [
      `doc_id=${d.id}`,
      `kind=${d.detail_kind}`,
      `detail_id=${d.detail_id}`,
      d.attach_obj_id ? `attach_id=${d.attach_obj_id}` : '',
      d.url ? `url=${d.url}` : '',
    ]
      .filter(Boolean)
      .join(' | ');
    return `${i + 1}. [${d.doc_type}] ${d.title}（${meta}）\n   引用标识：${refParts}\n   核心摘要：${d.summary || '（待读取正文）'}`;
  });
  return `请对以下 ${docs.length} 篇研究文档进行交叉对比与联合深研：\n\n${lines.join('\n\n')}\n\n请按买方研究框架输出：\n1. 核心共识点（多份文档一致印证的事实或趋势）\n2. 关键分歧点与口径差异（各文档在假设、增速、节奏或风险判断上的不同）\n3. 综合投资启示与最值得优先核验的 2~3 个关键变量`;
}

export function mergeStableResearchCounts(
  prev: ResearchDocsCounts,
  incoming: ResearchDocsCounts,
  targetTab: string,
): ResearchDocsCounts {
  const next: ResearchDocsCounts = { ...prev };
  if (targetTab === 'wechat' && typeof incoming.wechat === 'number') {
    next.wechat = incoming.wechat;
  } else if (targetTab === 'transcript' && typeof incoming.transcript === 'number') {
    next.transcript = incoming.transcript;
  } else if (targetTab === 'watchlist') {
    if (typeof incoming.portfolio === 'number') {
      next.portfolio = incoming.portfolio;
    }
    if (typeof incoming.watchlist === 'number') {
      next.watchlist = incoming.watchlist;
    }
    if (typeof incoming.holding === 'number') {
      next.holding = incoming.holding;
    }
  }
  const mergeKeys: Array<keyof ResearchDocsCounts> = [
    'all',
    'holding',
    'watchlist',
    'portfolio',
    'report',
    'announcement',
    'transcript',
    'brief',
    'wechat',
    'quant',
    'overseas',
    'local',
  ];
  for (const key of mergeKeys) {
    const val = incoming[key];
    const existing = prev[key];
    if (typeof val === 'number' && val > 0 && !(existing && existing > 0)) {
      next[key] = val;
    }
  }
  return next;
}

export function filterResearchDocs(params: {
  allItems: ResearchDocItem[];
  activeTab: ResearchRailTab;
  reportSubFilter: ResearchReportSubFilter;
  sourceChannel: string;
  quantChannel: string;
  overseasChannel: string;
  deepOnly: boolean;
  dateRange: 'all' | '7d' | '30d';
  keyword: string;
  serverQuery: string;
  quantQuery: string;
  overseasQuery: string;
}): ResearchDocItem[] {
  const {
    allItems,
    activeTab,
    reportSubFilter,
    sourceChannel,
    quantChannel,
    overseasChannel,
    deepOnly,
    dateRange,
    keyword,
    serverQuery,
    quantQuery,
    overseasQuery,
  } = params;

  if (activeTab === 'quant') {
    const kw =
      quantQuery && keyword.trim().toLowerCase() === quantQuery.trim().toLowerCase()
        ? ''
        : keyword.trim().toLowerCase();
    return allItems.filter((doc) => {
      if (quantChannel !== 'all' && (doc.source_channel || '') !== quantChannel) return false;
      if (kw) {
        const hay = `${doc.title} ${doc.source} ${doc.source_label || ''} ${doc.summary} ${doc.doc_type}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }
  if (activeTab === 'overseas') {
    const kw =
      overseasQuery && keyword.trim().toLowerCase() === overseasQuery.trim().toLowerCase()
        ? ''
        : keyword.trim().toLowerCase();
    return allItems.filter((doc) => {
      if (overseasChannel !== 'all' && (doc.source_channel || '') !== overseasChannel) return false;
      if (kw) {
        const hay = `${doc.title} ${doc.source} ${doc.source_label || ''} ${doc.stock_code} ${doc.stock_name} ${doc.summary} ${doc.doc_type}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }
  // When serverQuery matches keyword, backend already performed full-library semantic/keyword search
  const kw =
    serverQuery && keyword.trim().toLowerCase() === serverQuery.trim().toLowerCase()
      ? ''
      : keyword.trim().toLowerCase();
  const nowMs = Date.now();
  const cutoffMs =
    dateRange === '7d'
      ? nowMs - 7 * 86400 * 1000
      : dateRange === '30d'
        ? nowMs - 30 * 86400 * 1000
        : 0;
  const filtered = allItems.filter((doc) => {
    if (sourceChannel !== 'all' && (doc.source_channel || '') !== sourceChannel) return false;
    if (activeTab === 'watchlist') {
      if (!doc.is_holding && !doc.is_watchlist) return false;
    } else if (activeTab === 'report') {
      if (doc.tab_key !== 'report' && doc.tab_key !== 'brief') return false;
      if (reportSubFilter === 'report' && doc.tab_key !== 'report') return false;
      if (reportSubFilter === 'brief' && doc.tab_key !== 'brief') return false;
    } else if (activeTab !== 'all' && doc.tab_key !== activeTab) {
      return false;
    }
    if (deepOnly && !doc.is_deep) return false;
    if (cutoffMs && doc.published_at) {
      const ts = Date.parse(doc.published_at);
      if (!Number.isNaN(ts) && ts < cutoffMs) return false;
    }
    if (kw) {
      const hay = `${doc.title} ${doc.source} ${doc.source_label || ''} ${doc.stock_code} ${doc.stock_name} ${doc.summary} ${doc.doc_type}`.toLowerCase();
      if (!hay.includes(kw)) return false;
    }
    return true;
  });
  if (activeTab === 'watchlist') {
    return [...filtered].sort(
      (a, b) => Number(Boolean(b.is_holding)) - Number(Boolean(a.is_holding)),
    );
  }
  return filtered;
}

export function buildDocRailGroups(params: {
  counts: ResearchDocsCounts;
  quantData: ResearchDocsPayload | null;
  overseasData: ResearchDocsPayload | null;
  chartsData: ResearchChartsPayload | null;
}): ResearchDocRailGroup[] {
  const { counts, quantData, overseasData, chartsData } = params;
  const portfolioCount = counts.portfolio ?? counts.watchlist ?? 0;
  const reportCombinedCount = (counts.report ?? 0) + (counts.brief ?? 0);
  const quantVisibleCount =
    quantData && quantData.items.length > 0
      ? quantData.items.length
      : counts.quant && counts.quant > 0
        ? counts.quant
        : null;
  const overseasVisibleCount =
    overseasData && overseasData.items.length > 0
      ? overseasData.items.length
      : counts.overseas && counts.overseas > 0
        ? counts.overseas
        : null;
  const localVisibleCount = counts.local && counts.local > 0 ? counts.local : null;
  const chartsVisibleCount = chartsData && chartsData.total > 0 ? chartsData.total : null;

  return [
    {
      group: '快捷',
      items: [
        { key: 'all', label: '全部', count: counts.all },
        {
          key: 'watchlist',
          label: '持仓与自选',
          count: portfolioCount,
          isHoldingAccent: (counts.holding ?? 0) > 0,
        },
      ],
    },
    {
      group: '核心文档',
      items: [
        { key: 'report', label: '卖方研报', count: reportCombinedCount },
        { key: 'transcript', label: '调研纪要', count: counts.transcript },
        { key: 'announcement', label: '公司公告', count: counts.announcement },
        { key: 'charts', label: '研报图表', count: chartsVisibleCount },
        { key: 'wechat', label: '投研公众号', count: counts.wechat ?? null },
      ],
    },
    {
      group: '专题资料',
      items: [
        { key: 'quant', label: '量化论文', count: quantVisibleCount },
        { key: 'overseas', label: '海外官方', count: overseasVisibleCount },
        { key: 'local', label: '本地知识库', count: localVisibleCount },
      ],
    },
  ];
}

export function buildQuickPortfolioAssets(
  docsData: ResearchDocsPayload | null,
): ResearchQuickPortfolioAsset[] {
  const seen = new Set<string>();
  const out: ResearchQuickPortfolioAsset[] = [];
  for (const h of docsData?.holding_assets || []) {
    if (!h.asset || seen.has(h.asset)) continue;
    seen.add(h.asset);
    out.push({ asset: h.asset, name: h.name || h.asset, isHolding: true });
    if (out.length >= 7) return out;
  }
  for (const w of docsData?.watchlist_assets || []) {
    if (!w.asset || seen.has(w.asset)) continue;
    seen.add(w.asset);
    out.push({ asset: w.asset, name: w.name || w.asset, isHolding: false });
    if (out.length >= 7) return out;
  }
  return out;
}
