import { createPortal } from 'react-dom';
import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, StateView, notifyToast } from './components';
import {
  serializeComposerSegments,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from './FinGPTRichComposer';
import { ShellIcon } from './icons';
import { reportTitle, type ResearchExport } from './FinGPTExport';
import type { ResearchPanelTabId } from './fingpt-m2-types';
import type {
  Answer,
  DataResult,
  FormProps,
  FullReaderState,
  Note,
  ResearchRound,
  Source,
  Study,
  TurnMeta,
  WorkspaceFile,
} from './fingpt/fingpt-types';
import {
  errorText,
  groupedSources,
  researchModes,
  splitSources,
} from './fingpt/fingpt-helpers';
import { FinGPTMarkdown } from './fingpt/FinGPTMarkdown';
import { SessionHeading, stripLegacyCompareText } from './fingpt/FinGPTMessageRow';
import { FinGPTQuotePopover, FinGPTSelectionToolbar } from './fingpt/FinGPTQuotePopover';
import {
  buildActivityTurns,
  buildRailTurns,
  computeComposerPlaceholder,
  computeHandoffBetweenMetas,
  computePendingHandoff,
  computePendingPlanOrigin,
  resolveAnswerSourcesList,
  type RequestedActivityState,
  type RequestedPanelFileState,
} from './fingpt/terminal/terminal-helpers';
import { useTerminalAttachments } from './fingpt/terminal/useTerminalAttachments';
import { useTerminalAutocomplete } from './fingpt/terminal/useTerminalAutocomplete';
import { useTerminalHarnessActions } from './fingpt/terminal/useTerminalHarnessActions';
import { useTerminalLifecycle } from './fingpt/terminal/useTerminalLifecycle';
import { useTerminalMemoryRecall } from './fingpt/terminal/useTerminalMemoryRecall';
import { useTerminalQueueAndCompare } from './fingpt/terminal/useTerminalQueueAndCompare';
import { useTerminalScroll } from './fingpt/terminal/useTerminalScroll';
import { useTerminalSelectionQuotes } from './fingpt/terminal/useTerminalSelectionQuotes';
import { useTerminalSubmit } from './fingpt/terminal/useTerminalSubmit';
import { TerminalArtifactsPane, TerminalHistoryPane } from './fingpt/terminal/TerminalArtifactsPane';
import { TerminalComposer } from './fingpt/terminal/TerminalComposer';
import { TerminalMessageList } from './fingpt/terminal/TerminalMessageList';
import { TerminalModals } from './fingpt/terminal/TerminalModals';
import { subscribeSelectToAsk } from './vibe/selectToAskBus';

const LazyAgentWarRoomPanel = lazy(() =>
  import('./vibe/AgentWarRoomPanel').then((m) => ({ default: m.AgentWarRoomPanel })),
);

function isWarRoomHash(): boolean {
  if (typeof window === 'undefined') return false;
  const hash = String(window.location?.hash || '');
  const qIdx = hash.indexOf('?');
  if (qIdx < 0) return false;
  return new URLSearchParams(hash.slice(qIdx + 1)).get('mode') === 'warroom';
}

export type { FormProps, TerminalModel } from './fingpt/fingpt-types';

export function FinGPTTerminal(p: FormProps) {
  const t = p.terminal;
  const addMenu = useRef<HTMLDivElement>(null);
  const menuId = React.useId();
  const [composerSegments, setComposerSegments] = useState<ComposerSegment[]>(() =>
    p.draft && p.draft.trim() ? [{ kind: 'text', text: p.draft }] : [],
  );
  const serializedComposer = serializeComposerSegments(composerSegments);
  const draft = serializedComposer.plainText;
  const lastSyncedDraftRef = useRef<string>(p.draft);
  const lastDraftSessionIdRef = useRef<string | undefined>(p.sessionId);
  const syncDraftToHost = (nextPlainText: string) => {
    const normalizedDraft = nextPlainText.trim() ? nextPlainText : '';
    lastSyncedDraftRef.current = normalizedDraft;
    t.setDraft(normalizedDraft);
  };
  const setPlainDraft = (nextText: string) => {
    const cleanText = nextText && nextText.trim() ? nextText : '';
    lastSyncedDraftRef.current = cleanText;
    setComposerSegments(cleanText ? [{ kind: 'text', text: cleanText }] : []);
  };

  const [panel, setPanel] = useState('');
  const [localDesk, setWorkspace] = useState('refs');
  const [m2Tab, setM2Tab] = useState<ResearchPanelTabId>('sources');
  const [materialModalOpen, setMaterialModalOpen] = useState(false);
  const [auditPreviewFile, setAuditPreviewFile] = useState<WorkspaceFile | null>(null);
  const [requestedPanelFile, setRequestedPanelFile] = useState<RequestedPanelFileState | null>(null);
  const [requestedActivity, setRequestedActivity] = useState<RequestedActivityState | null>(null);
  const [asOfError, setAsOfError] = useState('');
  const [deepResearchOverride, setDeepResearchOverride] = useState<boolean | null>(null);
  const [planMode, setPlanMode] = useState(false);
  const [pending, setPending] = useState('');
  const [selected, setSelected] = useState<Study>();
  const [title, setTitle] = useState('');
  const [pinned, setPinned] = useState<number>();
  const [record, setRecord] = useState<Answer>();
  const [output, setOutput] = useState<DataResult>();
  const [problem, setProblem] = useState('');
  const [loading, setLoading] = useState(false);
  const [local, setLocal] = useState(false);
  const [hideDesk, setHideDesk] = useState(false);
  const localDrawer = useState(false);
  const [side, setSide] = p.historyDrawer ?? localDrawer;
  const [historyQuery, setHistoryQuery] = useState('');
  const [historyFilter, setHistoryFilter] = useState('all');
  const [activeCollapsed, setActiveCollapsed] = useState(false);
  const [focus, setFocus] = useState(0);
  const [full, setFull] = useState<FullReaderState>();
  const [readerSourcesOpen, setReaderSourcesOpen] = useState(false);
  const [readerActiveSource, setReaderActiveSource] = useState<number | null>(null);
  const [readerLocateToken, setReaderLocateToken] = useState(0);
  const [downloadReport, setDownloadReport] = useState<ResearchExport>();
  const [downloadTurnId, setDownloadTurnId] = useState<string | undefined>();
  const [saving, setSaving] = useState('');
  const [exportError, setExportError] = useState('');
  const [promotingReport, setPromotingReport] = useState(false);

  const mainContainerRef = useRef<HTMLDivElement>(null);
  const composerAnchorRef = useRef<HTMLDivElement>(null);
  const terminal = useRef<HTMLDivElement>(null);
  const composerRef = useRef<FinGPTRichComposerHandle>(null);
  const attach = useRef<HTMLInputElement>(null);
  const request = useRef<AbortController | null>(null);
  const m2ApiRef = useRef(t.m2);
  m2ApiRef.current = t.m2;

  const workspace = t.openReferences ? (p.workNotesOpen ? 'notes' : 'refs') : localDesk;
  const m2Enabled = Boolean(p.harnessesAllowed || t.sessionFamily === 'external_harness' || t.m2);
  const propDeepResearch = p.researchDepth === 'agent' || p.researchDepth === 'deep';
  const deepResearch = deepResearchOverride !== null ? deepResearchOverride : propDeepResearch;

  useEffect(() => {
    setDeepResearchOverride(null);
    setRequestedPanelFile(null);
  }, [p.researchDepth, p.sessionId]);
  useEffect(() => {
    setPlanMode(false);
  }, [p.sessionId]);
  useEffect(() => {
    setSelected(undefined);
    setRecord(undefined);
  }, [p.accountNamespace]);

  const [warRoomMode, setWarRoomMode] = useState<boolean>(() => isWarRoomHash());

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onHash = () => setWarRoomMode(isWarRoomHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const enterWarRoom = useCallback(() => {
    setWarRoomMode(true);
    if (typeof window !== 'undefined' && !isWarRoomHash()) {
      window.location.hash = '#/fingpt?mode=warroom';
    }
  }, []);

  const exitWarRoom = useCallback(() => {
    setWarRoomMode(false);
    if (typeof window !== 'undefined' && isWarRoomHash()) {
      window.location.hash = '#/fingpt?view=ask';
    }
  }, []);

  useEffect(() => {
    return subscribeSelectToAsk(
      (detail) => {
        setWarRoomMode(false);
        setPlainDraft(detail.prompt);
        syncDraftToHost(detail.prompt);
        composerRef.current?.focus();
      },
      { consumePending: true },
    );
  }, []);

  const mode = researchModes.find((x) => x.value === p.researchDepth) || researchModes[0];
  const sessionLoading = Boolean((p.sessionId || t.loading) && (p.loading || t.loading));
  const home =
    !record &&
    !pending &&
    !t.messages.length &&
    !t.running &&
    !t.steps.length &&
    !t.runError &&
    !t.errorReading &&
    t.status !== 'cancelled' &&
    !sessionLoading;
  const currentRound = t.messages.find((m) => m.turn && m.turn.id === pinned)?.turn || t.desk;
  const refs =
    record?.sources ||
    (pinned
      ? currentRound?.sources
      : m2Enabled && t.sources.length
        ? t.sources
        : currentRound?.sources?.length
          ? currentRound.sources
          : t.sources) ||
    t.sources;
  const agent = (record?.mode || currentRound?.mode || t.lastMode || mode.value) === 'agent';
  const deskSteps =
    record?.steps ||
    (pinned ? currentRound?.steps : currentRound?.steps?.length ? currentRound.steps : t.steps) ||
    t.steps;
  const activityTurns = buildActivityTurns(record, t.messages);
  const grouped = agent || (record?.mode || currentRound?.mode || mode.value) === 'deep';
  const readMode = record?.mode || mode.value;
  const notes: Note[] = record?.notes || currentRound?.notes || t.notes.map((body, i) => ({ title: '研究笔记 ' + (i + 1), body }));
  const sharedDesk = !!t.openReferences;
  const workspaceFiles = record ? [] : t.workspaceFiles || [];
  const inputFiles = record ? [] : t.inputFiles || [];
  const artifactFiles = record ? [] : t.artifactFiles || [];
  const allAuditFiles = [...artifactFiles, ...inputFiles, ...workspaceFiles];
  const activeInputs = inputFiles.filter((f) => f.includedInTurn !== false);
  const hasM2Artifacts = Boolean(
    requestedPanelFile ||
      refs.length ||
      notes.length ||
      workspaceFiles.length ||
      inputFiles.length ||
      artifactFiles.length ||
      t.aiNotes?.length ||
      t.todoProgress?.items?.length ||
      t.aiNoteGroups?.length ||
      t.userNotes?.content?.trim() ||
      currentRound?.plan?.length ||
      t.plan.length ||
      grouped ||
      record,
  );
  const running = record ? false : t.running || !!pending;
  const enabled = !pending && !p.busy && !t.running && !p.loading && !loading;
  const canSteer = Boolean(t.sessionFamily === 'external_harness' && p.sessionId && (running || t.canStop || p.busy));
  const currentQuestion =
    record?.question ||
    pending ||
    t.messages.find((m) => m.role === 'user' && m.turn && m.turn.id === pinned)?.text ||
    t.messages.filter((m) => m.role === 'user').at(-1)?.text ||
    p.sessionTitle ||
    '研究';
  const fileItems = record ? [] : t.files;
  const latest = t.messages.filter((m) => m.role === 'user').at(-1);
  const pendingQuestion = running && (!latest || (pending && latest.text !== pending));
  const railTurns = buildRailTurns(record, t.messages, Boolean(pendingQuestion), currentQuestion);
  const tasks = record ? [] : currentRound?.plan || t.plan;
  const visibleNotes = notes.length + tasks.length;
  const noteReport = record?.answer ?? currentRound?.answer ?? t.report;
  const showWriting = !record && t.running && currentRound === t.desk;
  const taskText = tasks.map((s) => '- [' + (s.status === 'completed' ? 'x' : ' ') + '] ' + s.title).join('\n');

  const failed = (err: unknown) => {
    t.log('action_failed');
    setProblem(errorText(err));
  };
  async function run(action: () => void | Promise<void>) {
    try {
      setProblem('');
      await action();
    } catch (err) {
      failed(err);
    }
  }
  const openPanel = (name: string) => {
    setPanel(name);
    setProblem('');
    setFocus(0);
  };
  function dismiss() {
    request.current?.abort();
    request.current = null;
    setLoading(false);
    setPanel('');
    if (!record?.local) setOutput(undefined);
    setProblem('');
    setFocus(0);
  }
  async function fetchFor(name: string, task: (signal: AbortSignal) => Promise<void>) {
    request.current?.abort();
    const abort = new AbortController();
    request.current = abort;
    setLoading(true);
    openPanel(name);
    try {
      await task(abort.signal);
    } catch (err) {
      if (!abort.signal.aborted) failed(err);
    } finally {
      if (request.current === abort) setLoading(false);
    }
  }
  function fill(text: string, append = false) {
    const next = append && draft.trim() && draft.trim() !== text ? draft.trim() + '\n\n' + text : text;
    setPlainDraft(next);
    syncDraftToHost(next);
    requestAnimationFrame(() => {
      composerRef.current?.focus();
    });
  }
  async function handleExcerptToNotes(payload: { text: string; sourceLabel?: string; sourceId?: string }) {
    if (!t.m2 || !p.sessionId) return;
    await t.m2.excerptToNotes(payload);
    notifyToast('已摘录到我的研究笔记');
  }
  const openExport = (report: ResearchExport, turnId?: string) => {
    setExportError('');
    setDownloadTurnId(turnId);
    setDownloadReport(report);
  };
  const closeFullReader = () => {
    setFull(undefined);
    setReaderSourcesOpen(false);
    setReaderActiveSource(null);
  };
  const openReaderSource = (n: number) => {
    setReaderSourcesOpen(true);
    setReaderActiveSource(n);
    setReaderLocateToken((prev) => prev + 1);
  };
  function resolveAnswerSources(roundSources?: Source[]): Source[] {
    return resolveAnswerSourcesList(refs, m2Enabled, roundSources);
  }

  // Forward-declared refs for acyclic hook wiring
  const submitRef = useRef<
    (overrideQuestion?: string, overrideSegments?: ComposerSegment[], submitOpts?: { preserveComposer?: boolean }) => void
  >(() => {});
  const submitSteerRef = useRef<
    (instructionText?: string, overrideSegments?: ComposerSegment[]) => Promise<boolean>
  >(async () => false);
  const clearCompareOnDeepRef = useRef<() => void>(() => {});

  const toggleDeepResearch = (next?: boolean) => {
    const target = typeof next === 'boolean' ? next : !deepResearch;
    setLocal(false);
    if (target) {
      setPlanMode(false);
      clearCompareOnDeepRef.current();
    }
    setDeepResearchOverride(target);
    p.onResearchDepthChange?.(target ? 'agent' : 'quick');
  };

  // 1. Attachments, drag/drop, paste & image previews
  const att = useTerminalAttachments({
    sessionId: p.sessionId,
    m2Enabled,
    enabled,
    local,
    messages: t.messages,
    activeInputs,
    attachments: p.attachments,
    upload: t.upload,
    run,
    setComposerSegments,
  });

  // 2. External harness M3 actions (SSE reconnect, resume, cross-review, chapter rerun, steer)
  const {
    steering,
    pendingSteer,
    resuming,
    crossReviewTarget,
    setCrossReviewTarget,
    crossReviewing,
    crossReviewError,
    setCrossReviewError,
    rerunningBranchId,
    submitResume,
    submitCrossReview,
    submitRerunBranch,
    submitSteer,
  } = useTerminalHarnessActions({
    sessionId: p.sessionId,
    sessionFamily: t.sessionFamily,
    running,
    terminalRunning: t.running,
    canSteer,
    readMode,
    deepResearch,
    researchAsOf: p.researchAsOf,
    activePicker: p.harnessPickerData?.active,
    m3: t.m3,
    reopen: t.reopen,
    composerSegments,
    serializedComposer,
    draft,
    composerImageInputs: att.composerImageInputs,
    imageAttachments: att.imageAttachments,
    localImagePreviews: att.localImagePreviews,
    setComposerSegments,
    syncDraftToHost,
    setPendingSentImagePaths: att.setPendingSentImagePaths,
    setProblem,
    setAsOfError,
    failed,
  });
  submitSteerRef.current = submitSteer;

  // 3. Compare mode, follow-up queue & multi-agent collaboration picker
  const qc = useTerminalQueueAndCompare({
    sessionId: p.sessionId,
    m2Enabled,
    local,
    deepResearch,
    running,
    enabled,
    canSteer,
    steering,
    resuming,
    canStop: t.canStop,
    status: t.status,
    runError: t.runError,
    errorReading: t.errorReading,
    harnessPickerData: p.harnessPickerData,
    m2ApiRef,
    composerRef,
    composerSegments,
    referencedTickers: serializedComposer.referencedTickers,
    setComposerSegments,
    syncDraftToHost,
    setAsOfError,
    setPlanMode,
    toggleDeepResearch,
    cancel: t.cancel,
    run,
    submitRef,
    submitSteerRef,
  });
  clearCompareOnDeepRef.current = () => {
    qc.setCompareMode(false);
    qc.setCompareTickers([]);
  };

  function startNew() {
    setPinned(undefined);
    setLocal(false);
    setAsOfError('');
    setPlanMode(false);
    qc.setCompareMode(false);
    dismiss();
    setRecord(undefined);
    setPending('');
    setSide(false);
    void run(async () => {
      await t.reset();
      lastSyncedDraftRef.current = '';
      setComposerSegments([]);
    });
  }

  // 4. Memory recall
  const mem = useTerminalMemoryRecall({
    m2Enabled,
    local,
    sessionId: p.sessionId,
    m2ApiRef,
    referencedTickers: serializedComposer.referencedTickers,
    referencedMaterials: serializedComposer.referencedMaterials,
    setComposerSegments,
  });

  // 5. Autocomplete (mentions, skills, slash commands, asOf)
  const ac = useTerminalAutocomplete({
    sessionId: p.sessionId,
    m2Enabled,
    local,
    planMode,
    setPlanMode,
    deepResearch,
    toggleDeepResearch,
    compareMode: qc.compareMode,
    toggleCompareMode: qc.toggleCompareMode,
    setCompareTickers: qc.setCompareTickers,
    mountedCapabilities: t.mountedCapabilities,
    workspaceFiles: t.workspaceFiles,
    m2ApiRef,
    composerRef,
    composerAnchorRef,
    attachRef: attach,
    composerSegments,
    selectedSkills: serializedComposer.selectedSkills,
    setComposerSegments,
    syncDraftToHost,
    asOfError,
    setAsOfError,
    onResearchAsOfChange: p.onResearchAsOfChange,
    onPruneAttachedMemories: (nextMemIds) =>
      mem.setAttachedMemories((prev) => prev.filter((m) => nextMemIds.has(m.id))),
    setCollabPickerOpen: qc.setCollabPickerOpen,
    setMaterialModalOpen,
    openExportLatest: () => {
      const latestAns =
        record?.answer || currentRound?.answer || t.messages.filter((m) => m.role === 'assistant' && m.text).at(-1)?.text || '';
      if (!latestAns) {
        notifyToast('当前会话暂无可导出的报告');
        return;
      }
      openExport(
        {
          markdown: latestAns,
          question: currentQuestion,
          sources: resolveAnswerSources(currentRound?.sources),
          model: record ? '本地检索' : t.model,
        },
        currentRound?.turnId,
      );
    },
    startNew,
    run,
  });

  // 6. Scroll, auto-follow & turn rail tracking
  const scroll = useTerminalScroll({
    home,
    running,
    workspace,
    focus,
    setFocus,
    railTurnsCount: railTurns.length,
    messagesProp: p.messages,
    stepsLength: t.steps.length,
    deskAnswerLength: t.desk?.answer.length,
    record,
    refsLength: refs.length,
    notesLength: notes.length,
  });

  // 7. Report selection toolbar, inline quote editor & file quoting
  const sq = useTerminalSelectionQuotes({
    m2Enabled,
    enabled,
    local,
    sessionId: p.sessionId,
    researchSpaceOpen: p.researchSpaceOpen,
    openReferences: t.openReferences,
    allAuditFiles,
    feedRef: scroll.feed,
    mainContainerRef,
    composerRef,
    composerSegments,
    setComposerSegments,
    syncDraftToHost,
    setM2Tab,
    setRequestedPanelFile,
    setHideDesk,
    setWorkspace,
    submitRef,
  });

  // 8. Turn submission orchestration
  const { submit } = useTerminalSubmit({
    t,
    sessionId: p.sessionId,
    researchAsOf: p.researchAsOf,
    m2Enabled,
    enabled,
    local,
    deepResearch,
    planMode,
    setPlanMode,
    compareMode: qc.compareMode,
    setCompareMode: qc.setCompareMode,
    compareTickers: qc.compareTickers,
    setCompareTickers: qc.setCompareTickers,
    compareWindow: qc.compareWindow,
    compareStartDate: qc.compareStartDate,
    compareEndDate: qc.compareEndDate,
    pinnedSkillIds: ac.pinnedSkillIds,
    collabEnabled: qc.collabEnabled,
    collabWorkers: qc.collabWorkers,
    composerSegments,
    setComposerSegments,
    syncDraftToHost,
    composerImageInputs: att.composerImageInputs,
    imageAttachments: att.imageAttachments,
    hasUploadedImages: att.hasUploadedImages,
    localImagePreviews: att.localImagePreviews,
    attachedMemories: mem.attachedMemories,
    clearMemoriesAfterSubmit: mem.clearAfterSubmit,
    asOfError,
    setAsOfError,
    setPending,
    setHideDesk,
    setWorkspace,
    setPinned,
    setOutput,
    setPanel,
    setRecord,
    setAway: scroll.setAway,
    followRef: scroll.follow,
    setPendingSentImagePaths: att.setPendingSentImagePaths,
    setPendingTurnImages: att.setPendingTurnImages,
    setPendingInlineTokens: att.setPendingInlineTokens,
    fetchFor,
    run,
  });
  submitRef.current = submit;

  // 9. Responsive layout, inbound prefill, dock inset, focus tracking, export & message actions
  const lifecycle = useTerminalLifecycle({
    p,
    t,
    m2Enabled,
    enabled,
    panel,
    workspace,
    hideDesk,
    pinned,
    m2Tab,
    focus,
    setFocus,
    setPinned,
    setLocal,
    setRecord,
    setHideDesk,
    setWorkspace,
    setM2Tab,
    setSide,
    setPanel,
    setPlanMode,
    setComposerSegments,
    syncDraftToHost,
    setPlainDraft,
    lastSyncedDraftRef,
    lastDraftSessionIdRef,
    terminalRef: terminal,
    addMenuRef: addMenu,
    composerRef,
    requestRef: request,
    followRef: scroll.follow,
    sharedDesk,
    setRequestedPanelFile,
    setRequestedActivity,
    dismiss,
    toggleCompareMode: qc.toggleCompareMode,
    handleAsOfPick: ac.handleAsOfPick,
    setFull,
    downloadReport,
    setDownloadReport,
    saving,
    setSaving,
    setExportError,
  });

  // Outside-click & Escape dismiss for popovers
  useEffect(() => {
    if (!ac.acMode && !ac.asOfPickerOpen && !qc.collabPickerOpen && !sq.selectionBar && !sq.quoteEditor) return;
    const onDown = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null;
      if (composerAnchorRef.current && target && !composerAnchorRef.current.contains(target)) {
        ac.setAcMode(null);
        ac.setAsOfPickerOpen(false);
        qc.setCollabPickerOpen(false);
      }
      if (sq.selectionBar && target && !target.closest?.('[data-selection-toolbar="true"]')) {
        sq.setSelectionBar(null);
      }
      if (sq.quoteEditor && target && !target.closest?.('[data-quote-popover="true"]') && !target.closest?.('[data-quote-edit]')) {
        sq.setQuoteEditor(null);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        ac.setAcMode(null);
        ac.setAsOfPickerOpen(false);
        qc.setCollabPickerOpen(false);
        sq.setSelectionBar(null);
        sq.setQuoteEditor(null);
      }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey, true);
    };
  }, [ac.acMode, ac.asOfPickerOpen, qc.collabPickerOpen, sq.selectionBar, sq.quoteEditor]);

  // Promote directly to Report Studio with .chart.json & .xlsx attachments
  async function promoteToReportStudio(report: ResearchExport, turnId?: string) {
    if (promotingReport) return;
    const body = (report.markdown || '').trim();
    if (!body) {
      notifyToast('当前回答暂无可转为报告的正文内容', { tone: 'warning' });
      return;
    }
    setPromotingReport(true);
    try {
      const title = reportTitle(report);
      const sourceRunId = p.sessionId || turnId || `fingpt-${Date.now()}`;
      const fingerprintSeed = `${sourceRunId}:${turnId || 'latest'}:${body.length}:${body.slice(0, 80)}`;
      let h = 2166136261;
      for (let idx = 0; idx < fingerprintSeed.length; idx += 1) {
        h ^= fingerprintSeed.charCodeAt(idx);
        h = Math.imul(h, 16777619);
      }
      const requestId = `fingpt-promote-${(h >>> 0).toString(16)}`;

      const seenAttach = new Set<string>();
      const attachments = allAuditFiles
        .filter((f) => {
          const lower = (f.name || f.path || '').toLowerCase();
          return Boolean(f.path) && (lower.endsWith('.chart.json') || lower.endsWith('.xlsx'));
        })
        .filter((f) => {
          const key = f.path || f.name;
          if (seenAttach.has(key)) return false;
          seenAttach.add(key);
          return true;
        })
        .slice(0, 16)
        .map((f) => ({
          filename: f.name || f.path.split('/').pop() || 'artifact',
          kind: /\.chart\.json$/i.test(f.name || f.path) ? 'chart_json' : 'excel',
          source_rel_path: f.path,
          title: f.title || f.name,
        }));

      const citations = (report.sources || []).slice(0, 48).map((rawSrc, idx) => {
        const s = rawSrc as Source & { sourceKind?: string; accessedAt?: string; datasetId?: string };
        return {
          source_kind: s.sourceKind === 'datahub' ? 'observation' : 'fingpt_session',
          source_id: String(s.id || `S${idx + 1}`),
          source_version: String(s.asof || turnId || 'v1'),
          source_label: String(s.title || s.provider || `来源 ${idx + 1}`).slice(0, 200),
          captured_at: String(s.asof || s.accessedAt || ''),
          target_kind: 'report_level' as const,
        };
      });

      const evidence_refs = (report.sources || []).slice(0, 48).map((rawSrc, idx) => {
        const s = rawSrc as Source & { sourceKind?: string; accessedAt?: string; datasetId?: string };
        const isDatahub = s.sourceKind === 'datahub';
        return {
          evidence_id: String(s.id || `ev_${idx + 1}`),
          origin_kind: isDatahub ? 'datahub_capture' : 'dossier_attachment',
          source_kind: isDatahub ? 'datahub' : 'fingpt_session',
          source_ref: String(s.url || s.datasetId || s.id || ''),
          capture_ref: isDatahub ? String(s.datasetId || `capture:${s.id || idx + 1}`) : '',
          as_of: String(s.asof || ''),
          label: String(s.title || s.provider || '').slice(0, 200),
          as_knowledge_original: false,
        };
      });

      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'X-Research-User-Action': '?1',
        'Idempotency-Key': requestId,
      };
      const pageUser = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
      if (pageUser) headers['X-RWB-Page-User'] = pageUser;

      const resp = await fetch('/api/research/report-runs/handoffs/drafts', {
        method: 'POST',
        credentials: 'same-origin',
        headers,
        body: JSON.stringify({
          source_kind:'fingpt_session',
          source_run_id: sourceRunId,
          source_version: turnId || 'v1',
          source_title: title,
          source_route: p.sessionId ? `#/fingpt?session=${encodeURIComponent(p.sessionId)}` : '#/fingpt',
          request_id: requestId,
          title,
          summary: body.slice(0, 360),
          markdown: body,
          data_as_of: t.mountedCapabilities?.asOf || '',
          citations,
          evidence_refs,
          attachments,
          auto_attach_session_artifacts: Boolean(p.sessionId),
        }),
      });
      if (!resp.ok) {
        const rawErr = await resp.json().catch(() => null);
        const errBody = (rawErr && typeof rawErr === 'object' ? rawErr : {}) as {
          error?: string | { code?: string; message?: string };
          message?: string;
          detail?: string;
        };
        const errCode =
          typeof errBody.error === 'string'
            ? errBody.error
            : errBody.error?.code || (typeof errBody.detail === 'string' ? errBody.detail : '');
        const errMsg =
          typeof errBody.error === 'object' && errBody.error?.message
            ? errBody.error.message
            : errBody.message || (typeof errBody.detail === 'string' ? errBody.detail : '');
        const friendly =
          errCode === 'primary_administrator_required'
            ? '仅主账号管理员可执行「转为报告」操作'
            : errCode === 'explicit_user_action_required'
              ? '需要明确用户操作确认后才能转为报告'
              : errCode === 'handoff_identity_required'
                ? '当前会话缺少主账号身份上下文，请刷新页面后重试'
                : errMsg || `转为报告失败（HTTP ${resp.status}）`;
        throw new Error(friendly);
      }
      const saved = (await resp.json()) as {
        workflow_id?: string;
        run_id?: string;
        draft_id?: string;
        studio_url?: string;
        editor_url?: string;
        attached_artifacts?: Array<{ filename?: string }>;
      };
      const wfId = String(saved.workflow_id || '');
      const runId = String(saved.run_id || saved.draft_id || '');
      const targetRoute =
        saved.studio_url ||
        (wfId && runId
          ? `#/reports/${encodeURIComponent(wfId)}?tab=production&view=edit&run=${encodeURIComponent(runId)}`
          : saved.editor_url || '#/reports');
      const attCount = (saved.attached_artifacts || []).length;
      notifyToast(
        attCount > 0
          ? `已一键转为报告草稿（保留 ${attCount} 份图表/Excel 附件），正在进入报告工作室`
          : '已一键转为报告草稿，正在进入报告工作室',
        { tone: 'success' },
      );
      setFull(undefined);
      if (typeof window !== 'undefined' && targetRoute) {
        window.location.hash = targetRoute;
      }
    } catch (err) {
      t.log('fingpt_promote_report_failed');
      notifyToast(errorText(err), { tone: 'error' });
    } finally {
      setPromotingReport(false);
    }
  }

  const deskOpen =
    !sharedDesk &&
    !home &&
    !hideDesk &&
    !lifecycle.narrow &&
    (m2Enabled ? hasM2Artifacts : !!(refs.length || notes.length || workspaceFiles.length || grouped || record));
  const modelValue = local ? 'local' : p.model;
  const modelGroups = new Map<string, typeof p.modelOptions>();
  for (const option of p.modelOptions) {
    const group = option.group || '';
    if (!modelGroups.has(group)) modelGroups.set(group, []);
    modelGroups.get(group)?.push(option);
  }
  const readyExternalProviders = (p.harnessPickerData?.providers || []).filter((prov) => prov.available && !prov.disabled);
  const noExternalHarnessReady = Boolean(!local && !p.loading && !t.running && p.harnessesAllowed && readyExternalProviders.length === 0);
  const hasInlineAsOfToken = composerSegments.some((seg) => seg.kind === 'asof');
  const hasSendableInput = Boolean(
    (serializedComposer.hasContent || att.hasUploadedImages || (qc.compareMode && qc.activeCompareTickers.length >= 2)) && !asOfError,
  );
  const canResumeInterrupted = Boolean(
    !running &&
      !t.canStop &&
      !local &&
      t.sessionFamily === 'external_harness' &&
      p.sessionId &&
      (t.status === 'cancelled' || t.status === 'failed' || Boolean(t.runError)),
  );
  const handoffBetweenMetas = (prevMeta?: TurnMeta, nextMeta?: TurnMeta) =>
    computeHandoffBetweenMetas(p.harnessPickerData?.providers, prevMeta, nextMeta);
  const pendingHandoff = computePendingHandoff({
    running,
    local,
    sessionFamily: t.sessionFamily,
    sessionId: p.sessionId,
    harnessPickerData: p.harnessPickerData,
    turns: t.turns,
  });
  const pendingPlanOrigin = useMemo(() => computePendingPlanOrigin(running, t.messages), [running, t.messages]);
  const composerPlaceholder = computeComposerPlaceholder({
    canSteer,
    local,
    compareMode: qc.compareMode,
    pendingPlanOrigin,
  });

  const history = (
    <TerminalHistoryPane
      m2Enabled={m2Enabled}
      t={t}
      sessionId={p.sessionId}
      historyQuery={historyQuery}
      historyFilter={historyFilter}
      activeCollapsed={activeCollapsed}
      onChangeQuery={setHistoryQuery}
      onChangeFilter={setHistoryFilter}
      onToggleActiveCollapsed={() => setActiveCollapsed((prev) => !prev)}
      onStartNew={startNew}
      onSelectStudy={() => {
        setRecord(undefined);
        setSide(false);
      }}
      onManageStudy={(item) => {
        setSelected(item);
        setTitle(item.title);
        setSide(false);
        openPanel('manage');
      }}
    />
  );

  const composer = (
    <TerminalComposer
      p={p}
      t={t}
      composerAnchorRef={composerAnchorRef}
      composerRef={composerRef}
      addMenuRef={addMenu}
      attachRef={attach}
      menuId={menuId}
      home={home}
      m2Enabled={m2Enabled}
      local={local}
      setLocal={setLocal}
      enabled={enabled}
      pending={pending}
      noExternalHarnessReady={noExternalHarnessReady}
      asOfError={asOfError}
      setAsOfError={setAsOfError}
      composerSegments={composerSegments}
      composerPlaceholder={composerPlaceholder}
      hasInlineAsOfToken={hasInlineAsOfToken}
      deepResearch={deepResearch}
      planMode={planMode}
      setPlanMode={setPlanMode}
      modelValue={modelValue}
      modelGroups={modelGroups}
      canSteer={canSteer}
      hasSendableInput={hasSendableInput}
      steering={steering}
      canResumeInterrupted={canResumeInterrupted}
      resuming={resuming}
      pendingHandoff={pendingHandoff}
      panel={panel}
      problem={problem}
      att={att}
      qc={qc}
      mem={mem}
      ac={ac}
      sq={sq}
      onOpenMaterialModal={() => setMaterialModalOpen(true)}
      onShowSidebar={lifecycle.showSidebar}
      onSubmit={() => submit()}
      onSubmitResume={() =>
        void submitResume(
          p.harnessPickerData?.active
            ? {
                harnessId: p.harnessPickerData.active.harnessId,
                model: p.harnessPickerData.active.modelId || undefined,
                reasoningEffort: p.harnessPickerData.active.reasoningEffort || undefined,
              }
            : undefined,
        )
      }
      onToggleDeepResearch={(next) => toggleDeepResearch(next)}
      run={run}
    />
  );

  const hasWorkspaceFiles = Boolean(allAuditFiles.length || fileItems.length);
  const sourceDetails = splitSources(record?.answer || currentRound?.answer || '', refs, hasWorkspaceFiles).details;
  const referenceGroups = groupedSources(refs, deskSteps, agent, currentQuestion);
  const hasWorkNotes = visibleNotes > 0;

  const desk = (
    <TerminalArtifactsPane
      m2Enabled={m2Enabled}
      t={t}
      sessionId={p.sessionId}
      record={record}
      currentRound={currentRound}
      sharedDesk={sharedDesk}
      m2Tab={m2Tab}
      onTabChange={(nextTab) => {
        setM2Tab(nextTab);
        setFocus(0);
      }}
      onClose={() => {
        setHideDesk(true);
        dismiss();
      }}
      agent={agent}
      workspace={workspace}
      running={running}
      refs={refs}
      sourceDetails={sourceDetails}
      referenceGroups={referenceGroups}
      inputFiles={inputFiles}
      artifactFiles={artifactFiles}
      workspaceFiles={workspaceFiles}
      fileItems={fileItems}
      notes={notes}
      tasks={tasks}
      deskSteps={deskSteps}
      activityTurns={activityTurns}
      visibleNotes={visibleNotes}
      hasWorkNotes={hasWorkNotes}
      taskText={taskText}
      noteReport={noteReport}
      showWriting={showWriting}
      focus={focus}
      pinned={pinned}
      deskAway={scroll.deskAway}
      deskScrollRef={scroll.deskScroll}
      deskTouchStartYRef={scroll.deskTouchStartY}
      requestedPanelFile={requestedPanelFile}
      requestedActivity={requestedActivity}
      rerunningBranchId={rerunningBranchId}
      canQuoteSend={Boolean(enabled && !local)}
      onOpenMaterialModal={() => setMaterialModalOpen(true)}
      onExcerptToNotes={t.m2 && p.sessionId ? handleExcerptToNotes : undefined}
      onRerunBranch={t.sessionFamily === 'external_harness' && p.sessionId ? submitRerunBranch : undefined}
      onQuoteFromFile={m2Enabled ? sq.handleQuoteFromFile : undefined}
      onOpenSource={lifecycle.source}
      onSwitchWorkspace={(next) => {
        setFocus(0);
        setWorkspace(next);
        scroll.notesScroll.current = false;
      }}
      onReleaseAutoFollow={scroll.releaseDeskAutoFollow}
      onDeskScroll={scroll.handleDeskScroll}
      onScrollToBottom={scroll.handleDeskScrollToBottom}
    />
  );

  const exitLookup = (q = '') => {
    setRecord(undefined);
    setOutput(undefined);
    dismiss();
    setPinned(undefined);
    if (!q) return;
    if (p.sessionId && !draft.trim() && !p.attachments?.length) {
      void run(async () => {
        await t.reset();
        fill(q);
      });
    } else fill(q, true);
  };

  function renderLookupAnswerBody(text: string, _question: string, round?: ResearchRound, streaming = false) {
    if (!text) return null;
    const answerSources = resolveAnswerSources(round?.sources);
    const split =
      !streaming && (!round || round.status === 'completed')
        ? splitSources(text, answerSources, hasWorkspaceFiles)
        : { text, details: new Map<number, string>() };
    return (
      <FinGPTMarkdown
        text={split.text}
        sources={answerSources}
        sourceDetails={split.details}
        queryRows={t.queryRows}
        historyId={record?.sessionId || p.sessionId}
        sessionId={p.sessionId}
        workspaceFiles={allAuditFiles}
        m2={t.m2}
        onOpenAuditFile={m2Enabled ? (file) => setAuditPreviewFile(file) : undefined}
        onOpenWorkspaceFile={m2Enabled ? (file) => setAuditPreviewFile(file) : undefined}
        open={(n) => lifecycle.source(n, round?.id)}
      />
    );
  }

  const promoteButton = full ? (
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
  ) : undefined;

  return (
    <div
      ref={terminal}
      className="fg-terminal"
      data-rwb-react-fingpt-terminal="true"
      data-layout={lifecycle.docked ? 'dock' : lifecycle.headerMode ? 'header' : lifecycle.layout}
      data-home={home}
      data-desk={deskOpen}
    >
      <aside className="fg-history" aria-label="研究任务">{history}</aside>
      <div
        ref={mainContainerRef}
        className="fg-main"
        data-both-sidebars={Boolean(p.researchSpaceOpen || deskOpen) && !lifecycle.narrow ? 'true' : undefined}
        onWheel={scroll.handleMainWheel}
      >
        {m2Enabled && sq.selectionBar && !sq.quoteEditor && (
          <FinGPTSelectionToolbar
            selectionBar={sq.selectionBar}
            canExcerpt={Boolean(t.m2 && p.sessionId)}
            onQuote={sq.openNewQuoteFromSelection}
            onExcerpt={() => {
              if (!sq.selectionBar) return;
              const excerptPayload = {
                text: sq.selectionBar.text,
                sourceLabel: sq.selectionBar.heading
                  ? `选区 · ${sq.selectionBar.heading}`
                  : `选区 · ${currentQuestion.slice(0, 24)}`,
              };
              sq.setSelectionBar(null);
              void run(() => handleExcerptToNotes(excerptPayload));
            }}
          />
        )}
        {m2Enabled && sq.quoteEditor && sq.quoteEditor.mode === 'new' && (
          <FinGPTQuotePopover
            editor={sq.quoteEditor}
            inputRef={sq.quoteInputRef}
            canSend={Boolean(enabled && !local)}
            onNoteChange={(nextNote) => sq.setQuoteEditor((prev) => (prev ? { ...prev, note: nextNote } : null))}
            onCancel={() => sq.setQuoteEditor(null)}
            onSave={(sendImmediately) => sq.saveQuoteEditor(sendImmediately)}
          />
        )}
        {sharedDesk && (
          <SessionHeading
            title={stripLegacyCompareText(
              record?.question || p.sessionTitle || t.messages.find((m) => m.role === 'user')?.text || '新研究',
            )}
          />
        )}
        <div className="fg-mobile">
          <Button variant="ghost" onClick={() => setSide(true)}><ShellIcon name="sidebar" />研究记录</Button>
          <Button variant="ghost" onClick={startNew}><ShellIcon name="edit" />新建研究</Button>
        </div>
        <div
          className="fg-mode-switch-bar"
          role="group"
          aria-label="FinGPT 视图模式切换"
          data-fingpt-mode-switch="true"
        >
          <button
            type="button"
            className={`fg-mode-switch-btn${!warRoomMode ? ' is-active' : ''}`}
            aria-pressed={!warRoomMode}
            data-fingpt-mode="chat"
            onClick={exitWarRoom}
          >
            对话
          </button>
          <button
            type="button"
            className={`fg-mode-switch-btn${warRoomMode ? ' is-active' : ''}`}
            aria-pressed={warRoomMode}
            data-fingpt-mode="warroom"
            onClick={enterWarRoom}
          >
            作战台
          </button>
        </div>
        {p.notices
          ?.filter((n, i, a) => a.findIndex((x) => x.text === n.text) === i)
          .map((n, i) => (
            <div className="fg-notice" key={i} role="status">{n.text}</div>
          ))}
        {warRoomMode ? (
          <div className="fg-warroom-host" data-fingpt-warroom-host="true">
            <Suspense fallback={<StateView variant="loading" layout="detail" title="正在加载虚拟研究所作战台…" />}>
              <LazyAgentWarRoomPanel
                onBackToChat={exitWarRoom}
                onAskFinGPT={(prompt) => {
                  exitWarRoom();
                  setPlainDraft(prompt);
                  syncDraftToHost(prompt);
                  composerRef.current?.focus();
                }}
              />
            </Suspense>
          </div>
        ) : home ? (
          <div className="fg-home">
            <header className="fg-welcome">
              <h1>
                <span className="brand-mark">
                  <img src="/static/assets/brand/brand-mark.png" alt="华安" width={108} height={120} />
                </span>
                <span>今天想在FinGPT研究什么</span>
              </h1>
            </header>
            {composer}
            {p.sessionId && p.children}
          </div>
        ) : (
          <>
            <header className="fg-row fg-head">
              {record?.local && <small>本地检索 · DataHub 原始快照</small>}
              {!sharedDesk && !deskOpen && refs.length > 0 && (
                <Button variant="ghost" onClick={() => lifecycle.showSidebar('refs')}>
                  <ShellIcon name="panel" />参考文件 · {refs.length}
                </Button>
              )}
            </header>
            <TerminalMessageList
              t={t}
              sessionId={p.sessionId}
              sessionLoading={sessionLoading}
              m2Enabled={m2Enabled}
              sharedDesk={sharedDesk}
              agent={agent}
              running={running}
              enabled={enabled}
              pending={pending}
              pendingQuestion={Boolean(pendingQuestion)}
              pendingTurnImages={att.pendingTurnImages}
              pendingInlineTokens={att.pendingInlineTokens}
              pendingSteer={pendingSteer}
              pendingHandoff={pendingHandoff}
              latest={latest}
              currentQuestion={currentQuestion}
              draft={draft}
              refs={refs}
              inputFiles={inputFiles}
              allAuditFiles={allAuditFiles}
              localImagePreviews={att.localImagePreviews}
              copiedUserMsgId={lifecycle.copiedUserMsgId}
              crossReviewing={crossReviewing}
              promotingReport={promotingReport}
              deepResearch={deepResearch}
              researchAsOf={p.researchAsOf}
              skillCatalog={ac.skillCatalog}
              activeHarnessPicker={p.harnessPickerData?.active}
              hasWorkspaceFiles={hasWorkspaceFiles}
              record={record}
              railTurns={railTurns}
              activeQuestion={scroll.activeQuestion}
              away={scroll.away}
              feedRef={scroll.feed}
              feedTouchStartYRef={scroll.feedTouchStartY}
              handoffBetweenMetas={handoffBetweenMetas}
              resolveAnswerSources={resolveAnswerSources}
              renderLookupAnswerBody={renderLookupAnswerBody}
              onJumpQuestion={scroll.jumpQuestion}
              onReleaseFeedAutoFollow={scroll.releaseFeedAutoFollow}
              onFeedScroll={scroll.handleFeedScroll}
              onFeedScrollToBottom={scroll.handleFeedScrollToBottom}
              onOpenAuditFile={(file) => setAuditPreviewFile(file)}
              onOpenLightbox={att.setLightboxImage}
              onCopyUserMessage={lifecycle.handleCopyUserMessage}
              onEditUserMessage={lifecycle.handleEditUserMessage}
              onJumpToQuotedTurn={sq.jumpToQuotedTurn}
              onCaptureReportSelection={sq.captureReportSelection}
              onShowSidebar={lifecycle.showSidebar}
              onOpenActivity={lifecycle.openActivityInPanel}
              onOpenSource={lifecycle.source}
              onOpenExport={openExport}
              onOpenFullscreen={(report, roundId) => setFull({ report, roundId })}
              onPromoteReport={(report, turnId) => void promoteToReportStudio(report, turnId)}
              onExcerptToNotes={handleExcerptToNotes}
              onOpenCrossReview={(target) => {
                setCrossReviewError('');
                setCrossReviewTarget(target);
              }}
              onRetryQuestion={(question) => {
                if (draft.trim() && draft.trim() !== question.trim()) lifecycle.setPrefill(question);
                else fill(question, false);
              }}
              onFillFollowup={(q) => fill(q, true)}
              onEnsureSkills={ac.ensureSkillCatalogLoaded}
              onToggleDeepResearch={(next) => toggleDeepResearch(next)}
              onClearPlanMode={() => setPlanMode(false)}
              onPinLegacyTurn={(turnId) => {
                setFocus(0);
                setPinned(turnId);
                lifecycle.showSidebar('refs');
                if (scroll.deskScroll.current) scroll.deskScroll.current.scrollTop = 0;
              }}
              onStartNew={startNew}
              onSearchTickers={qc.handleSearchCompareTickers}
              run={run}
            >
              {p.children}
            </TerminalMessageList>
            {record?.local ? (
              <div className="fg-row fg-controls">
                <Button variant="ghost" onClick={() => openPanel('lookup')}>查看原始数据</Button>
                <Button variant="ghost" onClick={() => exitLookup()}>返回提问</Button>
                <Button variant="primary" onClick={() => { setLocal(false); exitLookup(); }}>用模型研究</Button>
              </div>
            ) : (
              composer
            )}
          </>
        )}
      </div>
      {sharedDesk && p.referenceHost && createPortal(desk, p.referenceHost)}
      {deskOpen && <aside className="fg-desk" aria-label="研究工作台">{desk}</aside>}
      <TerminalModals
        t={t}
        sessionId={p.sessionId}
        historyId={record?.sessionId}
        m2Enabled={m2Enabled}
        home={home}
        enabled={enabled}
        deskOpen={deskOpen}
        desk={desk}
        history={history}
        lightboxImage={att.lightboxImage}
        onCloseLightbox={() => att.setLightboxImage(null)}
        prefill={lifecycle.prefill}
        onClosePrefill={() => lifecycle.setPrefill('')}
        onApplyPrefill={lifecycle.applyPrefill}
        full={full}
        readerSourcesOpen={readerSourcesOpen}
        readerActiveSource={readerActiveSource}
        readerLocateToken={readerLocateToken}
        hasWorkspaceFiles={hasWorkspaceFiles}
        allAuditFiles={allAuditFiles}
        promoteButton={promoteButton}
        resolveAnswerSources={resolveAnswerSources}
        onToggleReaderSources={() => setReaderSourcesOpen((prev) => !prev)}
        onCloseReaderSources={() => setReaderSourcesOpen(false)}
        onOpenReaderSource={(n) => openReaderSource(n)}
        onOpenExport={(report) => openExport(report)}
        onOpenAuditFile={(file) => setAuditPreviewFile(file)}
        onCloseFullReader={closeFullReader}
        downloadReport={downloadReport}
        downloadTurnId={downloadTurnId}
        saving={saving}
        exportError={exportError}
        onCloseExport={() => {
          setDownloadReport(undefined);
          setDownloadTurnId(undefined);
        }}
        onSaveReport={(format) => void lifecycle.saveReport(format)}
        crossReviewTarget={crossReviewTarget}
        providers={p.harnessPickerData?.providers || []}
        crossReviewing={crossReviewing}
        crossReviewError={crossReviewError}
        onCloseCrossReview={() => {
          setCrossReviewTarget(null);
          setCrossReviewError('');
        }}
        onSubmitCrossReview={submitCrossReview}
        auditPreviewFile={auditPreviewFile}
        onCloseAuditPreview={() => setAuditPreviewFile(null)}
        onOpenAuditInPanel={(target) => {
          setAuditPreviewFile(null);
          lifecycle.openWorkspaceFileInPanel(target);
        }}
        materialModalOpen={materialModalOpen}
        onCloseMaterialModal={() => setMaterialModalOpen(false)}
        onMaterialsAdded={() => {
          if (m2Enabled && !home) setM2Tab('files');
        }}
        side={side}
        onCloseSide={() => setSide(false)}
        panel={panel}
        problem={problem}
        loading={loading}
        selected={selected}
        title={title}
        onTitleChange={setTitle}
        output={output}
        onDismissPanel={dismiss}
        onOpenPanel={openPanel}
        run={run}
      />
    </div>
  );
}
