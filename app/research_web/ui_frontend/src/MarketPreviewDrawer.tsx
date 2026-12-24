import React, { memo, useMemo } from 'react';
import { HoldingBadge, HubSkeleton, WatchlistStarBtn, isWatchedSymbol } from './MarketDashboardView';
import { ShellIcon } from './icons';
import { buildStockAnomalyPrompt, handoffPromptToFinGPT, handoffToLogicIntake } from './market-handoffs';
import {
  AnyRow,
  assetHref,
  cleanSecurityName,
  extractCode6,
  fmtMoney,
  fmtPrice,
  fmtSignedNum,
  fmtSignedPct,
  matchLogicThemesForSymbol,
  matchSymbolRecord,
  toNum,
  toneOf,
} from './market-metrics';
import { sanitizeHref } from './workspace-utils';
import type { MarketHubProps } from './workspace-types';

export interface MarketPreviewDrawerProps {
  symbol: string;
  previewName: string;
  previewTab: 'timeshare' | 'kline';
  previewList: Array<{ symbol: string; name: string }>;
  allQuotes: AnyRow[];
  limitUpRows?: AnyRow[];
  previewBarsBySymbol: Record<string, AnyRow[]>;
  previewTsBySymbol: Record<string, AnyRow>;
  previewLoading: boolean;
  previewTsLoading: boolean;
  watchedSet: Set<string> | null | undefined;
  holdingsBySymbol?: Record<string, AnyRow> | null;
  vetoesBySymbol?: Record<string, AnyRow> | null;
  logicThemes?: AnyRow[];
  accountNamespace?: string;
  onChangeTab: (tab: 'timeshare' | 'kline') => void;
  onStep: (delta: number) => void;
  onClose: () => void;
  onOpenDetail?: MarketHubProps['onOpenDetail'];
  onToggleWatchlist: (symbol: string, name: string) => void;
  onAskStockAnomaly?: (
    quoteOrItem: Record<string, any> | string,
    extra?: {
      veto?: Record<string, any> | null;
      themes?: Array<Record<string, any>>;
      isHolding?: boolean;
      limitUpRow?: Record<string, any> | null;
    },
  ) => void;
  onSendToLogicIntake?: (payload: {
    title: string;
    text: string;
    target_symbol?: string;
    source_label?: string;
    origin_href?: string;
    evidence_tier?: 'L0' | 'L1' | 'L2';
    doc_date?: string;
    target_theme_slug?: string;
  }) => void;
}

export const MarketPreviewDrawer = memo(function MarketPreviewDrawer({
  symbol,
  previewName,
  previewTab,
  previewList,
  allQuotes,
  limitUpRows = [],
  previewBarsBySymbol,
  previewTsBySymbol,
  previewLoading,
  previewTsLoading,
  watchedSet,
  holdingsBySymbol,
  vetoesBySymbol,
  logicThemes = [],
  accountNamespace = 'single-user',
  onChangeTab,
  onStep,
  onClose,
  onOpenDetail,
  onToggleWatchlist,
  onAskStockAnomaly,
  onSendToLogicIntake,
}: MarketPreviewDrawerProps) {
  const c6 = extractCode6(symbol);
  const q = useMemo(
    () => (symbol ? allQuotes.find((r) => r.asset === symbol || extractCode6(r) === c6) || null : null),
    [allQuotes, symbol, c6],
  );
  const name = cleanSecurityName(q?.name || previewName || symbol);

  const holdingRec = useMemo(() => (symbol ? matchSymbolRecord(holdingsBySymbol, symbol) : null), [holdingsBySymbol, symbol]);
  const vetoRec = useMemo(() => (symbol ? matchSymbolRecord(vetoesBySymbol, symbol) : null), [vetoesBySymbol, symbol]);
  const matchedThemes = useMemo(
    () => (symbol ? matchLogicThemesForSymbol(logicThemes, symbol, name) : []),
    [logicThemes, symbol, name],
  );
  const limitUpRow = useMemo(
    () => (symbol ? limitUpRows.find((r) => r?.symbol === symbol || extractCode6(r) === c6) || null : null),
    [limitUpRows, symbol, c6],
  );

  if (!symbol) return null;

  const isHolding = Boolean(holdingRec);
  const isWatched = isWatchedSymbol(symbol, watchedSet);
  const vetoReasons: string[] = Array.isArray(vetoRec?.reasons)
    ? vetoRec.reasons.map((x: unknown) => String(x || '').trim()).filter(Boolean)
    : Array.isArray(holdingRec?.veto_reasons)
      ? holdingRec.veto_reasons.map((x: unknown) => String(x || '').trim()).filter(Boolean)
      : [];

  const price = toNum(q?.price);
  const pct = toNum(q?.change_pct);
  const chg = toNum(q?.change);
  const tone = toneOf(pct);

  const rawBars = Array.isArray(previewBarsBySymbol?.[symbol]) ? previewBarsBySymbol[symbol] : [];
  const bars = rawBars
    .map((b) => ({
      date: String(b?.date || b?.['时间'] || '').slice(0, 10),
      close: toNum(b?.close ?? b?.['收盘价']),
    }))
    .filter((b): b is { date: string; close: number } => Boolean(b.date && b.close !== null))
    .slice(-60);

  const tsTimeline = previewTsBySymbol?.[symbol] || null;
  const periodRet = previewTab === 'kline' && bars.length >= 2 ? ((bars[bars.length - 1].close - bars[0].close) / bars[0].close) * 100 : null;
  const curIdx = previewList.findIndex((it) => it.symbol === symbol);

  const hiDay = toNum(q?.high);
  const loDay = toNum(q?.low);
  const rangePos = hiDay !== null && loDay !== null && price !== null && hiDay > loDay ? Math.max(0, Math.min(100, ((price - loDay) / (hiDay - loDay)) * 100)) : null;

  const turnoverRate = toNum(q?.turnover_rate_pct);
  const volRatio = toNum(q?.volume_ratio);
  const ampPct = toNum(q?.amplitude_pct);
  const peDyn = toNum(q?.pe_dynamic);
  const pbVal = toNum(q?.pb);

  const kvRows = [
    ['成交额', fmtMoney(q?.amount)],
    ['换手', turnoverRate !== null ? `${turnoverRate.toFixed(2)}%` : '—'],
    ['5分钟', fmtSignedPct(q?.change_5m_pct), toneOf(q?.change_5m_pct)],
    ['量比', volRatio !== null ? volRatio.toFixed(2) : '—'],
    ['振幅', ampPct !== null ? `${ampPct.toFixed(2)}%` : '—'],
    ['60日', fmtSignedPct(q?.change_60d_pct), toneOf(q?.change_60d_pct)],
    ['总值', fmtMoney(q?.total_market_cap)],
    ['流值', fmtMoney(q?.float_market_cap)],
    ['PE(动)', peDyn !== null ? peDyn.toFixed(1) : '—'],
    ['PB', pbVal !== null ? pbVal.toFixed(2) : '—'],
  ] as const;

  const handleAskAnomaly = () => {
    const quotePayload = q ? { ...q, symbol, name } : { symbol, name, price, change_pct: pct };
    const extra = {
      veto: vetoRec || null,
      themes: matchedThemes,
      isHolding,
      limitUpRow,
    };
    if (onAskStockAnomaly) {
      onAskStockAnomaly(quotePayload, extra);
      return;
    }
    const prompt = buildStockAnomalyPrompt(quotePayload, extra);
    handoffPromptToFinGPT(accountNamespace || 'single-user', prompt);
  };

  const handleSendToLogic = () => {
    const summaryParts = [
      `标的：${name} (${symbol})`,
      price !== null ? `现价 ${fmtPrice(price)} (${fmtSignedPct(pct)})` : '',
      q?.amount ? `成交额 ${fmtMoney(q.amount)}` : '',
      turnoverRate !== null ? `换手 ${turnoverRate.toFixed(2)}%` : '',
      volRatio !== null ? `量比 ${volRatio.toFixed(2)}` : '',
      limitUpRow ? `连板 ${limitUpRow.streak}连板 / ${limitUpRow.industry}` : '',
      vetoReasons.length ? `PIT 排雷红线：${vetoReasons.join('；')}` : '',
    ].filter(Boolean);
    const payload = {
      title: `${name} (${symbol}) 盘面异动拆解`,
      text: summaryParts.join(' · '),
      target_symbol: symbol,
      source_label: '市场终端',
      origin_href: globalThis.location?.hash || '#/market',
      target_theme_slug: matchedThemes[0]?.slug ? String(matchedThemes[0].slug) : undefined,
    };
    if (onSendToLogicIntake) {
      onSendToLogicIntake(payload);
      return;
    }
    handoffToLogicIntake(payload);
  };

  const intelSearchHref = sanitizeHref(`#/intel/search?asset=${encodeURIComponent(symbol)}`) || '#/intel/search';

  const renderTimeshareSvg = () => {
    const pts = Array.isArray(tsTimeline?.points) ? tsTimeline.points : [];
    const validPts = pts.filter((p: AnyRow) => toNum(p?.price) !== null);
    if (validPts.length < 2) {
      return <div className="rwb-mkt-empty">暂无当日分时数据</div>;
    }
    const prev = toNum(tsTimeline.prevClose) ?? toNum(validPts[0].price) ?? 1;
    const vals = validPts.flatMap((p: AnyRow) => [Number(p.price), ...(toNum(p.vwap) !== null ? [Number(p.vwap)] : [])]);
    const maxDev = Math.max(prev * 0.005, ...vals.map((v: number) => Math.abs(v - prev)));
    const lo = prev - maxDev * 1.08;
    const hi = prev + maxDev * 1.08;
    const span = Math.max(0.01, hi - lo);
    const w = 320;
    const h = 110;
    const padY = 8;
    const plotH = h - padY * 2;
    const totalSlots = Math.max(validPts.length - 1, Number(tsTimeline.totalSlots) || 240);
    const xAt = (i: number) => (i / Math.max(1, totalSlots)) * w;
    const yAt = (v: number) => padY + (1 - (v - lo) / span) * plotH;
    const pricePts = validPts.map((p: AnyRow, i: number) => `${xAt(p.slot ?? i).toFixed(1)},${yAt(Number(p.price)).toFixed(1)}`).join(' ');
    const lastX = xAt(validPts[validPts.length - 1].slot ?? validPts.length - 1);
    const areaPts = `0,${(padY + plotH).toFixed(1)} ${pricePts} ${lastX.toFixed(1)},${(padY + plotH).toFixed(1)}`;
    const vwapPts = validPts
      .filter((p: AnyRow) => toNum(p.vwap) !== null)
      .map((p: AnyRow, i: number) => `${xAt(p.slot ?? i).toFixed(1)},${yAt(Number(p.vwap)).toFixed(1)}`)
      .join(' ');
    const lastPx = Number(validPts[validPts.length - 1].price);
    const tsTone = lastPx > prev ? 'up' : lastPx < prev ? 'down' : 'flat';
    return (
      <div className="rwb-mkt-drawer-ts">
        <svg className={`rwb-mkt-spark tone-${tsTone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="当日分时走势">
          <line className="rwb-mkt-spark-ref" x1={0} y1={yAt(prev).toFixed(1)} x2={w} y2={yAt(prev).toFixed(1)} vectorEffect="non-scaling-stroke" />
          <polygon className="rwb-mkt-spark-area" points={areaPts} />
          <polyline className="rwb-mkt-spark-line" points={pricePts} fill="none" vectorEffect="non-scaling-stroke" />
          {vwapPts ? <polyline stroke="var(--warning, var(--accent))" strokeWidth="1.2" strokeDasharray="3 2" points={vwapPts} fill="none" vectorEffect="non-scaling-stroke" /> : null}
        </svg>
        <div className="rwb-mkt-macro-xaxis">
          <span>09:30</span>
          <span>11:30 / 13:00</span>
          <span>15:00</span>
        </div>
      </div>
    );
  };

  const renderKlineSvg = () => {
    if (bars.length < 2) return <div className="rwb-mkt-empty">暂无近期日线走势</div>;
    const vals = bars.map((b) => b.close);
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = Math.max(0.01, hi - lo);
    const w = 320;
    const h = 110;
    const padY = 8;
    const plotH = h - padY * 2;
    const xAt = (i: number) => (i / (bars.length - 1)) * w;
    const yAt = (v: number) => padY + (1 - (v - lo) / span) * plotH;
    const pts = bars.map((b, i) => `${xAt(i).toFixed(1)},${yAt(b.close).toFixed(1)}`).join(' ');
    const area = `0,${(padY + plotH).toFixed(1)} ${pts} ${w},${(padY + plotH).toFixed(1)}`;
    const kTone = bars[bars.length - 1].close >= bars[0].close ? 'up' : 'down';
    return (
      <>
        <svg className={`rwb-mkt-spark rwb-mkt-drawer-svg tone-${kTone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="近60日收盘走势">
          <polygon className="rwb-mkt-spark-area" points={area} />
          <polyline className="rwb-mkt-spark-line" points={pts} fill="none" vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="rwb-mkt-macro-xaxis">
          <span>{bars[0].date.slice(5)}</span>
          <span>低 {fmtPrice(lo)} / 高 {fmtPrice(hi)}</span>
          <span>{bars[bars.length - 1].date.slice(5)}</span>
        </div>
      </>
    );
  };

  return (
    <aside className="rwb-mkt-drawer" role="complementary" aria-label="标的快速预览">
      <header className="rwb-mkt-drawer-head">
        <div>
          <div className="rwb-mkt-drawer-title-row">
            <strong>{name}</strong>
            <span className="rwb-mkt-idx-code">{symbol}</span>
            <WatchlistStarBtn symbol={symbol} name={name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
          </div>
          <div className="rwb-mkt-drawer-px-row">
            <span className={`rwb-mkt-drawer-px tone-${tone}`}>{fmtPrice(price)}</span>
            <span className={`tone-${tone}`}>{fmtSignedNum(chg)}</span>
            <span className={`rwb-mkt-idx-pill tone-${tone}`}>{fmtSignedPct(pct)}</span>
          </div>
        </div>
        <div className="rwb-mkt-drawer-head-right">
          {previewList.length > 1 ? (
            <span className="rwb-mkt-drawer-step">
              <button type="button" className="rwb-mkt-step-btn" data-tooltip="上一个（↑）" aria-label="上一个标的" onClick={() => onStep(-1)}>
                <ShellIcon name="arrowUp" />
              </button>
              <span>{curIdx >= 0 ? `${curIdx + 1}/${previewList.length}` : ''}</span>
              <button type="button" className="rwb-mkt-step-btn" data-tooltip="下一个（↓）" aria-label="下一个标的" onClick={() => onStep(1)}>
                <ShellIcon name="arrowDown" />
              </button>
            </span>
          ) : null}
          <button type="button" className="rwb-mkt-close-btn" data-tooltip="关闭（Esc）" aria-label="关闭快速预览" onClick={onClose}>
            <ShellIcon name="close" />
          </button>
        </div>
      </header>
      <div className="rwb-mkt-drawer-body">
        {isHolding || isWatched || matchedThemes.length > 0 ? (
          <div className="rwb-mkt-drawer-identity" data-mkt-drawer-identity="">
            {isHolding ? (
              <HoldingBadge
                tooltip={
                  holdingRec?.trade_date
                    ? `策略账本活跃持仓（建仓日 ${holdingRec.trade_date}）`
                    : '策略账本活跃持仓标的'
                }
              />
            ) : null}
            {isWatched ? (
              <span className="rwb-mkt-watch-tag" data-mkt-watch-badge="">
                自选
              </span>
            ) : null}
            {matchedThemes.slice(0, 4).map((theme, idx) => {
              const tName = String(theme?.name || theme?.title || theme?.slug || '').trim();
              if (!tName) return null;
              const slug = String(theme?.slug || '').trim();
              const href =
                sanitizeHref(slug ? `#/frameworks/themes?theme=${encodeURIComponent(slug)}` : '#/frameworks/themes') ||
                '#/frameworks/themes';
              return (
                <a
                  key={slug || tName || idx}
                  className="rwb-mkt-theme-chip"
                  href={href}
                  data-mkt-drawer-theme={slug || tName}
                  data-tooltip={`前往 Logic OS 查看主线「${tName}」`}
                >
                  {tName}
                </a>
              );
            })}
          </div>
        ) : null}

        {vetoReasons.length > 0 ? (
          <div className="rwb-mkt-drawer-veto" role="alert" data-mkt-drawer-veto="">
            <ShellIcon name="warning" className="ui-icon" />
            <span className="rwb-mkt-drawer-veto-copy" data-tooltip={vetoReasons.join(' · ')}>
              <strong>PIT 排雷红线</strong>
              <span>{vetoReasons.join(' · ')}</span>
            </span>
          </div>
        ) : null}

        <div className="rwb-mkt-drawer-sec-head">
          <div className="rwb-mkt-seg" role="tablist" aria-label="速览图表切换">
            <button type="button" className={`rwb-mkt-seg-btn${previewTab === 'timeshare' ? ' is-active' : ''}`} data-mkt-preview-tab="timeshare" onClick={() => onChangeTab('timeshare')}>
              当日分时
            </button>
            <button type="button" className={`rwb-mkt-seg-btn${previewTab === 'kline' ? ' is-active' : ''}`} data-mkt-preview-tab="kline" onClick={() => onChangeTab('kline')}>
              近60日
            </button>
          </div>
          {periodRet !== null ? <strong className={`tone-${toneOf(periodRet)}`}>区间 {fmtSignedPct(periodRet)}</strong> : null}
        </div>
        {previewTab === 'timeshare'
          ? previewTsLoading && !tsTimeline
            ? <HubSkeleton kind="chart" />
            : renderTimeshareSvg()
          : previewLoading && bars.length < 2
            ? <HubSkeleton kind="chart" />
            : renderKlineSvg()}
        {rangePos !== null ? (
          <div className="rwb-mkt-drawer-range" data-tooltip={`当日低 ${fmtPrice(loDay)} · 高 ${fmtPrice(hiDay)} · 当前位于 ${rangePos.toFixed(0)}%`}>
            <div className="rwb-mkt-drawer-range-lbls">
              <span>日低 {fmtPrice(loDay)}</span>
              <span>日内振幅位置 {rangePos.toFixed(0)}%</span>
              <span>日高 {fmtPrice(hiDay)}</span>
            </div>
            <div className="rwb-mkt-drawer-range-track">
              <i className={`is-${tone}`} style={{ width: `${rangePos.toFixed(1)}%` }} />
              <em className={`is-${tone}`} style={{ left: `${rangePos.toFixed(1)}%` }} />
            </div>
          </div>
        ) : null}
        <div className="rwb-mkt-drawer-kv">
          {kvRows.map(([k, v, t]) => (
            <div key={k}>
              <span>{k}</span>
              <strong className={t ? `tone-${t}` : undefined}>{v}</strong>
            </div>
          ))}
        </div>
      </div>
      <footer className="rwb-mkt-drawer-foot">
        <div className="rwb-mkt-drawer-foot-row">
          <a className="rwb-mkt-drawer-cta is-primary" href={assetHref(symbol, 'stock')} data-tooltip="打开完整 K 线与分时终端（Enter）">
            F5 看盘 ↗
          </a>
          <a
            className="rwb-mkt-drawer-cta"
            href={assetHref(symbol, 'stock')}
            data-tooltip="打开财务、主营与一致预期深度资料"
            onClick={(event) => {
              if (!onOpenDetail || event.defaultPrevented || event.button > 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
              event.preventDefault();
              onOpenDetail(symbol);
            }}
          >
            F9 资料 ↗
          </a>
          <button
            type="button"
            className="rwb-mkt-drawer-cta"
            data-mkt-action="ask-anomaly"
            data-tooltip="携带当日盘面、排雷与主线上下文前往 FinGPT 问异动（仅预填不自动发送）"
            onClick={handleAskAnomaly}
          >
            <ShellIcon name="spark" className="ui-icon" />
            <span>FinGPT 问异动</span>
          </button>
          <button
            type="button"
            className="rwb-mkt-drawer-cta"
            data-mkt-action="logic-intake"
            data-tooltip="送入 Logic OS 逻辑拆解工作台"
            onClick={handleSendToLogic}
          >
            <ShellIcon name="network" className="ui-icon" />
            <span>送入逻辑拆解</span>
          </button>
        </div>
        <div className="rwb-mkt-drawer-foot-meta">
          <a className="rwb-mkt-drawer-intel-link" href={intelSearchHref} data-mkt-action="intel-search">
            看相关快讯/研报 →
          </a>
        </div>
      </footer>
    </aside>
  );
});
