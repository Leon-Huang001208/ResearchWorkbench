import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { SafeMarkdown, sanitizeHref } from './workspace-utils';
import type { IntelWorkspaceProps } from './workspace-types';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { handoffToFinGPT, handoffToLogicIntake } from './intel/intel-handoffs';
import { IntelNavStrip } from './intel/intel-shared';
import './styles/intel-calendar.css';

interface CalendarDayHighlight {
  label: string;
  tone: 'holding' | 'holiday' | 'high' | 'watchlist' | 'event';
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
  holding_count?: number;
  holiday_badge?: string;
  highlights?: CalendarDayHighlight[];
}

interface CalendarDeliveryChannel {
  id: string;
  name: string;
  kind: string;
  enabled: boolean;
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
  is_holding?: boolean;
  is_watchlist: boolean;
  is_logic_node?: boolean;
  logic_theme_slug?: string;
  logic_theme_name?: string;
  logic_entity_symbol?: string;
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
  delivery_channels?: CalendarDeliveryChannel[];
  summary: {
    week_total: number;
    week_high: number;
    week_watchlist: number;
    week_holding?: number;
    total_loaded: number;
  };
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  retrieved_at?: string;
}

interface CalendarMacroTrendPoint {
  date: string;
  value: number;
}

interface CalendarMacroTrendPayload {
  available: boolean;
  series_key: string;
  series_name: string;
  unit: string;
  frequency: string;
  latest_value: number | null;
  previous_value: number | null;
  delta: number | null;
  points: CalendarMacroTrendPoint[];
}

interface CalendarRelatedNewsItem {
  id: string;
  title: string;
  ts: number;
  src: string;
  url: string;
  text: string;
}

interface CalendarRelatedNewsPayload {
  items: CalendarRelatedNewsItem[];
  query: string;
  stock_code: string;
}

interface CalendarPushResponse {
  pushed: boolean;
  dry_run: boolean;
  days: number;
  item_count: number;
  title: string;
  markdown: string;
  channel_id: string | null;
  channel_name?: string;
  channels?: CalendarDeliveryChannel[];
  reason?: 'channel_not_configured' | 'delivery_failed' | string;
  message?: string;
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

export function buildCalendarFinGPTPrompt(item: CalendarFeedItem): string {
  const nums = [
    item.previous ? `前值 ${item.previous}` : '',
    item.forecast ? `预期 ${item.forecast}` : '',
    item.actual ? `公布值 ${item.actual}` : '',
  ]
    .filter(Boolean)
    .join(' / ');
  const symbol = item.stock_code || item.logic_entity_symbol || '';
  return [
    `请针对以下财经/公司日程事件开展事件研究预演（T-5 ~ T+20）：`,
    `事件名称：${item.title}`,
    `发生时间：${item.date}${item.end_date ? ` 至 ${item.end_date}` : ''} ${item.time_label}`,
    `地区与类别：${item.region_label} · ${item.sub_category || item.category_label}（重要度：${item.importance}）`,
    item.is_holding ? `组合属性：当前策略持仓股（防踩雷高优先级）` : '',
    item.is_logic_node && item.logic_theme_name ? `Logic OS 验证主线：${item.logic_theme_name}` : '',
    nums ? `关键数值口径：${nums}` : '',
    symbol ? `关联标的：${item.stock_name ? `${item.stock_name} ` : ''}${symbol}` : '',
    item.summary ? `事件摘要：${item.summary}` : '',
    `来源：${item.source}`,
    ``,
    `请按机构买方事件研究框架输出：`,
    `1. 本次事件的核心预期差与情景推演（超预期 / 符合预期 / 不及预期）`,
    `2. 历史同类事件在 T-5 ~ T+20 窗口期对核心资产（权益/利率/汇率/对应标的）的典型传导路径`,
    `3. 事件前后最需要盯盘验证的 2~3 个领先信号与仓位风控建议`,
  ]
    .filter(Boolean)
    .join('\n');
}

function buildCalendarLogicIntakeText(item: CalendarFeedItem): string {
  const nums = [
    item.previous ? `前值 ${item.previous}` : '',
    item.forecast ? `预期 ${item.forecast}` : '',
    item.actual ? `公布值 ${item.actual}` : '',
  ]
    .filter(Boolean)
    .join(' / ');
  const symbol = item.stock_code || item.logic_entity_symbol || '';
  return [
    `日程事件：${item.title}`,
    `时间：${item.date}${item.end_date ? ` 至 ${item.end_date}` : ''} ${item.time_label}`,
    `地区与类别：${item.region_label} · ${item.sub_category || item.category_label}`,
    symbol ? `关联标的：${item.stock_name ? `${item.stock_name} ` : ''}${symbol}` : '',
    nums ? `数值口径：${nums}` : '',
    item.summary ? `摘要：${item.summary}` : '',
    `来源：${item.source}`,
  ]
    .filter(Boolean)
    .join('\n');
}

function buildCalendarRelatedQuery(item: CalendarFeedItem): string {
  const candidate =
    String(item.stock_name || '').trim() ||
    String(item.logic_theme_name || '').trim() ||
    String(item.title || '').trim();
  return candidate.slice(0, 48);
}

export function buildCalendarResearchHref(item: CalendarFeedItem): string {
  const params = new URLSearchParams();
  const q = buildCalendarRelatedQuery(item);
  if (q) params.set('q', q);
  const symbol = String(item.stock_code || item.logic_entity_symbol || '').trim();
  if (symbol) params.set('asset', symbol);
  return `#/intel/search?${params.toString()}`;
}

function formatTrendNumber(val: number | null | undefined, unit?: string): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  const abs = Math.abs(val);
  const formatted = abs >= 1000 ? val.toFixed(0) : abs >= 100 ? val.toFixed(1) : val.toFixed(2);
  const clean = formatted.replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
  if (!unit) return clean;
  return unit === '%' ? `${clean}%` : `${clean} ${unit}`;
}

function formatTrendDelta(delta: number | null | undefined, unit?: string): { text: string; cls: string } | null {
  if (typeof delta !== 'number' || !Number.isFinite(delta)) return null;
  if (Math.abs(delta) < 1e-9) return { text: '持平', cls: '' };
  const sign = delta > 0 ? '+' : '';
  const abs = Math.abs(delta);
  const num = abs >= 100 ? delta.toFixed(1) : delta.toFixed(2);
  const clean = num.replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
  const suffix = unit === '%' ? 'pp' : unit ? ` ${unit}` : '';
  return {
    text: `${sign}${clean}${suffix}`,
    cls: delta > 0 ? 'is-up' : 'is-down',
  };
}

function formatShortPeriodDate(iso: string): string {
  const s = String(iso || '').trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return `${s.slice(2, 4)}/${s.slice(5, 7)}`;
  return s.slice(0, 7);
}

function formatFlashTimestamp(ts?: number): string {
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return '--';
  const ms = ts > 1e12 ? ts : ts * 1000;
  try {
    const d = new Date(ms);
    const parts = new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(d);
    const pick = (t: string) => parts.find((p) => p.type === t)?.value || '00';
    return `${pick('month')}-${pick('day')} ${pick('hour')}:${pick('minute')}`;
  } catch {
    return '--';
  }
}

function itemPriorityRank(item: CalendarFeedItem): number {
  if (item.is_holding) return 0;
  if (item.is_logic_node) return 1;
  if (item.is_watchlist) return 2;
  if (item.importance === 'high') return 3;
  return 4;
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
    { value: '央行与流动性', label: '央行与流动性' },
    { value: '宏观数据', label: '宏观数据' },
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
    { value: '交易机制', label: '交易机制' },
    { value: '逻辑验证', label: '逻辑节点' },
    { value: '指数调样', label: '指数调样' },
    { value: '政策会议', label: '政策会议' },
    { value: '产业大会', label: '产业大会' },
    { value: '赛事活动', label: '赛事活动' },
  ],
  holidays: [
    { value: 'all', label: '全部' },
    { value: '南向休市', label: '南向休市' },
    { value: 'CN', label: '中国' },
    { value: 'HK', label: '香港' },
    { value: 'US', label: '美国' },
  ],
};

const NOTABLE_SUB_CATEGORIES = new Set(['交易机制', '央行与流动性', '南向休市', '指数调样']);

function MacroTrendMiniChart({ trend }: { trend: CalendarMacroTrendPayload }) {
  const points = (trend.points || []).slice(-6);
  if (!trend.available || points.length === 0) return null;

  const width = 240;
  const height = 64;
  const padX = 14;
  const padTop = 10;
  const padBottom = 10;
  const plotW = width - padX * 2;
  const plotH = height - padTop - padBottom;

  const values = points.map((p) => p.value);
  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const span = maxVal - minVal;

  const coords = points.map((pt, idx) => {
    const x = points.length === 1 ? width / 2 : padX + (idx / (points.length - 1)) * plotW;
    const norm = span > 1e-9 ? (pt.value - minVal) / span : 0.5;
    const y = padTop + (1 - norm) * plotH;
    return { ...pt, x, y, norm };
  });

  const polylinePoints = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
  const barWidth = Math.min(18, Math.max(8, plotW / Math.max(points.length, 3) - 8));
  const deltaInfo = formatTrendDelta(trend.delta, trend.unit);

  return (
    <section className="rwb-cal2-trend-card" data-cal-macro-trend="true" aria-label="宏观近 6 期历史趋势">
      <div className="rwb-cal2-trend-head">
        <span className="rwb-cal2-trend-title" data-tooltip={`${trend.series_name}（近 ${points.length} 期）`}>
          近 {points.length} 期 · {trend.series_name}
        </span>
        <span className="rwb-cal2-trend-stats">
          <span className="rwb-cal2-trend-latest">{formatTrendNumber(trend.latest_value, trend.unit)}</span>
          {deltaInfo ? (
            <span className={`rwb-cal2-trend-delta ${deltaInfo.cls}`} data-tooltip="较前一期变动">
              {deltaInfo.text}
            </span>
          ) : null}
        </span>
      </div>

      <svg
        className="rwb-cal2-trend-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${trend.series_name}近${points.length}期趋势图`}
      >
        <line
          x1={padX}
          y1={height - padBottom}
          x2={width - padX}
          y2={height - padBottom}
          stroke="var(--line)"
          strokeWidth="1"
        />
        <line
          x1={padX}
          y1={padTop}
          x2={width - padX}
          y2={padTop}
          stroke="var(--line)"
          strokeWidth="1"
          strokeDasharray="2 3"
          opacity="0.65"
        />
        {coords.map((c, idx) => {
          const isLatest = idx === coords.length - 1;
          const barH = Math.max(4, height - padBottom - c.y);
          return (
            <rect
              key={`bar-${c.date}`}
              x={(c.x - barWidth / 2).toFixed(1)}
              y={(height - padBottom - barH).toFixed(1)}
              width={barWidth.toFixed(1)}
              height={barH.toFixed(1)}
              rx="2"
              fill={isLatest ? 'var(--accent)' : 'var(--color-well)'}
              opacity={isLatest ? '0.24' : '0.85'}
            >
              <title>{`${c.date}: ${formatTrendNumber(c.value, trend.unit)}`}</title>
            </rect>
          );
        })}
        {coords.length >= 2 ? (
          <polyline
            points={polylinePoints}
            fill="none"
            stroke="var(--text)"
            strokeWidth="1.65"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ) : null}
        {coords.map((c, idx) => {
          const isLatest = idx === coords.length - 1;
          return (
            <circle
              key={`pt-${c.date}`}
              cx={c.x.toFixed(1)}
              cy={c.y.toFixed(1)}
              r={isLatest ? '3' : '2'}
              fill={isLatest ? 'var(--accent)' : 'var(--surface)'}
              stroke={isLatest ? 'var(--accent)' : 'var(--text)'}
              strokeWidth="1.5"
            >
              <title>{`${c.date}: ${formatTrendNumber(c.value, trend.unit)}`}</title>
            </circle>
          );
        })}
      </svg>

      <div className="rwb-cal2-trend-points">
        {points.map((pt, idx) => (
          <div
            key={pt.date}
            className={`rwb-cal2-trend-pt${idx === points.length - 1 ? ' is-latest' : ''}`}
            data-tooltip={`${pt.date}: ${formatTrendNumber(pt.value, trend.unit)}`}
          >
            <span className="rwb-cal2-trend-pt-val">{formatTrendNumber(pt.value)}</span>
            <span className="rwb-cal2-trend-pt-date">{formatShortPeriodDate(pt.date)}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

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
        if (activeTab === 'macro') {
          if (subFilter === '央行与流动性' || subFilter === '宏观数据') {
            if ((item.sub_category || '') !== subFilter) return false;
          } else if (item.region !== subFilter) {
            return false;
          }
        } else if (activeTab === 'holidays') {
          if (subFilter === '南向休市') {
            const isSouthbound =
              item.sub_category === '南向休市' ||
              item.holiday_badge === '南向休' ||
              item.kind_badge === '南向休';
            if (!isSouthbound) return false;
          } else if (item.region !== subFilter) {
            return false;
          }
        } else if (activeTab === 'events') {
          if (subFilter === '逻辑验证') {
            if (!item.is_logic_node && item.sub_category !== '逻辑验证') return false;
          } else if ((item.sub_category || '') !== subFilter) {
            return false;
          }
        } else if ((item.sub_category || '') !== subFilter) {
          return false;
        }
      }
      if (unreleasedOnly && activeTab === 'macro' && Boolean(item.actual)) return false;
      if (highOnly && item.importance !== 'high') return false;
      if (watchlistOnly && !item.is_holding && !item.is_watchlist && !isBookmarked(item)) return false;
      if (kw) {
        const hay = `${item.title} ${item.region_label} ${item.category_label} ${item.sub_category || ''} ${item.kind_badge || ''} ${item.stock_code} ${item.stock_name} ${item.logic_theme_name || ''} ${item.logic_entity_symbol || ''} ${item.sector_tag || ''} ${item.source} ${item.summary}`.toLowerCase();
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
    return [...map.entries()]
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([dateIso, items]) => {
        const sorted = [...items].sort((a, b) => itemPriorityRank(a) - itemPriorityRank(b));
        return [dateIso, sorted] as [string, CalendarFeedItem[]];
      });
  }, [filteredItems]);

  const sortedCountdownItems = useMemo(() => {
    const raw = feed?.upcoming_highlights || [];
    return [...raw].sort((a, b) => {
      const holdDiff = (b.is_holding ? 1 : 0) - (a.is_holding ? 1 : 0);
      if (holdDiff !== 0) return holdDiff;
      return 0;
    });
  }, [feed?.upcoming_highlights]);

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
    const displaySymbol = item.stock_code || item.logic_entity_symbol || '';
    if (displaySymbol) {
      return (
        <div className="rwb-cal2-metric">
          <a
            href={`#/assets?asset=${encodeURIComponent(displaySymbol)}`}
            className="rwb-cal2-ticker-link"
            onClick={(e) => e.stopPropagation()}
            data-tooltip={`进入 ${displaySymbol} F9 深度终端`}
          >
            {displaySymbol}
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

  const selectedSymbol = selectedItem ? selectedItem.stock_code || selectedItem.logic_entity_symbol || '' : '';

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
                  {(feed?.summary.week_holding ?? 0) > 0 ? (
                    <span className="is-hold" data-cal-summary="holding">
                      持仓 {feed?.summary.week_holding}
                    </span>
                  ) : null}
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
                const holdingCnt = d.holding_count ?? 0;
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
                      {holdingCnt > 0 ? <span className="is-hold">持仓 {holdingCnt}</span> : null}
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
              const holdingCnt = d.holding_count ?? 0;
              const hasHoldingTag = (d.highlights || []).some((h) => h.tone === 'holding');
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
                  {holdingCnt > 0 && !hasHoldingTag ? (
                    <span className="rwb-cal2-mtag is-holding">持仓 {holdingCnt}</span>
                  ) : null}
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
                    const holdInDay = dayItems.filter((x) => x.is_holding).length;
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
                                    {dayItems.length} 项
                                    {holdInDay > 0 ? ` · 持仓 ${holdInDay}` : ''}
                                    {highInDay > 0 ? ` · 重磅 ${highInDay}` : ''}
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
                                      {item.sub_category === '央行与流动性' ? (
                                        <div className="rwb-cal2-subline">
                                          <span className="rwb-cal2-tag is-mech">央行与流动性</span>
                                        </div>
                                      ) : null}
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
                              const kindLabel = item.is_logic_node
                                ? '逻辑节点'
                                : item.kind_badge || item.category_label;
                              const showSubTag =
                                Boolean(item.sub_category) &&
                                NOTABLE_SUB_CATEGORIES.has(item.sub_category || '') &&
                                item.sub_category !== kindLabel;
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
                                  <td className="rwb-cal2-kind">{kindLabel}</td>
                                  <td className="rwb-cal2-title-cell">
                                    <div className="rwb-cal2-title" data-tooltip={item.title}>
                                      {item.title}
                                    </div>
                                    <div className="rwb-cal2-subline">
                                      <span>{item.region_label}</span>
                                      {item.is_holding ? (
                                        <span className="rwb-cal2-tag is-hold" data-cal-badge="holding">
                                          持仓
                                        </span>
                                      ) : null}
                                      {item.is_logic_node ? (
                                        <span className="rwb-cal2-tag is-logic" data-cal-badge="logic-node">
                                          逻辑节点
                                        </span>
                                      ) : null}
                                      {item.is_logic_node && item.logic_theme_name ? (
                                        <span
                                          className="rwb-cal2-theme-hint"
                                          data-tooltip={`主线：${item.logic_theme_name}`}
                                        >
                                          {item.logic_theme_name}
                                        </span>
                                      ) : null}
                                      {item.is_watchlist ? (
                                        <span className="rwb-cal2-tag is-wl" data-cal-badge="watchlist">
                                          自选
                                        </span>
                                      ) : null}
                                      {showSubTag ? (
                                        <span className="rwb-cal2-tag is-mech">{item.sub_category}</span>
                                      ) : null}
                                      {item.importance === 'high' && normCat !== 'holidays' && !item.is_holding ? (
                                        <span className="rwb-cal2-tag is-imp">重磅</span>
                                      ) : null}
                                      {item.is_custom ? <span className="rwb-cal2-tag is-wl">自建</span> : null}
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

        {/* Flat Borderless Right Rail: Countdown by default; swaps to Event Detail on click */}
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
              ) : sortedCountdownItems.length ? (
                <div className="rwb-cal2-cd-list">
                  {sortedCountdownItems.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`rwb-cal2-cd-item${item.is_holding ? ' is-holding' : ''}`}
                      onClick={() => jumpToCountdownItem(item)}
                    >
                      <div className="rwb-cal2-cd-info">
                        <div className="rwb-cal2-cd-name" data-tooltip={item.title}>
                          {item.title}
                        </div>
                        <div className="rwb-cal2-cd-meta">
                          {item.is_holding ? (
                            <span className="rwb-cal2-cd-badge is-hold" data-cal-countdown-badge="holding">
                              持仓
                            </span>
                          ) : null}
                          {item.is_logic_node ? (
                            <span className="rwb-cal2-cd-badge is-logic" data-cal-countdown-badge="logic-node">
                              逻辑节点
                            </span>
                          ) : null}
                          {!item.is_holding && item.is_watchlist ? (
                            <span className="rwb-cal2-cd-badge is-wl">自选</span>
                          ) : null}
                          <span>
                            {item.date.slice(5)} · {item.region_label}
                          </span>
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

              {selectedItem.is_holding || selectedItem.is_logic_node || selectedItem.is_watchlist ? (
                <div className="rwb-cal2-detail-badges">
                  {selectedItem.is_holding ? (
                    <span className="rwb-cal2-tag is-hold" data-cal-detail-badge="holding">
                      持仓防踩雷
                    </span>
                  ) : null}
                  {selectedItem.is_logic_node ? (
                    <span className="rwb-cal2-tag is-logic" data-cal-detail-badge="logic-node">
                      逻辑节点
                    </span>
                  ) : null}
                  {selectedItem.is_watchlist ? (
                    <span className="rwb-cal2-tag is-wl">自选</span>
                  ) : null}
                </div>
              ) : null}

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

              {/* Logic OS Verification Node Direct Jump */}
              {selectedItem.is_logic_node ? (
                <div className="rwb-cal2-logic-jump" data-cal-logic-jump="true">
                  <div className="rwb-cal2-logic-jump-meta">
                    <ShellIcon name="layers" />
                    <span
                      className="rwb-cal2-logic-jump-name"
                      data-tooltip={selectedItem.logic_theme_name || 'Logic OS 验证节点'}
                    >
                      {selectedItem.logic_theme_name || 'Logic OS 验证节点'}
                    </span>
                  </div>
                  <div className="rwb-cal2-logic-jump-links">
                    {selectedItem.logic_theme_slug ? (
                      <a
                        className="rwb-cal2-detail-link"
                        href={`#/frameworks/themes?theme=${encodeURIComponent(selectedItem.logic_theme_slug)}`}
                        data-cal-logic-link="theme"
                      >
                        核验主线 ↗
                      </a>
                    ) : (
                      <a
                        className="rwb-cal2-detail-link"
                        href="#/frameworks/entities"
                        data-cal-logic-link="entities"
                      >
                        标的档案 ↗
                      </a>
                    )}
                    {selectedItem.logic_theme_slug && selectedItem.logic_entity_symbol ? (
                      <a
                        className="rwb-cal2-detail-link"
                        href="#/frameworks/entities"
                        data-cal-logic-link="entities"
                      >
                        标的档案 ↗
                      </a>
                    ) : null}
                  </div>
                </div>
              ) : null}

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

              {/* Macro Event 6-Period Historical Trend Mini-Chart (pure SVG, hidden cleanly if unavailable) */}
              {selectedItem.category === 'macro' && macroTrend?.available ? (
                <MacroTrendMiniChart trend={macroTrend} />
              ) : null}

              {selectedItem.summary ? <p className="rwb-cal2-detail-note">{selectedItem.summary}</p> : null}
              <div className="rwb-cal2-detail-source">来源：{selectedItem.source}</div>

              <div className="rwb-cal2-detail-actions">
                <Button
                  variant="primary"
                  size="sm"
                  data-cal-action="fingpt"
                  onClick={() => triggerCalendarFinGPT(selectedItem)}
                >
                  FinGPT 预演
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  data-cal-action="logic-intake"
                  onClick={() => triggerCalendarLogicIntake(selectedItem)}
                >
                  入逻辑库
                </Button>
                {selectedSymbol ? (
                  <a
                    className="rwb-cal2-detail-link"
                    href={`#/assets?asset=${encodeURIComponent(selectedSymbol)}`}
                  >
                    {selectedSymbol} F9 ↗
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

              {/* Related Last-48h News & Direct Jump to Research Insights */}
              <section className="rwb-cal2-related" data-cal-related-news="true" aria-label="相关 48 小时快讯与研报">
                <div className="rwb-cal2-related-head">
                  <h3 className="rwb-cal2-related-title">相关 48h 快讯</h3>
                  <a
                    className="rwb-cal2-detail-link"
                    href={buildCalendarResearchHref(selectedItem)}
                    data-cal-research-link="true"
                  >
                    查相关研报/纪要 ↗
                  </a>
                </div>
                {relatedLoading ? (
                  <div className="rwb-inline-skel-rows" aria-hidden="true">
                    <span className="rwb-skel-bar is-col-lg is-w1" />
                    <span className="rwb-skel-bar is-col-md is-w2" />
                  </div>
                ) : relatedNews.length > 0 ? (
                  <div className="rwb-cal2-related-list">
                    {relatedNews.map((flash) => {
                      const isOpen = expandedNewsId === flash.id;
                      const safeFlashUrl = sanitizeHref(flash.url || undefined);
                      return (
                        <div
                          key={flash.id}
                          className={`rwb-cal2-related-item${isOpen ? ' is-open' : ''}`}
                        >
                          <button
                            type="button"
                            className="rwb-cal2-related-btn"
                            aria-expanded={isOpen}
                            onClick={() => setExpandedNewsId(isOpen ? null : flash.id)}
                          >
                            <span className="rwb-cal2-related-meta">
                              <span className="rwb-cal2-related-time">{formatFlashTimestamp(flash.ts)}</span>
                              {flash.src ? <span>· {flash.src}</span> : null}
                            </span>
                            <span className="rwb-cal2-related-headline" data-tooltip={flash.title}>
                              {flash.title}
                            </span>
                          </button>
                          {isOpen ? (
                            <div className="rwb-cal2-related-body">
                              {flash.text ? <p className="rwb-cal2-related-text">{flash.text}</p> : null}
                              {safeFlashUrl ? (
                                <a
                                  href={safeFlashUrl}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="rwb-cal2-detail-link"
                                >
                                  原文 ↗
                                </a>
                              ) : null}
                            </div>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="rwb-cal2-related-empty">近 48 小时暂无直接关联快讯</p>
                )}
              </section>

              {selectedItem.is_custom ? (
                <div className="rwb-cal2-custom-delete">
                  {confirmDeleteId === selectedItem.id ? (
                    <>
                      <Button
                        variant="danger"
                        size="sm"
                        onClick={() => void handleDeleteCustomEvent(selectedItem)}
                      >
                        删除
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

      {/* 4. One-Click 7-Day Schedule Push Preview & Confirm Modal */}
      <GlassModal
        open={pushModalOpen}
        onClose={handleClosePushModal}
        title="推送未来 7 日日程"
        size="md"
        className="rwb-cal2-push-modal"
        footer={
          <div className="rwb-cal2-push-footer">
            <Button
              variant="ghost"
              size="sm"
              disabled={!pushPreview?.markdown}
              onClick={() => void handleCopyPushMarkdown()}
            >
              <ShellIcon name="copy" />
              <span>复制摘要</span>
            </Button>
            <div className="rwb-cal2-push-footer-right">
              <Button variant="ghost" size="sm" onClick={handleClosePushModal}>
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-cal-push-confirm="true"
                pending={pushSending}
                disabled={pushPreviewLoading || pushChannels.length === 0 || !pushPreview?.markdown}
                onClick={() => void handleConfirmPush()}
              >
                <ShellIcon name="send" />
                <span>推送</span>
              </Button>
            </div>
          </div>
        }
      >
        <div className="rwb-cal2-push-body" data-cal-push-modal="true">
          {pushPreview?.title ? (
            <p className="rwb-cal2-push-subtitle" data-cal-push-subtitle="true">
              {pushPreview.title}
            </p>
          ) : null}
          {pushError ? <StatusBanner tone="danger">{pushError}</StatusBanner> : null}

          {!pushPreviewLoading && pushChannels.length === 0 ? (
            <StatusBanner tone="warning">
              当前暂无已启用的通知渠道，可先在「设置 → 通知与推送」配置飞书、企微、钉钉或 Webhook；下方仍支持预览与复制 7 日摘要。
            </StatusBanner>
          ) : null}

          <div className="rwb-cal2-push-controls">
            {pushChannels.length > 0 ? (
              <div className="rwb-cal2-push-channel-field">
                <label htmlFor="rwb-cal2-push-channel" className="rwb-cal2-push-channel-label">
                  推送渠道
                </label>
                <Select
                  id="rwb-cal2-push-channel"
                  className="rwb-cal2-push-select"
                  value={pushChannelId}
                  onChange={(e) => {
                    const nextId = e.target.value;
                    setPushChannelId(nextId);
                    void loadPushPreview(nextId);
                  }}
                >
                  {pushChannels.map((ch) => (
                    <option key={ch.id} value={ch.id}>
                      {ch.name}（{ch.kind}）
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}
            {pushPreview ? (
              <span className="rwb-cal2-push-count">未来 7 日 · 共 {pushPreview.item_count} 项</span>
            ) : null}
          </div>

          {pushPreviewLoading ? (
            <div className="rwb-inline-skel-rows" role="status" aria-label="正在生成 7 日日程预览">
              <span className="rwb-skel-bar is-col-lg is-w1" />
              <span className="rwb-skel-bar is-col-lg is-w2" />
              <span className="rwb-skel-bar is-col-md is-w3" />
            </div>
          ) : pushPreview?.markdown ? (
            <div className="rwb-cal2-push-preview" data-cal-push-preview="true">
              <SafeMarkdown content={pushPreview.markdown} />
            </div>
          ) : (
            <StateView variant="empty" title="未来 7 日暂无重点推送日程" />
          )}
        </div>
      </GlassModal>
    </section>
  );
}

export function IntelCalendarWorkspace({ props }: { props: IntelWorkspaceProps }) {
  return <CalendarWorkspaceView props={props} />;
}
