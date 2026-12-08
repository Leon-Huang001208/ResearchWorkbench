/**
 * Non-intrusive frosted glass toast notification system.
 *
 * Uses top-layer `popover="manual"` when supported (with fixed-position fallback),
 * explicit keyboard-focusable dismiss controls, pause-on-hover/focus, focus
 * restoration on manual keyboard close, and `ariaNotify()` / `aria-live` announcements.
 */

const VALID_TONES = new Set(['info', 'success', 'warning', 'error']);

export function createToastController({
  doc = globalThis.document,
  win = globalThis.window,
  defaultDuration = 3200,
  maxVisible = 4,
  setTimer = globalThis.setTimeout?.bind(globalThis),
  clearTimer = globalThis.clearTimeout?.bind(globalThis),
} = {}) {
  let region = null;
  let liveRegion = null;
  let seq = 0;
  const active = new Map();

  function supportsManualPopover(node) {
    return Boolean(node && typeof node.showPopover === 'function' && typeof node.hidePopover === 'function');
  }

  function ensureRegion() {
    if (!doc?.body) return null;
    if (region && region.isConnected) return region;
    region = doc.createElement('div');
    region.className = 'rwb-toast-region';
    region.setAttribute('role', 'region');
    region.setAttribute('aria-label', '通知');
    if (typeof region.setAttribute === 'function' && supportsManualPopover(region)) {
      region.setAttribute('popover', 'manual');
    }
    doc.body.appendChild(region);

    liveRegion = doc.createElement('div');
    liveRegion.className = 'rwb-sr-only';
    liveRegion.setAttribute('aria-live', 'polite');
    liveRegion.setAttribute('aria-atomic', 'true');
    doc.body.appendChild(liveRegion);
    return region;
  }

  function syncPopoverVisibility() {
    if (!region) return;
    if (supportsManualPopover(region)) {
      try {
        if (active.size > 0) {
          if (!region.matches?.(':popover-open')) region.showPopover();
        } else if (region.matches?.(':popover-open')) {
          region.hidePopover();
        }
      } catch {
        /* Ignore top-layer transition races in synthetic/older hosts. */
      }
    }
    region.classList?.toggle?.('is-empty', active.size === 0);
  }

  function announce(message) {
    const text = String(message || '').trim();
    if (!text) return;
    if (typeof doc?.ariaNotify === 'function') {
      try {
        doc.ariaNotify(text);
        return;
      } catch {
        /* Fall back to live region below. */
      }
    }
    if (liveRegion) {
      liveRegion.textContent = '';
      liveRegion.textContent = text;
    }
  }

  function scheduleDismiss(entry) {
    if (!entry || entry.duration <= 0 || entry.paused) return;
    if (entry.timer !== null && clearTimer) {
      clearTimer(entry.timer);
      entry.timer = null;
    }
    if (setTimer) {
      entry.timer = setTimer(() => {
        entry.timer = null;
        if (entry.paused) return;
        dismiss(entry.id, { restoreFocus: false });
      }, entry.duration);
    }
  }

  function dismiss(id, { restoreFocus = false } = {}) {
    const entry = active.get(id);
    if (!entry) return false;
    active.delete(id);
    if (entry.timer !== null && clearTimer) {
      clearTimer(entry.timer);
      entry.timer = null;
    }
    const wasFocused = Boolean(doc?.activeElement && entry.el.contains?.(doc.activeElement));
    entry.el.remove?.();
    syncPopoverVisibility();

    if (restoreFocus && wasFocused) {
      const nextEntry = [...active.values()].at(-1);
      if (nextEntry?.closeBtn?.focus) {
        nextEntry.closeBtn.focus({ preventScroll: true });
      } else if (entry.previousFocus?.isConnected && typeof entry.previousFocus.focus === 'function') {
        entry.previousFocus.focus({ preventScroll: true });
      }
    }
    return true;
  }

  function show(rawMessage, { tone = 'info', duration, dedupeKey = '' } = {}) {
    const message = String(rawMessage || '').trim();
    if (!message) return null;
    const container = ensureRegion();
    if (!container) return null;

    const resolvedTone = VALID_TONES.has(tone) ? tone : 'info';
    const resolvedDuration =
      typeof duration === 'number'
        ? duration
        : resolvedTone === 'error' || resolvedTone === 'warning'
          ? 0
          : defaultDuration;

    if (dedupeKey) {
      for (const existing of active.values()) {
        if (existing.dedupeKey === dedupeKey && existing.message === message) {
          scheduleDismiss(existing);
          return existing.id;
        }
      }
    }

    while (active.size >= maxVisible) {
      const oldestId = active.keys().next().value;
      dismiss(oldestId, { restoreFocus: false });
    }

    const id = `rwb-toast-${++seq}`;
    const item = doc.createElement('div');
    item.className = 'rwb-toast';
    item.dataset.toastId = id;
    item.dataset.tone = resolvedTone;

    const dot = doc.createElement('span');
    dot.className = 'rwb-toast-dot';
    dot.setAttribute('aria-hidden', 'true');

    const body = doc.createElement('span');
    body.className = 'rwb-toast-message';
    body.textContent = message;

    const closeBtn = doc.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'rwb-toast-close';
    closeBtn.setAttribute('aria-label', '关闭通知');
    closeBtn.textContent = '×';

    item.appendChild(dot);
    item.appendChild(body);
    item.appendChild(closeBtn);

    const entry = {
      id,
      el: item,
      closeBtn,
      message,
      tone: resolvedTone,
      dedupeKey,
      duration: resolvedDuration,
      paused: false,
      timer: null,
      previousFocus: doc?.activeElement || null,
    };

    const pause = () => {
      entry.paused = true;
      if (entry.timer !== null && clearTimer) {
        clearTimer(entry.timer);
        entry.timer = null;
      }
    };
    const resume = () => {
      entry.paused = false;
      scheduleDismiss(entry);
    };

    item.addEventListener?.('mouseenter', pause);
    item.addEventListener?.('mouseleave', resume);
    item.addEventListener?.('focusin', pause);
    item.addEventListener?.('focusout', resume);
    closeBtn.addEventListener?.('click', () => dismiss(id, { restoreFocus: true }));

    active.set(id, entry);
    container.appendChild(item);
    syncPopoverVisibility();
    announce(message);
    scheduleDismiss(entry);

    // Trigger CSS entry transition on the next frame unless reduced motion is active.
    const reduced = Boolean(
      doc?.documentElement?.dataset?.motion === 'reduced' ||
        win?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches,
    );
    if (reduced || typeof win?.requestAnimationFrame !== 'function') {
      item.classList?.add?.('is-visible');
    } else {
      win.requestAnimationFrame(() => item.classList?.add?.('is-visible'));
    }

    return id;
  }

  function clear() {
    for (const id of [...active.keys()]) {
      dismiss(id, { restoreFocus: false });
    }
  }

  function dispose() {
    clear();
    region?.remove?.();
    liveRegion?.remove?.();
    region = null;
    liveRegion = null;
  }

  return {
    show,
    dismiss,
    clear,
    dispose,
    get size() {
      return active.size;
    },
    get items() {
      return [...active.values()].map(({ id, message, tone }) => ({ id, message, tone }));
    },
  };
}
