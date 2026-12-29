import React, { useEffect, useRef, useState } from 'react';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { ResearchSource } from './fingpt-m2-types';
import {
  SNAPSHOT_COLUMN_LABELS,
  formatSnapshotCell,
  formatSourceDateShort,
  humanizeSourceProvider,
  humanizeSourceTitle,
  parseDataHubMachineExcerpt,
  pickSnapshotColumns,
} from './FinGPTResearchPanel';

export interface FinGPTReaderSourcesPanelProps {
  sources: ResearchSource[];
  activeIndex: number | null;
  locateToken: number;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, rowOffset?: number) => Promise<Record<string, unknown>[]>;
  onClose: () => void;
}

function sourceDisplayNum(src: ResearchSource, idx: number): number {
  const m = String(src.id || '').match(/(\d+)/);
  return m ? Number(m[1]) : idx + 1;
}

function stripInlineMarkdown(raw: string): string {
  return String(raw || '')
    .replace(/\[([^\]]+)\]\s*\([^)]+\)/g, '$1')
    .replace(/[*_`~]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export function FinGPTReaderSourcesPanel({
  sources,
  activeIndex,
  locateToken,
  historyId,
  queryRows,
  onClose,
}: FinGPTReaderSourcesPanelProps) {
  const listRef = useRef<HTMLOListElement>(null);
  const [flashIndex, setFlashIndex] = useState<number | null>(null);
  const [expandedNum, setExpandedNum] = useState<number | null>(null);
  const [rowsByKey, setRowsByKey] = useState<Record<string, Record<string, unknown>[]>>({});
  const [loadingKey, setLoadingKey] = useState<string>('');
  const [errorByKey, setErrorByKey] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!activeIndex) return;
    setFlashIndex(null);
    let flashStartTimer: number | null = null;
    let flashEndTimer: number | null = null;
    const rafId = window.requestAnimationFrame(() => {
      const listEl = listRef.current;
      const target = listEl?.querySelector<HTMLElement>(`[data-reader-source-num="${activeIndex}"]`);
      if (listEl && target) {
        const listRect = listEl.getBoundingClientRect();
        const itemRect = target.getBoundingClientRect();
        const nextTop = listEl.scrollTop + (itemRect.top - listRect.top) - Math.max(0, (listEl.clientHeight - target.offsetHeight) / 2);
        listEl.scrollTop = Math.max(0, nextTop);
      } else if (target && typeof target.scrollIntoView === 'function') {
        target.scrollIntoView({ block: 'center' });
      }
      // Step 2: after scrolling into view, illuminate once then restore
      flashStartTimer = window.setTimeout(() => {
        setFlashIndex(activeIndex);
        flashEndTimer = window.setTimeout(() => {
          setFlashIndex((prev) => (prev === activeIndex ? null : prev));
        }, 1450);
      }, 140);
    });
    return () => {
      window.cancelAnimationFrame(rafId);
      if (flashStartTimer !== null) window.clearTimeout(flashStartTimer);
      if (flashEndTimer !== null) window.clearTimeout(flashEndTimer);
    };
  }, [activeIndex, locateToken]);

  async function toggleSnapshot(num: number, src: ResearchSource) {
    if (expandedNum === num) {
      setExpandedNum(null);
      return;
    }
    setExpandedNum(num);
    if (!src.datasetId || !queryRows) return;
    const key = `${num}:${src.datasetId}:${src.row_offset ?? ''}`;
    if (rowsByKey[key]) return;
    setLoadingKey(key);
    setErrorByKey((prev) => ({ ...prev, [key]: '' }));
    try {
      const result = await queryRows(src.datasetId, historyId, src.row_offset);
      if (!result || !result.length) {
        setErrorByKey((prev) => ({ ...prev, [key]: '暂无可预览的原始快照行。' }));
      } else {
        setRowsByKey((prev) => ({ ...prev, [key]: result.slice(0, 6) }));
      }
    } catch (err) {
      setErrorByKey((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : '快照读取失败',
      }));
    } finally {
      setLoadingKey((prev) => (prev === key ? '' : prev));
    }
  }

  return (
    <aside className="fg-reader-sources" aria-label="全屏阅读来源列表" data-reader-sources-panel="true">
      <div className="fg-reader-sources-head">
        <span className="fg-reader-sources-title">
          来源 <span className="is-num">{sources.length}</span>
        </span>
        <button
          type="button"
          className="fg-reader-sources-close"
          aria-label="收起来源栏"
          onClick={onClose}
        >
          <ShellIcon name="close" />
        </button>
      </div>
      {sources.length === 0 ? (
        <p className="fg-reader-sources-empty">当前报告暂无关联来源</p>
      ) : (
        <ol ref={listRef} className="fg-reader-sources-list">
          {sources.map((src, idx) => {
            const num = sourceDisplayNum(src, idx);
            const url = sanitizeHref(src.url);
            const displayTitle = stripInlineMarkdown(
              src.sourceKind === 'datahub'
                ? humanizeSourceTitle(src.title || src.id)
                : src.title || src.id,
            );
            const providerOrigin =
              humanizeSourceProvider(src) ||
              (src.sourceKind === 'web' ? '外部网页' : src.sourceKind === 'document' ? '文档' : 'DataHub');
            const machineExcerpt =
              src.sourceKind === 'datahub'
                ? parseDataHubMachineExcerpt(src.excerpt)
                : { recordLabel: '', rowCount: null, isMachineDump: false };
            const dateLabel = formatSourceDateShort(src.sourceDate || src.asof || '');
            const metaBits = [providerOrigin, machineExcerpt.recordLabel, dateLabel].filter(Boolean);
            const key = `${num}:${src.datasetId || ''}:${src.row_offset ?? ''}`;
            const isExpanded = expandedNum === num;
            const rows = rowsByKey[key];
            const cols = rows?.length ? pickSnapshotColumns(rows, 5) : [];
            const isFlashing = flashIndex === num;
            const canPreviewSnapshot = Boolean(src.datasetId && queryRows && machineExcerpt.rowCount !== 0);
            const rawSummary = machineExcerpt.isMachineDump ? '' : String(src.excerpt || '').trim();
            const cleanedSummary = parseDataHubMachineExcerpt(rawSummary).isMachineDump ? '' : stripInlineMarkdown(rawSummary);
            const summaryText = cleanedSummary && cleanedSummary !== displayTitle ? cleanedSummary : '';

            return (
              <li
                key={`${src.id || idx}-${num}-${isFlashing ? locateToken : 0}`}
                className="fg-reader-source-item"
                data-reader-source-num={num}
                data-flash={isFlashing ? 'true' : undefined}
              >
                <div className="fg-reader-source-row">
                  <span className="fg-reader-source-num is-num">[{num}]</span>
                  <div className="fg-reader-source-main">
                    <div className="fg-reader-source-name">
                      {url ? (
                        <a href={url} target="_blank" rel="noopener noreferrer">
                          <span>{displayTitle}</span>
                          <ShellIcon name="externalLink" />
                        </a>
                      ) : canPreviewSnapshot ? (
                        <button
                          type="button"
                          className="fg-reader-source-btn"
                          onClick={() => void toggleSnapshot(num, src)}
                        >
                          {displayTitle}
                        </button>
                      ) : (
                        <span>{displayTitle}</span>
                      )}
                    </div>
                    {metaBits.length > 0 && (
                      <div className="fg-reader-source-meta is-num">{metaBits.join(' · ')}</div>
                    )}
                    {summaryText && <p className="fg-reader-source-excerpt">{summaryText}</p>}
                    {isExpanded && loadingKey === key && (
                      <small className="fg-reader-source-meta">读取快照中…</small>
                    )}
                    {isExpanded && errorByKey[key] && (
                      <small className="fg-reader-source-err" role="alert">
                        {errorByKey[key]}
                      </small>
                    )}
                    {isExpanded && rows && rows.length > 0 && (
                      <div className="fg-citation-hover-snapshot fg-reader-source-snap">
                        {cols.length > 0 ? (
                          <div className="fg-citation-hover-table-wrap">
                            <table className="fg-citation-hover-table">
                              <thead>
                                <tr>
                                  {cols.map((col) => (
                                    <th key={col}>
                                      {SNAPSHOT_COLUMN_LABELS[col.toLowerCase()] || SNAPSHOT_COLUMN_LABELS[col] || col}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody>
                                {rows.map((row, rIdx) => (
                                  <tr key={rIdx}>
                                    {cols.map((col) => {
                                      const cell = formatSnapshotCell(col, row?.[col], row);
                                      return (
                                        <td
                                          key={col}
                                          className={cell.numeric || cell.tabular ? 'is-num' : undefined}
                                          data-tone={cell.tone}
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
                        ) : (
                          <pre>{JSON.stringify(rows, null, 2)}</pre>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </aside>
  );
}
