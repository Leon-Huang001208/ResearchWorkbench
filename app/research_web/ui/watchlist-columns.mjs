/**
 * Wind-grade Watchlist Indicator Customizer ("设置指标") & Live Extended Columns Engine.
 *
 * Runtime progressive enhancement over `.asset-wl-table` that works without `build-ui`:
 * - Adds a frosted "设置指标" trigger into `.asset-wl-toolbar`
 * - Dual-pane Liquid Glass `<dialog>` with collapsible indicator groups, live search,
 *   built-in Wind templates, custom saved templates, shuttle controls (> >> < <<),
 *   column reordering (top / up / down / bottom), and sticky left freeze (冻结前 N 列)
 * - React-safe DOM patching: hides deselected built-in cells without removing React fibers,
 *   injects extended indicator columns (sparklines, volume ratio, turnover, 60d/YTD, mcap,
 *   PE/PB with visual comparison bars, limit prices, board, industry, margin balances),
 *   and supports client-side sorting on every extended column.
 */

import { parseTableSortValue } from './table-enhance.mjs';

export const BUILTIN_COLUMN_MAP = Object.freeze([
  { id: 'idx', index: 0, pinned: true, label: '序号', width: 44 },
  { id: 'code', index: 1, pinned: true, label: '代码', width: 108 },
  { id: 'name', index: 2, pinned: true, label: '名称', width: 108 },
  { id: 'price', index: 3, label: '现价', group: 'basic', width: 82 },
  { id: 'change', index: 4, label: '涨跌', group: 'basic', width: 76 },
  { id: 'changePct', index: 5, label: '涨跌幅', group: 'basic', width: 84 },
  { id: 'amplitude', index: 6, label: '振幅', group: 'basic', width: 74 },
  { id: 'open', index: 7, label: '今开', group: 'basic', width: 78 },
  { id: 'high', index: 8, label: '最高', group: 'basic', width: 78 },
  { id: 'low', index: 9, label: '最低', group: 'basic', width: 78 },
  { id: 'volume', index: 10, label: '成交量', group: 'basic', width: 92 },
  { id: 'amount', index: 11, label: '成交额', group: 'basic', width: 92 },
]);

export const WATCHLIST_GROUPS = Object.freeze([
  { id: 'basic', label: '基本行情' },
  { id: 'extended', label: '扩展行情' },
  { id: 'valuation', label: '估值与市值' },
  { id: 'profile_margin', label: '基础与两融' },
]);

export const WATCHLIST_INDICATORS = Object.freeze([
  // Basic (React built-in + yclose)
  { id: 'price', label: '现价', group: 'basic', builtin: true, align: 'right' },
  { id: 'change', label: '涨跌', group: 'basic', builtin: true, align: 'right' },
  { id: 'changePct', label: '涨跌幅', group: 'basic', builtin: true, align: 'right' },
  { id: 'amplitude', label: '振幅', group: 'basic', builtin: true, align: 'right' },
  { id: 'open', label: '今开', group: 'basic', builtin: true, align: 'right' },
  { id: 'high', label: '最高', group: 'basic', builtin: true, align: 'right' },
  { id: 'low', label: '最低', group: 'basic', builtin: true, align: 'right' },
  { id: 'yclose', label: '昨收', group: 'basic', source: 'snapshot', format: 'price', align: 'right' },
  { id: 'volume', label: '成交量', group: 'basic', builtin: true, align: 'right' },
  { id: 'amount', label: '成交额', group: 'basic', builtin: true, align: 'right' },
  // Extended market
  { id: 'sparkline', label: '近期走势', group: 'extended', source: 'sparkline', format: 'sparkline', align: 'center', sortable: false },
  { id: 'volume_ratio', label: '量比', group: 'extended', source: 'snapshot', format: 'ratio', align: 'right' },
  { id: 'turnover_rate_pct', label: '换手率', group: 'extended', source: 'snapshot', format: 'pct', align: 'right' },
  { id: 'change_5m_pct', label: '5分钟涨速', group: 'extended', source: 'snapshot', format: 'signedPct', align: 'right' },
  { id: 'change_60d_pct', label: '60日涨跌幅', group: 'extended', source: 'snapshot', format: 'signedPct', align: 'right' },
  { id: 'change_ytd_pct', label: '年初至今', group: 'extended', source: 'snapshot', format: 'signedPct', align: 'right' },
  { id: 'limit_up_price', label: '涨停价', group: 'extended', source: 'snapshot', format: 'limitUp', align: 'right' },
  { id: 'limit_down_price', label: '跌停价', group: 'extended', source: 'snapshot', format: 'limitDown', align: 'right' },
  // Valuation & Market Cap
  { id: 'float_market_cap', label: '流通市值', group: 'valuation', source: 'snapshot', format: 'money', align: 'right' },
  { id: 'total_market_cap', label: '总市值', group: 'valuation', source: 'snapshot', format: 'money', align: 'right' },
  { id: 'pe_dynamic', label: '市盈率(动)', group: 'valuation', source: 'snapshot', format: 'ratioBar', align: 'right' },
  { id: 'pb', label: '市净率(PB)', group: 'valuation', source: 'snapshot', format: 'ratioBar', align: 'right' },
  // Profile & Margin
  { id: 'board', label: '板块', group: 'profile_margin', source: 'snapshot', format: 'board', align: 'left' },
  { id: 'industry', label: '所属行业', group: 'profile_margin', source: 'profile', format: 'text', align: 'left' },
  { id: 'listing_date', label: '上市日期', group: 'profile_margin', source: 'snapshot', format: 'text', align: 'center' },
  { id: 'margin_buy_balance', label: '融资余额', group: 'profile_margin', source: 'margin', format: 'money', align: 'right' },
  { id: 'margin_sell_balance', label: '融券余额', group: 'profile_margin', source: 'margin', format: 'money', align: 'right' },
]);

export const INDICATOR_BY_ID = new Map(WATCHLIST_INDICATORS.map((item) => [item.id, item]));

export const WATCHLIST_TEMPLATES = Object.freeze([
  {
    id: 'wind_classic',
    name: 'Wind 经典',
    description: '走势图、基本行情、量比换手、60日/YTD 与市值估值',
    freezeCount: 3,
    columns: [
      'sparkline',
      'price',
      'change',
      'changePct',
      'amplitude',
      'high',
      'low',
      'volume_ratio',
      'turnover_rate_pct',
      'volume',
      'amount',
      'change_60d_pct',
      'change_ytd_pct',
      'float_market_cap',
      'total_market_cap',
      'pe_dynamic',
      'pb',
    ],
  },
  {
    id: 'compact',
    name: '精简行情',
    description: '经典九列日内量价基础视图',
    freezeCount: 3,
    columns: ['price', 'change', 'changePct', 'amplitude', 'open', 'high', 'low', 'volume', 'amount'],
  },
  {
    id: 'valuation',
    name: '估值与市值',
    description: '聚焦市值、PE/PB、阶段涨跌与行业板块',
    freezeCount: 3,
    columns: [
      'price',
      'changePct',
      'float_market_cap',
      'total_market_cap',
      'pe_dynamic',
      'pb',
      'change_60d_pct',
      'change_ytd_pct',
      'industry',
      'board',
    ],
  },
  {
    id: 'momentum',
    name: '动量与两融',
    description: '聚焦 5 分钟涨速、量比换手、涨停价与两融余额',
    freezeCount: 3,
    columns: [
      'sparkline',
      'price',
      'changePct',
      'change_5m_pct',
      'volume_ratio',
      'turnover_rate_pct',
      'amplitude',
      'amount',
      'limit_up_price',
      'margin_buy_balance',
      'margin_sell_balance',
    ],
  },
]);

const BOARD_LABELS = {
  main: '主板',
  star: '科创板',
  chinext: '创业板',
  beijing: '北交所',
};

function toFinite(val) {
  if (val === null || val === undefined || val === '') return null;
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

export function normalizeColumnConfig(raw) {
  const def = WATCHLIST_TEMPLATES[0];
  const cols = Array.isArray(raw?.columns)
    ? [...new Set(raw.columns.filter((id) => INDICATOR_BY_ID.has(id)))]
    : [...def.columns];
  const finalCols = cols.length ? cols : [...def.columns];
  const freezeRaw = Number(raw?.freezeCount);
  const freezeCount = Number.isFinite(freezeRaw) ? Math.max(0, Math.min(6, Math.round(freezeRaw))) : def.freezeCount;
  const customTemplates = Array.isArray(raw?.customTemplates)
    ? raw.customTemplates
        .filter((t) => t && typeof t.name === 'string' && Array.isArray(t.columns) && t.columns.length)
        .slice(0, 12)
        .map((t) => ({
          id: String(t.id || `custom-${t.name}`),
          name: t.name.trim().slice(0, 24),
          freezeCount: Math.max(0, Math.min(6, Math.round(Number(t.freezeCount) || 3))),
          columns: [...new Set(t.columns.filter((id) => INDICATOR_BY_ID.has(id)))],
        }))
        .filter((t) => t.name && t.columns.length)
    : [];
  return { columns: finalCols, freezeCount, customTemplates };
}

export function formatExtendedValue(def, value) {
  if (def.format === 'board') {
    const label = BOARD_LABELS[String(value || '').toLowerCase()] || (value ? String(value) : '—');
    return { text: label, tone: '', num: null };
  }
  if (def.format === 'text') {
    const s = String(value || '').trim();
    return { text: s || '—', tone: '', num: null };
  }
  const n = toFinite(value);
  if (n === null) return { text: '—', tone: '', num: null };
  if (def.format === 'price') return { text: n.toFixed(2), tone: '', num: n };
  if (def.format === 'limitUp') return { text: n.toFixed(2), tone: 'tone-up', num: n };
  if (def.format === 'limitDown') return { text: n.toFixed(2), tone: 'tone-down', num: n };
  if (def.format === 'ratio' || def.format === 'ratioBar') return { text: n.toFixed(2), tone: n < 0 ? 'tone-down' : '', num: n };
  if (def.format === 'pct') return { text: `${n.toFixed(2)}%`, tone: '', num: n };
  if (def.format === 'signedPct') {
    const sign = n > 0 ? '+' : '';
    const tone = n > 0 ? 'tone-up' : n < 0 ? 'tone-down' : '';
    return { text: `${sign}${n.toFixed(2)}%`, tone, num: n };
  }
  if (def.format === 'money') {
    const abs = Math.abs(n);
    if (abs >= 1e8) return { text: `${(n / 1e8).toFixed(abs >= 1e10 ? 0 : 2)}亿`, tone: '', num: n };
    if (abs >= 1e4) return { text: `${(n / 1e4).toFixed(1)}万`, tone: '', num: n };
    return { text: n.toFixed(0), tone: '', num: n };
  }
  return { text: String(n), tone: '', num: n };
}

export function buildSparklineSVG(points) {
  if (!Array.isArray(points) || points.length < 2) {
    return '<span class="rwb-wl-spark-empty">—</span>';
  }
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const w = 64;
  const h = 22;
  const pad = 2;
  const coords = points
    .map((val, idx) => {
      const x = pad + (idx / (points.length - 1)) * (w - pad * 2);
      const y = h - pad - ((val - min) / span) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  const delta = points.at(-1) - points[0];
  const cls = delta > 0 ? 'tone-up' : delta < 0 ? 'tone-down' : 'tone-flat';
  const baseY = (h - pad - ((points[0] - min) / span) * (h - pad * 2)).toFixed(1);
  return `<svg class="rwb-wl-spark ${cls}" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true"><line x1="0" y1="${baseY}" x2="${w}" y2="${baseY}" class="rwb-wl-spark-base"/><polyline fill="none" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" stroke-linecap="round" points="${coords}"/></svg>`;
}

export function createWatchlistColumnsController({
  doc = globalThis.document,
  storage = globalThis.localStorage,
  getAccountId = () => globalThis.__RWB_USER_ID__ || 'single-user',
  getQuotes = () => ({}),
  getExtended = () => ({}),
  requestExtended = async () => {},
  onToast = () => {},
  onConfigChange = () => {},
} = {}) {
  let activeSort = { colId: '', dir: 'none' };
  let dialog = null;
  let previousFocus = null;
  let lastRoot = null;
  let lastExtendedRequestKey = '';
  let configCache = null;
  let configAccount = '';
  let applying = false;
  const observedTables = new WeakSet();
  const observers = new Set();

  function storageKey() {
    const id = String(getAccountId() || 'single-user').trim() || 'single-user';
    return `rwb.watchlist.columns.v1:${id}`;
  }

  function loadConfig() {
    const acct = storageKey();
    if (configCache && configAccount === acct) return configCache;
    try {
      const raw = storage?.getItem?.(acct);
      configCache = normalizeColumnConfig(raw ? JSON.parse(raw) : null);
    } catch {
      configCache = normalizeColumnConfig(null);
    }
    configAccount = acct;
    return configCache;
  }

  function saveConfig(next) {
    configCache = normalizeColumnConfig(next);
    configAccount = storageKey();
    try {
      storage?.setItem?.(configAccount, JSON.stringify(configCache));
    } catch {
      /* Ignore storage quota errors */
    }
    try {
      onConfigChange(configCache);
    } catch {
      /* Ignore listener errors */
    }
    return configCache;
  }

  function requiredSources(columns) {
    let needMarketSnapshot = false;
    let needSparkline = false;
    let needProfile = false;
    let needMargin = false;
    for (const id of columns) {
      const def = INDICATOR_BY_ID.get(id);
      if (!def || def.builtin) continue;
      if (def.source === 'snapshot') needMarketSnapshot = true;
      else if (def.source === 'sparkline') needSparkline = true;
      else if (def.source === 'profile') needProfile = true;
      else if (def.source === 'margin') needMargin = true;
    }
    return { needMarketSnapshot, needSparkline, needProfile, needMargin };
  }

  function tagBuiltinCells(row) {
    if (!row) return;
    const cells = [...(row.cells || row.children || [])].filter(
      (c) => (c.tagName === 'TH' || c.tagName === 'TD') && !c.dataset?.rwbWlExt,
    );
    if (cells.length < 12) return;
    BUILTIN_COLUMN_MAP.forEach((col, i) => {
      const cell = cells[i];
      if (cell && !cell.dataset.rwbWlBuiltin) {
        cell.dataset.rwbWlBuiltin = col.id;
      }
    });
    const last = cells[12];
    if (last && !last.dataset.rwbWlBuiltin) {
      last.dataset.rwbWlBuiltin = 'act';
    }
  }

  function extractRowSymbol(tr) {
    const codeCell =
      tr.querySelector?.('[data-rwb-wl-builtin="code"]') ||
      (tr.cells || tr.children || [])[1];
    const text = String(codeCell?.textContent || '').trim().toUpperCase();
    return /^[0-9A-Z._-]{4,16}$/.test(text) ? text : '';
  }

  function sortStockRows(table, colId) {
    const tbody = table.tBodies?.[0] || table.querySelector?.('tbody');
    if (!tbody) return;
    const allRows = [...(tbody.rows || tbody.children || [])].filter((r) => r.tagName === 'TR');
    const stockRows = allRows.filter((r) => extractRowSymbol(r));
    const trailingRows = allRows.filter((r) => !extractRowSymbol(r));
    if (stockRows.length < 2) return;

    const prevDir = activeSort.colId === colId ? activeSort.dir : 'none';
    const nextDir = prevDir === 'none' ? 'descending' : prevDir === 'descending' ? 'ascending' : 'none';
    activeSort = { colId: nextDir === 'none' ? '' : colId, dir: nextDir };

    for (const th of table.querySelectorAll?.('th[data-rwb-wl-ext]') || []) {
      th.setAttribute('aria-sort', th.dataset.rwbWlExt === activeSort.colId ? activeSort.dir : 'none');
    }
    if (nextDir === 'none') return;

    const factor = nextDir === 'ascending' ? 1 : -1;
    const ordered = stockRows
      .map((row, idx) => {
        const cell = row.querySelector?.(`td[data-rwb-wl-ext="${colId}"]`);
        const rawVal = cell?.dataset?.sortVal !== undefined && cell.dataset.sortVal !== ''
          ? { kind: 'number', value: Number(cell.dataset.sortVal) }
          : parseTableSortValue(cell?.textContent);
        return { row, idx, parsed: rawVal };
      })
      .sort((a, b) => {
        if (a.parsed.kind === 'empty' && b.parsed.kind === 'empty') return a.idx - b.idx;
        if (a.parsed.kind === 'empty') return 1;
        if (b.parsed.kind === 'empty') return -1;
        if (a.parsed.kind === 'number' && b.parsed.kind === 'number') {
          if (a.parsed.value !== b.parsed.value) return (a.parsed.value - b.parsed.value) * factor;
          return a.idx - b.idx;
        }
        const cmp = String(a.parsed.value).localeCompare(String(b.parsed.value), 'zh-CN');
        return cmp !== 0 ? cmp * factor : a.idx - b.idx;
      })
      .map((item) => item.row);

    for (const row of [...ordered, ...trailingRows]) {
      tbody.appendChild(row);
    }
  }

  function applyStickyFreeze(table, orderedIds, freezeCount) {
    const thead = table.tHead || table.querySelector?.('thead');
    const tbody = table.tBodies?.[0] || table.querySelector?.('tbody');
    if (!thead || !tbody) return;
    const headerRow = (thead.rows || thead.children || [])[0];
    if (!headerRow) return;

    const visibleIds = ['idx', 'code', 'name', ...orderedIds];
    const frozenCount = Math.min(freezeCount, visibleIds.length);
    const frozenIds = new Set(visibleIds.slice(0, frozenCount));
    const edgeId = frozenCount > 0 ? visibleIds[frozenCount - 1] : '';

    // Compute left offsets from live header widths (with deterministic defaults).
    const defaultWidthById = new Map(BUILTIN_COLUMN_MAP.map((c) => [c.id, c.width]));
    const leftOffsetById = new Map();
    let offset = 0;
    for (let i = 0; i < frozenCount; i += 1) {
      const id = visibleIds[i];
      leftOffsetById.set(id, offset);
      const th =
        headerRow.querySelector?.(`[data-rwb-wl-builtin="${id}"]`) ||
        headerRow.querySelector?.(`[data-rwb-wl-ext="${id}"]`);
      const measured = th?.getBoundingClientRect?.()?.width || th?.offsetWidth || defaultWidthById.get(id) || 88;
      offset += Math.round(measured);
    }

    const applyRow = (row) => {
      const cells = [...(row.cells || row.children || [])];
      for (const cell of cells) {
        const id = cell.dataset?.rwbWlBuiltin || cell.dataset?.rwbWlExt || '';
        const isFrozen = Boolean(id && frozenIds.has(id));
        cell.classList?.toggle?.('rwb-wl-frozen', isFrozen);
        cell.classList?.toggle?.('rwb-wl-frozen-edge', isFrozen && id === edgeId);
        if (isFrozen) {
          cell.style.left = `${leftOffsetById.get(id) || 0}px`;
        } else if (cell.style?.left) {
          cell.style.left = '';
        }
      }
    };

    applyRow(headerRow);
    for (const tr of tbody.rows || tbody.children || []) {
      if (extractRowSymbol(tr)) applyRow(tr);
    }
  }

  function applyToTable(table) {
    if (!table || applying) return false;
    applying = true;
    try {
      return applyToTableInner(table);
    } finally {
      applying = false;
    }
  }

  function applyToTableInner(table) {
    if (!table) return false;
    const cfg = loadConfig();
    const thead = table.tHead || table.querySelector?.('thead');
    const tbody = table.tBodies?.[0] || table.querySelector?.('tbody');
    if (!thead || !tbody) return false;

    const headerRow = (thead.rows || thead.children || [])[0];
    if (!headerRow) return false;
    tagBuiltinCells(headerRow);

    const stockRows = [];
    const specialRows = [];
    for (const tr of tbody.rows || tbody.children || []) {
      if (tr.tagName !== 'TR') continue;
      if (extractRowSymbol(tr)) {
        tagBuiltinCells(tr);
        stockRows.push(tr);
      } else {
        specialRows.push(tr);
      }
    }

    const selectedSet = new Set(cfg.columns);
    const quotes = getQuotes() || {};
    const extended = getExtended() || {};
    const symbols = stockRows.map(extractRowSymbol).filter(Boolean);

    // Precompute max absolute values per ratioBar column for Wind-style mini proportion bars.
    const barMaxByCol = new Map();
    for (const id of cfg.columns) {
      const def = INDICATOR_BY_ID.get(id);
      if (!def || def.format !== 'ratioBar') continue;
      let maxAbs = 0;
      for (const sym of symbols) {
        const n = toFinite(extended[sym]?.[id] ?? quotes[sym]?.[id]);
        if (n !== null && Math.abs(n) > maxAbs) maxAbs = Math.abs(n);
      }
      if (maxAbs > 0) barMaxByCol.set(id, maxAbs);
    }

    // 1. Update header row: hide unselected built-ins, create/update extended headers, reorder.
    const actTh = headerRow.querySelector?.('[data-rwb-wl-builtin="act"]');
    for (const col of BUILTIN_COLUMN_MAP) {
      if (col.pinned) continue;
      const th = headerRow.querySelector?.(`[data-rwb-wl-builtin="${col.id}"]`);
      if (th) th.hidden = !selectedSet.has(col.id);
    }
    for (const stale of [...(headerRow.querySelectorAll?.('th[data-rwb-wl-ext]') || [])]) {
      if (!selectedSet.has(stale.dataset.rwbWlExt)) stale.remove();
    }
    for (const id of cfg.columns) {
      const def = INDICATOR_BY_ID.get(id);
      if (!def || def.builtin) continue;
      let th = headerRow.querySelector?.(`th[data-rwb-wl-ext="${id}"]`);
      if (!th) {
        th = doc.createElement('th');
        th.setAttribute('scope', 'col');
        th.dataset.rwbWlExt = id;
        th.className = `rwb-wl-ext-col col-${def.align === 'left' ? 'text' : def.align === 'center' ? 'center' : 'num'}${def.sortable !== false ? ' rwb-th-sortable' : ''}`;
        th.textContent = def.label;
        if (def.sortable !== false) {
          th.setAttribute('tabindex', '0');
          th.setAttribute('aria-sort', activeSort.colId === id ? activeSort.dir : 'none');
          const onSort = (event) => {
            if (event.type === 'keydown' && event.key !== 'Enter' && event.key !== ' ') return;
            if (event.type === 'keydown') event.preventDefault?.();
            sortStockRows(table, id);
          };
          th.addEventListener?.('click', onSort);
          th.addEventListener?.('keydown', onSort);
        }
        if (actTh && headerRow.insertBefore) headerRow.insertBefore(th, actTh);
        else headerRow.appendChild(th);
      }
    }

    // Reorder visible header cells to match user's exact selected sequence.
    const orderRowCells = (row) => {
      const actCell = row.querySelector?.('[data-rwb-wl-builtin="act"]');
      const desired = ['idx', 'code', 'name', ...cfg.columns];
      for (const id of desired) {
        const cell =
          row.querySelector?.(`[data-rwb-wl-builtin="${id}"]`) ||
          row.querySelector?.(`[data-rwb-wl-ext="${id}"]`);
        if (!cell) continue;
        if (actCell && row.insertBefore) row.insertBefore(cell, actCell);
        else row.appendChild(cell);
      }
      if (actCell) row.appendChild(actCell);
    };
    orderRowCells(headerRow);

    // 2. Update every stock row with extended cells & values.
    for (const tr of stockRows) {
      const sym = extractRowSymbol(tr);
      const q = quotes[sym] || {};
      const ext = extended[sym] || {};
      const actTd = tr.querySelector?.('[data-rwb-wl-builtin="act"]');

      for (const col of BUILTIN_COLUMN_MAP) {
        if (col.pinned) continue;
        const td = tr.querySelector?.(`[data-rwb-wl-builtin="${col.id}"]`);
        if (td) td.hidden = !selectedSet.has(col.id);
      }
      for (const stale of [...(tr.querySelectorAll?.('td[data-rwb-wl-ext]') || [])]) {
        if (!selectedSet.has(stale.dataset.rwbWlExt)) stale.remove();
      }

      for (const id of cfg.columns) {
        const def = INDICATOR_BY_ID.get(id);
        if (!def || def.builtin) continue;
        let td = tr.querySelector?.(`td[data-rwb-wl-ext="${id}"]`);
        if (!td) {
          td = doc.createElement('td');
          td.dataset.rwbWlExt = id;
          if (actTd && tr.insertBefore) tr.insertBefore(td, actTd);
          else tr.appendChild(td);
        }
        const alignClass = def.align === 'left' ? 'col-text' : def.align === 'center' ? 'col-center' : 'col-num';
        if (def.format === 'sparkline') {
          td.className = `rwb-wl-ext-col ${alignClass} rwb-wl-spark-cell`;
          const pts = ext.sparkline;
          const sig = Array.isArray(pts) ? pts.join(',') : '';
          if (td.dataset.sparkSig !== sig) {
            td.dataset.sparkSig = sig;
            td.innerHTML = buildSparklineSVG(pts);
          }
        } else {
          const rawVal = id === 'yclose' ? (q.yclose ?? q.prev_close ?? ext.yclose) : (ext[id] ?? q[id]);
          const formatted = formatExtendedValue(def, rawVal);
          td.className = `rwb-wl-ext-col ${alignClass}${formatted.tone ? ` ${formatted.tone}` : ''}`;
          td.dataset.sortVal = formatted.num !== null ? String(formatted.num) : '';
          if (def.format === 'ratioBar' && formatted.num !== null && barMaxByCol.has(id)) {
            const pct = Math.min(100, Math.max(6, Math.round((Math.abs(formatted.num) / barMaxByCol.get(id)) * 100)));
            const barTone = formatted.num < 0 ? 'is-neg' : 'is-pos';
            td.classList?.add?.('rwb-wl-bar-cell');
            td.innerHTML = `<span class="rwb-wl-bar-track" aria-hidden="true"><span class="rwb-wl-bar-fill ${barTone}" style="width:${pct}%"></span></span><span class="rwb-wl-bar-val">${formatted.text}</span>`;
          } else {
            td.textContent = formatted.text;
          }
        }
      }
      orderRowCells(tr);
    }

    // 3. Keep inline-add row colspan synced to exact visible column count.
    const visibleColCount = 3 + cfg.columns.length + (actTh ? 1 : 0);
    for (const tr of specialRows) {
      const spanCell = tr.querySelector?.('td[colspan]') || (tr.cells || tr.children || [])[0];
      if (spanCell && (spanCell.colSpan > 1 || spanCell.getAttribute?.('colspan'))) {
        spanCell.colSpan = visibleColCount;
        spanCell.setAttribute?.('colspan', String(visibleColCount));
      }
    }

    // 4. Apply sticky left column freeze.
    applyStickyFreeze(table, cfg.columns, cfg.freezeCount);

    // 5. Trigger lazy DataHub fetch for newly needed extended metrics.
    const sources = requiredSources(cfg.columns);
    if (
      symbols.length &&
      (sources.needMarketSnapshot || sources.needSparkline || sources.needProfile || sources.needMargin)
    ) {
      const reqKey = `${symbols.join(',')}|${Number(sources.needMarketSnapshot)}${Number(sources.needSparkline)}${Number(sources.needProfile)}${Number(sources.needMargin)}`;
      if (reqKey !== lastExtendedRequestKey) {
        lastExtendedRequestKey = reqKey;
        void requestExtended(symbols, sources);
      }
    }
    return true;
  }

  function openDialog() {
    if (!doc?.body) return;
    previousFocus = doc.activeElement || null;
    if (dialog && dialog.isConnected) dialog.remove();

    const cfg = loadConfig();
    let draftCols = [...cfg.columns];
    let draftFreeze = cfg.freezeCount;
    let draftTemplates = [...cfg.customTemplates];
    let leftTab = 'indicators'; // 'indicators' | 'wind' | 'mine'
    let query = '';
    let selectedLeftId = '';
    let selectedRightId = draftCols[0] || '';
    let savingTemplate = false;
    let draggingColId = '';
    const openGroups = new Set(['basic', 'extended', 'valuation']);
    const matchesTemplate = (tpl) =>
      tpl &&
      tpl.freezeCount === draftFreeze &&
      tpl.columns.length === draftCols.length &&
      tpl.columns.every((c, i) => c === draftCols[i]);

    dialog = doc.createElement('dialog');
    dialog.className = 'rwb-wl-col-dialog';
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'rwb-wl-col-title');

    const closeModal = () => {
      if (dialog) {
        if (typeof dialog.close === 'function' && dialog.open) {
          try { dialog.close(); } catch { /* ignore */ }
        } else {
          dialog.open = false;
        }
        dialog.remove();
        dialog = null;
      }
      if (previousFocus?.isConnected && typeof previousFocus.focus === 'function') {
        try { previousFocus.focus({ preventScroll: true }); } catch { /* ignore */ }
      }
    };

    const renderDialog = () => {
      const selectedSet = new Set(draftCols);
      const q = query.trim().toLowerCase();

      const leftListHtml = () => {
        if (leftTab === 'wind') {
          return `<div class="rwb-wl-tpl-list">${WATCHLIST_TEMPLATES.map((tpl) => {
            const active = matchesTemplate(tpl);
            return `<button type="button" class="rwb-wl-tpl-item${active ? ' is-active' : ''}" data-apply-tpl="${tpl.id}"><span class="rwb-wl-tpl-head"><strong>${tpl.name}</strong>${active ? '<em class="rwb-wl-tpl-badge">当前</em>' : ''}</span><small>${tpl.description}</small><span>${tpl.columns.length} 列 · 冻结 ${tpl.freezeCount} 列</span></button>`;
          }).join('')}</div>`;
        }
        if (leftTab === 'mine') {
          if (!draftTemplates.length) {
            return '<div class="rwb-wl-empty">暂无自定义模板，可点击下方「保存模板」保存当前配置。</div>';
          }
          return `<div class="rwb-wl-tpl-list">${draftTemplates.map((tpl) => {
            const active = matchesTemplate(tpl);
            return `<div class="rwb-wl-tpl-row"><button type="button" class="rwb-wl-tpl-item${active ? ' is-active' : ''}" data-apply-custom="${tpl.id}"><span class="rwb-wl-tpl-head"><strong>${tpl.name}</strong>${active ? '<em class="rwb-wl-tpl-badge">当前</em>' : ''}</span><span>${tpl.columns.length} 列 · 冻结 ${tpl.freezeCount} 列</span></button><button type="button" class="rwb-wl-tpl-del" data-del-custom="${tpl.id}" aria-label="删除模板 ${tpl.name}">×</button></div>`;
          }).join('')}</div>`;
        }
        return WATCHLIST_GROUPS.map((group) => {
          const items = WATCHLIST_INDICATORS.filter(
            (item) =>
              item.group === group.id &&
              (!q || item.label.toLowerCase().includes(q) || item.id.toLowerCase().includes(q)),
          );
          if (!items.length) return '';
          const isOpen = Boolean(q) || openGroups.has(group.id);
          return `<details class="rwb-wl-group" data-group="${group.id}" ${isOpen ? 'open' : ''}>
            <summary>${group.label}<span>${items.length}</span></summary>
            <div class="rwb-wl-group-items">${items.map((item) => {
              const picked = selectedSet.has(item.id);
              const active = selectedLeftId === item.id;
              return `<button type="button" class="rwb-wl-item${picked ? ' is-picked' : ''}${active ? ' is-selected' : ''}" data-left-id="${item.id}"><span>${item.label}</span>${picked ? '<small>已选</small>' : ''}</button>`;
            }).join('')}</div>
          </details>`;
        }).join('') || '<div class="rwb-wl-empty">未找到匹配指标</div>';
      };

      const rightListHtml = draftCols
        .map((id, idx) => {
          const def = INDICATOR_BY_ID.get(id);
          if (!def) return '';
          const active = selectedRightId === id;
          return `<div class="rwb-wl-item rwb-wl-right-item${active ? ' is-selected' : ''}" draggable="true" data-right-id="${id}" role="option" aria-selected="${active}" tabindex="0"><span class="rwb-wl-drag-grip" aria-hidden="true">⋮⋮</span><span class="rwb-wl-item-idx">${idx + 1}</span><span class="rwb-wl-item-name">${def.label}</span>${draftCols.length > 1 ? `<button type="button" class="rwb-wl-item-rm" data-quick-remove="${id}" aria-label="移除 ${def.label}" tabindex="-1">×</button>` : ''}</div>`;
        })
        .join('');

      dialog.innerHTML = `
        <header class="rwb-wl-col-head">
          <div>
            <h2 id="rwb-wl-col-title">设置自选股指标</h2>
            <p class="rwb-wl-col-sub">双击或拖拽调整指标列、冻结列与模板</p>
          </div>
          <button type="button" class="rwb-wl-col-close" data-wl-close aria-label="关闭">×</button>
        </header>
        <div class="rwb-wl-col-body">
          <section class="rwb-wl-pane rwb-wl-pane-left">
            <div class="rwb-wl-pane-tabs" role="tablist">
              <button type="button" role="tab" aria-selected="${leftTab === 'indicators'}" data-left-tab="indicators">待选指标</button>
              <button type="button" role="tab" aria-selected="${leftTab === 'wind'}" data-left-tab="wind">Wind 模板</button>
              <button type="button" role="tab" aria-selected="${leftTab === 'mine'}" data-left-tab="mine">我的模板</button>
            </div>
            <div class="rwb-wl-pane-scroll">${leftListHtml()}</div>
            ${leftTab === 'indicators' ? `<div class="rwb-wl-pane-search"><input type="search" data-wl-search value="${query.replace(/"/g, '&quot;')}" placeholder="搜索指标关键字…" autocomplete="off"></div>` : ''}
          </section>
          <div class="rwb-wl-shuttle" aria-label="增删指标操作">
            <button type="button" class="button" data-shuttle="add" title="添加选中指标" ${!selectedLeftId || selectedSet.has(selectedLeftId) ? 'disabled' : ''}>&gt;</button>
            <button type="button" class="button" data-shuttle="add-all" title="添加全部指标">&gt;&gt;</button>
            <button type="button" class="button" data-shuttle="remove" title="移除选中指标" ${!selectedRightId || draftCols.length <= 1 ? 'disabled' : ''}>&lt;</button>
            <button type="button" class="button" data-shuttle="reset-basic" title="仅保留精简基础列">&lt;&lt;</button>
          </div>
          <section class="rwb-wl-pane rwb-wl-pane-right">
            <div class="rwb-wl-right-head">
              <strong>显示指标（${draftCols.length}）</strong>
              <span class="rwb-wl-freeze-label">冻结前 <span class="rwb-wl-stepper"><button type="button" data-freeze-step="-1" aria-label="减少冻结列" ${draftFreeze <= 0 ? 'disabled' : ''}>−</button><strong data-wl-freeze-val>${draftFreeze}</strong><button type="button" data-freeze-step="1" aria-label="增加冻结列" ${draftFreeze >= 6 ? 'disabled' : ''}>+</button></span> 列</span>
            </div>
            <div class="rwb-wl-right-body">
              <div class="rwb-wl-pane-scroll">${rightListHtml}</div>
              <div class="rwb-wl-order-btns" aria-label="调整列顺序">
                <button type="button" class="button" data-order="top" title="置顶" ${!selectedRightId || draftCols[0] === selectedRightId ? 'disabled' : ''}>⤒</button>
                <button type="button" class="button" data-order="up" title="上移" ${!selectedRightId || draftCols[0] === selectedRightId ? 'disabled' : ''}>↑</button>
                <button type="button" class="button" data-order="down" title="下移" ${!selectedRightId || draftCols.at(-1) === selectedRightId ? 'disabled' : ''}>↓</button>
                <button type="button" class="button" data-order="bottom" title="置底" ${!selectedRightId || draftCols.at(-1) === selectedRightId ? 'disabled' : ''}>⤓</button>
              </div>
            </div>
          </section>
        </div>
        ${savingTemplate ? `<div class="rwb-wl-save-tpl-bar"><input type="text" maxlength="24" data-tpl-name placeholder="输入模板名称，例如：我的价值选股"><button type="button" class="button primary" data-tpl-save-confirm>保存</button><button type="button" class="button" data-tpl-save-cancel>取消</button></div>` : ''}
        <footer class="rwb-wl-col-foot">
          <div class="rwb-wl-foot-left">
            <button type="button" class="button" data-wl-action="restore">恢复默认</button>
            <button type="button" class="button" data-wl-action="save-tpl">保存模板</button>
          </div>
          <div class="rwb-wl-foot-right">
            <button type="button" class="button" data-wl-close>取消</button>
            <button type="button" class="button primary" data-wl-action="apply">应用</button>
          </div>
        </footer>
      `;
    };

    const moveRight = (dir) => {
      const idx = draftCols.indexOf(selectedRightId);
      if (idx < 0) return;
      const next = [...draftCols];
      const [item] = next.splice(idx, 1);
      if (dir === 'top') next.unshift(item);
      else if (dir === 'up') next.splice(Math.max(0, idx - 1), 0, item);
      else if (dir === 'down') next.splice(Math.min(next.length, idx + 1), 0, item);
      else if (dir === 'bottom') next.push(item);
      draftCols = next;
      renderDialog();
    };

    dialog.addEventListener('click', (event) => {
      if (event.target === dialog) { closeModal(); return; }
      const quickRm = event.target?.closest?.('[data-quick-remove]');
      if (quickRm && draftCols.length > 1) {
        const rmId = quickRm.dataset.quickRemove;
        const idx = draftCols.indexOf(rmId);
        draftCols = draftCols.filter((id) => id !== rmId);
        if (selectedRightId === rmId) selectedRightId = draftCols[Math.min(idx, draftCols.length - 1)] || '';
        renderDialog();
        return;
      }
      const rightRow = event.target?.closest?.('[data-right-id]');
      if (rightRow) {
        selectedRightId = rightRow.dataset.rightId;
        renderDialog();
        return;
      }
      const target = event.target?.closest?.('button, summary');
      if (!target) return;

      if (target.dataset.freezeStep) {
        const delta = Number(target.dataset.freezeStep);
        if (Number.isFinite(delta)) {
          draftFreeze = Math.max(0, Math.min(6, draftFreeze + delta));
          renderDialog();
        }
        return;
      }

      if (target.tagName === 'SUMMARY') {
        const g = target.parentNode?.dataset?.group;
        if (g) {
          if (openGroups.has(g)) openGroups.delete(g);
          else openGroups.add(g);
        }
        return;
      }
      if ('wlClose' in target.dataset) { closeModal(); return; }
      if (target.dataset.leftTab) { leftTab = target.dataset.leftTab; renderDialog(); return; }
      if (target.dataset.leftId) {
        selectedLeftId = target.dataset.leftId;
        renderDialog();
        return;
      }
      if (target.dataset.rightId) {
        selectedRightId = target.dataset.rightId;
        renderDialog();
        return;
      }
      if (target.dataset.applyTpl) {
        const tpl = WATCHLIST_TEMPLATES.find((t) => t.id === target.dataset.applyTpl);
        if (tpl) {
          draftCols = [...tpl.columns];
          draftFreeze = tpl.freezeCount;
          selectedRightId = draftCols[0] || '';
          renderDialog();
        }
        return;
      }
      if (target.dataset.applyCustom) {
        const tpl = draftTemplates.find((t) => t.id === target.dataset.applyCustom);
        if (tpl) {
          draftCols = [...tpl.columns];
          draftFreeze = tpl.freezeCount;
          selectedRightId = draftCols[0] || '';
          renderDialog();
        }
        return;
      }
      if (target.dataset.delCustom) {
        draftTemplates = draftTemplates.filter((t) => t.id !== target.dataset.delCustom);
        saveConfig({ columns: cfg.columns, freezeCount: cfg.freezeCount, customTemplates: draftTemplates });
        renderDialog();
        return;
      }
      if (target.dataset.shuttle) {
        const op = target.dataset.shuttle;
        if (op === 'add' && selectedLeftId && !draftCols.includes(selectedLeftId)) {
          draftCols = [...draftCols, selectedLeftId];
          selectedRightId = selectedLeftId;
        } else if (op === 'add-all') {
          draftCols = WATCHLIST_INDICATORS.map((i) => i.id);
        } else if (op === 'remove' && selectedRightId && draftCols.length > 1) {
          const idx = draftCols.indexOf(selectedRightId);
          draftCols = draftCols.filter((id) => id !== selectedRightId);
          selectedRightId = draftCols[Math.min(idx, draftCols.length - 1)] || '';
        } else if (op === 'reset-basic') {
          draftCols = [...WATCHLIST_TEMPLATES[1].columns];
          selectedRightId = draftCols[0] || '';
        }
        renderDialog();
        return;
      }
      if (target.dataset.order) { moveRight(target.dataset.order); return; }
      if ('tplSaveCancel' in target.dataset) { savingTemplate = false; renderDialog(); return; }
      if ('tplSaveConfirm' in target.dataset) {
        const nameInput = dialog.querySelector('[data-tpl-name]');
        const cleanName = String(nameInput?.value || '').trim().slice(0, 24);
        if (!cleanName) { nameInput?.focus?.(); return; }
        const id = `custom-${Date.now()}`;
        draftTemplates = [
          ...draftTemplates.filter((t) => t.name !== cleanName),
          { id, name: cleanName, columns: [...draftCols], freezeCount: draftFreeze },
        ].slice(-12);
        saveConfig({ columns: cfg.columns, freezeCount: cfg.freezeCount, customTemplates: draftTemplates });
        savingTemplate = false;
        leftTab = 'mine';
        renderDialog();
        onToast(`已保存模板「${cleanName}」`);
        return;
      }
      if (target.dataset.wlAction === 'restore') {
        draftCols = [...WATCHLIST_TEMPLATES[0].columns];
        draftFreeze = WATCHLIST_TEMPLATES[0].freezeCount;
        selectedRightId = draftCols[0] || '';
        renderDialog();
        return;
      }
      if (target.dataset.wlAction === 'save-tpl') {
        savingTemplate = true;
        renderDialog();
        dialog.querySelector('[data-tpl-name]')?.focus?.();
        return;
      }
      if (target.dataset.wlAction === 'apply') {
        saveConfig({ columns: draftCols, freezeCount: draftFreeze, customTemplates: draftTemplates });
        lastExtendedRequestKey = '';
        closeModal();
        if (lastRoot) scan(lastRoot);
        onToast(`已应用自选指标配置（${draftCols.length} 列，冻结前 ${draftFreeze} 列）`);
      }
    });

    dialog.addEventListener('dblclick', (event) => {
      const btn = event.target?.closest?.('[data-left-id], [data-right-id]');
      if (!btn) return;
      if (btn.dataset.leftId && !draftCols.includes(btn.dataset.leftId)) {
        draftCols = [...draftCols, btn.dataset.leftId];
        selectedRightId = btn.dataset.leftId;
        renderDialog();
      } else if (btn.dataset.rightId && draftCols.length > 1) {
        draftCols = draftCols.filter((id) => id !== btn.dataset.rightId);
        selectedRightId = draftCols[0] || '';
        renderDialog();
      }
    });

    dialog.addEventListener('dragstart', (event) => {
      const row = event.target?.closest?.('[data-right-id]');
      if (!row) return;
      draggingColId = row.dataset.rightId;
      selectedRightId = draggingColId;
      row.classList?.add?.('is-dragging');
      try {
        event.dataTransfer?.setData?.('text/plain', draggingColId);
        if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
      } catch { /* ignore */ }
    });

    dialog.addEventListener('dragover', (event) => {
      if (!draggingColId) return;
      const row = event.target?.closest?.('[data-right-id]');
      if (!row || row.dataset.rightId === draggingColId) return;
      event.preventDefault?.();
      for (const el of dialog.querySelectorAll?.('.is-drag-over') || []) {
        if (el !== row) el.classList?.remove?.('is-drag-over');
      }
      row.classList?.add?.('is-drag-over');
    });

    dialog.addEventListener('drop', (event) => {
      if (!draggingColId) return;
      const targetRow = event.target?.closest?.('[data-right-id]');
      const fromIdx = draftCols.indexOf(draggingColId);
      const toIdx = targetRow ? draftCols.indexOf(targetRow.dataset.rightId) : -1;
      draggingColId = '';
      if (fromIdx >= 0 && toIdx >= 0 && fromIdx !== toIdx) {
        event.preventDefault?.();
        const next = [...draftCols];
        const [moved] = next.splice(fromIdx, 1);
        next.splice(toIdx, 0, moved);
        draftCols = next;
        selectedRightId = moved;
        renderDialog();
      }
    });

    dialog.addEventListener('dragend', () => {
      draggingColId = '';
      for (const el of dialog?.querySelectorAll?.('.is-dragging, .is-drag-over') || []) {
        el.classList?.remove?.('is-dragging', 'is-drag-over');
      }
    });

    dialog.addEventListener('input', (event) => {
      if (event.target?.matches?.('[data-wl-search]')) {
        const pos = event.target.selectionStart;
        query = event.target.value;
        renderDialog();
        const nextInput = dialog?.querySelector?.('[data-wl-search]');
        if (nextInput) {
          nextInput.focus?.({ preventScroll: true });
          try { nextInput.setSelectionRange?.(pos, pos); } catch { /* ignore */ }
        }
      } else if (event.target?.matches?.('[data-wl-freeze]')) {
        const n = Number(event.target.value);
        if (Number.isFinite(n)) draftFreeze = Math.max(0, Math.min(6, Math.round(n)));
      }
    });

    dialog.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        event.preventDefault?.();
        event.stopPropagation?.();
        closeModal();
      }
    });

    renderDialog();
    doc.body.appendChild(dialog);
    if (typeof dialog.showModal === 'function') {
      try { dialog.showModal(); } catch { dialog.open = true; }
    } else {
      dialog.open = true;
    }
  }

  function ensureToolbarTrigger(table) {
    const host = table?.parentNode;
    const toolbar = host?.previousElementSibling;
    if (!toolbar || !toolbar.matches?.('.asset-wl-toolbar')) return;
    const existingColBtn = [...(toolbar.querySelectorAll?.('.rwb-wl-col-trigger') || [])].find(
      (el) => !el.classList?.contains?.('rwb-wl-matrix-trigger') && !el.classList?.contains?.('rwb-wl-batch-trigger'),
    );
    if (existingColBtn) return;
    const btn = doc.createElement('button');
    btn.type = 'button';
    btn.className = 'rwb-wl-col-trigger';
    btn.setAttribute('data-tooltip', '自定义显示列、排序、冻结前 N 列与 Wind 模板');
    btn.textContent = '指标列';
    btn.addEventListener?.('click', (event) => {
      event.preventDefault?.();
      event.stopPropagation?.();
      openDialog();
    });
    const copyBtn = toolbar.querySelector?.('.rwb-table-copy-btn');
    if (copyBtn && toolbar.insertBefore) toolbar.insertBefore(btn, copyBtn);
    else toolbar.appendChild(btn);
  }

  function observeTable(table) {
    if (!table || observedTables.has(table) || typeof globalThis.MutationObserver !== 'function') return;
    const tbody = table.tBodies?.[0] || table.querySelector?.('tbody');
    if (!tbody) return;
    observedTables.add(table);
    let scheduled = false;
    const mo = new globalThis.MutationObserver(() => {
      if (applying || scheduled || table.isConnected === false) return;
      scheduled = true;
      const run = () => {
        scheduled = false;
        if (table.isConnected !== false) applyToTable(table);
      };
      if (typeof globalThis.requestAnimationFrame === 'function') globalThis.requestAnimationFrame(run);
      else Promise.resolve().then(run);
    });
    mo.observe(tbody, { childList: true });
    observers.add(mo);
  }

  function scan(root = doc) {
    lastRoot = root;
    if (!root || typeof root.querySelectorAll !== 'function') return 0;
    const tables = root.querySelectorAll('table.asset-wl-table');
    let count = 0;
    for (const table of tables) {
      if (table.classList?.contains?.('rwb-wlb-table')) continue;
      ensureToolbarTrigger(table);
      observeTable(table);
      if (applyToTable(table)) count += 1;
    }
    return count;
  }

  function dispose() {
    for (const mo of observers) mo.disconnect();
    observers.clear();
    if (dialog) {
      dialog.remove?.();
      dialog = null;
    }
  }

  return {
    scan,
    openDialog,
    getConfig: loadConfig,
    setConfig: (next) => {
      saveConfig(next);
      lastExtendedRequestKey = '';
      if (lastRoot) scan(lastRoot);
    },
    dispose,
  };
}
