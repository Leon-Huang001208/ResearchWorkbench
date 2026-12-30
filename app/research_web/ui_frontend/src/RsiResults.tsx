import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Badge, Button } from './components';
import { currentHash, request } from './ResearchDrafts';
import { resolveCurrentAccountId } from './device-prefs';
import { actions, modeName, statusName, steps, simulationRuns, usableEntries, type Evidence, type Gap, type Snapshot } from './rsi-model';
import { type Stage } from './rsi-navigation';

type Page = { page: number; source_id: string; version: string; text: string };
const decisions: Record<string, string> = { pending: '待核实', confirmed: '已确认', rejected: '不符合', uncertain: '存疑' };
const labels: Record<string, string> = {
  missing_periods: '遗漏策略月', observation_month: '观察月（UTC）', signal_window: '信号重算窗口', used: '已用于委托',
  missing_days: '缺少对账的天数', missing_events: '缺少的必经事件', elapsed_days: '已过天数', started_at: '启动时间',
  target_market: '迁移市场', input_market: '数据标的', signal: '策略信号', signal_id: '信号编号', order_check: '委托校验',
  fields: '字段覆盖', points: '逐期数据', available: '可用', missing: '缺失', expected: '应有', period: '期间', field: '字段',
  status: '状态', reason: '原因', value: '值', visible_at: '可见时间', version: '版本', evidence_refs: '依据引用',
  theory: '理论策略', vehicle: '投资载体', account: '个人账户', ledger: '账户余额', differences: '差额', entries: '事件流水',
  periods: '逐期复算', target: '目标仓位', triggered: '触发', percentile: '分位', variant: '版本类型', parameters: '参数',
  reviewer: '复核人', conclusion: '结论', counterexamples: '反例', decision: '决定', sample_use: '样本用途',
  first_difference: '首次分歧', impact: '影响', controls: '运行限制', pending: '在途', state: '模拟状态',
  cash: '现金', fees: '费用', settlement: '待结算', positions: '持仓', nav: '净值', dividends: '分红', fx: '汇兑',
  duration: '观察天数', required_events: '必经事件', limits: '风险限制', expires_at: '有效期至', observation_complete: '观察是否完成',
  affected: '受影响记录', deviation: '偏差', cause: '原因', control: '对照', cost: '成本', failures: '失败记录',
  coverage: '全文引文覆盖（字符）', key_verification: '关键核验', numerator: '分子', denominator: '分母', items: '原文清单',
  quote: '引文', locator: '位置', page: '页码', rule: '原意', data_rule: '数据窗口', verification: '核验情况',
};
function Values({ value }: { value: unknown }) {
  const [limit, setLimit] = useState(20);
  const [open, setOpen] = useState(false);
  if (value == null) return <>未知</>;
  if (typeof value === 'boolean') return <>{value ? '是' : '否'}</>;
  if (typeof value !== 'object') return <>{String(value) || '—'}</>;
  const entries = Object.entries(value);
  if (!entries.length) return <>无</>;
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{entries.length} 项</summary>
    {open && <><dl>{entries.slice(0, limit).map(([key, item]) => <div key={key}>
      <dt>{Array.isArray(value) ? String(Number(key) + 1) : labels[key] || key}</dt><dd><Values value={item} /></dd>
    </div>)}</dl>{entries.length > limit && <Button size="sm" onClick={() => setLimit(limit + 50)}>再看 50 项</Button>}</>}
  </details>;
}
function Gaps({ gaps }: { gaps: Gap[] }) {
  return <>{gaps.map((gap, i) => <div className="rwb-draft-material" key={i}><dl>
    <dt>已完成</dt><dd>{gap.completed}</dd><dt>阻塞</dt><dd>{gap.blocked}</dd>
    <dt>影响</dt><dd>{gap.impact}</dd><dt>恢复条件</dt><dd>{gap.resume}</dd>
  </dl></div>)}</>;
}
export function ObservationSummary({ view }: { view: Snapshot }) {
  return <>{simulationRuns(view).map(({ id, latest, label }) => {
    const { started_at, duration, expires_at, signal, missing_periods, missing_days, gaps } = latest.result;
    return <section className="rwb-draft-material" key={id} aria-label={`模拟进度 ${id}`}>
      <strong>{label}</strong>
      <div>启动 {started_at ?? '未知'} · 冻结观察期 {duration ?? '未知'} 天 · 批准至 {expires_at ?? '未知'}</div>
      {signal && <div>最近信号 {signal.id} · UTC 观察月 {signal.observation_month ?? '未记录'} · 策略月 {signal.period} · 目标仓位 {signal.target}</div>}
      {missing_days !== undefined && <div>缺少对账 {missing_days} 天</div>}
      {missing_periods && <div>遗漏策略月 · {missing_periods.join('、') || '无'}</div>}
      {!!missing_periods?.length && <div role="status">{[...new Set(gaps.map(gap => gap.impact).filter(Boolean))].join('；') || '缺期会阻碍持续运行验收。'}</div>}
    </section>;
  })}</>;
}
export function Results({ view, stage }: { view: Snapshot; stage: Stage }) {
  const rows = [...view.records].reverse();
  const superseded = new Set(view.superseded);
  const latest = (stage === 'simulation' ? rows.filter(r => r.current !== false) : usableEntries(view)).find(r => steps[stage].includes(r.action));
  return <>
    {latest && <section className="rwb-draft-material" aria-label="本页最新结果">
      <div className="rwb-draft-row"><h2>{superseded.has(latest.id) && '已被替代 · '}{actions[latest.action]} · {statusName(latest.result.status)}</h2><span>{latest.created_at}</span></div>
      {latest.action === 'check_data' && latest.result.fields?.map(f => <strong key={f.field}>{f.field} · 可用 {f.available}/{f.expected} · 缺 {f.missing} 期</strong>)}
      <Gaps gaps={latest.result.gaps} />
      {Object.entries(latest.result).filter(([key]) => !['gaps', 'status', 'items'].includes(key)).map(([key, value]) => <div className="rwb-draft-actions" key={key}><strong>{labels[key] || key}</strong><Values value={value} /></div>)}
    </section>}
    {!!view.gaps.length && <details><summary>当前缺口 · {view.gaps.length}</summary><Gaps gaps={view.gaps} /></details>}
    <h2>项目历史 · {rows.length}</h2>
    {rows.map(r => <details key={r.id} className="rsi-history">
      <summary>{actions[r.action] ?? r.action} · {statusName(r.result.status)} · {r.current === false ? '历史版本 · ' : superseded.has(r.id) ? '已被替代 · ' : ''}{r.created_at} · {r.actor}</summary>
      <div>{modeName(r.mode)} · {r.id}</div><div>关联记录 {r.inputs.join('、') || '无'}</div>
      <Gaps gaps={r.result.gaps} /><Values value={r.result} />
    </details>)}
  </>;
}
export function EvidencePanel({ data, path, scope, onDenied }: { data: Snapshot; path: string; scope: { hash: string; account: string }; onDenied: () => void }) {
  const [page, setPage] = useState<Page>();
  const [message, setMessage] = useState('');
  const [quote, setQuote] = useState('');
  const active = useRef<AbortController | null>(null);
  const target = useRef<HTMLDivElement>(null);
  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => { if (page) target.current?.scrollIntoView({ block: 'nearest' }); }, [page]);
  const result = usableEntries(data).find(r => r.action === 'extract' || r.action === 'verify')?.result;
  const ratio = (r: { numerator: number; denominator: number | null } | undefined) => `${r?.numerator ?? '未知'}/${r?.denominator ?? '未知'}`;
  async function read(number: number, item?: Evidence) {
    const valid = () => currentHash() === scope.hash && resolveCurrentAccountId() === scope.account;
    if (!valid()) return;
    active.current?.abort();
    const controller = active.current = new AbortController();
    setMessage('正在读取原件…'); setPage(undefined); setQuote(item?.quote || '');
    try {
      const response = await request<Page>(`${path}/pages/${number}`, controller.signal);
      if (!controller.signal.aborted && valid()) { setPage(response); setMessage(''); }
    } catch (error) {
      if (controller.signal.aborted || !valid()) return;
      if ([401, 403].includes((error as { status: number }).status)) onDenied();
      else setMessage('该页不可读，请核对原件、页码和授权。');
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); void read(Number(new FormData(event.currentTarget).get('page')));
  }
  const index = quote && page ? page.text.indexOf(quote) : -1;
  return <>
    <form aria-label="查看原文" onSubmit={submit}><div className="rwb-draft-actions">
      <label>原文页码 <input className="rwb-input" type="number" name="page" required min={1} defaultValue={1} /></label>
      <Button type="submit">查看原文</Button>
    </div></form>
    {message && <div role="status">{message}</div>}
    {page && <div ref={target} className="rwb-draft-material">
      <strong>{page.source_id} · 版本 {page.version} · 第 {page.page} 页</strong>
      {quote && index < 0 && <span role="alert">本页未找到逐字引文，不能确认。</span>}
      <div className="rsi-original">{index < 0 ? page.text : <>{page.text.slice(0, index)}<mark ref={node => { node?.scrollIntoView({ block: 'nearest' }); }}>{quote}</mark>{page.text.slice(index + quote.length)}</>}</div>
    </div>}
    <div className="rwb-draft-row"><h2>证据清单</h2><span>全文引文覆盖（字符）{ratio(result?.coverage)} · 关键核验 {ratio(result?.key_verification)}</span></div>
    {result?.items?.map((item, i) => <div className="rwb-draft-row" key={item.id}>
      <div className="rwb-draft-copy"><strong>{i + 1} · {item.locator} · {item.kind} {item.key ? '· 关键' : ''}</strong>
        <q>{item.quote}</q><div>{item.rule}</div><span>{item.verification?.reason} {item.verification?.actor} {item.verification?.at}</span>
      </div>
      <Badge>{decisions[item.verification?.decision] || '待核实'}</Badge>
      <Button size="sm" onClick={() => void read(item.page, item)}>定位第 {item.page} 页</Button>
    </div>)}
  </>;
}
