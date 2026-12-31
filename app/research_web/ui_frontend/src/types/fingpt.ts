import type { WorkspaceMetric, WorkspaceNotice, WorkspaceOption } from './common';

export interface FinGPTArtifactItem {
  id?: string;
  title: string;
  kind?: string;
  format?: string;
  href?: string;
  path?: string;
  summary?: string;
  previewText?: string;
  downloadName?: string;
}

export interface FinGPTCitationItem {
  id?: string;
  title: string;
  source?: string;
  href?: string;
  publishedAt?: string;
  snippet?: string;
}

export interface FinGPTToolStep {
  id: string;
  name: string;
  status: string;
  summary?: string;
  detail?: string;
  durationLabel?: string;
}

export interface FinGPTChartSpec {
  id: string;
  title?: string;
  kind?: 'line' | 'bar' | 'echarts' | 'table';
  labels?: string[];
  series?: Array<{ name: string; values: number[]; tone?: string }>;
  option?: Record<string, unknown>;
  caption?: string;
}

export interface FinGPTQuestionnaireField {
  id: string;
  label: string;
  type?: 'text' | 'select' | 'multi' | 'boolean';
  required?: boolean;
  placeholder?: string;
  value?: string | string[] | boolean;
  options?: WorkspaceOption[];
}

export interface FinGPTQuestionnaireStep {
  id: string;
  question: string;
  multiSelect?: boolean;
  options: Array<{ value: string; label: string; description?: string }>;
  selected?: string[];
  custom?: string;
  skipped?: boolean;
}

export interface FinGPTQuestionnaire {
  id: string;
  title: string;
  subtitle?: string;
  status: 'pending' | 'submitted' | 'dismissed';
  fields: FinGPTQuestionnaireField[];
  steps?: FinGPTQuestionnaireStep[];
  activeIndex?: number;
  collapsed?: boolean;
  summary?: string;
}

export interface FinGPTApprovalItem {
  id: string;
  title: string;
  detail?: string;
  risk?: string;
  /** @deprecated Prefer 'approve' | 'deny' matching app.mjs; 'rejected' kept for compatibility */
  status?: 'pending' | 'approved' | 'rejected' | 'denied';
}

export interface FinGPTPackItem {
  id: string;
  title: string;
  subtitle?: string;
  badge?: string;
  rows?: Array<Record<string, string>>;
  actions?: Array<{ label: string; action: string; payload?: string }>;
}

export interface FinGPTMessageItem {
  id: string;
  role: 'user' | 'assistant' | 'system';
  title?: string;
  content: string;
  thinking?: string;
  timestamp?: string;
  streaming?: boolean;
  stopped?: boolean;
  error?: string;
  feedback?: 'good' | 'bad' | 'up' | 'down' | '';
  modelLabel?: string;
  citations?: FinGPTCitationItem[];
  artifacts?: FinGPTArtifactItem[];
  toolSteps?: FinGPTToolStep[];
  charts?: FinGPTChartSpec[];
  packs?: FinGPTPackItem[];
  questionnaire?: FinGPTQuestionnaire | null;
  approvals?: FinGPTApprovalItem[];
}

export interface FinGPTSessionSummary {
  id: string;
  title: string;
  updatedAt?: string;
  mode?: string;
  active?: boolean;
  unread?: boolean;
}

export interface FinGPTAttachmentItem {
  id: string;
  name: string;
  sizeLabel?: string;
  kind?: string;
  status?: string;
}

export interface FinGPTSkillShortcut {
  id: string;
  label: string;
  prompt?: string;
  category?: string;
  description?: string;
  active?: boolean;
}

export interface FinGPTMenuItem {
  id: string;
  label: string;
  command?: string;
  description?: string;
  category?: string;
  disabled?: boolean;
}

export interface FinGPTSpecialistConfig {
  active: boolean;
  confirmed?: boolean;
  title?: string;
  subtitle?: string;
  target?: string;
  budgetTokens?: string;
  budgetSteps?: string;
  budgetMinutes?: string;
  confirmLabel?: string;
  summaryRows?: WorkspaceMetric[];
}

export interface FinGPTRecipeCard {
  id: string;
  title: string;
  description: string;
  prompt: string;
  badge?: string;
  tag?: string;
}

export interface HarnessPickerReasoningLevel {
  id: string;
  label: string;
  modelId?: string;
}

export interface HarnessPickerModelItem {
  id: string;
  label: string;
  favorite?: boolean;
  custom?: boolean;
  reasoningLevels: HarnessPickerReasoningLevel[];
  defaultReasoningEffort: string;
}

export interface HarnessPickerProviderItem {
  id: string;
  name: string;
  shortLabel: string;
  status: string;
  statusLabel: string;
  available: boolean;
  defaultModel: string;
  disabled?: boolean;
  disabledReason?: string;
  models: HarnessPickerModelItem[];
}

export interface HarnessPickerFavoriteItem {
  harnessId: string;
  harnessName: string;
  harnessShortLabel?: string;
  modelId: string;
  modelLabel: string;
  reasoningLevels: HarnessPickerReasoningLevel[];
  defaultReasoningEffort: string;
  disabled?: boolean;
  disabledReason?: string;
}

export interface HarnessPickerData {
  sessionFamily: 'external_harness' | 'builtin' | null;
  externalDisabled: boolean;
  builtinDisabled: boolean;
  providers: HarnessPickerProviderItem[];
  favorites: HarnessPickerFavoriteItem[];
  builtinOptions: Array<{
    value: string;
    label: string;
    disabled?: boolean;
    disabledReason?: string;
  }>;
  active: {
    kind: 'external_harness' | 'builtin' | 'local';
    harnessId: string;
    harnessName: string;
    modelId: string;
    modelLabel: string;
    reasoningEffort: string;
    reasoningLabel: string;
    triggerLabel: string;
  };
}

export interface FinGPTWorkspaceProps {
  terminal?: import('../FinGPTTerminal').TerminalModel;
  page: 'fingpt' | 'qa' | 'specialist' | 'claw';
  accountNamespace: string;
  routeHash?: string;
  title: string;
  subtitle?: string;
  notices?: WorkspaceNotice[];
  sessionId?: string;
  sessionTitle?: string;
  sessionModel?: string;
  researchSpaceOpen?: boolean;
  historyDrawer?: [boolean, (open: boolean) => void];
  workNotesOpen?: boolean;
  referenceHost?: HTMLDivElement | null;
  requestedResearchTab?: {
    tab: 'sources' | 'activity' | 'files' | 'notes';
    seq: number;
    turnId?: string;
    branchId?: string;
  } | null;
  contextExpanded?: boolean;
  canUpgrade?: boolean;
  upgradeDisabled?: boolean;
  sendDisabled?: boolean;
  sessions?: FinGPTSessionSummary[];
  messages: FinGPTMessageItem[];
  streaming: boolean;
  busy?: boolean;
  loading?: boolean;
  error?: string | null;
  draft: string;
  composerKey?: string;
  model: string;
  modelOptions: (WorkspaceOption & { group?: string })[];
  sessionFamily?: 'external_harness' | 'builtin' | null;
  harnessesAllowed?: boolean;
  harnessesLoading?: boolean;
  harnessPickerData?: HarnessPickerData | null;
  researchDepth: string;
  researchDepthOptions: WorkspaceOption[];
  researchAsOf: string;
  researchSourceScope: string;
  researchSourceScopes?: string[];
  researchSourceOptions: WorkspaceOption[];
  selectedSkill?: string;
  skillOptions?: WorkspaceOption[];
  quickSkills: FinGPTSkillShortcut[];
  slashMenuOpen?: boolean;
  slashQuery?: string;
  slashItems?: FinGPTMenuItem[];
  tabbitMenuOpen?: boolean;
  tabbitItems?: FinGPTMenuItem[];
  clawCommandsOpen?: boolean;
  clawCommandItems?: FinGPTMenuItem[];
  clawCommandView?: string;
  clawCommandQuery?: string;
  attachments?: FinGPTAttachmentItem[];
  specialist?: FinGPTSpecialistConfig | null;
  landingRecipes?: FinGPTRecipeCard[];
  researchAttention?: Array<{ title: string; detail: string; href?: string; tone?: string }>;
  approvals?: FinGPTApprovalItem[];
  pendingQuestionnaire?: FinGPTQuestionnaire | null;
  historyQuestionnaires?: FinGPTQuestionnaire[];
  qaRouteQuery?: string;
  qaMountHtml?: string;
  onSubmit?: (payload: { prompt: string; sessionId?: string }) => void;
  onCancel?: () => void;
  onNewSession?: () => void;
  onSelectSession?: (sessionId: string) => void;
  onPromptChange?: (value: string) => void;
  onModelChange?: (model: string) => void;
  onResearchDepthChange?: (depth: string) => void;
  onResearchAsOfChange?: (asOf: string) => void;
  onResearchSourceChange?: (scope: string, checked?: boolean) => void;
  onSelectSkill?: (skillId: string, prompt?: string) => void;
  onSlashSearch?: (query: string) => void;
  onUploadFiles?: (files: FileList | File[]) => void;
  onRemoveAttachment?: (attachmentId: string) => void;
  onConfirmSpecialist?: () => void;
  onFeedback?: (messageId: string, vote: 'good' | 'bad' | 'up' | 'down') => void;
  onCopyMessage?: (messageId: string) => void;
  onSubmitQuestionnaire?: (questionnaireId: string, values: Record<string, string>) => void;
  onApprovalAction?: (approvalId: string, decision: 'approve' | 'deny' | 'reject') => void;
  onRetry?: () => void;
}
