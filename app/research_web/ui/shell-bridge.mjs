import {
  completionStamp,
  orderedProjects,
  recentNavigationSessions,
} from './conversation-navigation.mjs';
import { isRunning, sessionHash } from './core.mjs';
import { escapeHTML as e } from './markdown.mjs';
import { moduleKey, moduleTitle, secondaryEntries } from './module-navigation.mjs';
import { researchSessionPage } from './qa-navigation.mjs';
import { renderWorkflowPlan } from './capabilities.mjs';
import { renderResearchPanel } from './research-report.mjs';
import {
  filterGlobalSearch,
  primaryRailModel,
  renderLockedWorkflowSummary,
  renderPrimaryRail,
} from './shell.mjs';
import { renderActivities, renderDatasets, renderFiles, renderDelivery, statusText, documentCreationPayload, documentEditValue, documentTargets } from './views.mjs';
import { projectMenuPosition } from './conversation-menus.mjs';
import { moveStepWithFeedback, newWorkflowStep } from './capability-editor.mjs';
import { capabilityWorkspaceHash } from './capability-workspace.mjs';
import { reportHref } from './report-workspace.mjs';
import { startWorkbenchQuery } from './workbench.mjs';
import { intelWorkspaceModel } from './intel-bridge.mjs';
import { simulationWorkspaceModel } from './simulation-bridge.mjs';
import { skillsWorkspaceModel, reportsWorkspaceModel } from './skills-reports-bridge.mjs';
import {
  operationsWorkspaceModel,
  progressWorkspaceModel,
  accountHistoryWorkspaceModel,
  overlaysHostModel,
} from './ops-bridge.mjs';

export {
  intelWorkspaceModel,
  simulationWorkspaceModel,
  skillsWorkspaceModel,
  reportsWorkspaceModel,
  operationsWorkspaceModel,
  progressWorkspaceModel,
  accountHistoryWorkspaceModel,
  overlaysHostModel,
};

const PAGE_LABELS = {
  fingpt: 'FinGPT',
  claw: 'Claw',
  qa: 'FinGPT',
  specialist: '专业协作',
};

const SESSION_BADGE_LABELS = {
  claw: 'CLAW',
  qa: 'FinGPT',
  specialist: '专业协作',
};

export function searchResultsModel(query, sessions = [], skills = [], { native = null } = {}) {
  const queryText = String(query || '').trim();
  const isClawNative = native?.mode === 'claw';
  if (!queryText && !isClawNative) {
    return {
      isClawNative: false,
      pending: false,
      error: '',
      unavailableCount: 0,
      hasMore: false,
      heading: '',
      emptyText: '',
      sessions: [],
      capabilities: [],
    };
  }
  const current = isClawNative && native?.query === queryText;
  const nativeItems = current ? native.items || [] : [];
  const snippets = new Map(nativeItems.map((item) => [item.id, item.snippet]));
  const results = queryText
    ? filterGlobalSearch(
        query,
        native ? (sessions || []).filter((item) => item.mode === 'claw') : sessions,
        skills,
      )
    : (sessions || [])
        .filter((item) => item.mode === 'claw')
        .slice(0, 8)
        .map((item) => ({ kind: 'session', item }));
  const known = new Set(results.filter((row) => row.kind === 'session').map((row) => row.item.id));
  for (const item of nativeItems) {
    if (!known.has(item.id)) {
      results.push({ kind: 'session', item });
      known.add(item.id);
    }
  }

  const sessionRows = [];
  const capabilityRows = [];
  for (const { kind, item } of results) {
    if (kind === 'session') {
      sessionRows.push({
        id: String(item.id || ''),
        title: item.title || '未命名会话',
        href: sessionHash(item),
        pageLabel: PAGE_LABELS[researchSessionPage(item)] || '研究',
        snippet: snippets.has(item.id) ? String(snippets.get(item.id) || '') : undefined,
      });
    } else {
      const detailAttr =
        kind === 'tool'
          ? 'data-tool-detail'
          : kind === 'data'
            ? 'data-data-capability-detail'
            : kind === 'report-workflow'
              ? 'data-report-workflow-detail'
              : item.enabled === false
                ? 'data-skill-detail'
                : 'data-skill-shortcut';
      capabilityRows.push({
        kind,
        id: String(item.id || ''),
        name: String(item.name || ''),
        description: item.description || '此能力未提供描述。',
        detailAttr,
      });
    }
  }

  const hasResults = sessionRows.length > 0 || capabilityRows.length > 0;
  return {
    isClawNative,
    pending: Boolean(current && native.pending),
    error: current && native.error ? String(native.error) : '',
    unavailableCount: current && !native.pending && native.unavailable_count > 0 ? Number(native.unavailable_count) : 0,
    hasMore: Boolean(current && native.has_more),
    heading: !queryText && hasResults ? '最近 Claw 会话' : '',
    emptyText: !hasResults ? '没有匹配的真实会话或能力。' : '',
    sessions: sessionRows,
    capabilities: capabilityRows,
  };
}

export function topbarModel({
  secondaryOpen = false,
  route = null,
  page = 'fingpt',
  settingsSection = '',
  canManageNews = true,
  account = globalThis.__RWB_ACCOUNT__ || null,
  detail = null,
  runtimeLabel = '',
  runtime = null,
  search = '',
  sessions = [],
  skills = [],
  searchOpen = false,
  nativeSearch = null,
  contextOpen = false,
  nativeFinGPTEntry = false,
} = {}) {
  let runtimeStatus = null;
  if (runtime && (!runtime.connected || runtime.credential_configured === false)) {
    const [label, tone] = runtime.connected
      ? ['需要配置模型', 'warning']
      : runtime.health_check_passed
        ? ['研究服务连接中', 'warning']
        : ['研究服务不可用', 'danger'];
    runtimeStatus = {
      label,
      tone,
      title: String(runtime.message || runtimeLabel || label),
    };
  }
  const activeRoute = route || { page };
  const activePage = activeRoute.page || page;
  const moduleLabel = moduleTitle(activeRoute);
  let sectionLabel = '';
  if (!['fingpt', 'claw', 'qa', 'specialist'].includes(activePage)) {
    const activeEntry = secondaryEntries(activeRoute, { account, canManageNews, settingsSection })
      .find((entry) => entry.active);
    if (activeEntry?.label && activeEntry.label !== moduleLabel) {
      sectionLabel = activeEntry.label;
    }
  }
  const hasContextControl = Boolean(
    detail && ['fingpt', 'claw', 'qa', 'specialist'].includes(activePage),
  );
  return {
    secondaryOpen: Boolean(secondaryOpen),
    searchOpen: Boolean(searchOpen),
    searchQuery: String(search || ''),
    breadcrumb: moduleLabel ? { moduleLabel, sectionLabel } : null,
    hasContextControl,
    hasSidebarControl: !nativeFinGPTEntry,
    contextOpen: Boolean(contextOpen),
    runtimeStatus,
    searchResults: searchResultsModel(search, sessions, skills, { native: nativeSearch }),
  };
}

function toSessionRowModel(session, currentSessionId, openMenuId) {
  const active = currentSessionId === session.id;
  const busy = ['running', 'busy'].includes(session.status);
  const title = session.title || '未命名会话';
  const status = session.waitingForAnswer ? 'waiting_input' : session.status;
  const statusLabel = statusText(status);
  const glyph =
    status === 'waiting_input' || ['waiting_approval', 'awaiting_approval'].includes(status)
      ? 'question'
      : busy
        ? 'spinner'
        : status === 'completed'
          ? 'completedCircle'
          : ['failed', 'cancelled', 'interrupted'].includes(status)
            ? 'close'
            : 'history';
  const showStatusMarker = !(status === 'completed' && session.completionSeen);
  return {
    id: String(session.id || ''),
    href: sessionHash(session),
    title,
    statusLabel: statusLabel || '',
    glyph,
    isExecuting: Boolean(busy && status !== 'waiting_input'),
    showStatusMarker,
    active,
    menuOpen: openMenuId === session.id,
    historyWarning: session.history_warning ? String(session.history_warning) : undefined,
  };
}

export function sidebarModel({
  route = {},
  sessions = [],
  qaSessions = [],
  workspaces = [],
  selectedWorkspace = '',
  collapsed = false,
  mobileOpen = false,
  detail = null,
  navigation = null,
  openMenuId = null,
  canManageNews = true,
  settingsSection = '',
  account = globalThis.__RWB_ACCOUNT__ || null,
  nativeFinGPTEntry = false,
} = {}) {
  if (nativeFinGPTEntry) return { mode: 'hidden' };
  const page = route.page || 'fingpt';
  if (['qa', 'specialist'].includes(page)) {
    const specialist = page === 'specialist';
    const title = specialist ? '专业协作' : 'FinGPT';
    const selected = route.sessionId || null;
    const links = [
      { href: `#/${page}`, label: '新建研究', active: false },
      ...qaSessions.map((item) => ({
        href: sessionHash(item),
        label: item.title || '未命名研究',
        active: selected === item.id,
      })),
    ];
    return {
      mode: 'module',
      title,
      ariaLabel: `${title}历史`,
      navAriaLabel: `${title}历史`,
      listClassName: 'qa-history',
      emptyText: qaSessions.length ? '' : '暂无历史研究',
      links,
      collapsed: Boolean(collapsed),
      mobileOpen: Boolean(mobileOpen),
    };
  }

  if (!['fingpt', 'claw'].includes(page)) {
    const title = moduleTitle(route);
    const links = secondaryEntries(route, { account, canManageNews, settingsSection });
    return {
      mode: 'module',
      title,
      ariaLabel: `${title}子页面`,
      navAriaLabel: `${title}视图`,
      links,
      collapsed: Boolean(collapsed),
      mobileOpen: Boolean(mobileOpen),
    };
  }

  const s = navigation || {
    metadata: { mode: page, revision: 0, pinned: [], project_order: [] },
    projects: [],
    view: { expanded: [], limit: 10 },
    loaded: false,
  };
  const label = page === 'claw' ? 'Claw' : 'FinGPT';
  const sessionId = route.sessionId || null;
  const rows = sessions
    .filter((row) => row.mode === page && !row.deleted_at)
    .map((row) => {
      const current =
        row.id === detail?.id
          ? {
              ...row,
              status: detail.status || row.status,
              updated_at: detail.updated_at ?? row.updated_at,
              waitingForAnswer: Boolean(detail.questions?.length),
            }
          : row;
      return {
        ...current,
        completionSeen: s.view.seenCompletions?.[row.id] === completionStamp(current),
      };
    });
  const projects = orderedProjects(s.projects || [], s.metadata);
  const pinnedRaw = (s.metadata?.pinned || []).filter((item) =>
    item.kind === 'session'
      ? rows.some((row) => row.id === item.id)
      : projects.some((project) => project.id === item.id),
  );
  const pinnedProjectIds = new Set(
    pinnedRaw.filter((p) => p.kind === 'project').map((p) => p.id),
  );
  const pinnedSessionIds = new Set(
    pinnedRaw.filter((p) => p.kind === 'session').map((p) => p.id),
  );
  const recent = recentNavigationSessions(rows, projects, s.metadata);

  const toProjectModel = (project) => {
    const expanded = (s.view?.expanded || []).includes(project.id);
    const members = expanded
      ? rows
          .filter(
            (row) =>
              project.id !== 'default' &&
              (row.project_id || 'default') === project.id &&
              !pinnedSessionIds.has(row.id),
          )
          .map((row) => toSessionRowModel(row, sessionId, openMenuId))
      : [];
    return {
      id: String(project.id),
      name: String(project.name || ''),
      expanded,
      pinned: pinnedProjectIds.has(project.id),
      members,
    };
  };

  let projectMenu = null;
  if (s.menu) {
    const activeProject = projects.find((p) => p.id === s.menu);
    if (activeProject) {
      const isPinned = pinnedProjectIds.has(activeProject.id);
      projectMenu = {
        projectId: String(activeProject.id),
        projectName: String(activeProject.name || ''),
        group: isPinned ? 'pinned' : 'project',
        pinned: isPinned,
        position: s.menuPosition || { left: 76, top: 80 },
        busy: Boolean(s.busy),
        mode: page,
      };
    }
  }

  const pinnedItems = pinnedRaw
    .map((item) => {
      if (item.kind === 'project') {
        const proj = projects.find((p) => p.id === item.id);
        return proj ? { kind: 'project', id: proj.id, project: toProjectModel(proj) } : null;
      }
      const sess = rows.find((row) => row.id === item.id);
      return sess
        ? { kind: 'session', id: sess.id, session: toSessionRowModel(sess, sessionId, openMenuId) }
        : null;
    })
    .filter(Boolean);

  const unpinnedProjects = projects
    .filter((p) => !pinnedProjectIds.has(p.id))
    .map(toProjectModel);

  const limit = Number.isInteger(s.view?.limit) ? s.view.limit : 10;
  const recentSessions = recent
    .filter((row, index) => index < limit || isRunning(row.status))
    .map((row) => toSessionRowModel(row, sessionId, openMenuId));

  return {
    mode: 'conversation',
    page,
    label,
    collapsed: Boolean(collapsed),
    mobileOpen: Boolean(mobileOpen),
    clawView: route.clawView || 'sessions',
    workspaces: (workspaces || []).map((w) => ({ id: String(w.id), name: String(w.name || '') })),
    selectedWorkspace: String(selectedWorkspace || ''),
    hasDetail: Boolean(detail),
    busy: Boolean(s.busy),
    loaded: Boolean(s.loaded),
    error: String(s.error || ''),
    collapsedSections: [...(s.view?.collapsedSections || [])],
    pinnedItems,
    projects: unpinnedProjects,
    recentSessions,
    hasMoreRecent: recent.length > limit,
    projectMenu,
  };
}

export function contextPanelModel({
  detail,
  selectedTab = 'activity',
  mobileOpen = false,
  selectedPreview = null,
  busy = false,
  workflow = null,
  researchStage = null,
} = {}) {
  if (!detail) return null;
  const panelHtml = ['plan', 'evidence', 'notes', 'report'].includes(selectedTab)
    ? renderResearchPanel(detail, selectedTab, researchStage)
    : selectedTab === 'datasets'
      ? renderDatasets(detail?.id, detail?.datasets) ||
        '<p class="muted small context-empty">本会话暂无研究资料。</p>'
      : selectedTab === 'files'
        ? `<section class="context-section"><div class="section-heading"><h3>文件</h3>${detail ? `<button class="text-button" data-refresh-files ${busy ? 'disabled' : ''}>刷新</button>` : ''}</div>${renderFiles(detail?.files || [], selectedPreview, { blockReportExports: detail.research_quality?.status === 'invalid' })}</section>`
        : `${renderLockedWorkflowSummary(detail)}${renderDelivery(detail?.delivery)}${renderWorkflowPlan(workflow || detail.capability)}${renderActivities(detail)}`;
  const badgeLabel = SESSION_BADGE_LABELS[researchSessionPage(detail)] || 'FINGPT';
  return {
    mobileOpen: Boolean(mobileOpen),
    badgeLabel,
    selectedTab,
    panelHtml,
  };
}

export function renderLegacyShell({ className, topbar, rail, sidebar, page, context, overlays }) {
  return `<div class="${e(className)}">${topbar}<div class="navigation-column">${renderPrimaryRail(rail)}${sidebar}</div><main id="main" tabindex="-1"><div class="page-content">${page}</div></main>${context}</div>${overlays}`;
}

export { moduleKey, primaryRailModel };


function safeText(value, fallback = '') {
  return value == null ? fallback : String(value);
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function formatPct(value) {
  if (value == null || value === '') return '--';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return `${num > 0 ? '+' : ''}${num.toFixed(2)}%`;
}

function toneFromNumber(value) {
  const num = Number(value);
  if (!Number.isFinite(num) || num === 0) return 'flat';
  return num > 0 ? 'up' : 'down';
}

export function workspaceNoticesModel({ error = '', visibleErrors = [], success = '', labelFor = (k) => k } = {}) {
  const out = [];
  if (error) out.push({ id: 'err-main', tone: 'error', text: String(error) });
  for (const [name, msg] of asArray(visibleErrors)) {
    out.push({ id: `err-${name}`, tone: 'error', text: `${labelFor(name)}：${msg}` });
  }
  if (success) out.push({ id: 'ok-main', tone: 'success', text: String(success) });
  return out;
}

export function fingptWorkspaceModel({
  page = 'fingpt',
  accountNamespace = 'single-user',
  route = {},
  state = {},
  detail = state.detail || null,
  catalog = {},
  contextExpanded = false,
  notices = [],
  quickSkills = [],
  landingRecipes = [],
  specialist = null,
  qaMountHtml = '',
  answerFeedback = null,
  copiedTransient = '',
  slashOpen = false,
  slashItems = [],
  tabbitOpen = false,
  tabbitCandidates = [],
  composerMenu = null,
  clawCommandRows = [],
  questionDrafts = null,
  onSelectSession = undefined,
  onModelChange = undefined,
  onResearchDepthChange = undefined,
  onResearchAsOfChange = undefined,
  onResearchSourceChange = undefined,
  onSelectSkill = undefined,
  onSubmit = undefined,
  onCancel = undefined,
  onNewSession = undefined,
  onPromptChange = undefined,
  onRemoveAttachment = undefined,
  onConfirmSpecialist = undefined,
} = {}) {
  const sessionId = safeText(detail?.id || state.activeSessionId || '');
  const sessionTitle = safeText(detail?.title || state.activeSessionTitle || '');
  const rawSessions = asArray(catalog?.sessions).length ? asArray(catalog.sessions) : asArray(state.sessions);
  const sessions = rawSessions.map((s) => ({
    id: safeText(s?.id),
    title: safeText(s?.title || s?.name || s?.id || '未命名会话'),
    updatedAt: safeText(s?.updated_at || s?.updatedAt),
    mode: safeText(s?.mode || s?.kind),
    active: Boolean(sessionId && s?.id === sessionId),
  }));

  const rawMessages = asArray(detail?.messages).length
    ? asArray(detail.messages)
    : asArray(state.messages || state.rounds);
  const messages = rawMessages.map((msg, idx) => {
    const id = safeText(msg?.id || msg?.message_id || `msg-${idx}`);
    const role = msg?.role === 'user' || msg?.role === 'system' ? msg.role : 'assistant';
    const citations = asArray(msg?.citations).map((c, cIdx) => ({
      id: safeText(c?.id || `${id}-cit-${cIdx}`),
      title: safeText(c?.title || c?.label || c?.url || '引用来源'),
      source: safeText(c?.source || c?.publisher),
      href: c?.href || c?.url ? safeText(c.href || c.url) : undefined,
      publishedAt: safeText(c?.published_at || c?.publishedAt),
      snippet: safeText(c?.snippet || c?.summary),
    }));
    const artifacts = asArray(msg?.artifacts).map((a, aIdx) => ({
      id: safeText(a?.id || `${id}-art-${aIdx}`),
      title: safeText(a?.title || a?.name || '研究产物'),
      kind: safeText(a?.kind),
      format: safeText(a?.format),
      href: a?.href || a?.url ? safeText(a.href || a.url) : undefined,
      summary: safeText(a?.summary),
      previewText: safeText(a?.preview_text || a?.previewText),
      downloadName: safeText(a?.download_name || a?.downloadName),
    }));
    const toolSteps = asArray(msg?.tool_steps || msg?.toolSteps || msg?.steps).map((s, sIdx) => ({
      id: safeText(s?.id || `${id}-step-${sIdx}`),
      name: safeText(s?.name || s?.tool || s?.title || '工具调用'),
      status: safeText(s?.status || 'done'),
      summary: safeText(s?.summary || s?.output_summary),
      detail: safeText(s?.detail),
    }));
    const charts = asArray(msg?.charts).map((ch, chIdx) => ({
      id: safeText(ch?.id || `${id}-chart-${chIdx}`),
      title: safeText(ch?.title),
      kind: ch?.option ? 'echarts' : 'bar',
      labels: asArray(ch?.labels).map((l) => safeText(l)),
      series: asArray(ch?.series),
      option: ch?.option || undefined,
      caption: safeText(ch?.caption),
    }));
    const feedbackValue =
      (answerFeedback && typeof answerFeedback.get === 'function' ? answerFeedback.get(id) : answerFeedback?.[id]) ||
      msg?.feedback ||
      '';
    return {
      id,
      role,
      title: safeText(msg?.title),
      content: safeText(msg?.content || msg?.text || msg?.answer || ''),
      thinking: safeText(msg?.thinking || msg?.reasoning),
      timestamp: safeText(msg?.timestamp || msg?.created_at),
      streaming: Boolean(msg?.streaming),
      stopped: Boolean(msg?.stopped),
      error: msg?.error ? safeText(msg.error) : undefined,
      feedback: ['good', 'bad', 'up', 'down'].includes(feedbackValue) ? feedbackValue : '',
      modelLabel: safeText(msg?.model || msg?.modelLabel),
      citations,
      artifacts,
      toolSteps,
      charts,
      packs: asArray(msg?.packs),
      approvals: asArray(msg?.approvals),
    };
  });

  const rawModelInput = asArray(catalog?.models).length ? asArray(catalog.models) : asArray(state.models);
  const modelOptions = [];
  for (const entry of rawModelInput) {
    if (entry && typeof entry === 'object' && Array.isArray(entry.models)) {
      for (const m of entry.models) {
        const modelId = safeText(typeof m === 'string' ? m : m?.id || m?.name || m?.value);
        if (!modelId) continue;
        modelOptions.push({
          value: JSON.stringify({ provider: entry.provider || 'default', model: modelId }),
          label: safeText(typeof m === 'string' ? m : m?.name || m?.label || modelId),
          disabled: Boolean(m?.disabled),
        });
      }
    } else if (entry) {
      modelOptions.push({
        value: safeText(typeof entry === 'string' ? entry : entry?.id || entry?.value || entry?.name),
        label: safeText(typeof entry === 'string' ? entry : entry?.label || entry?.name || entry?.id),
        disabled: Boolean(entry?.disabled),
      });
    }
  }
  const activeRuntimeModel = safeText(catalog?.runtime?.model || state.model || '');
  const matchedModelOption = modelOptions.find(
    (opt) => opt.value === activeRuntimeModel || opt.label === activeRuntimeModel || opt.value.includes(`"model":"${activeRuntimeModel}"`),
  );
  if (!modelOptions.length) {
    modelOptions.push({ value: activeRuntimeModel || 'default', label: activeRuntimeModel || '默认模型' });
  }

  const resolvedQuickSkills = asArray(quickSkills).length
    ? asArray(quickSkills)
    : asArray(catalog?.capabilities)
        .filter((c) => !c?.kind || c.kind === 'skill')
        .map((c) => ({
          id: safeText(c?.id),
          label: safeText(c?.name || c?.title || c?.id),
          prompt: safeText(c?.description || ''),
          active: Boolean(state.capability?.id && state.capability.id === c?.id),
        }));

  const streaming = Boolean(
    state.streaming ||
      state.busy ||
      state.stopping ||
      (detail &&
        (['running', 'queued', 'cancelling'].includes(detail.status) || detail.can_cancel || detail.can_recheck_stop)),
  );

  const researchDepthOptions = [
    { value: 'quick', label: '快速分析' },
    { value: 'deep', label: '深度研究' },
    { value: 'agent', label: 'Agent 协作' },
    { value: 'specialist', label: '专家深研' },
  ];
  const validModes = new Set(['quick', 'deep', 'agent', 'specialist']);
  const resolvedResearchMode = validModes.has(state.researchMode)
    ? state.researchMode
    : validModes.has(state.researchDepth)
      ? state.researchDepth
      : 'quick';

  const validSources = new Set(['datahub', 'web', 'uploads']);
  const researchSourceOptions = [
    { value: 'datahub', label: 'DataHub' },
    { value: 'web', label: '网页检索' },
    { value: 'uploads', label: '上传资料' },
  ];
  const rawScopes = Array.isArray(state.sourceScope)
    ? state.sourceScope.filter((s) => validSources.has(s))
    : typeof state.researchSourceScope === 'string' && validSources.has(state.researchSourceScope)
      ? [state.researchSourceScope]
      : [];
  const researchSourceScopes = rawScopes.length ? rawScopes : ['datahub', 'web'];

  const rawPendingQuestion = asArray(detail?.questions).find(
    (q) => q && (q.status === 'pending' || (!q.answered && q.status !== 'submitted' && q.status !== 'dismissed')),
  );
  const questionDraftState =
    rawPendingQuestion && questionDrafts && typeof questionDrafts.get === 'function'
      ? questionDrafts.get(JSON.stringify([String(sessionId || ''), String(rawPendingQuestion.id || '')])) || null
      : null;
  const qItems = asArray(rawPendingQuestion?.items);
  const qIndex = questionDraftState && Number.isInteger(questionDraftState.index)
    ? Math.max(0, Math.min(questionDraftState.index, Math.max(0, qItems.length - 1)))
    : 0;
  const mappedPendingQuestion = state.pendingQuestionnaire || (rawPendingQuestion
    ? {
        id: safeText(rawPendingQuestion.id),
        title: safeText(rawPendingQuestion.title || rawPendingQuestion.header || '研究确认'),
        subtitle: safeText(rawPendingQuestion.subtitle || ''),
        status: 'pending',
        activeIndex: qIndex,
        collapsed: Boolean(questionDraftState?.collapsed),
        steps: qItems.map((item, idx) => {
          const itemDraft = questionDraftState?.items?.[idx] || {};
          return {
            id: safeText(item?.id || `q-${idx}`),
            question: safeText(item?.question || item?.header || `问题 ${idx + 1}`),
            multiSelect: item?.multiSelect === true,
            options: asArray(item?.options).map((opt) => ({
              value: safeText(opt?.label || opt?.value),
              label: safeText(opt?.label || opt?.value),
              description: safeText(opt?.description || ''),
            })),
            selected: asArray(itemDraft.selected).map((v) => safeText(v)),
            custom: safeText(itemDraft.custom || ''),
            skipped: Boolean(itemDraft.skipped),
          };
        }),
        fields: qItems.map((item, idx) => ({
          id: safeText(item?.id || `q-${idx}`),
          label: safeText(item?.question || item?.header || `问题 ${idx + 1}`),
          type: 'select',
          options: asArray(item?.options).map((opt) => ({
            value: safeText(opt?.label || opt?.value),
            label: safeText(opt?.label || opt?.value),
          })),
        })),
      }
    : null);

  const sessionApprovals = asArray(detail?.approvals || state.approvals).map((a, idx) => ({
    id: safeText(a?.id || `approval-${idx}`),
    title: safeText(a?.title || '需要你的授权'),
    detail: safeText(a?.detail || ''),
    risk: safeText(a?.risk || ''),
    status: a?.status || 'pending',
  }));

  const resolvedClawCommands = asArray(clawCommandRows).length
    ? asArray(clawCommandRows).map((r, idx) => ({
        id: safeText(r?.value || r?.id || `cm-${idx}`),
        label: safeText(r?.label || r?.title || r?.value || '指令'),
        description: safeText(r?.description || r?.meta || ''),
        disabled: Boolean(r?.disabled),
      }))
    : asArray(state.clawCommandItems);

  const resolvedSlashItems = asArray(slashItems).length
    ? asArray(slashItems)
    : asArray(state.slashItems).length
      ? asArray(state.slashItems)
      : asArray(catalog?.capabilities).map((c) => ({
          id: safeText(c?.id),
          label: safeText(c?.name || c?.title || c?.id),
          command: c?.slug ? `/${safeText(c.slug)}` : undefined,
          description: safeText(c?.description || ''),
        }));
  const resolvedTabbitItems = asArray(tabbitCandidates).length
    ? asArray(tabbitCandidates).map((t, idx) => ({
        id: safeText(t?.tab_id ?? t?.id ?? `tab-${idx}`),
        label: safeText(t?.title || t?.url || '标签页'),
        description: safeText(t?.url || ''),
      }))
    : asArray(state.tabbitItems);

  const pageTitle =
    page === 'qa'
      ? '机构投研快问 (QA)'
      : page === 'specialist'
        ? '专家深度研究 (Specialist)'
        : page === 'claw'
          ? 'Claw 协作会话'
          : 'FinGPT 机构投研对话';

  return {
    page,
    accountNamespace: safeText(accountNamespace || 'single-user'),
    routeHash: safeText(route?.raw || ''),
    title: pageTitle,
    subtitle: safeText(state.sessionSubtitle || ''),
    notices,
    sessionId,
    sessionTitle,
    sessionModel: safeText(detail?.model || activeRuntimeModel || ''),
    contextExpanded: Boolean(contextExpanded),
    canUpgrade: Boolean(detail && detail.mode !== 'claw'),
    upgradeDisabled: Boolean(state.busy || ['running', 'queued', 'cancelling'].includes(detail?.status)),
    sendDisabled: Boolean(state.busy || state.loading || (route?.sessionId && !detail)),
    sessions,
    messages,
    streaming,
    busy: Boolean(state.busy || state.stopping),
    loading: Boolean(state.loading || state.loadingSession),
    error: state.sessionError
      ? safeText(state.sessionError)
      : route?.sessionId && !detail && !state.loading
        ? '暂时无法读取这个会话，请检查连接后重试。'
        : null,
    draft: safeText(state.draft || ''),
    composerKey: safeText(accountNamespace || 'single-user'),
    model: safeText(matchedModelOption?.value || modelOptions[0]?.value || 'default'),
    modelOptions,
    researchDepth: resolvedResearchMode,
    researchDepthOptions,
    researchAsOf: safeText(state.researchAsOf || ''),
    researchSourceScope: researchSourceScopes[0],
    researchSourceScopes,
    researchSourceOptions,
    selectedSkill: safeText(state.skillId || state.selectedSkill || state.capability?.id || ''),
    skillOptions: asArray(catalog?.capabilities || state.skills).map((s) => ({
      value: safeText(s?.id || s?.name),
      label: safeText(s?.label || s?.title || s?.name || s?.id),
    })),
    quickSkills: resolvedQuickSkills,
    slashMenuOpen: Boolean(slashOpen || state.slashMenuOpen),
    slashQuery: safeText(state.slashQuery || ''),
    slashItems: resolvedSlashItems,
    tabbitMenuOpen: Boolean(tabbitOpen || state.tabbitMenuOpen),
    tabbitItems: resolvedTabbitItems,
    clawCommandsOpen: Boolean(composerMenu?.entry || state.clawCommandsOpen),
    clawCommandItems: resolvedClawCommands,
    clawCommandView: safeText(composerMenu?.view || 'root'),
    clawCommandQuery: safeText(composerMenu?.query || ''),
    copiedTransient: safeText(copiedTransient || ''),
    attachments: asArray(state.attachments).map((att, idx) => ({
      id: safeText(att?.id || `att-${idx}`),
      name: safeText(att?.name || att?.filename || '附件'),
      sizeLabel: safeText(att?.sizeLabel || ''),
      kind: safeText(att?.kind || ''),
    })),
    specialist,
    landingRecipes: asArray(landingRecipes),
    researchAttention: asArray(state.researchAttention),
    approvals: sessionApprovals,
    pendingQuestionnaire: mappedPendingQuestion,
    historyQuestionnaires: asArray(state.historyQuestionnaires),
    qaRouteQuery: safeText(route?.qaQuery || ''),
    qaMountHtml,
    onSelectSession,
    onModelChange,
    onResearchDepthChange,
    onResearchAsOfChange,
    onResearchSourceChange,
    onSelectSkill,
    onSubmit,
    onCancel,
    onNewSession,
    onPromptChange,
    onRemoveAttachment,
    onConfirmSpecialist,
  };
}

export function marketWorkspaceModel({
  route = {},
  state = {},
  marketController = null,
  dashboard = {},
  notices = [],
} = {}) {
  const view = ['dashboard', 'overview', 'quotes', 'sectors', 'calendar', 'workbench'].includes(route?.marketView)
    ? route.marketView
    : 'dashboard';
  const tabs = [
    { id: 'dashboard', label: '三市看板', href: '#/market?view=dashboard', active: view === 'dashboard' },
    { id: 'overview', label: '市场总览', href: '#/market?view=overview', active: view === 'overview' },
    { id: 'quotes', label: '实时行情', href: '#/market?view=quotes', active: view === 'quotes' },
    { id: 'sectors', label: '板块热图', href: '#/market?view=sectors', active: view === 'sectors' },
    { id: 'calendar', label: '财经日历', href: '#/market?view=calendar', active: view === 'calendar' },
    { id: 'workbench', label: '每日工作流', href: '#/market?view=workbench', active: view === 'workbench' },
  ];

  const mkt = marketController?.legacy?.state || state.market || {};
  const terminal = state.marketTerminal || {};
  const calendar = marketController?.calendar?.state || state.marketCalendar || {};
  const daily = state.marketDaily || {};
  const sections = mkt.snapshot?.sections || {};

  const overviewPayload = mkt.overview || terminal.overview || sections.quotes?.summary || {};
  const rawBreadth = overviewPayload.breadth || {};
  const advancers = rawBreadth.advancers ?? rawBreadth.up;
  const decliners = rawBreadth.decliners ?? rawBreadth.down;
  const overviewMetrics = [];
  if (advancers != null || decliners != null) {
    overviewMetrics.push({
      label: '涨跌家数',
      value: `${advancers ?? 0} / ${decliners ?? 0}`,
      tone: (advancers ?? 0) >= (decliners ?? 0) ? 'up' : 'down',
    });
  }
  const turnover = overviewPayload.turnover ?? overviewPayload.amount;
  if (turnover != null) {
    overviewMetrics.push({ label: '两市成交额', value: safeText(turnover) });
  }
  for (const item of asArray(overviewPayload.metrics)) {
    overviewMetrics.push({
      label: safeText(item?.label),
      value: safeText(item?.value),
      change: safeText(item?.change),
      tone: item?.tone || 'default',
    });
  }

  const quotesList = asArray(mkt.quotes?.items).length
    ? asArray(mkt.quotes.items)
    : asArray(mkt.quotes?.rows || mkt.quotes || sections.quotes?.rows);
  const quotesColumns = [
    { key: 'code', label: '代码', sortable: true },
    { key: 'name', label: '名称', sortable: true },
    { key: 'price', label: '最新价', align: 'right', sortable: true },
    { key: 'change_pct', label: '涨跌幅', align: 'right', sortable: true },
    { key: 'volume', label: '成交量', align: 'right', sortable: true },
  ];
  const mapRow = (item, idx) => {
    const assetId = safeText(item?.asset || item?.symbol || item?.code || '');
    const symbol = assetId || `row-${idx}`;
    const pct = item?.change_pct ?? item?.changePct ?? item?.pct;
    return {
      id: symbol,
      symbol,
      href: assetId ? `#/assets/${encodeURIComponent(assetId)}` : undefined,
      cells: {
        code: symbol,
        name: safeText(item?.name || symbol),
        price: item?.price != null ? safeText(item.price) : '--',
        change_pct: formatPct(pct),
        volume: item?.volume != null ? safeText(item.volume) : '--',
      },
      toneMap: { change_pct: toneFromNumber(pct), changePct: toneFromNumber(pct) },
    };
  };

  const sectorKind = mkt.kind === 'concept' ? 'concept' : mkt.heatmapMode === 'concept' ? 'concept' : 'industry';
  const sectorPeriod = safeText(mkt.period || mkt.heatmapPeriod || 'today');
  const rawHeatmap = asArray(mkt.sectors?.items).length
    ? asArray(mkt.sectors.items)
    : asArray(sections[sectorKind]?.rows || overviewPayload.sectors || mkt.heatmap);
  const heatmapTiles = rawHeatmap.map((tile, idx) => ({
    id: safeText(tile?.board_id || tile?.id || tile?.code || `sector-${idx}`),
    name: safeText(tile?.name || tile?.sector || '板块'),
    changePct: formatPct(tile?.change_pct ?? tile?.changePct),
    valueLabel: safeText(tile?.net_inflow ?? tile?.main_net ?? tile?.amount ?? ''),
    tone: toneFromNumber(tile?.change_pct ?? tile?.changePct),
    href: '#/market?view=sectors',
  }));

  const flowRowsRaw = asArray(sections[`flows:${sectorKind}:${sectorPeriod}`]?.rows);
  const sectorFlowColumns = asArray(mkt.sectorFlowColumns).length
    ? asArray(mkt.sectorFlowColumns)
    : flowRowsRaw.length
      ? [
          { key: 'name', label: '板块' },
          { key: 'changePct', label: '涨跌幅', align: 'right' },
          { key: 'mainNet', label: '主力净流入', align: 'right' },
        ]
      : [];
  const sectorFlowRows = asArray(mkt.sectorFlowRows).length
    ? asArray(mkt.sectorFlowRows)
    : flowRowsRaw.map((r, idx) => ({
        id: safeText(r?.board_id || `flow-${idx}`),
        cells: {
          name: safeText(r?.name || r?.board_id || '板块'),
          changePct: formatPct(r?.change_pct),
          mainNet: r?.main_net != null ? safeText(r.main_net) : '--',
        },
      }));

  const calendarColumns = [
    { key: 'date', label: '日期' },
    { key: 'market', label: '市场' },
    { key: 'category', label: '分类' },
    { key: 'title', label: '事件' },
    { key: 'impact', label: '重要性' },
  ];
  const calendarDayItems = asArray(calendar.events?.days).flatMap((d) =>
    asArray(d?.items).map((ev) => ({ ...(ev && typeof ev === 'object' ? ev : {}), date: ev?.date || d?.date })),
  );
  const calendarRawItems = calendarDayItems.length
    ? calendarDayItems
    : asArray(calendar.events?.items || calendar.items || calendar.events);
  const calendarRows = calendarRawItems.map((ev, idx) => ({
    id: safeText(ev?.id || `cal-${idx}`),
    cells: {
      date: safeText(ev?.date || ev?.published_at || ev?.occurrence_start || '--'),
      market: safeText(ev?.market || '--'),
      category: safeText(ev?.category || '--'),
      title: safeText(ev?.title || ev?.name || ev?.event || '事件'),
      impact: safeText(ev?.impact || ev?.importance || '--'),
    },
  }));

  const calendarCategory = safeText(calendar.category || 'economic');
  const calendarCategoryOptions = [
    { value: 'economic', label: '经济数据' },
    { value: 'ipo', label: '新股发行' },
    { value: 'notify', label: '交易提醒' },
    { value: 'report', label: '财报发行' },
    { value: 'inst', label: '机构交易' },
  ];
  const calendarMarketOptions = [
    { value: 'all', label: '全部市场' },
    { value: 'ab', label: 'A股' },
    { value: 'hk', label: '港股' },
    { value: 'us', label: '美股' },
  ];
  const calendarSubtypeOptions =
    calendarCategory === 'ipo'
      ? [
          { value: 'ipo_listed', label: '今日上市' },
          { value: 'ipo_subscribe', label: '今日申购' },
          { value: 'ipo_lottery', label: '中签公布' },
        ]
      : calendarCategory === 'notify'
        ? [
            { value: 'notify_attend', label: '股东大会' },
            { value: 'notify_divide', label: '分红派息' },
            { value: 'notify_suspend', label: '停复牌' },
            { value: 'notify_contract', label: '重大经营合同' },
          ]
        : [];

  let resolvedDailyStatus = daily.status || null;
  if (view === 'workbench' && typeof marketController?.bootstrap?.render === 'function') {
    const html = String(marketController.bootstrap.render() || '');
    const stripTags = (s) => safeText(String(s || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' '));
    const groupMeta = [
      { id: 'events', title: '事件与交易日历' },
      { id: 'scores', title: '六维研究证据' },
    ];
    const groups = [];
    const blocks = html.split('<section class="md-initial-group"').slice(1);
    blocks.forEach((blk, idx) => {
      const meta = groupMeta[idx] || { id: idx === 0 ? 'events' : 'scores', title: '工作流分组' };
      const titleMatch = /<h3>(.*?)<\/h3>/s.exec(blk);
      const detailMatch = /<h3>.*?<\/h3><p>(.*?)<\/p>/s.exec(blk);
      const statusMatch = /<p role="status">(.*?)<\/p>/s.exec(blk);
      const previewBtnMatch = /<button[^>]*data-market-daily-action="preview"[^>]*>/i.exec(blk);
      const executeBtnMatch = /<button[^>]*data-market-daily-action="execute"[^>]*>(.*?)<\/button>/is.exec(blk);
      const rangeMatch = /<p>(核对范围：.*?)<\/p>/s.exec(blk);
      const liMatches = [...blk.matchAll(/<li>(.*?)<\/li>/gs)];
      groups.push({
        id: blk.includes('data-market-daily-group="scores"') ? 'scores' : meta.id,
        title: titleMatch ? stripTags(titleMatch[1]) : meta.title,
        detail: detailMatch ? stripTags(detailMatch[1]) : '',
        stage: 'live',
        message: statusMatch ? stripTags(statusMatch[1]) : '',
        canPreview: Boolean(previewBtnMatch && !/\bdisabled\b/i.test(previewBtnMatch[0])),
        canExecute: Boolean(executeBtnMatch && !/\bdisabled\b/i.test(executeBtnMatch[0])),
        executeLabel: executeBtnMatch ? stripTags(executeBtnMatch[1]) : '执行一次性导入',
        rangeText: rangeMatch ? stripTags(rangeMatch[1]) : undefined,
        items: liMatches.map((m) => ({ label: stripTags(m[1]), detail: '' })),
      });
    });
    if (groups.length) {
      resolvedDailyStatus = {
        state: groups.some((g) => g.canExecute) ? 'ready' : 'idle',
        summary: '预检先核对来源与缺口；确认后才导入。这里不会启用采集日程或正式评分。',
        groups,
      };
    }
  }

  const filters = mkt.filters || {};
  const limit = Number(filters.limit || 50);
  const offset = Number(filters.offset || 0);
  const quotesTotalCount = Number(mkt.quotes?.total ?? mkt.quotesTotalCount ?? quotesList.length);
  const quotesTotalPages = Math.max(1, Number(mkt.quotesTotalPages || Math.ceil(quotesTotalCount / limit)));
  const quotesPage = Number(mkt.quotesPage || Math.floor(offset / limit) + 1);

  return {
    marketView: view,
    title: tabs.find((t) => t.id === view)?.label || '市场行情工作台',
    subtitle: '跨市场指数、行业资金与财经日历协同看板',
    notices,
    loading: Boolean(view === 'dashboard' ? dashboard.loading : view === 'calendar' ? calendar.loading : mkt.loading && !mkt.snapshot),
    error: view === 'dashboard' ? dashboard.error : view === 'calendar' ? (calendar.error ? safeText(calendar.error) : null) : mkt.error ? safeText(mkt.error) : null,
    updatedAt: dashboard.updatedAt || safeText(mkt.updatedAt || mkt.snapshot?.market_state?.trade_date || ''),
    replayDate: dashboard.replayDate || null,
    replayMode: Boolean(dashboard.replayMode),
    selectedIndexCode: dashboard.selectedIndexCode || null,
    selectedEventId: dashboard.selectedEventId || null,
    selectedEvent: dashboard.selectedEvent || null,
    tabs,
    indices: dashboard.indices || [],
    detailIndex: dashboard.detailIndex || null,
    timelineDays: dashboard.timelineDays || [],
    dayEvents: dashboard.dayEvents || [],
    calendarMonthLabel: dashboard.calendarMonthLabel || '',
    eventsExpanded: Boolean(dashboard.eventsExpanded),
    dayExpanded: Boolean(dashboard.dayExpanded),
    overviewMetrics,
    overviewChart: terminal.chartPanel || null,
    styleMatrix: asArray(terminal.styleMatrix),
    gainers: asArray(overviewPayload.gainers).map(mapRow),
    losers: asArray(overviewPayload.losers).map(mapRow),
    heatmapMode: sectorKind,
    heatmapPeriod: sectorPeriod,
    heatmapTiles,
    sectorFlowColumns,
    sectorFlowRows,
    marketFlowColumns: asArray(mkt.marketFlowColumns),
    marketFlowHistory: asArray(mkt.marketFlowHistory),
    quotesQuery: safeText(mkt.draftSearch ?? filters.search ?? mkt.quotesQuery ?? ''),
    quotesMarket: safeText(filters.exchange || mkt.quotesMarket || 'all'),
    quotesBoard: safeText(filters.board || mkt.quotesBoard || 'all'),
    quotesSortKey: safeText(filters.sort || mkt.quotesSortKey || ''),
    quotesSortDir: (filters.direction || mkt.quotesSortDir) === 'asc' ? 'asc' : 'desc',
    quotesColumns,
    quotesRows: quotesList.map(mapRow),
    quotesPage,
    quotesTotalPages,
    quotesTotalCount,
    calendarMode: calendar.mode === 'month' ? 'month' : 'week',
    calendarCategory,
    calendarMarket: safeText(calendar.market || 'all'),
    calendarSubtype: safeText(calendar.subtype || 'ipo_listed'),
    calendarCategoryOptions,
    calendarMarketOptions,
    calendarSubtypeOptions,
    calendarColumns,
    calendarRows,
    calendarMonthCells: asArray(calendar.monthCells),
    dailyStatus: resolvedDailyStatus,
  };
}

export function assetWorkspaceModel({
  section = 'assets',
  accountNamespace = 'single-user',
  draftInstanceId = 'default',
  route = {},
  state = {},
  assetState = {},
  assetNewsState = null,
  workbenchQueries = [],
  dataCatalog = {},
  notices = [],
  onSelectTopic = undefined,
  onSelectSymbol = undefined,
  onRefresh = undefined,
  onHandoffToFinGPT = undefined,
} = {}) {
  const observation = assetState.observation || null;
  const rows = assetState.rows || {};
  const symbol = safeText(route?.asset || observation?.asset || '');
  const assetType = safeText(route?.assetType || observation?.asset_type || 'stock');
  const activeTopic = ['overview', 'financials', 'capital', 'holders', 'news', 'announcements', 'materials', 'research'].includes(
    route?.assetView,
  )
    ? route.assetView
    : 'overview';
  const makeTopicHref = (topic) =>
    symbol ? `#/assets?asset=${encodeURIComponent(symbol)}&asset_type=${encodeURIComponent(assetType)}&view=${topic}` : `#/assets?view=${topic}`;
  const topicTabs = [
    { id: 'overview', label: '概览', href: makeTopicHref('overview'), active: activeTopic === 'overview' },
    { id: 'financials', label: '财务', href: makeTopicHref('financials'), active: activeTopic === 'financials' },
    { id: 'capital', label: '资金', href: makeTopicHref('capital'), active: activeTopic === 'capital' },
    { id: 'holders', label: '股东', href: makeTopicHref('holders'), active: activeTopic === 'holders' },
    { id: 'news', label: '资讯', href: makeTopicHref('news'), active: activeTopic === 'news' },
    { id: 'announcements', label: '公告', href: makeTopicHref('announcements'), active: activeTopic === 'announcements' },
    { id: 'materials', label: '资料', href: makeTopicHref('materials'), active: activeTopic === 'materials' },
    { id: 'research', label: '研报', href: makeTopicHref('research'), active: activeTopic === 'research' },
  ];

  const overviewRow = asArray(rows.overview)[0] || {};
  const assetName = safeText(overviewRow.name || overviewRow['简称'] || observation?.name || symbol || '资产工作台');
  const quoteMetrics = [];
  if (overviewRow.price != null) quoteMetrics.push({ label: '最新价', value: safeText(overviewRow.price) });
  if (overviewRow.change_pct != null) {
    quoteMetrics.push({
      label: '涨跌幅',
      value: formatPct(overviewRow.change_pct),
      tone: toneFromNumber(overviewRow.change_pct),
    });
  }
  if (overviewRow.pe_ttm != null) quoteMetrics.push({ label: 'PE(TTM)', value: safeText(overviewRow.pe_ttm) });
  if (overviewRow.pb != null) quoteMetrics.push({ label: 'PB', value: safeText(overviewRow.pb) });

  const topicBlocks = [];
  const pushTableBlock = (id, title, list) => {
    const arr = asArray(list);
    if (!arr.length) return;
    const keys = Object.keys(arr[0]).slice(0, 6);
    topicBlocks.push({
      id,
      title,
      columns: keys.map((k) => ({ key: k, label: k })),
      rows: arr.slice(0, 50).map((row, idx) => ({
        id: `${id}-${idx}`,
        cells: Object.fromEntries(keys.map((k) => [k, safeText(row?.[k], '--')])),
      })),
    });
  };

  if (activeTopic === 'capital') {
    pushTableBlock('capital-activity', '资金流向明细', rows.activity || rows.capital);
    pushTableBlock('capital-margin', '融资融券明细', rows.margin);
  } else if (activeTopic === 'holders') {
    pushTableBlock('holders-summary', '股东结构汇总', rows.holders);
    pushTableBlock('holders-details', '十大股东明细', rows.holder_details);
  } else if (activeTopic === 'announcements') {
    pushTableBlock('announcements-list', '公司公告与事件', rows.events || rows.announcements);
  } else if (activeTopic === 'news') {
    const newsItems = asArray(assetNewsState?.items);
    if (newsItems.length) {
      topicBlocks.push({
        id: 'news-items',
        title: '相关资讯',
        items: newsItems.slice(0, 30).map((item, idx) => ({
          id: safeText(item?.id || `news-${idx}`),
          title: safeText(item?.title || '资讯'),
          meta: safeText(item?.published_at || item?.source || ''),
          summary: safeText(item?.summary || ''),
          href: item?.url || item?.href ? safeText(item.url || item.href) : undefined,
        })),
      });
    }
  } else {
    const topicLabel = topicTabs.find((t) => t.id === activeTopic)?.label || '专题';
    pushTableBlock(`${activeTopic}-table`, `${topicLabel}明细`, rows[activeTopic]);
  }

  const lists = asArray(assetState.watchlists).length ? asArray(assetState.watchlists) : asArray(state.watchlists);
  const rawWatchlistItems = asArray(assetState.watchlistItems).length
    ? asArray(assetState.watchlistItems)
    : lists.flatMap((l) => asArray(l?.items).map((item) => ({ ...item, listName: l?.name })));

  const resolvedSection = ['assets', 'indexes', 'funds', 'bonds'].includes(section) ? section : 'assets';
  const sectionCapabilities = asArray(dataCatalog?.capabilities).filter((cap) => {
    if (resolvedSection === 'indexes') return ['index_data', 'market_bars'].includes(cap?.id);
    if (resolvedSection === 'funds') return cap?.id === 'fund_data';
    return false;
  });
  const latestSectionQuery = asArray(workbenchQueries)
    .filter((q) => q?.section === resolvedSection)
    .reduce((acc, item) => (!acc || (item.created_at || '') > (acc.created_at || '') ? item : acc), null);
  const workbenchItems = asArray(
    latestSectionQuery?.previewRows || state.workbench?.items || state.workbench?.rows,
  );
  const personalNotesRaw = asArray(assetState.personalNotes || assetState.notes).filter(
    (n) => !symbol || !n?.asset || n.asset === symbol,
  );
  const alertsRaw = asArray(assetState.alerts).filter((a) => !symbol || !a?.asset || a.asset === symbol);
  const notificationsRaw = asArray(assetState.notifications).filter(
    (nt) => !symbol || !nt?.asset || nt.asset === symbol,
  );

  return {
    section: resolvedSection,
    accountNamespace: safeText(accountNamespace || 'single-user'),
    draftInstanceId: safeText(draftInstanceId || `${accountNamespace || 'single-user'}:${resolvedSection}`),
    symbol,
    assetType,
    assetIdentity: `${assetType}:${symbol}`,
    assetName,
    marketLabel: safeText(overviewRow.market || observation?.market || ''),
    observationId: safeText(observation?.id || ''),
    activeTopic,
    title: resolvedSection === 'assets' ? assetName : resolvedSection === 'indexes' ? '指数研究工作台' : resolvedSection === 'funds' ? '基金与 ETF 工作台' : '债券研究工作台',
    subtitle: resolvedSection === 'assets' ? 'K 线图谱、财务资金专题与研究笔记联动' : '跨品类标的检索与 FinGPT 协同研究',
    notices,
    loading: Boolean(assetState.loading),
    error: assetState.error ? safeText(assetState.error) : assetState.errors?.workspace ? safeText(assetState.errors.workspace) : null,
    listDrawerOpen: Boolean(assetState.listDrawerOpen),
    moreMenuOpen: Boolean(assetState.moreMenuOpen),
    listsJson: JSON.stringify(lists.map((l) => ({ id: l?.id, name: l?.name }))),
    watchlists: lists.map((l) => ({ id: safeText(l?.id), name: safeText(l?.name || l?.id) })),
    watchlistNames: lists.map((l) => safeText(l?.name || l?.id)).filter(Boolean),
    activeListName: safeText(assetState.activeListName || lists[0]?.name || ''),
    watchlistItems: rawWatchlistItems.map((w) => ({
      symbol: safeText(w?.symbol || w?.asset),
      name: safeText(w?.name || w?.symbol || w?.asset),
      market: safeText(w?.market),
      price: w?.price != null ? safeText(w.price) : undefined,
      changePct: w?.change_pct != null ? formatPct(w.change_pct) : undefined,
      tone: toneFromNumber(w?.change_pct),
      active: (w?.symbol || w?.asset) === symbol,
      listName: safeText(w?.listName || ''),
    })),
    quoteMetrics,
    windMetrics: asArray(assetState.windMetrics),
    windMetricsOpen: Boolean(assetState.windMetricsOpen),
    topicTabs,
    topicBlocks,
    topicLoading: Boolean(assetState.topicLoading),
    topicError: assetState.topicError ? safeText(assetState.topicError) : assetState.errors?.topic ? safeText(assetState.errors.topic) : null,
    personalNotes: personalNotesRaw.map((n, idx) => ({
      id: safeText(n?.id || `note-${idx}`),
      title: safeText(n?.title || n?.asset || '观察笔记'),
      detail: safeText(n?.detail || n?.text || ''),
      updatedAt: safeText(n?.updated_at || n?.updatedAt || ''),
    })),
    alerts: alertsRaw.map((a, idx) => ({
      id: safeText(a?.id || `alert-${idx}`),
      field: safeText(a?.field),
      operator: safeText(a?.operator),
      threshold: a?.threshold ?? '',
      enabled: Boolean(a?.enabled),
      conditionActive: Boolean(a?.condition_active),
    })),
    notifications: notificationsRaw.map((nt, idx) => ({
      id: safeText(nt?.id || `notif-${idx}`),
      field: safeText(nt?.field),
      value: nt?.value ?? '',
    })),
    workbenchQuery: safeText(state.workbenchQuery || ''),
    workbenchHandoffHref: symbol ? `#/fingpt?symbol=${encodeURIComponent(symbol)}` : '#/fingpt',
    fingptHandoffHref: symbol ? `#/fingpt?symbol=${encodeURIComponent(symbol)}` : '#/fingpt',
    workbenchColumns: workbenchItems.length
      ? Object.keys(workbenchItems[0])
          .slice(0, 6)
          .map((k) => ({ key: k, label: k }))
      : [],
    workbenchRows: workbenchItems.map((item, idx) => ({
      id: safeText(item?.symbol || item?.code || item?.asset || `wb-${idx}`),
      symbol: safeText(item?.symbol || item?.code || item?.asset || ''),
      cells: Object.fromEntries(
        Object.keys(item || {})
          .slice(0, 6)
          .map((k) => [k, safeText(item[k], '--')]),
      ),
    })),
    workbenchSummaryCards: asArray(state.workbench?.summaryCards),
    workbenchCapabilities: sectionCapabilities.map((cap) => ({
      id: safeText(cap.id),
      name: safeText(cap.name || cap.id),
      callable: cap.callable !== false,
      description: safeText(cap.description || ''),
      sources: [{ value: 'auto', label: '自动选择' }],
    })),
    workbenchDatasetIds: latestSectionQuery?.dataset?.dataset_id ? [safeText(latestSectionQuery.dataset.dataset_id)] : [],
    workbenchSourceSession: safeText(latestSectionQuery?.session_id || ''),
    workbenchResult: latestSectionQuery
      ? {
          status: safeText(latestSectionQuery.status),
          failureCode: safeText(latestSectionQuery.failure_code || ''),
          provider: safeText(latestSectionQuery.dataset?.provider || latestSectionQuery.dataset?.source || ''),
          resultStatus: safeText(latestSectionQuery.dataset?.status || ''),
          rowCount: latestSectionQuery.dataset?.row_count ?? '',
          asOf: safeText(latestSectionQuery.dataset?.as_of || latestSectionQuery.dataset?.actual_range?.end_date || ''),
        }
      : null,
    onSelectTopic,
    onSelectSymbol,
    onRefresh,
    onHandoffToFinGPT,
  };
}

export function createPhase3ModelBuilders(ctx) {
  const {
    root, api, controller, state, catalog,
    getPageGeneration, getSuccess, setSuccess, getHistoryFilter, setHistoryFilter,
    getWorkbenchBusy, setWorkbenchBusy, getWorkbenchQueries, setWorkbenchQueries, workbenchDrafts, workbenchOwner,
    etfState, getFrameworkState, getFrameworkBot, setFrameworkBot, getCloseFrameworkStream, setCloseFrameworkStream,
    frameworkEmbedBridge, bindFrameworkIframe, loadFrameworkPage, sendFrameworkQuestion, verifyFrameworkQuestion,
    getAutomationFormOpen, setAutomationFormOpen, getAutomationBusy,
    getOperationsRange, setOperationsRange, operationsData, loadOperations,
    getReportWorkflowDetail, getReportPageLoading, getReportPageError, getReportWorkflowBusy,
    reportWorkflowsAllowed, loadReportPage, reportOperations,
    qaActive, visibleSessions, isDossierRoute, render, showRoute, loadCatalog, loadWorkbench, closeProjectEditor, safeLog,
    intelController, discoveryController, hotController, dossierController, eventLabController, strategyController,
    aihotController, capabilityController, capabilityActions, mcpController, automationForms, researchBots,
    clawActions, progress, pluginWorkspace, sessionActions, conversationNavigation, scenarioController,
    reactOverlays, openSessionOverlayDialog,
  } = ctx;

  function buildSyntheticForm(dataset = {}, values = {}) {
    const form = ctx.document.createElement('form');
    for (const [k, v] of Object.entries(dataset)) {
      if (v !== undefined && v !== null) form.dataset[k] = String(v);
    }
    for (const [name, raw] of Object.entries(values || {})) {
      const items = Array.isArray(raw) ? raw : [raw];
      for (const item of items) {
        if (item === undefined || item === null || item === false) continue;
        const input = ctx.document.createElement('input');
        input.type = 'hidden';
        input.name = name;
        input.value = item === true ? 'on' : String(item);
        form.appendChild(input);
      }
    }
    return form;
  }

  async function runWorkbenchSearchQuery(section, payload) {
    if (getWorkbenchBusy()) return;
    const current = workbenchOwner();
    const capId = section === 'market' ? 'search_news' : section === 'industry' ? 'search_research' : 'search_announcements';
    const query = {
      capability: capId,
      source: String(payload?.source || 'auto'),
      parameters: {
        ...(payload?.query ? { query: String(payload.query) } : {}),
        ...(payload?.limit ? { limit: Number(payload.limit) } : {}),
      },
    };
    workbenchDrafts.set(section, query);
    setWorkbenchBusy(true);
    state.error = '';
    render();
    try {
      let record = await startWorkbenchQuery(api, section, query, getWorkbenchQueries(), current);
      if (!current()) return;
      setWorkbenchQueries([...getWorkbenchQueries().filter(item => item.id !== record.id), record]);
      render();
      for (let attempt = 0; attempt < 80 && record.status === 'running' && current(); attempt++) {
        await new Promise(resolve => setTimeout(resolve, 500));
        if (!current()) return;
        record = await api.dataQuery(record.id);
        if (!current()) return;
        setWorkbenchQueries([...getWorkbenchQueries().filter(item => item.id !== record.id), record]);
        render();
      }
      if (record.status === 'completed') setSuccess('真实数据快照已生成，可交给 FinGPT 或 Claw。');
      else if (record.status === 'failed') state.error = `查询失败：${record.failure_code || '未知错误'}`;
    } catch (error) {
      if (current()) state.error = error.message;
      safeLog('business_query_failed', { section, code: error.code || 'request_failed' });
    } finally {
      if (current()) { setWorkbenchBusy(false); render(); }
    }
  }

  async function handoffWorkbenchSearchQuery(mode, section) {
    const latest = [...getWorkbenchQueries()].filter(q => q?.section === section).sort((a, b) => (b?.created_at || 0) - (a?.created_at || 0))[0];
    const datasetId = latest?.dataset?.dataset_id;
    if (getWorkbenchBusy() || !latest?.session_id || !datasetId) return;
    const current = workbenchOwner();
    setWorkbenchBusy(true);
    state.error = '';
    render();
    try {
      const manifest = await api.datasetManifest(latest.session_id, datasetId);
      if (!current()) return;
      if (!manifest.query?.parameters) throw new Error('查询快照缺少原始参数，无法交接。');
      const result = await api.handoff({
        source_session_id: latest.session_id,
        target_mode: mode,
        section,
        dataset_ids: [datasetId],
        context: { section, source: manifest.query.source, parameters: manifest.query.parameters, requested_at: manifest.retrieved_at, as_of: manifest.as_of },
      }, crypto.randomUUID());
      if (!current()) return;
      const destination = result.mode === 'fingpt' && qaActive() ? 'qa' : result.mode;
      ctx.history.pushState(null, '', `#/${destination}?session=${encodeURIComponent(result.session_id)}`);
      const targetTicket = getPageGeneration() + 1;
      await showRoute();
      if (getPageGeneration() !== targetTicket || state.route.page !== destination || state.route.sessionId !== result.session_id) return;
      controller.setDraft(result.draft || '请基于冻结的页面资料继续研究。');
      setSuccess('页面参数和数据集已冻结到新会话，确认草稿后再发送。');
      await loadCatalog(['sessions']);
      if (targetTicket === getPageGeneration()) render();
    } catch (error) {
      if (current()) state.error = error.message;
      safeLog('business_handoff_failed', { section, code: error.code || 'request_failed' });
    } finally {
      if (current()) { setWorkbenchBusy(false); render(); }
    }
  }

  function buildOverlaysModel() {
    const nav = conversationNavigation.state(state.route.page);
    const mode = state.route.page;
    const moveMenuFor = () => {
      const btn = root.querySelector('.session-action-menu [data-nav-move-menu]');
      const rect = btn?.getBoundingClientRect?.() || { left: 8, right: 200, top: 8 };
      const owner = btn?.closest?.('.session-action-menu')?.getBoundingClientRect?.() || rect;
      return projectMenuPosition({ left: owner.left, right: owner.right, top: rect.top }, { width: ctx.window.innerWidth, height: ctx.window.innerHeight });
    };
    return overlaysHostModel({
      renameDialog: reactOverlays.rename ? { open: true, ...reactOverlays.rename } : null,
      deleteDialog: reactOverlays.del ? { open: true, ...reactOverlays.del } : null,
      purgeDialog: reactOverlays.purge ? { open: true, ...reactOverlays.purge } : null,
      documentEditor: reactOverlays.doc,
      projectEditor: nav?.editor ? { open: true, id: nav.editor.id || null, name: nav.editor.name || '', busy: Boolean(nav.busy), error: nav.error || '' } : null,
      sessionMenu: sessionActions.sessionMenu,
      navigation: nav,
      sessions: catalog.sessions,
      activeSessionId: state.detail?.id || null,
      scenarioState: scenarioController.state,
      onRenameChange: (title) => { if (reactOverlays.rename) { reactOverlays.rename.title = title; render(); } },
      onRenameSubmit: async (titleVal) => {
        const dlg = reactOverlays.rename;
        const trimmed = String(titleVal ?? dlg?.title ?? '').trim();
        if (!dlg?.sessionId || !trimmed || dlg.busy) {
          if (dlg) { dlg.error = '会话名称不能为空。'; render(); }
          return;
        }
        dlg.busy = true; dlg.error = ''; render();
        try {
          const result = await api.rename(dlg.sessionId, trimmed);
          if (state.detail?.id === dlg.sessionId) state.detail.title = result.title || trimmed;
          reactOverlays.rename = null;
          setSuccess('会话名称已更新。');
          await loadCatalog(['sessions']);
        } catch (error) { if (reactOverlays.rename === dlg) dlg.error = error.message; }
        finally { if (reactOverlays.rename === dlg) dlg.busy = false; render(); }
      },
      onRenameCancel: () => { reactOverlays.rename = null; render(); },
      onDeleteConfirm: async () => {
        const dlg = reactOverlays.del;
        if (!dlg?.sessionId || dlg.busy) return;
        const removed = catalog.sessions.find(s => s.id === dlg.sessionId) || { id: dlg.sessionId, mode: state.route.page };
        dlg.busy = true; dlg.error = ''; render();
        try {
          await api.deleteSession(removed.id);
          reactOverlays.del = null;
          setSuccess('会话已移至“已删除”，将在 30 天后永久删除。');
          if (state.route.sessionId === removed.id) {
            ctx.history.pushState(null, '', `#/${researchSessionPage(removed)}`);
            await showRoute();
          }
          await loadCatalog(['sessions']);
        } catch (error) { if (reactOverlays.del === dlg) dlg.error = error.message; }
        finally { if (reactOverlays.del === dlg) dlg.busy = false; render(); }
      },
      onDeleteCancel: () => { reactOverlays.del = null; render(); },
      onPurgeConfirm: async () => {
        const dlg = reactOverlays.purge;
        if (!dlg?.sessionId || dlg.busy) return;
        dlg.busy = true; dlg.error = ''; render();
        try {
          await api.purgeSession(dlg.sessionId);
          reactOverlays.purge = null;
          setSuccess('会话及其 DSH 日志、附件、数据集和产物已永久删除。');
          await loadCatalog(['deletedSessions', 'sessions']);
        } catch (error) { if (reactOverlays.purge === dlg) dlg.error = error.message; }
        finally { if (reactOverlays.purge === dlg) dlg.busy = false; render(); }
      },
      onPurgeCancel: () => { reactOverlays.purge = null; render(); },
      onDocumentDraftChange: (patch) => {
        if (!reactOverlays.doc) return;
        reactOverlays.doc.draft = { ...(reactOverlays.doc.draft || {}), ...(patch || {}) };
      },
      onDocumentTargetChange: (targetIndex) => {
        const ed = reactOverlays.doc;
        if (!ed) return;
        const sel = documentTargets(ed.result)[Number(targetIndex)];
        if (sel) {
          ed.draft = { target: Number(targetIndex), value: sel.value ?? '', value_type: typeof sel.value === 'number' ? 'number' : typeof sel.value === 'boolean' ? 'boolean' : 'string', mode: ed.draft?.mode || 'file' };
          render();
        }
      },
      onDocumentCreateSubmit: async (values) => {
        const ed = reactOverlays.doc;
        if (!ed || ed.busy || ed.sessionId !== state.detail?.id) return;
        ed.draft = { ...(values || {}) };
        let body;
        try { body = documentCreationPayload({ ...ed.draft, format: ed.creating }); }
        catch (error) { ed.error = error.message; render(); return; }
        ed.busy = true; ed.error = ''; render();
        try {
          const result = await api.documentOperation(ed.sessionId, body);
          if (reactOverlays.doc !== ed || ed.sessionId !== state.detail?.id) return;
          ed.lastResult = result;
          if (result.status !== 'completed' || !result.output) { ed.error = '生成未完成：' + (result.code || result.status); return; }
          const read = await api.documentOperation(ed.sessionId, { format: body.format, operation: 'read', mode: 'file', file_id: result.output.id });
          if (reactOverlays.doc !== ed || ed.sessionId !== state.detail?.id) return;
          if (read.status !== 'completed') { ed.error = '文件已生成，但读回未完成；可刷新文件列表下载。'; return; }
          ed.creating = null; ed.file = result.output; ed.result = { ...read, output: result.output }; ed.draft = null;
          await showRoute();
        } catch (error) { if (reactOverlays.doc === ed) ed.error = error.message; }
        finally { ed.busy = false; render(); }
      },
      onDocumentEditSubmit: async (values) => {
        const ed = reactOverlays.doc;
        if (!ed || ed.busy || ed.sessionId !== state.detail?.id) return;
        const target = documentTargets(ed.result)[Number(values?.target)];
        if (!target) return;
        const rawVal = String(values?.value ?? '');
        const valType = String(values?.value_type || 'string');
        const opMode = String(values?.mode || 'file');
        const change = { ...target.change };
        if (change.kind === 'cell') {
          try { change.value = documentEditValue(rawVal, valType); }
          catch (error) { ed.error = error.message; render(); return; }
        } else change.text = rawVal;
        ed.draft = { target: Number(values?.target), value: rawVal, mode: opMode, value_type: valType };
        ed.busy = true; ed.error = ''; render();
        try {
          const result = await api.documentOperation(ed.sessionId, { format: ed.result.format, operation: 'modify', mode: opMode, file_id: ed.file.id, expected_sha256: ed.result.sha256, changes: [change] });
          if (reactOverlays.doc !== ed || state.detail?.id !== ed.sessionId) return;
          ed.lastResult = result;
          if (result.status === 'completed' && result.output) {
            const read = await api.documentOperation(ed.sessionId, { format: result.format, operation: 'read', mode: 'file', file_id: result.output.id });
            if (reactOverlays.doc !== ed || state.detail?.id !== ed.sessionId) return;
            if (read.status !== 'completed') { ed.error = '新文件已生成，但读回未完成；原编辑内容仍保留。'; return; }
            ed.file = result.output; ed.result = { ...read, output: result.output }; ed.draft = null;
            await showRoute();
          } else ed.error = `未完成修改：${result.code || result.status}`;
        } catch (error) { if (reactOverlays.doc === ed) ed.error = error.message; }
        finally { ed.busy = false; render(); }
      },
      onDocumentClose: () => { reactOverlays.doc = null; render(); },
      onProjectEditorChange: (name) => { if (nav?.editor) nav.editor.name = name; },
      onProjectEditorSubmit: async (name) => {
        if (!nav?.editor) return;
        const saved = await conversationNavigation.projectSave(mode, name, nav.editor.id);
        if (saved && state.route.page === mode) root.querySelector('[data-nav-project-create]')?.focus({ preventScroll: true });
      },
      onProjectEditorClose: () => closeProjectEditor(),
      onSessionMenuAction: async (action, payload) => {
        const sid = payload?.sessionId;
        if (action === 'rename') { openSessionOverlayDialog('rename', sid); return; }
        if (action === 'delete') { openSessionOverlayDialog('delete', sid); return; }
        if (action === 'open-move' && sessionActions.sessionMenu) {
          sessionActions.sessionMenu.move = moveMenuFor();
          render();
          return;
        }
        if (action === 'pin') {
          const saved = await conversationNavigation.pin(mode, { kind: 'session', id: sid });
          if (saved) conversationNavigation.revealSession(mode, sid, catalog.sessions);
          sessionActions.sessionMenu = null; render();
          return;
        }
        if (action === 'order') {
          await conversationNavigation.reorder(mode, 'pinned', { kind: 'session', id: sid }, Number(payload?.delta));
          sessionActions.sessionMenu = null; render();
          return;
        }
        if (action === 'move-target') {
          const row = catalog.sessions.find(item => item.id === sid && item.mode === mode);
          if (row && (row.project_id || 'default') !== payload?.projectId) {
            const moved = await conversationNavigation.moveSession(mode, row.id, payload.projectId);
            if (moved) conversationNavigation.revealSession(mode, row.id, catalog.sessions);
          }
          sessionActions.sessionMenu = null; render();
        }
      },
      onSessionMenuHoverMove: (open) => {
        if (!sessionActions.sessionMenu) return;
        if (open) {
          if (!sessionActions.sessionMenu.move) {
            sessionActions.sessionMenu.move = moveMenuFor();
            render();
          }
        } else if (sessionActions.sessionMenu.move) {
          sessionActions.sessionMenu.move = null;
          render();
        }
      },
      onSessionMenuClose: () => {
        if (!sessionActions.sessionMenu) return;
        sessionActions.sessionMenu = null;
        render();
      },
      onScenarioFieldChange: (field, value) => {
        if (field === 'source_session') { void scenarioController.selectMaterialSession(value); return; }
        if (field === 'source_browse') { void scenarioController.selectSourceSession(value); return; }
        const nextVal = field === 'material_ids' && Array.isArray(value) && scenarioController.state.context?.workspace_material
          ? [...value, `file:${scenarioController.state.context.workspace_material.file_id}`]
          : value;
        scenarioController.edit(field, nextVal);
      },
      onScenarioPreview: () => void scenarioController.preview(),
      onScenarioFreeze: () => void scenarioController.prepare(),
      onScenarioLookup: () => void scenarioController.lookup(),
      onScenarioOpen: () => void scenarioController.handle({ type: 'click', preventDefault() {}, target: { closest: () => ({ dataset: { scenarioAction: 'open' } }) } }),
      onScenarioIndependent: () => void scenarioController.handle({ type: 'click', preventDefault() {}, target: { closest: () => ({ dataset: { scenarioAction: 'independent' } }) } }),
      onScenarioClose: () => scenarioController.close(),
    });
  }

  function buildEventLabCallbacks() {
    const el = eventLabController;
    const click = (dataset) => el.handle({ type: 'click', target: { closest: (sel) => sel === '.event-lab' ? true : sel === 'button' ? { disabled: false, dataset } : null } });
    const submit = (attr, values, extraDataset = {}) => {
      const form = buildSyntheticForm(extraDataset, values);
      form.setAttribute(attr, '');
      return el.handle({ type: 'submit', preventDefault() {}, target: { closest: (sel) => sel === 'form' ? form : sel === '.event-lab' ? true : null } });
    };
    return {
      onFilterChange: (filters) => { el.state.filters = { ...(filters || {}) }; render(); },
      onApplyFilters: (filters) => { el.state.filters = { ...(filters || {}) }; void el.load(); },
      onSelectEvent: (id, selected) => {
        el.state.selected = selected ? [...new Set([...el.state.selected, id])] : el.state.selected.filter(v => v !== id);
        render();
      },
      onOpenEventDetail: (id) => void click({ eventDetail: id }),
      onConfirmEvent: (ids) => { el.state.selected = ids || []; void click({ eventAction: 'confirm' }); },
      onRejectEvent: (ids) => { el.state.selected = ids || []; void click({ eventAction: 'reject' }); },
      onFreezeEvent: (ids) => { el.state.selected = ids || []; void click({ eventAction: 'freeze' }); },
      onOpenCoverage: () => void click({ eventAction: 'coverage' }),
      onLoadMore: () => void click({ eventAction: 'more' }),
      onCloseDetail: () => void click({ eventAction: 'close' }),
      onViewEventVersions: (id) => void click({ eventVersions: id }),
      onViewEventVersion: (id, revision) => void click({ eventId: id, eventVersion: String(revision) }),
      onViewLatestEvent: (id) => void click({ eventLatest: id }),
      onContinueSource: (jobId) => void click({ sourceNext: jobId }),
      onCreateEvent: (p) => void submit('data-event-create', { title: p.title, category: p.category, occurrence_start: p.occurrenceStart, occurrence_end: p.occurrenceEnd || '', market: p.markets || [], lifecycle: p.lifecycle, description: p.description || '' }),
      onMergeEvents: (p) => void submit('data-event-merge', { title: p.title, reason: p.reason }),
      onReviseEvent: (p) => void submit('data-event-revise', { title: p.title, category: p.category, occurrence_start: p.occurrenceStart, occurrence_end: p.occurrenceEnd || '', date_precision: p.datePrecision, market: p.markets || [], lifecycle: p.lifecycle, description: p.description || '', reason: p.reason }, { eventId: p.eventId, eventRevision: String(p.expectedRevision) }),
      onSplitEvent: (p) => {
        const c = p.children || [];
        void submit('data-event-split', { reason: p.reason, child_0_title: c[0]?.title || '', child_0_occurrence_start: c[0]?.occurrenceStart || '', child_0_occurrence_end: c[0]?.occurrenceEnd || '', child_1_title: c[1]?.title || '', child_1_occurrence_start: c[1]?.occurrenceStart || '', child_1_occurrence_end: c[1]?.occurrenceEnd || '' }, { eventId: p.eventId, eventRevision: String(p.expectedRevision) });
      },
      onRefreshSource: (p) => void submit('data-event-source', { source: p.source, ...(p.year ? { year: p.year } : {}) }),
      onSelectScheduleSource: (sourceId) => { el.state.scheduleSource = sourceId; render(); },
      onSaveSchedule: (p) => void submit('data-event-schedule', { source: p.source, enabled: Boolean(p.enabled), interval_hours: p.intervalHours }),
      onStudyDraftChange: (patch) => {
        el.state.studyDraft ||= {};
        const next = {};
        if ('familyId' in patch) next.family_id = patch.familyId;
        if ('title' in patch) next.title = patch.title;
        if ('indexId' in patch) next.index_id = patch.indexId;
        if ('bundleId' in patch) next.bundle_id = patch.bundleId;
        if ('role' in patch) next.role = patch.role;
        if ('family' in patch) next.family = patch.family;
        if ('rule' in patch) next.rule = patch.rule;
        if ('direction' in patch) next.direction = patch.direction;
        if ('freezeId' in patch) next.freeze_id = patch.freezeId;
        Object.assign(el.state.studyDraft, next);
        render();
      },
      onCreateStudy: (draft) => void submit('data-event-study', { family_id: draft.familyId, title: draft.title, index_id: draft.indexId, bundle_id: draft.bundleId, role: draft.role, family: draft.family, rule: draft.rule, direction: draft.direction, freeze_id: draft.freezeId }),
      onImportStudySource: (kind, values) => {
        const attrMap = { prices: 'data-event-import', calendar: 'data-event-calendar', native: 'data-event-native', link: 'data-event-links' };
        if (attrMap[kind]) void submit(attrMap[kind], values || {});
      },
      onAnalyzeStudy: (id) => void click({ studyAnalyze: id }),
      onPreflightStudy: (id) => void click({ studyPreflight: id }),
      onViewStudyDetail: (id) => void click({ studyDetail: id }),
      onViewStudyHistory: (id) => void click({ studyHistory: id }),
      onViewStudyRun: (id) => void click({ studyRun: id }),
      onToggleStudySelection: (id, selected) => {
        el.state.studySelection = selected ? [...new Set([...(el.state.studySelection || []), id])] : (el.state.studySelection || []).filter(v => v !== id);
        render();
      },
      onSealStudies: (ids) => void submit('data-event-seal', { study_id: ids || [] }),
      onEvaluateBatch: (batchId, ack) => void submit('data-event-evaluate', { batch_id: batchId, acknowledge: Boolean(ack) }),
      onRunStudy: (p) => void submit('data-event-score', { inputs_id: p.inputsId, validation_id: p.validationId || '', overlay_id: p.overlayIds || [] }),
      onViewScoreDetail: (id) => void click({ scoreDetail: id }),
    };
  }

  function buildIntelModel() {
    const ev = buildEventLabCallbacks();
    const disClick = (action, id = '') => discoveryController.handle({ type: 'click', preventDefault() {}, target: { closest: (sel) => sel === '.discovery-page' ? true : sel === '[data-discovery-action]' ? { dataset: { discoveryAction: action, id: String(id), index: String(id) } } : null, matches: () => false } });
    const hotDsMap = { channelId: 'channel', sort: 'sort', eventId: 'event', runId: 'run', briefId: 'brief', version: 'version', followId: 'follow', planId: 'plan', sourceId: 'source' };
    const dossierClick = (action, extra = {}) => dossierController.handle({ type: 'click', preventDefault() {}, target: { closest: (sel) => sel === '[data-dossier-workspace]' ? true : sel === '[data-dossier-action]' ? { dataset: { dossierAction: action, ...extra } } : null } });
    return intelWorkspaceModel({
      route: state.route,
      state,
      intelController,
      discoveryController,
      dossierController,
      hotController,
      eventResearch: eventLabController,
      aihotState: aihotController.state,
      catalog,
      workbench: {
        queryDraft: workbenchDrafts.get(state.route.section || 'market'),
        queries: getWorkbenchQueries(),
        busy: getWorkbenchBusy(),
      },
      notices: [],
      callbacks: {
        onEventFilterChange: ev.onFilterChange,
        onEventApplyFilters: ev.onApplyFilters,
        onEventSelect: ev.onSelectEvent,
        onEventOpenDetail: ev.onOpenEventDetail,
        onEventConfirm: ev.onConfirmEvent,
        onEventReject: ev.onRejectEvent,
        onEventFreeze: ev.onFreezeEvent,
        onEventOpenCoverage: ev.onOpenCoverage,
        onEventLoadMore: ev.onLoadMore,
        onEventCreate: ev.onCreateEvent,
        onEventMerge: ev.onMergeEvents,
        onEventRevise: ev.onReviseEvent,
        onEventSplit: ev.onSplitEvent,
        onEventViewVersions: ev.onViewEventVersions,
        onEventViewVersion: ev.onViewEventVersion,
        onEventViewLatest: ev.onViewLatestEvent,
        onEventRefreshSource: ev.onRefreshSource,
        onEventSelectScheduleSource: ev.onSelectScheduleSource,
        onEventSaveSchedule: ev.onSaveSchedule,
        onEventContinueSource: ev.onContinueSource,
        onEventCloseDetail: ev.onCloseDetail,
        onRefresh: () => {
          if (state.route.page === 'aihot') void aihotController.refresh();
          else if (isDossierRoute(state.route)) void Promise.all([dossierController.load(), dossierController.state.mode === 'dossiers' ? dossierController.loadDetail() : Promise.resolve()]);
          else if (state.route.intelTab === 'discovery') void disClick('refresh');
          else if (state.route.intelTab === 'hot' || state.route.section === 'hot') void hotController.action({ dataset: { hotAction: 'refresh' } });
          else if (state.route.intelTab === 'search') void loadWorkbench();
          else { intelController.cancel(); void intelController.load({ refresh: true }); }
        },
        onIntelFilterChange: (patch = {}) => {
          Object.assign(intelController.state, patch);
          intelController.state.limit = 20;
          if ('platform' in patch) intelController.state.account = 'all';
          if ('impact' in patch) {
            intelController.cancel(); intelController.closeDetail();
            const cur = intelController.state.entries?.[intelController.state.tab];
            if (cur) cur.data = null;
            void intelController.load();
          } else render();
        },
        onIntelStockSubmit: (code) => {
          intelController.state.code = String(code || '').trim();
          intelController.state.stockError = /^[0-9]{6}$/.test(intelController.state.code) ? '' : '请输入六位 A 股代码，例如 600519。';
          if (!intelController.state.stockError) {
            intelController.cancel(); intelController.state.limit = 20;
            const cur = intelController.state.entries?.[intelController.state.tab];
            if (cur) cur.data = null;
            void intelController.load();
          } else render();
        },
        onIntelAction: (action, id) => {
          if (action === 'refresh') { intelController.cancel(); void intelController.load({ refresh: true }); }
          else if (action === 'event' || action === 'report') void intelController.openDetail(action, id);
          else if (action === 'close') intelController.closeDetail();
          else if (action === 'detail-retry') void intelController.openDetail(intelController.state.detailKind, intelController.state.detailId);
          else if (action === 'more') { intelController.state.limit = Number(intelController.state.limit || 20) + 20; render(); }
          else if (action === 'wsc-more') void intelController.load({ more: true });
          else if (action === 'industry') { intelController.state.industry = id || ''; intelController.state.limit = 20; render(); }
          else if (action === 'report-prev' || action === 'report-next') {
            intelController.cancel(); intelController.closeDetail();
            const cur = intelController.state.entries?.[intelController.state.tab];
            if (cur) { cur.offset = Math.max(0, (cur.offset || 0) + (action === 'report-next' ? 20 : -20)); cur.data = null; }
            void intelController.load();
          } else if (action === 'handoff') {
            const title = intelController.state.detail?.event?.title || intelController.state.detail?.title || '';
            const dest = qaActive() ? 'qa' : 'fingpt';
            ctx.history.pushState(null, '', `#/${dest}`);
            void showRoute().then(() => {
              if (title) controller.setDraft(`请基于外部情报「${title}」核查相关研究依据与后续影响。`);
              render();
            });
          }
        },
        onDiscoveryAction: (action, id) => void disClick(action, id),
        onDiscoveryFilterChange: (key, value) => {
          if (key === 'query') discoveryController.state.query = String(value || '');
          else if (key === 'publisher') { discoveryController.state.publisher = String(value || ''); discoveryController.state.selected = ''; discoveryController.state.drawer = null; }
          else if (key === 'associationEvent') discoveryController.state.associationEvent = String(value || '');
          else { discoveryController.state.filters[key] = String(value || ''); discoveryController.state.selected = ''; discoveryController.state.drawer = null; }
          render();
        },
        onDiscoveryDraftChange: (field, value) => { discoveryController.editDraft(field, value); render(); },
        onDiscoverySubmit: (kind) => { if (kind === 'research') void discoveryController.prepare(); else void discoveryController.saveTrack(); },
        onHotAction: (action, payload = {}) => {
          const dataset = { hotAction: action };
          for (const [k, v] of Object.entries(payload || {})) if (v !== undefined && v !== null) dataset[hotDsMap[k] || k] = String(v);
          void hotController.action({ dataset });
        },
        onHotSubmit: (formKind, values) => {
          const ds = { hotForm: formKind };
          if (formKind === 'research-execute' && values?.runId) ds.hotRun = String(values.runId);
          const normalizedValues = formKind === 'source' && values
            ? { ...values, useCatalog: values.useCatalog === true || values.useCatalog === 'true' || values.useCatalog === 'on' ? 'on' : false }
            : values;
          void hotController.submit(buildSyntheticForm(ds, normalizedValues));
        },
        onHotSelectMaterial: (materialId, selected) => hotController.selectMaterial(materialId, selected),
        onDossierAction: (action, payload = {}) => {
          if (action === 'refresh') void Promise.all([dossierController.load(), dossierController.state.mode === 'dossiers' ? dossierController.loadDetail() : Promise.resolve()]);
          else if (action === 'select' && payload?.dossierId) { ctx.history.pushState(null, '', `#/assets?view=dossiers&dossier=${encodeURIComponent(payload.dossierId)}`); void showRoute(); }
          else if (action === 'form') { dossierController.state.form = dossierController.state.form === payload?.form ? '' : (payload?.form || ''); dossierController.state.review = null; render(); }
          else if (action === 'archive') void dossierController.mutate('archive', { archived: !dossierController.state.detail?.archived }, (body, options) => api.updateDossier(dossierController.state.id, body, options));
          else if (action === 'scan') void dossierClick('scan');
          else if (action === 'tracking') void dossierController.mutate('tracking', { enabled: dossierController.state.detail?.tracking?.enabled !== true }, (body, options) => api.setDossierTracking(dossierController.state.id, body, options), { close: false });
          else if (action === 'revise') void dossierClick('revise', { id: payload?.recordId || '' });
          else if (action === 'evidence') void dossierController.evidence(payload?.evidenceId);
          else if (action === 'link-preview') void dossierController.evidence(payload?.linkId, 'link');
          else if (action === 'close-preview') { dossierController.state.preview = null; dossierController.state.previewError = ''; render(); }
          else if (action === 'confirm-import' && dossierController.state.review) void dossierController.submit(dossierController.state.review.name, dossierController.state.review.values, { expectedRevision: dossierController.state.review.revision });
          else if (action === 'edit-import') { dossierController.state.review = null; render(); }
          else if (action === 'handoff') void dossierController.prepare({ mode: payload?.mode, action: payload?.action || dossierController.state.forms?.handoff?.action || 'update_view' });
          else if (action === 'more') void dossierController.load({ more: true });
          else if (action === 'timeline-more') void dossierClick('timeline-more');
        },
        onDossierFilterChange: (key, value) => {
          dossierController.state[key] = value;
          if (key === 'handoffAction') { dossierController.state.forms.handoff = { ...(dossierController.state.forms.handoff || {}), action: value }; }
          if (key === 'includeArchived') void dossierController.load();
          else render();
        },
        onDossierSubmit: (formName, values) => {
          if (['evidence', 'link'].includes(formName)) {
            dossierController.state.forms[formName] = values;
            dossierController.state.review = { name: formName, values, revision: dossierController.state.detail?.revision };
            render();
          } else void dossierController.submit(formName, values);
        },
        onSearchSubmit: (payload) => void runWorkbenchSearchQuery(state.route.section || 'market', payload),
        onSearchHandoff: (mode) => void handoffWorkbenchSearchQuery(mode, state.route.section || 'market'),
        onAihotAction: (action, payload = {}) => {
          if (action === 'refresh') void aihotController.refresh();
          else if (action === 'load-month' && payload.month) void aihotController.loadMonth(payload.month);
          else if (action === 'toggle-month' && payload.month) aihotController.toggleMonth(payload.month, payload.open !== 'false');
          else if (action === 'story-view') aihotController.setStoryView({ filter: payload.filter, order: payload.order });
          else if (action === 'load-group') void aihotController.loadGroup();
          else if (action === 'copy') void aihotController.copy(payload.kind || 'link');
          else if (action === 'download') aihotController.download();
          else if (action === 'news-source' && payload.id) void aihotController.management.action('source.detail', { id: payload.id });
          else if (action === 'news-new') { aihotController.management.state.selection = null; aihotController.management.state.draft = null; aihotController.management.state.preview = null; render(); }
          else if (action === 'news-submit' && payload.form) {
            const { form: formKind, ...fields } = payload;
            void aihotController.management.submit(buildSyntheticForm({ newsForm: formKind }, fields));
          }
          else if (action === 'brief' || action === 'handoff') {
            const itemTitle = aihotController.state.detail?.title || aihotController.state.report?.title || 'AI 热点资讯';
            const dest = qaActive() ? 'qa' : 'fingpt';
            ctx.history.pushState(null, '', `#/${dest}`);
            void showRoute().then(() => {
              controller.setDraft(action === 'brief' ? `请整理「${itemTitle}」的研究简报与核查要点。` : `请基于「${itemTitle}」继续深入研究并核实原文来源。`);
              render();
            });
          }
        },
      },
    });
  }

  function buildSimulationModel() {
    const sc = strategyController;
    const stClick = (dataset) => sc.handle({ type: 'click', target: { closest: (sel) => sel === '.strategy-validation' ? true : { dataset } } });
    const fwState = getFrameworkState();
    const fwBot = getFrameworkBot();
    return simulationWorkspaceModel({
      route: state.route,
      state,
      frameworkState: fwState,
      frameworkBot: { ...fwBot, bridgeReady: frameworkEmbedBridge.ready(state.route.frameworkSlug, fwState.data?.snapshot?.revision) },
      frameworkEmbedBridge,
      strategyController,
      eventResearch: eventLabController,
      etfState,
      notices: [],
      callbacks: {
        onRefresh: () => {
          if (state.route.page === 'frameworks') void loadFrameworkPage();
          else if (state.route.simulationView === 'strategies') void stClick({ strategyAction: 'reload' });
          else if (['events', 'scores'].includes(state.route.simulationView)) void eventLabController.load();
          else void loadWorkbench();
        },
        onFrameworkRetry: () => void loadFrameworkPage(),
        onFrameworkAnchor: (anchor) => {
          if (state.route.frameworkTab === anchor) return;
          ctx.history.replaceState(null, '', `#/frameworks/${encodeURIComponent(state.route.frameworkSlug || '')}?tab=${encodeURIComponent(anchor)}`);
          state.route.frameworkTab = anchor;
          render();
        },
        onFrameworkBotOpen: () => {
          if (!frameworkEmbedBridge.ready(state.route.frameworkSlug, getFrameworkState().data?.snapshot?.revision)) return;
          getFrameworkBot().open = true;
          render();
        },
        onFrameworkBotClose: () => {
          const bot = getFrameworkBot();
          if (bot.errorCode === 'framework_snapshot_changed') {
            getCloseFrameworkStream()(); setCloseFrameworkStream(() => {});
            setFrameworkBot({ open: false, mode: 'explain', sessionId: '', detail: null, draft: '', busy: false, error: '', errorCode: '' });
          } else bot.open = false;
          render();
        },
        onFrameworkBotDraftChange: (value) => { getFrameworkBot().draft = value; render(); },
        onFrameworkBotSubmit: (question) => { getFrameworkBot().draft = question; void sendFrameworkQuestion(question); },
        onFrameworkBotVerify: () => void verifyFrameworkQuestion(getFrameworkBot().draft),
        onBindFrameworkIframe: (el, slug, revision) => bindFrameworkIframe(el, slug, revision),
        onEtfReplaySubmit: async (file) => {
          if (getWorkbenchBusy()) return;
          if (!file || file.size > 8 * 1024 * 1024) { state.error = '输入文件须小于 8 MiB'; render(); return; }
          const current = workbenchOwner();
          setWorkbenchBusy(true); state.error = ''; render();
          try {
            const body = JSON.parse(await file.text());
            if (!current()) return;
            const result = await api.etfReplay(body, crypto.randomUUID());
            if (!current()) return;
            etfState.result = result;
            await loadWorkbench();
          } catch (error) { if (current()) state.error = error.message; safeLog('etf_paper_replay_failed'); }
          finally { if (current()) { setWorkbenchBusy(false); render(); } }
        },
        onEtfSelectRun: async (runId) => {
          if (!runId || getWorkbenchBusy()) return;
          const current = workbenchOwner();
          setWorkbenchBusy(true);
          try { const result = await api.etfRun(runId); if (current()) etfState.result = result; }
          catch (error) { if (current()) state.error = error.message; safeLog('etf_paper_detail_failed'); }
          finally { if (current()) { setWorkbenchBusy(false); render(); } }
        },
        onStrategySelectFile: (file) => { sc.state.file = file || null; render(); },
        onStrategyImport: () => void sc.handle({ type: 'submit', preventDefault() {}, target: { closest: () => true, matches: (sel) => sel === '[data-strategy-import]' } }),
        onStrategyDraftChange: (patch) => { Object.assign(sc.state.draft, patch || {}); render(); },
        onStrategyRun: () => void sc.handle({ type: 'submit', preventDefault() {}, target: { closest: () => true, matches: (sel) => sel === '[data-strategy-config]' } }),
        onStrategyReload: () => void stClick({ strategyAction: 'reload' }),
        onStrategySelectRun: (runId) => void stClick({ strategyRun: runId }),
        onStrategySelectRule: (ruleId) => void sc.handle({ type: 'change', target: { closest: () => true, matches: (sel) => sel === '[data-strategy-event-rule]', value: ruleId, dataset: {} } }),
        onStrategyEventsPage: (offset) => void stClick({ strategyOffset: String(offset) }),
        eventLab: buildEventLabCallbacks(),
      },
    });
  }

  function buildSkillsModel() {
    const cap = capabilityController.state;
    const splitLines = (value) => String(value || '').split('\n').map(line => line.trim()).filter(Boolean);
    const syncEditorToState = (draft) => {
      if (!draft) return;
      const prev = cap.editor || {};
      const prevMeta = prev.metadata || {};
      const nextFiles = (draft.files || []).map((f) => ({
        ...f,
        ...(f.reviewed && f.sha256 ? { sha256: f.sha256 } : {}),
      }));
      cap.editor = {
        ...prev,
        name: draft.name,
        slug: draft.slug,
        kind: draft.kind,
        description: draft.description,
        instructions: draft.instructions,
        metadata: {
          ...prevMeta,
          name: draft.name,
          slug: draft.slug,
          description: draft.description,
          category: draft.category,
          scenarios: Array.isArray(draft.scenarios) ? draft.scenarios : splitLines(draft.scenariosText),
          default_formats: draft.defaultFormats || prevMeta.default_formats || [],
          inputs: draft.inputs || [],
          required_tools: draft.requiredTools || prevMeta.required_tools || [],
          dependencies: Array.isArray(draft.dependencies) ? draft.dependencies : splitLines(draft.dependenciesText),
          method_policy: {
            required: splitLines(draft.methodRequiredText),
            recommended: splitLines(draft.methodRecommendedText),
            excluded: splitLines(draft.methodExcludedText),
          },
        },
        steps: (draft.steps || []).map((st) => ({
          client_key: st.clientKey || st.client_key || '',
          type: st.type || '分析',
          title: st.title || '',
          instruction: st.instruction || '',
          skill_id: st.skillId || st.skill_id || null,
          tools: Array.isArray(st.tools) ? [...st.tools] : [],
        })),
        files: nextFiles,
        reviewed_scripts: nextFiles.filter((f) => f.reviewed && f.sha256).map((f) => f.sha256),
      };
    };
    return skillsWorkspaceModel({
      route: state.route, state, catalog,
      capabilityState: { ...cap, automationFormOpen: getAutomationFormOpen() },
      mcpState: mcpController.state,
      automationState: { formOpen: getAutomationFormOpen(), busy: getAutomationBusy() },
      pluginState: { mounted: Boolean(root.querySelector('[data-plugin-workspace]')) },
      notices: [],
      callbacks: {
        onMountPluginHost: (el) => { if (el) pluginWorkspace.sync(); },
        onRefresh: () => void capabilityActions.handleClick({ capRefresh: '' }),
        onKindChange: (kind) => {
          ctx.history.pushState(null, '', capabilityWorkspaceHash(kind || 'skill'));
          void showRoute();
        },
        onViewChange: (view) => {
          if (cap.kindFilter === 'skill' && view === 'plans') { ctx.history.pushState(null, '', '#/automations'); void showRoute(); return; }
          const kindParam = cap.context || cap.kindFilter || 'skill';
          ctx.history.pushState(null, '', capabilityWorkspaceHash(kindParam, view));
          void showRoute();
        },
        onFilterChange: (patch = {}) => { Object.assign(cap, patch); render(); },
        onPreviewEntry: (entry) => {
          if (!entry?.id) return;
          if (entry.kind === 'tool') void capabilityActions.handleClick({ toolDetail: entry.id });
          else if (entry.kind === 'data') void capabilityActions.handleClick({ dataCapabilityDetail: entry.id });
          else void capabilityActions.handleClick({ skillDetail: entry.id });
        },
        onClosePreview: () => { if (!capabilityActions.closePreview({ restoreFocus: false })) capabilityController.close(); },
        onUseEntry: (entry) => {
          if (!entry?.id) return;
          if (entry.kind === 'method') void capabilityActions.handleClick({ useMethod: entry.id });
          else if (entry.kind === 'tool') void capabilityActions.handleClick({ useTool: entry.id });
          else if (entry.kind === 'data') void capabilityActions.handleClick({ useDataTool: entry.toolId || entry.id });
          else void capabilityActions.handleClick({ useSkill: entry.id });
        },
        onManageEntry: async (id) => {
          if (!id) return;
          if (catalog.dataCatalog?.sources?.some(s => s.id === id) || (cap.dataDetail?.id === id && cap.dataDetailKind === 'source')) {
            cap.detail = null; cap.tool = null;
            await capabilityActions.handleClick({ dataSourceDetail: id });
            return;
          }
          if (catalog.dataCatalog?.capabilities?.some(c => c.id === id) || (cap.dataDetail?.id === id && cap.dataDetailKind === 'capability')) {
            cap.detail = null; cap.tool = null;
            const detail = cap.dataDetail?.id === id && cap.dataDetailKind === 'capability'
              ? cap.dataDetail
              : await capabilityController.run(() => api.dataCapability(id));
            if (detail) { cap.dataDetail = detail; cap.dataDetailKind = 'capability'; cap.form = 'manage'; render(); }
            return;
          }
          const tool = catalog.tools?.find(t => t.id === id);
          if (tool) {
            cap.detail = null; cap.dataDetail = null; cap.dataDetailKind = '';
            cap.tool = tool; cap.form = 'manage';
            render();
            return;
          }
          if (cap.detail?.id === id || catalog.capabilities?.some(c => c.id === id)) {
            cap.tool = null; cap.dataDetail = null; cap.dataDetailKind = '';
            if (cap.detail?.id !== id) await capabilityController.open(id);
            if (cap.detail?.id === id) { cap.form = 'manage'; render(); }
          }
        },
        onCreateCapability: (mode) => capabilityController.create(mode),
        onImportCapabilityFile: (file) => void capabilityController.import(file),
        onCancelForm: () => { cap.form = ''; cap.editor = null; capabilityController.close(); },
        onSaveEditorDraft: (draft) => { syncEditorToState(draft); void capabilityController.save(); },
        onEditorAction: (action, payload = {}) => {
          if (!cap.editor) return;
          if (payload?.draft) syncEditorToState(payload.draft);
          const ed = cap.editor;
          const hasSyncedDraft = Boolean(payload?.draft);
          if (action === 'inputAdd' && !hasSyncedDraft) ed.metadata.inputs.push({ name: '', label: '', type: 'text', required: true });
          else if (action === 'inputRemove' && !hasSyncedDraft) ed.metadata.inputs.splice(Number(payload.index), 1);
          else if (action === 'stepAdd' && !hasSyncedDraft) ed.steps.push(newWorkflowStep());
          else if (action === 'stepRemove' && !hasSyncedDraft) ed.steps.splice(Number(payload.index), 1);
          else if (action === 'stepMove') {
            if (!hasSyncedDraft) {
              const fb = moveStepWithFeedback(ed.steps, Number(payload.index), Number(payload.direction));
              ed.steps = fb.steps; cap.stepAnnouncement = fb.announcement;
            }
          } else if (action === 'packageFileAdd' && !hasSyncedDraft) ed.files.push({ path: '', content: '' });
          else if (action === 'packageFileRemove') {
            if (!hasSyncedDraft) ed.files.splice(Number(payload.index), 1);
            ed.reviewed_scripts = [];
          } else if (action === 'reviewScript') {
            void capabilityController.run(async () => {
              const file = ed.files?.[Number(payload.index)];
              if (!file || typeof file.content !== 'string' || !/^scripts\/.*\.py$/.test(file.path)) {
                throw new Error('只可审查当前候选的研究 Python 脚本。');
              }
              const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(file.content));
              file.sha256 = [...new Uint8Array(hash)].map((byte) => byte.toString(16).padStart(2, '0')).join('');
              ed.reviewed_scripts = [...new Set([...(ed.reviewed_scripts || []), file.sha256])];
              cap.success = '已记录你对当前脚本字节的审查确认；仍需保存并检查。';
            });
            return;
          }
          render();
        },
        onSubmitCreation: async (goal) => {
          cap.goal = String(goal || '');
          const result = await controller.createCapabilitySession(cap.kind, cap.goal.trim());
          if (result?.id) { capabilityController.close(); await showRoute(); await loadCatalog(['sessions']); }
        },
        onSubmitCopy: (payload) => { cap.copy = { name: payload?.name || '', slug: payload?.slug || '' }; void capabilityController.copy(); },
        onCapabilityAction: async (id, action) => {
          if (id && cap.detail?.id !== id) await capabilityController.open(id);
          if (action === 'edit') capabilityController.edit();
          else if (action === 'copy') { cap.form = 'copy'; cap.copy = {}; render(); }
          else if (['check', 'publish', 'enable', 'disable'].includes(action)) void capabilityController.action(action);
        },
        onCapabilityVersionAction: async (id, action, version) => {
          if (id && cap.detail?.id !== id) await capabilityController.open(id);
          if (action === 'versions') void capabilityController.versions();
          else if (action === 'versionDetail') void capabilityController.version(Number(version));
          else if (action === 'rollback') void capabilityController.action('rollback', Number(version));
        },
        onProbeSource: (sourceId) => void capabilityActions.handleClick({ probeSource: sourceId }),
        onOpenAutomationForm: (open) => { setAutomationFormOpen(Boolean(open)); render(); },
        onSaveAutomation: (values) => {
          const form = buildSyntheticForm({}, {
            name: values.name, target: values.target, schedule_kind: values.schedule_kind,
            timezone: values.timezone, time: values.time, weekday: values.weekday, day: values.day,
            once_at: values.once_at, channel_id: values.channel_ids || [],
            include_attachments: Boolean(values.include_attachments), input_template: values.input_template,
          });
          void automationForms.saveAutomation(form);
        },
        onAutomationAction: (id, action) => {
          const map = { run: 'runAutomation', enable: 'enableAutomation', disable: 'disableAutomation', delete: 'deleteAutomation', 'retry-run': 'retryAutomationRun', 'migrate-legacy': 'migrateReportSchedule' };
          if (map[action]) void capabilityActions.handleClick({ [map[action]]: id });
        },
        onSaveDeliveryChannel: (values) => void automationForms.saveDeliveryChannel(buildSyntheticForm({}, values)),
        onMCPAction: (action, payload = {}) => {
          if (action === 'sync') void mcpController.handleClick({ mcpSync: '' });
          else if (action === 'retry') void mcpController.handleClick({ mcpMarketRetry: '' });
          else if (action === 'search') void mcpController.loadMarketplace();
          else if (action === 'selectRegistry') void mcpController.handleChange({ dataset: { mcpRegistry: '' }, value: payload.registryId || '' });
          else if (action === 'queryChange') mcpController.handleInput({ dataset: { mcpQuery: '' }, value: payload.query || '' });
          else if (action === 'approveApproval') void mcpController.handleClick({ mcpApprovalApprove: payload.approvalId || '' });
          else if (action === 'denyApproval') void mcpController.handleClick({ mcpApprovalDeny: payload.approvalId || '' });
        },
        onOpenMCPServer: (identity) => void mcpController.handleClick({ mcpServerDetail: '', registryId: identity.registryId, serverName: identity.serverName, serverVersion: identity.serverVersion }),
        onCloseMCPServer: () => mcpController.closeDialog({ restoreFocus: false }),
        onMCPInstallAction: (action, payload = {}) => {
          if (action === 'selectTarget') { mcpController.handleChange({ dataset: { mcpInstallTarget: '' }, value: payload.target || '' }); return; }
          if (action === 'preview') {
            if (payload.target && mcpController.state.installation.target !== payload.target) mcpController.state.installation.target = payload.target;
            void mcpController.handleClick({ mcpInstallPreview: '' });
            return;
          }
          if (action === 'confirm') {
            const form = ctx.document.querySelector('[data-mcp-install-form]');
            const restore = [];
            if (form && payload?.environmentValues) {
              const cb = form.querySelector('[data-mcp-install-confirm]');
              if (cb && typeof payload.confirmed === 'boolean') cb.checked = payload.confirmed;
              for (const input of form.querySelectorAll('[data-mcp-env-value]')) {
                const name = input.dataset.mcpEnvName;
                if (name && Object.hasOwn(payload.environmentValues, name) && !input.value) {
                  input.value = String(payload.environmentValues[name] ?? '');
                  restore.push(input);
                }
              }
            }
            const pending = mcpController.handleClick({ mcpInstallConfirmAction: '' });
            restore.forEach((input) => { input.value = ''; });
            void pending;
            return;
          }
          if (action === 'reset') void mcpController.handleClick({ mcpInstallReset: '' });
          else if (action === 'probe') void mcpController.handleClick({ mcpInstallProbe: '' });
          else if (action === 'enable') void mcpController.handleClick({ mcpInstallEnable: '' });
          else if (action === 'disable') void mcpController.handleClick({ mcpInstallDisable: '' });
          else if (action === 'remove') void mcpController.handleClick({ mcpInstallRemove: '' });
          else if (action === 'authorizeTool') void mcpController.handleClick({ mcpAuthorizeTool: payload.toolName || '' });
          else if (action === 'oauth') void mcpController.handleClick({ mcpOauthStart: '' });
        },
        onMCPToolPolicySubmit: (toolName, payload) => {
          const form = buildSyntheticForm({ mcpToolPolicy: toolName }, { risk_tier: payload.riskTier, allow_unattended: Boolean(payload.allowUnattended) });
          form.setAttribute('data-mcp-tool-policy', toolName);
          void mcpController.handleSubmit(form);
        },
        onMCPPublisherAction: (action, source) => {
          mcpController.state.publisher.source = String(source ?? '');
          void mcpController.handleClick({ mcpPublisherAction: action });
        },
      },
    });
  }

  function buildReportsModel() {
    return reportsWorkspaceModel({
      route: state.route, state,
      reportWorkspace: { items: catalog.reportWorkflows, detail: getReportWorkflowDetail(), loading: getReportPageLoading(), error: getReportPageError(), busy: getReportWorkflowBusy(), allowed: reportWorkflowsAllowed },
      reportOperations, allowed: reportWorkflowsAllowed, loading: getReportPageLoading(), busy: getReportWorkflowBusy(), error: getReportPageError(), notices: [],
      callbacks: {
        onRefresh: () => { if (!getReportWorkflowBusy()) void loadReportPage(); },
        onDirectoryFilterChange: ({ query, status }) => {
          const params = new URLSearchParams({ q: String(query || '').slice(0, 120), status: String(status || 'all') });
          ctx.history.pushState(null, '', `#/reports?${params}`);
          void showRoute();
        },
        onTabChange: (tab) => { ctx.history.pushState(null, '', reportHref(state.route.reportProjectId, tab, tab === 'production' ? state.route.reportRunId : '')); void showRoute(); },
        onSelectRun: (runId) => { ctx.history.pushState(null, '', reportHref(state.route.reportProjectId, state.route.reportTab || 'production', runId)); void showRoute(); },
        onTriggerRun: (projectId, historical) => void reportOperations.handle(historical ? { runHistoricalReportWorkflow: projectId } : { runReportWorkflow: projectId }),
        onCancelRun: (runId) => void reportOperations.handle({ cancelReportRun: runId }),
        onRetryRun: (runId) => void reportOperations.handle({ retryReportRun: runId }),
        onProbeProvider: (providerId) => void reportOperations.handle({ probeReportProvider: providerId }),
        onReportAction: (action, payload = {}) => {
          if (action === 'prepareWeeklyProduction') void reportOperations.handle({ prepareWeeklyProduction: payload?.projectId || state.route.reportProjectId });
          else if (action === 'publishWeeklyProduction') void reportOperations.handle({ publishWeeklyProduction: payload?.version });
        },
        onSaveSchedule: (projectId, values) => void reportOperations.saveSchedule(projectId, {
          kind: values.kind, enabled: Boolean(values.enabled && values.kind !== 'manual'), timezone: 'Asia/Shanghai',
          once_at: values.kind === 'once' ? values.onceAt || null : null,
          weekday: values.kind === 'weekly' ? Number(values.weekday) : null,
          hour: values.kind === 'weekly' ? Number(values.hour) : null,
          minute: values.kind === 'weekly' ? Number(values.minute) : null,
        }),
      },
    });
  }

  function buildOperationsModel(section) {
    const botClick = (attrs, dataset = {}) => researchBots.handle({ type: 'click', target: { closest: (sel) => sel === '[data-research-bots]' ? true : sel === 'button' ? { hasAttribute: (a) => attrs.includes(a), dataset } : null } });
    return operationsWorkspaceModel({
      section, notices: [], route: state.route, catalog,
      researchBotsState: researchBots.state, clawWorkspace: clawActions.workspace,
      operationsRange: getOperationsRange(), operationsData,
      onRefresh: () => {
        if (section === 'research-bots') void researchBots.activate();
        else if (section === 'claw-views') {
          if (state.route.clawView === 'projects') void clawActions.loadProjects();
          else if (state.route.clawView === 'plans') void loadCatalog(['automations', 'automationRuns']);
          else void loadCatalog(['capabilities', 'tools']);
        } else void loadOperations({ force: true });
      },
      onBotNew: () => void botClick(['data-bot-new']),
      onBotCancel: () => void botClick(['data-bot-cancel']),
      onBotDraftChange: (patch) => {
        if (!researchBots.state.draft || !patch) return;
        const d = researchBots.state.draft;
        if ('name' in patch) d.name = patch.name;
        if ('model' in patch) d.model = patch.model;
        d.config ||= {};
        if ('avatar' in patch) d.config.avatar = patch.avatar;
        if ('color' in patch) d.config.color = patch.color;
        if ('intervalMinutes' in patch) d.config.interval_minutes = patch.intervalMinutes;
        if ('objective' in patch) d.config.objective = patch.objective;
        if ('keywordsText' in patch) d.config.keywords = String(patch.keywordsText || '').split(/[,，]/).map(v => v.trim()).filter(Boolean);
        if ('watchlistText' in patch) d.config.watchlist = String(patch.watchlistText || '').split(/[,，]/).map(v => v.trim()).filter(Boolean);
        if ('approvedTools' in patch) d.config.approved_tools = patch.approvedTools;
      },
      onBotSubmit: (draft) => {
        const form = buildSyntheticForm({}, {
          name: draft.name, avatar: draft.avatar, color: draft.color,
          interval_minutes: String(draft.intervalMinutes), objective: draft.objective,
          keywords: draft.keywordsText, watchlist: draft.watchlistText, model: draft.model,
          approved_tools: draft.approvedTools || [], skills: draft.skills || [], arguments: draft.argumentsJson || '{}',
        });
        form.setAttribute('data-bot-form', '');
        const host = ctx.document.createElement('div');
        host.setAttribute('data-research-bots', '');
        host.appendChild(form);
        void researchBots.handle({ type: 'submit', preventDefault() {}, target: form });
      },
      onBotAction: (botId, action) => void botClick([], { botId, botAction: action }),
      onBotCloseHistory: () => void botClick(['data-bot-close-history']),
      onBotOlderHistory: () => void botClick(['data-bot-older-history']),
      onClawProjectSelect: (projectId) => { ctx.history.pushState(null, '', `#/${state.route.page}?view=projects&project=${encodeURIComponent(projectId)}`); void showRoute(); },
      onClawProjectCreate: (name) => {
        const form = buildSyntheticForm({}, { name }); form.setAttribute('data-claw-project-create', '');
        void clawActions.handleSubmit(form);
      },
      onClawProjectRename: (projectId, name) => {
        const form = buildSyntheticForm({ clawProjectUpdate: projectId }, { name }); form.setAttribute('data-claw-project-update', projectId);
        void clawActions.handleSubmit(form);
      },
      onClawProjectArchive: (projectId, archived) => void clawActions.handleClick({ clawProjectArchive: projectId, archived: String(Boolean(archived)) }),
      onClawNewSession: (projectId) => void clawActions.handleClick({ clawNewSession: projectId }),
      onClawMoveSession: (sessionId, projectId) => void clawActions.handleChange({ matches: (sel) => sel === '[data-claw-session-project]', dataset: { clawSessionProject: sessionId }, value: projectId }),
      onClawReferenceTargetChange: (sessionId) => { clawActions.workspace.targetSession = sessionId; render(); },
      onClawReferenceFile: ({ fileId, sourceSessionId, sha256 }) => void clawActions.handleClick({ clawReference: fileId, sourceSession: sourceSessionId, sha256: sha256 || '' }),
      onClawScheduleAction: (action, id) => {
        if (action === 'refresh') void clawActions.handleClick({ clawScheduleRefresh: '' });
        else if (action === 'new-task') { ctx.history.pushState(null, '', '#/claw'); void showRoute(); }
        else if (action === 'edit-in-chat') void clawActions.handleClick({ clawEditTask: id });
        else if (['run', 'enable', 'disable', 'delete'].includes(action)) void capabilityActions.handleClick({ [`${action}Automation`]: id });
      },
      onClawSkillShortcut: (skillId) => void capabilityActions.handleClick({ skillDetail: skillId }),
      onOperationsRangeChange: (range) => { setOperationsRange(range); void loadOperations({ rangeOnly: true }); },
    });
  }

  function buildProgressModel() {
    const progHref = (tab, filters) => {
      const params = new URLSearchParams();
      if (tab === 'changelog') {
        if (filters.kind && filters.kind !== 'all') params.set('kind', filters.kind);
      } else if (filters.status && filters.status !== 'all') params.set('status', filters.status);
      if (filters.month) params.set('month', filters.month);
      if (filters.module) params.set('module', filters.module);
      if (filters.item) params.set('item', filters.item);
      return `#/progress${tab === 'changelog' ? '/changelog' : ''}${params.size ? `?${params}` : ''}`;
    };
    const inSettings = state.route.page === 'settings';
    return progressWorkspaceModel({
      progressState: progress.controller.state, route: state.route, notices: [],
      onTabChange: (tab) => {
        if (inSettings) {
          state.route.progressTab = tab === 'changelog' ? 'changelog' : 'overview';
          state.route.progressItem = '';
          state.route.progressMonth = '';
          render();
          return;
        }
        ctx.location.hash = tab === 'changelog' ? '#/progress/changelog' : '#/progress';
      },
      onFilterChange: (patch = {}) => {
        const next = { status: state.route.progressStatus || 'all', kind: state.route.progressKind || 'all', module: state.route.progressModule || '', item: state.route.progressItem || '', month: state.route.progressMonth || '', ...patch };
        if (inSettings) {
          state.route.progressStatus = next.status;
          state.route.progressKind = next.kind;
          state.route.progressModule = next.module;
          state.route.progressItem = next.item;
          state.route.progressMonth = next.month;
          render();
          return;
        }
        ctx.location.hash = progHref(state.route.progressTab || 'overview', next);
      },
      onSelectTarget: (itemId) => {
        if (inSettings) {
          state.route.progressItem = state.route.progressItem === itemId ? '' : itemId;
          render();
          return;
        }
        const nextHash = progHref(state.route.progressTab || 'overview', { status: state.route.progressStatus || 'all', kind: state.route.progressKind || 'all', module: state.route.progressModule || '', item: itemId, month: '' });
        if (nextHash !== ctx.window.location.hash) ctx.location.hash = nextHash;
        else ctx.document.getElementById(`progress-item-${itemId}`)?.scrollIntoView?.({ block: 'nearest' });
      },
      onRetry: () => void progress.controller.load({ retry: true }),
    });
  }

  function buildAccountHistoryModel() {
    const section = state.route.page === 'account' ? 'account' : 'history';
    return accountHistoryWorkspaceModel({
      section, route: state.route,
      sessions: visibleSessions(catalog.sessions),
      deletedSessions: visibleSessions(catalog.deletedSessions),
      historyFilter: getHistoryFilter(), historyBusy: state.busy,
      historyError: catalog.errors?.sessions || catalog.errors?.deletedSessions || null,
      account: globalThis.__RWB_ACCOUNT__ || null, notices: [],
      onHistoryFilterChange: (query) => { setHistoryFilter(query); render(); },
      onHistoryViewChange: (view) => { ctx.location.hash = view === 'deleted' ? '#/history?view=deleted' : '#/history'; },
      onHistoryModeChange: (mode) => {
        const params = new URLSearchParams();
        if (state.route.historyView === 'deleted') params.set('view', 'deleted');
        if (mode && mode !== 'all') params.set('mode', mode);
        ctx.location.hash = `#/history${params.size ? `?${params}` : ''}`;
      },
      onRenameSession: (id) => openSessionOverlayDialog('rename', id),
      onDeleteSession: (id) => openSessionOverlayDialog('delete', id),
      onPurgeSession: (id) => openSessionOverlayDialog('purge', id),
      onRestoreSession: async (id) => {
        if (state.busy) return;
        state.busy = true; state.error = ''; render();
        try { await api.restoreSession(id); setSuccess('会话已恢复。'); await loadCatalog(['deletedSessions', 'sessions']); }
        catch (error) { state.error = error.message; }
        finally { state.busy = false; render(); }
      },
      onAccountAction: (action) => {
        if (action === 'refresh-history') void loadCatalog([state.route.historyView === 'deleted' ? 'deletedSessions' : 'sessions']);
        else if (action === 'refresh') void loadCatalog(['runtime']);
      },
    });
  }

  return {
    buildOverlaysModel, buildIntelModel, buildSimulationModel, buildSkillsModel,
    buildReportsModel, buildOperationsModel, buildProgressModel, buildAccountHistoryModel,
  };
}
