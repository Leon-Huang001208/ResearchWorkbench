import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, StateView, StatusBanner } from '../../components';
import { FinGPTSpreadsheetViewer } from '../../FinGPTSpreadsheetViewer';
import { ShellIcon } from '../../icons';
import type { DraftFile } from '../../report-editor-api';
import { buildReportSpreadsheetPreviewFromOfficeItems } from './ReportArtifactPreviewBridge';
import { CanvasFileSwitcher } from './reader/CanvasFileSwitcher';
import {
  buildReaderBlocks,
  formatDisplayProse,
  numericBadgeMeta,
  proseTierClass,
} from './reader/reader-blocks';
import type { ReaderOfficeController } from './reader/reader-office-state';
import {
  ALL_OFFICE_SECTIONS,
  PAGE_SIZE,
  computeInlineDiffSegments,
  type ReaderTrackChangeOp,
} from './reader/reader-types';
import {
  ReaderChartTableBlock,
  ReaderGenericTableBlock,
  ReaderWordTableBlock,
} from './reader/ReaderTableBlocks';
import { SeriesPreview } from './reader/SeriesPreview';

export {
  ALL_OFFICE_SECTIONS,
  computeInlineDiffSegments,
  isProseObject,
  useReaderLayoutPrefs,
  type OfficeChange,
  type ReaderDiffSegment,
  type ReaderNumericCheck,
  type ReaderSeriesHeader,
  type ReaderTrackChangeOp,
} from './reader/reader-types';
export {
  useReaderOfficeState,
  type ReaderOfficeController,
} from './reader/reader-office-state';
export { ReaderConflictBanner } from './reader/ReaderConflictBanner';
export { ReaderStudioTopBar } from './reader/ReaderStudioTopBar';
export { ReaderOutlineRail } from './reader/ReaderOutlineRail';

export function ReportReaderCanvas({
  title,
  period,
  office,
  filenames,
  canvasMode,
  locked,
  frozen,
  pendingOps,
  applyingOpId,
  pulsedOpId,
  onAcceptOp,
  onRejectOp,
  onDismissComment,
  onOpenSlotRuleByObject,
  chartSyncing = false,
  onSyncCharts,
  onAskFinGPT,
}: {
  title: string;
  period: string;
  office: ReaderOfficeController;
  filenames: string[];
  canvasMode: 'edit' | 'pdf' | 'split';
  locked: boolean;
  frozen: boolean;
  pendingOps: ReaderTrackChangeOp[];
  applyingOpId: string | null;
  pulsedOpId: string | null;
  onAcceptOp: (op: ReaderTrackChangeOp) => void;
  onRejectOp: (opId: string) => void;
  onDismissComment: (opId: string) => void;
  onOpenSlotRuleByObject?: (objectId: string) => void;
  chartSyncing?: boolean;
  onSyncCharts?: () => void;
  onAskFinGPT?: (payload: { objectId: string; label: string; prompt: string }) => void;
}) {
  void title;
  void period;
  const [editingId, setEditingId] = useState<string | null>(null);
  const [pdfZoom, setPdfZoom] = useState<75 | 100 | 125 | 150>(100);
  const [activePdfPage, setActivePdfPage] = useState(1);
  const [failedPdfPages, setFailedPdfPages] = useState<Record<number, boolean>>({});
  const [selectedQuote, setSelectedQuote] = useState<{
    text: string;
    objectId: string;
    label: string;
  } | null>(null);
  const pdfStageRef = useRef<HTMLDivElement>(null);
  const editColRef = useRef<HTMLDivElement>(null);
  const scrollSyncLockRef = useRef<{ source: 'pdf' | 'edit' | null; until: number }>({
    source: null,
    until: 0,
  });

  const handleSplitPaneScroll = useCallback((source: 'pdf' | 'edit') => {
    const now = Date.now();
    if (
      scrollSyncLockRef.current.source &&
      scrollSyncLockRef.current.source !== source &&
      now < scrollSyncLockRef.current.until
    ) {
      return;
    }
    const fromEl = source === 'pdf' ? pdfStageRef.current : editColRef.current;
    const toEl = source === 'pdf' ? editColRef.current : pdfStageRef.current;
    if (!fromEl || !toEl) return;
    const fromMax = fromEl.scrollHeight - fromEl.clientHeight;
    const toMax = toEl.scrollHeight - toEl.clientHeight;
    if (fromMax <= 0 || toMax <= 0) return;
    const ratio = Math.max(0, Math.min(1, fromEl.scrollTop / fromMax));
    scrollSyncLockRef.current = { source, until: now + 120 };
    toEl.scrollTop = Math.round(ratio * toMax);
  }, []);
  const {
    file,
    filename,
    officeUrl,
    group,
    search,
    page,
    active,
    visible,
    proseItems,
    unfilled,
    series,
    changes,
  } = office;

  const pdfPageCount = office.previewInfo?.page_count || 0;

  useEffect(() => {
    setEditingId(null);
    setSelectedQuote(null);
  }, [filename]);

  useEffect(() => {
    setActivePdfPage(1);
    setFailedPdfPages({});
  }, [filename, pdfPageCount, office.previewNonce, office.previewInfo]);

  const spreadsheetPreview = useMemo(() => {
    if (!office.isSpreadsheet || !file) return null;
    const downloadUrl = officeUrl
      ? officeUrl.replace(/\/editor\/([^/]+)$/, '/artifacts/$1')
      : '';
    return buildReportSpreadsheetPreviewFromOfficeItems(
      filename,
      file.items || [],
      downloadUrl,
      group && !group.startsWith('图表') ? group : undefined,
    );
  }, [office.isSpreadsheet, file, filename, officeUrl, group]);

  const jumpToPdfPage = useCallback(
    (nextPage: number) => {
      if (pdfPageCount <= 0) return;
      const clamped = Math.max(1, Math.min(pdfPageCount, nextPage));
      setActivePdfPage(clamped);
      const target = document.querySelector(`[data-pdf-page="${clamped}"]`);
      if (target && typeof target.scrollIntoView === 'function') {
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    },
    [pdfPageCount],
  );

  const stepPdfZoom = useCallback((delta: -1 | 1) => {
    const steps: ReadonlyArray<75 | 100 | 125 | 150> = [75, 100, 125, 150];
    setPdfZoom((cur) => {
      const idx = steps.indexOf(cur);
      const nextIdx = Math.max(0, Math.min(steps.length - 1, idx + delta));
      return steps[nextIdx];
    });
  }, []);

  const pageCount = Math.ceil(visible.length / PAGE_SIZE);
  const pageItems = useMemo(
    () => visible.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE),
    [visible, page],
  );

  const proseIndexById = useMemo(() => {
    const map = new Map<string, number>();
    proseItems.forEach((item, idx) => map.set(item.id, idx));
    return map;
  }, [proseItems]);

  const blocks = useMemo(
    () =>
      buildReaderBlocks(
        pageItems,
        proseIndexById,
        !office.isSpreadsheet && group === ALL_OFFICE_SECTIONS && !search,
        file?.items,
      ),
    [pageItems, proseIndexById, office.isSpreadsheet, group, search, file?.items],
  );

  const opsByItemId = useMemo(() => {
    const replaceMap = new Map<string, ReaderTrackChangeOp>();
    const insertMap = new Map<string, ReaderTrackChangeOp[]>();
    const commentMap = new Map<string, ReaderTrackChangeOp[]>();

    for (const op of pendingOps) {
      let targetId = op.object_id || '';
      if (!targetId && typeof op.target_index === 'number' && proseItems[op.target_index]) {
        targetId = proseItems[op.target_index].id;
      }
      if (!targetId && proseItems.length > 0) {
        targetId = proseItems[0].id;
      }
      if (!targetId) continue;

      if (op.kind === 'word_replace_paragraph' || op.kind === 'ppt_replace_text') {
        replaceMap.set(targetId, op);
      } else if (op.kind === 'word_insert_after') {
        const list = insertMap.get(targetId) || [];
        list.push(op);
        insertMap.set(targetId, list);
      } else if (op.kind === 'word_add_comment') {
        const list = commentMap.get(targetId) || [];
        list.push(op);
        commentMap.set(targetId, list);
      }
    }
    return { replaceMap, insertMap, commentMap };
  }, [pendingOps, proseItems]);

  useEffect(() => {
    if (!pulsedOpId) return;
    const node = document.querySelector(`[data-tc-op-id="${CSS.escape(pulsedOpId)}"]`);
    if (node && typeof node.scrollIntoView === 'function') {
      node.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [pulsedOpId]);

  const previewFallbackReason = useMemo(() => {
    if (office.isSpreadsheet) return '';
    if (canvasMode !== 'pdf' && canvasMode !== 'split') return '';
    if (office.previewLoading) return '';
    if (office.previewError) return office.previewError;
    if (office.previewInfo && !office.previewInfo.available) {
      return (
        office.previewInfo.reason ||
        '当前环境未检测到 LibreOffice，无法生成 PDF 高保真排版，已自动切换至结构化文本与占位符预览'
      );
    }
    if (office.previewInfo && !office.previewInfo.pdf_ready) {
      return (
        office.previewInfo.reason ||
        '高保真排版页面尚未生成，已自动展示结构化文本与占位符视图'
      );
    }
    return '';
  }, [office.isSpreadsheet, canvasMode, office.previewLoading, office.previewError, office.previewInfo]);

  if (!file) {
    return (
      <div className="rwb-re-paper-wrap rwb-reader-stage" data-report-reader-canvas="">
        <div className="rwb-re-pdf-stage rwb-stack-sm" data-office-pdf-stage="">
          <div className="rwb-re-canvas-subbar rwb-reader-orig-bar">
            <CanvasFileSwitcher
              filenames={filenames}
              activeFilename={filename}
              onSelect={(name) => office.setFilename(name)}
            />
          </div>
          <div className="rwb-reader-loading-body">
            <StateView
              variant="loading"
              layout="detail"
              title={`正在打开 ${filename || '文档'}…`}
            />
          </div>
        </div>
      </div>
    );
  }

  const fileWithHF = file as DraftFile & { headers?: string[]; footers?: string[] };
  const wordFooters = (fileWithHF.footers || []).map((s) => s.trim()).filter(Boolean);

  const viewingSpreadsheetChart = Boolean(office.isSpreadsheet && group && group.startsWith('图表'));
  const showFallbackStructuredView = Boolean(previewFallbackReason);
  const showPdfPane =
    (canvasMode === 'pdf' || canvasMode === 'split') &&
    !showFallbackStructuredView &&
    !viewingSpreadsheetChart;
  const showEditPane =
    canvasMode === 'edit' ||
    canvasMode === 'split' ||
    showFallbackStructuredView ||
    viewingSpreadsheetChart;
  const isSplitView = canvasMode === 'split' && showPdfPane && showEditPane;

  return (
    <div
      className={`rwb-re-paper-wrap rwb-reader-stage${isSplitView ? ' is-split-view' : ''}`}
      data-report-reader-canvas=""
    >
      {showPdfPane && (
        <div
          ref={pdfStageRef}
          className="rwb-re-pdf-stage rwb-stack-sm"
          data-office-pdf-stage=""
          onScroll={isSplitView ? () => handleSplitPaneScroll('pdf') : undefined}
        >
          <div className="rwb-re-canvas-subbar rwb-reader-orig-bar">
            <CanvasFileSwitcher
              filenames={filenames}
              activeFilename={filename}
              onSelect={(name) => office.setFilename(name)}
            />
            <div className="rwb-reader-orig-meta">
              {office.isSpreadsheet && office.groups.length > 0 && (
                <span className="rwb-reader-unfilled-meta rwb-mono-num">
                  {office.groups.filter((g) => !g.startsWith('图表')).length || office.groups.length} 个工作表
                </span>
              )}
              {office.books.length > 0 && !office.isSpreadsheet && !locked && onSyncCharts && (
                <Button
                  size="sm"
                  variant="ghost"
                  pending={chartSyncing}
                  data-sync-charts-inline=""
                  data-tooltip={`从配套底稿 ${office.workbook || office.books[0]} 同步图表到 Word`}
                  onClick={onSyncCharts}
                >
                  <ShellIcon name="fileXlsx" />
                  <span>同步图表</span>
                </Button>
              )}
              {!office.isSpreadsheet && (
                <Button
                  size="sm"
                  variant="ghost"
                  pending={office.previewLoading}
                  aria-label="重新渲染原版 PDF 预览"
                  data-tooltip="重新渲染原版 PDF 预览"
                  onClick={() => void office.triggerPreviewRender(true)}
                >
                  <ShellIcon name="refresh" />
                </Button>
              )}
            </div>
          </div>
          {office.isSpreadsheet && spreadsheetPreview ? (
            <div className="rwb-reader-xlsx-stage" data-office-spreadsheet-stage="">
              <FinGPTSpreadsheetViewer
                preview={spreadsheetPreview}
                showDownload={false}
                onSelectSheet={(sheetName) => office.setGroup(sheetName)}
              />
            </div>
          ) : office.previewLoading && !office.previewInfo?.pdf_ready ? (
            <StateView
              variant="loading"
              layout="detail"
              title="正在渲染高保真原版排版…"
            />
          ) : office.previewInfo?.pdf_ready && office.previewInfo.page_count > 0 ? (
            <div className={`rwb-re-pdf-pages is-zoom-${pdfZoom}`}>
              {Array.from({ length: office.previewInfo.page_count }, (_, idx) => idx + 1).map(
                (pageNum) => (
                  <figure
                    key={`${filename}-${office.previewNonce}-${pageNum}`}
                    className="rwb-re-pdf-sheet rwb-reader-orig-sheet"
                    data-pdf-page={pageNum}
                    onMouseEnter={() => setActivePdfPage(pageNum)}
                  >
                    {failedPdfPages[pageNum] ? (
                      <div className="rwb-reader-pdf-page-err">
                        <span className="rwb-muted-sm">第 {pageNum} 页渲染图片加载失败</span>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void office.triggerPreviewRender(true)}
                        >
                          <ShellIcon name="refresh" />
                          <span>重新加载</span>
                        </Button>
                      </div>
                    ) : (
                      <img
                        src={`${officeUrl}/preview-pages/${pageNum}?rev=${encodeURIComponent(file.revision || '0')}&v=${office.previewNonce}`}
                        alt={`第 ${pageNum} 页`}
                        loading={pageNum <= 3 ? 'eager' : 'lazy'}
                        onError={() =>
                          setFailedPdfPages((prev) => ({ ...prev, [pageNum]: true }))
                        }
                      />
                    )}
                    <figcaption className="rwb-mono-num">
                      第 {pageNum} / {office.previewInfo?.page_count} 页
                    </figcaption>
                  </figure>
                ),
              )}
              <div className="rwb-pdf-floating-dock" data-pdf-viewer-dock="">
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="上一页"
                  disabled={activePdfPage <= 1}
                  onClick={() => jumpToPdfPage(activePdfPage - 1)}
                >
                  ‹
                </button>
                <span className="rwb-pdf-dock-label rwb-mono-num">
                  {activePdfPage} / {pdfPageCount}
                </span>
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="下一页"
                  disabled={activePdfPage >= pdfPageCount}
                  onClick={() => jumpToPdfPage(activePdfPage + 1)}
                >
                  ›
                </button>
                <span className="rwb-pdf-dock-sep" aria-hidden="true" />
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="缩小"
                  disabled={pdfZoom <= 75}
                  onClick={() => stepPdfZoom(-1)}
                >
                  −
                </button>
                <button
                  type="button"
                  className="rwb-pdf-dock-label rwb-pdf-dock-reset rwb-mono-num"
                  data-tooltip="重置缩放 100%"
                  onClick={() => setPdfZoom(100)}
                >
                  {pdfZoom}%
                </button>
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="放大"
                  disabled={pdfZoom >= 150}
                  onClick={() => stepPdfZoom(1)}
                >
                  +
                </button>
              </div>
            </div>
          ) : office.previewInfo?.pdf_ready ? (
            <iframe
              className="rwb-re-pdf-frame"
              title={`${filename} 原版排版`}
              src={`${officeUrl}/preview.pdf?v=${office.previewNonce}`}
            />
          ) : (
            <div className="rwb-stack-sm" data-preview-fallback-canvas="">
              <StatusBanner
                tone="warning"
                actions={
                  <Button
                    size="sm"
                    variant="secondary"
                    pending={office.previewLoading}
                    data-retry-hi-fi-preview=""
                    onClick={() => void office.triggerPreviewRender(true)}
                  >
                    <ShellIcon name="refresh" />
                    <span>重试高保真预览</span>
                  </Button>
                }
              >
                尚未生成高保真 PDF 页面，已展示可读结构化视图，绝不白屏。
              </StatusBanner>
              <article className="rwb-re-paper rwb-reader-paper" aria-label={`${filename} 结构化降级预览`}>
                <div className="rwb-reader-body">
                  {blocks.map((block) =>
                    block.kind === 'heading' ? (
                      <h2 key={block.key} className="rwb-reader-section-title">
                        {block.title}
                      </h2>
                    ) : block.kind === 'prose' ? (
                      <p key={block.item.id} className={proseTierClass(block.item, block.item.value)}>
                        {changes[block.item.id]?.value ?? block.item.value}
                      </p>
                    ) : null,
                  )}
                </div>
              </article>
            </div>
          )}
        </div>
      )}
      {showEditPane && (
        <div
          ref={editColRef}
          className="rwb-stack-sm rwb-reader-edit-col"
          data-preview-fallback-canvas={showFallbackStructuredView ? '' : undefined}
          onScroll={isSplitView ? () => handleSplitPaneScroll('edit') : undefined}
        >
          {showFallbackStructuredView && (
            <div data-preview-fallback-banner="">
              <StatusBanner
                tone="warning"
                actions={
                  <Button
                    size="sm"
                    variant="secondary"
                    pending={office.previewLoading}
                    data-retry-hi-fi-preview=""
                    onClick={() => void office.triggerPreviewRender(true)}
                  >
                    <ShellIcon name="refresh" />
                    <span>重试高保真预览</span>
                  </Button>
                }
              >
                {previewFallbackReason}
              </StatusBanner>
            </div>
          )}
          <article className="rwb-re-paper rwb-reader-paper" aria-label={filename}>
            {/* Clean Editorial Paper Header: Hidden in Split View to avoid duplicating left file bar */}
            {!isSplitView && (
              <header className="rwb-reader-word-header" data-word-running-header="">
                <CanvasFileSwitcher
                  filenames={filenames}
                  activeFilename={filename}
                  onSelect={(name) => office.setFilename(name)}
                />
                {unfilled > 0 && (
                  <span className="rwb-reader-unfilled-meta rwb-mono-num">待填 {unfilled} 处</span>
                )}
              </header>
            )}

            {pageCount > 1 && !(blocks.length === 1 && blocks[0].kind === 'chart_table') && (
              <div className="rwb-action-row rwb-re-pager">
                <Button size="sm" variant="ghost" disabled={!page} onClick={() => office.setPage(page - 1)}>
                  上一页
                </Button>
                <span className="rwb-muted-sm rwb-mono-num">
                  第 {page + 1} / {pageCount} 页
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={page + 1 >= pageCount}
                  onClick={() => office.setPage(page + 1)}
                >
                  下一页
                </Button>
              </div>
            )}

            {blocks.length === 0 ? (
              <StateView variant="empty" title="当前视图暂无可阅读内容" />
            ) : (
              <div
                className="rwb-reader-body"
                onMouseUp={() => {
                  if (!onAskFinGPT || office.isSpreadsheet) return;
                  const sel = typeof window !== 'undefined' ? window.getSelection() : null;
                  const raw = (sel?.toString() || '').trim();
                  if (raw.length < 2 || raw.length > 400) {
                    setSelectedQuote(null);
                    return;
                  }
                  const anchorEl =
                    sel?.anchorNode instanceof Element
                      ? sel.anchorNode
                      : sel?.anchorNode?.parentElement || null;
                  const blockEl = anchorEl?.closest('[data-reader-para-id]') as HTMLElement | null;
                  const oid = blockEl?.getAttribute('data-reader-para-id') || active || '';
                  const matchedItem = file.items.find((it) => it.id === oid);
                  setSelectedQuote({
                    text: raw,
                    objectId: oid,
                    label: matchedItem?.label || '选中文字',
                  });
                }}
              >
                {selectedQuote && onAskFinGPT && !locked && (
                  <div className="rwb-reader-sel-bar" data-selection-float-bar="">
                    <span className="rwb-reader-sel-quote rwb-ellipsis">
                      已选「{selectedQuote.text.slice(0, 28)}
                      {selectedQuote.text.length > 28 ? '…' : ''}」
                    </span>
                    <div className="rwb-reader-sel-actions">
                      <button
                        type="button"
                        className="rwb-reader-sel-btn"
                        onClick={() => {
                          onAskFinGPT({
                            objectId: selectedQuote.objectId,
                            label: selectedQuote.label,
                            prompt: `/polish 请润色选中表述「${selectedQuote.text}」：`,
                          });
                          setSelectedQuote(null);
                        }}
                      >
                        润色
                      </button>
                      <button
                        type="button"
                        className="rwb-reader-sel-btn"
                        onClick={() => {
                          onAskFinGPT({
                            objectId: selectedQuote.objectId,
                            label: selectedQuote.label,
                            prompt: `/check 请核对选中表述「${selectedQuote.text}」的数据口径与底稿一致性`,
                          });
                          setSelectedQuote(null);
                        }}
                      >
                        核数
                      </button>
                      <button
                        type="button"
                        className="rwb-reader-sel-btn"
                        onClick={() => {
                          onAskFinGPT({
                            objectId: selectedQuote.objectId,
                            label: selectedQuote.label,
                            prompt: `/rerun 请结合最新底稿重写「${selectedQuote.text}」：`,
                          });
                          setSelectedQuote(null);
                        }}
                      >
                        重写
                      </button>
                      <button
                        type="button"
                        className="rwb-reader-sel-btn is-primary"
                        onClick={() => {
                          onAskFinGPT({
                            objectId: selectedQuote.objectId,
                            label: selectedQuote.label,
                            prompt: `关于「${selectedQuote.text}」：`,
                          });
                          setSelectedQuote(null);
                        }}
                      >
                        问 FinGPT
                      </button>
                      <button
                        type="button"
                        className="rwb-reader-sel-close"
                        aria-label="关闭划词条"
                        onClick={() => setSelectedQuote(null)}
                      >
                        <ShellIcon name="close" />
                      </button>
                    </div>
                  </div>
                )}
                {office.isSpreadsheet && office.currentItem && onAskFinGPT && (
                  <div className="rwb-reader-xlsx-cite" data-xlsx-cite-bar="">
                    <span className="rwb-reader-xlsx-cite-info rwb-ellipsis">
                      <strong className="rwb-mono-num">{office.currentItem.label}</strong>
                      <span>{office.currentItem.value || '（空）'}</span>
                    </span>
                    <button
                      type="button"
                      className="rwb-reader-sel-btn is-primary"
                      data-xlsx-cite-fingpt=""
                      onClick={() => {
                        const it = office.currentItem!;
                        const coord = `${filename}!${it.label}`;
                        onAskFinGPT({
                          objectId: it.id,
                          label: coord,
                          prompt: `请引用底稿数据 @${coord}（当前值：${it.value || '空'}）更新正文表述：`,
                        });
                      }}
                    >
                      引用到 FinGPT
                    </button>
                  </div>
                )}
                {blocks.map((block) => {
                  if (block.kind === 'heading') {
                    return (
                      <h2 key={block.key} className="rwb-reader-section-title">
                        {block.title}
                      </h2>
                    );
                  }

                  if (block.kind === 'chart_table') {
                    return (
                      <ReaderChartTableBlock
                        key={block.key}
                        block={block}
                        changes={changes}
                        group={group}
                        filename={filename}
                        active={active}
                        editingId={editingId}
                        frozen={frozen}
                        office={office}
                        setEditingId={setEditingId}
                      />
                    );
                  }

                  if (block.kind === 'word_table') {
                    return (
                      <ReaderWordTableBlock
                        key={block.key}
                        block={block}
                        changes={changes}
                        active={active}
                        editingId={editingId}
                        frozen={frozen}
                        replaceMap={opsByItemId.replaceMap}
                        office={office}
                        setEditingId={setEditingId}
                      />
                    );
                  }

                  if (block.kind === 'table') {
                    return (
                      <ReaderGenericTableBlock
                        key={block.key}
                        block={block}
                        changes={changes}
                        active={active}
                        editingId={editingId}
                        frozen={frozen}
                        office={office}
                        setEditingId={setEditingId}
                      />
                    );
                  }

                  const { item, paraIndex } = block;
                  const edit = changes[item.id];
                  const value = edit?.value ?? item.value;
                  const isSelected = active === item.id;
                  const isEditing = editingId === item.id && !frozen;
                  const replaceOp = opsByItemId.replaceMap.get(item.id);
                  const insertOps = opsByItemId.insertMap.get(item.id) || [];
                  const commentOps = opsByItemId.commentMap.get(item.id) || [];
                  const isPulsed =
                    Boolean(pulsedOpId) &&
                    (replaceOp?.op_id === pulsedOpId ||
                      insertOps.some((op) => op.op_id === pulsedOpId) ||
                      commentOps.some((op) => op.op_id === pulsedOpId));

                  const diffSegments = replaceOp
                    ? replaceOp.diff_segments?.length
                      ? replaceOp.diff_segments
                      : computeInlineDiffSegments(replaceOp.original_text ?? value, replaceOp.new_text ?? '')
                    : null;
                  const replaceNumMeta = numericBadgeMeta(replaceOp?.numeric_check);

                  return (
                    <div
                      key={item.id}
                      className={[
                        'rwb-reader-block',
                        isSelected ? 'is-selected' : '',
                        edit ? 'is-dirty' : '',
                        replaceOp ? 'is-has-tc' : '',
                        isPulsed ? 'is-tc-pulse' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      data-reader-para-id={item.id}
                      data-reader-para-index={paraIndex}
                      data-tc-op-id={replaceOp?.op_id || undefined}
                    >
                      <div
                        className="rwb-re-prose-view rwb-reader-para"
                        onClick={() => office.setActive(item.id)}
                        onDoubleClick={() => {
                          if (!frozen && !replaceOp) {
                            office.setActive(item.id);
                            setEditingId(item.id);
                          }
                        }}
                      >
                        {isEditing ? (
                          <textarea
                            className="rwb-reader-inline-edit"
                            autoFocus
                            rows={Math.min(14, Math.max(2, Math.ceil(value.length / 42) + 1))}
                            value={value}
                            aria-label={item.label}
                            onChange={(e) => office.patchChange(item.id, e.target.value)}
                            onBlur={() => setEditingId(null)}
                            onKeyDown={(e) => {
                              if (e.key === 'Escape') setEditingId(null);
                            }}
                          />
                        ) : diffSegments ? (
                          <p className={proseTierClass(item, value)} data-inline-track-change="">
                            {diffSegments.map((seg, idx) =>
                              seg.op === 'del' ? (
                                <del key={idx} className="rwb-tc-del">
                                  {seg.text}
                                </del>
                              ) : seg.op === 'ins' ? (
                                <ins key={idx} className="rwb-tc-ins">
                                  {seg.text}
                                </ins>
                              ) : (
                                <span key={idx}>{seg.text}</span>
                              ),
                            )}
                          </p>
                        ) : /^\{\{[^}]+\}\}$/.test(value.trim()) ? (
                          <div className="rwb-reader-ph-card" data-reader-placeholder-card="">
                            <div className="rwb-reader-ph-card-main">
                              <span className="rwb-reader-ph-name">
                                {value.trim().slice(2, -2).trim()}
                              </span>
                              <span className="rwb-reader-ph-state">待撰写</span>
                            </div>
                            {!locked && (
                              <div className="rwb-reader-ph-card-actions">
                                {onAskFinGPT && (
                                  <button
                                    type="button"
                                    className="rwb-reader-ph-action is-primary"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onAskFinGPT({
                                        objectId: item.id,
                                        label: value.trim(),
                                        prompt: `/rerun 请结合最新底稿撰写 ${value.trim()}：`,
                                      });
                                    }}
                                  >
                                    AI 填稿
                                  </button>
                                )}
                                {onOpenSlotRuleByObject && (
                                  <button
                                    type="button"
                                    className="rwb-reader-ph-action"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onOpenSlotRuleByObject(item.id);
                                    }}
                                  >
                                    规则
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                        ) : (
                          <p className={proseTierClass(item, value)}>
                            {formatDisplayProse(value)}
                          </p>
                        )}

                        {isSelected && !locked && edit?.value && edit.value.trim() !== item.value.trim() && (
                          <div className="rwb-reader-rule-hint">
                            <Button
                              size="sm"
                              variant="ghost"
                              pending={office.proposingRule}
                              onClick={(e) => {
                                e.stopPropagation();
                                void office.promoteRule(item);
                              }}
                            >
                              沉淀本次修改为长期规则
                            </Button>
                          </div>
                        )}
                      </div>

                      {/* Inline Track Change Action Pill */}
                      {replaceOp && (
                        <div className="rwb-tc-action-pill" data-tc-action-bar={replaceOp.op_id}>
                          <span className="rwb-tc-pill-meta">
                            <span>AI 修订</span>
                            {replaceNumMeta && (
                              <span className={`rwb-tc-num-status is-${replaceNumMeta.tone}`}>
                                · {replaceNumMeta.label}
                              </span>
                            )}
                            {replaceOp.reason && (
                              <span className="rwb-tc-reason rwb-ellipsis" data-tooltip={replaceOp.reason}>
                                · {replaceOp.reason}
                              </span>
                            )}
                          </span>
                          <div className="rwb-tc-pill-btns">
                            <button
                              type="button"
                              className="rwb-tc-btn is-accept"
                              disabled={locked || applyingOpId === replaceOp.op_id}
                              data-tc-accept-op={replaceOp.op_id}
                              onClick={(e) => {
                                e.stopPropagation();
                                onAcceptOp(replaceOp);
                              }}
                            >
                              ✓ 接受
                            </button>
                            <button
                              type="button"
                              className="rwb-tc-btn is-reject"
                              disabled={applyingOpId === replaceOp.op_id}
                              data-tc-reject-op={replaceOp.op_id}
                              onClick={(e) => {
                                e.stopPropagation();
                                onRejectOp(replaceOp.op_id);
                              }}
                            >
                              ✕ 拒绝
                            </button>
                          </div>
                        </div>
                      )}

                      {/* Inline Inserted Paragraphs */}
                      {insertOps.map((insOp) => {
                        const insMeta = numericBadgeMeta(insOp.numeric_check);
                        return (
                          <div
                            key={insOp.op_id}
                            className={`rwb-reader-inserted-block${pulsedOpId === insOp.op_id ? ' is-tc-pulse' : ''}`}
                            data-tc-op-id={insOp.op_id}
                          >
                            <p className="rwb-reader-prose is-body">
                              <ins className="rwb-tc-ins">{insOp.new_text}</ins>
                            </p>
                            <div className="rwb-tc-action-pill" data-tc-action-bar={insOp.op_id}>
                              <span className="rwb-tc-pill-meta">
                                <span>AI 新增段落</span>
                                {insMeta && (
                                  <span className={`rwb-tc-num-status is-${insMeta.tone}`}>
                                    · {insMeta.label}
                                  </span>
                                )}
                              </span>
                              <div className="rwb-tc-pill-btns">
                                <button
                                  type="button"
                                  className="rwb-tc-btn is-accept"
                                  disabled={locked || applyingOpId === insOp.op_id}
                                  data-tc-accept-op={insOp.op_id}
                                  onClick={() => onAcceptOp(insOp)}
                                >
                                  ✓ 接受
                                </button>
                                <button
                                  type="button"
                                  className="rwb-tc-btn is-reject"
                                  disabled={applyingOpId === insOp.op_id}
                                  data-tc-reject-op={insOp.op_id}
                                  onClick={() => onRejectOp(insOp.op_id)}
                                >
                                  ✕ 拒绝
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}

                      {/* Sleek Margin Comments */}
                      {commentOps.map((cmtOp) => (
                        <aside
                          key={cmtOp.op_id}
                          className={`rwb-margin-comment${pulsedOpId === cmtOp.op_id ? ' is-tc-pulse' : ''}`}
                          data-tc-op-id={cmtOp.op_id}
                          data-margin-comment=""
                        >
                          <div className="rwb-margin-comment-head">
                            <strong>AI 审阅批注</strong>
                            <button
                              type="button"
                              className="rwb-tc-btn"
                              onClick={() => onDismissComment(cmtOp.op_id)}
                            >
                              已解决
                            </button>
                          </div>
                          <p>{cmtOp.comment_text || cmtOp.reason}</p>
                        </aside>
                      ))}
                    </div>
                  );
                })}

                {series.length > 1 && <SeriesPreview data={series} />}
              </div>
            )}

            {officeUrl && (
              <footer className="rwb-reader-word-footer" data-word-running-footer="">
                <div className="rwb-reader-word-footer-lines">
                  {wordFooters.length > 0 ? (
                    wordFooters.map((line, idx) => (
                      <span key={`ftr-${idx}`} className="rwb-reader-word-hf-line">
                        {line}
                      </span>
                    ))
                  ) : (
                    <span className="rwb-reader-word-hf-line">
                      {filename} · 双击段落轻编辑，右侧 FinGPT 将以修订模式标出改动
                    </span>
                  )}
                </div>
                <span className="rwb-reader-word-page-num rwb-mono-num">
                  第 {page + 1} / {Math.max(1, pageCount)} 页
                </span>
              </footer>
            )}
          </article>
        </div>
      )}
    </div>
  );
}
