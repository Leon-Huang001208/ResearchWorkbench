import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { hasShellIcon, ShellIcon } from './icons';
import './styles/settings-panel.css';

export interface ModuleSidebarLink {
  id?: string;
  href: string;
  label: string;
  group?: string;
  icon?: string;
  active: boolean;
}

export interface ModuleSidebarProps {
  mode: 'module';
  title: string;
  ariaLabel: string;
  navAriaLabel: string;
  listClassName?: string;
  emptyText?: string;
  links: ModuleSidebarLink[];
  collapsed: boolean;
  mobileOpen: boolean;
}

export interface SessionRowModel {
  id: string;
  href: string;
  title: string;
  statusLabel: string;
  glyph: string;
  isExecuting: boolean;
  showStatusMarker: boolean;
  active: boolean;
  menuOpen: boolean;
  historyWarning?: string;
}

export interface ProjectRowModel {
  id: string;
  name: string;
  expanded: boolean;
  pinned: boolean;
  members: SessionRowModel[];
}

export interface ProjectMenuModel {
  projectId: string;
  projectName: string;
  group: 'pinned' | 'project';
  pinned: boolean;
  position: { left: number; top: number };
  busy: boolean;
  mode: 'fingpt' | 'claw';
}

export interface ConversationPinnedItem {
  kind: 'project' | 'session';
  id: string;
  project?: ProjectRowModel;
  session?: SessionRowModel;
}

export interface ConversationSidebarProps {
  mode: 'conversation';
  page: 'fingpt' | 'claw';
  label: string;
  collapsed: boolean;
  mobileOpen: boolean;
  clawView: string;
  workspaces: Array<{ id: string; name: string }>;
  selectedWorkspace: string;
  onWorkspaceChange?: (value: string) => void;
  hasDetail: boolean;
  busy: boolean;
  loaded: boolean;
  error: string;
  collapsedSections: string[];
  pinnedItems: ConversationPinnedItem[];
  projects: ProjectRowModel[];
  recentSessions: SessionRowModel[];
  hasMoreRecent: boolean;
  projectMenu: ProjectMenuModel | null;
}

export interface HiddenSidebarProps {
  mode: 'hidden';
}

export type SecondarySidebarProps =
  | HiddenSidebarProps
  | ModuleSidebarProps
  | ConversationSidebarProps;

function SessionRow({ session }: { session: SessionRowModel }) {
  return (
    <div
      className={`session-row ${session.active ? 'active' : ''} ${session.menuOpen ? 'menu-open' : ''}`.trim()}
    >
      <a
        href={session.href}
        className={`recent-item ${session.active ? 'active' : ''}`.trim()}
        title={`${session.title}${session.statusLabel ? ` · ${session.statusLabel}` : ''}`}
        aria-current={session.active ? 'page' : undefined}
      >
        <span className="session-row-title">{session.title}</span>
        {session.showStatusMarker ? (
          <span
            className={`session-row-status ${session.isExecuting ? 'is-executing' : ''}`.trim()}
            role="status"
            aria-label={session.statusLabel}
            title={session.statusLabel}
          >
            <ShellIcon name={session.glyph} />
          </span>
        ) : null}
      </a>
      <button
        type="button"
        className="session-actions-trigger"
        data-session-menu={session.id}
        aria-label={`${session.title}的更多操作`}
        aria-haspopup="menu"
        aria-expanded={session.menuOpen}
      >
        <ShellIcon name="more" />
      </button>
      {session.historyWarning ? (
        <span className="session-history-warning small" role="status">
          历史受限：{session.historyWarning}
        </span>
      ) : null}
    </div>
  );
}

function ProjectActionsMenu({ menu }: { menu: ProjectMenuModel }) {
  const left = Number.isFinite(menu.position?.left) ? Math.max(0, menu.position.left) : 8;
  const top = Number.isFinite(menu.position?.top) ? Math.max(0, menu.position.top) : 8;
  const style = {
    '--menu-left': `${left}px`,
    '--menu-top': `${top}px`,
  } as CSSProperties;

  return (
    <div
      className="nav-project-menu conversation-action-menu"
      role="menu"
      aria-label="项目操作"
      style={style}
    >
      <div className="session-menu-items">
        <button
          type="button"
          role="menuitem"
          data-nav-pin="project"
          data-nav-id={menu.projectId}
          disabled={menu.busy}
        >
          <ShellIcon name="pin" />
          <span className="conversation-menu-label">
            {menu.pinned ? '取消置顶' : '置顶'}
          </span>
        </button>
        <button
          type="button"
          role="menuitem"
          data-nav-order="-1"
          data-nav-group={menu.group}
          data-nav-entity="project"
          data-nav-id={menu.projectId}
          disabled={menu.busy}
        >
          <ShellIcon name="arrowUp" />
          <span className="conversation-menu-label">上移</span>
        </button>
        <button
          type="button"
          role="menuitem"
          data-nav-order="1"
          data-nav-group={menu.group}
          data-nav-entity="project"
          data-nav-id={menu.projectId}
          disabled={menu.busy}
        >
          <ShellIcon name="arrowDown" />
          <span className="conversation-menu-label">下移</span>
        </button>
        <div className="conversation-menu-separator" role="separator" />
        {menu.projectId !== 'default' ? (
          <button
            type="button"
            role="menuitem"
            data-nav-project-rename={menu.projectId}
            disabled={menu.busy}
          >
            <ShellIcon name="rename" />
            <span className="conversation-menu-label">重命名</span>
          </button>
        ) : null}
        <button
          type="button"
          role="menuitem"
          data-nav-new-in-project={menu.projectId}
          disabled={menu.busy}
        >
          <ShellIcon name="compose" />
          <span className="conversation-menu-label">在项目中新聊天</span>
        </button>
        <a
          role="menuitem"
          href={`#/${menu.mode === 'fingpt' ? 'fingpt' : 'claw'}?view=projects&project=${encodeURIComponent(menu.projectId)}`}
        >
          <ShellIcon name="document" />
          <span className="conversation-menu-label">项目资料与产物</span>
        </a>
        {menu.projectId !== 'default' ? (
          <>
            <div className="conversation-menu-separator" role="separator" />
            <button
              type="button"
              role="menuitem"
              data-nav-project-archive={menu.projectId}
              disabled={menu.busy}
            >
              <ShellIcon name="archive" />
              <span className="conversation-menu-label">归档项目</span>
            </button>
          </>
        ) : null}
      </div>
    </div>
  );
}

function ProjectRow({
  project,
  group,
  busy,
  projectMenu,
}: {
  project: ProjectRowModel;
  group: 'pinned' | 'project';
  busy: boolean;
  projectMenu: ProjectMenuModel | null;
}) {
  const menuOpen = projectMenu?.projectId === project.id;
  return (
    <div
      className="nav-project"
      draggable={!busy}
      data-nav-sortable={group}
      data-nav-entity="project"
      data-nav-id={project.id}
    >
      <div className="nav-project-row">
        <button
          type="button"
          className="nav-project-toggle"
          data-nav-project-toggle={project.id}
          aria-expanded={project.expanded}
          title={project.name}
        >
          <ShellIcon name="folder" />
          <span>{project.name}</span>
          <span className={`nav-chevron ${project.expanded ? 'expanded' : ''}`.trim()} aria-hidden="true">
            <ShellIcon name="chevron" />
          </span>
        </button>
        <button
          type="button"
          className="session-actions-trigger"
          data-nav-project-menu={project.id}
          aria-haspopup="menu"
          aria-label={`${project.name}的项目操作`}
          aria-expanded={menuOpen}
        >
          <ShellIcon name="more" />
        </button>
      </div>
      {menuOpen && projectMenu ? <ProjectActionsMenu menu={projectMenu} /> : null}
      {project.expanded ? (
        <div className="nav-project-members">
          {project.members.length ? (
            project.members.map((member) => <SessionRow key={member.id} session={member} />)
          ) : (
            <p className="sidebar-empty muted">
              {project.id === 'default' ? '未分组会话显示在最近' : '暂无会话'}
            </p>
          )}
        </div>
      ) : null}
    </div>
  );
}

function ModuleSecondarySidebar(props: ModuleSidebarProps) {
  const hidden = props.collapsed && !props.mobileOpen;
  const isGroupedSettings = props.links.some((link) => Boolean(link.group || link.icon));
  const [filterText, setFilterText] = useState('');
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!isGroupedSettings || hidden) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      event.preventDefault();
      searchInputRef.current?.focus();
    };
    globalThis.addEventListener?.('keydown', onKeyDown);
    return () => globalThis.removeEventListener?.('keydown', onKeyDown);
  }, [isGroupedSettings, hidden]);

  const query = filterText.trim().toLowerCase();
  const visibleLinks = query
    ? props.links.filter(
        (link) =>
          link.label.toLowerCase().includes(query) ||
          (link.group || '').toLowerCase().includes(query),
      )
    : props.links;

  const groupedSections: Array<{ group: string; items: ModuleSidebarLink[] }> = [];
  if (isGroupedSettings) {
    for (const link of visibleLinks) {
      const groupName = link.group || '';
      const last = groupedSections[groupedSections.length - 1];
      if (last && last.group === groupName) {
        last.items.push(link);
      } else {
        groupedSections.push({ group: groupName, items: [link] });
      }
    }
  }

  return (
    <aside
      id="module-secondary-navigation"
      className={`sidebar secondary-sidebar module-sidebar ${isGroupedSettings ? 'rwb-settings-sidebar' : ''} ${props.collapsed ? 'collapsed' : ''} ${props.mobileOpen ? 'mobile-open' : ''}`.trim()}
      aria-label={props.ariaLabel}
      inert={hidden ? true : undefined}
      aria-hidden={hidden ? 'true' : undefined}
    >
      <header className="sidebar-top">
        <h2>{props.title}</h2>
        <button
          type="button"
          className="icon-button sidebar-collapse"
          data-collapse-sidebar=""
          aria-label="收起二级导航"
          aria-controls="module-secondary-navigation"
          aria-expanded={!hidden}
        >
          <ShellIcon name="sidebar" />
        </button>
      </header>
      {isGroupedSettings ? (
        <label className="rwb-settings-sidebar-search">
          <ShellIcon name="search" />
          <input
            ref={searchInputRef}
            type="search"
            value={filterText}
            placeholder="搜索设置…"
            aria-label="搜索设置项"
            data-settings-sidebar-search=""
            onChange={(e) => setFilterText(e.currentTarget.value)}
          />
          <kbd className="rwb-settings-sidebar-kbd" aria-hidden="true">/</kbd>
        </label>
      ) : null}
      <nav
        className={props.listClassName ? `module-links ${props.listClassName}` : 'module-links'}
        aria-label={props.navAriaLabel}
      >
        {isGroupedSettings ? (
          groupedSections.length > 0 ? (
            groupedSections.map((section, idx) => (
              <div key={`${section.group || '__top__'}::${idx}`} className="rwb-settings-sidebar-group">
                {section.group ? (
                  <span className="rwb-settings-sidebar-group-title">{section.group}</span>
                ) : null}
                {section.items.map((link) => {
                  const iconName = link.icon && hasShellIcon(link.icon) ? link.icon : 'settings';
                  return (
                    <a
                      key={`${link.href}::${link.label}`}
                      href={link.href}
                      aria-current={link.active ? 'page' : undefined}
                    >
                      <ShellIcon name={iconName} />
                      <span>{link.label}</span>
                    </a>
                  );
                })}
              </div>
            ))
          ) : (
            <p className="small muted">未找到匹配的设置项</p>
          )
        ) : (
          props.links.map((link) => {
            const hrefLower = String(link.href || '').toLowerCase();
            const inferredIcon =
              (link.icon && hasShellIcon(link.icon) && link.icon) ||
              (hrefLower.includes('view=ranking')
                ? 'candles'
                : hrefLower.includes('view=sectors') || hrefLower.includes('/market/sectors')
                  ? 'network'
                  : hrefLower.includes('view=macro')
                    ? 'globe'
                    : hrefLower.includes('view=cockpit')
                      ? 'shield'
                      : hrefLower === '#/market' || hrefLower.includes('/market/dashboard')
                        ? 'gauge'
                        : hrefLower.includes('/assets/funds')
                            ? 'database'
                            : hrefLower.includes('/assets/indexes')
                              ? 'gauge'
                              : hrefLower.includes('/assets/bonds')
                                ? 'document'
                                : hrefLower.includes('/assets')
                                  ? 'candles'
                                  : hrefLower.includes('/intel/hot')
                                    ? 'flame'
                                    : hrefLower.includes('/intel/signals')
                                      ? 'radar'
                                      : hrefLower.includes('/intel/search')
                                        ? 'search'
                                        : hrefLower.includes('/intel/dossiers')
                                          ? 'book'
                                          : hrefLower.includes('/aihot')
                                            ? 'newspaper'
                                            : hrefLower.includes('/intel')
                                              ? 'radar'
                                              : hrefLower.includes('/frameworks/entities')
                                                ? 'book'
                                                : hrefLower.includes('/frameworks/themes')
                                                  ? 'network'
                                                  : hrefLower === '#/frameworks' || hrefLower.includes('/frameworks/pulse')
                                                    ? 'radar'
                                                    : hrefLower.includes('/frameworks')
                                                      ? 'network'
                                                      : hrefLower.includes('/simulation/cockpit')
                                                        ? 'shield'
                                                        : hrefLower.includes('/simulation/macro')
                                                          ? 'globe'
                                                          : hrefLower.includes('/simulation/etf')
                                                            ? 'flask'
                                                  : hrefLower.includes('/simulation/strategies')
                                                    ? 'slidersHorizontal'
                                                    : hrefLower.includes('/simulation/events')
                                                      ? 'calendarClock'
                                                      : hrefLower.includes('/simulation/scores')
                                                        ? 'gauge'
                                                        : hrefLower.includes('kind=connector')
                                                          ? 'plug'
                                                          : hrefLower.includes('kind=plugin')
                                                            ? 'grid'
                                                            : hrefLower.includes('view=mine')
                                                              ? 'user'
                                                              : hrefLower.includes('/skills')
                                                                ? 'spark'
                                                                : hrefLower.includes('/history')
                                                                  ? 'calendarClock'
                                                                  : 'document');
            const iconName = hasShellIcon(inferredIcon) ? inferredIcon : 'document';
            return (
              <a
                key={`${link.href}::${link.label}`}
                href={link.href}
                aria-current={link.active ? 'page' : undefined}
              >
                <ShellIcon name={iconName} />
                <span>{link.label}</span>
              </a>
            );
          })
        )}
        {props.emptyText ? <p className="small muted">{props.emptyText}</p> : null}
      </nav>
    </aside>
  );
}

function ConversationSecondarySidebar(props: ConversationSidebarProps) {
  const hidden = props.collapsed && !props.mobileOpen;
  const isSectionFolded = (section: string) => props.collapsedSections.includes(section);

  const renderSectionToggle = (section: string, text: string) => {
    const folded = isSectionFolded(section);
    return (
      <button
        type="button"
        id={`nav-section-toggle-${props.page}-${section}`}
        className="nav-section-toggle"
        data-nav-section={section}
        aria-expanded={!folded}
        aria-controls={`nav-section-${props.page}-${section}`}
      >
        <span>{text}</span>
        <span className={`nav-section-chevron ${folded ? '' : 'expanded'}`.trim()} aria-hidden="true">
          <ShellIcon name="chevron" />
        </span>
      </button>
    );
  };

  return (
    <aside
      id="module-secondary-navigation"
      className={`sidebar secondary-sidebar ${props.mobileOpen ? 'mobile-open' : ''} ${props.collapsed ? 'collapsed' : ''} codex-sidebar`.trim()}
      data-nav-mode={props.page}
      aria-label={props.page === 'claw' ? 'Claw 会话与项目侧栏' : 'FinGPT 会话侧栏'}
      inert={hidden ? true : undefined}
      aria-hidden={hidden ? 'true' : undefined}
    >
      <header className="sidebar-top">
        <details className="nav-mode-menu" data-disclosure-key={`${props.page}:nav-mode`}>
          <summary>
            <h2>{props.label}</h2>
            <ShellIcon name="chevron" />
          </summary>
          <nav aria-label="研究模式与操作">
            <a href="#/fingpt">FinGPT</a>
            <a href="#/claw">Claw</a>
            {props.hasDetail ? (
              <button type="button" data-toggle-context="">会话资料与文件</button>
            ) : null}
            {props.workspaces.length ? (
              <>
                <label htmlFor="workspace-select">新会话工作空间</label>
                <select
                  id="workspace-select"
                  value={props.selectedWorkspace}
                  onChange={(event) => props.onWorkspaceChange?.(event.target.value)}
                >
                  <option value="">默认工作空间</option>
                  {props.workspaces.map((w) => (
                    <option key={w.id} value={w.id}>{w.name}</option>
                  ))}
                </select>
              </>
            ) : null}
          </nav>
        </details>
        <div className="nav-header-actions">
          <button
            type="button"
            className="icon-button"
            data-toggle-search=""
            aria-label="搜索会话"
          >
            <ShellIcon name="search" />
          </button>
          <button
            type="button"
            className="icon-button sidebar-collapse"
            data-collapse-sidebar=""
            aria-label={`折叠 ${props.label} 二级侧栏`}
            aria-controls="module-secondary-navigation"
            aria-expanded={!hidden}
          >
            <ShellIcon name="sidebar" />
          </button>
        </div>
      </header>
      <button
        type="button"
        className="new-research"
        data-new=""
        aria-label={`新建 ${props.label} 研究`}
      >
        <ShellIcon name="compose" />
        <span>新聊天</span>
      </button>
      <nav className="nav-shortcuts" aria-label={`${props.label} 常用功能`}>
        {props.page === 'claw' ? (
          <a
            href="#/claw?view=plans"
            aria-current={props.clawView === 'plans' ? 'page' : undefined}
          >
            <ShellIcon name="activity" />
            <span>Agent 日程</span>
          </a>
        ) : null}
        <a
          href={`#/${props.page}?view=projects&project=default`}
          aria-current={props.clawView === 'projects' ? 'page' : undefined}
        >
          <ShellIcon name="folder" />
          <span>管理项目</span>
        </a>
      </nav>
      <div className="nav-scroll">
        {props.error ? (
          <p className="notice error" role="alert">
            {props.error}{' '}
            <button type="button" data-nav-retry="">重试</button>
          </p>
        ) : null}
        {!props.loaded && !props.error ? (
          <div className="rwb-inline-skel-rows" role="status" aria-label="正在加载会话导航">
            <span className="sr-only">正在加载会话导航…</span>
            <div className="rwb-skel-bar is-title is-w1" />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line is-short" />
            <div className="rwb-skel-bar is-line" />
          </div>
        ) : null}
        <section className="nav-section" aria-label="置顶">
          <div className="nav-section-heading">{renderSectionToggle('pinned', '置顶')}</div>
          <div
            id={`nav-section-${props.page}-pinned`}
            className="nav-section-body"
            hidden={isSectionFolded('pinned')}
          >
            {props.pinnedItems.length ? (
              props.pinnedItems.map((item) => {
                if (item.kind === 'project' && item.project) {
                  return (
                    <ProjectRow
                      key={`project:${item.id}`}
                      project={item.project}
                      group="pinned"
                      busy={props.busy}
                      projectMenu={props.projectMenu}
                    />
                  );
                }
                if (item.kind === 'session' && item.session) {
                  return (
                    <div
                      key={`session:${item.id}`}
                      draggable={!props.busy}
                      data-nav-sortable="pinned"
                      data-nav-entity="session"
                      data-nav-id={item.id}
                    >
                      <SessionRow session={item.session} />
                    </div>
                  );
                }
                return null;
              })
            ) : (
              <p className="muted sidebar-empty">将常用会话或项目置顶</p>
            )}
          </div>
        </section>
        <section className="nav-section" aria-label="项目">
          <div className="nav-section-heading">
            {renderSectionToggle('projects', '项目')}
            <button
              type="button"
              className="icon-button"
              data-nav-project-create=""
              aria-label="新建项目"
              disabled={props.busy}
            >
              +
            </button>
          </div>
          <div
            id={`nav-section-${props.page}-projects`}
            className="nav-section-body"
            hidden={isSectionFolded('projects')}
          >
            {props.projects.map((project) => (
              <ProjectRow
                key={project.id}
                project={project}
                group="project"
                busy={props.busy}
                projectMenu={props.projectMenu}
              />
            ))}
          </div>
        </section>
        <section className="nav-section" aria-label="最近">
          <div className="nav-section-heading">
            {renderSectionToggle('recent', '最近')}
            {props.page === 'claw' && <a href="#/history?mode=claw">查看全部</a>}
          </div>
          <div
            id={`nav-section-${props.page}-recent`}
            className="nav-section-body"
            hidden={isSectionFolded('recent')}
          >
            {props.recentSessions.map((session) => (
              <SessionRow key={session.id} session={session} />
            ))}
            {!props.recentSessions.length ? (
              <p className="muted sidebar-empty">开始新聊天后会显示在这里</p>
            ) : null}
            {props.hasMoreRecent ? (
              <button type="button" className="text-button nav-show-more" data-nav-more="">
                展开显示
              </button>
            ) : null}
          </div>
        </section>
      </div>
    </aside>
  );
}

export function SecondarySidebar(props: SecondarySidebarProps) {
  if (props.mode === 'hidden') return null;
  if (props.mode === 'module') return <ModuleSecondarySidebar {...props} />;
  return <ConversationSecondarySidebar {...props} />;
}
