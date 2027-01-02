import { Fragment, Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Button, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi-wave11-forecast.css';

export type ForecastMetric =
  | 'revenue'
  | 'net_profit'
  | 'gross_margin'
  | 'order_backlog'
  | 'operating_cashflow'
  | 'target_price'
  | 'pe_multiple'
  | 'dividend_yield'
  | 'custom';

export type ForecastAttribution =
  | 'thesis_confirmed'
  | 'assumption_miss'
  | 'timing_delay'
  | 'macro_shock'
  | 'data_revision'
  | 'execution_slippage';

export type ForecastConfidence = 'low' | 'medium' | 'high';
export type ForecastFilterStatus = 'all' | 'open' | 'settled';

export interface ForecastAssumptions {
  order_acceptance_delay_days?: number | null;
  working_capital_note?: string;
  supply_chain_note?: string;
  catalyst?: string;
  invalidation_condition?: string;
  [key: string]: unknown;
}

export interface ForecastSettlement {
  id: string;
  forecast_id: string;
  actual_value: number;
  observed_at: string;
  attribution: ForecastAttribution | string;
  settlement_note: string;
  abs_error: number;
  pct_error: number | null;
  in_scenario_band: boolean | null;
  direction_hit: boolean | null;
  settled_at: string;
}

export interface ForecastItem {
  id: string;
  owner: string;
  draft_id: string | null;
  symbol: string;
  entity_name: string;
  metric: ForecastMetric | string;
  unit: string;
  horizon_date: string;
  base_value: number;
  bull_value: number | null;
  bear_value: number | null;
  baseline_value: number | null;
  thesis: string;
  assumptions: ForecastAssumptions;
  evidence_refs: string[];
  confidence: ForecastConfidence | string;
  status: 'open' | 'settled';
  overdue?: boolean;
  created_at: string;
  settlement: ForecastSettlement | null;
}

export interface ForecastSummary {
  total: number;
  open_count: number;
  settled_count: number;
  overdue_count: number;
  direction_hit_rate: number | null;
  mean_abs_pct_error: number | null;
  band_hit_rate: number | null;
  attribution_counts: Record<string, number>;
}

export interface ForecastListResponse {
  items: ForecastItem[];
  summary: ForecastSummary;
}

export interface RsiForecastLedgerPanelProps {
  draftId?: string;
  defaultSymbol?: string;
  accountId?: string;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export interface ForecastDraftFormState {
  symbol: string;
  entity_name: string;
  metric: ForecastMetric;
  unit: string;
  horizon_date: string;
  base_value: string;
  bull_value: string;
  bear_value: string;
  baseline_value: string;
  confidence: ForecastConfidence;
  order_acceptance_delay_days: string;
  working_capital_note: string;
  supply_chain_note: string;
  catalyst: string;
  invalidation_condition: string;
  thesis: string;
  evidence_refs: string;
}

export interface ForecastSettleFormState {
  actual_value: string;
  observed_at: string;
  attribution: ForecastAttribution;
  settlement_note: string;
}

export const FORECASTS_API_BASE = '/api/research-drafts/rsi/forecasts';

export const METRIC_OPTIONS: ReadonlyArray<{
  value: ForecastMetric;
  label: string;
  defaultUnit: string;
}> = [
  { value: 'revenue', label: '营业收入', defaultUnit: '亿元' },
  { value: 'net_profit', label: '归母净利润', defaultUnit: '亿元' },
  { value: 'gross_margin', label: '毛利率', defaultUnit: '%' },
  { value: 'order_backlog', label: '在手订单', defaultUnit: '亿元' },
  { value: 'operating_cashflow', label: '经营现金流', defaultUnit: '亿元' },
  { value: 'target_price', label: '目标价', defaultUnit: '元' },
  { value: 'pe_multiple', label: '目标 PE', defaultUnit: 'x' },
  { value: 'dividend_yield', label: '股息率', defaultUnit: '%' },
  { value: 'custom', label: '自定义指标', defaultUnit: '' },
];

export const ATTRIBUTION_OPTIONS: ReadonlyArray<{
  value: ForecastAttribution;
  label: string;
}> = [
  { value: 'thesis_confirmed', label: '逻辑兑现' },
  { value: 'assumption_miss', label: '核心假设偏差' },
  { value: 'timing_delay', label: '验收/交付递延' },
  { value: 'macro_shock', label: '宏观/行业冲击' },
  { value: 'data_revision', label: '财报/口径修订' },
  { value: 'execution_slippage', label: '经营执行不及预期' },
];

export const CONFIDENCE_OPTIONS: ReadonlyArray<{
  value: ForecastConfidence;
  label: string;
}> = [
  { value: 'high', label: '高置信度' },
  { value: 'medium', label: '中置信度' },
  { value: 'low', label: '低置信度' },
];

const METRIC_LABEL_MAP: Record<string, string> = Object.fromEntries(
  METRIC_OPTIONS.map((item) => [item.value, item.label]),
);

const ATTRIBUTION_LABEL_MAP: Record<string, string> = Object.fromEntries(
  ATTRIBUTION_OPTIONS.map((item) => [item.value, item.label]),
);

const CONFIDENCE_LABEL_MAP: Record<string, string> = Object.fromEntries(
  CONFIDENCE_OPTIONS.map((item) => [item.value, item.label]),
);

const EMPTY_SUMMARY: ForecastSummary = {
  total: 0,
  open_count: 0,
  settled_count: 0,
  overdue_count: 0,
  direction_hit_rate: null,
  mean_abs_pct_error: null,
  band_hit_rate: null,
  attribution_counts: {},
};

const STRICT_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function metricLabel(metric: string): string {
  return METRIC_LABEL_MAP[metric] ?? metric;
}

export function attributionLabel(attribution: string): string {
  return ATTRIBUTION_LABEL_MAP[attribution] ?? attribution;
}

export function confidenceLabel(confidence: string): string {
  return CONFIDENCE_LABEL_MAP[confidence] ?? confidence;
}

export function buildForecastsListPath(
  draftId?: string,
  status: ForecastFilterStatus = 'all',
): string {
  const params = new URLSearchParams();
  const cleanDraft = typeof draftId === 'string' ? draftId.trim() : '';
  if (cleanDraft) params.set('draft_id', cleanDraft);
  if (status === 'open' || status === 'settled') {
    params.set('status', status);
  }
  const qs = params.toString();
  return qs ? `${FORECASTS_API_BASE}?${qs}` : FORECASTS_API_BASE;
}

export function buildForecastSettlePath(forecastId: string): string {
  return `${FORECASTS_API_BASE}/${encodeURIComponent(forecastId)}/settle`;
}

export function formatForecastValue(value: number | null | undefined, unit = ''): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const formatted = value.toLocaleString('en-US', {
    minimumFractionDigits: Math.abs(value) < 10 && !Number.isInteger(value) ? 2 : 0,
    maximumFractionDigits: 2,
  });
  return unit ? `${formatted} ${unit}` : formatted;
}

export function formatSignedPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  const sign = pct > 0 ? '+' : '';
  return `${sign}${pct.toLocaleString('en-US', {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  })}%`;
}

export function formatRatioPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `${(value * 100).toLocaleString('en-US', {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  })}%`;
}

function isValidIsoDate(raw: string): boolean {
  if (!STRICT_DATE_RE.test(raw)) return false;
  const [y, m, d] = raw.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return (
    dt.getUTCFullYear() === y &&
    dt.getUTCMonth() === m - 1 &&
    dt.getUTCDate() === d
  );
}

function parseOptionalFiniteNumber(raw: string): { ok: true; value: number | null } | { ok: false } {
  const trimmed = raw.trim();
  if (!trimmed) return { ok: true, value: null };
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) return { ok: false };
  return { ok: true, value: parsed };
}

export function validateForecastDraftForm(
  form: ForecastDraftFormState,
  draftId?: string,
): { ok: true; payload: Record<string, unknown> } | { ok: false; error: string } {
  const symbol = form.symbol.trim();
  if (!symbol) return { ok: false, error: '请填写标的代码或跟踪对象。' };

  const horizonDate = form.horizon_date.trim();
  if (!isValidIsoDate(horizonDate)) {
    return { ok: false, error: '目标日期请使用有效 YYYY-MM-DD 格式。' };
  }

  const baseParsed = parseOptionalFiniteNumber(form.base_value);
  if (!baseParsed.ok || baseParsed.value === null) {
    return { ok: false, error: '基准预测值须为有效数字。' };
  }

  const bullParsed = parseOptionalFiniteNumber(form.bull_value);
  if (!bullParsed.ok) return { ok: false, error: '乐观情景值须为有效数字。' };

  const bearParsed = parseOptionalFiniteNumber(form.bear_value);
  if (!bearParsed.ok) return { ok: false, error: '悲观情景值须为有效数字。' };

  if (
    bearParsed.value !== null &&
    bullParsed.value !== null &&
    bearParsed.value > bullParsed.value
  ) {
    return { ok: false, error: '悲观情景值不能高于乐观情景值。' };
  }

  const baselineParsed = parseOptionalFiniteNumber(form.baseline_value);
  if (!baselineParsed.ok) return { ok: false, error: '基线参考值须为有效数字。' };

  const delayParsed = parseOptionalFiniteNumber(form.order_acceptance_delay_days);
  if (!delayParsed.ok || (delayParsed.value !== null && delayParsed.value < 0)) {
    return { ok: false, error: '订单验收延迟天数须为非负数字。' };
  }

  const assumptions: ForecastAssumptions = {};
  if (delayParsed.value !== null) {
    assumptions.order_acceptance_delay_days = Math.round(delayParsed.value);
  }
  if (form.working_capital_note.trim()) {
    assumptions.working_capital_note = form.working_capital_note.trim();
  }
  if (form.supply_chain_note.trim()) {
    assumptions.supply_chain_note = form.supply_chain_note.trim();
  }
  if (form.catalyst.trim()) {
    assumptions.catalyst = form.catalyst.trim();
  }
  if (form.invalidation_condition.trim()) {
    assumptions.invalidation_condition = form.invalidation_condition.trim();
  }

  const evidenceRefs = form.evidence_refs
    .split(/[\n,，]+/)
    .map((part) => part.trim())
    .filter(Boolean);

  return {
    ok: true,
    payload: {
      draft_id: draftId?.trim() || null,
      symbol,
      entity_name: form.entity_name.trim(),
      metric: form.metric,
      unit: form.unit.trim(),
      horizon_date: horizonDate,
      base_value: baseParsed.value,
      bull_value: bullParsed.value,
      bear_value: bearParsed.value,
      baseline_value: baselineParsed.value,
      thesis: form.thesis.trim(),
      assumptions,
      evidence_refs: evidenceRefs,
      confidence: form.confidence,
    },
  };
}

export function validateSettleForm(
  form: ForecastSettleFormState,
): { ok: true; payload: Record<string, unknown> } | { ok: false; error: string } {
  const actualParsed = parseOptionalFiniteNumber(form.actual_value);
  if (!actualParsed.ok || actualParsed.value === null) {
    return { ok: false, error: '请填写有效的实际披露数值。' };
  }

  const observedAt = form.observed_at.trim();
  if (!isValidIsoDate(observedAt)) {
    return { ok: false, error: '观察日期请使用有效 YYYY-MM-DD 格式。' };
  }

  return {
    ok: true,
    payload: {
      actual_value: actualParsed.value,
      observed_at: observedAt,
      attribution: form.attribution,
      settlement_note: form.settlement_note.trim(),
    },
  };
}

function todayIsoDate(): string {
  return new Date().toISOString().slice(0, 10);
}

function createInitialDraftForm(defaultSymbol = ''): ForecastDraftFormState {
  return {
    symbol: defaultSymbol.trim(),
    entity_name: '',
    metric: 'revenue',
    unit: '亿元',
    horizon_date: '',
    base_value: '',
    bull_value: '',
    bear_value: '',
    baseline_value: '',
    confidence: 'medium',
    order_acceptance_delay_days: '',
    working_capital_note: '',
    supply_chain_note: '',
    catalyst: '',
    invalidation_condition: '',
    thesis: '',
    evidence_refs: '',
  };
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  const headers = new Headers(init?.headers ?? {});
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (method !== 'GET' && method !== 'HEAD') {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (!headers.has('X-Research-User-Action')) headers.set('X-Research-User-Action', '?1');
  }
  const response = await globalThis.fetch(path, {
    credentials: 'same-origin',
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
    const detail =
      parsed && typeof parsed === 'object'
        ? (parsed as { detail?: unknown; message?: unknown }).detail ??
          (parsed as { message?: unknown }).message
        : null;
    const message =
      typeof detail === 'string' && detail.trim()
        ? detail.trim()
        : `请求失败（HTTP ${response.status}）`;
    throw new Error(message);
  }
  return parsed as T;
}

export function RsiForecastLedgerPanel({
  draftId,
  defaultSymbol = '',
  accountId,
  fetchJson,
}: RsiForecastLedgerPanelProps) {
  const fetcher = fetchJson ?? defaultFetchJson;
  const [filterStatus, setFilterStatus] = useState<ForecastFilterStatus>('all');
  const [items, setItems] = useState<ForecastItem[]>([]);
  const [summary, setSummary] = useState<ForecastSummary>(EMPTY_SUMMARY);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadedOnce, setLoadedOnce] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string>('');

  const [composerOpen, setComposerOpen] = useState<boolean>(false);
  const [draftForm, setDraftForm] = useState<ForecastDraftFormState>(() =>
    createInitialDraftForm(defaultSymbol),
  );
  const [unitTouched, setUnitTouched] = useState<boolean>(false);
  const [createError, setCreateError] = useState<string>('');
  const [creating, setCreating] = useState<boolean>(false);

  const [settlingId, setSettlingId] = useState<string | null>(null);
  const [settleForm, setSettleForm] = useState<ForecastSettleFormState>(() => ({
    actual_value: '',
    observed_at: todayIsoDate(),
    attribution: 'thesis_confirmed',
    settlement_note: '',
  }));
  const [settleError, setSettleError] = useState<string>('');
  const [settling, setSettling] = useState<boolean>(false);

  const requestSeqRef = useRef<number>(0);

  useEffect(() => {
    if (defaultSymbol.trim() && !draftForm.symbol.trim()) {
      setDraftForm((prev) => ({ ...prev, symbol: defaultSymbol.trim() }));
    }
  }, [defaultSymbol, draftForm.symbol]);

  const loadForecasts = useCallback(async () => {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setErrorMessage('');
    try {
      const path = buildForecastsListPath(draftId, filterStatus);
      const data = await fetcher<ForecastListResponse>(path, { method: 'GET' });
      if (seq !== requestSeqRef.current) return;
      setItems(Array.isArray(data?.items) ? data.items : []);
      setSummary(data?.summary ?? EMPTY_SUMMARY);
      setLoadedOnce(true);
    } catch (err) {
      if (seq !== requestSeqRef.current) return;
      setErrorMessage(err instanceof Error ? err.message : '加载预测追踪账本失败');
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, [draftId, filterStatus, fetcher]);

  useEffect(() => {
    void loadForecasts();
  }, [loadForecasts, accountId]);

  const handleToggleComposer = useCallback(() => {
    setCreateError('');
    setComposerOpen((prev) => !prev);
  }, []);

  const handleMetricChange = useCallback(
    (nextMetric: ForecastMetric) => {
      const preset = METRIC_OPTIONS.find((item) => item.value === nextMetric);
      setDraftForm((prev) => ({
        ...prev,
        metric: nextMetric,
        unit: unitTouched ? prev.unit : preset?.defaultUnit ?? prev.unit,
      }));
    },
    [unitTouched],
  );

  const handleCreateSubmit = useCallback(
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const validation = validateForecastDraftForm(draftForm, draftId);
      if (!validation.ok) {
        setCreateError(validation.error);
        return;
      }
      setCreating(true);
      setCreateError('');
      try {
        await fetcher<ForecastItem>(FORECASTS_API_BASE, {
          method: 'POST',
          body: JSON.stringify(validation.payload),
        });
        setDraftForm(createInitialDraftForm(defaultSymbol));
        setUnitTouched(false);
        setComposerOpen(false);
        await loadForecasts();
      } catch (err) {
        setCreateError(err instanceof Error ? err.message : '记录预测失败，请稍后重试。');
      } finally {
        setCreating(false);
      }
    },
    [defaultSymbol, draftForm, draftId, fetcher, loadForecasts],
  );

  const handleOpenSettle = useCallback((forecastId: string) => {
    setSettleError('');
    setSettlingId((prev) => (prev === forecastId ? null : forecastId));
    setSettleForm({
      actual_value: '',
      observed_at: todayIsoDate(),
      attribution: 'thesis_confirmed',
      settlement_note: '',
    });
  }, []);

  const handleSelectSettlementHint = useCallback((hint: Record<string, unknown>) => {
    const fid = typeof hint.forecast_id === 'string' ? hint.forecast_id.trim() : '';
    if (!fid) return;
    setSettleError('');
    setSettlingId(fid);
    const actual =
      typeof hint.suggested_actual === 'number' && Number.isFinite(hint.suggested_actual)
        ? String(hint.suggested_actual)
        : '';
    const observedAt =
      typeof hint.observed_at === 'string' && hint.observed_at.trim()
        ? hint.observed_at.trim().slice(0, 10)
        : todayIsoDate();
    const sourceRef =
      typeof hint.source_ref === 'string' && hint.source_ref.trim()
        ? hint.source_ref.trim()
        : String(hint.data_origin || 'local_pit_lake');
    setSettleForm({
      actual_value: actual,
      observed_at: observedAt,
      attribution: 'thesis_confirmed',
      settlement_note: `本地数据桥接建议值（来源：${sourceRef}，待人工确认核销）`,
    });
  }, []);

  const handleSettleSubmit = useCallback(
    async (event: FormEvent<HTMLFormElement>, forecastId: string) => {
      event.preventDefault();
      const validation = validateSettleForm(settleForm);
      if (!validation.ok) {
        setSettleError(validation.error);
        return;
      }
      setSettling(true);
      setSettleError('');
      try {
        await fetcher<ForecastItem>(buildForecastSettlePath(forecastId), {
          method: 'POST',
          body: JSON.stringify(validation.payload),
        });
        setSettlingId(null);
        await loadForecasts();
      } catch (err) {
        setSettleError(err instanceof Error ? err.message : '核销提交失败，请核对后重试。');
      } finally {
        setSettling(false);
      }
    },
    [fetcher, loadForecasts, settleForm],
  );

  const directionToneClass = useMemo(() => {
    if (summary.direction_hit_rate === null) return 'rsi-fc-tone-muted';
    if (summary.direction_hit_rate >= 0.6) return 'rsi-fc-tone-up';
    if (summary.direction_hit_rate < 0.4) return 'rsi-fc-tone-down';
    return '';
  }, [summary.direction_hit_rate]);

  const filterTabs: ReadonlyArray<{ key: ForecastFilterStatus; label: string; count: number }> =
    useMemo(
      () => [
        { key: 'all', label: '全部', count: summary.total },
        { key: 'open', label: '追踪中', count: summary.open_count },
        { key: 'settled', label: '已核销', count: summary.settled_count },
      ],
      [summary.open_count, summary.settled_count, summary.total],
    );

  return (
    <section
      className="rsi-fc-panel"
      aria-label="定性研究与基本面预测追踪账本"
      data-rsi-forecast-ledger=""
    >
      <header className="rsi-fc-header">
        <div className="rsi-fc-title-group">
          <h2 className="rsi-fc-title">基本面预测与兑现追踪</h2>
          <p className="rsi-fc-subtitle">
            原始预测落盘后不可覆写，核销结果作为独立审计记录追加留痕。
          </p>
        </div>

        <div className="rsi-fc-toolbar">
          <div className="rsi-fc-tabs" role="tablist" aria-label="预测状态筛选">
            {filterTabs.map((tab) => (
              <button
                key={tab.key}
                type="button"
                role="tab"
                className="rsi-fc-tab"
                aria-selected={filterStatus === tab.key}
                data-rsi-fc-tab={tab.key}
                onClick={() => setFilterStatus(tab.key)}
              >
                <span>{tab.label}</span>
                <span className="rsi-fc-tab-count">{tab.count}</span>
              </button>
            ))}
          </div>

          <div className="rsi-fc-actions">
            <Button
              type="button"
              variant={composerOpen ? 'secondary' : 'primary'}
              size="sm"
              data-rsi-fc-toggle-create=""
              onClick={handleToggleComposer}
            >
              <ShellIcon name={composerOpen ? 'close' : 'plus'} className="ui-icon" />
              <span>{composerOpen ? '收起' : '记录预测'}</span>
            </Button>
            <RefreshButton
              iconOnly
              size="sm"
              loading={loading && loadedOnce}
              onClick={() => void loadForecasts()}
              aria-label="刷新预测账本"
            />
          </div>
        </div>
      </header>

      <div className="rsi-fc-kpi-grid" data-rsi-fc-kpis="">
        <div className="rsi-fc-kpi" data-rsi-fc-kpi="settled">
          <span className="rsi-fc-kpi-label">已核销笔数</span>
          <span className="rsi-fc-kpi-value">{summary.settled_count}</span>
          <span className="rsi-fc-kpi-sub">累计记录 {summary.total} 笔预测</span>
        </div>

        <div className="rsi-fc-kpi" data-rsi-fc-kpi="direction">
          <span className="rsi-fc-kpi-label">方向胜率</span>
          <span className={`rsi-fc-kpi-value ${directionToneClass}`}>
            {formatRatioPct(summary.direction_hit_rate)}
          </span>
          <span className="rsi-fc-kpi-sub">
            {summary.band_hit_rate !== null
              ? `情景区间命中 ${formatRatioPct(summary.band_hit_rate)}`
              : '含基线值核销后自动统计'}
          </span>
        </div>

        <div className="rsi-fc-kpi" data-rsi-fc-kpi="mape">
          <span className="rsi-fc-kpi-label">平均绝对误差</span>
          <span className="rsi-fc-kpi-value">
            {formatRatioPct(summary.mean_abs_pct_error)}
          </span>
          <span className="rsi-fc-kpi-sub">基准预测相对误差均值</span>
        </div>

        <div className="rsi-fc-kpi" data-rsi-fc-kpi="open">
          <span className="rsi-fc-kpi-label">待到期追踪</span>
          <span
            className={`rsi-fc-kpi-value ${summary.overdue_count > 0 ? 'rsi-fc-tone-warn' : ''}`}
          >
            {summary.open_count}
          </span>
          <span
            className={`rsi-fc-kpi-sub ${summary.overdue_count > 0 ? 'rsi-fc-tone-warn' : ''}`}
          >
            {summary.overdue_count > 0
              ? `其中 ${summary.overdue_count} 笔已逾期未核销`
              : '暂无逾期未核销预测'}
          </span>
        </div>
      </div>

      <Suspense fallback={null}>
        <LazyLiveDataBridgeBar
          mode="forecast"
          symbol={defaultSymbol}
          onSelectSettlementHint={handleSelectSettlementHint}
          fetchJson={fetcher}
        />
      </Suspense>

      {composerOpen ? (
        <form
          className="rsi-fc-composer"
          data-rsi-fc-create-form=""
          onSubmit={(event) => void handleCreateSubmit(event)}
          noValidate
        >
          <div className="rsi-fc-composer-head">
            <h3 className="rsi-fc-composer-title">记录基本面预测</h3>
            <span className="rsi-fc-composer-hint">
              写明基准/乐观/悲观情景及订单验收、营运资金关键假设
            </span>
          </div>

          {createError ? (
            <StatusBanner tone="danger" onDismiss={() => setCreateError('')}>
              {createError}
            </StatusBanner>
          ) : null}

          <div className="rsi-fc-form-grid">
            <label className="rsi-fc-field">
              <span className="rsi-fc-label">标的代码 / 行业</span>
              <input
                type="text"
                className="rsi-fc-input"
                placeholder="例如 600519.SH 或 工程机械"
                value={draftForm.symbol}
                onChange={(e) => setDraftForm((prev) => ({ ...prev, symbol: e.target.value }))}
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">公司 / 赛道名称</span>
              <input
                type="text"
                className="rsi-fc-input"
                placeholder="例如 贵州茅台"
                value={draftForm.entity_name}
                onChange={(e) => setDraftForm((prev) => ({ ...prev, entity_name: e.target.value }))}
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">预测指标</span>
              <select
                className="rsi-fc-select"
                value={draftForm.metric}
                onChange={(e) => handleMetricChange(e.target.value as ForecastMetric)}
              >
                {METRIC_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">单位</span>
              <input
                type="text"
                className="rsi-fc-input"
                placeholder="亿元 / % / 元"
                value={draftForm.unit}
                onChange={(e) => {
                  setUnitTouched(true);
                  setDraftForm((prev) => ({ ...prev, unit: e.target.value }));
                }}
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">目标日期</span>
              <input
                type="date"
                className="rsi-fc-input rsi-fc-input-num"
                value={draftForm.horizon_date}
                onChange={(e) =>
                  setDraftForm((prev) => ({ ...prev, horizon_date: e.target.value }))
                }
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">置信度</span>
              <select
                className="rsi-fc-select"
                value={draftForm.confidence}
                onChange={(e) =>
                  setDraftForm((prev) => ({
                    ...prev,
                    confidence: e.target.value as ForecastConfidence,
                  }))
                }
              >
                {CONFIDENCE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="rsi-fc-form-grid">
            <label className="rsi-fc-field">
              <span className="rsi-fc-label">基准值（必填）</span>
              <input
                type="number"
                step="any"
                className="rsi-fc-input rsi-fc-input-num"
                placeholder="基准情景"
                value={draftForm.base_value}
                onChange={(e) => setDraftForm((prev) => ({ ...prev, base_value: e.target.value }))}
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">悲观值</span>
              <input
                type="number"
                step="any"
                className="rsi-fc-input rsi-fc-input-num"
                placeholder="下沿情景"
                value={draftForm.bear_value}
                onChange={(e) => setDraftForm((prev) => ({ ...prev, bear_value: e.target.value }))}
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">乐观值</span>
              <input
                type="number"
                step="any"
                className="rsi-fc-input rsi-fc-input-num"
                placeholder="上沿情景"
                value={draftForm.bull_value}
                onChange={(e) => setDraftForm((prev) => ({ ...prev, bull_value: e.target.value }))}
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">基线值（方向核对）</span>
              <input
                type="number"
                step="any"
                className="rsi-fc-input rsi-fc-input-num"
                placeholder="上期/现值"
                value={draftForm.baseline_value}
                onChange={(e) =>
                  setDraftForm((prev) => ({ ...prev, baseline_value: e.target.value }))
                }
              />
            </label>
          </div>

          <div className="rsi-fc-form-grid-wide">
            <label className="rsi-fc-field">
              <span className="rsi-fc-label">订单验收延迟（天）</span>
              <input
                type="number"
                min="0"
                step="1"
                className="rsi-fc-input rsi-fc-input-num"
                placeholder="例如 45"
                value={draftForm.order_acceptance_delay_days}
                onChange={(e) =>
                  setDraftForm((prev) => ({
                    ...prev,
                    order_acceptance_delay_days: e.target.value,
                  }))
                }
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">营运资金假设</span>
              <input
                type="text"
                className="rsi-fc-input"
                placeholder="应收账款周转、存货备货与预收款节奏"
                value={draftForm.working_capital_note}
                onChange={(e) =>
                  setDraftForm((prev) => ({ ...prev, working_capital_note: e.target.value }))
                }
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">证伪条件 / 催化</span>
              <input
                type="text"
                className="rsi-fc-input"
                placeholder="若核心客户延后验收或毛利率跌破阈值则逻辑证伪"
                value={draftForm.invalidation_condition}
                onChange={(e) =>
                  setDraftForm((prev) => ({ ...prev, invalidation_condition: e.target.value }))
                }
              />
            </label>
          </div>

          <div className="rsi-fc-form-grid-wide">
            <label className="rsi-fc-field">
              <span className="rsi-fc-label">核心逻辑</span>
              <textarea
                className="rsi-fc-textarea"
                placeholder="记录关键产业链调研依据、量价拆解与边际变化…"
                value={draftForm.thesis}
                onChange={(e) => setDraftForm((prev) => ({ ...prev, thesis: e.target.value }))}
              />
            </label>

            <label className="rsi-fc-field">
              <span className="rsi-fc-label">证据引用（逗号或换行分隔）</span>
              <textarea
                className="rsi-fc-textarea"
                placeholder="例如 2026Q1季报#P12, 渠道草根纪要-0418"
                value={draftForm.evidence_refs}
                onChange={(e) =>
                  setDraftForm((prev) => ({ ...prev, evidence_refs: e.target.value }))
                }
              />
            </label>
          </div>

          <div className="rsi-fc-form-foot">
            <span className="rsi-fc-meta-text">保存后原预测基准与假设即锁定，不可修改。</span>
            <div className="rsi-fc-form-buttons">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setComposerOpen(false)}
              >
                取消
              </Button>
              <Button type="submit" variant="primary" size="sm" pending={creating}>
                保存
              </Button>
            </div>
          </div>
        </form>
      ) : null}

      {errorMessage && loadedOnce ? (
        <StatusBanner tone="danger" onDismiss={() => setErrorMessage('')}>
          {errorMessage}
        </StatusBanner>
      ) : null}

      {loading && !loadedOnce ? (
        <StateView variant="loading" layout="table" title="正在加载预测追踪账本" />
      ) : errorMessage && !loadedOnce ? (
        <StateView
          variant="error"
          title="预测账本加载失败"
          action={
            <Button type="button" variant="secondary" size="sm" onClick={() => void loadForecasts()}>
              重试
            </Button>
          }
        >
          {errorMessage}
        </StateView>
      ) : items.length === 0 ? (
        <StateView
          variant="empty"
          title={filterStatus === 'all' ? '尚未记录基本面预测' : '当前筛选下暂无预测记录'}
          action={
            filterStatus === 'all' ? (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => setComposerOpen(true)}
              >
                记录预测
              </Button>
            ) : (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setFilterStatus('all')}
              >
                查看全部
              </Button>
            )
          }
        >
          建立可核销的基准/乐观/悲观预测，持续检验研究判断与真实财报偏差。
        </StateView>
      ) : (
        <div className="rsi-fc-table-scroll">
          <table className="rsi-fc-table" data-rsi-fc-table="">
            <thead>
              <tr>
                <th>标的 / 核心逻辑</th>
                <th>指标</th>
                <th>目标日期</th>
                <th className="is-num">基准（悲观–乐观）</th>
                <th className="is-num">实际与误差</th>
                <th>归因与状态</th>
                <th className="is-num">操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => {
                const settled = item.settlement;
                const isExpanded = settlingId === item.id;
                const delayDays = item.assumptions?.order_acceptance_delay_days;
                const wcNote =
                  typeof item.assumptions?.working_capital_note === 'string'
                    ? item.assumptions.working_capital_note
                    : '';
                const pctError = settled?.pct_error ?? null;
                const errTone =
                  pctError === null || pctError === 0
                    ? 'rsi-fc-tone-muted'
                    : pctError > 0
                      ? 'rsi-fc-tone-up'
                      : 'rsi-fc-tone-down';
                const dirTone =
                  settled?.direction_hit === true
                    ? 'rsi-fc-tone-up'
                    : settled?.direction_hit === false
                      ? 'rsi-fc-tone-down'
                      : 'rsi-fc-tone-muted';

                return (
                  <Fragment key={item.id}>
                    <tr data-rsi-fc-row={item.id}>
                      <td>
                        <div className="rsi-fc-cell-stack">
                          <div className="rsi-fc-symbol-row">
                            <span className="rsi-fc-symbol">{item.symbol}</span>
                            {item.entity_name ? (
                              <span className="rsi-fc-entity">{item.entity_name}</span>
                            ) : null}
                          </div>
                          {item.thesis ? (
                            <span className="rsi-fc-thesis" data-tooltip={item.thesis}>
                              {item.thesis}
                            </span>
                          ) : null}
                          {delayDays !== undefined && delayDays !== null || wcNote ? (
                            <div className="rsi-fc-assumptions-line">
                              {delayDays !== undefined && delayDays !== null ? (
                                <span>验收延迟 {String(delayDays)} 天</span>
                              ) : null}
                              {wcNote ? (
                                <span data-tooltip={wcNote}>营运资金：{wcNote}</span>
                              ) : null}
                            </div>
                          ) : null}
                        </div>
                      </td>

                      <td>
                        <div className="rsi-fc-cell-stack">
                          <span>{metricLabel(item.metric)}</span>
                          <span className="rsi-fc-meta-text">
                            {confidenceLabel(item.confidence)}
                          </span>
                        </div>
                      </td>

                      <td>
                        <div className="rsi-fc-cell-stack">
                          <span className="rsi-fc-num-main">{item.horizon_date}</span>
                          {item.overdue ? (
                            <span className="rsi-fc-meta-text rsi-fc-tone-warn">已逾期</span>
                          ) : (
                            <span className="rsi-fc-meta-text">
                              {settled ? `披露 ${settled.observed_at.slice(0, 10)}` : '追踪中'}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="is-num">
                        <div className="rsi-fc-cell-stack">
                          <span className="rsi-fc-num-main">
                            {formatForecastValue(item.base_value, item.unit)}
                          </span>
                          <span className="rsi-fc-num-sub">
                            {item.bear_value !== null || item.bull_value !== null
                              ? `${formatForecastValue(item.bear_value)} – ${formatForecastValue(item.bull_value)}`
                              : '--'}
                          </span>
                        </div>
                      </td>

                      <td className="is-num">
                        {settled ? (
                          <div className="rsi-fc-cell-stack">
                            <span className="rsi-fc-num-main">
                              {formatForecastValue(settled.actual_value, item.unit)}
                            </span>
                            <span className={`rsi-fc-num-sub ${errTone}`}>
                              {formatSignedPct(settled.pct_error)}
                              {settled.direction_hit !== null ? (
                                <span className={` ${dirTone}`}>
                                  {' · '}
                                  {settled.direction_hit ? '方向命中' : '方向偏离'}
                                </span>
                              ) : null}
                            </span>
                          </div>
                        ) : (
                          <span className="rsi-fc-tone-muted">--</span>
                        )}
                      </td>

                      <td>
                        {settled ? (
                          <div className="rsi-fc-cell-stack">
                            <span>{attributionLabel(settled.attribution)}</span>
                            {settled.settlement_note ? (
                              <span
                                className="rsi-fc-note-clamp"
                                data-tooltip={settled.settlement_note}
                              >
                                {settled.settlement_note}
                              </span>
                            ) : null}
                          </div>
                        ) : (
                          <span className="rsi-fc-meta-text">追踪中</span>
                        )}
                      </td>

                      <td className="rsi-fc-action-cell">
                        {settled ? (
                          <span className="rsi-fc-meta-text">已核销</span>
                        ) : (
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            data-rsi-fc-settle-trigger={item.id}
                            onClick={() => handleOpenSettle(item.id)}
                          >
                            {isExpanded ? '收起' : '核销'}
                          </Button>
                        )}
                      </td>
                    </tr>

                    {isExpanded && !settled ? (
                      <tr className="rsi-fc-settle-row" data-rsi-fc-settle-row={item.id}>
                        <td colSpan={7}>
                          <form
                            className="rsi-fc-settle-form"
                            onSubmit={(event) => void handleSettleSubmit(event, item.id)}
                            noValidate
                          >
                            {settleError ? (
                              <StatusBanner tone="danger" onDismiss={() => setSettleError('')}>
                                {settleError}
                              </StatusBanner>
                            ) : null}

                            <div className="rsi-fc-settle-grid">
                              <label className="rsi-fc-field">
                                <span className="rsi-fc-label">
                                  实际值{item.unit ? `（${item.unit}）` : ''}
                                </span>
                                <input
                                  type="number"
                                  step="any"
                                  className="rsi-fc-input rsi-fc-input-num"
                                  placeholder="填入实际披露值"
                                  value={settleForm.actual_value}
                                  onChange={(e) =>
                                    setSettleForm((prev) => ({
                                      ...prev,
                                      actual_value: e.target.value,
                                    }))
                                  }
                                />
                              </label>

                              <label className="rsi-fc-field">
                                <span className="rsi-fc-label">观察日期</span>
                                <input
                                  type="date"
                                  className="rsi-fc-input rsi-fc-input-num"
                                  value={settleForm.observed_at}
                                  onChange={(e) =>
                                    setSettleForm((prev) => ({
                                      ...prev,
                                      observed_at: e.target.value,
                                    }))
                                  }
                                />
                              </label>

                              <label className="rsi-fc-field">
                                <span className="rsi-fc-label">偏差归因</span>
                                <select
                                  className="rsi-fc-select"
                                  value={settleForm.attribution}
                                  onChange={(e) =>
                                    setSettleForm((prev) => ({
                                      ...prev,
                                      attribution: e.target.value as ForecastAttribution,
                                    }))
                                  }
                                >
                                  {ATTRIBUTION_OPTIONS.map((opt) => (
                                    <option key={opt.value} value={opt.value}>
                                      {opt.label}
                                    </option>
                                  ))}
                                </select>
                              </label>

                              <label className="rsi-fc-field">
                                <span className="rsi-fc-label">核销复盘说明</span>
                                <input
                                  type="text"
                                  className="rsi-fc-input"
                                  placeholder="简述兑现情况或偏差来源"
                                  value={settleForm.settlement_note}
                                  onChange={(e) =>
                                    setSettleForm((prev) => ({
                                      ...prev,
                                      settlement_note: e.target.value,
                                    }))
                                  }
                                />
                              </label>
                            </div>

                            <div className="rsi-fc-settle-foot">
                              <span className="rsi-fc-meta-text">
                                核销结果将作为独立审计记录追加，原始预测基准保持不变。
                              </span>
                              <div className="rsi-fc-form-buttons">
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => setSettlingId(null)}
                                >
                                  取消
                                </Button>
                                <Button
                                  type="submit"
                                  variant="primary"
                                  size="sm"
                                  pending={settling}
                                >
                                  核销
                                </Button>
                              </div>
                            </div>
                          </form>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const LazyLiveDataBridgeBar = lazy(() => import('../vibe/LiveDataBridgeBar'));

export default RsiForecastLedgerPanel;
