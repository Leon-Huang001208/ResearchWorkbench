import type { Tone } from '../../components';

export type AnyRow = Record<string, any>;

export interface StrategyJournalWorkspaceProps {
  loading?: boolean;
  busy?: boolean;
  alertsLoading?: boolean;
  pushingAlerts?: boolean;
  creatingDraft?: boolean;
  error?: string;
  overview?: any | null;
  journal?: any | null;
  alerts?: any | null;
  onRefresh?: () => void;
  onRefreshAlerts?: () => Promise<any> | void;
  onPushAlerts?: (payload: {
    channel_id?: string | null;
    min_severity: 'critical' | 'warning' | 'info';
    dry_run: boolean;
  }) => Promise<any> | void;
  onCreateReportDraft?: (options?: {
    title?: string;
    profile?: 'aggressive' | 'balanced';
  }) => Promise<any> | void;
  onCreateJournal?: (payload: any) => Promise<any> | void;
  onUpdateJournal?: (entryId: string, payload: any) => Promise<any> | void;
  onDeleteJournal?: (entryId: string) => Promise<any> | void;
  onVetoCheck?: (symbol: string) => Promise<any>;
  onOpenAsset?: (symbol: string) => void;
}

export interface LogicEntityOption {
  id: string;
  symbol: string;
  name: string;
  primary_theme_slug?: string | null;
}

export interface VetoCheckState {
  loading: boolean;
  checkedSymbol: string;
  is_vetoed: boolean;
  veto_reasons: string[];
  latest_close: number | null;
  latest_trade_date: string;
  name: string;
  sw1_industry: string;
  error: string;
}

export const EMPTY_VETO_CHECK: VetoCheckState = {
  loading: false,
  checkedSymbol: '',
  is_vetoed: false,
  veto_reasons: [],
  latest_close: null,
  latest_trade_date: '',
  name: '',
  sw1_industry: '',
  error: '',
};

export interface PortfolioIndustryExposure {
  name: string;
  weight_pct: number;
  count: number;
}

export interface PortfolioThemeExposure {
  theme_slug: string;
  theme_name: string;
  weight_pct: number;
  stop_risk_pct: number;
  count: number;
  alert?: boolean;
}

export interface PortfolioSummary {
  openTotalPos: number;
  targetEquity: number | null;
  budgetGap: number | null;
  totalStopRisk: number;
  nearStopCount: number;
  logicAlertCount: number;
  vetoOpenCount: number;
  maxSinglePos: number;
  topIndustries: PortfolioIndustryExposure[];
  topThemes: PortfolioThemeExposure[];
  behaviorAudit: AnyRow;
  frameworkAttribution: AnyRow[];
}

export interface PreTradeGateRule {
  key: string;
  title: string;
  tone: Tone;
  status: string;
  detail: string;
}

export interface PreTradeGatesResult {
  rules: PreTradeGateRule[];
  hasRedAlert: boolean;
}

export interface AlertPreviewState {
  title?: string;
  markdown?: string;
  alert_count?: number;
}

export interface AlertCounts {
  critical: number;
  warning: number;
  info: number;
  total: number;
}
