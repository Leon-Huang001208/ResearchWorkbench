import type { Tone } from './components';

export type LogicSubView = 'pulse' | 'themes' | 'entities';

export type ThemeDomain = 'industry' | 'macro' | 'commodity' | 'liquidity' | 'strategy';
export type ThemeOrigin = 'builtin_embed' | 'seed_template' | 'custom';
export type BetaStage =
  | 'startup'
  | 'resonance'
  | 'exhausted'
  | 'overseas_suppressed'
  | 'ebbing'
  | 'watch';

export type PricingPowerStage =
  | 'institution_build'
  | 'inst_hotmoney_resonance'
  | 'hotmoney_only'
  | 'national_team_floor'
  | 'unknown';

export type LifecycleStage =
  | 'watchlist_dormant'
  | 'watchlist_triggered'
  | 'tracking'
  | 'core_holding'
  | 'beta_trade_only'
  | 'blocked_refuted';

export type VerdictTier =
  | 'core_alpha'
  | 'beta_flawed'
  | 'event_only'
  | 'high_risk_blocked'
  | 'unrated';

export type ClaimKind =
  | 'thesis'
  | 'milestone'
  | 'valuation'
  | 'risk'
  | 'catalyst'
  | 'hard_clause'
  | 'event_window';

export type EvidenceTier = 'L0' | 'L1' | 'L2';
export type ClaimStance = 'bullish' | 'neutral' | 'bearish';
export type ClaimStatus = 'open' | 'overdue' | 'supported' | 'refuted' | 'dismissed';

export type ResonanceStance = 'bullish' | 'neutral' | 'bearish' | 'unknown';
export type ResonanceDimensionId =
  | 'fundamental'
  | 'prosperity'
  | 'capital'
  | 'policy'
  | 'sentiment'
  | 'technical'
  | 'macro_risk';

export type ForensicCheckStatus = 'ok' | 'warn' | 'danger' | 'unknown';

export type HarnessPresetId = 'value-defense' | 'cycle-odds' | 'growth-trading';

export interface LabelToneMeta {
  label: string;
  shortLabel?: string;
  tone: Tone;
}

export const THEME_DOMAIN_META: Record<ThemeDomain, LabelToneMeta> = {
  industry: { label: '产业周期', shortLabel: '产业', tone: 'neutral' },
  macro: { label: '宏观经济', shortLabel: '宏观', tone: 'neutral' },
  commodity: { label: '大宗商品', shortLabel: '大宗', tone: 'neutral' },
  liquidity: { label: '流动性', shortLabel: '流动性', tone: 'neutral' },
  strategy: { label: '策略方法', shortLabel: '策略', tone: 'neutral' },
};

export const BETA_STAGE_META: Record<BetaStage, LabelToneMeta> = {
  startup: { label: '启动期', tone: 'info' },
  resonance: { label: '主升共振', tone: 'success' },
  exhausted: { label: '高位透支', tone: 'warning' },
  overseas_suppressed: { label: '海外压制', tone: 'warning' },
  ebbing: { label: '退潮出清', tone: 'danger' },
  watch: { label: '观察跟踪', tone: 'neutral' },
};

export const PRICING_POWER_META: Record<PricingPowerStage, string> = {
  institution_build: '机构潜伏建仓',
  inst_hotmoney_resonance: '机构与游资共振',
  hotmoney_only: '纯游资接力博弈',
  national_team_floor: '大资金托底防守',
  unknown: '定价权待判别',
};

export const LIFECYCLE_STAGE_META: Record<LifecycleStage, LabelToneMeta> = {
  watchlist_dormant: { label: '跨界观察池·休眠', shortLabel: '观察休眠', tone: 'neutral' },
  watchlist_triggered: { label: '跨界观察池·唤醒', shortLabel: '观察唤醒', tone: 'warning' },
  tracking: { label: '在研跟踪', shortLabel: '在研跟踪', tone: 'info' },
  core_holding: { label: '真核心底仓', shortLabel: '真核心', tone: 'success' },
  beta_trade_only: { label: '瑕疵沾Beta', shortLabel: '瑕疵Beta', tone: 'warning' },
  blocked_refuted: { label: '高危拦截', shortLabel: '高危拦截', tone: 'danger' },
};

export const VERDICT_TIER_META: Record<VerdictTier, LabelToneMeta> = {
  core_alpha: { label: '真核心 Alpha', tone: 'success' },
  beta_flawed: { label: '瑕疵沾 Beta·禁长拿', tone: 'warning' },
  event_only: { label: '短线事件·禁当底仓', tone: 'warning' },
  high_risk_blocked: { label: '高危合规/排雷拦截', tone: 'danger' },
  unrated: { label: '待定性', tone: 'neutral' },
};

export const CLAIM_KIND_META: Record<ClaimKind, LabelToneMeta> = {
  thesis: { label: '核心假设', tone: 'neutral' },
  milestone: { label: '证伪里程碑', tone: 'info' },
  valuation: { label: '估值锚定', tone: 'neutral' },
  risk: { label: '风险反证', tone: 'warning' },
  catalyst: { label: '催化事件', tone: 'info' },
  hard_clause: { label: '硬条款红线', tone: 'danger' },
  event_window: { label: '硬事件窗', tone: 'warning' },
};

export const EVIDENCE_TIER_META: Record<EvidenceTier, LabelToneMeta> = {
  L0: { label: 'L0 硬证', tone: 'success' },
  L1: { label: 'L1 一手', tone: 'info' },
  L2: { label: 'L2 待证伪', tone: 'warning' },
};

export const STANCE_META: Record<ClaimStance, LabelToneMeta> = {
  bullish: { label: '看多', tone: 'success' },
  neutral: { label: '中性', tone: 'neutral' },
  bearish: { label: '看空/质疑', tone: 'danger' },
};

export const CLAIM_STATUS_META: Record<ClaimStatus, LabelToneMeta> = {
  open: { label: '跟踪中', tone: 'neutral' },
  overdue: { label: '已到期', tone: 'danger' },
  supported: { label: '已兑现', tone: 'success' },
  refuted: { label: '已证伪', tone: 'danger' },
  dismissed: { label: '已忽略', tone: 'neutral' },
};

export const RESONANCE_STANCE_META: Record<ResonanceStance, LabelToneMeta> = {
  bullish: { label: '正向', shortLabel: '正向', tone: 'success' },
  neutral: { label: '中性', shortLabel: '中性', tone: 'neutral' },
  bearish: { label: '负向/警惕', shortLabel: '警惕', tone: 'danger' },
  unknown: { label: '待核验', shortLabel: '待验', tone: 'warning' },
};

export const RESONANCE_DIMENSIONS: ReadonlyArray<{
  id: ResonanceDimensionId;
  index: string;
  title: string;
  tag: string;
  placeholder: string;
}> = [
  { id: 'fundamental', index: '01', title: '基本面与经营', tag: '公司阿尔法', placeholder: '营收/利润增速、毛利率、订单拐点与估值分位…' },
  { id: 'prosperity', index: '02', title: '行业景气度', tag: '中观贝塔', placeholder: '高频量价、库存周期、CapEx 斜率与同业验证…' },
  { id: 'capital', index: '03', title: '资金与筹码', tag: '资金博弈', placeholder: '主力净流向、机构/北向持仓、两融与套牢盘…' },
  { id: 'policy', index: '04', title: '政策与事件', tag: '事件窗口', placeholder: '产业政策、监管定调、财报/回购/解禁窗口…' },
  { id: 'sentiment', index: '05', title: '情绪与题材', tag: '主线情绪', placeholder: '主线共振度、接力阶段、拥挤度与预期差…' },
  { id: 'technical', index: '06', title: '量价与技术', tag: '量价择时', placeholder: '均线趋势、平台突破/缠论结构与相对动量…' },
  { id: 'macro_risk', index: '07', title: '系统性风险', tag: '风险底线', placeholder: '大盘 ERP/市场宽度、宏观流动性与板块联动回撤…' },
];

export const FORENSIC_LAYER2_ITEMS: ReadonlyArray<{
  key: string;
  label: string;
  hint: string;
}> = [
  { key: 'no_injection_36m', label: '1. 36个月不注入硬条款', hint: '核查公告中是否存在明确不注入、不谋求控制权等硬限制条款' },
  { key: 'old_share_cashout', label: '2. 老股套现 / 关联方受让', hint: '排查实控人异常转让老股、大额套现或资本运作痕迹' },
  { key: 'related_party_procurement', label: '3. 关联采购 / 利益输送', hint: '排查关联交易定价偏离、关联方低价受让股权' },
  { key: 'non_consolidation', label: '4. 不并表 / 体外循环', hint: '核查跨界并购、分期增资未并表及体外资产承诺风险' },
  { key: 'cash_dividend_drain', label: '5. 清仓式分红 / 抽血', hint: '核查盈利下滑背景下的超额分红及高管密集减持' },
  { key: 'pledge_microfinance', label: '6. 高息质押 / 小贷质押', hint: '核查大股东质押比例、非银小贷质押与违规对外担保' },
  { key: 'profit_loss_quality', label: '7. 主业盈利质量 / 亏损风险', hint: '对照 L0 审计财报排查亏损、扣非骤降、现金流背离与营收注水' },
  { key: 'controlling_shareholder', label: '8. 实控人信用与筹码结构', hint: '排查实控人履历、监管问询、立案调查与股东户数异常发散' },
];

export interface GlobalAnchorItem {
  symbol: string;
  name: string;
  market?: string;
  role?: string;
  manual_only?: boolean;
  manual_trend?: 'up' | 'flat' | 'down' | 'unknown' | null;
  manual_note?: string;
}

export interface GlobalAnchorQuote {
  symbol: string;
  name: string;
  market?: string;
  role?: string;
  status?: 'live' | 'cached' | 'manual_only' | 'unavailable' | string;
  price?: number | null;
  change_pct?: number | null;
  as_of?: string | null;
  source?: string | null;
  manual_trend?: string | null;
  manual_note?: string | null;
  note?: string | null;
}

export interface IndustryMetricItem {
  name: string;
  symbol?: string;
  trade_date?: string | null;
  latest_close?: number | null;
  ret_5d_pct?: number | null;
  ret_20d_pct?: number | null;
  ret_60d_pct?: number | null;
  crowding_pct?: number | null;
  crowding_status?: string | null;
  source?: string | null;
  available?: boolean;
  note?: string | null;
}

export interface ThemeNodeItem {
  node_id: string;
  parent_id?: string | null;
  title: string;
  level?: 'L1' | 'L2' | 'L3' | number;
  thesis?: string;
  stance?: ClaimStance;
  status?: 'open' | 'supported' | 'refuted' | 'watch' | string;
  verify_deadline?: string | null;
  updated_at?: string | null;
}

export interface EmbeddedFrameworkInfo {
  slug: string;
  name?: string;
  embed_url?: string;
  display?: {
    url?: string;
    imported_at?: string;
    mode?: string;
  };
  snapshot?: {
    revision?: string;
    as_of?: string;
  };
  live_charts?: unknown;
}

export interface LogicThemeSummary {
  slug: string;
  name: string;
  domain: ThemeDomain;
  origin: ThemeOrigin;
  question: string;
  beta_stage: BetaStage;
  beta_note: string;
  pricing_power_stage: PricingPowerStage;
  valuation_anchor: string;
  forbidden_anchor: string;
  global_anchors: GlobalAnchorItem[];
  sw1_industries: string[];
  chain: string[];
  nodes: ThemeNodeItem[];
  archived?: boolean;
  revision: number;
  created_at?: string;
  updated_at?: string;
  node_count?: number;
  entity_count?: number;
  conflict_count?: number;
  open_conflict_count?: number;
  overdue_count?: number;
}

export interface LogicLinkedReport {
  id: string;
  title: string;
  report_type?: string | null;
  status?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  summary?: string | null;
  href?: string | null;
}

export interface LogicIntakeHandoffPayload {
  title: string;
  text: string;
  source_label?: string;
  evidence_tier?: EvidenceTier;
  doc_date?: string;
  target_symbol?: string;
  target_theme_slug?: string;
  origin_href?: string;
}

export interface LogicReportDraftHandoff {
  draft_id: string;
  title: string;
  target_kind: 'theme' | 'entity';
  target_id: string;
  symbol?: string | null;
  markdown: string;
  sections: Array<string | { heading?: string; title?: string; content?: string }>;
  created_at: string;
  suggested_route?: string;
}

export interface LogicThemeDetail {
  theme: LogicThemeSummary;
  nodes: ThemeNodeItem[];
  claims: LogicClaim[];
  conflicts?: ConflictGroup[];
  entities: LogicEntitySummary[];
  global_anchor_quotes: GlobalAnchorQuote[];
  industry_metrics: IndustryMetricItem[];
  industry_metrics_status?: string;
  embedded_framework?: EmbeddedFrameworkInfo | null;
  intakes: LogicIntakeBatch[];
  linked_reports?: LogicLinkedReport[];
}

export interface BusinessPurityItem {
  segment: string;
  revenue_pct?: number | null;
  direction?: 'core_growth' | 'legacy_cashcow' | 'legacy_drag' | 'new_option';
  note?: string;
}

export interface BetaAlphaRule {
  upside_rule?: string;
  drawdown_priority?: string;
  allow_add_on_dip?: boolean;
  compliance_block?: boolean;
  compliance_reason?: string;
}

export interface ForensicLayer2Entry {
  label?: string;
  status: ForensicCheckStatus;
  note: string;
  evidence?: string;
  evidence_ref?: string;
}

export type ForensicLayer2Map = Record<string, ForensicLayer2Entry>;

export interface RedTeamQuestion {
  id: string;
  question: string;
  category?: string;
  asked?: boolean;
  answer?: string;
}

export interface WatchlistRules {
  footprints?: string[];
  event_trigger?: string;
  volume_trigger?: string;
  event_hit?: boolean;
  volume_hit?: boolean;
  short_term_only?: boolean;
}

export interface SevenDimEntry {
  stance: ResonanceStance;
  note: string;
  score?: number | null;
  source?: string;
}

export type SevenDimOverrides = Partial<Record<ResonanceDimensionId, SevenDimEntry>>;

export interface PitForensicSnapshot {
  available: boolean;
  found?: boolean;
  source?: string;
  as_of_date?: string | null;
  is_st?: boolean;
  veto_triggered?: boolean;
  veto_reasons?: string[];
  latest_financial?: {
    report_date?: string | null;
    revenue?: number | null;
    revenue_yi?: number | null;
    net_profit?: number | null;
    net_profit_yi?: number | null;
    deduct_net_profit?: number | null;
    deduct_net_profit_yi?: number | null;
    roe?: number | null;
  } | null;
  holders_summary?: string | null;
  latest_close?: number | null;
  ret_20d_pct?: number | null;
  composite_score?: number | null;
  dimensions?: Partial<Record<ResonanceDimensionId, { score?: number | null; stance?: ResonanceStance; evidence?: string }>>;
  reason?: string | null;
}

export interface LogicEntitySummary {
  id: string;
  symbol: string;
  name: string;
  primary_theme_slug?: string | null;
  primary_theme_name?: string | null;
  secondary_themes: string[];
  lifecycle_stage: LifecycleStage;
  verdict_tier: VerdictTier;
  business_purity: BusinessPurityItem[];
  beta_alpha_rule: BetaAlphaRule;
  forensic_layer2: ForensicLayer2Map;
  red_team_questions: RedTeamQuestion[];
  watchlist_rules: WatchlistRules;
  seven_dim_overrides: SevenDimOverrides;
  legacy_dossier_id?: string | null;
  archived?: boolean;
  revision: number;
  created_at?: string;
  updated_at?: string;
  pit_veto_triggered?: boolean | null;
  pit_status?: string | null;
  seven_dim_score?: number | null;
  overdue_claims_count?: number;
  red_flag_count?: number;
}

export interface LogicCockpitLink {
  entry_id: string;
  symbol: string;
  theme_slug?: string | null;
  entity_id?: string | null;
  claim_id?: string | null;
  source_id?: string | null;
  stock_return_pct?: number | null;
  sector_beta_pct?: number | null;
  alpha_return_pct?: number | null;
  computed_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface LogicAttributionSummary {
  linked_count?: number;
  computed_count?: number;
  avg_stock_return_pct?: number | null;
  avg_sector_beta_pct?: number | null;
  avg_alpha_return_pct?: number | null;
  win_rate_pct?: number | null;
  computed_at?: string | null;
}

export interface LogicEntityDetail {
  entity: LogicEntitySummary;
  pit_layer1: PitForensicSnapshot;
  claims: LogicClaim[];
  version_diffs: IntakeVersionDiff[];
  merged_seven_dim: Record<ResonanceDimensionId, SevenDimEntry & { pit_score?: number | null; pit_evidence?: string }>;
  intakes: LogicIntakeBatch[];
  sources: LogicSourceCredit[];
  linked_reports?: LogicLinkedReport[];
  journal_links?: LogicCockpitLink[];
  attribution_summary?: LogicAttributionSummary | null;
}

export interface ForensicScanResult {
  symbol: string;
  scanned_at?: string;
  pit_layer1: PitForensicSnapshot;
  detected_flags: Array<{
    key: string;
    label: string;
    severity: 'ok' | 'warn' | 'danger' | string;
    detail: string;
  }>;
  suggested_verdict?: VerdictTier | null;
  suggested_lifecycle?: LifecycleStage | null;
  summary: string;
}

export interface LogicClaim {
  id: string;
  target_kind: 'theme' | 'entity';
  target_id: string;
  target_name?: string;
  target_symbol?: string;
  theme_node_id?: string | null;
  claim_kind: ClaimKind;
  evidence_tier: EvidenceTier;
  stance: ClaimStance;
  title: string;
  body: string;
  verify_metric: string;
  verify_deadline?: string | null;
  status: ClaimStatus;
  status_reason: string;
  metrics_snapshot?: Record<string, unknown>;
  source_id?: string | null;
  source_label: string;
  source_date?: string | null;
  intake_batch_id?: string | null;
  conflict_group_id?: string | null;
  conflict_resolved: boolean;
  resolution_note: string;
  created_at?: string;
  updated_at?: string;
}

export interface ConflictGroup {
  conflict_group_id: string;
  target_kind: 'theme' | 'entity';
  target_id: string;
  target_name?: string;
  target_symbol?: string;
  bullish_claims: LogicClaim[];
  bearish_claims: LogicClaim[];
  other_claims?: LogicClaim[];
  resolved?: boolean;
}

export interface IntakeSeparation {
  industry_logic?: Array<string | { slide?: string | number; text: string }>;
  company_chain?: Array<string | { slide?: string | number; text: string; multiplier_tag?: string }>;
  fragile_multipliers?: string[];
  summary?: string;
}

export interface IntakeL0CrosscheckItem {
  field: string;
  doc_value: string | number;
  l0_value: string | number | null;
  l0_source?: string;
  ratio?: number | null;
  severity: 'ok' | 'warn' | 'danger' | string;
  note?: string;
}

export interface IntakeVersionDiff {
  batch_id?: string;
  batch_date?: string;
  prev_batch_id?: string | null;
  prev_date?: string | null;
  current_date?: string | null;
  prev_price?: number | null;
  current_price?: number | null;
  price_chg_pct?: number | null;
  prev_rev_yi?: number | null;
  current_rev_yi?: number | null;
  rev_assumption_chg_pct?: number | null;
  fake_undervaluation_flag?: boolean;
  note?: string;
}

export interface IntakeDetectedConflict {
  existing_claim_id: string;
  existing_title: string;
  existing_stance: ClaimStance;
  existing_source_label?: string;
  existing_source_date?: string | null;
  incoming_stance: ClaimStance;
  conflict_group_id?: string | null;
  note?: string;
}

export interface IntakeProposedItem {
  id?: string;
  item_type?: 'claim' | 'event_window' | 'entity_update';
  item_kind?: 'claim' | 'event_window' | 'theme_node' | 'red_team_question' | string;
  checked: boolean;
  target_kind?: 'theme' | 'entity';
  target_id?: string | null;
  theme_node_id?: string | null;
  claim_kind?: ClaimKind;
  evidence_tier?: EvidenceTier;
  stance?: ClaimStance;
  title: string;
  body?: string;
  verify_metric?: string;
  verify_deadline?: string | null;
  event_date?: string | null;
  event_category?: 'policy' | 'industry_supply' | 'earnings' | 'index_flow' | 'regulation' | 'catalyst';
  severity?: 'high' | 'medium' | 'low';
  category?: string;
  metrics_snapshot?: Record<string, unknown>;
  conflict_claim_ids?: string[];
  verdict_tier?: VerdictTier | null;
  lifecycle_stage?: LifecycleStage | null;
}

export interface LogicIntakeBatch {
  id: string;
  parent_batch_id?: string | null;
  title: string;
  input_type: string;
  original_filename: string;
  content_sha256?: string;
  source_id?: string | null;
  source_label: string;
  evidence_tier: EvidenceTier;
  doc_date?: string | null;
  target_theme_slug?: string | null;
  target_symbol?: string | null;
  raw_excerpt?: string;
  parse_meta?: {
    page_count?: number;
    char_count?: number;
    warnings?: string[];
    extracted_symbols?: string[];
  };
  separation?: IntakeSeparation;
  l0_crosscheck?: IntakeL0CrosscheckItem[];
  version_diff?: IntakeVersionDiff | null;
  detected_conflicts?: IntakeDetectedConflict[];
  proposed_items?: IntakeProposedItem[];
  review_status: 'pending' | 'committed' | 'discarded' | string;
  committed_refs?: Record<string, unknown>;
  children?: LogicIntakeBatch[];
  child_batches?: LogicIntakeBatch[];
  created_at?: string;
  updated_at?: string;
}

export const SOURCE_TYPE_LABELS: Record<string, string> = {
  sellside: '卖方研报',
  buyside_private: '买方/私募',
  internal: '内部投研',
  media: '财经媒体',
  official: '官方公告',
};

export interface LogicSourceCredit {
  id: string;
  name: string;
  source_type: 'sellside' | 'buyside_private' | 'internal' | 'media' | 'official' | string;
  default_tier: EvidenceTier;
  total_intakes: number;
  l0_mismatch_count: number;
  claims_supported: number;
  claims_refuted: number;
  win_rate_pct?: number | null;
  avg_alpha_60d_pct?: number | null;
  notes?: string;
  updated_at?: string;
}

export interface LogicEventWindow {
  id: string;
  title: string;
  event_date: string;
  theme_slug?: string | null;
  theme_name?: string | null;
  symbol?: string | null;
  severity: 'high' | 'medium' | 'low';
  category: 'policy' | 'industry_supply' | 'earnings' | 'index_flow' | 'regulation' | 'catalyst' | string;
  summary: string;
  source_batch_id?: string | null;
  status: 'upcoming' | 'triggered' | 'passed' | string;
  created_at?: string;
  updated_at?: string;
}

export interface PulseOverdueOrRedflagItem {
  id: string;
  kind: 'overdue_claim' | 'pit_veto' | 'layer2_redflag' | 'hard_clause' | string;
  severity: 'danger' | 'warning' | string;
  title: string;
  subtitle?: string;
  detail?: string;
  target_kind?: 'theme' | 'entity';
  target_id?: string;
  target_name?: string;
  symbol?: string;
  claim_id?: string;
  verify_deadline?: string | null;
  evidence_tier?: EvidenceTier;
}

export interface PulseWatchlistAlertItem {
  id: string;
  kind: 'watchlist_triggered' | 'global_anchor_move' | string;
  title: string;
  subtitle?: string;
  entity_id?: string;
  symbol?: string;
  theme_slug?: string;
  theme_name?: string;
  change_pct?: number | null;
  status_label?: string;
  manual_only?: boolean;
  event_trigger?: string;
  volume_trigger?: string;
}

export interface RadarPriceAnomalyItem {
  id: string;
  symbol: string;
  name: string;
  entity_id?: string | null;
  trade_date?: string | null;
  anomaly_type?: string;
  anomaly_label?: string;
  change_pct?: number | null;
  volume_ratio?: number | null;
  theme_slug?: string | null;
  theme_name?: string | null;
  attributed_claims?: Array<{
    id?: string;
    title: string;
    source_label?: string;
    stance?: string;
  }>;
  summary?: string;
  severity?: 'danger' | 'warning' | 'info' | string;
}

export interface RadarKeywordMutationItem {
  keyword: string;
  count_7d: number;
  count_30d: number;
  velocity_ratio?: number | null;
  theme_slug?: string | null;
  theme_name?: string | null;
  sample_docs?: Array<{
    id?: string;
    title: string;
    date?: string | null;
    source?: string | null;
  }>;
  is_surging?: boolean;
}

export interface RadarOverseasAnchorItem {
  symbol: string;
  name: string;
  market?: string;
  theme_slug: string;
  theme_name?: string;
  status: string;
  manual_only: boolean;
  price?: number | null;
  change_pct?: number | null;
  drawdown_pct?: number | null;
  trend?: string | null;
  manual_trend?: string | null;
  manual_note?: string | null;
  overseas_suppressed: boolean;
  reason?: string | null;
  as_of?: string | null;
}

export interface RadarWatchlistTriggerItem {
  entity_id: string;
  symbol: string;
  name: string;
  theme_slug?: string | null;
  theme_name?: string | null;
  trigger_status: 'dormant' | 'single_warn' | 'dual_triggered' | string;
  event_hit: boolean;
  volume_hit: boolean;
  event_detail?: string | null;
  volume_detail?: string | null;
  volume_ratio?: number | null;
  change_pct?: number | null;
  lifecycle_stage?: LifecycleStage | string;
}

export interface LogicRadarSummary {
  price_anomaly_count: number;
  keyword_surge_count: number;
  overseas_suppressed_count: number;
  dual_triggered_count: number;
  single_warn_count: number;
  total_alerts: number;
  computed_at?: string | null;
}

export interface LogicRadarSnapshot {
  id?: string | null;
  computed_at?: string | null;
  cached?: boolean;
  coverage: {
    pit_available: boolean;
    pit_reason?: string | null;
    sources_ready?: number;
    sources_total?: number;
    note?: string | null;
  };
  summary: LogicRadarSummary;
  price_anomalies: RadarPriceAnomalyItem[];
  price_anomalies_status?: string;
  price_anomalies_note?: string | null;
  keyword_mutations: RadarKeywordMutationItem[];
  keyword_mutations_status?: string;
  keyword_mutations_note?: string | null;
  overseas_anchors: RadarOverseasAnchorItem[];
  overseas_anchors_status?: string;
  overseas_anchors_note?: string | null;
  watchlist_triggers: RadarWatchlistTriggerItem[];
  watchlist_triggers_status?: string;
  watchlist_triggers_note?: string | null;
}

export interface LogicAttributionRecomputeResult {
  computed_at?: string | null;
  links_updated: number;
  sources_updated: number;
  pit_available?: boolean;
  note?: string | null;
}

export interface LogicPulseData {
  as_of?: string;
  kpis: {
    overdue_count: number;
    redflag_count?: number;
    conflict_count: number;
    watchlist_triggered_count: number;
    pending_intake_count: number;
    upcoming_events_count: number;
    themes_count?: number;
    entities_count?: number;
    radar_alert_count?: number;
  };
  overdue_and_redflags: PulseOverdueOrRedflagItem[];
  conflicts: ConflictGroup[];
  watchlist_alerts: PulseWatchlistAlertItem[];
  pending_intakes: LogicIntakeBatch[];
  event_windows: LogicEventWindow[];
  radar_summary?: LogicRadarSummary | null;
}
