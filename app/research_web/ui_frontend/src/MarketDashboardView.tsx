import React, { memo, useMemo, useState } from 'react';
import { RefreshButton, TightSelect } from './components';
import { ShellIcon } from './icons';
import {
  AnyRow,
  CROSS_ASSET_ETFS,
  MARKET_GROUP_META,
  SCALE_BAROMETER_INDICES,
  SCOPE_OPTIONS,
  assetHref,
  beijingTodayYmd,
  cleanSecurityName,
  computeMarketBreadth,
  computeTurnoverComparison,
  extractCode6,
  filterQuotesByScope,
  fmtMoney,
  fmtPrice,
  fmtSignedNum,
  fmtSignedPct,
  indexTargetHref,
  matchSymbolRecord,
  normalizeIndexSeries,
  normalizeSymbol,
  toNum,
  toneOf,
} from './market-metrics';
import { sanitizeHref } from './workspace-utils';
import type { MarketHubView, PitCockpitOverviewData } from './workspace-types';

const PIT_REGIME_LABELS_ZH: Record<string, string> = {
  bull_main_wave: '主升浪',
  bull: '主升浪',
  rebound_rotation: '反弹轮动',
  range_chop: '箱体震荡',
  sideways_rotation: '箱体震荡',
  range: '箱体震荡',
  bubble_overheat: '泡沫过热',
  bear_defensive: '熊市防御',
  bear: '熊市防御',
};

function formatSoilLabel(raw: string): string {
  const key = raw.trim().toLowerCase();
  return PIT_REGIME_LABELS_ZH[key] || raw.trim();
}

function resolveSoilTone(label: string): 'up' | 'down' | 'warn' | 'flat' {
  if (/主升|bull_main_wave|^bull$/i.test(label)) return 'up';
  if (/防御|收缩|退潮|bear_defensive|^bear$/i.test(label)) return 'down';
  if (/过热|bubble_overheat/i.test(label)) return 'warn';
  return 'flat';
}

export function PitSoilBadge({ pitOverview }: { pitOverview?: PitCockpitOverviewData | null }) {
  if (!pitOverview?.available) return null;
  const state = pitOverview.market_state;
  const rawRegime = String(state?.regime_label || '').trim();
  if (!rawRegime) return null;
  const regime = formatSoilLabel(rawRegime);
  const asOf = String(state?.as_of_date || '').slice(5, 10);
  const headline = String(pitOverview.allocation?.regime_headline || '').trim();
  const equityPct = pitOverview.allocation?.asset_bar?.equity_pct;
  const tipParts = [
    `PIT 五态市场土壤：${regime}`,
    state?.as_of_date ? `截至 ${state.as_of_date}` : '',
    headline || '',
    typeof equityPct === 'number' ? `建议权益仓位 ${equityPct}%` : '',
    '点击前往策略驾驶舱',
  ].filter(Boolean);
  const tone = resolveSoilTone(rawRegime);
  const href = sanitizeHref('#/simulation/cockpit') || '#/simulation/cockpit';
  return (
    <a className={`rwb-mkt-soil-badge tone-${tone}`} href={href} data-mkt-pit-soil={regime} data-tooltip={tipParts.join(' · ')}>
      <ShellIcon name="gauge" className="ui-icon" />
      <span>土壤 · {regime}</span>
      {asOf ? <small>{asOf}</small> : null}
    </a>
  );
}

/* ── Shared Market UI Primitives (reused across Ranking / Sectors / Drawer) ── */

export function HubSkeleton({
  kind = 'rows',
  count = 5,
}: {
  kind?: 'rows' | 'chart' | 'timing' | 'grid9' | 'regions';
  count?: number;
}) {
  if (kind === 'regions') {
    return (
      <section className="rwb-mkt-region-grid rwb-mkt-skel-regions" role="status" aria-label="全球核心指数加载中">
        {MARKET_GROUP_META.map((grp) => (
          <article key={grp.id} className="rwb-mkt-region-card">
            <header className="rwb-mkt-region-head">
              <h2>{grp.label}</h2>
              <span className="rwb-mkt-region-tag">{grp.id}</span>
            </header>
            <div className="rwb-inline-skel-rows rwb-mkt-skel-pad">
              {[0, 1, 2].map((i) => (
                <span key={i} className="rwb-skel-bar" style={{ width: `${92 - i * 8}%`, height: '1.875rem' }} />
              ))}
            </div>
          </article>
        ))}
      </section>
    );
  }
  if (kind === 'timing') {
    return (
      <div className="rwb-mkt-timing-grid" role="status" aria-label="量化择时信号加载中">
        {[0, 1, 2].map((i) => (
          <article key={i} className="rwb-mkt-timing-card">
            <div className="rwb-inline-skel-rows">
              <span className="rwb-skel-bar" style={{ width: '52%', height: '0.875rem' }} />
              <span className="rwb-skel-bar" style={{ width: '100%', height: '0.5rem' }} />
              <span className="rwb-skel-bar" style={{ width: '84%', height: '1.75rem' }} />
            </div>
          </article>
        ))}
      </div>
    );
  }
  if (kind === 'grid9') {
    return (
      <div className="rwb-mkt-skel-grid9" role="status" aria-label="综合排名加载中">
        {Array.from({ length: 9 }, (_, i) => (
          <div key={i} className="rwb-mkt-skel-cell">
            <div className="rwb-inline-skel-rows">
              <span className="rwb-skel-bar" style={{ width: '48%', height: '0.875rem' }} />
              <span className="rwb-skel-bar" style={{ width: '92%', height: '0.75rem' }} />
              <span className="rwb-skel-bar" style={{ width: '84%', height: '0.75rem' }} />
              <span className="rwb-skel-bar" style={{ width: '88%', height: '0.75rem' }} />
            </div>
          </div>
        ))}
      </div>
    );
  }
  if (kind === 'chart') {
    return (
      <div className="rwb-inline-skel-chart" role="status" aria-label="图表数据加载中">
        <span className="rwb-skel-bar" style={{ width: '100%', height: '5.5rem' }} />
      </div>
    );
  }
  const widths = [94, 86, 91, 78, 88, 82, 90, 74];
  return (
    <div className="rwb-inline-skel-rows" role="status" aria-label="数据加载中">
      {Array.from({ length: count }, (_, idx) => (
        <span key={idx} className="rwb-skel-bar" style={{ width: `${widths[idx % widths.length]}%`, height: '1.125rem' }} />
      ))}
    </div>
  );
}

export function EmptyAction({
  text,
  label = '重试',
  onAction,
}: {
  text: string;
  label?: string;
  onAction?: () => void;
}) {
  return (
    <div className="rwb-mkt-empty">
      <span>{text}</span>
      {onAction ? (
        <button type="button" className="rwb-mkt-empty-btn" onClick={onAction}>
          {label}
        </button>
      ) : null}
    </div>
  );
}

export function isWatchedSymbol(symbol: string, watchedSet: Set<string> | null | undefined): boolean {
  if (!(watchedSet instanceof Set) || !symbol) return false;
  const upper = symbol.toUpperCase();
  return watchedSet.has(upper) || watchedSet.has(extractCode6(upper));
}

export function HoldingBadge({ tooltip }: { tooltip?: string }) {
  return (
    <span className="rwb-mkt-holding-tag" data-mkt-holding-badge="" data-tooltip={tooltip || '当前活跃持仓标的'}>
      持仓
    </span>
  );
}

export function WatchlistStarBtn({
  symbol,
  name,
  watchedSet,
  onToggle,
}: {
  symbol: string;
  name: string;
  watchedSet: Set<string> | null | undefined;
  onToggle: (symbol: string, name: string) => void;
}) {
  const watched = isWatchedSymbol(symbol, watchedSet);
  return (
    <button
      type="button"
      className={`rwb-mkt-star-btn${watched ? ' is-watched' : ''}`}
      data-mkt-star={symbol}
      aria-pressed={watched}
      aria-label={watched ? `移出自选 ${name}` : `加入自选 ${name}`}
      data-tooltip={watched ? '已在自选（点击移出）' : '加入自选'}
      onClick={(ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        onToggle(symbol, name);
      }}
    >
      {watched ? '★' : '☆'}
    </button>
  );
}

export function ScopePills({
  activeScope,
  onChange,
  attrName,
}: {
  activeScope: string;
  onChange: (scope: string) => void;
  attrName: 'breadth' | 'ranking';
}) {
  return (
    <div className="rwb-mkt-scope-bar" role="group" aria-label="板块范围筛选">
      {SCOPE_OPTIONS.map((opt) => (
        <button
          key={opt.id}
          type="button"
          className={`rwb-mkt-scope-btn${activeScope === opt.id ? ' is-active' : ''}`}
          {...(attrName === 'breadth' ? { 'data-mkt-breadth-scope': opt.id } : { 'data-mkt-ranking-scope': opt.id })}
          onClick={() => onChange(opt.id)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

export function CompactPulse({ allQuotes, limitUpRows }: { allQuotes: AnyRow[]; limitUpRows: AnyRow[] }) {
  const b = useMemo(
    () => (allQuotes.length ? computeMarketBreadth(allQuotes, limitUpRows) : null),
    [allQuotes, limitUpRows],
  );
  if (!b || !b.totalValid) return null;
  return (
    <span className="rwb-mkt-pulse-pill">
      <em className="tone-up">{b.up}↑</em>
      <em className="tone-down">{b.down}↓</em>
      <i>·</i>
      <span>{fmtMoney(b.totalAmount)}</span>
    </span>
  );
}

export const CompactStatus = memo(function CompactStatus({
  activeView,
  loading,
  livePollingActive,
  lastUpdatedAt,
  previousSessionDate,
  onRefresh,
  onOpenRecap,
  onOpenBriefPush,
}: {
  activeView: MarketHubView;
  loading: boolean;
  livePollingActive: boolean;
  lastUpdatedAt: string;
  previousSessionDate?: string;
  onRefresh: () => void;
  onOpenRecap: () => void;
  onOpenBriefPush?: () => void;
}) {
  const shortPrev = previousSessionDate ? previousSessionDate.slice(5) : '';
  const stamp = previousSessionDate
    ? `盘前 · ${shortPrev} 收盘`
    : lastUpdatedAt || (loading ? '同步中' : '—');
  const liveTitle = previousSessionDate
    ? `A 股尚未开盘，当前展示前一交易日（${previousSessionDate}）数据，开盘后将自动切换为实时行情`
    : livePollingActive
      ? '盘中每 25 秒自动刷新'
      : '非交易时段';
  const showActions = activeView === 'dashboard' || activeView === 'sectors';
  return (
    <div className="rwb-mkt-top-right">
      {showActions ? (
        <>
          <button
            type="button"
            className="rwb-mkt-recap-btn"
            data-mkt-action="recap"
            data-tooltip="预填实盘复盘上下文至 FinGPT（不自动发送）"
            onClick={onOpenRecap}
          >
            AI 复盘
          </button>
          {onOpenBriefPush ? (
            <button
              type="button"
              className="rwb-mkt-recap-btn is-icon-only"
              aria-label="推送速报"
              data-mkt-action="brief-push"
              data-tooltip="推送盘后市场速报至已配置通知渠道"
              onClick={onOpenBriefPush}
            >
              <ShellIcon name="send" className="ui-icon" />
            </button>
          ) : null}
        </>
      ) : null}
      <span className={`rwb-mkt-live-badge${livePollingActive ? ' is-live' : ''}`} data-tooltip={liveTitle}>
        <span>{stamp}</span>
      </span>
      <RefreshButton
        size="sm"
        iconOnly
        loading={loading}
        aria-label="刷新"
        title=""
        data-tooltip="立即刷新实盘数据"
        data-mkt-action="refresh"
        onClick={onRefresh}
      />
    </div>
  );
});

/* ── Dashboard Independent Memoized Sections ── */

function IndexSparklineSvg({
  bars,
  prevClose,
  tone,
  compact = false,
}: {
  bars?: AnyRow[];
  prevClose?: number | null;
  tone: 'up' | 'down' | 'flat';
  compact?: boolean;
}) {
  const valid = useMemo(
    () =>
      (Array.isArray(bars) ? bars : [])
        .map((b) => ({
          date: String(b?.date || b?.time || '').slice(0, 10),
          close: toNum(b?.close ?? b?.price),
        }))
        .filter((b): b is { date: string; close: number } => b.close !== null)
        .slice(-45),
    [bars],
  );
  if (valid.length < 2) {
    return <div className={`rwb-mkt-spark-empty${compact ? ' is-compact' : ''}`}>—</div>;
  }
  const vals = valid.map((b) => b.close);
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const span = Math.max(hi - lo, hi * 0.004 || 1);
  const w = compact ? 160 : 220;
  const h = compact ? 34 : 58;
  const padX = compact ? 2 : 4;
  const padTop = compact ? 4 : 6;
  const padBot = compact ? 4 : 14;
  const plotH = h - padTop - padBot;
  const xAt = (i: number) => padX + (i / (valid.length - 1)) * (w - padX * 2);
  const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
  const pts = valid.map((b, i) => `${xAt(i).toFixed(1)},${yAt(b.close).toFixed(1)}`).join(' ');
  const area = `${padX},${(padTop + plotH).toFixed(1)} ${pts} ${(w - padX).toFixed(1)},${(padTop + plotH).toFixed(1)}`;
  const refVal = toNum(prevClose);
  const showRef = refVal !== null && refVal >= lo && refVal <= hi;
  if (compact) {
    return (
      <svg className={`rwb-mkt-spark is-compact tone-${tone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="近期指数走势">
        {showRef ? <line className="rwb-mkt-spark-ref" x1={padX} y1={yAt(refVal!).toFixed(1)} x2={w - padX} y2={yAt(refVal!).toFixed(1)} vectorEffect="non-scaling-stroke" /> : null}
        <polygon className="rwb-mkt-spark-area" points={area} />
        <polyline className="rwb-mkt-spark-line" points={pts} fill="none" vectorEffect="non-scaling-stroke" />
      </svg>
    );
  }
  const startLbl = valid[0].date ? valid[0].date.slice(5) : '';
  const endLbl = valid[valid.length - 1]?.date ? valid[valid.length - 1].date.slice(5) : '';
  return (
    <svg className={`rwb-mkt-spark tone-${tone}`} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="近期指数走势">
      {showRef ? <line className="rwb-mkt-spark-ref" x1={padX} y1={yAt(refVal!).toFixed(1)} x2={w - padX} y2={yAt(refVal!).toFixed(1)} vectorEffect="non-scaling-stroke" /> : null}
      <polygon className="rwb-mkt-spark-area" points={area} />
      <polyline className="rwb-mkt-spark-line" points={pts} fill="none" />
      <text className="rwb-mkt-spark-lbl" x={padX} y={h - 2}>{startLbl}</text>
      <text className="rwb-mkt-spark-lbl" x={w - padX} y={h - 2} textAnchor="end">{endLbl}</text>
    </svg>
  );
}

const TOP_REGION_INDEX_EXCLUDE = new Set(['CSI300', '000300.SH', 'HXC', 'HSCCI']);
const TOP_REGION_INDEX_ORDER: Record<string, string[]> = {
  CN: ['SSE', '000001.SH', 'CHINEXT', '399006.SZ', 'STAR_ALL', '000680.SH'],
  HK: ['HSI', 'HSCEI', 'HSTECH'],
  US: ['SP500', 'NASDAQ', 'DJI'],
};

const GlobalIndicesSection = memo(function GlobalIndicesSection({
  globalIndices,
  loading,
  onRefresh,
}: {
  globalIndices: AnyRow[];
  loading: boolean;
  onRefresh: () => void;
}) {
  const groups = useMemo(
    () =>
      MARKET_GROUP_META.map((grp) => {
        const order = TOP_REGION_INDEX_ORDER[grp.id] || [];
        const marketItems = globalIndices.filter((item) => String(item?.market || '').toUpperCase() === grp.id);
        const filtered = marketItems.filter((item) => {
          const id = String(item?.index_id || '').trim().toUpperCase();
          const code = String(item?.code || '').trim().toUpperCase();
          return !TOP_REGION_INDEX_EXCLUDE.has(id) && !TOP_REGION_INDEX_EXCLUDE.has(code);
        });
        const chosen = (filtered.length ? filtered : marketItems)
          .slice()
          .sort((a, b) => {
            const rank = (row: AnyRow) => {
              const id = String(row?.index_id || '').trim().toUpperCase();
              const code = String(row?.code || '').trim().toUpperCase();
              const idx = order.findIndex((k) => k === id || k === code);
              return idx >= 0 ? idx : 99;
            };
            return rank(a) - rank(b);
          })
          .slice(0, 3);
        return { ...grp, items: chosen };
      }).filter((g) => g.items.length > 0),
    [globalIndices],
  );

  if (!groups.length) {
    if (loading) return <HubSkeleton kind="regions" />;
    return (
      <section className="rwb-mkt-card">
        <div className="rwb-mkt-sec-head">
          <h2>全球核心指数</h2>
          <span className="rwb-mkt-meta">A 股 · 港股 · 美股</span>
        </div>
        <EmptyAction text="暂无全球指数快照" onAction={onRefresh} />
      </section>
    );
  }

  return (
    <section className="rwb-mkt-region-grid" aria-label="全球核心指数">
      {groups.map((grp) => (
        <article key={grp.id} className="rwb-mkt-region-card">
          <header className="rwb-mkt-region-head">
            <h2>{grp.label}</h2>
            <span className="rwb-mkt-region-tag">{grp.id}</span>
          </header>
          <div className="rwb-mkt-idx-rows">
            {grp.items.map((item) => {
              const tone = toneOf(item.change_pct);
              const fullName = cleanSecurityName(item.name || item.index_id || '');
              const code = String(item.code || item.index_id || '');
              const displayName =
                String(item.index_id || '').toUpperCase() === 'HXC' || fullName === '纳斯达克中国金龙指数'
                  ? '中国金龙指数'
                  : fullName;
              return (
                <a
                  key={code || fullName}
                  className="rwb-mkt-idx-row"
                  href={indexTargetHref(item)}
                  data-tooltip={`点击进入 ${fullName} F5 看盘`}
                >
                  <div className="rwb-mkt-idx-id">
                    <strong className="rwb-mkt-idx-name" data-tooltip={fullName}>{displayName}</strong>
                    <span className="rwb-mkt-idx-code">{code}</span>
                  </div>
                  <div className="rwb-mkt-idx-spark-slot">
                    <IndexSparklineSvg bars={item.daily_bars} prevClose={item.previous_close} tone={tone} compact />
                  </div>
                  <div className="rwb-mkt-idx-quote">
                    <span className={`rwb-mkt-idx-px tone-${tone}`}>{fmtPrice(item.price)}</span>
                    <span className="rwb-mkt-idx-delta-row">
                      <span className={`rwb-mkt-idx-chg tone-${tone}`}>{fmtSignedNum(item.change)}</span>
                      <span className={`rwb-mkt-idx-pill tone-${tone}`}>{fmtSignedPct(item.change_pct)}</span>
                    </span>
                  </div>
                </a>
              );
            })}
          </div>
        </article>
      ))}
    </section>
  );
});

const CROSS_ASSET_SHORT_LABELS: Record<string, string> = {
  FTSE_A50: '富时A50',
  USDCNH: '离岸人民币',
  DXY: '美元指数',
  XAUUSD: '伦敦金',
  COMEXGC: 'COMEX金',
  BRENT: '布伦特油',
  LMECU: 'LME铜',
  CN_10Y: '中债10Y',
  US_10Y: '美债10Y',
};
const CROSS_ASSET_REDUNDANT_ETF_IDS = new Set(['511090.SH', '510880.SH']);

function formatCrossAssetValue(item: AnyRow): string | null {
  const val = toNum(item?.price);
  if (val === null) return null;
  const unit = String(item?.unit || '').trim();
  const isRate = unit === '%' || String(item?.category || '') === 'rate';
  const defaultDigits = isRate
    ? 2
    : /CNH|FX|USDCNH/i.test(String(item?.code || item?.id || ''))
      ? 4
      : val < 10
        ? 3
        : 2;
  const digits = toNum(item?.digits) !== null ? Math.max(0, Math.min(4, Number(item.digits))) : defaultDigits;
  if (isRate) return `${val.toFixed(digits)}%`;
  return fmtPrice(val, digits);
}

function formatCrossAssetDelta(item: AnyRow): { text: string; tone: 'up' | 'down' | 'flat' } | null {
  const bp = toNum(item?.change_bp);
  if (bp !== null) {
    const sign = bp > 0 ? '+' : '';
    return { text: `${sign}${bp.toFixed(1)}bp`, tone: toneOf(bp) };
  }
  const pct = toNum(item?.change_pct);
  if (pct !== null) {
    return { text: fmtSignedPct(pct), tone: toneOf(pct) };
  }
  return null;
}

const CrossAssetTapeSection = memo(function CrossAssetTapeSection({
  crossAssetItems,
  crossAssetByCode,
}: {
  crossAssetItems: AnyRow[];
  crossAssetByCode: Record<string, AnyRow>;
}) {
  const normalizedItems = useMemo(() => {
    const rawLive = Array.isArray(crossAssetItems) ? crossAssetItems : [];
    const hasCoreMacro = rawLive.some(
      (item) => item && !CROSS_ASSET_REDUNDANT_ETF_IDS.has(String(item.id || item.code || '').toUpperCase()) && toNum(item.price) !== null,
    );
    const live = rawLive
      .filter((item) => {
        if (!item || typeof item !== 'object') return false;
        const key = String(item.id || item.code || '').toUpperCase();
        if (hasCoreMacro && CROSS_ASSET_REDUNDANT_ETF_IDS.has(key)) return false;
        return true;
      })
      .map((item) => {
        const valText = formatCrossAssetValue(item);
        if (!valText) return null;
        const idKey = String(item.id || item.code || '').trim().toUpperCase();
        const fullLabel = String(item.label || item.name || item.code || item.id || '').trim();
        const label = CROSS_ASSET_SHORT_LABELS[idKey] || fullLabel;
        if (!label) return null;
        const code = String(item.code || item.id || '').trim();
        const unit = String(item.unit || '').trim();
        const delta = formatCrossAssetDelta(item);
        const asOf = String(item.as_of || '').trim();
        const provider = String(item.provider || '').trim();
        const tooltipParts = [
          code ? `${fullLabel} (${code})` : fullLabel,
          unit && unit !== '%' ? `单位：${unit}` : '',
          provider ? `源：${provider}` : '',
          asOf ? `截至 ${asOf}` : '',
        ].filter(Boolean);
        let href = sanitizeHref(item.href);
        if (!href && code) {
          const assetType = String(item.asset_type || '').toLowerCase();
          if (assetType === 'etf') href = assetHref(code, 'etf');
          else if (assetType === 'index') href = assetHref(code, 'index');
          else if (assetType === 'stock') href = assetHref(code, 'stock');
        }
        return {
          key: String(item.id || code || label),
          label,
          valText,
          delta,
          href,
          tooltip: tooltipParts.join(' · '),
        };
      })
      .filter((x): x is NonNullable<typeof x> => Boolean(x))
      .slice(0, 8);

    if (live.length) return live;

    // Graceful fallback to ETF NAV cache when real-time crossAssetItems is empty
    return CROSS_ASSET_ETFS.map((meta) => {
      const q = crossAssetByCode?.[meta.code];
      if (!q) return null;
      const nav = toNum(q.unit_nav ?? q.price);
      if (nav === null) return null;
      const chg = toNum(q.daily_change_pct ?? q.change_pct);
      return {
        key: meta.code,
        label: meta.label,
        valText: nav.toFixed(nav >= 10 ? 2 : 3),
        delta: chg !== null ? { text: fmtSignedPct(chg), tone: toneOf(chg) } : null,
        href: assetHref(meta.code, 'etf'),
        tooltip: `${meta.label} (${meta.code}) 截至 ${q.date || '—'}`,
      };
    }).filter((x): x is NonNullable<typeof x> => Boolean(x));
  }, [crossAssetItems, crossAssetByCode]);

  if (!normalizedItems.length) return null;

  return (
    <section className="rwb-mkt-macro-tape" data-mkt-slot="dash-cross-asset" aria-label="跨资产实时锚带">
      {normalizedItems.map((item) => {
        const inner = (
          <>
            <span className="rwb-mkt-tape-lbl">{item.label}</span>
            <strong className="rwb-mkt-tape-val">{item.valText}</strong>
            {item.delta ? <em className={`tone-${item.delta.tone}`}>{item.delta.text}</em> : null}
          </>
        );
        if (item.href) {
          const isExternal = /^https?:\/\//i.test(item.href);
          return (
            <a
              key={item.key}
              className="rwb-mkt-tape-item"
              href={item.href}
              target={isExternal ? '_blank' : undefined}
              rel={isExternal ? 'noopener noreferrer' : undefined}
              data-tooltip={item.tooltip}
            >
              {inner}
            </a>
          );
        }
        return (
          <span key={item.key} className="rwb-mkt-tape-item is-static" data-tooltip={item.tooltip}>
            {inner}
          </span>
        );
      })}
    </section>
  );
});

const BREADTH_SCOPE_OPTIONS: ReadonlyArray<readonly [string, string]> = SCOPE_OPTIONS.map((opt) => [
  opt.id,
  opt.label,
]);

export interface MarketSouthboundAnchor {
  net_buy: number | null;
  date?: string | null;
  unit?: string | null;
}

export interface MarketMarginAnchor {
  balance: number | null;
  change?: number | null;
  date?: string | null;
  unit?: string | null;
}

function formatCapitalAnchorMoney(
  rawVal: unknown,
  unit: string | null | undefined,
  { signed = false } = {},
): string | null {
  const n = toNum(rawVal);
  if (n === null) return null;
  const u = String(unit || '').trim();
  if (u.includes('万亿')) {
    const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
    return `${sign}${Math.abs(n).toFixed(2)}万亿`;
  }
  if (u.includes('亿')) {
    return fmtMoney(n * 1e8, { signed });
  }
  if (u.includes('万')) {
    return fmtMoney(n * 1e4, { signed });
  }
  if (Math.abs(n) >= 1e5) {
    return fmtMoney(n, { signed });
  }
  return fmtMoney(n * 1e8, { signed });
}

const BreadthCard = memo(function BreadthCard({
  allQuotes,
  limitUpRows,
  quotesTradeDate,
  quotesPreviousSession,
  prevDayTotalAmount,
  prevDayTurnoverDate,
  southboundAnchor,
  marginAnchor,
  titleSlot,
}: {
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  quotesTradeDate?: string;
  quotesPreviousSession?: boolean;
  prevDayTotalAmount?: number | null;
  prevDayTurnoverDate?: string;
  southboundAnchor?: MarketSouthboundAnchor | null;
  marginAnchor?: MarketMarginAnchor | null;
  titleSlot?: React.ReactNode;
}) {
  const [scope, setScope] = useState('all');
  const breadth = useMemo(() => {
    const scopedQuotes = filterQuotesByScope(allQuotes, scope);
    return computeMarketBreadth(scopedQuotes, scope === 'all' ? limitUpRows : []);
  }, [allQuotes, limitUpRows, scope]);

  const turnoverComp = useMemo(() => {
    if (scope !== 'all') return null;
    return computeTurnoverComparison(
      breadth.totalAmount,
      prevDayTotalAmount ?? null,
      undefined,
      Boolean(quotesPreviousSession),
    );
  }, [scope, breadth.totalAmount, prevDayTotalAmount, quotesPreviousSession]);

  const totalV = Math.max(1, breadth.totalValid);
  const upPct = ((breadth.up / totalV) * 100).toFixed(1);
  const flatPct = ((breadth.flat / totalV) * 100).toFixed(1);
  const downPct = ((breadth.down / totalV) * 100).toFixed(1);
  const maxBin = Math.max(1, ...breadth.bins.map((b) => b.count));

  const tempRatio = breadth.totalValid ? (breadth.up / breadth.totalValid) * 100 : null;
  let tempLabel = '中性';
  let tempTone: 'up' | 'down' | 'flat' = 'flat';
  if (tempRatio !== null) {
    if (tempRatio >= 70) { tempLabel = '过热'; tempTone = 'up'; }
    else if (tempRatio >= 55) { tempLabel = '偏暖'; tempTone = 'up'; }
    else if (tempRatio < 25) { tempLabel = '冰点'; tempTone = 'down'; }
    else if (tempRatio < 42) { tempLabel = '偏冷'; tempTone = 'down'; }
  }

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-breadth">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          {titleSlot ?? <h2>A 股广度</h2>}
          {tempRatio !== null ? (
            <span className={`rwb-mkt-temp-badge tone-${tempTone}`}>
              {tempLabel} · {tempRatio.toFixed(0)}%
            </span>
          ) : null}
          {quotesPreviousSession && quotesTradeDate ? (
            <span className="rwb-mkt-meta" data-tooltip={`未开盘，当前显示前一交易日 ${quotesTradeDate} 收盘广度`}>
              {quotesTradeDate.slice(5)} 收盘
            </span>
          ) : null}
        </div>
        <TightSelect
          label="板块范围筛选"
          value={scope}
          options={BREADTH_SCOPE_OPTIONS}
          className="rwb-mkt-scope-tight-select"
          selectDataAttr={{ 'data-mkt-breadth-scope': scope }}
          onChange={setScope}
        />
      </div>
      <div className="rwb-mkt-kpi-strip">
        <div className="rwb-mkt-kpi-cell">
          <span className="rwb-mkt-k">涨 / 跌</span>
          <strong className="rwb-mkt-v">
            <em className="tone-up">{breadth.up}</em> / <em className="tone-down">{breadth.down}</em>
          </strong>
        </div>
        <div className="rwb-mkt-kpi-cell">
          <span className="rwb-mkt-k">涨停 / 跌停</span>
          <strong className="rwb-mkt-v">
            <em className="tone-up">{breadth.limitUp}</em> / <em className="tone-down">{breadth.limitDown}</em>
          </strong>
        </div>
        <div className="rwb-mkt-kpi-cell is-turnover">
          <span className="rwb-mkt-k">成交额</span>
          <strong className="rwb-mkt-v">
            <span>{breadth.totalAmount > 0 ? fmtMoney(breadth.totalAmount) : '—'}</span>
            {turnoverComp && turnoverComp.deltaAmount !== null ? (
              <span
                className={`rwb-mkt-turnover-delta tone-${toneOf(turnoverComp.deltaAmount)}`}
                data-mkt-turnover-delta=""
                data-tooltip={`较 ${prevDayTurnoverDate || '前一交易日'} 成交额 ${fmtMoney(prevDayTotalAmount)}`}
              >
                {fmtMoney(turnoverComp.deltaAmount, { signed: true })}
                {turnoverComp.deltaPct !== null ? ` (${fmtSignedPct(turnoverComp.deltaPct, 1)})` : ''}
              </span>
            ) : null}
          </strong>
          {turnoverComp?.isIntradayEstimate && turnoverComp.estimatedFullDayAmount !== null ? (
            <span
              className="rwb-mkt-turnover-est"
              data-mkt-turnover-est=""
              data-tooltip="盘中按已交易时段进度预估全天成交额，仅供参考，收盘后自动切换为实际放缩量"
            >
              预估全天 ≈ {fmtMoney(turnoverComp.estimatedFullDayAmount)}
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-kpi-cell">
          <span className="rwb-mkt-k">中位数</span>
          <strong className={`rwb-mkt-v tone-${toneOf(breadth.medianPct)}`}>{fmtSignedPct(breadth.medianPct)}</strong>
        </div>
      </div>
      {breadth.totalValid > 0 ? (
        <div className="rwb-mkt-breadth-bar" role="img" aria-label={`上涨 ${breadth.up} 平盘 ${breadth.flat} 下跌 ${breadth.down}`}>
          <span className="is-up" style={{ width: `${upPct}%` }} />
          <span className="is-flat" style={{ width: `${flatPct}%` }} />
          <span className="is-down" style={{ width: `${downPct}%` }} />
        </div>
      ) : null}
      <div className="rwb-mkt-hist" role="img" aria-label="全市场涨跌幅分布直方图">
        {breadth.bins.map((bin, idx) => {
          const hPct = bin.count > 0 ? Math.max(5, Math.round((bin.count / maxBin) * 100)) : 0;
          const sharePct = breadth.totalValid > 0 ? ((bin.count / breadth.totalValid) * 100).toFixed(1) : '0.0';
          const dispLabel = idx === 0 ? '≤-10' : idx === breadth.bins.length - 1 ? '≥+10' : bin.label;
          const tipLabel =
            idx === 0
              ? `跌幅 ≥ 9.85%（含主板跌停与双创大跌）：${bin.count} 只（占 ${sharePct}%）`
              : idx === breadth.bins.length - 1
                ? `涨幅 ≥ 9.85%（含主板涨停与双创大涨）：${bin.count} 只（占 ${sharePct}%）`
                : `${bin.label}%：${bin.count} 只（占 ${sharePct}%）`;
          return (
            <div key={bin.label} className="rwb-mkt-hist-col" data-tooltip={tipLabel}>
              <span className="rwb-mkt-hist-cnt">{bin.count || ''}</span>
              <div className="rwb-mkt-hist-track">
                <span className={`rwb-mkt-hist-bar is-${bin.tone}`} style={{ height: `${hPct}%` }} />
              </div>
              <span className="rwb-mkt-hist-lbl">{dispLabel}</span>
            </div>
          );
        })}
      </div>
      {(() => {
        const sbNum = toNum(southboundAnchor?.net_buy);
        const mgBal = toNum(marginAnchor?.balance);
        const mgChg = toNum(marginAnchor?.change);
        if (sbNum === null && mgBal === null) return null;
        const sbText = sbNum !== null ? formatCapitalAnchorMoney(sbNum, southboundAnchor?.unit, { signed: true }) : null;
        const mgBalText = mgBal !== null ? formatCapitalAnchorMoney(mgBal, marginAnchor?.unit) : null;
        const mgChgText = mgChg !== null ? formatCapitalAnchorMoney(mgChg, marginAnchor?.unit, { signed: true }) : null;
        const sbTip = southboundAnchor?.date
          ? `南向（港股通）当日净买入 · 截至 ${southboundAnchor.date}`
          : '南向（港股通）当日净买入';
        const mgTip = marginAnchor?.date
          ? `全市场两融（融资）余额及单日变动 · 截至 ${marginAnchor.date}`
          : '全市场两融（融资）余额及单日变动';
        return (
          <div className="rwb-mkt-capital-footer" data-mkt-capital-anchors="">
            {sbText ? (
              <span className="rwb-mkt-capital-item" data-mkt-anchor="southbound" data-tooltip={sbTip}>
                <span className="rwb-mkt-k">南向净流</span>
                <strong className={`tone-${toneOf(sbNum)}`}>{sbText}</strong>
              </span>
            ) : null}
            {mgBalText ? (
              <span className="rwb-mkt-capital-item" data-mkt-anchor="margin" data-tooltip={mgTip}>
                <span className="rwb-mkt-k">融资余额</span>
                <strong>{mgBalText}</strong>
                {mgChgText ? <em className={`tone-${toneOf(mgChg)}`}>({mgChgText})</em> : null}
              </span>
            ) : null}
          </div>
        );
      })()}
    </section>
  );
});

const SectorFlowsCard = memo(function SectorFlowsCard({
  industryFlows,
  flowsTradeDate,
  flowsPreviousSession,
  flowsFallbackPeriod,
  loading,
  onRefresh,
}: {
  industryFlows: AnyRow[];
  flowsTradeDate?: string;
  flowsPreviousSession?: boolean;
  flowsFallbackPeriod?: string;
  loading: boolean;
  onRefresh: () => void;
}) {
  const [flowDir, setFlowDir] = useState<'in' | 'out'>('in');
  const topSectors = useMemo(
    () =>
      [...industryFlows]
        .filter((r) => toNum(r.main_net) !== null)
        .sort((a, b) =>
          flowDir === 'out'
            ? (toNum(a.main_net) ?? Infinity) - (toNum(b.main_net) ?? Infinity)
            : (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity),
        )
        .slice(0, 8),
    [industryFlows, flowDir],
  );
  const maxFlow = Math.max(1, ...topSectors.map((r) => Math.abs(toNum(r.main_net) || 0)));

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-flows">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>主力资金 Top 8</h2>
          {flowsPreviousSession ? (
            <span
              className="rwb-mkt-meta"
              data-tooltip={
                flowsFallbackPeriod === '5d'
                  ? 'A 股尚未开盘且无前日缓存，暂以近 5 日主力资金作为参考'
                  : `未开盘，当前显示前一交易日${flowsTradeDate ? ` ${flowsTradeDate}` : ''}行业资金流向`
              }
            >
              {flowsFallbackPeriod === '5d'
                ? '盘前 · 5日'
                : flowsTradeDate
                  ? `${flowsTradeDate.slice(5)} 收盘`
                  : '前一交易日'}
            </span>
          ) : null}
          <div className="rwb-mkt-seg" role="group" aria-label="主力资金方向">
            <button
              type="button"
              className={`rwb-mkt-seg-btn${flowDir === 'in' ? ' is-active' : ''}`}
              data-mkt-flow-dir="in"
              onClick={() => setFlowDir('in')}
            >
              净流入
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${flowDir === 'out' ? ' is-active' : ''}`}
              data-mkt-flow-dir="out"
              onClick={() => setFlowDir('out')}
            >
              净流出
            </button>
          </div>
        </div>
        <a className="rwb-mkt-sec-link" href="#/market?view=sectors">板块 →</a>
      </div>
      <div className="rwb-mkt-flow-list">
        {topSectors.length ? (
          topSectors.map((r, idx) => {
            const net = toNum(r.main_net) || 0;
            const pctW = Math.max(8, Math.round((Math.abs(net) / maxFlow) * 100));
            const tone = toneOf(net);
            const boardHref = r.board_id ? `#/market?view=sectors&board_id=${encodeURIComponent(r.board_id)}` : '#/market?view=sectors';
            return (
              <a key={r.board_id || r.name || idx} className="rwb-mkt-flow-row" href={boardHref}>
                <span className={`rwb-mkt-flow-idx${idx < 3 ? ' is-top' : ''}`}>{idx + 1}</span>
                <span className="rwb-mkt-flow-name" data-tooltip={r.name}>{r.name}</span>
                <span className={`rwb-mkt-flow-chg tone-${toneOf(r.change_pct)}`}>{fmtSignedPct(r.change_pct)}</span>
                <span className="rwb-mkt-flow-track">
                  <i className={`is-${tone}`} style={{ width: `${pctW}%` }} />
                </span>
                <strong className={`rwb-mkt-flow-val tone-${tone}`}>{fmtMoney(net, { signed: true })}</strong>
              </a>
            );
          })
        ) : loading ? (
          <HubSkeleton kind="rows" count={8} />
        ) : (
          <EmptyAction text="暂无行业资金流向" onAction={onRefresh} />
        )}
      </div>
    </section>
  );
});

const ScaleBarometerCard = memo(function ScaleBarometerCard({
  scaleSeriesByCode,
  loading,
  onRefresh,
  titleSlot,
}: {
  scaleSeriesByCode: Record<string, AnyRow[]>;
  loading: boolean;
  onRefresh: () => void;
  titleSlot?: React.ReactNode;
}) {
  const [rangeDays, setRangeDays] = useState<5 | 20 | 60>(20);
  const [focusCode, setFocusCode] = useState('');
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const built = useMemo(
    () =>
      SCALE_BAROMETER_INDICES.map((meta) => {
        const raw = normalizeIndexSeries(scaleSeriesByCode?.[meta.code] || []);
        const slice = raw.slice(-(rangeDays + 1));
        if (slice.length < 2) return { ...meta, points: [] as Array<{ date: string; pct: number }>, latestCum: null as number | null };
        const base = slice[0].close;
        const points = slice.map((p) => ({
          date: p.date,
          pct: ((p.close - base) / base) * 100,
        }));
        return { ...meta, points, latestCum: points[points.length - 1]?.pct ?? null };
      }),
    [scaleSeriesByCode, rangeDays],
  );

  const activeSeries = useMemo(() => built.filter((s) => s.points.length >= 2), [built]);
  const styleSpread = useMemo(() => {
    if (activeSeries.length < 2) return null;
    const byCode = new Map<string, (typeof activeSeries)[number]>(activeSeries.map((s) => [s.code, s]));
    const growth = byCode.get('000688.SH') || byCode.get('399006.SZ');
    const large = byCode.get('000016.SH') || byCode.get('000300.SH');
    if (growth?.latestCum == null || large?.latestCum == null || growth.code === large.code) return null;
    const spread = growth.latestCum - large.latestCum;
    const bias = Math.abs(spread) < 0.8 ? '风格均衡' : spread > 0 ? '成长占优' : '权重占优';
    const tone: 'up' | 'down' | 'flat' = Math.abs(spread) < 0.8 ? 'flat' : spread > 0 ? 'up' : 'down';
    return {
      tone,
      text: `${bias} · ${growth.label}−${large.label} ${fmtSignedPct(spread, 1)}`,
      tooltip: `${rangeDays}日区间：${growth.label} ${fmtSignedPct(growth.latestCum)} vs ${large.label} ${fmtSignedPct(large.latestCum)}`,
    };
  }, [activeSeries, rangeDays]);

  const chartModel = useMemo(() => {
    if (!activeSeries.length) return null;
    const allDates = [...new Set(activeSeries.flatMap((s) => s.points.map((p) => p.date)))].sort();
    const dateIdx = new Map(allDates.map((d, i) => [d, i]));
    const allVals = activeSeries.flatMap((s) => s.points.map((p) => p.pct));
    let lo = Math.min(0, ...allVals);
    let hi = Math.max(0, ...allVals);
    const padVal = Math.max(0.5, (hi - lo) * 0.12);
    lo -= padVal;
    hi += padVal;
    const span = Math.max(1, hi - lo);
    const w = 1000;
    const h = 210;
    const padTop = 10;
    const padBot = 10;
    const plotH = h - padTop - padBot;
    const xAt = (i: number) => (allDates.length > 1 ? (i / (allDates.length - 1)) * w : w / 2);
    const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
    const zeroPct = Math.max(4, Math.min(96, ((hi - 0) / span) * 100));
    const lines = activeSeries.map((s) => {
      const valByDate = new Map(s.points.map((p) => [p.date, p.pct]));
      return {
        ...s,
        pts: s.points.map((p) => `${xAt(dateIdx.get(p.date) || 0).toFixed(1)},${yAt(p.pct).toFixed(1)}`).join(' '),
        values: allDates.map((d) => (valByDate.has(d) ? Number(valByDate.get(d)!.toFixed(2)) : null)),
      };
    });
    const ranked = [...activeSeries].sort((a, b) => (b.latestCum ?? -999) - (a.latestCum ?? -999));
    const maxAbsCum = Math.max(0.5, ...ranked.map((s) => Math.abs(s.latestCum ?? 0)));
    return { allDates, lo, hi, w, h, yZero: yAt(0), yTop: yAt(hi), yBot: yAt(lo), zeroPct, lines, ranked, maxAbsCum };
  }, [activeSeries]);

  const pctLeft = chartModel && hoverIdx !== null ? (hoverIdx / Math.max(1, chartModel.allDates.length - 1)) * 100 : 0;

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-scale">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          {titleSlot ?? <h2>规模风向标</h2>}
          {styleSpread ? (
            <span className={`rwb-mkt-temp-badge tone-${styleSpread.tone}`} data-tooltip={styleSpread.tooltip}>
              {styleSpread.text}
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-seg" role="group" aria-label="规模风向标周期">
          {([5, 20, 60] as const).map((d) => (
            <button
              key={d}
              type="button"
              className={`rwb-mkt-seg-btn${rangeDays === d ? ' is-active' : ''}`}
              data-mkt-scale-range={d}
              onClick={() => {
                setRangeDays(d);
                setHoverIdx(null);
              }}
            >
              {d}日
            </button>
          ))}
        </div>
      </div>
      {chartModel ? (
        <div className="rwb-mkt-scale-layout">
          <div className="rwb-mkt-scale-chart-wrap">
            <div className="rwb-mkt-scale-plot-row">
              <div className="rwb-mkt-scale-yaxis" aria-hidden="true">
                <span>{fmtSignedPct(chartModel.hi, 1)}</span>
                <span className="is-zero" style={{ top: `${chartModel.zeroPct.toFixed(1)}%` }}>0.0%</span>
                <span>{fmtSignedPct(chartModel.lo, 1)}</span>
              </div>
              <div
                className="rwb-mkt-scale-canvas"
                onMouseMove={(ev) => {
                  const rect = ev.currentTarget.getBoundingClientRect();
                  if (!rect.width) return;
                  const rel = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
                  setHoverIdx(Math.round(rel * (chartModel.allDates.length - 1)));
                }}
                onMouseLeave={() => setHoverIdx(null)}
              >
                <svg className="rwb-mkt-scale-svg" viewBox={`0 0 ${chartModel.w} ${chartModel.h}`} preserveAspectRatio="none" role="img" aria-label="规模风向标多指数累计涨跌幅对比">
                  <line className="rwb-mkt-scale-grid" x1={0} y1={chartModel.yTop.toFixed(1)} x2={chartModel.w} y2={chartModel.yTop.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  <line className="rwb-mkt-scale-zero" x1={0} y1={chartModel.yZero.toFixed(1)} x2={chartModel.w} y2={chartModel.yZero.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  <line className="rwb-mkt-scale-grid" x1={0} y1={chartModel.yBot.toFixed(1)} x2={chartModel.w} y2={chartModel.yBot.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  {chartModel.lines.map((s) => {
                    const cls = focusCode ? (focusCode === s.code ? ' is-focused' : ' is-dimmed') : '';
                    return (
                      <polyline
                        key={s.code}
                        className={`rwb-mkt-scale-line is-slot-${s.slot}${cls}`}
                        points={s.pts}
                        fill="none"
                        vectorEffect="non-scaling-stroke"
                      />
                    );
                  })}
                </svg>
                {hoverIdx !== null ? (
                  <>
                    <div className="rwb-mkt-crosshair" style={{ left: `${pctLeft.toFixed(2)}%` }} />
                    <div
                      className={`rwb-mkt-tooltip${pctLeft > 62 ? ' is-left' : ''}`}
                      style={{ left: `${Math.min(96, Math.max(4, pctLeft)).toFixed(2)}%` }}
                    >
                      <div className="rwb-mkt-tip-date">{chartModel.allDates[hoverIdx]}</div>
                      {chartModel.lines
                        .flatMap((s) => {
                          const v = s.values[hoverIdx];
                          return typeof v === 'number' ? [{ label: String(s.label), slot: Number(s.slot), v }] : [];
                        })
                        .sort((a, b) => b.v - a.v)
                        .map((r) => (
                          <div key={r.label} className="rwb-mkt-tip-row">
                            <span>
                              <i className={`rwb-mkt-scale-dot is-slot-${r.slot}`} />
                              {r.label}
                            </span>
                            <strong className={`tone-${r.v > 0 ? 'up' : r.v < 0 ? 'down' : 'flat'}`}>
                              {`${r.v > 0 ? '+' : ''}${r.v.toFixed(2)}%`}
                            </strong>
                          </div>
                        ))}
                    </div>
                  </>
                ) : null}
              </div>
            </div>
            <div className="rwb-mkt-scale-xaxis">
              <span>{chartModel.allDates[0]?.slice(5) || ''}</span>
              <span>{chartModel.allDates[Math.floor(chartModel.allDates.length / 2)]?.slice(5) || ''}</span>
              <span>{chartModel.allDates[chartModel.allDates.length - 1]?.slice(5) || ''}</span>
            </div>
          </div>
          <div className="rwb-mkt-scale-rank">
            {chartModel.ranked.map((s) => {
              const barW = Math.max(6, Math.round((Math.abs(s.latestCum ?? 0) / chartModel.maxAbsCum) * 100));
              const isFocused = focusCode === s.code;
              return (
                <div key={s.code} className={`rwb-mkt-scale-rank-row${isFocused ? ' is-focused' : ''}`}>
                  <button
                    type="button"
                    className="rwb-mkt-scale-focus-btn"
                    data-mkt-scale-focus={s.code}
                    data-tooltip={`点击高亮/取消聚焦 ${s.label} 走势`}
                    onClick={() => setFocusCode((prev) => (prev === s.code ? '' : s.code))}
                  >
                    <span className="rwb-mkt-scale-rank-lbl">
                      <i className={`rwb-mkt-scale-dot is-slot-${s.slot}`} />
                      {s.label}
                    </span>
                    <span className="rwb-mkt-scale-rank-bar">
                      <i className={`is-slot-${s.slot}`} style={{ width: `${barW}%` }} />
                    </span>
                    <strong className={`tone-${toneOf(s.latestCum)}`}>{fmtSignedPct(s.latestCum)}</strong>
                  </button>
                  <a className="rwb-mkt-mini-jump" href={assetHref(s.code, 'index')} data-tooltip={`进入 ${s.label} 看盘`} aria-label={`进入 ${s.label} 看盘`}>
                    ↗
                  </a>
                </div>
              );
            })}
          </div>
        </div>
      ) : loading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂无规模指数历史走势" onAction={onRefresh} />
      )}
    </section>
  );
});

const MoversCard = memo(function MoversCard({
  allQuotes,
  limitUpRows,
  limitUpDate,
  quotesTradeDate,
  quotesPreviousSession,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  secondaryLoading = false,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: {
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  limitUpDate?: string;
  quotesTradeDate?: string;
  quotesPreviousSession?: boolean;
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  secondaryLoading?: boolean;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
  const [moverTab, setMoverTab] = useState<'limitup' | 'gainers' | 'losers' | 'amount'>('limitup');
  const allBreadth = useMemo(() => computeMarketBreadth(allQuotes, limitUpRows), [allQuotes, limitUpRows]);

  const topAmountRows = useMemo(() => {
    if (moverTab !== 'amount') return [];
    const list: Array<{ symbol: string; name: string; price: number; changePct: number | null; amount: number }> = [];
    for (const r of allQuotes) {
      if (!r || typeof r !== 'object') continue;
      const st = String(r.trade_status || '').toLowerCase();
      if (st === 'suspended' || st === 'unlisted' || st === 'delisted') continue;
      const amt = toNum(r.amount);
      const px = toNum(r.price);
      if (amt === null || amt <= 0 || px === null || px <= 0) continue;
      const sym = normalizeSymbol(r);
      if (!sym) continue;
      list.push({
        symbol: sym,
        name: cleanSecurityName(r.name || sym),
        price: px,
        changePct: toNum(r.change_pct),
        amount: amt,
      });
    }
    return list.sort((a, b) => b.amount - a.amount).slice(0, 10);
  }, [allQuotes, moverTab]);

  const moverRows = useMemo(() => {
    if (moverTab === 'gainers') {
      return allBreadth.gainers.map((r) => ({
        symbol: r.symbol,
        name: r.name,
        tag: fmtPrice(r.price),
        right: fmtSignedPct(r.changePct),
        tone: 'up' as const,
        sub: fmtMoney(r.amount),
      }));
    }
    if (moverTab === 'losers') {
      return allBreadth.losers.map((r) => ({
        symbol: r.symbol,
        name: r.name,
        tag: fmtPrice(r.price),
        right: fmtSignedPct(r.changePct),
        tone: 'down' as const,
        sub: fmtMoney(r.amount),
      }));
    }
    if (moverTab === 'amount') {
      return topAmountRows.map((r) => ({
        symbol: r.symbol,
        name: r.name,
        tag: fmtPrice(r.price),
        right: fmtSignedPct(r.changePct),
        tone: toneOf(r.changePct),
        sub: fmtMoney(r.amount),
      }));
    }
    return limitUpRows.slice(0, 10).map((r) => ({
      symbol: r.symbol,
      name: r.name,
      tag: `${r.streak}连板`,
      right: fmtSignedPct(r.changePct),
      tone: 'up' as const,
      sub: `${r.industry} · 封${fmtMoney(r.sealFund)}`,
    }));
  }, [moverTab, allBreadth, limitUpRows, topAmountRows]);

  const siblings = useMemo(() => moverRows.map((r) => ({ symbol: r.symbol, name: r.name })), [moverRows]);

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-movers">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-mini-tabs" role="tablist" aria-label="市场焦点榜单">
          <button
            type="button"
            className={`rwb-mkt-mini-tab${moverTab === 'limitup' ? ' is-active' : ''}`}
            data-mkt-mover-tab="limitup"
            onClick={() => setMoverTab('limitup')}
          >
            连板{limitUpRows.length ? ` (${limitUpRows.length})` : ''}
          </button>
          <button
            type="button"
            className={`rwb-mkt-mini-tab${moverTab === 'gainers' ? ' is-active' : ''}`}
            data-mkt-mover-tab="gainers"
            data-tooltip="当日涨幅前十"
            onClick={() => setMoverTab('gainers')}
          >
            涨幅
          </button>
          <button
            type="button"
            className={`rwb-mkt-mini-tab${moverTab === 'losers' ? ' is-active' : ''}`}
            data-mkt-mover-tab="losers"
            data-tooltip="当日跌幅前十"
            onClick={() => setMoverTab('losers')}
          >
            跌幅
          </button>
          <button
            type="button"
            className={`rwb-mkt-mini-tab${moverTab === 'amount' ? ' is-active' : ''}`}
            data-mkt-mover-tab="amount"
            data-tooltip="当日成交额前十"
            onClick={() => setMoverTab('amount')}
          >
            成交额
          </button>
          {(() => {
            const activeDate = moverTab === 'limitup' ? limitUpDate : quotesPreviousSession ? quotesTradeDate : '';
            const todayStr = beijingTodayYmd();
            if (!activeDate || activeDate >= todayStr) return null;
            return (
              <span className="rwb-mkt-meta" data-tooltip={`当前显示前一交易日 ${activeDate} 榜单`}>
                {activeDate.slice(5)}
              </span>
            );
          })()}
        </div>
        <a className="rwb-mkt-sec-link" href="#/market?view=ranking">综合排名 →</a>
      </div>
      <div className="rwb-mkt-rank-list">
        {moverRows.length ? (
          moverRows.map((r, idx) => {
            const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
            return (
              <div key={r.symbol} className={`rwb-mkt-rank-row${previewSymbol === r.symbol ? ' is-active' : ''}`}>
                <span className="rwb-mkt-rank-idx">{idx + 1}</span>
                <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                <button
                  type="button"
                  className="rwb-mkt-rank-trigger"
                  data-mkt-preview={r.symbol}
                  onClick={() => onOpenPreview(r.symbol, r.name, siblings)}
                >
                  <span className="rwb-mkt-rank-name" data-tooltip={`${r.name} ${r.symbol}`}>
                    <span className="rwb-mkt-rank-name-text">{r.name}</span>
                    {isHolding ? <HoldingBadge /> : null}
                    <small>{r.symbol}</small>
                  </span>
                  <span className="rwb-mkt-rank-tag">{r.tag}</span>
                  <span className="rwb-mkt-rank-sub" data-tooltip={r.sub}>{r.sub}</span>
                  <strong className={`rwb-mkt-rank-pct tone-${r.tone}`}>{r.right}</strong>
                </button>
              </div>
            );
          })
        ) : loading ? (
          <HubSkeleton kind="rows" count={8} />
        ) : (
          <EmptyAction text="暂无排行数据" onAction={onRefresh} />
        )}
      </div>
    </section>
  );
});

interface HoldingWatchRow {
  symbol: string;
  name: string;
  isHolding: boolean;
  isWatched: boolean;
  price: number | null;
  changePct: number | null;
  change5mPct: number | null;
  amount: number | null;
  turnoverPct: number | null;
  vetoReasons: string[];
}

const HoldingsWatchlistCard = memo(function HoldingsWatchlistCard({
  allQuotes,
  holdingsBySymbol,
  vetoesBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  secondaryLoading = false,
  onToggleWatchlist,
  onOpenPreview,
}: {
  allQuotes: AnyRow[];
  holdingsBySymbol?: Record<string, AnyRow> | null;
  vetoesBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  secondaryLoading?: boolean;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
}) {
  const [filterMode, setFilterMode] = useState<'all' | 'holdings' | 'watchlist'>('all');

  const { holdingRows, watchlistOnlyRows, summary } = useMemo(() => {
    const quoteByKey = new Map<string, AnyRow>();
    for (const q of allQuotes) {
      if (!q || typeof q !== 'object') continue;
      const norm = normalizeSymbol(q);
      if (norm) quoteByKey.set(norm, q);
      const c6 = extractCode6(norm || q);
      if (c6 && !quoteByKey.has(c6)) quoteByKey.set(c6, q);
    }

    const buildRow = (rawSym: string, holdingRec: AnyRow | null): HoldingWatchRow | null => {
      const sym = normalizeSymbol({ symbol: rawSym }) || String(rawSym || '').trim().toUpperCase();
      if (!sym) return null;
      const c6 = extractCode6(sym);
      const q = quoteByKey.get(sym) || quoteByKey.get(c6) || null;
      const vetoRec = matchSymbolRecord(vetoesBySymbol, sym);
      const vetoReasons = Array.isArray(vetoRec?.reasons)
        ? vetoRec.reasons.map((x: unknown) => String(x || '').trim()).filter(Boolean)
        : Array.isArray(holdingRec?.veto_reasons)
          ? holdingRec.veto_reasons.map((x: unknown) => String(x || '').trim()).filter(Boolean)
          : [];
      return {
        symbol: sym,
        name: cleanSecurityName(q?.name || holdingRec?.name || sym),
        isHolding: Boolean(holdingRec),
        isWatched: isWatchedSymbol(sym, watchedSet),
        price: toNum(q?.price ?? holdingRec?.latest_close),
        changePct: toNum(q?.change_pct),
        change5mPct: toNum(q?.change_5m_pct),
        amount: toNum(q?.amount),
        turnoverPct: toNum(q?.turnover_rate_pct),
        vetoReasons,
      };
    };

    const seenHoldingKeys = new Set<string>();
    const holdingsList: HoldingWatchRow[] = [];
    if (holdingsBySymbol && typeof holdingsBySymbol === 'object') {
      for (const [k, rec] of Object.entries(holdingsBySymbol)) {
        const rawSym = String(rec?.symbol || k || '').trim();
        const row = buildRow(rawSym, rec);
        if (!row) continue;
        const c6 = extractCode6(row.symbol);
        if (seenHoldingKeys.has(row.symbol) || (c6 && seenHoldingKeys.has(c6))) continue;
        seenHoldingKeys.add(row.symbol);
        if (c6) seenHoldingKeys.add(c6);
        holdingsList.push(row);
      }
    }
    holdingsList.sort((a, b) => Math.abs(b.changePct ?? -1) - Math.abs(a.changePct ?? -1));

    // Deduplicate watchedSet (which stores both '600519.SH' and '600519')
    const rawWatched = watchedSet instanceof Set ? Array.from(watchedSet) : [];
    const preferredWatched = [...rawWatched].sort((a, b) => Number(b.includes('.')) - Number(a.includes('.')));
    const seenWatchKeys = new Set<string>();
    const watchOnly: HoldingWatchRow[] = [];
    for (const raw of preferredWatched) {
      const sym = normalizeSymbol({ symbol: raw });
      if (!sym) continue;
      const c6 = extractCode6(sym);
      if (seenHoldingKeys.has(sym) || (c6 && seenHoldingKeys.has(c6))) continue;
      if (seenWatchKeys.has(sym) || (c6 && seenWatchKeys.has(c6))) continue;
      seenWatchKeys.add(sym);
      if (c6) seenWatchKeys.add(c6);
      const row = buildRow(sym, null);
      if (row) watchOnly.push(row);
    }
    watchOnly.sort((a, b) => Math.abs(b.changePct ?? -1) - Math.abs(a.changePct ?? -1));

    let up = 0;
    let down = 0;
    let pctSum = 0;
    let pctCount = 0;
    for (const h of holdingsList) {
      if (h.changePct === null) continue;
      if (h.changePct > 0) up += 1;
      else if (h.changePct < 0) down += 1;
      pctSum += h.changePct;
      pctCount += 1;
    }

    return {
      holdingRows: holdingsList,
      watchlistOnlyRows: watchOnly,
      summary: {
        total: holdingsList.length,
        up,
        down,
        avgPct: pctCount > 0 ? pctSum / pctCount : null,
      },
    };
  }, [allQuotes, holdingsBySymbol, vetoesBySymbol, watchedSet]);

  const visibleRows = useMemo(() => {
    if (filterMode === 'holdings') return holdingRows;
    if (filterMode === 'watchlist') {
      const watchedHoldings = holdingRows.filter((r) => r.isWatched);
      return [...watchedHoldings, ...watchlistOnlyRows].slice(0, 12);
    }
    return [...holdingRows, ...watchlistOnlyRows].slice(0, 12);
  }, [filterMode, holdingRows, watchlistOnlyRows]);

  const siblings = useMemo(
    () => visibleRows.map((r) => ({ symbol: r.symbol, name: r.name })),
    [visibleRows],
  );

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-holdings-watchlist">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>持仓与自选动态</h2>
          {summary.total > 0 ? (
            <span
              className="rwb-mkt-hw-summary"
              data-mkt-holdings-summary=""
              data-tooltip={`当前活跃持仓 ${summary.total} 只：上涨 ${summary.up} / 下跌 ${summary.down}`}
            >
              <em className="tone-up">{summary.up}↑</em>/<em className="tone-down">{summary.down}↓</em>
              {summary.avgPct !== null ? (
                <>
                  {' · '}均 <em className={`tone-${toneOf(summary.avgPct)}`}>{fmtSignedPct(summary.avgPct)}</em>
                </>
              ) : null}
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-controls">
          <div className="rwb-mkt-seg" role="group" aria-label="持仓与自选筛选">
            <button
              type="button"
              className={`rwb-mkt-seg-btn${filterMode === 'all' ? ' is-active' : ''}`}
              data-mkt-hw-filter="all"
              onClick={() => setFilterMode('all')}
            >
              全部
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${filterMode === 'holdings' ? ' is-active' : ''}`}
              data-mkt-hw-filter="holdings"
              onClick={() => setFilterMode('holdings')}
            >
              仅持仓{holdingRows.length ? ` (${holdingRows.length})` : ''}
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${filterMode === 'watchlist' ? ' is-active' : ''}`}
              data-mkt-hw-filter="watchlist"
              onClick={() => setFilterMode('watchlist')}
            >
              仅自选
            </button>
          </div>
          <a className="rwb-mkt-sec-link" href="#/simulation/journal">账本 →</a>
        </div>
      </div>

      <div className="rwb-mkt-hw-list">
        {visibleRows.length ? (
          visibleRows.map((r) => {
            const tone = toneOf(r.changePct);
            const hasVeto = r.vetoReasons.length > 0;
            const subText =
              r.change5mPct !== null && Math.abs(r.change5mPct) >= 0.3
                ? `5分 ${fmtSignedPct(r.change5mPct)}`
                : r.amount !== null
                  ? fmtMoney(r.amount)
                  : r.turnoverPct !== null
                    ? `换手 ${r.turnoverPct.toFixed(1)}%`
                    : '—';
            return (
              <div
                key={r.symbol}
                className={`rwb-mkt-hw-row${r.isHolding ? ' is-holding' : ''}${previewSymbol === r.symbol ? ' is-active' : ''}`}
                data-mkt-hw-symbol={r.symbol}
              >
                <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                <button
                  type="button"
                  className="rwb-mkt-hw-trigger"
                  data-mkt-preview={r.symbol}
                  onClick={() => onOpenPreview(r.symbol, r.name, siblings)}
                >
                  <span className="rwb-mkt-hw-id">
                    <span className="rwb-mkt-hw-name" data-tooltip={`${r.name} ${r.symbol}`}>{r.name}</span>
                    {r.isHolding ? <HoldingBadge /> : null}
                    {hasVeto ? (
                      <span
                        className="rwb-mkt-veto-tag"
                        data-mkt-veto-badge=""
                        data-tooltip={`PIT 排雷红线：${r.vetoReasons.join(' · ')}`}
                      >
                        <ShellIcon name="warning" className="ui-icon" />
                        <span>排雷</span>
                      </span>
                    ) : null}
                    <small>{r.symbol}</small>
                  </span>
                  <span className="rwb-mkt-hw-sub" data-tooltip={subText}>{subText}</span>
                  <span className={`rwb-mkt-hw-px tone-${tone}`}>{fmtPrice(r.price)}</span>
                  <strong className={`rwb-mkt-hw-pct tone-${tone}`}>{fmtSignedPct(r.changePct)}</strong>
                </button>
              </div>
            );
          })
        ) : loading ? (
          <HubSkeleton kind="rows" count={6} />
        ) : (
          <div className="rwb-mkt-empty">
            <span>
              {filterMode === 'holdings'
                ? '暂无活跃策略持仓记录'
                : filterMode === 'watchlist'
                  ? '暂无自选标的动态'
                  : '暂无持仓或自选标的动态'}
            </span>
            <a className="rwb-mkt-sec-link" href="#/assets">添加自选 →</a>
            <a className="rwb-mkt-sec-link" href="#/simulation/journal">登记持仓 →</a>
          </div>
        )}
      </div>
    </section>
  );
});

export interface MarketDashboardViewProps {
  globalIndices: AnyRow[];
  crossAssetItems: AnyRow[];
  crossAssetByCode: Record<string, AnyRow>;
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  limitUpDate: string;
  quotesTradeDate: string;
  quotesPreviousSession: boolean;
  prevDayTotalAmount?: number | null;
  prevDayTurnoverDate?: string;
  southboundAnchor?: MarketSouthboundAnchor | null;
  marginAnchor?: MarketMarginAnchor | null;
  industryFlows: AnyRow[];
  flowsTradeDate: string;
  flowsPreviousSession: boolean;
  flowsFallbackPeriod: string;
  scaleSeriesByCode: Record<string, AnyRow[]>;
  holdingsBySymbol?: Record<string, AnyRow> | null;
  vetoesBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  secondaryLoading?: boolean;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}

export const MarketDashboardView = memo(function MarketDashboardView({
  globalIndices,
  crossAssetItems,
  crossAssetByCode,
  allQuotes,
  limitUpRows,
  limitUpDate,
  quotesTradeDate,
  quotesPreviousSession,
  prevDayTotalAmount,
  prevDayTurnoverDate,
  southboundAnchor,
  marginAnchor,
  industryFlows,
  flowsTradeDate,
  flowsPreviousSession,
  flowsFallbackPeriod,
  scaleSeriesByCode,
  holdingsBySymbol,
  vetoesBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  secondaryLoading = false,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: MarketDashboardViewProps) {
  const [leftTab, setLeftTab] = useState<'breadth' | 'scale'>('breadth');

  const leftTitleTabs = (
    <div className="rwb-mkt-mini-tabs" role="tablist" aria-label="A 股广度与规模风向标">
      <button
        type="button"
        role="tab"
        aria-selected={leftTab === 'breadth'}
        className={`rwb-mkt-mini-tab${leftTab === 'breadth' ? ' is-active' : ''}`}
        data-mkt-left-tab="breadth"
        onClick={() => setLeftTab('breadth')}
      >
        A 股广度
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={leftTab === 'scale'}
        className={`rwb-mkt-mini-tab${leftTab === 'scale' ? ' is-active' : ''}`}
        data-mkt-left-tab="scale"
        onClick={() => setLeftTab('scale')}
      >
        规模风向标
      </button>
    </div>
  );

  return (
    <>
      <GlobalIndicesSection globalIndices={globalIndices} loading={loading} onRefresh={onRefresh} />
      <CrossAssetTapeSection crossAssetItems={crossAssetItems} crossAssetByCode={crossAssetByCode} />
      <div className="rwb-mkt-grid-2">
        <div className="rwb-mkt-tabbed-pane">
          {leftTab === 'breadth' ? (
            <BreadthCard
              allQuotes={allQuotes}
              limitUpRows={limitUpRows}
              quotesTradeDate={quotesTradeDate}
              quotesPreviousSession={quotesPreviousSession}
              prevDayTotalAmount={prevDayTotalAmount}
              prevDayTurnoverDate={prevDayTurnoverDate}
              southboundAnchor={southboundAnchor}
              marginAnchor={marginAnchor}
              titleSlot={leftTitleTabs}
            />
          ) : (
            <ScaleBarometerCard
              scaleSeriesByCode={scaleSeriesByCode}
              loading={loading || secondaryLoading}
              onRefresh={onRefresh}
              titleSlot={leftTitleTabs}
            />
          )}
        </div>
        <HoldingsWatchlistCard
          allQuotes={allQuotes}
          holdingsBySymbol={holdingsBySymbol}
          vetoesBySymbol={vetoesBySymbol}
          watchedSet={watchedSet}
          previewSymbol={previewSymbol}
          loading={loading}
          onToggleWatchlist={onToggleWatchlist}
          onOpenPreview={onOpenPreview}
        />
      </div>
      <div className="rwb-mkt-grid-2">
        <SectorFlowsCard
          industryFlows={industryFlows}
          flowsTradeDate={flowsTradeDate}
          flowsPreviousSession={flowsPreviousSession}
          flowsFallbackPeriod={flowsFallbackPeriod}
          loading={loading}
          onRefresh={onRefresh}
        />
        <MoversCard
          allQuotes={allQuotes}
          limitUpRows={limitUpRows}
          limitUpDate={limitUpDate}
          quotesTradeDate={quotesTradeDate}
          quotesPreviousSession={quotesPreviousSession}
          holdingsBySymbol={holdingsBySymbol}
          watchedSet={watchedSet}
          previewSymbol={previewSymbol}
          loading={loading || secondaryLoading}
          onToggleWatchlist={onToggleWatchlist}
          onOpenPreview={onOpenPreview}
          onRefresh={onRefresh}
        />
      </div>
    </>
  );
});
