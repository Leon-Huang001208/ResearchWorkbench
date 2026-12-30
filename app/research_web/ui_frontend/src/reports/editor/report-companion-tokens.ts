import type {
  InlineTokenPayload,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
} from '../../fingpt-m2-types';
import {
  serializeComposerSegments,
  type ComposerSegment,
} from '../../FinGPTRichComposer';
import type {
  OfficeBootstrapHarness,
  OfficeCompanionStreamRequest,
  OfficeCompanionTurn,
  Revision,
} from '../../report-editor-api';

export type ReportReasoningEffort =
  | 'off'
  | 'none'
  | 'low'
  | 'medium'
  | 'high'
  | 'max'
  | 'ultra'
  | 'persistent';

export interface ReasoningLevelOption {
  id: ReportReasoningEffort;
  label: string;
}

export const REPORT_REASONING_LEVELS: ReadonlyArray<ReasoningLevelOption> = [
  { id: 'low', label: '低' },
  { id: 'medium', label: '中' },
  { id: 'high', label: '高' },
  { id: 'max', label: '极深' },
];

export interface CompanionHarnessOption extends OfficeBootstrapHarness {
  default_model?: string;
  available_models?: string[];
  model_labels?: Record<string, string>;
  model_reasoning_levels?: Record<string, Array<{ id: string; label?: string }>>;
  model_default_reasoning?: Record<string, string>;
  default_reasoning_effort?: string;
  reasoning_levels?: Array<{ id: string; label?: string }>;
}

export interface CompanionTurnV3 extends OfficeCompanionTurn {
  model_override?: string;
  reasoning_effort?: string;
  slash_command?: string;
  inline_tokens?: InlineTokenPayload[];
}

export interface CompanionStreamRequestV3 extends OfficeCompanionStreamRequest {
  model_override?: string;
  reasoning_effort?: ReportReasoningEffort | '';
  referenced_materials?: ReferencedMaterialPayload[];
  referenced_tickers?: ReferencedTickerPayload[];
  selected_skills?: string[];
  slash_command?: string;
}

export interface ReportSlashCommand {
  command: string;
  label: string;
  description: string;
  instructionTemplate: string;
}

export const REPORT_SLASH_COMMANDS: ReadonlyArray<ReportSlashCommand> = [
  {
    command: '/polish',
    label: '/polish',
    description: '按买方机构研报口径润色表达，严格保留全部原始数字',
    instructionTemplate: '请按 /polish 以资深买方投研报告口径润色当前段落，严格保留全部数字与统计期间，并以修订模式呈现。',
  },
  {
    command: '/check',
    label: '/check',
    description: '核对数值、单位、期间与配套底稿一致性并插入疑点批注',
    instructionTemplate: '请按 /check 核对当前文档与配套底稿的数值、单位和期间口径一致性，并对存疑处插入审阅批注。',
  },
  {
    command: '/compliance',
    label: '/compliance',
    description: '检查绝对化承诺用语、风险提示缺口与未替换占位符',
    instructionTemplate: '请按 /compliance 扫描全文合规禁用词、夸大表述、风险提示与残留占位符，并逐条给出批注与修正建议。',
  },
  {
    command: '/rerun',
    label: '/rerun',
    description: '结合选中段落与最新底稿重跑本段并生成红删绿增修订',
    instructionTemplate: '请按 /rerun 结合最新底稿和引用材料重新撰写当前选中段落，并以修订模式标出修改。',
  },
  {
    command: '/summary',
    label: '/summary',
    description: '基于全文核心数据与结论生成精炼执行摘要并插入文首',
    instructionTemplate: '请按 /summary 提炼全文核心观点、关键数据和风险提示，生成可直接插入报告的执行摘要段落。',
  },
];

export interface ReportAutocompleteItem {
  key: string;
  triggerKind: 'mention' | 'skill' | 'slash';
  title: string;
  subtitle?: string;
  badge: string;
  token?: InlineTokenPayload;
  slashCommand?: ReportSlashCommand;
}

export const CURATED_REPORT_SKILLS: ReadonlyArray<{ id: string; name: string; description: string }> = [
  { id: 'buy-side-review', name: '买方审稿', description: '审视研报逻辑链、核心假设与风险提示完整度' },
  { id: 'data-reconciliation', name: '底稿核数', description: '对照 Excel 底稿校验文内数值、增速与单位口径' },
  { id: 'compliance-check', name: '合规质检', description: '排查绝对化用语、不当推荐与披露缺口' },
  { id: 'macro-etf-weekly', name: 'ETF 周报口径', description: '按宽基与行业资金流口径规范周报表达' },
];

const VALID_EFFORTS = new Set<string>([
  'off',
  'none',
  'low',
  'medium',
  'high',
  'max',
  'ultra',
  'persistent',
]);

export function normalizeReasoningEffort(raw?: string | null, fallback: ReportReasoningEffort = 'medium'): ReportReasoningEffort {
  const cleaned = String(raw || '').trim().toLowerCase();
  if (VALID_EFFORTS.has(cleaned)) return cleaned as ReportReasoningEffort;
  return fallback;
}

export function getHarnessModels(harness?: CompanionHarnessOption | null): string[] {
  if (!harness) return [];
  const list: string[] = [];
  const push = (val?: string) => {
    const clean = String(val || '').trim();
    if (clean && clean !== 'default' && !list.includes(clean)) list.push(clean);
  };
  for (const m of harness.available_models || []) push(m);
  push(harness.default_model);
  push(harness.model);
  return list;
}

export function getHarnessReasoningLevels(
  harness?: CompanionHarnessOption | null,
  modelId?: string,
): ReasoningLevelOption[] {
  const raw =
    (modelId && harness?.model_reasoning_levels?.[modelId]) ||
    harness?.reasoning_levels ||
    [];
  const normalized: ReasoningLevelOption[] = [];
  for (const lv of raw) {
    const id = String(lv.id || '').trim().toLowerCase();
    if (!VALID_EFFORTS.has(id)) continue;
    const preset = REPORT_REASONING_LEVELS.find((p) => p.id === id);
    normalized.push({
      id: id as ReportReasoningEffort,
      label: lv.label || preset?.label || id,
    });
  }
  return normalized.length ? normalized : [...REPORT_REASONING_LEVELS];
}

export function getDefaultReasoningForHarness(
  harness?: CompanionHarnessOption | null,
  modelId?: string,
): ReportReasoningEffort {
  const perModel = modelId ? harness?.model_default_reasoning?.[modelId] : '';
  return normalizeReasoningEffort(perModel || harness?.default_reasoning_effort, 'medium');
}

export function filterReportSlashCommands(query: string): ReportAutocompleteItem[] {
  const q = query.trim().toLowerCase();
  return REPORT_SLASH_COMMANDS.filter(
    (cmd) =>
      !q ||
      cmd.command.toLowerCase().includes(q) ||
      cmd.description.toLowerCase().includes(q),
  ).map((cmd) => ({
    key: `slash:${cmd.command}`,
    triggerKind: 'slash',
    title: cmd.label,
    subtitle: cmd.description,
    badge: '命令',
    slashCommand: cmd,
  }));
}

export function buildLocalMentionItems({
  query,
  books,
  artifacts,
  history,
  currentPeriod,
}: {
  query: string;
  books: string[];
  artifacts: string[];
  history: Revision[];
  currentPeriod: string;
}): ReportAutocompleteItem[] {
  const q = query.trim().toLowerCase();
  const items: ReportAutocompleteItem[] = [];
  const seen = new Set<string>();

  for (const name of [...books, ...artifacts]) {
    if (!name || seen.has(name)) continue;
    seen.add(name);
    if (q && !name.toLowerCase().includes(q)) continue;
    const isBook = /\.xlsx?m?$/i.test(name);
    items.push({
      key: `file:${name}`,
      triggerKind: 'mention',
      title: name,
      subtitle: isBook ? '配套底稿' : '本期产物',
      badge: isBook ? '底稿' : '产物',
      token: {
        kind: 'file',
        id: name,
        path: name,
        label: name,
      },
    });
  }

  for (const rev of history.slice(-6).reverse()) {
    const shortSha = rev.sha.slice(0, 7);
    const label = `${currentPeriod || '历史版本'} · ${shortSha}`;
    if (q && !label.toLowerCase().includes(q) && !rev.origin.toLowerCase().includes(q)) continue;
    items.push({
      key: `rev:${rev.sha}`,
      triggerKind: 'mention',
      title: label,
      subtitle: `来源：${rev.origin}`,
      badge: '往期',
      token: {
        kind: 'report',
        id: rev.sha,
        label,
        version: shortSha,
      },
    });
  }

  return items;
}

export async function fetchRemoteMentions(
  api: string,
  query: string,
  signal?: AbortSignal,
): Promise<{
  mentionItems: ReportAutocompleteItem[];
  tickerItems: ReportAutocompleteItem[];
}> {
  const url = `${api}/fingpt-harness/mentions?q=${encodeURIComponent(query)}&limit=8`;
  try {
    const resp = await fetch(url, { credentials: 'same-origin', cache: 'no-store', signal });
    if (!resp.ok) return { mentionItems: [], tickerItems: [] };
    const data = (await resp.json()) as {
      tickers?: Array<{ id?: string; symbol?: string; name?: string; market?: string; assetType?: string; subtitle?: string }>;
      knowledge?: Array<{ id?: string; sourceId?: string; title?: string; version?: string; kbName?: string; subtitle?: string }>;
      reports?: Array<{ id?: string; sourceId?: string; title?: string; version?: string; periodLabel?: string; subtitle?: string }>;
    };

    const mentionItems: ReportAutocompleteItem[] = [];
    for (const kb of data.knowledge || []) {
      const id = String(kb.sourceId || kb.id || '');
      const title = String(kb.title || id);
      if (!id) continue;
      mentionItems.push({
        key: `kb:${id}`,
        triggerKind: 'mention',
        title,
        subtitle: kb.kbName || kb.subtitle || '知识库文档',
        badge: '知识库',
        token: {
          kind: 'knowledge',
          id,
          label: title,
          version: kb.version,
        },
      });
    }
    for (const rep of data.reports || []) {
      const id = String(rep.sourceId || rep.id || '');
      const title = String(rep.title || id);
      if (!id) continue;
      mentionItems.push({
        key: `rep:${id}`,
        triggerKind: 'mention',
        title,
        subtitle: rep.periodLabel || rep.subtitle || '历史研报',
        badge: '研报库',
        token: {
          kind: 'report',
          id,
          label: title,
          version: rep.version,
        },
      });
    }

    const tickerItems: ReportAutocompleteItem[] = [];
    for (const tk of data.tickers || []) {
      const symbol = String(tk.symbol || tk.id || '');
      const name = String(tk.name || symbol);
      if (!symbol) continue;
      tickerItems.push({
        key: `ticker:${symbol}`,
        triggerKind: 'skill',
        title: name,
        subtitle: tk.subtitle || symbol,
        badge: '标的',
        token: {
          kind: 'ticker',
          id: symbol,
          symbol,
          label: name,
          market: tk.market,
          asset_type: tk.assetType,
        },
      });
    }
    return { mentionItems, tickerItems };
  } catch {
    return { mentionItems: [], tickerItems: [] };
  }
}

export async function fetchRemoteSkills(
  api: string,
  query: string,
  signal?: AbortSignal,
): Promise<ReportAutocompleteItem[]> {
  const q = query.trim().toLowerCase();
  const fallback = CURATED_REPORT_SKILLS.filter(
    (s) => !q || s.name.toLowerCase().includes(q) || s.id.toLowerCase().includes(q) || s.description.toLowerCase().includes(q),
  ).map((s): ReportAutocompleteItem => ({
    key: `skill:${s.id}`,
    triggerKind: 'skill',
    title: s.name,
    subtitle: s.description,
    badge: '技能',
    token: { kind: 'skill', id: s.id, label: s.name },
  }));

  try {
    const url = `${api}/fingpt-harness/skills?q=${encodeURIComponent(query)}`;
    const resp = await fetch(url, { credentials: 'same-origin', cache: 'no-store', signal });
    if (!resp.ok) return fallback;
    const data = (await resp.json()) as {
      items?: Array<{ id?: string; name?: string; description?: string; instituteGroupName?: string }>;
    };
    const remote = (data.items || [])
      .slice(0, 10)
      .filter((it) => Boolean(it.id))
      .map((it): ReportAutocompleteItem => ({
        key: `skill:${it.id}`,
        triggerKind: 'skill',
        title: String(it.name || it.id),
        subtitle: String(it.description || it.instituteGroupName || '投研技能'),
        badge: '技能',
        token: { kind: 'skill', id: String(it.id), label: String(it.name || it.id) },
      }));
    return remote.length ? remote : fallback;
  } catch {
    return fallback;
  }
}

export function extractLeadingSlashCommand(text: string): ReportSlashCommand | null {
  const trimmed = text.trim();
  const lower = trimmed.toLowerCase();
  for (const cmd of REPORT_SLASH_COMMANDS) {
    const target = cmd.command.toLowerCase();
    if (lower === target || lower.startsWith(`${target} `)) {
      return cmd;
    }
  }
  return null;
}

export function serializeReportComposerForSend(segments: ComposerSegment[], overrideText?: string): {
  instruction: string;
  slashCommand: string;
  referencedMaterials: ReferencedMaterialPayload[];
  referencedTickers: ReferencedTickerPayload[];
  selectedSkills: string[];
  inlineTokens: InlineTokenPayload[];
} {
  if (typeof overrideText === 'string') {
    const trimmed = overrideText.trim();
    const matchedCmd = extractLeadingSlashCommand(trimmed);
    return {
      instruction:
        matchedCmd && trimmed === matchedCmd.command
          ? matchedCmd.instructionTemplate
          : trimmed,
      slashCommand: matchedCmd?.command || '',
      referencedMaterials: [],
      referencedTickers: [],
      selectedSkills: [],
      inlineTokens: trimmed ? [{ kind: 'text', text: trimmed }] : [],
    };
  }

  const serialized = serializeComposerSegments(segments);
  const rawPrompt = serialized.prompt;
  const planToken = segments.find(
    (seg) => seg.kind === 'plan' && Boolean(seg.id && extractLeadingSlashCommand(seg.id)),
  );
  const tokenCmd = planToken?.id ? extractLeadingSlashCommand(planToken.id) : null;
  const textCmd = extractLeadingSlashCommand(rawPrompt);
  const matchedCmd = tokenCmd || textCmd;
  const instruction = tokenCmd
    ? rawPrompt
      ? `${tokenCmd.command} ${rawPrompt}`
      : tokenCmd.instructionTemplate
    : textCmd && rawPrompt === textCmd.command
      ? textCmd.instructionTemplate
      : rawPrompt;

  return {
    instruction,
    slashCommand: matchedCmd?.command || '',
    referencedMaterials: serialized.referencedMaterials,
    referencedTickers: serialized.referencedTickers,
    selectedSkills: serialized.selectedSkills,
    inlineTokens: serialized.inlineTokens,
  };
}
