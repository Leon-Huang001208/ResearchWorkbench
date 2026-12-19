import { nextListIndex } from './list-keynav.mjs';
import { escapeHTML as e } from './markdown.mjs';
import { safeLog } from './core.mjs';
import { isRegionalIndex, searchMultiAssetCatalog } from './asset-datahub.mjs';
import {
  marketTagForSymbol,
  readRecentHistory,
  recordRecentHistory,
  clearRecentHistory,
} from './global-quick-search.mjs';

export const normalizeAssetSearch = value => String(value || '').normalize('NFKC').trim().toLowerCase().slice(0, 120);
const validStockItem = item => item && item.asset_type === 'stock' && /^\d{6}\.(SH|SZ|BJ)$/.test(item.asset) && typeof item.name === 'string' && item.name.trim();
const MULTI_ASSET_TYPES = new Set(['stock', 'index', 'etf', 'fund', 'bond', 'futures', 'commodity']);
const validMultiItem = item => item && MULTI_ASSET_TYPES.has(item.asset_type) && /^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$/.test(item.asset) && typeof item.name === 'string' && item.name.trim();
const listId = 'asset-search-results';
const optionId = index => `asset-search-option-${index}`;

function hasPopupContent(state) {
  if (!state?.open) return false;
  if (state.query) return true;
  return state.status === 'recent';
}

function formatItemTag(item) {
  return item?.tag || marketTagForSymbol(item?.asset, item?.exchange, item?.asset_type);
}

function resultHTML(state) {
  if (!hasPopupContent(state)) return '';
  const isRecent = !state.query && state.status === 'recent';
  const items = Array.isArray(state.items) ? state.items : [];
  const headHtml = isRecent
    ? '<div class="asset-search-recent-head"><span>历史记录</span></div>'
    : '';
  const note = isRecent
    ? (!items.length ? '暂无最近浏览记录，输入代码/简称搜索' : '')
    : state.status === 'loading'
      ? '正在准备证券目录…'
      : state.status === 'stale'
        ? '正在更新目录，以下为已保存结果。'
        : state.status === 'empty'
          ? '没有匹配的证券。'
          : state.error || '';
  const listHtml = items.length
    ? `<div id="${listId}" role="listbox" aria-label="${isRecent ? '历史浏览记录' : '匹配的资产'}">${items
        .map(
          (item, index) =>
            `<button type="button" role="option" id="${optionId(index)}" data-asset-search-result="${index}" aria-selected="${state.selected === index}"><span class="asset-search-tag">${e(formatItemTag(item))}</span><span class="asset-search-code">${e(item.asset)}</span><strong class="asset-search-name">${e(item.name)}</strong></button>`,
        )
        .join('')}</div>`
    : `<div id="${listId}" role="listbox" aria-label="${isRecent ? '历史浏览记录' : '匹配的资产'}"></div>`;
  const footHtml =
    isRecent && items.length
      ? '<div class="asset-search-recent-foot"><button type="button" class="asset-search-recent-clear" data-asset-search-clear-recent>删除历史记录</button></div>'
      : '';
  return `<div class="asset-search-popup${isRecent ? ' is-recent' : ''}">${headHtml}${listHtml}${note ? `<p role="status">${e(note)}</p>` : ''}${['error', 'unavailable'].includes(state.status) ? '<button type="button" class="button small" data-asset-search-retry>重试目录查询</button>' : ''}${footHtml}</div>`;
}

export function renderAssetSearch(state = {}, { placeholder = '代码 / 名称 / 简拼' } = {}) {
  return `<div class="asset-code-search"><label class="sr-only" for="asset-search-input">搜索A股：代码、名称或拼音首字母</label><input id="asset-search-input" type="search" maxlength="120" role="combobox" aria-autocomplete="list" aria-controls="${listId}" aria-expanded="${hasPopupContent(state)}"${state.selected >= 0 && hasPopupContent(state) ? ` aria-activedescendant="${optionId(state.selected)}"` : ''} autocomplete="off" spellcheck="false" placeholder="${e(placeholder)}" value="${e(state.query || '')}"><div data-asset-search-results>${resultHTML(state)}</div></div>`;
}

export function createAssetSearchController({ api, onChange = () => {}, onSelect = () => {}, account = () => globalThis.__RWB_USER_ID__ || 'single-user', storage = globalThis.localStorage, debounceMs = 120, pollMs = 500, maxPollMs = 60000, multiAsset = false } = {}) {
  const validItem = multiAsset ? validMultiItem : validStockItem;
  const state = { query: '', items: [], status: 'idle', open: false, selected: -1, error: '', totalCount: 0 };
  let owner = account(); let generation = 0; let abort; let timer; let disposed = false;
  const current = ticket => !disposed && ticket === generation && owner === account();
  const notify = () => { if (!disposed) onChange(state); };
  function cancel() { generation++; abort?.abort(); abort = null; clearTimeout(timer); }
  function ensureOwner() {
    if (owner === account()) return true;
    cancel(); owner = account(); Object.assign(state, { query: '', items: [], open: false, selected: -1, status: 'idle', error: '', totalCount: 0 }); notify(); return false;
  }
  function loadRecents() {
    if (!multiAsset) return [];
    const acct = account();
    let list = readRecentHistory(storage, acct, 8);
    if (!list.length && acct === 'local') list = readRecentHistory(storage, 'single-user', 8);
    return list.filter(validItem);
  }
  function openRecent() {
    if (disposed || !multiAsset) return false;
    ensureOwner();
    if (state.query) return false;
    const recents = loadRecents();
    Object.assign(state, {
      query: '',
      items: recents,
      status: 'recent',
      open: true,
      selected: recents.length ? 0 : -1,
      error: '',
    });
    notify();
    return recents.length > 0;
  }
  function clearRecent() {
    if (disposed) return;
    ensureOwner();
    clearRecentHistory(storage, account());
    if (account() === 'local') clearRecentHistory(storage, 'single-user');
    if (!state.query) {
      Object.assign(state, { items: [], status: 'recent', open: true, selected: -1, error: '' });
      notify();
    }
  }
  async function read(ticket, query, started) {
    if (!current(ticket)) { ensureOwner(); return; }
    abort = new AbortController(); const request = abort;
    try {
      const localHits = multiAsset ? searchMultiAssetCatalog(query, { limit: 6 }) : [];
      let data = null;
      try {
        data = await api.searchAssets(query, { signal: request.signal, limit: 20 });
      } catch (searchErr) {
        if (searchErr?.name === 'AbortError' || !multiAsset || !localHits.length) throw searchErr;
        data = { status: 'ready', items: [], total_count: localHits.length };
      }
      if (!current(ticket)) { ensureOwner(); return; }
      if (!data || !Array.isArray(data.items) || !['loading', 'ready', 'stale', 'error', 'unavailable'].includes(data.status)) throw new Error('证券目录响应格式异常，请重试。');
      const remoteItems = data.items.filter(validItem).slice(0, 20).map(item => ({
        ...item,
        name: item.name.slice(0, 120),
        exchange: isRegionalIndex(item.asset) ? '' : item.exchange || item.asset.split('.')[1] || '',
        tag: item.tag || marketTagForSymbol(item.asset, item.exchange, item.asset_type),
      }));
      if (multiAsset && localHits.length) {
        const merged = [];
        const seen = new Set();
        const qUpper = query.toUpperCase();
        const exactLocal = localHits.filter(h => h.asset === qUpper || h.asset.split('.')[0] === qUpper || h.name.toLowerCase() === query);
        const restLocal = localHits.filter(h => !exactLocal.includes(h));
        for (const cand of [...exactLocal, ...remoteItems, ...restLocal]) {
          if (!cand?.asset || seen.has(cand.asset)) continue;
          seen.add(cand.asset);
          merged.push({
            ...cand,
            tag: cand.tag || marketTagForSymbol(cand.asset, cand.exchange, cand.asset_type),
          });
          if (merged.length >= 20) break;
        }
        state.items = merged;
      } else {
        state.items = remoteItems;
      }
      state.totalCount = Number.isSafeInteger(data.total_count) ? data.total_count : 0;
      state.status = data.status === 'ready' && !state.items.length ? 'empty' : data.status;
      state.selected = state.items.length ? Math.min(Math.max(0, state.selected), state.items.length - 1) : -1;
      state.error = ['error', 'unavailable'].includes(data.status) && !state.items.length ? '证券目录暂不可用，请重试。' : '';
      if (['loading', 'stale'].includes(data.status)) {
        if (Date.now() - started < maxPollMs) timer = setTimeout(() => { void read(ticket, query, started); }, pollMs);
        else { state.status = 'error'; state.error = '证券目录仍未加载完成，请稍后重试。'; }
      }
      notify();
    } catch (error) {
      if (!current(ticket)) { ensureOwner(); return; }
      state.status = 'error'; state.error = error.name === 'AbortError' ? '证券目录读取已取消，请重试。' : error.message || '证券目录读取失败，请重试。';
      safeLog('asset_search_failed', { status: error.code || 'request_failed' }); notify();
    } finally { if (abort === request) abort = null; }
  }
  function search(value) {
    if (disposed) return Promise.resolve();
    ensureOwner(); cancel(); const query = normalizeAssetSearch(value);
    Object.assign(state, { query, items: [], selected: -1, status: query ? 'loading' : 'idle', open: Boolean(query), error: '' }); notify();
    return query ? read(generation, query, Date.now()) : Promise.resolve();
  }
  function schedule(value) {
    if (disposed) return;
    ensureOwner(); cancel(); const query = normalizeAssetSearch(value);
    if (!query) {
      if (multiAsset) { openRecent(); return; }
      Object.assign(state, { query: '', items: [], selected: -1, status: 'idle', open: false, error: '' }); notify();
      return;
    }
    Object.assign(state, { query, items: [], selected: -1, status: 'loading', open: true, error: '' }); notify();
    const ticket = generation; timer = setTimeout(() => { if (current(ticket)) void read(ticket, query, Date.now()); }, debounceMs);
  }
  function select(index) {
    if (!ensureOwner() || disposed || !state.open || !Number.isInteger(index) || !validItem(state.items[index])) return;
    const item = state.items[index]; state.open = false; notify();
    if (multiAsset) recordRecentHistory(item, storage, account());
    try { Promise.resolve(onSelect({ ...item })).catch(() => { safeLog('asset_search_select_failed', { status: 'navigation_failed' }); }); }
    catch { safeLog('asset_search_select_failed', { status: 'navigation_failed' }); }
  }
  function hover(index) {
    if (disposed || !state.open || !Number.isInteger(index) || !state.items[index] || state.selected === index) return;
    state.selected = index;
    notify();
  }
  function key(value) {
    if (!ensureOwner() || disposed) return false;
    if (value === 'Escape') { state.open = false; notify(); return true; }
    if (value === 'Enter' && state.query) {
      if (state.items.length) {
        select(Math.max(0, state.selected));
        return true;
      }
      void search(state.query).then(() => {
        if (!disposed && state.open && state.items.length) select(0);
      });
      return true;
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End', 'Enter'].includes(value) || !state.items.length) return false;
    if (value === 'Enter') { select(Math.max(0, state.selected)); return true; }
    state.open = true;
    state.selected = nextListIndex({
      key: value,
      count: state.items.length,
      current: state.selected,
      axis: 'vertical',
    }) ?? state.selected;
    notify(); return true;
  }
  return { state, search, schedule, openRecent, clearRecent, hover, key, select, close() { state.open = false; notify(); }, dispose() { cancel(); disposed = true; state.items = []; state.open = false; } };
}

export function mountAssetSearch(slot, { asset = '', onSelect, api, account, storage, placeholder, multiAsset = false } = {}) {
  let currentAsset = asset;
  const resolvedPlaceholder = placeholder || slot?.dataset?.placeholder || (multiAsset ? '搜索代码 / 简称 / 简拼' : '代码 / 名称 / 简拼');
  slot.innerHTML = renderAssetSearch({}, { placeholder: resolvedPlaceholder });
  const input = slot.querySelector('input'); const results = slot.querySelector('[data-asset-search-results]');
  let lastListKey = '';
  const buildListKey = (st) =>
    st.open ? `${st.status}|${st.query}|${st.error}|${st.items.map((i) => i.asset).join(',')}` : '';
  const controller = createAssetSearchController({
    api,
    account,
    storage,
    multiAsset,
    onSelect: (item) => {
      input.value = '';
      input.blur?.();
      return onSelect?.(item);
    },
    onChange(state) {
      const nextKey = buildListKey(state);
      const expanded = hasPopupContent(state);
      const existingOpts =
        nextKey && nextKey === lastListKey && typeof results.querySelectorAll === 'function'
          ? results.querySelectorAll('[data-asset-search-result]')
          : null;
      if (existingOpts && existingOpts.length === state.items.length && existingOpts.length > 0) {
        for (const opt of existingOpts) {
          const idx = Number(opt.dataset?.assetSearchResult);
          opt.setAttribute('aria-selected', String(idx === state.selected));
        }
      } else {
        results.innerHTML = resultHTML(state);
        lastListKey = nextKey;
      }
      input.setAttribute('aria-expanded', String(expanded));
      if (state.selected >= 0 && expanded) input.setAttribute('aria-activedescendant', optionId(state.selected));
      else input.removeAttribute('aria-activedescendant');
    },
  });
  const onInput = () => controller.schedule(input.value);
  const onKey = event => { if (!event.isComposing && controller.key(event.key)) event.preventDefault(); };
  const onMouseDown = event => {
    if (event.target.closest('[data-asset-search-clear-recent]')) {
      event.preventDefault();
      event.stopPropagation();
      controller.clearRecent();
      return;
    }
    const result = event.target.closest('[data-asset-search-result]');
    if (result) {
      event.preventDefault();
      controller.select(Number(result.dataset.assetSearchResult));
      return;
    }
    if (event.target.closest('[data-asset-search-retry]')) {
      event.preventDefault();
      void controller.search(input.value);
    }
  };
  const onMouseOver = event => {
    const result = event.target.closest('[data-asset-search-result]');
    if (result) controller.hover(Number(result.dataset.assetSearchResult));
  };
  const onOutside = event => { if (!slot.contains(event.target)) controller.close(); };
  const onFocus = () => {
    if (normalizeAssetSearch(input.value)) {
      const wasOpen = controller.state.open;
      controller.state.open = true;
      if (!wasOpen) {
        results.innerHTML = resultHTML(controller.state);
        lastListKey = buildListKey(controller.state);
      }
      input.setAttribute('aria-expanded', String(hasPopupContent(controller.state)));
    } else if (multiAsset && !controller.state.open) {
      controller.openRecent();
    }
  };
  input.addEventListener('input', onInput);
  input.addEventListener('keydown', onKey);
  input.addEventListener('focus', onFocus);
  input.addEventListener('click', onFocus);
  results.addEventListener('mousedown', onMouseDown);
  results.addEventListener('mouseover', onMouseOver);
  slot.ownerDocument.addEventListener('pointerdown', onOutside);
  return {
    update({ asset: next = '' } = {}) { if (next !== currentAsset) { currentAsset = next; input.value = ''; void controller.search(''); } },
    dispose() {
      controller.dispose();
      input.removeEventListener('input', onInput);
      input.removeEventListener('keydown', onKey);
      input.removeEventListener('focus', onFocus);
      input.removeEventListener('click', onFocus);
      results.removeEventListener('mousedown', onMouseDown);
      results.removeEventListener('mouseover', onMouseOver);
      slot.ownerDocument.removeEventListener('pointerdown', onOutside);
    },
  };
}
