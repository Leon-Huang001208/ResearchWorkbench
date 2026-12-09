import React, { useEffect, useRef, useState } from 'react';
import { Badge, Button, GlassCard, GlassSurface, RefreshButton, StateView, StatusBanner, type Tone } from './components';
import { ShellIcon } from './icons';
import type {
  MarketChartPanel,
  MarketIndexCard,
  MarketTableColumn,
  MarketTableRow,
  MarketWorkspaceProps,
  WorkspaceNoticeTone,
} from './workspace-types';

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

const SAFE_URL_RE = /^(?:https?:\/\/|mailto:|\/(?!\/)|#)/i;

function sanitizeHref(raw: string | undefined): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (SAFE_URL_RE.test(trimmed)) return trimmed;
  return null;
}

type EChartsInstanceLike = {
  setOption: (opt: unknown, notMerge?: boolean) => void;
  getOption?: () => Record<string, unknown>;
  resize: () => void;
  dispose: () => void;
  isDisposed?: () => boolean;
};

type EChartsLike = {
  init: (el: HTMLElement) => EChartsInstanceLike;
};

function getECharts(): EChartsLike | undefined {
  return (globalThis as { echarts?: EChartsLike }).echarts;
}

function readMarketChartTheme() {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const isDark = root?.dataset?.theme === 'dark';
  const intl = root?.dataset?.marketColor === 'intl';
  const fallback = {
    text: isDark ? '#f4f4f5' : '#111114',
    muted: isDark ? '#8f8f9b' : '#6c6c78',
    line: isDark ? '#232329' : '#e6e6eb',
    surface: isDark ? '#141418' : '#ffffff',
    up: intl ? '#00c896' : '#ff4d4f',
    down: intl ? '#ff4d4f' : '#00c896',
  };
  try {
    const styles = root && typeof window !== 'undefined' ? window.getComputedStyle(root) : null;
    if (!styles) return fallback;
    return {
      text: styles.getPropertyValue('--text').trim() || fallback.text,
      muted: styles.getPropertyValue('--muted').trim() || fallback.muted,
      line: styles.getPropertyValue('--line').trim() || fallback.line,
      surface: styles.getPropertyValue('--surface').trim() || fallback.surface,
      up: fallback.up,
      down: fallback.down,
    };
  } catch {
    return fallback;
  }
}

function applyEChartsThemePatch(chart: EChartsInstanceLike) {
  if (chart.isDisposed?.()) return;
  const theme = readMarketChartTheme();
  const current = chart.getOption?.() || {};
  const patch: Record<string, unknown> = {
    backgroundColor: 'transparent',
    textStyle: { color: theme.text },
    tooltip: {
      backgroundColor: theme.surface,
      borderColor: theme.line,
      textStyle: { color: theme.text },
    },
  };
  if (Array.isArray(current.xAxis) && current.xAxis.length) {
    patch.xAxis = current.xAxis.map(() => ({
      axisLine: { lineStyle: { color: theme.line } },
      axisLabel: { color: theme.muted },
      splitLine: { lineStyle: { color: theme.line } },
    }));
  }
  if (Array.isArray(current.yAxis) && current.yAxis.length) {
    patch.yAxis = current.yAxis.map(() => ({
      axisLine: { lineStyle: { color: theme.line } },
      axisLabel: { color: theme.muted },
      splitLine: { lineStyle: { color: theme.line } },
    }));
  }
  if (Array.isArray(current.legend) && current.legend.length) {
    patch.legend = current.legend.map(() => ({
      textStyle: { color: theme.muted },
    }));
  }
  if (Array.isArray(current.series) && current.series.length) {
    let hasCandle = false;
    const seriesPatch = current.series.map((s) => {
      if ((s as { type?: string })?.type === 'candlestick') {
        hasCandle = true;
        return {
          itemStyle: {
            color: theme.up,
            color0: theme.down,
            borderColor: theme.up,
            borderColor0: theme.down,
          },
        };
      }
      return {};
    });
    if (hasCandle) patch.series = seriesPatch;
  }
  chart.setOption(patch, false);
}

function observeChartTheme(onThemeChange: () => void): (() => void) | null {
  if (typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.documentElement) {
    return null;
  }
  const mo = new MutationObserver(onThemeChange);
  mo.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
  });
  return () => mo.disconnect();
}

function buildIndexOption(card: MarketIndexCard): Record<string, unknown> {
  const theme = readMarketChartTheme();
  if (card.echartsOption) return card.echartsOption;
  if (card.mode === 'candle' && card.candles?.length) {
    return {
      animation: false,
      backgroundColor: 'transparent',
      textStyle: { color: theme.text },
      grid: { left: 28, right: 12, top: 12, bottom: 20 },
      xAxis: {
        type: 'category',
        data: card.candles.map((c) => c.date),
        axisLine: { lineStyle: { color: theme.line } },
        axisLabel: { color: theme.muted },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: { color: theme.muted },
        splitLine: { lineStyle: { color: theme.line } },
      },
      series: [
        {
          type: 'candlestick',
          data: card.candles.map((c) => [c.open, c.close, c.low, c.high]),
          itemStyle: {
            color: theme.up,
            color0: theme.down,
            borderColor: theme.up,
            borderColor0: theme.down,
          },
        },
      ],
    };
  }
  const pts = card.points || [];
  const labels = card.labels || pts.map((_, idx) => `${idx + 1}`);
  return {
    animation: false,
    backgroundColor: 'transparent',
    textStyle: { color: theme.text },
    grid: { left: 24, right: 10, top: 10, bottom: 18 },
    xAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: theme.line } },
      axisLabel: { color: theme.muted },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: theme.muted },
      splitLine: { lineStyle: { color: theme.line } },
    },
    series: [
      {
        type: 'line',
        smooth: true,
        showSymbol: false,
        data: pts,
      },
    ],
  };
}

function SparklineFallback({ points, tone }: { points: number[]; tone: 'up' | 'down' | 'flat' }) {
  if (!points.length) {
    return <div className="md-chart-empty">暂无行情曲线</div>;
  }
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const coords = points
    .map((val, idx) => {
      const x = points.length === 1 ? 50 : (idx / (points.length - 1)) * 100;
      const y = 36 - ((val - min) / span) * 30;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg className={`md-sparkline tone-${tone}`} viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
      <polyline fill="none" stroke="currentColor" strokeWidth="2" points={coords} />
    </svg>
  );
}

function MarketIndexChart({ card, tall = false }: { card: MarketIndexCard; tall?: boolean }) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [hasECharts, setHasECharts] = useState(false);

  useEffect(() => {
    const node = hostRef.current;
    const echarts = getECharts();
    const hasData = Boolean(card.echartsOption || card.points?.length || card.candles?.length);
    if (!node || !echarts?.init || !hasData) {
      setHasECharts(false);
      return;
    }

    const chart = echarts.init(node);
    chart.setOption(buildIndexOption(card), true);
    applyEChartsThemePatch(chart);
    node.setAttribute('data-chart-ready', 'true');
    setHasECharts(true);

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        chart.resize();
      });
      observer.observe(node);
    }
    const stopThemeObserver = observeChartTheme(() => applyEChartsThemePatch(chart));

    return () => {
      stopThemeObserver?.();
      observer?.disconnect();
      chart.dispose();
      node.removeAttribute('data-chart-ready');
      setHasECharts(false);
    };
  }, [card]);

  return (
    <div className={`md-chart-box${tall ? ' is-tall' : ''}`}>
      <div
        ref={hostRef}
        className="md-chart-canvas"
        data-md-chart={card.code}
        data-chart-ready={hasECharts ? 'true' : undefined}
      />
      {!hasECharts ? <SparklineFallback points={card.points || []} tone={card.tone} /> : null}
    </div>
  );
}

function MarketPanelChart({ panel }: { panel: MarketChartPanel }) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const node = hostRef.current;
    const echarts = getECharts();
    const option =
      panel.option ||
      (panel.series?.length
        ? {
            animation: false,
            tooltip: { trigger: 'axis' },
            xAxis: { type: 'category', data: panel.labels || [] },
            yAxis: { type: 'value', scale: true },
            series: panel.series.map((s) => ({ name: s.name, type: 'line', data: s.values })),
          }
        : null);

    if (!node || !echarts?.init || !option) {
      setReady(false);
      return;
    }

    const chart = echarts.init(node);
    chart.setOption(option, true);
    applyEChartsThemePatch(chart);
    node.setAttribute('data-chart-ready', 'true');
    setReady(true);

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        chart.resize();
      });
      observer.observe(node);
    }
    const stopThemeObserver = observeChartTheme(() => applyEChartsThemePatch(chart));

    return () => {
      stopThemeObserver?.();
      observer?.disconnect();
      chart.dispose();
      node.removeAttribute('data-chart-ready');
      setReady(false);
    };
  }, [panel]);

  const firstValues = panel.series?.[0]?.values || [];

  return (
    <GlassCard title={panel.title} subtitle={panel.subtitle} className="market-chart-panel" data-panel-id={panel.id}>
      <div
        ref={hostRef}
        className="market-panel-canvas"
        data-market-chart={panel.id}
        data-chart-ready={ready ? 'true' : undefined}
      />
      {!ready ? (
        firstValues.length ? (
          <SparklineFallback points={firstValues} tone="flat" />
        ) : (
          <div className="rwb-muted">{panel.emptyText || '暂无图表数据'}</div>
        )
      ) : null}
    </GlassCard>
  );
}

function DataTable({
  columns,
  rows,
  sortKey,
  sortDir,
  onSort,
  emptyText = '暂无数据',
  ariaLabel,
}: {
  columns: MarketTableColumn[];
  rows: MarketTableRow[];
  sortKey?: string;
  sortDir?: 'asc' | 'desc';
  onSort?: (key: string) => void;
  emptyText?: string;
  ariaLabel?: string;
}) {
  const visibleColumns = columns.filter((col) => !col.hidden);
  if (!rows.length) {
    return (
      <StateView variant="empty" title="暂无记录">
        <p>{emptyText}</p>
      </StateView>
    );
  }
  return (
    <div
      className="market-table-scroll"
      tabIndex={0}
      role="region"
      aria-label={ariaLabel || '市场数据表格'}
    >
      <table className="market-table">
        <thead>
          <tr>
            {visibleColumns.map((col) => (
              <th
                key={col.key}
                scope="col"
                className={col.align === 'right' ? 'is-num' : undefined}
                aria-sort={sortKey === col.key ? (sortDir === 'asc' ? 'ascending' : 'descending') : undefined}
              >
                {col.sortable ? (
                  <button
                    type="button"
                    className="market-sort-btn"
                    data-market-sort={col.key}
                    data-market-action="sort"
                    data-sort={col.key}
                    onClick={onSort ? () => onSort(col.key) : undefined}
                  >
                    <span>{col.label}</span>
                    {sortKey === col.key ? <span>{sortDir === 'asc' ? '↑' : '↓'}</span> : null}
                  </button>
                ) : (
                  col.label
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} data-row-id={row.id} data-symbol={row.symbol}>
              {visibleColumns.map((col, idx) => {
                const value = row.cells[col.key] ?? '—';
                const tone = row.toneMap?.[col.key];
                const toneClass = tone && tone !== 'flat' ? ` tone-${tone}` : '';
                const safeRowHref = idx === 0 ? sanitizeHref(row.href) : null;
                return (
                  <td key={col.key} className={`${col.align === 'right' ? 'is-num' : ''}${toneClass}`}>
                    {safeRowHref ? (
                      <a
                        className="market-row-link"
                        href={safeRowHref}
                        target={/^https?:/i.test(safeRowHref) ? '_blank' : undefined}
                        rel={/^https?:/i.test(safeRowHref) ? 'noopener noreferrer' : undefined}
                      >
                        {value}
                      </a>
                    ) : (
                      value
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function MarketWorkspace(props: MarketWorkspaceProps) {
  const {
    marketView,
    title,
    subtitle,
    notices = [],
    loading = false,
    error = null,
    emptyText = '暂无市场数据',
    updatedAt,
    replayDate,
    replayMode = false,
    selectedEvent = null,
    tabs = [],
    indices = [],
    detailIndex = null,
    timelineDays = [],
    dayEvents = [],
    calendarMonthLabel,
    overviewMetrics = [],
    overviewChart = null,
    styleMatrix = [],
    gainers = [],
    losers = [],
    heatmapMode = 'industry',
    heatmapPeriod = 'today',
    heatmapTiles = [],
    sectorFlowRows = [],
    sectorFlowColumns = [],
    marketFlowHistory = [],
    marketFlowColumns = [],
    quotesQuery = '',
    quotesMarket = 'all',
    quotesBoard = 'all',
    quotesSortKey,
    quotesSortDir,
    quotesColumns = [],
    quotesRows = [],
    quotesPage = 1,
    quotesTotalPages = 1,
    quotesTotalCount = 0,
    calendarMode = 'week',
    calendarCategory = 'economic',
    calendarMarket = 'all',
    calendarSubtype = 'ipo_listed',
    calendarCategoryOptions = [
      { value: 'economic', label: '经济数据' },
      { value: 'ipo', label: '新股发行' },
      { value: 'notify', label: '交易提醒' },
      { value: 'report', label: '财报发行' },
      { value: 'inst', label: '机构交易' },
    ],
    calendarMarketOptions = [
      { value: 'all', label: '全部市场' },
      { value: 'ab', label: 'A股' },
      { value: 'hk', label: '港股' },
      { value: 'us', label: '美股' },
    ],
    calendarSubtypeOptions = [],
    calendarRows = [],
    calendarColumns = [],
    calendarMonthCells = [],
    dailyStatus = null,
    onRefresh,
    onMdAction,
    onQuoteSearch,
    onQuoteFilter,
    onQuoteSort,
    onQuotePage,
    onQuoteExport,
    onSectorAction,
    onCalendarAction,
    onDailyAction,
  } = props;

  const isDashboard = marketView === 'dashboard' || marketView === 'workbench';
  const pageClass = isDashboard ? 'market-page md-page' : 'market-page';
  const [searchDraft, setSearchDraft] = useState(quotesQuery);
  useEffect(() => {
    setSearchDraft(quotesQuery);
  }, [quotesQuery]);

  const emitMd = (action: string, payload?: Record<string, string>) => {
    onMdAction?.(action, payload);
  };

  return (
    <section
      className={pageClass}
      data-rwb-react-market="true"
      data-market-view={marketView}
    >
      <div className="rwb-sticky-page-head">
        <header className="market-page-head">
          <div className="market-page-title">
            <h1>{title}</h1>
            {subtitle ? <p className="rwb-muted">{subtitle}</p> : null}
          </div>
          <div className="market-page-actions">
            {updatedAt ? <Badge>{updatedAt}</Badge> : null}
            {isDashboard ? (
              <RefreshButton
                size="sm"
                label="刷新"
                loading={Boolean(props.loading)}
                data-md-action="refresh"
                data-market-refresh=""
                onClick={() => {
                  onRefresh?.();
                  emitMd('refresh');
                }}
              />
            ) : (
              <RefreshButton
                size="sm"
                label="刷新"
                loading={Boolean(props.loading)}
                data-market-action="refresh"
                data-market-refresh=""
                onClick={onRefresh ? () => onRefresh() : undefined}
              />
            )}
          </div>
        </header>

        {tabs.length > 0 ? (
          <nav className={isDashboard ? 'md-tabs market-tabs' : 'market-tabs'} aria-label="市场子视图">
            {tabs.map((tab) => (
              <a
                key={tab.id}
                href={tab.href}
                className={`market-tab${tab.active || tab.id === marketView ? ' is-active' : ''}`}
                aria-current={tab.active || tab.id === marketView ? 'page' : undefined}
              >
                {tab.label}
              </a>
            ))}
          </nav>
        ) : null}
      </div>

      {replayMode && replayDate ? (
        <StatusBanner tone="info" className="md-replay-banner">
          <div className="md-replay-row">
            <span>历史回放模式：{replayDate}</span>
            <Button
              type="button"
              variant="ghost"
              data-md-action="exit-replay"
              onClick={onMdAction ? () => emitMd('exit-replay') : undefined}
            >
              退出回放
            </Button>
          </div>
        </StatusBanner>
      ) : null}

      {notices.map((n, idx) => (
        <StatusBanner key={n.id || `mkt-notice-${idx}`} tone={toTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}

      {error ? (
        <StateView
          variant="error"
          title="市场数据加载失败"
          action={
            onRefresh ? (
              <Button type="button" variant="primary" onClick={onRefresh}>
                重试
              </Button>
            ) : undefined
          }
        >
          <p>{error}</p>
        </StateView>
      ) : null}

      {loading && !error ? (
        <StateView variant="loading" layout="cards" title="正在加载市场数据">
          <p>正在聚合行情、板块与日历时间线。</p>
        </StateView>
      ) : null}

      {!loading && !error && marketView === 'dashboard' ? (
        <div className="md-dashboard-stack">
          {detailIndex ? (
            <GlassCard
              title={`${detailIndex.name} (${detailIndex.code})`}
              className="md-detail-card"
              elevated
              actions={
                <Button
                  type="button"
                  variant="ghost"
                  data-md-action="back"
                  onClick={onMdAction ? () => emitMd('back') : undefined}
                >
                  <ShellIcon name="chevronLeft" />
                  <span>返回三市总览</span>
                </Button>
              }
            >
              <div className={`md-card-price tone-${detailIndex.tone}`}>
                <strong>{detailIndex.value}</strong>
                <span>{detailIndex.changePct}</span>
              </div>
              <MarketIndexChart card={detailIndex} tall />
            </GlassCard>
          ) : indices.length > 0 ? (
            <div className="md-cards">
              {indices.map((card) => (
                <GlassSurface key={card.code} className="rwb-card md-card" data-md-index={card.code}>
                  <div className="md-card-head">
                    <div>
                      <span className="md-card-market">{card.market}</span>
                      <h3>{card.name}</h3>
                    </div>
                    <Badge tone={card.tone === 'up' ? 'success' : card.tone === 'down' ? 'danger' : 'neutral'}>
                      {card.changePct}
                    </Badge>
                  </div>
                  <div className="md-card-value-row">
                    <strong className={`md-card-value tone-${card.tone}`}>{card.value}</strong>
                    {card.changeVal ? <span className="rwb-muted">{card.changeVal}</span> : null}
                  </div>
                  <MarketIndexChart card={card} />
                  <div className="md-card-actions">
                    <Button
                      type="button"
                      variant="ghost"
                      data-md-action="mode"
                      data-md-code={card.code}
                      data-market={card.market}
                      data-mode={card.scoreMode === 'formal' ? 'research' : 'formal'}
                      onClick={
                        onMdAction
                          ? () =>
                              emitMd('mode', {
                                code: card.code,
                                market: card.market,
                                mode: card.scoreMode === 'formal' ? 'research' : 'formal',
                              })
                          : undefined
                      }
                    >
                      {card.scoreMode === 'formal' ? '切换研究分' : '切换正式分'}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      data-md-action="detail"
                      data-md-code={card.code}
                      data-index={card.code}
                      onClick={onMdAction ? () => emitMd('detail', { code: card.code }) : undefined}
                    >
                      详情
                    </Button>
                  </div>
                </GlassSurface>
              ))}
            </div>
          ) : (
            <StateView variant="empty" title="暂无指数看板数据">
              <p>{emptyText}</p>
            </StateView>
          )}

          <GlassCard
            title="市场事件时间线"
            subtitle={calendarMonthLabel}
            className="md-timeline-panel"
            actions={
              <div className="md-timeline-controls">
                <Button
                  type="button"
                  variant="ghost"
                  data-md-action="previous-month"
                  onClick={onMdAction ? () => emitMd('previous-month') : undefined}
                >
                  上月
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  data-md-action="today"
                  onClick={onMdAction ? () => emitMd('today') : undefined}
                >
                  今日
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  data-md-action="next-month"
                  onClick={onMdAction ? () => emitMd('next-month') : undefined}
                >
                  下月
                </Button>
                <form
                  className="md-jump-date-form"
                  data-md-select-date=""
                  onSubmit={(e) => {
                    if (onMdAction) {
                      e.preventDefault();
                      const input = e.currentTarget.elements.namedItem('date') as HTMLInputElement | null;
                      emitMd('jump-date', { date: input?.value || '' });
                    }
                  }}
                >
                  <input
                    type="date"
                    name="date"
                    className="rwb-input md-jump-date"
                    aria-label="跳转日期"
                    data-md-date-draft="date"
                    defaultValue={replayDate || ''}
                    onChange={
                      onMdAction
                        ? (e) => emitMd('jump-date', { date: e.currentTarget.value })
                        : undefined
                    }
                  />
                  <button
                    type="submit"
                    className="rwb-btn rwb-btn-ghost"
                    data-md-focus="select-date"
                  >
                    跳转
                  </button>
                </form>
              </div>
            }
          >
            {timelineDays.length > 0 ? (
              <div className="md-time-scroll">
                <div className="md-chart-points">
                  {timelineDays.map((day) => (
                    <button
                      key={day.date}
                      type="button"
                      className={`md-day-chip${day.active ? ' is-active' : ''}`}
                      data-md-action="day"
                      data-date={day.date}
                      data-md-date={day.date}
                      onClick={onMdAction ? () => emitMd('day', { date: day.date }) : undefined}
                    >
                      <span>{day.label}</span>
                      <Badge tone={day.highlight ? 'info' : 'neutral'}>{day.count}</Badge>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {dayEvents.length > 0 ? (
              <div className="md-day-events">
                {dayEvents.map((ev) => (
                  <button
                    key={ev.id}
                    type="button"
                    className="md-event-row"
                    data-md-action="event"
                    data-id={ev.id}
                    data-md-event-id={ev.id}
                    onClick={onMdAction ? () => emitMd('event', { id: ev.id }) : undefined}
                  >
                    <div className="md-event-main">
                      <strong>{ev.title}</strong>
                      {ev.summary ? <span className="rwb-muted">{ev.summary}</span> : null}
                    </div>
                    <div className="md-event-meta">
                      {ev.market ? <Badge>{ev.market}</Badge> : null}
                      {ev.category ? <Badge tone="info">{ev.category}</Badge> : null}
                      <span className="rwb-muted">{ev.date}</span>
                    </div>
                  </button>
                ))}
                <div className="md-event-footer">
                  <Button
                    type="button"
                    variant="ghost"
                    data-md-action="more-day"
                    onClick={onMdAction ? () => emitMd('more-day') : undefined}
                  >
                    展开当日全部事件
                  </Button>
                </div>
              </div>
            ) : (
              <div className="rwb-muted">当前日期暂无记录市场事件</div>
            )}
          </GlassCard>

          {selectedEvent ? (
            <aside className="md-drawer" aria-label="事件详情抽屉">
              <GlassCard
                title={selectedEvent.title}
                elevated
                actions={
                  <Button
                    type="button"
                    variant="ghost"
                    data-md-action="close"
                    onClick={onMdAction ? () => emitMd('close') : undefined}
                  >
                    <ShellIcon name="close" />
                    <span>关闭</span>
                  </Button>
                }
              >
                <div className="md-drawer-meta">
                  <span>{selectedEvent.date}</span>
                  {selectedEvent.market ? <Badge>{selectedEvent.market}</Badge> : null}
                  {selectedEvent.impact ? <Badge tone="info">{selectedEvent.impact}</Badge> : null}
                </div>
                {selectedEvent.summary ? <p>{selectedEvent.summary}</p> : null}
                <div className="md-drawer-actions">
                  <Button
                    type="button"
                    variant="primary"
                    data-md-action="view-day"
                    data-md-date={selectedEvent.date}
                    onClick={onMdAction ? () => emitMd('view-day', { date: selectedEvent.date }) : undefined}
                  >
                    回放当日市场
                  </Button>
                </div>
              </GlassCard>
            </aside>
          ) : null}
        </div>
      ) : null}

      {!loading && !error && marketView === 'overview' ? (
        <div className="market-overview-stack">
          {overviewMetrics.length > 0 ? (
            <div className="market-metrics-grid">
              {overviewMetrics.map((m) => (
                <GlassSurface key={m.label} className="rwb-card market-metric-card">
                  <span className="rwb-muted">{m.label}</span>
                  <strong className={m.tone && m.tone !== 'default' ? `tone-${m.tone}` : undefined}>{m.value}</strong>
                  {m.change ? <span className="market-metric-change">{m.change}</span> : null}
                </GlassSurface>
              ))}
            </div>
          ) : null}

          {overviewChart ? <MarketPanelChart panel={overviewChart} /> : null}

          {styleMatrix.length > 0 ? (
            <GlassCard title="市场风格矩阵" className="market-style-card">
              <div className="market-style-grid">
                {styleMatrix.map((item) => (
                  <div key={item.label} className="market-style-cell">
                    <span>{item.label}</span>
                    <strong className={item.tone && item.tone !== 'flat' ? `tone-${item.tone}` : undefined}>
                      {item.value}
                    </strong>
                    {item.score ? <span className="rwb-muted">{item.score}</span> : null}
                  </div>
                ))}
              </div>
            </GlassCard>
          ) : null}

          {heatmapTiles.length > 0 ? (
            <GlassCard title="领涨与热点板块">
              <div className="market-heatmap-grid">
                {heatmapTiles.map((tile) => {
                  const safeTileHref = sanitizeHref(tile.href) || '#/market?view=sectors';
                  return (
                    <a
                      key={tile.id}
                      href={safeTileHref}
                      target={/^https?:/i.test(safeTileHref) ? '_blank' : undefined}
                      rel={/^https?:/i.test(safeTileHref) ? 'noopener noreferrer' : undefined}
                      className={`market-heatmap-tile tone-${tile.tone}`}
                    >
                      <strong>{tile.name}</strong>
                      <span>{tile.changePct}</span>
                    </a>
                  );
                })}
              </div>
            </GlassCard>
          ) : null}

          {(gainers.length > 0 || losers.length > 0) && quotesColumns.length > 0 ? (
            <div className="market-movers-grid">
              <GlassCard title="涨幅前列">
                <DataTable columns={quotesColumns} rows={gainers} ariaLabel="涨幅前列" />
              </GlassCard>
              <GlassCard title="跌幅前列">
                <DataTable columns={quotesColumns} rows={losers} ariaLabel="跌幅前列" />
              </GlassCard>
            </div>
          ) : null}
        </div>
      ) : null}

      {!loading && !error && marketView === 'quotes' ? (
        <div className="market-quotes-stack">
          <GlassSurface className="rwb-card market-filter-bar">
            <div className="market-filter-controls">
              <form
                className="market-search-form"
                data-market-search=""
                onSubmit={(e) => {
                  if (onQuoteSearch) {
                    e.preventDefault();
                    onQuoteSearch(searchDraft);
                  }
                }}
              >
                <input
                  type="search"
                  name="search"
                  className="rwb-input"
                  data-market-search-draft=""
                  placeholder="搜索代码或名称"
                  value={searchDraft}
                  onChange={(e) => {
                    const val = e.currentTarget.value;
                    setSearchDraft(val);
                    onQuoteSearch?.(val);
                  }}
                />
                <Button type="submit" variant="ghost">
                  搜索
                </Button>
              </form>
              <select
                className="rwb-select"
                data-market-filter="exchange"
                value={quotesMarket}
                onChange={(e) => onQuoteFilter?.('exchange', e.currentTarget.value)}
              >
                <option value="all">全部市场</option>
                <option value="SH">上海</option>
                <option value="SZ">深圳</option>
                <option value="BJ">北京</option>
              </select>
              <select
                className="rwb-select"
                data-market-filter="board"
                value={quotesBoard}
                onChange={(e) => onQuoteFilter?.('board', e.currentTarget.value)}
              >
                <option value="all">全部板块</option>
                <option value="main">主板</option>
                <option value="star">科创板</option>
                <option value="chinext">创业板</option>
                <option value="beijing">北交所</option>
              </select>
              <Button
                type="button"
                variant="ghost"
                data-market-action="export"
                onClick={onQuoteExport ? () => onQuoteExport() : undefined}
              >
                <ShellIcon name="download" />
                <span>导出</span>
              </Button>
            </div>
            <span className="rwb-muted">共 {quotesTotalCount} 条记录</span>
          </GlassSurface>

          <GlassCard title="实时行情表">
            <DataTable
              columns={quotesColumns}
              rows={quotesRows}
              sortKey={quotesSortKey}
              sortDir={quotesSortDir}
              onSort={onQuoteSort}
              emptyText="未匹配到符合筛选条件的行情记录"
              ariaLabel="实时行情表"
            />
            {quotesTotalPages > 1 ? (
              <div className="market-pagination">
                <Button
                  type="button"
                  variant="ghost"
                  data-market-action="prev"
                  disabled={quotesPage <= 1}
                  onClick={onQuotePage ? () => onQuotePage(quotesPage - 1) : undefined}
                >
                  上一页
                </Button>
                <span>
                  第 {quotesPage} / {quotesTotalPages} 页
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  data-market-action="next"
                  disabled={quotesPage >= quotesTotalPages}
                  onClick={onQuotePage ? () => onQuotePage(quotesPage + 1) : undefined}
                >
                  下一页
                </Button>
              </div>
            ) : null}
          </GlassCard>
        </div>
      ) : null}

      {!loading && !error && marketView === 'sectors' ? (
        <div className="market-sectors-stack">
          <GlassSurface className="rwb-card market-filter-bar">
            <div className="market-filter-controls">
              <Button
                type="button"
                variant={heatmapMode === 'industry' ? 'primary' : 'ghost'}
                data-market-action="kind"
                data-kind="industry"
                data-market-sector-mode="industry"
                onClick={onSectorAction ? () => onSectorAction('mode', 'industry') : undefined}
              >
                行业板块
              </Button>
              <Button
                type="button"
                variant={heatmapMode === 'concept' ? 'primary' : 'ghost'}
                data-market-action="kind"
                data-kind="concept"
                data-market-sector-mode="concept"
                onClick={onSectorAction ? () => onSectorAction('mode', 'concept') : undefined}
              >
                概念板块
              </Button>
              <select
                className="rwb-select"
                data-market-period=""
                data-market-sector-period=""
                value={heatmapPeriod}
                onChange={(e) => onSectorAction?.('period', e.currentTarget.value)}
              >
                <option value="today">今日</option>
                <option value="5d">近 5 日</option>
                <option value="10d">近 10 日</option>
              </select>
            </div>
          </GlassSurface>

          {heatmapTiles.length > 0 ? (
            <div className="market-heatmap-grid">
              {heatmapTiles.map((tile) => (
                <div key={tile.id} className={`market-heatmap-tile tone-${tile.tone}`}>
                  <strong>{tile.name}</strong>
                  <span>{tile.changePct}</span>
                  {tile.valueLabel ? <small>{tile.valueLabel}</small> : null}
                </div>
              ))}
            </div>
          ) : null}

          {sectorFlowColumns.length > 0 ? (
            <GlassCard title="板块资金流向">
              <DataTable columns={sectorFlowColumns} rows={sectorFlowRows} ariaLabel="板块资金流向" />
            </GlassCard>
          ) : null}

          {marketFlowColumns.length > 0 ? (
            <GlassCard title="30 日市场资金流历史">
              <DataTable columns={marketFlowColumns} rows={marketFlowHistory} ariaLabel="30 日市场资金流历史" />
            </GlassCard>
          ) : null}
        </div>
      ) : null}

      {!loading && !error && marketView === 'calendar' ? (
        <div className="market-calendar-stack">
          <GlassSurface className="rwb-card market-filter-bar">
            <div className="market-filter-controls">
              <Button
                type="button"
                variant={calendarMode === 'week' ? 'primary' : 'ghost'}
                data-financial-calendar-action="mode"
                data-value="week"
                onClick={onCalendarAction ? () => onCalendarAction('mode', 'week') : undefined}
              >
                周视图
              </Button>
              <Button
                type="button"
                variant={calendarMode === 'month' ? 'primary' : 'ghost'}
                data-financial-calendar-action="mode"
                data-value="month"
                onClick={onCalendarAction ? () => onCalendarAction('mode', 'month') : undefined}
              >
                月视图
              </Button>
              <div className="market-filter-pills" role="group" aria-label="日历分类">
                {calendarCategoryOptions.map((opt) => (
                  <Button
                    key={opt.value}
                    type="button"
                    variant={calendarCategory === opt.value ? 'primary' : 'ghost'}
                    data-financial-calendar-action="category"
                    data-value={opt.value}
                    onClick={onCalendarAction ? () => onCalendarAction('category', opt.value) : undefined}
                  >
                    {opt.label}
                  </Button>
                ))}
              </div>
              <select
                className="rwb-select"
                data-financial-calendar-market=""
                aria-label="日历市场"
                value={calendarMarket}
                onChange={(e) => onCalendarAction?.('market', e.currentTarget.value)}
              >
                {calendarMarketOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              {calendarSubtypeOptions.length > 0 ? (
                <div className="market-filter-pills" role="group" aria-label="子类型">
                  {calendarSubtypeOptions.map((opt) => (
                    <Button
                      key={opt.value}
                      type="button"
                      variant={calendarSubtype === opt.value ? 'primary' : 'ghost'}
                      data-financial-calendar-action="subtype"
                      data-value={opt.value}
                      onClick={onCalendarAction ? () => onCalendarAction('subtype', opt.value) : undefined}
                    >
                      {opt.label}
                    </Button>
                  ))}
                </div>
              ) : null}
            </div>
          </GlassSurface>

          {calendarMode === 'month' && calendarMonthCells.length > 0 ? (
            <div className="market-month-grid">
              {calendarMonthCells.map((cell) => (
                <div
                  key={cell.date}
                  className={`market-month-cell${cell.inMonth ? '' : ' is-outside'}${cell.active ? ' is-active' : ''}`}
                >
                  <span className="market-month-day">{cell.day}</span>
                  <div className="market-month-events">
                    {cell.events.slice(0, 3).map((ev) => (
                      <div key={ev.id} className="market-month-pill">
                        {ev.title}
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <GlassCard title="财经日历列表">
              <DataTable
                columns={calendarColumns}
                rows={calendarRows}
                emptyText="当前筛选条件下暂无财经日历事件"
                ariaLabel="财经日历列表"
              />
            </GlassCard>
          )}
        </div>
      ) : null}

      {!loading && !error && marketView === 'workbench' ? (
        <div className="market-workbench-stack">
          {dailyStatus?.groups?.length ? (
            <GlassCard
              title="首批真实资料"
              subtitle={dailyStatus?.summary || '预检先核对来源与缺口；确认后才导入。'}
              elevated
              actions={dailyStatus?.state ? <Badge tone="info">{dailyStatus.state}</Badge> : undefined}
            >
              <div className="market-daily-groups">
                {dailyStatus.groups.map((group) => (
                  <section key={group.id} className="md-initial-group" aria-label={group.title}>
                    <h3>{group.title}</h3>
                    <p className="rwb-muted">{group.detail}</p>
                    <div className="market-daily-actions">
                      <Button
                        type="button"
                        variant="ghost"
                        data-market-daily-action="preview"
                        data-market-daily-group={group.id}
                        disabled={!group.canPreview}
                        onClick={onDailyAction ? () => onDailyAction('preview') : undefined}
                      >
                        预检{group.title}
                      </Button>
                      <Button
                        type="button"
                        variant="primary"
                        data-market-daily-action="execute"
                        data-market-daily-group={group.id}
                        disabled={!group.canExecute}
                        onClick={onDailyAction ? () => onDailyAction('execute') : undefined}
                      >
                        {group.executeLabel || '执行一次性导入'}
                      </Button>
                    </div>
                    <p role="status">{group.message}</p>
                    {group.rangeText ? <p className="rwb-muted">{group.rangeText}</p> : null}
                    {group.items?.length ? (
                      <ul className="market-daily-items">
                        {group.items.map((item, idx) => (
                          <li key={`${group.id}-item-${idx}`}>
                            <strong>{item.label}</strong>
                            {item.asOf ? ` · ${item.asOf}` : ''}
                            {item.detail ? ` ${item.detail}` : ''}
                            {item.attemptText ? <small> · {item.attemptText}</small> : null}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </section>
                ))}
              </div>
            </GlassCard>
          ) : (
            <GlassCard
              title="每日开盘/盘后工作流"
              subtitle={dailyStatus?.summary || '一键预览或触发每日市场数据与研究更新流程。'}
              elevated
              actions={dailyStatus?.state ? <Badge tone="info">{dailyStatus.state}</Badge> : undefined}
            >
              <div className="market-daily-actions">
                <Button
                  type="button"
                  variant="ghost"
                  data-market-daily-action="preview"
                  data-market-daily-group="events"
                  onClick={onDailyAction ? () => onDailyAction('preview') : undefined}
                >
                  预检事件与交易日历
                </Button>
                <Button
                  type="button"
                  variant="primary"
                  data-market-daily-action="execute"
                  data-market-daily-group="events"
                  onClick={onDailyAction ? () => onDailyAction('run') : undefined}
                >
                  执行一次性导入
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  data-market-daily-action="preview"
                  data-market-daily-group="scores"
                  onClick={onDailyAction ? () => onDailyAction('preview') : undefined}
                >
                  预检六维研究证据
                </Button>
                <Button
                  type="button"
                  variant="primary"
                  data-market-daily-action="execute"
                  data-market-daily-group="scores"
                  onClick={onDailyAction ? () => onDailyAction('run') : undefined}
                >
                  导入六维证据
                </Button>
              </div>
              {dailyStatus?.steps?.length ? (
                <div className="market-daily-steps">
                  {dailyStatus.steps.map((step) => (
                    <div key={step.name} className="market-daily-step">
                      <strong>{step.name}</strong>
                      <Badge tone={step.status === 'done' ? 'success' : 'info'}>{step.status}</Badge>
                      {step.detail ? <span className="rwb-muted">{step.detail}</span> : null}
                    </div>
                  ))}
                </div>
              ) : null}
            </GlassCard>
          )}
        </div>
      ) : null}
    </section>
  );
}
