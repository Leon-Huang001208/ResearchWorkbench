import { useEffect, useMemo, useState } from 'react';
import { Badge, Button, StateView, StatusBanner, type Tone } from '../components';
import '../styles/rsi-workbench-m2m4.css';

export interface CoveragePoint {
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
}

export interface CoverageFieldSummary {
  field: string;
  expected: number;
  available: number;
  missing: number;
  available_frequencies?: string[];
  missing_reasons?: Record<string, number>;
  points: CoveragePoint[];
}

export interface CoverageSnapshot {
  status?: 'complete' | 'partial' | 'blocked' | string;
  fields: CoverageFieldSummary[];
  start_month?: string;
  end_month?: string;
  input_market?: string;
  target_market?: string | null;
  as_of?: string;
  gaps?: Array<{ completed: string; blocked: string; impact: string; resume: string }>;
}

export interface RsiCoverageMatrixProps {
  coverage?: CoverageSnapshot | null;
  defaultField?: string;
  onSelectPoint?: (field: string, point: CoveragePoint) => void;
  loading?: boolean;
  error?: string;
  onRetry?: () => void;
}

export type CoverageCellTone = 'ready' | 'warning' | 'danger' | 'empty';

export interface FieldProvenanceMeta {
  key: 'realtime_captured' | 'historical_vintage' | 'post_hoc_export_unverified' | 'mixed' | 'unknown';
  label: string;
  tone: Tone;
}

const REASON_LABELS: Record<string, string> = {
  incomplete_period: '当期尚未完结',
  missing_binding: '未绑定月度数据源',
  missing_target_binding: '未绑定迁移目标市场数据',
  frequency_mismatch: '绑定频率非月频',
  identity_mismatch: '标的或期间口径不符',
  after_cutoff: '可见时间晚于月末截止点',
  after_project_cutoff: '晚于项目冻结时点',
  unknown_time: '缺少可见时间戳',
  inconsistent_time: '时点链条不一致',
  observed_date_out_of_period: '观测交易日不在当月',
  post_hoc_export_unverified: '事后导出未经原始时点核验',
  realtime_capture_required: '前向期必须实时采集',
  missing_evidence: '缺少数据值或依据引用',
  reader_failed: '数据源读取失败',
  access_denied: '缺少数据读取权限',
  sample: '隔离样例数据',
};

const MONTHS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] as const;

export function formatCoverageReason(reason?: string | null): string {
  if (!reason) return '--';
  return REASON_LABELS[reason] || reason;
}

export function classifyFieldProvenance(points: readonly CoveragePoint[]): FieldProvenanceMeta {
  const hasUnverifiedPostHoc = points.some(
    (point) =>
      point.reason === 'post_hoc_export_unverified' ||
      (point.post_hoc_export_unverified === true && point.post_hoc_acknowledged !== true),
  );
  if (hasUnverifiedPostHoc) {
    return { key: 'post_hoc_export_unverified', label: '事后导出未核验', tone: 'warning' };
  }

  const modes = new Set<string>();
  for (const point of points) {
    if (point.provenance_mode) modes.add(point.provenance_mode);
  }
  if (modes.size === 1 && modes.has('realtime_captured')) {
    return { key: 'realtime_captured', label: '实时采集', tone: 'success' };
  }
  if (modes.size === 1 && modes.has('historical_vintage')) {
    return { key: 'historical_vintage', label: '历史版本', tone: 'info' };
  }
  if (modes.size > 1) {
    return { key: 'mixed', label: '混合来源', tone: 'neutral' };
  }
  return { key: 'unknown', label: '来源未标注', tone: 'neutral' };
}

export function classifyCoverageCellTone(point?: CoveragePoint | null): CoverageCellTone {
  if (!point) return 'empty';
  const unverifiedPostHoc =
    point.reason === 'post_hoc_export_unverified' ||
    (point.post_hoc_export_unverified === true && point.post_hoc_acknowledged !== true);
  if (point.status === 'ready' && !unverifiedPostHoc) return 'ready';
  if (point.status === 'pending' || unverifiedPostHoc) return 'warning';
  return 'danger';
}

export function buildCoverageTooltip(field: string, point: CoveragePoint): string {
  const statusLabel =
    point.status === 'ready' ? '可用' : point.status === 'pending' ? '待完结' : '阻断/缺失';
  const obsDate = point.observed_trading_date || '--';
  const availableAt = point.available_at || point.visible_at || '--';
  const valueText =
    typeof point.value === 'number' && Number.isFinite(point.value) ? point.value.toFixed(4) : '--';
  const reasonText =
    point.status !== 'ready' || point.post_hoc_export_unverified
      ? formatCoverageReason(point.reason || (point.post_hoc_export_unverified ? 'post_hoc_export_unverified' : ''))
      : point.provenance_mode === 'historical_vintage'
        ? '历史版本已核验'
        : '实时采集';

  return [
    `${field} · ${point.period}（${statusLabel}）`,
    `观测交易日: ${obsDate}`,
    `available_at: ${availableAt}`,
    `数值: ${valueText}`,
    `说明: ${reasonText}`,
  ].join(' | ');
}

export function buildYearMonthGrid(points: readonly CoveragePoint[]): {
  years: string[];
  cellsByYear: Record<string, Record<number, CoveragePoint>>;
} {
  const cellsByYear: Record<string, Record<number, CoveragePoint>> = {};
  for (const point of points) {
    const match = /^(\d{4})-(\d{2})$/.exec(point.period || '');
    if (!match) continue;
    const year = match[1];
    const month = Number(match[2]);
    if (!cellsByYear[year]) cellsByYear[year] = {};
    cellsByYear[year][month] = point;
  }
  return {
    years: Object.keys(cellsByYear).sort(),
    cellsByYear,
  };
}

function formatCellShortValue(point?: CoveragePoint): string {
  if (!point) return '--';
  const tone = classifyCoverageCellTone(point);
  if (tone === 'ready') {
    return typeof point.value === 'number' && Number.isFinite(point.value) ? point.value.toFixed(2) : '可用';
  }
  if (tone === 'warning') return '待核';
  return '缺';
}

export function RsiCoverageMatrix({
  coverage,
  defaultField,
  onSelectPoint,
  loading,
  error,
  onRetry,
}: RsiCoverageMatrixProps) {
  const fields = coverage?.fields ?? [];
  const [selectedFieldName, setSelectedFieldName] = useState<string>(defaultField || fields[0]?.field || '');
  const [inspectedPoint, setInspectedPoint] = useState<CoveragePoint | null>(null);

  useEffect(() => {
    if (!fields.length) return;
    if (!fields.some((item) => item.field === selectedFieldName)) {
      setSelectedFieldName(defaultField && fields.some((f) => f.field === defaultField) ? defaultField : fields[0].field);
    }
  }, [fields, defaultField, selectedFieldName]);

  const activeField = useMemo(
    () => fields.find((item) => item.field === selectedFieldName) || fields[0] || null,
    [fields, selectedFieldName],
  );

  const grid = useMemo(
    () => buildYearMonthGrid(activeField?.points ?? []),
    [activeField],
  );

  useEffect(() => {
    setInspectedPoint(null);
  }, [activeField?.field]);

  if (loading && !coverage) {
    return <StateView variant="loading" layout="table" title="正在核验 60 月数据覆盖矩阵…" />;
  }

  if (error) {
    return (
      <StateView
        variant="error"
        title="数据覆盖核验读取失败"
        action={onRetry ? <Button size="sm" onClick={onRetry}>重试</Button> : undefined}
      >
        {error}
      </StateView>
    );
  }

  if (!coverage || !fields.length || !activeField) {
    return (
      <StateView variant="empty" title="尚无数据覆盖矩阵">
        请先在原文证据页完成确认并执行「检查数据」，以生成逐月覆盖与缺口诊断。
      </StateView>
    );
  }

  const activeProvenance = classifyFieldProvenance(activeField.points);

  return (
    <section
      className="rsi-m2-section"
      aria-label="M2-B 数据覆盖缺口矩阵"
      data-rsi-coverage-matrix=""
    >
      <div className="rsi-m2-header">
        <div className="rsi-m2-header-copy">
          <h3 className="rsi-m2-title">月度数据覆盖与缺口矩阵</h3>
          <p className="rsi-m2-subtitle">
            {[
              coverage.input_market ? `标的 ${coverage.input_market}` : '',
              coverage.target_market ? `迁移目标 ${coverage.target_market}` : '',
              coverage.start_month && coverage.end_month
                ? `窗口 ${coverage.start_month} 至 ${coverage.end_month}`
                : '',
            ]
              .filter(Boolean)
              .join(' · ') || '按原文冻结窗口逐月核验'}
          </p>
        </div>
        <Badge
          tone={
            coverage.status === 'complete'
              ? 'success'
              : coverage.status === 'partial'
                ? 'warning'
                : 'danger'
          }
        >
          {coverage.status === 'complete' ? '窗口完整' : coverage.status === 'partial' ? '部分缺口' : '数据阻断'}
        </Badge>
      </div>

      {/* KPI Strip: flat horizontal layout, zero vertical dividers */}
      <div className="rsi-kpi-strip" role="tablist" aria-label="覆盖字段概览">
        {fields.map((fieldItem) => {
          const prov = classifyFieldProvenance(fieldItem.points);
          const isSelected = fieldItem.field === activeField.field;
          const pct =
            fieldItem.expected > 0
              ? `${((fieldItem.available / fieldItem.expected) * 100).toFixed(1)}%`
              : '--';
          return (
            <button
              key={fieldItem.field}
              type="button"
              role="tab"
              aria-selected={isSelected}
              className="rsi-kpi-item"
              data-coverage-kpi={fieldItem.field}
              data-selected={isSelected ? 'true' : undefined}
              onClick={() => setSelectedFieldName(fieldItem.field)}
            >
              <div className="rsi-kpi-head">
                <span className="rsi-kpi-field">{fieldItem.field}</span>
                <Badge tone={prov.tone} data-provenance={prov.key}>
                  {prov.label}
                </Badge>
              </div>
              <div className="rsi-kpi-metric">
                <span className="rsi-kpi-ratio">
                  {fieldItem.available} / {fieldItem.expected}
                </span>
                <span className="rsi-kpi-missing" data-has-missing={fieldItem.missing > 0 ? 'true' : undefined}>
                  {fieldItem.missing > 0 ? `缺 ${fieldItem.missing} 期` : '无缺口'} · {pct}
                </span>
              </div>
            </button>
          );
        })}
      </div>

      {activeProvenance.key === 'post_hoc_export_unverified' ? (
        <StatusBanner tone="warning" title="事后导出数据待核验">
          字段 {activeField.field} 存在未经原始时点核验的事后导出记录（post_hoc_export_unverified），系统已按规则默认阻断。
        </StatusBanner>
      ) : null}

      <div className="rsi-matrix-toolbar">
        <span className="rsi-m2-subtitle">
          当前字段：{activeField.field} · 悬停或点击月份格查看观测交易日、available_at 与缺口原因
        </span>
        <div className="rsi-matrix-legend" aria-label="矩阵图例">
          <span className="rsi-matrix-swatch-item">
            <span className="rsi-matrix-swatch" data-tone="ready" aria-hidden="true" />
            可用
          </span>
          <span className="rsi-matrix-swatch-item">
            <span className="rsi-matrix-swatch" data-tone="warning" aria-hidden="true" />
            待核/未验
          </span>
          <span className="rsi-matrix-swatch-item">
            <span className="rsi-matrix-swatch" data-tone="danger" aria-hidden="true" />
            缺口/阻断
          </span>
        </div>
      </div>

      <div className="market-table-scroll" tabIndex={0} role="region" aria-label={`${activeField.field} 年份月份覆盖矩阵`}>
        <table className="rsi-matrix-table">
          <thead>
            <tr>
              <th scope="col" className="rsi-matrix-year">年份</th>
              {MONTHS.map((m) => (
                <th key={m} scope="col">
                  {String(m).padStart(2, '0')}月
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {grid.years.map((year) => (
              <tr key={year}>
                <th scope="row" className="rsi-matrix-year">{year}</th>
                {MONTHS.map((m) => {
                  const point = grid.cellsByYear[year]?.[m];
                  const tone = classifyCoverageCellTone(point);
                  const periodKey = `${year}-${String(m).padStart(2, '0')}`;
                  if (!point) {
                    return (
                      <td key={periodKey}>
                        <span
                          className="rsi-matrix-cell"
                          data-tone="empty"
                          data-coverage-cell={periodKey}
                        >
                          --
                        </span>
                      </td>
                    );
                  }
                  const tooltip = buildCoverageTooltip(activeField.field, point);
                  const isSelectedCell = inspectedPoint?.period === point.period;
                  return (
                    <td key={periodKey}>
                      <button
                        type="button"
                        className="rsi-matrix-cell"
                        data-tone={tone}
                        data-coverage-cell={periodKey}
                        data-selected={isSelectedCell ? 'true' : undefined}
                        data-tooltip={tooltip}
                        aria-label={tooltip}
                        onClick={() => {
                          setInspectedPoint(point);
                          onSelectPoint?.(activeField.field, point);
                        }}
                      >
                        {formatCellShortValue(point)}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {inspectedPoint ? (
        <div className="rsi-matrix-inspector" data-coverage-inspector={inspectedPoint.period}>
          <strong>
            {activeField.field} · {inspectedPoint.period}
          </strong>
          <div className="rsi-matrix-inspector-meta">
            <span>观测交易日：{inspectedPoint.observed_trading_date || '--'}</span>
            <span className="rsi-m2-num-inline">
              available_at：{inspectedPoint.available_at || inspectedPoint.visible_at || '--'}
            </span>
            <span className="rsi-m2-num-inline">
              数值：
              {typeof inspectedPoint.value === 'number' && Number.isFinite(inspectedPoint.value)
                ? inspectedPoint.value.toFixed(4)
                : '--'}
            </span>
            <span>原因：{formatCoverageReason(inspectedPoint.reason)}</span>
          </div>
        </div>
      ) : null}
    </section>
  );
}
