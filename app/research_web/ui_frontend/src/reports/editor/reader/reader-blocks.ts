import { parseInteractiveChartSpec } from '../../../FinGPTInteractiveChart';
import type { InteractiveChartSpec } from '../../../fingpt-m2-types';
import type { ReportObject } from '../../../report-editor-api';
import { isProseObject, type ReaderNumericCheck } from './reader-types';

export const CHART_SERIES_ID_RE = /^(.+\/charts\/chart\d+\.xml):s(\d+):(tx|val|yVal|xVal|cat):(.+)$/;

export function proseTierClass(item: ReportObject, value: string): string {
  const size = item.size || 0;
  const trimmed = value.trim();
  const classes = ['rwb-reader-prose'];
  if (/^[■▪◆]\s*/.test(trimmed)) classes.push('is-sec-h1');
  else if (/^(?:※※|[一二三四五六七八九十]+、)/.test(trimmed)) classes.push('is-sec-h2');
  else if (/^(?:图|表)\s*(?:\d+|[一二三四五六七八九十]+)\s*[：:.]/.test(trimmed)) {
    classes.push('is-caption-title');
  } else if (/^(?:数据来源|资料来源|注)\s*[：:]/.test(trimmed)) classes.push('is-source-note');
  else if (size >= 18) classes.push('is-h1');
  else if (size >= 14) classes.push('is-h2');
  else if (item.bold && trimmed.length > 0 && trimmed.length <= 42) classes.push('is-h3');
  else classes.push('is-body');
  if (item.bold) classes.push('is-bold');
  if (item.align === 'center') classes.push('is-align-center');
  else if (item.align === 'right') classes.push('is-align-right');
  return classes.join(' ');
}

export function formatDisplayProse(value: string): string {
  const trimmed = value.trim();
  if (/^[■▪◆]\s*/.test(trimmed)) {
    return trimmed.replace(/^[■▪◆]\s*/, '');
  }
  if (/^※※\s*/.test(trimmed)) {
    return trimmed.replace(/^※※\s*/, '');
  }
  return value || '（空段落）';
}

export type OutlineHeadingNode = {
  id: string;
  group: string;
  title: string;
  level: 1 | 2;
  kind: 'heading' | 'chart';
  chartPart?: string;
  chartGroup?: string;
};

export function extractOutlineNodes(items: ReportObject[]): {
  nodes: OutlineHeadingNode[];
  anchoredChartGroups: Set<string>;
} {
  const chartsByAnchor = new Map<
    string,
    Array<{ chartPart: string; chartGroup: string; fallbackTitle: string }>
  >();
  const seenChartParts = new Set<string>();
  const textById = new Map<string, string>();
  for (const item of items) {
    if (item.kind === 'text') textById.set(item.id, (item.value || '').trim());
  }
  for (const item of items) {
    if (!item.anchor_after) continue;
    const m = item.id.match(CHART_SERIES_ID_RE);
    if (!m) continue;
    const chartPart = m[1];
    if (seenChartParts.has(chartPart)) continue;
    seenChartParts.add(chartPart);
    const anchorText = textById.get(item.anchor_after) || '';
    const captionTitle = /^(?:图|表)\s*(?:\d+|[一二三四五六七八九十]+)\s*[：:.]/.test(anchorText)
      ? anchorText
      : item.group || '图表';
    const list = chartsByAnchor.get(item.anchor_after) || [];
    list.push({ chartPart, chartGroup: item.group || '图表', fallbackTitle: captionTitle });
    chartsByAnchor.set(item.anchor_after, list);
  }

  const nodes: OutlineHeadingNode[] = [];
  const anchoredChartGroups = new Set<string>();

  for (const item of items) {
    if (!item.table_id && item.kind === 'text' && !(item.group && item.group.startsWith('图表'))) {
      const trimmed = (item.value || '').trim();
      if (
        trimmed &&
        trimmed.length <= 60 &&
        !/^\{\{[^}]+\}\}$/.test(trimmed) &&
        !/^(?:图|表)\s*(?:\d+|[一二三四五六七八九十]+)\s*[：:.]/.test(trimmed) &&
        !/^(?:数据来源|资料来源|注)\s*[：:]/.test(trimmed)
      ) {
        let level: 1 | 2 | null = null;
        let title = trimmed;
        if (/^[■▪◆]\s*/.test(trimmed)) {
          level = 1;
          title = trimmed.replace(/^[■▪◆]\s*/, '').trim();
        } else if (/^※※\s*/.test(trimmed)) {
          level = 2;
          title = trimmed.replace(/^※※\s*/, '').trim();
        } else if (/^#{1,2}\s+/.test(trimmed)) {
          level = 1;
          title = trimmed.replace(/^#+\s+/, '').trim();
        } else if (/^#{3,4}\s+/.test(trimmed)) {
          level = 2;
          title = trimmed.replace(/^#+\s+/, '').trim();
        } else if (/^[一二三四五六七八九十]+、/.test(trimmed)) {
          level = 1;
        } else if (/^（[一二三四五六七八九十]+）/.test(trimmed)) {
          level = 2;
        } else if (typeof item.size === 'number' && item.size >= 16) {
          level = 1;
        } else if (typeof item.size === 'number' && item.size >= 13.5 && item.bold) {
          level = 2;
        }
        if (level && title) {
          nodes.push({
            id: item.id,
            group: item.group || '正文',
            title,
            level,
            kind: 'heading',
          });
        }
      }
    }

    const anchored = chartsByAnchor.get(item.id);
    if (anchored && anchored.length) {
      for (const ch of anchored) {
        anchoredChartGroups.add(ch.chartGroup);
        nodes.push({
          id: `chart-anchor:${ch.chartPart}`,
          group: item.group || '正文',
          title: ch.fallbackTitle,
          level: 2,
          kind: 'chart',
          chartPart: ch.chartPart,
          chartGroup: ch.chartGroup,
        });
      }
    }
  }
  return { nodes, anchoredChartGroups };
}

export function numericBadgeMeta(
  check?: ReaderNumericCheck,
): { label: string; tone: 'success' | 'warning' | 'neutral' } | null {
  if (!check || !check.status) return null;
  if (check.status === 'consistent') return { label: '数值一致', tone: 'success' };
  if (check.status === 'warning') return { label: '核对数字', tone: 'warning' };
  if (check.status === 'changed') return { label: '数据已更新', tone: 'neutral' };
  return null;
}

export type WordTableRowBlock = {
  rowIndex: number;
  cells: Array<{ colIndex: number; items: ReportObject[] }>;
};

export type ChartSeriesMeta = {
  seriesIndex: number;
  titleItem?: ReportObject;
  title: string;
};

export type ChartTableRowBlock = {
  pointIndex: number;
  catItem?: ReportObject;
  cells: Array<{ seriesIndex: number; item?: ReportObject }>;
};

export type RenderBlock =
  | { kind: 'heading'; key: string; title: string }
  | { kind: 'prose'; item: ReportObject; paraIndex: number }
  | { kind: 'word_table'; key: string; rows: WordTableRowBlock[] }
  | {
      kind: 'chart_table';
      key: string;
      chartPart: string;
      inline?: boolean;
      series: ChartSeriesMeta[];
      rows: ChartTableRowBlock[];
    }
  | { kind: 'table'; key: string; rows: Array<{ rowLabel: string; items: ReportObject[] }> };

export function formatChartCellDisplay(
  raw: string,
  kind: string,
  role: 'cat' | 'val',
  seriesTitle: string,
): string {
  const trimmed = (raw || '').trim();
  if (!trimmed) return '—';
  if (kind !== 'chart_number') return trimmed;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return trimmed;
  if (role === 'cat' && Number.isInteger(num) && num >= 35000 && num <= 60000) {
    const dt = new Date(Date.UTC(1899, 11, 30) + num * 86400000);
    if (!Number.isNaN(dt.getTime())) {
      return dt.toISOString().slice(0, 10);
    }
  }
  if (role === 'val') {
    const looksPercent = /涨跌|涨幅|跌幅|收益|占比|比例|同比|环比|胜率|换手|%/.test(seriesTitle);
    if (looksPercent && Math.abs(num) <= 5) {
      const pct = num * 100;
      const sign = /涨跌|涨幅|跌幅|同比|环比|收益/.test(seriesTitle) && pct > 0 ? '+' : '';
      return `${sign}${pct.toFixed(2)}%`;
    }
    if (/[eE][+-]?\d+/.test(trimmed) || /\.\d{5,}/.test(trimmed)) {
      return Number(num.toFixed(4)).toLocaleString('zh-CN', { maximumFractionDigits: 4 });
    }
  }
  return trimmed;
}

export function buildInteractiveChartSpecFromBlock(
  series: ChartSeriesMeta[],
  rows: ChartTableRowBlock[],
  changes: Record<string, { id: string; value: string }>,
  fallbackTitle: string,
): InteractiveChartSpec | null {
  if (!series.length || !rows.length) return null;

  // Downsample dense time series cleanly for responsive interactive rendering while preserving endpoints
  const maxChartPoints = 360;
  let sampledRows = rows;
  if (rows.length > maxChartPoints) {
    const step = (rows.length - 1) / (maxChartPoints - 1);
    const picked: ChartTableRowBlock[] = [];
    for (let i = 0; i < maxChartPoints; i += 1) {
      picked.push(rows[Math.round(i * step)]);
    }
    sampledRows = picked;
  }

  const categories = sampledRows.map((row) => {
    if (!row.catItem) return `#${row.pointIndex + 1}`;
    const raw = changes[row.catItem.id]?.value ?? row.catItem.value;
    return formatChartCellDisplay(raw, row.catItem.kind, 'cat', '');
  });

  const looksLikeDateSeries =
    categories.filter((c) => /^\d{4}-\d{2}-\d{2}$/.test(c)).length >=
    Math.max(3, Math.floor(categories.length * 0.5));

  const builtSeries = series
    .map((s, sIdx) => {
      const title =
        (s.titleItem ? changes[s.titleItem.id]?.value ?? s.titleItem.value : s.title).trim() ||
        `系列 ${s.seriesIndex}`;
      const rawNums = sampledRows.map((row) => {
        const item = row.cells[sIdx]?.item;
        if (!item) return null;
        const raw = (changes[item.id]?.value ?? item.value ?? '').trim();
        if (!raw) return null;
        const n = Number(raw);
        return Number.isFinite(n) ? n : null;
      });
      const finite = rawNums.filter((n): n is number => n !== null);
      if (!finite.length) return null;

      const looksPercent =
        /涨跌|涨幅|跌幅|收益|占比|比例|同比|环比|胜率|换手|%/.test(title) &&
        finite.every((n) => Math.abs(n) <= 5);
      const data = rawNums.map((n) => {
        if (n === null) return null;
        if (looksPercent) return Math.round(n * 10000) / 100;
        return Math.round(n * 10000) / 10000;
      });
      const isRight = /[(（]\s*右|右轴|right/i.test(title);
      return {
        name: title,
        data,
        axis: isRight ? ('right' as const) : ('left' as const),
        unit: looksPercent ? '%' : undefined,
        finiteScaled: data.filter((n): n is number => n !== null),
      };
    })
    .filter((item): item is NonNullable<typeof item> => item !== null);

  if (!builtSeries.length) return null;

  const hasRightAxis = builtSeries.some((s) => s.axis === 'right');
  const chartType: InteractiveChartSpec['type'] = hasRightAxis
    ? 'dual_axis'
    : looksLikeDateSeries || rows.length > 40
      ? 'line'
      : 'bar';

  const leftSeries = builtSeries.filter((s) => s.axis !== 'right');
  const rightSeries = builtSeries.filter((s) => s.axis === 'right');
  const leftUnit = leftSeries[0]?.unit;
  const rightUnit = rightSeries[0]?.unit;
  const allLeftNums = leftSeries.flatMap((s) => s.finiteScaled);
  const crossesZero =
    chartType === 'bar' &&
    allLeftNums.length > 0 &&
    Math.min(...allLeftNums) < 0 &&
    Math.max(...allLeftNums) > 0;

  const titleText =
    builtSeries.length === 1
      ? builtSeries[0].name
      : fallbackTitle || builtSeries.map((s) => s.name).join(' · ');

  return parseInteractiveChartSpec({
    version: 2,
    type: chartType,
    title: titleText,
    subtitle:
      rows.length > sampledRows.length
        ? `共 ${rows.length} 个数据点（抽样展示 ${sampledRows.length} 点）`
        : `共 ${rows.length} 项`,
    x_axis: { categories },
    y_axis: leftUnit ? { unit: leftUnit } : {},
    ...(hasRightAxis ? { y_axis_right: rightUnit ? { unit: rightUnit } : {} } : {}),
    ...(crossesZero ? { reference_lines: [{ value: 0, label: '0%', style: 'solid' }] } : {}),
    series: builtSeries.map(({ name, data, axis, unit }) => ({
      name,
      data,
      axis,
      ...(chartType === 'dual_axis' && (looksLikeDateSeries || rows.length > 40)
        ? { type: 'line' as const }
        : {}),
      ...(unit ? { unit } : {}),
    })),
  });
}

export function buildChartTableFromItems(
  chartPart: string,
  sourceItems: ReportObject[],
): { series: ChartSeriesMeta[]; rows: ChartTableRowBlock[] } {
  const seriesMap = new Map<
    number,
    {
      seriesIndex: number;
      titleItem?: ReportObject;
      vals: Map<number, ReportObject>;
      cats: Map<number, ReportObject>;
    }
  >();
  const allIndices = new Set<number>();

  for (const it of sourceItems) {
    const m = it.id.match(CHART_SERIES_ID_RE);
    if (!m) continue;
    const sIdx = Number.parseInt(m[2], 10);
    const field = m[3];
    const suffix = m[4];
    if (!seriesMap.has(sIdx)) {
      seriesMap.set(sIdx, { seriesIndex: sIdx, vals: new Map(), cats: new Map() });
    }
    const entry = seriesMap.get(sIdx)!;
    if (field === 'tx') {
      if (!entry.titleItem) entry.titleItem = it;
    } else {
      const ptIdx =
        typeof it.point_index === 'number' ? it.point_index : Number.parseInt(suffix, 10);
      if (!Number.isFinite(ptIdx)) continue;
      allIndices.add(ptIdx);
      if (field === 'cat' || field === 'xVal') {
        if (!entry.cats.has(ptIdx)) entry.cats.set(ptIdx, it);
      } else {
        entry.vals.set(ptIdx, it);
      }
    }
  }

  const sortedSeries = [...seriesMap.values()].sort((a, b) => a.seriesIndex - b.seriesIndex);
  const series: ChartSeriesMeta[] = sortedSeries.map((s) => ({
    seriesIndex: s.seriesIndex,
    titleItem: s.titleItem,
    title: (s.titleItem?.value || '').trim() || `系列 ${s.seriesIndex}`,
  }));

  const sortedIndices = [...allIndices].sort((a, b) => a - b);
  const rows: ChartTableRowBlock[] = sortedIndices.map((ptIdx) => {
    let catItem: ReportObject | undefined;
    for (const s of sortedSeries) {
      if (s.cats.has(ptIdx)) {
        catItem = s.cats.get(ptIdx);
        break;
      }
    }
    return {
      pointIndex: ptIdx,
      catItem,
      cells: sortedSeries.map((s) => ({
        seriesIndex: s.seriesIndex,
        item: s.vals.get(ptIdx),
      })),
    };
  });
  return { series, rows };
}

export function buildReaderBlocks(
  visible: ReportObject[],
  proseIndexById: Map<string, number>,
  showGroupHeaders: boolean,
  allFileItems?: ReportObject[],
): RenderBlock[] {
  const blocks: RenderBlock[] = [];
  let lastGroup = '';
  let pendingCells: ReportObject[] = [];
  let pendingWordTableId = '';
  let pendingWordTableItems: ReportObject[] = [];
  let pendingChartPart = '';
  let pendingChartItems: ReportObject[] = [];

  // Map anchored Word charts to the exact paragraph where they belong inline
  const anchoredChartsByPara = new Map<string, string[]>();
  const chartItemsByPart = new Map<string, ReportObject[]>();
  const emittedInlineCharts = new Set<string>();
  if (allFileItems) {
    for (const it of allFileItems) {
      const m = it.id.match(CHART_SERIES_ID_RE);
      if (!m) continue;
      const cp = m[1];
      const list = chartItemsByPart.get(cp) || [];
      list.push(it);
      chartItemsByPart.set(cp, list);
      if (it.anchor_after) {
        const parts = anchoredChartsByPara.get(it.anchor_after) || [];
        if (!parts.includes(cp)) {
          parts.push(cp);
          anchoredChartsByPara.set(it.anchor_after, parts);
        }
      }
    }
  }

  const flushCells = () => {
    if (!pendingCells.length) return;
    const rowMap = new Map<string, ReportObject[]>();
    for (const cell of pendingCells) {
      const rowMatch = cell.label.match(/^(?:第?\s*\d+\s*行|[A-Za-z]*(\d+)|R\d+)/);
      const rowKey = rowMatch ? rowMatch[0] : cell.label.split(/[·:：/\s]+/)[0] || cell.id;
      const list = rowMap.get(rowKey) || [];
      list.push(cell);
      rowMap.set(rowKey, list);
    }
    const rows = [...rowMap.entries()].map(([rowLabel, items]) => ({ rowLabel, items }));
    blocks.push({ kind: 'table', key: `tbl-${pendingCells[0].id}`, rows });
    pendingCells = [];
  };

  const flushChartTable = () => {
    if (!pendingChartItems.length) return;
    if (emittedInlineCharts.has(pendingChartPart)) {
      pendingChartPart = '';
      pendingChartItems = [];
      return;
    }
    const fullChartItems = chartItemsByPart.get(pendingChartPart) || pendingChartItems;
    const sourceItems =
      fullChartItems.length >= pendingChartItems.length ? fullChartItems : pendingChartItems;
    const { series, rows } = buildChartTableFromItems(pendingChartPart, sourceItems);
    blocks.push({
      kind: 'chart_table',
      key: `ctbl-${pendingChartPart}-${pendingChartItems[0].id}`,
      chartPart: pendingChartPart,
      inline: false,
      series,
      rows,
    });
    pendingChartPart = '';
    pendingChartItems = [];
  };

  const flushWordTable = () => {
    if (!pendingWordTableItems.length) return;
    const rowMap = new Map<number, Map<number, ReportObject[]>>();
    for (const it of pendingWordTableItems) {
      const r = typeof it.table_row === 'number' ? it.table_row : 0;
      const c = typeof it.table_col === 'number' ? it.table_col : 0;
      if (!rowMap.has(r)) rowMap.set(r, new Map());
      const colMap = rowMap.get(r)!;
      const list = colMap.get(c) || [];
      list.push(it);
      colMap.set(c, list);
    }
    const rows: WordTableRowBlock[] = [...rowMap.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([rowIndex, colMap]) => ({
        rowIndex,
        cells: [...colMap.entries()]
          .sort((a, b) => a[0] - b[0])
          .map(([colIndex, items]) => ({ colIndex, items })),
      }));
    blocks.push({
      kind: 'word_table',
      key: `wtbl-${pendingWordTableId}-${pendingWordTableItems[0].id}`,
      rows,
    });
    pendingWordTableId = '';
    pendingWordTableItems = [];
  };

  for (const item of visible) {
    if (showGroupHeaders && item.group && item.group !== lastGroup) {
      flushCells();
      flushWordTable();
      flushChartTable();
      if (item.group !== '正文' && !item.group.startsWith('图表')) {
        blocks.push({ kind: 'heading', key: `grp-${item.group}`, title: item.group });
      }
      lastGroup = item.group;
    }
    const chartMatch = item.id.match(CHART_SERIES_ID_RE);
    if (chartMatch) {
      flushCells();
      flushWordTable();
      const chartPart = chartMatch[1];
      if (pendingChartPart && pendingChartPart !== chartPart) {
        flushChartTable();
      }
      pendingChartPart = chartPart;
      pendingChartItems.push(item);
      continue;
    }
    flushChartTable();
    if (item.table_id) {
      flushCells();
      if (pendingWordTableId && pendingWordTableId !== item.table_id) {
        flushWordTable();
      }
      pendingWordTableId = item.table_id;
      pendingWordTableItems.push(item);
    } else if (isProseObject(item)) {
      flushCells();
      flushWordTable();
      blocks.push({
        kind: 'prose',
        item,
        paraIndex: proseIndexById.get(item.id) ?? -1,
      });
      const inlineCharts = anchoredChartsByPara.get(item.id);
      if (inlineCharts && inlineCharts.length) {
        for (const cp of inlineCharts) {
          if (emittedInlineCharts.has(cp)) continue;
          const cItems = chartItemsByPart.get(cp);
          if (!cItems || !cItems.length) continue;
          emittedInlineCharts.add(cp);
          const { series, rows } = buildChartTableFromItems(cp, cItems);
          if (series.length && rows.length) {
            blocks.push({
              kind: 'chart_table',
              key: `ctbl-inline-${cp}`,
              chartPart: cp,
              inline: true,
              series,
              rows,
            });
          }
        }
      }
    } else {
      flushWordTable();
      pendingCells.push(item);
    }
  }
  flushCells();
  flushWordTable();
  flushChartTable();
  return blocks;
}
