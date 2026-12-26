import { canonicalSymbol, filterWatchlistMembers, marketLabel as candidateMarketLabel, overseasIndices, rankCandidates } from './asset-candidates';
import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Badge, Button, GlassCard, GlassModal, GlassSurface, RefreshButton, StateView, StatusBanner, type Tone } from './components';
import { StockValuation, type ValuationController } from './StockValuation';
import { AssetF9View } from './AssetF9View';
import { ShellIcon } from './icons';
import { AssetChartTerminal } from './AssetChartTerminal';
import { KlineOverlayToolbar, StockResonancePanel } from './StockResonancePanel';
import { AssetWindRail, AssetWindRailHeadTools, AssetWindRailLiveStamp } from './AssetWindRail';
import { AssetSearchBox, fetchMultiAssetDirectoryItems } from './AssetSearchBox';
import type {
  AssetTopicBlock,
  AssetWorkspaceProps,
  MarketTableColumn,
  MarketTableRow,
  TeamWatchlistPoolItem,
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

type ChartJsInstanceLike = {
  destroy: () => void;
  update?: (mode?: string) => void;
  options?: {
    plugins?: {
      legend?: { labels?: { color?: string } };
      tooltip?: {
        backgroundColor?: string;
        titleColor?: string;
        bodyColor?: string;
        borderColor?: string;
        borderWidth?: number;
      };
    };
    scales?: Record<string, { ticks?: { color?: string }; grid?: { color?: string } }>;
  };
};

type ChartJsLike = new (
  ctx: HTMLElement | CanvasRenderingContext2D,
  config: Record<string, unknown>,
) => ChartJsInstanceLike;

function readCapitalChartTheme() {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const isDark = root?.dataset?.theme === 'dark';
  const fallback = {
    text: isDark ? '#f4f4f5' : '#111114',
    muted: isDark ? '#8f8f9b' : '#6c6c78',
    line: isDark ? '#232329' : '#e6e6eb',
    surface: isDark ? '#141418' : '#ffffff',
  };
  try {
    const styles = root && typeof window !== 'undefined' ? window.getComputedStyle(root) : null;
    if (!styles) return fallback;
    return {
      text: styles.getPropertyValue('--text').trim() || fallback.text,
      muted: styles.getPropertyValue('--muted').trim() || fallback.muted,
      line: styles.getPropertyValue('--line').trim() || fallback.line,
      surface: styles.getPropertyValue('--surface').trim() || fallback.surface,
    };
  } catch {
    return fallback;
  }
}

function CapitalFlowChart({ block }: { block: AssetTopicBlock }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chart = block.chart;

  useEffect(() => {
    const canvas = canvasRef.current;
    const ChartCtor = (globalThis as { Chart?: ChartJsLike }).Chart;
    if (!canvas || !ChartCtor || !chart?.labels?.length) return;

    const datasets = chart.series?.length
      ? chart.series.map((s) => ({ label: s.name, data: s.values }))
      : [{ label: chart.title || '资金净流向', data: chart.values || [] }];

    const initialTheme = readCapitalChartTheme();
    const instance = new ChartCtor(canvas, {
      type: 'bar',
      data: {
        labels: chart.labels,
        datasets,
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: initialTheme.text } },
          tooltip: {
            backgroundColor: initialTheme.surface,
            titleColor: initialTheme.text,
            bodyColor: initialTheme.text,
            borderColor: initialTheme.line,
            borderWidth: 1,
          },
        },
        scales: {
          x: { ticks: { color: initialTheme.muted }, grid: { color: initialTheme.line } },
          y: { ticks: { color: initialTheme.muted }, grid: { color: initialTheme.line } },
        },
      },
    });
    canvas.setAttribute('data-chart-ready', 'true');

    let themeObserver: MutationObserver | null = null;
    if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined' && document.documentElement) {
      themeObserver = new MutationObserver(() => {
        const next = readCapitalChartTheme();
        const opts = instance.options;
        if (!opts) return;
        if (opts.plugins?.legend?.labels) opts.plugins.legend.labels.color = next.text;
        if (opts.plugins?.tooltip) {
          opts.plugins.tooltip.backgroundColor = next.surface;
          opts.plugins.tooltip.titleColor = next.text;
          opts.plugins.tooltip.bodyColor = next.text;
          opts.plugins.tooltip.borderColor = next.line;
        }
        if (opts.scales) {
          for (const axis of Object.values(opts.scales)) {
            if (axis.ticks) axis.ticks.color = next.muted;
            if (axis.grid) axis.grid.color = next.line;
          }
        }
        instance.update?.('none');
      });
      themeObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
      });
    }

    return () => {
      themeObserver?.disconnect();
      instance.destroy();
      canvas.removeAttribute('data-chart-ready');
    };
  }, [chart]);

  if (!chart) return null;

  return (
    <div className="asset-capital-chart">
      {chart.title ? <div className="asset-block-subtitle">{chart.title}</div> : null}
      <div className="asset-capital-canvas-wrap">
        <canvas ref={canvasRef} data-capital-flow-canvas="" />
      </div>
      {!(globalThis as { Chart?: ChartJsLike }).Chart && chart.values?.length ? (
        <div className="fingpt-mini-bars" aria-label={chart.title || '资金流向'}>
          {chart.values.map((val, idx) => {
            const max = Math.max(...(chart.values || []).map((v) => Math.abs(v)), 1);
            const pct = Math.max(8, Math.round((Math.abs(val) / max) * 100));
            return (
              <div key={`${block.id}-cf-${idx}`} className="fingpt-mini-bar-col">
                <div className="fingpt-mini-bar" style={{ height: `${pct}%` }} />
                <span className="fingpt-mini-bar-label">{chart.labels?.[idx] ?? `${idx + 1}`}</span>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

function AssetTable({
  columns,
  rows,
  ariaLabel,
}: {
  columns: MarketTableColumn[];
  rows: MarketTableRow[];
  ariaLabel?: string;
}) {
  if (!rows.length) return <div className="asset-empty-inline">暂无明细</div>;
  return (
    <div
      className="market-table-scroll"
      tabIndex={0}
      role="region"
      aria-label={ariaLabel || '资产明细表格'}
    >
      <table className="market-table">
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col.key} scope="col" className={col.align === 'right' ? 'is-num' : undefined}>
                {col.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} data-row-id={row.id} data-symbol={row.symbol}>
              {columns.map((col, idx) => {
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

function WatchlistImportHost({
  accountNamespace,
  draftInstanceId,
  listsJson,
  onImportWatchlist,
}: {
  accountNamespace: string;
  draftInstanceId: string;
  listsJson: string;
  onImportWatchlist?: AssetWorkspaceProps['onImportWatchlist'];
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let el = host.querySelector('rwb-watchlist-import') as HTMLElement | null;
    if (!el) {
      el = document.createElement('rwb-watchlist-import');
      host.appendChild(el);
    }
    el.setAttribute('data-lists', listsJson || '[]');
    el.setAttribute('data-account-namespace', accountNamespace);
    el.setAttribute('data-draft-instance-id', draftInstanceId);
  }, [accountNamespace, draftInstanceId, listsJson]);

  return (
    <div className="asset-watchlist-import-wrap" key={`${accountNamespace}:${draftInstanceId}`}>
      <div ref={hostRef} className="asset-watchlist-import-host" />
      {onImportWatchlist ? (
        <Button
          type="button"
          variant="ghost"
          data-watchlist-quick-import=""
          onClick={() => onImportWatchlist({ listName: '默认自选' })}
        >
          导入自选清单
        </Button>
      ) : null}
    </div>
  );
}

interface TerminalCell {
  label: string;
  value: string;
  tone?: string;
}

interface TerminalMiniBar {
  label: string;
  revenueText: string;
  profitText: string;
  revPct: number;
  profitPct: number;
  profitNegative?: boolean;
}

interface AssetTerminalSnapshot {
  symbol?: string;
  price?: string;
  change?: string;
  changePct?: string;
  tone?: string;
  quoteDate?: string;
  marketStamp?: string;
  provider?: string;
  quoteCells?: TerminalCell[];
  returns?: TerminalCell[];
  financialMatrix?: {
    overseas?: boolean;
    unitNotice?: string;
    periods: string[];
    rows: Array<{ label: string; values: string[] }>;
  } | null;
  miniBars?: TerminalMiniBar[];
  profileRows?: Array<{ label: string; value: string }>;
}

interface RecentAssetEntry {
  assetType?: string;
  symbol: string;
  name: string;
}

const MAX_RECENT_ASSETS = 50;

function recentStorageKey(accountNamespace: string): string {
  return `rwb.asset.recent.v1:${accountNamespace || 'single-user'}`;
}

function readRecentAssets(accountNamespace: string): RecentAssetEntry[] {
  try {
    const raw = globalThis.localStorage?.getItem(recentStorageKey(accountNamespace));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const seen = new Set<string>();
    return parsed
      .filter((item) => item && typeof item.symbol === 'string' && item.symbol.trim())
      .slice(0, MAX_RECENT_ASSETS)
      .map((item) => ({
        symbol: canonicalSymbol(item.symbol, item.assetType || item.asset_type),
        assetType: item.assetType || item.asset_type,
        name: String(item.name || item.symbol).trim(),
      }))
      .filter(({ symbol }) => {
        if (!symbol || seen.has(symbol)) return false;
        seen.add(symbol);
        return true;
      });
  } catch {
    return [];
  }
}

function writeRecentAssets(accountNamespace: string, items: RecentAssetEntry[]): void {
  try {
    globalThis.localStorage?.setItem(
      recentStorageKey(accountNamespace),
      JSON.stringify(items.slice(0, MAX_RECENT_ASSETS)),
    );
  } catch {
    // Ignore storage quota or disabled storage errors.
  }
}

function reorderListByTarget(
  ids: string[],
  sourceId: string,
  targetId: string,
  pos: 'before' | 'after',
): string[] | null {
  if (!sourceId || !targetId || sourceId === targetId) return null;
  const withoutSource = ids.filter((id) => id !== sourceId);
  if (withoutSource.length === ids.length) return null;
  const targetIdx = withoutSource.indexOf(targetId);
  if (targetIdx < 0) return null;
  const insertAt = pos === 'after' ? targetIdx + 1 : targetIdx;
  const next = [...withoutSource.slice(0, insertAt), sourceId, ...withoutSource.slice(insertAt)];
  if (next.every((id, i) => id === ids[i])) return null;
  return next;
}

interface WatchlistLiveItem {
  storedSymbol?: string;
  storedAssetType?: string;
  pinyinAbbr?: string;
  navigationUnavailable?: string;
  quoteInfo?: string;
  symbol: string;
  name: string;
  market?: string;
  price?: string;
  priceNum?: number | null;
  change?: string;
  changeNum?: number | null;
  changePct?: string;
  changePctNum?: number | null;
  amplitude?: string;
  amplitudeNum?: number | null;
  open?: string;
  openNum?: number | null;
  yclose?: string;
  high?: string;
  highNum?: number | null;
  low?: string;
  lowNum?: number | null;
  volume?: string;
  volumeNum?: number | null;
  amount?: string;
  amountNum?: number | null;
  tone?: string;
  active?: boolean;
  listId?: string;
  listName?: string;
}

interface AssetSearchCandidate {
  asset: string;
  name?: string;
  exchange?: string;
  asset_type?: string;
}

interface PreviewKlineBar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
}

function WatchlistMiniChart({ bars, tone }: { bars: PreviewKlineBar[]; tone?: string }) {
  if (!bars || bars.length < 2) {
    return (
      <div className="asset-wl-chart-empty rwb-inline-skel-chart" role="status" aria-label="正在加载近期日线走势">
        <div className="rwb-skel-bar is-chart" />
      </div>
    );
  }
  const w = 320;
  const h = 152;
  const padX = 6;
  const padTop = 12;
  const priceBottom = 112;
  const volTop = 120;
  const volBottom = 148;
  const closes = bars.map((b) => Number(b.close)).filter(Number.isFinite);
  if (closes.length < 2) return null;
  const minVal = Math.min(...closes);
  const maxVal = Math.max(...closes);
  const span = Math.max(maxVal - minVal, maxVal * 0.005 || 1);
  const toX = (i: number) => padX + (i / (closes.length - 1)) * (w - padX * 2);
  const toY = (v: number) => padTop + (1 - (v - minVal) / span) * (priceBottom - padTop);
  const linePoints = closes.map((v, i) => `${toX(i).toFixed(1)},${toY(v).toFixed(1)}`).join(' ');
  const areaPoints = `${padX},${priceBottom} ${linePoints} ${(w - padX).toFixed(1)},${priceBottom}`;
  const ma5Points = closes
    .map((_, i) => {
      const start = Math.max(0, i - 4);
      const slice = closes.slice(start, i + 1);
      const avg = slice.reduce((a, b) => a + b, 0) / slice.length;
      return `${toX(i).toFixed(1)},${toY(avg).toFixed(1)}`;
    })
    .join(' ');
  const vols = bars.map((b) => Math.max(0, Number(b.volume) || 0));
  const maxVol = Math.max(...vols, 1);
  const barW = Math.max(1.5, ((w - padX * 2) / bars.length) * 0.65);
  const strokeClass = tone === 'down' ? 'is-down' : 'is-up';
  const midY = (padTop + priceBottom) / 2;
  return (
    <div className="asset-wl-chart-box">
      <div className="asset-wl-chart-bounds">
        <span>高 {maxVal.toFixed(2)}</span>
        <span>{bars[0]?.date?.slice(5)} ~ {bars[bars.length - 1]?.date?.slice(5)}</span>
        <span>低 {minVal.toFixed(2)}</span>
      </div>
      <svg className={`asset-wl-mini-svg ${strokeClass}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="近期日线与成交量走势">
        <line className="wl-grid" x1={padX} y1={padTop} x2={w - padX} y2={padTop} />
        <line className="wl-grid" x1={padX} y1={midY} x2={w - padX} y2={midY} />
        <line className="wl-grid" x1={padX} y1={priceBottom} x2={w - padX} y2={priceBottom} />
        <polygon className="wl-area" points={areaPoints} />
        <polyline className="wl-ma5" points={ma5Points} fill="none" />
        <polyline className="wl-line" points={linePoints} fill="none" />
        {bars.map((b, i) => {
          const vh = Math.max(1, (vols[i] / maxVol) * (volBottom - volTop));
          const up = Number(b.close) >= Number(b.open ?? b.close);
          return (
            <rect
              key={b.date || i}
              className={up ? 'wl-vol-up' : 'wl-vol-down'}
              x={(toX(i) - barW / 2).toFixed(1)}
              y={(volBottom - vh).toFixed(1)}
              width={barW.toFixed(1)}
              height={vh.toFixed(1)}
            />
          );
        })}
      </svg>
    </div>
  );
}

function WatchlistDayRange({ low, high, open, price, tone }: { low?: string; high?: string; open?: string; price?: string; tone?: string }) {
  const l = Number(low);
  const h = Number(high);
  const p = Number(price);
  const o = Number(open);
  if (!Number.isFinite(l) || !Number.isFinite(h) || !Number.isFinite(p) || h <= l) return null;
  const pct = Math.max(0, Math.min(100, ((p - l) / (h - l)) * 100));
  const openPct = Number.isFinite(o) ? Math.max(0, Math.min(100, ((o - l) / (h - l)) * 100)) : null;
  return (
    <div className="asset-wl-range" aria-label={`日内区间 ${low} 至 ${high}`}>
      <div className="asset-wl-range-head">
        <span>日内区间</span>
        <span>{low} – {high}</span>
      </div>
      <div className="asset-wl-range-track">
        <span className={`asset-wl-range-fill${tone && tone !== 'flat' ? ` tone-${tone}` : ''}`} style={{ width: `${pct}%` }} />
        {openPct !== null ? <span className="asset-wl-range-open" style={{ left: `${openPct}%` }} title={`今开 ${open}`} /> : null}
        <span className={`asset-wl-range-dot${tone && tone !== 'flat' ? ` tone-${tone}` : ''}`} style={{ left: `${pct}%` }} title={`现价 ${price}`} />
      </div>
    </div>
  );
}

type AssetWorkspaceExtendedProps = AssetWorkspaceProps & {
  valuation?: ValuationController;
  landingMode?: 'watchlist' | 'search';
  terminalSnapshot?: AssetTerminalSnapshot | null;
  watchlistLoading?: boolean;
  watchlistQuotesBySymbol?: Record<string, WatchlistLiveItem>;
  watchlistPreview?: { symbol?: string; bars?: PreviewKlineBar[] } | null;
  onPreviewSymbol?: (symbol: string) => void;
  onSearchAssets?: (query: string, options?: { limit?: number }) => Promise<{ items?: AssetSearchCandidate[] }>;
  onCreateWatchlist?: (name: string) => Promise<{ ok?: boolean; id?: string; name?: string; error?: string } | void>;
  onAddWatchlistSymbol?: (payload: { watchlistId?: string; asset: string; name?: string; asset_type?: string }) => Promise<{ ok?: boolean; error?: string } | void>;
  onRemoveWatchlistItem?: (watchlistId: string, asset: string) => Promise<{ ok?: boolean; error?: string } | void>;
  onDeleteWatchlist?: (watchlistId: string) => Promise<{ ok?: boolean; error?: string } | void>;
  onRenameWatchlist?: (watchlistId: string, name: string) => Promise<{ ok?: boolean; error?: string } | void>;
  onReorderWatchlists?: (watchlistIds: string[]) => Promise<{ ok?: boolean; error?: string } | void>;
  onReorderWatchlistItems?: (watchlistId: string, assets: string[]) => Promise<{ ok?: boolean; error?: string } | void>;
};

function WatchlistManagerModal({
  open,
  onClose,
  watchlists,
  liveWatchlist,
  initialGroupId,
  queryAssetCandidates,
  onCreateWatchlist,
  onRenameWatchlist,
  onDeleteWatchlist,
  onReorderWatchlists,
  onAddWatchlistSymbol,
  onRemoveWatchlistItem,
  onReorderWatchlistItems,
}: {
  open: boolean;
  onClose: () => void;
  watchlists: Array<{ id: string; name: string }>;
  liveWatchlist: WatchlistLiveItem[];
  initialGroupId: string;
  queryAssetCandidates: (q: string) => Promise<AssetSearchCandidate[]>;
  onCreateWatchlist?: AssetWorkspaceExtendedProps['onCreateWatchlist'];
  onRenameWatchlist?: AssetWorkspaceExtendedProps['onRenameWatchlist'];
  onDeleteWatchlist?: AssetWorkspaceExtendedProps['onDeleteWatchlist'];
  onReorderWatchlists?: AssetWorkspaceExtendedProps['onReorderWatchlists'];
  onAddWatchlistSymbol?: AssetWorkspaceExtendedProps['onAddWatchlistSymbol'];
  onRemoveWatchlistItem?: AssetWorkspaceExtendedProps['onRemoveWatchlistItem'];
  onReorderWatchlistItems?: AssetWorkspaceExtendedProps['onReorderWatchlistItems'];
}) {
  const [activeGroupId, setActiveGroupId] = useState(initialGroupId || watchlists[0]?.id || '');
  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const [creating, setCreating] = useState(false);
  const [createName, setCreateName] = useState('');
  const [renamingId, setRenamingId] = useState('');
  const [renameText, setRenameText] = useState('');
  const [quickQuery, setQuickQuery] = useState('');
  const [quickSuggestions, setQuickSuggestions] = useState<AssetSearchCandidate[]>([]);
  const [quickActiveIdx, setQuickActiveIdx] = useState(0);
  const [quickOpen, setQuickOpen] = useState(false);
  const [quickError, setQuickError] = useState('');
  const [pendingConfirm, setPendingConfirm] = useState<
    | { kind: 'delete_group'; id: string; name: string; count: number }
    | { kind: 'clear_group'; id: string; name: string; count: number }
    | null
  >(null);
  const [busy, setBusy] = useState(false);
  const [dragGrpId, setDragGrpId] = useState('');
  const [dragOverGrp, setDragOverGrp] = useState<{ id: string; pos: 'before' | 'after' } | null>(null);
  const [dragSym, setDragSym] = useState('');
  const [dragOverSym, setDragOverSym] = useState<{ symbol: string; pos: 'before' | 'after' } | null>(null);
  const quickReqRef = useRef(0);

  useEffect(() => {
    if (!open) return;
    setActiveGroupId(initialGroupId || watchlists[0]?.id || '');
    setSelectedSyms([]);
    setCreating(false);
    setCreateName('');
    setRenamingId('');
    setRenameText('');
    setQuickQuery('');
    setQuickSuggestions([]);
    setQuickOpen(false);
    setQuickError('');
    setPendingConfirm(null);
  }, [open, initialGroupId]);

  useEffect(() => {
    if (!open || !pendingConfirm) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        setPendingConfirm(null);
      }
    };
    globalThis.addEventListener?.('keydown', onKey, true);
    return () => globalThis.removeEventListener?.('keydown', onKey, true);
  }, [open, pendingConfirm]);

  useEffect(() => {
    if (!open) return;
    const q = quickQuery.trim();
    if (!q) {
      setQuickSuggestions([]);
      setQuickOpen(false);
      setQuickActiveIdx(0);
      return;
    }
    const reqId = ++quickReqRef.current;
    const timer = globalThis.setTimeout(() => {
      void queryAssetCandidates(q)
        .then((items) => {
          if (reqId !== quickReqRef.current) return;
          setQuickError('');
          setQuickSuggestions(items);
          setQuickActiveIdx(0);
          setQuickOpen(true);
        })
        .catch(() => {
          if (reqId !== quickReqRef.current) return;
          setQuickSuggestions([]);
          setQuickError('证券目录读取失败，请重试。');
          setQuickOpen(false);
        });
    }, 120);
    return () => {
      globalThis.clearTimeout(timer);
      quickReqRef.current += 1;
    };
  }, [open, quickQuery, activeGroupId]);

  const activeGroup = watchlists.find((w) => w.id === activeGroupId) || watchlists[0] || null;
  const activeGroupIdx = activeGroup ? watchlists.findIndex((w) => w.id === activeGroup.id) : -1;
  const groupItems = activeGroup
    ? liveWatchlist.filter((item) =>
        item.listId ? item.listId === activeGroup.id : item.listName === activeGroup.name,
      ).map(item => item.storedSymbol ? { ...item, symbol: item.storedSymbol } : item)
    : [];
  const validSelected = selectedSyms.filter((s) => groupItems.some((item) => item.symbol === s));

  const moveGroup = (delta: -1 | 1) => {
    if (!activeGroup || activeGroupIdx < 0 || !onReorderWatchlists) return;
    const nextIdx = activeGroupIdx + delta;
    if (nextIdx < 0 || nextIdx >= watchlists.length) return;
    const ids = watchlists.map((w) => w.id);
    const [moved] = ids.splice(activeGroupIdx, 1);
    ids.splice(nextIdx, 0, moved);
    void onReorderWatchlists(ids);
  };

  const commitCreateGroup = async () => {
    const clean = createName.trim();
    if (!clean || busy) return;
    setBusy(true);
    try {
      const res = await onCreateWatchlist?.(clean);
      if (res && res.ok !== false && res.id) {
        setActiveGroupId(res.id);
        setSelectedSyms([]);
      }
      setCreating(false);
      setCreateName('');
    } finally {
      setBusy(false);
    }
  };

  const commitRenameGroup = async (id: string, prevName: string) => {
    const clean = renameText.trim();
    setRenamingId('');
    setRenameText('');
    if (!clean || clean === prevName || !onRenameWatchlist) return;
    await onRenameWatchlist(id, clean);
  };

  const handleDeleteGroup = async () => {
    if (!activeGroup || !onDeleteWatchlist || busy) return;
    const nextGroup = watchlists.find((w) => w.id !== activeGroup.id);
    setActiveGroupId(nextGroup?.id || '');
    setSelectedSyms([]);
    await onDeleteWatchlist(activeGroup.id);
  };

  const moveSelectedItems = (mode: 'top' | 'up' | 'down' | 'bottom') => {
    if (!activeGroup || !validSelected.length || !onReorderWatchlistItems) return;
    const sel = new Set(validSelected);
    const symbols = groupItems.map((i) => i.symbol);
    let next: string[];
    if (mode === 'top') {
      next = [...symbols.filter((s) => sel.has(s)), ...symbols.filter((s) => !sel.has(s))];
    } else if (mode === 'bottom') {
      next = [...symbols.filter((s) => !sel.has(s)), ...symbols.filter((s) => sel.has(s))];
    } else if (mode === 'up') {
      next = [...symbols];
      for (let i = 1; i < next.length; i += 1) {
        if (sel.has(next[i]) && !sel.has(next[i - 1])) {
          const tmp = next[i - 1];
          next[i - 1] = next[i];
          next[i] = tmp;
        }
      }
    } else {
      next = [...symbols];
      for (let i = next.length - 2; i >= 0; i -= 1) {
        if (sel.has(next[i]) && !sel.has(next[i + 1])) {
          const tmp = next[i + 1];
          next[i + 1] = next[i];
          next[i] = tmp;
        }
      }
    }
    if (next.some((s, i) => s !== symbols[i])) {
      void onReorderWatchlistItems(activeGroup.id, next);
    }
  };

  const handleDeleteSelectedItems = async () => {
    if (!activeGroup || !validSelected.length || !onRemoveWatchlistItem || busy) return;
    setBusy(true);
    try {
      for (const sym of validSelected) {
        await onRemoveWatchlistItem(activeGroup.id, sym);
      }
      setSelectedSyms([]);
    } finally {
      setBusy(false);
    }
  };

  const handleClearGroupItems = async () => {
    if (!activeGroup || !groupItems.length || !onRemoveWatchlistItem || busy) return;
    setBusy(true);
    try {
      for (const item of groupItems) {
        await onRemoveWatchlistItem(activeGroup.id, item.symbol);
      }
      setSelectedSyms([]);
    } finally {
      setBusy(false);
    }
  };

  const commitQuickAdd = async (candidate: AssetSearchCandidate) => {
    if (!candidate?.asset || !onAddWatchlistSymbol || busy) return;
    setBusy(true);
    setQuickError('');
    try {
      const res = await onAddWatchlistSymbol({
        watchlistId: activeGroup?.id || '',
        asset: candidate.asset,
        asset_type: candidate.asset_type,
        name: candidate.name || candidate.asset,
      });
      if (res && res.ok === false) {
        setQuickError(res.error || '添加失败');
        return;
      }
      setQuickQuery('');
      setQuickSuggestions([]);
      setQuickOpen(false);
      setQuickActiveIdx(0);
    } catch (err) {
      setQuickError(err instanceof Error ? err.message : '添加失败');
    } finally {
      setBusy(false);
    }
  };

  const handleQuickAddEnter = async () => {
    if (busy) return;
    if (quickOpen && quickSuggestions[quickActiveIdx]) {
      await commitQuickAdd(quickSuggestions[quickActiveIdx]);
      return;
    }
    if (quickQuery.trim()) {
      setQuickOpen(true);
      if (!quickSuggestions.length) setQuickError('请从匹配结果中选择证券。');
    }
  };

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="板块管理"
      size="lg"
      closeOnEscape={!creating && !renamingId && !quickOpen && !pendingConfirm}
      className="asset-wl-mgr-dialog"
    >
      <div className="asset-wl-mgr-modal">
        <div className="asset-wl-mgr-toolbar">
          <div className="asset-wl-mgr-tools-left">
            <Button
              variant={creating ? 'ghost' : 'secondary'}
              size="sm"
              onClick={() => {
                setCreating((v) => !v);
                setCreateName('');
              }}
            >
              {creating ? '取消' : '新建'}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!activeGroup || activeGroupIdx <= 0}
              onClick={() => moveGroup(-1)}
            >
              上移
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!activeGroup || activeGroupIdx < 0 || activeGroupIdx >= watchlists.length - 1}
              onClick={() => moveGroup(1)}
            >
              下移
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!activeGroup || !onRenameWatchlist}
              onClick={() => {
                if (!activeGroup) return;
                setRenamingId(activeGroup.id);
                setRenameText(activeGroup.name);
              }}
            >
              更名
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={!activeGroup || !onDeleteWatchlist || busy}
              onClick={() => {
                if (!activeGroup) return;
                setPendingConfirm({
                  kind: 'delete_group',
                  id: activeGroup.id,
                  name: activeGroup.name,
                  count: groupItems.length,
                });
              }}
            >
              删除
            </Button>
          </div>
          <div className="asset-wl-mgr-tools-right">
            <Button
              variant="danger"
              size="sm"
              disabled={!validSelected.length || !onRemoveWatchlistItem || busy}
              onClick={() => void handleDeleteSelectedItems()}
            >
              删除品种{validSelected.length > 0 ? ` (${validSelected.length})` : ''}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="is-danger-ghost"
              disabled={!groupItems.length || !onRemoveWatchlistItem || busy}
              onClick={() => {
                if (!activeGroup) return;
                setPendingConfirm({
                  kind: 'clear_group',
                  id: activeGroup.id,
                  name: activeGroup.name,
                  count: groupItems.length,
                });
              }}
            >
              清空板块
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!groupItems.length}
              onClick={() => {
                const sel = new Set(validSelected);
                setSelectedSyms(groupItems.filter((i) => !sel.has(i.symbol)).map((i) => i.symbol));
              }}
            >
              反选
            </Button>
          </div>
        </div>

        {pendingConfirm ? (
          <div className="asset-wl-mgr-confirm" role="alertdialog" aria-label="确认操作">
            <span className="asset-wl-mgr-confirm-text">
              {pendingConfirm.kind === 'delete_group'
                ? `确认删除板块「${pendingConfirm.name}」？${pendingConfirm.count > 0 ? `内含 ${pendingConfirm.count} 只自选股将一并移除。` : '删除后无法恢复。'}`
                : `确认清空板块「${pendingConfirm.name}」内的全部 ${pendingConfirm.count} 只自选股？`}
            </span>
            <div className="asset-wl-mgr-confirm-actions">
              <Button
                variant="secondary"
                size="sm"
                disabled={busy}
                autoFocus
                onClick={() => setPendingConfirm(null)}
              >
                取消
              </Button>
              <Button
                variant="danger"
                size="sm"
                pending={busy}
                onClick={() => {
                  const target = pendingConfirm;
                  setPendingConfirm(null);
                  if (target.kind === 'delete_group') void handleDeleteGroup();
                  else void handleClearGroupItems();
                }}
              >
                {pendingConfirm.kind === 'delete_group' ? '确认删除' : '确认清空'}
              </Button>
            </div>
          </div>
        ) : null}

        <div className="asset-wl-mgr-body">
          <div className="asset-wl-mgr-left">
            <div className="asset-wl-mgr-colhead">自定义板块 ({watchlists.length})</div>
            {creating ? (
              <form
                className="asset-wl-create-capsule"
                onSubmit={(e) => {
                  e.preventDefault();
                  void commitCreateGroup();
                }}
              >
                <input
                  type="text"
                  className="asset-wl-create-input"
                  value={createName}
                  onChange={(e) => setCreateName(e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') {
                      setCreating(false);
                      setCreateName('');
                    }
                  }}
                  maxLength={80}
                  placeholder="板块名称，回车创建"
                  autoFocus
                />
              </form>
            ) : null}
            <div className="asset-wl-mgr-list">
              {watchlists.map((wl) => {
                const isActive = activeGroup?.id === wl.id;
                const isRenaming = renamingId === wl.id;
                const canDrag = Boolean(onReorderWatchlists) && watchlists.length > 1 && !isRenaming;
                const dropCls =
                  dragOverGrp?.id === wl.id && dragGrpId && dragGrpId !== wl.id ? ` is-drop-${dragOverGrp.pos}` : '';
                const count = liveWatchlist.filter((item) =>
                  item.listId ? item.listId === wl.id : item.listName === wl.name,
                ).length;
                return (
                  <div
                    key={wl.id}
                    role="button"
                    tabIndex={0}
                    className={`asset-wl-mgr-row${isActive ? ' is-active' : ''}${dragGrpId === wl.id ? ' is-dragging' : ''}${dropCls}`}
                    draggable={canDrag}
                    onClick={() => {
                      if (isRenaming) return;
                      setActiveGroupId(wl.id);
                      setSelectedSyms([]);
                      setQuickError('');
                      setPendingConfirm(null);
                    }}
                    onDoubleClick={() => {
                      if (!onRenameWatchlist) return;
                      setRenamingId(wl.id);
                      setRenameText(wl.name);
                    }}
                    onDragStart={(e) => {
                      if (!canDrag) return;
                      setDragGrpId(wl.id);
                      e.dataTransfer.effectAllowed = 'move';
                      e.dataTransfer.setData('text/plain', wl.id);
                    }}
                    onDragOver={(e) => {
                      if (!canDrag || !dragGrpId || dragGrpId === wl.id) return;
                      e.preventDefault();
                      const rect = e.currentTarget.getBoundingClientRect();
                      const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                      setDragOverGrp((prev) => (prev?.id === wl.id && prev.pos === pos ? prev : { id: wl.id, pos }));
                    }}
                    onDragLeave={(e) => {
                      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                        setDragOverGrp((prev) => (prev?.id === wl.id ? null : prev));
                      }
                    }}
                    onDrop={(e) => {
                      if (!canDrag || !dragGrpId) return;
                      e.preventDefault();
                      const pos = dragOverGrp?.id === wl.id ? dragOverGrp.pos : 'before';
                      const nextIds = reorderListByTarget(watchlists.map((w) => w.id), dragGrpId, wl.id, pos);
                      setDragGrpId('');
                      setDragOverGrp(null);
                      if (nextIds) void onReorderWatchlists?.(nextIds);
                    }}
                    onDragEnd={() => {
                      setDragGrpId('');
                      setDragOverGrp(null);
                    }}
                  >
                    {isRenaming ? (
                      <input
                        type="text"
                        className="asset-wl-rename-input"
                        value={renameText}
                        maxLength={80}
                        autoFocus
                        onClick={(e) => e.stopPropagation()}
                        onFocus={(e) => e.currentTarget.select()}
                        onChange={(e) => setRenameText(e.currentTarget.value)}
                        onBlur={() => void commitRenameGroup(wl.id, wl.name)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault();
                            void commitRenameGroup(wl.id, wl.name);
                          } else if (e.key === 'Escape') {
                            e.stopPropagation();
                            setRenamingId('');
                            setRenameText('');
                          }
                        }}
                      />
                    ) : (
                      <>
                        <span className="asset-wl-group-label">{wl.name}</span>
                        <span className="asset-wl-group-count">{count}</span>
                      </>
                    )}
                  </div>
                );
              })}
              {!watchlists.length ? <div className="asset-wl-mgr-empty">暂无板块，点击上方「新建」创建。</div> : null}
            </div>
          </div>

          <div className="asset-wl-mgr-right">
            <div className="asset-wl-mgr-colhead">
              {activeGroup ? `${activeGroup.name} (${groupItems.length})` : '板块成份'}
            </div>
            <div className="asset-wl-mgr-right-split">
              <div className="asset-wl-mgr-list">
                {groupItems.map((item) => {
                  const checked = validSelected.includes(item.symbol);
                  const canDrag = Boolean(onReorderWatchlistItems) && groupItems.length > 1;
                  const dropCls =
                    dragOverSym?.symbol === item.symbol && dragSym && dragSym !== item.symbol
                      ? ` is-drop-${dragOverSym.pos}`
                      : '';
                  return (
                    <div
                      key={item.symbol}
                      role="option"
                      aria-selected={checked}
                      className={`asset-wl-mgr-row asset-wl-mgr-stock${checked ? ' is-active' : ''}${dragSym === item.symbol ? ' is-dragging' : ''}${dropCls}`}
                      draggable={canDrag}
                      onClick={() => {
                        setSelectedSyms((prev) =>
                          prev.includes(item.symbol) ? prev.filter((s) => s !== item.symbol) : [...prev, item.symbol],
                        );
                      }}
                      onDragStart={(e) => {
                        if (!canDrag) return;
                        setDragSym(item.symbol);
                        e.dataTransfer.effectAllowed = 'move';
                        e.dataTransfer.setData('text/plain', item.symbol);
                      }}
                      onDragOver={(e) => {
                        if (!canDrag || !dragSym || dragSym === item.symbol) return;
                        e.preventDefault();
                        const rect = e.currentTarget.getBoundingClientRect();
                        const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                        setDragOverSym((prev) =>
                          prev?.symbol === item.symbol && prev.pos === pos ? prev : { symbol: item.symbol, pos },
                        );
                      }}
                      onDragLeave={(e) => {
                        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                          setDragOverSym((prev) => (prev?.symbol === item.symbol ? null : prev));
                        }
                      }}
                      onDrop={(e) => {
                        if (!canDrag || !dragSym || !activeGroup) return;
                        e.preventDefault();
                        const pos = dragOverSym?.symbol === item.symbol ? dragOverSym.pos : 'before';
                        const next = reorderListByTarget(groupItems.map((i) => i.symbol), dragSym, item.symbol, pos);
                        setDragSym('');
                        setDragOverSym(null);
                        if (next) void onReorderWatchlistItems?.(activeGroup.id, next);
                      }}
                      onDragEnd={() => {
                        setDragSym('');
                        setDragOverSym(null);
                      }}
                    >
                      <span className="asset-wl-mgr-code">{item.symbol}</span>
                      <span className="asset-wl-mgr-name">[{item.name}]</span>
                    </div>
                  );
                })}
                {!groupItems.length ? <div className="asset-wl-mgr-empty">当前板块暂无成份股，在下方快速添加。</div> : null}
              </div>

              <div className="asset-wl-mgr-rail" aria-label="排序控制">
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="置顶"
                  aria-label="置顶所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('top')}
                >
                  ⤒
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="上移"
                  aria-label="上移所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('up')}
                >
                  ↑
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="下移"
                  aria-label="下移所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('down')}
                >
                  ↓
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="置底"
                  aria-label="置底所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('bottom')}
                >
                  ⤓
                </Button>
              </div>
            </div>

            <div className="asset-wl-mgr-footer">
              <span className="asset-wl-mgr-foot-lbl">快速添加</span>
              <div className="asset-wl-mgr-quick-wrap">
                <input
                  type="text"
                  className="asset-wl-mgr-quick-input"
                  value={quickQuery}
                  onChange={(e) => {
                    quickReqRef.current += 1;
                    setQuickSuggestions([]);
                    setQuickOpen(false);
                    setQuickQuery(e.currentTarget.value);
                    if (quickError) setQuickError('');
                  }}
                  onFocus={() => {
                    if (quickSuggestions.length > 0) setQuickOpen(true);
                  }}
                  onBlur={() => {
                    globalThis.setTimeout(() => setQuickOpen(false), 120);
                  }}
                  onKeyDown={(e) => {
                    if (e.nativeEvent?.isComposing) return;
                    if (e.key === 'ArrowDown') {
                      if (!quickSuggestions.length) return;
                      e.preventDefault();
                      setQuickOpen(true);
                      setQuickActiveIdx((prev) => (prev + 1) % quickSuggestions.length);
                    } else if (e.key === 'ArrowUp') {
                      if (!quickSuggestions.length) return;
                      e.preventDefault();
                      setQuickOpen(true);
                      setQuickActiveIdx((prev) => (prev - 1 + quickSuggestions.length) % quickSuggestions.length);
                    } else if (e.key === 'Escape') {
                      e.stopPropagation();
                      setQuickOpen(false);
                    } else if (e.key === 'Enter') {
                      e.preventDefault();
                      void handleQuickAddEnter();
                    }
                  }}
                  placeholder="代码 / 简称 / 简拼，回车加入"
                  disabled={busy}
                  autoComplete="off"
                />
                {quickError ? <span className="asset-wl-add-err" role="alert">{quickError}</span> : null}
                {quickOpen ? (
                  <div className="asset-wl-suggest-popup is-upward" role="listbox" aria-label="快速添加候选">
                    {quickSuggestions.length > 0 ? (
                      quickSuggestions.map((cand, idx) => (
                        <button
                          key={cand.asset}
                          type="button"
                          role="option"
                          aria-selected={idx === quickActiveIdx}
                          className={`asset-wl-suggest-item${idx === quickActiveIdx ? ' is-active' : ''}`}
                          onMouseEnter={() => setQuickActiveIdx(idx)}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            void commitQuickAdd(cand);
                          }}
                        >
                          <span className="asset-wl-suggest-name">{cand.name || cand.asset}</span>
                          <span className="asset-wl-suggest-code">{cand.asset}</span>
                          <span className="asset-wl-suggest-ex">{candidateMarketLabel(cand) || cand.exchange}</span>
                        </button>
                      ))
                    ) : (
                      <div className="asset-wl-suggest-empty">未找到匹配标的</div>
                    )}
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      </div>
    </GlassModal>
  );
}

export function AssetWorkspace(props: AssetWorkspaceExtendedProps) {
  if (props.valuation) return <StockValuation symbol={props.symbol} tabs={props.topicTabs} controller={props.valuation} />;
  return <AssetDashboard {...props} />;
}

function AssetDashboard(props: AssetWorkspaceExtendedProps) {
  const {
    section,
    landingMode = 'watchlist',
    accountNamespace,
    draftInstanceId,
    symbol,
    assetType = 'stock',
    assetIdentity,
    assetName,
    marketLabel,
    observationId = '',
    activeTopic,
    title,
    f9,
    notices = [],
    loading = false,
    error = null,
    listDrawerOpen = false,
    listsJson = '[]',
    watchlists = [],
    watchlistNames = [],
    activeListName = '',
    watchlistItems = [],
    watchlistLoading = false,
    watchlistQuotesBySymbol = {},
    watchlistPreview = null,
    quoteMetrics = [],
    windMetrics = [],
    windRail = null,
    assetSearch = null,
    terminalSnapshot = null,
    topicTabs,
    topicBlocks = [],
    topicLoading = false,
    topicError = null,
    searchPlaceholder = '筛选指数、基金或债券代码/名称',
    workbenchQuery = '',
    workbenchHandoffHref = '#/fingpt',
    fingptHandoffHref = '#/fingpt',
    workbenchRows = [],
    workbenchColumns = [],
    workbenchSummaryCards = [],
    workbenchCapabilities = [],
    workbenchDatasetIds = [],
    workbenchSourceSession = '',
    workbenchResult = null,
    chartController = null,
    onSelectSymbol,
    onSelectTopic,
    onToggleListDrawer,
    onWorkbenchSearch,
    onHandoffToFinGPT,
    onImportWatchlist,
    onRefresh,
    onPreviewSymbol,
    onSearchAssets,
    onCreateWatchlist,
    onAddWatchlistSymbol,
    onRemoveWatchlistItem,
    onDeleteWatchlist,
    onRenameWatchlist,
    onReorderWatchlists,
    onReorderWatchlistItems,
  } = props;

  const [drawerOpen, setDrawerOpen] = useState(Boolean(listDrawerOpen));
  const [wbQuery, setWbQuery] = useState(workbenchQuery);
  const [listFilterQuery, setListFilterQuery] = useState('');
  const wbSearchInputRef = useRef<HTMLInputElement | null>(null);
  const listFilterInputRef = useRef<HTMLInputElement | null>(null);
  const listDrawerAsideRef = useRef<HTMLElement | null>(null);
  const [selectedListFilter, setSelectedListFilter] = useState<string>('');
  const [memberQuery, setMemberQuery] = useState('');
  useEffect(() => {
    setMemberQuery('');
  }, [accountNamespace, selectedListFilter]);
  const [creatingGroup, setCreatingGroup] = useState(false);
  const [newGroupName, setNewGroupName] = useState('');
  const [renamingGroupId, setRenamingGroupId] = useState('');
  const [renameGroupDraft, setRenameGroupDraft] = useState('');
  const [managerOpen, setManagerOpen] = useState(false);
  const [teamPoolsOpen, setTeamPoolsOpen] = useState(false);
  const [teamPools, setTeamPools] = useState<TeamWatchlistPoolItem[]>([]);
  const [teamPoolsLoading, setTeamPoolsLoading] = useState(false);
  const [teamPoolsError, setTeamPoolsError] = useState('');
  const [teamCreating, setTeamCreating] = useState(false);
  const [teamPoolName, setTeamPoolName] = useState('');
  const [teamPoolSymbols, setTeamPoolSymbols] = useState('');
  const [teamPoolBusy, setTeamPoolBusy] = useState(false);

  const loadTeamPools = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    setTeamPoolsLoading(true);
    setTeamPoolsError('');
    try {
      const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const res = await fetch(`${base}/api/server/team-watchlists`, {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (!res.ok) {
        setTeamPoolsError('读取团队共享标的池失败');
        return;
      }
      const body = (await res.json()) as { items?: TeamWatchlistPoolItem[] };
      setTeamPools(Array.isArray(body.items) ? body.items : []);
    } catch {
      setTeamPoolsError('读取团队共享标的池失败');
    } finally {
      setTeamPoolsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (teamPoolsOpen) {
      void loadTeamPools();
    }
  }, [teamPoolsOpen, loadTeamPools]);

  const handleCreateTeamPool = async (event: React.FormEvent) => {
    event.preventDefault();
    if (teamPoolBusy || !teamPoolName.trim()) return;
    setTeamPoolBusy(true);
    setTeamPoolsError('');
    try {
      const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const symbols = teamPoolSymbols
        .split(/[\s,，;；]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await fetch(`${base}/api/server/team-watchlists`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: teamPoolName.trim(),
          symbols,
        }),
      });
      if (!res.ok) {
        setTeamPoolsError('创建团队标的池失败，请检查输入');
        return;
      }
      setTeamPoolName('');
      setTeamPoolSymbols('');
      setTeamCreating(false);
      await loadTeamPools();
    } catch {
      setTeamPoolsError('创建团队标的池失败');
    } finally {
      setTeamPoolBusy(false);
    }
  };

  const handleDeleteTeamPool = async (poolId: string) => {
    if (teamPoolBusy) return;
    setTeamPoolBusy(true);
    try {
      const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const res = await fetch(`${base}/api/server/team-watchlists/${encodeURIComponent(poolId)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
      });
      if (res.ok) await loadTeamPools();
    } finally {
      setTeamPoolBusy(false);
    }
  };

  const handleCopyTeamPoolToPersonal = async (pool: TeamWatchlistPoolItem) => {
    if (!onAddWatchlistSymbol || !pool.symbols.length) return;
    setTeamPoolBusy(true);
    try {
      let targetListId = selectedListFilter || watchlists[0]?.id || '';
      if (onCreateWatchlist) {
        const created = await onCreateWatchlist(pool.name);
        if (created && created.ok !== false && created.id) {
          targetListId = created.id;
        }
      }
      for (const sym of pool.symbols.slice(0, 50)) {
        await onAddWatchlistSymbol({
          watchlistId: targetListId || undefined,
          asset: sym.symbol,
          name: sym.name || sym.symbol,
        });
      }
      setTeamPoolsOpen(false);
    } finally {
      setTeamPoolBusy(false);
    }
  };
  const [confirmDeleteGroup, setConfirmDeleteGroup] = useState<{ id: string; name: string; count: number } | null>(null);
  const [starMenuOpen, setStarMenuOpen] = useState(false);
  const [starNewGroup, setStarNewGroup] = useState('');
  const [starBusyId, setStarBusyId] = useState('');
  const starWrapRef = useRef<HTMLDivElement | null>(null);
  const [addQuery, setAddQuery] = useState('');
  const [addSuggestions, setAddSuggestions] = useState<AssetSearchCandidate[]>([]);
  const [addActiveIdx, setAddActiveIdx] = useState(0);
  const [addOpen, setAddOpen] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [addError, setAddError] = useState('');
  const [dragRowSymbol, setDragRowSymbol] = useState<string>('');
  const [dragOverRow, setDragOverRow] = useState<{ symbol: string; pos: 'before' | 'after' } | null>(null);
  const [dragGroupId, setDragGroupId] = useState<string>('');
  const [dragOverGroup, setDragOverGroup] = useState<{ id: string; pos: 'before' | 'after' } | null>(null);
  const addReqIdRef = useRef(0);
  const addInputRef = useRef<HTMLInputElement | null>(null);
  const [sortBy, setSortBy] = useState<{
    key:
      | 'index'
      | 'symbol'
      | 'name'
      | 'priceNum'
      | 'changeNum'
      | 'changePctNum'
      | 'amplitudeNum'
      | 'openNum'
      | 'highNum'
      | 'lowNum'
      | 'volumeNum'
      | 'amountNum';
    dir: 'asc' | 'desc';
  }>({
    key: 'index',
    dir: 'asc',
  });
  const [selectedWlSymbol, setSelectedWlSymbol] = useState<string>('');
  const [recentAssets, setRecentAssets] = useState<RecentAssetEntry[]>(() => readRecentAssets(accountNamespace));

  useEffect(() => {
    setDrawerOpen(Boolean(listDrawerOpen));
  }, [listDrawerOpen]);

  useEffect(() => {
    setWbQuery(workbenchQuery);
  }, [workbenchQuery]);

  useLayoutEffect(() => {
    const aside = listDrawerAsideRef.current;
    if (!aside) return;
    for (const row of aside.querySelectorAll?.('[data-asset-list-code]') || []) {
      (row as HTMLElement).hidden = false;
    }
  }, [listFilterQuery, watchlistItems, drawerOpen]);

  useEffect(() => {
    setRecentAssets(readRecentAssets(accountNamespace));
  }, [accountNamespace]);

  useEffect(() => {
    setStarMenuOpen(false);
    setStarNewGroup('');
  }, [symbol]);

  useEffect(() => {
    if (!starMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (starWrapRef.current && !starWrapRef.current.contains(e.target as Node | null)) {
        setStarMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setStarMenuOpen(false);
    };
    globalThis.document?.addEventListener('mousedown', onPointerDown);
    globalThis.addEventListener?.('keydown', onKeyDown);
    return () => {
      globalThis.document?.removeEventListener('mousedown', onPointerDown);
      globalThis.removeEventListener?.('keydown', onKeyDown);
    };
  }, [starMenuOpen]);

  useEffect(() => {
    if (section !== 'assets' || !symbol) return;
    const cleanSym = canonicalSymbol(symbol);
    if (!cleanSym) return;
    const displayName = assetName && assetName !== '资产工作台' ? assetName : cleanSym;
    setRecentAssets((prev) => {
      const existing = prev.find((item) => item.symbol === cleanSym);
      const bestName =
        displayName !== cleanSym ? displayName : existing?.name || displayName;
      const next = [{ symbol: cleanSym, name: bestName, assetType }, ...prev.filter((item) => item.symbol !== cleanSym)].slice(0, MAX_RECENT_ASSETS);
      writeRecentAssets(accountNamespace, next);
      return next;
    });
  }, [section, symbol, assetName, assetType, accountNamespace]);

  const navigateToStock = (targetSymbol: string, type?: string) => {
    if (!targetSymbol) return;
    if (onSelectSymbol) {
      onSelectSymbol(targetSymbol);
    } else if (globalThis.location) {
      const kind = type || recentAssets.find((row) => row.symbol === targetSymbol)?.assetType || 'stock';
      globalThis.location.hash = `#/assets?asset=${encodeURIComponent(targetSymbol)}&asset_type=${encodeURIComponent(kind)}&view=overview`;
    }
  };

  // The chart request and the highlighted row must use the same visible selection.
  const landing = section === 'assets' && !symbol ? getLandingWatchlist() : null;
  const landingActiveSymbol = landing?.activePreviewItem?.navigationUnavailable ? '' : landing?.activePreviewItem?.symbol || '';

  const onPreviewSymbolRef = useRef(onPreviewSymbol);
  onPreviewSymbolRef.current = onPreviewSymbol;

  useEffect(() => {
    if (!landingActiveSymbol) return;
    onPreviewSymbolRef.current?.(landingActiveSymbol);
  }, [landingActiveSymbol]);

  const queryAssetCandidates = async (rawQuery: string): Promise<AssetSearchCandidate[]> => {
    const q = rawQuery.normalize('NFKC').trim();
    if (!q) return [];
    const local = assetSearch?.searchLocalCatalog?.(q, { limit: 6 }) || overseasIndices(q);
    let items: AssetSearchCandidate[] = [];
    const [fetchedItems, multiItems] = await Promise.all([
      onSearchAssets
        ? onSearchAssets(q, { limit: 20 })
            .then((res) => res?.items || [])
            .catch(() => [])
        : typeof globalThis.fetch === 'function'
          ? globalThis
              .fetch(`/api/research/assets/search?q=${encodeURIComponent(q)}&limit=20`)
              .then((resp) => (resp.ok ? resp.json() : null))
              .then((payload) => payload?.items || [])
              .catch(() => [])
          : Promise.resolve([]),
      fetchMultiAssetDirectoryItems(q, { limit: 12 }),
    ]);
    items = [...fetchedItems, ...multiItems];
    return rankCandidates(q, [...items.map((row) => ({ ...row, name: row?.name || row?.asset })), ...local], 10);
  };

  useEffect(() => {
    if (section !== 'assets' || symbol) return;
    const q = addQuery.trim();
    if (!q) {
      setAddSuggestions([]);
      setAddOpen(false);
      setAddActiveIdx(0);
      return;
    }
    const reqId = ++addReqIdRef.current;
    const timer = globalThis.setTimeout(() => {
      void queryAssetCandidates(q)
        .then((items) => {
          if (reqId !== addReqIdRef.current) return;
          setAddError('');
          setAddSuggestions(items);
          setAddActiveIdx(0);
          setAddOpen(true);
        })
        .catch(() => {
          if (reqId !== addReqIdRef.current) return;
          setAddSuggestions([]);
          setAddError('证券目录读取失败，请重试。');
          setAddOpen(false);
        });
    }, 120);
    return () => {
      globalThis.clearTimeout(timer);
      addReqIdRef.current += 1;
    };
  }, [section, symbol, addQuery, accountNamespace]);

  if (section !== 'assets') {
    return (
      <section
        className="asset-workbench-page"
        data-rwb-react-asset="true"
        data-asset-section={section}
      >
        <div className="rwb-sticky-page-head">
          <header className="asset-page-head">
            <div className="asset-title-group">
              <div className="asset-title-row">
                <h1>{title}</h1>
              </div>
            </div>
            <div className="asset-head-actions">
              <RefreshButton
                size="sm"
                label="刷新"
                data-refresh=""
                onClick={onRefresh ? () => onRefresh() : undefined}
              />
              <a
                className="rwb-btn rwb-btn-primary"
                href={sanitizeHref(workbenchHandoffHref) || '#/fingpt'}
                data-workbench-handoff="fingpt"
                data-source-session={workbenchSourceSession}
                data-dataset-ids={JSON.stringify(workbenchDatasetIds)}
                onClick={
                  onHandoffToFinGPT
                    ? (e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        onHandoffToFinGPT(section);
                      }
                    : undefined
                }
              >
                <ShellIcon name="chat" />
                <span>深度研究</span>
              </a>
            </div>
          </header>

          <nav className="asset-topic-tabs" aria-label="资产工作台子视图">
            <a href="#/assets" className="asset-topic-tab">自选</a>
            <a href="#/assets/indexes" className={`asset-topic-tab${section === 'indexes' ? ' is-active' : ''}`}>指数</a>
            <a href="#/assets/funds" className={`asset-topic-tab${section === 'funds' ? ' is-active' : ''}`}>基金</a>
            <a href="#/assets/bonds" className={`asset-topic-tab${section === 'bonds' ? ' is-active' : ''}`}>债券</a>
          </nav>
        </div>

        <div className="asset-notices" data-asset-workspace-notices="">
          {notices.map((n, idx) => (
            <StatusBanner key={n.id || `aw-notice-${idx}`} tone={toTone(n.tone)}>
              {n.text}
            </StatusBanner>
          ))}
        </div>

        <GlassSurface className="rwb-card asset-workbench-toolbar">
          <div className="market-filter-controls">
            <div className="market-search-input-wrap">
              <input
                ref={wbSearchInputRef}
                type="search"
                className="rwb-input"
                aria-label={searchPlaceholder}
                placeholder={searchPlaceholder}
                value={wbQuery}
                onChange={(e) => {
                  const next = e.currentTarget.value;
                  setWbQuery(next);
                  onWorkbenchSearch?.(next);
                }}
              />
              {wbQuery ? (
                <button
                  type="button"
                  className="market-search-clear"
                  data-workbench-search-clear=""
                  aria-label="清空筛选"
                  onClick={() => {
                    setWbQuery('');
                    onWorkbenchSearch?.('');
                    wbSearchInputRef.current?.focus?.({ preventScroll: true });
                  }}
                >
                  ×
                </button>
              ) : null}
            </div>
          </div>
          {section === 'bonds' ? (
            <p className="asset-inline-note">债券数据源待接入，后续按已核验来源开放。</p>
          ) : null}
          {workbenchCapabilities.length > 0 ? (
            <div className="workbench-query-list">
              {workbenchCapabilities.map((cap) => (
                <form
                  key={cap.id}
                  className="workbench-query-form"
                  data-workbench-query=""
                  data-capability={cap.id}
                >
                  <div className="workbench-form-grid">
                    <strong className="workbench-cap-name">{cap.name}</strong>
                    <label className="workbench-field">
                      <span>来源</span>
                      <select name="source" className="rwb-select" defaultValue="auto">
                        {(cap.sources?.length ? cap.sources : [{ value: 'auto', label: '自动选择' }]).map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    {section === 'funds' ? (
                      <>
                        <label className="workbench-field">
                          <span>代码</span>
                          <input name="code" className="rwb-input" pattern="[0-9]{6}" defaultValue="000001" required />
                        </label>
                        <label className="workbench-field">
                          <span>数据集</span>
                          <select name="dataset" className="rwb-select" defaultValue="nav">
                            <option value="nav">历史净值</option>
                            <option value="profile">基本资料</option>
                            <option value="distributions">分红</option>
                            <option value="holdings">披露持仓</option>
                          </select>
                        </label>
                      </>
                    ) : (
                      <label className="workbench-field">
                        <span>代码</span>
                        <input
                          name={cap.id === 'market_bars' ? 'asset' : 'index'}
                          className="rwb-input"
                          defaultValue={symbol || '000300.SH'}
                          placeholder="000300.SH"
                          required
                        />
                      </label>
                    )}
                    {cap.id === 'market_bars' || section === 'funds' ? (
                      <>
                        {cap.id === 'market_bars' ? (
                          <>
                            <input type="hidden" name="asset_type" value="index" />
                            <input type="hidden" name="frequency" value="daily" />
                            <input type="hidden" name="adjustment" value="none" />
                          </>
                        ) : null}
                        <label className="workbench-field">
                          <span>起日</span>
                          <input name="start_date" type="date" className="rwb-input" />
                        </label>
                        <label className="workbench-field">
                          <span>止日</span>
                          <input name="end_date" type="date" className="rwb-input" />
                        </label>
                      </>
                    ) : (
                      <input type="hidden" name="dataset" value="quotes" />
                    )}
                  </div>
                  <div className="workbench-form-actions">
                    <Button type="submit" variant="primary" size="sm" disabled={cap.callable === false}>
                      {cap.callable === false ? '暂无可用源' : '查询快照'}
                    </Button>
                  </div>
                </form>
              ))}
            </div>
          ) : (
            <form
              className="workbench-query-form"
              data-workbench-query=""
              data-capability={section === 'funds' ? 'fund_data' : 'index_data'}
            >
              <input
                type="hidden"
                name={section === 'funds' ? 'code' : 'index'}
                value={wbQuery || (section === 'funds' ? '000001' : '000300.SH')}
              />
              <Button type="submit" variant="primary" size="sm">
                查询快照
              </Button>
            </form>
          )}
        </GlassSurface>

        {workbenchResult ? (
          <GlassCard title="最近查询" actions={workbenchResult.status ? <Badge>{workbenchResult.status}</Badge> : undefined}>
            <div className="asset-block-metrics">
              {workbenchResult.provider ? (
                <div className="asset-block-metric">
                  <span className="rwb-muted">来源</span>
                  <strong>{workbenchResult.provider}</strong>
                </div>
              ) : null}
              {workbenchResult.resultStatus ? (
                <div className="asset-block-metric">
                  <span className="rwb-muted">结果</span>
                  <strong>{workbenchResult.resultStatus}</strong>
                </div>
              ) : null}
              {workbenchResult.rowCount != null ? (
                <div className="asset-block-metric">
                  <span className="rwb-muted">行数</span>
                  <strong>{String(workbenchResult.rowCount)}</strong>
                </div>
              ) : null}
              {workbenchResult.asOf ? (
                <div className="asset-block-metric">
                  <span className="rwb-muted">截止时间</span>
                  <strong>{workbenchResult.asOf}</strong>
                </div>
              ) : null}
            </div>
          </GlassCard>
        ) : null}

        {workbenchSummaryCards.length > 0 ? (
          <div className="market-metrics-grid">
            {workbenchSummaryCards.map((card) => (
              <GlassSurface key={card.label} className="rwb-card market-metric-card">
                <span className="rwb-muted">{card.label}</span>
                <strong>{card.value}</strong>
                {card.change ? <span className="rwb-muted">{card.change}</span> : null}
              </GlassSurface>
            ))}
          </div>
        ) : null}

        {error ? (
          <StateView variant="error" title="资产列表加载失败">
            <p>{error}</p>
          </StateView>
        ) : loading ? (
          <StateView variant="loading" layout="table" title="正在加载资产研究工作台">
            <p>正在同步行情与研究清单。</p>
          </StateView>
        ) : workbenchColumns.length > 0 && workbenchRows.length > 0 ? (
          <GlassCard title={title}>
            <AssetTable
              columns={workbenchColumns}
              rows={workbenchRows}
              ariaLabel={title || '资产研究工作台表格'}
            />
          </GlassCard>
        ) : (
          <StateView
            variant="empty"
            title="暂无匹配资产"
            action={
              wbQuery.trim() ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  data-workbench-search-clear=""
                  onClick={() => {
                    setWbQuery('');
                    onWorkbenchSearch?.('');
                    wbSearchInputRef.current?.focus?.({ preventScroll: true });
                  }}
                >
                  清空筛选
                </Button>
              ) : undefined
            }
          >
            <p>请调整搜索关键字或使用右下角 Harness Agent 发起检索。</p>
          </StateView>
        )}
      </section>
    );
  }

  function getLandingWatchlist() {
    const liveWatchlist = watchlistItems as WatchlistLiveItem[];
    const liveBySymbol = new Map<string, WatchlistLiveItem>();
    for (const item of liveWatchlist) {
      if (!liveBySymbol.has(item.symbol)) liveBySymbol.set(item.symbol, item);
    }
    const groupCounts = new Map<string, number>();
    for (const item of liveWatchlist) {
      const key = item.listId || item.listName || '';
      if (key) groupCounts.set(key, (groupCounts.get(key) || 0) + 1);
    }
    const isRecentTab = selectedListFilter === '__recent__';
    const activeWatchlist = isRecentTab
      ? null
      : watchlists.find((w) => w.id === selectedListFilter) || watchlists[0] || null;
    const recentLiveItems: WatchlistLiveItem[] = recentAssets.map((r) => {
      const matched = liveBySymbol.get(r.symbol) || watchlistQuotesBySymbol[r.symbol];
      // A quote without a short name uses its symbol as a placeholder.
      const quoteName = matched?.name?.trim();
      const name = quoteName && quoteName !== r.symbol ? quoteName : r.name;
      return { ...matched, symbol: r.symbol, name, listName: '最近浏览' };
    });
    const filteredBase = isRecentTab
      ? recentLiveItems
      : activeWatchlist
        ? liveWatchlist.filter((item) =>
            item.listId ? item.listId === activeWatchlist.id : item.listName === activeWatchlist.name,
          )
        : [];
    const dedupedWatchlist: WatchlistLiveItem[] = [];
    const editKeys = new Map<string, string[]>();
    for (const item of filteredBase) {
      const key = item.storedSymbol || item.symbol;
      const saved = editKeys.get(item.symbol);
      if (saved) {
        if (!saved.includes(key)) saved.push(key);
        continue;
      }
      editKeys.set(item.symbol, [key]);
      dedupedWatchlist.push(item);
    }
    const memberTerm = memberQuery.normalize('NFKC').trim().toUpperCase();
    const matchingMembers = filterWatchlistMembers(dedupedWatchlist, memberTerm);
    const sortKey = sortBy.key;
    const sortedWatchlist =
      sortKey === 'index'
        ? sortBy.dir === 'desc'
          ? [...matchingMembers].reverse()
          : matchingMembers
        : [...matchingMembers].sort((a, b) => {
            if (sortKey === 'symbol') {
              const av = a.symbol || '';
              const bv = b.symbol || '';
              return sortBy.dir === 'desc' ? bv.localeCompare(av) : av.localeCompare(bv);
            }
            if (sortKey === 'name') {
              const av = a.name || '';
              const bv = b.name || '';
              return sortBy.dir === 'desc' ? bv.localeCompare(av, 'zh-CN') : av.localeCompare(bv, 'zh-CN');
            }
            const av = a[sortKey];
            const bv = b[sortKey];
            if (av == null && bv == null) return 0;
            if (av == null) return 1;
            if (bv == null) return -1;
            return sortBy.dir === 'desc' ? bv - av : av - bv;
          });
    const activePreviewItem =
      sortedWatchlist.find((item) => item.symbol === selectedWlSymbol) || sortedWatchlist[0] || null;
    return {
      liveWatchlist, groupCounts, isRecentTab, activeWatchlist, dedupedWatchlist, editKeys,
      memberTerm, matchingMembers, sortedWatchlist, activePreviewItem,
    };
  }

  if (landing) {
    const {
      liveWatchlist, groupCounts, isRecentTab, activeWatchlist, dedupedWatchlist, editKeys,
      memberTerm, matchingMembers, sortedWatchlist, activePreviewItem,
    } = landing;
    const activePreviewBars =
      activePreviewItem && watchlistPreview?.symbol === activePreviewItem.symbol
        ? watchlistPreview.bars || []
        : [];
    const targetWatchlistId = activeWatchlist?.id || watchlists[0]?.id || '';
    const activeGroupTitle = isRecentTab ? '最近浏览' : activeWatchlist?.name || '我的自选';

    type WatchlistSortKey = typeof sortBy.key;
    const toggleSort = (key: WatchlistSortKey) => {
      setSortBy((prev) => {
        if (key === 'index') {
          if (prev.key !== 'index') return { key: 'index', dir: 'asc' };
          return { key: 'index', dir: prev.dir === 'asc' ? 'desc' : 'asc' };
        }
        if (prev.key !== key) return { key, dir: 'desc' };
        if (prev.dir === 'desc') return { key, dir: 'asc' };
        return { key: 'index', dir: 'asc' };
      });
    };
    const sortArrow = (key: WatchlistSortKey) => {
      if (sortBy.key !== key) return '';
      if (key === 'index' && sortBy.dir === 'asc') return '';
      return sortBy.dir === 'desc' ? ' ↓' : ' ↑';
    };

    const commitAddCandidate = async (candidate: AssetSearchCandidate) => {
      if (addBusy || !candidate?.asset) return;
      if (!onAddWatchlistSymbol) return;
      setAddBusy(true);
      setAddError('');
      try {
        const res = await onAddWatchlistSymbol({
          watchlistId: targetWatchlistId,
          asset: candidate.asset,
          asset_type: candidate.asset_type,
          name: candidate.name || candidate.asset,
        });
        if (res && res.ok === false) {
          setAddError(res.error || '加入自选失败');
          return;
        }
        setAddQuery('');
        setAddSuggestions([]);
        setAddOpen(false);
        setAddActiveIdx(0);
        setSelectedWlSymbol(candidate.asset);
      } catch (err) {
        setAddError(err instanceof Error ? err.message : '加入自选失败');
      } finally {
        setAddBusy(false);
      }
    };

    const handleInlineAddSubmit = async () => {
      if (addBusy) return;
      if (addOpen && addSuggestions[addActiveIdx]) {
        await commitAddCandidate(addSuggestions[addActiveIdx]);
        return;
      }
      if (addQuery.trim()) {
        setAddOpen(true);
        if (!addSuggestions.length) setAddError('请从匹配结果中选择证券。');
      }
    };

    const handleRemoveRow = async (item: WatchlistLiveItem) => {
      if (!onRemoveWatchlistItem) return;
      const lid = item.listId || targetWatchlistId;
      if (lid) await onRemoveWatchlistItem(lid, item.storedSymbol || item.symbol);
    };

    const ASSET_CLASS_SUBNAV_TABS = [
      { id: 'stocks', label: '股票', href: '#/assets?tab=stocks' },
      { id: 'funds', label: '基金', href: '#/assets?tab=funds' },
      { id: 'bonds', label: '债券', href: '#/assets?tab=bonds' },
      { id: 'commodities', label: '商品', href: '#/assets?tab=commodities' },
      { id: 'derivatives', label: '衍生品', href: '#/assets?tab=derivatives' },
    ] as const;

    if (landingMode === 'search') {
      const quickJumpGroups = [
        {
          label: '宽基指数',
          items: [
            { symbol: '000300.SH', name: '沪深300', tag: '指数' },
            { symbol: '399006.SZ', name: '创业板指', tag: '指数' },
            { symbol: '000688.SH', name: '科创50', tag: '指数' },
            { symbol: '000905.SH', name: '中证500', tag: '指数' },
          ],
        },
        {
          label: '核心个股',
          items: [
            { symbol: '600519.SH', name: '贵州茅台', tag: '白酒' },
            { symbol: '000858.SZ', name: '五粮液', tag: '白酒' },
            { symbol: '300750.SZ', name: '宁德时代', tag: '新能源' },
            { symbol: '600036.SH', name: '招商银行', tag: '银行' },
          ],
        },
        {
          label: '热门 ETF',
          items: [
            { symbol: '510300.SH', name: '沪深300ETF', tag: 'ETF' },
            { symbol: '518880.SH', name: '黄金ETF', tag: '商品' },
            { symbol: '588000.SH', name: '科创50ETF', tag: 'ETF' },
            { symbol: '511090.SH', name: '30年国债ETF', tag: '债券' },
          ],
        },
      ];
      return (
        <section
          className="asset-landing-page is-search-mode"
          data-rwb-react-asset="true"
          data-asset-landing="true"
          data-asset-subpage="search"
        >
          <div className="rwb-sticky-page-head asset-landing-sticky-head">
            <div className="asset-subnav-bar">
              <nav className="asset-subnav-links" aria-label="资产子页面">
                <a href="#/assets" className="asset-subnav-tab">自选</a>
                {ASSET_CLASS_SUBNAV_TABS.map((tab) => (
                  <a
                    key={tab.id}
                    href={tab.href}
                    className="asset-subnav-tab"
                    data-wlb-nav-tab={tab.id}
                  >
                    {tab.label}
                  </a>
                ))}
              </nav>
            </div>
          </div>

          <div className="asset-landing-top is-search-mode">
            <header className="asset-landing-hero">
              <h1>全市场资产看盘</h1>
              <p className="asset-landing-subtitle">
                个股 · 指数 · ETF · 基金 · 债券 · 商品，一页直达 K 线看盘与 F9 深研
              </p>
              <AssetSearchBox
                className="asset-landing-search"
                accountNamespace={accountNamespace}
                currentAsset={symbol}
                multiAsset
                placeholder="输入代码 / 简称 / 简拼，如 600519、09988.HK、BABA.US"
                searchAssets={assetSearch?.searchAssets}
                searchLocalCatalog={assetSearch?.searchLocalCatalog}
                onSelect={(item) => {
                  if (assetSearch?.onSelect) {
                    void assetSearch.onSelect(item);
                  } else {
                    navigateToStock(item.asset, item.asset_type);
                  }
                }}
              />
              <div className="asset-search-kbd-hint" aria-hidden="true">
                <span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
                <span><kbd>Enter</kbd> 直达看盘</span>
                <span><kbd>F5</kbd> / <kbd>F9</kbd> 视图切换</span>
              </div>
            </header>

            <section className="asset-landing-recent-bar" aria-label="最近浏览">
              <div className="asset-landing-sec-head">
                <span className="asset-landing-sec-title">最近浏览</span>
                {recentAssets.length > 0 ? (
                  <button
                    type="button"
                    className="asset-landing-action-btn"
                    data-asset-recent-clear=""
                    onClick={() => {
                      setRecentAssets([]);
                      writeRecentAssets(accountNamespace, []);
                    }}
                  >
                    清空
                  </button>
                ) : null}
              </div>
              {recentAssets.length > 0 ? (
                <div className="asset-recent-chips">
                  {recentAssets.slice(0, 12).map((item) => (
                    <button
                      key={item.symbol}
                      type="button"
                      className="asset-recent-chip"
                      data-asset-recent-item={item.symbol}
                      onClick={() => navigateToStock(item.symbol)}
                    >
                      <span className="asset-recent-name">{item.name}</span>
                      <span className="asset-recent-code">{item.symbol}</span>
                    </button>
                  ))}
                </div>
              ) : (
                <p className="asset-recent-empty">暂无浏览记录，可从下方热门标的快速切入。</p>
              )}
            </section>

            <section className="asset-landing-quick-section" aria-label="热门标的直达">
              <div className="asset-landing-sec-head">
                <span className="asset-landing-sec-title">热门标的直达</span>
                <a href="#/assets" className="asset-landing-action-btn">进入自选 →</a>
              </div>
              <div className="asset-quick-groups">
                {quickJumpGroups.map((group) => (
                  <div key={group.label} className="asset-quick-group">
                    <span className="asset-quick-group-label">{group.label}</span>
                    <div className="asset-quick-grid">
                      {group.items.map((item) => (
                        <button
                          key={item.symbol}
                          type="button"
                          className="asset-quick-card"
                          data-asset-quick-jump={item.symbol}
                          onClick={() => navigateToStock(item.symbol)}
                        >
                          <span className="asset-quick-card-top">
                            <strong className="asset-quick-name">{item.name}</strong>
                            <span className="asset-quick-tag">{item.tag}</span>
                          </span>
                          <span className="asset-quick-code">{item.symbol}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </section>
      );
    }

    return (
      <section
        className="asset-landing-page is-watchlist-mode"
        data-rwb-react-asset="true"
        data-asset-landing="true"
        data-asset-subpage="watchlist"
      >
        <div className="asset-subnav-bar">
          <nav className="asset-subnav-links" aria-label="资产子页面">
            <a href="#/assets" className="asset-subnav-tab is-active">自选</a>
            {ASSET_CLASS_SUBNAV_TABS.map((tab) => (
              <a
                key={tab.id}
                href={tab.href}
                className="asset-subnav-tab"
                data-wlb-nav-tab={tab.id}
              >
                {tab.label}
              </a>
            ))}
          </nav>
          <AssetSearchBox
            className="asset-subnav-search"
            accountNamespace={accountNamespace}
            currentAsset={symbol}
            multiAsset
            placeholder="搜索代码 / 简称 / 简拼"
            searchAssets={assetSearch?.searchAssets}
            searchLocalCatalog={assetSearch?.searchLocalCatalog}
            onSelect={(item) => {
              if (assetSearch?.onSelect) {
                void assetSearch.onSelect(item);
              } else {
                navigateToStock(item.asset, item.asset_type);
              }
            }}
          />
        </div>

        <section className="asset-wl-terminal" aria-label="自选股行情终端">
          <aside className="asset-wl-sidebar" aria-label="自选分组">
            <div className="asset-wl-side-head">
              <span>自定义板块</span>
              <div className="asset-wl-side-actions">
                <button
                  type="button"
                  className="asset-wl-side-add is-muted"
                  title="打开板块管理"
                  onClick={() => setManagerOpen(true)}
                >
                  管理
                </button>
                <button
                  type="button"
                  className={`asset-wl-side-add${creatingGroup ? ' is-open' : ''}`}
                  title={creatingGroup ? '取消新建' : '新建自选板块'}
                  onClick={() => {
                    setCreatingGroup((v) => !v);
                    setNewGroupName('');
                  }}
                >
                  {creatingGroup ? '取消' : '+ 新建'}
                </button>
              </div>
            </div>
            {creatingGroup ? (
              <form
                className="asset-wl-create-capsule"
                data-asset-watchlist-create={onCreateWatchlist ? undefined : ''}
                onSubmit={(e) => {
                  if (onCreateWatchlist) {
                    e.preventDefault();
                    const clean = newGroupName.trim();
                    if (!clean) return;
                    setCreatingGroup(false);
                    setNewGroupName('');
                    void onCreateWatchlist(clean).then((res) => {
                      if (res && res.ok !== false && res.id) setSelectedListFilter(res.id);
                    });
                    return;
                  }
                  globalThis.setTimeout(() => {
                    setCreatingGroup(false);
                    setNewGroupName('');
                  }, 0);
                }}
              >
                <input
                  name="name"
                  type="text"
                  className="asset-wl-create-input"
                  value={newGroupName}
                  onChange={(e) => setNewGroupName(e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') {
                      setCreatingGroup(false);
                      setNewGroupName('');
                    }
                  }}
                  required
                  maxLength={80}
                  placeholder="板块名称，回车创建"
                  aria-label="新建自选分组名称"
                  autoFocus
                />
              </form>
            ) : null}
            <nav className="asset-wl-group-list">
              {watchlists.map((wl) => {
                const isActive = !isRecentTab && activeWatchlist?.id === wl.id;
                const count = groupCounts.get(wl.id) ?? groupCounts.get(wl.name) ?? 0;
                const isRenaming = renamingGroupId === wl.id;
                const canDragGroup = Boolean(onReorderWatchlists) && watchlists.length > 1 && !isRenaming;
                const groupDropCls =
                  dragOverGroup?.id === wl.id && dragGroupId && dragGroupId !== wl.id
                    ? ` is-drop-${dragOverGroup.pos}`
                    : '';
                const commitSidebarRename = () => {
                  const clean = renameGroupDraft.trim();
                  setRenamingGroupId('');
                  setRenameGroupDraft('');
                  if (clean && clean !== wl.name) void onRenameWatchlist?.(wl.id, clean);
                };
                return (
                  <div
                    key={wl.id}
                    className={`asset-wl-group-item${isActive ? ' is-active' : ''}${dragGroupId === wl.id ? ' is-dragging' : ''}${groupDropCls}`}
                    draggable={canDragGroup}
                    onDragStart={(e) => {
                      if (!canDragGroup) return;
                      setDragGroupId(wl.id);
                      e.dataTransfer.effectAllowed = 'move';
                      e.dataTransfer.setData('text/plain', wl.id);
                    }}
                    onDragOver={(e) => {
                      if (!canDragGroup || !dragGroupId || dragGroupId === wl.id) return;
                      e.preventDefault();
                      e.dataTransfer.dropEffect = 'move';
                      const rect = e.currentTarget.getBoundingClientRect();
                      const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                      setDragOverGroup((prev) => (prev?.id === wl.id && prev.pos === pos ? prev : { id: wl.id, pos }));
                    }}
                    onDragLeave={(e) => {
                      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                        setDragOverGroup((prev) => (prev?.id === wl.id ? null : prev));
                      }
                    }}
                    onDrop={(e) => {
                      if (!canDragGroup || !dragGroupId) return;
                      e.preventDefault();
                      const pos = dragOverGroup?.id === wl.id ? dragOverGroup.pos : 'before';
                      const nextIds = reorderListByTarget(
                        watchlists.map((w) => w.id),
                        dragGroupId,
                        wl.id,
                        pos,
                      );
                      setDragGroupId('');
                      setDragOverGroup(null);
                      if (nextIds) void onReorderWatchlists?.(nextIds);
                    }}
                    onDragEnd={() => {
                      setDragGroupId('');
                      setDragOverGroup(null);
                    }}
                  >
                    {isRenaming ? (
                      <div className="asset-wl-group-btn">
                        <input
                          type="text"
                          className="asset-wl-rename-input"
                          value={renameGroupDraft}
                          maxLength={80}
                          autoFocus
                          onFocus={(e) => e.currentTarget.select()}
                          onChange={(e) => setRenameGroupDraft(e.currentTarget.value)}
                          onBlur={commitSidebarRename}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault();
                              commitSidebarRename();
                            } else if (e.key === 'Escape') {
                              setRenamingGroupId('');
                              setRenameGroupDraft('');
                            }
                          }}
                        />
                      </div>
                    ) : (
                      <div
                        role="button"
                        tabIndex={0}
                        className={`asset-wl-group-btn${isActive ? ' is-active' : ''}`}
                        title={onRenameWatchlist ? '单击切换，双击改名，拖动调整顺序' : '单击切换，拖动调整顺序'}
                        onClick={() => {
                          setSelectedListFilter(wl.id);
                          setAddError('');
                        }}
                        onDoubleClick={() => {
                          if (!onRenameWatchlist) return;
                          setRenamingGroupId(wl.id);
                          setRenameGroupDraft(wl.name);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            setSelectedListFilter(wl.id);
                            setAddError('');
                          }
                        }}
                      >
                        <span className="asset-wl-group-label">{wl.name}</span>
                        <span className="asset-wl-group-count">{count}</span>
                      </div>
                    )}
                    {onDeleteWatchlist && !isRenaming ? (
                      <button
                        type="button"
                        className="asset-wl-group-del"
                        data-watchlist-delete={wl.id}
                        draggable={false}
                        title={`删除板块「${wl.name}」`}
                        aria-label={`删除板块 ${wl.name}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDeleteGroup({ id: wl.id, name: wl.name, count });
                        }}
                      >
                        ×
                      </button>
                    ) : null}
                  </div>
                );
              })}
              <button
                type="button"
                className={`asset-wl-group-btn asset-wl-group-recent${isRecentTab ? ' is-active' : ''}`}
                onClick={() => {
                  setSelectedListFilter('__recent__');
                  setAddError('');
                }}
              >
                <span>最近浏览</span>
                <span className="asset-wl-group-count">{recentAssets.length}</span>
              </button>
              <button
                type="button"
                className="asset-wl-group-btn asset-wl-group-recent"
                data-team-watchlists-open=""
                title="查看团队共享只读标的池"
                onClick={() => setTeamPoolsOpen(true)}
              >
                <span>团队共享池</span>
                <span className="asset-wl-group-count">{teamPools.length || '只读'}</span>
              </button>
            </nav>
          </aside>

          <div className="asset-wl-main">
            <div className="asset-wl-toolbar">
              <div className="asset-wl-toolbar-title">
                <strong>{activeGroupTitle}</strong>
                <span className="asset-count-pill" aria-live="polite">
                  {memberTerm ? `${matchingMembers.length}/${dedupedWatchlist.length}` : dedupedWatchlist.length}
                </span>
                {watchlistLoading ? (
                  <span className="asset-wl-syncing" role="status" aria-live="polite">
                    <i className="asset-wl-sync-dot" aria-hidden="true" />
                    同步中
                  </span>
                ) : null}
              </div>
              <input
                type="text"
                role="searchbox"
                className="rwb-input asset-wl-member-query"
                data-watchlist-member-query=""
                aria-label="筛选当前列表成员"
                placeholder="筛选代码或名称"
                autoComplete="off"
                value={memberQuery}
                onChange={(event) => setMemberQuery(event.currentTarget.value)}
                onKeyDown={(event) => {
                  if (event.key !== 'Escape') return;
                  if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) {
                    event.stopPropagation();
                    return;
                  }
                  if (!memberQuery) return;
                  event.stopPropagation();
                  setMemberQuery('');
                }}
              />
            </div>

            <div className="asset-wl-table-wrap market-table-scroll" tabIndex={0} role="region" aria-label="自选股行情表">
              <table className="asset-wl-table">
                <thead>
                  <tr>
                    <th scope="col" className="col-idx">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('index')} title="恢复原始排序或倒序">
                        序号{sortArrow('index')}
                      </button>
                    </th>
                    <th scope="col" className="col-code">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('symbol')}>
                        代码{sortArrow('symbol')}
                      </button>
                    </th>
                    <th scope="col" className="col-name">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('name')}>
                        名称{sortArrow('name')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('priceNum')}>
                        现价{sortArrow('priceNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('changeNum')}>
                        涨跌{sortArrow('changeNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('changePctNum')}>
                        涨跌幅{sortArrow('changePctNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('amplitudeNum')}>
                        振幅{sortArrow('amplitudeNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('openNum')}>
                        今开{sortArrow('openNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('highNum')}>
                        最高{sortArrow('highNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('lowNum')}>
                        最低{sortArrow('lowNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('volumeNum')}>
                        成交量{sortArrow('volumeNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('amountNum')}>
                        成交额{sortArrow('amountNum')}
                      </button>
                    </th>
                    {!isRecentTab && onRemoveWatchlistItem ? (
                      <th scope="col" className="col-act" aria-label="操作" />
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {sortedWatchlist.length > 0 ? (
                    sortedWatchlist.map((item, idx) => {
                      const isSelected = activePreviewItem?.symbol === item.symbol;
                      const toneCls = item.tone && item.tone !== 'flat' ? ` tone-${item.tone}` : '';
                      const needsChoice = (editKeys.get(item.symbol)?.length || 0) > 1;
                      const removeLabel = needsChoice
                        ? `在板块管理中选择要移除的 ${item.name} 记录`
                        : `移出自选 ${item.name}${item.storedSymbol ? ` ${item.storedSymbol}` : ''}`;
                      const canDragRow = !memberTerm && !isRecentTab && Boolean(onReorderWatchlistItems) && sortedWatchlist.length > 1;
                      const rowDropCls =
                        dragOverRow?.symbol === item.symbol && dragRowSymbol && dragRowSymbol !== item.symbol
                          ? ` is-drop-${dragOverRow.pos}`
                          : '';
                      return (
                        <tr
                          key={`${item.listName || 'default'}:${item.symbol}`}
                          className={`asset-wl-row${isSelected ? ' is-selected' : ''}${dragRowSymbol === item.symbol ? ' is-dragging' : ''}${rowDropCls}`}
                          data-watchlist-symbol={item.symbol}
                          data-navigation-unavailable={item.navigationUnavailable}
                          draggable={canDragRow}
                          title={item.navigationUnavailable || (canDragRow ? '单击预览走势，双击进入详情，拖动可调整顺序' : '单击预览走势，双击进入个股详情')}
                          tabIndex={0}
                          onDragStart={(e) => {
                            if (!canDragRow) return;
                            setDragRowSymbol(item.symbol);
                            e.dataTransfer.effectAllowed = 'move';
                            e.dataTransfer.setData('text/plain', item.symbol);
                          }}
                          onDragOver={(e) => {
                            if (!canDragRow || !dragRowSymbol || dragRowSymbol === item.symbol) return;
                            e.preventDefault();
                            e.dataTransfer.dropEffect = 'move';
                            const rect = e.currentTarget.getBoundingClientRect();
                            const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                            setDragOverRow((prev) => (prev?.symbol === item.symbol && prev.pos === pos ? prev : { symbol: item.symbol, pos }));
                          }}
                          onDragLeave={(e) => {
                            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                              setDragOverRow((prev) => (prev?.symbol === item.symbol ? null : prev));
                            }
                          }}
                          onDrop={(e) => {
                            if (!canDragRow || !dragRowSymbol || !targetWatchlistId) return;
                            e.preventDefault();
                            const pos = dragOverRow?.symbol === item.symbol ? dragOverRow.pos : 'before';
                            const nextOrder = reorderListByTarget(
                              sortedWatchlist.map((row) => row.symbol),
                              dragRowSymbol,
                              item.symbol,
                              pos,
                            );
                            setDragRowSymbol('');
                            setDragOverRow(null);
                            if (nextOrder) {
                              if (sortBy.key !== 'index') setSortBy({ key: 'index', dir: 'asc' });
                              void onReorderWatchlistItems?.(targetWatchlistId, nextOrder.flatMap(code => editKeys.get(code) || [code]));
                            }
                          }}
                          onDragEnd={() => {
                            setDragRowSymbol('');
                            setDragOverRow(null);
                          }}
                          onClick={() => {
                            setSelectedWlSymbol(item.symbol);
                            if (!item.navigationUnavailable) onPreviewSymbol?.(item.symbol);
                          }}
                          onDoubleClick={item.navigationUnavailable ? undefined : () => navigateToStock(item.symbol)}
                          onKeyDown={(e) => {
                            if (!item.navigationUnavailable && e.key === 'Enter') {
                              e.preventDefault();
                              navigateToStock(item.symbol);
                            }
                          }}
                        >
                          <td className="col-idx">{idx + 1}</td>
                          <td className="col-code">
                            <span className="asset-wl-code-text">{item.symbol}</span>
                          </td>
                          <td className="col-name">
                            <span className="asset-wl-name-text">{item.name}</span>
                          </td>
                          <td className={`col-num${toneCls}`} title={item.navigationUnavailable || item.quoteInfo}>{item.navigationUnavailable ? '缺市场代码' : item.price || '—'}</td>
                          <td className={`col-num${toneCls}`}>{item.change || '—'}</td>
                          <td className={`col-num${toneCls}`}>{item.changePct || '—'}</td>
                          <td className="col-num">{item.amplitude || '—'}</td>
                          <td className="col-num">{item.open || '—'}</td>
                          <td className="col-num">{item.high || '—'}</td>
                          <td className="col-num">{item.low || '—'}</td>
                          <td className="col-num">{item.volume || '—'}</td>
                          <td className="col-num">{item.amount || '—'}</td>
                          {!isRecentTab && onRemoveWatchlistItem ? (
                            <td className="col-act">
                              <button
                                type="button"
                                className="asset-wl-del-btn"
                                data-watchlist-remove={item.symbol}
                                title={removeLabel}
                                aria-label={removeLabel}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  if (needsChoice) setManagerOpen(true);
                                  else void handleRemoveRow(item);
                                }}
                              >
                                ×
                              </button>
                            </td>
                          ) : null}
                        </tr>
                      );
                    })
                  ) : (
                    <tr className="asset-wl-empty-row">
                      <td colSpan={!isRecentTab && onRemoveWatchlistItem ? 13 : 12} className="asset-wl-empty-cell">
                        {memberTerm
                          ? '当前列表未匹配到标的，请修改或清空筛选'
                          : isRecentTab
                            ? '暂无浏览记录'
                            : '当前板块暂无自选，下方输入代码或简拼回车加入'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
              {!isRecentTab ? (
                <div className="asset-wl-add-wrap">
                  <form
                    className="asset-wl-inline-add"
                    data-watchlist-item=""
                    data-react-managed={onAddWatchlistSymbol ? 'true' : undefined}
                    onSubmit={(e) => {
                      if (!onAddWatchlistSymbol) return;
                      e.preventDefault();
                      e.stopPropagation();
                      void handleInlineAddSubmit();
                    }}
                  >
                    <input type="hidden" name="watchlist_id" value={targetWatchlistId} />
                    <span className="asset-wl-plus" aria-hidden="true">+</span>
                    <input
                      ref={addInputRef}
                      name="asset"
                      type="text"
                      className="asset-wl-add-input"
                      value={addQuery}
                      onChange={(e) => {
                        addReqIdRef.current += 1;
                        setAddSuggestions([]);
                        setAddOpen(false);
                        setAddQuery(e.currentTarget.value);
                        if (addError) setAddError('');
                      }}
                      onFocus={() => {
                        if (addSuggestions.length > 0) setAddOpen(true);
                      }}
                      onBlur={() => {
                        globalThis.setTimeout(() => setAddOpen(false), 120);
                      }}
                      onKeyDown={(e) => {
                        if (e.nativeEvent?.isComposing) return;
                        if (e.key === 'ArrowDown') {
                          if (!addSuggestions.length) return;
                          e.preventDefault();
                          setAddOpen(true);
                          setAddActiveIdx((prev) => (prev + 1) % addSuggestions.length);
                        } else if (e.key === 'ArrowUp') {
                          if (!addSuggestions.length) return;
                          e.preventDefault();
                          setAddOpen(true);
                          setAddActiveIdx((prev) => (prev - 1 + addSuggestions.length) % addSuggestions.length);
                        } else if (e.key === 'Escape') {
                          setAddOpen(false);
                        } else if (e.key === 'Enter' && onAddWatchlistSymbol) {
                          e.preventDefault();
                          e.stopPropagation();
                          void handleInlineAddSubmit();
                        }
                      }}
                      autoComplete="off"
                      required
                      disabled={addBusy}
                      placeholder="添加自选：代码 / 简称 / 简拼，回车加入"
                      aria-label="添加自选股"
                      aria-expanded={addOpen}
                      aria-autocomplete="list"
                    />
                    {addError ? (
                      <span className="asset-wl-add-err" role="alert">
                        {addError}
                      </span>
                    ) : null}
                  </form>
                  {addOpen ? (
                    <div className="asset-wl-suggest-popup" role="listbox" aria-label="自选股候选列表">
                      {addSuggestions.length > 0 ? (
                        addSuggestions.map((cand, idx) => (
                          <button
                            key={cand.asset}
                            type="button"
                            role="option"
                            aria-selected={idx === addActiveIdx}
                            className={`asset-wl-suggest-item${idx === addActiveIdx ? ' is-active' : ''}`}
                            data-watchlist-suggest={cand.asset}
                            onMouseEnter={() => setAddActiveIdx(idx)}
                            onMouseDown={(e) => {
                              e.preventDefault();
                              void commitAddCandidate(cand);
                            }}
                          >
                            <span className="asset-wl-suggest-name">{cand.name || cand.asset}</span>
                            <span className="asset-wl-suggest-code">{cand.asset}</span>
                            <span className="asset-wl-suggest-ex">{candidateMarketLabel(cand) || cand.exchange}</span>
                          </button>
                        ))
                      ) : (
                        <div className="asset-wl-suggest-empty">未找到匹配标的</div>
                      )}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>

          <aside className="asset-wl-preview" aria-label="选中标的走势预览">
            {activePreviewItem ? (
              <>
                <div className="asset-wl-preview-head">
                  <div>
                    <strong>{activePreviewItem.name}</strong>
                    <span className="asset-recent-code">{activePreviewItem.symbol}</span>
                    {/\.(HK|US)$/.test(activePreviewItem.symbol) ? (
                      <span className="asset-recent-code">
                        {activePreviewItem.symbol.endsWith('.HK') ? '港股' : '美股'} · 日线 {activePreviewBars.at(-1)?.date || '暂无日期'}
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    className="asset-rail-link"
                    aria-label={`进入 ${activePreviewItem.name} 详情`}
                    disabled={Boolean(activePreviewItem.navigationUnavailable)}
                    title={activePreviewItem.navigationUnavailable}
                    onClick={() => navigateToStock(activePreviewItem.symbol)}
                  >
                    详情 ↗
                  </button>
                </div>
                <div className="asset-wl-preview-price">
                  <strong className={`asset-rail-price${activePreviewItem.tone && activePreviewItem.tone !== 'flat' ? ` tone-${activePreviewItem.tone}` : ''}`}>
                    {activePreviewItem.price || '—'}
                  </strong>
                  <span className={`asset-rail-delta${activePreviewItem.tone && activePreviewItem.tone !== 'flat' ? ` tone-${activePreviewItem.tone}` : ''}`}>
                    {activePreviewItem.change || ''} {activePreviewItem.changePct || ''}
                  </span>
                </div>
                <WatchlistDayRange
                  low={activePreviewItem.low}
                  high={activePreviewItem.high}
                  open={activePreviewItem.open}
                  price={activePreviewItem.price}
                  tone={activePreviewItem.tone}
                />
                <WatchlistMiniChart bars={activePreviewBars} tone={activePreviewItem.tone} />
                <div className="asset-rail-kv asset-wl-preview-kv">
                  <div className="asset-rail-kv-row"><span className="asset-rail-k">今开</span><strong className="asset-rail-v">{activePreviewItem.open || '—'}</strong></div>
                  <div className="asset-rail-kv-row"><span className="asset-rail-k">昨收</span><strong className="asset-rail-v">{activePreviewItem.yclose || '—'}</strong></div>
                  <div className="asset-rail-kv-row"><span className="asset-rail-k">最高</span><strong className="asset-rail-v">{activePreviewItem.high || '—'}</strong></div>
                  <div className="asset-rail-kv-row"><span className="asset-rail-k">最低</span><strong className="asset-rail-v">{activePreviewItem.low || '—'}</strong></div>
                  <div className="asset-rail-kv-row"><span className="asset-rail-k">成交量</span><strong className="asset-rail-v">{activePreviewItem.volume || '—'}</strong></div>
                  <div className="asset-rail-kv-row"><span className="asset-rail-k">成交额</span><strong className="asset-rail-v">{activePreviewItem.amount || '—'}</strong></div>
                  <div className="asset-rail-kv-row"><span className="asset-rail-k">振幅</span><strong className="asset-rail-v">{activePreviewItem.amplitude || '—'}</strong></div>
                </div>
              </>
            ) : (
              <div className="asset-wl-preview-empty">
                点击任意标的查看行情与走势，双击进入 K 线与深研页
              </div>
            )}
          </aside>
        </section>

        <WatchlistManagerModal
          open={managerOpen}
          onClose={() => setManagerOpen(false)}
          watchlists={watchlists}
          liveWatchlist={liveWatchlist}
          initialGroupId={activeWatchlist?.id || watchlists[0]?.id || ''}
          queryAssetCandidates={queryAssetCandidates}
          onCreateWatchlist={onCreateWatchlist}
          onRenameWatchlist={onRenameWatchlist}
          onDeleteWatchlist={onDeleteWatchlist}
          onReorderWatchlists={onReorderWatchlists}
          onAddWatchlistSymbol={onAddWatchlistSymbol}
          onRemoveWatchlistItem={onRemoveWatchlistItem}
          onReorderWatchlistItems={onReorderWatchlistItems}
        />

        <GlassModal
          open={teamPoolsOpen}
          onClose={() => setTeamPoolsOpen(false)}
          title="团队共享标的池（只读）"
          size="md"
        >
          <div className="rwb-settings-stack" data-team-watchlists-modal="true">
            {teamPoolsError ? <StatusBanner tone="danger">{teamPoolsError}</StatusBanner> : null}
            {(globalThis as { __RWB_USER_ROLE__?: string }).__RWB_USER_ROLE__ === 'admin' ? (
              <div className="rwb-acct-group-head">
                <span className="rwb-acct-meta">管理员发布的公共标的池对全部成员只读可见。</span>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => setTeamCreating((v) => !v)}
                >
                  {teamCreating ? '取消' : '+ 新建团队池'}
                </Button>
              </div>
            ) : null}
            {teamCreating ? (
              <form className="rwb-acct-card" onSubmit={(e) => void handleCreateTeamPool(e)}>
                <div className="rwb-acct-create">
                  <input
                    className="rwb-acct-input"
                    type="text"
                    required
                    maxLength={80}
                    placeholder="标的池名称（如：核心股票池）"
                    value={teamPoolName}
                    onChange={(e) => setTeamPoolName(e.target.value)}
                  />
                  <input
                    className="rwb-acct-input"
                    type="text"
                    required
                    placeholder="标的代码（空格或逗号分隔，如：600519.SH, 000858.SZ）"
                    value={teamPoolSymbols}
                    onChange={(e) => setTeamPoolSymbols(e.target.value)}
                  />
                  <div className="rwb-acct-row-right">
                    <Button type="submit" size="sm" variant="primary" pending={teamPoolBusy}>
                      发布团队池
                    </Button>
                  </div>
                </div>
              </form>
            ) : null}
            {teamPoolsLoading ? (
              <StateView variant="loading" title="正在加载团队标的池…" />
            ) : teamPools.length === 0 ? (
              <StateView variant="empty" title="暂无团队共享标的池" />
            ) : (
              <div className="rwb-acct-card">
                {teamPools.map((pool) => (
                  <div key={pool.id} className="rwb-acct-row">
                    <div className="rwb-acct-row-main">
                      <div className="rwb-acct-row-title">
                        <span>{pool.name}</span>
                        <Badge size="sm" tone="neutral">
                          {pool.symbols.length} 只
                        </Badge>
                      </div>
                      <div className="rwb-acct-meta rwb-acct-mono">
                        {pool.symbols.slice(0, 12).map((s) => s.symbol).join(' · ') || '空'}
                      </div>
                    </div>
                    <div className="rwb-acct-row-right">
                      {onAddWatchlistSymbol && pool.symbols.length > 0 ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          disabled={teamPoolBusy}
                          onClick={() => void handleCopyTeamPoolToPersonal(pool)}
                        >
                          复制到我的自选
                        </Button>
                      ) : null}
                      {(globalThis as { __RWB_USER_ROLE__?: string }).__RWB_USER_ROLE__ === 'admin' ? (
                        <button
                          type="button"
                          className="rwb-acct-revoke"
                          disabled={teamPoolBusy}
                          onClick={() => void handleDeleteTeamPool(pool.id)}
                        >
                          删除
                        </button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </GlassModal>

        <GlassModal
          open={Boolean(confirmDeleteGroup)}
          onClose={() => setConfirmDeleteGroup(null)}
          title="删除板块"
          size="sm"
          className="asset-wl-confirm-dialog"
          footer={
            <>
              <Button
                variant="secondary"
                size="sm"
                autoFocus
                onClick={() => setConfirmDeleteGroup(null)}
              >
                取消
              </Button>
              <Button
                variant="danger"
                size="sm"
                onClick={() => {
                  const target = confirmDeleteGroup;
                  if (!target) return;
                  setConfirmDeleteGroup(null);
                  if (activeWatchlist?.id === target.id) {
                    const nextWl = watchlists.find((w) => w.id !== target.id);
                    setSelectedListFilter(nextWl?.id || '');
                  }
                  void onDeleteWatchlist?.(target.id);
                }}
              >
                确认删除
              </Button>
            </>
          }
        >
          {confirmDeleteGroup ? (
            <p className="asset-wl-confirm-desc">
              确认删除板块「{confirmDeleteGroup.name}」吗？
              {confirmDeleteGroup.count > 0
                ? `内含的 ${confirmDeleteGroup.count} 只自选股也将从该板块移除。`
                : '删除后无法恢复。'}
            </p>
          ) : null}
        </GlassModal>
      </section>
    );
  }

  const matchedWatchlistEntries = (watchlistItems as WatchlistLiveItem[]).filter((item) => item.symbol === symbol);
  const starredKeys = new Map<string, string>();
  const ambiguousGroups = new Set<string>();
  for (const entry of matchedWatchlistEntries) {
    if (!entry.listId) continue;
    if (entry.storedAssetType && entry.storedAssetType !== assetType) {
      ambiguousGroups.add(entry.listId);
      continue;
    }
    const key = entry.storedSymbol || entry.symbol;
    const previousKey = starredKeys.get(entry.listId);
    if (previousKey && previousKey !== key) ambiguousGroups.add(entry.listId);
    starredKeys.set(entry.listId, key);
  }
  const isInWatchlist = starredKeys.size > 0 || matchedWatchlistEntries.some(entry => !entry.listId && (!entry.storedAssetType || entry.storedAssetType === assetType));
  const defaultWatchlistId = watchlists[0]?.id || '';
  const detailGroupCounts = new Map<string, number>();
  for (const item of watchlistItems as WatchlistLiveItem[]) {
    const key = item.listId || item.listName || '';
    if (key) detailGroupCounts.set(key, (detailGroupCounts.get(key) || 0) + 1);
  }

  const detailActionControls = (
    <div className="asset-rail-meta-actions" role="group" aria-label="标的快捷操作">
      <div className="asset-star-wrap" ref={starWrapRef}>
        <form className="asset-quick-star-form" data-watchlist-item="" hidden>
          <input type="hidden" name="asset" value={symbol} />
          <input type="hidden" name="name" value={assetName || symbol} />
          <input type="hidden" name="watchlist_id" value={defaultWatchlistId} />
        </form>
        <Button
          variant="ghost"
          size="sm"
          className={`asset-star-btn${isInWatchlist ? ' is-starred' : ''}`}
          disabled={!symbol}
          pressed={isInWatchlist}
          aria-expanded={starMenuOpen}
          aria-haspopup="menu"
          data-tooltip={isInWatchlist ? '管理所在自选板块' : '加入自选板块'}
          onClick={() => {
            if (!symbol) return;
            if (!watchlists.length && onAddWatchlistSymbol) {
              void onAddWatchlistSymbol({ watchlistId: '', asset: symbol, asset_type: assetType, name: assetName || symbol });
              return;
            }
            setStarMenuOpen((v) => !v);
          }}
        >
          {isInWatchlist ? '★ 已自选' : '☆ 加自选'}
        </Button>
        {starMenuOpen ? (
          <div className="asset-star-popover" role="menu" aria-label="选择自选板块">
            <div className="asset-star-pop-head">加入自选板块</div>
            {ambiguousGroups.size > 0 ? (
              <div className="asset-star-pop-head">同码记录请在「板块管理」按原代码操作</div>
            ) : null}
            <div className="asset-star-pop-list">
              {watchlists.map((wl) => {
                const key = starredKeys.get(wl.id);
                const checked = Boolean(key);
                const needsChoice = ambiguousGroups.has(wl.id);
                const choiceMessage = '请在自选列表的「板块管理」按原代码操作';
                const count = detailGroupCounts.get(wl.id) ?? detailGroupCounts.get(wl.name) ?? 0;
                const busy = starBusyId === wl.id;
                return (
                  <button
                    key={wl.id}
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={checked}
                    className={`asset-star-pop-item${checked ? ' is-checked' : ''}`}
                    disabled={busy || needsChoice}
                    title={needsChoice ? choiceMessage : undefined}
                    onClick={() => {
                      if (!symbol || busy || needsChoice) return;
                      setStarBusyId(wl.id);
                      const task = checked
                        ? onRemoveWatchlistItem?.(wl.id, key || symbol)
                        : onAddWatchlistSymbol?.({
                            watchlistId: wl.id,
                            asset: symbol,
                            asset_type: assetType,
                            name: assetName || symbol,
                          });
                      void Promise.resolve(task).finally(() => setStarBusyId(''));
                    }}
                  >
                    <span className={`asset-star-check${checked ? ' is-checked' : ''}`} aria-hidden="true">
                      {checked ? '✓' : ''}
                    </span>
                    <span className="asset-star-pop-name">{wl.name}</span>
                    <span className="asset-wl-group-count">{count}</span>
                  </button>
                );
              })}
            </div>
            {onCreateWatchlist && onAddWatchlistSymbol ? (
              <form
                className="asset-star-pop-create"
                onSubmit={(e) => {
                  e.preventDefault();
                  const clean = starNewGroup.trim();
                  if (!clean || starBusyId) return;
                  setStarBusyId('__create__');
                  setStarNewGroup('');
                  void onCreateWatchlist(clean)
                    .then((res) => {
                      if (res && res.ok !== false && res.id) {
                        return onAddWatchlistSymbol({
                          watchlistId: res.id,
                          asset: symbol,
                          asset_type: assetType,
                          name: assetName || symbol,
                        });
                      }
                      return undefined;
                    })
                    .finally(() => setStarBusyId(''));
                }}
              >
                <input
                  type="text"
                  className="asset-wl-create-input"
                  value={starNewGroup}
                  onChange={(e) => setStarNewGroup(e.currentTarget.value)}
                  maxLength={80}
                  placeholder="+ 新建板块并加入，回车确认"
                  aria-label="新建板块并加入当前股票"
                  disabled={Boolean(starBusyId)}
                />
              </form>
            ) : null}
          </div>
        ) : null}
      </div>
      <a
        className="rwb-btn rwb-btn-primary asset-rail-research-btn"
        href={sanitizeHref(fingptHandoffHref) || '#/fingpt'}
        data-asset-handoff="fingpt"
        onClick={
          onHandoffToFinGPT
            ? (e) => {
                e.preventDefault();
                e.stopPropagation();
                onHandoffToFinGPT(symbol);
              }
            : undefined
        }
      >
        <ShellIcon name="chat" />
        <span>发起深研</span>
      </a>
      <form className="asset-observation-form" data-asset-observation="">
        <input type="hidden" name="asset" value={symbol} />
        <input type="hidden" name="asset_type" value={assetType} />
        <RefreshButton
          type="submit"
          iconOnly
          size="md"
          className="asset-icon-action"
          data-asset-action="refresh"
          loading={Boolean(loading)}
          disabled={!symbol}
          aria-label="刷新数据"
          title="刷新数据"
        />
      </form>
    </div>
  );

  const hasCockpitData = Boolean(
    terminalSnapshot || quoteMetrics.length > 0 || windMetrics.length > 0 || topicBlocks.length > 0,
  );

  return (
    <section
      className="asset-observation-page"
      data-rwb-react-asset="true"
      data-asset-identity={assetIdentity}
      data-asset-view={activeTopic}
      data-observation-id={observationId}
    >
      {f9 !== null ? (
        <AssetF9View
          symbol={symbol}
          assetType={assetType}
          {...(f9 || {})}
        />
      ) : null}
      <form className="asset-select-form" data-asset-select="" hidden>
        <input type="hidden" name="asset" defaultValue={symbol} />
        <input type="hidden" name="asset_type" defaultValue={assetType} />
      </form>

      {!terminalSnapshot || error ? (
        <div className="rwb-sticky-page-head">
          <header className="asset-page-head">
            <div className="asset-title-group">
              <div className="asset-title-row">
                <a className="asset-back-link" href="#/assets" data-tooltip="返回自选行情">
                  ← 自选
                </a>
                <h1>{assetName || title}</h1>
                {symbol ? <span className="asset-code-chip">{symbol}</span> : null}
                {marketLabel ? <span className="asset-market-chip">{marketLabel}</span> : null}
              </div>
            </div>
            <div className="asset-head-controls">{detailActionControls}</div>
          </header>
        </div>
      ) : null}

      <div className="asset-notices" data-asset-workspace-notices="">
        {notices.map((n, idx) => (
          <StatusBanner key={n.id || `asset-notice-${idx}`} tone={toTone(n.tone)}>
            {n.text}
          </StatusBanner>
        ))}
      </div>

      {drawerOpen ? (
        <aside ref={listDrawerAsideRef} className="asset-list-drawer" aria-label="自选与持仓清单">
          <GlassCard
            title="自选股与观察列表"
            elevated
            actions={
              <Button
                type="button"
                variant="ghost"
                data-asset-list-close=""
                onClick={() => {
                  setDrawerOpen(false);
                  onToggleListDrawer?.(false);
                }}
              >
                <ShellIcon name="close" />
              </Button>
            }
          >
            {watchlistNames.length > 0 ? (
              <div className="asset-watchlist-names">
                {watchlistNames.map((name) => (
                  <Badge key={name} tone={name === activeListName ? 'info' : 'neutral'}>
                    {name}
                  </Badge>
                ))}
              </div>
            ) : null}
            <form
              className="asset-list-filter"
              data-asset-list-filter=""
              onSubmit={(e) => e.preventDefault()}
            >
              <input
                ref={listFilterInputRef}
                name="query"
                type="search"
                className="rwb-input"
                data-asset-list-query=""
                aria-label="筛选自选股"
                placeholder="输入代码筛选"
                autoComplete="off"
                value={listFilterQuery}
                onChange={(e) => setListFilterQuery(e.currentTarget.value)}
              />
              {listFilterQuery ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  data-asset-list-filter-clear=""
                  aria-label="清空自选筛选"
                  onClick={() => {
                    setListFilterQuery('');
                    listFilterInputRef.current?.focus?.({ preventScroll: true });
                  }}
                >
                  清空
                </Button>
              ) : null}
            </form>
            <form className="asset-watchlist-create" data-asset-watchlist-create="">
              <input
                name="name"
                type="text"
                className="rwb-input"
                required
                maxLength={80}
                placeholder="新建自选列表名称"
              />
              <Button type="submit" variant="ghost">
                创建列表
              </Button>
            </form>
            <WatchlistImportHost
              accountNamespace={accountNamespace}
              draftInstanceId={draftInstanceId}
              listsJson={listsJson}
              onImportWatchlist={onImportWatchlist}
            />
            {(() => {
              if (!watchlistItems.length) {
                return <div className="rwb-muted">当前分组暂无标的，可上传或导入自选列表。</div>;
              }
              const q = listFilterQuery.normalize('NFKC').trim().toUpperCase();
              const filteredItems = filterWatchlistMembers(watchlistItems, q);
              if (!filteredItems.length) {
                return (
                  <div className="asset-wl-filter-empty" role="status">
                    <span>未匹配到「{listFilterQuery.trim()}」的自选标的</span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      data-asset-list-filter-clear=""
                      onClick={() => {
                        setListFilterQuery('');
                        listFilterInputRef.current?.focus?.({ preventScroll: true });
                      }}
                    >
                      清空筛选
                    </Button>
                  </div>
                );
              }
              return (
                <div className="asset-watchlist-items">
                  {filteredItems.map((item) => (
                    <button
                      key={`${item.listName || 'default'}-${item.symbol}`}
                      type="button"
                      className={`asset-watchlist-row${item.active || item.symbol === symbol ? ' is-active' : ''}`}
                      data-asset-watchlist-symbol={item.symbol}
                      disabled={Boolean(item.navigationUnavailable)}
                      title={item.navigationUnavailable}
                      data-asset-list-code={`${item.symbol.toUpperCase()} ${(item.name || '').toUpperCase()}`.trim()}
                      onClick={onSelectSymbol ? () => onSelectSymbol(item.symbol) : undefined}
                    >
                      <div className="asset-watchlist-title">
                        <strong>{item.name}</strong>
                        <span className="rwb-muted">{item.symbol}{item.navigationUnavailable ? ' · 缺市场代码' : ''}</span>
                      </div>
                      <div className="asset-watchlist-quote">
                        {item.price ? <span>{item.price}</span> : null}
                        {item.changePct ? (
                          <span className={item.tone && item.tone !== 'flat' ? `tone-${item.tone}` : undefined}>
                            {item.changePct}
                          </span>
                        ) : null}
                      </div>
                    </button>
                  ))}
                </div>
              );
            })()}
          </GlassCard>
        </aside>
      ) : null}

      {error && !hasCockpitData ? (
        <StateView variant="error" title="标的数据加载失败">
          <p>{error}</p>
        </StateView>
      ) : loading && !hasCockpitData ? (
        <StateView variant="loading" layout="split" title="正在加载标的工作台">
          <p>正在同步 {symbol || '标的'} 行情与研究数据。</p>
        </StateView>
      ) : (
        <>
          {error ? (
            <StatusBanner tone="danger" title="行情刷新异常">
              {error}
            </StatusBanner>
          ) : null}
          <div
            className={`asset-wind-cockpit${terminalSnapshot || windRail || quoteMetrics.length > 0 || windMetrics.length > 0 ? ' has-rail' : ''}${terminalSnapshot && windRail?.vm ? (windRail.isDual ? ' rwb-rail-dual' : ' rwb-rail-single') : ''}`}
          >
            <GlassSurface className="rwb-card asset-chart-card asset-cockpit-main">
              <KlineOverlayToolbar symbol={symbol} />
              <div className="asset-chart-slot" data-asset-chart-slot="">
                {chartController ? <AssetChartTerminal controller={chartController} /> : null}
              </div>
            </GlassSurface>

            {terminalSnapshot || windRail || quoteMetrics.length > 0 || windMetrics.length > 0 ? (
              <GlassSurface
                className={`rwb-card asset-cockpit-rail${terminalSnapshot && windRail?.vm ? ` rwb-has-wind-rail ${windRail.isDual ? 'is-dual' : 'is-single'}` : ''}`}
                aria-label="标的报价与基本面概览"
              >
                {terminalSnapshot ? (
                  <>
                    <div className="asset-rail-hero">
                      <div className="asset-rail-hero-top">
                        <div className="asset-rail-price-block">
                          <strong
                            className={`asset-rail-price${terminalSnapshot.tone && terminalSnapshot.tone !== 'flat' ? ` tone-${terminalSnapshot.tone}` : ''}`}
                          >
                            {terminalSnapshot.price || '--'}
                          </strong>
                          {terminalSnapshot.change || terminalSnapshot.changePct ? (
                            <div
                              className={`asset-rail-delta${terminalSnapshot.tone && terminalSnapshot.tone !== 'flat' ? ` tone-${terminalSnapshot.tone}` : ''}`}
                            >
                              {terminalSnapshot.change ? <span>{terminalSnapshot.change}</span> : null}
                              {terminalSnapshot.changePct ? <span>{terminalSnapshot.changePct}</span> : null}
                            </div>
                          ) : null}
                        </div>
                        <div className="asset-rail-identity" aria-label="标的简称与代码">
                          {assetName || title ? <strong className="asset-rail-name">{assetName || title}</strong> : null}
                          {symbol ? <span className="asset-rail-code">{symbol}</span> : null}
                        </div>
                      </div>
                      <div className="asset-rail-meta">
                        <div className="asset-rail-meta-stamp">
                          {terminalSnapshot.marketStamp ? <span>{terminalSnapshot.marketStamp}</span> : null}
                          {terminalSnapshot.quoteDate ? <span>{terminalSnapshot.quoteDate}</span> : null}
                          {windRail?.vm ? (
                            <AssetWindRailLiveStamp
                              liveTime={windRail.vm.liveTime}
                              tradingStatus={windRail.vm.tradingStatus}
                            />
                          ) : null}
                        </div>
                        {detailActionControls}
                        {windRail?.vm ? (
                          <AssetWindRailHeadTools
                            badges={windRail.vm.badges}
                            isDual={windRail.isDual}
                            wideViewport={windRail.wideViewport}
                            onToggleLayout={windRail.onToggleLayout}
                          />
                        ) : null}
                      </div>
                    </div>

                    {windRail?.vm ? (
                      <AssetWindRail
                        vm={windRail.vm}
                        isDual={windRail.isDual}
                        layoutPref={windRail.layoutPref}
                        activeTab={windRail.activeTab}
                        loadingTab={windRail.loadingTab}
                        orderBookUnit={windRail.orderBookUnit}
                        onToggleOrderBookUnit={windRail.onToggleOrderBookUnit}
                        onSelectTab={windRail.onSelectTab}
                        onOpenF9={windRail.onOpenF9}
                        onNewsClick={windRail.onNewsClick}
                      />
                    ) : (
                      <>
                        {terminalSnapshot.returns?.length ? (
                          <div className="asset-rail-section asset-rail-returns" aria-label="区间涨跌幅">
                            {terminalSnapshot.returns.map((item) => (
                              <div key={item.label} className="asset-rail-return-cell">
                                <span className="asset-rail-k">{item.label}</span>
                                <strong
                                  className={`asset-rail-v${item.tone && item.tone !== 'flat' ? ` tone-${item.tone}` : ''}`}
                                >
                                  {item.value}
                                </strong>
                              </div>
                            ))}
                          </div>
                        ) : null}

                        {terminalSnapshot.quoteCells?.length ? (
                          <div className="asset-rail-section asset-rail-kv" aria-label="盘口与行情指标">
                            {terminalSnapshot.quoteCells.map((cell) => (
                              <div key={cell.label} className="asset-rail-kv-row">
                                <span className="asset-rail-k">{cell.label}</span>
                                <strong
                                  className={`asset-rail-v${cell.tone && cell.tone !== 'flat' ? ` tone-${cell.tone}` : ''}`}
                                >
                                  {cell.value}
                                </strong>
                              </div>
                            ))}
                          </div>
                        ) : null}

                        {terminalSnapshot.financialMatrix ? (
                          <div className="asset-rail-section asset-rail-fin" aria-label="核心财务摘要">
                            <div className="asset-rail-sec-head">
                              <span>财务摘要</span>
                              <button
                                type="button"
                                className="asset-rail-link"
                                onClick={() => {
                                  if (onSelectTopic) onSelectTopic('financials');
                                  else {
                                    const finTab = topicTabs.find((t) => t.id === 'financials');
                                    if (finTab?.href && globalThis.location) globalThis.location.hash = finTab.href;
                                  }
                                }}
                              >
                                明细 ↗
                              </button>
                            </div>
                            <table className="asset-rail-fin-table">
                              <thead>
                                <tr>
                                  <th scope="col">指标</th>
                                  {terminalSnapshot.financialMatrix.periods.map((p) => (
                                    <th key={p} scope="col">{p}</th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody>
                                {terminalSnapshot.financialMatrix.rows.map((row) => {
                                  const isOverseasAmountRow = Boolean(
                                    terminalSnapshot.financialMatrix?.overseas
                                      && (row.label === '营业收入' || row.label === '净利润' || row.label === '归母净利'),
                                  );
                                  return (
                                    <tr key={row.label}>
                                      <td>{row.label}</td>
                                      {row.values.map((val, idx) => (
                                        <td
                                          key={`${row.label}-${idx}`}
                                          data-tooltip={isOverseasAmountRow && val !== '--' ? `来源原值 ${val}（金额单位待核）` : undefined}
                                        >
                                          {val}
                                        </td>
                                      ))}
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                            {terminalSnapshot.financialMatrix.unitNotice ? (
                              <div className="rwb-wr-fin-note" role="note">
                                {terminalSnapshot.financialMatrix.unitNotice}
                              </div>
                            ) : null}

                            {terminalSnapshot.miniBars?.length ? (
                              <div className="asset-rail-bars-wrap">
                                <div className="asset-rail-bars-legend">
                                  <span className="legend-rev">营业总收入</span>
                                  <span className="legend-profit">
                                    {terminalSnapshot.financialMatrix.overseas ? '净利润' : '归母净利润'}
                                  </span>
                                </div>
                                <div className="asset-rail-bars" role="img" aria-label="近六期营收与净利润趋势">
                                  {terminalSnapshot.miniBars.map((bar) => (
                                    <div
                                      key={bar.label}
                                      className="asset-rail-bar-col"
                                      data-tooltip={`${bar.label}｜营收 ${bar.revenueText}｜${terminalSnapshot.financialMatrix?.overseas ? '净利' : '归母净利'} ${bar.profitText}${terminalSnapshot.financialMatrix?.overseas ? '（金额单位待核）' : ''}`}
                                    >
                                      <div className="asset-rail-bar-pair">
                                        <span className="asset-bar-rev" style={{ height: `${bar.revPct}%` }} />
                                        <span
                                          className={`asset-bar-profit${bar.profitNegative ? ' is-neg' : ''}`}
                                          style={{ height: `${bar.profitPct}%` }}
                                        />
                                      </div>
                                      <span className="asset-rail-bar-lbl">{bar.label}</span>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            ) : null}
                          </div>
                        ) : null}

                        {terminalSnapshot.profileRows?.length ? (
                          <div className="asset-rail-section asset-rail-profile" aria-label="公司概况">
                            {terminalSnapshot.profileRows.map((row) => (
                              <div key={row.label} className="asset-rail-profile-row">
                                <span className="asset-rail-k">{row.label}</span>
                                <span className="asset-rail-pv" data-tooltip={row.value}>{row.value}</span>
                              </div>
                            ))}
                          </div>
                        ) : null}
                      </>
                    )}
                  </>
                ) : (
                  <div className="asset-rail-section asset-rail-kv">
                    {[...quoteMetrics, ...windMetrics].map((m) => (
                      <div key={m.label} className="asset-rail-kv-row">
                        <span className="asset-rail-k">{m.label}</span>
                        <strong className={`asset-rail-v${m.tone && m.tone !== 'default' ? ` tone-${m.tone}` : ''}`}>
                          {m.value}
                        </strong>
                      </div>
                    ))}
                  </div>
                )}

              </GlassSurface>
            ) : null}
          </div>

          <nav className="asset-topic-tabs" role="tablist" aria-label="标的专题视角">
            {topicTabs.map((tab) => {
              const isActive = tab.active || tab.id === activeTopic;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  className={`asset-topic-tab${isActive ? ' is-active' : ''}`}
                  data-asset-tab={tab.id}
                  aria-selected={isActive}
                  onClick={() => {
                    if (onSelectTopic) {
                      onSelectTopic(tab.id);
                    } else if (tab.href && globalThis.location) {
                      globalThis.location.hash = tab.href;
                    }
                  }}
                >
                  <span>{tab.label}</span>
                  {tab.badge ? <Badge>{tab.badge}</Badge> : null}
                </button>
              );
            })}
          </nav>

          <div className="asset-topic-slot" data-asset-topic-slot="">
            {activeTopic === 'news' ? <div className="asset-news-slot" data-asset-news-slot="" /> : null}
            {activeTopic === 'capital' && !topicBlocks.some((b) => b.chart) ? (
              <div className="asset-capital-canvas-wrap">
                <canvas data-capital-flow-canvas="" />
              </div>
            ) : null}
            {topicError ? (
              <StateView variant="error" title="专题数据加载异常">
                <p>{topicError}</p>
              </StateView>
            ) : topicLoading ? (
              <StateView variant="loading" layout="cards" title="正在加载专题视图">
                <p>正在同步财务、资金或公告数据。</p>
              </StateView>
            ) : topicBlocks.length > 0 ? (
              <div className="asset-topic-blocks">
                {topicBlocks.map((block) => {
                  const isWide = Boolean(
                    topicBlocks.length === 1 ||
                      block.chart ||
                      ((block.columns?.length || 0) >= 5 && block.rows?.length),
                  );
                  return (
                    <GlassCard
                      key={block.id}
                      title={block.title}
                      className={`asset-topic-block${isWide ? ' is-wide' : ''}`}
                      data-topic-block={block.id}
                    >
                      {block.metrics?.length ? (
                        <div className="asset-block-metrics">
                          {block.metrics.map((m) => (
                            <div key={m.label} className="asset-block-metric">
                              <span className="asset-kpi-label">{m.label}</span>
                              <strong className={`asset-mono-val${m.tone && m.tone !== 'default' ? ` tone-${m.tone}` : ''}`}>
                                {m.value}
                              </strong>
                            </div>
                          ))}
                        </div>
                      ) : null}
                      {block.chart ? <CapitalFlowChart block={block} /> : null}
                      {block.columns?.length && block.rows?.length ? (
                        <AssetTable
                          columns={block.columns}
                          rows={block.rows}
                          ariaLabel={block.title || '资产专题数据表格'}
                        />
                      ) : null}
                      {block.items?.length ? (
                        <div className="asset-topic-list">
                          {block.items.map((item, idx) => {
                            const safeItemHref = sanitizeHref(item.href);
                            return (
                              <div key={item.id || `${block.id}-item-${idx}`} className="asset-topic-item">
                                <div className="asset-topic-item-head">
                                  {safeItemHref ? (
                                    <a
                                      href={safeItemHref}
                                      target={/^https?:/i.test(safeItemHref) ? '_blank' : undefined}
                                      rel={/^https?:/i.test(safeItemHref) ? 'noopener noreferrer' : undefined}
                                    >
                                      {item.title}
                                    </a>
                                  ) : (
                                    <strong>{item.title}</strong>
                                  )}
                                  {item.meta ? <span className="asset-item-meta">{item.meta}</span> : null}
                                </div>
                                {item.summary ? <p className="asset-item-summary">{item.summary}</p> : null}
                              </div>
                            );
                          })}
                        </div>
                      ) : null}
                      {!block.metrics?.length &&
                      !block.chart &&
                      !(block.columns?.length && block.rows?.length) &&
                      !block.items?.length ? (
                        <div className="asset-empty-inline">{block.emptyText || '暂无数据'}</div>
                      ) : null}
                    </GlassCard>
                  );
                })}
              </div>
            ) : (
              <StateView variant="empty" title="暂无专题内容">
                <p>切换其他专题标签或刷新当前标的。</p>
              </StateView>
            )}
          </div>

          <StockResonancePanel symbol={symbol} assetName={assetName || title} />
          <form data-asset-note="" hidden />
          <form data-asset-alert="" hidden />
        </>
      )}
    </section>
  );
}
