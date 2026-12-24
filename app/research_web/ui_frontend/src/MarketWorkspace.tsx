import React, { useCallback, useEffect } from 'react';
import { MarketBriefPushModal } from './MarketBriefPushModal';
import { CompactPulse, CompactStatus, MarketDashboardView, PitSoilBadge } from './MarketDashboardView';
import { MarketPreviewDrawer } from './MarketPreviewDrawer';
import { MarketRankingView } from './MarketRankingView';
import { MarketSectorsView } from './MarketSectorsView';
import { buildMarketRecapPrompt, handoffPromptToFinGPT } from './market-handoffs';
import {
  AnyRow,
  STAGE_NAMES,
  assetHref,
  computeMarketBreadth,
  computeTurnoverComparison,
  fmtSignedNum,
  toneOf,
} from './market-metrics';
import { sanitizeHref } from './workspace-utils';
import type { MarketHubProps, MarketHubView, MarketWorkspaceProps } from './workspace-types';

const NOOP = () => {};

/** Accessible table column header helper preserving scope="col". */
export function MarketTableHeaderCell({ className, children, ...rest }: React.ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th scope="col" className={className} {...rest}>
      {children}
    </th>
  );
}

/** Compatibility export for macro pulse telemetry strip. */
export function MacroPulse({
  macroSixCycle,
  macroUsdLiquidity,
  macroForeignSentiment,
}: {
  macroSixCycle: AnyRow[];
  macroUsdLiquidity: AnyRow[];
  macroForeignSentiment: AnyRow[];
}) {
  const six = macroSixCycle.length ? macroSixCycle[macroSixCycle.length - 1] : null;
  const usd = macroUsdLiquidity.length ? macroUsdLiquidity[macroUsdLiquidity.length - 1] : null;
  const cds = macroForeignSentiment.length ? macroForeignSentiment[macroForeignSentiment.length - 1] : null;
  const parts: React.ReactNode[] = [];
  if (six) parts.push(<span key="six">Stage {String(six.stage ?? '—')} {six.stage_name || STAGE_NAMES[Number(six.stage)] || ''}</span>);
  if (six?.money_dr007_smoothed != null) parts.push(<span key="dr007">DR007 {Number(six.money_dr007_smoothed).toFixed(2)}%</span>);
  if (usd?.total != null) {
    parts.push(<span key="usd">美元流动性 <em className={`tone-${toneOf(usd.total)}`}>{fmtSignedNum(usd.total)}</em></span>);
  }
  if (cds?.china_cds != null) parts.push(<span key="cds">5Y CDS {Number(cds.china_cds).toFixed(1)}bp</span>);
  if (!parts.length) return null;
  return (
    <a className="rwb-mkt-pulse-pill is-leading" href={sanitizeHref('#/simulation/macro') || '#/simulation/macro'}>
      {parts.map((p, idx) => (
        <React.Fragment key={idx}>
          {idx > 0 ? <i>·</i> : null}
          {p}
        </React.Fragment>
      ))}
    </a>
  );
}

export function MarketWorkspace(rawProps: MarketWorkspaceProps) {
  const props: Partial<MarketHubProps> & AnyRow = rawProps.hub ? { ...rawProps, ...rawProps.hub } : rawProps;
  const allQuotes = props.allQuotes ?? [];
  const limitUpRows = props.limitUpRows ?? [];
  const previewSymbol = props.previewSymbol ?? '';
  const previewName = props.previewName ?? '';
  const briefPushOpen = Boolean(props.briefPushOpen);
  const accountNamespace = props.accountNamespace || 'single-user';
  const onRefresh = props.onRefresh ?? NOOP;
  const onToggleWatchlist = props.onToggleWatchlist ?? NOOP;
  const onOpenPreview = props.onOpenPreview ?? NOOP;
  const onStepPreview = props.onStepPreview ?? NOOP;
  const onClosePreview = props.onClosePreview ?? NOOP;

  const handleOpenRecap = useCallback(() => {
    if (props.onOpenRecap) {
      props.onOpenRecap();
      return;
    }
    const breadth = computeMarketBreadth(allQuotes, limitUpRows);
    const turnover = computeTurnoverComparison(
      breadth.totalAmount,
      props.prevDayTotalAmount ?? null,
      undefined,
      Boolean(props.quotesPreviousSession),
    );
    handoffPromptToFinGPT(accountNamespace, buildMarketRecapPrompt(props as AnyRow, breadth, turnover));
  }, [props, allQuotes, limitUpRows, accountNamespace]);

  useEffect(() => {
    if (!previewSymbol || briefPushOpen) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      const el = ev.target as HTMLElement | null;
      const tag = String(el?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || el?.isContentEditable) return;
      if (ev.key === 'Escape') {
        ev.preventDefault();
        onClosePreview();
      } else if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault();
        onStepPreview(ev.key === 'ArrowDown' ? 1 : -1);
      } else if ((ev.key === 's' || ev.key === 'S') && !ev.metaKey && !ev.ctrlKey) {
        ev.preventDefault();
        onToggleWatchlist(previewSymbol, previewName || previewSymbol);
      } else if (ev.key === 'Enter' && tag !== 'a' && !ev.metaKey && !ev.ctrlKey) {
        ev.preventDefault();
        if (globalThis.location) globalThis.location.hash = assetHref(previewSymbol, 'stock');
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [previewSymbol, previewName, briefPushOpen, onClosePreview, onStepPreview, onToggleWatchlist]);

  const resolvedView: MarketHubView =
    props.activeView === 'ranking' || props.activeView === 'sectors' ? props.activeView : 'dashboard';
  const prevSessionDate = props.quotesPreviousSession ? props.quotesTradeDate : undefined;

  return (
    <div className={`rwb-mkt-hub${previewSymbol ? ' has-drawer' : ''}`} data-market-hub={resolvedView} data-rwb-react-market="true">
      {resolvedView !== 'ranking' ? (
        <header className="rwb-mkt-topbar rwb-sticky-page-head">
          <div className="rwb-mkt-title-block">
            {resolvedView !== 'dashboard' ? <CompactPulse allQuotes={allQuotes} limitUpRows={limitUpRows} /> : null}
            <PitSoilBadge pitOverview={props.pitOverview} />
          </div>
          <CompactStatus
            activeView={resolvedView}
            loading={Boolean(props.loading)}
            livePollingActive={Boolean(props.livePollingActive)}
            lastUpdatedAt={props.lastUpdatedAt ?? ''}
            previousSessionDate={prevSessionDate}
            onRefresh={onRefresh}
            onOpenRecap={handleOpenRecap}
            onOpenBriefPush={props.onOpenBriefPush}
          />
        </header>
      ) : null}

      {props.legacyQuotesBanner ? (
        <div className="rwb-mkt-banner">
          全市场沪深北个股行情表已整合至「资产 → 股票」终端（支持自定义指标与同屏矩阵）。
          <a href={sanitizeHref('#/assets?tab=stocks') || '#/assets?tab=stocks'}>立即前往 →</a>
        </div>
      ) : null}

      <div className="rwb-mkt-body" key={resolvedView} role="region" tabIndex={0} aria-label="市场视图区域">
        {resolvedView === 'ranking' ? (
          <MarketRankingView
            allQuotes={allQuotes} limitUpRows={limitUpRows} holdingsBySymbol={props.holdingsBySymbol}
            watchedSet={props.watchedSet} previewSymbol={previewSymbol} loading={Boolean(props.loading)}
            livePollingActive={Boolean(props.livePollingActive)} lastUpdatedAt={props.lastUpdatedAt ?? ''}
            previousSessionDate={prevSessionDate}
            overseasQuotesByMarket={props.overseasQuotesByMarket}
            overseasLoadingByMarket={props.overseasLoadingByMarket}
            onLoadOverseasFeatured={props.onLoadOverseasFeatured}
            onOpenDetail={props.onOpenDetail}
            onToggleWatchlist={onToggleWatchlist}
            onOpenPreview={onOpenPreview} onRefresh={onRefresh}
            onOpenRecap={handleOpenRecap} onOpenBriefPush={props.onOpenBriefPush}
          />
        ) : resolvedView === 'sectors' ? (
          <MarketSectorsView
            limitUpRows={limitUpRows} limitUpDate={props.limitUpDate ?? ''}
            brokenLimitRows={props.brokenLimitRows ?? []} limitDownRows={props.limitDownRows ?? []}
            prevLimitUpRows={props.prevLimitUpRows ?? []} dailyBillboardRows={props.dailyBillboardRows ?? []}
            sentimentDate={props.sentimentDate ?? ''} sentimentLoading={Boolean(props.sentimentLoading)}
            swIndustries={props.swIndustries ?? null} swIndustriesLoading={Boolean(props.swIndustriesLoading)}
            logicThemes={props.logicThemes ?? []} accountNamespace={accountNamespace}
            sectorKind={props.sectorKind ?? 'industry'} sectorPeriod={props.sectorPeriod ?? 'today'}
            sectorFlowsByKey={props.sectorFlowsByKey ?? {}} industryFlows={props.industryFlows ?? []}
            selectedBoardId={props.selectedBoardId ?? ''} selectedBoardName={props.selectedBoardName ?? ''}
            boardMembersById={props.boardMembersById ?? {}} boardMembersLoading={Boolean(props.boardMembersLoading)}
            allQuotes={allQuotes} holdingsBySymbol={props.holdingsBySymbol} watchedSet={props.watchedSet}
            previewSymbol={previewSymbol} loading={Boolean(props.loading)}
            onSelectSectorKind={props.onSelectSectorKind ?? NOOP} onSelectSectorPeriod={props.onSelectSectorPeriod ?? NOOP}
            onSelectBoard={props.onSelectBoard ?? NOOP} onCloseBoard={props.onCloseBoard ?? NOOP}
            onAskBoardFinGPT={props.onAskBoardFinGPT} onSendToLogicIntake={props.onSendToLogicIntake}
            onToggleWatchlist={onToggleWatchlist} onOpenPreview={onOpenPreview} onRefresh={onRefresh}
          />
        ) : (
          <MarketDashboardView
            globalIndices={props.globalIndices ?? []} crossAssetItems={props.crossAssetItems ?? []}
            crossAssetByCode={props.crossAssetByCode ?? {}} allQuotes={allQuotes}
            limitUpRows={limitUpRows} limitUpDate={props.limitUpDate ?? ''}
            quotesTradeDate={props.quotesTradeDate ?? ''} quotesPreviousSession={Boolean(props.quotesPreviousSession)}
            prevDayTotalAmount={props.prevDayTotalAmount} prevDayTurnoverDate={props.prevDayTurnoverDate}
            southboundAnchor={props.southboundAnchor ?? null} marginAnchor={props.marginAnchor ?? null}
            industryFlows={props.industryFlows ?? []} flowsTradeDate={props.flowsTradeDate ?? ''}
            flowsPreviousSession={Boolean(props.flowsPreviousSession)} flowsFallbackPeriod={props.flowsFallbackPeriod ?? ''}
            scaleSeriesByCode={props.scaleSeriesByCode ?? {}} holdingsBySymbol={props.holdingsBySymbol}
            vetoesBySymbol={props.vetoesBySymbol} watchedSet={props.watchedSet}
            previewSymbol={previewSymbol} loading={Boolean(props.loading)}
            secondaryLoading={Boolean(props.secondaryLoading)}
            onToggleWatchlist={onToggleWatchlist} onOpenPreview={onOpenPreview} onRefresh={onRefresh}
          />
        )}
      </div>

      <MarketPreviewDrawer
        symbol={previewSymbol} previewName={previewName} previewTab={props.previewTab ?? 'kline'}
        previewList={props.previewList ?? []} allQuotes={allQuotes} limitUpRows={limitUpRows}
        previewBarsBySymbol={props.previewBarsBySymbol ?? {}} previewTsBySymbol={props.previewTsBySymbol ?? {}}
        previewLoading={Boolean(props.previewLoading)} previewTsLoading={Boolean(props.previewTsLoading)}
        watchedSet={props.watchedSet} holdingsBySymbol={props.holdingsBySymbol}
        vetoesBySymbol={props.vetoesBySymbol} logicThemes={props.logicThemes}
        accountNamespace={accountNamespace} onChangeTab={props.onPreviewTab ?? NOOP}
        onStep={onStepPreview} onClose={onClosePreview} onOpenDetail={props.onOpenDetail}
        onToggleWatchlist={onToggleWatchlist} onAskStockAnomaly={props.onAskStockAnomaly}
        onSendToLogicIntake={props.onSendToLogicIntake}
      />

      <MarketBriefPushModal
        open={briefPushOpen} loading={Boolean(props.briefPushLoading)} sending={Boolean(props.briefPushSending)}
        preview={props.briefPushPreview} error={props.briefPushError}
        onClose={props.onCloseBriefPush ?? NOOP} onSend={props.onSendBriefPush ?? NOOP}
      />
    </div>
  );
}

export const MarketHubWorkspace = MarketWorkspace;
