/**
 * Phase 3 Domain 4 & Overlays Pure Bridge Projections:
 * - operationsWorkspaceModel (research-bots, claw-views, operations)
 * - progressWorkspaceModel (progress overview / changelog)
 * - accountHistoryWorkspaceModel (history & account)
 * - overlaysHostModel (rename, delete, purge, document editor, project editor, session menu, scenario panel)
 */
import { clawScheduleLabel } from './claw-workspace.mjs';
import { sessionHash } from './core.mjs';
import { PROGRESS_KINDS, PROGRESS_STATUSES, progressHref } from './progress.mjs';
import { documentTargets, statusText } from './views.mjs';

const REPO_URL = 'https://github.com/Leon-Huang001208/ResearchWorkbench';

function safeText(value, fallback = '') {
  return value == null ? fallback : String(value);
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function asObjectArray(value) {
  return asArray(value).filter((item) => item && typeof item === 'object');
}

function formatNumber(value) {
  if (value === null || value === undefined || value === '') return '未知';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return new Intl.NumberFormat('zh-CN').format(num);
}

function formatBytes(value) {
  if (value === null || value === undefined || value === '') return '未知';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  if (num < 1024) return `${num} B`;
  if (num < 1048576) return `${(num / 1024).toFixed(1)} KB`;
  if (num < 1073741824) return `${(num / 1048576).toFixed(1)} MB`;
  return `${(num / 1073741824).toFixed(2)} GB`;
}

function formatDateTime(value, timezone = 'UTC') {
  if (!value) return '尚未安排';
  const date = new Date(typeof value === 'number' && value < 1e12 ? value * 1000 : value);
  if (Number.isNaN(date.getTime())) return '时间未知';
  try {
    return `${date.toLocaleString('zh-CN', { timeZone: timezone, hour12: false })} · ${timezone}`;
  } catch {
    return '时间与时区无法验证';
  }
}

function formatShortTime(value) {
  if (!value) return '时间未知';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '时间未知';
  return date.toLocaleString('zh-CN', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function retentionText(value) {
  const deadline = new Date(value).getTime();
  if (!Number.isFinite(deadline)) return '删除期限未知';
  const remaining = Math.max(0, deadline - Date.now());
  const days = Math.ceil(remaining / 86400000);
  return days > 0 ? `${days} 天后永久删除` : '等待永久删除';
}

const BOT_STATUS_LABELS = {
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  failed: '失败',
  interrupted: '受理或恢复未确认',
  blocked_version: '版本被阻断',
  skipped_overlap: '跳过重叠',
};

const CLAW_RUN_STATE_LABELS = {
  completed: '研究完成',
  running: '研究中',
  queued: '待执行',
  pending: '待执行',
  failed: '研究失败',
  interrupted: '已中断',
  blocked_version: '版本受限',
};

const CLAW_TRIGGER_LABELS = {
  schedule: '定时运行',
  scheduled: '定时运行',
  manual: '手动试跑',
  retry: '手动重试',
};

function botRunStatusLabel(value) {
  return BOT_STATUS_LABELS[value] || value || '尚未运行';
}

function buildResearchBotsModel(botsState = {}) {
  const rawModels = asArray(botsState.models);
  const modelOptions = rawModels.flatMap((group) =>
    asArray(group?.models).map((model) => ({
      value: `${safeText(group.id)}|${safeText(model.id)}`,
      label: `${safeText(group.name || group.id)} / ${safeText(model.name || model.id)}`,
    })),
  );

  const toolChoices = asArray(botsState.tools).filter((tool) => tool?.selectable);
  const toolOptions = toolChoices.map((tool) => ({
    value: safeText(tool.id),
    label: safeText(tool.name || tool.id),
    description: safeText(tool.description || ''),
  }));

  const skillChoices = asArray(botsState.skills).filter(
    (skill) => ['skill', 'workflow'].includes(skill?.kind) && skill?.enabled,
  );
  const skillOptions = skillChoices.map((skill) => ({
    value: `${safeText(skill.id)}|${safeText(skill.version)}`,
    label: `${safeText(skill.name || skill.id)} · v${safeText(skill.version)}`,
  }));

  const runs = asArray(botsState.runs);
  const items = asArray(botsState.items).map((item) => {
    const config = item?.research_task?.bot || {};
    const run = runs.find((candidate) => candidate?.automation_id === item?.id) || null;
    const rawColor = safeText(config.color || '');
    const color = /^#[a-fA-F0-9]{6}$/.test(rawColor) ? rawColor : '#0786ff';
    const rawBotResult = run?.bot_result;
    return {
      id: safeText(item?.id),
      name: safeText(item?.name || '未命名 Bot'),
      enabled: Boolean(item?.enabled),
      definitionVersion: Number(item?.definition_version || 1),
      avatar: safeText(config.avatar || 'cow'),
      color,
      objective: safeText(config.objective || ''),
      keywords: asArray(config.keywords).map((k) => safeText(k)),
      watchlist: asArray(config.watchlist).map((w) => safeText(w)),
      intervalMinutes: Number(config.interval_minutes || 30),
      nextRunAt: item?.next_run_at ? safeText(item.next_run_at) : undefined,
      modelProvider: safeText(item?.research_task?.model_provider || ''),
      modelId: safeText(item?.research_task?.model_id || ''),
      skillsCount: asArray(config.skills).length,
      latestRun: run
        ? {
            statusLabel: botRunStatusLabel(run.research_status),
            summary: run.summary ? safeText(run.summary) : undefined,
            failureCode: run.failure_code ? safeText(run.failure_code) : undefined,
            botResult: rawBotResult
              ? {
                  headline: safeText(rawBotResult.headline || ''),
                  judgment: safeText(rawBotResult.judgment || ''),
                  signal: safeText(rawBotResult.signal || ''),
                  confidence: rawBotResult.confidence ?? undefined,
                  buyZone: rawBotResult.buyZone ? safeText(rawBotResult.buyZone) : undefined,
                  sellZone: rawBotResult.sellZone ? safeText(rawBotResult.sellZone) : undefined,
                  risks: asArray(rawBotResult.risks).map((r) => safeText(r)),
                  triggers: asArray(rawBotResult.triggers).map((t) => safeText(t)),
                }
              : null,
          }
        : null,
    };
  });

  let draft = null;
  if (botsState.draft) {
    const rawDraft = botsState.draft;
    const config = rawDraft.config || {};
    const fields = rawDraft.fields;
    const readField = (name, fallback = '') => {
      if (fields && typeof fields.get === 'function') {
        const val = fields.get(name);
        if (val != null) return String(val);
      }
      return fallback;
    };
    const readMulti = (name, fallback = []) => {
      if (fields && typeof fields.getAll === 'function') {
        const vals = fields.getAll(name);
        if (vals.length) return vals.map(String);
      }
      return fallback;
    };
    const defaultArguments = Object.fromEntries(
      asArray(config.skills).map((skill) => [safeText(skill.id), skill.arguments || {}]),
    );
    const chosenTools = readMulti('approved_tools', asArray(config.approved_tools).map(String));
    const chosenSkills = readMulti(
      'skills',
      asArray(config.skills).map((skill) => `${safeText(skill.id)}|${safeText(skill.version)}`),
    );

    // Ensure any unavailable model/tool/skill bound on an existing bot stays selectable
    const draftModel = readField('model', safeText(rawDraft.model || modelOptions[0]?.value || ''));
    if (draftModel && !modelOptions.some((opt) => opt.value === draftModel)) {
      modelOptions.unshift({ value: draftModel, label: `当前不可用：${draftModel}` });
    }
    for (const toolId of chosenTools) {
      if (!toolOptions.some((opt) => opt.value === toolId)) {
        toolOptions.push({ value: toolId, label: `不可用：${toolId}` });
      }
    }
    for (const skillKey of chosenSkills) {
      if (!skillOptions.some((opt) => opt.value === skillKey)) {
        const [sid, sver] = skillKey.split('|');
        skillOptions.push({ value: skillKey, label: `不可用：${sid} v${sver || ''}` });
      }
    }

    draft = {
      existingId: rawDraft.existing?.id ? safeText(rawDraft.existing.id) : undefined,
      requestId: safeText(rawDraft.requestId || 'bot-draft'),
      name: readField('name', safeText(rawDraft.name || '')),
      avatar: readField('avatar', safeText(config.avatar || 'cow')),
      color: readField('color', safeText(config.color || '#0786ff')),
      intervalMinutes: Number(readField('interval_minutes', String(config.interval_minutes || 30))) || 30,
      objective: readField('objective', safeText(config.objective || '')),
      keywordsText: readField('keywords', asArray(config.keywords).join(', ')),
      watchlistText: readField('watchlist', asArray(config.watchlist).join(', ')),
      model: draftModel,
      approvedTools: chosenTools,
      skills: chosenSkills,
      argumentsJson: readField('arguments', JSON.stringify(defaultArguments, null, 2)),
    };
  }

  let history = null;
  if (botsState.history) {
    const h = botsState.history;
    history = {
      botId: safeText(h.id || h.botId),
      botName: safeText(h.name || h.botName || ''),
      loading: Boolean(h.loading),
      error: h.error ? safeText(h.error) : undefined,
      nextBefore: h.nextBefore ? safeText(h.nextBefore) : null,
      items: asArray(h.items).map((run, idx) => {
        const evidence = {
          materials: asArray(run?.bot_materials),
          skills: asArray(run?.definition_snapshot?.research_task?.bot?.skills),
        };
        return {
          id: safeText(run?.id || `run-${idx}`),
          statusLabel: botRunStatusLabel(run?.research_status),
          timestampLabel: safeText(run?.scheduled_for || run?.created_at || '时间未记录'),
          trigger: safeText(run?.trigger || ''),
          definitionVersion: Number(run?.definition_version || 1),
          sessionId: run?.session_id ? safeText(run.session_id) : undefined,
          summary: run?.summary
            ? safeText(run.summary)
            : run?.failure_code
              ? safeText(run.failure_code)
              : '结果待确认',
          evidenceJson: JSON.stringify(evidence, null, 2),
        };
      }),
    };
  }

  return {
    uncertain: Boolean(botsState.uncertain),
    items,
    modelOptions,
    toolOptions,
    skillOptions,
    draft,
    history,
  };
}

function buildClawViewsModel({ route = {}, clawWorkspace = {}, catalog = {} } = {}) {
  const view = ['projects', 'plans', 'skills'].includes(route?.clawView) ? route.clawView : 'projects';
  const mode = route?.page === 'fingpt' ? 'fingpt' : 'claw';
  const projects = asArray(clawWorkspace.projects).map((p) => ({
    id: safeText(p?.id),
    name: safeText(p?.name || p?.id || '未命名项目'),
    archived: Boolean(p?.archived),
  }));

  const rawDetail = clawWorkspace.detail || null;
  const projectDetail = rawDetail
    ? {
        id: safeText(rawDetail.id),
        name: safeText(rawDetail.name || '未命名项目'),
        archived: Boolean(rawDetail.archived),
        sessions: asArray(rawDetail.sessions).map((s) => ({
          id: safeText(s?.id),
          title: safeText(s?.title || '未命名会话'),
          href: sessionHash(s || {}),
        })),
        files: asArray(rawDetail.files).map((f) => ({
          id: safeText(f?.id),
          name: safeText(f?.name || f?.id || '未命名文件'),
          sessionId: safeText(f?.session_id),
          sessionTitle: safeText(f?.session_title || ''),
          kindLabel: f?.kind === 'outputs' ? '产物' : '资料',
          previewUrl: f?.preview_url ? safeText(f.preview_url) : undefined,
          url: f?.url ? safeText(f.url) : undefined,
          sha256: f?.sha256 ? safeText(f.sha256) : undefined,
        })),
        datasets: asArray(rawDetail.datasets).map((d) => ({
          datasetId: safeText(d?.dataset_id),
          name: safeText(d?.name || d?.dataset_id || '数据快照'),
          sessionId: safeText(d?.session_id),
          sessionTitle: safeText(d?.session_title || ''),
        })),
      }
    : null;

  const renameEdits = clawWorkspace.renameEdits;
  const renameValue =
    rawDetail && renameEdits && typeof renameEdits.get === 'function' && renameEdits.has(rawDetail.id)
      ? safeText(renameEdits.get(rawDetail.id))
      : rawDetail
        ? safeText(rawDetail.name)
        : '';

  const automations = asArray(catalog.automations).map((a) => ({
    id: safeText(a?.id),
    name: safeText(a?.name || '未命名任务'),
    enabled: Boolean(a?.enabled),
    targetKind: safeText(a?.target?.kind || a?.target_kind || 'research_task'),
    targetId: safeText(a?.research_task?.model_id || a?.target?.id || '既有能力'),
    targetVersion: a?.definition_version ?? a?.target?.version ?? null,
    nextRunAt: formatDateTime(a?.next_run_at, a?.schedule?.timezone || 'UTC'),
    lastRunId: a?.last_run_id ? safeText(a.last_run_id) : undefined,
    researchStatusLabel: safeText(a?.research_task?.description || a?.input_template || ''),
    deliveryStatus: a?.enabled ? '已启用' : '已停用',
    scheduleLabel: clawScheduleLabel(a?.schedule || {}),
  }));

  const runs = asArray(catalog.automationRuns).map((r, idx) => ({
    id: safeText(r?.id || `run-${idx}`),
    name: safeText(r?.automation_name || r?.name || r?.definition_snapshot?.name || '研究任务'),
    triggerLabel: CLAW_TRIGGER_LABELS[r?.trigger] || '运行来源未知',
    statusLabel: CLAW_RUN_STATE_LABELS[r?.research_status] || safeText(r?.research_status || '未执行'),
    automationId: safeText(r?.automation_id || ''),
    versionLabel: `v${safeText(r?.definition_version || '—')}`,
    createdAtLabel: formatDateTime(r?.created_at, r?.definition_snapshot?.schedule?.timezone || 'UTC'),
    failureCode: r?.failure_code ? safeText(r.failure_code) : undefined,
    resultError: r?.result_error ? safeText(r.result_error) : undefined,
    resultText: r?.result_text ? safeText(r.result_text) : undefined,
    sessionId: r?.session_id ? safeText(r.session_id) : undefined,
    files: asArray(r?.files).map((f) => ({
      id: safeText(f?.id),
      name: safeText(f?.name || f?.id || '文件'),
      url: f?.url ? safeText(f.url) : undefined,
      previewUrl: f?.preview_url ? safeText(f.preview_url) : undefined,
    })),
  }));

  const capabilities = asArray(catalog.capabilities)
    .filter((c) => ['skill', 'workflow'].includes(c?.kind))
    .map((c) => ({
      id: safeText(c?.id),
      name: safeText(c?.name || c?.id),
      description: safeText(c?.description || ''),
      enabled: Boolean(c?.enabled),
    }));

  return {
    view,
    mode,
    sessionId: route?.sessionId ? safeText(route.sessionId) : null,
    projectId: safeText(route?.projectId || rawDetail?.id || 'default'),
    projects,
    projectDetail,
    newProjectName: safeText(clawWorkspace.newName || ''),
    renameValue,
    targetSessionId: safeText(clawWorkspace.targetSession || ''),
    automations,
    runs,
    capabilities,
  };
}

function buildOperationsModel(operationsData = {}, operationsRange = '7d') {
  const validRange = ['today', '7d', '30d'].includes(operationsRange) ? operationsRange : '7d';
  const usage = operationsData.usage || {};
  const tools = operationsData.tools || {};
  const reports = operationsData.reports || {};
  const hub = operationsData.datahub || {};
  const services = operationsData.services || {};
  const storage = operationsData.storage || {};

  const hasData = Boolean(
    operationsData.usage ||
      operationsData.tools ||
      operationsData.reports ||
      operationsData.datahub ||
      operationsData.services ||
      operationsData.storage,
  );

  const tokensKnown = Boolean(usage.tokens?.known);
  const cost =
    usage.cost?.status === 'not_configured' ? '费用未配置' : formatNumber(usage.cost?.amount);

  return {
    range: validRange,
    data: hasData
      ? {
          usage: {
            tokensKnown,
            tokensTotal: tokensKnown ? formatNumber(usage.tokens?.total) : '未知',
            tokensInput: tokensKnown ? formatNumber(usage.tokens?.input) : undefined,
            tokensOutput: tokensKnown ? formatNumber(usage.tokens?.output) : undefined,
            sessions: formatNumber(usage.sessions),
            turns: formatNumber(usage.turns),
            averageDurationMs:
              usage.average_duration_ms == null ? '未知' : `${formatNumber(usage.average_duration_ms)} ms`,
            cost,
            models: asArray(usage.models).map((item) => ({
              model: safeText(item?.model),
              sessions: `${formatNumber(item?.sessions)} 个会话`,
            })),
          },
          tools: {
            clawTasks: formatNumber(tools.claw_tasks),
            subagentsTotal: formatNumber(tools.subagents?.total),
            subagentsSuccessRate:
              tools.subagents?.success_rate == null ? '未知' : `${tools.subagents.success_rate}%`,
            subagentsFailureRate:
              tools.subagents?.failure_rate == null ? '未知' : `${tools.subagents.failure_rate}%`,
            calls: formatNumber(tools.calls),
            approved: formatNumber(tools.approvals?.approved),
            denied: formatNumber(tools.approvals?.denied),
            items: asArray(tools.tools)
              .slice(0, 8)
              .map((item) => ({
                name: safeText(item?.name),
                calls: formatNumber(item?.calls),
                failures: formatNumber(item?.failures),
                averageDuration:
                  item?.average_duration_ms == null ? '未知' : `${formatNumber(item.average_duration_ms)} ms`,
              })),
          },
          reports: {
            runs: formatNumber(reports.runs),
            active: formatNumber(reports.active),
            completed: formatNumber(reports.outcomes?.completed || 0),
            deliveryIncomplete: formatNumber(reports.outcomes?.delivery_incomplete || 0),
            excelRefreshes: formatNumber(reports.excel_refreshes),
            datasetSnapshots: formatNumber(reports.dataset_snapshots),
            subagents: formatNumber(reports.subagents),
            artifacts: formatNumber(reports.artifacts),
            artifactBytes: formatBytes(reports.artifact_bytes),
            enabledSchedules: formatNumber(reports.enabled_schedules),
          },
          datahub: {
            calls: formatNumber(hub.calls),
            snapshotsCount: formatNumber(hub.snapshots?.count),
            snapshotRows: formatNumber(hub.snapshots?.rows),
            snapshotBytes: formatBytes(hub.snapshots?.bytes),
            sources: asArray(hub.sources).map((item) => ({
              source: safeText(item?.source),
              snapshots: `${formatNumber(item?.snapshots)} 个快照`,
            })),
            recentErrors: asArray(hub.recent_errors).map((item) => ({
              capability: safeText(item?.capability),
              failureCode: safeText(item?.failure_code),
              source: item?.source ? safeText(item.source) : undefined,
              at: typeof item?.at === 'number' && Number.isFinite(item.at) ? item.at : undefined,
            })),
          },
          services: asArray(services.services).map((item) => ({
            id: safeText(item?.id),
            label: item?.id === 'runtime' ? 'DSH' : 'Web',
            port: item?.port ?? '未知',
            processRunning: Boolean(item?.process_running),
            healthPassed: Boolean(item?.health_passed),
            uptimeLabel: item?.uptime_seconds == null ? '未知' : `${formatNumber(item.uptime_seconds)} 秒`,
          })),
          lastSuccessfulCommunication: services.runtime?.last_successful_communication_at
            ? new Date(services.runtime.last_successful_communication_at * 1000).toLocaleString('zh-CN')
            : undefined,
          storage: asArray(storage.categories).map((item) => ({
            name: safeText(item?.name),
            files: `${formatNumber(item?.files)} 个文件`,
            last24hLabel: formatBytes(item?.last_24h_bytes),
            sizeLabel: formatBytes(item?.bytes),
          })),
        }
      : null,
  };
}

export function operationsWorkspaceModel({
  section = 'operations',
  notices = [],
  loading = false,
  busy = false,
  error = null,
  message = null,
  route = {},
  catalog = {},
  researchBotsState = {},
  clawWorkspace = {},
  operationsRange = '7d',
  operationsData = {},
  onRefresh = undefined,
  onBotNew = undefined,
  onBotCancel = undefined,
  onBotDraftChange = undefined,
  onBotSubmit = undefined,
  onBotAction = undefined,
  onBotCloseHistory = undefined,
  onBotOlderHistory = undefined,
  onClawProjectSelect = undefined,
  onClawProjectCreate = undefined,
  onClawProjectRename = undefined,
  onClawProjectArchive = undefined,
  onClawNewSession = undefined,
  onClawMoveSession = undefined,
  onClawReferenceTargetChange = undefined,
  onClawReferenceFile = undefined,
  onClawScheduleAction = undefined,
  onClawSkillShortcut = undefined,
  onOperationsRangeChange = undefined,
} = {}) {
  const resolvedSection = ['research-bots', 'claw-views', 'operations'].includes(section)
    ? section
    : 'operations';

  return {
    section: resolvedSection,
    notices: asArray(notices),
    loading: Boolean(
      loading ||
        (resolvedSection === 'research-bots' && researchBotsState.loading) ||
        (resolvedSection === 'operations' && operationsData.loading),
    ),
    busy: Boolean(
      busy ||
        (resolvedSection === 'research-bots' && researchBotsState.busy) ||
        (resolvedSection === 'claw-views' &&
          (clawWorkspace.busy ||
            catalog.pending?.has?.('automations') ||
            catalog.pending?.has?.('automationRuns'))),
    ),
    error:
      error ||
      (resolvedSection === 'research-bots' && researchBotsState.error) ||
      (resolvedSection === 'claw-views' && (clawWorkspace.error || catalog.errors?.automations)) ||
      (resolvedSection === 'operations' && catalog.errors?.['operations-summary']) ||
      null,
    message: message || (resolvedSection === 'research-bots' ? researchBotsState.message || null : null),
    researchBots: resolvedSection === 'research-bots' ? buildResearchBotsModel(researchBotsState) : null,
    clawViews:
      resolvedSection === 'claw-views' ? buildClawViewsModel({ route, clawWorkspace, catalog }) : null,
    operations: resolvedSection === 'operations' ? buildOperationsModel(operationsData, operationsRange) : null,
    onRefresh,
    onBotNew,
    onBotCancel,
    onBotDraftChange,
    onBotSubmit,
    onBotAction,
    onBotCloseHistory,
    onBotOlderHistory,
    onClawProjectSelect,
    onClawProjectCreate,
    onClawProjectRename,
    onClawProjectArchive,
    onClawNewSession,
    onClawMoveSession,
    onClawReferenceTargetChange,
    onClawReferenceFile,
    onClawScheduleAction,
    onClawSkillShortcut,
    onOperationsRangeChange,
  };
}

const PROGRESS_DATE_LABEL = (value) => {
  const text = safeText(value);
  const match = text.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  if (!match) return text || '日期待定';
  return `${Number(match[2])} 月 ${Number(match[3])} 日`;
};
const ACTIVATION_LABELS = {
  unknown: '未确认',
  configuration_required: '需配置并另行启用',
  disabled: '默认关闭',
};
const PLATFORM_LABELS = {
  macos: 'macOS',
  windows: 'Windows',
  linux: 'Linux',
  'docker-desktop': 'Mac Docker Desktop',
};

export function progressWorkspaceModel({
  progressState = {},
  route = {},
  notices = [],
  onTabChange = undefined,
  onFilterChange = undefined,
  onSelectTarget = undefined,
  onRetry = undefined,
} = {}) {
  const tab = route?.progressTab === 'changelog' ? 'changelog' : 'overview';
  const changes = tab === 'changelog';
  const status = safeText(route?.progressStatus || 'all');
  const kind = safeText(route?.progressKind || 'all');
  const moduleFilter = safeText(route?.progressModule || '');
  const itemFilter = safeText(route?.progressItem || '');
  const monthFilter = safeText(route?.progressMonth || '');
  const data = progressState?.data && typeof progressState.data === 'object' ? progressState.data : null;

  if (!data) {
    return {
      tab,
      invalid: Boolean(route?.progressInvalid),
      loading: Boolean(progressState?.loading),
      error: progressState?.error ? safeText(progressState.error) : null,
      asOf: undefined,
      filters: { status, kind, module: moduleFilter, item: itemFilter, month: monthFilter },
      modules: [],
      entries: [],
      months: [],
      missingTarget: false,
      notices: asArray(notices),
      onTabChange,
      onFilterChange,
      onSelectTarget,
      onRetry,
    };
  }

  const featureList = asObjectArray(data.features);
  const releaseList = asObjectArray(data.releases);
  const features = new Map(featureList.map((f) => [safeText(f.id), f]));
  const filterValue = changes ? kind : status;
  const rows = (changes
    ? releaseList.map((r) => {
        const id = safeText(r.id);
        const featureId = safeText(r.featureId);
        const date = safeText(r.date || '');
        return { ...r, id, featureId, date, feature: features.get(featureId) };
      })
    : featureList.map((f) => {
        const id = safeText(f.id);
        const date = safeText(f.updated || f.date || '');
        return { ...f, id, date, feature: f };
      })
  )
    .filter(
      (row) =>
        row.feature &&
        (!moduleFilter || safeText(row.feature.module) === moduleFilter) &&
        (filterValue === 'all' || (changes ? row.kind : row.status) === filterValue),
    )
    .sort((a, b) => safeText(b.date).localeCompare(safeText(a.date)) || safeText(a.id).localeCompare(safeText(b.id)));

  const moduleSet = new Set(featureList.map((f) => safeText(f.module)).filter(Boolean));
  if (moduleFilter && !moduleSet.has(moduleFilter)) moduleSet.add(moduleFilter);
  const modules = [...moduleSet].sort();

  const entries = rows.map((row) => {
    const f = row.feature;
    const entryId = safeText(row.id);
    const entryDate = safeText(row.date || '');
    const statusOrKind = changes ? row.kind : row.status;
    const statusOrKindLabel = changes
      ? PROGRESS_KINDS[row.kind] || safeText(row.kind)
      : PROGRESS_STATUSES[row.status] || safeText(row.status);
    return {
      id: entryId,
      featureId: safeText(f.id),
      date: entryDate,
      dateLabel: PROGRESS_DATE_LABEL(entryDate),
      year: entryDate.slice(0, 4),
      title: safeText(row.title),
      summary: safeText(row.summary),
      module: safeText(f.module),
      statusOrKind: safeText(statusOrKind),
      statusOrKindLabel,
      href: progressHref(route, { item: entryId, month: '' }),
      open: itemFilter === entryId,
      blocked: f.blocked && typeof f.blocked === 'object' ? { reason: safeText(f.blocked.reason), next: safeText(f.blocked.next) } : null,
      scope: safeText(f.scope),
      next: safeText(f.next),
      owner: safeText(f.owner),
      included: Boolean(f.included),
      platformsLabel: asArray(f.platforms)
        .map((p) => PLATFORM_LABELS[p] || safeText(p))
        .join('、'),
      activationLabel: ACTIVATION_LABELS[f.activation] || safeText(f.activation),
      limitations: safeText(f.limitations),
      sourceUrl: safeText(f.source || `${REPO_URL}/blob/master/docs/CHANGELOG.md`),
      evidence: asObjectArray(f.evidence).map((ev) => ({
        label: safeText(ev.label),
        url: safeText(ev.url),
      })),
    };
  });

  const monthKeys = [
    ...new Set(entries.map((entry) => entry.date.slice(0, 7)).filter((m) => /^\d{4}-\d{2}$/.test(m))),
  ];
  const months = monthKeys.map((m) => ({
    month: m,
    label: `${m.slice(0, 4)} 年 ${Number(m.slice(5))} 月`,
    count: entries.filter((entry) => entry.date.startsWith(m)).length,
    href: progressHref(route, { month: m, item: '' }),
    active: monthFilter === m,
  }));

  return {
    tab,
    invalid: Boolean(route?.progressInvalid),
    loading: Boolean(progressState?.loading),
    error: progressState?.error ? safeText(progressState.error) : null,
    asOf: data.asOf ? safeText(data.asOf) : undefined,
    filters: { status, kind, module: moduleFilter, item: itemFilter, month: monthFilter },
    modules,
    entries,
    months,
    missingTarget: Boolean(itemFilter && !entries.some((entry) => entry.id === itemFilter)),
    notices: asArray(notices),
    onTabChange,
    onFilterChange,
    onSelectTarget,
    onRetry,
  };
}

export function accountHistoryWorkspaceModel({
  section = 'history',
  route = {},
  sessions = [],
  deletedSessions = [],
  historyFilter = '',
  historyBusy = false,
  historyError = null,
  account = globalThis.__RWB_ACCOUNT__ || null,
  notices = [],
  onHistoryFilterChange = undefined,
  onHistoryViewChange = undefined,
  onHistoryModeChange = undefined,
  onRenameSession = undefined,
  onDeleteSession = undefined,
  onRestoreSession = undefined,
  onPurgeSession = undefined,
  onAccountAction = undefined,
} = {}) {
  const resolvedSection = section === 'account' ? 'account' : 'history';
  if (resolvedSection === 'account') {
    return {
      section: 'account',
      notices: asArray(notices),
      history: null,
      account: {
        user: account
          ? {
              id: safeText(account.id || globalThis.__RWB_USER_ID__ || ''),
              username: safeText(account.username || '账号'),
              role: safeText(account.role || 'user'),
              mcp_readonly_enabled: account.mcp_readonly_enabled === true,
            }
          : null,
      },
      onAccountAction,
    };
  }

  const view = route?.historyView === 'deleted' ? 'deleted' : 'active';
  const mode = ['fingpt', 'claw'].includes(route?.historyMode) ? route.historyMode : 'all';
  const needle = safeText(historyFilter).trim().toLocaleLowerCase();
  const sourceList = view === 'deleted' ? asObjectArray(deletedSessions) : asObjectArray(sessions);
  const filtered = sourceList
    .filter((session) => {
      if (mode !== 'all' && session?.mode !== mode) return false;
      if (!needle) return true;
      return `${safeText(session?.title)} ${safeText(session?.mode)}`.toLocaleLowerCase().includes(needle);
    })
    .map((session) => ({
      id: safeText(session?.id),
      mode: session?.mode === 'claw' ? 'claw' : 'fingpt',
      title: safeText(session?.title || '未命名会话'),
      status: safeText(session?.status || 'idle'),
      statusLabel: statusText(session?.status || 'idle'),
      model: session?.model ? safeText(session.model) : undefined,
      updatedAtLabel: formatShortTime(session?.updated_at),
      deletedAtLabel: session?.deleted_at ? formatShortTime(session.deleted_at) : undefined,
      retentionLabel: session?.purge_at ? retentionText(session.purge_at) : undefined,
      historyWarning: session?.history_warning ? safeText(session.history_warning) : undefined,
      href: sessionHash(session || {}),
    }));

  return {
    section: 'history',
    notices: asArray(notices),
    history: {
      view,
      filter: safeText(historyFilter),
      mode,
      sessions: filtered,
      busy: Boolean(historyBusy),
      error: historyError ? safeText(historyError) : null,
    },
    account: null,
    onHistoryFilterChange,
    onHistoryViewChange,
    onHistoryModeChange,
    onRenameSession,
    onDeleteSession,
    onRestoreSession,
    onPurgeSession,
  };
}

export function overlaysHostModel({
  renameDialog = null,
  deleteDialog = null,
  purgeDialog = null,
  documentEditor = null,
  projectEditor = null,
  sessionMenu = null,
  navigation = null,
  sessions = [],
  activeSessionId = null,
  scenarioState = null,
  onRenameChange = undefined,
  onRenameSubmit = undefined,
  onRenameCancel = undefined,
  onDeleteConfirm = undefined,
  onDeleteCancel = undefined,
  onPurgeConfirm = undefined,
  onPurgeCancel = undefined,
  onDocumentCreateSubmit = undefined,
  onDocumentEditSubmit = undefined,
  onDocumentDraftChange = undefined,
  onDocumentTargetChange = undefined,
  onDocumentClose = undefined,
  onProjectEditorChange = undefined,
  onProjectEditorSubmit = undefined,
  onProjectEditorClose = undefined,
  onSessionMenuAction = undefined,
  onSessionMenuHoverMove = undefined,
  onSessionMenuClose = undefined,
  onScenarioFieldChange = undefined,
  onScenarioPreview = undefined,
  onScenarioFreeze = undefined,
  onScenarioLookup = undefined,
  onScenarioOpen = undefined,
  onScenarioIndependent = undefined,
  onScenarioClose = undefined,
} = {}) {
  let resolvedDocEditor = null;
  if (documentEditor && (!activeSessionId || documentEditor.sessionId === activeSessionId)) {
    const rawTargets = documentTargets(documentEditor.result);
    const targets = rawTargets.map((t, index) => ({
      index,
      label: safeText(t.label),
      value: safeText(t.value ?? ''),
      valueType:
        typeof t.value === 'number' ? 'number' : typeof t.value === 'boolean' ? 'boolean' : 'string',
    }));
    const facts = documentEditor.lastResult || documentEditor.result;
    const cleanupState = facts?.diagnostics?.cleanup_outcome;
    const cleanupLine =
      facts?.mode === 'native'
        ? `本任务资源清理：${({ confirmed: '已清理', unverified: '未确认', failed: '失败', not_created: '未创建' })[cleanupState] || '未确认'}；功能结果与清理分别记录。`
        : undefined;
    const calculationLine = facts?.calculation_engine
      ? `已由 ${safeText(facts.calculation_engine)} 实际计算，并完成保存后重开读回。`
      : documentEditor.result?.document?.calculation === 'not_recalculated'
        ? '文件模式：公式未重算，结果须由 Excel 验证。'
        : undefined;
    const output = documentEditor.lastResult?.output || documentEditor.result?.output;
    resolvedDocEditor = {
      open: true,
      sessionId: safeText(documentEditor.sessionId),
      creating: documentEditor.creating || null,
      fileName: safeText(documentEditor.file?.name || '文档'),
      format: safeText(documentEditor.result?.format || documentEditor.creating || ''),
      revision: safeText(documentEditor.result?.sha256 || ''),
      busy: Boolean(documentEditor.busy),
      error: documentEditor.error ? safeText(documentEditor.error) : undefined,
      statusLine: facts
        ? `${safeText(facts.status)} · ${facts.mode === 'native' ? '本机操作' : '文件处理'} · ${safeText(facts.last_completed_step || facts.diagnostics?.last_completed_step || facts.code || '')}`
        : undefined,
      cleanupLine,
      calculationLine,
      downloadUrl: output?.url ? safeText(output.url) : undefined,
      downloadName: output?.name ? safeText(output.name) : undefined,
      targets,
      draft: documentEditor.draft || null,
    };
  }

  let resolvedSessionMenu = null;
  if (sessionMenu && sessionMenu.id) {
    const targetSessionId = safeText(sessionMenu.id);
    const menuSession = asObjectArray(sessions).find((item) => safeText(item.id) === targetSessionId);
    if (menuSession) {
      const menuSessionId = safeText(menuSession.id);
      const running = ['running', 'queued', 'pending', 'waiting', 'waiting_approval', 'awaiting_approval', 'waiting_input', 'busy', 'cancelling'].includes(menuSession.status);
      const pinned = Boolean(
        asObjectArray(navigation?.metadata?.pinned).some(
          (entity) => entity.kind === 'session' && safeText(entity.id) === menuSessionId,
        ),
      );
      const navLoaded = Boolean(navigation?.loaded);
      const navBusy = Boolean(navigation?.busy);
      const move = sessionMenu.move
        ? {
            left: Number(sessionMenu.move.left || 8),
            top: Number(sessionMenu.move.top || 8),
            width: Number(sessionMenu.move.width || 232),
            currentProjectId: safeText(menuSession.project_id || 'default'),
            projects: asObjectArray(navigation?.projects)
              .filter((p) => !p.archived)
              .map((p) => ({
                id: safeText(p.id),
                name: safeText(p.name || p.id),
                disabled: navBusy,
              })),
          }
        : null;
      resolvedSessionMenu = {
        open: true,
        sessionId: menuSessionId,
        sessionMenuTargetId: menuSessionId,
        returnFocusSelector: `[data-session-menu="${menuSessionId}"]`,
        left: Number(sessionMenu.left || 8),
        top: Number(sessionMenu.top || 8),
        running,
        pinned,
        disabled: navBusy || !navLoaded,
        hasNavigation: Boolean(navigation),
        move,
      };
    }
  }

  let resolvedScenario = null;
  if (scenarioState && scenarioState.open) {
    const items = asObjectArray(scenarioState.items).map((item) => ({
      id: safeText(item.id),
      name: safeText(item.name || item.id),
      description: item.description ? safeText(item.description) : undefined,
      coverage: asArray(item.coverage).map((c) => safeText(c)),
      steps: asArray(item.steps).map((s) => safeText(s)),
      examples: asArray(item.examples).map((ex) => ({ question: safeText(ex?.question || '') })),
      expectedArtifacts: asArray(item.expected_artifacts).map((a) => safeText(a)),
      subjectKinds: item.subject_kinds ? asArray(item.subject_kinds).map((k) => safeText(k)) : undefined,
      requiredInputs: asArray(item.required_inputs).map((r) => safeText(r)),
      packId: item.pack_id ? safeText(item.pack_id) : undefined,
      capabilities: asObjectArray(item.capabilities).map((c) => ({
        id: safeText(c.id),
        available: Boolean(c.available),
        version: c.version != null ? safeText(c.version) : undefined,
        executionStatus: c.execution_status ? safeText(c.execution_status) : undefined,
        code: c.code ? safeText(c.code) : undefined,
      })),
    }));
    const rawInputs = scenarioState.inputs || {};
    const frozen = scenarioState.result?.scenario_context;
    const packQualification = scenarioState.preview?.pack_qualification;
    resolvedScenario = {
      open: true,
      loading: Boolean(scenarioState.loading),
      busy: Boolean(scenarioState.busy),
      previewing: Boolean(scenarioState.previewing),
      stale: Boolean(scenarioState.stale),
      restoreBlocked: Boolean(scenarioState.restoreBlocked),
      error: scenarioState.error ? safeText(scenarioState.error) : undefined,
      query: safeText(scenarioState.query || ''),
      selectedId: safeText(scenarioState.selected || ''),
      items,
      inputs: {
        subjectKind: safeText(rawInputs.subject?.kind || 'stock'),
        subjectIdentity: safeText(rawInputs.subject?.identity || ''),
        asOf: safeText(rawInputs.as_of || ''),
        windowStart: rawInputs.window_start ? safeText(rawInputs.window_start) : undefined,
        question: safeText(rawInputs.question || ''),
        questionPreset: rawInputs.question_preset ? safeText(rawInputs.question_preset) : undefined,
        presetQuery: rawInputs.preset_query ? safeText(rawInputs.preset_query) : undefined,
        cutoffAt: rawInputs.cutoff_at ? safeText(rawInputs.cutoff_at) : undefined,
        materialIds: asArray(rawInputs.material_ids).map((m) => safeText(m)),
      },
      observationLocked: Boolean(scenarioState.context?.observation_id),
      materialMode: scenarioState.material_mode === 'sources' ? 'sources' : 'datasets',
      datasets: asObjectArray(scenarioState.datasets).map((d) => ({
        datasetId: safeText(d.dataset_id),
        label: safeText(d.name || d.capability || d.dataset_id),
        asOf: d.as_of ? safeText(d.as_of) : undefined,
      })),
      workspaceMaterialLabel: scenarioState.context?.workspace_material?.file_id
        ? safeText(scenarioState.context.workspace_material.file_id)
        : undefined,
      sourceSession: safeText(scenarioState.sourceSession || ''),
      materialSessions: asObjectArray(scenarioState.context?.material_sessions).map((m) => ({
        id: safeText(m.id),
        title: m.title ? safeText(m.title) : undefined,
      })),
      materialLoading: Boolean(scenarioState.materialLoading),
      sourceIds: asArray(scenarioState.source_ids).map((s) => safeText(s)),
      sourceItems: asObjectArray(scenarioState.sourceItems).map((item) => ({
        key: `${safeText(item.source_session_id)}:${safeText(item.id)}`,
        label: safeText(item.title || '已存原文'),
        selectable: Boolean(item.selectable),
        state: item.reason_code ? safeText(item.reason_code) : item.state ? safeText(item.state) : undefined,
      })),
      sourceError: scenarioState.sourceError ? safeText(scenarioState.sourceError) : undefined,
      previewSummary: packQualification
        ? `${safeText(packQualification.status)} · ${asArray(packQualification.executable_methods).join('、') || '无可执行方法'}`
        : undefined,
      previewBlocked: Boolean(packQualification?.status === 'blocked'),
      requestKey: scenarioState.request?.key ? safeText(scenarioState.request.key) : undefined,
      resultState: scenarioState.result?.state ? safeText(scenarioState.result.state) : undefined,
      resultRequirements: frozen ? asArray(frozen.requirements).map((r) => safeText(r)) : undefined,
      resultAsOf: frozen?.scenario?.inputs?.as_of ? safeText(frozen.scenario.inputs.as_of) : undefined,
      resultIdentity: frozen?.scenario?.inputs?.subject?.identity
        ? safeText(frozen.scenario.inputs.subject.identity)
        : undefined,
    };
  }

  const renameSessionId = renameDialog?.sessionId ? safeText(renameDialog.sessionId) : undefined;
  const deleteSessionId = deleteDialog?.sessionId ? safeText(deleteDialog.sessionId) : '';
  const purgeSessionId = purgeDialog?.sessionId ? safeText(purgeDialog.sessionId) : '';

  return {
    renameDialog: renameDialog?.open
      ? {
          open: true,
          sessionId: renameSessionId,
          sessionMenuTargetId: renameSessionId,
          returnFocusSelector: renameDialog.returnFocusSelector
            ? safeText(renameDialog.returnFocusSelector)
            : renameSessionId
              ? `[data-session-menu="${renameSessionId}"]`
              : undefined,
          title: safeText(renameDialog.title || ''),
          error: renameDialog.error ? safeText(renameDialog.error) : undefined,
          busy: Boolean(renameDialog.busy),
        }
      : null,
    deleteDialog: deleteDialog?.open
      ? {
          open: true,
          sessionId: deleteSessionId,
          sessionMenuTargetId: deleteSessionId || undefined,
          returnFocusSelector: deleteDialog.returnFocusSelector
            ? safeText(deleteDialog.returnFocusSelector)
            : deleteSessionId
              ? `[data-session-menu="${deleteSessionId}"]`
              : undefined,
          sessionTitle: safeText(deleteDialog.sessionTitle || '未命名会话'),
          error: deleteDialog.error ? safeText(deleteDialog.error) : undefined,
          busy: Boolean(deleteDialog.busy),
        }
      : null,
    purgeDialog: purgeDialog?.open
      ? {
          open: true,
          sessionId: purgeSessionId,
          sessionMenuTargetId: purgeSessionId || undefined,
          returnFocusSelector: purgeDialog.returnFocusSelector
            ? safeText(purgeDialog.returnFocusSelector)
            : purgeSessionId
              ? `[data-purge-session="${purgeSessionId}"]`
              : undefined,
          sessionTitle: safeText(purgeDialog.sessionTitle || '未命名会话'),
          error: purgeDialog.error ? safeText(purgeDialog.error) : undefined,
          busy: Boolean(purgeDialog.busy),
        }
      : null,
    documentEditor: resolvedDocEditor,
    projectEditor: projectEditor?.open
      ? {
          open: true,
          id: projectEditor.id ? safeText(projectEditor.id) : null,
          name: safeText(projectEditor.name || ''),
          busy: Boolean(projectEditor.busy),
          error: projectEditor.error ? safeText(projectEditor.error) : undefined,
        }
      : null,
    sessionMenu: resolvedSessionMenu,
    scenarioPanel: resolvedScenario,
    onRenameChange,
    onRenameSubmit,
    onRenameCancel,
    onDeleteConfirm,
    onDeleteCancel,
    onPurgeConfirm,
    onPurgeCancel,
    onDocumentCreateSubmit,
    onDocumentEditSubmit,
    onDocumentDraftChange,
    onDocumentTargetChange,
    onDocumentClose,
    onProjectEditorChange,
    onProjectEditorSubmit,
    onProjectEditorClose,
    onSessionMenuAction,
    onSessionMenuHoverMove,
    onSessionMenuClose,
    onScenarioFieldChange,
    onScenarioPreview,
    onScenarioFreeze,
    onScenarioLookup,
    onScenarioOpen,
    onScenarioIndependent,
    onScenarioClose,
  };
}
