import React from 'react';
import { ShellIcon } from '../icons';
import type { MemoryRecallItem, MemoryRecallState } from './fingpt-types';

export function FinGPTMemoryRecallBar({
  recall,
  expanded,
  onToggleExpanded,
  onAttachItems,
  onDismiss,
}: {
  recall: MemoryRecallState;
  expanded: boolean;
  onToggleExpanded: () => void;
  onAttachItems: (items: MemoryRecallItem[]) => void;
  onDismiss: () => void;
}) {
  return (
    <div
      className={`fg-memory-recall ${expanded ? 'is-expanded' : ''}`.trim()}
      role="region"
      aria-label="历史研究记忆唤醒"
      data-memory-recall-bar="true"
    >
      <div className="fg-memory-recall-row">
        <button
          type="button"
          className="fg-memory-recall-summary"
          data-memory-recall-toggle="true"
          aria-expanded={expanded}
          onClick={onToggleExpanded}
        >
          <span className="fg-memory-recall-lead-icon" aria-hidden="true">
            <ShellIcon name="history" />
          </span>
          <span className="fg-memory-recall-copy">
            <span>发现</span>
            <strong className="is-num">{recall.items.length}</strong>
            <span>篇关于</span>
            <span className="fg-memory-recall-target">{recall.label}</span>
            <span>的历史研究</span>
          </span>
          <ShellIcon name={expanded ? 'chevronUp' : 'chevronDown'} />
        </button>
        <div className="fg-memory-recall-actions">
          <button
            type="button"
            className="fg-memory-recall-btn"
            data-memory-recall-attach="true"
            onClick={() => onAttachItems(recall.items)}
          >
            一键挂载
          </button>
          <button
            type="button"
            className="fg-memory-recall-dismiss"
            data-memory-recall-dismiss="true"
            aria-label="忽略此历史研究提示"
            onClick={onDismiss}
          >
            <ShellIcon name="close" />
          </button>
        </div>
      </div>
      {expanded && (
        <ul className="fg-memory-recall-list" data-memory-recall-list="true">
          {recall.items.map((item) => {
            const kindIcon = item.kind === 'session' ? 'chat' : item.kind === 'report' ? 'document' : 'book';
            const kindText = item.kind === 'session' ? '历史会话' : item.kind === 'report' ? '内部研报' : '知识库';
            return (
              <li key={item.key} className="fg-memory-recall-item">
                <span className={`fg-memory-recall-item-icon is-${item.kind}`} aria-hidden="true">
                  <ShellIcon name={kindIcon} />
                </span>
                <div className="fg-memory-recall-item-body">
                  <span className="fg-memory-recall-title" title={item.title}>
                    {item.title}
                  </span>
                  <small className="fg-memory-recall-meta">{[kindText, item.subtitle].filter(Boolean).join(' · ')}</small>
                </div>
                <button
                  type="button"
                  className="fg-memory-recall-pick"
                  data-memory-recall-pick={item.id}
                  onClick={() => onAttachItems([item])}
                >
                  + 挂载
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
