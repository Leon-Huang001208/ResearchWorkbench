import React, { memo, useMemo, useState } from 'react';
import {
  CompactPulse,
  CompactStatus,
  EmptyAction,
  HoldingBadge,
  HubSkeleton,
  ScopePills,
  WatchlistStarBtn,
} from './MarketDashboardView';
import {
  AnyRow,
  cleanSecurityName,
  computeRankingPanels,
  computeSquarifiedTreemap,
  filterQuotesByScope,
  fmtMoney,
  fmtPrice,
  fmtSignedPct,
  heatBucket,
  isStName,
  matchSymbolRecord,
  normalizeSymbol,
  toNum,
  toneOf,
} from './market-metrics';

export interface MarketRankingViewProps {
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  livePollingActive: boolean;
  lastUpdatedAt: string;
  previousSessionDate?: string;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
  onOpenRecap: () => void;
  onOpenBriefPush?: () => void;
}

export const MarketRankingView = memo(function MarketRankingView({
  allQuotes,
  limitUpRows,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  livePollingActive,
  lastUpdatedAt,
  previousSessionDate,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
  onOpenRecap,
  onOpenBriefPush,
}: MarketRankingViewProps) {
  const [mode, setMode] = useState<'grid' | 'heatmap'>('grid');
  const [scope, setScope] = useState('all');
  const [excludeSt, setExcludeSt] = useState(true);
  const [expandId, setExpandId] = useState('');
  const [sizeBy, setSizeBy] = useState<'total_market_cap' | 'amount'>('total_market_cap');
  const [colorBy, setColorBy] = useState<'change_pct' | 'change_5m_pct' | 'change_60d_pct'>('change_pct');
  const [limit, setLimit] = useState<40 | 80 | 120>(80);

  const panels10 = useMemo(
    () => (mode === 'grid' && !expandId && allQuotes.length ? computeRankingPanels(allQuotes, { scope, excludeSt, limit: 10 }) : []),
    [allQuotes, mode, expandId, scope, excludeSt],
  );
  const expandedPanel = useMemo(() => {
    if (mode !== 'grid' || !expandId || !allQuotes.length) return null;
    const panels50 = computeRankingPanels(allQuotes, { scope, excludeSt, limit: 50 });
    return panels50.find((p) => p.id === expandId) || panels50[0] || null;
  }, [allQuotes, mode, expandId, scope, excludeSt]);

  const stockTreemapRects = useMemo(() => {
    if (mode !== 'heatmap' || !allQuotes.length) return [];
    const scoped = filterQuotesByScope(allQuotes, scope);
    const items = scoped
      .filter((r) => {
        if (!r || typeof r !== 'object') return false;
        const st = String(r.trade_status || '').toLowerCase();
        if (st === 'suspended' || st === 'unlisted' || st === 'delisted') return false;
        const w = toNum(r[sizeBy]);
        if (w === null || w <= 0) return false;
        if (excludeSt && isStName(r.name || '')) return false;
        return toNum(r[colorBy]) !== null;
      })
      .map((r) => ({
        symbol: normalizeSymbol(r),
        name: cleanSecurityName(r.name || r.asset || ''),
        price: toNum(r.price),
        metric: toNum(r[colorBy]),
        amount: toNum(r.amount),
        mv: toNum(r.total_market_cap),
        weight: toNum(r[sizeBy]) || 0,
      }))
      .sort((a, b) => b.weight - a.weight)
      .slice(0, limit);
    const vw = 340;
    const vh = 160;
    return computeSquarifiedTreemap(items, vw, vh).map((r) => ({
      ...r,
      xp: (r.x / vw) * 100,
      yp: (r.y / vh) * 100,
      wp: (r.w / vw) * 100,
      hp: (r.h / vh) * 100,
    }));
  }, [allQuotes, mode, scope, excludeSt, sizeBy, colorBy, limit]);

  const heatmapSiblings = useMemo(
    () => stockTreemapRects.map((r) => ({ symbol: r.symbol, name: r.name })),
    [stockTreemapRects],
  );
  const maxAbs = colorBy === 'change_60d_pct' ? 60 : colorBy === 'change_5m_pct' ? 3 : 8;

  return (
    <section className="rwb-mkt-card is-ranking-shell">
      <div className="rwb-mkt-rank-toolbar is-sticky-bar">
        <div className="rwb-mkt-rank-tb-left">
          <ScopePills activeScope={scope} onChange={setScope} attrName="ranking" />
          <CompactPulse allQuotes={allQuotes} limitUpRows={limitUpRows} />
        </div>
        <div className="rwb-mkt-controls">
          <div className="rwb-mkt-seg" role="group" aria-label="视图模式">
            <button
              type="button"
              className={`rwb-mkt-seg-btn${mode === 'grid' ? ' is-active' : ''}`}
              data-mkt-ranking-mode="grid"
              onClick={() => {
                setMode('grid');
                setExpandId('');
              }}
            >
              九宫格
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${mode === 'heatmap' ? ' is-active' : ''}`}
              data-mkt-ranking-mode="heatmap"
              onClick={() => {
                setMode('heatmap');
                setExpandId('');
              }}
            >
              热图
            </button>
          </div>
          <label className="rwb-toggle rwb-mkt-toggle" data-tooltip="剔除 ST 与 *ST 风险警示股">
            <span className="rwb-toggle-control">
              <input
                type="checkbox"
                role="switch"
                aria-checked={excludeSt}
                data-mkt-ranking-nost=""
                checked={excludeSt}
                onChange={(ev) => setExcludeSt(ev.target.checked)}
              />
              <span className="rwb-toggle-track" aria-hidden="true">
                <span className="rwb-toggle-thumb" />
              </span>
            </span>
            <span className="rwb-toggle-copy">
              <span className="rwb-toggle-label">去ST</span>
            </span>
          </label>
          <span className="rwb-mkt-vsep" aria-hidden="true" />
          <CompactStatus
            activeView="ranking"
            loading={loading}
            livePollingActive={livePollingActive}
            lastUpdatedAt={lastUpdatedAt}
            previousSessionDate={previousSessionDate}
            onRefresh={onRefresh}
            onOpenRecap={onOpenRecap}
            onOpenBriefPush={onOpenBriefPush}
          />
        </div>
      </div>

      <div className="rwb-mkt-rank-content">
        {!allQuotes.length ? (
          loading ? (
            <HubSkeleton kind="grid9" />
          ) : (
            <EmptyAction text="暂无全市场行情数据" onAction={onRefresh} />
          )
        ) : mode === 'heatmap' ? (
          <>
            <div className="rwb-mkt-hm-toolbar">
              <div className="rwb-mkt-seg" role="group" aria-label="热图面积">
                <button type="button" className={`rwb-mkt-seg-btn${sizeBy === 'total_market_cap' ? ' is-active' : ''}`} onClick={() => setSizeBy('total_market_cap')}>
                  总市值
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${sizeBy === 'amount' ? ' is-active' : ''}`} onClick={() => setSizeBy('amount')}>
                  成交额
                </button>
              </div>
              <div className="rwb-mkt-seg" role="group" aria-label="热图口径">
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_pct')}>
                  当日
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_5m_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_5m_pct')}>
                  5分钟
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_60d_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_60d_pct')}>
                  60日
                </button>
              </div>
              <div className="rwb-mkt-seg" role="group" aria-label="显示数量">
                {([40, 80, 120] as const).map((n) => (
                  <button key={n} type="button" className={`rwb-mkt-seg-btn${limit === n ? ' is-active' : ''}`} onClick={() => setLimit(n)}>
                    {n}
                  </button>
                ))}
              </div>
              <div className="rwb-mkt-hm-legend" aria-label="涨跌幅热力色阶">
                <span className="tone-down is-heat-4">-5%</span>
                <span className="tone-down is-heat-3">-3%</span>
                <span className="tone-down is-heat-2">-1%</span>
                <span className="is-heat-0">0%</span>
                <span className="tone-up is-heat-2">+1%</span>
                <span className="tone-up is-heat-3">+3%</span>
                <span className="tone-up is-heat-4">+5%</span>
              </div>
            </div>
            {stockTreemapRects.length ? (
              <div className="rwb-mkt-treemap is-tall" role="region" aria-label="全市场个股面积加权热力图">
                {stockTreemapRects.map((r) => {
                  const tone = toneOf(r.metric);
                  const bucket = heatBucket(r.metric, maxAbs);
                  const compact = r.wp < 7.5 || r.hp < 9;
                  const tiny = r.wp < 4.5 || r.hp < 5.5;
                  const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                  return (
                    <button
                      key={r.symbol}
                      type="button"
                      className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}${isHolding ? ' is-holding' : ''}`}
                      data-mkt-preview={r.symbol}
                      style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
                      data-tooltip={`${r.name} (${r.symbol})${isHolding ? ' · 持仓' : ''} · 现价 ${fmtPrice(r.price)} · ${fmtSignedPct(r.metric)} · 成交 ${fmtMoney(r.amount)} · 总值 ${fmtMoney(r.mv)}`}
                      onClick={() => onOpenPreview(r.symbol, r.name, heatmapSiblings)}
                    >
                      <span className="rwb-mkt-tm-name">{r.name}</span>
                      <strong className="rwb-mkt-tm-pct">{fmtSignedPct(r.metric, 1)}</strong>
                      {!compact ? <span className="rwb-mkt-tm-sub">{fmtMoney(sizeBy === 'amount' ? r.amount : r.mv)}</span> : null}
                    </button>
                  );
                })}
              </div>
            ) : (
              <EmptyAction text="当前筛选暂无满足条件个股" onAction={onRefresh} />
            )}
          </>
        ) : expandedPanel ? (
          <>
            <div className="rwb-mkt-expand-bar">
              <button type="button" className="rwb-mkt-back-btn" data-mkt-rank-expand="" onClick={() => setExpandId('')}>
                ← 九宫格
              </button>
              <strong>
                {expandedPanel.title} · Top {expandedPanel.rows.length}
              </strong>
            </div>
            <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label={`${expandedPanel.title}排行表`}>
              <table className="rwb-mkt-table">
                <thead>
                  <tr>
                    <th scope="col" className="is-num">#</th>
                    <th scope="col">标的</th>
                    <th scope="col" className="is-num">现价</th>
                    <th scope="col" className="is-num">涨幅</th>
                    <th scope="col" className="is-num">5分钟</th>
                    <th scope="col" className="is-num">换手</th>
                    <th scope="col" className="is-num">成交额</th>
                    <th scope="col" className="is-num">振幅</th>
                    <th scope="col" className="is-num">量比</th>
                    <th scope="col" className="is-num">60日</th>
                    <th scope="col" className="is-num">总值</th>
                  </tr>
                </thead>
                <tbody>
                  {expandedPanel.rows.map((r, i) => {
                    const sibs = expandedPanel.rows.map((x) => ({ symbol: x.symbol, name: x.name }));
                    const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                    return (
                      <tr key={r.symbol} className={previewSymbol === r.symbol ? 'is-selected' : undefined}>
                        <td className="is-num">
                          <span className={`rwb-mkt-r9-i${i < 3 ? ' is-top' : ''}`}>{i + 1}</span>
                        </td>
                        <td>
                          <span className="rwb-mkt-cell-ops">
                            <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                            <button type="button" className="rwb-mkt-stock-btn" data-mkt-preview={r.symbol} onClick={() => onOpenPreview(r.symbol, r.name, sibs)}>
                              <strong>{r.name}</strong>
                              {isHolding ? <HoldingBadge /> : null}
                              <small>{r.symbol}</small>
                            </button>
                          </span>
                        </td>
                        <td className={`is-num tone-${toneOf(r.changePct)}`}>{fmtPrice(r.price)}</td>
                        <td className={`is-num tone-${toneOf(r.changePct)}`}><strong>{fmtSignedPct(r.changePct)}</strong></td>
                        <td className={`is-num tone-${toneOf(r.change5mPct)}`}>{fmtSignedPct(r.change5mPct)}</td>
                        <td className="is-num">{r.turnoverPct !== null ? `${r.turnoverPct.toFixed(2)}%` : '—'}</td>
                        <td className="is-num">{fmtMoney(r.amount)}</td>
                        <td className="is-num">{r.amplitudePct !== null ? `${r.amplitudePct.toFixed(2)}%` : '—'}</td>
                        <td className="is-num">{r.volumeRatio !== null ? r.volumeRatio.toFixed(2) : '—'}</td>
                        <td className={`is-num tone-${toneOf(r.change60dPct)}`}>{fmtSignedPct(r.change60dPct)}</td>
                        <td className="is-num">{fmtMoney(r.totalMv)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <div className="rwb-mkt-rank9-grid">
            {panels10.map((panel) => {
              const sibs = panel.rows.map((x) => ({ symbol: x.symbol, name: x.name }));
              return (
                <article key={panel.id} className="rwb-mkt-rank9-panel" data-mkt-rank-panel={panel.id}>
                  <header className="rwb-mkt-rank9-head">
                    <div className="rwb-mkt-rank9-head-left">
                      <h3>{panel.title}</h3>
                      <button
                        type="button"
                        className="rwb-mkt-rank9-more"
                        data-mkt-rank-expand={panel.id}
                        data-tooltip={`展开 ${panel.title} Top 50`}
                        aria-label={`展开 ${panel.title} Top 50`}
                        onClick={() => setExpandId(panel.id)}
                      >
                        <span>Top 50</span>›
                      </button>
                    </div>
                    <div className={`rwb-mkt-rank9-cols${panel.showPct ? ' has-pct' : ''}`} aria-hidden="true">
                      <span>现价</span>
                      {panel.showPct ? <span>涨幅</span> : null}
                      <span>{panel.colLabel || panel.title}</span>
                    </div>
                  </header>
                  <div className="rwb-mkt-rank9-rows">
                    {panel.rows.length ? (
                      panel.rows.map((r, i) => {
                        const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                        return (
                          <div key={r.symbol} className={`rwb-mkt-rank9-row${previewSymbol === r.symbol ? ' is-active' : ''}`}>
                            <span className={`rwb-mkt-r9-i${i < 3 ? ' is-top' : ''}`}>{i + 1}</span>
                            <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                            <button
                              type="button"
                              className={`rwb-mkt-r9-trigger${panel.showPct ? ' has-pct' : ''}`}
                              data-mkt-preview={r.symbol}
                              onClick={() => onOpenPreview(r.symbol, r.name, sibs)}
                            >
                              <span className="rwb-mkt-r9-code">{r.symbol}</span>
                              <span className="rwb-mkt-r9-name" data-tooltip={`${r.name} · ${r.symbol}`}>
                                {r.name}
                                {isHolding ? <HoldingBadge /> : null}
                              </span>
                              <span className={`rwb-mkt-r9-px tone-${toneOf(r.changePct)}`}>{fmtPrice(r.price)}</span>
                              {panel.showPct ? <span className={`rwb-mkt-r9-chg tone-${toneOf(r.changePct)}`}>{fmtSignedPct(r.changePct, 1)}</span> : null}
                              <strong className={`rwb-mkt-r9-val tone-${r.metricTone}`}>
                                <i className={`rwb-mkt-r9-bar is-${r.metricTone}`} style={{ width: `${r.relPct}%` }} />
                                <span>{r.metricText}</span>
                              </strong>
                            </button>
                          </div>
                        );
                      })
                    ) : (
                      <div className="rwb-mkt-rank9-empty">无异动</div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
});
