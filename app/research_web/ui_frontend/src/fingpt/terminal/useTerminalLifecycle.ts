import type React from 'react';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { takePrompt } from '../../terminal-handoff';
import { exportImage, exportName, printReport, type ResearchExport } from '../../FinGPTExport';
import { wordDocument } from '../../FinGPTWord';
import {
  serializeComposerSegments,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../../FinGPTRichComposer';
import { parseInboundFinGPTParams } from '../../fingpt-ticker-links';
import type { ResearchPanelTabId } from '../../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../../workspace-types';
import {
  downloadBlob,
  errorText,
  inlineTokensToComposerSegments,
  reportWithSources,
} from '../fingpt-helpers';
import { stripLegacyCompareText } from '../FinGPTMessageRow';
import type { Answer, Step, TerminalModel, Turn, WorkspaceFile } from '../fingpt-types';
import type { RequestedActivityState, RequestedPanelFileState } from './terminal-helpers';

export interface UseTerminalLifecycleArgs {
  p: FinGPTWorkspaceProps;
  t: TerminalModel;
  m2Enabled: boolean;
  enabled: boolean;
  panel: string;
  workspace: string;
  hideDesk: boolean;
  pinned?: number;
  m2Tab: ResearchPanelTabId;
  focus: number;
  setFocus: React.Dispatch<React.SetStateAction<number>>;
  setPinned: React.Dispatch<React.SetStateAction<number | undefined>>;
  setLocal: React.Dispatch<React.SetStateAction<boolean>>;
  setRecord: React.Dispatch<React.SetStateAction<Answer | undefined>>;
  setHideDesk: React.Dispatch<React.SetStateAction<boolean>>;
  setWorkspace: React.Dispatch<React.SetStateAction<string>>;
  setM2Tab: React.Dispatch<React.SetStateAction<ResearchPanelTabId>>;
  setSide: (next: boolean) => void;
  setPanel: React.Dispatch<React.SetStateAction<string>>;
  setPlanMode: React.Dispatch<React.SetStateAction<boolean>>;
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
  syncDraftToHost: (nextPlainText: string) => void;
  setPlainDraft: (nextText: string) => void;
  lastSyncedDraftRef: React.MutableRefObject<string>;
  lastDraftSessionIdRef: React.MutableRefObject<string | undefined>;
  terminalRef: React.RefObject<HTMLDivElement | null>;
  addMenuRef: React.RefObject<HTMLDivElement | null>;
  composerRef: React.RefObject<FinGPTRichComposerHandle | null>;
  requestRef: React.MutableRefObject<AbortController | null>;
  followRef: React.MutableRefObject<boolean>;
  sharedDesk: boolean;
  setRequestedPanelFile: React.Dispatch<React.SetStateAction<RequestedPanelFileState | null>>;
  setRequestedActivity: React.Dispatch<React.SetStateAction<RequestedActivityState | null>>;
  dismiss: () => void;
  toggleCompareMode: (next: boolean) => void;
  handleAsOfPick: (nextDate: string) => void;
  setFull: React.Dispatch<React.SetStateAction<{ report: ResearchExport; roundId?: number } | undefined>>;
  downloadReport?: ResearchExport;
  setDownloadReport: React.Dispatch<React.SetStateAction<ResearchExport | undefined>>;
  saving: string;
  setSaving: React.Dispatch<React.SetStateAction<string>>;
  setExportError: React.Dispatch<React.SetStateAction<string>>;
}

export function useTerminalLifecycle({
  p,
  t,
  m2Enabled,
  enabled,
  panel,
  workspace,
  hideDesk,
  pinned,
  m2Tab,
  focus,
  setFocus,
  setPinned,
  setLocal,
  setRecord,
  setHideDesk,
  setWorkspace,
  setM2Tab,
  setSide,
  setPanel,
  setPlanMode,
  setComposerSegments,
  syncDraftToHost,
  setPlainDraft,
  lastSyncedDraftRef,
  lastDraftSessionIdRef,
  terminalRef,
  addMenuRef,
  composerRef,
  requestRef,
  followRef,
  sharedDesk,
  setRequestedPanelFile,
  setRequestedActivity,
  dismiss,
  toggleCompareMode,
  handleAsOfPick,
  setFull,
  downloadReport,
  setDownloadReport,
  saving,
  setSaving,
  setExportError,
}: UseTerminalLifecycleArgs) {
  const layout = new URLSearchParams(window.location?.search).get('fgLayout');
  const [compact, setCompact] = useState(() => window.matchMedia('(max-width: 30rem)').matches);
  const docked = !['inline', 'header', 'focus'].includes(layout || '');
  const headerMode = !docked && (compact || layout === 'header');
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 74rem)').matches);
  const [prefill, setPrefill] = useState('');
  const [copiedUserMsgId, setCopiedUserMsgId] = useState('');
  const copiedUserTimerRef = useRef<number | null>(null);
  const focusClearTimerRef = useRef<number | null>(null);
  const lastInboundHashRef = useRef('');

  const showSidebar = (target: string) => {
    setWorkspace(target);
    setHideDesk(false);
    if (target === 'refs') setM2Tab('sources');
    else if (target === 'notes') setM2Tab('notes');
    else if (target === 'files') setM2Tab('files');
    else if (target === 'activity') setM2Tab('activity');
    if (sharedDesk) t.openReferences?.();
    else if (narrow) setPanel('detail');
  };

  const openWorkspaceFileInPanel = (file: WorkspaceFile) => {
    showSidebar('files');
    setRequestedPanelFile({ file, nonce: Date.now() + Math.random() });
  };

  const openActivityInPanel = (opts?: { turnId?: string; step?: Step; branchId?: string }) => {
    showSidebar('activity');
    setRequestedActivity({ turnId: opts?.turnId, step: opts?.step, branchId: opts?.branchId, nonce: Date.now() + Math.random() });
  };

  useEffect(() => {
    const screen = window.matchMedia('(max-width: 30rem)');
    const update = () => setCompact(screen.matches);
    screen.addEventListener('change', update);
    return () => screen.removeEventListener('change', update);
  }, []);

  useEffect(() => {
    const media = window.matchMedia('(max-width: 74rem)');
    const update = () => {
      setNarrow(media.matches);
      if (!media.matches) setPanel((current) => (current === 'detail' ? '' : current));
    };
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);

  useEffect(() => {
    const closeMenu = () => addMenuRef.current?.hidePopover?.();
    window.addEventListener('resize', closeMenu);
    return () => window.removeEventListener('resize', closeMenu);
  }, []);

  useEffect(
    () => () => {
      if (copiedUserTimerRef.current !== null) globalThis.clearTimeout(copiedUserTimerRef.current);
      if (focusClearTimerRef.current !== null) globalThis.clearTimeout(focusClearTimerRef.current);
    },
    [],
  );

  useLayoutEffect(() => {
    const sessionChanged = p.sessionId !== lastDraftSessionIdRef.current;
    if (!sessionChanged && p.draft === lastSyncedDraftRef.current) return;
    lastDraftSessionIdRef.current = p.sessionId;
    const cleanText = p.draft && p.draft.trim() ? p.draft : '';
    setPlainDraft(cleanText);
    lastSyncedDraftRef.current = p.draft;
    if (p.draft && !cleanText) {
      lastSyncedDraftRef.current = '';
      t.setDraft('');
    }
  }, [p.draft, p.sessionId]);

  function applyPrefill(prompt: string, replace = false) {
    const result = t.prefill(prompt, replace);
    if (result !== 'applied') {
      setPrefill(prompt);
      return;
    }
    setPrefill('');
    setPinned(undefined);
    setLocal(false);
    setRecord(undefined);
    setPlainDraft(prompt);
    requestAnimationFrame(() => {
      composerRef.current?.focus();
    });
  }

  useEffect(() => {
    if (p.sessionId) {
      setPrefill('');
      return;
    }
    const consumePrefill = () => {
      const queued = takePrompt(p.accountNamespace);
      if (queued) {
        if (enabled) applyPrefill(queued);
        else setPrefill(queued);
        return;
      }
      const currentHash = typeof window !== 'undefined' ? window.location?.hash || '' : '';
      if (!currentHash || currentHash === lastInboundHashRef.current) return;
      const inbound = parseInboundFinGPTParams(currentHash);
      const inboundText = inbound.prompt || (inbound.symbol ? `请分析 ${inbound.symbol} 的最新基本面、估值分位与核心催化/风险` : '');
      if (inboundText) {
        lastInboundHashRef.current = currentHash;
        if (enabled) applyPrefill(inboundText);
        else setPrefill(inboundText);
      }
    };
    consumePrefill();
    window.addEventListener('rwb:fingpt-prefill', consumePrefill);
    window.addEventListener('hashchange', consumePrefill);
    return () => {
      window.removeEventListener('rwb:fingpt-prefill', consumePrefill);
      window.removeEventListener('hashchange', consumePrefill);
    };
  }, [p.sessionId, p.accountNamespace, enabled]);

  useLayoutEffect(() => {
    const container = terminalRef.current?.parentElement;
    const dock = document.querySelector('.rwb-icon-dock');
    if (!container || !dock) return;
    function resize() {
      if (!container || !dock) return;
      const inset = Math.max(0, dock.getBoundingClientRect().right - container.getBoundingClientRect().left);
      container.style.setProperty('--fg-dock-inset', inset + 'px');
    }
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(dock);
    observer.observe(container);
    return () => {
      observer.disconnect();
      container.style.removeProperty('--fg-dock-inset');
    };
  }, []);

  useEffect(() => {
    followRef.current = true;
    setFull(undefined);
    setDownloadReport(undefined);
    setRecord(undefined);
    setPinned(undefined);
    setHideDesk(false);
    setWorkspace('refs');
    setM2Tab('sources');
    setSide(false);
    dismiss();
    return () => requestRef.current?.abort();
  }, [p.sessionId]);

  useEffect(() => {
    if (!p.requestedResearchTab) return;
    if (p.requestedResearchTab.tab === 'activity' && p.requestedResearchTab.branchId) {
      openActivityInPanel({ turnId: p.requestedResearchTab.turnId, branchId: p.requestedResearchTab.branchId });
      return;
    }
    setM2Tab(p.requestedResearchTab.tab);
    setHideDesk(false);
    setFocus(0);
  }, [p.requestedResearchTab]);

  useEffect(() => {
    if (!focus || m2Enabled) return;
    const frame = requestAnimationFrame(() => {
      const node = document.getElementById('fg-source-' + focus);
      node?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
    return () => cancelAnimationFrame(frame);
  }, [focus, m2Enabled, panel, workspace, hideDesk, pinned, p.referenceHost, m2Tab]);

  function source(n: number, turnId?: number) {
    if (!m2Enabled) setPinned(turnId);
    showSidebar('refs');
    if (focusClearTimerRef.current !== null) {
      globalThis.clearTimeout(focusClearTimerRef.current);
      focusClearTimerRef.current = null;
    }
    if (focus === n) {
      setFocus(0);
      requestAnimationFrame(() => setFocus(n));
    } else {
      setFocus(n);
    }
    const timer = globalThis.setTimeout(() => {
      focusClearTimerRef.current = null;
      if (typeof window === 'undefined' || typeof document === 'undefined') return;
      setFocus(0);
    }, 2400);
    if (typeof timer === 'object' && timer && 'unref' in timer && typeof (timer as { unref?: () => void }).unref === 'function') {
      (timer as { unref: () => void }).unref();
    }
    focusClearTimerRef.current = timer as unknown as number;
  }

  const background = t.history.some((item) => item.running && item.id !== p.sessionId);
  useEffect(() => {
    if (!background) return;
    let stopped = false;
    let timer: number;
    async function refresh() {
      try {
        if (!document.hidden) await t.refreshHistory();
      } catch {
        t.log('history_refresh_failed');
      } finally {
        if (!stopped) timer = window.setTimeout(refresh, 5000);
      }
    }
    timer = window.setTimeout(refresh, 3000);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [background, p.sessionId]);

  async function saveReport(format: string) {
    if (!downloadReport || saving) return;
    setSaving(format);
    setExportError('');
    const report = downloadReport;
    const file = exportName(report);
    try {
      if (format === 'pdf') printReport(report);
      else if (format === 'png') downloadBlob(await exportImage(report), file + '.png');
      else if (format === 'docx') downloadBlob(wordDocument(report), file + '.docx');
      else downloadBlob(new Blob([reportWithSources(report)], { type: 'text/markdown;charset=utf-8' }), file + '.md');
      setDownloadReport(undefined);
    } catch (error) {
      t.log('report_export_failed');
      setExportError(errorText(error));
    } finally {
      setSaving('');
    }
  }

  const handleCopyUserMessage = (m: Turn) => {
    const copyText = stripLegacyCompareText(m.text || '').trim();
    if (!copyText) return;
    const mark = () => {
      setCopiedUserMsgId(m.id);
      if (copiedUserTimerRef.current !== null) globalThis.clearTimeout(copiedUserTimerRef.current);
      copiedUserTimerRef.current = globalThis.setTimeout(() => {
        copiedUserTimerRef.current = null;
        if (typeof window === 'undefined') return;
        setCopiedUserMsgId((prev) => (prev === m.id ? '' : prev));
      }, 1600) as unknown as number;
    };
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(copyText).then(mark).catch(mark);
    } else {
      mark();
    }
  };

  const handleEditUserMessage = (m: Turn) => {
    const editableTokens = Array.isArray(m.inlineTokens)
      ? m.inlineTokens
          .filter((tok) => tok.source_type !== 'image_attachment')
          .map((tok) => (tok.kind === 'text' && tok.text ? { ...tok, text: stripLegacyCompareText(tok.text) } : tok))
      : undefined;
    const cleanText = stripLegacyCompareText(m.text || '');
    const restored = inlineTokensToComposerSegments(editableTokens, cleanText);
    setComposerSegments(restored.segments);
    syncDraftToHost(serializeComposerSegments(restored.segments).plainText);
    const turnCompareMode = Boolean(
      m.turn?.turnMeta?.compareMode || m.turnMeta?.compareMode || String(m.text || '').includes('[横向对比工作流]'),
    );
    if (turnCompareMode) toggleCompareMode(true);
    else if (restored.hasPlan) setPlanMode(true);
    if (restored.asOfDate) handleAsOfPick(restored.asOfDate);
    requestAnimationFrame(() => composerRef.current?.focus());
  };

  return {
    layout,
    docked,
    headerMode,
    narrow,
    prefill,
    setPrefill,
    copiedUserMsgId,
    applyPrefill,
    showSidebar,
    openWorkspaceFileInPanel,
    openActivityInPanel,
    source,
    saveReport,
    handleCopyUserMessage,
    handleEditUserMessage,
  };
}
