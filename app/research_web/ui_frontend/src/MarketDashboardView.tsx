import React, { memo, useMemo, useState } from 'react';
import { RefreshButton, TightSelect } from './components';
import { VirtualList } from './components/VirtualList';
import { ShellIcon } from './icons';
import {
  AnyRow,
  CROSS_ASSET_ETFS,
  SCOPE_OPTIONS,
  assetHref,
  beijingTodayYmd,
  computeMarketBreadth,
  computeTurnoverComparison,
  filterQuotesByScope,
  fmtMoney,
  fmtPrice,
  fmtSignedPct,
  matchSymbolRecord,
  toNum,
  toneOf,
} from './market-metrics';
import { BreadthHistogram, formatCapitalAnchorMoney } from './market_dashboard_parts/BreadthHistogram';
import { GlobalIndicesSection } from './market_dashboard_parts/GlobalIndicesSection';
import {
  CompactPulse,
  EmptyAction,
  HubSkeleton,
  ScopePills,
  WatchlistStarBtn,
  isWatchedSymbol,
} from './market_dashboard_parts/MarketPrimitives';
import { ScaleBarometerCard } from './market_dashboard_parts/ScaleBarometerCard';
import { SectorFlowsCard } from './market_dashboard_parts/SectorFlowsCard';
import {
  buildHoldingsWatchlistModel,
  buildMoverRows,
  buildTopAmountRows,
} from './market_dashboard_parts/dashboardModels';
import { isMarketDocumentHidden, useMarketVisibilityPaused } from './market_dashboard_parts/visibilityGuard';
import { sanitizeHref } from './workspace-utils';
import type { MarketHubView, PitCockpitOverviewData } from './workspace-types';

export {
  CompactPulse,
  EmptyAction,
  HubSkeleton,
  ScopePills,
  WatchlistStarBtn,
  isMarketDocumentHidden,
  isWatchedSymbol,
  useMarketVisibilityPaused,
};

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

export function HoldingBadge({ tooltip }: { tooltip?: string }) {
  return (
    <span className="rwb-mkt-holding-tag" data-mkt-holding-badge="" data-tooltip={tooltip || '当前活跃持仓标的'}>
      持仓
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
  const visibilityPaused = useMarketVisibilityPaused();
  const effectiveLive = livePollingActive && !visibilityPaused;
  const shortPrev = previousSessionDate ? previousSessionDate.slice(5) : '';
  const stamp = previousSessionDate
    ? `盘前 · ${shortPrev} 收盘`
    : lastUpdatedAt || (loading ? '同步中' : '—');
  const liveTitle = previousSessionDate
    ? `A 股尚未开盘，当前展示前一交易日（${previousSessionDate}）数据，开盘后将自动切换为实时行情`
    : visibilityPaused
      ? '后台标签页已暂停实时刷新，切回前台自动恢复'
      : effectiveLive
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
      <span
        className={`rwb-mkt-live-badge${effectiveLive ? ' is-live' : ''}`}
        data-visibility-paused={visibilityPaused ? 'true' : 'false'}
        data-tooltip={liveTitle}
      >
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
      <BreadthHistogram
        up={breadth.up}
        flat={breadth.flat}
        down={breadth.down}
        totalValid={breadth.totalValid}
        bins={breadth.bins}
      />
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
  const topAmountRows = useMemo(
    () => (moverTab === 'amount' ? buildTopAmountRows(allQuotes, 10) : []),
    [allQuotes, moverTab],
  );
  const moverRows = useMemo(
    () => buildMoverRows(moverTab, allBreadth, limitUpRows, topAmountRows),
    [moverTab, allBreadth, limitUpRows, topAmountRows],
  );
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
      {moverRows.length ? (
        <VirtualList
          items={moverRows}
          className="rwb-mkt-rank-list"
          estimatedItemHeight={38}
          viewportHeight={440}
          threshold={30}
          getKey={(r) => r.symbol}
          renderItem={(r, idx) => {
            const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
            return (
              <div className={`rwb-mkt-rank-row${previewSymbol === r.symbol ? ' is-active' : ''}`}>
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
          }}
        />
      ) : loading ? (
        <div className="rwb-mkt-rank-list">
          <HubSkeleton kind="rows" count={8} />
        </div>
      ) : (
        <div className="rwb-mkt-rank-list">
          <EmptyAction text="暂无排行数据" onAction={onRefresh} />
        </div>
      )}
    </section>
  );
});

const HoldingsWatchlistCard = memo(function HoldingsWatchlistCard({
  allQuotes,
  holdingsBySymbol,
  vetoesBySymbol,
  watchedSet,
  previewSymbol,
  loading,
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

  const { holdingRows, watchlistOnlyRows, summary } = useMemo(
    () => buildHoldingsWatchlistModel(allQuotes, holdingsBySymbol, vetoesBySymbol, watchedSet),
    [allQuotes, holdingsBySymbol, vetoesBySymbol, watchedSet],
  );

  const visibleRows = useMemo(() => {
    if (filterMode === 'holdings') return holdingRows;
    if (filterMode === 'watchlist') {
      const watchedHoldings = holdingRows.filter((r) => r.isWatched);
      return [...watchedHoldings, ...watchlistOnlyRows];
    }
    return [...holdingRows, ...watchlistOnlyRows];
  }, [filterMode, holdingRows, watchlistOnlyRows]);

  const siblings = useMemo(
    () => visibleRows.slice(0, 60).map((r) => ({ symbol: r.symbol, name: r.name })),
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

      {visibleRows.length ? (
        <VirtualList
          items={visibleRows}
          className="rwb-mkt-hw-list"
          estimatedItemHeight={40}
          viewportHeight={440}
          threshold={24}
          getKey={(r) => r.symbol}
          renderItem={(r) => {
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
          }}
        />
      ) : loading ? (
        <div className="rwb-mkt-hw-list">
          <HubSkeleton kind="rows" count={6} />
        </div>
      ) : (
        <div className="rwb-mkt-hw-list">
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
        </div>
      )}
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
