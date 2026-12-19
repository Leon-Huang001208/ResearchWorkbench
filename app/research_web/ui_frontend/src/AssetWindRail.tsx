import React, { useCallback, useEffect, useRef, useState } from 'react';
import type {
  AssetWindRailConsensus,
  AssetWindRailIntelRow,
  AssetWindRailKvCell,
  AssetWindRailLayoutPref,
  AssetWindRailOrderBook,
  AssetWindRailOrderBookUnit,
  AssetWindRailOrderLevel,
  AssetWindRailProfileRow,
  AssetWindRailTabId,
  AssetWindRailViewModel,
} from './workspace-types';

const SAFE_HTTP_URL_RE = /^https?:\/\//i;
const ASK_LABELS = ['卖一', '卖二', '卖三', '卖四', '卖五'] as const;
const BID_LABELS = ['买一', '买二', '买三', '买四', '买五'] as const;
const RAIL_TABS: ReadonlyArray<{ id: AssetWindRailTabId; label: string }> = [
  { id: 'basic', label: '基本' },
  { id: 'capital', label: '资金' },
  { id: 'news', label: '快讯' },
];

function toNum(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function toneOf(val: unknown): 'up' | 'down' | 'flat' {
  const n = toNum(val);
  if (n === null || n === 0) return 'flat';
  return n > 0 ? 'up' : 'down';
}

function toneVs(val: unknown, ref: unknown): 'up' | 'down' | 'flat' {
  const n = toNum(val);
  const r = toNum(ref);
  if (n === null || r === null || r <= 0 || n === r) return 'flat';
  return n > r ? 'up' : 'down';
}

function fmtOrderAmount(yuan: unknown, { signed = false }: { signed?: boolean } = {}): string {
  const n = toNum(yuan);
  if (n === null) return '--';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(abs >= 1e9 ? 1 : 2)}亿`;
  if (abs >= 1e4) {
    const wan = abs / 1e4;
    return `${sign}${wan >= 100 ? Math.round(wan) : wan.toFixed(1)}万`;
  }
  return `${sign}${Math.round(abs)}`;
}

function resolveLevelAmount(item: AssetWindRailOrderLevel | null | undefined): number | null {
  if (!item) return null;
  const direct = toNum(item.amount);
  if (direct !== null) return direct;
  const price = toNum(item.price);
  const shares = toNum(item.shares);
  if (price !== null && shares !== null) return price * shares;
  const lots = toNum(item.lots);
  if (price !== null && lots !== null) return price * lots * 100;
  return null;
}

function safeExternalHref(raw: string | undefined): string | null {
  const trimmed = String(raw || '').trim();
  if (!trimmed || !SAFE_HTTP_URL_RE.test(trimmed)) return null;
  return trimmed;
}

function prefersReducedMotion(): boolean {
  try {
    const doc = typeof document !== 'undefined' ? document : null;
    if (doc?.documentElement?.dataset?.motion === 'reduced') return true;
    if (doc?.documentElement?.getAttribute?.('data-motion') === 'reduced') return true;
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return Boolean(window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    }
  } catch {
    // Ignore in synthetic environments.
  }
  return false;
}

function KvGrid({ cells }: { cells?: AssetWindRailKvCell[] | null }) {
  if (!Array.isArray(cells) || cells.length === 0) return null;
  return (
    <div className="rwb-wr-kv">
      {cells.map((cell, idx) => {
        if (cell.limitPair) {
          return (
            <div key={`${cell.k}-${idx}`} className="rwb-wr-kv-row">
              <span className="rwb-wr-k">{cell.k}</span>
              <strong className="rwb-wr-v">
                <span className="tone-up">{cell.limitPair.up}</span>
                /
                <span className="tone-down">{cell.limitPair.down}</span>
              </strong>
            </div>
          );
        }
        const toneCls = cell.tone && cell.tone !== 'flat' ? ` tone-${cell.tone}` : '';
        return (
          <div key={`${cell.k}-${idx}`} className="rwb-wr-kv-row">
            <span className="rwb-wr-k">{cell.k}</span>
            <strong className={`rwb-wr-v${toneCls}`}>{cell.v ?? '--'}</strong>
          </div>
        );
      })}
    </div>
  );
}

function OrderBookSection({
  orderBook,
  orderBookUnit,
  onToggleUnit,
}: {
  orderBook: AssetWindRailOrderBook | null;
  orderBookUnit: AssetWindRailOrderBookUnit;
  onToggleUnit: () => void;
}) {
  const isAmount = orderBookUnit === 'amount';
  const unitBtn = (
    <button
      type="button"
      className="rwb-ob-unit-btn"
      data-rwb-ob-unit-toggle="1"
      data-tooltip="切换挂单手数 / 挂单金额"
      aria-label="切换挂单显示单位"
      onClick={(e) => {
        e.preventDefault();
        onToggleUnit();
      }}
    >
      <span className={!isAmount ? 'is-on' : undefined}>手</span>
      <span className="rwb-ob-unit-sep">/</span>
      <span className={isAmount ? 'is-on' : undefined}>额</span>
    </button>
  );

  if (!orderBook) {
    return (
      <div className="rwb-wr-ob is-empty">
        <div className="rwb-wr-ob-head">
          <span>
            <span className="rwb-wr-k">委比</span>{' '}
            <strong className="rwb-wr-v">—</strong>
          </span>
          <span className="rwb-wr-ob-right">
            <span>
              <span className="rwb-wr-k">委差</span>{' '}
              <strong className="rwb-wr-v">—</strong>
            </span>
            {unitBtn}
          </span>
        </div>
        <div className="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在加载五档盘口">
          <span className="rwb-skel-bar" style={{ width: '88%' }} />
          <span className="rwb-skel-bar" style={{ width: '72%' }} />
          <span className="rwb-skel-bar" style={{ width: '94%' }} />
          <span className="rwb-skel-bar" style={{ width: '80%' }} />
        </div>
      </div>
    );
  }

  const yclose = orderBook.yclose;
  const asks = Array.isArray(orderBook.asks) ? orderBook.asks : [];
  const bids = Array.isArray(orderBook.bids) ? orderBook.bids : [];
  const allItems = [...asks, ...bids];
  const maxMetric = isAmount
    ? Math.max(1, ...allItems.map((it) => resolveLevelAmount(it) || 0))
    : Math.max(1, toNum(orderBook.maxLots) || 0, ...allItems.map((it) => toNum(it?.lots) || 0));

  const renderLevel = (
    label: string,
    item: AssetWindRailOrderLevel | null | undefined,
    side: 'ask' | 'bid',
    isTop: boolean,
  ) => {
    const amt = resolveLevelAmount(item);
    const metricVal = isAmount ? (amt || 0) : (toNum(item?.lots) || 0);
    const pct = Math.min(100, Math.round((metricVal / maxMetric) * 100));
    const pxNum = toNum(item?.price);
    const px = pxNum !== null ? pxNum.toFixed(2) : '--';
    const rightTxt = isAmount
      ? (amt !== null ? fmtOrderAmount(amt) : '--')
      : (item?.lots != null ? String(item.lots) : '--');
    const pxTone = toneVs(item?.price, yclose);
    return (
      <div key={`${side}-${label}`} className={`rwb-ob-row is-${side}${isTop ? ' is-top' : ''}`}>
        <span className="rwb-ob-bar" style={{ width: `${pct}%` }} />
        <span className="rwb-ob-lvl">{label}</span>
        <strong className={`rwb-ob-px tone-${pxTone}`}>{px}</strong>
        <span
          className="rwb-ob-vol is-toggle"
          data-rwb-ob-unit-toggle="1"
          data-tooltip="点击切换挂单手数 / 挂单金额"
          role="button"
          tabIndex={0}
          aria-label={`${label}挂单${isAmount ? '金额' : '手数'} ${rightTxt}，点击切换单位`}
          onClick={(e) => {
            e.preventDefault();
            onToggleUnit();
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              onToggleUnit();
            }
          }}
        >
          {rightTxt}
        </span>
      </div>
    );
  };

  const ratio = toNum(orderBook.committeeRatioPct);
  const diffLots = toNum(orderBook.committeeDiffLots);
  const bidAmtSum = bids.reduce((s, it) => s + (resolveLevelAmount(it) || 0), 0);
  const askAmtSum = asks.reduce((s, it) => s + (resolveLevelAmount(it) || 0), 0);
  const diffAmt = bidAmtSum - askAmtSum;
  const rTone = ratio === null ? 'flat' : ratio > 0 ? 'up' : ratio < 0 ? 'down' : 'flat';
  const dTone = isAmount ? toneOf(diffAmt) : rTone;
  const rTxt = ratio === null ? '--' : `${ratio > 0 ? '+' : ''}${ratio.toFixed(2)}%`;
  const dTxt = isAmount
    ? fmtOrderAmount(diffAmt, { signed: true })
    : (diffLots !== null ? `${diffLots > 0 ? '+' : ''}${diffLots}手` : '--');

  return (
    <div className="rwb-wr-ob" aria-label="五档买卖盘">
      <div className="rwb-wr-ob-head">
        <span>
          <span className="rwb-wr-k">委比</span>
          <strong className={`rwb-wr-v tone-${rTone}`}>{rTxt}</strong>
        </span>
        <span className="rwb-wr-ob-right">
          <span>
            <span className="rwb-wr-k">委差</span>
            <strong className={`rwb-wr-v tone-${dTone}`}>{dTxt}</strong>
          </span>
          {unitBtn}
        </span>
      </div>
      <div className="rwb-ob-book">
        {[4, 3, 2, 1, 0].map((idx) => renderLevel(ASK_LABELS[idx], asks[idx], 'ask', idx === 0))}
        <div className="rwb-ob-sep" />
        {[0, 1, 2, 3, 4].map((idx) => renderLevel(BID_LABELS[idx], bids[idx], 'bid', idx === 0))}
      </div>
    </div>
  );
}

function Range52Bar({ range52 }: { range52: AssetWindRailViewModel['range52'] }) {
  if (!range52) return null;
  const tip = `52周低 ${range52.lowText} ~ 52周高 ${range52.highText} · 当前位于 ${range52.pct}% 分位`;
  return (
    <div className="rwb-wr-range52" data-tooltip={tip}>
      <span className="rwb-wr-k">52周</span>
      <span className="rwb-wr-range52-num">{range52.lowText}</span>
      <span className="rwb-wr-range52-track">
        <span className="rwb-wr-range52-fill" style={{ width: `${range52.pct}%` }} />
        <span className="rwb-wr-range52-dot" style={{ left: `${range52.pct}%` }} aria-hidden="true" />
      </span>
      <span className="rwb-wr-range52-num">{range52.highText}</span>
      <strong className="rwb-wr-range52-pct">{range52.pct}%</strong>
    </div>
  );
}

function FinancialsSection({
  vm,
  isDual,
  onOpenF9,
}: {
  vm: AssetWindRailViewModel;
  isDual: boolean;
  onOpenF9: (tab: string) => void;
}) {
  if (!vm.financialMatrix) {
    return (
      <div className="rwb-wr-fin">
        <div className="rwb-wr-sec-head">
          <span>核心财务</span>
          <button
            type="button"
            className="rwb-wr-link"
            data-rwb-rail-f9-tab="financials"
            onClick={(e) => {
              e.preventDefault();
              onOpenF9('financials');
            }}
          >
            F9 ↗
          </button>
        </div>
        <div className="rwb-wr-empty">暂无财务摘要</div>
      </div>
    );
  }

  const periods = isDual ? vm.financialMatrix.periodsCompact : vm.financialMatrix.periodsFull;
  const secTitle = isDual
    ? '核心财务'
    : vm.latestReportTitle
      ? `财务摘要 · ${vm.latestReportTitle}`
      : '财务摘要';

  return (
    <div className="rwb-wr-fin">
      <div className="rwb-wr-sec-head">
        <span>{secTitle}</span>
        <button
          type="button"
          className="rwb-wr-link"
          data-rwb-rail-f9-tab="financials"
          onClick={(e) => {
            e.preventDefault();
            onOpenF9('financials');
          }}
        >
          F9 ↗
        </button>
      </div>
      <table className="rwb-wr-fin-tbl">
        <thead>
          <tr>
            <th>指标</th>
            {periods.map((p, idx) => (
              <th key={`${p}-${idx}`}>{p}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {vm.financialMatrix.rows.map((row) => (
            <tr key={row.label}>
              <td>{isDual ? row.labelShort : row.label}</td>
              {row.values.map((cell, idx) => {
                const txt = typeof cell === 'object' ? cell.text : cell;
                const tone = typeof cell === 'object' ? cell.tone : undefined;
                const tooltip = typeof cell === 'object' ? cell.tooltip : undefined;
                const toneCls = tone && tone !== 'flat' ? `tone-${tone}` : undefined;
                return (
                  <td key={`${row.label}-${idx}`} className={toneCls} data-tooltip={tooltip || undefined}>
                    {txt}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {vm.financialMatrix.unitNotice ? (
        <div className="rwb-wr-fin-note" role="note">
          {vm.financialMatrix.unitNotice}
        </div>
      ) : null}
      {Array.isArray(vm.miniBars) && vm.miniBars.length > 0 ? (
        <div className="rwb-wr-bars-wrap">
          <div className="rwb-wr-bars-legend">
            <span>
              <i className="is-rev" aria-hidden="true" />
              营业总收入
            </span>
            <span>
              <i className="is-np" aria-hidden="true" />
              {/\.(HK|US)$/.test(vm.symbol) ? '净利润' : '归母净利润'}
            </span>
          </div>
          <div className="rwb-wr-bars" role="img" aria-label="近六期营收与净利润趋势">
            {vm.miniBars.map((b, idx) => (
              <div
                key={`${b.label}-${idx}`}
                className="rwb-wr-bar-col"
                data-tooltip={`${b.label}｜营收 ${b.revText}｜${/\.(HK|US)$/.test(vm.symbol) ? '净利' : '归母净利'} ${b.npText}${/\.(HK|US)$/.test(vm.symbol) ? '（金额单位待核）' : ''}`}
              >
                <div className="rwb-wr-bar-pair">
                  <span className="is-rev" style={{ height: `${b.revPct}%` }} />
                  <span className={`is-np${b.npNeg ? ' is-neg' : ''}`} style={{ height: `${b.npPct}%` }} />
                </div>
                <span className="rwb-wr-bar-lbl">{b.label}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ConsensusSection({
  consensus,
  onOpenF9,
}: {
  consensus: AssetWindRailConsensus | null;
  onOpenF9: (tab: string) => void;
}) {
  if (!consensus) return null;
  const hasTarget = Boolean(consensus.targetPrice && consensus.targetPrice !== '--');
  const hasRating = Boolean(consensus.ratingLabel);
  const years = Array.isArray(consensus.years) ? consensus.years : [];

  return (
    <div className="rwb-wr-cons">
      <div className="rwb-wr-sec-head">
        <span>一致预期</span>
        <button
          type="button"
          className="rwb-wr-link"
          data-rwb-rail-f9-tab="research"
          onClick={(e) => {
            e.preventDefault();
            onOpenF9('research');
          }}
        >
          F9 ↗
        </button>
      </div>
      {hasTarget || hasRating ? (
        <div className="rwb-wr-cons-bar">
          {hasTarget ? (
            <span>
              <span className="rwb-wr-k">目标价</span>
              <strong className="rwb-wr-v is-mono">{consensus.targetPrice}</strong>
              {consensus.upside ? (
                <em className={`rwb-wr-cons-up tone-${consensus.upsideTone || 'flat'}`}>
                  {consensus.upside}
                </em>
              ) : null}
            </span>
          ) : null}
          {hasRating ? (
            <span>
              <span className="rwb-wr-k">评级</span>
              <strong className="rwb-wr-v">{consensus.ratingLabel}</strong>
            </span>
          ) : null}
        </div>
      ) : null}
      {years.length > 0 ? (
        <table className="rwb-wr-fin-tbl">
          <thead>
            <tr>
              <th>一致预期</th>
              {years.map((c) => (
                <th key={c.label}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>EPS</td>
              {years.map((c) => (
                <td key={`eps-${c.label}`}>{c.eps}</td>
              ))}
            </tr>
            <tr>
              <td>预测净利</td>
              {years.map((c) => (
                <td key={`profit-${c.label}`}>{c.profit}</td>
              ))}
            </tr>
            <tr>
              <td>预测PE</td>
              {years.map((c) => (
                <td key={`pe-${c.label}`}>{c.pe}</td>
              ))}
            </tr>
          </tbody>
        </table>
      ) : null}
    </div>
  );
}

function ProfileSection({
  rows,
  isDual,
  profileDesc,
}: {
  rows: AssetWindRailProfileRow[];
  isDual: boolean;
  profileDesc: string;
}) {
  const list = isDual ? rows : rows.filter((r) => r.k !== '最新财报').filter((r, i) => i === 0 || r.k === '行情来源');
  if (!list.length && !(isDual && profileDesc)) return null;
  return (
    <div className="rwb-wr-prof">
      {list.map((r) => (
        <div key={r.k} className="rwb-wr-prof-row">
          <span className="rwb-wr-k">{r.k}</span>
          <span className={`rwb-wr-pv${r.mono ? ' is-mono' : ''}`} data-tooltip={r.v}>
            {r.v}
          </span>
        </div>
      ))}
      {isDual && profileDesc ? (
        <p className="rwb-wr-prof-desc" data-tooltip={profileDesc}>
          {profileDesc}
        </p>
      ) : null}
    </div>
  );
}

function DualTechSection({ techCells }: { techCells: AssetWindRailKvCell[] | null }) {
  if (!Array.isArray(techCells) || !techCells.length) return null;
  return (
    <div className="rwb-wr-tech">
      <div className="rwb-wr-sec-head">
        <span>均线与量能</span>
      </div>
      <KvGrid cells={techCells} />
    </div>
  );
}

function DualCapitalCard({
  vm,
  onOpenF9,
}: {
  vm: AssetWindRailViewModel;
  onOpenF9: (tab: string) => void;
}) {
  const bars = Array.isArray(vm.capitalRows) ? vm.capitalRows.slice(0, 5) : [];
  return (
    <div className="rwb-wr-dual-cap">
      <div className="rwb-wr-sec-head">
        <span>资金与两融</span>
        <button
          type="button"
          className="rwb-wr-link"
          data-rwb-rail-f9-tab="capital"
          onClick={(e) => {
            e.preventDefault();
            onOpenF9('capital');
          }}
        >
          F9 ↗
        </button>
      </div>
      <KvGrid cells={vm.capitalKv} />
      {bars.length > 0 ? (
        <div className="rwb-wr-flow-list">
          {bars.map((r, idx) => (
            <div key={`${r.date}-${idx}`} className="rwb-wr-flow-row">
              <span className="rwb-wr-k is-mono">{r.date}</span>
              <span className="rwb-wr-flow-track">
                <span className={`rwb-wr-flow-fill is-${r.tone}`} style={{ width: `${r.pct}%` }} />
              </span>
              <strong className={`rwb-wr-v tone-${r.tone}`}>{r.value}</strong>
            </div>
          ))}
        </div>
      ) : (
        <div className="rwb-wr-empty">{vm.capitalLoaded ? '暂无资金与两融' : '待同步资金与两融'}</div>
      )}
    </div>
  );
}

function IntelItemRow({
  item,
  onNewsClick,
}: {
  item: AssetWindRailIntelRow;
  onNewsClick?: (item: AssetWindRailIntelRow) => void;
}) {
  const href = safeExternalHref(item.url);
  const content = (
    <>
      <span className="rwb-wr-intel-tag">{item.tag}</span>
      <span className="rwb-wr-mini-title" data-tooltip={item.title}>
        {item.title}
      </span>
      <span className="rwb-wr-k is-mono">{item.date}</span>
    </>
  );

  if (href) {
    return (
      <a
        className="rwb-wr-mini-item is-link"
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        onClick={
          onNewsClick
            ? () => {
                onNewsClick(item);
              }
            : undefined
        }
      >
        {content}
      </a>
    );
  }
  return (
    <div
      className="rwb-wr-mini-item"
      onClick={
        onNewsClick
          ? () => {
              onNewsClick(item);
            }
          : undefined
      }
    >
      {content}
    </div>
  );
}

function UnavailableIntel({ isDual }: { isDual: boolean }) {
  return (
    <div className={isDual ? 'rwb-wr-dual-intel' : 'rwb-wr-mini-list'}>
      <div className="rwb-wr-sec-head"><span>公告与快讯</span></div>
      <div className="rwb-wr-empty">该市场暂未接入此专题</div>
    </div>
  );
}

function DualIntelCard({
  vm,
  onOpenF9,
  onNewsClick,
}: {
  vm: AssetWindRailViewModel;
  onOpenF9: (tab: string) => void;
  onNewsClick?: (item: AssetWindRailIntelRow) => void;
}) {
  if (/\.(HK|US)$/.test(vm.symbol)) return <UnavailableIntel isDual={true} />;
  const items = Array.isArray(vm.intelRows) ? vm.intelRows.slice(0, 6) : [];
  return (
    <div className="rwb-wr-dual-intel">
      <div className="rwb-wr-sec-head">
        <span>最新公告与快讯</span>
        <button
          type="button"
          className="rwb-wr-link"
          data-rwb-rail-f9-tab="news"
          onClick={(e) => {
            e.preventDefault();
            onOpenF9('news');
          }}
        >
          更多 ↗
        </button>
      </div>
      {items.length > 0 ? (
        items.map((item, idx) => (
          <IntelItemRow key={`${item.date}-${item.title}-${idx}`} item={item} onNewsClick={onNewsClick} />
        ))
      ) : vm.intelLoaded ? (
        <div className="rwb-wr-empty">暂无近期公告与快讯</div>
      ) : (
        <div className="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在加载公告与快讯">
          <span className="rwb-skel-bar" style={{ width: '92%' }} />
          <span className="rwb-skel-bar" style={{ width: '76%' }} />
          <span className="rwb-skel-bar" style={{ width: '84%' }} />
        </div>
      )}
    </div>
  );
}

function BasicPane({
  vm,
  isDual,
  onOpenF9,
  onNewsClick,
}: {
  vm: AssetWindRailViewModel;
  isDual: boolean;
  onOpenF9: (tab: string) => void;
  onNewsClick?: (item: AssetWindRailIntelRow) => void;
}) {
  return (
    <>
      {isDual ? (
        <>
          <KvGrid cells={vm.returnsDual} />
          <Range52Bar range52={vm.range52} />
        </>
      ) : (
        <>
          <div className="rwb-wr-ret-strip">
            {vm.returnsSingle.map((r) => (
              <div key={r.k} className="rwb-wr-ret-cell">
                <span className="rwb-wr-k">{r.k}</span>
                <strong className={`rwb-wr-v tone-${r.tone || 'flat'}`}>{r.v ?? '--'}</strong>
              </div>
            ))}
          </div>
          <KvGrid cells={vm.valuationCellsSingle} />
          <Range52Bar range52={vm.range52} />
        </>
      )}
      <FinancialsSection vm={vm} isDual={isDual} onOpenF9={onOpenF9} />
      {!/\.(HK|US)$/.test(vm.symbol) && <ConsensusSection consensus={vm.consensus} onOpenF9={onOpenF9} />}
      <ProfileSection rows={vm.profileRows} isDual={isDual} profileDesc={vm.profileDesc} />
      {isDual ? <DualIntelCard vm={vm} onOpenF9={onOpenF9} onNewsClick={onNewsClick} /> : null}
    </>
  );
}

function CapitalPane({
  vm,
  loadingTab,
  onOpenF9,
}: {
  vm: AssetWindRailViewModel;
  loadingTab: '' | 'capital' | 'news';
  onOpenF9: (tab: string) => void;
}) {
  const showSkeleton = loadingTab === 'capital' && !vm.hasCapitalData;
  return (
    <>
      <KvGrid cells={vm.capitalKv} />
      <div className="rwb-wr-mini-list">
        <div className="rwb-wr-sec-head">
          <span>{showSkeleton ? '主力资金与两融' : (vm.capitalSeriesTitle || '近6日主力净流入')}</span>
          <button
            type="button"
            className="rwb-wr-link"
            data-rwb-rail-f9-tab="capital"
            onClick={(e) => {
              e.preventDefault();
              onOpenF9('capital');
            }}
          >
            F9 ↗
          </button>
        </div>
        {showSkeleton ? (
          <div className="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在加载资金流向与两融">
            <span className="rwb-skel-bar" style={{ width: '90%' }} />
            <span className="rwb-skel-bar" style={{ width: '74%' }} />
            <span className="rwb-skel-bar" style={{ width: '82%' }} />
          </div>
        ) : vm.capitalRows.length > 0 ? (
          vm.capitalRows.map((r, idx) => (
            <div key={`${r.date}-${idx}`} className="rwb-wr-mini-item">
              <span className="rwb-wr-k is-mono">{r.date}</span>
              <strong className={`rwb-wr-v tone-${r.tone}`}>{r.value}</strong>
            </div>
          ))
        ) : (
          <div className="rwb-wr-empty">
            {vm.capitalLoaded ? '暂无近期资金与两融记录' : '点击或稍候加载资金明细'}
          </div>
        )}
      </div>
    </>
  );
}

function NewsPane({
  vm,
  loadingTab,
  onOpenF9,
  onNewsClick,
}: {
  vm: AssetWindRailViewModel;
  loadingTab: '' | 'capital' | 'news';
  onOpenF9: (tab: string) => void;
  onNewsClick?: (item: AssetWindRailIntelRow) => void;
}) {
  if (/\.(HK|US)$/.test(vm.symbol)) return <UnavailableIntel isDual={false} />;
  const items = Array.isArray(vm.intelRows) ? vm.intelRows : [];
  const showLoadingSkeleton = (loadingTab === 'news' || !vm.intelLoaded) && items.length === 0;
  return (
    <div className="rwb-wr-mini-list">
      <div className="rwb-wr-sec-head">
        <span>个股公告与快讯</span>
        <button
          type="button"
          className="rwb-wr-link"
          data-rwb-rail-f9-tab="news"
          onClick={(e) => {
            e.preventDefault();
            onOpenF9('news');
          }}
        >
          更多 ↗
        </button>
      </div>
      {showLoadingSkeleton ? (
        <div
          className="rwb-inline-skel-rows rwb-wr-skel"
          role="status"
          aria-label={loadingTab === 'news' ? '正在加载个股快讯与公告' : '正在准备个股快讯'}
        >
          <span className="rwb-skel-bar" style={{ width: loadingTab === 'news' ? '94%' : '92%' }} />
          <span className="rwb-skel-bar" style={{ width: loadingTab === 'news' ? '78%' : '76%' }} />
          <span className="rwb-skel-bar" style={{ width: loadingTab === 'news' ? '86%' : '84%' }} />
        </div>
      ) : items.length > 0 ? (
        items.map((item, idx) => (
          <IntelItemRow key={`${item.date}-${item.title}-${idx}`} item={item} onNewsClick={onNewsClick} />
        ))
      ) : (
        <div className="rwb-wr-empty">暂无近期个股公告与快讯</div>
      )}
    </div>
  );
}

export interface AssetWindRailLiveStampProps {
  liveTime?: string;
  tradingStatus?: string;
}

/**
 * Live timestamp + trading status label inside `.asset-rail-meta-stamp`.
 * Strictly zero decorative status dots per UI_STANDARDS.md Module 1 & 9.
 */
export function AssetWindRailLiveStamp({ liveTime, tradingStatus }: AssetWindRailLiveStampProps) {
  const stampText = [liveTime, tradingStatus].filter(Boolean).join(' ');
  if (!stampText) return null;
  return (
    <span className="rwb-rail-live-stamp" data-rwb-rail-live-stamp="1">
      <span>{stampText}</span>
    </span>
  );
}

export interface AssetWindRailHeadToolsProps {
  badges?: string[];
  isDual: boolean;
  wideViewport: boolean;
  onToggleLayout?: () => void;
}

/**
 * Right-aligned board badges + borderless dual/single layout toggle in `.asset-rail-meta`.
 */
export function AssetWindRailHeadTools({
  badges = [],
  isDual,
  wideViewport,
  onToggleLayout,
}: AssetWindRailHeadToolsProps) {
  const toggleLabel = isDual ? '切单栏' : '切双栏';
  const toggleTitle = isDual ? '收起为单栏以扩大 K 线主图区' : '展开为 Wind 双栏全览';
  return (
    <div className="rwb-rail-head-tools" data-rwb-rail-head-tools="1">
      {badges.map((badge) => (
        <span key={badge} className="rwb-rail-tag">
          {badge}
        </span>
      ))}
      {wideViewport ? (
        <button
          type="button"
          className="rwb-rail-mode-btn"
          data-rwb-rail-layout-toggle="1"
          title={toggleTitle}
          data-tooltip={toggleTitle}
          aria-pressed={isDual}
          onClick={(e) => {
            e.preventDefault();
            onToggleLayout?.();
          }}
        >
          {toggleLabel}
        </button>
      ) : null}
    </div>
  );
}

export interface AssetWindRailProps {
  vm: AssetWindRailViewModel;
  isDual?: boolean;
  layoutPref?: AssetWindRailLayoutPref;
  activeTab?: AssetWindRailTabId;
  loadingTab?: '' | 'capital' | 'news';
  orderBookUnit?: AssetWindRailOrderBookUnit;
  onToggleOrderBookUnit?: () => void;
  onSelectTab?: (tab: AssetWindRailTabId) => void;
  onOpenF9?: (tab: string) => void;
  onNewsClick?: (item: AssetWindRailIntelRow) => void;
}

/**
 * Native React Wind-inspired F5 right rail (dual-column on wide viewports,
 * single-column tabbed fallback/toggle) backed by `buildWindRailViewModel`.
 */
export function AssetWindRail({
  vm,
  isDual = true,
  activeTab,
  loadingTab = '',
  orderBookUnit,
  onToggleOrderBookUnit,
  onSelectTab,
  onOpenF9,
  onNewsClick,
}: AssetWindRailProps) {
  const [localTab, setLocalTab] = useState<AssetWindRailTabId>(activeTab || 'basic');
  const [localUnit, setLocalUnit] = useState<AssetWindRailOrderBookUnit>(orderBookUnit || 'amount');
  const singlePaneRef = useRef<HTMLDivElement | null>(null);
  const lastSymbolRef = useRef(vm.symbol);

  useEffect(() => {
    if (vm.symbol !== lastSymbolRef.current) {
      lastSymbolRef.current = vm.symbol;
      setLocalTab('basic');
    }
  }, [vm.symbol]);

  useEffect(() => {
    if (activeTab && ['basic', 'capital', 'news'].includes(activeTab)) {
      setLocalTab(activeTab);
    }
  }, [activeTab]);

  useEffect(() => {
    if (orderBookUnit === 'amount' || orderBookUnit === 'lots') {
      setLocalUnit(orderBookUnit);
    }
  }, [orderBookUnit]);

  const overseas = /\.(HK|US|HI|GI)$|^(HSI|HSCEI|HSTECH|DJI|NASDAQ|NDX|SP500)$/.test(vm.symbol);
  const tabs = overseas ? RAIL_TABS.filter(tab => tab.id !== 'capital') : RAIL_TABS;
  const resolvedTab: AssetWindRailTabId = overseas && (activeTab || localTab) === 'capital' ? 'basic' :
    activeTab && ['basic', 'capital', 'news'].includes(activeTab) ? activeTab : localTab;
  const resolvedUnit: AssetWindRailOrderBookUnit =
    orderBookUnit === 'amount' || orderBookUnit === 'lots' ? orderBookUnit : localUnit;

  const handleToggleUnit = useCallback(() => {
    if (onToggleOrderBookUnit) {
      onToggleOrderBookUnit();
    } else {
      setLocalUnit((prev) => (prev === 'amount' ? 'lots' : 'amount'));
    }
  }, [onToggleOrderBookUnit]);

  const handleSelectTab = useCallback(
    (nextTab: AssetWindRailTabId) => {
      if (onSelectTab) {
        onSelectTab(nextTab);
      } else {
        setLocalTab(nextTab);
      }
      if (nextTab !== 'basic') {
        singlePaneRef.current?.scrollIntoView?.({
          block: 'start',
          behavior: prefersReducedMotion() ? 'auto' : 'smooth',
        });
      }
    },
    [onSelectTab],
  );

  const handleOpenF9 = useCallback(
    (tab: string) => {
      onOpenF9?.(tab || 'overview');
    },
    [onOpenF9],
  );

  const handleTabKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLButtonElement>, currentIndex: number) => {
      let nextIdx = -1;
      if (event.key === 'ArrowRight') nextIdx = (currentIndex + 1) % tabs.length;
      else if (event.key === 'ArrowLeft') nextIdx = (currentIndex - 1 + tabs.length) % tabs.length;
      else if (event.key === 'Home') nextIdx = 0;
      else if (event.key === 'End') nextIdx = tabs.length - 1;
      if (nextIdx >= 0) {
        event.preventDefault();
        handleSelectTab(tabs[nextIdx].id);
      }
    },
    [handleSelectTab, tabs],
  );

  return (
    <div
      className="rwb-wind-rail-host"
      data-rwb-wind-rail="1"
      data-rwb-react-wind-rail="true"
    >
      {isDual ? (
        <div className="rwb-wr-body is-dual">
          <div className="rwb-wr-left">
            {!overseas && <OrderBookSection
              orderBook={vm.orderBook}
              orderBookUnit={resolvedUnit}
              onToggleUnit={handleToggleUnit}
            />}
            <KvGrid cells={vm.quoteCellsDual} />
            <KvGrid cells={vm.valuationCellsDual} />
            <DualTechSection techCells={vm.techCellsDual} />
            {!overseas && <DualCapitalCard vm={vm} onOpenF9={handleOpenF9} />}
          </div>
          <div className="rwb-wr-right">
            <div className="rwb-wr-pane">
              <BasicPane vm={vm} isDual onOpenF9={handleOpenF9} onNewsClick={onNewsClick} />
            </div>
          </div>
        </div>
      ) : (
        <div className="rwb-wr-body is-single">
          <div className="rwb-wr-scroll">
            <div className="rwb-wr-left">
              {!overseas && <OrderBookSection
                orderBook={vm.orderBook}
                orderBookUnit={resolvedUnit}
                onToggleUnit={handleToggleUnit}
              />}
              <KvGrid cells={vm.quoteCellsSingle} />
            </div>
            <div className="rwb-wr-pane" ref={singlePaneRef}>
              {resolvedTab === 'capital' ? (
                <CapitalPane vm={vm} loadingTab={loadingTab} onOpenF9={handleOpenF9} />
              ) : resolvedTab === 'news' ? (
                <NewsPane vm={vm} loadingTab={loadingTab} onOpenF9={handleOpenF9} onNewsClick={onNewsClick} />
              ) : (
                <BasicPane vm={vm} isDual={false} onOpenF9={handleOpenF9} onNewsClick={onNewsClick} />
              )}
            </div>
          </div>
          <div className="rwb-wr-tabs" role="tablist" aria-label="右栏信息切换">
            {tabs.map((tab, idx) => {
              const selected = resolvedTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  className={`rwb-wr-tab${selected ? ' is-active' : ''}`}
                  data-rwb-rail-tab={tab.id}
                  aria-selected={selected}
                  onClick={(e) => {
                    e.preventDefault();
                    handleSelectTab(tab.id);
                  }}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
