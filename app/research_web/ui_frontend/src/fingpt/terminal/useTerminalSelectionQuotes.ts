import type React from 'react';
import { useEffect, useRef, useState } from 'react';
import { notifyToast } from '../../components';
import type { FileQuotePayload } from '../../FinGPTCodeViewer';
import {
  normalizeSegments,
  serializeComposerSegments,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../../FinGPTRichComposer';
import { resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import type { InlineTokenPayload, ResearchPanelTabId } from '../../fingpt-m2-types';
import type { QuoteEditorState, SelectionBarState, WorkspaceFile } from '../fingpt-types';
import type { RequestedPanelFileState } from './terminal-helpers';

export interface UseTerminalSelectionQuotesArgs {
  m2Enabled: boolean;
  enabled: boolean;
  local: boolean;
  sessionId?: string;
  researchSpaceOpen?: boolean;
  openReferences?: () => void;
  allAuditFiles: WorkspaceFile[];
  feedRef: React.RefObject<HTMLDivElement | null>;
  mainContainerRef: React.RefObject<HTMLDivElement | null>;
  composerRef: React.RefObject<FinGPTRichComposerHandle | null>;
  composerSegments: ComposerSegment[];
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
  syncDraftToHost: (nextPlainText: string) => void;
  setM2Tab: React.Dispatch<React.SetStateAction<ResearchPanelTabId>>;
  setRequestedPanelFile: React.Dispatch<React.SetStateAction<RequestedPanelFileState | null>>;
  setHideDesk: React.Dispatch<React.SetStateAction<boolean>>;
  setWorkspace: React.Dispatch<React.SetStateAction<string>>;
  submitRef: React.MutableRefObject<
    (overrideQuestion?: string, overrideSegments?: ComposerSegment[], submitOpts?: { preserveComposer?: boolean }) => void
  >;
}

export function useTerminalSelectionQuotes({
  m2Enabled,
  enabled,
  local,
  sessionId,
  researchSpaceOpen,
  openReferences,
  allAuditFiles,
  feedRef,
  mainContainerRef,
  composerRef,
  composerSegments,
  setComposerSegments,
  syncDraftToHost,
  setM2Tab,
  setRequestedPanelFile,
  setHideDesk,
  setWorkspace,
  submitRef,
}: UseTerminalSelectionQuotesArgs) {
  const [selectionBar, setSelectionBar] = useState<SelectionBarState | null>(null);
  const [quoteEditor, setQuoteEditor] = useState<QuoteEditorState | null>(null);
  const quoteInputRef = useRef<HTMLTextAreaElement | null>(null);
  const quoteLocateTimerRef = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (quoteLocateTimerRef.current !== null) globalThis.clearTimeout(quoteLocateTimerRef.current);
    },
    [],
  );

  useEffect(() => {
    setQuoteEditor(null);
    setSelectionBar(null);
  }, [sessionId]);

  useEffect(() => {
    if (quoteEditor) {
      requestAnimationFrame(() => {
        const el = quoteInputRef.current;
        if (el) {
          el.focus();
          const len = el.value.length;
          if (typeof el.setSelectionRange === 'function') el.setSelectionRange(len, len);
        }
      });
    }
  }, [quoteEditor?.mode, quoteEditor && quoteEditor.mode === 'edit' ? quoteEditor.quoteId : quoteEditor?.text]);

  function captureReportSelection(targetEl: HTMLElement | null, turnId?: string) {
    if (!m2Enabled) return;
    const sel = typeof globalThis.getSelection === 'function' ? globalThis.getSelection() : null;
    const text = sel && !sel.isCollapsed ? sel.toString().trim() : '';
    if (text.length < 1) {
      setSelectionBar(null);
      return;
    }
    const anchorEl =
      sel?.anchorNode && sel.anchorNode.nodeType === 1
        ? (sel.anchorNode as HTMLElement)
        : sel?.anchorNode?.parentElement || targetEl;
    const bodyEl = anchorEl?.closest?.('.fg-body') || targetEl?.closest?.('.fg-assistant')?.querySelector?.('.fg-body');
    if (!bodyEl) {
      setSelectionBar(null);
      return;
    }
    let heading: string | undefined;
    try {
      const headings = Array.from(bodyEl.querySelectorAll('h2, h3, h4'));
      for (const h of headings) {
        if (sel?.anchorNode && typeof h.compareDocumentPosition === 'function') {
          if (h.compareDocumentPosition(sel.anchorNode) & Node.DOCUMENT_POSITION_FOLLOWING) {
            heading = (h.textContent || '').trim();
          }
        } else {
          heading = (h.textContent || '').trim();
        }
      }
    } catch {
      /* ignore */
    }
    let prefix: string | undefined;
    let suffix: string | undefined;
    try {
      const range = sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
      if (range && typeof document !== 'undefined' && typeof document.createRange === 'function') {
        const commonEl =
          range.commonAncestorContainer.nodeType === 1
            ? (range.commonAncestorContainer as HTMLElement)
            : range.commonAncestorContainer.parentElement;
        const blockEl = commonEl?.closest?.('p, li, td, th, blockquote, pre, h1, h2, h3, h4, h5, h6') || bodyEl;
        const scopeEl = bodyEl.contains(blockEl) ? blockEl : bodyEl;
        const beforeRange = document.createRange();
        beforeRange.setStart(scopeEl, 0);
        beforeRange.setEnd(range.startContainer, range.startOffset);
        const rawBefore = beforeRange.toString().replace(/\s+/g, ' ').replace(/^\s+/, '');
        if (rawBefore.trim()) {
          const tail = rawBefore.length > 42 ? rawBefore.slice(-42) : rawBefore;
          prefix = `...${tail}`.slice(0, 160);
        }
        const afterRange = document.createRange();
        afterRange.setStart(range.endContainer, range.endOffset);
        afterRange.setEnd(scopeEl, scopeEl.childNodes.length);
        const rawAfter = afterRange.toString().replace(/\s+/g, ' ').replace(/\s+$/, '');
        if (rawAfter.trim()) {
          const head = rawAfter.length > 42 ? rawAfter.slice(0, 42) : rawAfter;
          suffix = `${head}...`.slice(0, 160);
        }
      }
    } catch {
      /* fallback without surrounding context */
    }
    let top = 56;
    let left = 56;
    try {
      const containerRect = mainContainerRef.current?.getBoundingClientRect?.();
      const range = sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
      const rect = range?.getBoundingClientRect?.();
      if (rect && containerRect && (rect.width > 0 || rect.height > 0)) {
        top = Math.max(12, Math.round(rect.top - containerRect.top - 42));
        const maxLeft = Math.max(12, Math.round(containerRect.width - (containerRect.width < 480 ? 256 : 220)));
        left = Math.max(12, Math.min(Math.round(rect.left - containerRect.left + rect.width / 2 - 96), maxLeft));
      }
    } catch {
      /* fallback coords */
    }
    setSelectionBar({
      text: text.slice(0, 8000),
      ...(heading ? { heading } : {}),
      ...(turnId ? { turnId } : {}),
      ...(prefix ? { prefix } : {}),
      ...(suffix ? { suffix } : {}),
      top,
      left,
    });
  }

  function jumpToQuotedTurn(token: InlineTokenPayload) {
    if (token.path) {
      const targetPath = token.path;
      const matched = allAuditFiles.find((f) => f.path === targetPath) || {
        path: targetPath,
        name: targetPath.split('/').pop() || targetPath,
        category: targetPath.startsWith('uploads/') ? 'uploads' : 'artifacts',
        previewUrl: sessionId ? resolveFinGPTWorkspaceHref(targetPath, sessionId) || '' : '',
      };
      setM2Tab('files');
      setRequestedPanelFile({ file: matched, nonce: Date.now() });
      if (openReferences && !researchSpaceOpen) {
        openReferences();
      } else if (!openReferences) {
        setHideDesk(false);
        setWorkspace('refs');
      }
      return;
    }
    const container = feedRef.current;
    if (!container) return;
    let targetEl: HTMLElement | null = null;
    if (token.turn_id) {
      const candidates = Array.from(container.querySelectorAll<HTMLElement>('[data-assistant-turn-id]'));
      targetEl = candidates.find((el) => el.getAttribute('data-assistant-turn-id') === token.turn_id) || null;
    }
    if (!targetEl && token.text) {
      const needle = token.text.trim().slice(0, 60);
      if (needle) {
        const assistants = Array.from(container.querySelectorAll<HTMLElement>('.fg-assistant'));
        targetEl = assistants.find((el) => (el.textContent || '').includes(needle)) || null;
      }
    }
    if (!targetEl) return;
    try {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    } catch {
      targetEl.scrollIntoView?.();
    }
    if (quoteLocateTimerRef.current !== null) {
      globalThis.clearTimeout(quoteLocateTimerRef.current);
      quoteLocateTimerRef.current = null;
    }
    container.querySelectorAll<HTMLElement>('[data-quote-locate="true"]').forEach((el) => el.removeAttribute('data-quote-locate'));
    targetEl.setAttribute('data-quote-locate', 'true');
    const located = targetEl;
    quoteLocateTimerRef.current = globalThis.setTimeout(() => {
      quoteLocateTimerRef.current = null;
      located.removeAttribute('data-quote-locate');
    }, 1500) as unknown as number;
  }

  function saveQuoteEditor(sendImmediately = false) {
    if (!quoteEditor) return;
    const cleanNote = quoteEditor.note.trim();
    let nextSegs: ComposerSegment[];
    if (quoteEditor.mode === 'edit') {
      nextSegs = normalizeSegments(
        composerSegments.map((seg) =>
          seg.kind === 'quote' && seg.id === quoteEditor.quoteId
            ? {
                ...seg,
                note: cleanNote || undefined,
                label: (cleanNote || seg.text || '').slice(0, 80),
              }
            : seg,
        ),
      );
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
    } else {
      const tokenId = `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
      const quoteToken: InlineTokenPayload = {
        kind: 'quote',
        id: tokenId,
        text: quoteEditor.text.slice(0, 8000),
        label: (cleanNote || quoteEditor.text).slice(0, 80),
        ...(cleanNote ? { note: cleanNote.slice(0, 2000) } : {}),
        ...(quoteEditor.heading ? { heading: quoteEditor.heading.slice(0, 240) } : {}),
        ...(quoteEditor.turnId ? { turn_id: quoteEditor.turnId.slice(0, 120) } : {}),
        ...(quoteEditor.prefix ? { prefix: quoteEditor.prefix.slice(0, 160) } : {}),
        ...(quoteEditor.suffix ? { suffix: quoteEditor.suffix.slice(0, 160) } : {}),
      };
      nextSegs = normalizeSegments([...composerSegments, quoteToken, { kind: 'text', text: ' ' }]);
      if (!sendImmediately && composerRef.current) {
        composerRef.current.insertToken(quoteToken);
      } else {
        setComposerSegments(nextSegs);
        syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
      }
    }
    setQuoteEditor(null);
    if (sendImmediately && enabled && !local) {
      submitRef.current(undefined, nextSegs);
    } else {
      requestAnimationFrame(() => composerRef.current?.focus());
    }
  }

  function handleQuoteFromFile(payload: FileQuotePayload) {
    const cleanNote = (payload.note || '').trim();
    const tokenId = `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
    const quoteToken: InlineTokenPayload = {
      kind: 'quote',
      id: tokenId,
      text: payload.text.slice(0, 8000),
      label: (cleanNote || payload.heading || payload.text).slice(0, 80),
      ...(cleanNote ? { note: cleanNote.slice(0, 2000) } : {}),
      ...(payload.heading ? { heading: payload.heading.slice(0, 240) } : {}),
      ...(payload.path ? { path: payload.path.slice(0, 500) } : {}),
      ...(payload.prefix ? { prefix: payload.prefix.slice(0, 160) } : {}),
      ...(payload.suffix ? { suffix: payload.suffix.slice(0, 160) } : {}),
    };
    const nextSegs = normalizeSegments([...composerSegments, quoteToken, { kind: 'text', text: ' ' }]);
    if (payload.sendImmediately && enabled && !local) {
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
      const maxBtn = document.querySelector<HTMLButtonElement>('.context-panel[data-wide="true"] [data-space-maximize="true"]');
      if (maxBtn) maxBtn.click();
      submitRef.current(undefined, nextSegs);
      return;
    }
    if (composerRef.current) {
      composerRef.current.insertToken(quoteToken);
    } else {
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
    }
    notifyToast(`已引用至输入框（${payload.heading}）`);
  }

  function openQuoteTokenEditor(tok: InlineTokenPayload, tokenEl: HTMLElement) {
    const inputBox = tokenEl.closest?.('.fg-input');
    let anchorLeft = 0;
    if (inputBox) {
      const boxR = inputBox.getBoundingClientRect();
      const tokR = tokenEl.getBoundingClientRect();
      anchorLeft = Math.max(0, Math.min(Math.round(tokR.left - boxR.left), Math.max(0, Math.round(boxR.width - 360))));
    }
    setSelectionBar(null);
    setQuoteEditor({
      mode: 'edit',
      quoteId: tok.id || '',
      text: tok.text || tok.label || '',
      heading: tok.heading || undefined,
      turnId: tok.turn_id || undefined,
      note: tok.note || '',
      anchorLeft,
    });
  }

  function openNewQuoteFromSelection() {
    if (!selectionBar) return;
    const containerW = mainContainerRef.current?.getBoundingClientRect?.()?.width || 720;
    const popW = 360;
    const clampedLeft = Math.max(12, Math.min(selectionBar.left, Math.max(12, Math.round(containerW - popW - 12))));
    const clampedTop = Math.max(12, selectionBar.top);
    setQuoteEditor({
      mode: 'new',
      text: selectionBar.text,
      ...(selectionBar.heading ? { heading: selectionBar.heading } : {}),
      ...(selectionBar.turnId ? { turnId: selectionBar.turnId } : {}),
      ...(selectionBar.prefix ? { prefix: selectionBar.prefix } : {}),
      ...(selectionBar.suffix ? { suffix: selectionBar.suffix } : {}),
      top: clampedTop,
      left: clampedLeft,
      note: '',
    });
    setSelectionBar(null);
  }

  return {
    selectionBar,
    setSelectionBar,
    quoteEditor,
    setQuoteEditor,
    quoteInputRef,
    captureReportSelection,
    jumpToQuotedTurn,
    saveQuoteEditor,
    handleQuoteFromFile,
    openQuoteTokenEditor,
    openNewQuoteFromSelection,
  };
}
