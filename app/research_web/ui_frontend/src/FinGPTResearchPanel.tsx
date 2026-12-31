import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Button, notifyToast } from './components';
import { ShellIcon } from './icons';
import { smoothScrollToBottom, syncScrollEdgeFade } from './FinGPTHistorySidebar';
import { FileTypeIcon } from './FileTypeIcon';
import { type FileQuotePayload } from './FinGPTCodeViewer';
import type {
  AiNoteGroup,
  AiNoteItem,
  FilePreviewResponse,
  FinGPTM2Api,
  FinGPTM3Api,
  QualitySummary,
  ResearchPanelTabId,
  ResearchSource,
  ResearchStep,
  ResearchTurnActivity,
  ResearchTurnMeta,
  TodoProgress,
  TodoTreeTopic,
  UserNotesState,
  WorkspaceFileItem,
} from './fingpt-m2-types';
import {
  errorText,
  parseDataHubMachineExcerpt,
  SOURCE_BATCH_SIZE,
} from './fingpt/panel/source-formatters';
import {
  classifyStepVisual,
  humanizeActivityStep,
} from './fingpt/panel/activity-helpers';
import {
  buildWorkspaceFileTree,
  resolveWorkspaceFilePreview,
} from './fingpt/panel/workspace-files';
import {
  FinGPTFilePreviewModal,
  PanelFullscreenPreviewModal,
} from './fingpt/panel/FinGPTFilePreviewModal';
import { PanelSourcesTab } from './fingpt/panel/PanelSourcesTab';
import { PanelActivityTab } from './fingpt/panel/PanelActivityTab';
import { PanelFilesTab } from './fingpt/panel/PanelFilesTab';
import { PanelNotesTab } from './fingpt/panel/PanelNotesTab';
import { PanelDrillReader } from './fingpt/panel/PanelDrillReader';

export {
  humanizeSourceTitle,
  humanizeSourceProvider,
  formatSourceDateShort,
  SNAPSHOT_COLUMN_LABELS,
  pickSnapshotColumns,
  formatSnapshotCell,
  parseDataHubMachineExcerpt,
} from './fingpt/panel/source-formatters';

export {
  isActivityStepFailed,
  isActivityStepSucceeded,
  type ActivityFailureClassification,
  classifyActivityFailures,
  compactAgentBadgeLabel,
  unwrapStepDisplay,
  classifyStepVisual,
} from './fingpt/panel/activity-helpers';

export { FinGPTFilePreviewModal };

export interface FinGPTResearchPanelProps {
  sessionId?: string;
  sessionKey: string;
  sharedDesk: boolean;
  activeTab: ResearchPanelTabId;
  onTabChange: (tab: ResearchPanelTabId) => void;
  onClose?: () => void;
  running: boolean;
  sources: ResearchSource[];
  sourceDetails: Map<number, string>;
  focusedSource: number;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, offset?: number) => Promise<Record<string, unknown>[]>;
  plan: ResearchStep[];
  steps: ResearchStep[];
  turns?: ResearchTurnActivity[];
  turnMeta?: ResearchTurnMeta;
  inputFiles: WorkspaceFileItem[];
  artifactFiles: WorkspaceFileItem[];
  workspaceFiles: WorkspaceFileItem[];
  legacyFiles: { name: string; url: string }[];
  userNotes: UserNotesState;
  aiNotes: AiNoteItem[];
  todoProgress?: TodoProgress | null;
  todoTree?: TodoTreeTopic[];
  aiNoteGroups?: AiNoteGroup[];
  legacyNotes: { title: string; body: string }[];
  qualitySummary?: QualitySummary;
  legacyQuality?: string;
  legacyIssues?: string[];
  m2?: FinGPTM2Api;
  m3?: FinGPTM3Api;
  requestedFile?: { file: WorkspaceFileItem; nonce: number } | null;
  requestedActivity?: { turnId?: string; step?: ResearchStep; branchId?: string; nonce: number } | null;
  onOpenMaterialModal?: () => void;
  onExcerptToNotes?: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<void>;
  onRerunBranch?: (payload: {
    branchId: string;
    turnId?: string;
    instruction?: string;
    refreshSynthesis?: boolean;
  }) => Promise<void> | void;
  rerunningBranchId?: string;
  onQuoteFromFile?: (payload: FileQuotePayload) => void;
  canQuoteSend?: boolean;
  onOpenSource?: (n: number) => void;
  onLog?: (event: string) => void;
}

export function FinGPTResearchPanel({
  sessionId,
  sessionKey,
  sharedDesk,
  activeTab,
  onTabChange,
  onClose,
  running,
  sources,
  sourceDetails,
  focusedSource,
  historyId,
  queryRows,
  plan,
  steps,
  turns,
  turnMeta,
  inputFiles,
  artifactFiles,
  workspaceFiles,
  legacyFiles,
  userNotes,
  aiNotes,
  todoProgress,
  todoTree,
  qualitySummary,
  legacyQuality,
  legacyIssues,
  m2,
  m3,
  requestedFile,
  requestedActivity,
  onOpenMaterialModal,
  onExcerptToNotes,
  onRerunBranch,
  rerunningBranchId,
  onQuoteFromFile,
  canQuoteSend = true,
  onLog,
}: FinGPTResearchPanelProps) {
  const [sourceFilter, setSourceFilter] = useState<'all' | 'datahub' | 'web' | 'document'>('all');
  const showAgentAttribution = useMemo(() => {
    const harnesses = new Set<string>();
    const add = (id?: string) => {
      const clean = String(id || '').trim().toLowerCase();
      if (clean) harnesses.add(clean);
    };
    add(turnMeta?.harnessId);
    for (const br of turnMeta?.collaborationMeta?.branches || []) add(br.harnessId);
    for (const t of turns || []) {
      add(t.turnMeta?.harnessId);
      for (const br of t.turnMeta?.collaborationMeta?.branches || []) add(br.harnessId);
      for (const st of t.steps || []) add(st.harnessId);
    }
    for (const s of sources) add(s.harnessId);
    for (const st of steps) add(st.harnessId);
    for (const f of [...inputFiles, ...artifactFiles, ...workspaceFiles]) add(f.harnessId);
    return harnesses.size >= 2;
  }, [turnMeta, turns, sources, steps, inputFiles, artifactFiles, workspaceFiles]);

  // Sources detail state
  const [selectedSourceDetail, setSelectedSourceDetail] = useState<{ item: ResearchSource; n: number } | null>(null);
  const [selectedSourceRows, setSelectedSourceRows] = useState<Record<string, unknown>[] | null>(null);
  const [selectedSourceLoading, setSelectedSourceLoading] = useState(false);
  const [selectedSourceError, setSelectedSourceError] = useState('');
  const sourceReqIdRef = useRef(0);
  const [sourceLimit, setSourceLimit] = useState(SOURCE_BATCH_SIZE);
  const [flashingSource, setFlashingSource] = useState(0);

  // Activity selection state
  const [selectedActivityTurn, setSelectedActivityTurn] = useState<string>('all');
  const [activityOnlyFailed, setActivityOnlyFailed] = useState(false);
  const [selectedActivityDetail, setSelectedActivityDetail] = useState<{ step: ResearchStep; label: string } | null>(null);
  const [selectedSubagentRef, setSelectedSubagentRef] = useState<{ branchId: string; turnId?: string } | null>(null);
  const [collapsedRounds, setCollapsedRounds] = useState<Record<string, boolean>>({});

  // Files & multi-file tab state
  const [busyPath, setBusyPath] = useState('');
  const [fileError, setFileError] = useState('');
  const [openFileTabs, setOpenFileTabs] = useState<WorkspaceFileItem[]>([]);
  const [activeFileTabPath, setActiveFileTabPath] = useState<string | null>(null);
  const [tabPreviews, setTabPreviews] = useState<Record<string, { data: FilePreviewResponse | null; loading: boolean; error: string }>>({});
  const tabReqIdsRef = useRef<Record<string, number>>({});
  const [fileTreeQuery, setFileTreeQuery] = useState('');
  const [collapsedDirs, setCollapsedDirs] = useState<Record<string, boolean>>({});
  const [refreshedWorkspaceFiles, setRefreshedWorkspaceFiles] = useState<WorkspaceFileItem[] | null>(null);
  const [refreshingFiles, setRefreshingFiles] = useState(false);

  // Notes badge count sync
  const [noteDraftText, setNoteDraftText] = useState(userNotes.content);

  // Fullscreen File Preview Modal state
  const [previewTarget, setPreviewTarget] = useState<WorkspaceFileItem | null>(null);
  const [previewData, setPreviewData] = useState<FilePreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');

  const drillFile = useMemo(
    () => (activeFileTabPath ? openFileTabs.find((f) => f.path === activeFileTabPath) || null : null),
    [activeFileTabPath, openFileTabs],
  );
  const activeTabState = activeFileTabPath ? tabPreviews[activeFileTabPath] : undefined;
  const drillData = activeTabState?.data ?? null;
  const drillLoading = Boolean(activeTabState?.loading);
  const drillError = activeTabState?.error ?? '';

  useEffect(() => {
    setSelectedActivityTurn('all');
    setSelectedActivityDetail(null);
    setSelectedSubagentRef(null);
    setActivityOnlyFailed(false);
    setCollapsedRounds({});
    setOpenFileTabs([]);
    setActiveFileTabPath(null);
    setTabPreviews({});
    tabReqIdsRef.current = {};
    setFileTreeQuery('');
    setCollapsedDirs({});
    setRefreshedWorkspaceFiles(null);
    sourceReqIdRef.current += 1;
    setSelectedSourceDetail(null);
    setSelectedSourceRows(null);
    setSelectedSourceLoading(false);
    setSelectedSourceError('');
    setSourceLimit(SOURCE_BATCH_SIZE);
  }, [sessionId]);

  useEffect(() => {
    setRefreshedWorkspaceFiles(null);
  }, [workspaceFiles, artifactFiles, inputFiles]);

  useEffect(() => () => {
    sourceReqIdRef.current += 1;
  }, []);

  const openSourceDetailView = async (item: ResearchSource, n: number) => {
    const reqId = ++sourceReqIdRef.current;
    setSelectedSourceDetail({ item, n });
    setSelectedSourceRows(null);
    setSelectedSourceError('');
    const machineExcerpt = item.sourceKind === 'datahub'
      ? parseDataHubMachineExcerpt(item.excerpt)
      : { recordLabel: '', rowCount: null, isMachineDump: false };
    const canFetch = Boolean(
      item.datasetId &&
      queryRows &&
      !item.datasetId.includes(':') &&
      machineExcerpt.rowCount !== 0,
    );
    if (!canFetch) {
      setSelectedSourceLoading(false);
      return;
    }
    setSelectedSourceLoading(true);
    try {
      const result = await queryRows!(item.datasetId!, historyId, item.row_offset);
      if (sourceReqIdRef.current !== reqId) return;
      setSelectedSourceRows(result || []);
    } catch (e) {
      if (sourceReqIdRef.current !== reqId) return;
      setSelectedSourceError(errorText(e));
      onLog?.('source_unavailable');
    } finally {
      if (sourceReqIdRef.current === reqId) {
        setSelectedSourceLoading(false);
      }
    }
  };

  useEffect(() => {
    if (!requestedActivity) return;
    setActivityOnlyFailed(false);
    if (requestedActivity.turnId) {
      const hasTurn = Boolean(turns && turns.some((t) => String(t.turnId || t.id) === requestedActivity.turnId));
      if (hasTurn) {
        setSelectedActivityTurn(requestedActivity.turnId);
        setCollapsedRounds((prev) => ({ ...prev, [requestedActivity.turnId!]: false }));
      }
    }
    if (requestedActivity.branchId) {
      setSelectedActivityDetail(null);
      setSelectedSubagentRef({
        branchId: requestedActivity.branchId,
        turnId: requestedActivity.turnId,
      });
    } else if (requestedActivity.step) {
      setSelectedSubagentRef(null);
      const target = requestedActivity.step;
      const pool: ResearchStep[] = turns && turns.length > 0 ? turns.flatMap((t) => t.steps || []) : steps;
      const matched =
        pool.find((st) => target.callId && st.callId && st.callId === target.callId) ||
        pool.find((st) => target.seq !== undefined && st.seq === target.seq && st.title === target.title) ||
        pool.find((st) => st.title === target.title && (!target.name || st.name === target.name)) ||
        target;
      const visual = classifyStepVisual(matched);
      const info = humanizeActivityStep(matched, visual);
      setSelectedActivityDetail({ step: matched, label: info.label });
    } else {
      setSelectedActivityDetail(null);
      setSelectedSubagentRef(null);
    }
  }, [requestedActivity?.nonce]);

  useEffect(() => {
    if ((!selectedSourceDetail && !selectedActivityDetail && !selectedSubagentRef) || typeof window === 'undefined') return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        if (selectedActivityDetail) setSelectedActivityDetail(null);
        else if (selectedSubagentRef) setSelectedSubagentRef(null);
        else if (selectedSourceDetail) setSelectedSourceDetail(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selectedSourceDetail, selectedActivityDetail, selectedSubagentRef]);

  useEffect(() => {
    if (focusedSource > 0) {
      setSourceFilter('all');
      setSelectedSourceDetail(null);
      setActiveFileTabPath(null);
      setFlashingSource(0);
      if (focusedSource > sourceLimit) {
        setSourceLimit(focusedSource + 10);
        return;
      }
      let cancelled = false;
      let startTimer: number | null = null;
      let endTimer: number | null = null;
      let settleRaf: number | null = null;

      const triggerFlash = (delayMs: number) => {
        startTimer = window.setTimeout(() => {
          if (cancelled) return;
          setFlashingSource(focusedSource);
          endTimer = window.setTimeout(() => {
            if (cancelled) return;
            setFlashingSource((prev) => (prev === focusedSource ? 0 : prev));
          }, 1450);
        }, delayMs);
      };

      const findScrollHost = (el: HTMLElement): HTMLElement | null => {
        let cur = el.parentElement;
        while (cur && cur !== document.body) {
          const style = typeof window.getComputedStyle === 'function' ? window.getComputedStyle(cur) : null;
          const oy = style?.overflowY || '';
          if ((oy === 'auto' || oy === 'scroll' || oy === 'overlay') && cur.scrollHeight > cur.clientHeight + 2) {
            return cur;
          }
          cur = cur.parentElement;
        }
        return null;
      };

      const frame = requestAnimationFrame(() => {
        if (cancelled) return;
        const node = document.getElementById(`fg-source-${focusedSource}`);
        if (!node) return;
        const host = findScrollHost(node);
        if (host) {
          const hostRect = host.getBoundingClientRect();
          const nodeRect = node.getBoundingClientRect();
          const maxTop = Math.max(0, host.scrollHeight - host.clientHeight);
          const rawTargetTop = host.scrollTop + (nodeRect.top - hostRect.top) - Math.max(0, (host.clientHeight - node.offsetHeight) / 2);
          const targetTop = Math.max(0, Math.min(maxTop, rawTargetTop));
          const distance = Math.abs(targetTop - host.scrollTop);
          if (distance > host.clientHeight * 1.5) {
            host.scrollTop = targetTop;
            triggerFlash(120);
          } else if (distance > 4 && typeof host.scrollTo === 'function') {
            host.scrollTo({ top: targetTop, behavior: 'smooth' });
            let lastTop = host.scrollTop;
            let stableFrames = 0;
            const startedAt = Date.now();
            const waitSettle = () => {
              if (cancelled) return;
              const curTop = host.scrollTop;
              if (Math.abs(curTop - lastTop) < 1 || Math.abs(curTop - targetTop) < 2) {
                stableFrames += 1;
              } else {
                stableFrames = 0;
              }
              lastTop = curTop;
              if (stableFrames >= 2 || Date.now() - startedAt > 520) {
                triggerFlash(80);
              } else {
                settleRaf = requestAnimationFrame(waitSettle);
              }
            };
            settleRaf = requestAnimationFrame(waitSettle);
          } else {
            triggerFlash(80);
          }
        } else {
          node.scrollIntoView({ behavior: 'smooth', block: 'center' });
          triggerFlash(220);
        }
      });
      return () => {
        cancelled = true;
        cancelAnimationFrame(frame);
        if (settleRaf !== null) cancelAnimationFrame(settleRaf);
        if (startTimer !== null) window.clearTimeout(startTimer);
        if (endTimer !== null) window.clearTimeout(endTimer);
      };
    }
    setFlashingSource(0);
  }, [focusedSource, sourceLimit]);

  async function openDrillInReader(file: WorkspaceFileItem, sheet = '', opts: { forceReload?: boolean } = {}) {
    setOpenFileTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === file.path);
      if (idx >= 0) {
        const next = [...prev];
        next[idx] = { ...prev[idx], ...file };
        return next;
      }
      return [...prev, file];
    });
    setActiveFileTabPath(file.path);

    const existing = tabPreviews[file.path];
    if (!sheet && !opts.forceReload && existing?.data && !existing.error) {
      return;
    }

    const reqId = (tabReqIdsRef.current[file.path] || 0) + 1;
    tabReqIdsRef.current[file.path] = reqId;
    setTabPreviews((prev) => ({
      ...prev,
      [file.path]: { data: prev[file.path]?.data ?? null, loading: true, error: '' },
    }));
    try {
      const data = await resolveWorkspaceFilePreview(file, {
        m2,
        sessionId,
        sheet,
        preferDirectImage: true,
        parseTables: true,
      });
      if (tabReqIdsRef.current[file.path] !== reqId) return;
      setTabPreviews((prev) => ({
        ...prev,
        [file.path]: { data, loading: false, error: '' },
      }));
    } catch (err) {
      if (tabReqIdsRef.current[file.path] !== reqId) return;
      setTabPreviews((prev) => ({
        ...prev,
        [file.path]: { data: null, loading: false, error: errorText(err) },
      }));
    }
  }

  function closeFileTab(path: string) {
    setOpenFileTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === path);
      if (idx < 0) return prev;
      const next = prev.filter((t) => t.path !== path);
      if (activeFileTabPath === path) {
        const fallback = next[Math.min(idx, next.length - 1)] || null;
        setActiveFileTabPath(fallback ? fallback.path : null);
      }
      return next;
    });
    setTabPreviews((prev) => {
      if (!(path in prev)) return prev;
      const copy = { ...prev };
      delete copy[path];
      return copy;
    });
  }

  const lastRequestedNonceRef = useRef<number | null>(null);
  useEffect(() => {
    if (!requestedFile || requestedFile.nonce === lastRequestedNonceRef.current) return;
    lastRequestedNonceRef.current = requestedFile.nonce;
    void openDrillInReader(requestedFile.file, '', { forceReload: false });
  }, [requestedFile]);

  async function handleRefreshFileTree() {
    if (!m2?.listFiles || !sessionId || refreshingFiles) return;
    setRefreshingFiles(true);
    setFileError('');
    try {
      const items = await m2.listFiles();
      if (Array.isArray(items)) setRefreshedWorkspaceFiles(items);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setRefreshingFiles(false);
    }
  }

  const effectiveTodoTree = useMemo<TodoTreeTopic[]>(
    () => (todoTree && todoTree.length ? todoTree : todoProgress?.tree || []),
    [todoTree, todoProgress?.tree],
  );

  const sourceWorkspaceFiles = refreshedWorkspaceFiles ?? workspaceFiles;
  const effectiveInputs = useMemo(
    () =>
      refreshedWorkspaceFiles
        ? refreshedWorkspaceFiles.filter((f) => f.category === 'uploads' || f.category === 'references')
        : inputFiles.length
          ? inputFiles
          : sourceWorkspaceFiles.filter((f) => f.category === 'uploads' || f.category === 'references'),
    [refreshedWorkspaceFiles, inputFiles, sourceWorkspaceFiles],
  );
  const effectiveArtifacts = useMemo(
    () =>
      refreshedWorkspaceFiles
        ? refreshedWorkspaceFiles.filter((f) => f.category !== 'uploads' && f.category !== 'references')
        : artifactFiles.length
          ? artifactFiles
          : sourceWorkspaceFiles.filter((f) => f.category === 'artifacts'),
    [refreshedWorkspaceFiles, artifactFiles, sourceWorkspaceFiles],
  );
  const allFileCount = effectiveInputs.length + effectiveArtifacts.length + legacyFiles.length;

  const trimmedFileQuery = fileTreeQuery.trim().toLowerCase();
  const filteredInputs = useMemo(
    () =>
      trimmedFileQuery
        ? effectiveInputs.filter((f) =>
            `${f.path} ${f.name} ${f.title || ''}`.toLowerCase().includes(trimmedFileQuery),
          )
        : effectiveInputs,
    [effectiveInputs, trimmedFileQuery],
  );
  const filteredArtifacts = useMemo(
    () =>
      trimmedFileQuery
        ? effectiveArtifacts.filter((f) =>
            `${f.path} ${f.name} ${f.title || ''}`.toLowerCase().includes(trimmedFileQuery),
          )
        : effectiveArtifacts,
    [effectiveArtifacts, trimmedFileQuery],
  );
  const artifactTree = useMemo(() => buildWorkspaceFileTree(filteredArtifacts), [filteredArtifacts]);
  const allDirsCollapsed =
    artifactTree.dirPaths.length > 0 && artifactTree.dirPaths.every((p) => Boolean(collapsedDirs[p]));

  function toggleAllTreeDirs() {
    if (!artifactTree.dirPaths.length) return;
    const nextState = !allDirsCollapsed;
    const nextMap: Record<string, boolean> = {};
    for (const p of artifactTree.dirPaths) nextMap[p] = nextState;
    setCollapsedDirs(nextMap);
  }

  const gaps = useMemo(() => {
    const list = [...(qualitySummary?.gaps || []), ...(legacyIssues || [])];
    return Array.from(new Set(list.filter(Boolean)));
  }, [qualitySummary, legacyIssues]);

  const activityTurns = useMemo<ResearchTurnActivity[]>(() => {
    if (turns && turns.length > 0) return turns;
    if (plan.length || steps.length || turnMeta) {
      return [{ id: 'current', turnId: turnMeta?.turnId, roundNumber: 1, plan, steps, turnMeta }];
    }
    return [];
  }, [turns, plan, steps, turnMeta]);

  const isMultiTurnActivity = activityTurns.length > 1;
  const newestFirstTurns = useMemo(() => [...activityTurns].reverse(), [activityTurns]);
  const activityCount = useMemo(
    () => (turns && turns.length > 0 ? turns.reduce((acc, t) => acc + t.plan.length + t.steps.length, 0) : plan.length + steps.length),
    [turns, plan.length, steps.length],
  );
  const notesCount = noteDraftText.trim() ? 1 : 0;

  async function handleToggleInput(file: WorkspaceFileItem, included: boolean) {
    if (!m2) return;
    setBusyPath(file.path);
    setFileError('');
    try {
      await m2.toggleInputInclusion(file.path, included);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setBusyPath('');
    }
  }

  async function handleDeleteInput(file: WorkspaceFileItem) {
    if (!m2) return;
    setBusyPath(file.path);
    setFileError('');
    try {
      await m2.deleteInputFile(file.path);
      notifyToast(`已移除 ${file.name}`);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setBusyPath('');
    }
  }

  async function openFullscreenPreview(file: WorkspaceFileItem, sheet = '') {
    setPreviewTarget(file);
    setPreviewLoading(true);
    setPreviewError('');
    try {
      const data = await resolveWorkspaceFilePreview(file, {
        m2,
        sessionId,
        sheet,
        preferDirectImage: false,
        parseTables: false,
      });
      setPreviewData(data);
    } catch (err) {
      setPreviewError(errorText(err));
      setPreviewData(null);
    } finally {
      setPreviewLoading(false);
    }
  }

  function closePreview() {
    setPreviewTarget(null);
    setPreviewData(null);
    setPreviewError('');
  }

  const tabs: ReadonlyArray<{ id: ResearchPanelTabId; label: string; count: number; icon: string }> = [
    { id: 'sources', label: '来源', count: sources.length, icon: 'globe' },
    { id: 'activity', label: '活动', count: activityCount, icon: 'activity' },
    { id: 'files', label: '文件', count: allFileCount, icon: 'folder' },
    { id: 'notes', label: '笔记', count: notesCount, icon: 'pencil' },
  ];

  // Panel scroll-to-bottom tracking
  const panelScrollRef = useRef<HTMLDivElement>(null);
  const [panelAway, setPanelAway] = useState(false);
  const panelProgrammaticScrollRef = useRef(false);
  const panelLastScrollTopRef = useRef(0);
  const panelTouchStartYRef = useRef(0);
  const panelScrollTimerRef = useRef<number | null>(null);

  const releasePanelAutoFollow = () => {
    panelProgrammaticScrollRef.current = false;
    if (panelScrollTimerRef.current !== null) {
      globalThis.clearTimeout(panelScrollTimerRef.current);
      panelScrollTimerRef.current = null;
    }
  };

  const handlePanelScroll = (el: HTMLDivElement) => {
    syncScrollEdgeFade(el);
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    const nearBottom = maxScroll - el.scrollTop < 80;
    if (nearBottom) {
      releasePanelAutoFollow();
      setPanelAway(false);
    } else if (!panelProgrammaticScrollRef.current) {
      setPanelAway(true);
    } else if (el.scrollTop < panelLastScrollTopRef.current - 2) {
      releasePanelAutoFollow();
      setPanelAway(true);
    }
    panelLastScrollTopRef.current = el.scrollTop;
  };

  const handlePanelScrollToBottom = () => {
    const el = panelScrollRef.current;
    if (!el) return;
    panelProgrammaticScrollRef.current = true;
    panelLastScrollTopRef.current = el.scrollTop;
    setPanelAway(false);
    smoothScrollToBottom(el);
    if (panelScrollTimerRef.current !== null) {
      globalThis.clearTimeout(panelScrollTimerRef.current);
      panelScrollTimerRef.current = null;
    }
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (maxScroll - el.scrollTop < 80) {
      panelProgrammaticScrollRef.current = false;
      syncScrollEdgeFade(el);
      return;
    }
    panelScrollTimerRef.current = globalThis.setTimeout(() => {
      panelProgrammaticScrollRef.current = false;
      panelScrollTimerRef.current = null;
      if (panelScrollRef.current) handlePanelScroll(panelScrollRef.current);
    }, 1200) as unknown as number;
  };

  useLayoutEffect(() => {
    const el = panelScrollRef.current;
    if (!el) return;
    syncScrollEdgeFade(el);
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (maxScroll - el.scrollTop < 80) setPanelAway(false);
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      syncScrollEdgeFade(el);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [activeTab, Boolean(drillFile), drillLoading, sources.length, steps.length, workspaceFiles.length, aiNotes.length]);

  useEffect(() => () => releasePanelAutoFollow(), []);

  return (
    <div className="fg-desk-content fg-m2-panel" key={sessionKey} data-m2-panel="true" data-rwb-react-fingpt-terminal="true">
      {!sharedDesk && (
        <div className="fg-row fg-desk-title">
          <strong>研究空间</strong>
          {onClose && (
            <Button size="sm" variant="ghost" aria-label="关闭研究空间" data-tooltip="关闭研究空间" onClick={onClose}>
              <ShellIcon name="close" />
            </Button>
          )}
        </div>
      )}

      <div className="fg-m2-tabs" role="tablist" aria-label="研究空间标签页">
        {tabs.map((tab) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selected}
              data-panel-tab={tab.id}
              className="fg-m2-tab"
              onClick={() => {
                setActiveFileTabPath(null);
                onTabChange(tab.id);
              }}
            >
              <span>{tab.label}</span>
              {tab.count > 0 && <span className="fg-m2-tab-count is-num">{tab.count}</span>}
            </button>
          );
        })}
        <span className="fg-m2-tabs-tools-slot" aria-hidden="true" />
        {sharedDesk && (
          <button
            type="button"
            className="context-close fg-space-close fg-m2-tabs-close"
            data-toggle-context=""
            data-tooltip="关闭研究空间"
            aria-label="关闭研究空间"
          >
            <ShellIcon name="panelRight" />
          </button>
        )}
      </div>

      {openFileTabs.length > 0 && activeFileTabPath === null && activeTab === 'files' && (
        <div className="fg-file-tabs-bar fg-file-tabs-bar-idle" data-file-tabs-bar="true" role="tablist" aria-label="已打开文件标签页">
          <button
            type="button"
            role="tab"
            className="fg-file-tab-tree-btn"
            data-file-tab="__tree__"
            aria-selected="true"
            data-active="true"
            onClick={() => {
              setActiveFileTabPath(null);
              onTabChange('files');
            }}
          >
            <ShellIcon name="folder" />
            <span>文件</span>
          </button>
          {openFileTabs.map((tab) => (
            <div key={tab.path} className="fg-file-tab" data-file-tab={tab.path}>
              <button
                type="button"
                role="tab"
                aria-selected="false"
                className="fg-file-tab-btn"
                data-tooltip={tab.path}
                onClick={() => void openDrillInReader(tab)}
              >
                <FileTypeIcon name={tab.name} mimeType={tab.mimeType} sourceType={tab.sourceType} size={13} />
                <span className="fg-file-tab-name">{tab.title || tab.name}</span>
              </button>
              <button
                type="button"
                className="fg-file-tab-close"
                data-file-tab-close={tab.path}
                aria-label={`关闭 ${tab.name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  closeFileTab(tab.path);
                }}
              >
                <ShellIcon name="close" />
              </button>
            </div>
          ))}
        </div>
      )}

      {drillFile ? (
        <PanelDrillReader
          drillFile={drillFile}
          drillData={drillData}
          drillLoading={drillLoading}
          drillError={drillError}
          openFileTabs={openFileTabs}
          activeFileTabPath={activeFileTabPath}
          sessionId={sessionId}
          sessionKey={sessionKey}
          m2={m2}
          effectiveTodoTree={effectiveTodoTree}
          effectiveInputs={effectiveInputs}
          effectiveArtifacts={effectiveArtifacts}
          filteredInputs={filteredInputs}
          artifactTreeNodes={artifactTree.nodes}
          dirCount={artifactTree.dirPaths.length}
          allDirsCollapsed={allDirsCollapsed}
          fileTreeQuery={fileTreeQuery}
          trimmedFileQuery={trimmedFileQuery}
          collapsedDirs={collapsedDirs}
          refreshingFiles={refreshingFiles}
          busyPath={busyPath}
          showAgentAttribution={showAgentAttribution}
          canQuoteSend={canQuoteSend}
          panelScrollRef={panelScrollRef}
          onReleaseAutoFollow={releasePanelAutoFollow}
          onTouchStartY={(y) => {
            panelTouchStartYRef.current = y;
          }}
          onTouchMoveY={(curY) => {
            if (curY === undefined || curY > panelTouchStartYRef.current) releasePanelAutoFollow();
          }}
          onPanelScroll={handlePanelScroll}
          onTabChange={onTabChange}
          onExitDrill={() => setActiveFileTabPath(null)}
          onOpenTab={(file) => void openDrillInReader(file)}
          onCloseTab={closeFileTab}
          onSelectSheet={(file, sheet) => void openDrillInReader(file, sheet, { forceReload: true })}
          onFullscreenPreview={(file) => void openFullscreenPreview(file)}
          onRefreshFiles={() => void handleRefreshFileTree()}
          onFileTreeQueryChange={setFileTreeQuery}
          onToggleAllDirs={toggleAllTreeDirs}
          onToggleDir={(dirPath) =>
            setCollapsedDirs((prev) => ({
              ...prev,
              [dirPath]: !prev[dirPath],
            }))
          }
          onToggleInput={m2 ? handleToggleInput : undefined}
          onDeleteInput={m2 ? handleDeleteInput : undefined}
          onQuoteFromFile={onQuoteFromFile}
        />
      ) : (
        <div
          className="fg-desk-scroll fg-m2-panel-body"
          ref={panelScrollRef}
          onWheel={(e) => {
            if (e.deltaY < 0) releasePanelAutoFollow();
          }}
          onTouchStart={(e) => {
            panelTouchStartYRef.current = e.touches?.[0]?.clientY ?? 0;
          }}
          onTouchMove={(e) => {
            const curY = e.touches?.[0]?.clientY;
            if (curY === undefined || curY > panelTouchStartYRef.current) releasePanelAutoFollow();
          }}
          onScroll={(e) => handlePanelScroll(e.currentTarget)}
        >
          <PanelSourcesTab
            hidden={activeTab !== 'sources'}
            running={running}
            sources={sources}
            sourceDetails={sourceDetails}
            focusedSource={focusedSource}
            flashingSource={flashingSource}
            selectedSourceDetail={selectedSourceDetail}
            selectedSourceRows={selectedSourceRows}
            selectedSourceLoading={selectedSourceLoading}
            selectedSourceError={selectedSourceError}
            sourceFilter={sourceFilter}
            sourceLimit={sourceLimit}
            gaps={gaps}
            legacyQuality={legacyQuality}
            effectiveInputs={effectiveInputs}
            effectiveArtifacts={effectiveArtifacts}
            showAgentAttribution={showAgentAttribution}
            onSourceFilterChange={setSourceFilter}
            onExpandSourceLimit={() => setSourceLimit((prev) => prev + SOURCE_BATCH_SIZE)}
            onOpenSourceDetail={(item, n) => void openSourceDetailView(item, n)}
            onCloseSourceDetail={() => {
              sourceReqIdRef.current += 1;
              setSelectedSourceLoading(false);
              setSelectedSourceDetail(null);
            }}
            onOpenDrillFile={(file) => void openDrillInReader(file)}
            onExcerptToNotes={onExcerptToNotes}
          />

          <PanelActivityTab
            hidden={activeTab !== 'activity'}
            running={running}
            sessionId={sessionId}
            plan={plan}
            steps={steps}
            turnMeta={turnMeta}
            activityTurns={activityTurns}
            newestFirstTurns={newestFirstTurns}
            isMultiTurnActivity={isMultiTurnActivity}
            workspaceFiles={workspaceFiles}
            showAgentAttribution={showAgentAttribution}
            selectedActivityTurn={selectedActivityTurn}
            activityOnlyFailed={activityOnlyFailed}
            selectedActivityDetail={selectedActivityDetail}
            selectedSubagentRef={selectedSubagentRef}
            collapsedRounds={collapsedRounds}
            rerunningBranchId={rerunningBranchId}
            onSelectedActivityTurnChange={setSelectedActivityTurn}
            onActivityOnlyFailedChange={setActivityOnlyFailed}
            onSelectActivityDetail={setSelectedActivityDetail}
            onSelectSubagentRef={setSelectedSubagentRef}
            onToggleCollapsedRound={(key) => setCollapsedRounds((prev) => ({ ...prev, [key]: !prev[key] }))}
            onExpandRound={(key) => setCollapsedRounds((prev) => ({ ...prev, [key]: false }))}
            onTabChange={onTabChange}
            onOpenDrillFile={(file) => void openDrillInReader(file, '', { forceReload: false })}
            onRerunBranch={onRerunBranch}
          />

          <PanelFilesTab
            hidden={activeTab !== 'files'}
            running={running}
            sessionId={sessionId}
            m2={m2}
            fileError={fileError}
            refreshingFiles={refreshingFiles}
            fileTreeQuery={fileTreeQuery}
            trimmedFileQuery={trimmedFileQuery}
            allDirsCollapsed={allDirsCollapsed}
            dirCount={artifactTree.dirPaths.length}
            effectiveInputs={effectiveInputs}
            filteredInputs={filteredInputs}
            filteredArtifacts={filteredArtifacts}
            artifactTreeNodes={artifactTree.nodes}
            legacyFiles={legacyFiles}
            collapsedDirs={collapsedDirs}
            busyPath={busyPath}
            activeFileTabPath={activeFileTabPath}
            showAgentAttribution={showAgentAttribution}
            onRefresh={() => void handleRefreshFileTree()}
            onQueryChange={setFileTreeQuery}
            onToggleAllDirs={toggleAllTreeDirs}
            onToggleDir={(dirPath) =>
              setCollapsedDirs((prev) => ({
                ...prev,
                [dirPath]: !prev[dirPath],
              }))
            }
            onOpenMaterialModal={onOpenMaterialModal}
            onToggleInput={m2 ? handleToggleInput : undefined}
            onDeleteInput={m2 ? handleDeleteInput : undefined}
            onOpenTab={(file) => void openDrillInReader(file)}
            onFullscreenPreview={(file) => void openFullscreenPreview(file)}
          />

          <PanelNotesTab
            hidden={activeTab !== 'notes'}
            activeTab={activeTab}
            sessionId={sessionId}
            userNotes={userNotes}
            m2={m2}
            m3={m3}
            onNoteDraftChange={setNoteDraftText}
          />
        </div>
      )}

      <Button
        size="sm"
        variant="ghost"
        className="fg-bottom"
        data-scroll-bottom-pill="research"
        data-visible={panelAway ? 'true' : 'false'}
        aria-label="滚动到底部"
        data-tooltip="滚动到底部"
        aria-hidden={!panelAway}
        tabIndex={panelAway ? 0 : -1}
        onClick={handlePanelScrollToBottom}
      >
        <ShellIcon name="chevronDown" />
      </Button>

      <PanelFullscreenPreviewModal
        previewTarget={previewTarget}
        previewData={previewData}
        previewLoading={previewLoading}
        previewError={previewError}
        sessionId={sessionId}
        onClose={closePreview}
        onSelectSheet={(file, sheet) => void openFullscreenPreview(file, sheet)}
      />
    </div>
  );
}
