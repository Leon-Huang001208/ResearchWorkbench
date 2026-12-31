import type { WorkspaceMetric, WorkspaceNotice, WorkspaceOption } from './common';
import type { MarketTableColumn, MarketTableRow } from './market';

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
