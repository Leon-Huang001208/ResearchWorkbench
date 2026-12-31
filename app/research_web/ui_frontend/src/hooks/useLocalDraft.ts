import { useCallback, useEffect, useRef, useState } from 'react';

export interface LocalDraftStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

interface StoredDraftEnvelope<T> {
  v: 1;
  savedAt: number;
  data: T;
}

export interface UseLocalDraftOptions<T> {
  /** Debounce delay in milliseconds before writing changes to storage. Defaults to 400. */
  debounceMs?: number;
  /** Disable reading/writing when false (e.g. while modal is closed). Defaults to true. */
  enabled?: boolean;
  /** Optional custom storage backend (defaults to safe globalThis.localStorage). */
  storage?: LocalDraftStorage | null;
  /** Optional predicate to treat empty drafts as clearable instead of persisting empty state. */
  isEmpty?: (value: T) => boolean;
  /** Optional callback invoked when `restoreDraft()` successfully recovers a stored draft. */
  onRestore?: (value: T) => void;
}

export interface UseLocalDraftResult<T> {
  hasDraft: boolean;
  draftValue: T | null;
  savedAt: number | null;
  restoreDraft: () => T | null;
  clearDraft: () => void;
  saveDraftNow: (nextValue?: T) => boolean;
}

function resolveDefaultStorage(): LocalDraftStorage | null {
  try {
    const candidate =
      typeof globalThis !== 'undefined' && 'localStorage' in globalThis
        ? (globalThis as { localStorage?: LocalDraftStorage }).localStorage
        : null;
    if (
      candidate &&
      typeof candidate.getItem === 'function' &&
      typeof candidate.setItem === 'function' &&
      typeof candidate.removeItem === 'function'
    ) {
      return candidate;
    }
  } catch {
    // Private browsing or blocked storage access
  }
  return null;
}

function safeReadEnvelope<T>(
  storage: LocalDraftStorage | null,
  storageKey: string,
): StoredDraftEnvelope<T> | null {
  if (!storage || !storageKey) return null;
  try {
    const raw = storage.getItem(storageKey);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as unknown;
    if (
      parsed &&
      typeof parsed === 'object' &&
      (parsed as Partial<StoredDraftEnvelope<T>>).v === 1 &&
      'data' in parsed
    ) {
      const env = parsed as StoredDraftEnvelope<T>;
      return {
        v: 1,
        savedAt: typeof env.savedAt === 'number' && Number.isFinite(env.savedAt) ? env.savedAt : Date.now(),
        data: env.data,
      };
    }
    return {
      v: 1,
      savedAt: Date.now(),
      data: parsed as T,
    };
  } catch {
    // Corrupt JSON or blocked storage: safely purge unreadable entry
    try {
      storage.removeItem(storageKey);
    } catch {
      // Ignore cleanup failures
    }
    return null;
  }
}

function safeWriteEnvelope<T>(
  storage: LocalDraftStorage | null,
  storageKey: string,
  value: T,
): StoredDraftEnvelope<T> | null {
  if (!storage || !storageKey) return null;
  const envelope: StoredDraftEnvelope<T> = {
    v: 1,
    savedAt: Date.now(),
    data: value,
  };
  try {
    storage.setItem(storageKey, JSON.stringify(envelope));
    return envelope;
  } catch {
    // QuotaExceededError, SecurityError, or circular serialization failure
    return null;
  }
}

function safeRemoveKey(storage: LocalDraftStorage | null, storageKey: string): void {
  if (!storage || !storageKey) return;
  try {
    storage.removeItem(storageKey);
  } catch {
    // Ignore storage removal errors in private/read-only mode
  }
}

function defaultIsEmpty(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === 'string') return value.trim().length === 0;
  return false;
}

/**
 * Safe `localStorage`-backed auto-save draft hook with debounce, `hasDraft`,
 * `restoreDraft`, `clearDraft`, and full quota/private-mode `try/catch` safety.
 */
export function useLocalDraft<T>(
  storageKey: string,
  value: T,
  options: UseLocalDraftOptions<T> = {},
): UseLocalDraftResult<T> {
  const {
    debounceMs = 400,
    enabled = true,
    storage: customStorage,
    isEmpty = defaultIsEmpty,
    onRestore,
  } = options;

  const storageRef = useRef<LocalDraftStorage | null>(null);
  storageRef.current = customStorage !== undefined ? customStorage : resolveDefaultStorage();

  const onRestoreRef = useRef(onRestore);
  onRestoreRef.current = onRestore;

  const isEmptyRef = useRef(isEmpty);
  isEmptyRef.current = isEmpty;

  const latestValueRef = useRef(value);
  latestValueRef.current = value;

  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mountedKeyRef = useRef<string | null>(null);

  const [draftState, setDraftState] = useState<{
    hasDraft: boolean;
    draftValue: T | null;
    savedAt: number | null;
  }>(() => {
    if (!enabled || !storageKey) {
      return { hasDraft: false, draftValue: null, savedAt: null };
    }
    const existing = safeReadEnvelope<T>(
      customStorage !== undefined ? customStorage : resolveDefaultStorage(),
      storageKey,
    );
    if (!existing || isEmpty(existing.data)) {
      return { hasDraft: false, draftValue: null, savedAt: null };
    }
    return {
      hasDraft: true,
      draftValue: existing.data,
      savedAt: existing.savedAt,
    };
  });

  // Re-read stored draft whenever storageKey or enabled toggles
  useEffect(() => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (!enabled || !storageKey) {
      mountedKeyRef.current = null;
      setDraftState({ hasDraft: false, draftValue: null, savedAt: null });
      return;
    }
    const existing = safeReadEnvelope<T>(storageRef.current, storageKey);
    if (existing && !isEmptyRef.current(existing.data)) {
      setDraftState({
        hasDraft: true,
        draftValue: existing.data,
        savedAt: existing.savedAt,
      });
    } else {
      setDraftState({ hasDraft: false, draftValue: null, savedAt: null });
    }
    mountedKeyRef.current = storageKey;
  }, [storageKey, enabled]);

  // Debounced auto-save when `value` changes (skipping initial mount so pre-existing drafts aren't overwritten by initial empty form state)
  const initialMountRef = useRef(true);
  const prevKeyRef = useRef(storageKey);

  useEffect(() => {
    if (!enabled || !storageKey) return;
    if (prevKeyRef.current !== storageKey) {
      prevKeyRef.current = storageKey;
      initialMountRef.current = true;
      return;
    }
    if (initialMountRef.current) {
      initialMountRef.current = false;
      return;
    }

    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }

    const delay = Math.max(0, Number.isFinite(debounceMs) ? debounceMs : 400);
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      if (isEmptyRef.current(value)) {
        safeRemoveKey(storageRef.current, storageKey);
        setDraftState({ hasDraft: false, draftValue: null, savedAt: null });
        return;
      }
      const written = safeWriteEnvelope(storageRef.current, storageKey, value);
      if (written) {
        setDraftState({
          hasDraft: true,
          draftValue: written.data,
          savedAt: written.savedAt,
        });
      }
    }, delay);

    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [storageKey, value, debounceMs, enabled]);

  const clearDraft = useCallback(() => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    safeRemoveKey(storageRef.current, storageKey);
    setDraftState({ hasDraft: false, draftValue: null, savedAt: null });
  }, [storageKey]);

  const restoreDraft = useCallback((): T | null => {
    if (!enabled || !storageKey) return null;
    const existing = safeReadEnvelope<T>(storageRef.current, storageKey);
    if (!existing || isEmptyRef.current(existing.data)) {
      setDraftState({ hasDraft: false, draftValue: null, savedAt: null });
      return null;
    }
    setDraftState({
      hasDraft: true,
      draftValue: existing.data,
      savedAt: existing.savedAt,
    });
    onRestoreRef.current?.(existing.data);
    return existing.data;
  }, [storageKey, enabled]);

  const saveDraftNow = useCallback(
    (nextValue?: T): boolean => {
      if (!enabled || !storageKey) return false;
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      const target = nextValue !== undefined ? nextValue : latestValueRef.current;
      if (isEmptyRef.current(target)) {
        safeRemoveKey(storageRef.current, storageKey);
        setDraftState({ hasDraft: false, draftValue: null, savedAt: null });
        return false;
      }
      const written = safeWriteEnvelope(storageRef.current, storageKey, target);
      if (!written) return false;
      setDraftState({
        hasDraft: true,
        draftValue: written.data,
        savedAt: written.savedAt,
      });
      return true;
    },
    [storageKey, enabled],
  );

  return {
    hasDraft: draftState.hasDraft,
    draftValue: draftState.draftValue,
    savedAt: draftState.savedAt,
    restoreDraft,
    clearDraft,
    saveDraftNow,
  };
}
