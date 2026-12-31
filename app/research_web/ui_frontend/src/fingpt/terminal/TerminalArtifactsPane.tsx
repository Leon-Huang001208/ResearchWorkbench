import React from 'react';
import { FinGPTHistorySidebar } from '../../FinGPTHistorySidebar';
import { FinGPTResearchPanel } from '../../FinGPTResearchPanel';
import type { FileQuotePayload } from '../../FinGPTCodeViewer';
import type { ResearchPanelTabId, ResearchTurnActivity } from '../../fingpt-m2-types';
import { FinGPTLegacyDesk, FinGPTLegacyHistory } from '../FinGPTLegacyDesk';
import type {
  Answer,
  Note,
  ResearchRound,
  Source,
  Step,
  Study,
  TerminalModel,
  WorkspaceFile,
} from '../fingpt-types';
import type { RequestedActivityState, RequestedPanelFileState } from './terminal-helpers';

export interface TerminalHistoryPaneProps {
  m2Enabled: boolean;
  t: TerminalModel;
  sessionId?: string;
  historyQuery: string;
  historyFilter: string;
  activeCollapsed: boolean;
  onChangeQuery: (q: string) => void;
  onChangeFilter: (f: string) => void;
  onToggleActiveCollapsed: () => void;
  onStartNew: () => void;
  onSelectStudy: () => void;
  onManageStudy: (item: Study) => void;
}

export function TerminalHistoryPane({
  m2Enabled,
  t,
  sessionId,
  historyQuery,
  historyFilter,
  activeCollapsed,
  onChangeQuery,
  onChangeFilter,
  onToggleActiveCollapsed,
  onStartNew,
  onSelectStudy,
  onManageStudy,
}: TerminalHistoryPaneProps) {
  if (m2Enabled) {
    return (
      <FinGPTHistorySidebar
        history={t.history}
        loading={Boolean(t.historyLoading)}
        currentSessionId={sessionId}
        m2={t.m2}
        onStartNew={onStartNew}
        onSelectStudy={onSelectStudy}
        onRename={(id, nextTitle) => t.rename(id, nextTitle)}
        onTrash={(id) => t.trash(id)}
        onRefreshHistory={t.refreshHistory}
      />
    );
  }
  return (
    <FinGPTLegacyHistory
      studies={t.history}
      historyLoading={Boolean(t.historyLoading)}
      currentSessionId={sessionId}
      historyQuery={historyQuery}
      historyFilter={historyFilter}
      activeCollapsed={activeCollapsed}
      onChangeQuery={onChangeQuery}
      onChangeFilter={onChangeFilter}
      onToggleActiveCollapsed={onToggleActiveCollapsed}
      onStartNew={onStartNew}
      onSelectStudy={onSelectStudy}
      onManageStudy={onManageStudy}
    />
  );
}

export interface TerminalArtifactsPaneProps {
  m2Enabled: boolean;
  t: TerminalModel;
  sessionId?: string;
  record?: Answer;
  currentRound?: ResearchRound;
  sharedDesk: boolean;
  m2Tab: ResearchPanelTabId;
  onTabChange: (nextTab: ResearchPanelTabId) => void;
  onClose: () => void;
  agent: boolean;
  workspace: string;
  running: boolean;
  refs: Source[];
  sourceDetails: Map<number, string>;
  referenceGroups: Array<{ name: string; kind: string; items: Source[] }>;
  inputFiles: WorkspaceFile[];
  artifactFiles: WorkspaceFile[];
  workspaceFiles: WorkspaceFile[];
  fileItems: { url: string; name: string }[];
  notes: Note[];
  tasks: Step[];
  deskSteps: Step[];
  activityTurns: ResearchTurnActivity[];
  visibleNotes: number;
  hasWorkNotes: boolean;
  taskText: string;
  noteReport: string;
  showWriting: boolean;
  focus: number;
  pinned?: number;
  deskAway: boolean;
  deskScrollRef: React.RefObject<HTMLDivElement | null>;
  deskTouchStartYRef: React.MutableRefObject<number>;
  requestedPanelFile: RequestedPanelFileState | null;
  requestedActivity: RequestedActivityState | null;
  rerunningBranchId: string;
  canQuoteSend: boolean;
  onOpenMaterialModal: () => void;
  onExcerptToNotes?: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<void>;
  onRerunBranch?: (payload: { branchId: string; turnId?: string; instruction?: string; refreshSynthesis?: boolean }) => Promise<void>;
  onQuoteFromFile?: (payload: FileQuotePayload) => void;
  onOpenSource: (n: number, turnId?: number) => void;
  onSwitchWorkspace: (next: string) => void;
  onReleaseAutoFollow: () => void;
  onDeskScroll: (el: HTMLDivElement) => void;
  onScrollToBottom: () => void;
}

export function TerminalArtifactsPane({
  m2Enabled,
  t,
  sessionId,
  record,
  currentRound,
  sharedDesk,
  m2Tab,
  onTabChange,
  onClose,
  agent,
  workspace,
  running,
  refs,
  sourceDetails,
  referenceGroups,
  inputFiles,
  artifactFiles,
  workspaceFiles,
  fileItems,
  notes,
  tasks,
  deskSteps,
  activityTurns,
  visibleNotes,
  hasWorkNotes,
  taskText,
  noteReport,
  showWriting,
  focus,
  pinned,
  deskAway,
  deskScrollRef,
  deskTouchStartYRef,
  requestedPanelFile,
  requestedActivity,
  rerunningBranchId,
  canQuoteSend,
  onOpenMaterialModal,
  onExcerptToNotes,
  onRerunBranch,
  onQuoteFromFile,
  onOpenSource,
  onSwitchWorkspace,
  onReleaseAutoFollow,
  onDeskScroll,
  onScrollToBottom,
}: TerminalArtifactsPaneProps) {
  if (m2Enabled) {
    return (
      <FinGPTResearchPanel
        sessionId={sessionId}
        sessionKey={[sessionId, record?.sessionId, record?.question, currentRound?.id].join(':')}
        sharedDesk={sharedDesk}
        activeTab={m2Tab}
        onTabChange={onTabChange}
        onClose={onClose}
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
        userNotes={t.userNotes || { content: '', injectToContext: true, updatedAt: 0 }}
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
        onOpenMaterialModal={onOpenMaterialModal}
        onExcerptToNotes={onExcerptToNotes}
        onRerunBranch={onRerunBranch}
        rerunningBranchId={rerunningBranchId}
        onQuoteFromFile={onQuoteFromFile}
        canQuoteSend={canQuoteSend}
        onOpenSource={(n) => onOpenSource(n, pinned)}
        onLog={t.log}
      />
    );
  }
  return (
    <FinGPTLegacyDesk
      t={t}
      sessionId={sessionId}
      record={record}
      currentRound={currentRound}
      sharedDesk={sharedDesk}
      agent={agent}
      workspace={workspace}
      running={running}
      refs={refs}
      sourceDetails={sourceDetails}
      referenceGroups={referenceGroups}
      workspaceFiles={workspaceFiles}
      fileItems={fileItems}
      notes={notes}
      tasks={tasks}
      deskSteps={deskSteps}
      visibleNotes={visibleNotes}
      hasWorkNotes={hasWorkNotes}
      taskText={taskText}
      noteReport={noteReport}
      showWriting={showWriting}
      focus={focus}
      pinned={pinned}
      deskAway={deskAway}
      deskScrollRef={deskScrollRef}
      deskTouchStartYRef={deskTouchStartYRef}
      onClose={onClose}
      onSwitchWorkspace={onSwitchWorkspace}
      onReleaseAutoFollow={onReleaseAutoFollow}
      onDeskScroll={onDeskScroll}
      onScrollToBottom={onScrollToBottom}
      onOpenSource={onOpenSource}
    />
  );
}
