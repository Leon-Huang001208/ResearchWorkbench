import React, {
  Component,
  Suspense,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type ComponentType,
  type ErrorInfo,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import { Button, StateView } from '../components';
import '../styles/vibe-convergence.css';

export type DomainExtensionSlotId =
  | 'strategy.alphapurify'
  | 'portfolio.shadow'
  | (string & {});

export interface DomainExtensionProps {
  symbol?: string;
  accountId?: string;
  domain?: string;
  onNavigate?: (hash: string) => void;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export type DomainExtensionComponent = ComponentType<DomainExtensionProps>;

export interface DomainModuleTabItem {
  id: string;
  label: string;
  subtitle?: string;
  badge?: string | number;
  disabled?: boolean;
  render: () => ReactNode;
}

export interface DomainModuleShellProps {
  domain: 'logic' | 'strategy' | 'simulation' | 'asset-f9' | string;
  ariaLabel: string;
  tabs: readonly DomainModuleTabItem[];
  defaultTabId?: string;
  activeTabId?: string;
  onTabChange?: (tabId: string) => void;
  compact?: boolean;
  fill?: boolean;
  className?: string;
  hashParam?: string;
}

const extensionRegistry = new Map<string, DomainExtensionComponent>();
const extensionListeners = new Set<() => void>();

function emitExtensionChange(): void {
  for (const listener of extensionListeners) {
    try {
      listener();
    } catch {
      // Ignore subscriber errors during notification
    }
  }
}

export function registerDomainExtension(
  slot: DomainExtensionSlotId,
  component: DomainExtensionComponent,
): void {
  const key = String(slot || '').trim();
  if (!key) return;
  extensionRegistry.set(key, component);
  emitExtensionChange();
}

export function unregisterDomainExtension(slot: DomainExtensionSlotId): void {
  const key = String(slot || '').trim();
  if (!key || !extensionRegistry.has(key)) return;
  extensionRegistry.delete(key);
  emitExtensionChange();
}

export function getDomainExtension(slot: DomainExtensionSlotId): DomainExtensionComponent | null {
  const key = String(slot || '').trim();
  if (!key) return null;
  return extensionRegistry.get(key) ?? null;
}

export function hasDomainExtension(slot: DomainExtensionSlotId): boolean {
  return getDomainExtension(slot) !== null;
}

export function listDomainExtensionSlots(): string[] {
  return Array.from(extensionRegistry.keys()).sort();
}

export function subscribeDomainExtensions(listener: () => void): () => void {
  extensionListeners.add(listener);
  return () => {
    extensionListeners.delete(listener);
  };
}

export function readDomainHashTab(
  hash: string | null | undefined,
  paramKey: string | undefined,
  validIds: readonly string[],
): string | null {
  if (!hash || !paramKey || !validIds.length) return null;
  const queryIndex = hash.indexOf('?');
  if (queryIndex < 0) return null;
  const params = new URLSearchParams(hash.slice(queryIndex + 1));
  const raw = params.get(paramKey)?.trim();
  if (!raw) return null;
  return validIds.includes(raw) ? raw : null;
}

export function resolveNextEnabledTabIndex(
  tabs: readonly Pick<DomainModuleTabItem, 'disabled'>[],
  currentIndex: number,
  key: string,
): number {
  if (!tabs.length) return -1;
  const enabledIndexes: number[] = [];
  for (let i = 0; i < tabs.length; i += 1) {
    if (!tabs[i]?.disabled) enabledIndexes.push(i);
  }
  if (!enabledIndexes.length) return -1;
  if (key === 'Home') return enabledIndexes[0];
  if (key === 'End') return enabledIndexes[enabledIndexes.length - 1];
  const step = key === 'ArrowRight' ? 1 : key === 'ArrowLeft' ? -1 : 0;
  if (!step) return -1;
  const pos = enabledIndexes.indexOf(currentIndex);
  if (pos < 0) return enabledIndexes[0];
  return enabledIndexes[(pos + step + enabledIndexes.length) % enabledIndexes.length];
}

export async function domainFetchJson<T>(
  path: string,
  init?: RequestInit,
  accountId?: string,
): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  const headers = new Headers(init?.headers ?? undefined);
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  const pageUser =
    accountId || ((globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__ ?? '');
  if (pageUser && !headers.has('X-RWB-Page-User')) {
    headers.set('X-RWB-Page-User', String(pageUser));
  }
  if (method !== 'GET' && method !== 'HEAD') {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (!headers.has('X-Research-User-Action')) headers.set('X-Research-User-Action', '?1');
  }
  const response = await globalThis.fetch(path, {
    credentials: 'same-origin',
    cache: 'no-store',
    ...init,
    headers,
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    const rec = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null;
    const detail =
      (typeof rec?.detail === 'string' && rec.detail) ||
      (typeof rec?.message === 'string' && rec.message) ||
      `请求失败 (${response.status})`;
    throw new Error(detail);
  }
  return (parsed ?? {}) as T;
}

interface DomainErrorBoundaryProps {
  title: string;
  children: ReactNode;
}

interface DomainErrorBoundaryState {
  errorMessage: string | null;
}

export class DomainModuleErrorBoundary extends Component<
  DomainErrorBoundaryProps,
  DomainErrorBoundaryState
> {
  constructor(props: DomainErrorBoundaryProps) {
    super(props);
    this.state = { errorMessage: null };
  }

  static getDerivedStateFromError(error: Error): DomainErrorBoundaryState {
    return {
      errorMessage: error?.message || '模块渲染异常',
    };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo): void {
    // Error is surfaced declaratively through StateView.
  }

  handleRetry = (): void => {
    this.setState({ errorMessage: null });
  };

  render(): ReactNode {
    if (this.state.errorMessage) {
      return (
        <div className="vibe-domain-ext-placeholder" data-vibe-module-error="true">
          <StateView
            variant="error"
            title={`${this.props.title}加载失败`}
            action={
              <Button type="button" variant="secondary" size="sm" onClick={this.handleRetry}>
                重试
              </Button>
            }
          >
            {this.state.errorMessage}
          </StateView>
        </div>
      );
    }
    return this.props.children;
  }
}

export function DomainLazyPane({
  loadingTitle,
  children,
}: {
  loadingTitle: string;
  children: ReactNode;
}) {
  return (
    <DomainModuleErrorBoundary title={loadingTitle}>
      <Suspense fallback={<StateView variant="loading" layout="table" title={loadingTitle} />}>
        {children}
      </Suspense>
    </DomainModuleErrorBoundary>
  );
}

export function DomainExtensionMount({
  slot,
  title,
  description,
  loadingTitle,
  extensionProps,
}: {
  slot: DomainExtensionSlotId;
  title: string;
  description?: string;
  loadingTitle?: string;
  extensionProps?: DomainExtensionProps;
}) {
  const ExtensionComponent = useSyncExternalStore(
    subscribeDomainExtensions,
    () => getDomainExtension(slot),
    () => getDomainExtension(slot),
  );

  if (!ExtensionComponent) {
    return (
      <div
        className="vibe-domain-ext-placeholder"
        data-vibe-extension-slot={slot}
        data-vibe-extension-status="unregistered"
      >
        <StateView variant="empty" title={`${title}待接入`}>
          <span>{description || '该领域扩展面板将在集成入口注册后自动启用。'}</span>
          <br />
          <code className="vibe-domain-ext-slot-code">{slot}</code>
        </StateView>
      </div>
    );
  }

  return (
    <div data-vibe-extension-slot={slot} data-vibe-extension-status="mounted">
      <DomainLazyPane loadingTitle={loadingTitle || `加载${title}`}>
        <ExtensionComponent {...extensionProps} />
      </DomainLazyPane>
    </div>
  );
}

export function DomainModuleShell({
  domain,
  ariaLabel,
  tabs,
  defaultTabId,
  activeTabId,
  onTabChange,
  compact = false,
  fill = false,
  className,
  hashParam,
}: DomainModuleShellProps) {
  const baseId = useId();
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const validIds = tabs.map((t) => t.id);
  const firstEnabledId = tabs.find((t) => !t.disabled)?.id ?? tabs[0]?.id ?? '';

  const [internalTabId, setInternalTabId] = useState<string>(() => {
    const hashCandidate =
      typeof window !== 'undefined'
        ? readDomainHashTab(window.location?.hash, hashParam, validIds)
        : null;
    if (hashCandidate) return hashCandidate;
    if (defaultTabId && validIds.includes(defaultTabId)) return defaultTabId;
    return firstEnabledId;
  });

  useEffect(() => {
    if (!hashParam || typeof window === 'undefined' || typeof window.addEventListener !== 'function') {
      return;
    }
    const syncFromHash = () => {
      const candidate = readDomainHashTab(window.location?.hash, hashParam, validIds);
      if (!candidate) return;
      if (activeTabId === undefined) setInternalTabId(candidate);
      onTabChange?.(candidate);
    };
    window.addEventListener('hashchange', syncFromHash);
    return () => window.removeEventListener('hashchange', syncFromHash);
  }, [activeTabId, hashParam, onTabChange, validIds.join('|')]);

  const rawActiveId = activeTabId ?? internalTabId;
  const resolvedTab =
    tabs.find((t) => t.id === rawActiveId && !t.disabled) ??
    tabs.find((t) => !t.disabled) ??
    tabs[0];

  const selectTab = useCallback(
    (nextId: string) => {
      if (activeTabId === undefined) setInternalTabId(nextId);
      onTabChange?.(nextId);
    },
    [activeTabId, onTabChange],
  );

  const handleKeyDown = useCallback(
    (event: KeyboardEvent<HTMLButtonElement>, idx: number) => {
      const nextIdx = resolveNextEnabledTabIndex(tabs, idx, event.key);
      if (nextIdx < 0 || nextIdx === idx) return;
      event.preventDefault();
      const targetTab = tabs[nextIdx];
      if (!targetTab) return;
      selectTab(targetTab.id);
      tabRefs.current[nextIdx]?.focus();
    },
    [selectTab, tabs],
  );

  if (!resolvedTab) return null;

  const shellClasses = [
    'vibe-domain-shell',
    compact ? 'is-compact' : '',
    fill ? 'is-fill' : '',
    className || '',
  ]
    .filter(Boolean)
    .join(' ');

  const activeTabDomId = `${baseId}-tab-${resolvedTab.id}`;
  const activePanelDomId = `${baseId}-panel-${resolvedTab.id}`;

  return (
    <div
      className={shellClasses}
      data-vibe-domain-shell={domain}
      data-vibe-active-tab={resolvedTab.id}
    >
      {tabs.length > 1 ? (
        <div className="vibe-domain-bar">
          <div className="vibe-domain-tablist" role="tablist" aria-label={ariaLabel}>
            {tabs.map((tab, idx) => {
              const isSelected = tab.id === resolvedTab.id;
              const tabId = `${baseId}-tab-${tab.id}`;
              const panelId = `${baseId}-panel-${tab.id}`;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[idx] = el;
                  }}
                  type="button"
                  role="tab"
                  id={tabId}
                  className={`vibe-domain-tab${isSelected ? ' is-active' : ''}`}
                  data-vibe-domain-tab={tab.id}
                  aria-selected={isSelected}
                  aria-controls={panelId}
                  tabIndex={isSelected ? 0 : -1}
                  disabled={Boolean(tab.disabled)}
                  onClick={() => selectTab(tab.id)}
                  onKeyDown={(e) => handleKeyDown(e, idx)}
                >
                  <span>{tab.label}</span>
                  {tab.badge !== undefined && tab.badge !== null && tab.badge !== '' ? (
                    <span className="vibe-domain-tab-badge">{tab.badge}</span>
                  ) : null}
                </button>
              );
            })}
          </div>
          {resolvedTab.subtitle ? (
            <p className="vibe-domain-subtitle" data-tooltip={resolvedTab.subtitle}>
              {resolvedTab.subtitle}
            </p>
          ) : null}
        </div>
      ) : null}

      <div
        className="vibe-domain-panel"
        role="tabpanel"
        id={activePanelDomId}
        aria-labelledby={activeTabDomId}
        data-vibe-domain-panel={resolvedTab.id}
      >
        {resolvedTab.render()}
      </div>
    </div>
  );
}
