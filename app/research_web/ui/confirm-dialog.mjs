/**
 * Unified frosted-glass <dialog> confirmation modal replacing blocking native
 * window.confirm() calls across Research Web.
 *
 * Features:
 * - Native top-layer <dialog role="alertdialog" aria-modal="true"> with showModal()
 * - Automatic destructive tone detection (danger button + safer Cancel focus)
 * - Keyboard Escape & backdrop click dismissal with focus restoration
 * - Serialized queue so overlapping confirmations never clobber each other
 */

const DANGER_RE = /移除|清除|删除|停用|停止|重置|撤销/;

export function createConfirmDialog({ doc = globalThis.document } = {}) {
  let dialog = null;
  let titleEl = null;
  let bodyEl = null;
  let cancelBtn = null;
  let confirmBtn = null;
  let activeResolve = null;
  let previousFocus = null;
  let queue = Promise.resolve();

  function finish(result) {
    const resolve = activeResolve;
    activeResolve = null;
    if (dialog) {
      if (typeof dialog.close === 'function' && dialog.open) {
        try { dialog.close(result ? 'confirm' : 'cancel'); } catch { /* ignore */ }
      } else {
        dialog.open = false;
      }
      dialog.removeAttribute('data-tone');
    }
    const target = previousFocus;
    previousFocus = null;
    if (target?.isConnected && typeof target.focus === 'function') {
      try { target.focus({ preventScroll: true }); } catch { /* ignore */ }
    }
    if (resolve) resolve(Boolean(result));
  }

  function ensureDialog() {
    if (!doc?.body) return null;
    if (dialog && dialog.isConnected) return dialog;

    dialog = doc.createElement('dialog');
    dialog.className = 'rwb-confirm-dialog';
    dialog.setAttribute('role', 'alertdialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'rwb-confirm-title');
    dialog.setAttribute('aria-describedby', 'rwb-confirm-message');

    const header = doc.createElement('header');
    header.className = 'rwb-confirm-head';
    titleEl = doc.createElement('h2');
    titleEl.id = 'rwb-confirm-title';
    titleEl.className = 'rwb-confirm-title';
    header.appendChild(titleEl);

    bodyEl = doc.createElement('p');
    bodyEl.id = 'rwb-confirm-message';
    bodyEl.className = 'rwb-confirm-message';

    const footer = doc.createElement('footer');
    footer.className = 'rwb-confirm-actions';

    cancelBtn = doc.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.className = 'button rwb-confirm-cancel';
    cancelBtn.textContent = '取消';

    confirmBtn = doc.createElement('button');
    confirmBtn.type = 'button';
    confirmBtn.className = 'button primary rwb-confirm-ok';
    confirmBtn.textContent = '确认';

    footer.appendChild(cancelBtn);
    footer.appendChild(confirmBtn);
    dialog.appendChild(header);
    dialog.appendChild(bodyEl);
    dialog.appendChild(footer);

    cancelBtn.addEventListener('click', () => finish(false));
    confirmBtn.addEventListener('click', () => finish(true));
    dialog.addEventListener('cancel', (event) => {
      event.preventDefault?.();
      event.stopPropagation?.();
      finish(false);
    });
    dialog.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        event.preventDefault?.();
        event.stopPropagation?.();
        finish(false);
      }
    });
    dialog.addEventListener('click', (event) => {
      if (event.target === dialog) finish(false);
    });

    doc.body.appendChild(dialog);
    return dialog;
  }

  function openSingle(rawMessage, options = {}) {
    const message = String(rawMessage || '').trim();
    const node = ensureDialog();
    if (!node) {
      return Promise.resolve(Boolean(globalThis.confirm?.(message)));
    }
    const inferredDanger = DANGER_RE.test(message);
    const tone = options.tone || (inferredDanger ? 'danger' : 'default');
    const title = options.title || (tone === 'danger' ? '请确认操作' : '确认继续');
    const confirmText = options.confirmText || (tone === 'danger' ? '确认执行' : '确认');
    const cancelText = options.cancelText || '取消';

    previousFocus = doc?.activeElement || null;
    titleEl.textContent = title;
    bodyEl.textContent = message;
    cancelBtn.textContent = cancelText;
    confirmBtn.textContent = confirmText;
    confirmBtn.className = `button ${tone === 'danger' ? 'danger' : 'primary'} rwb-confirm-ok`;
    node.dataset.tone = tone;

    return new Promise((resolve) => {
      activeResolve = resolve;
      if (typeof node.showModal === 'function') {
        try {
          if (!node.open) node.showModal();
        } catch {
          node.open = true;
        }
      } else {
        node.open = true;
      }
      // For destructive actions, focus Cancel by default to prevent accidental Enter.
      const focusTarget = tone === 'danger' ? cancelBtn : confirmBtn;
      focusTarget?.focus?.({ preventScroll: true });
    });
  }

  function confirm(message, options = {}) {
    const next = queue.then(() => openSingle(message, options));
    queue = next.catch(() => false);
    return next;
  }

  function dispose() {
    if (activeResolve) finish(false);
    dialog?.remove?.();
    dialog = null;
    titleEl = null;
    bodyEl = null;
    cancelBtn = null;
    confirmBtn = null;
  }

  return {
    confirm,
    dispose,
    get isOpen() {
      return Boolean(dialog?.open);
    },
  };
}
