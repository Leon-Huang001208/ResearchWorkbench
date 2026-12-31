import { useEffect, useState } from 'react';
import type {
  EventLabFilterState,
  EventLabSectionProps,
  EventLabSourceItem,
} from '../workspace-types';

export interface EventCreateFormState {
  title: string;
  category: string;
  occurrenceStart: string;
  occurrenceEnd: string;
  lifecycle: string;
  markets: string[];
  description: string;
}

export type EventLinksFormState = {
  bundle_id: string;
  index_calendar_ref: string;
  proxy_ref: string;
  proxy_prices_ref: string;
  proxy_calendar_ref: string;
  factor_inputs_ref: string;
};

interface UseEventLabStateArgs {
  filters: EventLabFilterState;
  sources: EventLabSourceItem[];
  scheduleSource: string;
  scheduleDraft?: EventLabSectionProps['scheduleDraft'];
  indices: NonNullable<EventLabSectionProps['indices']>;
  onFilterChange?: EventLabSectionProps['onFilterChange'];
  onApplyFilters?: EventLabSectionProps['onApplyFilters'];
}

export function useEventLabState({
  filters,
  sources,
  scheduleSource,
  scheduleDraft,
  indices,
  onFilterChange,
  onApplyFilters,
}: UseEventLabStateArgs) {
  const [filterDraft, setFilterDraft] = useState<EventLabFilterState>(filters);
  const [mergeTitle, setMergeTitle] = useState('');
  const [mergeReason, setMergeReason] = useState('');
  const [createForm, setCreateForm] = useState<EventCreateFormState>({
    title: '',
    category: 'macro',
    occurrenceStart: '',
    occurrenceEnd: '',
    lifecycle: 'announced',
    markets: [],
    description: '',
  });
  const [sourceRefreshId, setSourceRefreshId] = useState(sources[0]?.id || '');
  const [sourceRefreshYear, setSourceRefreshYear] = useState('');
  const [schedEnabled, setSchedEnabled] = useState(Boolean(scheduleDraft?.enabled));
  const [schedInterval, setSchedInterval] = useState(
    String(scheduleDraft?.intervalHours ?? 24),
  );
  const [importPriceChoice, setImportPriceChoice] = useState('');
  const [calBundleId, setCalBundleId] = useState('');
  const [calChoice, setCalChoice] = useState('');
  const [calFreezeId, setCalFreezeId] = useState('');
  const [nativeChoice, setNativeChoice] = useState('');
  const [nativeIndexId, setNativeIndexId] = useState(indices[0]?.value || '');
  const [nativeProxyRef, setNativeProxyRef] = useState('');
  const [linksState, setLinksState] = useState<EventLinksFormState>({
    bundle_id: '',
    index_calendar_ref: '',
    proxy_ref: '',
    proxy_prices_ref: '',
    proxy_calendar_ref: '',
    factor_inputs_ref: '',
  });
  const [evalBatchId, setEvalBatchId] = useState('');
  const [evalAck, setEvalAck] = useState(false);
  const [scoreInputsId, setScoreInputsId] = useState('');
  const [scoreValidationId, setScoreValidationId] = useState('');
  const [scoreOverlayIds, setScoreOverlayIds] = useState<string[]>([]);

  useEffect(() => {
    setFilterDraft(filters);
  }, [filters.period, filters.market, filters.category, filters.start, filters.end, filters.q]);

  useEffect(() => {
    if (sources.length && !sources.some((s) => s.id === sourceRefreshId)) {
      setSourceRefreshId(sources[0].id);
    }
  }, [sources, sourceRefreshId]);

  useEffect(() => {
    if (!nativeIndexId && indices[0]?.value) {
      setNativeIndexId(indices[0].value);
    }
  }, [indices, nativeIndexId]);

  useEffect(() => {
    setSchedEnabled(Boolean(scheduleDraft?.enabled));
    if (scheduleDraft?.intervalHours !== undefined) {
      setSchedInterval(String(scheduleDraft.intervalHours));
    }
  }, [scheduleSource, scheduleDraft?.enabled, scheduleDraft?.intervalHours]);

  const updateFilterField = (key: keyof EventLabFilterState, val: string) => {
    const next = { ...filterDraft, [key]: val };
    setFilterDraft(next);
    onFilterChange?.(next);
  };

  const hasActiveTimelineFilters = Boolean(
    (filterDraft.period && filterDraft.period !== 'future') ||
      filterDraft.market ||
      filterDraft.category ||
      filterDraft.start ||
      filterDraft.end ||
      (filterDraft.q || '').trim(),
  );

  const clearTimelineFilters = () => {
    const reset: EventLabFilterState = {
      period: 'future',
      market: '',
      category: '',
      start: '',
      end: '',
      q: '',
    };
    setFilterDraft(reset);
    onFilterChange?.(reset);
    onApplyFilters?.(reset);
  };

  const toggleCreateMarket = (code: string, checked: boolean) => {
    setCreateForm((prev) => ({
      ...prev,
      markets: checked
        ? [...new Set([...prev.markets, code])]
        : prev.markets.filter((m) => m !== code),
    }));
  };

  const toggleScoreOverlay = (id: string, checked: boolean) => {
    setScoreOverlayIds((prev) =>
      checked ? [...new Set([...prev, id])] : prev.filter((item) => item !== id),
    );
  };

  return {
    filterDraft,
    updateFilterField,
    hasActiveTimelineFilters,
    clearTimelineFilters,
    mergeTitle,
    setMergeTitle,
    mergeReason,
    setMergeReason,
    createForm,
    setCreateForm,
    toggleCreateMarket,
    sourceRefreshId,
    setSourceRefreshId,
    sourceRefreshYear,
    setSourceRefreshYear,
    schedEnabled,
    setSchedEnabled,
    schedInterval,
    setSchedInterval,
    importPriceChoice,
    setImportPriceChoice,
    calBundleId,
    setCalBundleId,
    calChoice,
    setCalChoice,
    calFreezeId,
    setCalFreezeId,
    nativeChoice,
    setNativeChoice,
    nativeIndexId,
    setNativeIndexId,
    nativeProxyRef,
    setNativeProxyRef,
    linksState,
    setLinksState,
    evalBatchId,
    setEvalBatchId,
    evalAck,
    setEvalAck,
    scoreInputsId,
    setScoreInputsId,
    scoreValidationId,
    setScoreValidationId,
    scoreOverlayIds,
    toggleScoreOverlay,
  };
}
