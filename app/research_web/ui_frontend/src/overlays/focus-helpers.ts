export const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

export interface CapturedFocusTarget {
  element: HTMLElement | null;
  fallbackSelectors: string[];
}

export function escapeAttrValue(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/"/g, '\\"');
}

export function collectSecondaryFocusSelectors(el: HTMLElement): string[] {
  const fallbackSelectors: string[] = [];
  const ds = el.dataset;
  if (ds?.scenarioOpen !== undefined) {
    fallbackSelectors.push(
      ds.scenarioOpen
        ? `[data-scenario-open="${escapeAttrValue(ds.scenarioOpen)}"]`
        : '[data-scenario-open]',
    );
  }
  if (ds?.openScenarios !== undefined) {
    fallbackSelectors.push(
      ds.openScenarios
        ? `[data-open-scenarios="${escapeAttrValue(ds.openScenarios)}"]`
        : '[data-open-scenarios]',
    );
  }
  if (ds?.workbenchHandoff !== undefined) {
    fallbackSelectors.push(
      ds.workbenchHandoff
        ? `[data-workbench-handoff="${escapeAttrValue(ds.workbenchHandoff)}"]`
        : '[data-workbench-handoff]',
    );
  }
  if (ds?.packConfigure) {
    fallbackSelectors.push(`[data-pack-configure="${escapeAttrValue(ds.packConfigure)}"]`);
  }
  if (ds?.navProjectMenu) {
    fallbackSelectors.push(`[data-nav-project-menu="${escapeAttrValue(ds.navProjectMenu)}"]`);
  }
  if (ds?.navProjectCreate !== undefined) {
    fallbackSelectors.push('[data-nav-project-create]');
  }
  if (ds?.sessionMenu) {
    fallbackSelectors.push(`[data-session-menu="${escapeAttrValue(ds.sessionMenu)}"]`);
  }
  if (ds?.renameHistory) {
    fallbackSelectors.push(`[data-rename-history="${escapeAttrValue(ds.renameHistory)}"]`);
  }
  if (ds?.deleteHistory) {
    fallbackSelectors.push(`[data-delete-history="${escapeAttrValue(ds.deleteHistory)}"]`);
  }
  if (ds?.purgeSession) {
    fallbackSelectors.push(`[data-purge-session="${escapeAttrValue(ds.purgeSession)}"]`);
  }
  if (el.id) {
    fallbackSelectors.push(`[id="${escapeAttrValue(el.id)}"]`);
  }
  return fallbackSelectors;
}

export function appendSessionFallbackSelectors(
  captured: CapturedFocusTarget,
  sessionId: string | undefined,
  extraSelectors: Array<string | undefined>,
): CapturedFocusTarget {
  const seen = new Set(captured.fallbackSelectors);
  const pushUnique = (sel?: string) => {
    if (!sel || seen.has(sel)) return;
    seen.add(sel);
    captured.fallbackSelectors.push(sel);
  };
  for (const sel of extraSelectors) pushUnique(sel);
  if (sessionId) {
    pushUnique(`[data-session-menu="${escapeAttrValue(sessionId)}"]`);
  }
  return captured;
}

export function isFocusableElement(node: HTMLElement | null): node is HTMLElement {
  if (!node || node.isConnected === false || typeof node.focus !== 'function') return false;
  if (typeof document !== 'undefined' && (node === document.body || node === document.documentElement)) {
    return false;
  }
  if ((node as HTMLButtonElement).disabled || node.hasAttribute?.('disabled')) return false;
  let cur: HTMLElement | null = node;
  while (cur) {
    if (cur.inert || cur.hasAttribute?.('inert') || cur.hasAttribute?.('hidden')) return false;
    cur = cur.parentElement;
  }
  return true;
}

export function resolveCapturedFocusTarget(captured: CapturedFocusTarget | null): HTMLElement | null {
  if (!captured || typeof document === 'undefined') return null;
  if (isFocusableElement(captured.element)) return captured.element;
  for (const selector of captured.fallbackSelectors) {
    const candidate = document.querySelector<HTMLElement>(selector);
    if (isFocusableElement(candidate)) return candidate;
  }
  return null;
}
