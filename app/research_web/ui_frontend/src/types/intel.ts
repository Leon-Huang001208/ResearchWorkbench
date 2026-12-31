import type { WorkspaceNotice, WorkspaceOption } from './common';
import type { EventLabSectionPropsContract as EventLabSectionProps } from './event-lab';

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

export interface IntelWorkspacePropsContract {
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
