import { useCallback, useEffect, useState } from 'react';
import { ShellIcon } from '../icons';
import '../styles/vibe-live-bridge.css';

export type LiveDataBridgeMode = 'company' | 'sector' | 'forecast';
export type LiveDataOrigin = 'local_pit_lake' | 'workdisk_monthly' | 'unavailable';

export interface LiveBridgeSourceInfo {
  source_id: string;
  label: string;
  ready: boolean;
  db_present: boolean;
  batch_count?: number;
  receipt_count?: number;
  latest_trade_date?: string | null;
  detail: string;
}

export interface LiveBridgeStatusResponse {
  status: 'ready' | 'partial' | 'unavailable';
  primary_origin: LiveDataOrigin;
  pit_lake_ready: boolean;
  pit_lake_latest_trade_date: string | null;
  monthly_batch_count: number;
  monthly_receipt_count: number;
  forecast_ledger_present: boolean;
  available_sources: LiveBridgeSourceInfo[];
  readiness: {
    local_pit_lake: boolean;
    workdisk_monthly: boolean;
    company_prefill: boolean;
    sector_rotation: boolean;
    forecast_hints: boolean;
  };
  checked_at?: string;
  read_only?: boolean;
}

export interface CompanyPrefillResponse {
  symbol: string;
  as_of: string | null;
  data_origin: LiveDataOrigin;
  found: boolean;
  complete: boolean;
  missing_fields: string[];
  model_inputs: Record<string, unknown>;
  provenance: Array<Record<string, unknown>>;
}

export interface SectorRotationLiveResponse {
  status: 'ok' | 'insufficient_local_data';
  data_origin: LiveDataOrigin;
  pit_alignment: string;
  required_months: number;
  available_months: number;
  sector_count: number;
  missing_sectors: string[];
  sector_panels: Array<Record<string, unknown>>;
  backtest: Record<string, unknown> | null;
  synthetic_fallback_used: boolean;
}

export interface SettlementHintItem {
  forecast_id: string;
  symbol: string;
  entity_name?: string;
  metric: string;
  unit?: string;
  base_value?: number;
  horizon_date: string;
  overdue: boolean;
  suggested_actual: number | null;
  observed_at: string | null;
  source_ref: string | null;
  data_origin: LiveDataOrigin;
  auto_settled: false;
  requires_human_confirm: true;
  reason?: string;
}

export interface SettlementHintsResponse {
  status: string;
  owner: string;
  as_of: string;
  data_origin: LiveDataOrigin;
  open_forecast_count: number;
  overdue_count: number;
  hint_ready_count: number;
  auto_settled: false;
  requires_human_confirm: true;
  hints: SettlementHintItem[];
}

export interface LiveDataBridgeBarProps {
  mode: LiveDataBridgeMode;
  symbol?: string;
  onPrefillCompany?: (inputs: Record<string, unknown>) => void;
  onLoadSectorPanel?: (payload: Record<string, unknown>) => void;
  onSelectSettlementHint?: (hint: Record<string, unknown>) => void;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

const API_BASE = '/api/research/rsi-live-bridge';

const FIELD_LABELS: Record<string, string> = {
  current_price: '最新收盘价',
  diluted_shares: '稀释股本',
  revenue: '营业收入',
  gross_margin: '毛利率',
  operating_cashflow: '经营现金流',
  net_debt: '净负债',
};

const ORIGIN_LABELS: Record<string, string> = {
  local_pit_lake: '本地 PIT 湖',
  workdisk_monthly: '本地月度库',
  unavailable: '暂无本地数据',
};

export function buildLiveBridgePath(subPath: string): string {
  const clean = String(subPath || '').replace(/^\/+/, '');
  return clean ? `${API_BASE}/${clean}` : API_BASE;
}

export function getModeActionLabel(mode: LiveDataBridgeMode): string {
  if (mode === 'company') return '从本地 PIT 湖预填';
  if (mode === 'sector') return '载入真实行业面板';
  return '扫描待核销参考值';
}

export function formatDataOriginLabel(origin: string | null | undefined): string {
  if (!origin) return ORIGIN_LABELS.unavailable;
  return ORIGIN_LABELS[origin] ?? origin;
}

export function formatMetricValue(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return '--';
  }
  return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/\.?0+$/, '');
}

export function formatBridgeStatusSummary(status: LiveBridgeStatusResponse | null): {
  label: string;
  detail: string;
  toneClass: string;
} {
  if (!status) {
    return {
      label: '本地数据待补齐',
      detail: '尚未探测到本地 PIT 湖或月度事实库',
      toneClass: 'vibe-bridge-tone-neutral',
    };
  }
  const hasPit = Boolean(status.pit_lake_ready);
  const batches = Number.isFinite(status.monthly_batch_count) ? status.monthly_batch_count : 0;

  if (hasPit && batches > 0) {
    const tradeSuffix = status.pit_lake_latest_trade_date
      ? ` · 最新交易日 ${status.pit_lake_latest_trade_date}`
      : '';
    return {
      label: 'PIT 湖就绪',
      detail: `本地月度库 ${batches} 批次${tradeSuffix}`,
      toneClass: 'vibe-bridge-tone-success',
    };
  }
  if (hasPit) {
    const detail = status.pit_lake_latest_trade_date
      ? `最新交易日 ${status.pit_lake_latest_trade_date}`
      : '只读直连本地 PIT 数据库';
    return {
      label: 'PIT 湖就绪',
      detail,
      toneClass: 'vibe-bridge-tone-success',
    };
  }
  if (batches > 0) {
    return {
      label: `本地月度库 ${batches} 批次`,
      detail: `已登记 ${status.monthly_receipt_count || 0} 条回执`,
      toneClass: 'vibe-bridge-tone-warning',
    };
  }
  return {
    label: '本地数据待补齐',
    detail: '未检测到可用 PIT 行情或月度批次，绝不生成模拟数据',
    toneClass: 'vibe-bridge-tone-warning',
  };
}

export function formatMissingFieldsNote(missingFields: string[]): string {
  if (!Array.isArray(missingFields) || missingFields.length === 0) {
    return '';
  }
  const mapped = missingFields.map((field) => FIELD_LABELS[field] ?? field);
  return `缺失字段需人工补齐：${mapped.join('、')}`;
}

export function buildSettlementHintNote(hint: SettlementHintItem): string {
  if (hint.suggested_actual === null || hint.suggested_actual === undefined) {
    return '暂无创建日后的本地实测值，未自动核销，需人工确认';
  }
  const actualStr = formatMetricValue(hint.suggested_actual);
  const obs = hint.observed_at ? ` (${hint.observed_at})` : '';
  return `参考实测值 ${actualStr}${obs} · 未自动核销，需人工确认`;
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const errBody = (await resp.json()) as { detail?: string };
      if (errBody && typeof errBody.detail === 'string' && errBody.detail.trim()) {
        detail = errBody.detail.trim();
      }
    } catch {
      // keep status fallback
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export function LiveDataBridgeBar({
  mode,
  symbol,
  onPrefillCompany,
  onLoadSectorPanel,
  onSelectSettlementHint,
  fetchJson,
}: LiveDataBridgeBarProps) {
  const requestJson = fetchJson ?? defaultFetchJson;

  const [statusData, setStatusData] = useState<LiveBridgeStatusResponse | null>(null);
  const [probing, setProbing] = useState(false);
  const [running, setRunning] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [companyResult, setCompanyResult] = useState<CompanyPrefillResponse | null>(null);
  const [sectorResult, setSectorResult] = useState<SectorRotationLiveResponse | null>(null);
  const [hintsResult, setHintsResult] = useState<SettlementHintsResponse | null>(null);

  const probeStatus = useCallback(async () => {
    setProbing(true);
    setErrorMessage(null);
    try {
      const data = await requestJson<LiveBridgeStatusResponse>(buildLiveBridgePath('/status'), {
        method: 'GET',
      });
      setStatusData(data);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : '无法读取本地数据桥状态');
    } finally {
      setProbing(false);
    }
  }, [requestJson]);

  useEffect(() => {
    void probeStatus();
  }, [probeStatus]);

  const handleAction = useCallback(async () => {
    setRunning(true);
    setErrorMessage(null);
    try {
      if (mode === 'company') {
        const cleanSymbol = String(symbol ?? '').trim().toUpperCase();
        if (!cleanSymbol) {
          setErrorMessage('请先输入或选择标的代码（如 600519.SH）');
          return;
        }
        const data = await requestJson<CompanyPrefillResponse>(
          buildLiveBridgePath('/company/prefill'),
          {
            method: 'POST',
            body: JSON.stringify({ symbol: cleanSymbol }),
          },
        );
        setCompanyResult(data);
        if (data.found && onPrefillCompany) {
          onPrefillCompany(data.model_inputs);
        }
      } else if (mode === 'sector') {
        const data = await requestJson<SectorRotationLiveResponse>(
          buildLiveBridgePath('/sector-rotation/live'),
          {
            method: 'POST',
            body: JSON.stringify({ months: 24, top_k: 3, fee_bps: 15, run_backtest: true }),
          },
        );
        setSectorResult(data);
        if (onLoadSectorPanel) {
          onLoadSectorPanel(data as unknown as Record<string, unknown>);
        }
      } else {
        const data = await requestJson<SettlementHintsResponse>(
          buildLiveBridgePath('/forecasts/settlement-hints'),
          { method: 'GET' },
        );
        setHintsResult(data);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : '本地数据读取失败');
    } finally {
      setRunning(false);
    }
  }, [mode, symbol, onPrefillCompany, onLoadSectorPanel, requestJson]);

  const summary = formatBridgeStatusSummary(statusData);
  const actionLabel = getModeActionLabel(mode);
  const missingNote = companyResult ? formatMissingFieldsNote(companyResult.missing_fields) : '';

  return (
    <section
      className="vibe-bridge-root"
      aria-label="本地真实数据桥"
      data-bridge-mode={mode}
      data-bridge-origin={statusData?.primary_origin ?? 'unavailable'}
    >
      <div className="vibe-bridge-strip">
        <div className="vibe-bridge-status-group">
          <span className="vibe-bridge-icon" aria-hidden="true">
            <ShellIcon name="database" className="vibe-bridge-glyph" />
          </span>
          <span className={`vibe-bridge-status-label ${summary.toneClass}`}>
            {summary.label}
          </span>
          <span className="vibe-bridge-meta" data-tooltip={summary.detail}>
            {summary.detail}
          </span>
        </div>

        <div className="vibe-bridge-actions">
          <button
            type="button"
            className="vibe-bridge-action-btn"
            disabled={running}
            aria-busy={running ? 'true' : undefined}
            onClick={() => void handleAction()}
          >
            <ShellIcon name="arrowRight" className="vibe-bridge-glyph" />
            <span>{running ? '读取中…' : actionLabel}</span>
          </button>

          <button
            type="button"
            className="vibe-bridge-refresh-btn"
            disabled={probing}
            aria-label="刷新本地数据状态"
            data-tooltip="刷新本地数据状态"
            onClick={() => void probeStatus()}
          >
            <ShellIcon name="refresh" className="vibe-bridge-glyph" />
          </button>
        </div>
      </div>

      {errorMessage ? (
        <div className="vibe-bridge-feedback" role="alert">
          <p className="vibe-bridge-note vibe-bridge-tone-danger">{errorMessage}</p>
        </div>
      ) : null}

      {mode === 'company' && companyResult ? (
        <div className="vibe-bridge-feedback" aria-live="polite">
          <p className="vibe-bridge-note">
            <span className="vibe-bridge-note-strong">{companyResult.symbol}</span>
            {' · 来源：'}
            {formatDataOriginLabel(companyResult.data_origin)}
            {companyResult.found
              ? ` · 已填入 ${Object.keys(companyResult.model_inputs).length} 项本地实测字段`
              : ' · 本地未命中可用行情/财务快照，未生成虚构价格'}
          </p>
          {missingNote ? (
            <p className="vibe-bridge-note vibe-bridge-tone-warning">{missingNote}</p>
          ) : null}
        </div>
      ) : null}

      {mode === 'sector' && sectorResult ? (
        <div className="vibe-bridge-feedback" aria-live="polite">
          {sectorResult.status === 'ok' ? (
            <p className="vibe-bridge-note">
              <span className="vibe-bridge-note-strong">真实行业面板已就绪</span>
              {' · 来源：'}
              {formatDataOriginLabel(sectorResult.data_origin)}
              {' · '}
              <span className="vibe-bridge-num">
                {sectorResult.available_months} 个月 · {sectorResult.sector_count} 个行业
              </span>
              {' · 严格 T-1 零前视'}
            </p>
          ) : (
            <p className="vibe-bridge-note vibe-bridge-tone-warning">
              本地真实行业历史不足（已就绪{' '}
              <span className="vibe-bridge-num">
                {sectorResult.available_months}/{sectorResult.required_months}
              </span>{' '}
              个月，缺失行业：{sectorResult.missing_sectors.join('、') || '--'}），绝不以演示数据冒充真实面板
            </p>
          )}
        </div>
      ) : null}

      {mode === 'forecast' && hintsResult ? (
        <div className="vibe-bridge-feedback" aria-live="polite">
          <p className="vibe-bridge-note">
            <span className="vibe-bridge-note-strong">
              待核销预测 <span className="vibe-bridge-num">{hintsResult.open_forecast_count}</span> 条
            </span>
            {' · 已超期 '}
            <span className="vibe-bridge-num">{hintsResult.overdue_count}</span>
            {' · 命中本地参考值 '}
            <span className="vibe-bridge-num">{hintsResult.hint_ready_count}</span>
            {' · 仅只读提示，未自动核销，需人工确认'}
          </p>

          {hintsResult.hints.length > 0 ? (
            <ul className="vibe-bridge-hints-list">
              {hintsResult.hints.map((hint) => (
                <li key={hint.forecast_id} className="vibe-bridge-hint-row">
                  <div className="vibe-bridge-hint-main">
                    <span className="vibe-bridge-note-strong">{hint.symbol}</span>
                    <span>{hint.metric}</span>
                    <span className="vibe-bridge-num">到期 {hint.horizon_date}</span>
                    <span
                      className={
                        hint.overdue ? 'vibe-bridge-tone-warning' : 'vibe-bridge-tone-neutral'
                      }
                    >
                      {buildSettlementHintNote(hint)}
                    </span>
                  </div>
                  {hint.suggested_actual !== null && onSelectSettlementHint ? (
                    <button
                      type="button"
                      className="vibe-bridge-hint-select"
                      onClick={() =>
                        onSelectSettlementHint(hint as unknown as Record<string, unknown>)
                      }
                    >
                      <span>带入人工核销</span>
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

export default LiveDataBridgeBar;
