/**
 * Progressive search-box UX enhancement across all workspaces.
 *
 * Aligns every workspace search input with the glass focus-expansion standard:
 * - Tracks `.has-value` state so expanded search bars keep their width while filled
 * - Injects a sleek fade-in clear (`×`) button when none exists (React-safe native value setter)
 * - Escape key clears non-empty text first, then blurs cleanly when empty
 */

const SEARCH_WRAPPER_SELECTOR = [
  '.rwb-search-box',
  '.rwb-skills-search',
  '.rwb-toolbar-search',
  '.rwb-wl-subnav-search',
  '.rwb-hot-search-box',
  '.rwb-news-search',
  '.rwb-news-search-wrap',
  '.rwb-cal-search',
  '.rwb-history-search',
  '.intel-search',
  '.d-search-wrap',
  '.asset-subnav-search',
  '.asset-landing-search',
  '.market-search',
  '.connection-search',
  '.rwb-sp-ds-search',
  '.rwb-settings-modal-search',
  '.rwb-settings-sidebar-search',
  '.rwb-agent-perspective-search',
].join(', ');

const EXISTING_CLEAR_SELECTOR = 'button[aria-label*="清空"], button[aria-label*="清除"], .rwb-search-clear, .rwb-search-clear-btn, [data-search-clear], [data-gqs-clear]';

function setNativeInputValue(input, nextValue) {
  try {
    const proto = globalThis.HTMLInputElement?.prototype;
    const setter = proto ? Object.getOwnPropertyDescriptor(proto, 'value')?.set : null;
    if (setter) {
      setter.call(input, nextValue);
      return;
    }
  } catch {
    /* Fall back to direct assignment in synthetic DOM environments. */
  }
  input.value = nextValue;
}

export function createSearchBoxEnhancer({ doc = globalThis.document } = {}) {
  const bound = new Map();

  function syncState(entry) {
    const hasValue = String(entry.input.value || '').length > 0;
    entry.stateHost?.classList?.toggle?.('has-value', hasValue);
    if (entry.clearBtn) {
      entry.clearBtn.hidden = !hasValue;
      entry.clearBtn.disabled = Boolean(entry.input.disabled || entry.input.readOnly);
    }
  }

  function enhanceInput(input) {
    if (!input || input.disabled) return null;
    if (input.closest?.('.rwb-cmd-palette, #rwb-global-quick-search, [data-rwb-react-asset-search="true"]')) return null;
    const existing = bound.get(input);
    if (existing) {
      syncState(existing);
      return existing;
    }

    const matchedWrap = input.closest?.(SEARCH_WRAPPER_SELECTOR) || null;
    const wrap = matchedWrap && matchedWrap !== input && matchedWrap.tagName !== 'INPUT' ? matchedWrap : null;
    const stateHost = wrap || input;
    let clearBtn = null;
    if (wrap && !wrap.querySelector?.(EXISTING_CLEAR_SELECTOR)) {
      wrap.classList?.add?.('rwb-search-enhanced');
      clearBtn = doc.createElement('button');
      clearBtn.type = 'button';
      clearBtn.className = 'rwb-search-clear-btn';
      clearBtn.setAttribute('aria-label', '清空搜索');
      clearBtn.setAttribute('tabindex', '-1');
      clearBtn.textContent = '×';
      clearBtn.hidden = true;
      wrap.appendChild(clearBtn);
    }

    const entry = { input, wrap, stateHost, clearBtn };

    const clearAndNotify = () => {
      if (input.disabled || input.readOnly) return;
      setNativeInputValue(input, '');
      syncState(entry);
      input.dispatchEvent?.(new Event('input', { bubbles: true }));
      input.dispatchEvent?.(new Event('change', { bubbles: true }));
      input.focus?.({ preventScroll: true });
    };

    entry.onInput = () => syncState(entry);
    entry.onKeyDown = (event) => {
      if (event.key !== 'Escape') return;
      if (String(input.value || '').length > 0) {
        event.preventDefault?.();
        event.stopPropagation?.();
        clearAndNotify();
      } else {
        input.blur?.();
      }
    };
    entry.onClearClick = (event) => {
      event.preventDefault?.();
      event.stopPropagation?.();
      clearAndNotify();
    };

    input.addEventListener?.('input', entry.onInput);
    input.addEventListener?.('change', entry.onInput);
    input.addEventListener?.('keydown', entry.onKeyDown);
    clearBtn?.addEventListener?.('click', entry.onClearClick);

    bound.set(input, entry);
    syncState(entry);
    return entry;
  }

  function scan(root = doc) {
    if (!root || typeof root.querySelectorAll !== 'function') return 0;
    for (const [input, entry] of [...bound.entries()]) {
      if (input.isConnected === false) {
        input.removeEventListener?.('input', entry.onInput);
        input.removeEventListener?.('change', entry.onInput);
        input.removeEventListener?.('keydown', entry.onKeyDown);
        entry.clearBtn?.removeEventListener?.('click', entry.onClearClick);
        entry.clearBtn?.remove?.();
        bound.delete(input);
      }
    }
    const candidates = new Set();
    for (const node of root.querySelectorAll(SEARCH_WRAPPER_SELECTOR)) {
      if (node.tagName === 'INPUT') {
        candidates.add(node);
      } else {
        const inp = node.querySelector?.('input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"])');
        if (inp) candidates.add(inp);
      }
    }
    for (const inp of root.querySelectorAll('input[type="search"]')) {
      candidates.add(inp);
    }
    let count = 0;
    for (const inp of candidates) {
      if (enhanceInput(inp)) count += 1;
    }
    return count;
  }

  function dispose() {
    for (const [input, entry] of [...bound.entries()]) {
      input.removeEventListener?.('input', entry.onInput);
      input.removeEventListener?.('change', entry.onInput);
      input.removeEventListener?.('keydown', entry.onKeyDown);
      entry.clearBtn?.removeEventListener?.('click', entry.onClearClick);
      entry.clearBtn?.remove?.();
      entry.stateHost?.classList?.remove?.('has-value');
      entry.wrap?.classList?.remove?.('rwb-search-enhanced');
      bound.delete(input);
    }
  }

  return { scan, enhanceInput, dispose, get size() { return bound.size; } };
}
