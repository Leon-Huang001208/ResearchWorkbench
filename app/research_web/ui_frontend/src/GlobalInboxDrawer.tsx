/**
 * R30.6B Action-Grouped Global Inbox / Todo Drawer.
 *
 * - Triggerable from Topbar (with actionable badge count), mounted via OverlaysHost.
 * - Aggregates repeated retries of the same root-cause delay into a SINGLE actionable todo
 *   while preserving full attempt history.
 * - Keeps independent approvals strictly separate (never merged).
 * - Separates "待处理行动" from "已读 / 历史" (action state and read state are independent).
 * - Supports permission-checked deep links (never navigates into revoked routes).
 */

import { useEffect, useMemo, useState } from 'react';
import { Badge, Button, GlassModal, StateView, StatusBanner, Tabs } from './components';
import { ShellIcon } from './icons';
import { jumpToManagementWithReturnAnchor, type SafeReturnAnchor } from './safe-return';

export type InboxEventKind = 'data_delay' | 'retry_failure' | 'approval' | 'research_todo' | 'notice';
export type InboxEventStatus = 'pending' | 'retrying' | 'resolved' | 'succeeded' | 'dismissed';

export interface RawInboxEvent {
  id: string;
  kind: InboxEventKind;
  title: string;
  summary?: string;
  rootCauseKey?: string;
  status: InboxEventStatus;
  read?: boolean;
  timestamp: string;
  attemptNumber?: number;
  targetHref?: string;
  resourceId?: string;
  impactedItems?: string[];
  ownerLabel?: string;
  dependencyUnknown?: boolean;
}

export interface InboxAttemptRecord {
  id: string;
  timestamp: string;
  status: InboxEventStatus;
  summary: string;
}

export interface AggregatedInboxItem {
  id: string;
  kind: InboxEventKind;
  title: string;
  summary: string;
  rootCauseKey?: string;
  status: InboxEventStatus;
  isActionable: boolean;
  isRead: boolean;
  attemptCount: number;
  attempts: InboxAttemptRecord[];
  impactedItems: string[];
  ownerLabel?: string;
  dependencyUnknown?: boolean;
  targetHref?: string;
  resourceId?: string;
  firstAt: string;
  latestAt: string;
}

export interface AggregatedInboxState {
  actionItems: AggregatedInboxItem[];
  historyItems: AggregatedInboxItem[];
  actionableCount: number;
  unreadHistoryCount: number;
}

export interface GlobalInboxDrawerProps {
  open: boolean;
  events?: RawInboxEvent[];
  canAccessRoute?: (href: string, resourceId?: string) => boolean;
  currentReturnContext?: Omit<SafeReturnAnchor, 'createdAt' | 'targetManagementRoute'> | null;
  onClose: () => void;
  onNavigate?: (href: string) => void;
  onActionResolve?: (itemId: string) => void;
  onMarkRead?: (itemId: string) => void;
}

export const GLOBAL_INBOX_TOGGLE_EVENT = 'rwb-toggle-global-inbox';
export const GLOBAL_INBOX_COUNT_EVENT = 'rwb-global-inbox-count';

const ACTIONABLE_STATUSES = new Set<InboxEventStatus>(['pending', 'retrying']);
const AGGREGATABLE_KINDS = new Set<InboxEventKind>(['data_delay', 'retry_failure']);

export function aggregateInboxItems(rawEvents: RawInboxEvent[]): AggregatedInboxState {
  const groupedByCause = new Map<string, AggregatedInboxItem>();
  const standalone: AggregatedInboxItem[] = [];

  const sorted = [...(rawEvents || [])].sort((a, b) =>
    String(a.timestamp || '').localeCompare(String(b.timestamp || '')),
  );

  for (const event of sorted) {
    if (!event || !event.id) continue;
    const isActionStatus = ACTIONABLE_STATUSES.has(event.status) && event.kind !== 'notice';
    const isRead = Boolean(event.read);
    const attempt: InboxAttemptRecord = {
      id: event.id,
      timestamp: event.timestamp,
      status: event.status,
      summary: event.summary || event.title,
    };

    // Approvals NEVER merge — each independent approval stays its own actionable item.
    const canAggregate =
      AGGREGATABLE_KINDS.has(event.kind) &&
      typeof event.rootCauseKey === 'string' &&
      event.rootCauseKey.trim().length > 0;

    if (canAggregate) {
      const causeKey = event.rootCauseKey!.trim();
      const existing = groupedByCause.get(causeKey);
      if (existing) {
        existing.attemptCount += 1;
        existing.attempts.push(attempt);
        existing.latestAt = event.timestamp >= existing.latestAt ? event.timestamp : existing.latestAt;
        existing.firstAt = event.timestamp < existing.firstAt ? event.timestamp : existing.firstAt;
        existing.status = event.status;
        // If latest attempt succeeded/resolved, the root-cause todo transitions out of actionable into history.
        existing.isActionable = ACTIONABLE_STATUSES.has(event.status);
        existing.isRead = existing.isRead && isRead;
        existing.summary = event.summary || existing.summary;
        if (event.targetHref) existing.targetHref = event.targetHref;
        if (event.ownerLabel) existing.ownerLabel = event.ownerLabel;
        if (event.dependencyUnknown) existing.dependencyUnknown = true;
        if (Array.isArray(event.impactedItems)) {
          existing.impactedItems = Array.from(new Set([...existing.impactedItems, ...event.impactedItems]));
        }
        continue;
      }

      groupedByCause.set(causeKey, {
        id: `cause:${causeKey}`,
        kind: event.kind,
        title: event.title,
        summary: event.summary || event.title,
        rootCauseKey: causeKey,
        status: event.status,
        isActionable: isActionStatus,
        isRead,
        attemptCount: 1,
        attempts: [attempt],
        impactedItems: Array.isArray(event.impactedItems) ? [...new Set(event.impactedItems)] : [],
        ownerLabel: event.ownerLabel,
        dependencyUnknown: event.dependencyUnknown,
        targetHref: event.targetHref,
        resourceId: event.resourceId,
        firstAt: event.timestamp,
        latestAt: event.timestamp,
      });
      continue;
    }

    standalone.push({
      id: event.id,
      kind: event.kind,
      title: event.title,
      summary: event.summary || event.title,
      rootCauseKey: event.rootCauseKey,
      status: event.status,
      isActionable: isActionStatus,
      isRead,
      attemptCount: 1,
      attempts: [attempt],
      impactedItems: Array.isArray(event.impactedItems) ? [...new Set(event.impactedItems)] : [],
      ownerLabel: event.ownerLabel,
      dependencyUnknown: event.dependencyUnknown,
      targetHref: event.targetHref,
      resourceId: event.resourceId,
      firstAt: event.timestamp,
      latestAt: event.timestamp,
    });
  }

  const allItems = [...groupedByCause.values(), ...standalone].sort((a, b) =>
    String(b.latestAt || '').localeCompare(String(a.latestAt || '')),
  );

  const actionItems = allItems.filter((item) => item.isActionable);
  const historyItems = allItems.filter((item) => !item.isActionable);

  return {
    actionItems,
    historyItems,
    actionableCount: actionItems.length,
    unreadHistoryCount: historyItems.filter((item) => !item.isRead).length,
  };
}

export function resolveInboxDeepLink(
  item: Pick<AggregatedInboxItem, 'targetHref' | 'resourceId'>,
  canAccessRoute: (href: string, resourceId?: string) => boolean = () => true,
): { allowed: boolean; href: string | null; reason?: string } {
  const href = String(item.targetHref || '').trim();
  if (!href || !href.startsWith('#/')) {
    return { allowed: false, href: null, reason: '该条目未绑定可跳转路由。' };
  }
  if (!canAccessRoute(href, item.resourceId)) {
    return { allowed: false, href: null, reason: '当前账号无权访问目标资源，或该资源权限已被撤销。' };
  }
  return { allowed: true, href };
}

function inboxKindLabel(kind: InboxEventKind): string {
  if (kind === 'approval') return '待审批';
  if (kind === 'data_delay' || kind === 'retry_failure') return '数据延迟';
  if (kind === 'research_todo') return '研究待办';
  return '通知';
}

function inboxKindTone(kind: InboxEventKind, status: InboxEventStatus): 'neutral' | 'warning' | 'danger' | 'success' {
  if (status === 'resolved' || status === 'succeeded') return 'success';
  if (kind === 'data_delay' || kind === 'retry_failure') return 'warning';
  if (kind === 'approval') return 'danger';
  return 'neutral';
}

export function GlobalInboxDrawer({
  open,
  events = [],
  canAccessRoute = () => true,
  currentReturnContext = null,
  onClose,
  onNavigate,
  onActionResolve,
  onMarkRead,
}: GlobalInboxDrawerProps) {
  const [activeTab, setActiveTab] = useState<'actions' | 'history'>('actions');
  const [resolvedIds, setResolvedIds] = useState<string[]>([]);
  const [readIds, setReadIds] = useState<string[]>([]);
  const [linkWarning, setLinkWarning] = useState('');

  const effectiveEvents = useMemo(
    () =>
      events.map((ev) => {
        const causeId =
          AGGREGATABLE_KINDS.has(ev.kind) && ev.rootCauseKey ? `cause:${ev.rootCauseKey.trim()}` : ev.id;
        const isResolvedLocally = resolvedIds.includes(ev.id) || resolvedIds.includes(causeId);
        const isReadLocally = readIds.includes(ev.id) || readIds.includes(causeId);
        return {
          ...ev,
          status: isResolvedLocally ? ('resolved' as const) : ev.status,
          read: ev.read || isReadLocally,
        };
      }),
    [events, resolvedIds, readIds],
  );

  const aggregated = useMemo(() => aggregateInboxItems(effectiveEvents), [effectiveEvents]);

  useEffect(() => {
    try {
      if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        window.dispatchEvent(
          new CustomEvent(GLOBAL_INBOX_COUNT_EVENT, {
            detail: { actionableCount: aggregated.actionableCount },
          }),
        );
      }
    } catch {
      /* ignore in headless environments */
    }
  }, [aggregated.actionableCount]);

  const handleOpenLink = (item: AggregatedInboxItem) => {
    setLinkWarning('');
    const check = resolveInboxDeepLink(item, canAccessRoute);
    if (!check.allowed || !check.href) {
      setLinkWarning(check.reason || '当前无权打开目标页面。');
      return;
    }
    const isManagementJump = check.href.startsWith('#/settings/');
    if (isManagementJump && currentReturnContext) {
      jumpToManagementWithReturnAnchor(currentReturnContext, check.href, { navigate: onNavigate });
    } else if (onNavigate) {
      onNavigate(check.href);
    } else if (typeof window !== 'undefined' && window.location) {
      window.location.hash = check.href;
    }
    onClose();
  };

  const handleCompleteAction = (item: AggregatedInboxItem) => {
    setResolvedIds((prev) => (prev.includes(item.id) ? prev : [...prev, item.id]));
    onActionResolve?.(item.id);
  };

  const handleMarkRead = (item: AggregatedInboxItem) => {
    setReadIds((prev) => (prev.includes(item.id) ? prev : [...prev, item.id]));
    onMarkRead?.(item.id);
  };

  const visibleItems = activeTab === 'actions' ? aggregated.actionItems : aggregated.historyItems;

  return (
    <GlassModal
      open={open}
      drawer
      size="md"
      className="rwb-inbox-drawer"
      title={(
        <span className="rwb-inbox-title-row">
          <span>全局待办与提醒</span>
          <Badge tone={aggregated.actionableCount > 0 ? 'warning' : 'neutral'} data-inbox-action-count="">
            {aggregated.actionableCount} 项待处理
          </Badge>
        </span>
      )}
      onClose={onClose}
      footer={(
        <div className="rwb-inbox-footer">
          <a href="#/today" className="rwb-button" data-size="sm" data-variant="ghost" onClick={onClose}>
            打开今日总览
          </a>
          <Button size="sm" variant="secondary" onClick={onClose}>
            关闭
          </Button>
        </div>
      )}
    >
      <div className="rwb-inbox-body" data-global-inbox-drawer="">
        <Tabs
          label="待办与历史分类"
          value={activeTab}
          onChange={(next) => {
            setLinkWarning('');
            setActiveTab(next === 'history' ? 'history' : 'actions');
          }}
          items={[
            { value: 'actions', label: `待处理行动 (${aggregated.actionableCount})` },
            { value: 'history', label: `已读 / 历史 (${aggregated.historyItems.length})` },
          ]}
        />

        {linkWarning ? (
          <StatusBanner tone="warning" title="访问受限" onDismiss={() => setLinkWarning('')}>
            {linkWarning}
          </StatusBanner>
        ) : null}

        {visibleItems.length === 0 ? (
          <StateView
            variant="empty"
            title={activeTab === 'actions' ? '暂无待处理行动' : '暂无已读或历史记录'}
          >
            {activeTab === 'actions'
              ? '同根因的数据延迟重试会自动归并为单条待办；独立审批将分项列示。'
              : '已完成或成功恢复的事项会自动沉淀到此处供审计回看。'}
          </StateView>
        ) : (
          <div className="rwb-inbox-list" role="list">
            {visibleItems.map((item) => (
              <article
                key={item.id}
                className="rwb-inbox-item"
                role="listitem"
                data-inbox-item-id={item.id}
                data-inbox-item-kind={item.kind}
              >
                <div className="rwb-inbox-item-head">
                  <div className="rwb-inbox-item-title-wrap">
                    <Badge tone={inboxKindTone(item.kind, item.status)}>
                      {inboxKindLabel(item.kind)}
                    </Badge>
                    <h3 className="rwb-inbox-item-title" data-tooltip={item.title}>
                      {item.title}
                    </h3>
                  </div>
                  <span className="rwb-inbox-item-time">{item.latestAt.slice(0, 16).replace('T', ' ')}</span>
                </div>

                <p className="rwb-inbox-item-summary">{item.summary}</p>

                <div className="rwb-inbox-item-meta">
                  {item.attemptCount > 1 ? (
                    <Badge tone="warning" data-inbox-attempt-count={String(item.attemptCount)}>
                      已归并 {item.attemptCount} 次重试
                    </Badge>
                  ) : null}
                  {item.ownerLabel ? <span>责任人：{item.ownerLabel}</span> : null}
                  {item.impactedItems.length > 0 ? (
                    <span>受影响：{item.impactedItems.join('、')}</span>
                  ) : null}
                  {item.dependencyUnknown ? (
                    <Badge tone="neutral">依赖关系不完整（含未知项）</Badge>
                  ) : null}
                </div>

                {item.attempts.length > 1 ? (
                  <details className="rwb-inbox-attempts">
                    <summary>查看全部 {item.attempts.length} 条重试记录</summary>
                    <ol className="rwb-inbox-attempt-list">
                      {item.attempts.map((att, idx) => (
                        <li key={att.id}>
                          <span className="rwb-inbox-attempt-idx">#{idx + 1}</span>
                          <span>{att.timestamp.slice(11, 19) || att.timestamp}</span>
                          <span>{att.summary}</span>
                        </li>
                      ))}
                    </ol>
                  </details>
                ) : null}

                <div className="rwb-inbox-item-actions">
                  {item.targetHref ? (
                    <Button
                      size="sm"
                      variant="primary"
                      data-inbox-open-link={item.id}
                      onClick={() => handleOpenLink(item)}
                    >
                      <ShellIcon name="externalLink" />
                      <span>{item.kind === 'approval' ? '去审批' : '去处理'}</span>
                    </Button>
                  ) : null}
                  {item.isActionable ? (
                    <>
                      {!item.isRead ? (
                        <Button size="sm" variant="ghost" onClick={() => handleMarkRead(item)}>
                          标已读
                        </Button>
                      ) : (
                        <span className="rwb-inbox-read-tag">已读·待办未完成</span>
                      )}
                      <Button
                        size="sm"
                        variant="secondary"
                        data-inbox-resolve={item.id}
                        onClick={() => handleCompleteAction(item)}
                      >
                        完成
                      </Button>
                    </>
                  ) : null}
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </GlassModal>
  );
}
