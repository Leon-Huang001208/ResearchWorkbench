import { createPortal } from 'react-dom';
import { takePrompt } from './terminal-handoff';
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassModal, notifyToast, SegmentedControl, Select } from './components';
import { FinGPTModelPicker } from './FinGPTModelPicker';
import { FinGPTInteractiveChartLoader } from './FinGPTInteractiveChart';
import { classifyStepVisual, compactAgentBadgeLabel, FinGPTFilePreviewModal, FinGPTResearchPanel, unwrapStepDisplay } from './FinGPTResearchPanel';
import type { FileQuotePayload } from './FinGPTCodeViewer';
import { FinGPTMaterialModal } from './FinGPTMaterialModal';
import { FinGPTHistorySidebar, formatStudyTime, smoothScrollToBottom, syncScrollEdgeFade } from './FinGPTHistorySidebar';
import { FinGPTExportModal } from './FinGPTExportModal';
import { FinGPTCrossReviewModal, type FinGPTCrossReviewSubmitPayload } from './FinGPTCrossReviewModal';
import {
  FinGPTPlanOutlineCard,
  extractPlanMarkdownLead,
  parsePlanOutline,
} from './FinGPTPlanOutlineCard';
import { FileTypeIcon } from './FileTypeIcon';
import {
  FinGPTRichComposer,
  findInvalidAsOfError,
  getAsOfPresets,
  InlineTokenFlow,
  InlineTokenGlyph,
  normalizeSegments,
  parseAsOfDate,
  serializeComposerSegments,
  type ActiveTrigger,
  type AsOfPreset,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from './FinGPTRichComposer';
import { extractFinGPTWorkspaceFilePath, linkifyTickersInMarkdown, parseInboundFinGPTParams, resolveFinGPTWorkspaceHref } from './fingpt-ticker-links';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';
import { wordDocument } from './FinGPTWord';
import { exportImage, exportName, printReport, reportTitle, type ResearchExport } from './FinGPTExport';
import { CitationHoverCard, type CitationHoverPayload } from './FinGPTCitationCard';
import { FinGPTReaderSourcesPanel } from './FinGPTReaderSourcesPanel';
import { SafeMarkdown, sanitizeHref, type SafeMarkdownFigureInfo, type SafeMarkdownLinkInfo } from './workspace-utils';
import type { FinGPTWorkspaceProps } from './workspace-types';
import type {
  AiNoteGroup,
  AiNoteItem,
  CollaborationBranchState,
  CollaborationConfig,
  CollaborationMeta,
  CollaborationWorkerSelection,
  ConfirmedOutlineInput,
  CrossReviewMeta,
  FinGPTM2Api,
  FinGPTM3Api,
  FinGPTSkillItem,
  FocusSelection,
  InlineTokenPayload,
  MentionsResponse,
  MountedCapabilities,
  QualitySummary,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
  ResearchPanelTabId,
  ResearchStudyItem,
  ResearchTimelineItem,
  ResearchTurnActivity,
  SessionOrganization,
  TodoProgress,
  TodoTreeTopic,
  UserNotesState,
  WorkspaceFileItem,
} from './fingpt-m2-types';

type Source = {
  id:string; title:string; url?:string; provider?:string; asof?:string;
  accessedAt?:string; sourceKind?:'datahub'|'web'|'document'; turnId?:string;
  excerpt?:string; channel?:string; datasetId?:string; row_offset?:number; cached?:boolean; count?:number; visitCount?:number;
  collabBranchId?:string; agentLabel?:string; harnessId?:string; modelId?:string;
};
type Step = {
  title:string; detail?:string; args?:string; status:string; kind?:string; name?:string;
  innerToolName?:string; skillId?:string; skillName?:string;
  sourceIds?:string[]; callId?:string; at?:number; ms?:number; subId?:string;
  seq?:number; reason?:string; hint?:string; group?:string; pct?:number; turnId?:string;
  collabBranchId?:string; agentLabel?:string; harnessId?:string; modelId?:string;
};
type TurnTokenUsage = {
  inputTokens?:number|null; outputTokens?:number|null; cacheReadTokens?:number|null; totalTokens?:number|null;
};
type TurnMeta = {
  turnId?:string; turnKind?:string; harnessId?:string; harnessName?:string; model?:string; reasoningEffort?:string; transportUsed?:string; mode?:string; deepResearch?:boolean; planFirst?:boolean; status?:string; error?:string;
  resumedNative?:boolean; handoffApplied?:boolean; durationMs?:number|null; startedAt?:string; completedAt?:string; tokenUsage?:TurnTokenUsage|null;
  crossReviewMeta?:CrossReviewMeta; collaborationMeta?:CollaborationMeta;
};
type WorkspaceFile = WorkspaceFileItem;
type Study = ResearchStudyItem;
type Note = {title:string;body:string;at?:number;subId?:string};
type SkillField={type:string;description?:string;enum?:string[];default?:unknown;unit?:string;maxLength?:number;items?:{type:string}};
type DeskSkill={execution?:string;id:string;name:string;desc:string;mode:string;category:string;available:boolean;inputSchema:{properties:Record<string,SkillField>;required?:string[]};steps:{tool:string}[]};
type SkillChoice={id:string;arguments:Record<string,unknown>};
type ResearchRound={id:number;roundNumber?:number;turnId?:string;question?:string;mode:string;status:string;plan:Step[];steps:Step[];timeline?:ResearchTimelineItem[];sources:Source[];notes:Note[];pct?:number;stage:string;duration?:number;suggestions:string[];skill?:string;answer:string;turnMeta?:TurnMeta};
type Turn = {turn?:ResearchRound;turnMeta?:TurnMeta;turnKind?:string;crossReviewMeta?:CrossReviewMeta;collaborationMeta?:CollaborationMeta;inlineTokens?:InlineTokenPayload[];isSteer?:boolean;createdAt?:string|number;id:string;seq?:number;role:string;text:string;streaming?:boolean;feedback?:string;intermediate?:boolean};
type Answer = {
  local?:boolean;sessionId?:string;mode?:string;
  question:string; answer:string; sources:Source[]; steps:Step[]; questions:string[];
  suggestions:string[]; timeline?:Step[]; notes?:Note[];
};
type Choice = {id:string; name:string; description:string; availability:string; kind?:string};
type DataResult = {rows: Record<string,unknown>[]; tool_name:string; source:string; provider:string; as_of:string; retrieved_at:string; limitations:string[]; export_url?:string};
type Domain = {name:string; tools:{name:string; description:string; input_schema:{properties:Record<string,unknown>; required?:string[]}}[]};

export interface TerminalModel {
  openReferences?:()=>void;
  sessionFamily?:'external_harness'|'builtin'|null;
  boundaryHint?:string;
  mountedCapabilities?:MountedCapabilities;
  turns?:ResearchRound[];
  workspaceFiles?:WorkspaceFile[];
  inputFiles?:WorkspaceFile[];
  artifactFiles?:WorkspaceFile[];
  userNotes?:UserNotesState;
  aiNotes?:AiNoteItem[];
  todoProgress?:TodoProgress | null;
  todoTree?:TodoTreeTopic[];
  aiNoteGroups?:AiNoteGroup[];
  deepResearch?:boolean;
  notifyOnComplete?:boolean;
  notifyChannelIds?:string[];
  hasConfiguredDeliveryChannels?:boolean;
  organization?:SessionOrganization;
  qualitySummary?:QualitySummary;
  m2?:FinGPTM2Api;
  m3?:FinGPTM3Api;
  engine:string;desk?:ResearchRound;recipe?:SkillChoice;
  options:(engine:string,skill?:SkillChoice)=>void;
  skills:(signal:AbortSignal)=>Promise<DeskSkill[]>;
  methods:(signal:AbortSignal)=>Promise<DeskSkill[]>;
  ready:boolean; loading?:boolean; model:string; lastMode:string; running:boolean; canStop:boolean; status:string; duration:number; skillName:string;
  messages:Turn[]; runError:string; errorReading:boolean; reopen:()=>Promise<void>;
  queryRows:(id:string,historyId?:string,offset?:number)=>Promise<Record<string,unknown>[]>;
  refreshHistory:()=>Promise<void>;
  history:Study[]; historyLoading?:boolean; sources:Source[]; steps:Step[]; plan:Step[]; notes:string[]; report:string;
  issues:string[]; quality?:string; files:{url:string;name:string}[];
  tools:Choice[]; capabilities:Choice[]; toolIds:string[]; methodIds:string[]; formats:string[]|null;
  directory:()=>Promise<Domain[]>;
  summarize:(question:string,result:DataResult)=>Answer;
  lookup:(question:string,signal:AbortSignal)=>Promise<DataResult>;
  query:(name:string,args:Record<string,unknown>,signal:AbortSignal)=>Promise<DataResult>;
  send:(question:string,opts?:{
    deepResearch?:boolean;
    planFirst?:boolean;
    confirmedOutline?:ConfirmedOutlineInput;
    selectedSkills?:string[];
    pinnedSkills?:string[];
    referencedTickers?:ReferencedTickerPayload[];
    referencedMaterials?:ReferencedMaterialPayload[];
    inlineTokens?:InlineTokenPayload[];
    asOf?:string;
    focusSelection?:FocusSelection;
    focusSelections?:FocusSelection[];
    collaboration?:CollaborationConfig;
  })=>Promise<void>; cancel:()=>Promise<void>; reset:()=>Promise<void>;
  prefill:(text:string,replace?:boolean)=>'blocked'|'confirm'|'applied';
  setDraft:(text:string)=>void; upload:(files:File[])=>Promise<void>; remove:(id:string)=>void;
  rename:(id:string,title:string)=>Promise<void>; trash:(id:string)=>Promise<void>;
  choose:(kind:string,id:string)=>void; format:(formats:string[]|null)=>void;
  vote:(id:string,value:string)=>void; save:(text:string)=>Promise<void>;
  track:(q:string)=>void; log:(event:string)=>void;
}

const SLASH_COMMANDS: ReadonlyArray<{ id: string; command: string; description: string }> = [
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

interface MemoryRecallItem {
  key: string;
  kind: 'session' | 'report' | 'knowledge';
  id: string;
  title: string;
  subtitle: string;
  href?: string;
  version?: string;
}

interface MemoryRecallState {
  symbol: string;
  label: string;
  items: MemoryRecallItem[];
}

function buildCompareWorkflowPrompt(rawQuestion: string, tickers: ReferencedTickerPayload[]): string {
  const tickerList = tickers
    .map((item) => (item.name && item.name !== item.symbol ? `${item.name}(${item.symbol})` : item.symbol))
    .filter(Boolean);
  const targetLabel = tickerList.length >= 2 ? tickerList.join('、') : tickerList[0] || '所选标的';
  const trimmed = rawQuestion.trim();
  const directive =
    '[横向对比工作流] 请严格输出：(1) 标准化横向对比表（覆盖核心财务/估值/增长或费率与跟踪误差等关键口径并统一时间基准）；(2) 至少一张归一化相对走势或核心指标对比交互图表（.chart.json v2）；(3) 核心差异归因与明确配置结论。';
  if (!trimmed) {
    return `对 ${targetLabel} 进行标准化横向对比分析。\n\n${directive}`;
  }
  return `${trimmed}\n\n${directive}`;
}

function buildMemoryContextBlock(memories: MemoryRecallItem[]): string {
  if (!memories.length) return '';
  const lines = memories.map((m, idx) => {
    const kindLabel = m.kind === 'session' ? '历史会话' : m.kind === 'report' ? '内部研报' : '知识库文档';
    const meta = m.subtitle ? `（${m.subtitle}）` : '';
    return `${idx + 1}. [${kindLabel}] ${m.title}${meta}`;
  });
  return `[已挂载历史研究记忆] 请先核对并衔接以下历史研究上下文，指出最新变化与延续/反转结论：\n${lines.join('\n')}`;
}

type MentionRowItem =
  | {
      rowKind: 'ticker';
      key: string;
      title: string;
      subtitle: string;
      groupLabel: string;
      token: InlineTokenPayload;
    }
  | {
      rowKind: 'session_file' | 'knowledge' | 'report';
      key: string;
      title: string;
      subtitle: string;
      groupLabel: '会话文件' | '知识库' | '研报库';
      fileName: string;
      format?: string;
      sourceType?: string;
      token: InlineTokenPayload;
    };

function tickerCategoryBadge(assetType?: string): string {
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

interface RecentMentionTicker {
  symbol: string;
  name: string;
  market?: string;
  assetType?: string;
  subtitle?: string;
}

function loadRecentMentionTickers(): RecentMentionTicker[] {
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

function saveRecentMentionTicker(item: RecentMentionTicker): RecentMentionTicker[] {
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

function buildOrderedMentionRows(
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
  // Empty `@`: prioritize session files -> recently mentioned tickers -> knowledge/reports -> watchlist/benchmark tickers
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

function skillBadgeMeta(sk: FinGPTSkillItem): { icon: string; label: string } {
  const raw = `${sk.instituteGroup || ''} ${sk.instituteGroupName || ''} ${sk.category || ''} ${sk.id}`.toLowerCase();
  if (/investor|perspective|大师|视角/.test(raw)) return { icon: 'user', label: '投资大师' };
  if (/personal|custom|user|个人/.test(raw)) return { icon: 'spark', label: '个人技能' };
  if (/system|workflow|ops|tool|系统|流程/.test(raw)) return { icon: 'slidersHorizontal', label: '系统技能' };
  return { icon: 'bookOpen', label: '投研技能' };
}

function FinGPTAutocompleteList({
  mode,
  loading,
  query,
  mentions,
  mentionCategories,
  mentionCategory,
  onSelectMentionCategory,
  skills,
  commands,
  asOfPresets,
  selectedSkillIds,
  activeIndex,
  onHoverIndex,
  onPickMention,
  onPickSkill,
  onPickAsOfPreset,
  onRunCommand,
}: {
  mode: 'mention' | 'skill' | 'slash' | 'asof';
  loading: boolean;
  query: string;
  mentions: MentionRowItem[];
  mentionCategories?: string[];
  mentionCategory?: string;
  onSelectMentionCategory?: (cat: string) => void;
  skills: FinGPTSkillItem[];
  commands: ReadonlyArray<{ id: string; command: string; description: string }>;
  asOfPresets: AsOfPreset[];
  selectedSkillIds: Set<string>;
  activeIndex: number;
  onHoverIndex: (idx: number) => void;
  onPickMention: (item: MentionRowItem) => void;
  onPickSkill: (skill: FinGPTSkillItem) => void;
  onPickAsOfPreset: (preset: AsOfPreset) => void;
  onRunCommand: (cmdId: string) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const activeEl = listRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    activeEl?.scrollIntoView?.({ block: 'nearest' });
  }, [activeIndex, mode, query]);

  const ariaLabel =
    mode === 'mention'
      ? '引用标的、文件、知识库或研报'
      : mode === 'skill'
        ? '选择投研技能'
        : mode === 'asof'
          ? '选择历史研究时点'
          : '快捷指令';

  return (
    <div
      ref={listRef}
      className="fg-ac-popover"
      role="listbox"
      aria-label={ariaLabel}
      data-autocomplete-popover={mode}
      data-mention-popover={mode === 'mention' ? 'true' : undefined}
      data-skill-popover={mode === 'skill' ? 'true' : undefined}
      data-slash-popover={mode === 'slash' ? 'true' : undefined}
      data-asof-presets-popover={mode === 'asof' ? 'true' : undefined}
    >
      {mode === 'mention' ? (
        loading && mentions.length === 0 ? (
          <p className="fg-ac-empty">正在检索标的与投研资料…</p>
        ) : mentions.length === 0 ? (
          <p className="fg-ac-empty">{query ? `未找到匹配「${query}」的标的或资料` : '暂无可引用的会话文件或资料'}</p>
        ) : (
          <>
            {mentionCategories && mentionCategories.length >= 2 && onSelectMentionCategory && (
              <div className="fg-ac-filter-bar" role="tablist" aria-label="按品类筛选候选" data-mention-filter-bar="true">
                {['全部', ...mentionCategories].map((cat) => {
                  const selected = (mentionCategory || '全部') === cat;
                  return (
                    <button
                      key={cat}
                      type="button"
                      role="tab"
                      aria-selected={selected}
                      className="fg-ac-filter-chip"
                      data-mention-filter={cat}
                      data-active={selected ? 'true' : undefined}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => onSelectMentionCategory(cat)}
                    >
                      {cat}
                    </button>
                  );
                })}
              </div>
            )}
            <div className="fg-ac-scroll-list">
            {mentions.map((item, idx) => {
              const active = idx === activeIndex;
              return (
                <button
                  key={item.key}
                  type="button"
                  role="option"
                  aria-selected={active}
                  className="fg-ac-row"
                  data-ac-index={idx}
                  data-mention-option={item.key}
                  data-mention-kind={item.rowKind}
                  data-active={active ? 'true' : undefined}
                  onMouseEnter={() => onHoverIndex(idx)}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => onPickMention(item)}
                >
                  <span className="fg-ac-lead-icon" data-mention-icon={item.rowKind}>
                    {item.rowKind === 'ticker' ? (
                      <InlineTokenGlyph token={item.token} size={15} />
                    ) : (
                      <FileTypeIcon
                        name={item.fileName}
                        format={item.format}
                        sourceType={item.sourceType}
                        size={15}
                      />
                    )}
                  </span>
                  <span className="fg-ac-title">{item.title}</span>
                  {item.subtitle && <span className="fg-ac-desc is-num">{item.subtitle}</span>}
                  <span className="fg-ac-badge" data-mention-badge={item.groupLabel}>
                    <span>{item.groupLabel}</span>
                  </span>
                </button>
              );
            })}
            </div>
          </>
        )
      ) : mode === 'skill' ? (
        loading ? (
          <p className="fg-ac-empty">正在读取投研技能目录…</p>
        ) : skills.length === 0 ? (
          <p className="fg-ac-empty">{query ? `未找到匹配「${query}」的技能` : '暂无可用投研技能'}</p>
        ) : (
          skills.map((sk, idx) => {
            const active = idx === activeIndex;
            const chosen = selectedSkillIds.has(sk.id);
            const badge = skillBadgeMeta(sk);
            return (
              <button
                key={sk.id}
                type="button"
                role="option"
                aria-selected={active}
                className="fg-ac-row"
                data-ac-index={idx}
                data-skill-option={sk.id}
                data-active={active ? 'true' : undefined}
                data-selected={chosen ? 'true' : undefined}
                onMouseEnter={() => onHoverIndex(idx)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => onPickSkill(sk)}
              >
                <span className="fg-ac-lead-icon fg-ac-lead-icon--skill">
                  <InlineTokenGlyph token={{ kind: 'skill', id: sk.id, label: sk.name }} size={14} />
                </span>
                <span className="fg-ac-title">{sk.name || sk.id}</span>
                {sk.description && <span className="fg-ac-desc">{sk.description}</span>}
                <span className="fg-ac-badge" data-skill-badge={badge.label}>
                  <ShellIcon name={badge.icon} />
                  <span>{badge.label}</span>
                </span>
              </button>
            );
          })
        )
      ) : mode === 'asof' ? (
        <>
          {asOfPresets.map((preset, idx) => {
            const active = idx === activeIndex;
            return (
              <button
                key={preset.id}
                type="button"
                role="option"
                aria-selected={active}
                className="fg-ac-row"
                data-ac-index={idx}
                data-asof-preset={preset.date}
                data-active={active ? 'true' : undefined}
                onMouseEnter={() => onHoverIndex(idx)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => onPickAsOfPreset(preset)}
              >
                <span className="fg-ac-lead-icon fg-ac-lead-icon--asof">
                  <InlineTokenGlyph token={{ kind: 'asof', date: preset.date, label: preset.label }} size={14} />
                </span>
                <span className="fg-ac-title">{preset.name}</span>
                <span className="fg-ac-desc is-num">{preset.date}</span>
                <span className="fg-ac-badge">历史时点</span>
              </button>
            );
          })}
          <p className="fg-ac-hint">支持直接输入 YYYY-MM-DD / YYYYMMDD / YYYY/MM/DD（合法历史日期自动成块）</p>
        </>
      ) : commands.length === 0 ? (
        <p className="fg-ac-empty">未找到匹配指令</p>
      ) : (
        commands.map((cmd, idx) => {
          const active = idx === activeIndex;
          return (
            <button
              key={cmd.id}
              type="button"
              role="option"
              aria-selected={active}
              className="fg-ac-row"
              data-ac-index={idx}
              data-slash-option={cmd.id}
              data-active={active ? 'true' : undefined}
              onMouseEnter={() => onHoverIndex(idx)}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onRunCommand(cmd.id)}
            >
              <span className="fg-ac-title">{cmd.command}</span>
              <span className="fg-ac-desc">{cmd.description}</span>
            </button>
          );
        })
      )}
    </div>
  );
}

const researchModes = [
  {value:'quick', label:'常规对话'},
  {value:'deep', label:'深度研究'},
  {value:'agent', label:'深度研究'},
];
const labels:Record<string,string> = {completed:'已完成',done:'已完成',success:'已完成',failed:'失败',running:'执行中',in_progress:'执行中',pending:'待处理',cancelled:'已停止',passed:'核验通过',incomplete:'有待核实',invalid:'检查未通过',unavailable:'不可用',limited:'受限',available:'可用',credential_required:'需要授权',blocked_config:'待配置'};
const errorText = (err:unknown)=>err instanceof Error ? err.message : '操作未完成，请重试。';
function sourceNumber(s:Source,i:number) {
  return /^S[1-9]\d*$/.test(s.id)?Number(s.id.slice(1)):i+1;
}

const citationPattern=/\[(S\d+|(?:dataset|file):[^\]\s]+)\]/;

// Only strip complete trailing bibliographies / redundant appendix lists when Research Space already shows them.
// Keep mid-report prose, code blocks, and raw exports intact.
function stripTrailingAppendixSections(text:string,hasRefs:boolean,hasFiles:boolean):string {
  if(!hasRefs && !hasFiles)return text;
  const lines=text.split(/\r?\n/);
  let inFence=false;
  const headingIndices:number[]=[];
  for(let i=0;i<lines.length;i++){
    if(/^\s*(```|~~~)/.test(lines[i])){inFence=!inFence;continue;}
    if(!inFence && /^#{1,6}\s+/.test(lines[i]))headingIndices.push(i);
  }
  let cutEnd=lines.length;
  for(let h=headingIndices.length-1;h>=0;h--){
    const idx=headingIndices[h];
    const heading=lines[idx].replace(/^#{1,6}\s+/,'').replace(/[：:]\s*$/,'').trim();
    const isWebAppendix=hasRefs && /^(?:外部网页来源(?:（[^）]*）|\([^)]*\))?|网页来源(?:（[^）]*）|\([^)]*\))?|外部参考链接|参考网页)$/.test(heading);
    const isFilesAppendix=hasFiles && /^(?:交付文件|产物清单|工作区文件|输出文件|生成文件|附件清单)(?:（[^）]*）|\([^)]*\))?$/.test(heading);
    if(!isWebAppendix && !isFilesAppendix)break;
    const bodyLines=lines.slice(idx+1,cutEnd).map(l=>l.trim()).filter(Boolean);
    if(!bodyLines.length){cutEnd=idx;continue;}
    const looksLikeList=bodyLines.every(l=>/^([-*+]\s|\d+[.)]\s|\|)/.test(l));
    const hasUrlsOrFiles=isWebAppendix
      ? bodyLines.some(l=>/https?:\/\//i.test(l))
      : bodyLines.some(l=>/\b(?:artifacts|uploads|references)\/|\.(?:png|csv|xlsx?|py|md|pdf|docx|json)\b/i.test(l));
    if(looksLikeList && hasUrlsOrFiles){
      cutEnd=idx;
      continue;
    }
    break;
  }
  return cutEnd<lines.length ? lines.slice(0,cutEnd).join('\n').trim() : text;
}

function splitSources(text:string,refs:Source[],hasWorkspaceFiles=false) {
  const details=new Map<number,string>();
  const cleanedTail=stripTrailingAppendixSections(text,refs.length>0,hasWorkspaceFiles);
  const original={text:cleanedTail,details};
  const lines=cleanedTail.split(/\r?\n/);
  const start=lines.findIndex(line=>/^#{1,6}\s+(来源|来源与证据范围|参考来源|参考资料)\s*[：:]?\s*$/.test(line));
  if(start<0 || lines.slice(0,start).some(line=>/^\s*(```|~~~)/.test(line)))return original;
  const ids=new Set(refs.map(item=>item.id));
  const entries=new Map<number,string>();
  let end=start+1;
  for(;end<lines.length;end++){
    const line=lines[end];
    if(!line.trim())continue;
    const match=line.match(/^[-*+]\s+(?:\*\*)?\[S([1-9]\d*)\](?:\*\*)?\s+(.+)$/);
    if(!match){
      if(/^\s*(?:[-*+]\s|\d+[.)]\s|\[S|\s)/.test(line))return original;
      break;
    }
    const n=Number(match[1]);
    if(!ids.has('S'+match[1]) || entries.has(n) || citationPattern.test(match[2]))return original;
    entries.set(n,match[2]);
  }
  if(!entries.size)return original;
  const withoutBib=[...lines.slice(0,start),'',...lines.slice(end)].join('\n').trim();
  return {text:stripTrailingAppendixSections(withoutBib,refs.length>0,hasWorkspaceFiles),details:entries};
}

function SourceCard({item,n,t,focused,historyId,detail}:{detail?:string;item:Source;n:number;t:TerminalModel;focused:boolean;historyId?:string}) {
  const [rows,setRows]=useState<Record<string,unknown>[]>();
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState('');
  const [expanded,setExpanded]=useState(false);
  const url=sanitizeHref(item.url);
  async function inspect() {
    if(rows || !item.datasetId){setExpanded(!expanded);return;}
    setLoading(true);setError('');
    try{
      const result=await t.queryRows(item.datasetId,historyId,item.row_offset);
      if(!result.length)throw new Error('这条快照记录暂时无法读取。');
      setRows(result);setExpanded(true);
    }
    catch(e){setError(errorText(e));t.log('source_unavailable');}
    finally{setLoading(false);}
  }
  const label=item.provider==='ext_alphadesk'?'AlphaDesk':item.provider;
  const kindBadge=item.sourceKind==='datahub'
    ? <Badge size="sm" tone="info" className="fg-source-kind" data-source-kind="datahub">DataHub</Badge>
    : item.sourceKind==='web'
      ? <Badge size="sm" tone="warning" className="fg-source-kind" data-source-kind="web">外部网页</Badge>
      : item.sourceKind==='document'
        ? <Badge size="sm" tone="neutral" className="fg-source-kind" data-source-kind="document">文档</Badge>
        : null;
  const metaParts=[item.channel,label,item.asof,item.accessedAt?`访问时间 ${item.accessedAt}`:''].filter(v=>v && v!==item.title);
  return <li id={'fg-source-'+n} tabIndex={-1} data-active={focused} data-source-kind={item.sourceKind || undefined}>
    <span className="fg-source-id" aria-label={'S'+n}>S{n}</span>
    <div className="fg-source-body" data-snapshot={Boolean(item.datasetId)}>
      <div className="fg-source-head">
        <strong>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{item.title || item.id}{item.sourceKind==='web' && <ShellIcon name="externalLink"/>}</a> : item.title || item.id}</strong>
        {kindBadge}
      </div>

      {detail ? <details className="fg-source-detail">
        <summary>{detail.split(/\s+·\s+/).filter(part=>/日期|时间|截至|核验|验证|\d{4}-\d\d-/.test(part)).join(' · ') || '来源详情'}</summary>
        <small>{[item.channel,label].filter(v=>v && !detail.includes(v)).join(' · ')}</small>
        <p>{detail}</p>
        {item.asof && <small>来源时间 {item.asof}</small>}
      </details> : <small className="fg-ref-meta">{metaParts.join(' · ')}</small>}
      {item.excerpt && <p>{item.excerpt}</p>}
      {item.datasetId && <Button size="sm" variant="ghost" className="fg-preview-data" aria-label={expanded?'收起数据':'查看数据'} data-tooltip={expanded?'收起数据':'查看数据'} pending={loading} onClick={()=>void inspect()}>
        {expanded?'收起':'查看'}</Button>}
      {error && <small role="alert">{error}</small>}
      {expanded && rows && <div className="fg-source-rows"><small>{item.row_offset===undefined?'快照前 '+rows.length+' 条':'原始快照第 '+(item.row_offset+1)+' 条'}</small>
        <pre>{JSON.stringify(rows,null,2)}</pre></div>}
    </div>
  </li>;
}

function formatMetaDuration(durationMs?:number|null) {
  if(typeof durationMs!=='number' || !Number.isFinite(durationMs) || durationMs<0)return '--';
  return durationMs<1000?`${Math.round(durationMs)}ms`:`${(durationMs/1000).toFixed(1)}s`;
}

function formatMetaTokensSummary(usage?:TurnTokenUsage|null) {
  if(!usage)return '';
  const input=typeof usage.inputTokens==='number' && Number.isFinite(usage.inputTokens) ? usage.inputTokens : null;
  const output=typeof usage.outputTokens==='number' && Number.isFinite(usage.outputTokens) ? usage.outputTokens : null;
  const total=typeof usage.totalTokens==='number' && Number.isFinite(usage.totalTokens) ? usage.totalTokens : null;
  const fmt=(n:number)=>n.toLocaleString('en-US');
  if(input!==null || output!==null){
    return `Token ${input!==null?fmt(input):'--'} / ${output!==null?fmt(output):'--'}`;
  }
  if(total!==null)return `Token ${fmt(total)}`;
  return '';
}

function collabBranchStateBadge(status?:string):{label:string;tone:'neutral'|'success'|'warning'|'danger'} {
  const key=(status || 'pending').toLowerCase();
  if(key==='running' || key==='in_progress')return {label:'工作中',tone:'neutral'};
  if(key==='completed' || key==='done')return {label:'已完成',tone:'success'};
  if(key==='failed')return {label:'失败降级',tone:'danger'};
  if(key==='cancelled')return {label:'已停止',tone:'warning'};
  return {label:'等待中',tone:'neutral'};
}

function formatWorkedDuration(durationMs?:number|null) {
  if(typeof durationMs!=='number' || !Number.isFinite(durationMs) || durationMs<=0)return '';
  const totalSec=Math.max(1,Math.round(durationMs/1000));
  if(totalSec<60)return `${(durationMs/1000).toFixed(1)} 秒`;
  const mins=Math.floor(totalSec/60);
  const secs=totalSec%60;
  return secs>0?`${mins} 分 ${secs} 秒`:`${mins} 分钟`;
}

function formatLiveTimer(elapsedSec:number) {
  const safe=Math.max(0,Math.floor(elapsedSec));
  const mins=String(Math.floor(safe/60)).padStart(2,'0');
  const secs=String(safe%60).padStart(2,'0');
  return `${mins}:${secs}`;
}

function parseTimestampMs(rawTs?:string|number|null):number|null {
  if(rawTs===undefined || rawTs===null || rawTs==='')return null;
  if(typeof rawTs==='number' && Number.isFinite(rawTs))return rawTs>1e12 ? rawTs : rawTs*1000;
  const s=String(rawTs).trim();
  if(!s)return null;
  if(/^\d+(?:\.\d+)?$/.test(s)){
    const n=Number(s);
    if(Number.isFinite(n))return n>1e12 ? n : n*1000;
  }
  const ms=Date.parse(s);
  return Number.isNaN(ms) ? null : ms;
}

function formatCompletedClock(rawTs?:string|number|null) {
  const ms=parseTimestampMs(rawTs);
  if(ms===null)return '';
  const dt=new Date(ms);
  return dt.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false});
}

function formatUserMessageTime(rawTs?:string|number|null,offsetMs=0) {
  const baseMs=parseTimestampMs(rawTs);
  if(baseMs===null)return '';
  const dt=new Date(baseMs+(Number.isFinite(offsetMs) && offsetMs>0 ? offsetMs : 0));
  const month=dt.getMonth()+1;
  const day=dt.getDate();
  const hh=String(dt.getHours()).padStart(2,'0');
  const mm=String(dt.getMinutes()).padStart(2,'0');
  return `${month}月${day}日 ${hh}:${mm}`;
}

function inlineTokensToComposerSegments(tokens?:InlineTokenPayload[],fallbackText=''):{segments:ComposerSegment[];hasPlan:boolean;asOfDate:string} {
  if(!tokens || !tokens.length){
    return {
      segments:fallbackText ? [{kind:'text',text:fallbackText}] : [],
      hasPlan:false,
      asOfDate:'',
    };
  }
  let hasPlan=false;
  let asOfDate='';
  const segs:ComposerSegment[]=[];
  for(const tok of tokens){
    if(tok.kind==='plan'){
      hasPlan=true;
      continue;
    }
    if(tok.kind==='asof' && tok.date){
      asOfDate=tok.date;
    }
    segs.push({...tok});
  }
  const normalized=normalizeSegments(segs);
  return {
    segments:normalized.length ? normalized : (fallbackText ? [{kind:'text',text:fallbackText}] : []),
    hasPlan,
    asOfDate,
  };
}

function formatCliErrorBanner(rawError:string):{title:string;detail:string;raw:string;needsAgentSettings:boolean}|null {
  const raw=rawError.trim();
  if(!raw)return null;
  if(/MISSING_CREDENTIAL|ANTHROPIC_API_KEY|OPENAI_API_KEY|DEEPSEEK_API_KEY|api[_ ]?key.*missing|未配置.*凭据/i.test(raw)){
    return {title:'外部 Agent 凭据未配置或已失效',detail:'请在「设置 → 外部 Agent」检查 API Key 或重新登录对应 CLI 工具。',raw,needsAgentSettings:true};
  }
  if(/ENOENT|command not found|missing_binary|not installed|未安装|未检测到.*CLI/i.test(raw)){
    return {title:'未检测到外部 Agent CLI 可执行文件',detail:'请确认本机已安装对应 CLI，或在「设置 → 外部 Agent」中检查命令路径并重新探测。',raw,needsAgentSettings:true};
  }
  if(/HTTP\s*40[13]|unauthorized|authentication|invalid[_ ]?api[_ ]?key|token expired|login required|认证失败|登录已过期/i.test(raw)){
    return {title:'外部 Agent 认证失效或权限不足',detail:'当前外部 Agent 登录态已过期或无模型权限，请在「设置 → 外部 Agent」重新探测或更新凭据。',raw,needsAgentSettings:true};
  }
  if(/HTTP\s*429|rate[_ ]?limit|quota|insufficient_quota|billing|额度不足|限流/i.test(raw)){
    return {title:'外部 Agent 额度不足或触发限流',detail:'当前模型请求达到限流或配额上限，可切换其他底座/模型后重试本轮。',raw,needsAgentSettings:true};
  }
  if(/timeout|timed out|deadline exceeded|执行超时/i.test(raw)){
    return {title:'外部 Agent 执行超时',detail:'已保留已完成步骤与中间产物，可适当缩小研究范围或直接重试本轮。',raw,needsAgentSettings:false};
  }
  if(/ECONNREFUSED|unreachable|connect error|network error|connection reset/i.test(raw)){
    return {title:'无法连接外部 Agent 服务',detail:'请检查本地服务或网络代理状态，并在「设置 → 外部 Agent」重新探测连接。',raw,needsAgentSettings:true};
  }
  return {title:'本轮研究未完成',detail:raw,raw,needsAgentSettings:false};
}

function workspaceFileIcon(name:string, mime?:string) {
  const lower=name.toLowerCase();
  if((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/.test(lower))return 'image';
  if(/\.(py|js|mjs|ts|tsx|json|sh|sql)$/.test(lower))return 'code';
  if(/\.(csv|xlsx?|tsv)$/.test(lower))return 'table';
  return 'document';
}

function formatFileSize(bytes?:number|null) {
  if(typeof bytes!=='number' || !Number.isFinite(bytes) || bytes<0)return '';
  if(bytes<1024)return `${bytes} B`;
  if(bytes<1024*1024)return `${(bytes/1024).toFixed(1)} KB`;
  return `${(bytes/(1024*1024)).toFixed(1)} MB`;
}

const categoryLabels:Record<string,string>={uploads:'上传',references:'引用',artifacts:'产出'};

function WorkspaceFileRow({file}:{file:WorkspaceFile}) {
  const [open,setOpen]=useState(false);
  const [previewText,setPreviewText]=useState<string|null>(null);
  const [previewError,setPreviewError]=useState('');
  const [loadingPreview,setLoadingPreview]=useState(false);
  const previewHref=sanitizeHref(file.previewUrl);
  const downloadHref=sanitizeHref(file.downloadUrl || file.previewUrl);
  const isImage=(file.mimeType && file.mimeType.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/i.test(file.name);
  const isTextPreviewable=!isImage && /\.(md|txt|py|csv|json|js|mjs|ts|tsx|log|yaml|yml|sql|html|css)$/i.test(file.name);

  async function togglePreview() {
    if(open){setOpen(false);return;}
    setOpen(true);
    if(isImage || !isTextPreviewable || previewText!==null || !previewHref)return;
    setLoadingPreview(true);setPreviewError('');
    try{
      const res=await fetch(previewHref,{credentials:'same-origin'});
      if(!res.ok)throw new Error(`无法预览（HTTP ${res.status}）`);
      setPreviewText((await res.text()).slice(0,24000));
    }catch(err){setPreviewError(errorText(err));}
    finally{setLoadingPreview(false);}
  }

  return <li className="fg-workspace-file-row" data-workspace-file={file.path}>
    <div className="fg-workspace-file-head">
      <ShellIcon name={workspaceFileIcon(file.name,file.mimeType)}/>
      <span className="fg-workspace-file-name" data-tooltip={file.path}>{file.name}</span>
      <Badge size="sm" tone="neutral">{categoryLabels[file.category] || file.category}</Badge>
      {formatFileSize(file.sizeBytes) && <small className="is-num">{formatFileSize(file.sizeBytes)}</small>}
      <div className="fg-workspace-file-actions">
        {previewHref && (isImage || isTextPreviewable) && <Button size="sm" variant="ghost" aria-expanded={open} pending={loadingPreview} onClick={()=>void togglePreview()}>
          {open?'收起':'预览'}
        </Button>}
        {downloadHref && <a className="rwb-button" data-variant="ghost" data-size="sm" href={downloadHref} download={file.name} aria-label={`下载 ${file.name}`} data-tooltip="下载">
          <ShellIcon name="download"/>
        </a>}
      </div>
    </div>
    {open && <div className="fg-workspace-preview">
      {isImage && previewHref && <img src={previewHref} alt={file.name}/>}
      {previewError && <small role="alert" className="fg-error">{previewError}</small>}
      {!isImage && previewText!==null && <pre>{previewText}</pre>}
    </div>}
  </li>;
}

const kinds:Record<string,string>={'金融数据库':'基础数据库','宏观数据库':'基础数据库','公告资讯':'研究调研','指标':'基础数据库'};
function toolGroup(s:Step) {
  if(s.group)return kinds[s.group]||s.group;
  if(/news|announcements|intel|reports|transcript|wechat/.test(s.name||''))return '研究调研';
  if(/skill|agent|strategy|glossary|framework|pressure|signal/.test((s.name||'')+(s.hint||'')))return '研究洞察';
  return '基础数据库';
}
function toolQuery(s:Step) {
  if(s.hint)return s.hint;
  try {
    const a=JSON.parse(s.args || '{}');
    const query=a.query || a.keyword || a.code || a.codes || a.asset || a.assets || a.symbol || a.series || a.index || a.metric || a.dataset || s.title;
    return Array.isArray(query)?query.join('、'):String(query);
  } catch {return s.title;}
}
function durationLabel(ms?:number) {
  if(ms===undefined || !Number.isFinite(ms) || ms<0)return '';
  return ms<1000?`${ms} 毫秒`:`${(ms/1000).toFixed(1)} 秒`;
}
function StepLine({step:s,m2Mode=false,onInspectInActivity}:{step:Step;m2Mode?:boolean;onInspectInActivity?:(step:Step)=>void}) {
  const [expanded,setExpanded]=useState(false);
  const query=toolQuery(s);
  const visual=classifyStepVisual(s,{legacyAlphaDesk:!m2Mode});
  const isRunning=s.status==='running' || s.status==='in_progress';
  const iconName=isRunning?'loaderDashed':visual.icon;
  if(s.kind==='summary'||s.kind==='note')return <div className="fg-intro">{s.detail || s.title}</div>;
  const special=s.name && /^(research_|skill|subagent|ask_user|rwb_record)/.test(s.name);
  const displayQuery=s.kind==='file' && !m2Mode
    ? '完成'+s.title.replace(/^新建 /,'创建文件 ').replace(/^更新 /,'修改文件 ')
    : (visual.cleanTitle && visual.cleanTitle !== s.title ? visual.cleanTitle : query);
  const canJumpToActivity = Boolean(m2Mode && onInspectInActivity && s.kind !== 'thinking');
  return <div className="fg-step" data-status={s.status} data-kind={s.kind || 'tool'} data-step-icon={iconName}>
    <Button variant="ghost" size="sm" aria-expanded={canJumpToActivity ? undefined : expanded}
      onClick={()=>{
        if(canJumpToActivity){
          onInspectInActivity?.(s);
        } else {
          setExpanded(!expanded);
        }
      }}
      data-tooltip={canJumpToActivity ? '在右侧活动面板查看详情' : [s.kind==='thinking'?'思考过程':toolGroup(s),s.name,query,s.reason].filter(Boolean).join(' · ')}>
      <ShellIcon name={iconName}/>
      {s.kind==='thinking' ? <span className="fg-step-query">{s.title || '思考过程'}</span>
        : s.kind==='tool' && !special ? <>
        {visual.verb && <span>{visual.verb}</span>}<span className="fg-step-query">{displayQuery}</span>
      </> : <>
        {m2Mode && visual.verb && <span>{visual.verb}</span>}<span className="fg-step-query">{displayQuery}</span>
      </>}
      {s.reason && s.reason!=='未确认完成' && <span className="fg-reason">{s.reason}</span>}
      {(s.agentLabel || s.collabBranchId) && (() => {
        const { display, full } = compactAgentBadgeLabel(s.agentLabel, s.harnessId, s.collabBranchId);
        return display ? (
          <span className="fg-branch-badge" data-branch-badge={full} title={full}>
            {s.harnessId && <ProviderIcon id={s.harnessId} size={12} />}
            <span>{display}</span>
          </span>
        ) : null;
      })()}
      {(s.kind==='tool' || s.kind==='step') && durationLabel(s.ms) && <span className="fg-elapsed">{durationLabel(s.ms)}</span>}
    </Button>
    {expanded && <div className="fg-detail">
      <strong>{s.name || s.title}</strong> · {labels[s.status] || s.status}
      {s.kind==='tool' && <> · {toolGroup(s)}</>}
      {s.args && s.args!=='{}' && <pre>{s.args}</pre>}{s.detail && <div className="fg-step-body">{s.detail}</div>}
    </div>}
  </div>;
}
function Activity({steps,m2Mode=false}:{steps:Step[];m2Mode?:boolean}) {
  return <div className="fg-steps">{steps.map((s,i)=><StepLine key={s.callId||s.seq||i} step={s} m2Mode={m2Mode}/>)}</div>;
}
const GENERIC_THINKING_RE=/^(?:推理思考|思考过程|思考中|thinking|reasoning|分析中)\.{0,3}$/i;

function isEmptyGenericThinking(item:{kind?:string;title?:string;summary?:string;detail?:string}) {
  if((item.kind || '').toLowerCase()!=='thinking')return false;
  const text=(item.summary || item.title || '').trim();
  const detail=(item.detail || '').trim();
  if(detail)return false;
  return !text || GENERIC_THINKING_RE.test(text);
}

type TimelineGroupCategory='tool'|'command'|'file_write'|'file_read'|'web_search'|'skill'|'thinking'|'mixed';

function timelineActionCategory(item:ResearchTimelineItem):TimelineGroupCategory {
  const kind=(item.kind || '').toLowerCase();
  const tool=(item.innerToolName || item.toolName || '').toLowerCase();
  if(kind==='thinking')return 'thinking';
  if(kind==='skill' || item.skillId || item.skillName)return 'skill';
  if(kind==='command' || /^(exec|bash|shell|run_command|execute_command)$/.test(tool))return 'command';
  if(kind==='file_write' || /^(write|edit|multiedit|write_file|edit_file|create_file|update_file|apply_patch)$/.test(tool))return 'file_write';
  if(kind==='file_read' || /^(read|read_file|view_file|cat|head|grep|glob|ls|list_dir)$/.test(tool))return 'file_read';
  if(kind==='web_search' || /web_?search|web_?fetch|tavily|search_web/.test(tool))return 'web_search';
  return 'tool';
}

function timelineItemToStep(item:ResearchTimelineItem):Step {
  return {
    callId:item.id,
    seq:item.seq,
    kind:item.kind==='thinking'?'thinking':item.kind==='skill'?'skill':item.kind==='command'?'command':item.kind==='file_write'?'file_write':item.kind==='file_read'?'file_read':item.kind==='web_search'?'web_search':'tool',
    name:item.innerToolName || item.toolName || '',
    innerToolName:item.innerToolName,
    skillId:item.skillId,
    skillName:item.skillName,
    title:item.summary || item.innerToolName || item.toolName || '执行步骤',
    status:item.status || 'completed',
    args:item.args,
    detail:item.detail,
    ms:item.durationMs,
    turnId:item.turnId,
    collabBranchId:item.collabBranchId,
    agentLabel:item.agentLabel,
    harnessId:item.harnessId,
    modelId:item.modelId,
  };
}

function stepToTimelineItem(s:Step,idx:number):ResearchTimelineItem {
  const unwrapped=unwrapStepDisplay(s);
  const rawKind=(s.kind || 'tool').toLowerCase();
  const kind=rawKind==='thinking'?'thinking'
    :rawKind==='skill'||unwrapped.skillName?'skill'
      :rawKind==='file'?'file_write'
        :rawKind==='tool'?'tool_call'
          :rawKind;
  return {
    id:s.callId || `step-${s.seq || idx+1}`,
    seq:s.seq || idx+1,
    turnId:s.turnId,
    type:'action',
    kind,
    toolName:unwrapped.realToolName || s.name,
    innerToolName:s.innerToolName || unwrapped.realToolName,
    skillId:s.skillId,
    skillName:s.skillName || unwrapped.skillName,
    status:s.status || 'completed',
    summary:unwrapped.displayLabel || s.title,
    detail:s.detail,
    args:s.args,
    durationMs:s.ms,
    collabBranchId:s.collabBranchId,
    agentLabel:s.agentLabel,
    harnessId:s.harnessId,
    modelId:s.modelId,
  };
}

type TimelineRenderBlock=
  | {type:'narration';key:string;item:ResearchTimelineItem}
  | {type:'milestone';key:string;item:ResearchTimelineItem}
  | {type:'single';key:string;item:ResearchTimelineItem}
  | {type:'group';key:string;category:TimelineGroupCategory;items:ResearchTimelineItem[]};

function groupTimelineBlocks(items:ResearchTimelineItem[]):TimelineRenderBlock[] {
  const filtered=items.filter(item=>item.type!=='final_answer' && item.kind!=='final_answer' && !isEmptyGenericThinking(item));
  const blocks:TimelineRenderBlock[]=[];
  let pendingItems:ResearchTimelineItem[]=[];
  let pendingCats:TimelineGroupCategory[]=[];

  const flushPending=()=>{
    if(!pendingItems.length)return;
    if(pendingItems.length===1){
      blocks.push({type:'single',key:pendingItems[0].id,item:pendingItems[0]});
    }else{
      const uniqueCats=Array.from(new Set(pendingCats));
      const groupCategory:TimelineGroupCategory=uniqueCats.length===1 ? uniqueCats[0] : 'mixed';
      blocks.push({
        type:'group',
        key:`grp-${pendingItems[0].id}-${pendingItems.length}`,
        category:groupCategory,
        items:[...pendingItems],
      });
    }
    pendingItems=[];
    pendingCats=[];
  };

  for(const item of filtered){
    if(item.type==='narration' || item.kind==='narration'){
      flushPending();
      if(item.summary?.trim()){
        blocks.push({type:'narration',key:item.id,item});
      }
      continue;
    }
    if(item.type==='system_milestone' || ['compaction','handoff','steer','collab_plan','collab_synthesis'].includes((item.kind||'').toLowerCase())){
      flushPending();
      blocks.push({type:'milestone',key:item.id,item});
      continue;
    }
    const cat=timelineActionCategory(item);
    if(cat==='thinking' || cat==='skill'){
      flushPending();
      blocks.push({type:'single',key:item.id,item});
      continue;
    }
    pendingItems.push(item);
    pendingCats.push(cat);
  }
  flushPending();
  return blocks;
}

function summarizeCategoryClause(category:TimelineGroupCategory,items:ResearchTimelineItem[],hasRunning:boolean):string {
  const count=items.length;
  const names=Array.from(new Set(items.map(it=>it.skillName || it.innerToolName || it.toolName || it.summary).filter(Boolean)));
  const preview=names.slice(0,2).join('、');
  if(category==='command'){
    return hasRunning?`正在运行 ${count} 条命令`:`已运行 ${count} 条命令`;
  }
  if(category==='file_write'){
    return hasRunning?`正在更改 ${count} 个文件`:`已更改 ${count} 个文件`;
  }
  if(category==='file_read'){
    return hasRunning?`正在读取 ${count} 个文件`:`已读取 ${count} 个文件`;
  }
  if(category==='web_search'){
    return hasRunning?`正在联网搜索 ${count} 次`:`已联网搜索 ${count} 次`;
  }
  if(category==='skill'){
    return preview?`已调用技能 · ${preview}${names.length>2?` 等 ${count} 项`:''}`:`已调用 ${count} 项技能`;
  }
  return preview?`已调用 ${preview} 等 ${count} 项工具`:`已调用 ${count} 项工具`;
}

function summarizeActionGroup(category:TimelineGroupCategory,items:ResearchTimelineItem[]):{icon:string;label:string} {
  const hasRunning=items.some(it=>it.status==='running' || it.status==='in_progress');
  if(category==='mixed'){
    const buckets=new Map<TimelineGroupCategory,ResearchTimelineItem[]>();
    for(const it of items){
      const c=timelineActionCategory(it);
      const list=buckets.get(c) || [];
      list.push(it);
      buckets.set(c,list);
    }
    const clauses=Array.from(buckets.entries()).map(([c,list])=>
      summarizeCategoryClause(c,list,list.some(it=>it.status==='running' || it.status==='in_progress')),
    );
    const primaryCat=Array.from(buckets.keys())[0];
    const icon=hasRunning?'loaderDashed':primaryCat==='file_write'?'fileEdit':primaryCat==='command'?'hammer':'hammer';
    return {icon,label:clauses.join(' 和 ')};
  }
  const label=summarizeCategoryClause(category,items,hasRunning);
  if(category==='command')return {icon:hasRunning?'loaderDashed':'terminal',label};
  if(category==='file_write')return {icon:hasRunning?'loaderDashed':'fileEdit',label};
  if(category==='file_read')return {icon:hasRunning?'loaderDashed':'eye',label};
  if(category==='web_search')return {icon:hasRunning?'loaderDashed':'globe',label};
  if(category==='skill')return {icon:hasRunning?'loaderDashed':'bookOpen',label};
  const hasDatahub=items.some(it=>/rwb_|search_assets|get_stock_|get_index_|search_announcements|search_research_reports|get_financial_news|datahub|pit_/i.test(`${it.innerToolName||''} ${it.toolName||''}`));
  return {icon:hasRunning?'loaderDashed':hasDatahub?'database':'hammer',label};
}

function TimelineActionGroup({category,items,onInspectInActivity}:{category:TimelineGroupCategory;items:ResearchTimelineItem[];onInspectInActivity?:(step:Step)=>void}) {
  const [open,setOpen]=useState(false);
  const {icon,label}=summarizeActionGroup(category,items);
  const failedCount=items.filter(it=>it.status==='failed').length;
  const groupClock=formatCompletedClock(items.at(-1)?.createdAt);
  return <div className="fg-tl-group" data-tl-group={category} data-open={open || undefined}>
    <button type="button" className="fg-tl-group-trigger" aria-expanded={open} data-step-icon={icon} onClick={()=>setOpen(v=>!v)}>
      <ShellIcon name={icon}/>
      <span className="fg-tl-group-label">{label}</span>
      {failedCount>0 && <span className="fg-tl-group-fail is-num">{failedCount} 项失败</span>}
      {groupClock && <time className="fg-tl-group-ts is-num">{groupClock}</time>}
    </button>
    {open && <div className="fg-tl-group-items">
      {items.map((item,idx)=><StepLine key={item.id || idx} step={timelineItemToStep(item)} m2Mode onInspectInActivity={onInspectInActivity}/>)}
    </div>}
  </div>;
}

function CollaborationTimelineTrack({
  meta,
  onOpenBranch,
  onOpenNotes,
}:{
  meta:CollaborationMeta;
  onOpenBranch?:(branchId:string)=>void;
  onOpenNotes?:()=>void;
}) {
  const [listOpen, setListOpen] = useState(true);
  const leadName=cleanHarnessDisplayName(meta.lead?.harnessName || meta.lead?.harnessId || '') || '主底座';
  const leadId=meta.lead?.harnessId || 'custom';
  const branches:CollaborationBranchState[]=meta.branches || [];
  const failedBranches=branches.filter(b=>b.status==='failed');
  const failedIds=meta.failedBranches?.length ? meta.failedBranches : failedBranches.map(b=>b.collabBranchId);
  const doneCount=branches.filter(b=>b.status==='completed').length;
  const runningCount=branches.filter(b=>b.status==='running' || b.status==='in_progress').length;
  const dispatchMode=meta.dispatchMode || 'multi_harness';
  const isSubagentSwarm = dispatchMode === 'outline_parallel' || dispatchMode === 'dynamic_subagents';
  const showSynthesis=Boolean(
    meta.stage==='synthesis' ||
    meta.stage==='completed' ||
    meta.synthesisStatus,
  );
  const synthStatus=(meta.synthesisStatus || (meta.stage==='completed' ? 'completed' : 'running')).toLowerCase();
  const synthLabel=synthStatus==='completed'
    ? (failedIds.length>0 ? `已完成汇总（已披露 ${failedIds.length} 路失败降级）` : '已完成总智能体汇总')
    : synthStatus==='failed'
      ? '汇总失败'
      : synthStatus==='cancelled'
        ? '汇总已停止'
        : '总智能体正在汇总各分支结论…';

  // Swarm / Teamwork minimalist monochrome checklist for subagent parallel turns (metrics live in Session Inspector)
  if (isSubagentSwarm) {
    const swarmTitle = dispatchMode === 'outline_parallel' ? '分章协作' : '子智能体协作';
    const activeBranch = branches.find(b => b.status === 'running' || b.status === 'in_progress');
    const swarmHint = runningCount > 1
      ? `${runningCount} 路并行推进中`
      : runningCount === 1 && activeBranch
        ? (activeBranch.taskTitle || activeBranch.agentLabel || '推进中')
        : showSynthesis && synthStatus === 'running'
          ? '正在汇总结论'
          : '';
    return (
      <div
        className="fg-collab-track fg-collab-swarm"
        data-collab-timeline="true"
        data-collab-mode={dispatchMode}
        data-collab-stage={meta.stage || 'plan'}
        data-expanded={listOpen ? 'true' : 'false'}
      >
        <div className="fg-stream-todo-bar" data-collab-milestone="plan">
          <button
            type="button"
            className="fg-stream-todo-toggle"
            aria-expanded={listOpen}
            onClick={() => setListOpen(prev => !prev)}
          >
            <ShellIcon name="network" className="ui-icon fg-stream-todo-lead-icon" />
            <span className="fg-stream-todo-title">{swarmTitle}</span>
            <span className="fg-stream-todo-count is-num">{doneCount}/{branches.length}</span>
            {swarmHint && (
              <span className="fg-stream-todo-current" data-tooltip={swarmHint}>
                <span className="fg-stream-todo-dot" aria-hidden="true">·</span>
                <span className="fg-stream-todo-current-text">{swarmHint}</span>
              </span>
            )}
            <ShellIcon
              name={listOpen ? 'chevronDown' : 'chevronRight'}
              className="ui-icon fg-stream-todo-chev fg-stream-todo-head-chev"
            />
          </button>
          {onOpenNotes && (
            <button
              type="button"
              className="fg-stream-todo-open"
              onClick={onOpenNotes}
              data-tooltip="在右侧笔记面板查看研究清单与专题笔记"
            >
              笔记
            </button>
          )}
        </div>

        {listOpen && branches.length > 0 && (
          <ul className="fg-collab-swarm-list">
            {branches.map((branch) => {
              const isDone = branch.status === 'completed';
              const isRunning = branch.status === 'running' || branch.status === 'in_progress';
              const isFailed = branch.status === 'failed';
              const cleanName = cleanHarnessDisplayName(branch.harnessName || branch.agentLabel || branch.harnessId) || '子智能体';
              const displayTitle = branch.taskTitle || branch.agentLabel || cleanName;
              const liveAction = isRunning && branch.currentAction ? branch.currentAction : '';
              return (
                <li
                  key={branch.collabBranchId}
                  className="fg-collab-swarm-item"
                  data-collab-branch={branch.collabBranchId}
                  data-branch-status={branch.status}
                  data-done={isDone ? 'true' : 'false'}
                  data-active={isRunning ? 'true' : undefined}
                >
                  <button
                    type="button"
                    className="fg-collab-swarm-btn"
                    disabled={!onOpenBranch}
                    title={onOpenBranch ? '点击查看该子智能体完整执行记录' : undefined}
                    onClick={() => onOpenBranch?.(branch.collabBranchId)}
                  >
                    <span className="fg-stream-todo-state" aria-hidden="true">
                      {isDone ? (
                        <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                      ) : isFailed ? (
                        <ShellIcon name="warning" className="ui-icon fg-inspector-trail-danger" />
                      ) : isRunning ? (
                        <svg className="fg-stream-todo-state-active" viewBox="0 0 16 16" aria-hidden="true">
                          <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                          <circle className="fg-stream-todo-circle-core" cx="8" cy="8" r="2.3" />
                        </svg>
                      ) : (
                        <svg className="fg-stream-todo-state-idle" viewBox="0 0 16 16" aria-hidden="true">
                          <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                        </svg>
                      )}
                    </span>
                    <span className="fg-collab-swarm-title">{displayTitle}</span>
                    {liveAction && (
                      <span className="fg-collab-swarm-live" data-branch-live-action="true">· {liveAction}</span>
                    )}
                    {isFailed && (
                      <span className="fg-collab-swarm-fail" data-branch-state-badge="failed">失败降级</span>
                    )}
                    {onOpenBranch && (
                      <ShellIcon name="chevronRight" className="ui-icon fg-collab-swarm-chev" />
                    )}
                  </button>
                  {isFailed && branch.error && (
                    <div className="fg-collab-branch-error" role="status" data-branch-error="true">
                      <ShellIcon name="warning" />
                      <span>分支失败降级：{branch.error}</span>
                    </div>
                  )}
                </li>
              );
            })}
            {showSynthesis && (
              <li
                className="fg-collab-swarm-item is-synthesis"
                data-collab-milestone="synthesis"
                data-synthesis-status={synthStatus}
                data-done={synthStatus === 'completed' ? 'true' : 'false'}
                data-active={synthStatus === 'running' ? 'true' : undefined}
              >
                <div className="fg-collab-swarm-btn is-static">
                  <span className="fg-stream-todo-state" aria-hidden="true">
                    {synthStatus === 'completed' ? (
                      <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                    ) : synthStatus === 'failed' ? (
                      <ShellIcon name="warning" className="ui-icon fg-inspector-trail-danger" />
                    ) : (
                      <svg className="fg-stream-todo-state-active" viewBox="0 0 16 16" aria-hidden="true">
                        <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                        <circle className="fg-stream-todo-circle-core" cx="8" cy="8" r="2.3" />
                      </svg>
                    )}
                  </span>
                  <span className="fg-collab-swarm-title">{synthLabel}</span>
                </div>
              </li>
            )}
          </ul>
        )}
      </div>
    );
  }

  const stageTitle=`主底座拆解 · ${leadName}`;
  const stageMeta=branches.length>0 ? `派发 ${branches.length} 路并行` : '';
  return (
    <div className="fg-collab-track" data-collab-timeline="true" data-collab-mode={dispatchMode} data-collab-stage={meta.stage || 'plan'}>
      <div className="fg-collab-stage-row" data-collab-milestone="plan">
        <ShellIcon name="network" className="ui-icon fg-collab-stage-icon" />
        <ProviderIcon id={leadId} size={14} />
        <span className="fg-collab-stage-title">{stageTitle}</span>
        {(stageMeta || onOpenNotes) && (
          <span className="fg-collab-stage-right">
            {stageMeta && <span className="fg-collab-stage-meta is-num">{stageMeta}</span>}
            {onOpenNotes && (
              <button
                type="button"
                className="fg-stream-todo-open"
                onClick={onOpenNotes}
                data-tooltip="在右侧笔记面板查看研究清单与专题笔记"
              >
                笔记
              </button>
            )}
          </span>
        )}
      </div>

      {branches.length>0 && (
        <div className="fg-collab-branches">
          {branches.map((branch)=>{
            const st=collabBranchStateBadge(branch.status);
            const cleanName=cleanHarnessDisplayName(branch.harnessName || branch.agentLabel || branch.harnessId) || '子智能体';
            const durText=typeof branch.elapsedMs==='number' && Number.isFinite(branch.elapsedMs) ? formatMetaDuration(branch.elapsedMs) : '';
            const totalTok=typeof branch.usage?.totalTokens==='number' && branch.usage.totalTokens>0
              ? (branch.usage.totalTokens>=1000 ? `${(branch.usage.totalTokens/1000).toFixed(1).replace(/\.0$/,'')}K` : `${branch.usage.totalTokens}`)
              : '';
            const tokText=dispatchMode==='multi_harness' ? formatMetaTokensSummary(branch.usage) : totalTok;
            const stepText=typeof branch.stepCount==='number' && branch.stepCount>0 ? `${branch.stepCount} 步` : '';
            const isRunning=branch.status==='running' || branch.status==='in_progress';
            const isPending=branch.status==='pending' || branch.status==='queued';
            const displayTitle=branch.taskTitle || branch.agentLabel || cleanName;
            const liveAction=(isRunning || isPending) && branch.currentAction ? branch.currentAction : '';
            const showSubtitle=Boolean(branch.role && branch.role !== displayTitle && dispatchMode === 'multi_harness');
            return (
              <div
                key={branch.collabBranchId}
                className={`fg-collab-branch-row${onOpenBranch ? ' is-interactive' : ''}`}
                data-collab-branch={branch.collabBranchId}
                data-branch-status={branch.status}
              >
                <button
                  type="button"
                  className="fg-collab-branch-main fg-collab-branch-btn"
                  disabled={!onOpenBranch}
                  title={onOpenBranch ? '点击查看该子智能体完整执行记录' : undefined}
                  onClick={()=>onOpenBranch?.(branch.collabBranchId)}
                >
                  <ProviderIcon id={branch.harnessId || 'custom'} size={14} className="fg-collab-branch-icon" />
                  <span className="fg-collab-branch-text">
                    <span className="fg-collab-branch-name">{displayTitle}</span>
                    {liveAction && (
                      <span className="fg-collab-branch-live" data-branch-live-action="true">{liveAction}</span>
                    )}
                    {!liveAction && showSubtitle && (
                      <span className="fg-collab-branch-task">{branch.role}</span>
                    )}
                  </span>
                  <span className="fg-collab-branch-right">
                    {isRunning && <ShellIcon name="loaderDashed" className="ui-icon fg-collab-spin" />}
                    {stepText && <span className="fg-collab-branch-metric is-num">{stepText}</span>}
                    <Badge size="sm" tone={st.tone} data-branch-state-badge={branch.status}>{st.label}</Badge>
                    {durText && <span className="fg-collab-branch-metric is-num">{durText}</span>}
                    {tokText && <span className="fg-collab-branch-metric is-num">{tokText}</span>}
                    {onOpenBranch && <ShellIcon name="externalLink" className="ui-icon fg-collab-branch-open" />}
                  </span>
                </button>
                {branch.status==='failed' && branch.error && (
                  <div className="fg-collab-branch-error" role="status" data-branch-error="true">
                    <ShellIcon name="warning" />
                    <span>分支失败降级：{branch.error}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {showSynthesis && (
        <div className="fg-collab-stage-row fg-collab-synthesis-row" data-collab-milestone="synthesis" data-synthesis-status={synthStatus}>
          <ShellIcon name={synthStatus==='running' ? 'loaderDashed' : 'layers'} className="ui-icon fg-collab-stage-icon" />
          <ProviderIcon id={leadId} size={14} />
          <span className="fg-collab-stage-title">{synthLabel}</span>
          {typeof meta.lead?.elapsedMs==='number' && Number.isFinite(meta.lead.elapsedMs) && (
            <span className="fg-collab-stage-meta is-num">{formatMetaDuration(meta.lead.elapsedMs)}</span>
          )}
        </div>
      )}
    </div>
  );
}

function TodoTreeStreamCard({
  tree,
  running,
  onOpenNotes,
}: {
  tree: TodoTreeTopic[];
  running: boolean;
  onOpenNotes?: () => void;
}) {
  const [treeOpen, setTreeOpen] = useState(true);
  const [topicOverrides, setTopicOverrides] = useState<Record<string, boolean>>({});
  if (!tree.length) return null;
  const totalCount = tree.reduce((acc, topic) => acc + (topic.totalCount || topic.children.length || 1), 0);
  const completedCount = tree.reduce((acc, topic) => acc + (topic.completedCount || 0), 0);
  const allDone = totalCount > 0 && completedCount >= totalCount;
  const activeTopic =
    tree.find((topic) => !topic.done && topic.completedCount > 0) ||
    tree.find((topic) => !topic.done) ||
    null;
  const activeSummary = allDone
    ? ''
    : activeTopic
      ? activeTopic.title
      : '';

  return (
    <div
      className="fg-stream-todo-tree"
      data-todo-tree-stream="true"
      data-expanded={treeOpen ? 'true' : 'false'}
      data-complete={allDone ? 'true' : 'false'}
    >
      <div className="fg-stream-todo-bar">
        <button
          type="button"
          className="fg-stream-todo-toggle"
          data-todo-stream-toggle="true"
          aria-expanded={treeOpen}
          onClick={() => setTreeOpen((prev) => !prev)}
        >
          <ShellIcon name="listChecks" className="ui-icon fg-stream-todo-lead-icon" />
          <span className="fg-stream-todo-title">任务</span>
          <span className="fg-stream-todo-count is-num">{completedCount}/{totalCount}</span>
          {activeSummary && (
            <span className="fg-stream-todo-current" data-tooltip={activeSummary}>
              <span className="fg-stream-todo-dot" aria-hidden="true">·</span>
              <span className="fg-stream-todo-current-text">{activeSummary}</span>
            </span>
          )}
          <ShellIcon
            name={treeOpen ? 'chevronDown' : 'chevronRight'}
            className="ui-icon fg-stream-todo-chev fg-stream-todo-head-chev"
          />
        </button>
      </div>
      {treeOpen && (
        <ul className="fg-stream-todo-topics">
          {tree.map((topic) => {
            const isActiveTopic = Boolean(activeTopic && topic.id === activeTopic.id);
            const hasChildren = topic.children.length > 0;
            const isExpanded = Boolean(hasChildren && topicOverrides[topic.id]);
            const inProgress = !topic.done && running && isActiveTopic;
            return (
              <li
                key={topic.id}
                className="fg-stream-todo-topic"
                data-todo-topic={topic.id}
                data-done={topic.done ? 'true' : 'false'}
                data-active={inProgress ? 'true' : undefined}
              >
                <button
                  type="button"
                  className="fg-stream-todo-topic-btn"
                  aria-expanded={hasChildren ? isExpanded : undefined}
                  disabled={!hasChildren}
                  onClick={() => {
                    if (!hasChildren) return;
                    setTopicOverrides((prev) => ({ ...prev, [topic.id]: !isExpanded }));
                  }}
                >
                  <span className="fg-stream-todo-state" aria-hidden="true">
                    {topic.done ? (
                      <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                    ) : inProgress ? (
                      <svg className="fg-stream-todo-state-active" viewBox="0 0 16 16" aria-hidden="true">
                        <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                        <circle className="fg-stream-todo-circle-core" cx="8" cy="8" r="2.3" />
                      </svg>
                    ) : (
                      <svg className="fg-stream-todo-state-idle" viewBox="0 0 16 16" aria-hidden="true">
                        <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                      </svg>
                    )}
                  </span>
                  <span className="fg-stream-todo-topic-title">{topic.title}</span>
                </button>
                {isExpanded && hasChildren && (
                  <ul className="fg-stream-todo-children">
                    {topic.children.map((child) => (
                      <li
                        key={child.id}
                        className="fg-stream-todo-child"
                        data-todo-subitem={child.id}
                        data-done={child.done ? 'true' : 'false'}
                      >
                        <span className="fg-stream-todo-state" aria-hidden="true">
                          {child.done ? (
                            <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                          ) : (
                            <svg className="fg-stream-todo-state-idle" viewBox="0 0 16 16" aria-hidden="true">
                              <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                            </svg>
                          )}
                        </span>
                        <span className="fg-todo-tree-num is-num">{child.number}</span>
                        <span className="fg-stream-todo-child-title">{child.title}</span>
                        {child.notePath && onOpenNotes && (
                          <button
                            type="button"
                            className="fg-todo-note-link"
                            data-stream-subnote={child.notePath}
                            onClick={onOpenNotes}
                          >
                            <FileTypeIcon name={child.notePath} size={12} />
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function ResearchTrail({steps,plan,timeline,todoTree,collaborationMeta,running,agent,stage,startedAt,completedAt,m2Mode=false,durationMs,turnId,onOpenNotes,onOpenActivity}:{
  steps:Step[];plan:Step[];timeline?:ResearchTimelineItem[];todoTree?:TodoTreeTopic[];collaborationMeta?:CollaborationMeta;running:boolean;agent:boolean;stage?:string;startedAt?:string;completedAt?:string;m2Mode?:boolean;durationMs?:number;turnId?:string;onOpenNotes?:()=>void;onOpenActivity?:(opts?:{turnId?:string;step?:Step;branchId?:string})=>void
}) {
  const [expand,setExpand]=useState<boolean|null>(null);
  const hasCollab=Boolean(collaborationMeta?.enabled);
  const collabDispatchMode=collaborationMeta?.dispatchMode || 'multi_harness';
  const isSubagentCollab=hasCollab && (collabDispatchMode==='outline_parallel' || collabDispatchMode==='dynamic_subagents');
  const hasCollabBranches=hasCollab && Boolean(collaborationMeta?.branches?.length);
  const hasTodoTree=Boolean(todoTree && todoTree.length>0);
  // Keep subagent progress expanded while running, then auto-collapse cleanly once completed so the final report owns the first viewport.
  const expanded=expand??(m2Mode?(running || (hasCollab && !isSubagentCollab)):(agent||running));
  const [elapsedSec,setElapsedSec]=useState<number>(() => {
    if(startedAt){
      const startMs=Date.parse(startedAt);
      if(!Number.isNaN(startMs))return Math.max(0,Math.floor((Date.now()-startMs)/1000));
    }
    return 0;
  });
  useEffect(()=>{
    if(!m2Mode || !running)return;
    const baseMs=startedAt && !Number.isNaN(Date.parse(startedAt)) ? Date.parse(startedAt) : Date.now();
    const tick=()=>setElapsedSec(Math.max(0,Math.floor((Date.now()-baseMs)/1000)));
    tick();
    const timer=globalThis.setInterval(tick,1000);
    return ()=>globalThis.clearInterval(timer);
  },[m2Mode,running,startedAt]);
  const body=useRef<HTMLDivElement>(null);
  const end=useRef(true);
  const rawTimeline=m2Mode
    ? (timeline && timeline.length ? timeline : steps.filter(s=>s.kind!=='plan' && s.title!=='研究完成').map(stepToTimelineItem))
    : [];
  const hideChildStepsInMain=isSubagentCollab && Boolean(collaborationMeta?.branches?.length);
  const visibleMainTimeline=hideChildStepsInMain
    ? rawTimeline.filter(item=>!item.collabBranchId)
    : rawTimeline;
  const tlBlocks=m2Mode ? groupTimelineBlocks(visibleMainTimeline) : [];
  useLayoutEffect(()=>{const el=body.current;if(el&&end.current)el.scrollTop=el.scrollHeight;},[steps.length,visibleMainTimeline.length,expanded]);
  if(!steps.length && !running && !plan.length && !tlBlocks.length && !hasCollab && !hasTodoTree)return null;

  // M2 V2-M1 T3 Code「一边执行、一边说明」Interleaved Timeline
  if(m2Mode){
    const workedText=formatWorkedDuration(durationMs);
    const branchCount=collaborationMeta?.branches?.length || 0;
    const subagentCountSuffix=isSubagentCollab && branchCount>0 && !expanded ? ` · ${branchCount} 个子智能体` : '';
    const collabPrefix=collabDispatchMode==='outline_parallel'
      ? '分章并行研究'
      : collabDispatchMode==='dynamic_subagents'
        ? '子智能体协作'
        : '多底座协同';
    const collabRunningLabel=collabDispatchMode==='outline_parallel'
      ? '分章并行研究中'
      : collabDispatchMode==='dynamic_subagents'
        ? '子智能体协作中'
        : '多底座协同工作中';
    const headerText=running
      ? `${hasCollab ? collabRunningLabel : '正在工作'} · ${formatLiveTimer(elapsedSec)}`
      : workedText
        ? `${hasCollab ? `${collabPrefix} · ` : ''}工作了 ${workedText}${subagentCountSuffix}`
        : rawTimeline.length>0
          ? `已执行 ${rawTimeline.length} 项操作${subagentCountSuffix}`
          : hasCollab
            ? `${collabPrefix}过程${subagentCountSuffix}`
            : '执行过程';
    const inspectStepInActivity = onOpenActivity
      ? (step: Step) => onOpenActivity({ turnId: step.turnId || turnId, step })
      : undefined;
    return <section className="fg-trail fg-trail-v2" aria-label="研究过程" data-agent={agent} data-active={running} data-collab={hasCollab ? 'true' : undefined}>
      <div className="fg-tl-header-row">
        <Button variant="ghost" className="fg-think fg-tl-header" size="sm" aria-expanded={expanded} onClick={()=>setExpand(!expanded)}>
          {(running || hasCollab) && <ShellIcon name={running?'loaderDashed':'network'}/>}
          <span className="is-num">{headerText}</span>
          <ShellIcon name={expanded?'chevronDown':'chevronRight'} className="ui-icon fg-tl-header-chevron"/>
        </Button>
      </div>
      {expanded && <div className="fg-think-body fg-tl-body" ref={body}>
        {hasTodoTree && todoTree && !hasCollabBranches && <TodoTreeStreamCard tree={todoTree} running={running} onOpenNotes={onOpenNotes}/>}
        {hasCollab && collaborationMeta && (
          <CollaborationTimelineTrack
            meta={collaborationMeta}
            onOpenBranch={onOpenActivity ? (branchId)=>onOpenActivity({ turnId, branchId }) : undefined}
            onOpenNotes={hasTodoTree ? onOpenNotes : undefined}
          />
        )}
        {!tlBlocks.length && !plan.length && !hasCollab && !hasTodoTree && running && <div className="fg-tl-narration">{stage || '正在理解研究需求并准备工具…'}</div>}
        {plan.length>0 && <div className="fg-tl-plan">
          {plan.map((p,i)=><div className="fg-task-q" key={p.subId || i} data-status={p.status}>
            <span>{p.status==='completed'?<ShellIcon name="check"/>:p.status==='failed'?<ShellIcon name="errorCircle"/>:p.status==='interrupted'||p.status==='cancelled'?<ShellIcon name="stop"/>:p.status==='in_progress'?<ShellIcon name="loaderDashed"/>:<ShellIcon name="clock"/>}</span>
            <strong>{p.title}</strong>
          </div>)}
        </div>}
        {tlBlocks.map(block=>{
          if(block.type==='narration'){
            return <div key={block.key} className="fg-tl-narration" data-timeline-kind="narration">
              <SafeMarkdown content={block.item.summary} />
            </div>;
          }
          if(block.type==='milestone'){
            const kind=(block.item.kind || '').toLowerCase();
            const mIcon=kind==='compaction'?'arrowUpDown':kind==='collab_plan'?'network':kind==='collab_synthesis'?'layers':'refresh';
            const mLabel=block.item.summary || (kind==='compaction'?'上下文已压缩':kind==='handoff'?'已跨底座接续':kind==='collab_plan'?'主底座已拆解协同子任务':kind==='collab_synthesis'?'主底座正在汇总协同结论':'已收到纠偏指令');
            return <div key={block.key} className="fg-tl-milestone" data-timeline-kind={kind || 'milestone'}>
              <ShellIcon name={mIcon}/>
              <span>{mLabel}</span>
            </div>;
          }
          if(block.type==='group'){
            return <TimelineActionGroup key={block.key} category={block.category} items={block.items} onInspectInActivity={inspectStepInActivity}/>;
          }
          return <StepLine key={block.key} step={timelineItemToStep(block.item)} m2Mode onInspectInActivity={inspectStepInActivity}/>;
        })}
      </div>}
    </section>;
  }

  // Legacy AlphaDesk / built-in ResearchTrail (without obsolete .fg-runbar)
  const tools=steps.filter(s=>s.kind==='tool');
  const succeeded=tools.filter(s=>s.status==='completed').length;
  const failed=tools.filter(s=>s.status==='failed' && s.reason!=='未确认完成').length;
  const unresolved=tools.length-succeeded-failed;
  const hasIssue=failed>0 || (!running && unresolved>0);
  const grouped=new Set(plan.map((p,i)=>p.subId || String(i+1)));
  const items=steps.filter(s=>s.kind!=='plan' && s.title!=='研究完成');
  const loose=items.filter(s=>!s.subId||!grouped.has(s.subId));
  const intro=loose.filter(s=>s.kind==='summary' && s.title!=='研究小结');
  const other=loose.filter(s=>!intro.includes(s));
  const opCount=items.length || plan.length;
  const durText=typeof durationMs==='number' && Number.isFinite(durationMs) && durationMs>0 ? formatMetaDuration(durationMs) : '';
  return <section className="fg-trail" aria-label="研究过程" data-agent={agent} data-active={running}>
    <Button variant="ghost" className="fg-think" size="sm" aria-expanded={expanded} onClick={()=>setExpand(!expanded)}>
      <ShellIcon name={running?'loaderDashed':agent?'hammer':hasIssue?'search':'checkCircle'}/>
      {agent ? (
        <>
          {running?'正在执行研究':opCount>0?`已执行 ${opCount} 项操作`:'执行过程'}
          {durText && <span className="is-num">· {durText}</span>}
        </>
      ) : (
        <>
          {running?'分析中':tools.length?'检索记录':'分析过程'}
          {succeeded>0 && <span>{succeeded} 次成功</span>}
          {failed>0 && <span className={failed===tools.length?'fg-reason':'fg-partial'}>{failed} 次失败</span>}
          {unresolved>0 && <span>{unresolved} 次{running?'进行中':'未确认'}</span>}
        </>
      )}
      <ShellIcon name={expanded?'chevronUp':'chevronDown'}/>
    </Button>
    {expanded && <div className="fg-think-body" ref={body} onScroll={e=>{const el=e.currentTarget;end.current=el.scrollTop+el.clientHeight>=el.scrollHeight-36;}}>
      {agent && !steps.length && !plan.length && running && <div className="fg-intro">正在理解您的需求并规划任务…</div>}
      {!agent && !steps.length && running && <div className="fg-intro">{stage || '资料搜集中…'}</div>}
      {agent && <Activity steps={intro} m2Mode={false}/>}
      {plan.map((p,i)=>{
        const matched=items.filter(s=>s.subId===(p.subId||String(i+1)));
        const note=matched.find(s=>s.kind==='note');
        return <section className="fg-task" key={i}>
          <div className="fg-task-q" data-status={p.status}>
            <span>{p.status==='completed'?<ShellIcon name="check"/>:p.status==='failed'?<ShellIcon name="errorCircle"/>:p.status==='interrupted'||p.status==='cancelled'?<ShellIcon name="stop"/>:p.status==='in_progress'?<ShellIcon name="loaderDashed"/>:<ShellIcon name="clock"/>}</span>
            <strong>{!agent && (i+1)+'. '}{p.title}</strong>
          </div>
          <div className="fg-task-steps"><Activity steps={matched.filter(s=>s.kind!=='note')} m2Mode={false}/>
            {note?.detail && <p>{note.detail.replace(/\[S\d+\]|[*#|>]/g,'').replace(/\s+/g,' ').slice(0,90)}…</p>}
          </div>
        </section>;
      })}
      <Activity steps={agent?other:loose} m2Mode={false}/>
    </div>}
  </section>;
}

function groupedSources(sources:Source[],steps:Step[],agent:boolean,question:string) {
  const seen=new Set<string>();
  const groups:{name:string;kind:string;items:Source[]}[]=[];
  if(agent)for(const step of steps.filter(s=>s.kind==='tool')){
    const items=sources.filter(s=>step.sourceIds?.includes(s.id)&&!seen.has(s.id));
    if(!items.length)continue;
    items.forEach(s=>seen.add(s.id));
    groups.push({name:toolQuery(step),kind:toolGroup(step),items});
  }
  const rest=sources.filter(s=>!seen.has(s.id));
  if(rest.length||!agent)groups.push({name:agent?'其他参考文件':question,kind:agent?'数据来源':'',items:rest});
  return groups;
}

function parseStreamFrames(buffer: string) {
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

async function consumeStreamBody(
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
      try { await reader.cancel(); } catch { /* ignore */ }
    }
  } else if (typeof res.text === 'function') {
    const raw = await res.text();
    for (const frame of parseStreamFrames(`${raw}\n\n`).events) emit(frame);
  }
  return { lastSeq: currentSeq, terminal };
}

function buildWorkspaceFileLookup(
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

function Markdown({
  text,
  sources,
  open,
  sessionId,
  workspaceFiles,
  m2,
  onOpenAuditFile,
  onOpenWorkspaceFile,
  sourceDetails,
  queryRows,
  historyId,
}: {
  text:string;
  sources:Source[];
  open:(index:number)=>void;
  sessionId?:string;
  workspaceFiles?:WorkspaceFile[];
  m2?:FinGPTM2Api;
  onOpenAuditFile?:(file:WorkspaceFile)=>void;
  onOpenWorkspaceFile?:(file:WorkspaceFile)=>void;
  sourceDetails?:Map<number,string>;
  queryRows?:TerminalModel['queryRows'];
  historyId?:string;
}) {
  const [citationHover, setCitationHover] = useState<CitationHoverPayload | null>(null);
  const citeOpenTimerRef = useRef<number | null>(null);
  const citeCloseTimerRef = useRef<number | null>(null);

  const clearCitationTimers = () => {
    if (citeOpenTimerRef.current !== null) {
      window.clearTimeout(citeOpenTimerRef.current);
      citeOpenTimerRef.current = null;
    }
    if (citeCloseTimerRef.current !== null) {
      window.clearTimeout(citeCloseTimerRef.current);
      citeCloseTimerRef.current = null;
    }
  };

  useEffect(() => () => clearCitationTimers(), []);

  const findSourceByIndex = (n: number): Source | undefined =>
    sources.find((s, i) => sourceNumber(s, i) === n) || sources[n - 1];

  const openCitationHoverForAnchor = (anchor: HTMLAnchorElement, immediate = false) => {
    const href = anchor.getAttribute('href') || '';
    if (!href.startsWith('#fg-source-')) return;
    const n = Number(href.slice(11));
    if (!Number.isFinite(n) || n <= 0) return;
    const matched = findSourceByIndex(n);
    if (!matched) return;
    const show = () => {
      const dialogHost = anchor.closest?.('dialog[open]') as HTMLElement | null;
      const rect = typeof anchor.getBoundingClientRect === 'function' ? anchor.getBoundingClientRect() : null;
      const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
      const vh = typeof window !== 'undefined' ? window.innerHeight : 800;
      const hostRect = dialogHost && typeof dialogHost.getBoundingClientRect === 'function'
        ? dialogHost.getBoundingClientRect()
        : null;
      const originX = hostRect ? hostRect.left : 0;
      const originY = hostRect ? hostRect.top : 0;
      const boundsW = hostRect ? hostRect.width : vw;
      const boundsH = hostRect ? hostRect.height : vh;
      const estW = Math.min(352, Math.max(240, boundsW - 24));
      const relAnchorTop = rect ? rect.top - originY : 96;
      const relAnchorBottom = rect ? rect.bottom - originY : 112;
      const anchorCenterX = rect ? (rect.left - originX) + rect.width / 2 : 180;
      const below = !rect || relAnchorTop < 180;
      const rawTop = below ? relAnchorBottom + 8 : relAnchorTop - 8;
      const top = Math.round(Math.max(12, Math.min(boundsH - 12, rawTop)));
      const rawLeft = anchorCenterX - estW / 2;
      const left = Math.round(Math.max(12, Math.min(boundsW - estW - 12, rawLeft)));
      setCitationHover({
        index: n,
        source: matched,
        detail: sourceDetails?.get(n),
        top,
        left,
        anchorCenterX,
        boundsWidth: boundsW,
        below,
        portalContainer: dialogHost || null,
      });
    };
    clearCitationTimers();
    if (immediate) show();
    else citeOpenTimerRef.current = window.setTimeout(show, 180);
  };

  const scheduleCitationClose = () => {
    clearCitationTimers();
    citeCloseTimerRef.current = window.setTimeout(() => setCitationHover(null), 220);
  };

  const expandedMultiCitations = text.replace(/\[(S\d+(?:\s*[,，、;；]\s*S\d+)+)\](?!\()/g, (_full: string, inner: string) =>
    inner
      .split(/\s*[,，、;；]\s*/)
      .map((item: string) => `[${item.trim()}]`)
      .join(''),
  );
  const withCitations = expandedMultiCitations.replace(new RegExp(citationPattern.source+String.raw`(?!\()`, 'g'),(token:string,id:string)=>{
    const index = sources.findIndex((s,i)=>s.id===id || 'S'+sourceNumber(s,i)===id || (s.datasetId && 'dataset:'+s.datasetId===id));
    if(index<0)return token; const n=sourceNumber(sources[index],index);return '['+n+'](#fg-source-'+n+')';
  });
  const content = linkifyTickersInMarkdown(withCitations);
  const resolveWorkspace = (raw:string) => resolveFinGPTWorkspaceHref(raw, sessionId);
  const allFiles = workspaceFiles || [];

  const handleFigureClick = onOpenAuditFile
    ? (fig: SafeMarkdownFigureInfo) => {
        onOpenAuditFile(buildWorkspaceFileLookup(fig.rawSrc, fig.resolvedSrc, allFiles, sessionId));
      }
    : undefined;

  const renderCustomFigure = (fig: SafeMarkdownFigureInfo) => {
    if (!/\.chart\.json$/i.test(fig.rawSrc)) return null;
    const matched = buildWorkspaceFileLookup(fig.rawSrc, fig.resolvedSrc, allFiles, sessionId);
    return (
      <FinGPTInteractiveChartLoader
        rawPath={fig.rawSrc}
        resolvedUrl={fig.resolvedSrc}
        alt={fig.alt}
        sessionId={sessionId}
        m2={m2}
        lineageFile={matched}
        onZoom={onOpenAuditFile}
        onOpenLineageFile={
          onOpenAuditFile
            ? (relPath) => onOpenAuditFile(buildWorkspaceFileLookup(relPath, undefined, allFiles, sessionId))
            : undefined
        }
      />
    );
  };

  const renderLink = onOpenWorkspaceFile
    ? (link: SafeMarkdownLinkInfo) => {
        const relPath = extractFinGPTWorkspaceFilePath(link.rawHref, allFiles);
        if (!relPath) return null;
        const matched = buildWorkspaceFileLookup(relPath, link.resolvedHref, allFiles, sessionId);
        const safeHref = sanitizeHref(link.resolvedHref || matched.previewUrl || resolveWorkspace(matched.path)) || '#';
        return (
          <a
            className="fg-inline-file-link"
            href={safeHref}
            data-workspace-file-link={matched.path}
            data-tooltip={matched.path}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              onOpenWorkspaceFile(matched);
            }}
          >
            <FileTypeIcon name={matched.name} mimeType={matched.mimeType} sourceType={matched.sourceType} size={14} />
            <span className="fg-inline-file-link-label">{link.label}</span>
          </a>
        );
      }
    : undefined;

  const renderFigureFooter = onOpenAuditFile
    ? (fig: SafeMarkdownFigureInfo) => {
        const matched = buildWorkspaceFileLookup(fig.rawSrc, fig.resolvedSrc, allFiles, sessionId);
        const dataPath = matched.lineage?.dataPaths?.[0];
        const scriptPath = matched.lineage?.scriptPath;
        return (
          <div className="fg-figure-audit" data-figure-audit="">
            <Button
              size="sm"
              variant="ghost"
              className="fg-figure-audit-btn"
              data-figure-action="zoom"
              onClick={() => onOpenAuditFile(matched)}
            >
              <ShellIcon name="maximize" />
              放大原图
            </Button>
            {dataPath && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-figure-audit-btn"
                data-figure-action="data"
                data-lineage-path={dataPath}
                onClick={() => onOpenAuditFile(buildWorkspaceFileLookup(dataPath, undefined, allFiles, sessionId))}
              >
                <ShellIcon name="table" />
                查看数据
              </Button>
            )}
            {scriptPath && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-figure-audit-btn"
                data-figure-action="script"
                data-lineage-path={scriptPath}
                onClick={() => onOpenAuditFile(buildWorkspaceFileLookup(scriptPath, undefined, allFiles, sessionId))}
              >
                <ShellIcon name="code" />
                查看脚本
              </Button>
            )}
          </div>
        );
      }
    : undefined;

  return <>
    <div
      className="fg-body"
      onClick={event=>{
        const href=(event.target as HTMLElement).closest('a')?.getAttribute('href');
        if(href?.startsWith('#fg-source-')) {
          event.preventDefault();
          clearCitationTimers();
          setCitationHover(null);
          open(Number(href.slice(11)));
        }
      }}
      onMouseOver={event=>{
        const anchor=(event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]') as HTMLAnchorElement | null;
        if(!anchor)return;
        openCitationHoverForAnchor(anchor, false);
      }}
      onMouseOut={event=>{
        const anchor=(event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]');
        if(!anchor)return;
        const related=event.relatedTarget as HTMLElement | null;
        if(related && anchor.contains(related))return;
        scheduleCitationClose();
      }}
      onFocusCapture={event=>{
        const anchor=(event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]') as HTMLAnchorElement | null;
        if(!anchor)return;
        openCitationHoverForAnchor(anchor, true);
      }}
      onBlurCapture={event=>{
        const anchor=(event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]');
        if(!anchor)return;
        scheduleCitationClose();
      }}
    >
      <SafeMarkdown content={content} resolveHref={resolveWorkspace} resolveImageSrc={resolveWorkspace} onFigureClick={handleFigureClick} renderFigureFooter={renderFigureFooter} renderCustomFigure={renderCustomFigure} renderLink={renderLink}/>
    </div>
    {citationHover && (
      <CitationHoverCard
        payload={citationHover}
        historyId={historyId || sessionId}
        queryRows={queryRows}
        onLocateSource={open}
        onKeepOpen={clearCitationTimers}
        onScheduleClose={scheduleCitationClose}
        onClose={() => {
          clearCitationTimers();
          setCitationHover(null);
        }}
      />
    )}
  </>;
}

function NoteFile({name,body,refs,open}:{name:string;body:string;refs:Source[];open:(n:number)=>void}){
  const [expanded,setExpanded]=useState(false);
  const filename=name.replace(/[\\/:*?"<>|\r\n]/g,'_').slice(0,72).replace(/\.md$/i,'')+'.md';
  return <div className="fg-note">
    <Button size="sm" variant="ghost" className="fg-note-button" aria-expanded={expanded} onClick={()=>setExpanded(v=>!v)}>
      {name}
    </Button>
    {expanded && <div className="fg-note-body">
      <Markdown text={body} sources={refs} open={open}/>
      <Button size="sm" onClick={()=>download(new Blob([body],{type:'text/markdown;charset=utf-8'}),filename)}>
        下载
      </Button>
    </div>}
  </div>;
}

function studyStatus(status:string){
  const names:Record<string,string>={queued:'排队中',running:'运行中',completed:'已完成',failed:'失败',interrupted:'已中断',cancelled:'已停止',blocked:'受限',waiting_input:'待确认'};
  return names[status] || '';
}

function timeOf(seconds:number) {
  return formatStudyTime(seconds);
}

type FormProps = FinGPTWorkspaceProps & {terminal: TerminalModel;delegation?:React.ReactNode;children:React.ReactNode};
function SessionHeading({ title }: { title:string }) {
  const label=useRef<HTMLElement>(null);
  useLayoutEffect(()=>{
    const node=label.current;
    if(!node || typeof ResizeObserver==='undefined')return;
    const measure=()=>{
      if(node.scrollWidth>node.clientWidth)node.setAttribute('data-overflow','');
      else node.removeAttribute('data-overflow');
    };
    measure();
    const observer=new ResizeObserver(measure);
    observer.observe(node);
    return ()=>observer.disconnect();
  },[title]);
  return <header className="fg-session-title">
    <span>FinGPT</span><span aria-hidden="true">/</span><strong ref={label} title={title}>{title}</strong>
  </header>;
}

export function FinGPTTerminal(p:FormProps) {
  const t=p.terminal;
  const layout=new URLSearchParams(window.location?.search).get('fgLayout');
  const [compact,setCompact]=useState(()=>window.matchMedia('(max-width: 30rem)').matches);
  const docked=!['inline','header','focus'].includes(layout || '');
  const headerMode=!docked && (compact || layout==='header');
  useEffect(()=>{
    const screen=window.matchMedia('(max-width: 30rem)');
    const update=()=>setCompact(screen.matches);
    screen.addEventListener('change',update);
    return ()=>screen.removeEventListener('change',update);
  },[]);
  const addMenu=useRef<HTMLDivElement>(null);
  const menuId=React.useId();
  const [prefill,setPrefill]=useState('');
  const [composerSegments,setComposerSegments]=useState<ComposerSegment[]>(() =>
    p.draft && p.draft.trim() ? [{kind:'text',text:p.draft}] : [],
  );
  const serializedComposer=serializeComposerSegments(composerSegments);
  const draft=serializedComposer.plainText;
  const lastSyncedDraftRef=useRef<string>(p.draft);
  const lastDraftSessionIdRef=useRef<string | undefined>(p.sessionId);
  const syncDraftToHost=(nextPlainText:string)=>{
    const normalizedDraft=nextPlainText.trim() ? nextPlainText : '';
    lastSyncedDraftRef.current=normalizedDraft;
    t.setDraft(normalizedDraft);
  };
  const setPlainDraft=(nextText:string)=>{
    const cleanText=nextText && nextText.trim() ? nextText : '';
    lastSyncedDraftRef.current=cleanText;
    setComposerSegments(cleanText ? [{kind:'text',text:cleanText}] : []);
  };
  const [panel,setPanel]=useState('');
  const [localDesk,setWorkspace]=useState('refs');
  const [m2Tab,setM2Tab]=useState<ResearchPanelTabId>('sources');
  const [materialModalOpen,setMaterialModalOpen]=useState(false);
  const [composerDragging,setComposerDragging]=useState(false);
  const [auditPreviewFile,setAuditPreviewFile]=useState<WorkspaceFile | null>(null);
  const [requestedPanelFile,setRequestedPanelFile]=useState<{file:WorkspaceFile;nonce:number} | null>(null);
  const [requestedActivity,setRequestedActivity]=useState<{turnId?:string;step?:Step;branchId?:string;nonce:number} | null>(null);
  const [steering,setSteering]=useState(false);
  const [pendingSteer,setPendingSteer]=useState<{text:string;tokens?:InlineTokenPayload[];images?:Array<{path:string;name:string;src:string}>;status:'pending'|'read'} | null>(null);
  const [resuming,setResuming]=useState(false);
  const [selectionBar,setSelectionBar]=useState<{text:string;heading?:string;turnId?:string;prefix?:string;suffix?:string;top:number;left:number} | null>(null);
  const [quoteEditor,setQuoteEditor]=useState<
    | {mode:'new';text:string;heading?:string;turnId?:string;prefix?:string;suffix?:string;top:number;left:number;note:string}
    | {mode:'edit';quoteId:string;text:string;heading?:string;turnId?:string;note:string;anchorLeft?:number}
    | null
  >(null);
  const quoteInputRef=useRef<HTMLTextAreaElement | null>(null);
  const mainContainerRef=useRef<HTMLDivElement>(null);
  const [pinnedSkillIds,setPinnedSkillIds]=useState<string[]>([]);
  const [acMode,setAcMode]=useState<'mention'|'skill'|'slash'|'asof'|null>(null);
  const [acQuery,setAcQuery]=useState('');
  const [acIndex,setAcIndex]=useState(0);
  const [activeTrigger,setActiveTrigger]=useState<ActiveTrigger | null>(null);
  const [skillCatalog,setSkillCatalog]=useState<FinGPTSkillItem[]>([]);
  const [skillCatalogLoading,setSkillCatalogLoading]=useState(false);
  const [mentionData,setMentionData]=useState<MentionsResponse | null>(null);
  const [mentionLoading,setMentionLoading]=useState(false);
  const [mentionCategory,setMentionCategory]=useState('全部');
  const [recentMentionTickers,setRecentMentionTickers]=useState<RecentMentionTicker[]>(()=>loadRecentMentionTickers());
  const mentionAbortRef=useRef<AbortController | null>(null);
  const mentionTimerRef=useRef<number | null>(null);
  const [asOfPickerOpen,setAsOfPickerOpen]=useState(false);
  const [asOfError,setAsOfError]=useState('');
  const [copiedUserMsgId,setCopiedUserMsgId]=useState('');
  const copiedUserTimerRef=useRef<number | null>(null);
  useEffect(()=>()=>{if(copiedUserTimerRef.current!==null)globalThis.clearTimeout(copiedUserTimerRef.current);},[]);
  const [deepResearchOverride,setDeepResearchOverride]=useState<boolean | null>(null);
  const [planMode,setPlanMode]=useState(false);
  const [compareMode,setCompareMode]=useState(false);
  const [memoryRecall,setMemoryRecall]=useState<MemoryRecallState | null>(null);
  const [memoryRecallExpanded,setMemoryRecallExpanded]=useState(false);
  const [dismissedRecallSymbols,setDismissedRecallSymbols]=useState<Record<string,boolean>>({});
  const [attachedMemories,setAttachedMemories]=useState<MemoryRecallItem[]>([]);
  const memoryRecallCacheRef=useRef<Map<string,MemoryRecallItem[]>>(new Map());
  const [collabEnabled,setCollabEnabled]=useState(false);
  const [collabWorkers,setCollabWorkers]=useState<CollaborationWorkerSelection[]>([]);
  const [collabPickerOpen,setCollabPickerOpen]=useState(false);
  const [collabModelMenuId,setCollabModelMenuId]=useState('');
  const [crossReviewTarget,setCrossReviewTarget]=useState<{turnId?:string;harnessId?:string;harnessName?:string;model?:string} | null>(null);
  const [crossReviewing,setCrossReviewing]=useState(false);
  const [crossReviewError,setCrossReviewError]=useState('');
  const [rerunningBranchId,setRerunningBranchId]=useState('');
  const composerAnchorRef=useRef<HTMLDivElement>(null);
  const lastEventSeqRef=useRef<Map<string,number>>(new Map());
  const workspace=t.openReferences ? (p.workNotesOpen?'notes':'refs') : localDesk;
  const [hideDesk,setHideDesk]=useState(false);
  const m2Enabled=Boolean(p.harnessesAllowed || t.sessionFamily==='external_harness' || t.m2);
  const m2ApiRef=useRef(t.m2);
  m2ApiRef.current=t.m2;
  const propDeepResearch=p.researchDepth==='agent' || p.researchDepth==='deep';
  const deepResearch=deepResearchOverride!==null ? deepResearchOverride : propDeepResearch;
  useEffect(()=>{setDeepResearchOverride(null);setRequestedPanelFile(null);},[p.researchDepth,p.sessionId]);
  useEffect(()=>{setPlanMode(false);setCompareMode(false);setMemoryRecall(null);setMemoryRecallExpanded(false);setDismissedRecallSymbols({});setAttachedMemories([]);},[p.sessionId]);
  const toggleDeepResearch=(next?:boolean)=>{
    const target=typeof next==='boolean' ? next : !deepResearch;
    setLocal(false);
    if(target)setPlanMode(false);
    setDeepResearchOverride(target);
    p.onResearchDepthChange?.(target ? 'agent' : 'quick');
  };
  const mountedPinnedKey=(t.mountedCapabilities?.pinnedSkills || []).map(s=>s.id).join(',');
  useEffect(()=>{
    if(!mountedPinnedKey){
      setPinnedSkillIds([]);
      return;
    }
    const items=t.mountedCapabilities?.pinnedSkills || [];
    setPinnedSkillIds(items.map(s=>s.id));
  },[p.sessionId,mountedPinnedKey]);
  const ensureSkillCatalogLoaded=()=>{
    const api=m2ApiRef.current;
    if(!api?.listSkills || skillCatalog.length>0)return;
    setSkillCatalogLoading(true);
    void api.listSkills('')
      .then(items=>setSkillCatalog(items))
      .catch(()=>{})
      .finally(()=>setSkillCatalogLoading(false));
  };
  const buildLocalFallbackMentions=(query:string):MentionsResponse=>{
    const q=query.trim().toLowerCase();
    const files=(t.workspaceFiles || []).filter(f=>!q || (f.name+f.path+(f.title||'')).toLowerCase().includes(q)).slice(0,8);
    return {
      query,
      tickers:[],
      sessionFiles:files.map(f=>({
        kind:'session_file',
        id:f.path,
        path:f.path,
        name:f.name,
        title:f.title || f.name,
        category:f.category,
        sizeBytes:f.sizeBytes,
        subtitle:f.path,
      })),
      knowledge:[],
      reports:[],
    };
  };
  const fetchMentionsDebounced=(query:string)=>{
    if(mentionTimerRef.current){window.clearTimeout(mentionTimerRef.current);mentionTimerRef.current=null;}
    mentionAbortRef.current?.abort();
    const api=m2ApiRef.current;
    if(!api?.searchMentions){
      setMentionData(buildLocalFallbackMentions(query));
      setMentionLoading(false);
      return;
    }
    setMentionLoading(true);
    const runFetch=()=>{
      const abort=typeof AbortController!=='undefined' ? new AbortController() : null;
      mentionAbortRef.current=abort;
      void api.searchMentions!(query,{sessionId:p.sessionId,limit:16,signal:abort?.signal})
        .then(res=>{if(!abort?.signal.aborted)setMentionData(res);})
        .catch(()=>{if(!abort?.signal.aborted)setMentionData(buildLocalFallbackMentions(query));})
        .finally(()=>{if(!abort?.signal.aborted)setMentionLoading(false);});
    };
    mentionTimerRef.current=window.setTimeout(runFetch,120);
  };
  useEffect(()=>()=>{
    if(mentionTimerRef.current)window.clearTimeout(mentionTimerRef.current);
    mentionAbortRef.current?.abort();
  },[]);
  const openSkillAutocomplete=(insertDollar=false,initialQuery='')=>{
    setAsOfPickerOpen(false);
    setAcMode('skill');
    setAcQuery(initialQuery);
    setAcIndex(0);
    ensureSkillCatalogLoaded();
    if(insertDollar){
      setComposerSegments(prev=>{
        const next=normalizeSegments([...prev,{kind:'text',text:prev.length?' $':'$'}]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      requestAnimationFrame(()=>composerRef.current?.focus());
    }
  };
  useEffect(()=>{
    const handler=()=>{
      setComposerSegments(prev=>{
        const next=normalizeSegments([...prev,{kind:'text',text:prev.length?' $':'$'}]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      setAsOfPickerOpen(false);
      setAcMode('skill');
      setAcQuery('');
      setAcIndex(0);
      ensureSkillCatalogLoaded();
      requestAnimationFrame(()=>composerRef.current?.focus());
    };
    window.addEventListener('rwb:fingpt-open-skill-picker',handler);
    return ()=>window.removeEventListener('rwb:fingpt-open-skill-picker',handler);
  },[skillCatalog.length]);
  useEffect(()=>{
    if(!acMode && !asOfPickerOpen && !collabPickerOpen && !selectionBar && !quoteEditor)return;
    const onDown=(event:MouseEvent)=>{
      const target=event.target as HTMLElement | null;
      if(composerAnchorRef.current && target && !composerAnchorRef.current.contains(target)){
        setAcMode(null);
        setAsOfPickerOpen(false);
        setCollabPickerOpen(false);
      }
      if(selectionBar && target && !target.closest?.('[data-selection-toolbar="true"]')){
        setSelectionBar(null);
      }
      if(quoteEditor && target && !target.closest?.('[data-quote-popover="true"]') && !target.closest?.('[data-quote-edit]')){
        setQuoteEditor(null);
      }
    };
    const onKey=(event:KeyboardEvent)=>{
      if(event.key==='Escape'){
        event.stopPropagation();
        setAcMode(null);
        setAsOfPickerOpen(false);
        setCollabPickerOpen(false);
        setSelectionBar(null);
        setQuoteEditor(null);
      }
    };
    document.addEventListener('mousedown',onDown);
    document.addEventListener('keydown',onKey,true);
    return ()=>{
      document.removeEventListener('mousedown',onDown);
      document.removeEventListener('keydown',onKey,true);
    };
  },[acMode,asOfPickerOpen,collabPickerOpen,selectionBar,quoteEditor]);
  useEffect(()=>{
    if(quoteEditor){
      requestAnimationFrame(()=>{
        const el=quoteInputRef.current;
        if(el){
          el.focus();
          const len=el.value.length;
          if(typeof el.setSelectionRange==='function')el.setSelectionRange(len,len);
        }
      });
    }
  },[quoteEditor?.mode, quoteEditor && quoteEditor.mode==='edit' ? quoteEditor.quoteId : quoteEditor?.text]);
  const [narrow,setNarrow]=useState(()=>window.matchMedia('(max-width: 74rem)').matches);
  const [pending,setPending]=useState('');
  const [methods,setMethods]=useState<DeskSkill[]>([]);
  const [methodStatus,setMethodStatus]=useState('idle');
  const [methodRetry,setMethodRetry]=useState(0);
  useEffect(()=>{
    setSkills([]);setMethods([]);setMethodStatus('idle');setSelected(undefined);setRecord(undefined);
  },[p.accountNamespace]);
  const [selected,setSelected]=useState<Study>();
  const [title,setTitle]=useState('');
  const [pinned,setPinned]=useState<number>();
  const [skills,setSkills]=useState<DeskSkill[]>([]);
  const recipe=t.recipe;
  const [editing,setEditing]=useState<DeskSkill>();
  const [fields,setFields]=useState<Record<string,string>>({});
  const [record,setRecord]=useState<Answer>();
  const [output,setOutput]=useState<DataResult>();
  const [problem,setProblem]=useState('');
  const [loading,setLoading]=useState(false);
  const [local,setLocal]=useState(false);
  const referencedTickerKey=serializedComposer.referencedTickers.map(tk=>`${tk.symbol}:${tk.name||''}`).join('|');
  useEffect(()=>{
    if(!m2Enabled || local || !serializedComposer.referencedTickers.length){
      setMemoryRecall(null);
      setMemoryRecallExpanded(false);
      return;
    }
    const candidates=[...serializedComposer.referencedTickers].reverse();
    const target=candidates.find(tk=>!dismissedRecallSymbols[tk.symbol.toUpperCase()]);
    if(!target){
      setMemoryRecall(null);
      return;
    }
    const symKey=target.symbol.toUpperCase();
    const label=target.name && target.name!==target.symbol ? target.name : target.symbol;
    const attachedKeys=new Set(attachedMemories.map(item=>item.key));
    const existingMatIds=new Set(serializedComposer.referencedMaterials.map(item=>`${item.source_type}:${item.id}`));
    const filterFresh=(items:MemoryRecallItem[])=>items.filter(item=>{
      if(attachedKeys.has(item.key))return false;
      if(item.kind==='session' && p.sessionId && item.id===p.sessionId)return false;
      if((item.kind==='report' || item.kind==='knowledge') && existingMatIds.has(`${item.kind}:${item.id}`))return false;
      return true;
    });
    const cached=memoryRecallCacheRef.current.get(symKey);
    if(cached){
      const fresh=filterFresh(cached);
      setMemoryRecall(fresh.length ? {symbol:symKey,label,items:fresh} : null);
      return;
    }
    let cancelled=false;
    const timer=window.setTimeout(()=>{
      const api=m2ApiRef.current;
      if(!api)return;
      const queryTerm=target.name && target.name!==target.symbol ? target.name : target.symbol;
      const runLookup=async()=>{
        const out:MemoryRecallItem[]=[];
        const seen=new Set<string>();
        const pushUnique=(item:MemoryRecallItem)=>{
          if(seen.has(item.key))return;
          seen.add(item.key);
          out.push(item);
        };
        const [sessionRes,mentionRes]=await Promise.allSettled([
          api.searchSessions ? api.searchSessions({q:queryTerm,limit:4}) : Promise.resolve({total:0,items:[]}),
          api.searchMentions ? api.searchMentions(queryTerm,{sessionId:p.sessionId,limit:4}) : Promise.resolve({query:queryTerm,tickers:[],sessionFiles:[],knowledge:[],reports:[]}),
        ]);
        if(sessionRes.status==='fulfilled' && Array.isArray(sessionRes.value?.items)){
          const lowerName=queryTerm.toLowerCase();
          const lowerSym=symKey.toLowerCase();
          const bareCode=lowerSym.replace(/\.[a-z]+$/,'');
          const validSessions=sessionRes.value.items.filter(s=>{
            if(!s?.id || (p.sessionId && s.id===p.sessionId))return false;
            const st=(s.status || '').toLowerCase();
            if(st==='cancelled' || st==='failed' || st==='interrupted')return false;
            return true;
          });
          const isStrongMatch=(s:ResearchStudyItem)=>{
            const fields=Array.isArray(s.matchFields) ? s.matchFields : [];
            if(fields.some(f=>f==='title' || f==='source' || f==='file' || f==='ticker'))return true;
            const tLower=(s.title || '').toLowerCase();
            return tLower.includes(lowerName) || tLower.includes(lowerSym) || (bareCode.length>=4 && tLower.includes(bareCode));
          };
          const strongSessions=validSessions.filter(isStrongMatch);
          const chosenSessions=strongSessions.length > 0 ? strongSessions : validSessions.slice(0,2);
          for(const s of chosenSessions){
            const dateLabel=s.time ? timeOf(s.time) : '';
            pushUnique({
              key:`session:${s.id}`,
              kind:'session',
              id:s.id,
              title:s.title || '历史研究会话',
              subtitle:[s.harnessName || s.model || '',dateLabel].filter(Boolean).join(' · ') || '历史研究',
              href:s.href || `#/fingpt?session=${encodeURIComponent(s.id)}`,
            });
          }
        }
        if(mentionRes.status==='fulfilled' && mentionRes.value){
          for(const rep of mentionRes.value.reports || []){
            pushUnique({
              key:`report:${rep.sourceId || rep.id}`,
              kind:'report',
              id:rep.sourceId || rep.id,
              title:rep.title,
              subtitle:rep.periodLabel || rep.subtitle || '内部研报',
              version:rep.version,
            });
          }
          for(const kb of mentionRes.value.knowledge || []){
            pushUnique({
              key:`knowledge:${kb.sourceId || kb.id}`,
              kind:'knowledge',
              id:kb.sourceId || kb.id,
              title:kb.title,
              subtitle:kb.kbName || kb.subtitle || '知识库文档',
              version:kb.version,
            });
          }
        }
        const trimmed=out.slice(0,5);
        memoryRecallCacheRef.current.set(symKey,trimmed);
        if(cancelled)return;
        const fresh=filterFresh(trimmed);
        setMemoryRecall(fresh.length ? {symbol:symKey,label,items:fresh} : null);
      };
      void runLookup();
    },220);
    return ()=>{cancelled=true;window.clearTimeout(timer);};
  },[m2Enabled,local,referencedTickerKey,p.sessionId,dismissedRecallSymbols,attachedMemories.length]);
  const [search,setSearch]=useState('');
  const localDrawer=useState(false);
  const [side,setSide]=p.historyDrawer ?? localDrawer;
  const [historyQuery,setHistoryQuery]=useState('');
  const [historyFilter,setHistoryFilter]=useState('all');
  const [activeCollapsed,setActiveCollapsed]=useState(false);
  const [view,setView]=useState('tool');
  const [focus,setFocus]=useState(0);
  const [direct,setDirect]=useState('');
  const [args,setArgs]=useState('{}');
  const [domains,setDomains]=useState<Domain[]>([]);
  const terminal=useRef<HTMLDivElement>(null);
  const composerRef=useRef<FinGPTRichComposerHandle>(null);
  const attach=useRef<HTMLInputElement>(null);
  const request=useRef<AbortController | null>(null);
  const feed=useRef<HTMLDivElement>(null);
  const follow=useRef(true);
  const mode=researchModes.find(x=>x.value===p.researchDepth) || researchModes[0];
  const sessionLoading = Boolean((p.sessionId || t.loading) && (p.loading || t.loading));
  const home=!record && !pending && !t.messages.length && !t.running && !t.steps.length
    && !t.runError && !t.errorReading && t.status!=='cancelled' && !sessionLoading;
  const currentRound=t.messages.find(m=>m.turn && m.turn.id===pinned)?.turn || t.desk;
  const refs=record?.sources || (pinned ? currentRound?.sources : (m2Enabled && t.sources.length ? t.sources : (currentRound?.sources?.length ? currentRound.sources : t.sources))) || t.sources;
  const agent=(record?.mode || currentRound?.mode || t.lastMode || mode.value)==='agent';
  const deskSteps=record?.steps || (pinned ? currentRound?.steps : (currentRound?.steps?.length ? currentRound.steps : t.steps)) || t.steps;
  const activityTurns: ResearchTurnActivity[] = (() => {
    if (record) return [];
    const seen = new Map<string, ResearchTurnActivity>();
    let idx = 0;
    for (const msg of t.messages) {
      const round = msg.turn;
      if (!round) continue;
      const key = String(round.turnId || round.id);
      const existing = seen.get(key);
      if (existing) {
        if (!existing.question && msg.role === 'user' && msg.text) existing.question = msg.text;
        if (!existing.turnMeta && (msg.turnMeta || round.turnMeta)) existing.turnMeta = msg.turnMeta || round.turnMeta;
        continue;
      }
      idx += 1;
      seen.set(key, {
        id: round.id,
        turnId: round.turnId,
        roundNumber: round.roundNumber || idx,
        question: round.question || (msg.role === 'user' ? msg.text : ''),
        mode: round.mode,
        status: round.status,
        plan: round.plan || [],
        steps: round.steps || [],
        turnMeta: round.turnMeta || msg.turnMeta,
      });
    }
    return [...seen.values()];
  })();
  const grouped=agent || (record?.mode || currentRound?.mode || mode.value)==='deep';
  const [away,setAway]=useState(false);
  const [deskAway,setDeskAway]=useState(false);
  const deskScroll=useRef<HTMLDivElement>(null);
  const notesScroll=useRef(true);
  const feedProgrammaticScroll=useRef(false);
  const feedLastScrollTop=useRef(0);
  const feedTouchStartY=useRef(0);
  const feedScrollTimer=useRef<number|null>(null);
  const deskProgrammaticScroll=useRef(false);
  const deskLastScrollTop=useRef(0);
  const deskTouchStartY=useRef(0);
  const deskScrollTimer=useRef<number|null>(null);

  const releaseFeedAutoFollow=()=>{
    feedProgrammaticScroll.current=false;
    follow.current=false;
    if(feedScrollTimer.current!==null){
      globalThis.clearTimeout(feedScrollTimer.current);
      feedScrollTimer.current=null;
    }
  };

  const releaseDeskAutoFollow=()=>{
    deskProgrammaticScroll.current=false;
    notesScroll.current=false;
    if(deskScrollTimer.current!==null){
      globalThis.clearTimeout(deskScrollTimer.current);
      deskScrollTimer.current=null;
    }
  };

  const handleFeedScroll=(n:HTMLDivElement)=>{
    trackQuestion(n);
    syncScrollEdgeFade(n);
    const nearBottom=n.scrollHeight-n.scrollTop-n.clientHeight<80;
    if(nearBottom){
      feedProgrammaticScroll.current=false;
      if(feedScrollTimer.current!==null){globalThis.clearTimeout(feedScrollTimer.current);feedScrollTimer.current=null;}
      follow.current=true;
      setAway(false);
    }else if(!feedProgrammaticScroll.current){
      follow.current=false;
      setAway(true);
    }else if(n.scrollTop<feedLastScrollTop.current-2){
      releaseFeedAutoFollow();
      setAway(true);
    }
    feedLastScrollTop.current=n.scrollTop;
  };

  const handleFeedScrollToBottom=()=>{
    const el=feed.current;
    if(!el)return;
    feedProgrammaticScroll.current=true;
    feedLastScrollTop.current=el.scrollTop;
    follow.current=true;
    setAway(false);
    smoothScrollToBottom(el);
    if(feedScrollTimer.current!==null){globalThis.clearTimeout(feedScrollTimer.current);feedScrollTimer.current=null;}
    if(el.scrollHeight-el.scrollTop-el.clientHeight<80){
      feedProgrammaticScroll.current=false;
      syncScrollEdgeFade(el);
      return;
    }
    feedScrollTimer.current=globalThis.setTimeout(()=>{
      feedProgrammaticScroll.current=false;
      feedScrollTimer.current=null;
      if(feed.current)handleFeedScroll(feed.current);
    },1200) as unknown as number;
  };

  const handleDeskScroll=(el:HTMLDivElement)=>{
    syncScrollEdgeFade(el);
    const nearBottom=el.scrollHeight-el.clientHeight-el.scrollTop<65;
    if(nearBottom){
      deskProgrammaticScroll.current=false;
      if(deskScrollTimer.current!==null){globalThis.clearTimeout(deskScrollTimer.current);deskScrollTimer.current=null;}
      notesScroll.current=true;
      setDeskAway(false);
    }else if(!deskProgrammaticScroll.current){
      notesScroll.current=false;
      setDeskAway(true);
    }else if(el.scrollTop<deskLastScrollTop.current-2){
      releaseDeskAutoFollow();
      setDeskAway(true);
    }
    deskLastScrollTop.current=el.scrollTop;
  };

  const handleDeskScrollToBottom=()=>{
    const el=deskScroll.current;
    if(!el)return;
    deskProgrammaticScroll.current=true;
    deskLastScrollTop.current=el.scrollTop;
    notesScroll.current=true;
    setDeskAway(false);
    setFocus(0);
    smoothScrollToBottom(el);
    if(deskScrollTimer.current!==null){globalThis.clearTimeout(deskScrollTimer.current);deskScrollTimer.current=null;}
    if(el.scrollHeight-el.clientHeight-el.scrollTop<65){
      deskProgrammaticScroll.current=false;
      syncScrollEdgeFade(el);
      return;
    }
    deskScrollTimer.current=globalThis.setTimeout(()=>{
      deskProgrammaticScroll.current=false;
      deskScrollTimer.current=null;
      if(deskScroll.current)handleDeskScroll(deskScroll.current);
    },1200) as unknown as number;
  };
  const [full,setFull]=useState<{report:ResearchExport;roundId?:number}>();
  const [readerSourcesOpen,setReaderSourcesOpen]=useState(false);
  const [readerActiveSource,setReaderActiveSource]=useState<number | null>(null);
  const [readerLocateToken,setReaderLocateToken]=useState(0);
  const closeFullReader=()=>{
    setFull(undefined);
    setReaderSourcesOpen(false);
    setReaderActiveSource(null);
  };
  const openReaderSource=(n:number)=>{
    setReaderSourcesOpen(true);
    setReaderActiveSource(n);
    setReaderLocateToken((prev)=>prev+1);
  };
  const [downloadReport,setDownloadReport]=useState<ResearchExport>();
  const [downloadTurnId,setDownloadTurnId]=useState<string|undefined>();
  const [saving,setSaving]=useState('');
  const [exportError,setExportError]=useState('');
  const [lightboxImage,setLightboxImage]=useState<{src:string;name:string}|null>(null);
  const [localImagePreviews,setLocalImagePreviews]=useState<Record<string,string>>({});
  const [pendingSentImagePaths,setPendingSentImagePaths]=useState<string[]>([]);
  const [pendingTurnImages,setPendingTurnImages]=useState<Array<{path:string;name:string;src:string}>>([]);
  const [pendingInlineTokens,setPendingInlineTokens]=useState<InlineTokenPayload[]>([]);
  const quoteLocateTimerRef=useRef<number | null>(null);
  useEffect(()=>()=>{if(quoteLocateTimerRef.current!==null)globalThis.clearTimeout(quoteLocateTimerRef.current);},[]);
  const isImageAttachment=(name?:string,mimeType?:string):boolean=>{
    if(mimeType && /^image\//i.test(mimeType))return true;
    return /\.(png|jpe?g|webp|gif|bmp|avif|svg)$/i.test(name || '');
  };
  const safeImagePreviewSrc=(raw?:string):string=>{
    const value=(raw || '').trim();
    if(!value)return '';
    if(/^data:image\/(?:png|jpe?g|webp|gif|bmp|avif);base64,[a-z0-9+/=\s]+$/i.test(value))return value;
    return sanitizeHref(value) || '';
  };
  useEffect(()=>{
    setLocalImagePreviews({});
    setLightboxImage(null);
    setPendingSentImagePaths([]);
    setPendingTurnImages([]);
  },[p.sessionId]);
  const registerLocalImagePreviews=(files:File[])=>{
    if(typeof FileReader==='undefined' || typeof Blob==='undefined')return;
    for(const file of files){
      if(!isImageAttachment(file.name,file.type))continue;
      if(!(file instanceof Blob))continue;
      const key=file.name || 'image.png';
      try {
        const reader=new FileReader();
        reader.onload=()=>{
          if(typeof reader.result==='string' && /^data:image\/(?:png|jpe?g|webp|gif|bmp|avif);base64,/i.test(reader.result)){
            const dataUrl=reader.result;
            setLocalImagePreviews(prev=>prev[key]===dataUrl ? prev : {...prev,[key]:dataUrl});
          }
        };
        reader.readAsDataURL(file);
      } catch {
        // Ignore synthetic non-Blob test objects
      }
    }
  };
  useEffect(()=>{
    if(!lightboxImage || typeof window==='undefined')return;
    const onKey=(ev:KeyboardEvent)=>{
      if(ev.key==='Escape'){
        ev.preventDefault();
        ev.stopPropagation();
        setLightboxImage(null);
      }
    };
    window.addEventListener('keydown',onKey,true);
    return ()=>window.removeEventListener('keydown',onKey,true);
  },[lightboxImage]);
  const readMode=record?.mode || mode.value;
  const notes:Note[]=record?.notes || currentRound?.notes || t.notes.map((body,i)=>({title:'研究笔记 '+(i+1),body}));
  const sharedDesk=!!t.openReferences;
  const workspaceFiles=record?[]:(t.workspaceFiles || []);
  const inputFiles=record?[]:(t.inputFiles || []);
  const artifactFiles=record?[]:(t.artifactFiles || []);
  const allAuditFiles=[...artifactFiles, ...inputFiles, ...workspaceFiles];
  const activeInputs=inputFiles.filter(f=>f.includedInTurn!==false);
  const hasM2Artifacts=Boolean(requestedPanelFile || refs.length || notes.length || workspaceFiles.length || inputFiles.length || artifactFiles.length || (t.aiNotes?.length) || (t.todoProgress?.items?.length) || (t.aiNoteGroups?.length) || (t.userNotes?.content?.trim()) || (currentRound?.plan?.length) || t.plan.length || grouped || record);
  const deskOpen=!sharedDesk && !home && !hideDesk && !narrow && (m2Enabled ? hasM2Artifacts : !!(refs.length || notes.length || workspaceFiles.length || grouped || record));
  const running=record ? false : t.running || !!pending;
  const currentQuestion=record?.question || pending || t.messages.find(m=>m.role==='user' && m.turn && m.turn.id===pinned)?.text || t.messages.filter(m=>m.role==='user').at(-1)?.text || p.sessionTitle || '研究';
  const fileItems=record?[]:t.files;
  const latest=t.messages.filter(m=>m.role==='user').at(-1);
  const pendingQuestion=running && (!latest || (pending && latest.text!==pending));
  const questions=record?[]:t.messages.filter(m=>m.role==='user' && !m.intermediate && m.text).map(m=>m.text);
  if(pendingQuestion)questions.push(currentQuestion);
  const [activeQuestion,setActiveQuestion]=useState(0);
  function trackQuestion(el:HTMLDivElement){
    if(questions.length<2)return;
    const nodes=el.querySelectorAll<HTMLElement>('.fg-user');
    let index=nodes.length-1;
    if(el.scrollTop+el.clientHeight<el.scrollHeight-1){
      const threshold=el.scrollTop+el.clientHeight*0.15;
      while(index>0 && nodes[index].offsetTop>threshold)index--;
    }
    setActiveQuestion(Math.max(0,index));
  }
  function jumpQuestion(index:number){
    const el=feed.current;
    const target=el?.querySelectorAll<HTMLElement>('.fg-user')[index];
    if(!el || !target)return;
    follow.current=index===questions.length-1;
    el.scrollTop=Math.max(0,target.offsetTop-12);
    setActiveQuestion(index);
  }
  const tasks=record ? [] : currentRound?.plan || t.plan;
  const visibleNotes=notes.length+tasks.length;
  const noteReport=record?.answer ?? currentRound?.answer ?? t.report;
  const showWriting=!record && t.running && currentRound===t.desk;
  const taskText=tasks.map(s=>'- ['+(s.status==='completed'?'x':' ')+'] '+s.title).join('\n');
  const showSidebar=(target:string)=>{
    setWorkspace(target);setHideDesk(false);
    if(target==='refs')setM2Tab('sources');
    else if(target==='notes')setM2Tab('notes');
    else if(target==='files')setM2Tab('files');
    else if(target==='activity')setM2Tab('activity');
    if(sharedDesk)t.openReferences?.();
    else if(narrow)setPanel('detail');
  };
  const openWorkspaceFileInPanel=(file:WorkspaceFile)=>{
    showSidebar('files');
    setRequestedPanelFile({file,nonce:Date.now()+Math.random()});
  };
  const openActivityInPanel=(opts?:{turnId?:string;step?:Step;branchId?:string})=>{
    showSidebar('activity');
    setRequestedActivity({turnId:opts?.turnId,step:opts?.step,branchId:opts?.branchId,nonce:Date.now()+Math.random()});
  };
  async function handleExcerptToNotes(payload:{text:string;sourceLabel?:string;sourceId?:string}) {
    if(!t.m2 || !p.sessionId)return;
    await t.m2.excerptToNotes(payload);
    notifyToast('已摘录到我的研究笔记');
  }
  const canSteer = Boolean(t.sessionFamily === 'external_harness' && p.sessionId && (running || t.canStop || p.busy));
  const m3Ref = useRef(t.m3);
  m3Ref.current = t.m3;
  const reopenRef = useRef(t.reopen);
  reopenRef.current = t.reopen;

  // Auto-reconnect & resume live SSE stream when reloading/opening a running external-harness session
  useEffect(() => {
    const sid = p.sessionId;
    if (!sid || t.sessionFamily !== 'external_harness' || !t.running) return;
    const afterSeq = lastEventSeqRef.current.get(sid) || 0;
    const abort = typeof AbortController !== 'undefined' ? new AbortController() : null;
    let activeHandle: { close: () => void; getLastSeq: () => number } | null = null;
    let closed = false;

    const handleEvent = (_eventType: string, payload: Record<string, unknown>, seq: number) => {
      if (seq > 0) {
        const prev = lastEventSeqRef.current.get(sid) || 0;
        if (seq > prev) lastEventSeqRef.current.set(sid, seq);
      }
      if (_eventType === 'steered' && typeof payload.instruction === 'string') {
        notifyToast('已收到纠偏指令，正在续写…');
      }
    };
    const handleDone = (finalEvt?: { lastSeq?: number }) => {
      if (finalEvt?.lastSeq) {
        const prev = lastEventSeqRef.current.get(sid) || 0;
        if (finalEvt.lastSeq > prev) lastEventSeqRef.current.set(sid, finalEvt.lastSeq);
      }
      if (!closed) void reopenRef.current?.();
    };

    if (m3Ref.current?.resumeStream) {
      activeHandle = m3Ref.current.resumeStream({
        afterSeq,
        onEvent: handleEvent,
        onDone: handleDone,
        signal: abort?.signal,
      });
    } else if (typeof globalThis.fetch === 'function') {
      const connectDirect = async (attempt = 0) => {
        if (closed || abort?.signal.aborted) return;
        const seqNow = lastEventSeqRef.current.get(sid) || 0;
        try {
          const res = await globalThis.fetch(
            `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/stream?after_seq=${seqNow}`,
            {
              method: 'GET',
              credentials: 'same-origin',
              headers: { Accept: 'text/event-stream' },
              ...(abort ? { signal: abort.signal } : {}),
            },
          );
          if (!res.ok) return;
          const out = await consumeStreamBody(res, {
            lastSeq: seqNow,
            onEvent: handleEvent,
            signal: abort?.signal,
          });
          if (out.lastSeq > seqNow) lastEventSeqRef.current.set(sid, out.lastSeq);
          if (closed || abort?.signal.aborted) return;
          if (out.terminal) {
            handleDone(out.terminal);
          } else if (attempt < 3) {
            window.setTimeout(() => void connectDirect(attempt + 1), 800 * (attempt + 1));
          }
        } catch {
          if (!closed && !abort?.signal.aborted && attempt < 3) {
            window.setTimeout(() => void connectDirect(attempt + 1), 800 * (attempt + 1));
          }
        }
      };
      void connectDirect(0);
    }

    return () => {
      closed = true;
      abort?.abort();
      activeHandle?.close();
    };
  }, [p.sessionId, t.sessionFamily, t.running]);

  function captureReportSelection(targetEl: HTMLElement | null, turnId?: string) {
    if (!m2Enabled) return;
    const sel = typeof globalThis.getSelection === 'function' ? globalThis.getSelection() : null;
    const text = sel && !sel.isCollapsed ? sel.toString().trim() : '';
    if (text.length < 1) {
      setSelectionBar(null);
      return;
    }
    const anchorEl =
      sel?.anchorNode && sel.anchorNode.nodeType === 1
        ? (sel.anchorNode as HTMLElement)
        : (sel?.anchorNode?.parentElement || targetEl);
    const bodyEl = anchorEl?.closest?.('.fg-body') || targetEl?.closest?.('.fg-assistant')?.querySelector?.('.fg-body');
    if (!bodyEl) {
      setSelectionBar(null);
      return;
    }
    let heading: string | undefined;
    try {
      const headings = Array.from(bodyEl.querySelectorAll('h2, h3, h4'));
      for (const h of headings) {
        if (sel?.anchorNode && typeof h.compareDocumentPosition === 'function') {
          if (h.compareDocumentPosition(sel.anchorNode) & Node.DOCUMENT_POSITION_FOLLOWING) {
            heading = (h.textContent || '').trim();
          }
        } else {
          heading = (h.textContent || '').trim();
        }
      }
    } catch {
      /* ignore */
    }
    let prefix: string | undefined;
    let suffix: string | undefined;
    try {
      const range = sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
      if (range && typeof document !== 'undefined' && typeof document.createRange === 'function') {
        const commonEl =
          range.commonAncestorContainer.nodeType === 1
            ? (range.commonAncestorContainer as HTMLElement)
            : range.commonAncestorContainer.parentElement;
        const blockEl =
          commonEl?.closest?.('p, li, td, th, blockquote, pre, h1, h2, h3, h4, h5, h6') || bodyEl;
        const scopeEl = bodyEl.contains(blockEl) ? blockEl : bodyEl;
        const beforeRange = document.createRange();
        beforeRange.setStart(scopeEl, 0);
        beforeRange.setEnd(range.startContainer, range.startOffset);
        const rawBefore = beforeRange.toString().replace(/\s+/g, ' ').replace(/^\s+/, '');
        if (rawBefore.trim()) {
          const tail = rawBefore.length > 42 ? rawBefore.slice(-42) : rawBefore;
          prefix = `...${tail}`.slice(0, 160);
        }
        const afterRange = document.createRange();
        afterRange.setStart(range.endContainer, range.endOffset);
        afterRange.setEnd(scopeEl, scopeEl.childNodes.length);
        const rawAfter = afterRange.toString().replace(/\s+/g, ' ').replace(/\s+$/, '');
        if (rawAfter.trim()) {
          const head = rawAfter.length > 42 ? rawAfter.slice(0, 42) : rawAfter;
          suffix = `${head}...`.slice(0, 160);
        }
      }
    } catch {
      /* fallback without surrounding context */
    }
    let top = 56;
    let left = 56;
    try {
      const containerRect = mainContainerRef.current?.getBoundingClientRect?.();
      const range = sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
      const rect = range?.getBoundingClientRect?.();
      if (rect && containerRect && (rect.width > 0 || rect.height > 0)) {
        top = Math.max(12, Math.round(rect.top - containerRect.top - 42));
        const maxLeft = Math.max(12, Math.round(containerRect.width - (containerRect.width < 480 ? 256 : 220)));
        left = Math.max(12, Math.min(Math.round(rect.left - containerRect.left + rect.width / 2 - 96), maxLeft));
      }
    } catch {
      /* fallback coords */
    }
    setSelectionBar({
      text: text.slice(0, 8000),
      ...(heading ? { heading } : {}),
      ...(turnId ? { turnId } : {}),
      ...(prefix ? { prefix } : {}),
      ...(suffix ? { suffix } : {}),
      top,
      left,
    });
  }

  function jumpToQuotedTurn(token: InlineTokenPayload) {
    if (token.path) {
      const targetPath = token.path;
      const matched = allAuditFiles.find((f) => f.path === targetPath) || {
        path: targetPath,
        name: targetPath.split('/').pop() || targetPath,
        category: targetPath.startsWith('uploads/') ? 'uploads' : 'artifacts',
        previewUrl: p.sessionId ? resolveFinGPTWorkspaceHref(targetPath, p.sessionId) || '' : '',
      };
      setM2Tab('files');
      setRequestedPanelFile({ file: matched, nonce: Date.now() });
      if (t.openReferences && !p.researchSpaceOpen) {
        t.openReferences();
      } else if (!t.openReferences) {
        setHideDesk(false);
        setWorkspace('refs');
      }
      return;
    }
    const container = feed.current;
    if (!container) return;
    let targetEl: HTMLElement | null = null;
    if (token.turn_id) {
      const candidates = Array.from(container.querySelectorAll<HTMLElement>('[data-assistant-turn-id]'));
      targetEl = candidates.find((el) => el.getAttribute('data-assistant-turn-id') === token.turn_id) || null;
    }
    if (!targetEl && token.text) {
      const needle = token.text.trim().slice(0, 60);
      if (needle) {
        const assistants = Array.from(container.querySelectorAll<HTMLElement>('.fg-assistant'));
        targetEl = assistants.find((el) => (el.textContent || '').includes(needle)) || null;
      }
    }
    if (!targetEl) return;
    try {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    } catch {
      targetEl.scrollIntoView?.();
    }
    if (quoteLocateTimerRef.current !== null) {
      globalThis.clearTimeout(quoteLocateTimerRef.current);
      quoteLocateTimerRef.current = null;
    }
    container.querySelectorAll<HTMLElement>('[data-quote-locate="true"]').forEach((el) => el.removeAttribute('data-quote-locate'));
    targetEl.setAttribute('data-quote-locate', 'true');
    const located = targetEl;
    quoteLocateTimerRef.current = globalThis.setTimeout(() => {
      quoteLocateTimerRef.current = null;
      located.removeAttribute('data-quote-locate');
    }, 1500) as unknown as number;
  }

  async function submitResume(opts?: { harnessId?: string; model?: string; reasoningEffort?: string }) {
    const sid = p.sessionId;
    if (!sid || resuming || running || t.sessionFamily !== 'external_harness') return;
    setResuming(true);
    setProblem('');
    notifyToast(opts?.harnessId ? '正在切换底座并从断点续跑…' : '正在从断点续跑…');
    try {
      const onEvent = (_eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
      };
      const activeSkillIds = serializedComposer.selectedSkills;
      if (m3Ref.current?.resumeTurn) {
        await m3Ref.current.resumeTurn({
          harnessId: opts?.harnessId,
          model: opts?.model,
          reasoningEffort: opts?.reasoningEffort,
          mode: readMode,
          ...(activeSkillIds.length ? { selectedSkills: activeSkillIds } : {}),
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/resume`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              ...(opts?.harnessId ? { harness_id: opts.harnessId } : {}),
              ...(opts?.model ? { model: opts.model } : {}),
              ...(opts?.reasoningEffort ? { reasoning_effort: opts.reasoningEffort } : {}),
              ...(readMode ? { mode: readMode } : {}),
              ...(activeSkillIds.length ? { selected_skills: activeSkillIds } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `断点续跑请求失败（HTTP ${res.status}）`;
          try {
            const payload = await res.json();
            if (typeof payload?.detail === 'string') errMsg = payload.detail;
            else if (typeof payload?.message === 'string') errMsg = payload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
    } catch (err) {
      failed(err);
    } finally {
      setResuming(false);
    }
  }

  async function submitCrossReview(payload: FinGPTCrossReviewSubmitPayload) {
    const sid = p.sessionId;
    if (!sid || crossReviewing || running || t.sessionFamily !== 'external_harness') return;
    setCrossReviewing(true);
    setCrossReviewError('');
    setProblem('');
    try {
      const onEvent = (_eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
      };
      setCrossReviewTarget(null);
      notifyToast('已发起独立交叉复核…');
      if (m3Ref.current?.startCrossReviewStream) {
        await m3Ref.current.startCrossReviewStream({
          targetTurnId: payload.targetTurnId,
          reviewerHarnessId: payload.reviewerHarnessId,
          reviewerModel: payload.reviewerModel,
          reviewerReasoningEffort: payload.reviewerReasoningEffort,
          perspective: payload.perspective,
          instructions: payload.instructions,
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/cross-review`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              reviewer_harness_id: payload.reviewerHarnessId,
              perspective: payload.perspective,
              ...(payload.targetTurnId ? { target_turn_id: payload.targetTurnId } : {}),
              ...(payload.reviewerModel ? { reviewer_model: payload.reviewerModel } : {}),
              ...(payload.reviewerReasoningEffort ? { reviewer_reasoning_effort: payload.reviewerReasoningEffort } : {}),
              ...(payload.instructions ? { instructions: payload.instructions } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `交叉复核请求失败（HTTP ${res.status}）`;
          try {
            const errPayload = await res.json();
            if (typeof errPayload?.detail === 'string') errMsg = errPayload.detail;
            else if (typeof errPayload?.message === 'string') errMsg = errPayload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      notifyToast('独立交叉复核已完成');
    } catch (err) {
      const msg = errorText(err);
      setCrossReviewError(msg);
      failed(err);
    } finally {
      setCrossReviewing(false);
    }
  }

  async function submitRerunBranch(payload: {
    branchId: string;
    turnId?: string;
    instruction?: string;
    refreshSynthesis?: boolean;
  }) {
    const sid = p.sessionId;
    if (!sid || running || crossReviewing || rerunningBranchId || t.sessionFamily !== 'external_harness') return;
    setRerunningBranchId(payload.branchId);
    setProblem('');
    let terminalStatus = '';
    let streamError = '';
    try {
      const onEvent = (eventType: string, evPayload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
        if (eventType === 'error' || eventType === 'collab_branch_failed') {
          const msg =
            typeof evPayload?.message === 'string'
              ? evPayload.message
              : typeof evPayload?.error === 'string'
                ? evPayload.error
                : '';
          if (msg) streamError = msg;
          terminalStatus = 'failed';
        } else if (eventType === 'done' || eventType === 'turn_end' || eventType === 'cancelled') {
          const st =
            typeof evPayload?.status === 'string'
              ? evPayload.status.toLowerCase()
              : eventType === 'cancelled'
                ? 'cancelled'
                : '';
          if (st) terminalStatus = st;
          if (typeof evPayload?.error === 'string' && evPayload.error) {
            streamError = evPayload.error;
          }
        }
      };
      notifyToast(payload.refreshSynthesis === false ? '已开始重跑本章…' : '已开始重跑本章并将在完成后刷新终稿…');
      if (m3Ref.current?.rerunBranch) {
        const res = await m3Ref.current.rerunBranch(payload.branchId, {
          turnId: payload.turnId,
          instruction: payload.instruction,
          refreshSynthesis: payload.refreshSynthesis,
          onEvent,
        });
        if (!terminalStatus && res?.status) {
          terminalStatus = String(res.status).toLowerCase();
        }
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/branches/${encodeURIComponent(payload.branchId)}/rerun`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              ...(payload.turnId ? { turn_id: payload.turnId } : {}),
              ...(payload.instruction ? { instruction: payload.instruction } : {}),
              refresh_synthesis: payload.refreshSynthesis !== false,
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `单章重跑请求失败（HTTP ${res.status}）`;
          try {
            const errPayload = await res.json();
            if (typeof errPayload?.error?.message === 'string') errMsg = errPayload.error.message;
            else if (typeof errPayload?.detail === 'string') errMsg = errPayload.detail;
            else if (typeof errPayload?.message === 'string') errMsg = errPayload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      if (terminalStatus === 'failed' || terminalStatus === 'error' || streamError) {
        const errMsg = streamError || '单章重跑失败';
        setProblem(errMsg);
        notifyToast(errMsg, { tone: 'error' });
      } else if (terminalStatus === 'stopped' || terminalStatus === 'cancelled') {
        notifyToast('已停止单章重跑');
      } else {
        notifyToast(payload.refreshSynthesis === false ? '单章重跑已完成' : '单章重跑与终稿刷新已完成');
      }
    } catch (err) {
      failed(err);
    } finally {
      setRerunningBranchId('');
    }
  }

  async function submitSteer(instructionText = serializedComposer.prompt || draft) {
    const prevFocusList = serializedComposer.focusSelections;
    const steerImageFiles = composerImageInputs;
    const steerImageAtts = imageAttachments;
    const clean =
      instructionText.trim() ||
      (prevFocusList.length > 0 ? synthesizePromptFromQuotes(prevFocusList) : '') ||
      (steerImageFiles.length > 0 || steerImageAtts.length > 0 ? '请结合新上传的图片调整当前研究。' : '');
    const sid = p.sessionId;
    if (!canSteer || !clean || steering || !sid) return;
    const invalidErr = findInvalidAsOfError(composerSegments);
    if (invalidErr) {
      setAsOfError(invalidErr);
      return;
    }
    setSteering(true);
    setProblem('');
    setAsOfError('');
    const prevSegments = composerSegments;
    const prevFocus = prevFocusList[0] || null;
    const steerImageTokens: InlineTokenPayload[] = [
      ...steerImageFiles.map((f) => ({
        kind: 'file' as const,
        id: f.path,
        path: f.path,
        label: f.title || f.name,
        source_type: 'image_attachment',
      })),
      ...steerImageAtts.map((a) => ({
        kind: 'file' as const,
        id: a.id,
        path: a.id,
        label: a.name,
        source_type: 'image_attachment',
      })),
    ];
    const combinedInlineTokens = [...steerImageTokens, ...serializedComposer.inlineTokens];
    const prevInlineTokens = combinedInlineTokens.length ? combinedInlineTokens : undefined;
    const prevPendingImages = [
      ...steerImageFiles.map((f) => ({
        path: f.path,
        name: f.title || f.name,
        src: safeImagePreviewSrc(
          localImagePreviews[f.name] ||
            f.previewUrl ||
            resolveFinGPTWorkspaceHref(f.path, sid) ||
            '',
        ),
      })),
      ...steerImageAtts.map((a) => ({
        path: a.id,
        name: a.name,
        src: safeImagePreviewSrc(localImagePreviews[a.name] || ''),
      })),
    ];
    setPendingSteer({
      text: clean,
      tokens: prevInlineTokens,
      images: prevPendingImages.length ? prevPendingImages : undefined,
      status: 'pending',
    });
    if (steerImageFiles.length) {
      const sentPaths = steerImageFiles.map((f) => f.path);
      setPendingSentImagePaths((prev) => Array.from(new Set([...prev, ...sentPaths])));
    }
    setComposerSegments([]);
    syncDraftToHost('');
    try {
      const onEvent = (eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
        if (
          eventType === 'steered' ||
          eventType === 'turn_started' ||
          eventType === 'thinking' ||
          eventType === 'step' ||
          eventType === 'tool_call' ||
          eventType === 'token' ||
          eventType === 'done'
        ) {
          setPendingSteer((cur) => (cur && cur.status === 'pending' ? { ...cur, status: 'read' } : cur));
        }
      };
      const activeSkillIds = serializedComposer.selectedSkills;
      const effectiveAsOf = serializedComposer.asOfDate || p.researchAsOf || undefined;
      const activePicker = p.harnessPickerData?.active;
      const activeHarnessId = activePicker?.harnessId || undefined;
      const activeModelId = activePicker?.modelId || undefined;
      const activeReasoning = activePicker?.reasoningEffort || undefined;
      if (m3Ref.current?.steerTurn) {
        await m3Ref.current.steerTurn({
          instruction: clean,
          mode: deepResearch ? 'agent' : 'quick',
          ...(activeHarnessId ? { harnessId: activeHarnessId } : {}),
          ...(activeModelId ? { model: activeModelId } : {}),
          ...(activeReasoning ? { reasoningEffort: activeReasoning } : {}),
          asOf: effectiveAsOf,
          ...(activeSkillIds.length ? { selectedSkills: activeSkillIds } : {}),
          ...(prevFocus ? { focusSelection: prevFocus } : {}),
          ...(prevFocusList.length ? { focusSelections: prevFocusList } : {}),
          ...(prevInlineTokens ? { inlineTokens: prevInlineTokens } : {}),
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/steer`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              instruction: clean,
              mode: deepResearch ? 'agent' : 'quick',
              ...(activeHarnessId ? { harness_id: activeHarnessId } : {}),
              ...(activeModelId ? { model: activeModelId } : {}),
              ...(activeReasoning ? { reasoning_effort: activeReasoning } : {}),
              ...(effectiveAsOf ? { as_of: effectiveAsOf } : {}),
              ...(activeSkillIds.length ? { selected_skills: activeSkillIds } : {}),
              ...(prevFocus
                ? {
                    focus_selection: {
                      text: prevFocus.text,
                      ...(prevFocus.note ? { note: prevFocus.note } : {}),
                      ...(prevFocus.heading ? { heading: prevFocus.heading } : {}),
                      ...(prevFocus.turnId ? { turn_id: prevFocus.turnId } : {}),
                    },
                  }
                : {}),
              ...(prevFocusList.length
                ? {
                    focus_selections: prevFocusList.map((fc) => ({
                      text: fc.text,
                      ...(fc.note ? { note: fc.note } : {}),
                      ...(fc.heading ? { heading: fc.heading } : {}),
                      ...(fc.turnId ? { turn_id: fc.turnId } : {}),
                    })),
                  }
                : {}),
              ...(prevInlineTokens ? { inline_tokens: prevInlineTokens } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `纠偏请求失败（HTTP ${res.status}）`;
          try {
            const payload = await res.json();
            if (typeof payload?.detail === 'string') errMsg = payload.detail;
            else if (typeof payload?.message === 'string') errMsg = payload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
    } catch (err) {
      setPendingSteer(null);
      if (steerImageFiles.length) {
        const sentSet = new Set(steerImageFiles.map((f) => f.path));
        setPendingSentImagePaths((prev) => prev.filter((item) => !sentSet.has(item)));
      }
      setComposerSegments(prevSegments);
      syncDraftToHost(serializeComposerSegments(prevSegments).plainText);
      failed(err);
    } finally {
      setSteering(false);
      setPendingSteer(null);
    }
  }
  const enabled=!pending && !p.busy && !t.running && !p.loading && !loading;
  const picked=[...t.toolIds,...t.methodIds,p.selectedSkill].filter(Boolean);
  const modelValue=local?'local':p.model;
  const modelGroups=new Map<string,typeof p.modelOptions>();
  for(const option of p.modelOptions){
    const group=option.group || '';
    if(!modelGroups.has(group))modelGroups.set(group,[]);
    modelGroups.get(group)?.push(option);
  }

  const functions=[...t.tools,...t.capabilities];
  const openExport=(report:ResearchExport,turnId?:string)=>{setExportError('');setDownloadTurnId(turnId);setDownloadReport(report);};
  const [promotingReport,setPromotingReport]=useState(false);

  async function promoteToReportStudio(report:ResearchExport,turnId?:string){
    if(promotingReport)return;
    const body=(report.markdown || '').trim();
    if(!body){notifyToast('当前回答暂无可转为报告的正文内容',{tone:'warning'});return;}
    setPromotingReport(true);
    try{
      const title=reportTitle(report);
      const sourceRunId=p.sessionId || turnId || `fingpt-${Date.now()}`;
      const fingerprintSeed=`${sourceRunId}:${turnId || 'latest'}:${body.length}:${body.slice(0,80)}`;
      let h=2166136261;
      for(let idx=0;idx<fingerprintSeed.length;idx+=1){h^=fingerprintSeed.charCodeAt(idx);h=Math.imul(h,16777619);}
      const requestId=`fingpt-promote-${(h>>>0).toString(16)}`;

      const seenAttach=new Set<string>();
      const attachments=allAuditFiles
        .filter(f=>{
          const lower=(f.name || f.path || '').toLowerCase();
          return Boolean(f.path) && (lower.endsWith('.chart.json') || lower.endsWith('.xlsx'));
        })
        .filter(f=>{
          const key=f.path || f.name;
          if(seenAttach.has(key))return false;
          seenAttach.add(key);
          return true;
        })
        .slice(0,16)
        .map(f=>({
          filename:f.name || f.path.split('/').pop() || 'artifact',
          kind:/\.chart\.json$/i.test(f.name || f.path) ? 'chart_json' : 'excel',
          source_rel_path:f.path,
          title:f.title || f.name,
        }));

      const citations=(report.sources || []).slice(0,48).map((rawSrc,idx)=>{
        const s=rawSrc as Source & {sourceKind?:string;accessedAt?:string;datasetId?:string};
        return {
          source_kind:s.sourceKind==='datahub' ? 'observation' : 'fingpt_session',
          source_id:String(s.id || `S${idx+1}`),
          source_version:String(s.asof || turnId || 'v1'),
          source_label:String(s.title || s.provider || `来源 ${idx+1}`).slice(0,200),
          captured_at:String(s.asof || s.accessedAt || ''),
          target_kind:'report_level' as const,
        };
      });

      const evidence_refs=(report.sources || []).slice(0,48).map((rawSrc,idx)=>{
        const s=rawSrc as Source & {sourceKind?:string;accessedAt?:string;datasetId?:string};
        const isDatahub=s.sourceKind==='datahub';
        return {
          evidence_id:String(s.id || `ev_${idx+1}`),
          origin_kind:isDatahub ? 'datahub_capture' : 'dossier_attachment',
          source_kind:isDatahub ? 'datahub' : 'fingpt_session',
          source_ref:String(s.url || s.datasetId || s.id || ''),
          capture_ref:isDatahub ? String(s.datasetId || `capture:${s.id || idx+1}`) : '',
          as_of:String(s.asof || ''),
          label:String(s.title || s.provider || '').slice(0,200),
          as_knowledge_original:false,
        };
      });

      const headers:Record<string,string>={
        'Content-Type':'application/json',
        Accept:'application/json',
        'X-Research-User-Action':'?1',
        'Idempotency-Key':requestId,
      };
      const pageUser=(globalThis as {__RWB_USER_ID__?:string}).__RWB_USER_ID__;
      if(pageUser)headers['X-RWB-Page-User']=pageUser;

      const resp=await fetch('/api/research/report-runs/handoffs/drafts',{
        method:'POST',
        credentials:'same-origin',
        headers,
        body:JSON.stringify({
          source_kind:'fingpt_session',
          source_run_id:sourceRunId,
          source_version:turnId || 'v1',
          source_title:title,
          source_route:p.sessionId ? `#/fingpt?session=${encodeURIComponent(p.sessionId)}` : '#/fingpt',
          request_id:requestId,
          title,
          summary:body.slice(0,360),
          markdown:body,
          data_as_of:t.mountedCapabilities?.asOf || '',
          citations,
          evidence_refs,
          attachments,
          auto_attach_session_artifacts:Boolean(p.sessionId),
        }),
      });
      if(!resp.ok){
        const rawErr=await resp.json().catch(()=>null);
        const errBody=(rawErr && typeof rawErr==='object' ? rawErr : {}) as {error?:string | {code?:string;message?:string};message?:string;detail?:string};
        const errCode=typeof errBody.error==='string' ? errBody.error : (errBody.error?.code || (typeof errBody.detail==='string' ? errBody.detail : ''));
        const errMsg=typeof errBody.error==='object' && errBody.error?.message ? errBody.error.message : (errBody.message || (typeof errBody.detail==='string' ? errBody.detail : ''));
        const friendly=
          errCode==='primary_administrator_required'
            ? '仅主账号管理员可执行「转为报告」操作'
            : errCode==='explicit_user_action_required'
              ? '需要明确用户操作确认后才能转为报告'
              : errCode==='handoff_identity_required'
                ? '当前会话缺少主账号身份上下文，请刷新页面后重试'
                : errMsg || `转为报告失败（HTTP ${resp.status}）`;
        throw new Error(friendly);
      }
      const saved=await resp.json() as {
        workflow_id?:string;
        run_id?:string;
        draft_id?:string;
        studio_url?:string;
        editor_url?:string;
        attached_artifacts?:Array<{filename?:string}>;
      };
      const wfId=String(saved.workflow_id || '');
      const runId=String(saved.run_id || saved.draft_id || '');
      const targetRoute=
        saved.studio_url ||
        (wfId && runId
          ? `#/reports/${encodeURIComponent(wfId)}?tab=production&view=edit&run=${encodeURIComponent(runId)}`
          : saved.editor_url || '#/reports');
      const attCount=(saved.attached_artifacts || []).length;
      notifyToast(
        attCount > 0
          ? `已一键转为报告草稿（保留 ${attCount} 份图表/Excel 附件），正在进入报告工作室`
          : '已一键转为报告草稿，正在进入报告工作室',
        {tone:'success'},
      );
      setFull(undefined);
      if(typeof window!=='undefined' && targetRoute){
        window.location.hash=targetRoute;
      }
    }catch(err){
      t.log('fingpt_promote_report_failed');
      notifyToast(errorText(err),{tone:'error'});
    }finally{
      setPromotingReport(false);
    }
  }
  async function saveReport(format:string){
    if(!downloadReport || saving)return;
    setSaving(format);setExportError('');
    const report=downloadReport;
    const file=exportName(report);
    try{
      if(format==='pdf')printReport(report);
      else if(format==='png')download(await exportImage(report),file+'.png');
      else if(format==='docx')download(wordDocument(report),file+'.docx');
      else download(new Blob([reportWithSources(report)],{type:'text/markdown;charset=utf-8'}),file+'.md');
      setDownloadReport(undefined);
    }catch(error){t.log('report_export_failed');setExportError(errorText(error));}
    finally{setSaving('');}
  }
  const openPanel=(name:string)=>{setPanel(name);setProblem('');setFocus(0);};
  function dismiss() {
    request.current?.abort();request.current=null;setLoading(false);setPanel('');
    if(!record?.local)setOutput(undefined);
    setProblem('');setFocus(0);setDirect('');
  }
  const failed=(err:unknown)=>{t.log('action_failed');setProblem(errorText(err));};
  async function run(action:()=>void|Promise<void>){
    try {setProblem('');await action();} catch(err){failed(err);}
  }
  function fill(text:string,append=false) {
    const next=append && draft.trim() && draft.trim()!==text ? draft.trim()+'\n\n'+text : text;
    setPlainDraft(next);syncDraftToHost(next);
    requestAnimationFrame(()=>{composerRef.current?.focus();});
  }
  function startNew(){
    setPinned(undefined);setLocal(false);setAsOfError('');
    dismiss();setRecord(undefined);setPending('');setSide(false);
    void run(async()=>{await t.reset();lastSyncedDraftRef.current='';setComposerSegments([]);});
  }
  useEffect(()=>{
    const media=window.matchMedia('(max-width: 74rem)');
    const update=()=>{setNarrow(media.matches);if(!media.matches)setPanel(current=>current==='detail'?'':current);};
    media.addEventListener('change',update);
    return ()=>media.removeEventListener('change',update);
  },[]);
  useEffect(()=>{
    const closeMenu=()=>addMenu.current?.hidePopover?.();
    window.addEventListener('resize',closeMenu);
    return ()=>window.removeEventListener('resize',closeMenu);
  },[]);
  useLayoutEffect(()=>{
    const sessionChanged=p.sessionId!==lastDraftSessionIdRef.current;
    if(!sessionChanged && p.draft===lastSyncedDraftRef.current)return;
    lastDraftSessionIdRef.current=p.sessionId;
    const cleanText=p.draft && p.draft.trim() ? p.draft : '';
    setPlainDraft(cleanText);
    lastSyncedDraftRef.current=p.draft;
    if(p.draft && !cleanText){
      lastSyncedDraftRef.current='';
      t.setDraft('');
    }
  },[p.draft,p.sessionId]);
  function applyPrefill(prompt:string,replace=false) {
    const result=t.prefill(prompt,replace);
    if(result!=='applied'){setPrefill(prompt);return;}
    setPrefill('');setPinned(undefined);setLocal(false);setRecord(undefined);
    setPlainDraft(prompt);
    requestAnimationFrame(()=>{composerRef.current?.focus();});
  }
  const lastInboundHashRef = useRef('');
  useEffect(()=>{
    if(p.sessionId){setPrefill('');return;}
    const consumePrefill=()=>{
      const queued=takePrompt(p.accountNamespace);
      if(queued){
        if(enabled)applyPrefill(queued);
        else setPrefill(queued);
        return;
      }
      const currentHash = typeof window !== 'undefined' ? window.location?.hash || '' : '';
      if (!currentHash || currentHash === lastInboundHashRef.current) return;
      const inbound = parseInboundFinGPTParams(currentHash);
      const inboundText = inbound.prompt || (inbound.symbol ? `请分析 ${inbound.symbol} 的最新基本面、估值分位与核心催化/风险` : '');
      if (inboundText) {
        lastInboundHashRef.current = currentHash;
        if (enabled) applyPrefill(inboundText);
        else setPrefill(inboundText);
      }
    };
    consumePrefill();
    window.addEventListener('rwb:fingpt-prefill',consumePrefill);
    window.addEventListener('hashchange',consumePrefill);
    return ()=>{
      window.removeEventListener('rwb:fingpt-prefill',consumePrefill);
      window.removeEventListener('hashchange',consumePrefill);
    };
  },[p.sessionId,p.accountNamespace,enabled]);
  useLayoutEffect(()=>{
    const container=terminal.current?.parentElement;
    const dock=document.querySelector('.rwb-icon-dock');
    if(!container || !dock)return;
    function resize() {
      if(!container || !dock)return;
      const inset=Math.max(0,dock.getBoundingClientRect().right-container.getBoundingClientRect().left);
      container.style.setProperty('--fg-dock-inset',inset+'px');
    }
    resize();
    const observer=new ResizeObserver(resize);
    observer.observe(dock);observer.observe(container);
    return ()=>{observer.disconnect();container.style.removeProperty('--fg-dock-inset');};
  },[]);
  useEffect(()=>{
    const abort=new AbortController();
    void t.skills(abort.signal).then(rows=>{if(!abort.signal.aborted)setSkills(rows);})
      .catch(()=>{if(!abort.signal.aborted)t.log('skills_unavailable');});
    return ()=>abort.abort();
  },[p.accountNamespace]);
  useEffect(()=>{
    if(panel!=='tools' || view!=='desk')return;
    const abort=new AbortController();
    setMethodStatus('loading');
    void t.methods(abort.signal).then(rows=>{
      if(abort.signal.aborted)return;
      setMethods(rows);setMethodStatus('loaded');
    }).catch(()=>{
      if(abort.signal.aborted)return;
      t.log('strategy_directory_unavailable');setMethods([]);setMethodStatus('failed');
    });
    return ()=>abort.abort();
  },[panel,view,methodRetry,p.accountNamespace]);
  const allSkills=[...skills,...methods];
  useEffect(()=>{follow.current=true;setFull(undefined);setDownloadReport(undefined);setRecord(undefined);setPinned(undefined);setHideDesk(false);setWorkspace('refs');setM2Tab('sources');setSide(false);setQuoteEditor(null);setSelectionBar(null);setPendingSteer(null);setCollabPickerOpen(false);setCollabModelMenuId('');setCrossReviewTarget(null);setCrossReviewError('');dismiss();return ()=>request.current?.abort();},[p.sessionId]);
  useEffect(()=>{
    if(!p.requestedResearchTab)return;
    if(p.requestedResearchTab.tab==='activity' && p.requestedResearchTab.branchId){
      openActivityInPanel({turnId:p.requestedResearchTab.turnId,branchId:p.requestedResearchTab.branchId});
      return;
    }
    setM2Tab(p.requestedResearchTab.tab);
    setHideDesk(false);
    setFocus(0);
  },[p.requestedResearchTab]);
  useLayoutEffect(()=>{
    const el=feed.current;
    if(!el)return;
    if(follow.current && !feedProgrammaticScroll.current)el.scrollTop=el.scrollHeight;
    trackQuestion(el);
    syncScrollEdgeFade(el);
  },[p.messages,t.steps.length,t.desk?.answer.length,record,questions.length]);
  useLayoutEffect(()=>{
    const el=feed.current;
    if(!el)return;
    syncScrollEdgeFade(el);
    if(typeof ResizeObserver==='undefined')return;
    const observer=new ResizeObserver(()=>{
      if(follow.current && !feedProgrammaticScroll.current)el.scrollTop=el.scrollHeight;
      syncScrollEdgeFade(el);
    });
    observer.observe(el);
    return ()=>observer.disconnect();
  },[home]);
  useLayoutEffect(()=>{
    const el=deskScroll.current;
    if(!el)return;
    if(notesScroll.current && !deskProgrammaticScroll.current && !focus && running)el.scrollTop=el.scrollHeight;
    syncScrollEdgeFade(el);
  },[refs.length,notes.length,running,workspace,focus]);
  const focusClearTimerRef=useRef<number | null>(null);
  useEffect(()=>()=>{
    if(feedScrollTimer.current!==null)globalThis.clearTimeout(feedScrollTimer.current);
    if(deskScrollTimer.current!==null)globalThis.clearTimeout(deskScrollTimer.current);
    if(focusClearTimerRef.current!==null)globalThis.clearTimeout(focusClearTimerRef.current);
  },[]);
  useEffect(()=>{
    if(!focus || m2Enabled)return;
    const frame=requestAnimationFrame(()=>{
      const node=document.getElementById('fg-source-'+focus);
      node?.scrollIntoView({behavior:'smooth',block:'center'});
    });return ()=>cancelAnimationFrame(frame);
  },[focus,m2Enabled,panel,workspace,hideDesk,pinned,p.referenceHost,m2Tab]);
  function source(n:number,turnId?:number){
    if(!m2Enabled)setPinned(turnId);
    showSidebar('refs');
    if(focusClearTimerRef.current!==null){
      globalThis.clearTimeout(focusClearTimerRef.current);
      focusClearTimerRef.current=null;
    }
    if(focus===n){
      setFocus(0);
      requestAnimationFrame(()=>setFocus(n));
    }else{
      setFocus(n);
    }
    const timer = globalThis.setTimeout(()=>{
      focusClearTimerRef.current=null;
      if(typeof window==='undefined' || typeof document==='undefined')return;
      setFocus(0);
    },2400);
    if(typeof timer==='object' && timer && 'unref' in timer && typeof (timer as {unref?:()=>void}).unref==='function'){
      (timer as {unref:()=>void}).unref();
    }
    focusClearTimerRef.current=timer as unknown as number;
  }
  async function fetchFor(name:string,task:(signal:AbortSignal)=>Promise<void>){
    request.current?.abort();
    const abort=new AbortController();request.current=abort;setLoading(true);openPanel(name);
    try {await task(abort.signal);} catch(err){if(!abort.signal.aborted)failed(err);}
    finally{if(request.current===abort)setLoading(false);}
  }
  function synthesizePromptFromQuotes(quotes:FocusSelection[]):string {
    if(!quotes.length)return '';
    const notes=quotes.map(q=>(q.note || '').trim()).filter(Boolean);
    if(notes.length===1 && quotes.length===1)return notes[0];
    if(notes.length>0)return notes.map((n,idx)=>`${idx+1}. ${n}`).join('\n');
    return quotes.length===1 ? '请针对上述引用内容展开核验与分析。' : `请逐条核验并回应以上 ${quotes.length} 处引用内容。`;
  }
  function saveQuoteEditor(sendImmediately = false){
    if(!quoteEditor)return;
    const cleanNote=quoteEditor.note.trim();
    let nextSegs:ComposerSegment[];
    if(quoteEditor.mode==='edit'){
      nextSegs=normalizeSegments(
        composerSegments.map(seg=>
          seg.kind==='quote' && seg.id===quoteEditor.quoteId
            ? {
                ...seg,
                note: cleanNote || undefined,
                label: (cleanNote || seg.text || '').slice(0,80),
              }
            : seg,
        ),
      );
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
    }else{
      const tokenId=`q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2,6)}`;
      const quoteToken:InlineTokenPayload={
        kind:'quote',
        id:tokenId,
        text:quoteEditor.text.slice(0,8000),
        label:(cleanNote || quoteEditor.text).slice(0,80),
        ...(cleanNote?{note:cleanNote.slice(0,2000)}:{}),
        ...(quoteEditor.heading?{heading:quoteEditor.heading.slice(0,240)}:{}),
        ...(quoteEditor.turnId?{turn_id:quoteEditor.turnId.slice(0,120)}:{}),
        ...(quoteEditor.prefix?{prefix:quoteEditor.prefix.slice(0,160)}:{}),
        ...(quoteEditor.suffix?{suffix:quoteEditor.suffix.slice(0,160)}:{}),
      };
      nextSegs=normalizeSegments([...composerSegments, quoteToken, {kind:'text',text:' '}]);
      if(!sendImmediately && composerRef.current){
        composerRef.current.insertToken(quoteToken);
      }else{
        setComposerSegments(nextSegs);
        syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
      }
    }
    setQuoteEditor(null);
    if(sendImmediately && enabled && !local){
      submit(undefined, nextSegs);
    }else{
      requestAnimationFrame(()=>composerRef.current?.focus());
    }
  }
  function handleQuoteFromFile(payload: FileQuotePayload) {
    const cleanNote = (payload.note || '').trim();
    const tokenId = `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
    const quoteToken: InlineTokenPayload = {
      kind: 'quote',
      id: tokenId,
      text: payload.text.slice(0, 8000),
      label: (cleanNote || payload.heading || payload.text).slice(0, 80),
      ...(cleanNote ? { note: cleanNote.slice(0, 2000) } : {}),
      ...(payload.heading ? { heading: payload.heading.slice(0, 240) } : {}),
      ...(payload.path ? { path: payload.path.slice(0, 500) } : {}),
      ...(payload.prefix ? { prefix: payload.prefix.slice(0, 160) } : {}),
      ...(payload.suffix ? { suffix: payload.suffix.slice(0, 160) } : {}),
    };
    const nextSegs = normalizeSegments([...composerSegments, quoteToken, { kind: 'text', text: ' ' }]);
    if (payload.sendImmediately && enabled && !local) {
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
      const maxBtn = document.querySelector<HTMLButtonElement>('.context-panel[data-wide="true"] [data-space-maximize="true"]');
      if (maxBtn) maxBtn.click();
      submit(undefined, nextSegs);
      return;
    }
    if (composerRef.current) {
      composerRef.current.insertToken(quoteToken);
    } else {
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
    }
    notifyToast(`已引用至输入框（${payload.heading}）`);
  }
  function submit(overrideQuestion?:string, overrideSegments?:ComposerSegment[]) {
    const currentSegs =
      overrideQuestion !== undefined
        ? [{kind:'text' as const,text:overrideQuestion}]
        : (overrideSegments !== undefined ? overrideSegments : composerSegments);
    const serialized = serializeComposerSegments(currentSegs);
    const activeQuotes = serialized.focusSelections;
    const trimmedPrompt = (overrideQuestion !== undefined ? overrideQuestion : serialized.prompt).trim();
    const rawQuestion =
      trimmedPrompt ||
      (overrideQuestion === undefined && activeQuotes.length > 0 ? synthesizePromptFromQuotes(activeQuotes) : '') ||
      (overrideQuestion === undefined && hasUploadedImages ? '请分析已上传的图片。' : '');
    const useCompareWorkflow = overrideQuestion === undefined && compareMode;
    const baseQuestion = useCompareWorkflow
      ? buildCompareWorkflowPrompt(rawQuestion, serialized.referencedTickers)
      : rawQuestion;
    const memoryBlock = overrideQuestion === undefined ? buildMemoryContextBlock(attachedMemories) : '';
    const question = memoryBlock && baseQuestion ? `${baseQuestion}\n\n${memoryBlock}` : baseQuestion;
    if(overrideQuestion === undefined){
      const invalidErr = findInvalidAsOfError(currentSegs);
      if(invalidErr){
        setAsOfError(invalidErr);
        return;
      }
      if(asOfError) return;
    }
    if(!enabled || t.errorReading || !question)return;
    setAsOfError('');
    if(local) {
      void fetchFor('lookup',async signal=>{
        const result=await t.lookup(question,signal);
        if(signal.aborted)return;
        const answer=t.summarize(question,result);
        setOutput(result);setWorkspace('refs');setHideDesk(false);setPanel('');setRecord(answer);
        follow.current=true;setAway(false);
      });
      return;
    }
    follow.current=true;
    void run(async()=>{
      if(!t.ready)throw new Error('请先配置工作台模型，或选择「本地检索」直接查 DataHub。');
      setPending(question);setHideDesk(false);setWorkspace('refs');
      setPinned(undefined);
      const sendSkillIds=Array.from(new Set([...serialized.selectedSkills,...pinnedSkillIds]));
      const currentFocusList:FocusSelection[]=activeQuotes;
      const currentFocus=currentFocusList[0] || null;
      const effectiveAsOf=serialized.asOfDate || p.researchAsOf || undefined;
      const activeCollab:CollaborationConfig | undefined=
        m2Enabled && !local && collabEnabled && collabWorkers.length>0
          ? {enabled:true,workers:collabWorkers.slice(0,2)}
          : undefined;
      const isFirstTurnInSession=t.messages.length===0;
      const autoPlanForDeep=Boolean(m2Enabled && !local && deepResearch && isFirstTurnInSession && !activeCollab);
      const effectivePlanFirst=Boolean(planMode || serialized.planFirst || autoPlanForDeep);
      const turnImageFiles=overrideQuestion===undefined ? composerImageInputs : [];
      const turnImageAtts=overrideQuestion===undefined ? imageAttachments : [];
      const imageInlineTokens:InlineTokenPayload[]=[
        ...turnImageFiles.map(f=>({
          kind:'file' as const,
          id:f.path,
          path:f.path,
          label:f.title || f.name,
          source_type:'image_attachment',
        })),
        ...turnImageAtts.map(a=>({
          kind:'file' as const,
          id:a.id,
          path:a.id,
          label:a.name,
          source_type:'image_attachment',
        })),
      ];
      const baseInlineTokens=
        planMode && !serialized.inlineTokens.some(tok=>tok.kind==='plan')
          ? [{kind:'plan' as const,id:'plan',label:'Plan'},...serialized.inlineTokens]
          : serialized.inlineTokens;
      const effectiveInlineTokens=imageInlineTokens.length
        ? [...imageInlineTokens,...baseInlineTokens]
        : baseInlineTokens;
      const hasRichTokens=effectiveInlineTokens.some(tok=>tok.kind!=='text');
      const sentImagePathsThisTurn=turnImageFiles.map(f=>f.path);
      const optimisticImagesThisTurn=[
        ...turnImageFiles.map(f=>({
          path:f.path,
          name:f.title || f.name,
          src:safeImagePreviewSrc(
            localImagePreviews[f.name] ||
            f.previewUrl ||
            (p.sessionId ? resolveFinGPTWorkspaceHref(f.path,p.sessionId) : '') ||
            '',
          ),
        })),
        ...turnImageAtts.map(a=>({
          path:a.id,
          name:a.name,
          src:safeImagePreviewSrc(localImagePreviews[a.name] || ''),
        })),
      ];
      if(sentImagePathsThisTurn.length){
        setPendingSentImagePaths(prev=>Array.from(new Set([...prev,...sentImagePathsThisTurn])));
      }
      if(optimisticImagesThisTurn.length){
        setPendingTurnImages(optimisticImagesThisTurn);
      }
      setPendingInlineTokens(baseInlineTokens);
      const memoryMaterials:ReferencedMaterialPayload[]=
        overrideQuestion === undefined
          ? attachedMemories
              .filter((m): m is MemoryRecallItem & {kind:'report'|'knowledge'} => m.kind==='report' || m.kind==='knowledge')
              .map(m=>({source_type:m.kind,id:m.id,title:m.title,...(m.version?{version:m.version}:{})}))
          : [];
      const mergedReferencedMaterials=[
        ...serialized.referencedMaterials,
        ...memoryMaterials.filter(mm=>!serialized.referencedMaterials.some(ex=>ex.source_type===mm.source_type && ex.id===mm.id)),
      ];
      try {
        if(m2Enabled){
          await t.send(question,{
            deepResearch,
            ...(effectivePlanFirst?{planFirst:true}:{}),
            ...(sendSkillIds.length?{selectedSkills:sendSkillIds}:{}),
            ...(pinnedSkillIds.length?{pinnedSkills:pinnedSkillIds}:{}),
            ...(serialized.referencedTickers.length?{referencedTickers:serialized.referencedTickers}:{}),
            ...(mergedReferencedMaterials.length?{referencedMaterials:mergedReferencedMaterials}:{}),
            ...(hasRichTokens?{inlineTokens:effectiveInlineTokens}:{}),
            ...(effectiveAsOf?{asOf:effectiveAsOf}:{}),
            ...(currentFocus?{focusSelection:currentFocus}:{}),
            ...(currentFocusList.length?{focusSelections:currentFocusList}:{}),
            ...(activeCollab?{collaboration:activeCollab}:{}),
          });
        }else{
          await t.send(question);
        }
        setComposerSegments([]);
        syncDraftToHost('');
        setPlanMode(false);
        setCompareMode(false);
        setAttachedMemories([]);
        setMemoryRecall(null);
        setMemoryRecallExpanded(false);
      } catch(err) {
        if(sentImagePathsThisTurn.length){
          const rollback=new Set(sentImagePathsThisTurn);
          setPendingSentImagePaths(prev=>prev.filter(path=>!rollback.has(path)));
        }
        throw err;
      }
      finally{
        setPending('');
        setPendingTurnImages([]);
        setPendingInlineTokens([]);
      }
    });
  }
  function chooseTool(id:string,kind:string){
    void run(()=>t.choose(kind,id));
  }
  function menu(kind='tool'){
    setEditing(undefined);setView(kind);setSearch('');openPanel('tools');
    if(!domains.length) void run(async()=>setDomains(await t.directory()));
  }
  function editSkill(skill:DeskSkill){
    setEditing(skill);setProblem('');
    const values=Object.fromEntries(Object.entries(skill.inputSchema.properties||{}).map(([id,f])=>{
      const initial=recipe?.id===skill.id?recipe.arguments[id]:f.default;
      if(Array.isArray(initial))return [id,initial.map(x=>f.unit==='percent'?Number(x)*100:x).join(', ')];
      return [id,id==='query'&&draft?draft:String(initial??'')];
    }));
    setFields(values);
  }
  function useSkill(){
    if(!editing)return;
    const args:Record<string,unknown>={};
    for(const [id,field] of Object.entries(editing.inputSchema.properties||{})){
      const text=fields[id]?.trim()||'';
      if(!text && editing.inputSchema.required?.includes(id)){setProblem('请填写'+(field.description||id));return;}
      if(field.type==='array'){
        const rows=text.split(/[,，\s]+/).filter(Boolean);
        if(field.items?.type==='number'){
          const values=rows.map(x=>Number(x)/(field.unit==='percent'?100:1));
          if(values.some(v=>!Number.isFinite(v))){setProblem('请输入数值序列');return;}
          args[id]=values;
        }else args[id]=rows;
      }else args[id]=field.type==='integer'?Number(text):text;
    }
    try{t.options('external_harness',{id:editing.id,arguments:args});}
    catch(error){failed(error);return;}
    setLocal(false);p.onResearchDepthChange?.(editing.mode);
    if(!draft.trim())fill(editing.name+' · '+(fields.query || fields.codes || fields.code || fields.focus || '依据当前可用数据研究'));
    dismiss();
  }
  const background=t.history.some(item=>item.running && item.id!==p.sessionId);
  useEffect(()=>{
    if(!background)return;
    let stopped=false;
    let timer:number;
    async function refresh(){
      try{if(!document.hidden)await t.refreshHistory();}
      catch{t.log('history_refresh_failed');}
      finally{if(!stopped)timer=window.setTimeout(refresh,5000);}
    }
    timer=window.setTimeout(refresh,3000);
    return ()=>{stopped=true;window.clearTimeout(timer);};
  },[background,p.sessionId]);
  const historyTerm=historyQuery.trim().toLowerCase();
  const visibleStudies=t.history.filter(x=>
    (historyFilter==='all' || x.running===(historyFilter==='active')) &&
    (x.title || '未命名研究').toLowerCase().includes(historyTerm));
  const history=m2Enabled ? (
    <FinGPTHistorySidebar
      history={t.history}
      loading={Boolean(t.historyLoading)}
      currentSessionId={p.sessionId}
      m2={t.m2}
      onStartNew={startNew}
      onSelectStudy={()=>{setRecord(undefined);setSide(false);}}
      onRename={(id,nextTitle)=>t.rename(id,nextTitle)}
      onTrash={(id)=>t.trash(id)}
      onRefreshHistory={t.refreshHistory}
    />
  ) : <div className="fg-tasks">
    <div className="fg-create">
      <label className="fg-search">
        <ShellIcon name="search"/>
        <input type="search" aria-label="搜索研究标题" placeholder="搜索" value={historyQuery}
          onChange={e=>setHistoryQuery(e.target.value)} onKeyDown={e=>{if(e.key==='Escape' && historyQuery){e.stopPropagation();setHistoryQuery('');}}}/>
      </label>
      <div className="fg-history-filter" data-active={historyFilter!=='all'}
        data-tooltip={historyFilter==='all'?'筛选研究':historyFilter==='active'?'正在研究':'历史研究'}>
        <ShellIcon name="listFilter"/>
        <Select aria-label="筛选研究" value={historyFilter} onChange={e=>setHistoryFilter(e.target.value)}>
          <option value="all">全部研究</option>
          <option value="active">正在研究</option>
          <option value="past">历史研究</option>
        </Select>
      </div>
      <Button variant="ghost" aria-label="新建研究" data-tooltip="新建研究" onClick={startNew}><ShellIcon name="edit"/></Button>
    </div>
    <div className="fg-history-list">
    {!visibleStudies.length && (
      t.historyLoading
        ? <p role="status">正在加载…</p>
        : <p>{historyTerm || historyFilter!=='all'?'无匹配记录':'暂无研究记录'}</p>
    )}
    {[true,false].map(running=>{
      const group=running?'active':'past';
      const items=visibleStudies.filter(x=>x.running===running);
      if(!items.length)return null;
      const expanded=!running || !!historyTerm || !activeCollapsed;
      return <section key={group}>
        {running && <header><button type="button" aria-expanded={expanded} disabled={!!historyTerm}
          onClick={()=>setActiveCollapsed(prev=>!prev)}>
          正在研究<span className="is-num">{items.length}</span>
        </button></header>}
        {expanded && items.map(item=><div className="fg-study" key={item.id} data-selected={item.id===p.sessionId}>
          <a href={item.href} aria-current={item.id===p.sessionId?'page':undefined} data-tooltip={item.title} onClick={()=>{setRecord(undefined);setSide(false);}}>
            <span className="fg-history-title">
              <strong>{item.title || '未命名研究'}</strong>
              {item.running ? <small>{item.progress!==undefined?item.progress+'%':studyStatus(item.status) || '运行中'}</small> : <time>{timeOf(item.time)}</time>}
            </span>
            <small className="fg-history-meta">
              <span>{researchModes.find(x=>x.value===item.mode)?.label}</span>
              {item.model && <span className="fg-history-model" data-tooltip={item.model}>{item.model}</span>}
              {item.running ? <time>{timeOf(item.time)}</time> : <span>{studyStatus(item.status)}</span>}
            </small>
          </a>
          <Button size="sm" variant="ghost" aria-label="管理研究" data-tooltip="管理研究"
            onClick={()=>{setSelected(item);setTitle(item.title);setSide(false);openPanel('manage');}}><ShellIcon name="more"/></Button>
        </div>)}
      </section>;
    })}
    </div>
  </div>;
  const message=<div role="alert" className="fg-error">{problem}</div>;
  const readyCollabProviders=(p.harnessPickerData?.providers || []).filter(prov=>prov.available && !prov.disabled);
  const isCollabAvailable=Boolean(m2Enabled && !local);
  const activeCollabWorkers=isCollabAvailable && collabEnabled ? collabWorkers : [];
  const toggleCollabWorker=(prov:{id:string;name:string;defaultModel?:string;models?:Array<{id:string}>})=>{
    const cleanName=cleanHarnessDisplayName(prov.name) || prov.id;
    const defaultModel=prov.defaultModel || prov.models?.[0]?.id || undefined;
    setCollabWorkers(prev=>{
      const exists=prev.some(w=>w.harnessId===prov.id);
      if(exists){
        const next=prev.filter(w=>w.harnessId!==prov.id);
        if(!next.length)setCollabEnabled(false);
        return next;
      }
      if(prev.length>=2){
        notifyToast('最多选择 2 个协作者底座');
        return prev;
      }
      setCollabEnabled(true);
      return [...prev,{harnessId:prov.id,harnessName:cleanName,...(defaultModel?{model:defaultModel}:{})}];
    });
  };
  const updateCollabWorkerModel=(harnessId:string, modelId:string)=>{
    setCollabWorkers(prev=>prev.map(w=>w.harnessId===harnessId ? {...w,model:modelId || undefined} : w));
    setCollabModelMenuId('');
  };
  const clearCollabWorkers=()=>{
    setCollabWorkers([]);
    setCollabEnabled(false);
    setCollabModelMenuId('');
  };
  const add=<>
    <Button variant="ghost" size="sm" className="fg-add" aria-label="添加材料与协同" data-tooltip="添加材料与协同"
      disabled={!enabled} popoverTarget={menuId} aria-controls={menuId} onClick={e=>{
        const box=e.currentTarget.getBoundingClientRect();
        const style=addMenu.current!.style;
        const below=window.innerHeight-box.bottom;
        const above=home ? below<80 && box.top>below : box.top>=80;
        const menuW=Math.min(352, Math.max(180, window.innerWidth * 0.75));
        const clampedLeft=Math.max(8, Math.min(box.left, Math.max(8, window.innerWidth - menuW - 8)));
        style.left=Math.round(clampedLeft)+'px';
        style.top=above?'auto':box.bottom+4+'px';
        style.bottom=above?(window.innerHeight-box.top+4)+'px':'auto';
        style.maxHeight=Math.max(0,(above?box.top:below)-12)+'px';
      }}><ShellIcon name="plus"/></Button>
    <div id={menuId} ref={addMenu} popover="auto" className="fg-add-menu" role="group" aria-label="添加材料与协同">
      <Button variant="ghost" disabled={!enabled || local} data-add-material="true" data-tooltip={local?'本地检索不支持附件':undefined}
        onClick={()=>{
          addMenu.current?.hidePopover();
          if(m2Enabled)setMaterialModalOpen(true);
          else attach.current?.click();
        }}><ShellIcon name="paperclip"/><span>添加材料</span></Button>
      <Button variant="ghost" disabled={!enabled || local} data-add-collab="true"
        onClick={()=>{
          addMenu.current?.hidePopover();
          setAcMode(null);
          setAsOfPickerOpen(false);
          setCollabPickerOpen(true);
        }}>
        <ShellIcon name="network"/>
        <span>多底座协同</span>
        <span className="fg-add-menu-state" data-active={collabEnabled && collabWorkers.length>0 ? 'true' : undefined}>
          {collabEnabled && collabWorkers.length>0 ? `${collabWorkers.length} 协作者` : '关'}
        </span>
      </Button>
    </div>
  </>;
  const handleComposerDrop=(event:React.DragEvent<HTMLDivElement>)=>{
    event.preventDefault();
    event.stopPropagation();
    setComposerDragging(false);
    if(!enabled || local)return;
    const files=Array.from(event.dataTransfer?.files || []);
    if(files.length){
      registerLocalImagePreviews(files);
      void run(async()=>{
        await t.upload(files);
        notifyToast(`已添加 ${files.length} 份材料`);
      });
    }
  };
  const handlePasteFiles=(pastedFiles:File[])=>{
    if(!enabled || local || !pastedFiles.length)return;
    registerLocalImagePreviews(pastedFiles);
    void run(async()=>{
      await t.upload(pastedFiles);
      notifyToast(`已粘贴上传 ${pastedFiles.length} 份文件`);
    });
  };
  const handlePickMention=(item:MentionRowItem)=>{
    if(item.rowKind==='ticker' && item.token.symbol){
      setRecentMentionTickers(
        saveRecentMentionTicker({
          symbol: item.token.symbol,
          name: item.title,
          market: item.token.market,
          assetType: item.token.asset_type,
          subtitle: item.subtitle,
        }),
      );
    }
    composerRef.current?.insertToken(item.token,activeTrigger);
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    setMentionCategory('全部');
  };
  const handlePickSkill=(skill:FinGPTSkillItem)=>{
    composerRef.current?.insertToken(
      {kind:'skill',id:skill.id,label:skill.name || skill.id},
      activeTrigger,
    );
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
  };
  const handlePickAsOfPreset=(preset:AsOfPreset)=>{
    composerRef.current?.insertToken(
      {kind:'asof',id:preset.date,date:preset.date,label:preset.label},
      activeTrigger,
    );
    setAsOfError('');
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    handleAsOfPick(preset.date);
  };
  const handleRunSlashCommand=(cmdId:string)=>{
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    if(cmdId==='plan'){
      setComposerSegments(prev=>{
        const next=normalizeSegments(
          prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/(?:^|\s)\/[^\s]*$/,'')}:seg),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next=!planMode;
      if(next && deepResearch)toggleDeepResearch(false);
      setPlanMode(next);
      notifyToast(next ? '已开启「Plan」模式（先确认研究提纲，再单轮执行）' : '已关闭「Plan」模式');
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    if(cmdId==='compare'){
      setComposerSegments(prev=>{
        const next=normalizeSegments(
          prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/(?:^|\s)\/[^\s]*$/,'')}:seg),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next=!compareMode;
      setCompareMode(next);
      notifyToast(next ? '已开启「横向对比」工作流（标准化对比表 + 归一化活图 + 差异结论）' : '已关闭「横向对比」工作流');
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    if(cmdId==='asof'){
      setComposerSegments(prev=>{
        const cleaned=prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/^\s*\/[^\s]*$/,'')}:seg);
        const next=normalizeSegments([...cleaned,{kind:'text',text:'/asof '}]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      setAsOfPickerOpen(false);
      setAcMode('asof');
      setAcQuery('');
      setAcIndex(0);
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    if(cmdId==='deep'){
      setComposerSegments(prev=>{
        const next=normalizeSegments(
          prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/(?:^|\s)\/[^\s]*$/,'')}:seg),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next=!deepResearch;
      toggleDeepResearch(next);
      notifyToast(next ? '已开启「深度研究」（首轮先确认研究提纲，再分章并行深研）' : '已关闭「深度研究」，恢复常规对话');
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    setComposerSegments([]);
    syncDraftToHost('');
    if(cmdId==='collab'){
      setCollabPickerOpen(true);
      return;
    }
    if(cmdId==='model'){
      const trigger=composerAnchorRef.current?.querySelector<HTMLButtonElement>('.fg-picker-trigger');
      if(trigger)trigger.click();
      else composerAnchorRef.current?.querySelector<HTMLSelectElement>('.fg-model')?.focus();
      return;
    }
    if(cmdId==='attach'){
      if(m2Enabled)setMaterialModalOpen(true);
      else attach.current?.click();
      return;
    }
    if(cmdId==='export'){
      const latestAns=record?.answer || currentRound?.answer || t.messages.filter(m=>m.role==='assistant' && m.text).at(-1)?.text || '';
      if(!latestAns){
        notifyToast('当前会话暂无可导出的报告');
        return;
      }
      openExport(
        {markdown:latestAns,question:currentQuestion,sources:resolveAnswerSources(currentRound?.sources),model:record?'本地检索':t.model},
        currentRound?.turnId,
      );
      return;
    }
    if(cmdId==='clear'){
      startNew();
    }
  };
  const handleAsOfPick=(nextDate:string)=>{
    if(nextDate){
      const parsed=parseAsOfDate(nextDate);
      if(!parsed.ok){
        setAsOfError(parsed.error);
        return;
      }
      nextDate=parsed.date;
      setAsOfError('');
    }
    p.onResearchAsOfChange?.(nextDate);
    if(t.m2?.updateContext && p.sessionId){
      void run(async()=>{
        await t.m2!.updateContext!(nextDate?{asOf:nextDate}:{clearAsOf:true});
      });
    }
    if(nextDate)setAsOfPickerOpen(false);
  };
  const normalizedAcQuery=acQuery.trim().toLowerCase();
  const allMentionRows=buildOrderedMentionRows(mentionData,acQuery,recentMentionTickers);
  const mentionCategories=Array.from(new Set(allMentionRows.map(r=>r.groupLabel)));
  const activeMentionCategory=mentionCategory==='全部' || mentionCategories.includes(mentionCategory) ? mentionCategory : '全部';
  const orderedMentionRows=activeMentionCategory==='全部' ? allMentionRows : allMentionRows.filter(r=>r.groupLabel===activeMentionCategory);
  const asOfPresets=getAsOfPresets();
  const filteredSkills=skillCatalog.filter(sk=>
    !normalizedAcQuery ||
    sk.name.toLowerCase().includes(normalizedAcQuery) ||
    sk.id.toLowerCase().includes(normalizedAcQuery) ||
    (sk.description || '').toLowerCase().includes(normalizedAcQuery) ||
    (sk.category || '').toLowerCase().includes(normalizedAcQuery) ||
    (sk.instituteGroupName || '').toLowerCase().includes(normalizedAcQuery),
  );
  const filteredSlashCommands=SLASH_COMMANDS.filter(cmd=>
    !normalizedAcQuery ||
    cmd.id.includes(normalizedAcQuery) ||
    cmd.command.includes(normalizedAcQuery) ||
    cmd.description.toLowerCase().includes(normalizedAcQuery),
  );
  const selectedSkillIdSet=new Set(serializedComposer.selectedSkills);
  const activeAcCount=
    acMode==='mention'?orderedMentionRows.length
      : acMode==='skill'?filteredSkills.length
        : acMode==='asof'?asOfPresets.length
          : acMode==='slash'?filteredSlashCommands.length
            : 0;
  const clampedAcIndex=activeAcCount>0?Math.min(acIndex,activeAcCount-1):0;
  const readyExternalProviders=(p.harnessPickerData?.providers || []).filter(prov=>prov.available && !prov.disabled);
  const noExternalHarnessReady=Boolean(!local && !p.loading && !t.running && p.harnessesAllowed && readyExternalProviders.length===0);
  const hasInlineAsOfToken=composerSegments.some(seg=>seg.kind==='asof');
  const sentImagePathSet=useMemo(()=>{
    const set=new Set<string>(pendingSentImagePaths);
    for(const msg of t.messages){
      if(msg.role!=='user' || !Array.isArray(msg.inlineTokens))continue;
      for(const tok of msg.inlineTokens){
        if(tok.source_type==='image_attachment'){
          const key=(tok.path || tok.id || '').trim();
          if(key)set.add(key);
        }
      }
    }
    return set;
  },[t.messages,pendingSentImagePaths]);
  const imageActiveInputs=activeInputs.filter(f=>isImageAttachment(f.name,f.mimeType));
  const composerImageInputs=imageActiveInputs.filter(f=>!sentImagePathSet.has(f.path));
  const nonImageActiveInputs=activeInputs.filter(f=>!isImageAttachment(f.name,f.mimeType));
  const activeInputNameSet=new Set(activeInputs.map(f=>(f.name || '').trim().toLowerCase()).filter(Boolean));
  const imageAttachments=(p.attachments || []).filter(a=>isImageAttachment(a.name) && !(m2Enabled && activeInputNameSet.has((a.name || '').trim().toLowerCase())));
  const nonImageAttachments=(p.attachments || []).filter(a=>!isImageAttachment(a.name) && !(m2Enabled && activeInputNameSet.has((a.name || '').trim().toLowerCase())));
  const syncedAttachmentKeysRef=useRef<Set<string>>(new Set());
  const nonImageAttachmentSig=[
    ...nonImageActiveInputs.map(f=>`input:${f.path}:${f.title || f.name}`),
    ...nonImageAttachments.map(a=>`att:${a.id}:${a.name}`),
  ].join('|');
  useEffect(()=>{
    syncedAttachmentKeysRef.current=new Set();
  },[p.sessionId]);
  useEffect(()=>{
    const desired=new Map<string, InlineTokenPayload>();
    for(const f of nonImageActiveInputs){
      const key=`input:${f.path}`;
      desired.set(key,{
        kind:'file',
        id:f.path,
        path:f.path,
        label:f.title || f.name,
        source_type:'attachment',
      });
    }
    for(const a of nonImageAttachments){
      const key=`att:${a.id}`;
      desired.set(key,{
        kind:'file',
        id:a.id,
        path:a.id,
        label:a.name,
        source_type:'attachment',
      });
    }
    setComposerSegments(prev=>{
      const existingIds=new Set(
        prev
          .filter(s=>s.kind==='file' && s.source_type==='attachment')
          .map(s=>s.path || s.id || ''),
      );
      const desiredIds=new Set(Array.from(desired.values(),tok=>tok.path || tok.id || ''));
      let changed=false;
      const filtered=prev.filter(s=>{
        if(s.kind==='file' && s.source_type==='attachment'){
          const id=s.path || s.id || '';
          if(!desiredIds.has(id)){
            changed=true;
            return false;
          }
        }
        return true;
      });
      const toAppend:ComposerSegment[]=[];
      for(const [key,tok] of desired.entries()){
        const id=tok.path || tok.id || '';
        if(!existingIds.has(id) && !syncedAttachmentKeysRef.current.has(key)){
          toAppend.push(tok,{kind:'text',text:' '});
          syncedAttachmentKeysRef.current.add(key);
          changed=true;
        }
      }
      for(const oldKey of Array.from(syncedAttachmentKeysRef.current)){
        if(!desired.has(oldKey))syncedAttachmentKeysRef.current.delete(oldKey);
      }
      if(!changed)return prev;
      const merged=normalizeSegments([...filtered,...toAppend]);
      if(merged.length>0 && merged[0].kind==='text' && !(merged[0].text||'').trim()){
        merged.shift();
      }
      return merged;
    });
  },[nonImageAttachmentSig]);
  const hasUploadedImages=composerImageInputs.length>0 || imageAttachments.length>0;
  const hasSendableInput=Boolean((serializedComposer.hasContent || hasUploadedImages || (compareMode && serializedComposer.referencedTickers.length >= 2)) && !asOfError);
  const canResumeInterrupted=Boolean(
    !running
    && !t.canStop
    && !local
    && t.sessionFamily==='external_harness'
    && p.sessionId
    && (t.status==='cancelled' || t.status==='failed' || Boolean(t.runError)),
  );
  const resolveTurnModelLabel=(meta?:TurnMeta)=>{
    if(!meta?.harnessId)return '';
    const providers=p.harnessPickerData?.providers || [];
    const prov=providers.find(provItem=>provItem.id===meta.harnessId);
    const modelLabel=prov?.models?.find(mItem=>mItem.id===meta.model)?.label;
    return modelLabel || meta.model || cleanHarnessDisplayName(meta.harnessName || meta.harnessId);
  };
  const handoffBetweenMetas=(prevMeta?:TurnMeta, nextMeta?:TurnMeta)=>{
    if(!prevMeta?.harnessId || !nextMeta?.harnessId)return null;
    const harnessChanged=nextMeta.harnessId!==prevMeta.harnessId;
    const modelChanged=Boolean(nextMeta.model && prevMeta.model && nextMeta.model!==prevMeta.model);
    if(!harnessChanged && !modelChanged)return null;
    return {
      fromHarnessId:prevMeta.harnessId,
      fromLabel:resolveTurnModelLabel(prevMeta),
      toHarnessId:nextMeta.harnessId,
      toLabel:resolveTurnModelLabel(nextMeta),
    };
  };
  const pendingHandoff=(()=>{
    if(running || local || t.sessionFamily!=='external_harness' || !p.sessionId)return null;
    const active=p.harnessPickerData?.active;
    if(!active?.harnessId)return null;
    const priorTurns=Array.isArray(t.turns)?t.turns:[];
    let lastMeta:TurnMeta | undefined;
    for(let i=priorTurns.length-1;i>=0;i-=1){
      const tm=priorTurns[i]?.turnMeta;
      if(tm?.harnessId && (tm.status==='completed' || tm.status==='cancelled')){
        lastMeta=tm;
        break;
      }
    }
    if(!lastMeta){
      for(let i=priorTurns.length-1;i>=0;i-=1){
        if(priorTurns[i]?.turnMeta?.harnessId){
          lastMeta=priorTurns[i].turnMeta;
          break;
        }
      }
    }
    if(!lastMeta?.harnessId)return null;
    const harnessChanged=active.harnessId!==lastMeta.harnessId;
    const modelChanged=Boolean(active.modelId && lastMeta.model && active.modelId!==lastMeta.model);
    if(!harnessChanged && !modelChanged)return null;
    const fromLabel=resolveTurnModelLabel(lastMeta);
    const toLabel=active.modelLabel || active.modelId || cleanHarnessDisplayName(active.harnessName || active.harnessId);
    return {
      fromHarnessId:lastMeta.harnessId,
      fromLabel,
      toHarnessId:active.harnessId,
      toLabel,
    };
  })();
  const attachMemoryItems=(items:MemoryRecallItem[])=>{
    if(!items.length)return;
    const existingKeys=new Set(attachedMemories.map(x=>x.key));
    const added=items.filter(x=>!existingKeys.has(x.key));
    if(added.length){
      setAttachedMemories(prev=>{
        const seen=new Set(prev.map(x=>x.key));
        const fresh=added.filter(x=>!seen.has(x.key));
        return fresh.length ? [...prev,...fresh] : prev;
      });
      setComposerSegments(prev=>{
        const existingMemIds=new Set(
          prev
            .filter(s=>s.source_type==='memory')
            .map(s=>s.id || ''),
        );
        const tokensToAdd:ComposerSegment[]=[];
        for(const mem of added){
          if(existingMemIds.has(mem.id))continue;
          tokensToAdd.push(
            {
              kind:mem.kind==='report'?'report':mem.kind==='knowledge'?'knowledge':'file',
              id:mem.id,
              label:`历史记忆 · ${mem.title}`,
              source_type:'memory',
              ...(mem.version?{version:mem.version}:{}),
            },
            {kind:'text',text:' '},
          );
        }
        return tokensToAdd.length ? normalizeSegments([...prev,...tokensToAdd]) : prev;
      });
    }
    setMemoryRecall(prev=>{
      if(!prev)return null;
      const addedKeys=new Set(items.map(x=>x.key));
      const remaining=prev.items.filter(x=>!addedKeys.has(x.key));
      return remaining.length ? {...prev,items:remaining} : null;
    });
    setMemoryRecallExpanded(false);
    notifyToast(`已挂载 ${items.length} 篇历史研究为本轮参考上下文`);
  };
  const composerPlaceholder=canSteer
    ? '运行中，可输入补充要求随时纠偏…'
    : local
      ? '输入资产名称、股票代码，或试试「什么是 ETF？」'
      : '想问什么都可以。@ 标的或文件，$ 使用技能，/ 输入命令';
  const composer=<div ref={composerAnchorRef} className="fg-compose" data-dragging={composerDragging}
    onDragOver={e=>{if(!enabled || local)return;e.preventDefault();if(!composerDragging)setComposerDragging(true);}}
    onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node | null))setComposerDragging(false);}}
    onDrop={handleComposerDrop}>
    {noExternalHarnessReady && (
      <div className="fg-no-harness-guide" role="status" data-fingpt-no-harness="true">
        <span className="fg-no-harness-copy">
          <ShellIcon name="info"/>
          <span><strong>尚未就绪外部 Agent</strong> · FinGPT 由本机外部 Agent 驱动，请先完成检测或登录。</span>
        </span>
        <a className="fg-no-harness-link" href="#/settings/agents">
          前往设置外部 Agent
          <ShellIcon name="arrowRight"/>
        </a>
      </div>
    )}
    {composerDragging && <div className="fg-drop-overlay" aria-live="polite"><ShellIcon name="upload"/><span>松开即可上传到当前研究</span></div>}
    {m2Enabled && !local && memoryRecall && memoryRecall.items.length > 0 && (
      <div
        className={`fg-memory-recall ${memoryRecallExpanded ? 'is-expanded' : ''}`.trim()}
        role="region"
        aria-label="历史研究记忆唤醒"
        data-memory-recall-bar="true"
      >
        <div className="fg-memory-recall-row">
          <button
            type="button"
            className="fg-memory-recall-summary"
            data-memory-recall-toggle="true"
            aria-expanded={memoryRecallExpanded}
            onClick={() => setMemoryRecallExpanded((v) => !v)}
          >
            <span className="fg-memory-recall-lead-icon" aria-hidden="true">
              <ShellIcon name="history" />
            </span>
            <span className="fg-memory-recall-copy">
              <span>发现</span>
              <strong className="is-num">{memoryRecall.items.length}</strong>
              <span>篇关于</span>
              <span className="fg-memory-recall-target">{memoryRecall.label}</span>
              <span>的历史研究</span>
            </span>
            <ShellIcon name={memoryRecallExpanded ? 'chevronUp' : 'chevronDown'} />
          </button>
          <div className="fg-memory-recall-actions">
            <button
              type="button"
              className="fg-memory-recall-btn"
              data-memory-recall-attach="true"
              onClick={() => attachMemoryItems(memoryRecall.items)}
            >
              一键挂载
            </button>
            <button
              type="button"
              className="fg-memory-recall-dismiss"
              data-memory-recall-dismiss="true"
              aria-label="忽略此历史研究提示"
              onClick={() => {
                setDismissedRecallSymbols((prev) => ({ ...prev, [memoryRecall.symbol]: true }));
                setMemoryRecall(null);
                setMemoryRecallExpanded(false);
              }}
            >
              <ShellIcon name="close" />
            </button>
          </div>
        </div>
        {memoryRecallExpanded && (
          <ul className="fg-memory-recall-list" data-memory-recall-list="true">
            {memoryRecall.items.map((item) => {
              const kindIcon = item.kind === 'session' ? 'chat' : item.kind === 'report' ? 'document' : 'book';
              const kindText = item.kind === 'session' ? '历史会话' : item.kind === 'report' ? '内部研报' : '知识库';
              return (
                <li key={item.key} className="fg-memory-recall-item">
                  <span className={`fg-memory-recall-item-icon is-${item.kind}`} aria-hidden="true">
                    <ShellIcon name={kindIcon} />
                  </span>
                  <div className="fg-memory-recall-item-body">
                    <span className="fg-memory-recall-title" title={item.title}>{item.title}</span>
                    <small className="fg-memory-recall-meta">
                      {[kindText, item.subtitle].filter(Boolean).join(' · ')}
                    </small>
                  </div>
                  <button
                    type="button"
                    className="fg-memory-recall-pick"
                    data-memory-recall-pick={item.id}
                    onClick={() => attachMemoryItems([item])}
                  >
                    + 挂载
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    )}
    {m2Enabled && acMode && (
      <FinGPTAutocompleteList
        mode={acMode}
        loading={acMode==='mention'?mentionLoading:skillCatalogLoading}
        query={acQuery}
        mentions={orderedMentionRows}
        mentionCategories={mentionCategories}
        mentionCategory={activeMentionCategory}
        onSelectMentionCategory={cat=>{setMentionCategory(cat);setAcIndex(0);}}
        skills={filteredSkills}
        commands={filteredSlashCommands}
        asOfPresets={asOfPresets}
        selectedSkillIds={selectedSkillIdSet}
        activeIndex={clampedAcIndex}
        onHoverIndex={setAcIndex}
        onPickMention={handlePickMention}
        onPickSkill={handlePickSkill}
        onPickAsOfPreset={handlePickAsOfPreset}
        onRunCommand={handleRunSlashCommand}
      />
    )}
    {m2Enabled && asOfPickerOpen && (
      <div className="fg-asof-popover" role="dialog" aria-label="设定研究时点" data-asof-popover="true">
        <div className="fg-asof-popover-row">
          <ShellIcon name="calendar"/>
          <span>研究截止时点 (as_of)</span>
          <input
            type="date"
            className="rwb-input fg-asof-input"
            aria-label="研究时点日期"
            value={p.researchAsOf}
            onChange={e=>handleAsOfPick(e.target.value)}
          />
          {p.researchAsOf && (
            <Button size="sm" variant="ghost" onClick={()=>handleAsOfPick('')}>清除</Button>
          )}
          <Button size="sm" variant="ghost" aria-label="关闭时点选择" onClick={()=>setAsOfPickerOpen(false)}>
            <ShellIcon name="close"/>
          </Button>
        </div>
      </div>
    )}
    {isCollabAvailable && collabPickerOpen && (
      <div className="fg-collab-popover" role="dialog" aria-label="多底座协同配置" data-collab-popover="true">
        <div className="fg-collab-popover-head">
          <div className="fg-collab-popover-title">
            <ShellIcon name="network"/>
            <strong>多底座协同</strong>
            <span className={`fg-collab-popover-count is-num${activeCollabWorkers.length > 0 ? ' is-active' : ''}`}>
              {activeCollabWorkers.length}/2
            </span>
          </div>
          <div className="fg-collab-popover-controls">
            {activeCollabWorkers.length > 0 && (
              <button
                type="button"
                className="fg-collab-clear-link"
                onClick={clearCollabWorkers}
              >
                清空
              </button>
            )}
            <button
              type="button"
              className="fg-collab-close-btn"
              aria-label="关闭多底座协同设置"
              onClick={()=>{setCollabPickerOpen(false);setCollabModelMenuId('');}}
            >
              <ShellIcon name="close"/>
            </button>
          </div>
        </div>
        {p.harnessPickerData?.active?.harnessId && (
          <div className="fg-collab-lead-bar" data-collab-lead-bar="true">
            <span className="fg-collab-lead-label">主底座</span>
            <span className="fg-collab-lead-info">
              <ProviderIcon id={p.harnessPickerData.active.harnessId} size={13} className="ui-icon fg-collab-lead-icon"/>
              <span className="fg-collab-lead-model">
                {p.harnessPickerData.active.modelLabel || p.harnessPickerData.active.modelId || cleanHarnessDisplayName(p.harnessPickerData.active.harnessName || p.harnessPickerData.active.harnessId)}
              </span>
            </span>
            <span className="fg-collab-lead-role">拆解与汇总</span>
          </div>
        )}
        {readyCollabProviders.length===0 ? (
          t.historyLoading ? (
            <p className="fg-collab-popover-empty">正在读取可用底座…</p>
          ) : (
            <p className="fg-collab-popover-empty">暂无已就绪的外部 Agent，请前往 <a href="#/settings/agents">外部 Agent 设置</a> 配置。</p>
          )
        ) : (
          <div className="fg-collab-worker-list" role="group" aria-label="选择协作者底座">
            {readyCollabProviders.map((prov)=>{
              const selectedWorker=collabWorkers.find(w=>w.harnessId===prov.id);
              const checked=Boolean(collabEnabled && selectedWorker);
              const atLimit=!checked && activeCollabWorkers.length>=2;
              const cleanName=cleanHarnessDisplayName(prov.name) || prov.id;
              const isLead=p.harnessPickerData?.active?.harnessId===prov.id;
              const provModels=Array.isArray(prov.models) ? prov.models : [];
              const activeModelId=selectedWorker?.model || prov.defaultModel || provModels[0]?.id || '';
              const activeModelLabel=provModels.find(m=>m.id===activeModelId)?.label || activeModelId || '默认模型';
              const modelMenuOpen=checked && provModels.length > 1 && collabModelMenuId===prov.id;
              return (
                <div
                  key={prov.id}
                  className={`fg-collab-worker-group${checked ? ' is-active' : ''}${atLimit ? ' is-dimmed' : ''}`}
                >
                  <div className="fg-collab-worker-item">
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={checked}
                      className={`fg-collab-worker-row${checked ? ' is-active' : ''}`}
                      data-collab-worker-option={prov.id}
                      data-selected={checked ? 'true' : undefined}
                      onClick={()=>{
                        if(checked && collabModelMenuId===prov.id)setCollabModelMenuId('');
                        toggleCollabWorker(prov);
                      }}
                    >
                      <ProviderIcon id={prov.id} size={16} className="fg-collab-worker-icon"/>
                      <span className="fg-collab-worker-name-line">
                        <span className="fg-collab-worker-name">{cleanName}</span>
                        {isLead && <span className="fg-collab-lead-tag">主底座</span>}
                      </span>
                    </button>
                    {checked && provModels.length > 1 ? (
                      <button
                        type="button"
                        className={`fg-collab-model-trigger${modelMenuOpen ? ' is-open' : ''}`}
                        data-collab-worker-model={prov.id}
                        aria-expanded={modelMenuOpen}
                        aria-label={`${cleanName} 切换模型`}
                        onClick={(e)=>{
                          e.stopPropagation();
                          setCollabModelMenuId(cur=>cur===prov.id ? '' : prov.id);
                        }}
                      >
                        <span className="fg-collab-model-trigger-label">{activeModelLabel}</span>
                        <ShellIcon name="chevronDown" className="ui-icon fg-collab-model-chevron"/>
                      </button>
                    ) : (
                      <span className="fg-collab-worker-model-hint">{activeModelLabel}</span>
                    )}
                  </div>
                  {modelMenuOpen && (
                    <div className="fg-collab-model-drawer" role="listbox" aria-label={`${cleanName} 模型列表`}>
                      {provModels.map((m)=>{
                        const isCurModel=m.id===activeModelId;
                        return (
                          <button
                            key={m.id}
                            type="button"
                            role="option"
                            aria-selected={isCurModel}
                            className={`fg-collab-model-opt${isCurModel ? ' is-current' : ''}`}
                            onClick={(e)=>{
                              e.stopPropagation();
                              updateCollabWorkerModel(prov.id, m.id);
                            }}
                          >
                            <span>{m.label || m.id}</span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    )}
    <div className="fg-input" data-asof-invalid={asOfError ? 'true' : undefined}>
      {quoteEditor && quoteEditor.mode === 'edit' && (
        <div
          className="fg-quote-popover fg-quote-popover-inline"
          role="dialog"
          aria-label="编辑引用批注"
          data-quote-popover="true"
          style={quoteEditor.anchorLeft !== undefined ? { left: `${quoteEditor.anchorLeft}px` } : undefined}
        >
          <textarea
            ref={quoteInputRef}
            className="fg-quote-popover-input"
            data-quote-note-input="true"
            rows={2}
            placeholder="添加批注（可选）..."
            value={quoteEditor.note}
            onChange={(e) => setQuoteEditor((prev) => (prev ? { ...prev, note: e.target.value } : null))}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault();
                setQuoteEditor(null);
              } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                saveQuoteEditor(true);
              } else if (e.key === 'Enter' && !e.shiftKey && !(e.nativeEvent as KeyboardEvent).isComposing) {
                e.preventDefault();
                saveQuoteEditor(false);
              }
            }}
          />
          <div className="fg-quote-popover-foot">
            <button
              type="button"
              className="fg-quote-cancel-btn"
              data-quote-cancel="true"
              onClick={() => setQuoteEditor(null)}
            >
              取消
            </button>
            <button
              type="button"
              className="fg-quote-save-btn"
              data-quote-save="true"
              onClick={() => saveQuoteEditor(false)}
            >
              <span>保存</span>
              <kbd>↵</kbd>
            </button>
            <button
              type="button"
              className="fg-quote-send-btn"
              data-quote-send="true"
              disabled={!enabled || local}
              onClick={() => saveQuoteEditor(true)}
            >
              <span>发送</span>
              <kbd>⌘↵</kbd>
            </button>
          </div>
        </div>
      )}
      {(activeCollabWorkers.length>0 || imageAttachments.length>0 || composerImageInputs.length>0 || (p.researchAsOf && !hasInlineAsOfToken)) ?
        <div className="fg-row fg-chips">
          {activeCollabWorkers.length>0 && (
            <span className="fg-collab-chip" data-collab-chip="true">
              <button
                type="button"
                className="fg-collab-chip-trigger"
                data-collab-chip-edit="true"
                aria-label="编辑多底座协同配置"
                onClick={()=>setCollabPickerOpen(v=>!v)}
              >
                <ShellIcon name="network" className="ui-icon fg-collab-chip-net"/>
                <span className="fg-collab-chip-label">协同</span>
                <span className="fg-collab-chip-sep" aria-hidden="true">·</span>
                <span className="fg-collab-chip-workers">
                  {activeCollabWorkers.map((w, idx)=>(
                    <React.Fragment key={w.harnessId}>
                      {idx > 0 && <span className="fg-collab-chip-sep" aria-hidden="true">·</span>}
                      <span className="fg-collab-chip-worker">
                        <ProviderIcon id={w.harnessId} size={13} className="ui-icon fg-collab-chip-picon"/>
                        <span>{cleanHarnessDisplayName(w.harnessName || w.harnessId)}</span>
                      </span>
                    </React.Fragment>
                  ))}
                </span>
              </button>
              <button
                type="button"
                className="fg-collab-chip-clear"
                data-collab-clear="true"
                aria-label="关闭多底座协同"
                onClick={()=>{setCollabEnabled(false);setCollabWorkers([]);setCollabPickerOpen(false);}}
              >
                <ShellIcon name="close"/>
              </button>
            </span>
          )}
          {composerImageInputs.map(f=>{
            const displayName=f.title || f.name;
            const imageSrc=safeImagePreviewSrc(
              localImagePreviews[f.name] ||
              f.previewUrl ||
              (p.sessionId ? resolveFinGPTWorkspaceHref(f.path,p.sessionId) : '') ||
              '',
            );
            return (
              <span
                key={f.path}
                className="fg-composer-thumb"
                data-input-chip={f.path}
                data-composer-image-thumb={f.path}
              >
                <button
                  type="button"
                  className="fg-composer-thumb-trigger"
                  aria-label={`查看大图 ${displayName}`}
                  data-tooltip={`${displayName} · 点击查看大图`}
                  onClick={()=>{
                    if(imageSrc)setLightboxImage({src:imageSrc,name:displayName});
                    else showSidebar('files');
                  }}
                >
                  {imageSrc ? (
                    <img src={imageSrc} alt={displayName} className="fg-composer-thumb-img"/>
                  ) : (
                    <FileTypeIcon name={f.name} mimeType={f.mimeType} sourceType={f.sourceType} size={20}/>
                  )}
                </button>
                <button
                  type="button"
                  className="fg-composer-thumb-remove"
                  data-composer-image-remove={f.path}
                  aria-label={`移除 ${displayName}`}
                  onClick={(ev)=>{
                    ev.stopPropagation();
                    setLocalImagePreviews(prev=>{
                      if(!(f.name in prev))return prev;
                      const next={...prev};
                      delete next[f.name];
                      return next;
                    });
                    if(t.m2)void run(async()=>{await t.m2!.deleteInputFile(f.path);});
                    else showSidebar('files');
                  }}
                >
                  <ShellIcon name="close"/>
                </button>
              </span>
            );
          })}
          {imageAttachments.map(a=>{
            const imageSrc=localImagePreviews[a.name] || '';
            return (
              <span
                key={a.id}
                className="fg-composer-thumb"
                data-composer-image-thumb={a.id}
              >
                <button
                  type="button"
                  className="fg-composer-thumb-trigger"
                  aria-label={`查看大图 ${a.name}`}
                  data-tooltip={`${a.name} · 点击查看大图`}
                  onClick={()=>{
                    if(imageSrc)setLightboxImage({src:imageSrc,name:a.name});
                  }}
                >
                  {imageSrc ? (
                    <img src={imageSrc} alt={a.name} className="fg-composer-thumb-img"/>
                  ) : (
                    <FileTypeIcon name={a.name} size={20}/>
                  )}
                </button>
                <button
                  type="button"
                  className="fg-composer-thumb-remove"
                  data-composer-image-remove={a.id}
                  aria-label={`移除 ${a.name}`}
                  onClick={(ev)=>{ev.stopPropagation();t.remove(a.id);}}
                >
                  <ShellIcon name="close"/>
                </button>
              </span>
            );
          })}
          {p.researchAsOf && !hasInlineAsOfToken && (
            <Button size="sm" className="fg-asof-chip" data-asof-chip="true" onClick={()=>handleAsOfPick('')}>
              <InlineTokenGlyph token={{kind:'asof',date:p.researchAsOf}} size={13}/>
              <span>截至 {p.researchAsOf}</span>
              <ShellIcon name="close"/>
            </Button>
          )}
        </div>:null}
      <FinGPTRichComposer
        ref={composerRef}
        segments={composerSegments}
        placeholder={composerPlaceholder}
        disabled={Boolean(t.errorReading)}
        onLiveTriggerChange={liveTrigger=>{
          if(!m2Enabled || local || !liveTrigger)return;
          setAsOfPickerOpen(false);
          setActiveTrigger(liveTrigger);
          setAcMode(liveTrigger.kind);
          setAcQuery(liveTrigger.query);
          setAcIndex(0);
          if(liveTrigger.kind==='skill')ensureSkillCatalogLoaded();
          else if(liveTrigger.kind==='mention')fetchMentionsDebounced(liveTrigger.query);
        }}
        onSegmentsChange={(nextSegs, meta)=>{
          const prevAttachmentIds=new Set(
            composerSegments
              .filter(s=>s.kind==='file' && s.source_type==='attachment')
              .map(s=>s.path || s.id || ''),
          );
          const nextAttachmentIds=new Set(
            nextSegs
              .filter(s=>s.kind==='file' && s.source_type==='attachment')
              .map(s=>s.path || s.id || ''),
          );
          for(const removedId of prevAttachmentIds){
            if(!removedId || nextAttachmentIds.has(removedId))continue;
            const matchedInput=nonImageActiveInputs.find(f=>f.path===removedId);
            if(matchedInput){
              if(t.m2)void run(async()=>{await t.m2!.deleteInputFile(matchedInput.path);});
            }else{
              const matchedAtt=nonImageAttachments.find(a=>a.id===removedId);
              if(matchedAtt)t.remove(matchedAtt.id);
            }
          }
          const prevMemIds=new Set(
            composerSegments
              .filter(s=>s.source_type==='memory')
              .map(s=>s.id || ''),
          );
          const nextMemIds=new Set(
            nextSegs
              .filter(s=>s.source_type==='memory')
              .map(s=>s.id || ''),
          );
          if(prevMemIds.size>nextMemIds.size){
            setAttachedMemories(prev=>prev.filter(m=>nextMemIds.has(m.id)));
          }
          setComposerSegments(nextSegs);
          syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
          if(meta.convertedAsOfDate){
            setAsOfError('');
            setAcMode(null);
            setActiveTrigger(null);
            handleAsOfPick(meta.convertedAsOfDate);
            return;
          }
          if(meta.liveAsOfError){
            setAsOfError(meta.liveAsOfError);
          }else if(asOfError && !findInvalidAsOfError(nextSegs)){
            setAsOfError('');
          }
          if(!m2Enabled || local){
            if(acMode){setAcMode(null);setActiveTrigger(null);setAcQuery('');}
            return;
          }
          if(meta.trigger){
            setAsOfPickerOpen(false);
            setActiveTrigger(meta.trigger);
            setAcMode(meta.trigger.kind);
            setAcQuery(meta.trigger.query);
            setAcIndex(0);
            if(meta.trigger.kind==='skill')ensureSkillCatalogLoaded();
            else if(meta.trigger.kind==='mention')fetchMentionsDebounced(meta.trigger.query);
          }else if(acMode){
            setAcMode(null);
            setActiveTrigger(null);
            setAcQuery('');
          }
        }}
        onAsOfTokenRemoved={()=>{
          setAsOfError('');
          handleAsOfPick('');
        }}
        onPasteFiles={handlePasteFiles}
        onKeyDown={event=>{
          if(acMode && activeAcCount>0){
            if(event.key==='ArrowDown'){
              event.preventDefault();event.stopPropagation();
              setAcIndex(prev=>(prev+1)%activeAcCount);
              return;
            }
            if(event.key==='ArrowUp'){
              event.preventDefault();event.stopPropagation();
              setAcIndex(prev=>(prev-1+activeAcCount)%activeAcCount);
              return;
            }
            if((event.key==='Enter' || event.key==='Tab') && !event.shiftKey){
              event.preventDefault();event.stopPropagation();
              if(acMode==='mention' && orderedMentionRows[clampedAcIndex]){
                handlePickMention(orderedMentionRows[clampedAcIndex]);
              }else if(acMode==='skill' && filteredSkills[clampedAcIndex]){
                handlePickSkill(filteredSkills[clampedAcIndex]);
              }else if(acMode==='asof' && asOfPresets[clampedAcIndex]){
                handlePickAsOfPreset(asOfPresets[clampedAcIndex]);
              }else if(acMode==='slash' && filteredSlashCommands[clampedAcIndex]){
                handleRunSlashCommand(filteredSlashCommands[clampedAcIndex].id);
              }
              return;
            }
          }
          if(event.key==='Escape' && (acMode || asOfPickerOpen || collabPickerOpen)){
            event.preventDefault();event.stopPropagation();
            setAcMode(null);setActiveTrigger(null);setAsOfPickerOpen(false);setCollabPickerOpen(false);
          }
        }}
        onSubmit={()=>{
          if(canSteer && hasSendableInput)void submitSteer();
          else submit();
        }}
        editingQuoteId={quoteEditor && quoteEditor.mode==='edit' ? quoteEditor.quoteId : null}
        onClickQuoteToken={(tok, tokenEl)=>{
          const inputBox=tokenEl.closest?.('.fg-input');
          let anchorLeft=0;
          if(inputBox){
            const boxR=inputBox.getBoundingClientRect();
            const tokR=tokenEl.getBoundingClientRect();
            anchorLeft=Math.max(0, Math.min(Math.round(tokR.left - boxR.left), Math.max(0, Math.round(boxR.width - 360))));
          }
          setSelectionBar(null);
          setQuoteEditor({
            mode:'edit',
            quoteId:tok.id || '',
            text:tok.text || tok.label || '',
            heading:tok.heading || undefined,
            turnId:tok.turn_id || undefined,
            note:tok.note || '',
            anchorLeft,
          });
        }}
      />
      {asOfError && (
        <div className="fg-asof-inline-error" role="alert" data-asof-error="true">
          <ShellIcon name="warning"/>
          <span>{asOfError}</span>
        </div>
      )}
      <div className="fg-row fg-bar">
        {add}
        {deepResearch && (
          <button
            type="button"
            className="fg-bar-mode-chip fg-bar-mode-chip--deep"
            data-deep-research-chip="true"
            aria-label="关闭深度研究"
            data-tooltip="深度研究已开启（首轮先确认提纲，再分章并行深研），点击关闭"
            onClick={()=>toggleDeepResearch(false)}
          >
            <span>深度研究</span>
            <ShellIcon name="close"/>
          </button>
        )}
        {planMode && (
          <button
            type="button"
            className="fg-bar-mode-chip fg-bar-mode-chip--plan"
            data-plan-mode-chip="true"
            aria-label="关闭 Plan 模式"
            data-tooltip="Plan 模式已开启（先确认研究提纲，再单轮执行），点击关闭"
            onClick={()=>setPlanMode(false)}
          >
            <span>Plan</span>
            <ShellIcon name="close"/>
          </button>
        )}
        {compareMode && (
          <button
            type="button"
            className="fg-bar-mode-chip fg-bar-mode-chip--compare"
            data-compare-mode-chip="true"
            aria-label="关闭横向对比工作流"
            data-tooltip="横向对比工作流已开启（标准化对比表 + 归一化活图 + 差异结论），点击关闭"
            onClick={()=>setCompareMode(false)}
          >
            <span>横向对比</span>
            <ShellIcon name="close"/>
          </button>
        )}
        {!compareMode && m2Enabled && !local && serializedComposer.referencedTickers.length >= 2 && (
          <button
            type="button"
            className="fg-compare-suggest-chip"
            data-compare-suggest-chip="true"
            aria-label={`一键横向对比 ${serializedComposer.referencedTickers.length} 只标的`}
            data-tooltip="开启 /compare 标准化多标的横向对比工作流"
            onClick={()=>{
              setCompareMode(true);
              notifyToast('已开启「横向对比」工作流（标准化对比表 + 归一化活图 + 差异结论）');
            }}
          >
            <span>横向对比 {serializedComposer.referencedTickers.length} 只标的</span>
          </button>
        )}
        {p.harnessesAllowed && p.harnessPickerData ? (
          <FinGPTModelPicker
            data={p.harnessPickerData}
            local={local}
            currentValue={modelValue}
            disabled={t.running || p.loading || Boolean(pending)}
            home={home}
            boundaryHint={t.boundaryHint}
            onSelect={(value) => {
              setLocal(value === 'local');
              if (value !== 'local' && value !== p.model) p.onModelChange?.(value);
            }}
          />
        ) : p.harnessesLoading && !local ? (
          <button
            type="button"
            className="fg-model fg-picker-trigger"
            aria-label="选择模型"
            data-harnesses-loading="true"
            disabled
          >
            <ShellIcon name="loaderDashed" className="ui-icon fg-picker-trigger-icon" />
            <span className="fg-picker-trigger-label">
              {p.sessionId && t.model ? cleanHarnessDisplayName(t.model) : '加载模型…'}
            </span>
          </button>
        ) : (
          <Select className="fg-model" aria-label="选择模型" value={modelValue}
            data-session-family={t.sessionFamily || p.sessionFamily || 'new'}
            data-tooltip={t.boundaryHint || undefined}
            disabled={t.running || p.loading || Boolean(pending)} onChange={e=>{
            const value=e.target.value;
            setLocal(value==='local');
            if(value!=='local' && value!==p.model)p.onModelChange?.(value);
          }}>
            {Array.from(modelGroups,([group,items])=>{
              const choices=items.map(m=><option key={m.value} value={m.value} disabled={m.disabled} title={m.disabledReason || undefined}>{m.label}</option>);
              return group?<optgroup key={group} label={group}>{choices}</optgroup>:choices;
            })}
            <option value="local">本地检索</option>
          </Select>
        )}
        <input hidden type="file" ref={attach} multiple onChange={e=>{
          const files=Array.from(e.target.files||[]);e.target.value='';
          if(files.length){
            registerLocalImagePreviews(files);
            void run(()=>t.upload(files));
          }
        }}/>
        {canSteer && hasSendableInput ? (
          <Button
            variant="primary"
            className="fg-send-btn fg-steer-btn"
            data-steer-turn="true"
            data-send-state="queue"
            aria-label="引导"
            data-tooltip="发送引导指令，中断并按新要求衔接"
            disabled={steering}
            pending={steering}
            onClick={() => void submitSteer()}
          >
            <ShellIcon name="forward"/>
          </Button>
        ) : t.canStop ? (
          <Button
            variant="primary"
            className="fg-send-btn"
            data-send-state="stop"
            aria-label="停止"
            data-tooltip="停止"
            disabled={p.busy}
            onClick={()=>void run(t.cancel)}
          >
            <ShellIcon name="stop"/>
          </Button>
        ) : !hasSendableInput && canResumeInterrupted ? (
          <Button
            variant="primary"
            className="fg-send-btn"
            data-send-state="resume"
            data-resume-checkpoint="true"
            aria-label="继续运行"
            data-tooltip={pendingHandoff ? `交接上下文至 ${pendingHandoff.toLabel} 并继续` : '继续运行'}
            disabled={resuming || !enabled || t.errorReading}
            pending={resuming}
            onClick={() => void submitResume(
              p.harnessPickerData?.active
                ? {
                    harnessId: p.harnessPickerData.active.harnessId,
                    model: p.harnessPickerData.active.modelId || undefined,
                    reasoningEffort: p.harnessPickerData.active.reasoningEffort || undefined,
                  }
                : undefined,
            )}
          >
            <ShellIcon name="playSolid"/>
          </Button>
        ) : (
          <Button
            variant="primary"
            className="fg-send-btn"
            data-send-state={hasSendableInput && enabled && !t.errorReading ? 'ready' : 'empty'}
            aria-label={local?'检索':'发送'}
            data-tooltip={asOfError || (local?'检索':'发送')}
            disabled={!hasSendableInput || !enabled || t.errorReading}
            onClick={()=>submit()}
          >
            <ShellIcon name="arrowUp"/>
          </Button>
        )}
      </div>
    </div>
    {!panel && problem && message}
    {p.error && <div className="fg-error">{p.error}</div>}
    {!t.ready && problem && <a href="#/settings/agents">打开外部 Agent 设置</a>}
  </div>;
  const hasWorkspaceFiles=Boolean(allAuditFiles.length || fileItems.length);
  const sourceDetails=splitSources(record?.answer || currentRound?.answer || '',refs,hasWorkspaceFiles).details;
  const referenceGroups=groupedSources(refs,deskSteps,agent,currentQuestion);
  const hasWorkNotes=visibleNotes>0;
  const desk=m2Enabled ? (
    <FinGPTResearchPanel
      sessionId={p.sessionId}
      sessionKey={[p.sessionId,record?.sessionId,record?.question,currentRound?.id].join(':')}
      sharedDesk={sharedDesk}
      activeTab={m2Tab}
      onTabChange={(nextTab)=>{setM2Tab(nextTab);setFocus(0);}}
      onClose={()=>{setHideDesk(true);dismiss();}}
      running={running}
      sources={refs}
      sourceDetails={sourceDetails}
      focusedSource={focus}
      historyId={record?.sessionId}
      queryRows={t.queryRows}
      plan={tasks}
      steps={deskSteps}
      turns={activityTurns}
      turnMeta={currentRound?.turnMeta}
      inputFiles={inputFiles}
      artifactFiles={artifactFiles}
      workspaceFiles={workspaceFiles}
      legacyFiles={fileItems}
      userNotes={t.userNotes || {content:'',injectToContext:true,updatedAt:0}}
      aiNotes={t.aiNotes || []}
      todoProgress={t.todoProgress}
      todoTree={t.todoTree}
      aiNoteGroups={t.aiNoteGroups}
      legacyNotes={notes}
      qualitySummary={t.qualitySummary}
      legacyQuality={!record ? t.quality : undefined}
      legacyIssues={!record ? t.issues : undefined}
      m2={t.m2}
      m3={t.m3}
      requestedFile={requestedPanelFile}
      requestedActivity={requestedActivity}
      onOpenMaterialModal={()=>setMaterialModalOpen(true)}
      onExcerptToNotes={t.m2 && p.sessionId ? handleExcerptToNotes : undefined}
      onRerunBranch={t.sessionFamily==='external_harness' && p.sessionId ? submitRerunBranch : undefined}
      rerunningBranchId={rerunningBranchId}
      onQuoteFromFile={m2Enabled ? handleQuoteFromFile : undefined}
      canQuoteSend={Boolean(enabled && !local)}
      onOpenSource={(n)=>source(n,pinned)}
      onLog={t.log}
    />
  ) : <div className="fg-desk-content" key={[p.sessionId,record?.sessionId,record?.question,currentRound?.id].join(':')}>
    {!sharedDesk && <div className="fg-row fg-desk-title">
      <strong>{agent?'Agent 工作空间':'参考文件'}</strong>
      <Button size="sm" variant="ghost" aria-label="关闭工作台" data-tooltip="关闭工作台" onClick={()=>{setHideDesk(true);dismiss();}}><ShellIcon name="close"/></Button>
    </div>}
    {(hasWorkNotes || sharedDesk) && <div className="fg-row fg-ref-tools">
      <span>{workspace==='refs'?'引用来源':'工作笔记'} <span className="count">{workspace==='refs'?refs.length:visibleNotes}</span></span>
      {!sharedDesk && hasWorkNotes && <Button size="sm" variant="ghost" onClick={()=>{setFocus(0);setWorkspace(workspace==='refs'?'notes':'refs');notesScroll.current=false;}}>
        {workspace==='refs'?'工作笔记':'返回来源'}
      </Button>}
    </div>}
    <div
      className="fg-desk-scroll"
      key={workspace}
      ref={deskScroll}
      onWheel={e=>{if(e.deltaY<0)releaseDeskAutoFollow();}}
      onTouchStart={e=>{deskTouchStartY.current=e.touches?.[0]?.clientY??0;}}
      onTouchMove={e=>{const curY=e.touches?.[0]?.clientY;if(curY===undefined||curY>deskTouchStartY.current)releaseDeskAutoFollow();}}
      onScroll={e=>handleDeskScroll(e.currentTarget)}
    >
      {workspace==='refs' || (!sharedDesk && !hasWorkNotes)?<>
        {refs.length===0 && !fileItems.length && !workspaceFiles.length && <p className="fg-empty">{running?'正在收集资料…':'本轮暂无参考文件'}</p>}
        {referenceGroups.filter(group=>group.items.length).map((group,i)=><div key={i} className="fg-group">
          <div className="fg-query"><ShellIcon name="search"/><span>{group.name}</span>{group.kind && <b>{group.kind}</b>}</div>
          <ol className="fg-sources">{group.items.map(item=>{
            const n=sourceNumber(item,refs.indexOf(item));
            return <SourceCard key={[record?.sessionId||p.sessionId,record?.question,currentRound?.id,item.datasetId,item.id].join('/')} detail={sourceDetails.get(n)} historyId={record?.sessionId} item={item} n={n} focused={focus===n} t={t}/>;
          })}</ol>
        </div>)}
        {!!workspaceFiles.length && <section className="fg-workspace-files" aria-label="会话工作区文件">
          <div className="fg-query"><ShellIcon name="folder"/><span>工作区文件</span><span className="count">{workspaceFiles.length}</span></div>
          <ul>{workspaceFiles.map(f=><WorkspaceFileRow key={f.path} file={f}/>)}</ul>
        </section>}
        {!!fileItems.length && <details className="fg-source-detail"><summary>会话文件 {fileItems.length}</summary>{fileItems.map(f=><a className="fg-row fg-file" key={f.url} href={sanitizeHref(f.url)} download>{f.name}</a>)}</details>}
      </>:<>
        {!hasWorkNotes && <p className="fg-empty">本轮暂无工作笔记</p>}
        {tasks.map((item,i)=>{
          const id=item.subId || String(i+1);
          const files=deskSteps.filter(s=>s.kind==='file' && s.subId===id && /^新建 /.test(s.title));
          const fileNames=files.map(file=>file.title.slice(3));
          const taskNotes=notes.filter(n=>n.subId===id);
          const noteTitle=fileNames.find(name=>name!=='最终报告.md' && name!=='todo.md' && name.endsWith('.md'));
          return <div key={id} className="fg-group">
            <div className="fg-query" data-tooltip={item.title}>{i+1}. {item.title.slice(0,40)}</div>
            {agent && item.status!=='pending' && deskSteps.some(s=>s.kind==='file' && s.title.endsWith('todo.md')) &&
              <NoteFile name="todo.md" body={taskText} refs={refs} open={n=>source(n,pinned)}/>}
            {taskNotes.map((n,j)=><NoteFile key={j} name={j===0 && noteTitle?noteTitle:n.title} body={n.body} refs={refs} open={n=>source(n,pinned)}/>)}
            {fileNames.includes('最终报告.md') && noteReport && !showWriting &&
              <NoteFile name="最终报告.md" body={noteReport} refs={refs} open={n=>source(n,pinned)}/>}
          </div>;
        })}
        {notes.filter(n=>!tasks.some((item,i)=>n.subId===(item.subId||String(i+1)))).map((n,i)=>
          <NoteFile key={i} name={n.title} body={n.body} refs={refs} open={n=>source(n,pinned)}/>)}
        {!record && t.quality && <p className="fg-file">{labels[t.quality] || t.quality}</p>}
        {!record && t.issues.map((item,i)=><p key={i}>{item}</p>)}
        {(!record && t.report) && <Markdown text={t.report} sources={refs} open={source}/>}
      </>}
    </div>
    <Button
      size="sm"
      variant="ghost"
      className="fg-bottom"
      data-scroll-bottom-pill="desk"
      data-visible={deskAway ? 'true' : 'false'}
      aria-label="滚动到底部"
      data-tooltip="滚动到底部"
      aria-hidden={!deskAway}
      tabIndex={deskAway ? 0 : -1}
      onClick={handleDeskScrollToBottom}
    >
      <ShellIcon name="chevronDown" />
    </Button>
  </div>;
  const exitLookup=(q='')=>{
    setRecord(undefined);setOutput(undefined);dismiss();setPinned(undefined);
    if(!q)return;
    if(p.sessionId && !draft.trim() && !p.attachments?.length){
      void run(async()=>{await t.reset();fill(q);});
    }else fill(q,true);
  };
  const requestHeader=<header className="fg-row fg-head">
    {record?.local && <small>本地检索 · DataHub 原始快照</small>}
    {!sharedDesk && !deskOpen && refs.length>0 && <Button variant="ghost" onClick={()=>showSidebar('refs')}><ShellIcon name="panel"/>参考文件 · {refs.length}</Button>}
  </header>;
  function resolveAnswerSources(roundSources?:Source[]):Source[]{
    if(refs.length>0 && (m2Enabled || !roundSources?.length))return refs;
    if(!roundSources?.length)return refs;
    if(!refs.length)return roundSources;
    const seen=new Set(roundSources.map(s=>s.id || s.datasetId || ''));
    return [...roundSources,...refs.filter(s=>!seen.has(s.id || s.datasetId || ''))];
  }
  function answerBody(text:string,question:string,round?:ResearchRound,streaming=false){
    if(!text)return null;
    const answerSources = resolveAnswerSources(round?.sources);
    const report:ResearchExport={markdown:text,question,sources:answerSources,
      model:record?'本地检索':t.model};
    const split=!streaming && (!round || round.status==='completed') ? splitSources(text,report.sources,hasWorkspaceFiles) : {text,details:new Map<number,string>()};
    const display=split.text;
    const body=<Markdown text={display} sources={report.sources} sourceDetails={split.details} queryRows={t.queryRows} historyId={record?.sessionId || p.sessionId} sessionId={p.sessionId} workspaceFiles={allAuditFiles} m2={t.m2} onOpenAuditFile={m2Enabled ? (file)=>setAuditPreviewFile(file) : undefined} onOpenWorkspaceFile={m2Enabled ? (file)=>setAuditPreviewFile(file) : undefined} open={n=>source(n,round?.id)}/>;
    const isAgentTurn=round?.mode ? round.mode==='agent' : agent;
    const incomplete=isAgentTurn && !streaming && (round ? !['completed','running'].includes(round.status) :
      !record && ['blocked','cancelled','failed','interrupted','incomplete'].includes(t.status));
    if(incomplete){
      return <>
        <p className="fg-draft-status" role="status">未完成的草稿</p>
        {body}
      </>;
    }
    return body;
  }
  const prevSteps = (seq:number,next:number) => t.steps.filter(x=>x.seq!==undefined && x.seq>seq && x.seq<next);
  const lastAssistantMsg = [...t.messages].reverse().find(msg => msg.role === 'assistant');
  const lastAssistantMeta = lastAssistantMsg?.turnMeta || lastAssistantMsg?.turn?.turnMeta;
  const lastAssistantStatus = lastAssistantMeta?.status || lastAssistantMsg?.turn?.status || '';
  const lastAssistantRenderedInterrupted = Boolean(
    lastAssistantMsg && !lastAssistantMsg.streaming && lastAssistantStatus === 'cancelled',
  );
  const lastAssistantRenderedError = Boolean(
    lastAssistantMsg && !lastAssistantMsg.streaming && lastAssistantStatus === 'failed',
  );
  const findPrevTurnMetaBefore=(idx:number, currentTurnId?:string):TurnMeta | undefined=>{
    for(let j=idx-1;j>=0;j-=1){
      const prevMsg=t.messages[j];
      const pm=prevMsg?.turnMeta || prevMsg?.turn?.turnMeta;
      const pTid=pm?.turnId || prevMsg?.turn?.turnId;
      if(pm?.harnessId && (!currentTurnId || pTid!==currentTurnId))return pm;
    }
    return undefined;
  };
  const renderHandoffRecord=(handoff:{fromHarnessId:string;fromLabel:string;toHarnessId:string;toLabel:string}, key:string)=>(
    <div key={key} className="fg-handoff-record-note" role="status" data-handoff-record="true">
      <ShellIcon name="switchArrows"/>
      <span>上下文交接</span>
      <span className="fg-handoff-endpoint">
        <ProviderIcon id={handoff.fromHarnessId} size={13}/>
        <span>{handoff.fromLabel}</span>
      </span>
      <span className="fg-handoff-arrow" aria-hidden="true">→</span>
      <span className="fg-handoff-endpoint is-next">
        <ProviderIcon id={handoff.toHarnessId} size={13}/>
        <span>{handoff.toLabel}</span>
      </span>
    </div>
  );
  const renderTurnErrorBlock=(rawErr:string, key:string)=>{
    const is403=rawErr.startsWith('模型服务返回 HTTP 403');
    const info=!is403 ? formatCliErrorBanner(rawErr) : null;
    return (
      <div key={key} role="alert" className="fg-error fg-run-error" data-turn-error-record="true" data-cli-error={info?.needsAgentSettings ? 'true' : undefined}>
        {is403 ? <><strong>{t.model || '模型'} 请求被拒绝（HTTP 403）</strong>
          <span>请在<a href="#/settings/model">模型设置</a>中核对服务地址、凭据和模型权限。切换模型后需新建研究。</span></>
          : info ? <>
            <strong>{info.title}</strong>
            <span>{info.detail}</span>
            {info.raw && info.raw !== info.detail && (
              <details className="fg-cli-error-raw">
                <summary>查看原始错误详情</summary>
                <pre>{info.raw}</pre>
              </details>
            )}
          </>
          : rawErr}
        {info?.needsAgentSettings && (
          <div className="fg-row">
            <a className="rwb-button" data-variant="ghost" data-size="sm" href="#/settings/agents" data-cli-error-settings="true">
              <ShellIcon name="settings"/>前往外部 Agent 设置
            </a>
          </div>
        )}
      </div>
    );
  };
  const realFeed=<>
    {sessionLoading && !t.messages.length && !t.errorReading && !t.runError && (
      <div className="fg-session-loading" role="status" data-session-loading="true">
        <ShellIcon name="loaderDashed" />
        <span>正在读取研究会话…</span>
      </div>
    )}
    {t.messages.map((m,i)=>{
      const isCrossReviewRow=(m.turnKind || m.turnMeta?.turnKind || m.turn?.turnMeta?.turnKind)==='cross_review' || Boolean(m.crossReviewMeta || m.turnMeta?.crossReviewMeta);
      const rowMeta=m.turnMeta || m.turn?.turnMeta;
      const rowStatus=rowMeta?.status || m.turn?.status || '';
      const keepEmptyAssistant=m.role==='assistant' && (
        (isCrossReviewRow && m.streaming) ||
        rowStatus==='cancelled' ||
        rowStatus==='failed' ||
        m.streaming ||
        Boolean(rowMeta?.handoffApplied)
      );
      if(m.intermediate || (!m.text && !keepEmptyAssistant))return null;
      if(m.role==='user'){
        const next=t.messages.slice(i+1).find(x=>x.role==='user');
        const thisTurn=latest===m && (!pending || pending===m.text);
        const actionRows=prevSteps(m.seq??-1,next?.seq??Infinity);
        const turnTodoTree=thisTurn ? (t.todoTree && t.todoTree.length ? t.todoTree : t.todoProgress?.tree) : undefined;
        const userTimeLabel=formatUserMessageTime(m.createdAt || m.turn?.turnMeta?.startedAt || m.turn?.turnMeta?.completedAt);
        const isCopied=copiedUserMsgId===m.id;
        const turnImageTokens=Array.isArray(m.inlineTokens)
          ? m.inlineTokens.filter(tok=>tok.source_type==='image_attachment')
          : [];
        const bubbleInlineTokens=Array.isArray(m.inlineTokens)
          ? m.inlineTokens.filter(tok=>tok.source_type!=='image_attachment')
          : undefined;
        const userTurnMeta=m.turn?.turnMeta;
        const userTurnId=userTurnMeta?.turnId || m.turn?.turnId;
        const userHandoff=handoffBetweenMetas(findPrevTurnMetaBefore(i,userTurnId),userTurnMeta);
        return <React.Fragment key={m.id}>
          {userHandoff && renderHandoffRecord(userHandoff,`handoff-${m.id}`)}
          <div className="fg-user-turn" data-user-turn="true">
            {m.isSteer && (
              <div className="fg-user-steer-tag" data-steer-badge="read">
                <ShellIcon name="forward"/>
                <span>引导</span>
              </div>
            )}
            {turnImageTokens.length > 0 && (
              <div className="fg-user-images" data-user-images="true">
                {turnImageTokens.map((imgTok, imgIdx)=>{
                  const relPath=imgTok.path || imgTok.id || '';
                  const imgName=imgTok.label || relPath.split('/').pop() || 'image.png';
                  const matchedInput=inputFiles.find(f=>f.path===relPath || f.name===imgName);
                  const imgSrc=safeImagePreviewSrc(
                    localImagePreviews[imgName] ||
                    matchedInput?.previewUrl ||
                    (p.sessionId && relPath ? resolveFinGPTWorkspaceHref(relPath,p.sessionId) : '') ||
                    '',
                  );
                  return (
                    <button
                      key={`${relPath || imgName}-${imgIdx}`}
                      type="button"
                      className="fg-user-image-card"
                      data-user-image={relPath || imgName}
                      aria-label={`查看大图 ${imgName}`}
                      onClick={()=>{
                        if(imgSrc)setLightboxImage({src:imgSrc,name:imgName});
                      }}
                    >
                      {imgSrc ? (
                        <img src={imgSrc} alt={imgName} className="fg-user-image-img"/>
                      ) : (
                        <FileTypeIcon name={imgName} size={24}/>
                      )}
                    </button>
                  );
                })}
              </div>
            )}
            <article className="fg-msg fg-user"><InlineTokenFlow tokens={bubbleInlineTokens} fallbackText={m.text} onClickQuoteCard={jumpToQuotedTurn}/></article>
            <div className="fg-user-meta" data-user-meta="true">
              {userTimeLabel && <time className="fg-user-time is-num" data-user-time="true">{userTimeLabel}</time>}
              <button
                type="button"
                className="fg-user-meta-btn"
                data-user-copy="true"
                data-copied={isCopied ? 'true' : undefined}
                aria-label={isCopied ? '已复制提问' : '复制提问'}
                data-tooltip={isCopied ? '已复制' : '复制'}
                onClick={()=>{
                  const copyText=(m.text || '').trim();
                  if(!copyText)return;
                  const mark=()=>{
                    setCopiedUserMsgId(m.id);
                    if(copiedUserTimerRef.current!==null)globalThis.clearTimeout(copiedUserTimerRef.current);
                    copiedUserTimerRef.current=globalThis.setTimeout(()=>{
                      copiedUserTimerRef.current=null;
                      if(typeof window==='undefined')return;
                      setCopiedUserMsgId(prev=>prev===m.id?'':prev);
                    },1600) as unknown as number;
                  };
                  if(typeof navigator!=='undefined' && navigator.clipboard?.writeText){
                    void navigator.clipboard.writeText(copyText).then(mark).catch(mark);
                  }else{
                    mark();
                  }
                }}
              >
                <ShellIcon name={isCopied ? 'check' : 'copy'}/>
              </button>
              <button
                type="button"
                className="fg-user-meta-btn"
                data-user-edit="true"
                aria-label="修改提问"
                data-tooltip="修改"
                disabled={!enabled}
                onClick={()=>{
                  const editableTokens=Array.isArray(m.inlineTokens)
                    ? m.inlineTokens.filter(tok=>tok.source_type!=='image_attachment')
                    : undefined;
                  const restored=inlineTokensToComposerSegments(editableTokens,m.text);
                  setComposerSegments(restored.segments);
                  syncDraftToHost(serializeComposerSegments(restored.segments).plainText);
                  if(restored.hasPlan)setPlanMode(true);
                  if(restored.asOfDate)handleAsOfPick(restored.asOfDate);
                  requestAnimationFrame(()=>composerRef.current?.focus());
                }}
              >
                <ShellIcon name="pencil"/>
              </button>
            </div>
          </div>
          <ResearchTrail
            steps={m.turn?.steps||actionRows}
            plan={m.turn?.plan||(thisTurn?t.plan:[])}
            timeline={m.turn?.timeline}
            todoTree={turnTodoTree}
            collaborationMeta={m.turn?.turnMeta?.collaborationMeta}
            agent={m.turn?m.turn.mode==='agent':agent}
            m2Mode={m2Enabled}
            durationMs={m.turn?.turnMeta?.durationMs ?? m.turn?.duration}
            startedAt={m.turn?.turnMeta?.startedAt}
            completedAt={m.turn?.turnMeta?.completedAt}
            stage={m.turn?.stage}
            running={thisTurn && running}
            turnId={m.turn?.turnId || (m.turn?.id !== undefined ? String(m.turn.id) : undefined)}
            onOpenNotes={()=>showSidebar('notes')}
            onOpenActivity={m2Enabled ? openActivityInPanel : undefined}
          />
        </React.Fragment>;
      }
      const question=t.messages.slice(0,i).reverse().find(x=>x.role==='user')?.text || currentQuestion;
      const turnMeta=m.turnMeta || m.turn?.turnMeta;
      const isCrossReview=(m.turnKind || turnMeta?.turnKind)==='cross_review' || Boolean(m.crossReviewMeta || turnMeta?.crossReviewMeta);
      const crossMeta=m.crossReviewMeta || turnMeta?.crossReviewMeta;
      const showActions=!m.streaming && !running && (m.turn?m.turn.status==='completed':!t.runError && t.status!=='cancelled');
      const explicitCompleted=m.turn?.turnMeta?.completedAt || turnMeta?.completedAt;
      const answerDurationMs=m.turn?.turnMeta?.durationMs ?? turnMeta?.durationMs ?? m.turn?.duration ?? 0;
      const answerTimeLabel=explicitCompleted
        ? formatUserMessageTime(explicitCompleted)
        : formatUserMessageTime(m.createdAt || m.turn?.turnMeta?.startedAt, answerDurationMs);
      if(isCrossReview){
        const reviewerId=crossMeta?.reviewerHarnessId || turnMeta?.harnessId || 'custom';
        const reviewerName=cleanHarnessDisplayName(crossMeta?.reviewerHarnessName || turnMeta?.harnessName || reviewerId) || '独立复核';
        const reviewerModel=crossMeta?.reviewerModel || turnMeta?.model || '';
        const perspective=crossMeta?.perspective || 'comprehensive';
        const perspectiveLabel=crossMeta?.perspectiveLabel || ({data_audit:'数据口径与数字核验',red_team:'反方质疑与逻辑漏洞',comprehensive:'综合独立复核'}[perspective] || '综合独立复核');
        const targetName=cleanHarnessDisplayName(crossMeta?.targetHarnessName || crossMeta?.targetHarnessId || '');
        const durSummary=!m.streaming && typeof turnMeta?.durationMs==='number' && Number.isFinite(turnMeta.durationMs) ? formatMetaDuration(turnMeta.durationMs) : '';
        const tokSummary=!m.streaming ? formatMetaTokensSummary(turnMeta?.tokenUsage) : '';
        const reviewMetrics=[durSummary,tokSummary].filter(Boolean).join(' · ');
        const reviewSources=m.turn?.sources?.length ? m.turn.sources : refs;
        const reviewReport:ResearchExport={
          markdown:m.text,
          question:`独立复核 · ${reviewerName}（${perspectiveLabel}）`,
          sources:reviewSources,
          model:[reviewerName,reviewerModel].filter(Boolean).join(' · '),
        };
        return <React.Fragment key={m.id}>
          {((m.turn?.timeline?.length || m.turn?.steps?.length || m.streaming) ? (
            <ResearchTrail
              steps={m.turn?.steps || []}
              plan={m.turn?.plan || []}
              timeline={m.turn?.timeline}
              agent={false}
              m2Mode={m2Enabled}
              durationMs={turnMeta?.durationMs ?? m.turn?.duration}
              startedAt={turnMeta?.startedAt}
              completedAt={turnMeta?.completedAt}
              stage="正在执行独立交叉复核…"
              running={Boolean(m.streaming)}
              turnId={turnMeta?.turnId || m.turn?.turnId || (m.turn?.id !== undefined ? String(m.turn.id) : undefined)}
              onOpenActivity={m2Enabled ? openActivityInPanel : undefined}
            />
          ) : null)}
          <article
            className="fg-msg fg-assistant fg-cross-review-wrap"
            data-turn-kind="cross_review"
            data-assistant-turn-id={turnMeta?.turnId || m.turn?.turnId || m.id}
            onMouseUp={e=>captureReportSelection(e.target as HTMLElement | null, turnMeta?.turnId || m.turn?.turnId || m.id)}
            onKeyUp={e=>captureReportSelection(e.target as HTMLElement | null, turnMeta?.turnId || m.turn?.turnId || m.id)}
          >
            <section className="fg-cross-review-card" data-cross-review-card="true" data-perspective={perspective}>
              <header className="fg-cross-review-head">
                <div className="fg-cross-review-title-row">
                  <ProviderIcon id={reviewerId} size={16} className="fg-cross-review-icon" />
                  <strong className="fg-cross-review-title">
                    独立复核 · {reviewerName}{reviewerModel ? ` · ${reviewerModel}` : ''}
                  </strong>
                  <Badge size="sm" tone="neutral" className="fg-cross-review-pill" data-cross-review-perspective={perspective}>
                    {perspectiveLabel}
                  </Badge>
                </div>
                <div className="fg-cross-review-meta-row">
                  {targetName && (
                    <span className="fg-cross-review-target">核验对象：{targetName}{crossMeta?.targetModel ? ` (${crossMeta.targetModel})` : ''} · 原稿未修改</span>
                  )}
                  {reviewMetrics && <span className="fg-cross-review-metrics is-num" data-cross-review-metrics="true">{reviewMetrics}</span>}
                </div>
              </header>
              <div className="fg-cross-review-body">
                {m.text ? (
                  <Markdown
                    text={m.text}
                    sources={reviewSources}
                    sessionId={p.sessionId}
                    workspaceFiles={allAuditFiles}
                    m2={t.m2}
                    onOpenAuditFile={m2Enabled ? (file)=>setAuditPreviewFile(file) : undefined}
                    onOpenWorkspaceFile={m2Enabled ? (file)=>setAuditPreviewFile(file) : undefined}
                    open={n=>source(n,m.turn?.id)}
                  />
                ) : (
                  <p className="fg-empty-inline">正在独立重读原报告、来源与工作区产物…</p>
                )}
              </div>
              {showActions && (
                <footer className="fg-cross-review-foot">
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label="复制复核结论"
                    data-tooltip="复制复核结论"
                    onClick={()=>void run(async()=>{await navigator.clipboard.writeText(m.text);notifyToast('已复制复核结论');})}
                  >
                    <ShellIcon name="copy"/>复制
                  </Button>
                  {m2Enabled && t.m2 && p.sessionId && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label="摘录复核结论到笔记"
                      data-tooltip="摘录到笔记"
                      onClick={()=>void run(()=>handleExcerptToNotes({text:m.text,sourceLabel:`独立复核 · ${reviewerName}（${perspectiveLabel}）`,sourceId:m.id}))}
                    >
                      <ShellIcon name="bookmark"/>摘录到笔记
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label="导出复核报告"
                    data-tooltip="导出"
                    onClick={()=>openExport(reviewReport,turnMeta?.turnId || m.turn?.turnId)}
                  >
                    <ShellIcon name="download"/>导出
                  </Button>
                </footer>
              )}
            </section>
          </article>
        </React.Fragment>;
      }
      const canCrossReview=Boolean(
        m2Enabled &&
        t.sessionFamily==='external_harness' &&
        p.sessionId &&
        showActions &&
        !crossReviewing,
      );
      const isLatestCompleted=!m.streaming && !running && i===t.messages.length-1 && m.turn?.status==='completed';
      const prevUserForPlan=isLatestCompleted ? t.messages.slice(0,i).reverse().find(msg=>msg.role==='user') : undefined;
      const wasPlanTurn=Boolean(
        isLatestCompleted && (
          turnMeta?.planFirst
          || m.turn?.turnMeta?.planFirst
          || prevUserForPlan?.inlineTokens?.some(tk=>tk.kind==='plan')
          || /(?:^|\s)\/plan(?:\s|$)/i.test(prevUserForPlan?.text || '')
        ),
      );
      const parsedPlanPreview=wasPlanTurn ? parsePlanOutline(m.text) : null;
      const showPlanBlueprint=Boolean(wasPlanTurn && parsedPlanPreview && parsedPlanPreview.items.length >= 2);
      const collapsedPlanView=showPlanBlueprint ? extractPlanMarkdownLead(m.text) : null;
      const myTurnId=turnMeta?.turnId || m.turn?.turnId;
      const prevMessage=i > 0 ? t.messages[i-1] : undefined;
      const pairedWithPrevUser=Boolean(
        prevMessage?.role==='user' && (
          !myTurnId || !prevMessage.turn?.turnId || prevMessage.turn.turnId===myTurnId
        ),
      );
      const standaloneHandoff=!pairedWithPrevUser
        ? handoffBetweenMetas(findPrevTurnMetaBefore(i,myTurnId),turnMeta)
        : null;
      const turnStatus=turnMeta?.status || m.turn?.status || '';
      const nextMessage=t.messages[i+1];
      const supersededBySteer=Boolean(nextMessage?.role==='user' && nextMessage.isSteer);
      const isTurnCancelled=!m.streaming && turnStatus==='cancelled' && !supersededBySteer;
      const isTurnFailed=!m.streaming && turnStatus==='failed';
      const turnErrorText=isTurnFailed
        ? (turnMeta?.error || m.turn?.steps?.slice().reverse().find(st=>st.status==='failed' && st.detail)?.detail || (m===lastAssistantMsg ? t.runError : '') || '')
        : '';
      const showStandaloneTrail=Boolean(
        !pairedWithPrevUser && (
          m.streaming ||
          (m.turn?.timeline && m.turn.timeline.length > 0) ||
          (m.turn?.steps && m.turn.steps.length > 0) ||
          (turnMeta?.durationMs && turnMeta.durationMs > 0)
        ),
      );
      return <React.Fragment key={m.id}>
        {standaloneHandoff && renderHandoffRecord(standaloneHandoff,`handoff-${m.id}`)}
        {showStandaloneTrail && (
          <ResearchTrail
            steps={m.turn?.steps || []}
            plan={m.turn?.plan || []}
            timeline={m.turn?.timeline}
            collaborationMeta={turnMeta?.collaborationMeta}
            agent={m.turn ? m.turn.mode==='agent' : agent}
            m2Mode={m2Enabled}
            durationMs={turnMeta?.durationMs ?? m.turn?.duration}
            startedAt={turnMeta?.startedAt}
            completedAt={turnMeta?.completedAt}
            stage={m.turn?.stage}
            running={Boolean(m.streaming)}
            turnId={myTurnId || (m.turn?.id !== undefined ? String(m.turn.id) : undefined)}
            onOpenNotes={()=>showSidebar('notes')}
            onOpenActivity={m2Enabled ? openActivityInPanel : undefined}
          />
        )}
        {(Boolean(m.text) || m.streaming || showActions || showPlanBlueprint) && (
          <article
            className="fg-msg fg-assistant"
            data-turn-kind={turnMeta?.turnKind || 'standard'}
            data-assistant-turn-id={myTurnId || m.id}
            onMouseUp={e=>captureReportSelection(e.target as HTMLElement | null, myTurnId || m.id)}
            onKeyUp={e=>captureReportSelection(e.target as HTMLElement | null, myTurnId || m.id)}
          >
            {collapsedPlanView?.hasCollapsedBody ? (
              <div className="fg-plan-lead-wrap">
                {collapsedPlanView.lead && answerBody(collapsedPlanView.lead,question,m.turn,false)}
                <details className="fg-plan-raw-collapse" data-plan-raw-collapse="true">
                  <summary className="fg-plan-raw-summary">
                    <ShellIcon name="chevronDown"/>
                    <span>查看原始提纲全文</span>
                  </summary>
                  <div className="fg-plan-raw-body">
                    {answerBody(m.text,question,m.turn,false)}
                  </div>
                </details>
              </div>
            ) : (
              answerBody(m.text,question,m.turn,m.streaming)
            )}
            {showActions && <div className="fg-answer-footer" data-answer-footer="true">
              <AnswerActions t={t} onExport={(r)=>openExport(r,turnMeta?.turnId || m.turn?.turnId)} onFullscreen={(r)=>setFull({report:r,roundId:m.turn?.id})} onPromoteReport={(r)=>void promoteToReportStudio(r,turnMeta?.turnId || m.turn?.turnId)} promotingReport={promotingReport} text={m.text} question={question} sources={resolveAnswerSources(m.turn?.sources)} sessionId={p.sessionId}
                busy={!enabled} retry={()=>{if(draft.trim() && draft.trim()!==question.trim())setPrefill(question);else fill(question,false);}}
                onExcerpt={m2Enabled && t.m2 && p.sessionId ? ()=>handleExcerptToNotes({text:m.text,sourceLabel:`回答 · ${question.slice(0,28)}`,sourceId:m.id}) : undefined}
                onCrossReview={canCrossReview ? ()=>{
                  setCrossReviewError('');
                  setCrossReviewTarget({
                    turnId:turnMeta?.turnId || m.turn?.turnId,
                    harnessId:turnMeta?.harnessId || p.harnessPickerData?.active?.harnessId,
                    harnessName:turnMeta?.harnessName || p.harnessPickerData?.active?.harnessName,
                    model:turnMeta?.model || p.harnessPickerData?.active?.modelLabel,
                  });
                } : undefined}
                run={run}/>
              {m2Enabled && !m.streaming && answerTimeLabel && (
                <time className="fg-tl-ts is-num" data-answer-time="true">{answerTimeLabel}</time>
              )}
            </div>}
            {!m2Enabled && !m.streaming && !running && !!m.turn?.sources?.length && <Button size="sm" variant="ghost" onClick={()=>{setFocus(0);setPinned(m.turn?.id);showSidebar('refs');if(deskScroll.current)deskScroll.current.scrollTop=0;}}>来源 {m.turn.sources.length}{!sharedDesk && !!m.turn.notes.length && ` · ${m.turn.notes.length} 篇笔记`}</Button>}
            {showPlanBlueprint && (
              <FinGPTPlanOutlineCard
                sourceKey={m.id || String(i)}
                sourceTurnId={m.turn?.turnId || turnMeta?.turnId}
                markdown={m.text}
                defaultDeepResearch={turnMeta?.deepResearch ?? deepResearch}
                busy={!enabled}
                availableSkills={skillCatalog}
                onEnsureSkills={ensureSkillCatalogLoaded}
                onConfirmRun={async (outlinePrompt, opts)=>{
                  if(opts.deepResearch !== deepResearch)toggleDeepResearch(opts.deepResearch);
                  setPlanMode(false);
                  let ok=false;
                  await run(async()=>{
                    await t.send(outlinePrompt,{
                      deepResearch: opts.deepResearch,
                      planFirst: false,
                      confirmedOutline: opts.confirmedOutline,
                      asOf: p.researchAsOf || undefined,
                    });
                    ok=true;
                  });
                  return ok;
                }}
                onReviseOutline={async (revisePrompt, opts)=>{
                  if(opts.deepResearch !== deepResearch)toggleDeepResearch(opts.deepResearch);
                  setPlanMode(false);
                  let ok=false;
                  await run(async()=>{
                    await t.send(revisePrompt,{
                      deepResearch: opts.deepResearch,
                      planFirst: true,
                      asOf: p.researchAsOf || undefined,
                    });
                    ok=true;
                  });
                  return ok;
                }}
              />
            )}
            {!m.streaming && !running && i===t.messages.length-1 && m.turn?.status==='completed' && !!m.turn.suggestions.length &&
              <div className="fg-followups" role="group" aria-label="后续研究问题">
                {m.turn.suggestions.map((q,i)=><Button key={i} variant="ghost" size="sm" onClick={()=>fill(q,true)}><span>{q}</span><ShellIcon name="arrowRight"/></Button>)}
              </div>}
          </article>
        )}
        {isTurnCancelled && (
          <div className="fg-cancel-wrap" role="status" data-interrupted-record="true">
            <div className="fg-cancel-bar fg-interrupted-note">
              <ShellIcon name="stopCircle"/>
              <span>运行已中断</span>
            </div>
          </div>
        )}
        {isTurnFailed && (
          turnErrorText
            ? renderTurnErrorBlock(turnErrorText,`err-${m.id}`)
            : (
              <div className="fg-cancel-wrap" role="status" data-turn-error-record="true">
                <div className="fg-cancel-bar fg-interrupted-note">
                  <ShellIcon name="stopCircle"/>
                  <span>运行失败</span>
                </div>
              </div>
            )
        )}
      </React.Fragment>;
    })}
    {pendingQuestion && <>
      <div className="fg-user-turn" data-user-turn="true">
        {pendingTurnImages.length > 0 && (
          <div className="fg-user-images" data-user-images="true">
            {pendingTurnImages.map((img, idx)=>(
              <button
                key={`${img.path}-${idx}`}
                type="button"
                className="fg-user-image-card"
                data-user-image={img.path}
                aria-label={`查看大图 ${img.name}`}
                onClick={()=>{ if(img.src)setLightboxImage({src:img.src,name:img.name}); }}
              >
                {img.src ? (
                  <img src={img.src} alt={img.name} className="fg-user-image-img"/>
                ) : (
                  <FileTypeIcon name={img.name} size={24}/>
                )}
              </button>
            ))}
          </div>
        )}
        <article className="fg-msg fg-user">
          <InlineTokenFlow
            tokens={pendingInlineTokens.length ? pendingInlineTokens : undefined}
            fallbackText={currentQuestion}
            onClickQuoteCard={jumpToQuotedTurn}
          />
        </article>
      </div>
      <ResearchTrail steps={latest?[]:t.steps} plan={latest?[]:t.plan} agent={agent} m2Mode={m2Enabled} running stage={pending?'正在提交研究':'正在收集资料'}/>
    </>}
    {pendingSteer && !(latest?.role==='user' && latest?.isSteer && latest.text.trim()===pendingSteer.text.trim()) && (
      <div className="fg-user-turn" data-user-turn="true" data-pending-steer="true">
        <div
          className={`fg-user-steer-tag${pendingSteer.status === 'pending' ? ' is-pending' : ''}`}
          data-steer-badge={pendingSteer.status}
        >
          <ShellIcon name="forward"/>
          <span>{pendingSteer.status === 'pending' ? '引导 · 等待读取' : '引导'}</span>
        </div>
        {pendingSteer.images && pendingSteer.images.length > 0 && (
          <div className="fg-user-images" data-user-images="true">
            {pendingSteer.images.map((img, idx)=>(
              <button
                key={`${img.path}-${idx}`}
                type="button"
                className="fg-user-image-card"
                data-user-image={img.path}
                aria-label={`查看大图 ${img.name}`}
                onClick={()=>{ if(img.src)setLightboxImage({src:img.src,name:img.name}); }}
              >
                {img.src ? (
                  <img src={img.src} alt={img.name} className="fg-user-image-img"/>
                ) : (
                  <FileTypeIcon name={img.name} size={24}/>
                )}
              </button>
            ))}
          </div>
        )}
        <article className="fg-msg fg-user">
          <InlineTokenFlow
            tokens={pendingSteer.tokens?.filter(tok=>tok.source_type!=='image_attachment')}
            fallbackText={pendingSteer.text}
            onClickQuoteCard={jumpToQuotedTurn}
          />
        </article>
      </div>
    )}
    {!latest && !running && !!t.steps.length && <Activity steps={t.steps} m2Mode={m2Enabled}/>}
    {t.runError && !lastAssistantRenderedError && renderTurnErrorBlock(t.runError,'session-run-error')}
    {t.errorReading && <div className="fg-row"><Button onClick={()=>void run(t.reopen)}>重新读取</Button><Button onClick={startNew}>新建研究</Button></div>}
    {((t.status==='cancelled' && !lastAssistantRenderedInterrupted) || (t.status==='failed' && !t.runError && !lastAssistantRenderedError)) && (
      <div className="fg-cancel-wrap" role="status">
        <div className="fg-cancel-bar fg-interrupted-note">
          <ShellIcon name="stopCircle"/>
          <span>{t.status==='failed' ? '运行失败' : '运行已中断'}</span>
        </div>
      </div>
    )}
    {pendingHandoff && (
      <div className="fg-handoff-pending-note" role="status" data-handoff-pending="true">
        <ShellIcon name="switchArrows"/>
        <span>上下文交接待处理</span>
        <span className="fg-handoff-endpoint">
          <ProviderIcon id={pendingHandoff.fromHarnessId} size={13}/>
          <span>{pendingHandoff.fromLabel}</span>
        </span>
        <span className="fg-handoff-arrow" aria-hidden="true">→</span>
        <span className="fg-handoff-endpoint is-next">
          <ProviderIcon id={pendingHandoff.toHarnessId} size={13}/>
          <span>{pendingHandoff.toLabel}</span>
        </span>
      </div>
    )}
    {p.children}
  </>;
  const lookupFeed=record && <>
    <article className="fg-msg fg-user">{record.question}</article>
    <article className="fg-recording">
      <ResearchTrail steps={record.steps} plan={[]} agent={false} running={false} stage="检索过程"/>
      {answerBody(record.answer,record.question)}
    </article>
    <AnswerActions t={t} onExport={openExport} question={record.question} origin="本地检索" text={record.answer} sources={record.sources} run={run} busy={!enabled}/>
  </>;
  return <div ref={terminal} className="fg-terminal" data-rwb-react-fingpt-terminal="true" data-layout={docked?'dock':headerMode?'header':layout} data-home={home} data-desk={deskOpen}>
    <aside className="fg-history" aria-label="研究任务">{history}</aside>
    <div ref={mainContainerRef} className="fg-main" data-both-sidebars={Boolean(p.researchSpaceOpen || deskOpen) && !narrow ? 'true' : undefined}>
      {m2Enabled && selectionBar && !quoteEditor && (
        <div
          className="fg-selection-bar"
          role="toolbar"
          aria-label="选中文本操作"
          data-selection-toolbar="true"
          style={{ top: `${selectionBar.top}px`, left: `${selectionBar.left}px` }}
          onMouseDown={(e) => e.preventDefault()}
        >
          <button
            type="button"
            className="fg-selection-btn"
            data-selection-quote="true"
            data-selection-followup="true"
            onClick={() => {
              const containerW = mainContainerRef.current?.getBoundingClientRect?.()?.width || 720;
              const popW = 360;
              const clampedLeft = Math.max(12, Math.min(selectionBar.left, Math.max(12, Math.round(containerW - popW - 12))));
              const clampedTop = Math.max(12, selectionBar.top);
              setQuoteEditor({
                mode: 'new',
                text: selectionBar.text,
                ...(selectionBar.heading ? { heading: selectionBar.heading } : {}),
                ...(selectionBar.turnId ? { turnId: selectionBar.turnId } : {}),
                ...(selectionBar.prefix ? { prefix: selectionBar.prefix } : {}),
                ...(selectionBar.suffix ? { suffix: selectionBar.suffix } : {}),
                top: clampedTop,
                left: clampedLeft,
                note: '',
              });
              setSelectionBar(null);
            }}
          >
            <ShellIcon name="quote" />
            <span>引用</span>
          </button>
          {t.m2 && p.sessionId && (
            <button
              type="button"
              className="fg-selection-btn"
              data-selection-excerpt="true"
              onClick={() => {
                const excerptPayload = {
                  text: selectionBar.text,
                  sourceLabel: selectionBar.heading ? `选区 · ${selectionBar.heading}` : `选区 · ${currentQuestion.slice(0, 24)}`,
                };
                setSelectionBar(null);
                void run(() => handleExcerptToNotes(excerptPayload));
              }}
            >
              <ShellIcon name="bookmark" />
              <span>摘录到笔记</span>
            </button>
          )}
        </div>
      )}
      {m2Enabled && quoteEditor && quoteEditor.mode === 'new' && (
        <div
          className="fg-quote-popover"
          role="dialog"
          aria-label="添加引用批注"
          data-quote-popover="true"
          style={{ top: `${quoteEditor.top}px`, left: `${quoteEditor.left}px` }}
        >
          <textarea
            ref={quoteInputRef}
            className="fg-quote-popover-input"
            data-quote-note-input="true"
            rows={2}
            placeholder="添加批注（可选）..."
            value={quoteEditor.note}
            onChange={(e) => setQuoteEditor((prev) => (prev ? { ...prev, note: e.target.value } : null))}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault();
                setQuoteEditor(null);
              } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                saveQuoteEditor(true);
              } else if (e.key === 'Enter' && !e.shiftKey && !(e.nativeEvent as KeyboardEvent).isComposing) {
                e.preventDefault();
                saveQuoteEditor(false);
              }
            }}
          />
          <div className="fg-quote-popover-foot">
            <button
              type="button"
              className="fg-quote-cancel-btn"
              data-quote-cancel="true"
              onClick={() => setQuoteEditor(null)}
            >
              取消
            </button>
            <button
              type="button"
              className="fg-quote-save-btn"
              data-quote-save="true"
              onClick={() => saveQuoteEditor(false)}
            >
              <span>保存</span>
              <kbd>↵</kbd>
            </button>
            <button
              type="button"
              className="fg-quote-send-btn"
              data-quote-send="true"
              disabled={!enabled || local}
              onClick={() => saveQuoteEditor(true)}
            >
              <span>发送</span>
              <kbd>⌘↵</kbd>
            </button>
          </div>
        </div>
      )}
      {sharedDesk && <SessionHeading title={record?.question || p.sessionTitle || t.messages.find(m=>m.role==='user')?.text || '新研究'}/>}
      <div className="fg-mobile"><Button variant="ghost" onClick={()=>setSide(true)}><ShellIcon name="sidebar"/>研究记录</Button><Button variant="ghost" onClick={startNew}><ShellIcon name="edit"/>新建研究</Button></div>
      {p.notices?.filter((n,i,a)=>a.findIndex(x=>x.text===n.text)===i).map((n,i)=><div className="fg-notice" key={i} role="status">{n.text}</div>)}
      {home?<div className="fg-home">
        <header className="fg-welcome">
          <h1><span className="brand-mark"><img src="/static/assets/brand/brand-mark.png" alt="华安" width={108} height={120}/></span><span>今天想在FinGPT研究什么</span></h1>
        </header>
        {composer}
        {p.sessionId && p.children}
      </div>:<>
        {requestHeader}
        <div className="fg-reader">
        {questions.length>1 && <nav className="fg-turn-rail" aria-label="本次会话提问">
          {questions.map((text,index)=>{
            const label=`第 ${index+1} 轮 · ${text.trim().replace(/\s+/g,' ').slice(0,80)}`;
            return <button type="button" key={index} data-tooltip={label} aria-label={label}
              aria-current={index===activeQuestion?'location':undefined} onClick={()=>jumpQuestion(index)}/>;
          })}
        </nav>}
        <div
          className="fg-feed"
          ref={feed}
          onWheel={e=>{if(e.deltaY<0)releaseFeedAutoFollow();}}
          onTouchStart={e=>{feedTouchStartY.current=e.touches?.[0]?.clientY??0;}}
          onTouchMove={e=>{const curY=e.touches?.[0]?.clientY;if(curY===undefined||curY>feedTouchStartY.current)releaseFeedAutoFollow();}}
          onScroll={e=>handleFeedScroll(e.currentTarget)}
        >
          {record ? lookupFeed:realFeed}
        </div>
        <Button
          className="fg-bottom"
          size="sm"
          variant="ghost"
          data-scroll-bottom-pill="feed"
          data-visible={away ? 'true' : 'false'}
          aria-label="滚动到底部"
          data-tooltip="滚动到底部"
          aria-hidden={!away}
          tabIndex={away ? 0 : -1}
          onClick={handleFeedScrollToBottom}
        >
          <ShellIcon name="chevronDown"/>
        </Button>
        </div>
        {record?.local?<div className="fg-row fg-controls">
          <Button variant="ghost" onClick={()=>openPanel('lookup')}>查看原始数据</Button>
          <Button variant="ghost" onClick={()=>exitLookup()}>返回提问</Button>
          <Button variant="primary" onClick={()=>{setLocal(false);exitLookup();}}>用模型研究</Button>
        </div>:composer}
      </>}
    </div>
    {sharedDesk && p.referenceHost && createPortal(desk,p.referenceHost)}
    {lightboxImage && typeof document!=='undefined' && createPortal(
      <div
        className="fg-image-lightbox"
        role="dialog"
        aria-modal="true"
        aria-label={lightboxImage.name}
        data-image-lightbox="true"
        onClick={(ev)=>{if(ev.target===ev.currentTarget)setLightboxImage(null);}}
      >
        <div className="fg-image-lightbox-bar">
          <span className="fg-image-lightbox-title">{lightboxImage.name}</span>
          <button
            type="button"
            className="fg-image-lightbox-close"
            data-image-lightbox-close="true"
            aria-label="关闭图片预览"
            onClick={()=>setLightboxImage(null)}
          >
            <ShellIcon name="close"/>
          </button>
        </div>
        <div
          className="fg-image-lightbox-stage"
          onClick={(ev)=>{if(ev.target===ev.currentTarget)setLightboxImage(null);}}
        >
          <img src={safeImagePreviewSrc(lightboxImage.src)} alt={lightboxImage.name} className="fg-image-lightbox-img"/>
        </div>
      </div>,
      document.body,
    )}
    {deskOpen && <aside className="fg-desk" aria-label="研究工作台">{desk}</aside>}
    <GlassModal open={!!prefill && !p.sessionId} size="sm" title="替换当前草稿？" onClose={()=>setPrefill('')}>
      <div className="fg-dialog">
        <p>替换将清除原问题和研究配置，解除附件关联。原文件仍会保留，新问题不会自动发送。</p>
        <p>{prefill.slice(0,160)}{prefill.length>160?'…':''}</p>
        <div className="fg-row">
          <Button onClick={()=>setPrefill('')}>保留草稿</Button>
          <Button variant="danger" disabled={!enabled} onClick={()=>applyPrefill(prefill,true)}>替换草稿</Button>
        </div>
      </div>
    </GlassModal>
    <GlassModal
      open={Boolean(full)}
      size="lg"
      className="fg-report-reader"
      title="全屏阅读"
      headerActions={
        full ? (() => {
          const headerSourceCount = resolveAnswerSources(full.report.sources).length;
          return (
            <div className="fg-reader-header-actions">
              <Button
                size="sm"
                variant="ghost"
                className="fg-reader-sources-toggle"
                aria-pressed={readerSourcesOpen}
                data-reader-sources-toggle="true"
                onClick={() => setReaderSourcesOpen((prev) => !prev)}
              >
                <ShellIcon name="book" />
                <span>来源{headerSourceCount > 0 ? ` ${headerSourceCount}` : ''}</span>
              </Button>
              <Button
                size="sm"
                variant="ghost"
                aria-label="复制全文"
                data-tooltip="复制全文"
                onClick={() => {
                  if (typeof navigator === 'undefined' || !navigator.clipboard?.writeText) {
                    notifyToast('当前环境不支持自动复制', { tone: 'error' });
                    return;
                  }
                  void navigator.clipboard
                    .writeText(full.report.markdown)
                    .then(() => notifyToast('已复制回答'))
                    .catch(() => notifyToast('复制失败', { tone: 'error' }));
                }}
              >
                <ShellIcon name="copy" />
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => openExport(full.report)}
              >
                <ShellIcon name="download" />
                <span>导出</span>
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="fg-reader-promote-btn"
                disabled={promotingReport}
                pending={promotingReport}
                data-fingpt-promote-report="true"
                onClick={() => void promoteToReportStudio(full.report, full.roundId != null ? String(full.roundId) : undefined)}
              >
                <ShellIcon name="document" />
                <span>转为报告</span>
              </Button>
            </div>
          );
        })() : undefined
      }
      onClose={closeFullReader}
    >
      {full && (() => {
        const readerSources = resolveAnswerSources(full.report.sources);
        const readerSplit = splitSources(full.report.markdown || '', readerSources, hasWorkspaceFiles);
        const readerMarkdown = readerSplit.text;
        const tocItems: Array<{ level: 2 | 3; text: string }> = [];
        let inFence = false;
        for (const rawLine of readerMarkdown.split('\n')) {
          if (/^\s*```/.test(rawLine)) {
            inFence = !inFence;
            continue;
          }
          if (inFence) continue;
          const m = rawLine.match(/^(#{2,3})\s+(.+?)\s*#*$/);
          if (m) {
            const clean = m[2].replace(/[*_`]/g, '').trim();
            if (clean) tocItems.push({ level: m[1].length as 2 | 3, text: clean });
          }
        }
        const scrollToHeading = (targetIdx: number, targetText: string) => {
          const dialogEl = document.querySelector('dialog.fg-report-reader[open]');
          if (!dialogEl) return;
          const norm = (s: string) => s.replace(/\s+/g, '').trim();
          // Markdown shifts heading levels by +1 (# -> h2, ## -> h3, ### -> h4)
          const h34 = Array.from(dialogEl.querySelectorAll<HTMLElement>('.fg-body h3, .fg-body h4'))
            .filter((node) => !node.closest('.fg-chart-card'));
          const allH = Array.from(dialogEl.querySelectorAll<HTMLElement>('.fg-body h2, .fg-body h3, .fg-body h4'))
            .filter((node) => !node.closest('.fg-chart-card'));
          const wanted = norm(targetText);
          let el: HTMLElement | undefined = h34[targetIdx];
          if (!el || (wanted && !norm(el.textContent || '').includes(wanted))) {
            el = h34.find((node) => norm(node.textContent || '') === wanted)
              || h34.find((node) => wanted && norm(node.textContent || '').startsWith(wanted))
              || allH.find((node) => norm(node.textContent || '') === wanted)
              || allH.find((node) => wanted && norm(node.textContent || '').includes(wanted))
              || h34[targetIdx];
          }
          const tocButtons = dialogEl.querySelectorAll<HTMLButtonElement>('.fg-reader-toc button');
          tocButtons.forEach((btn, i) => {
            if (i === targetIdx) btn.setAttribute('data-active', 'true');
            else btn.removeAttribute('data-active');
          });
          if (!el) return;
          const scrollHost = dialogEl.querySelector<HTMLElement>('.fg-reader-article')
            || dialogEl.querySelector<HTMLElement>('.rwb-dialog-body');
          if (scrollHost && typeof scrollHost.scrollTo === 'function') {
            const hostRect = scrollHost.getBoundingClientRect();
            const elRect = el.getBoundingClientRect();
            const nextTop = scrollHost.scrollTop + (elRect.top - hostRect.top) - 24;
            scrollHost.scrollTo({ top: Math.max(0, nextTop), behavior: 'smooth' });
          } else if (typeof el.scrollIntoView === 'function') {
            el.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
        };
        const hasToc = tocItems.length >= 2;
        const layoutClass = [
          'fg-reader-layout',
          hasToc ? 'has-toc' : '',
          readerSourcesOpen ? 'has-sources' : '',
        ].filter(Boolean).join(' ');
        return (
          <div className={layoutClass}>
            {hasToc && (
              <nav className="fg-reader-toc" aria-label="报告目录">
                <div className="fg-reader-toc-label">目录</div>
                <ol>
                  {tocItems.map((item, idx) => (
                    <li key={`${item.text}-${idx}`} data-level={item.level}>
                      <button type="button" onClick={() => scrollToHeading(idx, item.text)}>
                        {item.text}
                      </button>
                    </li>
                  ))}
                </ol>
              </nav>
            )}
            <div className="fg-reader-article">
              <Markdown
                text={readerMarkdown}
                sources={readerSources}
                sourceDetails={readerSplit.details}
                queryRows={t.queryRows}
                historyId={record?.sessionId || p.sessionId}
                sessionId={p.sessionId}
                workspaceFiles={allAuditFiles}
                m2={t.m2}
                onOpenAuditFile={m2Enabled ? (file) => setAuditPreviewFile(file) : undefined}
                onOpenWorkspaceFile={m2Enabled ? (file) => { closeFullReader(); setAuditPreviewFile(file); } : undefined}
                open={(n) => openReaderSource(n)}
              />
            </div>
            {readerSourcesOpen && (
              <FinGPTReaderSourcesPanel
                sources={readerSources}
                activeIndex={readerActiveSource}
                locateToken={readerLocateToken}
                historyId={record?.sessionId || p.sessionId}
                queryRows={t.queryRows}
                onClose={() => setReaderSourcesOpen(false)}
              />
            )}
          </div>
        );
      })()}
    </GlassModal>
    {m2Enabled && t.m3 && p.sessionId ? (
      <FinGPTExportModal
        open={Boolean(downloadReport)}
        report={downloadReport}
        turnId={downloadTurnId}
        sessionId={p.sessionId}
        isExternalSession={t.sessionFamily==='external_harness'}
        m3={t.m3}
        onClose={()=>{setDownloadReport(undefined);setDownloadTurnId(undefined);}}
        onLog={t.log}
      />
    ) : (
      <GlassModal open={!!downloadReport} size="sm" title="导出报告" onClose={()=>{if(!saving)setDownloadReport(undefined);}}>
        {downloadReport && <div className="fg-dialog fg-export-options">
          <strong>{reportTitle(downloadReport)}</strong>
          {Object.entries({docx:'Word 文档',pdf:'打印 / PDF',png:'长图 PNG',md:'Markdown'}).map(([format,name])=>
            <Button key={format} variant="ghost" disabled={!!saving} pending={saving===format} onClick={()=>void saveReport(format)}>
              <ShellIcon name={saving===format?'spinner':'download'}/>{saving===format?'导出中…':name}
            </Button>)}
          {exportError && <p className="fg-error" role="alert">{exportError}</p>}
        </div>}
      </GlassModal>
    )}
    <FinGPTCrossReviewModal
      open={Boolean(crossReviewTarget)}
      targetTurnId={crossReviewTarget?.turnId}
      targetHarnessId={crossReviewTarget?.harnessId}
      targetHarnessName={crossReviewTarget?.harnessName}
      targetModel={crossReviewTarget?.model}
      providers={p.harnessPickerData?.providers || []}
      busy={crossReviewing}
      error={crossReviewError}
      onClose={()=>{setCrossReviewTarget(null);setCrossReviewError('');}}
      onSubmit={submitCrossReview}
    />
    <FinGPTFilePreviewModal
      file={auditPreviewFile}
      sessionId={p.sessionId}
      m2={t.m2}
      onClose={() => setAuditPreviewFile(null)}
      onOpenInPanel={(target) => {
        setAuditPreviewFile(null);
        openWorkspaceFileInPanel(target);
      }}
    />
    <FinGPTMaterialModal
      open={materialModalOpen}
      onClose={()=>setMaterialModalOpen(false)}
      m2={t.m2}
      onUploadFallback={(files)=>t.upload(files)}
      onMaterialsAdded={()=>{if(m2Enabled && !home)setM2Tab('files');}}
    />
    <GlassModal open={side} title="研究任务" drawer onClose={()=>setSide(false)}>{side && history}</GlassModal>
    <GlassModal open={Boolean(panel)} size="lg" drawer={panel==='detail'} onClose={dismiss}
      title={({manage:'管理研究',trash:'删除研究',tools:'工具与技能',detail:'研究详情',lookup:'DataHub 检索',} as Record<string,string>)[panel] || 'FinGPT'}>
      <div className="fg-dialog">
        {problem && message}
        {loading && <p role="status">正在读取 DataHub…</p>}
        {selected && panel==='manage' && <>
          <input className="rwb-input" aria-label="研究标题" value={title} onChange={e=>setTitle(e.target.value)} maxLength={80}/>
          <div className="fg-row">
            <Button variant="primary" disabled={!title.trim()} onClick={()=>void run(async()=>{await t.rename(selected.id,title.trim());dismiss();})}>重命名</Button>
            <Button disabled={selected.running} variant="danger" onClick={()=>openPanel('trash')}>删除</Button>
          </div>
        </>}
        {selected && panel==='trash' && <>
          <p>将「{selected.title}」移到回收站？</p>
          <div className="fg-row"><Button onClick={dismiss}>取消</Button><Button variant="danger" onClick={()=>void run(async()=>{await t.trash(selected.id);dismiss();})}>删除</Button></div>
        </>}
        {panel==='tools' && <>
          <SegmentedControl label="能力类型" hideLegend value={view} onChange={v=>{setView(v);setSearch('');setDirect('');setEditing(undefined);setProblem('');}}
            options={[{value:'desk',label:'AlphaDesk · '+allSkills.length},{value:'tool',label:'工具 · '+t.tools.length},{value:'skill',label:'技能'},{value:'method',label:'方法'},{value:'apps',label:'工作台'}]}/>
          {view==='desk'?<>
            {editing?<div className="fg-direct">
              <strong>{editing.name}</strong><p>{editing.desc}</p>
              {editing.execution==='method-reference' && <small>从 DataHub 读取方法原文和标的行情，按实际证据核对。不会运行原生策略或交易。</small>}
              {Object.entries(editing.inputSchema.properties||{}).map(([id,f])=><label className="fg-param" key={id}>
                {f.description||({focus:'研究方向',query:'研究问题',periods:'年化期数',country:'国家地区'} as Record<string,string>)[id]||id}
                {f.enum?<Select value={fields[id]||''} onChange={e=>setFields({...fields,[id]:e.target.value})}>{f.enum.filter(v=>!(id==='period' && v==='5y')).map(v=><option key={v} value={v}>{v}</option>)}</Select>:
                <input className="rwb-input" maxLength={f.maxLength} value={fields[id]||''} onChange={e=>setFields({...fields,[id]:e.target.value})}/>}
              </label>)}
              <small>原版步骤 · {editing.steps.map(a=>a.tool).join(' → ')}</small>
              <div className="fg-row"><Button onClick={()=>setEditing(undefined)}>返回</Button><Button variant="primary" onClick={useSkill}>选用</Button></div>
            </div>:<>
              <input className="rwb-input" aria-label="搜索投研技能" type="search" value={search} onChange={e=>setSearch(e.target.value)} placeholder="搜索技能、研究主题或分类"/>
              {!skills.length && <p>原技能目录未连接，请检查 DataHub 中的本机研究库。</p>}
              <div className="fg-row">
                <small>{skills.length} 个固定技能 · {methodStatus==='loading'?'读取策略方法中…':methodStatus==='failed'?'本机策略库未连接':methods.length+' 个策略方法'}</small>
                {methodStatus==='failed' && <Button size="sm" variant="ghost" onClick={()=>setMethodRetry(v=>v+1)}>重试</Button>}
              </div>
              <div className="fg-options">{allSkills.filter(s=>(s.name+s.id+s.category+s.desc).toLowerCase().includes(search.trim().toLowerCase())).map(s=><section key={s.id}>
                <div className="fg-row"><strong>{s.name}</strong><small>{s.category} · {researchModes.find(x=>x.value===s.mode)?.label}</small><Button size="sm" onClick={()=>editSkill(s)}>配置</Button></div>
                <small>{s.desc}{s.execution==='method-reference'?' · 方法参考，使用项目行情核对，不运行外部代码':''}{!s.available?' · 原 iFinD 步骤仅有部分替代':''}</small>
              </section>)}</div>
            </>}
          </>:view==='apps'?<div className="fg-links">{[['资产研究','assets'],['资讯发现','intel/discovery'],['研究框架','frameworks'],['策略','simulation/macro'],['报告','reports'],['能力中心','skills'],['知识库','settings/knowledge']].map(([name,href])=><a key={href} href={'#/'+href}>{name}<ShellIcon name="arrowRight"/></a>)}</div>:<>
            <input className="rwb-input" type="search" placeholder="搜索名称、用途或工具 ID" aria-label="搜索工具与技能" value={search} onChange={e=>setSearch(e.target.value)}/>
            <small>{view==='tool'?'外部 Agent 按需调用，也可以指定最多 3 个优先工具。数据工具可直接检索。':view==='method'?'每次可选择 3 种研究方法。':'选择一项技能接入当前研究。'}</small>
            <div className="fg-options">
              {(view==='tool'?t.tools:t.capabilities.filter(c=>view==='method'?c.kind==='method':c.kind!=='method')).filter(item=>(item.id+item.name+item.description).toLowerCase().includes(search.toLowerCase().trim())).map(item=>{
                const schema=domains.flatMap(d=>d.tools).find(tool=>tool.name===item.id)?.input_schema;
                return <section key={item.id}>
                  <div className="fg-row"><strong>{item.name}</strong><small>{labels[item.availability] || ''}</small>
                    {schema && <Button size="sm" variant="ghost" onClick={()=>{setDirect(direct===item.id?'':item.id);setArgs('{}');}}>直接查</Button>}
                    <Button size="sm" pressed={picked.includes(item.id)} onClick={()=>chooseTool(item.id,item.kind||view)}>{picked.includes(item.id)?'移除':'选用'}</Button>
                  </div>
                  <small>{item.id} · {item.description}</small>
                  {direct===item.id && schema && <div className="fg-direct">
                    <small>参数 {Object.keys(schema.properties).filter(k=>k!=='request_id').join('、')}</small>
                    <textarea aria-label="业务参数 JSON" className="rwb-input" rows={3} value={args} onChange={e=>setArgs(e.target.value)}/>
                    <Button onClick={()=>void run(async()=>{
                      const values=JSON.parse(args);if(!values||Array.isArray(values)||typeof values!=='object')throw new Error('请输入 JSON 对象。');
                      await fetchFor('lookup',async signal=>{const r=await t.query(item.id,values,signal);if(!signal.aborted)setOutput(r);});
                    })}>从 DataHub 获取</Button>
                  </div>}
                </section>;
              })}
            </div>
            <div className="fg-row"><Button variant="primary" onClick={dismiss}>完成</Button><small>已选 {picked.length} 项</small></div>
          </>}
        </>}
        {panel==='detail' && !deskOpen && desk}
        {panel==='lookup' && output && <>
          <strong>{output.tool_name} · {output.provider || output.source}</strong><small>{output.as_of || output.retrieved_at}</small>
          {output.rows.map((r,i)=><pre key={i}>{JSON.stringify(r,null,2)}</pre>)}
          {output.limitations?.map((v,i)=><small key={i}>{v}</small>)}
          {output.export_url && <a href={sanitizeHref(output.export_url)} download>下载 CSV</a>}
        </>}

      </div>
    </GlassModal>
  </div>;
}

function download(blob:Blob,filename:string) {
  const href=URL.createObjectURL(blob);
  const a=document.createElement('a');a.href=href;a.download=filename;a.click();
  window.setTimeout(()=>URL.revokeObjectURL(href),1000);
}

function reportWithSources({question,markdown,sources}:ResearchExport){
  const citations=sources.map((s,i)=>'[S'+sourceNumber(s,i)+'] '+[s.title,s.provider,s.asof,(s as Source).url].filter(Boolean).join(' · '));
  return [question,markdown,...citations].join('\n\n');
}

function AnswerActions({t,question,text,sources,sessionId,retry,onExcerpt,onCrossReview,onPromoteReport,promotingReport,onFullscreen,run,busy,origin,onExport}:{
  onExport:(report:ResearchExport)=>void;
  onFullscreen?:(report:ResearchExport)=>void;
  onPromoteReport?:(report:ResearchExport)=>void;
  promotingReport?:boolean;
  t:TerminalModel;question:string;text:string;sources:Source[];sessionId?:string;origin?:string;
  retry?:()=>void;
  onExcerpt?:()=>Promise<void>;
  onCrossReview?:()=>void;
  run:(f:()=>Promise<void>|void)=>Promise<void>;busy:boolean;
}) {
  const [expanded,setExpanded]=useState(false);
  const toolbar=useRef<HTMLDivElement>(null);
  function collapse(){
    if(!expanded)return;
    const group=toolbar.current;
    const more=group?.querySelector<HTMLButtonElement>('button[aria-expanded]');
    if(more && document.activeElement && group?.contains(document.activeElement) && (more.compareDocumentPosition(document.activeElement) & Node.DOCUMENT_POSITION_FOLLOWING))more.focus();
    setExpanded(false);
  }
  const report={question,markdown:text,sources,model:sessionId?t.model:origin||t.model};
  const hasMoreActions=Boolean(onPromoteReport || onExcerpt || (onCrossReview && !busy));
  const action=(icon:string,name:string,fn:()=>void|Promise<void>)=>
    <Button size="sm" variant="ghost" aria-label={name} data-tooltip={name} onClick={()=>{collapse();void run(fn);}}><ShellIcon name={icon}/></Button>;
  return <div ref={toolbar} className="fg-row fg-actions" onKeyDown={e=>{if(expanded && e.key==='Escape'){e.stopPropagation();collapse();}}}>
    {action('copy','复制回答',async()=>{await navigator.clipboard.writeText(text);notifyToast('已复制回答');})}
    {action('download','导出',()=>onExport(report))}
    {onFullscreen && action('maximize','全屏阅读',()=>onFullscreen(report))}
    {retry && !busy && (
      <Button
        size="sm"
        variant="ghost"
        aria-label="重新回答"
        data-tooltip="填入输入框重新回答"
        onClick={()=>{collapse();void run(retry);}}
      >
        <ShellIcon name="refresh"/>
      </Button>
    )}
    {hasMoreActions && (
      <Button size="sm" variant="ghost" aria-label="更多回答操作" data-tooltip="更多回答操作"
        aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}><ShellIcon name="more"/></Button>
    )}
    {expanded && hasMoreActions && <>
      {onPromoteReport && (
        <Button
          size="sm"
          variant="ghost"
          aria-label="转为报告"
          data-tooltip="一键转为报告草稿并直达报告工作室（保留图表与 Excel 底稿）"
          data-fingpt-promote-report="true"
          disabled={busy || promotingReport}
          pending={promotingReport}
          onClick={()=>{collapse();onPromoteReport(report);}}
        >
          <ShellIcon name="document"/>
        </Button>
      )}
      {onExcerpt && action('bookmark','摘录到笔记',onExcerpt)}
      {onCrossReview && !busy && (
        <Button
          size="sm"
          variant="ghost"
          aria-label="交叉复核"
          data-tooltip="交叉复核：由另一外置底座独立核验本轮结论"
          data-answer-cross-review="true"
          onClick={()=>{collapse();onCrossReview();}}
        >
          <ShellIcon name="shield"/>
        </Button>
      )}
    </>}
  </div>;
}
