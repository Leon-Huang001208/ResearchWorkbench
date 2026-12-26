import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import '../../styles/report-r3-companion.css';
import {
  Button,
  Select,
  StatusBanner,
  Tabs,
  TightSelect,
  notifyToast,
} from '../../components';
import { FileTypeIcon } from '../../FileTypeIcon';
import {
  FinGPTRichComposer,
  InlineTokenFlow,
  InlineTokenGlyph,
  type ActiveTrigger,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../../FinGPTRichComposer';
import { ShellIcon } from '../../icons';
import { ReportOfficeSync } from '../../ReportOfficeSync';
import { RunCollaborationSection } from '../../ReportOrchestrationPanel';
import { RunQualityReviewSection } from '../../ReportQualityReviewPanel';
import { RunAccessCollabSection } from '../../ReportAccessCollabPanel';
import { RunKnowledgeIngestSection } from '../../ReportKnowledgeInsightsPanel';
import { RunDeliveryExecutionSection } from '../../ReportDeliveryPlanPanel';
import {
  applyWebCompanionOperations,
  clearOfficeThread,
  fetchExternalAgents,
  fetchOfficeBootstrap,
  fetchOfficeThread,
  streamOfficeCompanion,
  type CompanionNumericCheck,
  type CorrectionEventInput,
  type DeterministicRulesIssue,
  type DraftFile,
  type OfficeBootstrapHarness,
  type OfficeCompanionStepEvent,
  type OfficeCompanionTurn,
  type OfficeOperation,
  type Period,
  type Revision,
} from '../../report-editor-api';
import { isProseObject, type ReaderTrackChangeOp } from './ReportReaderCanvas';
import { ReportCitationRulesPanel } from './ReportCitationRulesPanel';
import {
  buildLocalMentionItems,
  fetchRemoteMentions,
  fetchRemoteSkills,
  filterReportSlashCommands,
  getDefaultReasoningForHarness,
  getHarnessModels,
  getHarnessReasoningLevels,
  normalizeReasoningEffort,
  serializeReportComposerForSend,
  type CompanionHarnessOption,
  type CompanionStreamRequestV3,
  type CompanionTurnV3,
  type ReportAutocompleteItem,
  type ReportReasoningEffort,
} from './report-companion-tokens';

export function useClaudeCompanionState({
  api,
  run,
  docKey,
  filename,
  fileRevision,
  locked,
  onRunChange,
  onReloadOffice,
  onError,
}: {
  api: string;
  run: Period;
  docKey: string;
  filename: string;
  fileRevision?: string;
  locked: boolean;
  onRunChange: (next: Period) => void;
  onReloadOffice: () => Promise<unknown>;
  onError: (msg: string) => void;
}) {
  const [harnesses, setHarnesses] = useState<CompanionHarnessOption[]>([]);
  const [selectedHarnessId, setSelectedHarnessId] = useState('');
  const [selectedModel, setSelectedModel] = useState('');
  const [reasoningEffort, setReasoningEffort] = useState<ReportReasoningEffort>('medium');
  const [turns, setTurns] = useState<CompanionTurnV3[]>([]);
  const [opDecisions, setOpDecisions] = useState<Record<string, OpDecision>>({});
  const [applyingOpId, setApplyingOpId] = useState<string | null>(null);
  const [pulsedOpId, setPulsedOpId] = useState<string | null>(null);

  useEffect(() => {
    fetchOfficeBootstrap(api)
      .then((res) => {
        const list = (res.harnesses || []) as CompanionHarnessOption[];
        setHarnesses(list);
        const nextId =
          res.default_harness_id || list.find((h) => h.available)?.id || list[0]?.id || '';
        setSelectedHarnessId((prev) => (prev && list.some((h) => h.id === prev) ? prev : nextId));
        const activeH = list.find((h) => h.id === nextId) || list[0];
        if (activeH) {
          const defaultModel = getHarnessModels(activeH)[0] || activeH.model || '';
          setSelectedModel((prev) => prev || defaultModel);
          setReasoningEffort(getDefaultReasoningForHarness(activeH, defaultModel));
        }
      })
      .catch(() => {
        fetchExternalAgents(api, run.workflow)
          .then((res) => {
            const mapped: CompanionHarnessOption[] = res.items
              .filter((a) => a.kind !== 'desktop_app')
              .map((a) => ({
                id: a.id,
                name: a.name,
                kind: a.kind,
                model: a.model || '',
                default_model: a.model || '',
                available_models: a.model ? [a.model] : [],
                default_reasoning_effort: 'medium',
                available: a.available,
                enabled: Boolean(a.enabled ?? true),
                is_default: a.id === res.effective_default_agent_id,
              }));
            setHarnesses(mapped);
            const nextId = res.effective_default_agent_id || mapped[0]?.id || '';
            setSelectedHarnessId(nextId);
            const activeH = mapped.find((h) => h.id === nextId) || mapped[0];
            if (activeH) {
              setSelectedModel(activeH.model || '');
              setReasoningEffort('medium');
            }
          })
          .catch(() => {});
      });

    fetchOfficeThread(api, docKey)
      .then((res) => setTurns((res.turns || []) as CompanionTurnV3[]))
      .catch(() => {});
  }, [api, run.workflow, docKey]);

  const pendingOps = useMemo<ReaderTrackChangeOp[]>(() => {
    const list: ReaderTrackChangeOp[] = [];
    for (const turn of turns) {
      for (const op of turn.operations || []) {
        if ((opDecisions[op.op_id] || 'pending') === 'pending') {
          list.push(op as ReaderTrackChangeOp);
        }
      }
    }
    return list;
  }, [turns, opDecisions]);

  const pendingEditableOps = useMemo(
    () =>
      pendingOps.filter(
        (op) => op.kind === 'word_replace_paragraph' || op.kind === 'word_insert_after',
      ),
    [pendingOps],
  );

  const acceptOps = useCallback(
    async (ops: ReaderTrackChangeOp[], turnId?: string) => {
      const editable = ops.filter(
        (o): o is ReaderTrackChangeOp & { kind: 'word_replace_paragraph' | 'word_insert_after' } =>
          o.kind === 'word_replace_paragraph' || o.kind === 'word_insert_after',
      );
      if (!editable.length || locked) return;
      setApplyingOpId(editable.length === 1 ? editable[0].op_id : '__ALL__');
      onError('');
      try {
        const res = await applyWebCompanionOperations(api, run.id, {
          filename: filename || null,
          expected_revision: fileRevision || null,
          doc_key: docKey,
          turn_id: turnId || null,
          operations: editable.map((op) => ({
            op_id: op.op_id,
            kind: op.kind,
            object_id: op.object_id ?? null,
            target_index: typeof op.target_index === 'number' ? op.target_index : null,
            new_text: op.new_text || '',
          })),
        });
        onRunChange(res.run);
        setOpDecisions((prev) => {
          const next = { ...prev };
          for (const op of editable) next[op.op_id] = 'accepted';
          return next;
        });
        await onReloadOffice();
        notifyToast(`已接受 ${res.applied_count || editable.length} 处修订并写入文档`, {
          tone: 'success',
        });
      } catch (err) {
        onError((err as Error).message || '应用修订失败');
      } finally {
        setApplyingOpId(null);
      }
    },
    [api, run.id, locked, filename, fileRevision, docKey, onRunChange, onReloadOffice, onError],
  );

  const rejectOps = useCallback((opIds: string[]) => {
    setOpDecisions((prev) => {
      const next = { ...prev };
      for (const id of opIds) next[id] = 'rejected';
      return next;
    });
  }, []);

  const locateOp = useCallback((opId: string) => {
    setPulsedOpId(null);
    window.requestAnimationFrame(() => setPulsedOpId(opId));
  }, []);

  return {
    harnesses,
    selectedHarnessId,
    setSelectedHarnessId,
    selectedModel,
    setSelectedModel,
    reasoningEffort,
    setReasoningEffort,
    turns,
    setTurns,
    opDecisions,
    pendingOps,
    pendingEditableOps,
    applyingOpId,
    pulsedOpId,
    acceptOps,
    rejectOps,
    locateOp,
  };
}

export type SidebarTab = 'ai' | 'review' | 'delivery';
export type OpDecision = 'pending' | 'accepted' | 'rejected';

const STARTER_PROMPTS = [
  '按买方研报口径润色选中段落，并以修订模式标出改动',
  '核对全文数据口径与逻辑一致性，对疑点插入审阅批注',
  '结合配套底稿补充核心数据与结论',
];

const REVISION_ORIGINS: Record<string, string> = {
  history: '历史报告',
  template: '项目模板',
  scratch: '从零创建',
  smart_update: '智能更新',
  upload: '上传原稿',
  artifact: '报告原稿',
  research: '研究成果',
  office: 'Office 回传',
  web: '网页编辑',
  agent: 'AI 伴侣修订',
  harness: '外部 Agent 改稿',
};

function sanitizeHref(href: string): string {
  const trimmed = href.trim();
  if (!trimmed) return '#';
  if (/^(https?:|\/|#)/i.test(trimmed)) return trimmed;
  return '#';
}

function formatDuration(ms?: number): string {
  if (!ms || ms <= 0) return '';
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function opShortLabel(op: OfficeOperation): string {
  if (op.kind === 'word_replace_paragraph') {
    const idx = typeof op.target_index === 'number' ? `第 ${op.target_index + 1} 段` : '正文段落';
    return `${idx} · ${op.reason || '润色修订'}`;
  }
  if (op.kind === 'word_insert_after') {
    const idx = typeof op.target_index === 'number' ? `第 ${op.target_index + 1} 段后` : '正文';
    return `${idx} · 新增段落`;
  }
  if (op.kind === 'word_add_comment') {
    const idx = typeof op.target_index === 'number' ? `第 ${op.target_index + 1} 段` : '正文';
    return `${idx} · 审阅批注`;
  }
  if (op.kind === 'excel_set_values') return `${op.sheet_name}!${op.address} · 写入数值`;
  if (op.kind === 'excel_add_note') return `${op.sheet_name}!${op.address} · 添加批注`;
  return `幻灯片 ${op.slide_index + 1} · 文本修订`;
}

function numericLabel(check?: CompanionNumericCheck | null): { text: string; tone: 'success' | 'warning' | 'neutral' } | null {
  if (!check) return null;
  if (check.status === 'consistent') return { text: '数值一致', tone: 'success' };
  if (check.status === 'warning') return { text: '请核对数字', tone: 'warning' };
  return { text: '数据已更新', tone: 'neutral' };
}

interface LiveStreamState {
  turnId: string;
  steps: OfficeCompanionStepEvent[];
  text: string;
  operations: OfficeOperation[];
  numericCheck?: CompanionNumericCheck;
}

export function ReportClaudeSidebar({
  api,
  base,
  run,
  docKey,
  filename,
  fileUrl,
  file,
  activeItemId,
  activeParagraphIndex,
  activeSelectionText,
  activeSectionLabel,
  harnesses,
  selectedHarnessId,
  onSelectHarness,
  tab,
  onTabChange,
  turns,
  onTurnsChange,
  opDecisions,
  applyingOps,
  locked,
  frozen,
  dirtyCount,
  officePending,
  notes,
  onNotesChange,
  onReview,
  history,
  books,
  workbook,
  onSelectWorkbook,
  onRefreshChartsFromWorkbook,
  onOfficeSyncBusy,
  onOfficeSyncPending,
  onOfficeSynced,
  smartUpdateBusy,
  onSmartImpact,
  onClearSelection,
  onLocateOp,
  onLocateObject,
  onAcceptOps,
  onRejectOps,
  onOpenCorrection,
  onMutated,
}: {
  api: string;
  base: string;
  run: Period;
  docKey: string;
  filename: string;
  fileUrl: string;
  file?: DraftFile;
  activeItemId: string;
  activeParagraphIndex: number;
  activeSelectionText: string;
  activeSectionLabel: string;
  harnesses: OfficeBootstrapHarness[];
  selectedHarnessId: string;
  onSelectHarness: (id: string) => void;
  tab: SidebarTab;
  onTabChange: (next: SidebarTab) => void;
  turns: OfficeCompanionTurn[];
  onTurnsChange: (updater: (prev: OfficeCompanionTurn[]) => OfficeCompanionTurn[]) => void;
  opDecisions: Record<string, OpDecision>;
  applyingOps: boolean;
  locked: boolean;
  frozen: boolean;
  dirtyCount: number;
  officePending: boolean;
  notes: string;
  onNotesChange: (val: string) => void;
  onReview: (decision: 'submit' | 'approve' | 'reject') => void;
  history: Revision[];
  books: string[];
  workbook: string;
  onSelectWorkbook: (name: string) => void;
  onRefreshChartsFromWorkbook: () => void;
  onOfficeSyncBusy: (busy: boolean) => void;
  onOfficeSyncPending: (pending: boolean) => void;
  onOfficeSynced: (updated: Period) => Promise<void>;
  smartUpdateBusy: boolean;
  onSmartImpact: (itemId: string, action: 'accept' | 'dismiss') => void;
  onClearSelection: () => void;
  onLocateOp: (opId: string) => void;
  onLocateObject: (objectId: string) => void;
  onAcceptOps: (ops: ReaderTrackChangeOp[], turnId?: string) => void;
  onRejectOps: (opIds: string[]) => void;
  onOpenCorrection?: (prefill?: Partial<CorrectionEventInput>) => void;
  onMutated: () => Promise<void>;
}) {
  const [segments, setSegments] = useState<ComposerSegment[]>([]);
  const [activeTrigger, setActiveTrigger] = useState<ActiveTrigger | null>(null);
  const [acIndex, setAcIndex] = useState(0);
  const [remoteMentions, setRemoteMentions] = useState<ReportAutocompleteItem[]>([]);
  const [remoteTickers, setRemoteTickers] = useState<ReportAutocompleteItem[]>([]);
  const [remoteSkills, setRemoteSkills] = useState<ReportAutocompleteItem[]>([]);
  const [modelOverride, setModelOverride] = useState('');
  const [reasoningEffort, setReasoningEffort] = useState<ReportReasoningEffort>('medium');
  const composerRef = useRef<FinGPTRichComposerHandle>(null);

  const availableObjects = useMemo(
    () =>
      (file?.items || []).slice(0, 120).map((it) => ({
        id: it.id,
        label: it.label || it.value.slice(0, 28),
        group: it.group,
      })),
    [file],
  );

  function handleAskAiFixIssue(issue: DeterministicRulesIssue) {
    if (issue.object_id) onLocateObject(issue.object_id);
    const fixInstruction = [
      `请以修订模式修正核验问题（${issue.location || issue.category}）：${issue.description}`,
      issue.suggested_fix ? `建议修正：${issue.suggested_fix}` : '',
    ]
      .filter(Boolean)
      .join('。');
    setSegments([{ kind: 'text', text: fixInstruction }]);
    setActiveTrigger(null);
    onTabChange('ai');
  }
  const [streaming, setStreaming] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState('');
  const [live, setLive] = useState<LiveStreamState | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const feedEndRef = useRef<HTMLDivElement>(null);

  const typedHarnesses = harnesses as CompanionHarnessOption[];
  const selectedHarness = useMemo(
    () =>
      typedHarnesses.find((h) => h.id === selectedHarnessId) ||
      typedHarnesses.find((h) => h.available) ||
      typedHarnesses[0],
    [typedHarnesses, selectedHarnessId],
  );

  const harnessModels = useMemo(() => getHarnessModels(selectedHarness), [selectedHarness]);
  const effectiveModel = useMemo(() => {
    if (modelOverride && (!harnessModels.length || harnessModels.includes(modelOverride))) {
      return modelOverride;
    }
    return harnessModels[0] || selectedHarness?.model || '';
  }, [modelOverride, harnessModels, selectedHarness]);

  const reasoningLevels = useMemo(
    () => getHarnessReasoningLevels(selectedHarness, effectiveModel),
    [selectedHarness, effectiveModel],
  );

  useEffect(() => {
    const nextModel = harnessModels[0] || selectedHarness?.model || '';
    setModelOverride(nextModel);
    setReasoningEffort(getDefaultReasoningForHarness(selectedHarness, nextModel));
  }, [selectedHarness?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!activeTrigger || (activeTrigger.kind !== 'mention' && activeTrigger.kind !== 'skill')) {
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      if (activeTrigger.kind === 'mention') {
        void fetchRemoteMentions(api, activeTrigger.query, controller.signal).then((res) => {
          setRemoteMentions(res.mentionItems);
        });
      } else if (activeTrigger.kind === 'skill') {
        void Promise.all([
          fetchRemoteSkills(api, activeTrigger.query, controller.signal),
          fetchRemoteMentions(api, activeTrigger.query, controller.signal),
        ]).then(([skills, mentions]) => {
          setRemoteSkills(skills);
          setRemoteTickers(mentions.tickerItems);
        });
      }
    }, 120);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [api, activeTrigger?.kind, activeTrigger?.query]);

  const autocompleteItems = useMemo<ReportAutocompleteItem[]>(() => {
    if (!activeTrigger) return [];
    if (activeTrigger.kind === 'slash') {
      return filterReportSlashCommands(activeTrigger.query);
    }
    if (activeTrigger.kind === 'mention') {
      const local = buildLocalMentionItems({
        query: activeTrigger.query,
        books,
        artifacts: run.artifacts || [],
        history,
        currentPeriod: run.period,
      });
      return [...local, ...remoteMentions].slice(0, 12);
    }
    if (activeTrigger.kind === 'skill') {
      return [...remoteTickers, ...remoteSkills].slice(0, 12);
    }
    return [];
  }, [activeTrigger, books, run.artifacts, run.period, history, remoteMentions, remoteTickers, remoteSkills]);

  useEffect(() => {
    setAcIndex(0);
  }, [activeTrigger?.kind, activeTrigger?.query, autocompleteItems.length]);

  const selectAutocompleteItem = useCallback(
    (item: ReportAutocompleteItem) => {
      if (item.triggerKind === 'slash' && item.slashCommand) {
        setSegments([{ kind: 'text', text: `${item.slashCommand.command} ` }]);
        setActiveTrigger(null);
        composerRef.current?.focus();
        return;
      }
      if (item.token) {
        composerRef.current?.insertToken(item.token, activeTrigger);
        setActiveTrigger(null);
      }
    },
    [activeTrigger],
  );

  const hasComposerContent = useMemo(
    () => Boolean(serializeReportComposerForSend(segments).instruction),
    [segments],
  );

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [turns.length, live?.text, live?.steps.length]);

  useEffect(() => () => abortRef.current?.abort(), []);

  async function handleClear() {
    if (streaming || clearing) return;
    setClearing(true);
    setError('');
    try {
      await clearOfficeThread(api, docKey);
      onTurnsChange(() => []);
      setLive(null);
      notifyToast('已开启新对话', { tone: 'info' });
    } catch (err) {
      setError((err as Error).message || '清空对话失败');
    } finally {
      setClearing(false);
    }
  }

  async function handleSend(overrideText?: string) {
    const serialized = serializeReportComposerForSend(segments, overrideText);
    const instruction = serialized.instruction;
    if (!instruction || streaming || locked) return;

    setError('');
    setActiveTrigger(null);
    if (!overrideText) setSegments([]);
    setStreaming(true);

    const tempUserTurn: CompanionTurnV3 = {
      turn_id: `local-user-${Date.now()}`,
      role: 'user',
      content: instruction,
      host: 'web_preview',
      harness_id: selectedHarness?.id,
      model: effectiveModel || selectedHarness?.model,
      reasoning_effort: reasoningEffort,
      slash_command: serialized.slashCommand || undefined,
      inline_tokens: serialized.inlineTokens,
      created_at: Date.now() / 1000,
    };
    onTurnsChange((prev) => [...prev, tempUserTurn]);

    const liveState: LiveStreamState = {
      turnId: '',
      steps: [],
      text: '',
      operations: [],
    };
    setLive({ ...liveState });

    const prose = (file?.items || []).filter(isProseObject);
    const paragraphs = prose.slice(0, 60).map((it, index) => ({
      index,
      object_id: it.id,
      text: it.value,
    }));

    const controller = new AbortController();
    abortRef.current = controller;

    const streamPayload: CompanionStreamRequestV3 = {
      host: 'web_preview',
      doc_key: docKey,
      run_id: run.id,
      instruction,
      harness_id: selectedHarness?.id || undefined,
      model: effectiveModel || selectedHarness?.model || undefined,
      model_override: effectiveModel || undefined,
      reasoning_effort: reasoningEffort,
      selection: activeSelectionText
        ? {
            text: activeSelectionText,
            location: activeParagraphIndex >= 0 ? `第 ${activeParagraphIndex + 1} 段` : activeSectionLabel,
            object_id: activeItemId || null,
            paragraph_index: activeParagraphIndex >= 0 ? activeParagraphIndex : null,
          }
        : null,
      document_context: {
        title: filename,
        paragraphs,
      },
      attach_run_workbook: books.length > 0,
      referenced_materials: serialized.referencedMaterials,
      referenced_tickers: serialized.referencedTickers,
      selected_skills: serialized.selectedSkills,
      slash_command: serialized.slashCommand || undefined,
    };

    try {
      await streamOfficeCompanion(
        api,
        streamPayload,
        {
          onStep: (ev) => {
            liveState.turnId = ev.turn_id || liveState.turnId;
            liveState.steps = [...liveState.steps, ev];
            setLive({ ...liveState });
          },
          onDelta: (ev) => {
            liveState.turnId = ev.turn_id || liveState.turnId;
            liveState.text += ev.text || '';
            setLive({ ...liveState });
          },
          onOperations: (ev) => {
            liveState.turnId = ev.turn_id || liveState.turnId;
            liveState.operations = ev.operations || [];
            liveState.numericCheck = ev.numeric_check;
            setLive({ ...liveState });
          },
          onDone: (ev) => {
            if (ev.turn) {
              onTurnsChange((prev) => [...prev, ev.turn]);
            }
            setLive(null);
          },
          onError: (ev) => {
            setError(ev.message || 'AI 助手执行失败');
            setLive(null);
          },
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setError((err as Error).message || 'AI 助手连接失败');
      }
      setLive(null);
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  }

  const artifacts = run.artifacts || [];
  const smartUpdate = run.editor?.smart_update;

  return (
    <aside className="rwb-claude-sidebar rwb-report-assistant-pane" aria-label="文档协作侧栏">
      <div className="rwb-claude-head">
        <Tabs
          label="侧栏视图"
          gliding
          value={tab}
          items={[
            { value: 'ai', label: 'AI 助手' },
            { value: 'review', label: '审阅' },
            { value: 'delivery', label: '交付' },
          ]}
          onChange={(val) => onTabChange(val as SidebarTab)}
        />
        {tab === 'ai' && turns.length > 0 && !locked && (
          <Button
            size="sm"
            variant="ghost"
            aria-label="新对话"
            data-tooltip="开启新对话"
            disabled={streaming || clearing}
            onClick={() => void handleClear()}
          >
            <ShellIcon name="plus" />
          </Button>
        )}
      </div>

      {/* TAB 1: Pure Claude-for-Word AI Assistant */}
      {tab === 'ai' && (
        <div className="rwb-claude-body" data-report-claude-sidebar="">
          {error && <StatusBanner tone="danger">{error}</StatusBanner>}

          <div className="rwb-claude-feed">
            {turns.length === 0 && !live ? (
              <div className="rwb-claude-empty">
                <div className="rwb-stack-xs">
                  <h3 className="rwb-claude-empty-title">文档 AI 助手</h3>
                  <p className="rwb-claude-empty-sub">
                    选中左侧段落或直接提问，所有改动将以 Word 修订模式直接呈现在纸面上。
                  </p>
                </div>
                <div className="rwb-claude-starters">
                  {STARTER_PROMPTS.map((item) => (
                    <button
                      key={item}
                      type="button"
                      className="rwb-claude-starter"
                      disabled={locked || streaming}
                      onClick={() => void handleSend(item)}
                    >
                      {item}
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {(turns as CompanionTurnV3[]).map((turn) => {
              if (turn.role === 'user') {
                return (
                  <div key={turn.turn_id} className="rwb-claude-user-msg">
                    {turn.inline_tokens && turn.inline_tokens.length > 0 ? (
                      <InlineTokenFlow tokens={turn.inline_tokens} fallbackText={turn.content} />
                    ) : (
                      turn.content
                    )}
                  </div>
                );
              }

              const steps = turn.steps || [];
              const ops = turn.operations || [];
              const editOps = ops.filter(
                (o) => o.kind === 'word_replace_paragraph' || o.kind === 'word_insert_after',
              );
              const commentOps = ops.filter((o) => o.kind === 'word_add_comment');
              const pendingEditOps = editOps.filter((o) => (opDecisions[o.op_id] || 'pending') === 'pending');
              const numInfo = numericLabel(turn.numeric_check);
              const dur = formatDuration(turn.duration_ms);
              const stepSummary = steps.length
                ? `${steps[steps.length - 1].label}${dur ? ` · ${dur}` : ''}`
                : dur
                  ? `已完成 · ${dur}`
                  : '';

              return (
                <article key={turn.turn_id} className="rwb-claude-assistant-msg">
                  {steps.length > 0 && (
                    <details className="rwb-claude-step-pill">
                      <summary className="rwb-mono-num">
                        <span>{stepSummary}</span>
                        <ShellIcon name="chevronDown" />
                      </summary>
                      <ul className="rwb-claude-step-list">
                        {steps.map((st, idx) => (
                          <li key={`${turn.turn_id}-st-${idx}`}>
                            <span>{st.label}</span>
                            {st.detail ? <span>· {st.detail}</span> : null}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}

                  {turn.content ? <p className="rwb-claude-reply">{turn.content}</p> : null}

                  {ops.length > 0 && (
                    <div className="rwb-claude-locator-card" data-claude-locator-card="">
                      <div className="rwb-claude-locator-head">
                        <strong className="rwb-mono-num">
                          已提出
                          {editOps.length ? ` ${editOps.length} 处修订` : ''}
                          {editOps.length && commentOps.length ? ' ·' : ''}
                          {commentOps.length ? ` ${commentOps.length} 条批注` : ''}
                        </strong>
                        {numInfo && (
                          <span className={`rwb-tc-num-status is-${numInfo.tone}`}>
                            {numInfo.text}
                          </span>
                        )}
                      </div>

                      <div className="rwb-claude-locator-list">
                        {ops.map((op) => {
                          const state = opDecisions[op.op_id] || 'pending';
                          const statusText =
                            state === 'accepted'
                              ? '已接受'
                              : state === 'rejected'
                                ? op.kind === 'word_add_comment'
                                  ? '已解决'
                                  : '已拒绝'
                                : '定位';
                          return (
                            <button
                              key={op.op_id}
                              type="button"
                              className="rwb-claude-locator-row"
                              data-locator-op={op.op_id}
                              onClick={() => onLocateOp(op.op_id)}
                            >
                              <span className="rwb-ellipsis">{opShortLabel(op)}</span>
                              <span className={`rwb-claude-locator-status is-${state}`}>
                                {statusText}
                              </span>
                            </button>
                          );
                        })}
                      </div>

                      {pendingEditOps.length > 0 && !locked && (
                        <div className="rwb-claude-locator-foot">
                          <button
                            type="button"
                            className="rwb-tc-btn is-reject"
                            disabled={applyingOps}
                            onClick={() => onRejectOps(pendingEditOps.map((o) => o.op_id))}
                          >
                            全部拒绝
                          </button>
                          <button
                            type="button"
                            className="rwb-tc-btn is-accept"
                            disabled={applyingOps}
                            onClick={() =>
                              onAcceptOps(pendingEditOps as ReaderTrackChangeOp[], turn.turn_id)
                            }
                          >
                            全部接受
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  {(turn.harness_id || turn.model || turn.reasoning_effort || dur) && (
                    <span className="rwb-claude-turn-meta">
                      {[turn.harness_id, turn.model, turn.reasoning_effort, dur].filter(Boolean).join(' · ')}
                    </span>
                  )}
                </article>
              );
            })}

            {live && (
              <article className="rwb-claude-assistant-msg">
                {live.steps.length > 0 && (
                  <details className="rwb-claude-step-pill" open>
                    <summary>
                      <span>{live.steps[live.steps.length - 1].label}…</span>
                    </summary>
                    <ul className="rwb-claude-step-list">
                      {live.steps.map((st, idx) => (
                        <li key={`live-st-${idx}`}>
                          <span>{st.label}</span>
                          {st.detail ? <span>· {st.detail}</span> : null}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                {live.text ? <p className="rwb-claude-reply">{live.text}</p> : null}
              </article>
            )}

            <div ref={feedEndRef} />
          </div>

          {/* FinGPT V3 Aligned T3-Style Inline Atomic Token Composer */}
          <div className="rwb-claude-composer" data-claude-composer="">
            {activeTrigger && autocompleteItems.length > 0 && (
              <div
                className="fg-ac-popover"
                role="listbox"
                aria-label="报告伴侣快捷补全"
                data-report-autocomplete={activeTrigger.kind}
              >
                {autocompleteItems.map((item, idx) => (
                  <button
                    key={item.key}
                    type="button"
                    role="option"
                    aria-selected={idx === acIndex}
                    className="fg-ac-row"
                    data-active={idx === acIndex ? 'true' : undefined}
                    data-ac-item={item.key}
                    onMouseEnter={() => setAcIndex(idx)}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      selectAutocompleteItem(item);
                    }}
                  >
                    <span className="fg-ac-lead-icon" aria-hidden="true">
                      {item.token ? (
                        item.token.kind === 'file' ? (
                          <FileTypeIcon name={item.token.path || item.title} size={14} />
                        ) : (
                          <InlineTokenGlyph token={item.token} size={14} />
                        )
                      ) : (
                        <ShellIcon name="spark" />
                      )}
                    </span>
                    <span className="fg-ac-title">{item.title}</span>
                    {item.subtitle ? <span className="fg-ac-desc">{item.subtitle}</span> : null}
                    <span className="fg-ac-badge">{item.badge}</span>
                  </button>
                ))}
              </div>
            )}

            <div className="rwb-claude-sel-row">
              {activeSelectionText ? (
                <span className="rwb-claude-sel-chip" data-claude-selection-chip="">
                  <span className="rwb-ellipsis">
                    已选 ·{' '}
                    {activeParagraphIndex >= 0
                      ? `第 ${activeParagraphIndex + 1} 段`
                      : activeSectionLabel || '当前段落'}{' '}
                    ({activeSelectionText.length} 字)
                  </span>
                  <button
                    type="button"
                    className="rwb-claude-sel-clear"
                    aria-label="取消选中段落"
                    onClick={onClearSelection}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              ) : (
                <span className="rwb-muted-sm">整篇文档 · @ 引用 · $ 标的/技能 · / 命令</span>
              )}
            </div>

            <FinGPTRichComposer
              ref={composerRef}
              segments={segments}
              disabled={locked || streaming}
              placeholder="@ 引用底稿/知识库/往期，$ 标的或技能，/ 核对口径/合规自检/重跑本段/润色/生成摘要"
              onSegmentsChange={(next, meta) => {
                setSegments(next);
                setActiveTrigger(meta.trigger);
              }}
              onLiveTriggerChange={(trigger) => setActiveTrigger(trigger)}
              onKeyDown={(e) => {
                if (activeTrigger && autocompleteItems.length > 0) {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setAcIndex((prev) => (prev + 1) % autocompleteItems.length);
                    return;
                  }
                  if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setAcIndex((prev) => (prev - 1 + autocompleteItems.length) % autocompleteItems.length);
                    return;
                  }
                  if (e.key === 'Enter' || e.key === 'Tab') {
                    e.preventDefault();
                    selectAutocompleteItem(autocompleteItems[acIndex] || autocompleteItems[0]);
                    return;
                  }
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    setActiveTrigger(null);
                    return;
                  }
                }
              }}
              onSubmit={() => {
                void handleSend();
              }}
            />

            <div className="rwb-claude-composer-foot">
              <div className="rwb-claude-harness-slot">
                <TightSelect
                  name="claude_sidebar_harness"
                  label="切换外置 Harness"
                  value={selectedHarness?.id || ''}
                  options={
                    typedHarnesses.length
                      ? typedHarnesses.map((h): [string, string] => [
                          h.id,
                          h.available ? h.name : `${h.name}（离线）`,
                        ])
                      : [['', '未配置底座']]
                  }
                  onChange={(val) => {
                    if (val) onSelectHarness(val);
                  }}
                />
                {harnessModels.length > 0 && (
                  <TightSelect
                    name="claude_sidebar_model"
                    label="选择模型"
                    value={effectiveModel}
                    options={harnessModels.map((m): [string, string] => [m, m])}
                    onChange={(val) => {
                      if (val) {
                        setModelOverride(val);
                        setReasoningEffort(getDefaultReasoningForHarness(selectedHarness, val));
                      }
                    }}
                  />
                )}
                <TightSelect
                  name="claude_sidebar_reasoning"
                  label="思考档位"
                  value={reasoningEffort}
                  options={reasoningLevels.map((lv): [string, string] => [lv.id, `思考:${lv.label}`])}
                  onChange={(val) => setReasoningEffort(normalizeReasoningEffort(val, 'medium'))}
                />
                <a
                  className="rwb-button"
                  data-variant="ghost"
                  data-size="sm"
                  href="#/settings/agents"
                  aria-label="管理外置 Harness"
                  data-tooltip="前往统一外置 Agent 设置"
                >
                  <ShellIcon name="settings" />
                </a>
              </div>

              {streaming ? (
                <button
                  type="button"
                  className="rwb-claude-send-btn is-stop"
                  aria-label="停止生成"
                  onClick={() => abortRef.current?.abort()}
                >
                  <ShellIcon name="stop" />
                </button>
              ) : (
                <button
                  type="button"
                  className="rwb-claude-send-btn"
                  aria-label="发送指令"
                  data-claude-send=""
                  disabled={locked || !hasComposerContent}
                  onClick={() => void handleSend()}
                >
                  <ShellIcon name="arrowUp" />
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: Review & Quality */}
      {tab === 'review' && (
        <div className="rwb-claude-body">
          <div className="rwb-claude-scroll-pane rwb-stack-md">
            <ReportCitationRulesPanel
              api={api}
              runId={run.id}
              filename={filename}
              isFinalized={run.final === 'finalized'}
              availableObjects={availableObjects}
              onFocusObject={onLocateObject}
              onAskAiFix={handleAskAiFixIssue}
              onOpenCorrection={onOpenCorrection}
            />

            <section className="rwb-stack-sm">
              <h3>审阅与定稿</h3>
              {run.status === 'awaiting_review' && (
                <textarea
                  className="rwb-re-well-area"
                  rows={3}
                  disabled={frozen}
                  placeholder="填写审阅意见或退回原因…"
                  value={notes}
                  onChange={(e) => onNotesChange(e.target.value)}
                />
              )}
              <div className="rwb-action-row">
                {run.status !== 'awaiting_review' && !locked && (
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={frozen || Boolean(dirtyCount) || officePending}
                    onClick={() => onReview('submit')}
                  >
                    提交审阅
                  </Button>
                )}
                {run.status === 'awaiting_review' && !locked && (
                  <>
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={frozen || Boolean(dirtyCount) || officePending}
                      onClick={() => onReview('approve')}
                    >
                      批准定稿
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={frozen || Boolean(dirtyCount) || officePending}
                      onClick={() => onReview('reject')}
                    >
                      退回修改
                    </Button>
                  </>
                )}
              </div>
            </section>

            {smartUpdate && smartUpdate.impact_items.length > 0 && (
              <section className="rwb-stack-xs" data-smart-update-panel="">
                <h3>跨期智能更新待确认（{smartUpdate.pending_count}）</h3>
                {smartUpdate.impact_items.map((item) => (
                  <div key={item.id} className="rwb-re-job-card rwb-stack-xs">
                    <div className="rwb-action-row">
                      <strong>{item.metric_label || item.section}</strong>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => onLocateObject(item.object_id)}
                      >
                        定位
                      </Button>
                    </div>
                    <p className="rwb-muted-sm">{item.suggested}</p>
                    {item.status === 'pending' && !locked && (
                      <div className="rwb-action-row">
                        <Button
                          size="sm"
                          variant="primary"
                          disabled={smartUpdateBusy}
                          onClick={() => onSmartImpact(item.id, 'accept')}
                        >
                          采纳
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={smartUpdateBusy}
                          onClick={() => onSmartImpact(item.id, 'dismiss')}
                        >
                          忽略
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </section>
            )}

            <RunQualityReviewSection
              runId={run.id}
              activeFilename={filename}
              activeObjectId={activeItemId}
              activeLabel={activeSectionLabel}
              locked={locked}
              onLocateObject={onLocateObject}
              onMutated={onMutated}
            />

            <details className="rwb-re-collapse">
              <summary>任务分工与协同批注</summary>
              <div className="rwb-re-meta-body">
                <RunCollaborationSection
                  runId={run.id}
                  defaultSectionTitle={activeSectionLabel}
                  locked={locked}
                  compact
                />
              </div>
            </details>
          </div>
        </div>
      )}

      {/* TAB 3: Delivery, Native Office Sync & Version History */}
      {tab === 'delivery' && (
        <div className="rwb-claude-body">
          <div className="rwb-claude-scroll-pane rwb-stack-md">
            <section className="rwb-stack-xs">
              <h3>下载成品与底稿</h3>
              {artifacts.length === 0 ? (
                <p className="rwb-muted-sm">暂无可下载文件</p>
              ) : (
                <div className="rwb-stack-xs">
                  {artifacts.map((name) => (
                    <a
                      key={name}
                      className="rwb-re-history-item"
                      href={sanitizeHref(`${base}/artifacts/${encodeURIComponent(name)}?download=1`)}
                      download={name}
                    >
                      <span className="rwb-ellipsis">{name}</span>
                      <ShellIcon name="download" />
                    </a>
                  ))}
                </div>
              )}
            </section>

            {fileUrl && history.length > 0 && (
              <ReportOfficeSync
                url={fileUrl}
                filename={filename}
                revisions={history}
                disabled={frozen || Boolean(dirtyCount)}
                saved={onOfficeSynced}
                onBusy={onOfficeSyncBusy}
                onPending={onOfficeSyncPending}
              />
            )}

            {books.length > 0 && !locked && (
              <section className="rwb-stack-xs">
                <h3>底稿图表同步</h3>
                <Select value={workbook} onChange={(e) => onSelectWorkbook(e.target.value)}>
                  {books.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </Select>
                <Button size="sm" disabled={frozen} onClick={onRefreshChartsFromWorkbook}>
                  按底稿更新图表
                </Button>
              </section>
            )}

            <details className="rwb-re-collapse">
              <summary>交付计划 · 权限 · 知识沉淀</summary>
              <div className="rwb-re-meta-body rwb-stack-md">
                <RunDeliveryExecutionSection runId={run.id} workflowId={run.workflow} />
                <RunAccessCollabSection
                  runId={run.id}
                  activeFilename={filename}
                  activeObjectId={activeItemId}
                  locked={locked}
                  onMutated={onMutated}
                />
                <RunKnowledgeIngestSection runId={run.id} activeFilename={filename} />
              </div>
            </details>

            {history.length > 0 && (
              <details className="rwb-re-collapse">
                <summary className="rwb-mono-num">版本历史（{history.length}）</summary>
                <div className="rwb-re-meta-body rwb-stack-xs">
                  {[...history].reverse().map((rev, idx) => (
                    <p key={rev.sha} className="rwb-re-version-row">
                      <span>
                        第 {history.length - idx} 版 · {REVISION_ORIGINS[rev.origin] || rev.origin}
                      </span>
                      <small className="rwb-mono-num">{rev.sha.slice(0, 7)}</small>
                    </p>
                  ))}
                </div>
              </details>
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
