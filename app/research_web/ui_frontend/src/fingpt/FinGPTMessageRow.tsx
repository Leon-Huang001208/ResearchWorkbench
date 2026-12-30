import React, { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { Badge, Button, notifyToast } from '../components';
import { FileTypeIcon } from '../FileTypeIcon';
import type { ResearchExport } from '../FinGPTExport';
import { FinGPTPlanOutlineCard, extractPlanMarkdownLead, parsePlanOutline } from '../FinGPTPlanOutlineCard';
import { InlineTokenFlow } from '../FinGPTRichComposer';
import { resolveFinGPTWorkspaceHref } from '../fingpt-ticker-links';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from '../icons';
import type { ConfirmedOutlineInput, FinGPTSkillItem, InlineTokenPayload, MentionTickerItem } from '../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../workspace-types';
import {
  formatCliErrorBanner,
  formatMetaDuration,
  formatMetaTokensSummary,
  formatUserMessageTime,
  safeImagePreviewSrc,
  splitSources,
  stripLegacyCompareBoilerplate,
} from './fingpt-helpers';
import { FinGPTMarkdown } from './FinGPTMarkdown';
import { FinGPTCompareCard } from './FinGPTCompareCard';
import { Activity, ResearchTrail } from './FinGPTResearchTrail';
import type {
  Answer,
  HandoffRecord,
  LightboxImageState,
  PendingSteerState,
  ResearchRound,
  Source,
  Step,
  TerminalModel,
  Turn,
  TurnMeta,
  WorkspaceFile,
} from './fingpt-types';

export const stripLegacyCompareText = stripLegacyCompareBoilerplate;

interface ConfirmedOutlineBubbleData {
  chapterCount: number;
  isDeep: boolean;
  chapters: string[];
  supplementNote: string;
}

function parseConfirmedOutlineUserBubble(m: TerminalModel['messages'][number]): ConfirmedOutlineBubbleData | null {
  const turnMeta = (m.turn?.turnMeta || m.turnMeta) as
    | (TurnMeta & {
        confirmedOutline?: { chapters?: string[]; supplementNote?: string; supplement_note?: string };
        confirmed_outline?: { chapters?: string[]; supplementNote?: string; supplement_note?: string };
      })
    | undefined;
  const structured = turnMeta?.confirmedOutline || turnMeta?.confirmed_outline;
  const rawText = String(m.text || '').trim();

  let chapters: string[] = [];
  let supplementNote = '';
  let isDeep = Boolean(turnMeta?.deepResearch || turnMeta?.collaborationMeta?.branches?.length);
  let chapterCount = 0;

  if (structured && Array.isArray(structured.chapters) && structured.chapters.length > 0) {
    chapters = structured.chapters.map((c) => String(c || '').trim()).filter(Boolean);
    chapterCount = chapters.length;
    supplementNote = String(structured.supplementNote || structured.supplement_note || '').trim();
    if (!supplementNote) {
      const noteMatch = rawText.match(/(?:^|\n)补充(?:要求|说明|意见)[：:]\s*([\s\S]+)$/);
      if (noteMatch) supplementNote = noteMatch[1].trim();
    }
    return { chapterCount, isDeep, chapters, supplementNote };
  }

  const compactMatch = rawText.match(
    /^按已确认的\s*(\d+)\s*项研究提纲(启动分章并行深度研究|开始研究)(?:\s*\n+补充(?:要求|说明|意见)[：:]\s*([\s\S]+))?$/,
  );
  if (compactMatch) {
    chapterCount = Number(compactMatch[1]) || 0;
    isDeep = compactMatch[2].includes('并行') || isDeep;
    supplementNote = (compactMatch[3] || '').trim();
    const branchTitles = (turnMeta?.collaborationMeta?.branches || [])
      .map((b) => String(b.taskTitle || b.agentLabel || b.collabBranchId || '').trim())
      .filter(Boolean);
    if (branchTitles.length > 0) chapters = branchTitles;
    return { chapterCount: chapterCount || chapters.length, isDeep, chapters, supplementNote };
  }

  if (/^(?:请)?按以下(?:已)?(?:确认的)?研究提纲执行/.test(rawText)) {
    const lines = rawText.split(/\r?\n/);
    const noteLines: string[] = [];
    let inNote = false;
    for (let idx = 1; idx < lines.length; idx += 1) {
      const line = lines[idx].trim();
      if (!line) continue;
      const noteHead = line.match(/^补充(?:要求|说明|意见)[：:]\s*(.*)$/);
      if (noteHead) {
        inNote = true;
        if (noteHead[1].trim()) noteLines.push(noteHead[1].trim());
        continue;
      }
      if (inNote) {
        noteLines.push(line);
        continue;
      }
      const numMatch = line.match(/^\d+[.．、)）]\s+(.+)$/);
      if (numMatch) chapters.push(numMatch[1].trim());
    }
    if (chapters.length > 0 || noteLines.length > 0) {
      chapterCount = chapters.length;
      supplementNote = noteLines.join('\n').trim();
      return { chapterCount, isDeep: isDeep || rawText.includes('并行') || rawText.includes('深度'), chapters, supplementNote };
    }
  }

  return null;
}

function FinGPTConfirmedOutlineBubble({ data }: { data: ConfirmedOutlineBubbleData }) {
  const [open, setOpen] = useState(false);
  const hasDetails = data.chapters.length > 0 || Boolean(data.supplementNote);
  const modeLabel = data.isDeep ? '深度并行' : '单轮执行';
  const summaryText = `已确认研究提纲 · ${data.chapterCount} 章${modeLabel}`;

  if (!hasDetails) {
    return (
      <div className="fg-confirmed-outline-bubble" data-confirmed-outline-bubble="true">
        <div className="fg-confirmed-outline-head is-static">
          <ShellIcon name="check" />
          <span className="fg-confirmed-outline-title">{summaryText}</span>
        </div>
      </div>
    );
  }

  return (
    <div
      className="fg-confirmed-outline-bubble"
      data-confirmed-outline-bubble="true"
      data-open={open ? 'true' : 'false'}
    >
      <button
        type="button"
        className={`fg-confirmed-outline-head${open ? ' is-open' : ''}`}
        data-confirmed-outline-toggle="true"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <ShellIcon name="check" />
        <span className="fg-confirmed-outline-title">{summaryText}</span>
        <ShellIcon name="chevronDown" />
      </button>
      {!open && data.supplementNote && (
        <p className="fg-confirmed-outline-note-preview">{data.supplementNote}</p>
      )}
      {open && (
        <div className="fg-confirmed-outline-body" data-confirmed-outline-body="true">
          {data.chapters.length > 0 && (
            <ol className="fg-confirmed-outline-chapters">
              {data.chapters.map((ch, idx) => (
                <li key={idx}>{ch}</li>
              ))}
            </ol>
          )}
          {data.supplementNote && (
            <div className="fg-confirmed-outline-note">
              <span className="fg-confirmed-outline-note-label">补充说明</span>
              <p>{data.supplementNote}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function SessionHeading({ title }: { title: string }) {
  const label = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const node = label.current;
    if (!node || typeof ResizeObserver === 'undefined') return;
    const measure = () => {
      if (node.scrollWidth > node.clientWidth) node.setAttribute('data-overflow', '');
      else node.removeAttribute('data-overflow');
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [title]);
  return (
    <header className="fg-session-title">
      <span>FinGPT</span>
      <span aria-hidden="true">/</span>
      <strong ref={label} title={title}>
        {title}
      </strong>
    </header>
  );
}

export function FinGPTHandoffNote({
  handoff,
  pending = false,
}: {
  handoff: HandoffRecord;
  pending?: boolean;
}) {
  return (
    <div
      className={pending ? 'fg-handoff-pending-note' : 'fg-handoff-record-note'}
      role="status"
      data-handoff-pending={pending ? 'true' : undefined}
      data-handoff-record={pending ? undefined : 'true'}
    >
      <ShellIcon name="switchArrows" />
      <span>{pending ? '上下文交接待处理' : '上下文交接'}</span>
      <span className="fg-handoff-endpoint">
        <ProviderIcon id={handoff.fromHarnessId} size={13} />
        <span>{handoff.fromLabel}</span>
      </span>
      <span className="fg-handoff-arrow" aria-hidden="true">
        →
      </span>
      <span className="fg-handoff-endpoint is-next">
        <ProviderIcon id={handoff.toHarnessId} size={13} />
        <span>{handoff.toLabel}</span>
      </span>
    </div>
  );
}

export function FinGPTTurnErrorBlock({ rawErr, modelName }: { rawErr: string; modelName?: string }) {
  const is403 = rawErr.startsWith('模型服务返回 HTTP 403');
  const info = !is403 ? formatCliErrorBanner(rawErr) : null;
  return (
    <div
      role="alert"
      className="fg-error fg-run-error"
      data-turn-error-record="true"
      data-cli-error={info?.needsAgentSettings ? 'true' : undefined}
    >
      {is403 ? (
        <>
          <strong>{modelName || '模型'} 请求被拒绝（HTTP 403）</strong>
          <span>
            请在<a href="#/settings/model">模型设置</a>中核对服务地址、凭据和模型权限。切换模型后需新建研究。
          </span>
        </>
      ) : info ? (
        <>
          <strong>{info.title}</strong>
          <span>{info.detail}</span>
          {info.raw && info.raw !== info.detail && (
            <details className="fg-cli-error-raw">
              <summary>查看原始错误详情</summary>
              <pre>{info.raw}</pre>
            </details>
          )}
        </>
      ) : (
        rawErr
      )}
      {info?.needsAgentSettings && (
        <div className="fg-row">
          <a className="rwb-button" data-variant="ghost" data-size="sm" href="#/settings/agents" data-cli-error-settings="true">
            <ShellIcon name="settings" />
            前往外部 Agent 设置
          </a>
        </div>
      )}
    </div>
  );
}

export function FinGPTAnswerActions({
  t,
  question,
  text,
  sources,
  sessionId,
  retry,
  onExcerpt,
  onCrossReview,
  onPromoteReport,
  promotingReport,
  onFullscreen,
  run,
  busy,
  origin,
  onExport,
}: {
  onExport: (report: ResearchExport) => void;
  onFullscreen?: (report: ResearchExport) => void;
  onPromoteReport?: (report: ResearchExport) => void;
  promotingReport?: boolean;
  t: TerminalModel;
  question: string;
  text: string;
  sources: Source[];
  sessionId?: string;
  origin?: string;
  retry?: () => void;
  onExcerpt?: () => Promise<void>;
  onCrossReview?: () => void;
  run: (f: () => Promise<void> | void) => Promise<void>;
  busy: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const toolbar = useRef<HTMLDivElement>(null);

  function collapse() {
    if (!expanded) return;
    const group = toolbar.current;
    const more = group?.querySelector<HTMLButtonElement>('button[aria-expanded]');
    if (
      more &&
      document.activeElement &&
      group?.contains(document.activeElement) &&
      more.compareDocumentPosition(document.activeElement) & Node.DOCUMENT_POSITION_FOLLOWING
    ) {
      more.focus();
    }
    setExpanded(false);
  }

  const report = { question, markdown: text, sources, model: sessionId ? t.model : origin || t.model };
  const hasMoreActions = Boolean(onPromoteReport || onExcerpt || (onCrossReview && !busy));
  const action = (icon: string, name: string, fn: () => void | Promise<void>) => (
    <Button
      size="sm"
      variant="ghost"
      aria-label={name}
      data-tooltip={name}
      onClick={() => {
        collapse();
        void run(fn);
      }}
    >
      <ShellIcon name={icon} />
    </Button>
  );

  return (
    <div
      ref={toolbar}
      className="fg-row fg-actions"
      onKeyDown={(e) => {
        if (expanded && e.key === 'Escape') {
          e.stopPropagation();
          collapse();
        }
      }}
    >
      {action('copy', '复制回答', async () => {
        await navigator.clipboard.writeText(text);
        notifyToast('已复制回答');
      })}
      {action('download', '导出', () => onExport(report))}
      {onFullscreen && action('maximize', '全屏阅读', () => onFullscreen(report))}
      {retry && !busy && (
        <Button
          size="sm"
          variant="ghost"
          aria-label="重新回答"
          data-tooltip="填入输入框重新回答"
          onClick={() => {
            collapse();
            void run(retry);
          }}
        >
          <ShellIcon name="refresh" />
        </Button>
      )}
      {hasMoreActions && (
        <Button
          size="sm"
          variant="ghost"
          aria-label="更多回答操作"
          data-tooltip="更多回答操作"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          <ShellIcon name="more" />
        </Button>
      )}
      {expanded && hasMoreActions && (
        <>
          {onPromoteReport && (
            <Button
              size="sm"
              variant="ghost"
              aria-label="转为报告"
              data-tooltip="一键转为报告草稿并直达报告工作室（保留图表与 Excel 底稿）"
              data-fingpt-promote-report="true"
              disabled={busy || promotingReport}
              pending={promotingReport}
              onClick={() => {
                collapse();
                onPromoteReport(report);
              }}
            >
              <ShellIcon name="document" />
            </Button>
          )}
          {onExcerpt && action('bookmark', '摘录到笔记', onExcerpt)}
          {onCrossReview && !busy && (
            <Button
              size="sm"
              variant="ghost"
              aria-label="交叉复核"
              data-tooltip="交叉复核：由另一外置底座独立核验本轮结论"
              data-answer-cross-review="true"
              onClick={() => {
                collapse();
                onCrossReview();
              }}
            >
              <ShellIcon name="shield" />
            </Button>
          )}
        </>
      )}
    </div>
  );
}

export function FinGPTLookupFeed({
  record,
  t,
  enabled,
  renderAnswerBody,
  onExport,
  run,
}: {
  record: Answer;
  t: TerminalModel;
  enabled: boolean;
  renderAnswerBody: (text: string, question: string, round?: ResearchRound, streaming?: boolean) => React.ReactNode;
  onExport: (report: ResearchExport, turnId?: string) => void;
  run: (f: () => Promise<void> | void) => Promise<void>;
}) {
  return (
    <>
      <article className="fg-msg fg-user">{record.question}</article>
      <article className="fg-recording">
        <ResearchTrail steps={record.steps} plan={[]} agent={false} running={false} stage="检索过程" />
        {renderAnswerBody(record.answer, record.question)}
      </article>
      <FinGPTAnswerActions
        t={t}
        onExport={onExport}
        question={record.question}
        origin="本地检索"
        text={record.answer}
        sources={record.sources}
        run={run}
        busy={!enabled}
      />
    </>
  );
}

export function FinGPTMessageFeed({
  t,
  sessionId,
  sessionLoading,
  m2Enabled,
  sharedDesk,
  agent,
  running,
  enabled,
  pending,
  pendingQuestion,
  pendingTurnImages,
  pendingInlineTokens,
  pendingSteer,
  pendingHandoff,
  latest,
  currentQuestion,
  draft,
  refs,
  inputFiles,
  allAuditFiles,
  localImagePreviews,
  copiedUserMsgId,
  crossReviewing,
  promotingReport,
  deepResearch,
  researchAsOf,
  skillCatalog,
  activeHarnessPicker,
  hasWorkspaceFiles,
  recordSessionId,
  handoffBetweenMetas,
  resolveAnswerSources,
  onOpenAuditFile,
  onOpenLightbox,
  onCopyUserMessage,
  onEditUserMessage,
  onJumpToQuotedTurn,
  onCaptureReportSelection,
  onShowSidebar,
  onOpenActivity,
  onOpenSource,
  onOpenExport,
  onOpenFullscreen,
  onPromoteReport,
  onExcerptToNotes,
  onOpenCrossReview,
  onRetryQuestion,
  onFillFollowup,
  onEnsureSkills,
  onToggleDeepResearch,
  onClearPlanMode,
  onPinLegacyTurn,
  onStartNew,
  onSearchTickers,
  run,
  children,
}: {
  t: TerminalModel;
  sessionId?: string;
  sessionLoading: boolean;
  m2Enabled: boolean;
  sharedDesk: boolean;
  agent: boolean;
  running: boolean;
  enabled: boolean;
  pending: string;
  pendingQuestion: boolean;
  pendingTurnImages: Array<{ path: string; name: string; src: string }>;
  pendingInlineTokens: InlineTokenPayload[];
  pendingSteer: PendingSteerState | null;
  pendingHandoff: HandoffRecord | null;
  latest?: Turn;
  currentQuestion: string;
  draft: string;
  refs: Source[];
  inputFiles: WorkspaceFile[];
  allAuditFiles: WorkspaceFile[];
  localImagePreviews: Record<string, string>;
  copiedUserMsgId: string;
  crossReviewing: boolean;
  promotingReport: boolean;
  deepResearch: boolean;
  researchAsOf: string;
  skillCatalog: FinGPTSkillItem[];
  activeHarnessPicker?: NonNullable<FinGPTWorkspaceProps['harnessPickerData']>['active'] | null;
  hasWorkspaceFiles: boolean;
  recordSessionId?: string;
  handoffBetweenMetas: (prevMeta?: TurnMeta, nextMeta?: TurnMeta) => HandoffRecord | null;
  resolveAnswerSources: (roundSources?: Source[]) => Source[];
  onOpenAuditFile: (file: WorkspaceFile) => void;
  onOpenLightbox: (img: LightboxImageState) => void;
  onCopyUserMessage: (msg: Turn) => void;
  onEditUserMessage: (msg: Turn) => void;
  onJumpToQuotedTurn: (token: InlineTokenPayload) => void;
  onCaptureReportSelection: (targetEl: HTMLElement | null, turnId?: string) => void;
  onShowSidebar: (target: string) => void;
  onOpenActivity: (opts?: { turnId?: string; step?: Step; branchId?: string }) => void;
  onOpenSource: (n: number, turnId?: number) => void;
  onOpenExport: (report: ResearchExport, turnId?: string) => void;
  onOpenFullscreen: (report: ResearchExport, roundId?: number) => void;
  onPromoteReport: (report: ResearchExport, turnId?: string) => void;
  onExcerptToNotes: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<void>;
  onOpenCrossReview: (target: { turnId?: string; harnessId?: string; harnessName?: string; model?: string }) => void;
  onRetryQuestion: (question: string) => void;
  onFillFollowup: (q: string) => void;
  onEnsureSkills: () => void;
  onToggleDeepResearch: (next: boolean) => void;
  onClearPlanMode: () => void;
  onPinLegacyTurn: (turnId?: number) => void;
  onStartNew: () => void;
  onSearchTickers?: (query: string, signal?: AbortSignal) => Promise<MentionTickerItem[]>;
  run: (action: () => void | Promise<void>) => Promise<void>;
  children?: React.ReactNode;
}) {
  const fallbackSearchTickers = useCallback(
    async (query: string, signal?: AbortSignal): Promise<MentionTickerItem[]> => {
      if (onSearchTickers) return onSearchTickers(query, signal);
      const searchFn = t.m2?.searchMentions;
      if (!searchFn) return [];
      try {
        const resp = await searchFn(query, { sessionId, limit: 12, signal });
        return Array.isArray(resp?.tickers) ? resp.tickers : [];
      } catch {
        return [];
      }
    },
    [onSearchTickers, t.m2, sessionId],
  );
  const canSearchCompareTickers = Boolean(m2Enabled && (onSearchTickers || t.m2?.searchMentions));
  const prevSteps = (seq: number, next: number) => t.steps.filter((x) => x.seq !== undefined && x.seq > seq && x.seq < next);
  const lastAssistantMsg = [...t.messages].reverse().find((msg) => msg.role === 'assistant');
  const lastAssistantMeta = lastAssistantMsg?.turnMeta || lastAssistantMsg?.turn?.turnMeta;
  const lastAssistantStatus = lastAssistantMeta?.status || lastAssistantMsg?.turn?.status || '';
  const lastAssistantRenderedInterrupted = Boolean(
    lastAssistantMsg && !lastAssistantMsg.streaming && lastAssistantStatus === 'cancelled',
  );
  const lastAssistantRenderedError = Boolean(
    lastAssistantMsg && !lastAssistantMsg.streaming && lastAssistantStatus === 'failed',
  );

  const findPrevTurnMetaBefore = (idx: number, currentTurnId?: string): TurnMeta | undefined => {
    for (let j = idx - 1; j >= 0; j -= 1) {
      const prevMsg = t.messages[j];
      const pm = prevMsg?.turnMeta || prevMsg?.turn?.turnMeta;
      const pTid = pm?.turnId || prevMsg?.turn?.turnId;
      if (pm?.harnessId && (!currentTurnId || pTid !== currentTurnId)) return pm;
    }
    return undefined;
  };

  function answerBody(text: string, question: string, round?: ResearchRound, streaming = false) {
    if (!text) return null;
    const answerSources = resolveAnswerSources(round?.sources);
    const report: ResearchExport = {
      markdown: text,
      question,
      sources: answerSources,
      model: recordSessionId ? '本地检索' : t.model,
    };
    const split =
      !streaming && (!round || round.status === 'completed')
        ? splitSources(text, report.sources, hasWorkspaceFiles)
        : { text, details: new Map<number, string>() };
    const body = (
      <FinGPTMarkdown
        text={split.text}
        sources={report.sources}
        sourceDetails={split.details}
        queryRows={t.queryRows}
        historyId={recordSessionId || sessionId}
        sessionId={sessionId}
        workspaceFiles={allAuditFiles}
        m2={t.m2}
        onOpenAuditFile={m2Enabled ? onOpenAuditFile : undefined}
        onOpenWorkspaceFile={m2Enabled ? onOpenAuditFile : undefined}
        open={(n) => onOpenSource(n, round?.id)}
      />
    );
    const isAgentTurn = round?.mode ? round.mode === 'agent' : agent;
    const incomplete =
      isAgentTurn &&
      !streaming &&
      (round
        ? !['completed', 'running'].includes(round.status)
        : !recordSessionId && ['blocked', 'cancelled', 'failed', 'interrupted', 'incomplete'].includes(t.status));
    if (incomplete) {
      return (
        <>
          <p className="fg-draft-status" role="status">
            未完成的草稿
          </p>
          {body}
        </>
      );
    }
    return body;
  }

  return (
    <>
      {sessionLoading && !t.messages.length && !t.errorReading && !t.runError && (
        <div className="fg-session-loading" role="status" data-session-loading="true">
          <ShellIcon name="loaderDashed" />
          <span>正在读取研究会话…</span>
        </div>
      )}
      {t.messages.map((m, i) => {
        const isCrossReviewRow =
          (m.turnKind || m.turnMeta?.turnKind || m.turn?.turnMeta?.turnKind) === 'cross_review' ||
          Boolean(m.crossReviewMeta || m.turnMeta?.crossReviewMeta);
        const rowMeta = m.turnMeta || m.turn?.turnMeta;
        const rowStatus = rowMeta?.status || m.turn?.status || '';
        const keepEmptyAssistant =
          m.role === 'assistant' &&
          ((isCrossReviewRow && m.streaming) ||
            rowStatus === 'cancelled' ||
            rowStatus === 'failed' ||
            m.streaming ||
            Boolean(rowMeta?.handoffApplied));
        if (m.intermediate || (!m.text && !keepEmptyAssistant)) return null;

        if (m.role === 'user') {
          const next = t.messages.slice(i + 1).find((x) => x.role === 'user');
          const thisTurn = latest === m && (!pending || pending === m.text);
          const actionRows = prevSteps(m.seq ?? -1, next?.seq ?? Infinity);
          const turnTodoTree = thisTurn ? (t.todoTree && t.todoTree.length ? t.todoTree : t.todoProgress?.tree) : undefined;
          const userTimeLabel = formatUserMessageTime(m.createdAt || m.turn?.turnMeta?.startedAt || m.turn?.turnMeta?.completedAt);
          const isCopied = copiedUserMsgId === m.id;
          const turnImageTokens = Array.isArray(m.inlineTokens)
            ? m.inlineTokens.filter((tok) => tok.source_type === 'image_attachment')
            : [];
          const bubbleInlineTokens = Array.isArray(m.inlineTokens)
            ? m.inlineTokens
                .filter((tok) => tok.source_type !== 'image_attachment')
                .map((tok) => (tok.kind === 'text' && tok.text ? { ...tok, text: stripLegacyCompareText(tok.text) } : tok))
            : undefined;
          const cleanUserText = stripLegacyCompareText(m.text);
          const userTurnMeta = m.turn?.turnMeta;
          const userTurnId = userTurnMeta?.turnId || m.turn?.turnId;
          const userHandoff = handoffBetweenMetas(findPrevTurnMetaBefore(i, userTurnId), userTurnMeta);
          return (
            <React.Fragment key={m.id}>
              {userHandoff && <FinGPTHandoffNote handoff={userHandoff} />}
              <div className="fg-user-turn" data-user-turn="true">
                {m.isSteer && (
                  <div className="fg-user-steer-tag" data-steer-badge="read">
                    <ShellIcon name="forward" />
                    <span>引导</span>
                  </div>
                )}
                {turnImageTokens.length > 0 && (
                  <div className="fg-user-images" data-user-images="true">
                    {turnImageTokens.map((imgTok, imgIdx) => {
                      const relPath = imgTok.path || imgTok.id || '';
                      const imgName = imgTok.label || relPath.split('/').pop() || 'image.png';
                      const matchedInput = inputFiles.find((f) => f.path === relPath || f.name === imgName);
                      const imgSrc = safeImagePreviewSrc(
                        localImagePreviews[imgName] ||
                          matchedInput?.previewUrl ||
                          (sessionId && relPath ? resolveFinGPTWorkspaceHref(relPath, sessionId) : '') ||
                          '',
                      );
                      return (
                        <button
                          key={`${relPath || imgName}-${imgIdx}`}
                          type="button"
                          className="fg-user-image-card"
                          data-user-image={relPath || imgName}
                          aria-label={`查看大图 ${imgName}`}
                          onClick={() => {
                            if (imgSrc) onOpenLightbox({ src: imgSrc, name: imgName });
                          }}
                        >
                          {imgSrc ? (
                            <img src={imgSrc} alt={imgName} className="fg-user-image-img" />
                          ) : (
                            <FileTypeIcon name={imgName} size={24} />
                          )}
                        </button>
                      );
                    })}
                  </div>
                )}
                {(() => {
                  const confirmedOutlineBubble = !bubbleInlineTokens?.length ? parseConfirmedOutlineUserBubble(m) : null;
                  return (
                    <article className="fg-msg fg-user">
                      {confirmedOutlineBubble ? (
                        <FinGPTConfirmedOutlineBubble data={confirmedOutlineBubble} />
                      ) : (
                        <InlineTokenFlow tokens={bubbleInlineTokens} fallbackText={cleanUserText} onClickQuoteCard={onJumpToQuotedTurn} />
                      )}
                    </article>
                  );
                })()}
                <div className="fg-user-meta" data-user-meta="true">
                  {userTimeLabel && (
                    <time className="fg-user-time is-num" data-user-time="true">
                      {userTimeLabel}
                    </time>
                  )}
                  <button
                    type="button"
                    className="fg-user-meta-btn"
                    data-user-copy="true"
                    data-copied={isCopied ? 'true' : undefined}
                    aria-label={isCopied ? '已复制提问' : '复制提问'}
                    data-tooltip={isCopied ? '已复制' : '复制'}
                    onClick={() => onCopyUserMessage(m)}
                  >
                    <ShellIcon name={isCopied ? 'check' : 'copy'} />
                  </button>
                  <button
                    type="button"
                    className="fg-user-meta-btn"
                    data-user-edit="true"
                    aria-label="修改提问"
                    data-tooltip="修改"
                    disabled={!enabled}
                    onClick={() => onEditUserMessage(m)}
                  >
                    <ShellIcon name="pencil" />
                  </button>
                </div>
              </div>
              <ResearchTrail
                steps={m.turn?.steps || actionRows}
                plan={m.turn?.plan || (thisTurn ? t.plan : [])}
                timeline={m.turn?.timeline}
                todoTree={turnTodoTree}
                collaborationMeta={m.turn?.turnMeta?.collaborationMeta}
                agent={m.turn ? m.turn.mode === 'agent' : agent}
                m2Mode={m2Enabled}
                durationMs={m.turn?.turnMeta?.durationMs ?? m.turn?.duration}
                startedAt={m.turn?.turnMeta?.startedAt}
                completedAt={m.turn?.turnMeta?.completedAt}
                stage={m.turn?.stage}
                running={thisTurn && running}
                turnId={m.turn?.turnId || (m.turn?.id !== undefined ? String(m.turn.id) : undefined)}
                onOpenNotes={() => onShowSidebar('notes')}
                onOpenActivity={m2Enabled ? onOpenActivity : undefined}
              />
            </React.Fragment>
          );
        }

        const question = stripLegacyCompareText(
          t.messages
            .slice(0, i)
            .reverse()
            .find((x) => x.role === 'user')?.text || currentQuestion,
        );
        const turnMeta = m.turnMeta || m.turn?.turnMeta;
        const isCrossReview =
          (m.turnKind || turnMeta?.turnKind) === 'cross_review' || Boolean(m.crossReviewMeta || turnMeta?.crossReviewMeta);
        const crossMeta = m.crossReviewMeta || turnMeta?.crossReviewMeta;
        const showActions =
          !m.streaming && !running && (m.turn ? m.turn.status === 'completed' : !t.runError && t.status !== 'cancelled');
        const explicitCompleted = m.turn?.turnMeta?.completedAt || turnMeta?.completedAt;
        const answerDurationMs = m.turn?.turnMeta?.durationMs ?? turnMeta?.durationMs ?? m.turn?.duration ?? 0;
        const answerTimeLabel = explicitCompleted
          ? formatUserMessageTime(explicitCompleted)
          : formatUserMessageTime(m.createdAt || m.turn?.turnMeta?.startedAt, answerDurationMs);

        if (isCrossReview) {
          const reviewerId = crossMeta?.reviewerHarnessId || turnMeta?.harnessId || 'custom';
          const reviewerName =
            cleanHarnessDisplayName(crossMeta?.reviewerHarnessName || turnMeta?.harnessName || reviewerId) || '独立复核';
          const reviewerModel = crossMeta?.reviewerModel || turnMeta?.model || '';
          const perspective = crossMeta?.perspective || 'comprehensive';
          const perspectiveLabel =
            crossMeta?.perspectiveLabel ||
            ({
              data_audit: '数据口径与数字核验',
              red_team: '反方质疑与逻辑漏洞',
              comprehensive: '综合独立复核',
            }[perspective] ||
              '综合独立复核');
          const targetName = cleanHarnessDisplayName(crossMeta?.targetHarnessName || crossMeta?.targetHarnessId || '');
          const durSummary =
            !m.streaming && typeof turnMeta?.durationMs === 'number' && Number.isFinite(turnMeta.durationMs)
              ? formatMetaDuration(turnMeta.durationMs)
              : '';
          const tokSummary = !m.streaming ? formatMetaTokensSummary(turnMeta?.tokenUsage) : '';
          const reviewMetrics = [durSummary, tokSummary].filter(Boolean).join(' · ');
          const reviewSources = m.turn?.sources?.length ? m.turn.sources : refs;
          const reviewReport: ResearchExport = {
            markdown: m.text,
            question: `独立复核 · ${reviewerName}（${perspectiveLabel}）`,
            sources: reviewSources,
            model: [reviewerName, reviewerModel].filter(Boolean).join(' · '),
          };
          return (
            <React.Fragment key={m.id}>
              {m.turn?.timeline?.length || m.turn?.steps?.length || m.streaming ? (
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
                  onOpenActivity={m2Enabled ? onOpenActivity : undefined}
                />
              ) : null}
              <article
                className="fg-msg fg-assistant fg-cross-review-wrap"
                data-turn-kind="cross_review"
                data-assistant-turn-id={turnMeta?.turnId || m.turn?.turnId || m.id}
                onMouseUp={(e) => onCaptureReportSelection(e.target as HTMLElement | null, turnMeta?.turnId || m.turn?.turnId || m.id)}
                onKeyUp={(e) => onCaptureReportSelection(e.target as HTMLElement | null, turnMeta?.turnId || m.turn?.turnId || m.id)}
              >
                <section className="fg-cross-review-card" data-cross-review-card="true" data-perspective={perspective}>
                  <header className="fg-cross-review-head">
                    <div className="fg-cross-review-title-row">
                      <ProviderIcon id={reviewerId} size={16} className="fg-cross-review-icon" />
                      <strong className="fg-cross-review-title">
                        独立复核 · {reviewerName}
                        {reviewerModel ? ` · ${reviewerModel}` : ''}
                      </strong>
                      <Badge size="sm" tone="neutral" className="fg-cross-review-pill" data-cross-review-perspective={perspective}>
                        {perspectiveLabel}
                      </Badge>
                    </div>
                    <div className="fg-cross-review-meta-row">
                      {targetName && (
                        <span className="fg-cross-review-target">
                          核验对象：{targetName}
                          {crossMeta?.targetModel ? ` (${crossMeta.targetModel})` : ''} · 原稿未修改
                        </span>
                      )}
                      {reviewMetrics && (
                        <span className="fg-cross-review-metrics is-num" data-cross-review-metrics="true">
                          {reviewMetrics}
                        </span>
                      )}
                    </div>
                  </header>
                  <div className="fg-cross-review-body">
                    {m.text ? (
                      <FinGPTMarkdown
                        text={m.text}
                        sources={reviewSources}
                        sessionId={sessionId}
                        workspaceFiles={allAuditFiles}
                        m2={t.m2}
                        onOpenAuditFile={m2Enabled ? onOpenAuditFile : undefined}
                        onOpenWorkspaceFile={m2Enabled ? onOpenAuditFile : undefined}
                        open={(n) => onOpenSource(n, m.turn?.id)}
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
                        onClick={() =>
                          void run(async () => {
                            await navigator.clipboard.writeText(m.text);
                            notifyToast('已复制复核结论');
                          })
                        }
                      >
                        <ShellIcon name="copy" />
                        复制
                      </Button>
                      {m2Enabled && t.m2 && sessionId && (
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label="摘录复核结论到笔记"
                          data-tooltip="摘录到笔记"
                          onClick={() =>
                            void run(() =>
                              onExcerptToNotes({
                                text: m.text,
                                sourceLabel: `独立复核 · ${reviewerName}（${perspectiveLabel}）`,
                                sourceId: m.id,
                              }),
                            )
                          }
                        >
                          <ShellIcon name="bookmark" />
                          摘录到笔记
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="导出复核报告"
                        data-tooltip="导出"
                        onClick={() => onOpenExport(reviewReport, turnMeta?.turnId || m.turn?.turnId)}
                      >
                        <ShellIcon name="download" />
                        导出
                      </Button>
                    </footer>
                  )}
                </section>
              </article>
            </React.Fragment>
          );
        }

        const canCrossReview = Boolean(
          m2Enabled && t.sessionFamily === 'external_harness' && sessionId && showActions && !crossReviewing,
        );
        const isLatestCompleted = !m.streaming && !running && i === t.messages.length - 1 && m.turn?.status === 'completed';
        const prevUserForPlan = isLatestCompleted
          ? t.messages
              .slice(0, i)
              .reverse()
              .find((msg) => msg.role === 'user')
          : undefined;
        const wasPlanTurn = Boolean(
          isLatestCompleted &&
            (turnMeta?.planFirst ||
              m.turn?.turnMeta?.planFirst ||
              prevUserForPlan?.inlineTokens?.some((tk) => tk.kind === 'plan') ||
              /(?:^|\s)\/plan(?:\s|$)/i.test(prevUserForPlan?.text || '')),
        );
        const parsedPlanPreview = wasPlanTurn ? parsePlanOutline(m.text) : null;
        const showPlanBlueprint = Boolean(wasPlanTurn && parsedPlanPreview && parsedPlanPreview.items.length >= 2);
        const collapsedPlanView = showPlanBlueprint ? extractPlanMarkdownLead(m.text) : null;
        const myTurnId = turnMeta?.turnId || m.turn?.turnId;
        const prevMessage = i > 0 ? t.messages[i - 1] : undefined;
        const pairedWithPrevUser = Boolean(
          prevMessage?.role === 'user' && (!myTurnId || !prevMessage.turn?.turnId || prevMessage.turn.turnId === myTurnId),
        );
        const standaloneHandoff = !pairedWithPrevUser
          ? handoffBetweenMetas(findPrevTurnMetaBefore(i, myTurnId), turnMeta)
          : null;
        const turnStatus = turnMeta?.status || m.turn?.status || '';
        const nextMessage = t.messages[i + 1];
        const supersededBySteer = Boolean(nextMessage?.role === 'user' && nextMessage.isSteer);
        const isTurnCancelled = !m.streaming && turnStatus === 'cancelled' && !supersededBySteer;
        const isTurnFailed = !m.streaming && turnStatus === 'failed';
        const turnErrorText = isTurnFailed
          ? turnMeta?.error ||
            m.turn?.steps
              ?.slice()
              .reverse()
              .find((st) => st.status === 'failed' && st.detail)?.detail ||
            (m === lastAssistantMsg ? t.runError : '') ||
            ''
          : '';
        const compareBundle = turnMeta?.compareBundle || m.turn?.turnMeta?.compareBundle;
        const showStandaloneTrail = Boolean(
          !pairedWithPrevUser &&
            (m.streaming ||
              (m.turn?.timeline && m.turn.timeline.length > 0) ||
              (m.turn?.steps && m.turn.steps.length > 0) ||
              (turnMeta?.durationMs && turnMeta.durationMs > 0)),
        );

        return (
          <React.Fragment key={m.id}>
            {standaloneHandoff && <FinGPTHandoffNote handoff={standaloneHandoff} />}
            {showStandaloneTrail && (
              <ResearchTrail
                steps={m.turn?.steps || []}
                plan={m.turn?.plan || []}
                timeline={m.turn?.timeline}
                collaborationMeta={turnMeta?.collaborationMeta}
                agent={m.turn ? m.turn.mode === 'agent' : agent}
                m2Mode={m2Enabled}
                durationMs={turnMeta?.durationMs ?? m.turn?.duration}
                startedAt={turnMeta?.startedAt}
                completedAt={turnMeta?.completedAt}
                stage={m.turn?.stage}
                running={Boolean(m.streaming)}
                turnId={myTurnId || (m.turn?.id !== undefined ? String(m.turn.id) : undefined)}
                onOpenNotes={() => onShowSidebar('notes')}
                onOpenActivity={m2Enabled ? onOpenActivity : undefined}
              />
            )}
            {(Boolean(m.text) || m.streaming || showActions || showPlanBlueprint || Boolean(compareBundle)) && (
              <article
                className="fg-msg fg-assistant"
                data-turn-kind={turnMeta?.turnKind || 'standard'}
                data-assistant-turn-id={myTurnId || m.id}
                onMouseUp={(e) => onCaptureReportSelection(e.target as HTMLElement | null, myTurnId || m.id)}
                onKeyUp={(e) => onCaptureReportSelection(e.target as HTMLElement | null, myTurnId || m.id)}
              >
                {compareBundle && (
                  <FinGPTCompareCard
                    bundle={compareBundle}
                    onPreviewCompare={m2Enabled ? t.m2?.previewCompare : undefined}
                    onSearchTickers={canSearchCompareTickers ? fallbackSearchTickers : undefined}
                    onOpenAuditFile={
                      m2Enabled
                        ? (relPath: string) => {
                            const clean = relPath.replace(/^\.\//, '');
                            const matched = allAuditFiles.find((f) => f.path === clean) || {
                              path: clean,
                              name: clean.split('/').pop() || clean,
                              category: 'artifacts' as const,
                            };
                            onOpenAuditFile(matched);
                          }
                        : undefined
                    }
                  />
                )}
                {collapsedPlanView?.hasCollapsedBody ? (
                  <div className="fg-plan-lead-wrap">
                    {collapsedPlanView.lead && answerBody(collapsedPlanView.lead, question, m.turn, false)}
                    <details className="fg-plan-raw-collapse" data-plan-raw-collapse="true">
                      <summary className="fg-plan-raw-summary">
                        <ShellIcon name="chevronDown" />
                        <span>查看原始提纲全文</span>
                      </summary>
                      <div className="fg-plan-raw-body">{answerBody(m.text, question, m.turn, false)}</div>
                    </details>
                  </div>
                ) : (
                  answerBody(m.text, question, m.turn, m.streaming)
                )}
                {showActions && (
                  <div className="fg-answer-footer" data-answer-footer="true">
                    <FinGPTAnswerActions
                      t={t}
                      onExport={(r) => onOpenExport(r, turnMeta?.turnId || m.turn?.turnId)}
                      onFullscreen={(r) => onOpenFullscreen(r, m.turn?.id)}
                      onPromoteReport={(r) => onPromoteReport(r, turnMeta?.turnId || m.turn?.turnId)}
                      promotingReport={promotingReport}
                      text={m.text}
                      question={question}
                      sources={resolveAnswerSources(m.turn?.sources)}
                      sessionId={sessionId}
                      busy={!enabled}
                      retry={() => onRetryQuestion(question)}
                      onExcerpt={
                        m2Enabled && t.m2 && sessionId
                          ? () =>
                              onExcerptToNotes({
                                text: m.text,
                                sourceLabel: `回答 · ${question.slice(0, 28)}`,
                                sourceId: m.id,
                              })
                          : undefined
                      }
                      onCrossReview={
                        canCrossReview
                          ? () =>
                              onOpenCrossReview({
                                turnId: turnMeta?.turnId || m.turn?.turnId,
                                harnessId: turnMeta?.harnessId || activeHarnessPicker?.harnessId,
                                harnessName: turnMeta?.harnessName || activeHarnessPicker?.harnessName,
                                model: turnMeta?.model || activeHarnessPicker?.modelLabel,
                              })
                          : undefined
                      }
                      run={run}
                    />
                    {m2Enabled && !m.streaming && answerTimeLabel && (
                      <time className="fg-tl-ts is-num" data-answer-time="true">
                        {answerTimeLabel}
                      </time>
                    )}
                  </div>
                )}
                {!m2Enabled && !m.streaming && !running && !!m.turn?.sources?.length && (
                  <Button size="sm" variant="ghost" onClick={() => onPinLegacyTurn(m.turn?.id)}>
                    来源 {m.turn.sources.length}
                    {!sharedDesk && !!m.turn.notes.length && ` · ${m.turn.notes.length} 篇笔记`}
                  </Button>
                )}
                {showPlanBlueprint && (
                  <FinGPTPlanOutlineCard
                    sourceKey={m.id || String(i)}
                    sourceTurnId={m.turn?.turnId || turnMeta?.turnId}
                    markdown={m.text}
                    defaultDeepResearch={
                      typeof turnMeta?.deepResearch === 'boolean'
                        ? turnMeta.deepResearch
                        : typeof m.turn?.turnMeta?.deepResearch === 'boolean'
                          ? m.turn.turnMeta.deepResearch
                          : prevUserForPlan?.inlineTokens?.some((tk) => tk.kind === 'plan') ||
                              /(?:^|\s)\/plan(?:\s|$)/i.test(prevUserForPlan?.text || '')
                            ? false
                            : deepResearch
                    }
                    busy={!enabled}
                    availableSkills={skillCatalog}
                    onEnsureSkills={onEnsureSkills}
                    onConfirmRun={async (outlinePrompt, opts: { deepResearch: boolean; confirmedOutline?: ConfirmedOutlineInput }) => {
                      if (opts.deepResearch !== deepResearch) onToggleDeepResearch(opts.deepResearch);
                      onClearPlanMode();
                      let ok = false;
                      await run(async () => {
                        await t.send(outlinePrompt, {
                          deepResearch: opts.deepResearch,
                          planFirst: false,
                          confirmedOutline: opts.confirmedOutline,
                          asOf: researchAsOf || undefined,
                        });
                        ok = true;
                      });
                      return ok;
                    }}
                    onReviseOutline={async (revisePrompt, opts: { deepResearch: boolean }) => {
                      if (opts.deepResearch !== deepResearch) onToggleDeepResearch(opts.deepResearch);
                      onClearPlanMode();
                      let ok = false;
                      await run(async () => {
                        await t.send(revisePrompt, {
                          deepResearch: opts.deepResearch,
                          planFirst: true,
                          asOf: researchAsOf || undefined,
                        });
                        ok = true;
                      });
                      return ok;
                    }}
                  />
                )}
                {!m.streaming && !running && i === t.messages.length - 1 && m.turn?.status === 'completed' && !!m.turn.suggestions.length && (
                  <div className="fg-followups" role="group" aria-label="后续研究问题">
                    {m.turn.suggestions.map((q, idx) => (
                      <Button key={idx} variant="ghost" size="sm" onClick={() => onFillFollowup(q)}>
                        <span>{q}</span>
                        <ShellIcon name="arrowRight" />
                      </Button>
                    ))}
                  </div>
                )}
              </article>
            )}
            {isTurnCancelled && (
              <div className="fg-cancel-wrap" role="status" data-interrupted-record="true">
                <div className="fg-cancel-bar fg-interrupted-note">
                  <ShellIcon name="stopCircle" />
                  <span>运行已中断</span>
                </div>
              </div>
            )}
            {isTurnFailed &&
              (turnErrorText ? (
                <FinGPTTurnErrorBlock rawErr={turnErrorText} modelName={t.model} />
              ) : (
                <div className="fg-cancel-wrap" role="status" data-turn-error-record="true">
                  <div className="fg-cancel-bar fg-interrupted-note">
                    <ShellIcon name="stopCircle" />
                    <span>运行失败</span>
                  </div>
                </div>
              ))}
          </React.Fragment>
        );
      })}
      {pendingQuestion && (
        <>
          <div className="fg-user-turn" data-user-turn="true">
            {pendingTurnImages.length > 0 && (
              <div className="fg-user-images" data-user-images="true">
                {pendingTurnImages.map((img, idx) => (
                  <button
                    key={`${img.path}-${idx}`}
                    type="button"
                    className="fg-user-image-card"
                    data-user-image={img.path}
                    aria-label={`查看大图 ${img.name}`}
                    onClick={() => {
                      if (img.src) onOpenLightbox({ src: img.src, name: img.name });
                    }}
                  >
                    {img.src ? (
                      <img src={img.src} alt={img.name} className="fg-user-image-img" />
                    ) : (
                      <FileTypeIcon name={img.name} size={24} />
                    )}
                  </button>
                ))}
              </div>
            )}
            <article className="fg-msg fg-user">
              <InlineTokenFlow
                tokens={pendingInlineTokens.length ? pendingInlineTokens : undefined}
                fallbackText={currentQuestion}
                onClickQuoteCard={onJumpToQuotedTurn}
              />
            </article>
          </div>
          <ResearchTrail
            steps={latest ? [] : t.steps}
            plan={latest ? [] : t.plan}
            agent={agent}
            m2Mode={m2Enabled}
            running
            stage={pending ? '正在提交研究' : '正在收集资料'}
          />
        </>
      )}
      {pendingSteer && !(latest?.role === 'user' && latest?.isSteer && latest.text.trim() === pendingSteer.text.trim()) && (
        <div className="fg-user-turn" data-user-turn="true" data-pending-steer="true">
          <div
            className={`fg-user-steer-tag${pendingSteer.status === 'pending' ? ' is-pending' : ''}`}
            data-steer-badge={pendingSteer.status}
          >
            <ShellIcon name="forward" />
            <span>{pendingSteer.status === 'pending' ? '引导 · 等待读取' : '引导'}</span>
          </div>
          {pendingSteer.images && pendingSteer.images.length > 0 && (
            <div className="fg-user-images" data-user-images="true">
              {pendingSteer.images.map((img, idx) => (
                <button
                  key={`${img.path}-${idx}`}
                  type="button"
                  className="fg-user-image-card"
                  data-user-image={img.path}
                  aria-label={`查看大图 ${img.name}`}
                  onClick={() => {
                    if (img.src) onOpenLightbox({ src: img.src, name: img.name });
                  }}
                >
                  {img.src ? (
                    <img src={img.src} alt={img.name} className="fg-user-image-img" />
                  ) : (
                    <FileTypeIcon name={img.name} size={24} />
                  )}
                </button>
              ))}
            </div>
          )}
          <article className="fg-msg fg-user">
            <InlineTokenFlow
              tokens={pendingSteer.tokens?.filter((tok) => tok.source_type !== 'image_attachment')}
              fallbackText={pendingSteer.text}
              onClickQuoteCard={onJumpToQuotedTurn}
            />
          </article>
        </div>
      )}
      {!latest && !running && !!t.steps.length && <Activity steps={t.steps} m2Mode={m2Enabled} />}
      {t.runError && !lastAssistantRenderedError && <FinGPTTurnErrorBlock rawErr={t.runError} modelName={t.model} />}
      {t.errorReading && (
        <div className="fg-row">
          <Button onClick={() => void run(t.reopen)}>重新读取</Button>
          <Button onClick={onStartNew}>新建研究</Button>
        </div>
      )}
      {((t.status === 'cancelled' && !lastAssistantRenderedInterrupted) ||
        (t.status === 'failed' && !t.runError && !lastAssistantRenderedError)) && (
        <div className="fg-cancel-wrap" role="status">
          <div className="fg-cancel-bar fg-interrupted-note">
            <ShellIcon name="stopCircle" />
            <span>{t.status === 'failed' ? '运行失败' : '运行已中断'}</span>
          </div>
        </div>
      )}
      {pendingHandoff && <FinGPTHandoffNote handoff={pendingHandoff} pending />}
      {children}
    </>
  );
}
