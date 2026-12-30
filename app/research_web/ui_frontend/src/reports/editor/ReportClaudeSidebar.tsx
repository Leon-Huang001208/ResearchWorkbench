import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import '../../styles/report-r3-companion.css';
import {
  Button,
  Select,
  StatusBanner,
  Tabs,
  notifyToast,
} from '../../components';
import { FileTypeIcon } from '../../FileTypeIcon';
import { FinGPTModelPicker } from '../../FinGPTModelPicker';
import {
  FinGPTRichComposer,
  InlineTokenFlow,
  InlineTokenGlyph,
  type ActiveTrigger,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../../FinGPTRichComposer';
import { ShellIcon, cleanHarnessDisplayName } from '../../icons';
import type { HarnessPickerData, HarnessPickerProviderItem } from '../../workspace-types';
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
  reportRequest,
  runDeterministicRulesCheck,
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
        (op) =>
          op.kind === 'word_replace_paragraph' ||
          op.kind === 'word_insert_after' ||
          op.kind === 'ppt_replace_text',
      ),
    [pendingOps],
  );

  const acceptOps = useCallback(
    async (ops: ReaderTrackChangeOp[], turnId?: string) => {
      const editable = ops.filter(
        (
          o,
        ): o is ReaderTrackChangeOp & {
          kind: 'word_replace_paragraph' | 'word_insert_after' | 'ppt_replace_text';
        } =>
          o.kind === 'word_replace_paragraph' ||
          o.kind === 'word_insert_after' ||
          o.kind === 'ppt_replace_text',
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

interface StarterAction {
  icon: string;
  title: string;
  command: string;
  prompt: string;
}

const STARTER_ACTIONS: StarterAction[] = [
  {
    icon: 'alignLeft',
    title: '润色段落',
    command: '/polish',
    prompt: '/polish 按买方研报口径润色选中段落，并以修订模式标出改动',
  },
  {
    icon: 'checkCircle',
    title: '核对口径',
    command: '/check',
    prompt: '/check 核对全文数据口径与逻辑一致性，对疑点插入审阅批注',
  },
  {
    icon: 'fileXlsx',
    title: '重跑底稿',
    command: '/rerun',
    prompt: '/rerun 结合配套底稿补充核心数据与结论',
  },
  {
    icon: 'document',
    title: '提炼摘要',
    command: '/summary',
    prompt: '/summary 请基于当前全文提炼 3 条核心结论',
  },
];

function shortModelDisplay(modelId: string, harnessName: string, modelLabel?: string): string {
  const lbl = (modelLabel || '').trim();
  if (lbl && lbl !== modelId) {
    const parts = lbl
      .split(/\s*[·|]\s*/)
      .map((p) => p.trim())
      .filter((p) => p && !p.includes('可关闭思考'));
    if (parts.length) return parts.join(' · ');
  }
  const raw = (modelId || '').trim();
  if (!raw) return cleanHarnessDisplayName(harnessName) || '选择底座';
  const slashIdx = raw.lastIndexOf('/');
  const leaf = slashIdx >= 0 ? raw.slice(slashIdx + 1) : raw;
  return leaf || raw;
}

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
  activeItemLabel,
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
  filenames = [],
  versions = {},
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
  onBatchFill,
  onModernExport,
  exportingFormat,
  focusSeed,
}: {
  api: string;
  base: string;
  run: Period;
  docKey: string;
  filename: string;
  fileUrl: string;
  file?: DraftFile;
  activeItemId: string;
  activeItemLabel?: string;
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
  filenames?: string[];
  versions?: Record<string, Revision[]>;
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
  onBatchFill?: () => void;
  onModernExport?: (format: 'pdf' | 'docx') => void;
  exportingFormat?: 'pdf' | 'docx' | null;
  focusSeed?: { seq: number; label: string; prompt?: string } | null;
}) {
  const [segments, setSegments] = useState<ComposerSegment[]>([]);
  const [activeTrigger, setActiveTrigger] = useState<ActiveTrigger | null>(null);
  const [acIndex, setAcIndex] = useState(0);
  const [remoteMentions, setRemoteMentions] = useState<ReportAutocompleteItem[]>([]);
  const [remoteTickers, setRemoteTickers] = useState<ReportAutocompleteItem[]>([]);
  const [remoteSkills, setRemoteSkills] = useState<ReportAutocompleteItem[]>([]);
  const [modelOverride, setModelOverride] = useState('');
  const [reasoningEffort, setReasoningEffort] = useState<ReportReasoningEffort>('medium');
  const [plusMenuOpen, setPlusMenuOpen] = useState(false);
  const [savingRuleTurnId, setSavingRuleTurnId] = useState<string | null>(null);
  const [quickChecking, setQuickChecking] = useState(false);
  const [quickCheckDone, setQuickCheckDone] = useState(false);
  const [quickIssues, setQuickIssues] = useState<DeterministicRulesIssue[]>([]);
  const plusMenuRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<FinGPTRichComposerHandle>(null);

  async function handleQuickCheck() {
    if (quickChecking) return;
    setQuickChecking(true);
    try {
      const res = await runDeterministicRulesCheck(api, run.id, {
        filename: filename || undefined,
        workbook: workbook || undefined,
      });
      setQuickIssues(res.issues || []);
      setQuickCheckDone(true);
      notifyToast(
        (res.issues || []).length
          ? `检查完成，发现 ${res.issues.length} 处需核对项`
          : '检查通过，暂未发现数据或口径问题',
        { tone: (res.issues || []).length ? 'warning' : 'success' },
      );
    } catch (err) {
      notifyToast((err as Error).message || '全文检查失败', { tone: 'error' });
    } finally {
      setQuickChecking(false);
    }
  }

  useEffect(() => {
    if (!focusSeed) return;
    if (focusSeed.prompt) {
      const cmdMatch = focusSeed.prompt.match(/^(\/[a-z]+)\s*(.*)$/i);
      const starter = cmdMatch
        ? STARTER_ACTIONS.find((a) => a.command.toLowerCase() === cmdMatch[1].toLowerCase())
        : undefined;
      if (cmdMatch && starter) {
        const rest = (cmdMatch[2] || '').trim();
        setSegments([
          { kind: 'plan', id: starter.command, label: starter.title },
          { kind: 'text', text: rest ? ` ${rest}` : ' ' },
        ]);
      } else {
        setSegments([{ kind: 'text', text: focusSeed.prompt }]);
      }
    }
    window.requestAnimationFrame(() => composerRef.current?.focus());
  }, [focusSeed?.seq]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleCopyTurn(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      notifyToast('已复制 FinGPT 回复', { tone: 'success' });
    } catch {
      notifyToast('复制失败，请手动选中复制', { tone: 'info' });
    }
  }

  async function handleSaveTurnAsRule(turn: CompanionTurnV3) {
    if (savingRuleTurnId) return;
    setSavingRuleTurnId(turn.turn_id);
    try {
      const replaceOp = (turn.operations || []).find(
        (o): o is Extract<OfficeOperation, { kind: 'word_replace_paragraph' }> =>
          o.kind === 'word_replace_paragraph' && Boolean(o.original_text && o.new_text),
      );
      if (replaceOp) {
        await reportRequest(`${api}/report-style-rules`, {
          method: 'POST',
          body: JSON.stringify({
            mode: 'propose_from_diff',
            title: (replaceOp.reason || `${run.period || '报告'}修订偏好`).slice(0, 60),
            category: 'writing',
            section_scope: activeSectionLabel || '全部章节',
            before_text: replaceOp.original_text,
            after_text: replaceOp.new_text,
            source_kind: 'manual_edit',
            status: 'proposed',
          }),
        });
      } else {
        await reportRequest(`${api}/report-style-rules`, {
          method: 'POST',
          body: JSON.stringify({
            mode: 'create',
            title: `${activeSectionLabel || '报告'}写作偏好`.slice(0, 60),
            category: 'writing',
            section_scope: activeSectionLabel || '全部章节',
            rule_text: (turn.content || '').trim().slice(0, 600),
            source_kind: 'custom',
            status: 'proposed',
          }),
        });
      }
      notifyToast('已沉淀为待确认写作规则，可在「写作规则」中确认生效', { tone: 'success' });
    } catch (err) {
      notifyToast((err as Error).message || '沉淀写作规则失败', { tone: 'error' });
    } finally {
      setSavingRuleTurnId(null);
    }
  }

  useEffect(() => {
    if (!plusMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (plusMenuRef.current && !plusMenuRef.current.contains(e.target as Node)) {
        setPlusMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPlusMenuOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [plusMenuOpen]);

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

  const harnessPickerData = useMemo<HarnessPickerData>(() => {
    const providers: HarnessPickerProviderItem[] = typedHarnesses.map((h) => {
      const models = getHarnessModels(h);
      const cleanName = cleanHarnessDisplayName(h.name) || h.name;
      return {
        id: h.id,
        name: cleanName,
        shortLabel: cleanName,
        status: h.available ? 'ready' : 'offline',
        statusLabel: h.available ? '已就绪' : '离线',
        available: Boolean(h.available),
        defaultModel: h.default_model || models[0] || h.model || '',
        disabled: !h.available,
        disabledReason: h.available ? undefined : `${cleanName} 当前未就绪，可在外置 Agent 设置中检查`,
        models: models.map((m) => ({
          id: m,
          label: h.model_labels?.[m] || m,
          reasoningLevels: getHarnessReasoningLevels(h, m).map((lv) => ({
            id: lv.id,
            label: lv.label,
          })),
          defaultReasoningEffort: getDefaultReasoningForHarness(h, m),
        })),
      };
    });

    const activeEffortLabel =
      reasoningLevels.find((lv) => lv.id === reasoningEffort)?.label || '';
    const activeModelFullLabel =
      (effectiveModel && selectedHarness?.model_labels?.[effectiveModel]) || effectiveModel;
    const activeModelShort = shortModelDisplay(
      effectiveModel,
      selectedHarness?.name || '选择底座',
      activeModelFullLabel,
    );
    const triggerLabel = activeEffortLabel
      ? `${activeModelShort} · ${activeEffortLabel}`
      : activeModelShort;

    return {
      sessionFamily: 'external_harness',
      externalDisabled: providers.length === 0,
      builtinDisabled: true,
      providers,
      favorites: [],
      builtinOptions: [],
      active: {
        kind: 'external_harness',
        harnessId: selectedHarness?.id || '',
        harnessName: cleanHarnessDisplayName(selectedHarness?.name) || '选择底座',
        modelId: effectiveModel,
        modelLabel: activeModelFullLabel || activeModelShort,
        reasoningEffort,
        reasoningLabel: activeEffortLabel,
        triggerLabel,
      },
    };
  }, [typedHarnesses, selectedHarness, effectiveModel, reasoningEffort, reasoningLevels]);

  const handleModelPickerSelect = useCallback(
    (rawValue: string) => {
      try {
        const parsed = JSON.parse(rawValue) as {
          kind?: string;
          harnessId?: string;
          model?: string;
          reasoningEffort?: string;
        };
        if (parsed.harnessId) {
          onSelectHarness(parsed.harnessId);
        }
        if (typeof parsed.model === 'string') {
          setModelOverride(parsed.model);
        }
        if (parsed.reasoningEffort) {
          setReasoningEffort(normalizeReasoningEffort(parsed.reasoningEffort, 'medium'));
        }
      } catch {
        // Ignore malformed picker payloads
      }
    },
    [onSelectHarness],
  );

  useEffect(() => {
    const nextModel = harnessModels[0] || selectedHarness?.model || '';
    setModelOverride(nextModel);
    const levels = getHarnessReasoningLevels(selectedHarness, nextModel);
    const rawDefault = getDefaultReasoningForHarness(selectedHarness, nextModel);
    const snappyDefault =
      rawDefault === 'high' && levels.some((lv) => lv.id === 'low') ? 'low' : rawDefault;
    setReasoningEffort(snappyDefault);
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

  const stageCommandToken = useCallback(
    (command: string, label: string, stripTrigger?: ActiveTrigger | null) => {
      setSegments((prev) => {
        const cleaned = prev
          .map((seg, idx) => {
            if (
              stripTrigger &&
              idx === stripTrigger.segmentIndex &&
              seg.kind === 'text' &&
              typeof seg.text === 'string'
            ) {
              const before = seg.text.slice(0, stripTrigger.startIndex);
              const after = seg.text.slice(
                stripTrigger.startIndex + stripTrigger.rawMatch.length,
              );
              return { ...seg, text: `${before}${after}` };
            }
            return seg;
          })
          .filter(
            (seg) =>
              seg.kind !== 'plan' &&
              (seg.kind !== 'text' || Boolean((seg.text || '').trim())),
          );
        return cleaned.length > 0
          ? [{ kind: 'plan', id: command, label }, { kind: 'text', text: ' ' }, ...cleaned]
          : [{ kind: 'plan', id: command, label }, { kind: 'text', text: ' ' }];
      });
      setActiveTrigger(null);
      window.requestAnimationFrame(() => composerRef.current?.focus());
    },
    [],
  );

  const selectAutocompleteItem = useCallback(
    (item: ReportAutocompleteItem) => {
      if (item.triggerKind === 'slash' && item.slashCommand) {
        const starter = STARTER_ACTIONS.find(
          (a) => a.command.toLowerCase() === item.slashCommand!.command.toLowerCase(),
        );
        const chipLabel =
          starter?.title ||
          (item.slashCommand.command === '/compliance' ? '合规自检' : item.slashCommand.label);
        stageCommandToken(item.slashCommand.command, chipLabel, activeTrigger);
        return;
      }
      if (item.token) {
        composerRef.current?.insertToken(item.token, activeTrigger);
        setActiveTrigger(null);
      }
    },
    [activeTrigger, stageCommandToken],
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
            location:
              activeItemLabel ||
              (activeParagraphIndex >= 0 ? `第 ${activeParagraphIndex + 1} 段` : activeSectionLabel),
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
            setError(ev.message || 'FinGPT 执行失败');
            setLive(null);
          },
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setError((err as Error).message || 'FinGPT 连接失败');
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
    <aside className="rwb-claude-sidebar rwb-report-assistant-pane" aria-label="FinGPT 文档协作侧栏">
      <div className="rwb-claude-head">
        <Tabs
          label="侧栏视图"
          gliding
          value={tab}
          items={[
            { value: 'ai', label: 'FinGPT' },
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

      {/* TAB 1: FinGPT-Aligned Document AI Assistant */}
      {tab === 'ai' && (() => {
        const isHome = turns.length === 0 && !live;
        const composerNode = (
          <div className="rwb-claude-composer fg-input" data-claude-composer="">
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
                        <ShellIcon name="terminal" />
                      )}
                    </span>
                    <span className="fg-ac-title">{item.title}</span>
                    {item.subtitle ? <span className="fg-ac-desc">{item.subtitle}</span> : null}
                    <span className="fg-ac-badge">{item.badge}</span>
                  </button>
                ))}
              </div>
            )}

            {activeSelectionText ? (
              <div className="fg-focus-chip rwb-claude-focus-chip" data-claude-selection-chip="">
                <ShellIcon name="pencil" />
                <span className="fg-focus-chip-text rwb-ellipsis">
                  针对「
                  {activeItemLabel ||
                    (activeParagraphIndex >= 0
                      ? `第 ${activeParagraphIndex + 1} 段`
                      : activeSectionLabel || '当前段落')}
                  」局部修订 ({activeSelectionText.length} 字)
                </span>
                <button
                  type="button"
                  className="fg-chip-icon-btn"
                  aria-label="取消选中段落"
                  onClick={onClearSelection}
                >
                  <ShellIcon name="close" />
                </button>
              </div>
            ) : null}

            <FinGPTRichComposer
              ref={composerRef}
              segments={segments}
              disabled={locked || streaming}
              placeholder="问文档，或 @ 引用上下文"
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

            <div className="fg-row fg-bar rwb-claude-bar">
              <div className="rwb-claude-bar-left">
                <div className="rwb-claude-plus-wrap" ref={plusMenuRef}>
                  <button
                    type="button"
                    className={`rwb-claude-plus-btn${plusMenuOpen ? ' is-open' : ''}`}
                    aria-label="引用与快捷操作"
                    aria-haspopup="menu"
                    aria-expanded={plusMenuOpen}
                    data-tooltip="引用材料或快捷修订"
                    disabled={locked || streaming}
                    onClick={() => setPlusMenuOpen((v) => !v)}
                  >
                    <ShellIcon name="plus" />
                  </button>

                  {plusMenuOpen && (
                    <div className="rwb-claude-plus-menu" role="menu" aria-label="引用与快捷修订">
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-claude-plus-item"
                        onClick={() => {
                          setPlusMenuOpen(false);
                          const hasPrev = segments.length > 0;
                          const nextSegIdx = segments.length;
                          const nextText = hasPrev ? ' @' : '@';
                          setSegments((prev) => [...prev, { kind: 'text', text: prev.length ? ' @' : '@' }]);
                          setActiveTrigger({
                            kind: 'mention',
                            query: '',
                            rawMatch: '@',
                            startIndex: nextText.indexOf('@'),
                            segmentIndex: nextSegIdx,
                          });
                          composerRef.current?.focus();
                        }}
                      >
                        <ShellIcon name="paperclip" />
                        <span>引用底稿 / 知识库 (@)</span>
                      </button>
                      <div className="rwb-claude-plus-sep" role="separator" />
                      {STARTER_ACTIONS.map((item) => (
                        <button
                          key={item.title}
                          type="button"
                          role="menuitem"
                          className="rwb-claude-plus-item"
                          onClick={() => {
                            setPlusMenuOpen(false);
                            stageCommandToken(item.command, item.title);
                          }}
                        >
                          <ShellIcon name={item.icon} />
                          <span>{item.title}</span>
                          <span className="rwb-claude-plus-cmd">{item.command}</span>
                        </button>
                      ))}
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-claude-plus-item"
                        onClick={() => {
                          setPlusMenuOpen(false);
                          stageCommandToken('/compliance', '合规自检');
                        }}
                      >
                        <ShellIcon name="shield" />
                        <span>合规自检</span>
                        <span className="rwb-claude-plus-cmd">/compliance</span>
                      </button>
                      <div className="rwb-claude-plus-sep" role="separator" />
                      <a
                        className="rwb-claude-plus-item"
                        href="#/settings/agents"
                        onClick={() => setPlusMenuOpen(false)}
                      >
                        <ShellIcon name="settings" />
                        <span>外置 Agent 设置</span>
                      </a>
                    </div>
                  )}
                </div>

                <div
                  className="rwb-claude-picker-host"
                  data-model-control="claude_sidebar_model"
                  data-reasoning-control="claude_sidebar_reasoning"
                >
                  <FinGPTModelPicker
                    data={harnessPickerData}
                    local={false}
                    currentValue={effectiveModel}
                    disabled={locked || streaming}
                    home={false}
                    onSelect={handleModelPickerSelect}
                  />
                </div>
              </div>

              {streaming ? (
                <button
                  type="button"
                  className="rwb-claude-send-btn"
                  data-send-state="stop"
                  aria-label="停止生成"
                  onClick={() => abortRef.current?.abort()}
                >
                  <ShellIcon name="stop" />
                </button>
              ) : (
                <button
                  type="button"
                  className="rwb-claude-send-btn"
                  data-send-state={!locked && hasComposerContent ? 'ready' : 'empty'}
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
        );

        const pendingAllEditOps = (turns as CompanionTurnV3[]).flatMap((turn) =>
          (turn.operations || [])
            .filter(
              (o) =>
                (o.kind === 'word_replace_paragraph' ||
                  o.kind === 'word_insert_after' ||
                  o.kind === 'ppt_replace_text') &&
                (opDecisions[o.op_id] || 'pending') === 'pending',
            )
            .map((o) => o as ReaderTrackChangeOp),
        );

        return (
          <div className="rwb-claude-body" data-report-claude-sidebar="">
            {error && <StatusBanner tone="danger">{error}</StatusBanner>}

            <div className="rwb-claude-feed">
              {isHome ? (
                <div className="rwb-claude-empty-stage">
                  <p className="rwb-claude-empty-note">选中段落或直接输入指令，改动以修订模式呈现</p>
                  <div className="rwb-claude-cmd-list">
                    {STARTER_ACTIONS.map((item) => (
                      <button
                        key={item.title}
                        type="button"
                        className="rwb-claude-cmd-row"
                        disabled={locked || streaming}
                        onClick={() => stageCommandToken(item.command, item.title)}
                      >
                        <span className="rwb-claude-cmd-icon" aria-hidden="true">
                          <ShellIcon name={item.icon} />
                        </span>
                        <span className="rwb-claude-cmd-title">{item.title}</span>
                        <span className="rwb-claude-cmd-key">{item.command}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <>
                  {(turns as CompanionTurnV3[]).map((turn) => {
                    if (turn.role === 'user') {
                      return (
                        <div key={turn.turn_id} className="rwb-claude-user-msg fg-user">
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
                      (o) =>
                        o.kind === 'word_replace_paragraph' ||
                        o.kind === 'word_insert_after' ||
                        o.kind === 'ppt_replace_text',
                    );
                    const commentOps = ops.filter((o) => o.kind === 'word_add_comment');
                    const pendingEditOps = editOps.filter((o) => (opDecisions[o.op_id] || 'pending') === 'pending');
                    const numInfo = numericLabel(turn.numeric_check);
                    const dur = formatDuration(turn.duration_ms);
                    const lastStepLabel = steps.length
                      ? (steps[steps.length - 1].label || '').replace(/^正在调用/, '已调用')
                      : '';
                    const stepSummary = lastStepLabel
                      ? `${lastStepLabel}${dur ? ` · ${dur}` : ''}`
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

                            <div className="rwb-claude-op-list">
                              {ops.map((op) => {
                                const state = opDecisions[op.op_id] || 'pending';
                                const isEditableOp =
                                  op.kind === 'word_replace_paragraph' ||
                                  op.kind === 'word_insert_after' ||
                                  op.kind === 'ppt_replace_text';
                                const diffSegs =
                                  op.kind === 'word_replace_paragraph' && op.diff_segments?.length
                                    ? op.diff_segments
                                    : null;
                                return (
                                  <div key={op.op_id} className={`rwb-claude-op-block is-${state}`}>
                                    <div className="rwb-claude-op-row">
                                      <button
                                        type="button"
                                        className={`rwb-claude-ref-chip is-${state}`}
                                        data-locator-op={op.op_id}
                                        onClick={() => onLocateOp(op.op_id)}
                                      >
                                        <span className="rwb-ellipsis">{opShortLabel(op)}</span>
                                      </button>
                                      {isEditableOp && state === 'pending' && !locked && (
                                        <div className="rwb-claude-op-actions">
                                          <button
                                            type="button"
                                            className="rwb-claude-op-act is-accept"
                                            disabled={applyingOps}
                                            data-sidebar-accept-op={op.op_id}
                                            onClick={() =>
                                              onAcceptOps([op as ReaderTrackChangeOp], turn.turn_id)
                                            }
                                          >
                                            接受
                                          </button>
                                          <button
                                            type="button"
                                            className="rwb-claude-op-act"
                                            disabled={applyingOps}
                                            onClick={() => onRejectOps([op.op_id])}
                                          >
                                            拒绝
                                          </button>
                                        </div>
                                      )}
                                      {state === 'accepted' && (
                                        <span className="rwb-claude-locator-status is-accepted">已写入</span>
                                      )}
                                      {state === 'rejected' && (
                                        <span className="rwb-claude-locator-status">已忽略</span>
                                      )}
                                    </div>
                                    {diffSegs ? (
                                      <p className="rwb-claude-op-diff" data-sidebar-inline-diff="">
                                        {diffSegs.map((seg, sIdx) =>
                                          seg.op === 'del' ? (
                                            <del key={sIdx} className="rwb-tc-del">
                                              {seg.text}
                                            </del>
                                          ) : seg.op === 'ins' ? (
                                            <ins key={sIdx} className="rwb-tc-ins">
                                              {seg.text}
                                            </ins>
                                          ) : (
                                            <span key={sIdx}>{seg.text}</span>
                                          ),
                                        )}
                                      </p>
                                    ) : op.kind === 'word_insert_after' || op.kind === 'ppt_replace_text' ? (
                                      <p className="rwb-claude-op-diff" data-sidebar-inline-diff="">
                                        <ins className="rwb-tc-ins">{op.new_text}</ins>
                                      </p>
                                    ) : op.kind === 'word_add_comment' ? (
                                      <p className="rwb-claude-op-comment">{op.comment_text}</p>
                                    ) : null}
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}

                        <div className="rwb-claude-turn-foot">
                          {(turn.harness_id || turn.model || turn.reasoning_effort || dur) ? (
                            <span className="rwb-claude-turn-meta">
                              {[turn.harness_id, turn.model, turn.reasoning_effort, dur].filter(Boolean).join(' · ')}
                            </span>
                          ) : <span />}
                          <div className="rwb-claude-turn-actions">
                            {turn.content ? (
                              <button
                                type="button"
                                className="rwb-claude-turn-action"
                                data-tooltip="复制回复"
                                onClick={() => void handleCopyTurn(turn.content)}
                              >
                                <ShellIcon name="copy" />
                                <span>复制</span>
                              </button>
                            ) : null}
                            {(turn.content || ops.length > 0) && !locked ? (
                              <button
                                type="button"
                                className="rwb-claude-turn-action"
                                disabled={savingRuleTurnId === turn.turn_id}
                                data-tooltip="沉淀为待确认长期写作规则"
                                onClick={() => void handleSaveTurnAsRule(turn)}
                              >
                                <ShellIcon name="bookOpen" />
                                <span>存为规则</span>
                              </button>
                            ) : null}
                          </div>
                        </div>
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
                </>
              )}
            </div>

            <div className="rwb-claude-dock">
              {pendingAllEditOps.length > 0 && !locked && (
                <div className="rwb-claude-status-strip" data-claude-status-strip="">
                  <span className="rwb-claude-status-text rwb-mono-num">
                    文档待审修订 · {pendingAllEditOps.length} 处
                  </span>
                  <div className="rwb-claude-status-actions">
                    <button
                      type="button"
                      className="rwb-claude-status-btn"
                      disabled={applyingOps}
                      onClick={() => onRejectOps(pendingAllEditOps.map((o) => o.op_id))}
                    >
                      撤销
                    </button>
                    <button
                      type="button"
                      className="rwb-claude-status-btn is-primary"
                      disabled={applyingOps}
                      onClick={() => onAcceptOps(pendingAllEditOps)}
                    >
                      全部接受
                    </button>
                  </div>
                </div>
              )}
              {composerNode}
            </div>
          </div>
        );
      })()}

      {/* TAB 2: Minimalist Pre-Flight Review Checklist */}
      {tab === 'review' && (() => {
        const unfilledPlaceholders = (file?.items || []).filter(
          (it) => it.kind === 'text' && /\{\{[^}]+\}\}/.test(it.value || ''),
        ).length;
        const pendingReviewEdits = (turns as CompanionTurnV3[]).reduce(
          (acc, turn) =>
            acc +
            (turn.operations || []).filter(
              (o) =>
                (o.kind === 'word_replace_paragraph' ||
                  o.kind === 'word_insert_after' ||
                  o.kind === 'ppt_replace_text') &&
                (opDecisions[o.op_id] || 'pending') === 'pending',
            ).length,
          0,
        );
        return (
          <div className="rwb-claude-body" data-review-pane="">
            <div className="rwb-claude-scroll-pane rwb-stack-md">
              <section className="rwb-review-checklist-block rwb-stack-xs">
                <h3 className="rwb-review-kicker">定稿前检查</h3>
                <div className="rwb-review-checklist">
                  <div className="rwb-review-check-row">
                    <div className="rwb-review-check-copy">
                      <span className="rwb-review-check-label">内容完整度</span>
                      <span
                        className={`rwb-review-check-val rwb-mono-num${
                          unfilledPlaceholders > 0 ? ' is-warn' : ' is-ok'
                        }`}
                      >
                        {unfilledPlaceholders > 0 ? `尚有 ${unfilledPlaceholders} 处待填` : '全部占位符已填'}
                      </span>
                    </div>
                    {unfilledPlaceholders > 0 && !locked && onBatchFill ? (
                      <button
                        type="button"
                        className="rwb-review-inline-btn"
                        disabled={frozen}
                        onClick={onBatchFill}
                      >
                        AI 填稿
                      </button>
                    ) : (
                      <span className="rwb-review-check-done" aria-hidden="true">
                        <ShellIcon name="check" />
                      </span>
                    )}
                  </div>

                  <div className="rwb-review-check-row">
                    <div className="rwb-review-check-copy">
                      <span className="rwb-review-check-label">AI 修订确认</span>
                      <span
                        className={`rwb-review-check-val rwb-mono-num${
                          pendingReviewEdits > 0 ? ' is-warn' : ' is-ok'
                        }`}
                      >
                        {pendingReviewEdits > 0 ? `${pendingReviewEdits} 处待确认` : '无待确认修改'}
                      </span>
                    </div>
                    {pendingReviewEdits > 0 ? (
                      <button
                        type="button"
                        className="rwb-review-inline-btn"
                        onClick={() => onTabChange('ai')}
                      >
                        去处理
                      </button>
                    ) : (
                      <span className="rwb-review-check-done" aria-hidden="true">
                        <ShellIcon name="check" />
                      </span>
                    )}
                  </div>

                  <div className="rwb-review-check-row">
                    <div className="rwb-review-check-copy">
                      <span className="rwb-review-check-label">数据与口径核对</span>
                      <span
                        className={`rwb-review-check-val rwb-mono-num${
                          quickIssues.length > 0
                            ? ' is-warn'
                            : quickCheckDone
                              ? ' is-ok'
                              : ''
                        }`}
                      >
                        {quickIssues.length > 0
                          ? `发现 ${quickIssues.length} 处需核对`
                          : quickCheckDone
                            ? '数字与期间校验通过'
                            : '核对数字、单位与统计期间'}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="rwb-review-inline-btn"
                      data-quick-review-check=""
                      disabled={quickChecking}
                      onClick={() => void handleQuickCheck()}
                    >
                      {quickChecking ? '检查中…' : quickCheckDone ? '重检' : '一键检查'}
                    </button>
                  </div>
                </div>

                {quickIssues.length > 0 && (
                  <div className="rwb-stack-xs rwb-review-issue-list">
                    {quickIssues.map((issue, idx) => (
                      <div key={`${issue.location || idx}-${idx}`} className="rwb-review-flat-row rwb-stack-xs">
                        <div className="rwb-review-row-head">
                          <strong className="rwb-review-issue-title">
                            {issue.location || '正文核对'}
                          </strong>
                          <div className="rwb-claude-op-actions">
                            {issue.object_id && (
                              <button
                                type="button"
                                className="rwb-claude-op-act"
                                onClick={() => onLocateObject(issue.object_id!)}
                              >
                                定位
                              </button>
                            )}
                            {!locked && (
                              <button
                                type="button"
                                className="rwb-claude-op-act is-accept"
                                onClick={() => handleAskAiFixIssue(issue)}
                              >
                                AI 修
                              </button>
                            )}
                          </div>
                        </div>
                        <p className="rwb-muted-sm">{issue.description}</p>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {smartUpdate && smartUpdate.impact_items.length > 0 && (
                <section className="rwb-review-checklist-block rwb-stack-xs" data-smart-update-panel="">
                  <h3 className="rwb-review-kicker">数据变动提示（{smartUpdate.pending_count}）</h3>
                  {smartUpdate.impact_items.map((item) => (
                    <div key={item.id} className="rwb-review-flat-row rwb-stack-xs">
                      <div className="rwb-review-row-head">
                        <strong className="rwb-review-issue-title">
                          {item.metric_label || item.section}
                        </strong>
                        <button
                          type="button"
                          className="rwb-claude-op-act"
                          onClick={() => onLocateObject(item.object_id)}
                        >
                          定位
                        </button>
                      </div>
                      <p className="rwb-muted-sm">{item.suggested}</p>
                      {item.status === 'pending' && !locked && (
                        <div className="rwb-claude-op-actions">
                          <button
                            type="button"
                            className="rwb-claude-op-act is-accept"
                            disabled={smartUpdateBusy}
                            onClick={() => onSmartImpact(item.id, 'accept')}
                          >
                            采纳
                          </button>
                          <button
                            type="button"
                            className="rwb-claude-op-act"
                            disabled={smartUpdateBusy}
                            onClick={() => onSmartImpact(item.id, 'dismiss')}
                          >
                            忽略
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </section>
              )}

              <details className="rwb-re-collapse">
                <summary>
                  <span>审阅记录与合规规则</span>
                  <ShellIcon name="chevronDown" />
                </summary>
                <div className="rwb-re-meta-body rwb-stack-md">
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
                  <RunQualityReviewSection
                    runId={run.id}
                    activeFilename={filename}
                    activeObjectId={activeItemId}
                    activeLabel={activeSectionLabel}
                    locked={locked}
                    onLocateObject={onLocateObject}
                    onMutated={onMutated}
                  />
                  <RunCollaborationSection
                    runId={run.id}
                    defaultSectionTitle={activeSectionLabel}
                    locked={locked}
                    compact
                  />
                </div>
              </details>
            </div>

            {!locked && (
              <div className="rwb-claude-dock rwb-review-decision-dock">
                {run.status === 'awaiting_review' && (
                  <textarea
                    className="rwb-review-note-input"
                    rows={2}
                    disabled={frozen}
                    placeholder="填写审阅意见或退回原因（可选）"
                    value={notes}
                    onChange={(e) => onNotesChange(e.target.value)}
                  />
                )}
                {run.status !== 'awaiting_review' && unfilledPlaceholders > 0 && (
                  <p className="rwb-review-dock-hint rwb-mono-num">
                    尚有 {unfilledPlaceholders} 处待填，可先补全或直接送审
                  </p>
                )}
                <div className="rwb-review-decision-bar">
                  {run.status !== 'awaiting_review' ? (
                    <button
                      type="button"
                      className="rwb-claude-status-btn is-primary rwb-review-decision-full"
                      disabled={frozen || Boolean(dirtyCount) || officePending}
                      onClick={() => onReview('submit')}
                    >
                      提交审阅
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="rwb-claude-status-btn"
                        disabled={frozen || Boolean(dirtyCount) || officePending}
                        onClick={() => onReview('reject')}
                      >
                        退回修改
                      </button>
                      <button
                        type="button"
                        className="rwb-claude-status-btn is-primary"
                        disabled={frozen || Boolean(dirtyCount) || officePending}
                        onClick={() => onReview('approve')}
                      >
                        批准定稿
                      </button>
                    </>
                  )}
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {/* TAB 3: Minimalist Takeaway Delivery Desk */}
      {tab === 'delivery' && (() => {
        const isSupportingWorkbook = (name: string) => /\.(xlsx|xls|xlsm|csv|tsv)$/i.test(name);
        const downloadableFiles = Array.from(new Set([...filenames, ...artifacts])).map((name) => {
          const isArtifact = artifacts.includes(name);
          const fileHistory = versions[name] || [];
          const latestSha = fileHistory.at(-1)?.sha;
          const href = isArtifact
            ? `${base}/artifacts/${encodeURIComponent(name)}?download=1`
            : latestSha
              ? `${base}/editor/${encodeURIComponent(name)}/versions/${encodeURIComponent(latestSha)}`
              : `${base}/artifacts/${encodeURIComponent(name)}?download=1`;
          const ext = name.split('.').pop()?.toLowerCase() || '';
          const kindLabel =
            ext === 'docx' || ext === 'doc'
              ? 'Word 成稿'
              : ext === 'pdf'
                ? 'PDF 成稿'
                : ext === 'pptx' || ext === 'ppt'
                  ? '演示文稿'
                  : '主成稿';
          const versionCount = fileHistory.length || (name === filename ? history.length : 0);
          return { name, href, kindLabel, versionCount };
        });
        const nonSheetFiles = downloadableFiles.filter(({ name }) => !isSupportingWorkbook(name));
        const primaryFiles = nonSheetFiles.length > 0 ? nonSheetFiles : downloadableFiles;
        const supportingFiles =
          nonSheetFiles.length > 0
            ? downloadableFiles.filter(({ name }) => isSupportingWorkbook(name))
            : [];

        return (
          <div className="rwb-claude-body" data-delivery-pane="">
            <div className="rwb-claude-scroll-pane rwb-stack-md">
              <section className="rwb-review-checklist-block rwb-stack-sm" data-delivery-primary="">
                <h3 className="rwb-review-kicker">成稿交付</h3>
                {primaryFiles.length === 0 ? (
                  <p className="rwb-muted-sm">暂无成稿</p>
                ) : (
                  <div className="rwb-delivery-primary-list">
                    {primaryFiles.map(({ name, href, kindLabel, versionCount }) => (
                      <a
                        key={name}
                        className="rwb-delivery-primary-row"
                        href={sanitizeHref(href)}
                        download={name}
                      >
                        <span className="rwb-delivery-primary-main">
                          <FileTypeIcon name={name} size={16} />
                          <span className="rwb-delivery-primary-meta">
                            <span className="rwb-delivery-primary-title rwb-ellipsis">{name}</span>
                            <span className="rwb-delivery-primary-sub">
                              {kindLabel}
                              {versionCount > 0 ? ` · v${versionCount}` : ''}
                            </span>
                          </span>
                        </span>
                        <span className="rwb-delivery-primary-action" aria-hidden="true">
                          <ShellIcon name="download" />
                        </span>
                      </a>
                    ))}
                  </div>
                )}

                {onModernExport && (
                  <div className="rwb-delivery-quick-exports" data-delivery-quick-exports="">
                    <button
                      type="button"
                      className="rwb-delivery-export-btn"
                      disabled={Boolean(exportingFormat)}
                      onClick={() => onModernExport('pdf')}
                    >
                      <ShellIcon name="filePdf" />
                      <span>{exportingFormat === 'pdf' ? '导出中…' : '导出 PDF'}</span>
                    </button>
                    <button
                      type="button"
                      className="rwb-delivery-export-btn"
                      disabled={Boolean(exportingFormat)}
                      onClick={() => onModernExport('docx')}
                    >
                      <ShellIcon name="fileDocx" />
                      <span>{exportingFormat === 'docx' ? '导出中…' : '导出 Word'}</span>
                    </button>
                  </div>
                )}
              </section>

              {history.length > 0 && (
                <section className="rwb-review-checklist-block rwb-stack-xs">
                  <h3 className="rwb-review-kicker">版本记录（{history.length}）</h3>
                  <div className="rwb-delivery-version-list">
                    {[...history].reverse().slice(0, 6).map((rev, idx) => (
                      <div key={rev.sha} className="rwb-delivery-version-row">
                        <span className="rwb-delivery-ver-left">
                          <span className="rwb-delivery-ver-tag rwb-mono-num">
                            v{history.length - idx}
                          </span>
                          <span>{REVISION_ORIGINS[rev.origin] || rev.origin}</span>
                        </span>
                        <small className={idx === 0 ? 'rwb-delivery-ver-cur' : 'rwb-muted-sm'}>
                          {idx === 0 ? '当前' : '历史'}
                        </small>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              <details className="rwb-re-collapse">
                <summary>
                  <span>更多选项</span>
                  <ShellIcon name="chevronDown" />
                </summary>
                <div className="rwb-re-meta-body rwb-stack-md">
                  {supportingFiles.length > 0 && (
                    <section className="rwb-stack-xs" data-delivery-supporting="">
                      <h3 className="rwb-review-kicker">配套底稿下载（{supportingFiles.length}）</h3>
                      <div className="rwb-delivery-file-list">
                        {supportingFiles.map(({ name, href }) => (
                          <a
                            key={name}
                            className="rwb-delivery-file-row"
                            href={sanitizeHref(href)}
                            download={name}
                          >
                            <span className="rwb-delivery-file-name">
                              <FileTypeIcon name={name} size={14} />
                              <span className="rwb-ellipsis">{name}</span>
                            </span>
                            <ShellIcon name="download" />
                          </a>
                        ))}
                      </div>
                    </section>
                  )}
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
                      <h3 className="rwb-review-kicker">指定底稿同步图表</h3>
                      <div className="rwb-delivery-sync-row">
                        <Select value={workbook} onChange={(e) => onSelectWorkbook(e.target.value)}>
                          {books.map((name) => (
                            <option key={name} value={name}>
                              {name}
                            </option>
                          ))}
                        </Select>
                        <button
                          type="button"
                          className="rwb-claude-status-btn is-primary"
                          disabled={frozen}
                          onClick={onRefreshChartsFromWorkbook}
                        >
                          更新图表
                        </button>
                      </div>
                    </section>
                  )}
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
            </div>
          </div>
        );
      })()}
    </aside>
  );
}
