import { applyStartupDefaultHome } from './device-prefs';
import type { ReactNode } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import './styles/shell.css';
import './styles/wave5-collab-ux.css';
import './styles/workspace-polish.css';
import './styles/pit-cockpit.css';
import './styles/strategy-workspace.css';
import './styles/logic-os.css';
import './styles/fingpt-terminal.css';
import './styles/p2-ia-nav-prefs.css';

export { createWorkbench } from './workbench';
export type { WorkbenchProps } from './workbench';
export { PrimaryRail } from './PrimaryRail';
export type { PrimaryRailProps, RailAccountSummary, RailLinkItem } from './PrimaryRail';
export { Topbar } from './Topbar';
export type {
  SearchCapabilityAttr,
  SearchCapabilityResult,
  SearchResultsModel,
  SearchSessionResult,
  TopbarProps,
} from './Topbar';
export { SecondarySidebar } from './SecondarySidebar';
export type {
  ConversationPinnedItem,
  ConversationSidebarProps,
  HiddenSidebarProps,
  ModuleSidebarLink,
  ModuleSidebarProps,
  ProjectMenuModel,
  ProjectRowModel,
  SecondarySidebarProps,
  SessionRowModel,
} from './SecondarySidebar';
export { CONTEXT_TABS, ContextPanel } from './ContextPanel';
export type { ContextPanelProps, ContextTabId } from './ContextPanel';
export { SettingsWorkbench } from './SettingsWorkbench';
export {
  DataHubCenterWorkspace,
  type DataHubCenterWorkspaceProps,
} from './datahub-center/DataHubCenterWorkspace';
export {
  DataHubTriageBanner,
  type DataHubTriageBannerProps,
} from './datahub-center/DataHubTriageBanner';
export {
  OnboardingWorkspacePanel,
  type OnboardingDefaultApproval,
  type OnboardingDecisionItem,
  type OnboardingDocProvenance,
  type OnboardingDriftAlertItem,
  type OnboardingEquivalenceData,
  type OnboardingLayerGate,
  type OnboardingMappingItem,
  type OnboardingState,
  type OnboardingTaskItem,
  type OnboardingVerificationData,
  type OnboardingWorkspacePanelProps,
} from './datahub-center/OnboardingWorkspacePanel';
export {
  MultiSourceComparePanel,
  type MultiSourceComparePanelProps,
} from './datahub-center/MultiSourceComparePanel';
export {
  DATAHUB_MODULES,
  RESEARCH_OBJECT_CATEGORIES,
  aggregateSyncJobs,
  buildDefaultRoutingPolicies,
  buildImpactSummary,
  buildResearchObjectView,
  buildSourceCatalogView,
  buildSourceComparisonSnapshots,
  buildTriageNotifications,
  classifyQualityIssues,
  computeRoutingDiff,
  countActionableQualityIssues,
  formatShanghaiTimestamp,
  isActionableQualityIssue,
  sanitizeSecretDisplay,
} from './datahub-center/model';
export type {
  AssetCoverageSummaryItem,
  AuditLogEntry,
  CatalogResponseData,
  CorrectionRegistryEvent,
  DataHubCenterInitialData,
  DataHubModuleId,
  DataHubNotificationItem,
  LocalStoreGapItem,
  LocalStoreStatusData,
  NotificationSeverity,
  QualityIssueItem,
  QualityIssueKind,
  ResearchObjectCategoryId,
  RoutingDiffEntry,
  RoutingPolicyRule,
  ToolsDirectoryResponseData,
  WarehouseStatusData,
} from './datahub-center/types';
export { ExternalHarnessesSettings } from './ExternalHarnessesSettings';
export type {
  ExternalHarnessPreference,
  ExternalHarnessProbe,
  ExternalHarnessSpec,
  ExternalHarnessesResponse,
} from './ExternalHarnessesSettings';
export { PluginsSettingsTab } from './PluginsSettingsTab';
export type { PluginsSettingsTabProps, PluginWorkspaceUser } from './PluginsSettingsTab';
export type {
  AppearanceChoice,
  ChartChipSettings,
  ChartPreferencesData,
  DeliveryChannelItem,
  DeliveryChannelSavePayload,
  DiscoveryTrackingDiagnostic,
  RuntimeDiagnosticData,
  SettingsSectionId,
  SettingsSectionMeta,
  SettingsWorkbenchProps,
  TabbitInstanceInfo,
  TabbitStatusData,
} from './SettingsWorkbench';
export { ShellIcon, hasShellIcon, ProviderIcon, resolveProviderBrand } from './icons';
export { FinGPTWorkspace } from './FinGPTWorkspace';
export {
  FinGPTResearchPanel,
  classifyActivityFailures,
  formatSnapshotCell,
  pickSnapshotColumns,
  type FinGPTResearchPanelProps,
} from './FinGPTResearchPanel';
export { FinGPTMaterialModal, type FinGPTMaterialModalProps } from './FinGPTMaterialModal';
export {
  FinGPTHistorySidebar,
  isLightweightQuickSession,
  type FinGPTHistorySidebarProps,
} from './FinGPTHistorySidebar';
export { FinGPTExportModal, type FinGPTExportModalProps } from './FinGPTExportModal';
export {
  FinGPTCrossReviewModal,
  CROSS_REVIEW_PERSPECTIVE_OPTIONS,
  pickSuggestedReviewer,
  type FinGPTCrossReviewModalProps,
  type FinGPTCrossReviewSubmitPayload,
} from './FinGPTCrossReviewModal';
export { linkifyTickersInMarkdown, parseInboundFinGPTParams } from './fingpt-ticker-links';
export { parsePlanOutline, extractPlanMarkdownLead } from './FinGPTPlanOutlineCard';
export { MarketWorkspace } from './MarketWorkspace';
export { PitCockpitWorkspace, type PitCockpitWorkspaceProps } from './PitCockpitWorkspace';
export { StrategyMacroWorkspace, type StrategyMacroWorkspaceProps } from './StrategyMacroWorkspace';
export { StrategyFrameworksWorkspace, type StrategyFrameworksWorkspaceProps } from './StrategyFrameworksWorkspace';
export { StrategyJournalWorkspace, type StrategyJournalWorkspaceProps } from './StrategyJournalWorkspace';
export {
  StrategyEtfSimWorkspace,
  type StrategyEtfSimWorkspaceProps,
  type StrategyEtfSimDraft,
  type StrategyEtfSimHoldingDraft,
  type StrategyEtfSimRunPayload,
} from './StrategyEtfSimWorkspace';
export { AssetWorkspace } from './AssetWorkspace';
export { AssetChartTerminal } from './AssetChartTerminal';
export type { AssetChartTerminalProps } from './AssetChartTerminal';
export { AssetChipPanel } from './AssetChipPanel';
export type { AssetChipPanelProps } from './AssetChipPanel';
export { ChipSettingsModal, IndicatorManagerModal, IndicatorParameterModal } from './AssetChartModals';
export { AssetF9View, type AssetF9ViewProps } from './AssetF9View';
export {
  AssetWindRail,
  AssetWindRailHeadTools,
  AssetWindRailLiveStamp,
  type AssetWindRailHeadToolsProps,
  type AssetWindRailLiveStampProps,
  type AssetWindRailProps,
} from './AssetWindRail';
export {
  AssetSearchBox,
  normalizeAssetSearch,
  marketTagForSymbol,
  type AssetSearchBoxProps,
} from './AssetSearchBox';
export { EventLabSection } from './EventLabSection';
export { IntelWorkspace } from './IntelWorkspace';
export { LogicWorkspace, type LogicWorkspaceProps } from './LogicWorkspace';
export {
  SimulationWorkspace,
  type SimulationWorkspaceComponentProps,
} from './SimulationWorkspace';
export { SkillsWorkspace, type SkillsWorkspaceComponentProps } from './SkillsWorkspace';
export { DeliveryCenter } from './DeliveryCenter';
export { ReportsWorkspace } from './ReportsWorkspace';
export {
  humanizeReportError,
  mergeReportErrors,
  type NormalizedReportError,
} from './reports/report-workspace-helpers';
export { mountOfficeAddin, type OfficeAddinHandle } from './office-addin/main';
export { OfficeAddinApp } from './office-addin/OfficeAddinApp';
export { OperationsWorkspace } from './OperationsWorkspace';
export { ProgressWorkspace } from './ProgressWorkspace';
export { AccountHistoryWorkspace } from './AccountHistoryWorkspace';
export { AvatarPrefsPopover, type AvatarPrefsPopoverProps } from './AvatarPrefsPopover';
export {
  TodayWorkspace,
  type TodayActionItem,
  type TodayApprovalItem,
  type TodayDataImpactItem,
  type TodayWorkspaceProps,
} from './TodayWorkspace';
export {
  ArchitectureFlowWorkspace,
  type ArchitectureFlowWorkspaceProps,
} from './ArchitectureFlowWorkspace';
export {
  buildArchitectureReviewPrompt,
  computeArchitectureDiff,
  createBaselineSnapshot,
  type ArchitectureTopologyPayload,
} from './architecture-topology-model';
export {
  GlobalInboxDrawer,
  aggregateInboxItems,
  resolveInboxDeepLink,
  GLOBAL_INBOX_TOGGLE_EVENT,
  GLOBAL_INBOX_COUNT_EVENT,
  type AggregatedInboxItem,
  type AggregatedInboxState,
  type GlobalInboxDrawerProps,
  type InboxAttemptRecord,
  type InboxEventKind,
  type InboxEventStatus,
  type RawInboxEvent,
} from './GlobalInboxDrawer';
export {
  buildLiveWorkspaceFeed,
  fetchLiveWorkspaceFeed,
  clearLiveWorkspaceFeedCache,
  type LiveWorkspaceFeedSnapshot,
} from './live-inbox-feed';
export {
  SharedConfigDiffModal,
  computeConfigDiffs,
  planConfigApplyPolicy,
  CONFIG_LIFECYCLE_META,
  type ConfigApplyPolicyPlan,
  type ConfigDiffEntry,
  type ConfigLifecycleState,
  type SharedConfigDiffModalProps,
} from './SharedConfigDiffModal';
export {
  ACCOUNT_PREFS_PREFIX,
  DEVICE_LAYOUT_PREFIX,
  DEVICE_ID_KEY,
  LEGACY_RECENT_VISITS_KEY,
  PREFS_CHANGE_EVENT,
  DEFAULT_HOME_CHOICES,
  PINNABLE_SHORTCUT_PRESETS,
  defaultAccountPreferences,
  defaultDeviceLayoutState,
  extractResourceIdFromHref,
  isValidAppRouteHash,
  mergeAccountPrefsWithConflict,
  normalizeRouteHashValue,
  purgeRevokedReferences,
  readAccountPreferences,
  readDeviceLayoutState,
  resolveCurrentAccountId,
  resolveCurrentDeviceId,
  resolveStartupRoute,
  saveAccountPreferences,
  saveDeviceLayoutState,
  togglePinnedFavorite,
  type AccountPreferences,
  type AccountPrefsMergeResult,
  type DeviceLayoutState,
  type DraftLocationMarker,
  type NamedViewItem,
  type PersonalDisplayPrefs,
  type PinnedFavoriteItem,
  type PurgeRevokedResult,
  type RecentReferenceItem,
  type SearchHintItem,
  type StartupMode,
  type StartupPreference,
  type StartupResolutionInput,
  type StartupResolutionResult,
  type StorageLike,
} from './device-prefs';
export {
  SAFE_RETURN_STORAGE_KEY,
  SAFE_RETURN_CHANGE_EVENT,
  buildReturnHref,
  clearSafeReturnAnchor,
  evaluateSafeReturn,
  jumpToManagementWithReturnAnchor,
  readSafeReturnAnchor,
  saveSafeReturnAnchor,
  type CurrentDocumentSnapshot,
  type SafeReturnAnchor,
  type SafeReturnDecision,
} from './safe-return';
export { OverlaysHost } from './OverlaysHost';
export {
  DataTable,
  SafeMarkdown,
  sanitizeHref,
  type DataTableColumn,
  type DataTableProps,
  type SafeMarkdownProps,
} from './workspace-utils';
export type {
  AccountHistoryWorkspaceProps,
  AssetChartActions,
  AssetChartAnnotationItem,
  AssetChartBenchmarkEntry,
  AssetChartChipAgeMeta,
  AssetChartChipModel,
  AssetChartChipSettingsModel,
  AssetChartChipStatsModel,
  AssetChartControllerBridge,
  AssetChartIndicatorCatalogItem,
  AssetChartIndicatorRuleTuple,
  AssetChartOverlayItem,
  AssetChartPanelHeaderModel,
  AssetChartPanelHeaderValue,
  AssetChartPeriodOption,
  AssetChartPresetItem,
  AssetChartReactHost,
  AssetChartReadoutItem,
  AssetChartReadoutModel,
  AssetChartUnavailableIndicatorItem,
  AssetChartViewModel,
  AssetF9BridgeProps,
  AssetF9Mode,
  AssetF9TabId,
  AssetSearchItem,
  AssetSearchModel,
  AssetSearchResponse,
  AssetSearchStatus,
  AssetSectionKind,
  AssetTopicBlock,
  AssetTopicKind,
  AssetTopicTab,
  AssetWatchlistItem,
  AssetWindRailCapitalRow,
  AssetWindRailConsensus,
  AssetWindRailConsensusYear,
  AssetWindRailFinancialMatrix,
  AssetWindRailFinancialRow,
  AssetWindRailIntelRow,
  AssetWindRailKvCell,
  AssetWindRailLayoutPref,
  AssetWindRailMiniBar,
  AssetWindRailModel,
  AssetWindRailOrderBook,
  AssetWindRailOrderBookUnit,
  AssetWindRailOrderLevel,
  AssetWindRailProfileRow,
  AssetWindRailTabId,
  AssetWindRailViewModel,
  AssetWorkspaceProps,
  AutomationPlanCard,
  AutomationRunSummary,
  CapabilityEditorDraftModel,
  CapabilityWorkspaceEntry,
  DataCatalogCapabilityCard,
  DataCatalogSourceCard,
  DiscoveryMaterialItem,
  DiscoveryResearchDraftModel,
  DiscoveryThemeItem,
  DiscoveryTrackDraftModel,
  DossierDetailModel,
  DossierRecordItem,
  DossierSummaryItem,
  EtfPaperResultModel,
  EventLabDetailModel,
  EventLabFilterState,
  EventLabRecord,
  EventLabReferenceItem,
  EventLabSectionProps,
  EventLabSourceChoice,
  EventLabSourceItem,
  EventLabStudyDraft,
  EventLabViewKind,
  EventLabWindowStat,
  FinGPTApprovalItem,
  FinGPTArtifactItem,
  FinGPTAttachmentItem,
  FinGPTChartSpec,
  FinGPTCitationItem,
  FinGPTMenuItem,
  FinGPTMessageItem,
  FinGPTPackItem,
  FinGPTQuestionnaire,
  FinGPTQuestionnaireField,
  FinGPTQuestionnaireStep,
  FinGPTRecipeCard,
  FinGPTSessionSummary,
  FinGPTSkillShortcut,
  FinGPTSpecialistConfig,
  FinGPTToolStep,
  FinGPTWorkspaceProps,
  FrameworkBotModel,
  FrameworkCatalogCard,
  HistorySessionItem,
  HotEventCardModel,
  HotEventDetailModel,
  IntelArticleItem,
  IntelDetailDrawerModel,
  IntelEventItem,
  IntelFeedTab,
  IntelStoryFocusItem,
  IntelTradingFocusItem,
  IntelWorkspaceProps,
  IntelWorkspaceView,
  MCPInstallationSummary,
  MCPMarketplaceServerCard,
  MCPServerDialogModel,
  MarketHubProps,
  MarketHubView,
  MarketTableColumn,
  MarketTableRow,
  MarketViewKind,
  MarketWorkspaceProps,
  OperationsMetricsData,
  OperationsWorkspaceProps,
  OverlaysHostProps,
  PitCockpitCreateJournalPayload,
  PitCockpitDecayFramework,
  PitCockpitFactorItem,
  PitCockpitFactorsData,
  PitCockpitIndustriesData,
  PitCockpitIndustryItem,
  PitCockpitJournalData,
  PitCockpitJournalEntry,
  PitCockpitJournalStats,
  PitCockpitOverviewData,
  PitCockpitProfileKind,
  PitCockpitUpdateJournalPayload,
  ProgressEntryItem,
  ProgressWorkspaceProps,
  ReportProjectDetailModel,
  ReportProjectSummary,
  ReportRunDetailModel,
  ReportsWorkspaceProps,
  ResearchBotDraftModel,
  ResearchBotItemModel,
  SimulationModeKind,
  SimulationWorkspaceProps,
  SkillsKindFilter,
  SkillsViewFilter,
  SkillsWorkspaceProps,
  StrategyValidationEventRow,
  StrategyValidationRuleSummary,
  StrategyValidationRunSummary,
  WorkspaceBadge,
  WorkspaceLink,
  WorkspaceMetric,
  WorkspaceNotice,
  WorkspaceNoticeTone,
  WorkspaceOption,
} from './workspace-types';

export {
  Badge, Button, CopyableCode, Field, GlassCard, GlassModal, GlassSurface, RefreshButton,
  SecretInput, SegmentedControl, Select, StateView, StatusBanner, Tabs, ToggleSwitch,
  notifyToast,
} from './components';
export type {
  ButtonVariant, ControlSize, SurfaceElevation, Tone,
} from './components';
export {
  CommandPaletteModal,
  filterCommandPaletteItems,
  groupCommandPaletteItems,
  isCommandPaletteShortcut,
  searchShellAssetsForPalette,
  type CommandPaletteCategory,
  type CommandPaletteItem,
  type CommandPaletteModalProps,
} from './components/CommandPaletteModal';
export {
  DEFAULT_ONBOARDING_STARTERS,
  DEFAULT_ONBOARDING_STORAGE_KEY,
  OnboardingGuideCard,
  readOnboardingDismissed,
  resetOnboardingDismissed,
  type LocalLakeReadiness,
  type OnboardingGuideCardProps,
  type OnboardingStarterAction,
} from './components/OnboardingGuideCard';
export {
  DEFAULT_UNDO_TOAST_DURATION_MS,
  UNDO_TOAST_EVENT,
  UndoToastHost,
  clearUndoToasts,
  dismissUndoToast,
  installGlobalUndoToastBridge,
  showUndoToast,
  subscribeUndoToastBus,
  type GlobalUndoToastApi,
  type UndoToastInput,
  type UndoToastItem,
  type UndoToastHostProps,
} from './components/UndoToastHost';
export {
  COLLAB_DRAWER_EVENT,
  CollaborationCenterDrawer,
  McpConfigCopyCard,
  OffboardUserModal,
  OfflineReadOnlyBanner,
  RoleBadge,
  SoftDeleteRecycleBin,
  VersionConflictBanner,
  assertZeroRawSecretsInConfig,
  buildReadonlyMcpConfig,
  normalizeWorkspaceRole,
  type CanonicalWorkspaceRole,
  type CollaborationCenterDrawerProps,
  type CollaborationDrawerTab,
  type McpClientTarget,
  type McpConfigCopyCardProps,
  type McpConfigOptions,
  type OffboardAccountOption,
  type OffboardUserModalProps,
  type OffboardUserPayload,
  type OfflineReadOnlyBannerProps,
  type RoleBadgeProps,
  type SoftDeleteRecycleBinProps,
  type SoftDeletedItem,
  type VersionConflictBannerProps,
} from './components/CollaborationPanels';
export {
  WorkspaceErrorBoundary,
  recordWorkspaceRequestId,
  resolveWorkspaceRequestId,
  sanitizeWorkspaceErrorMessage,
  type WorkspaceErrorBoundaryProps,
} from './components/WorkspaceErrorBoundary';
export {
  createRoutePrefetcher,
  normalizePrefetchHref,
  shouldSkipPrefetch,
  type IdleCallbackDeadlineLike,
  type IdleSchedulerLike,
  type NavigatorPrefetchLike,
  type PrefetchableRouteEntry,
  type RoutePrefetchStats,
  type RoutePrefetcher,
  type RoutePrefetcherOptions,
} from './utils/routePrefetch';

export const SHELL_VERSION = '0.1.0';
export const SHELL_HEALTH_MARKER = 'rwb-shell-ready';

export interface ResearchShellProps {
  marker?: string;
  children?: ReactNode;
}

export interface ResearchShellHandle {
  version: string;
  marker: string;
  render: (props?: ResearchShellProps) => void;
  dispose: () => void;
}

export function getShellHealth() {
  return {
    ready: true,
    version: SHELL_VERSION,
    marker: SHELL_HEALTH_MARKER,
  } as const;
}

function ShellBootstrap({ marker = SHELL_HEALTH_MARKER, children }: ResearchShellProps) {
  return (
    <div className="rwb-shell-root" data-shell-version={SHELL_VERSION} data-shell-marker={marker}>
      {children ?? null}
    </div>
  );
}

export function mountResearchShell(
  element: HTMLElement,
  initialProps: ResearchShellProps = {},
): ResearchShellHandle {
  const { __RWB_USER_ID__: userId, __RWB_ACCOUNT__: account } = globalThis as {
    __RWB_USER_ID__?: string;
    __RWB_ACCOUNT__?: { role?: string; primary?: boolean };
  };
  applyStartupDefaultHome(account ? account.role === 'admin' && account.primary === true : !userId);
  const root: Root = createRoot(element);
  let currentProps = initialProps;
  const paint = (nextProps: ResearchShellProps = currentProps) => {
    currentProps = nextProps;
    root.render(<ShellBootstrap {...currentProps} />);
  };
  paint(initialProps);
  return {
    version: SHELL_VERSION,
    marker: SHELL_HEALTH_MARKER,
    render: paint,
    dispose: () => root.unmount(),
  };
}
