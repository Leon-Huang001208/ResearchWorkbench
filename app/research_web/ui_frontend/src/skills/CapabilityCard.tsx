import React from 'react';
import { type Tone } from '../components';
import { ShellIcon } from '../icons';
import type { CapabilityWorkspaceEntry } from '../workspace-types';
import { summarizeSkillCardDesc } from './skills-constants';
import { investorActions } from './skill-guide';

export function CapabilityCard({
  onInvestor,
  item,
  busy,
  pinned,
  onTogglePin,
  onPreview,
}: {
  item: CapabilityWorkspaceEntry;
  onInvestor: (item: CapabilityWorkspaceEntry, compare: boolean) => void;
  busy?: boolean;
  pinned?: boolean;
  onTogglePin?: (id: string) => void;
  onPreview?: (entry: CapabilityWorkspaceEntry) => void;
  onUse?: (entry: CapabilityWorkspaceEntry) => void;
}) {
  const detailProps =
    item.kind === 'tool'
      ? { 'data-tool-detail': item.id }
      : item.kind === 'data'
        ? { 'data-data-capability-detail': item.id }
        : { 'data-skill-detail': item.id };

  const shortcutProps =
    item.kind === 'method'
      ? { 'data-use-method': item.id, 'data-skill-shortcut': item.id }
      : item.kind === 'skill' || item.kind === 'workflow'
        ? { 'data-use-skill': item.id, 'data-skill-shortcut': item.id }
        : {};

  const isHealthy = Boolean(item.available);
  const statusTone: Tone = isHealthy
    ? 'success'
    : ['invalid', 'blocked_dependencies'].includes(item.status)
      ? 'danger'
      : 'neutral';

  const statusText = item.statusLabel || (isHealthy ? '可用' : '暂不可用');
  const shortDesc = summarizeSkillCardDesc(item.description);
  const toolCount = item.tools?.length || 0;
  const formatText = item.formats?.length
    ? item.formats
        .slice(0, 3)
        .map((f) => f.toUpperCase())
        .join(' / ')
    : '';
  const metaParts: string[] = [];
  if (item.sourceKey === 'mine') metaParts.push('自定义');
  if (toolCount > 0) metaParts.push(`${toolCount} 工具`);
  if (formatText) metaParts.push(formatText);
  if (!isHealthy) metaParts.push(statusText);

  return (
    <article
      role="button"
      tabIndex={busy ? -1 : 0}
      className={`capability-workspace-card rwb-skill-card${pinned ? ' is-pinned' : ''}`}
      data-cap-tone={statusTone}
      data-cap-preview-trigger={`${item.kind}:${item.id}`}
      {...detailProps}
      {...shortcutProps}
      onClick={() => !busy && onPreview?.(item)}
      onKeyDown={(e) => {
        if (!busy && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onPreview?.(item);
        }
      }}
    >
      <div className="rwb-skill-card-head">
        <div className="rwb-skill-card-ident">
          <h3 className="rwb-skill-card-title" data-tooltip={item.name}>
            {item.name}
          </h3>
        </div>
        <div className="rwb-skill-card-status">
          {onTogglePin ? (
            <button
              type="button"
              className={`rwb-skill-card-pin${pinned ? ' is-pinned' : ''}`}
              aria-label={pinned ? `取消收藏 ${item.name}` : `收藏 ${item.name}`}
              aria-pressed={Boolean(pinned)}
              title={pinned ? '取消收藏' : '收藏到常用'}
              onClick={(e) => {
                e.stopPropagation();
                onTogglePin(item.id);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation();
                }
              }}
            >
              <ShellIcon name="pin" />
            </button>
          ) : null}
          {statusTone !== 'success' ? (
            <span
              className={`rwb-cap-status-dot is-${statusTone}`}
              title={statusText}
              aria-label={statusText}
            />
          ) : null}
          <span className="rwb-skill-card-arrow" aria-hidden="true">
            <ShellIcon name="arrowRight" />
          </span>
        </div>
      </div>

      <p className="rwb-skill-card-desc" data-tooltip={item.description || undefined}>
        {shortDesc}
      </p>

      {metaParts.length > 0 ? (
        <div className="rwb-skill-card-meta">
          {metaParts.map((part, idx) => (
            <React.Fragment key={`${item.id}-meta-${idx}`}>
              {idx > 0 ? (
                <span className="rwb-skill-card-meta-sep" aria-hidden="true">
                  /
                </span>
              ) : null}
              <span
                className={
                  !isHealthy && idx === metaParts.length - 1
                    ? `rwb-skill-card-meta-status is-${statusTone}`
                    : item.sourceKey === 'mine' && idx === 0
                      ? 'rwb-skill-card-meta-mine'
                      : undefined
                }
              >
                {part}
              </span>
            </React.Fragment>
          ))}
        </div>
      ) : null}
      {investorActions(item, busy, onInvestor)}
    </article>
  );
}
