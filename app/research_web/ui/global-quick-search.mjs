/**
 * Persistent full-width Wind-style two-row bottom terminal dock:
 *   Row 1: Global & A-share major index scrolling ticker + live clock & refresh
 *   Row 2: Real-time breaking financial news ticker + right-pinned quick stock search
 * Mounted once on document.body so it stays live across routes without losing focus.
 */

import { safeLog } from './core.mjs';
import { detectAssetType, isRegionalIndex, isSupportedAssetSymbol, normalizeAssetSymbol, recentAssetSymbol, searchMultiAssetCatalog } from './asset-datahub.mjs';


const SAFE_HTTP_RE = /^https?:\/\//i;
const DEFAULT_REFRESH_MS = 60_000;
const DEFAULT_INDEX_REFRESH_MS = 10_000;
const RECENT_DISPLAY_LIMIT = 8;
const MAX_RECENT_STORED = 50;

function recentStorageKey(accountId) {
  const id = String(accountId || globalThis.__RWB_USER_ID__ || 'single-user').trim() || 'single-user';
  return `rwb.asset.recent.v1:${id}`;
}

export function marketTagForSymbol(symbol = '', fallback = '', assetType = '') {
  const upper = normalizeAssetSymbol(symbol);
  const type = String(assetType || '').trim().toLowerCase() || (upper ? detectAssetType(upper) : '');
  if (type === 'index') {
    if (isRegionalIndex(upper)) return '恒生目录';
    if (upper.endsWith('.HI') || ['HSI', 'HSTECH', 'HSCEI'].includes(upper)) return '港指';
    if (upper.endsWith('.GI') || ['DJI', 'NASDAQ', 'NDX', 'SP500'].includes(upper)) return '美指';
    return '指数';
  }
  if (type === 'etf') return 'ETF';
  if (type === 'fund') return '基金';
  if (type === 'bond') return '债券';
  if (type === 'futures') return '期货';
  if (type === 'commodity') return '商品';
  if (upper.endsWith('.SH')) return '沪A';
  if (upper.endsWith('.SZ')) return '深A';
  if (upper.endsWith('.BJ')) return '北A';
  if (upper.endsWith('.HK')) return '港';
  if (upper.endsWith('.US')) return '美';
  return String(fallback || upper.split('.')[1] || '').trim();
}

export function readRecentHistory(storage = globalThis.localStorage, accountId, limit = RECENT_DISPLAY_LIMIT) {
  try {
    if (!storage || typeof storage.getItem !== 'function') return [];
    const raw = storage.getItem(recentStorageKey(accountId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out = [];
    const seen = new Set();
    for (const row of parsed) {
      const sym = recentAssetSymbol(row);
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const name = String(row?.name || sym).trim();
      const assetType = String(row?.assetType || row?.asset_type || detectAssetType(sym)).trim();
      out.push({
        asset: sym,
        name,
        asset_type: assetType,
        exchange: isRegionalIndex(sym) ? '' : sym.split('.')[1] || '',
        tag: marketTagForSymbol(sym, '', assetType),
      });
      if (out.length >= limit) break;
    }
    return out;
  } catch {
    return [];
  }
}

export function recordRecentHistory(item, storage = globalThis.localStorage, accountId) {
  try {
    if (!storage || typeof storage.getItem !== 'function' || typeof storage.setItem !== 'function') return;
    const sym = recentAssetSymbol(item);
    if (!sym) return;
    const name = String(item?.name || sym).trim();
    const assetType = String(item?.asset_type || item?.assetType || detectAssetType(sym)).trim();
    const key = recentStorageKey(accountId);
    const raw = storage.getItem(key);
    const parsed = raw ? JSON.parse(raw) : [];
    const list = Array.isArray(parsed) ? parsed : [];
    const next = [
      { symbol: sym, name, assetType },
      ...list.filter((row) => recentAssetSymbol(row) !== sym),
    ].slice(0, MAX_RECENT_STORED);
    storage.setItem(key, JSON.stringify(next));
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}

export function clearRecentHistory(storage = globalThis.localStorage, accountId) {
  try {
    if (!storage || typeof storage.removeItem !== 'function') return;
    storage.removeItem(recentStorageKey(accountId));
  } catch {
    // Ignore storage errors.
  }
}

const INDEX_ORDER = [
  { keys: ['DJI'], label: '道指' },
  { keys: ['NASDAQ'], label: '纳指' },
  { keys: ['SP500'], label: '标普' },
  { keys: ['SSE', '000001.SH'], label: '沪' },
  { keys: ['399001.SZ'], label: '深' },
  { keys: ['CHINEXT', '399006.SZ'], label: '创' },
  { keys: ['CSI300', '000300.SH'], label: '沪深300' },
  { keys: ['000688.SH'], label: '科创50' },
  { keys: ['HSI'], label: '恒指' },
  { keys: ['HSTECH'], label: '恒科' },
  { keys: ['HSCEI'], label: '国企' },
  { keys: ['899050.BJ'], label: '北证50' },
];

const SOURCE_LABELS = {
  cls: '财联社',
  eastmoney: '东财',
  sina: '新浪',
  cnstock: '中证网',
};

function escapeHtml(raw) {
  return String(raw ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function isEditableTarget(target) {
  if (!target || typeof target !== 'object') return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}

function toFiniteNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function formatPrice(value) {
  const n = toFiniteNumber(value);
  return n === null ? '--' : n.toFixed(2);
}

function formatSigned(value, suffix = '') {
  const n = toFiniteNumber(value);
  if (n === null) return '--';
  const sign = n > 0 ? '+' : '';
  return `${sign}${n.toFixed(2)}${suffix}`;
}

function formatShanghaiClock(date = new Date()) {
  try {
    return new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }).format(date);
  } catch {
    const pad = (v) => String(v).padStart(2, '0');
    return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  }
}

export function formatNewsTime(isoString) {
  if (!isoString) return '';
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) {
    const m = /(\d{2}:\d{2})/.exec(String(isoString));
    return m ? m[1] : '';
  }
  try {
    return new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
    }).format(d);
  } catch {
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  }
}

/** Merge & deduplicate global-v1 and core-v1 index rows into Wind ticker order. */
export function normalizeTickerIndices(globalRows = [], coreRows = []) {
  const byKey = new Map();
  const ingest = (rows) => {
    for (const row of Array.isArray(rows) ? rows : []) {
      if (!row || typeof row !== 'object') continue;
      const price = toFiniteNumber(row.price ?? row.close ?? row.last);
      if (price === null) continue;
      const change = toFiniteNumber(row.change);
      const changePct = toFiniteNumber(row.change_pct ?? row.pct_chg);
      const keys = [row.index_id, row.asset, row.code]
        .map((k) => String(k || '').trim().toUpperCase())
        .filter(Boolean);
      const entry = {
        key: keys[0] || String(row.name || ''),
        name: String(row.name || keys[0] || '').trim(),
        price,
        change,
        changePct,
        asOf: String(row.as_of || row.quote_trade_date || '').trim(),
      };
      for (const k of keys) {
        if (!byKey.has(k)) byKey.set(k, entry);
      }
    }
  };
  ingest(globalRows);
  ingest(coreRows);

  const items = [];
  const seen = new Set();
  for (const spec of INDEX_ORDER) {
    let found = null;
    for (const k of spec.keys) {
      const hit = byKey.get(k);
      if (hit && !seen.has(hit)) {
        found = hit;
        break;
      }
    }
    if (!found) continue;
    seen.add(found);
    const dir = found.changePct ?? found.change ?? 0;
    items.push({
      key: found.key,
      label: spec.label,
      fullName: found.name,
      priceText: formatPrice(found.price),
      changeText: formatSigned(found.change),
      pctText: formatSigned(found.changePct, '%'),
      tone: dir > 0 ? 'up' : dir < 0 ? 'down' : 'flat',
      asOf: found.asOf,
    });
  }
  return items;
}

/** Normalize financial news flash rows into concise single-line ticker headlines. */
export function normalizeTickerNews(rows = [], limit = 20) {
  const out = [];
  const seen = new Set();
  for (const row of Array.isArray(rows) ? rows : []) {
    if (!row || typeof row !== 'object') continue;
    const rawContent = String(row.content || row.summary || '').replace(/\s+/g, ' ').trim();
    let title = String(row.title || '').replace(/\s+/g, ' ').trim();
    if (!title && rawContent) {
      const bracketed = /^【([^】]{4,90})】/.exec(rawContent);
      if (bracketed) {
        title = bracketed[1].trim();
      } else {
        title = rawContent.replace(/^财联社\d+月\d+日电[，,：:\s]*/, '').trim();
      }
    }
    if (!title) continue;
    if (title.length > 76) title = `${title.slice(0, 75).trimEnd()}…`;
    const dedupKey = String(row.id || title);
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);

    const rawSource = String(row.source || '').trim().toLowerCase();
    const sourceLabel = SOURCE_LABELS[rawSource] || (rawSource ? rawSource.toUpperCase() : '');
    const rawUrl = String(row.source_url || row.url || '').trim();
    const href = SAFE_HTTP_RE.test(rawUrl) ? rawUrl : '';

    out.push({
      id: dedupKey,
      time: formatNewsTime(row.published_at || row.publish_time || row.time),
      title,
      fullText: rawContent || title,
      sourceLabel,
      href,
    });
    if (out.length >= limit) break;
  }
  return out;
}

function makeRequestId(prefix) {
  const rand = globalThis.crypto?.randomUUID?.()?.replace(/-/g, '').slice(0, 10)
    || Math.random().toString(36).slice(2, 12);
  return `${prefix}-${rand}`;
}

export function mountGlobalQuickSearch({
  api,
  onSelect,
  doc = globalThis.document,
  win = globalThis.window,
  storage = globalThis.localStorage,
  accountId,
  debounceMs = 120,
  refreshMs = DEFAULT_REFRESH_MS,
  indexRefreshMs,
  enableClock = true,
  feedsPaused = false,
} = {}) {
  if (
    !doc?.body ||
    typeof doc.body.appendChild !== 'function' ||
    typeof doc.createElement !== 'function' ||
    !api?.searchAssets
  ) {
    return { dispose() {} };
  }

  const existing = doc.getElementById('rwb-global-quick-search');
  if (existing) existing.remove();

  const host = doc.createElement('div');
  host.id = 'rwb-global-quick-search';
  host.className = 'rwb-global-quick-search rwb-wind-dock';
  host.setAttribute('aria-label', '全局行情滚动与快捷搜索栏');
  host.innerHTML = `
    <div class="rwb-dock-row rwb-dock-indices" aria-label="全球主要指数滚动栏">
      <div class="rwb-dock-marquee" data-dock-marquee="indices">
        <div class="rwb-dock-track" data-dock-track="indices">
          <span class="rwb-dock-placeholder">正在加载全球主要指数…</span>
        </div>
      </div>
      <div class="rwb-dock-status">
        <span class="rwb-dock-signal" data-dock-signal title="行情连接状态" aria-hidden="true"><i></i><i></i><i></i></span>
        <time class="rwb-dock-clock" data-dock-clock>${escapeHtml(formatShanghaiClock())}</time>
        <button type="button" class="rwb-dock-refresh" data-dock-refresh title="刷新指数与快讯" aria-label="刷新指数与快讯"><svg class="rwb-dock-refresh-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/></svg></button>
      </div>
    </div>
    <div class="rwb-dock-row rwb-dock-bottom">
      <div class="rwb-dock-news" aria-label="热点新闻滚动栏">
        <div class="rwb-dock-marquee" data-dock-marquee="news">
          <div class="rwb-dock-track" data-dock-track="news">
            <span class="rwb-dock-placeholder">正在加载热点快讯…</span>
          </div>
        </div>
      </div>
      <div class="rwb-gqs-search-wrap" role="search" aria-label="全局个股快捷搜索">
        <div class="rwb-gqs-popup" role="listbox" aria-label="快捷搜索候选" hidden></div>
        <div class="rwb-gqs-bar">
          <button type="button" class="rwb-gqs-trigger" data-gqs-trigger aria-label="聚焦搜索框" title="按 / 快速搜索">
            <svg class="rwb-gqs-icon" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <circle cx="7" cy="7" r="4.75" stroke="currentColor" stroke-width="1.6"/>
              <path d="M10.75 10.75L14 14" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>
            </svg>
          </button>
          <input
            type="text"
            class="rwb-gqs-input"
            placeholder="代码/名称/简拼"
            aria-label="快捷搜索代码、名称或简拼"
            autocomplete="off"
            spellcheck="false"
            maxlength="120"
          />
          <kbd class="rwb-gqs-kbd" title="按 / 快速聚焦">/</kbd>
        </div>
      </div>
    </div>
  `;
  doc.body.appendChild(host);

  const input = host.querySelector('.rwb-gqs-input');
  const popup = host.querySelector('.rwb-gqs-popup');
  const triggerBtn = host.querySelector('[data-gqs-trigger]');
  const indicesTrack = host.querySelector('[data-dock-track="indices"]');
  const newsTrack = host.querySelector('[data-dock-track="news"]');
  const clockEl = host.querySelector('[data-dock-clock]');
  const signalEl = host.querySelector('[data-dock-signal]');
  const refreshBtn = host.querySelector('[data-dock-refresh]');

  let items = [];
  let activeIdx = 0;
  let open = false;
  let popupMode = 'recent';
  let timer = null;
  let closeAnimTimer = null;
  let blurTimer = null;
  let reqId = 0;
  let abort = null;
  let feedAbort = null;
  let indexAbort = null;
  let feedTimer = null;
  let indexTimer = null;
  let clockTimer = null;
  let feedStarted = false;
  let feedBusy = false;
  let indexBusy = false;
  let lastIndexSig = '';
  let disposed = false;

  const resolvedIndexRefreshMs = indexRefreshMs !== undefined
    ? indexRefreshMs
    : (refreshMs > 0 ? Math.min(refreshMs, DEFAULT_INDEX_REFRESH_MS) : 0);

  const setSignalState = (state, title) => {
    if (!signalEl) return;
    signalEl.dataset.state = state;
    if (title) signalEl.title = title;
  };

  const dockSymbolFor = (key) => (
    key === 'SSE' ? '000001.SH' : key === 'CSI300' ? '000300.SH' : key === 'CHINEXT' ? '399006.SZ' : key
  );

  const renderIndices = (indices, { bridgeOffline = false } = {}) => {
    if (!indicesTrack || disposed) return;
    if (!indices.length) {
      lastIndexSig = '';
      indicesTrack.classList.remove('is-scrolling');
      indicesTrack.innerHTML = feedsPaused
        ? '<span class="rwb-dock-placeholder">估值页已暂停指数同步</span>'
        : bridgeOffline
        ? '<a class="rwb-dock-placeholder" href="#/settings/data">未连接本机数据源 · 前往「设置 → 数据源」一键连接</a>'
        : '<span class="rwb-dock-placeholder">暂未取得全球主要指数，点右侧刷新重试</span>';
      return;
    }
    const sig = indices.map((item) => dockSymbolFor(item.key)).join(',');
    if (
      sig === lastIndexSig
      && indicesTrack.classList.contains('is-scrolling')
      && typeof indicesTrack.querySelectorAll === 'function'
    ) {
      const segments = indicesTrack.querySelectorAll('.rwb-dock-segment');
      if (segments.length >= 2) {
        let patched = true;
        for (const seg of segments) {
          const btns = seg.querySelectorAll?.('[data-dock-index-symbol]');
          if (!btns || btns.length !== indices.length) {
            patched = false;
            break;
          }
          for (let i = 0; i < indices.length; i += 1) {
            const item = indices[i];
            const btn = btns[i];
            btn.className = `rwb-idx-item is-${item.tone}`;
            btn.title = `${item.fullName}${item.asOf ? ` · ${item.asOf}` : ''} · 点击进入 K 线看盘`;
            const valEl = btn.querySelector?.('.rwb-idx-val');
            const chgEl = btn.querySelector?.('.rwb-idx-chg');
            const pctEl = btn.querySelector?.('.rwb-idx-pct');
            if (valEl) valEl.textContent = item.priceText;
            if (chgEl) chgEl.textContent = item.changeText;
            if (pctEl) pctEl.textContent = item.pctText;
          }
        }
        if (patched) return;
      }
    }
    const segmentHtml = indices
      .map((item) => {
        const dockSymbol = dockSymbolFor(item.key);
        return `<button type="button" class="rwb-idx-item is-${item.tone}" data-dock-index-symbol="${escapeHtml(dockSymbol)}" data-dock-index-name="${escapeHtml(item.fullName)}" title="${escapeHtml(`${item.fullName}${item.asOf ? ` · ${item.asOf}` : ''} · 点击进入 K 线看盘`)}"><span class="rwb-idx-name">${escapeHtml(item.label)}:</span><strong class="rwb-idx-val">${escapeHtml(item.priceText)}</strong><span class="rwb-idx-chg">${escapeHtml(item.changeText)}</span><span class="rwb-idx-pct">${escapeHtml(item.pctText)}</span></button>`;
      })
      .join('');
    lastIndexSig = sig;
    indicesTrack.style.setProperty('--dock-duration', `${Math.max(28, Math.round(indices.length * 4.5))}s`);
    indicesTrack.classList.add('is-scrolling');
    indicesTrack.innerHTML = `<div class="rwb-dock-segment">${segmentHtml}</div><div class="rwb-dock-segment" aria-hidden="true">${segmentHtml}</div>`;
  };

  const renderNews = (newsItems, { bridgeOffline = false } = {}) => {
    if (!newsTrack || disposed) return;
    if (!newsItems.length) {
      newsTrack.classList.remove('is-scrolling');
      newsTrack.innerHTML = feedsPaused
        ? '<span class="rwb-dock-placeholder">估值页已暂停快讯同步</span>'
        : bridgeOffline
        ? '<span class="rwb-dock-placeholder">连接本机数据源后自动同步热点快讯</span>'
        : '<span class="rwb-dock-placeholder">暂无热点快讯</span>';
      return;
    }
    const renderItem = (item) => {
      const inner = `${item.time ? `<span class="rwb-news-time">${escapeHtml(item.time)}</span>` : ''}<span class="rwb-news-title">${escapeHtml(item.title)}</span>${item.sourceLabel ? `<span class="rwb-news-src">(${escapeHtml(item.sourceLabel)})</span>` : ''}`;
      if (item.href) {
        return `<a class="rwb-news-item" href="${escapeHtml(item.href)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(item.fullText)}">${inner}</a>`;
      }
      return `<span class="rwb-news-item" title="${escapeHtml(item.fullText)}">${inner}</span>`;
    };
    const segmentHtml = newsItems.map(renderItem).join('');
    newsTrack.style.setProperty('--dock-duration', `${Math.max(48, Math.round(newsItems.length * 8.5))}s`);
    newsTrack.classList.add('is-scrolling');
    newsTrack.innerHTML = `<div class="rwb-dock-segment">${segmentHtml}</div><div class="rwb-dock-segment" aria-hidden="true">${segmentHtml}</div>`;
  };

  const executeToolRows = async (toolName, args, forceRefresh, signal, allowLive = true) => {
    if (typeof api.executeDataTool !== 'function') return { rows: [], usedLive: false };
    const toolArgs = { request_id: makeRequestId('dock'), ...args };
    if (forceRefresh && toolName === 'get_index_quote') {
      toolArgs.refresh = true;
    }
    const payload = {
      arguments: toolArgs,
      refresh: forceRefresh,
    };
    const res = await api.executeDataTool(toolName, payload, { signal });
    const rows = Array.isArray(res?.rows)
      ? res.rows
      : Array.isArray(res?.data?.rows)
        ? res.data.rows
        : [];
    if (allowLive && !feedsPaused && !signal?.aborted && !rows.length && !forceRefresh && (res?.status === 'not_loaded' || res?.status === 'empty' || res?.status === 'stale')) {
      const liveArgs = { request_id: makeRequestId('dock-live'), ...args };
      if (toolName === 'get_index_quote') liveArgs.refresh = true;
      const livePayload = {
        arguments: liveArgs,
        refresh: true,
      };
      const liveRes = await api.executeDataTool(toolName, livePayload, { signal });
      const liveRows = Array.isArray(liveRes?.rows)
        ? liveRes.rows
        : Array.isArray(liveRes?.data?.rows)
          ? liveRes.data.rows
          : [];
      return { rows: liveRows, usedLive: true };
    }
    return { rows, usedLive: Boolean(forceRefresh) };
  };

  const refreshIndices = async (forceRefresh = true) => {
    if (disposed || feedsPaused || typeof api.executeDataTool !== 'function') return false;
    if (indexBusy) return false;
    indexBusy = true;
    indexAbort?.abort();
    indexAbort = new AbortController();
    const signal = indexAbort.signal;
    try {
      const [globalRes, coreRes] = await Promise.allSettled([
        executeToolRows('get_index_quote', { index_set: 'global-v1' }, forceRefresh, signal),
        executeToolRows('get_index_quote', { index_set: 'core-v1' }, forceRefresh, signal),
      ]);
      if (disposed || signal.aborted) return false;
      const globalRows = globalRes.status === 'fulfilled' ? globalRes.value.rows : [];
      const coreRows = coreRes.status === 'fulfilled' ? coreRes.value.rows : [];
      const indices = normalizeTickerIndices(globalRows, coreRows);
      if (indices.length || !indicesTrack?.classList.contains('is-scrolling')) {
        renderIndices(indices);
      }
      if (indices.length) {
        setSignalState('live', `指数实时已同步 · ${formatShanghaiClock()}`);
        return true;
      }
      return false;
    } catch (err) {
      if (!disposed && err?.name !== 'AbortError') {
        safeLog('global_dock_indices_failed', { status: err?.code || 'request_failed' });
      }
      return false;
    } finally {
      indexBusy = false;
    }
  };

  const refreshNews = async (forceRefresh = true) => {
    if (disposed || feedsPaused || typeof api.executeDataTool !== 'function') return false;
    try {
      const signal = feedAbort?.signal;
      const { rows } = await executeToolRows('get_financial_news', { limit: 20 }, forceRefresh, signal);
      if (disposed || feedsPaused || signal?.aborted) return false;
      const newsItems = normalizeTickerNews(rows, 20);
      if (newsItems.length || !newsTrack?.classList.contains('is-scrolling')) {
        renderNews(newsItems);
      }
      return newsItems.length > 0;
    } catch (err) {
      if (!disposed && err?.name !== 'AbortError') {
        safeLog('global_dock_news_failed', { status: err?.code || 'request_failed' });
      }
      return false;
    }
  };

  const refreshFeeds = async (forceRefresh = false, { allowLive = true } = {}) => {
    if (disposed || feedsPaused || typeof api.executeDataTool !== 'function') return;
    if (feedBusy && !forceRefresh) return;
    feedStarted = true;
    feedBusy = true;
    feedAbort?.abort();
    feedAbort = new AbortController();
    const signal = feedAbort.signal;
    refreshBtn?.classList.add('is-spinning');
    setSignalState('loading', '正在同步指数与热点快讯…');

    let idxOk = false;
    let newsOk = false;
    let idxUsedLive = Boolean(forceRefresh);
    try {
      const [globalRes, coreRes, newsRes] = await Promise.allSettled([
        executeToolRows('get_index_quote', { index_set: 'global-v1' }, forceRefresh, signal, allowLive),
        executeToolRows('get_index_quote', { index_set: 'core-v1' }, forceRefresh, signal, allowLive),
        executeToolRows('get_financial_news', { limit: 20 }, forceRefresh, signal, allowLive),
      ]);
      if (disposed || signal.aborted) return;

      const isBridgeOfflineErr = (result) =>
        result.status === 'rejected' &&
        (result.reason?.code === 'local_data_bridge_offline' ||
          result.reason?.code === 'local_data_bridge_required');
      const bridgeOffline =
        isBridgeOfflineErr(globalRes) || isBridgeOfflineErr(coreRes) || isBridgeOfflineErr(newsRes);

      const globalRows = globalRes.status === 'fulfilled' ? globalRes.value.rows : [];
      const coreRows = coreRes.status === 'fulfilled' ? coreRes.value.rows : [];
      if (
        (globalRes.status === 'fulfilled' && globalRes.value.usedLive)
        && (coreRes.status === 'fulfilled' && coreRes.value.usedLive)
      ) {
        idxUsedLive = true;
      }
      const indices = normalizeTickerIndices(globalRows, coreRows);
      if (indices.length || !indicesTrack?.classList.contains('is-scrolling')) {
        renderIndices(indices, { bridgeOffline });
      }
      idxOk = indices.length > 0;

      const newsRows = newsRes.status === 'fulfilled' ? newsRes.value.rows : [];
      const newsItems = normalizeTickerNews(newsRows, 20);
      if (newsItems.length || !newsTrack?.classList.contains('is-scrolling')) {
        renderNews(newsItems, { bridgeOffline });
      }
      newsOk = newsItems.length > 0;

      const stamp = formatShanghaiClock();
      if (idxOk || newsOk) {
        setSignalState('live', `已同步 · ${stamp}`);
      } else if (bridgeOffline) {
        setSignalState('degraded', '未连接本机数据源 · 前往「账号与设备」下载启动包');
      } else {
        setSignalState('degraded', `同步未返回数据 · ${stamp}`);
      }
    } catch (err) {
      if (!disposed && err?.name !== 'AbortError') {
        safeLog('global_dock_feed_failed', { status: err?.code || 'request_failed' });
        setSignalState('degraded', '行情或快讯暂时不可用');
      }
    } finally {
      feedBusy = false;
      refreshBtn?.classList.remove('is-spinning');
    }
    if (allowLive && !disposed && !signal.aborted && !idxUsedLive && resolvedIndexRefreshMs > 0 && doc.visibilityState !== 'hidden') {
      void refreshIndices(true);
    }
  };

  const closePopup = (immediate = false) => {
    open = false;
    clearTimeout(timer);
    abort?.abort();
    reqId += 1;
    clearTimeout(closeAnimTimer);
    popup.classList.remove('is-open');
    if (immediate) {
      popup.hidden = true;
      popup.innerHTML = '';
      return;
    }
    closeAnimTimer = setTimeout(() => {
      if (!open && !disposed) {
        popup.hidden = true;
        popup.innerHTML = '';
      }
    }, 150);
  };

  const revealPopup = () => {
    clearTimeout(closeAnimTimer);
    const wasHidden = popup.hidden;
    popup.hidden = false;
    if (wasHidden && typeof win?.requestAnimationFrame === 'function') {
      win.requestAnimationFrame(() => {
        if (open && !disposed) popup.classList.add('is-open');
      });
    } else {
      popup.classList.add('is-open');
    }
  };

  const renderPopup = (emptyText = '') => {
    if (!open) {
      closePopup();
      return;
    }
    const isRecent = popupMode === 'recent' && !input.value.trim();
    if (!isRecent && !input.value.trim()) {
      closePopup();
      return;
    }
    const headHtml = isRecent
      ? '<div class="rwb-gqs-popup-head"><span>历史记录</span></div>'
      : '';
    if (!items.length) {
      popup.innerHTML = `${headHtml}<div class="rwb-gqs-empty">${escapeHtml(emptyText || (isRecent ? '暂无最近浏览记录，输入代码/简称搜索' : '未找到匹配标的'))}</div>`;
      revealPopup();
      return;
    }
    const listHtml = items
      .map(
        (item, idx) =>
          `<button type="button" role="option" class="rwb-gqs-item${idx === activeIdx ? ' is-active' : ''}" data-gqs-idx="${idx}" aria-selected="${idx === activeIdx}"><span class="rwb-gqs-tag">${escapeHtml(item.tag || marketTagForSymbol(item.asset, item.exchange))}</span><span class="rwb-gqs-code">${escapeHtml(item.asset)}</span><span class="rwb-gqs-name">${escapeHtml(item.name)}</span></button>`,
      )
      .join('');
    const footHtml = isRecent
      ? '<div class="rwb-gqs-popup-foot"><button type="button" class="rwb-gqs-clear" data-gqs-clear>删除历史记录</button></div>'
      : '';
    popup.innerHTML = `${headHtml}<div class="rwb-gqs-list">${listHtml}</div>${footHtml}`;
    revealPopup();
  };

  const openRecentPopup = () => {
    popupMode = 'recent';
    items = readRecentHistory(storage, accountId, RECENT_DISPLAY_LIMIT);
    activeIdx = 0;
    open = true;
    renderPopup();
  };

  const queryNow = async (raw, retries = 0) => {
    const q = String(raw || '').normalize('NFKC').trim();
    if (!q || disposed) {
      openRecentPopup();
      return [];
    }
    const id = ++reqId;
    abort?.abort();
    abort = new AbortController();
    const signal = abort.signal;
    try {
      const localHits = searchMultiAssetCatalog(q, { limit: 6 });
      const fetchMultiDirectory = async () => {
        if (typeof globalThis.fetch !== 'function') return [];
        try {
          const resp = await globalThis.fetch(
            `/api/research/fingpt-harness/mentions?q=${encodeURIComponent(q)}&limit=10`,
            { credentials: 'same-origin', signal },
          );
          if (!resp.ok) return [];
          const payload = await resp.json();
          return (Array.isArray(payload?.tickers) ? payload.tickers : [])
            .map((item) => {
              const asset = normalizeAssetSymbol(item?.symbol || item?.id || '');
              const assetType = String(item?.asset_type || 'stock').trim().toLowerCase();
              if (!asset || !item?.name || !['stock', 'index', 'etf', 'fund', 'bond', 'commodity', 'futures'].includes(assetType)) return null;
              const exchange = isRegionalIndex(asset) ? '' : (asset.includes('.') ? asset.split('.')[1] : String(item?.market || ''));
              return {
                asset,
                name: String(item.name).trim(),
                asset_type: assetType,
                exchange,
                tag: marketTagForSymbol(asset, exchange, assetType),
              };
            })
            .filter(Boolean);
        } catch {
          return [];
        }
      };
      let data = { items: [], status: 'ready' };
      let multiHits = [];
      try {
        [data, multiHits] = await Promise.all([
          api.searchAssets(q, { limit: 8, signal }).catch((searchErr) => {
            if (searchErr?.name === 'AbortError') throw searchErr;
            return { items: [], status: 'ready', _err: searchErr };
          }),
          fetchMultiDirectory(),
        ]);
        if (data?._err && !localHits.length && !multiHits.length) throw data._err;
      } catch (searchErr) {
        if (searchErr?.name === 'AbortError') throw searchErr;
        if (!localHits.length && !multiHits.length) throw searchErr;
      }
      if (disposed || id !== reqId) return [];
      const stockHits = (Array.isArray(data?.items) ? data.items : [])
        .filter((item) => item && ['stock', 'index', 'etf', 'fund', 'bond', 'commodity', 'futures'].includes(item.asset_type) && isSupportedAssetSymbol(item.asset, item.asset_type) && item.name)
        .slice(0, 8)
        .map((item) => ({
          asset: normalizeAssetSymbol(item.asset),
          name: String(item.name).trim(),
          asset_type: item.asset_type,
          exchange: isRegionalIndex(item.asset) ? '' : item.exchange || item.asset.split('.')[1] || '',
          tag: marketTagForSymbol(item.asset, item.exchange, item.asset_type),
        }));
      const merged = [];
      const seen = new Set();
      const qUpper = q.toUpperCase();
      const preferLocal = localHits.filter((h) => h.asset === qUpper || h.asset.split('.')[0] === qUpper || h.name.toLowerCase() === q.toLowerCase());
      const restLocal = localHits.filter((h) => !preferLocal.includes(h));
      for (const candidate of [...preferLocal, ...stockHits, ...multiHits, ...restLocal]) {
        if (!candidate?.asset || seen.has(candidate.asset)) continue;
        seen.add(candidate.asset);
        merged.push(candidate);
        if (merged.length >= 10) break;
      }
      popupMode = 'search';
      items = merged;
      activeIdx = 0;
      open = true;
      const loading = data?.status === 'loading';
      if (loading && retries < 12) {
        clearTimeout(timer);
        timer = setTimeout(() => {
          if (!disposed && open && id === reqId && !signal.aborted) void queryNow(q, retries + 1);
        }, Math.min(250 * (retries + 1), 2000));
      }
      renderPopup(loading && retries < 12 ? '正在加载证券目录…' : data?.complete === false ? '证券目录尚未完整加载，请稍后重试' : '未找到匹配标的');
      return merged;
    } catch (err) {
      if (disposed || id !== reqId || err?.name === 'AbortError') return [];
      safeLog('global_quick_search_failed', { status: err?.code || 'request_failed' });
      popupMode = 'search';
      items = [];
      open = true;
      renderPopup('搜索暂时不可用');
      return [];
    }
  };

  const commitItem = (item) => {
    if (!item?.asset) return;
    recordRecentHistory(item, storage, accountId);
    input.value = '';
    items = [];
    closePopup();
    input.blur();
    onSelect?.(item);
  };

  const onInput = () => {
    clearTimeout(timer);
    abort?.abort();
    reqId += 1;
    items = [];
    const q = input.value.trim();
    if (!q) {
      abort?.abort();
      openRecentPopup();
      return;
    }
    timer = setTimeout(() => {
      void queryNow(q);
    }, debounceMs);
  };

  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown') {
      if (!items.length) return;
      e.preventDefault();
      open = true;
      activeIdx = (activeIdx + 1) % items.length;
      renderPopup();
    } else if (e.key === 'ArrowUp') {
      if (!items.length) return;
      e.preventDefault();
      open = true;
      activeIdx = (activeIdx - 1 + items.length) % items.length;
      renderPopup();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      closePopup();
      input.blur();
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (open && items[activeIdx]) {
        commitItem(items[activeIdx]);
        return;
      }
      const q = input.value.trim();
      if (!q) return;
      clearTimeout(timer);
      void queryNow(q).then((found) => {
        if (found[0]) commitItem(found[0]);
      });
    }
  };

  const onFocus = () => {
    clearTimeout(blurTimer);
    host.classList.add('is-focused');
    if (input.value.trim()) {
      if (items.length) {
        open = true;
        renderPopup();
      }
      return;
    }
    openRecentPopup();
  };

  const onInputClick = () => {
    clearTimeout(blurTimer);
    if (!open && !input.value.trim()) {
      openRecentPopup();
    }
  };

  const onBlur = () => {
    host.classList.remove('is-focused');
    clearTimeout(blurTimer);
    blurTimer = setTimeout(() => {
      if (!disposed) closePopup();
    }, 60);
  };

  const onTriggerClick = () => {
    input.focus();
    input.select();
    if (!input.value.trim()) openRecentPopup();
  };

  const onRefreshClick = () => {
    void refreshFeeds(true);
  };

  const onIndicesClick = (e) => {
    const btn = e.target?.closest?.('[data-dock-index-symbol]');
    if (!btn) return;
    const sym = String(btn.getAttribute('data-dock-index-symbol') || '').trim();
    const name = String(btn.getAttribute('data-dock-index-name') || sym).trim();
    if (!sym) return;
    commitItem({ asset: sym, name, asset_type: 'index', exchange: isRegionalIndex(sym) ? '' : sym.split('.')[1] || '', tag: marketTagForSymbol(sym, '', 'index') });
  };

  const onPopupMouseDown = (e) => {
    if (e.target?.closest?.('[data-gqs-clear]')) {
      e.preventDefault();
      clearRecentHistory(storage, accountId);
      items = [];
      activeIdx = 0;
      popupMode = 'recent';
      open = true;
      renderPopup();
      return;
    }
    const btn = e.target?.closest?.('[data-gqs-idx]');
    if (!btn) return;
    e.preventDefault();
    const idx = Number(btn.getAttribute('data-gqs-idx'));
    if (Number.isInteger(idx) && items[idx]) commitItem(items[idx]);
  };

  const onPopupMouseOver = (e) => {
    const btn = e.target?.closest?.('[data-gqs-idx]');
    if (!btn) return;
    const idx = Number(btn.getAttribute('data-gqs-idx'));
    if (Number.isInteger(idx) && idx !== activeIdx && items[idx]) {
      activeIdx = idx;
      renderPopup();
    }
  };

  const onGlobalKeyDown = (e) => {
    if (disposed || e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === '/' && !isEditableTarget(e.target)) {
      e.preventDefault();
      input.focus();
      input.select();
    }
  };

  input.addEventListener('input', onInput);
  input.addEventListener('keydown', onKeyDown);
  input.addEventListener('focus', onFocus);
  input.addEventListener('click', onInputClick);
  input.addEventListener('blur', onBlur);
  triggerBtn?.addEventListener('click', onTriggerClick);
  refreshBtn?.addEventListener('click', onRefreshClick);
  indicesTrack?.addEventListener('click', onIndicesClick);
  popup.addEventListener('mousedown', onPopupMouseDown);
  popup.addEventListener('mouseover', onPopupMouseOver);
  win?.addEventListener?.('keydown', onGlobalKeyDown);

  if (enableClock && clockEl) {
    clockTimer = setInterval(() => {
      if (!disposed && clockEl) clockEl.textContent = formatShanghaiClock();
    }, 1000);
  }

  const onVisibilityChange = () => {
    if (!disposed && doc.visibilityState === 'visible' && resolvedIndexRefreshMs > 0) {
      void refreshIndices(true);
    }
  };
  doc?.addEventListener?.('visibilitychange', onVisibilityChange);

  function pauseFeeds() {
    feedAbort?.abort();
    indexAbort?.abort();
    if (!feedStarted) {
      renderIndices([]);
      renderNews([]);
    }
    setSignalState('idle', '个股估值页已暂停行情与快讯同步');
    if (refreshBtn) refreshBtn.disabled = true;
  }
  if (typeof api.executeDataTool === 'function') {
    if (feedsPaused) pauseFeeds();
    else void refreshFeeds(false);
    if (resolvedIndexRefreshMs > 0) {
      indexTimer = setInterval(() => {
        if (!disposed && doc.visibilityState !== 'hidden') {
          void refreshIndices(true);
        }
      }, resolvedIndexRefreshMs);
    }
    if (refreshMs > 0) {
      feedTimer = setInterval(() => {
        if (!disposed && doc.visibilityState !== 'hidden') {
          void refreshNews(true);
        }
      }, refreshMs);
    }
  } else {
    renderIndices([]);
    renderNews([]);
  }

  return {
    setFeedsPaused(paused) {
      if (disposed || paused === feedsPaused) return;
      feedsPaused = paused;
      if (paused) pauseFeeds();
      else {
        if (refreshBtn) refreshBtn.disabled = false;
        // Restore the normal timers. Only a cold dock needs an initial read.
        if (!feedStarted) {
          renderIndices([]);
          renderNews([]);
          void refreshFeeds(false, { allowLive: false });
        } else {
          feedAbort = new AbortController();
          setSignalState('idle', '已恢复定时同步');
        }
      }
    },
    focus() {
      input.focus();
    },
    refresh() {
      return refreshFeeds(true);
    },
    refreshIndices() {
      return refreshIndices(true);
    },
    dispose() {
      disposed = true;
      clearTimeout(timer);
      clearTimeout(closeAnimTimer);
      clearTimeout(blurTimer);
      clearInterval(feedTimer);
      clearInterval(indexTimer);
      clearInterval(clockTimer);
      abort?.abort();
      feedAbort?.abort();
      indexAbort?.abort();
      input.removeEventListener('input', onInput);
      input.removeEventListener('keydown', onKeyDown);
      input.removeEventListener('focus', onFocus);
      input.removeEventListener('click', onInputClick);
      input.removeEventListener('blur', onBlur);
      triggerBtn?.removeEventListener('click', onTriggerClick);
      refreshBtn?.removeEventListener('click', onRefreshClick);
      indicesTrack?.removeEventListener('click', onIndicesClick);
      popup.removeEventListener('mousedown', onPopupMouseDown);
      popup.removeEventListener('mouseover', onPopupMouseOver);
      win?.removeEventListener?.('keydown', onGlobalKeyDown);
      doc?.removeEventListener?.('visibilitychange', onVisibilityChange);
      host.remove();
    },
  };
}
