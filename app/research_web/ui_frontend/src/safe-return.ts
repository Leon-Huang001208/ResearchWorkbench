/**
 * R30.5C Safe Return-to-Paragraph Navigation.
 *
 * When a researcher leaves an active business document (e.g. a weekly report paragraph)
 * to fix an upstream data/channel issue in Management, we persist a structured anchor:
 *   { route, documentId, paragraphId, versionHash, hasUnsavedDraft }
 *
 * On return, we ALWAYS compare `versionHash` first:
 *   - If unchanged and no unsaved draft -> direct restore to paragraph
 *   - If unchanged and unsaved draft exists -> restore paragraph with draft preserved
 *   - If versionHash changed -> prompt diff/comparison modal; NEVER silently overwrite unsaved edits!
 */

import type { StorageLike } from './device-prefs';

export interface SafeReturnAnchor {
  route: string;
  documentId: string;
  paragraphId: string;
  versionHash: string;
  hasUnsavedDraft: boolean;
  sourceLabel?: string;
  draftSnippet?: string;
  targetManagementRoute?: string;
  createdAt: string;
}

export interface CurrentDocumentSnapshot {
  versionHash: string;
  currentContent?: string;
  draftContent?: string;
}

export interface SafeReturnDecision {
  action: 'restore_direct' | 'restore_with_draft_preserved' | 'prompt_diff';
  versionChanged: boolean;
  requiresDiffReview: boolean;
  preserveUnsavedDraft: boolean;
  overwriteAllowed: false;
  returnHref: string;
  documentId: string;
  paragraphId: string;
  baseVersionHash: string;
  currentVersionHash: string;
  reason: string;
}

export const SAFE_RETURN_STORAGE_KEY = 'rwb.safe_return_anchor.v1';
export const SAFE_RETURN_CHANGE_EVENT = 'rwb-safe-return-change';

function defaultSessionStorage(): StorageLike | null {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) return window.sessionStorage;
    if (typeof window !== 'undefined' && window.localStorage) return window.localStorage;
    return null;
  } catch {
    return null;
  }
}

function emitSafeReturnChange(anchor: SafeReturnAnchor | null): void {
  try {
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      window.dispatchEvent(new CustomEvent(SAFE_RETURN_CHANGE_EVENT, { detail: { anchor } }));
    }
  } catch {
    /* ignore in headless environments */
  }
}

function sanitizeReturnRoute(route: string): string {
  const trimmed = String(route || '').trim();
  if (!trimmed) return '#/reports';
  if (trimmed.startsWith('#/')) return trimmed;
  if (trimmed.startsWith('/')) return `#${trimmed}`;
  return `#/${trimmed.replace(/^#+/, '')}`;
}

export function saveSafeReturnAnchor(
  anchor: Omit<SafeReturnAnchor, 'createdAt'> & { createdAt?: string },
  storage: StorageLike | null = defaultSessionStorage(),
): SafeReturnAnchor {
  const normalized: SafeReturnAnchor = {
    route: sanitizeReturnRoute(anchor.route),
    documentId: String(anchor.documentId || '').trim(),
    paragraphId: String(anchor.paragraphId || '').trim(),
    versionHash: String(anchor.versionHash || '').trim(),
    hasUnsavedDraft: Boolean(anchor.hasUnsavedDraft),
    sourceLabel: anchor.sourceLabel ? String(anchor.sourceLabel).trim() : undefined,
    draftSnippet: anchor.draftSnippet ? String(anchor.draftSnippet) : undefined,
    targetManagementRoute: anchor.targetManagementRoute ? sanitizeReturnRoute(anchor.targetManagementRoute) : undefined,
    createdAt: anchor.createdAt || new Date().toISOString(),
  };
  try {
    storage?.setItem(SAFE_RETURN_STORAGE_KEY, JSON.stringify(normalized));
  } catch {
    /* ignore storage errors */
  }
  emitSafeReturnChange(normalized);
  return normalized;
}

export function readSafeReturnAnchor(
  storage: StorageLike | null = defaultSessionStorage(),
): SafeReturnAnchor | null {
  try {
    const raw = storage?.getItem(SAFE_RETURN_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SafeReturnAnchor>;
    if (
      !parsed ||
      typeof parsed.route !== 'string' ||
      typeof parsed.documentId !== 'string' ||
      typeof parsed.paragraphId !== 'string' ||
      typeof parsed.versionHash !== 'string'
    ) {
      return null;
    }
    return {
      route: sanitizeReturnRoute(parsed.route),
      documentId: parsed.documentId,
      paragraphId: parsed.paragraphId,
      versionHash: parsed.versionHash,
      hasUnsavedDraft: Boolean(parsed.hasUnsavedDraft),
      sourceLabel: typeof parsed.sourceLabel === 'string' ? parsed.sourceLabel : undefined,
      draftSnippet: typeof parsed.draftSnippet === 'string' ? parsed.draftSnippet : undefined,
      targetManagementRoute:
        typeof parsed.targetManagementRoute === 'string' ? sanitizeReturnRoute(parsed.targetManagementRoute) : undefined,
      createdAt: typeof parsed.createdAt === 'string' ? parsed.createdAt : new Date(0).toISOString(),
    };
  } catch {
    return null;
  }
}

export function clearSafeReturnAnchor(
  storage: StorageLike | null = defaultSessionStorage(),
): void {
  try {
    if (storage?.removeItem) {
      storage.removeItem(SAFE_RETURN_STORAGE_KEY);
    } else {
      storage?.setItem(SAFE_RETURN_STORAGE_KEY, '');
    }
  } catch {
    /* ignore storage errors */
  }
  emitSafeReturnChange(null);
}

export function buildReturnHref(anchor: Pick<SafeReturnAnchor, 'route' | 'documentId' | 'paragraphId'>): string {
  const base = sanitizeReturnRoute(anchor.route);
  const [pathPart, queryPart = ''] = base.split('?');
  const params = new URLSearchParams(queryPart);
  if (anchor.paragraphId) params.set('paragraph', anchor.paragraphId);
  if (anchor.documentId && !params.has('doc')) params.set('doc', anchor.documentId);
  const qs = params.toString();
  return qs ? `${pathPart}?${qs}` : pathPart;
}

export function jumpToManagementWithReturnAnchor(
  anchor: Omit<SafeReturnAnchor, 'createdAt' | 'targetManagementRoute'> & { createdAt?: string },
  managementHref: string,
  options: {
    storage?: StorageLike | null;
    navigate?: (href: string) => void;
  } = {},
): SafeReturnAnchor {
  const targetHref = sanitizeReturnRoute(managementHref);
  const saved = saveSafeReturnAnchor(
    {
      ...anchor,
      targetManagementRoute: targetHref,
    },
    options.storage,
  );
  if (options.navigate) {
    options.navigate(targetHref);
  } else if (typeof window !== 'undefined' && window.location) {
    window.location.hash = targetHref;
  }
  return saved;
}

/**
 * Evaluate safe return from Management back to the originating business paragraph.
 * Always compares versionHash first and NEVER allows silently overwriting unsaved edits.
 */
export function evaluateSafeReturn(
  anchor: SafeReturnAnchor,
  currentDoc: CurrentDocumentSnapshot,
): SafeReturnDecision {
  const baseHash = String(anchor.versionHash || '').trim();
  const liveHash = String(currentDoc.versionHash || '').trim();
  const versionChanged = Boolean(baseHash && liveHash && baseHash !== liveHash);
  const returnHref = buildReturnHref(anchor);

  if (versionChanged) {
    return {
      action: 'prompt_diff',
      versionChanged: true,
      requiresDiffReview: true,
      preserveUnsavedDraft: Boolean(anchor.hasUnsavedDraft),
      overwriteAllowed: false,
      returnHref,
      documentId: anchor.documentId,
      paragraphId: anchor.paragraphId,
      baseVersionHash: baseHash,
      currentVersionHash: liveHash,
      reason: anchor.hasUnsavedDraft
        ? '目标文档版本已更新且本地存在未保存草稿，需先对比差异再决定合并，不会静默覆盖未保存内容。'
        : '目标文档版本已更新，请先对比最新修订后再定位回原段落。',
    };
  }

  if (anchor.hasUnsavedDraft) {
    return {
      action: 'restore_with_draft_preserved',
      versionChanged: false,
      requiresDiffReview: false,
      preserveUnsavedDraft: true,
      overwriteAllowed: false,
      returnHref,
      documentId: anchor.documentId,
      paragraphId: anchor.paragraphId,
      baseVersionHash: baseHash,
      currentVersionHash: liveHash || baseHash,
      reason: '文档版本一致，已保留本地未保存草稿并定位回原段落。',
    };
  }

  return {
    action: 'restore_direct',
    versionChanged: false,
    requiresDiffReview: false,
    preserveUnsavedDraft: false,
    overwriteAllowed: false,
    returnHref,
    documentId: anchor.documentId,
    paragraphId: anchor.paragraphId,
    baseVersionHash: baseHash,
    currentVersionHash: liveHash || baseHash,
    reason: '文档版本一致，可直接返回原段落。',
  };
}
