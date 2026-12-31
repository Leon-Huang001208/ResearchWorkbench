import { useCallback, useEffect, useRef, useState } from 'react';
import { Button } from '../components';
import { ShellIcon } from '../icons';
import '../styles/wave5-collab-ux.css';

export const DEFAULT_UNDO_TOAST_DURATION_MS = 5000;
export const UNDO_TOAST_EVENT = 'rwb:undo-toast';
const MIN_UNDO_DURATION_MS = 500;
const TICK_INTERVAL_MS = 1000;

export interface UndoToastItem {
  id: string;
  message: string;
  detail?: string;
  actionLabel?: string;
  durationMs?: number;
  onUndo: () => void | Promise<void>;
  onExpire?: () => void;
}

export type UndoToastInput = Omit<UndoToastItem, 'id'> & { id?: string };

type UndoBusEvent =
  | { type: 'push'; item: UndoToastItem }
  | { type: 'dismiss'; id: string }
  | { type: 'clear' };

type UndoBusListener = (event: UndoBusEvent) => void;

const undoBusListeners = new Set<UndoBusListener>();
let undoSequence = 0;

export function subscribeUndoToastBus(listener: UndoBusListener): () => void {
  undoBusListeners.add(listener);
  return () => {
    undoBusListeners.delete(listener);
  };
}

export function showUndoToast(input: UndoToastInput): string {
  undoSequence += 1;
  const id = input.id || `rwb-undo-${undoSequence}`;
  const item: UndoToastItem = {
    id,
    message: input.message,
    detail: input.detail,
    actionLabel: input.actionLabel,
    durationMs: input.durationMs ?? DEFAULT_UNDO_TOAST_DURATION_MS,
    onUndo: input.onUndo,
    onExpire: input.onExpire,
  };
  for (const listener of Array.from(undoBusListeners)) {
    try {
      listener({ type: 'push', item });
    } catch {
      /* isolate toast listener failures */
    }
  }
  return id;
}

export function dismissUndoToast(id: string): void {
  for (const listener of Array.from(undoBusListeners)) {
    try {
      listener({ type: 'dismiss', id });
    } catch {
      /* isolate toast listener failures */
    }
  }
}

export function clearUndoToasts(): void {
  for (const listener of Array.from(undoBusListeners)) {
    try {
      listener({ type: 'clear' });
    } catch {
      /* isolate toast listener failures */
    }
  }
}

export interface GlobalUndoToastApi {
  push: (input: UndoToastInput) => string;
  show: (input: UndoToastInput) => string;
  dismiss: (id: string) => void;
  clear: () => void;
}

export function installGlobalUndoToastBridge(
  targetWindow: (Window & { __rwbUndoToast?: GlobalUndoToastApi }) | undefined =
    typeof window !== 'undefined'
      ? (window as Window & { __rwbUndoToast?: GlobalUndoToastApi })
      : undefined,
): () => void {
  if (!targetWindow) return () => {};
  const api: GlobalUndoToastApi = {
    push: showUndoToast,
    show: showUndoToast,
    dismiss: dismissUndoToast,
    clear: clearUndoToasts,
  };
  const previous = targetWindow.__rwbUndoToast;
  targetWindow.__rwbUndoToast = api;

  const onCustomToast = (event: Event) => {
    const detail = (event as CustomEvent<UndoToastInput | undefined>).detail;
    if (!detail || typeof detail.message !== 'string' || typeof detail.onUndo !== 'function') {
      return;
    }
    showUndoToast(detail);
  };
  targetWindow.addEventListener?.(UNDO_TOAST_EVENT, onCustomToast);

  return () => {
    targetWindow.removeEventListener?.(UNDO_TOAST_EVENT, onCustomToast);
    if (targetWindow.__rwbUndoToast === api) {
      if (previous === undefined) delete targetWindow.__rwbUndoToast;
      else targetWindow.__rwbUndoToast = previous;
    }
  };
}

export interface UndoToastHostProps {
  items: readonly UndoToastItem[];
  onDismiss: (id: string) => void;
  maxVisible?: number;
  defaultDurationMs?: number;
  className?: string;
}

interface ActiveTimerHandle {
  timeoutId: ReturnType<typeof globalThis.setTimeout>;
  intervalId: ReturnType<typeof globalThis.setInterval>;
  deadlineMs: number;
}

export function UndoToastHost({
  items,
  onDismiss,
  maxVisible = 4,
  defaultDurationMs = DEFAULT_UNDO_TOAST_DURATION_MS,
  className,
}: UndoToastHostProps) {
  const visibleItems = items.slice(0, Math.max(1, maxVisible));
  const timersRef = useRef<Map<string, ActiveTimerHandle>>(new Map());
  const latestItemsRef = useRef<Map<string, UndoToastItem>>(new Map());
  const onDismissRef = useRef(onDismiss);
  onDismissRef.current = onDismiss;

  const [remainingSeconds, setRemainingSeconds] = useState<Record<string, number>>({});
  const [pendingIds, setPendingIds] = useState<Record<string, boolean>>({});

  const clearTimer = useCallback((id: string) => {
    const handle = timersRef.current.get(id);
    if (!handle) return;
    globalThis.clearTimeout(handle.timeoutId);
    globalThis.clearInterval(handle.intervalId);
    timersRef.current.delete(id);
  }, []);

  useEffect(() => {
    const currentMap = new Map<string, UndoToastItem>();
    for (const item of visibleItems) {
      currentMap.set(item.id, item);
    }
    latestItemsRef.current = currentMap;

    // Clear timers for items removed externally
    for (const existingId of Array.from(timersRef.current.keys())) {
      if (!currentMap.has(existingId)) {
        clearTimer(existingId);
      }
    }

    // Start timers for newly appeared items
    for (const item of visibleItems) {
      if (timersRef.current.has(item.id)) continue;
      const duration = Math.max(MIN_UNDO_DURATION_MS, item.durationMs ?? defaultDurationMs);
      const deadlineMs = Date.now() + duration;
      const initialSec = Math.max(1, Math.ceil(duration / 1000));
      setRemainingSeconds((prev) => ({ ...prev, [item.id]: initialSec }));

      const intervalId = globalThis.setInterval(() => {
        const secs = Math.max(0, Math.ceil((deadlineMs - Date.now()) / 1000));
        setRemainingSeconds((prev) => (prev[item.id] === secs ? prev : { ...prev, [item.id]: secs }));
      }, TICK_INTERVAL_MS);

      const timeoutId = globalThis.setTimeout(() => {
        clearTimer(item.id);
        const latest = latestItemsRef.current.get(item.id);
        latest?.onExpire?.();
        onDismissRef.current(item.id);
      }, duration);

      timersRef.current.set(item.id, { timeoutId, intervalId, deadlineMs });
    }
  }, [visibleItems, defaultDurationMs, clearTimer]);

  // Mandatory unmount cleanup: cancel every active timeout & interval
  useEffect(() => {
    return () => {
      for (const id of Array.from(timersRef.current.keys())) {
        const handle = timersRef.current.get(id);
        if (handle) {
          globalThis.clearTimeout(handle.timeoutId);
          globalThis.clearInterval(handle.intervalId);
        }
      }
      timersRef.current.clear();
    };
  }, []);

  const handleUndo = useCallback(
    async (item: UndoToastItem) => {
      if (pendingIds[item.id]) return;
      clearTimer(item.id);
      setPendingIds((prev) => ({ ...prev, [item.id]: true }));
      try {
        await item.onUndo();
      } finally {
        setPendingIds((prev) => {
          const next = { ...prev };
          delete next[item.id];
          return next;
        });
        onDismissRef.current(item.id);
      }
    },
    [clearTimer, pendingIds],
  );

  if (visibleItems.length === 0) return null;

  return (
    <div
      className={['rwb-undo-toast-host', className].filter(Boolean).join(' ')}
      role="region"
      aria-label="可撤销操作通知"
      data-undo-toast-host="true"
    >
      {visibleItems.map((item) => {
        const secs =
          remainingSeconds[item.id] ??
          Math.max(1, Math.ceil((item.durationMs ?? defaultDurationMs) / 1000));
        const isPending = Boolean(pendingIds[item.id]);
        return (
          <div
            key={item.id}
            className="rwb-undo-toast"
            role="status"
            aria-live="polite"
            data-undo-toast-id={item.id}
          >
            <span className="rwb-undo-toast-icon" aria-hidden="true">
              <ShellIcon name="archive" className="ui-icon" />
            </span>
            <div className="rwb-undo-toast-copy">
              <span className="rwb-undo-toast-message" data-tooltip={item.message}>
                {item.message}
              </span>
              {item.detail ? (
                <span className="rwb-undo-toast-detail" data-tooltip={item.detail}>
                  {item.detail}
                </span>
              ) : null}
            </div>
            <span className="rwb-undo-toast-countdown" aria-label={`剩余 ${secs} 秒`}>
              {secs}s
            </span>
            <div className="rwb-undo-toast-actions">
              <Button
                variant="primary"
                size="sm"
                pending={isPending}
                data-undo-action={item.id}
                onClick={() => {
                  void handleUndo(item);
                }}
              >
                <ShellIcon name="undo" className="ui-icon" />
                <span>{item.actionLabel || '撤销'}</span>
              </Button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
