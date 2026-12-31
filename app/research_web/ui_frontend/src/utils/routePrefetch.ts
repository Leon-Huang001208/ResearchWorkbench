/**
 * Safe hover / focus / idle route chunk prefetch utility.
 * Strictly guarded against SSR, FakeDOM tests (no stray timers), offline state, and Save-Data.
 */

export interface PrefetchableRouteEntry {
  isResolved: () => boolean;
  preload: () => Promise<unknown>;
}

export interface NetworkInformationLike {
  saveData?: boolean;
  effectiveType?: string;
}

export interface NavigatorPrefetchLike {
  onLine?: boolean;
  connection?: NetworkInformationLike;
}

export interface IdleCallbackDeadlineLike {
  didTimeout: boolean;
  timeRemaining: () => number;
}

export type IdleSchedulerLike = {
  requestIdleCallback?: (
    cb: (deadline: IdleCallbackDeadlineLike) => void,
    options?: { timeout?: number },
  ) => number;
  cancelIdleCallback?: (handle: number) => void;
};

export interface RoutePrefetcherOptions {
  navigator?: NavigatorPrefetchLike;
  idleHost?: IdleSchedulerLike;
  isBrowserEnv?: () => boolean;
}

export interface RoutePrefetchStats {
  prefetched: string[];
  skippedCount: number;
}

export interface RoutePrefetcher {
  prefetchHref: (href: string | null | undefined) => boolean;
  prefetchFromEventTarget: (target: EventTarget | null) => boolean;
  scheduleIdlePrefetch: (
    hrefs: readonly string[],
    options?: { timeoutMs?: number; maxCount?: number },
  ) => () => void;
  getStats: () => RoutePrefetchStats;
  reset: () => void;
}

const SLOW_EFFECTIVE_TYPES = new Set(['slow-2g', '2g']);

function defaultIsBrowserEnv(): boolean {
  return typeof window !== 'undefined' && typeof document !== 'undefined';
}

export function shouldSkipPrefetch(
  nav: NavigatorPrefetchLike | undefined = (globalThis as { navigator?: NavigatorPrefetchLike }).navigator,
  isBrowserEnv: () => boolean = defaultIsBrowserEnv,
): boolean {
  if (!isBrowserEnv()) return true;
  if ((globalThis as { __RWB_DISABLE_PREFETCH__?: boolean }).__RWB_DISABLE_PREFETCH__) {
    return true;
  }
  if (nav?.onLine === false) return true;
  const conn = nav?.connection;
  if (conn?.saveData) return true;
  const eff = String(conn?.effectiveType || '').toLowerCase();
  if (eff && SLOW_EFFECTIVE_TYPES.has(eff)) return true;
  return false;
}

export function normalizePrefetchHref(href: string | null | undefined): string {
  const trimmed = String(href || '').trim();
  if (!trimmed.startsWith('#/')) return '';
  const [pathOnly] = trimmed.split('?');
  return pathOnly.replace(/\/+$/, '').toLowerCase();
}

export function createRoutePrefetcher(
  resolveEntry: (href: string) => PrefetchableRouteEntry | null,
  options: RoutePrefetcherOptions = {},
): RoutePrefetcher {
  const prefetchedKeys = new Set<string>();
  const inflightEntries = new WeakSet<PrefetchableRouteEntry>();
  let skippedCount = 0;

  const getNavigator = (): NavigatorPrefetchLike | undefined =>
    options.navigator ?? (globalThis as { navigator?: NavigatorPrefetchLike }).navigator;

  const getIsBrowser = (): boolean =>
    options.isBrowserEnv ? options.isBrowserEnv() : defaultIsBrowserEnv();

  const prefetchHref = (href: string | null | undefined): boolean => {
    const normalized = normalizePrefetchHref(href);
    if (!normalized) return false;
    if (shouldSkipPrefetch(getNavigator(), getIsBrowser)) {
      skippedCount += 1;
      return false;
    }
    const entry = resolveEntry(String(href));
    if (!entry || entry.isResolved() || inflightEntries.has(entry)) {
      return false;
    }
    inflightEntries.add(entry);
    prefetchedKeys.add(normalized);
    void Promise.resolve()
      .then(() => entry.preload())
      .catch(() => {
        /* ignore transient prefetch errors; actual navigation retries */
      });
    return true;
  };

  const prefetchFromEventTarget = (target: EventTarget | null): boolean => {
    const el = target as Element | null;
    if (!el || typeof el.closest !== 'function') return false;
    const anchor = el.closest('a[href^="#/"]') as HTMLAnchorElement | null;
    if (!anchor || typeof anchor.getAttribute !== 'function') return false;
    const href = anchor.getAttribute('href');
    return href ? prefetchHref(href) : false;
  };

  const scheduleIdlePrefetch = (
    hrefs: readonly string[],
    idleOpts?: { timeoutMs?: number; maxCount?: number },
  ): (() => void) => {
    if (!hrefs.length || shouldSkipPrefetch(getNavigator(), getIsBrowser)) {
      skippedCount += 1;
      return () => {};
    }
    const host: IdleSchedulerLike | undefined =
      options.idleHost ?? (typeof window !== 'undefined' ? (window as unknown as IdleSchedulerLike) : undefined);
    // Strict FakeDOM / SSR safety: only schedule idle prefetch when real requestIdleCallback exists.
    if (!host || typeof host.requestIdleCallback !== 'function') {
      return () => {};
    }
    let cancelled = false;
    const maxCount = Math.max(1, idleOpts?.maxCount ?? 3);
    const timeout = Math.max(250, idleOpts?.timeoutMs ?? 2000);
    const handle = host.requestIdleCallback(
      (deadline) => {
        if (cancelled || shouldSkipPrefetch(getNavigator(), getIsBrowser)) return;
        let launched = 0;
        for (const href of hrefs) {
          if (launched >= maxCount) break;
          if (!deadline?.didTimeout && typeof deadline?.timeRemaining === 'function' && deadline.timeRemaining() < 4) {
            break;
          }
          if (prefetchHref(href)) {
            launched += 1;
          }
        }
      },
      { timeout },
    );
    return () => {
      cancelled = true;
      if (typeof host.cancelIdleCallback === 'function') {
        try {
          host.cancelIdleCallback(handle);
        } catch {
          /* ignore cancel errors on teardown */
        }
      }
    };
  };

  const getStats = (): RoutePrefetchStats => ({
    prefetched: Array.from(prefetchedKeys),
    skippedCount,
  });

  const reset = (): void => {
    prefetchedKeys.clear();
    skippedCount = 0;
  };

  return {
    prefetchHref,
    prefetchFromEventTarget,
    scheduleIdlePrefetch,
    getStats,
    reset,
  };
}
