import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, notifyToast } from './components';
import { FileTypeIcon } from './FileTypeIcon';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type {
  FilePreviewResponse,
  SpreadsheetGrid,
  SpreadsheetGridCell,
  SpreadsheetMergedCell,
} from './fingpt-m2-types';

const SAFE_HEX_RE = /^#[0-9a-fA-F]{6}$/;
const NUMERIC_CELL_RE =
  /^[+-]?(?:¥|￥|\$|€|£|HK\$|US\$)?\s*[\d,]+(?:\.\d+)?(?:\s*(?:%|‰|bp|bps|x|X|倍|亿|万|元|美元|港元|股|手))?$/;

export function indexToExcelCol(index: number): string {
  let n = Math.max(0, Math.floor(index));
  let out = '';
  do {
    out = String.fromCharCode(65 + (n % 26)) + out;
    n = Math.floor(n / 26) - 1;
  } while (n >= 0);
  return out;
}

export function safeHexColor(value?: string | null): string | undefined {
  if (typeof value !== 'string') return undefined;
  const trimmed = value.trim();
  return SAFE_HEX_RE.test(trimmed) ? trimmed : undefined;
}

export function contrastInkForHex(bgHex: string): string {
  const r = parseInt(bgHex.slice(1, 3), 16);
  const g = parseInt(bgHex.slice(3, 5), 16);
  const b = parseInt(bgHex.slice(5, 7), 16);
  const luma = 0.299 * r + 0.587 * g + 0.114 * b;
  return luma < 142 ? '#f4f4f5' : '#111114';
}

export function shouldDeferFgToThemeText(fgHex: string): boolean {
  const r = parseInt(fgHex.slice(1, 3), 16);
  const g = parseInt(fgHex.slice(3, 5), 16);
  const b = parseInt(fgHex.slice(5, 7), 16);
  const luma = 0.299 * r + 0.587 * g + 0.114 * b;
  const chroma = Math.max(r, g, b) - Math.min(r, g, b);
  return (luma < 96 && chroma < 28) || (luma > 210 && chroma < 28);
}

function formatByteSize(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) {
    const kb = bytes / 1024;
    return `${kb >= 100 ? Math.round(kb) : kb.toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function isNumericValue(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed || trimmed === '-' || trimmed === '--' || trimmed === '—') return false;
  return NUMERIC_CELL_RE.test(trimmed);
}

function escapeCsvCell(val: string, delimiter: string): string {
  if (val.includes(delimiter) || val.includes('"') || val.includes('\n') || val.includes('\r')) {
    return `"${val.replace(/"/g, '""')}"`;
  }
  return val;
}

function buildFallbackRawCsv(headers: string[], rows: unknown[][], isTsv: boolean): string {
  const delim = isTsv ? '\t' : ',';
  const lines: string[] = [];
  if (headers.length) {
    lines.push(headers.map((h) => escapeCsvCell(String(h ?? ''), delim)).join(delim));
  }
  for (const row of rows) {
    const cells = Array.isArray(row) ? row : [row];
    lines.push(cells.map((c) => escapeCsvCell(c == null ? '' : String(c), delim)).join(delim));
  }
  return lines.join('\n');
}

function buildGridTsv(grid: SpreadsheetGrid): string {
  return grid.rows
    .map((row) => row.map((cell) => String(cell?.v ?? '').replace(/\t/g, ' ').replace(/\r?\n/g, ' ')).join('\t'))
    .join('\n');
}

export interface FinGPTSpreadsheetViewerProps {
  preview: FilePreviewResponse;
  loadingSheet?: boolean;
  compact?: boolean;
  showDownload?: boolean;
  onSelectSheet?: (sheetName: string) => void;
}

export function FinGPTSpreadsheetViewer({
  preview,
  loadingSheet = false,
  compact = false,
  showDownload = true,
  onSelectSheet,
}: FinGPTSpreadsheetViewerProps) {
  const [csvMode, setCsvMode] = useState<'table' | 'raw'>('table');
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setCsvMode('table');
    setCopied(false);
  }, [preview.path]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) globalThis.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const sheetNames = preview.sheetNames || [];
  const activeSheet = preview.activeSheet || sheetNames[0] || '';
  const isXlsx =
    preview.tableFormat === 'xlsx' ||
    /\.xlsx?m?$/i.test(preview.name) ||
    Boolean(preview.grid) ||
    sheetNames.length > 0;
  const isTsv = preview.tableFormat === 'tsv' || /\.tsv$/i.test(preview.name);
  const downloadHref = sanitizeHref(preview.downloadUrl || preview.previewUrl);

  const normalizedGrid = useMemo<SpreadsheetGrid | null>(() => {
    if (!isXlsx) return null;
    if (preview.grid && Array.isArray(preview.grid.rows)) {
      return preview.grid;
    }
    // Graceful fallback for v1 mocked fixtures lacking `grid`: synthesize styled header + data rows
    const cols = preview.columns || [];
    const dataRows = preview.rows || [];
    const colCount = Math.max(
      cols.length,
      dataRows.reduce((acc, r) => Math.max(acc, Array.isArray(r) ? r.length : 1), 0),
    );
    const gridRows: SpreadsheetGridCell[][] = [];
    if (cols.length) {
      gridRows.push(
        Array.from({ length: colCount }, (_, cIdx) => ({
          v: cols[cIdx] ?? '',
          bold: true,
        })),
      );
    }
    for (const r of dataRows) {
      const arr = Array.isArray(r) ? r : [r];
      gridRows.push(
        Array.from({ length: colCount }, (_, cIdx) => {
          const text = arr[cIdx] == null ? '' : String(arr[cIdx]);
          return { v: text, isNum: isNumericValue(text) };
        }),
      );
    }
    return {
      rowCount: gridRows.length,
      colCount,
      totalRows: preview.totalRows ?? dataRows.length,
      totalCols: preview.totalCols ?? colCount,
      truncatedRows: Boolean(preview.truncated),
      truncatedCols: Boolean(preview.truncatedCols),
      columnWidths: Array.from({ length: colCount }, () => 112),
      rowHeights: gridRows.map(() => null),
      mergedCells: [],
      rows: gridRows,
    };
  }, [isXlsx, preview]);

  const { mergeOriginMap, mergedCoveredSet } = useMemo(() => {
    const origins = new Map<string, SpreadsheetMergedCell>();
    const covered = new Set<string>();
    if (!normalizedGrid) return { mergeOriginMap: origins, mergedCoveredSet: covered };
    for (const m of normalizedGrid.mergedCells || []) {
      if (m.rowSpan <= 1 && m.colSpan <= 1) continue;
      origins.set(`${m.r}:${m.c}`, m);
      for (let dr = 0; dr < m.rowSpan; dr += 1) {
        for (let dc = 0; dc < m.colSpan; dc += 1) {
          if (dr === 0 && dc === 0) continue;
          covered.add(`${m.r + dr}:${m.c + dc}`);
        }
      }
    }
    return { mergeOriginMap: origins, mergedCoveredSet: covered };
  }, [normalizedGrid]);

  const csvHeaders = useMemo(
    () => (preview.headers && preview.headers.length ? preview.headers : preview.columns || []),
    [preview.headers, preview.columns],
  );
  const csvRows = preview.rows || [];
  const csvColCount = useMemo(
    () =>
      preview.totalCols ??
      Math.max(
        csvHeaders.length,
        csvRows.reduce((acc, r) => Math.max(acc, Array.isArray(r) ? r.length : 1), 0),
      ),
    [preview.totalCols, csvHeaders.length, csvRows],
  );

  const csvNumericCols = useMemo(() => {
    if (isXlsx || !csvRows.length) return new Set<number>();
    const numeric = new Set<number>();
    const sample = csvRows.slice(0, 60);
    for (let c = 0; c < csvColCount; c += 1) {
      let nonEmpty = 0;
      let numHits = 0;
      for (const r of sample) {
        const val = Array.isArray(r) && r[c] != null ? String(r[c]).trim() : '';
        if (!val || val === '--' || val === '-' || val === '—' || val.toUpperCase() === 'N/A') continue;
        nonEmpty += 1;
        if (isNumericValue(val)) numHits += 1;
      }
      if (nonEmpty > 0 && numHits / nonEmpty >= 0.6) numeric.add(c);
    }
    return numeric;
  }, [isXlsx, csvRows, csvColCount]);

  const csvRawContent = useMemo(() => {
    if (typeof preview.rawText === 'string' && preview.rawText.length > 0) return preview.rawText;
    return buildFallbackRawCsv(csvHeaders, csvRows, isTsv);
  }, [preview.rawText, csvHeaders, csvRows, isTsv]);

  const sizeLabel = formatByteSize(preview.sizeBytes);

  const handleCopy = () => {
    const text = isXlsx && normalizedGrid ? buildGridTsv(normalizedGrid) : csvRawContent;
    const markCopied = () => {
      setCopied(true);
      notifyToast(isXlsx ? '已复制当前工作表内容' : '已复制表格数据');
      if (copyTimerRef.current !== null) globalThis.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = globalThis.setTimeout(() => {
        setCopied(false);
        copyTimerRef.current = null;
      }, 1600) as unknown as number;
    };
    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      void navigator.clipboard.writeText(text).then(markCopied).catch(markCopied);
    } else {
      markCopied();
    }
  };

  if (isXlsx && normalizedGrid) {
    const sheetCount = preview.sheetCount ?? (sheetNames.length || 1);
    const totalRowsDisplay = preview.totalRows ?? normalizedGrid.totalRows;
    const totalColsDisplay = preview.totalCols ?? normalizedGrid.totalCols;
    const summaryParts = [
      `${sheetCount} 个工作表`,
      sizeLabel,
      totalRowsDisplay > 0 ? `${totalRowsDisplay} 行 × ${totalColsDisplay} 列` : '',
    ].filter(Boolean);

    return (
      <div
        className={`fg-sheet-viewer${compact ? ' fg-sheet-viewer-compact' : ''}`}
        data-spreadsheet-viewer="true"
        data-spreadsheet-kind="xlsx"
        data-active-sheet={activeSheet || undefined}
      >
        <div className="fg-sheet-summary" data-sheet-summary="true">
          <div className="fg-sheet-summary-left">
            <FileTypeIcon name={preview.name} size={14} />
            <span className="fg-sheet-summary-text is-num">{summaryParts.join(' · ')}</span>
            {(normalizedGrid.truncatedRows || preview.truncated) && (
              <span className="fg-sheet-trunc-badge is-num">已预览前 {normalizedGrid.rowCount} 行</span>
            )}
            {normalizedGrid.truncatedCols && (
              <span className="fg-sheet-trunc-badge is-num">已预览前 {normalizedGrid.colCount} 列</span>
            )}
          </div>
          <div className="fg-sheet-summary-actions">
            <Button
              size="sm"
              variant="ghost"
              className="fg-sheet-action-btn"
              data-sheet-copy="true"
              data-copied={copied ? 'true' : undefined}
              aria-label="复制工作表"
              onClick={handleCopy}
            >
              <ShellIcon name={copied ? 'check' : 'copy'} />
              <span>{copied ? '已复制' : '复制'}</span>
            </Button>
            {showDownload && downloadHref && (
              <a
                className="rwb-button fg-sheet-action-btn"
                data-variant="ghost"
                data-size="sm"
                href={downloadHref}
                download={preview.name}
                aria-label={`下载 ${preview.name}`}
              >
                <ShellIcon name="download" />
                <span>下载</span>
              </a>
            )}
          </div>
        </div>

        <div className="fg-sheet-scroll" tabIndex={0} role="region" aria-label={`${preview.name} 电子表格`}>
          {normalizedGrid.rowCount === 0 || normalizedGrid.colCount === 0 ? (
            <p className="fg-empty">当前工作表暂无数据</p>
          ) : (
            <table className="fg-sheet-table fg-sheet-table-xlsx">
              <thead>
                <tr>
                  <th className="fg-sheet-corner" scope="col" aria-label="行号" />
                  {Array.from({ length: normalizedGrid.colCount }, (_, cIdx) => {
                    const colLabel = indexToExcelCol(cIdx);
                    const rawW = normalizedGrid.columnWidths[cIdx];
                    const clampedW = typeof rawW === 'number' && Number.isFinite(rawW) ? Math.max(72, Math.min(320, Math.round(rawW))) : 112;
                    return (
                      <th
                        key={cIdx}
                        scope="col"
                        className="fg-sheet-col-head is-num"
                        data-excel-col={colLabel}
                        style={{ minWidth: `${clampedW}px` }}
                      >
                        {colLabel}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {normalizedGrid.rows.map((row, rIdx) => {
                  const rowHeight = normalizedGrid.rowHeights[rIdx];
                  const trStyle =
                    typeof rowHeight === 'number' && Number.isFinite(rowHeight) && rowHeight > 0
                      ? { height: `${Math.max(24, Math.min(160, Math.round(rowHeight)))}px` }
                      : undefined;
                  return (
                    <tr key={rIdx} style={trStyle}>
                      <th scope="row" className="fg-sheet-row-head is-num" data-excel-row={rIdx + 1}>
                        {rIdx + 1}
                      </th>
                      {Array.from({ length: normalizedGrid.colCount }, (_, cIdx) => {
                        const cellKey = `${rIdx}:${cIdx}`;
                        if (mergedCoveredSet.has(cellKey)) return null;
                        const cell = row[cIdx] || { v: '' };
                        const merge = mergeOriginMap.get(cellKey);
                        const bgHex = safeHexColor(cell.bg);
                        const fgHex = safeHexColor(cell.fg);
                        const cellStyle: React.CSSProperties = {};
                        if (bgHex) {
                          cellStyle.backgroundColor = bgHex;
                          cellStyle.color = fgHex || contrastInkForHex(bgHex);
                        } else if (fgHex && !shouldDeferFgToThemeText(fgHex)) {
                          cellStyle.color = fgHex;
                        }
                        if (cell.bold) cellStyle.fontWeight = 600;
                        if (cell.italic) cellStyle.fontStyle = 'italic';
                        if (cell.align) cellStyle.textAlign = cell.align;
                        else if (cell.isNum) cellStyle.textAlign = 'right';

                        return (
                          <td
                            key={cIdx}
                            className={`fg-sheet-cell${cell.isNum ? ' is-num' : ''}${bgHex ? ' has-fill' : ''}`}
                            rowSpan={merge && merge.rowSpan > 1 ? merge.rowSpan : undefined}
                            colSpan={merge && merge.colSpan > 1 ? merge.colSpan : undefined}
                            data-merged={merge ? `${merge.rowSpan}x${merge.colSpan}` : undefined}
                            data-cell-bg={bgHex || undefined}
                            style={Object.keys(cellStyle).length ? cellStyle : undefined}
                          >
                            {cell.v}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        {sheetNames.length > 0 && (
          <div className="fg-sheet-tabs" data-sheet-tabs="true" role="tablist" aria-label="工作表切换">
            {sheetNames.map((sheet) => {
              const selected = sheet === activeSheet;
              return (
                <button
                  key={sheet}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  className="fg-sheet-tab"
                  data-sheet-tab={sheet}
                  data-active={selected ? 'true' : undefined}
                  disabled={loadingSheet}
                  onClick={() => {
                    if (!selected) onSelectSheet?.(sheet);
                  }}
                >
                  {sheet}
                </button>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  // Pro CSV / TSV Viewer
  const totalCsvRows = preview.totalRows ?? csvRows.length;
  const csvSummaryParts = [
    `${totalCsvRows} 行`,
    `${csvColCount} 列`,
    sizeLabel,
  ].filter(Boolean);

  return (
    <div
      className={`fg-sheet-viewer${compact ? ' fg-sheet-viewer-compact' : ''}`}
      data-spreadsheet-viewer="true"
      data-spreadsheet-kind="csv"
      data-csv-mode={csvMode}
    >
      <div className="fg-sheet-summary" data-sheet-summary="true">
        <div className="fg-sheet-summary-left">
          <FileTypeIcon name={preview.name} size={14} />
          <span className="fg-sheet-summary-text is-num">{csvSummaryParts.join(' · ')}</span>
          {preview.truncated && (
            <span className="fg-sheet-trunc-badge is-num">已预览前 {csvRows.length} 行</span>
          )}
        </div>
        <div className="fg-sheet-summary-actions">
          <Button
            size="sm"
            variant="ghost"
            className="fg-sheet-action-btn"
            data-csv-mode-toggle="true"
            aria-pressed={csvMode === 'raw'}
            aria-label={csvMode === 'raw' ? '切换表格视图' : '切换源码视图'}
            data-tooltip={csvMode === 'raw' ? '切换到表格视图' : '查看 CSV 源码'}
            onClick={() => setCsvMode((prev) => (prev === 'table' ? 'raw' : 'table'))}
          >
            <ShellIcon name={csvMode === 'raw' ? 'table' : 'code'} />
            <span>{csvMode === 'raw' ? '表格' : '源码'}</span>
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="fg-sheet-action-btn"
            data-sheet-copy="true"
            data-copied={copied ? 'true' : undefined}
            aria-label="复制表格内容"
            onClick={handleCopy}
          >
            <ShellIcon name={copied ? 'check' : 'copy'} />
            <span>{copied ? '已复制' : '复制'}</span>
          </Button>
          {showDownload && downloadHref && (
            <a
              className="rwb-button fg-sheet-action-btn"
              data-variant="ghost"
              data-size="sm"
              href={downloadHref}
              download={preview.name}
              aria-label={`下载 ${preview.name}`}
            >
              <ShellIcon name="download" />
              <span>下载</span>
            </a>
          )}
        </div>
      </div>

      {csvMode === 'raw' ? (
        <div className="fg-sheet-raw-wrap">
          {preview.rawTruncated && (
            <div className="fg-preview-truncated" role="status">源码较长，已截断展示，可下载原文件查看完整内容。</div>
          )}
          <pre className="fg-sheet-raw" data-csv-raw="true">{csvRawContent}</pre>
        </div>
      ) : (
        <div className="fg-sheet-scroll" tabIndex={0} role="region" aria-label={`${preview.name} 数据表`}>
          {csvHeaders.length === 0 && csvRows.length === 0 ? (
            <p className="fg-empty">表格暂无可展示数据</p>
          ) : (
            <table className="fg-sheet-table fg-sheet-table-csv">
              <thead>
                <tr>
                  <th className="fg-sheet-corner is-num" scope="col" aria-label="行号">#</th>
                  {csvHeaders.map((col, cIdx) => (
                    <th
                      key={cIdx}
                      scope="col"
                      className={`fg-sheet-csv-head${csvNumericCols.has(cIdx) ? ' is-num' : ''}`}
                    >
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {csvRows.map((row, rIdx) => {
                  const arr = Array.isArray(row) ? row : [row];
                  return (
                    <tr key={rIdx}>
                      <th scope="row" className="fg-sheet-row-head is-num" data-csv-row={rIdx + 1}>
                        {rIdx + 1}
                      </th>
                      {Array.from({ length: Math.max(csvHeaders.length, arr.length) }, (_, cIdx) => {
                        const text = arr[cIdx] == null ? '' : String(arr[cIdx]);
                        return (
                          <td
                            key={cIdx}
                            className={`fg-sheet-cell${csvNumericCols.has(cIdx) ? ' is-num' : ''}`}
                          >
                            {text}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
