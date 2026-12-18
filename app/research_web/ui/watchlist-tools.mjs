/**
 * Watchlist & Predefined-Boards productivity tools:
 * 1. Multi-stock comparison matrix view (4 / 6 tiles on one screen) for both 自选 and 指数板块.
 * 2. Batch paste-import dialog for 自选 (supports codes, stock names, and pinyin tokens).
 */
import { escapeHTML as e } from './markdown.mjs';
import { cleanSecurityName, detectAssetType, normalizeAssetSymbol } from './asset-datahub.mjs';

const MATRIX_PAGE_SIZE = 6;

/** Parse pasted text into unique trimmed tokens (supports spaces, commas, semicolons, newlines). */
export function parseBatchAssetTokens(rawText = '') {
  const parts = String(rawText || '')
    .split(/[\s,，;；、|]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const seen = new Set();
  const out = [];
  for (const token of parts) {
    const key = token.toUpperCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(token);
  }
  return out;
}

/** Build compact SVG sparkline for a matrix tile from numeric closes. */
export function buildMatrixTileSVG(points = [], tone = 'flat') {
  const vals = (Array.isArray(points) ? points : []).map(Number).filter(Number.isFinite);
  if (vals.length < 2) {
    return '<div class="rwb-wlm-empty-chart rwb-inline-skel-chart" role="status" aria-label="正在加载走势"><span class="rwb-skel-bar rwb-wlm-skel-chart"></span></div>';
  }
  const w = 220;
  const h = 68;
  const padX = 4;
  const padY = 6;
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const span = Math.max(hi - lo, hi * 0.004 || 0.01);
  const xAt = (i) => padX + (i / (vals.length - 1)) * (w - padX * 2);
  const yAt = (v) => padY + (1 - (v - lo) / span) * (h - padY * 2);
  const linePts = vals.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(' ');
  const areaPts = `${padX},${h - padY} ${linePts} ${(w - padX).toFixed(1)},${h - padY}`;
  const firstY = yAt(vals[0]).toFixed(1);
  return `
    <svg class="rwb-wlm-svg tone-${tone}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
      <line class="rwb-wlm-base" x1="${padX}" y1="${firstY}" x2="${w - padX}" y2="${firstY}" />
      <polygon class="rwb-wlm-area" points="${areaPts}" />
      <polyline class="rwb-wlm-line" points="${linePts}" fill="none" />
    </svg>
  `;
}

function num(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function createWatchlistToolsController({
  doc = globalThis.document,
  getQuotes = () => ({}),
  getSnapshotMap = () => null,
  getExtended = () => ({}),
  getWatchlists = () => [],
  requestExtended = () => {},
  searchAssets = async () => ({ items: [] }),
  onBatchAdd = async () => ({ added: 0, skipped: 0 }),
  onOpenDetail = () => {},
  onToast = () => {},
} = {}) {
  let matrixMode = false;
  let matrixPage = 0;
  let lastRoot = null;
  let batchDialog = null;
  let batchBusy = false;
  const lastSparkRequestedAt = new Map();
  const SPARK_RETRY_COOLDOWN_MS = 30000;

  function collectTableItems(table) {
    const tbody = table?.tBodies?.[0] || table?.querySelector?.('tbody');
    if (!tbody) return [];
    const items = [];
    const seen = new Set();
    for (const tr of tbody.rows || tbody.children || []) {
      if (tr?.tagName !== 'TR' || tr.dataset?.navigationUnavailable) continue;
      const codeCell =
        tr.querySelector?.('.asset-wl-code-text') ||
        tr.querySelector?.('[data-rwb-wl-builtin="code"]') ||
        (tr.cells || tr.children || [])[1];
      const rawSym = String(tr.dataset?.watchlistSymbol || tr.dataset?.symbol || codeCell?.textContent || '')
        .trim()
        .toUpperCase();
      if (!/^[0-9A-Z._-]{4,16}$/.test(rawSym)) continue;
      const sym = normalizeAssetSymbol(rawSym);
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const nameCell =
        tr.querySelector?.('[data-wlb-col="name"]') ||
        tr.querySelector?.('[data-rwb-wl-builtin="name"]') ||
        tr.querySelector?.('.col-name') ||
        (tr.cells || tr.children || [])[2];
      const name = cleanSecurityName(nameCell?.textContent || '') || sym;
      items.push({
        symbol: sym,
        name,
        row: tr,
        selected: Boolean(tr.classList?.contains?.('is-selected') || tr.classList?.contains?.('active')),
      });
    }
    return items;
  }

  function renderMatrixFor(wrap, table) {
    const parent = wrap?.parentNode;
    if (!parent) return;
    let host =
      parent.querySelector?.(':scope > .rwb-wl-matrix') ||
      [...(parent.children || [])].find((c) => c.classList?.contains?.('rwb-wl-matrix')) ||
      null;
    if (!matrixMode) {
      wrap.classList?.remove?.('rwb-matrix-hidden');
      host?.remove?.();
      return;
    }
    const items = collectTableItems(table);
    wrap.classList?.add?.('rwb-matrix-hidden');
    if (!host) {
      host = doc.createElement('div');
      host.className = 'rwb-wl-matrix';
      host.addEventListener?.('click', (event) => {
        const navBtn = event.target?.closest?.('[data-wlm-page]');
        if (navBtn) {
          const next = Number(navBtn.dataset.wlmPage);
          if (Number.isInteger(next) && next >= 0) {
            matrixPage = next;
            if (lastRoot) scan(lastRoot);
          }
          return;
        }
        const openBtn = event.target?.closest?.('[data-wlm-open]');
        if (openBtn) {
          event.stopPropagation?.();
          const sym = openBtn.dataset.wlmOpen;
          const topic = openBtn.dataset.wlmTopic || '';
          if (sym) onOpenDetail(sym, topic);
          return;
        }
        const card = event.target?.closest?.('[data-wlm-sym]');
        if (card) {
          const sym = card.dataset.wlmSym;
          const match = collectTableItems(table).find((it) => it.symbol === sym);
          match?.row?.click?.();
        }
      });
      host.addEventListener?.('dblclick', (event) => {
        const card = event.target?.closest?.('[data-wlm-sym]');
        if (card?.dataset?.wlmSym) onOpenDetail(card.dataset.wlmSym, '');
      });
      if (wrap.nextSibling && parent.insertBefore) parent.insertBefore(host, wrap.nextSibling);
      else parent.appendChild(host);
    }

    const totalPages = Math.max(1, Math.ceil(items.length / MATRIX_PAGE_SIZE));
    if (matrixPage >= totalPages) matrixPage = totalPages - 1;
    const start = matrixPage * MATRIX_PAGE_SIZE;
    const slice = items.slice(start, start + MATRIX_PAGE_SIZE);
    const quotes = getQuotes() || {};
    const snapshotMap = getSnapshotMap?.();
    const extended = getExtended() || {};

    const nowTs = Date.now();
    const missingSpark = slice
      .map((it) => it.symbol)
      .filter((sym) => {
        if (Array.isArray(extended[sym]?.sparkline) && extended[sym].sparkline.length >= 2) return false;
        const lastTs = lastSparkRequestedAt.get(sym) || 0;
        return nowTs - lastTs >= SPARK_RETRY_COOLDOWN_MS;
      });
    if (missingSpark.length) {
      for (const sym of missingSpark) lastSparkRequestedAt.set(sym, nowTs);
      requestExtended(missingSpark, { needSparkline: true });
    }

    const parseCellNum = (row, col) => {
      const txt = String(row?.querySelector?.(`[data-wlb-col="${col}"]`)?.textContent || '').replace(/[%,+\s]/g, '');
      return num(txt);
    };

    const computed = slice.map((it) => {
      const snapHit = snapshotMap && typeof snapshotMap.get === 'function' ? snapshotMap.get(it.symbol) : null;
      const q = { ...(snapHit || {}), ...(quotes[it.symbol] || {}) };
      const ext = extended[it.symbol] || {};
      const price = num(q.close ?? q.price ?? q['收盘']) ?? parseCellNum(it.row, 'price');
      const yclose = num(q.yclose ?? q.prev_close ?? q['昨收']);
      const pct =
        num(q.change_pct) ??
        (price !== null && yclose !== null && yclose > 0 ? ((price - yclose) / yclose) * 100 : null) ??
        parseCellNum(it.row, 'change_pct');
      const tone = pct === null ? 'flat' : pct > 0 ? 'up' : pct < 0 ? 'down' : 'flat';
      const priceTxt = price !== null ? price.toFixed(price < 10 ? 3 : 2) : '—';
      const pctTxt = pct !== null ? `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%` : '—';
      const pts = Array.isArray(ext.sparkline) ? ext.sparkline : [];
      const ret20 =
        pts.length >= 2 && pts[0] > 0 ? ((pts.at(-1) - pts[0]) / pts[0]) * 100 : null;
      const retTxt = ret20 !== null ? `近${pts.length}日 ${ret20 > 0 ? '+' : ''}${ret20.toFixed(1)}%` : '近20日走势';
      const nameTxt = cleanSecurityName(q.name || q['简称'] || it.name);
      const chartKey = `${tone}:${pts.length}:${pts.length ? pts[0] : ''}:${pts.length ? pts.at(-1) : ''}`;
      return { it, tone, priceTxt, pctTxt, pts, retTxt, nameTxt, chartKey };
    });

    const structureKey = `${matrixPage}/${totalPages}/${items.length}|${computed.map((c) => c.it.symbol).join(',')}`;
    const existingTiles = host.dataset?.wlmKey === structureKey ? host.querySelectorAll?.('.rwb-wlm-tile') : null;
    if (existingTiles && existingTiles.length === computed.length && computed.length > 0) {
      let matchedAll = true;
      for (let idx = 0; idx < computed.length; idx += 1) {
        if (existingTiles[idx]?.dataset?.wlmSym !== computed[idx].it.symbol) {
          matchedAll = false;
          break;
        }
      }
      if (matchedAll) {
        for (let idx = 0; idx < computed.length; idx += 1) {
          const tile = existingTiles[idx];
          const c = computed[idx];
          tile.classList?.toggle?.('is-selected', Boolean(c.it.selected));
          const nameEl = tile.querySelector?.('.rwb-wlm-id strong');
          if (nameEl && nameEl.textContent !== c.nameTxt) nameEl.textContent = c.nameTxt;
          const priceEl = tile.querySelector?.('.rwb-wlm-price');
          if (priceEl) {
            const cls = `rwb-wlm-price tone-${c.tone}`;
            if (priceEl.className !== cls) priceEl.className = cls;
            if (priceEl.textContent !== c.priceTxt) priceEl.textContent = c.priceTxt;
          }
          const pctEl = tile.querySelector?.('.rwb-wlm-pct');
          if (pctEl) {
            const cls = `rwb-wlm-pct tone-${c.tone}`;
            if (pctEl.className !== cls) pctEl.className = cls;
            if (pctEl.textContent !== c.pctTxt) pctEl.textContent = c.pctTxt;
          }
          const subEl = tile.querySelector?.('.rwb-wlm-sub');
          if (subEl && subEl.textContent !== c.retTxt) subEl.textContent = c.retTxt;
          const chartEl = tile.querySelector?.('.rwb-wlm-chart');
          if (chartEl && chartEl.dataset?.wlmChartKey !== c.chartKey) {
            chartEl.innerHTML = buildMatrixTileSVG(c.pts, c.tone);
            if (chartEl.dataset) chartEl.dataset.wlmChartKey = c.chartKey;
          }
        }
        return;
      }
    }

    const tilesHtml = computed.length
      ? computed
          .map(
            (c) => `
              <article class="rwb-wlm-tile${c.it.selected ? ' is-selected' : ''}" data-wlm-sym="${e(c.it.symbol)}" tabindex="0">
                <header class="rwb-wlm-head">
                  <div class="rwb-wlm-id">
                    <strong>${e(c.nameTxt)}</strong>
                    <span>${e(c.it.symbol)}</span>
                  </div>
                  <div class="rwb-wlm-actions">
                    <button type="button" class="rwb-wlm-btn" data-wlm-open="${e(c.it.symbol)}" data-wlm-topic="overview" data-tooltip="进入 F9 深度资料">F9</button>
                    <button type="button" class="rwb-wlm-btn" data-wlm-open="${e(c.it.symbol)}" data-tooltip="进入 F5 看盘">↗</button>
                  </div>
                </header>
                <div class="rwb-wlm-price-row">
                  <span class="rwb-wlm-price tone-${c.tone}">${e(c.priceTxt)}</span>
                  <span class="rwb-wlm-pct tone-${c.tone}">${e(c.pctTxt)}</span>
                  <span class="rwb-wlm-sub">${e(c.retTxt)}</span>
                </div>
                <div class="rwb-wlm-chart" data-wlm-chart-key="${e(c.chartKey)}">${buildMatrixTileSVG(c.pts, c.tone)}</div>
              </article>
            `,
          )
          .join('')
      : '<div class="rwb-wlm-empty">当前列表暂无标的</div>';

    const pagerHtml =
      totalPages > 1
        ? `<div class="rwb-wlm-pager">
            <button type="button" data-wlm-page="${Math.max(0, matrixPage - 1)}"${matrixPage === 0 ? ' disabled' : ''}>上一页</button>
            <span>第 ${matrixPage + 1} / ${totalPages} 页 · 共 ${items.length} 只</span>
            <button type="button" data-wlm-page="${Math.min(totalPages - 1, matrixPage + 1)}"${matrixPage >= totalPages - 1 ? ' disabled' : ''}>下一页</button>
          </div>`
        : '';

    const gridColsClass = computed.length <= 4 ? ' is-quad' : '';
    const nextHtml = `<div class="rwb-wlm-grid${gridColsClass}">${tilesHtml}</div>${pagerHtml}`;
    if (host.innerHTML !== nextHtml) host.innerHTML = nextHtml;
    if (host.dataset) host.dataset.wlmKey = structureKey;
  }

  function closeBatchDialog() {
    if (!batchDialog) return;
    try {
      batchDialog.close?.();
    } catch { /* ignore */ }
    batchDialog.remove?.();
    batchDialog = null;
  }

  function openBatchDialog() {
    closeBatchDialog();
    if (!doc?.body || typeof doc.createElement !== 'function') return;
    const lists = getWatchlists() || [];
    const defaultListId = lists[0]?.id || '';
    const optionsHtml = lists.length
      ? lists.map((wl) => `<option value="${e(wl.id)}">${e(wl.name)}（${(wl.items || []).length}）</option>`).join('')
      : '<option value="">我的自选（自动新建）</option>';

    batchDialog = doc.createElement('dialog');
    batchDialog.className = 'rwb-wl-batch-dialog';
    batchDialog.setAttribute('aria-label', '批量导入自选');
    batchDialog.innerHTML = `
      <form class="rwb-wl-batch-form" data-wl-batch-form>
        <header class="rwb-wl-batch-head">
          <strong>批量添加自选</strong>
          <button type="button" class="rwb-wl-batch-close" data-wl-batch-close aria-label="关闭">×</button>
        </header>
        <div class="rwb-wl-batch-body">
          <label class="rwb-wl-batch-field">
            <span>目标自选组</span>
            <select name="watchlist_id">${optionsHtml}</select>
          </label>
          <label class="rwb-wl-batch-field">
            <span>粘贴代码或名称（换行、空格、逗号分隔）</span>
            <textarea name="tokens" rows="6" placeholder="例如：\n600519 000858.SZ 300308\n中际旭创, 宁德时代, 510300.SH" autofocus></textarea>
          </label>
          <p class="rwb-wl-batch-status" data-wl-batch-status role="status" hidden></p>
        </div>
        <footer class="rwb-wl-batch-foot">
          <button type="button" class="rwb-wl-batch-cancel" data-wl-batch-close>取消</button>
          <button type="submit" class="rwb-wl-batch-submit" data-wl-batch-submit>解析加入</button>
        </footer>
      </form>
    `;

    batchDialog.addEventListener('click', (event) => {
      if (event.target === batchDialog || event.target?.closest?.('[data-wl-batch-close]')) {
        closeBatchDialog();
      }
    });
    batchDialog.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (batchBusy) return;
      const textarea = batchDialog.querySelector('textarea[name="tokens"]');
      const select = batchDialog.querySelector('select[name="watchlist_id"]');
      const statusEl = batchDialog.querySelector('[data-wl-batch-status]');
      const submitBtn = batchDialog.querySelector('[data-wl-batch-submit]');
      const tokens = parseBatchAssetTokens(textarea?.value || '');
      if (!tokens.length) {
        if (statusEl) {
          statusEl.hidden = false;
          statusEl.textContent = '请先输入或粘贴至少一个股票代码或名称。';
        }
        return;
      }
      batchBusy = true;
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = `正在解析 ${tokens.length} 项…`;
      }
      try {
        const resolved = [];
        const unmatched = [];
        const seenSym = new Set();
        for (const token of tokens) {
          let sym = '';
          let name = '';
          let assetType = '';
          if (/^(?:(?:SH|SZ|BJ|OF)?[0-9]{6}|[0-9]{6}\.(?:SH|SZ|BJ|OF|IB|HK))$/i.test(token)) {
            sym = normalizeAssetSymbol(token);
            assetType = detectAssetType(sym);
          } else {
            try {
              const res = await searchAssets(token);
              const first = (res?.items || [])[0];
              if (first?.asset) {
                sym = normalizeAssetSymbol(first.asset);
                name = cleanSecurityName(first.name || '');
                assetType = first.asset_type || detectAssetType(sym);
              }
            } catch { /* fall through to unmatched */ }
          }
          if (sym && !seenSym.has(sym)) {
            seenSym.add(sym);
            resolved.push({ asset: sym, name: name || sym, asset_type: assetType || detectAssetType(sym) });
          } else if (!sym) {
            unmatched.push(token);
          }
        }
        if (!resolved.length) {
          if (statusEl) {
            statusEl.hidden = false;
            statusEl.textContent = `未能匹配到有效标的（未识别：${unmatched.slice(0, 5).join('、')}）。`;
          }
          return;
        }
        const targetId = select?.value || defaultListId;
        const result = await onBatchAdd({ watchlistId: targetId, items: resolved });
        const added = Number(result?.added || 0);
        const skipped = Number(result?.skipped || 0);
        const msg = `批量导入完成：新增 ${added} 只${skipped ? ` · 已存在 ${skipped} 只` : ''}${unmatched.length ? ` · 未识别 ${unmatched.length} 项` : ''}`;
        onToast(msg, { tone: added > 0 ? 'success' : 'info' });
        closeBatchDialog();
      } finally {
        batchBusy = false;
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = '解析加入';
        }
      }
    });

    doc.body.appendChild(batchDialog);
    if (typeof batchDialog.showModal === 'function') {
      try {
        batchDialog.showModal();
      } catch {
        batchDialog.open = true;
      }
    } else {
      batchDialog.open = true;
    }
  }

  function ensureToolbarButtons(toolbar, { allowBatch = false, isBoardToolbar = false } = {}) {
    if (!toolbar) return;
    let matrixBtn = toolbar.querySelector?.('.rwb-wl-matrix-trigger');
    if (!matrixBtn) {
      matrixBtn = doc.createElement('button');
      matrixBtn.type = 'button';
      matrixBtn.className = isBoardToolbar
        ? 'rwb-wlb-act rwb-wl-matrix-trigger'
        : 'rwb-wl-col-trigger rwb-wl-matrix-trigger';
      matrixBtn.setAttribute('data-tooltip', '切换列表视图与多股同屏小图矩阵');
      matrixBtn.addEventListener?.('click', (event) => {
        event.preventDefault?.();
        event.stopPropagation?.();
        matrixMode = !matrixMode;
        matrixPage = 0;
        if (lastRoot) scan(lastRoot);
      });
      const anchor = isBoardToolbar
        ? toolbar.querySelector?.('[data-wlb-cols]')
        : [...(toolbar.querySelectorAll?.('.rwb-wl-col-trigger') || [])].find(
            (el) => !el.classList?.contains?.('rwb-wl-matrix-trigger') && !el.classList?.contains?.('rwb-wl-batch-trigger'),
          ) || toolbar.querySelector?.('.rwb-table-copy-btn');
      if (anchor && anchor !== matrixBtn && toolbar.insertBefore) toolbar.insertBefore(matrixBtn, anchor);
      else toolbar.appendChild(matrixBtn);
    }
    matrixBtn.textContent = matrixMode ? '列表' : '矩阵';
    matrixBtn.setAttribute('aria-pressed', String(matrixMode));
    matrixBtn.classList?.toggle?.('is-active', matrixMode);

    if (allowBatch && !toolbar.querySelector?.('.rwb-wl-batch-trigger')) {
      const batchBtn = doc.createElement('button');
      batchBtn.type = 'button';
      batchBtn.className = 'rwb-wl-col-trigger rwb-wl-batch-trigger';
      batchBtn.setAttribute('data-tooltip', '粘贴多个代码或股票名称批量加入自选');
      batchBtn.textContent = '+ 批量';
      batchBtn.addEventListener?.('click', (event) => {
        event.preventDefault?.();
        event.stopPropagation?.();
        openBatchDialog();
      });
      if (matrixBtn.parentNode === toolbar && toolbar.insertBefore) toolbar.insertBefore(batchBtn, matrixBtn);
      else toolbar.appendChild(batchBtn);
    }
  }

  function scan(root = doc) {
    lastRoot = root;
    if (!root || typeof root.querySelectorAll !== 'function') return 0;
    let count = 0;
    // 1. Native 自选 table
    const nativeTables = root.querySelectorAll('table.asset-wl-table');
    for (const table of nativeTables) {
      if (table.classList?.contains?.('rwb-wlb-table')) continue;
      const wrap = table.parentNode;
      const isHiddenNative = Boolean(wrap?.hidden || wrap?.dataset?.rwbBoardHidden === '1');
      const toolbar = wrap?.previousElementSibling;
      if (toolbar?.matches?.('.asset-wl-toolbar')) {
        ensureToolbarButtons(toolbar, { allowBatch: true, isBoardToolbar: false });
      }
      if (isHiddenNative) {
        wrap?.parentNode?.querySelector?.(':scope > .rwb-wl-matrix')?.remove?.();
      } else {
        renderMatrixFor(wrap, table);
        count += 1;
      }
    }
    // 2. Predefined board table (股票 / 基金 / 债券 / 商品 / 衍生品)
    const boardPane = root.querySelector?.('.rwb-wlb-pane');
    if (boardPane && !boardPane.hidden) {
      const boardTable = boardPane.querySelector?.('table.rwb-wlb-table');
      const boardWrap = boardTable?.parentNode;
      const boardActions =
        boardPane.querySelector?.('.rwb-wlb-toolbar-right') ||
        boardPane.querySelector?.('.rwb-wlb-toolbar-actions') ||
        boardPane.querySelector?.('.rwb-wlb-head');
      if (boardActions) {
        ensureToolbarButtons(boardActions, {
          allowBatch: false,
          isBoardToolbar: Boolean(boardActions.classList?.contains?.('rwb-wlb-toolbar-right')),
        });
      }
      if (boardWrap && boardTable) {
        renderMatrixFor(boardWrap, boardTable);
        count += 1;
      }
    }
    return count;
  }

  function dispose() {
    closeBatchDialog();
    matrixMode = false;
  }

  return {
    scan,
    isMatrixMode: () => matrixMode,
    setMatrixMode: (next) => {
      matrixMode = Boolean(next);
      matrixPage = 0;
      if (lastRoot) scan(lastRoot);
    },
    openBatchDialog,
    dispose,
  };
}
