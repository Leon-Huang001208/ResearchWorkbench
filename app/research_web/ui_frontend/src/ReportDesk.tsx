import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import type { ReportProjectSummary } from './workspace-types';
import { openRunInEditor, reportRequest, type Period } from './report-editor-api';
import { ReportCreateModal, type ReportCreatePreset } from './ReportCreateModal';
import { ReportEditor } from './ReportEditor';
import { ReportLibraryInsightsSection } from './ReportKnowledgeInsightsPanel';
import { ReportCorrectionCenterModal } from './reports/ReportCorrectionCenterModal';
import { humanizeReportError } from './reports/report-workspace-helpers';
import './styles/report-editor.css';

const PERIODS_CACHE_PREFIX = 'rwb.reports.periods.cache.v1';
const cachedPeriodsByKey = new Map<string, Period[]>();

function periodsCacheKey(api: string): string {
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__ || 'local';
  return `${PERIODS_CACHE_PREFIX}:${user}:${api}`;
}

function readCachedPeriods(key: string): Period[] {
  const mem = cachedPeriodsByKey.get(key);
  if (mem && mem.length > 0) return mem;
  try {
    const raw = globalThis.sessionStorage?.getItem(key);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed) && parsed.length > 0) {
      cachedPeriodsByKey.set(key, parsed as Period[]);
      return parsed as Period[];
    }
  } catch {
    // Ignore storage errors.
  }
  return [];
}

function writeCachedPeriods(key: string, items: Period[]): void {
  cachedPeriodsByKey.set(key, items);
  try {
    globalThis.sessionStorage?.setItem(key, JSON.stringify(items));
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}

export type ReportDeskStatusFilter = 'all' | 'todo' | 'in_progress' | 'series' | 'finalized';
export type ReportDeskKindFilter = 'all' | 'series' | 'standalone';
export type ReportDeskViewMode = 'list' | 'gallery';

function isEditableRun(run: Period): boolean {
  if (typeof run.editable === 'boolean') return run.editable;
  return Boolean(
    run.editor ||
      (run.artifacts || []).some((name) => /\.(docx|pptx|xlsx|md|markdown)$/i.test(name)),
  );
}

function studioHref(workflowId: string, runId?: string): string {
  const params = new URLSearchParams({ tab: 'production', view: 'edit' });
  if (runId) params.set('run', runId);
  return `#/reports/${encodeURIComponent(workflowId)}?${params.toString()}`;
}

const statuses: Record<string, string> = {
  editing: '编辑中',
  dispatched: '待认领',
  awaiting_review: '待审阅',
  revision_requested: '退回修订',
  running: '执行中',
  completed: '已完成',
  blocked_data: '缺数据',
  delivery_incomplete: '待补齐',
  quality_incomplete: '待复核',
  failed: '执行失败',
  cancelled: '已取消',
  queued: '排队中',
  preparing_data: '准备数据',
  validating: '检查中',
  blocked_approval: '待审批',
};

function simplifiedRunStatus(
  run: Period,
): { label: '待处理' | '进行中' | '已定稿'; tone: 'warning' | 'neutral' | 'success' } {
  if (run.final === 'finalized' || run.status === 'completed') {
    return { label: '已定稿', tone: 'success' };
  }
  if (
    runCorrectionHint(run) ||
    run.final === 'invalidated' ||
    [
      'blocked_data',
      'delivery_incomplete',
      'quality_incomplete',
      'revision_requested',
      'blocked_approval',
      'awaiting_review',
      'failed',
    ].includes(run.status)
  ) {
    return { label: '待处理', tone: 'warning' };
  }
  return { label: '进行中', tone: 'neutral' };
}

function humanizeGapItem(raw: string): string {
  const s = String(raw || '').trim();
  if (!s) return '';
  if (s === 'weekly_excel_economic_replay_unverified') return '待核验底稿经济指标';
  if (/citation_invalid|invalidated|reference_invalid/i.test(s)) return '来源引用已失效，请核对';
  if (/whole_report_review|correction/i.test(s)) return '来源数据已更正，待复核';
  if (s.startsWith('workbooks/')) return `待更新底稿：${s.slice('workbooks/'.length)}`;
  if (s.startsWith('artifact:')) return `缺少产物：${s.slice('artifact:'.length)}`;
  if (s.startsWith('block:')) return '';
  return s;
}

interface CorrectionHint {
  kind: 'invalidated' | 'correction_review';
  label: string;
  tone: 'danger' | 'warning';
}

function runCorrectionHint(run: Period): CorrectionHint | null {
  const missing = run.missing || [];
  const status = String(run.status || '').toLowerCase();
  const notes = String(run.notes || '');
  if (
    run.final === 'invalidated' ||
    missing.some((m) => /citation_invalid|invalidated|reference_invalid/i.test(String(m)))
  ) {
    return { kind: 'invalidated', label: '引用失效', tone: 'danger' };
  }
  if (
    status === 'correction_review' ||
    status === 'whole_report_review_required' ||
    status === 'correction_pending' ||
    missing.some((m) => /correction|whole_report_review/i.test(String(m))) ||
    /更正待复核|整篇待复核/.test(notes)
  ) {
    return { kind: 'correction_review', label: '更正待复核', tone: 'warning' };
  }
  return null;
}

function projectCorrectionHint(project: ReportProjectSummary): CorrectionHint | null {
  const latest = project.latestRun;
  if (!latest) return null;
  const st = String(latest.status || '').toLowerCase();
  const fin = String(latest.finalizationStatus || '').toLowerCase();
  if (fin === 'invalidated' || st === 'citation_invalid') {
    return { kind: 'invalidated', label: '引用失效', tone: 'danger' };
  }
  if (
    st === 'correction_review' ||
    st === 'whole_report_review_required' ||
    st === 'correction_pending'
  ) {
    return { kind: 'correction_review', label: '更正待复核', tone: 'warning' };
  }
  return null;
}

function formatUniformPeriodLabel(period?: string, updated?: number): string {
  const raw = String(period || '').trim();
  if (raw) {
    // Normalize YYYY/M/D or YYYY-M-D -> YYYY-MM-DD
    const dateMatch = raw.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/);
    if (dateMatch) {
      return `${dateMatch[1]}-${dateMatch[2].padStart(2, '0')}-${dateMatch[3].padStart(2, '0')}`;
    }
    // Normalize YYYY-W# -> YYYY-W##
    const weekMatch = raw.match(/^(\d{4})-?W(\d{1,2})$/i);
    if (weekMatch) {
      return `${weekMatch[1]}-W${weekMatch[2].padStart(2, '0')}`;
    }
    if (raw === '—' || raw === '-' || raw === '--') return '';
    return raw;
  }
  if (updated && Number.isFinite(updated) && updated > 0) {
    const d = new Date(updated * 1000);
    if (!Number.isNaN(d.getTime())) {
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, '0');
      const day = String(d.getDate()).padStart(2, '0');
      return `${y}-${m}-${day}`;
    }
  }
  return '';
}

function joinPeriodAndNote(periodLabel: string, note: string): string {
  const p = periodLabel.trim();
  const n = note.trim();
  if (p && n) return `${p} · ${n}`;
  return p || n;
}

function isRawFormatNoise(text: string): boolean {
  const s = text.trim();
  if (!s) return true;
  if (/缺少交付格式|交付格式|missing_format/i.test(s)) return true;
  if (/\.(md|html|docx|pptx|xlsx|pdf)\b/i.test(s)) return true;
  if (/^(?:docx|pptx|xlsx|html|md|pdf)(?:\s*[·、,/|]\s*(?:docx|pptx|xlsx|html|md|pdf))*$/i.test(s)) {
    return true;
  }
  return false;
}

type ReportFormatTag = 'DOCX' | 'PPTX' | 'XLSX' | 'MD' | 'PDF';

function inferFormatTag(run?: Period, project?: ReportProjectSummary): ReportFormatTag {
  const files = [
    ...(run?.artifacts || []),
    ...(project?.deliveryFormats || []),
  ].map((s) => String(s || '').toLowerCase());
  if (files.some((f) => f.endsWith('.pptx') || f.endsWith('.ppt') || f === 'pptx' || f === 'ppt')) return 'PPTX';
  if (files.some((f) => f.endsWith('.docx') || f.endsWith('.doc') || f === 'docx' || f === 'doc' || f === 'word')) return 'DOCX';
  if (files.some((f) => f.endsWith('.xlsx') || f.endsWith('.xls') || f === 'xlsx' || f === 'xls' || f === 'excel')) return 'XLSX';
  if (files.some((f) => f.endsWith('.md') || f.endsWith('.markdown') || f === 'md' || f === 'markdown')) return 'MD';
  if (files.some((f) => f.endsWith('.pdf') || f === 'pdf')) return 'PDF';
  return 'DOCX';
}

const FORMAT_VISUAL: Record<ReportFormatTag, { icon: string; tone: string; label: string }> = {
  DOCX: { icon: 'fileDocx', tone: 'docx', label: 'Word 文档 (.docx)' },
  PPTX: { icon: 'filePptx', tone: 'pptx', label: 'PPT 演示文稿 (.pptx)' },
  XLSX: { icon: 'fileXlsx', tone: 'xlsx', label: 'Excel 表格 (.xlsx)' },
  MD: { icon: 'fileMd', tone: 'md', label: 'Markdown 文档 (.md)' },
  PDF: { icon: 'filePdf', tone: 'pdf', label: 'PDF 文档 (.pdf)' },
};

function formatRunNote(run: Period): string {
  const hint = runCorrectionHint(run);
  if (hint?.kind === 'invalidated') return '引用已失效，建议核对来源';
  if (hint?.kind === 'correction_review') return '上游数据已更正，待复核';

  const missing = run.missing || [];
  if (missing.length > 0) {
    const blockCount = missing.filter((m) => String(m).startsWith('block:')).length;
    const hasWorkbook = missing.some((m) => String(m).startsWith('workbooks/'));
    if (hasWorkbook && blockCount > 0) return `底稿待更新，待补齐 ${blockCount} 个章节`;
    if (hasWorkbook) return '底稿待更新';
    if (blockCount > 0) return `待补齐 ${blockCount} 个章节`;
    const readable = missing.map(humanizeGapItem).filter((s) => s && !isRawFormatNoise(s));
    if (readable.length > 0) return readable.slice(0, 2).join(' · ');
  }

  const st = String(run.status || '').toLowerCase();
  if (run.final === 'finalized' || st === 'completed') return '本期已归档';
  if (st === 'awaiting_review') return '草稿待审阅';
  if (st === 'dispatched' || st === 'pending_claim' || st === 'awaiting_claim') {
    return '已派发待认领';
  }
  if (['running', 'queued', 'preparing_data', 'validating'].includes(st)) return '正在生产内容';
  if (st === 'editing') return '正在工作室编辑';
  if (st === 'blocked_data') return '底稿待更新';
  if (st === 'cancelled') return '本期已取消';
  if (st === 'failed') return '执行异常待重试';

  if (run.notes && !isRawFormatNoise(run.notes)) {
    return run.notes.trim();
  }
  return '最新期次';
}

function bucket(run: Period): 'todo' | 'running' | 'recent' {
  if (runCorrectionHint(run)) return 'todo';
  if (run.final === 'finalized' || ['completed', 'cancelled'].includes(run.status)) return 'recent';
  if (['dispatched', 'running', 'queued', 'preparing_data', 'validating'].includes(run.status)) {
    return 'running';
  }
  return 'todo';
}

function bucketRank(run: Period): number {
  const b = bucket(run);
  if (b === 'todo') return 0;
  if (b === 'running') return 1;
  return 2;
}

function isPeriodicProject(project?: ReportProjectSummary): boolean {
  if (!project) return false;
  if (project.scheduleEnabled) return true;
  if (project.scheduleKind && project.scheduleKind !== 'manual') return true;
  if (project.runCount && project.runCount > 1) return true;
  if (project.currentVersion && project.currentVersion > 1) return true;
  const label = `${project.id || ''} ${project.name || ''}`;
  if (/(?:weekly|monthly|daily|quarterly|周报|月报|日报|季报|年报|双周报|旬报|定期)/i.test(label)) {
    return true;
  }
  return false;
}

interface UnifiedStreamRow {
  key: string;
  workflowId: string;
  title: string;
  note: string;
  summary: string;
  formatTag: ReportFormatTag;
  periodLabel: string;
  periodCount: number;
  updated: number;
  isPeriodic: boolean;
  editable: boolean;
  href: string;
  run?: Period;
  correctionHint: CorrectionHint | null;
  statusLabel: string;
  statusBadgeTone: 'neutral' | 'info' | 'success' | 'warning' | 'danger';
  rank: number;
  periodLoadFailed?: boolean;
}

export function ReportDesk({
  projects,
  library,
  todoOnly,
  editorId,
  projectId,
  studioMode,
  hideHeader,
  suppressErrorBanner,
  onErrorChange,
  statusFilter,
  kindFilter = 'all',
  viewMode = 'list',
  externalQuery,
  refreshTick,
  base,
  refresh,
  externalCreateTrigger,
  onCountsChange,
  onOpenGovernance,
  onTriggerPeriod,
  onQuickCreateSeries,
}: {
  projects: ReportProjectSummary[];
  library?: boolean;
  todoOnly?: boolean;
  editorId?: string;
  projectId?: string;
  studioMode?: boolean;
  hideHeader?: boolean;
  suppressErrorBanner?: boolean;
  onErrorChange?: (error: string | null) => void;
  statusFilter?: ReportDeskStatusFilter;
  kindFilter?: ReportDeskKindFilter;
  viewMode?: ReportDeskViewMode;
  externalQuery?: string;
  refreshTick?: number;
  base: string;
  refresh?: () => void;
  externalCreateTrigger?: number;
  onCountsChange?: (counts: {
    all: number;
    todo: number;
    inProgress: number;
    series: number;
    finalized: number;
  }) => void;
  onOpenGovernance?: (workflowId: string, runId?: string) => void;
  onTriggerPeriod?: (workflowId: string) => void;
  onQuickCreateSeries?: (name: string, cadence?: string) => Promise<void> | void;
}) {
  const api = base + '/api/research';
  const cacheKey = periodsCacheKey(api);
  const [runs, setRuns] = useState<Period[]>(() => readCachedPeriods(cacheKey));
  const [periodsLoaded, setPeriodsLoaded] = useState(() => readCachedPeriods(cacheKey).length > 0);
  const [periodsFailed, setPeriodsFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [generation, reload] = useState(0);
  const [error, setError] = useState('');
  const [localFilter, setLocalFilter] = useState<ReportDeskStatusFilter>('all');
  const [knowledgeMode, setKnowledgeMode] = useState<'search' | 'viewpoints'>('viewpoints');
  const [localQuery, setLocalQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [createPreset, setCreatePreset] = useState<ReportCreatePreset | undefined>(undefined);
  const [correctionScanOpen, setCorrectionScanOpen] = useState(false);
  const [attachingId, setAttachingId] = useState('');
  const [attachError, setAttachError] = useState('');
  const [openMenuRowKey, setOpenMenuRowKey] = useState<string | null>(null);
  const [renameTarget, setRenameTarget] = useState<{ workflowId: string; title: string } | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [deleteTarget, setDeleteTarget] = useState<{ workflowId: string; title: string } | null>(null);
  const [mutatingRow, setMutatingRow] = useState(false);
  const [deletedIds, setDeletedIds] = useState<Record<string, boolean>>({});
  const [renamedMap, setRenamedMap] = useState<Record<string, string>>({});
  const attachAttemptedRef = useRef<Set<string>>(new Set());
  const onErrorChangeRef = useRef(onErrorChange);
  onErrorChangeRef.current = onErrorChange;

  useEffect(() => {
    if (!openMenuRowKey) return;
    const onPointerDown = (ev: MouseEvent) => {
      const target = ev.target as HTMLElement | null;
      if (target?.closest('[data-report-row-menu-wrap]')) return;
      setOpenMenuRowKey(null);
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setOpenMenuRowKey(null);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [openMenuRowKey]);

  async function handleConfirmRename() {
    if (!renameTarget || mutatingRow) return;
    const nextName = renameDraft.trim();
    if (!nextName) {
      notifyToast('报告名称不能为空', { tone: 'warning' });
      return;
    }
    setMutatingRow(true);
    try {
      await reportRequest(`${api}/report-workflows/${encodeURIComponent(renameTarget.workflowId)}/rename`, {
        method: 'PATCH',
        body: JSON.stringify({ name: nextName }),
      });
      setRenamedMap((prev) => ({ ...prev, [renameTarget.workflowId]: nextName }));
      notifyToast(`已重命名为「${nextName}」`, { tone: 'success' });
      setRenameTarget(null);
      refresh?.();
      reload((g) => g + 1);
    } catch (err) {
      notifyToast(humanizeReportError(err).message || '重命名失败', { tone: 'error' });
    } finally {
      setMutatingRow(false);
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget || mutatingRow) return;
    setMutatingRow(true);
    try {
      await reportRequest(`${api}/report-workflows/${encodeURIComponent(deleteTarget.workflowId)}`, {
        method: 'DELETE',
      });
      const wid = deleteTarget.workflowId;
      setDeletedIds((prev) => ({ ...prev, [wid]: true }));
      setRuns((prev) => {
        const next = prev.filter((r) => r.workflow !== wid);
        writeCachedPeriods(cacheKey, next);
        return next;
      });
      notifyToast(`已删除「${deleteTarget.title}」`, { tone: 'success' });
      setDeleteTarget(null);
      refresh?.();
      reload((g) => g + 1);
    } catch (err) {
      notifyToast(humanizeReportError(err).message || '删除报告失败', { tone: 'error' });
    } finally {
      setMutatingRow(false);
    }
  }

  const available = useMemo(
    () => projects.filter((p) => p.currentVersion && p.status !== 'disabled'),
    [projects],
  );
  const projectMap = useMemo(
    () => new Map(projects.map((item) => [item.id, item])),
    [projects],
  );
  const names = useMemo(
    () => new Map(projects.map((item) => [item.id, item.name])),
    [projects],
  );

  const handleRetryPeriods = () => {
    setPeriodsFailed(false);
    setError('');
    onErrorChangeRef.current?.(null);
    reload((g) => g + 1);
    refresh?.();
  };

  useEffect(() => () => {
    onErrorChangeRef.current?.(null);
  }, []);

  useEffect(() => {
    if (externalCreateTrigger && externalCreateTrigger > 0) {
      setCreatePreset(undefined);
      setCreating(true);
    }
  }, [externalCreateTrigger]);

  useEffect(() => {
    if (refreshTick && refreshTick > 0) {
      reload((g) => g + 1);
    }
  }, [refreshTick]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    reportRequest<{ items: Period[] }>(api + '/report-runs/editor/periods', {
      signal: controller.signal,
    })
      .then((data) => {
        if (controller.signal.aborted) return;
        const items = Array.isArray(data?.items) ? data.items : [];
        setRuns(items);
        writeCachedPeriods(cacheKey, items);
        setPeriodsLoaded(true);
        setPeriodsFailed(false);
        setError('');
        onErrorChangeRef.current?.(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        const humanized = humanizeReportError(err).message;
        setPeriodsFailed(true);
        setError(humanized);
        onErrorChangeRef.current?.(humanized);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [api, cacheKey, generation, editorId, projectId]);

  const effectiveFilter: ReportDeskStatusFilter = todoOnly
    ? 'todo'
    : statusFilter ?? localFilter;
  const effectiveQuery = externalQuery !== undefined ? externalQuery : localQuery;

  // Compute unified rows: latest period per periodic series + standalone runs + empty periodic series
  const { unifiedRows, counts } = useMemo(() => {
    const sortedRuns = [...runs].sort((a, b) => (b.updated || 0) - (a.updated || 0));
    const latestByWorkflow = new Map<string, Period>();
    const runCountByWorkflow = new Map<string, number>();
    for (const run of sortedRuns) {
      runCountByWorkflow.set(run.workflow, (runCountByWorkflow.get(run.workflow) || 0) + 1);
      if (!latestByWorkflow.has(run.workflow)) {
        latestByWorkflow.set(run.workflow, run);
      }
    }

    const rows: UnifiedStreamRow[] = [];
    const coveredWorkflows = new Set<string>();

    // First, represent every periodic series once using its latest period (1-hop into Studio with period switcher)
    for (const project of projects) {
      const latestRun = latestByWorkflow.get(project.id);
      const wfRunCount = Math.max(project.runCount || 0, runCountByWorkflow.get(project.id) || 0);
      if (latestRun) {
        coveredWorkflows.add(project.id);
        const hint = runCorrectionHint(latestRun);
        const editable = isEditableRun(latestRun);
        const simp = simplifiedRunStatus(latestRun);
        const periodLabel = formatUniformPeriodLabel(latestRun.period, latestRun.updated);
        const runNote =
          formatRunNote(latestRun) ||
          (!isRawFormatNoise(project.description || '') ? project.description || '' : '');
        rows.push({
          key: latestRun.id,
          workflowId: project.id,
          title: renamedMap[project.id] || project.name,
          note: runNote,
          summary: joinPeriodAndNote(periodLabel, runNote),
          formatTag: inferFormatTag(latestRun, project),
          periodLabel,
          periodCount: wfRunCount,
          updated: latestRun.updated || 0,
          isPeriodic: isPeriodicProject(project) || wfRunCount > 1,
          editable,
          href: studioHref(project.id, latestRun.id),
          run: latestRun,
          correctionHint: hint,
          statusLabel: simp.label,
          statusBadgeTone: simp.tone,
          rank: simp.label === '待处理' ? 0 : simp.label === '进行中' ? 1 : 2,
        });
      } else {
        coveredWorkflows.add(project.id);
        const hint = projectCorrectionHint(project);
        const isDraft = !project.currentVersion;
        const knownPeriodLabel = project.latestRun?.periodLabel || '';
        const knownStatusLabel = project.latestRun?.statusLabel || '';
        const hasKnownPeriod = Boolean(knownPeriodLabel || knownStatusLabel);

        if (periodsFailed && !hasKnownPeriod) {
          rows.push({
            key: `series:${project.id}`,
            workflowId: project.id,
            title: renamedMap[project.id] || project.name,
            note: project.description || '定期报告系列',
            summary: project.description || '定期报告系列',
            formatTag: inferFormatTag(undefined, project),
            periodLabel: '',
            periodCount: wfRunCount,
            updated: 0,
            isPeriodic: isPeriodicProject(project),
            editable: false,
            href: studioHref(project.id, project.latestRun?.id),
            correctionHint: hint,
            statusLabel: '',
            statusBadgeTone: 'warning',
            rank: project.isDue || hint ? 0 : 1,
            periodLoadFailed: true,
          });
        } else if (loading && !periodsLoaded && !hasKnownPeriod) {
          rows.push({
            key: `series:${project.id}`,
            workflowId: project.id,
            title: renamedMap[project.id] || project.name,
            note: project.description || '正在同步期次信息',
            summary: project.description || '正在同步期次信息',
            formatTag: inferFormatTag(undefined, project),
            periodLabel: '',
            periodCount: wfRunCount,
            updated: 0,
            isPeriodic: isPeriodicProject(project),
            editable: false,
            href: studioHref(project.id, project.latestRun?.id),
            correctionHint: hint,
            statusLabel: '进行中',
            statusBadgeTone: 'neutral',
            rank: project.isDue || hint ? 0 : 1,
          });
        } else {
          const isFinal =
            project.latestRun?.finalizationStatus === 'finalized' ||
            project.latestRun?.status === 'completed';
          const isTodo = Boolean(
            hint ||
              project.isDue ||
              ['blocked_data', 'awaiting_review', 'failed', 'delivery_incomplete', 'quality_incomplete'].includes(
                String(project.latestRun?.status || ''),
              ),
          );
          const periodLabel = formatUniformPeriodLabel(knownPeriodLabel);
          const fallbackNote =
            (!isRawFormatNoise(project.description || '') ? project.description : '') ||
            (hasKnownPeriod
              ? isFinal
                ? '本期已归档'
                : isTodo
                  ? '草稿待审阅'
                  : '已派发待认领'
              : isDraft
                ? '尚未派发首期'
                : '待派发首期');
          rows.push({
            key: `series:${project.id}`,
            workflowId: project.id,
            title: renamedMap[project.id] || project.name,
            note: fallbackNote,
            summary: joinPeriodAndNote(periodLabel, fallbackNote),
            formatTag: inferFormatTag(undefined, project),
            periodLabel,
            periodCount: wfRunCount,
            updated: 0,
            isPeriodic: isPeriodicProject(project),
            editable: false,
            href: studioHref(project.id, project.latestRun?.id),
            correctionHint: hint,
            statusLabel: isFinal ? '已定稿' : isTodo ? '待处理' : '进行中',
            statusBadgeTone: isFinal ? 'success' : isTodo ? 'warning' : 'neutral',
            rank: isTodo ? 0 : isFinal ? 2 : 1,
          });
        }
      }
    }

    // Next, include any standalone/adhoc runs whose workflow is not in `projects`
    for (const run of sortedRuns) {
      if (coveredWorkflows.has(run.workflow)) continue;
      const project = projectMap.get(run.workflow);
      const hint = runCorrectionHint(run);
      const editable = isEditableRun(run);
      const simp = simplifiedRunStatus(run);
      const periodLabel = formatUniformPeriodLabel(run.period, run.updated);
      const standaloneNote = formatRunNote(run);
      rows.push({
        key: run.id,
        workflowId: run.workflow,
        title: renamedMap[run.workflow] || names.get(run.workflow) || run.workflow,
        note: standaloneNote,
        summary: joinPeriodAndNote(periodLabel, standaloneNote),
        formatTag: inferFormatTag(run, project),
        periodLabel,
        periodCount: runCountByWorkflow.get(run.workflow) || 1,
        updated: run.updated || 0,
        isPeriodic: isPeriodicProject(project),
        editable,
        href: studioHref(run.workflow, run.id),
        run,
        correctionHint: hint,
        statusLabel: simp.label,
        statusBadgeTone: simp.tone,
        rank: simp.label === '待处理' ? 0 : simp.label === '进行中' ? 1 : 2,
      });
    }

    const activeRows = rows.filter((row) => !deletedIds[row.workflowId]);
    let todo = 0;
    let inProgress = 0;
    let series = 0;
    let finalized = 0;
    for (const row of activeRows) {
      if (row.statusLabel === '待处理' || row.correctionHint) {
        todo += 1;
      } else if (row.statusLabel === '已定稿') {
        finalized += 1;
      } else if (row.statusLabel === '进行中') {
        inProgress += 1;
      }
      if (row.isPeriodic) series += 1;
    }

    return {
      unifiedRows: activeRows,
      counts: { all: activeRows.length, todo, inProgress, series, finalized },
    };
  }, [runs, projects, projectMap, names, periodsFailed, periodsLoaded, loading, deletedIds, renamedMap]);

  const onCountsChangeRef = useRef(onCountsChange);
  onCountsChangeRef.current = onCountsChange;

  useEffect(() => {
    onCountsChangeRef.current?.(counts);
  }, [counts]);

  function start(preset?: ReportCreatePreset) {
    setCreatePreset(preset);
    setCreating(true);
  }

  function startFromRun(run: Period) {
    start({ mode: 'history', workflowId: run.workflow, sourceRunId: run.id });
  }

  function handleCreated(result: Period) {
    setCreating(false);
    reload((g) => g + 1);
    refresh?.();
    window.location.hash = studioHref(result.workflow, result.id);
  }

  function canReuse(run: Period) {
    return (
      run.final !== 'invalidated' &&
      run.artifacts.some((name) => /\.(docx|pptx|xlsx)$/i.test(name))
    );
  }

  const visible = useMemo(() => {
    const q = effectiveQuery.trim().toLowerCase();
    return unifiedRows
      .filter((row) => {
        if (effectiveFilter === 'todo') {
          if (row.statusLabel !== '待处理' && !row.correctionHint) return false;
        } else if (effectiveFilter === 'in_progress') {
          if (row.statusLabel !== '进行中') return false;
        } else if (effectiveFilter === 'series') {
          if (!row.isPeriodic) return false;
        } else if (effectiveFilter === 'finalized') {
          if (row.statusLabel !== '已定稿') return false;
        }
        if (kindFilter === 'series' && !row.isPeriodic) return false;
        if (kindFilter === 'standalone' && row.isPeriodic) return false;
        if (!q) return true;
        const text = [
          row.title,
          row.periodLabel,
          row.summary,
          ...(row.run?.artifacts || []),
        ].join(' ');
        return text.toLowerCase().includes(q);
      })
      .sort((a, b) => {
        if (effectiveFilter === 'all') {
          const rankDiff = a.rank - b.rank;
          if (rankDiff !== 0) return rankDiff;
        }
        return b.updated - a.updated;
      });
  }, [unifiedRows, effectiveFilter, kindFilter, effectiveQuery]);

  // 1-Hop Direct-to-Studio resolution (handles both explicit editorId and projectId studioMode)
  const inStudio = Boolean(editorId || (studioMode && projectId));
  const studioWorkflowId = useMemo(() => {
    if (projectId) return projectId;
    if (editorId) {
      const found = runs.find((r) => r.id === editorId);
      if (found) return found.workflow;
    }
    return '';
  }, [projectId, editorId, runs]);

  const seriesRuns = useMemo(() => {
    if (!studioWorkflowId) return [];
    return runs
      .filter((r) => r.workflow === studioWorkflowId)
      .sort((a, b) => (b.updated || 0) - (a.updated || 0));
  }, [runs, studioWorkflowId]);

  const matchedEditorRun = useMemo(() => {
    if (!inStudio) return undefined;
    if (editorId) {
      return runs.find((r) => r.id === editorId && (!projectId || r.workflow === projectId));
    }
    return (
      seriesRuns.find((r) => r.status !== 'cancelled' && r.final !== 'invalidated') ||
      seriesRuns[0]
    );
  }, [inStudio, editorId, projectId, runs, seriesRuns]);

  const activeStudioRunId = matchedEditorRun?.id || editorId || '';

  useEffect(() => {
    setAttachError('');
  }, [activeStudioRunId, studioWorkflowId]);

  useEffect(() => {
    if (!inStudio || loading || !matchedEditorRun || matchedEditorRun.editor) return;
    if (attachAttemptedRef.current.has(matchedEditorRun.id)) return;
    attachAttemptedRef.current.add(matchedEditorRun.id);
    let cancelled = false;
    setAttachError('');
    setAttachingId(matchedEditorRun.id);
    openRunInEditor(api, matchedEditorRun.id)
      .then((hydrated) => {
        if (cancelled) return;
        setRuns((prev) => prev.map((item) => (item.id === hydrated.id ? hydrated : item)));
      })
      .catch((err) => {
        if (cancelled) return;
        setAttachError(humanizeReportError(err).message);
      })
      .finally(() => {
        if (!cancelled) setAttachingId('');
      });
    return () => {
      cancelled = true;
    };
  }, [api, inStudio, loading, matchedEditorRun]);

  if (inStudio) {
    const workflowTitle =
      names.get(studioWorkflowId) ||
      (matchedEditorRun ? names.get(matchedEditorRun.workflow) || matchedEditorRun.workflow : studioWorkflowId) ||
      '文档工作室';
    const handleSelectStudioRun = (nextRunId: string) => {
      if (!studioWorkflowId || !nextRunId) return;
      window.location.hash = studioHref(studioWorkflowId, nextRunId);
    };

    if (matchedEditorRun?.editor) {
      return (
        <>
          <ReportEditor
            key={matchedEditorRun.id}
            initial={matchedEditorRun}
            api={api}
            title={workflowTitle}
            seriesHeader={{
              workflowName: workflowTitle,
              runs: seriesRuns.length ? seriesRuns : [matchedEditorRun],
              activeRunId: matchedEditorRun.id,
              onSelectRun: handleSelectStudioRun,
              onOpenGovernance: () =>
                onOpenGovernance?.(matchedEditorRun.workflow, matchedEditorRun.id),
              onTriggerPeriod: onTriggerPeriod
                ? () => onTriggerPeriod(matchedEditorRun.workflow)
                : undefined,
            }}
          />
          <ReportCreateModal
            open={creating}
            base={base}
            projects={projects}
            runs={runs}
            preset={createPreset}
            onClose={() => setCreating(false)}
            onCreated={handleCreated}
            onQuickCreateSeries={onQuickCreateSeries}
          />
        </>
      );
    }

    if (
      loading ||
      (matchedEditorRun && (attachingId === matchedEditorRun.id || (!attachError && !matchedEditorRun.editor)))
    ) {
      return <StateView variant="loading" layout="split" title="正在打开文档工作室…" />;
    }

    // Calm Studio shell empty/guidance state when a periodic series has no editable period yet
    return (
      <div className="rwb-re-studio rwb-stack-md" data-studio-empty-shell="">
        <header className="rwb-report-toolbar rwb-re-studio-bar">
          <div className="rwb-action-row rwb-re-title-group">
            <a className="rwb-re-back-link" href="#/reports" data-tooltip="返回报告列表">
              <ShellIcon name="arrowLeft" />
              <span>返回</span>
            </a>
            <h1 className="rwb-re-doc-title" data-tooltip={workflowTitle}>
              {workflowTitle}
            </h1>
            <Badge size="sm" tone="neutral">待首期</Badge>
          </div>
          <div className="rwb-action-row rwb-re-bar-controls">
            {onOpenGovernance && studioWorkflowId ? (
              <Button
                size="sm"
                variant="ghost"
                data-studio-open-governance=""
                onClick={() => onOpenGovernance(studioWorkflowId, activeStudioRunId || undefined)}
              >
                <ShellIcon name="settings" />
                <span>流程与治理</span>
              </Button>
            ) : null}
          </div>
        </header>

        <StateView
          variant={attachError || error ? 'error' : 'empty'}
          title={attachError || error || '该定期系列尚无可编辑期次'}
          action={
            <div className="rwb-action-row">
              {onTriggerPeriod && studioWorkflowId ? (
                <Button
                  size="sm"
                  variant="primary"
                  data-report-trigger=""
                  onClick={() => onTriggerPeriod(studioWorkflowId)}
                >
                  派发本期
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                onClick={() => start({ mode: 'upload', workflowId: studioWorkflowId || undefined })}
              >
                上传原稿
              </Button>
              {onOpenGovernance && studioWorkflowId ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => onOpenGovernance(studioWorkflowId, activeStudioRunId || undefined)}
                >
                  打开流程与治理
                </Button>
              ) : null}
              {attachError ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    if (activeStudioRunId) attachAttemptedRef.current.delete(activeStudioRunId);
                    setAttachError('');
                    reload((g) => g + 1);
                  }}
                >
                  重试
                </Button>
              ) : null}
            </div>
          }
        >
          <p>派发新一期交由外部 Harness 生产，或直接上传本地原稿在文档工作室开始编辑。</p>
        </StateView>

        <ReportCreateModal
          open={creating}
          base={base}
          projects={projects}
          runs={runs}
          preset={createPreset}
          onClose={() => setCreating(false)}
          onCreated={handleCreated}
          onQuickCreateSeries={onQuickCreateSeries}
        />
      </div>
    );
  }

  if (library) {
    return (
      <div className="rwb-rd-shell rwb-stack-md">
        <div className="rwb-rep-assets-bar">
          <SegmentedControl
            label="观点复盘模式"
            hideLegend
            size="sm"
            value={knowledgeMode}
            onChange={(v) => setKnowledgeMode(v as 'search' | 'viewpoints')}
            options={[
              { value: 'viewpoints', label: '跨期观点' },
              { value: 'search', label: '全文检索' },
            ]}
          />
        </div>
        <ReportLibraryInsightsSection mode={knowledgeMode} projectNames={names} />
      </div>
    );
  }

  return (
    <div className="rwb-rd-shell rwb-stack-md">
      {!hideHeader ? (
        <header className="rwb-rd-page-head">
          <div className="rwb-rd-page-title">
            <h1>{todoOnly ? '待处理' : '报告'}</h1>
            <span className="rwb-rd-page-count">{todoOnly ? counts.todo : counts.all}</span>
          </div>
          <div className="rwb-rd-bar-right">
            {!todoOnly && (
              <SegmentedControl
                label="状态筛选"
                hideLegend
                size="sm"
                value={effectiveFilter}
                onChange={(v) => setLocalFilter(v as ReportDeskStatusFilter)}
                options={[
                  { value: 'all', label: '全部' },
                  { value: 'todo', label: counts.todo ? `待处理 ${counts.todo}` : '待处理' },
                  { value: 'series', label: '定期' },
                  { value: 'finalized', label: '已定稿' },
                ]}
              />
            )}
            <input
              type="search"
              className="rwb-rd-search-input"
              aria-label="搜索报告和期次"
              placeholder="搜索报告或期次..."
              value={effectiveQuery}
              onChange={(e) => setLocalQuery(e.target.value)}
            />
            {(todoOnly || effectiveFilter === 'todo' || counts.todo > 0) && (
              <Button
                size="sm"
                variant="secondary"
                data-open-correction-scan=""
                onClick={() => setCorrectionScanOpen(true)}
              >
                更正影响扫描
              </Button>
            )}
            <Button
              size="sm"
              variant="primary"
              data-report-unified-create=""
              onClick={() => start()}
            >
              <ShellIcon name="plus" />
              <span>新建报告</span>
            </Button>
            <RefreshButton
              iconOnly
              size="sm"
              loading={loading}
              onClick={() => {
                reload((g) => g + 1);
                refresh?.();
              }}
            />
          </div>
        </header>
      ) : null}

      {!suppressErrorBanner && error ? (
        <StatusBanner
          tone="danger"
          data-report-error-banner=""
          actions={
            <Button size="sm" onClick={handleRetryPeriods}>
              重试
            </Button>
          }
        >
          {error}
        </StatusBanner>
      ) : null}

      {loading && !runs.length && !projects.length ? (
        <StateView variant="loading" layout="table" title="正在获取报告" />
      ) : !error && !visible.length ? (
        <StateView
          variant="empty"
          title={effectiveQuery || effectiveFilter !== 'all' ? '没有匹配的报告' : '暂无报告'}
          action={
            <Button
              variant="primary"
              size="sm"
              data-report-unified-create=""
              onClick={() => start({ mode: 'scratch' })}
            >
              新建报告
            </Button>
          }
        >
          <p>
            {effectiveQuery || effectiveFilter !== 'all'
              ? '清空筛选条件，或直接新建一份报告。'
              : '支持空白起草与全站汇稿、上传原稿改写，或新建定期报告系列。'}
          </p>
        </StateView>
      ) : viewMode === 'gallery' ? (
        (() => {
          const isTodoRow = (row: UnifiedStreamRow) =>
            Boolean(row.periodLoadFailed || row.correctionHint || row.rank === 0);
          const todoRows = visible.filter(isTodoRow);
          const otherRows = visible.filter((row) => !isTodoRow(row));
          const shouldGroup =
            effectiveFilter === 'all' &&
            !effectiveQuery.trim() &&
            todoRows.length > 0 &&
            otherRows.length > 0;
          const groups = shouldGroup
            ? [
                { id: 'todo', label: '需要处理', rows: todoRows },
                { id: 'all', label: '全部报告', rows: otherRows },
              ]
            : [{ id: 'single', label: effectiveFilter === 'todo' ? '需要处理' : '', rows: visible }];

          const renderCard = (row: UnifiedStreamRow) => (
            <article
              key={row.key}
              className={`rwb-rd-gallery-card${row.periodLoadFailed ? ' is-period-failed' : ''}${
                openMenuRowKey === row.key ? ' is-menu-open' : ''
              }`}
              data-report-stream-row={row.workflowId}
            >
              <div className="rwb-rd-gallery-head">
                <a className="rwb-rd-gallery-head-link" href={row.href}>
                  <span
                    className={`rwb-rd-thumb-fmt is-${FORMAT_VISUAL[row.formatTag].tone}`}
                    data-report-format-icon={row.formatTag}
                  >
                    <ShellIcon name={FORMAT_VISUAL[row.formatTag].icon} />
                    <span>{row.formatTag}</span>
                  </span>
                  <span className="rwb-rd-thumb-dot" aria-hidden="true">·</span>
                  <span className="rwb-rd-thumb-tag">
                    {row.isPeriodic ? '定期系列' : '专题报告'}
                  </span>
                </a>
                <div className="rwb-rd-row-menu-wrap" data-report-row-menu-wrap="">
                  <button
                    type="button"
                    className={`rwb-rd-row-menu-btn${openMenuRowKey === row.key ? ' is-open' : ''}`}
                    aria-label={`操作 ${row.title}`}
                    aria-expanded={openMenuRowKey === row.key}
                    data-report-row-menu-trigger={row.workflowId}
                    onClick={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      setOpenMenuRowKey((prev) => (prev === row.key ? null : row.key));
                    }}
                  >
                    <ShellIcon name="more" />
                  </button>
                  {openMenuRowKey === row.key && (
                    <div className="rwb-rd-row-menu" role="menu" data-report-row-menu="">
                      <a
                        role="menuitem"
                        className="rwb-rd-row-menu-item"
                        href={row.href}
                        onClick={() => setOpenMenuRowKey(null)}
                      >
                        打开工作室
                      </a>
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-rd-row-menu-item"
                        data-report-row-rename={row.workflowId}
                        onClick={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          setOpenMenuRowKey(null);
                          setRenameTarget({ workflowId: row.workflowId, title: row.title });
                          setRenameDraft(row.title);
                        }}
                      >
                        重命名
                      </button>
                      <div className="rwb-rd-row-menu-sep" role="separator" />
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-rd-row-menu-item is-danger"
                        data-report-row-delete={row.workflowId}
                        onClick={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          setOpenMenuRowKey(null);
                          setDeleteTarget({ workflowId: row.workflowId, title: row.title });
                        }}
                      >
                        删除报告
                      </button>
                    </div>
                  )}
                </div>
              </div>
              <a className="rwb-rd-doc-link rwb-rd-gallery-link" href={row.href}>
                <div className="rwb-rd-gallery-body">
                  <strong
                    className="rwb-rd-gallery-title"
                    title={row.title.length > 26 ? row.title : undefined}
                  >
                    {row.title}
                  </strong>
                  {row.note ? (
                    <span className="rwb-rd-gallery-desc rwb-ellipsis">
                      {row.note}
                    </span>
                  ) : null}
                </div>
                {!row.periodLoadFailed ? (
                  <div className="rwb-rd-gallery-foot">
                    <span className="rwb-rd-cell-period">
                      {row.periodLabel || '待派发'}
                      {row.isPeriodic && row.periodCount > 1 ? (
                        <span className="rwb-rd-period-count"> · {row.periodCount}期</span>
                      ) : null}
                    </span>
                    <span className="rwb-rd-doc-status">
                      {row.correctionHint ? (
                        <span
                          className={`rwb-rep-correction-hint is-${row.correctionHint.tone}`}
                          data-report-correction-hint={row.correctionHint.kind}
                        >
                          {row.correctionHint.label}
                        </span>
                      ) : row.statusLabel ? (
                        <Badge size="sm" tone={row.statusBadgeTone}>
                          {row.statusLabel}
                        </Badge>
                      ) : null}
                    </span>
                  </div>
                ) : null}
              </a>
              {row.periodLoadFailed ? (
                <div className="rwb-rd-gallery-retry-wrap">
                  <button
                    type="button"
                    className="rwb-rd-period-retry"
                    data-retry-periods=""
                    onClick={handleRetryPeriods}
                  >
                    期次加载失败 · 点击重试
                  </button>
                </div>
              ) : null}
            </article>
          );

          return (
            <section
              className="rwb-rd-gallery-shell"
              data-report-view-canvas="gallery"
              aria-label="报告卡片画廊"
            >
              {groups.map((grp) => (
                <div key={grp.id} className="rwb-rd-group">
                  {grp.label ? (
                    <div className="rwb-rd-group-head">
                      <span>{grp.label}</span>
                      <span className="rwb-rd-group-count">{grp.rows.length}</span>
                    </div>
                  ) : null}
                  <div className="rwb-rd-gallery-grid">{grp.rows.map(renderCard)}</div>
                </div>
              ))}
            </section>
          );
        })()
      ) : (
        (() => {
          const isTodoRow = (row: UnifiedStreamRow) =>
            Boolean(row.periodLoadFailed || row.correctionHint || row.rank === 0);
          const todoRows = visible.filter(isTodoRow);
          const otherRows = visible.filter((row) => !isTodoRow(row));
          const shouldGroup =
            effectiveFilter === 'all' &&
            !effectiveQuery.trim() &&
            todoRows.length > 0 &&
            otherRows.length > 0;
          const groups = shouldGroup
            ? [
                { id: 'todo', label: '需要处理', rows: todoRows },
                { id: 'all', label: '全部报告', rows: otherRows },
              ]
            : [{ id: 'single', label: '', rows: visible }];

          const renderRow = (row: UnifiedStreamRow) => {
            const fmtMeta = FORMAT_VISUAL[row.formatTag];
            return (
              <div
                key={row.key}
                className={`rwb-rd-doc-row${row.periodLoadFailed ? ' is-period-failed' : ''}${
                  openMenuRowKey === row.key ? ' is-menu-open' : ''
                }`}
                data-report-stream-row={row.workflowId}
              >
                <a className="rwb-rd-doc-link" href={row.href}>
                  <span className="rwb-rd-doc-title-cell">
                    <span
                      className={`rwb-rd-fmt-icon is-${fmtMeta.tone}`}
                      data-report-format-icon={row.formatTag}
                      aria-label={fmtMeta.label}
                    >
                      <ShellIcon name={fmtMeta.icon} />
                    </span>
                    <span className="rwb-rd-doc-main">
                      <strong
                        className="rwb-rd-doc-title rwb-ellipsis"
                        title={row.title.length > 42 ? row.title : undefined}
                      >
                        {row.title}
                      </strong>
                      {row.note ? (
                        <span className="rwb-rd-doc-summary rwb-ellipsis">{row.note}</span>
                      ) : null}
                    </span>
                  </span>
                  <span className="rwb-rd-cell-kind">
                    <span>{row.isPeriodic ? '定期系列' : '专题报告'}</span>
                    <span className="rwb-rd-kind-fmt">· {row.formatTag}</span>
                  </span>
                  <span className="rwb-rd-cell-period">
                    {row.periodLabel || '—'}
                    {row.isPeriodic && row.periodCount > 1 ? (
                      <span className="rwb-rd-period-count"> · {row.periodCount}期</span>
                    ) : null}
                  </span>
                  {!row.periodLoadFailed ? (
                    <div className="rwb-rd-doc-meta">
                      <span className="rwb-rd-doc-status">
                        {row.correctionHint ? (
                          <span
                            className={`rwb-rep-correction-hint is-${row.correctionHint.tone}`}
                            data-report-correction-hint={row.correctionHint.kind}
                          >
                            {row.correctionHint.label}
                          </span>
                        ) : row.statusLabel ? (
                          <Badge size="sm" tone={row.statusBadgeTone}>
                            {row.statusLabel}
                          </Badge>
                        ) : null}
                      </span>
                    </div>
                  ) : (
                    <span className="rwb-rd-doc-meta" />
                  )}
                </a>
                {row.periodLoadFailed ? (
                  <button
                    type="button"
                    className="rwb-rd-period-retry"
                    data-retry-periods=""
                    onClick={handleRetryPeriods}
                  >
                    期次加载失败 · 点击重试
                  </button>
                ) : null}
                <div className="rwb-rd-row-menu-wrap" data-report-row-menu-wrap="">
                  <button
                    type="button"
                    className={`rwb-rd-row-menu-btn${openMenuRowKey === row.key ? ' is-open' : ''}`}
                    aria-label={`操作 ${row.title}`}
                    aria-expanded={openMenuRowKey === row.key}
                    data-report-row-menu-trigger={row.workflowId}
                    onClick={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      setOpenMenuRowKey((prev) => (prev === row.key ? null : row.key));
                    }}
                  >
                    <ShellIcon name="more" />
                  </button>
                  {openMenuRowKey === row.key && (
                    <div className="rwb-rd-row-menu" role="menu" data-report-row-menu="">
                      <a
                        role="menuitem"
                        className="rwb-rd-row-menu-item"
                        href={row.href}
                        onClick={() => setOpenMenuRowKey(null)}
                      >
                        打开工作室
                      </a>
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-rd-row-menu-item"
                        data-report-row-rename={row.workflowId}
                        onClick={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          setOpenMenuRowKey(null);
                          setRenameTarget({ workflowId: row.workflowId, title: row.title });
                          setRenameDraft(row.title);
                        }}
                      >
                        重命名
                      </button>
                      <div className="rwb-rd-row-menu-sep" role="separator" />
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-rd-row-menu-item is-danger"
                        data-report-row-delete={row.workflowId}
                        onClick={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          setOpenMenuRowKey(null);
                          setDeleteTarget({ workflowId: row.workflowId, title: row.title });
                        }}
                      >
                        删除报告
                      </button>
                    </div>
                  )}
                </div>
              </div>
            );
          };

          return (
            <section
              className="rwb-rd-stream-sec rwb-rd-centered"
              data-report-view-canvas="list"
              aria-label="文档列表"
            >
              <div className="rwb-rd-table-head" aria-hidden="true">
                <span>报告名称</span>
                <span>类型与格式</span>
                <span className="is-right">最新期次</span>
                <span className="is-right">状态</span>
                <span />
              </div>
              {groups.map((grp) => (
                <div key={grp.id} className="rwb-rd-group">
                  {grp.label ? (
                    <div className="rwb-rd-group-head">
                      <span>{grp.label}</span>
                      <span className="rwb-rd-group-count">{grp.rows.length}</span>
                    </div>
                  ) : null}
                  <div className="rwb-rd-stream">{grp.rows.map(renderRow)}</div>
                </div>
              ))}
            </section>
          );
        })()
      )}

      <ReportCreateModal
        open={creating}
        base={base}
        projects={projects}
        runs={runs}
        preset={createPreset}
        onClose={() => setCreating(false)}
        onCreated={handleCreated}
        onQuickCreateSeries={onQuickCreateSeries}
      />

      <GlassModal
        open={Boolean(renameTarget)}
        size="sm"
        title="重命名报告"
        onClose={() => {
          if (!mutatingRow) setRenameTarget(null);
        }}
        footer={
          <div className="rwb-action-row">
            <Button
              size="sm"
              variant="ghost"
              disabled={mutatingRow}
              onClick={() => setRenameTarget(null)}
            >
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              pending={mutatingRow}
              data-report-rename-confirm=""
              onClick={() => void handleConfirmRename()}
            >
              保存
            </Button>
          </div>
        }
      >
        <div className="rwb-stack-sm">
          <label className="rwb-field">
            <span>报告名称</span>
            <input
              className="rwb-input"
              autoFocus
              maxLength={160}
              disabled={mutatingRow}
              value={renameDraft}
              onChange={(e) => setRenameDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void handleConfirmRename();
                }
              }}
            />
          </label>
        </div>
      </GlassModal>

      <GlassModal
        open={Boolean(deleteTarget)}
        size="sm"
        title="删除报告"
        onClose={() => {
          if (!mutatingRow) setDeleteTarget(null);
        }}
        footer={
          <div className="rwb-action-row">
            <Button
              size="sm"
              variant="ghost"
              disabled={mutatingRow}
              onClick={() => setDeleteTarget(null)}
            >
              取消
            </Button>
            <Button
              size="sm"
              variant="danger"
              pending={mutatingRow}
              data-report-delete-confirm=""
              onClick={() => void handleConfirmDelete()}
            >
              删除
            </Button>
          </div>
        }
      >
        <p className="rwb-muted-sm">
          确定删除「{deleteTarget?.title}」及其全部期次草稿与配套底稿？此操作不可撤销。
        </p>
      </GlassModal>

      <ReportCorrectionCenterModal
        open={correctionScanOpen}
        api={api}
        onClose={() => setCorrectionScanOpen(false)}
        onApplied={() => {
          reload((g) => g + 1);
          refresh?.();
        }}
        onDerivedRevision={(newRunId, workflowId) => {
          setCorrectionScanOpen(false);
          refresh?.();
          window.location.hash = studioHref(workflowId, newRunId);
        }}
        onJumpToDelivery={(runId, workflowId) => {
          setCorrectionScanOpen(false);
          window.location.hash = studioHref(workflowId, runId);
        }}
      />
    </div>
  );
}
