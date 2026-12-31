import React, { useEffect, useRef, type KeyboardEvent } from 'react';
import { ShellIcon } from '../icons';
import type { OverlaysHostProps } from '../workspace-types';

type SessionMenuState = NonNullable<OverlaysHostProps['sessionMenu']>;

export function useSessionMenuTimers(
  menu: OverlaysHostProps['sessionMenu'],
  menuRef: React.RefObject<HTMLDivElement | null>,
  onClose?: () => void,
  onHoverMove?: (open: boolean) => void,
) {
  const openTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearTimers = () => {
    if (openTimerRef.current) clearTimeout(openTimerRef.current);
    if (closeTimerRef.current) clearTimeout(closeTimerRef.current);
    openTimerRef.current = null;
    closeTimerRef.current = null;
  };

  useEffect(() => () => clearTimers(), []);

  useEffect(() => {
    if (!menu?.open) return;
    const onDocPointerDown = (event: Event) => {
      const target = event.target as HTMLElement | null;
      if (
        menuRef.current &&
        !menuRef.current.contains(target) &&
        !target?.closest?.('[data-session-menu]')
      ) {
        clearTimers();
        onClose?.();
      }
    };
    document.addEventListener('pointerdown', onDocPointerDown);
    return () => document.removeEventListener('pointerdown', onDocPointerDown);
  }, [menu?.open, menuRef, onClose]);

  const onMoveMouseEnter = () => {
    if (!menu || menu.disabled) return;
    if (closeTimerRef.current) clearTimeout(closeTimerRef.current);
    if (!menu.move) {
      openTimerRef.current = setTimeout(() => {
        onHoverMove?.(true);
      }, 120);
    }
  };

  const onMoveMouseLeave = () => {
    if (openTimerRef.current) clearTimeout(openTimerRef.current);
    if (menu?.move) {
      closeTimerRef.current = setTimeout(() => {
        onHoverMove?.(false);
      }, 220);
    }
  };

  const onSubmenuMouseLeave = () => {
    closeTimerRef.current = setTimeout(() => {
      onHoverMove?.(false);
    }, 220);
  };

  return { clearTimers, onMoveMouseEnter, onMoveMouseLeave, onSubmenuMouseLeave };
}

export function handleSessionMenuNavigationKey(
  event: KeyboardEvent<HTMLDivElement>,
  menuEl: HTMLElement | null,
): void {
  const target = event.target as HTMLElement | null;
  if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
  const activeContainer = target?.closest?.('.session-project-menu') || menuEl;
  if (!activeContainer) return;
  const items = Array.from(
    activeContainer.querySelectorAll<HTMLElement>(
      'button[role="menuitem"]:not(:disabled), button[role="menuitemradio"]:not(:disabled), a[role="menuitem"]',
    ),
  ).filter((node) => node.closest('[role="menu"]') === activeContainer);
  if (!items.length) return;
  event.preventDefault();
  const idx = items.indexOf(target?.closest('button, a') as HTMLElement);
  const nextIdx =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : (idx + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
  items[nextIdx]?.focus({ preventScroll: true });
}

export function SessionMenuItems({
  menu,
  onAction,
  onMoveMouseEnter,
  onMoveMouseLeave,
}: {
  menu: SessionMenuState;
  onAction?: OverlaysHostProps['onSessionMenuAction'];
  onMoveMouseEnter: () => void;
  onMoveMouseLeave: () => void;
}) {
  return (
    <div className="session-menu-items">
      <button
        type="button"
        role="menuitem"
        data-menu-rename={menu.sessionId}
        onClick={() => onAction?.('rename', { sessionId: menu.sessionId })}
      >
        <ShellIcon name="rename" />
        <span className="conversation-menu-label">重命名</span>
      </button>

      {menu.hasNavigation ? (
        <>
          <div className="conversation-menu-separator" role="separator" />
          <button
            type="button"
            role="menuitem"
            data-nav-pin="session"
            data-nav-id={menu.sessionId}
            disabled={Boolean(menu.disabled)}
            onClick={() => onAction?.('pin', { sessionId: menu.sessionId })}
          >
            <ShellIcon name="pin" />
            <span className="conversation-menu-label">
              {menu.pinned ? '取消置顶' : '置顶'}
            </span>
          </button>
          {menu.pinned ? (
            <>
              <button
                type="button"
                role="menuitem"
                data-nav-order="-1"
                data-nav-group="pinned"
                data-nav-entity="session"
                data-nav-id={menu.sessionId}
                disabled={Boolean(menu.disabled)}
                onClick={() =>
                  onAction?.('order', {
                    sessionId: menu.sessionId,
                    delta: '-1',
                  })
                }
              >
                <ShellIcon name="arrowUp" />
                <span className="conversation-menu-label">上移</span>
              </button>
              <button
                type="button"
                role="menuitem"
                data-nav-order="1"
                data-nav-group="pinned"
                data-nav-entity="session"
                data-nav-id={menu.sessionId}
                disabled={Boolean(menu.disabled)}
                onClick={() =>
                  onAction?.('order', {
                    sessionId: menu.sessionId,
                    delta: '1',
                  })
                }
              >
                <ShellIcon name="arrowDown" />
                <span className="conversation-menu-label">下移</span>
              </button>
            </>
          ) : null}
          <button
            type="button"
            role="menuitem"
            className="conversation-menu-move"
            data-nav-move-menu={menu.sessionId}
            aria-haspopup="menu"
            aria-expanded={Boolean(menu.move)}
            disabled={Boolean(menu.disabled)}
            onMouseEnter={onMoveMouseEnter}
            onMouseLeave={onMoveMouseLeave}
            onClick={() => onAction?.('open-move', { sessionId: menu.sessionId })}
          >
            <ShellIcon name="folder" />
            <span className="conversation-menu-label">移动到项目</span>
            <ShellIcon name="chevronRight" />
          </button>
        </>
      ) : null}

      <div className="conversation-menu-separator" role="separator" />
      <button
        type="button"
        role="menuitem"
        className="danger-item"
        data-menu-delete={menu.sessionId}
        disabled={Boolean(menu.running)}
        aria-describedby={menu.running ? 'session-delete-reason' : undefined}
        onClick={() => onAction?.('delete', { sessionId: menu.sessionId })}
      >
        <ShellIcon name="trash" />
        <span className="conversation-menu-label">删除</span>
      </button>
      {menu.running ? (
        <p id="session-delete-reason" className="menu-reason">
          任务运行或等待处理时不能删除
        </p>
      ) : null}
    </div>
  );
}

export function SessionProjectSubmenuItems({
  sessionId,
  move,
  onAction,
}: {
  sessionId: string;
  move: NonNullable<SessionMenuState['move']>;
  onAction?: OverlaysHostProps['onSessionMenuAction'];
}) {
  return (
    <div className="session-project-menu-list">
      {move.projects.length ? (
        move.projects.map((proj) => {
          const isCurrent = proj.id === move.currentProjectId;
          return (
            <button
              key={proj.id}
              type="button"
              role="menuitemradio"
              aria-checked={isCurrent}
              data-nav-move-target={proj.id}
              data-nav-session={sessionId}
              title={proj.name}
              disabled={Boolean(proj.disabled)}
              onClick={() =>
                onAction?.('move-target', {
                  sessionId,
                  projectId: proj.id,
                })
              }
            >
              <ShellIcon name="folder" />
              <span className="conversation-menu-label">{proj.name}</span>
              {isCurrent ? <ShellIcon name="check" /> : null}
            </button>
          );
        })
      ) : (
        <p className="conversation-menu-empty" role="status">
          暂无可用项目
        </p>
      )}
    </div>
  );
}
