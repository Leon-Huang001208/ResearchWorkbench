import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { IntelWorkspaceProps } from './workspace-types';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { IntelNavStrip, mapDiscoveryCategoryToInstituteGroup } from './intel/intel-shared';

interface CalendarDayHighlight {
  label: string;
  tone: 'holiday' | 'high' | 'watchlist' | 'event';
}

interface CalendarDaySummary {
  date: string;
  day_num?: number;
  label: string;
  weekday: string;
  in_month?: boolean;
  is_today: boolean;
  total: number;
  high_count: number;
  watchlist_count: number;
  holiday_badge?: string;
  highlights?: CalendarDayHighlight[];
}

interface CalendarFeedItem {
  id: string;
  date: string;
  end_date: string | null;
  time_label: string;
  title: string;
  original_title?: string | null;
  category: 'macro' | 'company' | 'events' | 'holidays' | 'exchange' | 'catalyst';
  category_label: string;
  sub_category?: string;
  kind_badge?: string;
  holiday_badge?: string;
  region: string;
  region_label: string;
  currency: string;
  importance: 'high' | 'medium' | 'low';
  previous: string | null;
  forecast: string | null;
  actual: string | null;
  surprise_direction?: 'up' | 'down' | 'flat' | 'pending';
  metric_primary?: string;
  metric_secondary?: string;
  imminent_label?: string;
  is_watchlist: boolean;
  bookmarked?: boolean;
  is_custom?: boolean;
  stock_code: string;
  stock_name: string;
  sector_tag?: string;
  source: string;
  source_url: string | null;
  summary: string;
  event_study_hint: string;
  days_until?: number;
}

interface CalendarFeedPayload {
  view?: 'week' | 'month';
  anchor_date: string;
  today: string;
  week_start: string;
  week_end: string;
  range_start?: string;
  range_end?: string;
  month_label?: string;
  days: CalendarDaySummary[];
  items: CalendarFeedItem[];
  upcoming_holidays?: CalendarFeedItem[];
  upcoming_highlights: CalendarFeedItem[];
  summary: {
    week_total: number;
    week_high: number;
    week_watchlist: number;
    total_loaded: number;
  };
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  retrieved_at?: string;
}

function shiftIsoDate(isoDate: string, deltaDays: number): string {
  const parsed = Date.parse(`${isoDate}T00:00:00Z`);
  if (Number.isNaN(parsed)) return isoDate;
  const next = new Date(parsed + deltaDays * 86400 * 1000);
  return next.toISOString().slice(0, 10);
}

function shiftIsoMonth(isoDate: string, deltaMonths: number): string {
  const parts = isoDate.split('-').map((n) => Number(n));
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return isoDate;
  const d = new Date(Date.UTC(parts[0], parts[1] - 1 + deltaMonths, 1));
  return d.toISOString().slice(0, 10);
}

function buildCalendarHarnessPrompt(item: CalendarFeedItem): string {
  const nums = [
    item.previous ? `前值 ${item.previous}` : '',
    item.forecast ? `预期 ${item.forecast}` : '',
    item.actual ? `公布值 ${item.actual}` : '',
  ]
    .filter(Boolean)
    .join(' / ');
  return [
    `请针对以下财经/公司日程事件开展事件研究预演（T-5 ~ T+20）：`,
    `事件名称：${item.title}`,
    `发生时间：${item.date}${item.end_date ? ` 至 ${item.end_date}` : ''} ${item.time_label}`,
    `地区与类别：${item.region_label} · ${item.category_label}（重要度：${item.importance}）`,
    nums ? `关键数值口径：${nums}` : '',
    item.stock_code ? `关联标的：${item.stock_name || ''} ${item.stock_code}` : '',
    `来源：${item.source}`,
    `\n请按机构买方事件研究框架输出：`,
    `1. 本次事件的核心预期差与可能情景（超预期 / 符合预期 / 不及预期）`,
    `2. 历史同类事件在 T-5 ~ T+20 窗口期对核心资产（权益/利率/汇率/对应个股）的典型传导路径与胜率规律`,
    `3. 事件前后最需要盯盘验证的 2~3 个领先信号与仓位风控建议`,
  ]
    .filter(Boolean)
    .join('\n');
}

const CAL_TABS: Array<{ id: 'all' | 'macro' | 'company' | 'events' | 'holidays'; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'macro', label: '宏观' },
  { id: 'company', label: '公司' },
  { id: 'events', label: '活动' },
  { id: 'holidays', label: '休市' },
];

const CAL_SUB_FILTERS: Record<string, Array<{ value: string; label: string }>> = {
  macro: [
    { value: 'all', label: '全部' },
    { value: 'CN', label: '中国' },
    { value: 'US', label: '美国' },
    { value: 'EU', label: '欧元区' },
    { value: 'JP', label: '日本' },
    { value: 'GB', label: '英国' },
  ],
  company: [
    { value: 'all', label: '全部' },
    { value: '财报', label: '财报与预告' },
    { value: '新股', label: '新股' },
    { value: '交易提醒', label: '分红/解禁' },
  ],
  events: [
    { value: 'all', label: '全部' },
    { value: '产业大会', label: '产业大会' },
    { value: '赛事活动', label: '赛事活动' },
    { value: '政策会议', label: '政策会议' },
    { value: '指数调样', label: '指数调样' },
  ],
  holidays: [
    { value: 'all', label: '全部' },
    { value: 'CN', label: '中国' },
    { value: 'HK', label: '香港' },
    { value: 'US', label: '美国' },
  ],
};

function CalendarWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const [feed, setFeed] = useState<CalendarFeedPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'week' | 'month'>('week');
  const [anchorDate, setAnchorDate] = useState<string>('');
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'all' | 'macro' | 'company' | 'events' | 'holidays'>('all');
  const [subFilter, setSubFilter] = useState<string>('all');
  const [unreleasedOnly, setUnreleasedOnly] = useState(false);
  const [highOnly, setHighOnly] = useState(false);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [railOpen, setRailOpen] = useState(true);
  const [expandedPastDays, setExpandedPastDays] = useState<Record<string, boolean>>({});
  const [bookmarkMap, setBookmarkMap] = useState<Record<string, boolean>>({});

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

  const loadCalendar = async (opts?: { anchor?: string; view?: 'week' | 'month'; refresh?: boolean }) => {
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

  const sourcePool = useMemo(() => {
    if (activeTab === 'holidays' && !selectedDay && (feed?.upcoming_holidays?.length || 0) > 0) {
      const merged = new Map<string, CalendarFeedItem>();
      for (const it of feed?.items || []) {
        if (it.category === 'holidays' || it.category === 'exchange') merged.set(it.id, it);
      }
      for (const it of feed?.upcoming_holidays || []) {
        if (!merged.has(it.id)) merged.set(it.id, it);
      }
      return [...merged.values()].sort((a, b) => a.date.localeCompare(b.date));
    }
    return feed?.items || [];
  }, [feed?.items, feed?.upcoming_holidays, activeTab, selectedDay]);

  const filteredItems = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return sourcePool.filter((item) => {
      const normCat = item.category === 'exchange' ? 'holidays' : item.category;
      if (selectedDay && item.date !== selectedDay) return false;
      if (activeTab !== 'all' && normCat !== activeTab) return false;
      if (subFilter !== 'all') {
        if (activeTab === 'macro' || activeTab === 'holidays') {
          if (item.region !== subFilter) return false;
        } else {
          if ((item.sub_category || '') !== subFilter) return false;
        }
      }
      if (unreleasedOnly && activeTab === 'macro' && Boolean(item.actual)) return false;
      if (highOnly && item.importance !== 'high') return false;
      if (watchlistOnly && !item.is_watchlist && !isBookmarked(item)) return false;
      if (kw) {
        const hay = `${item.title} ${item.region_label} ${item.category_label} ${item.sub_category || ''} ${item.stock_code} ${item.stock_name} ${item.sector_tag || ''} ${item.source} ${item.summary}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourcePool, selectedDay, activeTab, subFilter, unreleasedOnly, highOnly, watchlistOnly, keyword, bookmarkMap]);

  const groupedByDate = useMemo(() => {
    const map = new Map<string, CalendarFeedItem[]>();
    for (const item of filteredItems) {
      const list = map.get(item.date) || [];
      list.push(item);
      map.set(item.date, list);
    }
    return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [filteredItems]);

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

  const triggerCalendarHarness = (item: CalendarFeedItem) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(item.category === 'macro' ? '宏观' : item.title),
          prompt: buildCalendarHarnessPrompt(item),
          statusMessage: `已带入日程事件「${item.title}」到 Harness 预演事件影响（未自动发送）`,
        },
      }),
    );
  };

  // Keyboard navigation (UI_STANDARDS §4.3: j/k/Arrows, [/], Esc — documented in page-guide-catalog.ts)
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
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
  }, [visibleRowIds, selectedItemId, addOpen, railOpen, viewMode, anchorDate, feed?.anchor_date]);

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

  const renderMetricCell = (item: CalendarFeedItem) => {
    const normCat = item.category === 'exchange' ? 'holidays' : item.category;
    if (normCat === 'macro') {
      const dir = item.surprise_direction || 'pending';
      const toneCls =
        dir === 'up'
          ? 'is-up'
          : dir === 'down'
            ? 'is-down'
            : item.actual
              ? 'is-flat'
              : 'is-pending';
      const primaryText = item.actual || item.imminent_label || '待公布';
      const secondaryText = item.forecast
        ? `预期 ${item.forecast}`
        : item.previous
          ? `前值 ${item.previous}`
          : '';
      return (
        <div className="rwb-cal2-metric">
          <span className={`rwb-cal2-metric-main ${toneCls}${item.imminent_label ? ' is-imminent' : ''}`}>
            {primaryText}
          </span>
          {secondaryText ? <span className="rwb-cal2-metric-sub">{secondaryText}</span> : null}
        </div>
      );
    }
    if (normCat === 'holidays') {
      return (
        <div className="rwb-cal2-metric">
          <span className="rwb-cal2-metric-hol">{item.metric_primary || item.holiday_badge || item.time_label}</span>
          {item.metric_secondary ? <span className="rwb-cal2-metric-sub">{item.metric_secondary}</span> : null}
        </div>
      );
    }
    if (item.stock_code) {
      return (
        <div className="rwb-cal2-metric">
          <a
            href={`#/assets?asset=${encodeURIComponent(item.stock_code)}`}
            className="rwb-cal2-ticker-link"
            onClick={(e) => e.stopPropagation()}
            data-tooltip={`进入 ${item.stock_code} F9 深度终端`}
          >
            {item.stock_code}
          </a>
          {item.metric_secondary ? <span className="rwb-cal2-metric-sub">{item.metric_secondary}</span> : null}
        </div>
      );
    }
    return (
      <div className="rwb-cal2-metric">
        <span className="rwb-cal2-metric-tag">{item.sector_tag || item.metric_primary || ''}</span>
      </div>
    );
  };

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
              setViewMode(val as 'week' | 'month');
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
            ariaLabel="搜索指标、活动或标的"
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
        <form className="rwb-cal2-quick-add" onSubmit={(e) => void handleCreateCustomEvent(e)}>
          <input
            ref={newTitleInputRef}
            type="text"
            className="rwb-cal2-input is-title"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="输入自定义事件名称（如：英伟达 GTC / 公司调研 / 政策窗口）"
            maxLength={180}
          />
          <input
            type="date"
            className="rwb-cal2-input is-date"
            value={newDate || feed?.today || ''}
            onChange={(e) => setNewDate(e.target.value)}
            aria-label="事件日期"
          />
          <Select
            value={newCategory}
            onChange={(e) => setNewCategory(e.target.value as 'events' | 'macro' | 'company' | 'holidays')}
            aria-label="事件类别"
            className="rwb-cal2-select"
          >
            <option value="events">活动与赛事</option>
            <option value="macro">宏观经济</option>
            <option value="company">公司与交易</option>
            <option value="holidays">节假与休市</option>
          </Select>
          <input
            type="text"
            className="rwb-cal2-input is-code"
            value={newStockCode}
            onChange={(e) => setNewStockCode(e.target.value)}
            placeholder="关联代码（可选）"
            maxLength={20}
          />
          <Button type="submit" variant="primary" size="sm" pending={addBusy}>
            保存
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={() => setAddOpen(false)}>
            取消
          </Button>
        </form>
      ) : null}

      {/* 2. Date Overview: Flat Borderless 8-Col Week Strip OR 7-Col Month Grid */}
      {viewMode === 'week' ? (
        <div className="rwb-cal2-week-strip" role="tablist" aria-label="本周7日分布">
          <button
            type="button"
            role="tab"
            aria-selected={selectedDay === null}
            className={`rwb-cal2-day-cell${selectedDay === null ? ' is-active' : ''}`}
            onClick={() => setSelectedDay(null)}
          >
            <div className="rwb-cal2-day-head">
              <span className="rwb-cal2-day-wk">整周</span>
            </div>
            {loading && !feed ? (
              <span className="rwb-skel-bar is-col-sm" aria-hidden="true" />
            ) : (
              <>
                <strong className="rwb-cal2-day-num">{feed?.summary.week_total ?? 0} 项</strong>
                <div className="rwb-cal2-day-labels">
                  {(feed?.summary.week_high ?? 0) > 0 ? (
                    <span className="is-imp">重磅 {feed?.summary.week_high}</span>
                  ) : null}
                  {(feed?.summary.week_watchlist ?? 0) > 0 ? (
                    <span className="is-wl">自选 {feed?.summary.week_watchlist}</span>
                  ) : null}
                </div>
              </>
            )}
          </button>

          {loading && !feed
            ? [0, 1, 2, 3, 4, 5, 6].map((idx) => (
                <div key={idx} className="rwb-cal2-day-cell is-skel" aria-hidden="true">
                  <span className="rwb-skel-bar is-col-sm" />
                  <span className="rwb-skel-bar is-col-md" />
                </div>
              ))
            : (feed?.days || []).slice(0, 7).map((d) => {
                const isActive = selectedDay === d.date;
                return (
                  <button
                    key={d.date}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    className={`rwb-cal2-day-cell${isActive ? ' is-active' : ''}${d.is_today ? ' is-today' : ''}`}
                    onClick={() => setSelectedDay(isActive ? null : d.date)}
                  >
                    <div className="rwb-cal2-day-head">
                      <span className="rwb-cal2-day-wk">{d.weekday}</span>
                      {d.is_today ? (
                        <span className="rwb-cal2-today-tag">今日</span>
                      ) : d.holiday_badge ? (
                        <span className="rwb-cal2-hol-tag">{d.holiday_badge}</span>
                      ) : (
                        <span className="rwb-cal2-day-cnt">{d.total}</span>
                      )}
                    </div>
                    <strong className="rwb-cal2-day-num">{d.label}</strong>
                    <div className="rwb-cal2-day-labels">
                      {d.high_count > 0 ? <span className="is-imp">重磅 {d.high_count}</span> : null}
                      {d.watchlist_count > 0 ? <span className="is-wl">自选 {d.watchlist_count}</span> : null}
                    </div>
                  </button>
                );
              })}
        </div>
      ) : (
        <div className="rwb-cal2-month-wrap" aria-label="月历视图">
          <div className="rwb-cal2-month-weekdays">
            {['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((wk) => (
              <span key={wk}>{wk}</span>
            ))}
          </div>
          <div className="rwb-cal2-month-grid">
            {(feed?.days || []).map((d) => {
              const isActive = selectedDay === d.date;
              const hasHol = Boolean(d.holiday_badge);
              return (
                <button
                  key={d.date}
                  type="button"
                  className={`rwb-cal2-mcell${d.in_month === false ? ' is-dim' : ''}${hasHol ? ' is-hol' : ''}${isActive ? ' is-active' : ''}`}
                  onClick={() => setSelectedDay(isActive ? null : d.date)}
                >
                  <div className="rwb-cal2-mcell-top">
                    <span className="rwb-cal2-mcell-day">{d.day_num ?? Number(d.date.slice(8))}</span>
                    {d.is_today ? (
                      <span className="rwb-cal2-today-tag">今</span>
                    ) : d.total > 0 ? (
                      <span className="rwb-cal2-day-cnt">{d.total}</span>
                    ) : null}
                  </div>
                  {(d.highlights || []).slice(0, 2).map((h, i) => (
                    <span key={i} className={`rwb-cal2-mtag is-${h.tone}`} data-tooltip={h.label}>
                      {h.label}
                    </span>
                  ))}
                </button>
              );
            })}
          </div>
        </div>
      )}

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
                aria-pressed={watchlistOnly}
                onClick={() => setWatchlistOnly((v) => !v)}
              >
                <ShellIcon name={watchlistOnly ? 'bookmarkFilled' : 'bookmark'} />
                <span>自选</span>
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
          {loading && !feed ? (
            <div className="rwb-cal2-skel" role="status" aria-label="正在加载财经日历">
              <div className="rwb-skel-table">
                {[0, 1, 2, 3, 4, 5].map((idx) => (
                  <div key={idx} className="rwb-skel-table-row">
                    <span className="rwb-skel-bar is-col-sm" />
                    <span className="rwb-skel-bar is-col-sm" />
                    <span className={`rwb-skel-bar is-col-lg is-w${(idx % 3) + 1}`} />
                    <span className="rwb-skel-bar is-col-md" />
                  </div>
                ))}
              </div>
            </div>
          ) : groupedByDate.length === 0 ? (
            <StateView
              variant="empty"
              title="当前筛选条件下暂无日程"
              action={
                selectedDay || activeTab !== 'all' || subFilter !== 'all' || highOnly || watchlistOnly || unreleasedOnly || Boolean(keyword.trim()) ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setSelectedDay(null);
                      setActiveTab('all');
                      setSubFilter('all');
                      setHighOnly(false);
                      setWatchlistOnly(false);
                      setUnreleasedOnly(false);
                      setKeyword('');
                    }}
                  >
                    重置筛选
                  </Button>
                ) : undefined
              }
            >
              <p>可切换「周 / 月」区间或重置筛选条件浏览更多财经与市场日程。</p>
            </StateView>
          ) : (
            <div className="rwb-cal2-table-scroll">
              <table className="rwb-cal-table rwb-cal2-table" data-no-sort="true">
                {activeTab === 'macro' ? (
                  <>
                    <colgroup>
                      <col className="col-time" />
                      <col className="col-region" />
                      <col />
                      <col className="col-num" />
                      <col className="col-num" />
                      <col className="col-num" />
                      <col className="col-bm" />
                    </colgroup>
                    <thead>
                      <tr>
                        <th>时间</th>
                        <th>地区</th>
                        <th>经济指标</th>
                        <th className="is-num">前值</th>
                        <th className="is-num">预期</th>
                        <th className="is-num">公布</th>
                        <th />
                      </tr>
                    </thead>
                  </>
                ) : (
                  <colgroup>
                    <col className="col-time" />
                    <col className="col-kind" />
                    <col />
                    <col className="col-metric" />
                    <col className="col-bm" />
                  </colgroup>
                )}
                <tbody>
                  {groupedByDate.map(([dayIso, dayItems]) => {
                    const meta = dayMetaByDate.get(dayIso);
                    const isPastDay =
                      !selectedDay &&
                      !keyword.trim() &&
                      activeTab !== 'holidays' &&
                      Boolean(feed?.today) &&
                      dayIso < (feed?.today || '');
                    const isToday = dayIso === feed?.today;
                    const isCollapsed = isPastDay && !expandedPastDays[dayIso];
                    const highInDay = dayItems.filter((x) => x.importance === 'high').length;
                    const colSpan = activeTab === 'macro' ? 7 : 5;
                    return (
                      <React.Fragment key={dayIso}>
                        {!selectedDay ? (
                          <tr
                            className={`rwb-cal2-dgrp${isPastDay ? ' is-collapsible' : ''}${isToday ? ' is-today' : ''}`}
                            onClick={
                              isPastDay
                                ? () =>
                                    setExpandedPastDays((prev) => ({
                                      ...prev,
                                      [dayIso]: !prev[dayIso],
                                    }))
                                : undefined
                            }
                          >
                            <td colSpan={colSpan}>
                              <div className="rwb-cal2-dgrp-inner">
                                <span className="rwb-cal2-dgrp-left">
                                  <span>
                                    {dayIso}
                                    {meta?.weekday ? ` · ${meta.weekday}` : ''}
                                    {isToday ? ' · 今日' : ''}
                                  </span>
                                  {isPastDay ? <span className="rwb-cal2-past-tag">已过</span> : null}
                                  {meta?.holiday_badge ? (
                                    <span className="rwb-cal2-hol-tag">{meta.holiday_badge}</span>
                                  ) : null}
                                </span>
                                <span className="rwb-cal2-dgrp-right">
                                  <span>
                                    {dayItems.length} 项{highInDay > 0 ? ` · 重磅 ${highInDay}` : ''}
                                  </span>
                                  {isPastDay ? (
                                    <span className="rwb-cal2-dgrp-act">{isCollapsed ? '展开' : '收起'}</span>
                                  ) : null}
                                </span>
                              </div>
                            </td>
                          </tr>
                        ) : null}

                        {!isCollapsed
                          ? dayItems.map((item) => {
                              const isSelected = selectedItemId === item.id;
                              const saved = isBookmarked(item);
                              const dir = item.surprise_direction || 'pending';
                              const actTone =
                                dir === 'up'
                                  ? 'is-up'
                                  : dir === 'down'
                                    ? 'is-down'
                                    : item.actual
                                      ? 'is-flat'
                                      : 'is-pending';
                              if (activeTab === 'macro') {
                                return (
                                  <tr
                                    key={item.id}
                                    className={`rwb-cal2-row${isSelected ? ' is-selected' : ''}`}
                                    onClick={() => {
                                      setSelectedItemId(isSelected ? null : item.id);
                                      setConfirmDeleteId(null);
                                      if (!isSelected && !railOpen) setRailOpen(true);
                                    }}
                                  >
                                    <td className="rwb-cal2-time">{item.time_label}</td>
                                    <td className="rwb-cal2-kind">{item.region_label}</td>
                                    <td className="rwb-cal2-title-cell">
                                      <div className="rwb-cal2-title" data-tooltip={item.title}>
                                        {item.title}
                                      </div>
                                    </td>
                                    <td className="is-num is-muted">{item.previous || '—'}</td>
                                    <td className="is-num is-muted">{item.forecast || '—'}</td>
                                    <td className={`is-num rwb-cal2-act ${actTone}`}>
                                      {item.actual || item.imminent_label || '—'}
                                    </td>
                                    <td className="rwb-cal2-bm-cell">
                                      <button
                                        type="button"
                                        className={`rwb-cal2-bm-btn${saved ? ' is-saved' : ''}`}
                                        aria-label={saved ? '取消收藏' : '加入收藏'}
                                        data-tooltip={saved ? '取消收藏' : '加入自选收藏'}
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          void toggleBookmark(item);
                                        }}
                                      >
                                        <ShellIcon name={saved ? 'bookmarkFilled' : 'bookmark'} />
                                      </button>
                                    </td>
                                  </tr>
                                );
                              }

                              const normCat = item.category === 'exchange' ? 'holidays' : item.category;
                              return (
                                <tr
                                  key={item.id}
                                  className={`rwb-cal2-row${isSelected ? ' is-selected' : ''}`}
                                  onClick={() => {
                                    setSelectedItemId(isSelected ? null : item.id);
                                    setConfirmDeleteId(null);
                                    if (!isSelected && !railOpen) setRailOpen(true);
                                  }}
                                >
                                  <td className="rwb-cal2-time">{item.time_label}</td>
                                  <td className="rwb-cal2-kind">{item.kind_badge || item.category_label}</td>
                                  <td className="rwb-cal2-title-cell">
                                    <div className="rwb-cal2-title" data-tooltip={item.title}>
                                      {item.title}
                                    </div>
                                    <div className="rwb-cal2-subline">
                                      <span>{item.region_label}</span>
                                      {item.is_watchlist ? <span className="is-wl">自选</span> : null}
                                      {item.importance === 'high' && normCat !== 'holidays' ? (
                                        <span className="is-imp">重磅</span>
                                      ) : null}
                                      {item.is_custom ? <span className="is-wl">自建</span> : null}
                                    </div>
                                  </td>
                                  <td className="rwb-cal2-metric-cell">{renderMetricCell(item)}</td>
                                  <td className="rwb-cal2-bm-cell">
                                    <button
                                      type="button"
                                      className={`rwb-cal2-bm-btn${saved ? ' is-saved' : ''}`}
                                      aria-label={saved ? '取消收藏' : '加入收藏'}
                                      data-tooltip={saved ? '取消收藏' : '加入自选收藏'}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        void toggleBookmark(item);
                                      }}
                                    >
                                      <ShellIcon name={saved ? 'bookmarkFilled' : 'bookmark'} />
                                    </button>
                                  </td>
                                </tr>
                              );
                            })
                          : null}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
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

        {/* Flat Borderless Right Rail: ONLY Countdown by default; swaps to Event Detail on click */}
        <aside className="rwb-cal2-rail" aria-label="重磅倒计时与事件详情">
          {!selectedItem ? (
            <div className="rwb-cal2-upcoming">
              <div className="rwb-cal2-rail-head">
                <h2>重磅倒计时</h2>
                <span>未来 60 天</span>
              </div>
              {loading && !feed ? (
                <div className="rwb-inline-skel-rows" aria-hidden="true">
                  <span className="rwb-skel-bar is-col-lg is-w1" />
                  <span className="rwb-skel-bar is-col-lg is-w2" />
                  <span className="rwb-skel-bar is-col-lg is-w3" />
                </div>
              ) : feed?.upcoming_highlights?.length ? (
                <div className="rwb-cal2-cd-list">
                  {feed.upcoming_highlights.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className="rwb-cal2-cd-item"
                      onClick={() => jumpToCountdownItem(item)}
                    >
                      <div className="rwb-cal2-cd-info">
                        <div className="rwb-cal2-cd-name" data-tooltip={item.title}>
                          {item.title}
                        </div>
                        <div className="rwb-cal2-cd-meta">
                          {item.date.slice(5)} · {item.region_label}
                        </div>
                      </div>
                      <span className="rwb-cal2-cd-days">
                        {item.days_until === 0 ? '今日' : `${item.days_until}天后`}
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <StateView variant="empty" title="暂无未来 60 天重磅日程" />
              )}
            </div>
          ) : (
            <article className="rwb-cal2-detail" key={selectedItem.id}>
              <button
                type="button"
                className="rwb-cal2-back-btn"
                onClick={() => {
                  setSelectedItemId(null);
                  setConfirmDeleteId(null);
                }}
              >
                <ShellIcon name="chevronLeft" />
                <span>返回倒计时</span>
              </button>
              <h2 className="rwb-cal2-detail-title">{selectedItem.title}</h2>
              {selectedItem.original_title ? (
                <p className="rwb-cal2-detail-orig">{selectedItem.original_title}</p>
              ) : null}
              <div className="rwb-cal2-detail-meta">
                <span>
                  {selectedItem.date}
                  {selectedItem.end_date ? ` 至 ${selectedItem.end_date}` : ''} {selectedItem.time_label}
                </span>
                <span>· {selectedItem.region_label}</span>
                <span>· {selectedItem.sub_category || selectedItem.category_label}</span>
              </div>

              {selectedItem.previous || selectedItem.forecast || selectedItem.actual ? (
                <dl className="rwb-cal2-detail-kv">
                  <div>
                    <dt>前值</dt>
                    <dd className="is-muted">{selectedItem.previous || '—'}</dd>
                  </div>
                  <div>
                    <dt>预期</dt>
                    <dd className="is-muted">{selectedItem.forecast || '—'}</dd>
                  </div>
                  <div>
                    <dt>公布</dt>
                    <dd
                      className={
                        selectedItem.surprise_direction === 'up'
                          ? 'is-up'
                          : selectedItem.surprise_direction === 'down'
                            ? 'is-down'
                            : ''
                      }
                    >
                      {selectedItem.actual || selectedItem.imminent_label || '待公布'}
                    </dd>
                  </div>
                </dl>
              ) : null}

              {selectedItem.summary ? <p className="rwb-cal2-detail-note">{selectedItem.summary}</p> : null}
              <div className="rwb-cal2-detail-source">来源：{selectedItem.source}</div>

              <div className="rwb-cal2-detail-actions">
                <Button variant="primary" size="sm" onClick={() => triggerCalendarHarness(selectedItem)}>
                  Harness 预演
                </Button>
                {selectedItem.stock_code ? (
                  <a
                    className="rwb-cal2-detail-link"
                    href={`#/assets?asset=${encodeURIComponent(selectedItem.stock_code)}`}
                  >
                    {selectedItem.stock_code} F9 ↗
                  </a>
                ) : null}
                {(() => {
                  const href = sanitizeHref(selectedItem.source_url || undefined);
                  return href ? (
                    <a href={href} target="_blank" rel="noopener noreferrer" className="rwb-cal2-detail-link">
                      原站 ↗
                    </a>
                  ) : null;
                })()}
              </div>

              {selectedItem.is_custom ? (
                <div className="rwb-cal2-custom-delete">
                  {confirmDeleteId === selectedItem.id ? (
                    <>
                      <Button
                        variant="danger"
                        size="sm"
                        onClick={() => void handleDeleteCustomEvent(selectedItem)}
                      >
                        确认删除
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => setConfirmDeleteId(null)}>
                        取消
                      </Button>
                    </>
                  ) : (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rwb-cal2-del-trigger"
                      onClick={() => setConfirmDeleteId(selectedItem.id)}
                    >
                      <ShellIcon name="trash" />
                      <span>删除此自建日程</span>
                    </Button>
                  )}
                </div>
              ) : null}
            </article>
          )}
        </aside>
      </div>
    </section>
  );
}

export function IntelCalendarWorkspace({ props }: { props: IntelWorkspaceProps }) {
  return <CalendarWorkspaceView props={props} />;
}
