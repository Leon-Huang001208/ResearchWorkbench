import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  RefreshButton,
  SegmentedControl,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import type { IntelWorkspaceProps } from './workspace-types';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { handoffToFinGPT, handoffToLogicIntake } from './intel/intel-handoffs';
import { IntelNavStrip } from './intel/intel-shared';
import { CalendarEventTable } from './intel/calendar/CalendarEventTable';
import { CalendarPeriodOverview } from './intel/calendar/CalendarPeriodOverview';
import { CalendarPushModal } from './intel/calendar/CalendarPushModal';
import { CalendarQuickAddBar } from './intel/calendar/CalendarQuickAddBar';
import { CalendarRightRail } from './intel/calendar/CalendarRightRail';
import {
  CAL_SUB_FILTERS,
  CAL_TABS,
  buildCalendarFinGPTPrompt,
  buildCalendarLogicIntakeText,
  buildCalendarRelatedQuery,
  buildCalendarResearchHref,
  buildCalendarSourcePool,
  filterCalendarItems,
  groupCalendarItemsByDate,
  shiftIsoDate,
  shiftIsoMonth,
  sortCountdownItems,
} from './intel/calendar/helpers';
import type {
  CalendarDaySummary,
  CalendarFeedItem,
  CalendarFeedPayload,
  CalendarMacroTrendPayload,
  CalendarPushResponse,
  CalendarRelatedNewsItem,
  CalendarRelatedNewsPayload,
  CalendarTabId,
  CalendarViewMode,
} from './intel/calendar/types';
import './styles/intel-calendar.css';

export { buildCalendarFinGPTPrompt, buildCalendarResearchHref };

function CalendarWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const [feed, setFeed] = useState<CalendarFeedPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<CalendarViewMode>('week');
  const [anchorDate, setAnchorDate] = useState<string>('');
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<CalendarTabId>('all');
  const [subFilter, setSubFilter] = useState<string>('all');
  const [unreleasedOnly, setUnreleasedOnly] = useState(false);
  const [highOnly, setHighOnly] = useState(false);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [railOpen, setRailOpen] = useState(true);
  const [expandedPastDays, setExpandedPastDays] = useState<Record<string, boolean>>({});
  const [bookmarkMap, setBookmarkMap] = useState<Record<string, boolean>>({});

  // Detail enrichment: 6-period macro trend + related 48h news
  const [macroTrend, setMacroTrend] = useState<CalendarMacroTrendPayload | null>(null);
  const [relatedNews, setRelatedNews] = useState<CalendarRelatedNewsItem[]>([]);
  const [relatedLoading, setRelatedLoading] = useState(false);
  const [expandedNewsId, setExpandedNewsId] = useState<string | null>(null);

  // 7-day push preview & delivery modal
  const [pushModalOpen, setPushModalOpen] = useState(false);
  const [pushPreviewLoading, setPushPreviewLoading] = useState(false);
  const [pushSending, setPushSending] = useState(false);
  const [pushError, setPushError] = useState<string | null>(null);
  const [pushPreview, setPushPreview] = useState<CalendarPushResponse | null>(null);
  const [pushChannelId, setPushChannelId] = useState<string>('');

  // Inline quick-add event form
  const [addOpen, setAddOpen] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newDate, setNewDate] = useState('');
  const [newCategory, setNewCategory] = useState<'events' | 'macro' | 'company' | 'holidays'>('events');
  const [newStockCode, setNewStockCode] = useState('');
  const [addBusy, setAddBusy] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const newTitleInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const pushAbortRef = useRef<AbortController | null>(null);

  const loadCalendar = async (opts?: { anchor?: string; view?: CalendarViewMode; refresh?: boolean }) => {
    const targetAnchor = opts?.anchor !== undefined ? opts.anchor : anchorDate;
    const targetView = opts?.view !== undefined ? opts.view : viewMode;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    const qs = new URLSearchParams();
    qs.set('view', targetView);
    if (targetAnchor) qs.set('anchor', targetAnchor);
    if (opts?.refresh) qs.set('refresh', 'true');
    const url = `/api/research/events/calendar-feed?${qs.toString()}`;
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(url, { headers: { Accept: 'application/json' }, signal: ctrl.signal });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as CalendarFeedPayload;
      if (ctrl.signal.aborted) return;
      setFeed(payload);
      setBookmarkMap((prev) => {
        const next = { ...prev };
        for (const it of [...(payload.items || []), ...(payload.upcoming_holidays || [])]) {
          next[it.id] = Boolean(it.bookmarked);
        }
        return next;
      });
      if (!newDate && payload.today) {
        setNewDate(payload.today);
      }
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return;
      setError(err instanceof Error ? err.message : '财经日历加载失败，请稍后重试。');
    } finally {
      if (!ctrl.signal.aborted) setLoading(false);
    }
  };

  useEffect(() => {
    void loadCalendar({ anchor: anchorDate, view: viewMode, refresh: false });
    return () => {
      abortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [anchorDate, viewMode]);

  useEffect(() => {
    if (addOpen) {
      window.setTimeout(() => newTitleInputRef.current?.focus(), 20);
    }
  }, [addOpen]);

  const isBookmarked = (item: CalendarFeedItem): boolean => {
    if (Object.hasOwn(bookmarkMap, item.id)) return Boolean(bookmarkMap[item.id]);
    return Boolean(item.bookmarked);
  };

  const toggleBookmark = async (item: CalendarFeedItem) => {
    const nextVal = !isBookmarked(item);
    setBookmarkMap((prev) => ({ ...prev, [item.id]: nextVal }));
    try {
      const resp = await fetch('/api/research/events/calendar-bookmarks/toggle', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({ item_id: item.id, title: item.title, date: item.date }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      notifyToast(nextVal ? `已收藏：${item.title.slice(0, 22)}` : '已取消收藏', { tone: 'success' });
    } catch {
      setBookmarkMap((prev) => ({ ...prev, [item.id]: !nextVal }));
      notifyToast('收藏状态保存失败，请重试', { tone: 'error' });
    }
  };

  const handleCreateCustomEvent = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const title = newTitle.trim();
    const targetDate = (newDate || feed?.today || new Date().toISOString().slice(0, 10)).slice(0, 10);
    if (!title) {
      notifyToast('请先输入事件名称', { tone: 'warning' });
      return;
    }
    setAddBusy(true);
    try {
      const resp = await fetch('/api/research/events/calendar-custom', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          title,
          date: targetDate,
          category: newCategory,
          stock_code: newStockCode.trim().toUpperCase(),
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const created = (await resp.json()) as CalendarFeedItem;
      setNewTitle('');
      setNewStockCode('');
      setAddOpen(false);
      notifyToast(`已添加至日历：${created.title}`, { tone: 'success' });
      if (feed?.range_start && feed?.range_end && (targetDate < feed.range_start || targetDate > feed.range_end)) {
        setAnchorDate(targetDate);
      } else {
        await loadCalendar({ anchor: anchorDate, view: viewMode, refresh: false });
      }
      setSelectedItemId(created.id);
      if (!railOpen) setRailOpen(true);
    } catch {
      notifyToast('添加自定义事件失败，请检查日期格式后重试', { tone: 'error' });
    } finally {
      setAddBusy(false);
    }
  };

  const handleDeleteCustomEvent = async (item: CalendarFeedItem) => {
    try {
      const resp = await fetch(`/api/research/events/calendar-custom/${encodeURIComponent(item.id)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      setConfirmDeleteId(null);
      setSelectedItemId(null);
      notifyToast('已删除自建日程', { tone: 'success' });
      await loadCalendar({ anchor: anchorDate, view: viewMode, refresh: false });
    } catch {
      notifyToast('删除失败，请稍后重试', { tone: 'error' });
    }
  };

  const loadPushPreview = async (preferredChannelId?: string) => {
    pushAbortRef.current?.abort();
    const ctrl = new AbortController();
    pushAbortRef.current = ctrl;
    setPushPreviewLoading(true);
    setPushError(null);
    try {
      const body: Record<string, unknown> = { dry_run: true, days: 7 };
      if (preferredChannelId) body.channel_id = preferredChannelId;
      const resp = await fetch('/api/research/events/calendar-push', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as CalendarPushResponse;
      if (ctrl.signal.aborted) return;
      setPushPreview(payload);
      const list = (payload.channels || feed?.delivery_channels || []).filter((ch) => ch.enabled);
      const nextCh =
        preferredChannelId ||
        (payload.channel_id && list.some((c) => c.id === payload.channel_id) ? payload.channel_id : '') ||
        list[0]?.id ||
        '';
      setPushChannelId(nextCh);
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return;
      setPushError(err instanceof Error ? err.message : '生成 7 日日程预览失败，请重试。');
    } finally {
      if (!ctrl.signal.aborted) setPushPreviewLoading(false);
    }
  };

  const handleOpenPushModal = () => {
    setPushModalOpen(true);
    setPushError(null);
    const defaultEnabled = (feed?.delivery_channels || []).find((ch) => ch.enabled)?.id || '';
    setPushChannelId(defaultEnabled);
    void loadPushPreview(defaultEnabled || undefined);
  };

  const handleClosePushModal = () => {
    pushAbortRef.current?.abort();
    setPushModalOpen(false);
    setPushSending(false);
  };

  const handleConfirmPush = async () => {
    const enabledList = (pushPreview?.channels || feed?.delivery_channels || []).filter((ch) => ch.enabled);
    const targetId = pushChannelId || enabledList[0]?.id || '';
    if (!targetId) {
      notifyToast('请先在设置中配置并启用通知渠道', { tone: 'warning' });
      return;
    }
    setPushSending(true);
    setPushError(null);
    try {
      const resp = await fetch('/api/research/events/calendar-push', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          dry_run: false,
          days: 7,
          channel_id: targetId,
        }),
      });
      const payload = (await resp.json().catch(() => null)) as CalendarPushResponse | null;
      if (!resp.ok || !payload?.pushed) {
        const msg = payload?.message || `日程推送失败（HTTP ${resp.status}）`;
        setPushError(msg);
        notifyToast(msg, { tone: 'error' });
        return;
      }
      notifyToast(
        `已推送未来 7 日日程至 ${payload.channel_name || '通知渠道'}（共 ${payload.item_count} 项）`,
        { tone: 'success' },
      );
      setPushModalOpen(false);
    } catch (err) {
      const msg = err instanceof Error ? err.message : '日程推送失败，请稍后重试';
      setPushError(msg);
      notifyToast(msg, { tone: 'error' });
    } finally {
      setPushSending(false);
    }
  };

  const handleCopyPushMarkdown = async () => {
    const md = pushPreview?.markdown || '';
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      notifyToast('已复制 7 日日程摘要', { tone: 'success' });
    } catch {
      notifyToast('复制失败，请手动选中复制', { tone: 'warning' });
    }
  };

  const sourcePool = useMemo(
    () => buildCalendarSourcePool(feed, activeTab, selectedDay),
    [feed, activeTab, selectedDay],
  );

  const filteredItems = useMemo(
    () =>
      filterCalendarItems({
        sourcePool,
        selectedDay,
        activeTab,
        subFilter,
        unreleasedOnly,
        highOnly,
        watchlistOnly,
        keyword,
        isBookmarked,
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [sourcePool, selectedDay, activeTab, subFilter, unreleasedOnly, highOnly, watchlistOnly, keyword, bookmarkMap],
  );

  const groupedByDate = useMemo(() => groupCalendarItemsByDate(filteredItems), [filteredItems]);

  const sortedCountdownItems = useMemo(
    () => sortCountdownItems(feed?.upcoming_highlights),
    [feed?.upcoming_highlights],
  );

  const visibleRowIds = useMemo(() => {
    const ids: string[] = [];
    for (const [dayIso, dayItems] of groupedByDate) {
      const isPastDay =
        !selectedDay &&
        !keyword.trim() &&
        activeTab !== 'holidays' &&
        Boolean(feed?.today) &&
        dayIso < (feed?.today || '');
      const isCollapsed = isPastDay && !expandedPastDays[dayIso];
      if (!isCollapsed) {
        for (const it of dayItems) ids.push(it.id);
      }
    }
    return ids;
  }, [groupedByDate, selectedDay, keyword, activeTab, feed?.today, expandedPastDays]);

  const dayMetaByDate = useMemo(() => {
    const m = new Map<string, CalendarDaySummary>();
    for (const d of feed?.days || []) m.set(d.date, d);
    return m;
  }, [feed?.days]);

  const selectedItem = useMemo(() => {
    if (!selectedItemId) return null;
    const all = [
      ...(feed?.items || []),
      ...(feed?.upcoming_holidays || []),
      ...(feed?.upcoming_highlights || []),
    ];
    return all.find((x) => x.id === selectedItemId) || null;
  }, [feed?.items, feed?.upcoming_holidays, feed?.upcoming_highlights, selectedItemId]);

  // Fetch 6-period macro trend + related 48h news when an event is opened in the detail drawer
  useEffect(() => {
    setMacroTrend(null);
    setRelatedNews([]);
    setExpandedNewsId(null);
    if (!selectedItem) {
      setRelatedLoading(false);
      return;
    }

    const ctrl = new AbortController();

    if (selectedItem.category === 'macro') {
      const trendQs = new URLSearchParams({
        title: selectedItem.title,
        region: selectedItem.region || '',
        limit: '6',
      });
      void fetch(`/api/research/events/calendar-macro-trend?${trendQs.toString()}`, {
        headers: { Accept: 'application/json' },
        signal: ctrl.signal,
      })
        .then((r) => (r.ok ? r.json() : null))
        .then((payload: CalendarMacroTrendPayload | null) => {
          if (ctrl.signal.aborted || !payload?.available || !payload.points?.length) return;
          setMacroTrend(payload);
        })
        .catch(() => {
          // Graceful hide on unavailable PIT lake or abort
        });
    }

    const relatedQs = new URLSearchParams({
      q: buildCalendarRelatedQuery(selectedItem),
      stock_code: selectedItem.stock_code || selectedItem.logic_entity_symbol || '',
      limit: '3',
    });
    setRelatedLoading(true);
    void fetch(`/api/research/events/calendar-related-news?${relatedQs.toString()}`, {
      headers: { Accept: 'application/json' },
      signal: ctrl.signal,
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((payload: CalendarRelatedNewsPayload | null) => {
        if (ctrl.signal.aborted) return;
        setRelatedNews((payload?.items || []).slice(0, 3));
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setRelatedNews([]);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setRelatedLoading(false);
      });

    return () => {
      ctrl.abort();
    };
  }, [selectedItem]);

  const shiftPeriod = (direction: -1 | 1) => {
    const base = feed?.anchor_date || anchorDate || new Date().toISOString().slice(0, 10);
    setSelectedDay(null);
    setSelectedItemId(null);
    setAnchorDate(viewMode === 'month' ? shiftIsoMonth(base, direction) : shiftIsoDate(base, direction * 7));
  };

  const resetToToday = () => {
    setSelectedDay(null);
    setSelectedItemId(null);
    setAnchorDate('');
  };

  const jumpToCountdownItem = (item: CalendarFeedItem) => {
    setSelectedItemId(item.id);
    setConfirmDeleteId(null);
    if (!railOpen) setRailOpen(true);
    if (feed?.range_start && feed?.range_end && (item.date < feed.range_start || item.date > feed.range_end)) {
      setSelectedDay(null);
      setAnchorDate(item.date);
    }
  };

  const triggerCalendarFinGPT = (item: CalendarFeedItem) => {
    handoffToFinGPT({
      prompt: buildCalendarFinGPTPrompt(item),
      title: item.title,
      toastPrefix: '已带入 FinGPT 预演',
    });
  };

  const triggerCalendarLogicIntake = (item: CalendarFeedItem) => {
    const symbol = (item.stock_code || item.logic_entity_symbol || '').trim();
    handoffToLogicIntake({
      title: item.title,
      text: buildCalendarLogicIntakeText(item),
      source_label: `财经日历 · ${item.source || item.category_label}`,
      evidence_tier: item.category === 'macro' || item.category === 'company' ? 'L1' : 'L2',
      doc_date: item.date,
      target_symbol: symbol || undefined,
      target_theme_slug: item.logic_theme_slug || undefined,
      origin_href: '#/intel/timeline',
    });
  };

  // Keyboard navigation (UI_STANDARDS §4.3: j/k/Arrows, [/], Esc — documented in page-guide-catalog.ts)
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey || pushModalOpen) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.key === 'Escape') {
        if (addOpen) {
          setAddOpen(false);
        } else if (selectedItemId) {
          setSelectedItemId(null);
          setConfirmDeleteId(null);
        }
        return;
      }
      if (event.key === '[') {
        event.preventDefault();
        shiftPeriod(-1);
        return;
      }
      if (event.key === ']') {
        event.preventDefault();
        shiftPeriod(1);
        return;
      }
      if (event.key === 'j' || event.key === 'ArrowDown' || event.key === 'k' || event.key === 'ArrowUp') {
        if (!visibleRowIds.length) return;
        event.preventDefault();
        const curIdx = selectedItemId ? visibleRowIds.indexOf(selectedItemId) : -1;
        const nextIdx =
          event.key === 'j' || event.key === 'ArrowDown'
            ? curIdx < 0
              ? 0
              : Math.min(visibleRowIds.length - 1, curIdx + 1)
            : curIdx <= 0
              ? 0
              : curIdx - 1;
        setSelectedItemId(visibleRowIds[nextIdx]);
        setConfirmDeleteId(null);
        if (!railOpen) setRailOpen(true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visibleRowIds, selectedItemId, addOpen, railOpen, viewMode, anchorDate, feed?.anchor_date, pushModalOpen]);

  const periodRangeLabel = useMemo(() => {
    if (viewMode === 'month') {
      return feed?.month_label || (anchorDate ? `${anchorDate.slice(0, 4)} 年 ${Number(anchorDate.slice(5, 7))} 月` : '本月');
    }
    const span =
      feed?.week_start && feed?.week_end
        ? `${feed.week_start.slice(5).replace('-', '/')}–${feed.week_end.slice(5).replace('-', '/')}`
        : '';
    if (!span) return '本周';
    return anchorDate ? span : `本周 · ${span}`;
  }, [viewMode, feed?.month_label, feed?.week_start, feed?.week_end, anchorDate]);

  const subFilterOptions = CAL_SUB_FILTERS[activeTab] || null;
  const degradedSources = useMemo(
    () => (feed?.sources_status || []).filter((s) => s.status === 'unavailable'),
    [feed?.sources_status],
  );
  const pushChannels = useMemo(() => {
    const raw = pushPreview?.channels || feed?.delivery_channels || [];
    return raw.filter((ch) => ch.enabled);
  }, [pushPreview?.channels, feed?.delivery_channels]);

  const hasActiveFilters = Boolean(
    selectedDay || activeTab !== 'all' || subFilter !== 'all' || highOnly || watchlistOnly || unreleasedOnly || keyword.trim(),
  );

  return (
    <section
      className="intel-page rwb-cal-page rwb-cal2-root"
      data-calendar-workspace="true"
      data-event-timeline="true"
    >
      <IntelNavStrip tabs={props.navTabs} />

      {/* 1. Single-Row Compact Header (strictly UI_STANDARDS components) */}
      <div className="rwb-cal2-header">
        <div className="rwb-cal2-head-left">
          <SegmentedControl
            label="周期视图"
            hideLegend
            size="sm"
            value={viewMode}
            options={[
              { value: 'week', label: '周' },
              { value: 'month', label: '月' },
            ]}
            onChange={(val) => {
              setViewMode(val as CalendarViewMode);
              setSelectedDay(null);
            }}
          />
          <div className="rwb-cal2-date-nav" role="group" aria-label="日期区间切换">
            <button
              type="button"
              className="rwb-cal2-nav-btn"
              aria-label={viewMode === 'month' ? '上一月' : '上一周'}
              data-tooltip={viewMode === 'month' ? '上一月 ([)' : '上一周 ([)'}
              onClick={() => shiftPeriod(-1)}
            >
              <ShellIcon name="chevronLeft" />
            </button>
            <span className="rwb-cal2-range-label">{periodRangeLabel}</span>
            <button
              type="button"
              className="rwb-cal2-nav-btn"
              aria-label={viewMode === 'month' ? '下一月' : '下一周'}
              data-tooltip={viewMode === 'month' ? '下一月 (])' : '下一周 (])'}
              onClick={() => shiftPeriod(1)}
            >
              <ShellIcon name="chevronRight" />
            </button>
          </div>
          {anchorDate ? (
            <Button variant="ghost" size="sm" onClick={resetToToday}>
              {viewMode === 'month' ? '回本月' : '回本周'}
            </Button>
          ) : null}
        </div>

        <div className="rwb-cal2-head-right">
          <IntelSearchBox
            scope="calendar"
            value={keyword}
            ariaLabel="搜索指标、活动、逻辑节点或标的"
            placeholder="搜索指标 / 活动 / 标的..."
            onChange={(next) => setKeyword(next)}
          />
          <RefreshButton
            iconOnly
            size="sm"
            loading={loading}
            aria-label={loading ? '正在刷新财经日历' : '刷新财经日历'}
            title="静默刷新财经日历"
            onClick={() => void loadCalendar({ anchor: anchorDate, view: viewMode, refresh: true })}
          />
          <Button
            variant="secondary"
            size="sm"
            data-cal-push-open="true"
            data-tooltip="预览并推送未来 7 日财经日程至通知渠道"
            onClick={handleOpenPushModal}
          >
            <ShellIcon name="send" />
            <span>推送 7 日日程</span>
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={() => setAddOpen((v) => !v)}
          >
            <ShellIcon name="plus" />
            <span>添加事件</span>
          </Button>
        </div>
      </div>

      {/* Inline Quick-Add Bar (flat hairline strip, zero heavy modal) */}
      {addOpen ? (
        <CalendarQuickAddBar
          titleInputRef={newTitleInputRef}
          title={newTitle}
          date={newDate}
          fallbackDate={feed?.today || ''}
          category={newCategory}
          stockCode={newStockCode}
          busy={addBusy}
          onTitleChange={setNewTitle}
          onDateChange={setNewDate}
          onCategoryChange={setNewCategory}
          onStockCodeChange={setNewStockCode}
          onSubmit={(e) => void handleCreateCustomEvent(e)}
          onCancel={() => setAddOpen(false)}
        />
      ) : null}

      {/* 2. Date Overview: Flat Borderless 8-Col Week Strip OR 7-Col Month Grid */}
      <CalendarPeriodOverview
        viewMode={viewMode}
        feed={feed}
        loading={loading}
        selectedDay={selectedDay}
        onSelectDay={setSelectedDay}
      />

      {error ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void loadCalendar({ anchor: anchorDate, view: viewMode, refresh: true })}
            >
              重试
            </Button>
          }
        >
          财经日历拉取失败：{error}
        </StatusBanner>
      ) : null}

      {!error && degradedSources.length >= 3 && feed ? (
        <StatusBanner tone="warning">
          部分外部日历源当前响应超时（{degradedSources.map((s) => s.label).join('、')}），已展示其余实时源与缓存结果。
        </StatusBanner>
      ) : null}

      {/* 3. Flat Split Workspace + Edge Divider Collapse Handle */}
      <div className={`rwb-cal2-body${railOpen ? '' : ' is-rail-collapsed'}`}>
        <div className="rwb-cal2-main">
          {/* Single Calm Tab + Quick-Toggle Row */}
          <div className="rwb-cal2-tabs-bar">
            <div className="rwb-cal2-tabs-list" role="tablist" aria-label="日历分类">
              {CAL_TABS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === t.id}
                  className={`rwb-cal2-tab${activeTab === t.id ? ' is-active' : ''}`}
                  onClick={() => {
                    setActiveTab(t.id);
                    setSubFilter('all');
                    if (t.id === 'holidays') setSelectedDay(null);
                  }}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div className="rwb-cal2-quick-toggles">
              <button
                type="button"
                className="rwb-cal2-toggle"
                aria-pressed={highOnly}
                onClick={() => setHighOnly((v) => !v)}
              >
                仅重磅
              </button>
              <button
                type="button"
                className="rwb-cal2-toggle"
                data-cal-toggle="portfolio"
                aria-pressed={watchlistOnly}
                onClick={() => setWatchlistOnly((v) => !v)}
              >
                <ShellIcon name={watchlistOnly ? 'bookmarkFilled' : 'bookmark'} />
                <span>持仓/自选</span>
              </button>
            </div>
          </div>

          {/* Contextual Sub-Filter Row (ONLY rendered inside specific tabs, zero clutter on '全部') */}
          {subFilterOptions ? (
            <div className="rwb-cal2-subfilter">
              <div className="rwb-cal2-subfilter-group">
                {subFilterOptions.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`rwb-cal2-chip${subFilter === opt.value ? ' is-active' : ''}`}
                    onClick={() => setSubFilter(opt.value)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              {activeTab === 'macro' ? (
                <button
                  type="button"
                  className="rwb-cal2-toggle"
                  aria-pressed={unreleasedOnly}
                  onClick={() => setUnreleasedOnly((v) => !v)}
                >
                  仅看未公布
                </button>
              ) : null}
            </div>
          ) : null}

          {/* Main Chronological Table */}
          <CalendarEventTable
            loading={loading}
            hasFeed={Boolean(feed)}
            today={feed?.today}
            activeTab={activeTab}
            selectedDay={selectedDay}
            keyword={keyword}
            hasActiveFilters={hasActiveFilters}
            groupedByDate={groupedByDate}
            dayMetaByDate={dayMetaByDate}
            expandedPastDays={expandedPastDays}
            selectedItemId={selectedItemId}
            isBookmarked={isBookmarked}
            onResetFilters={() => {
              setSelectedDay(null);
              setActiveTab('all');
              setSubFilter('all');
              setHighOnly(false);
              setWatchlistOnly(false);
              setUnreleasedOnly(false);
              setKeyword('');
            }}
            onTogglePastDay={(dayIso) =>
              setExpandedPastDays((prev) => ({
                ...prev,
                [dayIso]: !prev[dayIso],
              }))
            }
            onSelectItem={(item, isCurrentlySelected) => {
              setSelectedItemId(isCurrentlySelected ? null : item.id);
              setConfirmDeleteId(null);
              if (!isCurrentlySelected && !railOpen) setRailOpen(true);
            }}
            onToggleBookmark={(item) => void toggleBookmark(item)}
          />
        </div>

        {/* Edge Divider Collapse/Expand Handle (UI_STANDARDS §4.1.5 — zero top-bar button) */}
        <div className="rwb-cal2-divider">
          <button
            type="button"
            className="rwb-cal2-rail-handle"
            aria-label={railOpen ? '收起右侧栏' : '展开右侧栏'}
            data-tooltip={railOpen ? '收起右侧栏' : '展开右侧栏'}
            onClick={() => setRailOpen((v) => !v)}
          >
            <ShellIcon name={railOpen ? 'chevronRight' : 'chevronLeft'} />
          </button>
        </div>

        {/* Flat Borderless Right Rail: Countdown by default; swaps to Event Detail on click */}
        <CalendarRightRail
          loading={loading}
          hasFeed={Boolean(feed)}
          sortedCountdownItems={sortedCountdownItems}
          selectedItem={selectedItem}
          macroTrend={macroTrend}
          relatedNews={relatedNews}
          relatedLoading={relatedLoading}
          expandedNewsId={expandedNewsId}
          confirmDeleteId={confirmDeleteId}
          logicEntitiesHref="#/frameworks/entities"
          onJumpToCountdown={jumpToCountdownItem}
          onCloseDetail={() => {
            setSelectedItemId(null);
            setConfirmDeleteId(null);
          }}
          onTriggerFinGPT={triggerCalendarFinGPT}
          onTriggerLogicIntake={triggerCalendarLogicIntake}
          onToggleNewsItem={setExpandedNewsId}
          onRequestDeleteConfirm={setConfirmDeleteId}
          onDeleteCustomEvent={(item) => void handleDeleteCustomEvent(item)}
        />
      </div>

      {/* 4. One-Click 7-Day Schedule Push Preview & Confirm Modal */}
      <CalendarPushModal
        open={pushModalOpen}
        pushPreviewLoading={pushPreviewLoading}
        pushSending={pushSending}
        pushError={pushError}
        pushPreview={pushPreview}
        pushChannelId={pushChannelId}
        pushChannels={pushChannels}
        onClose={handleClosePushModal}
        onSelectChannel={(nextId) => {
          setPushChannelId(nextId);
          void loadPushPreview(nextId);
        }}
        onCopyMarkdown={() => void handleCopyPushMarkdown()}
        onConfirmPush={() => void handleConfirmPush()}
      />
    </section>
  );
}

export function IntelCalendarWorkspace({ props }: { props: IntelWorkspaceProps }) {
  return <CalendarWorkspaceView props={props} />;
}
