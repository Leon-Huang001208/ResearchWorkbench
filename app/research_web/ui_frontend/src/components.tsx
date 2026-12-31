import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { ComponentPropsWithoutRef, KeyboardEvent, ReactNode } from 'react';
import { ShellIcon } from './icons';

export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';
export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ControlSize = 'sm' | 'md' | 'lg';
export type SurfaceElevation = 'base' | 'raised' | 'overlay';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'area[href]',
  'button:not(:disabled)',
  'input:not(:disabled):not([type="hidden"])',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  'summary',
  'iframe',
  '[contenteditable="true"]',
  '[contenteditable=""]',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

const FALLBACK_FOCUSABLE_TAGS = new Set(['A', 'AREA', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA', 'SUMMARY', 'IFRAME']);

function safeFocus(node: unknown): boolean {
  if (!node || typeof node !== 'object') return false;
  const el = node as HTMLElement & { isConnected?: boolean };
  if (el.isConnected === false || typeof el.focus !== 'function') return false;
  try {
    el.focus({ preventScroll: true });
    return true;
  } catch {
    try {
      el.focus();
      return true;
    } catch {
      return false;
    }
  }
}

function isNodeInside(container: Node | null | undefined, target: unknown): boolean {
  if (!container || !target || typeof target !== 'object') return false;
  if (target === container) return true;
  if (typeof container.contains === 'function') {
    try {
      return container.contains(target as Node);
    } catch {
      // Fall through to parentNode walk for minimal FakeDOM shims
    }
  }
  let curr = (target as { parentNode?: Node | null }).parentNode ?? null;
  while (curr) {
    if (curr === container) return true;
    curr = (curr as { parentNode?: Node | null }).parentNode ?? null;
  }
  return false;
}

function isHiddenOrInert(node: HTMLElement, boundary: HTMLElement): boolean {
  let curr: HTMLElement | null = node;
  while (curr) {
    const anyNode = curr as HTMLElement & { disabled?: boolean; hidden?: boolean };
    if (curr === node && (anyNode.disabled === true || curr.hasAttribute?.('disabled'))) {
      return true;
    }
    if (
      anyNode.hidden === true ||
      curr.hasAttribute?.('hidden') ||
      curr.hasAttribute?.('inert') ||
      curr.getAttribute?.('aria-hidden') === 'true' ||
      curr.style?.display === 'none' ||
      curr.style?.visibility === 'hidden'
    ) {
      return true;
    }
    if (curr === boundary) break;
    curr = (curr.parentNode && (curr.parentNode as Node).nodeType === 1
      ? (curr.parentNode as HTMLElement)
      : null);
  }
  const tabIndexAttr = node.getAttribute?.('tabindex');
  if (tabIndexAttr === '-1') return true;
  if (typeof node.tabIndex === 'number' && node.tabIndex < 0 && tabIndexAttr !== null && tabIndexAttr !== undefined) {
    return true;
  }
  return false;
}

function isElementFocusableFallback(node: HTMLElement): boolean {
  const tag = String(node.tagName || '').toUpperCase();
  if (FALLBACK_FOCUSABLE_TAGS.has(tag)) {
    if ((tag === 'A' || tag === 'AREA') && !node.hasAttribute?.('href')) return false;
    if (tag === 'INPUT' && (node.getAttribute?.('type') || '').toLowerCase() === 'hidden') return false;
    return true;
  }
  const ce = node.getAttribute?.('contenteditable');
  if (ce === '' || ce === 'true') return true;
  const ti = node.getAttribute?.('tabindex');
  if (ti !== null && ti !== undefined && ti !== '' && Number(ti) >= 0) return true;
  return false;
}

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  let candidates: HTMLElement[] = [];
  if (typeof container.querySelectorAll === 'function') {
    try {
      candidates = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
    } catch {
      candidates = [];
    }
  }
  if (candidates.length === 0) {
    const walked: HTMLElement[] = [];
    const visit = (parent: Node) => {
      const children = parent.childNodes || [];
      for (let i = 0; i < children.length; i += 1) {
        const child = children[i];
        if (child && child.nodeType === 1) {
          const el = child as HTMLElement;
          if (isElementFocusableFallback(el)) walked.push(el);
          visit(el);
        }
      }
    };
    visit(container);
    candidates = walked;
  }
  return candidates.filter(node => !isHiddenOrInert(node, container));
}

function isInsideNestedOverlay(target: unknown, currentDialog: HTMLElement): boolean {
  if (!target || typeof target !== 'object') return false;
  let curr: HTMLElement | null = (target as Node).nodeType === 1 ? (target as HTMLElement) : null;
  while (curr && curr !== currentDialog) {
    const tag = String(curr.tagName || '').toUpperCase();
    if (tag === 'DIALOG' && (curr.hasAttribute?.('open') || (curr as HTMLDialogElement).open)) {
      return true;
    }
    if (curr.hasAttribute?.('popover')) return true;
    const cls = curr.getAttribute?.('class') || '';
    if (cls.includes('rwb-select-menu') || cls.includes('rwb-tooltip')) return true;
    curr = (curr.parentNode && (curr.parentNode as Node).nodeType === 1
      ? (curr.parentNode as HTMLElement)
      : null);
  }
  return false;
}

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
  showLabel = '显示',
  hideLabel = '隐藏',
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
        className="rwb-secret-eye-btn"
        disabled={disabled}
        pressed={visible}
        aria-label={label}
        data-tooltip={label}
        onClick={() => setVisible(current => !current)}
      >
        <ShellIcon name={visible ? 'eye' : 'eyeOff'} className="ui-icon" />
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

export function notifyToast(
  message: string,
  options: { tone?: 'info' | 'success' | 'warning' | 'error'; duration?: number; dedupeKey?: string } = {},
) {
  const host = globalThis as {
    __RWB_TOAST__?: {
      show?: (
        msg: string,
        opts?: { tone?: 'info' | 'success' | 'warning' | 'error'; duration?: number; dedupeKey?: string },
      ) => void;
    };
  };
  host.__RWB_TOAST__?.show?.(message, options);
}

function useGlidingIndicator(
  enabled: boolean,
  containerRef: React.RefObject<HTMLElement | null>,
  itemRefs: React.MutableRefObject<Array<HTMLElement | null>>,
  activeIndex: number,
  itemCount: number,
) {
  const [indicator, setIndicator] = useState<{ x: number; width: number; ready: boolean }>({
    x: 0,
    width: 0,
    ready: false,
  });

  useLayoutEffect(() => {
    if (!enabled) return;
    const container = containerRef.current;
    const activeEl = itemRefs.current[activeIndex];
    if (!container || !activeEl) return;
    const width = activeEl.offsetWidth;
    const x = activeEl.offsetLeft;
    if (!Number.isFinite(width) || width <= 0 || !Number.isFinite(x)) return;
    setIndicator(prev =>
      prev.ready && Math.abs(prev.x - x) < 0.5 && Math.abs(prev.width - width) < 0.5
        ? prev
        : { x, width, ready: true },
    );
  }, [enabled, containerRef, itemRefs, activeIndex, itemCount]);

  useEffect(() => {
    if (!enabled || typeof ResizeObserver === 'undefined' || !containerRef.current) return;
    const measure = () => {
      const container = containerRef.current;
      const activeEl = itemRefs.current[activeIndex];
      if (!container || !activeEl) return;
      const width = activeEl.offsetWidth;
      const x = activeEl.offsetLeft;
      if (!Number.isFinite(width) || width <= 0 || !Number.isFinite(x)) return;
      setIndicator(prev =>
        prev.ready && Math.abs(prev.x - x) < 0.5 && Math.abs(prev.width - width) < 0.5
          ? prev
          : { x, width, ready: true },
      );
    };
    const observer = new ResizeObserver(measure);
    observer.observe(containerRef.current);
    itemRefs.current.forEach(node => {
      if (node) observer.observe(node);
    });
    return () => observer.disconnect();
  }, [enabled, containerRef, itemRefs, activeIndex, itemCount]);

  return indicator;
}

export function CopyableCode({
  value,
  label,
  toastMessage = '已复制到剪贴板',
  className,
}: {
  value: string;
  label?: string;
  toastMessage?: string;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (timerRef.current !== null) globalThis.clearTimeout(timerRef.current);
  }, []);

  const handleCopy = (event: React.MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(value);
      setCopied(true);
      notifyToast(toastMessage, { tone: 'success', duration: 2000, dedupeKey: 'rwb-copy-code' });
      if (timerRef.current !== null) globalThis.clearTimeout(timerRef.current);
      timerRef.current = globalThis.setTimeout(() => {
        timerRef.current = null;
        setCopied(false);
      }, 1600) as unknown as number;
    }
  };

  return (
    <button
      type="button"
      className={joinClasses('rwb-copy-id-btn', copied && 'is-copied', className)}
      aria-label={copied ? '已复制' : label || `复制 ${value}`}
      onClick={handleCopy}
    >
      <code>{value}</code>
      <span className="rwb-copy-id-icon" aria-hidden="true">
        <ShellIcon name={copied ? 'check' : 'copy'} />
      </span>
    </button>
  );
}

export function SegmentedControl({
  label,
  options,
  value,
  onChange,
  disabled,
  size = 'md',
  hideLegend,
  gliding = true,
  className,
}: {
  label: string;
  options: readonly { value: string; label: string; badge?: ReactNode; disabled?: boolean }[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  size?: 'sm' | 'md';
  hideLegend?: boolean;
  gliding?: boolean;
  className?: string;
}) {
  const name = useId();
  const inputs = useRef<(HTMLInputElement | null)[]>([]);
  const labels = useRef<(HTMLLabelElement | null)[]>([]);
  const groupRef = useRef<HTMLDivElement | null>(null);
  const activeIndex = Math.max(
    0,
    options.findIndex(option => option.value === value),
  );
  const indicator = useGlidingIndicator(Boolean(gliding), groupRef, labels, activeIndex, options.length);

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
      data-gliding={gliding ? 'true' : undefined}
      data-glider-ready={gliding && indicator.ready ? 'true' : undefined}
    >
      <legend className={hideLegend ? 'rwb-sr-only' : undefined}>{label}</legend>
      <div ref={groupRef} role="radiogroup" aria-label={label}>
        {gliding ? (
          <span
            className="rwb-glider-pill"
            aria-hidden="true"
            style={
              indicator.ready
                ? {
                    width: `${indicator.width}px`,
                    transform: `translate3d(${indicator.x}px, 0, 0)`,
                    opacity: 1,
                  }
                : { opacity: 0 }
            }
          />
        ) : null}
        {options.map((option, index) => {
          const isOptionDisabled = Boolean(disabled || option.disabled);
          return (
            <label
              key={option.value}
              ref={node => {
                labels.current[index] = node;
              }}
              data-disabled={isOptionDisabled || undefined}
            >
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
              <span>
                {option.label}
                {option.badge !== undefined && option.badge !== null && option.badge !== '' ? (
                  <span className="rwb-seg-count">{option.badge}</span>
                ) : null}
              </span>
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
  gliding,
  className,
}: {
  label: string;
  items: readonly {
    value: string;
    label: string;
    badge?: ReactNode;
    panel?: ReactNode;
    disabled?: boolean;
    dataAttrs?: Record<string, string>;
  }[];
  value: string;
  onChange: (value: string) => void;
  orientation?: 'horizontal' | 'vertical';
  gliding?: boolean;
  className?: string;
}) {
  const id = useId();
  const listRef = useRef<HTMLDivElement | null>(null);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const matched = items.findIndex(item => item.value === value && !item.disabled);
  const firstEnabled = items.findIndex(item => !item.disabled);
  const active = matched >= 0 ? matched : firstEnabled;
  const hasPanels = items.some(item => item.panel !== undefined);
  const indicator = useGlidingIndicator(
    Boolean(gliding && orientation === 'horizontal'),
    listRef,
    buttons,
    Math.max(0, active),
    items.length,
  );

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
    <div
      className={joinClasses('rwb-tabs', className)}
      data-orientation={orientation}
      data-gliding={gliding && orientation === 'horizontal' ? 'true' : undefined}
      data-glider-ready={gliding && orientation === 'horizontal' && indicator.ready ? 'true' : undefined}
    >
      <div ref={listRef} role="tablist" aria-label={label} aria-orientation={orientation}>
        {gliding && orientation === 'horizontal' ? (
          <span
            className="rwb-glider-pill"
            aria-hidden="true"
            style={
              indicator.ready
                ? {
                    width: `${indicator.width}px`,
                    transform: `translate3d(${indicator.x}px, 0, 0)`,
                    opacity: 1,
                  }
                : { opacity: 0 }
            }
          />
        ) : null}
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
            aria-controls={hasPanels ? `${id}-panel-${index}` : undefined}
            tabIndex={active === index ? 0 : -1}
            {...(item.dataAttrs || {})}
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
            <span>{item.label}</span>
            {item.badge !== undefined && item.badge !== null && item.badge !== '' ? (
              <span className="rwb-seg-count">{item.badge}</span>
            ) : null}
          </button>
        ))}
      </div>
      {hasPanels
        ? items.map((item, index) => (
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
          ))
        : null}
    </div>
  );
}

export function TightSelect({
  id,
  name,
  label,
  value,
  options,
  disabled,
  className,
  selectDataAttr,
  onChange,
}: {
  id?: string;
  name?: string;
  label: string;
  value: string;
  options: ReadonlyArray<readonly [string, string]>;
  disabled?: boolean;
  className?: string;
  selectDataAttr?: Record<string, string>;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const prevValueRef = useRef(value);
  const [rollSeq, setRollSeq] = useState(0);
  const activeIndex = Math.max(0, options.findIndex(([optVal]) => optVal === value));
  const activeOption = options[activeIndex] || options[0];
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);
  const gliderIndex = hoveredIndex !== null ? hoveredIndex : activeIndex;

  useEffect(() => {
    if (prevValueRef.current !== value) {
      prevValueRef.current = value;
      setRollSeq((seq) => seq + 1);
    }
  }, [value]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  useEffect(() => {
    if (!open) {
      setHoveredIndex(null);
      return;
    }
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        setHoveredIndex((prev) => ((prev !== null ? prev : activeIndex) + 1) % options.length);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setHoveredIndex((prev) => ((prev !== null ? prev : activeIndex) - 1 + options.length) % options.length);
      } else if (event.key === 'Enter' && hoveredIndex !== null && options[hoveredIndex]) {
        event.preventDefault();
        onChange(options[hoveredIndex][0]);
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open, activeIndex, hoveredIndex, options, onChange]);

  return (
    <div ref={rootRef} className={joinClasses('rwb-sp-dropdown', open && 'is-open', className)}>
      <select
        id={id}
        name={name}
        className="rwb-sr-only"
        tabIndex={-1}
        aria-hidden="true"
        value={value}
        disabled={disabled}
        {...selectDataAttr}
        onChange={(event) => onChange(event.target.value)}
      >
        {options.map(([optVal, optLabel]) => (
          <option key={optVal} value={optVal}>
            {optLabel}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="rwb-sp-dropdown-trigger"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => {
          if (!disabled) setOpen((prev) => !prev);
        }}
      >
        <span
          key={rollSeq}
          className={rollSeq > 0 ? 'rwb-sp-dropdown-value is-rolling' : 'rwb-sp-dropdown-value'}
        >
          {activeOption?.[1] || value}
        </span>
        <ShellIcon name="chevron" className="rwb-sp-dropdown-chevron" />
      </button>
      <div
        className="rwb-sp-dropdown-menu"
        role="listbox"
        aria-label={label}
        aria-hidden={!open}
        onMouseLeave={() => setHoveredIndex(null)}
      >
        <span
          className="rwb-sp-dropdown-glider"
          aria-hidden="true"
          style={{
            transform: `translateY(calc(${gliderIndex} * (1.75rem + 2px)))`,
          }}
        />
        {options.map(([optVal, optLabel], idx) => {
          const selected = optVal === value;
          return (
            <button
              key={optVal}
              type="button"
              role="option"
              tabIndex={open ? 0 : -1}
              aria-selected={selected}
              className={`rwb-sp-dropdown-option${selected ? ' is-selected' : ''}`}
              onMouseEnter={() => setHoveredIndex(idx)}
              onFocus={() => setHoveredIndex(idx)}
              onClick={() => {
                onChange(optVal);
                setOpen(false);
              }}
            >
              {optLabel}
            </button>
          );
        })}
      </div>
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
  headerActions,
  footer,
  closeLabel = '×',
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
  size?: ControlSize | 'xl';
  headerActions?: ReactNode;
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
    if (safeFocus(prior)) return;
    const selector = returnSelectorRef.current;
    if (selector && typeof document !== 'undefined' && typeof document.querySelector === 'function') {
      const fallback = document.querySelector<HTMLElement>(selector);
      safeFocus(fallback);
    }
  };

  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open) {
      if (!wasOpen.current) {
        const active = typeof document !== 'undefined' ? document.activeElement : null;
        previousFocus.current =
          active &&
          active !== document.body &&
          active !== document.documentElement &&
          !isNodeInside(element, active) &&
          typeof (active as HTMLElement).focus === 'function'
            ? (active as HTMLElement)
            : null;
      }
      if (!element.open) {
        if (typeof element.showModal === 'function') element.showModal();
        else element.setAttribute('open', '');
      }
      if (!wasOpen.current) {
        const focusables = getFocusableElements(element);
        let autoTarget: HTMLElement | null = null;
        if (typeof element.querySelector === 'function') {
          try {
            autoTarget = element.querySelector<HTMLElement>(
              '[autofocus], [data-autofocus], input#rename-title',
            );
          } catch {
            autoTarget = null;
          }
        }
        const target =
          (autoTarget && !isHiddenOrInert(autoTarget, element) ? autoTarget : null) ||
          focusables[0] ||
          element;
        safeFocus(target);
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

  useEffect(() => {
    if (!open || typeof document === 'undefined' || typeof document.addEventListener !== 'function') {
      return;
    }
    const handleFocusIn = (event: Event) => {
      const element = dialog.current;
      if (!element || !open) return;
      const target = event.target;
      if (!target || isNodeInside(element, target) || isInsideNestedOverlay(target, element)) {
        return;
      }
      const focusables = getFocusableElements(element);
      safeFocus(focusables[0] || element);
    };
    document.addEventListener('focusin', handleFocusIn, true);
    return () => {
      document.removeEventListener('focusin', handleFocusIn, true);
    };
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
      if (open) {
        event.stopPropagation();
        if (closeOnEscape) requestModalClose();
      }
      return;
    }
    if (event.key !== 'Tab') return;
    const element = dialog.current;
    if (!element) return;
    if (open) event.stopPropagation();
    const focusables = getFocusableElements(element);
    if (focusables.length === 0) {
      event.preventDefault();
      safeFocus(element);
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = typeof document !== 'undefined' ? document.activeElement : null;
    if (event.shiftKey) {
      if (active === first || active === element || !isNodeInside(element, active)) {
        event.preventDefault();
        safeFocus(last);
      }
    } else if (active === last || !isNodeInside(element, active)) {
      event.preventDefault();
      safeFocus(first);
    }
  };

  return (
    <dialog
      ref={dialog}
      tabIndex={-1}
      className={joinClasses('rwb-dialog', className)}
      data-drawer={drawer || undefined}
      data-size={size}
      data-focus-trap={open ? 'true' : undefined}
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
          <div className="rwb-dialog-header-actions">
            {headerActions}
            <Button
              variant="ghost"
              size="sm"
              className="rwb-dialog-close-btn"
              onClick={requestModalClose}
              aria-label={closeLabel === '×' ? '关闭' : closeLabel}
              data-tooltip={closeLabel === '×' || closeLabel === '关闭' ? '关闭 (Esc)' : closeLabel}
            >
              {closeLabel === '×' || closeLabel === '关闭' ? <ShellIcon name="close" /> : closeLabel}
            </Button>
          </div>
        </header>
        <div className="rwb-dialog-body">{children}</div>
        {footer ? <footer className="rwb-dialog-footer">{footer}</footer> : null}
      </div>
    </dialog>
  );
}

const STATUS_TONE_ICON: Record<Tone, string> = {
  neutral: 'info',
  info: 'info',
  success: 'checkCircle',
  warning: 'warning',
  danger: 'errorCircle',
};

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
      <span className="rwb-status-icon" aria-hidden="true">
        <ShellIcon name={STATUS_TONE_ICON[tone] || 'info'} className="ui-icon" />
      </span>
      <div className="rwb-status-body">
        {title ? <strong className="rwb-status-title">{title}</strong> : null}
        <div className="rwb-status-content">{children}</div>
      </div>
      {actions || onDismiss ? (
        <div className="rwb-status-actions">
          {actions}
          {onDismiss ? (
            <Button
              variant="ghost"
              size="sm"
              className="rwb-status-dismiss"
              aria-label={dismissLabel}
              data-tooltip={dismissLabel}
              onClick={onDismiss}
            >
              <ShellIcon name="close" className="ui-icon" />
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
  onClick,
  ...props
}: Omit<ComponentPropsWithoutRef<'button'>, 'children'> & {
  label?: string;
  loadingLabel?: string;
  loading?: boolean;
  iconOnly?: boolean;
  size?: 'sm' | 'md';
}) {
  const isLoading = Boolean(loading);
  const [pulseSpinning, setPulseSpinning] = useState(false);
  const spinTimerRef = useRef<number | null>(null);
  useEffect(() => {
    return () => {
      if (spinTimerRef.current !== null) {
        window.clearTimeout(spinTimerRef.current);
      }
    };
  }, []);
  const handleClick: ComponentPropsWithoutRef<'button'>['onClick'] = (event) => {
    setPulseSpinning(true);
    if (spinTimerRef.current !== null) {
      window.clearTimeout(spinTimerRef.current);
    }
    spinTimerRef.current = window.setTimeout(() => {
      spinTimerRef.current = null;
      setPulseSpinning(false);
    }, 1050);
    onClick?.(event);
  };
  const isSpinning = isLoading || pulseSpinning;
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
      data-spinning={isSpinning ? 'true' : undefined}
      aria-busy={isLoading || undefined}
      aria-label={resolvedAriaLabel}
      title={resolvedTitle}
      disabled={disabled ?? isLoading}
      onClick={handleClick}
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
            <span className="rwb-state-pulse" aria-hidden="true">
              <ShellIcon name="spinner" className="rwb-state-spinner" />
            </span>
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
          {typeof children === 'string' || typeof children === 'number' ? (
            <p>{children}</p>
          ) : (
            children
          )}
          {action ? <div className="rwb-state-action">{action}</div> : null}
        </>
      )}
    </div>
  );
}
