/**
 * FinGPT M1 External Harness client helpers:
 * - Grouped Harness / Model option builder with session-family switching boundary
 * - Millisecond optimistic instant switcher (no state.busy lock, no blocking loadCatalog)
 * - Unified 5-artifact projection & granular SSE event reducer
 * - Real duration / token formatters (strictly '--' when unavailable)
 */

const asArray = (value) => (Array.isArray(value) ? value : []);
const safeText = (value, fallback = '') => (value == null ? fallback : String(value));

export const EXTERNAL_HARNESS_GROUP_LABEL = '外置 Harness';

export const CROSS_REVIEW_PERSPECTIVES = Object.freeze([
  { id: 'data_audit', label: '数据口径与数字核验' },
  { id: 'red_team', label: '反方质疑与逻辑漏洞' },
  { id: 'comprehensive', label: '综合独立复核' },
]);

export function crossReviewPerspectiveLabel(perspective) {
  const key = safeText(perspective).trim().toLowerCase();
  const matched = CROSS_REVIEW_PERSPECTIVES.find((p) => p.id === key);
  return matched ? matched.label : '综合独立复核';
}

export function normalizeCollaborationPayload(collaboration, _mode) {
  if (!collaboration || typeof collaboration !== 'object') return undefined;
  if (collaboration.enabled !== true) return undefined;
  const seen = new Set();
  const workers = [];
  for (const raw of asArray(collaboration.workers)) {
    if (!raw || typeof raw !== 'object') continue;
    const harnessId = safeText(raw.harness_id ?? raw.harnessId).trim();
    if (!harnessId || seen.has(harnessId)) continue;
    seen.add(harnessId);
    const model = safeText(raw.model ?? raw.model_id ?? raw.modelId).trim();
    const effort = safeText(raw.reasoning_effort ?? raw.reasoningEffort).trim();
    const role = safeText(raw.role).trim();
    workers.push({
      harness_id: harnessId,
      ...(model ? { model } : {}),
      ...(effort ? { reasoning_effort: effort } : {}),
      ...(role ? { role } : {}),
    });
    if (workers.length >= 2) break;
  }
  if (!workers.length) return undefined;
  return { enabled: true, workers };
}

export const ASOF_INVALID_ERROR = '请输入有效的历史研究时点（YYYY-MM-DD，不能晚于今天）';

function pad2(n) {
  return String(n).padStart(2, '0');
}

function formatLocalIsoDate(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

/**
 * Strictly parse & validate a historical `/asof` date (`YYYY-MM-DD`, `YYYYMMDD`, `YYYY/MM/DD`).
 * Rejects impossible calendar dates (e.g. `2024-02-30`, `2024-13-45`) and future dates (`> today`).
 */
export function parseAsOfDateInput(raw, now = new Date()) {
  const text = safeText(raw).trim();
  if (!text) return { ok: false, error: ASOF_INVALID_ERROR };
  let year = 0;
  let month = 0;
  let day = 0;
  let m = text.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
  if (m) {
    year = Number(m[1]);
    month = Number(m[2]);
    day = Number(m[3]);
  } else {
    m = text.match(/^(\d{4})(\d{2})(\d{2})$/);
    if (!m) return { ok: false, error: ASOF_INVALID_ERROR };
    year = Number(m[1]);
    month = Number(m[2]);
    day = Number(m[3]);
  }
  if (year < 1900 || year > 2100 || month < 1 || month > 12 || day < 1 || day > 31) {
    return { ok: false, error: ASOF_INVALID_ERROR };
  }
  const dt = new Date(year, month - 1, day);
  if (dt.getFullYear() !== year || dt.getMonth() !== month - 1 || dt.getDate() !== day) {
    return { ok: false, error: ASOF_INVALID_ERROR };
  }
  const normalized = `${String(year).padStart(4, '0')}-${pad2(month)}-${pad2(day)}`;
  const todayStr = formatLocalIsoDate(now instanceof Date && !Number.isNaN(now.valueOf()) ? now : new Date());
  if (normalized > todayStr) {
    return { ok: false, error: ASOF_INVALID_ERROR };
  }
  return { ok: true, date: normalized, label: `截至 ${normalized}` };
}

/** Compute quick `/asof` historical date presets: 上月末 / 上季末 / 去年底. */
export function computeAsOfPresets(now = new Date()) {
  const base = now instanceof Date && !Number.isNaN(now.valueOf()) ? now : new Date();
  const y = base.getFullYear();
  const m = base.getMonth(); // 0..11
  const prevMonthEnd = new Date(y, m, 0);
  const currentQuarterStartMonth = Math.floor(m / 3) * 3;
  const prevQuarterEnd = new Date(y, currentQuarterStartMonth, 0);
  const prevYearEnd = new Date(y - 1, 11, 31);
  return [
    { id: 'prev-month-end', name: '上月末', date: formatLocalIsoDate(prevMonthEnd), label: `截至 ${formatLocalIsoDate(prevMonthEnd)}` },
    { id: 'prev-quarter-end', name: '上季末', date: formatLocalIsoDate(prevQuarterEnd), label: `截至 ${formatLocalIsoDate(prevQuarterEnd)}` },
    { id: 'prev-year-end', name: '去年底', date: formatLocalIsoDate(prevYearEnd), label: `截至 ${formatLocalIsoDate(prevYearEnd)}` },
  ];
}

export function cleanHarnessDisplayName(name) {
  const raw = safeText(name).trim();
  if (!raw) return '';
  return raw
    .replace(/\s*\((?:agy|dsh)\)(?=\s*(?:·|$))/gi, '')
    .replace(/\b(Codex|Gemini)\s+CLI(?=\s*(?:·|$))/gi, '$1')
    .trim();
}

export function formatCliErrorInfo(rawError) {
  const raw = safeText(rawError).trim();
  if (!raw) return null;
  if (/MISSING_CREDENTIAL|ANTHROPIC_API_KEY|OPENAI_API_KEY|DEEPSEEK_API_KEY|api[_ ]?key.*missing|未配置.*凭据/i.test(raw)) {
    return {
      title: '外部 Agent 凭据未配置或已失效',
      detail: '请在「设置 → 外部 Agent」检查 API Key 或重新登录对应 CLI 工具。',
      raw,
      needsAgentSettings: true,
    };
  }
  if (/ENOENT|command not found|missing_binary|not installed|未安装|未检测到.*CLI/i.test(raw)) {
    return {
      title: '未检测到外部 Agent CLI 可执行文件',
      detail: '请确认本机已安装对应 CLI，或在「设置 → 外部 Agent」中检查命令路径并重新探测。',
      raw,
      needsAgentSettings: true,
    };
  }
  if (/HTTP\s*40[13]|unauthorized|authentication|invalid[_ ]?api[_ ]?key|token expired|login required|认证失败|登录已过期/i.test(raw)) {
    return {
      title: '外部 Agent 认证失效或权限不足',
      detail: '当前外部 Agent 登录态已过期或无模型权限，请在「设置 → 外部 Agent」重新探测或更新凭据。',
      raw,
      needsAgentSettings: true,
    };
  }
  if (/HTTP\s*429|rate[_ ]?limit|quota|insufficient_quota|billing|额度不足|限流/i.test(raw)) {
    return {
      title: '外部 Agent 额度不足或触发限流',
      detail: '当前模型请求达到限流或配额上限，可切换其他底座/模型后重试本轮。',
      raw,
      needsAgentSettings: true,
    };
  }
  if (/timeout|timed out|deadline exceeded|执行超时/i.test(raw)) {
    return {
      title: '外部 Agent 执行超时',
      detail: '已保留已完成步骤与中间产物，可适当缩小研究范围或直接重试本轮。',
      raw,
      needsAgentSettings: false,
    };
  }
  if (/ECONNREFUSED|unreachable|connect error|network error|connection reset/i.test(raw)) {
    return {
      title: '无法连接外部 Agent 服务',
      detail: '请检查本地服务或网络代理状态，并在「设置 → 外部 Agent」重新探测连接。',
      raw,
      needsAgentSettings: true,
    };
  }
  return {
    title: '本轮研究未完成',
    detail: raw,
    raw,
    needsAgentSettings: false,
  };
}

function parseMaybeJsonObject(value) {
  if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  if (typeof value !== 'string' || !value.trim()) return null;
  try {
    const parsed = JSON.parse(value);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

function stripMcpPrefix(toolName) {
  return safeText(toolName)
    .trim()
    .replace(/^mcp__[a-z0-9_-]+__/i, '');
}

function extractPrimaryParam(argsObj) {
  if (!argsObj || typeof argsObj !== 'object') return '';
  const nested = parseMaybeJsonObject(argsObj.arguments || argsObj.arguments_json || argsObj.params);
  const src = nested || argsObj;
  // 公告正文查询（view=disclosure_body + article_id=AN20261215...）：提取日期与简码便于列表区分
  const viewStr = safeText(src.view || '').trim();
  const articleId = safeText(src.article_id || '').trim();
  if (viewStr.toLowerCase() === 'disclosure_body' && articleId) {
    const anDate = articleId.match(/^AN(\d{4})(\d{2})(\d{2})(\d*)$/i);
    if (anDate) {
      const shortDate = `${anDate[2]}-${anDate[3]}`;
      const tail = anDate[4] ? `#${anDate[4].slice(-4)}` : '';
      return `disclosure_body · ${shortDate}${tail ? ` ${tail}` : ''}`;
    }
    return `disclosure_body · ${articleId.slice(-8)}`;
  }
  const candidate =
    src.windcode ||
    src.query ||
    src.keyword ||
    src.asset ||
    src.assets ||
    src.symbol ||
    src.symbols ||
    src.code ||
    src.codes ||
    src.index_set ||
    src.index ||
    src.indexes ||
    src.dataset ||
    src.board_type ||
    src.board ||
    src.name ||
    src.skill_id ||
    src.skill_name ||
    src.path ||
    src.file_path ||
    src.series ||
    src.metric ||
    src.view ||
    src.article_id ||
    src.command ||
    src.cmd ||
    '';
  const primary = Array.isArray(candidate)
    ? candidate.map((v) => safeText(v).trim()).filter(Boolean).slice(0, 3).join('、')
    : safeText(candidate).trim().slice(0, 80);
  const secondary = safeText(src.dataset || src.board_type || '').trim();
  if (
    primary &&
    secondary &&
    secondary.toLowerCase() !== primary.toLowerCase() &&
    !primary.toLowerCase().includes(secondary.toLowerCase())
  ) {
    return `${primary} · ${secondary}`.slice(0, 80);
  }
  return primary;
}

/**
 * Unwrap generic proxy tool names (such as `rwb_datahub_execute_tool` or `mcp__rwb-datahub__*`)
 * into real tool names + key parameters and extract Skill metadata when present.
 */
export function unwrapToolCallMeta(raw) {
  if (!raw || typeof raw !== 'object') {
    return { toolName: '', innerToolName: '', skillId: '', skillName: '', paramHint: '', displaySummary: '' };
  }
  const rawTool = safeText(raw.tool_name || raw.name || '').trim();
  const argsObj = parseMaybeJsonObject(raw.arguments ?? raw.args ?? raw.input);
  let innerToolName = safeText(raw.inner_tool_name || raw.innerToolName || '').trim();
  const strippedRawTool = stripMcpPrefix(rawTool);
  if (!innerToolName && /^rwb_datahub_execute_tool$/i.test(strippedRawTool) && argsObj) {
    innerToolName = safeText(argsObj.tool_name || argsObj.tool || argsObj.name || '').trim();
  }
  const effectiveTool = stripMcpPrefix(innerToolName || strippedRawTool);
  const skillId = safeText(
    raw.skill_id || raw.skillId || (argsObj && (argsObj.skill_id || argsObj.skillId)) || '',
  ).trim();
  const skillName = safeText(
    raw.skill_name || raw.skillName || (argsObj && (argsObj.skill_name || argsObj.skillName)) || '',
  ).trim();
  const paramHint = extractPrimaryParam(argsObj);
  const rawSummary = safeText(raw.summary || raw.title || '').trim();

  let displaySummary = rawSummary;
  if (skillName || skillId) {
    const label = skillName || skillId;
    displaySummary = rawSummary && rawSummary.includes(label) ? rawSummary : `调用技能 · ${label}`;
  } else if (innerToolName && (!rawSummary || /rwb_datahub_execute_tool|mcp__rwb-datahub__/i.test(rawSummary))) {
    displaySummary = paramHint ? `${effectiveTool} · ${paramHint}` : effectiveTool;
  } else if (effectiveTool && (!rawSummary || rawSummary === rawTool || /^mcp__rwb-datahub__/i.test(rawSummary))) {
    displaySummary = paramHint ? `${effectiveTool} · ${paramHint}` : effectiveTool;
  }

  return {
    toolName: effectiveTool,
    innerToolName: stripMcpPrefix(innerToolName),
    skillId,
    skillName,
    paramHint,
    displaySummary,
  };
}

const EXCLUDED_FINGPT_HARNESS_RE = /workbuddy|claude[_ -]?desktop|t3[_ -]?code/i;

export const HARNESS_STATUS_LABELS = Object.freeze({
  ready: '就绪',
  missing_binary: '未安装',
  not_installed: '未安装',
  needs_config: '待配置',
  unconfigured: '待配置',
  disabled: '已停用',
  unreachable: '不可用',
  error: '不可用',
});

export function harnessStatusLabel(item) {
  if (!item || typeof item !== 'object') return '未安装';
  const status = safeText(item.status).trim().toLowerCase();
  if (status && Object.hasOwn(HARNESS_STATUS_LABELS, status)) {
    return HARNESS_STATUS_LABELS[status];
  }
  return item.available ? '就绪' : '未安装';
}

export function isHarnessAllowedForFinGPT(item) {
  if (!item || typeof item !== 'object') return false;
  if (item.fingpt_supported === false) return false;
  if (item.enabled === false) return false;
  const check = `${safeText(item.id)} ${safeText(item.name)} ${safeText(item.command)}`;
  if (EXCLUDED_FINGPT_HARNESS_RE.test(check)) return false;
  return true;
}

export function harnessModelsFor(item) {
  if (!item || typeof item !== 'object') return [];
  const labelMap = item.model_labels && typeof item.model_labels === 'object' ? item.model_labels : {};

  // Authoritative ordered model_entries from backend (strictly enabled models in user-defined order)
  if (Array.isArray(item.model_entries)) {
    const seen = new Set();
    const out = [];
    for (const entry of item.model_entries) {
      if (!entry || entry.enabled === false) continue;
      const id = safeText(entry.id).trim();
      if (!id || seen.has(id)) continue;
      seen.add(id);
      const friendly = safeText(entry.label || labelMap[id] || id).trim() || id;
      out.push({ id, label: friendly });
    }
    return out;
  }

  const hidden = new Set(asArray(item.hidden_models).map((id) => safeText(id).trim()).filter(Boolean));
  const raw = [
    ...asArray(item.available_models),
    ...asArray(item.custom_models),
    ...asArray(item.models),
    item.model,
    item.default_model,
  ];
  const seen = new Set();
  const out = [];
  for (const entry of raw) {
    const id = safeText(typeof entry === 'string' ? entry : entry?.id || entry?.value || entry?.name).trim();
    if (!id || seen.has(id) || hidden.has(id)) continue;
    seen.add(id);
    const label = safeText(
      typeof entry === 'string' ? labelMap[id] || id : entry?.name || entry?.label || labelMap[id] || id,
    ).trim() || id;
    out.push({ id, label });
  }
  return out;
}

export function encodeExternalHarnessValue(harnessId, model = '', reasoningEffort = '') {
  const payload = {
    kind: 'external_harness',
    harnessId: safeText(harnessId),
    model: safeText(model),
  };
  if (reasoningEffort) payload.reasoningEffort = safeText(reasoningEffort);
  return JSON.stringify(payload);
}

export function parseComposerModelSelection(rawValue) {
  if (!rawValue || typeof rawValue !== 'string') return null;
  if (rawValue === 'local') return { kind: 'local' };
  if (rawValue === 'runtime-current') return { kind: 'runtime-current' };
  try {
    const parsed = JSON.parse(rawValue);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
    if (parsed.kind === 'external_harness' && parsed.harnessId) {
      return {
        kind: 'external_harness',
        harnessId: safeText(parsed.harnessId),
        model: safeText(parsed.model),
        reasoningEffort: safeText(parsed.reasoningEffort || parsed.reasoning_effort || ''),
      };
    }
  } catch {
    return null;
  }
  return null;
}

export function resolveSessionFamily(detail) {
  if (!detail || !detail.id) return null;
  return 'external_harness';
}

export function emptyHarnessesCatalog(loaded = false) {
  return {
    allowed: false,
    access_allowed: false,
    legacy_engines_enabled: false,
    items: [],
    preference: null,
    loaded: Boolean(loaded),
  };
}

export function harnessesCatalogLoading(catalog) {
  if (harnessesAuthorized(catalog)) return false;
  if (catalog?.pending && typeof catalog.pending.has === 'function' && catalog.pending.has('harnesses')) {
    return true;
  }
  return catalog?.harnesses?.loaded === false;
}

export function applyHarnessesCatalog({ catalog, state, data, loadCatalog }) {
  const allowed = data?.allowed !== false && data?.access_allowed !== false;
  catalog.harnesses = allowed
    ? {
        ...data,
        allowed: true,
        access_allowed: true,
        legacy_engines_enabled: false,
        items: asArray(data?.items),
        preference: data?.preference || null,
        loaded: true,
      }
    : emptyHarnessesCatalog(true);
  if (allowed && !state.route.sessionId && state.selectedHarnessId === undefined) {
    const pref = data?.preference || {};
    const preferredId = pref.effective_harness_id || pref.harness_id || '';
    if (preferredId) {
      state.selectedHarnessId = preferredId;
      state.selectedHarnessModel = pref.effective_model || pref.model || '';
      state.selectedReasoningEffort = pref.reasoning_effort || '';
    }
  }
  if (allowed && (!Array.isArray(catalog.harnessSessions) || !catalog.harnessSessions.length)) {
    void loadCatalog(['harnessSessions']);
  }
}

export function handleHarnessesCatalogError({ name, catalog, error, safeLog }) {
  if (name === 'harnesses') {
    catalog.harnesses = emptyHarnessesCatalog(true);
    safeLog('harnesses_unavailable', { status: error?.status });
  } else if (name === 'harnessSessions') {
    catalog.harnessSessions = [];
  } else {
    return;
  }
  if (error?.status === 403 || error?.code === 'external_harness_forbidden') {
    delete catalog.errors[name];
    delete catalog.errorDetails[name];
  }
}

export function bindHarnessesCatalogSync(arg) {
  if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
  const loadCatalog = typeof arg === 'function' ? arg : arg?.loadCatalog;
  const catalog = typeof arg === 'object' ? arg?.catalog : null;
  const state = typeof arg === 'object' ? arg?.state : null;
  const render = typeof arg === 'object' ? arg?.render : null;
  window.addEventListener('rwb:harnesses-updated', (event) => {
    const payload = event?.detail?.payload;
    if (payload && catalog) {
      catalog.harnesses = {
        ...(catalog.harnesses || emptyHarnessesCatalog(true)),
        allowed: true,
        access_allowed: true,
        loaded: true,
        ...(Array.isArray(payload.items) ? { items: payload.items } : {}),
        ...(payload.preference !== undefined ? { preference: payload.preference } : {}),
      };
      if (state?.route?.page && ['fingpt', 'qa', 'specialist'].includes(state.route.page)) {
        render?.();
      }
      return;
    }
    if (state?.route?.page && state.route.page === 'settings') return;
    if (typeof loadCatalog === 'function') void loadCatalog(['harnesses']);
  });
}

export function fetchCatalogEntry(name, api, state, currentSettingsSection) {
  if (name === 'deletedSessions') return api.sessions('deleted');
  if (name === 'harnesses') return api.harnesses(false);
  if (name === 'harnessSessions') return api.fingptHarnessSessions();
  if (name === 'tabbit') return api.tabbitStatus();
  if (name === 'integrations') return api.integrations(state.route.page === 'settings' && currentSettingsSection() === 'data' ? 'data' : 'all');
  return api[name]();
}

export function harnessesAuthorized(catalog) {
  const registry = catalog?.harnesses;
  if (!registry || typeof registry !== 'object') return false;
  if (registry.access_allowed === false || registry.allowed === false) return false;
  return Array.isArray(registry.items);
}

/**
 * Build grouped composer model/harness options (pure external harnesses only).
 */
function normalizeReasoningLevels(raw) {
  return asArray(raw)
    .map((lvl) => {
      if (!lvl || typeof lvl !== 'object') return null;
      const id = safeText(lvl.id).trim();
      if (!id) return null;
      return {
        id,
        label: safeText(lvl.label || id).trim() || id,
        ...(lvl.model_id ? { modelId: safeText(lvl.model_id).trim() } : {}),
      };
    })
    .filter(Boolean);
}

function providerShortLabel(item) {
  const id = safeText(item?.id).toLowerCase();
  const name = safeText(item?.name).trim();
  if (id === 'builtin-codex' || /codex/i.test(name)) return 'Codex';
  if (id === 'builtin-claude' || /claude/i.test(name)) return 'Claude';
  if (id === 'builtin-agy' || /antigravity|\bagy\b/i.test(name)) return 'Agy';
  if (id === 'builtin-external-dsh' || /\bdsh\b|deepseek/i.test(name)) return 'DSH';
  if (id === 'builtin-opencode' || /opencode/i.test(name)) return 'OC';
  if (id === 'builtin-openclaw' || /openclaw/i.test(name)) return 'Claw';
  if (id === 'builtin-hermes' || /hermes/i.test(name)) return 'Hermes';
  return name.slice(0, 6) || 'CLI';
}

/**
 * Build structured 3-pane picker data (Providers rail + Base Models + Thinking Levels)
 * for FinGPTModelPicker when external harnesses are authorized.
 */
export function buildHarnessPickerData({ catalog = {}, state = {}, detail = null, page = 'fingpt' } = {}) {
  if (page !== 'fingpt' || !harnessesAuthorized(catalog)) return null;
  const sessionFamily = resolveSessionFamily(detail);
  const harnessItems = asArray(catalog.harnesses.items).filter(isHarnessAllowedForFinGPT);
  const pref = catalog.harnesses.preference || {};

  const activeHarnessId =
    sessionFamily === 'external_harness'
      ? safeText(detail?.harness_id || state?.selectedHarnessId)
      : safeText(
          state?.selectedHarnessId !== undefined && state?.selectedHarnessId !== null
            ? state.selectedHarnessId
            : pref.effective_harness_id || pref.harness_id || '',
        );
  const activeModelId =
    sessionFamily === 'external_harness'
      ? safeText(detail?.base_model || detail?.model || state?.selectedHarnessModel)
      : safeText(
          state?.selectedHarnessModel !== undefined && state?.selectedHarnessModel !== null
            ? state.selectedHarnessModel
            : pref.effective_model || pref.model || '',
        );
  const activeReasoningEffort =
    sessionFamily === 'external_harness'
      ? safeText(detail?.reasoning_effort || state?.selectedReasoningEffort || '')
      : safeText(
          state?.selectedReasoningEffort !== undefined && state?.selectedReasoningEffort !== null
            ? state.selectedReasoningEffort
            : pref.reasoning_effort || '',
        );

  const providers = [];
  const favorites = [];

  for (const item of harnessItems) {
    const cleanName = cleanHarnessDisplayName(item.name) || item.id;
    const statusText = harnessStatusLabel(item);
    const isReady = Boolean(item.available) && safeText(item.status || 'ready').toLowerCase() === 'ready';
    const labelMap = item.model_labels && typeof item.model_labels === 'object' ? item.model_labels : {};
    const models = [];

    if (Array.isArray(item.model_entries)) {
      for (const entry of item.model_entries) {
        if (!entry || entry.enabled === false) continue;
        const id = safeText(entry.id).trim();
        if (!id) continue;
        const label = safeText(entry.label || labelMap[id] || id).trim() || id;
        const reasoningLevels = normalizeReasoningLevels(entry.reasoning_levels);
        const defaultReasoningEffort = safeText(
          entry.default_reasoning_effort || reasoningLevels[0]?.id || '',
        ).trim();
        const modelItem = {
          id,
          label,
          favorite: Boolean(entry.favorite),
          custom: Boolean(entry.custom),
          reasoningLevels,
          defaultReasoningEffort,
        };
        models.push(modelItem);
        if (modelItem.favorite) {
          favorites.push({
            harnessId: item.id,
            harnessName: cleanName,
            harnessShortLabel: providerShortLabel({ ...item, name: cleanName }),
            modelId: id,
            modelLabel: label,
            reasoningLevels,
            defaultReasoningEffort,
            disabled: false,
            disabledReason: undefined,
          });
        }
      }
    } else {
      const levelsMap = item.model_reasoning_levels && typeof item.model_reasoning_levels === 'object' ? item.model_reasoning_levels : {};
      const defaultsMap = item.model_default_reasoning && typeof item.model_default_reasoning === 'object' ? item.model_default_reasoning : {};
      for (const m of harnessModelsFor(item)) {
        const reasoningLevels = normalizeReasoningLevels(levelsMap[m.id]);
        const defaultReasoningEffort = safeText(defaultsMap[m.id] || reasoningLevels[0]?.id || '').trim();
        models.push({
          id: m.id,
          label: m.label,
          favorite: asArray(item.favorite_models).includes(m.id),
          custom: asArray(item.custom_models).includes(m.id),
          reasoningLevels,
          defaultReasoningEffort,
        });
      }
    }

    providers.push({
      id: item.id,
      name: cleanName,
      shortLabel: providerShortLabel({ ...item, name: cleanName }),
      status: safeText(item.status || (isReady ? 'ready' : 'not_installed')),
      statusLabel: statusText,
      available: isReady,
      defaultModel: safeText(item.default_model || item.model || ''),
      disabled: false,
      disabledReason: undefined,
      models,
    });
  }

  // Resolve concise trigger summary
  const activeProvider =
    providers.find((p) => p.id === activeHarnessId) ||
    providers.find((p) => p.available) ||
    null;
  let activeModelObj = null;
  let resolvedEffort = activeReasoningEffort;
  if (activeProvider) {
    activeModelObj =
      activeProvider.models.find(
        (m) =>
          m.id === activeModelId ||
          m.reasoningLevels.some((lvl) => lvl.modelId && lvl.modelId === activeModelId),
      ) || null;
    if (activeModelObj && activeModelObj.reasoningLevels.length) {
      const byVariant = activeModelObj.reasoningLevels.find((lvl) => lvl.modelId === activeModelId);
      if (!resolvedEffort && byVariant) resolvedEffort = byVariant.id;
      if (!resolvedEffort) resolvedEffort = activeModelObj.defaultReasoningEffort || activeModelObj.reasoningLevels[0].id;
    }
  }
  const activeLevelObj = activeModelObj?.reasoningLevels?.find((lvl) => lvl.id === resolvedEffort) || null;
  const triggerLabel = activeProvider
    ? activeModelObj
      ? activeLevelObj
        ? `${activeModelObj.label} · ${activeLevelObj.label}`
        : activeModelObj.label
      : activeModelId || activeProvider.name
    : '';

  return {
    sessionFamily,
    legacyEnginesEnabled: false,
    externalDisabled: false,
    builtinDisabled: true,
    providers,
    favorites,
    builtinOptions: [],
    active: {
      kind: 'external_harness',
      harnessId: activeProvider?.id || '',
      harnessName: activeProvider?.name || '',
      modelId: activeModelObj?.id || activeModelId,
      modelLabel: activeModelObj?.label || activeModelId || activeProvider?.name || '',
      reasoningEffort: activeLevelObj?.id || resolvedEffort || '',
      reasoningLabel: activeLevelObj?.label || '',
      triggerLabel,
    },
  };
}

export function buildGroupedComposerModelOptions({ catalog = {}, state = {}, detail = null, page = 'fingpt' } = {}) {
  const activeRuntimeModel = safeText(catalog?.runtime?.model || state?.model || '');
  const provider = catalog?.runtime?.provider;
  const profiles = asArray(page === 'claw' ? [] : catalog?.modelProfiles).filter(
    (item) => item?.id && item.model && !item.archived,
  );
  const rawModelInput = asArray(catalog?.models).length ? asArray(catalog.models) : asArray(state?.models);
  const hasExternalHarnesses = page === 'fingpt' && harnessesAuthorized(catalog);
  const sessionFamily = resolveSessionFamily(detail);

  if (!hasExternalHarnesses) {
    if (page === 'fingpt') {
      return {
        model: 'default',
        modelOptions: [],
        sessionFamily,
        harnessesAllowed: false,
        legacyEnginesEnabled: false,
      };
    }
    const modelOptions = [];
    let matchedModelOption;
    for (const item of profiles) {
      const needsKey = item.credential_required !== false && item.credential_mode !== 'none';
      const reason = item.uncertain
        ? '提交结果未知'
        : !needsKey || item.credential_configured === true
          ? ''
          : item.credential_configured === false
            ? '未配置凭据'
            : '凭据状态未知';
      const group = asArray(catalog?.models).find((entry) => entry?.provider === item.provider);
      const display = asArray(group?.models).find((model) => model?.id === item.model)?.name || item.model;
      const duplicate = profiles.some((other) => other.id !== item.id && other.model === item.model);
      const name = duplicate ? `${display} · ${item.name || item.provider}` : display;
      const option = {
        value: JSON.stringify({ profileId: item.id }),
        group: item.name || item.provider,
        label: reason ? `${name}（${reason}）` : name,
        disabled: Boolean(reason),
        disabledReason: reason || undefined,
        family: 'builtin',
      };
      modelOptions.push(option);
      if (
        item.active &&
        (!provider || provider === item.provider) &&
        (!activeRuntimeModel || item.model === activeRuntimeModel)
      ) {
        matchedModelOption = option;
      }
    }
    const awaitingProfiles =
      page !== 'claw' && (catalog?.pending?.has?.('modelProfiles') || catalog?.errors?.modelProfiles);
    for (const entry of profiles.length || awaitingProfiles ? [] : rawModelInput) {
      const grouped = Array.isArray(entry?.models);
      for (const m of grouped ? entry.models : [entry]) {
        const modelId = safeText(typeof m === 'string' ? m : m?.id || m?.value || m?.name);
        if (!modelId) continue;
        const option = {
          value: grouped ? JSON.stringify({ provider: entry.provider || 'default', model: modelId }) : modelId,
          label: safeText(typeof m === 'string' ? m : m?.name || m?.label || modelId),
          disabled: Boolean(m?.disabled),
          family: 'builtin',
        };
        modelOptions.push(option);
        if (
          !matchedModelOption &&
          modelId === activeRuntimeModel &&
          (!provider || !grouped || provider === entry.provider)
        ) {
          matchedModelOption = option;
        }
      }
    }
    if (!matchedModelOption && (profiles.length || activeRuntimeModel || !modelOptions.length)) {
      const runtime = catalog?.runtime;
      const canRestore =
        page === 'fingpt' &&
        catalog?.errors?.modelProfiles &&
        runtime?.connected === true &&
        runtime.model &&
        provider &&
        runtime.credential_configured === true;
      matchedModelOption = {
        value: 'runtime-current',
        label: activeRuntimeModel || '默认模型',
        disabled: !canRestore,
        family: 'builtin',
      };
      modelOptions.unshift(matchedModelOption);
    }
    return {
      model: safeText(matchedModelOption?.value || modelOptions[0]?.value || 'default'),
      modelOptions,
      sessionFamily,
      harnessesAllowed: false,
    };
  }

  const modelOptions = [];

  const harnessItems = asArray(catalog.harnesses.items).filter(isHarnessAllowedForFinGPT);
  const pref = catalog.harnesses.preference || {};
  const desiredHarnessId =
    sessionFamily === 'external_harness'
      ? safeText(detail?.harness_id || state?.selectedHarnessId)
      : safeText(
          state?.selectedHarnessId !== undefined && state?.selectedHarnessId !== null
            ? state.selectedHarnessId
            : pref.effective_harness_id || pref.harness_id || '',
        );
  const desiredHarnessModel =
    sessionFamily === 'external_harness'
      ? safeText(detail?.model || state?.selectedHarnessModel)
      : safeText(
          state?.selectedHarnessModel !== undefined && state?.selectedHarnessModel !== null
            ? state.selectedHarnessModel
            : pref.effective_model || pref.model || '',
        );

  let matchedOption = null;

  // External Harnesses only (legacy built-in engines removed in V3-M1)
  for (const item of harnessItems) {
    const cleanName = cleanHarnessDisplayName(item.name) || item.id;
    const statusText = harnessStatusLabel(item);
    const isReady = Boolean(item.available) && safeText(item.status || 'ready').toLowerCase() === 'ready';
    const statusSuffix = isReady ? '' : `（${statusText}）`;
    const models = harnessModelsFor(item);
    const hasExplicitDefault = Boolean(safeText(item.default_model || item.model).trim());
    const entries = !models.length
      ? [{ id: '', label: '', isCliDefault: true }]
      : [
          ...(!hasExplicitDefault ? [{ id: '', label: '', isCliDefault: true }] : []),
          ...models.map((m) => ({ ...m, isCliDefault: false })),
        ];
    for (const modelEntry of entries) {
      const value = encodeExternalHarnessValue(item.id, modelEntry.id);
      const baseName = modelEntry.label
        ? `${cleanName} · ${modelEntry.label}`
        : modelEntry.isCliDefault && models.length > 0 && isReady
          ? `${cleanName}（默认）`
          : cleanName;
      const option = {
        value,
        group: EXTERNAL_HARNESS_GROUP_LABEL,
        label: `${baseName}${statusSuffix}`,
        disabled: false,
        disabledReason: undefined,
        family: 'external_harness',
        harnessId: item.id,
        statusLabel: statusText,
        meta: isReady ? 'ready' : safeText(item.status || 'not_installed'),
      };
      modelOptions.push(option);
      if (
        !matchedOption &&
        desiredHarnessId === item.id &&
        desiredHarnessModel === modelEntry.id
      ) {
        matchedOption = option;
      }
    }
  }
  if (!matchedOption && desiredHarnessId) {
    matchedOption =
      modelOptions.find((opt) => opt.family === 'external_harness' && opt.harnessId === desiredHarnessId) || null;
  }

  if (!matchedOption) {
    matchedOption =
      modelOptions.find((opt) => opt.family === 'external_harness' && opt.meta === 'ready') ||
      modelOptions.find((opt) => opt.family === 'external_harness') ||
      null;
  }

  return {
    model: safeText(matchedOption?.value || modelOptions[0]?.value || 'default'),
    modelOptions,
    sessionFamily,
    harnessesAllowed: true,
    legacyEnginesEnabled: false,
  };
}

/**
 * Millisecond optimistic model/harness switcher.
 * - Updates UI state synchronously (<1ms)
 * - NEVER sets state.busy
 * - NEVER runs blocking loadCatalog(['runtime', 'models', 'modelProfiles'])
 * - NEVER blocks when other sessions are running in background
 * - Persists asynchronously in background and rolls back with toast ONLY on error
 */
export function createOptimisticModelSwitcher({
  state,
  catalog,
  api,
  render = () => {},
  notify = () => {},
  safeLog = () => {},
}) {
  let switchSeq = 0;

  return async function switchModel(rawValue) {
    const selection = parseComposerModelSelection(rawValue);
    if (!selection || selection.kind !== 'external_harness') return false;

    const sessionFamily = resolveSessionFamily(state.detail);
    const seq = ++switchSeq;
    const previous = {
      selectedHarnessId: state.selectedHarnessId,
      selectedHarnessModel: state.selectedHarnessModel,
      selectedReasoningEffort: state.selectedReasoningEffort,
      terminalEngine: state.terminalEngine,
      detailHarnessId: state.detail?.harness_id,
      detailHarnessName: state.detail?.harness_name,
      detailModel: state.detail?.model,
      detailReasoningEffort: state.detail?.reasoning_effort,
      pref: catalog?.harnesses?.preference ? { ...catalog.harnesses.preference } : null,
    };

    const items = asArray(catalog?.harnesses?.items);
    const target = items.find((item) => item.id === selection.harnessId);
    const nextModel = selection.model || safeText(target?.default_model || target?.model || '');
    const nextEffort = safeText(selection.reasoningEffort || '');
    const nextName = cleanHarnessDisplayName(target?.name || selection.harnessId);

    // 1. Synchronous optimistic update (ZERO busy lock, instant UI feedback)
    state.selectedHarnessId = selection.harnessId;
    state.selectedHarnessModel = nextModel;
    state.selectedReasoningEffort = nextEffort;
    state.terminalEngine = 'external_harness';
    if (state.detail && sessionFamily === 'external_harness') {
      state.detail = {
        ...state.detail,
        harness_id: selection.harnessId,
        harness_name: nextName,
        model: nextModel,
        reasoning_effort: nextEffort,
      };
    }
    if (catalog?.harnesses) {
      catalog.harnesses.preference = {
        ...(catalog.harnesses.preference || {}),
        harness_id: selection.harnessId,
        model: nextModel,
        reasoning_effort: nextEffort,
        effective_harness_id: selection.harnessId,
        effective_model: nextModel,
      };
    }
    render();

    if (target && !target.available) {
      notify(`「${nextName}」当前${harnessStatusLabel(target)}，可在「设置 → 外部 Agent」检查配置。`, {
        tone: 'warning',
        dedupeKey: `harness-not-ready:${selection.harnessId}`,
      });
    }

    // 2. Background async persistence (never blocks UI or other sessions)
    try {
      const tasks = [];
      if (state.detail?.id && sessionFamily === 'external_harness' && api.switchFingptHarness) {
        tasks.push(
          api.switchFingptHarness(state.detail.id, {
            harness_id: selection.harnessId,
            model: nextModel || undefined,
            reasoning_effort: nextEffort || undefined,
            mode: state.researchMode || undefined,
          }),
        );
      }
      if (api.setHarnessPreference) {
        tasks.push(
          api.setHarnessPreference({
            harness_id: selection.harnessId,
            model: nextModel || undefined,
            reasoning_effort: nextEffort || undefined,
            mode: state.researchMode || undefined,
          }),
        );
      }
      const results = await Promise.all(tasks);
      if (seq !== switchSeq) return true;
      // Reconcile server snapshot if session switch returned updated detail
      if (state.detail?.id && sessionFamily === 'external_harness' && results[0]?.id === state.detail.id) {
        state.detail = { ...state.detail, ...results[0] };
      }
      const prefRes = results.at(-1);
      if (catalog?.harnesses && prefRes && (prefRes.harness_id || prefRes.effective_harness_id)) {
        catalog.harnesses.preference = { ...(catalog.harnesses.preference || {}), ...prefRes };
      }
      render();
      return true;
    } catch (err) {
      if (seq !== switchSeq) return false;
      // Rollback cleanly on error
      state.selectedHarnessId = previous.selectedHarnessId;
      state.selectedHarnessModel = previous.selectedHarnessModel;
      state.selectedReasoningEffort = previous.selectedReasoningEffort;
      state.terminalEngine = previous.terminalEngine;
      if (state.detail && sessionFamily === 'external_harness') {
        state.detail = {
          ...state.detail,
          harness_id: previous.detailHarnessId,
          harness_name: previous.detailHarnessName,
          model: previous.detailModel,
          reasoning_effort: previous.detailReasoningEffort,
        };
      }
      if (catalog?.harnesses) {
        catalog.harnesses.preference = previous.pref;
      }
      safeLog('composer_harness_switch_failed', { status: err?.status });
      notify(err?.message || '外置 Harness 切换失败，已恢复原选择。', {
        tone: 'error',
        dedupeKey: 'harness-switch-error',
      });
      render();
      return false;
    }
  };
}

/** Format duration_ms as e.g. '12.4s' (or '--' when missing). */
export function formatTurnDuration(durationMs) {
  if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs < 0) return '--';
  if (durationMs < 1000) return `${Math.round(durationMs)}ms`;
  return `${(durationMs / 1000).toFixed(1)}s`;
}

/**
 * Format token_usage strictly from real adapter integers.
 * Never fabricates estimates; renders '--' when absent.
 */
export function formatTurnTokens(tokenUsage) {
  if (!tokenUsage || typeof tokenUsage !== 'object') return '--';
  const input = typeof tokenUsage.input_tokens === 'number' && Number.isFinite(tokenUsage.input_tokens)
    ? tokenUsage.input_tokens
    : null;
  const output = typeof tokenUsage.output_tokens === 'number' && Number.isFinite(tokenUsage.output_tokens)
    ? tokenUsage.output_tokens
    : null;
  const total = typeof tokenUsage.total_tokens === 'number' && Number.isFinite(tokenUsage.total_tokens)
    ? tokenUsage.total_tokens
    : null;
  const cacheRead = typeof tokenUsage.cache_read_tokens === 'number' && Number.isFinite(tokenUsage.cache_read_tokens)
    ? tokenUsage.cache_read_tokens
    : null;

  const fmt = (n) => n.toLocaleString('en-US');
  if (input !== null || output !== null) {
    const base = `${input !== null ? fmt(input) : '--'} / ${output !== null ? fmt(output) : '--'}`;
    return cacheRead !== null && cacheRead > 0 ? `${base} · 缓存 ${fmt(cacheRead)}` : base;
  }
  if (total !== null) return fmt(total);
  return '--';
}

export function normalizeSourceKind(rawSource) {
  const kind = safeText(rawSource?.source_kind || rawSource?.sourceKind).toLowerCase();
  if (kind === 'datahub' || kind === 'web' || kind === 'document') return kind;
  if (rawSource?.dataset_id || rawSource?.datasetId) return 'datahub';
  if (rawSource?.channel === 'DataHub' || rawSource?.channel === 'AlphaDesk 补充') return 'datahub';
  if (rawSource?.url && /^https?:\/\//i.test(rawSource.url)) return 'web';
  return 'document';
}

export function sourceKindLabel(kind) {
  if (kind === 'datahub') return 'DataHub';
  if (kind === 'web') return '外部网页';
  return '文档';
}

/**
 * Pure reducer applying granular SSE events from /api/research/fingpt-harness/sessions/{sid}/events
 * onto the current SessionDetail snapshot.
 */
export function applyHarnessEvent(detail, eventType, payload) {
  if (!payload || typeof payload !== 'object') return detail;
  if (eventType === 'snapshot') return payload;
  if (!detail) return detail;

  const incomingSeq =
    typeof payload.seq === 'number' && Number.isFinite(payload.seq) && payload.seq > 0
      ? Math.trunc(payload.seq)
      : 0;
  const currentSeq = Number(detail.last_event_seq) || 0;
  if (incomingSeq > 0 && incomingSeq <= currentSeq) {
    return detail;
  }

  const next = {
    ...detail,
    ...(incomingSeq > 0 ? { last_event_seq: incomingSeq } : {}),
    messages: [...asArray(detail.messages)],
    plan: [...asArray(detail.plan)],
    sources: [...asArray(detail.sources)],
    steps: [...asArray(detail.steps)],
    timeline: [...asArray(detail.timeline)],
    workspace_files: [...asArray(detail.workspace_files)],
    turns: [...asArray(detail.turns)],
  };

  const upsertTimelineItem = (rawItem) => {
    if (!rawItem || typeof rawItem !== 'object') return;
    const turnId = safeText(rawItem.turn_id || next.active_turn_id);
    const seqNum = Number(rawItem.seq || incomingSeq || next.timeline.length + 1) || next.timeline.length + 1;
    const item = {
      ...rawItem,
      id: safeText(rawItem.id || `tl-${turnId || 't'}-${seqNum}`),
      seq: seqNum,
      turn_id: turnId,
    };
    const idx = next.timeline.findIndex((entry) => entry.id === item.id);
    if (idx >= 0) next.timeline[idx] = { ...next.timeline[idx], ...item };
    else next.timeline.push(item);

    if (turnId) {
      const tIdx = next.turns.findIndex((t) => (t.turn_id || t.id) === turnId);
      if (tIdx >= 0) {
        const prevTl = [...asArray(next.turns[tIdx].timeline)];
        const ti = prevTl.findIndex((entry) => entry.id === item.id);
        if (ti >= 0) prevTl[ti] = { ...prevTl[ti], ...item };
        else prevTl.push(item);
        next.turns[tIdx] = { ...next.turns[tIdx], timeline: prevTl };
      }
    }
  };

  if (eventType === 'timeline' || eventType === 'narration') {
    const items = Array.isArray(payload.items) ? payload.items : [payload];
    for (const raw of items) {
      if (!raw || typeof raw !== 'object') continue;
      if (eventType === 'narration') {
        const text = safeText(raw.summary ?? raw.text ?? raw.content).trim();
        if (!text) continue;
        upsertTimelineItem({
          ...raw,
          type: 'narration',
          kind: 'narration',
          status: raw.status || 'info',
          summary: text,
        });
      } else {
        upsertTimelineItem(raw);
      }
    }
    return next;
  }

  if (eventType === 'delta') {
    if (payload.kind === 'narration' || payload.type === 'narration') {
      const text = safeText(payload.delta ?? payload.text ?? payload.content).trim();
      if (text) {
        upsertTimelineItem({
          ...payload,
          type: 'narration',
          kind: 'narration',
          status: 'info',
          summary: text,
        });
      }
      return next;
    }
    const turnId = safeText(payload.turn_id || next.active_turn_id);
    const chunk = safeText(payload.delta ?? payload.text ?? payload.content);
    if (!chunk) return next;
    const idx = next.messages.findIndex(
      (m) => m.role === 'assistant' && ((turnId && m.turn_id === turnId) || m.streaming),
    );
    if (idx >= 0) {
      const cur = next.messages[idx];
      next.messages[idx] = { ...cur, text: safeText(cur.text || cur.content) + chunk, streaming: true };
    } else {
      const turnRecord = turnId ? next.turns.find((t) => (t.turn_id || t.id) === turnId) : null;
      next.messages.push({
        id: `assistant-${turnId || next.messages.length + 1}`,
        turn_id: turnId,
        role: 'assistant',
        text: chunk,
        streaming: true,
        ...(turnRecord?.turn_kind ? { turn_kind: turnRecord.turn_kind } : {}),
        ...(turnRecord?.cross_review_meta ? { cross_review_meta: turnRecord.cross_review_meta } : {}),
        ...(turnRecord?.collaboration_meta ? { collaboration_meta: turnRecord.collaboration_meta } : {}),
      });
    }
    return next;
  }

  const isCollabBranchEvent =
    eventType === 'collab_branch_status' ||
    eventType === 'collab_branch_started' ||
    eventType === 'collab_branch_progress' ||
    eventType === 'collab_branch_completed' ||
    eventType === 'collab_branch_failed';

  if (eventType === 'collab_plan' || isCollabBranchEvent || eventType === 'collab_synthesis') {
    const turnId = safeText(payload.turn_id || next.active_turn_id);
    const ensureCollabTurn = () => {
      if (!turnId) return -1;
      const existingIdx = next.turns.findIndex((t) => (t.turn_id || t.id) === turnId);
      if (existingIdx >= 0) return existingIdx;
      next.turns.push({
        turn_id: turnId,
        turn_kind: 'collaboration',
        status: 'running',
        collaboration_meta: { enabled: true, stage: 'plan', branches: [] },
      });
      return next.turns.length - 1;
    };
    const tIdx = ensureCollabTurn();
    if (tIdx >= 0) {
      const curTurn = next.turns[tIdx];
      const prevCollab =
        curTurn.collaboration_meta && typeof curTurn.collaboration_meta === 'object'
          ? { ...curTurn.collaboration_meta, branches: [...asArray(curTurn.collaboration_meta.branches)] }
          : { enabled: true, stage: 'plan', branches: [] };
      if (eventType === 'collab_plan') {
        prevCollab.enabled = true;
        prevCollab.stage = safeText(payload.stage || 'plan');
        if (payload.lead && typeof payload.lead === 'object') prevCollab.lead = { ...(prevCollab.lead || {}), ...payload.lead };
        if (Array.isArray(payload.branches)) prevCollab.branches = [...payload.branches];
      } else if (isCollabBranchEvent) {
        prevCollab.enabled = true;
        prevCollab.stage = safeText(payload.stage || prevCollab.stage || 'workers');
        const rawBranch = payload.branch && typeof payload.branch === 'object' ? payload.branch : payload;
        const bId = safeText(
          rawBranch.collab_branch_id ||
            rawBranch.collabBranchId ||
            payload.collab_branch_id ||
            payload.branch_id,
        );
        const inferredStatus =
          eventType === 'collab_branch_started' || eventType === 'collab_branch_progress'
            ? 'running'
            : eventType === 'collab_branch_completed'
              ? 'completed'
              : eventType === 'collab_branch_failed'
                ? 'failed'
                : undefined;
        const branchPatch = {
          ...rawBranch,
          ...(bId ? { collab_branch_id: bId } : {}),
          ...(inferredStatus && !rawBranch.status ? { status: inferredStatus } : {}),
          ...(payload.current_action !== undefined && rawBranch.current_action === undefined
            ? { current_action: payload.current_action }
            : {}),
          ...(payload.step_count !== undefined && rawBranch.step_count === undefined
            ? { step_count: payload.step_count }
            : {}),
          ...(payload.error !== undefined && rawBranch.error === undefined ? { error: payload.error } : {}),
        };
        if (bId) {
          const bIdx = prevCollab.branches.findIndex(
            (b) => safeText(b?.collab_branch_id || b?.collabBranchId) === bId,
          );
          if (bIdx >= 0) prevCollab.branches[bIdx] = { ...prevCollab.branches[bIdx], ...branchPatch };
          else prevCollab.branches.push(branchPatch);
        }
      } else if (eventType === 'collab_synthesis') {
        prevCollab.enabled = true;
        prevCollab.stage = safeText(payload.stage || 'synthesis');
        prevCollab.synthesis_status = safeText(payload.status || 'running');
        if (Array.isArray(payload.failed_branches)) prevCollab.failed_branches = [...payload.failed_branches];
        if (payload.lead_elapsed_ms !== undefined || payload.lead_usage !== undefined || payload.status) {
          prevCollab.lead = {
            ...(prevCollab.lead || {}),
            ...(payload.status ? { status: payload.status } : {}),
            ...(payload.lead_elapsed_ms !== undefined ? { elapsed_ms: payload.lead_elapsed_ms } : {}),
            ...(payload.lead_usage !== undefined ? { usage: payload.lead_usage } : {}),
          };
        }
      }
      next.turns[tIdx] = {
        ...curTurn,
        turn_kind: 'collaboration',
        collaboration_meta: prevCollab,
      };
      const mIdx = next.messages.findIndex((m) => m.role === 'assistant' && m.turn_id === turnId);
      if (mIdx >= 0) {
        next.messages[mIdx] = {
          ...next.messages[mIdx],
          turn_kind: 'collaboration',
          collaboration_meta: prevCollab,
          ...(eventType === 'collab_synthesis' && payload.reset_answer === true
            ? { text: '', streaming: true }
            : {}),
          turn_meta: {
            ...(next.messages[mIdx].turn_meta || {}),
            turn_kind: 'collaboration',
            collaboration_meta: prevCollab,
          },
        };
      }
    }
    return next;
  }

  if (eventType === 'todo' || eventType === 'todo_tree' || eventType === 'notes') {
    if (Array.isArray(payload.todo_tree)) next.todo_tree = payload.todo_tree;
    if (payload.todo_progress && typeof payload.todo_progress === 'object') next.todo_progress = payload.todo_progress;
    if (Array.isArray(payload.ai_note_groups)) next.ai_note_groups = payload.ai_note_groups;
    return next;
  }

  if (eventType === 'plan') {
    const items = Array.isArray(payload.items) ? payload.items : Array.isArray(payload) ? payload : [payload];
    const turnId = safeText(payload.turn_id || items[0]?.turn_id || next.active_turn_id);
    const others = turnId ? next.plan.filter((item) => item.turn_id !== turnId) : [];
    next.plan = [...others, ...items.map((item) => ({ ...item, turn_id: item.turn_id || turnId }))];
    return next;
  }

  if (eventType === 'tool_call' || eventType === 'thinking' || eventType === 'step' || eventType === 'steered') {
    const step = {
      ...payload,
      kind:
        payload.kind ||
        (eventType === 'thinking'
          ? 'thinking'
          : eventType === 'tool_call'
            ? 'tool_call'
            : 'step'),
      title:
        payload.title ||
        (eventType === 'steered' ? '研究方向已纠偏' : payload.tool_name || '执行步骤'),
      summary: payload.summary || (eventType === 'steered' ? safeText(payload.instruction) : undefined),
      status: payload.status || 'completed',
      turn_id: payload.turn_id || next.active_turn_id,
    };
    const idx = step.id ? next.steps.findIndex((s) => s.id === step.id) : -1;
    if (idx >= 0) next.steps[idx] = { ...next.steps[idx], ...step };
    else next.steps.push(step);
    return next;
  }

  if (eventType === 'source') {
    const items = Array.isArray(payload.items) ? payload.items : [payload];
    for (const src of items) {
      if (!src?.id) continue;
      const idx = next.sources.findIndex((s) => s.id === src.id && s.turn_id === src.turn_id);
      if (idx >= 0) next.sources[idx] = { ...next.sources[idx], ...src };
      else next.sources.push({ ...src, turn_id: src.turn_id || next.active_turn_id });
    }
    return next;
  }

  if (eventType === 'workspace_file') {
    const items = Array.isArray(payload.items) ? payload.items : [payload];
    for (const file of items) {
      if (!file?.path && !file?.name) continue;
      const key = file.path || file.name;
      const idx = next.workspace_files.findIndex((f) => (f.path || f.name) === key);
      if (idx >= 0) next.workspace_files[idx] = { ...next.workspace_files[idx], ...file };
      else next.workspace_files.push(file);
    }
    return next;
  }

  if (eventType === 'turn_meta' || eventType === 'turn_end' || eventType === 'done' || eventType === 'cancelled') {
    const meta = payload.turn_meta || payload;
    const turnId = safeText(meta.turn_id || payload.turn_id || next.active_turn_id);
    const isTerminal = eventType === 'turn_end' || eventType === 'done' || eventType === 'cancelled';
    if (turnId) {
      const tIdx = next.turns.findIndex((t) => (t.turn_id || t.id) === turnId);
      const mergedTurnMeta = {
        ...meta,
        ...(payload.turn_kind ? { turn_kind: payload.turn_kind } : {}),
        ...(payload.cross_review_meta ? { cross_review_meta: payload.cross_review_meta } : {}),
        ...(payload.collaboration_meta ? { collaboration_meta: payload.collaboration_meta } : {}),
      };
      if (tIdx >= 0) next.turns[tIdx] = { ...next.turns[tIdx], ...mergedTurnMeta };
      else next.turns.push({ ...mergedTurnMeta, turn_id: turnId });

      const mIdx = next.messages.findIndex((m) => m.role === 'assistant' && m.turn_id === turnId);
      if (mIdx >= 0) {
        next.messages[mIdx] = {
          ...next.messages[mIdx],
          ...(isTerminal && typeof payload.text === 'string' && payload.text.length > 0
            ? { text: payload.text }
            : {}),
          ...(mergedTurnMeta.turn_kind ? { turn_kind: mergedTurnMeta.turn_kind } : {}),
          ...(mergedTurnMeta.cross_review_meta ? { cross_review_meta: mergedTurnMeta.cross_review_meta } : {}),
          ...(mergedTurnMeta.collaboration_meta ? { collaboration_meta: mergedTurnMeta.collaboration_meta } : {}),
          turn_meta: { ...(next.messages[mIdx].turn_meta || {}), ...mergedTurnMeta },
          streaming: isTerminal ? false : next.messages[mIdx].streaming,
        };
      } else if (!isTerminal) {
        next.messages.push({
          id: `assistant-${turnId}`,
          turn_id: turnId,
          role: 'assistant',
          text: '',
          streaming: true,
          ...(mergedTurnMeta.turn_kind ? { turn_kind: mergedTurnMeta.turn_kind } : {}),
          ...(mergedTurnMeta.cross_review_meta ? { cross_review_meta: mergedTurnMeta.cross_review_meta } : {}),
          ...(mergedTurnMeta.collaboration_meta ? { collaboration_meta: mergedTurnMeta.collaboration_meta } : {}),
          turn_meta: mergedTurnMeta,
        });
      }
    }
    if (isTerminal) {
      next.status = safeText(payload.status || meta.status || (eventType === 'cancelled' ? 'cancelled' : 'completed'));
      next.active_turn_id = null;
      next.can_cancel = false;
      const terminalError = safeText(payload.error || meta.error || '');
      if (next.status === 'failed' && terminalError) {
        next.error = terminalError;
      } else if (next.status === 'completed' || next.status === 'cancelled') {
        next.error = '';
      }
    }
    return next;
  }

  if (eventType === 'error') {
    next.error = safeText(payload.message || payload.error || '外置 Harness 执行异常');
    next.status = safeText(payload.status || 'failed');
    next.can_cancel = false;
    return next;
  }

  return next;
}

function projectSingleSource(raw, index) {
  const sourceKind = normalizeSourceKind(raw);
  const id = safeText(raw.id || `S${index + 1}`);
  const rawVisits = Number(raw.visit_count ?? raw.visitCount ?? 1);
  const visitCount = Number.isFinite(rawVisits) && rawVisits >= 1 ? Math.round(rawVisits) : 1;
  return {
    id,
    datasetId: raw.dataset_id || raw.datasetId || undefined,
    title: safeText(raw.title || raw.name || id),
    url: safeText(raw.url || raw.href) || undefined,
    provider: safeText(raw.provider || raw.source) || undefined,
    institution: safeText(raw.institution) || undefined,
    sourceDate: safeText(raw.source_date || raw.sourceDate) || undefined,
    queryGroup: safeText(raw.query_group || raw.queryGroup) || undefined,
    asof: safeText(raw.as_of || raw.asof) || undefined,
    accessedAt: safeText(raw.accessed_at || raw.accessedAt) || undefined,
    excerpt: safeText(raw.excerpt || raw.snippet) || undefined,
    sourceKind,
    channel: sourceKindLabel(sourceKind),
    turnId: raw.turn_id || undefined,
    visitCount,
    ...(raw.local_lake_hit || raw.localLakeHit ? { localLakeHit: true } : {}),
    ...(raw.collab_branch_id || raw.collabBranchId ? { collabBranchId: safeText(raw.collab_branch_id || raw.collabBranchId) } : {}),
    ...(raw.agent_label || raw.agentLabel ? { agentLabel: cleanHarnessDisplayName(raw.agent_label || raw.agentLabel) } : {}),
    ...(raw.harness_id || raw.harnessId ? { harnessId: safeText(raw.harness_id || raw.harnessId) } : {}),
    ...(raw.model_id || raw.modelId ? { modelId: safeText(raw.model_id || raw.modelId) } : {}),
  };
}

const TRACKING_QUERY_PARAMS = new Set([
  'spm', 'from', 'ref', 'ref_src', 'fbclid', 'gclid', 'msclkid', 'yclid', 'mc_cid', 'mc_eid',
  '_hsenc', '_hsmi', 'igshid', 'share_source', 'vd_source',
]);

function normalizeWebSourceUrl(rawUrl) {
  const text = safeText(rawUrl).trim();
  if (!text) return '';
  try {
    const parsed = new URL(text);
    const scheme = parsed.protocol.toLowerCase();
    if (scheme !== 'http:' && scheme !== 'https:') return text.toLowerCase();
    const host = parsed.hostname.toLowerCase();
    const port =
      (scheme === 'http:' && parsed.port === '80') || (scheme === 'https:' && parsed.port === '443')
        ? ''
        : parsed.port
          ? `:${parsed.port}`
          : '';
    const keptParams = [];
    for (const [k, v] of parsed.searchParams.entries()) {
      const lower = k.toLowerCase();
      if (lower.startsWith('utm_') || TRACKING_QUERY_PARAMS.has(lower)) continue;
      keptParams.push([k, v]);
    }
    keptParams.sort((a, b) => a[0].localeCompare(b[0]) || a[1].localeCompare(b[1]));
    const qs = keptParams.length ? `?${new URLSearchParams(keptParams).toString()}` : '';
    const pathname = parsed.pathname.replace(/\/+$/, '') || '';
    return `${scheme}//${host}${port}${pathname}${qs}`;
  } catch {
    return text.replace(/#.*$/, '').replace(/\/+$/, '').toLowerCase();
  }
}

function registrableDomain(rawHostOrUrl) {
  const text = safeText(rawHostOrUrl).trim().toLowerCase();
  if (!text) return '';
  let host = text;
  if (host.includes('://')) {
    try {
      host = new URL(host).hostname.toLowerCase();
    } catch {
      host = host.replace(/^https?:\/\//, '').split('/')[0];
    }
  } else {
    host = host.split('/')[0];
  }
  const parts = host.split('.').filter(Boolean);
  if (parts.length <= 2) return parts.join('.');
  const lastTwo = parts.slice(-2).join('.');
  if (['com.cn', 'net.cn', 'org.cn', 'gov.cn', 'co.uk', 'co.jp', 'com.hk'].includes(lastTwo) && parts.length >= 3) {
    return parts.slice(-3).join('.');
  }
  return lastTwo;
}

/**
 * Defensive frontend deduplication for web sources:
 * - Never collapses `datahub` snapshots or `document` references.
 * - Deduplicates `web` sources by canonical URL or identical `(normalized_title, registrable_domain)`.
 * - Preserves order of first appearance, keeps richest snippet & latest accessedAt, sums visitCount.
 */
export function deduplicateWebSources(sources) {
  const out = [];
  const byUrl = new Map();
  const byTitleDomain = new Map();

  for (const item of asArray(sources)) {
    if (!item || typeof item !== 'object') continue;
    const count = Math.max(1, Number(item.visitCount ?? item.visit_count ?? 1) || 1);
    if (item.sourceKind !== 'web') {
      out.push({ ...item, visitCount: count });
      continue;
    }
    const normUrl = normalizeWebSourceUrl(item.url);
    const normTitle = safeText(item.title).trim().replace(/\s+/g, ' ').toLowerCase();
    const domain = registrableDomain(item.url || item.provider);
    const titleDomainKey = normTitle && domain ? `${normTitle}||${domain}` : '';

    const existing =
      (normUrl && byUrl.get(normUrl)) ||
      (titleDomainKey && byTitleDomain.get(titleDomainKey)) ||
      null;

    if (!existing) {
      const copy = { ...item, visitCount: count };
      out.push(copy);
      if (normUrl) byUrl.set(normUrl, copy);
      if (titleDomainKey) byTitleDomain.set(titleDomainKey, copy);
      continue;
    }

    existing.visitCount = (existing.visitCount || 1) + count;
    const curExcerpt = safeText(existing.excerpt).trim();
    const nextExcerpt = safeText(item.excerpt).trim();
    if (nextExcerpt.length > curExcerpt.length) {
      existing.excerpt = item.excerpt;
    }
    const curAt = safeText(existing.accessedAt).trim();
    const nextAt = safeText(item.accessedAt).trim();
    if (nextAt && (!curAt || nextAt > curAt)) {
      existing.accessedAt = item.accessedAt;
    }
    if (!existing.url && item.url) existing.url = item.url;
    if (normUrl && !byUrl.has(normUrl)) byUrl.set(normUrl, existing);
    if (titleDomainKey && !byTitleDomain.has(titleDomainKey)) byTitleDomain.set(titleDomainKey, existing);
  }
  return out;
}

function projectSingleStep(raw, index) {
  const rawKind = safeText(raw.kind || 'step').toLowerCase();
  const unwrapped = unwrapToolCallMeta(raw);
  const kind =
    rawKind === 'thinking'
      ? 'thinking'
      : rawKind === 'skill' || unwrapped.skillId || unwrapped.skillName
        ? 'skill'
        : rawKind === 'tool_call' || rawKind === 'tool'
          ? 'tool'
          : 'step';
  const argsText =
    typeof raw.arguments === 'string'
      ? raw.arguments
      : raw.arguments && typeof raw.arguments === 'object'
        ? JSON.stringify(raw.arguments, null, 2)
        : undefined;
  return {
    seq: index + 1,
    callId: safeText(raw.id || `step-${index + 1}`),
    kind,
    name: unwrapped.toolName || safeText(raw.tool_name || raw.name || ''),
    ...(unwrapped.innerToolName ? { innerToolName: unwrapped.innerToolName } : {}),
    ...(unwrapped.skillId ? { skillId: unwrapped.skillId } : {}),
    ...(unwrapped.skillName ? { skillName: unwrapped.skillName } : {}),
    title:
      unwrapped.displaySummary ||
      safeText(raw.title || raw.tool_name || (kind === 'thinking' ? '思考过程' : '执行步骤')),
    status: safeText(raw.status || 'completed'),
    args: argsText,
    detail: safeText(raw.result_summary || raw.summary || raw.detail || ''),
    hint: unwrapped.paramHint || safeText(raw.summary || ''),
    sourceIds: asArray(raw.source_ids).map(String),
    ms: typeof raw.duration_ms === 'number' ? raw.duration_ms : undefined,
    turnId: raw.turn_id || undefined,
    ...(raw.collab_branch_id || raw.collabBranchId ? { collabBranchId: safeText(raw.collab_branch_id || raw.collabBranchId) } : {}),
    ...(raw.agent_label || raw.agentLabel ? { agentLabel: cleanHarnessDisplayName(raw.agent_label || raw.agentLabel) } : {}),
    ...(raw.harness_id || raw.harnessId ? { harnessId: safeText(raw.harness_id || raw.harnessId) } : {}),
    ...(raw.model_id || raw.modelId ? { modelId: safeText(raw.model_id || raw.modelId) } : {}),
  };
}

function projectTimelineItem(raw, index, fallbackTurnId = '') {
  const unwrapped = unwrapToolCallMeta(raw);
  const rawType = safeText(raw.type || '').toLowerCase();
  const rawKind = safeText(raw.kind || '').toLowerCase();
  const kind =
    rawKind ||
    (rawType === 'narration'
      ? 'narration'
      : unwrapped.skillId || unwrapped.skillName
        ? 'skill'
        : 'tool_call');
  const type =
    rawType ||
    (kind === 'narration'
      ? 'narration'
      : kind === 'compaction' || kind === 'handoff' || kind === 'steer' || kind === 'collab_plan' || kind === 'collab_synthesis'
        ? 'system_milestone'
        : kind === 'final_answer'
          ? 'final_answer'
          : 'action');
  const argsText =
    typeof raw.arguments === 'string'
      ? raw.arguments
      : raw.arguments && typeof raw.arguments === 'object'
        ? JSON.stringify(raw.arguments, null, 2)
        : typeof raw.args === 'string'
          ? raw.args
          : undefined;
  const seqNum = Number(raw.seq);
  return {
    id: safeText(raw.id || `tl-${fallbackTurnId || 't'}-${index + 1}`),
    seq: Number.isFinite(seqNum) && seqNum > 0 ? Math.trunc(seqNum) : index + 1,
    turnId: safeText(raw.turn_id || raw.turnId || fallbackTurnId) || undefined,
    type,
    kind,
    ...(unwrapped.toolName ? { toolName: unwrapped.toolName } : {}),
    ...(unwrapped.innerToolName ? { innerToolName: unwrapped.innerToolName } : {}),
    ...(unwrapped.skillId ? { skillId: unwrapped.skillId } : {}),
    ...(unwrapped.skillName ? { skillName: unwrapped.skillName } : {}),
    status: safeText(raw.status || (type === 'narration' || type === 'system_milestone' ? 'info' : 'completed')),
    summary:
      type === 'narration'
        ? safeText(raw.summary ?? raw.text ?? raw.content).trim()
        : unwrapped.displaySummary || safeText(raw.summary || raw.title || unwrapped.toolName || '执行步骤'),
    detail: safeText(raw.detail || raw.result_summary || '') || undefined,
    args: argsText,
    durationMs: typeof raw.duration_ms === 'number' && Number.isFinite(raw.duration_ms)
      ? raw.duration_ms
      : typeof raw.durationMs === 'number' && Number.isFinite(raw.durationMs)
        ? raw.durationMs
        : undefined,
    createdAt: safeText(raw.created_at || raw.createdAt || '') || undefined,
    ...(raw.collab_branch_id || raw.collabBranchId ? { collabBranchId: safeText(raw.collab_branch_id || raw.collabBranchId) } : {}),
    ...(raw.agent_label || raw.agentLabel ? { agentLabel: cleanHarnessDisplayName(raw.agent_label || raw.agentLabel) } : {}),
    ...(raw.harness_id || raw.harnessId ? { harnessId: safeText(raw.harness_id || raw.harnessId) } : {}),
    ...(raw.model_id || raw.modelId ? { modelId: safeText(raw.model_id || raw.modelId) } : {}),
  };
}

function projectMountedCapabilities(raw, detail) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const mcpModules = asArray(src.mcp_modules || src.mcpModules)
    .map((m) =>
      m && typeof m === 'object'
        ? {
            id: safeText(m.id),
            label: safeText(m.label || m.name || m.id),
            enabled: m.enabled !== false,
          }
        : null,
    )
    .filter((m) => m && m.id);
  const activeSkills = asArray(src.active_skills || src.activeSkills)
    .map((s) =>
      typeof s === 'string'
        ? { id: s, name: s, pinned: false, source: 'explicit' }
        : s && typeof s === 'object'
          ? {
              id: safeText(s.id),
              name: safeText(s.name || s.id),
              pinned: Boolean(s.pinned),
              source: safeText(s.source || 'explicit'),
            }
          : null,
    )
    .filter((s) => s && s.id);
  const pinnedSkills = asArray(src.pinned_skills || src.pinnedSkills)
    .map((s) =>
      typeof s === 'string'
        ? { id: s, name: s, pinned: true }
        : s && typeof s === 'object'
          ? {
              id: safeText(s.id),
              name: safeText(s.name || s.id),
              pinned: true,
            }
          : null,
    )
    .filter((s) => s && s.id);
  const asOf = safeText(src.as_of || src.asOf || detail?.as_of || '').trim();
  return {
    mcpModules,
    activeSkills,
    pinnedSkills,
    ...(asOf ? { asOf } : {}),
  };
}

function projectTokenUsage(rawUsage) {
  if (!rawUsage || typeof rawUsage !== 'object') return null;
  return {
    inputTokens: typeof rawUsage.input_tokens === 'number' ? rawUsage.input_tokens : typeof rawUsage.inputTokens === 'number' ? rawUsage.inputTokens : null,
    outputTokens: typeof rawUsage.output_tokens === 'number' ? rawUsage.output_tokens : typeof rawUsage.outputTokens === 'number' ? rawUsage.outputTokens : null,
    cacheReadTokens: typeof rawUsage.cache_read_tokens === 'number' ? rawUsage.cache_read_tokens : typeof rawUsage.cacheReadTokens === 'number' ? rawUsage.cacheReadTokens : null,
    totalTokens: typeof rawUsage.total_tokens === 'number' ? rawUsage.total_tokens : typeof rawUsage.totalTokens === 'number' ? rawUsage.totalTokens : null,
  };
}

function projectCrossReviewMeta(raw) {
  if (!raw || typeof raw !== 'object') return undefined;
  const reviewerHarnessId = safeText(raw.reviewer_harness_id ?? raw.reviewerHarnessId).trim();
  const perspective = safeText(raw.perspective || 'comprehensive').trim() || 'comprehensive';
  const rawTargetName = safeText(raw.target_harness_name ?? raw.targetHarnessName ?? raw.target_harness_id ?? raw.targetHarnessId);
  const rawReviewerName = safeText(raw.reviewer_harness_name ?? raw.reviewerHarnessName ?? reviewerHarnessId);
  return {
    targetTurnId: safeText(raw.target_turn_id ?? raw.targetTurnId) || undefined,
    targetHarnessId: safeText(raw.target_harness_id ?? raw.targetHarnessId) || undefined,
    targetHarnessName: cleanHarnessDisplayName(rawTargetName) || rawTargetName || undefined,
    targetModel: safeText(raw.target_model ?? raw.targetModel) || undefined,
    reviewerHarnessId,
    reviewerHarnessName: cleanHarnessDisplayName(rawReviewerName) || rawReviewerName || undefined,
    reviewerModel: safeText(raw.reviewer_model ?? raw.reviewerModel) || undefined,
    perspective,
    perspectiveLabel: safeText(raw.perspective_label ?? raw.perspectiveLabel) || crossReviewPerspectiveLabel(perspective),
    instructions: safeText(raw.instructions) || undefined,
  };
}

function projectCollabBranch(raw, index = 0) {
  if (!raw || typeof raw !== 'object') return null;
  const harnessId = safeText(raw.harness_id ?? raw.harnessId).trim();
  const rawHarnessName = safeText(raw.harness_name ?? raw.harnessName ?? harnessId);
  const cleanName = cleanHarnessDisplayName(rawHarnessName) || rawHarnessName;
  const elapsedRaw = raw.elapsed_ms ?? raw.elapsedMs ?? raw.duration_ms ?? raw.durationMs;
  return {
    collabBranchId: safeText(raw.collab_branch_id ?? raw.collabBranchId ?? `branch-${index + 1}`),
    agentLabel: cleanHarnessDisplayName(raw.agent_label ?? raw.agentLabel) || cleanName || undefined,
    subagentId: safeText(raw.subagent_id ?? raw.subagentId) || undefined,
    role: safeText(raw.role) || undefined,
    taskTitle: safeText(raw.task_title ?? raw.taskTitle) || undefined,
    taskPrompt: safeText(raw.task_prompt ?? raw.taskPrompt) || undefined,
    readOnly: Boolean(raw.read_only ?? raw.readOnly) || undefined,
    stepCount: typeof (raw.step_count ?? raw.stepCount) === 'number' ? Number(raw.step_count ?? raw.stepCount) : undefined,
    harnessId,
    harnessName: cleanName || undefined,
    modelId: safeText(raw.model_id ?? raw.modelId ?? raw.model) || undefined,
    status: safeText(raw.status || 'pending').toLowerCase(),
    currentAction: safeText(raw.current_action ?? raw.currentAction) || undefined,
    elapsedMs: typeof elapsedRaw === 'number' && Number.isFinite(elapsedRaw) ? elapsedRaw : null,
    usage: projectTokenUsage(raw.usage ?? raw.token_usage ?? raw.tokenUsage),
    error: safeText(raw.error) || undefined,
    artifactDir: safeText(raw.artifact_dir ?? raw.artifactDir) || undefined,
    summaryFile: safeText(raw.summary_file ?? raw.summaryFile) || undefined,
    artifactPaths: asArray(raw.artifact_paths ?? raw.artifactPaths).map((p) => safeText(p)).filter(Boolean),
    summaryExcerpt: safeText(raw.summary_excerpt ?? raw.summaryExcerpt) || undefined,
    summaryTruncated: Boolean(raw.summary_truncated ?? raw.summaryTruncated) || undefined,
    rerunCount: typeof (raw.rerun_count ?? raw.rerunCount) === 'number' ? Number(raw.rerun_count ?? raw.rerunCount) : undefined,
  };
}

function projectCollaborationMeta(raw) {
  if (!raw || typeof raw !== 'object') return undefined;
  const rawLead = raw.lead && typeof raw.lead === 'object' ? raw.lead : null;
  const leadElapsed = rawLead ? (rawLead.elapsed_ms ?? rawLead.elapsedMs ?? rawLead.duration_ms) : undefined;
  const rawLeadName = rawLead ? safeText(rawLead.harness_name ?? rawLead.harnessName ?? rawLead.harness_id ?? rawLead.harnessId) : '';
  const branches = asArray(raw.branches).map(projectCollabBranch).filter(Boolean);
  const maxConcRaw = raw.max_concurrency ?? raw.maxConcurrency;
  return {
    enabled: raw.enabled !== false,
    dispatchMode: safeText(raw.dispatch_mode ?? raw.dispatchMode) || undefined,
    maxConcurrency: typeof maxConcRaw === 'number' && Number.isFinite(maxConcRaw) ? maxConcRaw : undefined,
    outlineChapters: asArray(raw.outline_chapters ?? raw.outlineChapters).map((c) => safeText(c)).filter(Boolean),
    synthesisChapters: asArray(raw.synthesis_chapters ?? raw.synthesisChapters).map((c) => safeText(c)).filter(Boolean),
    stage: safeText(raw.stage || 'plan') || undefined,
    ...(rawLead
      ? {
          lead: {
            harnessId: safeText(rawLead.harness_id ?? rawLead.harnessId) || undefined,
            harnessName: cleanHarnessDisplayName(rawLeadName) || rawLeadName || undefined,
            modelId: safeText(rawLead.model_id ?? rawLead.modelId ?? rawLead.model) || undefined,
            status: safeText(rawLead.status) || undefined,
            elapsedMs: typeof leadElapsed === 'number' && Number.isFinite(leadElapsed) ? leadElapsed : null,
            usage: projectTokenUsage(rawLead.usage ?? rawLead.token_usage ?? rawLead.tokenUsage),
          },
        }
      : {}),
    branches,
    synthesisStatus: safeText(raw.synthesis_status ?? raw.synthesisStatus) || undefined,
    failedBranches: asArray(raw.failed_branches ?? raw.failedBranches).map((id) => safeText(id)).filter(Boolean),
  };
}

function projectTurnMeta(raw, fallbackDetail) {
  if (!raw || typeof raw !== 'object') return undefined;
  const usage = raw.token_usage ?? raw.tokenUsage ?? null;
  const crossReviewMeta = projectCrossReviewMeta(raw.cross_review_meta ?? raw.crossReviewMeta);
  const collaborationMeta = projectCollaborationMeta(raw.collaboration_meta ?? raw.collaborationMeta);
  const turnKind =
    safeText(raw.turn_kind ?? raw.turnKind).trim() ||
    (crossReviewMeta ? 'cross_review' : collaborationMeta?.enabled ? 'collaboration' : 'standard');
  const rawHarnessName = safeText(
    (turnKind === 'cross_review' ? crossReviewMeta?.reviewerHarnessName : '') ||
      raw.harness_name ||
      fallbackDetail?.harness_name ||
      raw.harness_id ||
      '',
  );
  const durationRaw = raw.duration_ms ?? raw.durationMs ?? raw.elapsed_ms ?? raw.elapsedMs;
  return {
    turnId: safeText(raw.turn_id || raw.turnId || ''),
    turnKind,
    harnessId: safeText(
      (turnKind === 'cross_review' ? crossReviewMeta?.reviewerHarnessId : '') ||
        raw.harness_id ||
        raw.harnessId ||
        fallbackDetail?.harness_id ||
        '',
    ),
    harnessName: cleanHarnessDisplayName(rawHarnessName) || rawHarnessName,
    model: safeText(
      (turnKind === 'cross_review' ? crossReviewMeta?.reviewerModel : '') ||
        raw.model ||
        fallbackDetail?.model ||
        '',
    ),
    reasoningEffort: safeText(raw.reasoning_effort || raw.reasoningEffort || fallbackDetail?.reasoning_effort || ''),
    transportUsed: safeText(raw.transport_used || raw.transportUsed || '').toLowerCase(),
    mode: safeText(raw.mode || fallbackDetail?.mode || ''),
    ...(raw.deep_research !== undefined || raw.deepResearch !== undefined
      ? { deepResearch: Boolean(raw.deep_research ?? raw.deepResearch) }
      : {}),
    ...(raw.plan_first || raw.planFirst ? { planFirst: true } : {}),
    ...(raw.compare_mode !== undefined || raw.compareMode !== undefined
      ? { compareMode: Boolean(raw.compare_mode ?? raw.compareMode) }
      : {}),
    ...(raw.compare_options && typeof raw.compare_options === 'object'
      ? { compareOptions: raw.compare_options }
      : raw.compareOptions && typeof raw.compareOptions === 'object'
        ? { compareOptions: raw.compareOptions }
        : {}),
    ...(raw.compare_bundle && typeof raw.compare_bundle === 'object'
      ? { compareBundle: raw.compare_bundle }
      : raw.compareBundle && typeof raw.compareBundle === 'object'
        ? { compareBundle: raw.compareBundle }
        : {}),
    ...(() => {
      const rawOutline =
        raw.confirmed_outline && typeof raw.confirmed_outline === 'object'
          ? raw.confirmed_outline
          : raw.confirmedOutline && typeof raw.confirmedOutline === 'object'
            ? raw.confirmedOutline
            : null;
      if (!rawOutline) return {};
      const chapters = Array.isArray(rawOutline.chapters)
        ? rawOutline.chapters.map((c) => safeText(c).trim()).filter(Boolean)
        : [];
      const supplementNote = safeText(rawOutline.supplement_note ?? rawOutline.supplementNote).trim();
      const rawSpecs = Array.isArray(rawOutline.chapter_specs ?? rawOutline.chapterSpecs)
        ? (rawOutline.chapter_specs ?? rawOutline.chapterSpecs)
            .map((sp) => {
              if (!sp || typeof sp !== 'object') return null;
              const title = safeText(sp.title).trim();
              if (!title) return null;
              const deliverables = Array.isArray(sp.deliverables)
                ? sp.deliverables.map((d) => safeText(d).trim().toLowerCase()).filter(Boolean)
                : [];
              const skillId = safeText(sp.skill_id ?? sp.skillId).trim();
              const skillName = safeText(sp.skill_name ?? sp.skillName).trim();
              const subtasks = Array.isArray(sp.subtasks)
                ? sp.subtasks.map((s) => safeText(s).trim()).filter(Boolean)
                : [];
              if (!deliverables.length && !skillId && !subtasks.length) return null;
              return {
                title,
                ...(deliverables.length ? { deliverables } : {}),
                ...(skillId ? { skillId } : {}),
                ...(skillName ? { skillName } : {}),
                ...(subtasks.length ? { subtasks } : {}),
              };
            })
            .filter(Boolean)
        : [];
      return {
        confirmedOutline: {
          chapters,
          ...(supplementNote ? { supplementNote } : {}),
          ...(rawSpecs.length ? { chapterSpecs: rawSpecs } : {}),
        },
      };
    })(),
    status: safeText(raw.status || ''),
    ...(safeText(raw.error || '').trim() ? { error: safeText(raw.error).trim() } : {}),
    resumedNative: Boolean(raw.resumed_native ?? raw.resumedNative),
    handoffApplied: Boolean(raw.handoff_applied ?? raw.handoffApplied),
    durationMs: typeof durationRaw === 'number' && Number.isFinite(durationRaw) ? durationRaw : null,
    startedAt: safeText(raw.started_at || raw.startedAt || raw.created_at || '') || undefined,
    completedAt: safeText(raw.completed_at || raw.completedAt || raw.finished_at || raw.updated_at || '') || undefined,
    tokenUsage: projectTokenUsage(usage),
    ...(crossReviewMeta ? { crossReviewMeta } : {}),
    ...(collaborationMeta ? { collaborationMeta } : {}),
  };
}

function projectWorkspaceFileItem(f) {
  const rawLineage = f.lineage && typeof f.lineage === 'object' ? f.lineage : null;
  const scriptPath = safeText(rawLineage?.script_path || rawLineage?.scriptPath).trim();
  const dataPaths = asArray(rawLineage?.data_paths || rawLineage?.dataPaths)
    .map((p) => safeText(p).trim())
    .filter(Boolean);
  const lineage =
    scriptPath || dataPaths.length
      ? {
          ...(scriptPath ? { scriptPath } : {}),
          ...(dataPaths.length ? { dataPaths } : {}),
        }
      : undefined;
  return {
    path: safeText(f.path || f.name),
    name: safeText(f.name || f.path),
    category: safeText(f.category || 'artifacts'),
    sizeBytes: typeof f.size_bytes === 'number' ? f.size_bytes : null,
    mimeType: safeText(f.mime_type || ''),
    modifiedAt: safeText(f.modified_at || f.added_at || ''),
    previewUrl: safeText(f.preview_url || ''),
    downloadUrl: safeText(f.download_url || ''),
    includedInTurn: f.included_in_turn !== false,
    sourceType: safeText(f.source_type || (f.category === 'references' ? 'knowledge' : f.category === 'uploads' ? 'upload' : '')),
    sourceId: safeText(f.source_id || ''),
    version: safeText(f.version || ''),
    sha256: safeText(f.sha256 || ''),
    title: safeText(f.title || f.name || f.path),
    ...(lineage ? { lineage } : {}),
    ...(f.collab_branch_id || f.collabBranchId ? { collabBranchId: safeText(f.collab_branch_id || f.collabBranchId) } : {}),
    ...(f.agent_label || f.agentLabel ? { agentLabel: cleanHarnessDisplayName(f.agent_label || f.agentLabel) } : {}),
    ...(f.harness_id || f.harnessId ? { harnessId: safeText(f.harness_id || f.harnessId) } : {}),
    ...(f.model_id || f.modelId ? { modelId: safeText(f.model_id || f.modelId) } : {}),
  };
}

function projectUserNotes(raw) {
  if (!raw || typeof raw !== 'object') {
    return { content: '', injectToContext: true, updatedAt: 0 };
  }
  return {
    content: safeText(raw.content),
    injectToContext: raw.inject_to_context !== false,
    updatedAt: Number(raw.updated_at) || 0,
  };
}

function projectAiNotes(rawList) {
  return asArray(rawList).map((item, idx) => ({
    id: safeText(item?.id || `ai-note-${idx + 1}`),
    turnId: safeText(item?.turn_id || ''),
    title: safeText(item?.title || `过程笔记 ${idx + 1}`),
    content: safeText(item?.content || item?.body || ''),
    createdAt: Number(item?.created_at) || 0,
    harnessName: cleanHarnessDisplayName(safeText(item?.harness_name || '')),
  }));
}

function projectOrganization(raw) {
  if (!raw || typeof raw !== 'object') {
    return { pinned: false, archived: false, folderId: null };
  }
  return {
    pinned: Boolean(raw.pinned),
    archived: Boolean(raw.archived),
    folderId: raw.folder_id ? safeText(raw.folder_id) : null,
  };
}

function projectQualitySummary(raw, sources) {
  if (raw && typeof raw === 'object') {
    return {
      sourceCount: Number(raw.source_count ?? sources.length) || 0,
      datahubCount: Number(raw.datahub_count ?? 0) || 0,
      webCount: Number(raw.web_count ?? 0) || 0,
      documentCount: Number(raw.document_count ?? 0) || 0,
      gaps: asArray(raw.gaps).map((g) => safeText(g)).filter(Boolean),
    };
  }
  const datahubCount = sources.filter((s) => s.sourceKind === 'datahub').length;
  const webCount = sources.filter((s) => s.sourceKind === 'web').length;
  const documentCount = sources.filter((s) => s.sourceKind === 'document').length;
  return {
    sourceCount: sources.length,
    datahubCount,
    webCount,
    documentCount,
    gaps: [],
  };
}

function projectTodoTree(rawTree) {
  return asArray(rawTree)
    .map((topic, idx) => {
      if (!topic || typeof topic !== 'object') return null;
      const number = safeText(topic.number || idx + 1).trim();
      const title = safeText(topic.title || topic.text).trim();
      if (!title) return null;
      const children = asArray(topic.children)
        .map((child, cIdx) => {
          if (!child || typeof child !== 'object') return null;
          const cTitle = safeText(child.title || child.text).trim();
          if (!cTitle) return null;
          const notePath = safeText(child.note_path ?? child.notePath).trim();
          return {
            id: safeText(child.id || `topic-${number || idx + 1}-${cIdx + 1}`),
            number: safeText(child.number || `${number || idx + 1}.${cIdx + 1}`).trim(),
            title: cTitle,
            done: Boolean(child.done ?? child.checked),
            ...(notePath ? { notePath } : {}),
          };
        })
        .filter(Boolean);
      const totalCount =
        typeof (topic.total_count ?? topic.totalCount) === 'number'
          ? Number(topic.total_count ?? topic.totalCount)
          : children.length > 0
            ? children.length
            : 1;
      const completedCount =
        typeof (topic.completed_count ?? topic.completedCount) === 'number'
          ? Number(topic.completed_count ?? topic.completedCount)
          : children.length > 0
            ? children.filter((c) => c.done).length
            : topic.done
              ? 1
              : 0;
      const done = children.length > 0 ? children.every((c) => c.done) : Boolean(topic.done ?? topic.checked);
      return {
        id: safeText(topic.id || `topic-${number || idx + 1}`),
        number,
        title,
        done,
        completedCount,
        totalCount,
        children,
      };
    })
    .filter(Boolean);
}

const VALID_INLINE_TOKEN_KINDS = new Set([
  'text',
  'skill',
  'ticker',
  'file',
  'knowledge',
  'report',
  'asof',
  'plan',
  'quote',
]);

function projectInlineTokens(rawTokens) {
  if (!Array.isArray(rawTokens) || !rawTokens.length) return undefined;
  const out = [];
  for (const tok of rawTokens) {
    if (!tok || typeof tok !== 'object') continue;
    const kind = safeText(tok.kind).trim().toLowerCase();
    if (!VALID_INLINE_TOKEN_KINDS.has(kind)) continue;
    const clean = { kind };
    if (tok.text !== undefined) clean.text = typeof tok.text === 'string' ? tok.text : safeText(tok.text);
    if (tok.id !== undefined) clean.id = safeText(tok.id);
    if (tok.label !== undefined) clean.label = safeText(tok.label);
    if (tok.note !== undefined) clean.note = safeText(tok.note);
    if (tok.heading !== undefined) clean.heading = safeText(tok.heading);
    if (tok.turn_id !== undefined || tok.turnId !== undefined) {
      clean.turn_id = safeText(tok.turn_id ?? tok.turnId);
    }
    if (tok.prefix !== undefined && typeof tok.prefix === 'string') clean.prefix = tok.prefix;
    if (tok.suffix !== undefined && typeof tok.suffix === 'string') clean.suffix = tok.suffix;
    if (tok.symbol !== undefined) clean.symbol = safeText(tok.symbol);
    if (tok.market !== undefined) clean.market = safeText(tok.market);
    if (tok.asset_type !== undefined || tok.assetType !== undefined) {
      clean.asset_type = safeText(tok.asset_type ?? tok.assetType);
    }
    if (tok.path !== undefined) clean.path = safeText(tok.path);
    if (tok.ext !== undefined) clean.ext = safeText(tok.ext);
    if (tok.source_type !== undefined || tok.sourceType !== undefined) {
      clean.source_type = safeText(tok.source_type ?? tok.sourceType);
    }
    if (tok.date !== undefined) clean.date = safeText(tok.date);
    if (tok.version !== undefined) clean.version = safeText(tok.version);
    out.push(clean);
    if (out.length >= 120) break;
  }
  return out.length ? out : undefined;
}

function projectTodoProgress(raw, fallbackTree = []) {
  const projectedTree = projectTodoTree(raw?.tree || fallbackTree);
  if (!raw || typeof raw !== 'object') {
    if (!projectedTree.length) return null;
    const total = projectedTree.reduce((acc, t) => acc + (t.totalCount || 0), 0);
    const completed = projectedTree.reduce((acc, t) => acc + (t.completedCount || 0), 0);
    return {
      path: 'artifacts/todo.md',
      total,
      completed,
      items: [],
      tree: projectedTree,
    };
  }
  const items = asArray(raw.items)
    .map((item, idx) =>
      item && typeof item === 'object'
        ? {
            id: safeText(item.id || `todo-${idx + 1}`),
            text: safeText(item.text || item.title),
            checked: Boolean(item.checked),
            level: Number(item.level) || 0,
            group: safeText(item.group),
          }
        : null,
    )
    .filter((item) => item && item.text);
  const total = Number(raw.total ?? items.length) || 0;
  const completed = Number(raw.completed ?? items.filter((it) => it.checked).length) || 0;
  return {
    path: safeText(raw.path || 'artifacts/todo.md'),
    total,
    completed,
    items,
    ...(projectedTree.length ? { tree: projectedTree } : {}),
  };
}

function projectAiNoteGroups(rawList) {
  return asArray(rawList)
    .map((grp, idx) => {
      if (!grp || typeof grp !== 'object') return null;
      const todoItems = asArray(grp.todo_items || grp.todoItems)
        .map((it, i) =>
          it && typeof it === 'object'
            ? {
                id: safeText(it.id || `g-todo-${idx}-${i}`),
                text: safeText(it.text || it.title),
                checked: Boolean(it.checked),
                level: Number(it.level) || 0,
                group: safeText(it.group || grp.title),
              }
            : null,
        )
        .filter((it) => it && it.text);
      const notes = asArray(grp.notes)
        .map((n) =>
          n && typeof n === 'object'
            ? {
                path: safeText(n.path || n.name),
                name: safeText(n.name || n.path),
                title: safeText(n.title || n.name || n.path),
                previewUrl: safeText(n.preview_url || n.previewUrl) || undefined,
                sizeBytes: typeof (n.size_bytes ?? n.sizeBytes) === 'number' ? Number(n.size_bytes ?? n.sizeBytes) : null,
              }
            : null,
        )
        .filter((n) => n && n.path);
      return {
        id: safeText(grp.id || `note-group-${idx + 1}`),
        ...(grp.number !== undefined ? { number: safeText(grp.number) } : {}),
        title: safeText(grp.title || `子专题 ${idx + 1}`),
        ...(grp.done !== undefined ? { done: Boolean(grp.done) } : {}),
        ...(typeof (grp.completed_count ?? grp.completedCount) === 'number'
          ? { completedCount: Number(grp.completed_count ?? grp.completedCount) }
          : {}),
        ...(typeof (grp.total_count ?? grp.totalCount) === 'number'
          ? { totalCount: Number(grp.total_count ?? grp.totalCount) }
          : {}),
        todoItems,
        notes,
      };
    })
    .filter(Boolean);
}

/**
 * Project a unified external-harness SessionDetail into the FinGPTTerminal view model.
 */
export function projectHarnessSession(detail, answerFeedback) {
  if (!detail || typeof detail !== 'object') {
    return {
      messages: [],
      plan: [],
      steps: [],
      sources: [],
      workspaceFiles: [],
      inputFiles: [],
      artifactFiles: [],
      userNotes: { content: '', injectToContext: true, updatedAt: 0 },
      aiNotes: [],
      todoProgress: null,
      todoTree: [],
      aiNoteGroups: [],
      deepResearch: false,
      notifyOnComplete: false,
      notifyChannelIds: [],
      hasConfiguredDeliveryChannels: undefined,
      organization: { pinned: false, archived: false, folderId: null },
      qualitySummary: { sourceCount: 0, datahubCount: 0, webCount: 0, documentCount: 0, gaps: [] },
      turns: [],
      current: undefined,
    };
  }

  const allPlan = asArray(detail.plan).map((item, idx) => ({
    subId: safeText(item.id || idx + 1),
    title: safeText(item.title || item.content || `步骤 ${idx + 1}`),
    status: safeText(item.status || 'pending'),
    turnId: item.turn_id || undefined,
  }));
  const allSteps = asArray(detail.steps).map(projectSingleStep);
  const rawProjectedSources = asArray(detail.sources).map(projectSingleSource);
  // Recover missing DataHub parameter hints (e.g. index_set / dataset / windcode / disclosure_body date) for legacy bare source titles
  // Prefer detail.steps first (carries full args/input), then detail.turns[].steps; deduplicate by turn_id + step_id
  const rawAllToolSteps = [];
  for (const st of asArray(detail.steps)) rawAllToolSteps.push({ st, turnId: safeText(st?.turn_id || '') });
  for (const t of asArray(detail.turns)) {
    const tid = safeText(t?.turn_id || t?.id || '');
    for (const st of asArray(t?.steps)) rawAllToolSteps.push({ st, turnId: safeText(st?.turn_id || tid) });
  }
  const existingToolHints = new Map();
  for (const src of rawProjectedSources) {
    if (src.sourceKind !== 'datahub') continue;
    const withParam = safeText(src.title).trim().match(/^(?:DataHub\s*[·•:\-]\s*)?([a-z][a-z0-9_]*)\s*[（(]([^）)]+)[）)]$/i);
    if (!withParam) continue;
    const tName = withParam[1].toLowerCase();
    if (!existingToolHints.has(tName)) existingToolHints.set(tName, new Set());
    existingToolHints.get(tName).add(withParam[2].trim().toLowerCase());
  }
  const toolParamQueue = new Map();
  const seenToolStepIds = new Set();
  for (const { st, turnId } of rawAllToolSteps) {
    if (!st || typeof st !== 'object') continue;
    const stId = safeText(st.id || st.step_id || '');
    const dedupKey = stId ? `${turnId}::${stId}` : '';
    if (dedupKey && seenToolStepIds.has(dedupKey)) continue;
    const kind = safeText(st.kind || '').toLowerCase();
    const status = safeText(st.status || '').toLowerCase();
    if (kind !== 'tool_call' || status === 'failed' || status === 'error') continue;
    if (dedupKey) seenToolStepIds.add(dedupKey);
    const meta = unwrapToolCallMeta(st);
    const titleToolMatch = safeText(st.title || '').match(/^([a-z][a-z0-9_]*)(?:\s*[·•]\s*(.+))?$/i);
    const canonTool = (meta.toolName || (titleToolMatch ? titleToolMatch[1] : '')).trim().toLowerCase();
    const hint = (meta.paramHint || (titleToolMatch && titleToolMatch[2] ? titleToolMatch[2].trim() : '')).trim();
    if (!canonTool || !hint) continue;
    if (existingToolHints.get(canonTool)?.has(hint.toLowerCase())) continue;
    if (!toolParamQueue.has(canonTool)) toolParamQueue.set(canonTool, []);
    const arr = toolParamQueue.get(canonTool);
    if (!arr.includes(hint)) arr.push(hint);
  }
  // If multiple disclosure_body items have unique dates, drop noisy #xxxx suffix; keep #xxxx only on same-day collisions
  const annQueue = toolParamQueue.get('search_announcements');
  if (annQueue && annQueue.length) {
    const dateCounts = new Map();
    for (const h of annQueue) {
      const m = h.match(/^disclosure_body\s*·\s*(\d{2}-\d{2})(?:\s+#\d+)?$/);
      if (m) dateCounts.set(m[1], (dateCounts.get(m[1]) || 0) + 1);
    }
    toolParamQueue.set(
      'search_announcements',
      annQueue.map((h) => {
        const m = h.match(/^disclosure_body\s*·\s*(\d{2}-\d{2})\s+#\d+$/);
        return m && (dateCounts.get(m[1]) || 0) <= 1 ? `disclosure_body · ${m[1]}` : h;
      }),
    );
  }
  const enrichedSources = rawProjectedSources.map((src) => {
    if (src.sourceKind !== 'datahub') return src;
    const bareMatch = safeText(src.title).trim().match(/^(?:DataHub\s*[·•:\-]\s*)?([a-z][a-z0-9_]*)$/i);
    if (!bareMatch) return src;
    const canonTool = bareMatch[1].toLowerCase();
    const queue = toolParamQueue.get(canonTool);
    if (!queue || !queue.length) return src;
    const nextHint = queue.shift();
    return nextHint ? { ...src, title: `${src.title} (${nextHint})` } : src;
  });
  const allSources = deduplicateWebSources(enrichedSources);
  const workspaceFiles = asArray(detail.workspace_files).map(projectWorkspaceFileItem);
  const inputFiles = Array.isArray(detail.input_files)
    ? detail.input_files.map(projectWorkspaceFileItem)
    : workspaceFiles.filter((f) => f.category === 'uploads' || f.category === 'references');
  const artifactFiles = Array.isArray(detail.artifact_files)
    ? detail.artifact_files.map(projectWorkspaceFileItem)
    : workspaceFiles.filter((f) => f.category === 'artifacts');
  const userNotes = projectUserNotes(detail.user_notes);
  const aiNotes = projectAiNotes(detail.ai_notes);
  const todoTree = projectTodoTree(detail.todo_tree || detail.todo_progress?.tree);
  const todoProgress = projectTodoProgress(detail.todo_progress, todoTree);
  const aiNoteGroups = projectAiNoteGroups(detail.ai_note_groups);
  const deepResearch =
    typeof detail.deep_research === 'boolean'
      ? detail.deep_research
      : ['deep', 'agent'].includes(safeText(detail.mode || detail.research_mode).toLowerCase());
  const notifyOnComplete = Boolean(detail.notify_on_complete);
  const notifyChannelIds = asArray(detail.notify_channel_ids).map((id) => safeText(id).trim()).filter(Boolean);
  const hasConfiguredDeliveryChannels =
    typeof detail.has_configured_delivery_channels === 'boolean'
      ? detail.has_configured_delivery_channels
      : undefined;
  const organization = projectOrganization(detail.organization);
  const dedupChanged = allSources.length !== rawProjectedSources.length;
  const qualitySummary = dedupChanged
    ? projectQualitySummary(
        detail.quality_summary && typeof detail.quality_summary === 'object'
          ? {
              source_count: allSources.length,
              datahub_count: allSources.filter((s) => s.sourceKind === 'datahub').length,
              web_count: allSources.filter((s) => s.sourceKind === 'web').length,
              document_count: allSources.filter((s) => s.sourceKind === 'document').length,
              gaps: detail.quality_summary.gaps,
            }
          : null,
        allSources,
      )
    : projectQualitySummary(detail.quality_summary, allSources);

  const rawTurnById = new Map();
  const turnMetaById = new Map();
  const turnTimelineById = new Map();
  for (const t of asArray(detail.turns)) {
    const id = safeText(t.turn_id || t.id);
    if (!id) continue;
    rawTurnById.set(id, t);
    turnMetaById.set(id, projectTurnMeta(t, detail));
    if (Array.isArray(t.timeline) && t.timeline.length) {
      turnTimelineById.set(
        id,
        t.timeline.map((item, idx) => projectTimelineItem(item, idx, id)),
      );
    }
  }
  const allTopTimeline = asArray(detail.timeline).map((item, idx) => projectTimelineItem(item, idx));
  const mountedCapabilities = projectMountedCapabilities(detail.mounted_capabilities, detail);

  const rawMessages = asArray(detail.messages);
  const roundMap = new Map();
  let roundCounter = 0;

  const getOrCreateRound = (turnId, fallbackMeta) => {
    const key = safeText(turnId || `round-${roundCounter}`);
    if (roundMap.has(key)) return roundMap.get(key);
    roundCounter += 1;
    const meta = turnMetaById.get(key) || projectTurnMeta(fallbackMeta, detail);
    const hasTurnScopedPlan = allPlan.some((p) => p.turnId === key);
    const hasTurnScopedSteps = allSteps.some((s) => s.turnId === key);
    const hasTurnScopedSources = allSources.some((s) => s.turnId === key);
    const turnScopedTimeline = turnTimelineById.get(key) || [];
    const topScopedTimeline = allTopTimeline.filter((tl) => tl.turnId === key);
    const mergedTlMap = new Map();
    for (const item of [...turnScopedTimeline, ...topScopedTimeline]) {
      mergedTlMap.set(item.id, item);
    }
    const timeline = [...mergedTlMap.values()].sort((a, b) => a.seq - b.seq);
    const round = {
      id: roundCounter,
      roundNumber: roundCounter,
      turnId: key,
      question: '',
      mode: meta?.mode || safeText(detail.mode || 'quick'),
      status: meta?.status || safeText(detail.status || 'completed'),
      plan: hasTurnScopedPlan ? allPlan.filter((p) => p.turnId === key) : [],
      steps: hasTurnScopedSteps ? allSteps.filter((s) => s.turnId === key) : [],
      timeline,
      sources: hasTurnScopedSources ? allSources.filter((s) => s.turnId === key) : [],
      notes: [],
      stage: '',
      duration: meta?.durationMs ?? undefined,
      suggestions: [],
      answer: '',
      turnMeta: meta,
    };
    roundMap.set(key, round);
    return round;
  };

  const messages = [];
  let activeTurnId = '';
  for (let i = 0; i < rawMessages.length; i += 1) {
    const msg = rawMessages[i];
    if (!msg) continue;
    const role = msg.role === 'user' ? 'user' : msg.role === 'assistant' ? 'assistant' : '';
    if (!role) continue;
    const text = safeText(msg.text ?? msg.content);
    const msgTurnId = safeText(msg.turn_id || (role === 'user' ? `t-${i + 1}` : activeTurnId));
    if (role === 'user') activeTurnId = msgTurnId;
    const mergedRawMeta =
      role === 'assistant'
        ? {
            ...(rawTurnById.get(msgTurnId) || {}),
            ...(msg.turn_meta && typeof msg.turn_meta === 'object' ? msg.turn_meta : {}),
            ...(msg.turn_kind ? { turn_kind: msg.turn_kind } : {}),
            ...(msg.cross_review_meta ? { cross_review_meta: msg.cross_review_meta } : {}),
            ...(msg.collaboration_meta ? { collaboration_meta: msg.collaboration_meta } : {}),
          }
        : msg.turn_meta;
    const round = getOrCreateRound(msgTurnId, mergedRawMeta);
    if (role === 'user' && !round.question) {
      round.question = text;
    }
    if (role === 'assistant') {
      round.answer = text;
      if (mergedRawMeta && Object.keys(mergedRawMeta).length > 0) {
        round.turnMeta = projectTurnMeta(mergedRawMeta, detail);
        if (round.turnMeta?.status) round.status = round.turnMeta.status;
      }
    }
    const id = safeText(msg.id || `${role}-${i + 1}`);
    const turnKind = role === 'assistant' ? (round.turnMeta?.turnKind || safeText(msg.turn_kind || 'standard')) : undefined;
    const inlineTokens = role === 'user' ? projectInlineTokens(msg.inline_tokens ?? msg.inlineTokens) : undefined;
    const rawCreatedAt = msg.created_at ?? msg.createdAt;
    const createdAt = typeof rawCreatedAt === 'number' && Number.isFinite(rawCreatedAt)
      ? rawCreatedAt
      : safeText(rawCreatedAt || '');
    messages.push({
      id,
      seq: i + 1,
      role,
      text,
      streaming: Boolean(msg.streaming || (role === 'assistant' && detail.active_turn_id && msgTurnId === detail.active_turn_id && detail.status === 'running')),
      feedback: answerFeedback?.get?.(id),
      turn: round,
      turnMeta: role === 'assistant' ? round.turnMeta : undefined,
      ...(createdAt ? { createdAt } : {}),
      ...(inlineTokens ? { inlineTokens } : {}),
      ...(role === 'user' && (msg.is_steer || msg.isSteer) ? { isSteer: true } : {}),
      ...(turnKind ? { turnKind } : {}),
      ...(role === 'assistant' && round.turnMeta?.crossReviewMeta ? { crossReviewMeta: round.turnMeta.crossReviewMeta } : {}),
      ...(role === 'assistant' && round.turnMeta?.collaborationMeta ? { collaborationMeta: round.turnMeta.collaborationMeta } : {}),
    });
  }

  // Ensure any turn metadata present in detail.turns without a message row is still preserved
  for (const t of asArray(detail.turns)) {
    const id = safeText(t?.turn_id || t?.id);
    if (id && !roundMap.has(id)) {
      getOrCreateRound(id, t);
    }
  }

  const rounds = [...roundMap.values()];
  const latestRound = rounds.at(-1);
  if (latestRound) {
    if (!latestRound.plan.length && allPlan.length && !allPlan.some((p) => p.turnId)) {
      latestRound.plan = allPlan;
    }
    if (!latestRound.steps.length && allSteps.length && !allSteps.some((s) => s.turnId)) {
      latestRound.steps = allSteps;
    }
    if (!latestRound.timeline.length && allTopTimeline.length && !allTopTimeline.some((tl) => tl.turnId)) {
      latestRound.timeline = allTopTimeline;
    }
    if (!latestRound.sources.length && allSources.length && !allSources.some((s) => s.turnId)) {
      latestRound.sources = allSources;
    }
  }

  return {
    messages,
    plan: allPlan,
    steps: allSteps,
    timeline: allTopTimeline,
    mountedCapabilities,
    sources: allSources,
    workspaceFiles,
    inputFiles,
    artifactFiles,
    userNotes,
    aiNotes,
    todoProgress,
    todoTree,
    aiNoteGroups,
    deepResearch,
    notifyOnComplete,
    notifyChannelIds,
    hasConfiguredDeliveryChannels,
    organization,
    qualitySummary,
    turns: rounds,
    current: latestRound,
    lastEventSeq: Number(detail.last_event_seq) || 0,
    activeTurnId: safeText(detail.active_turn_id || ''),
  };
}

/**
 * Encode each path segment separately so FastAPI `{rel_path:path}` routes match cleanly.
 */
export function encodeRelPath(relPath) {
  return safeText(relPath)
    .split('/')
    .filter((seg) => seg.length > 0)
    .map((seg) => encodeURIComponent(seg))
    .join('/');
}

async function parseJsonResponse(res, fallbackMessage) {
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const detail = data?.detail || data?.message || data?.error || `${fallbackMessage}（HTTP ${res.status}）`;
    const err = new Error(typeof detail === 'string' ? detail : fallbackMessage);
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  return data || {};
}

/**
 * M2 FinGPT Harness API client covering uploads, input management, library references,
 * file preview, dual work notes, custom folders, organization, and full-text search.
 */
export function createFingptM2Client(apiBase = '/api/research/fingpt-harness', fetcher = globalThis.fetch) {
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  const runFetch = (url, options = {}) => {
    const fn = fetcher || globalThis.fetch;
    if (typeof fn !== 'function') {
      return Promise.reject(new Error('网络请求客户端不可用。'));
    }
    return fn === globalThis.fetch
      ? globalThis.fetch(url, { credentials: 'same-origin', ...options })
      : fn(url, { credentials: 'same-origin', ...options });
  };

  return {
    async uploadFiles(sessionId, files) {
      const form = new FormData();
      for (const file of asArray(files)) {
        form.append('files', file, file.name || 'upload.bin');
      }
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/uploads`, {
        method: 'POST',
        body: form,
      });
      const data = await parseJsonResponse(res, '上传资料失败');
      return {
        uploaded: asArray(data.uploaded).map(projectWorkspaceFileItem),
        inputFiles: asArray(data.input_files).map(projectWorkspaceFileItem),
      };
    },

    async toggleInputInclusion(sessionId, relPath, includedInTurn) {
      const res = await runFetch(
        `${base}/sessions/${encodeURIComponent(sessionId)}/inputs/${encodeRelPath(relPath)}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ included_in_turn: Boolean(includedInTurn) }),
        },
      );
      const data = await parseJsonResponse(res, '更新材料引用状态失败');
      return {
        item: data.item ? projectWorkspaceFileItem(data.item) : null,
        inputFiles: asArray(data.input_files).map(projectWorkspaceFileItem),
      };
    },

    async deleteInputFile(sessionId, relPath) {
      const res = await runFetch(
        `${base}/sessions/${encodeURIComponent(sessionId)}/inputs/${encodeRelPath(relPath)}`,
        { method: 'DELETE' },
      );
      const data = await parseJsonResponse(res, '移除输入材料失败');
      return {
        removed: safeText(data.removed || relPath),
        inputFiles: asArray(data.input_files).map(projectWorkspaceFileItem),
      };
    },

    async searchKnowledge(query = '', limit = 20) {
      const params = new URLSearchParams();
      if (query) params.set('q', query);
      params.set('limit', String(limit));
      const res = await runFetch(`${base}/library/knowledge?${params.toString()}`);
      const data = await parseJsonResponse(res, '检索知识库失败');
      return asArray(data.items).map((item) => ({
        sourceType: 'knowledge',
        sourceId: safeText(item.source_id || item.id),
        title: safeText(item.title || item.name || item.source_id),
        version: safeText(item.version || ''),
        updatedAt: safeText(item.updated_at || ''),
        kbName: safeText(item.kb_name || ''),
        excerpt: safeText(item.excerpt || ''),
        format: safeText(item.format || ''),
        available: item.available !== false,
      }));
    },

    async searchReports(query = '', limit = 20) {
      const params = new URLSearchParams();
      if (query) params.set('q', query);
      params.set('limit', String(limit));
      const res = await runFetch(`${base}/library/reports?${params.toString()}`);
      const data = await parseJsonResponse(res, '检索报告库失败');
      return asArray(data.items).map((item) => ({
        sourceType: 'report',
        sourceId: safeText(item.source_id || item.id),
        title: safeText(item.title || item.name || item.source_id),
        version: safeText(item.version || ''),
        periodLabel: safeText(item.period_label || ''),
        workflowId: safeText(item.workflow_id || ''),
        format: safeText(item.format || ''),
        updatedAt: safeText(item.updated_at || ''),
        excerpt: safeText(item.excerpt || ''),
        available: item.available !== false,
      }));
    },

    async addReference(sessionId, { sourceType, sourceId, version, title }) {
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/references`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_type: sourceType,
          source_id: sourceId,
          ...(version ? { version } : {}),
          ...(title ? { title } : {}),
        }),
      });
      const data = await parseJsonResponse(res, '引用资料失败');
      return {
        item: data.item ? projectWorkspaceFileItem(data.item) : null,
        inputFiles: asArray(data.input_files).map(projectWorkspaceFileItem),
      };
    },

    async listFiles(sessionId, { signal } = {}) {
      const res = await runFetch(
        `${base}/sessions/${encodeURIComponent(sessionId)}/files`,
        signal ? { signal } : {},
      );
      const data = await parseJsonResponse(res, '读取会话文件列表失败');
      return asArray(data.items ?? data.files ?? data).map(projectWorkspaceFileItem);
    },

    async previewFile(sessionId, relPath, { sheet = '', maxRows = 200, maxCols = 50, signal } = {}) {
      const params = new URLSearchParams();
      if (sheet) params.set('sheet', sheet);
      if (maxRows) params.set('max_rows', String(maxRows));
      if (maxCols && maxCols !== 50) params.set('max_cols', String(maxCols));
      const qs = params.toString();
      const res = await runFetch(
        `${base}/sessions/${encodeURIComponent(sessionId)}/files/${encodeRelPath(relPath)}/preview${qs ? `?${qs}` : ''}`,
        signal ? { signal } : {},
      );
      const data = await parseJsonResponse(res, '读取文件预览失败');
      const rawRows = asArray(data.rows);
      let columns = asArray(data.columns).map(String);
      if (!columns.length && rawRows.length && rawRows[0] && !Array.isArray(rawRows[0]) && typeof rawRows[0] === 'object') {
        columns = Object.keys(rawRows[0]);
      }
      const rows = rawRows.map((row) =>
        Array.isArray(row)
          ? row
          : row && typeof row === 'object'
            ? columns.map((col) => row[col])
            : [row],
      );
      const rawKind = safeText(data.kind || data.preview_kind).trim().toLowerCase();
      let chartSpec = data.chart_spec && typeof data.chart_spec === 'object'
        ? data.chart_spec
        : data.chart && typeof data.chart === 'object'
          ? data.chart
          : null;
      if (!chartSpec && (/\.chart\.json$/i.test(safeText(data.name || relPath)) || rawKind === 'chart' || rawKind === 'chart_json') && typeof data.text === 'string') {
        try {
          const parsed = JSON.parse(data.text);
          if (parsed && typeof parsed === 'object' && (Array.isArray(parsed.series) || Array.isArray(parsed.views))) {
            chartSpec = parsed;
          }
        } catch {
          chartSpec = null;
        }
      }
      const rawGrid = data.grid && typeof data.grid === 'object' && !Array.isArray(data.grid) ? data.grid : null;
      const grid = rawGrid
        ? {
            rowCount: Number(rawGrid.row_count ?? rawGrid.rowCount ?? asArray(rawGrid.rows).length) || 0,
            colCount: Number(rawGrid.col_count ?? rawGrid.colCount ?? 0) || 0,
            totalRows: Number(rawGrid.total_rows ?? rawGrid.totalRows ?? rawGrid.row_count ?? rawGrid.rowCount ?? 0) || 0,
            totalCols: Number(rawGrid.total_cols ?? rawGrid.totalCols ?? rawGrid.col_count ?? rawGrid.colCount ?? 0) || 0,
            truncatedRows: Boolean(rawGrid.truncated_rows ?? rawGrid.truncatedRows),
            truncatedCols: Boolean(rawGrid.truncated_cols ?? rawGrid.truncatedCols),
            columnWidths: asArray(rawGrid.column_widths ?? rawGrid.columnWidths).map((w) => Number(w) || 96),
            rowHeights: asArray(rawGrid.row_heights ?? rawGrid.rowHeights).map((h) => (typeof h === 'number' && Number.isFinite(h) ? h : null)),
            mergedCells: asArray(rawGrid.merged_cells ?? rawGrid.mergedCells)
              .map((m) => ({
                r: Number(m?.r ?? 0),
                c: Number(m?.c ?? 0),
                rowSpan: Math.max(1, Number(m?.row_span ?? m?.rowSpan ?? 1)),
                colSpan: Math.max(1, Number(m?.col_span ?? m?.colSpan ?? 1)),
              }))
              .filter((m) => Number.isFinite(m.r) && Number.isFinite(m.c) && (m.rowSpan > 1 || m.colSpan > 1)),
            rows: asArray(rawGrid.rows).map((r) =>
              asArray(r).map((cell) => {
                if (!cell || typeof cell !== 'object') {
                  return { v: cell == null ? '' : String(cell) };
                }
                const align = safeText(cell.align).trim().toLowerCase();
                return {
                  v: cell.v == null ? '' : String(cell.v),
                  ...(cell.bold ? { bold: true } : {}),
                  ...(cell.italic ? { italic: true } : {}),
                  ...(cell.fg ? { fg: safeText(cell.fg).trim() } : {}),
                  ...(cell.bg ? { bg: safeText(cell.bg).trim() } : {}),
                  ...(align === 'left' || align === 'center' || align === 'right' ? { align } : {}),
                  ...(cell.num_fmt || cell.numFmt ? { numFmt: safeText(cell.num_fmt ?? cell.numFmt) } : {}),
                  ...(cell.is_num ?? cell.isNum ? { isNum: true } : {}),
                };
              }),
            ),
          }
        : null;
      const inferredKind =
        chartSpec || rawKind === 'chart_json' || rawKind === 'chart'
          ? 'chart'
          : rawKind ||
            (grid || columns.length || rows.length ? 'table' : typeof data.text === 'string' ? 'text' : 'binary');
      const sheetNames = asArray(data.sheet_names ?? data.sheetNames).map(String);
      const headers = Array.isArray(data.headers) ? data.headers.map(String) : undefined;
      return {
        path: safeText(data.path || relPath),
        name: safeText(data.name || relPath),
        kind: inferredKind,
        mimeType: safeText(data.mime_type || ''),
        sizeBytes: typeof data.size_bytes === 'number' ? data.size_bytes : null,
        previewUrl: safeText(data.preview_url || ''),
        downloadUrl: safeText(data.download_url || ''),
        text: typeof data.text === 'string' ? data.text : undefined,
        truncated: Boolean(data.truncated),
        columns,
        rows,
        totalRows: typeof data.total_rows === 'number' ? data.total_rows : undefined,
        totalCols: typeof data.total_cols === 'number' ? data.total_cols : (grid?.totalCols ?? (columns.length || undefined)),
        truncatedCols: Boolean(data.truncated_cols ?? data.truncatedCols ?? grid?.truncatedCols),
        tableFormat: safeText(data.table_format ?? data.tableFormat) || undefined,
        sheetNames,
        sheetCount: typeof data.sheet_count === 'number' ? data.sheet_count : (sheetNames.length || undefined),
        activeSheet: safeText(data.active_sheet ?? data.activeSheet ?? ''),
        ...(headers ? { headers } : {}),
        ...(typeof (data.raw_text ?? data.rawText) === 'string' ? { rawText: data.raw_text ?? data.rawText } : {}),
        ...(data.raw_truncated !== undefined || data.rawTruncated !== undefined
          ? { rawTruncated: Boolean(data.raw_truncated ?? data.rawTruncated) }
          : {}),
        ...(grid ? { grid } : {}),
        ...(chartSpec ? { chartSpec } : {}),
      };
    },

    async getNotes(sessionId) {
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/notes`);
      const data = await parseJsonResponse(res, '读取研究笔记失败');
      const todoTree = projectTodoTree(data.todo_tree || data.todo_progress?.tree);
      return {
        userNotes: projectUserNotes(data.user_notes),
        aiNotes: projectAiNotes(data.ai_notes),
        todoTree,
        todoProgress: projectTodoProgress(data.todo_progress, todoTree),
        aiNoteGroups: projectAiNoteGroups(data.ai_note_groups),
      };
    },

    async saveNotes(sessionId, { content, injectToContext }) {
      const body = {};
      if (content !== undefined) body.content = content;
      if (injectToContext !== undefined) body.inject_to_context = Boolean(injectToContext);
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/notes`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await parseJsonResponse(res, '保存研究笔记失败');
      return {
        userNotes: projectUserNotes(data.user_notes),
        aiNotes: projectAiNotes(data.ai_notes),
      };
    },

    async excerptToNotes(sessionId, { text, sourceLabel = '', sourceId = '' }) {
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/notes/excerpt`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text,
          ...(sourceLabel ? { source_label: sourceLabel } : {}),
          ...(sourceId ? { source_id: sourceId } : {}),
        }),
      });
      const data = await parseJsonResponse(res, '摘录到研究笔记失败');
      return {
        userNotes: projectUserNotes(data.user_notes),
        aiNotes: projectAiNotes(data.ai_notes),
      };
    },

    notesExportUrl(sessionId, format = 'md') {
      const fmt = format === 'docx' ? 'docx' : 'md';
      return `${base}/sessions/${encodeURIComponent(sessionId)}/notes/export?format=${fmt}`;
    },

    async listFolders() {
      const res = await runFetch(`${base}/folders`);
      const data = await parseJsonResponse(res, '读取专题文件夹失败');
      return asArray(data.items).map((f) => ({
        id: safeText(f.id),
        name: safeText(f.name),
        createdAt: Number(f.created_at) || 0,
        updatedAt: Number(f.updated_at) || 0,
        sessionCount: Number(f.session_count) || 0,
      }));
    },

    async createFolder(name) {
      const res = await runFetch(`${base}/folders`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      });
      const data = await parseJsonResponse(res, '创建专题文件夹失败');
      return {
        item: data.item
          ? {
              id: safeText(data.item.id),
              name: safeText(data.item.name),
              createdAt: Number(data.item.created_at) || 0,
              updatedAt: Number(data.item.updated_at) || 0,
              sessionCount: Number(data.item.session_count) || 0,
            }
          : null,
        items: asArray(data.items).map((f) => ({
          id: safeText(f.id),
          name: safeText(f.name),
          createdAt: Number(f.created_at) || 0,
          updatedAt: Number(f.updated_at) || 0,
          sessionCount: Number(f.session_count) || 0,
        })),
      };
    },

    async renameFolder(folderId, name) {
      const res = await runFetch(`${base}/folders/${encodeURIComponent(folderId)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      });
      const data = await parseJsonResponse(res, '重命名专题文件夹失败');
      return {
        item: data.item
          ? {
              id: safeText(data.item.id),
              name: safeText(data.item.name),
              createdAt: Number(data.item.created_at) || 0,
              updatedAt: Number(data.item.updated_at) || 0,
              sessionCount: Number(data.item.session_count) || 0,
            }
          : null,
        items: asArray(data.items).map((f) => ({
          id: safeText(f.id),
          name: safeText(f.name),
          createdAt: Number(f.created_at) || 0,
          updatedAt: Number(f.updated_at) || 0,
          sessionCount: Number(f.session_count) || 0,
        })),
      };
    },

    async deleteFolder(folderId) {
      const res = await runFetch(`${base}/folders/${encodeURIComponent(folderId)}`, {
        method: 'DELETE',
      });
      const data = await parseJsonResponse(res, '删除专题文件夹失败');
      return {
        deleted: safeText(data.deleted || folderId),
        unboundSessionIds: asArray(data.unbound_session_ids).map(String),
        items: asArray(data.items).map((f) => ({
          id: safeText(f.id),
          name: safeText(f.name),
          createdAt: Number(f.created_at) || 0,
          updatedAt: Number(f.updated_at) || 0,
          sessionCount: Number(f.session_count) || 0,
        })),
      };
    },

    async updateOrganization(sessionId, payload) {
      const body = {};
      if (payload.title !== undefined) body.title = payload.title;
      if (payload.pinned !== undefined) body.pinned = Boolean(payload.pinned);
      if (payload.archived !== undefined) body.archived = Boolean(payload.archived);
      if (payload.folderId !== undefined) body.folder_id = payload.folderId ?? '';
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/organization`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await parseJsonResponse(res, '更新会话归类失败');
      return {
        sessionId: safeText(data.session_id || sessionId),
        title: safeText(data.title || ''),
        organization: projectOrganization(data.organization),
      };
    },

    async searchSessions({ q = '', status = 'active', mode = 'all', folderId = '', limit = 50 } = {}) {
      const params = new URLSearchParams();
      if (q) params.set('q', q);
      if (status) params.set('status', status);
      if (mode) params.set('mode', mode);
      if (folderId) params.set('folder_id', folderId);
      if (limit) params.set('limit', String(limit));
      const res = await runFetch(`${base}/sessions/search?${params.toString()}`);
      const data = await parseJsonResponse(res, '检索历史研究失败');
      return {
        total: Number(data.total ?? asArray(data.items).length) || 0,
        items: asArray(data.items).map((t) => {
          const family = safeText(t.session_family || 'external_harness');
          const cleanName = cleanHarnessDisplayName(t.harness_name || t.harness_id);
          const harnessLabel = [cleanName, t.model].filter(Boolean).join(' · ');
          const rawTime = Number(t.updated_at) || Date.parse(t.updated_at) / 1000 || 0;
          return {
            id: safeText(t.id),
            title: safeText(t.title || '未命名研究'),
            sessionFamily: family,
            harnessId: safeText(t.harness_id || ''),
            harnessName: cleanName,
            model: harnessLabel || safeText(t.model || ''),
            mode: safeText(t.mode || 'quick'),
            status: safeText(t.status || 'completed'),
            running: ['running', 'queued', 'starting'].includes(safeText(t.status)),
            turnCount: typeof t.turn_count === 'number' ? t.turn_count : undefined,
            deepResearch: typeof t.deep_research === 'boolean' ? t.deep_research : undefined,
            pinned: Boolean(t.pinned),
            archived: Boolean(t.archived),
            folderId: t.folder_id ? safeText(t.folder_id) : null,
            time: rawTime,
            snippet: safeText(t.snippet || ''),
            matchFields: asArray(t.match_fields).map(String),
            href:
              family === 'external_harness'
                ? `#/fingpt?session=${encodeURIComponent(safeText(t.id))}&view=ask&harness=1`
                : `#/fingpt?session=${encodeURIComponent(safeText(t.id))}&view=ask`,
          };
        }),
      };
    },

    async listSkills(query = '') {
      const q = safeText(query).trim();
      const params = new URLSearchParams();
      if (q) params.set('q', q);
      const qs = params.toString();
      const res = await runFetch(`${base}/skills${qs ? `?${qs}` : ''}`);
      const data = await parseJsonResponse(res, '读取投研技能目录失败');
      return asArray(data.items).map((item) => ({
        id: safeText(item.id),
        name: safeText(item.name || item.id),
        description: safeText(item.description || ''),
        category: safeText(item.category || item.institute_group_name || '投研技能'),
        instituteGroup: safeText(item.institute_group || ''),
        instituteGroupName: safeText(item.institute_group_name || ''),
        assetCount: Number(item.asset_count || 0) || 0,
      })).filter((item) => Boolean(item.id));
    },

    async searchMentions(query = '', { sessionId = '', limit = 8, signal } = {}) {
      const params = new URLSearchParams();
      const q = safeText(query).trim();
      if (q) params.set('q', q);
      if (sessionId) params.set('session_id', safeText(sessionId).trim());
      if (limit) params.set('limit', String(limit));
      const qs = params.toString();
      const res = await runFetch(`${base}/mentions${qs ? `?${qs}` : ''}`, signal ? { signal } : {});
      const data = await parseJsonResponse(res, '检索 @ 引用候选失败');
      return {
        query: safeText(data.query ?? q),
        tickers: asArray(data.tickers)
          .map((item) => ({
            kind: 'ticker',
            id: safeText(item?.id || item?.symbol),
            symbol: safeText(item?.symbol || item?.id),
            code: safeText(item?.code || ''),
            name: safeText(item?.name || item?.symbol || item?.id),
            market: safeText(item?.market || ''),
            assetType: safeText(item?.asset_type || item?.assetType || 'stock'),
            subtitle: safeText(item?.subtitle || ''),
          }))
          .filter((item) => Boolean(item.symbol)),
        sessionFiles: asArray(data.session_files)
          .map((item) => ({
            kind: 'session_file',
            id: safeText(item?.id || item?.path),
            path: safeText(item?.path || item?.id),
            name: safeText(item?.name || item?.title || item?.path),
            title: safeText(item?.title || item?.name || item?.path),
            category: safeText(item?.category || 'artifacts'),
            sizeBytes: typeof (item?.size_bytes ?? item?.sizeBytes) === 'number' ? Number(item.size_bytes ?? item.sizeBytes) : null,
            subtitle: safeText(item?.subtitle || item?.path || ''),
          }))
          .filter((item) => Boolean(item.path)),
        knowledge: asArray(data.knowledge)
          .map((item) => ({
            kind: 'knowledge',
            id: safeText(item?.id || item?.source_id),
            sourceId: safeText(item?.source_id || item?.id),
            title: safeText(item?.title || item?.name || item?.id),
            version: safeText(item?.version || ''),
            kbName: safeText(item?.kb_name || item?.kbName || ''),
            format: safeText(item?.format || ''),
            subtitle: safeText(item?.subtitle || item?.kb_name || ''),
          }))
          .filter((item) => Boolean(item.id)),
        reports: asArray(data.reports)
          .map((item) => ({
            kind: 'report',
            id: safeText(item?.id || item?.source_id),
            sourceId: safeText(item?.source_id || item?.id),
            title: safeText(item?.title || item?.name || item?.id),
            version: safeText(item?.version || ''),
            periodLabel: safeText(item?.period_label || item?.periodLabel || ''),
            format: safeText(item?.format || ''),
            subtitle: safeText(item?.subtitle || item?.period_label || ''),
          }))
          .filter((item) => Boolean(item.id)),
      };
    },

    async previewCompare(
      sessionId,
      {
        tickers = [],
        window = '1y',
        dimensions = [],
        startDate,
        endDate,
        start_date,
        end_date,
        asOf,
        as_of,
        benchmarkSymbol,
        benchmark_symbol,
        baseSymbol,
        base_symbol,
      } = {},
      { signal } = {},
    ) {
      const resolvedStart = safeText(start_date ?? startDate ?? '').trim();
      const resolvedEnd = safeText(end_date ?? endDate ?? '').trim();
      const resolvedAsOf = safeText(as_of ?? asOf ?? '').trim();
      const resolvedBenchmark = safeText(benchmark_symbol ?? benchmarkSymbol ?? '').trim();
      const resolvedBase = safeText(base_symbol ?? baseSymbol ?? '').trim();
      const body = {
        tickers: asArray(tickers)
          .filter((item) => item && safeText(item.symbol).trim())
          .slice(0, 6)
          .map((item) => ({
            symbol: safeText(item.symbol).trim(),
            ...(item.name ? { name: safeText(item.name).trim() } : {}),
            ...(item.market ? { market: safeText(item.market).trim() } : {}),
            ...(item.asset_type ? { asset_type: safeText(item.asset_type).trim() } : {}),
          })),
        window: safeText(window || '1y').trim() || '1y',
        ...(Array.isArray(dimensions) && dimensions.length ? { dimensions } : {}),
        ...(resolvedStart ? { start_date: resolvedStart } : {}),
        ...(resolvedEnd ? { end_date: resolvedEnd } : {}),
        ...(resolvedAsOf ? { as_of: resolvedAsOf } : {}),
        ...(resolvedBenchmark ? { benchmark_symbol: resolvedBenchmark } : {}),
        ...(resolvedBase ? { base_symbol: resolvedBase } : {}),
      };
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/compare-preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        ...(signal ? { signal } : {}),
      });
      const data = await parseJsonResponse(res, '刷新同口径对比看板失败');
      if (!data?.compare_bundle || typeof data.compare_bundle !== 'object') {
        throw new Error('对比数据为空');
      }
      return data.compare_bundle;
    },

    async updateContext(sessionId, { pinnedSkills, asOf, clearAsOf, notifyOnComplete, notifyChannelIds } = {}) {
      const body = {};
      if (Array.isArray(pinnedSkills)) body.pinned_skills = pinnedSkills.map((s) => safeText(s).trim()).filter(Boolean);
      if (clearAsOf) body.clear_as_of = true;
      else if (asOf !== undefined && asOf !== '') body.as_of = safeText(asOf).trim();
      if (notifyOnComplete !== undefined) body.notify_on_complete = Boolean(notifyOnComplete);
      if (Array.isArray(notifyChannelIds)) {
        body.notify_channel_ids = notifyChannelIds.map((id) => safeText(id).trim()).filter(Boolean);
      }
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/context`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      return parseJsonResponse(res, '更新会话上下文配置失败');
    },
  };
}

/**
 * Parse RFC 5987 `filename*=` or plain `filename=` from a Content-Disposition header.
 */
export function parseContentDispositionFilename(headerValue, fallback = 'FinGPT-export') {
  const raw = safeText(headerValue);
  const starMatch = raw.match(/filename\*\s*=\s*(?:UTF-8|utf-8)''([^;\r\n]+)/);
  if (starMatch?.[1]) {
    try {
      return decodeURIComponent(starMatch[1].trim());
    } catch {
      return starMatch[1].trim();
    }
  }
  const quotedMatch = raw.match(/filename\s*=\s*"([^"]+)"/);
  if (quotedMatch?.[1]) return quotedMatch[1].trim();
  const bareMatch = raw.match(/filename\s*=\s*([^;\r\n]+)/);
  if (bareMatch?.[1]) return bareMatch[1].trim();
  return fallback;
}

const KNOWN_US_TICKERS = new Set([
  'AAPL', 'MSFT', 'NVDA', 'TSLA', 'GOOGL', 'GOOG', 'AMZN', 'META', 'TSM', 'BABA',
  'PDD', 'JD', 'BIDU', 'NIO', 'XPEV', 'LI', 'BILI', 'AMD', 'INTC', 'AVGO', 'ASML',
  'JPM', 'SPY', 'QQQ', 'TLT', 'GLD', 'VOO', 'ORCL', 'CRM', 'NFLX', 'DIS', 'KO',
  'PEP', 'COST', 'WMT', 'JNJ', 'LLY', 'NVO', 'UNH', 'GS', 'BAC', 'XOM', 'CVX',
  'BA', 'CAT', 'IBM', 'PLTR', 'ARM', 'MU', 'QCOM', 'TXN', 'ADBE', 'NOW', 'SNOW',
  'UBER', 'SHOP', 'COIN', 'MSTR', 'SMCI', 'DELL', 'CRWD', 'PANW', 'TCEHY', 'NTES',
]);

const STANDALONE_INLINE_TICKER_RE = /^(?:\d{6}\.(?:SH|SZ|BJ)|\d{4,5}\.HK|[A-Z]{1,5}\.US)$/;

function linkifyPlainMarkdownSegment(segment) {
  // Split out existing markdown links/images and raw URLs so we never nest links or corrupt URLs.
  const tokenRe = /(!?\[[^\]]*\]\([^)]*\)|https?:\/\/[^\s)<>]+)/g;
  const parts = segment.split(tokenRe);
  const tickerRe =
    /(?<![A-Za-z0-9_./#-])(\d{6}\.(?:SH|SZ|BJ)|\d{4,5}\.HK|[A-Z]{1,5}\.US|\$[A-Z]{2,5}|(?:[A-Z]{2,5}))(?![A-Za-z0-9_./#])/g;
  return parts
    .map((part, idx) => {
      if (idx % 2 === 1) return part; // Existing link or raw URL
      return part.replace(tickerRe, (full, rawSymbol) => {
        const clean = rawSymbol.startsWith('$') ? rawSymbol.slice(1) : rawSymbol;
        const isCnOrHkOrUsSuffix = STANDALONE_INLINE_TICKER_RE.test(clean);
        const isKnownUs = rawSymbol.startsWith('$')
          ? /^[A-Z]{2,5}$/.test(clean)
          : KNOWN_US_TICKERS.has(clean);
        if (!isCnOrHkOrUsSuffix && !isKnownUs) return full;
        const assetHref = `#/assets?asset=${encodeURIComponent(clean)}&view=overview`;
        return `[${full}](${assetHref})`;
      });
    })
    .join('');
}

/**
 * Auto-link recognized financial tickers (A-share .SH/.SZ/.BJ, .HK, .US, $TICKER, major US tickers,
 * and standalone inline-code suffixed tickers such as `300750.SZ` or `TSLA.US`) to
 * `#/assets?asset=<symbol>&view=overview` while skipping fenced code blocks, multi-token code
 * snippets, existing markdown links, URLs, citations, and common English acronyms.
 */
export function linkifyTickersInMarkdown(markdown) {
  const text = safeText(markdown);
  if (!text) return '';
  const lines = text.split('\n');
  const out = [];
  let inFence = false;
  let fenceChar = '';
  const lineTokenRe = /(!?\[[^\]]*\]\([^)]*\)|https?:\/\/[^\s)<>]+|``[^`]+``|`[^`]+`)/g;

  for (const line of lines) {
    const fenceMatch = line.match(/^\s*(```|~~~)/);
    if (fenceMatch) {
      if (!inFence) {
        inFence = true;
        fenceChar = fenceMatch[1][0];
      } else if (fenceMatch[1][0] === fenceChar) {
        inFence = false;
        fenceChar = '';
      }
      out.push(line);
      continue;
    }
    if (inFence) {
      out.push(line);
      continue;
    }
    const lineParts = line.split(lineTokenRe);
    const transformed = lineParts
      .map((chunk, idx) => {
        if (idx % 2 === 0) return linkifyPlainMarkdownSegment(chunk);
        if (chunk.startsWith('`') && chunk.endsWith('`') && !chunk.startsWith('``')) {
          const inner = chunk.slice(1, -1).trim();
          if (STANDALONE_INLINE_TICKER_RE.test(inner)) {
            return `[${inner}](#/assets?asset=${encodeURIComponent(inner)}&view=overview)`;
          }
        }
        return chunk;
      })
      .join('');
    out.push(transformed);
  }
  return out.join('\n');
}

/**
 * Parse inbound `?symbol=` and `?prompt=` query params from FinGPT hash URLs
 * (e.g. `#/fingpt?symbol=600519.SH` or `#/fingpt?view=ask&prompt=...`).
 */
export function parseInboundFinGPTParams(hash) {
  const raw = safeText(hash);
  const qIndex = raw.indexOf('?');
  if (qIndex < 0) return { symbol: '', prompt: '' };
  const params = new URLSearchParams(raw.slice(qIndex + 1));
  const symbol = safeText(params.get('symbol') || params.get('asset')).trim();
  const prompt = safeText(params.get('prompt') || params.get('q')).trim();
  return { symbol, prompt };
}

/**
 * Safely resolve FinGPT session-workspace relative paths (`artifacts/...`, `uploads/...`,
 * `references/...`) to `/api/research/fingpt-harness/sessions/{sid}/files/{rel_path}`.
 */
export function resolveFinGPTWorkspaceHref(rawHref, sessionId) {
  if (typeof rawHref !== 'string') return undefined;
  const trimmed = rawHref.trim();
  if (!trimmed || /[\u0000-\u001f\u007f]/.test(trimmed)) return undefined;
  if (trimmed.startsWith('#') || trimmed.startsWith('/') || /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) {
    return trimmed;
  }
  const normalized = trimmed.replace(/^\.\//, '');
  if (!sessionId || !/^(?:artifacts|uploads|references)\//.test(normalized)) {
    return undefined;
  }
  if (normalized.includes('\\')) return undefined;
  const segments = normalized.split('/').filter((seg) => seg.length > 0);
  if (!segments.length || segments.some((seg) => seg === '.' || seg === '..')) {
    return undefined;
  }
  const encodedRel = segments.map((seg) => encodeURIComponent(seg)).join('/');
  return `/api/research/fingpt-harness/sessions/${encodeURIComponent(safeText(sessionId))}/files/${encodedRel}`;
}

/**
 * M3 FinGPT Harness API client covering server-side professional exports (DOCX/PDF/ZIP/MD)
 * and cross-module linkages (Knowledge Base, Delivery Center, Report Project handoff,
 * and strictly read-only Automation prefill).
 */
export function createFingptM3Client(apiBase = '/api/research/fingpt-harness', fetcher = globalThis.fetch) {
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  const runFetch = (url, options = {}) => {
    const fn = fetcher || globalThis.fetch;
    if (typeof fn !== 'function') {
      return Promise.reject(new Error('网络请求客户端不可用。'));
    }
    return fn === globalThis.fetch
      ? globalThis.fetch(url, { credentials: 'same-origin', ...options })
      : fn(url, { credentials: 'same-origin', ...options });
  };

  return {
    async exportSession(
      sessionId,
      {
        format,
        scope = 'report',
        turnId,
        title,
        markdown,
        includeCharts = true,
        includeDatahubCsv = true,
        zipFormats,
      },
    ) {
      const body = {
        format,
        scope,
        include_charts: Boolean(includeCharts),
        include_datahub_csv: Boolean(includeDatahubCsv),
        ...(turnId ? { turn_id: turnId } : {}),
        ...(title ? { title } : {}),
        ...(markdown ? { markdown } : {}),
        ...(Array.isArray(zipFormats) && zipFormats.length ? { zip_formats: zipFormats } : {}),
      };
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/export`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        let data = null;
        try {
          data = await res.json();
        } catch {
          data = null;
        }
        const detail = data?.detail || data?.message || data?.error || `导出失败（HTTP ${res.status}）`;
        const err = new Error(typeof detail === 'string' ? detail : `导出失败（HTTP ${res.status}）`);
        err.status = res.status;
        err.payload = data;
        throw err;
      }
      const blob = await res.blob();
      const fallbackExt = format === 'zip' ? 'zip' : format === 'pdf' ? 'pdf' : format === 'docx' ? 'docx' : 'md';
      const filename = parseContentDispositionFilename(
        res.headers?.get?.('content-disposition'),
        `FinGPT-${sessionId}.${fallbackExt}`,
      );
      return {
        blob,
        filename,
        contentType: safeText(res.headers?.get?.('content-type') || ''),
        format: safeText(res.headers?.get?.('x-fingpt-export-format') || format),
        chartsCount: Number(res.headers?.get?.('x-fingpt-export-charts') || 0) || 0,
        sourcesCount: Number(res.headers?.get?.('x-fingpt-export-sources') || 0) || 0,
      };
    },

    async listLinkageTargets() {
      const res = await runFetch(`${base}/linkages/targets`);
      const data = await parseJsonResponse(res, '读取跨模块目标失败');
      return {
        knowledge: {
          enabled: Boolean(data.knowledge?.enabled),
          configured: Boolean(data.knowledge?.configured),
          kbId: safeText(data.knowledge?.kb_id || ''),
          settingsRoute: safeText(data.knowledge?.settings_route || '#/settings/knowledge'),
        },
        deliveryChannels: asArray(data.delivery_channels).map((ch) => ({
          id: safeText(ch.id),
          name: safeText(ch.name || ch.id),
          kind: safeText(ch.kind || ''),
          enabled: ch.enabled !== false,
          ...(typeof ch.configured === 'boolean' ? { configured: ch.configured } : {}),
        })),
        reportProjects: asArray(data.report_projects).map((p) => ({
          id: safeText(p.id),
          title: safeText(p.title || p.name || p.id),
          status: safeText(p.status || ''),
        })),
        automationRoute: safeText(data.automation_route || '#/automations'),
      };
    },

    async saveToKnowledge(sessionId, { scope = 'report', turnId, kbId, title, markdown } = {}) {
      const body = {
        scope,
        ...(turnId ? { turn_id: turnId } : {}),
        ...(kbId ? { kb_id: kbId } : {}),
        ...(title ? { title } : {}),
        ...(markdown ? { markdown } : {}),
      };
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/linkages/save-knowledge`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify(body),
      });
      return parseJsonResponse(res, '保存到知识库失败');
    },

    async sendToDelivery(
      sessionId,
      { channelIds, turnId, title, summary, attachmentFormat = 'none' },
    ) {
      const body = {
        channel_ids: asArray(channelIds).map(String),
        attachment_format: attachmentFormat,
        ...(turnId ? { turn_id: turnId } : {}),
        ...(title ? { title } : {}),
        ...(summary ? { summary } : {}),
      };
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/linkages/send-delivery`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify(body),
      });
      const data = await parseJsonResponse(res, '发送至交付中心失败');
      return {
        ok: Boolean(data.ok),
        results: asArray(data.results).map((r) => ({
          channelId: safeText(r.channel_id),
          channelName: safeText(r.channel_name || r.channel_id),
          kind: safeText(r.kind || ''),
          status: safeText(r.status || ''),
          errorCode: safeText(r.error_code || ''),
        })),
        sentAt: safeText(data.sent_at || ''),
      };
    },

    async handoffToReportProject(
      sessionId,
      { workflowId, turnId, title, markdown, attachWorkspaceCharts = false } = {},
    ) {
      const body = {
        attach_workspace_charts: Boolean(attachWorkspaceCharts),
        ...(workflowId ? { workflow_id: workflowId } : {}),
        ...(turnId ? { turn_id: turnId } : {}),
        ...(title ? { title } : {}),
        ...(markdown ? { markdown } : {}),
      };
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/linkages/handoff-report-project`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify(body),
      });
      return parseJsonResponse(res, '关联到报告项目失败');
    },

    async getAutomationPrefill(sessionId, { turnId, title, prompt, scheduleKind = 'weekly' } = {}) {
      const body = {
        schedule_kind: scheduleKind,
        ...(turnId ? { turn_id: turnId } : {}),
        ...(title ? { title } : {}),
        ...(prompt ? { prompt } : {}),
      };
      const res = await runFetch(`${base}/sessions/${encodeURIComponent(sessionId)}/linkages/automation-prefill`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      return parseJsonResponse(res, '生成定期跟踪预填参数失败');
    },

    steerTurn(sessionId, opts = {}) {
      return steerHarnessTurn(sessionId, { ...opts, apiBase: base, fetcher });
    },

    resumeTurn(sessionId, opts = {}) {
      return resumeHarnessTurn(sessionId, { ...opts, apiBase: base, fetcher });
    },

    resumeStream(sessionId, opts = {}) {
      return connectResumableHarnessStream(sessionId, { ...opts, apiBase: base, fetcher });
    },

    startCrossReviewStream(sessionId, opts = {}) {
      return startCrossReviewStream(sessionId, { ...opts, apiBase: base, fetcher });
    },

    rerunBranch(sessionId, branchId, opts = {}) {
      return rerunBranch(sessionId, branchId, { ...opts, apiBase: base, fetcher });
    },

    startTurnStream(sessionId, opts = {}) {
      return startTurnStream(sessionId, { ...opts, apiBase: base, fetcher });
    },
  };
}

const TERMINAL_SSE_EVENTS = new Set(['done', 'turn_end', 'cancelled', 'error']);

/**
 * Parse complete SSE event frames from a rolling text buffer.
 * Returns `{ events, remainder }`.
 */
export function parseSseFrames(buffer) {
  const normalized = safeText(buffer).replace(/\r\n/g, '\n');
  const blocks = normalized.split('\n\n');
  const remainder = blocks.pop() ?? '';
  const events = [];
  for (const block of blocks) {
    if (!block.trim()) continue;
    let eventType = 'message';
    let idStr = '';
    const dataLines = [];
    for (const line of block.split('\n')) {
      if (!line || line.startsWith(':')) continue;
      const colonIdx = line.indexOf(':');
      const field = colonIdx >= 0 ? line.slice(0, colonIdx).trim() : line.trim();
      const val = colonIdx >= 0 ? line.slice(colonIdx + 1).replace(/^ /, '') : '';
      if (field === 'event') eventType = val || 'message';
      else if (field === 'id') idStr = val;
      else if (field === 'data') dataLines.push(val);
    }
    if (!dataLines.length) continue;
    const rawData = dataLines.join('\n');
    let payload;
    try {
      payload = JSON.parse(rawData);
    } catch {
      payload = { text: rawData };
    }
    const seqCandidate = Number(payload?.seq ?? idStr);
    const seq = Number.isFinite(seqCandidate) && seqCandidate > 0 ? Math.trunc(seqCandidate) : 0;
    events.push({ eventType, payload, seq });
  }
  return { events, remainder };
}

async function consumeSseResponse(res, { lastSeq, onEvent, signal }) {
  let currentSeq = Number(lastSeq) || 0;
  let terminalEvent = null;

  const dispatchFrame = (frame) => {
    if (frame.seq > 0 && frame.seq <= currentSeq) return;
    if (frame.seq > currentSeq) currentSeq = frame.seq;
    onEvent?.(frame.eventType, frame.payload, frame.seq);
    if (TERMINAL_SSE_EVENTS.has(frame.eventType)) {
      terminalEvent = { eventType: frame.eventType, payload: frame.payload, lastSeq: currentSeq };
    }
  };

  if (res.body && typeof res.body.getReader === 'function') {
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
      while (true) {
        if (signal?.aborted) break;
        const { value, done } = await reader.read();
        if (done) break;
        buffer += typeof value === 'string' ? value : decoder.decode(value, { stream: true });
        const parsed = parseSseFrames(buffer);
        buffer = parsed.remainder;
        for (const frame of parsed.events) dispatchFrame(frame);
        if (terminalEvent) break;
      }
      if (!signal?.aborted) {
        buffer += decoder.decode();
        if (buffer.trim()) {
          const tail = parseSseFrames(`${buffer}\n\n`);
          for (const frame of tail.events) dispatchFrame(frame);
        }
      }
    } finally {
      try {
        await reader.cancel();
      } catch {
        // Ignore reader cleanup errors on already-closed streams
      }
    }
  } else if (typeof res.text === 'function') {
    const rawText = await res.text();
    const parsed = parseSseFrames(`${rawText}\n\n`);
    for (const frame of parsed.events) dispatchFrame(frame);
  }

  return { lastSeq: currentSeq, terminalEvent };
}

/**
 * Connect to `GET /api/research/fingpt-harness/sessions/{sid}/stream?after_seq=<N>`
 * with automatic exponential-backoff reconnect & sequence deduplication.
 */
export function connectResumableHarnessStream(
  sessionId,
  {
    afterSeq = 0,
    turnId = '',
    apiBase = '/api/research/fingpt-harness',
    fetcher = globalThis.fetch,
    onEvent = () => {},
    onDone = () => {},
    onError = () => {},
    maxRetries = 4,
    retryDelayMs = 800,
    signal: externalSignal,
  } = {},
) {
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  let lastSeq = Math.max(0, Number(afterSeq) || 0);
  let closed = false;
  let retryTimer = null;
  let activeController = null;

  const invokeFetch = (url, options = {}) => {
    const fn = fetcher || globalThis.fetch;
    if (typeof fn !== 'function') {
      return Promise.reject(new Error('网络请求客户端不可用。'));
    }
    return fn === globalThis.fetch
      ? globalThis.fetch(url, { credentials: 'same-origin', ...options })
      : fn(url, { credentials: 'same-origin', ...options });
  };

  const close = () => {
    closed = true;
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    activeController?.abort();
    activeController = null;
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      closed = true;
      return { close, getLastSeq: () => lastSeq };
    }
    externalSignal.addEventListener('abort', close, { once: true });
  }

  const runLoop = async (attempt = 0) => {
    if (closed) return;
    activeController = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const params = new URLSearchParams();
    params.set('after_seq', String(lastSeq));
    if (turnId) params.set('turn_id', safeText(turnId));
    const url = `${base}/sessions/${encodeURIComponent(sessionId)}/stream?${params.toString()}`;

    try {
      const res = await invokeFetch(url, {
        method: 'GET',
        headers: { Accept: 'text/event-stream' },
        ...(activeController ? { signal: activeController.signal } : {}),
      });
      if (!res.ok) {
        const err = new Error(`恢复流式会话失败（HTTP ${res.status}）`);
        err.status = res.status;
        if (res.status === 401 || res.status === 403 || res.status === 404) {
          closed = true;
          onError(err);
          return;
        }
        throw err;
      }

      const result = await consumeSseResponse(res, {
        lastSeq,
        onEvent,
        signal: activeController?.signal,
      });
      lastSeq = result.lastSeq;

      if (closed) return;
      if (result.terminalEvent) {
        closed = true;
        onDone(result.terminalEvent);
        return;
      }
      // Stream closed prematurely without a terminal event -> reconnect from lastSeq
      if (attempt < maxRetries) {
        const delay = Math.max(0, retryDelayMs * (attempt + 1));
        retryTimer = setTimeout(() => {
          retryTimer = null;
          void runLoop(attempt + 1);
        }, delay);
        return;
      }
      onDone({ eventType: 'done', payload: {}, lastSeq });
    } catch (err) {
      if (closed || (err instanceof Error && err.name === 'AbortError')) return;
      if (attempt < maxRetries) {
        const delay = Math.max(0, retryDelayMs * (attempt + 1));
        retryTimer = setTimeout(() => {
          retryTimer = null;
          void runLoop(attempt + 1);
        }, delay);
        return;
      }
      closed = true;
      onError(err);
    }
  };

  void runLoop(0);
  return { close, getLastSeq: () => lastSeq };
}

/**
 * Send a mid-run steering instruction (`POST /api/research/fingpt-harness/sessions/{sid}/steer`)
 * and consume the returned SSE continuation stream (auto-resuming via `/stream?after_seq=` on drop).
 */
export async function steerHarnessTurn(
  sessionId,
  {
    instruction,
    mode,
    harnessId,
    model,
    reasoningEffort,
    asOf,
    selectedSkills,
    focusSelection,
    focusSelections,
    inlineTokens,
    selectedInputFiles,
    apiBase = '/api/research/fingpt-harness',
    fetcher = globalThis.fetch,
    onEvent = () => {},
    onDone = () => {},
    signal,
  } = {},
) {
  const cleanInstruction = safeText(instruction).trim();
  if (!cleanInstruction) {
    throw new Error('请输入纠偏或补充要求。');
  }
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  const fn = fetcher || globalThis.fetch;
  if (typeof fn !== 'function') {
    throw new Error('网络请求客户端不可用。');
  }
  const normalizeFocus = (raw) =>
    raw && typeof raw === 'object' && safeText(raw.text).trim()
      ? {
          text: safeText(raw.text).trim().slice(0, 8000),
          ...(raw.note && safeText(raw.note).trim() ? { note: safeText(raw.note).trim().slice(0, 2000) } : {}),
          ...(raw.heading ? { heading: safeText(raw.heading).trim() } : {}),
          ...(raw.turnId || raw.turn_id ? { turn_id: safeText(raw.turnId || raw.turn_id).trim() } : {}),
        }
      : null;
  const focusListPayload = Array.isArray(focusSelections)
    ? focusSelections.map(normalizeFocus).filter(Boolean).slice(0, 12)
    : [];
  const focusPayload = normalizeFocus(focusSelection) || focusListPayload[0] || undefined;
  const inlineTokensPayload = Array.isArray(inlineTokens) && inlineTokens.length
    ? inlineTokens.slice(0, 120)
    : undefined;
  const body = {
    instruction: cleanInstruction,
    ...(mode ? { mode } : {}),
    ...(harnessId ? { harness_id: harnessId } : {}),
    ...(model ? { model } : {}),
    ...(reasoningEffort ? { reasoning_effort: reasoningEffort } : {}),
    ...(asOf ? { as_of: asOf } : {}),
    ...(Array.isArray(selectedSkills) && selectedSkills.length ? { selected_skills: selectedSkills } : {}),
    ...(focusPayload ? { focus_selection: focusPayload } : {}),
    ...(focusListPayload.length ? { focus_selections: focusListPayload } : {}),
    ...(inlineTokensPayload ? { inline_tokens: inlineTokensPayload } : {}),
    ...(Array.isArray(selectedInputFiles) ? { selected_input_files: selectedInputFiles } : {}),
  };
  const opts = {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-Research-User-Action': '?1',
    },
    body: JSON.stringify(body),
    ...(signal ? { signal } : {}),
  };
  const url = `${base}/sessions/${encodeURIComponent(sessionId)}/steer`;
  const res = fn === globalThis.fetch ? await globalThis.fetch(url, opts) : await fn(url, opts);

  if (!res.ok) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    const detail = data?.detail || data?.message || data?.error || `纠偏请求失败（HTTP ${res.status}）`;
    const err = new Error(typeof detail === 'string' ? detail : `纠偏请求失败（HTTP ${res.status}）`);
    err.status = res.status;
    err.payload = data;
    throw err;
  }

  const contentType = safeText(res.headers?.get?.('content-type') || '').toLowerCase();
  if (contentType.includes('application/json') && typeof res.json === 'function') {
    const data = await res.json();
    const seq = Number(data?.last_event_seq ?? data?.seq ?? 0) || 0;
    onDone({ eventType: 'done', payload: data || {}, lastSeq: seq });
    return { lastSeq: seq, status: safeText(data?.status || 'completed') };
  }

  const result = await consumeSseResponse(res, { lastSeq: 0, onEvent, signal });
  if (result.terminalEvent || signal?.aborted) {
    if (result.terminalEvent) onDone(result.terminalEvent);
    return {
      lastSeq: result.lastSeq,
      status: safeText(result.terminalEvent?.payload?.status || result.terminalEvent?.eventType || 'completed'),
    };
  }

  // If the steer SSE stream dropped before terminal event, resume via GET /stream?after_seq=
  return new Promise((resolve, reject) => {
    connectResumableHarnessStream(sessionId, {
      afterSeq: result.lastSeq,
      apiBase: base,
      fetcher: fn,
      onEvent,
      onDone: (finalEvt) => {
        onDone(finalEvt);
        resolve({
          lastSeq: finalEvt?.lastSeq ?? result.lastSeq,
          status: safeText(finalEvt?.payload?.status || finalEvt?.eventType || 'completed'),
        });
      },
      onError: (err) => reject(err),
      signal,
    });
  });
}

/**
 * Resume an interrupted/failed external-harness session from its latest checkpoint
 * (`POST /api/research/fingpt-harness/sessions/{sid}/resume`), optionally switching
 * harness/model/effort, and consume the SSE continuation stream.
 */
export async function resumeHarnessTurn(
  sessionId,
  {
    harnessId,
    model,
    reasoningEffort,
    mode,
    instruction,
    selectedSkills,
    apiBase = '/api/research/fingpt-harness',
    fetcher = globalThis.fetch,
    onEvent = () => {},
    onDone = () => {},
    signal,
  } = {},
) {
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  const fn = fetcher || globalThis.fetch;
  if (typeof fn !== 'function') {
    throw new Error('网络请求客户端不可用。');
  }
  const cleanInstruction = safeText(instruction).trim();
  const body = {
    ...(harnessId ? { harness_id: harnessId } : {}),
    ...(model ? { model } : {}),
    ...(reasoningEffort ? { reasoning_effort: reasoningEffort } : {}),
    ...(mode ? { mode } : {}),
    ...(cleanInstruction ? { instruction: cleanInstruction.slice(0, 4000) } : {}),
    ...(Array.isArray(selectedSkills) && selectedSkills.length ? { selected_skills: selectedSkills } : {}),
  };
  const opts = {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-Research-User-Action': '?1',
    },
    body: JSON.stringify(body),
    ...(signal ? { signal } : {}),
  };
  const url = `${base}/sessions/${encodeURIComponent(sessionId)}/resume`;
  const res = fn === globalThis.fetch ? await globalThis.fetch(url, opts) : await fn(url, opts);

  if (!res.ok) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    const detail = data?.detail || data?.message || data?.error || `断点续跑请求失败（HTTP ${res.status}）`;
    const err = new Error(typeof detail === 'string' ? detail : `断点续跑请求失败（HTTP ${res.status}）`);
    err.status = res.status;
    err.payload = data;
    throw err;
  }

  const contentType = safeText(res.headers?.get?.('content-type') || '').toLowerCase();
  if (contentType.includes('application/json') && typeof res.json === 'function') {
    const data = await res.json();
    const seq = Number(data?.last_event_seq ?? data?.seq ?? 0) || 0;
    onDone({ eventType: 'done', payload: data || {}, lastSeq: seq });
    return { lastSeq: seq, status: safeText(data?.status || 'completed') };
  }

  const result = await consumeSseResponse(res, { lastSeq: 0, onEvent, signal });
  if (result.terminalEvent || signal?.aborted) {
    if (result.terminalEvent) onDone(result.terminalEvent);
    return {
      lastSeq: result.lastSeq,
      status: safeText(result.terminalEvent?.payload?.status || result.terminalEvent?.eventType || 'completed'),
    };
  }

  return new Promise((resolve, reject) => {
    connectResumableHarnessStream(sessionId, {
      afterSeq: result.lastSeq,
      apiBase: base,
      fetcher: fn,
      onEvent,
      onDone: (finalEvt) => {
        onDone(finalEvt);
        resolve({
          lastSeq: finalEvt?.lastSeq ?? result.lastSeq,
          status: safeText(finalEvt?.payload?.status || finalEvt?.eventType || 'completed'),
        });
      },
      onError: (err) => reject(err),
      signal,
    });
  });
}

/**
 * Start a one-click Cross-Review / Red-Team SSE run
 * (`POST /api/research/fingpt-harness/sessions/{sid}/cross-review`).
 * Appends an independent `cross_review` turn without mutating the target turn.
 */
export async function startCrossReviewStream(
  sessionId,
  {
    targetTurnId,
    reviewerHarnessId,
    reviewerModel,
    reviewerReasoningEffort,
    perspective = 'comprehensive',
    instructions,
    apiBase = '/api/research/fingpt-harness',
    fetcher = globalThis.fetch,
    onEvent = () => {},
    onDone = () => {},
    signal,
  } = {},
) {
  const cleanReviewerId = safeText(reviewerHarnessId).trim();
  if (!cleanReviewerId) {
    throw new Error('请选择一个已就绪的外置复核底座。');
  }
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  const fn = fetcher || globalThis.fetch;
  if (typeof fn !== 'function') {
    throw new Error('网络请求客户端不可用。');
  }
  const validPerspective = ['data_audit', 'red_team', 'comprehensive'].includes(safeText(perspective).trim())
    ? safeText(perspective).trim()
    : 'comprehensive';
  const cleanTargetTurnId = safeText(targetTurnId).trim();
  const cleanModel = safeText(reviewerModel).trim();
  const cleanEffort = safeText(reviewerReasoningEffort).trim();
  const cleanInstructions = safeText(instructions).trim();
  const body = {
    reviewer_harness_id: cleanReviewerId,
    perspective: validPerspective,
    ...(cleanTargetTurnId ? { target_turn_id: cleanTargetTurnId } : {}),
    ...(cleanModel ? { reviewer_model: cleanModel } : {}),
    ...(cleanEffort ? { reviewer_reasoning_effort: cleanEffort } : {}),
    ...(cleanInstructions ? { instructions: cleanInstructions.slice(0, 4000) } : {}),
  };
  const opts = {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-Research-User-Action': '?1',
    },
    body: JSON.stringify(body),
    ...(signal ? { signal } : {}),
  };
  const url = `${base}/sessions/${encodeURIComponent(sessionId)}/cross-review`;
  const res = fn === globalThis.fetch ? await globalThis.fetch(url, opts) : await fn(url, opts);

  if (!res.ok) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    const detail = data?.detail || data?.message || data?.error || `交叉复核请求失败（HTTP ${res.status}）`;
    const err = new Error(typeof detail === 'string' ? detail : `交叉复核请求失败（HTTP ${res.status}）`);
    err.status = res.status;
    err.payload = data;
    throw err;
  }

  const contentType = safeText(res.headers?.get?.('content-type') || '').toLowerCase();
  if (contentType.includes('application/json') && typeof res.json === 'function') {
    const data = await res.json();
    const seq = Number(data?.last_event_seq ?? data?.seq ?? 0) || 0;
    onDone({ eventType: 'done', payload: data || {}, lastSeq: seq });
    return { lastSeq: seq, status: safeText(data?.status || 'completed') };
  }

  const result = await consumeSseResponse(res, { lastSeq: 0, onEvent, signal });
  if (result.terminalEvent || signal?.aborted) {
    if (result.terminalEvent) onDone(result.terminalEvent);
    return {
      lastSeq: result.lastSeq,
      status: safeText(result.terminalEvent?.payload?.status || result.terminalEvent?.eventType || 'completed'),
    };
  }

  return new Promise((resolve, reject) => {
    connectResumableHarnessStream(sessionId, {
      afterSeq: result.lastSeq,
      apiBase: base,
      fetcher: fn,
      onEvent,
      onDone: (finalEvt) => {
        onDone(finalEvt);
        resolve({
          lastSeq: finalEvt?.lastSeq ?? result.lastSeq,
          status: safeText(finalEvt?.payload?.status || finalEvt?.eventType || 'completed'),
        });
      },
      onError: (err) => reject(err),
      signal,
    });
  });
}

/**
 * Rerun a single chapter/worker subagent branch and optionally refresh lead synthesis
 * (`POST /api/research/fingpt-harness/sessions/{sid}/branches/{branch_id}/rerun`).
 */
export async function rerunBranch(
  sessionId,
  branchId,
  {
    turnId,
    instruction,
    refreshSynthesis = true,
    apiBase = '/api/research/fingpt-harness',
    fetcher = globalThis.fetch,
    onEvent = () => {},
    onDone = () => {},
    signal,
  } = {},
) {
  const cleanSessionId = safeText(sessionId).trim();
  const cleanBranchId = safeText(branchId).trim();
  if (!cleanSessionId) {
    throw new Error('缺少目标研究会话 ID。');
  }
  if (!cleanBranchId) {
    throw new Error('缺少要重跑的章节分支 ID。');
  }
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  const fn = fetcher || globalThis.fetch;
  if (typeof fn !== 'function') {
    throw new Error('网络请求客户端不可用。');
  }
  const cleanTurnId = safeText(turnId).trim();
  const cleanInstruction = safeText(instruction).trim();
  const body = {
    ...(cleanTurnId ? { turn_id: cleanTurnId } : {}),
    ...(cleanInstruction ? { instruction: cleanInstruction.slice(0, 4000) } : {}),
    refresh_synthesis: refreshSynthesis !== false,
  };
  const opts = {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-Research-User-Action': '?1',
    },
    body: JSON.stringify(body),
    ...(signal ? { signal } : {}),
  };
  const url = `${base}/sessions/${encodeURIComponent(cleanSessionId)}/branches/${encodeURIComponent(cleanBranchId)}/rerun`;
  const res = fn === globalThis.fetch ? await globalThis.fetch(url, opts) : await fn(url, opts);

  if (!res.ok) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    const detail =
      data?.error?.message || data?.detail || data?.message || data?.error || `单章重跑请求失败（HTTP ${res.status}）`;
    const err = new Error(typeof detail === 'string' ? detail : `单章重跑请求失败（HTTP ${res.status}）`);
    err.status = res.status;
    err.payload = data;
    throw err;
  }

  const contentType = safeText(res.headers?.get?.('content-type') || '').toLowerCase();
  if (contentType.includes('application/json') && typeof res.json === 'function') {
    const data = await res.json();
    const seq = Number(data?.last_event_seq ?? data?.seq ?? 0) || 0;
    onDone({ eventType: 'done', payload: data || {}, lastSeq: seq });
    return { lastSeq: seq, status: safeText(data?.status || 'completed') };
  }

  const result = await consumeSseResponse(res, { lastSeq: 0, onEvent, signal });
  if (result.terminalEvent || signal?.aborted) {
    if (result.terminalEvent) onDone(result.terminalEvent);
    return {
      lastSeq: result.lastSeq,
      status: safeText(result.terminalEvent?.payload?.status || result.terminalEvent?.eventType || 'completed'),
    };
  }

  return new Promise((resolve, reject) => {
    connectResumableHarnessStream(cleanSessionId, {
      afterSeq: result.lastSeq,
      turnId: cleanTurnId,
      apiBase: base,
      fetcher: fn,
      onEvent,
      onDone: (finalEvt) => {
        onDone(finalEvt);
        resolve({
          lastSeq: finalEvt?.lastSeq ?? result.lastSeq,
          status: safeText(finalEvt?.payload?.status || finalEvt?.eventType || 'completed'),
        });
      },
      onError: (err) => reject(err),
      signal,
    });
  });
}

export function normalizeConfirmedOutlinePayload(confirmedOutline) {
  const rawOutline = confirmedOutline && typeof confirmedOutline === 'object' ? confirmedOutline : null;
  if (!rawOutline) return undefined;
  const outlineChapters = Array.isArray(rawOutline.chapters)
    ? rawOutline.chapters.map((c) => safeText(c).trim()).filter(Boolean).slice(0, 12)
    : [];
  if (!outlineChapters.length) return undefined;
  const rawOutlineSpecs = Array.isArray(rawOutline.chapterSpecs ?? rawOutline.chapter_specs)
    ? (rawOutline.chapterSpecs ?? rawOutline.chapter_specs)
        .map((sp) => {
          if (!sp || typeof sp !== 'object') return null;
          const title = safeText(sp.title).trim().slice(0, 240);
          if (!title) return null;
          const deliverables = Array.isArray(sp.deliverables)
            ? Array.from(new Set(sp.deliverables.map((d) => safeText(d).trim().toLowerCase()).filter((d) => ['xlsx', 'chart', 'memo'].includes(d))))
            : [];
          const skillId = safeText(sp.skillId ?? sp.skill_id).trim().slice(0, 120);
          const skillName = safeText(sp.skillName ?? sp.skill_name).trim().slice(0, 120);
          const subtasks = Array.isArray(sp.subtasks)
            ? Array.from(
                new Set(
                  sp.subtasks
                    .map((s) => safeText(s).replace(/[\r\n]+/g, ' ').trim().slice(0, 240))
                    .filter(Boolean),
                ),
              ).slice(0, 12)
            : [];
          if (!deliverables.length && !skillId && !subtasks.length) return null;
          return {
            title,
            ...(deliverables.length ? { deliverables } : {}),
            ...(skillId ? { skill_id: skillId } : {}),
            ...(skillName ? { skill_name: skillName } : {}),
            ...(subtasks.length ? { subtasks } : {}),
          };
        })
        .filter(Boolean)
        .slice(0, 12)
    : [];
  return {
    chapters: outlineChapters,
    ...(safeText(rawOutline.supplementNote ?? rawOutline.supplement_note).trim()
      ? { supplement_note: safeText(rawOutline.supplementNote ?? rawOutline.supplement_note).trim().slice(0, 4000) }
      : {}),
    ...(safeText(rawOutline.sourceTurnId ?? rawOutline.source_turn_id).trim()
      ? { source_turn_id: safeText(rawOutline.sourceTurnId ?? rawOutline.source_turn_id).trim().slice(0, 120) }
      : {}),
    ...(rawOutlineSpecs.length ? { chapter_specs: rawOutlineSpecs } : {}),
  };
}

/**
 * Submit a FinGPT external-harness turn (`POST /api/research/fingpt-harness/sessions/{sid}/turns`),
 * supporting Agent-mode explicit multi-harness `collaboration` opt-in payload.
 */
export async function startTurnStream(
  sessionId,
  {
    prompt,
    harnessId,
    model,
    reasoningEffort,
    mode = 'quick',
    deepResearch,
    planFirst = false,
    compareMode = false,
    compareOptions,
    confirmedOutline,
    asOf,
    selectedSkills,
    pinnedSkills,
    referencedTickers,
    referencedMaterials,
    inlineTokens,
    focusSelection,
    attachments,
    collaboration,
    apiBase = '/api/research/fingpt-harness',
    fetcher = globalThis.fetch,
    onEvent = () => {},
    onDone = () => {},
    signal,
  } = {},
) {
  const cleanPrompt = safeText(prompt).trim();
  if (!cleanPrompt) {
    throw new Error('请输入研究问题。');
  }
  const base = safeText(apiBase || '/api/research/fingpt-harness').replace(/\/+$/, '');
  const fn = fetcher || globalThis.fetch;
  if (typeof fn !== 'function') {
    throw new Error('网络请求客户端不可用。');
  }
  const focusPayload =
    focusSelection && typeof focusSelection === 'object' && safeText(focusSelection.text).trim()
      ? {
          text: safeText(focusSelection.text).trim().slice(0, 8000),
          ...(focusSelection.heading ? { heading: safeText(focusSelection.heading).trim() } : {}),
          ...(focusSelection.turnId || focusSelection.turn_id
            ? { turn_id: safeText(focusSelection.turnId || focusSelection.turn_id).trim() }
            : {}),
        }
      : undefined;
  const normalizedCollab = normalizeCollaborationPayload(collaboration);
  const confirmedOutlinePayload = normalizeConfirmedOutlinePayload(confirmedOutline);
  const body = {
    prompt: cleanPrompt,
    ...(harnessId ? { harness_id: safeText(harnessId).trim() } : {}),
    ...(model ? { model: safeText(model).trim() } : {}),
    ...(reasoningEffort ? { reasoning_effort: safeText(reasoningEffort).trim() } : {}),
    ...(mode ? { mode: safeText(mode).trim() } : {}),
    ...(typeof deepResearch === 'boolean' ? { deep_research: deepResearch } : {}),
    ...(planFirst ? { plan_first: true } : {}),
    ...(compareMode ? { compare_mode: true } : {}),
    ...(compareMode && compareOptions && typeof compareOptions === 'object'
      ? { compare_options: compareOptions }
      : {}),
    ...(confirmedOutlinePayload ? { confirmed_outline: confirmedOutlinePayload } : {}),
    ...(asOf ? { as_of: safeText(asOf).trim() } : {}),
    ...(Array.isArray(selectedSkills) && selectedSkills.length ? { selected_skills: selectedSkills } : {}),
    ...(Array.isArray(pinnedSkills) && pinnedSkills.length ? { pinned_skills: pinnedSkills } : {}),
    ...(Array.isArray(referencedTickers) && referencedTickers.length ? { referenced_tickers: referencedTickers.slice(0, 20) } : {}),
    ...(Array.isArray(referencedMaterials) && referencedMaterials.length ? { referenced_materials: referencedMaterials.slice(0, 20) } : {}),
    ...(Array.isArray(inlineTokens) && inlineTokens.length ? { inline_tokens: inlineTokens.slice(0, 120) } : {}),
    ...(focusPayload ? { focus_selection: focusPayload } : {}),
    ...(Array.isArray(attachments) && attachments.length ? { attachments } : {}),
    ...(normalizedCollab ? { collaboration: normalizedCollab } : {}),
  };
  const opts = {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream, application/json',
      'X-Research-User-Action': '?1',
    },
    body: JSON.stringify(body),
    ...(signal ? { signal } : {}),
  };
  const url = `${base}/sessions/${encodeURIComponent(sessionId)}/turns`;
  const res = fn === globalThis.fetch ? await globalThis.fetch(url, opts) : await fn(url, opts);

  if (!res.ok) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    const detail = data?.detail || data?.message || data?.error || `发送研究请求失败（HTTP ${res.status}）`;
    const err = new Error(typeof detail === 'string' ? detail : `发送研究请求失败（HTTP ${res.status}）`);
    err.status = res.status;
    err.payload = data;
    throw err;
  }

  const contentType = safeText(res.headers?.get?.('content-type') || '').toLowerCase();
  if (contentType.includes('application/json') && typeof res.json === 'function') {
    const data = await res.json();
    const seq = Number(data?.last_event_seq ?? data?.seq ?? 0) || 0;
    onDone({ eventType: 'done', payload: data || {}, lastSeq: seq });
    return { lastSeq: seq, status: safeText(data?.status || 'running'), session: data?.session || data };
  }

  const result = await consumeSseResponse(res, { lastSeq: 0, onEvent, signal });
  if (result.terminalEvent || signal?.aborted) {
    if (result.terminalEvent) onDone(result.terminalEvent);
    return {
      lastSeq: result.lastSeq,
      status: safeText(result.terminalEvent?.payload?.status || result.terminalEvent?.eventType || 'completed'),
    };
  }

  return new Promise((resolve, reject) => {
    connectResumableHarnessStream(sessionId, {
      afterSeq: result.lastSeq,
      apiBase: base,
      fetcher: fn,
      onEvent,
      onDone: (finalEvt) => {
        onDone(finalEvt);
        resolve({
          lastSeq: finalEvt?.lastSeq ?? result.lastSeq,
          status: safeText(finalEvt?.payload?.status || finalEvt?.eventType || 'completed'),
        });
      },
      onError: (err) => reject(err),
      signal,
    });
  });
}
