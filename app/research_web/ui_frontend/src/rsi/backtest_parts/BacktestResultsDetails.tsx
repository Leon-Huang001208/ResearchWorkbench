import {
  EVENT_KIND_LABELS,
  btDeltaToneClass,
  btFormatNumber,
  btFormatReturnPct,
  btFormatSignedDelta,
  btIsFinite,
} from './backtestRuntime';
import type {
  AttributionRow,
  BacktestPreview,
  BacktestVehicleOption,
  UnfilledEventNotice,
} from './backtestTypes';

export function BacktestVehicleMetaStrip({
  totalVehicles,
  selectedVehicle,
}: {
  totalVehicles: number;
  selectedVehicle: BacktestVehicleOption;
}) {
  return (
    <div className="rsi-m5-meta-strip" data-rsi-m5-vehicle-meta="">
      <span className="rsi-m5-meta-item">
        PIT 湖可用 <strong className="rsi-num-inline">{totalVehicles} 只载体</strong>
      </span>
      <span className="rsi-m5-meta-item">
        上市日 <strong className="rsi-num-inline">{selectedVehicle.listed_at || '--'}</strong>
      </span>
      <span className="rsi-m5-meta-item">
        日线覆盖{' '}
        <strong className="rsi-num-inline">
          {selectedVehicle.bar_start || '--'} .. {selectedVehicle.bar_end || '--'} (
          {btFormatNumber(selectedVehicle.bar_count, 0)} 条)
        </strong>
      </span>
      <span className="rsi-m5-meta-item">
        净值记录 <strong className="rsi-num-inline">{btFormatNumber(selectedVehicle.nav_count, 0)}</strong>
      </span>
      <span className="rsi-m5-meta-item">
        每手份额 <strong className="rsi-num-inline">{btFormatNumber(selectedVehicle.lot, 0)}</strong>
      </span>
      <span className="rsi-m5-meta-item">
        币种 <strong>{selectedVehicle.currency || '--'}</strong>
      </span>
    </div>
  );
}

export function BacktestThreeColContent({
  activePreview,
  activeInitialCash,
  selectedVehicle,
  accountId,
}: {
  activePreview: BacktestPreview;
  activeInitialCash: number | null;
  selectedVehicle: BacktestVehicleOption | null;
  accountId: string;
}) {
  return (
    <>
      <div className="rsi-m5-summary-col">
        <div className="rsi-m5-summary-label">
          <span>理论策略</span>
          <span
            className={btDeltaToneClass(
              btIsFinite(activePreview.theory?.nav) && btIsFinite(activeInitialCash)
                ? activePreview.theory.nav - activeInitialCash
                : null,
            )}
          >
            <span className="rsi-num-inline">
              {btFormatReturnPct(activePreview.theory?.nav, activeInitialCash)}
            </span>
          </span>
        </div>
        <div className="rsi-m5-summary-value">{btFormatNumber(activePreview.theory?.nav, 2)}</div>
        <div className="rsi-m5-summary-meta">
          <span>同期指数基准</span>
          <span className="rsi-num">{btFormatNumber(activePreview.theory?.index_nav, 2)}</span>
        </div>
      </div>

      <div className="rsi-m5-summary-col">
        <div className="rsi-m5-summary-label">
          <span>投资载体 · {activePreview.vehicle?.symbol || selectedVehicle?.symbol || '--'}</span>
          <span
            className={btDeltaToneClass(
              btIsFinite(activePreview.vehicle?.nav) && btIsFinite(activeInitialCash)
                ? activePreview.vehicle.nav - activeInitialCash
                : null,
            )}
          >
            <span className="rsi-num-inline">
              {btFormatReturnPct(activePreview.vehicle?.nav, activeInitialCash)}
            </span>
          </span>
        </div>
        <div className="rsi-m5-summary-value">{btFormatNumber(activePreview.vehicle?.nav, 2)}</div>
        <div className="rsi-m5-summary-meta">
          <span>跟踪差额</span>
          <span className={`rsi-num ${btDeltaToneClass(activePreview.differences?.tracking)}`}>
            {btFormatSignedDelta(activePreview.differences?.tracking, 2)}
          </span>
        </div>
      </div>

      <div className="rsi-m5-summary-col">
        <div className="rsi-m5-summary-label">
          <span>个人账户 · {activePreview.account?.id || accountId || '--'}</span>
          <span
            className={btDeltaToneClass(
              btIsFinite(activePreview.account?.nav) && btIsFinite(activeInitialCash)
                ? activePreview.account.nav - activeInitialCash
                : null,
            )}
          >
            <span className="rsi-num-inline">
              {btFormatReturnPct(activePreview.account?.nav, activeInitialCash)}
            </span>
          </span>
        </div>
        <div className="rsi-m5-summary-value">{btFormatNumber(activePreview.account?.nav, 2)}</div>
        <div className="rsi-m5-summary-meta">
          <span>账户 vs 理论差额</span>
          <span className={`rsi-num ${btDeltaToneClass(activePreview.differences?.account_vs_theory)}`}>
            {btFormatSignedDelta(activePreview.differences?.account_vs_theory, 2)}
          </span>
        </div>
      </div>
    </>
  );
}

export function BacktestAttributionAndUnfilled({
  activeInitialCash,
  attributionRows,
  unfilledNotices,
}: {
  activeInitialCash: number | null;
  attributionRows: AttributionRow[];
  unfilledNotices: UnfilledEventNotice[];
}) {
  return (
    <>
      <div className="rsi-m5m7-subblock">
        <div className="rsi-m5m7-subhead">
          <h3>六维账户归因明细</h3>
          <span className="rsi-m5m7-subtitle">
            初始本金 <span className="rsi-num-inline">{btFormatNumber(activeInitialCash, 2)}</span>
          </span>
        </div>
        <div className="rsi-m5m7-table-scroll">
          <table className="rsi-m5m7-table" data-rsi-m5-attribution="">
            <thead>
              <tr>
                <th>归因项</th>
                <th className="rsi-num">账本数值</th>
                <th className="rsi-num">变动 / 归因差额</th>
                <th>口径说明</th>
              </tr>
            </thead>
            <tbody>
              {attributionRows.map((row) => (
                <tr key={row.key} data-rsi-attr-row={row.key}>
                  <td>{row.label}</td>
                  <td className="rsi-num">
                    {row.unit === 'shares'
                      ? btFormatNumber(row.value, 0)
                      : row.unit === 'rate'
                        ? btFormatNumber(row.value, 4)
                        : btFormatNumber(row.value, 2)}
                  </td>
                  <td className={`rsi-num ${btDeltaToneClass(row.delta)}`}>
                    {btFormatSignedDelta(row.delta, 2)}
                  </td>
                  <td>
                    <span className="rsi-ellipsis" data-tooltip={row.note}>
                      {row.note}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {unfilledNotices.length > 0 ? (
        <div className="rsi-m5m7-subblock" data-rsi-m5-unfilled="">
          <div className="rsi-m5m7-subhead">
            <h3>未成交 / 停牌 / 限价拦截记录 ({unfilledNotices.length})</h3>
          </div>
          <div className="rsi-m5m7-table-scroll">
            <table className="rsi-m5m7-table">
              <thead>
                <tr>
                  <th>日期</th>
                  <th>事件</th>
                  <th>拦截原因</th>
                </tr>
              </thead>
              <tbody>
                {unfilledNotices.map((notice, idx) => (
                  <tr key={`${notice.date}-${idx}`}>
                    <td className="rsi-num-inline">{notice.date}</td>
                    <td>{EVENT_KIND_LABELS[notice.kind] || notice.kind}</td>
                    <td>
                      <span className="rsi-ellipsis" data-tooltip={notice.reason}>
                        {notice.reason}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </>
  );
}
