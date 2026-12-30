import type { Stage } from './rsi-navigation';

export const actions = {
  extract: '提取证据', verify: '提交核验', check_data: '检查数据', assign_review: '指定复核人',
  reproduce: '复现策略', compare: '比较版本', review: '提交独立意见', decide: '记录研究决定',
  backtest: '运行回测', freeze: '冻结模拟条件', approve: '记录模拟审批', start: '启动模拟',
  event: '登记模拟事件', reconcile: '核对账单', resume: '恢复本次模拟', correct: '追加更正', improve: '审议改进',
  stop: '停止研究与模拟', resume_research: '仅恢复研究',
};
export type Action = keyof typeof actions;
export const steps: Record<Stage, Action[]> = {
  evidence: ['extract', 'verify'], coverage: ['check_data'], reproduction: ['assign_review', 'reproduce', 'compare'],
  review: ['decide'], inbox: ['review'], backtest: ['backtest'], simulation: ['freeze', 'approve', 'start', 'event', 'reconcile', 'resume'],
  improvement: ['correct', 'improve'], controls: ['stop', 'resume_research'],
};
export type Gap = { completed: string; blocked: string; impact: string; resume: string };
export type Ratio = {
  numerator: number;
  denominator: number | null;
  unit?: string;
  pages?: number | null;
  addressed?: number;
  missing?: number[];
};
export type LocalCatalogEntry = {
  rel_path: string;
  broker: string;
  filename: string;
  size_bytes: number;
  modified_at: string;
  imported: boolean;
  root_group?: string;
};
export type LocalCatalogSummary = {
  available: boolean;
  root_label: string;
  brokers: string[];
  items: LocalCatalogEntry[];
  reason?: string;
};
export type BacktestVehicleInfo = {
  symbol: string;
  name: string;
  listed_at: string;
  bar_count: number;
  bar_start: string;
  bar_end: string;
  nav_count: number;
  lot: number;
  currency: string;
  kind?: 'etf' | 'stock' | 'fund';
};
export type CoveragePointInfo = {
  period: string;
  status: 'ready' | 'pending' | 'blocked' | string;
  reason?: string;
  value?: number | null;
  cutoff?: string;
  available_at?: string | null;
  ingested_at?: string | null;
  visible_at?: string | null;
  observed_trading_date?: string | null;
  recorded_at?: string | null;
  provenance_mode?: 'realtime_captured' | 'historical_vintage' | string;
  vintage_grade?: string;
  source_origin?: string;
  post_hoc_export_unverified?: boolean;
  post_hoc_acknowledged?: boolean;
  acknowledgement_reason?: string;
  version?: string;
};
export type DataRule = {
  market?: string;
  strategy?: string;
  fields: string[];
  months: number;
  end_month: string;
  frequency?: string;
  decision?: string;
};
export type Evidence = {
  id: string; page: number; locator: string; quote: string; kind: string; key: boolean; rule: string;
  offset?: number; data_rule?: DataRule; inputs?: string; dependencies?: string; method?: string;
  verification: { decision: string; reason?: string; actor?: string; at?: string };
};
export type Entry = {
  question?: string; as_of?: string;
  id: string; action: Action; current?: boolean; mode: string; created_at: string; actor: string; inputs: string[];
  result: {
    status: string; gaps: Gap[]; items?: Evidence[]; coverage?: Ratio; key_verification?: Ratio;
    data_rule?: { fields: string[]; months: number; end_month: string };
    fields?: {
      field: string; expected: number; available: number; missing: number;
      available_frequencies?: string[]; missing_reasons?: Record<string, number>; points?: CoveragePointInfo[];
    }[];
    start_month?: string; end_month?: string; as_of?: string;
    source_market?: string; target_market?: string | null; input_market?: string; sample_market_proxy?: boolean;
    parameters?: Record<string, unknown>; tolerance?: { absolute?: number; relative?: number };
    run_ids?: string[]; first_difference?: string | Record<string, unknown> | null; reason?: string;
    parameter_differences?: { run_id: string; changes: Record<string, [unknown, unknown]> }[];
    impact?: { period: string; run_id: string; fields: string[]; values: Record<string, [unknown, unknown]>; action_changed?: boolean }[];
    versions?: {
      variant: string; input_market?: string; sample_market_proxy?: boolean; sample_use?: string;
      parameters?: Record<string, unknown>; tolerance?: { absolute?: number; relative?: number }; coverage_id?: string;
    }[];
    effectiveness?: string; decision?: string; activated?: boolean; requires_revalidation?: boolean;
    start_id?: string; pending?: string[]; reconciled?: boolean; expires_at?: string; invalidated?: boolean;
    started_at?: string; duration?: number; missing_periods?: string[]; missing_days?: number;
    signal?: { id: string; observation_month?: string; period: string; target: number; used: boolean };
    variant?: string; sample_use?: string;
    periods?: {
      period: string; window_start?: string; cutoff?: string; version?: string;
      pb?: number | null; rank?: number | null; percentile?: number | null; triggered?: boolean; target?: number | null; effective?: string;
    }[];
    account?: { id: string; cash?: number | null; nav?: number | null } | string | null;
    version?: string; run_id?: string;
    vehicle?: { symbol: string; kind?: string; listed_at?: string; lot?: number; currency?: string; name?: string; nav?: number | null } | null;
    theory?: Record<string, unknown> | null; ledger?: Record<string, unknown> | null;
    differences?: Record<string, unknown> | null; entries?: Record<string, unknown>[]; curve?: Record<string, unknown>[];
    state?: string;
  };
};
export type Snapshot = { superseded?: string[]; isolated_count?: number; mode: string; controls?: Pause; revision: number; draft_id: string; records: Entry[]; allowed_actions: Action[]; gaps: Gap[]; run_ids?: string[] };
export function usableEntries(view: Snapshot) {
  const superseded = new Set(view.superseded);
  return view.records.filter(r => r.current !== false && !superseded.has(r.id)).reverse();
}
export function simulationRuns(view: Snapshot) {
  const superseded = new Set(view.superseded);
  const stop = view.controls;
  const runs = new Map<string, { latest: Entry; stopped: boolean }>();
  for (const row of view.records) {
    if (row.current === false) continue;
    const id = row.action === 'start' ? row.id : row.result.start_id;
    if (!id || !['start', 'resume', 'event', 'reconcile'].includes(row.action)) continue;
    const previous = runs.get(id);
    if (!previous && row.action !== 'start') continue;
    const restarted = ['start', 'resume'].includes(row.action) && row.result.status === 'complete' &&
      row.result.state === 'running' && !!stop?.stop_at && row.created_at > stop.stop_at;
    runs.set(id, { latest: row, stopped: !restarted && (previous?.stopped ?? !!stop?.simulation_paused) });
  }
  return Array.from(runs, ([id, { latest, stopped }]) => {
    const result = latest.result;
    const invalid = superseded.has(id) || result.invalidated || Date.parse(result.expires_at ?? '') <= Date.now();
    const ended = result.state === 'ended';
    const paused = stopped || stop?.research_paused || result.state !== 'running';
    const resumable = !invalid && !ended && paused && !stop?.research_paused && latest.action === 'reconcile' &&
      result.reconciled && (!stop?.stop_at || latest.created_at > stop.stop_at);
    const label = `${result.account} · ${ended ? '已结束' : paused ? '暂停' : '运行中'}${invalid ? ' · 已失效' : ''} · 在途 ${result.pending?.length ?? 0} · ${result.reconciled ? '已对账' : '待对账'} · ${id}`;
    return { id, label, latest, ended, resumable, restricted: invalid || paused };
  }).reverse();
}
export type Pause = { stop_at?: string; research_paused: boolean; simulation_paused: boolean; reason: string };
type Cost = {
  reserved: number; charged: number; status: string; upper_bound: number; failure_charge: number; limit: number;
};
export type Controls = {
  budget?: { reserved: number; charged: number; entries: Record<string, Cost> };
  revision: number; global: Pause; projects: Record<string, Pause>
};
export type Assignment = { assignment_id: string; draft_id: string; expires_at: string; mode: string };
export const modeName = (mode: string) => mode === 'sample' ? '隔离样例' : mode === 'real' ? '真实材料' : '性质未知';
export const statusName = (status: string) => ({ complete: '已完成', partial: '部分完成', blocked: '已阻塞' }[status] ?? status);

function serializeEvidenceItem(item: Evidence): Record<string, unknown> {
  const out: Record<string, unknown> = {
    kind: item.kind,
    page: item.page,
    locator: item.locator,
    quote: item.quote,
    rule: item.rule,
    key: item.key,
  };
  if (typeof item.inputs === 'string') out.inputs = item.inputs;
  if (typeof item.dependencies === 'string') out.dependencies = item.dependencies;
  if (typeof item.method === 'string') out.method = item.method;
  if (item.data_rule && typeof item.data_rule === 'object') {
    const rule: Record<string, unknown> = {
      fields: item.data_rule.fields,
      months: item.data_rule.months,
      end_month: item.data_rule.end_month,
      frequency: item.data_rule.frequency || 'monthly',
      decision: item.data_rule.decision || 'month_end_utc',
    };
    if (item.data_rule.market) rule.market = item.data_rule.market;
    if (item.data_rule.strategy) rule.strategy = item.data_rule.strategy;
    out.data_rule = rule;
  }
  return out;
}

export function payloadFor(action: Action, data: FormData, items: Evidence[]): object {
  const value = (key: string) => String(data.get(key) ?? '').trim();
  const list = (key: string) => value(key).split(/[,，\n]/).map(s => s.trim()).filter(Boolean);
  const numeric = (key: string) => Number(value(key));
  const date = () => new Date(value('expires_at')).toISOString();
  const decision = value('decision'), reason = value('reason'), start_id = value('start_id');
  const sample_use = value('sample_use'), extract_id = value('extract_id');
  const trade = (prefix: string) => {
    const row: Record<string, string | boolean | number> = {};
    for (const field of ['kind', 'order_id', 'signal_id', 'date', 'trading_day', 'suspended', 'price', 'quantity', 'fx', 'fee', 'tax', 'slippage', 'per_share', 'index_return']) {
      const v = value(prefix + field);
      if (v) row[field] = ['kind', 'order_id', 'signal_id', 'date'].includes(field) ? v : ['trading_day', 'suspended'].includes(field) ? v === 'yes' : Number(v);
    }
    return row;
  };
  switch (action) {
    case 'extract': {
      if (value('method') !== 'manual') {
        const startPage = value('start_page');
        const endPage = value('end_page');
        if (startPage && endPage) return { page_range: [Number(startPage), Number(endPage)] };
        return {};
      }
      const op = value('manual_op') || 'add';
      const targetId = value('target_id');
      if (op === 'delete' && targetId) {
        return {
          items: items.filter(item => item.id !== targetId).map(serializeEvidenceItem),
        };
      }
      const draftItem: Record<string, unknown> = {
        kind: value('kind'),
        page: numeric('page'),
        locator: value('locator'),
        quote: value('quote'),
        rule: value('rule'),
        key: value('key') === 'yes',
      };
      if (value('fields')) {
        const rule: Record<string, unknown> = {
          fields: list('fields'),
          months: numeric('months'),
          end_month: value('end_month'),
          frequency: 'monthly',
          decision: 'month_end_utc',
        };
        if (value('market')) rule.market = value('market');
        if (value('strategy')) rule.strategy = value('strategy');
        draftItem.data_rule = rule;
      }
      if (op === 'edit' && targetId) {
        let replaced = false;
        const nextItems = items.map(item => {
          if (item.id !== targetId) return serializeEvidenceItem(item);
          replaced = true;
          const preserved: Record<string, unknown> = {};
          if (typeof item.inputs === 'string') preserved.inputs = item.inputs;
          if (typeof item.dependencies === 'string') preserved.dependencies = item.dependencies;
          if (typeof item.method === 'string') preserved.method = item.method;
          return { ...preserved, ...draftItem };
        });
        return { items: replaced ? nextItems : [...nextItems, draftItem] };
      }
      return {
        items: [...items.map(serializeEvidenceItem), draftItem],
      };
    }
    case 'verify': return { extract_id, item_id: value('item_id'), decision, reason };
    case 'check_data': return { extract_id, fields: list('fields'), months: numeric('months'), end_month: value('end_month'), target_market: value('target_market') || undefined, sample_case: value('sample_case') || undefined };
    case 'assign_review': return { reviewer_id: value('reviewer_id'), expires_at: date() };
    case 'reproduce': {
      const variant = value('variant');
      const parameters = variant === 'original' ? {} : variant === 'migration' ? { market: value('market') } : { threshold: numeric('threshold') };
      return {
        coverage_id: value('coverage_id'), assignment_id: value('assignment_id'), variant, parameters, sample_use,
        tolerance: { absolute: numeric('absolute'), relative: numeric('relative') }
      };
    }
    case 'compare': return { run_ids: [value('baseline_id'), value('candidate_id')] };
    case 'review': return { run_id: value('run_id'), counterexamples: value('counterexamples').split(/\n/).map(s => s.trim()).filter(Boolean), conclusion: value('conclusion'), sample_use };
    case 'decide': return { review_id: value('review_id'), decision, reason, resume: value('resume') };
    case 'backtest': return {
      decision_id: value('decision_id'), vehicle: {
        symbol: value('symbol'), kind: value('kind'), listed_at: value('listed_at'),
        eligible: value('eligible') === 'yes', lot: numeric('lot'), currency: value('currency')
      },
      account: { id: value('account'), cash: numeric('cash') }, events: data.getAll('row').map(row => trade(`${row}.`)),
    };
    case 'freeze': return {
      backtest_id: value('backtest_id'), account: value('account'), version: value('version'), duration: numeric('duration'),
      required_events: data.getAll('required_events'), limits: { max_order_value: numeric('max_order_value') }
    };
    case 'approve': return { freeze_id: value('freeze_id'), decision, expires_at: date() };
    case 'start': return { approval_id: value('approval_id') };
    case 'event': return { start_id, event_id: value('event_id'), event: trade('') };
    case 'reconcile': return {
      start_id, statement: {
        cash: numeric('cash'), fees: numeric('fees'), settlement: numeric('settlement'),
        positions: value('symbol') ? { [value('symbol')]: numeric('quantity') } : {}, pending: list('pending')
      }
    };
    case 'resume': return { start_id, reconciliation_id: value('reconciliation_id') };
    case 'correct': return { record_id: value('record_id'), changes: { field: value('field'), period: value('period'), value: numeric('value') }, reason };
    case 'improve': return { start_id, baseline_id: value('baseline_id'), candidate_id: value('candidate_id'), review_id: value('review_id'), decision, reason };
    case 'stop': case 'resume_research': return { scope: value('draft_id') ? 'project' : 'global', draft_id: value('draft_id') || undefined, reason };
  }
}
