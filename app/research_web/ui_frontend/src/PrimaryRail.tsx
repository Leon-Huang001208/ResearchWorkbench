import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { hasShellIcon, ShellIcon } from './icons';
import {
  PINNABLE_SHORTCUT_PRESETS,
  PREFS_CHANGE_EVENT,
  readAccountPreferences,
  resolveCurrentAccountId,
  togglePinnedFavorite,
  type PinnedFavoriteItem,
} from './device-prefs';

export interface RailLinkItem {
  href: string;
  title: string;
  glyph?: string;
  glyphName?: string;
  active: boolean;
}

export interface RailAccountSummary {
  username?: string;
  role?: string;
  primary?: boolean;
  mcp_readonly_enabled?: boolean;
}

export interface PrimaryRailProps {
  page: string;
  links: RailLinkItem[];
  account?: RailAccountSummary | null;
}

interface SubNavEntry {
  id: string;
  label: string;
  href: string;
  icon: string;
}

interface ModuleGroupDef {
  page: string;
  title: string;
  href: string;
  icon: string;
  items: SubNavEntry[];
}

const MODULE_GROUPS: ModuleGroupDef[] = [
  {
    page: 'fingpt',
    title: 'FinGPT',
    href: '#/fingpt?view=ask',
    icon: 'chat',
    items: [
      { id: 'ask', label: '新建研究', href: '#/fingpt?view=ask', icon: 'compose' },
    ],
  },
  {
    page: 'market',
    title: '市场',
    href: '#/market',
    icon: 'navMarket',
    items: [
      { id: 'dashboard', label: '市场全景', href: '#/market', icon: 'gauge' },
      { id: 'ranking', label: '综合排名', href: '#/market?view=ranking', icon: 'candles' },
      { id: 'sectors', label: '板块与情绪', href: '#/market?view=sectors', icon: 'network' },
    ],
  },
  {
    page: 'assets',
    title: '资产',
    href: '#/assets/search',
    icon: 'navAssets',
    items: [
      { id: 'search', label: '全市场看盘', href: '#/assets/search', icon: 'candles' },
    ],
  },
  {
    page: 'intel',
    title: '情报',
    href: '#/intel/discovery',
    icon: 'navIntel',
    items: [
      { id: 'discovery', label: '实时资讯', href: '#/intel/discovery', icon: 'radar' },
      { id: 'search', label: '研究洞察', href: '#/intel/search', icon: 'search' },
      { id: 'chain', label: '产业图谱', href: '#/intel/chain', icon: 'network' },
      { id: 'timeline', label: '财经日历', href: '#/intel/timeline', icon: 'calendarClock' },
    ],
  },
  {
    page: 'frameworks',
    title: '逻辑',
    href: '#/frameworks',
    icon: 'navLogic',
    items: [
      { id: 'pulse', label: '今日裁决', href: '#/frameworks', icon: 'radar' },
      { id: 'themes', label: '主线图谱', href: '#/frameworks/themes', icon: 'network' },
      { id: 'entities', label: '标的库', href: '#/frameworks/entities', icon: 'book' },
    ],
  },
  {
    page: 'simulation',
    title: '策略',
    href: '#/simulation/macro',
    icon: 'navStrategy',
    items: [
      { id: 'macro', label: '宏观与配置', href: '#/simulation/macro', icon: 'globe' },
      { id: 'cockpit', label: '框架与轮动', href: '#/simulation/cockpit', icon: 'shield' },
      { id: 'journal', label: '持仓与风控', href: '#/simulation/journal', icon: 'listChecks' },
      { id: 'etf', label: 'ETF 组合模拟', href: '#/simulation/etf', icon: 'pieChart' },
      { id: 'methods', label: '方法论', href: '#/simulation/methods', icon: 'book' },
    ],
  },
  {
    page: 'reports',
    title: '报告',
    href: '#/reports',
    icon: 'navReports',
    items: [
      { id: 'desk', label: '工作台', href: '#/reports', icon: 'document' },
      { id: 'workflows', label: '固定报告', href: '#/reports?view=workflows', icon: 'clock' },
      { id: 'library', label: '报告库', href: '#/reports?view=library', icon: 'folder' },
      { id: 'templates', label: '模板库', href: '#/reports?view=templates', icon: 'layers' },
    ],
  },
  {
    page: 'delivery',
    title: '成果',
    href: '#/delivery',
    icon: 'archive',
    items: [{ id: 'delivery', label: '成果交付中心', href: '#/delivery', icon: 'archive' }],
  },
  {
    page: 'topics',
    title: '专题',
    href: '#/topics',
    icon: 'navTopics',
    items: [
      { id: 'embeds', label: '研究看板', href: '#/topics', icon: 'layers' },
    ],
  },
  {
    page: 'skills',
    title: '能力',
    href: '#/skills',
    icon: 'navCapability',
    items: [
      { id: 'skill', label: '技能', href: '#/skills?kind=skill', icon: 'spark' },
      { id: 'connector', label: '连接器', href: '#/skills?kind=connector', icon: 'plug' },
    ],
  },
];

const CORE_BUSINESS_PAGES = new Set([
  'market',
  'assets',
  'intel',
  'frameworks',
  'simulation',
  'reports',
]);

const MANAGEMENT_GROUP: ModuleGroupDef = {
  page: 'settings',
  title: '管理中心',
  href: '#/settings/general',
  icon: 'settings',
  items: [
    { id: 'general', label: '管理概览', href: '#/settings/general', icon: 'slidersHorizontal' },
    { id: 'data', label: '数据源与质量', href: '#/settings/data', icon: 'database' },
    { id: 'channels', label: '通知渠道', href: '#/settings/channels', icon: 'send' },
    { id: 'operations', label: '运行与用量', href: '#/settings/operations', icon: 'gauge' },
    { id: 'model', label: '模型服务', href: '#/settings/model', icon: 'cpu' },
  ],
};

function resolveActiveModule(page: string, links: RailLinkItem[], currentHash = ''): string {
  const h = (currentHash || '').trim();
  if (/^#\/assets(?:\?.*&|\?)view=dossiers(?:&|$)/i.test(h)) return 'frameworks';
  if (/^#\/market\/?\?(?:[^#]*&)?view=(?:cockpit|macro)(?:&|$)/i.test(h)) return 'simulation';
  if (/^#\/assets\/(?:indexes|funds|bonds)(?:[/?#]|$)/i.test(h)) return 'assets';
  if (page === 'qa' || page === 'specialist') return 'fingpt';
  const activeLink = links.find((l) => l.active);
  if (activeLink) {
    const seg = activeLink.href.replace(/^#\/?/, '').split(/[/?]/)[0];
    const match = MODULE_GROUPS.find((g) => g.page === seg);
    if (match) return match.page;
  }
  if (page === 'aihot') return 'intel';
  if (MODULE_GROUPS.some((g) => g.page === page)) return page;
  if (page === 'settings' || page === 'account') {
    try {
      const saved =
        typeof window !== 'undefined' ? window.sessionStorage?.getItem('rwb.last_non_settings_hash') || '' : '';
      const savedSeg = saved.replace(/^#\/?/, '').split(/[/?]/)[0];
      if (savedSeg === 'aihot') return 'intel';
      if (MODULE_GROUPS.some((g) => g.page === savedSeg)) return savedSeg;
    } catch {
      /* ignore storage errors */
    }
    return '';
  }
  return 'market';
}

function isSubItemActive(item: SubNavEntry, currentHash: string, activeModule: string, groupPage: string): boolean {
  if (activeModule !== groupPage) return false;
  const h = (currentHash || '#/market').trim();
  if (item.href === '#/market') {
    return h === '#/market' || h === '#/market/' || h === '#/market?view=dashboard' || h === '';
  }
  if (item.href === '#/frameworks') {
    return h === '#/frameworks' || h === '#/frameworks/' || h === '#/frameworks/pulse' || h.startsWith('#/frameworks/pulse?');
  }
  if (item.href === '#/frameworks/themes') {
    return h === '#/frameworks/themes' || h.startsWith('#/frameworks/themes/') || h.startsWith('#/frameworks/themes?');
  }
  if (item.href === '#/frameworks/entities') {
    return h === '#/frameworks/entities' || h.startsWith('#/frameworks/entities/') || h.startsWith('#/frameworks/entities?');
  }
  if (item.href === '#/simulation/macro') {
    return /^#\/simulation\/?(?:\?|$)/.test(h) || h === '#/simulation/macro' || h.startsWith('#/simulation/macro?');
  }
  if (item.href === '#/simulation/cockpit') {
    return h === '#/simulation/cockpit' || h.startsWith('#/simulation/cockpit?');
  }
  if (item.href === '#/simulation/journal') {
    return h === '#/simulation/journal' || h.startsWith('#/simulation/journal?');
  }
  if (item.href === '#/simulation/etf') {
    return h === '#/simulation/etf' || h.startsWith('#/simulation/etf?');
  }
  if (item.href === '#/assets/search') {
    return h === '#/assets/search' || h.startsWith('#/assets/search?');
  }
  if (item.href === '#/assets') {
    return h === '#/assets' || h === '#/assets/' || h.startsWith('#/assets?tab=');
  }
  if (item.href === '#/reports') {
    return h === '#/reports' || h === '#/reports/' || h === '#/reports?view=desk';
  }
  if (item.href === '#/reports?view=workflows') {
    return h === item.href || h.startsWith('#/reports/') || /^#\/reports\?(q|status)=/.test(h);
  }
  if (item.href === '#/reports?view=library') {
    return /^#\/reports\?view=(library|local|team)$/.test(h);
  }
  if (item.href === '#/skills?kind=skill') {
    return h === '#/skills' || h.startsWith('#/skills?kind=skill');
  }
  return (
    h === item.href ||
    h.startsWith(`${item.href}?`) ||
    h.startsWith(`${item.href}&`) ||
    h.startsWith(`${item.href}/`)
  );
}

function normalizeRouteHash(raw: string): string {
  const trimmed = (raw || '').trim();
  if (!trimmed || trimmed === '#' || trimmed === '#/') return '#/market';
  return trimmed.startsWith('#') ? trimmed : `#${trimmed}`;
}

interface FlyoutState {
  kind: 'module';
  group: ModuleGroupDef;
  top: number;
  left: number;
  gliding: boolean;
  direction: 1 | -1 | 0;
  closing: boolean;
}

interface TooltipState {
  kind: 'tooltip';
  label: string;
  kbd?: string;
  top: number;
  left: number;
}

type DockOverlayState = FlyoutState | TooltipState | null;

export function PrimaryRail({ page, links, account = null }: PrimaryRailProps) {
  const [currentHash, setCurrentHash] = useState(() =>
    normalizeRouteHash(typeof window !== 'undefined' ? window.location?.hash || '' : ''),
  );
  const accountId = resolveCurrentAccountId(account?.username || undefined);
  const [pinnedFavorites, setPinnedFavorites] = useState<PinnedFavoriteItem[]>(() =>
    readAccountPreferences(accountId).pinnedFavorites,
  );
  const [pinManagerOpen, setPinManagerOpen] = useState(false);
  const [pinManagerPos, setPinManagerPos] = useState<{ top: number; left: number }>({ top: 120, left: 68 });
  const activeModule = resolveActiveModule(page, links, currentHash);
  const isManagementActive = page === 'settings' || page === 'account' || currentHash.startsWith('#/settings/');
  const [overlay, setOverlay] = useState<DockOverlayState>(null);
  const [flyoutHeight, setFlyoutHeight] = useState<number | null>(null);
  const closeTimerRef = useRef<number | null>(null);
  const unmountTimerRef = useRef<number | null>(null);
  const flyoutBodyRef = useRef<HTMLDivElement | null>(null);
  const pinManagerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setPinnedFavorites(readAccountPreferences(accountId).pinnedFavorites);
    if (typeof window === 'undefined') return;
    const syncPrefs = () => setPinnedFavorites(readAccountPreferences(accountId).pinnedFavorites);
    window.addEventListener(PREFS_CHANGE_EVENT, syncPrefs);
    return () => window.removeEventListener(PREFS_CHANGE_EVENT, syncPrefs);
  }, [accountId]);

  useEffect(() => {
    if (!pinManagerOpen || typeof window === 'undefined') return;
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null;
      if (pinManagerRef.current?.contains(target) || target?.closest?.('[data-rail-pin-toggle]')) return;
      setPinManagerOpen(false);
    };
    window.addEventListener('mousedown', onPointerDown);
    return () => window.removeEventListener('mousedown', onPointerDown);
  }, [pinManagerOpen]);

  const handleTogglePin = useCallback(
    (item: Omit<PinnedFavoriteItem, 'pinnedAt'>) => {
      const result = togglePinnedFavorite(item, accountId);
      setPinnedFavorites(result.favorites);
    },
    [accountId],
  );

  const isHrefPinned = useCallback(
    (href: string) => pinnedFavorites.some((fav) => fav.href === href),
    [pinnedFavorites],
  );

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null && typeof window !== 'undefined' && typeof window.clearTimeout === 'function') {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
    if (unmountTimerRef.current !== null && typeof window !== 'undefined' && typeof window.clearTimeout === 'function') {
      window.clearTimeout(unmountTimerRef.current);
      unmountTimerRef.current = null;
    }
  }, []);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    if (typeof window === 'undefined' || typeof window.setTimeout !== 'function') {
      setOverlay(null);
      return;
    }
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      setOverlay((prev) => {
        if (!prev) return null;
        if (prev.kind === 'module') {
          if (
            typeof window !== 'undefined' &&
            typeof window.matchMedia === 'function' &&
            (window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
              document.documentElement?.dataset?.motion === 'reduced')
          ) {
            return null;
          }
          unmountTimerRef.current = window.setTimeout(() => {
            unmountTimerRef.current = null;
            setOverlay(null);
            setFlyoutHeight(null);
          }, 135);
          return { ...prev, closing: true };
        }
        return null;
      });
    }, 150);
  }, [clearCloseTimer]);

  const closeImmediately = useCallback(() => {
    clearCloseTimer();
    setOverlay(null);
    setFlyoutHeight(null);
  }, [clearCloseTimer]);

  useEffect(() => {
    const syncHash = () => {
      setCurrentHash(normalizeRouteHash(typeof window !== 'undefined' ? window.location?.hash || '' : ''));
      clearCloseTimer();
      setOverlay(null);
      setFlyoutHeight(null);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        clearCloseTimer();
        setOverlay(null);
        setFlyoutHeight(null);
        setPinManagerOpen(false);
      }
    };
    syncHash();
    window?.addEventListener?.('hashchange', syncHash);
    window?.addEventListener?.('keydown', onKeyDown);
    return () => {
      clearCloseTimer();
      window?.removeEventListener?.('hashchange', syncHash);
      window?.removeEventListener?.('keydown', onKeyDown);
    };
  }, [clearCloseTimer]);

  const flyoutPageKey = overlay?.kind === 'module' ? overlay.group.page : null;
  useLayoutEffect(() => {
    if (!flyoutPageKey || !flyoutBodyRef.current) return;
    const nextHeight = flyoutBodyRef.current.offsetHeight;
    if (nextHeight > 0) {
      setFlyoutHeight(nextHeight);
    }
  }, [flyoutPageKey]);

  const openModuleFlyout = useCallback(
    (group: ModuleGroupDef, el: HTMLElement) => {
      clearCloseTimer();
      const rect = el.getBoundingClientRect();
      const railRect = el.closest('.rwb-icon-dock')?.getBoundingClientRect();
      const estimatedHeight = 46 + group.items.length * 34;
      const maxTop = Math.max(12, window.innerHeight - estimatedHeight - 16);
      const top = Math.max(12, Math.min(Math.round(rect.top), maxTop));
      const anchorRight = railRect ? railRect.right : rect.right;
      setOverlay((prev) => {
        const nextLeft = Math.round(anchorRight + 8);
        if (prev?.kind === 'module') {
          if (prev.group.page === group.page && prev.top === top && prev.left === nextLeft && !prev.closing) {
            return prev;
          }
          const prevIdx = MODULE_GROUPS.findIndex((g) => g.page === prev.group.page);
          const nextIdx = MODULE_GROUPS.findIndex((g) => g.page === group.page);
          const direction: 1 | -1 | 0 = nextIdx > prevIdx ? 1 : nextIdx < prevIdx ? -1 : 0;
          return {
            kind: 'module',
            group,
            top,
            left: nextLeft,
            gliding: true,
            direction,
            closing: false,
          };
        }
        return {
          kind: 'module',
          group,
          top,
          left: nextLeft,
          gliding: false,
          direction: 0,
          closing: false,
        };
      });
    },
    [clearCloseTimer],
  );

  const openSimpleTooltip = useCallback(
    (label: string, el: HTMLElement, kbd?: string) => {
      clearCloseTimer();
      const rect = el.getBoundingClientRect();
      const railRect = el.closest('.rwb-icon-dock')?.getBoundingClientRect();
      const anchorRight = railRect ? railRect.right : rect.right;
      setOverlay({
        kind: 'tooltip',
        label,
        kbd,
        top: Math.round(rect.top + rect.height / 2),
        left: Math.round(anchorRight + 8),
      });
    },
    [clearCloseTimer],
  );

  const hoveredModulePage = overlay?.kind === 'module' ? overlay.group.page : null;

  return (
    <nav className="primary-rail rwb-icon-dock" aria-label="产品主导航">
      <div className="rwb-dock-top">
        <a
          className="rail-brand rwb-dock-brand"
          href="#/market"
          aria-label="Research Workbench 首页"
          onMouseEnter={(e) => openSimpleTooltip('Research Workbench', e.currentTarget)}
          onMouseLeave={scheduleClose}
          onClick={closeImmediately}
        >
          <span className="brand-mark" aria-hidden="true">
            <img src="/static/assets/brand/brand-mark.png" alt="" width={108} height={120} />
          </span>
          <span className="brand-name">Research</span>
        </a>
        <button
          type="button"
          className="icon-button rail-mobile-close"
          data-toggle-sidebar=""
          aria-label="关闭导航"
        >
          ×
        </button>
      </div>

      <div className="rwb-dock-utility">
        <button
          type="button"
          className="search-trigger rwb-dock-icon-btn"
          data-toggle-search=""
          aria-label="搜索会话与能力"
          onMouseEnter={(e) => openSimpleTooltip('搜索', e.currentTarget, '⌘K')}
          onMouseLeave={scheduleClose}
          onClick={closeImmediately}
        >
          <ShellIcon name="search" />
        </button>
      </div>

      <div className="rwb-dock-sep" aria-hidden="true" />

      <div className="primary-nav rwb-dock-modules">
        {MODULE_GROUPS.map((group) => {
          const isCurrent = activeModule === group.page;
          const isHovered = hoveredModulePage === group.page;
          const hasFlyout = group.items.length > 1;
          const iconName = hasShellIcon(group.icon) ? group.icon : 'document';
          const railTier = CORE_BUSINESS_PAGES.has(group.page)
            ? 'business'
            : group.page === 'skills'
              ? 'capabilities'
              : 'extended';
          return (
            <a
              key={group.page}
              href={group.href}
              data-rail-tier={railTier}
              className={`rwb-dock-module-btn ${isCurrent ? 'is-active' : ''} ${isHovered ? 'is-hovered' : ''}`.trim()}
              aria-label={group.title}
              aria-current={isCurrent ? 'page' : undefined}
              aria-expanded={hasFlyout ? isHovered : undefined}
              onMouseEnter={(e) => (hasFlyout ? openModuleFlyout(group, e.currentTarget) : openSimpleTooltip(group.title, e.currentTarget))}
              onMouseLeave={scheduleClose}
              onFocus={(e) => (hasFlyout ? openModuleFlyout(group, e.currentTarget) : openSimpleTooltip(group.title, e.currentTarget))}
              onClick={closeImmediately}
            >
              <span className="rwb-dock-module-glyph" aria-hidden="true">
                <ShellIcon name={iconName} />
              </span>
            </a>
          );
        })}

        <div className="rwb-dock-tier-sep" aria-hidden="true" />

        <a
          href={MANAGEMENT_GROUP.href}
          data-rail-tier="management"
          data-rail-management-entry=""
          className={`rwb-dock-module-btn ${isManagementActive ? 'is-active' : ''} ${hoveredModulePage === MANAGEMENT_GROUP.page ? 'is-hovered' : ''}`.trim()}
          aria-label={MANAGEMENT_GROUP.title}
          aria-current={isManagementActive ? 'page' : undefined}
          aria-expanded={hoveredModulePage === MANAGEMENT_GROUP.page}
          onMouseEnter={(e) => openModuleFlyout(MANAGEMENT_GROUP, e.currentTarget)}
          onMouseLeave={scheduleClose}
          onFocus={(e) => openModuleFlyout(MANAGEMENT_GROUP, e.currentTarget)}
          onClick={closeImmediately}
        >
          <span className="rwb-dock-module-glyph" aria-hidden="true">
            <ShellIcon name={MANAGEMENT_GROUP.icon} />
          </span>
        </a>

        <div className="rwb-dock-tier-sep" aria-hidden="true" />

        <div className="rwb-dock-favorites" data-rail-favorites="" aria-label="已固定常用项">
          {pinnedFavorites.map((fav) => {
            const favIcon = fav.icon && hasShellIcon(fav.icon) ? fav.icon : 'pin';
            const favActive = currentHash === fav.href;
            return (
              <a
                key={fav.id}
                href={fav.href}
                data-rail-favorite={fav.id}
                className={`rwb-dock-fav-btn${favActive ? ' is-active' : ''}`}
                aria-label={`已固定：${fav.label}`}
                aria-current={favActive ? 'page' : undefined}
                onMouseEnter={(e) => openSimpleTooltip(`固定 · ${fav.label}`, e.currentTarget)}
                onMouseLeave={scheduleClose}
                onClick={closeImmediately}
              >
                <ShellIcon name={favIcon} />
              </a>
            );
          })}
          <button
            type="button"
            className={`rwb-dock-fav-btn${pinManagerOpen ? ' is-active' : ''}`}
            data-rail-pin-toggle=""
            aria-label="管理固定常用项"
            aria-haspopup="dialog"
            aria-expanded={pinManagerOpen}
            onMouseEnter={(e) => openSimpleTooltip('固定常用项', e.currentTarget)}
            onMouseLeave={scheduleClose}
            onClick={(e) => {
              closeImmediately();
              const rect = e.currentTarget.getBoundingClientRect();
              const railRect = e.currentTarget.closest('.rwb-icon-dock')?.getBoundingClientRect();
              const left = Math.round((railRect ? railRect.right : rect.right) + 8);
              const top = Math.max(12, Math.min(Math.round(rect.top - 120), Math.max(12, window.innerHeight - 380)));
              setPinManagerPos({ top, left });
              setPinManagerOpen((prev) => !prev);
            }}
          >
            <ShellIcon name="pin" />
          </button>
        </div>
      </div>

      {overlay && typeof document !== 'undefined'
        ? createPortal(
            overlay.kind === 'module' ? (
              <div
                key="rwb-dock-flyout"
                className={`rwb-dock-flyout${overlay.gliding ? ' is-gliding' : ''}${overlay.closing ? ' is-closing' : ''}`}
                role="menu"
                aria-label={`${overlay.group.title}子功能`}
                style={{ top: 0, left: `${overlay.left}px`, transform: `translate3d(0, ${overlay.top}px, 0)` }}
                onMouseEnter={() => {
                  clearCloseTimer();
                  setOverlay((prev) => (prev?.kind === 'module' && prev.closing ? { ...prev, closing: false } : prev));
                }}
                onMouseLeave={scheduleClose}
              >
                <div className={`rwb-dock-flyout-surface${overlay.closing ? ' is-closing' : ''}`}>
                  <div
                    className={`rwb-dock-flyout-viewport${overlay.gliding ? ' is-gliding' : ''}`}
                    style={flyoutHeight !== null ? { height: `${flyoutHeight}px` } : undefined}
                  >
                    <div
                      ref={flyoutBodyRef}
                      key={overlay.group.page}
                      className={`rwb-dock-flyout-body${overlay.gliding ? (overlay.direction >= 0 ? ' is-shift-down' : ' is-shift-up') : ''}`}
                    >
                      <div className="rwb-dock-flyout-head">
                        <span className="rwb-dock-flyout-head-icon" aria-hidden="true">
                          <ShellIcon name={overlay.group.icon} />
                        </span>
                        <span className="rwb-dock-flyout-title">{overlay.group.title}</span>
                      </div>
                      <div className="rwb-dock-flyout-list">
                        {overlay.group.items.map((item) => {
                          const active =
                            overlay.group.page === 'settings'
                              ? currentHash === item.href
                              : isSubItemActive(item, currentHash, activeModule, overlay.group.page);
                          const pinned = isHrefPinned(item.href);
                          const category =
                            overlay.group.page === 'settings'
                              ? 'management'
                              : overlay.group.page === 'skills'
                                ? 'capability'
                                : 'business';
                          return (
                            <div key={item.href} className="rwb-dock-flyout-row">
                              <a
                                href={item.href}
                                role="menuitem"
                                className={`rwb-dock-flyout-item ${active ? 'active' : ''}`.trim()}
                                aria-current={active ? 'page' : undefined}
                                onClick={closeImmediately}
                              >
                                <span className="rwb-dock-flyout-label">{item.label}</span>
                              </a>
                              <button
                                type="button"
                                className={`rwb-dock-pin-inline-btn${pinned ? ' is-pinned' : ''}`}
                                data-pin-shortcut={`${overlay.group.page}:${item.id}`}
                                aria-label={pinned ? `取消固定 ${item.label}` : `固定 ${item.label}`}
                                aria-pressed={pinned}
                                title={pinned ? '取消固定' : '固定到侧栏'}
                                onClick={() =>
                                  handleTogglePin({
                                    id: `${overlay.group.page}-${item.id}`,
                                    label: item.label,
                                    href: item.href,
                                    icon: item.icon,
                                    category,
                                  })
                                }
                              >
                                <ShellIcon name="pin" />
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <div
                className="rwb-dock-tooltip"
                role="tooltip"
                style={{ top: `${overlay.top}px`, left: `${overlay.left}px` }}
              >
                <span>{overlay.label}</span>
                {overlay.kbd ? <span className="rwb-dock-tooltip-kbd">{overlay.kbd}</span> : null}
              </div>
            ),
            document.body,
          )
        : null}

      {pinManagerOpen && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={pinManagerRef}
              className="rwb-pin-manager-popover"
              role="dialog"
              aria-label="固定常用项"
              data-rail-pin-manager=""
              style={{ top: `${pinManagerPos.top}px`, left: `${pinManagerPos.left}px` }}
            >
              <div className="rwb-pin-manager-head">
                <span className="rwb-pin-manager-title">固定常用视图（账号同步）</span>
                <button
                  type="button"
                  className="rwb-dock-pin-inline-btn is-pinned"
                  aria-label="关闭固定常用项"
                  onClick={() => setPinManagerOpen(false)}
                >
                  <ShellIcon name="close" />
                </button>
              </div>
              <div className="rwb-pin-manager-list">
                {PINNABLE_SHORTCUT_PRESETS.map((preset) => {
                  const pinned = isHrefPinned(preset.href);
                  const iconName = preset.icon && hasShellIcon(preset.icon) ? preset.icon : 'pin';
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      className="rwb-pin-manager-item"
                      data-pin-preset={preset.id}
                      aria-pressed={pinned}
                      onClick={() => handleTogglePin(preset)}
                    >
                      <span className="rwb-pin-manager-item-left">
                        <ShellIcon name={iconName} />
                        <span>{preset.label}</span>
                      </span>
                      <span>{pinned ? '已固定' : '固定'}</span>
                    </button>
                  );
                })}
              </div>
            </div>,
            document.body,
          )
        : null}
    </nav>
  );
}
