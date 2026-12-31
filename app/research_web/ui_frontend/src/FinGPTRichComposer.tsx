import React, {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { Button } from './components';
import type { InlineTokenPayload } from './fingpt-m2-types';
import { useLocalDraft, type LocalDraftStorage } from './hooks/useLocalDraft';
import {
  ASOF_INVALID_ERROR,
  detectActiveTriggerInText,
  findInvalidAsOfError,
  getAsOfPresets,
  isDraftSegmentsEmpty,
  normalizeSegments,
  parseAsOfDate,
  processLiveAsOfInSegments,
  replaceTriggerWithToken,
  resolveTickerAssetType,
  segmentsSignature,
  serializeComposerSegments,
  type ActiveTrigger,
  type AsOfPreset,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
  type SerializedComposer,
} from './fingpt/composer/composerSegments';
import {
  detectLiveComposingTrigger,
  detectTriggerFromCaret,
  insertPlainTextAtSelection,
  placeCaretAfterSegment,
  placeCaretAtEnd,
  tryRemoveAdjacentDomToken,
} from './fingpt/composer/composerDomSelection';
import {
  InlineTokenFlow,
  InlineTokenGlyph,
  InlineTokenPill,
} from './fingpt/composer/InlineTokenDisplay';
import { buildTokenDomElement, parseDomToSegments } from './fingpt/composer/tokenDom';

export {
  ASOF_INVALID_ERROR,
  detectActiveTriggerInText,
  findInvalidAsOfError,
  getAsOfPresets,
  InlineTokenFlow,
  InlineTokenGlyph,
  InlineTokenPill,
  normalizeSegments,
  parseAsOfDate,
  processLiveAsOfInSegments,
  replaceTriggerWithToken,
  resolveTickerAssetType,
  serializeComposerSegments,
};
export type {
  ActiveTrigger,
  AsOfPreset,
  ComposerSegment,
  FinGPTRichComposerHandle,
  SerializedComposer,
};

export interface FinGPTRichComposerProps {
  segments: ComposerSegment[];
  placeholder: string;
  disabled?: boolean;
  draftKey?: string;
  sessionId?: string | null;
  onSegmentsChange: (
    next: ComposerSegment[],
    meta: {
      trigger: ActiveTrigger | null;
      convertedAsOfDate?: string;
      liveAsOfError?: string;
    },
  ) => void;
  onLiveTriggerChange?: (trigger: ActiveTrigger | null) => void;
  onPasteFiles?: (files: File[]) => void;
  onKeyDown?: (event: React.KeyboardEvent<HTMLDivElement>) => void;
  onSubmit?: () => void;
  onAsOfTokenRemoved?: () => void;
  editingQuoteId?: string | null;
  onClickQuoteToken?: (token: InlineTokenPayload, el: HTMLElement) => void;
}

const DRAFT_BAR_STYLE: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: 'var(--space-2)',
  padding: '0 var(--space-1)',
  fontSize: 'var(--text-xs)',
  color: 'var(--muted)',
};

const EMPTY_DRAFT_SEGMENTS: ComposerSegment[] = [];

function resolveComposerDraftStorage(): LocalDraftStorage | null {
  try {
    if (typeof window === 'undefined') return null;
    const candidate = (window as { localStorage?: LocalDraftStorage }).localStorage;
    if (
      candidate &&
      typeof candidate.getItem === 'function' &&
      typeof candidate.setItem === 'function' &&
      typeof candidate.removeItem === 'function'
    ) {
      return candidate;
    }
  } catch {
    // Private mode or blocked storage access
  }
  return null;
}

function hasBrowserDomLifecycle(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof (window as unknown as { MutationObserver?: unknown }).MutationObserver === 'function'
  );
}

export const FinGPTRichComposer = forwardRef<FinGPTRichComposerHandle, FinGPTRichComposerProps>(
  function FinGPTRichComposer(
    {
      segments,
      placeholder,
      disabled = false,
      draftKey,
      sessionId,
      onSegmentsChange,
      onLiveTriggerChange,
      onPasteFiles,
      onKeyDown,
      onSubmit,
      onAsOfTokenRemoved,
      editingQuoteId,
      onClickQuoteToken,
    },
    ref,
  ) {
    const editorRef = useRef<HTMLDivElement>(null);
    const composingRef = useRef(false);
    const lastDomSigRef = useRef('');
    const lastShimValueRef = useRef('');
    const pendingCaretAfterIndexRef = useRef<number | null>(null);
    const segmentsRef = useRef<ComposerSegment[]>(segments);
    segmentsRef.current = segments;

    const onSegmentsChangeRef = useRef(onSegmentsChange);
    onSegmentsChangeRef.current = onSegmentsChange;

    const resolvedDraftKey = useMemo(() => {
      if (typeof draftKey === 'string') return draftKey.trim();
      return `rwb:fingpt-composer-draft:${sessionId || 'default'}`;
    }, [draftKey, sessionId]);
    const draftStorage = useMemo(() => resolveComposerDraftStorage(), []);
    const useDebouncedDraft = useMemo(() => hasBrowserDomLifecycle(), []);
    const draftEnabled = Boolean(resolvedDraftKey && draftStorage);

    const [restoredDraftVisible, setRestoredDraftVisible] = useState(false);

    const { restoreDraft, clearDraft, saveDraftNow } = useLocalDraft<ComposerSegment[]>(
      resolvedDraftKey,
      useDebouncedDraft ? segments : EMPTY_DRAFT_SEGMENTS,
      {
        debounceMs: 400,
        enabled: draftEnabled,
        storage: draftStorage,
        isEmpty: isDraftSegmentsEmpty,
      },
    );

    const syncDraftMountedRef = useRef(false);
    const syncDraftPrevKeyRef = useRef(resolvedDraftKey);
    useEffect(() => {
      if (useDebouncedDraft || !draftEnabled) return;
      if (syncDraftPrevKeyRef.current !== resolvedDraftKey) {
        syncDraftPrevKeyRef.current = resolvedDraftKey;
        syncDraftMountedRef.current = false;
        return;
      }
      if (!syncDraftMountedRef.current) {
        syncDraftMountedRef.current = true;
        return;
      }
      saveDraftNow(segments);
    }, [useDebouncedDraft, draftEnabled, resolvedDraftKey, segments, saveDraftNow]);

    const prevDraftKeyRef = useRef(resolvedDraftKey);
    const wasNonEmptyRef = useRef(!isDraftSegmentsEmpty(segments));

    // Auto-restore a stored non-empty draft on mount or session/draftKey switch when composer is empty
    useEffect(() => {
      prevDraftKeyRef.current = resolvedDraftKey;
      if (!draftEnabled) {
        setRestoredDraftVisible(false);
        return;
      }
      if (!isDraftSegmentsEmpty(segmentsRef.current)) {
        setRestoredDraftVisible(false);
        return;
      }
      const restored = restoreDraft();
      if (Array.isArray(restored) && !isDraftSegmentsEmpty(restored)) {
        const normalized = normalizeSegments(restored);
        if (!isDraftSegmentsEmpty(normalized)) {
          wasNonEmptyRef.current = true;
          onSegmentsChangeRef.current(normalized, { trigger: null });
          setRestoredDraftVisible(true);
          return;
        }
      }
      setRestoredDraftVisible(false);
    }, [resolvedDraftKey, draftEnabled, restoreDraft]);

    // Immediately clear persisted draft if non-empty segments are cleared under the same key (e.g., external Send button)
    useEffect(() => {
      if (prevDraftKeyRef.current !== resolvedDraftKey) {
        prevDraftKeyRef.current = resolvedDraftKey;
        wasNonEmptyRef.current = !isDraftSegmentsEmpty(segments);
        return;
      }
      const nowEmpty = isDraftSegmentsEmpty(segments);
      if (wasNonEmptyRef.current && nowEmpty) {
        clearDraft();
        setRestoredDraftVisible(false);
      }
      wasNonEmptyRef.current = !nowEmpty;
    }, [segments, resolvedDraftKey, clearDraft]);

    const handleClearDraft = useCallback(() => {
      clearDraft();
      setRestoredDraftVisible(false);
      wasNonEmptyRef.current = false;
      onSegmentsChangeRef.current([], { trigger: null });
      const el = editorRef.current;
      if (el) {
        el.focus();
        placeCaretAtEnd(el);
      }
    }, [clearDraft]);

    const syncDomFromSegments = (
      nextSegs: ComposerSegment[],
      caretAfterIdx: number | null = null,
    ) => {
      const el = editorRef.current;
      if (!el || composingRef.current) return;
      const normalized = normalizeSegments(nextSegs);
      const sig = segmentsSignature(normalized);
      const serialized = serializeComposerSegments(normalized);
      (el as unknown as { _value?: string })._value = serialized.plainText;
      lastShimValueRef.current = serialized.plainText;

      if (sig === lastDomSigRef.current && caretAfterIdx === null) return;
      const doc = el.ownerDocument;
      while (el.firstChild) {
        el.removeChild(el.firstChild);
      }
      for (const seg of normalized) {
        if (seg.kind === 'text') {
          el.appendChild(doc.createTextNode(seg.text || ''));
        } else {
          el.appendChild(buildTokenDomElement(doc, seg, editingQuoteId));
        }
      }
      lastDomSigRef.current = sig;

      if (caretAfterIdx !== null) {
        placeCaretAfterSegment(el, caretAfterIdx);
      }
    };

    useLayoutEffect(() => {
      const targetIdx = pendingCaretAfterIndexRef.current;
      pendingCaretAfterIndexRef.current = null;
      syncDomFromSegments(segments, targetIdx);
    }, [segments]);

    useEffect(() => {
      const el = editorRef.current;
      if (!el) return;
      const quoteEls = el.querySelectorAll('[data-inline-token="quote"]');
      quoteEls.forEach((node) => {
        const htmlEl = node as HTMLElement;
        const tid = htmlEl.getAttribute('data-token-id');
        if (editingQuoteId && tid === editingQuoteId) {
          htmlEl.setAttribute('data-editing', 'true');
        } else {
          htmlEl.removeAttribute('data-editing');
        }
      });
    }, [editingQuoteId, segments]);

    const emitUpdatedSegments = (rawSegs: ComposerSegment[], hadAsOfBefore: boolean) => {
      const processed = processLiveAsOfInSegments(rawSegs);
      const hasAsOfNow = processed.segments.some((s) => s.kind === 'asof');
      if (hadAsOfBefore && !hasAsOfNow) {
        onAsOfTokenRemoved?.();
      }
      if (processed.convertedDate) {
        const idx = processed.segments.findIndex((s) => s.kind === 'asof');
        if (idx >= 0) pendingCaretAfterIndexRef.current = idx + 1;
      }
      const trigger = processed.convertedDate
        ? null
        : detectTriggerFromCaret(editorRef.current, processed.segments);
      onSegmentsChange(processed.segments, {
        trigger,
        ...(processed.convertedDate ? { convertedAsOfDate: processed.convertedDate } : {}),
        ...(processed.liveError ? { liveAsOfError: processed.liveError } : {}),
      });
    };

    const readDomAndEmit = () => {
      const el = editorRef.current;
      if (!el) return;
      const hadAsOfBefore = segmentsRef.current.some((s) => s.kind === 'asof');
      const domSegs = parseDomToSegments(el);
      if (domSegs.length === 0 && el.childNodes.length > 0) {
        while (el.firstChild) el.removeChild(el.firstChild);
      }
      const domSig = segmentsSignature(domSegs);
      const shimVal = (el as unknown as { _value?: string })._value;
      const shimChanged =
        typeof shimVal === 'string' &&
        shimVal !== lastShimValueRef.current &&
        domSig === lastDomSigRef.current;

      if (shimChanged) {
        lastShimValueRef.current = shimVal;
        const existingTokens = segmentsRef.current.filter((s) => s.kind !== 'text');
        const nextSegs = normalizeSegments([
          ...existingTokens,
          ...(shimVal ? [{ kind: 'text' as const, text: shimVal }] : []),
        ]);
        emitUpdatedSegments(nextSegs, hadAsOfBefore);
        return;
      }

      if (domSig === lastDomSigRef.current) return;

      lastDomSigRef.current = domSig;
      const serialized = serializeComposerSegments(domSegs);
      (el as unknown as { _value?: string })._value = serialized.plainText;
      lastShimValueRef.current = serialized.plainText;
      emitUpdatedSegments(domSegs, hadAsOfBefore);
    };

    useImperativeHandle(ref, () => ({
      focus: () => {
        const el = editorRef.current;
        if (!el) return;
        el.focus();
        placeCaretAtEnd(el);
      },
      insertToken: (token, trigger) => {
        const wasComposing = composingRef.current;
        const baseSegs =
          wasComposing && editorRef.current
            ? parseDomToSegments(editorRef.current)
            : segmentsRef.current;
        composingRef.current = false;
        editorRef.current?.removeAttribute?.('data-composing');
        if (wasComposing) lastDomSigRef.current = '';
        const nextSegs = replaceTriggerWithToken(baseSegs, token, trigger);
        const insertedIdx = nextSegs.findIndex(
          (s) => s.kind === token.kind && (token.id ? s.id === token.id : true),
        );
        pendingCaretAfterIndexRef.current = insertedIdx >= 0 ? insertedIdx + 1 : nextSegs.length;
        onSegmentsChange(nextSegs, { trigger: null });
        requestAnimationFrame(() => {
          editorRef.current?.focus();
        });
      },
      getElement: () => editorRef.current,
      clear: () => {
        clearDraft();
        setRestoredDraftVisible(false);
        wasNonEmptyRef.current = false;
        lastDomSigRef.current = '';
        const el = editorRef.current;
        if (el) {
          while (el.firstChild) el.removeChild(el.firstChild);
          (el as unknown as { _value?: string })._value = '';
          lastShimValueRef.current = '';
        }
        onSegmentsChangeRef.current([], { trigger: null });
      },
    }));

    const handleBackspaceOrDelete = (event: React.KeyboardEvent<HTMLDivElement>): boolean => {
      const el = editorRef.current;
      if (!el) return false;
      const hadAsOfBefore = segmentsRef.current.some((s) => s.kind === 'asof');

      if (typeof window !== 'undefined' && typeof window.getSelection === 'function') {
        const sel = window.getSelection();
        if (sel && sel.rangeCount > 0 && sel.isCollapsed) {
          if (tryRemoveAdjacentDomToken(el, event.key as 'Backspace' | 'Delete')) {
            event.preventDefault();
            readDomAndEmit();
            return true;
          }
          return false;
        }
      }

      // Shim fallback (no Selection API): single Backspace removes trailing atomic token
      if (event.key === 'Backspace') {
        const cur = [...segmentsRef.current];
        while (cur.length > 0 && cur.at(-1)?.kind === 'text' && !(cur.at(-1)?.text || '').trim()) {
          cur.pop();
        }
        if (cur.length > 0 && cur.at(-1)?.kind !== 'text') {
          event.preventDefault();
          cur.pop();
          emitUpdatedSegments(cur, hadAsOfBefore);
          return true;
        }
      }
      return false;
    };

    const handlePaste = (event: React.ClipboardEvent<HTMLDivElement>) => {
      const items = Array.from(event.clipboardData?.items || []);
      const pastedFiles: File[] = [];
      for (const item of items) {
        if (item.kind === 'file') {
          const f = item.getAsFile();
          if (f) pastedFiles.push(f);
        }
      }
      if (!pastedFiles.length && event.clipboardData?.files?.length) {
        pastedFiles.push(...Array.from(event.clipboardData.files));
      }
      if (pastedFiles.length) {
        event.preventDefault();
        event.stopPropagation();
        onPasteFiles?.(pastedFiles);
        return;
      }

      const plain = event.clipboardData?.getData?.('text/plain');
      if (typeof plain !== 'string') return;
      event.preventDefault();
      const el = editorRef.current;
      if (!el) return;
      if (insertPlainTextAtSelection(el, plain)) {
        readDomAndEmit();
        return;
      }
      const next = normalizeSegments([...segmentsRef.current, { kind: 'text', text: plain }]);
      emitUpdatedSegments(next, segmentsRef.current.some((s) => s.kind === 'asof'));
    };

    const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
      const isIme = Boolean(
        composingRef.current || event.nativeEvent?.isComposing || event.keyCode === 229,
      );
      if (isIme) return;

      onKeyDown?.(event);
      if (event.defaultPrevented) return;

      if (event.key === 'Backspace' || event.key === 'Delete') {
        if (handleBackspaceOrDelete(event)) return;
      }

      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        event.stopPropagation();
        clearDraft();
        setRestoredDraftVisible(false);
        onSubmit?.();
      }
    };

    // Keep native DOM listeners for `change` and `compositionstart`/`compositionend`
    // so both real browsers and minimal unit-test DOM shims behave identically.
    useEffect(() => {
      const el = editorRef.current;
      if (!el) return;
      const onNativeChange = () => {
        if (!composingRef.current) readDomAndEmit();
      };
      const onNativeCompStart = () => {
        composingRef.current = true;
        el.setAttribute?.('data-composing', 'true');
      };
      const onNativeCompUpdate = () => {
        if (composingRef.current) {
          el.setAttribute?.('data-composing', 'true');
          const live = detectLiveComposingTrigger(el);
          if (live) onLiveTriggerChange?.(live);
        }
      };
      const onNativeCompEnd = () => {
        composingRef.current = false;
        el.removeAttribute?.('data-composing');
        readDomAndEmit();
      };
      el.addEventListener('change', onNativeChange);
      el.addEventListener('compositionstart', onNativeCompStart);
      el.addEventListener('compositionupdate', onNativeCompUpdate);
      el.addEventListener('compositionend', onNativeCompEnd);
      return () => {
        el.removeEventListener('change', onNativeChange);
        el.removeEventListener('compositionstart', onNativeCompStart);
        el.removeEventListener('compositionupdate', onNativeCompUpdate);
        el.removeEventListener('compositionend', onNativeCompEnd);
      };
    });

    const isEmpty =
      segments.length === 0 ||
      (segments.length === 1 && segments[0].kind === 'text' && !(segments[0].text || ''));

    return (
      <>
        {restoredDraftVisible && (
          <div
            className="fg-composer-draft-bar"
            data-composer-draft-bar=""
            role="status"
            style={DRAFT_BAR_STYLE}
          >
            <span>已恢复草稿</span>
            <Button
              size="sm"
              variant="ghost"
              data-composer-draft-clear=""
              disabled={disabled}
              onClick={handleClearDraft}
            >
              清除
            </Button>
          </div>
        )}
        <div
          ref={editorRef}
          id="fingpt-question"
          className="fg-rich-editor"
          role="textbox"
          aria-multiline="true"
          aria-label="输入问题"
          contentEditable={!disabled}
          suppressContentEditableWarning
          data-rich-composer="true"
          data-placeholder={placeholder}
          data-empty={isEmpty ? 'true' : undefined}
          onCompositionStart={() => {
            composingRef.current = true;
            editorRef.current?.setAttribute?.('data-composing', 'true');
          }}
          onCompositionUpdate={() => {
            if (composingRef.current) {
              editorRef.current?.setAttribute?.('data-composing', 'true');
              const live = detectLiveComposingTrigger(editorRef.current);
              if (live) onLiveTriggerChange?.(live);
            }
          }}
          onCompositionEnd={() => {
            composingRef.current = false;
            editorRef.current?.removeAttribute?.('data-composing');
            readDomAndEmit();
          }}
          onInput={(e) => {
            const nativeComposing = Boolean((e?.nativeEvent as InputEvent | undefined)?.isComposing);
            if (composingRef.current || nativeComposing) {
              if (nativeComposing) composingRef.current = true;
              editorRef.current?.setAttribute?.('data-composing', 'true');
              const live = detectLiveComposingTrigger(editorRef.current);
              if (live) onLiveTriggerChange?.(live);
              return;
            }
            editorRef.current?.removeAttribute?.('data-composing');
            readDomAndEmit();
          }}
          onPaste={handlePaste}
          onKeyDown={handleKeyDown}
          onClick={(e) => {
            if (!onClickQuoteToken) return;
            const target = e.target as HTMLElement | null;
            const quoteEl = target?.closest?.('[data-inline-token="quote"]') as HTMLElement | null;
            if (!quoteEl) return;
            e.preventDefault();
            e.stopPropagation();
            const rawJson = quoteEl.getAttribute('data-token-json');
            if (rawJson) {
              try {
                const parsed = JSON.parse(rawJson) as InlineTokenPayload;
                if (parsed && parsed.kind === 'quote') {
                  onClickQuoteToken(parsed, quoteEl);
                  return;
                }
              } catch {
                /* ignore */
              }
            }
            const tid = quoteEl.getAttribute('data-token-id') || '';
            const matched = segmentsRef.current.find((s) => s.kind === 'quote' && s.id === tid);
            if (matched) onClickQuoteToken(matched, quoteEl);
          }}
        />
      </>
    );
  },
);
