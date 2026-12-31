import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { notifyToast } from '../../components';
import {
  findInvalidAsOfError,
  normalizeSegments,
  serializeComposerSegments,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../../FinGPTRichComposer';
import { cleanHarnessDisplayName } from '../../icons';
import type {
  CollaborationWorkerSelection,
  CompareWindowId,
  FinGPTM2Api,
  MentionTickerItem,
  ReferencedTickerPayload,
} from '../../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../../workspace-types';
import { DEFAULT_COMPARE_WINDOW } from '../FinGPTCompareBar';
import type { QueuedFollowUp } from '../FinGPTComposer';
import { synthesizePromptFromQuotes } from '../fingpt-helpers';

export interface UseTerminalQueueAndCompareArgs {
  sessionId?: string;
  m2Enabled: boolean;
  local: boolean;
  deepResearch: boolean;
  running: boolean;
  enabled: boolean;
  canSteer: boolean;
  steering: boolean;
  resuming: boolean;
  canStop: boolean;
  status: string;
  runError: string;
  errorReading: boolean;
  harnessPickerData?: FinGPTWorkspaceProps['harnessPickerData'];
  m2ApiRef: React.MutableRefObject<FinGPTM2Api | undefined>;
  composerRef: React.RefObject<FinGPTRichComposerHandle | null>;
  composerSegments: ComposerSegment[];
  referencedTickers: ReferencedTickerPayload[];
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
  syncDraftToHost: (nextPlainText: string) => void;
  setAsOfError: React.Dispatch<React.SetStateAction<string>>;
  setPlanMode: React.Dispatch<React.SetStateAction<boolean>>;
  toggleDeepResearch: (next?: boolean) => void;
  cancel: () => Promise<void>;
  run: (action: () => void | Promise<void>) => Promise<void>;
  submitRef: React.MutableRefObject<
    (overrideQuestion?: string, overrideSegments?: ComposerSegment[], submitOpts?: { preserveComposer?: boolean }) => void
  >;
  submitSteerRef: React.MutableRefObject<
    (instructionText?: string, overrideSegments?: ComposerSegment[]) => Promise<boolean>
  >;
}

export function useTerminalQueueAndCompare({
  sessionId,
  m2Enabled,
  local,
  deepResearch,
  running,
  enabled,
  canSteer,
  steering,
  resuming,
  canStop,
  status,
  runError,
  errorReading,
  harnessPickerData,
  m2ApiRef,
  composerRef,
  composerSegments,
  referencedTickers,
  setComposerSegments,
  syncDraftToHost,
  setAsOfError,
  setPlanMode,
  toggleDeepResearch,
  cancel,
  run,
  submitRef,
  submitSteerRef,
}: UseTerminalQueueAndCompareArgs) {
  const [compareMode, setCompareMode] = useState(false);
  const [compareTickers, setCompareTickers] = useState<ReferencedTickerPayload[]>([]);
  const [compareWindow, setCompareWindow] = useState<CompareWindowId>(DEFAULT_COMPARE_WINDOW);
  const [compareStartDate, setCompareStartDate] = useState('');
  const [compareEndDate, setCompareEndDate] = useState('');

  const [queuedBySession, setQueuedBySession] = useState<Record<string, QueuedFollowUp[]>>({});
  const queuedBySessionRef = useRef<Record<string, QueuedFollowUp[]>>(queuedBySession);
  queuedBySessionRef.current = queuedBySession;
  const autoDequeueArmedSessionRef = useRef<string | null>(null);
  const queueSessionKey = sessionId || '__new__';
  const queuedFollowUps = queuedBySession[queueSessionKey] || [];

  const [collabEnabled, setCollabEnabled] = useState(false);
  const [collabWorkers, setCollabWorkers] = useState<CollaborationWorkerSelection[]>([]);
  const [collabPickerOpen, setCollabPickerOpen] = useState(false);
  const [collabModelMenuId, setCollabModelMenuId] = useState('');

  useEffect(() => {
    autoDequeueArmedSessionRef.current = null;
    setCompareMode(false);
    setCompareTickers([]);
    setCompareWindow(DEFAULT_COMPARE_WINDOW);
    setCompareStartDate('');
    setCompareEndDate('');
    setCollabPickerOpen(false);
    setCollabModelMenuId('');
  }, [sessionId]);

  const toggleCompareMode = (next: boolean) => {
    if (next) {
      setPlanMode(false);
      if (deepResearch) toggleDeepResearch(false);
      // Lift any inline ticker tokens already in composer straight into CompareBar's dedicated pool (no duplication)
      setComposerSegments((prev) => {
        const lifted: ReferencedTickerPayload[] = [];
        const kept: ComposerSegment[] = [];
        for (const seg of prev) {
          if (seg.kind === 'ticker' && seg.symbol) {
            lifted.push({
              symbol: seg.symbol,
              name: seg.label || seg.symbol,
              market: seg.market,
              asset_type: seg.asset_type,
            });
          } else {
            kept.push(seg);
          }
        }
        if (lifted.length > 0) {
          setCompareTickers((cur) => {
            const seen = new Set(cur.map((t) => t.symbol.toUpperCase()));
            const merged = [...cur];
            for (const item of lifted) {
              const key = item.symbol.toUpperCase();
              if (!seen.has(key) && merged.length < 6) {
                seen.add(key);
                merged.push(item);
              }
            }
            return merged;
          });
          const nextSegs = normalizeSegments(kept);
          syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
          return nextSegs;
        }
        return prev;
      });
    } else {
      setCompareTickers([]);
      setCompareWindow(DEFAULT_COMPARE_WINDOW);
      setCompareStartDate('');
      setCompareEndDate('');
    }
    setCompareMode(next);
  };

  const handleSelectCompareTimeframe = useCallback(
    (next: { window: CompareWindowId; startDate?: string; endDate?: string }) => {
      setCompareWindow(next.window);
      setCompareStartDate(next.window === 'custom' ? next.startDate || '' : '');
      setCompareEndDate(next.window === 'custom' ? next.endDate || '' : '');
    },
    [],
  );

  const handlePickCompareTicker = useCallback((ticker: ReferencedTickerPayload) => {
    const sym = ticker.symbol.trim().toUpperCase();
    if (!sym) return;
    setCompareTickers((prev) => {
      if (prev.some((x) => x.symbol.trim().toUpperCase() === sym) || prev.length >= 6) return prev;
      return [
        ...prev,
        {
          symbol: ticker.symbol.trim(),
          name: ticker.name || ticker.symbol.trim(),
          market: ticker.market,
          asset_type: ticker.asset_type,
        },
      ];
    });
  }, []);

  const handleSearchCompareTickers = useCallback(
    async (query: string, signal?: AbortSignal): Promise<MentionTickerItem[]> => {
      const api = m2ApiRef.current;
      if (!api?.searchMentions) return [];
      try {
        const resp = await api.searchMentions(query, { sessionId, limit: 12, signal });
        return Array.isArray(resp?.tickers) ? resp.tickers : [];
      } catch {
        return [];
      }
    },
    [sessionId],
  );

  const handleDoneCompareSearch = useCallback(() => {
    requestAnimationFrame(() => composerRef.current?.focus());
  }, []);

  const handleRemoveCompareTicker = (symbol: string) => {
    const target = symbol.trim().toUpperCase();
    setCompareTickers((prev) => prev.filter((item) => item.symbol.trim().toUpperCase() !== target));
    setComposerSegments((prev) => {
      const next = normalizeSegments(
        prev.filter((seg) => !(seg.kind === 'ticker' && String(seg.symbol || '').trim().toUpperCase() === target)),
      );
      syncDraftToHost(serializeComposerSegments(next).plainText);
      return next;
    });
  };

  const activeCompareTickers = useMemo(() => {
    const merged = compareMode ? [...compareTickers, ...referencedTickers] : referencedTickers;
    const seen = new Set<string>();
    const out: ReferencedTickerPayload[] = [];
    for (const item of merged) {
      const key = String(item.symbol || '').trim().toUpperCase();
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(item);
    }
    return out;
  }, [compareMode, compareTickers, referencedTickers]);

  const enqueueFollowUp = () => {
    const invalidErr = findInvalidAsOfError(composerSegments);
    if (invalidErr) {
      setAsOfError(invalidErr);
      return;
    }
    const serialized = serializeComposerSegments(composerSegments);
    const displayText =
      serialized.prompt.trim() ||
      serialized.plainText.trim() ||
      (serialized.focusSelections.length > 0 ? synthesizePromptFromQuotes(serialized.focusSelections) : '');
    if (!displayText) return;
    const snapshotSegments = composerSegments.map((seg) => ({ ...seg }));
    const nextItem: QueuedFollowUp = {
      id: `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
      text: displayText,
      segments: snapshotSegments,
      createdAt: Date.now(),
      expanded: false,
    };
    setQueuedBySession((prev) => ({
      ...prev,
      [queueSessionKey]: [...(prev[queueSessionKey] || []), nextItem],
    }));
    setAsOfError('');
    setComposerSegments([]);
    syncDraftToHost('');
    requestAnimationFrame(() => composerRef.current?.focus());
  };

  const handleRemoveQueuedItem = (id: string) => {
    setQueuedBySession((prev) => {
      const cur = prev[queueSessionKey] || [];
      const filtered = cur.filter((x) => x.id !== id);
      if (filtered.length === cur.length) return prev;
      if (filtered.length === 0) {
        const next = { ...prev };
        delete next[queueSessionKey];
        return next;
      }
      return { ...prev, [queueSessionKey]: filtered };
    });
  };

  const handleToggleQueueExpand = (id: string) => {
    setQueuedBySession((prev) => {
      const cur = prev[queueSessionKey] || [];
      return {
        ...prev,
        [queueSessionKey]: cur.map((x) => (x.id === id ? { ...x, expanded: !x.expanded } : x)),
      };
    });
  };

  const handleEditQueuedItem = (item: QueuedFollowUp) => {
    handleRemoveQueuedItem(item.id);
    const restored = item.segments.map((seg) => ({ ...seg }));
    setComposerSegments(restored);
    syncDraftToHost(serializeComposerSegments(restored).plainText);
    setAsOfError('');
    requestAnimationFrame(() => composerRef.current?.focus());
  };

  const handleSendQueuedNow = (item: QueuedFollowUp) => {
    const key = queueSessionKey;
    handleRemoveQueuedItem(item.id);
    if (canSteer) {
      void submitSteerRef.current(item.text, item.segments).then((ok) => {
        if (!ok) {
          setQueuedBySession((prev) => ({
            ...prev,
            [key]: [item, ...(prev[key] || [])],
          }));
        }
      });
      return;
    }
    if (enabled && !errorReading) {
      submitRef.current(undefined, item.segments, { preserveComposer: true });
    }
  };

  const handleCancelRun = () => {
    autoDequeueArmedSessionRef.current = null;
    void run(cancel);
  };

  useEffect(() => {
    if (running) {
      if (!steering && !resuming) {
        autoDequeueArmedSessionRef.current = queueSessionKey;
      }
      return;
    }
    if (autoDequeueArmedSessionRef.current !== queueSessionKey) return;
    if (steering || resuming || canStop) return;
    const failedOrStopped =
      Boolean(runError) ||
      Boolean(errorReading) ||
      status === 'cancelled' ||
      status === 'failed' ||
      status === 'interrupted';
    if (failedOrStopped) {
      autoDequeueArmedSessionRef.current = null;
      return;
    }
    if (status !== 'completed') return;
    if (!enabled || local) return;
    autoDequeueArmedSessionRef.current = null;
    const queue = queuedBySessionRef.current[queueSessionKey];
    if (!queue || queue.length === 0) return;
    const nextItem = queue[0];
    setQueuedBySession((prev) => {
      const cur = prev[queueSessionKey] || [];
      const filtered = cur.filter((x) => x.id !== nextItem.id);
      if (filtered.length === 0) {
        const next = { ...prev };
        delete next[queueSessionKey];
        return next;
      }
      return { ...prev, [queueSessionKey]: filtered };
    });
    submitRef.current(undefined, nextItem.segments, { preserveComposer: true });
  }, [running, status, runError, errorReading, canStop, enabled, local, steering, resuming, queueSessionKey]);

  const readyCollabProviders = (harnessPickerData?.providers || []).filter((prov) => prov.available && !prov.disabled);
  const isCollabAvailable = Boolean(m2Enabled && !local);
  const activeCollabWorkers = isCollabAvailable && collabEnabled ? collabWorkers : [];

  const toggleCollabWorker = (prov: { id: string; name: string; defaultModel?: string; models?: Array<{ id: string }> }) => {
    const cleanName = cleanHarnessDisplayName(prov.name) || prov.id;
    const defaultModel = prov.defaultModel || prov.models?.[0]?.id || undefined;
    setCollabWorkers((prev) => {
      const exists = prev.some((w) => w.harnessId === prov.id);
      if (exists) {
        const next = prev.filter((w) => w.harnessId !== prov.id);
        if (!next.length) setCollabEnabled(false);
        return next;
      }
      if (prev.length >= 2) {
        notifyToast('最多选择 2 个协作者底座');
        return prev;
      }
      setCollabEnabled(true);
      return [...prev, { harnessId: prov.id, harnessName: cleanName, ...(defaultModel ? { model: defaultModel } : {}) }];
    });
  };

  const updateCollabWorkerModel = (harnessId: string, modelId: string) => {
    setCollabWorkers((prev) => prev.map((w) => (w.harnessId === harnessId ? { ...w, model: modelId || undefined } : w)));
    setCollabModelMenuId('');
  };

  const clearCollabWorkers = () => {
    setCollabWorkers([]);
    setCollabEnabled(false);
    setCollabModelMenuId('');
  };

  return {
    compareMode,
    setCompareMode,
    compareTickers,
    setCompareTickers,
    compareWindow,
    compareStartDate,
    compareEndDate,
    activeCompareTickers,
    toggleCompareMode,
    handleSelectCompareTimeframe,
    handlePickCompareTicker,
    handleSearchCompareTickers,
    handleDoneCompareSearch,
    handleRemoveCompareTicker,
    queuedFollowUps,
    enqueueFollowUp,
    handleRemoveQueuedItem,
    handleToggleQueueExpand,
    handleEditQueuedItem,
    handleSendQueuedNow,
    handleCancelRun,
    collabEnabled,
    collabWorkers,
    collabPickerOpen,
    setCollabPickerOpen,
    collabModelMenuId,
    setCollabModelMenuId,
    readyCollabProviders,
    isCollabAvailable,
    activeCollabWorkers,
    toggleCollabWorker,
    updateCollabWorkerModel,
    clearCollabWorkers,
  };
}
