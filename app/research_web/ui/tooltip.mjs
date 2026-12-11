/**
 * Unified lightweight frosted-glass tooltip replacing delayed OS native `title` hints.
 *
 * Satisfies WCAG 1.4.13 (dismissible via Escape, hoverable over tooltip body,
 * persistent while hovered/focused), uses top-layer `popover="manual"` when
 * supported with fixed-position fallback, and avoids double-rendering with
 * custom dock tooltips (`.rwb-dock-module-btn`).
 */

const TARGET_SELECTOR = 'button, a, select, input, summary, [role="button"], [tabindex], [data-tooltip]';
const EXCLUDED_SELECTOR = '.rwb-dock-module-btn, [data-native-tooltip="true"]';

export function createTooltipController({
  doc = globalThis.document,
  win = globalThis.window,
  showDelay = 160,
  hideDelay = 110,
  setTimer = globalThis.setTimeout?.bind(globalThis),
  clearTimer = globalThis.clearTimeout?.bind(globalThis),
} = {}) {
  let bubble = null;
  let activeTrigger = null;
  let pendingTrigger = null;
  let activeDescribedByAdded = false;
  let showTimer = null;
  let hideTimer = null;
  let hoveringBubble = false;
  let mounted = false;
  let lastPointerDownAt = 0;
  let suppressOrigin = null;

  function supportsManualPopover(node) {
    return Boolean(node && typeof node.showPopover === 'function' && typeof node.hidePopover === 'function');
  }

  function ensureBubble() {
    if (!doc?.body) return null;
    if (bubble && bubble.isConnected) return bubble;
    bubble = doc.createElement('div');
    bubble.id = 'rwb-unified-tooltip';
    bubble.className = 'rwb-tooltip';
    bubble.setAttribute('role', 'tooltip');
    bubble.hidden = true;
    if (supportsManualPopover(bubble)) {
      bubble.setAttribute('popover', 'manual');
    }
    bubble.addEventListener('mouseenter', () => {
      hoveringBubble = true;
      cancelHide();
    });
    bubble.addEventListener('mouseleave', () => {
      hoveringBubble = false;
      scheduleHide();
    });
    doc.body.appendChild(bubble);
    return bubble;
  }

  function cancelShow() {
    if (showTimer !== null && clearTimer) {
      clearTimer(showTimer);
      showTimer = null;
    }
  }

  function cancelHide() {
    if (hideTimer !== null && clearTimer) {
      clearTimer(hideTimer);
      hideTimer = null;
    }
  }

  function restoreTitle(el) {
    if (!el || !el.dataset?.rwbSavedTitle) return;
    if (!el.getAttribute('title')) {
      el.setAttribute('title', el.dataset.rwbSavedTitle);
    }
    delete el.dataset.rwbSavedTitle;
  }

  function releaseTrigger(el) {
    if (!el) return;
    if (activeDescribedByAdded && el.getAttribute('aria-describedby') === 'rwb-unified-tooltip') {
      el.removeAttribute('aria-describedby');
    }
    activeDescribedByAdded = false;
    restoreTitle(el);
  }

  function readTooltipText(el) {
    if (!el) return '';
    const explicit = el.dataset?.tooltip?.trim();
    if (explicit) return explicit;
    const saved = el.dataset?.rwbSavedTitle?.trim();
    if (saved) return saved;
    const native = el.getAttribute?.('title')?.trim();
    return native || '';
  }

  function findTrigger(node) {
    if (!node || typeof node.closest !== 'function') return null;
    const candidate = node.closest('[data-tooltip], [title], [data-rwb-saved-title]');
    if (!candidate) return null;
    if (candidate.matches?.(EXCLUDED_SELECTOR) || candidate.closest?.(EXCLUDED_SELECTOR)) return null;
    if (!candidate.matches?.(TARGET_SELECTOR)) return null;
    const text = readTooltipText(candidate);
    if (!text) return null;
    return candidate;
  }

  function positionBubble(trigger, node) {
    const rect = trigger.getBoundingClientRect?.();
    if (!rect || (rect.width === 0 && rect.height === 0)) return false;
    const vw = win?.innerWidth || 1280;
    const vh = win?.innerHeight || 800;
    const gap = 8;
    const pad = 8;
    const bRect = node.getBoundingClientRect?.() || { width: 160, height: 30 };

    let top = rect.top - bRect.height - gap;
    let placement = 'top';
    if (top < pad) {
      top = rect.bottom + gap;
      placement = 'bottom';
    }
    if (top + bRect.height > vh - pad) {
      top = Math.max(pad, vh - bRect.height - pad);
    }

    let left = rect.left + rect.width / 2 - bRect.width / 2;
    left = Math.max(pad, Math.min(vw - bRect.width - pad, left));

    node.dataset.placement = placement;
    node.style.top = `${Math.round(top)}px`;
    node.style.left = `${Math.round(left)}px`;
    return true;
  }

  function showNow(trigger) {
    cancelShow();
    cancelHide();
    pendingTrigger = null;
    if (!trigger || trigger.isConnected === false) {
      hideNow();
      return;
    }
    const text = readTooltipText(trigger);
    if (!text) {
      hideNow();
      return;
    }
    const node = ensureBubble();
    if (!node) return;

    if (activeTrigger && activeTrigger !== trigger) {
      releaseTrigger(activeTrigger);
    }
    activeTrigger = trigger;

    // Suppress delayed OS native tooltip while our unified tooltip owns the hover/focus.
    const nativeTitle = trigger.getAttribute?.('title');
    if (nativeTitle) {
      trigger.dataset.rwbSavedTitle = nativeTitle;
      trigger.removeAttribute('title');
    }

    if (!trigger.getAttribute?.('aria-describedby')) {
      const accessibleName = (trigger.getAttribute?.('aria-label') || trigger.textContent || '').trim();
      if (accessibleName !== text) {
        trigger.setAttribute?.('aria-describedby', node.id);
        activeDescribedByAdded = true;
      }
    }

    node.textContent = text;
    node.hidden = false;
    if (supportsManualPopover(node)) {
      try {
        if (!node.matches?.(':popover-open')) node.showPopover();
      } catch {
        /* Fallback to fixed layout below. */
      }
    }
    if (positionBubble(trigger, node) === false) {
      hideNow();
      return;
    }
    node.classList?.add?.('is-open');
  }

  function hideNow() {
    cancelShow();
    cancelHide();
    hoveringBubble = false;
    if (pendingTrigger && pendingTrigger !== activeTrigger) {
      restoreTitle(pendingTrigger);
    }
    pendingTrigger = null;
    if (activeTrigger) {
      releaseTrigger(activeTrigger);
      activeTrigger = null;
    }
    if (!bubble) return;
    bubble.classList?.remove?.('is-open');
    if (supportsManualPopover(bubble)) {
      try {
        if (bubble.matches?.(':popover-open')) bubble.hidePopover();
      } catch {
        /* Ignore already-closed popover. */
      }
    }
    bubble.hidden = true;
  }

  function scheduleShow(trigger, immediate = false) {
    cancelHide();
    cancelShow();
    if (pendingTrigger && pendingTrigger !== trigger && pendingTrigger !== activeTrigger) {
      restoreTitle(pendingTrigger);
    }
    pendingTrigger = trigger;
    const delay = immediate || activeTrigger ? 0 : showDelay;
    if (delay <= 0 || !setTimer) {
      showNow(trigger);
    } else {
      showTimer = setTimer(() => {
        showTimer = null;
        showNow(trigger);
      }, delay);
    }
  }

  function scheduleHide() {
    cancelShow();
    cancelHide();
    if (!setTimer) {
      if (!hoveringBubble) hideNow();
      return;
    }
    hideTimer = setTimer(() => {
      hideTimer = null;
      if (!hoveringBubble) hideNow();
    }, hideDelay);
  }

  function onPointerMove(event) {
    if (!suppressOrigin) return;
    const dx = (event?.clientX ?? suppressOrigin.x) - suppressOrigin.x;
    const dy = (event?.clientY ?? suppressOrigin.y) - suppressOrigin.y;
    if (Math.hypot(dx, dy) > 5) {
      suppressOrigin = null;
    }
  }

  function onPointerOver(event) {
    if (activeTrigger && activeTrigger.isConnected === false) {
      hideNow();
    }
    if (suppressOrigin && Number.isFinite(event?.clientX) && Number.isFinite(event?.clientY)) {
      const dx = event.clientX - suppressOrigin.x;
      const dy = event.clientY - suppressOrigin.y;
      if (Math.hypot(dx, dy) <= 5) return;
      suppressOrigin = null;
    }
    const trigger = findTrigger(event.target);
    if (!trigger) return;
    // Immediately suppress native title on enter so browser never flashes a duplicate bubble.
    const nativeTitle = trigger.getAttribute?.('title');
    if (nativeTitle) {
      trigger.dataset.rwbSavedTitle = nativeTitle;
      trigger.removeAttribute('title');
    }
    if (trigger === activeTrigger && bubble && !bubble.hidden) {
      cancelHide();
      return;
    }
    scheduleShow(trigger, false);
  }

  function onPointerOut(event) {
    if (activeTrigger && activeTrigger.isConnected === false) {
      hideNow();
      return;
    }
    if (!activeTrigger && !pendingTrigger) return;
    const fromTrigger = event.target?.closest?.('[data-rwb-saved-title], [data-tooltip], [title]');
    if (!fromTrigger) return;
    if (fromTrigger.contains?.(event.relatedTarget)) return;
    if (bubble && (event.relatedTarget === bubble || bubble.contains?.(event.relatedTarget))) return;
    if (fromTrigger === pendingTrigger && fromTrigger !== activeTrigger) {
      cancelShow();
      restoreTitle(fromTrigger);
      pendingTrigger = null;
      return;
    }
    if (fromTrigger !== activeTrigger) {
      restoreTitle(fromTrigger);
      return;
    }
    scheduleHide();
  }

  function onFocusIn(event) {
    if (Date.now() - lastPointerDownAt < 500) return;
    const trigger = findTrigger(event.target);
    if (!trigger) return;
    // In real browsers, only show focus tooltips for keyboard (:focus-visible) focus.
    if (win?.navigator?.userAgent && typeof trigger.matches === 'function') {
      try {
        if (!trigger.matches(':focus-visible')) return;
      } catch {
        /* Ignore unsupported selector in lightweight DOMs. */
      }
    }
    scheduleShow(trigger, true);
  }

  function onFocusOut(event) {
    if (activeTrigger && (activeTrigger.isConnected === false || activeTrigger.contains?.(event.target))) {
      hideNow();
    }
  }

  function onKeyDown(event) {
    if (event.key === 'Escape' && (activeTrigger || pendingTrigger)) {
      hideNow();
    }
  }

  function onPointerDown(event) {
    lastPointerDownAt = Date.now();
    if (Number.isFinite(event?.clientX) && Number.isFinite(event?.clientY)) {
      suppressOrigin = { x: event.clientX, y: event.clientY };
    }
    if (activeTrigger || pendingTrigger) hideNow();
  }

  function onDismissEvent() {
    if (activeTrigger || pendingTrigger) hideNow();
  }

  function mount() {
    if (mounted || !doc?.addEventListener) return;
    mounted = true;
    doc.addEventListener('pointermove', onPointerMove, true);
    doc.addEventListener('pointerover', onPointerOver, true);
    doc.addEventListener('pointerout', onPointerOut, true);
    doc.addEventListener('focusin', onFocusIn, true);
    doc.addEventListener('focusout', onFocusOut, true);
    doc.addEventListener('keydown', onKeyDown, true);
    doc.addEventListener('pointerdown', onPointerDown, true);
    doc.addEventListener('click', onDismissEvent, true);
    win?.addEventListener?.('scroll', onDismissEvent, true);
    win?.addEventListener?.('resize', onDismissEvent);
    win?.addEventListener?.('hashchange', onDismissEvent);
    win?.addEventListener?.('popstate', onDismissEvent);
    win?.addEventListener?.('blur', onDismissEvent);
  }

  function dispose() {
    hideNow();
    suppressOrigin = null;
    if (mounted && doc?.removeEventListener) {
      doc.removeEventListener('pointermove', onPointerMove, true);
      doc.removeEventListener('pointerover', onPointerOver, true);
      doc.removeEventListener('pointerout', onPointerOut, true);
      doc.removeEventListener('focusin', onFocusIn, true);
      doc.removeEventListener('focusout', onFocusOut, true);
      doc.removeEventListener('keydown', onKeyDown, true);
      doc.removeEventListener('pointerdown', onPointerDown, true);
      doc.removeEventListener('click', onDismissEvent, true);
      win?.removeEventListener?.('scroll', onDismissEvent, true);
      win?.removeEventListener?.('resize', onDismissEvent);
      win?.removeEventListener?.('hashchange', onDismissEvent);
      win?.removeEventListener?.('popstate', onDismissEvent);
      win?.removeEventListener?.('blur', onDismissEvent);
      mounted = false;
    }
    bubble?.remove?.();
    bubble = null;
  }

  return {
    mount,
    dispose,
    showNow,
    hideNow,
    get activeTrigger() {
      return activeTrigger;
    },
  };
}
