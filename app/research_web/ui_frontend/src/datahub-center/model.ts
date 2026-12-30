/**
 * Pure domain projection, triage, comparison, quality classification, and routing diff logic
 * for the R8 Unified 8-Module DataHub Management Center.
 */

import type {
  AggregatedSyncJob,
  AuditLogEntry,
  AvailabilityStatus,
  CatalogBindingItem,
  CatalogCapabilityItem,
  CatalogResponseData,
  CatalogSourceItem,
  CorrectionRegistryEvent,
  DataHubModuleId,
  DataHubNotificationItem,
  DownstreamImpactItem,
  ImpactOverviewSummary,
  LocalStoreGapItem,
  LocalStoreStatusData,
  QualityIssueItem,
  ReportWorkflowSummaryItem,
  ResearchObjectCategoryId,
  ResearchObjectEntry,
  RoutingDiffEntry,
  RoutingPolicyRule,
  SourceCatalogEntry,
  SourceComparisonSnapshot,
  ToolsDirectoryResponseData,
  WarehouseStatusData,
} from './types';

export interface DataHubModuleMeta {
  id: DataHubModuleId;
  label: string;
  shortLabel: string;
  description: string;
}

export const DATAHUB_MODULES: ReadonlyArray<DataHubModuleMeta> = Object.freeze([
  { id: 'sources', label: '数据源', shortLabel: '数据源', description: '供应商连接、凭据就绪、限额与支持域' },
  { id: 'overview', label: '概览', shortLabel: '概览', description: '下游影响优先总览、就绪汇总与异常直达' },
  { id: 'catalog', label: '目录', shortLabel: '目录', description: '研究对象/数据来源双视角目录与多源对比' },
  { id: 'warehouse', label: '本地仓', shortLabel: '本地仓', description: '已存数据集、快照摘要与 recorded_facts 血缘' },
  { id: 'sync', label: '同步', shortLabel: '同步', description: '同步计划、最近状态、重试聚合与安全启停' },
  { id: 'quality', label: '质量', shortLabel: '质量', description: '真实错误与市场异动分诊、新鲜度及更正登记' },
  { id: 'routing', label: '路由', shortLabel: '路由', description: '按研究域配置主备选源并在保存前核对差异' },
  { id: 'audit', label: '审计', shortLabel: '审计', description: '来源变更、路由更新、拒绝访问与更正只读日志' },
]);

export const RESEARCH_OBJECT_CATEGORIES: ReadonlyArray<{
  id: ResearchObjectCategoryId;
  label: string;
  description: string;
}> = Object.freeze([
  { id: 'equities', label: '股票', description: '沪深北/港美股票行情、财务、估值、资金流与股东事件' },
  { id: 'funds', label: '基金', description: '公募基金与场内 ETF 净值、持仓、分红与份额行情' },
  { id: 'bonds', label: '债券', description: '债券行情、估值、基本档案与发债主体财务' },
  { id: 'macro', label: '宏观', description: '中美与全球宏观序列、央行指标、财经日历与配置信号' },
  { id: 'announcements', label: '公告', description: '上市公司披露公告、交易所互动易与监管事件' },
  { id: 'reports', label: '研报', description: '卖方研报、一致预期、纪要路演与深度精读' },
  { id: 'news', label: '资讯', description: '财经电报、情报雷达、全网检索与投研公众号' },
  { id: 'alternative', label: '另类与衍生品', description: '产业链图谱、量化因子、期货期权与大宗商品' },
]);

export const AVAILABILITY_LABELS: Record<AvailabilityStatus, { label: string; tone: 'success' | 'warning' | 'info' | 'neutral' }> = {
  available: { label: '可直接调用', tone: 'success' },
  credential_required: { label: '需凭据授权', tone: 'warning' },
  qa_only: { label: '仅问答可用', tone: 'info' },
  planned: { label: '规划中', tone: 'neutral' },
};

export const SCENARIO_MODE_LABELS: Record<RoutingPolicyRule['scenarioMode'], string> = {
  daily_quote: '日常行情（可自动切换）',
  general_research: '一般投研（口径优先）',
  deep_research: '深度研究（权威优先）',
  backtest_locked: '量化回测（锁定版本禁止自动换源）',
};

const FEE_RATE_LABELS: Record<string, string> = {
  free: '免费公开 · 受上游频控约束',
  account: '账号授权 · 依账号合同额度计费',
  possibly_metered: '可能按次/积分计费 · 探测前请确认额度',
  unknown: '费用/配额口径未声明（按保守策略限制）',
};

const STORAGE_LICENSE_LABELS: Record<string, string> = {
  free: '公开源：允许受质量校验后缓存/入仓（保留原始来源）',
  account: '账号授权源：受供应商协议限制，禁止跨账号复用或未授权导出',
  possibly_metered: '计费接口：仅按当次授权边界保存，导出需复核许可',
  unknown: '许可未声明：默认仅允许当次只读展示，不自动长期入库',
};

const SENSITIVE_KEY_PATTERN = /(password|secret|token|api[_-]?key|cookie|credential|private[_-]?key)/i;

export function sanitizeSecretDisplay(
  source: CatalogSourceItem,
): { authLabel: string; configKeys: string[]; secretConfigured: boolean } {
  const authMap: Record<string, string> = {
    none: '无需凭据',
    api_key: 'API Key（仅存本机凭据库）',
    account: '账号授权（仅存本机凭据库）',
    terminal: '本机终端会话',
    local: '本机只读存储',
  };
  const safeKeys = (source.config_keys || []).filter((k) => typeof k === 'string' && k.trim().length > 0);
  return {
    authLabel: authMap[source.auth_type || 'none'] || String(source.auth_type || '未知'),
    configKeys: safeKeys,
    secretConfigured: Boolean(source.secret_configured || source.readiness?.configured),
  };
}

export function redactPotentialSecrets(text: string): string {
  if (!text) return '';
  return text.replace(
    new RegExp(`(${SENSITIVE_KEY_PATTERN.source})\\s*[:=]\\s*\\S+`, 'gi'),
    '$1=[REDACTED]',
  );
}

const SHANGHAI_DT_FORMATTER = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

/**
 * Format an ISO timestamp explicitly in Asia/Shanghai (`YYYY-MM-DD HH:mm CST`).
 * Returns `--` for empty values and falls back to a safe slice if unparseable.
 */
export function formatShanghaiTimestamp(iso?: string | null): string {
  if (!iso) return '--';
  const raw = String(iso).trim();
  if (!raw) return '--';
  const ms = Date.parse(raw);
  if (!Number.isFinite(ms)) {
    return raw.replace('T', ' ').slice(0, 16);
  }
  const parts = SHANGHAI_DT_FORMATTER.formatToParts(new Date(ms));
  let year = '';
  let month = '';
  let day = '';
  let hour = '';
  let minute = '';
  for (const part of parts) {
    if (part.type === 'year') year = part.value;
    else if (part.type === 'month') month = part.value;
    else if (part.type === 'day') day = part.value;
    else if (part.type === 'hour') hour = part.value;
    else if (part.type === 'minute') minute = part.value;
  }
  if (!year || !month || !day || !hour || !minute) {
    return raw.replace('T', ' ').slice(0, 16);
  }
  const normalizedHour = hour === '24' ? '00' : hour;
  return `${year}-${month}-${day} ${normalizedHour}:${minute} CST`;
}

export function formatBytesCompact(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '--';
  if (bytes === 0) return '0 B';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

export function normalizeAvailability(raw?: string | null, callableCount?: number): AvailabilityStatus {
  if (raw === 'available' || raw === 'credential_required' || raw === 'qa_only' || raw === 'planned') {
    return raw;
  }
  if (typeof callableCount === 'number') {
    return callableCount > 0 ? 'available' : 'credential_required';
  }
  return 'planned';
}

export function mapCapabilityToResearchObject(
  capabilityId: string,
  toolId?: string,
  domainId?: string,
): ResearchObjectCategoryId {
  const cap = (capabilityId || '').toLowerCase();
  const tool = (toolId || '').toLowerCase();
  const dom = (domainId || '').toLowerCase();

  if (cap === 'fund_data' || dom === 'fund_data' || tool.includes('fund')) return 'funds';
  if (cap === 'bond_data' || dom === 'bond_data' || tool.includes('bond')) return 'bonds';
  if (cap === 'factor_macro' || dom === 'economic_data' || tool.includes('economic') || tool.includes('macro')) {
    return 'macro';
  }
  if (cap === 'search_announcements' || tool.includes('announcement')) return 'announcements';
  if (cap === 'search_research' || tool.includes('report') || tool.includes('transcript')) return 'reports';
  if (cap === 'search_news' || cap === 'search_web' || tool.includes('news') || tool.includes('intel') || tool.includes('wechat')) {
    return 'news';
  }
  if (
    cap === 'derivatives_data' ||
    cap === 'industry_alt_data' ||
    cap === 'quant_factor_data' ||
    cap === 'table_query' ||
    cap === 'database_schema' ||
    cap === 'external_data' ||
    dom === 'derivatives_data' ||
    dom === 'industry_alt_data' ||
    dom === 'quant_factor_data' ||
    dom === 'analytics_data'
  ) {
    return 'alternative';
  }
  return 'equities';
}

export function buildSourceCatalogView(
  catalog: CatalogResponseData | null | undefined,
  toolsDir: ToolsDirectoryResponseData | null | undefined,
): SourceCatalogEntry[] {
  const sources = catalog?.sources || [];
  const bindings = catalog?.bindings || [];
  const capabilitiesById = new Map<string, CatalogCapabilityItem>(
    (catalog?.capabilities || []).map((c) => [c.id, c]),
  );
  const domainNamesByCap = new Map<string, Set<string>>();
  for (const dom of toolsDir?.domains || []) {
    for (const tool of dom.tools || []) {
      const capId = tool.capability_id || dom.id;
      if (!domainNamesByCap.has(capId)) domainNamesByCap.set(capId, new Set());
      domainNamesByCap.get(capId)!.add(dom.name);
    }
  }

  return sources.map((src) => {
    const readiness = src.readiness || {};
    const srcBindings = bindings
      .filter((b) => b.source_id === src.id)
      .sort((a, b) => (a.priority ?? 99) - (b.priority ?? 99));
    const domainSet = new Set<string>();
    const caps = srcBindings.map((b) => {
      const cap = capabilitiesById.get(b.capability_id);
      const mappedDomains = domainNamesByCap.get(b.capability_id);
      if (mappedDomains) {
        for (const d of mappedDomains) domainSet.add(d);
      } else if (cap?.category) {
        domainSet.add(cap.category);
      } else {
        const objCat = RESEARCH_OBJECT_CATEGORIES.find(
          (c) => c.id === mapCapabilityToResearchObject(b.capability_id, cap?.tool_id),
        );
        if (objCat) domainSet.add(objCat.label);
      }
      return {
        id: b.capability_id,
        name: cap?.name || b.capability_id,
        datasets: b.datasets || [],
        priority: b.priority ?? 99,
        implemented: Boolean(b.implemented),
        coverage: b.coverage || (b.markets || []).join('、') || '覆盖范围未声明',
      };
    });
    const sanitized = sanitizeSecretDisplay(src);
    const feeKey = src.fee || 'unknown';
    return {
      id: src.id,
      name: src.name || src.id,
      family: src.family || 'datahub',
      sourceType: src.source_type || 'public',
      authType: src.auth_type || 'none',
      configured: Boolean(src.configured ?? readiness.configured),
      secretConfigured: sanitized.secretConfigured,
      callable: Boolean(src.callable ?? readiness.callable),
      integrationState: readiness.integration_state || (src.callable ? 'ready' : 'blocked_config'),
      health: readiness.health || src.probe_status || 'untested',
      fee: feeKey,
      rateQuotaNote: FEE_RATE_LABELS[feeKey] || FEE_RATE_LABELS.unknown,
      storageLicenseNote: STORAGE_LICENSE_LABELS[feeKey] || STORAGE_LICENSE_LABELS.unknown,
      markets: src.markets || [],
      supportedDomains: [...domainSet],
      limitations: src.limitations || [],
      configKeys: sanitized.configKeys,
      lastCheckedAt: readiness.last_checked_at || null,
      durationMs: typeof readiness.duration_ms === 'number' ? readiness.duration_ms : null,
      capabilities: caps,
    };
  });
}

export function buildResearchObjectView(
  catalog: CatalogResponseData | null | undefined,
  toolsDir: ToolsDirectoryResponseData | null | undefined,
  localStore: LocalStoreStatusData | null | undefined,
): ResearchObjectEntry[] {
  const sourcesById = new Map<string, CatalogSourceItem>((catalog?.sources || []).map((s) => [s.id, s]));
  const bindingsByCap = new Map<string, CatalogBindingItem[]>();
  for (const b of catalog?.bindings || []) {
    const arr = bindingsByCap.get(b.capability_id) || [];
    arr.push(b);
    bindingsByCap.set(b.capability_id, arr);
  }

  const watermarkBySource = new Map<string, string>();
  for (const wm of localStore?.watermarks || []) {
    if (wm.watermark_date) {
      const prev = watermarkBySource.get(wm.source);
      if (!prev || wm.watermark_date > prev) watermarkBySource.set(wm.source, wm.watermark_date);
    }
  }

  const toolAvailabilityById = new Map<string, AvailabilityStatus>();
  for (const dom of toolsDir?.domains || []) {
    for (const tool of dom.tools || []) {
      toolAvailabilityById.set(
        tool.name,
        normalizeAvailability(String(tool.availability || tool.status || dom.status || '')),
      );
    }
  }

  const grouped = new Map<ResearchObjectCategoryId, ResearchObjectEntry['items']>(
    RESEARCH_OBJECT_CATEGORIES.map((c) => [c.id, []]),
  );

  const capabilities = catalog?.capabilities || [];
  if (capabilities.length > 0) {
    for (const cap of capabilities) {
      const categoryId = mapCapabilityToResearchObject(cap.id, cap.tool_id);
      const capBindings = (bindingsByCap.get(cap.id) || []).sort(
        (a, b) => (a.priority ?? 99) - (b.priority ?? 99),
      );
      const providers = capBindings.map((b) => {
        const src = sourcesById.get(b.source_id);
        return {
          id: b.source_id,
          name: src?.name || b.source_id,
          callable: Boolean(src?.readiness?.callable ?? src?.callable),
          health: src?.readiness?.health || src?.probe_status || 'untested',
          priority: b.priority ?? 99,
        };
      });
      const latestWatermark = providers
        .map((p) => watermarkBySource.get(p.id))
        .filter((d): d is string => Boolean(d))
        .sort()
        .pop();
      const toolAvail = cap.tool_id ? toolAvailabilityById.get(cap.tool_id) : undefined;
      const availability: AvailabilityStatus =
        toolAvail || normalizeAvailability(undefined, cap.callable_source_count ?? providers.filter((p) => p.callable).length);
      grouped.get(categoryId)!.push({
        id: cap.id,
        name: cap.name,
        toolId: cap.tool_id,
        description: cap.description || '',
        availability,
        providers,
        coverage:
          capBindings
            .map((b) => b.coverage)
            .filter(Boolean)
            .slice(0, 2)
            .join('；') ||
          (cap.markets || []).join('、') ||
          '覆盖待核验',
        freshness: latestWatermark ? `本地水位 ${latestWatermark}` : '按需实时/未落盘',
        markets: cap.markets || [],
        fields: cap.fields || [],
      });
    }
  } else if (toolsDir?.domains?.length) {
    for (const dom of toolsDir.domains) {
      for (const tool of dom.tools || []) {
        const categoryId = mapCapabilityToResearchObject(tool.capability_id || dom.id, tool.name, dom.id);
        grouped.get(categoryId)!.push({
          id: tool.name,
          name: tool.title || tool.name,
          toolId: tool.name,
          description: tool.description || dom.description || '',
          availability: normalizeAvailability(String(tool.availability || tool.status || dom.status || '')),
          providers: (tool.sources || []).map((sid, idx) => ({
            id: sid,
            name: sourcesById.get(sid)?.name || sid,
            callable: Boolean(sourcesById.get(sid)?.readiness?.callable),
            health: sourcesById.get(sid)?.readiness?.health || 'untested',
            priority: idx + 1,
          })),
          coverage: (tool.markets || []).join('、') || dom.name,
          freshness: '按需查询',
          markets: tool.markets || [],
          fields: [],
        });
      }
    }
  }

  return RESEARCH_OBJECT_CATEGORIES.map((cat) => ({
    categoryId: cat.id,
    label: cat.label,
    description: cat.description,
    items: grouped.get(cat.id) || [],
  }));
}

export function buildImpactSummary(
  catalog: CatalogResponseData | null | undefined,
  localStore: LocalStoreStatusData | null | undefined,
  warehouse: WarehouseStatusData | null | undefined,
  workflows: ReportWorkflowSummaryItem[] | null | undefined,
): ImpactOverviewSummary {
  const sources = catalog?.sources || [];
  const capabilities = catalog?.capabilities || [];
  const bindings = catalog?.bindings || [];

  const totalSources = catalog?.summary?.sources ?? sources.length;
  const callableSources =
    catalog?.summary?.callable_sources ??
    sources.filter((s) => Boolean(s.readiness?.callable ?? s.callable)).length;
  const needsConfigSources =
    catalog?.summary?.needs_configuration ??
    sources.filter((s) => s.readiness?.integration_state === 'blocked_config').length;

  const degradedSources = sources.filter((s) => {
    const state = s.readiness?.integration_state || '';
    if (state === 'disabled' || s.readiness?.failure_code === 'disabled') return false;
    const h = s.readiness?.health || s.probe_status || 'untested';
    return h === 'unavailable' || h === 'degraded' || state === 'error';
  });

  const degradedIds = new Set(degradedSources.map((s) => s.id));
  const affectedItems: DownstreamImpactItem[] = [];

  // 1. Check capabilities affected by degraded/unavailable sources
  for (const cap of capabilities) {
    const capBindings = bindings.filter((b) => b.capability_id === cap.id);
    const hitDegraded = capBindings.find((b) => degradedIds.has(b.source_id));
    if (hitDegraded) {
      const noFallback = (cap.callable_source_count ?? 0) === 0;
      affectedItems.push({
        id: `cap-${cap.id}`,
        name: cap.name,
        kind: 'capability',
        affectedBySource: hitDegraded.source_id,
        severity: noFallback ? 'critical' : 'warning',
        reason: noFallback
          ? '主源异常且无可用备用源，调用将被阻断'
          : '部分绑定来源降级或不可用，将按策略尝试备用源',
        targetModule: 'catalog',
      });
    }
  }

  // 2. Check local store watermarks/datasets with failures
  for (const wm of localStore?.watermarks || []) {
    if (wm.last_status === 'failed' || wm.last_status === 'degraded' || degradedIds.has(wm.source)) {
      affectedItems.push({
        id: `sync-${wm.dataset_id}-${wm.source}`,
        name: `${wm.dataset_id} (${wm.scope_key})`,
        kind: 'sync_dataset',
        affectedBySource: wm.source,
        severity: wm.last_status === 'failed' ? 'critical' : 'warning',
        reason: wm.last_error_message || wm.last_error_code || '最近同步状态异常或源已降级',
        targetModule: 'sync',
      });
    }
  }

  // 3. Check report workflows if dependency graph is available
  let dependencyGraphState: ImpactOverviewSummary['dependencyGraphState'] = 'unknown';
  let dependencyGraphNote =
    '下游报告/策略依赖图状态：unknown（尚未加载完整报告工作流绑定或部分任务未声明显式工具依赖）。';

  if (Array.isArray(workflows) && workflows.length > 0) {
    const withTools = workflows.filter((w) => Array.isArray(w.datahub_tools) && w.datahub_tools.length > 0);
    const capToolToSources = new Map<string, Set<string>>();
    for (const cap of capabilities) {
      if (!cap.tool_id) continue;
      const sids = new Set(bindings.filter((b) => b.capability_id === cap.id).map((b) => b.source_id));
      capToolToSources.set(cap.tool_id, sids);
    }
    for (const wf of withTools) {
      const matchedSource = (wf.datahub_tools || [])
        .flatMap((t) => [...(capToolToSources.get(t) || [])])
        .find((sid) => degradedIds.has(sid));
      if (matchedSource) {
        affectedItems.push({
          id: `wf-${wf.id}`,
          name: wf.name || wf.id,
          kind: 'report_workflow',
          affectedBySource: matchedSource,
          severity: 'critical',
          reason: `报告工作流依赖来源 ${matchedSource} 当前异常`,
          targetModule: 'sources',
        });
      }
    }
    if (withTools.length === workflows.length && capabilities.length > 0) {
      dependencyGraphState = 'complete';
      dependencyGraphNote = `已核对 ${workflows.length} 个报告工作流的工具依赖与数据源状态。`;
    } else {
      dependencyGraphState = 'partial';
      dependencyGraphNote = `已核对 ${withTools.length}/${workflows.length} 个显式声明工具的报告工作流；其余任务依赖保持 unknown。`;
    }
  }

  const openGapsCount = localStore?.open_gaps_count ?? 0;
  const brokenModules: ImpactOverviewSummary['brokenModules'] = [];
  if (degradedSources.length > 0) {
    brokenModules.push({
      moduleId: 'sources',
      label: '数据源连接异常',
      count: degradedSources.length,
      severity: 'critical',
    });
  }
  if (openGapsCount > 0) {
    brokenModules.push({
      moduleId: 'quality',
      label: '待分诊数据缺口',
      count: openGapsCount,
      severity: 'warning',
    });
  }
  const failedSyncCount = (localStore?.watermarks || []).filter((w) => w.last_status === 'failed').length;
  if (failedSyncCount > 0) {
    brokenModules.push({
      moduleId: 'sync',
      label: '同步任务失败',
      count: failedSyncCount,
      severity: 'critical',
    });
  }
  if (warehouse && warehouse.configured && !warehouse.enabled) {
    brokenModules.push({
      moduleId: 'warehouse',
      label: '研究仓已配置但未启用',
      count: 1,
      severity: 'warning',
    });
  }

  return {
    dependencyGraphState,
    dependencyGraphNote,
    totalSources,
    callableSources,
    degradedOrUnavailableSources: degradedSources.length,
    needsConfigSources,
    totalCapabilities: catalog?.summary?.capabilities ?? capabilities.length,
    readyCapabilities: capabilities.filter((c) => (c.callable_source_count ?? 0) > 0).length,
    openGapsCount,
    affectedItems,
    brokenModules,
  };
}

const MARKET_ANOMALY_PATTERN = /(halt|suspend|停牌|holiday|非交易日|limit|涨跌停|delist|退市|no_trade)/i;
const METADATA_DATASET_PATTERN =
  /^(dim_|sync_|dq_|raw_originals|data_catalog|quant_factor_catalog|doc_metadata|framework_backtest|trade_decision_journal|pattern_probability_cards|event_timeline|waves_dual_level|sector_divergence_events|pattern_events_pit)|(_catalog|_metadata|_journal|_ledger|_checkpoints?|_watermarks?|_runs|_gaps)$/i;
const METADATA_CATEGORIES = new Set([
  'ops',
  'metadata',
  'system',
  'catalog',
  'dimension',
  'journal',
  'reference',
  'audit',
]);
const LOW_FREQUENCY_CADENCES = new Set([
  'weekly',
  'monthly',
  'quarterly',
  'yearly',
  'annual',
  'irregular',
  'event',
  'static',
  'on_demand',
  'adhoc',
]);
const LOW_FREQUENCY_DATASET_PATTERN =
  /(financial|fundamental|balance|income|cashflow|macro|edb|dividend|shareholder|holder|earnings|forecast|consensus|announcement|report|filing|cpi|gdp|pmi|bond|credit|fund_nav|fund_holding|etf_holding|valuation_pit|rotation|allocation|risk_metrics|cne6|quant_factor)/i;

function isSourceDisabled(src: CatalogSourceItem | undefined): boolean {
  if (!src) return false;
  const state = src.readiness?.integration_state || '';
  return state === 'disabled' || src.readiness?.failure_code === 'disabled';
}

function isSourceUnconfigured(src: CatalogSourceItem | undefined): boolean {
  if (!src) return false;
  const state = src.readiness?.integration_state || '';
  if (state === 'blocked_config' || state === 'blocked_dependency') return true;
  const configured = Boolean(src.configured ?? src.readiness?.configured);
  return !configured && Boolean(src.auth_type) && src.auth_type !== 'none';
}

export function isActionableQualityIssue(item: QualityIssueItem): boolean {
  if (typeof item.actionable === 'boolean') return item.actionable;
  return item.kind === 'true_error' || item.kind === 'freshness_lag';
}

export function countActionableQualityIssues(issues: ReadonlyArray<QualityIssueItem>): number {
  let count = 0;
  for (const item of issues) {
    if (isActionableQualityIssue(item)) count += 1;
  }
  return count;
}

export function classifyQualityIssues(
  catalog: CatalogResponseData | null | undefined,
  localStore: LocalStoreStatusData | null | undefined,
  gaps: LocalStoreGapItem[],
): QualityIssueItem[] {
  const issues: QualityIssueItem[] = [];
  const datasetMetaById = new Map((localStore?.datasets || []).map((ds) => [ds.dataset_id, ds]));
  const sourceById = new Map((catalog?.sources || []).map((src) => [src.id, src]));

  // 1. Classify recorded gaps: true errors vs market anomalies
  for (const gap of gaps) {
    const detailText = `${gap.detail || ''} ${gap.missing_date || ''}`;
    const isMarketAnomaly = MARKET_ANOMALY_PATTERN.test(detailText);
    issues.push({
      id: `gap-${gap.dataset_id}-${gap.scope_key}-${gap.missing_date}-${gap.source}`,
      kind: isMarketAnomaly ? 'market_anomaly' : 'true_error',
      severity: isMarketAnomaly ? 'info' : 'critical',
      actionable: !isMarketAnomaly,
      datasetId: gap.dataset_id,
      scopeKey: gap.scope_key,
      sourceId: gap.source,
      title: isMarketAnomaly
        ? `市场异动/非交易缺口 · ${gap.dataset_id} (${gap.missing_date})`
        : `真实数据缺口 · ${gap.dataset_id} (${gap.missing_date})`,
      detail: gap.detail || (isMarketAnomaly ? '疑似停牌或非交易日，非上游错误' : '交易日数据缺失，需核对上游并补齐'),
      detectedAt: gap.detected_at || null,
    });
  }

  // 2. Watermark errors & freshness lag (separate low-frequency / metadata / unconfigured noise)
  const nowMs = Date.now();
  const watermarks = localStore?.watermarks || [];
  const freshWildcardDatasets = new Set<string>();
  for (const wm of watermarks) {
    if (
      wm.scope_key === '*' &&
      wm.last_status !== 'failed' &&
      !wm.last_error_code &&
      wm.last_success_at
    ) {
      const parsed = Date.parse(wm.last_success_at);
      if (Number.isFinite(parsed) && nowMs - parsed <= 3 * 86400 * 1000) {
        freshWildcardDatasets.add(wm.dataset_id);
      }
    }
  }

  const seenLagDatasets = new Set<string>();
  for (const wm of watermarks) {
    const dsMeta = datasetMetaById.get(wm.dataset_id);
    const srcMeta = sourceById.get(wm.source);
    const disabledSource = isSourceDisabled(srcMeta);
    const unconfiguredSource = isSourceUnconfigured(srcMeta);

    if (wm.last_status === 'failed' || wm.last_error_code) {
      if (disabledSource || unconfiguredSource) {
        issues.push({
          id: `wm-low-${wm.dataset_id}-${wm.scope_key}-${wm.source}`,
          kind: 'low_priority',
          severity: 'info',
          actionable: false,
          categoryReason: disabledSource ? 'disabled' : 'unconfigured',
          datasetId: wm.dataset_id,
          scopeKey: wm.scope_key,
          sourceId: wm.source,
          title: `${disabledSource ? '已禁用源' : '未配置源'}跳过 · ${wm.dataset_id}`,
          detail: redactPotentialSecrets(wm.last_error_message || wm.last_error_code || '来源未配置或已禁用'),
          detectedAt: wm.last_attempt_at || wm.updated_at || null,
        });
      } else {
        issues.push({
          id: `wm-err-${wm.dataset_id}-${wm.scope_key}-${wm.source}`,
          kind: 'true_error',
          severity: 'critical',
          actionable: true,
          datasetId: wm.dataset_id,
          scopeKey: wm.scope_key,
          sourceId: wm.source,
          title: `入库失败 · ${wm.dataset_id}`,
          detail: redactPotentialSecrets(wm.last_error_message || wm.last_error_code || '同步写入失败'),
          detectedAt: wm.last_attempt_at || wm.updated_at || null,
        });
      }
    } else if (wm.last_success_at) {
      const parsed = Date.parse(wm.last_success_at);
      if (Number.isFinite(parsed) && nowMs - parsed > 3 * 86400 * 1000) {
        // Avoid spamming sub-scope lag entries when dataset-level wildcard watermark is fresh or already reported.
        if (wm.scope_key !== '*' && (freshWildcardDatasets.has(wm.dataset_id) || seenLagDatasets.has(wm.dataset_id))) {
          continue;
        }
        seenLagDatasets.add(wm.dataset_id);

        const lagDays = Math.floor((nowMs - parsed) / (86400 * 1000));
        const category = (dsMeta?.category || '').toLowerCase();
        const cadence = (dsMeta?.cadence || '').toLowerCase();
        const frequency = (dsMeta?.frequency || '').toLowerCase();
        const isMetadata =
          METADATA_CATEGORIES.has(category) || METADATA_DATASET_PATTERN.test(wm.dataset_id);
        const isLowFrequency =
          LOW_FREQUENCY_CADENCES.has(cadence) ||
          LOW_FREQUENCY_CADENCES.has(frequency) ||
          LOW_FREQUENCY_DATASET_PATTERN.test(wm.dataset_id);
        const isEmpty = typeof wm.record_count === 'number' && wm.record_count === 0;

        if (disabledSource || unconfiguredSource || isMetadata || isLowFrequency || isEmpty) {
          const categoryReason: NonNullable<QualityIssueItem['categoryReason']> = disabledSource
            ? 'disabled'
            : unconfiguredSource
              ? 'unconfigured'
              : isMetadata
                ? 'metadata'
                : isEmpty
                  ? 'empty'
                  : 'low_frequency';
          const reasonLabel =
            categoryReason === 'disabled'
              ? '已禁用源'
              : categoryReason === 'unconfigured'
                ? '未配置源'
                : categoryReason === 'metadata'
                  ? '元数据/系统表'
                  : categoryReason === 'empty'
                    ? '空表未启用'
                    : '低频数据集';
          issues.push({
            id: `wm-low-lag-${wm.dataset_id}-${wm.scope_key}-${wm.source}`,
            kind: 'low_priority',
            severity: 'info',
            actionable: false,
            categoryReason,
            datasetId: wm.dataset_id,
            scopeKey: wm.scope_key,
            sourceId: wm.source,
            title: `${reasonLabel} · ${wm.dataset_id}（${lagDays} 天未更新）`,
            detail: `最近同步：${formatShanghaiTimestamp(wm.last_success_at)}，覆盖至 ${wm.coverage_end || wm.watermark_date || '--'}（不计入告警）`,
            detectedAt: wm.last_success_at,
          });
        } else {
          issues.push({
            id: `wm-lag-${wm.dataset_id}-${wm.scope_key}-${wm.source}`,
            kind: 'freshness_lag',
            severity: 'warning',
            actionable: true,
            datasetId: wm.dataset_id,
            scopeKey: wm.scope_key,
            sourceId: wm.source,
            title: `新鲜度滞后 ${lagDays} 天 · ${wm.dataset_id}`,
            detail: `最近成功同步：${formatShanghaiTimestamp(wm.last_success_at)}，覆盖至 ${wm.coverage_end || wm.watermark_date || '--'}`,
            detectedAt: wm.last_success_at,
          });
        }
      }
    }
  }

  // 3. Degraded/unavailable sources: separate unconfigured/disabled sources from actionable true errors
  for (const src of catalog?.sources || []) {
    if (isSourceDisabled(src)) continue;
    const h = src.readiness?.health || src.probe_status;
    if (h === 'unavailable' || h === 'degraded') {
      if (isSourceUnconfigured(src)) {
        issues.push({
          id: `src-low-unconfigured-${src.id}`,
          kind: 'low_priority',
          severity: 'info',
          actionable: false,
          categoryReason: 'unconfigured',
          datasetId: 'source_connectivity',
          scopeKey: src.id,
          sourceId: src.id,
          title: `未配置数据源 · ${src.name}`,
          detail: src.readiness?.failure_code || '尚未配置凭据或依赖，不计入阻断告警',
          detectedAt: src.readiness?.last_checked_at || null,
        });
      } else {
        issues.push({
          id: `src-health-${src.id}`,
          kind: 'true_error',
          severity: h === 'unavailable' ? 'critical' : 'warning',
          actionable: true,
          datasetId: 'source_connectivity',
          scopeKey: src.id,
          sourceId: src.id,
          title: `数据源${h === 'unavailable' ? '不可用' : '降级'} · ${src.name}`,
          detail: src.readiness?.failure_code || '最近健康探测异常',
          detectedAt: src.readiness?.last_checked_at || null,
        });
      }
    }
  }

  return issues;
}

export function aggregateSyncJobs(
  localStore: LocalStoreStatusData | null | undefined,
  pausedJobs: Record<string, boolean> = {},
): AggregatedSyncJob[] {
  const datasets = localStore?.datasets || [];
  const watermarks = localStore?.watermarks || [];
  const runs = localStore?.recent_runs || [];
  const inFlightCount = localStore?.scheduler?.in_flight_tasks ?? 0;

  // Aggregate retry/failure count across recent runs cleanly
  const failedRunCount = runs.filter((r) => r.status === 'failed' || r.status === 'degraded').length;

  if (datasets.length === 0 && watermarks.length === 0) {
    return [];
  }

  const byDataset = new Map<string, LocalStoreStatusData['watermarks']>();
  for (const wm of watermarks) {
    const list = byDataset.get(wm.dataset_id) || [];
    list.push(wm);
    byDataset.set(wm.dataset_id, list);
  }

  const datasetIds = datasets.length > 0 ? datasets.map((d) => d.dataset_id) : [...byDataset.keys()];
  return datasetIds.map((dsId, index) => {
    const ds = datasets.find((d) => d.dataset_id === dsId);
    const wms = byDataset.get(dsId) || [];
    const wildcardWm = wms.find((w) => w.scope_key === '*');
    const totalRecords = wildcardWm
      ? wildcardWm.record_count || 0
      : wms.reduce((sum, w) => sum + (w.record_count || 0), 0);
    const starts = wms.map((w) => w.coverage_start).filter((x): x is string => Boolean(x)).sort();
    const ends = wms.map((w) => w.coverage_end || w.watermark_date).filter((x): x is string => Boolean(x)).sort();
    const failedWms = wms.filter((w) => w.last_status === 'failed' || w.last_error_code);
    const lastSuccess = wms
      .map((w) => w.last_success_at)
      .filter((x): x is string => Boolean(x))
      .sort()
      .pop() || null;
    const lastAttempt = wms
      .map((w) => w.last_attempt_at || w.updated_at)
      .filter((x): x is string => Boolean(x))
      .sort()
      .pop() || null;
    const status = failedWms.length > 0
      ? 'failed'
      : wms.some((w) => w.last_status === 'degraded')
        ? 'degraded'
        : wms.length > 0
          ? wms[0].last_status
          : 'idle';

    return {
      jobId: `sync-job-${dsId}`,
      datasetId: dsId,
      category: ds?.category || 'market',
      cadence: ds?.cadence || 'daily',
      defaultSource: ds?.default_source || wms[0]?.source || 'auto',
      lastStatus: status,
      lastSuccessAt: lastSuccess,
      lastAttemptAt: lastAttempt,
      coverageWindow: starts.length && ends.length ? `${starts[0]} ~ ${ends[ends.length - 1]}` : '尚未建立覆盖',
      recordCount: totalRecords,
      retryCount: failedWms.length > 0 ? Math.max(failedWms.length, failedRunCount) : 0,
      paused: Boolean(pausedJobs[dsId]),
      inFlight: inFlightCount > 0 && index === 0,
      lastErrorCode: failedWms[0]?.last_error_code || null,
    };
  });
}

export function buildDefaultRoutingPolicies(
  catalog: CatalogResponseData | null | undefined,
  toolsDir: ToolsDirectoryResponseData | null | undefined,
): RoutingPolicyRule[] {
  const bindings = catalog?.bindings || [];
  const capabilities = catalog?.capabilities || [];

  const groupedSources = new Map<ResearchObjectCategoryId, Array<{ sourceId: string; priority: number }>>();
  for (const cat of RESEARCH_OBJECT_CATEGORIES) {
    groupedSources.set(cat.id, []);
  }

  for (const b of bindings) {
    const cap = capabilities.find((c) => c.id === b.capability_id);
    const catId = mapCapabilityToResearchObject(b.capability_id, cap?.tool_id);
    groupedSources.get(catId)!.push({ sourceId: b.source_id, priority: b.priority ?? 99 });
  }

  if (bindings.length === 0 && toolsDir?.domains?.length) {
    for (const dom of toolsDir.domains) {
      const catId = mapCapabilityToResearchObject(dom.id, dom.tools?.[0]?.name, dom.id);
      for (const tool of dom.tools || []) {
        (tool.sources || []).forEach((sid, idx) => {
          groupedSources.get(catId)!.push({ sourceId: sid, priority: idx + 1 });
        });
      }
    }
  }

  const allSourceIds = (catalog?.sources || []).map((s) => s.id);

  return RESEARCH_OBJECT_CATEGORIES.map((cat) => {
    const entries = (groupedSources.get(cat.id) || []).sort((a, b) => a.priority - b.priority);
    const orderedUnique: string[] = [];
    for (const entry of entries) {
      if (!orderedUnique.includes(entry.sourceId)) orderedUnique.push(entry.sourceId);
    }
    const available = orderedUnique.length > 0 ? orderedUnique : allSourceIds.slice(0, 4);
    const primary = available[0] || 'auto';
    const fallbacks = available.slice(1);
    return {
      domainId: cat.id,
      domainName: cat.label,
      scenarioMode: cat.id === 'equities' ? 'general_research' : 'daily_quote',
      primarySourceId: primary,
      fallbackSourceIds: fallbacks,
      allowFallback: true,
      availableSourceIds: available,
      updatedAt: null,
    };
  });
}

export function computeRoutingDiff(
  currentPolicies: RoutingPolicyRule[],
  draftPolicies: RoutingPolicyRule[],
): RoutingDiffEntry[] {
  const diffs: RoutingDiffEntry[] = [];
  const currentMap = new Map(currentPolicies.map((p) => [p.domainId, p]));
  for (const draft of draftPolicies) {
    const prev = currentMap.get(draft.domainId);
    if (!prev) continue;
    if (prev.primarySourceId !== draft.primarySourceId) {
      diffs.push({
        domainId: draft.domainId,
        domainName: draft.domainName,
        field: 'primarySourceId',
        before: prev.primarySourceId,
        after: draft.primarySourceId,
      });
    }
    const prevFb = prev.fallbackSourceIds.join(' → ') || '无';
    const nextFb = draft.fallbackSourceIds.join(' → ') || '无';
    if (prevFb !== nextFb) {
      diffs.push({
        domainId: draft.domainId,
        domainName: draft.domainName,
        field: 'fallbackSourceIds',
        before: prevFb,
        after: nextFb,
      });
    }
    if (prev.allowFallback !== draft.allowFallback) {
      diffs.push({
        domainId: draft.domainId,
        domainName: draft.domainName,
        field: 'allowFallback',
        before: prev.allowFallback ? '允许备用回退' : '严格锁定主源',
        after: draft.allowFallback ? '允许备用回退' : '严格锁定主源',
      });
    }
    if (prev.scenarioMode !== draft.scenarioMode) {
      diffs.push({
        domainId: draft.domainId,
        domainName: draft.domainName,
        field: 'scenarioMode',
        before: SCENARIO_MODE_LABELS[prev.scenarioMode],
        after: SCENARIO_MODE_LABELS[draft.scenarioMode],
      });
    }
  }
  return diffs;
}

export function buildSourceComparisonSnapshots(
  selectedSourceIds: string[],
  catalog: CatalogResponseData | null | undefined,
  localStore: LocalStoreStatusData | null | undefined,
  liveSamples: Record<string, { summary: string; retrievedAt?: string | null }> = {},
): SourceComparisonSnapshot[] {
  const sourcesById = new Map((catalog?.sources || []).map((s) => [s.id, s]));
  const bindings = catalog?.bindings || [];
  const capsById = new Map((catalog?.capabilities || []).map((c) => [c.id, c]));
  const watermarks = localStore?.watermarks || [];

  return selectedSourceIds.map((sourceId) => {
    const src = sourcesById.get(sourceId);
    const srcBindings = bindings.filter((b) => b.source_id === sourceId);
    const datasets = [...new Set(srcBindings.flatMap((b) => b.datasets || []))];
    const fields = [
      ...new Set(
        srcBindings.flatMap((b) => capsById.get(b.capability_id)?.fields || []),
      ),
    ];
    const srcWatermarks = watermarks.filter((w) => w.source === sourceId);
    const coverageParts: string[] = [];
    if (src?.markets?.length) coverageParts.push(src.markets.join('、'));
    if (srcWatermarks.length > 0) {
      const starts = srcWatermarks.map((w) => w.coverage_start).filter(Boolean).sort();
      const ends = srcWatermarks.map((w) => w.coverage_end || w.watermark_date).filter(Boolean).sort();
      if (starts.length && ends.length) {
        coverageParts.push(`本地 ${starts[0]} ~ ${ends[ends.length - 1]}`);
      }
    }
    const bindingCoverage = srcBindings.map((b) => b.coverage).filter(Boolean)[0];
    if (bindingCoverage) coverageParts.push(bindingCoverage);

    const readiness = src?.readiness || {};
    const latencyParts: string[] = [];
    if (typeof readiness.duration_ms === 'number') latencyParts.push(`${readiness.duration_ms} ms`);
    if (readiness.last_checked_at) latencyParts.push(`探测 ${readiness.last_checked_at.slice(0, 16)}`);
    if (srcWatermarks[0]?.watermark_date) latencyParts.push(`水位 ${srcWatermarks[0].watermark_date}`);

    const feeKey = src?.fee || 'unknown';
    const liveSample = liveSamples[sourceId];
    const evidence = src?.execution_evidence?.[0];
    const sampleText = liveSample
      ? liveSample.summary
      : evidence
        ? `最近执行证据：${evidence.capability || 'query'} (${evidence.status || 'recorded'})`
        : '未抽样（点击「实时抽样预览」显式拉取样本，不自动消耗额度）';

    return {
      sourceId,
      sourceName: src?.name || sourceId,
      callable: Boolean(readiness.callable ?? src?.callable),
      health: readiness.health || src?.probe_status || 'untested',
      schemaSummary:
        fields.length > 0
          ? `${fields.slice(0, 6).join(', ')}${fields.length > 6 ? ` 等 ${fields.length} 字段` : ''}`
          : datasets.length > 0
            ? datasets.slice(0, 4).join('、')
            : '字段口径未声明',
      datasets,
      coverageSummary: coverageParts.join(' · ') || '覆盖范围待核验',
      latencyFreshness: latencyParts.join(' · ') || '尚未实测延迟/新鲜度',
      licenseStorage: `${FEE_RATE_LABELS[feeKey] || FEE_RATE_LABELS.unknown}；${STORAGE_LICENSE_LABELS[feeKey] || STORAGE_LICENSE_LABELS.unknown}`,
      sampleValues: sampleText,
      liveSampleNote: liveSample?.retrievedAt ? `抽样时间 ${liveSample.retrievedAt}` : undefined,
    };
  });
}

export function buildTriageNotifications(
  impact: ImpactOverviewSummary,
  qualityIssues: QualityIssueItem[],
  corrections: CorrectionRegistryEvent[],
  auditEntries: AuditLogEntry[],
): DataHubNotificationItem[] {
  const items: DataHubNotificationItem[] = [];

  // Critical: blocking outages / true errors / affected critical downstream
  for (const item of impact.affectedItems.filter((a) => a.severity === 'critical').slice(0, 4)) {
    items.push({
      id: `notif-crit-${item.id}`,
      severity: 'critical',
      title: `阻断影响：${item.name}`,
      detail: item.reason,
      sourceLabel: item.affectedBySource,
      targetModule: item.targetModule,
      actionLabel: '定位修复',
    });
  }

  for (const issue of qualityIssues.filter((q) => q.kind === 'true_error' && q.severity === 'critical').slice(0, 3)) {
    items.push({
      id: `notif-err-${issue.id}`,
      severity: 'critical',
      title: issue.title,
      detail: issue.detail,
      sourceLabel: issue.sourceId,
      timestamp: issue.detectedAt,
      targetModule: 'quality',
      actionLabel: '查看质量分诊',
    });
  }

  // Actionable: sources needing config, freshness lag, or pending correction verification
  if (impact.needsConfigSources > 0) {
    items.push({
      id: 'notif-act-config',
      severity: 'actionable',
      title: `${impact.needsConfigSources} 个数据源待配置凭据`,
      detail: '需由用户在本机设置页配置或授权后方可参与自动选源。',
      targetModule: 'sources',
      actionLabel: '前往配置',
    });
  }

  for (const lag of qualityIssues.filter((q) => q.kind === 'freshness_lag').slice(0, 2)) {
    items.push({
      id: `notif-lag-${lag.id}`,
      severity: 'actionable',
      title: lag.title,
      detail: lag.detail,
      sourceLabel: lag.sourceId,
      timestamp: lag.detectedAt,
      targetModule: 'sync',
      actionLabel: '检查同步任务',
    });
  }

  // Informational: dependency graph status, market anomalies, matched corrections
  if (impact.dependencyGraphState !== 'complete') {
    items.push({
      id: 'notif-info-depgraph',
      severity: 'informational',
      title: `下游依赖图：${impact.dependencyGraphState}`,
      detail: impact.dependencyGraphNote,
      targetModule: 'overview',
    });
  }

  for (const anom of qualityIssues.filter((q) => q.kind === 'market_anomaly').slice(0, 2)) {
    items.push({
      id: `notif-anom-${anom.id}`,
      severity: 'informational',
      title: anom.title,
      detail: anom.detail,
      sourceLabel: anom.sourceId,
      timestamp: anom.detectedAt,
      targetModule: 'quality',
    });
  }

  // History: completed audit events & archived corrections
  for (const entry of auditEntries.slice(0, 4)) {
    items.push({
      id: `notif-hist-${entry.id}`,
      severity: 'history',
      title: `${entry.target} · ${entry.outcome === 'denied' ? '已拒绝' : '已记录'}`,
      detail: entry.detail,
      sourceLabel: entry.channel === 'nl_fingpt' ? 'FinGPT 自然语言' : '管理中心 UI',
      timestamp: entry.timestamp,
      targetModule: 'audit',
    });
  }

  for (const corr of corrections.filter((c) => c.status === 'withdrawn' || c.status === 'matched').slice(0, 2)) {
    items.push({
      id: `notif-corr-${corr.correction_id}`,
      severity: corr.status === 'matched' ? 'actionable' : 'history',
      title: `更正登记 ${corr.correction_id} (${corr.status})`,
      detail: corr.summary,
      sourceLabel: corr.dataset_key,
      timestamp: corr.visible_at || corr.recorded_at || null,
      targetModule: 'quality',
    });
  }

  return items;
}
