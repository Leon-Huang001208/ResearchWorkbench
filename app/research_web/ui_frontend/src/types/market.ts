import type { WorkspaceNotice } from './common';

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
