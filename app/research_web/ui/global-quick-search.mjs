/**
 * Persistent bottom-right Wind-style quick stock search dock ("键盘精灵").
 * Mounted once on document.body so it remains available across every route
 * without losing input focus during React shell re-renders.
 */

import { safeLog } from './core.mjs';

const VALID_STOCK_RE = /^\d{6}\.(SH|SZ|BJ)$/;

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

export function mountGlobalQuickSearch({
  api,
  onSelect,
  doc = globalThis.document,
  win = globalThis.window,
  debounceMs = 120,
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
  host.className = 'rwb-global-quick-search';
  host.setAttribute('role', 'search');
  host.setAttribute('aria-label', '全局个股快捷搜索');
  host.innerHTML = `
    <div class="rwb-gqs-popup" role="listbox" aria-label="快捷搜索候选" hidden></div>
    <div class="rwb-gqs-bar">
      <svg class="rwb-gqs-icon" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <circle cx="7" cy="7" r="4.75" stroke="currentColor" stroke-width="1.5"/>
        <path d="M10.75 10.75L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
      </svg>
      <input
        type="text"
        class="rwb-gqs-input"
        placeholder="快捷搜索 代码 / 简称 / 简拼"
        aria-label="快捷搜索代码、名称或简拼"
        autocomplete="off"
        spellcheck="false"
        maxlength="80"
      />
      <kbd class="rwb-gqs-kbd" title="按 / 快速聚焦">/</kbd>
    </div>
  `;
  doc.body.appendChild(host);

  const input = host.querySelector('.rwb-gqs-input');
  const popup = host.querySelector('.rwb-gqs-popup');

  let items = [];
  let activeIdx = 0;
  let open = false;
  let timer = null;
  let reqId = 0;
  let abort = null;
  let disposed = false;

  const closePopup = () => {
    open = false;
    popup.hidden = true;
    popup.innerHTML = '';
  };

  const renderPopup = (emptyText = '') => {
    if (!open || !input.value.trim()) {
      closePopup();
      return;
    }
    if (!items.length) {
      popup.innerHTML = `<div class="rwb-gqs-empty">${escapeHtml(emptyText || '未找到匹配标的')}</div>`;
      popup.hidden = false;
      return;
    }
    popup.innerHTML = items
      .map(
        (item, idx) =>
          `<button type="button" role="option" class="rwb-gqs-item${idx === activeIdx ? ' is-active' : ''}" data-gqs-idx="${idx}" aria-selected="${idx === activeIdx}"><span class="rwb-gqs-name">${escapeHtml(item.name)}</span><span class="rwb-gqs-code">${escapeHtml(item.asset)}</span><span class="rwb-gqs-ex">${escapeHtml(item.exchange || '')}</span></button>`,
      )
      .join('');
    popup.hidden = false;
  };

  const queryNow = async (raw) => {
    const q = String(raw || '').normalize('NFKC').trim();
    if (!q || disposed) {
      items = [];
      closePopup();
      return [];
    }
    const id = ++reqId;
    abort?.abort();
    abort = new AbortController();
    const signal = abort.signal;
    try {
      const data = await api.searchAssets(q, { limit: 8, signal });
      if (disposed || id !== reqId) return [];
      const next = (Array.isArray(data?.items) ? data.items : [])
        .filter((item) => item && item.asset_type === 'stock' && VALID_STOCK_RE.test(item.asset) && item.name)
        .slice(0, 8)
        .map((item) => ({
          asset: item.asset,
          name: String(item.name).trim(),
          exchange: item.exchange || item.asset.split('.')[1] || '',
        }));
      items = next;
      activeIdx = 0;
      open = true;
      renderPopup(data?.status === 'loading' ? '正在加载证券目录…' : '未找到匹配标的');
      return next;
    } catch (err) {
      if (disposed || id !== reqId || err?.name === 'AbortError') return [];
      safeLog('global_quick_search_failed', { status: err?.code || 'request_failed' });
      items = [];
      open = true;
      renderPopup('搜索暂时不可用');
      return [];
    }
  };

  const commitItem = (item) => {
    if (!item?.asset) return;
    input.value = '';
    items = [];
    closePopup();
    input.blur();
    onSelect?.(item);
  };

  const onInput = () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) {
      abort?.abort();
      items = [];
      closePopup();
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
    host.classList.add('is-focused');
    if (input.value.trim() && items.length) {
      open = true;
      renderPopup();
    }
  };

  const onBlur = () => {
    host.classList.remove('is-focused');
    setTimeout(() => {
      if (!disposed) closePopup();
    }, 120);
  };

  const onPopupMouseDown = (e) => {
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
  input.addEventListener('blur', onBlur);
  popup.addEventListener('mousedown', onPopupMouseDown);
  popup.addEventListener('mouseover', onPopupMouseOver);
  win?.addEventListener?.('keydown', onGlobalKeyDown);

  return {
    focus() {
      input.focus();
    },
    dispose() {
      disposed = true;
      clearTimeout(timer);
      abort?.abort();
      input.removeEventListener('input', onInput);
      input.removeEventListener('keydown', onKeyDown);
      input.removeEventListener('focus', onFocus);
      input.removeEventListener('blur', onBlur);
      popup.removeEventListener('mousedown', onPopupMouseDown);
      popup.removeEventListener('mouseover', onPopupMouseOver);
      win?.removeEventListener?.('keydown', onGlobalKeyDown);
      host.remove();
    },
  };
}
