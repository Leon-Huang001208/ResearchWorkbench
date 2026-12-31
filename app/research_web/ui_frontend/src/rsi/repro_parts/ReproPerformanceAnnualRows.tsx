import {
  reproFormatKpiPct,
  reproFormatSensitivityVal,
  reproFormatSignedReturnPct,
  reproFormatTargetPct,
  reproSignedReturnToneClass,
} from './reproFormatters';
import type {
  ReproductionAnnualReturn,
  SensitivityCellView,
  SensitivityGridModel,
} from './reproTypes';

export function ReproAnnualReturnRows({ rows }: { rows: ReproductionAnnualReturn[] }) {
  return (
    <>
      {rows.map((yr) => (
        <tr key={yr.year} data-annual-year={yr.year}>
          <td className="rsi-m2-num-inline">{yr.year}</td>
          <td className="is-num">{yr.months}</td>
          <td className={`is-num ${reproSignedReturnToneClass(yr.strategy_return)}`.trim()}>
            {reproFormatSignedReturnPct(yr.strategy_return)}
          </td>
          <td className={`is-num ${reproSignedReturnToneClass(yr.benchmark_return)}`.trim()}>
            {reproFormatSignedReturnPct(yr.benchmark_return)}
          </td>
          <td className={`is-num ${reproSignedReturnToneClass(yr.excess_return)}`.trim()}>
            {reproFormatSignedReturnPct(yr.excess_return)}
          </td>
          <td className="is-num">{reproFormatTargetPct(yr.avg_weight)}</td>
        </tr>
      ))}
    </>
  );
}

export function ReproSensitivityMatrixRows({
  sensitivityModel,
  selectedCell,
  onSelectCell,
}: {
  sensitivityModel: SensitivityGridModel;
  selectedCell: SensitivityCellView | null;
  onSelectCell: (key: string) => void;
}) {
  return (
    <>
      {sensitivityModel.rows.map((row) => (
        <tr key={row.window} data-sens-window={row.window}>
          <th scope="row" className="rsi-sens-row-head">
            {row.label}
          </th>
          {row.cells.map((cell) => {
            const isSelected = Boolean(
              selectedCell &&
                selectedCell.window === cell.window &&
                selectedCell.threshold === cell.threshold,
            );
            return (
              <td key={`${cell.window}-${cell.threshold}`}>
                <button
                  type="button"
                  className="rsi-sens-cell"
                  data-rsi-sens-cell={`${cell.window}x${cell.threshold}`}
                  data-tone={cell.tone}
                  data-intensity={String(cell.intensity)}
                  data-baseline={cell.isBaseline ? 'true' : undefined}
                  data-best={cell.isBest ? 'true' : undefined}
                  data-selected={isSelected ? 'true' : undefined}
                  data-tooltip={cell.tooltip}
                  disabled={!cell.eligible}
                  onClick={() => onSelectCell(`${cell.window}:${cell.threshold}`)}
                >
                  {cell.formatted}
                </button>
              </td>
            );
          })}
        </tr>
      ))}
    </>
  );
}

export function ReproSensitivityInspectorCopy({
  selectedCell,
}: {
  selectedCell: SensitivityCellView | null;
}) {
  if (!selectedCell?.raw) {
    return <span className="rsi-m2-subtitle">当前网格无可套用的有效参数组合。</span>;
  }
  return (
    <span className="rsi-sens-inspector-copy rsi-m2-num-inline">
      已选 {selectedCell.window} 月 × {selectedCell.threshold}% 分位 · 年化超额{' '}
      {reproFormatSensitivityVal('excess_cagr_pct', selectedCell.raw.excess_cagr_pct)} · CAGR{' '}
      {reproFormatSensitivityVal('cagr_pct', selectedCell.raw.cagr_pct)} · 最大回撤{' '}
      {reproFormatSensitivityVal('max_drawdown_pct', selectedCell.raw.max_drawdown_pct)} · 夏普{' '}
      {reproFormatSensitivityVal('sharpe_zero_rf', selectedCell.raw.sharpe_zero_rf)} · 均仓{' '}
      {reproFormatKpiPct(selectedCell.raw.avg_weight_pct)}
    </span>
  );
}
