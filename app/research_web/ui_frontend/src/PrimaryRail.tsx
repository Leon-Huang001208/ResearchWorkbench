import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { hasShellIcon, ShellIcon } from './icons';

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
    page: 'market',
    title: '市场',
    href: '#/market',
    icon: 'navMarket',
    items: [
      { id: 'dashboard', label: '综合总览', href: '#/market', icon: 'gauge' },
      { id: 'overview', label: '行情分析', href: '#/market?view=overview', icon: 'candles' },
      { id: 'quotes', label: '沪深北行情', href: '#/market?view=quotes', icon: 'globe' },
      { id: 'sectors', label: '板块与资金', href: '#/market?view=sectors', icon: 'network' },
      { id: 'calendar', label: '财经日历', href: '#/market?view=calendar', icon: 'calendarClock' },
      { id: 'workbench', label: '研究工作台', href: '#/market?view=workbench', icon: 'slidersHorizontal' },
    ],
  },
  {
    page: 'assets',
    title: '资产',
    href: '#/assets',
    icon: 'navAssets',
    items: [
      { id: 'assets', label: '个股', href: '#/assets', icon: 'candles' },
      { id: 'indexes', label: '指数', href: '#/assets/indexes', icon: 'gauge' },
      { id: 'funds', label: '基金', href: '#/assets/funds', icon: 'pieChart' },
      { id: 'bonds', label: '债券', href: '#/assets/bonds', icon: 'document' },
      { id: 'dossiers', label: '研究档案', href: '#/assets?view=dossiers', icon: 'book' },
    ],
  },
  {
    page: 'intel',
    title: '情报',
    href: '#/intel/discovery',
    icon: 'navIntel',
    items: [
      { id: 'discovery', label: '今日发现', href: '#/intel/discovery', icon: 'radar' },
      { id: 'signals', label: '机会与风险', href: '#/intel/signals', icon: 'flame' },
      { id: 'search', label: '主题检索', href: '#/intel/search', icon: 'search' },
      { id: 'timeline', label: '事件时间线', href: '#/intel/timeline', icon: 'calendarClock' },
      { id: 'aihot', label: 'AI 资讯', href: '#/aihot/daily', icon: 'newspaper' },
    ],
  },
  {
    page: 'frameworks',
    title: '逻辑',
    href: '#/frameworks',
    icon: 'navLogic',
    items: [{ id: 'frameworks', label: '研究框架', href: '#/frameworks', icon: 'network' }],
  },
  {
    page: 'simulation',
    title: '策略',
    href: '#/simulation/etf',
    icon: 'navStrategy',
    items: [
      { id: 'etf', label: 'ETF 模拟', href: '#/simulation/etf', icon: 'flask' },
      { id: 'strategies', label: '策略验证', href: '#/simulation/strategies', icon: 'slidersHorizontal' },
      { id: 'events', label: '事件与日历研究', href: '#/simulation/events', icon: 'calendarClock' },
      { id: 'scores', label: '六维评分', href: '#/simulation/scores', icon: 'gauge' },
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
      { id: 'plugin', label: '插件', href: '#/skills?kind=plugin', icon: 'grid' },
    ],
  },
];

function resolveActiveModule(page: string, links: RailLinkItem[]): string {
  const activeLink = links.find((l) => l.active);
  if (activeLink) {
    const match = MODULE_GROUPS.find((g) => activeLink.href.startsWith(g.href.split('?')[0]));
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
  if (item.href === '#/assets') {
    return h === '#/assets' || h === '#/assets/';
  }
  if (item.href === '#/skills?kind=skill') {
    return h === '#/skills' || h.startsWith('#/skills?kind=skill');
  }
  return h === item.href || h.startsWith(`${item.href}&`) || h.startsWith(`${item.href}/`);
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
}

interface TooltipState {
  kind: 'tooltip';
  label: string;
  kbd?: string;
  top: number;
  left: number;
}

type DockOverlayState = FlyoutState | TooltipState | null;

function RailLink({
  href,
  title,
  glyphName,
  glyph,
  active,
  extra = '',
  onHoverEnter,
  onHoverLeave,
  onClick,
}: RailLinkItem & {
  extra?: string;
  onHoverEnter?: (el: HTMLElement) => void;
  onHoverLeave?: () => void;
  onClick?: () => void;
}) {
  const iconName =
    glyphName && hasShellIcon(glyphName)
      ? glyphName
      : glyph && hasShellIcon(glyph)
        ? glyph
        : 'document';
  return (
    <a
      href={href}
      className={`rail-link ${extra} ${active ? 'active' : ''}`.trim()}
      aria-label={title}
      aria-current={active ? 'page' : undefined}
      onMouseEnter={(e) => onHoverEnter?.(e.currentTarget)}
      onMouseLeave={() => onHoverLeave?.()}
      onFocus={(e) => onHoverEnter?.(e.currentTarget)}
      onBlur={() => onHoverLeave?.()}
      onClick={() => onClick?.()}
    >
      <span className="rail-icon" aria-hidden="true">
        <ShellIcon name={iconName} />
      </span>
      <span className="rail-label">{title}</span>
    </a>
  );
}

export function PrimaryRail({ page, links }: PrimaryRailProps) {
  const activeModule = resolveActiveModule(page, links);
  const [currentHash, setCurrentHash] = useState(() =>
    normalizeRouteHash(typeof window !== 'undefined' ? window.location?.hash || '' : ''),
  );
  const [overlay, setOverlay] = useState<DockOverlayState>(null);
  const closeTimerRef = useRef<number | null>(null);

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      setOverlay(null);
      closeTimerRef.current = null;
    }, 150);
  }, [clearCloseTimer]);

  const closeImmediately = useCallback(() => {
    clearCloseTimer();
    setOverlay(null);
  }, [clearCloseTimer]);

  useEffect(() => {
    const syncHash = () => {
      setCurrentHash(normalizeRouteHash(typeof window !== 'undefined' ? window.location?.hash || '' : ''));
      setOverlay(null);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOverlay(null);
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

  const openModuleFlyout = useCallback(
    (group: ModuleGroupDef, el: HTMLElement) => {
      clearCloseTimer();
      const rect = el.getBoundingClientRect();
      const estimatedHeight = 52 + group.items.length * 36;
      const maxTop = Math.max(12, window.innerHeight - estimatedHeight - 16);
      const top = Math.max(12, Math.min(rect.top - 8, maxTop));
      setOverlay({
        kind: 'module',
        group,
        top,
        left: rect.right + 12,
      });
    },
    [clearCloseTimer],
  );

  const openSimpleTooltip = useCallback(
    (label: string, el: HTMLElement, kbd?: string) => {
      clearCloseTimer();
      const rect = el.getBoundingClientRect();
      setOverlay({
        kind: 'tooltip',
        label,
        kbd,
        top: rect.top + rect.height / 2,
        left: rect.right + 12,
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
          const iconName = hasShellIcon(group.icon) ? group.icon : 'document';
          return (
            <a
              key={group.page}
              href={group.href}
              className={`rwb-dock-module-btn ${isCurrent ? 'is-active' : ''} ${isHovered ? 'is-hovered' : ''}`.trim()}
              aria-label={group.title}
              aria-current={isCurrent ? 'page' : undefined}
              aria-expanded={isHovered}
              onMouseEnter={(e) => openModuleFlyout(group, e.currentTarget)}
              onMouseLeave={scheduleClose}
              onFocus={(e) => openModuleFlyout(group, e.currentTarget)}
              onClick={closeImmediately}
            >
              <span className="rwb-dock-module-glyph" aria-hidden="true">
                <ShellIcon name={iconName} />
              </span>
            </a>
          );
        })}
      </div>

      <div className="navigation-footer rwb-dock-footer">
        <RailLink
          href="#/settings/general"
          extra="rail-settings"
          title="设置"
          glyphName="settings"
          active={page === 'settings' || page === 'account'}
          onHoverEnter={(el) => openSimpleTooltip('设置', el)}
          onHoverLeave={scheduleClose}
          onClick={closeImmediately}
        />
      </div>

      {overlay && typeof document !== 'undefined'
        ? createPortal(
            overlay.kind === 'module' ? (
              <div
                className="rwb-dock-flyout"
                role="menu"
                aria-label={`${overlay.group.title}子功能`}
                style={{ top: `${overlay.top}px`, left: `${overlay.left}px` }}
                onMouseEnter={clearCloseTimer}
                onMouseLeave={scheduleClose}
              >
                <div className="rwb-dock-flyout-head">
                  <span className="rwb-dock-flyout-head-icon" aria-hidden="true">
                    <ShellIcon name={overlay.group.icon} />
                  </span>
                  <span className="rwb-dock-flyout-title">{overlay.group.title}</span>
                  <span className="rwb-dock-flyout-count">{overlay.group.items.length}</span>
                </div>
                <div className="rwb-dock-flyout-list">
                  {overlay.group.items.map((item) => {
                    const active = isSubItemActive(item, currentHash, activeModule, overlay.group.page);
                    return (
                      <a
                        key={item.href}
                        href={item.href}
                        role="menuitem"
                        className={`rwb-dock-flyout-item ${active ? 'active' : ''}`.trim()}
                        aria-current={active ? 'page' : undefined}
                        onClick={closeImmediately}
                      >
                        <span className="rwb-dock-flyout-label">{item.label}</span>
                        {active ? <span className="rwb-dock-flyout-dot" aria-hidden="true" /> : null}
                      </a>
                    );
                  })}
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
    </nav>
  );
}
