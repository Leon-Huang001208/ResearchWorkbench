import type { ResearchExport } from '../FinGPTExport';
import { formatStudyTime } from '../FinGPTHistorySidebar';
import { unwrapStepDisplay } from '../FinGPTResearchPanel';
import { normalizeSegments, type ComposerSegment } from '../FinGPTRichComposer';
import { resolveFinGPTWorkspaceHref } from '../fingpt-ticker-links';
import { sanitizeHref } from '../workspace-utils';
import type {
  FinGPTSkillItem,
  FocusSelection,
  InlineTokenPayload,
  MentionsResponse,
  ReferencedTickerPayload,
  ResearchTimelineItem,
} from '../fingpt-m2-types';
import type {
  MemoryRecallItem,
  MentionRowItem,
  RecentMentionTicker,
  Source,
  Step,
  TimelineGroupCategory,
  TimelineRenderBlock,
  TurnTokenUsage,
  WorkspaceFile,
} from './fingpt-types';

export const SLASH_COMMANDS: ReadonlyArray<{ id: string; command: string; description: string }> = [
  { id: 'deep', command: '/deep', description: '开启或关闭「深度研究」（首轮先确认提纲，再分章并行深研）' },
  { id: 'plan', command: '/plan', description: '本轮先出研究提纲确认，再单轮执行' },
  { id: 'compare', command: '/compare', description: '多标的标准化横向对比（表格 + 归一化活图 + 差异结论）' },
  { id: 'collab', command: '/collab', description: '开启或配置多底座协同' },
  { id: 'model', command: '/model', description: '切换当前会话使用的底座与模型' },
  { id: 'asof', command: '/asof', description: '设定历史研究时点（PIT 回溯）' },
  { id: 'attach', command: '/attach', description: '上传本地文件或引用知识库/研报库材料' },
  { id: 'export', command: '/export', description: '打开导出与沉淀弹层' },
  { id: 'clear', command: '/clear', description: '新建一条空白研究会话' },
];

export const researchModes = [
  { value: 'quick', label: '常规对话' },
  { value: 'deep', label: '深度研究' },
  { value: 'agent', label: '深度研究' },
];

export const labels: Record<string, string> = {
  completed: '已完成',
  done: '已完成',
  success: '已完成',
  failed: '失败',
  running: '执行中',
  in_progress: '执行中',
  pending: '待处理',
  cancelled: '已停止',
  passed: '核验通过',
  incomplete: '有待核实',
  invalid: '检查未通过',
  unavailable: '不可用',
  limited: '受限',
  available: '可用',
  credential_required: '需要授权',
  blocked_config: '待配置',
};

export const errorText = (err: unknown) => (err instanceof Error ? err.message : '操作未完成，请重试。');

export function sourceNumber(s: Source, i: number) {
  return /^S[1-9]\d*$/.test(s.id) ? Number(s.id.slice(1)) : i + 1;
}

export const citationPattern = /\[(S\d+|(?:dataset|file):[^\]\s]+)\]/;

const LEGACY_COMPARE_BOILERPLATE_RE = /[ \t]*\[横向对比工作流\][^\n]*(?:\r?\n|$)/g;

export function stripLegacyCompareBoilerplate(text: string): string {
  const raw = String(text || '');
  if (!raw || !raw.includes('[横向对比工作流]')) return raw;
  return raw
    .replace(LEGACY_COMPARE_BOILERPLATE_RE, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

export function buildCompareWorkflowPrompt(rawQuestion: string, tickers: ReferencedTickerPayload[]): string {
  const trimmed = stripLegacyCompareBoilerplate(rawQuestion).trim();
  if (trimmed) return trimmed;
  const tickerList = tickers
    .map((item) => (item.name && item.name !== item.symbol ? `${item.name}(${item.symbol})` : item.symbol))
    .filter(Boolean);
  if (tickerList.length >= 2) {
    return `对 ${tickerList.join('、')} 进行横向对比分析`;
  }
  if (tickerList.length === 1) {
    return `对 ${tickerList[0]} 进行横向对比分析`;
  }
  return '进行横向对比分析';
}

export function buildMemoryContextBlock(memories: MemoryRecallItem[]): string {
  if (!memories.length) return '';
  const lines = memories.map((m, idx) => {
    const kindLabel = m.kind === 'session' ? '历史会话' : m.kind === 'report' ? '内部研报' : '知识库文档';
    const meta = m.subtitle ? `（${m.subtitle}）` : '';
    return `${idx + 1}. [${kindLabel}] ${m.title}${meta}`;
  });
  return `[已挂载历史研究记忆] 请先核对并衔接以下历史研究上下文，指出最新变化与延续/反转结论：\n${lines.join('\n')}`;
}

export function tickerCategoryBadge(assetType?: string): string {
  const key = String(assetType || '').trim().toLowerCase();
  if (key === 'etf') return 'ETF';
  if (key === 'fund') return '基金';
  if (key === 'index') return '指数';
  if (key === 'bond') return '债券';
  if (key === 'commodity') return '商品';
  if (key === 'futures') return '期货';
  if (key === 'stock') return '股票';
  return '标的';
}

const RECENT_MENTION_TICKERS_KEY = 'rwb:fingpt:recent-tickers:v1';

export function loadRecentMentionTickers(): RecentMentionTicker[] {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return [];
    const raw = window.localStorage.getItem(RECENT_MENTION_TICKERS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((x) => x && typeof x.symbol === 'string' && x.symbol.trim())
      .slice(0, 6)
      .map((x) => ({
        symbol: String(x.symbol).trim(),
        name: String(x.name || x.symbol).trim(),
        ...(x.market ? { market: String(x.market) } : {}),
        ...(x.assetType ? { assetType: String(x.assetType) } : {}),
        ...(x.subtitle ? { subtitle: String(x.subtitle) } : {}),
      }));
  } catch {
    return [];
  }
}

export function saveRecentMentionTicker(item: RecentMentionTicker): RecentMentionTicker[] {
  const prev = loadRecentMentionTickers().filter((x) => x.symbol.toUpperCase() !== item.symbol.toUpperCase());
  const next = [item, ...prev].slice(0, 6);
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(RECENT_MENTION_TICKERS_KEY, JSON.stringify(next));
    }
  } catch {
    // ignore storage quota errors
  }
  return next;
}

export function buildOrderedMentionRows(
  mentions: MentionsResponse | null,
  query: string,
  recentTickers: RecentMentionTicker[] = [],
): MentionRowItem[] {
  if (!mentions && recentTickers.length === 0) return [];
  const tickerRows: MentionRowItem[] = (mentions?.tickers || []).map((item) => ({
    rowKind: 'ticker',
    key: `ticker:${item.symbol}`,
    title: item.name || item.symbol,
    subtitle: item.subtitle || [item.symbol, item.market].filter(Boolean).join(' · '),
    groupLabel: tickerCategoryBadge(item.assetType),
    token: {
      kind: 'ticker',
      id: item.symbol,
      symbol: item.symbol,
      label: item.name || item.symbol,
      ...(item.market ? { market: item.market } : {}),
      ...(item.assetType ? { asset_type: item.assetType } : {}),
    },
  }));
  const fileRows: MentionRowItem[] = (mentions?.sessionFiles || []).map((item) => {
    const ext = item.name.includes('.') ? item.name.split('.').pop()?.toLowerCase() : undefined;
    return {
      rowKind: 'session_file',
      key: `file:${item.path}`,
      title: item.title || item.name,
      subtitle: item.subtitle || item.path,
      groupLabel: '会话文件',
      fileName: item.name || item.path,
      sourceType: 'session_file',
      token: {
        kind: 'file',
        id: item.path,
        path: item.path,
        label: item.name || item.title,
        ...(ext ? { ext } : {}),
        source_type: 'session_file',
      },
    };
  });
  const knowledgeRows: MentionRowItem[] = (mentions?.knowledge || []).map((item) => ({
    rowKind: 'knowledge',
    key: `knowledge:${item.id}`,
    title: item.title,
    subtitle: item.subtitle || item.kbName || '',
    groupLabel: '知识库',
    fileName: item.title,
    format: item.format,
    sourceType: 'knowledge',
    token: {
      kind: 'knowledge',
      id: item.sourceId || item.id,
      label: item.title,
      ...(item.format ? { ext: item.format } : {}),
      ...(item.version ? { version: item.version } : {}),
      source_type: 'knowledge',
    },
  }));
  const reportRows: MentionRowItem[] = (mentions?.reports || []).map((item) => ({
    rowKind: 'report',
    key: `report:${item.id}`,
    title: item.title,
    subtitle: item.subtitle || item.periodLabel || '',
    groupLabel: '研报库',
    fileName: item.title,
    format: item.format,
    sourceType: 'report',
    token: {
      kind: 'report',
      id: item.sourceId || item.id,
      label: item.title,
      ...(item.format ? { ext: item.format } : {}),
      ...(item.version ? { version: item.version } : {}),
      source_type: 'report',
    },
  }));

  if (query.trim().length > 0 && tickerRows.length > 0) {
    return [...tickerRows, ...fileRows, ...knowledgeRows, ...reportRows];
  }
  const recentRows: MentionRowItem[] = recentTickers.slice(0, 3).map((item) => ({
    rowKind: 'ticker',
    key: `ticker:${item.symbol}`,
    title: item.name || item.symbol,
    subtitle: item.subtitle || [item.symbol, item.market].filter(Boolean).join(' · '),
    groupLabel: tickerCategoryBadge(item.assetType),
    token: {
      kind: 'ticker',
      id: item.symbol,
      symbol: item.symbol,
      label: item.name || item.symbol,
      ...(item.market ? { market: item.market } : {}),
      ...(item.assetType ? { asset_type: item.assetType } : {}),
    },
  }));
  const seenKeys = new Set<string>(recentRows.map((r) => r.key.toUpperCase()));
  const dedupedTickers = tickerRows.filter((r) => !seenKeys.has(r.key.toUpperCase()));
  return [...fileRows, ...recentRows, ...knowledgeRows, ...reportRows, ...dedupedTickers];
}

export function skillBadgeMeta(sk: FinGPTSkillItem): { icon: string; label: string } {
  const raw = `${sk.instituteGroup || ''} ${sk.instituteGroupName || ''} ${sk.category || ''} ${sk.id}`.toLowerCase();
  if (/investor|perspective|大师|视角/.test(raw)) return { icon: 'user', label: '投资大师' };
  if (/personal|custom|user|个人/.test(raw)) return { icon: 'spark', label: '个人技能' };
  if (/system|workflow|ops|tool|系统|流程/.test(raw)) return { icon: 'slidersHorizontal', label: '系统技能' };
  return { icon: 'bookOpen', label: '投研技能' };
}

// Only strip complete trailing bibliographies / redundant appendix lists when Research Space already shows them.
// Keep mid-report prose, code blocks, and raw exports intact.
export function stripTrailingAppendixSections(text: string, hasRefs: boolean, hasFiles: boolean): string {
  if (!hasRefs && !hasFiles) return text;
  const lines = text.split(/\r?\n/);
  let inFence = false;
  const headingIndices: number[] = [];
  for (let i = 0; i < lines.length; i++) {
    if (/^\s*(```|~~~)/.test(lines[i])) {
      inFence = !inFence;
      continue;
    }
    if (!inFence && /^#{1,6}\s+/.test(lines[i])) headingIndices.push(i);
  }
  let cutEnd = lines.length;
  for (let h = headingIndices.length - 1; h >= 0; h--) {
    const idx = headingIndices[h];
    const heading = lines[idx].replace(/^#{1,6}\s+/, '').replace(/[：:]\s*$/, '').trim();
    const isWebAppendix =
      hasRefs &&
      /^(?:外部网页来源(?:（[^）]*）|\([^)]*\))?|网页来源(?:（[^）]*）|\([^)]*\))?|外部参考链接|参考网页)$/.test(heading);
    const isFilesAppendix =
      hasFiles && /^(?:交付文件|产物清单|工作区文件|输出文件|生成文件|附件清单)(?:（[^）]*）|\([^)]*\))?$/.test(heading);
    if (!isWebAppendix && !isFilesAppendix) break;
    const bodyLines = lines
      .slice(idx + 1, cutEnd)
      .map((l) => l.trim())
      .filter(Boolean);
    if (!bodyLines.length) {
      cutEnd = idx;
      continue;
    }
    const looksLikeList = bodyLines.every((l) => /^([-*+]\s|\d+[.)]\s|\|)/.test(l));
    const hasUrlsOrFiles = isWebAppendix
      ? bodyLines.some((l) => /https?:\/\//i.test(l))
      : bodyLines.some((l) => /\b(?:artifacts|uploads|references)\/|\.(?:png|csv|xlsx?|py|md|pdf|docx|json)\b/i.test(l));
    if (looksLikeList && hasUrlsOrFiles) {
      cutEnd = idx;
      continue;
    }
    break;
  }
  return cutEnd < lines.length ? lines.slice(0, cutEnd).join('\n').trim() : text;
}

export function splitSources(text: string, refs: Source[], hasWorkspaceFiles = false) {
  const details = new Map<number, string>();
  const cleanedTail = stripTrailingAppendixSections(text, refs.length > 0, hasWorkspaceFiles);
  const original = { text: cleanedTail, details };
  const lines = cleanedTail.split(/\r?\n/);
  const start = lines.findIndex((line) => /^#{1,6}\s+(来源|来源与证据范围|参考来源|参考资料)\s*[：:]?\s*$/.test(line));
  if (start < 0 || lines.slice(0, start).some((line) => /^\s*(```|~~~)/.test(line))) return original;
  const ids = new Set(refs.map((item) => item.id));
  const entries = new Map<number, string>();
  let end = start + 1;
  for (; end < lines.length; end++) {
    const line = lines[end];
    if (!line.trim()) continue;
    const match = line.match(/^[-*+]\s+(?:\*\*)?\[S([1-9]\d*)\](?:\*\*)?\s+(.+)$/);
    if (!match) {
      if (/^\s*(?:[-*+]\s|\d+[.)]\s|\[S|\s)/.test(line)) return original;
      break;
    }
    const n = Number(match[1]);
    if (!ids.has('S' + match[1]) || entries.has(n) || citationPattern.test(match[2])) return original;
    entries.set(n, match[2]);
  }
  if (!entries.size) return original;
  const withoutBib = [...lines.slice(0, start), '', ...lines.slice(end)].join('\n').trim();
  return { text: stripTrailingAppendixSections(withoutBib, refs.length > 0, hasWorkspaceFiles), details: entries };
}

export function formatMetaDuration(durationMs?: number | null) {
  if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs < 0) return '--';
  return durationMs < 1000 ? `${Math.round(durationMs)}ms` : `${(durationMs / 1000).toFixed(1)}s`;
}

export function formatMetaTokensSummary(usage?: TurnTokenUsage | null) {
  if (!usage) return '';
  const input = typeof usage.inputTokens === 'number' && Number.isFinite(usage.inputTokens) ? usage.inputTokens : null;
  const output = typeof usage.outputTokens === 'number' && Number.isFinite(usage.outputTokens) ? usage.outputTokens : null;
  const total = typeof usage.totalTokens === 'number' && Number.isFinite(usage.totalTokens) ? usage.totalTokens : null;
  const fmt = (n: number) => n.toLocaleString('en-US');
  if (input !== null || output !== null) {
    return `Token ${input !== null ? fmt(input) : '--'} / ${output !== null ? fmt(output) : '--'}`;
  }
  if (total !== null) return `Token ${fmt(total)}`;
  return '';
}

export function collabBranchStateBadge(status?: string): {
  label: string;
  tone: 'neutral' | 'success' | 'warning' | 'danger';
} {
  const key = (status || 'pending').toLowerCase();
  if (key === 'running' || key === 'in_progress') return { label: '工作中', tone: 'neutral' };
  if (key === 'completed' || key === 'done') return { label: '已完成', tone: 'success' };
  if (key === 'failed') return { label: '失败降级', tone: 'danger' };
  if (key === 'cancelled') return { label: '已停止', tone: 'warning' };
  return { label: '等待中', tone: 'neutral' };
}

export function formatWorkedDuration(durationMs?: number | null) {
  if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs <= 0) return '';
  const totalSec = Math.max(1, Math.round(durationMs / 1000));
  if (totalSec < 60) return `${(durationMs / 1000).toFixed(1)} 秒`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return secs > 0 ? `${mins} 分 ${secs} 秒` : `${mins} 分钟`;
}

export function formatLiveTimer(elapsedSec: number) {
  const safe = Math.max(0, Math.floor(elapsedSec));
  const mins = String(Math.floor(safe / 60)).padStart(2, '0');
  const secs = String(safe % 60).padStart(2, '0');
  return `${mins}:${secs}`;
}

export function parseTimestampMs(rawTs?: string | number | null): number | null {
  if (rawTs === undefined || rawTs === null || rawTs === '') return null;
  if (typeof rawTs === 'number' && Number.isFinite(rawTs)) return rawTs > 1e12 ? rawTs : rawTs * 1000;
  const s = String(rawTs).trim();
  if (!s) return null;
  if (/^\d+(?:\.\d+)?$/.test(s)) {
    const n = Number(s);
    if (Number.isFinite(n)) return n > 1e12 ? n : n * 1000;
  }
  const ms = Date.parse(s);
  return Number.isNaN(ms) ? null : ms;
}

export function formatCompletedClock(rawTs?: string | number | null) {
  const ms = parseTimestampMs(rawTs);
  if (ms === null) return '';
  const dt = new Date(ms);
  return dt.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false });
}

export function formatUserMessageTime(rawTs?: string | number | null, offsetMs = 0) {
  const baseMs = parseTimestampMs(rawTs);
  if (baseMs === null) return '';
  const dt = new Date(baseMs + (Number.isFinite(offsetMs) && offsetMs > 0 ? offsetMs : 0));
  const month = dt.getMonth() + 1;
  const day = dt.getDate();
  const hh = String(dt.getHours()).padStart(2, '0');
  const mm = String(dt.getMinutes()).padStart(2, '0');
  return `${month}月${day}日 ${hh}:${mm}`;
}

export function inlineTokensToComposerSegments(
  tokens?: InlineTokenPayload[],
  fallbackText = '',
): { segments: ComposerSegment[]; hasPlan: boolean; asOfDate: string } {
  if (!tokens || !tokens.length) {
    return {
      segments: fallbackText ? [{ kind: 'text', text: fallbackText }] : [],
      hasPlan: false,
      asOfDate: '',
    };
  }
  let hasPlan = false;
  let asOfDate = '';
  const segs: ComposerSegment[] = [];
  for (const tok of tokens) {
    if (tok.kind === 'plan') {
      hasPlan = true;
      continue;
    }
    if (tok.kind === 'asof' && tok.date) {
      asOfDate = tok.date;
    }
    segs.push({ ...tok });
  }
  const normalized = normalizeSegments(segs);
  return {
    segments: normalized.length ? normalized : fallbackText ? [{ kind: 'text', text: fallbackText }] : [],
    hasPlan,
    asOfDate,
  };
}

export function formatCliErrorBanner(
  rawError: string,
): { title: string; detail: string; raw: string; needsAgentSettings: boolean } | null {
  const raw = rawError.trim();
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
  return { title: '本轮研究未完成', detail: raw, raw, needsAgentSettings: false };
}

export function workspaceFileIcon(name: string, mime?: string) {
  const lower = name.toLowerCase();
  if ((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/.test(lower)) return 'image';
  if (/\.(py|js|mjs|ts|tsx|json|sh|sql)$/.test(lower)) return 'code';
  if (/\.(csv|xlsx?|tsv)$/.test(lower)) return 'table';
  return 'document';
}

export function formatFileSize(bytes?: number | null) {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const categoryLabels: Record<string, string> = { uploads: '上传', references: '引用', artifacts: '产出' };

const kinds: Record<string, string> = {
  金融数据库: '基础数据库',
  宏观数据库: '基础数据库',
  公告资讯: '研究调研',
  指标: '基础数据库',
};

export function toolGroup(s: Step) {
  if (s.group) return kinds[s.group] || s.group;
  if (/news|announcements|intel|reports|transcript|wechat/.test(s.name || '')) return '研究调研';
  if (/skill|agent|strategy|glossary|framework|pressure|signal/.test((s.name || '') + (s.hint || ''))) return '研究洞察';
  return '基础数据库';
}

export function toolQuery(s: Step) {
  if (s.hint) return s.hint;
  try {
    const a = JSON.parse(s.args || '{}');
    const query =
      a.query ||
      a.keyword ||
      a.code ||
      a.codes ||
      a.asset ||
      a.assets ||
      a.symbol ||
      a.series ||
      a.index ||
      a.metric ||
      a.dataset ||
      s.title;
    return Array.isArray(query) ? query.join('、') : String(query);
  } catch {
    return s.title;
  }
}

export function durationLabel(ms?: number) {
  if (ms === undefined || !Number.isFinite(ms) || ms < 0) return '';
  return ms < 1000 ? `${ms} 毫秒` : `${(ms / 1000).toFixed(1)} 秒`;
}

const GENERIC_THINKING_RE = /^(?:推理思考|思考过程|思考中|thinking|reasoning|分析中)\.{0,3}$/i;

export function isEmptyGenericThinking(item: { kind?: string; title?: string; summary?: string; detail?: string }) {
  if ((item.kind || '').toLowerCase() !== 'thinking') return false;
  const text = (item.summary || item.title || '').trim();
  const detail = (item.detail || '').trim();
  if (detail) return false;
  return !text || GENERIC_THINKING_RE.test(text);
}

export function timelineActionCategory(item: ResearchTimelineItem): TimelineGroupCategory {
  const kind = (item.kind || '').toLowerCase();
  const tool = (item.innerToolName || item.toolName || '').toLowerCase();
  if (kind === 'thinking') return 'thinking';
  if (kind === 'skill' || item.skillId || item.skillName) return 'skill';
  if (kind === 'command' || /^(exec|bash|shell|run_command|execute_command)$/.test(tool)) return 'command';
  if (kind === 'file_write' || /^(write|edit|multiedit|write_file|edit_file|create_file|update_file|apply_patch)$/.test(tool)) {
    return 'file_write';
  }
  if (kind === 'file_read' || /^(read|read_file|view_file|cat|head|grep|glob|ls|list_dir)$/.test(tool)) return 'file_read';
  if (kind === 'web_search' || /web_?search|web_?fetch|tavily|search_web/.test(tool)) return 'web_search';
  return 'tool';
}

export function timelineItemToStep(item: ResearchTimelineItem): Step {
  return {
    callId: item.id,
    seq: item.seq,
    kind:
      item.kind === 'thinking'
        ? 'thinking'
        : item.kind === 'skill'
          ? 'skill'
          : item.kind === 'command'
            ? 'command'
            : item.kind === 'file_write'
              ? 'file_write'
              : item.kind === 'file_read'
                ? 'file_read'
                : item.kind === 'web_search'
                  ? 'web_search'
                  : 'tool',
    name: item.innerToolName || item.toolName || '',
    innerToolName: item.innerToolName,
    skillId: item.skillId,
    skillName: item.skillName,
    title: item.summary || item.innerToolName || item.toolName || '执行步骤',
    status: item.status || 'completed',
    args: item.args,
    detail: item.detail,
    ms: item.durationMs,
    turnId: item.turnId,
    collabBranchId: item.collabBranchId,
    agentLabel: item.agentLabel,
    harnessId: item.harnessId,
    modelId: item.modelId,
  };
}

export function stepToTimelineItem(s: Step, idx: number): ResearchTimelineItem {
  const unwrapped = unwrapStepDisplay(s);
  const rawKind = (s.kind || 'tool').toLowerCase();
  const kind =
    rawKind === 'thinking'
      ? 'thinking'
      : rawKind === 'skill' || unwrapped.skillName
        ? 'skill'
        : rawKind === 'file'
          ? 'file_write'
          : rawKind === 'tool'
            ? 'tool_call'
            : rawKind;
  return {
    id: s.callId || `step-${s.seq || idx + 1}`,
    seq: s.seq || idx + 1,
    turnId: s.turnId,
    type: 'action',
    kind,
    toolName: unwrapped.realToolName || s.name,
    innerToolName: s.innerToolName || unwrapped.realToolName,
    skillId: s.skillId,
    skillName: s.skillName || unwrapped.skillName,
    status: s.status || 'completed',
    summary: unwrapped.displayLabel || s.title,
    detail: s.detail,
    args: s.args,
    durationMs: s.ms,
    collabBranchId: s.collabBranchId,
    agentLabel: s.agentLabel,
    harnessId: s.harnessId,
    modelId: s.modelId,
  };
}

export function groupTimelineBlocks(items: ResearchTimelineItem[]): TimelineRenderBlock[] {
  const filtered = items.filter((item) => item.type !== 'final_answer' && item.kind !== 'final_answer' && !isEmptyGenericThinking(item));
  const blocks: TimelineRenderBlock[] = [];
  let pendingItems: ResearchTimelineItem[] = [];
  let pendingCats: TimelineGroupCategory[] = [];

  const flushPending = () => {
    if (!pendingItems.length) return;
    if (pendingItems.length === 1) {
      blocks.push({ type: 'single', key: pendingItems[0].id, item: pendingItems[0] });
    } else {
      const uniqueCats = Array.from(new Set(pendingCats));
      const groupCategory: TimelineGroupCategory = uniqueCats.length === 1 ? uniqueCats[0] : 'mixed';
      blocks.push({
        type: 'group',
        key: `grp-${pendingItems[0].id}-${pendingItems.length}`,
        category: groupCategory,
        items: [...pendingItems],
      });
    }
    pendingItems = [];
    pendingCats = [];
  };

  for (const item of filtered) {
    if (item.type === 'narration' || item.kind === 'narration') {
      flushPending();
      if (item.summary?.trim()) {
        blocks.push({ type: 'narration', key: item.id, item });
      }
      continue;
    }
    if (
      item.type === 'system_milestone' ||
      ['compaction', 'handoff', 'steer', 'collab_plan', 'collab_synthesis'].includes((item.kind || '').toLowerCase())
    ) {
      flushPending();
      blocks.push({ type: 'milestone', key: item.id, item });
      continue;
    }
    const cat = timelineActionCategory(item);
    if (cat === 'thinking' || cat === 'skill') {
      flushPending();
      blocks.push({ type: 'single', key: item.id, item });
      continue;
    }
    pendingItems.push(item);
    pendingCats.push(cat);
  }
  flushPending();
  return blocks;
}

export function summarizeCategoryClause(
  category: TimelineGroupCategory,
  items: ResearchTimelineItem[],
  hasRunning: boolean,
): string {
  const count = items.length;
  const names = Array.from(new Set(items.map((it) => it.skillName || it.innerToolName || it.toolName || it.summary).filter(Boolean)));
  const preview = names.slice(0, 2).join('、');
  if (category === 'command') return hasRunning ? `正在运行 ${count} 条命令` : `已运行 ${count} 条命令`;
  if (category === 'file_write') return hasRunning ? `正在更改 ${count} 个文件` : `已更改 ${count} 个文件`;
  if (category === 'file_read') return hasRunning ? `正在读取 ${count} 个文件` : `已读取 ${count} 个文件`;
  if (category === 'web_search') return hasRunning ? `正在联网搜索 ${count} 次` : `已联网搜索 ${count} 次`;
  if (category === 'skill') {
    return preview ? `已调用技能 · ${preview}${names.length > 2 ? ` 等 ${count} 项` : ''}` : `已调用 ${count} 项技能`;
  }
  return preview ? `已调用 ${preview} 等 ${count} 项工具` : `已调用 ${count} 项工具`;
}

export function summarizeActionGroup(
  category: TimelineGroupCategory,
  items: ResearchTimelineItem[],
): { icon: string; label: string } {
  const hasRunning = items.some((it) => it.status === 'running' || it.status === 'in_progress');
  if (category === 'mixed') {
    const buckets = new Map<TimelineGroupCategory, ResearchTimelineItem[]>();
    for (const it of items) {
      const c = timelineActionCategory(it);
      const list = buckets.get(c) || [];
      list.push(it);
      buckets.set(c, list);
    }
    const clauses = Array.from(buckets.entries()).map(([c, list]) =>
      summarizeCategoryClause(c, list, list.some((it) => it.status === 'running' || it.status === 'in_progress')),
    );
    const primaryCat = Array.from(buckets.keys())[0];
    const icon = hasRunning ? 'loaderDashed' : primaryCat === 'file_write' ? 'fileEdit' : 'hammer';
    return { icon, label: clauses.join(' 和 ') };
  }
  const label = summarizeCategoryClause(category, items, hasRunning);
  if (category === 'command') return { icon: hasRunning ? 'loaderDashed' : 'terminal', label };
  if (category === 'file_write') return { icon: hasRunning ? 'loaderDashed' : 'fileEdit', label };
  if (category === 'file_read') return { icon: hasRunning ? 'loaderDashed' : 'eye', label };
  if (category === 'web_search') return { icon: hasRunning ? 'loaderDashed' : 'globe', label };
  if (category === 'skill') return { icon: hasRunning ? 'loaderDashed' : 'bookOpen', label };
  const hasDatahub = items.some((it) =>
    /rwb_|search_assets|get_stock_|get_index_|search_announcements|search_research_reports|get_financial_news|datahub|pit_/i.test(
      `${it.innerToolName || ''} ${it.toolName || ''}`,
    ),
  );
  return { icon: hasRunning ? 'loaderDashed' : hasDatahub ? 'database' : 'hammer', label };
}

export function groupedSources(sources: Source[], steps: Step[], agent: boolean, question: string) {
  const seen = new Set<string>();
  const groups: { name: string; kind: string; items: Source[] }[] = [];
  if (agent) {
    for (const step of steps.filter((s) => s.kind === 'tool')) {
      const items = sources.filter((s) => step.sourceIds?.includes(s.id) && !seen.has(s.id));
      if (!items.length) continue;
      items.forEach((s) => seen.add(s.id));
      groups.push({ name: toolQuery(step), kind: toolGroup(step), items });
    }
  }
  const rest = sources.filter((s) => !seen.has(s.id));
  if (rest.length || !agent) {
    groups.push({ name: agent ? '其他参考文件' : question, kind: agent ? '数据来源' : '', items: rest });
  }
  return groups;
}

export function parseStreamFrames(buffer: string) {
  const normalized = buffer.replace(/\r\n/g, '\n');
  const blocks = normalized.split('\n\n');
  const remainder = blocks.pop() ?? '';
  const events: Array<{ eventType: string; payload: Record<string, unknown>; seq: number }> = [];
  for (const block of blocks) {
    if (!block.trim()) continue;
    let eventType = 'message';
    let idStr = '';
    const dataLines: string[] = [];
    for (const line of block.split('\n')) {
      if (!line || line.startsWith(':')) continue;
      const idx = line.indexOf(':');
      const field = idx >= 0 ? line.slice(0, idx).trim() : line.trim();
      const val = idx >= 0 ? line.slice(idx + 1).replace(/^ /, '') : '';
      if (field === 'event') eventType = val || 'message';
      else if (field === 'id') idStr = val;
      else if (field === 'data') dataLines.push(val);
    }
    if (!dataLines.length) continue;
    const raw = dataLines.join('\n');
    let payload: Record<string, unknown>;
    try {
      const parsed = JSON.parse(raw);
      payload = parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : { text: raw };
    } catch {
      payload = { text: raw };
    }
    const seqNum = Number(payload.seq ?? idStr);
    const seq = Number.isFinite(seqNum) && seqNum > 0 ? Math.trunc(seqNum) : 0;
    events.push({ eventType, payload, seq });
  }
  return { events, remainder };
}

const TERMINAL_STREAM_TYPES = new Set(['done', 'turn_end', 'cancelled', 'error']);

export async function consumeStreamBody(
  res: Response,
  opts: {
    lastSeq: number;
    onEvent?: (eventType: string, payload: Record<string, unknown>, seq: number) => void;
    signal?: AbortSignal;
  },
) {
  let currentSeq = opts.lastSeq;
  let terminal: { eventType: string; payload: Record<string, unknown>; lastSeq: number } | null = null;
  const emit = (frame: { eventType: string; payload: Record<string, unknown>; seq: number }) => {
    if (frame.seq > 0 && frame.seq <= currentSeq) return;
    if (frame.seq > currentSeq) currentSeq = frame.seq;
    opts.onEvent?.(frame.eventType, frame.payload, frame.seq);
    if (TERMINAL_STREAM_TYPES.has(frame.eventType)) {
      terminal = { eventType: frame.eventType, payload: frame.payload, lastSeq: currentSeq };
    }
  };
  if (res.body && typeof res.body.getReader === 'function') {
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
      while (true) {
        if (opts.signal?.aborted) break;
        const { value, done } = await reader.read();
        if (done) break;
        buffer += typeof value === 'string' ? value : decoder.decode(value, { stream: true });
        const parsed = parseStreamFrames(buffer);
        buffer = parsed.remainder;
        for (const frame of parsed.events) emit(frame);
        if (terminal) break;
      }
      if (!opts.signal?.aborted) {
        buffer += decoder.decode();
        if (buffer.trim()) {
          for (const frame of parseStreamFrames(`${buffer}\n\n`).events) emit(frame);
        }
      }
    } finally {
      try {
        await reader.cancel();
      } catch {
        // ignore
      }
    }
  } else if (typeof res.text === 'function') {
    const raw = await res.text();
    for (const frame of parseStreamFrames(`${raw}\n\n`).events) emit(frame);
  }
  return { lastSeq: currentSeq, terminal };
}

export function buildWorkspaceFileLookup(
  rawPath: string,
  resolvedHref: string | undefined,
  files: WorkspaceFile[],
  sessionId?: string,
): WorkspaceFile {
  const normalized = rawPath.replace(/^\.\//, '');
  const matched = files.find(
    (f) => f.path === normalized || (resolvedHref && f.previewUrl === resolvedHref) || f.name === normalized.split('/').pop(),
  );
  if (matched) return matched;
  const name = normalized.split('/').pop() || normalized;
  const previewUrl = resolvedHref || resolveFinGPTWorkspaceHref(normalized, sessionId) || '';
  return {
    path: normalized,
    name,
    category: normalized.startsWith('uploads/') ? 'uploads' : normalized.startsWith('references/') ? 'references' : 'artifacts',
    previewUrl,
    downloadUrl: previewUrl ? `${previewUrl}${previewUrl.includes('?') ? '&' : '?'}download=1` : '',
  };
}

export function studyStatus(status: string) {
  const names: Record<string, string> = {
    queued: '排队中',
    running: '运行中',
    completed: '已完成',
    failed: '失败',
    interrupted: '已中断',
    cancelled: '已停止',
    blocked: '受限',
    waiting_input: '待确认',
  };
  return names[status] || '';
}

export function timeOf(seconds: number) {
  return formatStudyTime(seconds);
}

export function downloadBlob(blob: Blob, filename: string) {
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

export function reportWithSources({ question, markdown, sources }: ResearchExport) {
  const citations = sources.map(
    (s, i) => '[S' + sourceNumber(s, i) + '] ' + [s.title, s.provider, s.asof, (s as Source).url].filter(Boolean).join(' · '),
  );
  return [question, markdown, ...citations].join('\n\n');
}

export function isImageAttachment(name?: string, mimeType?: string): boolean {
  if (mimeType && /^image\//i.test(mimeType)) return true;
  return /\.(png|jpe?g|webp|gif|bmp|avif|svg)$/i.test(name || '');
}

export function safeImagePreviewSrc(raw?: string): string {
  const value = (raw || '').trim();
  if (!value) return '';
  if (/^data:image\/(?:png|jpe?g|webp|gif|bmp|avif);base64,[a-z0-9+/=\s]+$/i.test(value)) return value;
  return sanitizeHref(value) || '';
}

export function synthesizePromptFromQuotes(quotes: FocusSelection[]): string {
  if (!quotes.length) return '';
  const notes = quotes.map((q) => (q.note || '').trim()).filter(Boolean);
  if (notes.length === 1 && quotes.length === 1) return notes[0];
  if (notes.length > 0) return notes.map((n, idx) => `${idx + 1}. ${n}`).join('\n');
  return quotes.length === 1 ? '请针对上述引用内容展开核验与分析。' : `请逐条核验并回应以上 ${quotes.length} 处引用内容。`;
}
