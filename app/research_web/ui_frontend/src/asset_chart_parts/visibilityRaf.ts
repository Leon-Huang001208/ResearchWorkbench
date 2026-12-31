import { useCallback, useEffect, useRef } from 'react';

export interface VisibilityRafBatcher<T> {
  schedule: (value: T) => void;
  flush: () => void;
  cancel: () => void;
  dispose: () => void;
  isPaused: () => boolean;
}

export function isDocumentHidden(doc?: Document | null): boolean {
  const target = doc !== undefined ? doc : typeof document !== 'undefined' ? document : null;
  if (!target) return false;
  return target.visibilityState === 'hidden';
}

/**
 * Coalesces rapid chart updates onto `requestAnimationFrame` while pausing work
 * whenever `document.visibilityState === 'hidden'`.
 *
 * Safe under FakeDOM / Node tests:
 * - Never allocates `setTimeout` / `setInterval` fallback timers.
 * - When `requestAnimationFrame` is absent, executes immediately while visible
 *   and defers cleanly until `visibilitychange` restores visibility when hidden.
 */
export function createVisibilityRafBatcher<T>(
  callback: (value: T) => void,
  options?: {
    doc?: Document | null;
    raf?: ((cb: FrameRequestCallback) => number) | null;
    caf?: ((id: number) => void) | null;
  },
): VisibilityRafBatcher<T> {
  const doc = options?.doc !== undefined ? options.doc : typeof document !== 'undefined' ? document : null;
  const rafFn =
    options?.raf !== undefined
      ? options.raf
      : typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function'
        ? (cb: FrameRequestCallback) => window.requestAnimationFrame(cb)
        : null;
  const cafFn =
    options?.caf !== undefined
      ? options.caf
      : typeof window !== 'undefined' && typeof window.cancelAnimationFrame === 'function'
        ? (id: number) => window.cancelAnimationFrame(id)
        : null;

  let disposed = false;
  let rafId: number | null = null;
  let hasPending = false;
  let pendingValue!: T;

  const cancelFrame = () => {
    if (rafId !== null) {
      cafFn?.(rafId);
      rafId = null;
    }
  };

  const deliver = () => {
    if (disposed || !hasPending) return;
    const value = pendingValue;
    hasPending = false;
    callback(value);
  };

  const scheduleFrameOrRun = () => {
    if (disposed || !hasPending) return;
    if (isDocumentHidden(doc)) {
      cancelFrame();
      return;
    }
    if (!rafFn) {
      deliver();
      return;
    }
    if (rafId !== null) return;
    rafId = rafFn(() => {
      rafId = null;
      if (disposed || isDocumentHidden(doc)) return;
      deliver();
    });
  };

  const onVisibilityChange = () => {
    if (disposed) return;
    if (isDocumentHidden(doc)) {
      cancelFrame();
    } else if (hasPending) {
      scheduleFrameOrRun();
    }
  };

  if (doc && typeof doc.addEventListener === 'function') {
    doc.addEventListener('visibilitychange', onVisibilityChange);
  }

  return {
    schedule(value: T) {
      if (disposed) return;
      pendingValue = value;
      hasPending = true;
      scheduleFrameOrRun();
    },
    flush() {
      if (disposed) return;
      cancelFrame();
      if (!isDocumentHidden(doc)) {
        deliver();
      }
    },
    cancel() {
      cancelFrame();
      hasPending = false;
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      cancelFrame();
      hasPending = false;
      if (doc && typeof doc.removeEventListener === 'function') {
        doc.removeEventListener('visibilitychange', onVisibilityChange);
      }
    },
    isPaused() {
      return isDocumentHidden(doc);
    },
  };
}

export function useVisibilityRafBatcher<T>(callback: (value: T) => void): {
  schedule: (value: T) => void;
  flush: () => void;
  cancel: () => void;
} {
  const cbRef = useRef(callback);
  cbRef.current = callback;

  const batcherRef = useRef<VisibilityRafBatcher<T> | null>(null);
  if (!batcherRef.current) {
    batcherRef.current = createVisibilityRafBatcher<T>((val) => {
      cbRef.current(val);
    });
  }

  useEffect(() => {
    const batcher = batcherRef.current;
    return () => {
      batcher?.dispose();
      batcherRef.current = null;
    };
  }, []);

  const schedule = useCallback((value: T) => {
    batcherRef.current?.schedule(value);
  }, []);

  const flush = useCallback(() => {
    batcherRef.current?.flush();
  }, []);

  const cancel = useCallback(() => {
    batcherRef.current?.cancel();
  }, []);

  return { schedule, flush, cancel };
}
