import { canonicalSymbol, filterWatchlistMembers } from '../asset-candidates';
import type { Tone } from '../components';
import type { ValuationController } from '../StockValuation';
import type { AssetWorkspaceProps, WorkspaceNoticeTone } from '../workspace-types';

export function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

const SAFE_URL_RE = /^(?:https?:\/\/|mailto:|\/(?!\/)|#)/i;

export function sanitizeHref(raw: string | undefined): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (SAFE_URL_RE.test(trimmed)) return trimmed;
  return null;
}

export type ChartJsInstanceLike = {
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

export type ChartJsLike = new (
  ctx: HTMLElement | CanvasRenderingContext2D,
  config: Record<string, unknown>,
) => ChartJsInstanceLike;

export function readCapitalChartTheme() {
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

export interface TerminalCell {
  label: string;
  value: string;
  tone?: string;
}

export interface TerminalMiniBar {
  label: string;
  revenueText: string;
  profitText: string;
  revPct: number;
  profitPct: number;
  profitNegative?: boolean;
}

export interface AssetTerminalSnapshot {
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

export interface RecentAssetEntry {
  assetType?: string;
  symbol: string;
  name: string;
}

export const MAX_RECENT_ASSETS = 50;

export function recentStorageKey(accountNamespace: string): string {
  return `rwb.asset.recent.v1:${accountNamespace || 'single-user'}`;
}

export function readRecentAssets(accountNamespace: string): RecentAssetEntry[] {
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

export function writeRecentAssets(accountNamespace: string, items: RecentAssetEntry[]): void {
  try {
    globalThis.localStorage?.setItem(
      recentStorageKey(accountNamespace),
      JSON.stringify(items.slice(0, MAX_RECENT_ASSETS)),
    );
  } catch {
    // Ignore storage quota or disabled storage errors.
  }
}

export function reorderListByTarget(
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

export interface WatchlistLiveItem {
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

export interface AssetSearchCandidate {
  asset: string;
  name?: string;
  exchange?: string;
  asset_type?: string;
}

export interface PreviewKlineBar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
}

export type WatchlistSortKey =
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

export interface WatchlistSortState {
  key: WatchlistSortKey;
  dir: 'asc' | 'desc';
}

export type AssetWorkspaceExtendedProps = AssetWorkspaceProps & {
  valuation?: ValuationController;
  landingMode?: 'watchlist' | 'search';
  terminalSnapshot?: AssetTerminalSnapshot | null;
  watchlistLoading?: boolean;
  watchlistQuotesBySymbol?: Record<string, WatchlistLiveItem>;
  watchlistPreview?: { symbol?: string; bars?: PreviewKlineBar[] } | null;
  onPreviewSymbol?: (symbol: string) => void;
  onSearchAssets?: (query: string, options?: { limit?: number }) => Promise<{ items?: AssetSearchCandidate[] }>;
  onCreateWatchlist?: (name: string) => Promise<{ ok?: boolean; id?: string; name?: string; error?: string } | void>;
  onAddWatchlistSymbol?: (payload: {
    watchlistId?: string;
    asset: string;
    name?: string;
    asset_type?: string;
  }) => Promise<{ ok?: boolean; error?: string } | void>;
  onRemoveWatchlistItem?: (watchlistId: string, asset: string) => Promise<{ ok?: boolean; error?: string } | void>;
  onDeleteWatchlist?: (watchlistId: string) => Promise<{ ok?: boolean; error?: string } | void>;
  onRenameWatchlist?: (watchlistId: string, name: string) => Promise<{ ok?: boolean; error?: string } | void>;
  onReorderWatchlists?: (watchlistIds: string[]) => Promise<{ ok?: boolean; error?: string } | void>;
  onReorderWatchlistItems?: (watchlistId: string, assets: string[]) => Promise<{ ok?: boolean; error?: string } | void>;
};

export const ASSET_CLASS_SUBNAV_TABS = [
  { id: 'stocks', label: '股票', href: '#/assets?tab=stocks' },
  { id: 'funds', label: '基金', href: '#/assets?tab=funds' },
  { id: 'bonds', label: '债券', href: '#/assets?tab=bonds' },
  { id: 'commodities', label: '商品', href: '#/assets?tab=commodities' },
  { id: 'derivatives', label: '衍生品', href: '#/assets?tab=derivatives' },
] as const;

export const SEARCH_QUICK_JUMP_GROUPS = [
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
] as const;

export interface LandingWatchlistState {
  liveWatchlist: WatchlistLiveItem[];
  groupCounts: Map<string, number>;
  isRecentTab: boolean;
  activeWatchlist: { id: string; name: string } | null;
  dedupedWatchlist: WatchlistLiveItem[];
  editKeys: Map<string, string[]>;
  memberTerm: string;
  matchingMembers: WatchlistLiveItem[];
  sortedWatchlist: WatchlistLiveItem[];
  activePreviewItem: WatchlistLiveItem | null;
}

export function computeLandingWatchlist(params: {
  watchlistItems: WatchlistLiveItem[];
  watchlists: Array<{ id: string; name: string }>;
  selectedListFilter: string;
  recentAssets: RecentAssetEntry[];
  watchlistQuotesBySymbol: Record<string, WatchlistLiveItem>;
  memberQuery: string;
  sortBy: WatchlistSortState;
  selectedWlSymbol: string;
}): LandingWatchlistState {
  const {
    watchlistItems: liveWatchlist,
    watchlists,
    selectedListFilter,
    recentAssets,
    watchlistQuotesBySymbol,
    memberQuery,
    sortBy,
    selectedWlSymbol,
  } = params;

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
    liveWatchlist,
    groupCounts,
    isRecentTab,
    activeWatchlist,
    dedupedWatchlist,
    editKeys,
    memberTerm,
    matchingMembers,
    sortedWatchlist,
    activePreviewItem,
  };
}
