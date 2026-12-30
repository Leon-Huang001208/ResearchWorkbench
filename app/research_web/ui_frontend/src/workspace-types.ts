export type WorkspaceNoticeTone = 'info' | 'success' | 'warning' | 'error';

export interface WorkspaceNotice {
  id?: string;
  tone: WorkspaceNoticeTone;
  text: string;
}

export interface WorkspaceOption {
  value: string;
  label: string;
  description?: string;
  disabled?: boolean;
  disabledReason?: string;
  group?: string;
  family?: 'external_harness' | 'builtin';
  harnessId?: string;
  statusLabel?: string;
  meta?: string;
}

export interface WorkspaceLink {
  label: string;
  href: string;
  variant?: 'default' | 'primary' | 'ghost';
  meta?: string;
}

export interface WorkspaceBadge {
  label: string;
  tone?: 'default' | 'accent' | 'success' | 'warning' | 'danger';
}

export interface WorkspaceMetric {
  label: string;
  value: string;
  change?: string;
  tone?: 'default' | 'up' | 'down' | 'warn';
  meta?: string;
}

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
  terminal?: import('./FinGPTTerminal').TerminalModel;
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

export type MarketHubView = 'dashboard' | 'ranking' | 'sectors' | 'macro' | 'cockpit';

export type MarketViewKind = MarketHubView;

export type PitCockpitProfileKind = 'aggressive' | 'balanced';

export interface PitCockpitDecayFramework {
  framework_id: string;
  name: string;
  school?: string;
  as_of_date?: string;
  status: 'GREEN_HEALTHY' | 'YELLOW_DECAY_WATCH' | 'RED_SUSPEND' | string;
  recommended_weight_multiplier?: number;
  action?: string;
  quant_audit_pass?: boolean;
  oos_cagr_pct?: number | null;
  oos_sharpe?: number | null;
  oos_max_dd_pct?: number | null;
  is_max_dd_pct?: number | null;
  dd_breach_ratio?: number | null;
  kill_switch_rule?: string;
  cash_period_ratio_pct?: number | null;
  with_kill_switch?: {
    cagr_pct?: number | null;
    sharpe?: number | null;
    max_dd_pct?: number | null;
    calmar?: number | null;
  };
  always_invested?: {
    cagr_pct?: number | null;
    sharpe?: number | null;
    max_dd_pct?: number | null;
  };
  dd_reduction_pct?: number | null;
}

export interface PitCockpitOverviewData {
  available: boolean;
  reason?: string;
  lake_db_path?: string;
  generated_at?: string;
  profile?: PitCockpitProfileKind;
  market_state?: {
    as_of_date?: string;
    regime_label?: string;
    trend_score?: number | null;
    fan_rotation_speed?: number | null;
    bubble_temp_score?: number | null;
    growth_vs_value_20d?: number | null;
    sentiment_phase?: string | null;
  };
  allocation?: {
    profile?: PitCockpitProfileKind;
    regime_headline?: string;
    cash_and_shield_weight?: number | null;
    asset_bar?: {
      profile?: PitCockpitProfileKind;
      equity_pct: number;
      bond_pct: number;
      gold_pct: number;
      cash_pct: number;
      risk_multiplier?: number;
    };
    active_frameworks?: Array<Record<string, any>>;
    dormant_frameworks?: Array<Record<string, any>>;
  };
  veto_summary?: {
    trade_date?: string | null;
    veto_count: number;
    items: Array<{
      symbol: string;
      name: string;
      trade_date: string;
      reasons: string[];
    }>;
  };
  decay_monitor?: {
    summary: {
      frameworks_total: number;
      frameworks_green: number;
      frameworks_yellow: number;
      frameworks_red: number;
      patterns_total: number;
      patterns_green: number;
      patterns_yellow: number;
      patterns_red: number;
    };
    frameworks: PitCockpitDecayFramework[];
  };
  intake_summary?: {
    receipt_available: boolean;
    as_of_date?: string | null;
    status?: string;
    chart_specs_count: number;
  };
}

export interface PitCockpitFactorItem {
  factor_id: string;
  factor_name: string;
  category: string;
  formula_desc?: string;
  oos_ic?: number | null;
  oos_rank_ic?: number | null;
  oos_icir?: number | null;
  oos_cagr_pct?: number | null;
  oos_max_dd_pct?: number | null;
  always_in_max_dd_pct?: number | null;
  quant_audit_status: string;
  updated_at?: string | null;
}

export interface PitCockpitFactorsData {
  available: boolean;
  reason?: string;
  factors: PitCockpitFactorItem[];
  categories: string[];
  total: number;
}

export interface PitCockpitIndustryItem {
  symbol: string;
  name: string;
  trade_date: string;
  latest_close?: number | null;
  ret_5d_pct?: number | null;
  ret_20d_pct?: number | null;
  ret_60d_pct?: number | null;
  max_dd_60d_pct?: number | null;
  odds_score?: number | null;
  trend_score?: number | null;
  crowding_score?: number | null;
  composite_score?: number | null;
  rotation_trade_date?: string | null;
  quadrant?: string | null;
}

export interface PitCockpitIndustriesData {
  available: boolean;
  reason?: string;
  as_of_date?: string | null;
  industries: PitCockpitIndustryItem[];
  alt_series?: Array<{
    series_id: string;
    domain_tag: string;
    business_date: string;
    value: number | null;
    unit: string;
  }>;
  total: number;
}

export interface PitCockpitJournalLogicLink {
  linked?: boolean;
  entry_id?: string;
  symbol?: string;
  entity_id?: string | null;
  entity_name?: string | null;
  theme_slug?: string | null;
  theme_name?: string | null;
  claim_id?: string | null;
  source_id?: string | null;
  lifecycle_stage?: string | null;
  verdict_tier?: string | null;
}

export interface PitCockpitJournalLogicAlert {
  tone: 'danger' | 'warning' | 'info' | 'ok' | 'success' | 'neutral' | string;
  label: string;
  reasons?: string[];
  entity_id?: string | null;
  theme_slug?: string | null;
  href?: string | null;
}

export interface PitCockpitJournalBetaAlpha {
  stock_return_pct?: number | null;
  sector_beta_pct?: number | null;
  alpha_return_pct?: number | null;
  computed_at?: string | null;
}

export interface PitCockpitJournalEntry {
  entry_id: string;
  symbol: string;
  name?: string;
  action: 'buy' | 'sell' | 'hold' | 'skip' | string;
  trade_date: string;
  framework_id?: string | null;
  stop_loss_price?: number | null;
  target_price?: number | null;
  position_size_pct?: number | null;
  planned_price?: number | null;
  fill_price?: number | null;
  slippage_bps?: number | null;
  latest_close?: number | null;
  latest_trade_date?: string | null;
  distance_to_stop_pct?: number | null;
  status: 'OPEN' | 'CLOSED' | string;
  exit_date?: string | null;
  exit_price?: number | null;
  realized_pnl_pct?: number | null;
  lesson_learned?: string;
  subsequent_ret_5d_pct?: number | null;
  subsequent_ret_20d_pct?: number | null;
  logic_verdict?: string;
  discipline_violations: string[];
  discipline_clean: boolean;
  framework_status_at_entry?: string;
  veto_triggered_at_entry?: boolean;
  veto_reasons?: string[];
  wiki_era_id?: string | null;
  notes?: string;
  created_at?: string;
  logic_link?: PitCockpitJournalLogicLink | null;
  logic_alert?: PitCockpitJournalLogicAlert | null;
  beta_alpha?: PitCockpitJournalBetaAlpha | null;
}

export interface PitCockpitJournalStats {
  total_decisions: number;
  open_count: number;
  closed_count: number;
  avg_slippage_bps: number | null;
  logic_accuracy_pct: number | null;
  avg_closed_pnl_pct: number | null;
  discipline_violation_count: number;
  veto_violation_count: number;
  framework_red_violation_count: number;
}

export interface PitCockpitJournalData {
  available: boolean;
  reason?: string;
  entries: PitCockpitJournalEntry[];
  stats: PitCockpitJournalStats;
}

export interface PitCockpitCreateJournalPayload {
  symbol: string;
  action: 'buy' | 'sell' | 'hold' | 'skip';
  trade_date: string;
  planned_price?: number;
  fill_price?: number;
  stop_loss_price?: number;
  target_price?: number;
  position_size_pct?: number;
  framework_id?: string;
  notes?: string;
}

export interface PitCockpitUpdateJournalPayload {
  stop_loss_price?: number;
  target_price?: number;
  position_size_pct?: number;
  status?: 'OPEN' | 'CLOSED';
  exit_date?: string;
  exit_price?: number;
  notes?: string;
  lesson_learned?: string;
}

export interface MarketTableColumn {
  key: string;
  label: string;
  align?: 'left' | 'right';
  sortable?: boolean;
  hidden?: boolean;
}

export interface MarketTableRow {
  id: string;
  cells: Record<string, string>;
  toneMap?: Record<string, 'up' | 'down' | 'flat' | 'warn'>;
  href?: string;
  symbol?: string;
}

export interface MarketCrossAssetItem {
  id: string;
  code: string;
  label: string;
  category: 'equity_fx' | 'commodity' | 'rate' | 'etf' | string;
  price: number | null;
  change_pct?: number | null;
  change_bp?: number | null;
  unit?: string;
  digits?: number;
  as_of?: string;
  provider?: string;
  href?: string;
  asset_type?: 'index' | 'commodity' | 'rate' | 'etf' | 'fx' | string;
}

export interface MarketHoldingRecord {
  symbol: string;
  name: string;
  action?: string;
  status?: string;
  trade_date?: string;
  framework_id?: string | null;
  entry_id?: string;
  veto_triggered_at_entry?: boolean;
  veto_reasons?: string[];
  logic_alert?: PitCockpitJournalLogicAlert | null;
  logic_link?: PitCockpitJournalLogicLink | null;
}

export interface MarketVetoRecord {
  symbol: string;
  name: string;
  trade_date?: string;
  reasons: string[];
  sector_sw1?: string | null;
}

export interface MarketBriefPushChannel {
  id: string;
  name: string;
  kind: string;
  enabled: boolean;
}

export interface MarketBriefPushPreview {
  pushed: boolean;
  dry_run: boolean;
  title: string;
  markdown: string;
  channel_id?: string | null;
  channels: MarketBriefPushChannel[];
  reason?: string;
  message?: string;
}

export interface MarketBrokenLimitRow {
  symbol: string;
  code: string;
  name: string;
  price: number | null;
  changePct: number | null;
  highPct: number | null;
  brokenCount: number;
  firstSeal: string;
  amount: number | null;
  turnoverPct: number | null;
  industry: string;
  isSt: boolean;
}

export interface MarketLimitDownRow {
  symbol: string;
  code: string;
  name: string;
  price: number | null;
  changePct: number | null;
  streak: number;
  openCount: number;
  sealFund: number | null;
  amount: number | null;
  turnoverPct: number | null;
  industry: string;
  isSt: boolean;
}

export interface MarketPrevLimitUpRow {
  symbol: string;
  code: string;
  name: string;
  price: number | null;
  changePct: number | null;
  openPct: number | null;
  prevStreak: number;
  isPromoted: boolean;
  industry: string;
  amount: number | null;
  turnoverPct: number | null;
}

export interface MarketDailyBillboardRow {
  symbol: string;
  code: string;
  name: string;
  tradeDate: string;
  close: number | null;
  changePct: number | null;
  reason: string;
  explain?: string;
  netBuy: number | null;
  buyAmount: number | null;
  sellAmount: number | null;
  turnoverPct: number | null;
  instNetBuy: number | null;
}

export interface MarketSouthboundAnchor {
  net_buy: number | null;
  date: string | null;
  unit: string | null;
}

export interface MarketMarginAnchor {
  balance: number | null;
  change: number | null;
  date: string | null;
  unit: string | null;
}

export interface MarketOverseasQuoteRow {
  symbol: string;
  code?: string;
  name: string;
  english_name?: string;
  market: 'hk' | 'us';
  sector: string;
  price: number | null;
  prev_close?: number | null;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  change: number | null;
  change_pct: number | null;
  amount: number | null;
  volume: number | null;
  turnover_rate_pct: number | null;
  turnover_pct?: number | null;
  pe_ttm?: number | null;
  total_market_cap: number | null;
  float_market_cap?: number | null;
  change_5m_pct?: number | null;
  volume_ratio?: number | null;
  amplitude_pct?: number | null;
  as_of?: string;
  quote_time?: string;
  currency?: string;
  source?: string;
  trade_status?: string;
}

export interface MarketHubProps {
  activeView: MarketHubView;
  legacyQuotesBanner?: boolean;
  loading?: boolean;
  secondaryLoading?: boolean;
  macroLoading?: boolean;
  livePollingActive?: boolean;
  lastUpdatedAt?: string;
  accountNamespace?: string;
  globalIndices?: Array<Record<string, any>>;
  allQuotes?: Array<Record<string, any>>;
  quotesTradeDate?: string;
  quotesPreviousSession?: boolean;
  crossAssetByCode?: Record<string, Record<string, any>>;
  crossAssetItems?: MarketCrossAssetItem[];
  prevDayTotalAmount?: number | null;
  prevDayTurnoverDate?: string;
  scaleSeriesByCode?: Record<string, Array<Record<string, any>>>;
  industryFlows?: Array<Record<string, any>>;
  flowsTradeDate?: string;
  flowsPreviousSession?: boolean;
  flowsFallbackPeriod?: string;
  sectorFlowsByKey?: Record<string, Array<Record<string, any>>>;
  limitUpRows?: Array<Record<string, any>>;
  limitUpDate?: string;
  brokenLimitRows?: MarketBrokenLimitRow[];
  limitDownRows?: MarketLimitDownRow[];
  prevLimitUpRows?: MarketPrevLimitUpRow[];
  dailyBillboardRows?: MarketDailyBillboardRow[];
  sentimentDate?: string;
  sentimentLoading?: boolean;
  swIndustries?: PitCockpitIndustriesData | null;
  swIndustriesLoading?: boolean;
  southboundAnchor?: MarketSouthboundAnchor | null;
  marginAnchor?: MarketMarginAnchor | null;
  overseasQuotesByMarket?: {
    hk?: MarketOverseasQuoteRow[];
    us?: MarketOverseasQuoteRow[];
  };
  overseasLoadingByMarket?: {
    hk?: boolean;
    us?: boolean;
  };
  sectorKind?: 'industry' | 'concept';
  sectorPeriod?: 'today' | '5d' | '10d';
  selectedBoardId?: string;
  selectedBoardName?: string;
  boardMembersById?: Record<string, Array<Record<string, any>>>;
  boardMembersLoading?: boolean;
  upcomingEvents?: Array<Record<string, any>>;
  macroSixCycle?: Array<Record<string, any>>;
  macroImpliedCycle?: Array<Record<string, any>>;
  macroMultiAsset?: Array<Record<string, any>>;
  macroTiming?: Array<Record<string, any>>;
  macroUsdLiquidity?: Array<Record<string, any>>;
  macroForeignSentiment?: Array<Record<string, any>>;
  macroGoldDaily?: Array<Record<string, any>>;
  macroGoldKline?: Array<Record<string, any>>;
  pitOverview?: PitCockpitOverviewData | null;
  holdingsBySymbol?: Record<string, MarketHoldingRecord>;
  vetoesBySymbol?: Record<string, MarketVetoRecord>;
  logicThemes?: Array<Record<string, any>>;
  briefPushOpen?: boolean;
  briefPushLoading?: boolean;
  briefPushSending?: boolean;
  briefPushPreview?: MarketBriefPushPreview | null;
  briefPushError?: string;
  previewSymbol?: string;
  previewName?: string;
  previewTab?: 'timeshare' | 'kline';
  previewLoading?: boolean;
  previewTsLoading?: boolean;
  previewBarsBySymbol?: Record<string, Array<Record<string, any>>>;
  previewTsBySymbol?: Record<string, Record<string, any>>;
  previewList?: Array<{ symbol: string; name: string }>;
  watchedSet?: Set<string> | null;
  cockpitLoading?: boolean;
  cockpitBusy?: boolean;
  cockpitError?: string;
  cockpitProfile?: PitCockpitProfileKind;
  cockpitOverview?: PitCockpitOverviewData | null;
  cockpitFactors?: PitCockpitFactorsData | null;
  cockpitIndustries?: PitCockpitIndustriesData | null;
  cockpitJournal?: PitCockpitJournalData | null;
  cockpitFactorCategory?: string;
  cockpitFactorAudit?: string;
  cockpitFactorQuery?: string;
  cockpitFactorSort?: string;
  cockpitIndustrySort?: string;
  onRefresh?: () => void;
  onCockpitProfileChange?: (profile: PitCockpitProfileKind) => void;
  onCockpitFilterFactors?: (filters: {
    category?: string;
    audit_status?: string;
    q?: string;
    sort_by?: string;
  }) => void;
  onCockpitSortIndustries?: (sortBy: string) => void;
  onCockpitCreateJournal?: (payload: PitCockpitCreateJournalPayload) => Promise<any> | void;
  onCockpitUpdateJournal?: (entryId: string, payload: PitCockpitUpdateJournalPayload) => Promise<any> | void;
  onCockpitDeleteJournal?: (entryId: string) => Promise<any> | void;
  onOpenRecap?: () => void;
  onOpenBriefPush?: () => void;
  onCloseBriefPush?: () => void;
  onSendBriefPush?: (channelId?: string | null) => Promise<void> | void;
  onAskStockAnomaly?: (
    quoteOrItem: Record<string, any> | string,
    extra?: {
      veto?: Record<string, any> | null;
      themes?: Array<Record<string, any>>;
      isHolding?: boolean;
      limitUpRow?: Record<string, any> | null;
    },
  ) => void;
  onSendToLogicIntake?: (payload: {
    title: string;
    text: string;
    target_symbol?: string;
    source_label?: string;
    origin_href?: string;
    evidence_tier?: 'L0' | 'L1' | 'L2';
    doc_date?: string;
    target_theme_slug?: string;
  }) => void;
  onToggleWatchlist?: (symbol: string, name: string) => void;
  onOpenDetail?: (symbol: string) => void;
  onOpenPreview?: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onPreviewTab?: (tab: 'timeshare' | 'kline') => void;
  onStepPreview?: (delta: number) => void;
  onClosePreview?: () => void;
  onSelectSectorKind?: (kind: 'industry' | 'concept') => void;
  onSelectSectorPeriod?: (period: 'today' | '5d' | '10d') => void;
  onSelectBoard?: (boardId: string, boardName: string) => void;
  onCloseBoard?: () => void;
  onLoadOverseasFeatured?: (market: 'hk' | 'us', refresh?: boolean) => Promise<void> | void;
  onAskBoardFinGPT?: (board: Record<string, any>, members?: Array<Record<string, any>>) => void;
}

export interface MarketWorkspaceProps extends Partial<MarketHubProps> {
  hub?: MarketHubProps | null;
  notices?: WorkspaceNotice[];
}

export type AssetSectionKind = 'assets' | 'indexes' | 'funds' | 'bonds';

export type AssetTopicKind =
  | 'overview'
  | 'financials'
  | 'capital'
  | 'holders'
  | 'news'
  | 'announcements'
  | 'materials'
  | 'research';

export interface AssetTopicTab {
  id: AssetTopicKind;
  label: string;
  href?: string;
  badge?: string;
  active?: boolean;
}

export interface AssetWatchlistItem {
  storedSymbol?: string;
  storedAssetType?: string;
  pinyinAbbr?: string;
  navigationUnavailable?: string;
  id?: string;
  symbol: string;
  name: string;
  market?: string;
  price?: string;
  changePct?: string;
  tone?: 'up' | 'down' | 'flat';
  active?: boolean;
  listName?: string;
}

export interface AssetTopicBlock {
  id: string;
  title: string;
  subtitle?: string;
  metrics?: WorkspaceMetric[];
  columns?: MarketTableColumn[];
  rows?: MarketTableRow[];
  items?: Array<{
    id?: string;
    title: string;
    meta?: string;
    summary?: string;
    href?: string;
    tone?: string;
  }>;
  chart?: {
    kind: 'capital-flow' | 'bars' | 'line';
    title?: string;
    labels?: string[];
    values?: number[];
    series?: Array<{ name: string; values: number[]; tone?: string }>;
  } | null;
  emptyText?: string;
}

export type AssetF9Mode = 'f5' | 'f9';

export type AssetF9TabId =
  | 'overview'
  | 'financials'
  | 'capital'
  | 'holders'
  | 'news'
  | 'announcements'
  | 'holdings'
  | 'distributions'
  | 'materials'
  | 'research'
  | 'pit';

export interface AssetF9BridgeProps {
  mode?: AssetF9Mode;
  activeTab?: AssetF9TabId;
  resonanceOpen?: boolean;
  snapshot?: Record<string, any> | null;
  watchlists?: Array<{ id: string; name: string; items?: Array<{ asset?: string; symbol?: string; name?: string }> }>;
  onModeChange?: (mode: AssetF9Mode) => void;
  onTabChange?: (tab: AssetF9TabId) => void;
  onResonanceOpenChange?: (open: boolean) => void;
  onToggleWatchlist?: (payload: {
    watchlistId: string;
    asset: string;
    name: string;
    remove: boolean;
  }) => Promise<boolean | void> | boolean | void;
  onCreateWatchlist?: (payload: {
    groupName: string;
    asset: string;
    name: string;
  }) => Promise<boolean | void> | boolean | void;
  onRefresh?: () => Promise<void> | void;
  onLoadTopic?: (topic: string, options?: { refresh?: boolean }) => Promise<unknown> | void;
  onLoadMore?: (topic: string) => Promise<unknown> | void;
  onCloseRestore?: () => void;
}

export interface AssetWindRailKvCell {
  k: string;
  v: string | null;
  tone?: string;
  limitPair?: { up: string; down: string } | null;
}

export interface AssetWindRailOrderLevel {
  price?: number | string | null;
  lots?: number | string | null;
  shares?: number | string | null;
  amount?: number | string | null;
}

export interface AssetWindRailOrderBook {
  yclose?: number | string | null;
  time?: string;
  bids?: Array<AssetWindRailOrderLevel | null>;
  asks?: Array<AssetWindRailOrderLevel | null>;
  maxLots?: number | null;
  committeeRatioPct?: number | null;
  committeeDiffLots?: number | null;
}

export interface AssetWindRailFinancialRow {
  label: string;
  labelShort: string;
  values: Array<{ text: string; tone?: string; tooltip?: string } | string>;
}

export interface AssetWindRailFinancialMatrix {
  periodsCompact: string[];
  periodsFull: string[];
  rows: AssetWindRailFinancialRow[];
  unitNotice?: string;
}

export interface AssetWindRailMiniBar {
  label: string;
  revText: string;
  npText: string;
  revPct: number;
  npPct: number;
  npNeg?: boolean;
}

export interface AssetWindRailConsensusYear {
  label: string;
  eps: string;
  profit: string;
  pe: string;
}

export interface AssetWindRailConsensus {
  targetPrice: string;
  upside?: string;
  upsideTone?: string;
  ratingLabel?: string;
  calcDate?: string;
  years?: AssetWindRailConsensusYear[];
}

export interface AssetWindRailProfileRow {
  k: string;
  v: string;
  mono?: boolean;
}

export interface AssetWindRailCapitalRow {
  date: string;
  rawVal: number | null;
  value: string;
  tone: string;
  pct: number;
}

export interface AssetWindRailIntelRow {
  tag: string;
  title: string;
  date: string;
  sortKey?: string;
  url?: string;
}

export interface AssetWindRailViewModel {
  symbol: string;
  quoteDate: string;
  liveTime: string;
  tradingStatus: string;
  badges: string[];
  orderBook: AssetWindRailOrderBook | null;
  quoteCellsDual: AssetWindRailKvCell[];
  quoteCellsSingle: AssetWindRailKvCell[];
  techCellsDual: AssetWindRailKvCell[] | null;
  valuationCellsDual: AssetWindRailKvCell[];
  valuationCellsSingle: AssetWindRailKvCell[];
  range52: { lowText: string; highText: string; pct: number } | null;
  returnsDual: AssetWindRailKvCell[];
  returnsSingle: AssetWindRailKvCell[];
  financialMatrix: AssetWindRailFinancialMatrix | null;
  latestReportTitle: string;
  miniBars: AssetWindRailMiniBar[];
  consensus: AssetWindRailConsensus | null;
  profileRows: AssetWindRailProfileRow[];
  profileDesc: string;
  capitalKv: AssetWindRailKvCell[];
  capitalRows: AssetWindRailCapitalRow[];
  capitalSeriesTitle: string;
  hasCapitalData: boolean;
  capitalLoaded: boolean;
  intelRows: AssetWindRailIntelRow[];
  intelLoaded: boolean;
}

export type AssetWindRailTabId = 'basic' | 'capital' | 'news';
export type AssetWindRailOrderBookUnit = 'amount' | 'lots';
export type AssetWindRailLayoutPref = 'dual' | 'single';

export interface AssetWindRailModel {
  vm: AssetWindRailViewModel;
  layoutPref: AssetWindRailLayoutPref;
  isDual: boolean;
  wideViewport: boolean;
  activeTab: AssetWindRailTabId;
  loadingTab: '' | 'capital' | 'news';
  orderBookUnit: AssetWindRailOrderBookUnit;
  onToggleLayout?: () => void;
  onToggleOrderBookUnit?: () => void;
  onSelectTab?: (tab: AssetWindRailTabId) => void;
  onOpenF9?: (tab: string) => void;
  onNewsClick?: (item: AssetWindRailIntelRow) => void;
}

export type AssetSearchStatus = 'idle' | 'recent' | 'loading' | 'ready' | 'stale' | 'empty' | 'error' | 'unavailable';

export interface AssetSearchItem {
  asset: string;
  name: string;
  exchange?: string;
  asset_type?: string;
  tag?: string;
}

export interface AssetSearchResponse {
  status: 'loading' | 'ready' | 'stale' | 'error' | 'unavailable';
  items: AssetSearchItem[];
  total_count?: number;
}

export interface AssetSearchModel {
  searchAssets?: (query: string, options?: { signal?: AbortSignal; limit?: number }) => Promise<AssetSearchResponse>;
  searchLocalCatalog?: (query: string, options?: { limit?: number }) => AssetSearchItem[];
  onSelect?: (item: AssetSearchItem) => void | Promise<void>;
}

export interface AssetWorkspaceProps {
  section: AssetSectionKind;
  accountNamespace: string;
  draftInstanceId: string;
  symbol: string;
  assetType?: string;
  assetIdentity: string;
  assetName: string;
  marketLabel?: string;
  observationId?: string;
  activeTopic: AssetTopicKind;
  title: string;
  subtitle?: string;
  f9?: AssetF9BridgeProps | null;
  notices?: WorkspaceNotice[];
  loading?: boolean;
  error?: string | null;
  listDrawerOpen?: boolean;
  moreMenuOpen?: boolean;
  listsJson?: string;
  watchlists?: Array<{ id: string; name: string }>;
  watchlistNames?: string[];
  activeListName?: string;
  watchlistItems?: AssetWatchlistItem[];
  quoteMetrics?: WorkspaceMetric[];
  windMetrics?: WorkspaceMetric[];
  windMetricsOpen?: boolean;
  windRail?: AssetWindRailModel | null;
  assetSearch?: AssetSearchModel | null;
  topicTabs: AssetTopicTab[];
  topicBlocks?: AssetTopicBlock[];
  topicLoading?: boolean;
  topicError?: string | null;
  newsHtml?: string;
  personalNotes?: Array<{ id: string; title: string; detail: string; updatedAt?: string }>;
  alerts?: Array<{ id?: string; field: string; operator: string; threshold: number | string; enabled?: boolean; conditionActive?: boolean }>;
  notifications?: Array<{ id?: string; field: string; value: number | string }>;
  searchPlaceholder?: string;
  workbenchQuery?: string;
  workbenchHandoffHref?: string;
  fingptHandoffHref?: string;
  workbenchRows?: MarketTableRow[];
  workbenchColumns?: MarketTableColumn[];
  workbenchSummaryCards?: WorkspaceMetric[];
  workbenchCapabilities?: Array<{
    id: string;
    name: string;
    callable?: boolean;
    description?: string;
    sourceCount?: number;
    callableSourceCount?: number;
    sources?: WorkspaceOption[];
  }>;
  workbenchDatasetIds?: string[];
  workbenchSourceSession?: string;
  workbenchResult?: {
    status?: string;
    failureCode?: string;
    provider?: string;
    resultStatus?: string;
    rowCount?: string | number;
    asOf?: string;
    missing?: string[];
    limitations?: string[];
  } | null;
  chartController?: AssetChartControllerBridge | null;
  onSelectSymbol?: (symbol: string) => void;
  onSelectTopic?: (topic: AssetTopicKind) => void;
  onToggleListDrawer?: (open?: boolean) => void;
  onToggleMoreMenu?: (open?: boolean) => void;
  onToggleWindMetrics?: () => void;
  onWorkbenchSearch?: (query: string) => void;
  onHandoffToFinGPT?: (symbol: string) => void;
  onImportWatchlist?: (payload: { listName: string; fileName?: string; text?: string }) => void;
  onRefresh?: () => void;
}

export interface AssetChartPeriodOption {
  id: string;
  label: string;
  active: boolean;
  disabled: boolean;
}

export interface AssetChartReadoutItem {
  label: string;
  value: string;
  tone?: string;
  title?: string;
}

export interface AssetChartReadoutModel {
  mode: 'loading-kline' | 'loading-timeshare' | 'empty' | 'error' | 'timeshare' | 'line' | 'kline';
  errorText?: string;
  emptyText?: string;
  dateText?: string;
  items: AssetChartReadoutItem[];
  eventPill?: { label: string; tooltip: string } | null;
  warning?: string;
}

export interface AssetChartOverlayItem {
  key: string;
  label: string;
  value: string;
  color: string;
}

export interface AssetChartPanelHeaderValue {
  label: string;
  formatted: string;
  color: string;
}

export interface AssetChartPanelHeaderModel {
  id: string;
  name: string;
  title: string;
  top: number;
  active: boolean;
  compact: boolean;
  values: AssetChartPanelHeaderValue[];
}

export interface AssetChartBenchmarkEntry {
  symbol: string;
  name: string;
  assetType?: string;
}

export interface AssetChartAnnotationItem {
  id: string;
  label: string;
  hint: string;
  checked: boolean;
  disabled: boolean;
}

export interface AssetChartIndicatorCatalogItem {
  id: string;
  name: string;
  group: string;
}

export interface AssetChartUnavailableIndicatorItem {
  id: string;
  name: string;
  group: string;
  reason: string;
}

export type AssetChartIndicatorRuleTuple = readonly [number, number, number, boolean];

export interface AssetChartPresetItem {
  id: string;
  name: string;
  panelsText: string;
  config?: {
    panels?: string[];
    favorites?: string[];
    indicator_settings?: Record<string, Record<string, number>>;
    chip_settings?: AssetChartChipSettingsModel;
  };
}

export interface AssetChartChipSettingsModel {
  algorithm: 'triangle' | 'uniform' | string;
  decay: number;
  peakUpperPct: number;
  peakLowerPct: number;
  showPeak: boolean;
  ageShort: number;
  ageMiddle: number;
  ageLong: number;
  visibleAges: string[];
  overlayEnabled: boolean;
  overlayDays: number;
}

export interface AssetChartChipAgeMeta {
  id: string;
  name: string;
  color: string;
}

export interface AssetChartChipStatsModel {
  endDate: string;
  profitFraction: string;
  averageCost: string;
  cost90: string;
  concentration90: string;
  cost70: string;
  concentration70: string;
  atCostFraction: string;
  peak: string;
  peakAverageCost: string;
  peakUpper: string;
  peakLower: string;
  peakCapitalFraction: string;
  meanAge: string;
  ageFractions: number[];
  ageFractionLabels: string[];
  peakMeanAge: string;
  peakAgeFractions: number[];
  peakAgeFractionLabels: string[];
}

export interface AssetChartChipModel {
  status: 'ready' | 'unavailable';
  reasonText: string;
  canLoadChip: boolean;
  chipLoadDisabled: boolean;
  chipLoadTitle: string;
  tab: 'statistics' | 'age';
  windowLabel: string;
  note: string;
  settings: AssetChartChipSettingsModel;
  agesMeta: AssetChartChipAgeMeta[];
  stats: AssetChartChipStatsModel | null;
}

export interface AssetChartViewModel {
  version: number;
  isTimeshare: boolean;
  isLineMode: boolean;
  isMinuteK: boolean;
  chartLoadingEmpty: boolean;
  hideChipPanel: boolean;
  supportsIntraday: boolean;
  sourceFrequency: string;
  activePeriod: string;
  multidayCount: number;
  periodOptions: AssetChartPeriodOption[];
  adjustment: string;
  adjustmentLabel: string;
  adjustmentOptions: Array<[string, string]>;
  hideAdjustment: boolean;
  disableAdjustment: boolean;
  overlay: string;
  overlayLabel: string;
  overlayOptions: Array<[string, string]>;
  enabledMA: number[];
  hideOverlay: boolean;
  hideBenchmark: boolean;
  hideAnnotate: boolean;
  showF9Trigger: boolean;
  intradayStatusText: string;
  historyStatusText: string;
  showHistoryStatus: boolean;
  historyPending: boolean;
  historyCancelling: boolean;
  historyRetryVisible: boolean;
  historyRetryDisabled: boolean;
  benchmark: {
    symbol: string;
    name: string;
    loading: boolean;
    error: string;
    hasBars: boolean;
    presets: AssetChartBenchmarkEntry[];
    watchlist: AssetChartBenchmarkEntry[];
  };
  annotations: AssetChartAnnotationItem[];
  readout: AssetChartReadoutModel;
  overlayItems: AssetChartOverlayItem[];
  layout: {
    top: number;
    mainHeight: number;
    panelStep: number;
    panelPlotOffset: number;
    panelPlotHeight: number;
    height: number;
    bottomReserve: number;
    viewportLocked: boolean;
    panels: string[];
  };
  chartHeight: number;
  chartDataset: {
    visibleStart: string;
    visibleEnd: string;
    visibleCount: string;
    activeIndex: string;
    selectedDate: string;
    selectedOutsideView: string;
    period: string;
    overlay: string;
    enabledMa: string;
    panels: string;
    adjustment: string;
  };
  echartsMissing: boolean;
  panelHeaders: AssetChartPanelHeaderModel[];
  showResizer: boolean;
  resizerTop: number;
  showPriceScale: boolean;
  priceScaleTop: number;
  priceScaleHeight: number;
  priceScale: number;
  isPriceScaled: boolean;
  showPanelControls: boolean;
  panels: string[];
  activePanel: string;
  favorites: string[];
  indicatorSettings: Record<string, Record<string, number>>;
  indicatorCatalog: AssetChartIndicatorCatalogItem[];
  unavailableIndicators: AssetChartUnavailableIndicatorItem[];
  indicatorRules: Record<string, Record<string, AssetChartIndicatorRuleTuple>>;
  presets: AssetChartPresetItem[];
  activePresetId: string;
  rangeSummary: string;
  chip: AssetChartChipModel;
}

export interface AssetChartReactHost {
  rootEl: HTMLElement | null;
  stageEl?: HTMLElement | null;
  mainCanvasEl?: HTMLElement | null;
  chipCanvasEl?: HTMLElement | null;
  chipPanelEl?: HTMLElement | null;
}

export interface AssetChartActions {
  setPeriod: (period: string) => boolean;
  setAdjustment: (val: string) => boolean;
  setOverlay: (val: string) => boolean;
  toggleMA?: (period: number) => boolean;
  toggleAnnotation: (id: string, checked: boolean) => boolean;
  setAllAnnotations: (enabled: boolean) => boolean;
  selectBenchmark: (symbol: string, name?: string) => boolean;
  searchBenchmark: (query: string) => Promise<AssetChartBenchmarkEntry[]>;
  openF9: () => boolean;
  cancelHistory: () => boolean;
  retryHistory: () => boolean;
  togglePanel: (id: string) => boolean;
  addPanel: (id: string) => boolean;
  removePanel: (id: string) => boolean;
  replacePanel: (
    anchorId: string,
    nextId: string,
    draft?: { favorites: string[]; settings: Record<string, Record<string, number>> } | null,
  ) => boolean;
  saveIndicatorPreferences: (payload: {
    panels?: string[];
    favorites?: string[];
    indicatorSettings?: Record<string, Record<string, number>>;
  }) => boolean;
  resetIndicatorsDefault: () => boolean;
  applyPreset: (presetId: string) => boolean;
  savePreset: (
    name: string,
    draft?: {
      panels?: string[];
      favorites?: string[];
      indicatorSettings?: Record<string, Record<string, number>>;
    } | null,
  ) => boolean;
  validateIndicatorParameters: (
    id: string,
    rawParams: Record<string, string | number>,
    baseSettings?: Record<string, Record<string, number>>,
  ) => Record<string, Record<string, number>>;
  setChipTab: (tab: 'statistics' | 'age') => boolean;
  saveChipSettings: (rawSettings: AssetChartChipSettingsModel) => AssetChartChipSettingsModel;
  defaultChipSettings: () => AssetChartChipSettingsModel;
  loadChipInputs: () => boolean;
  setMainHeightRatio: (ratio: number, persist?: boolean) => boolean;
  resetMainHeightRatio: () => boolean;
  setPriceScale: (scale: number) => boolean;
  resetPriceScale: () => boolean;
  handleChartKeydown: (key: string) => boolean;
  hidePointer: () => boolean;
  openRange?: () => boolean;
}

export interface AssetChartControllerBridge {
  subscribe: (listener: () => void) => () => void;
  getViewModel: () => AssetChartViewModel;
  attachReactHost: (host: AssetChartReactHost) => () => void;
  syncReactChipHost?: (chipCanvasEl: HTMLElement | null, chipPanelEl: HTMLElement | null) => void;
  isReactHosted?: () => boolean;
  refreshTheme?: () => boolean;
  actions: AssetChartActions;
}

// ============================================================================
// Phase 3 Shared Contracts (Intel, Simulation, Skills, Reports, Ops, Overlays)
// ============================================================================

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

export interface EventLabSectionProps {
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

export type IntelWorkspaceView =
  | 'intel'
  | 'chain'
  | 'discovery'
  | 'hot'
  | 'dossiers'
  | 'timeline'
  | 'search'
  | 'aihot';

export type IntelFeedTab =
  | 'overview'
  | 'research-reports'
  | 'investment-news'
  | 'wsc'
  | 'social'
  | 'news'
  | 'filings'
  | 'events';

export interface IntelArticleItem {
  id?: string;
  title?: string;
  summary?: string;
  content?: string;
  source?: string;
  time?: string;
  url?: string;
  processingStatus?: string;
}

export interface IntelEventItem {
  id: string;
  title: string;
  impact?: string;
  credibility?: string;
  updatedAt?: string;
  priorityReason?: string;
  lastChange?: string;
  groups?: string[];
  reportCount?: number;
  isCounter?: boolean;
}

export interface IntelStoryFocusItem {
  id?: string;
  title: string;
  focusLevel?: string;
  currentStage?: string;
  whyNow?: string;
  marketChain?: string;
  nextWatch?: string;
  timeline?: Array<{ at?: string; eventId?: string; title?: string; newInformation?: string }>;
}

export interface IntelTradingFocusItem {
  name: string;
  confidenceScore?: number | null;
  asOf?: string;
  summary?: string;
  nextCheck?: string;
  marketAssessment?: string;
  counterIds?: string[];
}

export interface IntelDetailDrawerModel {
  id: string;
  kind: 'event' | 'report';
  loading?: boolean;
  error?: string;
  title: string;
  metaTags?: string[];
  timeLabel?: string;
  summary?: string;
  sourceUrl?: string;
  sourceLabel?: string;
  explanation?: string;
  extractions?: Array<{ label: string; items: Array<{ text: string; quote?: string }> }>;
  sections?: Array<{
    title: string;
    statusLabel?: string;
    summary?: string;
    topics?: string[];
    points?: Array<{ text: string; quote?: string }>;
    risks?: string[];
    markdown?: string;
    original?: string;
  }>;
  articles?: Array<{
    source?: string;
    receivedAt?: string;
    url?: string;
    content?: string;
    originalContent?: string;
  }>;
  revisions?: Array<{ revision?: string | number; reason?: string; updatedAt?: string }>;
  fullContentMarkdown?: string;
}

export interface DiscoveryMaterialItem {
  id: string;
  title: string;
  label?: string;
  kind?: string;
  note?: string;
  publisher?: string;
  publishedAt?: string;
  acquiredAt?: string;
  revision?: string | number | null;
  contentSha256?: string;
  url?: string;
}

export interface DiscoveryThemeItem {
  id: string;
  name?: string;
  title: string;
  category?: string;
  sectorBucket?: string;
  sourceChannel?: string;
  priorityScore?: number;
  highPriority?: boolean;
  isGlobal?: boolean;
  description?: string;
  change?: string;
  state?: string;
  publisher?: string;
  publishedAt?: string;
  publishedAtRaw?: string;
  acquiredAt?: string;
  judgmentAsOf?: string;
  priority?: string | number;
  sourceKind?: 'news' | 'event' | string;
  actionable?: boolean;
  next?: string;
  assets?: string[];
  chains?: Array<{ title?: string; summary?: string; steps?: string[] }>;
  counterPoints?: string[];
  conditions?: string[];
  materials?: DiscoveryMaterialItem[];
  relatedEvents?: Array<{
    eventId?: string;
    title: string;
    judgmentAsOf?: string;
    description?: string;
    next?: string;
    matchedUrl?: string;
    eventUpdatedAt?: string;
  }>;
  matchedThemes?: Array<{
    id: string;
    rank?: string;
    name: string;
    return5d?: number | null;
    stageCode?: string;
    stageLabel?: string;
  }>;
  trackSummary?: {
    id: string;
    enabled: boolean;
    scheduleLabel?: string;
    executionStatus?: string;
    qualityStatus?: string;
  } | null;
}

export interface DiscoveryResearchDraftModel {
  key: string;
  themeId: string;
  targetMode: 'fingpt' | 'claw';
  question: string;
  materialIds: string[];
  requestId: string;
  scenarioId?: string;
  asOf?: string;
  subjectKind?: string;
  subjectIdentity?: string;
  selectionLoading?: boolean;
  selectionReady?: boolean;
  selectionError?: string;
  staleArchive?: boolean;
  cutoff?: string;
  busy?: boolean;
  unknown?: boolean;
  error?: string;
  prepared?: {
    handoffId?: string;
    state?: string;
    cutoff?: string;
    sessionId?: string;
    contextFile?: string;
    message?: string;
    materials?: DiscoveryMaterialItem[];
    scenarioRequirements?: string[];
    scenarioIncomplete?: boolean;
  } | null;
}

export interface DiscoveryTrackDraftModel {
  key: string;
  themeId: string;
  condition: string;
  frequency: 'daily' | 'weekly';
  time: string;
  selectionLoading?: boolean;
  selectionReady?: boolean;
  selectionError?: string;
  busy?: boolean;
  unknown?: boolean;
  error?: string;
  saved?: {
    id: string;
    enabled: boolean;
    version?: number;
    modelLabel?: string;
    maxRunsPerDay?: number;
    scheduleLabel?: string;
    schedulerState?: string;
    executionStatus?: string;
    qualityStatus?: string;
    enableError?: string;
  } | null;
}

export interface HotInsightBeneficiary {
  symbol: string;
  rawSymbol?: string;
  name: string;
  market?: string;
  role?: string;
  isCore?: boolean;
  pct1d?: number | null;
  pct5d?: number | null;
  price?: number | null;
  currency?: string;
  logic?: string;
  source?: string;
}

export interface HotTradingStage {
  code: 'catalyst_start' | 'main_trend' | 'high_divergence' | 'cooling' | string;
  label: string;
  tone: 'emerald' | 'blue' | 'amber' | 'slate' | string;
  reason?: string;
  crowdingLabel?: string;
  crowdingPct?: number | null;
  crowdingDirection?: string;
  trendLabel?: string;
  industryName?: string;
  pe?: number | null;
  prosperityScore?: number | null;
  quantAsOf?: string;
}

export interface HotInsightFlash {
  id: string;
  title: string;
  summary?: string;
  publishedAt?: string;
  source?: string;
  origin?: string;
  matchReason?: string;
  url?: string;
}

export interface HotInsightCluster {
  id: string;
  rank: string;
  name: string;
  title: string;
  group?: string;
  isTradingActive?: boolean;
  channelBuckets: string[];
  heatScore: number;
  catalystPriority?: number;
  tradingStage?: HotTradingStage;
  status?: string;
  supportLevel?: string;
  activityLabel?: string;
  activitySummary?: string;
  thesis: string;
  recentChange?: string;
  chainRaw?: string;
  chainSteps: string[];
  market?: {
    asOf?: string;
    benchmark?: string;
    proxyCode?: string;
    proxyName?: string;
    return1d?: number | null;
    return5d?: number | null;
    return20d?: number | null;
    excess1d?: number | null;
    excess5d?: number | null;
    excess20d?: number | null;
    trendPoints?: number[];
  };
  beneficiaries: HotInsightBeneficiary[];
  divergences: Array<{ thesis: string; verify: string; kind: 'support' | 'counter' | 'neutral' | string }>;
  milestones: Array<{ window: string; event: string; check: string }>;
  relatedEvents: Array<{
    id: string;
    title: string;
    publishedAt?: string;
    impact?: string;
    kind: string;
    summary?: string;
    source?: string;
  }>;
  recentFlashes?: HotInsightFlash[];
  recentFlashCount?: number;
  docCount: number;
  updatedAt?: string;
}

export interface HotInsightBriefing {
  id: string;
  title: string;
  badge?: string;
  summary: string;
  mode?: string;
  dailyDate?: string;
  href?: string;
  items?: Array<{
    eventId?: string;
    storyId?: string;
    rank?: number;
    title: string;
    quote?: string;
    reason?: string;
    kind?: string;
    originalUrl?: string;
    aihotUrl?: string;
    matchedThemes?: Array<{
      id: string;
      name: string;
      rank?: string;
      stageLabel?: string;
      stageTone?: string;
      return5d?: number | null;
    }>;
  }>;
}

export interface HotInsightsModel {
  asOf?: string;
  retrievedAt?: string;
  cacheStale?: boolean;
  sourceLabel?: string;
  channels: Array<{ id: string; label: string; count: number }>;
  briefings: HotInsightBriefing[];
  clusters: HotInsightCluster[];
  aihotAvailable?: boolean;
  aihotMode?: string;
  quantEnrichmentReady?: boolean;
}

export interface HotEventCardModel {
  canonicalId: string;
  title: string;
  revision: number;
  occurredAt?: string;
  effectiveAt?: string;
  summary?: string;
  channelScores?: Array<{ channelId: string; channelName?: string; importance?: number; heat?: number; relevance?: number; increment?: number }>;
  materialCount?: number;
}

export interface HotEventDetailModel extends HotEventCardModel {
  requestedId: string;
  cutoff?: string;
  judgments: Array<{
    channelId: string;
    channelName?: string;
    inherited?: boolean;
    reason?: string;
    limitations?: string[];
    relevance?: number;
    importance?: number;
    heat?: number;
    informationIncrement?: number;
  }>;
  dateEvidence?: Array<{ kind: string; value: string; precision: string; timezone: string; evidenceId: string; evidenceRevision: number; quote: string }>;
  reports: Array<{
    materialId: string;
    title: string;
    url?: string;
    excerpt?: string;
    excerptIsPartial?: boolean;
    publishedAt?: string;
    acquiredAt?: string;
    revision?: number;
    state?: string;
    contentHash?: string;
    operators?: string[];
  }>;
  reportOffset: number;
  history: Array<{ revision: number; createdAt?: string; title: string }>;
  links: Array<{ id: string; relation: string }>;
}

export interface DossierSummaryItem {
  id: string;
  title: string;
  revision: number;
  archived?: boolean;
  updatedAt?: string;
  subject?: { kind: string; key: string; label: string };
}

export interface DossierRecordItem {
  id: string;
  kind: 'opinion' | 'catalyst' | 'risk' | 'note' | 'signal' | string;
  state: string;
  title: string;
  body: string;
  reason?: string;
  revision?: number;
  updatedAt?: string;
  createdAt?: string;
  watchFrom?: string | null;
  watchUntil?: string | null;
  evidenceIds?: string[];
}

export interface DossierDetailModel extends DossierSummaryItem {
  tracking?: { enabled: boolean; eligible?: boolean; reason?: string };
  records: DossierRecordItem[];
  evidence: Array<{
    id: string;
    title: string;
    source?: string;
    publishedAt?: string;
    retrievedAt?: string;
    sha256?: string;
    locator?: string;
    state?: string;
    errorCode?: string;
  }>;
  links: Array<{
    id: string;
    title: string;
    type?: string;
    quality?: string;
    sourceSessionId?: string;
    sessionHref?: string;
    state?: string;
    errorCode?: string;
  }>;
}

export interface IntelWorkspaceProps {
  view: IntelWorkspaceView;
  onChainError?: (event: string) => void;
  chainAssetHref?: (code: string) => string;
  routeHash?: string;
  title: string;
  subtitle?: string;
  notices?: WorkspaceNotice[];
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  message?: string | null;
  navTabs?: Array<{ id: string; label: string; href: string; active?: boolean }>;
  intel?: {
    tab: IntelFeedTab;
    tabs: Array<{ id: IntelFeedTab; label: string; href: string; active?: boolean }>;
    query: string;
    impact: string;
    group: string;
    category: string;
    platform: string;
    account: string;
    industry: string;
    code: string;
    stockError?: string;
    limit: number;
    asOf?: string;
    cacheStale?: boolean;
    panelError?: string;
    totalCount?: number;
    offset?: number;
    hasMoreWsc?: boolean;
    logics?: WorkspaceOption[];
    industries?: Array<{ key: string; name: string; total: number }>;
    accounts?: WorkspaceOption[];
    platforms?: WorkspaceOption[];
    stories?: IntelStoryFocusItem[];
    breakfastStories?: IntelStoryFocusItem[];
    tradingFocus?: IntelTradingFocusItem[];
    potentialEvents?: IntelEventItem[];
    challengeEvents?: IntelEventItem[];
    events?: IntelEventItem[];
    reports?: Array<{ id: string; title: string; source?: string; publishedAt?: string; summary?: string; statusLabel?: string }>;
    articles?: IntelArticleItem[];
    detail?: IntelDetailDrawerModel | null;
  } | null;
  discovery?: {
    horizon: 'short' | 'medium' | 'long';
    feedView: 'news' | 'events';
    query: string;
    publisher: string;
    publishers?: string[];
    filters: { category?: string; importance?: string; from?: string; to?: string; watchlist?: string };
    categories?: string[];
    importances?: string[];
    watchlists?: Array<{ id: string; name: string }>;
    watchlistItems?: Array<{
      asset: string;
      name: string;
      assetType?: string;
      watchlistId?: string;
      watchlistName?: string;
    }>;
    themes: DiscoveryThemeItem[];
    selectedId: string;
    activeTab: 'evidence' | 'counter' | 'conditions' | 'history';
    chainIndex: number;
    emptyState?: { title: string; code: string } | null;
    associationCandidates?: Array<{
      id: string;
      name?: string;
      title: string;
      judgmentAsOf?: string;
    }>;
    freshness?: {
      news?: {
        status?: string;
        retrievedAt?: string;
        latestPublishedAt?: string;
        cacheStatus?: string;
      };
      events?: {
        status?: string;
        sourceAsOf?: string;
        cacheStatus?: string;
      };
      sources?: Array<{
        id: string;
        label: string;
        status: string;
        count: number;
        retrievedAt?: string;
      }>;
    } | null;
    associationEvent?: string;
    associationBusy?: boolean;
    associationError?: string;
    tracksAvailable?: boolean | null;
    tracksError?: string;
    schedulerState?: string;
    handoffs?: Array<{
      handoffId: string;
      themeId?: string;
      title: string;
      state: string;
      targetMode: string;
      updatedAt?: string;
      sessionHref?: string;
    }>;
    historyError?: string;
    scenarios?: Array<{ id: string; name: string; unavailable?: boolean }>;
    scenarioError?: string;
    drawer?: {
      kind: 'research' | 'tracking' | 'source';
      key?: string;
      theme?: DiscoveryThemeItem;
      researchDraft?: DiscoveryResearchDraftModel;
      trackDraft?: DiscoveryTrackDraftModel;
      sourceMaterial?: DiscoveryMaterialItem;
    } | null;
  } | null;
  hot?: {
    view: 'events' | 'sources' | 'channels' | 'briefs' | 'research' | 'follows' | 'plans';
    statusState?: string;
    modelBlocked?: boolean;
    timezone: string;
    cutoff?: string;
    hasMore?: boolean;
    insights?: HotInsightsModel | null;
    insightsLoading?: boolean;
    insightsError?: string;
    watchlistItems?: Array<{ asset: string; name: string }>;
    filters: { channelId?: string; sort?: string; q?: string; topic?: string; institution?: string; asset?: string; from?: string; to?: string };
    channels: Array<{ channelId: string; name: string; version: number; topics: string[]; configJson?: string }>;
    events: HotEventCardModel[];
    detail?: HotEventDetailModel | null;
    selectedMaterialIds?: string[];
    brief?: { briefId: string; version: number; cutoff: string; channelId: string; markdownUrl: string; docxUrl: string; contentHash: string; limitations: string[]; events: HotEventDetailModel[] } | null;
    briefs?: Array<{ briefId: string; version: number; channelId: string; cutoff: string }>;
    briefHasMore?: boolean;
    follows?: Array<{ followId: string; version: number; kind: string; target: string; name: string; enabled: boolean }>;
    plans?: Array<{
      planId: string;
      version: number;
      name: string;
      enabled: boolean;
      scheduleLabel?: string;
      channelId?: string;
      firstRunAt?: string;
      intervalSeconds?: number;
      windowSeconds?: number;
      maxEvents?: number;
      timezone?: string;
      sort?: string;
    }>;
    selectedPlanId?: string;
    editPlan?: string;
    editPlanVersion?: number;
    planDraft?: {
      name?: string;
      channelId?: string;
      firstRunAt?: string;
      intervalSeconds?: string | number;
      windowSeconds?: string | number;
      maxEvents?: string | number;
      timezone?: string;
      sort?: string;
      enabled?: boolean;
    } | null;
    planRuns?: Array<{ runId: string; status: string; createdAt?: string; summary?: string }>;
    sources?: Array<{
      id: string;
      name?: string;
      enabled?: boolean;
      coverage?: string;
      parsedCount?: number;
      frequencySeconds?: number;
      catalogActivationAllowed?: boolean;
    }>;
    researchRows?: Array<{ runId: string; title: string; runState: string; deliveryState: string; stateVerified?: boolean; errorCode?: string; updatedAt?: string; sessionId?: string; targetMode?: 'claw' | 'fingpt'; manifestHash?: string; artifacts?: Array<{ id: string; name: string; url?: string; format?: string; verified?: boolean; changed?: boolean; sha256?: string }> }>;
    researchHasMore?: boolean;
    researchDraft?: { runId: string; state: string } | null;
    pendingRequestId?: string | null;
    editChannel?: string;
    editVersion?: number;
    channelDraftJson?: string;
  } | null;
  dossiers?: {
    mode: 'signals' | 'dossiers';
    selectedId: string;
    includeArchived: boolean;
    query: string;
    signalKind: string;
    forbidden?: boolean;
    detailLoading?: boolean;
    timelineError?: string;
    nextCursor?: string | null;
    timelineCursor?: string | null;
    items: DossierSummaryItem[];
    detail?: DossierDetailModel | null;
    timeline?: Array<{ title: string; body?: string; reason?: string; revision?: number; createdAt?: string }>;
    signals?: Array<{ id: string; dossierId: string; title: string; kind: string; state: string; body?: string; asOf?: string; source?: string; coverage?: string; stale?: boolean; missing?: string[]; evidenceIds?: string[] }>;
    coverageLabel?: string;
    missingLabels?: string[];
    scanCoverageLabel?: string;
    scanMissingLabels?: string[];
    activeForm?: '' | 'create' | 'record' | 'evidence' | 'link';
    formValues?: Record<string, string>;
    review?: { name: string; revision?: number; values: Record<string, string> } | null;
    preview?: { state: string; linkQuality?: string; isSession?: boolean; isBinary?: boolean; content?: string; truncated?: boolean } | null;
    previewError?: string;
    handoffAction?: string;
  } | null;
  eventLab?: EventLabSectionProps | null;
  search?: {
    kind: 'market' | 'industry' | 'documents';
    tabs: Array<{ id: 'market' | 'industry' | 'documents'; label: string; href: string; active?: boolean }>;
    description: string;
    capability?: { id: string; description?: string; sourceCount?: number; callableSourceCount?: number } | null;
    callable?: boolean;
    sourceOptions: WorkspaceOption[];
    selectedSource: string;
    sourceFallbackNotice?: boolean;
    routeQuery?: string;
    query: string;
    limit: number;
    handoffSessionId?: string;
    handoffDatasetIds?: string[];
    latestQuery?: {
      status: string;
      failureCode?: string;
      provider?: string;
      datasetStatus?: string;
      rowCount?: string | number;
      asOf?: string;
      missing?: string[];
      limitations?: string[];
    } | null;
  } | null;
  aihot?: {
    tab: 'daily' | 'hot' | 'weekly' | 'monthly' | 'archive' | 'manage' | 'item' | 'story' | 'topic';
    kind: 'daily' | 'weekly' | 'monthly';
    date: string;
    backHash?: string;
    canManage?: boolean;
    editions?: Array<{ key: string; title?: string; date?: string }>;
    recentEditions?: Array<{ key: string; label: string; href: string; active?: boolean }>;
    report?: {
      key: string;
      title?: string;
      summary?: string;
      pages: Array<{ id: string; label: string; items: Array<{ id: string; title: string; summary?: string; source?: string; href?: string }> }>;
      flashes?: Array<{ id: string; title: string; time?: string; summary?: string }>;
    } | null;
    hotEntries?: Array<{ id: string; rank?: number; title: string; heat?: string; summary?: string; href?: string; tag?: string }>;
    detail?: {
      kind: 'item' | 'story' | 'topic';
      id: string;
      title: string;
      markdown?: string;
      meta?: string;
      actionNotice?: string;
      items?: Array<{ id: string; title: string; summary?: string; href?: string; official?: boolean }>;
      groupReports?: Array<{ title: string; source?: string; url?: string }>;
      groupLoading?: boolean;
      groupError?: string;
    } | null;
    filter?: 'all' | 'official' | 'selected';
    order?: 'asc' | 'desc';
    outlineOpen?: boolean;
    months?: Record<string, { loading?: boolean; error?: string; items?: Array<{ key: string; title?: string }> }>;
    openMonths?: string[];
    management?: {
      accessDenied?: boolean;
      section?: string;
      status?: string;
      data?: Record<string, unknown> | null;
      selection?: Record<string, unknown> | null;
      sourceDetail?: Record<string, unknown> | null;
      preview?: Record<string, unknown> | null;
    } | null;
  } | null;
  onRefresh?: () => void;
  onIntelFilterChange?: (patch: Record<string, string>) => void;
  onIntelStockSubmit?: (code: string) => void;
  onIntelAction?: (action: string, id?: string) => void;
  onDiscoveryAction?: (action: string, id?: string) => void;
  onDiscoveryFilterChange?: (key: string, value: string) => void;
  onDiscoveryDraftChange?: (field: string, value: string | string[]) => void;
  onDiscoverySubmit?: (kind: 'research' | 'tracking') => void;
  onHotAction?: (action: string, payload?: Record<string, string>) => void;
  onHotSubmit?: (formKind: string, values: Record<string, string | string[]>) => void;
  onHotSelectMaterial?: (materialId: string, selected: boolean) => void;
  onDossierAction?: (action: string, payload?: Record<string, string>) => void;
  onDossierFilterChange?: (key: string, value: string | boolean) => void;
  onDossierSubmit?: (formName: string, values: Record<string, string>) => void;
  onSearchSubmit?: (payload: { source: string; query: string; limit?: number }) => void;
  onSearchHandoff?: (mode: 'fingpt' | 'claw') => void;
  onAihotAction?: (action: string, payload?: Record<string, string>) => void;
}

export type SimulationModeKind = 'frameworks' | 'etf-paper' | 'strategies' | 'events' | 'scores';

export interface FrameworkCatalogCard {
  slug: string;
  symbol: string;
  domain: string;
  name: string;
  question: string;
  chain: string[];
  version?: string;
  status?: string;
  coverage?: number | null;
  updatedAt?: string;
}

export interface FrameworkBotModel {
  open: boolean;
  mode: 'explain' | 'verify';
  sessionId?: string;
  revision?: string;
  bridgeReady?: boolean;
  busy?: boolean;
  error?: string;
  errorCode?: string;
  draft?: string;
  messages?: Array<{ id?: string; role: 'user' | 'assistant' | string; text: string }>;
}

export interface EtfPaperResultModel {
  id: string;
  strategyId: string;
  version: string;
  dataSource: string;
  dataCutoff: string;
  ledgerGapDay?: string;
  missing?: string[];
  metrics: WorkspaceMetric[];
  positions: Array<{ symbol: string; shares: number; targetWeight: string; reason: string }>;
  orders: Array<{ symbol: string; side: 'buy' | 'sell'; quantity: number; remaining: number; status: string; reason: string }>;
  fillsCount: number;
  limitations: string[];
  mechanicalShadowReturn?: string;
  reconciliationJson?: string;
}

export interface StrategyValidationRunSummary {
  id: string;
  datasetId: string;
  datasetName: string;
  horizon: number;
  createdAt: string;
}

export interface StrategyValidationRuleSummary {
  id: string;
  label: string;
  signalCount: string;
  downsideRate: string;
  downsideCi95?: string;
  saleRate: string;
  saleCi95?: string;
  saleMeanPts: string;
  saleCiEffect?: string;
  matchedCount: string;
  triggerMean: string;
  controlMean: string;
  matchedDiffPts: string;
  matchedCi95?: string;
}

export interface StrategyValidationEventRow {
  date: string;
  ticker: string;
  holdReturn: string;
  sellAdvantage: string;
  openExecutable: string;
  controlTicker: string;
  controlReturn: string;
}

export interface SimulationWorkspaceProps {
  mode: SimulationModeKind;
  title: string;
  subtitle?: string;
  notices?: WorkspaceNotice[];
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  message?: string | null;
  frameworks?: {
    slug?: string | null;
    anchor?: string;
    status: 'ready' | 'loading' | 'error';
    error?: string;
    items: FrameworkCatalogCard[];
    detail?: {
      slug: string;
      name: string;
      embedUrl: string;
      native: boolean;
      revision: string;
      asOf?: string;
      importedAt?: string;
    } | null;
    bot?: FrameworkBotModel | null;
  } | null;
  etfPaper?: {
    readinessGaps: string[];
    runs: Array<{ id: string; label: string }>;
    selectedRunId?: string;
    result?: EtfPaperResultModel | null;
  } | null;
  strategies?: {
    datasets: Array<{ id: string; name: string; sha256?: string }>;
    runs: StrategyValidationRunSummary[];
    selectedFileName?: string;
    draft: {
      dataset_id: string;
      rules: string[];
      horizon: number;
      high_window: number;
      volume_ratio: number;
      near_high_pct: number;
      ma_previous_gap_pct: number;
      ma_close_gap_pct: number;
      sell_cost_bps: number;
    };
    detailLoading?: boolean;
    detail?: {
      id: string;
      datasetName: string;
      horizon: number;
      createdAt: string;
      rules: StrategyValidationRuleSummary[];
      coverageSummary?: string;
      configurationRows?: Array<{ label: string; value: string }>;
    } | null;
    selectedRule?: string;
    eventsLoading?: boolean;
    events?: {
      offset: number;
      limit: number;
      total: number;
      items: StrategyValidationEventRow[];
    } | null;
  } | null;
  eventLab?: EventLabSectionProps | null;
  onRefresh?: () => void;
  onFrameworkRetry?: () => void;
  onFrameworkAnchor?: (anchor: string) => void;
  onFrameworkBotOpen?: () => void;
  onFrameworkBotClose?: () => void;
  onFrameworkBotDraftChange?: (value: string) => void;
  onFrameworkBotSubmit?: (question: string) => void;
  onFrameworkBotVerify?: () => void;
  onEtfReplaySubmit?: (file: File | null) => void;
  onEtfSelectRun?: (runId: string) => void;
  onStrategySelectFile?: (file: File | null) => void;
  onStrategyImport?: () => void;
  onStrategyDraftChange?: (patch: Record<string, unknown>) => void;
  onStrategyRun?: () => void;
  onStrategyReload?: () => void;
  onStrategySelectRun?: (runId: string) => void;
  onStrategySelectRule?: (ruleId: string) => void;
  onStrategyEventsPage?: (offset: number) => void;
}

export type SkillsKindFilter =
  | 'skill'
  | 'connector'
  | 'plugin'
  | 'method'
  | 'workflow'
  | 'tool'
  | 'data';

export type SkillsViewFilter = 'library' | 'mine' | 'plans' | 'connections' | 'market';

export interface CapabilityWorkspaceEntry {
  id: string;
  kind: SkillsKindFilter;
  name: string;
  description: string;
  category: string;
  instituteGroup?: string;
  instituteGroupLabel?: string;
  instituteDivision?: string;
  skillScope?: 'shared' | 'dedicated';
  skillScopeLabel?: string;
  source: string;
  sourceKey: 'builtin' | 'mine';
  status: string;
  statusLabel: string;
  available: boolean;
  version?: string | number | null;
  formats?: string[];
  scenarios?: string[];
  inputs?: Array<{ name?: string; label?: string; type?: string; required?: boolean }>;
  tools?: string[];
  sampleParams?: Record<string, unknown>;
  dependencies?: string[];
  linkedCapabilities?: Array<{ id: string; name: string; source: 'required' | 'recommended' }>;
  reason?: string;
  toolId?: string;
  instructions?: string;
  builtin?: boolean;
  enabled?: boolean;
  hasDraft?: boolean;
  checksValid?: boolean;
  checksStatus?: string;
  checksIssues?: Array<{ code: string; message: string; path?: string }>;
  versions?: Array<{ version: number; current?: boolean }>;
  versionDetail?: Record<string, unknown> | null;
}

export interface DataCatalogCapabilityCard {
  id: string;
  name: string;
  category: string;
  description: string;
  toolId: string;
  sourceCount: number;
  callableSourceCount: number;
  fields: string[];
  markets: string[];
}

export interface DataCatalogSourceCard {
  id: string;
  name: string;
  family: string;
  sourceType: string;
  description: string;
  authType: string;
  markets: string[];
  fee?: string;
  integrationState: string;
  health: string;
  callable: boolean;
  codeExists: boolean;
  integrationCompleted: boolean;
  configured: boolean;
  allowed: boolean;
}

export interface AutomationPlanCard {
  id: string;
  name: string;
  enabled: boolean;
  targetKind: string;
  targetId: string;
  targetVersion?: string | number | null;
  nextRunAt?: string;
  lastRunId?: string;
  researchStatusLabel?: string;
  deliveryStatus?: string;
  scheduleLabel?: string;
}

export interface AutomationRunSummary {
  id: string;
  automationId?: string;
  name?: string;
  researchStatus: string;
  researchStatusLabel: string;
  deliveryStatus?: string;
  scheduledAt?: string;
  retryable?: boolean;
}

export interface MCPMarketplaceServerCard {
  registryId: string;
  name: string;
  title?: string;
  version: string;
  isLatest?: boolean;
  description?: string;
  installable: boolean;
  supportLabel: string;
  artifactStatus: string;
  stale?: boolean;
  packageFacts: string[];
}

export interface MCPInstallationSummary {
  id: string;
  registryId: string;
  serverName: string;
  serverVersion: string;
  runtimeStatus: string;
  active: boolean;
}

export interface MCPServerDialogModel {
  registryId: string;
  name: string;
  title?: string;
  version: string;
  status: string;
  isLatest?: boolean;
  stale?: boolean;
  failureCode?: string;
  description?: string;
  repository?: string;
  packageFacts: string[];
  remoteFacts: string[];
  supportReason: string;
  runtimeAvailable?: boolean;
  installStatus: 'not_installed' | 'installed';
  probeStatus: 'not_run' | 'ready' | 'failed';
  enableStatus: 'disabled' | 'enabled';
  authorizationStatus: 'not_authorized' | 'authorized';
  installationId?: string;
  selectedTarget?: string;
  targets: Array<{ value: string; kind: 'local' | 'remote'; title: string; subtitle: string; disabled?: boolean }>;
  busy?: string;
  error?: string;
  preview?: {
    targetKind: 'local' | 'remote';
    source: string;
    version: string;
    summarySha256: string;
    argv: string[];
    installArgv: string[];
    artifacts: Array<{ name: string; filename?: string; version?: string; sha256?: string; integrity?: string; sizeLabel: string }>;
    environmentVars: Array<{ name: string; description?: string; isSecret?: boolean }>;
  } | null;
  tools?: Array<{
    name: string;
    description?: string;
    schemaSha256?: string;
    riskTier: 'read_only' | 'private_data' | 'external_write_high_risk';
    allowUnattended?: boolean;
    authorized?: boolean;
  }>;
  canAuthorizeSession?: boolean;
}

export interface CapabilityEditorDraftModel {
  id?: string;
  kind: 'skill' | 'workflow';
  name: string;
  slug: string;
  category: string;
  description: string;
  scenariosText: string;
  dependenciesText: string;
  methodRequiredText: string;
  methodRecommendedText: string;
  methodExcludedText: string;
  defaultFormats: string[];
  requiredTools: string[];
  instructions: string;
  inputs: Array<{ name: string; label: string; type: string; required: boolean }>;
  steps: Array<{
    clientKey: string;
    type: string;
    title: string;
    instruction: string;
    skillId: string;
    tools: string[];
  }>;
  files: Array<{ path: string; content?: string; sha256?: string; reviewed?: boolean }>;
  announcement?: string;
}

export interface SkillsWorkspaceProps {
  routeMode: 'skills' | 'automations';
  kind: SkillsKindFilter;
  view: SkillsViewFilter;
  context?: string;
  title: string;
  subtitle?: string;
  notices?: WorkspaceNotice[];
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  message?: string | null;
  formMode?: '' | 'editor' | 'conversation' | 'copy' | 'manage';
  filters: {
    source: string;
    group?: string;
    category: string;
    status: string;
    query: string;
    dataView?: 'capabilities' | 'sources';
    dataMarket?: string;
    dataStatus?: string;
    dataAuth?: string;
  };
  categories?: string[];
  entries: CapabilityWorkspaceEntry[];
  catalogEntries?: CapabilityWorkspaceEntry[];
  tools?: Array<{
    id: string;
    name: string;
    description?: string;
    selectable?: boolean;
    source?: string;
    domain?: string;
    capability?: string;
    availability?: string;
    executionSurface?: string;
    parameters?: Record<string, unknown>;
    businessFields?: string[];
    dataSources?: string[];
    publicSources?: string[];
    credentialSources?: string[];
    sourceBindings?: Array<{
      sourceId: string;
      sourceName: string;
      priority: number;
      datasets: string[];
      implemented: boolean;
      callable: boolean;
      isPrimary: boolean;
      health: string;
      fee: string;
    }>;
    lastRun?: {
      toolName: string;
      lastSource: string;
      lastStatus: string;
      lastLatencyMs: number;
      lastCacheHit: boolean;
      lastRowCount: number;
      lastAt: string;
      lastErrorCode: string;
    } | null;
    doc?: {
      summary: string;
      overview: string;
      parameters: Array<{
        name: string;
        type: string;
        required: string;
        constraint: string;
        description: string;
      }>;
      returns: Array<{
        name: string;
        type: string;
        unit: string;
        description: string;
      }>;
      providers: Array<{
        priority: string;
        sourceId: string;
        credential: string;
        coverage: string;
        fields: string;
        limitations: string;
      }>;
      example: string;
    } | null;
  }>;
  dataCatalog?: {
    summary: {
      capabilities: number;
      sources: number;
      callableSources: number;
      needsConfiguration: number;
      unavailable: number;
    };
    capabilities: DataCatalogCapabilityCard[];
    sources: DataCatalogSourceCard[];
    categories: string[];
    markets: string[];
  } | null;
  connections?: Array<{
    id: string;
    name: string;
    description?: string;
    statusLabel: string;
    live?: boolean;
    tools?: Array<{ id: string; name: string }>;
  }>;
  probe?: {
    sourceId: string;
    health: string;
    healthLabel: string;
    durationMs?: number | null;
    failureCode?: string;
  } | null;
  automations?: AutomationPlanCard[];
  automationRuns?: AutomationRunSummary[];
  reportWorkflows?: Array<{ id: string; name: string; currentVersion?: number; nextRunAt?: string }>;
  automationTargets?: Array<{ value: string; label: string }>;
  deliveryChannels?: Array<{ id: string; name: string; kind: string; enabled: boolean }>;
  automationFormOpen?: boolean;
  mcpMarketplace?: {
    registries: Array<{ id: string; name: string; official?: boolean }>;
    selectedRegistryId: string;
    query: string;
    loading?: boolean;
    syncing?: boolean;
    error?: string;
    stale?: boolean;
    failureCode?: string;
    fetchedAt?: string;
    count?: number;
    runtimeAvailable?: boolean | null;
    runtimeError?: string;
    items: MCPMarketplaceServerCard[];
    installations: MCPInstallationSummary[];
    approvals: Array<{ id: string; toolName: string; installationId: string; version: string }>;
    approvalBusyId?: string;
    publisher?: {
      source: string;
      error?: string;
      busy?: boolean;
      result?: {
        valid: boolean;
        sha256?: string;
        canonicalJson?: string;
        validateCmd?: string;
        publishCmd?: string;
        executed?: boolean;
        issues?: Array<{ path: string; message: string }>;
      } | null;
    };
  } | null;
  previewDialog?: CapabilityWorkspaceEntry | null;
  mcpServerDialog?: MCPServerDialogModel | null;
  editorDraft?: CapabilityEditorDraftModel | null;
  creationDraft?: { kind: 'skill' | 'workflow'; goal: string } | null;
  copyDraft?: { id: string; sourceName: string; name: string; slug: string } | null;
  manageDetail?: {
    kind: 'capability' | 'tool' | 'data_capability' | 'data_source';
    id: string;
    title: string;
    subtitle?: string;
    description?: string;
    raw?: Record<string, unknown>;
  } | null;
  pluginHostMounted?: boolean;
  onRefresh?: () => void;
  onKindChange?: (kind: SkillsKindFilter) => void;
  onViewChange?: (view: SkillsViewFilter) => void;
  onFilterChange?: (patch: Partial<SkillsWorkspaceProps['filters']>) => void;
  onPreviewEntry?: (entry: CapabilityWorkspaceEntry) => void;
  onClosePreview?: () => void;
  onUseEntry?: (entry: CapabilityWorkspaceEntry) => void;
  onManageEntry?: (id: string) => void;
  onCreateCapability?: (mode: 'conversation' | 'manual') => void;
  onImportCapabilityFile?: (file: File) => void;
  onCancelForm?: () => void;
  onSaveEditorDraft?: (draft: CapabilityEditorDraftModel) => void;
  onEditorAction?: (action: string, payload?: Record<string, unknown>) => void;
  onSubmitCreation?: (goal: string) => void;
  onSubmitCopy?: (payload: { name: string; slug: string }) => void;
  onCapabilityAction?: (id: string, action: 'enable' | 'disable' | 'check' | 'publish' | 'edit' | 'copy') => void;
  onProbeSource?: (sourceId: string) => void;
  onOpenAutomationForm?: (open: boolean) => void;
  onSaveAutomation?: (values: Record<string, unknown>) => void;
  onAutomationAction?: (id: string, action: 'run' | 'enable' | 'disable' | 'delete' | 'retry-run' | 'migrate-legacy') => void;
  onSaveDeliveryChannel?: (values: Record<string, string>) => void;
  onMCPAction?: (action: string, payload?: Record<string, unknown>) => void;
  onOpenMCPServer?: (identity: { registryId: string; serverName: string; serverVersion: string }) => void;
  onCloseMCPServer?: () => void;
  onMCPInstallAction?: (action: string, payload?: Record<string, unknown>) => void;
  onMCPToolPolicySubmit?: (toolName: string, payload: { riskTier: string; allowUnattended: boolean }) => void;
  onMCPPublisherAction?: (action: 'validate' | 'preview', source: string) => void;
}

export interface ReportProjectSummary {
  id: string;
  name: string;
  description?: string;
  status: string;
  statusLabel: string;
  currentVersion?: number | null;
  executionMode?: string;
  instituteGroup?: string;
  skillIds?: string[];
  datahubTools?: string[];
  deliveryFormats: string[];
  blockCount?: number;
  blockTitles?: string[];
  stepCount?: number;
  channels?: string[];
  chartCount?: number;
  tableCount?: number;
  narrativeCount?: number;
  resourceCount?: number;
  historicalCount?: number;
  runCount?: number;
  recentRuns?: Array<{
    id: string;
    status: string;
    statusLabel: string;
    periodLabel?: string;
    finalizationStatus?: string;
  }>;
  scheduleKind?: string;
  scheduleEnabled?: boolean;
  dispatchMode?: string;
  nextRunAtLabel?: string;
  isDue?: boolean;
  dueReason?: string;
  pendingRunCount?: number;
  latestRun?: {
    id: string;
    status?: string;
    statusLabel: string;
    periodLabel?: string;
    agentName?: string;
    updatedAtLabel: string;
    finalizationStatus?: string;
    finalizationLabel: string;
  } | null;
}

export interface ReportWorkflowStepModel {
  id: string;
  order: number;
  title: string;
  stage: string;
  channels: string[];
  tool?: string;
  workbook?: string;
  instruction: string;
  targets: string[];
}

export interface ReportRunStepStateModel extends ReportWorkflowStepModel {
  status: 'pending' | 'running' | 'completed' | 'skipped' | 'failed';
  note?: string;
  updatedAtLabel?: string;
}

export interface ReportContentBlueprintModel {
  charts: Array<{
    id: string;
    title: string;
    workbook: string;
    sheet: string;
    chartType: string;
    nativePart: string;
    series: string[];
  }>;
  tables: Array<{
    id: string;
    title: string;
    workbook: string;
    sheet: string;
    columns: string[];
    filterSummary: string;
  }>;
  narratives: Array<{
    id: string;
    title: string;
    mode: string;
    targetWords?: number;
    maxWords?: number;
    minNewsCount?: number;
    keywords: string[];
    workbook: string;
    sourceRefs: string[];
  }>;
  fields: Array<{ id: string; title: string; sourceKind: string }>;
  retrieval?: {
    mode: string;
    topK?: number;
    rerankEnabled: boolean;
    rerankProvider: string;
  };
  complianceConstraints: string[];
  forbiddenTerms: string[];
  templateAssets: string[];
}

export interface ReportRunDetailModel {
  id: string;
  version: number;
  trigger: string;
  executionMode?: 'external_harness' | 'local_claw' | string;
  status: string;
  statusLabel: string;
  executionPurpose: 'production' | 'historical_acceptance' | string;
  periodLabel: string;
  agentName?: string;
  summary?: string;
  revisionOf?: string;
  revisionNotes?: string;
  reviewNotes?: string;
  reviewedAtLabel?: string;
  evidence?: Array<{ source: string; tool: string; asOf: string; note: string }>;
  stepStates?: ReportRunStepStateModel[];
  webhookDelivery?: { status: string; statusCode?: number; error?: string };
  dataStatus?: string;
  qualityStatus?: string;
  deliveryStatus?: string;
  finalizationStatus?: string;
  dataStatusLabel: string;
  qualityStatusLabel: string;
  deliveryStatusLabel: string;
  finalizationStatusLabel: string;
  weeklyDataSourceLabel?: string;
  weeklyCutoff?: string;
  frozenAt?: string;
  updatedAtLabel?: string;
  createdAtLabel?: string;
  sessionId?: string;
  failureCode?: string;
  missing?: string[];
  monitoringEnded?: boolean;
  canCancel?: boolean;
  canRetry?: boolean;
  retryLabel?: string;
  invalid?: boolean;
  artifacts: Array<{
    name: string;
    format?: string;
    size?: number;
    sizeLabel?: string;
    source?: string;
    url?: string;
    previewUrl?: string;
    valid: boolean;
  }>;
  evidenceSummary?: {
    datasetSnapshotSha256?: string;
    refreshManifestCount?: number;
    subagents?: Array<{ name: string; status: string }>;
  };
}

export interface ReportProjectDetailModel {
  id: string;
  name: string;
  description?: string;
  status: string;
  statusLabel: string;
  currentVersion?: number | null;
  executionMode?: string;
  instituteGroup?: string;
  skillIds?: string[];
  datahubTools?: string[];
  instructions?: string;
  isDue?: boolean;
  dueReason?: string;
  deliveryFormats: string[];
  ready: boolean;
  isWeeklyExcel: boolean;
  runs: ReportRunDetailModel[];
  resources: Array<{
    roleLabel: string;
    path: string;
    excluded?: boolean;
    downloadUrl?: string;
    sizeLabel: string;
  }>;
  providers: Array<{ id: string; name: string; ready: boolean; health: string }>;
  workbookPolicies: Array<{
    workbook: string;
    name?: string;
    providersText: string;
    requiredCellCount?: number;
    sheetGroups?: string[];
    requiredDateCell?: string;
    maxAgeDays?: number;
    stabilityChecks?: number;
    timeoutSeconds?: number;
  }>;
  workflowSteps?: ReportWorkflowStepModel[];
  contentBlueprint?: ReportContentBlueprintModel;
  blocks: Array<{ id?: string; kind: string; title: string; required: boolean; sourceRefs?: string[] }>;
  versions: Array<{ version: number; current: boolean; published: boolean }>;
  historicalArtifacts: Array<{ name: string; sizeLabel: string }>;
  schedule: {
    kind: 'manual' | 'once' | 'daily' | 'weekly' | 'monthly';
    onceAt: string;
    weekday: number;
    dayOfMonth?: number;
    hour: number;
    minute: number;
    timezone: string;
    enabled: boolean;
    dispatchMode?: 'mcp_pull' | 'webhook' | 'local_claw';
    webhookUrl?: string;
    nextRunAtLabel?: string;
    lastTriggeredAtLabel?: string;
    canEnable: boolean;
  };
  weeklyProductionSummary?: string;
}

export interface ReportsWorkspaceProps {
  reportView?: 'desk' | 'workflows' | 'library' | 'local' | 'team' | 'templates';
  reportEditor?: boolean;
  allowed: boolean;
  invalid?: boolean;
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  notices?: WorkspaceNotice[];
  projectId?: string;
  activeTab: 'production' | 'configuration' | 'history';
  selectedRunId?: string;
  directoryFilters: { query: string; status: string };
  allItems?: ReportProjectSummary[];
  items: ReportProjectSummary[];
  detail?: ReportProjectDetailModel | null;
  onRefresh?: () => void;
  onSelectProject?: (projectId: string) => void;
  onDirectoryFilterChange?: (filters: { query: string; status: string }) => void;
  onTabChange?: (tab: 'production' | 'configuration' | 'history') => void;
  onSelectRun?: (runId: string) => void;
  onTriggerRun?: (projectId: string, historical: boolean) => void;
  onCancelRun?: (runId: string) => void;
  onRetryRun?: (runId: string) => void;
  onProbeProvider?: (providerId: string) => void;
  onSaveSchedule?: (projectId: string, values: {
    kind: 'manual' | 'once' | 'daily' | 'weekly' | 'monthly';
    onceAt?: string;
    weekday?: number;
    dayOfMonth?: number;
    hour?: number;
    minute?: number;
    timezone?: string;
    enabled?: boolean;
    dispatchMode?: 'mcp_pull' | 'webhook' | 'local_claw';
    webhookUrl?: string;
  }) => void;
  onQuickCreate?: (payload: {
    workflow_id: string;
    name: string;
    description?: string;
    institute_group?: string;
    skill_ids?: string[];
    datahub_tools?: string[];
    instructions?: string;
    blocks?: Array<{ id: string; title: string; kind: string; required: boolean; source_refs: string[] }>;
    steps?: Array<{
      id: string;
      title: string;
      stage?: string;
      channels?: string[];
      instruction?: string;
    }>;
    delivery_formats?: string[];
    schedule?: Record<string, unknown> | null;
    publish?: boolean;
  }) => Promise<unknown> | void;
  onRenameWorkflow?: (projectId: string, name: string) => Promise<unknown> | void;
  onReorderWorkflows?: (workflowIds: string[]) => Promise<unknown> | void;
  onDeleteWorkflow?: (projectId: string, name?: string) => Promise<unknown> | void;
  onDispatchHarness?: (
    projectId: string,
    payload: {
      periodLabel?: string;
      agentName?: string;
      revisionNotes?: string;
      webhookUrl?: string;
      openHarnessBridge?: boolean;
    },
  ) => Promise<unknown> | void;
  onUploadArtifact?: (
    runId: string,
    files: FileList | File[],
    opts?: { markReadyForReview?: boolean },
  ) => Promise<unknown> | void;
  onReviewRun?: (
    runId: string,
    payload: { decision: 'approve' | 'reject'; notes?: string; redispatch?: boolean },
  ) => Promise<unknown> | void;
  onSaveSpec?: (
    projectId: string,
    manifestPatch: Record<string, unknown>,
    opts?: { publish?: boolean; workflow?: { steps: Array<Record<string, unknown>> } },
  ) => Promise<unknown> | void;
  onUploadTemplate?: (projectId: string, file: File, targetDir?: string) => Promise<unknown> | void;
  onFetchBrief?: (projectId: string, runId?: string) => Promise<{
    clipboard_prompt?: string;
    codex_cron_prompt?: string;
    [key: string]: unknown;
  } | null>;
}

export interface ResearchBotItemModel {
  id: string;
  name: string;
  enabled: boolean;
  definitionVersion: number;
  avatar: string;
  color: string;
  objective: string;
  keywords: string[];
  watchlist: string[];
  intervalMinutes: number;
  nextRunAt?: string;
  modelProvider: string;
  modelId: string;
  skillsCount: number;
  latestRun?: {
    statusLabel: string;
    summary?: string;
    failureCode?: string;
    botResult?: {
      headline: string;
      judgment: string;
      signal: string;
      confidence?: string | number;
      buyZone?: string;
      sellZone?: string;
      risks?: string[];
      triggers?: string[];
    } | null;
  } | null;
}

export interface ResearchBotDraftModel {
  existingId?: string;
  requestId: string;
  name: string;
  avatar: string;
  color: string;
  intervalMinutes: number;
  objective: string;
  keywordsText: string;
  watchlistText: string;
  model: string;
  approvedTools: string[];
  skills: string[];
  argumentsJson: string;
}

export interface OperationsMetricsData {
  usage: {
    tokensKnown: boolean;
    tokensTotal: string;
    tokensInput?: string;
    tokensOutput?: string;
    sessions: string;
    turns: string;
    averageDurationMs?: string;
    cost: string;
    models: Array<{ model: string; sessions: string }>;
  };
  tools: {
    clawTasks: string;
    subagentsTotal: string;
    subagentsSuccessRate: string;
    subagentsFailureRate: string;
    calls: string;
    approved: string;
    denied: string;
    items: Array<{ name: string; calls: string; failures: string; averageDuration: string }>;
  };
  reports: {
    runs: string;
    active: string;
    completed: string;
    deliveryIncomplete: string;
    excelRefreshes: string;
    datasetSnapshots: string;
    subagents: string;
    artifacts: string;
    artifactBytes: string;
    enabledSchedules: string;
  };
  datahub: {
    calls: string;
    snapshotsCount: string;
    snapshotRows: string;
    snapshotBytes: string;
    sources: Array<{ source: string; snapshots: string }>;
    recentErrors: Array<{ capability: string; failureCode: string; source?: string; at?: number }>;
  };
  services: Array<{
    id: string;
    label: string;
    port: string | number;
    processRunning: boolean;
    healthPassed: boolean;
    uptimeLabel: string;
  }>;
  lastSuccessfulCommunication?: string;
  storage: Array<{ name: string; files: string; last24hLabel: string; sizeLabel: string }>;
}

export interface OperationsWorkspaceProps {
  section: 'research-bots' | 'claw-views' | 'operations';
  notices?: WorkspaceNotice[];
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  message?: string | null;
  researchBots?: {
    uncertain?: boolean;
    items: ResearchBotItemModel[];
    modelOptions: WorkspaceOption[];
    toolOptions: WorkspaceOption[];
    skillOptions: WorkspaceOption[];
    draft?: ResearchBotDraftModel | null;
    history?: {
      botId: string;
      botName: string;
      loading?: boolean;
      error?: string;
      nextBefore?: string | null;
      items: Array<{
        id: string;
        statusLabel: string;
        timestampLabel: string;
        trigger: string;
        definitionVersion: number;
        sessionId?: string;
        summary?: string;
        evidenceJson?: string;
      }>;
    } | null;
  } | null;
  clawViews?: {
    view: 'projects' | 'plans' | 'skills';
    mode: 'claw' | 'fingpt';
    sessionId?: string | null;
    projectId: string;
    projects: Array<{ id: string; name: string; archived?: boolean }>;
    projectDetail?: {
      id: string;
      name: string;
      archived?: boolean;
      sessions: Array<{ id: string; title: string; href: string }>;
      files: Array<{ id: string; name: string; sessionId: string; sessionTitle: string; kindLabel: string; previewUrl?: string; url?: string; sha256?: string }>;
      datasets: Array<{ datasetId: string; name: string; sessionId: string; sessionTitle: string }>;
    } | null;
    newProjectName?: string;
    renameValue?: string;
    targetSessionId?: string;
    automations?: AutomationPlanCard[];
    runs?: Array<{
      id: string;
      name: string;
      triggerLabel: string;
      statusLabel: string;
      automationId: string;
      versionLabel: string;
      createdAtLabel: string;
      failureCode?: string;
      resultError?: string;
      resultText?: string;
      sessionId?: string;
      files?: Array<{ id: string; name: string; url?: string; previewUrl?: string }>;
    }>;
    capabilities?: Array<{ id: string; name: string; description?: string; enabled?: boolean }>;
  } | null;
  operations?: {
    range: 'today' | '7d' | '30d';
    data?: OperationsMetricsData | null;
  } | null;
  onRefresh?: () => void;
  onBotNew?: () => void;
  onBotCancel?: () => void;
  onBotDraftChange?: (patch: Partial<ResearchBotDraftModel>) => void;
  onBotSubmit?: (draft: ResearchBotDraftModel) => void;
  onBotAction?: (botId: string, action: 'edit' | 'run' | 'enable' | 'disable' | 'history' | 'delete') => void;
  onBotCloseHistory?: () => void;
  onBotOlderHistory?: () => void;
  onClawProjectSelect?: (projectId: string) => void;
  onClawProjectCreate?: (name: string) => void;
  onClawProjectRename?: (projectId: string, name: string) => void;
  onClawProjectArchive?: (projectId: string, archived: boolean) => void;
  onClawNewSession?: (projectId: string) => void;
  onClawMoveSession?: (sessionId: string, projectId: string) => void;
  onClawReferenceTargetChange?: (sessionId: string) => void;
  onClawReferenceFile?: (payload: { fileId: string; sourceSessionId: string; sha256?: string }) => void;
  onClawScheduleAction?: (action: 'refresh' | 'new-task' | 'run' | 'edit-in-chat' | 'enable' | 'disable' | 'delete', id?: string) => void;
  onClawSkillShortcut?: (skillId: string) => void;
  onOperationsRangeChange?: (range: 'today' | '7d' | '30d') => void;
}

export interface ProgressEntryItem {
  id: string;
  featureId: string;
  date: string;
  dateLabel: string;
  year: string;
  title: string;
  summary: string;
  module: string;
  statusOrKind: string;
  statusOrKindLabel: string;
  href: string;
  open?: boolean;
  blocked?: { reason: string; next: string } | null;
  scope: string;
  next: string;
  owner: string;
  included: boolean;
  platformsLabel: string;
  activationLabel: string;
  limitations: string;
  sourceUrl: string;
  evidence: Array<{ label: string; url: string }>;
}

export interface ProgressWorkspaceProps {
  tab: 'overview' | 'changelog';
  invalid?: boolean;
  loading?: boolean;
  error?: string | null;
  asOf?: string;
  filters: {
    status: string;
    kind: string;
    module: string;
    item?: string;
    month?: string;
  };
  modules: string[];
  entries: ProgressEntryItem[];
  months: Array<{ month: string; label: string; count: number; href: string; active?: boolean }>;
  missingTarget?: boolean;
  notices?: WorkspaceNotice[];
  onTabChange?: (tab: 'overview' | 'changelog') => void;
  onFilterChange?: (patch: Partial<ProgressWorkspaceProps['filters']>) => void;
  onSelectTarget?: (itemId: string) => void;
  onRetry?: () => void;
}

export interface HistorySessionItem {
  id: string;
  mode: 'fingpt' | 'claw';
  title: string;
  status: string;
  statusLabel: string;
  model?: string;
  updatedAtLabel?: string;
  deletedAtLabel?: string;
  retentionLabel?: string;
  historyWarning?: string;
  href: string;
}

export interface AccountHistoryWorkspaceProps {
  section: 'history' | 'account';
  notices?: WorkspaceNotice[];
  history?: {
    view: 'active' | 'deleted';
    filter: string;
    mode: 'all' | 'fingpt' | 'claw';
    sessions: HistorySessionItem[];
    busy?: boolean;
    error?: string | null;
  } | null;
  account?: {
    user?: {
      id: string;
      username: string;
      role: 'admin' | 'user' | string;
      mcp_readonly_enabled?: boolean;
      permissions?: AccountGovernancePermissions;
    } | null;
  } | null;
  onHistoryFilterChange?: (query: string) => void;
  onHistoryViewChange?: (view: 'active' | 'deleted') => void;
  onHistoryModeChange?: (mode: 'all' | 'fingpt' | 'claw') => void;
  onRenameSession?: (sessionId: string) => void;
  onDeleteSession?: (sessionId: string) => void;
  onRestoreSession?: (sessionId: string) => void;
  onPurgeSession?: (sessionId: string) => void;
  onAccountAction?: (action: string) => void;
}

export interface OverlaysHostProps {
  renameDialog?: {
    open: boolean;
    sessionId?: string;
    title: string;
    error?: string;
    busy?: boolean;
  } | null;
  deleteDialog?: {
    open: boolean;
    sessionId: string;
    sessionTitle: string;
    error?: string;
    busy?: boolean;
  } | null;
  purgeDialog?: {
    open: boolean;
    sessionId: string;
    sessionTitle: string;
    error?: string;
    busy?: boolean;
  } | null;
  documentEditor?: {
    open: boolean;
    sessionId: string;
    creating?: 'docx' | 'xlsx' | 'pptx' | null;
    fileName?: string;
    format?: 'docx' | 'xlsx' | 'pptx' | string;
    revision?: string;
    busy?: boolean;
    error?: string;
    statusLine?: string;
    cleanupLine?: string;
    calculationLine?: string;
    downloadUrl?: string;
    downloadName?: string;
    targets?: Array<{ index: number; label: string; value: string; valueType: 'string' | 'number' | 'boolean' }>;
    draft?: Record<string, unknown> | null;
  } | null;
  projectEditor?: {
    open: boolean;
    id?: string | null;
    name: string;
    busy?: boolean;
    error?: string;
  } | null;
  globalInbox?: {
    open?: boolean;
    events?: Array<{
      id: string;
      kind: 'data_delay' | 'retry_failure' | 'approval' | 'research_todo' | 'notice';
      title: string;
      summary?: string;
      rootCauseKey?: string;
      status: 'pending' | 'retrying' | 'resolved' | 'succeeded' | 'dismissed';
      read?: boolean;
      timestamp: string;
      attemptNumber?: number;
      targetHref?: string;
      resourceId?: string;
      impactedItems?: string[];
      ownerLabel?: string;
      dependencyUnknown?: boolean;
    }>;
    canAccessRoute?: (href: string, resourceId?: string) => boolean;
    onClose?: () => void;
    onNavigate?: (href: string) => void;
  } | null;
  sessionMenu?: {
    open: boolean;
    sessionId: string;
    left: number;
    top: number;
    running?: boolean;
    pinned?: boolean;
    disabled?: boolean;
    hasNavigation?: boolean;
    move?: {
      left: number;
      top: number;
      width: number;
      currentProjectId: string;
      projects: Array<{ id: string; name: string; disabled?: boolean }>;
    } | null;
  } | null;
  scenarioPanel?: {
    open: boolean;
    loading?: boolean;
    busy?: boolean;
    previewing?: boolean;
    stale?: boolean;
    restoreBlocked?: boolean;
    error?: string;
    query: string;
    selectedId: string;
    items: Array<{
      id: string;
      name: string;
      description?: string;
      coverage: string[];
      steps: string[];
      examples: Array<{ question: string }>;
      expectedArtifacts: string[];
      subjectKinds?: string[];
      requiredInputs: string[];
      packId?: string;
      capabilities: Array<{ id: string; available: boolean; version?: string; executionStatus?: string; code?: string }>;
    }>;
    inputs: {
      subjectKind: 'stock' | 'industry' | 'topic' | string;
      subjectIdentity: string;
      asOf: string;
      windowStart?: string;
      question: string;
      questionPreset?: string;
      presetQuery?: string;
      cutoffAt?: string;
      materialIds: string[];
    };
    observationLocked?: boolean;
    materialMode?: 'datasets' | 'sources';
    datasets?: Array<{ datasetId: string; label: string; asOf?: string }>;
    workspaceMaterialLabel?: string;
    sourceSession?: string;
    materialSessions?: Array<{ id: string; title?: string }>;
    materialLoading?: boolean;
    sourceIds?: string[];
    sourceItems?: Array<{ key: string; label: string; selectable?: boolean; state?: string }>;
    sourceError?: string;
    previewSummary?: string;
    previewBlocked?: boolean;
    requestKey?: string;
    resultState?: string;
    resultRequirements?: string[];
    resultAsOf?: string;
    resultIdentity?: string;
  } | null;
  onRenameChange?: (title: string) => void;
  onRenameSubmit?: (title: string) => void;
  onRenameCancel?: () => void;
  onDeleteConfirm?: () => void;
  onDeleteCancel?: () => void;
  onPurgeConfirm?: () => void;
  onPurgeCancel?: () => void;
  onDocumentCreateSubmit?: (values: Record<string, string>) => void;
  onDocumentEditSubmit?: (values: Record<string, string>) => void;
  onDocumentDraftChange?: (patch: Record<string, unknown>) => void;
  onDocumentTargetChange?: (targetIndex: number) => void;
  onDocumentClose?: () => void;
  onProjectEditorChange?: (name: string) => void;
  onProjectEditorSubmit?: (name: string) => void;
  onProjectEditorClose?: () => void;
  onSessionMenuAction?: (action: string, payload?: Record<string, string>) => void;
  onSessionMenuHoverMove?: (open: boolean) => void;
  onSessionMenuClose?: () => void;
  onScenarioFieldChange?: (field: string, value: string | string[]) => void;
  onScenarioPreview?: () => void;
  onScenarioFreeze?: () => void;
  onScenarioLookup?: () => void;
  onScenarioOpen?: () => void;
  onScenarioIndependent?: () => void;
  onScenarioClose?: () => void;
}

export interface AccountGovernancePermissions {
  allow_mcp_harness: boolean;
  allow_custom_models: boolean;
  expires_at: number | null;
}

export interface ServerUserDataBridge {
  online: boolean;
  connected?: boolean;
  device_count?: number;
  platform?: string | null;
  sources_count: number;
  sources?: string[];
  reports_mounted?: boolean;
  reports_root_name?: string | null;
}

export interface ServerUserItem {
  id: string;
  username: string;
  email?: string | null;
  role: 'admin' | 'user' | string;
  enabled: boolean;
  primary?: boolean;
  active_sessions?: number;
  mcp_tokens_count?: number;
  last_active_at?: number | null;
  runtime_status?: 'running' | 'hibernated' | 'stopped' | string;
  data_bridge?: ServerUserDataBridge | null;
  storage_bytes?: number;
  quota_bytes?: number;
  quota_status?: 'normal' | 'warning' | 'exceeded' | string;
  allow_mcp_harness?: boolean;
  allow_custom_models?: boolean;
  expires_at?: number | null;
  user_group?: string | null;
  must_change_password?: boolean;
}

export interface TeamWatchlistSymbolItem {
  symbol: string;
  name?: string;
  note?: string;
}

export interface TeamWatchlistPoolItem {
  id: string;
  name: string;
  description?: string;
  target_groups?: string[];
  symbols: TeamWatchlistSymbolItem[];
  created_by?: string;
  created_at?: number;
  updated_at?: number;
}

export interface ServerUserPoolSummary {
  running_count: number;
  hibernated_count?: number;
  max_instances: number;
  primary_resident?: boolean;
  additional_max_instances?: number;
  bridge_online_count: number;
}

export interface ServerUsersResponse {
  items: ServerUserItem[];
  primary_user_id: string | null;
  pool?: ServerUserPoolSummary | null;
}

export interface ServerMCPTokenItem {
  id: string;
  label: string;
  token_prefix: string;
  created_at: number | string;
  expires_at?: number | string | null;
  last_used_at?: number | string | null;
  last_client_hint?: string | null;
  revoked: boolean;
}

export interface ServerBatchCreateCreatedItem {
  id: string;
  username: string;
  email?: string | null;
  role: string;
  temporary_password?: string;
}

export interface ServerBatchCreateErrorItem {
  line?: number;
  username?: string;
  error: string;
}

export interface ServerBatchCreateResponse {
  created: ServerBatchCreateCreatedItem[];
  errors: ServerBatchCreateErrorItem[];
}

export interface SecurityOverviewSummary {
  active_bans_count: number;
  locked_accounts_count: number;
  recent_failures_24h: number;
  rate_limits_24h: number;
  scanner_blocks_24h: number;
}

export interface SecurityActiveBanItem {
  ip: string;
  reason: string;
  remaining_seconds: number;
  expires_at?: number | null;
}

export interface SecurityLockedAccountItem {
  username: string;
  failures: number;
  remaining_seconds: number;
  expires_at?: number | null;
}

export interface SecurityUserCallRankingItem {
  username: string;
  harness_calls: number;
  datahub_calls: number;
  total: number;
}

export type SecurityAuditEventKind =
  | 'login_failed'
  | 'login_locked'
  | 'ip_banned'
  | 'ip_unbanned'
  | 'account_unlocked'
  | 'rate_limited'
  | 'bearer_failed'
  | 'scanner_blocked'
  | string;

export interface SecurityAuditEventItem {
  id: string;
  ts: number;
  kind: SecurityAuditEventKind;
  ip: string;
  username?: string | null;
  path?: string | null;
  reason: string;
  detail?: string | null;
}

export interface SecurityOverviewResponse {
  summary: SecurityOverviewSummary;
  active_bans: SecurityActiveBanItem[];
  locked_accounts: SecurityLockedAccountItem[];
  user_call_ranking_24h: SecurityUserCallRankingItem[];
  events: SecurityAuditEventItem[];
}

export type SharedTemplateKind = 'skill' | 'report_template';

export interface SharedTemplateItem {
  id: string;
  kind: SharedTemplateKind;
  title: string;
  summary?: string;
  category?: string;
  content: string;
  published_by?: string;
  updated_at?: number | null;
}

export type HarnessClientKind = 'claude' | 'codex' | 'cursor';

export interface MCPTokensListResponse {
  items: ServerMCPTokenItem[];
  allowed?: boolean;
  endpoint_url?: string;
  last_connected_at?: number | null;
  last_client_hint?: string | null;
}

export interface LocalReportEntry {
  name: string;
  rel_path: string;
  kind: 'dir' | 'file';
  ext?: string;
  size?: number;
  mtime?: number | null;
}

export interface LocalReportsListResponse {
  mounted: boolean;
  root_name?: string | null;
  subpath?: string;
  entries: LocalReportEntry[];
}

export interface LocalReportFileResponse {
  kind: 'markdown' | 'pdf';
  name: string;
  rel_path: string;
  ext?: string;
  size?: number;
  content?: string;
  mime?: string;
  content_base64?: string;
}

export interface TeamReportItem {
  id: string;
  title: string;
  summary?: string;
  symbols?: string[];
  kind: 'markdown' | 'pdf';
  ext?: string;
  filename?: string;
  size?: number;
  author_id?: string;
  author_username?: string;
  target_groups?: string[];
  published_at?: number | null;
}

export interface TeamReportDetailResponse extends TeamReportItem {
  content?: string;
}

