import { cleanHarnessDisplayName } from '../../../icons';
import type {
  CompanionNumericCheck,
  CorrectionEventInput,
  DraftFile,
  OfficeBootstrapHarness,
  OfficeCompanionStepEvent,
  OfficeCompanionTurn,
  OfficeOperation,
  Period,
  Revision,
} from '../../../report-editor-api';
import type { HarnessPickerData, HarnessPickerProviderItem } from '../../../workspace-types';
import type { ReaderTrackChangeOp } from '../ReportReaderCanvas';
import {
  getDefaultReasoningForHarness,
  getHarnessModels,
  getHarnessReasoningLevels,
  type CompanionHarnessOption,
  type CompanionTurnV3,
  type ReportReasoningEffort,
} from '../report-companion-tokens';

export type SidebarTab = 'ai' | 'review' | 'delivery';
export type OpDecision = 'pending' | 'accepted' | 'rejected';

export interface StarterAction {
  icon: string;
  title: string;
  command: string;
  prompt: string;
}

export interface LiveStreamState {
  turnId: string;
  steps: OfficeCompanionStepEvent[];
  text: string;
  operations: OfficeOperation[];
  numericCheck?: CompanionNumericCheck;
}

export interface UseClaudeCompanionStateParams {
  api: string;
  run: Period;
  docKey: string;
  filename: string;
  fileRevision?: string;
  locked: boolean;
  onRunChange: (next: Period) => void;
  onReloadOffice: () => Promise<unknown>;
  onError: (msg: string) => void;
}

export interface ReportClaudeSidebarProps {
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
}

export const STARTER_ACTIONS: StarterAction[] = [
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

export const REVISION_ORIGINS: Record<string, string> = {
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

export function shortModelDisplay(modelId: string, harnessName: string, modelLabel?: string): string {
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

export function sanitizeHref(href: string): string {
  const trimmed = href.trim();
  if (!trimmed) return '#';
  if (/^(https?:|\/|#)/i.test(trimmed)) return trimmed;
  return '#';
}

export function formatDuration(ms?: number): string {
  if (!ms || ms <= 0) return '';
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function opShortLabel(op: OfficeOperation): string {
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

export function numericLabel(
  check?: CompanionNumericCheck | null,
): { text: string; tone: 'success' | 'warning' | 'neutral' } | null {
  if (!check) return null;
  if (check.status === 'consistent') return { text: '数值一致', tone: 'success' };
  if (check.status === 'warning') return { text: '请核对数字', tone: 'warning' };
  return { text: '数据已更新', tone: 'neutral' };
}

export function isEditableCompanionOp(op: OfficeOperation): boolean {
  return (
    op.kind === 'word_replace_paragraph' ||
    op.kind === 'word_insert_after' ||
    op.kind === 'ppt_replace_text'
  );
}

export function collectPendingEditOps(
  turns: CompanionTurnV3[],
  opDecisions: Record<string, OpDecision>,
): ReaderTrackChangeOp[] {
  return turns.flatMap((turn) =>
    (turn.operations || [])
      .filter((o) => isEditableCompanionOp(o) && (opDecisions[o.op_id] || 'pending') === 'pending')
      .map((o) => o as ReaderTrackChangeOp),
  );
}

export function buildHarnessPickerData({
  typedHarnesses,
  selectedHarness,
  effectiveModel,
  reasoningEffort,
  reasoningLevels,
}: {
  typedHarnesses: CompanionHarnessOption[];
  selectedHarness?: CompanionHarnessOption;
  effectiveModel: string;
  reasoningEffort: ReportReasoningEffort;
  reasoningLevels: Array<{ id: ReportReasoningEffort; label: string }>;
}): HarnessPickerData {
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

  const activeEffortLabel = reasoningLevels.find((lv) => lv.id === reasoningEffort)?.label || '';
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
}
