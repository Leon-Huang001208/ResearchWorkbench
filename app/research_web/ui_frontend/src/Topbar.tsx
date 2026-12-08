import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Button } from './components';
import { ShellIcon } from './icons';

interface AppNavHistoryState {
  entries: string[];
  index: number;
  navigating: boolean;
}

const MAX_NAV_HISTORY = 100;

function normalizeRouteHash(raw: string): string {
  const trimmed = (raw || '').trim();
  if (!trimmed || trimmed === '#' || trimmed === '#/') return '#/market';
  return trimmed.startsWith('#') ? trimmed : `#${trimmed}`;
}

let appNavHistory: AppNavHistoryState | null = null;

function getAppNavHistory(): AppNavHistoryState {
  if (!appNavHistory) {
    const initial = normalizeRouteHash(
      typeof window !== 'undefined' ? window.location?.hash || '' : '',
    );
    appNavHistory = { entries: [initial], index: 0, navigating: false };
  }
  return appNavHistory;
}

function recordAppNavHash(nextHash: string): AppNavHistoryState {
  const hist = getAppNavHistory();
  const normalized = normalizeRouteHash(nextHash);
  if (hist.navigating) {
    hist.navigating = false;
    if (hist.entries[hist.index] !== normalized) {
      hist.entries[hist.index] = normalized;
    }
    return hist;
  }
  if (hist.entries[hist.index] === normalized) {
    return hist;
  }
  if (hist.index > 0 && hist.entries[hist.index - 1] === normalized) {
    hist.index -= 1;
    return hist;
  }
  if (hist.index < hist.entries.length - 1 && hist.entries[hist.index + 1] === normalized) {
    hist.index += 1;
    return hist;
  }
  const truncated = hist.entries.slice(0, hist.index + 1);
  truncated.push(normalized);
  if (truncated.length > MAX_NAV_HISTORY) {
    truncated.shift();
  }
  hist.entries = truncated;
  hist.index = truncated.length - 1;
  return hist;
}

export interface SearchSessionResult {
  id: string;
  title: string;
  href: string;
  pageLabel: string;
  snippet?: string;
}

export type SearchCapabilityAttr =
  | 'data-tool-detail'
  | 'data-data-capability-detail'
  | 'data-report-workflow-detail'
  | 'data-skill-detail'
  | 'data-skill-shortcut';

export interface SearchCapabilityResult {
  kind: 'skill' | 'tool' | 'data' | 'report-workflow';
  id: string;
  name: string;
  description: string;
  detailAttr: SearchCapabilityAttr;
}

export interface SearchResultsModel {
  isClawNative: boolean;
  pending: boolean;
  error: string;
  unavailableCount: number;
  hasMore: boolean;
  heading: string;
  emptyText: string;
  sessions: SearchSessionResult[];
  capabilities: SearchCapabilityResult[];
}

export interface TopbarProps {
  secondaryOpen: boolean;
  searchOpen: boolean;
  searchQuery: string;
  breadcrumb?: { moduleLabel: string; sectionLabel?: string } | null;
  hasContextControl?: boolean;
  hasSidebarControl?: boolean;
  contextOpen?: boolean;
  settingsActive?: boolean;
  runtimeStatus: { label: string; tone: 'warning' | 'danger'; title: string } | null;
  searchResults: SearchResultsModel;
}

const RECENT_VISITS_KEY = 'rwb.cmdk.recent.v1';
const MAX_RECENT_VISITS = 5;

interface RecentVisitEntry {
  href: string;
  label: string;
  group: string;
}

interface AssetSearchHit {
  asset: string;
  code: string;
  name: string;
  asset_type?: string;
  exchange?: string;
}

function readRecentVisits(): RecentVisitEntry[] {
  try {
    const raw = window.localStorage.getItem(RECENT_VISITS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is RecentVisitEntry => Boolean(item?.href && item?.label))
      .slice(0, MAX_RECENT_VISITS);
  } catch {
    return [];
  }
}

function saveRecentVisit(entry: RecentVisitEntry): RecentVisitEntry[] {
  const prev = readRecentVisits().filter((item) => item.href !== entry.href);
  const next = [entry, ...prev].slice(0, MAX_RECENT_VISITS);
  try {
    window.localStorage.setItem(RECENT_VISITS_KEY, JSON.stringify(next));
  } catch {
    /* ignore storage errors */
  }
  return next;
}

function buildAssetOverviewHref(asset: string, assetType = 'stock'): string {
  const params = new URLSearchParams({
    view: 'overview',
    asset: asset.trim().toUpperCase(),
    asset_type: ['stock', 'etf', 'index', 'fund', 'theme'].includes(assetType) ? assetType : 'stock',
  });
  return `#/assets?${params.toString()}`;
}

function detectDirectSymbolQuery(raw: string): { symbol: string; assetType: string } | null {
  const clean = raw.trim().toUpperCase();
  if (/^\d{6}(\.(SH|SZ|BJ))?$/.test(clean)) {
    const isEtf = /^(51|56|58|15|16)/.test(clean);
    return { symbol: clean, assetType: isEtf ? 'etf' : 'stock' };
  }
  if (/^[A-Z]{2,5}(\.[A-Z]{1,3})?$/.test(clean)) {
    return { symbol: clean, assetType: 'stock' };
  }
  return null;
}

function assetTypeLabel(assetType?: string): string {
  if (assetType === 'etf') return 'ETF';
  if (assetType === 'index') return '指数';
  if (assetType === 'fund') return '基金';
  if (assetType === 'bond') return '债券';
  return '个股';
}

const QUICK_COMMANDS: Array<{
  id: string;
  label: string;
  group: string;
  href: string;
  icon: string;
  keywords: string;
}> = [
  { id: 'market-dashboard', label: '综合总览', group: '市场', href: '#/market', icon: 'gauge', keywords: '市场 看板 指数 大盘 综合总览' },
  { id: 'market-quotes', label: '沪深北行情', group: '市场', href: '#/market?view=quotes', icon: 'globe', keywords: '行情 股票 沪深北 A股' },
  { id: 'market-indexes', label: '指数看板', group: '市场', href: '#/assets/indexes', icon: 'gauge', keywords: '指数 宽基 全球指数 看板' },
  { id: 'market-funds', label: '基金与 ETF', group: '市场', href: '#/assets/funds', icon: 'pieChart', keywords: '基金 ETF 公募 看板' },
  { id: 'market-bonds', label: '债券与商品', group: '市场', href: '#/assets/bonds', icon: 'document', keywords: '债券 转债 商品 期货 看板' },
  { id: 'market-sectors', label: '板块与资金', group: '市场', href: '#/market?view=sectors', icon: 'network', keywords: '板块 行业 资金 流向' },
  { id: 'assets-stocks', label: '全市场看盘', group: '资产', href: '#/assets', icon: 'candles', keywords: '资产 自选 个股 指数 ETF 基金 债券 K线 趋势线' },
  { id: 'intel-discovery', label: '实时资讯', group: '情报', href: '#/intel/discovery', icon: 'radar', keywords: '情报 实时资讯 今日发现 财联社 新闻 线索' },
  { id: 'intel-hot', label: '热点洞察', group: '情报', href: '#/intel/hot', icon: 'flame', keywords: '情报 热点洞察 主线 产业链 AIHOT 题材' },
  { id: 'intel-search', label: '研究洞察', group: '情报', href: '#/intel/search', icon: 'search', keywords: '情报 研究洞察 研报 公告 业绩纪要 知识库' },
  { id: 'intel-timeline', label: '事件日历', group: '情报', href: '#/intel/timeline', icon: 'calendarClock', keywords: '情报 事件日历 财经日历 FOMC 宏观 回测' },
  { id: 'intel-aihot', label: 'AI 资讯', group: '情报', href: '#/aihot/daily', icon: 'newspaper', keywords: 'AI 资讯 日报 热点 归档' },
  { id: 'frameworks', label: '研究框架', group: '逻辑', href: '#/frameworks', icon: 'navLogic', keywords: '逻辑 研究框架 思维 复盘' },
  { id: 'frameworks-dossiers', label: '研究档案', group: '逻辑', href: '#/assets?view=dossiers', icon: 'book', keywords: '逻辑 研究档案 跟踪 证据 笔记' },
  { id: 'simulation-etf', label: 'ETF 模拟', group: '策略', href: '#/simulation/etf', icon: 'navStrategy', keywords: '策略 ETF 模拟 回测 组合' },
  { id: 'skills', label: '能力中心', group: '能力', href: '#/skills?kind=skill', icon: 'navCapability', keywords: '能力 技能 连接器 插件 MCP' },
  { id: 'settings', label: '系统设置', group: '系统', href: '#/settings/general', icon: 'settings', keywords: '设置 模型 数据源 账号 主题' },
];

export function Topbar({
  secondaryOpen,
  searchOpen,
  searchQuery,
  breadcrumb = null,
  hasContextControl = false,
  hasSidebarControl = true,
  contextOpen = false,
  runtimeStatus,
  searchResults,
  settingsActive,
}: TopbarProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [navState, setNavState] = useState(() => {
    const hist = getAppNavHistory();
    return { canBack: hist.index > 0, canForward: hist.index < hist.entries.length - 1 };
  });
  const [recentVisits, setRecentVisits] = useState<RecentVisitEntry[]>(() =>
    typeof window !== 'undefined' ? readRecentVisits() : [],
  );
  const [assetHits, setAssetHits] = useState<AssetSearchHit[]>([]);
  const [assetSearching, setAssetSearching] = useState(false);

  useEffect(() => {
    const syncHash = () => {
      const hist = recordAppNavHash(typeof window !== 'undefined' ? window.location?.hash || '' : '');
      setNavState({
        canBack: hist.index > 0,
        canForward: hist.index < hist.entries.length - 1,
      });
    };
    syncHash();
    window?.addEventListener?.('hashchange', syncHash);
    return () => window?.removeEventListener?.('hashchange', syncHash);
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined' || !window.location) return;
    const hash = normalizeRouteHash(window.location.hash || '');
    if (hash.startsWith('#/settings') || hash.startsWith('#/account')) return;
    const params = new URLSearchParams(hash.split('?')[1] || '');
    const assetParam = params.get('asset');
    const label = assetParam
      ? `${assetParam.toUpperCase()}${breadcrumb?.sectionLabel ? ` · ${breadcrumb.sectionLabel}` : ''}`
      : breadcrumb?.sectionLabel || breadcrumb?.moduleLabel || '';
    const group = breadcrumb?.moduleLabel || '页面';
    if (!label) return;
    setRecentVisits(saveRecentVisit({ href: hash, label, group }));
  }, [breadcrumb?.moduleLabel, breadcrumb?.sectionLabel]);

  useEffect(() => {
    const q = searchQuery.trim();
    if (!searchOpen || q.length < 1) {
      setAssetHits([]);
      setAssetSearching(false);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setAssetSearching(true);
      fetch(`/api/research/assets/search?q=${encodeURIComponent(q)}&limit=6`, {
        credentials: 'same-origin',
        signal: controller.signal,
      })
        .then((resp) => (resp.ok ? resp.json() : null))
        .then((data) => {
          if (controller.signal.aborted) return;
          const items = Array.isArray(data?.items) ? data.items : [];
          setAssetHits(
            items
              .filter((item: unknown): item is AssetSearchHit =>
                Boolean(item && typeof item === 'object' && 'asset' in item && 'name' in item),
              )
              .slice(0, 6),
          );
        })
        .catch(() => {
          if (!controller.signal.aborted) setAssetHits([]);
        })
        .finally(() => {
          if (!controller.signal.aborted) setAssetSearching(false);
        });
    }, 180);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [searchOpen, searchQuery]);

  const navigateHistory = (delta: -1 | 1) => {
    const hist = getAppNavHistory();
    const targetIndex = hist.index + delta;
    if (targetIndex < 0 || targetIndex >= hist.entries.length) return;
    const targetHash = hist.entries[targetIndex];
    hist.index = targetIndex;
    setNavState({
      canBack: hist.index > 0,
      canForward: hist.index < hist.entries.length - 1,
    });
    if (normalizeRouteHash(window?.location?.hash || '') === targetHash) return;
    hist.navigating = true;
    if (window?.location) window.location.hash = targetHash;
  };

  const [cmdkRendered, setCmdkRendered] = useState(searchOpen);
  const [cmdkClosing, setCmdkClosing] = useState(false);
  const cmdkTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (searchOpen) {
      if (cmdkTimerRef.current !== null) {
        window.clearTimeout(cmdkTimerRef.current);
        cmdkTimerRef.current = null;
      }
      setCmdkRendered(true);
      setCmdkClosing(false);
    } else if (cmdkRendered) {
      if (
        typeof window === 'undefined' ||
        window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ||
        document.documentElement?.dataset?.motion === 'reduced'
      ) {
        setCmdkRendered(false);
        setCmdkClosing(false);
        return;
      }
      setCmdkClosing(true);
      cmdkTimerRef.current = window.setTimeout(() => {
        cmdkTimerRef.current = null;
        setCmdkRendered(false);
        setCmdkClosing(false);
      }, 160);
    }
  }, [searchOpen, cmdkRendered]);

  useEffect(() => () => {
    if (cmdkTimerRef.current !== null) window.clearTimeout(cmdkTimerRef.current);
  }, []);

  useLayoutEffect(() => {
    const input = inputRef.current;
    if (!input) return;
    if (searchQuery === '' && input.value !== '') {
      input.value = '';
    } else if (document.activeElement !== input && input.value !== searchQuery) {
      input.value = searchQuery;
    }
  }, [searchQuery, searchOpen]);

  const searchLabel = searchResults.isClawNative
    ? '搜索Claw会话标题、正文和能力'
    : '输入股票代码、页面名称、会话或能力';
  const searchPlaceholder = searchResults.isClawNative
    ? '搜索 Claw 标题、正文或能力…'
    : '输入股票代码/名称直达，或搜索页面、会话与能力…';
  const trimmedQuery = searchQuery.trim().toLowerCase();
  const directSymbol = trimmedQuery ? detectDirectSymbolQuery(searchQuery) : null;
  const showDirectSymbolFallback = Boolean(
    directSymbol &&
      !assetHits.some(
        (hit) =>
          hit.asset.toUpperCase() === directSymbol.symbol ||
          hit.code.toUpperCase() === directSymbol.symbol,
      ),
  );
  const matchedCommands = trimmedQuery
    ? QUICK_COMMANDS.filter(
        (cmd) =>
          cmd.label.toLowerCase().includes(trimmedQuery) ||
          cmd.group.toLowerCase().includes(trimmedQuery) ||
          cmd.keywords.toLowerCase().includes(trimmedQuery),
      )
    : QUICK_COMMANDS.slice(0, 6);
  const visibleRecent = !trimmedQuery ? recentVisits : [];
  const hasAnyResults =
    visibleRecent.length > 0 ||
    assetHits.length > 0 ||
    showDirectSymbolFallback ||
    searchResults.sessions.length > 0 ||
    searchResults.capabilities.length > 0 ||
    matchedCommands.length > 0;
  const searchExpanded = Boolean(searchOpen);

  return (
    <header className={`topbar rwb-topbar ${searchOpen ? 'search-open' : ''}`.trim()}>
      <div className="topbar-nav-controls" aria-label="侧栏与页面历史">
        {hasSidebarControl ? (
          <button
            type="button"
            className="rwb-topbar-nav-btn rwb-sidebar-toggle"
            data-toggle-sidebar=""
            aria-label="切换侧边栏"
            title="收起/展开侧边栏"
            aria-controls="module-secondary-navigation"
            aria-expanded={secondaryOpen}
          >
            <ShellIcon name="sidebar" />
          </button>
        ) : null}
        <button
          type="button"
          className="rwb-topbar-nav-btn"
          aria-label="后退"
          title={navState.canBack ? '后退' : '已是应用内第一页'}
          disabled={!navState.canBack}
          onClick={() => navigateHistory(-1)}
        >
          <ShellIcon name="chevronLeft" />
        </button>
        <button
          type="button"
          className="rwb-topbar-nav-btn"
          aria-label="前进"
          title={navState.canForward ? '前进' : '已是应用内最新页'}
          disabled={!navState.canForward}
          onClick={() => navigateHistory(1)}
        >
          <ShellIcon name="chevronRight" />
        </button>
      </div>

      {breadcrumb?.moduleLabel ? (
        <>
          <span className="topbar-nav-sep" aria-hidden="true" />
          <nav className="topbar-breadcrumb" aria-label="当前位置">
            <span className="topbar-crumb-module">
              {breadcrumb.moduleLabel}
            </span>
            {breadcrumb.sectionLabel ? (
              <>
                <span className="topbar-crumb-sep" aria-hidden="true">/</span>
                <span className="topbar-crumb-section">{breadcrumb.sectionLabel}</span>
              </>
            ) : null}
          </nav>
        </>
      ) : null}

      {cmdkRendered ? (
        <div
          className={`rwb-cmdk-backdrop${cmdkClosing ? ' is-closing' : ''}`}
          data-close-search=""
          aria-hidden="true"
        />
      ) : null}

      <div
        className={`search-popover rwb-cmdk-dialog${cmdkClosing ? ' is-closing' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label="命令面板与全局搜索"
        hidden={!cmdkRendered}
      >
        <div className="global-search rwb-cmdk-shell">
          <div className="rwb-cmdk-input-row">
            <label className="sr-only" htmlFor="global-search">{searchLabel}</label>
            <span className="rwb-cmdk-search-icon" aria-hidden="true">
              <ShellIcon name="search" />
            </span>
            <input
              ref={inputRef}
              id="global-search"
              data-global-search=""
              type="search"
              defaultValue={searchQuery}
              placeholder={searchPlaceholder}
              maxLength={searchResults.isClawNative ? 500 : undefined}
              autoComplete="off"
              role="combobox"
              aria-expanded={searchExpanded}
              aria-controls="global-search-results"
            />
            <button
              type="button"
              className="rwb-cmdk-esc-btn"
              data-close-search=""
              aria-label="关闭搜索"
              title="关闭 (ESC)"
            >
              <span>ESC</span>
            </button>
          </div>

          <div
            className="global-results rwb-cmdk-body"
            id="global-search-results"
            role="listbox"
            aria-label="搜索结果"
          >
            {searchResults.heading ? (
              <p className="rwb-cmdk-status">{searchResults.heading}</p>
            ) : null}
            {searchResults.pending ? (
              <p className="rwb-cmdk-status" role="status">正在搜索 Claw 正文…</p>
            ) : null}
            {searchResults.error ? (
              <p className="rwb-cmdk-status" role="status">
                {searchResults.error}{' '}
                <button type="button" className="text-button" data-retry-native-search="">
                  重试正文搜索
                </button>
              </p>
            ) : null}
            {!searchResults.pending && searchResults.unavailableCount > 0 ? (
              <p className="rwb-cmdk-status" role="status">
                部分历史未搜索：{searchResults.unavailableCount} 个会话格式暂不支持或原生不可见；当前结果不代表全部历史。
              </p>
            ) : null}
            {searchResults.hasMore ? (
              <p className="rwb-cmdk-status">结果可能不完整，请缩小关键词。</p>
            ) : null}

            {visibleRecent.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">最近访问</div>
                {visibleRecent.map((item) => (
                  <a
                    key={`recent:${item.href}`}
                    role="option"
                    href={item.href}
                    className="rwb-cmdk-item"
                    data-global-result="recent"
                    data-global-result-key={`recent:${item.href}`}
                    data-close-search=""
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name="history" />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>{item.label}</strong>
                    </span>
                    <span className="rwb-cmdk-item-tag">{item.group}</span>
                  </a>
                ))}
              </div>
            ) : null}

            {(assetHits.length > 0 || showDirectSymbolFallback || assetSearching) ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">
                  {assetSearching ? '正在检索资产标的…' : '资产标的直达'}
                </div>
                {assetHits.map((hit) => {
                  const href = buildAssetOverviewHref(hit.asset, hit.asset_type);
                  return (
                    <a
                      key={`asset:${hit.asset}`}
                      role="option"
                      href={href}
                      className="rwb-cmdk-item"
                      data-global-result="asset"
                      data-global-result-key={`asset:${hit.asset}`}
                      data-close-search=""
                    >
                      <span className="rwb-cmdk-item-icon" aria-hidden="true">
                        <ShellIcon name="navAssets" />
                      </span>
                      <span className="rwb-cmdk-item-main">
                        <strong>{hit.name}</strong>
                        <span className="rwb-cmdk-item-desc">{hit.asset}</span>
                      </span>
                      <span className="rwb-cmdk-item-tag">{assetTypeLabel(hit.asset_type)}</span>
                    </a>
                  );
                })}
                {showDirectSymbolFallback && directSymbol ? (
                  <a
                    key={`asset-direct:${directSymbol.symbol}`}
                    role="option"
                    href={buildAssetOverviewHref(directSymbol.symbol, directSymbol.assetType)}
                    className="rwb-cmdk-item"
                    data-global-result="asset"
                    data-global-result-key={`asset-direct:${directSymbol.symbol}`}
                    data-close-search=""
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name="navAssets" />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>直达标的 {directSymbol.symbol}</strong>
                      <span className="rwb-cmdk-item-desc">打开资产观察与行情研究页</span>
                    </span>
                    <span className="rwb-cmdk-item-tag">{assetTypeLabel(directSymbol.assetType)}</span>
                  </a>
                ) : null}
              </div>
            ) : null}

            {matchedCommands.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">{trimmedQuery ? '页面与功能' : '快速跳转'}</div>
                {matchedCommands.map((cmd) => (
                  <a
                    key={`cmd:${cmd.id}`}
                    role="option"
                    href={cmd.href}
                    className="rwb-cmdk-item"
                    data-global-result="command"
                    data-global-result-key={`cmd:${cmd.id}`}
                    data-close-search=""
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name={cmd.icon} />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>{cmd.label}</strong>
                    </span>
                    <span className="rwb-cmdk-item-tag">{cmd.group}</span>
                  </a>
                ))}
              </div>
            ) : null}

            {searchResults.sessions.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">研究会话</div>
                {searchResults.sessions.map((session) => (
                  <a
                    key={`session:${session.id}`}
                    role="option"
                    href={session.href}
                    className="rwb-cmdk-item"
                    data-global-result="session"
                    data-global-result-key={`session:${session.id}`}
                    data-session-id={session.id}
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name="chat" />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>{session.title}</strong>
                      {session.snippet ? (
                        <span className="native-search-snippet">{session.snippet}</span>
                      ) : null}
                    </span>
                    <span className="rwb-cmdk-item-tag">{session.pageLabel}</span>
                  </a>
                ))}
              </div>
            ) : null}

            {searchResults.capabilities.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">能力与工具</div>
                {searchResults.capabilities.map((cap) => {
                  const attrProps = { [cap.detailAttr]: cap.id };
                  return (
                    <button
                      key={`${cap.kind}:${cap.id}`}
                      type="button"
                      role="option"
                      className="rwb-cmdk-item"
                      data-global-result={cap.kind}
                      data-global-result-key={`${cap.kind}:${cap.id}`}
                      {...attrProps}
                    >
                      <span className="rwb-cmdk-item-icon" aria-hidden="true">
                        <ShellIcon name={cap.kind === 'skill' ? 'spark' : cap.kind === 'data' ? 'database' : 'plug'} />
                      </span>
                      <span className="rwb-cmdk-item-main">
                        <strong>{cap.name}</strong>
                        {cap.description ? <span className="rwb-cmdk-item-desc">{cap.description}</span> : null}
                      </span>
                      <span className="rwb-cmdk-item-tag">{cap.kind}</span>
                    </button>
                  );
                })}
              </div>
            ) : null}

            {!hasAnyResults && !searchResults.pending && !searchResults.error ? (
              <p className="rwb-cmdk-empty">{searchResults.emptyText || '未找到匹配的页面、会话或能力'}</p>
            ) : null}
          </div>

          <div className="rwb-cmdk-footer" aria-hidden="true">
            <span><kbd>↑↓</kbd> 选择</span>
            <span><kbd>↵</kbd> 打开</span>
            <span><kbd>ESC</kbd> 关闭</span>
          </div>
        </div>
      </div>

      <div className="topbar-right">
        {hasContextControl ? (
          <Button
            size="sm"
            variant="ghost"
            className="topbar-context-button"
            data-toggle-context=""
            aria-expanded={Boolean(contextOpen)}
          >
            <ShellIcon name="panel" />
            <span>研究空间</span>
          </Button>
        ) : null}
        {runtimeStatus ? (
          <a
            href="#/settings/model"
            className={`runtime-status ${runtimeStatus.tone}`}
            title={runtimeStatus.title}
          >
            <span className="tiny-dot" aria-hidden="true" />
            {runtimeStatus.label}
          </a>
        ) : null}
        <div className="navigation-footer rwb-topbar-footer">
          <a
            href="#/settings/general"
            className={`rwb-topbar-nav-btn rwb-topbar-settings-btn rail-link rail-settings${settingsActive ? ' is-active active' : ''}`}
            title="设置"
            aria-label="设置"
            aria-current={settingsActive ? 'page' : undefined}
          >
            <ShellIcon name="settings" />
          </a>
        </div>
      </div>
    </header>
  );
}
