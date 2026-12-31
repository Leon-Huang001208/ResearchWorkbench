import React, { useEffect, useState, type FormEvent } from 'react';
import { Button, Field, Select } from '../components';
import type { OverlaysHostProps } from '../workspace-types';

type DocumentEditorState = NonNullable<OverlaysHostProps['documentEditor']>;

export function useDocumentEditorForm(props: OverlaysHostProps) {
  const editor = props.documentEditor;
  const open = Boolean(editor?.open);
  const creating = editor?.creating || null;
  const revisionKey = editor
    ? `${editor.sessionId}:${editor.creating || 'edit'}:${editor.revision || ''}:${editor.fileName || ''}`
    : '';

  const [createValues, setCreateValues] = useState<Record<string, string>>(() =>
    creating ? defaultCreateDraft(creating, editor?.draft) : {},
  );
  const [editTarget, setEditTarget] = useState<number>(0);
  const [editValue, setEditValue] = useState<string>('');
  const [editValueType, setEditValueType] = useState<'string' | 'number' | 'boolean'>('string');
  const [editMode, setEditMode] = useState<string>('file');

  useEffect(() => {
    if (!editor?.open) return;
    if (editor.creating) {
      setCreateValues(defaultCreateDraft(editor.creating, editor.draft));
      return;
    }
    const targets = editor.targets || [];
    const draft = editor.draft || {};
    const initialTarget =
      typeof draft.target === 'number' && targets[draft.target] ? draft.target : 0;
    const targetItem = targets[initialTarget];
    setEditTarget(initialTarget);
    setEditValue(typeof draft.value === 'string' ? draft.value : String(targetItem?.value ?? ''));
    setEditValueType(
      draft.value_type === 'number' || draft.value_type === 'boolean' || draft.value_type === 'string'
        ? draft.value_type
        : targetItem?.valueType || 'string',
    );
    setEditMode(typeof draft.mode === 'string' ? draft.mode : 'file');
  }, [open, revisionKey]);

  const title = !editor
    ? '文档操作'
    : editor.creating
      ? `新建 ${editor.creating === 'docx' ? 'Word' : editor.creating === 'pptx' ? 'PowerPoint' : 'Excel'} 文件`
      : editor.fileName || 'Office 文档操作';

  const handleCreateSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!editor || editor.busy) return;
    props.onDocumentCreateSubmit?.({ ...createValues, format: editor.creating || '' });
  };

  const handleEditSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!editor || editor.busy) return;
    props.onDocumentEditSubmit?.({
      target: String(editTarget),
      value: editValue,
      value_type: editValueType,
      mode: editMode,
    });
  };

  const handleCreateUpdate = (next: Record<string, string>) => {
    setCreateValues(next);
    props.onDocumentDraftChange?.(next);
  };

  const handleTargetChange = (idx: number) => {
    const selected = editor?.targets?.[idx];
    setEditTarget(idx);
    if (selected) {
      setEditValue(selected.value);
      setEditValueType(selected.valueType);
    }
    props.onDocumentTargetChange?.(idx);
    props.onDocumentDraftChange?.({
      target: idx,
      value: selected?.value ?? '',
      value_type: selected?.valueType ?? 'string',
      mode: editMode,
    });
  };

  const handleValueChange = (nextVal: string) => {
    setEditValue(nextVal);
    props.onDocumentDraftChange?.({
      target: editTarget,
      value: nextVal,
      value_type: editValueType,
      mode: editMode,
    });
  };

  const handleValueTypeChange = (nextType: 'string' | 'number' | 'boolean') => {
    setEditValueType(nextType);
    props.onDocumentDraftChange?.({
      target: editTarget,
      value: editValue,
      value_type: nextType,
      mode: editMode,
    });
  };

  const handleModeChange = (nextMode: string) => {
    setEditMode(nextMode);
    props.onDocumentDraftChange?.({
      target: editTarget,
      value: editValue,
      value_type: editValueType,
      mode: nextMode,
    });
  };

  return {
    editor,
    open,
    creating,
    title,
    createValues,
    editTarget,
    editValue,
    editValueType,
    editMode,
    handleCreateSubmit,
    handleEditSubmit,
    handleCreateUpdate,
    handleTargetChange,
    handleValueChange,
    handleValueTypeChange,
    handleModeChange,
  };
}

export function defaultCreateDraft(
  format: 'docx' | 'xlsx' | 'pptx',
  existing?: Record<string, unknown> | null,
): Record<string, string> {
  if (existing && typeof existing === 'object') {
    return Object.fromEntries(Object.entries(existing).map(([k, v]) => [k, String(v ?? '')]));
  }
  if (format === 'pptx') {
    return {
      slide1_title: '研究概览',
      slide1_body: '本页保持不变',
      slide2_title: '结论版本 A',
      slide2_body: '样本数为 2',
    };
  }
  if (format === 'docx') {
    return {
      title: 'Word 验收报告',
      paragraphs: '这段内容保持不变。\n报告版本 A。',
      table: '项目\t数值\n样本\t2',
      mode: 'file',
    };
  }
  return {
    sheet1_name: 'Inputs',
    sheet1_rows: '数值\n2\n3',
    sheet2_name: 'Summary',
    sheet2_rows: '合计\t=SUM(Inputs!A2:A3)',
  };
}

export function DocumentCreateFields({
  creating,
  busy,
  createValues,
  onUpdateValues,
  onClose,
}: {
  creating: 'docx' | 'xlsx' | 'pptx';
  busy: boolean;
  createValues: Record<string, string>;
  onUpdateValues: (next: Record<string, string>) => void;
  onClose?: () => void;
}) {
  const updateField = (key: string, value: string) => {
    onUpdateValues({ ...createValues, [key]: value });
  };

  return (
    <fieldset disabled={busy} className="rwb-overlay-fieldset">
      {creating === 'pptx' ? (
        <>
          <Field id="doc-slide1-title" label="第 1 页标题">
            {(attrs) => (
              <input
                {...attrs}
                name="slide1_title"
                value={createValues.slide1_title || ''}
                onChange={(e) => updateField('slide1_title', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-slide1-body" label="第 1 页正文">
            {(attrs) => (
              <textarea
                {...attrs}
                name="slide1_body"
                rows={4}
                value={createValues.slide1_body || ''}
                onChange={(e) => updateField('slide1_body', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-slide2-title" label="第 2 页标题">
            {(attrs) => (
              <input
                {...attrs}
                name="slide2_title"
                value={createValues.slide2_title || ''}
                onChange={(e) => updateField('slide2_title', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-slide2-body" label="第 2 页正文">
            {(attrs) => (
              <textarea
                {...attrs}
                name="slide2_body"
                rows={4}
                value={createValues.slide2_body || ''}
                onChange={(e) => updateField('slide2_body', e.currentTarget.value)}
              />
            )}
          </Field>
        </>
      ) : creating === 'docx' ? (
        <>
          <Field id="doc-title" label="标题">
            {(attrs) => (
              <input
                {...attrs}
                name="title"
                value={createValues.title || ''}
                onChange={(e) => updateField('title', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-paragraphs" label="段落（每行一段）">
            {(attrs) => (
              <textarea
                {...attrs}
                name="paragraphs"
                rows={4}
                value={createValues.paragraphs || ''}
                onChange={(e) => updateField('paragraphs', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-table" label="表格（制表符分列，每行一行）">
            {(attrs) => (
              <textarea
                {...attrs}
                name="table"
                rows={4}
                value={createValues.table || ''}
                onChange={(e) => updateField('table', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-create-mode" label="执行方式">
            {(attrs) => (
              <Select
                {...attrs}
                name="mode"
                value={createValues.mode || 'file'}
                onChange={(e) => updateField('mode', e.currentTarget.value)}
              >
                <option value="file">文件处理</option>
                <option value="native">本机 Word 操作</option>
              </Select>
            )}
          </Field>
          <p className="muted small">
            本机操作会创建、保存并重新打开本任务文稿；Office 可能要求单文件访问授权。
          </p>
        </>
      ) : (
        <>
          <Field id="doc-sheet1-name" label="工作表 1 名称">
            {(attrs) => (
              <input
                {...attrs}
                name="sheet1_name"
                value={createValues.sheet1_name || ''}
                onChange={(e) => updateField('sheet1_name', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-sheet1-rows" label="工作表 1 内容（制表符分列）">
            {(attrs) => (
              <textarea
                {...attrs}
                name="sheet1_rows"
                rows={4}
                value={createValues.sheet1_rows || ''}
                onChange={(e) => updateField('sheet1_rows', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-sheet2-name" label="工作表 2 名称（可留空）">
            {(attrs) => (
              <input
                {...attrs}
                name="sheet2_name"
                value={createValues.sheet2_name || ''}
                onChange={(e) => updateField('sheet2_name', e.currentTarget.value)}
              />
            )}
          </Field>
          <Field id="doc-sheet2-rows" label="工作表 2 内容（制表符分列）">
            {(attrs) => (
              <textarea
                {...attrs}
                name="sheet2_rows"
                rows={4}
                value={createValues.sheet2_rows || ''}
                onChange={(e) => updateField('sheet2_rows', e.currentTarget.value)}
              />
            )}
          </Field>
          <p className="muted small">公式将保留但未重算；真实计算需另用 Excel。</p>
        </>
      )}
      <div className="button-row">
        <Button type="button" data-document-close="" disabled={busy} onClick={onClose}>
          关闭
        </Button>
        <Button type="submit" variant="primary" pending={busy}>
          {busy ? '正在生成…' : '生成文件'}
        </Button>
      </div>
    </fieldset>
  );
}

export function DocumentEditFields({
  editor,
  editTarget,
  editValue,
  editValueType,
  editMode,
  safeDownloadUrl,
  onTargetChange,
  onValueChange,
  onValueTypeChange,
  onModeChange,
  onClose,
}: {
  editor: DocumentEditorState;
  editTarget: number;
  editValue: string;
  editValueType: 'string' | 'number' | 'boolean';
  editMode: string;
  safeDownloadUrl?: string;
  onTargetChange: (idx: number) => void;
  onValueChange: (val: string) => void;
  onValueTypeChange: (val: 'string' | 'number' | 'boolean') => void;
  onModeChange: (val: string) => void;
  onClose?: () => void;
}) {
  return (
    <fieldset disabled={Boolean(editor.busy)} className="rwb-overlay-fieldset">
      <Field id="doc-edit-target" label="修改位置">
        {(attrs) => (
          <Select
            {...attrs}
            name="target"
            data-document-target=""
            value={String(editTarget)}
            onChange={(e) => onTargetChange(Number(e.currentTarget.value))}
          >
            {editor.targets?.map((t) => (
              <option key={t.index} value={String(t.index)}>
                {t.label}
              </option>
            ))}
          </Select>
        )}
      </Field>

      <Field id="doc-edit-value" label="新内容">
        {(attrs) => (
          <textarea
            {...attrs}
            name="value"
            rows={4}
            value={editValue}
            onChange={(e) => onValueChange(e.currentTarget.value)}
          />
        )}
      </Field>

      {editor.format === 'xlsx' ? (
        <Field id="doc-edit-value-type" label="值类型">
          {(attrs) => (
            <Select
              {...attrs}
              name="value_type"
              value={editValueType}
              onChange={(e) =>
                onValueTypeChange(e.currentTarget.value as 'string' | 'number' | 'boolean')
              }
            >
              <option value="string">文本</option>
              <option value="number">数字</option>
              <option value="boolean">布尔值</option>
            </Select>
          )}
        </Field>
      ) : null}

      <Field id="doc-edit-mode" label="执行方式">
        {(attrs) => (
          <Select
            {...attrs}
            name="mode"
            value={editMode}
            onChange={(e) => onModeChange(e.currentTarget.value)}
          >
            <option value="file">文件处理</option>
            <option value="native">本机 Office 操作</option>
          </Select>
        )}
      </Field>

      <p className="muted small">
        原件保持不变；修改会生成新文件。复杂修订和嵌入对象可能无法处理。
      </p>

      <div className="button-row">
        <Button
          type="button"
          data-document-close=""
          disabled={Boolean(editor.busy)}
          onClick={onClose}
        >
          关闭
        </Button>
        <Button type="submit" variant="primary" pending={Boolean(editor.busy)}>
          保存新版本
        </Button>
        {safeDownloadUrl ? (
          <a
            className="rwb-button"
            href={safeDownloadUrl}
            download={editor.downloadName || undefined}
          >
            下载新版本
          </a>
        ) : null}
      </div>
    </fieldset>
  );
}
