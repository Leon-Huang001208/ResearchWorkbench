import React from 'react';
import type { MarketTableColumn, MarketTableRow } from '../workspace-types';
import { sanitizeHref } from './asset-workspace-helpers';

export function AssetTable({
  columns,
  rows,
  ariaLabel,
}: {
  columns: MarketTableColumn[];
  rows: MarketTableRow[];
  ariaLabel?: string;
}) {
  if (!rows.length) return <div className="asset-empty-inline">暂无明细</div>;
  return (
    <div
      className="market-table-scroll"
      tabIndex={0}
      role="region"
      aria-label={ariaLabel || '资产明细表格'}
    >
      <table className="market-table">
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col.key} scope="col" className={col.align === 'right' ? 'is-num' : undefined}>
                {col.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} data-row-id={row.id} data-symbol={row.symbol}>
              {columns.map((col, idx) => {
                const value = row.cells[col.key] ?? '—';
                const tone = row.toneMap?.[col.key];
                const toneClass = tone && tone !== 'flat' ? ` tone-${tone}` : '';
                const safeRowHref = idx === 0 ? sanitizeHref(row.href) : null;
                return (
                  <td key={col.key} className={`${col.align === 'right' ? 'is-num' : ''}${toneClass}`}>
                    {safeRowHref ? (
                      <a
                        className="market-row-link"
                        href={safeRowHref}
                        target={/^https?:/i.test(safeRowHref) ? '_blank' : undefined}
                        rel={/^https?:/i.test(safeRowHref) ? 'noopener noreferrer' : undefined}
                      >
                        {value}
                      </a>
                    ) : (
                      value
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
