import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { ComponentPropsWithoutRef, KeyboardEvent, ReactNode } from 'react';
import { ShellIcon } from './icons';

export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';
export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ControlSize = 'sm' | 'md' | 'lg';
export type SurfaceElevation = 'base' | 'raised' | 'overlay';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

function joinClasses(...parts: (string | undefined | false)[]) {
  return parts.filter(Boolean).join(' ');
}

export function GlassSurface({
  children,
  solid,
  elevation = 'base',
  interactive,
  className,
  ...props
}: ComponentPropsWithoutRef<'div'> & {
  solid?: boolean;
  elevation?: SurfaceElevation;
  interactive?: boolean;
}) {
  return (
    <div
      {...props}
      className={joinClasses('rwb-shell-surface', className)}
      data-solid={solid || undefined}
      data-elevation={elevation}
      data-interactive={interactive || undefined}
    >
      {children}
    </div>
  );
}

export function GlassCard({
  title,
  subtitle,
  actions,
  footer,
  glass,
  elevated,
  compact,
  children,
  className,
  ...props
}: Omit<ComponentPropsWithoutRef<'section'>, 'title'> & {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  footer?: ReactNode;
  glass?: boolean;
  elevated?: boolean;
  compact?: boolean;
  children: ReactNode;
}) {
  const heading = useId();
  return (
    <section
      {...props}
      className={joinClasses('rwb-card', className)}
      aria-labelledby={heading}
      data-glass={glass || undefined}
      data-elevated={elevated || undefined}
      data-compact={compact || undefined}
    >
      <header>
        <div className="rwb-card-title">
          <h2 id={heading}>{title}</h2>
          {subtitle ? <p className="rwb-card-subtitle">{subtitle}</p> : null}
        </div>
        {actions ? <div className="rwb-card-actions">{actions}</div> : null}
      </header>
      {children}
      {footer ? <footer className="rwb-card-footer">{footer}</footer> : null}
    </section>
  );
}

export function Button({
  variant = 'secondary',
  size = 'md',
  pending,
  pressed,
  disabled,
  type = 'button',
  className,
  children,
  ...props
}: ComponentPropsWithoutRef<'button'> & {
  variant?: ButtonVariant;
  size?: ControlSize;
  pending?: boolean;
  pressed?: boolean;
}) {
  return (
    <button
      {...props}
      className={joinClasses('rwb-button', className)}
      type={type}
      data-variant={variant}
      data-size={size}
      disabled={disabled || pending}
      aria-busy={pending || undefined}
      aria-pressed={pressed}
    >
      {children}
    </button>
  );
}

export function Badge({
  tone = 'neutral',
  size = 'md',
  className,
  children,
  ...props
}: ComponentPropsWithoutRef<'span'> & {
  tone?: Tone;
  size?: 'sm' | 'md';
  children: ReactNode;
}) {
  return (
    <span
      {...props}
      className={joinClasses('rwb-badge', className)}
      data-tone={tone}
      data-size={size}
    >
      {children}
    </span>
  );
}

export function Field({
  id: suppliedId,
  label,
  description,
  error,
  required,
  className,
  children,
}: {
  id?: string;
  label: string;
  description?: string;
  error?: string;
  required?: boolean;
  className?: string;
  children: (attributes: {
    id: string;
    'aria-describedby'?: string;
    'aria-invalid'?: true;
    'aria-required'?: true;
  }) => ReactNode;
}) {
  const generatedId = useId();
  const id = suppliedId || generatedId;
  const descId = description ? `${id}-description` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [descId, errorId].filter(Boolean).join(' ') || undefined;
  return (
    <div className={joinClasses('rwb-field', className)} data-invalid={error ? true : undefined}>
      <label htmlFor={id}>
        {label}
        {required ? <span className="rwb-field-required" aria-hidden="true"> *</span> : null}
      </label>
      {children({
        id,
        'aria-describedby': describedBy,
        'aria-invalid': error ? true : undefined,
        'aria-required': required ? true : undefined,
      })}
      {description ? (
        <small id={descId} className="rwb-field-description">
          {description}
        </small>
      ) : null}
      {error ? (
        <small id={errorId} className="rwb-field-error" data-tone="danger" role="alert">
          {error}
        </small>
      ) : null}
    </div>
  );
}

export function SecretInput({
  disabled,
  invalid,
  showLabel = '显示密钥',
  hideLabel = '隐藏密钥',
  autoComplete = 'off',
  spellCheck = false,
  className,
  ...props
}: Omit<ComponentPropsWithoutRef<'input'>, 'type'> & {
  invalid?: boolean;
  showLabel?: string;
  hideLabel?: string;
}) {
  const [visible, setVisible] = useState(false);
  const label = visible ? hideLabel : showLabel;
  return (
    <div className="rwb-secret-input">
      <input
        {...props}
        className={joinClasses('rwb-secret-field', className)}
        type={visible ? 'text' : 'password'}
        disabled={disabled}
        autoComplete={autoComplete}
        spellCheck={spellCheck}
        aria-invalid={invalid || props['aria-invalid']}
      />
      <Button
        variant="ghost"
        size="sm"
        disabled={disabled}
        pressed={visible}
        aria-label={label}
        onClick={() => setVisible(current => !current)}
      >
        {label}
      </Button>
    </div>
  );
}

export function Select({
  className,
  invalid,
  ...props
}: ComponentPropsWithoutRef<'select'> & { invalid?: boolean }) {
  return (
    <select
      {...props}
      className={joinClasses('rwb-select', className)}
      aria-invalid={invalid || props['aria-invalid']}
    />
  );
}

export function ToggleSwitch({
  label,
  description,
  checked,
  defaultChecked,
  disabled,
  className,
  onChange,
  onKeyDown,
  ...props
}: Omit<ComponentPropsWithoutRef<'input'>, 'type'> & {
  label: string;
  description?: string;
}) {
  const [uncontrolledChecked, setUncontrolledChecked] = useState(Boolean(defaultChecked));
  const isControlled = checked !== undefined;
  const resolvedChecked = isControlled ? Boolean(checked) : uncontrolledChecked;

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    onKeyDown?.(event);
    if (event.defaultPrevented || disabled) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      event.currentTarget.click();
    }
  };

  return (
    <label className={joinClasses('rwb-toggle', className)} data-disabled={disabled || undefined}>
      <span className="rwb-toggle-control">
        <input
          {...props}
          type="checkbox"
          role="switch"
          checked={isControlled ? resolvedChecked : undefined}
          defaultChecked={isControlled ? undefined : defaultChecked}
          disabled={disabled}
          aria-checked={resolvedChecked}
          onKeyDown={handleKeyDown}
          onChange={event => {
            if (!isControlled) setUncontrolledChecked(event.currentTarget.checked);
            onChange?.(event);
          }}
        />
        <span className="rwb-toggle-track" aria-hidden="true">
          <span className="rwb-toggle-thumb" />
        </span>
      </span>
      <span className="rwb-toggle-copy">
        <span className="rwb-toggle-label">{label}</span>
        {description ? <small className="rwb-toggle-description">{description}</small> : null}
      </span>
    </label>
  );
}

export function SegmentedControl({
  label,
  options,
  value,
  onChange,
  disabled,
  size = 'md',
  className,
}: {
  label: string;
  options: readonly { value: string; label: string; disabled?: boolean }[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  size?: 'sm' | 'md';
  className?: string;
}) {
  const name = useId();
  const inputs = useRef<(HTMLInputElement | null)[]>([]);

  const nextEnabledIndex = (start: number, step: 1 | -1) => {
    if (!options.length) return -1;
    for (let offset = 1; offset <= options.length; offset += 1) {
      const candidate = (start + step * offset + options.length) % options.length;
      if (!options[candidate]?.disabled) return candidate;
    }
    return -1;
  };

  const firstEnabledIndex = () => options.findIndex(option => !option.disabled);
  const lastEnabledIndex = () => {
    for (let i = options.length - 1; i >= 0; i -= 1) {
      if (!options[i]?.disabled) return i;
    }
    return -1;
  };

  return (
    <fieldset
      className={joinClasses('rwb-segments', className)}
      disabled={disabled}
      data-size={size}
    >
      <legend>{label}</legend>
      <div role="radiogroup" aria-label={label}>
        {options.map((option, index) => {
          const isOptionDisabled = Boolean(disabled || option.disabled);
          return (
            <label key={option.value} data-disabled={isOptionDisabled || undefined}>
              <input
                ref={node => {
                  inputs.current[index] = node;
                }}
                type="radio"
                name={name}
                value={option.value}
                checked={option.value === value}
                disabled={isOptionDisabled}
                onChange={() => {
                  if (!isOptionDisabled) onChange(option.value);
                }}
                onKeyDown={event => {
                  if (disabled) return;
                  let next = -1;
                  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
                    next = nextEnabledIndex(index, 1);
                  } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
                    next = nextEnabledIndex(index, -1);
                  } else if (event.key === 'Home') {
                    next = firstEnabledIndex();
                  } else if (event.key === 'End') {
                    next = lastEnabledIndex();
                  }
                  if (next < 0) return;
                  event.preventDefault();
                  inputs.current[next]?.focus();
                  if (options[next].value !== value) onChange(options[next].value);
                }}
              />
              <span>{option.label}</span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

export function Tabs({
  label,
  items,
  value,
  onChange,
  orientation = 'horizontal',
  className,
}: {
  label: string;
  items: readonly { value: string; label: string; panel: ReactNode; disabled?: boolean }[];
  value: string;
  onChange: (value: string) => void;
  orientation?: 'horizontal' | 'vertical';
  className?: string;
}) {
  const id = useId();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const matched = items.findIndex(item => item.value === value && !item.disabled);
  const firstEnabled = items.findIndex(item => !item.disabled);
  const active = matched >= 0 ? matched : firstEnabled;

  const nextEnabledIndex = (start: number, step: 1 | -1) => {
    if (!items.length) return -1;
    for (let offset = 1; offset <= items.length; offset += 1) {
      const candidate = (start + step * offset + items.length) % items.length;
      if (!items[candidate]?.disabled) return candidate;
    }
    return -1;
  };

  const firstEnabledIndex = () => items.findIndex(item => !item.disabled);
  const lastEnabledIndex = () => {
    for (let i = items.length - 1; i >= 0; i -= 1) {
      if (!items[i]?.disabled) return i;
    }
    return -1;
  };

  return (
    <div className={joinClasses('rwb-tabs', className)} data-orientation={orientation}>
      <div role="tablist" aria-label={label} aria-orientation={orientation}>
        {items.map((item, index) => (
          <button
            type="button"
            key={item.value}
            ref={node => {
              buttons.current[index] = node;
            }}
            id={`${id}-tab-${index}`}
            role="tab"
            disabled={item.disabled}
            aria-selected={active === index}
            aria-controls={`${id}-panel-${index}`}
            tabIndex={active === index ? 0 : -1}
            onClick={() => {
              if (!item.disabled) onChange(item.value);
            }}
            onKeyDown={event => {
              let next = -1;
              const prevKey = orientation === 'vertical' ? 'ArrowUp' : 'ArrowLeft';
              const nextKey = orientation === 'vertical' ? 'ArrowDown' : 'ArrowRight';
              if (event.key === prevKey) next = nextEnabledIndex(index, -1);
              else if (event.key === nextKey) next = nextEnabledIndex(index, 1);
              else if (event.key === 'Home') next = firstEnabledIndex();
              else if (event.key === 'End') next = lastEnabledIndex();
              if (next < 0) return;
              event.preventDefault();
              buttons.current[next]?.focus();
              if (items[next].value !== value) onChange(items[next].value);
            }}
          >
            {item.label}
          </button>
        ))}
      </div>
      {items.map((item, index) => (
        <div
          key={item.value}
          id={`${id}-panel-${index}`}
          role="tabpanel"
          hidden={active !== index}
          aria-labelledby={`${id}-tab-${index}`}
          tabIndex={0}
        >
          {item.panel}
        </div>
      ))}
    </div>
  );
}

export function GlassModal({
  title,
  open,
  onClose,
  children,
  drawer,
  size = 'md',
  footer,
  closeLabel = '关闭',
  closeOnBackdrop = true,
  closeOnEscape = true,
  returnFocusSelector,
  fallbackFocusSelector,
  className,
}: {
  title: ReactNode;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  drawer?: boolean;
  size?: ControlSize;
  footer?: ReactNode;
  closeLabel?: string;
  closeOnBackdrop?: boolean;
  closeOnEscape?: boolean;
  returnFocusSelector?: string;
  fallbackFocusSelector?: string;
  className?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);
  const wasOpen = useRef(false);
  const returnSelectorRef = useRef<string | undefined>(returnFocusSelector || fallbackFocusSelector);
  returnSelectorRef.current = returnFocusSelector || fallbackFocusSelector;
  const heading = useId();

  const restoreModalFocus = () => {
    const prior = previousFocus.current;
    previousFocus.current = null;
    if (prior && prior.isConnected !== false && typeof prior.focus === 'function') {
      prior.focus({ preventScroll: true });
      return;
    }
    const selector = returnSelectorRef.current;
    if (selector && typeof document !== 'undefined') {
      const fallback = document.querySelector<HTMLElement>(selector);
      if (fallback && fallback.isConnected !== false && typeof fallback.focus === 'function') {
        fallback.focus({ preventScroll: true });
      }
    }
  };

  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open) {
      if (!wasOpen.current) {
        const active = document.activeElement;
        previousFocus.current =
          active &&
          active !== document.body &&
          active !== document.documentElement &&
          typeof (active as HTMLElement).focus === 'function'
            ? (active as HTMLElement)
            : null;
      }
      if (!element.open) {
        if (typeof element.showModal === 'function') element.showModal();
        else element.setAttribute('open', '');
      }
      if (!wasOpen.current) {
        const focusables = Array.from(element.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
          node => !node.hasAttribute('disabled') && !node.closest('[hidden], [inert]'),
        );
        const autoTarget = element.querySelector<HTMLElement>(
          '[autofocus], [data-autofocus], input#rename-title',
        );
        const target =
          (autoTarget && !autoTarget.hasAttribute('disabled') && !autoTarget.closest('[hidden], [inert]')
            ? autoTarget
            : null) ||
          focusables[0] ||
          element;
        if (typeof target?.focus === 'function') {
          target.focus({ preventScroll: true });
        }
      }
      wasOpen.current = true;
      return;
    }

    if (element.open) {
      if (typeof element.close === 'function') element.close();
      else element.removeAttribute('open');
    }
    if (wasOpen.current) {
      wasOpen.current = false;
      restoreModalFocus();
    }
  }, [open]);

  const [closing, setClosing] = useState(false);
  const closeTimerRef = useRef<number | null>(null);

  const requestModalClose = () => {
    if (!open || closing) return;
    if (
      typeof window === 'undefined' ||
      typeof window.setTimeout !== 'function' ||
      typeof window.matchMedia !== 'function' ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      document.documentElement?.dataset?.motion === 'reduced'
    ) {
      onClose();
      return;
    }
    setClosing(true);
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      setClosing(false);
      onClose();
    }, 165);
  };

  useEffect(() => {
    if (!open) {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
      setClosing(false);
    }
  }, [open]);

  useEffect(() => {
    return () => {
      if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
      if (wasOpen.current) {
        wasOpen.current = false;
        restoreModalFocus();
      } else {
        previousFocus.current = null;
      }
    };
  }, []);

  const handleKeyDown = (event: KeyboardEvent<HTMLDialogElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      if (open && closeOnEscape) requestModalClose();
      return;
    }
    if (event.key !== 'Tab') return;
    const element = dialog.current;
    if (!element) return;
    const focusables = Array.from(element.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
      node => !node.hasAttribute('disabled') && !node.closest('[hidden], [inert]'),
    );
    if (focusables.length === 0) {
      event.preventDefault();
      element.focus?.({ preventScroll: true });
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || active === element || !element.contains(active)) {
        event.preventDefault();
        last.focus({ preventScroll: true });
      }
    } else if (active === last || !element.contains(active)) {
      event.preventDefault();
      first.focus({ preventScroll: true });
    }
  };

  return (
    <dialog
      ref={dialog}
      tabIndex={-1}
      className={joinClasses('rwb-dialog', className)}
      data-drawer={drawer || undefined}
      data-size={size}
      data-closing={closing ? 'true' : undefined}
      aria-modal="true"
      aria-labelledby={heading}
      onCancel={event => {
        event.preventDefault();
        if (open && closeOnEscape) requestModalClose();
      }}
      onClose={() => {
        if (open) onClose();
      }}
      onKeyDown={handleKeyDown}
      onClick={event => {
        if (closeOnBackdrop && event.target === dialog.current && open) {
          requestModalClose();
        }
      }}
    >
      <div className="rwb-dialog-surface">
        <header>
          <h2 id={heading}>{title}</h2>
          <Button variant="ghost" size="sm" onClick={requestModalClose} aria-label={closeLabel}>
            {closeLabel}
          </Button>
        </header>
        <div className="rwb-dialog-body">{children}</div>
        {footer ? <footer className="rwb-dialog-footer">{footer}</footer> : null}
      </div>
    </dialog>
  );
}

export function StatusBanner({
  tone = 'info',
  title,
  actions,
  onDismiss,
  dismissLabel = '关闭提示',
  className,
  children,
  ...props
}: Omit<ComponentPropsWithoutRef<'div'>, 'title'> & {
  tone?: Tone;
  title?: ReactNode;
  actions?: ReactNode;
  onDismiss?: () => void;
  dismissLabel?: string;
  children: ReactNode;
}) {
  return (
    <div
      {...props}
      className={joinClasses('rwb-status', className)}
      data-tone={tone}
      role={tone === 'danger' ? 'alert' : 'status'}
      aria-live={tone === 'danger' ? 'assertive' : 'polite'}
    >
      <div className="rwb-status-body">
        {title ? <strong className="rwb-status-title">{title}</strong> : null}
        <div className="rwb-status-content">{children}</div>
      </div>
      {actions || onDismiss ? (
        <div className="rwb-status-actions">
          {actions}
          {onDismiss ? (
            <Button variant="ghost" size="sm" aria-label={dismissLabel} onClick={onDismiss}>
              {dismissLabel}
            </Button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export type StateViewLoadingLayout = 'feed' | 'cards' | 'table' | 'split' | 'detail';

function StateLoadingSkeleton({ layout }: { layout: StateViewLoadingLayout }) {
  if (layout === 'cards') {
    return (
      <div className="rwb-skel-grid" aria-hidden="true">
        {[0, 1, 2, 3, 4, 5].map((idx) => (
          <div key={idx} className="rwb-skel-card">
            <div className="rwb-skel-row">
              <span className="rwb-skel-bar is-badge" />
              <span className="rwb-skel-bar is-badge-sm" />
            </div>
            <div className={`rwb-skel-bar is-title is-w${(idx % 3) + 1}`} />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line is-short" />
          </div>
        ))}
      </div>
    );
  }
  if (layout === 'table') {
    return (
      <div className="rwb-skel-table" aria-hidden="true">
        <div className="rwb-skel-table-head">
          <span className="rwb-skel-bar is-col-sm" />
          <span className="rwb-skel-bar is-col-md" />
          <span className="rwb-skel-bar is-col-lg" />
          <span className="rwb-skel-bar is-col-sm" />
        </div>
        {[0, 1, 2, 3, 4, 5].map((idx) => (
          <div key={idx} className="rwb-skel-table-row">
            <span className="rwb-skel-bar is-col-sm" />
            <span className="rwb-skel-bar is-col-md" />
            <span className={`rwb-skel-bar is-col-lg is-w${(idx % 3) + 1}`} />
            <span className="rwb-skel-bar is-col-sm" />
          </div>
        ))}
      </div>
    );
  }
  if (layout === 'split') {
    return (
      <div className="rwb-skel-split" aria-hidden="true">
        <div className="rwb-skel-split-main">
          <div className="rwb-skel-bar is-hero-title" />
          <div className="rwb-skel-bar is-chart" />
          <div className="rwb-skel-bar is-line" />
          <div className="rwb-skel-bar is-line is-short" />
        </div>
        <div className="rwb-skel-split-side">
          {[0, 1, 2, 3, 4].map((idx) => (
            <div key={idx} className="rwb-skel-side-row">
              <span className="rwb-skel-bar is-title is-w2" />
              <span className="rwb-skel-bar is-badge-sm" />
            </div>
          ))}
        </div>
      </div>
    );
  }
  if (layout === 'detail') {
    return (
      <div className="rwb-skel-detail" aria-hidden="true">
        <div className="rwb-skel-row">
          <span className="rwb-skel-bar is-badge" />
          <span className="rwb-skel-bar is-badge-sm" />
        </div>
        <div className="rwb-skel-bar is-hero-title" />
        <div className="rwb-skel-bar is-line" />
        <div className="rwb-skel-bar is-line" />
        <div className="rwb-skel-bar is-line is-short" />
        <div className="rwb-skel-detail-block">
          <div className="rwb-skel-bar is-title is-w2" />
          <div className="rwb-skel-bar is-line" />
          <div className="rwb-skel-bar is-line is-short" />
        </div>
      </div>
    );
  }
  return (
    <div className="rwb-skel-feed" aria-hidden="true">
      {[0, 1, 2, 3].map((idx) => (
        <div key={idx} className="rwb-skel-feed-row">
          <div className="rwb-skel-row">
            <span className="rwb-skel-bar is-badge-sm" />
            <span className="rwb-skel-bar is-badge" />
          </div>
          <div className={`rwb-skel-bar is-title is-w${(idx % 3) + 1}`} />
          <div className="rwb-skel-bar is-line" />
          <div className="rwb-skel-bar is-line is-short" />
        </div>
      ))}
    </div>
  );
}

export function RefreshButton({
  label = '刷新',
  loadingLabel = '刷新中…',
  loading = false,
  iconOnly = false,
  size = 'sm',
  type = 'button',
  disabled,
  className,
  title,
  'aria-label': ariaLabel,
  ...props
}: Omit<ComponentPropsWithoutRef<'button'>, 'children'> & {
  label?: string;
  loadingLabel?: string;
  loading?: boolean;
  iconOnly?: boolean;
  size?: 'sm' | 'md';
}) {
  const isLoading = Boolean(loading);
  const text = isLoading ? loadingLabel : label;
  const resolvedAriaLabel = ariaLabel ?? (iconOnly ? text : undefined);
  const resolvedTitle = title ?? (iconOnly ? text : undefined);
  return (
    <button
      {...props}
      type={type}
      className={joinClasses('rwb-refresh-btn', className)}
      data-size={size}
      data-icon-only={iconOnly ? 'true' : undefined}
      data-loading={isLoading ? 'true' : undefined}
      aria-busy={isLoading || undefined}
      aria-label={resolvedAriaLabel}
      title={resolvedTitle}
      disabled={disabled ?? isLoading}
    >
      <span className="rwb-refresh-icon" aria-hidden="true">
        <ShellIcon name="refresh" />
      </span>
      {!iconOnly ? <span className="rwb-refresh-label">{text}</span> : null}
    </button>
  );
}

export function StateView({
  title,
  variant = 'empty',
  layout,
  icon,
  children,
  action,
  busy,
  className,
  ...props
}: Omit<ComponentPropsWithoutRef<'div'>, 'title'> & {
  title: ReactNode;
  variant?: 'empty' | 'loading' | 'error';
  layout?: StateViewLoadingLayout;
  icon?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  busy?: boolean;
}) {
  const isBusy = Boolean(busy || variant === 'loading');
  const resolvedLayout: StateViewLoadingLayout = layout || 'feed';
  return (
    <div
      {...props}
      className={joinClasses('rwb-state', className)}
      data-variant={variant}
      data-loading-layout={variant === 'loading' ? resolvedLayout : undefined}
      data-busy={isBusy || undefined}
      role={variant === 'error' ? 'alert' : isBusy ? 'status' : undefined}
      aria-busy={isBusy || undefined}
      aria-live={variant === 'error' ? 'assertive' : isBusy ? 'polite' : undefined}
    >
      {variant === 'loading' ? (
        <>
          <div className="rwb-state-loading-head">
            <span className="rwb-state-pulse" aria-hidden="true" />
            <p className="rwb-state-loading-title">
              <strong>{title}</strong>
            </p>
            {children ? <div className="rwb-state-loading-sub">{children}</div> : null}
          </div>
          <StateLoadingSkeleton layout={resolvedLayout} />
          {action ? <div className="rwb-state-action">{action}</div> : null}
        </>
      ) : (
        <>
          {icon ? (
            <div className="rwb-state-icon" aria-hidden="true">
              {icon}
            </div>
          ) : null}
          <p>
            <strong>{title}</strong>
          </p>
          {children}
          {action ? <div className="rwb-state-action">{action}</div> : null}
        </>
      )}
    </div>
  );
}
