import { useEffect, useState } from 'react';
import { Badge, Button, RefreshButton, SegmentedControl, StateView, StatusBanner } from './components';
import { ShellIcon } from './icons';
import type { ReportProjectSummary } from './workspace-types';
import { reportRequest, type Period } from './report-editor-api';
import { ReportCreateModal, type ReportCreatePreset } from './ReportCreateModal';
import { ReportEditor } from './ReportEditor';
import { ReportLibraryInsightsSection } from './ReportKnowledgeInsightsPanel';
import './styles/report-editor.css';

function periodHref(run: Period) {
  const params = new URLSearchParams({ run: run.id, tab: 'production' });
  if (run.editor) params.set('view', 'edit');
  return '#/reports/' + encodeURIComponent(run.workflow) + '?' + params;
}

const statuses: Record<string, string> = {
  editing: '编辑中', dispatched: '待认领', awaiting_review: '待审阅', revision_requested: '退回修订',
  running: '执行中', completed: '已完成', blocked_data: '缺数据', delivery_incomplete: '交付不完整',
  quality_incomplete: '待复核', failed: '执行失败', cancelled: '已取消', queued: '排队中',
  preparing_data: '准备数据', validating: '检查中', blocked_approval: '待审批',
};

const creationLabels: Record<string, string> = {
  scratch: '从零创建',
  upload: '上传旧稿',
  template: '模板创建',
  research: '研究成果',
  history: '历史更新',
};

function bucket(run: Period) {
  if (run.final === 'finalized' || ['completed', 'cancelled'].includes(run.status)) return 'recent';
  if (['dispatched', 'running', 'queued', 'preparing_data', 'validating'].includes(run.status)) return 'running';
  return 'todo';
}

export function ReportDesk({ projects, library, editorId, projectId, base, refresh }: {
  projects: ReportProjectSummary[];
  library?: boolean;
  editorId?: string;
  projectId?: string;
  base: string;
  refresh?: () => void;
}) {
  const [runs, setRuns] = useState<Period[]>([]);
  const [loading, setLoading] = useState(true);
  const [generation, reload] = useState(0);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('all');
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [createPreset, setCreatePreset] = useState<ReportCreatePreset | undefined>(undefined);
  const available = projects.filter(p => p.currentVersion && p.status !== 'disabled');
  const names = new Map(projects.map(item => [item.id, item.name]));
  const api = base + '/api/research';

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    reportRequest<{ items: Period[] }>(api + '/report-runs/editor/periods', { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setRuns(data.items); })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [api, generation, editorId]);

  function start(run?: Period) {
    if (run) {
      setCreatePreset({ mode: 'history', workflowId: run.workflow, sourceRunId: run.id });
    } else {
      setCreatePreset(undefined);
    }
    setCreating(true);
  }

  function handleCreated(result: Period) {
    setCreating(false);
    reload(generation + 1);
    refresh?.();
    window.location.hash = periodHref(result);
  }

  function canReuse(run: Period) {
    return run.final !== 'invalidated' && run.artifacts.some(name => /\.(docx|pptx|xlsx)$/i.test(name));
  }

  if (editorId) {
    const run = runs.find(r => r.id === editorId && r.workflow === projectId && r.editor);
    if (run) return <ReportEditor key={run.id} initial={run} api={api} title={names.get(run.workflow) || run.workflow} />;
    if (loading) return <StateView variant="loading" layout="feed" title="正在打开稿件" />;
    return <StateView variant="error" title={error || '本期编辑稿不可用'}
      action={<Button onClick={() => reload(generation + 1)}>重试</Button>} />;
  }

  const visible = runs.filter(run => {
    if (library && (!run.artifacts.length || run.final === 'invalidated')) return false;
    if (!library && filter !== 'all' && bucket(run) !== filter) return false;
    const text = [names.get(run.workflow), run.period, run.notes, ...run.artifacts].join(' ');
    return text.toLowerCase().includes(query.trim().toLowerCase());
  });
  const sections = library ? [['all', '项目报告']] : [['todo', '待我处理'], ['running', '执行中'], ['recent', '最近完成']];

  return <div className="rwb-stack-md">
    <div className="rwb-report-toolbar">
      {!library && <SegmentedControl label="任务状态" hideLegend size="sm" value={filter} onChange={setFilter}
        options={[{ value: 'all', label: '全部' }, ...sections.map(([value, label]) => ({value, label}))]} />}
      <div className="rwb-action-row">
        <input type="search" aria-label="搜索报告和期次" placeholder="搜索报告和期次" value={query} onChange={e => setQuery(e.target.value)} />
        <RefreshButton loading={loading} onClick={() => { reload(generation + 1); refresh?.(); }} />
        <Button variant="primary" data-report-unified-create="" onClick={() => start()}><ShellIcon name="plus" />新建</Button>
      </div>
    </div>
    {error && <StatusBanner tone="danger">{error}</StatusBanner>}
    {loading && !runs.length ? <StateView variant="loading" layout="table" title="正在获取报告期次" /> :
      !error && !visible.length && <StateView variant="empty" title={query || filter !== 'all' ? '没有匹配的期次' : '暂无报告期次'}
        action={<Button variant="secondary" onClick={() => start()}>新建报告</Button>} />}
    {sections.map(([id, label]) => {
      const rows = visible.filter(run => library || bucket(run) === id);
      if (!rows.length) return null;
      return <section key={id} className="rwb-report-periods">
        <h2>{label} <span>{rows.length}</span></h2>
        {rows.map(run => {
          const modeLabel = run.editor?.creation?.mode ? creationLabels[run.editor.creation.mode] : '';
          const noteSummary = run.notes || run.missing.join(' · ') || [modeLabel, ...run.artifacts].filter(Boolean).join(' · ');
          return <div key={run.id} className="rwb-report-period">
            <a href={periodHref(run)}>
              <strong>{names.get(run.workflow) || run.workflow}</strong>
              <span>{run.period || new Date(run.updated * 1000).toLocaleDateString('zh-CN')}</span>
              <Badge tone={run.final === 'finalized' ? 'success' : run.status === 'awaiting_review' ? 'info' : 'neutral'}>
                {run.final === 'finalized' ? '已定稿' : statuses[run.status] || run.status}
              </Badge>
              <small data-tooltip={noteSummary}>{noteSummary}</small>
            </a>
            {canReuse(run) && available.some(p => p.id === run.workflow) &&
              <Button size="sm" onClick={() => start(run)}>新一期</Button>}
          </div>;
        })}
      </section>;
    })}
    {library && <ReportLibraryInsightsSection />}
    <ReportCreateModal
      open={creating}
      base={base}
      projects={projects}
      runs={runs}
      preset={createPreset}
      onClose={() => setCreating(false)}
      onCreated={handleCreated}
    />
  </div>;
}
