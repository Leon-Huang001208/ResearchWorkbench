import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassCard,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, SafeMarkdown, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type { IntelWorkspaceProps } from './workspace-types';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { handoffToFinGPT, handoffToLogicIntake } from './intel/intel-handoffs';
import {
  IntelNavStrip,
  formatByteSize,
} from './intel/intel-shared';
import './styles/intel-research.css';

type ResearchRailTab =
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

type ResearchReportSubFilter = 'all' | 'report' | 'brief';

interface ResearchDocItem {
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

interface ResearchDocAttachment {
  attach_obj_id?: string | null;
  filename?: string;
  url?: string | null;
  download_url?: string | null;
  pages?: number | null;
  size_bytes?: number | null;
}

interface ResearchDocDetail {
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

interface ResearchDocsPayload {
  items: ResearchDocItem[];
  featured: ResearchDocItem[];
  counts: {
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
  };
  channel_counts?: Record<string, number>;
  query_text?: string;
  active_source?: string;
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  knowledge_status: { configured: boolean; enabled: boolean };
  holding_assets?: Array<{ asset: string; name: string }>;
  watchlist_assets: Array<{ asset: string; name: string }>;
  retrieved_at?: string;
}

function formatDocDate(iso: string | null | undefined): string {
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

function formatCompactDocDate(iso: string | null | undefined): string {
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

function formatSyncClock(ts: number | null): string {
  if (!ts) return '';
  const d = new Date(ts);
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${mi}`;
}

interface ParsedQaItem {
  badge: string;
  question: string;
  answer: string;
}

function parseResearchQaContent(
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

function ResearchStructuredBody({
  text,
  className,
}: {
  text: string;
  className?: string;
}) {
  const parsed = useMemo(() => parseResearchQaContent(text), [text]);
  if (!parsed) {
    const inner = (
      <div className="rwb-res-reader-body">
        <SafeMarkdown content={text} />
      </div>
    );
    return className ? <div className={className}>{inner}</div> : inner;
  }
  return (
    <div className="rwb-res-reader-body rwb-res-qa-wrap">
      {parsed.preface ? (
        <div className="rwb-res-qa-preface">
          <SafeMarkdown content={parsed.preface} />
        </div>
      ) : null}
      <div className="rwb-res-qa-list">
        {parsed.items.map((item, idx) => (
          <div key={`${item.badge}-${idx}`} className="rwb-res-qa-card">
            <div className="rwb-res-qa-q">
              <span className="rwb-res-qa-badge rwb-res-mono">{item.badge}</span>
              <p className="rwb-res-qa-q-text">{item.question}</p>
            </div>
            {item.answer ? (
              <div className="rwb-res-qa-a">
                <SafeMarkdown content={item.answer} />
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}

const RESEARCH_DATE_RANGE_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: '7d', label: '7天' },
  { value: '30d', label: '30天' },
] as const;

const RESEARCH_CHANNEL_LABELS: Record<string, string> = {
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

const RESEARCH_QUANT_SORT_OPTIONS = [
  { value: 'date', label: '按日期' },
  { value: 'citations', label: '引用数' },
] as const;

const RESEARCH_REPORT_SUBFILTERS: Array<{
  key: ResearchReportSubFilter;
  label: string;
}> = [
  { key: 'all', label: '全部研报' },
  { key: 'report', label: '深度与点评' },
  { key: 'brief', label: '晨会' },
];

const RESEARCH_RAIL_TAB_KEYS = new Set<string>([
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

function parseResearchHashParams(rawHash: string): {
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

const RESEARCH_QUANT_PRESETS = ['因子', '深度学习', '高频', '组合', '择时', '机器学习'];

const RESEARCH_OVERSEAS_TICKERS = [
  { asset: 'NVDA.US', label: 'NVDA' },
  { asset: 'AAPL.US', label: 'AAPL' },
  { asset: 'MSFT.US', label: 'MSFT' },
  { asset: 'TSLA.US', label: 'TSLA' },
  { asset: 'META.US', label: 'META' },
  { asset: 'BRK.US', label: 'BRK' },
] as const;

const RESEARCH_DOCQA_PRESETS = [
  '用3点总结核心观点与增量变化',
  '报告中的核心盈利预测、估值与目标价是什么？',
  '有哪些主要风险提示与潜在证伪条件？',
] as const;

const RESEARCH_CHART_PRESETS = ['AI算力', '光模块', '半导体', '储能', '白酒', '宏观利率'];

interface ResearchChartItem {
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

interface ResearchChartsPayload {
  items: ResearchChartItem[];
  total: number;
  query: string;
  status: string;
  note?: string;
  retrieved_at?: string;
}

function buildResearchChartHarnessPrompt(chart: ResearchChartItem): string {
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

function isTickerLike(raw: string): boolean {
  const s = raw.trim().toUpperCase();
  return /^(\d{6}(\.(SH|SZ|BJ))?|[A-Z]{1,6}\.US)$/.test(s);
}

function buildResearchDocHarnessPrompt(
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

function buildBatchCompareHarnessPrompt(docs: ResearchDocItem[]): string {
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

function SearchWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const search = props.search;
  const [selectedSource, setSelectedSource] = useState(search?.selectedSource || 'auto');
  const [queryText, setQueryText] = useState(search?.routeQuery || search?.query || '');
  const [limitValue, setLimitValue] = useState(String(search?.limit ?? 20));
  const lastRouteKeyRef = useRef(
    search?.routeQuery ? `${search?.kind || ''}:${search.routeQuery}` : '',
  );

  // Page 3 Research Insights state
  const initialHashParams = useMemo(
    () => parseResearchHashParams(typeof window !== 'undefined' ? window.location?.hash || '' : ''),
    [],
  );
  const [docsData, setDocsData] = useState<ResearchDocsPayload | null>(null);
  const [stableCounts, setStableCounts] = useState<ResearchDocsPayload['counts']>({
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
  });
  const [docsLoading, setDocsLoading] = useState(false);
  const [docsError, setDocsError] = useState<string | null>(null);
  const [lastSyncedAt, setLastSyncedAt] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<ResearchRailTab>(() => {
    if (initialHashParams.tab === 'brief') return 'report';
    if (RESEARCH_RAIL_TAB_KEYS.has(initialHashParams.tab)) {
      return initialHashParams.tab as ResearchRailTab;
    }
    return 'all';
  });
  const [reportSubFilter, setReportSubFilter] = useState<ResearchReportSubFilter>(() =>
    initialHashParams.tab === 'brief' ? 'brief' : 'all',
  );
  const [keyword, setKeyword] = useState(initialHashParams.q || search?.routeQuery || '');
  const [serverQuery, setServerQuery] = useState(() => {
    if (initialHashParams.q && (!isTickerLike(initialHashParams.q) || initialHashParams.asset)) {
      return initialHashParams.q;
    }
    return search?.routeQuery && !isTickerLike(search.routeQuery) ? search.routeQuery.trim() : '';
  });
  const [activeAsset, setActiveAsset] = useState(() => {
    if (initialHashParams.asset) return initialHashParams.asset;
    if (initialHashParams.q && isTickerLike(initialHashParams.q)) {
      return initialHashParams.q.toUpperCase();
    }
    return search?.routeQuery && isTickerLike(search.routeQuery)
      ? search.routeQuery.trim().toUpperCase()
      : '';
  });
  const [sourceChannel, setSourceChannel] = useState<string>('all');
  const [dateRange, setDateRange] = useState<'all' | '7d' | '30d'>('all');
  const [deepOnly, setDeepOnly] = useState(false);
  const [negativeOnly, setNegativeOnly] = useState(false);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [syntheticDoc, setSyntheticDoc] = useState<ResearchDocItem | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [activeDetail, setActiveDetail] = useState<ResearchDocDetail | null>(null);
  const detailCacheRef = useRef<Map<string, ResearchDocDetail>>(new Map());
  const docsAbortRef = useRef<AbortController | null>(null);
  const chartsAbortRef = useRef<AbortController | null>(null);
  const quantAbortRef = useRef<AbortController | null>(null);
  const overseasAbortRef = useRef<AbortController | null>(null);
  const readerScrollRef = useRef<HTMLDivElement | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const lastHashQueryKeyRef = useRef<string>(
    `${initialHashParams.q}|${initialHashParams.asset}|${initialHashParams.tab}`,
  );
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [basketDocs, setBasketDocs] = useState<Record<string, ResearchDocItem>>({});
  const [copiedDocId, setCopiedDocId] = useState<string | null>(null);
  const [filterOpen, setFilterOpen] = useState(false);
  const filterPopoverRef = useRef<HTMLDivElement | null>(null);
  const [showAdvancedSnapshot, setShowAdvancedSnapshot] = useState(false);

  useEffect(() => {
    if (!filterOpen || typeof window === 'undefined' || typeof document === 'undefined') return;
    const onPointerDown = (ev: MouseEvent) => {
      const node = filterPopoverRef.current;
      if (node && ev.target instanceof Node && !node.contains(ev.target)) {
        setFilterOpen(false);
      }
    };
    const onEsc = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setFilterOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onEsc);
    };
  }, [filterOpen]);
  const [docqaOpen, setDocqaOpen] = useState(false);
  const [docqaInput, setDocqaInput] = useState('');
  const [docqaLoading, setDocqaLoading] = useState(false);
  const [docqaError, setDocqaError] = useState<string | null>(null);
  const [docqaHistory, setDocqaHistory] = useState<Array<{ question: string; answer: string }>>([]);
  // Phase 2: Research chart semantic search & gallery state
  const [chartQuery, setChartQuery] = useState('AI算力');
  const [chartsData, setChartsData] = useState<ResearchChartsPayload | null>(null);
  const [chartsLoading, setChartsLoading] = useState(false);
  const [chartsError, setChartsError] = useState<string | null>(null);
  const [selectedChartId, setSelectedChartId] = useState<string | null>(null);
  const [chartLightboxOpen, setChartLightboxOpen] = useState(false);
  const [excelDownloadingId, setExcelDownloadingId] = useState<string | null>(null);
  const [excelFeedback, setExcelFeedback] = useState<{
    picId: string;
    tone: 'info' | 'danger';
    text: string;
  } | null>(null);
  // Phase 3: Quant papers & Overseas official filings dedicated lazy state
  const [quantData, setQuantData] = useState<ResearchDocsPayload | null>(null);
  const [quantLoading, setQuantLoading] = useState(false);
  const [quantError, setQuantError] = useState<string | null>(null);
  const [quantQuery, setQuantQuery] = useState('');
  const [quantSortBy, setQuantSortBy] = useState<'date' | 'citations'>('date');
  const [quantChannel, setQuantChannel] = useState<string>('all');
  const [overseasData, setOverseasData] = useState<ResearchDocsPayload | null>(null);
  const [overseasLoading, setOverseasLoading] = useState(false);
  const [overseasError, setOverseasError] = useState<string | null>(null);
  const [overseasQuery, setOverseasQuery] = useState('');
  const [overseasAsset, setOverseasAsset] = useState('');
  const [overseasChannel, setOverseasChannel] = useState<string>('all');

  useEffect(() => {
    setDocqaOpen(false);
    setDocqaInput('');
    setDocqaError(null);
    setDocqaHistory([]);
    const el = readerScrollRef.current;
    if (!el) return;
    if (typeof el.scrollTo === 'function') {
      el.scrollTo({ top: 0 });
    } else {
      el.scrollTop = 0;
    }
  }, [selectedDocId]);

  useEffect(
    () => () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    },
    [],
  );

  const loadResearchDocs = async (opts?: {
    asset?: string;
    query?: string;
    tab?: string;
    negativeOnly?: boolean;
    refresh?: boolean;
  }) => {
    const targetAsset = opts?.asset !== undefined ? opts.asset : activeAsset;
    const targetQuery = opts?.query !== undefined ? opts.query : serverQuery;
    const targetTab = opts?.tab !== undefined ? opts.tab : activeTab;
    const targetNeg = opts?.negativeOnly !== undefined ? opts.negativeOnly : negativeOnly;
    const qs = new URLSearchParams();
    if (targetAsset.trim()) qs.set('asset', targetAsset.trim());
    if (targetQuery.trim()) qs.set('q', targetQuery.trim());
    if (targetTab === 'wechat' || targetTab === 'transcript') {
      qs.set('tab', targetTab);
    } else if (targetTab === 'watchlist') {
      qs.set('tab', 'portfolio');
    }
    if (targetNeg) qs.set('negative_only', 'true');
    if (opts?.refresh) qs.set('refresh', 'true');
    const url = `/api/research/discovery/research-docs${qs.toString() ? `?${qs.toString()}` : ''}`;
    docsAbortRef.current?.abort();
    const ctrl = new AbortController();
    docsAbortRef.current = ctrl;
    setDocsLoading(true);
    setDocsError(null);
    try {
      const resp = await fetch(url, { signal: ctrl.signal, headers: { Accept: 'application/json' } });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as ResearchDocsPayload;
      if (ctrl.signal.aborted) return;
      setDocsData(payload);
      if (payload.counts) {
        const isFilteredQuery = Boolean(
          targetAsset.trim() || targetQuery.trim() || targetNeg,
        );
        if (targetTab === 'all' && !isFilteredQuery) {
          setStableCounts(payload.counts);
        } else if (!isFilteredQuery) {
          setStableCounts((prev) => {
            const next: ResearchDocsPayload['counts'] = { ...prev };
            if (targetTab === 'wechat' && typeof payload.counts.wechat === 'number') {
              next.wechat = payload.counts.wechat;
            } else if (
              targetTab === 'transcript' &&
              typeof payload.counts.transcript === 'number'
            ) {
              next.transcript = payload.counts.transcript;
            } else if (targetTab === 'watchlist') {
              if (typeof payload.counts.portfolio === 'number') {
                next.portfolio = payload.counts.portfolio;
              }
              if (typeof payload.counts.watchlist === 'number') {
                next.watchlist = payload.counts.watchlist;
              }
              if (typeof payload.counts.holding === 'number') {
                next.holding = payload.counts.holding;
              }
            }
            const mergeKeys: Array<keyof ResearchDocsPayload['counts']> = [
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
              const incoming = payload.counts[key];
              const existing = prev[key];
              if (typeof incoming === 'number' && incoming > 0 && !(existing && existing > 0)) {
                next[key] = incoming;
              }
            }
            return next;
          });
        }
      }
      setLastSyncedAt(Date.now());
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setDocsError(err instanceof Error ? err.message : '研究文档加载失败，请稍后重试。');
    } finally {
      if (docsAbortRef.current === ctrl) {
        setDocsLoading(false);
      }
    }
  };

  useEffect(
    () => () => {
      docsAbortRef.current?.abort();
      chartsAbortRef.current?.abort();
      quantAbortRef.current?.abort();
      overseasAbortRef.current?.abort();
    },
    [],
  );

  const loadQuantDocs = async (opts?: {
    query?: string;
    sortBy?: 'date' | 'citations';
    refresh?: boolean;
  }) => {
    const q = opts?.query !== undefined ? opts.query : quantQuery;
    const sortBy = opts?.sortBy !== undefined ? opts.sortBy : quantSortBy;
    const qs = new URLSearchParams({ tab: 'quant', sort_by: sortBy });
    if (q.trim()) qs.set('q', q.trim());
    if (opts?.refresh) qs.set('refresh', 'true');
    quantAbortRef.current?.abort();
    const ctrl = new AbortController();
    quantAbortRef.current = ctrl;
    setQuantLoading(true);
    setQuantError(null);
    try {
      const resp = await fetch(`/api/research/discovery/research-docs?${qs.toString()}`, {
        signal: ctrl.signal,
        headers: { Accept: 'application/json' },
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as ResearchDocsPayload;
      if (ctrl.signal.aborted) return;
      setQuantData(payload);
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setQuantError(err instanceof Error ? err.message : '金工量化论文加载失败，请稍后重试。');
    } finally {
      if (quantAbortRef.current === ctrl) {
        setQuantLoading(false);
      }
    }
  };

  const loadOverseasDocs = async (opts?: {
    asset?: string;
    query?: string;
    refresh?: boolean;
  }) => {
    const targetAsset = opts?.asset !== undefined ? opts.asset : overseasAsset;
    const q = opts?.query !== undefined ? opts.query : overseasQuery;
    const qs = new URLSearchParams({ tab: 'overseas' });
    if (targetAsset.trim()) qs.set('asset', targetAsset.trim());
    if (q.trim()) qs.set('q', q.trim());
    if (opts?.refresh) qs.set('refresh', 'true');
    overseasAbortRef.current?.abort();
    const ctrl = new AbortController();
    overseasAbortRef.current = ctrl;
    setOverseasLoading(true);
    setOverseasError(null);
    try {
      const resp = await fetch(`/api/research/discovery/research-docs?${qs.toString()}`, {
        signal: ctrl.signal,
        headers: { Accept: 'application/json' },
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as ResearchDocsPayload;
      if (ctrl.signal.aborted) return;
      setOverseasData(payload);
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setOverseasError(err instanceof Error ? err.message : '海外官方披露加载失败，请稍后重试。');
    } finally {
      if (overseasAbortRef.current === ctrl) {
        setOverseasLoading(false);
      }
    }
  };

  useEffect(() => {
    if (activeTab !== 'quant') return;
    void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, quantQuery, quantSortBy]);

  useEffect(() => {
    if (activeTab !== 'overseas') return;
    void loadOverseasDocs({ asset: overseasAsset, query: overseasQuery, refresh: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, overseasAsset, overseasQuery]);

  const loadResearchCharts = async (rawQ: string, refresh = false) => {
    const q = rawQ.trim() || 'AI算力';
    const qs = new URLSearchParams({ q, limit: '24' });
    if (refresh) qs.set('refresh', 'true');
    chartsAbortRef.current?.abort();
    const ctrl = new AbortController();
    chartsAbortRef.current = ctrl;
    setChartsLoading(true);
    setChartsError(null);
    setExcelFeedback(null);
    try {
      const resp = await fetch(`/api/research/discovery/research-charts?${qs.toString()}`, {
        signal: ctrl.signal,
        headers: { Accept: 'application/json' },
      });
      const payload = (await resp.json().catch(() => ({}))) as ResearchChartsPayload & {
        error?: { message?: string };
        detail?: string;
      };
      if (!resp.ok) {
        throw new Error(payload.error?.message || payload.detail || `HTTP ${resp.status}`);
      }
      if (ctrl.signal.aborted) return;
      setChartsData(payload);
      setSelectedChartId((prev) => {
        if (prev && payload.items?.some((c) => c.pic_id === prev)) return prev;
        return payload.items?.[0]?.pic_id || null;
      });
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setChartsError(err instanceof Error ? err.message : '研报图表加载失败，请稍后重试。');
    } finally {
      if (chartsAbortRef.current === ctrl) {
        setChartsLoading(false);
      }
    }
  };

  useEffect(() => {
    if (activeTab !== 'charts') return;
    if (!chartsData || chartsData.query !== chartQuery) {
      void loadResearchCharts(chartQuery, false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, chartQuery]);

  useEffect(() => {
    setSelectedSource(search?.selectedSource || 'auto');
    setLimitValue(String(search?.limit ?? 20));
    const nextRouteQuery = search?.routeQuery || '';
    if (nextRouteQuery) {
      const nextRouteKey = `${search?.kind || ''}:${nextRouteQuery}`;
      if (nextRouteKey !== lastRouteKeyRef.current) {
        lastRouteKeyRef.current = nextRouteKey;
        setQueryText(nextRouteQuery);
        setKeyword(nextRouteQuery);
        if (isTickerLike(nextRouteQuery)) {
          const upper = nextRouteQuery.trim().toUpperCase();
          setActiveAsset(upper);
          setServerQuery('');
        } else {
          setServerQuery(nextRouteQuery.trim());
          setActiveAsset('');
        }
      }
    } else {
      lastRouteKeyRef.current = '';
      setQueryText(search?.query || '');
    }
  }, [search?.kind, search?.selectedSource, search?.query, search?.limit, search?.routeQuery]);

  // Hydrate #/intel/search?q=<kw>&asset=<symbol>&tab=<tab> (e.g., from Calendar deep links)
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const applyHashParams = () => {
      const parsed = parseResearchHashParams(window.location?.hash || '');
      const nextKey = `${parsed.q}|${parsed.asset}|${parsed.tab}`;
      if (nextKey === lastHashQueryKeyRef.current) return;
      lastHashQueryKeyRef.current = nextKey;
      if (!parsed.q && !parsed.asset && !parsed.tab) return;
      if (parsed.tab === 'brief') {
        setActiveTab('report');
        setReportSubFilter('brief');
      } else if (RESEARCH_RAIL_TAB_KEYS.has(parsed.tab)) {
        setActiveTab(parsed.tab as ResearchRailTab);
      }
      if (parsed.asset) {
        setActiveAsset(parsed.asset);
      }
      if (parsed.q) {
        setKeyword(parsed.q);
        setQueryText(parsed.q);
        if (!parsed.asset && isTickerLike(parsed.q)) {
          setActiveAsset(parsed.q.toUpperCase());
          setServerQuery('');
        } else {
          setServerQuery(parsed.q);
        }
      } else if (parsed.asset) {
        setKeyword('');
        setServerQuery('');
      }
    };
    window.addEventListener('hashchange', applyHashParams);
    return () => {
      if (typeof window.removeEventListener === 'function') {
        window.removeEventListener('hashchange', applyHashParams);
      }
    };
  }, []);

  const fetchTabScope =
    activeTab === 'wechat' || activeTab === 'transcript' || activeTab === 'watchlist'
      ? activeTab
      : 'all';
  useEffect(() => {
    void loadResearchDocs({
      asset: activeAsset,
      query: serverQuery,
      tab: fetchTabScope,
      negativeOnly,
      refresh: false,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeAsset, serverQuery, fetchTabScope, negativeOnly]);

  const activeFeedData =
    activeTab === 'quant' ? quantData : activeTab === 'overseas' ? overseasData : docsData;
  const activeFeedLoading =
    activeTab === 'quant' ? quantLoading : activeTab === 'overseas' ? overseasLoading : docsLoading;
  const activeFeedError =
    activeTab === 'quant' ? quantError : activeTab === 'overseas' ? overseasError : docsError;
  const allItems = activeFeedData?.items || [];
  const selectedDoc = useMemo(() => {
    if (!selectedDocId) return null;
    for (const pool of [allItems, docsData?.items, quantData?.items, overseasData?.items]) {
      const found = pool?.find((d) => d.id === selectedDocId);
      if (found) return found;
    }
    if (syntheticDoc && syntheticDoc.id === selectedDocId) return syntheticDoc;
    return null;
  }, [allItems, docsData?.items, quantData?.items, overseasData?.items, selectedDocId, syntheticDoc]);

  const chartItems = chartsData?.items || [];
  const selectedChart = useMemo(
    () => (selectedChartId ? chartItems.find((c) => c.pic_id === selectedChartId) || chartItems[0] || null : chartItems[0] || null),
    [chartItems, selectedChartId],
  );
  const selectedChartIndex = useMemo(
    () => (selectedChart ? chartItems.findIndex((c) => c.pic_id === selectedChart.pic_id) : -1),
    [chartItems, selectedChart],
  );

  const stepSelectedChart = (delta: number) => {
    if (!chartItems.length) return;
    const base = selectedChartIndex < 0 ? 0 : selectedChartIndex;
    const nextIdx = (base + delta + chartItems.length) % chartItems.length;
    setSelectedChartId(chartItems[nextIdx].pic_id);
    setExcelFeedback(null);
  };

  const handleDownloadChartExcel = async (chart: ResearchChartItem) => {
    if (!chart.excel_download_url || excelDownloadingId) return;
    setExcelDownloadingId(chart.pic_id);
    setExcelFeedback(null);
    try {
      const resp = await fetch(chart.excel_download_url);
      if (!resp.ok) {
        const errJson = (await resp.json().catch(() => ({}))) as {
          error?: { message?: string };
          detail?: string;
        };
        throw new Error(
          errJson.error?.message || errJson.detail || '该图表暂未附带原始 Excel 数据表',
        );
      }
      const blob = await resp.blob();
      const cd = resp.headers.get('content-disposition') || '';
      const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
      const fallbackName = `${(chart.title || `chart_${chart.pic_id}`).replace(/[\\/:*?"<>|]+/g, '_').slice(0, 80)}.xlsx`;
      const downloadName = utf8Match?.[1] ? decodeURIComponent(utf8Match[1]) : fallbackName;
      const objUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = objUrl;
      link.download = downloadName;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objUrl), 2000);
      setExcelFeedback({
        picId: chart.pic_id,
        tone: 'info',
        text: `已开始下载原始数据表：${downloadName}`,
      });
    } catch (err) {
      setExcelFeedback({
        picId: chart.pic_id,
        tone: 'danger',
        text: err instanceof Error ? err.message : '原始 Excel 下载失败，请稍后重试。',
      });
    } finally {
      setExcelDownloadingId(null);
    }
  };

  const handleOpenChartSourceReport = (chart: ResearchChartItem) => {
    if (!chart.source_doc_id) return;
    const existing = allItems.find(
      (d) => d.detail_kind === 'zhiqiu_report' && d.detail_id === chart.source_doc_id,
    );
    if (existing) {
      setActiveTab('report');
      setSelectedDocId(existing.id);
      setChartLightboxOpen(false);
      return;
    }
    const synth: ResearchDocItem = {
      id: `zqrep:${chart.source_doc_id}`,
      doc_type: '卖方研报',
      tab_key: 'report',
      source_channel: 'zhiqiu',
      source_label: '知丘',
      title: chart.title,
      source: chart.org || '卖方研报',
      stock_code: '',
      stock_name: '',
      published_at: chart.published_at,
      pages: null,
      has_pdf: true,
      is_deep: true,
      is_watchlist: false,
      status_label: '图表溯源',
      summary: `来自研报图表「${chart.title}」的原研报溯源。`,
      url: null,
      detail_kind: 'zhiqiu_report',
      detail_id: chart.source_doc_id,
    };
    setSyntheticDoc(synth);
    setActiveTab('report');
    setSelectedDocId(synth.id);
    setChartLightboxOpen(false);
  };

  useEffect(() => {
    if (!selectedDoc) {
      setActiveDetail(null);
      setDetailLoading(false);
      return;
    }
    if (selectedDoc.detail_kind === 'inline') {
      setActiveDetail({
        status: selectedDoc.body_preview ? 'ready' : 'empty',
        title: selectedDoc.title,
        body: selectedDoc.body_preview || selectedDoc.summary,
        sections: [],
        pdf_url: selectedDoc.url,
        note: '',
      });
      setDetailLoading(false);
      return;
    }
    const cacheKey = `${selectedDoc.detail_kind}:${selectedDoc.detail_id}`;
    const cached = detailCacheRef.current.get(cacheKey);
    if (cached) {
      setActiveDetail(cached);
      setDetailLoading(false);
      return;
    }
    const ctrl = new AbortController();
    setDetailLoading(true);
    setActiveDetail(null);
    const qs = new URLSearchParams({
      kind: selectedDoc.detail_kind,
      id: selectedDoc.detail_id,
    });
    fetch(`/api/research/discovery/research-docs/detail?${qs.toString()}`, {
      signal: ctrl.signal,
      headers: { Accept: 'application/json' },
    })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((detail: ResearchDocDetail) => {
        detailCacheRef.current.set(cacheKey, detail);
        setActiveDetail(detail);
      })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setActiveDetail({
          status: 'unavailable',
          body: '',
          sections: [],
          note: '文档正文读取失败，可点击原文链接核验或直接带入 Harness 检索。',
        });
      })
      .finally(() => setDetailLoading(false));
    return () => ctrl.abort();
  }, [selectedDoc]);

  const filteredDocs = useMemo(() => {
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
  }, [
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
  ]);

  const selectedIndex = useMemo(
    () => (selectedDocId ? filteredDocs.findIndex((d) => d.id === selectedDocId) : -1),
    [filteredDocs, selectedDocId],
  );

  const stepSelectedDoc = (delta: number) => {
    if (!filteredDocs.length) return;
    if (selectedIndex < 0) {
      setSelectedDocId(filteredDocs[0].id);
      return;
    }
    const nextIdx = (selectedIndex + delta + filteredDocs.length) % filteredDocs.length;
    setSelectedDocId(filteredDocs[nextIdx].id);
  };

  // Reader keyboard shortcuts: j/k (or ArrowDown/ArrowUp) to step docs/charts, Esc to return to featured
  useEffect(() => {
    if (showAdvancedSnapshot || chartLightboxOpen) return;
    if (activeTab === 'charts') {
      if (!chartItems.length) return;
      const onChartKey = (ev: KeyboardEvent) => {
        if (ev.isComposing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
        const target = ev.target as HTMLElement | null;
        const tag = String(target?.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return;
        if (document.querySelector('dialog[open]')) return;
        if (ev.key === 'j' || ev.key === 'ArrowDown' || ev.key === 'ArrowRight') {
          ev.preventDefault();
          stepSelectedChart(1);
        } else if (ev.key === 'k' || ev.key === 'ArrowUp' || ev.key === 'ArrowLeft') {
          ev.preventDefault();
          stepSelectedChart(-1);
        }
      };
      window.addEventListener('keydown', onChartKey);
      return () => window.removeEventListener('keydown', onChartKey);
    }
    if (!selectedDocId) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.isComposing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      const target = ev.target as HTMLElement | null;
      const tag = String(target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return;
      if (document.querySelector('dialog[open]')) return;
      if (ev.key === 'Escape') {
        ev.preventDefault();
        setSelectedDocId(null);
      } else if (ev.key === 'j' || ev.key === 'ArrowDown') {
        if (!filteredDocs.length) return;
        ev.preventDefault();
        const cur = filteredDocs.findIndex((d) => d.id === selectedDocId);
        const nextIdx = cur < 0 ? 0 : (cur + 1) % filteredDocs.length;
        setSelectedDocId(filteredDocs[nextIdx].id);
      } else if (ev.key === 'k' || ev.key === 'ArrowUp') {
        if (!filteredDocs.length) return;
        ev.preventDefault();
        const cur = filteredDocs.findIndex((d) => d.id === selectedDocId);
        const nextIdx = cur < 0 ? 0 : (cur - 1 + filteredDocs.length) % filteredDocs.length;
        setSelectedDocId(filteredDocs[nextIdx].id);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, selectedDocId, showAdvancedSnapshot, chartLightboxOpen, filteredDocs, chartItems, selectedChartIndex]);

  if (!search) return null;

  const canHandoff = Boolean(
    search.handoffSessionId && search.handoffDatasetIds?.length && !props.busy,
  );

  const isFilteredFeed = Boolean(activeAsset.trim() || serverQuery.trim() || negativeOnly);
  const counts = isFilteredFeed
    ? docsData?.counts || stableCounts
    : stableCounts.all > 0 || !docsData?.counts
      ? stableCounts
      : docsData.counts;
  const channelCounts = docsData?.channel_counts || {};
  const availableChannels = Object.entries(channelCounts).filter(
    ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
  );

  const hasActiveFilters = Boolean(
    keyword.trim() ||
      serverQuery ||
      activeAsset ||
      sourceChannel !== 'all' ||
      dateRange !== 'all' ||
      deepOnly ||
      negativeOnly ||
      reportSubFilter !== 'all' ||
      activeTab !== 'all',
  );

  const resetAllFilters = () => {
    setActiveTab('all');
    setReportSubFilter('all');
    setActiveAsset('');
    setServerQuery('');
    setKeyword('');
    setSourceChannel('all');
    setDateRange('all');
    setDeepOnly(false);
    setNegativeOnly(false);
  };

  const toggleCompare = (docOrId: string | ResearchDocItem) => {
    const docId = typeof docOrId === 'string' ? docOrId : docOrId.id;
    const resolvedDoc =
      typeof docOrId === 'string'
        ? allItems.find((d) => d.id === docId) ||
          docsData?.items?.find((d) => d.id === docId) ||
          quantData?.items?.find((d) => d.id === docId) ||
          overseasData?.items?.find((d) => d.id === docId) ||
          (syntheticDoc && syntheticDoc.id === docId ? syntheticDoc : null)
        : docOrId;
    setCompareIds((prev) => {
      if (prev.includes(docId)) {
        setBasketDocs((map) => {
          const next = { ...map };
          delete next[docId];
          return next;
        });
        return prev.filter((id) => id !== docId);
      }
      if (prev.length >= 5) return prev;
      if (resolvedDoc) {
        setBasketDocs((map) => ({ ...map, [docId]: resolvedDoc }));
      }
      return [...prev, docId];
    });
  };

  const clearCompareBasket = () => {
    setCompareIds([]);
    setBasketDocs({});
  };

  const handleBatchCompare = () => {
    const picked = compareIds
      .map(
        (id) =>
          basketDocs[id] ||
          allItems.find((d) => d.id === id) ||
          docsData?.items?.find((d) => d.id === id) ||
          quantData?.items?.find((d) => d.id === id) ||
          overseasData?.items?.find((d) => d.id === id) ||
          null,
      )
      .filter((d): d is ResearchDocItem => Boolean(d));
    if (!picked.length) return;
    handoffToFinGPT({
      prompt: buildBatchCompareHarnessPrompt(picked),
      title: `${picked.length} 篇研究文档联合深研`,
      toastPrefix: '已带入 FinGPT 联合深研',
    });
  };

  const handleUnifiedSearchCommit = (rawValue: string) => {
    const trimmed = rawValue.trim();
    if (activeTab === 'charts') {
      const nextChartQ = trimmed || 'AI算力';
      setChartQuery(nextChartQ);
      void loadResearchCharts(nextChartQ, false);
      return;
    }
    if (activeTab === 'quant') {
      setQuantQuery(trimmed);
      setQuantChannel('all');
      return;
    }
    if (activeTab === 'overseas') {
      const upper = trimmed.toUpperCase();
      if (!trimmed) {
        setOverseasAsset('');
        setOverseasQuery('');
        setOverseasChannel('all');
        return;
      }
      if (isTickerLike(upper) || /^[A-Z]{1,5}$/.test(upper)) {
        const usCode = upper.endsWith('.US') ? upper : `${upper}.US`;
        setOverseasAsset(usCode);
        setOverseasQuery('');
        setOverseasChannel('all');
        return;
      }
      setOverseasAsset('');
      setOverseasQuery(trimmed);
      setOverseasChannel('all');
      return;
    }
    if (!trimmed) {
      setServerQuery('');
      setActiveAsset('');
      return;
    }
    const upper = trimmed.toUpperCase();
    if (isTickerLike(upper)) {
      setActiveAsset(upper);
      setServerQuery('');
      setKeyword('');
      setSourceChannel('all');
      if (upper.endsWith('.US')) {
        setActiveTab('transcript');
      } else {
        setActiveTab('all');
      }
      return;
    }
    // Full-library multi-source backend keyword search
    setActiveAsset('');
    setServerQuery(trimmed);
    setSourceChannel('all');
    setActiveTab('all');
  };

  const triggerQuickAsset = (code: string, targetTab?: 'all' | 'announcement' | 'transcript') => {
    if (activeAsset === code) {
      setActiveAsset('');
      return;
    }
    setActiveAsset(code);
    setServerQuery('');
    setKeyword('');
    setSourceChannel('all');
    if (targetTab) setActiveTab(targetTab);
  };

  const handleAskDocqa = async (attachId: string, rawQuestion: string) => {
    const q = rawQuestion.trim();
    if (!attachId || !q || docqaLoading) return;
    setDocqaLoading(true);
    setDocqaError(null);
    setDocqaInput('');
    try {
      const resp = await fetch('/api/research/discovery/research-docs/docqa', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({ attach_id: attachId, question: q }),
      });
      const payload = (await resp.json().catch(() => ({}))) as {
        answer?: string;
        detail?: string;
        message?: string;
        error?: { message?: string };
      };
      if (!resp.ok) {
        throw new Error(
          payload.error?.message || payload.detail || payload.message || `HTTP ${resp.status}`,
        );
      }
      const answer = String(payload.answer || '').trim();
      if (!answer) throw new Error('暂未获取到有效回答，请稍后重试。');
      setDocqaHistory((prev) => [...prev, { question: q, answer }]);
    } catch (err) {
      setDocqaError(err instanceof Error ? err.message : '研报问答请求失败，请稍后重试。');
    } finally {
      setDocqaLoading(false);
    }
  };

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
  const docRailGroups: Array<{
    group: string;
    items: Array<{
      key: ResearchRailTab;
      label: string;
      count: number | null;
      isHoldingAccent?: boolean;
    }>;
  }> = [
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

  const activeFilterCount =
    activeTab === 'charts'
      ? chartQuery !== 'AI算力'
        ? 1
        : 0
      : activeTab === 'quant'
        ? (quantQuery ? 1 : 0) + (quantSortBy !== 'date' ? 1 : 0) + (quantChannel !== 'all' ? 1 : 0)
        : activeTab === 'overseas'
          ? (overseasAsset ? 1 : 0) +
            (overseasQuery ? 1 : 0) +
            (overseasChannel !== 'all' ? 1 : 0)
          : (dateRange !== 'all' ? 1 : 0) +
            (deepOnly ? 1 : 0) +
            (negativeOnly ? 1 : 0) +
            (sourceChannel !== 'all' ? 1 : 0) +
            (activeAsset ? 1 : 0) +
            (serverQuery ? 1 : 0) +
            (activeTab === 'report' && reportSubFilter !== 'all' ? 1 : 0);

  const resetActiveTabFilters = () => {
    if (activeTab === 'charts') {
      setChartQuery('AI算力');
      setKeyword('');
    } else if (activeTab === 'quant') {
      setQuantQuery('');
      setQuantSortBy('date');
      setQuantChannel('all');
      setKeyword('');
    } else if (activeTab === 'overseas') {
      setOverseasAsset('');
      setOverseasQuery('');
      setOverseasChannel('all');
      setKeyword('');
    } else {
      setReportSubFilter('all');
      setActiveAsset('');
      setServerQuery('');
      setKeyword('');
      setSourceChannel('all');
      setDateRange('all');
      setDeepOnly(false);
      setNegativeOnly(false);
    }
  };

  const featuredDocs = activeFeedData?.featured || [];
  const syncClockLabel = formatSyncClock(lastSyncedAt);
  const quickPortfolioAssets = useMemo(() => {
    const seen = new Set<string>();
    const out: Array<{ asset: string; name: string; isHolding: boolean }> = [];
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
  }, [docsData?.holding_assets, docsData?.watchlist_assets]);
  const quickAssetCodes = new Set([
    ...quickPortfolioAssets.map((w) => w.asset),
    'NVDA.US',
  ]);
  const showCustomAssetPill = Boolean(activeAsset && !quickAssetCodes.has(activeAsset));

  const handleCopyDocSummary = (doc: ResearchDocItem) => {
    const lines = [
      doc.title,
      `${doc.doc_type}${doc.source ? ` · ${doc.source}` : ''}${doc.stock_code ? ` · ${doc.stock_name ? `${doc.stock_name} ` : ''}${doc.stock_code}` : ''} · ${formatDocDate(doc.published_at)}`,
      doc.summary ? `\n${doc.summary}` : '',
    ]
      .filter(Boolean)
      .join('\n');
    const markCopied = () => {
      setCopiedDocId(doc.id);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        setCopiedDocId((prev) => (prev === doc.id ? null : prev));
        copyTimerRef.current = null;
      }, 1800);
    };
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(lines).then(markCopied).catch(() => {});
    }
  };

  return (
    <section className="intel-page workbench-search-page rwb-res-page" data-workbench-search="true">
      <IntelNavStrip tabs={props.navTabs} />

      <div className="rwb-wl-subnav rwb-res-subnav rwb-res-topbar-row">
        <div className="rwb-res-topbar-search-wrap">
          <div className="rwb-res-search-shell">
            <svg
              className="rwb-res-search-icon"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <circle cx="7" cy="7" r="4.6" />
              <path d="M10.6 10.6L14 14" />
            </svg>
            <IntelSearchBox
              scope="research"
              id="workbench-query"
              value={keyword}
              ariaLabel={
                activeTab === 'charts'
                  ? '输入图表主题、指标或行业关键词回车语义搜图'
                  : activeTab === 'quant'
                    ? '输入金工论文关键词、因子或作者回车检索'
                    : activeTab === 'overseas'
                      ? '输入美股代码或关键词检索 SEC 官方申报与美联储原文'
                      : '搜索研报、纪要、公告或证券代码回车检索'
              }
              placeholder={
                activeTab === 'charts'
                  ? '搜索研报图表：AI算力 / 光模块 / 渗透率 回车…'
                  : activeTab === 'quant'
                    ? '搜索金工论文 / 因子 / 作者 回车…'
                    : activeTab === 'overseas'
                      ? '搜索 SEC 10-K / 美联储 / 美股代码 回车…'
                      : '搜索研报 / 纪要 / 公告 / 代码回车…'
              }
              onChange={(next) => {
                setKeyword(next);
                if (!next.trim()) {
                  if (activeTab === 'quant' && quantQuery) setQuantQuery('');
                  else if (activeTab === 'overseas' && overseasQuery) setOverseasQuery('');
                  else if (activeTab !== 'charts' && serverQuery) setServerQuery('');
                }
              }}
              onSubmit={handleUnifiedSearchCommit}
            />
          </div>
        </div>
        <div className="rwb-wl-subnav-right rwb-res-subnav-tools rwb-res-topbar-controls">
          <div className="rwb-res-filter-wrap" ref={filterPopoverRef}>
            <button
              type="button"
              className={`rwb-res-filter-btn${filterOpen || activeFilterCount > 0 ? ' is-active' : ''}`}
              aria-expanded={filterOpen}
              aria-haspopup="dialog"
              data-res-filter-toggle="true"
              data-tooltip="筛选时间范围、来源渠道、持仓快捷筛与历史快照"
              onClick={() => setFilterOpen((v) => !v)}
            >
              <span>筛选</span>
              {activeFilterCount > 0 ? (
                <span className="rwb-res-filter-cnt">{activeFilterCount}</span>
              ) : null}
              <svg
                className="rwb-res-filter-caret"
                viewBox="0 0 12 12"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M3 4.5L6 7.5L9 4.5" />
              </svg>
            </button>

            {filterOpen ? (
              <div
                className="rwb-res-filter-popover"
                role="dialog"
                aria-label="研究洞察筛选"
                data-res-filter-popover="true"
              >
                <div className="rwb-res-popover-head">
                  <span className="rwb-res-popover-title">筛选与工具</span>
                  {activeFilterCount > 0 ? (
                    <button
                      type="button"
                      className="rwb-res-text-btn"
                      onClick={resetActiveTabFilters}
                    >
                      重置筛选
                    </button>
                  ) : null}
                </div>

                {activeTab === 'charts' ? (
                  <div className="rwb-res-popover-section">
                    <span className="rwb-res-popover-label">图库主题</span>
                    <div className="rwb-res-popover-chips">
                      {RESEARCH_CHART_PRESETS.map((topic) => {
                        const isPicked = chartQuery === topic;
                        return (
                          <button
                            key={topic}
                            type="button"
                            aria-pressed={isPicked}
                            className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                            data-res-chart-preset={topic}
                            onClick={() => {
                              setChartQuery(topic);
                              setKeyword(topic);
                            }}
                          >
                            <span>{topic}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ) : activeTab === 'quant' ? (
                  <>
                    <div className="rwb-res-popover-section">
                      <span className="rwb-res-popover-label">排序</span>
                      <SegmentedControl
                        label="论文排序"
                        hideLegend
                        size="sm"
                        className="rwb-res-date-seg"
                        options={RESEARCH_QUANT_SORT_OPTIONS}
                        value={quantSortBy}
                        onChange={(val) => setQuantSortBy(val as 'date' | 'citations')}
                      />
                    </div>
                    <div className="rwb-res-popover-section">
                      <span className="rwb-res-popover-label">金工主题</span>
                      <div className="rwb-res-popover-chips">
                        {RESEARCH_QUANT_PRESETS.map((topic) => {
                          const isPicked = quantQuery === topic;
                          return (
                            <button
                              key={topic}
                              type="button"
                              aria-pressed={isPicked}
                              className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                              data-res-quant-preset={topic}
                              onClick={() => {
                                if (isPicked) {
                                  setQuantQuery('');
                                  setKeyword('');
                                } else {
                                  setQuantQuery(topic);
                                  setKeyword(topic);
                                }
                              }}
                            >
                              <span>{topic}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                    {Object.entries(quantData?.channel_counts || {}).filter(
                      ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
                    ).length > 1 ? (
                      <div className="rwb-res-popover-section">
                        <span className="rwb-res-popover-label">来源渠道</span>
                        <div className="rwb-res-popover-chips">
                          {Object.entries(quantData?.channel_counts || {})
                            .filter(([ch, cnt]) => ch !== 'all' && Number(cnt) > 0)
                            .map(([ch, cnt]) => {
                              const isChActive = quantChannel === ch;
                              return (
                                <button
                                  key={ch}
                                  type="button"
                                  aria-pressed={isChActive}
                                  className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                                  onClick={() =>
                                    setQuantChannel((prev) => (prev === ch ? 'all' : ch))
                                  }
                                >
                                  <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                                  <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                                </button>
                              );
                            })}
                        </div>
                      </div>
                    ) : null}
                  </>
                ) : activeTab === 'overseas' ? (
                  <>
                    <div className="rwb-res-popover-section">
                      <span className="rwb-res-popover-label">美股 SEC 快捷筛</span>
                      <div className="rwb-res-popover-chips">
                        {RESEARCH_OVERSEAS_TICKERS.map((tk) => {
                          const isPicked = overseasAsset === tk.asset;
                          return (
                            <button
                              key={tk.asset}
                              type="button"
                              aria-pressed={isPicked}
                              className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                              data-res-overseas-ticker={tk.asset}
                              onClick={() => {
                                setOverseasQuery('');
                                setOverseasChannel('all');
                                setOverseasAsset((prev) => (prev === tk.asset ? '' : tk.asset));
                              }}
                            >
                              <span>{tk.label}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                    {Object.entries(overseasData?.channel_counts || {}).filter(
                      ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
                    ).length > 1 ? (
                      <div className="rwb-res-popover-section">
                        <span className="rwb-res-popover-label">来源渠道</span>
                        <div className="rwb-res-popover-chips">
                          {Object.entries(overseasData?.channel_counts || {})
                            .filter(([ch, cnt]) => ch !== 'all' && Number(cnt) > 0)
                            .map(([ch, cnt]) => {
                              const isChActive = overseasChannel === ch;
                              return (
                                <button
                                  key={ch}
                                  type="button"
                                  aria-pressed={isChActive}
                                  className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                                  onClick={() =>
                                    setOverseasChannel((prev) => (prev === ch ? 'all' : ch))
                                  }
                                >
                                  <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                                  <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                                </button>
                              );
                            })}
                        </div>
                      </div>
                    ) : null}
                  </>
                ) : (
                  <>
                    <div className="rwb-res-popover-section">
                      <span className="rwb-res-popover-label">时间范围</span>
                      <SegmentedControl
                        label="时间范围"
                        hideLegend
                        size="sm"
                        className="rwb-res-date-seg"
                        options={RESEARCH_DATE_RANGE_OPTIONS}
                        value={dateRange}
                        onChange={(val) => setDateRange(val as 'all' | '7d' | '30d')}
                      />
                    </div>

                    <div className="rwb-res-popover-section">
                      <span className="rwb-res-popover-label">过滤开关</span>
                      <div className="rwb-res-popover-toggles">
                        <ToggleSwitch
                          className="rwb-res-deep-toggle"
                          label="仅深度"
                          checked={deepOnly}
                          onChange={(ev) => setDeepOnly(ev.currentTarget.checked)}
                        />
                        <ToggleSwitch
                          className="rwb-res-deep-toggle"
                          label="只看负面"
                          checked={negativeOnly}
                          onChange={(ev) => setNegativeOnly(ev.currentTarget.checked)}
                        />
                      </div>
                    </div>

                    {activeTab === 'report' ? (
                      <div className="rwb-res-popover-section">
                        <span className="rwb-res-popover-label">研报子类型</span>
                        <div className="rwb-res-subfilter-group" role="group" aria-label="卖方研报子类型筛选">
                          {RESEARCH_REPORT_SUBFILTERS.map((sub) => {
                            const isSubActive = reportSubFilter === sub.key;
                            return (
                              <button
                                key={sub.key}
                                type="button"
                                aria-pressed={isSubActive}
                                data-res-report-subfilter={sub.key}
                                className={`rwb-res-subfilter-btn${isSubActive ? ' is-active' : ''}`}
                                onClick={() => setReportSubFilter(sub.key)}
                              >
                                {sub.label}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}

                    {availableChannels.length > 0 ? (
                      <div className="rwb-res-popover-section">
                        <span className="rwb-res-popover-label">来源渠道</span>
                        <div className="rwb-res-popover-chips">
                          <button
                            type="button"
                            aria-pressed={sourceChannel === 'all'}
                            className={`rwb-res-quick-chip is-channel${sourceChannel === 'all' ? ' active' : ''}`}
                            onClick={() => setSourceChannel('all')}
                          >
                            <span>全部</span>
                          </button>
                          {availableChannels.map(([ch, cnt]) => {
                            const isChActive = sourceChannel === ch;
                            return (
                              <button
                                key={ch}
                                type="button"
                                aria-pressed={isChActive}
                                className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                                onClick={() =>
                                  setSourceChannel((prev) => (prev === ch ? 'all' : ch))
                                }
                              >
                                <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                                <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}

                    {(quickPortfolioAssets.length > 0 || showCustomAssetPill || serverQuery) ? (
                      <div className="rwb-res-popover-section">
                        <span className="rwb-res-popover-label">持仓与自选快捷筛</span>
                        <div className="rwb-res-popover-chips">
                          {serverQuery ? (
                            <span className="rwb-res-active-asset-pill">
                              <span>检索：{serverQuery}</span>
                              <button
                                type="button"
                                aria-label="清除全库检索"
                                onClick={() => {
                                  setServerQuery('');
                                  setKeyword('');
                                }}
                              >
                                ×
                              </button>
                            </span>
                          ) : null}
                          {showCustomAssetPill ? (
                            <span className="rwb-res-active-asset-pill">
                              <span className="rwb-res-mono">{activeAsset}</span>
                              <button
                                type="button"
                                aria-label="清除标的筛选"
                                onClick={() => setActiveAsset('')}
                              >
                                ×
                              </button>
                            </span>
                          ) : null}
                          {quickPortfolioAssets.map((w) => {
                            const isPicked = activeAsset === w.asset;
                            return (
                              <button
                                key={w.asset}
                                type="button"
                                aria-pressed={isPicked}
                                className={`rwb-res-quick-chip${w.isHolding ? ' is-holding-chip' : ''}${isPicked ? ' active' : ''}`}
                                onClick={() => triggerQuickAsset(w.asset, 'all')}
                              >
                                <span>{w.isHolding ? `持仓 · ${w.name}` : w.name}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}
                  </>
                )}

                <div className="rwb-res-popover-foot">
                  <button
                    type="button"
                    className="rwb-res-popover-snapshot-btn"
                    data-res-snapshot-toggle=""
                    onClick={() => {
                      setFilterOpen(false);
                      setShowAdvancedSnapshot(true);
                    }}
                  >
                    <svg
                      className="rwb-res-btn-ico"
                      viewBox="0 0 16 16"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <ellipse cx="8" cy="3.5" rx="5.2" ry="1.8" />
                      <path d="M2.8 3.5v4.5c0 1 2.33 1.8 5.2 1.8s5.2-.8 5.2-1.8V3.5" />
                      <path d="M2.8 8v4.5c0 1 2.33 1.8 5.2 1.8s5.2-.8 5.2-1.8V8" />
                    </svg>
                    <span>历史快照</span>
                  </button>
                  <span className="rwb-res-popover-meta">
                    {activeTab === 'charts'
                      ? `${chartItems.length} 张图表`
                      : `${filteredDocs.length} 篇${syncClockLabel ? ` · ${syncClockLabel}` : ''}`}
                  </span>
                </div>
              </div>
            ) : null}
          </div>

          <RefreshButton
            iconOnly
            size="sm"
            loading={activeTab === 'charts' ? chartsLoading : activeFeedLoading}
            aria-label={
              activeTab === 'charts'
                ? chartsLoading
                  ? '正在刷新研报图表'
                  : '刷新研报图表'
                : activeTab === 'quant'
                  ? quantLoading
                    ? '正在刷新量化论文'
                    : '刷新量化论文'
                  : activeTab === 'overseas'
                    ? overseasLoading
                      ? '正在刷新海外官方披露'
                      : '刷新海外官方披露'
                    : docsLoading
                      ? '正在刷新研究洞察'
                      : '刷新研究洞察'
            }
            data-tooltip={
              activeTab === 'charts'
                ? chartsLoading
                  ? '正在检索最新图表…'
                  : `刷新「${chartQuery}」研报图表`
                : activeTab === 'quant'
                  ? '刷新金工量化论文与因子研报'
                  : activeTab === 'overseas'
                    ? '刷新 SEC EDGAR 与美联储/欧央行原文'
                    : docsLoading
                      ? '正在同步最新文档…'
                      : syncClockLabel
                        ? `刷新研究洞察（上次同步 ${syncClockLabel}）`
                        : '刷新研究洞察'
            }
            onClick={() => {
              if (activeTab === 'charts') {
                void loadResearchCharts(chartQuery, true);
              } else if (activeTab === 'quant') {
                void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: true });
              } else if (activeTab === 'overseas') {
                void loadOverseasDocs({
                  asset: overseasAsset,
                  query: overseasQuery,
                  refresh: true,
                });
              } else {
                void loadResearchDocs({ asset: activeAsset, negativeOnly, refresh: true });
              }
            }}
          />
        </div>
      </div>

      <div className="rwb-res-shell">
        <nav className="rwb-res-rail" data-res-rail="true" aria-label="研究洞察分类">
          {docRailGroups.map((grp, gIdx) => (
            <React.Fragment key={grp.group}>
              <div className={`rwb-res-rail-group${gIdx === 0 ? ' is-first' : ''}`}>
                {grp.group}
              </div>
              {grp.items.map((item) => {
                const isActive = activeTab === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    aria-pressed={isActive}
                    data-res-rail-tab={item.key}
                    className={`rwb-res-rail-item${isActive ? ' is-active' : ''}`}
                    onClick={() => {
                      setActiveTab(item.key);
                      if (item.key === 'charts' && serverQuery && chartQuery === 'AI算力') {
                        setChartQuery(serverQuery);
                      }
                      if (item.key === 'quant' || item.key === 'overseas') {
                        setSelectedDocId(null);
                      }
                    }}
                  >
                    <span className="rwb-res-rail-label">{item.label}</span>
                    {item.count !== null ? (
                      <span
                        className={`rwb-res-rail-cnt${item.isHoldingAccent ? ' is-holding' : ''}`}
                      >
                        {item.count}
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </React.Fragment>
          ))}
        </nav>

        <div className="rwb-res-main">

      {activeFeedError && allItems.length > 0 ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                if (activeTab === 'quant') {
                  void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: true });
                } else if (activeTab === 'overseas') {
                  void loadOverseasDocs({
                    asset: overseasAsset,
                    query: overseasQuery,
                    refresh: true,
                  });
                } else {
                  void loadResearchDocs({ asset: activeAsset, refresh: true });
                }
              }}
            >
              重试
            </Button>
          }
        >
          研究文档刷新失败：{activeFeedError}（已保留上次缓存列表）
        </StatusBanner>
      ) : null}

      {activeTab === 'local' && docsData && !docsData.knowledge_status?.configured ? (
        <StatusBanner tone="info">
          当前仅展示本地研究档案；外部知识库（WeKnora）待配置，可在{' '}
          <a href="#/settings/knowledge">知识库与数据仓</a> 中接入。
        </StatusBanner>
      ) : null}

      {activeTab === 'charts' ? (
        <div className="rwb-res-split is-charts" data-res-charts-view="true">
          <div className="rwb-res-list-pane rwb-res-chart-gallery-pane">
            <div className="rwb-res-list-scroll">
              {chartsLoading && !chartItems.length ? (
                <div className="rwb-res-chart-grid" role="status" aria-label="正在语义检索研报图表">
                  {[0, 1, 2, 3, 4, 5].map((idx) => (
                    <div key={idx} className="rwb-res-chart-skel-card" aria-hidden="true">
                      <div className="rwb-skel rwb-res-chart-skel-img" />
                      <div className="rwb-skel rwb-skel-title is-w2" />
                      <div className="rwb-skel rwb-skel-line is-short" />
                    </div>
                  ))}
                </div>
              ) : chartsError ? (
                <StateView
                  variant="error"
                  title="研报图表检索失败"
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => void loadResearchCharts(chartQuery, true)}
                    >
                      重试
                    </Button>
                  }
                >
                  <p>{chartsError}</p>
                </StateView>
              ) : !chartItems.length ? (
                <StateView
                  variant="empty"
                  title="未找到匹配的研报图表"
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setChartQuery('AI算力');
                        setKeyword('');
                      }}
                    >
                      查看 AI算力 图集
                    </Button>
                  }
                >
                  <p>{chartsData?.note || '请在上方搜索框输入行业、指标或公司关键词回车检索。'}</p>
                </StateView>
              ) : (
                <ul className="rwb-res-chart-grid" aria-label="研报图表画廊">
                  {chartItems.map((chart) => {
                    const isSelected = selectedChart?.pic_id === chart.pic_id;
                    return (
                      <li
                        key={chart.pic_id}
                        className={`rwb-res-chart-card${isSelected ? ' is-selected' : ''}`}
                      >
                        <button
                          type="button"
                          className="rwb-res-chart-card-btn"
                          aria-pressed={isSelected}
                          onClick={() => {
                            setSelectedChartId(chart.pic_id);
                            setExcelFeedback(null);
                          }}
                        >
                          <div className="rwb-res-chart-thumb-wrap">
                            <img
                              src={chart.preview_url}
                              alt={chart.title}
                              loading="lazy"
                              className="rwb-res-chart-thumb"
                            />
                          </div>
                          <div className="rwb-res-chart-card-body">
                            <div className="rwb-res-chart-card-title">{chart.title}</div>
                            <div className="rwb-res-chart-card-meta">
                              <span>{chart.org}</span>
                              <span className="rwb-res-mono">{formatDocDate(chart.published_at)}</span>
                            </div>
                          </div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>

          <aside className="rwb-res-reader-pane" aria-label="研报图表高清精览区">
            {!selectedChart ? (
              <div className="rwb-res-reader-scroll">
                <StateView variant="empty" title="选择左侧研报图表查看高清原图">
                  <p>支持点击放大灯箱、一键下载原始 Excel 数据表，以及溯源打开原卖方研报 PDF。</p>
                </StateView>
              </div>
            ) : (
              <div className="rwb-res-reader-shell">
                <div className="rwb-res-reader-toolbar">
                  <div className="rwb-res-reader-nav-left">
                    {chartItems.length > 1 ? (
                      <div className="rwb-res-reader-stepper" role="group" aria-label="切换上下张图表">
                        <button
                          type="button"
                          className="rwb-res-step-btn"
                          aria-label="上一张图表"
                          data-tooltip="上一张（k / ←）"
                          onClick={() => stepSelectedChart(-1)}
                        >
                          <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M8.75 3.25L5 7l3.75 3.75" />
                          </svg>
                        </button>
                        <span className="rwb-res-stepper-val rwb-res-mono">
                          {selectedChartIndex + 1} / {chartItems.length}
                        </span>
                        <button
                          type="button"
                          className="rwb-res-step-btn"
                          aria-label="下一张图表"
                          data-tooltip="下一张（j / →）"
                          onClick={() => stepSelectedChart(1)}
                        >
                          <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M5.25 3.25L9 7l-3.75 3.75" />
                          </svg>
                        </button>
                      </div>
                    ) : null}
                  </div>
                  <div className="rwb-res-reader-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      className="rwb-res-cta-btn"
                      data-res-chart-lightbox=""
                      data-tooltip="全屏灯箱查看高清原图"
                      onClick={() => setChartLightboxOpen(true)}
                    >
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10" />
                      </svg>
                      <span>大图</span>
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      className="rwb-res-cta-btn"
                      data-res-chart-excel=""
                      disabled={excelDownloadingId === selectedChart.pic_id}
                      data-tooltip="下载该图表背后的原始 Excel 数据表"
                      onClick={() => void handleDownloadChartExcel(selectedChart)}
                    >
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M8 2.5v7.5M5 7.25L8 10.25l3-3M2.75 12.5h10.5" />
                      </svg>
                      <span>{excelDownloadingId === selectedChart.pic_id ? '下载中…' : '下载 Excel'}</span>
                    </Button>
                    {selectedChart.source_doc_id ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="rwb-res-cta-btn"
                        data-res-chart-source=""
                        data-tooltip="一键跳转到该图表所属的原卖方研报 PDF"
                        onClick={() => handleOpenChartSourceReport(selectedChart)}
                      >
                        <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M9.5 1.75H4.25A1.5 1.5 0 0 0 2.75 3.25v9.5a1.5 1.5 0 0 0 1.5 1.5h7.5a1.5 1.5 0 0 0 1.5-1.5V5.5L9.5 1.75z" />
                          <path d="M9.25 1.75V5.75h4" />
                        </svg>
                        <span>原研报</span>
                      </Button>
                    ) : null}
                    <Button
                      variant="primary"
                      size="sm"
                      className="rwb-res-cta-btn"
                      onClick={() =>
                        handoffToFinGPT({
                          prompt: buildResearchChartHarnessPrompt(selectedChart),
                          title: selectedChart.title,
                          toastPrefix: '已带入 FinGPT 解读图表',
                        })
                      }
                    >
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M8 2.2l1.25 3.55L12.8 7l-3.55 1.25L8 11.8 6.75 8.25 3.2 7l3.55-1.25L8 2.2z" />
                      </svg>
                      <span>AI 解读</span>
                    </Button>
                  </div>
                </div>

                <div className="rwb-res-reader-scroll">
                  <article className="rwb-res-reader rwb-res-reader-wide rwb-res-chart-reader">
                    <header className="rwb-res-reader-head">
                      <div className="rwb-res-reader-badges">
                        <span className="rwb-res-type-badge is-report">研报图表</span>
                        {selectedChart.doc_category ? (
                          <span className="rwb-res-pdf-tag">{selectedChart.doc_category}</span>
                        ) : null}
                        <span className="rwb-res-card-ch">知丘图库</span>
                      </div>
                      <h2 className="rwb-res-reader-title">{selectedChart.title}</h2>
                      <div className="rwb-res-reader-meta-line">
                        <span>{selectedChart.org}</span>
                        {selectedChart.authors?.length ? (
                          <>
                            <span className="rwb-res-dot" aria-hidden="true">·</span>
                            <span>{selectedChart.authors.join('、')}</span>
                          </>
                        ) : null}
                        <span className="rwb-res-dot" aria-hidden="true">·</span>
                        <span className="rwb-res-mono">{formatDocDate(selectedChart.published_at)}</span>
                      </div>
                    </header>

                    {excelFeedback && excelFeedback.picId === selectedChart.pic_id ? (
                      <StatusBanner tone={excelFeedback.tone}>{excelFeedback.text}</StatusBanner>
                    ) : null}

                    <figure className="rwb-res-chart-stage">
                      <button
                        type="button"
                        className="rwb-res-chart-stage-btn"
                        aria-label="点击全屏放大查看原图"
                        data-tooltip="点击在全屏灯箱中放大查看"
                        onClick={() => setChartLightboxOpen(true)}
                      >
                        <img
                          src={selectedChart.preview_url}
                          alt={selectedChart.title}
                          className="rwb-res-chart-hero-img"
                        />
                      </button>
                      <figcaption className="rwb-res-chart-caption">
                        <span>点击图表可全屏放大 · 图表编号 {selectedChart.pic_id}</span>
                        <a
                          href={selectedChart.preview_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="rwb-res-pdf-act-link"
                        >
                          新标签看原图 ↗
                        </a>
                      </figcaption>
                    </figure>
                  </article>
                </div>
              </div>
            )}
          </aside>
        </div>
      ) : (
      <div className="rwb-res-split">
        <div className="rwb-res-list-pane">
          <div className={`rwb-res-list-scroll${compareIds.length > 0 ? ' has-floating-bar' : ''}`}>
            {activeFeedLoading && !activeFeedData ? (
              <div className="rwb-news-skeleton-list rwb-res-skel-pad" role="status" aria-label="正在加载研究文档">
                {[0, 1, 2, 3, 4, 5].map((idx) => (
                  <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                    <div className="rwb-news-skeleton-meta">
                      <span className="rwb-skel rwb-skel-badge is-short" />
                      <span className="rwb-skel rwb-skel-badge" />
                    </div>
                    <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                    <div className="rwb-skel rwb-skel-line" />
                    <div className="rwb-skel rwb-skel-line is-short" />
                  </div>
                ))}
              </div>
            ) : activeFeedError && allItems.length === 0 ? (
              <StateView
                variant="error"
                title="研究文档加载失败"
                action={
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      if (activeTab === 'quant') {
                        void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: true });
                      } else if (activeTab === 'overseas') {
                        void loadOverseasDocs({
                          asset: overseasAsset,
                          query: overseasQuery,
                          refresh: true,
                        });
                      } else {
                        void loadResearchDocs({ asset: activeAsset, refresh: true });
                      }
                    }}
                  >
                    重试
                  </Button>
                }
              >
                <p>{activeFeedError}</p>
              </StateView>
            ) : filteredDocs.length === 0 ? (
              <StateView
                variant="empty"
                title={activeTab === 'transcript' ? '暂无匹配业绩纪要' : '当前条件下暂无匹配文档'}
                action={
                  activeTab === 'transcript' ? (
                    <div className="button-row">
                      {['NVDA.US', 'AAPL.US', 'MSFT.US'].map((sym) => (
                        <Button
                          key={sym}
                          size="sm"
                          variant="secondary"
                          onClick={() => triggerQuickAsset(sym, 'transcript')}
                        >
                          查 {sym}
                        </Button>
                      ))}
                    </div>
                  ) : hasActiveFilters ? (
                    <Button size="sm" variant="secondary" onClick={resetAllFilters}>
                      重置筛选
                    </Button>
                  ) : undefined
                }
              >
                <p>
                  {activeTab === 'transcript'
                    ? '输入美股代码（如 NVDA.US / AAPL.US）回车即可检索业绩电话会纪要。'
                    : '可清空关键词、放宽时间范围或切换文档分类。'}
                </p>
              </StateView>
            ) : (
              <ul className={`rwb-res-list${compareIds.length > 0 ? ' is-comparing' : ''}`}>
                {filteredDocs.map((doc) => {
                  const isSelected = selectedDocId === doc.id;
                  const isChecked = compareIds.includes(doc.id);
                  const fullDate = formatDocDate(doc.published_at);
                  const shortDate = formatCompactDocDate(doc.published_at);
                  const metaLine = [doc.doc_type, doc.source || doc.broker, doc.industry]
                    .filter((part, idx, arr) => Boolean(part) && arr.indexOf(part) === idx)
                    .join(' · ');
                  return (
                    <li
                      key={doc.id}
                      role="button"
                      tabIndex={0}
                      aria-current={isSelected ? 'true' : undefined}
                      className={`rwb-res-card rwb-res-card-compact${isSelected ? ' is-selected' : ''}${isChecked ? ' is-checked' : ''}${doc.is_holding ? ' is-holding-hit' : ''}`}
                      onClick={() => setSelectedDocId(doc.id)}
                      onKeyDown={(ev) => {
                        if (ev.target !== ev.currentTarget) return;
                        if (ev.key === 'Enter' || ev.key === ' ') {
                          ev.preventDefault();
                          setSelectedDocId(doc.id);
                        }
                      }}
                    >
                      <div className="rwb-res-card-head-row">
                        <div className="rwb-res-card-meta-left">
                          <label
                            className={`rwb-res-check${isChecked ? ' is-checked' : ''}`}
                            onClick={(e) => e.stopPropagation()}
                            data-tooltip={isChecked ? '移出研报对比篮' : '加入研报对比篮（最多 5 篇，支持跨分类混选）'}
                          >
                            <input
                              type="checkbox"
                              aria-label={`勾选加入 FinGPT 对比篮 ${doc.title}`}
                              checked={isChecked}
                              disabled={!isChecked && compareIds.length >= 5}
                              onChange={() => toggleCompare(doc)}
                            />
                            <span className="rwb-res-check-box" aria-hidden="true">
                              {isChecked ? (
                                <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
                                  <path d="M2.5 6.2L5 8.7L9.5 3.5" />
                                </svg>
                              ) : null}
                            </span>
                          </label>
                          {doc.is_holding ? (
                            <span
                              className="rwb-res-holding-badge"
                              data-res-holding-badge="true"
                              data-tooltip="命中当前策略持仓股"
                            >
                              持仓
                            </span>
                          ) : null}
                          <span
                            className="rwb-res-card-meta-line"
                            data-tooltip={metaLine || undefined}
                          >
                            {metaLine || '—'}
                          </span>
                          {doc.is_watchlist && !doc.is_holding ? (
                            <span className="rwb-res-wl-star" data-tooltip="自选标的" aria-label="自选标的">
                              <svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true">
                                <path d="M7 1.4l1.68 3.4 3.76.55-2.72 2.65.64 3.74L7 9.97 3.64 11.74l.64-3.74L1.56 5.35l3.76-.55L7 1.4z" />
                              </svg>
                            </span>
                          ) : null}
                          {doc.has_pdf ? <span className="rwb-res-inline-tag">PDF</span> : null}
                          {doc.is_deep && !doc.has_pdf ? (
                            <span className="rwb-res-inline-tag">深度</span>
                          ) : null}
                        </div>
                        <div className="rwb-res-card-meta-right">
                          {doc.stock_code ? (
                            <a
                              href={`#/assets?asset=${encodeURIComponent(doc.stock_code)}`}
                              className="rwb-res-stock-link"
                              data-tooltip={`查看 ${doc.stock_name || doc.stock_code} 行情与 F9`}
                              onClick={(e) => e.stopPropagation()}
                            >
                              {doc.stock_name ? <span className="rwb-res-stock-name">{doc.stock_name}</span> : null}
                              <span className="rwb-res-mono rwb-res-stock-code">{doc.stock_code}</span>
                            </a>
                          ) : null}
                          <span className="rwb-res-mono rwb-res-card-time" data-tooltip={fullDate}>
                            {doc.pages ? `${doc.pages}${doc.tab_key === 'quant' ? '引' : '页'} · ` : ''}
                            {shortDate}
                          </span>
                        </div>
                      </div>
                      <h3 className="rwb-res-card-title" data-tooltip={doc.title}>
                        {doc.title}
                      </h3>
                      {doc.summary && doc.summary.trim() !== doc.title.trim() ? (
                        <p className="rwb-res-card-summary">{doc.summary}</p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {compareIds.length > 0 ? (
            <div
              className="rwb-res-batch-bar rwb-res-basket-bar"
              role="region"
              aria-label="多文档研报对比篮"
              data-res-basket-bar="true"
            >
              <div className="rwb-res-basket-meta">
                <span className="rwb-res-batch-text">
                  已选 <strong className="rwb-res-mono">{compareIds.length}/5</strong> 篇
                </span>
                <span className="rwb-res-basket-hint">支持跨研报 / 纪要 / 公告 / 公众号 / 论文混选</span>
              </div>
              <div className="rwb-res-batch-actions">
                <Button
                  variant="primary"
                  size="sm"
                  data-res-basket-handoff="true"
                  onClick={handleBatchCompare}
                >
                  带入 FinGPT 联合深研
                </Button>
                <Button variant="ghost" size="sm" onClick={clearCompareBasket}>
                  清空
                </Button>
              </div>
            </div>
          ) : null}
        </div>

        <aside className="rwb-res-reader-pane" aria-label="研究文档精读区">
          {!selectedDoc ? (
            <div className="rwb-res-reader-scroll" ref={readerScrollRef}>
              <div className="rwb-res-featured">
                <div className="rwb-res-featured-head">
                  <div className="rwb-res-featured-head-left">
                    <div className="rwb-res-featured-title-row">
                      <h2>重点精选</h2>
                      <span className="rwb-res-mono rwb-res-featured-count">{featuredDocs.length} 篇</span>
                    </div>
                  </div>
                  <span className="rwb-res-featured-hint">点击左侧文档或以下精选进入精读 · 支持 j / k 切篇</span>
                </div>
                {activeFeedLoading && !activeFeedData ? (
                  <div className="rwb-news-skeleton-list" aria-hidden="true">
                    {[0, 1, 2, 3, 4].map((idx) => (
                      <div key={idx} className="rwb-news-skeleton-card">
                        <div className="rwb-news-skeleton-meta">
                          <span className="rwb-skel rwb-skel-num" />
                          <span className="rwb-skel rwb-skel-badge is-short" />
                        </div>
                        <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                        <div className="rwb-skel rwb-skel-line is-short" />
                      </div>
                    ))}
                  </div>
                ) : featuredDocs.length ? (
                  <ol className="rwb-res-featured-list">
                    {featuredDocs.map((doc, idx) => (
                      <li
                        key={doc.id}
                        role="button"
                        tabIndex={0}
                        className="rwb-res-featured-item"
                        onClick={() => setSelectedDocId(doc.id)}
                        onKeyDown={(ev) => {
                          if (ev.key === 'Enter' || ev.key === ' ') {
                            ev.preventDefault();
                            setSelectedDocId(doc.id);
                          }
                        }}
                      >
                        <span className="rwb-res-featured-num">
                          {String(idx + 1).padStart(2, '0')}
                        </span>
                        <div className="rwb-res-featured-body">
                          <div className="rwb-res-featured-tags">
                            {doc.is_holding ? (
                              <span
                                className="rwb-res-holding-badge"
                                data-res-holding-badge="true"
                                data-tooltip="命中当前策略持仓股"
                              >
                                持仓
                              </span>
                            ) : null}
                            <span className={`rwb-res-type-badge is-${doc.tab_key}`}>
                              {doc.doc_type}
                            </span>
                            {doc.is_watchlist ? (
                              <span className="rwb-res-wl-star" data-tooltip="自选标的" aria-label="自选标的">
                                <svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true">
                                  <path d="M7 1.4l1.68 3.4 3.76.55-2.72 2.65.64 3.74L7 9.97 3.64 11.74l.64-3.74L1.56 5.35l3.76-.55L7 1.4z" />
                                </svg>
                              </span>
                            ) : null}
                            {doc.has_pdf ? <span className="rwb-res-pdf-tag">PDF</span> : null}
                            <span className="rwb-res-featured-src">{doc.source || '—'}</span>
                            {doc.stock_code ? (
                              <span className="rwb-res-mono rwb-res-featured-code">
                                {doc.stock_name ? `${doc.stock_name} ` : ''}
                                {doc.stock_code}
                              </span>
                            ) : null}
                          </div>
                          <h3 data-tooltip={doc.title}>{doc.title}</h3>
                          {doc.summary ? <p>{doc.summary}</p> : null}
                        </div>
                        <span className="rwb-res-featured-arrow" aria-hidden="true">
                          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M6 3.5L10.5 8L6 12.5" />
                          </svg>
                        </span>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <StateView variant="empty" title="暂无重点精选">
                    <p>可刷新数据或输入证券代码回车定向检索。</p>
                  </StateView>
                )}
              </div>
            </div>
          ) : (
            <div className="rwb-res-reader-shell">
              <div className="rwb-res-reader-toolbar rwb-res-reader-toolbar-slim">
                <div className="rwb-res-reader-nav-left">
                  <button
                    type="button"
                    className="rwb-res-back-pill"
                    data-tooltip="返回重点精选（Esc）"
                    onClick={() => setSelectedDocId(null)}
                  >
                    <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M10 3.5L5.5 8L10 12.5" />
                    </svg>
                    <span>精选</span>
                  </button>
                  {selectedIndex >= 0 && filteredDocs.length > 1 ? (
                    <div className="rwb-res-reader-stepper" role="group" aria-label="切换上下篇文档">
                      <button
                        type="button"
                        className="rwb-res-step-btn"
                        aria-label="上一篇文档"
                        data-tooltip="上一篇（k / ↑）"
                        onClick={() => stepSelectedDoc(-1)}
                      >
                        <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M8.75 3.25L5 7l3.75 3.75" />
                        </svg>
                      </button>
                      <span className="rwb-res-stepper-val rwb-res-mono">
                        {selectedIndex + 1} / {filteredDocs.length}
                      </span>
                      <button
                        type="button"
                        className="rwb-res-step-btn"
                        aria-label="下一篇文档"
                        data-tooltip="下一篇（j / ↓）"
                        onClick={() => stepSelectedDoc(1)}
                      >
                        <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M5.25 3.25L9 7l-3.75 3.75" />
                        </svg>
                      </button>
                    </div>
                  ) : null}
                </div>

                <div className="rwb-res-reader-actions">
                  {(() => {
                    const toolbarAtt = activeDetail?.attachments?.[0] || null;
                    const toolbarPdfHref = sanitizeHref(
                      toolbarAtt?.download_url ||
                        toolbarAtt?.url ||
                        activeDetail?.pdf_url ||
                        undefined,
                    );
                    const hasPdfAction = Boolean(selectedDoc.has_pdf && toolbarPdfHref);
                    return hasPdfAction && toolbarPdfHref ? (
                      <a
                        href={toolbarPdfHref}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rwb-res-ext-link"
                        data-tooltip="打开原版 PDF"
                      >
                        <span>PDF</span>
                      </a>
                    ) : null;
                  })()}
                  {selectedDoc.detail_kind === 'zhiqiu_report' && activeDetail?.attach_obj_id ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rwb-res-cta-btn rwb-res-docqa-toggle"
                      pressed={docqaOpen}
                      data-res-docqa-toggle=""
                      data-tooltip="直接针对当前 PDF 原件向知丘 DocQA 提问"
                      onClick={() => setDocqaOpen((v) => !v)}
                    >
                      <span>DocQA</span>
                    </Button>
                  ) : null}
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rwb-res-cta-btn"
                    data-logic-intake-handoff={selectedDoc.id}
                    data-tooltip="送入逻辑拆解（Logic OS）"
                    onClick={() => {
                      const detailSections = (activeDetail?.sections || [])
                        .slice(0, 6)
                        .map((s) => `${s.title}\n${s.text}`)
                        .join('\n\n');
                      handoffToLogicIntake({
                        title: activeDetail?.title || selectedDoc.title,
                        text:
                          [
                            activeDetail?.body,
                            detailSections,
                            selectedDoc.summary,
                            selectedDoc.body_preview,
                          ]
                            .map((p) => String(p || '').trim())
                            .filter(Boolean)
                            .join('\n\n') || selectedDoc.title,
                        source_label:
                          [selectedDoc.broker || selectedDoc.source, selectedDoc.doc_type]
                            .filter(Boolean)
                            .join(' · ') || '研究洞察',
                        evidence_tier: 'L2',
                        doc_date: selectedDoc.published_at || undefined,
                        target_symbol: selectedDoc.stock_code || undefined,
                      });
                    }}
                  >
                    <ShellIcon name="layers" />
                    <span>入逻辑库</span>
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    className="rwb-res-cta-btn"
                    data-res-reader-ai="true"
                    data-tooltip="带入 FinGPT 深度解读（不自动发送）"
                    onClick={() =>
                      handoffToFinGPT({
                        prompt: buildResearchDocHarnessPrompt(selectedDoc, activeDetail),
                        title: selectedDoc.title,
                        toastPrefix: '已带入 FinGPT 解读',
                      })
                    }
                  >
                    <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M8 2.2l1.25 3.55L12.8 7l-3.55 1.25L8 11.8 6.75 8.25 3.2 7l3.55-1.25L8 2.2z" />
                    </svg>
                    <span>AI 解读</span>
                  </Button>
                  {(() => {
                    const href = sanitizeHref(
                      activeDetail?.pdf_url || activeDetail?.url || selectedDoc.url || undefined,
                    );
                    return href ? (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rwb-res-ext-link"
                        data-tooltip="在新标签页打开原始文档"
                      >
                        <span>原文 ↗</span>
                      </a>
                    ) : null;
                  })()}
                  <button
                    type="button"
                    className="rwb-res-copy-icon-btn"
                    aria-label={copiedDocId === selectedDoc.id ? '已复制摘要' : '复制标题与摘要'}
                    data-tooltip={copiedDocId === selectedDoc.id ? '已复制摘要' : '复制标题与核心摘要'}
                    onClick={() => handleCopyDocSummary(selectedDoc)}
                  >
                    {copiedDocId === selectedDoc.id ? (
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M3.5 8.2L6.5 11.2L12.5 4.8" />
                      </svg>
                    ) : (
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <rect x="5.5" y="5.5" width="7.5" height="8" rx="1.5" />
                        <path d="M10.5 5.5V3.75A1.25 1.25 0 0 0 9.25 2.5H4.25A1.25 1.25 0 0 0 3 3.75v6.5A1.25 1.25 0 0 0 4.25 11.5H5.5" />
                      </svg>
                    )}
                  </button>
                </div>
              </div>

              <div className="rwb-res-reader-scroll" ref={readerScrollRef}>
                {(() => {
                  const primaryAtt = activeDetail?.attachments?.[0] || null;
                  const rawPdfHref = sanitizeHref(
                    primaryAtt?.url || activeDetail?.pdf_url || undefined,
                  );
                  const isInlinePdf = Boolean(
                    rawPdfHref &&
                      rawPdfHref.startsWith('/api/research/discovery/research-docs/pdf/preview'),
                  );
                  const downloadHref = sanitizeHref(
                    primaryAtt?.download_url ||
                      (isInlinePdf && rawPdfHref ? `${rawPdfHref}&download=1` : undefined),
                  );
                  const analystsText = activeDetail?.analysts?.length
                    ? activeDetail.analysts.join('、')
                    : activeDetail?.author || '';
                  return (
                    <article
                      className={`rwb-res-reader${isInlinePdf ? ' is-pdf-mode' : ''}`}
                      key={selectedDoc.id}
                    >
                      <header className="rwb-res-reader-header">
                        <div className="rwb-res-reader-eyebrow">
                          {selectedDoc.is_holding ? (
                            <span
                              className="rwb-res-holding-badge"
                              data-res-holding-badge="true"
                              data-tooltip="命中当前策略持仓股"
                            >
                              持仓
                            </span>
                          ) : null}
                          <span className={`rwb-res-type-badge is-${selectedDoc.tab_key}`}>
                            {selectedDoc.doc_type}
                          </span>
                          {selectedDoc.is_watchlist ? (
                            <span className="rwb-res-wl-pill">
                              <svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true">
                                <path d="M7 1.4l1.68 3.4 3.76.55-2.72 2.65.64 3.74L7 9.97 3.64 11.74l.64-3.74L1.56 5.35l3.76-.55L7 1.4z" />
                              </svg>
                              自选
                            </span>
                          ) : null}
                          {selectedDoc.has_pdf ? <span className="rwb-res-pdf-tag">PDF</span> : null}
                          {selectedDoc.stock_code ? (
                            <a
                              href={`#/assets?asset=${encodeURIComponent(selectedDoc.stock_code)}`}
                              className="rwb-res-reader-stock-pill"
                              data-tooltip={`前往 ${selectedDoc.stock_name || selectedDoc.stock_code} 标的终端`}
                            >
                              {selectedDoc.stock_name ? <span>{selectedDoc.stock_name}</span> : null}
                              <span className="rwb-res-mono">{selectedDoc.stock_code}</span>
                              <span aria-hidden="true">↗</span>
                            </a>
                          ) : null}
                        </div>

                        <h2 className="rwb-res-reader-title">{selectedDoc.title}</h2>

                        <div className="rwb-res-reader-meta">
                          <span>{selectedDoc.source || '—'}</span>
                          {analystsText ? (
                            <>
                              <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                              <span>{analystsText}</span>
                            </>
                          ) : null}
                          {selectedDoc.status_label &&
                          selectedDoc.status_label !== selectedDoc.doc_type ? (
                            <>
                              <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                              <span>{selectedDoc.status_label}</span>
                            </>
                          ) : null}
                          {selectedDoc.pages ? (
                            <>
                              <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                              <span className="rwb-res-mono">
                                {selectedDoc.pages} {selectedDoc.tab_key === 'quant' ? '次引用' : '页'}
                              </span>
                            </>
                          ) : null}
                          <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                          <span className="rwb-res-mono">{formatDocDate(selectedDoc.published_at)}</span>
                        </div>
                      </header>

                      {selectedDoc.summary ? (
                        <div className="rwb-res-summary-box">
                          <div className="rwb-res-summary-head">
                            <span className="rwb-res-summary-label">核心摘要</span>
                          </div>
                          <p>{selectedDoc.summary}</p>
                        </div>
                      ) : null}

                      {docqaOpen &&
                      selectedDoc.detail_kind === 'zhiqiu_report' &&
                      activeDetail?.attach_obj_id ? (
                        <section className="rwb-res-docqa-panel" aria-label="问这篇研报 PDF">
                          <div className="rwb-res-docqa-head">
                            <span className="rwb-res-docqa-title">问这篇研报（DocQA）</span>
                            <div className="rwb-res-docqa-presets">
                              {RESEARCH_DOCQA_PRESETS.map((preset) => (
                                <button
                                  key={preset}
                                  type="button"
                                  className="rwb-res-docqa-chip"
                                  disabled={docqaLoading}
                                  onClick={() =>
                                    void handleAskDocqa(activeDetail.attach_obj_id || '', preset)
                                  }
                                >
                                  {preset}
                                </button>
                              ))}
                            </div>
                          </div>
                          <form
                            className="rwb-res-docqa-form"
                            onSubmit={(ev) => {
                              ev.preventDefault();
                              void handleAskDocqa(activeDetail.attach_obj_id || '', docqaInput);
                            }}
                          >
                            <input
                              type="text"
                              className="rwb-res-docqa-input"
                              value={docqaInput}
                              placeholder="直接询问这篇 PDF 的盈利预测、数据口径、结论或风险…"
                              aria-label="向当前研报 PDF 提问"
                              disabled={docqaLoading}
                              onChange={(ev) => setDocqaInput(ev.currentTarget.value)}
                            />
                            <Button
                              type="submit"
                              variant="primary"
                              size="sm"
                              disabled={docqaLoading || !docqaInput.trim()}
                            >
                              {docqaLoading ? '解析中…' : '提问'}
                            </Button>
                          </form>
                          {docqaError ? <StatusBanner tone="danger">{docqaError}</StatusBanner> : null}
                          {docqaLoading ? (
                            <div className="rwb-res-docqa-loading" role="status">
                              正在读取原版 PDF 并生成结构化回答…
                            </div>
                          ) : null}
                          {docqaHistory.length > 0 ? (
                            <div className="rwb-res-docqa-answers">
                              {docqaHistory.map((turn, idx) => (
                                <div key={idx} className="rwb-res-docqa-turn">
                                  <div className="rwb-res-docqa-q">
                                    <span className="rwb-res-qa-badge rwb-res-mono">Q</span>
                                    <span>{turn.question}</span>
                                  </div>
                                  <div className="rwb-res-docqa-a">
                                    <SafeMarkdown content={turn.answer} />
                                  </div>
                                </div>
                              ))}
                            </div>
                          ) : null}
                        </section>
                      ) : null}

                      {isInlinePdf && rawPdfHref ? (
                        <section className="rwb-res-pdf-viewer" aria-label="原版 PDF 在线阅读器">
                          <div className="rwb-res-pdf-bar">
                            <div className="rwb-res-pdf-info">
                              <svg
                                className="rwb-res-btn-ico"
                                viewBox="0 0 16 16"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="1.6"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                                aria-hidden="true"
                              >
                                <path d="M9.5 1.75H4.25A1.5 1.5 0 0 0 2.75 3.25v9.5a1.5 1.5 0 0 0 1.5 1.5h7.5a1.5 1.5 0 0 0 1.5-1.5V5.5L9.5 1.75z" />
                                <path d="M9.25 1.75V5.75h4" />
                              </svg>
                              <strong className="rwb-res-pdf-name">
                                {primaryAtt?.filename || `${selectedDoc.title}.pdf`}
                              </strong>
                              {primaryAtt?.size_bytes ? (
                                <span className="rwb-res-mono rwb-res-pdf-meta">
                                  {formatByteSize(primaryAtt.size_bytes)}
                                </span>
                              ) : null}
                              {(primaryAtt?.pages || selectedDoc.pages) ? (
                                <span className="rwb-res-mono rwb-res-pdf-meta">
                                  · {primaryAtt?.pages || selectedDoc.pages} 页
                                </span>
                              ) : null}
                            </div>
                            <div className="rwb-res-pdf-actions">
                              <a
                                href={rawPdfHref}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="rwb-res-pdf-act-link"
                                data-tooltip="在新标签页全屏阅读 PDF"
                              >
                                新标签打开 ↗
                              </a>
                              {downloadHref ? (
                                <a
                                  href={downloadHref}
                                  download={primaryAtt?.filename || undefined}
                                  className="rwb-res-pdf-act-link is-primary"
                                  data-tooltip="下载原版 PDF 到本地"
                                >
                                  下载 PDF
                                </a>
                              ) : null}
                            </div>
                          </div>
                          <iframe
                            src={`${rawPdfHref}#toolbar=1&navpanes=0&view=FitH`}
                            className="rwb-res-pdf-frame"
                            title={`${selectedDoc.title} 原版 PDF 预览`}
                          />
                        </section>
                      ) : activeDetail?.attachments?.length ? (
                        <div className="rwb-opinion-detail-list rwb-res-att-list">
                          {activeDetail.attachments.map((att, idx) => {
                            const attHref = sanitizeHref(att.url || undefined);
                            const attDownloadHref = sanitizeHref(att.download_url || undefined);
                            return (
                              <div key={idx} className="rwb-opinion-detail-card">
                                <strong>{att.filename || `研报附件 ${idx + 1}`}</strong>
                                <p>
                                  {formatByteSize(att.size_bytes) || 'PDF 附件'}
                                  {attHref ? (
                                    <>
                                      {' · '}
                                      <a href={attHref} target="_blank" rel="noopener noreferrer">
                                        打开 PDF ↗
                                      </a>
                                    </>
                                  ) : null}
                                  {attDownloadHref && attDownloadHref !== attHref ? (
                                    <>
                                      {' · '}
                                      <a href={attDownloadHref} download={att.filename || undefined}>
                                        下载
                                      </a>
                                    </>
                                  ) : null}
                                </p>
                              </div>
                            );
                          })}
                        </div>
                      ) : null}

                      {isInlinePdf &&
                      activeDetail?.attachments &&
                      activeDetail.attachments.length > 1 ? (
                        <div className="rwb-opinion-detail-list rwb-res-att-list">
                          {activeDetail.attachments.slice(1).map((att, idx) => {
                            const attHref = sanitizeHref(att.url || undefined);
                            return (
                              <div key={idx} className="rwb-opinion-detail-card">
                                <strong>{att.filename || `附加 PDF ${idx + 2}`}</strong>
                                <p>
                                  {formatByteSize(att.size_bytes) || 'PDF 附件'}
                                  {attHref ? (
                                    <>
                                      {' · '}
                                      <a href={attHref} target="_blank" rel="noopener noreferrer">
                                        打开 PDF ↗
                                      </a>
                                    </>
                                  ) : null}
                                </p>
                              </div>
                            );
                          })}
                        </div>
                      ) : null}

                      <div className="rwb-res-reader-content">
                        {detailLoading ? (
                          <div className="rwb-inline-skel-rows" role="status" aria-label="正在读取文档正文与解析章节">
                            <div className="rwb-skel-bar is-title is-w2" />
                            <div className="rwb-skel-bar is-line" />
                            <div className="rwb-skel-bar is-line" />
                            <div className="rwb-skel-bar is-line is-short" />
                            <div className="rwb-skel-detail-block">
                              <div className="rwb-skel-bar is-title is-w1" />
                              <div className="rwb-skel-bar is-line" />
                              <div className="rwb-skel-bar is-line is-short" />
                            </div>
                          </div>
                        ) : (
                          <>
                            {activeDetail?.note ? (
                              <StatusBanner tone="info">{activeDetail.note}</StatusBanner>
                            ) : null}
                            {activeDetail?.sections?.length ? (
                              <div className="rwb-res-sections">
                                {activeDetail.sections.map((sec, idx) => (
                                  <section key={`${sec.title}-${idx}`} className="rwb-res-section-card">
                                    <h4 className="rwb-res-section-title">{sec.title}</h4>
                                    {sec.text ? (
                                      <ResearchStructuredBody text={sec.text} />
                                    ) : (
                                      <p className="muted small">—</p>
                                    )}
                                  </section>
                                ))}
                              </div>
                            ) : null}
                            {activeDetail?.body ? (
                              <ResearchStructuredBody
                                text={activeDetail.body}
                                className="rwb-res-body-text"
                              />
                            ) : null}
                          </>
                        )}
                      </div>
                    </article>
                  );
                })()}
              </div>
            </div>
          )}
        </aside>
      </div>
      )}
        </div>
      </div>

      <GlassModal
        open={Boolean(chartLightboxOpen && selectedChart)}
        size="lg"
        title={selectedChart?.title || '研报图表原图预览'}
        returnFocusSelector="[data-res-chart-lightbox]"
        onClose={() => setChartLightboxOpen(false)}
      >
        {selectedChart ? (
          <div className="rwb-res-chart-lightbox">
            <div className="rwb-res-chart-lightbox-bar">
              <span className="muted small">
                {selectedChart.org}
                {selectedChart.authors?.length ? ` · ${selectedChart.authors.join('、')}` : ''}
                {selectedChart.published_at ? ` · ${formatDocDate(selectedChart.published_at)}` : ''}
              </span>
              <div className="rwb-res-pdf-actions">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={excelDownloadingId === selectedChart.pic_id}
                  onClick={() => void handleDownloadChartExcel(selectedChart)}
                >
                  {excelDownloadingId === selectedChart.pic_id ? '下载中…' : '下载原始 Excel'}
                </Button>
                {selectedChart.source_doc_id ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => handleOpenChartSourceReport(selectedChart)}
                  >
                    查看原研报
                  </Button>
                ) : null}
                <a
                  href={selectedChart.preview_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="rwb-res-pdf-act-link"
                >
                  新标签打开 ↗
                </a>
              </div>
            </div>
            <div className="rwb-res-chart-lightbox-stage">
              <img
                src={selectedChart.preview_url}
                alt={selectedChart.title}
                className="rwb-res-chart-lightbox-img"
              />
            </div>
          </div>
        ) : null}
      </GlassModal>

      <GlassModal
        open={showAdvancedSnapshot}
        drawer
        size="lg"
        title="高级 DataHub 快照检索"
        returnFocusSelector="[data-res-snapshot-toggle]"
        onClose={() => setShowAdvancedSnapshot(false)}
      >
        <div className="rwb-res-advanced-panel">
          <div className="rwb-res-advanced-head">
            <p className="muted small">
              按需发起显式查询并冻结来源与截止时点快照，可一键带入 Harness Agent。
            </p>
            <RefreshButton
              size="sm"
              loading={Boolean(props.loading)}
              label="刷新目录"
              loadingLabel="刷新中…"
              onClick={() => props.onRefresh?.()}
            />
          </div>

          <nav className="workbench-tabs" aria-label="主题检索类型">
            {search.tabs.map((tab) => {
              const safeHref = sanitizeHref(tab.href) || '#';
              return (
                <a
                  key={tab.id}
                  href={safeHref}
                  className={tab.active ? 'active' : undefined}
                  aria-current={tab.active ? 'page' : undefined}
                  data-workbench-kind={tab.id}
                >
                  {tab.label}
                </a>
              );
            })}
          </nav>

          <GlassCard title={search.description} className="desk-hero" compact>
            <p className="muted">
              {search.capability
                ? `${search.capability.description || '按需查询并保存真实数据快照'} · ${search.capability.sourceCount ?? 0} 个登记来源，${search.capability.callableSourceCount ?? 0} 个当前可调用。`
                : '能力目录尚未提供此查询，刷新后重试；已有查询快照仍保留。'}
            </p>
            <div className="button-row">
              <Button
                variant="secondary"
                size="sm"
                disabled={!canHandoff}
                onClick={() => props.onSearchHandoff?.('fingpt')}
              >
                带入 Harness Agent
              </Button>
            </div>
          </GlassCard>

          <form
            className="workbench-query-form"
            data-workbench-query=""
            onSubmit={(e) => {
              e.preventDefault();
              props.onSearchSubmit?.({
                source: selectedSource,
                query: queryText,
                limit: Number(limitValue) || 20,
              });
            }}
          >
            <div className="workbench-form-grid">
              <label>
                数据来源
                <Select
                  name="source"
                  value={selectedSource}
                  onChange={(e) => setSelectedSource(e.currentTarget.value)}
                >
                  {search.sourceOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </label>
              <label htmlFor="workbench-snapshot-query">
                {search.kind === 'market'
                  ? '资讯关键词'
                  : search.kind === 'industry'
                    ? '行业、主题或公司'
                    : '证券或关键词'}
                <input
                  id="workbench-snapshot-query"
                  name="query"
                  maxLength={120}
                  required={search.kind !== 'market'}
                  placeholder={
                    search.kind === 'market'
                      ? '留空读取最新公开电报'
                      : search.kind === 'industry'
                        ? '例如 光模块产业链'
                        : '输入证券或关键词'
                  }
                  value={queryText}
                  onChange={(e) => setQueryText(e.currentTarget.value)}
                />
              </label>
              {search.kind !== 'documents' ? (
                <label>
                  条数
                  <input
                    name="limit"
                    type="number"
                    min={1}
                    max={100}
                    value={limitValue}
                    onChange={(e) => setLimitValue(e.currentTarget.value)}
                  />
                </label>
              ) : null}
            </div>
            {search.sourceFallbackNotice ? (
              <StatusBanner tone="warning">
                此前选择的来源当前不可调用，已回到自动选择；请核对来源后再提交。
              </StatusBanner>
            ) : null}
            <div className="button-row">
              <Button
                type="submit"
                variant="primary"
                size="sm"
                pending={Boolean(props.busy)}
                data-workbench-run=""
                disabled={!search.callable || Boolean(props.busy)}
              >
                {search.callable ? '查询并生成快照' : '当前无可用来源'}
              </Button>
              <span className="muted small">仅在提交后联网取数。</span>
            </div>
          </form>

          <section className="desk-result">
            {search.latestQuery ? (
              <>
                <div className="section-heading">
                  <h2>最近查询</h2>
                  <Badge
                    tone={
                      search.latestQuery.status === 'completed'
                        ? 'success'
                        : search.latestQuery.status === 'failed'
                          ? 'danger'
                          : 'neutral'
                    }
                  >
                    {search.latestQuery.status}
                  </Badge>
                </div>
                <dl className="desk-metrics">
                  <div>
                    <dt>来源</dt>
                    <dd>{search.latestQuery.provider || '—'}</dd>
                  </div>
                  <div>
                    <dt>结果</dt>
                    <dd>{search.latestQuery.datasetStatus || '—'}</dd>
                  </div>
                  <div>
                    <dt>行数</dt>
                    <dd className="rwb-res-mono">{String(search.latestQuery.rowCount ?? '—')}</dd>
                  </div>
                  <div>
                    <dt>截止时间</dt>
                    <dd className="rwb-res-mono">{search.latestQuery.asOf || '—'}</dd>
                  </div>
                </dl>
                {search.latestQuery.failureCode ? (
                  <StatusBanner tone="danger">
                    查询失败原因：{search.latestQuery.failureCode}
                  </StatusBanner>
                ) : null}
                {search.latestQuery.missing?.length ? (
                  <StatusBanner tone="warning">
                    字段或样本缺口：{search.latestQuery.missing.join('、')}
                  </StatusBanner>
                ) : null}
                {search.latestQuery.limitations?.length ? (
                  <StatusBanner tone="info">
                    使用边界与限制：{search.latestQuery.limitations.join('；')}
                  </StatusBanner>
                ) : null}
              </>
            ) : (
              <StateView variant="empty" title="尚未查询">
                <p>选择参数生成数据快照后，可一键带入 Harness Agent 继续研究。</p>
              </StateView>
            )}
          </section>
        </div>
      </GlassModal>
    </section>
  );
}

export function IntelResearchWorkspace({ props }: { props: IntelWorkspaceProps }) {
  return <SearchWorkspaceView props={props} />;
}
