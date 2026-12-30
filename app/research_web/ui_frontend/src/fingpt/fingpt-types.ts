import type React from 'react';
import type { ResearchExport } from '../FinGPTExport';
import type { FinGPTWorkspaceProps } from '../workspace-types';
import type {
  AiNoteGroup,
  AiNoteItem,
  CollaborationConfig,
  CollaborationMeta,
  CompareBundle,
  CompareOptionsPayload,
  ConfirmedOutlineInput,
  CrossReviewMeta,
  FinGPTM2Api,
  FinGPTM3Api,
  FocusSelection,
  InlineTokenPayload,
  MountedCapabilities,
  QualitySummary,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
  ResearchStudyItem,
  ResearchTimelineItem,
  SessionOrganization,
  TodoProgress,
  TodoTreeTopic,
  UserNotesState,
  WorkspaceFileItem,
} from '../fingpt-m2-types';

export type Source = {
  id: string;
  title: string;
  url?: string;
  provider?: string;
  asof?: string;
  accessedAt?: string;
  sourceKind?: 'datahub' | 'web' | 'document';
  turnId?: string;
  excerpt?: string;
  channel?: string;
  datasetId?: string;
  row_offset?: number;
  cached?: boolean;
  count?: number;
  visitCount?: number;
  collabBranchId?: string;
  agentLabel?: string;
  harnessId?: string;
  modelId?: string;
};

export type Step = {
  title: string;
  detail?: string;
  args?: string;
  status: string;
  kind?: string;
  name?: string;
  innerToolName?: string;
  skillId?: string;
  skillName?: string;
  sourceIds?: string[];
  callId?: string;
  at?: number;
  ms?: number;
  subId?: string;
  seq?: number;
  reason?: string;
  hint?: string;
  group?: string;
  pct?: number;
  turnId?: string;
  collabBranchId?: string;
  agentLabel?: string;
  harnessId?: string;
  modelId?: string;
};

export type TurnTokenUsage = {
  inputTokens?: number | null;
  outputTokens?: number | null;
  cacheReadTokens?: number | null;
  totalTokens?: number | null;
};

export type TurnMeta = {
  turnId?: string;
  turnKind?: string;
  harnessId?: string;
  harnessName?: string;
  model?: string;
  reasoningEffort?: string;
  transportUsed?: string;
  mode?: string;
  deepResearch?: boolean;
  planFirst?: boolean;
  compareMode?: boolean;
  compareOptions?: CompareOptionsPayload;
  compareBundle?: CompareBundle;
  confirmedOutline?: ConfirmedOutlineInput;
  status?: string;
  error?: string;
  resumedNative?: boolean;
  handoffApplied?: boolean;
  durationMs?: number | null;
  startedAt?: string;
  completedAt?: string;
  tokenUsage?: TurnTokenUsage | null;
  crossReviewMeta?: CrossReviewMeta;
  collaborationMeta?: CollaborationMeta;
};

export type WorkspaceFile = WorkspaceFileItem;
export type Study = ResearchStudyItem;
export type Note = { title: string; body: string; at?: number; subId?: string };

export type SkillField = {
  type: string;
  description?: string;
  enum?: string[];
  default?: unknown;
  unit?: string;
  maxLength?: number;
  items?: { type: string };
};

export type DeskSkill = {
  execution?: string;
  id: string;
  name: string;
  desc: string;
  mode: string;
  category: string;
  available: boolean;
  inputSchema: { properties: Record<string, SkillField>; required?: string[] };
  steps: { tool: string }[];
};

export type SkillChoice = { id: string; arguments: Record<string, unknown> };

export type ResearchRound = {
  id: number;
  roundNumber?: number;
  turnId?: string;
  question?: string;
  mode: string;
  status: string;
  plan: Step[];
  steps: Step[];
  timeline?: ResearchTimelineItem[];
  sources: Source[];
  notes: Note[];
  pct?: number;
  stage: string;
  duration?: number;
  suggestions: string[];
  skill?: string;
  answer: string;
  turnMeta?: TurnMeta;
};

export type Turn = {
  turn?: ResearchRound;
  turnMeta?: TurnMeta;
  turnKind?: string;
  crossReviewMeta?: CrossReviewMeta;
  collaborationMeta?: CollaborationMeta;
  inlineTokens?: InlineTokenPayload[];
  isSteer?: boolean;
  createdAt?: string | number;
  id: string;
  seq?: number;
  role: string;
  text: string;
  streaming?: boolean;
  feedback?: string;
  intermediate?: boolean;
};

export type Answer = {
  local?: boolean;
  sessionId?: string;
  mode?: string;
  question: string;
  answer: string;
  sources: Source[];
  steps: Step[];
  questions: string[];
  suggestions: string[];
  timeline?: Step[];
  notes?: Note[];
};

export type Choice = { id: string; name: string; description: string; availability: string; kind?: string };

export type DataResult = {
  rows: Record<string, unknown>[];
  tool_name: string;
  source: string;
  provider: string;
  as_of: string;
  retrieved_at: string;
  limitations: string[];
  export_url?: string;
};

export type Domain = {
  name: string;
  tools: {
    name: string;
    description: string;
    input_schema: { properties: Record<string, unknown>; required?: string[] };
  }[];
};

export interface TerminalModel {
  openReferences?: () => void;
  sessionFamily?: 'external_harness' | 'builtin' | null;
  boundaryHint?: string;
  mountedCapabilities?: MountedCapabilities;
  turns?: ResearchRound[];
  workspaceFiles?: WorkspaceFile[];
  inputFiles?: WorkspaceFile[];
  artifactFiles?: WorkspaceFile[];
  userNotes?: UserNotesState;
  aiNotes?: AiNoteItem[];
  todoProgress?: TodoProgress | null;
  todoTree?: TodoTreeTopic[];
  aiNoteGroups?: AiNoteGroup[];
  deepResearch?: boolean;
  notifyOnComplete?: boolean;
  notifyChannelIds?: string[];
  hasConfiguredDeliveryChannels?: boolean;
  organization?: SessionOrganization;
  qualitySummary?: QualitySummary;
  m2?: FinGPTM2Api;
  m3?: FinGPTM3Api;
  engine: string;
  desk?: ResearchRound;
  recipe?: SkillChoice;
  options: (engine: string, skill?: SkillChoice) => void;
  skills: (signal: AbortSignal) => Promise<DeskSkill[]>;
  methods: (signal: AbortSignal) => Promise<DeskSkill[]>;
  ready: boolean;
  loading?: boolean;
  model: string;
  lastMode: string;
  running: boolean;
  canStop: boolean;
  status: string;
  duration: number;
  skillName: string;
  messages: Turn[];
  runError: string;
  errorReading: boolean;
  reopen: () => Promise<void>;
  queryRows: (id: string, historyId?: string, offset?: number) => Promise<Record<string, unknown>[]>;
  refreshHistory: () => Promise<void>;
  history: Study[];
  historyLoading?: boolean;
  sources: Source[];
  steps: Step[];
  plan: Step[];
  notes: string[];
  report: string;
  issues: string[];
  quality?: string;
  files: { url: string; name: string }[];
  tools: Choice[];
  capabilities: Choice[];
  toolIds: string[];
  methodIds: string[];
  formats: string[] | null;
  directory: () => Promise<Domain[]>;
  summarize: (question: string, result: DataResult) => Answer;
  lookup: (question: string, signal: AbortSignal) => Promise<DataResult>;
  query: (name: string, args: Record<string, unknown>, signal: AbortSignal) => Promise<DataResult>;
  send: (
    question: string,
    opts?: {
      deepResearch?: boolean;
      planFirst?: boolean;
      compareMode?: boolean;
      compareOptions?: CompareOptionsPayload;
      confirmedOutline?: ConfirmedOutlineInput;
      selectedSkills?: string[];
      pinnedSkills?: string[];
      referencedTickers?: ReferencedTickerPayload[];
      referencedMaterials?: ReferencedMaterialPayload[];
      inlineTokens?: InlineTokenPayload[];
      asOf?: string;
      focusSelection?: FocusSelection;
      focusSelections?: FocusSelection[];
      collaboration?: CollaborationConfig;
    },
  ) => Promise<void>;
  cancel: () => Promise<void>;
  reset: () => Promise<void>;
  prefill: (text: string, replace?: boolean) => 'blocked' | 'confirm' | 'applied';
  setDraft: (text: string) => void;
  upload: (files: File[]) => Promise<void>;
  remove: (id: string) => void;
  rename: (id: string, title: string) => Promise<void>;
  trash: (id: string) => Promise<void>;
  choose: (kind: string, id: string) => void;
  format: (formats: string[] | null) => void;
  vote: (id: string, value: string) => void;
  save: (text: string) => Promise<void>;
  track: (q: string) => void;
  log: (event: string) => void;
}

export interface MemoryRecallItem {
  key: string;
  kind: 'session' | 'report' | 'knowledge';
  id: string;
  title: string;
  subtitle: string;
  href?: string;
  version?: string;
}

export interface MemoryRecallState {
  symbol: string;
  label: string;
  items: MemoryRecallItem[];
}

export type MentionRowItem =
  | {
      rowKind: 'ticker';
      key: string;
      title: string;
      subtitle: string;
      groupLabel: string;
      token: InlineTokenPayload;
    }
  | {
      rowKind: 'session_file' | 'knowledge' | 'report';
      key: string;
      title: string;
      subtitle: string;
      groupLabel: '会话文件' | '知识库' | '研报库';
      fileName: string;
      format?: string;
      sourceType?: string;
      token: InlineTokenPayload;
    };

export interface RecentMentionTicker {
  symbol: string;
  name: string;
  market?: string;
  assetType?: string;
  subtitle?: string;
}

export type TimelineGroupCategory =
  | 'tool'
  | 'command'
  | 'file_write'
  | 'file_read'
  | 'web_search'
  | 'skill'
  | 'thinking'
  | 'mixed';

export type TimelineRenderBlock =
  | { type: 'narration'; key: string; item: ResearchTimelineItem }
  | { type: 'milestone'; key: string; item: ResearchTimelineItem }
  | { type: 'single'; key: string; item: ResearchTimelineItem }
  | { type: 'group'; key: string; category: TimelineGroupCategory; items: ResearchTimelineItem[] };

export type SelectionBarState = {
  text: string;
  heading?: string;
  turnId?: string;
  prefix?: string;
  suffix?: string;
  top: number;
  left: number;
};

export type QuoteEditorState =
  | {
      mode: 'new';
      text: string;
      heading?: string;
      turnId?: string;
      prefix?: string;
      suffix?: string;
      top: number;
      left: number;
      note: string;
    }
  | {
      mode: 'edit';
      quoteId: string;
      text: string;
      heading?: string;
      turnId?: string;
      note: string;
      anchorLeft?: number;
    };

export type LightboxImageState = { src: string; name: string };

export type PendingSteerState = {
  text: string;
  tokens?: InlineTokenPayload[];
  images?: Array<{ path: string; name: string; src: string }>;
  status: 'pending' | 'read';
};

export type FullReaderState = { report: ResearchExport; roundId?: number };

export type HandoffRecord = {
  fromHarnessId: string;
  fromLabel: string;
  toHarnessId: string;
  toLabel: string;
};

export type FormProps = FinGPTWorkspaceProps & {
  terminal: TerminalModel;
  delegation?: React.ReactNode;
  children: React.ReactNode;
};
