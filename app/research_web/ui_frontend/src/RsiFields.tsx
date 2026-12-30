import { useState } from 'react';
import { Button, Field } from './components';
import { actions, statusName, type simulationRuns, type Action, type Entry, type Evidence } from './rsi-model';

function input(name: string, label: string, type = 'text', initial?: string | number, optional = false) {
  return <Field required={!optional} label={label}>{attrs => type === 'textarea'
    ? <textarea {...attrs} className="rwb-input" name={name} rows={3} required={!optional} defaultValue={initial} />
    : <input {...attrs} className="rwb-input" name={name} required={!optional} type={type} step={type === 'number' ? 'any' : undefined} defaultValue={initial} />}</Field>;
}
function select(name: string, label: string, options: Record<string, string>, initial = '', change?: (v: string) => void) {
  return <Field label={label} required>{attrs => <select {...attrs} className="rwb-input" required name={name}
    defaultValue={initial} onChange={e => change?.(e.currentTarget.value)}>
    <option value="">{Object.keys(options).length ? '请选择' : '暂无可选记录'}</option>
    {Object.entries(options).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
  </select>}</Field>;
}
const yesNo = { yes: '是', no: '否' };
const kindNames = { signal: '信号', fill: '成交', dividend: '分红', mark: '估值', fx: '汇兑', fee: '费用' };
const eventNames = { ...kindNames, order: '委托', settle: '结算', cancel: '撤单', pause: '暂停', end: '结束' };
const reason = () => input('reason', '依据与原因', 'textarea');
const expiry = () => input('expires_at', '有效期至（本地时间）', 'datetime-local');
const uses = { holdout: '独立保留', development: '开发验证', tuning: '调参' };
const outcomes = { defer: '暂缓', reject: '拒绝', supplement: '补证' };
const variants = { original: '原版', migration: '迁移', innovation: '创新' };
const evidenceKinds = { formula: '公式', table: '表格', footnote: '脚注', reference: '引用', rule: '规则', chart: '图表', text: '正文' };

function TradeFields({ row, sample = false, date, run }: { row?: number; sample?: boolean; date?: string; run?: ReturnType<typeof simulationRuns>[number] }) {
  const historical = row !== undefined;
  const prefix = historical ? `${row}.` : '';
  const receipts = { fill: '成交', settle: '结算', cancel: '撤单' };
  const kinds = historical ? kindNames : run?.ended ? receipts : run?.restricted ? { ...receipts, end: '结束' } : eventNames;
  const previous = run?.latest.result.signal;
  const outdated = previous?.observation_month && previous.observation_month !== new Date().toISOString().slice(0, 7);
  const signal = outdated || previous?.used ? undefined : previous;
  const [kind, setKind] = useState(sample && historical && row < 4 ? Object.keys(kindNames)[row] || '' : '');
  const amount = (key: string, label: string, value?: number, optional = false) => input(prefix + key, label, 'number', sample ? value : undefined, optional);
  return <div className="rsi-grid">
    {historical && <><input type="hidden" name="row" value={row} />{input(prefix + 'date', '日期', 'date', date)}</>}
    {select(prefix + 'kind', '事件类型', kinds, kind, setKind)}
    {!historical && kind === 'signal' && <span>
      每个 UTC 自然月用新事件编号登记一次信号。{sample ? '样例首月使用获批基线，随后按月推移。' : '按上一个 UTC 月末的数据重算获批策略。'}
      上月未用信号已失效，不能跨月委托。
    </span>}
    {kind === 'order' && <>
      {select('signal_id', '获批策略信号', signal ? { [signal.id]: `${signal.id} · ${signal.period} · 目标仓位 ${signal.target}` } : {}, signal?.id)}
      {!signal ? <span>{outdated && '旧月信号已失效。'}请先登记本次运行的当月策略信号。</span> : <span>委托数量须符合目标仓位差额、单笔限额和整手约束。</span>}
    </>}
    {!historical && ['order', 'fill', 'cancel', 'settle'].includes(kind) && input('order_id', '委托编号')}
    {((historical && kind === 'fill') || (!historical && kind === 'order' && !sample)) && <>{select(prefix + 'trading_day', '交易日', yesNo, sample ? 'yes' : '')}{select(prefix + 'suspended', '停牌', yesNo, sample ? 'no' : '')}</>}
    {['order', 'fill'].includes(kind) && amount('quantity', '数量（卖出为负）', 100)}
    {['order', 'fill', 'mark'].includes(kind) && amount('price', '价格', kind === 'mark' ? 11 : 10)}
    {['fee', 'fill'].includes(kind) && amount('fee', '费用', 2)}
    {['fee', 'fill', 'dividend'].includes(kind) && amount('tax', '税金', undefined, true)}
    {kind === 'fill' && amount('slippage', '每份滑点', undefined, true)}
    {kind === 'dividend' && amount('per_share', '每份分红', 0.1)}
    {kind === 'mark' && historical && amount('index_return', '指数收益率（小数）', 0.08)}
    {['order', 'fill', 'mark', 'dividend', 'fee', 'fx'].includes(kind) && amount('fx', '汇率（外币必填）', undefined, kind !== 'fx')}
  </div>;
}
function HistoryFields({ sample, period }: { sample: boolean; period?: string }) {
  const [rows, setRows] = useState(sample ? [0, 1, 2, 3] : [0]);
  const [year, month] = period?.split('-').map(Number) ?? [];
  return <>
    <div className="rsi-grid">
      {input('symbol', '载体代码', 'text', sample ? 'ETF1' : '')}{select('kind', '载体类型', { etf: 'ETF', stock: '股票', fund: '基金' }, sample ? 'etf' : '')}
      {input('listed_at', '上市日', 'date', sample ? '2020-01-01' : '')}{select('eligible', '有交易资格', yesNo, sample ? 'yes' : '')}
      {input('lot', '每手份额', 'number', sample ? 1 : '')}{input('currency', '币种', 'text', sample ? 'CNY' : '')}
      {input('account', '模拟账户标识', 'text', sample ? 'paper1' : '')}{input('cash', '初始现金', 'number', sample ? 10000 : '')}
    </div>
    {rows.map((row, i) => <section key={row} className="rwb-draft-material">
      <div className="rwb-draft-row"><strong>流水 {i + 1}</strong>
        {rows.length > 1 && <Button size="sm" onClick={() => setRows(rows.filter(r => r !== row))}>删除此行</Button>}
      </div>
      <TradeFields row={row} sample={sample} date={sample && year && month ? new Date(Date.UTC(year, month, row)).toISOString().slice(0, 10) : undefined} />
    </section>)}
    <div><Button onClick={() => setRows([...rows, Math.max(...rows) + 1])}>添加流水</Button></div>
  </>;
}

export function RsiFields({ action, records, sample, draft, items, runIds, runs }: {
  action: Action; records: Entry[]; sample: boolean; draft?: string; items: Evidence[]; runIds?: string[]; runs: ReturnType<typeof simulationRuns>;
}) {
  const [variant, setVariant] = useState('original');
  const [selection, setSelection] = useState('');
  const [manual, setManual] = useState(false);
  const rows = (type: Action) => records.filter(r => r.action === type && r.result.status !== 'blocked' &&
    (type !== 'reproduce' || !runIds || runIds.includes(r.id)));
  const ref = (type: Action, name: string, label: string, onChange?: (value: string) => void, index = 0) => {
    const entries = rows(type);
    const options = Object.fromEntries(entries.map(({ id, result, created_at }) => [id,
      `${result.variant || actions[type]} · ${statusName(result.status)} · ${created_at} · ${id}`]));
    return select(name, label, options, entries[index]?.id, onChange);
  };
  const selected = (type: Action) => rows(type).find(r => r.id === selection) ?? rows(type)[0];
  const choices = action === 'resume' ? runs.filter(r => r.resumable) : runs;
  const run = choices.find(r => r.id === selection) ?? choices[0];
  const start = () => action === 'improve' ? ref('start', 'start_id', '模拟运行') :
    select('start_id', '模拟运行', Object.fromEntries(choices.map(r => [r.id, r.label])), run?.id, setSelection);
  const compare = () => <>{ref('reproduce', 'baseline_id', '基准版本', undefined, 1)}{ref('reproduce', 'candidate_id', '候选版本')}</>;
  const sampleUse = (initial?: string) => select('sample_use', '样本用途', uses, initial);
  switch (action) {
    case 'extract': return <>
      <span>AI 候选需逐条核验。付费调用需先确认上界、额度、预留与失败结算方式。</span>
      {!sample && <>{select('method', '登记方式', { ai: 'AI 提取', manual: '人工登记' }, 'ai', m => setManual(m === 'manual'))}
        {manual && <><span>新快照将保留现有条目并追加此条，全部需要重新核验。</span>
          {select('kind', '证据类别', evidenceKinds)}{input('page', '原文页码', 'number')}{input('locator', '页内位置')}
          {input('quote', '逐字引文', 'textarea')}{input('rule', '原文含义', 'textarea')}{select('key', '关键依据', yesNo)}
          <span>仅当原文明确指定月末 UTC 窗口时填写下列信息。</span>
          <Field label="策略规则（仅限原文明示）">{attrs => <select {...attrs} className="rwb-input" name="strategy">
            <option value="">未指定</option><option value="pb_lf_60_inclusive_full">PB LF 含当期 60 月按 ≤ 计数，分位 ≥ 80% 下期减仓 20 个百分点，其余满仓</option>
          </select>}</Field>
          {input('fields', '字段（逗号分隔）', 'text', '', true)}{input('market', '市场代码', 'text', '', true)}
          {input('months', '窗口月数', 'number', '', true)}{input('end_month', '窗口末月', 'month', '', true)}
        </>}
      </>}
    </>;
    case 'verify': return <>
      <input type="hidden" name="extract_id" value={rows('extract')[0]?.id || ''} />
      {select('item_id', '待核验条目', Object.fromEntries(items.map((item, i) => [item.id, `${i + 1} · 第 ${item.page} 页 · ${item.locator} · ${item.quote.slice(0, 55)}`])), items.find(i => i.verification?.decision === 'pending')?.id)}
      {select('decision', '核验结论', { confirmed: '已确认', rejected: '不符合原文', uncertain: '存疑' })}{reason()}
    </>;
    case 'check_data': {
      const verified = rows('verify')[0];
      const rule = verified?.result.data_rule;
      return <>
        <input type="hidden" name="extract_id" value={verified?.id || ''} />
        <span>按最新人工核验的规则和每期可见时点检查。缺失期、迟到修订和未知时点分列。</span>
        {input('fields', '字段（逗号分隔）', 'text', rule?.fields.join(',') ?? (sample ? 'pb,volatility' : ''))}
        {input('end_month', '窗口末月', 'month', rule?.end_month ?? (sample ? '2024-12' : ''))}
        {input('months', '窗口月数', 'number', rule?.months ?? (sample ? 60 : ''))}
        {!sample && input('target_market', '迁移目标市场（原版留空，如 HSSCSOY）', 'text', '', true)}
        {sample && select('sample_case', '样例快照', { partial: '含缺失期', complete: '独立完整样例' }, 'partial')}
      </>;
    }
    case 'assign_review': return <><span>计算前指定有材料权限的独立账号。{sample ? '样例复核人需在本机保存过草稿。' : '复核人需独立上传同一版本的研报。'}</span>{input('reviewer_id', '复核人账号标识')}{expiry()}</>;
    case 'reproduce': {
      const migration = variant === 'migration';
      const snapshots = rows('check_data').filter(r => sample || !!r.result.target_market === migration);
      const snapshot = snapshots.find(r => r.id === selection) ?? snapshots[0];
      return <>
      {select('variant', '策略版本', variants, variant, v => { setVariant(v); setSelection(''); })}
      <div key={variant}>{select('coverage_id', '数据快照', Object.fromEntries(snapshots.map(r =>
        [r.id, `${r.result.input_market || '数据核验'} · ${statusName(r.result.status)} · ${r.created_at} · ${r.id}`])), snapshot?.id, setSelection)}</div>
      {ref('assign_review', 'assignment_id', '复核委派')}
      {migration && (sample ? input('market', '迁移市场', 'text', 'HSSCSOY') : <>
        <input type="hidden" name="market" value={snapshot?.result.target_market ?? ''} />
        <span>{snapshot ? `迁移市场 · ${snapshot.result.target_market}` : '请先在数据核验中检查迁移目标市场。'}</span>
      </>)}
      {variant === 'innovation' && input('threshold', '创新阈值（小数）', 'number', sample ? 0.9 : '')}
      {input('absolute', '绝对容差', 'number', 0)}{input('relative', '相对容差', 'number', 0)}{sampleUse()}
    </>;
    }
    case 'compare': return compare();
    case 'review': return <>{ref('reproduce', 'run_id', '受托版本', setSelection)}
      <div key={selection}>{sampleUse(selected('reproduce')?.result.sample_use)}</div>
      {input('counterexamples', '反例检查（每行一项）', 'textarea')}{select('conclusion', '独立结论', { pass: '通过', ...outcomes })}</>;
    case 'decide': return <><span>研究批准仅用于回测，模拟运行另行审批。</span>{ref('review', 'review_id', '复核意见')}
      {select('decision', '研究决定', { submit: '提交', ...outcomes, approve: '批准研究版本' })}{reason()}{input('resume', '后续条件')}</>;
    case 'backtest': return <>{ref('decide', 'decision_id', '研究决定')}
      <HistoryFields sample={sample} period={rows('reproduce')[0]?.result.periods?.at(-1)?.period} /></>;
    case 'freeze': {
      const result = selected('backtest')?.result;
      return <>{ref('backtest', 'backtest_id', '账户回测', setSelection)}
        <div className="rsi-grid" key={selection}>
          {input('account', '模拟账户', 'text', typeof result?.account === 'string' ? result.account : result?.account?.id)}
          {input('version', '批准版本编号', 'text', result?.version)}
        </div>
        {input('duration', '观察天数', 'number')}
        <fieldset><legend>必经事件（至少一项）</legend><div className="rwb-draft-actions">
          {Object.entries(eventNames).filter(([kind]) => kind !== 'end').map(([kind, label]) =>
            <label key={kind}><input type="checkbox" name="required_events" value={kind}
              defaultChecked={sample && ['signal', 'order', 'fill', 'settle'].includes(kind)} /> {label}</label>)}
        </div></fieldset>
        {input('max_order_value', '单笔委托上限', 'number', sample ? 1000 : '')}
      </>;
    }
    case 'approve': return <>{ref('freeze', 'freeze_id', '冻结条件')}{select('decision', '模拟审批', { approve: '批准模拟', reject: '拒绝' })}{expiry()}</>;
    case 'start': return <>{ref('approve', 'approval_id', '模拟批准记录')}<span>仅启动模拟，不发送真实委托。</span></>;
    case 'event': return <>{start()}{input('event_id', '事件唯一编号（重投保持不变）')}<span>{run?.restricted ? '仅能处理在途回执、结束未结运行及对账。' : '依次登记信号、委托、成交和结算。'}</span>
      <TradeFields key={run?.id} sample={sample} run={run} /></>;
    case 'reconcile': return <>{start()}{input('cash', '现金', 'number')}{input('symbol', '持仓代码（空仓可留空）', 'text', '', true)}
      {input('quantity', '数量', 'number', 0)}{input('fees', '累计费用', 'number')}{input('settlement', '待结算金额', 'number')}
      {input('pending', '在途委托编号（逗号分隔，无则留空）', 'text', '', true)}</>;
    case 'resume': return <>{start()}{run ? <input type="hidden" name="reconciliation_id" value={run.latest.id} /> : <span>恢复研究后，请先对仍在有效期内的暂停运行完成最新对账。</span>}</>;
    case 'correct': return <>{ref('check_data', 'record_id', '原数据快照')}{input('field', '修订字段')}{input('period', '所属月份', 'month')}{input('value', '更正值', 'number')}{reason()}</>;
    case 'improve': return <>{start()}{compare()}{ref('review', 'review_id', '独立复验')}{select('decision', '采用意见', { adopt: '建议采用', reject: '拒绝' })}{reason()}<span>建议不会自动更换运行版本。</span></>;
    case 'stop': case 'resume_research': return <><input type="hidden" name="draft_id" value={draft || ''} />{reason()}</>;
  }
}
