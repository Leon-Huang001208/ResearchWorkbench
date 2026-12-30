import { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, SegmentedControl, Select, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import { request } from '../ResearchDrafts';
import { sanitizeHref } from '../workspace-utils';
import '../styles/rsi-workbench-m2m4.css';

export type EvidenceVerificationDecision = 'pending' | 'confirmed' | 'rejected' | 'uncertain';
export type EvidenceFilterStatus = 'all' | EvidenceVerificationDecision;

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

const DECISION_META: Record<EvidenceVerificationDecision, { label: string; tone: Tone }> = {
  pending: { label: '待核验', tone: 'neutral' },
  confirmed: { label: '已确认', tone: 'success' },
  uncertain: { label: '有疑问', tone: 'warning' },
  rejected: { label: '不符', tone: 'danger' },
};

const KIND_META: Record<string, { label: string; icon: string }> = {
  formula: { label: '公式', icon: 'code' },
  table: { label: '表格', icon: 'table' },
  footnote: { label: '表注', icon: 'info' },
  citation: { label: '引文', icon: 'quote' },
  clause: { label: '条款', icon: 'listChecks' },
  rule: { label: '规则', icon: 'listChecks' },
};

export function normalizeVerificationStatus(decision?: string | null): EvidenceVerificationDecision {
  if (decision === 'confirmed' || decision === 'rejected' || decision === 'uncertain') {
    return decision;
  }
  return 'pending';
}

export function evidenceKindMeta(kind: string): { label: string; icon: string } {
  const normalized = String(kind || '').trim().toLowerCase();
  return KIND_META[normalized] || { label: kind || '原文', icon: 'document' };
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
  canVerify = true,
  current = () => true,
  onDenied,
  onQuickVerify,
  initialPage,
  initialPageData = null,
  requestImpl = request,
}: RsiEvidenceWorkbenchProps) {
  const basePath = apiBasePath || `/${encodeURIComponent(draftId)}/rsi`;
  const resolvedPageCount = useMemo(() => {
    if (typeof pageCount === 'number' && pageCount > 0) return pageCount;
    if (typeof coverage?.pages === 'number' && coverage.pages > 0) return coverage.pages;
    const maxItemPage = items.reduce((max, item) => Math.max(max, item.page || 0), 0);
    return maxItemPage > 0 ? maxItemPage : null;
  }, [pageCount, coverage?.pages, items]);

  const defaultPage = initialPage && initialPage >= 1 ? initialPage : items[0]?.page || 1;
  const [currentPage, setCurrentPage] = useState<number>(defaultPage);
  const [pageData, setPageData] = useState<RsiPagePayload | null>(initialPageData);
  const [pageLoading, setPageLoading] = useState(false);
  const [pageError, setPageError] = useState<{ permission: boolean; message: string } | null>(null);
  const [activeItemId, setActiveItemId] = useState<string>('');
  const [activeQuote, setActiveQuote] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<EvidenceFilterStatus>('all');
  const [verifyTarget, setVerifyTarget] = useState<{
    itemId: string;
    decision: 'confirmed' | 'rejected' | 'uncertain';
  } | null>(null);
  const [verifyReason, setVerifyReason] = useState('');
  const [verifyPending, setVerifyPending] = useState(false);
  const [verifyError, setVerifyError] = useState('');
  const activeFetch = useRef<AbortController | null>(null);

  useEffect(() => () => activeFetch.current?.abort(), []);

  async function fetchPage(targetPage: number, nextItem?: RsiEvidenceItem) {
    if (!Number.isInteger(targetPage) || targetPage < 1 || !current()) return;
    activeFetch.current?.abort();
    const controller = (activeFetch.current = new AbortController());
    setCurrentPage(targetPage);
    setPageLoading(true);
    setPageError(null);
    if (nextItem) {
      setActiveItemId(nextItem.id);
      setActiveQuote(nextItem.quote);
    } else {
      setActiveItemId('');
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

  const counts = useMemo(() => {
    const summary: Record<EvidenceFilterStatus, number> = {
      all: items.length,
      pending: 0,
      confirmed: 0,
      uncertain: 0,
      rejected: 0,
    };
    for (const item of items) {
      summary[normalizeVerificationStatus(item.verification?.decision)] += 1;
    }
    return summary;
  }, [items]);

  const kindSummary = useMemo(() => {
    const countsByKind = new Map<string, number>();
    for (const item of items) {
      const label = evidenceKindMeta(item.kind).label;
      countsByKind.set(label, (countsByKind.get(label) || 0) + 1);
    }
    return Array.from(countsByKind, ([label, count]) => `${label} ${count}`).join(' · ');
  }, [items]);

  const filteredItems = useMemo(
    () => filterEvidenceItems(items, statusFilter),
    [items, statusFilter],
  );

  const coverageModel = useMemo(() => computeRatioDisplay(coverage, '非空白字符'), [coverage]);
  const keyModel = useMemo(() => computeRatioDisplay(keyVerification, '关键项'), [keyVerification]);
  const highlight = useMemo(
    () => splitQuoteHighlight(pageData?.text || '', activeQuote),
    [pageData?.text, activeQuote],
  );
  const safePdfHref = useMemo(() => sanitizeHref(rawPdfHref), [rawPdfHref]);

  const selectablePages = useMemo(() => {
    if (!resolvedPageCount || resolvedPageCount > 200) return null;
    return Array.from({ length: resolvedPageCount }, (_, idx) => idx + 1);
  }, [resolvedPageCount]);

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
        {/* Left Pane: PDF Page Reader */}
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
              <a
                className="rsi-pdf-raw-link"
                href={safePdfHref}
                target="_blank"
                rel="noopener noreferrer"
                data-rsi-raw-pdf-link=""
              >
                <ShellIcon name="externalLink" className="ui-icon" />
                查看原件 PDF
              </a>
            ) : null}
          </div>

          <div className="rsi-page-meta">
            <span>
              {pageData
                ? `${pageData.source_id} · 版本 ${pageData.version.slice(0, 12)}`
                : '原件页面正文'}
            </span>
            <span className="rsi-m2-num-inline">
              第 {currentPage} 页{resolvedPageCount ? ` / 共 ${resolvedPageCount} 页` : ' / 总页数未知'}
            </span>
          </div>

          {pageLoading && !pageData ? (
            <StateView variant="loading" layout="detail" title="正在读取原文页面…" />
          ) : pageError?.permission ? (
            <StatusBanner tone="danger" title="无权读取原件" data-rsi-page-permission-error="">
              {pageError.message}
            </StatusBanner>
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
              可能为扫描图页或空白页，请点击「查看原件 PDF」人工对照核验。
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
              点击证据清单中的「定位」即可在左侧逐字高亮对应引文。
            </StateView>
          )}
        </div>

        {/* Right Pane: Progress Bars + Filter + Evidence Inventory */}
        <div className="rsi-evidence-pane rsi-evidence-pane-right" data-rsi-evidence-right="">
          <div className="rsi-progress-grid" aria-label="核验进度概览">
            <div className="rsi-progress-item" data-rsi-progress="coverage">
              <div className="rsi-progress-head">
                <span className="rsi-progress-label">原文覆盖率</span>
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
                {coverageModel.fraction}
                {coverage?.missing?.length ? ` · 未覆盖页 ${coverage.missing.join('、')}` : ''}
              </span>
            </div>

            <div className="rsi-progress-item" data-rsi-progress="key_verification">
              <div className="rsi-progress-head">
                <span className="rsi-progress-label">关键项人工核验率</span>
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
              <span className="rsi-progress-caption">{keyModel.fraction}</span>
            </div>
          </div>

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
            {kindSummary ? <span className="rsi-m2-subtitle rsi-m2-num-inline">{kindSummary}</span> : null}
          </div>

          {!items.length ? (
            <StateView variant="empty" title="尚未提取原文证据">
              请先执行 AI 提取或手工登记原文清单，再逐项对照原页核验。
            </StateView>
          ) : !filteredItems.length ? (
            <StateView
              variant="empty"
              title="当前筛选下无证据条目"
              action={
                <Button size="sm" onClick={() => setStatusFilter('all')}>
                  重置筛选
                </Button>
              }
            >
              切换上方状态筛选以查看其余证据条目。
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
                        <ShellIcon name={kindMeta.icon} className="ui-icon" />
                        <span>{kindMeta.label}</span>
                        <span
                          className="rsi-evidence-locator rsi-m2-ellipsis"
                          data-tooltip={item.locator}
                        >
                          {item.locator}
                        </span>
                      </div>
                      <div className="rsi-evidence-badges">
                        <Badge tone="neutral">第 {item.page} 页</Badge>
                        {item.key ? <Badge tone="warning">关键</Badge> : null}
                        {quoteMissing ? <Badge tone="danger">引文未命中</Badge> : null}
                        <Badge tone={statusMeta.tone}>{statusMeta.label}</Badge>
                      </div>
                    </div>

                    <blockquote className="rsi-evidence-quote">{item.quote}</blockquote>
                    <p className="rsi-evidence-rule">{item.rule}</p>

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
