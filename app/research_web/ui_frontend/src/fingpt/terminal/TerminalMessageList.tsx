import React from 'react';
import { Button } from '../../components';
import type { ResearchExport } from '../../FinGPTExport';
import { ShellIcon } from '../../icons';
import type { FinGPTSkillItem, InlineTokenPayload, MentionTickerItem } from '../../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../../workspace-types';
import { FinGPTLookupFeed, FinGPTMessageFeed } from '../FinGPTMessageRow';
import { FinGPTTurnRail, type TurnRailItem } from '../FinGPTTurnRail';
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
} from '../fingpt-types';
import type { CrossReviewTargetState, PendingTurnImage } from './terminal-helpers';

export interface TerminalMessageListProps {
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
  pendingTurnImages: PendingTurnImage[];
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
  researchAsOf?: string;
  skillCatalog: FinGPTSkillItem[];
  activeHarnessPicker?: NonNullable<FinGPTWorkspaceProps['harnessPickerData']>['active'];
  hasWorkspaceFiles: boolean;
  record?: Answer;
  railTurns: TurnRailItem[];
  activeQuestion: number;
  away: boolean;
  feedRef: React.RefObject<HTMLDivElement | null>;
  feedTouchStartYRef: React.MutableRefObject<number>;
  handoffBetweenMetas: (prevMeta?: TurnMeta, nextMeta?: TurnMeta) => HandoffRecord | null;
  resolveAnswerSources: (roundSources?: Source[]) => Source[];
  renderLookupAnswerBody: (text: string, question: string, round?: ResearchRound, streaming?: boolean) => React.ReactNode;
  onJumpQuestion: (index: number) => void;
  onReleaseFeedAutoFollow: () => void;
  onFeedScroll: (el: HTMLDivElement) => void;
  onFeedScrollToBottom: () => void;
  onOpenAuditFile: (file: WorkspaceFile) => void;
  onOpenLightbox: (img: LightboxImageState) => void;
  onCopyUserMessage: (m: Turn) => void;
  onEditUserMessage: (m: Turn) => void;
  onJumpToQuotedTurn: (token: InlineTokenPayload) => void;
  onCaptureReportSelection: (targetEl: HTMLElement | null, turnId?: string) => void;
  onShowSidebar: (target: string) => void;
  onOpenActivity: (opts?: { turnId?: string; step?: Step; branchId?: string }) => void;
  onOpenSource: (n: number, turnId?: number) => void;
  onOpenExport: (report: ResearchExport, turnId?: string) => void;
  onOpenFullscreen: (report: ResearchExport, roundId?: number) => void;
  onPromoteReport: (report: ResearchExport, turnId?: string) => void;
  onExcerptToNotes: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<void>;
  onOpenCrossReview: (target: CrossReviewTargetState) => void;
  onRetryQuestion: (question: string) => void;
  onFillFollowup: (q: string) => void;
  onEnsureSkills: () => void;
  onToggleDeepResearch: (next?: boolean) => void;
  onClearPlanMode: () => void;
  onPinLegacyTurn: (turnId?: number) => void;
  onStartNew: () => void;
  onSearchTickers: (query: string, signal?: AbortSignal) => Promise<MentionTickerItem[]>;
  run: (action: () => void | Promise<void>) => Promise<void>;
  children: React.ReactNode;
}

export function TerminalMessageList({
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
  record,
  railTurns,
  activeQuestion,
  away,
  feedRef,
  feedTouchStartYRef,
  handoffBetweenMetas,
  resolveAnswerSources,
  renderLookupAnswerBody,
  onJumpQuestion,
  onReleaseFeedAutoFollow,
  onFeedScroll,
  onFeedScrollToBottom,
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
}: TerminalMessageListProps) {
  return (
    <div className="fg-reader">
      <FinGPTTurnRail turns={railTurns} activeIndex={activeQuestion} onJump={onJumpQuestion} />
      <div
        className="fg-feed"
        ref={feedRef}
        onWheel={(e) => {
          if (e.deltaY < 0) onReleaseFeedAutoFollow();
        }}
        onTouchStart={(e) => {
          feedTouchStartYRef.current = e.touches?.[0]?.clientY ?? 0;
        }}
        onTouchMove={(e) => {
          const curY = e.touches?.[0]?.clientY;
          if (curY === undefined || curY > feedTouchStartYRef.current) onReleaseFeedAutoFollow();
        }}
        onScroll={(e) => onFeedScroll(e.currentTarget)}
      >
        {record ? (
          <FinGPTLookupFeed
            record={record}
            t={t}
            enabled={enabled}
            renderAnswerBody={renderLookupAnswerBody}
            onExport={onOpenExport}
            run={run}
          />
        ) : (
          <FinGPTMessageFeed
            t={t}
            sessionId={sessionId}
            sessionLoading={sessionLoading}
            m2Enabled={m2Enabled}
            sharedDesk={sharedDesk}
            agent={agent}
            running={running}
            enabled={enabled}
            pending={pending}
            pendingQuestion={pendingQuestion}
            pendingTurnImages={pendingTurnImages}
            pendingInlineTokens={pendingInlineTokens}
            pendingSteer={pendingSteer}
            pendingHandoff={pendingHandoff}
            latest={latest}
            currentQuestion={currentQuestion}
            draft={draft}
            refs={refs}
            inputFiles={inputFiles}
            allAuditFiles={allAuditFiles}
            localImagePreviews={localImagePreviews}
            copiedUserMsgId={copiedUserMsgId}
            crossReviewing={crossReviewing}
            promotingReport={promotingReport}
            deepResearch={deepResearch}
            researchAsOf={researchAsOf || ''}
            skillCatalog={skillCatalog}
            activeHarnessPicker={activeHarnessPicker}
            hasWorkspaceFiles={hasWorkspaceFiles}
            recordSessionId={undefined}
            handoffBetweenMetas={handoffBetweenMetas}
            resolveAnswerSources={resolveAnswerSources}
            onOpenAuditFile={onOpenAuditFile}
            onOpenLightbox={onOpenLightbox}
            onCopyUserMessage={onCopyUserMessage}
            onEditUserMessage={onEditUserMessage}
            onJumpToQuotedTurn={onJumpToQuotedTurn}
            onCaptureReportSelection={onCaptureReportSelection}
            onShowSidebar={onShowSidebar}
            onOpenActivity={onOpenActivity}
            onOpenSource={onOpenSource}
            onOpenExport={onOpenExport}
            onOpenFullscreen={onOpenFullscreen}
            onPromoteReport={onPromoteReport}
            onExcerptToNotes={onExcerptToNotes}
            onOpenCrossReview={onOpenCrossReview}
            onRetryQuestion={onRetryQuestion}
            onFillFollowup={onFillFollowup}
            onEnsureSkills={onEnsureSkills}
            onToggleDeepResearch={onToggleDeepResearch}
            onClearPlanMode={onClearPlanMode}
            onPinLegacyTurn={onPinLegacyTurn}
            onStartNew={onStartNew}
            onSearchTickers={onSearchTickers}
            run={run}
          >
            {children}
          </FinGPTMessageFeed>
        )}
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
        onClick={onFeedScrollToBottom}
      >
        <ShellIcon name="chevronDown" />
      </Button>
    </div>
  );
}
