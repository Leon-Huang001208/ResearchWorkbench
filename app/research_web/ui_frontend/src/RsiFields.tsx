import { useState } from 'react';
import { Button, Field } from './components';
import {
  GF_FIVE_DIMENSIONS,
  RSI_STRATEGY_TEMPLATES,
  TECH_INDICATOR_OPTIONS,
  TECH_SIGNAL_MODE_OPTIONS,
  actions,
  isStrategyTemplateId,
  statusName,
  type Action,
  type Entry,
  type Evidence,
  type StrategyParams,
  type StrategyTemplateId,
  type TechIndicatorId,
  type simulationRuns,
} from './rsi-model';

function input(name: string, label: string, type = 'text', initial?: string | number, optional = false) {
  const inputClass = type === 'number' ? 'rwb-input rsi-m2-num' : 'rwb-input';
  return <Field required={!optional} label={label}>{attrs => type === 'textarea'
    ? <textarea {...attrs} className="rwb-input" name={name} rows={3} required={!optional} defaultValue={initial} />
    : <input {...attrs} className={inputClass} name={name} required={!optional} type={type} step={type === 'number' ? 'any' : undefined} defaultValue={initial} />}</Field>;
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
const templateList = Object.values(RSI_STRATEGY_TEMPLATES);

const allGfDimensionIds = GF_FIVE_DIMENSIONS.map(d => d.id);

function optionalParamNumber(params: StrategyParams | undefined, key: keyof StrategyParams): number | undefined {
  const raw = params?.[key];
  return typeof raw === 'number' && Number.isFinite(raw) ? raw : undefined;
}

function resolveInitialDimensions(params: StrategyParams | undefined): string[] {
  const raw = params?.enabled_dimensions;
  if (Array.isArray(raw) && raw.length > 0) {
    const valid = raw.filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
    if (valid.length > 0) return Array.from(new Set(valid));
  }
  return [...allGfDimensionIds];
}

function GfFiveDimParamsFields({
  defaults,
  mode,
  prefill,
}: {
  defaults?: StrategyParams;
  mode: 'data_rule' | 'innovation';
  prefill?: { window: number; threshold: number } | null;
}) {
  const [selectedDims, setSelectedDims] = useState<string[]>(() => resolveInitialDimensions(defaults));
  const [dimsModified, setDimsModified] = useState(false);
  const suffix = mode === 'innovation' ? '（创新覆盖，可选）' : '（可选）';
  const toggleDimension = (dimId: string) => {
    setDimsModified(true);
    setSelectedDims(prev => (prev.includes(dimId) ? prev.filter(id => id !== dimId) : [...prev, dimId]));
  };

  return <div className="rsi-template-params" data-rsi-template-params="gf_five_dim_dividend">
    <span className="rsi-template-params-head">
      广发五维度红利择时参数 · 留空使用模板默认（分位阈值 0.8 / 滚动窗口 60 月 / MFI 超卖 20）
    </span>
    <div className="rsi-grid">
      <Field label={`分位阈值${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="pct_threshold"
        type="number"
        min={0}
        max={1}
        step="any"
        placeholder="0.8"
        defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'pct_threshold') : prefill?.threshold}
      />}</Field>
      <Field label={`滚动窗口（月）${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="window_months"
        type="number"
        min={1}
        step={1}
        placeholder="60"
        defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'window_months') : prefill?.window}
      />}</Field>
      <Field label={`MFI 超卖阈值${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="mfi_oversold"
        type="number"
        min={0}
        max={100}
        step="any"
        placeholder="20"
        defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'mfi_oversold') : undefined}
      />}</Field>
    </div>
    <fieldset className="rsi-dim-fieldset" data-rsi-enabled-dimensions="">
      <legend className="rsi-template-params-head">
        {mode === 'innovation' ? '启用维度（创新覆盖，可选）' : '启用维度（可选，默认五维度全选）'}
      </legend>
      <div className="rsi-dim-chip-group">
        {GF_FIVE_DIMENSIONS.map(dim => {
          const checked = selectedDims.includes(dim.id);
          return <label
            key={dim.id}
            className="rsi-dim-chip"
            data-rsi-dim-option={dim.id}
            data-selected={checked ? 'true' : undefined}
            data-tooltip={`${dim.label}（${dim.id}）· ${dim.hint}`}
          >
            <input
              type="checkbox"
              className="rsi-dim-chip-input"
              name={mode === 'data_rule' || dimsModified ? 'enabled_dimensions' : undefined}
              value={dim.id}
              checked={checked}
              onChange={() => toggleDimension(dim.id)}
            />
            <span>{dim.label}</span>
          </label>;
        })}
      </div>
      {selectedDims.length === 0 && <span className="rwb-muted-sm">至少启用 1 个维度，留空时将按默认五维度执行。</span>}
    </fieldset>
  </div>;
}

function resolveInitialTechIndicator(params: StrategyParams | undefined): TechIndicatorId {
  const raw = params?.indicator;
  if (typeof raw === 'string' && TECH_INDICATOR_OPTIONS.some(opt => opt.id === raw)) {
    return raw as TechIndicatorId;
  }
  return 'mfi_14';
}

function TechIndicatorParamsFields({
  defaults,
  mode,
  prefill,
}: {
  defaults?: StrategyParams;
  mode: 'data_rule' | 'innovation';
  prefill?: { window: number; threshold: number } | null;
}) {
  const [indicator, setIndicator] = useState<TechIndicatorId>(() => resolveInitialTechIndicator(defaults));
  const selectedMeta = TECH_INDICATOR_OPTIONS.find(opt => opt.id === indicator) ?? TECH_INDICATOR_OPTIONS[0];
  const suffix = mode === 'innovation' ? '（创新覆盖，可选）' : '（可选）';
  const initialSignalMode = typeof defaults?.signal_mode === 'string' ? defaults.signal_mode : '';

  return <div className="rsi-template-params" data-rsi-template-params="technical_indicator_timing">
    <span className="rsi-template-params-head">
      {mode === 'innovation'
        ? `经典技术指标择时参数 · 当前参考指标 ${selectedMeta.label}（创新版每次仅改一项：下阈值 / 上阈值 / 中性仓位 / 看空仓位）`
        : `经典技术指标择时参数 · ${selectedMeta.hint}`}
    </span>
    {mode === 'data_rule' && <div className="rsi-grid">
      <Field label="技术指标">{attrs => <select
        {...attrs}
        className="rwb-input"
        name="indicator"
        data-rsi-tech-indicator=""
        value={indicator}
        onChange={e => {
          const next = e.currentTarget.value;
          if (TECH_INDICATOR_OPTIONS.some(opt => opt.id === next)) {
            setIndicator(next as TechIndicatorId);
          }
        }}
      >
        {TECH_INDICATOR_OPTIONS.map(opt => <option key={opt.id} value={opt.id}>{opt.label}</option>)}
      </select>}</Field>
      <Field label="信号模式（可选）">{attrs => <select
        {...attrs}
        className="rwb-input"
        name="signal_mode"
        data-rsi-tech-signal-mode=""
        defaultValue={initialSignalMode}
      >
        <option value="">默认按指标匹配（{selectedMeta.defaultMode}）</option>
        {TECH_SIGNAL_MODE_OPTIONS.map(opt => <option key={opt.id} value={opt.id}>{opt.label}</option>)}
      </select>}</Field>
    </div>}
    <div className="rsi-grid">
      <Field label={`下阈值 lower_threshold${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="lower_threshold"
        type="number"
        step="any"
        placeholder={String(selectedMeta.defaultLower)}
        defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'lower_threshold') : undefined}
      />}</Field>
      <Field label={`上阈值 upper_threshold${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="upper_threshold"
        type="number"
        step="any"
        placeholder={String(selectedMeta.defaultUpper)}
        defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'upper_threshold') : prefill?.threshold}
      />}</Field>
      {mode === 'data_rule' && <Field label={`看多仓位 bullish_weight${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="bullish_weight"
        type="number"
        min={0}
        max={1}
        step="any"
        placeholder="1"
        defaultValue={optionalParamNumber(defaults, 'bullish_weight')}
      />}</Field>}
      <Field label={`中性仓位 neutral_weight${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="neutral_weight"
        type="number"
        min={0}
        max={1}
        step="any"
        placeholder={String(selectedMeta.defaultNeutralWeight)}
        defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'neutral_weight') : undefined}
      />}</Field>
      <Field label={`看空仓位 bearish_weight${suffix}`}>{attrs => <input
        {...attrs}
        className="rwb-input rsi-m2-num"
        name="bearish_weight"
        type="number"
        min={0}
        max={1}
        step="any"
        placeholder="0"
        defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'bearish_weight') : undefined}
      />}</Field>
    </div>
  </div>;
}

function StrategyTemplateParamsFields({
  template,
  defaults,
  mode,
  prefill,
}: {
  template: string;
  defaults?: StrategyParams;
  mode: 'data_rule' | 'innovation';
  prefill?: { window: number; threshold: number } | null;
}) {
  if (template === 'pb_lf_60_inclusive_full' && mode === 'data_rule') {
    return <div className="rsi-template-params" data-rsi-template-params="pb_lf_60_inclusive_full">
      <span className="rsi-template-params-head">PB 分位择时参数 · 留空使用默认减仓 0.2（单独模块空仓可填 1）</span>
      <div className="rsi-grid">
        <Field label="减仓幅度（可选，0–1）">{attrs => <input
          {...attrs}
          className="rwb-input rsi-m2-num"
          name="reduction"
          type="number"
          min={0}
          max={1}
          step="any"
          placeholder="0.2"
          defaultValue={optionalParamNumber(defaults, 'reduction')}
        />}</Field>
      </div>
    </div>;
  }
  if (template === 'composite_score_timing') {
    const suffix = mode === 'innovation' ? '（创新覆盖，可选）' : '（可选）';
    return <div className="rsi-template-params" data-rsi-template-params="composite_score_timing">
      <span className="rsi-template-params-head">多因子综合择时参数 · 留空使用模板默认（看多 0.5 / 看空 -0.5 / 中性仓位 0.5）</span>
      <div className="rsi-grid">
        {input('bullish_threshold', `看多阈值${suffix}`, 'number', mode === 'data_rule' ? optionalParamNumber(defaults, 'bullish_threshold') : prefill?.threshold, true)}
        {input('bearish_threshold', `看空阈值${suffix}`, 'number', mode === 'data_rule' ? optionalParamNumber(defaults, 'bearish_threshold') : undefined, true)}
        {input('neutral_weight', `中性仓位${suffix}`, 'number', mode === 'data_rule' ? optionalParamNumber(defaults, 'neutral_weight') : undefined, true)}
      </div>
    </div>;
  }
  if (template === 'sector_rotation_top_k') {
    const suffix = mode === 'innovation' ? '（创新覆盖，可选）' : '（可选）';
    return <div className="rsi-template-params" data-rsi-template-params="sector_rotation_top_k">
      <span className="rsi-template-params-head">行业轮动 Top-K 参数 · 留空使用模板默认（Top-5，不设得分下限）</span>
      <div className="rsi-grid">
        <Field label={`持仓行业数 Top-K${suffix}`}>{attrs => <input
          {...attrs}
          className="rwb-input rsi-m2-num"
          name="top_k"
          type="number"
          min={1}
          step={1}
          defaultValue={mode === 'data_rule' ? optionalParamNumber(defaults, 'top_k') : undefined}
        />}</Field>
        {input('min_score', `最低入选得分${suffix}`, 'number', mode === 'data_rule' ? optionalParamNumber(defaults, 'min_score') : undefined, true)}
      </div>
    </div>;
  }
  if (template === 'gf_five_dim_dividend') {
    return <GfFiveDimParamsFields defaults={defaults} mode={mode} prefill={prefill} />;
  }
  if (template === 'technical_indicator_timing') {
    return <TechIndicatorParamsFields defaults={defaults} mode={mode} prefill={prefill} />;
  }
  return null;
}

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
    {kind === 'mark' && historical && amount('index_return', '指数收益率（小数，中间估值行可留空）', 0.08, true)}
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

export function RsiFields({ action, records, sample, draft, items, runIds, runs, sensitivityPrefill }: {
  action: Action; records: Entry[]; sample: boolean; draft?: string; items: Evidence[]; runIds?: string[]; runs: ReturnType<typeof simulationRuns>;
  sensitivityPrefill?: { window: number; threshold: number } | null;
}) {
  const [variant, setVariant] = useState(sensitivityPrefill ? 'innovation' : 'original');
  const [selection, setSelection] = useState('');
  const [manual, setManual] = useState(false);
  const [manualOp, setManualOp] = useState<'add' | 'edit' | 'delete'>('add');
  const [targetId, setTargetId] = useState('');
  const [manualStrategy, setManualStrategy] = useState<string>('');
  const [reproTemplate, setReproTemplate] = useState<StrategyTemplateId | ''>('');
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
    case 'extract': {
      const targetIndex = items.findIndex(item => item.id === targetId);
      const targetItem = targetIndex >= 0 ? items[targetIndex] : undefined;
      const effectiveOp = targetItem ? manualOp : 'add';
      const activeRule = effectiveOp === 'edit' ? targetItem?.data_rule : undefined;
      const activeStrategy = manualStrategy;
      const activeStrategyMeta = isStrategyTemplateId(activeStrategy) ? RSI_STRATEGY_TEMPLATES[activeStrategy] : null;
      const resetManualAdd = () => { setManualOp('add'); setTargetId(''); setManualStrategy(''); };
      return <>
        <span>AI 候选需逐条核验。付费调用需先确认上界、额度、预留与失败结算方式。</span>
        {!sample && <>{select('method', '登记方式', { ai: 'AI 提取', manual: '人工登记' }, manual ? 'manual' : 'ai', m => {
          setManual(m === 'manual');
          if (m !== 'manual') resetManualAdd();
        })}
          {!manual && <div className="rsi-grid">
            {input('start_page', '起始页码（超大 PDF 分段可选）', 'number', '', true)}
            {input('end_page', '结束页码（超大 PDF 分段可选）', 'number', '', true)}
            <Field label="每段页数（1–6，可选）" description="长研报自动分段（默认每 4 页一段）">{attrs => <input
              {...attrs}
              className="rwb-input rsi-m2-num"
              name="chunk_pages"
              data-rsi-chunk-pages=""
              type="number"
              min={1}
              max={6}
              step={1}
              defaultValue={4}
            />}</Field>
          </div>}
          {manual && <>
            <input type="hidden" name="manual_op" value={effectiveOp} />
            <input type="hidden" name="target_id" value={effectiveOp === 'add' ? '' : targetId} />
            {items.length > 0 && <div className="rsi-manual-list" data-rsi-manual-list="">
              <div className="rwb-draft-row">
                <strong>已登记引文 · {items.length} 条</strong>
                {effectiveOp !== 'add' && <Button size="sm" variant="ghost" data-rsi-manual-add="" onClick={resetManualAdd}>新增条目</Button>}
              </div>
              {items.map((item, idx) => <div key={item.id} className="rsi-manual-item" data-rsi-manual-item={item.id}>
                <div className="rwb-draft-copy">
                  <strong>
                    {idx + 1} · 第 {item.page} 页 · {item.locator}
                    {item.offset === -1 && <span className="rsi-mismatch-tag"> · 引文未命中</span>}
                  </strong>
                  <span className="rsi-manual-quote">{item.quote.slice(0, 80)}</span>
                </div>
                <div className="rwb-draft-actions">
                  <Button size="sm" variant="secondary" data-rsi-manual-edit={item.id} onClick={() => { setManualOp('edit'); setTargetId(item.id); setManualStrategy(item.data_rule?.strategy ?? ''); }}>编辑</Button>
                  <Button size="sm" variant="danger" data-rsi-manual-delete={item.id} disabled={items.length <= 1} onClick={() => { setManualOp('delete'); setTargetId(item.id); }}>删除</Button>
                </div>
              </div>)}
              {items.length <= 1 && <span className="rwb-muted-sm">仅剩 1 条引文时不可删除，可直接编辑修正。</span>}
            </div>}
            {effectiveOp === 'delete' && targetItem ? <div className="rwb-draft-material" data-rsi-manual-delete-confirm={targetItem.id}>
              <strong>将删除第 {targetIndex + 1} 条引文（第 {targetItem.page} 页 · {targetItem.locator}）</strong>
              <span>{targetItem.quote.slice(0, 120)}</span>
              <div className="rwb-draft-actions">
                <span>点击下方提交按钮后生效，剩余 {items.length - 1} 条需重新核验。</span>
                <Button size="sm" variant="ghost" data-rsi-manual-cancel="" onClick={resetManualAdd}>取消</Button>
              </div>
            </div> : <div key={`${effectiveOp}-${targetItem?.id ?? 'new'}`} className="rsi-manual-editor">
              <div className="rwb-draft-row">
                <span>{effectiveOp === 'edit' && targetItem
                  ? `正在编辑第 ${targetIndex + 1} 条（提交后将替换该条，全部条目需重新核验）。`
                  : '新快照将保留现有条目并追加此条，全部需要重新核验。'}</span>
                {effectiveOp === 'edit' && <Button size="sm" variant="ghost" data-rsi-manual-cancel="" onClick={resetManualAdd}>取消</Button>}
              </div>
              {select('kind', '证据类别', evidenceKinds, effectiveOp === 'edit' ? targetItem?.kind ?? '' : '')}
              {input('page', '原文页码', 'number', effectiveOp === 'edit' ? targetItem?.page : undefined)}
              {input('locator', '页内位置', 'text', effectiveOp === 'edit' ? targetItem?.locator : undefined)}
              {input('quote', '逐字引文', 'textarea', effectiveOp === 'edit' ? targetItem?.quote : undefined)}
              {input('rule', '原文含义', 'textarea', effectiveOp === 'edit' ? targetItem?.rule : undefined)}
              {select('key', '关键依据', yesNo, effectiveOp === 'edit' ? (targetItem?.key ? 'yes' : 'no') : '')}
              <span>仅当原文明确指定月末 UTC 窗口时填写下列信息。</span>
              <Field label="策略规则（仅限原文明示）">{attrs => <select
                {...attrs}
                className="rwb-input"
                name="strategy"
                data-rsi-strategy-select="data_rule"
                value={activeStrategy}
                onChange={e => setManualStrategy(e.currentTarget.value)}
              >
                <option value="">未指定</option>
                {templateList.map(tpl => <option key={tpl.id} value={tpl.id}>{tpl.label} — {tpl.description}</option>)}
              </select>}</Field>
              {activeStrategyMeta && <span className="rsi-m2-subtitle">字段提示：{activeStrategyMeta.requiredFieldsHint}</span>}
              <StrategyTemplateParamsFields
                key={`rule-${activeStrategy}-${targetItem?.id ?? 'new'}`}
                template={activeStrategy}
                defaults={activeRule?.strategy_params}
                mode="data_rule"
              />
              {input('fields', '字段（逗号分隔）', 'text', activeRule?.fields?.join(',') ?? '', true)}
              {input('market', '市场代码', 'text', activeRule?.market ?? '', true)}
              {input('months', '窗口月数', 'number', activeRule?.months ?? '', true)}
              {input('end_month', '窗口末月', 'month', activeRule?.end_month ?? '', true)}
            </div>}
          </>}
        </>}
      </>;
    }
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
      const snapshotStrategy = snapshot?.result.data_rule?.strategy;
      const effectiveTemplate: StrategyTemplateId = reproTemplate
        || (isStrategyTemplateId(snapshotStrategy) ? snapshotStrategy : 'pb_lf_60_inclusive_full');
      const effectiveTemplateMeta = RSI_STRATEGY_TEMPLATES[effectiveTemplate];
      return <>
      {select('variant', '策略版本', variants, variant, v => { setVariant(v); setSelection(''); })}
      <Field label="策略模板" required>{attrs => <select
        {...attrs}
        className="rwb-input"
        required
        name="strategy_template"
        data-rsi-strategy-select="reproduce"
        value={effectiveTemplate}
        onChange={e => {
          const next = e.currentTarget.value;
          setReproTemplate(isStrategyTemplateId(next) ? next : 'pb_lf_60_inclusive_full');
        }}
      >
        {templateList.map(tpl => <option key={tpl.id} value={tpl.id}>{tpl.label}</option>)}
      </select>}</Field>
      <span className="rsi-m2-subtitle">
        {effectiveTemplateMeta.label} · 字段提示：{effectiveTemplateMeta.requiredFieldsHint}
        {variant !== 'innovation' && effectiveTemplate !== 'pb_lf_60_inclusive_full' ? ' · 切换至「创新」可覆盖模板参数。' : ''}
      </span>
      <div key={variant}>{select('coverage_id', '数据快照', Object.fromEntries(snapshots.map(r =>
        [r.id, `${r.result.input_market || '数据核验'} · ${statusName(r.result.status)} · ${r.created_at} · ${r.id}`])), snapshot?.id, setSelection)}</div>
      {ref('assign_review', 'assignment_id', '复核委派')}
      {migration && (sample ? input('market', '迁移市场', 'text', 'HSSCSOY') : <>
        <input type="hidden" name="market" value={snapshot?.result.target_market ?? ''} />
        <span>{snapshot ? `迁移市场 · ${snapshot.result.target_market}` : '请先在数据核验中检查迁移目标市场。'}</span>
      </>)}
      {variant === 'innovation' && effectiveTemplate === 'pb_lf_60_inclusive_full' && <div className="rsi-grid">
        {input('threshold', '创新阈值（小数）', 'number', sensitivityPrefill?.threshold ?? (sample ? 0.9 : ''), true)}
        <Field label="创新减仓幅度（可选，0–1，每次仅改一项）">{attrs => <input
          {...attrs}
          className="rwb-input rsi-m2-num"
          name="reduction"
          type="number"
          min={0}
          max={1}
          step="any"
          placeholder="0.2"
        />}</Field>
      </div>}
      {variant === 'innovation' && effectiveTemplate !== 'pb_lf_60_inclusive_full' && <StrategyTemplateParamsFields
        key={`repro-${effectiveTemplate}-${sensitivityPrefill ? `${sensitivityPrefill.window}-${sensitivityPrefill.threshold}` : 'base'}`}
        template={effectiveTemplate}
        defaults={snapshot?.result.data_rule?.strategy_params}
        mode="innovation"
        prefill={sensitivityPrefill}
      />}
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
