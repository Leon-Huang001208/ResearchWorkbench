import { btDeltaToneClass, btFormatNumber, btFormatSignedDelta } from './backtestRuntime';
import type { BacktestVehicleOption, CompareEtfItem } from './backtestTypes';

export function BacktestSummaryParamsStrip({
  summaryVehicleLabel,
  summaryCapitalText,
  feeBps,
  slippageBps,
  fillBasis,
  includeDividends,
}: {
  summaryVehicleLabel: string;
  summaryCapitalText: string;
  feeBps: string;
  slippageBps: string;
  fillBasis: 'open' | 'close';
  includeDividends: boolean;
}) {
  return (
    <>
      <strong className="rsi-m5-summary-vehicle">{summaryVehicleLabel}</strong>
      <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
      <span className="rsi-num-inline">初始 {summaryCapitalText}</span>
      <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
      <span className="rsi-num-inline">费率 {feeBps || '0'} bps</span>
      <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
      <span className="rsi-num-inline">滑点 {slippageBps || '0'} bps</span>
      <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
      <span>{fillBasis === 'close' ? '收盘价' : '开盘价'}</span>
      <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
      <span>{includeDividends ? '含分红' : '不含分红'}</span>
    </>
  );
}

export function BacktestCompareToggleItems({
  candidates,
  selectedSymbols,
  comparing,
  onToggle,
}: {
  candidates: BacktestVehicleOption[];
  selectedSymbols: string[];
  comparing: boolean;
  onToggle: (symbol: string) => void;
}) {
  return (
    <>
      {candidates.map((item) => {
        const isSelected = selectedSymbols.includes(item.symbol);
        return (
          <button
            key={item.symbol}
            type="button"
            className="rsi-m5-compare-toggle"
            aria-pressed={isSelected}
            data-selected={isSelected ? 'true' : undefined}
            data-rsi-m5-compare-toggle={item.symbol}
            disabled={comparing || (!isSelected && selectedSymbols.length >= 5)}
            onClick={() => onToggle(item.symbol)}
          >
            <span className="rsi-num-inline">{item.symbol}</span>
            <span className="rsi-m5-compare-toggle-name">{item.name}</span>
          </button>
        );
      })}
    </>
  );
}

export function BacktestCompareRowCells({
  row,
  isCurrent,
  isBest,
}: {
  row: CompareEtfItem;
  isCurrent: boolean;
  isBest: boolean;
}) {
  return (
    <>
      <td>
        <div className="rsi-m5-compare-symbol-cell">
          <span className="rsi-m5-compare-symbol rsi-num-inline">{row.symbol}</span>
          <span
            className="rsi-m5-compare-name rsi-ellipsis"
            data-tooltip={row.error ? `${row.name} · ${row.error}` : row.name}
          >
            {row.name}
          </span>
          {isBest ? <span className="rsi-m5-compare-flag rsi-num-pos">最优</span> : null}
          {isCurrent ? <span className="rsi-m5-compare-flag">当前</span> : null}
          {!row.eligible ? (
            <span
              className="rsi-m5-compare-flag rsi-num-warning"
              data-tooltip={row.error || '不可交易或缺少有效行情'}
            >
              不可用
            </span>
          ) : null}
        </div>
      </td>
      <td className={`rsi-num ${btDeltaToneClass(row.cumulative_return_pct)}`}>
        {btFormatSignedDelta(row.cumulative_return_pct, 2, '%')}
      </td>
      <td className={`rsi-num ${btDeltaToneClass(row.cagr_pct)}`}>
        {btFormatSignedDelta(row.cagr_pct, 2, '%')}
      </td>
      <td className={`rsi-num ${btDeltaToneClass(row.max_drawdown_pct)}`}>
        {btFormatSignedDelta(row.max_drawdown_pct, 2, '%')}
      </td>
      <td className="rsi-num">{btFormatNumber(row.sharpe_zero_rf, 2)}</td>
      <td className={`rsi-num ${btDeltaToneClass(row.tracking_diff_pct)}`}>
        {btFormatSignedDelta(row.tracking_diff_pct, 2, '%')}
      </td>
      <td className="rsi-num">{`${row.trade_count} / ${row.restricted_count}`}</td>
    </>
  );
}
