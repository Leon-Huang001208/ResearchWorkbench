import { useEffect, useMemo, useRef, useState } from 'react';
import { Button, RefreshButton, StatusBanner } from './components';
import { ShellIcon } from './icons';
import type { IntelWorkspaceProps } from './workspace-types';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { handoffToFinGPT } from './intel/intel-handoffs';
import { IntelNavStrip } from './intel/intel-shared';
import {
  EMPTY_RESEARCH_COUNTS,
  RESEARCH_RAIL_TAB_KEYS,
  buildBatchCompareHarnessPrompt,
  buildDocRailGroups,
  buildQuickPortfolioAssets,
  filterResearchDocs,
  formatDocDate,
  formatSyncClock,
  isTickerLike,
  mergeStableResearchCounts,
  parseResearchHashParams,
  type ResearchChartItem,
  type ResearchChartsPayload,
  type ResearchDocDetail,
  type ResearchDocItem,
  type ResearchDocqaTurn,
  type ResearchDocsCounts,
  type ResearchDocsPayload,
  type ResearchExcelFeedback,
  type ResearchRailTab,
  type ResearchReportSubFilter,
} from './intel/research/research-types';
import {
  askResearchDocQaApi,
  downloadChartExcelFile,
  fetchOverseasDocsApi,
  fetchQuantDocsApi,
  fetchResearchChartsApi,
  fetchResearchDocDetailApi,
  fetchResearchDocsApi,
} from './intel/research/research-api';
import { ResearchLeftRail } from './intel/research/ResearchLeftRail';
import { ResearchFilterPopover } from './intel/research/ResearchFilterPopover';
import { ResearchChartsPanel } from './intel/research/ResearchChartsPanel';
import { ResearchDocListPane } from './intel/research/ResearchDocListPane';
import { ResearchReaderPane } from './intel/research/ResearchReaderPane';
import { ResearchSnapshotModal } from './intel/research/ResearchSnapshotModal';
import './styles/intel-research.css';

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
  const [stableCounts, setStableCounts] = useState<ResearchDocsCounts>(EMPTY_RESEARCH_COUNTS);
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

  const [docqaOpen, setDocqaOpen] = useState(false);
  const [docqaInput, setDocqaInput] = useState('');
  const [docqaLoading, setDocqaLoading] = useState(false);
  const [docqaError, setDocqaError] = useState<string | null>(null);
  const [docqaHistory, setDocqaHistory] = useState<ResearchDocqaTurn[]>([]);

  // Phase 2: Research chart semantic search & gallery state
  const [chartQuery, setChartQuery] = useState('AI算力');
  const [chartsData, setChartsData] = useState<ResearchChartsPayload | null>(null);
  const [chartsLoading, setChartsLoading] = useState(false);
  const [chartsError, setChartsError] = useState<string | null>(null);
  const [selectedChartId, setSelectedChartId] = useState<string | null>(null);
  const [chartLightboxOpen, setChartLightboxOpen] = useState(false);
  const [excelDownloadingId, setExcelDownloadingId] = useState<string | null>(null);
  const [excelFeedback, setExcelFeedback] = useState<ResearchExcelFeedback | null>(null);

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
    docsAbortRef.current?.abort();
    const ctrl = new AbortController();
    docsAbortRef.current = ctrl;
    setDocsLoading(true);
    setDocsError(null);
    try {
      const payload = await fetchResearchDocsApi(
        {
          asset: targetAsset,
          query: targetQuery,
          tab: targetTab,
          negativeOnly: targetNeg,
          refresh: Boolean(opts?.refresh),
        },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      setDocsData(payload);
      if (payload.counts) {
        const isFilteredQuery = Boolean(targetAsset.trim() || targetQuery.trim() || targetNeg);
        if (targetTab === 'all' && !isFilteredQuery) {
          setStableCounts(payload.counts);
        } else if (!isFilteredQuery) {
          setStableCounts((prev) => mergeStableResearchCounts(prev, payload.counts, targetTab));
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
    quantAbortRef.current?.abort();
    const ctrl = new AbortController();
    quantAbortRef.current = ctrl;
    setQuantLoading(true);
    setQuantError(null);
    try {
      const payload = await fetchQuantDocsApi(
        { query: q, sortBy, refresh: Boolean(opts?.refresh) },
        ctrl.signal,
      );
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
    overseasAbortRef.current?.abort();
    const ctrl = new AbortController();
    overseasAbortRef.current = ctrl;
    setOverseasLoading(true);
    setOverseasError(null);
    try {
      const payload = await fetchOverseasDocsApi(
        { asset: targetAsset, query: q, refresh: Boolean(opts?.refresh) },
        ctrl.signal,
      );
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
    chartsAbortRef.current?.abort();
    const ctrl = new AbortController();
    chartsAbortRef.current = ctrl;
    setChartsLoading(true);
    setChartsError(null);
    setExcelFeedback(null);
    try {
      const payload = await fetchResearchChartsApi(rawQ, refresh, ctrl.signal);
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
    () =>
      selectedChartId
        ? chartItems.find((c) => c.pic_id === selectedChartId) || chartItems[0] || null
        : chartItems[0] || null,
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
      const downloadName = await downloadChartExcelFile(chart);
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
    fetchResearchDocDetailApi(selectedDoc.detail_kind, selectedDoc.detail_id, ctrl.signal)
      .then((detail) => {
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

  const filteredDocs = useMemo(
    () =>
      filterResearchDocs({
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
      }),
    [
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
    ],
  );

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
      setActiveTab(upper.endsWith('.US') ? 'transcript' : 'all');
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
      const answer = await askResearchDocQaApi(attachId, q);
      setDocqaHistory((prev) => [...prev, { question: q, answer }]);
    } catch (err) {
      setDocqaError(err instanceof Error ? err.message : '研报问答请求失败，请稍后重试。');
    } finally {
      setDocqaLoading(false);
    }
  };

  const docRailGroups = buildDocRailGroups({
    counts,
    quantData,
    overseasData,
    chartsData,
  });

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
  const quickPortfolioAssets = useMemo(
    () => buildQuickPortfolioAssets(docsData),
    [docsData],
  );
  const quickAssetCodes = new Set([...quickPortfolioAssets.map((w) => w.asset), 'NVDA.US']);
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

  const retryActiveFeed = () => {
    if (activeTab === 'quant') {
      void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: true });
    } else if (activeTab === 'overseas') {
      void loadOverseasDocs({ asset: overseasAsset, query: overseasQuery, refresh: true });
    } else {
      void loadResearchDocs({ asset: activeAsset, refresh: true });
    }
  };

  return (
    <section className="intel-page workbench-search-page rwb-res-page" data-workbench-search="true">
      <IntelNavStrip tabs={props.navTabs} />

      <div className="rwb-wl-subnav rwb-res-subnav rwb-res-topbar-row">
        <div className="rwb-res-topbar-search-wrap">
          <div className="rwb-res-search-shell">
            <ShellIcon name="search" className="rwb-res-search-icon" />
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
          <ResearchFilterPopover
            filterOpen={filterOpen}
            filterPopoverRef={filterPopoverRef}
            activeTab={activeTab}
            activeFilterCount={activeFilterCount}
            onToggleOpen={() => setFilterOpen((v) => !v)}
            onResetActiveTabFilters={resetActiveTabFilters}
            onOpenSnapshot={() => {
              setFilterOpen(false);
              setShowAdvancedSnapshot(true);
            }}
            chartQuery={chartQuery}
            chartCount={chartItems.length}
            onSelectChartPreset={(topic) => {
              setChartQuery(topic);
              setKeyword(topic);
            }}
            quantQuery={quantQuery}
            quantSortBy={quantSortBy}
            quantChannel={quantChannel}
            quantData={quantData}
            onQuantSortChange={setQuantSortBy}
            onToggleQuantPreset={(topic) => {
              if (quantQuery === topic) {
                setQuantQuery('');
                setKeyword('');
              } else {
                setQuantQuery(topic);
                setKeyword(topic);
              }
            }}
            onToggleQuantChannel={(ch) => setQuantChannel((prev) => (prev === ch ? 'all' : ch))}
            overseasAsset={overseasAsset}
            overseasChannel={overseasChannel}
            overseasData={overseasData}
            onToggleOverseasTicker={(asset) => {
              setOverseasQuery('');
              setOverseasChannel('all');
              setOverseasAsset((prev) => (prev === asset ? '' : asset));
            }}
            onToggleOverseasChannel={(ch) =>
              setOverseasChannel((prev) => (prev === ch ? 'all' : ch))
            }
            dateRange={dateRange}
            deepOnly={deepOnly}
            negativeOnly={negativeOnly}
            reportSubFilter={reportSubFilter}
            sourceChannel={sourceChannel}
            availableChannels={availableChannels}
            serverQuery={serverQuery}
            activeAsset={activeAsset}
            showCustomAssetPill={showCustomAssetPill}
            quickPortfolioAssets={quickPortfolioAssets}
            filteredDocCount={filteredDocs.length}
            syncClockLabel={syncClockLabel}
            onDateRangeChange={setDateRange}
            onDeepOnlyChange={setDeepOnly}
            onNegativeOnlyChange={setNegativeOnly}
            onReportSubFilterChange={setReportSubFilter}
            onSourceChannelChange={setSourceChannel}
            onClearServerQuery={() => {
              setServerQuery('');
              setKeyword('');
            }}
            onClearActiveAsset={() => setActiveAsset('')}
            onTriggerQuickAsset={(asset) => triggerQuickAsset(asset, 'all')}
          />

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
        <ResearchLeftRail
          groups={docRailGroups}
          activeTab={activeTab}
          onSelectTab={(tab) => {
            setActiveTab(tab);
            if (tab === 'charts' && serverQuery && chartQuery === 'AI算力') {
              setChartQuery(serverQuery);
            }
            if (tab === 'quant' || tab === 'overseas') {
              setSelectedDocId(null);
            }
          }}
        />

        <div className="rwb-res-main">
          {activeFeedError && allItems.length > 0 ? (
            <StatusBanner
              tone="danger"
              actions={
                <Button variant="secondary" size="sm" onClick={retryActiveFeed}>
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
            <ResearchChartsPanel
              chartsData={chartsData}
              chartsLoading={chartsLoading}
              chartsError={chartsError}
              chartItems={chartItems}
              selectedChart={selectedChart}
              selectedChartIndex={selectedChartIndex}
              chartLightboxOpen={chartLightboxOpen}
              excelDownloadingId={excelDownloadingId}
              excelFeedback={excelFeedback}
              onSelectChart={(picId) => {
                setSelectedChartId(picId);
                setExcelFeedback(null);
              }}
              onStepChart={stepSelectedChart}
              onRetry={() => void loadResearchCharts(chartQuery, true)}
              onResetDefaultTopic={() => {
                setChartQuery('AI算力');
                setKeyword('');
              }}
              onSetLightboxOpen={setChartLightboxOpen}
              onDownloadExcel={(chart) => void handleDownloadChartExcel(chart)}
              onOpenSourceReport={handleOpenChartSourceReport}
            />
          ) : (
            <div className="rwb-res-split">
              <ResearchDocListPane
                activeTab={activeTab}
                activeFeedData={activeFeedData}
                activeFeedLoading={activeFeedLoading}
                activeFeedError={activeFeedError}
                allItemsCount={allItems.length}
                filteredDocs={filteredDocs}
                selectedDocId={selectedDocId}
                compareIds={compareIds}
                hasActiveFilters={hasActiveFilters}
                onSelectDoc={setSelectedDocId}
                onToggleCompare={toggleCompare}
                onBatchCompare={handleBatchCompare}
                onClearBasket={clearCompareBasket}
                onRetryFeed={retryActiveFeed}
                onTriggerQuickAsset={triggerQuickAsset}
                onResetAllFilters={resetAllFilters}
              />

              <ResearchReaderPane
                selectedDoc={selectedDoc}
                selectedIndex={selectedIndex}
                filteredDocsCount={filteredDocs.length}
                featuredDocs={featuredDocs}
                activeFeedLoading={activeFeedLoading}
                hasActiveFeedData={Boolean(activeFeedData)}
                activeDetail={activeDetail}
                detailLoading={detailLoading}
                copiedDocId={copiedDocId}
                readerScrollRef={readerScrollRef}
                docqaOpen={docqaOpen}
                docqaInput={docqaInput}
                docqaLoading={docqaLoading}
                docqaError={docqaError}
                docqaHistory={docqaHistory}
                onSelectDoc={setSelectedDocId}
                onStepDoc={stepSelectedDoc}
                onToggleDocqa={() => setDocqaOpen((v) => !v)}
                onDocqaInputChange={setDocqaInput}
                onAskDocqa={(attachId, q) => void handleAskDocqa(attachId, q)}
                onCopySummary={handleCopyDocSummary}
              />
            </div>
          )}
        </div>
      </div>

      <ResearchSnapshotModal
        open={showAdvancedSnapshot}
        search={search}
        loading={props.loading}
        busy={props.busy}
        canHandoff={canHandoff}
        selectedSource={selectedSource}
        queryText={queryText}
        limitValue={limitValue}
        onClose={() => setShowAdvancedSnapshot(false)}
        onRefresh={props.onRefresh}
        onHandoff={() => props.onSearchHandoff?.('fingpt')}
        onSourceChange={setSelectedSource}
        onQueryChange={setQueryText}
        onLimitChange={setLimitValue}
        onSubmit={() =>
          props.onSearchSubmit?.({
            source: selectedSource,
            query: queryText,
            limit: Number(limitValue) || 20,
          })
        }
      />
    </section>
  );
}

export function IntelResearchWorkspace({ props }: { props: IntelWorkspaceProps }) {
  return <SearchWorkspaceView props={props} />;
}
