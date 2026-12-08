/**
 * Progressive multi-select enhancement (`<select multiple>`).
 *
 * Wraps any visible `<select multiple>` in a Screenshot-1-aligned pill trigger +
 * frosted checkbox listbox popover while keeping the underlying `<select multiple>`
 * options synchronized and firing native `change` events so existing FormData and
 * React/vanilla listeners continue working seamlessly.
 */

export function createMultiSelectEnhancer({ doc = globalThis.document } = {}) {
  const widgets = new Map();
  let activeWidget = null;
  let globalBound = false;

  function closeAll(except = null) {
    for (const widget of widgets.values()) {
      if (widget !== except && widget.open) {
        widget.setOpen(false);
      }
    }
    if (!except) activeWidget = null;
  }

  function onDocPointerDown(event) {
    if (!activeWidget) return;
    if (activeWidget.wrap.contains?.(event.target)) return;
    closeAll();
  }

  function onDocKeyDown(event) {
    if (event.key === 'Escape' && activeWidget) {
      event.stopPropagation?.();
      const trigger = activeWidget.trigger;
      closeAll();
      trigger?.focus?.({ preventScroll: true });
    }
  }

  function bindGlobal() {
    if (globalBound || !doc?.addEventListener) return;
    globalBound = true;
    doc.addEventListener('pointerdown', onDocPointerDown, true);
    doc.addEventListener('keydown', onDocKeyDown, true);
  }

  function syncWidget(widget) {
    const { select, chips, menu, trigger } = widget;
    const options = [...(select.options || [])];
    const selected = options.filter((opt) => opt.selected);
    trigger.disabled = Boolean(select.disabled);
    trigger.setAttribute('aria-disabled', select.disabled ? 'true' : 'false');

    chips.innerHTML = '';
    if (!selected.length) {
      const placeholder = doc.createElement('span');
      placeholder.className = 'rwb-ms-placeholder';
      placeholder.textContent = select.dataset?.placeholder || '选择多项…';
      chips.appendChild(placeholder);
    } else {
      for (const opt of selected) {
        const chip = doc.createElement('span');
        chip.className = 'rwb-ms-chip';

        const label = doc.createElement('span');
        label.textContent = opt.textContent || opt.label || opt.value;
        chip.appendChild(label);

        if (!select.disabled) {
          const removeBtn = doc.createElement('button');
          removeBtn.type = 'button';
          removeBtn.className = 'rwb-ms-chip-remove';
          removeBtn.setAttribute('aria-label', `移除 ${label.textContent}`);
          removeBtn.textContent = '×';
          removeBtn.addEventListener('click', (event) => {
            event.stopPropagation();
            opt.selected = false;
            syncWidget(widget);
            select.dispatchEvent(new Event('change', { bubbles: true }));
          });
          chip.appendChild(removeBtn);
        }
        chips.appendChild(chip);
      }
    }

    menu.innerHTML = '';
    if (!options.length) {
      const empty = doc.createElement('div');
      empty.className = 'rwb-ms-empty';
      empty.textContent = '暂无可选项';
      menu.appendChild(empty);
      return;
    }

    for (const opt of options) {
      const row = doc.createElement('button');
      row.type = 'button';
      row.className = `rwb-ms-option${opt.selected ? ' is-selected' : ''}`;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', opt.selected ? 'true' : 'false');
      row.disabled = Boolean(opt.disabled || select.disabled);

      const box = doc.createElement('span');
      box.className = 'rwb-ms-check';
      box.setAttribute('aria-hidden', 'true');

      const text = doc.createElement('span');
      text.className = 'rwb-ms-option-label';
      text.textContent = opt.textContent || opt.label || opt.value;

      row.appendChild(box);
      row.appendChild(text);
      row.addEventListener('click', (event) => {
        event.preventDefault();
        if (opt.disabled || select.disabled) return;
        opt.selected = !opt.selected;
        syncWidget(widget);
        select.dispatchEvent(new Event('change', { bubbles: true }));
      });
      menu.appendChild(row);
    }
  }

  function enhanceOne(select) {
    if (!select || !select.multiple || select.classList?.contains('rwb-sr-only') || select.dataset?.rwbMultiEnhanced === 'true') {
      const existing = widgets.get(select);
      if (existing) syncWidget(existing);
      return existing || null;
    }
    if (!select.parentNode) return null;

    bindGlobal();
    select.dataset.rwbMultiEnhanced = 'true';
    select.classList.add('rwb-ms-native');
    select.tabIndex = -1;
    select.setAttribute('aria-hidden', 'true');

    const wrap = doc.createElement('div');
    wrap.className = 'rwb-ms-dropdown';

    const trigger = doc.createElement('button');
    trigger.type = 'button';
    trigger.className = 'rwb-ms-trigger';
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    if (select.getAttribute('aria-label')) {
      trigger.setAttribute('aria-label', select.getAttribute('aria-label'));
    }

    const chips = doc.createElement('span');
    chips.className = 'rwb-ms-chips';

    const chevron = doc.createElement('span');
    chevron.className = 'rwb-ms-chevron';
    chevron.setAttribute('aria-hidden', 'true');

    trigger.appendChild(chips);
    trigger.appendChild(chevron);

    const menu = doc.createElement('div');
    menu.className = 'rwb-ms-menu';
    menu.setAttribute('role', 'listbox');
    menu.setAttribute('aria-multiselectable', 'true');
    menu.hidden = true;

    wrap.appendChild(trigger);
    wrap.appendChild(menu);
    select.after(wrap);

    const widget = {
      select,
      wrap,
      trigger,
      chips,
      menu,
      open: false,
      setOpen(next) {
        const flag = Boolean(next) && !select.disabled;
        widget.open = flag;
        wrap.classList.toggle('is-open', flag);
        trigger.setAttribute('aria-expanded', flag ? 'true' : 'false');
        menu.hidden = !flag;
        if (flag) {
          closeAll(widget);
          activeWidget = widget;
        } else if (activeWidget === widget) {
          activeWidget = null;
        }
      },
      onSelectChange() {
        syncWidget(widget);
      },
    };

    trigger.addEventListener('click', () => {
      if (select.disabled) return;
      widget.setOpen(!widget.open);
    });
    select.addEventListener('change', widget.onSelectChange);

    widgets.set(select, widget);
    syncWidget(widget);
    return widget;
  }

  function scan(root = doc) {
    if (!root || typeof root.querySelectorAll !== 'function') return 0;
    for (const [select, widget] of [...widgets.entries()]) {
      if (select.isConnected === false) {
        widget.wrap.remove?.();
        select.removeEventListener?.('change', widget.onSelectChange);
        if (activeWidget === widget) activeWidget = null;
        widgets.delete(select);
      }
    }
    let count = 0;
    for (const select of root.querySelectorAll('select[multiple]:not(.rwb-sr-only)')) {
      if (enhanceOne(select)) count += 1;
    }
    return count;
  }

  function dispose() {
    closeAll();
    if (globalBound && doc?.removeEventListener) {
      doc.removeEventListener('pointerdown', onDocPointerDown, true);
      doc.removeEventListener('keydown', onDocKeyDown, true);
      globalBound = false;
    }
    for (const [select, widget] of [...widgets.entries()]) {
      widget.wrap.remove?.();
      select.removeEventListener?.('change', widget.onSelectChange);
      select.classList?.remove?.('rwb-ms-native');
      select.removeAttribute?.('aria-hidden');
      delete select.dataset.rwbMultiEnhanced;
      widgets.delete(select);
    }
  }

  return { scan, enhanceOne, dispose, get size() { return widgets.size; } };
}
