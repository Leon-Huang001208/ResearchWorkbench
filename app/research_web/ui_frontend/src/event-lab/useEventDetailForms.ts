import { useEffect, useState } from 'react';
import type { EventLabDetailModel } from '../workspace-types';

export function useEventDetailForms(detail: EventLabDetailModel) {
  const event = detail.event;
  const [revTitle, setRevTitle] = useState(event?.title || '');
  const [revCategory, setRevCategory] = useState(event?.category || 'macro');
  const [revPrecision, setRevPrecision] = useState(event?.datePrecision || 'day');
  const [revStart, setRevStart] = useState(event?.occurrenceStart || '');
  const [revEnd, setRevEnd] = useState(event?.occurrenceEnd || '');
  const [revLifecycle, setRevLifecycle] = useState(event?.lifecycle || 'occurred');
  const [revMarkets, setRevMarkets] = useState<string[]>(event?.markets || []);
  const [revDescription, setRevDescription] = useState(event?.description || '');
  const [revReason, setRevReason] = useState('');

  const [splitTitle0, setSplitTitle0] = useState(event?.title || '');
  const [splitStart0, setSplitStart0] = useState(event?.occurrenceStart || '');
  const [splitEnd0, setSplitEnd0] = useState(event?.occurrenceEnd || '');
  const [splitTitle1, setSplitTitle1] = useState(event?.title || '');
  const [splitStart1, setSplitStart1] = useState(event?.occurrenceStart || '');
  const [splitEnd1, setSplitEnd1] = useState(event?.occurrenceEnd || '');
  const [splitReason, setSplitReason] = useState('');

  useEffect(() => {
    setRevTitle(event?.title || '');
    setRevCategory(event?.category || 'macro');
    setRevPrecision(event?.datePrecision || 'day');
    setRevStart(event?.occurrenceStart || '');
    setRevEnd(event?.occurrenceEnd || '');
    setRevLifecycle(event?.lifecycle || 'occurred');
    setRevMarkets(event?.markets || []);
    setRevDescription(event?.description || '');
    setRevReason('');
    setSplitTitle0(event?.title || '');
    setSplitStart0(event?.occurrenceStart || '');
    setSplitEnd0(event?.occurrenceEnd || '');
    setSplitTitle1(event?.title || '');
    setSplitStart1(event?.occurrenceStart || '');
    setSplitEnd1(event?.occurrenceEnd || '');
    setSplitReason('');
  }, [detail.id, detail.revision, event?.title, event?.occurrenceStart, event?.occurrenceEnd]);

  const toggleRevMarket = (marketId: string, checked: boolean) => {
    setRevMarkets((prev) =>
      checked ? [...new Set([...prev, marketId])] : prev.filter((m) => m !== marketId),
    );
  };

  const buildRevisePayload = () => {
    if (!detail.id || !revMarkets.length) return null;
    return {
      eventId: detail.id,
      expectedRevision: detail.revision ?? event?.revision ?? 1,
      title: revTitle,
      category: revCategory,
      occurrenceStart: revStart,
      occurrenceEnd: revEnd || null,
      datePrecision: revPrecision,
      markets: revMarkets,
      lifecycle: revLifecycle,
      description: revDescription,
      reason: revReason,
    };
  };

  const buildSplitPayload = () => {
    if (!detail.id) return null;
    return {
      eventId: detail.id,
      expectedRevision: detail.revision ?? event?.revision ?? 1,
      reason: splitReason,
      children: [
        {
          title: splitTitle0,
          occurrenceStart: splitStart0,
          occurrenceEnd: splitEnd0 || null,
        },
        {
          title: splitTitle1,
          occurrenceStart: splitStart1,
          occurrenceEnd: splitEnd1 || null,
        },
      ],
    };
  };

  return {
    revTitle,
    setRevTitle,
    revCategory,
    setRevCategory,
    revPrecision,
    setRevPrecision,
    revStart,
    setRevStart,
    revEnd,
    setRevEnd,
    revLifecycle,
    setRevLifecycle,
    revMarkets,
    toggleRevMarket,
    revDescription,
    setRevDescription,
    revReason,
    setRevReason,
    splitTitle0,
    setSplitTitle0,
    splitStart0,
    setSplitStart0,
    splitEnd0,
    setSplitEnd0,
    splitTitle1,
    setSplitTitle1,
    splitStart1,
    setSplitStart1,
    splitEnd1,
    setSplitEnd1,
    splitReason,
    setSplitReason,
    buildRevisePayload,
    buildSplitPayload,
  };
}

export type EventDetailFormsState = ReturnType<typeof useEventDetailForms>;
