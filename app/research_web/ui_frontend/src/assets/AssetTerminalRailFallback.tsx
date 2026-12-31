import React from 'react';
import type { AssetWorkspaceProps } from '../workspace-types';
import type { AssetTerminalSnapshot } from './asset-workspace-helpers';

export function AssetTerminalRailFallback({
  terminalSnapshot,
  topicTabs,
  onSelectTopic,
}: {
  terminalSnapshot: AssetTerminalSnapshot;
  topicTabs: AssetWorkspaceProps['topicTabs'];
  onSelectTopic?: AssetWorkspaceProps['onSelectTopic'];
}) {
  return (
    <>
      {terminalSnapshot.returns?.length ? (
        <div className="asset-rail-section asset-rail-returns" aria-label="区间涨跌幅">
          {terminalSnapshot.returns.map((item) => (
            <div key={item.label} className="asset-rail-return-cell">
              <span className="asset-rail-k">{item.label}</span>
              <strong className={`asset-rail-v${item.tone && item.tone !== 'flat' ? ` tone-${item.tone}` : ''}`}>
                {item.value}
              </strong>
            </div>
          ))}
        </div>
      ) : null}

      {terminalSnapshot.quoteCells?.length ? (
        <div className="asset-rail-section asset-rail-kv" aria-label="盘口与行情指标">
          {terminalSnapshot.quoteCells.map((cell) => (
            <div key={cell.label} className="asset-rail-kv-row">
              <span className="asset-rail-k">{cell.label}</span>
              <strong className={`asset-rail-v${cell.tone && cell.tone !== 'flat' ? ` tone-${cell.tone}` : ''}`}>
                {cell.value}
              </strong>
            </div>
          ))}
        </div>
      ) : null}

      {terminalSnapshot.financialMatrix ? (
        <div className="asset-rail-section asset-rail-fin" aria-label="核心财务摘要">
          <div className="asset-rail-sec-head">
            <span>财务摘要</span>
            <button
              type="button"
              className="asset-rail-link"
              onClick={() => {
                if (onSelectTopic) onSelectTopic('financials');
                else {
                  const finTab = topicTabs.find((t) => t.id === 'financials');
                  if (finTab?.href && globalThis.location) globalThis.location.hash = finTab.href;
                }
              }}
            >
              明细 ↗
            </button>
          </div>
          <table className="asset-rail-fin-table">
            <thead>
              <tr>
                <th scope="col">指标</th>
                {terminalSnapshot.financialMatrix.periods.map((p) => (
                  <th key={p} scope="col">
                    {p}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {terminalSnapshot.financialMatrix.rows.map((row) => {
                const isOverseasAmountRow = Boolean(
                  terminalSnapshot.financialMatrix?.overseas &&
                    (row.label === '营业收入' || row.label === '净利润' || row.label === '归母净利'),
                );
                return (
                  <tr key={row.label}>
                    <td>{row.label}</td>
                    {row.values.map((val, idx) => (
                      <td
                        key={`${row.label}-${idx}`}
                        data-tooltip={
                          isOverseasAmountRow && val !== '--' ? `来源原值 ${val}（金额单位待核）` : undefined
                        }
                      >
                        {val}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
          {terminalSnapshot.financialMatrix.unitNotice ? (
            <div className="rwb-wr-fin-note" role="note">
              {terminalSnapshot.financialMatrix.unitNotice}
            </div>
          ) : null}

          {terminalSnapshot.miniBars?.length ? (
            <div className="asset-rail-bars-wrap">
              <div className="asset-rail-bars-legend">
                <span className="legend-rev">营业总收入</span>
                <span className="legend-profit">
                  {terminalSnapshot.financialMatrix.overseas ? '净利润' : '归母净利润'}
                </span>
              </div>
              <div className="asset-rail-bars" role="img" aria-label="近六期营收与净利润趋势">
                {terminalSnapshot.miniBars.map((bar) => (
                  <div
                    key={bar.label}
                    className="asset-rail-bar-col"
                    data-tooltip={`${bar.label}｜营收 ${bar.revenueText}｜${terminalSnapshot.financialMatrix?.overseas ? '净利' : '归母净利'} ${bar.profitText}${terminalSnapshot.financialMatrix?.overseas ? '（金额单位待核）' : ''}`}
                  >
                    <div className="asset-rail-bar-pair">
                      <span className="asset-bar-rev" style={{ height: `${bar.revPct}%` }} />
                      <span
                        className={`asset-bar-profit${bar.profitNegative ? ' is-neg' : ''}`}
                        style={{ height: `${bar.profitPct}%` }}
                      />
                    </div>
                    <span className="asset-rail-bar-lbl">{bar.label}</span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {terminalSnapshot.profileRows?.length ? (
        <div className="asset-rail-section asset-rail-profile" aria-label="公司概况">
          {terminalSnapshot.profileRows.map((row) => (
            <div key={row.label} className="asset-rail-profile-row">
              <span className="asset-rail-k">{row.label}</span>
              <span className="asset-rail-pv" data-tooltip={row.value}>
                {row.value}
              </span>
            </div>
          ))}
        </div>
      ) : null}
    </>
  );
}
