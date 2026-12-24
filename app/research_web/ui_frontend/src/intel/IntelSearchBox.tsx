import React, { useEffect, useId, useMemo, useRef, useState } from 'react';

export type IntelSearchScope = 'discovery' | 'hot' | 'research' | 'calendar';

export const INTEL_SEARCH_HISTORY_STORAGE_KEY = 'rwb.intel.searchHistory.v1';
export const INTEL_SEARCH_HISTORY_MAX = 8;

function readIntelSearchStore(): Partial<Record<IntelSearchScope, string[]>> {
  if (typeof window === 'undefined') return {};
  try {
    const raw = window.localStorage.getItem(INTEL_SEARCH_HISTORY_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object'
      ? (parsed as Partial<Record<IntelSearchScope, string[]>>)
      : {};
  } catch {
    return {};
  }
}

export function readIntelSearchHistory(scope: IntelSearchScope): string[] {
  const list = readIntelSearchStore()[scope];
  if (!Array.isArray(list)) return [];
  return list
    .filter((item): item is string => typeof item === 'string')
    .map((item) => item.trim())
    .filter((item) => item.length > 0 && item.length <= 64)
    .slice(0, INTEL_SEARCH_HISTORY_MAX);
}

export function writeIntelSearchHistory(scope: IntelSearchScope, items: string[]): string[] {
  const next = items.slice(0, INTEL_SEARCH_HISTORY_MAX);
  if (typeof window !== 'undefined') {
    try {
      const store = readIntelSearchStore();
      store[scope] = next;
      window.localStorage.setItem(INTEL_SEARCH_HISTORY_STORAGE_KEY, JSON.stringify(store));
    } catch {
      // Ignore storage quota or private-mode restrictions.
    }
  }
  return next;
}

export function pushIntelSearchHistory(scope: IntelSearchScope, rawTerm: string): string[] {
  const term = String(rawTerm || '').trim();
  if (!term || term.length > 64) return readIntelSearchHistory(scope);
  const lower = term.toLowerCase();
  const prev = readIntelSearchHistory(scope);
  const next = [term, ...prev.filter((item) => item.toLowerCase() !== lower)].slice(
    0,
    INTEL_SEARCH_HISTORY_MAX,
  );
  return writeIntelSearchHistory(scope, next);
}

export function removeIntelSearchHistory(scope: IntelSearchScope, term: string): string[] {
  const lower = term.trim().toLowerCase();
  const next = readIntelSearchHistory(scope).filter((item) => item.toLowerCase() !== lower);
  return writeIntelSearchHistory(scope, next);
}

export function clearIntelSearchHistory(scope: IntelSearchScope): string[] {
  return writeIntelSearchHistory(scope, []);
}

export interface IntelSearchBoxProps {
  scope: IntelSearchScope;
  id?: string;
  value: string;
  placeholder: string;
  ariaLabel: string;
  dataDiscoveryQuery?: boolean;
  onChange: (nextValue: string) => void;
  onSubmit?: (term: string) => void;
}

export function IntelSearchBox({
  scope,
  id,
  value,
  placeholder,
  ariaLabel,
  dataDiscoveryQuery,
  onChange,
  onSubmit,
}: IntelSearchBoxProps) {
  const [history, setHistory] = useState<string[]>(() => readIntelSearchHistory(scope));
  const [open, setOpen] = useState(false);
  const [activeIdx, setActiveIdx] = useState(-1);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const commitTimerRef = useRef<number | null>(null);
  const listboxId = useId();

  useEffect(() => {
    setHistory(readIntelSearchHistory(scope));
    setOpen(false);
    setActiveIdx(-1);
  }, [scope]);

  useEffect(() => {
    if (commitTimerRef.current !== null) {
      window.clearTimeout(commitTimerRef.current);
      commitTimerRef.current = null;
    }
    const trimmed = String(value || '').trim();
    if (trimmed.length >= 2) {
      commitTimerRef.current = window.setTimeout(() => {
        setHistory(pushIntelSearchHistory(scope, trimmed));
        commitTimerRef.current = null;
      }, 1200);
    }
    return () => {
      if (commitTimerRef.current !== null) {
        window.clearTimeout(commitTimerRef.current);
        commitTimerRef.current = null;
      }
    };
  }, [scope, value]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) {
        setOpen(false);
        setActiveIdx(-1);
      }
    };
    window.addEventListener('pointerdown', onPointerDown);
    return () => window.removeEventListener('pointerdown', onPointerDown);
  }, [open]);

  const trimmedQuery = String(value || '').trim().toLowerCase();
  const visibleHistory = useMemo(() => {
    if (!trimmedQuery) return history;
    return history.filter((item) => item.toLowerCase().includes(trimmedQuery));
  }, [history, trimmedQuery]);

  const showPopover = open && visibleHistory.length > 0;

  const commitTerm = (term: string) => {
    const trimmed = String(term || '').trim();
    if (!trimmed) return;
    setHistory(pushIntelSearchHistory(scope, trimmed));
  };

  const selectTerm = (term: string) => {
    commitTerm(term);
    onChange(term);
    onSubmit?.(term);
    setOpen(false);
    setActiveIdx(-1);
  };

  return (
    <div
      ref={wrapRef}
      className={`rwb-wl-subnav-search${value ? ' has-value' : ''}`}
      data-intel-search-scope={scope}
    >
      <input
        ref={inputRef}
        id={id}
        type="search"
        data-discovery-query={dataDiscoveryQuery ? '' : undefined}
        value={value}
        aria-label={ariaLabel}
        aria-expanded={showPopover}
        aria-controls={showPopover ? listboxId : undefined}
        aria-autocomplete="list"
        placeholder={placeholder}
        onFocus={() => {
          setHistory(readIntelSearchHistory(scope));
          setOpen(true);
          setActiveIdx(-1);
        }}
        onClick={() => {
          setHistory(readIntelSearchHistory(scope));
          setOpen(true);
        }}
        onBlur={() => {
          if (String(value || '').trim().length >= 2) {
            commitTerm(value);
          }
          setOpen(false);
          setActiveIdx(-1);
        }}
        onChange={(e) => {
          onChange(e.currentTarget.value);
          setOpen(true);
          setActiveIdx(-1);
        }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' && visibleHistory.length > 0) {
            e.preventDefault();
            setOpen(true);
            setActiveIdx((prev) => (prev + 1) % visibleHistory.length);
            return;
          }
          if (e.key === 'ArrowUp' && visibleHistory.length > 0) {
            e.preventDefault();
            setOpen(true);
            setActiveIdx((prev) => (prev <= 0 ? visibleHistory.length - 1 : prev - 1));
            return;
          }
          if (e.key === 'Enter') {
            if (showPopover && activeIdx >= 0 && visibleHistory[activeIdx]) {
              e.preventDefault();
              selectTerm(visibleHistory[activeIdx]);
            } else if (String(value || '').trim().length >= 1) {
              e.preventDefault();
              commitTerm(value);
              onSubmit?.(value);
              setOpen(false);
              setActiveIdx(-1);
            }
            return;
          }
          if (e.key === 'Escape' && open) {
            e.preventDefault();
            e.stopPropagation();
            setOpen(false);
            setActiveIdx(-1);
          }
        }}
      />
      <button
        type="button"
        className="rwb-search-clear-btn"
        aria-label="清空搜索"
        tabIndex={-1}
        hidden={!value}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => {
          onChange('');
          setHistory(readIntelSearchHistory(scope));
          setOpen(true);
          setActiveIdx(-1);
          inputRef.current?.focus({ preventScroll: true });
        }}
      >
        ×
      </button>
      {showPopover ? (
        <div
          id={listboxId}
          className="rwb-intel-search-history"
          role="listbox"
          aria-label="最近搜索"
          data-intel-search-history={scope}
          onMouseDown={(e) => e.preventDefault()}
        >
          <div className="rwb-intel-search-history-head">
            <span>最近搜索</span>
            <button
              type="button"
              className="rwb-intel-search-history-clear"
              data-intel-search-history-clear=""
              onClick={() => {
                setHistory(clearIntelSearchHistory(scope));
                setOpen(false);
                setActiveIdx(-1);
              }}
            >
              清空
            </button>
          </div>
          <div className="rwb-intel-search-history-list">
            {visibleHistory.map((term, idx) => (
              <div
                key={term}
                role="option"
                aria-selected={idx === activeIdx}
                className={`rwb-intel-search-history-item${idx === activeIdx ? ' is-active' : ''}`}
              >
                <button
                  type="button"
                  className="rwb-intel-search-history-pick"
                  onMouseEnter={() => setActiveIdx(idx)}
                  onClick={() => selectTerm(term)}
                >
                  <span className="rwb-intel-search-history-text">{term}</span>
                </button>
                <button
                  type="button"
                  className="rwb-intel-search-history-remove"
                  aria-label={`删除历史记录 ${term}`}
                  title="删除"
                  onClick={(e) => {
                    e.stopPropagation();
                    const next = removeIntelSearchHistory(scope, term);
                    setHistory(next);
                    if (next.length === 0) setOpen(false);
                    setActiveIdx(-1);
                  }}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
