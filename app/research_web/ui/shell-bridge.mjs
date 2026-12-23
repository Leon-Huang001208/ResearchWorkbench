import { comparableIndexBars, quoteBarContext, formatAssetPrice, overseasMarket, overseasQuoteInfo, reportedNumber } from './asset-format.mjs';
import { detectAssetType, isRegionalIndex, indexAnnualHistory, lookupCatalogAsset, normalizeAssetSymbol, watchlistNavigationSymbol, watchlistEditKey, watchlistSymbol } from './asset-datahub.mjs';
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
import { pickDefaultReportWorkflowId, skillsWorkspaceModel, reportsWorkspaceModel } from './skills-reports-bridge.mjs';
export { pickDefaultReportWorkflowId };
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
  terminalEntry = false,
  selectedTab = 'activity',
  onTabFallback,
  mobileOpen = false,
  selectedPreview = null,
  busy = false,
  workflow = null,
  researchStage = null,
} = {}) {
  if (!detail) return terminalEntry ? {
    mobileOpen: Boolean(mobileOpen), badgeLabel: 'FINGPT', terminalTabs: ['references'],
    selectedTab: 'references', panelHtml: '', showLauncher: selectedTab === null,
  } : null;
  const delivery = detail.delivery;
  const skipDelivery = detail.fingpt_terminal && (delivery?.status === 'not_required' ||
    (delivery?.status === 'verification_failed' && detail.status === 'failed')) &&
    !delivery.required_formats?.length && !delivery.files?.length && !detail.files?.length;
  const report = detail.research_report;
  const reportIssues = [...asArray(report?.issues), ...asArray(detail.research_quality?.issues)];
  const hasReport = report?.sections?.length || report?.presentation?.length || detail.research_report_versions?.length ||
    reportIssues.some(issue => issue !== 'report_missing') || detail.research_quality?.status === 'invalid';
  const hasActivity = detail.activities?.length || detail.subagents?.length || workflow || detail.capability ||
    (delivery && !skipDelivery);
  const hasWorkNotes = detail.fingpt_terminal && asArray(detail.qa_events).some(event =>
    event?.event === 'update' && (['work_note', 'sub_question_done'].includes(event.data?.id) ||
      (['plans', 'sub_question_list'].includes(event.data?.id) && asArray(event.data.content).length)));
  const terminalTabs = detail.fingpt_terminal ? [
    'references',
    ...(hasWorkNotes ? ['workNotes'] : []),
    ...(hasActivity ? ['activity'] : []),
    ...(['available','invalid'].includes(detail.research_plan?.status) || detail.plan || detail.plan_error ? ['plan'] : []),
    ...(detail.research_sources?.length ? ['evidence'] : []),
    ...(report?.notes?.length ? ['notes'] : []),
    ...(hasReport ? ['report'] : []),
    ...(detail.datasets?.length ? ['datasets'] : []),
    ...(detail.files?.length || delivery?.required_formats?.length || delivery?.files?.length ? ['files'] : []),
  ] : undefined;
  const showLauncher = Boolean(terminalTabs && selectedTab === null);
  if (showLauncher) selectedTab = 'references';
  if (terminalTabs && !terminalTabs.includes(selectedTab)) {
    selectedTab = 'references';
    onTabFallback?.(selectedTab);
  }
  const panelHtml = ['references', 'workNotes'].includes(selectedTab) ? '' : ['plan', 'evidence', 'notes', 'report'].includes(selectedTab)
    ? renderResearchPanel(detail, selectedTab, researchStage)
    : selectedTab === 'datasets'
      ? renderDatasets(detail?.id, detail?.datasets, { compact: Boolean(terminalTabs) }) ||
        '<p class="muted small context-empty">本会话暂无研究资料。</p>'
      : selectedTab === 'files'
        ? `<section class="context-section"><div class="section-heading"><h3>${terminalTabs ? `会话文件 <span class="count">${detail.files?.length || 0}</span>` : '文件'}</h3>${detail ? `<button class="text-button" data-refresh-files ${busy ? 'disabled' : ''}>刷新</button>` : ''}</div>${renderFiles(detail?.files || [], selectedPreview, { compact: Boolean(terminalTabs), blockReportExports: detail.research_quality?.status === 'invalid' })}</section>`
        : `${renderLockedWorkflowSummary(detail)}${skipDelivery ? '' : renderDelivery(delivery)}${renderWorkflowPlan(workflow || detail.capability)}${renderActivities(detail)}`;
  const badgeLabel = SESSION_BADGE_LABELS[researchSessionPage(detail)] || 'FINGPT';
  return {
    mobileOpen: Boolean(mobileOpen),
    badgeLabel,
    terminalTabs,
    ...(showLauncher ? { showLauncher } : {}),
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
  terminal = undefined,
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
  const activeRuntimeModel = safeText(catalog?.runtime?.model || state.model || '');
  const provider = catalog?.runtime?.provider;
  const profiles = asArray(page === 'claw' ? [] : catalog.modelProfiles).filter(item => item?.id && item.model && !item.archived);
  let matchedModelOption;
  for (const item of profiles) {
    const needsKey = item.credential_required !== false && item.credential_mode !== 'none';
    const reason = item.uncertain ? '提交结果未知'
      : !needsKey || item.credential_configured === true ? ''
      : item.credential_configured === false ? '未配置凭据' : '凭据状态未知';
    const group = asArray(catalog.models).find(entry => entry?.provider === item.provider);
    const display = asArray(group?.models).find(model => model?.id === item.model)?.name || item.model;
    const duplicate = profiles.some(other => other.id !== item.id && other.model === item.model);
    const name = duplicate ? `${display} · ${item.name || item.provider}` : display;
    const option = {
      value: JSON.stringify({ profileId: item.id }),
      group: item.name || item.provider,
      label: reason ? `${name}（${reason}）` : name,
      disabled: Boolean(reason),
    };
    modelOptions.push(option);
    if (item.active && (!provider || provider === item.provider) &&
        (!activeRuntimeModel || item.model === activeRuntimeModel)) matchedModelOption = option;
  }
  const awaitingProfiles = page !== 'claw' && (catalog.pending?.has?.('modelProfiles') || catalog.errors?.modelProfiles);
  for (const entry of profiles.length || awaitingProfiles ? [] : rawModelInput) {
    const grouped = Array.isArray(entry?.models);
    for (const m of grouped ? entry.models : [entry]) {
      const modelId = safeText(typeof m === 'string' ? m : m?.id || m?.value || m?.name);
      if (!modelId) continue;
      const option = {
        value: grouped ? JSON.stringify({ provider: entry.provider || 'default', model: modelId }) : modelId,
        label: safeText(typeof m === 'string' ? m : m?.name || m?.label || modelId),
        disabled: Boolean(m?.disabled),
      };
      modelOptions.push(option);
      if (!matchedModelOption && modelId === activeRuntimeModel && (!provider || !grouped || provider === entry.provider)) {
        matchedModelOption = option;
      }
    }
  }
  if (!matchedModelOption && (profiles.length || activeRuntimeModel || !modelOptions.length)) {
    const runtime = catalog?.runtime;
    const canRestore = page === 'fingpt' && catalog.errors?.modelProfiles && runtime?.connected === true &&
      runtime.model && provider && runtime.credential_configured === true;
    matchedModelOption = { value: 'runtime-current', label: activeRuntimeModel || '默认模型', disabled: !canRestore };
    modelOptions.unshift(matchedModelOption);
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
    terminal,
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
  hubState = null,
  callbacks = {},
} = {}) {
  const rawView = String(route?.marketView || hubState?.activeView || 'dashboard').toLowerCase();
  const activeView = ['dashboard', 'ranking', 'sectors'].includes(rawView)
    ? rawView
    : 'dashboard';
  return {
    ...(hubState && typeof hubState === 'object' ? hubState : {}),
    activeView,
    legacyQuotesBanner: rawView === 'quotes',
    ...callbacks,
  };
}

export function strategyWorkspaceModel({
  route = {},
  strategyHub = null,
  hubState = null,
  callbacks = {},
} = {}) {
  const view = route?.page === 'simulation' && ['macro', 'cockpit', 'journal', 'etf'].includes(route?.simulationView)
    ? route.simulationView
    : '';
  if (!view) {
    return { strategyMacro: null, strategyFrameworks: null, strategyJournal: null, strategyEtf: null };
  }
  const base = strategyHub
    ? view === 'cockpit'
      ? strategyHub.buildFrameworksModel()
      : view === 'journal'
        ? strategyHub.buildJournalModel()
        : view === 'etf'
          ? strategyHub.buildEtfModel()
          : strategyHub.buildMacroModel()
    : (hubState && typeof hubState === 'object' ? hubState : {});
  const payload = { ...base, ...callbacks };
  return {
    strategyMacro: view === 'macro' ? payload : null,
    strategyFrameworks: view === 'cockpit' ? payload : null,
    strategyJournal: view === 'journal' ? payload : null,
    strategyEtf: view === 'etf' ? payload : null,
  };
}

export function logicWorkspaceModel({
  route = {},
  onNavigate,
} = {}) {
  const subView = ['pulse', 'themes', 'entities'].includes(route?.logicSubView)
    ? route.logicSubView
    : route?.frameworkSlug
      ? 'themes'
      : 'pulse';
  return {
    subView,
    themeSlug: route?.themeSlug ?? route?.frameworkSlug ?? null,
    themeTab: route?.themeTab ?? null,
    entityId: route?.entityId ?? null,
    entityTab: route?.entityTab ?? null,
    entityStageFilter: route?.entityStageFilter ?? null,
    onNavigate,
  };
}

export function createAssetReorderCallbacks({
  api,
  assetBridge,
  getState,
  render,
  workbenchOwner,
  loadAssetWorkspace,
  dispatchHarnessOpen,
  safeLog,
}) {
  return {
    onReorderWatchlists: async (watchlistIds) => {
      const current = workbenchOwner();
      const ids = Array.isArray(watchlistIds) ? watchlistIds.map((id) => String(id || '').trim()).filter(Boolean) : [];
      if (!ids.length) return { ok: false };
      const existing = Array.isArray(assetBridge.state.watchlists) ? assetBridge.state.watchlists : [];
      const byId = new Map(existing.map((w) => [String(w?.id || ''), w]));
      const reordered = [];
      const seen = new Set();
      for (const id of ids) {
        if (byId.has(id) && !seen.has(id)) {
          reordered.push(byId.get(id));
          seen.add(id);
        }
      }
      for (const w of existing) {
        const id = String(w?.id || '');
        if (!seen.has(id)) reordered.push(w);
      }
      assetBridge.state.watchlists = reordered;
      render();
      try {
        await api.request('/watchlists/order', {
          method: 'PUT',
          body: { watchlist_ids: ids },
          userAction: true,
        });
        return { ok: true };
      } catch (error) {
        safeLog('asset_watchlists_reorder_failed', { code: error?.code || 'request_failed' });
        if (current()) {
          await loadAssetWorkspace(workbenchOwner(), { reload: true });
          render();
        }
        return { ok: false, error: error?.message || '调整板块顺序失败。' };
      }
    },
    onReorderWatchlistItems: async (watchlistId, assets) => {
      const current = workbenchOwner();
      const listId = String(watchlistId || '').trim();
      const orderedAssets = Array.isArray(assets) ? assets.map((a) => String(a || '').trim().toUpperCase()).filter(Boolean) : [];
      if (!listId || !orderedAssets.length) return { ok: false };
      const existing = Array.isArray(assetBridge.state.watchlists) ? assetBridge.state.watchlists : [];
      assetBridge.state.watchlists = existing.map((wl) => {
        if (String(wl?.id || '') !== listId) return wl;
        const items = Array.isArray(wl.items) ? wl.items : [];
        const bySym = new Map();
        for (const entry of items) {
          const sym = watchlistEditKey(entry);
          if (!bySym.has(sym)) bySym.set(sym, []);
          bySym.get(sym).push(entry);
        }
        const nextItems = [];
        const used = new Set();
        for (const sym of orderedAssets) {
          if (bySym.has(sym) && !used.has(sym)) {
            nextItems.push(...bySym.get(sym));
            used.add(sym);
          }
        }
        for (const entry of items) {
          const sym = watchlistEditKey(entry);
          if (!used.has(sym)) nextItems.push(entry);
        }
        return { ...wl, items: nextItems };
      });
      render();
      try {
        await api.request(`/watchlists/${encodeURIComponent(listId)}/items/order`, {
          method: 'PUT',
          body: { assets: orderedAssets },
          userAction: true,
        });
        return { ok: true };
      } catch (error) {
        safeLog('asset_watchlist_items_reorder_failed', { code: error?.code || 'request_failed' });
        if (current()) {
          await loadAssetWorkspace(workbenchOwner(), { reload: true });
          render();
        }
        return { ok: false, error: error?.message || '调整自选顺序失败。' };
      }
    },
    onHandoffToFinGPT: (target) => {
      const state = getState();
      const label = String(target || state.route.asset || assetBridge.assetDataHub.state.symbol || '').trim();
      const isSymbol = Boolean(label) && !['assets', 'indexes', 'funds', 'bonds'].includes(label);
      dispatchHarnessOpen({
        groupId: 'strategy',
        prompt: isSymbol
          ? `请针对标的「${label}」展开基本面、估值、资金流与风险深度研究：`
          : '请结合当前资产观察页面展开深度研究：',
        statusMessage: isSymbol ? `已带入标的：${label}` : '已带入当前资产上下文',
      });
    },
  };
}

function toFiniteNum(value) {
  if (value === null || value === undefined || value === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function formatPrice(value, symbol) {
  const num = toFiniteNum(value);
  return num === null ? '--' : formatAssetPrice(num, symbol);
}

function formatSignedPrice(value, symbol) {
  const num = toFiniteNum(value);
  if (num === null) return '';
  return `${num > 0 ? '+' : ''}${formatAssetPrice(num, symbol)}`;
}

function formatRatioPct(value) {
  const num = toFiniteNum(value);
  return num === null ? '--' : `${num.toFixed(2)}%`;
}

function formatAmountYuan(value, signed = false) {
  const num = toFiniteNum(value);
  if (num === null) return '--';
  const sign = signed && num > 0 ? '+' : num < 0 ? '-' : '';
  const abs = Math.abs(num);
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(2)}万`;
  return `${sign}${abs.toFixed(2)}元`;
}

function formatVolumeLots(shares) {
  const num = toFiniteNum(shares);
  if (num === null) return '--';
  const lots = num / 100;
  if (Math.abs(lots) >= 1e4) return `${(lots / 1e4).toFixed(2)}万手`;
  return `${lots.toFixed(0)}手`;
}

function assetVolume(symbol, value, quote) {
  if (!overseasMarket(symbol)) return formatVolumeLots(value);
  if (quote?.volumeUnit === '股') return formatShareQty(value);
  return formatAmountYuan(value).replace(/元$/, '') + '（单位待核）';
}

function formatShareQty(shares) {
  const num = toFiniteNum(shares);
  if (num === null) return '--';
  const abs = Math.abs(num);
  const sign = num < 0 ? '-' : '';
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)}亿股`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(2)}万股`;
  return `${sign}${abs.toLocaleString('zh-CN')}股`;
}

function formatDateText(value) {
  const text = safeText(value).trim();
  return text ? text.slice(0, 10) : '--';
}

function formatMetaLine(...parts) {
  return parts.map((p) => safeText(p).trim()).filter(Boolean).join(' · ');
}

function formatPeriodShort(reportDate) {
  const text = formatDateText(reportDate);
  if (text === '--' || text.length < 10) return text;
  const year = text.slice(0, 4);
  const md = text.slice(5, 10);
  if (md === '12-31') return `${year}`;
  if (md === '09-30') return `${year}Q3`;
  if (md === '06-30') return `${year}H1`;
  if (md === '03-31') return `${year}Q1`;
  return text.slice(2, 7);
}

function formatBarPeriodShort(reportDate) {
  const text = formatDateText(reportDate);
  if (text === '--' || text.length < 10) return text;
  const yy = text.slice(2, 4);
  const md = text.slice(5, 10);
  if (md === '12-31') return `${yy}年`;
  if (md === '09-30') return `${yy}Q3`;
  if (md === '06-30') return `${yy}H1`;
  if (md === '03-31') return `${yy}Q1`;
  return text.slice(2, 7);
}

function computeReturnPct(currentClose, baseClose) {
  if (currentClose === null || baseClose === null || baseClose === 0) return null;
  return ((currentClose - baseClose) / baseClose) * 100;
}

function watchlistChanges(live, close, previous, overseasIndex, storedPct) {
  const supplied = overseasIndex ? reportedNumber(live?.change) : toFiniteNum(live?.change);
  const pct = overseasIndex ? reportedNumber(live?.change_pct, live?.pct_chg) : toFiniteNum(live?.change_pct ?? storedPct);
  const delta = close !== null && previous !== null ? close - previous : null;
  const computed = delta !== null && previous !== 0 ? (delta / previous) * 100 : null;
  return {
    changeVal: overseasIndex ? supplied ?? delta : delta ?? supplied,
    changePctVal: overseasIndex ? pct ?? computed ?? reportedNumber(storedPct) : computed ?? pct,
  };
}

function buildTerminalSnapshot({
  symbol,
  assetType,
  quote,
  profile,
  klineRows,
  financials,
  closeNum,
  ycloseNum,
  openNum,
  highNum,
  lowNum,
  volNum,
  amountNum,
  changeNum,
  changePctNum,
  quoteDate,
  retired,
  provider,
}) {
  const hasAny = Boolean(closeNum !== null || klineRows.length || financials.length || profile);
  if (!hasAny) return null;

  const refPrice = closeNum ?? toFiniteNum(klineRows[klineRows.length - 1]?.close);
  const amplitudeNum =
    highNum !== null && lowNum !== null && ycloseNum !== null && ycloseNum > 0
      ? ((highNum - lowNum) / ycloseNum) * 100
      : null;
  const avgPriceNum =
    amountNum !== null && volNum !== null && volNum > 0 ? amountNum / volNum : null;

  const annual = assetType === 'index' ? indexAnnualHistory(klineRows, quoteDate, quote) : null;
  let high52 = null;
  let low52 = null;
  for (const bar of annual?.weeks52 ?? klineRows) {
    const h = toFiniteNum(bar?.high ?? bar?.close);
    const l = toFiniteNum(bar?.low ?? bar?.close);
    if (h !== null && (high52 === null || h > high52)) high52 = h;
    if (l !== null && (low52 === null || l < low52)) low52 = l;
  }
  if (!annual && highNum !== null && (high52 === null || highNum > high52)) high52 = highNum;
  if (!annual && lowNum !== null && (low52 === null || lowNum < low52)) low52 = lowNum;

  const quoteCells = [];
  if (openNum !== null) {
    quoteCells.push({
      label: retired ? '当日开盘' : '今开',
      value: formatPrice(openNum, symbol),
      tone: ycloseNum !== null ? toneFromNumber(openNum - ycloseNum) : 'flat',
    });
  }
  if (ycloseNum !== null) quoteCells.push({ label: retired ? '前收' : '昨收', value: formatPrice(ycloseNum, symbol) });
  if (highNum !== null) {
    quoteCells.push({
      label: '最高',
      value: formatPrice(highNum, symbol),
      tone: ycloseNum !== null ? toneFromNumber(highNum - ycloseNum) : 'flat',
    });
  }
  if (lowNum !== null) {
    quoteCells.push({
      label: '最低',
      value: formatPrice(lowNum, symbol),
      tone: ycloseNum !== null ? toneFromNumber(lowNum - ycloseNum) : 'flat',
    });
  }
  if (volNum !== null) quoteCells.push({ label: '成交量', value: assetVolume(symbol, volNum, quote) });
  if (amountNum !== null) quoteCells.push({ label: '成交额', value: formatAmountYuan(amountNum) });
  if (amplitudeNum !== null) quoteCells.push({ label: '振幅', value: formatRatioPct(amplitudeNum) });
  if (avgPriceNum !== null && avgPriceNum > 0 && (refPrice === null || Math.abs(avgPriceNum - refPrice) / refPrice < 0.25)) {
    quoteCells.push({
      label: '均价',
      value: formatPrice(avgPriceNum, symbol),
      tone: ycloseNum !== null ? toneFromNumber(avgPriceNum - ycloseNum) : 'flat',
    });
  }
  if (high52 !== null) quoteCells.push({ label: '52周高', value: formatPrice(high52, symbol) });
  if (low52 !== null) quoteCells.push({ label: '52周低', value: formatPrice(low52, symbol) });

  const returns = [];
  if (refPrice !== null && klineRows.length >= 2) {
    const overseasIndex = assetType === 'index' && overseasMarket(symbol);
    const bars = overseasIndex ? comparableIndexBars(klineRows, quoteDate, quote) : klineRows;
    const latestBarDate = formatDateText(bars.at(-1)?.date);
    const sameLatestDate = latestBarDate !== '--' && quoteDate === latestBarDate;
    const earlierCount = bars.length - (sameLatestDate ? 1 : 0);
    const windows = [
      { label: '5日', sessions: 5 },
      { label: '20日', sessions: 20 },
      { label: '60日', sessions: 60 },
    ];
    for (const w of windows) {
      if (overseasIndex ? earlierCount >= w.sessions : bars.length > w.sessions) {
        const pct = computeReturnPct(refPrice, toFiniteNum(bars[earlierCount - w.sessions]?.close));
        if (pct !== null) returns.push({ label: w.label, value: formatPct(pct), tone: toneFromNumber(pct) });
      }
    }
    const currentYear = (quoteDate !== '--' ? quoteDate : latestBarDate).slice(0, 4);
    const prevYearBar = bars.findLast((b) => formatDateText(b?.date).slice(0, 4) < currentYear);
    const ytdBase = annual ? toFiniteNum(annual.previousClose) : toFiniteNum((prevYearBar || klineRows[0])?.close);
    const ytdLabel = prevYearBar ? '今年来' : '近一年';
    const ytdPct = computeReturnPct(refPrice, ytdBase);
    if (!retired && ytdPct !== null) {
      returns.push({ label: ytdLabel, value: formatPct(ytdPct), tone: toneFromNumber(ytdPct) });
    }
  }

  const overseasFin = Boolean(overseasMarket(symbol));
  const formatTerminalFinAmount = (raw) => {
    if (!overseasFin) return formatAmountYuan(raw);
    const n = toFiniteNum(raw);
    return n === null ? '--' : n.toLocaleString('zh-CN', { maximumSignificantDigits: 15 });
  };
  const recentThree = financials.slice(0, 3);
  const financialMatrix = recentThree.length
    ? {
        overseas: overseasFin,
        unitNotice: overseasFin ? '来源原值，金额单位待核' : '',
        periods: recentThree.map((r) => formatPeriodShort(r?.REPORTDATE || r?.report_date)),
        rows: [
          {
            label: '营业收入',
            values: recentThree.map((r) => formatTerminalFinAmount(r?.TOTAL_OPERATE_INCOME ?? r?.revenue)),
          },
          {
            label: overseasFin ? '净利润' : '归母净利',
            values: recentThree.map((r) => formatTerminalFinAmount(r?.PARENT_NETPROFIT ?? r?.net_profit)),
          },
          {
            label: '净利率',
            values: recentThree.map((r) => {
              const rev = toFiniteNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue);
              const np = toFiniteNum(r?.PARENT_NETPROFIT ?? r?.net_profit);
              if (rev === null || rev === 0 || np === null) return '--';
              return formatRatioPct((np / rev) * 100);
            }),
          },
          {
            label: overseasFin ? 'ROE' : '加权ROE',
            values: recentThree.map((r) => formatRatioPct(r?.WEIGHTAVG_ROE ?? r?.roe)),
          },
        ],
      }
    : null;

  const recentSix = [...financials.slice(0, 6)].reverse();
  const maxFinVal = recentSix.reduce((max, row) => {
    const rev = Math.abs(toFiniteNum(row?.TOTAL_OPERATE_INCOME ?? row?.revenue) ?? 0);
    const net = Math.abs(toFiniteNum(row?.PARENT_NETPROFIT ?? row?.net_profit) ?? 0);
    return Math.max(max, rev, net);
  }, 0);
  const miniBars =
    recentSix.length >= 2 && maxFinVal > 0
      ? recentSix.map((row) => {
          const rev = toFiniteNum(row?.TOTAL_OPERATE_INCOME ?? row?.revenue) ?? 0;
          const net = toFiniteNum(row?.PARENT_NETPROFIT ?? row?.net_profit) ?? 0;
          return {
            label: formatBarPeriodShort(row?.REPORTDATE || row?.report_date),
            revenueText: formatTerminalFinAmount(rev),
            profitText: formatTerminalFinAmount(net),
            revPct: Math.max(6, Math.round((Math.abs(rev) / maxFinVal) * 100)),
            profitPct: Math.max(4, Math.round((Math.abs(net) / maxFinVal) * 100)),
            profitNegative: net < 0,
          };
        })
      : [];

  const profileRows = [];
  if (profile?.EM2016) profileRows.push({ label: '所属行业', value: safeText(profile.EM2016) });
  if (profile?.INDUSTRYCSRC1) profileRows.push({ label: '证监会行业', value: safeText(profile.INDUSTRYCSRC1) });
  if (profile?.CHAIRMAN) profileRows.push({ label: '董事长', value: safeText(profile.CHAIRMAN) });
  if (profile?.EMP_NUM != null) {
    const emp = toFiniteNum(profile.EMP_NUM);
    profileRows.push({
      label: '员工人数',
      value: emp !== null ? `${emp.toLocaleString('zh-CN')}人` : safeText(profile.EMP_NUM),
    });
  }
  if (profile?.REG_CAPITAL != null) {
    const cap = toFiniteNum(profile.REG_CAPITAL);
    profileRows.push({
      label: '注册资本',
      value: cap !== null ? formatAmountYuan(cap * 1e4) : safeText(profile.REG_CAPITAL),
    });
  }

  const symUpper = String(symbol || '').toUpperCase();
  const marketStamp = profile?.directoryLabel || (symUpper.endsWith('.SH')
    ? 'SSE CNY'
    : symUpper.endsWith('.SZ')
      ? 'SZSE CNY'
      : symUpper.endsWith('.BJ')
        ? 'BSE CNY'
        : symUpper.endsWith('.HK')
          ? `HKEX ${quote?.currency || '币种待核'}`
          : symUpper.endsWith('.US')
            ? `US ${quote?.currency || '币种待核'}`
            : '');

  return {
    symbol,
    price: formatPrice(refPrice, symbol),
    change: formatSignedPrice(changeNum, symbol),
    changePct: changePctNum !== null ? formatPct(changePctNum) : '',
    tone: toneFromNumber(changePctNum),
    quoteDate: quoteDate !== '--' ? (retired && refPrice !== null ? `末值 ${quoteDate}` : quoteDate) : '',
    marketStamp,
    provider: safeText(provider),
    quoteCells,
    returns,
    financialMatrix,
    miniBars,
    profileRows,
  };
}

export function assetWorkspaceModel({
  section = 'assets',
  landingMode = 'watchlist',
  accountNamespace = 'single-user',
  draftInstanceId = 'default',
  route = {},
  state = {},
  assetState = {},
  assetBridge = null,
  windRail = undefined,
  assetSearch = undefined,
  assetDataHubState = null,
  workbenchQueries = [],
  dataCatalog = {},
  notices = [],
  valuation = undefined,
  f9 = undefined,
  onSelectTopic = undefined,
  onSelectSymbol = undefined,
  onRefresh = undefined,
  onHandoffToFinGPT = undefined,
  onPreviewSymbol = undefined,
  onSearchAssets = undefined,
  onCreateWatchlist = undefined,
  onAddWatchlistSymbol = undefined,
  onRemoveWatchlistItem = undefined,
  onDeleteWatchlist = undefined,
  onRenameWatchlist = undefined,
  onReorderWatchlists = undefined,
  onReorderWatchlistItems = undefined,
} = {}) {
  const symbol = normalizeAssetSymbol(route?.asset || '');
  const assetType = detectAssetType(symbol, safeText(route?.assetType || assetDataHubState?.assetType || 'stock'));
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

  const rawDh = assetDataHubState?.data || null;
  const dh = symbol && rawDh && normalizeAssetSymbol(rawDh.symbol) === symbol ? rawDh : null;
  const dhErrors = dh?.errors || {};
  const quote = dh?.quote || null;
  const profile = dh?.profile || null;
  const klineRows = asArray(dh?.klineRows);
  const { latestBar, priorClose, sessionDate, reportedChange, reportedPct } = quoteBarContext(symbol, assetType, quote, klineRows);
  const financials = asArray(dh?.financials);
  const latestFin = financials[0] || null;
  const marginRows = asArray(dh?.margin);
  const fundFlowRows = asArray(dh?.fundFlow);
  const holdersSummary = dh?.holdersSummary || null;
  const holdersDetails = asArray(dh?.holdersDetails);
  const newsRows = asArray(dh?.news);
  const announcementRows = asArray(dh?.announcements);
  const researchRows = asArray(dh?.research);

  const closeNum = toFiniteNum(quote?.close ?? quote?.price ?? quote?.['收盘']) ?? toFiniteNum(latestBar?.close);
  const ycloseNum = toFiniteNum(quote?.yclose ?? quote?.prev_close ?? quote?.previous_close ?? quote?.['昨收']) ?? toFiniteNum(priorClose);
  const openNum = toFiniteNum(quote?.open ?? quote?.['开盘']) ?? toFiniteNum(latestBar?.open);
  const highNum = toFiniteNum(quote?.high ?? quote?.['最高']) ?? toFiniteNum(latestBar?.high);
  const lowNum = toFiniteNum(quote?.low ?? quote?.['最低']) ?? toFiniteNum(latestBar?.low);
  const volNum = toFiniteNum(quote?.vol ?? quote?.volume ?? quote?.['成交量']) ?? toFiniteNum(latestBar?.volume);
  const amountNum = toFiniteNum(quote?.amount ?? quote?.turnover ?? quote?.['成交额']) ?? toFiniteNum(latestBar?.amount);
  const changeNum = reportedChange ?? (closeNum !== null && ycloseNum !== null ? closeNum - ycloseNum : sessionDate != null ? null : toFiniteNum(quote?.change));
  const changePctNum = reportedPct ?? (
    closeNum !== null && ycloseNum !== null && ycloseNum !== 0
      ? ((closeNum - ycloseNum) / ycloseNum) * 100
      : sessionDate != null ? null : toFiniteNum(quote?.change_pct ?? quote?.pct_chg));

  const assetName = safeText(
    quote?.['简称'] || quote?.name || profile?.SECURITY_NAME_ABBR || lookupCatalogAsset(symbol)?.name || symbol || '资产工作台',
  );
  const marketLabel = safeText(
    profile?.SECURITY_TYPE ||
      profile?.TRADE_MARKET ||
      (symbol.endsWith('.SH') ? '上交所' : symbol.endsWith('.SZ') ? '深交所' : symbol.endsWith('.BJ') ? '北交所' : ''),
  );

  const retired = Boolean(dh && assetType === 'index' && overseasQuoteInfo(dh)?.retired);
  const quoteMetrics = [];
  if (closeNum !== null) {
    quoteMetrics.push({
      label: retired ? '历史点位' : '最新价',
      value: formatPrice(closeNum, symbol),
      tone: toneFromNumber(changePctNum),
    });
  }
  if (changePctNum !== null) {
    quoteMetrics.push({
      label: '涨跌幅',
      value: formatPct(changePctNum),
      change: formatSignedPrice(changeNum, symbol),
      tone: toneFromNumber(changePctNum),
    });
  }
  if (openNum !== null || ycloseNum !== null) {
    quoteMetrics.push({
      label: retired ? '当日开盘 / 前收' : '今开 / 昨收',
      value: `${formatPrice(openNum, symbol)} / ${formatPrice(ycloseNum, symbol)}`,
    });
  }
  if (highNum !== null || lowNum !== null) {
    quoteMetrics.push({
      label: '日内区间',
      value: `${formatPrice(lowNum, symbol)} - ${formatPrice(highNum, symbol)}`,
    });
  }
  if (amountNum !== null || volNum !== null) {
    quoteMetrics.push({
      label: '成交额',
      value: formatAmountYuan(amountNum),
      change: volNum !== null ? assetVolume(symbol, volNum, quote) : undefined,
    });
  }
  if (latestFin && toFiniteNum(latestFin.WEIGHTAVG_ROE) !== null) {
    quoteMetrics.push({
      label: '加权 ROE',
      value: formatRatioPct(latestFin.WEIGHTAVG_ROE),
      change: formatDateText(latestFin.REPORTDATE),
    });
  } else if (profile?.EM2016) {
    quoteMetrics.push({
      label: '所属行业',
      value: safeText(profile.EM2016),
    });
  }

  const windMetrics = [];
  if (ycloseNum !== null) windMetrics.push({ label: retired ? '前收' : '昨收', value: formatPrice(ycloseNum, symbol) });
  if (openNum !== null) windMetrics.push({ label: retired ? '当日开盘' : '今开', value: formatPrice(openNum, symbol) });
  if (highNum !== null) windMetrics.push({ label: '最高', value: formatPrice(highNum, symbol) });
  if (lowNum !== null) windMetrics.push({ label: '最低', value: formatPrice(lowNum, symbol) });
  if (volNum !== null) windMetrics.push({ label: '成交量', value: assetVolume(symbol, volNum, quote) });
  if (amountNum !== null) windMetrics.push({ label: '成交额', value: formatAmountYuan(amountNum) });
  if (profile?.EM2016) windMetrics.push({ label: '东财行业', value: safeText(profile.EM2016) });
  if (profile?.INDUSTRYCSRC1) windMetrics.push({ label: '证监会行业', value: safeText(profile.INDUSTRYCSRC1) });
  if (latestFin?.REPORTDATE) windMetrics.push({ label: '最新报告期', value: formatDateText(latestFin.REPORTDATE) });
  if (latestFin && toFiniteNum(latestFin.TOTAL_OPERATE_INCOME) !== null) {
    windMetrics.push({ label: '营业总收入', value: formatAmountYuan(latestFin.TOTAL_OPERATE_INCOME) });
  }
  if (latestFin && toFiniteNum(latestFin.PARENT_NETPROFIT) !== null) {
    windMetrics.push({ label: '归母净利润', value: formatAmountYuan(latestFin.PARENT_NETPROFIT) });
  }
  if (latestFin && toFiniteNum(latestFin.WEIGHTAVG_ROE) !== null) {
    windMetrics.push({ label: '加权 ROE', value: formatRatioPct(latestFin.WEIGHTAVG_ROE) });
  }
  const quoteDate = formatDateText(sessionDate ?? (quote?.['时间'] || quote?.date || dh?.quoteMeta?.asOf || latestBar?.date));
  if (quoteDate !== '--') windMetrics.push({ label: retired ? '末值日期' : '行情日期', value: quoteDate });

  const terminalSnapshot = buildTerminalSnapshot({
    symbol,
    assetType,
    quote,
    profile,
    klineRows,
    financials,
    closeNum,
    ycloseNum,
    openNum,
    highNum,
    lowNum,
    volNum,
    amountNum,
    changeNum,
    changePctNum,
    quoteDate,
    retired,
    provider: '',
  });

  const topicBlocks = [];

  if (activeTopic === 'overview') {
    const profileMetrics = [];
    if (profile?.SECURITY_NAME_ABBR || assetName) {
      profileMetrics.push({ label: '证券简称', value: safeText(profile?.SECURITY_NAME_ABBR || assetName) });
    }
    if (profile?.EM2016) profileMetrics.push({ label: '东财行业', value: safeText(profile.EM2016) });
    if (profile?.INDUSTRYCSRC1) profileMetrics.push({ label: '证监会行业', value: safeText(profile.INDUSTRYCSRC1) });
    if (profile?.TRADE_MARKET) profileMetrics.push({ label: '上市板块', value: safeText(profile.TRADE_MARKET) });
    if (profile?.CHAIRMAN) profileMetrics.push({ label: '董事长', value: safeText(profile.CHAIRMAN) });
    if (profile?.EMP_NUM != null) {
      const emp = toFiniteNum(profile.EMP_NUM);
      profileMetrics.push({ label: '员工人数', value: emp !== null ? `${emp.toLocaleString('zh-CN')}人` : safeText(profile.EMP_NUM) });
    }
    const profileText = safeText(profile?.ORG_PROFILE).trim();
    topicBlocks.push({
      id: 'overview-profile',
      title: '公司概况',
      metrics: profileMetrics,
      ...(profileText
        ? {
            items: [
              {
                id: 'profile-summary',
                title: safeText(profile?.ORG_NAME || assetName),
                meta: formatMetaLine(profile?.SECUCODE || symbol, profile?.ORG_WEB),
                summary: profileText.length > 220 ? `${profileText.slice(0, 220)}…` : profileText,
              },
            ],
          }
        : {}),
      ...(!profileMetrics.length && !profileText ? { emptyText: safeText(dhErrors.profile || '暂无公司概况') } : {}),
    });

    const finMetrics = latestFin
      ? [
          { label: '最新报告期', value: formatDateText(latestFin.REPORTDATE) },
          { label: '营业总收入', value: formatAmountYuan(latestFin.TOTAL_OPERATE_INCOME) },
          { label: '归母净利润', value: formatAmountYuan(latestFin.PARENT_NETPROFIT) },
          { label: '加权 ROE', value: formatRatioPct(latestFin.WEIGHTAVG_ROE) },
        ]
      : [];
    topicBlocks.push({
      id: 'overview-financials',
      title: '核心财务摘要',
      metrics: finMetrics,
      ...(financials.length
        ? {
            columns: [
              { key: 'reportDate', label: '报告期' },
              { key: 'revenue', label: '营业总收入', align: 'right' },
              { key: 'netProfit', label: '归母净利润', align: 'right' },
              { key: 'roe', label: '加权 ROE', align: 'right' },
            ],
            rows: financials.slice(0, 4).map((row, idx) => ({
              id: `ov-fin-${idx}`,
              cells: {
                reportDate: formatDateText(row?.REPORTDATE || row?.report_date),
                revenue: formatAmountYuan(row?.TOTAL_OPERATE_INCOME ?? row?.revenue),
                netProfit: formatAmountYuan(row?.PARENT_NETPROFIT ?? row?.net_profit),
                roe: formatRatioPct(row?.WEIGHTAVG_ROE ?? row?.roe),
              },
            })),
          }
        : { emptyText: safeText(dhErrors.financials || '暂无财务摘要') }),
    });
  } else if (activeTopic === 'financials') {
    topicBlocks.push({
      id: 'financials-highlights',
      title: '核心财务指标',
      ...(financials.length
        ? {
            metrics: latestFin
              ? [
                  { label: '最新报告期', value: formatDateText(latestFin.REPORTDATE) },
                  { label: '营业总收入', value: formatAmountYuan(latestFin.TOTAL_OPERATE_INCOME) },
                  { label: '归母净利润', value: formatAmountYuan(latestFin.PARENT_NETPROFIT) },
                  { label: '加权 ROE', value: formatRatioPct(latestFin.WEIGHTAVG_ROE) },
                ]
              : [],
            columns: [
              { key: 'reportDate', label: '报告期' },
              { key: 'revenue', label: '营业总收入', align: 'right' },
              { key: 'netProfit', label: '归母净利润', align: 'right' },
              { key: 'roe', label: '加权 ROE', align: 'right' },
            ],
            rows: financials.slice(0, 20).map((row, idx) => ({
              id: `fin-${idx}`,
              cells: {
                reportDate: formatDateText(row?.REPORTDATE || row?.report_date),
                revenue: formatAmountYuan(row?.TOTAL_OPERATE_INCOME ?? row?.revenue),
                netProfit: formatAmountYuan(row?.PARENT_NETPROFIT ?? row?.net_profit),
                roe: formatRatioPct(row?.WEIGHTAVG_ROE ?? row?.roe),
              },
            })),
          }
        : { emptyText: safeText(dhErrors.financials || '暂无财务指标数据') }),
    });
  } else if (activeTopic === 'capital') {
    const latestMargin = marginRows.length ? marginRows[marginRows.length - 1] : null;
    topicBlocks.push({
      id: 'capital-margin',
      title: '融资融券明细',
      ...(marginRows.length
        ? {
            metrics: latestMargin
              ? [
                  { label: '最新交易日', value: formatDateText(latestMargin.date) },
                  { label: '融资余额', value: formatAmountYuan(latestMargin.financing_balance) },
                  { label: '当日融资买入', value: formatAmountYuan(latestMargin.financing_buy) },
                  { label: '融券余量', value: formatShareQty(latestMargin.securities_lending_volume) },
                ]
              : [],
            columns: [
              { key: 'date', label: '交易日' },
              { key: 'financingBalance', label: '融资余额', align: 'right' },
              { key: 'financingBuy', label: '融资买入', align: 'right' },
              { key: 'financingRepay', label: '融资偿还', align: 'right' },
              { key: 'lendingVol', label: '融券余量', align: 'right' },
            ],
            rows: [...marginRows]
              .reverse()
              .slice(0, 30)
              .map((row, idx) => ({
                id: `margin-${idx}`,
                cells: {
                  date: formatDateText(row?.date),
                  financingBalance: formatAmountYuan(row?.financing_balance),
                  financingBuy: formatAmountYuan(row?.financing_buy),
                  financingRepay: formatAmountYuan(row?.financing_repay),
                  lendingVol: formatShareQty(row?.securities_lending_volume),
                },
              })),
          }
        : { emptyText: safeText(dhErrors.margin || '近 30 日暂无融资融券数据') }),
    });

    if (fundFlowRows.length) {
      const flowKeys = Object.keys(fundFlowRows[0]).filter((k) => k !== 'asset').slice(0, 6);
      const flowLabels = {
        date: '交易日',
        main_force_inflow: '主力净流入',
        main_net_inflow: '主力净流入',
        super_large_inflow: '超大单净流入',
        large_inflow: '大单净流入',
        medium_inflow: '中单净流入',
        small_inflow: '小单净流入',
      };
      topicBlocks.push({
        id: 'capital-flow',
        title: '主力资金流向',
        columns: flowKeys.map((k) => ({
          key: k,
          label: flowLabels[k] || k,
          align: k === 'date' ? undefined : 'right',
        })),
        rows: fundFlowRows.slice(0, 30).map((row, idx) => ({
          id: `flow-${idx}`,
          cells: Object.fromEntries(
            flowKeys.map((k) => [
              k,
              k === 'date'
                ? formatDateText(row?.[k])
                : toFiniteNum(row?.[k]) !== null
                  ? formatAmountYuan(row?.[k], true)
                  : safeText(row?.[k], '--'),
            ]),
          ),
        })),
      });
    } else {
      topicBlocks.push({
        id: 'capital-flow',
        title: '主力资金流向',
        emptyText: safeText(dhErrors.fundFlow || '上游主力资金流向暂不可用'),
      });
    }
  } else if (activeTopic === 'holders') {
    const summaryMetrics = holdersSummary
      ? [
          { label: '最新报告期', value: formatDateText(holdersSummary.report_period) },
          { label: '前十持股占比', value: formatRatioPct(holdersSummary.top10_pct) },
          { label: '前十持股数量', value: formatShareQty(holdersSummary.top10_quantity) },
        ]
      : [];
    topicBlocks.push({
      id: 'holders-summary',
      title: '前十大股东汇总',
      metrics: summaryMetrics,
      ...(!summaryMetrics.length ? { emptyText: safeText(dhErrors.holdersSummary || '暂无前十大股东汇总') } : {}),
    });

    topicBlocks.push({
      id: 'holders-details',
      title: '十大股东明细',
      ...(holdersDetails.length
        ? {
            columns: [
              { key: 'rank', label: '排名' },
              { key: 'name', label: '股东名称' },
              { key: 'ratio', label: '持股比例', align: 'right' },
              { key: 'quantity', label: '持股数量', align: 'right' },
              { key: 'change', label: '较上期变动', align: 'right' },
              { key: 'category', label: '股东性质' },
            ],
            rows: holdersDetails.slice(0, 20).map((row, idx) => ({
              id: `holder-${idx}`,
              cells: {
                rank: safeText(row?.rank ?? idx + 1),
                name: safeText(row?.shareholder_name || '--'),
                ratio: formatRatioPct(row?.share_ratio),
                quantity: formatShareQty(row?.holding_quantity),
                change: row?.change_ratio != null ? formatPct(row.change_ratio) : '--',
                category: safeText(row?.holder_category || (row?.is_state_owned ? '国有法人' : '--')),
              },
            })),
          }
        : { emptyText: safeText(dhErrors.holdersDetails || '暂无十大股东明细') }),
    });
  } else if (activeTopic === 'news') {
    topicBlocks.push({
      id: 'news-items',
      title: '相关资讯',
      ...(newsRows.length
        ? {
            items: newsRows.slice(0, 30).map((item, idx) => ({
              id: safeText(item?.id || `news-${idx}`),
              title: safeText(item?.title || '个股资讯'),
              meta: formatMetaLine(item?.publisher || item?.source, item?.published_at),
              summary: safeText(item?.summary || ''),
              href: item?.url || item?.href ? safeText(item.url || item.href) : undefined,
            })),
          }
        : { emptyText: safeText(dhErrors.news || '暂无相关个股资讯') }),
    });
  } else if (activeTopic === 'announcements') {
    topicBlocks.push({
      id: 'announcements-items',
      title: '公司公告',
      ...(announcementRows.length
        ? {
            items: announcementRows.slice(0, 30).map((item, idx) => ({
              id: safeText(item?.id || `ann-${idx}`),
              title: safeText(item?.title || '公司公告'),
              meta: formatMetaLine(item?.publisher, formatDateText(item?.document_date || item?.published_at)),
              summary: safeText(item?.summary || ''),
              href: item?.url || item?.href ? safeText(item.url || item.href) : undefined,
            })),
          }
        : { emptyText: safeText(dhErrors.announcements || '近 30 日暂无公司公告') }),
    });
  } else if (activeTopic === 'materials') {
    const f10Metrics = profile
      ? [
          profile.ORG_NAME && { label: '公司全称', value: safeText(profile.ORG_NAME) },
          (profile.SECUCODE || symbol) && { label: '证券代码', value: safeText(profile.SECUCODE || symbol) },
          profile.TRADE_MARKET && { label: '上市板块', value: safeText(profile.TRADE_MARKET) },
          profile.EM2016 && { label: '东财行业', value: safeText(profile.EM2016) },
          profile.INDUSTRYCSRC1 && { label: '证监会行业', value: safeText(profile.INDUSTRYCSRC1) },
          profile.CHAIRMAN && { label: '董事长', value: safeText(profile.CHAIRMAN) },
          profile.PRESIDENT && { label: '总经理', value: safeText(profile.PRESIDENT) },
          profile.SECRETARY && { label: '董事会秘书', value: safeText(profile.SECRETARY) },
          profile.EMP_NUM != null && {
            label: '员工人数',
            value: toFiniteNum(profile.EMP_NUM) !== null ? `${Number(profile.EMP_NUM).toLocaleString('zh-CN')}人` : safeText(profile.EMP_NUM),
          },
          profile.REG_CAPITAL != null && {
            label: '注册资本',
            value: toFiniteNum(profile.REG_CAPITAL) !== null ? formatAmountYuan(Number(profile.REG_CAPITAL) * 1e4) : safeText(profile.REG_CAPITAL),
          },
          profile.ORG_WEB && { label: '公司官网', value: safeText(profile.ORG_WEB) },
          profile.ADDRESS && { label: '办公地址', value: safeText(profile.ADDRESS) },
        ].filter(Boolean)
      : [];
    topicBlocks.push({
      id: 'materials-profile',
      title: 'F10 公司档案',
      metrics: f10Metrics,
      ...(!f10Metrics.length ? { emptyText: safeText(dhErrors.profile || '暂无 F10 公司档案') } : {}),
    });
    if (profile?.ORG_PROFILE) {
      topicBlocks.push({
        id: 'materials-intro',
        title: '公司简介',
        items: [
          {
            id: 'materials-org-profile',
            title: safeText(profile.ORG_NAME || assetName),
            meta: formatMetaLine(profile.LEGAL_PERSON ? `法人：${profile.LEGAL_PERSON}` : '', profile.ORG_WEB),
            summary: safeText(profile.ORG_PROFILE),
          },
        ],
      });
    }
  } else if (activeTopic === 'research') {
    topicBlocks.push({
      id: 'research-items',
      title: '机构研报',
      ...(researchRows.length
        ? {
            items: researchRows.slice(0, 30).map((item, idx) => ({
              id: safeText(item?.id || `res-${idx}`),
              title: safeText(item?.title || '机构研报'),
              meta: formatMetaLine(item?.publisher, formatDateText(item?.document_date || item?.published_at)),
              summary: safeText(item?.summary || ''),
              href: item?.url || item?.href ? safeText(item.url || item.href) : undefined,
            })),
          }
        : { emptyText: safeText(dhErrors.research || '近 30 日暂无机构研报') }),
    });
  }

  const lists = asArray(assetState.watchlists).length ? asArray(assetState.watchlists) : asArray(state.watchlists);
  const rawWatchlistItems = asArray(assetState.watchlistItems).length
    ? asArray(assetState.watchlistItems)
    : lists.flatMap((l) => asArray(l?.items).map((item) => ({ ...item, listId: l?.id, listName: l?.name })));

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
    (n) => !symbol || !n?.asset || normalizeAssetSymbol(n.asset) === symbol,
  );
  const alertsRaw = asArray(assetState.alerts).filter(
    (a) => !symbol || !a?.asset || normalizeAssetSymbol(a.asset) === symbol,
  );
  const notificationsRaw = asArray(assetState.notifications).filter(
    (nt) => !symbol || !nt?.asset || normalizeAssetSymbol(nt.asset) === symbol,
  );

  return {
    section: resolvedSection,
    landingMode: landingMode === 'search' ? 'search' : 'watchlist',
    accountNamespace: safeText(accountNamespace || 'single-user'),
    draftInstanceId: safeText(draftInstanceId || `${accountNamespace || 'single-user'}:${resolvedSection}`),
    symbol,
    assetType,
    assetIdentity: `${assetType}:${symbol}`,
    assetName,
    marketLabel,
    observationId: '',
    activeTopic,
    title: resolvedSection === 'assets' ? assetName : resolvedSection === 'indexes' ? '指数研究工作台' : resolvedSection === 'funds' ? '基金与 ETF 工作台' : '债券研究工作台',
    subtitle: resolvedSection === 'assets' ? 'K 线图谱、财务资金专题与研究笔记联动' : '跨品类标的检索与深度研究协同',
    ...(f9 !== undefined ? { f9 } : {}),
    notices,
    loading: Boolean(assetDataHubState?.loading),
    error: assetDataHubState?.error ? safeText(assetDataHubState.error) : null,
    listDrawerOpen: Boolean(assetState.listDrawerOpen),
    moreMenuOpen: Boolean(assetState.moreMenuOpen),
    listsJson: JSON.stringify(lists.map((l) => ({ id: l?.id, name: l?.name }))),
    watchlists: lists.map((l) => ({ id: safeText(l?.id), name: safeText(l?.name || l?.id) })),
    watchlistNames: lists.map((l) => safeText(l?.name || l?.id)).filter(Boolean),
    activeListName: safeText(assetState.activeListName || lists[0]?.name || ''),
    watchlistItems: rawWatchlistItems.map((w) => {
      const sym = watchlistSymbol(w);
      const editKey = watchlistEditKey(w);
      const unavailable = sym && !watchlistNavigationSymbol(w);
      const regional = isRegionalIndex(sym);
      const live = sym && !regional && !unavailable ? assetDataHubState?.watchlistQuotes?.[sym] || null : null;
      const overseas = overseasMarket(sym);
      const overseasIndex = overseas && detectAssetType(sym) === 'index';
      const closeVal = toFiniteNum(live?.close ?? live?.price ?? (regional ? null : w?.price));
      const ycloseVal = toFiniteNum(live?.yclose ?? live?.prev_close);
      const openVal = toFiniteNum(live?.open);
      const highVal = toFiniteNum(live?.high);
      const lowVal = toFiniteNum(live?.low);
      const volVal = toFiniteNum(live?.vol ?? live?.volume);
      const amountVal = toFiniteNum(live?.amount ?? live?.turnover);
      const { changeVal, changePctVal } = watchlistChanges(live, closeVal, ycloseVal, overseasIndex, regional ? null : w?.change_pct);
      const ampVal =
        highVal !== null && lowVal !== null && ycloseVal !== null && ycloseVal > 0
          ? ((highVal - lowVal) / ycloseVal) * 100
          : null;
      return {
        symbol: safeText(sym || w?.symbol || w?.asset),
        ...(w?.asset_type || w?.assetType ? { storedAssetType: safeText(w.asset_type || w.assetType) } : {}),
        ...(editKey !== sym ? { storedSymbol: editKey } : {}),
        ...(w?.pinyin_abbr ? { pinyinAbbr: safeText(w.pinyin_abbr) } : {}),
        ...(unavailable ? { navigationUnavailable: '缺少市场代码，请搜索完整代码后重新添加' } : {}),
        name: safeText(live?.['简称'] || (live?.name !== sym && live?.name) || w?.name || sym),
        quoteInfo: regional ? '仅有指数目录' : live && overseas
          ? [
              overseasIndex ? '点' : null,
              live.currency || (overseasIndex ? null : '币种待核'),
              live.date,
              overseasIndex ? '指数快照' : '日线 · 非实时',
              live._provider,
            ].filter(Boolean).join(' · ')
          : undefined,
        market: safeText(w?.market),
        price: closeVal !== null ? formatPrice(closeVal, sym) : !regional && w?.price != null ? safeText(w.price) : undefined,
        priceNum: closeVal,
        change: changeVal !== null ? formatSignedPrice(changeVal, sym) : undefined,
        changeNum: changeVal,
        changePct: changePctVal !== null ? formatPct(changePctVal) : undefined,
        changePctNum: changePctVal,
        amplitude: ampVal !== null ? formatRatioPct(ampVal) : undefined,
        amplitudeNum: ampVal,
        open: openVal !== null ? formatPrice(openVal, sym) : undefined,
        openNum: openVal,
        yclose: ycloseVal !== null ? formatPrice(ycloseVal, sym) : undefined,
        high: highVal !== null ? formatPrice(highVal, sym) : undefined,
        highNum: highVal,
        low: lowVal !== null ? formatPrice(lowVal, sym) : undefined,
        lowNum: lowVal,
        volume: volVal !== null ? assetVolume(sym, volVal, live) : undefined,
        volumeNum: volVal,
        amount: amountVal !== null ? formatAmountYuan(amountVal) : undefined,
        amountNum: amountVal,
        tone: toneFromNumber(changePctVal),
        active: sym === symbol,
        listId: safeText(w?.listId || w?.watchlist_id || ''),
        listName: safeText(w?.listName || ''),
      };
    }),
    watchlistLoading: Boolean(assetDataHubState?.watchlistLoading),
    watchlistQuotesBySymbol: Object.fromEntries(
      Object.entries(assetDataHubState?.watchlistQuotes || {}).filter(([key]) => !isRegionalIndex(normalizeAssetSymbol(key))).map(([rawSym, live]) => {
        const sym = normalizeAssetSymbol(rawSym);
        const closeVal = toFiniteNum(live?.close ?? live?.price);
        const ycloseVal = toFiniteNum(live?.yclose ?? live?.prev_close);
        const openVal = toFiniteNum(live?.open);
        const highVal = toFiniteNum(live?.high);
        const lowVal = toFiniteNum(live?.low);
        const volVal = toFiniteNum(live?.vol ?? live?.volume);
        const amountVal = toFiniteNum(live?.amount ?? live?.turnover);
        const overseasIndex = overseasMarket(sym) && detectAssetType(sym) === 'index';
        const { changeVal, changePctVal } = watchlistChanges(live, closeVal, ycloseVal, overseasIndex);
        const ampVal =
          highVal !== null && lowVal !== null && ycloseVal !== null && ycloseVal > 0
            ? ((highVal - lowVal) / ycloseVal) * 100
            : null;
        return [
          sym,
          {
            symbol: sym,
            name: safeText(live?.['简称'] || live?.name || sym),
            price: closeVal !== null ? formatPrice(closeVal, sym) : undefined,
            priceNum: closeVal,
            change: changeVal !== null ? formatSignedPrice(changeVal, sym) : undefined,
            changeNum: changeVal,
            changePct: changePctVal !== null ? formatPct(changePctVal) : undefined,
            changePctNum: changePctVal,
            amplitude: ampVal !== null ? formatRatioPct(ampVal) : undefined,
            amplitudeNum: ampVal,
            open: openVal !== null ? formatPrice(openVal, sym) : undefined,
            openNum: openVal,
            yclose: ycloseVal !== null ? formatPrice(ycloseVal, sym) : undefined,
            high: highVal !== null ? formatPrice(highVal, sym) : undefined,
            highNum: highVal,
            low: lowVal !== null ? formatPrice(lowVal, sym) : undefined,
            lowNum: lowVal,
            volume: volVal !== null ? assetVolume(sym, volVal, live) : undefined,
            volumeNum: volVal,
            amount: amountVal !== null ? formatAmountYuan(amountVal) : undefined,
            amountNum: amountVal,
            tone: toneFromNumber(changePctVal),
          },
        ];
      }),
    ),
    watchlistPreview: {
      symbol: safeText(assetDataHubState?.previewSymbol || ''),
      bars: asArray(assetDataHubState?.previewBars),
    },
    quoteMetrics,
    windMetrics,
    windMetricsOpen: Boolean(assetState.windMetricsOpen),
    windRail: windRail !== undefined ? windRail : (assetBridge?.getWindRailModel?.() ?? null),
    assetSearch: assetSearch !== undefined ? assetSearch : (assetBridge?.getAssetSearchModel?.() ?? null),
    terminalSnapshot,
    topicTabs,
    topicBlocks,
    topicLoading: Boolean(assetDataHubState?.topicLoading),
    topicError: assetDataHubState?.topicError
      ? safeText(assetDataHubState.topicError)
      : assetState.errors?.topic
        ? safeText(assetState.errors.topic)
        : null,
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
    ...(valuation ? { valuation } : {}),
    ...(assetState?.chartController ? { chartController: assetState.chartController } : {}),
    onSelectTopic,
    onSelectSymbol,
    onRefresh,
    onHandoffToFinGPT,
    onPreviewSymbol,
    onSearchAssets,
    onCreateWatchlist,
    onAddWatchlistSymbol,
    onRemoveWatchlistItem,
    onDeleteWatchlist,
    onRenameWatchlist,
    onReorderWatchlists,
    onReorderWatchlistItems,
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
      if (record.status === 'completed') setSuccess('真实数据快照已生成，可带入 Harness Agent 继续研究。');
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
            if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
              window.dispatchEvent(new CustomEvent('rwb:harness-open', {
                detail: {
                  groupId: 'macro',
                  prompt: title ? `请基于外部情报「${title}」核查相关研究依据与后续影响。` : '请基于当前外部情报展开深度研究：',
                  statusMessage: title ? `已载入情报：${title}` : '已载入外部情报上下文',
                },
              }));
            }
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
          else if (action === 'handoff') {
            const title = dossierController.state.detail?.title || dossierController.state.detail?.symbol || '当前研究档案';
            const method = payload?.action || dossierController.state.forms?.handoff?.action || 'update_view';
            if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
              window.dispatchEvent(new CustomEvent('rwb:harness-open', {
                detail: {
                  groupId: 'strategy',
                  prompt: `请基于研究档案「${title}」（动作：${method}）核查原始证据并更新研究判断：`,
                  statusMessage: `已带入档案：${title}`,
                },
              }));
            }
          }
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
        onSearchHandoff: () => {
          const sec = state.route.section || 'market';
          const latest = [...getWorkbenchQueries()].filter(q => q?.section === sec).sort((a, b) => (b?.created_at || 0) - (a?.created_at || 0))[0];
          const queryLabel = latest?.query?.query || latest?.dataset?.title || sec;
          if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
            window.dispatchEvent(new CustomEvent('rwb:harness-open', {
              detail: {
                groupId: 'common',
                prompt: `请基于主题检索结果「${queryLabel}」核验原始来源并梳理关键结论：`,
                statusMessage: `已带入主题检索：${queryLabel}`,
              },
            }));
          }
        },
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
            if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
              window.dispatchEvent(new CustomEvent('rwb:harness-open', {
                detail: {
                  groupId: 'tech',
                  prompt: action === 'brief'
                    ? `请整理「${itemTitle}」的研究简报与核查要点。`
                    : `请基于「${itemTitle}」继续深入研究并核实原文来源。`,
                  statusMessage: `已载入 AI 资讯：${itemTitle}`,
                },
              }));
            }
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
        onMountPluginHost: () => { pluginWorkspace.sync(); },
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
        onFilterChange: (patch = {}) => {
          Object.assign(cap, patch);
          if (
            (Object.hasOwn(patch, 'source') || Object.hasOwn(patch, 'group')) &&
            (cap.kindFilter || 'skill') === 'skill' &&
            (cap.view || 'library') === 'library'
          ) {
            const kindParam = cap.context || cap.kindFilter || 'skill';
            const nextHash = capabilityWorkspaceHash(kindParam, cap.view || 'library', {
              source: cap.source,
              group: cap.group,
            });
            if (ctx.window?.location?.hash !== nextHash && ctx.history?.replaceState) {
              ctx.history.replaceState(null, '', nextHash);
            }
            if (state.route?.page === 'skills') {
              if (['builtin', 'mine'].includes(cap.source)) state.route.capabilitySource = cap.source;
              else delete state.route.capabilitySource;
              if (cap.group && cap.group !== 'all') state.route.capabilityGroup = cap.group;
              else delete state.route.capabilityGroup;
            }
          }
          render();
        },
        onPreviewEntry: (entry) => {
          if (!entry?.id) return;
          if (entry.kind === 'tool') void capabilityActions.handleClick({ toolDetail: entry.id });
          else if (entry.kind === 'data') void capabilityActions.handleClick({ dataCapabilityDetail: entry.id });
          else void capabilityActions.handleClick({ skillDetail: entry.id });
        },
        onClosePreview: () => { if (!capabilityActions.closePreview({ restoreFocus: false })) capabilityController.close(); },
        onUseEntry: (entry) => {
          if (!entry?.id) return;
          if (!capabilityActions.closePreview({ restoreFocus: false })) capabilityController.close();
          const isTool = entry.kind === 'tool' || entry.kind === 'data';
          const toolId = entry.toolId || entry.id;
          const isInvestor = String(entry.instituteGroup || '').startsWith('investors');
          const groupId = isTool
            ? 'common'
            : (entry.instituteGroup && entry.instituteGroup !== 'investors_cn' && entry.instituteGroup !== 'investors_global'
              ? entry.instituteGroup
              : isInvestor
                ? 'investors'
                : 'common');
          const promptText = isTool
            ? `请调用数据接口「${entry.name || toolId}」（${toolId}）获取真实数据并完成分析：`
            : isInvestor
              ? `请结合「${entry.name || entry.id}」投资视角审视当前研究标的与核心假设：`
              : `请使用技能「${entry.name || entry.id}」（${entry.id}）开展研究：`;
          if (!isTool && typeof window !== 'undefined' && window.localStorage) {
            try {
              const key = 'rwb.skill_usage.v1';
              const raw = JSON.parse(window.localStorage.getItem(key) || '{}');
              const prev = raw && typeof raw === 'object' && raw[entry.id] && typeof raw[entry.id] === 'object' ? raw[entry.id] : {};
              raw[entry.id] = {
                ...prev,
                count: Number(prev.count || 0) + 1,
                lastUsedAt: Date.now(),
              };
              window.localStorage.setItem(key, JSON.stringify(raw));
              window.dispatchEvent(new CustomEvent('rwb:skill-usage-updated'));
            } catch {
              /* ignore storage errors */
            }
          }
          const detailPayload = {
            groupId,
            prompt: promptText,
            statusMessage: isTool
              ? `已挂载接口：${entry.name || toolId}`
              : isInvestor
                ? `已叠加审视视角：${entry.name || entry.id}`
                : `已挂载主技能：${entry.name || entry.id}`,
          };
          if (isTool) {
            detailPayload.attachTool = {
              id: toolId,
              name: entry.name || toolId,
              domain: entry.category || '',
              ...(entry.sampleParams && typeof entry.sampleParams === 'object'
                ? { sampleParams: entry.sampleParams }
                : {}),
            };
          } else {
            const fullCap = (catalog.capabilities || []).find((c) => c.id === entry.id);
            const rawTools = Array.isArray(entry.tools) && entry.tools.length
              ? entry.tools
              : Array.isArray(fullCap?.metadata?.required_tools)
                ? fullCap.metadata.required_tools
                : [];
            const rawInputs = Array.isArray(fullCap?.metadata?.inputs)
              ? fullCap.metadata.inputs.map((i) => ({
                  name: String(i.name || ''),
                  label: String(i.label || ''),
                  required: Boolean(i.required),
                }))
              : [];
            detailPayload.attachSkill = {
              id: entry.id,
              name: entry.name || entry.id,
              role: isInvestor ? 'perspective' : 'primary',
              instituteGroup: entry.instituteGroup || '',
              requiredTools: rawTools,
              inputs: rawInputs,
            };
          }
          if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
            window.dispatchEvent(new CustomEvent('rwb:harness-open', { detail: detailPayload }));
          }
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
        onCancelForm: () => {
          const hadDetail = Boolean(cap.detail?.id) && (cap.form === 'copy' || cap.form === 'editor');
          cap.form = '';
          cap.editor = null;
          if (hadDetail) { cap.error = ''; render(); }
          else capabilityController.close();
        },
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
        onSubmitCopy: async (payload) => {
          cap.copy = { name: String(payload?.name || '').trim() };
          const copied = await capabilityController.copy();
          if (copied?.id) capabilityController.edit();
        },
        onCapabilityAction: async (id, action) => {
          if (id && cap.detail?.id !== id) await capabilityController.open(id);
          if (action === 'edit') capabilityController.edit();
          else if (action === 'copy') {
            cap.error = '';
            cap.form = 'copy';
            cap.copy = { name: cap.detail?.name ? `${cap.detail.name}（自定义）` : '' };
            render();
          }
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
        onRefresh: () => { if (!getReportWorkflowBusy()) void loadReportPage(undefined, { refreshList: true }); },
        onSelectProject: (projectId) => {
          if (!projectId) return;
          ctx.history.pushState(null, '', reportHref(projectId, 'production'));
          void showRoute();
        },
        onDirectoryFilterChange: ({ query, status }) => {
          const params = new URLSearchParams({ q: String(query || '').slice(0, 120), status: String(status || 'all') });
          const curId = state.route.reportProjectId;
          const base = curId ? `#/reports/${encodeURIComponent(curId)}` : '#/reports';
          ctx.history.pushState(null, '', `${base}?${params}`);
          void showRoute();
        },
        onTabChange: (tab) => {
          const pid = state.route.reportProjectId || getReportWorkflowDetail()?.id || '';
          ctx.history.pushState(null, '', reportHref(pid, tab, tab === 'production' ? state.route.reportRunId : ''));
          void showRoute();
        },
        onSelectRun: (runId) => {
          const pid = state.route.reportProjectId || getReportWorkflowDetail()?.id || '';
          ctx.history.pushState(null, '', reportHref(pid, state.route.reportTab || 'production', runId));
          void showRoute();
        },
        onTriggerRun: (projectId, historical) => void reportOperations.handle(historical ? { runHistoricalReportWorkflow: projectId } : { runReportWorkflow: projectId }),
        onCancelRun: (runId) => void reportOperations.handle({ cancelReportRun: runId }),
        onRetryRun: (runId) => void reportOperations.handle({ retryReportRun: runId }),
        onProbeProvider: (providerId) => void reportOperations.handle({ probeReportProvider: providerId }),
        onReportAction: (action, payload = {}) => {
          if (action === 'prepareWeeklyProduction') void reportOperations.handle({ prepareWeeklyProduction: payload?.projectId || state.route.reportProjectId });
          else if (action === 'publishWeeklyProduction') void reportOperations.handle({ publishWeeklyProduction: payload?.version });
        },
        onSaveSchedule: (projectId, values) => void reportOperations.saveSchedule(projectId, {
          kind: values.kind,
          enabled: Boolean(values.enabled && values.kind !== 'manual'),
          timezone: values.timezone || 'Asia/Shanghai',
          once_at: values.kind === 'once' ? values.onceAt || null : null,
          weekday: values.kind === 'weekly' ? Number(values.weekday) : null,
          day_of_month: values.kind === 'monthly' ? Number(values.dayOfMonth || 1) : null,
          hour: ['daily', 'weekly', 'monthly'].includes(values.kind) ? Number(values.hour) : null,
          minute: ['daily', 'weekly', 'monthly'].includes(values.kind) ? Number(values.minute) : null,
          dispatch_mode: values.dispatchMode || 'mcp_pull',
          webhook_url: values.dispatchMode === 'webhook' ? (values.webhookUrl || '').trim() || null : null,
        }),
        onQuickCreate: (payload) => reportOperations.quickCreate(payload),
        onRenameWorkflow: (projectId, name) => reportOperations.renameWorkflow(projectId, name),
        onReorderWorkflows: (workflowIds) => reportOperations.reorderWorkflows(workflowIds),
        onDeleteWorkflow: (projectId, name) => reportOperations.deleteWorkflow(projectId, name),
        onDispatchHarness: (projectId, payload) => reportOperations.dispatchHarness(projectId, payload),
        onUploadArtifact: (runId, files, opts) => reportOperations.uploadArtifact(runId, files, opts),
        onReviewRun: (runId, payload) => reportOperations.reviewRun(runId, payload),
        onSaveSpec: (projectId, manifestPatch, opts) => reportOperations.saveSpec(projectId, manifestPatch, opts),
        onUploadTemplate: (projectId, file, targetDir) => reportOperations.uploadTemplate(projectId, file, targetDir),
        onFetchBrief: (projectId, runId) => reportOperations.fetchBrief(projectId, runId),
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
