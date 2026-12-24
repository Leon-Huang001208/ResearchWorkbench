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
import './styles/report-editor.css';

function isEditableRun(run: Period): boolean {
  if (typeof run.editable === 'boolean') return run.editable;
  return Boolean(
    run.editor ||
      (run.artifacts || []).some((name) => /\.(docx|pptx|xlsx|md|markdown)$/i.test(name)),
  );
}

function periodHref(run: Period) {
  const params = new URLSearchParams({ run: run.id, tab: 'production' });
  if (isEditableRun(run)) params.set('view', 'edit');
  return '#/reports/' + encodeURIComponent(run.workflow) + '?' + params;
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

const creationLabels: Record<string, string> = {
  scratch: '起草',
  upload: '原稿',
  template: '模板',
  research: '汇稿',
  history: '续写',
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
  if (/citation_invalid|invalidated|reference_invalid/i.test(s)) return '引用失效，请核对来源';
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

function formatArtifactTypes(artifacts: string[]): string {
  const exts = new Set<string>();
  for (const name of artifacts || []) {
    const m = name.toLowerCase().match(/\.([a-z0-9]{2,5})$/);
    if (m) exts.add(m[1].toUpperCase());
  }
  return [...exts].slice(0, 4).join(' · ');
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

export function ReportDesk({
  projects,
  library,
  todoOnly,
  editorId,
  projectId,
  base,
  refresh,
  externalCreateTrigger,
  onCountsChange,
}: {
  projects: ReportProjectSummary[];
  library?: boolean;
  todoOnly?: boolean;
  editorId?: string;
  projectId?: string;
  base: string;
  refresh?: () => void;
  externalCreateTrigger?: number;
  onCountsChange?: (counts: { all: number; todo: number }) => void;
}) {
  const [runs, setRuns] = useState<Period[]>([]);
  const [loading, setLoading] = useState(true);
  const [generation, reload] = useState(0);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('all');
  const [knowledgeMode, setKnowledgeMode] = useState<'search' | 'viewpoints'>('search');
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [createPreset, setCreatePreset] = useState<ReportCreatePreset | undefined>(undefined);
  const [attachingId, setAttachingId] = useState('');
  const [attachError, setAttachError] = useState('');
  const attachAttemptedRef = useRef<Set<string>>(new Set());
  const available = projects.filter((p) => p.currentVersion && p.status !== 'disabled');
  const names = useMemo(() => new Map(projects.map((item) => [item.id, item.name])), [projects]);
  const api = base + '/api/research';

  useEffect(() => {
    if (externalCreateTrigger && externalCreateTrigger > 0) {
      setCreatePreset(undefined);
      setCreating(true);
    }
  }, [externalCreateTrigger]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    reportRequest<{ items: Period[] }>(api + '/report-runs/editor/periods', {
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) setRuns(data.items);
      })
      .catch((err) => {
        if (!controller.signal.aborted) setError(err.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [api, generation, editorId]);

  const counts = useMemo(() => {
    let todo = 0;
    let running = 0;
    let recent = 0;
    let output = 0;
    for (const run of runs) {
      const b = bucket(run);
      if (b === 'todo') todo += 1;
      else if (b === 'running') running += 1;
      else recent += 1;
      if (run.artifacts.length > 0 && run.final !== 'invalidated') output += 1;
    }
    return { all: runs.length, todo, running, recent, output };
  }, [runs]);

  const onCountsChangeRef = useRef(onCountsChange);
  onCountsChangeRef.current = onCountsChange;

  useEffect(() => {
    onCountsChangeRef.current?.({ all: counts.all, todo: counts.todo });
  }, [counts.all, counts.todo]);

  function start(preset?: ReportCreatePreset) {
    setCreatePreset(preset);
    setCreating(true);
  }

  function startFromRun(run: Period) {
    start({ mode: 'history', workflowId: run.workflow, sourceRunId: run.id });
  }

  function handleCreated(result: Period) {
    setCreating(false);
    reload(generation + 1);
    refresh?.();
    window.location.hash = periodHref(result);
  }

  function canReuse(run: Period) {
    return (
      run.final !== 'invalidated' &&
      run.artifacts.some((name) => /\.(docx|pptx|xlsx)$/i.test(name))
    );
  }

  const effectiveFilter = todoOnly ? 'todo' : filter;

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return runs
      .filter((run) => {
        if (library && (!run.artifacts.length || run.final === 'invalidated')) return false;
        if (!library && effectiveFilter !== 'all' && bucket(run) !== effectiveFilter) return false;
        if (!q) return true;
        const text = [
          names.get(run.workflow),
          run.period,
          formatRunSummary(run),
          ...run.artifacts,
        ].join(' ');
        return text.toLowerCase().includes(q);
      })
      .sort((a, b) => {
        if (!library && effectiveFilter === 'all') {
          const rankDiff = bucketRank(a) - bucketRank(b);
          if (rankDiff !== 0) return rankDiff;
        }
        return (b.updated || 0) - (a.updated || 0);
      });
  }, [runs, library, effectiveFilter, names, query]);

  // Top 4 spotlight documents (deduplicated by project so spotlight shows distinct reports)
  const spotlightRuns = useMemo(() => {
    if (library || todoOnly || effectiveFilter !== 'all' || query.trim()) return [];
    const prioritized = [...runs]
      .filter((r) => r.status !== 'cancelled' && r.final !== 'invalidated')
      .sort((a, b) => {
        const score = (r: Period) =>
          (r.editor ? 4 : 0) +
          (r.status === 'awaiting_review' || r.status === 'editing' ? 3 : 0) +
          (r.artifacts.length > 0 ? 1 : 0);
        const diff = score(b) - score(a);
        return diff !== 0 ? diff : (b.updated || 0) - (a.updated || 0);
      });
    const seen = new Set<string>();
    const picked: Period[] = [];
    for (const run of prioritized) {
      if (seen.has(run.workflow)) continue;
      seen.add(run.workflow);
      picked.push(run);
      if (picked.length >= 4) break;
    }
    return picked;
  }, [runs, library, todoOnly, effectiveFilter, query]);

  const matchedEditorRun = useMemo(
    () =>
      editorId
        ? runs.find((r) => r.id === editorId && (!projectId || r.workflow === projectId))
        : undefined,
    [editorId, projectId, runs],
  );

  useEffect(() => {
    setAttachError('');
  }, [editorId]);

  useEffect(() => {
    if (!editorId || loading || !matchedEditorRun || matchedEditorRun.editor) return;
    if (attachAttemptedRef.current.has(editorId)) return;
    attachAttemptedRef.current.add(editorId);
    let cancelled = false;
    setAttachError('');
    setAttachingId(editorId);
    openRunInEditor(api, matchedEditorRun.id)
      .then((hydrated) => {
        if (cancelled) return;
        setRuns((prev) => prev.map((item) => (item.id === hydrated.id ? hydrated : item)));
      })
      .catch((err) => {
        if (cancelled) return;
        setAttachError(err instanceof Error ? err.message : '无法在文档工作室打开该期报告');
      })
      .finally(() => {
        if (!cancelled) setAttachingId('');
      });
    return () => {
      cancelled = true;
    };
  }, [api, editorId, loading, matchedEditorRun]);

  if (editorId) {
    if (matchedEditorRun?.editor) {
      return (
        <ReportEditor
          key={matchedEditorRun.id}
          initial={matchedEditorRun}
          api={api}
          title={names.get(matchedEditorRun.workflow) || matchedEditorRun.workflow}
        />
      );
    }
    if (loading || attachingId === editorId || (matchedEditorRun && !attachError && !matchedEditorRun.editor)) {
      return <StateView variant="loading" layout="split" title="正在打开文档工作室…" />;
    }
    return (
      <StateView
        variant="error"
        title={attachError || error || '本期暂无可在文档工作室打开的稿件'}
        action={
          <div className="rwb-action-row">
            <Button
              size="sm"
              onClick={() => {
                attachAttemptedRef.current.delete(editorId);
                setAttachError('');
                reload(generation + 1);
              }}
            >
              重试
            </Button>
            {projectId && (
              <a
                className="rwb-button rwb-button--sm rwb-button--ghost"
                href={`#/reports/${encodeURIComponent(projectId)}?tab=production&run=${encodeURIComponent(editorId)}`}
              >
                查看生产流程
              </a>
            )}
          </div>
        }
      />
    );
  }

  const pageHeading = library ? '知识与观点' : todoOnly ? '待处理' : '全部报告';
  const pageCount = todoOnly ? counts.todo : counts.all;

  return (
    <div className="rwb-rd-shell rwb-stack-md">
      <header className="rwb-rd-page-head">
        <div className="rwb-rd-page-title">
          <h1>{pageHeading}</h1>
          {!library && <span className="rwb-rd-page-count">{pageCount}</span>}
        </div>

        <div className="rwb-rd-bar-right">
          {library ? (
            <SegmentedControl
              label="知识与观点模式"
              hideLegend
              size="sm"
              value={knowledgeMode}
              onChange={(v) => setKnowledgeMode(v as 'search' | 'viewpoints')}
              options={[
                { value: 'search', label: '全文检索' },
                { value: 'viewpoints', label: '跨期观点' },
              ]}
            />
          ) : (
            <>
              {!todoOnly && (
                <SegmentedControl
                  label="状态筛选"
                  hideLegend
                  size="sm"
                  value={filter}
                  onChange={setFilter}
                  options={[
                    { value: 'all', label: '全部' },
                    { value: 'running', label: '进行中' },
                    { value: 'recent', label: '已完成' },
                  ]}
                />
              )}

              <input
                type="search"
                className="rwb-rd-search-input"
                aria-label="搜索报告和期次"
                placeholder="搜索报告或期次…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />

              <a
                className="rwb-rd-harness-link"
                href="#/settings/agents"
                data-report-harness-settings=""
                data-tooltip="前往「设置 → 外置 Harness」统一配置"
              >
                <ShellIcon name="sliders" />
                <span>外置 Harness</span>
              </a>

              <RefreshButton
                iconOnly
                size="sm"
                loading={loading}
                onClick={() => {
                  reload(generation + 1);
                  refresh?.();
                }}
              />
            </>
          )}
        </div>
      </header>

      {library ? (
        <ReportLibraryInsightsSection mode={knowledgeMode} projectNames={names} />
      ) : (
        <>
          {error && <StatusBanner tone="danger">{error}</StatusBanner>}

          {spotlightRuns.length > 0 && !loading && (
            <section className="rwb-rd-spotlight-sec" aria-label="继续编辑与近期重点">
              <div className="rwb-rd-sec-label">近期重点</div>
              <div className="rwb-rd-spotlight-grid">
                {spotlightRuns.map((run) => {
                  const projectTitle = names.get(run.workflow) || run.workflow;
                  const summary = formatRunSummary(run);
                  const formatText = formatArtifactTypes(run.artifacts);
                  const periodLabel =
                    run.period || new Date(run.updated * 1000).toLocaleDateString('zh-CN');
                  const correctionHint = runCorrectionHint(run);
                  return (
                    <a
                      key={`spot-${run.id}`}
                      className="rwb-rd-spot-card"
                      href={periodHref(run)}
                    >
                      <div className="rwb-rd-spot-top">
                        <span className="rwb-rd-doc-icon" aria-hidden="true">
                          <ShellIcon name={isEditableRun(run) ? 'compose' : 'document'} />
                        </span>
                        <strong className="rwb-ellipsis" data-tooltip={projectTitle}>
                          {projectTitle}
                        </strong>
                      </div>
                      <div className="rwb-rd-spot-meta">
                        <span className="rwb-rd-cell-period">{periodLabel}</span>
                        {correctionHint && (
                          <span
                            className={`rwb-rep-correction-hint is-${correctionHint.tone}`}
                            data-report-correction-hint={correctionHint.kind}
                          >
                            {correctionHint.label}
                          </span>
                        )}
                        <Badge size="sm" tone={statusTone(run)}>
                          {run.final === 'finalized'
                            ? '已定稿'
                            : statuses[run.status] || run.status}
                        </Badge>
                      </div>
                      <p
                        className="rwb-rd-spot-desc rwb-ellipsis"
                        data-tooltip={summary || formatText || '点击查看详情'}
                      >
                        {summary || formatText || '点击查看详情'}
                      </p>
                    </a>
                  );
                })}
              </div>
            </section>
          )}

          {loading && !runs.length ? (
            <StateView variant="loading" layout="table" title="正在获取报告" />
          ) : !error && !visible.length ? (
            <StateView
              variant="empty"
              title={query || effectiveFilter !== 'all' ? '没有匹配的报告' : '暂无报告'}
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
                {query || effectiveFilter !== 'all'
                  ? '清空筛选条件，或直接新建一份报告。'
                  : '支持从零起草、上传原稿改写、按模板更新或从研究成果汇稿。'}
              </p>
            </StateView>
          ) : (
            <section className="rwb-rd-stream-sec" aria-label="文档列表">
              {spotlightRuns.length > 0 && <div className="rwb-rd-sec-label">全部文档</div>}
              <div className="rwb-rd-stream">
                {visible.map((run) => {
                  const projectTitle = names.get(run.workflow) || run.workflow;
                  const summary = formatRunSummary(run);
                  const formatText = formatArtifactTypes(run.artifacts);
                  const editable = isEditableRun(run);
                  const modeTag = run.editor
                    ? creationLabels[run.editor?.creation?.mode || ''] || ''
                    : '';
                  const periodLabel =
                    run.period || new Date(run.updated * 1000).toLocaleDateString('zh-CN');
                  const correctionHint = runCorrectionHint(run);
                  return (
                    <div key={run.id} className="rwb-rd-doc-row">
                      <a className="rwb-rd-doc-link" href={periodHref(run)}>
                        <span className="rwb-rd-doc-icon" aria-hidden="true">
                          <ShellIcon name={editable ? 'compose' : 'document'} />
                        </span>
                        <div className="rwb-rd-doc-main">
                          <strong className="rwb-ellipsis" data-tooltip={projectTitle}>
                            {projectTitle}
                          </strong>
                          {modeTag && (
                            <Badge size="sm" tone="neutral">
                              {modeTag}
                            </Badge>
                          )}
                          {correctionHint && (
                            <span
                              className={`rwb-rep-correction-hint is-${correctionHint.tone}`}
                              data-report-correction-hint={correctionHint.kind}
                            >
                              {correctionHint.label}
                            </span>
                          )}
                          {summary && (
                            <span className="rwb-rd-doc-summary rwb-ellipsis" data-tooltip={summary}>
                              {summary}
                            </span>
                          )}
                        </div>
                        <div className="rwb-rd-doc-meta">
                          {formatText && <span className="rwb-rd-fmt-text">{formatText}</span>}
                          <span className="rwb-rd-cell-period">{periodLabel}</span>
                          <span className="rwb-rd-doc-status">
                            <Badge size="sm" tone={statusTone(run)}>
                              {run.final === 'finalized'
                                ? '已定稿'
                                : statuses[run.status] || run.status}
                            </Badge>
                          </span>
                        </div>
                      </a>
                      <div className="rwb-rd-doc-actions">
                        <a className="rwb-rd-action-link" href={periodHref(run)}>
                          {editable ? '编辑' : '查看'}
                        </a>
                        {canReuse(run) && available.some((p) => p.id === run.workflow) && (
                          <Button size="sm" variant="ghost" onClick={() => startFromRun(run)}>
                            新一期
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </>
      )}

      <ReportCreateModal
        open={creating}
        base={base}
        projects={projects}
        runs={runs}
        preset={createPreset}
        onClose={() => setCreating(false)}
        onCreated={handleCreated}
      />
    </div>
  );
}
