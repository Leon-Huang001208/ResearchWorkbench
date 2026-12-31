import type { WorkspaceNotice, WorkspaceOption } from './common';

export type EventLabViewKind = 'timeline' | 'studies' | 'scores';

export interface EventLabFilterState {
  period?: string;
  market?: string;
  category?: string;
  start?: string;
  end?: string;
  q?: string;
}

export interface EventLabRecord {
  id: string;
  revision?: number;
  title: string;
  category?: string;
  occursAt?: string;
  occurrenceStart?: string;
  occurrenceEnd?: string | null;
  datePrecision?: string;
  markets?: string[];
  lifecycle?: string;
  admission?: string;
  status?: string;
  supersededBy?: string | null;
  description?: string;
  firstObserved?: string;
  sourcePublishedAt?: string;
  specTitle?: string;
  indexId?: string;
  scoreStatus?: string;
  researchScore?: number | string | null;
}

export interface EventLabSourceItem {
  id: string;
  name?: string;
  label?: string;
  enabled?: boolean;
  requiresCredentials?: boolean;
  coverageEnd?: string;
  schedule?: {
    revision?: number;
    enabled?: boolean;
    intervalHours?: number;
  };
}

export interface EventLabReferenceItem {
  id: string;
  revision?: number;
  title: string;
  label?: string;
  priceRole?: string;
  role?: string;
  indexId?: string;
  status?: string;
  latestAsOf?: string;
}

export interface EventLabSourceChoice {
  kind: 'prices' | 'calendar' | 'native';
  sessionId: string;
  datasetId: string;
  title: string;
  indexId?: string;
  nativeKind?: string;
}

export interface EventLabStudyDraft {
  familyId?: string;
  title?: string;
  indexId?: string;
  bundleId?: string;
  role?: string;
  family?: string;
  rule?: string;
  direction?: string;
  freezeId?: string;
}

export interface EventLabWindowStat {
  rule: string;
  ruleLabel: string;
  n: number;
  mean: number | null;
  median: number | null;
  down: number;
}

export interface EventLabDetailModel {
  id?: string;
  revision?: number;
  kind:
    | 'event_detail'
    | 'event_historical'
    | 'event_versions'
    | 'event_split'
    | 'study_history'
    | 'event_decisions'
    | 'result';
  title: string;
  validationStatus?: string;
  calendarBasis?: string;
  event?: EventLabRecord;
  summaryRows?: EventLabWindowStat[];
  historyRuns?: Array<{ id: string; label: string }>;
  versions?: Array<{ revision: number; title: string; revisionReason?: string }>;
  splitChildren?: Array<{ id: string; title: string; revision: number }>;
  exportJsonHref?: string;
  exportCsvHref?: string;
  canContinueSource?: boolean;
  rawJson?: string;
}

export interface EventLabSectionPropsContract {
  view: EventLabViewKind;
  title?: string;
  subtitle?: string;
  notices?: WorkspaceNotice[];
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  message?: string | null;
  views?: Array<{ id: EventLabViewKind; label: string; href: string; active?: boolean }>;
  filters?: EventLabFilterState;
  rows?: EventLabRecord[];
  selectedIds?: string[];
  hasMore?: boolean;
  sources?: EventLabSourceItem[];
  scheduleSource?: string;
  scheduleDraft?: { expectedRevision?: number; enabled?: boolean; intervalHours?: number };
  indices?: WorkspaceOption[];
  bundles?: EventLabReferenceItem[];
  freezes?: EventLabReferenceItem[];
  sourceChoices?: EventLabSourceChoice[];
  choices?: {
    calendars?: EventLabReferenceItem[];
    proxies?: EventLabReferenceItem[];
    prices?: EventLabReferenceItem[];
    inputs?: EventLabReferenceItem[];
    validations?: EventLabReferenceItem[];
  };
  families?: Record<string, string[]>;
  studyDraft?: EventLabStudyDraft;
  studySelection?: string[];
  validationBatches?: EventLabReferenceItem[];
  detail?: EventLabDetailModel | null;
  onFilterChange?: (filters: EventLabFilterState) => void;
  onApplyFilters?: (filters: EventLabFilterState) => void;
  onSelectEvent?: (eventId: string, selected?: boolean) => void;
  onOpenEventDetail?: (eventId: string) => void;
  onConfirmEvent?: (eventIds: string[]) => void;
  onRejectEvent?: (eventIds: string[]) => void;
  onFreezeEvent?: (eventIds: string[]) => void;
  onOpenCoverage?: () => void;
  onLoadMore?: () => void;
  onCreateEvent?: (payload: {
    title: string;
    category: string;
    occurrenceStart: string;
    occurrenceEnd?: string | null;
    markets: string[];
    lifecycle: string;
    description?: string;
  }) => void;
  onMergeEvents?: (payload: { title: string; reason: string }) => void;
  onReviseEvent?: (payload: {
    eventId: string;
    expectedRevision: number;
    title: string;
    category: string;
    occurrenceStart: string;
    occurrenceEnd?: string | null;
    datePrecision: string;
    markets: string[];
    lifecycle: string;
    description?: string;
    reason: string;
  }) => void;
  onSplitEvent?: (payload: {
    eventId: string;
    expectedRevision: number;
    reason: string;
    children: Array<{ title: string; occurrenceStart: string; occurrenceEnd?: string | null }>;
  }) => void;
  onViewEventVersions?: (eventId: string) => void;
  onViewEventVersion?: (eventId: string, revision: number) => void;
  onViewLatestEvent?: (eventId: string) => void;
  onRefreshSource?: (payload: { source: string; year?: number }) => void;
  onSelectScheduleSource?: (sourceId: string) => void;
  onSaveSchedule?: (payload: { source: string; enabled: boolean; intervalHours: number }) => void;
  onContinueSource?: (jobId: string) => void;
  onStudyDraftChange?: (patch: Partial<EventLabStudyDraft>) => void;
  onCreateStudy?: (draft: EventLabStudyDraft) => void;
  onImportStudySource?: (
    kind: 'prices' | 'calendar' | 'native' | 'link',
    payload: Record<string, string>,
  ) => void;
  onAnalyzeStudy?: (studyId: string) => void;
  onPreflightStudy?: (studyId: string) => void;
  onViewStudyDetail?: (studyId: string) => void;
  onViewStudyHistory?: (studyId: string) => void;
  onViewStudyRun?: (runId: string) => void;
  onToggleStudySelection?: (studyId: string, selected: boolean) => void;
  onSealStudies?: (studyIds: string[]) => void;
  onEvaluateBatch?: (batchId: string, acknowledged: boolean) => void;
  onRunStudy?: (payload: { inputsId: string; validationId?: string; overlayIds?: string[] }) => void;
  onViewScoreDetail?: (runId: string) => void;
  onCloseDetail?: () => void;
  onSubmitAction?: (action: string, payload?: Record<string, unknown>) => void;
}
