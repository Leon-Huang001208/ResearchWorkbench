export interface NewsCenterReport {
  src: string;
  ts: number;
  title: string;
  url: string;
}

export interface NewsCenterMatchedAsset {
  symbol: string;
  name: string;
}

export interface NewsCenterLogicTheme {
  slug: string;
  name: string;
}

export interface NewsCenterAssetStat {
  symbol: string;
  name: string;
  hits: number;
}

export interface NewsCenterEvent {
  id: string;
  ts: number;
  first: number;
  title: string;
  titleEn?: string;
  text: string;
  url: string;
  src: string;
  datahubSource?: string;
  cats: string[];
  cat: string;
  score: number;
  important: boolean;
  flag: number;
  notes: string[];
  sources: string[];
  n: number;
  heat: number;
  rising: boolean;
  isNew: boolean;
  reports: NewsCenterReport[];
  matched_holdings?: NewsCenterMatchedAsset[];
  matched_watchlist?: NewsCenterMatchedAsset[];
  matched_assets?: string[];
  matched_asset_names?: Record<string, string>;
  matched_logic_themes?: NewsCenterLogicTheme[];
}

export interface NewsCenterDigestItem {
  id: string;
  title: string;
  ts: number;
  sources: string[];
  url: string;
}

export interface NewsCenterSourceStatus {
  id: string;
  name: string;
  tier: number;
  ok: boolean | null;
  count: number;
  error: string;
  every: number;
  datahubSource?: string;
  datahubDataset?: string;
}

export interface NewsCenterFeed {
  asOf: string;
  total: number;
  raw: number;
  today: number;
  todayImportant: number;
  cats: Array<{ cat: string; n: number }>;
  events: NewsCenterEvent[];
  hot: NewsCenterEvent[];
  trend: Array<{ cat: string; n: number; prev: number }>;
  words: Array<{ w: string; v: number }>;
  digest: Record<string, NewsCenterDigestItem[]>;
  sources: NewsCenterSourceStatus[];
  holdings_stats?: NewsCenterAssetStat[];
  watchlist_stats?: NewsCenterAssetStat[];
}

export interface LogicHandoffInput {
  title: string;
  text: string;
  source_label?: string;
  evidence_tier?: 'L0' | 'L1' | 'L2';
  doc_date?: string;
  target_symbol?: string;
  target_theme_slug?: string;
}

export interface TranslationResult {
  translated_title: string;
  translated_text: string;
  status: 'ok' | 'unconfigured' | 'rate_limited' | 'unavailable';
}

export interface FlashFeedSummary {
  total: number;
  importantCount: number;
  portfolioCount: number;
  bucketCounts: Record<string, number>;
  holdings: NewsCenterAssetStat[];
  watchlist: NewsCenterAssetStat[];
  asOf: string;
}

export interface AlphaDeskNewsCenterProps {
  onSendLogic: (payload: LogicHandoffInput) => void;
  initialQuery?: string;
  query?: string;
  onQueryChange?: (next: string) => void;
  selectedGroup?: string;
  onSelectedGroupChange?: (next: string) => void;
  refreshSignal?: number;
  onRefreshingChange?: (refreshing: boolean) => void;
  onFeedSummary?: (summary: FlashFeedSummary) => void;
}
