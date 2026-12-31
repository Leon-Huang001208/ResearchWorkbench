import React from 'react';
import { Badge, Button, StatusBanner } from '../components';
import { DataTable, sanitizeHref, type DataTableColumn, type DataTableRow } from '../workspace-utils';
import type { EventLabDetailModel } from '../workspace-types';
import {
  EVENT_CATEGORIES,
  EVENT_LIFECYCLES,
  EVENT_PRECISIONS,
  MARKETS,
  STATUS_LABELS,
  admissionTone,
  calendarBasisText,
  formatPercent,
  formatRuleLabel,
} from './constants';

const SUMMARY_COLUMNS: DataTableColumn[] = [
  { key: 'rule', label: '窗口' },
  { key: 'n', label: '样本', align: 'right' },
  { key: 'mean', label: '均值', align: 'right' },
  { key: 'median', label: '中位数', align: 'right' },
  { key: 'down', label: '下跌次数', align: 'right' },
];

export function EventDetailMetaHeader({
  detail,
  onViewVersions,
  onViewLatest,
}: {
  detail: EventLabDetailModel;
  onViewVersions?: (eventId: string) => void;
  onViewLatest?: (eventId: string) => void;
}) {
  const event = detail.event;
  const isEventMeta = detail.kind === 'event_detail' || detail.kind === 'event_historical';

  return (
    <>
      {detail.validationStatus ? (
        <div className="event-lab-detail-meta">
          <Badge tone={admissionTone(detail.validationStatus)}>
            {STATUS_LABELS[detail.validationStatus] || detail.validationStatus}
          </Badge>
        </div>
      ) : null}

      {detail.calendarBasis ? (
        <p className="rwb-muted">日历口径：{calendarBasisText(detail.calendarBasis)}</p>
      ) : null}

      {isEventMeta && event ? (
        <div className="event-lab-event-meta">
          <p>
            {detail.kind === 'event_historical' ? '历史只读版本' : '当前读取版本'}{' '}
            {detail.revision ?? event.revision ?? '—'} ·{' '}
            {event.occurrenceStart || event.occursAt || '时间待核实'}
            {event.occurrenceEnd ? ` 至 ${event.occurrenceEnd}` : ''} ·{' '}
            {(event.category && EVENT_CATEGORIES[event.category]) || event.category || '类别待核实'} ·{' '}
            {(event.lifecycle && EVENT_LIFECYCLES[event.lifecycle]) || event.lifecycle || '状态待核实'}
          </p>
          <p>
            时间精度：{(event.datePrecision && EVENT_PRECISIONS[event.datePrecision]) || '待核实'} ·
            相关市场：{(event.markets || []).map((id) => MARKETS[id] || id).join('、') || '待核实'} ·
            人工处理：{(event.admission && STATUS_LABELS[event.admission]) || '待确认'}
          </p>
          <p>{event.description || '暂无说明'}</p>
          <p className="rwb-muted">
            首次取得：{event.firstObserved || '待核实'}；公告／首次公开：
            {event.sourcePublishedAt || '未知'}。人工处理不授予历史时点或评分资格。
          </p>
          <div className="button-row">
            {detail.id ? (
              <Button
                variant="ghost"
                size="sm"
                data-event-versions={detail.id}
                onClick={() => onViewVersions?.(detail.id!)}
              >
                查看版本历史
              </Button>
            ) : null}
            {detail.id ? (
              <Button
                variant="ghost"
                size="sm"
                data-event-latest={detail.id}
                onClick={() => onViewLatest?.(detail.id!)}
              >
                {detail.kind === 'event_historical' ? '读取当前版本' : '重新读取当前版本'}
              </Button>
            ) : null}
          </div>
          {event.supersededBy ? (
            <StatusBanner tone="warning">
              此事件已由合并或拆分替代，保留历史记录。
            </StatusBanner>
          ) : null}
        </div>
      ) : null}
    </>
  );
}

export function EventDetailResultsBody({
  detail,
  onViewLatest,
  onViewVersion,
  onOpenEventDetail,
  onViewStudyRun,
  onContinueSource,
}: {
  detail: EventLabDetailModel;
  onViewLatest?: (eventId: string) => void;
  onViewVersion?: (eventId: string, revision: number) => void;
  onOpenEventDetail?: (eventId: string) => void;
  onViewStudyRun?: (runId: string) => void;
  onContinueSource?: (jobId: string) => void;
}) {
  const jsonHref = sanitizeHref(detail.exportJsonHref);
  const csvHref = sanitizeHref(detail.exportCsvHref);

  const summaryRows: DataTableRow[] = (detail.summaryRows || []).map((stat) => ({
    id: stat.rule,
    cells: {
      rule: stat.ruleLabel || formatRuleLabel(stat.rule),
      n: String(stat.n),
      mean: formatPercent(stat.mean),
      median: formatPercent(stat.median),
      down: String(stat.down),
    },
  }));

  return (
    <>
      {detail.kind === 'event_versions' && detail.versions?.length ? (
        <div className="event-lab-versions">
          <h3>事件版本历史</h3>
          <p className="rwb-muted">历史版本只读；打开后显示该次保存的事实与来源状态。</p>
          {detail.id ? (
            <Button
              variant="ghost"
              size="sm"
              data-event-latest={detail.id}
              onClick={() => onViewLatest?.(detail.id!)}
            >
              读取当前版本
            </Button>
          ) : null}
          <ul className="event-lab-hairline-list">
            {detail.versions.map((ver) => (
              <li key={ver.revision}>
                <Button
                  variant="ghost"
                  size="sm"
                  data-event-id={detail.id}
                  data-event-version={String(ver.revision)}
                  onClick={() => detail.id && onViewVersion?.(detail.id, ver.revision)}
                >
                  版本 {ver.revision} · {ver.title}
                </Button>
                {ver.revisionReason ? <span className="rwb-muted"> · {ver.revisionReason}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {detail.kind === 'event_split' && detail.splitChildren?.length ? (
        <div className="event-lab-split-children">
          <p>拆分完成；子事件仍须确认与冻结。</p>
          <ul className="event-lab-hairline-list">
            {detail.splitChildren.map((child) => (
              <li key={child.id}>
                <Button
                  variant="ghost"
                  size="sm"
                  data-event-detail={child.id}
                  onClick={() => onOpenEventDetail?.(child.id)}
                >
                  {child.title} · 版本 {child.revision}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {detail.kind === 'study_history' && detail.historyRuns?.length ? (
        <ul className="event-lab-history-list event-lab-hairline-list">
          {detail.historyRuns.map((run) => (
            <li key={run.id}>
              <Button
                variant="ghost"
                size="sm"
                data-study-run={run.id}
                onClick={() => onViewStudyRun?.(run.id)}
              >
                {run.label}
              </Button>
            </li>
          ))}
        </ul>
      ) : null}

      {summaryRows.length > 0 ? (
        <DataTable columns={SUMMARY_COLUMNS} rows={summaryRows} ariaLabel="事件窗口描述统计" />
      ) : null}

      {jsonHref || csvHref ? (
        <div className="button-row">
          {jsonHref ? (
            <a className="rwb-button" data-variant="ghost" href={jsonHref}>
              导出可复算 JSON
            </a>
          ) : null}
          {csvHref ? (
            <a className="rwb-button" data-variant="ghost" href={csvHref}>
              导出窗口 CSV
            </a>
          ) : null}
        </div>
      ) : null}

      {detail.canContinueSource && detail.id ? (
        <Button
          variant="secondary"
          data-source-next={detail.id}
          onClick={() => onContinueSource?.(detail.id!)}
        >
          继续本来源下一批
        </Button>
      ) : null}
    </>
  );
}
