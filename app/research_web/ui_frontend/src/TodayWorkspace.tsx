/**
 * R30.3C Optional Today View (`#/today`).
 *
 * Shows today's actionable research items, delayed data impacts (with safe-return
 * jump into Management), pending independent approvals, and quick resumes —
 * while keeping personal startup choice optional (deep link -> permission-checked
 * restore last -> default home / Today).
 */

import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner } from './components';
import { ResearchDrafts } from './ResearchDrafts';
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

const LazyTodayCommandDeck = lazy(() => import('./rsi600/TodayCommandDeck'));

async function todayCommandFetchJson<T>(path: string, init?: RequestInit, accountId?: string): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  const headers = new Headers(init?.headers ?? undefined);
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  const pageUser = accountId || ((globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__ ?? '');
  if (pageUser && !headers.has('X-RWB-Page-User')) {
    headers.set('X-RWB-Page-User', String(pageUser));
  }
  if (method !== 'GET' && method !== 'HEAD') {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (!headers.has('X-Research-User-Action')) headers.set('X-Research-User-Action', '?1');
  }
  const response = await globalThis.fetch(path, {
    credentials: 'same-origin',
    cache: 'no-store',
    ...init,
    headers,
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    const rec = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null;
    const detail =
      (typeof rec?.detail === 'string' && rec.detail) ||
      (typeof rec?.message === 'string' && rec.message) ||
      `请求失败 (${response.status})`;
    throw new Error(detail);
  }
  return (parsed ?? {}) as T;
}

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
  const deckFetchJson = useCallback(
    <T,>(path: string, init?: RequestInit) => todayCommandFetchJson<T>(path, init, resolvedAccountId),
    [resolvedAccountId],
  );

  return (
    <section className="rwb-today-workspace" data-rwb-today-workspace="1" aria-label="今日总览">
      {isControlled ? (
        <header className="rwb-today-header">
          <div className="rwb-today-heading">
            <h1>今日研究总览</h1>
          </div>
          <div className="rwb-today-header-actions">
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
      ) : (
        <div className="rwb-today-header">
          <div className="rwb-today-heading">
            <span className="rwb-muted-sm">个人投研首页 · 指挥台与通知聚合</span>
          </div>
          <div className="rwb-today-header-actions">
            <RefreshButton
              size="sm"
              loading={refreshing}
              label="刷新今日总览"
              onClick={() => {
                void loadLiveFeed(true);
              }}
            />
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
        </div>
      )}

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

      {!isControlled ? (
        <div data-rwb-today-command-deck-host="">
          <Suspense fallback={<StateView variant="loading" layout="cards" title="正在加载今日投研指挥台" />}>
            <LazyTodayCommandDeck fetchJson={deckFetchJson} onNavigate={onNavigate} />
          </Suspense>
          <details className="rwb-today-section">
            <summary>研究草稿、收藏与最近访问</summary>
            <ResearchDrafts key={resolvedAccountId} entry="today" />
            {pinnedFavorites.length > 0 ? (
              <div className="rwb-today-chip-list">
                {pinnedFavorites.map((fav) => (
                  <a key={fav.id} href={fav.href} className="rwb-today-shortcut">
                    <ShellIcon name={fav.icon || 'pin'} />
                    <span>{fav.label}</span>
                  </a>
                ))}
              </div>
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
          </details>
        </div>
      ) : loading && !liveFeed ? (
        <StateView variant="loading" layout="cards" title="正在加载今日实时状态" />
      ) : (
        <div className="rwb-today-grid">
          <section className="rwb-today-section" aria-label="重要风险">
            <div className="rwb-today-section-head">
              <h2>重要风险</h2>
              <a href="#/settings/data" className="rwb-today-inline-link">
                前往数据源管理
              </a>
            </div>
            {effectiveDataImpacts.length === 0 ? (
              <p className="rwb-muted-sm">
                暂未收到数据延迟或报告阻塞提醒。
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

          <section className="rwb-today-section" aria-label="关键变化">
            <div className="rwb-today-section-head">
              <h2>关键变化</h2>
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
              <p className="rwb-muted-sm">暂无需要跟进的研究变化。</p>
            )}
          </section>

          <section className="rwb-today-section" aria-label="等我决定">
            <div className="rwb-today-section-head">
              <h2>等我决定</h2>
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

          <section className="rwb-today-section" aria-label="继续工作">
            <div className="rwb-today-section-head">
              <h2>继续工作</h2>
              <a className="rwb-today-inline-link" href="#/fingpt?view=projects">研究项目</a>
            </div>
            <ResearchDrafts key={resolvedAccountId} entry="today" />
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
            <details>
              <summary>常用工作台</summary>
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
            </details>
          </section>
        </div>
      )}
    </section>
  );
}
