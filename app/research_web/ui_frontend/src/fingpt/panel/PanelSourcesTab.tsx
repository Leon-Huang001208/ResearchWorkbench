import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button } from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import type { ResearchSource, WorkspaceFileItem } from '../../fingpt-m2-types';
import {
  downloadBlob,
  formatSnapshotCell,
  formatSourceDateShort,
  formatSourceGapText,
  getSnapshotSortValue,
  humanizeSourceProvider,
  humanizeSourceTitle,
  isSnapshotNumericColumn,
  parseDataHubMachineExcerpt,
  pickSnapshotColumns,
  rowsToCsv,
  SNAPSHOT_COLUMN_LABELS,
  SNAPSHOT_WINDOW_SIZE,
  SOURCE_BATCH_SIZE,
  SOURCE_FILTERS,
  sourceNumber,
  STATUS_LABELS,
} from './source-formatters';
import { AgentAttributionBadge } from './PanelStepRows';

export function PanelSourcesTab({
  hidden,
  running,
  sources,
  sourceDetails,
  focusedSource,
  flashingSource,
  selectedSourceDetail,
  selectedSourceRows,
  selectedSourceLoading,
  selectedSourceError,
  sourceFilter,
  sourceLimit,
  gaps,
  legacyQuality,
  effectiveInputs,
  effectiveArtifacts,
  showAgentAttribution,
  onSourceFilterChange,
  onExpandSourceLimit,
  onOpenSourceDetail,
  onCloseSourceDetail,
  onOpenDrillFile,
  onExcerptToNotes,
}: {
  hidden: boolean;
  running: boolean;
  sources: ResearchSource[];
  sourceDetails: Map<number, string>;
  focusedSource: number;
  flashingSource: number;
  selectedSourceDetail: { item: ResearchSource; n: number } | null;
  selectedSourceRows: Record<string, unknown>[] | null;
  selectedSourceLoading: boolean;
  selectedSourceError: string;
  sourceFilter: 'all' | 'datahub' | 'web' | 'document';
  sourceLimit: number;
  gaps: string[];
  legacyQuality?: string;
  effectiveInputs: WorkspaceFileItem[];
  effectiveArtifacts: WorkspaceFileItem[];
  showAgentAttribution: boolean;
  onSourceFilterChange: (next: 'all' | 'datahub' | 'web' | 'document') => void;
  onExpandSourceLimit: () => void;
  onOpenSourceDetail: (item: ResearchSource, n: number) => void;
  onCloseSourceDetail: () => void;
  onOpenDrillFile: (file: WorkspaceFileItem) => void;
  onExcerptToNotes?: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<void>;
}) {
  const [sourceTableSort, setSourceTableSort] = useState<{ col: string; dir: 'asc' | 'desc' } | null>(null);
  const [snapshotRowLimit, setSnapshotRowLimit] = useState(SNAPSHOT_WINDOW_SIZE);
  const [copiedCellText, setCopiedCellText] = useState('');
  const copiedCellTimerRef = useRef<number | null>(null);
  const [gapsOpen, setGapsOpen] = useState(false);
  const [sourceExcerpting, setSourceExcerpting] = useState(false);

  useEffect(() => {
    setSourceTableSort(null);
    setSnapshotRowLimit(SNAPSHOT_WINDOW_SIZE);
    setCopiedCellText('');
  }, [selectedSourceDetail?.item?.id, selectedSourceDetail?.item?.datasetId, selectedSourceRows]);

  useEffect(() => () => {
    if (copiedCellTimerRef.current !== null) {
      globalThis.clearTimeout(copiedCellTimerRef.current);
    }
  }, []);

  const copySnapshotCell = (text: string) => {
    const clean = (text || '').trim();
    if (!clean || clean === '--') return;
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(clean).catch(() => {});
    }
    setCopiedCellText(clean.length > 18 ? `${clean.slice(0, 18)}…` : clean);
    if (copiedCellTimerRef.current !== null) {
      globalThis.clearTimeout(copiedCellTimerRef.current);
    }
    copiedCellTimerRef.current = globalThis.setTimeout(() => {
      setCopiedCellText('');
      copiedCellTimerRef.current = null;
    }, 1400) as unknown as number;
  };

  const sourceKindCounts = useMemo(() => {
    let datahub = 0;
    let web = 0;
    let doc = 0;
    for (const s of sources) {
      if (s.sourceKind === 'datahub') datahub += 1;
      else if (s.sourceKind === 'web') web += 1;
      else if (s.sourceKind === 'document') doc += 1;
    }
    return { all: sources.length, datahub, web, document: doc };
  }, [sources]);

  const effectiveSourceFilter =
    sourceFilter === 'all' || sourceKindCounts[sourceFilter] > 0 ? sourceFilter : 'all';

  const filteredSources = useMemo(() => {
    if (effectiveSourceFilter === 'all') return sources;
    return sources.filter((s) => s.sourceKind === effectiveSourceFilter);
  }, [sources, effectiveSourceFilter]);

  return (
    <section
      role="tabpanel"
      aria-label="来源"
      data-panel-view="sources"
      hidden={hidden}
    >
      {selectedSourceDetail ? (() => {
        const { item, n } = selectedSourceDetail;
        const displayTitle = item.sourceKind === 'datahub'
          ? humanizeSourceTitle(item.title || item.id)
          : (item.title || item.id);
        const providerLabel = humanizeSourceProvider(item);
        const dateLabel = formatSourceDateShort(item.sourceDate || item.asof || '');
        const machineExcerpt = item.sourceKind === 'datahub'
          ? parseDataHubMachineExcerpt(item.excerpt)
          : { recordLabel: '', rowCount: null, isMachineDump: false };
        const visibleExcerpt = machineExcerpt.isMachineDump ? '' : (item.excerpt || '');
        const detailNote = sourceDetails.get(n);
        const providerOrigin = providerLabel || (item.sourceKind === 'datahub' ? 'DataHub' : '');
        const url = sanitizeHref(item.url);
        const matchedFile = item.sourceKind === 'document'
          ? [...effectiveInputs, ...effectiveArtifacts].find(
              (f) => f.name === item.title || f.path === item.title || f.path === item.url,
            )
          : undefined;
        const columnSampleRows = selectedSourceRows && selectedSourceRows.length
          ? selectedSourceRows.slice(0, Math.min(selectedSourceRows.length, SNAPSHOT_WINDOW_SIZE))
          : [];
        const detailCols = columnSampleRows.length
          ? pickSnapshotColumns(columnSampleRows)
          : [];

        return (
          <div className="fg-source-detail-view" data-source-detail-view="true">
            <div className="fg-source-detail-nav">
              <button
                type="button"
                className="fg-source-detail-back"
                data-source-detail-back="true"
                onClick={onCloseSourceDetail}
              >
                <ShellIcon name="chevronLeft" />
                <span>来源</span>
                <span className="fg-source-detail-num is-num">[{n}]</span>
              </button>
              <div className="fg-source-detail-actions">
                {copiedCellText && (
                  <span className="fg-source-copy-toast" role="status" aria-live="polite">
                    已复制 {copiedCellText}
                  </span>
                )}
                {onExcerptToNotes && item.sourceKind !== 'datahub' && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-source-detail-action-btn"
                    pending={sourceExcerpting}
                    onClick={() => {
                      if (sourceExcerpting) return;
                      setSourceExcerpting(true);
                      void onExcerptToNotes({
                        text: [displayTitle, item.excerpt || detailNote || '', item.url || ''].filter(Boolean).join('\n'),
                        sourceLabel: `S${n} ${displayTitle}`,
                        sourceId: item.id,
                      }).finally(() => setSourceExcerpting(false));
                    }}
                  >
                    <ShellIcon name="bookmark" />
                    <span>摘录</span>
                  </Button>
                )}
                {selectedSourceRows && selectedSourceRows.length > 0 && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-source-detail-action-btn"
                    onClick={() =>
                      downloadBlob(
                        new Blob([rowsToCsv(selectedSourceRows)], { type: 'text/csv;charset=utf-8' }),
                        `${item.id || `S${n}`}.csv`,
                      )
                    }
                  >
                    <ShellIcon name="download" />
                    <span>导出 CSV</span>
                  </Button>
                )}
                {url && (
                  <a
                    className="rwb-button fg-source-detail-action-btn"
                    data-variant="ghost"
                    data-size="sm"
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <ShellIcon name="externalLink" />
                    <span>原文</span>
                  </a>
                )}
                {matchedFile && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-source-detail-action-btn"
                    onClick={() => onOpenDrillFile(matchedFile)}
                  >
                    <ShellIcon name="eye" />
                    <span>打开文档</span>
                  </Button>
                )}
              </div>
            </div>

            <h3 className="fg-source-detail-title">{displayTitle}</h3>
            <dl className="fg-source-detail-kv">
              {providerOrigin && (
                <div className="fg-source-detail-kv-row">
                  <dt>数据来源</dt>
                  <dd>{providerOrigin}</dd>
                </div>
              )}
              {(dateLabel || machineExcerpt.recordLabel || (selectedSourceRows && selectedSourceRows.length > 0)) && (
                <div className="fg-source-detail-kv-row">
                  <dt>快照信息</dt>
                  <dd className="is-num">
                    {[
                      selectedSourceRows && selectedSourceRows.length > 0
                        ? `${selectedSourceRows.length} 行`
                        : machineExcerpt.recordLabel,
                      dateLabel,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </dd>
                </div>
              )}
            </dl>

            {detailNote && <p className="fg-source-detail-copy">{detailNote}</p>}
            {visibleExcerpt && <p className="fg-source-detail-copy">{visibleExcerpt}</p>}

            {selectedSourceLoading && (
              <p className="fg-empty" role="status">正在读取原始数据快照…</p>
            )}
            {selectedSourceError && (
              <p role="alert" className="fg-error">{selectedSourceError}</p>
            )}
            {!selectedSourceLoading && selectedSourceRows && selectedSourceRows.length > 0 && (() => {
              const firstRow = selectedSourceRows[0];
              const noticeBody =
                selectedSourceRows.length === 1 && typeof firstRow?.notice_content === 'string'
                  ? firstRow.notice_content.trim()
                  : '';
              if (noticeBody) {
                const noticeTitle = typeof firstRow.notice_title === 'string' ? firstRow.notice_title.trim() : '';
                const noticeDate = typeof firstRow.notice_date === 'string' ? formatSnapshotCell('notice_date', firstRow.notice_date).text : '';
                const noticePdf = sanitizeHref(
                  typeof firstRow.attach_url_web === 'string'
                    ? firstRow.attach_url_web
                    : typeof firstRow.attach_url === 'string'
                      ? firstRow.attach_url
                      : undefined,
                );
                return (
                  <div className="fg-source-detail-notice" data-source-rows="true">
                    {(noticeTitle || noticeDate || noticePdf) && (
                      <div className="fg-source-detail-notice-head">
                        {noticeTitle && <div className="fg-source-detail-notice-title">{noticeTitle}</div>}
                        <div className="fg-source-detail-notice-meta">
                          {noticeDate && <span className="is-num">{noticeDate}</span>}
                          {noticePdf && (
                            <a href={noticePdf} target="_blank" rel="noopener noreferrer">
                              查看原始 PDF
                            </a>
                          )}
                        </div>
                      </div>
                    )}
                    <div className="fg-source-detail-notice-body">{noticeBody}</div>
                  </div>
                );
              }
              const sortedRows = (() => {
                if (!sourceTableSort) return selectedSourceRows;
                const { col, dir } = sourceTableSort;
                const factor = dir === 'asc' ? 1 : -1;
                return [...selectedSourceRows].sort((a, b) => {
                  const va = getSnapshotSortValue(col, a);
                  const vb = getSnapshotSortValue(col, b);
                  if (va === null && vb === null) return 0;
                  if (va === null) return 1;
                  if (vb === null) return -1;
                  if (typeof va === 'number' && typeof vb === 'number') {
                    return (va - vb) * factor;
                  }
                  return String(va).localeCompare(String(vb), 'zh-Hans-CN', { numeric: true }) * factor;
                });
              })();
              const visibleRows =
                sortedRows.length > SNAPSHOT_WINDOW_SIZE
                  ? sortedRows.slice(0, snapshotRowLimit)
                  : sortedRows;
              const remainingRows = Math.max(0, sortedRows.length - visibleRows.length);
              const totalRowEstimate = Math.max(
                selectedSourceRows.length,
                typeof item.count === 'number' ? item.count : 0,
                typeof machineExcerpt.rowCount === 'number' ? machineExcerpt.rowCount : 0,
              );
              const hasUnfetchedServerRows = totalRowEstimate > selectedSourceRows.length;

              return (
                <div className="fg-source-rows fg-source-detail-table-block" data-source-rows="true">
                  {detailCols.length > 0 ? (
                    <>
                      <div className="fg-mini-table-wrap">
                        <table className="fg-mini-table" data-col-count={detailCols.length}>
                          <thead>
                            <tr>
                              {detailCols.map((col, colIdx) => {
                                const colIsNum = isSnapshotNumericColumn(col, columnSampleRows);
                                const isSorted = sourceTableSort?.col === col;
                                const sortDir = isSorted ? sourceTableSort.dir : null;
                                const colLabel = SNAPSHOT_COLUMN_LABELS[col.toLowerCase()] || SNAPSHOT_COLUMN_LABELS[col] || col;
                                return (
                                  <th
                                    key={col}
                                    className={colIdx > 0 && colIsNum ? 'is-num is-sortable' : 'is-sortable'}
                                    aria-sort={sortDir === 'asc' ? 'ascending' : sortDir === 'desc' ? 'descending' : 'none'}
                                    data-sorted={sortDir || undefined}
                                    onClick={() => {
                                      setSourceTableSort((prev) => {
                                        if (!prev || prev.col !== col) {
                                          return { col, dir: colIsNum ? 'desc' : 'asc' };
                                        }
                                        const firstDir = colIsNum ? 'desc' : 'asc';
                                        const secondDir = colIsNum ? 'asc' : 'desc';
                                        if (prev.dir === firstDir) return { col, dir: secondDir };
                                        return null;
                                      });
                                    }}
                                  >
                                    <span>{colLabel}</span>
                                    {sortDir && (
                                      <span className="fg-th-sort-ind" aria-hidden="true">
                                        {sortDir === 'asc' ? '↑' : '↓'}
                                      </span>
                                    )}
                                  </th>
                                );
                              })}
                            </tr>
                          </thead>
                          <tbody>
                            {visibleRows.map((row, rIdx) => (
                              <tr key={rIdx}>
                                {detailCols.map((col, colIdx) => {
                                  const cell = formatSnapshotCell(col, row?.[col], row);
                                  const isRightNum = colIdx > 0 && (cell.numeric || isSnapshotNumericColumn(col, columnSampleRows));
                                  const isLeftTabular = cell.tabular || (colIdx === 0 && (cell.numeric || isSnapshotNumericColumn(col, columnSampleRows)));
                                  const copyable = cell.text !== '--';
                                  return (
                                    <td
                                      key={col}
                                      className={isRightNum ? 'is-num' : isLeftTabular ? 'is-tabular' : undefined}
                                      data-tone={cell.tone}
                                      data-copyable={copyable ? 'true' : undefined}
                                      title={copyable ? `${cell.text}（点击复制）` : undefined}
                                      onClick={copyable ? () => copySnapshotCell(cell.text) : undefined}
                                    >
                                      {cell.text}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {remainingRows > 0 && (
                        <div className="fg-batch-more">
                          <Button
                            size="sm"
                            variant="ghost"
                            data-snapshot-window-more=""
                            onClick={() => setSnapshotRowLimit((prev) => prev + SNAPSHOT_WINDOW_SIZE)}
                          >
                            {remainingRows > SNAPSHOT_WINDOW_SIZE
                              ? `显示更多（+${SNAPSHOT_WINDOW_SIZE}，剩余 ${remainingRows} 行）`
                              : `显示更多（剩余 ${remainingRows} 行）`}
                          </Button>
                          {remainingRows > SNAPSHOT_WINDOW_SIZE && (
                            <Button
                              size="sm"
                              variant="ghost"
                              data-snapshot-window-all=""
                              onClick={() => setSnapshotRowLimit(sortedRows.length)}
                            >
                              展开全部
                            </Button>
                          )}
                        </div>
                      )}
                      {hasUnfetchedServerRows && (
                        <p className="fg-source-table-footnote">
                          当前已载入 {selectedSourceRows.length} 行（共 {totalRowEstimate} 行），完整数据请点击右上角导出 CSV
                        </p>
                      )}
                    </>
                  ) : (
                    <pre>{JSON.stringify(selectedSourceRows, null, 2)}</pre>
                  )}
                </div>
              );
            })()}
            {!selectedSourceLoading && !selectedSourceError && (!selectedSourceRows || selectedSourceRows.length === 0) && !visibleExcerpt && !detailNote && (
              <p className="fg-empty">
                {machineExcerpt.rowCount === 0 ? '该次查询未返回匹配记录' : '该工具返回结构化结论，无明细行快照'}
              </p>
            )}
          </div>
        );
      })() : (() => {
        const activeSourceKinds = [
          sourceKindCounts.datahub,
          sourceKindCounts.web,
          sourceKindCounts.document,
        ].filter((c) => c > 0).length;
        const showKindFilters = sources.length > 0 && activeSourceKinds >= 2;
        const showSourcesBar = showKindFilters || gaps.length > 0 || Boolean(legacyQuality);
        return (
          <>
            {showSourcesBar && (
              <div className="fg-quality-strip fg-sources-subhead" data-has-gaps={gaps.length > 0}>
                <div className="fg-sources-subhead-row">
                  {showKindFilters && (
                    <div className="fg-filter-pills" role="group" aria-label="按来源类型筛选">
                      {SOURCE_FILTERS.filter((flt) => flt.id === 'all' || sourceKindCounts[flt.id] > 0).map((flt) => {
                        const count = sourceKindCounts[flt.id];
                        const active = effectiveSourceFilter === flt.id;
                        return (
                          <button
                            key={flt.id}
                            type="button"
                            className="fg-filter-pill"
                            data-source-filter={flt.id}
                            aria-pressed={active}
                            onClick={() => onSourceFilterChange(flt.id)}
                          >
                            {flt.label}
                            {count > 0 && <span className="is-num">{count}</span>}
                          </button>
                        );
                      })}
                    </div>
                  )}
                  {(legacyQuality || gaps.length > 0) && (
                    <div className="fg-sources-subhead-right">
                      {legacyQuality && (
                        <Badge size="sm" tone={legacyQuality === 'passed' ? 'success' : 'warning'}>
                          {STATUS_LABELS[legacyQuality] || legacyQuality}
                        </Badge>
                      )}
                      {gaps.length > 0 && (
                        <button
                          type="button"
                          className="fg-sources-gap-trigger"
                          aria-expanded={gapsOpen}
                          onClick={() => setGapsOpen((v) => !v)}
                        >
                          <ShellIcon name="warning" />
                          <span className="is-num">{gaps.length} 项异常</span>
                        </button>
                      )}
                    </div>
                  )}
                </div>
                {gaps.length > 0 && (
                  <ul className="fg-quality-gaps-list" hidden={!gapsOpen}>
                    {gaps.map((gap, idx) => (
                      <li key={idx}>{formatSourceGapText(gap)}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {filteredSources.length === 0 ? (
              <p className="fg-empty">
                {running ? '正在收集资料与引用来源…' : sources.length ? '当前筛选条件下暂无来源' : '本轮暂无参考来源'}
              </p>
            ) : (() => {
              const visibleSources = filteredSources.slice(0, sourceLimit);
              const remainingSources = filteredSources.length - visibleSources.length;
              return (
                <>
                  <ol className="fg-sources">
                    {visibleSources.map((item) => {
                      const n = sourceNumber(item, sources.indexOf(item));
                      const rawDisplayTitle = item.sourceKind === 'datahub'
                        ? humanizeSourceTitle(item.title || item.id)
                        : (item.title || item.id);
                      const displayTitle = String(rawDisplayTitle || '')
                        .replace(/\[([^\]]+)\]\s*\([^)]+\)/g, '$1')
                        .replace(/[*_`~]+/g, '')
                        .replace(/\s+/g, ' ')
                        .trim();
                      const providerLabel = humanizeSourceProvider(item);
                      const dateLabel = formatSourceDateShort(item.sourceDate || item.asof || '');
                      const machineExcerpt = item.sourceKind === 'datahub'
                        ? parseDataHubMachineExcerpt(item.excerpt)
                        : { recordLabel: '', rowCount: null, isMachineDump: false };
                      const providerOrigin =
                        item.sourceKind === 'datahub'
                          ? providerLabel || 'DataHub'
                          : providerLabel || (item.sourceKind === 'web' ? '外部网页' : '文档');
                      const visitCount = Number(item.visitCount ?? 1) || 1;
                      const focused = focusedSource === n;
                      const flashing = flashingSource === n;
                      return (
                        <li
                          key={`${item.id}-${item.datasetId || ''}-${n}`}
                          id={`fg-source-${n}`}
                          className="fg-source-card fg-source-t3-row"
                          tabIndex={-1}
                          data-active={focused}
                          data-flash={flashing ? 'true' : undefined}
                          data-source-index={n}
                          data-source-kind={item.sourceKind || undefined}
                        >
                          <button
                            type="button"
                            className="fg-source-t3-btn"
                            data-source-open={n}
                            onClick={() => onOpenSourceDetail(item, n)}
                          >
                            <div className="fg-source-t3-left">
                              <div className="fg-source-t3-line1">
                                <span className="fg-source-id is-num" aria-label={`S${n}`}>[{n}]</span>
                                <strong className="fg-source-t3-title">{displayTitle}</strong>
                              </div>
                              <div className="fg-source-t3-line2">
                                <span>{providerOrigin}</span>
                                {showAgentAttribution && item.collabBranchId && (
                                  <>
                                    <span aria-hidden="true">·</span>
                                    <AgentAttributionBadge agentLabel={item.agentLabel} harnessId={item.harnessId} collabBranchId={item.collabBranchId} />
                                  </>
                                )}
                                {visitCount > 1 && (
                                  <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                                    · 引用 {visitCount} 次
                                  </span>
                                )}
                              </div>
                            </div>
                            <div className="fg-source-t3-right">
                              <span
                                className={`fg-source-t3-metric is-num${!machineExcerpt.recordLabel && item.sourceKind === 'datahub' ? ' is-subtle' : ''}`}
                              >
                                {machineExcerpt.recordLabel || (item.sourceKind === 'web' ? '网页' : item.sourceKind === 'document' ? '文档' : '结论')}
                              </span>
                              {dateLabel && <span className="fg-source-t3-date is-num">{dateLabel}</span>}
                            </div>
                          </button>
                          {onExcerptToNotes && (
                            <button
                              type="button"
                              className="fg-source-t3-bookmark"
                              aria-label={`摘录 ${displayTitle} 到笔记`}
                              data-tooltip="摘录到笔记"
                              onClick={(ev) => {
                                ev.stopPropagation();
                                void onExcerptToNotes({
                                  text: [displayTitle, item.excerpt || sourceDetails.get(n) || '', item.url || ''].filter(Boolean).join('\n'),
                                  sourceLabel: `S${n} ${displayTitle}`,
                                  sourceId: item.id,
                                });
                              }}
                            >
                              <ShellIcon name="bookmark" />
                            </button>
                          )}
                        </li>
                      );
                    })}
                  </ol>
                  {remainingSources > 0 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="fg-batch-more"
                      data-expand-batch="sources"
                      onClick={onExpandSourceLimit}
                    >
                      展开剩余 {remainingSources} 条来源
                    </Button>
                  )}
                </>
              );
            })()}
          </>
        );
      })()}
    </section>
  );
}

export { SOURCE_BATCH_SIZE };
