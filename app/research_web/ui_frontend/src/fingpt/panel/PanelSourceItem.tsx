import React, { useMemo, useState } from 'react';
import { Badge, Button } from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import type { ResearchSource, WorkspaceFileItem } from '../../fingpt-m2-types';
import {
  downloadBlob,
  errorText,
  formatSnapshotCell,
  formatSourceDateShort,
  humanizeSourceProvider,
  humanizeSourceTitle,
  parseDataHubMachineExcerpt,
  pickSnapshotColumns,
  rowsToCsv,
  SNAPSHOT_COLUMN_LABELS,
} from './source-formatters';
import { AgentAttributionBadge } from './PanelStepRows';

export function PanelSourceItem({
  item,
  n,
  detail,
  focused,
  showKindBadge,
  historyId,
  queryRows,
  matchedFile,
  onPreviewFile,
  onExcerpt,
  onLog,
}: {
  item: ResearchSource;
  n: number;
  detail?: string;
  focused: boolean;
  showKindBadge: boolean;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, offset?: number) => Promise<Record<string, unknown>[]>;
  matchedFile?: WorkspaceFileItem;
  onPreviewFile?: (file: WorkspaceFileItem) => void;
  onExcerpt?: () => Promise<void>;
  onLog?: (event: string) => void;
}) {
  const [rows, setRows] = useState<Record<string, unknown>[]>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [excerpting, setExcerpting] = useState(false);
  const url = sanitizeHref(item.url);

  async function inspect() {
    if (rows || !item.datasetId || !queryRows) {
      setExpanded(!expanded);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const result = await queryRows(item.datasetId, historyId, item.row_offset);
      if (!result.length) throw new Error('这条快照记录暂时无法读取。');
      setRows(result);
      setExpanded(true);
    } catch (e) {
      setError(errorText(e));
      onLog?.('source_unavailable');
    } finally {
      setLoading(false);
    }
  }

  async function handleExcerpt() {
    if (!onExcerpt || excerpting) return;
    setExcerpting(true);
    try {
      await onExcerpt();
    } finally {
      setExcerpting(false);
    }
  }

  const displayTitle = item.sourceKind === 'datahub'
    ? humanizeSourceTitle(item.title || item.id)
    : (item.title || item.id);
  const providerLabel = humanizeSourceProvider(item);
  const dateLabel = formatSourceDateShort(item.sourceDate || item.asof || '');
  const machineExcerpt = item.sourceKind === 'datahub'
    ? parseDataHubMachineExcerpt(item.excerpt)
    : { recordLabel: '', rowCount: null, isMachineDump: false };
  const visibleExcerpt = machineExcerpt.isMachineDump ? '' : (item.excerpt || '');
  const channelLabel =
    item.channel &&
    item.channel !== providerLabel &&
    !(item.sourceKind === 'datahub' && /^datahub$/i.test(item.channel.trim()))
      ? item.channel
      : '';
  const kindBadge = !showKindBadge ? null : (
    item.sourceKind === 'datahub' ? (
      <Badge size="sm" tone="info" className="fg-source-kind" data-source-kind="datahub">DataHub</Badge>
    ) : item.sourceKind === 'web' ? (
      <Badge size="sm" tone="warning" className="fg-source-kind" data-source-kind="web">外部网页</Badge>
    ) : item.sourceKind === 'document' ? (
      <Badge size="sm" tone="neutral" className="fg-source-kind" data-source-kind="document">文档</Badge>
    ) : null
  );

  const providerOrigin =
    item.sourceKind === 'datahub'
      ? providerLabel && !/^datahub$/i.test(providerLabel)
        ? `DataHub · ${providerLabel}`
        : 'DataHub'
      : providerLabel;
  const metaParts = [
    providerOrigin,
    channelLabel,
    dateLabel,
    item.accessedAt && !dateLabel ? `访问时间 ${item.accessedAt}` : item.accessedAt ? `访问时间 ${item.accessedAt}` : '',
  ].filter((v) => v && v !== displayTitle && v !== item.title);
  const visitCount = Number(item.visitCount ?? 1) || 1;
  const hasSnapshotRows = Boolean(
    item.datasetId &&
    queryRows &&
    !item.datasetId.includes(':') &&
    machineExcerpt.rowCount !== 0,
  );
  const canInspectRows = Boolean(item.datasetId && queryRows && machineExcerpt.rowCount !== 0);

  const columns = useMemo(() => (rows && rows.length ? pickSnapshotColumns(rows.slice(0, 10)) : []), [rows]);

  return (
    <li
      id={`fg-source-${n}`}
      className="fg-source-card"
      tabIndex={-1}
      data-active={focused}
      data-expanded={expanded ? 'true' : undefined}
      data-clickable={hasSnapshotRows || Boolean(matchedFile && onPreviewFile) || Boolean(url) ? 'true' : undefined}
      data-source-index={n}
      data-source-kind={item.sourceKind || undefined}
    >
      <div
        className="fg-source-row-main"
        onClick={
          hasSnapshotRows
            ? (ev) => {
                if ((ev.target as HTMLElement)?.closest('a, button')) return;
                void inspect();
              }
            : undefined
        }
      >
        <span className="fg-source-id is-num" aria-label={`S${n}`}>{String(n).padStart(2, '0')}</span>
        <div className="fg-source-body" data-snapshot={Boolean(item.datasetId)}>
          <div className="fg-source-head">
            <strong>
              {url ? (
                <a href={url} target="_blank" rel="noopener noreferrer">
                  {displayTitle}
                  {item.sourceKind === 'web' && <ShellIcon name="externalLink" />}
                </a>
              ) : matchedFile && onPreviewFile ? (
                <button type="button" className="fg-link-button" onClick={() => onPreviewFile(matchedFile)}>
                  {displayTitle}
                </button>
              ) : canInspectRows ? (
                <button type="button" className="fg-source-title-btn" onClick={() => void inspect()}>
                  {displayTitle}
                </button>
              ) : (
                displayTitle
              )}
            </strong>
            {kindBadge}
            <AgentAttributionBadge agentLabel={item.agentLabel} harnessId={item.harnessId} collabBranchId={item.collabBranchId} />
          </div>
          {detail ? (
            <div className="fg-source-detail-inline">
              <small className="fg-ref-meta">
                {metaParts.join(' · ')}
                {visitCount > 1 && (
                  <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                    {metaParts.length ? ' · ' : ''}引用 {visitCount} 次
                  </span>
                )}
              </small>
              <p>{detail}</p>
              {item.asof && <small>来源时间 {formatSourceDateShort(item.asof)}</small>}
            </div>
          ) : (
            <small className="fg-ref-meta">
              {metaParts.join(' · ')}
              {visitCount > 1 && (
                <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                  {metaParts.length ? ' · ' : ''}引用 {visitCount} 次
                </span>
              )}
            </small>
          )}
          {visibleExcerpt && <p className="fg-source-excerpt">{visibleExcerpt}</p>}
        </div>
        <div className="fg-source-trail">
          {onExcerpt && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action fg-source-bookmark-btn"
              pending={excerpting}
              aria-label={`摘录 ${displayTitle} 到笔记`}
              data-tooltip="摘录到笔记"
              onClick={() => void handleExcerpt()}
            >
              <ShellIcon name="bookmark" />
            </Button>
          )}
          {matchedFile && onPreviewFile && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              aria-label={`预览文档 ${displayTitle}`}
              data-tooltip="预览文档"
              onClick={() => onPreviewFile(matchedFile)}
            >
              <ShellIcon name="eye" />
            </Button>
          )}
          {hasSnapshotRows ? (
            <button
              type="button"
              className="fg-source-inspect-pill"
              data-source-inspect="true"
              aria-expanded={expanded}
              aria-label={expanded ? '收起数据' : '查看数据'}
              disabled={loading}
              onClick={() => void inspect()}
            >
              <span className="is-num">{loading ? '读取中' : machineExcerpt.recordLabel || '数据'}</span>
              <ShellIcon name="chevronDown" />
            </button>
          ) : machineExcerpt.rowCount === 0 ? (
            <span className="fg-source-empty-tag">无数据</span>
          ) : null}
        </div>
      </div>
      {error && <small role="alert" className="fg-error fg-source-err">{error}</small>}
      {expanded && rows && (
        <div className="fg-source-rows" data-source-rows="true">
          <div className="fg-source-rows-head">
            <small className="is-num">
              {item.row_offset === undefined ? `原始快照前 ${rows.length} 行` : `原始快照第 ${item.row_offset + 1} 行`}
            </small>
            <Button
              size="sm"
              variant="ghost"
              className="fg-source-csv-btn"
              onClick={() => downloadBlob(new Blob([rowsToCsv(rows)], { type: 'text/csv;charset=utf-8' }), `${item.id || 'data'}.csv`)}
            >
              <ShellIcon name="download" />
              导出 CSV
            </Button>
          </div>
          {columns.length > 0 ? (
            <div className="fg-mini-table-wrap">
              <table className="fg-mini-table">
                <thead>
                  <tr>
                    {columns.map((col) => (
                      <th key={col}>{SNAPSHOT_COLUMN_LABELS[col.toLowerCase()] || SNAPSHOT_COLUMN_LABELS[col] || col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(0, 10).map((row, rIdx) => (
                    <tr key={rIdx}>
                      {columns.map((col) => {
                        const cell = formatSnapshotCell(col, row?.[col], row);
                        return (
                          <td
                            key={col}
                            className={cell.numeric ? 'is-num' : undefined}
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
    </li>
  );
}
