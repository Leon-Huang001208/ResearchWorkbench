import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from 'react';
import { Badge, Button, StatusBanner } from './components';
import { resolveCurrentAccountId } from './device-prefs';
import {
  currentHash,
  LocalReportImportControl,
  PdfUploadControl,
  request,
  subscribe,
  type Draft,
  type Restricted,
  type Source,
} from './ResearchDrafts';
import { RsiBacktestPanel } from './rsi/RsiBacktestPanel';
import { RsiCoverageMatrix, type CoverageSnapshot } from './rsi/RsiCoverageMatrix';
import { RsiEvidenceWorkbench } from './rsi/RsiEvidenceWorkbench';
import { RsiImprovementCard } from './rsi/RsiImprovementCard';
import {
  RsiReproductionCompare,
  type ReproductionCompareResult,
  type ReproductionRun,
} from './rsi/RsiReproductionCompare';
import { RsiSimulationCockpit } from './rsi/RsiSimulationCockpit';
import { RsiFields } from './RsiFields';
import { EvidencePanel, ObservationSummary, Results } from './RsiResults';
import { actions, modeName, payloadFor, steps, simulationRuns, usableEntries, type Action, type Assignment, type Controls, type Snapshot } from './rsi-model';
import { rsiStages, stageUrl, type Stage } from './rsi-navigation';
import './styles/research-rsi.css';
import './styles/rsi-workbench-m2m4.css';
import './styles/rsi-workbench-m5m7.css';

const controlsPath = '/rsi-controls';
const inbox = '/review-inbox';
const projects = '#/fingpt?view=projects';
type Scope = { hash: string; account: string };
const valid = ({ hash, account }: Scope) => hash === currentHash() && account === resolveCurrentAccountId();
function failure(error: unknown) {
  const { status, message } = error as { status?: number; message?: string };
  if (status === 403 || status === 401) return '当前身份或材料权限已变化，请重新确认授权。';
  if (status === 409) return `${message || '记录已变更'}。请刷新核对最新记录。`;
  return message || '请求未完成，请检查连接后重试。';
}
function useRead<T>(path: string, scope: Scope) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const current = () => !controller.signal.aborted && valid(scope);
    if (current()) request<T>(path, controller.signal).then(value => {
      if (current()) setData(value);
    }).catch(err => { if (current()) setError(failure(err)); });
    return () => controller.abort();
  }, [path, scope.hash, scope.account, revision]);
  const reload = () => { setData(undefined); setError(''); setRevision(v => v + 1); };
  const state = error ? <StatusBanner tone="warning" actions={<Button onClick={reload}>重试</Button>}>{error}</StatusBanner>
    : !data && <span role="status">正在核对访问权限…</span>;
  return { data, state, setData, reload };
}

function Operation({ action, scope, path, version, view, draft, onSuccess, onDenied }: {
  action: Action; scope: Scope; path: string; version: number; view?: Snapshot; draft?: string;
  onSuccess: (result: Snapshot | Controls) => void; onDenied: () => void;
}) {
  const active = useRef<AbortController | null>(null);
  const previous = useRef({ content: '', id: '' });
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => () => active.current?.abort(), []);
  const records = view ? usableEntries(view) : [];
  const items = records.find(r => r.action === 'extract' || r.action === 'verify')?.result.items ?? [];
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current || !valid(scope)) return;
    const controller = active.current = new AbortController();
    const current = () => !controller.signal.aborted && valid(scope);
    setError(''); setPending(true);
    try {
      const payload = payloadFor(action, new FormData(event.currentTarget), items);
      const content = JSON.stringify(payload);
      if (content !== previous.current.content) previous.current = { content, id: crypto.randomUUID() };
      const result = await request<Snapshot | Controls>(path, controller.signal, {
        action, payload, expected_revision: version, request_id: previous.current.id,
      });
      if (current()) onSuccess(result);
    } catch (err) {
      if (!current()) return;
      const { status, code, message } = err as { status?: number; code?: string; message?: string };
      if (code === 'reviewer_required' || code === 'assignment_expired') setError(message || '请核对复核人和期限。');
      else if (status === 401 || status === 403 || code === 'draft_missing' || code === 'source_missing') onDenied();
      else setError(failure(err));
    } finally {
      if (current()) { active.current = null; setPending(false); }
    }
  }
  return <form method="post" aria-label={actions[action]} onSubmit={submit} data-rsi-action={action}>
    <fieldset disabled={pending}><legend>{actions[action]}</legend>
      <RsiFields action={action} records={records} sample={view?.mode === 'sample'} draft={draft} items={items} runIds={view?.run_ids} runs={view && ['event', 'reconcile', 'resume'].includes(action) ? simulationRuns(view) : []} />
      {error && <div role="alert">{error} {previous.current.id && `请求号 ${previous.current.id}`}</div>}
      <div><Button variant={action === 'stop' ? 'danger' : 'primary'} type="submit" disabled={pending} pending={pending}>{actions[action]}</Button></div>
    </fieldset>
  </form>;
}

function StopPanel({ draft, scope, onChange }: { draft?: string; scope: Scope; onChange?: () => void }) {
  const { data, state, setData, reload } = useRead<Controls>(controlsPath, scope);
  if (!data) return state;
  const flags = draft ? data.projects[draft] : data.global;
  const action = flags?.research_paused ? 'resume_research' : 'stop';
  return <section className="rwb-draft-material">
    <strong>{draft ? '当前项目' : '当前账号的所有项目（含未来新建项目）'}</strong>
    <span role="status">研究{flags?.research_paused ? '已暂停' : '未暂停'} · 模拟{flags?.simulation_paused ? '已暂停' : '未暂停'} {flags?.reason}</span>
    {draft && data.global.research_paused && <a href={stageUrl('controls')}>全局暂停仍生效</a>}
    <span>恢复仅解除本范围的研究暂停。模拟需逐次对账并单独恢复。</span>
    {!draft && data.budget && <details>
      <summary>费用记录 · 已预留 {data.budget.reserved} 分 · 已结算 {data.budget.charged} 分</summary>
      {Object.entries(data.budget.entries).reverse().map(([id, entry]) => <div key={id} className="rwb-draft-copy">
        <strong>{id} · {({ unknown: '待核实，继续预留', reserved: '已预留', failed: '失败', success: '成功' }[entry.status] || entry.status)}</strong>
        <span>额度 {entry.limit} 分 · 计费上界 {entry.upper_bound} 分 · 失败结算 {entry.failure_charge} 分</span>
        <span>预留 {entry.reserved} 分 · 已结算 {entry.charged} 分</span>
      </div>)}
    </details>}
    <Operation key={data.revision} {...{ action, scope, draft }} path={controlsPath} version={data.revision} onDenied={reload}
      onSuccess={result => { if ('global' in result) setData(result); onChange?.(); }} />
  </section>;
}
function Projects({ stage, scope }: { stage: Stage; scope: Scope }) {
  const { data, state } = useRead<{ items: (Draft | Restricted)[] }>('', scope);
  const [uploaded, setUploaded] = useState<Source | null>(null);
  return <>
    <div className="rwb-draft-row">
      <h2>选择研究项目</h2>
      <div className="rwb-draft-actions">
        <PdfUploadControl current={() => valid(scope)} onUploaded={setUploaded} />
        <LocalReportImportControl current={() => valid(scope)} onImported={source => setUploaded(source)} />
        <a href="#/today">从今日页选择研报</a>
      </div>
    </div>
    {uploaded && <StatusBanner tone="success" onDismiss={() => setUploaded(null)} data-rsi-uploaded-banner="">
      已上传 {uploaded.title}（版本 {uploaded.version.slice(0, 12)}）。
      <a href={`#/reports?view=local&${new URLSearchParams({ source_id: uploaded.source_id, version: uploaded.version })}`}>新建研究草稿</a>
    </StatusBanner>}
    {state}{data && !data.items.length && <span>暂无项目，请先保存研究草稿。</span>}
    {data?.items.map(item => <div className="rwb-draft-row" key={item.id}>
      {'reason' in item ? <span>草稿 {item.id} · 材料不可用</span> : <>
        <div className="rwb-draft-copy"><strong>{item.question}</strong><span>{item.source.sample ? '样例' : '真实材料'} · {item.source.title} · 版本 {item.source.version} · {item.as_of} · {item.id}</span></div>
        <a href={stageUrl(stage, item.id)}>进入项目</a>
      </>}
    </div>)}
  </>;
}
function Inbox({ scope }: { scope: Scope }) {
  const { data, state } = useRead<{ items: Assignment[] }>(inbox, scope);
  return <>{state}{data && !data.items.length && <span>暂无有效委派。仅列出分配给当前账号的研究版本。</span>}
    {data?.items.map(item => <div key={item.assignment_id} className="rwb-draft-row">
      <span>{modeName(item.mode)} · {item.draft_id} · 截至 {item.expires_at}</span>
      <a href={`${stageUrl('inbox')}&assignment_id=${encodeURIComponent(item.assignment_id)}`}>查看受托版本</a>
    </div>)}
  </>;
}
const prerequisite: Record<Stage, string> = {
  evidence: '请选择可执行的材料并提取证据。旧版股息样例仅用于草稿演示。', coverage: '先在原文证据页核验清单。',
  reproduction: '先完成数据核验和复核委派。', review: '等待受托账号提交独立意见。', backtest: '先完成研究验收。',
  simulation: '先取得有效的账户回测，再单独冻结条件并申请批准。', improvement: '需要可更正的数据快照或运行与复验记录。',
  inbox: '等待项目作者提交冻结的复现版本。', controls: '',
};
function Research({ stage, scope, path }: { stage: Stage; scope: Scope; path: string }) {
  const { data, state, setData, reload } = useRead<Snapshot | Restricted>(path, scope);
  const [message, setMessage] = useState('');
  const [workbenchError, setWorkbenchError] = useState('');
  const [dispatchPending, setDispatchPending] = useState(false);
  const [rawPdfHref, setRawPdfHref] = useState<string | undefined>(undefined);
  const dispatchActive = useRef<AbortController | null>(null);
  useEffect(() => () => dispatchActive.current?.abort(), []);
  const reviewer = stage === 'inbox';
  const draftIdForSource = data && !('reason' in data) && stage === 'evidence' && !reviewer ? data.draft_id : '';
  useEffect(() => {
    if (!draftIdForSource) { setRawPdfHref(undefined); return; }
    const controller = new AbortController();
    const current = () => !controller.signal.aborted && valid(scope);
    request<Draft | Restricted>(`/${encodeURIComponent(draftIdForSource)}`, controller.signal)
      .then(draft => {
        if (current() && !('reason' in draft)) setRawPdfHref(draft.source?.href || undefined);
      })
      .catch(() => { if (current()) setRawPdfHref(undefined); });
    return () => controller.abort();
  }, [draftIdForSource, scope.hash, scope.account]);
  if (!data) return state;
  if ('reason' in data) return <StatusBanner tone="warning">当前草稿的材料或授权已失效。</StatusBanner>;
  const snapshot = data;
  const usable = usableEntries(snapshot);
  const evidence = usable.find(r => r.action === 'extract' || r.action === 'verify');
  const latestExtract = usable.find(r => r.action === 'extract' && r.result.status !== 'blocked');
  const available = steps[stage].filter(action => {
    if (action === 'verify' && !evidence?.result.items?.length) return false;
    if (action === 'check_data' && evidence?.action !== 'verify') return false;
    return snapshot.allowed_actions.includes(action);
  });
  const latest = usable[0];

  async function dispatchCommand(action: Action, payload: object) {
    if (dispatchActive.current || !valid(scope)) return;
    const controller = dispatchActive.current = new AbortController();
    const current = () => !controller.signal.aborted && valid(scope);
    setWorkbenchError('');
    setDispatchPending(true);
    try {
      const result = await request<Snapshot>(path, controller.signal, {
        action,
        payload,
        expected_revision: snapshot.revision,
        request_id: crypto.randomUUID(),
      });
      if (current()) {
        setData(result);
        setMessage(`${actions[action]}请求已记录，请核对结果和缺口。`);
      }
    } catch (err) {
      if (!current()) return;
      const { status, code } = err as { status?: number; code?: string };
      if (status === 401 || status === 403 || code === 'draft_missing' || code === 'source_missing') {
        reload();
        return;
      }
      const msg = failure(err);
      setWorkbenchError(msg);
      throw new Error(msg);
    } finally {
      if (current()) {
        dispatchActive.current = null;
        setDispatchPending(false);
      }
    }
  }

  const latestCoverage = usable.find(r => r.action === 'check_data');
  const coverageSnapshot: CoverageSnapshot | null = latestCoverage ? {
    status: latestCoverage.result.status,
    fields: (latestCoverage.result.fields ?? []).map(f => ({ ...f, points: f.points ?? [] })),
    start_month: latestCoverage.result.start_month,
    end_month: latestCoverage.result.end_month,
    input_market: latestCoverage.result.input_market,
    target_market: latestCoverage.result.target_market ?? null,
    as_of: latestCoverage.as_of ?? latestCoverage.result.as_of,
    gaps: latestCoverage.result.gaps,
  } : null;

  const reproRuns: ReproductionRun[] = usable
    .filter(r => r.action === 'reproduce' && (!data.run_ids || data.run_ids.includes(r.id)))
    .map(r => ({
      id: r.id,
      variant: r.result.variant ?? 'original',
      status: r.result.status,
      source_market: r.result.source_market,
      target_market: r.result.target_market ?? null,
      input_market: r.result.input_market,
      sample_market_proxy: r.result.sample_market_proxy,
      sample_use: r.result.sample_use,
      rule: r.result.rule,
      strategy_template: r.result.strategy_template,
      strategy_label: r.result.strategy_label,
      template_params: r.result.template_params,
      parameters: r.result.parameters,
      tolerance: r.result.tolerance,
      periods: r.result.periods,
      created_at: r.created_at,
      gaps: r.result.gaps,
    }));
  const latestCompareEntry = usable.find(r => r.action === 'compare');
  const latestComparison: ReproductionCompareResult | null = latestCompareEntry ? {
    status: latestCompareEntry.result.status,
    run_ids: latestCompareEntry.result.run_ids ?? latestCompareEntry.inputs,
    strategy_template: latestCompareEntry.result.strategy_template,
    strategy_label: latestCompareEntry.result.strategy_label,
    template_params: latestCompareEntry.result.template_params,
    first_difference: typeof latestCompareEntry.result.first_difference === 'string'
      ? latestCompareEntry.result.first_difference
      : null,
    reason: latestCompareEntry.result.reason,
    parameter_differences: latestCompareEntry.result.parameter_differences,
    impact: latestCompareEntry.result.impact,
    versions: latestCompareEntry.result.versions,
    effectiveness: latestCompareEntry.result.effectiveness,
  } : null;

  const manualBacktestForm = stage === 'backtest' && available.includes('backtest')
    ? <Operation key={`${data.revision}-backtest`} action="backtest" path={path} scope={scope} version={data.revision} view={data} onDenied={reload}
        onSuccess={result => { if ('global' in result) return; setData(result); setMessage(`${actions.backtest}请求已记录，请核对结果和缺口。`); }} />
    : undefined;
  const visibleOperations = stage === 'backtest' ? available.filter(action => action !== 'backtest') : available;

  return <>
    <div className="rwb-draft-row">
      <span><Badge>{modeName(data.mode)}</Badge> {data.draft_id} · 修订 {data.revision}</span>
      <div className="rwb-draft-actions"><a href={stageUrl(stage)}>{reviewer ? '返回委派列表' : '切换项目'}</a><Button size="sm" onClick={reload}>刷新记录</Button></div>
    </div>
    {latest?.question && <strong>{latest.question} · 研究时点 {latest.as_of}</strong>}
    {!!data.isolated_count && <StatusBanner tone="warning">有 {data.isolated_count} 条历史记录因权限或来源变化已隔离。</StatusBanner>}
    {data.mode === 'sample' && <span>样例仅用于流程验证，不能代替真实材料、用户批准或持续观察。</span>}
    {!reviewer && <details><summary>项目停止与恢复</summary><StopPanel scope={scope} draft={data.draft_id} onChange={reload} /></details>}
    {message && <span role="status">{message}</span>}
    {stage === 'evidence' && <>
      <RsiEvidenceWorkbench
        draftId={data.draft_id}
        apiBasePath={path}
        items={evidence?.result.items ?? []}
        coverage={evidence?.result.coverage}
        keyVerification={evidence?.result.key_verification}
        pageCount={evidence?.result.coverage?.pages ?? null}
        rawPdfHref={rawPdfHref}
        canVerify={available.includes('verify') && Boolean(latestExtract?.id)}
        current={() => valid(scope)}
        onDenied={reload}
        onQuickVerify={latestExtract ? async (itemId, decision, reason) => {
          await dispatchCommand('verify', { extract_id: latestExtract.id, item_id: itemId, decision, reason });
        } : undefined}
      />
      <details><summary>经典原文页码查看与引文列表</summary><EvidencePanel {...{ data, path, scope }} onDenied={reload} /></details>
    </>}
    {stage === 'coverage' && <RsiCoverageMatrix coverage={coverageSnapshot} onRetry={reload} />}
    {stage === 'reproduction' && <RsiReproductionCompare
      runs={reproRuns}
      comparison={latestComparison}
      loading={dispatchPending}
      error={workbenchError}
      onRetry={reload}
      onTriggerCompare={available.includes('compare') ? runIds => {
        if (runIds.length >= 2) void dispatchCommand('compare', { run_ids: runIds }).catch(() => {});
      } : undefined}
    />}
    {stage === 'backtest' && <RsiBacktestPanel
      draftId={data.draft_id}
      snapshot={data}
      submitting={dispatchPending}
      onSubmitBacktest={available.includes('backtest') ? async payload => {
        await dispatchCommand('backtest', {
          decision_id: payload.decision_id,
          vehicle: payload.vehicle,
          account: payload.account,
          events: payload.events,
        });
      } : undefined}
      manualFallback={manualBacktestForm}
    />}
    {stage === 'simulation' && <>
      <RsiSimulationCockpit snapshot={data} controlsUrl={stageUrl('controls')} onRefresh={reload} />
      <ObservationSummary view={data} />
    </>}
    {stage === 'improvement' && <RsiImprovementCard
      snapshot={data}
      improveRecord={usable.find(r => r.action === 'improve')}
      correctRecord={usable.find(r => r.action === 'correct')}
    />}
    {!available.length && <StatusBanner tone="warning">{data.controls?.research_paused ? '研究已暂停，请核对全局与项目停止状态。' : prerequisite[stage]}</StatusBanner>}
    {visibleOperations.map(action => <Operation key={`${data.revision}-${action}`} {...{ action, path, scope }} version={data.revision} view={data} onDenied={reload}
      onSuccess={result => { if ('global' in result) return; setData(result); setMessage(`${actions[action]}请求已记录，请核对结果和缺口。`); }} />)}
    <Results view={data} stage={stage} />
  </>;
}
export function ResearchRsi({ hash }: { hash: string }) {
  const account = useSyncExternalStore(subscribe, resolveCurrentAccountId, () => '');
  const params = new URLSearchParams(hash.split('?')[1]);
  const get = (key: string) => params.getAll(key).length === 1 ? params.get(key)! : '';
  const stage = get('rsi') as Stage;
  const scope = { account, hash };
  const review = stage === 'inbox';
  const id = get(review ? 'assignment_id' : 'draft_id');
  const path = review ? `${inbox}/${encodeURIComponent(id)}` : `/${encodeURIComponent(id)}/rsi`;
  if (!Object.hasOwn(rsiStages, stage)) return <a href={projects}>返回研究项目</a>;
  return <div key={JSON.stringify(scope)} className="rwb-ops-stack rwb-sp-ops-editorial rwb-drafts rwb-rsi" data-rsi-stage={stage}>
    <header className="rwb-draft-row"><h1>{rsiStages[stage]}</h1><a href={projects}>研究项目</a></header>
    {stage === 'controls' ? <StopPanel scope={scope} /> : id && !['.', '..'].includes(id) ? <Research {...{ stage, path, scope }} />
      : review ? <Inbox scope={scope} /> : <Projects {...{ stage, scope }} />}
  </div>;
}
