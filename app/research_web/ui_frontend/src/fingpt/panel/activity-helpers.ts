import { cleanHarnessDisplayName } from '../../icons';
import type { ResearchStep } from '../../fingpt-m2-types';
import { humanizeSourceParam, SOURCE_TOOL_LABELS } from './source-formatters';

export const ACTIVITY_TOOL_LABELS: Record<string, string> = {
  tool_search: '检索可用工具',
  update_plan: '更新研究计划',
  rwb_datahub_status: '数据中心状态',
  rwb_datahub_browse_domains: '浏览数据域',
  rwb_datahub_describe_tool: '读取接口契约',
  rwb_datahub_catalog: '读取数据目录',
  get_stock_consensus: '一致预期',
  get_stock_risk_metrics: '个股风险指标',
  get_economic_series: '宏观经济序列',
  get_etf_kline: 'ETF K 线',
  get_etf_quote: 'ETF 行情',
  search_fund_info: '基金检索',
  get_fund_nav: '基金净值',
  spawn_research_subagent: '派发子智能体',
  wait_research_subagents: '等待子智能体',
  list_skills: '检索可用技能',
  get_skill_guide: '读取技能指南',
  read_skill_asset: '读取技能资产',
  load_skill: '加载技能',
  exec: '终端命令',
  shell: '终端命令',
  bash: '终端命令',
  run_command: '终端命令',
  execute_command: '终端命令',
  read: '读取文件',
  read_file: '读取文件',
  view_file: '读取文件',
  write: '写入文件',
  write_file: '写入文件',
  edit: '编辑文件',
  edit_file: '编辑文件',
  apply_patch: '更新文件',
  web_search: '联网搜索',
  web_fetch: '读取网页',
  search_web: '联网搜索',
};

export function cleanShellSnippet(raw: string): string {
  return raw
    .replace(/^shell\s*[·:：-]?\s*/i, '')
    .replace(/^(?:\/bin\/)?(?:ba|z)?sh\s+-[a-z]*c\s+/i, '')
    .replace(/^["']|["']$/g, '')
    .trim();
}

export function humanizeActivityStep(
  step: ResearchStep,
  visual: { icon: string; verb: string; cleanTitle: string },
): { label: string; isThinking: boolean; noiseKey: string | null } {
  const kind = (step.kind || '').toLowerCase();
  if (kind === 'thinking') {
    const text = (visual.cleanTitle || step.title || '推理思考').trim();
    return { label: text, isThinking: true, noiseKey: null };
  }

  const rawTitle = (visual.cleanTitle || step.title || step.name || '执行步骤').trim();
  // 1. 终端命令：剥离 /bin/bash -lc 包装，裸 exec 标为可合并噪音
  if (visual.icon === 'terminal' || /^(?:exec|shell|bash)(?:\s*[·•:\-]|$)/i.test(rawTitle)) {
    const stripped = cleanShellSnippet(rawTitle);
    if (!stripped || /^(?:exec|shell|bash)$/i.test(stripped)) {
      return { label: '终端命令', isThinking: false, noiseKey: 'exec' };
    }
    return { label: `终端命令 · ${stripped}`, isThinking: false, noiseKey: null };
  }

  // 2. 技能调用
  if (visual.icon === 'bookOpen') {
    return { label: `技能 · ${rawTitle}`, isThinking: false, noiseKey: null };
  }

  // 3. 工具名 + 参数映射（复用 ① 来源审计过的 48+ 中文化字典）
  const splitMatch = rawTitle.match(/^([a-z][a-z0-9_]*)(?:\s*[·•:\-]\s*(.+)|\s*[（(]([^）)]+)[）)])?$/i);
  if (splitMatch) {
    const toolKey = splitMatch[1].toLowerCase();
    const rawParam = (splitMatch[2] || splitMatch[3] || '').trim();
    const mappedTool = SOURCE_TOOL_LABELS[toolKey] || ACTIVITY_TOOL_LABELS[toolKey];
    if (mappedTool) {
      const paramText = rawParam ? humanizeSourceParam(rawParam) : '';
      const isNoise = !paramText && (toolKey === 'tool_search' || toolKey === 'list_skills');
      return {
        label: paramText ? `${mappedTool} · ${paramText}` : mappedTool,
        isThinking: false,
        noiseKey: isNoise ? toolKey : null,
      };
    }
  }

  // 4. 其它步骤（读取/写入/联网/核验）
  if (visual.verb && !rawTitle.startsWith(visual.verb)) {
    if (visual.icon === 'eye' || visual.icon === 'fileEdit' || visual.icon === 'globe') {
      return { label: `${visual.verb} · ${rawTitle}`, isThinking: false, noiseKey: null };
    }
  }
  return { label: rawTitle, isThinking: false, noiseKey: null };
}

const ACTIVITY_PROBE_NOISE_TOOLS = new Set([
  'tool_search',
  'list_skills',
  'rwb_datahub_browse_domains',
  'rwb_datahub_describe_tool',
  'rwb_datahub_catalog',
  'rwb_datahub_status',
  'get_database_schema',
  'glob',
  'grep',
  'ls',
  'list_dir',
  'find',
]);

const ACTIVITY_PROBE_RETRY_REASON_RE =
  /no such file|enoent|file not found|does not exist|not found|command not found|retrying|retry|timeout|timed out|rate limit|temporarily unavailable|429|502|503|504/i;

function normalizeActivityCapabilityKey(step: ResearchStep): string {
  const unwrapped = unwrapStepDisplay(step);
  const raw = (unwrapped.realToolName || step.name || '').trim().toLowerCase();
  if (!raw) return '';
  if (/^(?:exec|bash|shell|run_command|execute_command)$/.test(raw)) return 'exec';
  if (/^(?:read|read_file|view_file|cat|head)$/.test(raw)) return 'read_file';
  if (/^(?:write|write_file|create_file)$/.test(raw)) return 'write_file';
  if (/^(?:edit|edit_file|multiedit|update_file|apply_patch)$/.test(raw)) return 'edit_file';
  if (/^(?:web_search|search_web)$/.test(raw)) return 'web_search';
  return raw;
}

export function isActivityStepFailed(step: ResearchStep): boolean {
  const s = (step.status || '').toLowerCase();
  return s === 'failed' || s === 'error';
}

export function isActivityStepSucceeded(step: ResearchStep): boolean {
  const s = (step.status || '').toLowerCase();
  return s === 'completed' || s === 'done' || s === 'success';
}

export interface ActivityFailureClassification {
  terminalFailed: Set<ResearchStep>;
  recoveredFailed: Set<ResearchStep>;
  terminalCount: number;
  recoveredCount: number;
}

export function classifyActivityFailures(steps: ResearchStep[]): ActivityFailureClassification {
  const terminalFailed = new Set<ResearchStep>();
  const recoveredFailed = new Set<ResearchStep>();
  if (!steps.length) {
    return { terminalFailed, recoveredFailed, terminalCount: 0, recoveredCount: 0 };
  }

  const lastSucceededByCap = new Map<string, number>();
  const lastSucceededByScope = new Map<string, number>();
  const scopeOf = (st: ResearchStep) => `${st.turnId || ''}::${st.collabBranchId || ''}`;

  for (let i = 0; i < steps.length; i += 1) {
    const st = steps[i];
    if (!isActivityStepSucceeded(st)) continue;
    const scope = scopeOf(st);
    lastSucceededByScope.set(scope, i);
    const cap = normalizeActivityCapabilityKey(st);
    if (cap) {
      lastSucceededByCap.set(`${scope}||${cap}`, i);
    }
  }

  for (let i = 0; i < steps.length; i += 1) {
    const st = steps[i];
    if (!isActivityStepFailed(st)) continue;
    const scope = scopeOf(st);
    const cap = normalizeActivityCapabilityKey(st);
    const laterSameCapIdx = cap ? (lastSucceededByCap.get(`${scope}||${cap}`) ?? -1) : -1;
    const laterAnySuccessIdx = lastSucceededByScope.get(scope) ?? -1;
    const hasLaterProgress = laterAnySuccessIdx > i;
    const reasonAndDetail = `${st.reason || ''} ${st.detail || ''}`;
    const isProbeTool =
      ACTIVITY_PROBE_NOISE_TOOLS.has(cap) ||
      ((cap === 'read_file' || cap === 'exec') &&
        hasLaterProgress &&
        ACTIVITY_PROBE_RETRY_REASON_RE.test(reasonAndDetail));

    if (laterSameCapIdx > i || isProbeTool || (hasLaterProgress && ACTIVITY_PROBE_RETRY_REASON_RE.test(reasonAndDetail))) {
      recoveredFailed.add(st);
    } else {
      terminalFailed.add(st);
    }
  }

  return {
    terminalFailed,
    recoveredFailed,
    terminalCount: terminalFailed.size,
    recoveredCount: recoveredFailed.size,
  };
}

export type ActivityDisplayEntry =
  | { type: 'single'; key: string; step: ResearchStep }
  | { type: 'group'; key: string; label: string; steps: ResearchStep[] };

export function groupActivityEntries(steps: ResearchStep[]): ActivityDisplayEntry[] {
  const out: ActivityDisplayEntry[] = [];
  for (let i = 0; i < steps.length; i += 1) {
    const step = steps[i];
    const visual = classifyStepVisual(step);
    const info = humanizeActivityStep(step, visual);
    const isCompleted = step.status === 'completed' || step.status === 'done';
    const hasPayload = Boolean((step.args && step.args !== '{}') || (step.detail && step.detail.trim()) || step.reason);
    // Skip zero-info bare shell receipts (completed, no command text, no args, no detail, no error)
    if (info.noiseKey === 'exec' && isCompleted && !hasPayload) {
      continue;
    }
    if (info.noiseKey && isCompleted && !hasPayload) {
      const grouped: ResearchStep[] = [step];
      while (i + 1 < steps.length) {
        const next = steps[i + 1];
        const nextVisual = classifyStepVisual(next);
        const nextInfo = humanizeActivityStep(next, nextVisual);
        const nextDone = next.status === 'completed' || next.status === 'done';
        const nextPayload = Boolean((next.args && next.args !== '{}') || (next.detail && next.detail.trim()) || next.reason);
        if (nextInfo.noiseKey === info.noiseKey && nextDone && !nextPayload) {
          grouped.push(next);
          i += 1;
        } else {
          break;
        }
      }
      if (grouped.length >= 2) {
        out.push({
          type: 'group',
          key: `grp-${info.noiseKey}-${grouped[0].callId || grouped[0].seq || i}`,
          label: info.label,
          steps: grouped,
        });
        continue;
      }
    }
    out.push({
      type: 'single',
      key: String(step.callId || step.seq || i),
      step,
    });
  }
  return out;
}

export function compactAgentBadgeLabel(
  agentLabel?: string,
  harnessId?: string,
  collabBranchId?: string,
): { display: string; full: string } {
  const full = cleanHarnessDisplayName(agentLabel || '') || (collabBranchId ? `分支 ${collabBranchId}` : '');
  const idLow = (harnessId || '').trim().toLowerCase();
  let short = '';
  if (idLow === 'builtin-claude' || /claude/i.test(idLow)) short = 'Claude Code';
  else if (idLow === 'builtin-codex' || /codex/i.test(idLow)) short = 'Codex';
  else if (idLow === 'builtin-agy' || /antigravity|\bagy\b/i.test(idLow)) short = 'Antigravity';
  else if (idLow === 'builtin-external-dsh' || /deepseek|\bdsh\b/i.test(idLow)) short = 'DeepSeek Harness';
  else if (idLow === 'builtin-opencode' || /opencode/i.test(idLow)) short = 'OpenCode';
  else if (idLow === 'builtin-openclaw' || /openclaw/i.test(idLow)) short = 'OpenClaw';
  else if (idLow === 'builtin-hermes' || /hermes/i.test(idLow)) short = 'Hermes';
  if (!short && full) {
    const segments = full.split('·').map((seg) => cleanHarnessDisplayName(seg.trim())).filter(Boolean);
    short = segments.length > 1 ? segments[segments.length - 1] : full;
  }
  return { display: short || full, full: full || short };
}

export function parseArgsJson(raw?: string): Record<string, unknown> | null {
  if (!raw || !raw.trim()) return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

export function unwrapStepDisplay(
  step: Pick<ResearchStep, 'kind' | 'name' | 'innerToolName' | 'skillId' | 'skillName' | 'title' | 'args' | 'hint'>,
): { realToolName: string; paramHint: string; skillName: string; displayLabel: string } {
  const argsObj = parseArgsJson(step.args);
  const rawName = (step.name || '').trim();
  const strippedRaw = rawName.replace(/^mcp__[a-z0-9_-]+__/i, '');
  let inner = (step.innerToolName || '').trim();
  if (!inner && /^rwb_datahub_execute_tool$/i.test(strippedRaw) && argsObj) {
    inner = String(argsObj.tool_name || argsObj.tool || argsObj.name || '').trim();
  }
  const realToolName = (inner || strippedRaw).replace(/^mcp__[a-z0-9_-]+__/i, '');
  const skillName = (
    step.skillName ||
    step.skillId ||
    (argsObj ? String(argsObj.skill_name || argsObj.skill_id || '') : '')
  ).trim();

  let paramHint = (step.hint || '').trim();
  if (!paramHint && argsObj) {
    const nestedRaw = argsObj.arguments ?? argsObj.arguments_json ?? argsObj.params;
    const nestedObj =
      nestedRaw && typeof nestedRaw === 'object' && !Array.isArray(nestedRaw)
        ? (nestedRaw as Record<string, unknown>)
        : typeof nestedRaw === 'string'
          ? parseArgsJson(nestedRaw)
          : null;
    const src = nestedObj || argsObj;
    const val =
      src.query ??
      src.keyword ??
      src.asset ??
      src.assets ??
      src.symbol ??
      src.symbols ??
      src.code ??
      src.codes ??
      src.name ??
      src.path ??
      src.file_path ??
      src.dataset ??
      src.series ??
      src.index ??
      src.metric ??
      src.command ??
      '';
    paramHint = Array.isArray(val) ? val.slice(0, 3).map(String).join('、') : String(val || '').trim().slice(0, 72);
  }

  const rawTitle = (step.title || '').trim();
  let displayLabel = rawTitle;
  if (skillName) {
    displayLabel = rawTitle && rawTitle.includes(skillName) ? rawTitle : skillName;
  } else if (
    realToolName &&
    (!rawTitle ||
      rawTitle === rawName ||
      /rwb_datahub_execute_tool|mcp__rwb-datahub__/i.test(rawTitle))
  ) {
    displayLabel = paramHint && paramHint !== realToolName ? `${realToolName} · ${paramHint}` : realToolName;
  }
  return { realToolName, paramHint, skillName, displayLabel: displayLabel || realToolName || '执行步骤' };
}

export function classifyStepVisual(
  step: Pick<ResearchStep, 'kind' | 'name' | 'innerToolName' | 'skillId' | 'skillName' | 'title' | 'args' | 'hint' | 'status' | 'reason'>,
  { legacyAlphaDesk = false }: { legacyAlphaDesk?: boolean } = {},
): { icon: string; verb: string; cleanTitle: string } {
  const kind = (step.kind || '').toLowerCase();
  const unwrapped = unwrapStepDisplay(step);
  const name = unwrapped.realToolName || (step.name || '').trim();
  const title = unwrapped.displayLabel || (step.title || '').trim();
  const combined = `${step.name || ''} ${name} ${title}`.toLowerCase();
  const isRunning = step.status === 'running' || step.status === 'in_progress';
  const isFailed = step.status === 'failed';

  if (kind === 'thinking') {
    return { icon: 'brain', verb: '', cleanTitle: title || '思考过程' };
  }
  if (
    kind === 'skill' ||
    Boolean(unwrapped.skillName) ||
    /^(?:get_skill_guide|read_skill_asset|load_skill|skill)$/i.test(name) ||
    /调用技能|加载技能/.test(title)
  ) {
    const stripped = title.replace(/^(?:已?调用技能|加载研究技能|加载技能)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'bookOpen',
      verb: isRunning ? '正在调用技能' : '调用技能',
      cleanTitle: unwrapped.skillName || stripped || name,
    };
  }
  if (kind === 'review') {
    return { icon: 'shield', verb: '', cleanTitle: title || '证据核验' };
  }
  if (/steered|纠偏/.test(combined)) {
    return { icon: 'refresh', verb: '', cleanTitle: title || '研究方向已纠偏' };
  }
  if (kind === 'command' || /^(exec|bash|shell|run_command|execute_command)$/i.test(name) || /执行命令|\bbash\b|\bexec\b/.test(combined)) {
    const stripped = title.replace(/^执行命令\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'terminal',
      verb: isRunning ? '正在执行' : '执行命令',
      cleanTitle: stripped && !/^exec$/i.test(stripped) ? stripped : name || 'exec',
    };
  }
  if (kind === 'file_read' || /^(read|read_file|view_file|cat|head|grep|glob|ls|list_dir)$/i.test(name) || /\bread\b|读取文件/.test(combined)) {
    const stripped = title.replace(/^(?:已读取|正在读取|读取)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'eye',
      verb: isRunning ? '正在读取' : '已读取',
      cleanTitle: stripped || name,
    };
  }
  if (
    kind === 'file' ||
    kind === 'file_write' ||
    /^(write|edit|multiedit|write_file|edit_file|create_file|update_file|apply_patch)$/i.test(name) ||
    /写入文件|编辑文件|创建文件|修改文件/.test(combined)
  ) {
    const isEdit = /edit|update|patch|修改|编辑/i.test(combined);
    const stripped = title.replace(/^(?:新建|更新|写入文件|编辑文件|创建文件|修改文件)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'fileEdit',
      verb: isEdit ? '编辑文件' : '写入文件',
      cleanTitle: stripped || title || name,
    };
  }
  if (kind === 'web_search' || /web_?search|web_?fetch|联网搜索|tavily|perplexity|search_web/i.test(combined)) {
    const stripped = title.replace(/^联网搜索\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'globe',
      verb: isRunning ? '正在搜索' : '联网搜索',
      cleanTitle: stripped || name,
    };
  }
  if (
    Boolean(SOURCE_TOOL_LABELS[name.toLowerCase()]) ||
    /mcp__rwb-datahub__|rwb_|search_assets|get_stock_|get_index_|get_intel_|get_economic_|get_fund_|get_macro_|get_quant_|get_bond_|get_futures_|get_commodity_|get_industry_|get_option_|get_earnings_|get_global_|search_announcements|search_research_reports|get_financial_news|query_external_dataset|datahub|pit_/i.test(
      combined,
    )
  ) {
    const verb = legacyAlphaDesk
      ? step.reason === '未确认完成'
        ? '结果未确认'
        : isFailed
          ? '检索失败'
          : isRunning
            ? '正在检索'
            : '完成检索'
      : isRunning
        ? '正在查询'
        : isFailed
          ? '查询失败'
          : '查询数据';
    return { icon: 'database', verb, cleanTitle: title || name };
  }
  if (kind === 'step') {
    return { icon: 'terminal', verb: '', cleanTitle: title || name || '执行步骤' };
  }
  const fallbackVerb = legacyAlphaDesk
    ? step.reason === '未确认完成'
      ? '结果未确认'
      : isFailed
        ? '检索失败'
        : isRunning
          ? '正在检索'
          : '完成检索'
    : isRunning
      ? '正在执行'
      : isFailed
        ? '执行失败'
        : '调用工具';
  return { icon: 'hammer', verb: fallbackVerb, cleanTitle: title || name || '执行步骤' };
}
