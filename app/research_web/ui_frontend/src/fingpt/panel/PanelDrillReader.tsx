import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Button } from '../../components';
import { ShellIcon } from '../../icons';
import { FileTypeIcon } from '../../FileTypeIcon';
import { SafeMarkdown, sanitizeHref, type SafeMarkdownLinkInfo } from '../../workspace-utils';
import { extractFinGPTWorkspaceFilePath, resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import { FinGPTInteractiveChart, parseInteractiveChartSpec } from '../../FinGPTInteractiveChart';
import { FinGPTSpreadsheetViewer } from '../../FinGPTSpreadsheetViewer';
import { FinGPTCodeViewer, type FileQuotePayload } from '../../FinGPTCodeViewer';
import type {
  FilePreviewResponse,
  FinGPTM2Api,
  ResearchPanelTabId,
  TodoTreeTopic,
  WorkspaceFileItem,
} from '../../fingpt-m2-types';
import { type FileTreeNode, WorkspaceFileRowItem } from './workspace-files';
import { FileTreeToolbar, WorkspaceFileTreeNodes } from './PanelFilesTab';

const DRILL_TREE_WIDTH_KEY = 'rwb.fingpt.drill_tree_width';
const DRILL_TREE_MIN_WIDTH = 140;
const DRILL_TREE_DEFAULT_WIDTH = 232;
const DRILL_TREE_MAX_WIDTH = 440;
const DRILL_MIN_READER_WIDTH = 280;

export function PanelDrillReader({
  drillFile,
  drillData,
  drillLoading,
  drillError,
  openFileTabs,
  activeFileTabPath,
  sessionId,
  sessionKey,
  m2,
  effectiveTodoTree,
  effectiveInputs,
  effectiveArtifacts,
  filteredInputs,
  artifactTreeNodes,
  dirCount,
  allDirsCollapsed,
  fileTreeQuery,
  trimmedFileQuery,
  collapsedDirs,
  refreshingFiles,
  busyPath,
  showAgentAttribution,
  canQuoteSend,
  panelScrollRef,
  onReleaseAutoFollow,
  onTouchStartY,
  onTouchMoveY,
  onPanelScroll,
  onTabChange,
  onExitDrill,
  onOpenTab,
  onCloseTab,
  onSelectSheet,
  onFullscreenPreview,
  onRefreshFiles,
  onFileTreeQueryChange,
  onToggleAllDirs,
  onToggleDir,
  onToggleInput,
  onDeleteInput,
  onQuoteFromFile,
}: {
  drillFile: WorkspaceFileItem;
  drillData: FilePreviewResponse | null;
  drillLoading: boolean;
  drillError: string;
  openFileTabs: WorkspaceFileItem[];
  activeFileTabPath: string | null;
  sessionId?: string;
  sessionKey: string;
  m2?: FinGPTM2Api;
  effectiveTodoTree: TodoTreeTopic[];
  effectiveInputs: WorkspaceFileItem[];
  effectiveArtifacts: WorkspaceFileItem[];
  filteredInputs: WorkspaceFileItem[];
  artifactTreeNodes: FileTreeNode[];
  dirCount: number;
  allDirsCollapsed: boolean;
  fileTreeQuery: string;
  trimmedFileQuery: string;
  collapsedDirs: Record<string, boolean>;
  refreshingFiles: boolean;
  busyPath: string;
  showAgentAttribution: boolean;
  canQuoteSend: boolean;
  panelScrollRef: React.RefObject<HTMLDivElement | null>;
  onReleaseAutoFollow: () => void;
  onTouchStartY: (y: number) => void;
  onTouchMoveY: (y?: number) => void;
  onPanelScroll: (el: HTMLDivElement) => void;
  onTabChange: (tab: ResearchPanelTabId) => void;
  onExitDrill: () => void;
  onOpenTab: (file: WorkspaceFileItem) => void;
  onCloseTab: (path: string) => void;
  onSelectSheet: (file: WorkspaceFileItem, sheet: string) => void;
  onFullscreenPreview: (file: WorkspaceFileItem) => void;
  onRefreshFiles: () => void;
  onFileTreeQueryChange: (next: string) => void;
  onToggleAllDirs: () => void;
  onToggleDir: (dirPath: string) => void;
  onToggleInput?: (file: WorkspaceFileItem, included: boolean) => void;
  onDeleteInput?: (file: WorkspaceFileItem) => void;
  onQuoteFromFile?: (payload: FileQuotePayload) => void;
}) {
  const [sideTreeOpen, setSideTreeOpen] = useState(true);
  const [drillTreePreferredWidth, setDrillTreePreferredWidth] = useState<number>(() => {
    try {
      const raw = globalThis.localStorage?.getItem(DRILL_TREE_WIDTH_KEY);
      const parsed = raw ? Number(raw) : NaN;
      if (Number.isFinite(parsed) && parsed >= DRILL_TREE_MIN_WIDTH && parsed <= DRILL_TREE_MAX_WIDTH) {
        return Math.round(parsed);
      }
    } catch {
      /* ignore storage errors */
    }
    return DRILL_TREE_DEFAULT_WIDTH;
  });
  const [drillSplitWidth, setDrillSplitWidth] = useState(0);
  const [drillTreeDragging, setDrillTreeDragging] = useState(false);
  const [drillCopied, setDrillCopied] = useState(false);
  const drillCopyTimerRef = useRef<number | null>(null);
  const drillSplitRef = useRef<HTMLDivElement | null>(null);
  const drillTreeDragRef = useRef<{ id: number; startX: number; startWidth: number } | null>(null);
  const drillReaderRef = useRef<HTMLDivElement | null>(null);
  const drillQuoteInputRef = useRef<HTMLTextAreaElement | null>(null);
  const [drillSelectionBar, setDrillSelectionBar] = useState<{
    text: string;
    prefix?: string;
    suffix?: string;
    heading: string;
    path: string;
    top: number;
    left: number;
  } | null>(null);
  const [drillQuoteEditor, setDrillQuoteEditor] = useState<{
    text: string;
    prefix?: string;
    suffix?: string;
    heading: string;
    path: string;
    top: number;
    left: number;
    note: string;
  } | null>(null);

  useEffect(() => {
    setDrillSelectionBar(null);
    setDrillQuoteEditor(null);
    setDrillCopied(false);
  }, [activeFileTabPath, sessionKey]);

  useEffect(() => {
    if (drillQuoteEditor) {
      requestAnimationFrame(() => drillQuoteInputRef.current?.focus());
    }
  }, [drillQuoteEditor?.text, drillQuoteEditor?.path]);

  useEffect(() => () => {
    if (drillCopyTimerRef.current !== null) {
      globalThis.clearTimeout(drillCopyTimerRef.current);
    }
  }, []);

  useEffect(() => {
    if (!drillSelectionBar && !drillQuoteEditor) return;
    const onDocDown = (ev: MouseEvent) => {
      const target = ev.target as HTMLElement | null;
      if (drillSelectionBar && target && !target.closest?.('[data-drill-selection-toolbar="true"]')) {
        setDrillSelectionBar(null);
      }
      if (drillQuoteEditor && target && !target.closest?.('[data-drill-quote-popover="true"]')) {
        setDrillQuoteEditor(null);
      }
    };
    const onDocKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        setDrillSelectionBar(null);
        setDrillQuoteEditor(null);
      }
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onDocKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onDocKey);
    };
  }, [drillSelectionBar, drillQuoteEditor]);

  const captureDrillMarkdownSelection = (file: WorkspaceFileItem) => {
    if (!onQuoteFromFile) return;
    const sel = typeof globalThis.getSelection === 'function' ? globalThis.getSelection() : null;
    const text = sel && !sel.isCollapsed ? sel.toString().trim() : '';
    if (text.length < 1) {
      setDrillSelectionBar(null);
      return;
    }
    const readerEl = drillReaderRef.current;
    if (!readerEl || !sel || sel.rangeCount === 0) return;
    const range = sel.getRangeAt(0);
    const mdRoot =
      (range.commonAncestorContainer.nodeType === 1
        ? (range.commonAncestorContainer as HTMLElement)
        : range.commonAncestorContainer.parentElement
      )?.closest?.('.fg-drill-md, .fg-drill-todo-tree');
    if (!mdRoot) {
      setDrillSelectionBar(null);
      return;
    }
    let prefix: string | undefined;
    let suffix: string | undefined;
    try {
      const commonEl =
        range.commonAncestorContainer.nodeType === 1
          ? (range.commonAncestorContainer as HTMLElement)
          : range.commonAncestorContainer.parentElement;
      const blockEl = commonEl?.closest?.('p, li, td, th, blockquote, pre, h1, h2, h3, h4, h5, h6') || mdRoot;
      const scopeEl = mdRoot.contains(blockEl) ? blockEl : mdRoot;
      const beforeRange = document.createRange();
      beforeRange.setStart(scopeEl, 0);
      beforeRange.setEnd(range.startContainer, range.startOffset);
      const rawBefore = beforeRange.toString().replace(/\s+/g, ' ').replace(/^\s+/, '');
      if (rawBefore.trim()) prefix = `...${rawBefore.slice(-42)}`.slice(0, 160);
      const afterRange = document.createRange();
      afterRange.setStart(range.endContainer, range.endOffset);
      afterRange.setEnd(scopeEl, scopeEl.childNodes.length);
      const rawAfter = afterRange.toString().replace(/\s+/g, ' ').replace(/\s+$/, '');
      if (rawAfter.trim()) suffix = `${rawAfter.slice(0, 42)}...`.slice(0, 160);
    } catch {
      /* fallback */
    }
    let top = 72;
    let left = 24;
    try {
      const readerRect = readerEl.getBoundingClientRect();
      const rect = range.getBoundingClientRect();
      if (rect && (rect.width > 0 || rect.height > 0)) {
        top = Math.max(48, Math.round(rect.top - readerRect.top - 40));
        left = Math.max(12, Math.min(Math.round(rect.left - readerRect.left + rect.width / 2 - 44), Math.max(12, Math.round(readerRect.width - 120))));
      }
    } catch {
      /* fallback */
    }
    setDrillSelectionBar({
      text: text.slice(0, 8000),
      ...(prefix ? { prefix } : {}),
      ...(suffix ? { suffix } : {}),
      heading: file.name,
      path: file.path,
      top,
      left,
    });
  };

  const drillTreeMaxWidth = useMemo(() => {
    if (drillSplitWidth <= 0) return DRILL_TREE_MAX_WIDTH;
    return Math.max(
      DRILL_TREE_MIN_WIDTH,
      Math.min(
        DRILL_TREE_MAX_WIDTH,
        Math.floor(drillSplitWidth * 0.45),
        Math.floor(drillSplitWidth - DRILL_MIN_READER_WIDTH),
      ),
    );
  }, [drillSplitWidth]);

  const effectiveDrillTreeWidth = Math.max(
    DRILL_TREE_MIN_WIDTH,
    Math.min(drillTreePreferredWidth, drillTreeMaxWidth),
  );

  const updateDrillTreeWidth = (next: number, persist = false) => {
    const clamped = Math.max(DRILL_TREE_MIN_WIDTH, Math.min(Math.round(next), drillTreeMaxWidth));
    setDrillTreePreferredWidth(clamped);
    if (persist) {
      try {
        globalThis.localStorage?.setItem(DRILL_TREE_WIDTH_KEY, String(clamped));
      } catch {
        /* ignore storage errors */
      }
    }
    return clamped;
  };

  useLayoutEffect(() => {
    const el = drillSplitRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const sync = () => {
      const w = el.clientWidth;
      if (w > 0) setDrillSplitWidth(w);
    };
    sync();
    const obs = new ResizeObserver(sync);
    obs.observe(el);
    return () => obs.disconnect();
  }, [activeFileTabPath, sideTreeOpen]);

  return (
    <div ref={drillReaderRef} className="fg-drill-reader" data-drill-reader="true" data-drill-path={drillFile.path}>
      {onQuoteFromFile && drillSelectionBar && !drillQuoteEditor && (
        <div
          className="fg-selection-bar fg-drill-selection-bar"
          role="toolbar"
          aria-label="引用文件内容"
          data-drill-selection-toolbar="true"
          style={{ top: `${drillSelectionBar.top}px`, left: `${drillSelectionBar.left}px` }}
          onMouseDown={(e) => e.preventDefault()}
        >
          <button
            type="button"
            className="fg-selection-btn"
            data-drill-selection-quote="true"
            onClick={() => {
              const readerW = drillReaderRef.current?.getBoundingClientRect?.()?.width || 480;
              const popW = 340;
              const clampedLeft = Math.max(12, Math.min(drillSelectionBar.left, Math.max(12, Math.round(readerW - popW - 12))));
              setDrillQuoteEditor({
                ...drillSelectionBar,
                left: clampedLeft,
                note: '',
              });
              setDrillSelectionBar(null);
            }}
          >
            <ShellIcon name="quote" />
            <span>引用</span>
          </button>
        </div>
      )}
      {onQuoteFromFile && drillQuoteEditor && (
        <div
          className="fg-quote-popover fg-drill-quote-popover"
          role="dialog"
          aria-label="引用文件内容并提问"
          data-drill-quote-popover="true"
          style={{ top: `${drillQuoteEditor.top}px`, left: `${drillQuoteEditor.left}px` }}
        >
          <div className="fg-quote-popover-excerpt">
            <ShellIcon name="quote" />
            <span>{drillQuoteEditor.heading} · {drillQuoteEditor.text}</span>
          </div>
          <textarea
            ref={drillQuoteInputRef}
            className="fg-quote-popover-input"
            data-drill-quote-input="true"
            rows={2}
            placeholder="添加评论..."
            value={drillQuoteEditor.note}
            onChange={(e) => setDrillQuoteEditor((prev) => (prev ? { ...prev, note: e.target.value } : null))}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault();
                setDrillQuoteEditor(null);
              } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                onQuoteFromFile({
                  text: drillQuoteEditor.text,
                  ...(drillQuoteEditor.note.trim() ? { note: drillQuoteEditor.note.trim() } : {}),
                  heading: drillQuoteEditor.heading,
                  path: drillQuoteEditor.path,
                  ...(drillQuoteEditor.prefix ? { prefix: drillQuoteEditor.prefix } : {}),
                  ...(drillQuoteEditor.suffix ? { suffix: drillQuoteEditor.suffix } : {}),
                  sendImmediately: Boolean(canQuoteSend),
                });
                setDrillQuoteEditor(null);
              }
            }}
          />
          <div className="fg-quote-popover-foot">
            <button type="button" className="fg-quote-cancel-btn" onClick={() => setDrillQuoteEditor(null)}>
              取消
            </button>
            <button
              type="button"
              className="fg-code-quote-insert-btn"
              data-drill-quote-insert="true"
              onClick={() => {
                onQuoteFromFile({
                  text: drillQuoteEditor.text,
                  ...(drillQuoteEditor.note.trim() ? { note: drillQuoteEditor.note.trim() } : {}),
                  heading: drillQuoteEditor.heading,
                  path: drillQuoteEditor.path,
                  ...(drillQuoteEditor.prefix ? { prefix: drillQuoteEditor.prefix } : {}),
                  ...(drillQuoteEditor.suffix ? { suffix: drillQuoteEditor.suffix } : {}),
                  sendImmediately: false,
                });
                setDrillQuoteEditor(null);
              }}
            >
              <ShellIcon name="quote" />
              <span>引用</span>
            </button>
            <button
              type="button"
              className="fg-code-quote-send-btn"
              data-drill-quote-send="true"
              aria-label="立即发送"
              data-tooltip="立即发送 (⌘⏎)"
              disabled={!canQuoteSend}
              onClick={() => {
                onQuoteFromFile({
                  text: drillQuoteEditor.text,
                  ...(drillQuoteEditor.note.trim() ? { note: drillQuoteEditor.note.trim() } : {}),
                  heading: drillQuoteEditor.heading,
                  path: drillQuoteEditor.path,
                  ...(drillQuoteEditor.prefix ? { prefix: drillQuoteEditor.prefix } : {}),
                  ...(drillQuoteEditor.suffix ? { suffix: drillQuoteEditor.suffix } : {}),
                  sendImmediately: true,
                });
                setDrillQuoteEditor(null);
              }}
            >
              <ShellIcon name="arrowUp" />
            </button>
          </div>
        </div>
      )}
      <div
        className="fg-file-tabs-bar fg-drill-bar"
        data-file-tabs-bar="true"
        data-single-tab={openFileTabs.length <= 1 ? 'true' : undefined}
        role="tablist"
        aria-label="已打开文件标签页"
      >
        <div className="fg-drill-bar-left">
          <button
            type="button"
            role="tab"
            aria-selected="false"
            className="fg-drill-back fg-file-tab-tree-btn"
            data-file-tab="__tree__"
            data-drill-back="true"
            onClick={() => {
              onExitDrill();
              onTabChange('files');
            }}
          >
            <ShellIcon name="chevronLeft" />
            <span>文件</span>
          </button>
          {openFileTabs.length <= 1 ? (
            <div
              className="fg-file-tab fg-drill-single-crumb"
              data-file-tab={drillFile.path}
              data-active="true"
            >
              <FileTypeIcon name={drillFile.name} mimeType={drillFile.mimeType} sourceType={drillFile.sourceType} size={13} />
              <span className="fg-drill-breadcrumbs" data-drill-breadcrumbs="true" title={drillFile.path}>
                {drillFile.path.split('/').map((seg, idx, arr) => (
                  <React.Fragment key={`${seg}-${idx}`}>
                    {idx > 0 && <span className="fg-drill-crumb-sep" aria-hidden="true">/</span>}
                    <span className={idx === arr.length - 1 ? 'fg-drill-filename fg-drill-crumb-leaf' : 'fg-drill-crumb-dir'}>
                      {idx === arr.length - 1 ? (drillFile.title || seg) : seg}
                    </span>
                  </React.Fragment>
                ))}
              </span>
              <button
                type="button"
                className="fg-file-tab-close"
                data-file-tab-close={drillFile.path}
                aria-label={`关闭 ${drillFile.name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onCloseTab(drillFile.path);
                }}
              >
                <ShellIcon name="close" />
              </button>
            </div>
          ) : (
            <div className="fg-file-tabs-strip">
              {openFileTabs.map((tab) => {
                const isTabActive = activeFileTabPath === tab.path;
                return (
                  <div
                    key={tab.path}
                    className="fg-file-tab"
                    data-file-tab={tab.path}
                    data-active={isTabActive ? 'true' : undefined}
                  >
                    <button
                      type="button"
                      role="tab"
                      aria-selected={isTabActive}
                      className="fg-file-tab-btn"
                      data-tooltip={tab.path}
                      onClick={() => onOpenTab(tab)}
                    >
                      <FileTypeIcon name={tab.name} mimeType={tab.mimeType} sourceType={tab.sourceType} size={13} />
                      <span className="fg-file-tab-name">{tab.title || tab.name}</span>
                    </button>
                    <button
                      type="button"
                      className="fg-file-tab-close"
                      data-file-tab-close={tab.path}
                      aria-label={`关闭 ${tab.name}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onCloseTab(tab.path);
                      }}
                    >
                      <ShellIcon name="close" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
        <div className="fg-drill-actions">
          {(drillData?.text || drillData?.rawText) && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action fg-drill-copy-btn"
              data-drill-copy="true"
              data-copied={drillCopied ? 'true' : undefined}
              aria-label={`复制 ${drillFile.name}`}
              data-tooltip={drillCopied ? '已复制' : '复制内容'}
              onClick={() => {
                const text = drillData.text || drillData.rawText || '';
                if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                  void navigator.clipboard.writeText(text).catch(() => {});
                }
                setDrillCopied(true);
                if (drillCopyTimerRef.current !== null) {
                  globalThis.clearTimeout(drillCopyTimerRef.current);
                }
                drillCopyTimerRef.current = globalThis.setTimeout(() => {
                  setDrillCopied(false);
                  drillCopyTimerRef.current = null;
                }, 1400) as unknown as number;
              }}
            >
              <ShellIcon name={drillCopied ? 'check' : 'copy'} />
            </Button>
          )}
          {(drillData?.downloadUrl || drillFile.downloadUrl || drillFile.previewUrl) && (
            <a
              className="rwb-button fg-icon-action"
              data-variant="ghost"
              data-size="sm"
              href={sanitizeHref(drillData?.downloadUrl || drillFile.downloadUrl || drillFile.previewUrl)}
              download={drillFile.name}
              aria-label={`下载 ${drillFile.name}`}
              data-tooltip="下载"
            >
              <ShellIcon name="download" />
            </a>
          )}
          <Button
            size="sm"
            variant="ghost"
            className="fg-icon-action"
            aria-label={`全屏预览 ${drillFile.name}`}
            data-tooltip="全屏查看"
            onClick={() => onFullscreenPreview(drillFile)}
          >
            <ShellIcon name="maximize" />
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="fg-icon-action fg-drill-tree-toggle"
            data-drill-tree-toggle="true"
            aria-pressed={sideTreeOpen}
            aria-label={sideTreeOpen ? '隐藏文件树' : '显示文件树'}
            data-tooltip={sideTreeOpen ? '隐藏文件树' : '显示文件树'}
            onClick={() => setSideTreeOpen((v) => !v)}
          >
            <ShellIcon name="panel" />
          </Button>
        </div>
      </div>
      <div
        ref={drillSplitRef}
        className="fg-drill-split"
        data-side-tree-open={sideTreeOpen ? 'true' : 'false'}
        data-resizing={drillTreeDragging ? 'true' : undefined}
      >
        <div
          className="fg-desk-scroll fg-drill-body"
          ref={panelScrollRef}
          onWheel={(e) => {
            if (e.deltaY < 0) onReleaseAutoFollow();
          }}
          onTouchStart={(e) => {
            onTouchStartY(e.touches?.[0]?.clientY ?? 0);
          }}
          onTouchMove={(e) => {
            onTouchMoveY(e.touches?.[0]?.clientY);
          }}
          onScroll={(e) => onPanelScroll(e.currentTarget)}
        >
          {drillLoading && !drillData && <p className="fg-empty" role="status">正在读取 {drillFile.name}…</p>}
          {drillError && <p role="alert" className="fg-error">{drillError}</p>}
          {drillData && (
            <>
              {drillData.kind === 'chart' && (drillData.chartSpec || parseInteractiveChartSpec(drillData.text)) && (
                <FinGPTInteractiveChart
                  spec={(drillData.chartSpec || parseInteractiveChartSpec(drillData.text))!}
                  lineageFile={drillFile}
                  onZoom={() => onFullscreenPreview(drillFile)}
                />
              )}
              {drillData.kind === 'image' && (
                <div className="fg-drill-image">
                  <img src={sanitizeHref(drillData.previewUrl)} alt={drillData.name} />
                </div>
              )}
              {drillData.kind === 'table' && (
                <FinGPTSpreadsheetViewer
                  preview={drillData}
                  loadingSheet={drillLoading}
                  compact
                  showDownload={false}
                  onSelectSheet={(sheet) => onSelectSheet(drillFile, sheet)}
                />
              )}
              {drillData.kind === 'text' && (
                /todo\.md$/i.test(drillData.name) && effectiveTodoTree.length > 0 ? (
                  <div className="fg-drill-todo-tree" data-drill-todo-tree="true">
                    <ul className="fg-todo-tree-list">
                      {effectiveTodoTree.map((topic) => (
                        <li
                          key={topic.id}
                          className="fg-todo-tree-topic"
                          data-todo-level="1"
                          data-todo-topic={topic.id}
                          data-done={topic.done ? 'true' : 'false'}
                        >
                          <div className="fg-todo-tree-topic-row">
                            <ShellIcon name={topic.done ? 'checkCircle' : 'completedCircle'} />
                            <span className="fg-todo-tree-num is-num">{topic.number}.</span>
                            <strong className="fg-todo-tree-title">{topic.title}</strong>
                            <span className="fg-todo-tree-ratio is-num">
                              {topic.completedCount}/{topic.totalCount}
                            </span>
                          </div>
                          {topic.children.length > 0 && (
                            <ul className="fg-todo-tree-children">
                              {topic.children.map((child) => (
                                <li
                                  key={child.id}
                                  className="fg-todo-check-item fg-todo-tree-child"
                                  data-todo-level="2"
                                  data-todo-subitem={child.id}
                                  data-checked={child.done ? 'true' : 'false'}
                                  data-done={child.done ? 'true' : 'false'}
                                >
                                  <ShellIcon name={child.done ? 'checkCircle' : 'completedCircle'} />
                                  <span className="fg-todo-tree-num is-num">{child.number}</span>
                                  <span className="fg-todo-tree-child-title">{child.title}</span>
                                  {child.notePath && (
                                    <button
                                      type="button"
                                      className="fg-todo-note-link"
                                      data-open-subnote={child.notePath}
                                      onClick={() =>
                                        onOpenTab({
                                          path: child.notePath!,
                                          name: child.notePath!.split('/').pop() || 'note.md',
                                          title: child.title,
                                          category: 'artifacts',
                                          previewUrl: resolveFinGPTWorkspaceHref(child.notePath!, sessionId) || '',
                                        })
                                      }
                                    >
                                      <FileTypeIcon name={child.notePath} size={13} />
                                      <span>笔记</span>
                                    </button>
                                  )}
                                </li>
                              ))}
                            </ul>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : /\.md$/i.test(drillData.name) ? (
                  <div
                    className="fg-body fg-drill-md"
                    onMouseUp={() => captureDrillMarkdownSelection(drillFile)}
                    onKeyUp={() => captureDrillMarkdownSelection(drillFile)}
                  >
                    <SafeMarkdown
                      content={drillData.text || ''}
                      resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                      resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                      renderLink={(link: SafeMarkdownLinkInfo) => {
                        const allKnown = [...effectiveArtifacts, ...effectiveInputs];
                        const rel = extractFinGPTWorkspaceFilePath(link.rawHref, allKnown);
                        if (!rel) return null;
                        const target = allKnown.find((f) => f.path === rel) || {
                          path: rel,
                          name: rel.split('/').pop() || rel,
                          category: rel.startsWith('uploads/') ? 'uploads' : 'artifacts',
                          previewUrl: resolveFinGPTWorkspaceHref(rel, sessionId) || '',
                        };
                        const safeHref = sanitizeHref(link.resolvedHref || target.previewUrl || resolveFinGPTWorkspaceHref(rel, sessionId)) || '#';
                        return (
                          <a
                            className="fg-inline-file-link"
                            href={safeHref}
                            data-workspace-file-link={target.path}
                            onClick={(e) => {
                              e.preventDefault();
                              e.stopPropagation();
                              onOpenTab(target);
                            }}
                          >
                            <FileTypeIcon name={target.name} mimeType={target.mimeType} size={14} />
                            <span className="fg-inline-file-link-label">{link.label}</span>
                          </a>
                        );
                      }}
                    />
                  </div>
                ) : (
                  <FinGPTCodeViewer
                    code={drillData.text || ''}
                    filename={drillData.name}
                    filePath={drillFile.path}
                    canSend={canQuoteSend}
                    onQuoteLines={onQuoteFromFile}
                  />
                )
              )}
              {drillData.kind === 'pdf' && (
                <iframe className="fg-preview-pdf" title={drillData.name} src={sanitizeHref(drillData.previewUrl)} />
              )}
              {drillData.kind === 'binary' && (
                <div className="fg-preview-binary">
                  <ShellIcon name="document" />
                  <p>当前文件类型暂不支持在线阅读，请下载到本地打开。</p>
                </div>
              )}
            </>
          )}
        </div>
        {sideTreeOpen && (
          <>
            <div
              className="fg-drill-tree-splitter"
              data-drill-tree-splitter="true"
              data-dragging={drillTreeDragging ? 'true' : undefined}
              role="separator"
              tabIndex={0}
              aria-orientation="vertical"
              aria-label="调整文件树宽度"
              aria-valuemin={DRILL_TREE_MIN_WIDTH}
              aria-valuemax={drillTreeMaxWidth}
              aria-valuenow={effectiveDrillTreeWidth}
              onDoubleClick={() => {
                updateDrillTreeWidth(DRILL_TREE_DEFAULT_WIDTH, true);
              }}
              onKeyDown={(e) => {
                if (e.key === 'ArrowLeft') {
                  e.preventDefault();
                  updateDrillTreeWidth(effectiveDrillTreeWidth + 16, true);
                } else if (e.key === 'ArrowRight') {
                  e.preventDefault();
                  updateDrillTreeWidth(effectiveDrillTreeWidth - 16, true);
                } else if (e.key === 'Home') {
                  e.preventDefault();
                  updateDrillTreeWidth(DRILL_TREE_MIN_WIDTH, true);
                } else if (e.key === 'End') {
                  e.preventDefault();
                  updateDrillTreeWidth(drillTreeMaxWidth, true);
                }
              }}
              onPointerDown={(e) => {
                if (!e.isPrimary || e.button !== 0) return;
                e.preventDefault();
                e.currentTarget.setPointerCapture?.(e.pointerId);
                const liveSplitW = drillSplitRef.current?.clientWidth || drillSplitWidth;
                if (liveSplitW > 0 && liveSplitW !== drillSplitWidth) setDrillSplitWidth(liveSplitW);
                drillTreeDragRef.current = {
                  id: e.pointerId,
                  startX: e.clientX,
                  startWidth: effectiveDrillTreeWidth,
                };
                setDrillTreeDragging(true);
              }}
              onPointerMove={(e) => {
                const drag = drillTreeDragRef.current;
                if (!drag || drag.id !== e.pointerId) return;
                const delta = drag.startX - e.clientX;
                updateDrillTreeWidth(drag.startWidth + delta, false);
              }}
              onPointerUp={(e) => {
                const drag = drillTreeDragRef.current;
                if (!drag || drag.id !== e.pointerId) return;
                const delta = drag.startX - e.clientX;
                updateDrillTreeWidth(drag.startWidth + delta, true);
                drillTreeDragRef.current = null;
                setDrillTreeDragging(false);
              }}
              onLostPointerCapture={() => {
                if (!drillTreeDragRef.current) return;
                drillTreeDragRef.current = null;
                setDrillTreeDragging(false);
              }}
            />
            <aside
              className="fg-drill-tree-aside"
              data-drill-tree-aside="true"
              aria-label="工作区文件树"
              style={{ width: `${effectiveDrillTreeWidth}px` }}
            >
              <FileTreeToolbar
                refreshingFiles={refreshingFiles}
                canRefresh={Boolean(m2?.listFiles && sessionId)}
                fileTreeQuery={fileTreeQuery}
                allDirsCollapsed={allDirsCollapsed}
                hasDirs={dirCount > 0}
                onRefresh={onRefreshFiles}
                onQueryChange={onFileTreeQueryChange}
                onToggleAllDirs={onToggleAllDirs}
              />
              <div className="fg-drill-tree-scroll">
                {effectiveInputs.length > 0 && (
                  <div className="fg-panel-block fg-files-inputs-block" data-files-group="inputs">
                    <div className="fg-panel-block-head">
                      <h4>输入资料</h4>
                      <span className="count is-num">{filteredInputs.length}</span>
                    </div>
                    {filteredInputs.length > 0 && (
                      <ul className="fg-file-list">
                        {filteredInputs.map((f) => (
                          <WorkspaceFileRowItem
                            key={f.path}
                            file={f}
                            isInput
                            busyPath={busyPath}
                            sessionId={sessionId}
                            m2={m2}
                            activeInTabs={activeFileTabPath === f.path}
                            onToggleInclude={onToggleInput}
                            onDeleteInput={onDeleteInput}
                            onOpenTab={onOpenTab}
                            onFullscreenPreview={onFullscreenPreview}
                          />
                        ))}
                      </ul>
                    )}
                  </div>
                )}
                <ul className="fg-file-tree" data-file-tree="true" role="tree" aria-label="工作区目录树">
                  <WorkspaceFileTreeNodes
                    nodes={artifactTreeNodes}
                    depth={0}
                    trimmedFileQuery={trimmedFileQuery}
                    collapsedDirs={collapsedDirs}
                    busyPath={busyPath}
                    sessionId={sessionId}
                    m2={m2}
                    activeFileTabPath={activeFileTabPath}
                    showAgentAttribution={showAgentAttribution}
                    onToggleDir={onToggleDir}
                    onOpenTab={onOpenTab}
                    onFullscreenPreview={onFullscreenPreview}
                  />
                </ul>
              </div>
            </aside>
          </>
        )}
      </div>
    </div>
  );
}
