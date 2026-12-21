import type {
  BetaStage,
  ClaimKind,
  ClaimStance,
  ClaimStatus,
  EvidenceTier,
  ForensicScanResult,
  GlobalAnchorItem,
  HarnessPresetId,
  IntakeProposedItem,
  LifecycleStage,
  LogicClaim,
  LogicEntityDetail,
  LogicEntitySummary,
  LogicEventWindow,
  LogicIntakeBatch,
  LogicPulseData,
  LogicSourceCredit,
  LogicThemeDetail,
  LogicThemeSummary,
  PricingPowerStage,
  SevenDimOverrides,
  ThemeDomain,
  ThemeNodeItem,
  VerdictTier,
} from './logic-types';

const USER_ACTION_HEADER = { 'X-Research-User-Action': '?1' } as const;

export class LogicApiError extends Error {
  status: number;
  code?: string;
  details?: unknown;

  constructor(message: string, status: number, code?: string, details?: unknown) {
    super(message);
    this.name = 'LogicApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function parseJsonSafe(resp: Response): Promise<unknown> {
  const text = await resp.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { message: text };
  }
}

function extractErrorMessage(payload: unknown, fallback: string): { message: string; code?: string } {
  if (payload && typeof payload === 'object') {
    const obj = payload as Record<string, unknown>;
    const detail = obj.detail;
    if (typeof detail === 'string' && detail.trim()) {
      return { message: detail, code: typeof obj.code === 'string' ? obj.code : undefined };
    }
    if (detail && typeof detail === 'object') {
      const d = detail as Record<string, unknown>;
      const msg = String(d.message || d.error || fallback);
      return { message: msg, code: typeof d.code === 'string' ? d.code : undefined };
    }
    if (typeof obj.message === 'string' && obj.message.trim()) {
      return { message: obj.message, code: typeof obj.code === 'string' ? obj.code : undefined };
    }
    if (typeof obj.error === 'string' && obj.error.trim()) {
      return { message: obj.error, code: typeof obj.code === 'string' ? obj.code : undefined };
    }
  }
  return { message: fallback };
}

async function requestJson<T>(
  url: string,
  options: {
    method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
    body?: unknown;
    formData?: FormData;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const method = options.method || 'GET';
  const isMutating = method !== 'GET';
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...(isMutating ? USER_ACTION_HEADER : {}),
  };

  let bodyPayload: BodyInit | undefined;
  if (options.formData) {
    bodyPayload = options.formData;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    bodyPayload = JSON.stringify(options.body);
  }

  const resp = await fetch(url, {
    method,
    headers,
    body: bodyPayload,
    credentials: 'same-origin',
    signal: options.signal,
  });

  const data = await parseJsonSafe(resp);
  if (!resp.ok) {
    const { message, code } = extractErrorMessage(data, `请求失败 (HTTP ${resp.status})`);
    throw new LogicApiError(message, resp.status, code, data);
  }
  return data as T;
}

function normalizePulsePayload(raw: Record<string, unknown>): LogicPulseData {
  const rawKpis = (raw.kpis || {}) as Record<string, unknown>;
  const rawOverdue = Array.isArray(raw.overdue_and_redflags)
    ? (raw.overdue_and_redflags as Array<Record<string, unknown>>)
    : [];
  const rawConflicts = Array.isArray(raw.conflicts)
    ? (raw.conflicts as Array<Record<string, unknown>>)
    : [];
  const rawAlerts = Array.isArray(raw.watchlist_alerts)
    ? (raw.watchlist_alerts as Array<Record<string, unknown>>)
    : [];
  const rawIntakes = Array.isArray(raw.pending_intakes)
    ? (raw.pending_intakes as LogicIntakeBatch[])
    : [];
  const rawEvents = Array.isArray(raw.event_windows)
    ? (raw.event_windows as LogicEventWindow[])
    : [];

  const overdue_and_redflags = rawOverdue.map((item, idx) => {
    const kind = String(item.kind || 'overdue_claim');
    const isEntityRf = kind === 'entity_redflag';
    const dangerItems = Array.isArray(item.danger_items) ? (item.danger_items as string[]) : [];
    const targetName = String(
      item.target_name || item.target_label || (isEntityRf ? `${item.name || ''} (${item.symbol || ''})` : ''),
    ).trim();
    const title = String(
      item.title ||
        (isEntityRf
          ? `${item.name || item.symbol || '高危标的'} 触发排雷/合规红灯`
          : '待核验风险项'),
    );
    const detail = String(
      item.detail ||
        item.compliance_reason ||
        (dangerItems.length ? `二层红灯：${dangerItems.join('、')}` : '') ||
        (typeof item.days_overdue === 'number' ? `已逾期 ${item.days_overdue} 天` : ''),
    );
    return {
      id: String(item.id || item.claim_id || item.entity_id || `rf-${idx}`),
      kind: isEntityRf ? 'layer2_redflag' : kind,
      severity: String(item.severity || 'danger'),
      title,
      subtitle: item.source_label ? `信源：${String(item.source_label)}` : undefined,
      detail,
      target_kind: (item.target_kind as 'theme' | 'entity') || (isEntityRf ? 'entity' : undefined),
      target_id: String(item.target_id || item.entity_id || '') || undefined,
      target_name: targetName || undefined,
      symbol: item.symbol ? String(item.symbol) : undefined,
      claim_id: item.claim_id ? String(item.claim_id) : undefined,
      verify_deadline: item.verify_deadline ? String(item.verify_deadline) : null,
      evidence_tier: item.evidence_tier as EvidenceTier | undefined,
    };
  });

  const conflicts = rawConflicts.map((g) => ({
    conflict_group_id: String(g.conflict_group_id || ''),
    target_kind: (g.target_kind === 'theme' ? 'theme' : 'entity') as 'theme' | 'entity',
    target_id: String(g.target_id || ''),
    target_name: String(g.target_name || g.target_label || g.target_id || ''),
    target_symbol: g.target_symbol ? String(g.target_symbol) : undefined,
    bullish_claims: (g.bullish_claims || []) as LogicClaim[],
    bearish_claims: (g.bearish_claims || []) as LogicClaim[],
    other_claims: (g.other_claims || []) as LogicClaim[],
    resolved: Boolean(g.resolved),
  }));

  const watchlist_alerts = rawAlerts.map((a, idx) => {
    const isAnchor = a.alert_type === 'global_anchor_move' || a.kind === 'global_anchor_move';
    return {
      id: String(a.id || a.entity_id || `${a.symbol || 'al'}-${idx}`),
      kind: isAnchor ? 'global_anchor_move' : 'watchlist_triggered',
      title: String(
        a.title ||
          (isAnchor
            ? `${a.name || a.symbol} (${a.symbol})`
            : `${a.name || a.symbol} (${a.symbol}) · 短线观察池`),
      ),
      subtitle: String(
        a.subtitle ||
          (isAnchor
            ? `关联主线：${a.theme_name || a.theme_slug || '--'} · 截至 ${a.as_of_date || '--'}`
            : a.primary_theme_name
              ? `主线：${a.primary_theme_name} · 短线事件·禁当底仓`
              : '短线事件·禁当底仓'),
      ),
      entity_id: a.entity_id ? String(a.entity_id) : undefined,
      symbol: a.symbol ? String(a.symbol) : undefined,
      theme_slug: a.theme_slug ? String(a.theme_slug) : a.primary_theme_slug ? String(a.primary_theme_slug) : undefined,
      theme_name: a.theme_name ? String(a.theme_name) : a.primary_theme_name ? String(a.primary_theme_name) : undefined,
      change_pct:
        typeof a.change_pct === 'number'
          ? a.change_pct
          : typeof a.pct_chg === 'number'
            ? a.pct_chg
            : null,
      manual_only: Boolean(a.manual_only),
      event_trigger: a.event_trigger ? String(a.event_trigger) : undefined,
      volume_trigger: a.volume_trigger ? String(a.volume_trigger) : undefined,
    };
  });

  return {
    as_of: String(rawKpis.as_of_date || raw.as_of || raw.generated_at || ''),
    kpis: {
      overdue_count: Number(rawKpis.overdue_and_redflag_count ?? rawKpis.overdue_count ?? overdue_and_redflags.length),
      redflag_count: Number(rawKpis.redflag_count ?? 0),
      conflict_count: Number(rawKpis.conflict_count ?? conflicts.length),
      watchlist_triggered_count: Number(rawKpis.watchlist_alert_count ?? rawKpis.watchlist_triggered_count ?? watchlist_alerts.length),
      pending_intake_count: Number(rawKpis.pending_intake_count ?? rawIntakes.length),
      upcoming_events_count: Number(rawKpis.upcoming_event_count ?? rawKpis.upcoming_events_count ?? rawEvents.length),
      themes_count: Number(rawKpis.theme_count ?? rawKpis.themes_count ?? 0),
      entities_count: Number(rawKpis.entity_count ?? rawKpis.entities_count ?? 0),
    },
    overdue_and_redflags,
    conflicts,
    watchlist_alerts,
    pending_intakes: rawIntakes,
    event_windows: rawEvents,
  };
}

export async function fetchLogicPulse(signal?: AbortSignal): Promise<LogicPulseData> {
  const raw = await requestJson<Record<string, unknown>>('/api/research/logic/pulse', { signal });
  return normalizePulsePayload(raw);
}

export async function fetchLogicThemes(
  params: { domain?: string; beta_stage?: string; q?: string } = {},
  signal?: AbortSignal,
): Promise<{ items: LogicThemeSummary[]; total?: number }> {
  const qs = new URLSearchParams();
  if (params.domain && params.domain !== 'all') qs.set('domain', params.domain);
  if (params.beta_stage && params.beta_stage !== 'all') qs.set('beta_stage', params.beta_stage);
  if (params.q && params.q.trim()) qs.set('q', params.q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const data = await requestJson<Record<string, unknown>>(`/api/research/logic/themes${suffix}`, { signal });
  const items = (data.items ?? data.themes ?? []) as LogicThemeSummary[];
  return { items, total: typeof data.total === 'number' ? data.total : items.length };
}

export function buildValidThemeSlug(rawSlug: string | undefined, fallbackName: string): string {
  const cleaned = String(rawSlug || fallbackName || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^[-_]+|[-_]+$/g, '')
    .slice(0, 56);
  const candidate = cleaned.length >= 2 && /^[a-z0-9]/.test(cleaned) ? cleaned : `theme-${Date.now().toString(36)}`;
  if (candidate === 'pulse' || candidate === 'themes' || candidate === 'entities') {
    return `${candidate}-custom`;
  }
  return candidate;
}

export interface CreateThemePayload {
  slug?: string;
  name: string;
  domain: ThemeDomain;
  question?: string;
  beta_stage?: BetaStage;
  beta_note?: string;
  pricing_power_stage?: PricingPowerStage;
  valuation_anchor?: string;
  forbidden_anchor?: string;
  global_anchors?: GlobalAnchorItem[];
  sw1_industries?: string[];
  chain?: string[];
  nodes?: ThemeNodeItem[];
}

export async function createLogicTheme(payload: CreateThemePayload): Promise<LogicThemeSummary> {
  const normalizedBody = {
    ...payload,
    slug: buildValidThemeSlug(payload.slug, payload.name),
  };
  const data = await requestJson<Record<string, unknown>>('/api/research/logic/themes', {
    method: 'POST',
    body: normalizedBody,
  });
  return (data.theme ?? data) as LogicThemeSummary;
}

export async function fetchLogicThemeDetail(slug: string, signal?: AbortSignal): Promise<LogicThemeDetail> {
  const raw = await requestJson<Record<string, unknown>>(
    `/api/research/logic/themes/${encodeURIComponent(slug)}`,
    { signal },
  );
  const theme = (raw.theme ?? raw) as LogicThemeSummary;
  const rawAnchors = Array.isArray(raw.global_anchor_quotes)
    ? (raw.global_anchor_quotes as Array<Record<string, unknown>>)
    : [];
  const global_anchor_quotes = rawAnchors.map((q) => ({
    symbol: String(q.symbol || ''),
    name: String(q.name || q.symbol || ''),
    market: q.market ? String(q.market) : undefined,
    role: q.role ? String(q.role) : undefined,
    status: String(q.status || 'unavailable'),
    price: typeof q.price === 'number' ? q.price : typeof q.close === 'number' ? q.close : null,
    change_pct:
      typeof q.change_pct === 'number' ? q.change_pct : typeof q.pct_chg === 'number' ? q.pct_chg : null,
    as_of: q.as_of ? String(q.as_of) : q.as_of_date ? String(q.as_of_date) : null,
    source: q.source ? String(q.source) : null,
    manual_trend: q.manual_trend ? String(q.manual_trend) : null,
    manual_note: q.manual_note ? String(q.manual_note) : null,
    note: q.note ? String(q.note) : null,
  }));

  const rawInd = raw.industry_metrics;
  const industry_metrics = Array.isArray(rawInd)
    ? (rawInd as LogicThemeDetail['industry_metrics'])
    : rawInd && typeof rawInd === 'object' && Array.isArray((rawInd as Record<string, unknown>).items)
      ? ((rawInd as Record<string, unknown>).items as LogicThemeDetail['industry_metrics'])
      : [];
  const industry_metrics_status =
    typeof raw.industry_metrics_status === 'string'
      ? raw.industry_metrics_status
      : rawInd && typeof rawInd === 'object' && typeof (rawInd as Record<string, unknown>).status === 'string'
        ? String((rawInd as Record<string, unknown>).status)
        : undefined;

  return {
    theme,
    nodes: (raw.nodes ?? theme.nodes ?? []) as ThemeNodeItem[],
    claims: (raw.claims ?? []) as LogicClaim[],
    conflicts: (raw.conflicts ?? raw.conflict_groups ?? []) as LogicThemeDetail['conflicts'],
    entities: (raw.entities ?? []) as LogicEntitySummary[],
    global_anchor_quotes,
    industry_metrics,
    industry_metrics_status,
    embedded_framework: (raw.embedded_framework ?? null) as LogicThemeDetail['embedded_framework'],
    intakes: (raw.intakes ?? []) as LogicIntakeBatch[],
  };
}

export interface UpdateThemePayload {
  expected_revision?: number;
  name?: string;
  domain?: ThemeDomain;
  question?: string;
  beta_stage?: BetaStage;
  beta_note?: string;
  pricing_power_stage?: PricingPowerStage;
  valuation_anchor?: string;
  forbidden_anchor?: string;
  global_anchors?: GlobalAnchorItem[];
  sw1_industries?: string[];
  chain?: string[];
  nodes?: ThemeNodeItem[];
  archived?: boolean;
}

export async function updateLogicTheme(slug: string, payload: UpdateThemePayload): Promise<LogicThemeSummary> {
  const data = await requestJson<Record<string, unknown>>(
    `/api/research/logic/themes/${encodeURIComponent(slug)}`,
    { method: 'PATCH', body: payload },
  );
  return (data.theme ?? data) as LogicThemeSummary;
}

export async function fetchLogicEntities(
  params: { stage?: string; theme?: string; verdict?: string; q?: string } = {},
  signal?: AbortSignal,
): Promise<{ items: LogicEntitySummary[]; total?: number }> {
  const qs = new URLSearchParams();
  if (params.stage && params.stage !== 'all') qs.set('stage', params.stage);
  if (params.theme && params.theme !== 'all') qs.set('theme', params.theme);
  if (params.verdict && params.verdict !== 'all') qs.set('verdict', params.verdict);
  if (params.q && params.q.trim()) qs.set('q', params.q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const data = await requestJson<Record<string, unknown>>(`/api/research/logic/entities${suffix}`, { signal });
  const rawItems = (data.items ?? data.entities ?? []) as Array<Record<string, unknown>>;
  const items: LogicEntitySummary[] = rawItems.map((item) => {
    const l1 = (item.layer1_status || {}) as Record<string, unknown>;
    return {
      ...(item as unknown as LogicEntitySummary),
      pit_veto_triggered:
        typeof item.pit_veto_triggered === 'boolean'
          ? item.pit_veto_triggered
          : typeof l1.is_vetoed === 'boolean'
            ? l1.is_vetoed
            : null,
      pit_status:
        typeof item.pit_status === 'string'
          ? item.pit_status
          : typeof l1.l0_status === 'string'
            ? l1.l0_status
            : null,
      seven_dim_score:
        typeof item.seven_dim_score === 'number'
          ? item.seven_dim_score
          : typeof item.seven_dim_composite === 'number'
            ? item.seven_dim_composite
            : null,
      red_flag_count:
        typeof item.red_flag_count === 'number'
          ? item.red_flag_count
          : typeof l1.red_flag_count === 'number'
            ? l1.red_flag_count
            : 0,
    };
  });
  return { items, total: typeof data.total === 'number' ? data.total : items.length };
}

export interface CreateEntityPayload {
  symbol: string;
  name: string;
  primary_theme_slug?: string | null;
  secondary_themes?: string[];
  lifecycle_stage?: LifecycleStage;
  verdict_tier?: VerdictTier;
  watchlist_rules?: LogicEntitySummary['watchlist_rules'];
  beta_alpha_rule?: LogicEntitySummary['beta_alpha_rule'];
}

export async function createLogicEntity(payload: CreateEntityPayload): Promise<LogicEntitySummary> {
  const data = await requestJson<Record<string, unknown>>('/api/research/logic/entities', {
    method: 'POST',
    body: payload,
  });
  return (data.entity ?? data) as LogicEntitySummary;
}

function normalizeLayer1Pit(rawL1: unknown): LogicEntityDetail['pit_layer1'] {
  if (!rawL1 || typeof rawL1 !== 'object') return { available: false };
  const obj = rawL1 as Record<string, unknown>;
  const veto = (obj.veto || {}) as Record<string, unknown>;
  const fin = (obj.latest_financial || obj.financial || obj.latest_financials || null) as Record<string, unknown> | null;
  const revRaw = fin ? Number(fin.revenue ?? fin.total_revenue) : NaN;
  const npRaw = fin ? Number(fin.net_profit ?? fin.net_profit_attr_parent) : NaN;
  const dnpRaw = fin ? Number(fin.deduct_net_profit ?? fin.deducted_net_profit) : NaN;
  const holders = obj.holders as Record<string, unknown> | null | undefined;
  const holdersSummary =
    typeof obj.holders_summary === 'string'
      ? obj.holders_summary
      : holders && typeof holders === 'object'
        ? [
            holders.holder_count != null ? `股东户数 ${holders.holder_count}` : '',
            holders.top1_ratio != null ? `第一大股东 ${holders.top1_ratio}%` : '',
            holders.pledge_ratio != null ? `质押 ${holders.pledge_ratio}%` : '',
          ]
            .filter(Boolean)
            .join(' · ') || null
        : null;

  return {
    available: Boolean(obj.available),
    found: typeof obj.found === 'boolean' ? obj.found : Boolean(obj.available),
    source: typeof obj.source === 'string' ? obj.source : typeof obj.l0_status === 'string' ? obj.l0_status : undefined,
    as_of_date: (obj.as_of_date ?? veto.trade_date ?? fin?.report_date ?? null) as string | null,
    is_st: Boolean(obj.is_st),
    veto_triggered: Boolean(obj.veto_triggered ?? veto.is_vetoed),
    veto_reasons: Array.isArray(obj.veto_reasons)
      ? (obj.veto_reasons as string[])
      : Array.isArray(veto.reasons)
        ? (veto.reasons as string[])
        : [],
    latest_financial: fin
      ? {
          report_date: (fin.report_date ?? fin.end_date ?? null) as string | null,
          revenue_yi:
            typeof fin.revenue_yi === 'number'
              ? fin.revenue_yi
              : Number.isFinite(revRaw)
                ? Math.abs(revRaw) > 1e5
                  ? revRaw / 1e8
                  : revRaw
                : null,
          net_profit_yi:
            typeof fin.net_profit_yi === 'number'
              ? fin.net_profit_yi
              : Number.isFinite(npRaw)
                ? Math.abs(npRaw) > 1e5
                  ? npRaw / 1e8
                  : npRaw
                : null,
          deduct_net_profit_yi:
            typeof fin.deduct_net_profit_yi === 'number'
              ? fin.deduct_net_profit_yi
              : Number.isFinite(dnpRaw)
                ? Math.abs(dnpRaw) > 1e5
                  ? dnpRaw / 1e8
                  : dnpRaw
                : null,
        }
      : null,
    holders_summary: holdersSummary,
    reason: typeof obj.reason === 'string' ? obj.reason : typeof obj.l0_status === 'string' ? obj.l0_status : null,
  };
}

export async function fetchLogicEntityDetail(
  idOrSymbol: string,
  signal?: AbortSignal,
): Promise<LogicEntityDetail> {
  const raw = await requestJson<Record<string, unknown>>(
    `/api/research/logic/entities/${encodeURIComponent(idOrSymbol)}`,
    { signal },
  );
  const entity = (raw.entity ?? raw) as LogicEntitySummary;
  const primaryTheme = raw.primary_theme as Record<string, unknown> | null | undefined;
  if (primaryTheme && typeof primaryTheme.name === 'string' && !entity.primary_theme_name) {
    entity.primary_theme_name = primaryTheme.name;
  }

  const intakes = (raw.intakes ?? []) as LogicIntakeBatch[];
  const explicitDiffs = Array.isArray(raw.version_diffs)
    ? (raw.version_diffs as LogicEntityDetail['version_diffs'])
    : [];
  const derivedDiffs =
    explicitDiffs.length > 0
      ? explicitDiffs
      : intakes
          .filter((b) => b.version_diff && (b.version_diff.prev_batch_id || b.version_diff.fake_undervaluation_flag || b.version_diff.note))
          .map((b) => ({
            ...(b.version_diff || {}),
            batch_id: b.id,
            batch_date: b.doc_date || b.created_at?.slice(0, 10),
          }));

  const rawRes = (raw.seven_dim_resonance || {}) as Record<string, unknown>;
  const rawResDims = (raw.merged_seven_dim || rawRes.dimensions || {}) as Record<string, Record<string, unknown>>;
  const merged_seven_dim = {} as LogicEntityDetail['merged_seven_dim'];
  for (const [dimId, entry] of Object.entries(rawResDims)) {
    if (!entry || typeof entry !== 'object') continue;
    (merged_seven_dim as Record<string, unknown>)[dimId] = {
      stance: String(entry.stance || 'unknown'),
      note: String(entry.note ?? entry.evidence ?? ''),
      score: typeof entry.score === 'number' ? entry.score : null,
      pit_score: typeof entry.pit_score === 'number' ? entry.pit_score : typeof entry.score === 'number' ? entry.score : null,
      pit_evidence: String(entry.pit_evidence ?? entry.evidence ?? ''),
      source: typeof entry.source === 'string' ? entry.source : undefined,
    };
  }

  return {
    entity,
    pit_layer1: normalizeLayer1Pit(raw.layer1_pit ?? raw.pit_layer1 ?? raw.pit_snapshot),
    claims: (raw.claims ?? []) as LogicClaim[],
    version_diffs: derivedDiffs,
    merged_seven_dim,
    intakes,
    sources: (raw.linked_sources ?? raw.sources ?? []) as LogicSourceCredit[],
  };
}

export interface UpdateEntityPayload {
  expected_revision?: number;
  name?: string;
  primary_theme_slug?: string | null;
  secondary_themes?: string[];
  lifecycle_stage?: LifecycleStage;
  verdict_tier?: VerdictTier;
  business_purity?: LogicEntitySummary['business_purity'];
  beta_alpha_rule?: LogicEntitySummary['beta_alpha_rule'];
  forensic_layer2?: LogicEntitySummary['forensic_layer2'];
  red_team_questions?: LogicEntitySummary['red_team_questions'];
  watchlist_rules?: LogicEntitySummary['watchlist_rules'];
  archived?: boolean;
}

export async function updateLogicEntity(
  idOrSymbol: string,
  payload: UpdateEntityPayload,
): Promise<LogicEntitySummary> {
  const data = await requestJson<Record<string, unknown>>(
    `/api/research/logic/entities/${encodeURIComponent(idOrSymbol)}`,
    { method: 'PATCH', body: payload },
  );
  return (data.entity ?? data) as LogicEntitySummary;
}

export async function updateEntityResonance(
  symbol: string,
  overrides: SevenDimOverrides,
  name?: string,
): Promise<{ entity?: LogicEntitySummary; seven_dim_overrides?: SevenDimOverrides }> {
  const dimensions: Record<string, { stance: string; note: string; score?: number | null }> = {};
  for (const [dimId, entry] of Object.entries(overrides || {})) {
    if (!entry) continue;
    dimensions[dimId] = {
      stance: entry.stance || 'unknown',
      note: typeof entry.note === 'string' ? entry.note : '',
      ...(typeof entry.score === 'number' ? { score: entry.score } : {}),
    };
  }
  return requestJson(`/api/research/logic/entities/${encodeURIComponent(symbol)}/resonance`, {
    method: 'PUT',
    body: {
      dimensions,
      replace: true,
      ...(name ? { name } : {}),
    },
  });
}

export async function runEntityForensicScan(idOrSymbol: string): Promise<ForensicScanResult> {
  const raw = await requestJson<Record<string, unknown>>(
    `/api/research/logic/entities/${encodeURIComponent(idOrSymbol)}/forensic-scan`,
    { method: 'POST', body: {} },
  );
  const clauses = Array.isArray(raw.detected_hard_clauses)
    ? (raw.detected_hard_clauses as Array<Record<string, unknown>>)
    : [];
  const l2 = (raw.forensic_layer2 || {}) as Record<string, Record<string, unknown>>;
  const detected_flags: ForensicScanResult['detected_flags'] = clauses.map((c) => ({
    key: String(c.code || 'clause'),
    label: String(c.label || c.code || '硬条款'),
    severity: 'danger',
    detail: String(c.description || c.snippet || ''),
  }));
  for (const [k, v] of Object.entries(l2)) {
    if (v && (v.status === 'danger' || v.status === 'warn') && !detected_flags.some((f) => f.key === k)) {
      detected_flags.push({
        key: k,
        label: String(v.label || k),
        severity: String(v.status),
        detail: String(v.note || v.evidence || ''),
      });
    }
  }
  const dangerCount = Number(raw.danger_count ?? detected_flags.filter((f) => f.severity === 'danger').length);
  const complianceBlock = Boolean(raw.compliance_block);
  return {
    symbol: String(raw.symbol || idOrSymbol),
    pit_layer1: normalizeLayer1Pit(raw.layer1_pit ?? raw.pit_layer1),
    detected_flags,
    suggested_verdict: (raw.recommended_verdict_tier ?? raw.suggested_verdict ?? null) as VerdictTier | null,
    suggested_lifecycle: (raw.recommended_lifecycle_stage ?? raw.suggested_lifecycle ?? null) as LifecycleStage | null,
    summary:
      typeof raw.summary === 'string'
        ? raw.summary
        : complianceBlock
          ? `触发合规/排雷硬拦截（检出 ${dangerCount} 项高危红灯）`
          : dangerCount > 0
            ? `检出 ${dangerCount} 项二层排雷红灯，建议核验并控制仓位`
            : '暂未检出新增高危排雷红灯',
  };
}

export interface CreateClaimPayload {
  target_kind: 'theme' | 'entity';
  target_id: string;
  theme_node_id?: string | null;
  claim_kind: ClaimKind;
  evidence_tier: EvidenceTier;
  stance: ClaimStance;
  title: string;
  body?: string;
  verify_metric?: string;
  verify_deadline?: string | null;
  source_label?: string;
  source_date?: string | null;
}

export async function createLogicClaim(payload: CreateClaimPayload): Promise<LogicClaim> {
  const data = await requestJson<Record<string, unknown>>('/api/research/logic/claims', {
    method: 'POST',
    body: payload,
  });
  return (data.claim ?? data) as LogicClaim;
}

export interface UpdateClaimPayload {
  status?: ClaimStatus;
  status_reason?: string;
  conflict_resolved?: boolean;
  resolution_note?: string;
  verify_deadline?: string | null;
  verify_metric?: string;
  title?: string;
  body?: string;
  stance?: ClaimStance;
}

export async function updateLogicClaim(claimId: string, payload: UpdateClaimPayload): Promise<LogicClaim> {
  const data = await requestJson<Record<string, unknown>>(
    `/api/research/logic/claims/${encodeURIComponent(claimId)}`,
    { method: 'PATCH', body: payload },
  );
  return (data.claim ?? data) as LogicClaim;
}

export async function analyzeLogicIntake(formData: FormData): Promise<LogicIntakeBatch> {
  const data = await requestJson<Record<string, unknown>>('/api/research/logic/intake/analyze', {
    method: 'POST',
    formData,
  });
  return (data.batch ?? data) as LogicIntakeBatch;
}

export async function fetchLogicIntake(batchId: string, signal?: AbortSignal): Promise<LogicIntakeBatch> {
  const data = await requestJson<Record<string, unknown>>(
    `/api/research/logic/intake/${encodeURIComponent(batchId)}`,
    { signal },
  );
  return (data.batch ?? data) as LogicIntakeBatch;
}

export interface CommitIntakePayload {
  target_theme_slug?: string | null;
  target_symbol?: string | null;
  target_name?: string | null;
  source_label?: string | null;
  source_type?: 'sellside' | 'buyside_private' | 'internal' | 'media' | 'official';
  evidence_tier?: EvidenceTier | null;
  doc_date?: string | null;
  proposed_items: IntakeProposedItem[];
  discard?: boolean;
}

const VALID_EVENT_CATS = new Set([
  'policy',
  'industry_supply',
  'earnings',
  'index_flow',
  'regulation',
  'catalyst',
]);

export async function commitLogicIntake(
  batchId: string,
  payload: CommitIntakePayload,
): Promise<{ batch?: LogicIntakeBatch; committed_refs?: Record<string, unknown> }> {
  const sanitizedItems = (payload.proposed_items || []).map((item, idx) => {
    const rawType = item.item_type || item.item_kind;
    const item_type =
      rawType === 'event_window' || rawType === 'entity_update' ? rawType : 'claim';
    const rawCat = item.event_category || item.category || 'catalyst';
    const event_category = VALID_EVENT_CATS.has(rawCat) ? rawCat : 'catalyst';
    return {
      id: item.id || `item-${idx + 1}`,
      checked: Boolean(item.checked),
      item_type,
      target_kind: item.target_kind === 'theme' ? 'theme' : 'entity',
      target_id: item.target_id || null,
      theme_node_id: item.theme_node_id || null,
      claim_kind: item.claim_kind || 'thesis',
      evidence_tier: item.evidence_tier || 'L2',
      stance: item.stance || 'neutral',
      title: item.title,
      body: item.body || '',
      verify_metric: item.verify_metric || '',
      verify_deadline: item.verify_deadline || null,
      event_date: item.event_date || null,
      event_category,
      severity: item.severity || 'medium',
      metrics_snapshot: item.metrics_snapshot || {},
      conflict_claim_ids: item.conflict_claim_ids || [],
      verdict_tier: item.verdict_tier || null,
      lifecycle_stage: item.lifecycle_stage || null,
    };
  });

  return requestJson(`/api/research/logic/intake/${encodeURIComponent(batchId)}/commit`, {
    method: 'POST',
    body: {
      proposed_items: sanitizedItems,
      target_theme_slug: payload.target_theme_slug || null,
      target_symbol: payload.target_symbol || null,
      target_name: payload.target_name || null,
      source_label: payload.source_label || null,
      source_type: payload.source_type || 'sellside',
      evidence_tier: payload.evidence_tier || null,
      doc_date: payload.doc_date || null,
      discard: Boolean(payload.discard),
    },
  });
}

export async function applyHarnessToIntake(
  batchId: string,
  payload: {
    payload?: Record<string, unknown> | null;
    markdown?: string | null;
    perspective?: string | null;
    target_entity_id?: string | null;
  },
): Promise<LogicIntakeBatch> {
  const data = await requestJson<Record<string, unknown>>(
    `/api/research/logic/intake/${encodeURIComponent(batchId)}/harness-apply`,
    {
      method: 'POST',
      body: {
        ...(payload.payload ? { payload: payload.payload } : {}),
        ...(payload.markdown ? { markdown: payload.markdown } : {}),
        ...(payload.perspective ? { perspective: payload.perspective } : {}),
        ...(payload.target_entity_id ? { target_entity_id: payload.target_entity_id } : {}),
      },
    },
  );
  return (data.batch ?? data) as LogicIntakeBatch;
}

export async function fetchLogicSources(signal?: AbortSignal): Promise<{ items: LogicSourceCredit[] }> {
  const data = await requestJson<Record<string, unknown>>('/api/research/logic/sources', { signal });
  const items = (data.items ?? data.sources ?? []) as LogicSourceCredit[];
  return { items };
}

export interface CreateEventWindowPayload {
  title: string;
  event_date: string;
  theme_slug?: string | null;
  symbol?: string | null;
  severity?: 'high' | 'medium' | 'low';
  category?: string;
  summary?: string;
}

export async function createLogicEvent(payload: CreateEventWindowPayload): Promise<LogicEventWindow> {
  const data = await requestJson<Record<string, unknown>>('/api/research/logic/events', {
    method: 'POST',
    body: payload,
  });
  return (data.event ?? data) as LogicEventWindow;
}

export async function updateLogicEvent(
  eventId: string,
  payload: Partial<CreateEventWindowPayload> & { status?: 'upcoming' | 'triggered' | 'passed' },
): Promise<LogicEventWindow> {
  const data = await requestJson<Record<string, unknown>>(
    `/api/research/logic/events/${encodeURIComponent(eventId)}`,
    { method: 'PATCH', body: payload },
  );
  return (data.event ?? data) as LogicEventWindow;
}

export function dispatchHarnessCommittee(options: {
  groupId: string;
  presetPerspectiveId: HarnessPresetId;
  prompt: string;
  statusMessage?: string;
  replacePerspectives?: boolean;
}): void {
  if (typeof window === 'undefined' || typeof CustomEvent !== 'function') return;
  window.dispatchEvent(
    new CustomEvent('rwb:harness-open', {
      detail: {
        groupId: options.groupId,
        presetPerspectiveId: options.presetPerspectiveId,
        replacePerspectives: options.replacePerspectives ?? true,
        prompt: options.prompt,
        statusMessage: options.statusMessage || '',
      },
    }),
  );
}

export function fmtSignedPct(val: number | null | undefined, digits = 2): string {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
  const n = Number(val);
  const prefix = n > 0 ? '+' : '';
  return `${prefix}${n.toFixed(digits)}%`;
}

export function fmtNumber(val: number | null | undefined, digits = 2): string {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
  return Number(val).toFixed(digits);
}

export function daysUntilDate(isoDate: string | null | undefined): number | null {
  if (!isoDate) return null;
  const normalized = /^\d{4}-\d{2}$/.test(isoDate) ? `${isoDate}-28` : isoDate;
  const target = Date.parse(`${normalized}T00:00:00Z`);
  if (!Number.isFinite(target)) return null;
  const now = new Date();
  const todayUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  return Math.round((target - todayUtc) / 86_400_000);
}
