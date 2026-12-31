import { useCallback, useEffect, useRef, useState } from 'react';

export function isMarketDocumentHidden(doc?: Document | null): boolean {
  const target = doc !== undefined ? doc : typeof document !== 'undefined' ? document : null;
  if (!target) return false;
  return target.visibilityState === 'hidden';
}

/**
 * Tracks `document.visibilityState === 'hidden'` safely across browsers, SSR, and FakeDOM.
 * Allocates zero timers and removes its listener cleanly on unmount.
 */
export function useMarketVisibilityPaused(): boolean {
  const [hidden, setHidden] = useState<boolean>(() => isMarketDocumentHidden());

  useEffect(() => {
    if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') {
      return;
    }
    const sync = () => setHidden(isMarketDocumentHidden(document));
    sync();
    document.addEventListener('visibilitychange', sync);
    return () => {
      document.removeEventListener('visibilitychange', sync);
    };
  }, []);

  return hidden;
}

/**
 * Coalesces high-frequency pointer hover indices onto `requestAnimationFrame`,
 * pausing updates when `document.visibilityState === 'hidden'`.
 * Falls back synchronously under FakeDOM when `requestAnimationFrame` is absent (0 timers).
 */
export function useRafHoverIndex(): {
  hoverIdx: number | null;
  scheduleHoverIdx: (next: number | null) => void;
  clearHoverIdx: () => void;
} {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const rafRef = useRef<number | null>(null);
  const pendingRef = useRef<number | null | undefined>(undefined);

  const cancelFrame = useCallback(() => {
    if (rafRef.current !== null && typeof window !== 'undefined' && typeof window.cancelAnimationFrame === 'function') {
      window.cancelAnimationFrame(rafRef.current);
    }
    rafRef.current = null;
  }, []);

  useEffect(() => {
    const onVisibility = () => {
      if (isMarketDocumentHidden()) {
        cancelFrame();
        pendingRef.current = undefined;
      }
    };
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', onVisibility);
    }
    return () => {
      cancelFrame();
      if (typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
        document.removeEventListener('visibilitychange', onVisibility);
      }
    };
  }, [cancelFrame]);

  const scheduleHoverIdx = useCallback(
    (next: number | null) => {
      if (isMarketDocumentHidden()) return;
      if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
        setHoverIdx(next);
        return;
      }
      pendingRef.current = next;
      if (rafRef.current !== null) return;
      rafRef.current = window.requestAnimationFrame(() => {
        rafRef.current = null;
        if (isMarketDocumentHidden()) return;
        if (pendingRef.current !== undefined) {
          const val = pendingRef.current;
          pendingRef.current = undefined;
          setHoverIdx(val);
        }
      });
    },
    [],
  );

  const clearHoverIdx = useCallback(() => {
    cancelFrame();
    pendingRef.current = undefined;
    setHoverIdx(null);
  }, [cancelFrame]);

  return { hoverIdx, scheduleHoverIdx, clearHoverIdx };
}
