import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Button, notifyToast, ToggleSwitch } from '../../components';
import { ShellIcon } from '../../icons';
import { SafeMarkdown, sanitizeHref } from '../../workspace-utils';
import { resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import type { FinGPTM2Api, FinGPTM3Api, ResearchPanelTabId, UserNotesState } from '../../fingpt-m2-types';
import { downloadBlob, errorText } from './source-formatters';

export function PanelNotesTab({
  hidden,
  activeTab,
  sessionId,
  userNotes,
  m2,
  m3,
  onNoteDraftChange,
}: {
  hidden: boolean;
  activeTab: ResearchPanelTabId;
  sessionId?: string;
  userNotes: UserNotesState;
  m2?: FinGPTM2Api;
  m3?: FinGPTM3Api;
  onNoteDraftChange?: (draft: string) => void;
}) {
  const [noteDraft, setNoteDraft] = useState(userNotes.content);
  const [notesPreviewMode, setNotesPreviewMode] = useState(false);
  const noteEditorRef = useRef<HTMLTextAreaElement | null>(null);
  const [injectToContext, setInjectToContext] = useState(userNotes.injectToContext);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [savingNotesKb, setSavingNotesKb] = useState(false);
  const [noteError, setNoteError] = useState('');
  const [noteErrorRoute, setNoteErrorRoute] = useState('');
  const saveTimerRef = useRef<number | null>(null);
  const lastSavedRef = useRef(userNotes.content);

  useEffect(() => {
    setNotesPreviewMode(false);
  }, [sessionId]);

  useEffect(() => {
    setNoteDraft(userNotes.content);
    setInjectToContext(userNotes.injectToContext);
    lastSavedRef.current = userNotes.content;
    setSaveState('idle');
    setNoteError('');
    setNoteErrorRoute('');
    onNoteDraftChange?.(userNotes.content);
  }, [sessionId, userNotes.content, userNotes.injectToContext]);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    };
  }, []);

  useLayoutEffect(() => {
    const el = noteEditorRef.current;
    if (!el || notesPreviewMode) return;
    el.style.height = 'auto';
    if (el.scrollHeight > 0) {
      el.style.height = `${Math.min(Math.max(el.scrollHeight, 176), 448)}px`;
    }
  }, [noteDraft, notesPreviewMode, activeTab]);

  async function persistNotes(nextContent: string, nextInject?: boolean) {
    if (!m2 || !sessionId) return;
    setSaveState('saving');
    setNoteError('');
    try {
      await m2.saveNotes({
        content: nextContent,
        ...(nextInject !== undefined ? { injectToContext: nextInject } : {}),
      });
      lastSavedRef.current = nextContent;
      setSaveState('saved');
    } catch (err) {
      setSaveState('error');
      setNoteError(errorText(err));
    }
  }

  function handleNoteChange(nextValue: string) {
    setNoteDraft(nextValue);
    onNoteDraftChange?.(nextValue);
    setSaveState('idle');
    if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    if (!m2 || !sessionId) return;
    saveTimerRef.current = window.setTimeout(() => {
      void persistNotes(nextValue);
    }, 600);
  }

  function handleNoteBlur() {
    if (saveTimerRef.current) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    if (noteDraft !== lastSavedRef.current) {
      void persistNotes(noteDraft);
    }
  }

  async function handleToggleInject(next: boolean) {
    const prev = injectToContext;
    setInjectToContext(next);
    if (!m2 || !sessionId) return;
    try {
      await m2.saveNotes({ injectToContext: next });
      notifyToast(next ? '已将研究笔记加入本轮参考上下文' : '已暂停将研究笔记注入上下文');
    } catch (err) {
      setInjectToContext(prev);
      setNoteError(errorText(err));
    }
  }

  function exportLocalMarkdownNote() {
    const content = noteDraft || '# 研究笔记\n';
    downloadBlob(new Blob([content], { type: 'text/markdown;charset=utf-8' }), `FinGPT-研究笔记-${sessionId || 'local'}.md`);
  }

  async function handleSaveNotesToKnowledge() {
    if (!m3 || !sessionId || savingNotesKb) return;
    setSavingNotesKb(true);
    setNoteError('');
    setNoteErrorRoute('');
    try {
      await m3.saveToKnowledge({
        scope: 'notes',
        title: '研究笔记',
        markdown: noteDraft,
      });
      notifyToast('已保存研究笔记到知识库');
    } catch (err) {
      setNoteError(errorText(err));
      if (err && typeof err === 'object' && 'payload' in err) {
        const p = (err as { payload?: { settings_route?: unknown } }).payload;
        if (typeof p?.settings_route === 'string') setNoteErrorRoute(p.settings_route);
      }
    } finally {
      setSavingNotesKb(false);
    }
  }

  const mdExportHref = m2 && sessionId ? sanitizeHref(m2.notesExportUrl('md')) : undefined;
  const docxExportHref = m2 && sessionId ? sanitizeHref(m2.notesExportUrl('docx')) : undefined;

  return (
    <section
      role="tabpanel"
      aria-label="笔记"
      data-panel-view="notes"
      hidden={hidden}
    >
      <div className="fg-panel-block fg-user-notes-block">
        <div className="fg-panel-block-head fg-notes-head-bar">
          <h4>我的研究笔记</h4>
          {saveState !== 'idle' && (
            <span className="fg-note-save-state" role="status">
              {saveState === 'saving'
                ? '保存中…'
                : saveState === 'saved'
                  ? '已自动保存'
                  : '保存失败'}
            </span>
          )}
          <div className="fg-note-export-links">
            {noteDraft.trim().length > 0 && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-note-export-btn"
                data-notes-preview-toggle="true"
                aria-pressed={notesPreviewMode}
                onClick={() => setNotesPreviewMode((v) => !v)}
              >
                <ShellIcon name={notesPreviewMode ? 'edit' : 'eye'} />
                {notesPreviewMode ? '编辑' : '预览'}
              </Button>
            )}
            {m3 && sessionId && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                data-save-notes-kb="true"
                aria-label="保存笔记到知识库"
                data-tooltip="保存到知识库"
                disabled={savingNotesKb || !noteDraft.trim()}
                pending={savingNotesKb}
                onClick={() => void handleSaveNotesToKnowledge()}
              >
                <ShellIcon name="book" />
              </Button>
            )}
            {mdExportHref ? (
              <a className="rwb-button fg-note-export-btn" data-variant="ghost" data-size="sm" href={mdExportHref} download>
                <ShellIcon name="download" />
                .md
              </a>
            ) : (
              <Button size="sm" variant="ghost" className="fg-note-export-btn" onClick={exportLocalMarkdownNote}>
                <ShellIcon name="download" />
                .md
              </Button>
            )}
            {docxExportHref && (
              <a className="rwb-button fg-note-export-btn" data-variant="ghost" data-size="sm" href={docxExportHref} download>
                <ShellIcon name="download" />
                .docx
              </a>
            )}
          </div>
        </div>

        {notesPreviewMode && noteDraft.trim().length > 0 ? (
          <div
            className="fg-user-notes-preview fg-body"
            data-notes-preview="true"
            title="双击进入编辑"
            onDoubleClick={() => setNotesPreviewMode(false)}
          >
            <SafeMarkdown
              content={noteDraft}
              resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
              resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
            />
          </div>
        ) : (
          <textarea
            ref={noteEditorRef}
            className="fg-user-notes-editor"
            aria-label="我的研究笔记 Markdown 编辑器"
            placeholder="记录研究假设、关键数据或待核实清单（支持 Markdown，自动保存）…"
            rows={7}
            value={noteDraft}
            onChange={(e) => handleNoteChange(e.target.value)}
            onBlur={handleNoteBlur}
          />
        )}

        <div className="fg-note-footer-bar">
          <div className="fg-note-inject-row">
            <ToggleSwitch
              label="作为本轮参考上下文"
              checked={injectToContext}
              disabled={!m2 || !sessionId}
              onChange={(e) => void handleToggleInject(e.target.checked)}
            />
          </div>
          {noteDraft.trim().length > 0 && (
            <span className="fg-note-char-count is-num">{noteDraft.trim().length} 字</span>
          )}
        </div>

        {noteError && (
          <small role="alert" className="fg-error">
            {noteError}
            {noteErrorRoute && (
              <>
                {' '}
                <a href={noteErrorRoute}>前往设置</a>
              </>
            )}
          </small>
        )}
      </div>
    </section>
  );
}
