import { useEffect, useMemo, useState } from 'react';
import { Button, StateView } from '../../components';
import { FileTypeIcon } from '../../FileTypeIcon';
import {
  FinGPTInteractiveChart,
  parseInteractiveChartSpec,
} from '../../FinGPTInteractiveChart';
import { FinGPTSpreadsheetViewer } from '../../FinGPTSpreadsheetViewer';
import { ShellIcon } from '../../icons';
import type {
  FilePreviewResponse,
  InteractiveChartSpec,
  SpreadsheetGridCell,
} from '../../fingpt-m2-types';
import type { ReportObject } from '../../report-editor-api';

export type ReportArtifactPreviewKind = 'chart_json' | 'excel' | 'csv' | 'unsupported';

const CELL_COORD_RE = /^([A-Z]{1,3})(\d+)$/i;

export function classifyReportArtifactPreview(filename?: string | null): ReportArtifactPreviewKind {
  const lower = String(filename || '').trim().toLowerCase();
  if (!lower) return 'unsupported';
  if (lower.endsWith('.chart.json')) return 'chart_json';
  if (/\.(xlsx|xls|xlsm)$/i.test(lower)) return 'excel';
  if (/\.(csv|tsv)$/i.test(lower)) return 'csv';
  return 'unsupported';
}

export function filterPreviewableReportArtifacts(artifacts: string[]): string[] {
  return artifacts.filter((name) => classifyReportArtifactPreview(name) !== 'unsupported');
}

function excelColToIndex(col: string): number {
  let acc = 0;
  for (const ch of col.toUpperCase()) {
    acc = acc * 26 + (ch.charCodeAt(0) - 64);
  }
  return Math.max(0, acc - 1);
}

/**
 * Convert Report Studio's OfficeDocument `DraftFile.items` into FinGPT V3's exact
 * `FilePreviewResponse` structure so `FinGPTSpreadsheetViewer` renders multi-sheet
 * workbooks identically across FinGPT and Reports Studio with zero duplicated table UI.
 */
export function buildReportSpreadsheetPreviewFromOfficeItems(
  filename: string,
  items: ReportObject[],
  downloadUrl: string,
  requestedSheet?: string,
): FilePreviewResponse {
  const sheetOrder: string[] = [];
  const bySheet = new Map<string, ReportObject[]>();

  for (const item of items) {
    if (item.kind !== 'number' && item.kind !== 'formula' && item.kind !== 'string') continue;
    const sheetName = String(item.group || 'Sheet1').trim() || 'Sheet1';
    if (!bySheet.has(sheetName)) {
      bySheet.set(sheetName, []);
      sheetOrder.push(sheetName);
    }
    bySheet.get(sheetName)!.push(item);
  }

  const sheetNames = sheetOrder.length ? sheetOrder : ['Sheet1'];
  const activeSheet =
    requestedSheet && sheetNames.includes(requestedSheet) ? requestedSheet : sheetNames[0];
  const sheetItems = bySheet.get(activeSheet) || [];

  let maxRow = 0;
  let maxCol = 0;
  const headerByCol = new Map<number, string>();
  const rawPlaced: Array<{ r: number; c: number; item: ReportObject }> = [];
  let fallbackRow = 0;

  for (const item of sheetItems) {
    const coord = String(item.label || '').trim();
    const match = CELL_COORD_RE.exec(coord);
    const r = match ? Math.max(0, Number(match[2]) - 1) : fallbackRow++;
    const c = match ? excelColToIndex(match[1]) : 0;
    if (r >= 300 || c >= 40) continue;
    maxRow = Math.max(maxRow, r + 1);
    maxCol = Math.max(maxCol, c + 1);
    if (r === 0) headerByCol.set(c, String(item.value ?? '').trim());
    rawPlaced.push({ r, c, item });
  }

  const placed: Array<{ r: number; c: number; cell: SpreadsheetGridCell }> = rawPlaced.map(
    ({ r, c, item }) => {
      const rawVal = String(item.value ?? '');
      const isNum = item.kind === 'number' || item.kind === 'formula';
      let displayVal = rawVal;
      if (r > 0 && isNum && rawVal.trim()) {
        const num = Number(rawVal.trim());
        const colHeader = headerByCol.get(c) || '';
        if (Number.isFinite(num)) {
          const looksDate =
            /日期|时间|date|time/i.test(colHeader) &&
            Number.isInteger(num) &&
            num >= 35000 &&
            num <= 60000;
          const looksPercent =
            /涨跌|涨幅|跌幅|收益|占比|比例|同比|环比|胜率|换手|%/.test(colHeader) &&
            Math.abs(num) <= 5;
          if (looksDate) {
            const dt = new Date(Date.UTC(1899, 11, 30) + num * 86400000);
            if (!Number.isNaN(dt.getTime())) displayVal = dt.toISOString().slice(0, 10);
          } else if (looksPercent) {
            const pct = num * 100;
            const sign = /涨跌|涨幅|跌幅|同比|环比|收益/.test(colHeader) && pct > 0 ? '+' : '';
            displayVal = `${sign}${pct.toFixed(2)}%`;
          } else if (/[eE][+-]?\d+/.test(rawVal) || /\.\d{5,}/.test(rawVal)) {
            displayVal = Number(num.toFixed(4)).toLocaleString('zh-CN', {
              maximumFractionDigits: 4,
            });
          }
        }
      }
      return {
        r,
        c,
        cell: {
          v: displayVal,
          bold: Boolean(item.bold) || r === 0,
          isNum,
          align: isNum ? 'right' : undefined,
        },
      };
    },
  );

  const rows: SpreadsheetGridCell[][] = Array.from({ length: maxRow }, () =>
    Array.from({ length: maxCol }, () => ({ v: '' })),
  );
  for (const entry of placed) {
    rows[entry.r][entry.c] = entry.cell;
  }

  return {
    path: filename,
    name: filename,
    kind: 'table',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    previewUrl: downloadUrl,
    downloadUrl,
    tableFormat: 'xlsx',
    sheetNames,
    sheetCount: sheetNames.length,
    activeSheet,
    totalRows: maxRow,
    totalCols: maxCol,
    truncated: sheetItems.length > placed.length,
    grid: {
      rowCount: maxRow,
      colCount: maxCol,
      totalRows: maxRow,
      totalCols: maxCol,
      truncatedRows: false,
      truncatedCols: false,
      columnWidths: Array.from({ length: maxCol }, () => 112),
      rowHeights: Array.from({ length: maxRow }, () => null),
      mergedCells: [],
      rows,
    },
  };
}

export function buildReportCsvPreviewFromText(
  filename: string,
  rawText: string,
  downloadUrl: string,
): FilePreviewResponse {
  const isTsv = /\.tsv$/i.test(filename);
  const delim = isTsv ? '\t' : ',';
  const lines = rawText.replace(/\r\n/g, '\n').split('\n').filter((line) => line.length > 0);
  const parsed = lines.slice(0, 200).map((line) => line.split(delim).map((c) => c.replace(/^"|"$/g, '')));
  const headers = parsed[0] || [];
  const rows = parsed.slice(1);
  return {
    path: filename,
    name: filename,
    kind: 'table',
    mimeType: isTsv ? 'text/tab-separated-values' : 'text/csv',
    previewUrl: downloadUrl,
    downloadUrl,
    tableFormat: isTsv ? 'tsv' : 'csv',
    headers,
    columns: headers,
    rows,
    rawText,
    totalRows: Math.max(0, lines.length - 1),
    totalCols: headers.length,
    truncated: lines.length > 200,
  };
}

export interface ReportArtifactPreviewBridgeProps {
  api?: string;
  runId?: string;
  filename: string;
  artifactUrl?: string;
  artifacts?: string[];
  chartSpec?: InteractiveChartSpec | string | null;
  spreadsheetPreview?: FilePreviewResponse | null;
  officeItems?: ReportObject[];
  compact?: boolean;
  onSelectArtifact?: (filename: string) => void;
  onZoomChart?: (spec: InteractiveChartSpec, filename: string) => void;
}

/**
 * Reusable Reports Studio preview bridge mounting FinGPT V3's exact interactive
 * `.chart.json` renderer and multi-sheet `.xlsx` / `.csv` spreadsheet viewer.
 */
export function ReportArtifactPreviewBridge({
  api = '/api/research',
  runId = '',
  filename,
  artifactUrl,
  artifacts,
  chartSpec,
  spreadsheetPreview,
  officeItems,
  compact = false,
  onSelectArtifact,
  onZoomChart,
}: ReportArtifactPreviewBridgeProps) {
  const previewableList = useMemo(
    () => (artifacts ? filterPreviewableReportArtifacts(artifacts) : []),
    [artifacts],
  );
  const [selectedName, setSelectedName] = useState(filename);
  const [activeSheet, setActiveSheet] = useState<string>('');
  const [loadedChart, setLoadedChart] = useState<InteractiveChartSpec | null>(() =>
    chartSpec ? parseInteractiveChartSpec(chartSpec) : null,
  );
  const [loadedSheet, setLoadedSheet] = useState<FilePreviewResponse | null>(
    spreadsheetPreview || null,
  );
  const [loadedOfficeItems, setLoadedOfficeItems] = useState<ReportObject[] | null>(
    officeItems || null,
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setSelectedName(filename);
    setActiveSheet('');
  }, [filename]);

  const activeFilename = selectedName || previewableList[0] || filename;
  const kind = classifyReportArtifactPreview(activeFilename);

  const resolvedDownloadUrl = useMemo(() => {
    if (artifactUrl && activeFilename === filename) return artifactUrl;
    if (runId && activeFilename) {
      return `${api}/report-runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(activeFilename)}`;
    }
    return '';
  }, [api, runId, activeFilename, artifactUrl, filename]);

  useEffect(() => {
    setError('');
    if (kind === 'chart_json') {
      if (chartSpec && activeFilename === filename) {
        const parsed = parseInteractiveChartSpec(chartSpec);
        setLoadedChart(parsed);
        if (!parsed) setError('交互图表规格格式无效');
        return;
      }
      if (!resolvedDownloadUrl) {
        setLoadedChart(null);
        return;
      }
      let cancelled = false;
      setLoading(true);
      fetch(resolvedDownloadUrl, { credentials: 'same-origin', cache: 'no-store' })
        .then(async (resp) => {
          if (!resp.ok) throw new Error(`加载图表失败（HTTP ${resp.status}）`);
          return resp.json();
        })
        .then((json) => {
          if (cancelled) return;
          const parsed = parseInteractiveChartSpec(json);
          if (!parsed) throw new Error('交互图表 .chart.json 规格无效');
          setLoadedChart(parsed);
        })
        .catch((err) => {
          if (!cancelled) setError(err instanceof Error ? err.message : '加载交互图表失败');
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
      return () => {
        cancelled = true;
      };
    }

    if (kind === 'excel') {
      if (spreadsheetPreview && activeFilename === filename) {
        setLoadedSheet(spreadsheetPreview);
        return;
      }
      if (officeItems && officeItems.length > 0 && activeFilename === filename) {
        setLoadedOfficeItems(officeItems);
        return;
      }
      if (!runId || !activeFilename) return;
      let cancelled = false;
      setLoading(true);
      const editorUrl = `${api}/report-runs/${encodeURIComponent(runId)}/editor/${encodeURIComponent(activeFilename)}`;
      fetch(editorUrl, { credentials: 'same-origin', cache: 'no-store' })
        .then(async (resp) => {
          if (!resp.ok) throw new Error(`加载 Excel 底稿失败（HTTP ${resp.status}）`);
          return resp.json();
        })
        .then((data: { items?: ReportObject[] }) => {
          if (cancelled) return;
          setLoadedOfficeItems(Array.isArray(data.items) ? data.items : []);
        })
        .catch((err) => {
          if (!cancelled) setError(err instanceof Error ? err.message : '加载 Excel 底稿失败');
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
      return () => {
        cancelled = true;
      };
    }

    if (kind === 'csv') {
      if (spreadsheetPreview && activeFilename === filename) {
        setLoadedSheet(spreadsheetPreview);
        return;
      }
      if (!resolvedDownloadUrl) return;
      let cancelled = false;
      setLoading(true);
      fetch(resolvedDownloadUrl, { credentials: 'same-origin', cache: 'no-store' })
        .then(async (resp) => {
          if (!resp.ok) throw new Error(`加载表格失败（HTTP ${resp.status}）`);
          return resp.text();
        })
        .then((text) => {
          if (cancelled) return;
          setLoadedSheet(buildReportCsvPreviewFromText(activeFilename, text, resolvedDownloadUrl));
        })
        .catch((err) => {
          if (!cancelled) setError(err instanceof Error ? err.message : '加载表格失败');
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
      return () => {
        cancelled = true;
      };
    }
  }, [api, runId, activeFilename, filename, kind, chartSpec, spreadsheetPreview, officeItems, resolvedDownloadUrl]);

  const effectiveExcelPreview = useMemo(() => {
    if (kind !== 'excel') return null;
    if (spreadsheetPreview && activeFilename === filename && !activeSheet) return spreadsheetPreview;
    if (loadedSheet && loadedSheet.path === activeFilename && (!activeSheet || loadedSheet.activeSheet === activeSheet)) {
      return loadedSheet;
    }
    if (loadedOfficeItems) {
      return buildReportSpreadsheetPreviewFromOfficeItems(
        activeFilename,
        loadedOfficeItems,
        resolvedDownloadUrl,
        activeSheet || undefined,
      );
    }
    return loadedSheet;
  }, [kind, spreadsheetPreview, activeFilename, filename, activeSheet, loadedSheet, loadedOfficeItems, resolvedDownloadUrl]);

  const handleSelectArtifact = (nextName: string) => {
    setSelectedName(nextName);
    setActiveSheet('');
    onSelectArtifact?.(nextName);
  };

  if (kind === 'unsupported') return null;

  return (
    <section
      className="rwb-stack-sm"
      data-report-artifact-bridge="true"
      data-artifact-kind={kind}
      data-artifact-name={activeFilename}
    >
      {previewableList.length > 1 && (
        <div className="rwb-action-row" role="tablist" aria-label="交互图表与表格产物">
          {previewableList.map((name) => {
            const active = name === activeFilename;
            return (
              <Button
                key={name}
                size="sm"
                variant={active ? 'primary' : 'ghost'}
                role="tab"
                aria-selected={active}
                data-bridge-artifact-tab={name}
                onClick={() => handleSelectArtifact(name)}
              >
                <FileTypeIcon name={name} size={14} />
                <span>{name}</span>
              </Button>
            );
          })}
        </div>
      )}

      {loading ? (
        <StateView variant="loading" layout="detail" title={`正在加载 ${activeFilename}…`} />
      ) : error ? (
        <StateView variant="error" title={`无法预览 ${activeFilename}`}>
          {error}
        </StateView>
      ) : kind === 'chart_json' && loadedChart ? (
        <FinGPTInteractiveChart
          spec={loadedChart}
          compact={compact}
          onZoom={onZoomChart ? () => onZoomChart(loadedChart, activeFilename) : undefined}
        />
      ) : (kind === 'excel' && effectiveExcelPreview) || (kind === 'csv' && loadedSheet) ? (
        <FinGPTSpreadsheetViewer
          preview={(kind === 'excel' ? effectiveExcelPreview : loadedSheet)!}
          compact={compact}
          showDownload={Boolean(resolvedDownloadUrl)}
          onSelectSheet={(sheetName) => setActiveSheet(sheetName)}
        />
      ) : (
        <div className="rwb-muted-sm">
          <ShellIcon name="chart" /> 暂无可预览内容
        </div>
      )}
    </section>
  );
}
