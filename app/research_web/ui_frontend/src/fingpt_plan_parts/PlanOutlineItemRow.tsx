import React from 'react';
import { ShellIcon } from '../icons';
import { splitChapterDisplay } from './planParser';
import type { EditablePlanItem, EditablePlanSubtask } from './planTypes';

export interface PlanOutlineItemRowProps {
  item: EditablePlanItem;
  idx: number;
  totalCount: number;
  isDeepOrigin: boolean;
  isEditing: boolean;
  editDraft: string;
  isExpanded: boolean;
  editingSubtask: { itemId: string; subId: string } | null;
  subEditDraft: string;
  addingSubForId: string | null;
  newSubText: string;
  addSubInputRef: React.RefObject<HTMLInputElement | null>;
  draggedId: string | null;
  dragOverId: string | null;
  rowBtnRef: (el: HTMLButtonElement | null) => void;
  onDragStart: (itemId: string, e: React.DragEvent<HTMLLIElement>) => void;
  onDragOver: (itemId: string, e: React.DragEvent<HTMLLIElement>) => void;
  onDragLeave: (itemId: string) => void;
  onDrop: (itemId: string, e: React.DragEvent<HTMLLIElement>) => void;
  onDragEnd: () => void;
  onToggleChecked: (itemId: string, checked: boolean) => void;
  onEditDraftChange: (val: string) => void;
  onCommitEdit: (itemId: string) => void;
  onCancelEdit: () => void;
  onStartEdit: (item: EditablePlanItem) => void;
  onToggleExpanded: (itemId: string) => void;
  onMoveItem: (idx: number, delta: -1 | 1) => void;
  onRemoveItem: (itemId: string) => void;
  onToggleSubtask: (itemId: string, subId: string, checked: boolean) => void;
  onStartSubtaskEdit: (itemId: string, sub: EditablePlanSubtask) => void;
  onSubEditDraftChange: (val: string) => void;
  onCommitSubtaskEdit: (itemId: string, subId: string) => void;
  onCancelSubtaskEdit: () => void;
  onRemoveSubtask: (itemId: string, subId: string) => void;
  onOpenAddSubtask: (itemId: string) => void;
  onNewSubTextChange: (val: string) => void;
  onAddSubtask: (itemId: string) => void;
  onCloseAddSubtask: () => void;
}

export function PlanOutlineItemRow({
  item,
  idx,
  totalCount,
  isDeepOrigin,
  isEditing,
  editDraft,
  isExpanded,
  editingSubtask,
  subEditDraft,
  addingSubForId,
  newSubText,
  addSubInputRef,
  draggedId,
  dragOverId,
  rowBtnRef,
  onDragStart,
  onDragOver,
  onDragLeave,
  onDrop,
  onDragEnd,
  onToggleChecked,
  onEditDraftChange,
  onCommitEdit,
  onCancelEdit,
  onStartEdit,
  onToggleExpanded,
  onMoveItem,
  onRemoveItem,
  onToggleSubtask,
  onStartSubtaskEdit,
  onSubEditDraftChange,
  onCommitSubtaskEdit,
  onCancelSubtaskEdit,
  onRemoveSubtask,
  onOpenAddSubtask,
  onNewSubTextChange,
  onAddSubtask,
  onCloseAddSubtask,
}: PlanOutlineItemRowProps) {
  const parts = splitChapterDisplay(item.text);
  const isDragOver = dragOverId === item.id && draggedId !== item.id;
  const editRows = editDraft.includes('\n') || editDraft.length > 48 ? 2 : 1;
  const subtasks = isDeepOrigin ? item.subtasks || [] : [];
  const hasSubtasks = subtasks.length > 0;
  const checkedSubCount = subtasks.filter((s) => s.checked && s.text.trim().length > 0).length;
  const subCountLabel =
    checkedSubCount === subtasks.length
      ? `${subtasks.length} 项`
      : `${checkedSubCount}/${subtasks.length} 项`;
  const rowBusy = isEditing || editingSubtask?.itemId === item.id || addingSubForId === item.id;

  return (
    <li
      draggable={!rowBusy}
      className={`fg-plan-outline-row${item.checked ? '' : ' is-unchecked'}${isEditing ? ' is-editing' : ''}${draggedId === item.id ? ' is-dragging' : ''}${isDragOver ? ' is-drag-over' : ''}`}
      data-plan-outline-row={item.id}
      onDragStart={(e) => {
        if (rowBusy) return;
        onDragStart(item.id, e);
      }}
      onDragOver={(e) => onDragOver(item.id, e)}
      onDragLeave={() => onDragLeave(item.id)}
      onDrop={(e) => onDrop(item.id, e)}
      onDragEnd={onDragEnd}
    >
      <div className="fg-plan-outline-row-head">
        <label className={`fg-plan-outline-checkbox${item.checked ? ' is-checked' : ''}`}>
          <input
            type="checkbox"
            className="fg-plan-outline-check"
            aria-label={`勾选提纲项 ${item.text}`}
            checked={item.checked}
            onChange={(e) => onToggleChecked(item.id, e.target.checked)}
          />
          <span className="fg-plan-outline-box" aria-hidden="true">
            {item.checked ? <ShellIcon name="check" /> : null}
          </span>
        </label>
        <span className="fg-plan-outline-num is-num" aria-hidden="true">
          {String(idx + 1).padStart(2, '0')}
        </span>
        {isEditing ? (
          <div className="fg-plan-outline-editor-wrap">
            <textarea
              className="fg-plan-outline-editor"
              aria-label="编辑研究提纲条目"
              rows={editRows}
              autoFocus
              value={editDraft}
              onChange={(e) => onEditDraftChange(e.target.value)}
              onBlur={() => onCommitEdit(item.id)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  onCommitEdit(item.id);
                } else if (e.key === 'Escape') {
                  e.preventDefault();
                  onCancelEdit();
                }
              }}
            />
            <div className="fg-plan-outline-editor-bar">
              <span className="fg-plan-outline-editor-tip">Enter 保存 · Esc 取消</span>
              <div className="fg-plan-outline-editor-btns">
                <button
                  type="button"
                  className="fg-plan-outline-editor-btn"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={onCancelEdit}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="fg-plan-outline-editor-btn is-primary"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => onCommitEdit(item.id)}
                >
                  保存
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="fg-plan-outline-item-main">
            <button
              ref={rowBtnRef}
              type="button"
              className="fg-plan-outline-text"
              data-plan-outline-edit={item.id}
              title="点击修改该章节，拖拽可调整顺序"
              onClick={() => onStartEdit(item)}
            >
              <span className="fg-plan-outline-item-title">{parts.title}</span>
              {parts.scope && (
                <>
                  <span className="fg-plan-outline-item-delim">{parts.openDelim}</span>
                  <span className="fg-plan-outline-item-scope">{parts.scope}</span>
                  {parts.closeDelim && (
                    <span className="fg-plan-outline-item-delim">{parts.closeDelim}</span>
                  )}
                </>
              )}
            </button>
          </div>
        )}
        {!isEditing && (
          <div className="fg-plan-outline-row-actions">
            {isDeepOrigin && hasSubtasks && (
              <button
                type="button"
                className={`fg-plan-outline-sub-toggle is-num${isExpanded ? ' is-open' : ''}`}
                data-plan-outline-subtasks-toggle={item.id}
                aria-expanded={isExpanded}
                aria-label={`${isExpanded ? '收起' : '展开'}第 ${idx + 1} 章 ${subtasks.length} 项子任务`}
                onClick={() => onToggleExpanded(item.id)}
              >
                <span>{subCountLabel}</span>
                <ShellIcon name="chevronDown" />
              </button>
            )}
            {totalCount > 1 && (
              <>
                <button
                  type="button"
                  className="fg-plan-outline-move-btn"
                  data-plan-outline-move-up={item.id}
                  aria-label="上移该章节"
                  data-tooltip="上移"
                  disabled={idx === 0}
                  onClick={() => onMoveItem(idx, -1)}
                >
                  <ShellIcon name="chevronUp" />
                </button>
                <button
                  type="button"
                  className="fg-plan-outline-move-btn"
                  data-plan-outline-move-down={item.id}
                  aria-label="下移该章节"
                  data-tooltip="下移"
                  disabled={idx === totalCount - 1}
                  onClick={() => onMoveItem(idx, 1)}
                >
                  <ShellIcon name="chevronDown" />
                </button>
              </>
            )}
            <button
              type="button"
              className="fg-plan-outline-edit-btn"
              data-plan-outline-edit-trigger={item.id}
              aria-label={`修改章节 ${item.text}`}
              data-tooltip="修改"
              onClick={() => onStartEdit(item)}
            >
              <ShellIcon name="pencil" />
            </button>
            <button
              type="button"
              className="fg-plan-outline-remove"
              aria-label="移除该提纲项"
              data-tooltip="移除"
              onClick={() => onRemoveItem(item.id)}
            >
              <ShellIcon name="close" />
            </button>
          </div>
        )}
      </div>
      {isExpanded && (
        <div
          className="fg-plan-outline-subtasks"
          data-plan-outline-subtasks={item.id}
          role="group"
          aria-label={`第 ${idx + 1} 章二级子任务`}
        >
          {subtasks.map((sub, sIdx) => {
            const isSubEditing =
              editingSubtask?.itemId === item.id && editingSubtask?.subId === sub.id;
            return (
              <div
                key={sub.id}
                className={`fg-plan-subtask-row${sub.checked ? '' : ' is-unchecked'}${isSubEditing ? ' is-editing' : ''}`}
                data-plan-subtask-row={sub.id}
              >
                <label className={`fg-plan-outline-checkbox is-sub${sub.checked ? ' is-checked' : ''}`}>
                  <input
                    type="checkbox"
                    className="fg-plan-outline-check"
                    data-plan-subtask-check={sub.id}
                    aria-label={`勾选子任务 ${idx + 1}.${sIdx + 1} ${sub.text}`}
                    checked={sub.checked}
                    onChange={(e) => onToggleSubtask(item.id, sub.id, e.target.checked)}
                  />
                  <span className="fg-plan-outline-box" aria-hidden="true">
                    {sub.checked ? <ShellIcon name="check" /> : null}
                  </span>
                </label>
                <span className="fg-plan-subtask-num is-num" aria-hidden="true">
                  {idx + 1}.{sIdx + 1}
                </span>
                {isSubEditing ? (
                  <input
                    type="text"
                    className="fg-plan-subtask-input"
                    data-plan-subtask-input={sub.id}
                    aria-label={`编辑子任务 ${idx + 1}.${sIdx + 1}`}
                    autoFocus
                    value={subEditDraft}
                    onChange={(e) => onSubEditDraftChange(e.target.value)}
                    onBlur={() => onCommitSubtaskEdit(item.id, sub.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                        e.preventDefault();
                        onCommitSubtaskEdit(item.id, sub.id);
                      } else if (e.key === 'Escape') {
                        e.preventDefault();
                        onCancelSubtaskEdit();
                      }
                    }}
                  />
                ) : (
                  <button
                    type="button"
                    className="fg-plan-subtask-text"
                    data-plan-subtask-edit={sub.id}
                    title="点击修改该子任务"
                    onClick={() => onStartSubtaskEdit(item.id, sub)}
                  >
                    {sub.text}
                  </button>
                )}
                {!isSubEditing && (
                  <button
                    type="button"
                    className="fg-plan-subtask-remove"
                    data-plan-subtask-remove={sub.id}
                    aria-label={`移除子任务 ${idx + 1}.${sIdx + 1}`}
                    data-tooltip="移除"
                    onClick={() => onRemoveSubtask(item.id, sub.id)}
                  >
                    <ShellIcon name="close" />
                  </button>
                )}
              </div>
            );
          })}
          {addingSubForId === item.id ? (
            <div className="fg-plan-subtask-add">
              <input
                ref={addSubInputRef}
                type="text"
                className="fg-plan-subtask-add-input"
                data-plan-subtask-add-input={item.id}
                aria-label={`新增第 ${idx + 1} 章子任务`}
                placeholder="输入二级子任务，按 Enter 确认…"
                value={newSubText}
                onChange={(e) => onNewSubTextChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    onAddSubtask(item.id);
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    onCloseAddSubtask();
                  }
                }}
              />
              <button
                type="button"
                className="fg-plan-outline-editor-btn is-primary"
                data-plan-subtask-add-confirm={item.id}
                disabled={!newSubText.trim()}
                onClick={() => onAddSubtask(item.id)}
              >
                添加
              </button>
              <button
                type="button"
                className="fg-plan-outline-editor-btn"
                onClick={onCloseAddSubtask}
              >
                取消
              </button>
            </div>
          ) : (
            subtasks.length < 12 && (
              <button
                type="button"
                className="fg-plan-subtask-add-trigger"
                data-plan-subtask-add-trigger={item.id}
                onClick={() => onOpenAddSubtask(item.id)}
              >
                <ShellIcon name="plus" />
                <span>添加子任务</span>
              </button>
            )
          )}
        </div>
      )}
    </li>
  );
}
