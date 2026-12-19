import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
  TightSelect,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import {
  ASSET_TYPE_BADGES,
  FIN_PERIOD_FILTERS,
  buildF9FinancialsChartOption,
  buildF9MarginChartOption,
  buildF9ViewModel,
  buildStatementFreshnessNotice,
  computeSevenDimensionResonance,
  filterFinancialRows,
  fmtAmount,
  fmtReportAmount,
  fmtDate,
  fmtPct,
  fmtPitNum,
  fmtPitPct,
  fmtShares,
  fmtSigned,
  normalizeHoldingStockHref,
  pickHoldingField,
  readF9ChartPalette,
  safeExternalHref,
  tabsForAssetType,
  toNum,
  type F9DataHubSnapshot,
  type F9FeedTab,
  type F9FinPeriodId,
  type F9Mode,
  type F9PitInsights,
  type F9ResonanceSummary,
  type F9TabId,
  type F9ViewModel,
  type F9WatchlistEntry,
} from './asset-f9-model';
import './styles/asset-f9.css';

export interface AssetF9ViewProps {
  symbol: string;
  assetType?: string;
  snapshot?: F9DataHubSnapshot | null;
  watchlists?: F9WatchlistEntry[];
  mode?: F9Mode;
  activeTab?: F9TabId;
  resonanceOpen?: boolean;
  onModeChange?: (mode: F9Mode) => void;
  onTabChange?: (tab: F9TabId) => void;
  onResonanceOpenChange?: (open: boolean) => void;
  onToggleWatchlist?: (payload: {
    watchlistId: string;
    asset: string;
    name: string;
    remove: boolean;
  }) => Promise<boolean | void> | boolean | void;
  onCreateWatchlist?: (payload: {
    groupName: string;
    asset: string;
    name: string;
  }) => Promise<boolean | void> | boolean | void;
  onRefresh?: () => Promise<void> | void;
  onLoadTopic?: (topic: string, options?: { refresh?: boolean }) => Promise<unknown> | void;
  onLoadMore?: (topic: string) => Promise<unknown> | void;
  onCloseRestore?: () => void;
}

interface EChartsInstanceLike {
  setOption: (option: Record<string, unknown>, notMerge?: boolean) => void;
  resize?: () => void;
  dispose?: () => void;
}

interface EChartsLibLike {
  init?: (
    dom: HTMLElement,
    theme?: string | null,
    opts?: { devicePixelRatio?: number },
  ) => EChartsInstanceLike;
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!target || typeof target !== 'object') return false;
  const el = target as { tagName?: string; isContentEditable?: boolean };
  const tag = String(el.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(el.isContentEditable);
}

function modalBlocksKey(doc: Document | undefined): boolean {
  if (!doc) return false;
  const selector = 'dialog[open], [aria-modal="true"]';
  const nodes =
    typeof doc.querySelectorAll === 'function'
      ? Array.from(doc.querySelectorAll(selector))
      : (() => {
          const one = doc.querySelector?.(selector);
          return one ? [one] : [];
        })();
  for (const modal of nodes) {
    const htmlEl = modal as HTMLElement & {
      open?: boolean;
      hidden?: boolean;
      checkVisibility?: (opts?: { visibilityProperty?: boolean }) => boolean;
    };
    if (htmlEl.tagName === 'DIALOG' && !htmlEl.hasAttribute?.('open') && !htmlEl.open) {
      continue;
    }
    if (htmlEl.hidden || htmlEl.hasAttribute?.('hidden') || htmlEl.closest?.('[hidden]')) {
      continue;
    }
    const visible =
      typeof htmlEl.checkVisibility === 'function'
        ? htmlEl.checkVisibility({ visibilityProperty: true })
        : typeof htmlEl.getClientRects === 'function'
          ? htmlEl.getClientRects().length > 0
          : true;
    if (visible) return true;
  }
  return false;
}

function dispatchFinGPT(prompt: string, statusMessage: string): void {
  try {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    const EventCtor = typeof CustomEvent === 'function' ? CustomEvent : null;
    if (EventCtor) {
      window.dispatchEvent(
        new EventCtor('rwb:harness-open', {
          detail: { groupId: 'strategy', prompt, statusMessage },
        }),
      );
    }
  } catch {
    // Non-browser or synthetic test environment without CustomEvent
  }
}

function pitToneToBadgeTone(tone?: string): Tone {
  if (tone === 'success') return 'success';
  if (tone === 'danger') return 'danger';
  if (tone === 'warning') return 'warning';
  return 'neutral';
}

interface F9TableColumn {
  key: string;
  label: string;
  align?: 'left' | 'right';
}

interface F9TableCell {
  text: string;
  href?: string;
  tone?: 'up' | 'down' | '';
  tooltip?: string;
  className?: string;
}

function F9Table({
  columns,
  rows,
  emptyText,
  ariaLabel,
}: {
  columns: F9TableColumn[];
  rows: Array<Record<string, string | F9TableCell>>;
  emptyText: string;
  ariaLabel?: string;
}) {
  if (!rows.length) {
    return <div className="rwb-f9-empty">{emptyText}</div>;
  }
  return (
    <div className="rwb-f9-table-wrap" tabIndex={0} role="region" aria-label={ariaLabel || 'F9 数据明细表'}>
      <table className="rwb-f9-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={c.align === 'right' ? 'is-num' : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIdx) => (
            <tr key={`row-${rowIdx}`}>
              {columns.map((col) => {
                const raw = row[col.key];
                const cell: F9TableCell =
                  raw && typeof raw === 'object' ? raw : { text: String(raw ?? '--') };
                const cls = [
                  col.align === 'right' ? 'is-num' : '',
                  cell.tone ? `tone-${cell.tone}` : '',
                  cell.className || '',
                ]
                  .filter(Boolean)
                  .join(' ');
                const safeLink = cell.href ? sanitizeHref(cell.href) : undefined;
                const isExt = Boolean(safeLink && /^https?:/i.test(safeLink));
                return (
                  <td
                    key={col.key}
                    className={cls || undefined}
                    data-tooltip={cell.tooltip || undefined}
                  >
                    {safeLink ? (
                      <a
                        className="rwb-f9-holding-link"
                        href={safeLink}
                        target={isExt ? '_blank' : undefined}
                        rel={isExt ? 'noopener noreferrer' : undefined}
                      >
                        {cell.text}
                      </a>
                    ) : (
                      cell.text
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

interface F9ArticleItem {
  title: string;
  meta: string;
  summary: string;
  href: string;
}

function F9ArticleList({ items, emptyText }: { items: F9ArticleItem[]; emptyText: string }) {
  if (!items.length) {
    return <div className="rwb-f9-empty">{emptyText}</div>;
  }
  return (
    <div className="rwb-f9-article-list">
      {items.map((item, idx) => {
        const safeUrl = item.href ? sanitizeHref(item.href) : undefined;
        return (
          <article key={`${item.title}-${idx}`} className="rwb-f9-article">
            <div className="rwb-f9-article-head">
              {safeUrl ? (
                <a href={safeUrl} target="_blank" rel="noopener noreferrer">
                  {item.title}
                </a>
              ) : (
                <strong>{item.title}</strong>
              )}
              {item.meta ? <span>{item.meta}</span> : null}
            </div>
            {item.summary ? <p>{item.summary}</p> : null}
          </article>
        );
      })}
    </div>
  );
}

function F9EChartsCanvas({
  kind,
  rows,
  periodFilter = 'all',
  ariaLabel,
}: {
  kind: 'financials' | 'margin';
  rows: Array<Record<string, any>>;
  periodFilter?: F9FinPeriodId;
  ariaLabel: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<EChartsInstanceLike | null>(null);
  const lastSigRef = useRef<string>('');
  const [themeTick, setThemeTick] = useState(0);

  const dataSig = useMemo(() => {
    const first = rows[0] || {};
    const last = rows[rows.length - 1] || {};
    if (kind === 'margin') {
      return `m:${rows.length}:${first.date || first.TRADE_DATE || ''}:${last.date || last.TRADE_DATE || ''}:${last.rzye ?? last.financing_balance ?? ''}:${last.rqye ?? ''}`;
    }
    return `f:${periodFilter}:${rows.length}:${first.REPORTDATE || first.REPORT_DATE || first.date || ''}:${last.REPORTDATE || last.REPORT_DATE || last.date || ''}:${first.TOTAL_OPERATE_INCOME ?? first.TOTALOPERATEREVE ?? ''}:${first.PARENT_NETPROFIT ?? first.PARENTNETPROFIT ?? ''}`;
  }, [kind, rows, periodFilter]);

  useEffect(() => {
    if (typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.documentElement) {
      return;
    }
    const observer = new MutationObserver(() => {
      setThemeTick((t) => t + 1);
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
    });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    const echartsLib = (globalThis as { echarts?: EChartsLibLike }).echarts;
    if (!el || !echartsLib?.init) return;

    const palette = readF9ChartPalette(el);
    const fullKey = `${kind}|${dataSig}|${themeTick}|${JSON.stringify(palette)}`;
    if (instanceRef.current && fullKey === lastSigRef.current) return;

    const option =
      kind === 'margin'
        ? buildF9MarginChartOption(rows, palette)
        : buildF9FinancialsChartOption(rows, palette, periodFilter);

    if (!instanceRef.current) {
      try {
        instanceRef.current = echartsLib.init(el, null, {
          devicePixelRatio: typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1,
        });
      } catch {
        instanceRef.current = null;
        return;
      }
    }
    try {
      instanceRef.current.setOption(option, true);
      lastSigRef.current = fullKey;
    } catch {
      // Ignore synthetic chart error
    }
  }, [kind, rows, periodFilter, dataSig, themeTick]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => {
      try {
        instanceRef.current?.resize?.();
      } catch {
        // Ignore resize error
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    return () => {
      try {
        instanceRef.current?.dispose?.();
      } catch {
        // Ignore dispose error
      }
      instanceRef.current = null;
      lastSigRef.current = '';
    };
  }, [kind]);

  return (
    <div
      ref={containerRef}
      className="rwb-f9-chart"
      data-f9-chart={kind}
      role="img"
      aria-label={ariaLabel}
    />
  );
}

function F9ResonanceGrid({
  res,
  onJumpTab,
}: {
  res: F9ResonanceSummary;
  onJumpTab: (tab: F9TabId) => void;
}) {
  const scored = res.dims.filter((d) => d.score !== null);
  const missing = res.dims.filter((d) => d.score === null);
  const sortedByScore = [...scored].sort((a, b) => (b.score ?? 0) - (a.score ?? 0));
  const strongest = sortedByScore[0] || null;
  const weakest = sortedByScore.length > 1 ? sortedByScore[sortedByScore.length - 1] : null;
  const strongCount = scored.filter((d) => (d.score ?? 0) >= 70).length;
  const jumpTab: { tab: F9TabId; label: string } = missing.some((d) => d.id === 'fundamental')
    ? { tab: 'financials', label: '补齐财务数据 →' }
    : res.pitAsOfDate
      ? { tab: 'pit', label: '查看 PIT 实证 →' }
      : { tab: 'overview', label: '查看 F9 资料 →' };

  const eraSlot = res.wikiEraSlot;
  const eraText = eraSlot
    ? eraSlot.summary
      ? String(eraSlot.summary)
      : `${eraSlot.era_id ? `Era ${eraSlot.era_id} · ` : ''}右脑 research-wiki 逻辑插槽（待挂载）`
    : '';
  const overviewTag = res.pitAsOfDate
    ? `${res.scoredCount}/${res.totalCount} 维 · PIT ${res.pitAsOfDate}`
    : `${res.scoredCount}/${res.totalCount} 维已量化`;

  return (
    <div className="rwb-f9-res-grid">
      {res.dims.map((dim) => {
        const sourceLabel =
          dim.source === 'pit' ? 'PIT仓' : dim.source === 'live+pit' ? '实时+PIT' : dim.tag;
        return (
          <div
            key={dim.id}
            className={`rwb-f9-res-card${dim.score === null ? ' is-pending' : ''}`}
            data-f9-res-dim={dim.id}
            data-f9-res-source={dim.source}
          >
            <div className="rwb-f9-res-head">
              <span className="rwb-f9-res-idx">{dim.index}</span>
              <strong>{dim.title}</strong>
              <Badge tone="neutral" className="rwb-f9-res-tag">
                {sourceLabel}
              </Badge>
            </div>
            <div className="rwb-f9-res-score-row">
              <span className={`rwb-f9-res-score tone-${dim.tone}`}>
                {dim.score === null ? '--' : String(dim.score)}
              </span>
              <span className={`rwb-f9-res-status tone-${dim.tone}`}>{dim.status}</span>
            </div>
            <div className={`rwb-f9-res-bar${dim.score === null ? ' is-pending' : ''}`}>
              <i
                className={dim.score === null ? undefined : `tone-${dim.tone}`}
                style={dim.score === null ? undefined : { width: `${dim.score}%` }}
              />
            </div>
            <p className="rwb-f9-res-factors" data-tooltip={dim.evidence}>
              {dim.evidence}
            </p>
          </div>
        );
      })}

      <div className="rwb-f9-res-card rwb-f9-res-overview-card" data-f9-res-overview="1">
        <div className="rwb-f9-res-head">
          <span className="rwb-f9-res-idx">Σ</span>
          <strong>共振结构总览</strong>
          <span className="rwb-f9-res-tag">{overviewTag}</span>
        </div>
        <div className="rwb-f9-res-overview-body">
          <div className="rwb-f9-res-spectrum" role="img" aria-label="七维共振分值谱图">
            {res.dims.map((d) => {
              const h = d.score === null ? 10 : Math.max(14, Math.min(100, d.score));
              const tip = `${d.index} ${d.title}：${d.score === null ? '待取得' : `${d.score} 分（${d.status}）`}`;
              return (
                <div key={d.id} className="rwb-f9-res-spec-col" data-tooltip={tip}>
                  <span className="rwb-f9-res-spec-val">{d.score === null ? '—' : d.score}</span>
                  <div className="rwb-f9-res-spec-track">
                    <i
                      className={`tone-${d.tone}${d.score === null ? ' is-pending' : ''}`}
                      style={{ height: `${h}%` }}
                    />
                  </div>
                  <span className="rwb-f9-res-spec-idx">{d.index}</span>
                </div>
              );
            })}
          </div>
          <div className="rwb-f9-res-insights">
            <div className="rwb-f9-res-insight-row">
              <span>强共振维</span>
              <strong>
                {strongCount} / {scored.length || res.totalCount} 项
              </strong>
            </div>
            {strongest ? (
              <div className="rwb-f9-res-insight-row">
                <span>最强催化</span>
                <strong className={`tone-${strongest.tone}`}>
                  {strongest.title} · {strongest.score}
                </strong>
              </div>
            ) : null}
            {weakest ? (
              <div className="rwb-f9-res-insight-row">
                <span>相对偏弱</span>
                <strong className={`tone-${weakest.tone}`}>
                  {weakest.title} · {weakest.score}
                </strong>
              </div>
            ) : null}
            {missing.length ? (
              <div className="rwb-f9-res-insight-row">
                <span>待补维度</span>
                <strong>{missing.map((d) => d.title).join('、')}</strong>
              </div>
            ) : null}
            {eraText ? (
              <div className="rwb-f9-res-insight-row" data-f9-wiki-era-slot="1">
                <span>右脑逻辑</span>
                <strong data-tooltip={eraSlot?.note || eraText}>{eraText}</strong>
              </div>
            ) : null}
            <div className="rwb-f9-res-overview-foot">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="rwb-f9-link"
                data-f9-res-jump-tab={jumpTab.tab}
                onClick={() => onJumpTab(jumpTab.tab)}
              >
                {jumpTab.label}
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function F9OverviewTab({
  model,
  feedTab,
  loadingNews,
  loadingAnn,
  onFeedTabChange,
  onSelectTab,
  onAiPrompt,
}: {
  model: F9ViewModel;
  feedTab: F9FeedTab;
  loadingNews: boolean;
  loadingAnn: boolean;
  onFeedTabChange: (tab: F9FeedTab) => void;
  onSelectTab: (tab: F9TabId) => void;
  onAiPrompt: (id: string) => void;
}) {
  const isStock = !model.assetType || model.assetType === 'stock';
  const isFundLike = model.assetType === 'fund' || model.assetType === 'etf';

  const statsNode = model.keyStats.length ? (
    model.keyStats.map((row) => (
      <div key={row.label} className="rwb-f9-kv-row">
        <span className="rwb-f9-kv-k">{row.label}</span>
        <strong className={`rwb-f9-kv-v${row.tone && row.tone !== 'flat' ? ` tone-${row.tone}` : ''}`}>
          {row.value}
        </strong>
      </div>
    ))
  ) : (
    <div className="rwb-f9-empty">暂无关键统计快照</div>
  );

  const profileNode = model.profileRows.length ? (
    <div className="rwb-f9-profile-list">
      {model.profileRows.map((r) => (
        <div key={r.label} className="rwb-f9-profile-row">
          <span className="rwb-f9-kv-k">{r.label}</span>
          <span className="rwb-f9-profile-v" data-tooltip={r.value}>
            {r.value}
          </span>
        </div>
      ))}
    </div>
  ) : null;

  const aiGrid = (
    <div className="rwb-f9-ai-grid" aria-label="AI 投研速览入口">
      {model.aiPrompts.map((item) => (
        <button
          key={item.id}
          type="button"
          className="rwb-f9-ai-tile"
          data-f9-ai={item.id}
          onClick={() => onAiPrompt(item.id)}
        >
          <strong>
            <span>{item.title}</span>
            <em aria-hidden="true">
              <ShellIcon name="externalLink" />
            </em>
          </strong>
          <small>{item.desc}</small>
        </button>
      ))}
    </div>
  );

  if (!isStock) {
    const parsedWeights = model.fundTopHoldings.map((h) => {
      const n = parseFloat(String(h.weight || '').replace(/[^\d.-]/g, ''));
      return Number.isFinite(n) && n > 0 ? n : 0;
    });
    const maxW = Math.max(...parsedWeights, 0.01);
    const introHeading = isFundLike ? '基金概览' : model.assetType === 'index' ? '指数概览' : '品种概览';

    return (
      <div className="rwb-f9-grid">
        <div className="rwb-f9-left">
          <section className="rwb-f9-sec">
            <div className="rwb-f9-sec-head">
              <h3>{introHeading}</h3>
              <button
                type="button"
                className="rwb-f9-link"
                data-f9-tab="materials"
                onClick={() => onSelectTab('materials')}
              >
                完整档案 →
              </button>
            </div>
            <p className="rwb-f9-intro">
              {model.intro || '暂无详细说明，可点击「完整档案」或刷新获取。'}
            </p>
            {aiGrid}
          </section>

          {isFundLike ? (
            <section className="rwb-f9-sec">
              <div className="rwb-f9-sec-head">
                <h3>
                  前十大重仓股
                  {model.latestHoldingPeriod ? (
                    <>
                      {' '}
                      <span className="rwb-f9-sec-meta">{model.latestHoldingPeriod}</span>
                    </>
                  ) : null}
                </h3>
                <button
                  type="button"
                  className="rwb-f9-link"
                  data-f9-tab="holdings"
                  onClick={() => onSelectTab('holdings')}
                >
                  完整持仓 →
                </button>
              </div>
              {model.fundTopHoldings.length ? (
                <div className="rwb-f9-feed-list rwb-f9-holdings-list">
                  {model.fundTopHoldings.map((h, idx) => {
                    const pct = Math.min(100, Math.max(4, Math.round((parsedWeights[idx] / maxW) * 100)));
                    const safeHoldingHref = h.href ? sanitizeHref(h.href) : undefined;
                    return (
                      <div key={`${h.code || h.name}-${idx}`} className="rwb-f9-feed-row is-holding">
                        <span className={`rwb-f9-holding-rank${idx < 3 ? ' is-top' : ''}`}>{idx + 1}</span>
                        {safeHoldingHref ? (
                          <a className="rwb-f9-feed-title rwb-f9-holding-link" href={safeHoldingHref}>
                            <span>{h.name}</span>
                            {h.code ? <span className="rwb-f9-holding-code">{h.code}</span> : null}
                          </a>
                        ) : (
                          <span className="rwb-f9-feed-title">
                            <span>{h.name}</span>
                            {h.code ? <span className="rwb-f9-holding-code">{h.code}</span> : null}
                          </span>
                        )}
                        <span className="rwb-f9-holding-bar" aria-hidden="true">
                          <i style={{ width: `${pct}%` }} />
                        </span>
                        <strong className="rwb-f9-kv-v">{h.weight}</strong>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="rwb-f9-empty">正在读取基金重仓股或暂无公开股票持仓</div>
              )}
            </section>
          ) : null}
        </div>

        <div className="rwb-f9-right">
          <section className="rwb-f9-sec">
            <div className="rwb-f9-sec-head">
              <h3>{isFundLike ? '净值与收益统计' : '行情与区间统计'}</h3>
              {model.quoteDate ? <span className="rwb-f9-sec-meta">{model.quoteDate}</span> : null}
            </div>
            <div className="rwb-f9-kv-grid" data-f9-kv-grid="1">
              {statsNode}
            </div>
          </section>
          {profileNode ? (
            <section className="rwb-f9-sec">
              <div className="rwb-f9-sec-head">
                <h3>核心档案</h3>
                <button
                  type="button"
                  className="rwb-f9-link"
                  data-f9-tab="materials"
                  onClick={() => onSelectTab('materials')}
                >
                  全部字段 →
                </button>
              </div>
              {profileNode}
            </section>
          ) : null}
        </div>
      </div>
    );
  }

  const feedItems = feedTab === 'announcements' ? model.recentAnnouncements : model.recentNews;
  const feedAvailable = !/\.(HK|US)$/.test(model.symbol);
  const isFeedLoading = feedAvailable && (feedTab === 'announcements' ? loadingAnn : loadingNews);

  return (
    <div className="rwb-f9-grid">
      <div className="rwb-f9-left">
        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <h3>公司简介</h3>
            <button
              type="button"
              className="rwb-f9-link"
              data-f9-tab="materials"
              onClick={() => onSelectTab('materials')}
            >
              完整档案 →
            </button>
          </div>
          <p className="rwb-f9-intro">
            {model.intro || '暂无公司简介，可点击「完整档案」或刷新获取。'}
          </p>
          {model.operationsHighlights.length ? (
            <div className="rwb-f9-ops-preview" aria-label="核心经营要点">
              {model.operationsHighlights.map((op, idx) => (
                <div key={`${op.category}-${idx}`} className={`rwb-f9-ops-item${op.isPoint ? ' is-key' : ''}`}>
                  <div className="rwb-f9-ops-head">
                    <span className="rwb-f9-ops-cat">{op.category}</span>
                    {op.keyword && op.keyword !== op.category ? (
                      <strong className="rwb-f9-ops-kw">{op.keyword}</strong>
                    ) : null}
                    {op.isPoint ? <Badge tone="info">重点</Badge> : null}
                  </div>
                  <p className="rwb-f9-ops-txt">{op.snippet}</p>
                </div>
              ))}
            </div>
          ) : null}
          <div className="rwb-f9-ai-block">
            <div className="rwb-f9-ai-head">
              <span>AI 专题深研</span>
            </div>
            {aiGrid}
          </div>
        </section>

        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <div className="rwb-f9-feed-tabs" role="tablist" aria-label="速览动态切换">
              <button
                type="button"
                role="tab"
                aria-selected={feedTab === 'news'}
                className={`rwb-f9-feed-tab${feedTab === 'news' ? ' is-active' : ''}`}
                data-f9-feed="news"
                onClick={() => onFeedTabChange('news')}
              >
                最新资讯
              </button>
              <span className="rwb-f9-sep" aria-hidden="true">
                ·
              </span>
              <button
                type="button"
                role="tab"
                aria-selected={feedTab === 'announcements'}
                className={`rwb-f9-feed-tab${feedTab === 'announcements' ? ' is-active' : ''}`}
                data-f9-feed="announcements"
                onClick={() => onFeedTabChange('announcements')}
              >
                重要公告
              </button>
            </div>
            {feedAvailable && (
              <button
                type="button"
                className="rwb-f9-link"
                data-f9-tab={feedTab === 'announcements' ? 'announcements' : 'news'}
                onClick={() => onSelectTab(feedTab === 'announcements' ? 'announcements' : 'news')}
              >
                更多 →
              </button>
            )}
          </div>
          <div className="rwb-f9-feed-list">
            {feedItems.length ? (
              feedItems.map((item) => {
                const safeUrl = item.href ? sanitizeHref(item.href) : undefined;
                return (
                  <div key={item.id} className="rwb-f9-feed-row">
                    <span className="rwb-f9-feed-date">{item.date}</span>
                    {safeUrl ? (
                      <a
                        className="rwb-f9-feed-title"
                        href={safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        data-tooltip={item.title}
                      >
                        {item.title}
                      </a>
                    ) : (
                      <span className="rwb-f9-feed-title" data-tooltip={item.title}>
                        {item.title}
                      </span>
                    )}
                    <span className="rwb-f9-feed-src">{item.source}</span>
                  </div>
                );
              })
            ) : isFeedLoading ? (
              <StateView variant="loading" layout="feed" title="正在同步实时动态" />
            ) : (
              <div className="rwb-f9-empty">
                {!feedAvailable ? '该市场暂未接入此专题' : feedTab === 'announcements' ? '近 30 日暂无公司公告' : '暂无相关个股资讯'}
              </div>
            )}
          </div>
        </section>
      </div>

      <div className="rwb-f9-right">
        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <h3>关键统计</h3>
            {model.latestFinPeriod ? <span className="rwb-f9-sec-meta">{model.latestFinPeriod}</span> : null}
          </div>
          <div className="rwb-f9-kv-grid" data-f9-kv-grid="1">
            {statsNode}
          </div>
        </section>

        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <h3>营收与净利趋势</h3>
            <button
              type="button"
              className="rwb-f9-link"
              data-f9-tab="financials"
              onClick={() => onSelectTab('financials')}
            >
              财务明细 →
            </button>
          </div>
          {model.miniBars.length ? (
            <>
              <div className="rwb-f9-mini-legend" aria-hidden="true">
                <span>
                  <i className="is-rev" />
                  营业总收入
                </span>
                <span>
                  <i className="is-np" />
                  {/\.(HK|US)$/.test(model.symbol) ? '净利润' : '归母净利润'}
                </span>
              </div>
              <div className="rwb-f9-mini-chart" role="img" aria-label="营收与归母净利润趋势">
                {model.miniBars.map((b) => (
                  <div
                    key={b.label}
                    className="rwb-f9-bar-col"
                    data-tooltip={`${b.label}｜营收 ${b.revText}｜归母净利 ${b.npText}`}
                  >
                    <div className="rwb-f9-bar-pair">
                      <span className="rwb-f9-bar-rev" style={{ height: `${b.revPct}%` }} />
                      <span className="rwb-f9-bar-np" style={{ height: `${b.npPct}%` }} />
                    </div>
                    <span className="rwb-f9-bar-lbl">{b.label}</span>
                  </div>
                ))}
              </div>
            </>
          ) : null}
          {profileNode}
        </section>
      </div>
    </div>
  );
}

function F9PitTab({
  pitData,
  loading,
  error,
  symbol,
  onReload,
  onAiPit,
}: {
  pitData: F9PitInsights | null;
  loading: boolean;
  error: string;
  symbol: string;
  onReload: () => void;
  onAiPit: () => void;
}) {
  if (loading && !pitData) {
    return (
      <div className="rwb-f9-sub">
        <StateView variant="loading" layout="detail" title="正在加载严格 PIT 实证诊断与波段归因" />
      </div>
    );
  }
  if (error && !pitData) {
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>严格 PIT 实证诊断与波段归因</h3>
          <Button type="button" variant="ghost" size="sm" data-f9-pit-reload="1" onClick={onReload}>
            重试
          </Button>
        </div>
        <StatusBanner tone="danger">{error}</StatusBanner>
      </section>
    );
  }
  if (!pitData || pitData.available === false) {
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>严格 PIT 实证诊断与波段归因</h3>
          <RefreshButton
            size="sm"
            label="刷新"
            loading={loading}
            data-f9-pit-reload="1"
            onClick={onReload}
            aria-label="刷新 PIT 实证"
          />
        </div>
        <StatusBanner tone="info">
          未检测到本地外置盘 PIT 分析仓（可通过 RWB_PIT_LAKE_ROOT 指定路径后刷新查看）。
        </StatusBanner>
      </section>
    );
  }
  if (pitData.found === false) {
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>严格 PIT 实证诊断 · {symbol || pitData.symbol || ''}</h3>
        </div>
        <StateView variant="empty" title="当前标的尚未完成全历史同步">
          <p>可运行 sync_batch 扩容后自动呈现波段归因与形态概率。</p>
        </StateView>
      </section>
    );
  }

  const m = pitData.key_pit_metrics || {};
  const v = pitData.three_horizon_verdict || {};
  const plan = pitData.action_and_risk_plan || {};
  const ctx = pitData.market_context || {};
  const pats = Array.isArray(pitData.recent_patterns) ? pitData.recent_patterns : [];
  const trendWaves = Array.isArray(pitData.waves?.trend_waves) ? pitData.waves.trend_waves : [];
  const shortWaves = Array.isArray(pitData.waves?.short_impulse_waves) ? pitData.waves.short_impulse_waves : [];
  const allWaves = [...trendWaves.slice(0, 8), ...shortWaves.slice(0, 6)];
  const valHist = Array.isArray(pitData.valuation_history) ? pitData.valuation_history.slice(-12).reverse() : [];
  const hldHist = Array.isArray(pitData.holder_history) ? pitData.holder_history.slice(0, 8) : [];

  const kpiItems: Array<[string, string]> = [
    ['获利筹码', fmtPitPct(m.chip_profit_pct)],
    ['上方套牢压制', fmtPitPct(m.chip_overhead_pressure_pct)],
    ['90% 筹码集中度', fmtPitPct(m.chip_conc90_pct)],
    ['近 30 日龙虎榜', m.recent_30d_lhb_hits !== undefined && m.recent_30d_lhb_hits !== null ? `${m.recent_30d_lhb_hits} 次` : '—'],
    ['PIT 净利同比', fmtPitPct(m.latest_pit_yoy_ni_pct, { signed: true })],
    ['PIT ROE', fmtPitPct(m.latest_pit_roe_pct)],
    ['PE-TTM / PB', `${fmtPitNum(m.pe_ttm, 1)} / ${fmtPitNum(m.pb_mrq, 2)}`],
    ['MA20 / MA60', `${fmtPitNum(m.ma20, 2)} / ${fmtPitNum(m.ma60, 2)}`],
  ];

  return (
    <>
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <div className="rwb-f9-pit-head-main">
            <h3>
              严格 PIT 实证诊断{' '}
              <span className="rwb-f9-sec-meta">
                截至 {pitData.as_of_date || '—'} · 大盘 {ctx.regime || '—'} · 电风扇{' '}
                {fmtPitNum(ctx.fan_rotation_speed, 1)}
              </span>
            </h3>
            <Badge tone={pitToneToBadgeTone(pitData.headline_tone)}>
              {pitData.headline_status || '—'}
            </Badge>
          </div>
          <div className="rwb-f9-pit-actions">
            <RefreshButton
              size="sm"
              label="刷新"
              loading={loading}
              data-f9-pit-reload="1"
              onClick={onReload}
              aria-label="刷新 PIT 实证数据"
            />
            <Button
              type="button"
              variant="primary"
              size="sm"
              className="rwb-f9-deep-btn"
              data-f9-ai="pit"
              onClick={onAiPit}
            >
              <span>AI 结合实证深研</span>
              <ShellIcon name="externalLink" />
            </Button>
          </div>
        </div>

        <div className="rwb-f9-pit-horizons">
          <div className="rwb-f9-pit-card">
            <div className="rwb-f9-pit-k">短期（1–15日 · 量价情绪）</div>
            <div className="rwb-f9-pit-v">{v.short_term_1_15d || '—'}</div>
          </div>
          <div className="rwb-f9-pit-card">
            <div className="rwb-f9-pit-k">中期（1–6月 · 趋势筹码）</div>
            <div className="rwb-f9-pit-v">{v.medium_term_1_6m || '—'}</div>
          </div>
          <div className="rwb-f9-pit-card">
            <div className="rwb-f9-pit-k">长期（6月–2年 · 基本面估值）</div>
            <div className="rwb-f9-pit-v">{v.long_term_6m_2y || '—'}</div>
          </div>
        </div>

        <div className="rwb-f9-pit-plan">
          <div>
            <strong>操作与风控建议：</strong>
            {plan.suggested_action || '—'}
          </div>
          <span className="rwb-f9-pit-cap">仓位建议：{plan.position_cap || '—'}</span>
        </div>

        <div className="rwb-f9-pit-kpis">
          {kpiItems.map(([k, val]) => (
            <div key={k} className="rwb-f9-pit-kpi">
              <span>{k}</span>
              <strong className="is-num">{val}</strong>
            </div>
          ))}
        </div>
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>近 10 日触发技术形态与全历史概率</h3>
        </div>
        {pats.length ? (
          <div className="rwb-f9-pit-chips">
            {pats.map((p, idx) => {
              const cls = p.direction === 'warning' ? 'is-warn' : 'is-up';
              const tip = `${p.name || ''} (${p.trade_date || ''}) · 历史样本 ${p.sample_count || 0} · 60日胜率 ${fmtPitPct(p.hist_60d_win_pct)} · 触及成功 ${fmtPitPct(p.barrier_success_pct)} / 失败 ${fmtPitPct(p.barrier_fail_pct)}`;
              return (
                <div
                  key={`${p.pattern_id || p.name || 'pat'}-${idx}`}
                  className={`rwb-f9-pit-pat ${cls}`}
                  data-tooltip={tip}
                >
                  <div className="rwb-f9-pit-pat-name">{p.name || '—'}</div>
                  <div className="rwb-f9-pit-pat-meta">
                    <span className="is-num">60日胜率 {fmtPitPct(p.hist_60d_win_pct)}</span>
                    <span className="is-num">触及成功 {fmtPitPct(p.barrier_success_pct)}</span>
                    <span className="is-num">N={String(p.sample_count || 0)}</span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="rwb-f9-pit-note">近 10 个交易日未触发高显著技术形态信号。</p>
        )}
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>
            全历史双级别波段归因{' '}
            <span className="rwb-f9-sec-meta">
              共 {String(pitData.waves?.total_waves || 0)} 段（展示近期主干与短线）
            </span>
          </h3>
        </div>
        <F9Table
          ariaLabel="全历史双级别波段归因"
          columns={[
            { key: 'range', label: '波段区间' },
            { key: 'days', label: '天数', align: 'right' },
            { key: 'total', label: '总涨跌', align: 'right' },
            { key: 'alpha', label: '剥离β超额', align: 'right' },
            { key: 'capital', label: '主导资金' },
            { key: 'drivers', label: '严格 PIT 归因驱动' },
          ]}
          rows={allWaves.map((w) => {
            const retVal = w.ret_total_pct ?? 0;
            const alphaVal = w.ret_alpha_pct ?? 0;
            const driversText = Array.isArray(w.drivers) ? w.drivers.join(' · ') : '—';
            return {
              range: `${w.t_start || '—'} → ${w.t_end || '—'}`,
              days: `${String(w.trading_days || '—')}日`,
              total: {
                text: fmtPitPct(w.ret_total_pct, { signed: true }),
                tone: retVal > 0 ? 'up' : retVal < 0 ? 'down' : '',
              },
              alpha: {
                text: fmtPitPct(w.ret_alpha_pct, { signed: true }),
                tone: alphaVal > 0 ? 'up' : alphaVal < 0 ? 'down' : '',
              },
              capital: w.capital_type || '—',
              drivers: {
                text: driversText,
                tooltip: driversText,
                className: 'rwb-f9-pit-driver',
              },
            };
          })}
          emptyText="当前标的暂无已切分的波段记录。"
        />
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-pit-split">
          <div>
            <div className="rwb-f9-sec-head">
              <h3>历史 PIT 估值截面（PE / PB / PS）</h3>
            </div>
            <F9Table
              ariaLabel="历史 PIT 估值截面"
              columns={[
                { key: 'date', label: '截面日期' },
                { key: 'close', label: '收盘价', align: 'right' },
                { key: 'pe', label: 'PE-TTM', align: 'right' },
                { key: 'pb', label: 'PB-MRQ', align: 'right' },
                { key: 'ps', label: 'PS-TTM', align: 'right' },
              ]}
              rows={valHist.map((row) => ({
                date: row.trade_date || '—',
                close: fmtPitNum(row.close, 2),
                pe: fmtPitNum(row.pe_ttm, 1),
                pb: fmtPitNum(row.pb_mrq, 2),
                ps: fmtPitNum(row.ps_ttm, 2),
              }))}
              emptyText="暂无历史估值序列。"
            />
          </div>
          <div>
            <div className="rwb-f9-sec-head">
              <h3>股东户数 PIT 筹码集中轨迹</h3>
            </div>
            <F9Table
              ariaLabel="股东户数 PIT 筹码集中轨迹"
              columns={[
                { key: 'stat', label: '统计截止日' },
                { key: 'avail', label: '公告日(PIT)' },
                { key: 'count', label: '股东户数', align: 'right' },
                { key: 'chg', label: '较上期变动', align: 'right' },
              ]}
              rows={hldHist.map((row) => {
                const chgVal = row.holder_chg_pct ?? 0;
                return {
                  stat: row.stat_date || '—',
                  avail: row.available_at || '—',
                  count: row.holder_count != null ? Number(row.holder_count).toLocaleString('zh-CN') : '—',
                  chg: {
                    text: fmtPitPct(row.holder_chg_pct, { signed: true, digits: 2 }),
                    tone: chgVal < 0 ? 'up' : chgVal > 0 ? 'down' : '',
                  },
                };
              })}
              emptyText="暂无股东户数历史序列。"
            />
          </div>
        </div>
        {pitData.disclaimer ? <p className="rwb-f9-pit-note">{pitData.disclaimer}</p> : null}
      </section>
    </>
  );
}

const INDEX_PROFILE_LABELS: Record<string, string> = {
  INDEX_CODE: '来源代码', SYMBOL_CODE: '指数代码', SYMBOL_NAME: '指数简称', COMP_NAME: '指数全称',
  INDEX_NAME_EN: '英文名称', LIST_DATE: '发布日', EXPIRE_DATE: '终止日期', PUBLISHER: '发布机构',
  INDEX_BASEPER: '基日', INDEX_BASEPT: '基点', WEIGHT_TYPE: '加权方式',
};

export function AssetF9View({
  symbol,
  assetType,
  snapshot = null,
  watchlists = [],
  mode: controlledMode,
  activeTab: controlledTab,
  resonanceOpen: controlledResonanceOpen,
  onModeChange,
  onTabChange,
  onResonanceOpenChange,
  onToggleWatchlist,
  onCreateWatchlist,
  onRefresh,
  onLoadTopic,
  onLoadMore,
  onCloseRestore,
}: AssetF9ViewProps) {
  const [internalMode, setInternalMode] = useState<F9Mode>('f5');
  const [internalTab, setInternalTab] = useState<F9TabId>('overview');
  const [internalResonanceOpen, setInternalResonanceOpen] = useState(false);
  const [feedTab, setFeedTab] = useState<F9FeedTab>('news');
  const [finPeriod, setFinPeriod] = useState<F9FinPeriodId>('all');
  const [starMenuOpen, setStarMenuOpen] = useState(false);
  const [starBusyId, setStarBusyId] = useState('');
  const [newWatchlistName, setNewWatchlistName] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [pitCache, setPitCache] = useState<{ symbol: string; data: F9PitInsights | null }>({
    symbol: '',
    data: null,
  });
  const [pitLoading, setPitLoading] = useState(false);
  const [pitError, setPitError] = useState('');
  const [layerBox, setLayerBox] = useState<{
    top: number;
    left: number;
    width: number;
    height: number;
  } | null>(null);

  const barRef = useRef<HTMLElement | null>(null);
  const starWrapRef = useRef<HTMLDivElement | null>(null);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const lastPrefetchSymbolRef = useRef('');
  const pitSeqRef = useRef(0);
  const pitAbortRef = useRef<AbortController | null>(null);
  const pitAttemptedSymbolRef = useRef('');

  const effectiveMode: F9Mode = controlledMode ?? internalMode;
  const effectiveResonanceOpen: boolean = controlledResonanceOpen ?? internalResonanceOpen;

  const dh = useMemo<F9DataHubSnapshot>(() => {
    const base = snapshot && typeof snapshot === 'object' ? snapshot : {};
    return {
      ...base,
      symbol: base.symbol || symbol,
      assetType: base.assetType || assetType || 'stock',
    };
  }, [snapshot, symbol, assetType]);

  const model = useMemo(() => buildF9ViewModel(dh, symbol), [dh, symbol]);
  const activeTabs = useMemo(() => tabsForAssetType(model.assetType, model.symbol), [model.assetType, model.symbol]);

  const rawTab: F9TabId = controlledTab ?? internalTab;
  const effectiveTab: F9TabId = activeTabs.some((t) => t.id === rawTab) ? rawTab : 'overview';

  const setMode = useCallback(
    (nextMode: F9Mode, restoreChart = false) => {
      if (controlledMode === undefined) setInternalMode(nextMode);
      onModeChange?.(nextMode);
      if (nextMode === 'f5' && restoreChart) {
        onCloseRestore?.();
      }
    },
    [controlledMode, onModeChange, onCloseRestore],
  );

  const setTab = useCallback(
    (nextTab: F9TabId) => {
      const valid = activeTabs.some((t) => t.id === nextTab) ? nextTab : 'overview';
      if (controlledTab === undefined) setInternalTab(valid);
      onTabChange?.(valid);
    },
    [activeTabs, controlledTab, onTabChange],
  );

  const setResonanceOpen = useCallback(
    (next: boolean) => {
      if (controlledResonanceOpen === undefined) setInternalResonanceOpen(next);
      onResonanceOpenChange?.(next);
    },
    [controlledResonanceOpen, onResonanceOpenChange],
  );

  const safeLoadTopic = useCallback(
    (topic: string, options?: { refresh?: boolean }) => {
      if (typeof onLoadTopic !== 'function') return;
      try {
        const res = options ? onLoadTopic(topic, options) : onLoadTopic(topic);
        if (res && typeof (res as Promise<unknown>).catch === 'function') {
          void (res as Promise<unknown>).catch(() => {
            // Swallow async topic load errors; DataHub stores error state
          });
        }
      } catch {
        // Guard synchronous throw from caller
      }
    },
    [onLoadTopic],
  );

  const loadPitInsights = useCallback((sym: string, { force = false } = {}) => {
    const clean = String(sym || '').trim();
    if (!clean || typeof globalThis.fetch !== 'function') return;
    const changed = pitAttemptedSymbolRef.current !== clean;
    if (!force && !changed) return;

    if (pitAbortRef.current) {
      try {
        pitAbortRef.current.abort();
      } catch {
        // Ignore abort errors
      }
      pitAbortRef.current = null;
    }

    pitAttemptedSymbolRef.current = clean;
    const seq = ++pitSeqRef.current;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    pitAbortRef.current = controller;
    if (changed) {
      setPitCache({ symbol: clean, data: null });
    }
    setPitLoading(true);
    setPitError('');

    void globalThis
      .fetch(`/api/research/assets/pit-insights?asset=${encodeURIComponent(clean)}`, {
        headers: { Accept: 'application/json' },
        ...(controller ? { signal: controller.signal } : {}),
      })
      .then((resp) => (resp.ok ? resp.json() : Promise.reject(new Error(`HTTP ${resp.status}`))))
      .then((data: F9PitInsights) => {
        if (seq !== pitSeqRef.current) return;
        setPitCache({ symbol: clean, data });
        setPitError('');
      })
      .catch((err: unknown) => {
        if (seq !== pitSeqRef.current) return;
        if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
          return;
        }
        const msg = err instanceof Error && err.message ? err.message : 'PIT 实证接口暂不可用';
        setPitError(msg);
      })
      .finally(() => {
        if (seq !== pitSeqRef.current) return;
        if (pitAbortRef.current === controller) pitAbortRef.current = null;
        setPitLoading(false);
      });
  }, []);

  // Cancel in-flight PIT request on unmount
  useEffect(() => {
    return () => {
      pitSeqRef.current += 1;
      try {
        pitAbortRef.current?.abort();
      } catch {
        // Ignore abort error
      }
      pitAbortRef.current = null;
    };
  }, []);

  // Sync body classes for asset pinned bar & F9 open state
  useEffect(() => {
    if (typeof document === 'undefined' || !document.body?.classList) return;
    document.body.classList.add?.('rwb-asset-pinned-on');
    document.body.classList.add?.('rwb-asset-bar-inline');
    return () => {
      document.body.classList.remove?.('rwb-asset-pinned-on');
      document.body.classList.remove?.('rwb-asset-bar-inline');
      document.body.classList.remove?.('rwb-asset-f9-open');
      document.documentElement?.style?.removeProperty?.('--rwb-asset-pinned-h');
    };
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined' || !document.body?.classList) return;
    document.body.classList.toggle?.('rwb-asset-f9-open', effectiveMode === 'f9');
  }, [effectiveMode]);

  // Measure `#main` and pinned bar to overlay `#rwb-asset-f9-layer` cleanly without unmounting K-line
  useLayoutEffect(() => {
    if (effectiveMode !== 'f9') {
      setLayerBox(null);
      return;
    }
    const measure = () => {
      if (typeof document === 'undefined') return;
      const main = document.getElementById('main');
      if (!main || typeof main.getBoundingClientRect !== 'function') {
        setLayerBox(null);
        return;
      }
      const rect = main.getBoundingClientRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) {
        setLayerBox(null);
        return;
      }
      const barRect = barRef.current?.getBoundingClientRect?.();
      const barH = Math.round(barRect?.height || 38);
      const top = Math.max(0, Math.round(barRect && barRect.bottom > rect.top ? barRect.bottom : rect.top + barH));
      const left = Math.max(0, Math.round(rect.left));
      const width = Math.max(0, Math.round(rect.width));
      const height = Math.max(0, Math.round(rect.top + rect.height - top));
      setLayerBox((prev) =>
        prev && prev.top === top && prev.left === left && prev.width === width && prev.height === height
          ? prev
          : { top, left, width, height },
      );
    };
    measure();
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(measure);
      const main = document.getElementById('main');
      if (main) ro.observe(main);
      if (barRef.current) ro.observe(barRef.current);
    }
    window?.addEventListener?.('resize', measure);
    window?.addEventListener?.('scroll', measure, { passive: true, capture: true });
    return () => {
      ro?.disconnect();
      window?.removeEventListener?.('resize', measure);
      window?.removeEventListener?.('scroll', measure, true);
    };
  }, [effectiveMode]);

  // Reset F9 body scrollTop on tab or symbol navigation (preserve on live quote updates)
  useEffect(() => {
    if (effectiveMode === 'f9' && bodyRef.current) {
      bodyRef.current.scrollTop = 0;
    }
  }, [effectiveMode, effectiveTab, model.symbol]);

  // Trigger lazy topic data loads when F9 tab opens/changes
  useEffect(() => {
    if (effectiveMode !== 'f9' || !model.symbol) return;
    const type = model.assetType;
    if (type === 'fund' || type === 'etf') {
      if (effectiveTab === 'overview' && !dh.loadedTopics?.holdings) {
        safeLoadTopic('holdings');
        return;
      }
      if ((effectiveTab === 'holdings' || effectiveTab === 'distributions') && !dh.loadedTopics?.[effectiveTab]) {
        safeLoadTopic(effectiveTab);
      }
      return;
    }
    if (type === 'index' && effectiveTab === 'materials' && !dh.loadedTopics?.materials) safeLoadTopic('materials');
    if (type !== 'stock') return;
    if (/\.(HK|US)$/.test(model.symbol) && effectiveTab === 'overview') return;
    if (effectiveTab === 'overview') {
      if (lastPrefetchSymbolRef.current !== model.symbol) {
        lastPrefetchSymbolRef.current = model.symbol;
        if (!dh.loadedTopics?.news) safeLoadTopic('news');
        if (!dh.loadedTopics?.announcements) safeLoadTopic('announcements');
        if (!dh.loadedTopics?.holders) safeLoadTopic('holders');
      }
      return;
    }
    if (effectiveTab === 'pit') {
      if (!dh.pitInsights) {
        loadPitInsights(model.symbol, { force: false });
      }
      return;
    }
    if (!dh.loadedTopics?.[effectiveTab]) {
      safeLoadTopic(effectiveTab);
    }
  }, [effectiveMode, effectiveTab, model.symbol, model.assetType, dh.loadedTopics, dh.pitInsights, safeLoadTopic, loadPitInsights]);

  // Prefetch missing topics + PIT when 7D Resonance modal opens
  useEffect(() => {
    if (!effectiveResonanceOpen || !model.symbol) return;
    for (const topic of ['financials', 'capital', 'announcements', 'news', 'research']) {
      if (!dh.loadedTopics?.[topic]) safeLoadTopic(topic);
    }
    if (!dh.pitInsights) {
      loadPitInsights(model.symbol, { force: false });
    }
  }, [effectiveResonanceOpen, model.symbol, dh.loadedTopics, dh.pitInsights, safeLoadTopic, loadPitInsights]);

  // Outside click closes star watchlist popover
  useEffect(() => {
    if (!starMenuOpen) return;
    const onDocMouseDown = (event: MouseEvent) => {
      if (starWrapRef.current?.contains(event.target as Node)) return;
      setStarMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocMouseDown);
    return () => document.removeEventListener('mousedown', onDocMouseDown);
  }, [starMenuOpen]);

  // F9 / F5 / Escape keyboard shortcuts with strict `.rwb-settings-modal` open guard
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (typeof document !== 'undefined' && document.querySelector?.('.rwb-settings-modal')) return;
      if (isEditableTarget(event.target)) return;
      if (event.key === 'Escape' && effectiveResonanceOpen) {
        event.preventDefault();
        setResonanceOpen(false);
        return;
      }
      if (typeof document !== 'undefined' && modalBlocksKey(document)) return;
      if (
        event.key === 'F9' &&
        (event.shiftKey ||
          event.isComposing ||
          (typeof document !== 'undefined' && document.querySelector?.('.rwb-gqs-popup:not([hidden])')))
      ) {
        return;
      }
      if (event.key === 'Escape' && starMenuOpen) {
        event.preventDefault();
        setStarMenuOpen(false);
        return;
      }
      if (event.key === 'F9') {
        event.preventDefault();
        if (effectiveMode === 'f9') setMode('f5', true);
        else setMode('f9', false);
      } else if (event.key === 'F5' && effectiveMode === 'f9') {
        event.preventDefault();
        setMode('f5', true);
      } else if (event.key === 'Escape' && effectiveMode === 'f9') {
        event.preventDefault();
        setMode('f5', true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [effectiveMode, effectiveResonanceOpen, starMenuOpen, setMode, setResonanceOpen]);

  const effectivePitInsights: F9PitInsights | null =
    pitCache.symbol === model.symbol && pitCache.data ? pitCache.data : dh.pitInsights ?? null;
  const effectivePitLoading =
    pitCache.symbol === model.symbol ? pitLoading : Boolean(dh.pitLoading);
  const effectivePitError =
    pitCache.symbol === model.symbol && pitError ? pitError : dh.pitError || '';

  const resonanceSummary = useMemo(
    () =>
      computeSevenDimensionResonance({
        ...dh,
        pitInsights: effectivePitInsights,
      }),
    [dh, effectivePitInsights],
  );

  const symUpper = model.symbol.trim().toUpperCase();
  const starredIds = useMemo(() => {
    const set = new Set<string>();
    for (const wl of Array.isArray(watchlists) ? watchlists : []) {
      const items = Array.isArray(wl?.items) ? wl.items : [];
      if (items.some((it) => {
        const type = it?.asset_type || it?.assetType;
        return (!type || type === model.assetType) && String(it?.asset || it?.symbol || '').trim().toUpperCase() === symUpper;
      })) {
        if (wl?.id) set.add(String(wl.id));
      }
    }
    return set;
  }, [watchlists, symUpper, model.assetType]);
  const isStarred = starredIds.size > 0;
  const isF5 = effectiveMode === 'f5';
  const hasDelta = Boolean(model.change || model.changePct);
  const stampText = [model.marketStamp, model.quoteDate, model.quoteStatus].filter(Boolean).join(' · ');

  const handleAiPrompt = useCallback(
    (id: string) => {
      if (id === 'resonance') {
        setResonanceOpen(false);
        dispatchFinGPT(
          `请从基本面与经营、行业景气度、资金与筹码、政策与事件、情绪与题材、量价与技术、系统性风险七个维度，结合真实行情与财报数据对 ${model.name}（${model.symbol}）做结构化共振评估：`,
          `已带入标的：${model.name} (${model.symbol}) · 七维共振预研`,
        );
        return;
      }
      if (id === 'pit') {
        dispatchFinGPT(
          `请结合本地严格 PIT 实证仓的形态胜率、上方套牢筹码压制、双级别波段归因与当前大盘电风扇状态，对 ${model.name}（${model.symbol}）输出短/中/长三周期综合研判与仓位/止损计划：`,
          `已带入标的：${model.name} (${model.symbol}) · PIT 实证联合深研`,
        );
        return;
      }
      const hit = model.aiPrompts.find((p) => p.id === id);
      if (hit) {
        dispatchFinGPT(hit.prompt, `已带入标的：${model.name} (${model.symbol}) · ${hit.title}`);
      }
    },
    [model.aiPrompts, model.name, model.symbol, setResonanceOpen],
  );

  const handleDeepResearch = useCallback(() => {
    dispatchFinGPT(
      `请针对标的「${model.name}（${model.symbol}）」展开基本面、估值、资金流与风险深度研究：`,
      `已带入标的：${model.name} (${model.symbol})`,
    );
  }, [model.name, model.symbol]);

  const handleRefreshClick = useCallback(() => {
    if (refreshing || !model.symbol) return;
    setRefreshing(true);
    void Promise.resolve(onRefresh?.()).finally(() => {
      setRefreshing(false);
    });
  }, [refreshing, model.symbol, onRefresh]);

  const handleStarToggle = useCallback(() => {
    if (!model.symbol) return;
    if (!watchlists.length) {
      setStarBusyId('__quick__');
      void Promise.resolve(
        onToggleWatchlist?.({
          watchlistId: '',
          asset: model.symbol,
          name: model.name,
          remove: false,
        }),
      ).finally(() => setStarBusyId(''));
      return;
    }
    setStarMenuOpen((prev) => !prev);
  }, [model.symbol, model.name, watchlists.length, onToggleWatchlist]);

  const handleToggleWatchlistItem = useCallback(
    (watchlistId: string, checked: boolean) => {
      if (!model.symbol || !watchlistId || starBusyId) return;
      setStarBusyId(watchlistId);
      void Promise.resolve(
        onToggleWatchlist?.({
          watchlistId,
          asset: model.symbol,
          name: model.name,
          remove: checked,
        }),
      ).finally(() => setStarBusyId(''));
    },
    [model.symbol, model.name, starBusyId, onToggleWatchlist],
  );

  const handleCreateWatchlistSubmit = useCallback(
    (event: React.FormEvent) => {
      event.preventDefault();
      const groupName = newWatchlistName.trim();
      if (!groupName || !model.symbol || starBusyId) return;
      setStarBusyId('__create__');
      setNewWatchlistName('');
      void Promise.resolve(
        onCreateWatchlist?.({
          groupName,
          asset: model.symbol,
          name: model.name,
        }),
      ).finally(() => setStarBusyId(''));
    },
    [newWatchlistName, model.symbol, model.name, starBusyId, onCreateWatchlist],
  );

  const handleTabKeyDown = useCallback(
    (event: React.KeyboardEvent, idx: number) => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      let nextIdx = idx;
      if (event.key === 'ArrowRight') nextIdx = (idx + 1) % activeTabs.length;
      else if (event.key === 'ArrowLeft') nextIdx = (idx - 1 + activeTabs.length) % activeTabs.length;
      else if (event.key === 'Home') nextIdx = 0;
      else if (event.key === 'End') nextIdx = activeTabs.length - 1;
      const target = activeTabs[nextIdx];
      if (target) setTab(target.id);
    },
    [activeTabs, setTab],
  );

  const finPeriodOptions = useMemo<ReadonlyArray<readonly [string, string]>>(
    () => FIN_PERIOD_FILTERS.map((f) => [f.id, f.label] as const),
    [],
  );

  const renderActiveSubTab = () => {
    const errors = dh.errors || {};
    const topicLoading = dh.loadingTopic === effectiveTab;

    if (effectiveTab === 'overview') {
      return (
        <F9OverviewTab
          model={model}
          feedTab={feedTab}
          loadingNews={!dh.loadedTopics?.news && !model.recentNews.length}
          loadingAnn={!dh.loadedTopics?.announcements && !model.recentAnnouncements.length}
          onFeedTabChange={setFeedTab}
          onSelectTab={setTab}
          onAiPrompt={handleAiPrompt}
        />
      );
    }

    if (topicLoading && effectiveTab !== 'pit') {
      return (
        <div className="rwb-f9-sub">
          <StateView variant="loading" layout="table" title="正在加载专题数据" />
        </div>
      );
    }

    if (effectiveTab === 'financials') {
      const annualOnly = /\.(HK|US)$/.test(model.symbol);
      const filtered = filterFinancialRows(dh.financials, annualOnly ? 'all' : finPeriod).slice(0, 20);
      const rows = filtered.map((r) => {
        const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue);
        const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit);
        const npm = rev && np !== null ? `${((np / rev) * 100).toFixed(2)}%` : '--';
        return {
          reportDate: fmtDate(r?.REPORTDATE || r?.report_date),
          revenue: fmtReportAmount(rev, annualOnly),
          netProfit: fmtReportAmount(np, annualOnly),
          netMargin: npm,
          roe: fmtPct(r?.WEIGHTAVG_ROE ?? r?.roe),
        };
      });
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>核心财务指标{/\.(HK|US)$/.test(model.symbol) ? ` · 年报 · ${filtered[0]?.currency || '币种待核'} · 同截止日取来源排序首条，金额单位待核` : ''}</h3>
            {!annualOnly && <div className="rwb-f9-sub-head-tools">
              <TightSelect
                label="财务报告期筛选"
                value={finPeriod}
                options={finPeriodOptions}
                className="rwb-f9-period-select"
                selectDataAttr={{ 'data-f9-fin-period-select': 'true' }}
                onChange={(val) => setFinPeriod((val as F9FinPeriodId) || 'all')}
              />
            </div>}
          </div>
          {filtered.length ? (
            <>
              <div className="rwb-f9-chart-legend">
                <span>
                  <i className="is-rev" />
                  营业总收入(左轴)
                </span>
                <span>
                  <i className="is-np" />
                  {annualOnly ? '净利润' : '归母净利润'}(左轴)
                </span>
                <span>
                  <i className="is-roe" />
                  加权 ROE(右轴)
                </span>
              </div>
              <F9EChartsCanvas
                kind="financials"
                rows={Array.isArray(dh.financials) ? dh.financials : []}
                periodFilter={annualOnly ? 'all' : finPeriod}
                ariaLabel="核心财务指标趋势图"
              />
            </>
          ) : null}
          {errors.financials && !rows.length ? (
            <StatusBanner tone="warning">{errors.financials}</StatusBanner>
          ) : (
            <F9Table
              ariaLabel="核心财务指标明细"
              columns={[
                { key: 'reportDate', label: '报告期' },
                { key: 'revenue', label: '营业总收入', align: 'right' },
                { key: 'netProfit', label: annualOnly ? '净利润' : '归母净利润', align: 'right' },
                { key: 'netMargin', label: '净利率', align: 'right' },
                { key: 'roe', label: '加权 ROE', align: 'right' },
              ]}
              rows={rows}
              emptyText="暂无财务指标数据"
            />
          )}
          {annualOnly && <section key={model.symbol}>
            <h3>财务报表与指标</h3>
            <p>保留来源字段和各披露版本，金额单位待核。季度披露可能不完整。</p>
            {Object.entries({ annual: '年度', quarter: '季度' }).map(([period, label]) => (
              <div key={period}>
                {Object.entries({ income_statement: '利润表', balance_sheet: '资产负债表', cash_flow: '现金流量表', indicators: '财务指标' }).map(([dataset, title]) => {
                  const topic = `statement:${dataset}:${period}`;
                  const statement = dh.statements?.[topic];
                  const annualStatement = dh.statements?.[`statement:${dataset}:annual`];
                  const freshnessNotice = statement
                    ? buildStatementFreshnessNotice({
                        period,
                        datasetTitle: title,
                        statement,
                        annualStatement,
                        annualFinancials: Array.isArray(dh.financials) ? dh.financials : null,
                        financialsProvider: dh.financialsMeta?.provider || null,
                      })
                    : '';
                  return <details key={topic} onToggle={event => {
                    if (event.currentTarget.open && !statement) safeLoadTopic(topic, { refresh: Boolean(errors[topic]) });
                  }}>
                    <summary>{label} · {title}</summary>
                    {errors[topic] ? <StatusBanner tone="warning">{errors[topic]}，收起再展开可重试</StatusBanner> : !statement ? <p role="status">正在读取报表…</p> : <>
                      <p>{statement.provider} · {statement.rows.length} 条记录</p>
                      {freshnessNotice ? <StatusBanner tone="warning">{freshnessNotice}</StatusBanner> : null}
                      {statement.rows.map((row, i) => <details key={i}>
                        <summary>{String(row.report_period || row.period_ending || row.date || '报告期待核')} · {String(row.currency || '币种待核')} · {String(row.announcement_date || row.fiscal_period || `记录 ${i + 1}`)}</summary>
                        <div className="rwb-f9-kv-grid is-materials">
                          {Object.entries(row).filter(([, v]) => v != null && typeof v !== 'object' && v !== '').map(([field, value]) => (
                            <div className="rwb-f9-kv-row" key={field}><span className="rwb-f9-kv-k" title={field}>{field}</span><strong className="rwb-f9-kv-v">{String(value)}</strong></div>
                          ))}
                        </div>
                      </details>)}
                    </>}
                  </details>;
                })}
              </div>
            ))}
          </section>}
        </section>
      );
    }

    if (effectiveTab === 'capital') {
      const rawMargin = Array.isArray(dh.margin) ? dh.margin : [];
      const marginRows = [...rawMargin]
        .reverse()
        .slice(0, 60)
        .map((r) => {
          const buy = toNum(r?.financing_buy);
          const repay = toNum(r?.financing_repay);
          const net = buy !== null && repay !== null ? buy - repay : null;
          return {
            date: fmtDate(r?.date),
            balance: fmtAmount(r?.financing_balance),
            net: net !== null ? fmtAmount(net, true) : '--',
            buy: fmtAmount(buy),
            repay: fmtAmount(repay),
            lending: fmtShares(r?.securities_lending_volume),
          };
        });
      const loadingMoreMargin = Boolean(dh.marginLoadingMore);
      const canLoadMoreMargin = rawMargin.length > 0 && (dh.marginDaysLoaded || 58) < 365;

      const flowRows = (Array.isArray(dh.fundFlow) ? dh.fundFlow : []).slice(0, 20);
      const flowKeys = flowRows.length ? Object.keys(flowRows[0]).filter((k) => k !== 'asset').slice(0, 6) : [];
      const flowLabels: Record<string, string> = {
        date: '交易日',
        main_force_inflow: '主力净流入',
        main_net_inflow: '主力净流入',
        super_large_inflow: '超大单净流入',
        large_inflow: '大单净流入',
        medium_inflow: '中单净流入',
        small_inflow: '小单净流入',
      };

      const billboardRows = (Array.isArray(dh.billboard) ? dh.billboard : []).slice(0, 20).map((r) => ({
        date: fmtDate(r?.TRADE_DATE || r?.trade_date || r?.date),
        chg: toNum(r?.CHANGE_RATE ?? r?.change_pct) !== null ? fmtSigned(toNum(r?.CHANGE_RATE ?? r?.change_pct), '%') : '--',
        net: toNum(r?.BILLBOARD_NET_AMT ?? r?.net_amt) !== null ? fmtAmount(toNum(r?.BILLBOARD_NET_AMT ?? r?.net_amt), true) : '--',
        freeMv: toNum(r?.FREE_MARKET_CAP) !== null ? fmtAmount(toNum(r?.FREE_MARKET_CAP)) : '--',
        reason: String(r?.EXPLANATION || r?.reason || '--'),
      }));

      return (
        <>
          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>融资融券走势与明细</h3>
              {canLoadMoreMargin ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="rwb-f9-more-btn"
                  data-f9-more="margin"
                  pending={loadingMoreMargin}
                  onClick={() => void onLoadMore?.('margin')}
                >
                  {loadingMoreMargin ? '正在加载更早两融…' : '加载更早 60 日'}
                </Button>
              ) : null}
            </div>
            {rawMargin.length ? (
              <>
                <div className="rwb-f9-chart-legend">
                  <span>
                    <i className="is-lend" />
                    融券余量(左轴)
                  </span>
                  <span>
                    <i className="is-fin" />
                    融资余额(右轴)
                  </span>
                  <span className="rwb-f9-sec-meta">共 {rawMargin.length} 个交易日</span>
                </div>
                <F9EChartsCanvas kind="margin" rows={rawMargin} ariaLabel="融资融券趋势图" />
              </>
            ) : null}
            <F9Table
              ariaLabel="融资融券明细"
              columns={[
                { key: 'date', label: '交易日' },
                { key: 'balance', label: '融资余额', align: 'right' },
                { key: 'net', label: '融资净买入', align: 'right' },
                { key: 'buy', label: '当日融资买入', align: 'right' },
                { key: 'repay', label: '融资偿还', align: 'right' },
                { key: 'lending', label: '融券余量', align: 'right' },
              ]}
              rows={marginRows}
              emptyText={errors.margin || '暂无融资融券数据'}
            />
          </section>

          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>
                历史龙虎榜异动
                {billboardRows.length ? (
                  <>
                    {' '}
                    <span className="rwb-f9-sec-meta">近 {billboardRows.length} 次上榜 · 东财</span>
                  </>
                ) : null}
              </h3>
            </div>
            <F9Table
              ariaLabel="历史龙虎榜异动"
              columns={[
                { key: 'date', label: '上榜日期' },
                { key: 'chg', label: '当日涨跌幅', align: 'right' },
                { key: 'net', label: '龙虎榜净买额', align: 'right' },
                { key: 'freeMv', label: '流通市值', align: 'right' },
                { key: 'reason', label: '上榜原因' },
              ]}
              rows={billboardRows}
              emptyText={errors.billboard || '近期无龙虎榜上榜记录'}
            />
          </section>

          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>主力资金流向</h3>
            </div>
            {flowKeys.length ? (
              <F9Table
                ariaLabel="主力资金流向"
                columns={flowKeys.map((k) => ({
                  key: k,
                  label: flowLabels[k] || k,
                  align: k === 'date' ? undefined : 'right',
                }))}
                rows={flowRows.map((r) =>
                  Object.fromEntries(
                    flowKeys.map((k) => [
                      k,
                      k === 'date'
                        ? fmtDate(r?.[k])
                        : toNum(r?.[k]) !== null
                          ? fmtAmount(r?.[k], true)
                          : String(r?.[k] ?? '--'),
                    ]),
                  ),
                )}
                emptyText=""
              />
            ) : (
              <div className="rwb-f9-empty">{errors.fundFlow || '上游主力资金流向暂不可用'}</div>
            )}
          </section>
        </>
      );
    }

    if (effectiveTab === 'holders') {
      const details = (Array.isArray(dh.holdersDetails) ? dh.holdersDetails : []).slice(0, 20).map((r, i) => ({
        rank: String(r?.rank ?? i + 1),
        name: String(r?.shareholder_name || '--'),
        ratio: fmtPct(r?.share_ratio),
        qty: fmtShares(r?.holding_quantity),
        chg: r?.change_ratio != null ? fmtSigned(r.change_ratio, '%') : '--',
        cat: String(r?.holder_category || (r?.is_state_owned ? '国有法人' : '--')),
      }));
      const reportPeriod = dh.holdersDetails?.[0]?.report_period || dh.holdersSummary?.report_period || '';
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>
              前十大股东明细
              {reportPeriod ? (
                <>
                  {' '}
                  <span className="rwb-f9-sec-meta">{String(reportPeriod).slice(0, 10)}</span>
                </>
              ) : null}
            </h3>
            {!details.length ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="rwb-f9-more-btn"
                data-f9-reload="holders"
                onClick={() => safeLoadTopic('holders', { refresh: true })}
              >
                重新获取
              </Button>
            ) : null}
          </div>
          <F9Table
            ariaLabel="前十大股东明细"
            columns={[
              { key: 'rank', label: '排名' },
              { key: 'name', label: '股东名称' },
              { key: 'ratio', label: '持股比例', align: 'right' },
              { key: 'qty', label: '持股数量', align: 'right' },
              { key: 'chg', label: '较上期变动', align: 'right' },
              { key: 'cat', label: '性质' },
            ]}
            rows={details}
            emptyText={errors.holdersDetails || '暂无十大股东明细'}
          />
        </section>
      );
    }

    if (effectiveTab === 'news') {
      const items: F9ArticleItem[] = (Array.isArray(dh.news) ? dh.news : []).slice(0, 50).map((r) => ({
        title: String(r?.title || '个股资讯'),
        meta: [r?.publisher || r?.source, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
        summary: String(r?.summary || ''),
        href: safeExternalHref(r?.url || r?.href || r?.source_url),
      }));
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>个股相关资讯</h3>
            <RefreshButton
              size="sm"
              label="刷新资讯"
              data-f9-reload="news"
              onClick={() => safeLoadTopic('news', { refresh: true })}
              aria-label="刷新个股资讯"
            />
          </div>
          <F9ArticleList items={items} emptyText={errors.news || '暂无相关个股资讯'} />
          {items.length ? (
            <div className="rwb-f9-list-foot">
              已展示上游关联资讯快照全部 {items.length} 条（当前数据源单股上限）
            </div>
          ) : null}
        </section>
      );
    }

    if (effectiveTab === 'announcements') {
      const rawAnn = Array.isArray(dh.announcements) ? dh.announcements : [];
      const items: F9ArticleItem[] = rawAnn.map((r) => ({
        title: String(r?.title || '公司公告'),
        meta: [r?.publisher, fmtDate(r?.document_date || r?.notice_date || r?.published_at)]
          .filter((x) => x && x !== '--')
          .join(' · '),
        summary: String(r?.summary || ''),
        href: safeExternalHref(r?.url || r?.href),
      }));
      const loadingMore = Boolean(dh.announcementsLoadingMore);
      const hasMore = Boolean(dh.announcementsHasMore);
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>交易所公司公告</h3>
            <span className="rwb-f9-sec-meta">共 {items.length} 条</span>
          </div>
          <F9ArticleList items={items} emptyText={errors.announcements || '暂无公司公告'} />
          {items.length ? (
            <div className="rwb-f9-list-foot">
              {hasMore ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="rwb-f9-more-btn"
                  data-f9-more="announcements"
                  pending={loadingMore}
                  onClick={() => void onLoadMore?.('announcements')}
                >
                  {loadingMore ? '正在加载更多公告…' : `已加载 ${items.length} 条 · 加载更多公告`}
                </Button>
              ) : (
                `已加载全部 ${items.length} 条可用公告`
              )}
            </div>
          ) : null}
        </section>
      );
    }

    if (effectiveTab === 'holdings') {
      const raw = Array.isArray(dh.fundHoldings) ? dh.fundHoldings : [];
      const byPeriod = new Map<string, Array<Record<string, any>>>();
      for (const row of raw) {
        const p = String(row?.report_period || '最新报告期');
        if (!byPeriod.has(p)) byPeriod.set(p, []);
        byPeriod.get(p)!.push(row);
      }
      const periods = [...byPeriod.keys()].slice(0, 2);
      if (!periods.length) {
        return (
          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>基金季度重仓股明细</h3>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="rwb-f9-more-btn"
                data-f9-reload="holdings"
                onClick={() => safeLoadTopic('holdings', { refresh: true })}
              >
                重新获取
              </Button>
            </div>
            <div className="rwb-f9-empty">{errors.fundHoldings || '暂无公开重仓股数据'}</div>
          </section>
        );
      }
      return (
        <>
          {periods.map((period) => {
            const rows = (byPeriod.get(period) || []).slice(0, 20).map((r, idx) => {
              const code = pickHoldingField(r, ['股票代码', 'code']);
              const name = pickHoldingField(r, ['股票名称', 'name']) || '--';
              return {
                idx: String(idx + 1),
                code: code || '--',
                name: { text: name, href: normalizeHoldingStockHref(code) },
                weight: pickHoldingField(r, ['占净值比例', '占净值 比例', 'weight']) || '--',
                shares: pickHoldingField(r, ['持股数 （万股）', '持股数（万股）', '持股数']) || '--',
                mv:
                  pickHoldingField(r, [
                    '持仓市值 （万元）',
                    '持仓市值 （万元人民币）',
                    '持仓市值（万元）',
                    '持仓市值',
                  ]) || '--',
              };
            });
            return (
              <section key={period} className="rwb-f9-sub">
                <div className="rwb-f9-sec-head">
                  <h3>
                    季度股票重仓明细{' '}
                    <span className="rwb-f9-sec-meta">{period} · 点击股票名称直达看盘</span>
                  </h3>
                </div>
                <F9Table
                  ariaLabel={`${period}季度股票重仓明细`}
                  columns={[
                    { key: 'idx', label: '序号' },
                    { key: 'code', label: '股票代码' },
                    { key: 'name', label: '股票名称' },
                    { key: 'weight', label: '占净值比例', align: 'right' },
                    { key: 'shares', label: '持股数（万股）', align: 'right' },
                    { key: 'mv', label: '持仓市值（万元）', align: 'right' },
                  ]}
                  rows={rows}
                  emptyText="暂无公开重仓股数据"
                />
              </section>
            );
          })}
        </>
      );
    }

    if (effectiveTab === 'distributions') {
      const raw = Array.isArray(dh.fundDistributions) ? dh.fundDistributions : [];
      const rows = raw.slice(0, 30).map((r) => ({
        year: String(r?.['年份'] || '--'),
        regDate: String(r?.['权益登记日'] || '--'),
        exDate: String(r?.['除息日'] || '--'),
        amount: String(r?.['每10份分红'] || r?.distribution || '--'),
        payDate: String(r?.['分红发放日'] || '--'),
      }));
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>
              历年分红记录 <span className="rwb-f9-sec-meta">共 {rows.length} 次</span>
            </h3>
          </div>
          <F9Table
            ariaLabel="历年分红记录"
            columns={[
              { key: 'year', label: '年份' },
              { key: 'regDate', label: '权益登记日' },
              { key: 'exDate', label: '除息日' },
              { key: 'amount', label: '分红方案' },
              { key: 'payDate', label: '发放日' },
            ]}
            rows={rows}
            emptyText={errors.fundDistributions || '暂无历年分红记录'}
          />
        </section>
      );
    }

    if (effectiveTab === 'materials') {
      const type = model.assetType;
      if (type === 'fund' || type === 'etf') {
        const fRows = (Array.isArray(dh.fundProfile) ? dh.fundProfile : [])
          .map((r) => ({
            label: String(r?.field || '').trim(),
            value: String(r?.value ?? r?.original_value ?? '').trim(),
          }))
          .filter((r) => r.label && r.value);
        return (
          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>基金完整档案</h3>
            </div>
            {fRows.length ? (
              <div className="rwb-f9-kv-grid is-materials">
                {fRows.map((r) => (
                  <div key={r.label} className="rwb-f9-kv-row">
                    <span className="rwb-f9-kv-k">{r.label}</span>
                    <strong className="rwb-f9-kv-v">{r.value}</strong>
                  </div>
                ))}
              </div>
            ) : (
              <div className="rwb-f9-empty">{errors.profile || '暂无基金档案'}</div>
            )}
          </section>
        );
      }

      if (type !== 'stock') {
        const q = dh.quote || {};
        const b = type === 'index' && (dh.profile?.directoryDetails || dh.symbol?.endsWith('.HSID'))
          ? dh.profile?.directoryDetails || {}
          : dh.bondInfo || dh.profile || {};
        const klineRows = Array.isArray(dh.klineRows) ? dh.klineRows : [];
        const rows = [
          { label: '标的代码', value: dh.symbol || '--' },
          { label: '资产类别', value: ASSET_TYPE_BADGES[type] || type },
          q.name ? { label: '标的简称', value: String(q.name) } : null,
          q.market ? { label: '所属市场', value: String(q.market) } : null,
          q.currency ? { label: '计价币种', value: String(q.currency) } : null,
          q.publisher ? { label: '发布机构', value: String(q.publisher) } : null,
          type === 'index' ? model.profileRows.find(row => row.label === '行情来源') ?? null
            : dh.klineMeta?.provider ? { label: '行情来源', value: String(dh.klineMeta.provider) } : null,
          klineRows.length
            ? {
                label: '历史覆盖',
                value: `${klineRows[0].date} ~ ${klineRows[klineRows.length - 1].date}（${klineRows.length} 条）`,
              }
            : null,
          ...Object.entries(b)
            .filter(([k, val]) => val != null && String(val).trim() && k !== 'SECURITY_NAME_ABBR'
              && !(type === 'index' && ['discontinued', 'end_date', 'status'].includes(k))
              && !(type === 'index' && k === 'PUBLISHER' && q.publisher === val))
            .slice(0, 12)
            .map(([k, val]) => ({
              label: k === 'official_code' ? '官方代码' : k === 'TRADE_MARKET' ? '所属市场'
                : type === 'index' ? INDEX_PROFILE_LABELS[k] ?? k : k,
              value: type === 'index' && ['LIST_DATE', 'EXPIRE_DATE', 'INDEX_BASEPER'].includes(k)
                ? String(val).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3') : String(val),
            })),
        ].filter((item): item is { label: string; value: string } => Boolean(item));
        return (
          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>品种基础档案</h3>
            </div>
            {type === 'index' && errors.kline && <p>{errors.kline}</p>}
            {dh.indexMembers && type === 'index' && (
              <details>
                <summary>
                  {model.retired ? '历史成分' : '当前成分'} · {dh.indexMembers.length
                    ? `${errors.indexMembers ? '部分结果 · ' : ''}${dh.indexMembers.length} 项 · 国金未提供权重`
                    : errors.indexMembers || '当前来源未提供可核验的成分'}
                </summary>
                {dh.indexMembers.length === 0 ? (
                  <p>当前无法核实成分数量和权重。</p>
                ) : errors.indexMembers && <p>{errors.indexMembers}</p>}
                {dh.indexMembers.map((member) => (
                  <div className="rwb-f9-kv-row" key={member.source_asset}>
                    {member.asset ? <a href={`#/assets?view=overview&asset=${encodeURIComponent(member.asset)}&asset_type=stock`}>{member.asset}</a> : <span>{member.source_asset}</span>}
                    <strong>{member.effective_from} 纳入</strong>
                  </div>
                ))}
              </details>
            )}
            {rows.length ? (
              <div className="rwb-f9-kv-grid is-materials">
                {rows.map((r) => (
                  <div key={r.label} className="rwb-f9-kv-row">
                    <span className="rwb-f9-kv-k">{r.label}</span>
                    <strong className="rwb-f9-kv-v">{r.value}</strong>
                  </div>
                ))}
              </div>
            ) : (
              <div className="rwb-f9-empty">{errors.profile || errors.kline || '暂无品种档案'}</div>
            )}
          </section>
        );
      }

      const p = dh.profile || {};
      const rows = [
        p.ORG_NAME ? { label: '公司全称', value: String(p.ORG_NAME) } : null,
        p.SECUCODE || dh.symbol ? { label: '证券代码', value: String(p.SECUCODE || dh.symbol) } : null,
        p.TRADE_MARKET ? { label: '上市板块', value: String(p.TRADE_MARKET) } : null,
        model.profileRows.find((row) => row.label === '行情来源'),
        p.EM2016 ? { label: '东财行业', value: String(p.EM2016) } : null,
        p.INDUSTRYCSRC1 ? { label: '证监会行业', value: String(p.INDUSTRYCSRC1) } : null,
        p.CHAIRMAN ? { label: '董事长', value: String(p.CHAIRMAN) } : null,
        p.PRESIDENT ? { label: '总经理', value: String(p.PRESIDENT) } : null,
        p.SECRETARY ? { label: '董事会秘书', value: String(p.SECRETARY) } : null,
        p.EMP_NUM != null ? { label: '员工人数', value: `${Number(p.EMP_NUM).toLocaleString('zh-CN')}人` } : null,
        p.REG_CAPITAL != null ? { label: '注册资本', value: fmtAmount(Number(p.REG_CAPITAL) * 1e4) } : null,
        p.ORG_WEB ? { label: '公司官网', value: String(p.ORG_WEB) } : null,
        p.ADDRESS ? { label: '办公地址', value: String(p.ADDRESS) } : null,
      ].filter((item): item is { label: string; value: string } => Boolean(item));
      const rawOps = Array.isArray(dh.operations) ? dh.operations : [];

      return (
        <>
          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>公司完整档案</h3>
            </div>
            {rows.length > 0 && /\.(HK|US)$/.test(model.symbol) && errors.profile ? (
              <StatusBanner tone="warning">{errors.profile}</StatusBanner>
            ) : null}
            {rows.length ? (
              <div className="rwb-f9-kv-grid is-materials">
                {rows.map((r) => (
                  <div key={r.label} className="rwb-f9-kv-row">
                    <span className="rwb-f9-kv-k">{r.label}</span>
                    <strong className="rwb-f9-kv-v">{r.value}</strong>
                  </div>
                ))}
              </div>
            ) : (
              <div className="rwb-f9-empty">{errors.profile || '暂无公司档案'}</div>
            )}
          </section>

          {p.ORG_PROFILE ? (
            <section className="rwb-f9-sub">
              <div className="rwb-f9-sec-head">
                <h3>主营与公司介绍</h3>
              </div>
              <p className="rwb-f9-intro">{String(p.ORG_PROFILE)}</p>
            </section>
          ) : null}

          {rawOps.length ? (
            <section className="rwb-f9-sub">
              <div className="rwb-f9-sec-head">
                <h3>
                  经营要点与核心竞争力{' '}
                  <span className="rwb-f9-sec-meta">东财 F10 · 共 {rawOps.length} 项</span>
                </h3>
              </div>
              <div className="rwb-f9-ops-list">
                {rawOps.map((op, idx) => {
                  const cat = String(op?.KEY_CLASSIF || '经营要点').trim();
                  const kw = String(op?.KEYWORD || '').trim();
                  const isPoint = String(op?.IS_POINT || '0') === '1';
                  const content = String(op?.MAINPOINT_CONTENT || '').trim();
                  return (
                    <article key={`${cat}-${idx}`} className={`rwb-f9-ops-card${isPoint ? ' is-key' : ''}`}>
                      <header className="rwb-f9-ops-head">
                        <span className="rwb-f9-ops-cat">{cat}</span>
                        {kw && kw !== cat ? <strong className="rwb-f9-ops-kw">{kw}</strong> : null}
                        {isPoint ? <Badge tone="info">核心亮点</Badge> : null}
                      </header>
                      <p className="rwb-f9-ops-body">{content}</p>
                    </article>
                  );
                })}
              </div>
            </section>
          ) : null}
        </>
      );
    }

    if (effectiveTab === 'research') {
      const exp = dh.consensusExpect && typeof dh.consensusExpect === 'object' ? dh.consensusExpect : null;
      const quiet = Boolean(dh.consensusQuietHours);
      const klineLast = Array.isArray(dh.klineRows) && dh.klineRows.length ? dh.klineRows[dh.klineRows.length - 1] : null;
      const livePx = toNum(dh.quote?.close ?? dh.quote?.price ?? klineLast?.close ?? exp?.price);
      const ratingCodeMap: Record<number, string> = { 1: '买入', 2: '增持', 3: '中性', 4: '减持', 5: '卖出' };

      const epsMap = exp?.eps_consensus && typeof exp.eps_consensus === 'object' ? exp.eps_consensus : {};
      const profMap = exp?.profit_consensus && typeof exp.profit_consensus === 'object' ? exp.profit_consensus : {};
      const years = [...new Set([...Object.keys(epsMap), ...Object.keys(profMap)])]
        .filter((y) => /^\d{4}$/.test(y))
        .sort()
        .slice(-4);
      const curYear = new Date().getFullYear();
      const targetPx = toNum(exp?.target_price);
      const upside = toNum(exp?.target_upside_pct);
      const rCode = toNum(exp?.rating_code);
      const rScore = toNum(exp?.rating_score);
      const fmtConsProfit = (val: unknown) => {
        const n = toNum(val);
        if (n === null) return '--';
        return Math.abs(n) < 1e5 ? `${Math.abs(n) >= 100 ? n.toFixed(1) : n.toFixed(2)}亿` : fmtAmount(n);
      };
      const consKpis = exp
        ? [
            { k: '一致目标价', v: targetPx !== null ? targetPx.toFixed(2) : '--', tone: 'flat' as const },
            {
              k: '目标空间',
              v: upside !== null ? `${upside > 0 ? '+' : ''}${upside.toFixed(2)}%` : '--',
              tone: upside !== null ? (upside > 0 ? ('up' as const) : upside < 0 ? ('down' as const) : ('flat' as const)) : ('flat' as const),
            },
            {
              k: '综合评级',
              v: (rCode !== null && ratingCodeMap[rCode]) || (rScore !== null ? `${rScore.toFixed(2)}分` : '--'),
              tone: 'flat' as const,
            },
            { k: '统计日期', v: String(exp.calc_date || '--').slice(0, 10), tone: 'flat' as const },
          ]
        : [];
      const forecastRows = years.map((y) => {
        const eps = toNum(epsMap[y]);
        const pe = livePx !== null && eps !== null && eps > 0 ? `${(livePx / eps).toFixed(2)}x` : '--';
        return {
          year: Number(y) >= curYear ? `${y}E` : y,
          eps: eps !== null ? eps.toFixed(2) : '--',
          profit: fmtConsProfit(profMap[y]),
          pe,
        };
      });

      const ratingRows = (Array.isArray(dh.consensusRating) ? dh.consensusRating : []).slice(0, 12).map((r) => ({
        date: fmtDate(r?.published_at),
        org: String(r?.org || '--'),
        rating: String(r?.rating || '--'),
        target: toNum(r?.target_price) !== null ? Number(r.target_price).toFixed(2) : '--',
        title: String(r?.title || '--'),
      }));

      const reportItems: F9ArticleItem[] = (Array.isArray(dh.research) ? dh.research : []).map((r) => ({
        title: String(r?.title || '机构研报'),
        meta: [
          r?.org_name || r?.institution || r?.publisher || r?.org,
          r?.rating,
          fmtDate(r?.published_at || r?.publish_date || r?.document_date),
        ]
          .filter((x) => x && x !== '--')
          .join(' · '),
        summary: String(r?.summary || r?.abstract || ''),
        href: safeExternalHref(r?.url || r?.href || r?.pdf_url),
      }));
      const daysLoaded = dh.researchDaysLoaded || 60;
      const loadingMore = Boolean(dh.researchLoadingMore);
      const canLoadMore = daysLoaded < 360;

      const investorItems: F9ArticleItem[] = (Array.isArray(dh.consensusInvestor) ? dh.consensusInvestor : [])
        .slice(0, 8)
        .map((r) => ({
          title: String(r?.title || '机构调研纪要'),
          meta: [r?.org || r?.authors, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
          summary: String(r?.summary || ''),
          href: safeExternalHref(r?.url),
        }));
      const interItems: F9ArticleItem[] = (Array.isArray(dh.consensusInteraction) ? dh.consensusInteraction : [])
        .slice(0, 8)
        .map((r) => ({
          title: String(r?.title || '投资者互动问答'),
          meta: [r?.org, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
          summary: String(r?.summary || ''),
          href: safeExternalHref(r?.url),
        }));

      return (
        <>
          {exp ? (
            <section className="rwb-f9-sub">
              <div className="rwb-f9-sec-head">
                <h3>
                  卖方一致预期与盈利预测 <span className="rwb-f9-sec-meta">知丘一致预期</span>
                </h3>
              </div>
              <div className="rwb-f9-cons-kpis">
                {consKpis.map((item) => (
                  <div key={item.k} className="rwb-f9-cons-kpi">
                    <span className="rwb-f9-kv-k">{item.k}</span>
                    <strong className={`rwb-f9-kv-v${item.tone !== 'flat' ? ` tone-${item.tone}` : ''}`}>
                      {item.v}
                    </strong>
                  </div>
                ))}
              </div>
              {forecastRows.length ? (
                <F9Table
                  ariaLabel="分年度盈利预测"
                  columns={[
                    { key: 'year', label: '预测年度' },
                    { key: 'eps', label: '一致预测 EPS（元）', align: 'right' },
                    { key: 'profit', label: '一致预测归母净利', align: 'right' },
                    { key: 'pe', label: '隐含预测 PE', align: 'right' },
                  ]}
                  rows={forecastRows}
                  emptyText="暂无分年度盈利预测"
                />
              ) : null}
            </section>
          ) : quiet ? (
            <section className="rwb-f9-sub">
              <div className="rwb-f9-sec-head">
                <h3>
                  卖方一致预期与机构调研 <span className="rwb-f9-sec-meta">知丘数据源</span>
                </h3>
              </div>
              <StatusBanner tone="info">
                知丘数据源当前处于夜间静默时段（quiet_hours），白天交易与研究时段将自动同步一致预期、券商评级、机构调研纪要与互动易问答；下方机构研报已自动切换兜底源展示。
              </StatusBanner>
            </section>
          ) : null}

          {ratingRows.length ? (
            <section className="rwb-f9-sub">
              <div className="rwb-f9-sec-head">
                <h3>
                  券商评级与目标价 <span className="rwb-f9-sec-meta">近 {ratingRows.length} 条</span>
                </h3>
              </div>
              <F9Table
                ariaLabel="券商评级与目标价"
                columns={[
                  { key: 'date', label: '日期' },
                  { key: 'org', label: '机构' },
                  { key: 'rating', label: '评级' },
                  { key: 'target', label: '目标价', align: 'right' },
                  { key: 'title', label: '报告标题' },
                ]}
                rows={ratingRows}
                emptyText="暂无评级变动记录"
              />
            </section>
          ) : null}

          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>
                机构研报汇总{' '}
                <span className="rwb-f9-sec-meta">
                  近 {daysLoaded} 日 · 共 {reportItems.length} 篇
                </span>
              </h3>
              {canLoadMore ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="rwb-f9-more-btn"
                  data-f9-more="research"
                  pending={loadingMore}
                  onClick={() => void onLoadMore?.('research')}
                >
                  {loadingMore ? '正在加载更早研报…' : '加载更早 30 日研报'}
                </Button>
              ) : null}
            </div>
            <F9ArticleList
              items={reportItems}
              emptyText={errors.research || `近 ${daysLoaded} 日暂无机构研报记录`}
            />
            <div className="rwb-f9-list-foot">
              {canLoadMore ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="rwb-f9-more-btn"
                  data-f9-more="research"
                  pending={loadingMore}
                  onClick={() => void onLoadMore?.('research')}
                >
                  {loadingMore
                    ? '正在加载更早研报…'
                    : `已查近 ${daysLoaded} 日共 ${reportItems.length} 篇 · 加载更早 30 日研报`}
                </Button>
              ) : (
                `已查近 ${daysLoaded} 日全部 ${reportItems.length} 篇研报`
              )}
            </div>
          </section>

          {investorItems.length || interItems.length ? (
            <div className="rwb-f9-cons-split">
              <section className="rwb-f9-sub">
                <div className="rwb-f9-sec-head">
                  <h3>
                    机构调研纪要 <span className="rwb-f9-sec-meta">{investorItems.length} 条</span>
                  </h3>
                </div>
                <F9ArticleList items={investorItems} emptyText="暂无机构调研纪要" />
              </section>
              <section className="rwb-f9-sub">
                <div className="rwb-f9-sec-head">
                  <h3>
                    互动易问答 <span className="rwb-f9-sec-meta">{interItems.length} 条</span>
                  </h3>
                </div>
                <F9ArticleList items={interItems} emptyText="暂无互动易问答" />
              </section>
            </div>
          ) : null}
        </>
      );
    }

    if (effectiveTab === 'pit') {
      return (
        <F9PitTab
          pitData={effectivePitInsights}
          loading={effectivePitLoading}
          error={effectivePitError}
          symbol={model.symbol}
          onReload={() => loadPitInsights(model.symbol, { force: true })}
          onAiPit={() => handleAiPrompt('pit')}
        />
      );
    }

    return null;
  };

  const resonancePillText =
    resonanceSummary.composite !== null
      ? `综合分 ${resonanceSummary.composite} · ${resonanceSummary.label}（已量化 ${resonanceSummary.scoredCount}/${resonanceSummary.totalCount} 维）`
      : '数据同步中 · 综合分 --';

  return (
    <div
      className={`rwb-f9-react-root${effectiveMode === 'f9' ? ' is-f9-open' : ''}`}
      data-rwb-react-f9="true"
      data-f9-mode-state={effectiveMode}
      data-f9-active-tab={effectiveTab}
    >
      <header
        ref={barRef}
        id="rwb-asset-pinned-bar"
        className="rwb-f9-topbar rwb-asset-pinned-bar is-inline-flow"
        aria-label="标的固定信息与视图切换栏"
      >
        <div className="rwb-f9-identity">
          {model.assetTypeBadge ? (
            <Badge tone="neutral" className="rwb-f9-type-pill">
              {model.assetTypeBadge}
            </Badge>
          ) : null}
          <strong className="rwb-f9-name">{model.name}</strong>
          <span className="rwb-f9-code">{model.symbol}</span>
          <strong className={`rwb-f9-price${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}`}>
            {model.price}
          </strong>
          {hasDelta ? (
            <span className={`rwb-f9-delta${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}`}>
              {model.change} {model.changePct}
            </span>
          ) : null}
          {stampText ? <span className="rwb-f9-stamp">{stampText}</span> : null}
        </div>

        <div className="rwb-f9-actions">
          <div className="rwb-f9-mode-switch" role="group" aria-label="看盘与深度资料切换">
            <button
              type="button"
              className={`rwb-f9-mode-btn${isF5 ? ' is-active' : ''}`}
              data-f9-mode="f5"
              aria-pressed={isF5}
              data-tooltip="F5 看盘模式（快捷键 F5）"
              onClick={() => setMode('f5', true)}
            >
              F5 看盘
            </button>
            <button
              type="button"
              className={`rwb-f9-mode-btn${!isF5 ? ' is-active' : ''}`}
              data-f9-mode="f9"
              aria-pressed={!isF5}
              data-tooltip="F9 深度资料（快捷键 F9）"
              onClick={() => setMode('f9', false)}
            >
              F9 资料
            </button>
          </div>

          {(!model.assetType || model.assetType === 'stock') && !/\.(HK|US)$/.test(model.symbol) ? (
            <button
              type="button"
              className={`rwb-f9-star-btn${effectiveResonanceOpen ? ' is-res-active' : ''}`}
              data-f9-resonance-open=""
              aria-expanded={effectiveResonanceOpen}
              aria-haspopup="dialog"
              data-tooltip="查看七维共振量化评估"
              onClick={() => {
                setStarMenuOpen(false);
                setResonanceOpen(!effectiveResonanceOpen);
              }}
            >
              七维共振
            </button>
          ) : null}

          <div className="rwb-f9-star-wrap" ref={starWrapRef}>
            <button
              type="button"
              className={`rwb-f9-star-btn${isStarred ? ' is-starred' : ''}`}
              data-f9-star-toggle=""
              aria-expanded={starMenuOpen}
              aria-haspopup="menu"
              data-tooltip={isStarred ? '管理所在自选板块' : '加入自选板块'}
              disabled={!model.symbol}
              onClick={handleStarToggle}
            >
              <span>{isStarred ? '★ 已自选' : '☆ 加自选'}</span>
            </button>

            {starMenuOpen ? (
              <div className="rwb-f9-star-pop" role="menu" aria-label="选择自选板块">
                <div className="rwb-f9-star-pop-head">加入自选板块</div>
                <div className="rwb-f9-star-pop-list">
                  {watchlists.length ? (
                    watchlists.map((wl) => {
                      const id = String(wl?.id || '');
                      const checked = starredIds.has(id);
                      const count = Array.isArray(wl?.items) ? wl.items.length : 0;
                      const busy = starBusyId === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          role="menuitemcheckbox"
                          aria-checked={checked}
                          className={`rwb-f9-star-item${checked ? ' is-checked' : ''}`}
                          data-f9-wl-id={id}
                          data-f9-wl-checked={checked ? '1' : '0'}
                          disabled={busy}
                          onClick={() => handleToggleWatchlistItem(id, checked)}
                        >
                          <span className="rwb-f9-star-chk" aria-hidden="true">
                            {checked ? <ShellIcon name="check" /> : null}
                          </span>
                          <span className="rwb-f9-star-name">{wl?.name || '自选板块'}</span>
                          <span className="rwb-f9-star-cnt">{count}</span>
                        </button>
                      );
                    })
                  ) : (
                    <div className="rwb-f9-empty">暂无板块，下方输入名称新建</div>
                  )}
                </div>
                <form
                  className="rwb-f9-star-create"
                  data-f9-wl-create=""
                  onSubmit={handleCreateWatchlistSubmit}
                >
                  <input
                    type="text"
                    name="watchlist_name"
                    maxLength={80}
                    value={newWatchlistName}
                    onChange={(e) => setNewWatchlistName(e.currentTarget.value)}
                    placeholder="+ 新建板块并加入，回车确认"
                    aria-label="新建板块并加入当前股票"
                    autoComplete="off"
                    disabled={Boolean(starBusyId)}
                  />
                </form>
              </div>
            ) : null}
          </div>

          <Button
            type="button"
            variant="primary"
            size="sm"
            className="rwb-f9-deep-btn"
            data-f9-deep=""
            onClick={handleDeepResearch}
          >
            发起深研
          </Button>

          <RefreshButton
            iconOnly
            size="sm"
            className="rwb-f9-refresh-btn"
            loading={refreshing}
            disabled={!model.symbol}
            data-f9-refresh=""
            aria-label="刷新标的实时数据"
            title="刷新标的实时数据"
            onClick={handleRefreshClick}
          />
        </div>
      </header>

      {effectiveMode === 'f9' ? (
        <section
          id="rwb-asset-f9-layer"
          className="rwb-f9-layer"
          aria-label="F9 深度资料工作台"
          style={
            layerBox
              ? {
                  top: `${layerBox.top}px`,
                  left: `${layerBox.left}px`,
                  width: `${layerBox.width}px`,
                  height: `${layerBox.height}px`,
                }
              : undefined
          }
        >
          <nav className="rwb-f9-tabs" role="tablist" aria-label="F9 深度资料专题">
            {activeTabs.map((t, idx) => {
              const badge = model.badges[t.id];
              const isSelected = effectiveTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  className={`rwb-f9-tab${isSelected ? ' is-active' : ''}`}
                  data-f9-tab={t.id}
                  aria-selected={isSelected}
                  tabIndex={isSelected ? 0 : -1}
                  onClick={() => setTab(t.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                >
                  <span>{t.label}</span>
                  {badge ? <em className="rwb-f9-badge">{badge}</em> : null}
                </button>
              );
            })}
          </nav>

          <div ref={bodyRef} className="rwb-f9-body">
            {renderActiveSubTab()}
          </div>
        </section>
      ) : null}

      <GlassModal
        open={effectiveResonanceOpen}
        onClose={() => setResonanceOpen(false)}
        title="七维共振量化评分"
        size="lg"
        className="rwb-f9-res-modal"
      >
        {effectiveResonanceOpen ? (
          <>
            <div className="rwb-f9-res-modal-bar">
              <div className="rwb-f9-res-summary">
                <span className="rwb-f9-code">
                  {model.name} {model.symbol}
                </span>
                <Badge
                  tone={
                    resonanceSummary.tone === 'up'
                      ? 'success'
                      : resonanceSummary.tone === 'down'
                        ? 'danger'
                        : 'neutral'
                  }
                >
                  {resonancePillText}
                </Badge>
              </div>
              <Button
                type="button"
                variant="primary"
                size="sm"
                className="rwb-f9-deep-btn"
                data-f9-ai="resonance"
                onClick={() => handleAiPrompt('resonance')}
              >
                <span>AI 七维深研</span>
                <ShellIcon name="externalLink" />
              </Button>
            </div>
            <F9ResonanceGrid
              res={resonanceSummary}
              onJumpTab={(targetTab) => {
                setResonanceOpen(false);
                setMode('f9', false);
                setTab(targetTab);
              }}
            />
          </>
        ) : null}
      </GlassModal>
    </div>
  );
}
