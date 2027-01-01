import { lazy, Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from 'react';
import { Badge, Button, StateView, StatusBanner } from './components';
import { resolveCurrentAccountId } from './device-prefs';
import { ShellIcon } from './icons';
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
import { RsiAdminGrantDrawer } from './rsi/RsiAdminGrantDrawer';
import { RsiBacktestPanel } from './rsi/RsiBacktestPanel';
import { RsiCoverageMatrix, type CoverageSnapshot } from './rsi/RsiCoverageMatrix';
import {
  cleanReportDisplayTitle,
  normalizeVerificationStatus,
  RsiEvidenceWorkbench,
} from './rsi/RsiEvidenceWorkbench';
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

const LazyAutopilotResearchHub = lazy(() => import('./rsi600/AutopilotResearchHub'));
const LazyStrategyStudioWorkspace = lazy(() => import('./rsi600/StrategyStudioWorkspace'));
const LazyKnowledgeGraphWorkspace = lazy(() => import('./rsi600/KnowledgeGraphWorkspace'));
const LazyDeepResearchCenter = lazy(() => import('./rsi600/DeepResearchCenter'));
const LazyPortfolioDecisionCenter = lazy(() => import('./rsi600/PortfolioDecisionCenter'));
const LazyPersonalExamHub = lazy(() => import('./rsi600/PersonalExamHub'));
const LazyRsi600MatrixPanel = lazy(() => import('./rsi600/Rsi600MatrixPanel'));
const LazyRsiForecastLedgerPanel = lazy(() => import('./rsi/RsiForecastLedgerPanel'));
const LazyRsiEvolutionCenterPanel = lazy(() =>
  import('./rsi/RsiEvolutionCenterPanel').then(m => ({ default: m.RsiEvolutionCenterPanel })),
);
const LazyRsiPreliveReadinessPanel = lazy(() => import('./rsi/RsiPreliveReadinessPanel'));

type Wave11SubView =
  | 'workflow'
  | 'autopilot'
  | 'studio'
  | 'knowledge'
  | 'deep'
  | 'portfolio'
  | 'personal'
  | 'matrix'
  | 'forecasts'
  | 'evolution'
  | 'prelive';

function parseWave11SubView(raw: string): Wave11SubView {
  if (
    raw === 'autopilot' ||
    raw === 'studio' ||
    raw === 'knowledge' ||
    raw === 'deep' ||
    raw === 'portfolio' ||
    raw === 'personal' ||
    raw === 'matrix' ||
    raw === 'forecasts' ||
    raw === 'evolution' ||
    raw === 'prelive'
  ) {
    return raw;
  }
  return 'workflow';
}

async function rsi600FetchJson<T>(path: string, init?: RequestInit, accountId?: string): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  const headers = new Headers(init?.headers ?? undefined);
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  const pageUser = accountId || ((globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__ ?? '');
  if (pageUser && !headers.has('X-RWB-Page-User')) {
    headers.set('X-RWB-Page-User', String(pageUser));
  }
  if (method !== 'GET' && method !== 'HEAD') {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (!headers.has('X-Research-User-Action')) headers.set('X-Research-User-Action', '?1');
  }
  const response = await globalThis.fetch(path, {
    credentials: 'same-origin',
    cache: 'no-store',
    ...init,
    headers,
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    const rec = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null;
    const detail =
      (typeof rec?.detail === 'string' && rec.detail) ||
      (typeof rec?.message === 'string' && rec.message) ||
      `请求失败 (${response.status})`;
    throw new Error(detail);
  }
  return (parsed ?? {}) as T;
}

async function wave11FetchJson<T>(rawPath: string, init?: RequestInit): Promise<T> {
  const subPath = rawPath.replace(/^\/api\/(?:research\/)?research-drafts/, '');
  const method = (init?.method ?? 'GET').toUpperCase();
  let body: object | undefined;
  if (typeof init?.body === 'string' && init.body.trim()) {
    body = JSON.parse(init.body) as object;
  } else if (init?.body && typeof init.body === 'object') {
    body = init.body as object;
  } else if (method !== 'GET' && method !== 'HEAD') {
    body = {};
  }
  const controller = new AbortController();
  const signal = init?.signal ?? controller.signal;
  return request<T>(subPath, signal, body, method);
}

const CONVERGED_MODULE_LINKS: ReadonlyArray<{ id: string; label: string; href: string }> = [
  { id: 'logic-knowledge', label: '逻辑 · 知识图谱', href: '#/frameworks?vibe_tab=knowledge' },
  { id: 'strategy-studio', label: '策略 · 五视图与因子白盒', href: '#/simulation/cockpit?vibe_tab=studio' },
  { id: 'portfolio-shadow', label: '组合 · 账本与影子账户', href: '#/simulation/strategies?vibe_tab=portfolio' },
  { id: 'asset-f9', label: '资产 · F9三表估值', href: '#/assets?vibe_tab=deep-valuation' },
];

function Wave11SubNav({
  active,
  onSelect,
}: {
  active: Wave11SubView;
  onSelect: (next: Wave11SubView) => void;
}) {
  const tabs: ReadonlyArray<{ id: Wave11SubView; label: string }> = [
    { id: 'workflow', label: '研究主流程' },
    { id: 'autopilot', label: '自主投研' },
    { id: 'forecasts', label: '预测账本' },
    { id: 'evolution', label: '进化中心' },
    { id: 'prelive', label: '实盘自检' },
    { id: 'matrix', label: '600问总览' },
  ];
  return (
    <div className="rsi-wave11-nav-wrap">
      <nav className="rsi-wave11-subnav" role="tablist" aria-label="策略研究视图" data-rsi-wave11-subnav="">
        {tabs.map(tab => {
          const selected = active === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              className="rsi-wave11-subnav-tab"
              aria-selected={selected}
              data-active={selected ? 'true' : undefined}
              data-rsi-wave11-tab={tab.id}
              onClick={() => onSelect(tab.id)}
            >
              {tab.label}
            </button>
          );
        })}
      </nav>
      <nav className="rsi-converged-strip" aria-label="左栏收敛模块直达" data-rsi-converged-links="">
        <span className="rsi-converged-label">直达左栏</span>
        {CONVERGED_MODULE_LINKS.map(link => (
          <a
            key={link.id}
            className="rsi-converged-link"
            href={link.href}
            data-rsi-converged-link={link.id}
          >
            <span>{link.label}</span>
            <ShellIcon name="arrowRight" className="ui-icon" />
          </a>
        ))}
      </nav>
    </div>
  );
}

const controlsPath = '/rsi-controls';
const inbox = '/review-inbox';
const projects = '#/fingpt?view=projects';
const WORKFLOW_STEPS: ReadonlyArray<{ stage: Stage; num: string; label: string }> = [
  { stage: 'evidence', num: '1', label: '研报解读' },
  { stage: 'coverage', num: '2', label: '数据核验' },
  { stage: 'reproduction', num: '3', label: '策略复现' },
  { stage: 'review', num: '4', label: '独立复核' },
  { stage: 'backtest', num: '5', label: '回测验证' },
  { stage: 'simulation', num: '6', label: '模拟运行' },
  { stage: 'improvement', num: '7', label: '持续改进' },
];
function closeDetailsMenu(target: HTMLElement | null) {
  target?.closest('details')?.removeAttribute('open');
}
type Scope = { hash: string; account: string };
type DraftMeta = { href?: string; title?: string; question?: string; asOf?: string };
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

function Operation({ action, scope, path, version, view, draft, sensitivityPrefill, onSuccess, onDenied }: {
  action: Action; scope: Scope; path: string; version: number; view?: Snapshot; draft?: string;
  sensitivityPrefill?: { window: number; threshold: number } | null;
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
      <RsiFields action={action} records={records} sample={view?.mode === 'sample'} draft={draft} items={items} runIds={view?.run_ids} runs={view && ['event', 'reconcile', 'resume'].includes(action) ? simulationRuns(view) : []} sensitivityPrefill={sensitivityPrefill} />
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
  const { data, state, reload } = useRead<{ items: (Draft | Restricted)[] }>('', scope);
  const [uploaded, setUploaded] = useState<Source | null>(null);
  const [adminDrawerOpen, setAdminDrawerOpen] = useState(false);
  return <>
    <div className="rwb-draft-row">
      <h2>选择研究项目</h2>
      <div className="rwb-draft-actions">
        <PdfUploadControl current={() => valid(scope)} onUploaded={setUploaded} />
        <details className="rsi-more-menu" data-rsi-projects-more="">
          <summary className="rwb-button rwb-button-ghost rwb-button-sm rsi-more-trigger">
            <span>更多来源</span>
            <ShellIcon name="chevronDown" className="ui-icon" />
          </summary>
          <div className="rsi-more-menu-panel" role="menu">
            <div className="rsi-menu-control-wrap" onClick={e => closeDetailsMenu(e.currentTarget)}>
              <LocalReportImportControl current={() => valid(scope)} onImported={source => setUploaded(source)} />
            </div>
            <a
              className="rsi-menu-item"
              role="menuitem"
              href="#/overview"
              onClick={e => closeDetailsMenu(e.currentTarget)}
            >
              <ShellIcon name="externalLink" className="ui-icon" />
              <span>从今日页选择研报</span>
            </a>
            <button
              type="button"
              role="menuitem"
              className="rsi-menu-item"
              data-rsi-open-admin-grants=""
              onClick={e => {
                setAdminDrawerOpen(true);
                closeDetailsMenu(e.currentTarget);
              }}
            >
              <ShellIcon name="key" className="ui-icon" />
              <span>授权与数据绑定</span>
            </button>
          </div>
        </details>
      </div>
    </div>
    <RsiAdminGrantDrawer
      open={adminDrawerOpen}
      onClose={() => setAdminDrawerOpen(false)}
      onChanged={reload}
    />
    {uploaded && <StatusBanner tone="success" onDismiss={() => setUploaded(null)} data-rsi-uploaded-banner="">
      已上传 {uploaded.title}（版本 {uploaded.version.slice(0, 12)}）。
      <a href={`#/reports?view=local&${new URLSearchParams({ source_id: uploaded.source_id, version: uploaded.version })}`}>新建研究草稿</a>
    </StatusBanner>}
    {state}{data && !data.items.length && <span>暂无项目，请先保存研究草稿。</span>}
    {data && data.items.length > 0 && (
      <div className="rsi-project-list" data-rsi-project-list="">
        {data.items.map(item => {
          if ('reason' in item) {
            return (
              <div className="rsi-project-list-row" key={item.id} data-draft-id={item.id}>
                <div className="rsi-project-list-copy">
                  <span className="rsi-project-list-title" data-tooltip={`项目编号 ${item.id}`}>
                    研究草稿 · 材料不可用
                  </span>
                </div>
              </div>
            );
          }
          const cleanedTitle = cleanReportDisplayTitle(item.source.title) || item.source.title;
          const primaryTitle = item.question?.trim() || cleanedTitle;
          const metaTooltip = `${item.source.title} · 项目编号 ${item.id} · 版本 ${item.source.version}`;
          return (
            <div className="rsi-project-list-row" key={item.id} data-draft-id={item.id}>
              <div className="rsi-project-list-copy">
                <strong className="rsi-project-list-title rsi-m2-ellipsis" data-tooltip={primaryTitle}>
                  {primaryTitle}
                </strong>
                <div className="rsi-project-list-meta" data-tooltip={metaTooltip}>
                  <Badge tone={item.source.sample ? 'warning' : 'neutral'}>
                    {item.source.sample ? '样例' : '真实材料'}
                  </Badge>
                  <span className="rsi-project-list-source rsi-m2-ellipsis" data-tooltip={metaTooltip}>
                    {cleanedTitle}
                  </span>
                  {item.as_of ? (
                    <span className="rsi-project-list-asof rsi-m2-num-inline">
                      研究时点 {item.as_of}
                    </span>
                  ) : null}
                </div>
              </div>
              <div className="rsi-project-list-actions">
                <a
                  className="rwb-button rwb-button-secondary rwb-button-sm rsi-cta-link"
                  href={stageUrl(stage, item.id)}
                >
                  进入研究 →
                </a>
              </div>
            </div>
          );
        })}
      </div>
    )}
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
const REVIEW_CONCLUSION_LABELS: Record<string, string> = {
  pass: '通过',
  defer: '暂缓',
  reject: '拒绝',
  supplement: '补证',
};

const RESEARCH_DECISION_LABELS: Record<string, string> = {
  approve: '批准研究版本',
  submit: '已提交',
  defer: '暂缓',
  reject: '拒绝',
  supplement: '补证',
};

function ReviewStageSummary({ snapshot, isInbox }: { snapshot: Snapshot; isInbox: boolean }) {
  const usable = usableEntries(snapshot);
  const latestAssign = usable.find(r => r.action === 'assign_review');
  const latestReview = usable.find(r => r.action === 'review');
  const latestDecision = usable.find(r => r.action === 'decide');
  const decisionKey = latestDecision?.result.decision ?? '';
  const approved = decisionKey === 'approve' && latestDecision?.result.status !== 'blocked';
  const statusTone = approved ? 'success' : latestDecision || latestReview ? 'warning' : 'neutral';
  const statusLabel = approved
    ? '已批准回测'
    : latestDecision
      ? RESEARCH_DECISION_LABELS[decisionKey] || decisionKey
      : latestReview
        ? '待记录研究决定'
        : latestAssign
          ? '待提交独立意见'
          : '待委派复核人';
  const reviewCounterexamples = Array.isArray((latestReview?.result as { counterexamples?: unknown })?.counterexamples)
    ? ((latestReview?.result as { counterexamples?: unknown[] }).counterexamples ?? [])
    : [];
  const reviewerName = typeof (latestAssign?.result as { reviewer?: unknown })?.reviewer === 'string'
    ? String((latestAssign?.result as { reviewer?: string }).reviewer)
    : latestReview?.actor || '--';
  const reviewConclusion = typeof (latestReview?.result as { conclusion?: unknown })?.conclusion === 'string'
    ? String((latestReview?.result as { conclusion?: string }).conclusion)
    : '';

  return (
    <section
      className="rsi-m2-section rsi-review-summary"
      aria-label={isInbox ? '受托独立复核概览' : '独立复核与研究验收概览'}
      data-rsi-review-summary=""
    >
      <div className="rsi-m2-header">
        <div className="rsi-m2-header-copy">
          <h3 className="rsi-m2-title">{isInbox ? '受托独立复核' : '独立复核与研究验收'}</h3>
          <p className="rsi-m2-subtitle">
            {isInbox
              ? '请基于冻结复现版本独立核查反例与样本用途，并提交复核意见。'
              : '研究批准仅解锁账户回测，模拟运行与实盘观察需在后续阶段另行审批。'}
          </p>
        </div>
        <Badge tone={statusTone}>{statusLabel}</Badge>
      </div>
      <div className="rsi-review-summary-grid">
        <div className="rsi-review-summary-row">
          <span className="rsi-review-summary-label">复核委派</span>
          <span className="rsi-review-summary-value">
            {latestAssign
              ? `受托人 ${reviewerName}${latestAssign.result.expires_at ? ` · 有效期至 ${latestAssign.result.expires_at}` : ''}`
              : '尚未委派独立复核人（可在步骤 3「策略复现」中指定）'}
          </span>
        </div>
        <div className="rsi-review-summary-row">
          <span className="rsi-review-summary-label">独立复核意见</span>
          <span className="rsi-review-summary-value">
            {latestReview
              ? `${REVIEW_CONCLUSION_LABELS[reviewConclusion] || reviewConclusion || '已提交'} · 复核人 ${latestReview.actor} · 反例检查 ${reviewCounterexamples.length} 项`
              : '等待受托账号提交独立复核意见'}
          </span>
        </div>
        <div className="rsi-review-summary-row">
          <span className="rsi-review-summary-label">研究验收决定</span>
          <span className="rsi-review-summary-value">
            {latestDecision
              ? `${RESEARCH_DECISION_LABELS[decisionKey] || decisionKey || '已记录'}${latestDecision.result.reason ? ` · ${latestDecision.result.reason}` : ''}`
              : '尚未记录研究验收决定，请通过上方「复核与验收操作」提交'}
          </span>
        </div>
      </div>
    </section>
  );
}

function Research({
  stage,
  scope,
  path,
  onOpenPrelive,
}: {
  stage: Stage;
  scope: Scope;
  path: string;
  onOpenPrelive?: () => void;
}) {
  const { data, state, setData, reload } = useRead<Snapshot | Restricted>(path, scope);
  const [message, setMessage] = useState('');
  const [workbenchError, setWorkbenchError] = useState('');
  const [dispatchPending, setDispatchPending] = useState(false);
  const [extractDrawerOpen, setExtractDrawerOpen] = useState(false);
  const [adminDrawerOpen, setAdminDrawerOpen] = useState(false);
  const [actionDrawerOverride, setActionDrawerOverride] = useState<boolean | null>(null);
  const [sensitivityPrefill, setSensitivityPrefill] = useState<{ window: number; threshold: number } | null>(null);
  const [batchPending, setBatchPending] = useState(false);
  const [draftMeta, setDraftMeta] = useState<DraftMeta | null>(null);
  const dispatchActive = useRef<AbortController | null>(null);
  const batchAbort = useRef<AbortController | null>(null);
  const revisionRef = useRef<number>(0);
  useEffect(() => () => {
    dispatchActive.current?.abort();
    batchAbort.current?.abort();
  }, []);
  useEffect(() => {
    setActionDrawerOverride(null);
    setSensitivityPrefill(null);
  }, [stage, path]);
  const reviewer = stage === 'inbox';
  const draftIdForSource = data && !('reason' in data) && !reviewer ? data.draft_id : '';
  useEffect(() => {
    if (!draftIdForSource) { setDraftMeta(null); return; }
    const controller = new AbortController();
    const current = () => !controller.signal.aborted && valid(scope);
    request<Draft | Restricted>(`/${encodeURIComponent(draftIdForSource)}`, controller.signal)
      .then(draft => {
        if (current() && !('reason' in draft)) {
          setDraftMeta({
            href: draft.source?.href || undefined,
            title: draft.source?.title || undefined,
            question: draft.question || undefined,
            asOf: draft.as_of || undefined,
          });
        }
      })
      .catch(() => { if (current()) setDraftMeta(null); });
    return () => controller.abort();
  }, [draftIdForSource, scope.hash, scope.account]);
  if (!data) return state;
  if ('reason' in data) return <StatusBanner tone="warning">当前草稿的材料或授权已失效。</StatusBanner>;
  const snapshot = data;
  revisionRef.current = snapshot.revision;
  const usable = usableEntries(snapshot);
  const evidence = usable.find(r => r.action === 'extract' || r.action === 'verify');
  const latestExtract = usable.find(r => r.action === 'extract' && r.result.status !== 'blocked');
  const available = steps[stage].filter(action => {
    if (action === 'verify' && !evidence?.result.items?.length) return false;
    if (action === 'check_data' && evidence?.action !== 'verify') return false;
    return snapshot.allowed_actions.includes(action);
  });
  const latest = usable[0];

  const sourceTitle = draftMeta?.title?.trim() || undefined;
  const cleanSourceTitle = cleanReportDisplayTitle(sourceTitle);
  const rawPdfHref = draftMeta?.href;
  const projectTitle = latest?.question?.trim() || draftMeta?.question?.trim() || cleanSourceTitle || '研究项目';
  const asOf = latest?.as_of || draftMeta?.asOf || '';
  const showSourceSubtitle = Boolean(cleanSourceTitle && cleanSourceTitle !== projectTitle);
  const evidenceItems = evidence?.result.items ?? [];
  const unconfirmedKeyItems = evidenceItems.filter(
    item => item.key && item.offset !== -1 && normalizeVerificationStatus(item.verification?.decision) !== 'confirmed',
  );
  const allKeyConfirmed = evidenceItems.length > 0 && unconfirmedKeyItems.length === 0;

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
        expected_revision: revisionRef.current,
        request_id: crypto.randomUUID(),
      });
      if (current()) {
        revisionRef.current = result.revision;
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

  async function handleBatchConfirm() {
    if (batchPending || dispatchActive.current || !latestExtract?.id || !unconfirmedKeyItems.length || !valid(scope)) {
      return;
    }
    const controller = batchAbort.current = new AbortController();
    const current = () => !controller.signal.aborted && valid(scope);
    setBatchPending(true);
    setWorkbenchError('');
    let rev = snapshot.revision;
    let confirmedCount = 0;
    try {
      for (const item of unconfirmedKeyItems) {
        if (!current()) break;
        const result = await request<Snapshot>(path, controller.signal, {
          action: 'verify',
          payload: {
            extract_id: latestExtract.id,
            item_id: item.id,
            decision: 'confirmed',
            reason: '已对照原页批量核验确认',
          },
          expected_revision: rev,
          request_id: crypto.randomUUID(),
        });
        if (!current()) break;
        rev = result.revision;
        confirmedCount += 1;
        setData(result);
      }
      if (current() && confirmedCount > 0) {
        setMessage(`已一键确认 ${confirmedCount} 条核心要点。`);
      }
    } catch (err) {
      if (!current()) return;
      const { status, code } = err as { status?: number; code?: string };
      if (status === 401 || status === 403 || code === 'draft_missing' || code === 'source_missing') {
        reload();
        return;
      }
      setWorkbenchError(failure(err));
    } finally {
      if (batchAbort.current === controller) batchAbort.current = null;
      if (current()) setBatchPending(false);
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
      performance: r.result.performance ?? null,
      created_at: r.created_at,
      gaps: r.result.gaps,
    }));
  const currentMarket = coverageSnapshot?.input_market
    || reproRuns[0]?.input_market
    || reproRuns[0]?.source_market
    || undefined;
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
  const hasExtractedItems = Boolean(evidence?.result.items?.length);

  const canExtract = available.includes('extract');
  const canVerify = available.includes('verify') && Boolean(latestExtract?.id);

  // Unified stage readiness & next-step CTA conditions across Steps 2–7
  const coverageReadyForNext = Boolean(
    coverageSnapshot && (coverageSnapshot.status === 'complete' || coverageSnapshot.status === 'partial'),
  );
  const hasCompleteRepro = reproRuns.some(r => r.status === 'complete');
  const hasReviewAssignment = usable.some(r => r.action === 'assign_review' && r.result.status !== 'blocked');
  const latestReview = usable.find(r => r.action === 'review');
  const latestDecision = usable.find(r => r.action === 'decide');
  const hasApprovedDecision = usable.some(
    r => r.action === 'decide' && r.result.decision === 'approve' && r.result.status !== 'blocked',
  );
  const hasPersistedBacktest = usable.some(
    r => r.action === 'backtest' && r.result.status !== 'blocked',
  );
  const hasActiveSimulation = simulationRuns(snapshot).some(r => !r.ended);

  const canCheckData = stage === 'coverage' && available.includes('check_data');
  const canReproduceAction = stage === 'reproduction'
    && (available.includes('reproduce') || available.includes('compare') || available.includes('assign_review'));
  const canReviewAction = stage === 'review'
    && (available.includes('decide') || available.includes('assign_review'));
  const canInboxAction = stage === 'inbox' && available.includes('review');
  const canSimulationAction = stage === 'simulation' && visibleOperations.length > 0;
  const canImprovementAction = stage === 'improvement' && visibleOperations.length > 0;

  let drawerOperations: Action[] = [];
  let secondaryOperations: Action[] = [];
  let drawerTitle = '';
  if (stage === 'coverage') {
    drawerOperations = visibleOperations.filter(a => a === 'check_data');
    secondaryOperations = visibleOperations.filter(a => a !== 'check_data');
    drawerTitle = '执行数据核验';
  } else if (stage === 'reproduction') {
    const includeAssignInDrawer = !hasReviewAssignment || !available.includes('reproduce');
    drawerOperations = visibleOperations.filter(
      a => a === 'reproduce' || a === 'compare' || (includeAssignInDrawer && a === 'assign_review'),
    );
    secondaryOperations = visibleOperations.filter(a => !drawerOperations.includes(a));
    drawerTitle = '策略复现与版本对照操作';
  } else if (stage === 'review') {
    drawerOperations = visibleOperations;
    drawerTitle = '复核与验收操作';
  } else if (stage === 'inbox') {
    drawerOperations = visibleOperations;
    drawerTitle = '提交受托独立意见';
  } else if (stage === 'simulation') {
    drawerOperations = visibleOperations;
    drawerTitle = '模拟运行操作';
  } else if (stage === 'improvement') {
    drawerOperations = visibleOperations;
    drawerTitle = '改进与更正操作';
  }

  const shouldAutoOpenDrawer =
    (stage === 'coverage' && coverageSnapshot === null && available.includes('check_data'))
    || (stage === 'reproduction' && reproRuns.length === 0 && (available.includes('reproduce') || available.includes('assign_review')))
    || (stage === 'review' && !latestDecision && (available.includes('decide') || available.includes('assign_review')))
    || (stage === 'inbox' && !latestReview && available.includes('review'));

  const actionDrawerOpen = stage !== 'evidence' && drawerOperations.length > 0
    ? (actionDrawerOverride ?? shouldAutoOpenDrawer)
    : false;
  const toggleActionDrawer = () => setActionDrawerOverride(prev => !(prev ?? shouldAutoOpenDrawer));

  return <>
    <section
      className="rsi-project-header rsi-project-header-compact"
      aria-label="研究项目概览"
      data-rsi-project-header=""
      data-draft-id={data.draft_id}
    >
      <div className="rsi-header-row-top">
        <nav className="rsi-workflow-stepper" aria-label="研究工作流阶段" data-rsi-workflow-stepper="">
          {WORKFLOW_STEPS.map((step) => {
            const isCurrent = step.stage === stage;
            const inner = (
              <>
                <span className="rsi-step-num" aria-hidden="true">{step.num}</span>
                <span>{step.label}</span>
              </>
            );
            return (
              <span key={step.stage} className="rsi-workflow-step-wrap">
                {reviewer ? (
                  <span
                    className="rsi-workflow-step"
                    aria-current={isCurrent ? 'step' : undefined}
                    data-active={isCurrent ? 'true' : undefined}
                  >
                    {inner}
                  </span>
                ) : (
                  <a
                    className="rsi-workflow-step"
                    href={stageUrl(step.stage, data.draft_id)}
                    aria-current={isCurrent ? 'step' : undefined}
                    data-active={isCurrent ? 'true' : undefined}
                  >
                    {inner}
                  </a>
                )}
              </span>
            );
          })}
        </nav>

        <div className="rsi-project-header-actions">
          {/* Strictly ONE Primary CTA per stage */}
          {stage === 'evidence' && !hasExtractedItems && canExtract ? (
            <Button
              size="sm"
              variant="primary"
              data-rsi-primary-cta="extract"
              aria-expanded={extractDrawerOpen}
              onClick={() => setExtractDrawerOpen(open => !open)}
            >
              <ShellIcon name="spark" className="ui-icon" />
              AI 解读研报
            </Button>
          ) : stage === 'evidence' && hasExtractedItems && unconfirmedKeyItems.length > 0 && canVerify ? (
            <Button
              size="sm"
              variant="primary"
              pending={batchPending}
              disabled={dispatchPending}
              data-rsi-primary-cta="batch-confirm"
              onClick={() => void handleBatchConfirm()}
            >
              <ShellIcon name="check" className="ui-icon" />
              一键确认核心要点 ({unconfirmedKeyItems.length})
            </Button>
          ) : stage === 'evidence' && allKeyConfirmed && !reviewer ? (
            <a
              className="rwb-button rwb-button-primary rwb-button-sm rsi-cta-link"
              data-rsi-primary-cta="next-coverage"
              href={stageUrl('coverage', data.draft_id)}
            >
              下一步：数据核验 →
            </a>
          ) : stage === 'coverage' && coverageReadyForNext && !reviewer ? (
            <a
              className="rwb-button rwb-button-primary rwb-button-sm rsi-cta-link"
              data-rsi-primary-cta="next-reproduction"
              href={stageUrl('reproduction', data.draft_id)}
            >
              下一步：策略复现 →
            </a>
          ) : stage === 'coverage' && canCheckData ? (
            <Button
              size="sm"
              variant="primary"
              data-rsi-toggle-action="coverage"
              data-rsi-primary-cta="check-data"
              aria-expanded={actionDrawerOpen}
              onClick={toggleActionDrawer}
            >
              <ShellIcon name="database" className="ui-icon" />
              执行数据核验
            </Button>
          ) : stage === 'reproduction' && hasCompleteRepro && !reviewer ? (
            <a
              className="rwb-button rwb-button-primary rwb-button-sm rsi-cta-link"
              data-rsi-primary-cta="next-review"
              href={stageUrl('review', data.draft_id)}
            >
              下一步：独立复核 →
            </a>
          ) : stage === 'reproduction' && canReproduceAction ? (
            <Button
              size="sm"
              variant="primary"
              data-rsi-toggle-action="reproduction"
              data-rsi-primary-cta="reproduce"
              aria-expanded={actionDrawerOpen}
              onClick={toggleActionDrawer}
            >
              <ShellIcon name="play" className="ui-icon" />
              运行策略复现
            </Button>
          ) : stage === 'review' && hasApprovedDecision && !reviewer ? (
            <a
              className="rwb-button rwb-button-primary rwb-button-sm rsi-cta-link"
              data-rsi-primary-cta="next-backtest"
              href={stageUrl('backtest', data.draft_id)}
            >
              下一步：回测验证 →
            </a>
          ) : stage === 'review' && canReviewAction ? (
            <Button
              size="sm"
              variant="primary"
              data-rsi-toggle-action="review"
              data-rsi-primary-cta="review-decide"
              aria-expanded={actionDrawerOpen}
              onClick={toggleActionDrawer}
            >
              <ShellIcon name="shield" className="ui-icon" />
              复核与验收操作
            </Button>
          ) : stage === 'inbox' && canInboxAction && !latestReview ? (
            <Button
              size="sm"
              variant="primary"
              data-rsi-toggle-action="inbox"
              aria-expanded={actionDrawerOpen}
              onClick={toggleActionDrawer}
            >
              <ShellIcon name="shield" className="ui-icon" />
              提交独立意见
            </Button>
          ) : stage === 'backtest' && hasPersistedBacktest && !reviewer ? (
            <a
              className="rwb-button rwb-button-primary rwb-button-sm rsi-cta-link"
              data-rsi-primary-cta="next-simulation"
              href={stageUrl('simulation', data.draft_id)}
            >
              下一步：模拟运行 →
            </a>
          ) : stage === 'simulation' && hasActiveSimulation && !reviewer ? (
            <a
              className="rwb-button rwb-button-primary rwb-button-sm rsi-cta-link"
              data-rsi-primary-cta="next-improvement"
              href={stageUrl('improvement', data.draft_id)}
            >
              下一步：持续改进 →
            </a>
          ) : stage === 'simulation' && canSimulationAction ? (
            <Button
              size="sm"
              variant="primary"
              data-rsi-toggle-action="simulation"
              aria-expanded={actionDrawerOpen}
              onClick={toggleActionDrawer}
            >
              <ShellIcon name="activity" className="ui-icon" />
              模拟运行操作
            </Button>
          ) : stage === 'improvement' && canImprovementAction ? (
            <Button
              size="sm"
              variant="primary"
              data-rsi-toggle-action="improvement"
              aria-expanded={actionDrawerOpen}
              onClick={toggleActionDrawer}
            >
              <ShellIcon name="sliders" className="ui-icon" />
              改进与更正操作
            </Button>
          ) : null}

          {/* ONE Liquid-Glass ⋯ Overflow Menu housing all secondary actions */}
          <details className="rsi-more-menu" data-rsi-more-menu="">
            <summary
              className="rwb-button rwb-button-ghost rwb-button-sm rsi-more-trigger"
              aria-label="更多操作"
              data-tooltip="更多操作"
            >
              <ShellIcon name="more" className="ui-icon" />
            </summary>
            <div className="rsi-more-menu-panel" role="menu">
              {stage === 'evidence' && hasExtractedItems && canExtract ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-toggle-extract=""
                  aria-expanded={extractDrawerOpen}
                  onClick={e => {
                    setExtractDrawerOpen(open => !open);
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="spark" className="ui-icon" />
                  <span>重新提取研报</span>
                </button>
              ) : null}
              {stage === 'coverage' && coverageReadyForNext && canCheckData ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-toggle-action="coverage"
                  aria-expanded={actionDrawerOpen}
                  onClick={e => {
                    toggleActionDrawer();
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="database" className="ui-icon" />
                  <span>重新执行数据核验</span>
                </button>
              ) : null}
              {stage === 'reproduction' && hasCompleteRepro && canReproduceAction ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-toggle-action="reproduction"
                  aria-expanded={actionDrawerOpen}
                  onClick={e => {
                    toggleActionDrawer();
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="play" className="ui-icon" />
                  <span>新增 / 运行复现版本</span>
                </button>
              ) : null}
              {stage === 'review' && hasApprovedDecision && canReviewAction ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-toggle-action="review"
                  aria-expanded={actionDrawerOpen}
                  onClick={e => {
                    toggleActionDrawer();
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="shield" className="ui-icon" />
                  <span>复核与验收操作</span>
                </button>
              ) : null}
              {stage === 'inbox' && latestReview && canInboxAction ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-toggle-action="inbox"
                  aria-expanded={actionDrawerOpen}
                  onClick={e => {
                    toggleActionDrawer();
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="shield" className="ui-icon" />
                  <span>提交独立意见</span>
                </button>
              ) : null}
              {stage === 'simulation' && hasActiveSimulation && canSimulationAction ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-toggle-action="simulation"
                  aria-expanded={actionDrawerOpen}
                  onClick={e => {
                    toggleActionDrawer();
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="activity" className="ui-icon" />
                  <span>模拟运行操作</span>
                </button>
              ) : null}
              {!reviewer && (stage === 'simulation' || stage === 'improvement') && onOpenPrelive ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-open-prelive=""
                  onClick={e => {
                    onOpenPrelive();
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="listChecks" className="ui-icon" />
                  <span>实盘前自检</span>
                </button>
              ) : null}
              <button
                type="button"
                role="menuitem"
                className="rsi-menu-item"
                onClick={e => {
                  reload();
                  closeDetailsMenu(e.currentTarget);
                }}
              >
                <ShellIcon name="refresh" className="ui-icon" />
                <span>刷新记录</span>
              </button>
              <a
                role="menuitem"
                className="rsi-menu-item"
                href={stageUrl(stage)}
                onClick={e => closeDetailsMenu(e.currentTarget)}
              >
                <ShellIcon name="folder" className="ui-icon" />
                <span>{reviewer ? '返回委派列表' : '切换项目'}</span>
              </a>
              {!reviewer ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  data-rsi-open-admin-grants=""
                  onClick={e => {
                    setAdminDrawerOpen(true);
                    closeDetailsMenu(e.currentTarget);
                  }}
                >
                  <ShellIcon name="key" className="ui-icon" />
                  <span>授权与数据绑定</span>
                </button>
              ) : null}
              {!reviewer ? (
                <button
                  type="button"
                  role="menuitem"
                  className="rsi-menu-item"
                  onClick={e => {
                    closeDetailsMenu(e.currentTarget);
                    const ctrl = document.querySelector<HTMLDetailsElement>('[data-rsi-utility="controls"]');
                    if (ctrl) {
                      ctrl.open = true;
                      ctrl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                    }
                  }}
                >
                  <ShellIcon name="sliders" className="ui-icon" />
                  <span>停止与恢复控制</span>
                </button>
              ) : null}
            </div>
          </details>
        </div>
      </div>

      <div className="rsi-header-row-context">
        <h2
          className="rsi-project-title rsi-m2-ellipsis"
          data-tooltip={`${projectTitle}（项目编号 ${data.draft_id}）`}
        >
          {projectTitle}
        </h2>
        <span className="rsi-context-meta-group">
          <Badge tone={data.mode === 'sample' ? 'warning' : 'neutral'}>{modeName(data.mode)}</Badge>
          {showSourceSubtitle ? (
            <>
              <span className="rsi-context-dot" aria-hidden="true">·</span>
              <span className="rsi-project-source rsi-m2-ellipsis" data-tooltip={sourceTitle || cleanSourceTitle}>
                {cleanSourceTitle}
              </span>
            </>
          ) : null}
        </span>
        {asOf ? (
          <span
            className="rsi-project-meta-item rsi-m2-num-inline"
            data-tooltip={`项目编号 ${data.draft_id} · 修订 v${data.revision}`}
          >
            研究时点 {asOf}
          </span>
        ) : (
          <span
            className="rsi-project-meta-item rsi-m2-num-inline"
            data-tooltip={`项目编号 ${data.draft_id}`}
          >
            修订 v{data.revision}
          </span>
        )}
      </div>
    </section>
    {stage === 'evidence' && extractDrawerOpen && canExtract ? (
      <section className="rsi-inline-extract-panel" aria-label="AI 研报解读配置" data-rsi-inline-extract="">
        <div className="rsi-inline-extract-head">
          <strong>AI 研报解读与分页提取</strong>
          <Button size="sm" variant="ghost" onClick={() => setExtractDrawerOpen(false)}>收起</Button>
        </div>
        <Operation
          key={`${data.revision}-extract-inline`}
          action="extract"
          path={path}
          scope={scope}
          version={data.revision}
          view={data}
          onDenied={reload}
          onSuccess={result => {
            if ('global' in result) return;
            setData(result);
            setExtractDrawerOpen(false);
            setMessage(`${actions.extract}请求已记录，请核对结果和缺口。`);
          }}
        />
      </section>
    ) : null}
    {stage !== 'evidence' && actionDrawerOpen && drawerOperations.length > 0 ? (
      <section
        className="rsi-inline-action-panel"
        aria-label={drawerTitle}
        data-rsi-inline-action={stage}
      >
        <div className="rsi-inline-action-head">
          <strong>{drawerTitle}</strong>
          <Button size="sm" variant="ghost" onClick={() => setActionDrawerOverride(false)}>收起</Button>
        </div>
        <div className="rsi-inline-action-body">
          {drawerOperations.map(action => (
            <Operation
              key={`${data.revision}-${action}-inline-${action === 'reproduce' && sensitivityPrefill ? `${sensitivityPrefill.window}-${sensitivityPrefill.threshold}` : 'base'}`}
              action={action}
              path={path}
              scope={scope}
              version={data.revision}
              view={data}
              sensitivityPrefill={action === 'reproduce' ? sensitivityPrefill : null}
              onDenied={reload}
              onSuccess={result => {
                if ('global' in result) return;
                setData(result);
                setActionDrawerOverride(false);
                setSensitivityPrefill(null);
                setMessage(`${actions[action]}请求已记录，请核对结果和缺口。`);
              }}
            />
          ))}
        </div>
      </section>
    ) : null}
    {!!data.isolated_count && <StatusBanner tone="warning">有 {data.isolated_count} 条历史记录因权限或来源变化已隔离。</StatusBanner>}
    {data.mode === 'sample' && <StatusBanner tone="info">样例仅用于流程验证，不能代替真实材料、用户批准或持续观察。</StatusBanner>}
    {workbenchError && <StatusBanner tone="danger" onDismiss={() => setWorkbenchError('')}>{workbenchError}</StatusBanner>}
    {message && <StatusBanner tone="success" onDismiss={() => setMessage('')}>{message}</StatusBanner>}

    {stage === 'evidence' && <RsiEvidenceWorkbench
      draftId={data.draft_id}
      apiBasePath={path}
      items={evidenceItems}
      coverage={evidence?.result.coverage}
      keyVerification={evidence?.result.key_verification}
      pageCount={evidence?.result.coverage?.pages ?? null}
      rawPdfHref={rawPdfHref}
      sourceTitle={cleanSourceTitle || sourceTitle}
      canVerify={canVerify}
      current={() => valid(scope)}
      onDenied={reload}
      onQuickVerify={latestExtract ? async (itemId, decision, reason) => {
        await dispatchCommand('verify', { extract_id: latestExtract.id, item_id: itemId, decision, reason });
      } : undefined}
    />}
    {stage === 'coverage' && <RsiCoverageMatrix coverage={coverageSnapshot} onRetry={reload} />}
    {stage === 'reproduction' && <RsiReproductionCompare
      runs={reproRuns}
      comparison={latestComparison}
      loading={dispatchPending}
      error={workbenchError}
      draftId={data.draft_id}
      onRetry={reload}
      onTriggerCompare={available.includes('compare') ? runIds => {
        if (runIds.length >= 2) void dispatchCommand('compare', { run_ids: runIds }).catch(() => {});
      } : undefined}
      onApplySensitivityParams={available.includes('reproduce') ? ({ window: win, threshold }) => {
        setSensitivityPrefill({ window: win, threshold });
        setActionDrawerOverride(true);
        setMessage(`已预填敏感性网格参数（窗口 ${win} 月 · 阈值 ${threshold}），请在上方「策略复现」表单中核对并提交。`);
      } : undefined}
    />}
    {(stage === 'review' || stage === 'inbox') && <ReviewStageSummary snapshot={data} isInbox={reviewer} />}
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
      {onOpenPrelive ? (
        <div className="rsi-wave11-inline-jump">
          <Button size="sm" variant="ghost" data-rsi-prelive-quick-link="" onClick={onOpenPrelive}>
            <ShellIcon name="listChecks" className="ui-icon" />
            查看实盘前自检（A03–A20 门禁与月度审计包）
          </Button>
        </div>
      ) : null}
      <RsiSimulationCockpit snapshot={data} controlsUrl={stageUrl('controls')} onRefresh={reload} />
      <ObservationSummary view={data} />
    </>}
    {stage === 'improvement' && <>
      {onOpenPrelive ? (
        <div className="rsi-wave11-inline-jump">
          <Button size="sm" variant="ghost" data-rsi-prelive-quick-link="" onClick={onOpenPrelive}>
            <ShellIcon name="listChecks" className="ui-icon" />
            查看实盘前自检（核验改进隔离与模拟观察进度）
          </Button>
        </div>
      ) : null}
      <RsiImprovementCard
        snapshot={data}
        improveRecord={usable.find(r => r.action === 'improve')}
        correctRecord={usable.find(r => r.action === 'correct')}
      />
    </>}

    {!available.length && <StatusBanner tone="warning">{data.controls?.research_paused ? '研究已暂停，请核对全局与项目停止状态。' : prerequisite[stage]}</StatusBanner>}

    <section className="rsi-utility-footer" aria-label="更多操作与历史记录" data-rsi-utility-footer="">
      {stage === 'evidence' && visibleOperations.length > 0 && (
        <details
          className="rsi-utility-details"
          open={!hasExtractedItems}
          data-rsi-utility="operations"
        >
          <summary>
            <span>经典原文与人工登记</span>
            <span className="rsi-utility-hint">{visibleOperations.map(action => actions[action]).join(' · ')}</span>
          </summary>
          <div className="rsi-utility-body">
            {visibleOperations.map(action => <Operation key={`${data.revision}-${action}`} {...{ action, path, scope }} version={data.revision} view={data} onDenied={reload}
              onSuccess={result => { if ('global' in result) return; setData(result); setMessage(`${actions[action]}请求已记录，请核对结果和缺口。`); }} />)}
            <EvidencePanel {...{ data, path, scope }} onDenied={reload} />
          </div>
        </details>
      )}
      {stage === 'evidence' && !visibleOperations.length && (
        <details className="rsi-utility-details" data-rsi-utility="classic-evidence">
          <summary>
            <span>经典原文页码查看与引文列表</span>
            <span className="rsi-utility-hint">纯文本逐页检索</span>
          </summary>
          <div className="rsi-utility-body">
            <EvidencePanel {...{ data, path, scope }} onDenied={reload} />
          </div>
        </details>
      )}
      {stage !== 'evidence' && secondaryOperations.length > 0 && (
        <details className="rsi-utility-details" data-rsi-utility="secondary-operations">
          <summary>
            <span>更多阶段操作</span>
            <span className="rsi-utility-hint">{secondaryOperations.map(action => actions[action]).join(' · ')}</span>
          </summary>
          <div className="rsi-utility-body">
            {secondaryOperations.map(action => (
              <Operation
                key={`${data.revision}-${action}-secondary`}
                action={action}
                path={path}
                scope={scope}
                version={data.revision}
                view={data}
                onDenied={reload}
                onSuccess={result => {
                  if ('global' in result) return;
                  setData(result);
                  setMessage(`${actions[action]}请求已记录，请核对结果和缺口。`);
                }}
              />
            ))}
          </div>
        </details>
      )}
      <details className="rsi-utility-details" data-rsi-utility="history">
        <summary>
          <span>操作与历史记录</span>
          <span className="rsi-utility-hint rsi-m2-num-inline">{data.records.length} 条记录</span>
        </summary>
        <div className="rsi-utility-body">
          <Results view={data} stage={stage} />
        </div>
      </details>
      {!reviewer && (
        <details className="rsi-utility-details" data-rsi-utility="controls">
          <summary>
            <span>项目停止与恢复</span>
            <span className="rsi-utility-hint">{data.controls?.research_paused ? '已暂停' : '运行中'}</span>
          </summary>
          <div className="rsi-utility-body">
            <StopPanel scope={scope} draft={data.draft_id} onChange={reload} />
          </div>
        </details>
      )}
    </section>
    {!reviewer ? (
      <RsiAdminGrantDrawer
        open={adminDrawerOpen}
        onClose={() => setAdminDrawerOpen(false)}
        currentMarket={currentMarket}
        onChanged={reload}
      />
    ) : null}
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
  const hasProject = stage !== 'controls' && Boolean(id && !['.', '..'].includes(id));
  const rawW11 = get('w11');
  const [subView, setSubView] = useState<Wave11SubView>(() => parseWave11SubView(rawW11));
  useEffect(() => {
    setSubView(parseWave11SubView(rawW11));
  }, [rawW11, hasProject, stage, id, account]);
  const rsi600Request = useCallback(
    <T,>(reqPath: string, init?: RequestInit) => rsi600FetchJson<T>(reqPath, init, account || undefined),
    [account],
  );

  if (!Object.hasOwn(rsiStages, stage)) return <a href={projects}>返回研究项目</a>;
  const showWave11SubNav = stage !== 'controls' && !review;
  const effectiveSubView: Wave11SubView = !showWave11SubNav ? 'workflow' : subView;
  const layoutMode = effectiveSubView !== 'workflow'
    ? 'gallery'
    : hasProject && stage === 'evidence'
      ? 'split'
      : 'gallery';

  return <div key={JSON.stringify(scope)} className="rwb-ops-stack rwb-sp-ops-editorial rwb-drafts rwb-rsi" data-rsi-stage={stage} data-rsi-layout={layoutMode} data-rsi-subview={effectiveSubView}>
    {!hasProject ? (
      <header className="rsi-stage-header">
        <h1>{rsiStages[stage]}</h1>
        <a className="rsi-header-link" href={projects}>研究项目</a>
      </header>
    ) : null}
    {showWave11SubNav ? (
      <Wave11SubNav active={effectiveSubView} onSelect={setSubView} />
    ) : null}
    {effectiveSubView === 'autopilot' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载自主投研" />}>
        <LazyAutopilotResearchHub
          currentDraftId={hasProject ? id : undefined}
          accountId={account || undefined}
          fetchJson={rsi600Request}
        />
      </Suspense>
    ) : effectiveSubView === 'studio' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载策略工坊" />}>
        <LazyStrategyStudioWorkspace fetchJson={rsi600Request} />
      </Suspense>
    ) : effectiveSubView === 'knowledge' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载知识图谱" />}>
        <LazyKnowledgeGraphWorkspace
          accountId={account || undefined}
          fetchJson={rsi600Request}
        />
      </Suspense>
    ) : effectiveSubView === 'deep' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载深度投研" />}>
        <LazyDeepResearchCenter fetchJson={rsi600Request} />
      </Suspense>
    ) : effectiveSubView === 'portfolio' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载组合决策" />}>
        <LazyPortfolioDecisionCenter fetchJson={rsi600Request} />
      </Suspense>
    ) : effectiveSubView === 'personal' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载个人考场" />}>
        <LazyPersonalExamHub
          accountId={account || undefined}
          fetchJson={rsi600Request}
        />
      </Suspense>
    ) : effectiveSubView === 'matrix' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载 600 问总览" />}>
        <LazyRsi600MatrixPanel fetchJson={rsi600Request} />
      </Suspense>
    ) : effectiveSubView === 'forecasts' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载预测账本" />}>
        <LazyRsiForecastLedgerPanel
          draftId={hasProject ? id : undefined}
          accountId={account || undefined}
          fetchJson={wave11FetchJson}
        />
      </Suspense>
    ) : effectiveSubView === 'evolution' ? (
      <Suspense fallback={<StateView variant="loading" layout="table" title="加载进化中心" />}>
        <LazyRsiEvolutionCenterPanel
          currentDraftId={hasProject ? id : undefined}
          accountId={account || undefined}
          fetchJson={wave11FetchJson}
        />
      </Suspense>
    ) : effectiveSubView === 'prelive' ? (
      hasProject ? (
        <Suspense fallback={<StateView variant="loading" layout="table" title="加载实盘前自检" />}>
          <LazyRsiPreliveReadinessPanel
            draftId={id}
            accountId={account || undefined}
            fetchJson={wave11FetchJson}
          />
        </Suspense>
      ) : (
        <StateView
          variant="empty"
          title="请先选择一个研究项目以执行实盘前自检"
          action={
            <Button type="button" variant="secondary" size="sm" onClick={() => setSubView('workflow')}>
              返回研究主流程选择项目
            </Button>
          }
        >
          实盘自检（A03–A20 门禁、观察进度与月度审计包）按研究草稿逐项核验，进入任一项目后即可查看完整检查清单。
        </StateView>
      )
    ) : stage === 'controls' ? (
      <StopPanel scope={scope} />
    ) : hasProject ? (
      <Research
        {...{ stage, path, scope }}
        onOpenPrelive={!review ? () => setSubView('prelive') : undefined}
      />
    ) : review ? (
      <Inbox scope={scope} />
    ) : (
      <Projects {...{ stage, scope }} />
    )}
  </div>;
}
