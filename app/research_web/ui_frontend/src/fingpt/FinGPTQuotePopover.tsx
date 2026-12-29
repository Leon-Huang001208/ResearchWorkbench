import React from 'react';
import { ShellIcon } from '../icons';
import type { QuoteEditorState, SelectionBarState } from './fingpt-types';

export function FinGPTSelectionToolbar({
  selectionBar,
  canExcerpt,
  onQuote,
  onExcerpt,
}: {
  selectionBar: SelectionBarState;
  canExcerpt: boolean;
  onQuote: () => void;
  onExcerpt: () => void;
}) {
  return (
    <div
      className="fg-selection-bar"
      role="toolbar"
      aria-label="选中文本操作"
      data-selection-toolbar="true"
      style={{ top: `${selectionBar.top}px`, left: `${selectionBar.left}px` }}
      onMouseDown={(e) => e.preventDefault()}
    >
      <button
        type="button"
        className="fg-selection-btn"
        data-selection-quote="true"
        data-selection-followup="true"
        onClick={onQuote}
      >
        <ShellIcon name="quote" />
        <span>引用</span>
      </button>
      {canExcerpt && (
        <button
          type="button"
          className="fg-selection-btn"
          data-selection-excerpt="true"
          onClick={onExcerpt}
        >
          <ShellIcon name="bookmark" />
          <span>摘录到笔记</span>
        </button>
      )}
    </div>
  );
}

export function FinGPTQuotePopover({
  editor,
  inputRef,
  canSend,
  onNoteChange,
  onCancel,
  onSave,
}: {
  editor: QuoteEditorState;
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
  canSend: boolean;
  onNoteChange: (nextNote: string) => void;
  onCancel: () => void;
  onSave: (sendImmediately: boolean) => void;
}) {
  const isEdit = editor.mode === 'edit';
  const style: React.CSSProperties | undefined = isEdit
    ? editor.anchorLeft !== undefined
      ? { left: `${editor.anchorLeft}px` }
      : undefined
    : { top: `${editor.top}px`, left: `${editor.left}px` };

  return (
    <div
      className={isEdit ? 'fg-quote-popover fg-quote-popover-inline' : 'fg-quote-popover'}
      role="dialog"
      aria-label={isEdit ? '编辑引用批注' : '添加引用批注'}
      data-quote-popover="true"
      style={style}
    >
      <textarea
        ref={inputRef}
        className="fg-quote-popover-input"
        data-quote-note-input="true"
        rows={2}
        placeholder="添加批注（可选）..."
        value={editor.note}
        onChange={(e) => onNoteChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault();
            onCancel();
          } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            onSave(true);
          } else if (e.key === 'Enter' && !e.shiftKey && !(e.nativeEvent as KeyboardEvent).isComposing) {
            e.preventDefault();
            onSave(false);
          }
        }}
      />
      <div className="fg-quote-popover-foot">
        <button type="button" className="fg-quote-cancel-btn" data-quote-cancel="true" onClick={onCancel}>
          取消
        </button>
        <button type="button" className="fg-quote-save-btn" data-quote-save="true" onClick={() => onSave(false)}>
          <span>保存</span>
          <kbd>↵</kbd>
        </button>
        <button
          type="button"
          className="fg-quote-send-btn"
          data-quote-send="true"
          disabled={!canSend}
          onClick={() => onSave(true)}
        >
          <span>发送</span>
          <kbd>⌘↵</kbd>
        </button>
      </div>
    </div>
  );
}
