import React from 'react';
import { Button } from '../components';
import { ShellIcon } from '../icons';
import { safeExternalProps } from '../intel/intel-shared';
import { sanitizeHref } from '../workspace-utils';
import type { NewsCenterEvent, NewsCenterReport } from './newsTypes';

export interface NewsReaderReportsListProps {
  reports: readonly NewsCenterReport[];
  keyPrefix: string;
  formatHM: (ts: number) => string;
}

export function NewsReaderReportsList({
  reports,
  keyPrefix,
  formatHM,
}: NewsReaderReportsListProps) {
  if (!reports.length) return null;
  return (
    <>
      {reports.map((rep, idx) => {
        const safe = sanitizeHref(rep.url);
        return safe ? (
          <a
            key={`${keyPrefix}-${idx}`}
            href={safe}
            {...safeExternalProps(safe)}
            className="rwb-nc-more-report-link"
          >
            <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
            <span className="rwb-nc-more-report-src">{rep.src}</span>
            <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
              {rep.title}
            </span>
          </a>
        ) : (
          <div key={`${keyPrefix}-${idx}`} className="rwb-nc-more-report-link">
            <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
            <span className="rwb-nc-more-report-src">{rep.src}</span>
            <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
              {rep.title}
            </span>
          </div>
        );
      })}
    </>
  );
}

export interface NewsReaderDrawerFooterProps {
  readerEvent: NewsCenterEvent;
  prevReaderEvent: NewsCenterEvent | null;
  nextReaderEvent: NewsCenterEvent | null;
  readerIdx: number;
  totalCount: number;
  copied: boolean;
  readerUrl?: string;
  relatedResearchHref: string;
  translateActionSlot?: React.ReactNode;
  onSelectEvent: (ev: NewsCenterEvent) => void;
  onCopy: () => void;
  onClose: () => void;
  onSendLogic: (ev: NewsCenterEvent) => void;
  onHandoffFinGPT: (ev: NewsCenterEvent) => void;
}

export function NewsReaderDrawerFooter({
  readerEvent,
  prevReaderEvent,
  nextReaderEvent,
  readerIdx,
  totalCount,
  copied,
  readerUrl,
  relatedResearchHref,
  translateActionSlot,
  onSelectEvent,
  onCopy,
  onClose,
  onSendLogic,
  onHandoffFinGPT,
}: NewsReaderDrawerFooterProps) {
  return (
    <div className="rwb-nc-reader-actions">
      <div className="rwb-nc-reader-pager">
        <Button
          variant="ghost"
          size="sm"
          disabled={!prevReaderEvent}
          data-tooltip="上一条 (↑)"
          onClick={() => {
            if (prevReaderEvent) onSelectEvent(prevReaderEvent);
          }}
        >
          <ShellIcon name="chevronLeft" />
          上一条
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={!nextReaderEvent}
          data-tooltip="下一条 (↓)"
          onClick={() => {
            if (nextReaderEvent) onSelectEvent(nextReaderEvent);
          }}
        >
          下一条
          <ShellIcon name="chevronRight" />
        </Button>
        {readerIdx >= 0 ? (
          <span className="rwb-nc-reader-counter">
            {readerIdx + 1} / {totalCount}
          </span>
        ) : null}
      </div>

      <div className="rwb-nc-reader-actions-right">
        <Button variant="ghost" size="sm" onClick={onCopy}>
          <ShellIcon name={copied ? 'check' : 'copy'} />
          {copied ? '已复制' : '复制'}
        </Button>
        {readerUrl ? (
          <a href={readerUrl} {...safeExternalProps(readerUrl)} className="rwb-nc-action-btn">
            <span>原文</span>
            <ShellIcon name="externalLink" />
          </a>
        ) : null}
        <a href={relatedResearchHref} className="rwb-nc-action-btn" onClick={onClose}>
          <span>查研报</span>
        </a>
        {translateActionSlot}
        <Button
          variant="secondary"
          size="sm"
          data-logic-intake-handoff={readerEvent.id}
          aria-label="送入逻辑拆解（Logic OS）"
          data-tooltip="送入逻辑拆解（Logic OS）"
          onClick={() => onSendLogic(readerEvent)}
        >
          <ShellIcon name="layers" />
          入逻辑库
        </Button>
        <Button
          variant="primary"
          size="sm"
          data-discovery-action="harness-analyze"
          onClick={() => onHandoffFinGPT(readerEvent)}
        >
          <ShellIcon name="spark" />
          AI 解读
        </Button>
      </div>
    </div>
  );
}
