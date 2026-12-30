/**
 * Progressive data-table enhancement across Research Web workspaces:
 * - Financial-aware column sorting (percentages, 亿/万/千 units, currency symbols, dates, zh-CN text)
 * - Keeps missing placeholders (—, -, N/A) pinned at the bottom regardless of sort direction
 * - Skips tables/headers that already own interactive sort buttons so React tables never clash
 * - Adds a compact frosted "复制表格" action exporting clean Excel-ready TSV with Toast feedback
 */

const TABLE_SELECTOR = [
  'table.market-table',
  'table.rwb-f9-table',
  'table.financial-calendar-table',
  'table.rwb-cal-table',
  'table.rwb-hot-table',
  'table.asset-table',
  'table.asset-wl-table',
  '.ai-news-table table',
  '.event-lab table',
].join(', ');

const HEADER_DOCK_SELECTOR = [
  'header',
  '.asset-wl-toolbar',
  '.rwb-card-head',
  '.rwb-section-head',
  '.asset-block-head',
  '.rwb-f9-head',
].join(', ');

const EMPTY_VALUE_RE = /^(?:—|–|-|--|n\/a|na|null|暂无|无|\s)*$/i;
const ISO_DATE_RE = /^\d{4}[-/.]\d{1,2}(?:[-/.]\d{1,2})?(?:[\sT]\d{1,2}:\d{2}(?::\d{2})?)?$/;
const UNIT_MULTIPLIERS = {
  '万亿': 1e12,
  '千亿': 1e11,
  '亿': 1e8,
  '千万': 1e7,
  '百万': 1e6,
  '万': 1e4,
  '千': 1e3,
  T: 1e12,
  B: 1e9,
  M: 1e6,
  K: 1e3,
};

export function parseTableSortValue(raw) {
  const text = String(raw ?? '').replace(/\s+/g, ' ').trim();
  if (!text || EMPTY_VALUE_RE.test(text)) {
    return { kind: 'empty', value: null };
  }
  if (ISO_DATE_RE.test(text)) {
    const normalized = text.replace(/\//g, '-').replace(/\./g, '-');
    const ts = Date.parse(normalized);
    if (!Number.isNaN(ts)) return { kind: 'number', value: ts };
  }
  const stripped = text.replace(/[¥$€£,\s]/g, '');
  const match = stripped.match(/^([+-]?\d+(?:\.\d+)?)(%|万亿|千亿|亿|千万|百万|万|千|[TBMK])?$/i);
  if (match) {
    const base = Number(match[1]);
    if (Number.isFinite(base)) {
      const unitRaw = match[2] || '';
      const mult = unitRaw === '%' ? 1 : UNIT_MULTIPLIERS[unitRaw] || UNIT_MULTIPLIERS[unitRaw.toUpperCase()] || 1;
      return { kind: 'number', value: base * mult };
    }
  }
  return { kind: 'text', value: text };
}

export function serializeTableToTSV(table) {
  if (!table) return '';
  const rows = [];
  const collectSection = (section) => {
    if (!section) return;
    for (const tr of section.rows || section.querySelectorAll?.('tr') || []) {
      const cells = [...(tr.cells || tr.querySelectorAll?.('th, td') || [])].map((cell) =>
        String(cell.textContent || '')
          .replace(/[\r\n\t]+/g, ' ')
          .replace(/\s+/g, ' ')
          .trim(),
      );
      if (cells.length) rows.push(cells.join('\t'));
    }
  };
  collectSection(table.tHead || table.querySelector?.('thead'));
  const bodies = table.tBodies?.length ? [...table.tBodies] : [...(table.querySelectorAll?.('tbody') || [])];
  for (const body of bodies) collectSection(body);
  return rows.join('\n');
}

export function createTableEnhancer({
  doc = globalThis.document,
  clipboard = null,
  onCopied = () => {},
  logger = () => {},
} = {}) {
  const enhanced = new Map();
  const collator = typeof Intl !== 'undefined' ? new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' }) : null;

  function sortTableByColumn(table, entry, colIndex) {
    const tbody = table.tBodies?.[0] || table.querySelector?.('tbody');
    if (!tbody) return;
    const rows = [...(tbody.rows || tbody.children || [])].filter((r) => r.tagName === 'TR');
    if (rows.length < 2) return;

    if (!entry.originalOrder || entry.originalOrder.length !== rows.length) {
      entry.originalOrder = [...rows];
    }

    const headers = entry.headers;
    const activeTh = headers[colIndex];
    if (!activeTh) return;
    const prev = activeTh.getAttribute('aria-sort') || 'none';

    // Determine whether column is predominantly numeric to default first click to descending.
    let numericHits = 0;
    let nonEmpty = 0;
    for (const row of rows) {
      const cell = (row.cells || row.children || [])[colIndex];
      const parsed = parseTableSortValue(cell?.textContent);
      if (parsed.kind !== 'empty') {
        nonEmpty += 1;
        if (parsed.kind === 'number') numericHits += 1;
      }
    }
    const preferDesc = nonEmpty > 0 && numericHits / nonEmpty >= 0.5;
    let nextDir = 'none';
    if (prev === 'none') nextDir = preferDesc ? 'descending' : 'ascending';
    else if (prev === 'descending') nextDir = preferDesc ? 'ascending' : 'none';
    else nextDir = preferDesc ? 'none' : 'descending';

    for (const th of headers) {
      if (th.classList?.contains?.('rwb-th-sortable')) {
        th.setAttribute('aria-sort', th === activeTh ? nextDir : 'none');
      }
    }

    let ordered;
    if (nextDir === 'none') {
      ordered = entry.originalOrder.filter((r) => rows.includes(r));
      for (const r of rows) if (!ordered.includes(r)) ordered.push(r);
    } else {
      const factor = nextDir === 'ascending' ? 1 : -1;
      ordered = rows
        .map((row, idx) => ({
          row,
          idx,
          parsed: parseTableSortValue((row.cells || row.children || [])[colIndex]?.textContent),
        }))
        .sort((a, b) => {
          if (a.parsed.kind === 'empty' && b.parsed.kind === 'empty') return a.idx - b.idx;
          if (a.parsed.kind === 'empty') return 1;
          if (b.parsed.kind === 'empty') return -1;
          if (a.parsed.kind === 'number' && b.parsed.kind === 'number') {
            if (a.parsed.value !== b.parsed.value) return (a.parsed.value - b.parsed.value) * factor;
            return a.idx - b.idx;
          }
          const strA = String(a.parsed.value);
          const strB = String(b.parsed.value);
          const cmp = collator ? collator.compare(strA, strB) : strA.localeCompare(strB);
          return cmp !== 0 ? cmp * factor : a.idx - b.idx;
        })
        .map((item) => item.row);
    }

    for (const row of ordered) {
      tbody.appendChild(row);
    }
  }

  function enhanceTable(table) {
    if (!table || table.dataset?.rwbTableEnhanced === 'true' || table.dataset?.noEnhance === 'true') {
      return enhanced.get(table) || null;
    }
    const thead = table.tHead || table.querySelector?.('thead');
    const tbody = table.tBodies?.[0] || table.querySelector?.('tbody');
    if (!thead || !tbody) return null;

    const headRows = [...(thead.rows || thead.children || [])].filter((r) => r.tagName === 'TR');
    const bodyRows = [...(tbody.rows || tbody.children || [])].filter((r) => r.tagName === 'TR');
    if (!headRows.length || !bodyRows.length) return null;

    table.dataset.rwbTableEnhanced = 'true';
    const headers = [...(headRows[0].cells || headRows[0].children || [])].filter((c) => c.tagName === 'TH');
    const listeners = [];
    const entry = { table, headers, originalOrder: null, copyBtn: null, listeners };

    // Only enable column sort on clean single-row headers with >= 2 data rows and no custom sort controls.
    const canSortTable =
      headRows.length === 1 &&
      bodyRows.length >= 2 &&
      table.dataset?.noSort !== 'true' &&
      !headers.some((th) => th.colSpan > 1 || th.querySelector?.('button, [data-sort]'));

    if (canSortTable) {
      headers.forEach((th, colIndex) => {
        const label = String(th.textContent || '').trim();
        if (!label || th.querySelector?.('input, select, a, button')) return;
        th.classList?.add?.('rwb-th-sortable');
        th.setAttribute('aria-sort', 'none');
        th.setAttribute('tabindex', '0');
        const onActivate = (event) => {
          if (event.type === 'keydown' && event.key !== 'Enter' && event.key !== ' ') return;
          if (event.type === 'keydown') event.preventDefault?.();
          sortTableByColumn(table, entry, colIndex);
        };
        th.addEventListener?.('click', onActivate);
        th.addEventListener?.('keydown', onActivate);
        listeners.push({ node: th, type: 'click', fn: onActivate }, { node: th, type: 'keydown', fn: onActivate });
      });
    }

    // Dock the compact copy button into the table's preceding toolbar/header when available
    // (zero overlap with column headers), otherwise float discreetly at bottom-right.
    const host = table.parentNode;
    if (host && host.tagName !== 'BODY') {
      const prevBar = host.previousElementSibling;
      const dockTarget = prevBar?.matches?.(HEADER_DOCK_SELECTOR) ? prevBar : null;
      const existingOwner = dockTarget || host;
      const hasBuiltInCopy = Boolean(
        table.closest?.('.rwb-md-table-wrap, [data-md-table-wrap], [data-rwb-table-has-copy]')
        || existingOwner.querySelector?.('.rwb-table-copy-btn, .rwb-md-table-copy, [data-md-table-copy]'),
      );
      if (!hasBuiltInCopy) {
        const copyBtn = doc.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = dockTarget ? 'rwb-table-copy-btn is-docked' : 'rwb-table-copy-btn';
        copyBtn.setAttribute('aria-label', '复制表格为 TSV（可直接粘贴到 Excel）');
        copyBtn.setAttribute('data-tooltip', '复制表格（TSV，可直贴 Excel）');
        copyBtn.textContent = '复制表格';
        const onCopyClick = async (event) => {
          event.preventDefault?.();
          event.stopPropagation?.();
          const tsv = serializeTableToTSV(table);
          if (!tsv) return;
          const writer = clipboard || globalThis.navigator?.clipboard;
          try {
            if (typeof writer?.writeText !== 'function') throw new Error('clipboard_unavailable');
            await writer.writeText(tsv);
            onCopied('已复制表格（TSV，可直接粘贴至 Excel）');
          } catch (error) {
            logger('table_copy_failed', { error: error?.name || 'clipboard_error' });
          }
        };
        copyBtn.addEventListener?.('click', onCopyClick);
        listeners.push({ node: copyBtn, type: 'click', fn: onCopyClick });
        if (dockTarget) {
          dockTarget.appendChild(copyBtn);
        } else {
          host.classList?.add?.('rwb-table-tools-host');
          host.appendChild(copyBtn);
        }
        entry.copyBtn = copyBtn;
      }
    }

    enhanced.set(table, entry);
    return entry;
  }

  function scan(root = doc) {
    if (!root || typeof root.querySelectorAll !== 'function') return 0;
    for (const [table, entry] of [...enhanced.entries()]) {
      if (table.isConnected === false) {
        for (const { node, type, fn } of entry.listeners) {
          node.removeEventListener?.(type, fn);
        }
        entry.copyBtn?.remove?.();
        enhanced.delete(table);
      }
    }
    let count = 0;
    for (const table of root.querySelectorAll(TABLE_SELECTOR)) {
      if (table.classList?.contains?.('rwb-wlb-table')) continue;
      if (enhanceTable(table)) count += 1;
    }
    return count;
  }

  function dispose() {
    for (const [table, entry] of [...enhanced.entries()]) {
      for (const { node, type, fn } of entry.listeners) {
        node.removeEventListener?.(type, fn);
      }
      entry.copyBtn?.remove?.();
      delete table.dataset.rwbTableEnhanced;
      enhanced.delete(table);
    }
  }

  return { scan, enhanceTable, dispose, get size() { return enhanced.size; } };
}
