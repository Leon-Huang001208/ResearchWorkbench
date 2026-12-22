import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import './styles/news-center.css';

export interface NewsCenterReport {
  src: string;
  ts: number;
  title: string;
  url: string;
}

export interface NewsCenterEvent {
  id: string;
  ts: number;
  first: number;
  title: string;
  titleEn?: string;
  text: string;
  url: string;
  src: string;
  datahubSource?: string;
  cats: string[];
  cat: string;
  score: number;
  important: boolean;
  flag: number;
  notes: string[];
  sources: string[];
  n: number;
  heat: number;
  rising: boolean;
  isNew: boolean;
  reports: NewsCenterReport[];
}

export interface NewsCenterDigestItem {
  id: string;
  title: string;
  ts: number;
  sources: string[];
  url: string;
}

export interface NewsCenterSourceStatus {
  id: string;
  name: string;
  tier: number;
  ok: boolean | null;
  count: number;
  error: string;
  every: number;
  datahubSource?: string;
  datahubDataset?: string;
}

export interface NewsCenterFeed {
  asOf: string;
  total: number;
  raw: number;
  today: number;
  todayImportant: number;
  cats: Array<{ cat: string; n: number }>;
  events: NewsCenterEvent[];
  hot: NewsCenterEvent[];
  trend: Array<{ cat: string; n: number; prev: number }>;
  words: Array<{ w: string; v: number }>;
  digest: Record<string, NewsCenterDigestItem[]>;
  wx?: { blocked: boolean; status: string };
  sources: NewsCenterSourceStatus[];
}

export interface LogicHandoffInput {
  title: string;
  text: string;
  source_label?: string;
  evidence_tier?: 'L0' | 'L1' | 'L2';
  doc_date?: string;
  target_symbol?: string;
}

const FINGPT_PREFILL_KEY = 'rwb.fingpt.prefill.v1';

const CATEGORY_GROUPS: ReadonlyArray<[string, ReadonlyArray<string>]> = [
  ['宏观政策', ['央行与利率', '宏观·数据', '政策·监管', '地产', '地缘政治']],
  ['市场', ['A股', '港股', '美股', '欧日及全球', '债券·信用', '汇率', '大宗商品', '加密', '基金·ETF', '资金流向']],
  ['公司', ['公司·财报', '公司·公告', 'IPO·融资', '策略·观点']],
  ['行业', ['科技·AI', '半导体', '新能源', '医药', '消费', '金融业', '周期·资源', '军工·航天']],
  ['来源', ['海外', '公众号']],
];

function formatHM(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '--:--';
  return new Date(ts).toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Shanghai',
  });
}

function formatDateTime(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '--';
  return new Date(ts).toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Shanghai',
  });
}

function formatMD(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '--';
  return new Date(ts).toLocaleDateString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    timeZone: 'Asia/Shanghai',
  });
}

function dayKey(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '';
  return new Date(ts).toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' });
}

function buildFinGPTNewsPrompt(ev: NewsCenterEvent): string {
  const meta = [
    ev.sources.length ? `来源：${ev.sources.join('、')}` : ev.src ? `来源：${ev.src}` : '',
    ev.ts ? `时间：${formatDateTime(ev.ts)}` : '',
    ev.cats.length ? `分类：${ev.cats.slice(0, 3).join(' / ')}` : '',
  ]
    .filter(Boolean)
    .join(' | ');
  const parts = [
    `请基于最新市场与基本面证据，对以下实时资讯做买方投研解读（核心增量事实、影响传导链、受益与承压方向、证伪点与后续跟踪指标）：`,
    `标题：${ev.title}`,
  ];
  if (ev.text && ev.text !== ev.title) {
    parts.push(`正文摘要：${ev.text}`);
  }
  if (meta) parts.push(meta);
  const url = sanitizeHref(ev.url);
  if (url) parts.push(`原文链接：${url}`);
  return parts.join('\n');
}

export function handoffNewsToFinGPT(ev: NewsCenterEvent): void {
  if (typeof window === 'undefined') return;
  const prompt = buildFinGPTNewsPrompt(ev);
  try {
    window.sessionStorage.setItem(
      FINGPT_PREFILL_KEY,
      JSON.stringify({
        title: ev.title,
        prompt,
        source: 'news-center',
      }),
    );
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
  notifyToast(`已带入 FinGPT：「${ev.title.slice(0, 22) || '实时资讯'}」（未自动发送）`, {
    tone: 'info',
  });
  if (window.location.hash === '#/fingpt?view=ask') {
    window.dispatchEvent(new CustomEvent('rwb:fingpt-prefill'));
  } else {
    window.location.hash = '#/fingpt?view=ask';
  }
}

function EventBadges({ event }: { event: NewsCenterEvent }) {
  return (
    <>
      {event.important ? <span className="rwb-nc-tag is-important">重点</span> : null}
      {event.isNew ? <span className="rwb-nc-tag is-new">新</span> : null}
      {event.rising ? <span className="rwb-nc-tag is-rising">上升</span> : null}
      {event.sources.length > 1 ? (
        <span className="rwb-nc-tag is-src-count">{event.sources.length} 源</span>
      ) : null}
    </>
  );
}

function NewsActionTriplet({
  event,
  onOpenReader,
  onSendLogic,
}: {
  event: NewsCenterEvent;
  onOpenReader: (ev: NewsCenterEvent) => void;
  onSendLogic: (payload: LogicHandoffInput) => void;
}) {
  return (
    <>
      <button
        type="button"
        className="rwb-nc-action-btn"
        data-nc-action="fulltext"
        onClick={() => onOpenReader(event)}
      >
        <ShellIcon name="document" />
        <span>全文</span>
      </button>
      <button
        type="button"
        className="rwb-nc-action-btn"
        data-nc-action="logic"
        data-logic-intake-handoff={event.id}
        onClick={() =>
          onSendLogic({
            title: event.title,
            text:
              [
                event.text && event.text !== event.title ? event.text : '',
                event.sources.length ? `多源出处：${event.sources.join(' · ')}` : '',
                event.url ? `原文：${event.url}` : '',
              ]
                .filter(Boolean)
                .join('\n\n') || event.title,
            source_label: event.sources.join(' · ') || event.src || '实时资讯',
            evidence_tier: 'L2',
            doc_date: dayKey(event.ts),
          })
        }
      >
        <ShellIcon name="layers" />
        <span>送入逻辑拆解</span>
      </button>
      <button
        type="button"
        className="rwb-nc-action-btn is-primary-text"
        data-nc-action="fingpt"
        onClick={() => handoffNewsToFinGPT(event)}
      >
        <ShellIcon name="spark" />
        <span>AI 解读</span>
      </button>
    </>
  );
}

function TimelineItem({
  event,
  onSelectCategory,
  onOpenReader,
  onSendLogic,
}: {
  event: NewsCenterEvent;
  onSelectCategory: (cat: string) => void;
  onOpenReader: (ev: NewsCenterEvent) => void;
  onSendLogic: (payload: LogicHandoffInput) => void;
}) {
  const [expanded, setExpanded] = useState(false);

  return (
    <article className="rwb-nc-item" data-nc-event-id={event.id}>
      <div className={`rwb-nc-item-time${event.important ? ' is-important' : ''}`}>
        {formatHM(event.ts)}
      </div>
      <div className="rwb-nc-item-main">
        <button
          type="button"
          className={`rwb-nc-item-title${event.important ? ' is-important' : ''}`}
          data-tooltip={event.titleEn || undefined}
          onClick={() => onOpenReader(event)}
        >
          {event.title}
        </button>

        {event.text && event.text !== event.title ? (
          <p
            className={`rwb-nc-item-text${expanded ? '' : ' is-clamped'}`}
            onClick={() => setExpanded((v) => !v)}
          >
            {event.text}
          </p>
        ) : null}

        <div className="rwb-nc-item-footer">
          <div className="rwb-nc-item-meta">
            <EventBadges event={event} />
            {event.cats.slice(0, 3).map((cat) => (
              <button
                key={cat}
                type="button"
                className="rwb-nc-cat-btn"
                onClick={() => onSelectCategory(cat)}
              >
                {cat}
              </button>
            ))}
            <span>{event.sources.join(' · ')}</span>
            {event.notes.length > 0 ? (
              <span className="rwb-nc-item-notes">{event.notes.slice(0, 2).join(' / ')}</span>
            ) : null}
            {event.reports.length > 0 ? (
              <button
                type="button"
                className="rwb-nc-action-btn"
                onClick={() => setExpanded((v) => !v)}
              >
                {expanded ? '收起报道' : `另有 ${event.reports.length} 条报道`}
              </button>
            ) : null}
          </div>

          <div className="rwb-nc-item-actions">
            <NewsActionTriplet
              event={event}
              onOpenReader={onOpenReader}
              onSendLogic={onSendLogic}
            />
          </div>
        </div>

        {expanded && event.reports.length > 0 ? (
          <div className="rwb-nc-more-reports">
            {event.reports.map((rep, idx) => {
              const safe = sanitizeHref(rep.url);
              return safe ? (
                <a
                  key={`${event.id}-rep-${idx}`}
                  href={safe}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="rwb-nc-more-report-link"
                >
                  <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                  <span className="rwb-nc-more-report-src">{rep.src}</span>
                  <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
                    {rep.title}
                  </span>
                </a>
              ) : (
                <div key={`${event.id}-rep-${idx}`} className="rwb-nc-more-report-link">
                  <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                  <span className="rwb-nc-more-report-src">{rep.src}</span>
                  <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
                    {rep.title}
                  </span>
                </div>
              );
            })}
          </div>
        ) : null}
      </div>
    </article>
  );
}

export function AlphaDeskNewsCenter({
  onSendLogic,
  initialQuery = '',
}: {
  onSendLogic: (payload: LogicHandoffInput) => void;
  initialQuery?: string;
}) {
  const [feed, setFeed] = useState<NewsCenterFeed | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [category, setCategory] = useState('全部');
  const [onlyImportant, setOnlyImportant] = useState(false);
  const [query, setQuery] = useState(initialQuery);
  const [visibleLimit, setVisibleLimit] = useState(120);
  const [readerEvent, setReaderEvent] = useState<NewsCenterEvent | null>(null);
  const [copied, setCopied] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  const loadFeed = useCallback(async (forceRefresh = false, silent = false) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    if (forceRefresh) {
      setRefreshing(true);
    } else if (!silent) {
      setLoading(true);
    }
    try {
      const resp = await fetch(
        `/api/research/discovery/news-center?refresh=${forceRefresh ? 'true' : 'false'}`,
        {
          credentials: 'same-origin',
          signal: controller.signal,
        },
      );
      if (!resp.ok) {
        let msg = `HTTP ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson?.detail?.message) msg = String(errJson.detail.message);
          else if (typeof errJson?.detail === 'string') msg = errJson.detail;
        } catch {
          // keep HTTP status message
        }
        throw new Error(msg);
      }
      const data = (await resp.json()) as NewsCenterFeed;
      if (controller.signal.aborted) return;
      setFeed(data);
      setError('');
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return;
      setError((err as Error)?.message || '资讯中心加载失败，请稍后重试');
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadFeed(false, false);
    const timer = window.setInterval(() => {
      void loadFeed(false, true);
    }, 60_000);
    return () => {
      window.clearInterval(timer);
      abortRef.current?.abort();
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, [loadFeed]);

  const catCounts = useMemo(() => {
    const map: Record<string, number> = {};
    for (const row of feed?.cats || []) map[row.cat] = row.n;
    return map;
  }, [feed]);

  const eventsById = useMemo(() => {
    const map = new Map<string, NewsCenterEvent>();
    for (const ev of feed?.events || []) map.set(ev.id, ev);
    for (const ev of feed?.hot || []) if (!map.has(ev.id)) map.set(ev.id, ev);
    return map;
  }, [feed]);

  const filteredEvents = useMemo(() => {
    const kw = query.trim().toLowerCase();
    return (feed?.events || []).filter((ev) => {
      if (category === '重点') {
        if (!ev.important) return false;
      } else if (category !== '全部' && !ev.cats.includes(category)) {
        return false;
      }
      if (onlyImportant && !ev.important) return false;
      if (kw) {
        const hay = `${ev.title} ${ev.titleEn || ''} ${ev.text} ${ev.sources.join(' ')}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [feed, category, onlyImportant, query]);

  const groupedByDay = useMemo(() => {
    const groups: Array<[string, NewsCenterEvent[]]> = [];
    for (const ev of filteredEvents.slice(0, visibleLimit)) {
      const key = dayKey(ev.ts);
      const last = groups[groups.length - 1];
      if (last && last[0] === key) {
        last[1].push(ev);
      } else {
        groups.push([key, [ev]]);
      }
    }
    return groups;
  }, [filteredEvents, visibleLimit]);

  const handleResetFilters = () => {
    setCategory('全部');
    setOnlyImportant(false);
    setQuery('');
    setVisibleLimit(120);
  };

  const handleSelectCategory = (nextCat: string) => {
    setCategory(nextCat);
    setVisibleLimit(120);
  };

  const handleOpenDigestItem = (item: NewsCenterDigestItem) => {
    const found = eventsById.get(item.id);
    if (found) {
      setReaderEvent(found);
      return;
    }
    setReaderEvent({
      id: item.id,
      ts: item.ts,
      first: item.ts,
      title: item.title,
      text: '',
      url: item.url,
      src: item.sources[0] || '',
      cats: [],
      cat: '今日要闻',
      score: 10,
      important: true,
      flag: 2,
      notes: [],
      sources: item.sources,
      n: item.sources.length,
      heat: item.sources.length,
      rising: false,
      isNew: false,
      reports: [],
    });
  };

  const handleCopyReader = () => {
    if (!readerEvent || typeof navigator === 'undefined' || !navigator.clipboard) return;
    const parts = [readerEvent.title];
    if (readerEvent.text && readerEvent.text !== readerEvent.title) parts.push(readerEvent.text);
    const meta = [readerEvent.sources.join(' · '), formatDateTime(readerEvent.ts)]
      .filter(Boolean)
      .join(' · ');
    if (meta) parts.push(meta);
    const url = sanitizeHref(readerEvent.url);
    if (url) parts.push(url);
    void navigator.clipboard.writeText(parts.join('\n\n')).then(() => {
      setCopied(true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopied(false), 1400);
    });
  };

  if (loading && !feed) {
    return (
      <div className="rwb-nc" data-news-center="true">
        <StateView variant="loading" layout="feed" title="正在聚合 25 路 DataHub 外部媒体源…" />
      </div>
    );
  }

  if (error && !feed) {
    return (
      <div className="rwb-nc" data-news-center="true">
        <StateView
          variant="error"
          title="资讯中心暂不可用"
          action={
            <Button variant="primary" onClick={() => void loadFeed(true, false)}>
              重试
            </Button>
          }
        >
          <p>{error}</p>
        </StateView>
      </div>
    );
  }

  if (!feed) return null;

  const okSources = feed.sources.filter((s) => s.ok === true).length;
  const impCount = feed.events.filter((e) => e.important).length;
  const maxTrend = Math.max(...feed.trend.map((t) => t.n), 1);
  const todayStr = dayKey(Date.now());
  const readerUrl = readerEvent ? sanitizeHref(readerEvent.url) : undefined;
  const readerIdx = readerEvent
    ? filteredEvents.findIndex((e) => e.id === readerEvent.id)
    : -1;
  const prevReaderEvent = readerIdx > 0 ? filteredEvents[readerIdx - 1] : null;
  const nextReaderEvent =
    readerIdx >= 0 && readerIdx + 1 < filteredEvents.length
      ? filteredEvents[readerIdx + 1]
      : null;

  return (
    <div className="rwb-nc" data-news-center="true">
      {error ? (
        <StatusBanner tone="warning">
          后台刷新失败（{error}），当前展示最近一次有效聚合快照。
        </StatusBanner>
      ) : null}

      {/* Top KPI & Controls Strip */}
      <header className="rwb-nc-header">
        <div className="rwb-nc-kpis">
          <div className="rwb-nc-kpi">
            <span className="rwb-nc-kpi-label">今日事件</span>
            <span className="rwb-nc-kpi-value">{feed.today}</span>
          </div>
          <div className="rwb-nc-kpi">
            <span className="rwb-nc-kpi-label">今日重点</span>
            <span className="rwb-nc-kpi-value is-important">{feed.todayImportant}</span>
          </div>
          <div className="rwb-nc-kpi">
            <span className="rwb-nc-kpi-label">48H 事件 / 原始条目</span>
            <span className="rwb-nc-kpi-value">
              {feed.total}
              <span className="rwb-nc-kpi-sub">/ {feed.raw}</span>
            </span>
          </div>
          <div className="rwb-nc-kpi">
            <span className="rwb-nc-kpi-label">信源在线</span>
            <span className="rwb-nc-kpi-value">
              {okSources}
              <span className="rwb-nc-kpi-sub">/ {feed.sources.length}</span>
            </span>
          </div>
        </div>

        <div className="rwb-nc-controls">
          <div className="rwb-nc-search">
            <input
              id="news-center-query"
              type="search"
              className="rwb-nc-search-input"
              aria-label="搜索资讯标题或正文"
              placeholder="搜索标题 / 正文 / 信源"
              value={query}
              onChange={(e) => {
                setQuery(e.currentTarget.value);
                setVisibleLimit(120);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && query) {
                  e.preventDefault();
                  e.stopPropagation();
                  setQuery('');
                }
              }}
            />
            {query ? (
              <button
                type="button"
                className="rwb-nc-search-clear"
                aria-label="清空搜索"
                onClick={() => setQuery('')}
              >
                <ShellIcon name="close" />
              </button>
            ) : null}
          </div>

          <div className={`rwb-nc-only-imp${onlyImportant ? ' is-active' : ''}`}>
            <span>只看重点</span>
            <ToggleSwitch
              label=""
              aria-label="只看重点"
              checked={onlyImportant}
              onChange={(e) => setOnlyImportant(e.currentTarget.checked)}
            />
          </div>

          <span className="rwb-nc-clock" data-discovery-freshness="">
            更新 {formatHM(Date.parse(feed.asOf))} · 60s 刷新
          </span>

          <RefreshButton
            iconOnly
            size="md"
            loading={refreshing}
            aria-label={refreshing ? '正在刷新实时资讯' : '刷新实时资讯'}
            onClick={() => void loadFeed(true, true)}
          />
        </div>
      </header>

      {/* Top 10 Hot Events Grid */}
      {feed.hot.length > 0 ? (
        <section className="rwb-nc-section" aria-label="当前热点榜">
          <div className="rwb-nc-section-head">
            <h2 className="rwb-nc-section-title">
              当前热点 · 按独立信源数计热度（48H，24H 半衰）
            </h2>
            <span className="rwb-nc-section-meta">Top {Math.min(10, feed.hot.length)}</span>
          </div>
          <div className="rwb-nc-hot-grid">
            {feed.hot.slice(0, 10).map((ev, idx) => (
              <article key={ev.id} className="rwb-nc-hot-card" data-nc-hot-rank={idx + 1}>
                <div className="rwb-nc-hot-meta">
                  <span className={`rwb-nc-rank${idx < 3 ? ' is-top3' : ''}`}>{idx + 1}</span>
                  <span className="rwb-nc-heat">热度 {ev.heat.toFixed(1)}</span>
                  <EventBadges event={ev} />
                </div>

                <button
                  type="button"
                  className={`rwb-nc-hot-title${ev.important ? ' is-important' : ''}`}
                  data-tooltip={ev.title}
                  onClick={() => setReaderEvent(ev)}
                >
                  {ev.title}
                </button>

                <p
                  className="rwb-nc-hot-sources"
                  data-tooltip={`${ev.cat} · ${ev.sources.join(' · ')}`}
                >
                  {ev.cat} · {ev.sources.join(' · ')}
                </p>

                <div className="rwb-nc-hot-actions">
                  <NewsActionTriplet
                    event={ev}
                    onOpenReader={setReaderEvent}
                    onSendLogic={onSendLogic}
                  />
                </div>
              </article>
            ))}
          </div>
        </section>
      ) : null}

      {/* 3-Column Body */}
      <div className="rwb-nc-body">
        {/* Left: Category Navigation */}
        <nav className="rwb-nc-catnav" aria-label="资讯分类">
          <button
            type="button"
            aria-pressed={category === '全部'}
            className={`rwb-nc-cat-item${category === '全部' ? ' is-active' : ''}`}
            onClick={() => handleSelectCategory('全部')}
          >
            <span>全部</span>
            <span className="rwb-nc-cat-cnt">{feed.events.length}</span>
          </button>
          <button
            type="button"
            aria-pressed={category === '重点'}
            className={`rwb-nc-cat-item${category === '重点' ? ' is-active' : ' is-important'}`}
            onClick={() => handleSelectCategory('重点')}
          >
            <span>重点</span>
            <span className="rwb-nc-cat-cnt">{impCount}</span>
          </button>

          {CATEGORY_GROUPS.map(([groupName, cats]) => (
            <React.Fragment key={groupName}>
              <div className="rwb-nc-cat-group">{groupName}</div>
              {cats.map((c) => (
                <button
                  key={c}
                  type="button"
                  aria-pressed={category === c}
                  className={`rwb-nc-cat-item${category === c ? ' is-active' : ''}`}
                  onClick={() => handleSelectCategory(c)}
                >
                  <span>{c}</span>
                  <span className="rwb-nc-cat-cnt">{catCounts[c] || 0}</span>
                </button>
              ))}
            </React.Fragment>
          ))}
        </nav>

        {/* Center: Multi-Source Clustered Timeline */}
        <section className="rwb-nc-stream" aria-label="资讯时间流">
          <div className="rwb-nc-section-head">
            <h2 className="rwb-nc-section-title">
              {category === '全部' ? '全部资讯' : category} · 时间流
            </h2>
            <span className="rwb-nc-section-meta">
              {filteredEvents.length} 个事件（多源同一事件已合并）
            </span>
          </div>

          {groupedByDay.length > 0 ? (
            <>
              {groupedByDay.map(([day, list]) => (
                <div key={day}>
                  <div className="rwb-nc-day-divider">
                    {day === todayStr ? '今天' : formatMD(Date.parse(`${day}T12:00:00+08:00`))} ·{' '}
                    {day}
                  </div>
                  {list.map((ev) => (
                    <TimelineItem
                      key={ev.id}
                      event={ev}
                      onSelectCategory={handleSelectCategory}
                      onOpenReader={setReaderEvent}
                      onSendLogic={onSendLogic}
                    />
                  ))}
                </div>
              ))}

              {filteredEvents.length > visibleLimit ? (
                <button
                  type="button"
                  className="rwb-nc-load-more"
                  onClick={() => setVisibleLimit((n) => n + 120)}
                >
                  加载更多（剩 {filteredEvents.length - visibleLimit} 条）
                </button>
              ) : null}
            </>
          ) : (
            <StateView
              variant="empty"
              title="当前筛选下暂无资讯"
              action={
                <Button
                  variant="secondary"
                  data-discovery-filter-reset=""
                  onClick={handleResetFilters}
                >
                  重置筛选
                </Button>
              }
            >
              <p>可切换分类、关闭「只看重点」或清空搜索词。</p>
            </StateView>
          )}
        </section>

        {/* Right: Daily Digest, Hot Words, 6h Trend, Source Health */}
        <aside className="rwb-nc-aside" aria-label="今日要闻与信源监控">
          <section className="rwb-nc-side-block">
            <div className="rwb-nc-side-head">
              <h3 className="rwb-nc-side-title">今日要闻 · 规则编排</h3>
              <span className="rwb-nc-section-meta">一件事一条</span>
            </div>
            <div className="rwb-nc-digest-list">
              {Object.keys(feed.digest).length > 0 ? (
                Object.entries(feed.digest).map(([catName, items]) => (
                  <div key={catName} className="rwb-nc-digest-group">
                    <button
                      type="button"
                      className="rwb-nc-digest-cat"
                      onClick={() => handleSelectCategory(catName)}
                    >
                      {catName}
                    </button>
                    {items.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className="rwb-nc-digest-item"
                        onClick={() => handleOpenDigestItem(item)}
                      >
                        <span className="rwb-nc-digest-time">{formatHM(item.ts)}</span>
                        {item.title}
                      </button>
                    ))}
                  </div>
                ))
              ) : (
                <p className="rwb-nc-rule-note">今日暂无重点要闻。</p>
              )}
            </div>
          </section>

          {feed.words.length > 0 ? (
            <section className="rwb-nc-side-block">
              <div className="rwb-nc-side-head">
                <h3 className="rwb-nc-side-title">24H 热词</h3>
                <span className="rwb-nc-section-meta">按报道信源数加权</span>
              </div>
              <div className="rwb-nc-words">
                {feed.words.map((item, idx) => (
                  <button
                    key={item.w}
                    type="button"
                    className={`rwb-nc-word-chip${idx < 5 ? ' is-top' : ''}`}
                    onClick={() => {
                      setQuery(item.w);
                      setCategory('全部');
                      setVisibleLimit(120);
                    }}
                  >
                    <span>{item.w}</span>
                    <span className="rwb-nc-word-cnt">{item.v}</span>
                  </button>
                ))}
              </div>
            </section>
          ) : null}

          {feed.trend.length > 0 ? (
            <section className="rwb-nc-side-block">
              <div className="rwb-nc-side-head">
                <h3 className="rwb-nc-side-title">分类热度</h3>
                <span className="rwb-nc-section-meta">近 6H vs 前 6H</span>
              </div>
              <div className="rwb-nc-trend-list">
                {feed.trend.map((row) => {
                  const delta = row.n - row.prev;
                  const deltaTone = delta > 0 ? ' is-up' : delta < 0 ? ' is-down' : '';
                  return (
                    <button
                      key={row.cat}
                      type="button"
                      className="rwb-nc-trend-row"
                      onClick={() => handleSelectCategory(row.cat)}
                    >
                      <span className="rwb-nc-trend-name" data-tooltip={row.cat}>
                        {row.cat}
                      </span>
                      <span className="rwb-nc-trend-bar-track" aria-hidden="true">
                        <span
                          className="rwb-nc-trend-bar-fill"
                          style={{ width: `${Math.max(4, Math.round((row.n / maxTrend) * 100))}%` }}
                        />
                      </span>
                      <span className="rwb-nc-trend-num">{row.n}</span>
                      <span className={`rwb-nc-trend-delta${deltaTone}`}>
                        {delta > 0 ? `▲${delta}` : delta < 0 ? `▼${Math.abs(delta)}` : '—'}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : null}

          <section className="rwb-nc-side-block">
            <div className="rwb-nc-side-head">
              <h3 className="rwb-nc-side-title">信源状态</h3>
              <span className="rwb-nc-section-meta">
                DataHub 已注册 {feed.sources.length} 路
              </span>
            </div>
            <div className="rwb-nc-sources-list">
              {feed.sources.map((src) => {
                const statusClass =
                  src.ok === true ? ' is-ok' : src.ok === false ? ' is-err' : '';
                const statusLabel =
                  src.ok === true ? `${src.count} 条` : src.error || '等待';
                return (
                  <div
                    key={src.id}
                    className="rwb-nc-source-row"
                    data-tooltip={
                      src.datahubSource
                        ? `DataHub: ${src.datahubSource}/${src.datahubDataset || ''}`
                        : src.name
                    }
                  >
                    <span className="rwb-nc-source-name">{src.name}</span>
                    <span className={`rwb-nc-source-status${statusClass}`}>{statusLabel}</span>
                  </div>
                );
              })}
            </div>
            <p className="rwb-nc-rule-note">
              重点规则：信源标红（见闻加红、财联社 A 级、金十重要）或命中核心政策/数据词并叠加多源与榜单得分 ≥ 8。全部信源均已登记至 DataHub 外部媒体源。
            </p>
          </section>
        </aside>
      </div>

      {/* In-App Fulltext Reader Drawer */}
      <GlassModal
        open={Boolean(readerEvent)}
        onClose={() => {
          setReaderEvent(null);
          setCopied(false);
        }}
        drawer
        size="lg"
        title={readerEvent?.title || '资讯全文'}
        footer={
          readerEvent ? (
            <div className="rwb-nc-reader-actions">
              <div>
                {prevReaderEvent ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setReaderEvent(prevReaderEvent)}
                  >
                    <ShellIcon name="chevronLeft" />
                    上一条
                  </Button>
                ) : null}
                {nextReaderEvent ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setReaderEvent(nextReaderEvent)}
                  >
                    下一条
                    <ShellIcon name="chevronRight" />
                  </Button>
                ) : null}
              </div>
              <div className="rwb-nc-reader-actions-right">
                <Button variant="ghost" size="sm" onClick={handleCopyReader}>
                  <ShellIcon name={copied ? 'check' : 'copy'} />
                  {copied ? '已复制' : '复制'}
                </Button>
                {readerUrl ? (
                  <a
                    href={readerUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="rwb-nc-action-btn"
                  >
                    <span>原文链接</span>
                    <ShellIcon name="externalLink" />
                  </a>
                ) : null}
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    const target = readerEvent;
                    setReaderEvent(null);
                    onSendLogic({
                      title: target.title,
                      text:
                        [
                          target.text && target.text !== target.title ? target.text : '',
                          target.sources.length ? `多源出处：${target.sources.join(' · ')}` : '',
                          target.url ? `原文：${target.url}` : '',
                        ]
                          .filter(Boolean)
                          .join('\n\n') || target.title,
                      source_label: target.sources.join(' · ') || target.src || '实时资讯',
                      evidence_tier: 'L2',
                      doc_date: dayKey(target.ts),
                    });
                  }}
                >
                  <ShellIcon name="layers" />
                  送入逻辑拆解
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    const target = readerEvent;
                    setReaderEvent(null);
                    handoffNewsToFinGPT(target);
                  }}
                >
                  <ShellIcon name="spark" />
                  AI 解读
                </Button>
              </div>
            </div>
          ) : null
        }
      >
        {readerEvent ? (
          <div className="rwb-nc-reader">
            <div className="rwb-nc-reader-meta">
              <EventBadges event={readerEvent} />
              <span>{formatDateTime(readerEvent.ts)}</span>
              <span>{readerEvent.sources.join(' · ') || readerEvent.src}</span>
              {readerEvent.notes.length > 0 ? (
                <span className="rwb-nc-item-notes">{readerEvent.notes.join(' / ')}</span>
              ) : null}
            </div>

            {readerEvent.titleEn ? (
              <p className="rwb-nc-rule-note">{readerEvent.titleEn}</p>
            ) : null}

            <p className="rwb-nc-reader-body">
              {readerEvent.text && readerEvent.text !== readerEvent.title
                ? readerEvent.text
                : readerEvent.title}
            </p>

            {readerEvent.reports.length > 0 ? (
              <div className="rwb-nc-reader-reports">
                <h4 className="rwb-nc-reader-subhead">
                  多源合并报道（另有 {readerEvent.reports.length} 条）
                </h4>
                {readerEvent.reports.map((rep, idx) => {
                  const safe = sanitizeHref(rep.url);
                  return safe ? (
                    <a
                      key={`drawer-rep-${idx}`}
                      href={safe}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rwb-nc-more-report-link"
                    >
                      <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                      <span className="rwb-nc-more-report-src">{rep.src}</span>
                      <span className="rwb-nc-more-report-title">{rep.title}</span>
                    </a>
                  ) : (
                    <div key={`drawer-rep-${idx}`} className="rwb-nc-more-report-link">
                      <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                      <span className="rwb-nc-more-report-src">{rep.src}</span>
                      <span className="rwb-nc-more-report-title">{rep.title}</span>
                    </div>
                  );
                })}
              </div>
            ) : null}
          </div>
        ) : null}
      </GlassModal>
    </div>
  );
}
