import { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, SegmentedControl, Select, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import { request } from '../ResearchDrafts';
import { sanitizeHref } from '../workspace-utils';
import '../styles/rsi-workbench-m2m4.css';
import '../styles/rsi-evidence-polish.css';

export type EvidenceVerificationDecision = 'pending' | 'confirmed' | 'rejected' | 'uncertain';
export type EvidenceFilterStatus = 'all' | EvidenceVerificationDecision;
export type EvidenceReaderMode = 'pdf' | 'text';
export type EvidenceScopeMode = 'key' | 'all';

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
  /** Clean human-readable report title for the left reader header. */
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

const QUOTE_CLAMP_THRESHOLD = 110;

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
      pages
        .filter((n) => typeof n === 'number' && Number.isInteger(n) && n > 0),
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
  const hasMixedImportance = keyItemCount > 0 && keyItemCount < items.length;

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
  const userPickedReaderMode = useRef(false);
  const [scopeMode, setScopeMode] = useState<EvidenceScopeMode>(() =>
    hasMixedImportance ? 'key' : 'all',
  );
  const userPickedScope = useRef(false);
  const [statusFilter, setStatusFilter] = useState<EvidenceFilterStatus>('all');
  const [expandedQuotes, setExpandedQuotes] = useState<Record<string, boolean>>({});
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
    if (!safePdfHref) {
      setReaderMode('text');
      return;
    }
    if (!initialPageData && !userPickedReaderMode.current) {
      setReaderMode('pdf');
    }
  }, [safePdfHref, initialPageData]);

  useEffect(() => {
    if (!hasMixedImportance) {
      setScopeMode('all');
      return;
    }
    if (!userPickedScope.current) {
      setScopeMode('key');
    }
  }, [hasMixedImportance]);

  async function fetchPage(targetPage: number, nextItem?: RsiEvidenceItem) {
    if (!Number.isInteger(targetPage) || targetPage < 1 || !current()) return;
    activeFetch.current?.abort();
    const controller = (activeFetch.current = new AbortController());
    setCurrentPage(targetPage);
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

  const scopedItems = useMemo(() => {
    if (scopeMode === 'key' && hasMixedImportance) {
      return sortedItems.filter((item) => item.key);
    }
    return sortedItems;
  }, [sortedItems, scopeMode, hasMixedImportance]);

  const counts = useMemo(() => {
    const summary: Record<EvidenceFilterStatus, number> = {
      all: scopedItems.length,
      pending: 0,
      confirmed: 0,
      uncertain: 0,
      rejected: 0,
    };
    for (const item of scopedItems) {
      summary[normalizeVerificationStatus(item.verification?.decision)] += 1;
    }
    return summary;
  }, [scopedItems]);

  const kindSummary = useMemo(() => {
    const countsByKind = new Map<string, number>();
    for (const item of scopedItems) {
      const label = evidenceKindMeta(item.kind).displayLabel;
      countsByKind.set(label, (countsByKind.get(label) || 0) + 1);
    }
    return Array.from(countsByKind, ([label, count]) => `${label} ${count}`).join(' · ');
  }, [scopedItems]);

  const filteredItems = useMemo(
    () => filterEvidenceItems(scopedItems, statusFilter),
    [scopedItems, statusFilter],
  );

  const coverageModel = useMemo(() => computeRatioDisplay(coverage, '非空白字符'), [coverage]);
  const keyModel = useMemo(() => computeRatioDisplay(keyVerification, '项'), [keyVerification]);
  const missingRangesText = useMemo(
    () => (coverage?.missing?.length ? formatPageRanges(coverage.missing) : ''),
    [coverage?.missing],
  );
  const pageCoverageText = useMemo(() => {
    if (typeof coverage?.pages === 'number' && coverage.pages > 0) {
      const addressed =
        typeof coverage.addressed === 'number'
          ? coverage.addressed
          : Array.isArray(coverage.missing)
            ? Math.max(0, coverage.pages - coverage.missing.length)
            : null;
      if (addressed !== null) {
        return `已覆盖 ${addressed} / ${coverage.pages} 页`;
      }
    }
    return coverageModel.fraction;
  }, [coverage?.pages, coverage?.addressed, coverage?.missing, coverageModel.fraction]);

  const keyCaptionText = useMemo(() => {
    if (!keyModel.unknownDenominator && typeof keyVerification?.denominator === 'number') {
      const confirmed =
        typeof keyVerification.numerator === 'number' && Number.isFinite(keyVerification.numerator)
          ? keyVerification.numerator
          : 0;
      return `${confirmed} / ${keyVerification.denominator} 项已确认`;
    }
    return keyModel.fraction;
  }, [keyModel, keyVerification?.numerator, keyVerification?.denominator]);

  const highlight = useMemo(
    () => splitQuoteHighlight(pageData?.text || '', activeQuote),
    [pageData?.text, activeQuote],
  );

  const effectiveReaderMode: EvidenceReaderMode = safePdfHref ? readerMode : 'text';
  const pdfFrameSrc = useMemo(
    () => (safePdfHref ? buildPdfPageSrc(safePdfHref, currentPage) : ''),
    [safePdfHref, currentPage],
  );

  const displaySourceTitle = sourceTitle?.trim() || '研报原件';
  const sourceTooltip = useMemo(() => {
    const parts: string[] = [displaySourceTitle];
    if (pageData?.source_id) {
      parts.push(`来源 ${pageData.source_id}`);
    }
    if (pageData?.version) {
      parts.push(`版本 ${pageData.version.slice(0, 12)}`);
    }
    return parts.join(' · ');
  }, [displaySourceTitle, pageData?.source_id, pageData?.version]);

  const selectablePages = useMemo(() => {
    if (!resolvedPageCount || resolvedPageCount > 200) return null;
    return Array.from({ length: resolvedPageCount }, (_, idx) => idx + 1);
  }, [resolvedPageCount]);

  function toggleQuoteExpanded(itemId: string) {
    setExpandedQuotes((prev) => ({ ...prev, [itemId]: !prev[itemId] }));
  }

  async function submitQuickVerify() {
    if (!verifyTarget || !onQuickVerify || verifyPending) return;
    const trimmed = verifyReason.trim();
    if (!trimmed) {
      setVerifyError('请填写核验理由，不得留空提交。');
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
      setVerifyError(message || '提交快速核验失败，请核对后重试。');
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
      <div className="rsi-evidence-split">
        {/* Left Pane: Real PDF Page Viewer (Default) + Plain-Text Quote Highlight Mode */}
        <div className="rsi-evidence-pane" data-rsi-evidence-left="">
          <div className="rsi-page-toolbar">
            <div className="rsi-page-stepper">
              <Button
                size="sm"
                variant="secondary"
                disabled={currentPage <= 1 || pageLoading}
                aria-label="上一页"
                data-rsi-page-prev=""
                onClick={() => void fetchPage(currentPage - 1)}
              >
                <ShellIcon name="chevronLeft" className="ui-icon" />
                上一页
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
                      第 {num} 页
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
                variant="secondary"
                disabled={(resolvedPageCount !== null && currentPage >= resolvedPageCount) || pageLoading}
                aria-label="下一页"
                data-rsi-page-next=""
                onClick={() => void fetchPage(currentPage + 1)}
              >
                下一页
                <ShellIcon name="chevronRight" className="ui-icon" />
              </Button>
            </div>

            {safePdfHref ? (
              <div className="rsi-page-toolbar-right">
                <SegmentedControl
                  label="切换原文视图"
                  hideLegend
                  size="sm"
                  value={effectiveReaderMode}
                  onChange={(next) => {
                    userPickedReaderMode.current = true;
                    setReaderMode(next as EvidenceReaderMode);
                  }}
                  options={[
                    { value: 'pdf', label: 'PDF 原页' },
                    { value: 'text', label: '纯文本核对' },
                  ]}
                />
                <a
                  className="rsi-pdf-raw-link"
                  href={pdfFrameSrc || safePdfHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  data-rsi-raw-pdf-link=""
                  data-tooltip="在新窗口打开研报 PDF 原件"
                >
                  <ShellIcon name="externalLink" className="ui-icon" />
                  <span>新窗口打开</span>
                </a>
              </div>
            ) : null}
          </div>

          <div className="rsi-page-meta">
            <span className="rsi-page-source-title rsi-m2-ellipsis" data-tooltip={sourceTooltip}>
              {displaySourceTitle}
            </span>
            <span className="rsi-page-counter rsi-m2-num-inline">
              第 {currentPage} 页{resolvedPageCount ? ` / 共 ${resolvedPageCount} 页` : ''}
            </span>
          </div>

          {pageError?.permission ? (
            <StatusBanner tone="danger" title="无权读取原件" data-rsi-page-permission-error="">
              {pageError.message}
            </StatusBanner>
          ) : effectiveReaderMode === 'pdf' && pdfFrameSrc ? (
            <>
              {activeQuote ? (
                <div className="rsi-pdf-locate-bar" data-rsi-pdf-locate-bar="">
                  <div className="rsi-pdf-locate-copy">
                    <span className="rsi-m2-num-inline">已定位第 {currentPage} 页</span>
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
                    查看纯文本逐字高亮
                  </Button>
                </div>
              ) : null}
              <div className="rsi-pdf-frame-wrap">
                <iframe
                  key={pdfFrameSrc}
                  className="rsi-pdf-embed"
                  src={pdfFrameSrc}
                  title={`${displaySourceTitle} 第 ${currentPage} 页`}
                  data-rsi-pdf-frame=""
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
              可能为扫描图页或空白页，请切换「PDF 原页」或在新窗口打开原件人工核验。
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
            <StateView variant="empty" title="选择页码或点击右侧条目定位原文">
              点击证据清单中的「定位」即可在左侧跳转至对应页码核验。
            </StateView>
          )}
        </div>

        {/* Right Pane: Clear Progress Summary + Key-First Filter + Researcher Evidence Cards */}
        <div className="rsi-evidence-pane rsi-evidence-pane-right" data-rsi-evidence-right="">
          <div className="rsi-progress-grid" aria-label="核验进度概览">
            <div className="rsi-progress-item" data-rsi-progress="coverage">
              <div className="rsi-progress-head">
                <span className="rsi-progress-label">已提取覆盖</span>
                <span
                  className="rsi-progress-value"
                  data-unknown={coverageModel.unknownDenominator ? 'true' : undefined}
                >
                  {coverageModel.label}
                </span>
              </div>
              <div
                className="rsi-progress-track"
                role="progressbar"
                aria-label="原文覆盖率"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={coverageModel.percent !== null ? Math.round(coverageModel.percent) : undefined}
                aria-valuetext={coverageModel.label}
              >
                <span
                  className="rsi-progress-fill"
                  style={{
                    transform: `scaleX(${coverageModel.percent !== null ? coverageModel.percent / 100 : 0})`,
                  }}
                />
              </div>
              <span className="rsi-progress-caption">
                <span>{pageCoverageText}</span>
                {missingRangesText ? (
                  <span
                    className="rsi-progress-missing rsi-m2-ellipsis"
                    data-tooltip={`未覆盖页码：${missingRangesText}`}
                  >
                    未覆盖 {missingRangesText}
                  </span>
                ) : null}
              </span>
            </div>

            <div className="rsi-progress-item" data-rsi-progress="key_verification">
              <div className="rsi-progress-head">
                <span className="rsi-progress-label">关键规则核验</span>
                <span
                  className="rsi-progress-value"
                  data-unknown={keyModel.unknownDenominator ? 'true' : undefined}
                >
                  {keyModel.label}
                </span>
              </div>
              <div
                className="rsi-progress-track"
                role="progressbar"
                aria-label="关键项人工核验率"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={keyModel.percent !== null ? Math.round(keyModel.percent) : undefined}
                aria-valuetext={keyModel.label}
              >
                <span
                  className="rsi-progress-fill"
                  style={{
                    transform: `scaleX(${keyModel.percent !== null ? keyModel.percent / 100 : 0})`,
                  }}
                />
              </div>
              <span className="rsi-progress-caption">{keyCaptionText}</span>
            </div>
          </div>

          <div className="rsi-evidence-controls">
            {hasMixedImportance ? (
              <div className="rsi-evidence-scope-row" data-rsi-key-filter="">
                <SegmentedControl
                  label="筛选关键项范围"
                  hideLegend
                  size="sm"
                  value={scopeMode}
                  onChange={(next) => {
                    userPickedScope.current = true;
                    setScopeMode(next as EvidenceScopeMode);
                  }}
                  options={[
                    { value: 'key', label: '关键要点', badge: keyItemCount },
                    { value: 'all', label: '全部条目', badge: items.length },
                  ]}
                />
                {kindSummary ? (
                  <span className="rsi-evidence-kind-summary">{kindSummary}</span>
                ) : null}
              </div>
            ) : null}

            <div className="rsi-evidence-filter-bar">
              <SegmentedControl
                label="按核验状态筛选证据"
                hideLegend
                size="sm"
                value={statusFilter}
                onChange={(next) => setStatusFilter(next as EvidenceFilterStatus)}
                options={[
                  { value: 'all', label: '全部', badge: counts.all },
                  { value: 'pending', label: '待核验', badge: counts.pending },
                  { value: 'confirmed', label: '已确认', badge: counts.confirmed },
                  { value: 'uncertain', label: '有疑问', badge: counts.uncertain },
                  { value: 'rejected', label: '不符', badge: counts.rejected },
                ]}
              />
              {!hasMixedImportance && kindSummary ? (
                <span className="rsi-evidence-kind-summary">{kindSummary}</span>
              ) : null}
            </div>
          </div>

          {!items.length ? (
            <StateView variant="empty" title="尚未提取原文证据">
              请在下方展开「经典原文与人工登记」执行 AI 提取或手工登记，再逐项对照原页核验。
            </StateView>
          ) : !filteredItems.length ? (
            <StateView
              variant="empty"
              title="当前筛选下无证据条目"
              action={
                <Button
                  size="sm"
                  onClick={() => {
                    setStatusFilter('all');
                    if (scopeMode === 'key' && hasMixedImportance) {
                      userPickedScope.current = true;
                      setScopeMode('all');
                    }
                  }}
                >
                  重置筛选
                </Button>
              }
            >
              切换上方状态筛选或范围以查看其余证据条目。
            </StateView>
          ) : (
            <div className="rsi-evidence-list" role="list" aria-label="结构化原文证据清单">
              {filteredItems.map((item) => {
                const status = normalizeVerificationStatus(item.verification?.decision);
                const statusMeta = DECISION_META[status];
                const kindMeta = evidenceKindMeta(item.kind);
                const isActive = activeItemId === item.id;
                const quoteMissing = item.offset === -1;
                const isVerifyingThis = verifyTarget?.itemId === item.id;
                const quoteText = (item.quote || '').trim();
                const isLongQuote =
                  quoteText.length > QUOTE_CLAMP_THRESHOLD || quoteText.includes('\n');
                const isQuoteExpanded = Boolean(expandedQuotes[item.id]);

                return (
                  <article
                    key={item.id}
                    role="listitem"
                    className="rsi-evidence-card"
                    data-rsi-evidence-item={item.id}
                    data-evidence-kind={item.kind}
                    data-evidence-status={status}
                    data-active={isActive ? 'true' : undefined}
                  >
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
                        <Badge tone="neutral" className="rsi-m2-num-inline">第 {item.page} 页</Badge>
                        {item.key ? <Badge tone="warning">关键</Badge> : null}
                        {quoteMissing ? <Badge tone="danger">引文未命中</Badge> : null}
                        <Badge tone={statusMeta.tone}>{statusMeta.label}</Badge>
                      </div>
                    </div>

                    {/* Primary body: clear researcher takeaway first */}
                    <p className="rsi-evidence-rule">{item.rule || '（原文要点待补充）'}</p>

                    {/* Secondary excerpt: calm collapsible/clamped verbatim quote */}
                    {quoteText ? (
                      <div
                        className="rsi-evidence-quote-block"
                        data-expanded={isQuoteExpanded ? 'true' : undefined}
                      >
                        <span className="rsi-evidence-quote-label">原文摘录</span>
                        <blockquote
                          className="rsi-evidence-quote"
                          data-clamped={isLongQuote && !isQuoteExpanded ? 'true' : undefined}
                        >
                          {quoteText}
                        </blockquote>
                        {isLongQuote ? (
                          <button
                            type="button"
                            className="rsi-evidence-quote-toggle"
                            data-rsi-quote-toggle={item.id}
                            aria-expanded={isQuoteExpanded}
                            onClick={() => toggleQuoteExpanded(item.id)}
                          >
                            {isQuoteExpanded ? '收起原文' : '展开原文'}
                          </button>
                        ) : null}
                      </div>
                    ) : null}

                    {item.verification?.reason || item.verification?.actor ? (
                      <div className="rsi-evidence-audit">
                        {[
                          item.verification.actor ? `核验人 ${item.verification.actor}` : '',
                          item.verification.at || '',
                          item.verification.reason || '',
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </div>
                    ) : null}

                    <div className="rsi-evidence-actions">
                      <Button
                        size="sm"
                        variant="secondary"
                        data-rsi-locate-item={item.id}
                        onClick={() => void fetchPage(item.page, item)}
                      >
                        <ShellIcon name="search" className="ui-icon" />
                        定位第 {item.page} 页
                      </Button>

                      {onQuickVerify && canVerify ? (
                        <div className="rsi-quick-verify-group">
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={quoteMissing || verifyPending}
                            data-tooltip={quoteMissing ? '引文未命中原页，不能确认' : undefined}
                            data-rsi-quick-verify={`${item.id}:confirmed`}
                            onClick={() => {
                              setVerifyTarget({ itemId: item.id, decision: 'confirmed' });
                              setVerifyReason(item.verification?.reason || '已对照原页逐字核对一致');
                              setVerifyError('');
                            }}
                          >
                            确认
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={verifyPending}
                            data-rsi-quick-verify={`${item.id}:uncertain`}
                            onClick={() => {
                              setVerifyTarget({ itemId: item.id, decision: 'uncertain' });
                              setVerifyReason(item.verification?.reason || '');
                              setVerifyError('');
                            }}
                          >
                            有疑问
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            disabled={verifyPending}
                            data-rsi-quick-verify={`${item.id}:rejected`}
                            onClick={() => {
                              setVerifyTarget({ itemId: item.id, decision: 'rejected' });
                              setVerifyReason(item.verification?.reason || '');
                              setVerifyError('');
                            }}
                          >
                            不符
                          </Button>
                        </div>
                      ) : null}
                    </div>

                    {isVerifyingThis && verifyTarget ? (
                      <div className="rsi-quick-verify-form" data-rsi-quick-verify-form={item.id}>
                        <div className="rsi-quick-verify-row">
                          <Badge tone={DECISION_META[verifyTarget.decision].tone}>
                            核验决定：{DECISION_META[verifyTarget.decision].label}
                          </Badge>
                          <input
                            type="text"
                            className="rsi-quick-verify-input"
                            value={verifyReason}
                            maxLength={1000}
                            disabled={verifyPending}
                            aria-label="核验理由"
                            placeholder="填写人工核验依据或疑点说明…"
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
