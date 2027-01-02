import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { rsiStages } from './rsi-navigation';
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
  moduleItems?: Record<string, SubNavEntry[]>;
  activeView?: string;
  reportWorkflowsAllowed?: boolean;
  account?: RailAccountSummary | null;
}

interface SubNavEntry {
  id: string;
  label: string;
  href: string;
  icon?: string;
  active?: boolean;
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
      { id: 'rsi-workbench', label: '策略研究', href: '#/fingpt?view=projects&rsi=evidence', icon: 'chart' },
    ],
  },
  {
    page: 'institute',
    title: '研究所',
    href: '#/institute',
    icon: 'robot',
    items: [
      { id: 'dashboard', label: '总览', href: '#/institute?section=dashboard', icon: 'gauge' },
      { id: 'chat', label: '团队对话', href: '#/institute?section=chat', icon: 'chat' },
      { id: 'tasks', label: '任务工单', href: '#/institute?section=tasks', icon: 'listChecks' },
      { id: 'projects', label: '研究项目', href: '#/institute?section=projects', icon: 'folder' },
      { id: 'org', label: '组织架构', href: '#/institute?section=org', icon: 'network' },
      { id: 'agents', label: '研究员', href: '#/institute?section=agents', icon: 'robot' },
      { id: 'skills', label: '技能池', href: '#/institute?section=skills', icon: 'spark' },
    ],
  },
  {
    page: 'overview',
    title: '总览',
    href: '#/overview',
    icon: 'calendarClock',
    items: [{ id: 'overview', label: '总览', href: '#/overview', icon: 'calendarClock' }],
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
      { id: 'search', label: '全市场看盘', href: '#/assets/search', icon: 'search' },
      { id: 'assets', label: '自选终端', href: '#/assets', icon: 'candles' },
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
      { id: 'reports', label: '报告', href: '#/reports', icon: 'navReports' },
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

function resolveActiveModule(page: string, links: RailLinkItem[], currentHash = ''): string {
  const h = (currentHash || '').trim();
  if (/^#\/assets(?:\?.*&|\?)view=dossiers(?:&|$)/i.test(h)) return 'frameworks';
  if (/^#\/market\/?\?(?:[^#]*&)?view=(?:cockpit|macro)(?:&|$)/i.test(h)) return 'simulation';
  if (page === 'qa' || page === 'specialist') return 'fingpt';
  if (page === 'today') return 'today';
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

function isSubItemActive(item: SubNavEntry, currentHash: string, activeModule: string, groupPage: string, activeView?: string): boolean {
  if (activeModule !== groupPage) return false;
  if (item.active !== undefined) return item.active;
  const h = (currentHash || '#/market').trim();
  if (groupPage === 'market') {
    const view = new URLSearchParams(h.split('?')[1]).get('view');
    return item.id === (view === 'ranking' || view === 'sectors' ? view : 'dashboard');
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
    return h === '#/assets' || h === '#/assets/' || h.startsWith('#/assets?');
  }
  if (groupPage === 'reports' || groupPage === 'fingpt') {
    if (groupPage === 'reports') return item.id === 'reports';
    const [, query] = h.split('?');
    const params = new URLSearchParams(query);
    const view = activeView ?? params.get('view');
    const stage = params.get('rsi') || '';
    return item.id === (view === 'projects' && Object.hasOwn(rsiStages, stage) ? 'rsi-workbench' : 'ask');
  }
  if (groupPage === 'institute') {
    const section = new URLSearchParams(h.split('?')[1] || '').get('section') || 'dashboard';
    return item.id === section;
  }
  if (groupPage === 'skills') {
    const params = new URLSearchParams(h.split('?')[1]);
    const kind = params.get('kind') || '';
    const view = params.get('view') || '';
    if (['connector', 'tool', 'data'].includes(kind) || ['market', 'connections'].includes(view)) {
      return item.id === 'connector';
    }
    return item.id === 'skill';
  }
  return (
    h === item.href ||
    h.startsWith(`${item.href}?`) ||
    h.startsWith(`${item.href}&`) ||
    h.startsWith(`${item.href}/`)
  );
}

function focusableFlyoutLinks(root: HTMLElement | null): HTMLAnchorElement[] {
  if (!root) return [];
  return Array.from(root.querySelectorAll<HTMLAnchorElement>('a[href]')).filter((link) => {
    if (link.closest('[hidden], [inert], [aria-hidden="true"], [aria-disabled="true"], [disabled]')) return false;
    if (link.hasAttribute('tabindex') && link.tabIndex < 0) return false;
    if (typeof link.checkVisibility === 'function') return link.checkVisibility({ visibilityProperty: true });
    return typeof link.getClientRects !== 'function' || link.getClientRects().length > 0;
  });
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

export function PrimaryRail({ page, links, moduleItems, activeView, account, reportWorkflowsAllowed }: PrimaryRailProps) {
  const [currentHash, setCurrentHash] = useState(() =>
    normalizeRouteHash(typeof window !== 'undefined' ? window.location?.hash || '' : ''),
  );
  const activeModule = resolveActiveModule(page, links, currentHash);
  const reportsAllowed = reportWorkflowsAllowed ?? (!account || (account.role === 'admin' && account.primary === true));
  const groups = MODULE_GROUPS.map((group) => {
    const items = moduleItems?.[group.page] ?? group.items;
    if (group.page !== 'reports') return { ...group, items };
    const href = reportsAllowed
      ? (links.find((link) => link.href.startsWith('#/reports'))?.href ?? group.href)
      : '#/reports?view=local';
    return {
      ...group,
      href,
      items: [{ id: 'reports', label: '报告', href, icon: 'navReports' }],
    };
  });
  const [overlay, setOverlay] = useState<DockOverlayState>(null);
  const [flyoutHeight, setFlyoutHeight] = useState<number | null>(null);
  const closeTimerRef = useRef<number | null>(null);
  const unmountTimerRef = useRef<number | null>(null);
  const triggerRef = useRef<HTMLAnchorElement | null>(null);
  const flyoutBodyRef = useRef<HTMLDivElement | null>(null);
  const touchRef = useRef(false);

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
      if (flyoutBodyRef.current?.contains(document.activeElement)) return;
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
        if (flyoutBodyRef.current?.contains(document.activeElement)) triggerRef.current?.focus();
        clearCloseTimer();
        setOverlay(null);
        setFlyoutHeight(null);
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

  useEffect(() => {
    if (!overlay) return;
    const dismissOutside = (event: Event) => {
      const target = event.target as Element | null;
      if (!target?.closest?.('.rwb-icon-dock, .rwb-dock-flyout')) closeImmediately();
    };
    document.addEventListener('pointerdown', dismissOutside);
    document.addEventListener('focusin', dismissOutside);
    return () => {
      document.removeEventListener('pointerdown', dismissOutside);
      document.removeEventListener('focusin', dismissOutside);
    };
  }, [overlay, closeImmediately]);

  const flyoutPageKey = overlay?.kind === 'module' ? overlay.group.page : null;
  const flyoutItems = groups.find((group) => group.page === flyoutPageKey)?.items ?? [];
  useLayoutEffect(() => {
    if (!flyoutPageKey || !flyoutBodyRef.current) return;
    const rectHeight = flyoutBodyRef.current.getBoundingClientRect?.().height ?? 0;
    const nextHeight = Math.ceil(rectHeight || flyoutBodyRef.current.offsetHeight);
    if (nextHeight > 0) {
      setFlyoutHeight(nextHeight);
      const maxTop = Math.max(12, window.innerHeight - nextHeight - 16);
      setOverlay((prev) => prev?.kind === 'module' && prev.top > maxTop ? { ...prev, top: maxTop } : prev);
    }
  }, [flyoutPageKey]);

  const openModuleFlyout = useCallback(
    (group: ModuleGroupDef, el: HTMLAnchorElement) => {
      triggerRef.current = el;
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
        {groups.map((group) => {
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
              aria-haspopup={hasFlyout ? 'menu' : undefined}
              onPointerDown={(event) => { touchRef.current = event.pointerType === 'touch'; }}
              onMouseEnter={(e) => (hasFlyout ? openModuleFlyout(group, e.currentTarget) : openSimpleTooltip(group.title, e.currentTarget))}
              onMouseLeave={scheduleClose}
              onFocus={(e) => (hasFlyout ? openModuleFlyout(group, e.currentTarget) : openSimpleTooltip(group.title, e.currentTarget))}
              onKeyDown={(event) => {
                if (!hasFlyout || !['ArrowRight', 'ArrowDown'].includes(event.key)) return;
                event.preventDefault();
                openModuleFlyout(group, event.currentTarget);
                window.requestAnimationFrame(() => focusableFlyoutLinks(flyoutBodyRef.current)[0]?.focus());
              }}
              onClick={(event) => {
                if (hasFlyout && event.detail !== 0 && (touchRef.current || window.matchMedia?.('(hover: none)').matches)) {
                  event.preventDefault();
                  openModuleFlyout(group, event.currentTarget);
                  return;
                }
                closeImmediately();
              }}
            >
              <span className="rwb-dock-module-glyph" aria-hidden="true">
                <ShellIcon name={iconName} />
              </span>
            </a>
          );
        })}
      </div>

      {overlay && typeof document !== 'undefined'
        ? createPortal(
            overlay.kind === 'module' ? (
              <div
                key="rwb-dock-flyout"
                className={`rwb-dock-flyout${overlay.gliding ? ' is-gliding' : ''}${overlay.closing ? ' is-closing' : ''}`}
                role="menu"
                onKeyDown={(event) => {
                  if (!['ArrowUp', 'ArrowDown', 'Home', 'End', 'ArrowLeft', 'Escape'].includes(event.key)) return;
                  event.preventDefault();
                  event.stopPropagation();
                  if (event.key === 'ArrowLeft' || event.key === 'Escape') {
                    triggerRef.current?.focus();
                    closeImmediately();
                    return;
                  }
                  const items = focusableFlyoutLinks(event.currentTarget);
                  if (!items.length) return;
                  if (event.key === 'Home' || event.key === 'End') {
                    items[event.key === 'Home' ? 0 : items.length - 1]?.focus();
                    return;
                  }
                  const index = items.indexOf(document.activeElement as HTMLAnchorElement);
                  const step = event.key === 'ArrowDown' ? 1 : -1;
                  const start = index < 0 && step < 0 ? 0 : index;
                  items[(start + step + items.length) % items.length]?.focus();
                }}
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
                        {flyoutItems.map((item) => {
                          const active = isSubItemActive(item, currentHash, activeModule, overlay.group.page, activeView);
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
                            </a>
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
    </nav>
  );
}
