/**
 * R30.3C Optional Today View (`#/today`).
 *
 * Shows today's actionable research items, delayed data impacts (with safe-return
 * jump into Management), pending independent approvals, and quick resumes —
 * while keeping personal startup choice optional (deep link -> permission-checked
 * restore last -> default home / Today).
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner } from './components';
import { ShellIcon } from './icons';
import {
  fetchLiveWorkspaceFeed,
  isLiveHttpRuntime,
  readPersistedInboxState,
  type LiveWorkspaceFeedSnapshot,
} from './live-inbox-feed';
import {
  PREFS_CHANGE_EVENT,
  readAccountPreferences,
  readDeviceLayoutState,
  resolveCurrentAccountId,
  saveAccountPreferences,
  type AccountPreferences,
  type PinnedFavoriteItem,
} from './device-prefs';
import {
  clearSafeReturnAnchor,
  jumpToManagementWithReturnAnchor,
  readSafeReturnAnchor,
  SAFE_RETURN_CHANGE_EVENT,
  type SafeReturnAnchor,
} from './safe-return';
import {
  aggregateInboxItems,
  GLOBAL_INBOX_TOGGLE_EVENT,
  type RawInboxEvent,
} from './GlobalInboxDrawer';
import type { WorkspaceNotice } from './workspace-types';

export interface TodayActionItem {
  id: string;
  title: string;
  moduleLabel: string;
  summary: string;
  href: string;
  icon?: string;
}

export interface TodayDataImpactItem {
  id: string;
  sourceName: string;
  rootCauseKey: string;
  impactedReports: string[];
  ownerLabel?: string;
  dependencyUnknown?: boolean;
  managementHref: string;
  documentId?: string;
  paragraphId?: string;
  versionHash?: string;
}

export interface TodayApprovalItem {
  id: string;
  title: string;
  requester: string;
  href: string;
  submittedAt: string;
}

export interface TodayWorkspaceProps {
  accountId?: string;
  actionItems?: TodayActionItem[];
  dataImpacts?: TodayDataImpactItem[];
  pendingApprovals?: TodayApprovalItem[];
  inboxEvents?: RawInboxEvent[];
  notices?: WorkspaceNotice[];
  onNavigate?: (href: string) => void;
}

const QUICK_ENTRY_LINKS: TodayActionItem[] = [
  {
    id: 'today-frameworks',
    title: '今日裁决与证伪到期',
    moduleLabel: '逻辑',
    summary: '核查到期投资假设、排雷红灯与跨源观点冲突。',
    href: '#/frameworks',
    icon: 'navLogic',
  },
  {
    id: 'today-reports',
    title: '周期报告工作台',
    moduleLabel: '报告',
    summary: '查看周报/日报期次进度、审阅状态与未保存草稿。',
    href: '#/reports',
    icon: 'navReports',
  },
  {
    id: 'today-journal',
    title: '持仓与风控对账',
    moduleLabel: '策略',
    summary: '检查权益预算敞口、止损警戒线与同主线集中度。',
    href: '#/simulation/journal',
    icon: 'listChecks',
  },
  {
    id: 'today-calendar',
    title: '今日财经日历',
    moduleLabel: '情报',
    summary: '查看当日宏观数据发布、自选股财报窗口与休市提醒。',
    href: '#/intel/timeline',
    icon: 'calendarClock',
  },
];

export function TodayWorkspace({
  accountId,
  actionItems,
  dataImpacts,
  pendingApprovals,
  inboxEvents,
  notices = [],
  onNavigate,
}: TodayWorkspaceProps) {
  const resolvedAccountId = resolveCurrentAccountId(accountId);
  const [accountPrefs, setAccountPrefs] = useState<AccountPreferences>(() =>
    readAccountPreferences(resolvedAccountId),
  );
  const [recentItems, setRecentItems] = useState(() => readDeviceLayoutState().recentItems);
  const [returnAnchor, setReturnAnchor] = useState<SafeReturnAnchor | null>(() => readSafeReturnAnchor());
  const isControlled =
    actionItems !== undefined ||
    dataImpacts !== undefined ||
    pendingApprovals !== undefined ||
    inboxEvents !== undefined ||
    !isLiveHttpRuntime();
  const [liveFeed, setLiveFeed] = useState<LiveWorkspaceFeedSnapshot | null>(null);
  const [loading, setLoading] = useState(!isControlled);
  const [refreshing, setRefreshing] = useState(false);
  const loadedOnceRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadLiveFeed = async (force = false, signal?: AbortSignal) => {
    if (isControlled) return;
    if (!loadedOnceRef.current) setLoading(true);
    else setRefreshing(true);
    try {
      const snap = await fetchLiveWorkspaceFeed({ force, signal });
      if (signal?.aborted || !mountedRef.current) return;
      loadedOnceRef.current = true;
      setLiveFeed(snap);
    } finally {
      if (!signal?.aborted && mountedRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  };

  useEffect(() => {
    if (isControlled || typeof window === 'undefined') return;
    const controller = new AbortController();
    void loadLiveFeed(false, controller.signal);
    return () => controller.abort();
  }, [isControlled]);

  useEffect(() => {
    setAccountPrefs(readAccountPreferences(resolvedAccountId));
    setRecentItems(readDeviceLayoutState().recentItems);
    if (typeof window === 'undefined') return;
    const onPrefsChange = () => {
      setAccountPrefs(readAccountPreferences(resolvedAccountId));
      setRecentItems(readDeviceLayoutState().recentItems);
    };
    const onSafeReturn = () => setReturnAnchor(readSafeReturnAnchor());
    window.addEventListener(PREFS_CHANGE_EVENT, onPrefsChange);
    window.addEventListener(SAFE_RETURN_CHANGE_EVENT, onSafeReturn);
    return () => {
      window.removeEventListener(PREFS_CHANGE_EVENT, onPrefsChange);
      window.removeEventListener(SAFE_RETURN_CHANGE_EVENT, onSafeReturn);
    };
  }, [resolvedAccountId]);

  const effectiveActionItems = actionItems ?? liveFeed?.actionItems ?? [];
  const effectiveDataImpacts = dataImpacts ?? liveFeed?.dataImpacts ?? [];
  const effectiveApprovals = pendingApprovals ?? liveFeed?.pendingApprovals ?? [];
  const effectiveEvents = useMemo(() => {
    const raw = inboxEvents ?? liveFeed?.events ?? [];
    if (inboxEvents !== undefined) return raw;
    const persisted = readPersistedInboxState();
    return raw.map((ev) => {
      const isResolved = persisted.resolvedIds.includes(ev.id) || (ev.rootCauseKey ? persisted.resolvedIds.includes(`cause:${ev.rootCauseKey}`) : false);
      const isRead = persisted.readIds.includes(ev.id) || (ev.rootCauseKey ? persisted.readIds.includes(`cause:${ev.rootCauseKey}`) : false);
      return { ...ev, status: isResolved ? ('resolved' as const) : ev.status, read: ev.read || isRead };
    });
  }, [inboxEvents, liveFeed]);

  const inboxSummary = useMemo(() => aggregateInboxItems(effectiveEvents), [effectiveEvents]);
  const failedSources = !isControlled ? (liveFeed?.failedSources || []) : [];
  const isTodayStartup = accountPrefs.startup.mode === 'today';

  const handleToggleTodayStartup = () => {
    const nextMode = isTodayStartup ? 'default' : 'today';
    const saved = saveAccountPreferences({
      ...accountPrefs,
      startup: {
        ...accountPrefs.startup,
        mode: nextMode,
        restoreLastView: false,
        defaultHome: nextMode === 'today' ? '#/today' : '#/market',
      },
    });
    setAccountPrefs(saved);
  };

  const handleOpenInbox = () => {
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      window.dispatchEvent(new CustomEvent(GLOBAL_INBOX_TOGGLE_EVENT, { detail: { open: true } }));
    }
  };

  const handleJumpToDataFix = (impact: TodayDataImpactItem) => {
    jumpToManagementWithReturnAnchor(
      {
        route: '#/today',
        documentId: impact.documentId || impact.id,
        paragraphId: impact.paragraphId || 'impact-summary',
        versionHash: impact.versionHash || 'today-v1',
        hasUnsavedDraft: false,
        sourceLabel: `今日总览 · ${impact.sourceName}`,
      },
      impact.managementHref || '#/settings/data',
      { navigate: onNavigate },
    );
  };

  const pinnedFavorites: PinnedFavoriteItem[] = accountPrefs.pinnedFavorites;

  return (
    <section className="rwb-today-workspace" data-rwb-today-workspace="1" aria-label="今日总览">
      <header className="rwb-today-header">
        <div className="rwb-today-heading">
          <div className="rwb-today-eyebrow">TODAY OVERVIEW · 可选首页</div>
          <h1>今日研究总览</h1>
          <p className="rwb-muted-sm">
            聚合今日待办研究、受数据延迟影响的交付物、独立待审批与常用快捷续接；启动优先级遵循深链接 → 复核权限后恢复上次 → 个人默认首页。
          </p>
        </div>
        <div className="rwb-today-header-actions">
          {!isControlled ? (
            <RefreshButton
              size="sm"
              loading={refreshing}
              label="刷新今日总览"
              onClick={() => {
                void loadLiveFeed(true);
              }}
            />
          ) : null}
          <Button
            size="sm"
            variant="ghost"
            data-today-toggle-startup=""
            pressed={isTodayStartup}
            onClick={handleToggleTodayStartup}
          >
            <ShellIcon name="pin" />
            <span>{isTodayStartup ? '已设为启动页' : '设为启动页'}</span>
          </Button>
          <Button size="sm" variant="secondary" data-today-open-inbox="" onClick={handleOpenInbox}>
            <ShellIcon name="bell" />
            <span>通知 ({inboxSummary.actionableCount})</span>
          </Button>
        </div>
      </header>

      {failedSources.length > 0 ? (
        <StatusBanner tone="warning" title="部分实时状态暂未拉取成功">
          未能同步：{failedSources.join('、')}
        </StatusBanner>
      ) : null}

      {notices.map((notice, idx) => (
        <StatusBanner
          key={`${notice.tone}-${idx}`}
          tone={notice.tone === 'error' ? 'danger' : notice.tone}
        >
          {notice.text}
        </StatusBanner>
      ))}

      {returnAnchor ? (
        <StatusBanner
          tone="info"
          title="存在待返回段落上下文"
          actions={(
            <>
              <a
                href={returnAnchor.route}
                className="rwb-button"
                data-size="sm"
                data-variant="primary"
              >
                返回原位置
              </a>
              <Button size="sm" variant="ghost" onClick={() => clearSafeReturnAnchor()}>
                清除
              </Button>
            </>
          )}
        >
          {returnAnchor.sourceLabel || returnAnchor.documentId} · 段落 {returnAnchor.paragraphId}
          {returnAnchor.hasUnsavedDraft ? '（含未保存草稿，返回前将校验版本差异）' : ''}
        </StatusBanner>
      ) : null}

      {loading && !liveFeed ? (
        <StateView variant="loading" layout="cards" title="正在加载今日实时状态" />
      ) : (
        <>
          <div className="rwb-today-kpi-strip" aria-label="今日关键计数">
            <div className="rwb-today-kpi">
              <span className="rwb-today-kpi-label">待处理研究</span>
              <strong className="rwb-today-kpi-value">{effectiveActionItems.length}</strong>
            </div>
            <div className="rwb-today-kpi">
              <span className="rwb-today-kpi-label">数据延迟影响</span>
              <strong className="rwb-today-kpi-value">{effectiveDataImpacts.length}</strong>
            </div>
            <div className="rwb-today-kpi">
              <span className="rwb-today-kpi-label">独立待审批</span>
              <strong className="rwb-today-kpi-value">{effectiveApprovals.length}</strong>
            </div>
            <div className="rwb-today-kpi">
              <span className="rwb-today-kpi-label">未处理通知</span>
              <strong className="rwb-today-kpi-value">{inboxSummary.actionableCount}</strong>
            </div>
          </div>

          <div className="rwb-today-grid">
            <section className="rwb-today-section" aria-label="今日可行动研究项">
              <div className="rwb-today-section-head">
                <h2>今日可行动研究项</h2>
                <a href="#/fingpt?view=ask" className="rwb-today-inline-link">
                  新建 FinGPT 研究
                </a>
              </div>
              {effectiveActionItems.length > 0 ? (
                <div className="rwb-today-list">
                  {effectiveActionItems.map((item) => (
                    <a key={item.id} href={item.href} className="rwb-today-row">
                      <span className="rwb-today-row-icon" aria-hidden="true">
                        <ShellIcon name={item.icon || 'document'} />
                      </span>
                      <span className="rwb-today-row-main">
                        <strong className="rwb-today-row-title">{item.title}</strong>
                        <span className="rwb-today-row-desc">{item.summary}</span>
                      </span>
                      <Badge tone="neutral">{item.moduleLabel}</Badge>
                    </a>
                  ))}
                </div>
              ) : (
                <>
                  <p className="rwb-muted-sm">当前无待跟进的运行中或异常研究任务，可直接前往常用工作台：</p>
                  <div className="rwb-today-list">
                    {QUICK_ENTRY_LINKS.map((item) => (
                      <a key={item.id} href={item.href} className="rwb-today-row">
                        <span className="rwb-today-row-icon" aria-hidden="true">
                          <ShellIcon name={item.icon || 'document'} />
                        </span>
                        <span className="rwb-today-row-main">
                          <strong className="rwb-today-row-title">{item.title}</strong>
                          <span className="rwb-today-row-desc">{item.summary}</span>
                        </span>
                        <Badge tone="neutral">{item.moduleLabel}</Badge>
                      </a>
                    ))}
                  </div>
                </>
              )}
            </section>

            <section className="rwb-today-section" aria-label="数据延迟与受影响报告">
              <div className="rwb-today-section-head">
                <h2>数据延迟影响</h2>
                <a href="#/settings/data" className="rwb-today-inline-link">
                  前往数据源管理
                </a>
              </div>
              {effectiveDataImpacts.length === 0 ? (
                <p className="rwb-muted-sm">
                  当前无数据延迟或阻塞项；所有已启用数据源与周期报告均正常运行。
                </p>
              ) : (
                <div className="rwb-today-list">
                  {effectiveDataImpacts.map((impact) => (
                    <div key={impact.id} className="rwb-today-impact-row" data-today-impact={impact.id}>
                      <div className="rwb-today-row-main">
                        <strong className="rwb-today-row-title">
                          {impact.sourceName}
                          {impact.dependencyUnknown ? (
                            <Badge tone="warning">依赖关系不完整</Badge>
                          ) : null}
                        </strong>
                        <span className="rwb-today-row-desc">
                          影响范围：{impact.impactedReports.join('、') || '需核对依赖'}
                          {impact.ownerLabel ? ` · 责任人：${impact.ownerLabel}` : ''}
                        </span>
                      </div>
                      <Button
                        size="sm"
                        variant="secondary"
                        data-today-fix-impact={impact.id}
                        onClick={() => handleJumpToDataFix(impact)}
                      >
                        去排查
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="rwb-today-section" aria-label="待审批事项">
              <div className="rwb-today-section-head">
                <h2>待审批事项</h2>
                <span className="rwb-muted-sm">每项审批独立流转</span>
              </div>
              {effectiveApprovals.length === 0 ? (
                <p className="rwb-muted-sm">当前无待您处理的独立审批。</p>
              ) : (
                <div className="rwb-today-list">
                  {effectiveApprovals.map((apr) => (
                    <a key={apr.id} href={apr.href} className="rwb-today-row" data-today-approval={apr.id}>
                      <span className="rwb-today-row-icon" aria-hidden="true">
                        <ShellIcon name="shield" />
                      </span>
                      <span className="rwb-today-row-main">
                        <strong className="rwb-today-row-title">{apr.title}</strong>
                        <span className="rwb-today-row-desc">
                          发起人：{apr.requester} · {apr.submittedAt}
                        </span>
                      </span>
                      <Badge tone="warning">待审批</Badge>
                    </a>
                  ))}
                </div>
              )}
            </section>

            <section className="rwb-today-section" aria-label="快捷续接与最近访问">
              <div className="rwb-today-section-head">
                <h2>快捷续接</h2>
                <span className="rwb-muted-sm">本机最近访问</span>
              </div>
              {pinnedFavorites.length > 0 ? (
                <div className="rwb-today-chip-list">
                  {pinnedFavorites.map((fav) => (
                    <a key={fav.id} href={fav.href} className="rwb-today-shortcut">
                      <ShellIcon name={fav.icon || 'pin'} />
                      <span>{fav.label}</span>
                    </a>
                  ))}
                </div>
              ) : recentItems.length === 0 ? (
                <p className="rwb-muted-sm">最近访问的研究视图会自动记录于此，也可随时使用 ⌘K 快速跳转。</p>
              ) : null}
              {recentItems.length > 0 ? (
                <div className="rwb-today-list">
                  {recentItems.slice(0, 4).map((item) => (
                    <a key={item.href} href={item.href} className="rwb-today-row">
                      <span className="rwb-today-row-icon" aria-hidden="true">
                        <ShellIcon name="history" />
                      </span>
                      <span className="rwb-today-row-main">
                        <strong className="rwb-today-row-title">{item.label}</strong>
                        <span className="rwb-today-row-desc">{item.group}</span>
                      </span>
                    </a>
                  ))}
                </div>
              ) : null}
            </section>
          </div>
        </>
      )}
    </section>
  );
}
