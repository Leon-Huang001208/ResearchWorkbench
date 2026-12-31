import type { WorkspaceMetric, WorkspaceNotice } from './common';
import type { EventLabSectionPropsContract as EventLabSectionProps } from './event-lab';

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

export interface SimulationWorkspacePropsContract {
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
