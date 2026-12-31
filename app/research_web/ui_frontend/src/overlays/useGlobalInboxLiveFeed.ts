import { useEffect, useRef, useState } from 'react';
import { GLOBAL_INBOX_TOGGLE_EVENT, type RawInboxEvent } from '../GlobalInboxDrawer';
import { fetchLiveWorkspaceFeed, isLiveHttpRuntime } from '../live-inbox-feed';
import type { OverlaysHostProps } from '../workspace-types';

export function useGlobalInboxLiveFeed(globalInbox: OverlaysHostProps['globalInbox']) {
  const [localOpen, setLocalOpen] = useState(false);
  const hasExternalEvents = Array.isArray(globalInbox?.events);
  const canAutoFetch = !hasExternalEvents && isLiveHttpRuntime();
  const [liveEvents, setLiveEvents] = useState<RawInboxEvent[]>([]);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [failedSources, setFailedSources] = useState<string[]>([]);
  const loadedOnceRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadFeed = async (force = false, signal?: AbortSignal) => {
    if (!canAutoFetch) return;
    if (!loadedOnceRef.current) setLoading(true);
    else setRefreshing(true);
    try {
      const snap = await fetchLiveWorkspaceFeed({ force, signal });
      if (signal?.aborted || !mountedRef.current) return;
      loadedOnceRef.current = true;
      setLiveEvents(snap.events);
      setFailedSources(snap.failedSources);
    } finally {
      if (!signal?.aborted && mountedRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  };

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onToggle = (event: Event) => {
      const detail = (event as CustomEvent<{ open?: boolean; toggle?: boolean }>).detail;
      if (typeof detail?.open === 'boolean') {
        setLocalOpen(detail.open);
      } else {
        setLocalOpen((prev) => !prev);
      }
    };
    window.addEventListener(GLOBAL_INBOX_TOGGLE_EVENT, onToggle);
    return () => window.removeEventListener(GLOBAL_INBOX_TOGGLE_EVENT, onToggle);
  }, []);

  useEffect(() => {
    if (!canAutoFetch) return;
    const controller = new AbortController();
    void loadFeed(false, controller.signal);
    return () => controller.abort();
  }, [canAutoFetch]);

  const controlledOpen = globalInbox?.open;
  const open = typeof controlledOpen === 'boolean' ? controlledOpen || localOpen : localOpen;

  useEffect(() => {
    if (!open || !canAutoFetch) return;
    const controller = new AbortController();
    void loadFeed(true, controller.signal);
    return () => controller.abort();
  }, [open, canAutoFetch]);

  return {
    open,
    events: hasExternalEvents ? globalInbox!.events! : liveEvents,
    loading: canAutoFetch && loading,
    refreshing: canAutoFetch && refreshing,
    failedSources: canAutoFetch ? failedSources : [],
    onRefresh: canAutoFetch
      ? () => {
          void loadFeed(true);
        }
      : undefined,
    onClose: () => {
      setLocalOpen(false);
      globalInbox?.onClose?.();
    },
  };
}
