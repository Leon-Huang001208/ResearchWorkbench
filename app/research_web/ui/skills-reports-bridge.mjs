import { capabilityUseEligibility } from './capabilities.mjs';
import {
  collectCapabilityWorkspaceEntries,
  filterCapabilityWorkspaceEntries,
} from './capability-workspace.mjs';
import { ensureStepKeys } from './capability-editor.mjs';
import { filterDataCatalog } from './data-catalog.mjs';
import { packageSupport } from './mcp-marketplace.mjs';
import { reportRunStatus } from './report-workspace.mjs';
import {
  canUseReportWorkflows,
  weeklyManualRunAccepted,
  weeklyScheduleDefaults,
} from './weekly-production.mjs';

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function safeText(value, fallback = '') {
  return value == null ? fallback : String(value);
}

const VALID_KINDS = new Set(['skill', 'connector', 'plugin', 'method', 'workflow', 'tool', 'data']);
const VALID_VIEWS = new Set(['library', 'mine', 'plans', 'connections', 'market']);
const SUBVIEWS = {
  skill: new Set(['library', 'mine', 'plans']),
  connector: new Set(['library', 'connections', 'market']),
  plugin: new Set(['library']),
};

function primaryKind(kind) {
  if (kind === 'method' || kind === 'workflow') return 'skill';
  if (kind === 'tool' || kind === 'data') return 'connector';
  return kind === 'connector' || kind === 'plugin' ? kind : 'skill';
}

function connectionStateLabel(source) {
  if (source?.callable === true) return '可调用';
  if (source?.integration_completed !== true) return '尚未适配';
  if (
    source?.configured !== true &&
    !['none', 'local', 'terminal'].includes(source?.auth_type || source?.auth_kind)
  ) {
    return '待配置';
  }
  return '待检测';
}

function runStatusLabel(status) {
  return (
    {
      queued: '排队中',
      preparing_data: '准备资料',
      blocked_data: '数据阻塞',
      blocked_approval: '等待审批',
      running: 'Claw 执行中',
      validating: '校验交付',
      completed: '已完成',
      delivery_incomplete: '交付不完整',
      failed: '失败',
      cancelled: '已取消',
      skipped_overlap: '重叠跳过',
    }[status] ||
    safeText(status) ||
    '尚未运行'
  );
}

function formatDateTime(value) {
  if (!value) return '未安排';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

function mapCapabilityEntry(item) {
  const raw = item.raw || item;
  return {
    id: safeText(item.id),
    kind: VALID_KINDS.has(item.kind) ? item.kind : 'skill',
    name: safeText(item.name || item.id),
    description: safeText(item.description || ''),
    category: safeText(item.category || '未分类'),
    instituteGroup: safeText(item.instituteGroup || raw.institute_group || ''),
    instituteGroupLabel: safeText(item.instituteGroupLabel || raw.institute_group_label || ''),
    instituteDivision: safeText(item.instituteDivision || raw.institute_division || ''),
    skillScope: raw.skill_scope === 'dedicated' ? 'dedicated' : raw.skill_scope === 'shared' ? 'shared' : undefined,
    skillScopeLabel: safeText(item.skillScopeLabel || raw.skill_scope_label || ''),
    source: safeText(item.source || '内置'),
    sourceKey: item.sourceKey === 'mine' ? 'mine' : 'builtin',
    status: safeText(item.status || 'disabled'),
    statusLabel: safeText(item.statusLabel || ''),
    available: Boolean(item.available),
    version: item.version ?? null,
    formats: asArray(item.formats).map((f) => safeText(f)),
    scenarios: asArray(item.scenarios).map((s) => safeText(s)),
    inputs: asArray(item.inputs).map((input) => ({
      name: input?.name ? safeText(input.name) : undefined,
      label: input?.label ? safeText(input.label) : undefined,
      type: input?.type ? safeText(input.type) : undefined,
      required: Boolean(input?.required),
    })),
    tools: asArray(item.tools).map((t) => safeText(t)),
    dependencies: asArray(item.dependencies).map((d) => safeText(d)),
    linkedCapabilities: asArray(item.linkedCapabilities).map((link) => ({
      id: safeText(link?.id),
      name: safeText(link?.name),
      source: link?.source === 'required' ? 'required' : 'recommended',
    })),
    reason: item.reason ? safeText(item.reason) : undefined,
    toolId: item.raw?.tool_id ? safeText(item.raw.tool_id) : undefined,
  };
}

function mapPreviewFromCapability(detail, capabilities = [], extra = {}) {
  const { available, reason, statusLabel } = capabilityUseEligibility(detail);
  const linked =
    detail.kind === 'method'
      ? asArray(capabilities)
          .filter((cap) => ['skill', 'workflow'].includes(cap?.kind))
          .flatMap((cap) => {
            const policy = cap?.metadata?.method_policy || {};
            if (asArray(policy.required).includes(detail.id)) {
              return [{ id: safeText(cap.id), name: safeText(cap.name), source: 'required' }];
            }
            if (asArray(policy.recommended).includes(detail.id)) {
              return [{ id: safeText(cap.id), name: safeText(cap.name), source: 'recommended' }];
            }
            return [];
          })
      : [];
  return {
    id: safeText(detail.id),
    kind: VALID_KINDS.has(detail.kind) ? detail.kind : 'skill',
    name: safeText(detail.name || detail.id),
    description: safeText(detail.description || ''),
    category: safeText(detail.category || '未分类'),
    instituteGroup: safeText(detail.institute_group || detail.instituteGroup || ''),
    instituteGroupLabel: safeText(detail.institute_group_label || detail.instituteGroupLabel || ''),
    instituteDivision: safeText(detail.institute_division || detail.instituteDivision || ''),
    skillScope: detail.skill_scope === 'dedicated' ? 'dedicated' : detail.skill_scope === 'shared' ? 'shared' : undefined,
    skillScopeLabel: safeText(detail.skill_scope_label || detail.skillScopeLabel || ''),
    source: detail.builtin ? '内置' : '我的',
    sourceKey: detail.builtin ? 'builtin' : 'mine',
    status: safeText(detail.status || (available ? 'enabled' : 'disabled')),
    statusLabel: safeText(statusLabel),
    available: Boolean(available),
    version: detail.version ?? null,
    formats: asArray(detail.metadata?.default_formats).map((f) => safeText(f)),
    scenarios: asArray(detail.metadata?.scenarios).map((s) => safeText(s)),
    inputs: asArray(detail.metadata?.inputs).map((input) => ({
      name: input?.name ? safeText(input.name) : undefined,
      label: input?.label ? safeText(input.label) : undefined,
      type: input?.type ? safeText(input.type) : undefined,
      required: Boolean(input?.required),
    })),
    tools: asArray(detail.metadata?.required_tools).map((t) => safeText(t)),
    dependencies: asArray(detail.metadata?.dependencies).map((d) => safeText(d)),
    linkedCapabilities: linked,
    reason: reason ? safeText(reason) : undefined,
    instructions: safeText(detail.draft?.instructions || detail.instructions || ''),
    builtin: Boolean(detail.builtin),
    enabled: Boolean(detail.enabled),
    hasDraft: Boolean(detail.has_draft),
    checksValid: Boolean(detail.checks?.valid),
    checksStatus: safeText(detail.checks?.status || ''),
    checksIssues: asArray(detail.checks?.issues).map((iss) => ({
      code: safeText(iss?.code),
      message: safeText(iss?.message),
      path: iss?.path ? safeText(iss.path) : undefined,
    })),
    versions: asArray(extra.versions).map((v) => ({
      version: Number(v?.version || 0),
      current: Boolean(v?.current),
    })),
    versionDetail: extra.versionDetail || null,
  };
}

function mapToolPreview(tool) {
  const available = tool?.selectable === true;
  const auth = asArray(tool?.conditions).join('；') || tool?.approval || '未声明授权条件';
  return {
    id: safeText(tool.id),
    kind: 'tool',
    name: safeText(tool.name || tool.id),
    description: safeText(tool.description || ''),
    category: safeText(tool.category || '研究工具'),
    source: safeText(tool.source || '本机工具目录'),
    sourceKey: 'builtin',
    status: available ? 'callable' : 'internal',
    statusLabel: available ? '可加入草稿' : 'Agent 内部控制',
    available,
    version: tool.version ?? null,
    formats: [],
    scenarios: asArray(tool.conditions).map((c) => safeText(c)),
    inputs: [],
    tools: [],
    dependencies: [],
    reason: available
      ? `授权条件：${auth}`
      : `授权条件：${auth}；该工具由 Agent 内部控制，不能单独加入研究草稿`,
  };
}

function mapDataCapabilityPreview(item) {
  const available = Number(item?.callable_source_count) > 0 && Boolean(item?.tool_id);
  return {
    id: safeText(item.id),
    kind: 'data',
    name: safeText(item.name || item.id),
    description: safeText(item.description || ''),
    category: safeText(item.category || '数据'),
    source: `${Number(item.source_count) || 0} 个候选来源`,
    sourceKey: 'builtin',
    status: available ? 'callable' : 'unavailable',
    statusLabel: available ? '当前可调用' : '暂无可调用来源',
    available,
    version: null,
    formats: [],
    scenarios: asArray(item.markets).map((m) => safeText(m)),
    inputs: asArray(item.parameters).map((p) => ({
      name: p?.name ? safeText(p.name) : undefined,
      label: p?.label ? safeText(p.label) : undefined,
      type: p?.type ? safeText(p.type) : undefined,
      required: Boolean(p?.required),
    })),
    tools: item.tool_id ? [safeText(item.tool_id)] : [],
    dependencies: [],
    reason: available ? undefined : '没有完成适配且满足配置的来源',
    toolId: item.tool_id ? safeText(item.tool_id) : undefined,
  };
}

function formatBytes(value) {
  const size = Number(value);
  return Number.isSafeInteger(size) && size >= 0 ? `${size.toLocaleString('en-US')} B` : '未声明';
}

function buildMCPServerDialogModel(mcp = {}, currentSessionId = null) {
  const item = mcp?.detail;
  if (!item) return null;
  const installation = mcp.installation || {};
  const support = packageSupport(item.packages);
  const remoteSupported = asArray(item.remotes).some((r) => r?.type === 'streamable-http');
  const supportReason =
    remoteSupported && !support.artifactVerified
      ? '客户端支持此 Streamable HTTP 远程目标；连接前仍需核对端点与授权。'
      : !support.clientSupported
        ? `客户端暂不支持此包类型${support.unsupported.length ? `：${support.unsupported.join('、')}` : '：没有受支持的包声明'}`
        : support.artifactVerified
          ? '客户端支持此包类型；存在已审查的固定安装目标。'
          : '客户端支持此包类型，但没有可安装的不可变目标。';

  const packageFacts = asArray(item.packages).map((pkg) => {
    const k = pkg?.registryType || pkg?.registry_type || 'unknown';
    const id = pkg?.identifier || '未声明制品';
    const v = pkg?.version || pkg?.fileSha256 || pkg?.file_sha256 || '未声明版本';
    return `${k} · ${id} · ${v}`;
  });
  const remoteFacts = asArray(item.remotes).map(
    (r) => `${r?.type || 'remote'} · ${r?.url || '未声明地址'}`,
  );
  const repository =
    typeof item.repository === 'object'
      ? item.repository?.url || item.repository?.source
      : item.repository;

  const targets = [
    ...asArray(item.packages).flatMap((pkg, index) => {
      if (
        pkg?.package_type_supported !== true ||
        pkg?.immutable_reference !== true ||
        pkg?.transport_type !== 'stdio'
      ) {
        return [];
      }
      return [
        {
          value: `package:${index}`,
          kind: 'local',
          title: `本地 ${safeText(pkg.registry_type || pkg.registryType || 'stdio')}`,
          subtitle: `${safeText(pkg.identifier)} @ ${safeText(pkg.version)}`,
          disabled: mcp.runtimeAvailable === false || Boolean(installation.busy) || Boolean(installation.preview),
        },
      ];
    }),
    ...asArray(item.remotes).flatMap((remote, index) => {
      if (remote?.type !== 'streamable-http') return [];
      return [
        {
          value: `remote:${index}`,
          kind: 'remote',
          title: '远程 Streamable HTTP',
          subtitle: safeText(remote.url || '未声明地址'),
          disabled: mcp.runtimeAvailable === false || Boolean(installation.busy) || Boolean(installation.preview),
        },
      ];
    }),
  ];

  const plan = installation.preview;
  let preview = null;
  if (plan) {
    const pkgIdxMatch = /^package:(\d+)$/.exec(installation.target || '');
    const declarations = pkgIdxMatch
      ? asArray(item.packages?.[Number(pkgIdxMatch[1])]?.environment_variables)
      : [];
    preview = {
      targetKind: plan.target_kind === 'remote' ? 'remote' : 'local',
      source: safeText(plan.target_kind === 'local' ? plan.package_source : plan.endpoint),
      version: safeText(plan.package_version || plan.server_version || item.version),
      summarySha256: safeText(plan.summary_sha256 || ''),
      argv: asArray(plan.argv).map((v) => safeText(v)),
      installArgv: asArray(plan.install_argv).map((v) => safeText(v)),
      artifacts: asArray(plan.artifacts).map((art) => ({
        name: safeText(art?.name || ''),
        filename: art?.filename ? safeText(art.filename) : undefined,
        version: art?.version ? safeText(art.version) : undefined,
        sha256: art?.sha256 ? safeText(art.sha256) : undefined,
        integrity: art?.integrity ? safeText(art.integrity) : undefined,
        sizeLabel: formatBytes(art?.size_bytes),
      })),
      environmentVars: asArray(plan.environment_names).map((envName) => {
        const decl = declarations.find((d) => d?.name === envName) || {};
        return {
          name: safeText(envName),
          description: decl.description ? safeText(decl.description) : undefined,
          isSecret: decl.is_secret === true,
        };
      }),
    };
  }

  const tools = asArray(installation.capabilities?.tools).map((t) => ({
    name: safeText(t?.name || ''),
    description: t?.description ? safeText(t.description) : undefined,
    schemaSha256: t?.schema_sha256 ? safeText(t.schema_sha256) : undefined,
    riskTier: ['read_only', 'private_data', 'external_write_high_risk'].includes(t?.risk_tier)
      ? t.risk_tier
      : 'external_write_high_risk',
    allowUnattended: t?.allow_unattended === true,
    authorized: t?.authorized === true,
  }));

  const installStatus = installation.installStatus === 'installed' ? 'installed' : 'not_installed';
  const probeStatus =
    installation.probeStatus === 'ready'
      ? 'ready'
      : installation.probeStatus === 'failed'
        ? 'failed'
        : 'not_run';
  const enableStatus = installation.enableStatus === 'enabled' ? 'enabled' : 'disabled';
  const authorizationStatus =
    installation.authorizationStatus === 'authorized' ? 'authorized' : 'not_authorized';

  const isRemote = Boolean(
    installation.record?.plan?.target_kind === 'remote' ||
      String(installation.target || '').startsWith('remote:') ||
      installation.preview?.target_kind === 'remote',
  );
  const firstRemoteTarget = targets.find((t) => t.kind === 'remote')?.value;
  const resolvedSelectedTarget = installation.target
    ? safeText(installation.target)
    : isRemote && firstRemoteTarget
      ? firstRemoteTarget
      : undefined;

  return {
    registryId: safeText(item.registry_id || ''),
    name: safeText(item.name || ''),
    title: item.title ? safeText(item.title) : undefined,
    version: safeText(item.version || ''),
    status: safeText(item.status || 'unknown'),
    isLatest: item.is_latest === true,
    stale: item.stale === true,
    failureCode: item.failure_code ? safeText(item.failure_code) : undefined,
    description: item.description ? safeText(item.description) : undefined,
    repository: repository ? safeText(repository) : undefined,
    packageFacts,
    remoteFacts,
    supportReason,
    runtimeAvailable: mcp.runtimeAvailable ?? undefined,
    installStatus,
    probeStatus,
    enableStatus,
    authorizationStatus,
    installationId: installation.installationId ? safeText(installation.installationId) : undefined,
    selectedTarget: resolvedSelectedTarget,
    isRemote,
    installType: isRemote ? 'remote' : 'local',
    targets,
    busy: installation.busy ? safeText(installation.busy) : undefined,
    error: installation.error ? safeText(installation.error) : undefined,
    preview,
    tools,
    canAuthorizeSession: enableStatus === 'enabled' && Boolean(currentSessionId),
  };
}

function buildEditorDraftModel(editor, id = '', announcement = '') {
  if (!editor) return null;
  const meta = editor.metadata || {};
  const policy = meta.method_policy || {};
  const reviewedSet = new Set(asArray(editor.reviewed_scripts));
  return {
    id: id ? safeText(id) : undefined,
    kind: editor.kind === 'workflow' ? 'workflow' : 'skill',
    name: safeText(meta.name || ''),
    slug: safeText(meta.slug || ''),
    category: safeText(meta.category || ''),
    description: safeText(meta.description || ''),
    scenariosText: asArray(meta.scenarios).join('\n'),
    dependenciesText: asArray(meta.dependencies).join('\n'),
    methodRequiredText: asArray(policy.required).join('\n'),
    methodRecommendedText: asArray(policy.recommended).join('\n'),
    methodExcludedText: asArray(policy.excluded).join('\n'),
    defaultFormats: asArray(meta.default_formats).map((f) => safeText(f)),
    requiredTools: asArray(meta.required_tools).map((t) => safeText(t)),
    instructions: safeText(editor.instructions || ''),
    inputs: asArray(meta.inputs).map((input) => ({
      name: safeText(input?.name || ''),
      label: safeText(input?.label || ''),
      type: safeText(input?.type || 'text'),
      required: Boolean(input?.required),
    })),
    steps: ensureStepKeys(editor.steps).map((step) => ({
      clientKey: safeText(step.client_key),
      type: safeText(step.type || '分析'),
      title: safeText(step.title || ''),
      instruction: safeText(step.instruction || ''),
      skillId: safeText(step.skill_id || ''),
      tools: asArray(step.tools).map((t) => safeText(t)),
    })),
    files: asArray(editor.files).map((file) => ({
      path: safeText(file?.path || ''),
      content: typeof file?.content === 'string' ? file.content : undefined,
      sha256: file?.sha256 ? safeText(file.sha256) : undefined,
      reviewed: Boolean(file?.sha256 && reviewedSet.has(file.sha256)),
    })),
    announcement: announcement ? safeText(announcement) : undefined,
  };
}

export function skillsWorkspaceModel({
  route = {},
  state = {},
  catalog = {},
  capabilityWorkspace = null,
  capabilityState = null,
  pluginState = null,
  mcpState = null,
  automationState = null,
  dataCatalogState = null,
  notices = [],
  callbacks = {},
} = {}) {
  const cap = { ...(capabilityState || {}), ...(capabilityWorkspace || {}) };
  const routeMode =
    route?.page === 'automations' ||
    route?.routeMode === 'automations' ||
    String(route?.raw || '').startsWith('#/automations')
      ? 'automations'
      : 'skills';

  const routeKind = route?.capabilityContext || route?.capabilityKind || '';
  const capKind = cap.context || cap.kindFilter || '';
  const rawKind = routeKind || capKind || 'skill';
  const kind = VALID_KINDS.has(rawKind) ? rawKind : 'skill';
  const baseKind = primaryKind(kind);

  const requestedView =
    routeMode === 'automations'
      ? 'plans'
      : route?.capabilityView || cap.view || 'library';
  const allowedViews = SUBVIEWS[baseKind] || SUBVIEWS.skill;
  const view =
    VALID_VIEWS.has(requestedView) && allowedViews.has(requestedView)
      ? requestedView
      : 'library';

  const context = safeText(
    route?.capabilityContext ||
      (route?.capabilityKind
        ? primaryKind(cap.context) === primaryKind(route.capabilityKind)
          ? cap.context
          : ''
        : cap.context) ||
      (kind !== baseKind ? kind : ''),
  );
  const rawCapabilities = asArray(catalog?.capabilities).filter(
    (item) => !item?.metadata?.report_workflow && item?.catalog_visibility !== 'internal',
  );
  const rawTools = asArray(catalog?.tools);
  const dcRaw = dataCatalogState || catalog?.dataCatalog || {};
  const allEntries = collectCapabilityWorkspaceEntries({
    capabilities: rawCapabilities,
    tools: rawTools,
    dataCatalog: dcRaw,
  });

  const filters = {
    source: safeText(cap.source || route?.capabilitySource || 'all'),
    group: safeText(cap.group || route?.capabilityGroup || 'all'),
    category: safeText(cap.category || ''),
    status: safeText(cap.status || 'all'),
    query: safeText(cap.query || ''),
    dataView:
      cap.dataView === 'sources' || cap.dataView === 'capabilities'
        ? cap.dataView
        : context === 'data' && view === 'library'
          ? 'capabilities'
          : 'sources',
    dataMarket: safeText(cap.dataMarket || ''),
    dataStatus: safeText(cap.dataStatus || ''),
    dataAuth: safeText(cap.dataAuth || ''),
  };

  const scopedEntries = allEntries.filter((entry) => primaryKind(entry.kind) === baseKind);
  const categories = [...new Set(scopedEntries.map((item) => item.category).filter(Boolean))].sort(
    (a, b) => a.localeCompare(b, 'zh-CN'),
  );
  const filteredEntries = filterCapabilityWorkspaceEntries(allEntries, {
    view,
    kind: context || baseKind,
    source: filters.source,
    category: filters.category,
    status: filters.status,
    query: filters.query,
  }).map(mapCapabilityEntry);
  const catalogEntries = filterCapabilityWorkspaceEntries(allEntries, {
    view: 'library',
    kind: context || baseKind,
    source: 'all',
    category: filters.category,
    status: filters.status,
    query: filters.query,
  }).map(mapCapabilityEntry);

  const dcCapabilities = asArray(dcRaw.capabilities).map((item) => ({
    id: safeText(item.id),
    name: safeText(item.name || item.id),
    category: safeText(item.category || '数据'),
    description: safeText(item.description || ''),
    toolId: safeText(item.tool_id || ''),
    sourceCount: Number(item.source_count || 0),
    callableSourceCount: Number(item.callable_source_count || 0),
    fields: asArray(item.fields).map((f) => safeText(f)),
    markets: asArray(item.markets).map((m) => safeText(m)),
  }));
  const dcSources = asArray(dcRaw.sources).map((src) => {
    const r = src?.readiness || {};
    return {
      id: safeText(src.id),
      name: safeText(src.name || src.id),
      family: safeText(src.family || ''),
      sourceType: safeText(src.source_type || ''),
      description: safeText(src.description || ''),
      authType: safeText(src.auth_type || 'none'),
      markets: asArray(src.markets).map((m) => safeText(m)),
      fee: src.fee ? safeText(src.fee) : undefined,
      integrationState: safeText(r.integration_state || 'disabled'),
      health: safeText(r.health || 'untested'),
      callable: r.callable === true,
      codeExists: Boolean(r.code_exists),
      integrationCompleted: Boolean(r.integration_completed),
      configured: Boolean(r.configured),
      allowed: Boolean(r.allowed),
    };
  });
  const dcSummary = dcRaw.summary || {};
  const dcCategories = [
    ...new Set(dcCapabilities.map((item) => item.category).filter(Boolean)),
  ].sort((a, b) => a.localeCompare(b, 'zh-CN'));
  const dcMarkets = [
    ...new Set(
      (filters.dataView === 'sources' ? dcSources : dcCapabilities).flatMap((item) => item.markets),
    ),
  ].sort((a, b) => a.localeCompare(b, 'zh-CN'));

  const dataCatalog = {
    summary: {
      capabilities: Number(dcSummary.capabilities ?? dcCapabilities.length),
      sources: Number(dcSummary.sources ?? dcSources.length),
      callableSources: Number(
        dcSummary.callable_sources ?? dcSources.filter((s) => s.callable).length,
      ),
      needsConfiguration: Number(dcSummary.needs_configuration ?? 0),
      unavailable: Number(dcSummary.unavailable ?? 0),
    },
    capabilities: filterDataCatalog(
      { capabilities: dcCapabilities, sources: asArray(dcRaw.sources) },
      {
        view: 'capabilities',
        query: filters.query,
        category: filters.category,
        market: filters.dataMarket,
        status: filters.dataStatus,
        auth: filters.dataAuth,
      },
    ).map((item) => ({
      id: safeText(item.id),
      name: safeText(item.name),
      category: safeText(item.category),
      description: safeText(item.description),
      toolId: safeText(item.toolId ?? item.tool_id ?? ''),
      sourceCount: Number(item.sourceCount ?? item.source_count ?? 0),
      callableSourceCount: Number(item.callableSourceCount ?? item.callable_source_count ?? 0),
      fields: asArray(item.fields).map((f) => safeText(f)),
      markets: asArray(item.markets).map((m) => safeText(m)),
    })),
    sources: filterDataCatalog(
      { capabilities: dcCapabilities, sources: asArray(dcRaw.sources) },
      {
        view: 'sources',
        query: filters.query,
        category: filters.category,
        market: filters.dataMarket,
        status: filters.dataStatus,
        auth: filters.dataAuth,
      },
    ).map((src) => {
      const r = src?.readiness || {};
      return {
        id: safeText(src.id),
        name: safeText(src.name || src.id),
        family: safeText(src.family || ''),
        sourceType: safeText(src.source_type || ''),
        description: safeText(src.description || ''),
        authType: safeText(src.auth_type || 'none'),
        markets: asArray(src.markets).map((m) => safeText(m)),
        fee: src.fee ? safeText(src.fee) : undefined,
        integrationState: safeText(r.integration_state || 'disabled'),
        health: safeText(r.health || 'untested'),
        callable: r.callable === true,
        codeExists: Boolean(r.code_exists),
        integrationCompleted: Boolean(r.integration_completed),
        configured: Boolean(r.configured),
        allowed: Boolean(r.allowed),
      };
    }),
    categories: dcCategories,
    markets: dcMarkets,
  };

  const connections = asArray(catalog?.connections?.sources)
    .filter((s) => s?.group === 'local')
    .map((source) => ({
      id: safeText(source.id),
      name: safeText(source.name || source.label || source.id),
      description: source.description ? safeText(source.description) : undefined,
      statusLabel: connectionStateLabel(source),
      live: source.callable === true,
      tools: asArray(source.tools || source.tool_ids).map((tool) => ({
        id: safeText(typeof tool === 'string' ? tool : tool?.id),
        name: safeText(typeof tool === 'string' ? tool : tool?.name || tool?.id),
      })),
    }));

  const probeLabels = {
    healthy: '健康',
    checking: '检测中',
    degraded: '降级',
    unavailable: '不可用',
    untested: '未检测',
  };
  const probe = cap.probe
    ? {
        sourceId: safeText(cap.probe.source_id || cap.probe.sourceId || ''),
        health: safeText(cap.probe.health || cap.probe.status || 'untested'),
        healthLabel:
          probeLabels[cap.probe.health || cap.probe.status] ||
          safeText(cap.probe.health || cap.probe.status || '未检测'),
        durationMs: cap.probe.duration_ms ?? cap.probe.durationMs ?? null,
        failureCode: cap.probe.failure_code ? safeText(cap.probe.failure_code) : undefined,
      }
    : null;

  const rawRuns = asArray(catalog?.automationRuns);
  const runById = new Map(rawRuns.map((r) => [r?.id, r]));
  const automations = asArray(catalog?.automations).map((item) => {
    const run = runById.get(item?.last_run_id);
    return {
      id: safeText(item.id),
      name: safeText(item.name || item.id),
      enabled: Boolean(item.enabled),
      targetKind: safeText(item.target?.kind || 'AUTOMATION'),
      targetId: safeText(item.target?.id || ''),
      targetVersion: item.target?.version ?? null,
      nextRunAt: item.next_run_at ? formatDateTime(item.next_run_at) : undefined,
      lastRunId: item.last_run_id ? safeText(item.last_run_id) : undefined,
      researchStatusLabel: runStatusLabel(run?.research_status),
      deliveryStatus: safeText(run?.delivery_status || '尚未交付'),
      scheduleLabel: item.schedule?.kind ? safeText(item.schedule.kind) : undefined,
    };
  });

  const automationRuns = rawRuns.slice(0, 12).map((run) => ({
    id: safeText(run.id),
    automationId: run.automation_id ? safeText(run.automation_id) : undefined,
    name: run.name ? safeText(run.name) : undefined,
    researchStatus: safeText(run.research_status || ''),
    researchStatusLabel: runStatusLabel(run.research_status),
    deliveryStatus: run.delivery_status ? safeText(run.delivery_status) : undefined,
    scheduledAt: formatDateTime(run.scheduled_for || (run.created_at ? run.created_at * 1000 : '')),
    retryable: ['failed', 'interrupted', 'blocked_version'].includes(run.research_status),
  }));

  const rawReportWorkflows = asArray(catalog?.reportWorkflows);
  const reportWorkflows = rawReportWorkflows.map((w) => ({
    id: safeText(w.id),
    name: safeText(w.name || w.id),
    currentVersion: Number.isInteger(w.current_version) ? w.current_version : undefined,
    nextRunAt: w.next_run_at ? formatDateTime(w.next_run_at) : undefined,
  }));

  const automationTargets = [
    ...rawCapabilities
      .filter((item) => ['skill', 'workflow'].includes(item?.kind) && item.enabled && item.version)
      .map((item) => ({
        value: `${item.kind}|${item.id}|${item.version}`,
        label: `${safeText(item.name)} · v${safeText(item.version)}`,
      })),
    ...rawReportWorkflows
      .filter((item) => item?.status === 'enabled' && item?.current_version)
      .map((item) => ({
        value: `report_workflow|${item.id}|${item.current_version}`,
        label: `${safeText(item.name)} · v${safeText(item.current_version)}`,
      })),
  ];

  const deliveryChannels = asArray(catalog?.deliveryChannels).map((c) => ({
    id: safeText(c.id),
    name: safeText(c.name || c.id),
    kind: safeText(c.kind || 'webhook'),
    enabled: Boolean(c.enabled),
  }));

  const mcp = mcpState || {};
  const mcpRegistries = asArray(mcp.registries).map((r) => ({
    id: safeText(r.id),
    name: safeText(r.name || r.id),
    official: Boolean(r.official),
  }));
  const selectedRegistryId = mcpRegistries.some((r) => r.id === mcp.selectedRegistryId)
    ? safeText(mcp.selectedRegistryId)
    : safeText(mcpRegistries[0]?.id || '');
  const mcpItems = asArray(mcp.page?.items).map((item) => {
    const support = packageSupport(item?.packages);
    const remoteSupported = asArray(item?.remotes).some((r) => r?.type === 'streamable-http');
    const installable = support.artifactVerified || remoteSupported;
    const supportLabel = support.clientSupported
      ? '客户端支持包类型'
      : remoteSupported
        ? '支持远程连接'
        : '客户端暂不支持此包类型';
    const artifactStatus = support.artifactVerified
      ? '固定制品引用已登记 · 可生成安装预览'
      : remoteSupported
        ? 'Streamable HTTP 端点已登记 · 可生成连接预览'
        : '制品尚未验证 · 安装被禁用';
    const facts = asArray(item?.packages).map((pkg) => {
      const k = pkg?.registryType || pkg?.registry_type || 'unknown';
      const id = pkg?.identifier || '未声明制品';
      const v = pkg?.version || pkg?.fileSha256 || pkg?.file_sha256 || '未声明版本';
      return `${k} · ${id} · ${v}`;
    });
    return {
      registryId: safeText(item?.registry_id || ''),
      name: safeText(item?.name || ''),
      title: item?.title ? safeText(item.title) : undefined,
      version: safeText(item?.version || ''),
      isLatest: item?.is_latest === true,
      description: item?.description ? safeText(item.description) : undefined,
      installable,
      supportLabel,
      artifactStatus,
      stale: mcp.page?.stale === true,
      packageFacts: facts.length ? facts : ['未声明包'],
    };
  });
  const mcpInstallations = asArray(mcp.installations).map((inst) => ({
    id: safeText(inst.id),
    registryId: safeText(inst.plan?.registry_id || ''),
    serverName: safeText(inst.plan?.server_name || inst.id),
    serverVersion: safeText(inst.plan?.server_version || '版本未知'),
    runtimeStatus: safeText(inst.runtime_status || '状态未知'),
    active: inst.active === true,
  }));
  const mcpApprovals = asArray(mcp.approvals)
    .filter((a) => a?.status === 'pending')
    .map((a) => ({
      id: safeText(a.id),
      toolName: safeText(a.tool_name || ''),
      installationId: safeText(a.installation_id || ''),
      version: safeText(a.version || ''),
    }));
  const pub = mcp.publisher || {};
  const visiblePubResult =
    pub.resultSource === undefined || pub.resultSource === pub.source ? pub.result : null;
  const mcpMarketplace = mcpState
    ? {
        registries: mcpRegistries,
        selectedRegistryId,
        query: safeText(mcp.query || ''),
        loading: Boolean(mcp.loading),
        syncing: Boolean(mcp.syncing),
        error: mcp.error ? safeText(mcp.error) : undefined,
        stale: mcp.page?.stale === true,
        failureCode: mcp.page?.failure_code ? safeText(mcp.page.failure_code) : undefined,
        fetchedAt: mcp.page?.fetched_at ? safeText(mcp.page.fetched_at) : undefined,
        count: Number.isFinite(Number(mcp.page?.count))
          ? Number(mcp.page.count)
          : mcpItems.length,
        runtimeAvailable: mcp.runtimeAvailable ?? null,
        runtimeError: mcp.runtimeError ? safeText(mcp.runtimeError) : undefined,
        items: mcpItems,
        installations: mcpInstallations,
        approvals: mcpApprovals,
        approvalBusyId: mcp.approvalBusy ? safeText(mcp.approvalBusy) : undefined,
        publisher: {
          source: safeText(pub.source || ''),
          error: pub.error ? safeText(pub.error) : undefined,
          busy: Boolean(pub.busy || mcp.loading),
          result: visiblePubResult
            ? {
                valid: visiblePubResult.valid !== false,
                sha256: visiblePubResult.sha256 ? safeText(visiblePubResult.sha256) : undefined,
                canonicalJson: visiblePubResult.canonical_json
                  ? safeText(visiblePubResult.canonical_json)
                  : undefined,
                validateCmd: asArray(visiblePubResult.argv?.validate).join(' ') || undefined,
                publishCmd: asArray(visiblePubResult.argv?.publish).join(' ') || undefined,
                executed: visiblePubResult.executed === true,
                issues: asArray(visiblePubResult.issues).map((iss) => ({
                  path: safeText(iss?.path || ''),
                  message: safeText(iss?.message || ''),
                })),
              }
            : null,
        },
      }
    : null;

  const formMode = ['editor', 'conversation', 'copy', 'manage'].includes(cap.form)
    ? cap.form
    : '';

  let previewDialog = null;
  if (!formMode) {
    if (cap.detail) {
      previewDialog = mapPreviewFromCapability(cap.detail, catalog?.capabilities, {
        versions: cap.versions,
        versionDetail: cap.versionDetail,
      });
    } else if (cap.tool) previewDialog = mapToolPreview(cap.tool);
    else if (cap.dataDetail && cap.dataDetailKind === 'capability') {
      previewDialog = mapDataCapabilityPreview(cap.dataDetail);
    }
  }

  let manageDetail = null;
  if (formMode === 'manage') {
    if (cap.dataDetail && cap.dataDetailKind === 'source') {
      manageDetail = {
        kind: 'data_source',
        id: safeText(cap.dataDetail.id),
        title: safeText(cap.dataDetail.name || cap.dataDetail.id),
        subtitle: safeText(cap.dataDetail.source_type || ''),
        description: safeText(cap.dataDetail.description || ''),
        raw: cap.dataDetail,
      };
    } else if (cap.dataDetail) {
      manageDetail = {
        kind: 'data_capability',
        id: safeText(cap.dataDetail.id),
        title: safeText(cap.dataDetail.name || cap.dataDetail.id),
        subtitle: safeText(cap.dataDetail.tool_id || ''),
        description: safeText(cap.dataDetail.description || ''),
        raw: cap.dataDetail,
      };
    } else if (cap.tool) {
      manageDetail = {
        kind: 'tool',
        id: safeText(cap.tool.id),
        title: safeText(cap.tool.name || cap.tool.id),
        subtitle: safeText(cap.tool.source || ''),
        description: safeText(cap.tool.description || ''),
        raw: cap.tool,
      };
    } else if (cap.detail) {
      const eligibility = capabilityUseEligibility(cap.detail);
      manageDetail = {
        kind: 'capability',
        id: safeText(cap.detail.id),
        title: safeText(cap.detail.name || cap.detail.id),
        subtitle: cap.detail.builtin ? '内置 · 仅可复制修改' : '我的能力',
        description: safeText(cap.detail.description || ''),
        raw: {
          detail: cap.detail,
          selectable: Boolean(eligibility.available),
          eligibilityReason: safeText(eligibility.reason || ''),
          statusLabel: safeText(eligibility.statusLabel || ''),
          versions: asArray(cap.versions),
          versionDetail: cap.versionDetail || null,
          running: asArray(catalog?.sessions).some((s) =>
            ['running', 'queued', 'pending', 'waiting', 'waiting_approval', 'awaiting_approval', 'waiting_input', 'busy', 'cancelling'].includes(s?.status),
          ),
        },
      };
    }
  }

  const currentSessionId = state?.detail?.id || state?.route?.sessionId || null;
  const mcpServerDialog = buildMCPServerDialogModel(mcp, currentSessionId);

  const catalogError =
    catalog?.errors?.capabilities ||
    catalog?.errors?.tools ||
    catalog?.errors?.automations ||
    catalog?.errors?.automationRuns ||
    catalog?.errors?.dataCatalog ||
    catalog?.errors?.connections ||
    '';
  const errorText = safeText(cap.error || mcp.error || catalogError || '') || null;

  return {
    routeMode,
    kind,
    view,
    context,
    title: view === 'plans' || routeMode === 'automations' ? '定时任务' : '能力中心',
    subtitle:
      view === 'plans' || routeMode === 'automations'
        ? '通用 Automation 聚合锁定版本、最近运行、下一次执行和独立交付状态。'
        : '选择技能，接入连接器，管理插件。',
    notices: asArray(notices),
    loading: Boolean(cap.loading || state?.loading || mcp.loading),
    busy: Boolean(cap.busy || state?.busy || automationState?.busy),
    error: errorText,
    message: safeText(cap.success || cap.message || '') || null,
    formMode,
    filters,
    categories,
    entries: filteredEntries,
    catalogEntries,
    tools: rawTools.map((t) => ({
      id: safeText(t.id),
      name: safeText(t.name || t.id),
      description: safeText(t.description || ''),
      selectable: Boolean(t.selectable),
      source: safeText(t.source || ''),
      domain: safeText(t.domain || ''),
      capability: safeText(t.capability || ''),
      availability: safeText(t.availability || ''),
      executionSurface: safeText(t.execution_surface || ''),
      parameters: t.parameters && typeof t.parameters === 'object' ? t.parameters : undefined,
      businessFields: asArray(t.business_fields).map((f) => safeText(f)),
      dataSources:
        t.data_sources && typeof t.data_sources === 'object' ? Object.keys(t.data_sources) : [],
      publicSources: asArray(t.availability_detail?.public_sources).map((s) => safeText(s)),
      credentialSources: asArray(t.availability_detail?.credential_sources).map((s) => safeText(s)),
      sourceBindings: asArray(t.source_bindings).map((b) => ({
        sourceId: safeText(b?.source_id || ''),
        sourceName: safeText(b?.source_name || b?.source_id || ''),
        priority: Number(b?.priority || 99),
        datasets: asArray(b?.datasets).map((d) => safeText(d)),
        implemented: b?.implemented !== false,
        callable: Boolean(b?.callable),
        isPrimary: Boolean(b?.is_primary),
        health: safeText(b?.health || 'unknown'),
        fee: safeText(b?.fee || ''),
      })),
      lastRun:
        t.last_run && typeof t.last_run === 'object'
          ? {
              toolName: safeText(t.last_run.tool_name || t.id),
              lastSource: safeText(t.last_run.last_source || ''),
              lastStatus: safeText(t.last_run.last_status || ''),
              lastLatencyMs: Number(t.last_run.last_latency_ms || 0),
              lastCacheHit: Boolean(t.last_run.last_cache_hit),
              lastRowCount: Number(t.last_run.last_row_count || 0),
              lastAt: safeText(t.last_run.last_at || ''),
              lastErrorCode: safeText(t.last_run.last_error_code || ''),
            }
          : null,
      doc:
        t.doc && typeof t.doc === 'object'
          ? {
              summary: safeText(t.doc.summary || ''),
              overview: safeText(t.doc.overview || ''),
              parameters: asArray(t.doc.parameters).map((p) => ({
                name: safeText(p?.name || ''),
                type: safeText(p?.type || ''),
                required: safeText(p?.required || ''),
                constraint: safeText(p?.constraint || ''),
                description: safeText(p?.description || ''),
              })),
              returns: asArray(t.doc.returns).map((r) => ({
                name: safeText(r?.name || ''),
                type: safeText(r?.type || ''),
                unit: safeText(r?.unit || ''),
                description: safeText(r?.description || ''),
              })),
              providers: asArray(t.doc.providers).map((p) => ({
                priority: safeText(p?.priority || ''),
                sourceId: safeText(p?.source_id || p?.sourceId || ''),
                credential: safeText(p?.credential || ''),
                coverage: safeText(p?.coverage || ''),
                fields: safeText(p?.fields || ''),
                limitations: safeText(p?.limitations || ''),
              })),
              example: safeText(t.doc.example || ''),
            }
          : null,
    })),
    dataCatalog,
    connections,
    probe,
    automations,
    automationRuns,
    reportWorkflows,
    automationTargets,
    deliveryChannels,
    automationFormOpen: Boolean(automationState?.formOpen ?? cap.automationFormOpen),
    mcpMarketplace,
    previewDialog,
    mcpServerDialog,
    editorDraft:
      formMode === 'editor'
        ? buildEditorDraftModel(cap.editor, cap.editorId, cap.stepAnnouncement)
        : null,
    creationDraft:
      formMode === 'conversation'
        ? {
            kind: cap.kind === 'workflow' ? 'workflow' : 'skill',
            goal: safeText(cap.goal || ''),
          }
        : null,
    copyDraft:
      formMode === 'copy'
        ? {
            id: safeText(cap.detail?.id || ''),
            sourceName: safeText(cap.detail?.name || ''),
            name: safeText(cap.copy?.name || ''),
            slug: safeText(cap.copy?.slug || ''),
          }
        : null,
    manageDetail,
    pluginHostMounted: Boolean(pluginState?.mounted),
    ...callbacks,
  };
}

const REPORT_PROJECT_LABELS = {
  enabled: '已启用',
  needs_attention: '待补齐',
  draft: '未发布',
  disabled: '已停用',
};

const REPORT_STATUS_LABELS = {
  queued: '排队中',
  preparing_data: '准备数据',
  blocked_data: '数据阻断',
  blocked_approval: '等待审批',
  running: '生产中',
  validating: '检查中',
  completed: '执行已结束',
  historical_acceptance: '历史验收完成',
  failed: '未完成',
  cancelled: '已取消',
  delivery_incomplete: '交付不完整',
  quality_incomplete: '内容未通过',
  needs_attention: '待核对受理',
  pending: '待检查',
  passed: '已通过',
  invalid: '无效',
  incomplete: '未通过',
  complete: '已生成',
  finalized: '正式定稿',
  invalidated: '定稿已失效',
  not_eligible_historical: '历史验收，不得正式定稿',
  blocked: '已阻断',
  unverified: '尚未核验',
  not_run: '未执行',
  blocked_dependency: 'Wind 数据依赖未就绪',
};

const REPORT_ROLE_LABELS = {
  template: '模板',
  workbook: 'Excel 底稿',
  asset: '素材',
  mapping: '映射',
  validation: '校验',
  workflow: '流程',
};

const REPORT_PROVIDER_LABELS = {
  wind_excel: 'Wind Excel',
  ifind_excel: '同花顺 iFinD Excel',
};

function reportLabel(value) {
  return REPORT_STATUS_LABELS[value] || safeText(value) || '未确认';
}

function formatReportStamp(value) {
  if (!value) return '未记录';
  const date = new Date(typeof value === 'number' ? value * 1000 : value);
  if (!Number.isFinite(date.getTime())) return '日期未确认';
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    dateStyle: 'short',
    timeStyle: 'short',
    hour12: false,
  }).format(date);
}

function isSafeResearchApiPath(url) {
  return (
    typeof url === 'string' &&
    url.startsWith('/api/research/') &&
    !/[\u0000-\u001f]/.test(url)
  );
}

function mapReportRun(run) {
  const contract = run?.weekly_data_contract || {};
  const monitoringEnded = run?.monitoring_disposition === 'ended_by_user';
  const externalMode = run?.execution_mode === 'external_harness';
  const invalid =
    ['invalid', 'invalidated'].includes(run?.quality_status) ||
    ['invalidated', 'invalid'].includes(run?.finalization_status) ||
    run?.delivery_status === 'verification_failed';
  const canCancel =
    !monitoringEnded &&
    (externalMode
      ? ['dispatched', 'running', 'revision_requested'].includes(run?.status)
      : ['queued', 'preparing_data', 'blocked_approval', 'running', 'validating'].includes(run?.status));
  const canRetry =
    !monitoringEnded &&
    !externalMode &&
    (run?.research_submission_state === 'unknown' ||
      [
        'blocked_data',
        'delivery_incomplete',
        'failed',
        'cancelled',
        'quality_incomplete',
        'needs_attention',
      ].includes(run?.status));
  const retryLabel =
    run?.research_submission_state === 'unknown' || run?.status === 'needs_attention'
      ? '核对受理状态'
      : run?.status === 'quality_incomplete'
        ? '继续核验'
        : '手动重试';
  const artifacts = asArray(run?.artifacts).map((file) => {
    const safeUrl = isSafeResearchApiPath(file?.url) ? file.url : undefined;
    const safePreviewUrl = isSafeResearchApiPath(file?.preview_url) ? file.preview_url : undefined;
    const valid = Boolean(safeUrl && file?.valid !== false && !invalid);
    return {
      name: safeText(file?.name || file?.format || '产物'),
      format: file?.format ? safeText(file.format) : undefined,
      size: typeof file?.size === 'number' ? file.size : undefined,
      sizeLabel:
        typeof file?.size === 'number'
          ? file.size >= 1024 * 1024
            ? `${(file.size / (1024 * 1024)).toFixed(1)} MB`
            : `${Math.max(1, Math.ceil(file.size / 1024))} KB`
          : undefined,
      source: file?.source ? safeText(file.source) : undefined,
      url: valid ? safeUrl : undefined,
      previewUrl: valid ? safePreviewUrl : undefined,
      valid,
    };
  });

  const periodLabel = run?.period_label
    ? safeText(run.period_label)
    : contract.period_start && contract.period_end
      ? `${contract.period_start} — ${contract.period_end}`
      : '本期';

  return {
    id: safeText(run?.id || ''),
    version: Number(run?.version || 0),
    trigger: safeText(run?.trigger || ''),
    executionMode: externalMode ? 'external_harness' : 'local_claw',
    status: safeText(run?.status || 'unknown'),
    statusLabel: reportRunStatus(run),
    executionPurpose: safeText(run?.execution_purpose || ''),
    periodLabel,
    agentName: run?.agent_name ? safeText(run.agent_name) : undefined,
    summary: run?.summary ? safeText(run.summary) : undefined,
    revisionOf: run?.revision_of ? safeText(run.revision_of) : undefined,
    revisionNotes: run?.revision_notes ? safeText(run.revision_notes) : undefined,
    reviewNotes: run?.review_notes ? safeText(run.review_notes) : undefined,
    reviewedAtLabel: run?.reviewed_at ? formatReportStamp(run.reviewed_at) : undefined,
    evidence: asArray(run?.evidence)
      .filter((e) => e && typeof e === 'object')
      .map((e) => ({
        source: safeText(e.source || ''),
        tool: safeText(e.tool || ''),
        asOf: safeText(e.as_of || ''),
        note: safeText(e.note || ''),
      })),
    stepStates: asArray(run?.step_states)
      .filter((s) => s && typeof s === 'object')
      .map((s, idx) => ({
        id: safeText(s.id || `step_${idx + 1}`),
        order: Number(s.order || idx + 1),
        title: safeText(s.title || s.id || `步骤 ${idx + 1}`),
        stage: safeText(s.stage || 'custom'),
        channels: asArray(s.channels).map((c) => safeText(c)).filter(Boolean),
        instruction: safeText(s.instruction || ''),
        targets: asArray(s.targets).map((t) => safeText(t)).filter(Boolean),
        status: ['pending', 'running', 'completed', 'skipped', 'failed'].includes(s.status)
          ? s.status
          : 'pending',
        note: safeText(s.note || ''),
        updatedAtLabel: s.updated_at ? formatReportStamp(s.updated_at) : undefined,
      })),
    webhookDelivery: run?.webhook_delivery
      ? {
          status: safeText(run.webhook_delivery.status || ''),
          statusCode: run.webhook_delivery.status_code,
          error: run.webhook_delivery.error ? safeText(run.webhook_delivery.error) : undefined,
        }
      : undefined,
    dataStatus: safeText(run?.weekly_data_assessment?.status || run?.data_status || 'pending'),
    qualityStatus: safeText(run?.quality_status || 'pending'),
    deliveryStatus: safeText(run?.delivery_status || 'pending'),
    finalizationStatus: safeText(run?.finalization_status || 'pending'),
    dataStatusLabel: reportLabel(run?.weekly_data_assessment?.status || run?.data_status),
    qualityStatusLabel: reportLabel(run?.quality_status),
    deliveryStatusLabel: reportLabel(run?.delivery_status),
    finalizationStatusLabel: reportLabel(run?.finalization_status),
    weeklyDataSourceLabel:
      ({ wind_excel: 'Wind Excel', wind_client_api: 'Wind Client API' })[
        run?.weekly_data_source
      ] || (externalMode ? '外部 Harness Agent / DataHub MCP' : '未记录'),
    weeklyCutoff: safeText(run?.weekly_cutoff || contract.cutoff || '未记录'),
    frozenAt: safeText(run?.weekly_data_assessment?.frozen_at || '未确认'),
    updatedAtLabel: formatReportStamp(run?.updated_at),
    createdAtLabel: formatReportStamp(run?.created_at),
    sessionId: run?.session_id ? safeText(run.session_id) : undefined,
    failureCode: run?.failure_code ? safeText(run.failure_code) : undefined,
    missing: asArray(run?.missing).map((m) => safeText(m)),
    monitoringEnded,
    canCancel,
    canRetry,
    retryLabel,
    invalid,
    artifacts,
    evidenceSummary: {
      datasetSnapshotSha256: run?.dataset_snapshot_sha256
        ? safeText(run.dataset_snapshot_sha256)
        : undefined,
      refreshManifestCount: asArray(run?.refresh_manifests).length,
      subagents: asArray(run?.subagents).map((agent) => ({
        name: safeText(agent?.name || agent?.id || 'Agent'),
        status: safeText(agent?.status || 'unknown'),
      })),
    },
  };
}

function buildWeeklyProductionSummary(detail) {
  if (detail?.id !== 'huaan-etf-weekly') return undefined;
  const policy = detail.weekly_production || {};
  const source = policy.data_source === 'wind_excel' ? 'Wind Excel' : 'Wind Client API';
  const latest = asArray(detail.runs).find(
    (r) =>
      policy.enabled === true &&
      Number.isInteger(detail.current_version) &&
      r?.execution_purpose !== 'historical_acceptance' &&
      r?.version === detail.current_version &&
      (r?.weekly_data_source || r?.weekly_production?.data_source) === (policy.data_source || 'wind_client_api'),
  );
  const versionText = Number.isInteger(detail.current_version)
    ? `v${detail.current_version}`
    : '版本未发布';
  const acceptanceText = latest?.version
    ? `当前验收运行：${safeText(latest.id)} · v${latest.version} · ${source}`
    : '当前版本及来源尚无运行验收';
  const contractNote =
    policy.data_source === 'wind_excel'
      ? 'Excel 模式目前仅支持手动生产，暂不支持启用定时。'
      : '每周五 15:30（北京时间）开始生产；通过数据、内容与文件检查后自动定稿。';
  return `当前来源：${source}；当前生产验收：${versionText} · ${source}；${acceptanceText}。${contractNote}`;
}

function reportPriorityScore(item) {
  if (item?.latest_run?.status === 'awaiting_review') return 0;
  if (item?.latest_run?.status === 'revision_requested') return 1;
  if (item?.is_due || (item?.pending_run_count || 0) > 0) return 2;
  if (item?.status === 'enabled') return 3;
  if (item?.status === 'draft' || item?.status === 'needs_attention') return 4;
  return 5;
}

export function pickDefaultReportWorkflowId(items) {
  const list = asArray(items);
  if (!list.length) return '';
  const sorted = [...list].sort((a, b) => {
    const pa = reportPriorityScore(a);
    const pb = reportPriorityScore(b);
    if (pa !== pb) return pa - pb;
    const ta = Number(a?.latest_run?.updated_at || a?.updated_at || 0);
    const tb = Number(b?.latest_run?.updated_at || b?.updated_at || 0);
    if (ta !== tb) return tb - ta;
    return String(a?.name || a?.id || '').localeCompare(String(b?.name || b?.id || ''), 'zh-CN');
  });
  return safeText(sorted[0]?.id || '');
}

export function reportsWorkspaceModel({
  route = {},
  state = {},
  reportWorkspace = null,
  reportOperations = null,
  weeklyProduction = null,
  allowed = undefined,
  loading = undefined,
  busy = undefined,
  error = undefined,
  notices = [],
  callbacks = {},
} = {}) {
  const rw = reportWorkspace || {};
  const resolvedAllowed =
    typeof allowed === 'boolean'
      ? allowed
      : typeof rw.allowed === 'boolean'
        ? rw.allowed
        : state?.account !== undefined
          ? canUseReportWorkflows(state?.userId ?? state?.account?.id ?? null, state?.account)
          : true;

  const query = safeText(route?.reportQuery || '');
  const status = safeText(route?.reportStatus || 'all') || 'all';
  const directoryFilters = { query, status };

  const rawItems = asArray(rw.items).length ? asArray(rw.items) : asArray(state?.reportWorkflows);
  const queryLower = query.toLocaleLowerCase();
  const isLegacyMigrationBoilerplate = (text) =>
    /^迁移的报告\s*Workflow/.test(String(text || '').trim());
  const matchesStatusFilter = (item) => {
    if (!status || status === 'all') return true;
    if (status === 'due') {
      return Boolean(
        item?.is_due ||
          item?.pending_run_count > 0 ||
          item?.latest_run?.status === 'awaiting_review' ||
          item?.latest_run?.status === 'dispatched' ||
          item?.latest_run?.status === 'revision_requested',
      );
    }
    if (status === 'draft') {
      return item?.status === 'draft' || item?.status === 'needs_attention';
    }
    return item?.status === status;
  };
  const mapSummaryItem = (item) => {
    const rawDesc = safeText(item.description || '');
    const cleanDesc = rawDesc && !isLegacyMigrationBoilerplate(rawDesc) ? rawDesc : undefined;
    return {
      id: safeText(item.id),
      name: safeText(item.name || item.id),
      description: cleanDesc,
      status: safeText(item.status || 'draft'),
      statusLabel: REPORT_PROJECT_LABELS[item.status] || '状态未确认',
      currentVersion: Number.isInteger(item.current_version) ? item.current_version : null,
      executionMode: safeText(item.execution_mode || 'external_harness'),
      instituteGroup: safeText(item.institute_group || ''),
      skillIds: asArray(item.skill_ids).map((s) => safeText(s)),
      datahubTools: asArray(item.datahub_tools).map((t) => safeText(t)),
      deliveryFormats: asArray(item.delivery_formats).map((f) => safeText(f).toUpperCase()),
      blockCount: Number(item.block_count || 0),
      blockTitles: asArray(item.block_titles).map((t) => safeText(t)).filter(Boolean),
      stepCount: Number(item.step_count || 0),
      channels: asArray(item.channels).map((c) => safeText(c)).filter(Boolean),
      chartCount: Number(item.chart_count || 0),
      tableCount: Number(item.table_count || 0),
      narrativeCount: Number(item.narrative_count || 0),
      resourceCount: Number(item.resource_count || 0),
      historicalCount: Number(item.historical_count || 0),
      runCount: Number(item.run_count || 0),
      recentRuns: asArray(item.recent_runs)
        .filter((r) => r && typeof r === 'object')
        .map((r) => ({
          id: safeText(r.id || ''),
          status: safeText(r.status || ''),
          statusLabel: reportRunStatus(r),
          periodLabel: r.period_label ? safeText(r.period_label) : undefined,
          finalizationStatus: safeText(r.finalization_status || ''),
        })),
      scheduleKind: safeText(item.schedule_kind || 'manual'),
      scheduleEnabled: Boolean(item.schedule_enabled),
      dispatchMode: safeText(item.dispatch_mode || 'mcp_pull'),
      nextRunAtLabel: item.next_run_at ? formatReportStamp(item.next_run_at) : undefined,
      isDue: Boolean(item.is_due),
      dueReason: item.due_reason ? safeText(item.due_reason) : undefined,
      pendingRunCount: Number(item.pending_run_count || 0),
      latestRun: item.latest_run
        ? {
            id: safeText(item.latest_run.id || ''),
            status: safeText(item.latest_run.status || ''),
            statusLabel: reportRunStatus(item.latest_run),
            periodLabel: item.latest_run.period_label ? safeText(item.latest_run.period_label) : undefined,
            agentName: item.latest_run.agent_name ? safeText(item.latest_run.agent_name) : undefined,
            updatedAtLabel: formatReportStamp(item.latest_run.updated_at),
            finalizationStatus: safeText(item.latest_run.finalization_status || ''),
            finalizationLabel: reportLabel(item.latest_run.finalization_status),
          }
        : null,
    };
  };
  const sortedRawItems = [...rawItems].sort((a, b) => {
    const oa = Number.isInteger(a?.sort_order) ? a.sort_order : null;
    const ob = Number.isInteger(b?.sort_order) ? b.sort_order : null;
    if (oa !== null || ob !== null) {
      if (oa !== null && ob !== null && oa !== ob) return oa - ob;
      if (oa !== null && ob === null) return -1;
      if (oa === null && ob !== null) return 1;
    }
    const pa = reportPriorityScore(a);
    const pb = reportPriorityScore(b);
    if (pa !== pb) return pa - pb;
    const ta = Number(a?.latest_run?.updated_at || a?.updated_at || 0);
    const tb = Number(b?.latest_run?.updated_at || b?.updated_at || 0);
    if (ta !== tb) return tb - ta;
    return String(a?.name || a?.id || '').localeCompare(String(b?.name || b?.id || ''), 'zh-CN');
  });
  const allItems = sortedRawItems.map(mapSummaryItem);
  const filteredItems = sortedRawItems
    .filter(
      (item) =>
        (!queryLower ||
          `${item?.name || ''} ${item?.description || ''} ${item?.id || ''}`.toLocaleLowerCase().includes(queryLower)) &&
        matchesStatusFilter(item),
    )
    .map(mapSummaryItem);

  const projectId = safeText(route?.reportProjectId || '') || undefined;
  const activeTab = ['production', 'configuration', 'history'].includes(route?.reportTab)
    ? route.reportTab
    : 'production';
  const selectedRunId = safeText(route?.reportRunId || '') || undefined;

  const resolvedLoading = Boolean(loading ?? rw.loading);
  const rawDetail = rw.detail || null;
  let detail = null;
  if (rawDetail && (!projectId || rawDetail.id === projectId || resolvedLoading)) {
    const manifest =
      asArray(rawDetail.versions).find((v) => v?.current)?.manifest ||
      asArray(rawDetail.versions).at(-1)?.manifest ||
      rawDetail.draft ||
      {};
    const excluded = new Set(asArray(manifest.excluded_workbooks));
    const requiredProviders = asArray(manifest.providers);
    const providers = asArray(rawDetail.providers_status)
      .filter((p) => requiredProviders.some((req) => req?.provider === p?.id))
      .map((p) => ({
        id: safeText(p.id),
        name: REPORT_PROVIDER_LABELS[p.id] || safeText(p.id),
        ready: p.integration_state === 'ready',
        health: safeText(p.health || 'untested'),
      }));

    const baseSchedule =
      rawDetail.schedule?.kind === 'manual' &&
      !rawDetail.schedule?.enabled &&
      rawDetail.id === 'huaan-etf-weekly'
        ? weeklyScheduleDefaults(rawDetail)
        : rawDetail.schedule || weeklyScheduleDefaults(rawDetail);
    const canEnableSchedule =
      typeof weeklyProduction?.manualRunAccepted === 'boolean'
        ? weeklyProduction.manualRunAccepted
        : weeklyManualRunAccepted(rawDetail);

    detail = {
      id: safeText(rawDetail.id),
      name: safeText(rawDetail.name || rawDetail.id),
      description: safeText(manifest.description || rawDetail.description || ''),
      status: safeText(rawDetail.status || 'draft'),
      statusLabel: REPORT_PROJECT_LABELS[rawDetail.status] || safeText(rawDetail.status || '未确认'),
      currentVersion: Number.isInteger(rawDetail.current_version)
        ? rawDetail.current_version
        : null,
      executionMode: safeText(manifest.execution_mode || rawDetail.execution_mode || 'external_harness'),
      instituteGroup: safeText(manifest.institute_group || rawDetail.institute_group || ''),
      skillIds: asArray(manifest.skill_ids || rawDetail.skill_ids).map((s) => safeText(s)),
      datahubTools: asArray(manifest.datahub_tools || rawDetail.datahub_tools).map((t) => safeText(t)),
      instructions: safeText(manifest.instructions || ''),
      isDue: Boolean(rawDetail.is_due),
      dueReason: rawDetail.due_reason ? safeText(rawDetail.due_reason) : undefined,
      deliveryFormats: asArray(rawDetail.delivery_formats).map((f) => safeText(f).toUpperCase()),
      ready: rawDetail.status === 'enabled' && Number.isInteger(rawDetail.current_version),
      isWeeklyExcel: Boolean(
        rawDetail.id === 'huaan-etf-weekly' &&
          rawDetail.weekly_production?.enabled &&
          rawDetail.weekly_production?.data_source === 'wind_excel',
      ),
      runs: asArray(rawDetail.runs).map(mapReportRun),
      resources: asArray(manifest.resources).map((res) => ({
        roleLabel: REPORT_ROLE_LABELS[res?.role] || safeText(res?.role || '资源'),
        path: safeText(res?.path || ''),
        excluded: excluded.has(res?.path),
        downloadUrl:
          Number.isInteger(rawDetail.current_version) && res?.path
            ? `/api/research/report-workflows/${encodeURIComponent(rawDetail.id)}/versions/${rawDetail.current_version}/resources/${res.path
                .split('/')
                .map((seg) => encodeURIComponent(seg))
                .join('/')}`
            : undefined,
        sizeLabel: excluded.has(res?.path)
          ? '保留但不运行'
          : `${Math.max(1, Math.ceil(Number(res?.size || 0) / 1024))} KB`,
      })),
      providers,
      workbookPolicies: asArray(
        asArray(rawDetail.workbook_policies_detail).length
          ? rawDetail.workbook_policies_detail
          : manifest.workbook_policies,
      ).map((pol) => ({
        workbook: safeText(pol?.workbook || ''),
        name: safeText(pol?.name || String(pol?.workbook || '').split('/').pop() || ''),
        providersText:
          asArray(pol?.provider_labels).length
            ? asArray(pol.provider_labels).map((p) => safeText(p)).join(' + ')
            : asArray(pol?.providers)
                .map((p) => safeText(typeof p === 'string' ? REPORT_PROVIDER_LABELS[p] || p : REPORT_PROVIDER_LABELS[p?.provider] || p?.provider || ''))
                .filter(Boolean)
                .join(' + ') || '无需插件',
        requiredCellCount: Number(pol?.required_cell_count ?? asArray(pol?.required_cells).length ?? 0),
        sheetGroups: asArray(pol?.sheet_groups).map((g) => safeText(g)).filter(Boolean),
        requiredDateCell: pol?.required_date_cell ? safeText(pol.required_date_cell) : undefined,
        maxAgeDays: typeof pol?.max_age_days === 'number' ? pol.max_age_days : undefined,
        stabilityChecks: typeof pol?.stability_checks === 'number' ? pol.stability_checks : undefined,
        timeoutSeconds: typeof pol?.timeout_seconds === 'number' ? pol.timeout_seconds : undefined,
      })),
      workflowSteps: asArray(rawDetail.workflow_steps)
        .filter((s) => s && typeof s === 'object')
        .map((s, idx) => ({
          id: safeText(s.id || `step_${idx + 1}`),
          order: Number(s.order || idx + 1),
          title: safeText(s.title || s.id || `步骤 ${idx + 1}`),
          stage: safeText(s.stage || 'custom'),
          channels: asArray(s.channels).map((c) => safeText(c)).filter(Boolean),
          tool: s.tool ? safeText(s.tool) : undefined,
          workbook: s.workbook ? safeText(s.workbook) : undefined,
          instruction: safeText(s.instruction || ''),
          targets: asArray(s.targets).map((t) => safeText(t)).filter(Boolean),
        })),
      contentBlueprint: rawDetail.content_blueprint
        ? {
            charts: asArray(rawDetail.content_blueprint.charts).map((c) => ({
              id: safeText(c?.id || ''),
              title: safeText(c?.title || ''),
              workbook: safeText(c?.workbook || ''),
              sheet: safeText(c?.sheet || ''),
              chartType: safeText(c?.chart_type || '图表'),
              nativePart: safeText(c?.native_part || ''),
              series: asArray(c?.series).map((s) => safeText(s)).filter(Boolean),
            })),
            tables: asArray(rawDetail.content_blueprint.tables).map((t) => ({
              id: safeText(t?.id || ''),
              title: safeText(t?.title || ''),
              workbook: safeText(t?.workbook || ''),
              sheet: safeText(t?.sheet || ''),
              columns: asArray(t?.columns).map((c) => safeText(c)).filter(Boolean),
              filterSummary: safeText(t?.filter_summary || ''),
            })),
            narratives: asArray(rawDetail.content_blueprint.narratives).map((n) => ({
              id: safeText(n?.id || ''),
              title: safeText(n?.title || ''),
              mode: safeText(n?.mode || '章节撰写'),
              targetWords: typeof n?.target_words === 'number' ? n.target_words : undefined,
              maxWords: typeof n?.max_words === 'number' ? n.max_words : undefined,
              minNewsCount: typeof n?.min_news_count === 'number' ? n.min_news_count : undefined,
              keywords: asArray(n?.keywords).map((k) => safeText(k)).filter(Boolean),
              workbook: safeText(n?.workbook || ''),
              sourceRefs: asArray(n?.source_refs).map((r) => safeText(r)).filter(Boolean),
            })),
            fields: asArray(rawDetail.content_blueprint.fields).map((f) => ({
              id: safeText(f?.id || ''),
              title: safeText(f?.title || ''),
              sourceKind: safeText(f?.source_kind || 'workbook'),
            })),
            retrieval: rawDetail.content_blueprint.retrieval
              ? {
                  mode: safeText(rawDetail.content_blueprint.retrieval.mode || 'hybrid'),
                  topK:
                    typeof rawDetail.content_blueprint.retrieval.top_k === 'number'
                      ? rawDetail.content_blueprint.retrieval.top_k
                      : undefined,
                  rerankEnabled: Boolean(rawDetail.content_blueprint.retrieval.rerank_enabled),
                  rerankProvider: safeText(rawDetail.content_blueprint.retrieval.rerank_provider || ''),
                }
              : undefined,
            complianceConstraints: asArray(rawDetail.content_blueprint.compliance_constraints)
              .map((item) => safeText(item))
              .filter(Boolean),
            forbiddenTerms: asArray(rawDetail.content_blueprint.forbidden_terms)
              .map((item) => safeText(item))
              .filter(Boolean),
            templateAssets: asArray(rawDetail.content_blueprint.template_assets)
              .map((item) => safeText(item))
              .filter(Boolean),
          }
        : undefined,
      blocks: asArray(manifest.blocks).map((blk) => ({
        id: safeText(blk?.id || ''),
        kind: safeText(blk?.kind || ''),
        title: safeText(blk?.title || ''),
        required: Boolean(blk?.required),
        sourceRefs: asArray(blk?.source_refs).map((r) => safeText(r)),
      })),
      versions: asArray(rawDetail.versions).map((v) => ({
        version: Number(v?.version || 0),
        current: Boolean(v?.current),
        published: Boolean(v?.published),
      })),
      historicalArtifacts: asArray(rawDetail.historical_artifacts)
        .slice(0, 12)
        .map((art) => ({
          name: safeText(art?.name || art?.path || ''),
          sizeLabel: `${Math.max(1, Math.ceil(Number(art?.size || 0) / 1024))} KB`,
        })),
      schedule: {
        kind: ['manual', 'once', 'daily', 'weekly', 'monthly'].includes(baseSchedule?.kind)
          ? baseSchedule.kind
          : 'manual',
        onceAt: safeText(baseSchedule?.once_at || ''),
        weekday: Number.isFinite(Number(baseSchedule?.weekday)) ? Number(baseSchedule.weekday) : 4,
        dayOfMonth: Number.isFinite(Number(baseSchedule?.day_of_month)) ? Number(baseSchedule.day_of_month) : 1,
        hour: Number.isFinite(Number(baseSchedule?.hour)) ? Number(baseSchedule.hour) : 16,
        minute: Number.isFinite(Number(baseSchedule?.minute)) ? Number(baseSchedule.minute) : 0,
        timezone: safeText(baseSchedule?.timezone || 'Asia/Shanghai'),
        enabled: Boolean(baseSchedule?.enabled),
        dispatchMode: ['mcp_pull', 'webhook', 'local_claw'].includes(baseSchedule?.dispatch_mode)
          ? baseSchedule.dispatch_mode
          : 'mcp_pull',
        webhookUrl: safeText(baseSchedule?.webhook_url || ''),
        nextRunAtLabel: baseSchedule?.next_run_at ? formatReportStamp(baseSchedule.next_run_at) : undefined,
        lastTriggeredAtLabel: baseSchedule?.last_triggered_at
          ? formatReportStamp(baseSchedule.last_triggered_at)
          : undefined,
        canEnable: true,
      },
      weeklyProductionSummary:
        weeklyProduction?.summary || buildWeeklyProductionSummary(rawDetail),
      weeklyProduction:
        rawDetail.id === 'huaan-etf-weekly'
          ? {
              enabled: Boolean(rawDetail.weekly_production?.enabled),
              dataSource: safeText(rawDetail.weekly_production?.data_source || 'wind_client_api'),
              preparedVersion: Number.isInteger(rawDetail.weekly_production?.prepared_version)
                ? rawDetail.weekly_production.prepared_version
                : null,
            }
          : undefined,
    };
  }

  return {
    allowed: resolvedAllowed,
    invalid: Boolean(route?.reportInvalid),
    loading: Boolean(loading ?? rw.loading),
    busy: Boolean(busy ?? rw.busy ?? reportOperations?.busy),
    error: safeText(error ?? rw.error ?? '') || null,
    notices: asArray(notices),
    projectId,
    reportView: route.reportView || (projectId ? 'workflows' : 'desk'),
    reportEditor: Boolean(route.reportEditor),
    activeTab,
    selectedRunId,
    directoryFilters,
    allItems,
    items: filteredItems,
    detail,
    ...callbacks,
  };
}
