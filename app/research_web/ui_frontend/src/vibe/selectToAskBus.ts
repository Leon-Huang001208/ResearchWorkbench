/**
 * Vibe-Trading Select-to-Ask — Zero-dependency browser event bus & context serializer.
 *
 * Bridges chart ranges, drawdown windows, portfolio rows, F9 cells, and knowledge graph nodes
 * directly into FinGPT's composer via CustomEvent + bounded module-level buffer so payloads
 * survive hash navigation (`#/fingpt?view=ask`) even when FinGPT mounts asynchronously.
 */

export const SELECT_TO_ASK_EVENT = 'rwb:select-to-ask' as const;
export const SELECT_TO_ASK_FINGPT_HASH = '#/fingpt?view=ask' as const;
export const MAX_SELECT_TO_ASK_PROMPT_LENGTH = 1600;
export const MAX_PENDING_BUFFER_SIZE = 8;
export const DEFAULT_PENDING_TTL_MS = 120_000;

export type SelectToAskSourceModule =
  | 'strategy_studio'
  | 'deep_research'
  | 'portfolio'
  | 'forecast_ledger'
  | 'knowledge_graph'
  | 'asset_f9'
  | 'rsi_backtest'
  | 'today';

export type SelectToAskSelectionKind = 'chart_range' | 'table_row' | 'metric_cell' | 'node';

export type SelectToAskPresetIntent =
  | 'explain_drawdown'
  | 'implied_expectations'
  | 'counter_evidence'
  | 'rule_sensitivity'
  | 'custom';

export interface SelectToAskDateRange {
  start: string;
  end: string;
}

export type SelectToAskMetricValue = string | number | null;

export interface SelectToAskPayload {
  sourceModule: SelectToAskSourceModule;
  selectionKind: SelectToAskSelectionKind;
  label: string;
  symbol?: string;
  dateRange?: SelectToAskDateRange;
  metrics?: Record<string, SelectToAskMetricValue>;
  asOf?: string;
  presetIntent: SelectToAskPresetIntent;
  customQuestion?: string;
}

export interface SelectToAskDetail {
  payload: SelectToAskPayload;
  prompt: string;
  emittedAt: number;
}

export interface EmitSelectToAskOptions {
  navigateToFinGPT?: boolean;
  now?: number;
}

export interface SubscribeSelectToAskOptions {
  consumePending?: boolean;
  now?: number;
}

export interface SelectToAskPresetSpec {
  intent: Exclude<SelectToAskPresetIntent, 'custom'>;
  label: string;
  instruction: string;
}

export const SOURCE_MODULE_LABELS: Record<SelectToAskSourceModule, string> = {
  strategy_studio: '策略工坊',
  deep_research: '深度研究',
  portfolio: '组合管理',
  forecast_ledger: '预测账本',
  knowledge_graph: '知识图谱',
  asset_f9: '个股 F9',
  rsi_backtest: 'RSI 回测',
  today: '今日总览',
};

export const SELECTION_KIND_LABELS: Record<SelectToAskSelectionKind, string> = {
  chart_range: '图表区间',
  table_row: '表格行',
  metric_cell: '指标单元格',
  node: '图谱节点',
};

export const PRESET_INTENT_LABELS: Record<SelectToAskPresetIntent, string> = {
  explain_drawdown: '拆解原因',
  implied_expectations: '隐含预期',
  counter_evidence: '核查反证',
  rule_sensitivity: '敏感性推演',
  custom: '自定义提问',
};

export const PRESET_INTENT_INSTRUCTIONS: Record<SelectToAskPresetIntent, string> = {
  explain_drawdown:
    '请拆解该选区波动或指标变化的核心驱动因素与主要归因，区分基本面、估值与资金/情绪贡献，并标注最需跟踪的验证指标。',
  implied_expectations:
    '请反推当前价格或指标所隐含的市场共识预期，列出兑现该预期所需的业绩或宏观前提，并评估合理性与偏差风险。',
  counter_evidence:
    '请从反面视角核查潜在证伪证据、关键假设漏洞、数据口径偏差或历史失效案例，给出优先核查清单。',
  rule_sensitivity:
    '请对关键参数、阈值与交易规则进行敏感性推演，评估不同情景下对收益、回撤、估值上限或仓位纪律的边际影响。',
  custom: '请基于以上选区上下文给出结构化、有数据依据的研投分析与下一步核查建议。',
};

export const SELECT_TO_ASK_POPOVER_PRESETS: readonly SelectToAskPresetSpec[] = [
  {
    intent: 'explain_drawdown',
    label: PRESET_INTENT_LABELS.explain_drawdown,
    instruction: PRESET_INTENT_INSTRUCTIONS.explain_drawdown,
  },
  {
    intent: 'counter_evidence',
    label: PRESET_INTENT_LABELS.counter_evidence,
    instruction: PRESET_INTENT_INSTRUCTIONS.counter_evidence,
  },
  {
    intent: 'rule_sensitivity',
    label: PRESET_INTENT_LABELS.rule_sensitivity,
    instruction: PRESET_INTENT_INSTRUCTIONS.rule_sensitivity,
  },
] as const;

const CONTROL_AND_BIDI_RE = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u200B-\u200F\u202A-\u202E\u2066-\u2069]/g;
const MAX_METRICS_COUNT = 12;

export function sanitizeInlineText(raw: unknown, maxLength = 240): string {
  if (raw === null || raw === undefined) return '';
  const cleaned = String(raw)
    .replace(CONTROL_AND_BIDI_RE, '')
    .replace(/[\r\n\t]+/g, ' ')
    .replace(/\s{2,}/g, ' ')
    .trim();
  if (!cleaned) return '';
  if (maxLength <= 0) return '';
  if (cleaned.length <= maxLength) return cleaned;
  return `${cleaned.slice(0, Math.max(1, maxLength - 1)).trimEnd()}…`;
}

function formatMetricValue(raw: SelectToAskMetricValue | undefined): string {
  if (raw === null || raw === undefined) return '--';
  if (typeof raw === 'number') {
    if (!Number.isFinite(raw)) return '--';
    return String(raw);
  }
  const text = sanitizeInlineText(raw, 80);
  return text || '--';
}

function clampPromptLength(prompt: string, maxLength = MAX_SELECT_TO_ASK_PROMPT_LENGTH): string {
  if (prompt.length <= maxLength) return prompt;
  return `${prompt.slice(0, Math.max(1, maxLength - 1)).trimEnd()}…`;
}

function cloneNormalizedPayload(payload: SelectToAskPayload): SelectToAskPayload {
  const normalized: SelectToAskPayload = {
    sourceModule: payload.sourceModule,
    selectionKind: payload.selectionKind,
    label: sanitizeInlineText(payload.label, 180) || '当前选区',
    presetIntent: payload.presetIntent,
  };
  const symbol = sanitizeInlineText(payload.symbol, 40);
  if (symbol) normalized.symbol = symbol;
  if (payload.dateRange) {
    const start = sanitizeInlineText(payload.dateRange.start, 32);
    const end = sanitizeInlineText(payload.dateRange.end, 32);
    if (start || end) {
      normalized.dateRange = { start, end };
    }
  }
  const asOf = sanitizeInlineText(payload.asOf, 48);
  if (asOf) normalized.asOf = asOf;
  if (payload.metrics && typeof payload.metrics === 'object') {
    const cleanMetrics: Record<string, SelectToAskMetricValue> = {};
    const entries = Object.entries(payload.metrics).slice(0, MAX_METRICS_COUNT);
    for (const [rawKey, rawVal] of entries) {
      const key = sanitizeInlineText(rawKey, 48);
      if (!key) continue;
      if (typeof rawVal === 'number') {
        cleanMetrics[key] = Number.isFinite(rawVal) ? rawVal : null;
      } else if (rawVal === null || rawVal === undefined) {
        cleanMetrics[key] = null;
      } else {
        cleanMetrics[key] = sanitizeInlineText(rawVal, 80) || null;
      }
    }
    if (Object.keys(cleanMetrics).length > 0) {
      normalized.metrics = cleanMetrics;
    }
  }
  const customQuestion = sanitizeInlineText(payload.customQuestion, 400);
  if (customQuestion) normalized.customQuestion = customQuestion;
  return normalized;
}

/**
 * Pure, deterministic formatter producing a concise, structured Chinese prompt
 * quoting source module, selection kind, symbol, date range, as-of timestamp, and metrics.
 */
export function formatSelectToAskPrompt(payload: SelectToAskPayload): string {
  const safe = cloneNormalizedPayload(payload);
  const moduleLabel = SOURCE_MODULE_LABELS[safe.sourceModule] || sanitizeInlineText(safe.sourceModule, 40) || '工作台';
  const kindLabel = SELECTION_KIND_LABELS[safe.selectionKind] || sanitizeInlineText(safe.selectionKind, 32) || '选区';
  const intentLabel = PRESET_INTENT_LABELS[safe.presetIntent] || PRESET_INTENT_LABELS.custom;

  const lines: string[] = [
    `【划选上下文 · ${moduleLabel} / ${kindLabel}】`,
    `目标：${safe.label}`,
  ];

  if (safe.symbol) {
    lines.push(`标的：${safe.symbol}`);
  }
  if (safe.dateRange) {
    const rangeStr =
      safe.dateRange.start && safe.dateRange.end
        ? `${safe.dateRange.start} 至 ${safe.dateRange.end}`
        : safe.dateRange.start || safe.dateRange.end;
    if (rangeStr) {
      lines.push(`区间：${rangeStr}`);
    }
  }
  if (safe.asOf) {
    lines.push(`截至：${safe.asOf}`);
  }
  if (safe.metrics) {
    const metricEntries = Object.entries(safe.metrics);
    if (metricEntries.length > 0) {
      lines.push('关键指标：');
      for (const [k, v] of metricEntries) {
        lines.push(`- ${k}：${formatMetricValue(v)}`);
      }
    }
  }

  lines.push('');
  lines.push(`【研投提问 · ${intentLabel}】`);

  if (safe.presetIntent === 'custom') {
    lines.push(safe.customQuestion || PRESET_INTENT_INSTRUCTIONS.custom);
  } else {
    const baseInstruction =
      PRESET_INTENT_INSTRUCTIONS[safe.presetIntent] || PRESET_INTENT_INSTRUCTIONS.custom;
    lines.push(baseInstruction);
    if (safe.customQuestion) {
      lines.push(`补充问题：${safe.customQuestion}`);
    }
  }

  return clampPromptLength(lines.join('\n'), MAX_SELECT_TO_ASK_PROMPT_LENGTH);
}

// Bounded module-level buffer so FinGPT reliably receives the latest payload after hash navigation.
const pendingBuffer: SelectToAskDetail[] = [];

function isDetailFresh(detail: SelectToAskDetail, now: number, ttlMs: number): boolean {
  const age = now - detail.emittedAt;
  return age >= 0 && age <= ttlMs;
}

/**
 * Peek at the latest non-expired pending Select-to-Ask payload without consuming it.
 */
export function peekPendingSelectToAsk(
  now = Date.now(),
  ttlMs = DEFAULT_PENDING_TTL_MS,
): SelectToAskDetail | null {
  for (let i = pendingBuffer.length - 1; i >= 0; i -= 1) {
    const item = pendingBuffer[i];
    if (isDetailFresh(item, now, ttlMs)) {
      return item;
    }
  }
  return null;
}

/**
 * Consume the latest non-expired pending Select-to-Ask payload and clear the buffer.
 */
export function consumePendingSelectToAsk(
  now = Date.now(),
  ttlMs = DEFAULT_PENDING_TTL_MS,
): SelectToAskDetail | null {
  const latest = peekPendingSelectToAsk(now, ttlMs);
  pendingBuffer.length = 0;
  return latest;
}

/**
 * Clear all buffered Select-to-Ask payloads (useful for tests or explicit cancellation).
 */
export function clearPendingSelectToAsk(): void {
  pendingBuffer.length = 0;
}

function getBrowserWindow(): Window | undefined {
  return typeof window !== 'undefined' ? window : undefined;
}

function dispatchSelectToAskEvent(win: Window, detail: SelectToAskDetail): void {
  if (typeof win.dispatchEvent !== 'function') return;
  const CustomEventCtor = globalThis.CustomEvent;
  if (typeof CustomEventCtor === 'function') {
    win.dispatchEvent(new CustomEventCtor<SelectToAskDetail>(SELECT_TO_ASK_EVENT, { detail }));
  } else {
    win.dispatchEvent({ type: SELECT_TO_ASK_EVENT, detail } as unknown as Event);
  }
}

/**
 * Emit a typed Select-to-Ask event, buffer it for asynchronous FinGPT mount pickup,
 * and optionally navigate to `#/fingpt?view=ask`.
 */
export function emitSelectToAsk(
  payload: SelectToAskPayload,
  options: EmitSelectToAskOptions = {},
): SelectToAskDetail {
  const normalizedPayload = cloneNormalizedPayload(payload);
  const emittedAt = typeof options.now === 'number' ? options.now : Date.now();
  const detail: SelectToAskDetail = {
    payload: normalizedPayload,
    prompt: formatSelectToAskPrompt(normalizedPayload),
    emittedAt,
  };

  if (pendingBuffer.length >= MAX_PENDING_BUFFER_SIZE) {
    pendingBuffer.splice(0, pendingBuffer.length - MAX_PENDING_BUFFER_SIZE + 1);
  }
  pendingBuffer.push(detail);

  const win = getBrowserWindow();
  if (win) {
    dispatchSelectToAskEvent(win, detail);
    if (options.navigateToFinGPT && win.location) {
      if (win.location.hash !== SELECT_TO_ASK_FINGPT_HASH) {
        win.location.hash = SELECT_TO_ASK_FINGPT_HASH;
      }
    }
  }

  return detail;
}

/**
 * Subscribe to `rwb:select-to-ask` browser events with a clean idempotent unsubscribe handle.
 * Pass `{ consumePending: true }` when mounting FinGPT to drain any buffered handoff immediately.
 */
export function subscribeSelectToAsk(
  handler: (detail: SelectToAskDetail) => void,
  options: SubscribeSelectToAskOptions = {},
): () => void {
  const win = getBrowserWindow();
  let active = true;

  const listener = (event: Event) => {
    if (!active) return;
    const detail = (event as CustomEvent<SelectToAskDetail> | undefined)?.detail;
    if (!detail || typeof detail.prompt !== 'string' || !detail.payload) return;
    handler(detail);
  };

  if (win && typeof win.addEventListener === 'function') {
    win.addEventListener(SELECT_TO_ASK_EVENT, listener);
  }

  if (options.consumePending) {
    const pending = consumePendingSelectToAsk(options.now);
    if (pending && active) {
      handler(pending);
    }
  }

  return () => {
    if (!active) return;
    active = false;
    if (win && typeof win.removeEventListener === 'function') {
      win.removeEventListener(SELECT_TO_ASK_EVENT, listener);
    }
  };
}
