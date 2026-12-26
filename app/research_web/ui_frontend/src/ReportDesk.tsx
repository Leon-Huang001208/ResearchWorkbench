import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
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

export type ReportDeskStatusFilter = 'all' | 'todo' | 'series' | 'finalized';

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

function statusTone(
  run: Period,
): 'neutral' | 'info' | 'success' | 'warning' | 'danger' {
  if (run.final === 'finalized' || run.status === 'completed') return 'success';
  if (run.status === 'failed' || run.final === 'invalidated') return 'danger';
  if (
    run.status === 'blocked_data' ||
    run.status === 'delivery_incomplete' ||
    run.status === 'quality_incomplete' ||
    run.status === 'revision_requested'
  ) {
    return 'warning';
  }
  if (
    run.status === 'awaiting_review' ||
    run.status === 'running' ||
    run.status === 'editing'
  ) {
    return 'info';
  }
  return 'neutral';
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

function formatRunSummary(run: Period): string {
  if (run.notes && run.notes.trim()) return run.notes.trim();
  const missing = run.missing || [];
  if (missing.length > 0) {
    const blockCount = missing.filter((m) => String(m).startsWith('block:')).length;
    const readable = missing.map(humanizeGapItem).filter(Boolean);
    if (blockCount > 0) readable.unshift(`待补齐 ${blockCount} 个章节`);
    if (readable.length > 0) return readable.slice(0, 2).join(' · ');
  }
  if (run.artifacts.length > 0) {
    const names = run.artifacts.slice(0, 2).join('、');
    const suffix = run.artifacts.length > 2 ? ` 等 ${run.artifacts.length} 项` : '';
    return `${names}${suffix}`;
  }
  if (run.status === 'cancelled') return '已取消';
  if (run.status === 'failed') return '执行异常，点击查看详情或重跑';
  return '';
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
  return Boolean(
    project.scheduleEnabled ||
      (project.scheduleKind && project.scheduleKind !== 'manual') ||
      (project.currentVersion && project.currentVersion > 0) ||
      (project.runCount && project.runCount > 1),
  );
}

interface UnifiedStreamRow {
  key: string;
  workflowId: string;
  title: string;
  summary: string;
  periodLabel: string;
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
  externalQuery?: string;
  refreshTick?: number;
  base: string;
  refresh?: () => void;
  externalCreateTrigger?: number;
  onCountsChange?: (counts: { all: number; todo: number; series: number; finalized: number }) => void;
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
  const attachAttemptedRef = useRef<Set<string>>(new Set());
  const onErrorChangeRef = useRef(onErrorChange);
  onErrorChangeRef.current = onErrorChange;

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
    for (const run of sortedRuns) {
      if (!latestByWorkflow.has(run.workflow)) {
        latestByWorkflow.set(run.workflow, run);
      }
    }

    const rows: UnifiedStreamRow[] = [];
    const coveredWorkflows = new Set<string>();

    // First, represent every periodic series once using its latest period (1-hop into Studio with period switcher)
    for (const project of projects) {
      const latestRun = latestByWorkflow.get(project.id);
      if (latestRun) {
        coveredWorkflows.add(project.id);
        const hint = runCorrectionHint(latestRun);
        const editable = isEditableRun(latestRun);
        rows.push({
          key: latestRun.id,
          workflowId: project.id,
          title: project.name,
          summary: formatRunSummary(latestRun) || project.description || '',
          periodLabel:
            latestRun.period || new Date(latestRun.updated * 1000).toLocaleDateString('zh-CN'),
          updated: latestRun.updated || 0,
          isPeriodic: isPeriodicProject(project),
          editable,
          href: studioHref(project.id, latestRun.id),
          run: latestRun,
          correctionHint: hint,
          statusLabel:
            latestRun.final === 'finalized'
              ? '已定稿'
              : statuses[latestRun.status] || latestRun.status,
          statusBadgeTone: statusTone(latestRun),
          rank: bucketRank(latestRun),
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
            title: project.name,
            summary: project.description || '',
            periodLabel: '',
            updated: 0,
            isPeriodic: isPeriodicProject(project) || true,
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
            title: project.name,
            summary: project.description || '',
            periodLabel: '',
            updated: 0,
            isPeriodic: isPeriodicProject(project) || true,
            editable: false,
            href: studioHref(project.id, project.latestRun?.id),
            correctionHint: hint,
            statusLabel: '加载中',
            statusBadgeTone: 'neutral',
            rank: project.isDue || hint ? 0 : 2,
          });
        } else {
          rows.push({
            key: `series:${project.id}`,
            workflowId: project.id,
            title: project.name,
            summary:
              project.description ||
              (hasKnownPeriod
                ? ''
                : isDraft
                  ? '待发布规范并派发首期'
                  : '点击进入工作室或派发首期'),
            periodLabel: knownPeriodLabel || '—',
            updated: 0,
            isPeriodic: true,
            editable: false,
            href: studioHref(project.id, project.latestRun?.id),
            correctionHint: hint,
            statusLabel: knownStatusLabel || (isDraft ? '草稿' : '待首期'),
            statusBadgeTone: project.isDue ? 'warning' : 'neutral',
            rank: project.isDue || hint ? 0 : 2,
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
      rows.push({
        key: run.id,
        workflowId: run.workflow,
        title: names.get(run.workflow) || run.workflow,
        summary: formatRunSummary(run),
        periodLabel: run.period || new Date(run.updated * 1000).toLocaleDateString('zh-CN'),
        updated: run.updated || 0,
        isPeriodic: isPeriodicProject(project),
        editable,
        href: studioHref(run.workflow, run.id),
        run,
        correctionHint: hint,
        statusLabel:
          run.final === 'finalized' ? '已定稿' : statuses[run.status] || run.status,
        statusBadgeTone: statusTone(run),
        rank: bucketRank(run),
      });
    }

    let todo = 0;
    let series = 0;
    let finalized = 0;
    for (const row of rows) {
      if (row.correctionHint || (row.run && bucket(row.run) === 'todo') || (!row.run && row.rank === 0)) {
        todo += 1;
      }
      if (row.isPeriodic) series += 1;
      if (row.run && (row.run.final === 'finalized' || row.run.status === 'completed')) {
        finalized += 1;
      }
    }

    return {
      unifiedRows: rows,
      counts: { all: rows.length, todo, series, finalized },
    };
  }, [runs, projects, projectMap, names, periodsFailed, periodsLoaded, loading]);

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
          const isTodo = Boolean(
            row.correctionHint ||
              (row.run ? bucket(row.run) === 'todo' : row.rank === 0),
          );
          if (!isTodo) return false;
        } else if (effectiveFilter === 'series') {
          if (!row.isPeriodic) return false;
        } else if (effectiveFilter === 'finalized') {
          if (!row.run || (row.run.final !== 'finalized' && row.run.status !== 'completed')) {
            return false;
          }
        }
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
  }, [unifiedRows, effectiveFilter, effectiveQuery]);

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
      ) : (
        <section className="rwb-rd-stream-sec" aria-label="文档列表">
          <div className="rwb-rd-stream">
            {visible.map((row) => (
              <div
                key={row.key}
                className={`rwb-rd-doc-row${row.periodLoadFailed ? ' is-period-failed' : ''}`}
                data-report-stream-row={row.workflowId}
              >
                <a className="rwb-rd-doc-link" href={row.href}>
                  <span className="rwb-rd-doc-icon" aria-hidden="true">
                    <ShellIcon
                      name={row.isPeriodic ? 'calendar' : row.editable ? 'compose' : 'document'}
                    />
                  </span>
                  <div className="rwb-rd-doc-main">
                    <strong className="rwb-ellipsis" data-tooltip={row.title}>
                      {row.title}
                    </strong>
                    {row.isPeriodic && <span className="rwb-rd-series-tag">定期</span>}
                    {row.summary && (
                      <span className="rwb-rd-doc-summary rwb-ellipsis" data-tooltip={row.summary}>
                        {row.summary}
                      </span>
                    )}
                  </div>
                  {!row.periodLoadFailed ? (
                    <div className="rwb-rd-doc-meta">
                      {row.periodLabel ? (
                        <span className="rwb-rd-cell-period">{row.periodLabel}</span>
                      ) : null}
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
                  <button
                    type="button"
                    className="rwb-rd-period-retry"
                    data-retry-periods=""
                    onClick={handleRetryPeriods}
                  >
                    期次加载失败 · 点击重试
                  </button>
                ) : null}
                <div className="rwb-rd-doc-actions">
                  <a className="rwb-rd-action-link" href={row.href}>
                    {row.editable ? '编辑' : '打开'}
                  </a>
                  {row.run && canReuse(row.run) && available.some((p) => p.id === row.workflowId) && (
                    <Button size="sm" variant="ghost" onClick={() => startFromRun(row.run!)}>
                      新一期
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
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
