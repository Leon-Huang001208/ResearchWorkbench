import { FinGPTInteractiveChart } from '../../../FinGPTInteractiveChart';
import { ShellIcon } from '../../../icons';
import {
  buildInteractiveChartSpecFromBlock,
  formatChartCellDisplay,
  type RenderBlock,
} from './reader-blocks';
import type { ReaderOfficeController } from './reader-office-state';
import { computeInlineDiffSegments, type OfficeChange, type ReaderTrackChangeOp } from './reader-types';

type ChartTableBlock = Extract<RenderBlock, { kind: 'chart_table' }>;
type WordTableBlock = Extract<RenderBlock, { kind: 'word_table' }>;
type GenericTableBlock = Extract<RenderBlock, { kind: 'table' }>;

export function ReaderChartTableBlock({
  block,
  changes,
  group,
  filename,
  active,
  editingId,
  frozen,
  office,
  setEditingId,
}: {
  block: ChartTableBlock;
  changes: Record<string, OfficeChange>;
  group: string;
  filename: string;
  active: string;
  editingId: string | null;
  frozen: boolean;
  office: ReaderOfficeController;
  setEditingId: (id: string | null) => void;
}) {
  const chartSpec = buildInteractiveChartSpecFromBlock(
    block.series,
    block.rows,
    changes,
    block.inline || group === '正文' ? '' : group || filename,
  );
  const tableMarkup = (
    <div
      className="rwb-reader-word-table-wrap rwb-reader-chart-table-wrap"
      data-chart-data-table=""
    >
      <table className="rwb-reader-word-table rwb-reader-chart-table">
        <thead>
          <tr className="is-header-row">
            <th className="rwb-ctbl-cat-col">分类 / 项</th>
            {block.series.map((s) => {
              const titleItem = s.titleItem;
              const titleVal = titleItem ? changes[titleItem.id]?.value ?? titleItem.value : s.title;
              return (
                <th
                  key={s.seriesIndex}
                  className="rwb-ctbl-num-col"
                  onClick={() => titleItem && office.setActive(titleItem.id)}
                >
                  {titleVal || `系列 ${s.seriesIndex}`}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {block.rows.map((row) => {
            const catItem = row.catItem;
            const catRaw = catItem
              ? changes[catItem.id]?.value ?? catItem.value
              : `#${row.pointIndex + 1}`;
            const catDisplay = catItem
              ? formatChartCellDisplay(catRaw, catItem.kind, 'cat', '')
              : catRaw;
            const isEditingCat = Boolean(catItem && editingId === catItem.id && !frozen);
            return (
              <tr key={row.pointIndex}>
                <td
                  className={`rwb-ctbl-cat-col${catItem && active === catItem.id ? ' is-selected' : ''}`}
                  onClick={() => catItem && office.setActive(catItem.id)}
                  onDoubleClick={() => {
                    if (catItem && !frozen) {
                      office.setActive(catItem.id);
                      setEditingId(catItem.id);
                    }
                  }}
                >
                  {isEditingCat && catItem ? (
                    <input
                      className="rwb-reader-inline-cell"
                      autoFocus
                      value={catRaw}
                      onChange={(e) => office.patchChange(catItem.id, e.target.value)}
                      onBlur={() => setEditingId(null)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                      }}
                    />
                  ) : (
                    catDisplay
                  )}
                </td>
                {row.cells.map((cell, cIdx) => {
                  const sMeta = block.series[cIdx];
                  const item = cell.item;
                  const rawVal = item ? changes[item.id]?.value ?? item.value : '';
                  const displayVal = item
                    ? formatChartCellDisplay(rawVal, item.kind, 'val', sMeta?.title || '')
                    : '—';
                  const isEditingCell = Boolean(item && editingId === item.id && !frozen);
                  const isNeg = displayVal.startsWith('-');
                  const isPos = displayVal.startsWith('+');
                  return (
                    <td
                      key={cell.seriesIndex}
                      className={[
                        'rwb-ctbl-num-col',
                        'rwb-mono-num',
                        item && active === item.id ? 'is-selected' : '',
                        isPos ? 'is-pos' : '',
                        isNeg ? 'is-neg' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      data-tooltip={
                        item
                          ? `${sMeta?.title || ''} · 原始值 ${rawVal}${item.source ? ` · ${item.source}` : ''}`
                          : undefined
                      }
                      onClick={() => item && office.setActive(item.id)}
                      onDoubleClick={() => {
                        if (item && !frozen) {
                          office.setActive(item.id);
                          setEditingId(item.id);
                        }
                      }}
                    >
                      {isEditingCell && item ? (
                        <input
                          className="rwb-reader-inline-cell"
                          autoFocus
                          value={rawVal}
                          onChange={(e) => office.patchChange(item.id, e.target.value)}
                          onBlur={() => setEditingId(null)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                          }}
                        />
                      ) : (
                        displayVal
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  return (
    <div
      className={`rwb-reader-chart-bundle${block.inline ? ' is-inline' : ''}`}
      data-chart-bundle=""
      data-chart-anchor={block.chartPart}
    >
      {chartSpec && (
        <div className="rwb-reader-chart-visual" data-chart-visual="">
          <FinGPTInteractiveChart spec={chartSpec} compact={Boolean(block.inline)} />
        </div>
      )}
      {block.inline ? (
        <details className="rwb-re-collapse rwb-reader-inline-chart-data">
          <summary>
            <span>查看 / 编辑图表数据表（{block.rows.length} 项）</span>
            <ShellIcon name="chevronDown" />
          </summary>
          {tableMarkup}
        </details>
      ) : (
        tableMarkup
      )}
    </div>
  );
}

export function ReaderWordTableBlock({
  block,
  changes,
  active,
  editingId,
  frozen,
  replaceMap,
  office,
  setEditingId,
}: {
  block: WordTableBlock;
  changes: Record<string, OfficeChange>;
  active: string;
  editingId: string | null;
  frozen: boolean;
  replaceMap: Map<string, ReaderTrackChangeOp>;
  office: ReaderOfficeController;
  setEditingId: (id: string | null) => void;
}) {
  return (
    <div className="rwb-reader-word-table-wrap" data-word-table="">
      <table className="rwb-reader-word-table">
        <tbody>
          {block.rows.map((row) => (
            <tr key={row.rowIndex} className={row.rowIndex === 0 ? 'is-header-row' : undefined}>
              {row.cells.map((cell) => {
                const CellTag = row.rowIndex === 0 ? 'th' : 'td';
                const primary = cell.items[0];
                const isCellSelected = cell.items.some((it) => it.id === active);
                return (
                  <CellTag
                    key={cell.colIndex}
                    className={isCellSelected ? 'is-selected' : undefined}
                    onClick={() => primary && office.setActive(primary.id)}
                  >
                    {cell.items.map((cellItem) => {
                      const cellVal = changes[cellItem.id]?.value ?? cellItem.value;
                      const isEditingCell = editingId === cellItem.id && !frozen;
                      const cellReplaceOp = replaceMap.get(cellItem.id);
                      const cellDiff = cellReplaceOp
                        ? cellReplaceOp.diff_segments?.length
                          ? cellReplaceOp.diff_segments
                          : computeInlineDiffSegments(
                              cellReplaceOp.original_text ?? cellVal,
                              cellReplaceOp.new_text ?? '',
                            )
                        : null;
                      if (isEditingCell) {
                        return (
                          <input
                            key={cellItem.id}
                            className="rwb-reader-inline-cell"
                            autoFocus
                            value={cellVal}
                            onChange={(e) => office.patchChange(cellItem.id, e.target.value)}
                            onBlur={() => setEditingId(null)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                            }}
                          />
                        );
                      }
                      if (cellDiff) {
                        return (
                          <span key={cellItem.id} className="rwb-wtbl-line" data-inline-track-change="">
                            {cellDiff.map((seg, sIdx) =>
                              seg.op === 'del' ? (
                                <del key={sIdx} className="rwb-tc-del">
                                  {seg.text}
                                </del>
                              ) : seg.op === 'ins' ? (
                                <ins key={sIdx} className="rwb-tc-ins">
                                  {seg.text}
                                </ins>
                              ) : (
                                <span key={sIdx}>{seg.text}</span>
                              ),
                            )}
                          </span>
                        );
                      }
                      return (
                        <span
                          key={cellItem.id}
                          className="rwb-wtbl-line"
                          onDoubleClick={(e) => {
                            e.stopPropagation();
                            if (!frozen) {
                              office.setActive(cellItem.id);
                              setEditingId(cellItem.id);
                            }
                          }}
                        >
                          {cellVal}
                        </span>
                      );
                    })}
                  </CellTag>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ReaderGenericTableBlock({
  block,
  changes,
  active,
  editingId,
  frozen,
  office,
  setEditingId,
}: {
  block: GenericTableBlock;
  changes: Record<string, OfficeChange>;
  active: string;
  editingId: string | null;
  frozen: boolean;
  office: ReaderOfficeController;
  setEditingId: (id: string | null) => void;
}) {
  return (
    <div className="rwb-reader-table-wrap">
      <table className="rwb-reader-table">
        <tbody>
          {block.rows.map((row) => (
            <tr key={row.rowLabel}>
              {row.items.length === 1 ? (
                <>
                  <th>{row.items[0].label}</th>
                  <td
                    className={active === row.items[0].id ? 'is-selected' : ''}
                    onClick={() => office.setActive(row.items[0].id)}
                  >
                    {changes[row.items[0].id]?.value ?? row.items[0].value}
                  </td>
                </>
              ) : (
                row.items.map((cell) => {
                  const cellVal = changes[cell.id]?.value ?? cell.value;
                  const isEditingCell =
                    editingId === cell.id && !frozen && !['formula', 'readonly'].includes(cell.kind);
                  return (
                    <td
                      key={cell.id}
                      className={active === cell.id ? 'is-selected' : ''}
                      data-tooltip={cell.source ? `${cell.label} · 源: ${cell.source}` : cell.label}
                      onClick={() => office.setActive(cell.id)}
                      onDoubleClick={() => {
                        if (!frozen && !['formula', 'readonly'].includes(cell.kind)) {
                          office.setActive(cell.id);
                          setEditingId(cell.id);
                        }
                      }}
                    >
                      {isEditingCell ? (
                        <input
                          className="rwb-reader-inline-cell"
                          autoFocus
                          value={cellVal}
                          onChange={(e) => office.patchChange(cell.id, e.target.value)}
                          onBlur={() => setEditingId(null)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                          }}
                        />
                      ) : (
                        <span>{cellVal}</span>
                      )}
                    </td>
                  );
                })
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
