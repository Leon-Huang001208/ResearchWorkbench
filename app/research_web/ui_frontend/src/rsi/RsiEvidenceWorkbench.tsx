import { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, SegmentedControl, Select, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import { request } from '../ResearchDrafts';
import { sanitizeHref } from '../workspace-utils';
import '../styles/rsi-workbench-m2m4.css';
import '../styles/rsi-evidence-polish.css';

export type EvidenceVerificationDecision = 'pending' | 'confirmed' | 'rejected' | 'uncertain';
export type EvidenceFilterStatus = 'all' | EvidenceVerificationDecision;
export type EvidenceChecklistTab = 'key' | 'pending' | 'confirmed' | 'flagged' | 'all';
export type EvidenceReaderMode = 'pdf' | 'text';

export interface RsiEvidenceRatio {
  numerator: number;
  denominator: number | null;
  unit?: string;
  pages?: number | null;
  addressed?: number;
  missing?: number[];
}

export interface RsiEvidenceItem {
  id: string;
  page: number;
  locator: string;
  quote: string;
  kind: string;
  key: boolean;
  rule: string;
  offset?: number;
  inputs?: string;
  dependencies?: string;
  method?: string;
  verification?: {
    decision: string;
    reason?: string;
    actor?: string | null;
    at?: string | null;
  };
}

export interface RsiPagePayload {
  page: number;
  source_id: string;
  version: string;
  text: string;
}

export type EvidenceRequestFn = <T>(
  path: string,
  signal: AbortSignal,
  body?: object,
  method?: string,
) => Promise<T>;

export interface RsiEvidenceWorkbenchProps {
  draftId: string;
  /** Base RSI endpoint relative to /api/research/research-drafts; defaults to `/${encodeURIComponent(draftId)}/rsi`. */
  apiBasePath?: string;
  items: readonly RsiEvidenceItem[];
  coverage?: RsiEvidenceRatio;
  keyVerification?: RsiEvidenceRatio;
  pageCount?: number | null;
  rawPdfHref?: string;
  /** Clean human-readable report title for alt text & accessibility. */
  sourceTitle?: string;
  canVerify?: boolean;
  /** Optional scope guard; defaults to always true. */
  current?: () => boolean;
  onDenied?: () => void;
  onQuickVerify?: (
    itemId: string,
    decision: 'confirmed' | 'rejected' | 'uncertain',
    reason: string,
  ) => Promise<void> | void;
  /** Optional initial page to read (defaults to first item's page or 1). */
  initialPage?: number;
  /** Optional preloaded page payload for SSR/unit tests without waiting on fetch. */
  initialPageData?: RsiPagePayload | null;
  /** Optional transport override for isolated tests. */
  requestImpl?: EvidenceRequestFn;
}

export interface RatioDisplayModel {
  percent: number | null;
  label: string;
  fraction: string;
  unknownDenominator: boolean;
}

export interface EvidenceKindMeta {
  label: string;
  displayLabel: string;
  icon: string;
  priority: number;
}

const DECISION_META: Record<EvidenceVerificationDecision, { label: string; tone: Tone }> = {
  pending: { label: '待核验', tone: 'neutral' },
  confirmed: { label: '已确认', tone: 'success' },
  uncertain: { label: '有疑问', tone: 'warning' },
  rejected: { label: '不符', tone: 'danger' },
};

const KIND_META: Record<string, EvidenceKindMeta> = {
  rule: { label: '策略规则', displayLabel: '策略规则', icon: 'listChecks', priority: 1 },
  formula: { label: '公式', displayLabel: '计算公式', icon: 'code', priority: 1 },
  parameter: { label: '策略参数', displayLabel: '策略参数', icon: 'sliders', priority: 1 },
  table: { label: '表格', displayLabel: '数据表', icon: 'table', priority: 2 },
  chart: { label: '图表结论', displayLabel: '图表结论', icon: 'chart', priority: 2 },
  clause: { label: '口径条款', displayLabel: '口径条款', icon: 'listChecks', priority: 2 },
  definition: { label: '指标定义', displayLabel: '指标定义', icon: 'gauge', priority: 2 },
  metric: { label: '指标定义', displayLabel: '指标定义', icon: 'gauge', priority: 2 },
  assumption: { label: '前提假设', displayLabel: '前提假设', icon: 'info', priority: 3 },
  text: { label: '正文要点', displayLabel: '正文要点', icon: 'document', priority: 3 },
  citation: { label: '引文', displayLabel: '来源引用', icon: 'book', priority: 4 },
  reference: { label: '来源引用', displayLabel: '来源引用', icon: 'book', priority: 4 },
  footnote: { label: '表注', displayLabel: '表注说明', icon: 'info', priority: 5 },
};

const FALLBACK_KIND_META: EvidenceKindMeta = {
  label: '原文要点',
  displayLabel: '原文要点',
  icon: 'document',
  priority: 4,
};

const PDF_ZOOM_MIN = 80;
const PDF_ZOOM_MAX = 200;
const PDF_ZOOM_STEP = 20;
const INSTANT_CONFIRM_REASON = '已对照原页核验确认';

export function cleanReportDisplayTitle(rawTitle?: string | null): string {
  const trimmed = String(rawTitle || '').trim();
  if (!trimmed) return '';
  let text = trimmed.replace(/\.pdf$/i, '');
  text = text.replace(/^(?:\d{8}|\d{4}-\d{2}-\d{2})[\s_-]+/, '');
  const parts = text
    .split('_')
    .map((part) => part.trim())
    .filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0]} · ${parts.slice(1).join(' ')}`;
  }
  return text.trim() || trimmed;
}

export function clampPdfZoom(zoom: number): number {
  if (!Number.isFinite(zoom)) return 100;
  const snapped = Math.round(zoom / PDF_ZOOM_STEP) * PDF_ZOOM_STEP;
  return Math.min(PDF_ZOOM_MAX, Math.max(PDF_ZOOM_MIN, snapped));
}

export function buildPdfPageImageSrc(basePath: string, page: number): string {
  const normalizedBase = basePath.startsWith('/') ? basePath : `/${basePath}`;
  const safePage = Number.isInteger(page) && page >= 1 ? page : 1;
  return `/api/research/research-drafts${normalizedBase}/pages/${safePage}/image`;
}

export function normalizeVerificationStatus(decision?: string | null): EvidenceVerificationDecision {
  if (decision === 'confirmed' || decision === 'rejected' || decision === 'uncertain') {
    return decision;
  }
  return 'pending';
}

export function evidenceKindMeta(kind: string): EvidenceKindMeta {
  const normalized = String(kind || '').trim().toLowerCase();
  return KIND_META[normalized] || FALLBACK_KIND_META;
}

export function computeRatioDisplay(ratio?: RsiEvidenceRatio | null, fallbackUnit = '项'): RatioDisplayModel {
  const numerator = typeof ratio?.numerator === 'number' && Number.isFinite(ratio.numerator) ? ratio.numerator : 0;
  const denominator =
    typeof ratio?.denominator === 'number' && Number.isFinite(ratio.denominator) && ratio.denominator > 0
      ? ratio.denominator
      : null;
  const unit = ratio?.unit || fallbackUnit;
  if (denominator === null) {
    return {
      percent: null,
      label: '分母未知',
      fraction: `${numerator.toLocaleString('en-US')} / 分母未知`,
      unknownDenominator: true,
    };
  }
  const pct = Math.min(100, Math.max(0, (numerator / denominator) * 100));
  return {
    percent: pct,
    label: `${pct.toFixed(1)}%`,
    fraction: `${numerator.toLocaleString('en-US')} / ${denominator.toLocaleString('en-US')} ${unit}`,
    unknownDenominator: false,
  };
}

export function formatPageRanges(pages: readonly number[]): string {
  const unique = Array.from(
    new Set(
      pages.filter((n) => typeof n === 'number' && Number.isInteger(n) && n > 0),
    ),
  ).sort((a, b) => a - b);

  if (unique.length === 0) return '';
  if (unique.length === 1) return `第 ${unique[0]} 页`;

  const runs: Array<[number, number]> = [];
  let start = unique[0];
  let end = unique[0];
  for (let i = 1; i < unique.length; i += 1) {
    if (unique[i] === end + 1) {
      end = unique[i];
    } else {
      runs.push([start, end]);
      start = unique[i];
      end = unique[i];
    }
  }
  runs.push([start, end]);

  const text = runs.map(([s, e]) => (s === e ? `${s}` : `${s}–${e}`)).join('、');
  return `第 ${text} 页（共 ${unique.length} 页）`;
}

export function isLowPriorityNoiseItem(item: RsiEvidenceItem): boolean {
  const combined = `${item.locator || ''} ${item.quote || ''}`;
  if (/Table_PageText|\[T[^\]]*a[^\]]*b[^\]]*l[^\]]*e/i.test(combined)) return true;
  if (!item.key && !(item.rule || '').trim()) return true;
  return false;
}

export function sortEvidenceForResearcher(items: readonly RsiEvidenceItem[]): RsiEvidenceItem[] {
  return items
    .map((item, idx) => ({ item, idx }))
    .sort((a, b) => {
      if (Boolean(a.item.key) !== Boolean(b.item.key)) {
        return a.item.key ? -1 : 1;
      }
      const noiseA = isLowPriorityNoiseItem(a.item);
      const noiseB = isLowPriorityNoiseItem(b.item);
      if (noiseA !== noiseB) {
        return noiseA ? 1 : -1;
      }
      const prioA = evidenceKindMeta(a.item.kind).priority;
      const prioB = evidenceKindMeta(b.item.kind).priority;
      if (prioA !== prioB) {
        return prioA - prioB;
      }
      const pageA = Number.isFinite(a.item.page) ? a.item.page : 0;
      const pageB = Number.isFinite(b.item.page) ? b.item.page : 0;
      if (pageA !== pageB) {
        return pageA - pageB;
      }
      return a.idx - b.idx;
    })
    .map(({ item }) => item);
}

export function buildPdfPageSrc(href: string, page: number): string {
  const base = href.split('#')[0];
  const safePage = Number.isInteger(page) && page >= 1 ? page : 1;
  return `${base}#page=${safePage}&view=FitH`;
}

export function filterEvidenceItems(
  items: readonly RsiEvidenceItem[],
  status: EvidenceFilterStatus,
): RsiEvidenceItem[] {
  if (status === 'all') return [...items];
  return items.filter((item) => normalizeVerificationStatus(item.verification?.decision) === status);
}

export function filterEvidenceByTab(
  items: readonly RsiEvidenceItem[],
  tab: EvidenceChecklistTab,
): RsiEvidenceItem[] {
  if (tab === 'all') return [...items];
  if (tab === 'key') return items.filter((item) => item.key);
  if (tab === 'flagged') {
    return items.filter((item) => {
      const s = normalizeVerificationStatus(item.verification?.decision);
      return s === 'uncertain' || s === 'rejected';
    });
  }
  return filterEvidenceItems(items, tab);
}

export function splitQuoteHighlight(
  text: string,
  quote: string,
): { found: boolean; before: string; match: string; after: string } {
  if (!quote) {
    return { found: false, before: text, match: '', after: '' };
  }
  const idx = text.indexOf(quote);
  if (idx < 0) {
    return { found: false, before: text, match: '', after: '' };
  }
  return {
    found: true,
    before: text.slice(0, idx),
    match: text.slice(idx, idx + quote.length),
    after: text.slice(idx + quote.length),
  };
}

export function RsiEvidenceWorkbench({
  draftId,
  apiBasePath,
  items,
  coverage,
  keyVerification,
  pageCount,
  rawPdfHref,
  sourceTitle,
  canVerify = true,
  current = () => true,
  onDenied,
  onQuickVerify,
  initialPage,
  initialPageData = null,
  requestImpl = request,
}: RsiEvidenceWorkbenchProps) {
  const basePath = apiBasePath || `/${encodeURIComponent(draftId)}/rsi`;
  const safePdfHref = useMemo(() => sanitizeHref(rawPdfHref), [rawPdfHref]);
  const sortedItems = useMemo(() => sortEvidenceForResearcher(items), [items]);
  const keyItemCount = useMemo(() => items.filter((item) => item.key).length, [items]);

  const resolvedPageCount = useMemo(() => {
    if (typeof pageCount === 'number' && pageCount > 0) return pageCount;
    if (typeof coverage?.pages === 'number' && coverage.pages > 0) return coverage.pages;
    const maxItemPage = items.reduce((max, item) => Math.max(max, item.page || 0), 0);
    return maxItemPage > 0 ? maxItemPage : null;
  }, [pageCount, coverage?.pages, items]);

  const defaultPage = initialPage && initialPage >= 1 ? initialPage : sortedItems[0]?.page || 1;
  const [currentPage, setCurrentPage] = useState<number>(defaultPage);
  const [pageData, setPageData] = useState<RsiPagePayload | null>(initialPageData);
  const [pageLoading, setPageLoading] = useState(false);
  const [pageError, setPageError] = useState<{ permission: boolean; message: string } | null>(null);
  const [activeItemId, setActiveItemId] = useState<string>('');
  const [activeLocator, setActiveLocator] = useState<string>('');
  const [activeQuote, setActiveQuote] = useState<string>('');
  const [readerMode, setReaderMode] = useState<EvidenceReaderMode>(() =>
    safePdfHref && !initialPageData ? 'pdf' : 'text',
  );
  const [pdfZoom, setPdfZoom] = useState<number>(100);
  const [imageFailed, setImageFailed] = useState<boolean>(false);
  const userPickedReaderMode = useRef(false);
  const [activeTab, setActiveTab] = useState<EvidenceChecklistTab>(() =>
    keyItemCount > 0 ? 'key' : 'all',
  );
  const userPickedTab = useRef(false);
  const [expandedQuotes, setExpandedQuotes] = useState<Record<string, boolean>>({});
  const [confirmingItemId, setConfirmingItemId] = useState<string>('');
  const [verifyTarget, setVerifyTarget] = useState<{
    itemId: string;
    decision: 'confirmed' | 'rejected' | 'uncertain';
  } | null>(null);
  const [verifyReason, setVerifyReason] = useState('');
  const [verifyPending, setVerifyPending] = useState(false);
  const [verifyError, setVerifyError] = useState('');
  const activeFetch = useRef<AbortController | null>(null);

  useEffect(() => () => activeFetch.current?.abort(), []);

  useEffect(() => {
    setImageFailed(false);
    if (!safePdfHref) {
      setReaderMode('text');
      return;
    }
    if (!initialPageData && !userPickedReaderMode.current) {
      setReaderMode('pdf');
    }
  }, [safePdfHref, initialPageData]);

  useEffect(() => {
    if (keyItemCount === 0 && activeTab === 'key') {
      setActiveTab('all');
      return;
    }
    if (keyItemCount > 0 && !userPickedTab.current) {
      setActiveTab('key');
    }
  }, [keyItemCount, activeTab]);

  async function fetchPage(targetPage: number, nextItem?: RsiEvidenceItem) {
    if (!Number.isInteger(targetPage) || targetPage < 1 || !current()) return;
    activeFetch.current?.abort();
    const controller = (activeFetch.current = new AbortController());
    setCurrentPage(targetPage);
    setImageFailed(false);
    setPageLoading(true);
    setPageError(null);
    if (nextItem) {
      setActiveItemId(nextItem.id);
      setActiveLocator(nextItem.locator);
      setActiveQuote(nextItem.quote);
    } else {
      setActiveItemId('');
      setActiveLocator('');
      setActiveQuote('');
    }
    try {
      const response = await requestImpl<RsiPagePayload>(
        `${basePath}/pages/${targetPage}`,
        controller.signal,
      );
      if (controller.signal.aborted || !current()) return;
      setPageData(response);
    } catch (err) {
      if (controller.signal.aborted || !current()) return;
      const { status, message } = (err ?? {}) as { status?: number; message?: string };
      if (status === 401 || status === 403) {
        onDenied?.();
        setPageError({
          permission: true,
          message: message || '当前账号无权读取该原件页面，请确认材料授权。',
        });
      } else {
        setPageError({
          permission: false,
          message: message || `第 ${targetPage} 页暂不可读，请核对原件与页码范围。`,
        });
      }
    } finally {
      if (activeFetch.current === controller) activeFetch.current = null;
      if (!controller.signal.aborted && current()) setPageLoading(false);
    }
  }

  useEffect(() => {
    if (initialPageData) return;
    if (!draftId) return;
    void fetchPage(defaultPage);
  }, [draftId, basePath]);

  const tabCounts = useMemo(() => {
    let pending = 0;
    let confirmed = 0;
    let flagged = 0;
    for (const item of sortedItems) {
      const s = normalizeVerificationStatus(item.verification?.decision);
      if (s === 'pending') pending += 1;
      else if (s === 'confirmed') confirmed += 1;
      else flagged += 1;
    }
    return {
      key: keyItemCount,
      pending,
      confirmed,
      flagged,
      all: sortedItems.length,
    };
  }, [sortedItems, keyItemCount]);

  const filteredItems = useMemo(
    () => filterEvidenceByTab(sortedItems, activeTab),
    [sortedItems, activeTab],
  );

  const coverageModel = useMemo(() => computeRatioDisplay(coverage, '非空白字符'), [coverage]);
  const keyModel = useMemo(() => computeRatioDisplay(keyVerification, '项'), [keyVerification]);
  const missingRangesText = useMemo(
    () => (coverage?.missing?.length ? formatPageRanges(coverage.missing) : ''),
    [coverage?.missing],
  );
  const addressedPagesText = useMemo(() => {
    if (typeof coverage?.pages === 'number' && coverage.pages > 0) {
      const addressed =
        typeof coverage.addressed === 'number'
          ? coverage.addressed
          : Array.isArray(coverage.missing)
            ? Math.max(0, coverage.pages - coverage.missing.length)
            : null;
      if (addressed !== null) {
        return `${addressed} / ${coverage.pages} 页`;
      }
    }
    return coverageModel.fraction;
  }, [coverage?.pages, coverage?.addressed, coverage?.missing, coverageModel.fraction]);

  const confirmedKeyFraction = useMemo(() => {
    if (!keyModel.unknownDenominator && typeof keyVerification?.denominator === 'number') {
      const confirmed =
        typeof keyVerification.numerator === 'number' && Number.isFinite(keyVerification.numerator)
          ? keyVerification.numerator
          : 0;
      return `${confirmed} / ${keyVerification.denominator}`;
    }
    const confirmedNow = sortedItems.filter(
      (i) => i.key && normalizeVerificationStatus(i.verification?.decision) === 'confirmed',
    ).length;
    return `${confirmedNow} / ${keyItemCount || sortedItems.length}`;
  }, [keyModel.unknownDenominator, keyVerification?.numerator, keyVerification?.denominator, sortedItems, keyItemCount]);

  const coverageTooltip = useMemo(() => {
    const parts = [`原文覆盖率 ${coverageModel.label}（${coverageModel.fraction}）`];
    if (missingRangesText) parts.push(`未读 ${missingRangesText}`);
    return parts.join(' · ');
  }, [coverageModel.label, coverageModel.fraction, missingRangesText]);

  const keyTooltip = useMemo(
    () => `关键项人工核验率 ${keyModel.label}（${confirmedKeyFraction}）`,
    [keyModel.label, confirmedKeyFraction],
  );

  const highlight = useMemo(
    () => splitQuoteHighlight(pageData?.text || '', activeQuote),
    [pageData?.text, activeQuote],
  );

  const effectiveReaderMode: EvidenceReaderMode = safePdfHref && !imageFailed ? readerMode : 'text';
  const pdfFrameSrc = useMemo(
    () => (safePdfHref ? buildPdfPageSrc(safePdfHref, currentPage) : ''),
    [safePdfHref, currentPage],
  );
  const pdfPageImageSrc = useMemo(
    () => buildPdfPageImageSrc(basePath, currentPage),
    [basePath, currentPage],
  );
  const displaySourceTitle = cleanReportDisplayTitle(sourceTitle) || '研报原件';

  const selectablePages = useMemo(() => {
    if (!resolvedPageCount || resolvedPageCount > 200) return null;
    return Array.from({ length: resolvedPageCount }, (_, idx) => idx + 1);
  }, [resolvedPageCount]);

  const tabOptions = useMemo(() => {
    const opts: Array<{ value: string; label: string; badge: number }> = [];
    if (keyItemCount > 0) opts.push({ value: 'key', label: '核心', badge: tabCounts.key });
    opts.push(
      { value: 'pending', label: '待核验', badge: tabCounts.pending },
      { value: 'confirmed', label: '已确认', badge: tabCounts.confirmed },
      { value: 'flagged', label: '疑点', badge: tabCounts.flagged },
      { value: 'all', label: '全部', badge: tabCounts.all },
    );
    return opts;
  }, [keyItemCount, tabCounts]);

  function toggleQuoteExpanded(itemId: string) {
    setExpandedQuotes((prev) => ({ ...prev, [itemId]: !prev[itemId] }));
  }

  async function handleInstantConfirm(itemId: string) {
    if (!onQuickVerify || verifyPending) return;
    setVerifyPending(true);
    setConfirmingItemId(itemId);
    setVerifyError('');
    setVerifyTarget(null);
    try {
      await onQuickVerify(itemId, 'confirmed', INSTANT_CONFIRM_REASON);
    } catch (err) {
      const message = (err as { message?: string } | undefined)?.message;
      setVerifyError(message || '确认核验失败，请重试。');
    } finally {
      setVerifyPending(false);
      setConfirmingItemId('');
    }
  }

  async function submitQuickVerify() {
    if (!verifyTarget || !onQuickVerify || verifyPending) return;
    const trimmed = verifyReason.trim();
    if (!trimmed) {
      setVerifyError('请填写疑点或不符说明，不得留空提交。');
      return;
    }
    setVerifyPending(true);
    setVerifyError('');
    try {
      await onQuickVerify(verifyTarget.itemId, verifyTarget.decision, trimmed);
      setVerifyTarget(null);
      setVerifyReason('');
    } catch (err) {
      const message = (err as { message?: string } | undefined)?.message;
      setVerifyError(message || '提交核验说明失败，请核对后重试。');
    } finally {
      setVerifyPending(false);
    }
  }

  return (
    <section
      className="rsi-m2-section"
      aria-label="M2-A 原文对照核验工作台"
      data-rsi-evidence-workbench={draftId}
    >
      <div className="rsi-evidence-split rsi-evidence-split-v2">
        {/* Left Pane: Full-Width Crisp Paper PDF Page Viewer (Zero Black Box) */}
        <div className="rsi-evidence-pane rsi-evidence-pane-left" data-rsi-evidence-left="">
          <div className="rsi-page-toolbar rsi-page-toolbar-compact">
            <div className="rsi-page-stepper">
              <Button
                size="sm"
                variant="ghost"
                disabled={currentPage <= 1 || pageLoading}
                aria-label="上一页"
                data-tooltip="上一页"
                data-rsi-page-prev=""
                onClick={() => void fetchPage(currentPage - 1)}
              >
                <ShellIcon name="chevronLeft" className="ui-icon" />
              </Button>
              {selectablePages ? (
                <Select
                  aria-label="选择原文页码"
                  className="rsi-page-select"
                  value={String(currentPage)}
                  disabled={pageLoading}
                  data-rsi-page-select=""
                  onChange={(event) => void fetchPage(Number(event.currentTarget.value))}
                >
                  {selectablePages.map((num) => (
                    <option key={num} value={String(num)}>
                      第 {num} / {resolvedPageCount} 页
                    </option>
                  ))}
                </Select>
              ) : (
                <input
                  type="number"
                  min={1}
                  max={resolvedPageCount ?? undefined}
                  aria-label="输入原文页码"
                  className="rsi-page-jump-input"
                  value={currentPage}
                  disabled={pageLoading}
                  data-rsi-page-input=""
                  onChange={(event) => {
                    const num = Number(event.currentTarget.value);
                    if (Number.isInteger(num) && num >= 1) void fetchPage(num);
                  }}
                />
              )}
              <Button
                size="sm"
                variant="ghost"
                disabled={(resolvedPageCount !== null && currentPage >= resolvedPageCount) || pageLoading}
                aria-label="下一页"
                data-tooltip="下一页"
                data-rsi-page-next=""
                onClick={() => void fetchPage(currentPage + 1)}
              >
                <ShellIcon name="chevronRight" className="ui-icon" />
              </Button>
            </div>

            {safePdfHref ? (
              <div className="rsi-page-toolbar-right">
                {effectiveReaderMode === 'pdf' ? (
                  <div className="rsi-pdf-zoom-group" role="group" aria-label="缩放研报页面" data-rsi-pdf-zoom="">
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={pdfZoom <= PDF_ZOOM_MIN}
                      aria-label="缩小"
                      data-tooltip="缩小 20%"
                      data-rsi-zoom-out=""
                      onClick={() => setPdfZoom((z) => clampPdfZoom(z - PDF_ZOOM_STEP))}
                    >
                      <ShellIcon name="minus" className="ui-icon" />
                    </Button>
                    <button
                      type="button"
                      className="rsi-pdf-zoom-readout rsi-m2-num-inline"
                      data-rsi-zoom-reset=""
                      data-tooltip="点击复位适宽 100%"
                      onClick={() => setPdfZoom(100)}
                    >
                      {pdfZoom === 100 ? '适宽' : `${pdfZoom}%`}
                    </button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={pdfZoom >= PDF_ZOOM_MAX}
                      aria-label="放大"
                      data-tooltip="放大 20%"
                      data-rsi-zoom-in=""
                      onClick={() => setPdfZoom((z) => clampPdfZoom(z + PDF_ZOOM_STEP))}
                    >
                      <ShellIcon name="plus" className="ui-icon" />
                    </Button>
                  </div>
                ) : null}

                <SegmentedControl
                  label="切换原文视图"
                  hideLegend
                  size="sm"
                  value={effectiveReaderMode}
                  onChange={(next) => {
                    userPickedReaderMode.current = true;
                    if (next === 'pdf') setImageFailed(false);
                    setReaderMode(next as EvidenceReaderMode);
                  }}
                  options={[
                    { value: 'pdf', label: '原页' },
                    { value: 'text', label: '文本' },
                  ]}
                />

                <a
                  className="rsi-pdf-raw-link"
                  href={pdfFrameSrc || safePdfHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="新窗口打开原件 PDF"
                  data-rsi-raw-pdf-link=""
                  data-tooltip="新窗口打开原件 PDF"
                >
                  <ShellIcon name="externalLink" className="ui-icon" />
                </a>
              </div>
            ) : null}
          </div>

          {pageError?.permission ? (
            <StatusBanner tone="danger" title="无权读取原件" data-rsi-page-permission-error="">
              {pageError.message}
            </StatusBanner>
          ) : effectiveReaderMode === 'pdf' && safePdfHref ? (
            <>
              {activeQuote ? (
                <div className="rsi-pdf-locate-bar" data-rsi-pdf-locate-bar="">
                  <div className="rsi-pdf-locate-copy">
                    <span className="rsi-m2-num-inline">P.{currentPage}</span>
                    {activeLocator ? (
                      <span
                        className="rsi-pdf-locate-locator rsi-m2-ellipsis"
                        data-tooltip={activeLocator}
                      >
                        {activeLocator}
                      </span>
                    ) : null}
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-rsi-switch-text-highlight=""
                    onClick={() => {
                      userPickedReaderMode.current = true;
                      setReaderMode('text');
                    }}
                  >
                    <ShellIcon name="eye" className="ui-icon" />
                    逐字高亮
                  </Button>
                </div>
              ) : null}
              <div className="rsi-pdf-canvas" data-rsi-pdf-canvas="">
                <img
                  key={pdfPageImageSrc}
                  className="rsi-pdf-page-image"
                  src={pdfPageImageSrc}
                  alt={`${displaySourceTitle} 第 ${currentPage} 页`}
                  data-rsi-pdf-page-img=""
                  style={{ width: `${pdfZoom}%` }}
                  onError={() => {
                    setImageFailed(true);
                    setReaderMode('text');
                  }}
                />
              </div>
            </>
          ) : pageLoading && !pageData ? (
            <StateView variant="loading" layout="detail" title="正在读取原文页面…" />
          ) : pageError ? (
            <StateView
              variant="error"
              title="原文页面读取失败"
              action={
                <Button size="sm" onClick={() => void fetchPage(currentPage)}>
                  重试
                </Button>
              }
            >
              {pageError.message}
            </StateView>
          ) : pageData && !pageData.text.trim() ? (
            <StateView variant="empty" title="本页未提取到正文文本">
              可能为扫描图页或空白页，请切换「PDF 原页」或打开原件人工核验。
            </StateView>
          ) : pageData ? (
            <>
              {activeQuote && !highlight.found ? (
                <StatusBanner tone="warning" data-rsi-quote-mismatch="">
                  本页未找到逐字引文，无法确认匹配，请核对页码或修订引文。
                </StatusBanner>
              ) : null}
              <div className="rsi-page-reader" data-rsi-page-text="">
                {highlight.found ? (
                  <>
                    {highlight.before}
                    <mark
                      data-rsi-quote-mark=""
                      ref={(node) => {
                        node?.scrollIntoView?.({ block: 'nearest' });
                      }}
                    >
                      {highlight.match}
                    </mark>
                    {highlight.after}
                  </>
                ) : (
                  pageData.text
                )}
              </div>
            </>
          ) : (
            <StateView variant="empty" title="选择页码或点击右侧页码定位原文">
              点击右侧条目中的页码标签即可在左侧即时跳转至对应 PDF 原页。
            </StateView>
          )}
        </div>

        {/* Right Pane: Compact 2-Line Researcher Header + High-Density Strategy Checklist */}
        <div className="rsi-evidence-pane rsi-evidence-pane-right" data-rsi-evidence-right="">
          <div className="rsi-checklist-header">
            <div className="rsi-checklist-summary" aria-label="核验进度概览">
              <span
                className="rsi-summary-metric"
                data-rsi-progress="coverage"
                aria-label="原文覆盖率"
                data-tooltip={coverageTooltip}
              >
                已读 <strong className="rsi-m2-num-inline">{addressedPagesText}</strong>
              </span>
              <span className="rsi-summary-sep" aria-hidden="true">·</span>
              <span className="rsi-summary-metric">
                <strong className="rsi-m2-num-inline">{keyItemCount || items.length}</strong> 条核心要点
              </span>
              <span className="rsi-summary-sep" aria-hidden="true">·</span>
              <span
                className="rsi-summary-metric"
                data-rsi-progress="key_verification"
                aria-label="关键项人工核验率"
                data-tooltip={keyTooltip}
              >
                已确认 <strong className="rsi-m2-num-inline">{confirmedKeyFraction}</strong>
              </span>
            </div>

            <div className="rsi-checklist-filter-bar" data-rsi-checklist-filter="">
              <SegmentedControl
                label="筛选核心要点与核验状态"
                hideLegend
                size="sm"
                value={activeTab}
                onChange={(next) => {
                  userPickedTab.current = true;
                  setActiveTab(next as EvidenceChecklistTab);
                }}
                options={tabOptions}
              />
            </div>
          </div>

          {verifyError && !verifyTarget ? (
            <StatusBanner tone="danger" onDismiss={() => setVerifyError('')}>
              {verifyError}
            </StatusBanner>
          ) : null}

          {!items.length ? (
            <StateView variant="empty" title="尚未解读研报原文">
              点击上方「AI 解读研报」开始自动提取，或在下方展开手工登记逐项录入。
            </StateView>
          ) : !filteredItems.length ? (
            <StateView
              variant="empty"
              title="当前筛选下无证据条目"
              action={
                <Button
                  size="sm"
                  onClick={() => {
                    userPickedTab.current = true;
                    setActiveTab('all');
                  }}
                >
                  查看全部
                </Button>
              }
            >
              切换上方筛选标签查看其余条目。
            </StateView>
          ) : (
            <div className="rsi-evidence-list rsi-evidence-list-v2" role="list" aria-label="结构化原文证据清单">
              {filteredItems.map((item) => {
                const status = normalizeVerificationStatus(item.verification?.decision);
                const statusMeta = DECISION_META[status];
                const kindMeta = evidenceKindMeta(item.kind);
                const isActive = activeItemId === item.id;
                const quoteMissing = item.offset === -1;
                const isVerifyingThis = verifyTarget?.itemId === item.id;
                const isConfirmingThis = confirmingItemId === item.id;
                const isConfirmed = status === 'confirmed';
                const quoteText = (item.quote || '').trim();
                const isQuoteExpanded = Boolean(expandedQuotes[item.id]);

                return (
                  <article
                    key={item.id}
                    role="listitem"
                    className="rsi-evidence-card rsi-evidence-card-compact"
                    data-rsi-evidence-item={item.id}
                    data-evidence-kind={item.kind}
                    data-evidence-status={status}
                    data-active={isActive ? 'true' : undefined}
                  >
                    {/* Row 1: Kind + Bold Clear Title + Clickable Page Pill + Status */}
                    <div className="rsi-evidence-card-head">
                      <div className="rsi-evidence-kind">
                        <span className="rsi-evidence-kind-tag">
                          <ShellIcon name={kindMeta.icon} className="ui-icon" />
                          <span>{kindMeta.displayLabel}</span>
                        </span>
                        <span
                          className="rsi-evidence-locator rsi-m2-ellipsis"
                          data-tooltip={item.locator}
                        >
                          {item.locator}
                        </span>
                      </div>
                      <div className="rsi-evidence-badges">
                        <button
                          type="button"
                          className="rsi-page-pill rsi-m2-num-inline"
                          data-rsi-locate-item={item.id}
                          data-tooltip={`跳转至左侧第 ${item.page} 页核对`}
                          onClick={() => void fetchPage(item.page, item)}
                        >
                          P.{item.page}
                        </button>
                        {quoteMissing ? <Badge tone="danger">未命中</Badge> : null}
                        <Badge tone={statusMeta.tone}>{statusMeta.label}</Badge>
                      </div>
                    </div>

                    {/* Row 2: Crisp 1-2 line Chinese takeaway */}
                    <p className="rsi-evidence-rule">{item.rule || '（原文要点待补充）'}</p>

                    {/* Row 3: Compact action strip — quote collapsed by default, 1-click instant confirm */}
                    <div className="rsi-evidence-actions rsi-evidence-actions-compact">
                      {quoteText ? (
                        <button
                          type="button"
                          className="rsi-evidence-quote-toggle"
                          data-rsi-quote-toggle={item.id}
                          aria-expanded={isQuoteExpanded}
                          onClick={() => toggleQuoteExpanded(item.id)}
                        >
                          {isQuoteExpanded ? '原文摘录 ▾' : '原文摘录 ▸'}
                        </button>
                      ) : (
                        <span />
                      )}

                      {onQuickVerify && canVerify ? (
                        <div className="rsi-quick-verify-group">
                          <Button
                            size="sm"
                            variant={isConfirmed ? 'ghost' : 'secondary'}
                            pending={isConfirmingThis}
                            disabled={quoteMissing || verifyPending}
                            data-tooltip={
                              quoteMissing
                                ? '引文未命中原页，不能确认'
                                : isConfirmed
                                  ? '该条目已核验确认'
                                  : '一键对照确认'
                            }
                            data-rsi-quick-verify={`${item.id}:confirmed`}
                            onClick={() => void handleInstantConfirm(item.id)}
                          >
                            {isConfirmed ? '已确认' : '确认'}
                          </Button>
                          <details className="rsi-card-more-menu" data-rsi-card-more={item.id}>
                            <summary
                              className="rwb-button rwb-button-ghost rwb-button-sm rsi-card-more-trigger"
                              aria-label="更多核验选项"
                              data-tooltip="标记疑点或不符"
                            >
                              <ShellIcon name="more" className="ui-icon" />
                            </summary>
                            <div className="rsi-card-more-panel" role="menu">
                              <button
                                type="button"
                                role="menuitem"
                                className="rsi-menu-item"
                                disabled={verifyPending}
                                data-rsi-quick-verify={`${item.id}:uncertain`}
                                onClick={(event) => {
                                  event.currentTarget.closest('details')?.removeAttribute('open');
                                  setVerifyTarget({ itemId: item.id, decision: 'uncertain' });
                                  setVerifyReason(item.verification?.reason || '');
                                  setVerifyError('');
                                }}
                              >
                                <ShellIcon name="warning" className="ui-icon" />
                                <span>有疑问</span>
                              </button>
                              <button
                                type="button"
                                role="menuitem"
                                className="rsi-menu-item"
                                disabled={verifyPending}
                                data-rsi-quick-verify={`${item.id}:rejected`}
                                onClick={(event) => {
                                  event.currentTarget.closest('details')?.removeAttribute('open');
                                  setVerifyTarget({ itemId: item.id, decision: 'rejected' });
                                  setVerifyReason(item.verification?.reason || '');
                                  setVerifyError('');
                                }}
                              >
                                <ShellIcon name="close" className="ui-icon" />
                                <span>不符</span>
                              </button>
                            </div>
                          </details>
                        </div>
                      ) : null}
                    </div>

                    {/* Expandable Verbatim Quote Block (hidden by default for high scanning density) */}
                    {quoteText && isQuoteExpanded ? (
                      <div className="rsi-evidence-quote-block" data-expanded="true">
                        <blockquote className="rsi-evidence-quote">{quoteText}</blockquote>
                      </div>
                    ) : null}

                    {item.verification?.reason && status !== 'confirmed' ? (
                      <div className="rsi-evidence-audit">{item.verification.reason}</div>
                    ) : null}

                    {/* Compact inline reason form (only for 有疑问 / 不符) */}
                    {isVerifyingThis && verifyTarget ? (
                      <div className="rsi-quick-verify-form" data-rsi-quick-verify-form={item.id}>
                        <div className="rsi-quick-verify-row">
                          <Badge tone={DECISION_META[verifyTarget.decision].tone}>
                            {DECISION_META[verifyTarget.decision].label}
                          </Badge>
                          <input
                            type="text"
                            className="rsi-quick-verify-input"
                            value={verifyReason}
                            maxLength={1000}
                            disabled={verifyPending}
                            aria-label="核验理由"
                            placeholder="简述疑点或不符之处…"
                            onChange={(event) => {
                              setVerifyReason(event.currentTarget.value);
                              if (verifyError) setVerifyError('');
                            }}
                          />
                          <Button
                            size="sm"
                            variant="primary"
                            pending={verifyPending}
                            onClick={() => void submitQuickVerify()}
                          >
                            提交
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={verifyPending}
                            onClick={() => {
                              setVerifyTarget(null);
                              setVerifyError('');
                            }}
                          >
                            取消
                          </Button>
                        </div>
                        {verifyError ? (
                          <StatusBanner tone="danger">{verifyError}</StatusBanner>
                        ) : null}
                      </div>
                    ) : null}
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
