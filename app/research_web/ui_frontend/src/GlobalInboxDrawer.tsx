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
import { Badge, GlassModal, RefreshButton, StateView, StatusBanner } from './components';
import { ShellIcon } from './icons';
import { readPersistedInboxState, savePersistedInboxState } from './live-inbox-feed';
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
  loading?: boolean;
  refreshing?: boolean;
  failedSources?: string[];
  canAccessRoute?: (href: string, resourceId?: string) => boolean;
  currentReturnContext?: Omit<SafeReturnAnchor, 'createdAt' | 'targetManagementRoute'> | null;
  onClose: () => void;
  onRefresh?: () => void;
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
  if (kind === 'data_delay') return '数据延迟';
  if (kind === 'retry_failure') return '执行异常';
  if (kind === 'research_todo') return '研究待办';
  return '通知';
}

function inboxKindIcon(kind: InboxEventKind, status: InboxEventStatus): string {
  if (status === 'resolved' || status === 'succeeded') return 'checkCircle';
  if (kind === 'approval') return 'shield';
  if (kind === 'data_delay') return 'database';
  if (kind === 'retry_failure') return 'warning';
  if (kind === 'research_todo') return 'document';
  return 'bell';
}

type InboxCategoryFilter = 'all' | 'approval' | 'issue' | 'research';

function matchCategoryFilter(item: AggregatedInboxItem, filter: InboxCategoryFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'approval') return item.kind === 'approval';
  if (filter === 'issue') return item.kind === 'data_delay' || item.kind === 'retry_failure';
  return item.kind === 'research_todo' || item.kind === 'notice';
}

function formatFullTime(raw: string): string {
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) {
    return String(raw || '').slice(0, 16).replace('T', ' ');
  }
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())} ${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`;
}

function formatRelativeTime(raw: string, nowMs = Date.now()): string {
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) {
    return String(raw || '').slice(5, 16).replace('T', ' ');
  }
  const diffMs = nowMs - parsed.getTime();
  const pad = (n: number) => String(n).padStart(2, '0');
  const hhmm = `${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`;
  if (diffMs >= 0 && diffMs < 60_000) return '刚刚';
  if (diffMs >= 0 && diffMs < 3_600_000) return `${Math.max(1, Math.floor(diffMs / 60_000))} 分钟前`;
  const nowDate = new Date(nowMs);
  const startOfToday = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate()).getTime();
  const startOfYesterday = startOfToday - 86_400_000;
  const itemMs = parsed.getTime();
  if (itemMs >= startOfToday) return `今天 ${hhmm}`;
  if (itemMs >= startOfYesterday) return `昨天 ${hhmm}`;
  if (parsed.getFullYear() === nowDate.getFullYear()) {
    return `${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())} ${hhmm}`;
  }
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}`;
}

function dateGroupLabel(raw: string, nowMs = Date.now()): '今天' | '昨天' | '更早' {
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return '更早';
  const nowDate = new Date(nowMs);
  const startOfToday = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate()).getTime();
  const startOfYesterday = startOfToday - 86_400_000;
  const itemMs = parsed.getTime();
  if (itemMs >= startOfToday) return '今天';
  if (itemMs >= startOfYesterday) return '昨天';
  return '更早';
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
  loading = false,
  refreshing = false,
  failedSources = [],
  canAccessRoute = () => true,
  currentReturnContext = null,
  onClose,
  onRefresh,
  onNavigate,
  onActionResolve,
  onMarkRead,
}: GlobalInboxDrawerProps) {
  const [activeTab, setActiveTab] = useState<'actions' | 'history'>('actions');
  const [categoryFilter, setCategoryFilter] = useState<InboxCategoryFilter>('all');
  const [resolvedIds, setResolvedIds] = useState<string[]>(() => readPersistedInboxState().resolvedIds);
  const [readIds, setReadIds] = useState<string[]>(() => readPersistedInboxState().readIds);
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
    setResolvedIds((prev) => {
      const next = prev.includes(item.id) ? prev : [...prev, item.id];
      savePersistedInboxState({ readIds, resolvedIds: next });
      return next;
    });
    onActionResolve?.(item.id);
  };

  const handleMarkRead = (item: AggregatedInboxItem) => {
    setReadIds((prev) => {
      const next = prev.includes(item.id) ? prev : [...prev, item.id];
      savePersistedInboxState({ readIds: next, resolvedIds });
      return next;
    });
    onMarkRead?.(item.id);
  };

  const handleMarkAllRead = () => {
    const unread = visibleItems.filter((item) => !item.isRead);
    if (!unread.length) return;
    setReadIds((prev) => {
      const next = new Set(prev);
      for (const item of unread) next.add(item.id);
      const arr = Array.from(next);
      savePersistedInboxState({ readIds: arr, resolvedIds });
      return arr;
    });
    for (const item of unread) {
      onMarkRead?.(item.id);
    }
  };

  const handleResetResolved = () => {
    setResolvedIds([]);
    savePersistedInboxState({ readIds, resolvedIds: [] });
  };

  const tabItems = activeTab === 'actions' ? aggregated.actionItems : aggregated.historyItems;
  const filterCounts = useMemo(() => {
    const counts = { all: tabItems.length, approval: 0, issue: 0, research: 0 };
    for (const item of tabItems) {
      if (item.kind === 'approval') counts.approval += 1;
      else if (item.kind === 'data_delay' || item.kind === 'retry_failure') counts.issue += 1;
      else counts.research += 1;
    }
    return counts;
  }, [tabItems]);

  const effectiveFilter: InboxCategoryFilter =
    activeTab === 'actions' && (categoryFilter === 'all' || filterCounts[categoryFilter] > 0)
      ? categoryFilter
      : 'all';

  const visibleItems = useMemo(
    () => (activeTab === 'actions' ? tabItems.filter((item) => matchCategoryFilter(item, effectiveFilter)) : tabItems),
    [activeTab, tabItems, effectiveFilter],
  );

  const groupedItems = useMemo(() => {
    const order: Array<'今天' | '昨天' | '更早'> = ['今天', '昨天', '更早'];
    const buckets = new Map<'今天' | '昨天' | '更早', AggregatedInboxItem[]>();
    const nowMs = Date.now();
    for (const item of visibleItems) {
      const grp = dateGroupLabel(item.latestAt, nowMs);
      const list = buckets.get(grp);
      if (list) list.push(item);
      else buckets.set(grp, [item]);
    }
    return order
      .filter((key) => (buckets.get(key)?.length || 0) > 0)
      .map((key) => ({ label: key, items: buckets.get(key)! }));
  }, [visibleItems]);

  const hasUnreadVisible = visibleItems.some((item) => !item.isRead);
  const showCategoryBar =
    activeTab === 'actions' &&
    tabItems.length > 2 &&
    [filterCounts.approval > 0, filterCounts.issue > 0, filterCounts.research > 0].filter(Boolean).length >= 2;

  return (
    <GlassModal
      open={open}
      drawer
      size="sm"
      className="rwb-inbox-drawer"
      title={(
        <span className="rwb-inbox-title-row">
          <span>通知</span>
          {aggregated.actionableCount > 0 ? (
            <span className="rwb-inbox-title-count" data-inbox-action-count="">
              {aggregated.actionableCount}
            </span>
          ) : (
            <span className="rwb-sr-only" data-inbox-action-count="">
              0
            </span>
          )}
          {onRefresh ? (
            <RefreshButton
              size="sm"
              loading={refreshing}
              label="刷新"
              className="rwb-inbox-head-refresh"
              onClick={onRefresh}
            />
          ) : null}
        </span>
      )}
      onClose={onClose}
      footer={(
        <div className="rwb-inbox-footer">
          <a href="#/settings/channels" className="rwb-inbox-footer-link" onClick={onClose}>
            <ShellIcon name="sliders" />
            <span>通知设置</span>
          </a>
          {resolvedIds.length > 0 ? (
            <button type="button" className="rwb-inbox-footer-btn" onClick={handleResetResolved}>
              <ShellIcon name="undo" />
              <span>恢复已归档 ({resolvedIds.length})</span>
            </button>
          ) : (
            <span className="rwb-inbox-footer-hint">点击通知条目直达处理</span>
          )}
        </div>
      )}
    >
      <div className="rwb-inbox-body" data-global-inbox-drawer="">
        <div className="rwb-inbox-toolbar">
          <div className="rwb-inbox-tablist" role="tablist" aria-label="通知分类">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'actions'}
              className={`rwb-inbox-tab${activeTab === 'actions' ? ' is-active' : ''}`}
              onClick={() => {
                setLinkWarning('');
                setActiveTab('actions');
              }}
            >
              <span>未处理</span>
              {aggregated.actionableCount > 0 ? (
                <span className="rwb-inbox-tab-count">{aggregated.actionableCount}</span>
              ) : null}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'history'}
              className={`rwb-inbox-tab${activeTab === 'history' ? ' is-active' : ''}`}
              onClick={() => {
                setLinkWarning('');
                setActiveTab('history');
              }}
            >
              <span>历史</span>
              {aggregated.historyItems.length > 0 ? (
                <span className="rwb-inbox-tab-count">{aggregated.historyItems.length}</span>
              ) : null}
            </button>
          </div>
          <div className="rwb-inbox-toolbar-actions">
            {hasUnreadVisible ? (
              <button type="button" className="rwb-inbox-mark-all" onClick={handleMarkAllRead}>
                全部已读
              </button>
            ) : null}
          </div>
        </div>

        {showCategoryBar ? (
          <div className="rwb-inbox-filters" role="group" aria-label="按类型筛选通知">
            {(
              [
                { id: 'all', label: '全部', count: filterCounts.all },
                { id: 'approval', label: '审批', count: filterCounts.approval },
                { id: 'issue', label: '异常', count: filterCounts.issue },
                { id: 'research', label: '研究', count: filterCounts.research },
              ] as const
            )
              .filter((opt) => opt.id === 'all' || opt.count > 0)
              .map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className={`rwb-inbox-filter-btn${effectiveFilter === opt.id ? ' is-active' : ''}`}
                  aria-pressed={effectiveFilter === opt.id}
                  onClick={() => setCategoryFilter(opt.id)}
                >
                  <span>{opt.label}</span>
                  <span className="rwb-inbox-filter-count">{opt.count}</span>
                </button>
              ))}
          </div>
        ) : null}

        {linkWarning ? (
          <div className="rwb-inbox-banner-wrap">
            <StatusBanner tone="warning" title="访问受限" onDismiss={() => setLinkWarning('')}>
              {linkWarning}
            </StatusBanner>
          </div>
        ) : null}

        {failedSources.length > 0 ? (
          <div className="rwb-inbox-banner-wrap">
            <StatusBanner tone="warning" title="部分数据源暂不可用">
              未能拉取：{failedSources.join('、')}
            </StatusBanner>
          </div>
        ) : null}

        <div className="rwb-inbox-scroll">
          {loading && events.length === 0 ? (
            <div className="rwb-inbox-loading">
              <StateView variant="loading" layout="feed" title="正在同步通知" />
            </div>
          ) : visibleItems.length === 0 ? (
            <div className="rwb-inbox-empty" role="status">
              <div className="rwb-inbox-empty-icon" aria-hidden="true">
                <ShellIcon name={activeTab === 'actions' ? 'bell' : 'checkCircle'} />
              </div>
              <p className="rwb-inbox-empty-title">
                {activeTab === 'actions' ? '暂无未处理通知' : '暂无历史通知'}
              </p>
              <p className="rwb-inbox-empty-desc">
                {activeTab === 'actions'
                  ? '任务完成、审批与数据源异常会显示在这里。'
                  : '已处理或已读的通知会保留在这里。'}
              </p>
            </div>
          ) : (
            <div className="rwb-inbox-groups" role="list">
              {groupedItems.map((group) => (
                <div key={group.label} className="rwb-inbox-group">
                  <div className="rwb-inbox-group-label">{group.label}</div>
                  {group.items.map((item) => {
                    const tone = inboxKindTone(item.kind, item.status);
                    const clickable = Boolean(item.targetHref);
                    return (
                      <article
                        key={item.id}
                        className={`rwb-inbox-item${item.isRead ? ' is-read' : ''}${clickable ? ' is-clickable' : ''}`}
                        role="listitem"
                        data-inbox-item-id={item.id}
                        data-inbox-item-kind={item.kind}
                        data-inbox-open-link={clickable ? item.id : undefined}
                        onClick={clickable ? () => handleOpenLink(item) : undefined}
                      >
                        <div className="rwb-inbox-item-icon" data-tone={tone} aria-hidden="true">
                          <ShellIcon name={inboxKindIcon(item.kind, item.status)} />
                        </div>

                        <div className="rwb-inbox-item-main">
                          <div className="rwb-inbox-item-top">
                            <h3 className="rwb-inbox-item-title" data-tooltip={item.title}>
                              {item.title}
                            </h3>
                            <div className="rwb-inbox-item-right">
                              <span
                                className="rwb-inbox-item-time"
                                data-tooltip={formatFullTime(item.latestAt)}
                              >
                                {formatRelativeTime(item.latestAt)}
                              </span>
                              {item.isActionable ? (
                                <div
                                  className="rwb-inbox-hover-actions"
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  {!item.isRead ? (
                                    <button
                                      type="button"
                                      className="rwb-inbox-icon-btn"
                                      aria-label="标为已读"
                                      data-tooltip="标为已读"
                                      onClick={() => handleMarkRead(item)}
                                    >
                                      <ShellIcon name="eye" />
                                    </button>
                                  ) : null}
                                  <button
                                    type="button"
                                    className="rwb-inbox-icon-btn"
                                    aria-label="标记完成"
                                    data-tooltip="标记完成"
                                    data-inbox-resolve={item.id}
                                    onClick={() => handleCompleteAction(item)}
                                  >
                                    <ShellIcon name="check" />
                                  </button>
                                </div>
                              ) : null}
                            </div>
                          </div>

                          {item.summary && item.summary !== item.title ? (
                            <p className="rwb-inbox-item-summary">{item.summary}</p>
                          ) : null}

                          <div className="rwb-inbox-item-foot">
                            <div className="rwb-inbox-item-meta">
                              <Badge tone={tone}>{inboxKindLabel(item.kind)}</Badge>
                              {item.attemptCount > 1 ? (
                                <Badge tone="warning" data-inbox-attempt-count={String(item.attemptCount)}>
                                  合并 {item.attemptCount} 次
                                </Badge>
                              ) : null}
                              {item.ownerLabel ? <span>{item.ownerLabel}</span> : null}
                              {item.dependencyUnknown ? <span>含未知依赖</span> : null}
                            </div>

                            {item.kind === 'approval' && item.targetHref ? (
                              <span className="rwb-inbox-cta-link">
                                <span>去审批</span>
                                <ShellIcon name="arrowRight" />
                              </span>
                            ) : null}
                          </div>

                          {item.attempts.length > 1 ? (
                            <details
                              className="rwb-inbox-attempts"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <summary>查看 {item.attempts.length} 条重试记录</summary>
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
                        </div>
                      </article>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </GlassModal>
  );
}
