import { useEffect, useState } from 'react';
import { Badge, Button, GlassModal, RefreshButton, SegmentedControl, Select, StateView, StatusBanner } from './components';
import { ShellIcon } from './icons';
import type { ReportProjectSummary } from './workspace-types';
import { reportRequest, type Period } from './report-editor-api';
import { ReportEditor } from './ReportEditor';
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
  const [source, setSource] = useState('');
  const [workflow, setWorkflow] = useState('');
  const [period, setPeriod] = useState('');
  const [pending, setPending] = useState(false);
  const [createError, setCreateError] = useState('');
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
    setCreateError('');
    setSource(run?.id || '');
    setWorkflow(run?.workflow || available[0]?.id || '');
    setPeriod(new Date().toLocaleDateString('sv-SE'));
    setCreating(true);
  }

  async function create() {
    setPending(true);
    setCreateError('');
    try {
      const result = await reportRequest<Period>(api + '/report-workflows/' + encodeURIComponent(workflow) + '/editor', {
        method: 'POST', body: JSON.stringify({ period, source: source || null }),
      });
      setCreating(false);
      window.location.hash = periodHref(result);
    } catch (err) {
      setCreateError((err as Error).message);
    } finally {
      setPending(false);
    }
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
        <Button variant="primary" onClick={() => start()}><ShellIcon name="plus" />新建</Button>
      </div>
    </div>
    {error && <StatusBanner tone="danger">{error}</StatusBanner>}
    {loading && !runs.length ? <StateView variant="loading" layout="table" title="正在获取报告期次" /> :
      !error && !visible.length && <StateView variant="empty" title={query || filter !== 'all' ? '没有匹配的期次' : '暂无报告期次'}
        action={<a href="#/reports?view=workflows">查看固定报告</a>} />}
    {sections.map(([id, label]) => {
      const rows = visible.filter(run => library || bucket(run) === id);
      if (!rows.length) return null;
      return <section key={id} className="rwb-report-periods">
        <h2>{label} <span>{rows.length}</span></h2>
        {rows.map(run => <div key={run.id} className="rwb-report-period">
          <a href={periodHref(run)}>
            <strong>{names.get(run.workflow) || run.workflow}</strong>
            <span>{run.period || new Date(run.updated * 1000).toLocaleDateString('zh-CN')}</span>
            <Badge tone={run.final === 'finalized' ? 'success' : run.status === 'awaiting_review' ? 'info' : 'neutral'}>
              {run.final === 'finalized' ? '已定稿' : statuses[run.status] || run.status}
            </Badge>
            <small data-tooltip={run.notes || run.missing.join(' · ')}>{run.notes || run.missing.join(' · ') || run.artifacts.join(' · ')}</small>
          </a>
          {canReuse(run) && available.some(p => p.id === run.workflow) &&
            <Button size="sm" onClick={() => start(run)}>新一期</Button>}
        </div>)}
      </section>;
    })}
    <GlassModal title="新建报告期次" open={creating} onClose={() => { if (!pending) setCreating(false); }}
      footer={<><Button disabled={pending} onClick={() => setCreating(false)}>取消</Button>
        <Button variant="primary" disabled={!workflow || !period.trim()} pending={pending} onClick={create}>创建</Button></>}>
      <div className="rwb-stack-md rwb-report-form">
        {createError && <StatusBanner tone="danger">{createError}</StatusBanner>}
        {!available.length && <a href="#/reports?view=workflows">先创建并发布固定报告项目</a>}
        <label>报告项目<Select value={workflow} onChange={e => { setWorkflow(e.target.value); setSource(''); }}>
          {available.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </Select></label>
        <label>来源<Select value={source} onChange={e => setSource(e.target.value)}>
          <option value="">当前发布的模板和底稿</option>
          {runs.filter(r => r.workflow === workflow && canReuse(r)).map(r =>
            <option key={r.id} value={r.id}>{r.period || new Date(r.updated * 1000).toLocaleString('zh-CN')} · {r.final === 'finalized' ? '已定稿' : statuses[r.status] || r.status}</option>)}
        </Select></label>
        <label>报告期<input className="rwb-input" value={period} maxLength={80} onChange={e => setPeriod(e.target.value)} /></label>
      </div>
    </GlassModal>
  </div>;
}
