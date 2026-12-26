import React, { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  Select,
  StatusBanner,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { OverlaysHostProps } from './workspace-types';
import { GLOBAL_INBOX_TOGGLE_EVENT, GlobalInboxDrawer, type RawInboxEvent } from './GlobalInboxDrawer';
import { fetchLiveWorkspaceFeed, isLiveHttpRuntime } from './live-inbox-feed';
import './styles/phase3-ops-overlays.css';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

function setShellInert(inert: boolean) {
  if (typeof document === 'undefined') return;
  const targets = document.querySelectorAll<HTMLElement>('.app-shell, .mobile-backdrop');
  targets.forEach((node) => {
    node.inert = inert;
  });
}

interface CapturedFocusTarget {
  element: HTMLElement | null;
  fallbackSelectors: string[];
}

function escapeAttrValue(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/"/g, '\\"');
}

function captureFocusTarget(active: Element | null): CapturedFocusTarget {
  const el =
    active && typeof (active as HTMLElement).focus === 'function'
      ? (active as HTMLElement)
      : null;
  if (!el) return { element: null, fallbackSelectors: [] };
  const fallbackSelectors: string[] = [];
  const ds = el.dataset;
  if (ds?.assetResearchAction !== undefined) {
    fallbackSelectors.push(
      ds.assetResearchAction
        ? `[data-asset-research-action="${escapeAttrValue(ds.assetResearchAction)}"]`
        : '[data-asset-research-action]',
    );
  }
  if (ds?.scenarioOpen !== undefined) {
    fallbackSelectors.push(
      ds.scenarioOpen
        ? `[data-scenario-open="${escapeAttrValue(ds.scenarioOpen)}"]`
        : '[data-scenario-open]',
    );
  }
  if (ds?.openScenarios !== undefined) {
    fallbackSelectors.push(
      ds.openScenarios
        ? `[data-open-scenarios="${escapeAttrValue(ds.openScenarios)}"]`
        : '[data-open-scenarios]',
    );
  }
  if (ds?.workbenchHandoff !== undefined) {
    fallbackSelectors.push(
      ds.workbenchHandoff
        ? `[data-workbench-handoff="${escapeAttrValue(ds.workbenchHandoff)}"]`
        : '[data-workbench-handoff]',
    );
  }
  if (ds?.packConfigure) {
    fallbackSelectors.push(`[data-pack-configure="${escapeAttrValue(ds.packConfigure)}"]`);
  }
  if (ds?.navProjectMenu) {
    fallbackSelectors.push(`[data-nav-project-menu="${escapeAttrValue(ds.navProjectMenu)}"]`);
  }
  if (ds?.navProjectCreate !== undefined) {
    fallbackSelectors.push('[data-nav-project-create]');
  }
  if (ds?.sessionMenu) {
    fallbackSelectors.push(`[data-session-menu="${escapeAttrValue(ds.sessionMenu)}"]`);
  }
  if (ds?.renameHistory) {
    fallbackSelectors.push(`[data-rename-history="${escapeAttrValue(ds.renameHistory)}"]`);
  }
  if (ds?.deleteHistory) {
    fallbackSelectors.push(`[data-delete-history="${escapeAttrValue(ds.deleteHistory)}"]`);
  }
  if (ds?.purgeSession) {
    fallbackSelectors.push(`[data-purge-session="${escapeAttrValue(ds.purgeSession)}"]`);
  }
  if (el.id) {
    fallbackSelectors.push(`[id="${escapeAttrValue(el.id)}"]`);
  }
  return { element: el, fallbackSelectors };
}

function captureSessionModalFocusTarget(
  active: Element | null,
  sessionId: string | undefined,
  extraSelectors: Array<string | undefined>,
): CapturedFocusTarget {
  const captured = captureFocusTarget(active);
  const seen = new Set(captured.fallbackSelectors);
  const pushUnique = (sel?: string) => {
    if (!sel || seen.has(sel)) return;
    seen.add(sel);
    captured.fallbackSelectors.push(sel);
  };
  for (const sel of extraSelectors) pushUnique(sel);
  if (sessionId) {
    pushUnique(`[data-session-menu="${escapeAttrValue(sessionId)}"]`);
  }
  return captured;
}

function isFocusableElement(node: HTMLElement | null): node is HTMLElement {
  if (!node || node.isConnected === false || typeof node.focus !== 'function') return false;
  if (typeof document !== 'undefined' && (node === document.body || node === document.documentElement)) {
    return false;
  }
  if ((node as HTMLButtonElement).disabled || node.hasAttribute?.('disabled')) return false;
  let cur: HTMLElement | null = node;
  while (cur) {
    if (cur.inert || cur.hasAttribute?.('inert') || cur.hasAttribute?.('hidden')) return false;
    cur = cur.parentElement;
  }
  return true;
}

function trapContainerTabKey(
  event: KeyboardEvent<HTMLElement>,
  container: HTMLElement | null,
): void {
  if (event.key !== 'Tab' || !container) return;
  const controls = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (node) => !node.hasAttribute('disabled') && !node.closest('[hidden], [inert]'),
  );
  if (!controls.length) {
    event.preventDefault();
    container.focus({ preventScroll: true });
    return;
  }
  const first = controls[0];
  const last = controls[controls.length - 1];
  const active = document.activeElement;
  if (event.shiftKey) {
    if (active === first || active === container || !container.contains(active)) {
      event.preventDefault();
      last.focus({ preventScroll: true });
    }
  } else if (active === last || active === container || !container.contains(active)) {
    event.preventDefault();
    first.focus({ preventScroll: true });
  }
}

function resolveCapturedFocusTarget(captured: CapturedFocusTarget | null): HTMLElement | null {
  if (!captured || typeof document === 'undefined') return null;
  if (isFocusableElement(captured.element)) return captured.element;
  for (const selector of captured.fallbackSelectors) {
    const candidate = document.querySelector<HTMLElement>(selector);
    if (isFocusableElement(candidate)) return candidate;
  }
  return null;
}

function restoreCapturedFocus(captured: CapturedFocusTarget | null): void {
  if (!captured || typeof document === 'undefined') return;
  const attempt = () => {
    setShellInert(false);
    const target = resolveCapturedFocusTarget(captured);
    if (target) {
      target.focus({ preventScroll: true });
    }
  };
  attempt();
  if (typeof requestAnimationFrame === 'function') {
    requestAnimationFrame(() => {
      if (typeof document === 'undefined') return;
      const active = document.activeElement as HTMLElement | null;
      if (
        !active ||
        active === document.body ||
        active === document.documentElement ||
        active.isConnected === false
      ) {
        attempt();
      }
    });
  }
}

function defaultCreateDraft(format: 'docx' | 'xlsx' | 'pptx', existing?: Record<string, unknown> | null) {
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

function DocumentEditorModal({ props }: { props: OverlaysHostProps }) {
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
    setEditValue(
      typeof draft.value === 'string' ? draft.value : String(targetItem?.value ?? ''),
    );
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

  const safeDownloadUrl = sanitizeHref(editor?.downloadUrl);

  const handleCreateSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!editor || editor.busy) return;
    props.onDocumentCreateSubmit?.({
      ...createValues,
      format: editor.creating || '',
    });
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

  return (
    <GlassModal
      title={title}
      open={open}
      size="md"
      closeOnBackdrop={!editor?.busy}
      closeOnEscape={!editor?.busy}
      onClose={() => {
        if (!editor?.busy) props.onDocumentClose?.();
      }}
    >
      {editor ? (
        creating ? (
          <div className="rwb-overlay-body">
            {creating !== 'docx' ? (
              <p className="muted small">文件生成；不会启动本机 Office。</p>
            ) : null}
            {editor.error ? <StatusBanner tone="danger">{editor.error}</StatusBanner> : null}
            <form id="document-create-form" className="rwb-overlay-form" onSubmit={handleCreateSubmit}>
              <fieldset disabled={Boolean(editor.busy)} className="rwb-overlay-fieldset">
                {creating === 'pptx' ? (
                  <>
                    <Field id="doc-slide1-title" label="第 1 页标题">
                      {(attrs) => (
                        <input
                          {...attrs}
                          name="slide1_title"
                          value={createValues.slide1_title || ''}
                          onChange={(e) => {
                            const next = { ...createValues, slide1_title: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, slide1_body: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
                        />
                      )}
                    </Field>
                    <Field id="doc-slide2-title" label="第 2 页标题">
                      {(attrs) => (
                        <input
                          {...attrs}
                          name="slide2_title"
                          value={createValues.slide2_title || ''}
                          onChange={(e) => {
                            const next = { ...createValues, slide2_title: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, slide2_body: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, title: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, paragraphs: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, table: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
                        />
                      )}
                    </Field>
                    <Field id="doc-create-mode" label="执行方式">
                      {(attrs) => (
                        <Select
                          {...attrs}
                          name="mode"
                          value={createValues.mode || 'file'}
                          onChange={(e) => {
                            const next = { ...createValues, mode: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, sheet1_name: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, sheet1_rows: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
                        />
                      )}
                    </Field>
                    <Field id="doc-sheet2-name" label="工作表 2 名称（可留空）">
                      {(attrs) => (
                        <input
                          {...attrs}
                          name="sheet2_name"
                          value={createValues.sheet2_name || ''}
                          onChange={(e) => {
                            const next = { ...createValues, sheet2_name: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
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
                          onChange={(e) => {
                            const next = { ...createValues, sheet2_rows: e.currentTarget.value };
                            setCreateValues(next);
                            props.onDocumentDraftChange?.(next);
                          }}
                        />
                      )}
                    </Field>
                    <p className="muted small">公式将保留但未重算；真实计算需另用 Excel。</p>
                  </>
                )}
                <div className="button-row">
                  <Button
                    type="button"
                    data-document-close=""
                    disabled={Boolean(editor.busy)}
                    onClick={() => props.onDocumentClose?.()}
                  >
                    关闭
                  </Button>
                  <Button type="submit" variant="primary" pending={Boolean(editor.busy)}>
                    {editor.busy ? '正在生成…' : '生成文件'}
                  </Button>
                </div>
              </fieldset>
            </form>
          </div>
        ) : (
          <div className="rwb-overlay-body">
            {editor.busy ? <p role="status">正在执行文档操作…</p> : null}
            {editor.error ? <StatusBanner tone="danger">{editor.error}</StatusBanner> : null}
            {editor.statusLine ? <p className="small">{editor.statusLine}</p> : null}
            {editor.cleanupLine ? <p className="small muted">{editor.cleanupLine}</p> : null}
            {editor.calculationLine ? <p className="small muted">{editor.calculationLine}</p> : null}

            {editor.targets && editor.targets.length > 0 ? (
              <form
                id="document-edit-form"
                className="rwb-overlay-form"
                data-document-revision={editor.revision || ''}
                data-document-busy={editor.busy ? 'true' : 'false'}
                onSubmit={handleEditSubmit}
              >
                <fieldset disabled={Boolean(editor.busy)} className="rwb-overlay-fieldset">
                  <Field id="doc-edit-target" label="修改位置">
                    {(attrs) => (
                      <Select
                        {...attrs}
                        name="target"
                        data-document-target=""
                        value={String(editTarget)}
                        onChange={(e) => {
                          const idx = Number(e.currentTarget.value);
                          const selected = editor.targets?.[idx];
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
                        }}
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
                        onChange={(e) => {
                          const nextVal = e.currentTarget.value;
                          setEditValue(nextVal);
                          props.onDocumentDraftChange?.({
                            target: editTarget,
                            value: nextVal,
                            value_type: editValueType,
                            mode: editMode,
                          });
                        }}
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
                          onChange={(e) => {
                            const nextType = e.currentTarget.value as 'string' | 'number' | 'boolean';
                            setEditValueType(nextType);
                            props.onDocumentDraftChange?.({
                              target: editTarget,
                              value: editValue,
                              value_type: nextType,
                              mode: editMode,
                            });
                          }}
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
                        onChange={(e) => {
                          const nextMode = e.currentTarget.value;
                          setEditMode(nextMode);
                          props.onDocumentDraftChange?.({
                            target: editTarget,
                            value: editValue,
                            value_type: editValueType,
                            mode: nextMode,
                          });
                        }}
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
                      onClick={() => props.onDocumentClose?.()}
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
              </form>
            ) : safeDownloadUrl ? (
              <div className="button-row">
                <a
                  className="rwb-button"
                  href={safeDownloadUrl}
                  download={editor.downloadName || undefined}
                >
                  下载新版本
                </a>
              </div>
            ) : null}
          </div>
        )
      ) : null}
    </GlassModal>
  );
}

function ProjectEditorOverlay({ props }: { props: OverlaysHostProps }) {
  const editor = props.projectEditor;
  const open = Boolean(editor?.open);
  const dialogRef = useRef<HTMLFormElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<CapturedFocusTarget | null>(null);
  const wasOpenRef = useRef(false);
  const [name, setName] = useState(editor?.name || '');

  useEffect(() => {
    setName(editor?.name || '');
  }, [open, editor?.id, editor?.name]);

  useLayoutEffect(() => {
    if (open && !wasOpenRef.current) {
      previousFocusRef.current = captureFocusTarget(document.activeElement);
      wasOpenRef.current = true;
      setShellInert(true);
      const target = inputRef.current && !inputRef.current.disabled ? inputRef.current : dialogRef.current;
      target?.focus({ preventScroll: true });
      return;
    }
    if (!open && wasOpenRef.current) {
      wasOpenRef.current = false;
      const prior = previousFocusRef.current;
      previousFocusRef.current = null;
      restoreCapturedFocus(prior);
    }
  }, [open]);

  useEffect(() => {
    return () => {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        const prior = previousFocusRef.current;
        previousFocusRef.current = null;
        restoreCapturedFocus(prior);
      }
    };
  }, []);

  if (!open || !editor) return null;
  const creating = !editor.id;
  const title = creating ? '创建项目' : '重命名项目';

  const handleKeyDown = (event: KeyboardEvent<HTMLFormElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (!editor.busy) props.onProjectEditorClose?.();
      return;
    }
    if (event.key === 'Tab') {
      trapContainerTabKey(event, dialogRef.current);
    }
  };

  return (
    <div
      className="nav-project-backdrop"
      data-nav-project-backdrop=""
      onClick={(e) => {
        if (e.target === e.currentTarget && !editor.busy) props.onProjectEditorClose?.();
      }}
    >
      <form
        ref={dialogRef}
        className="nav-project-dialog"
        data-nav-project-form=""
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="nav-project-heading"
        aria-busy={Boolean(editor.busy)}
        onKeyDown={handleKeyDown}
        onSubmit={(e) => {
          e.preventDefault();
          if (!editor.busy) props.onProjectEditorSubmit?.(name.trim());
        }}
      >
        <header>
          <h2 id="nav-project-heading">{title}</h2>
          <button
            type="button"
            className="icon-button"
            data-nav-editor-close=""
            aria-label={`关闭${title}`}
            disabled={Boolean(editor.busy)}
            onClick={() => props.onProjectEditorClose?.()}
          >
            <ShellIcon name="close" />
          </button>
        </header>
        <label className="nav-project-name-field" htmlFor="nav-project-name">
          <ShellIcon name="folder" />
          <span className="sr-only">项目名称</span>
          <input
            ref={inputRef}
            id="nav-project-name"
            name="name"
            value={name}
            placeholder="项目名称"
            maxLength={120}
            required
            disabled={Boolean(editor.busy)}
            onChange={(e) => {
              const next = e.currentTarget.value;
              setName(next);
              props.onProjectEditorChange?.(next);
            }}
          />
        </label>
        {editor.error ? <StatusBanner tone="danger">{editor.error}</StatusBanner> : null}
        <footer>
          <button
            type="button"
            className="text-button"
            data-nav-editor-close=""
            disabled={Boolean(editor.busy)}
            onClick={() => props.onProjectEditorClose?.()}
          >
            取消
          </button>
          <Button type="submit" variant="primary" disabled={Boolean(editor.busy)}>
            {editor.busy ? '正在保存…' : creating ? '创建项目' : '保存'}
          </Button>
        </footer>
      </form>
    </div>
  );
}

function SessionMenuOverlay({ props }: { props: OverlaysHostProps }) {
  const menu = props.sessionMenu;
  const menuRef = useRef<HTMLDivElement>(null);
  const openTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearTimers = () => {
    if (openTimerRef.current) clearTimeout(openTimerRef.current);
    if (closeTimerRef.current) clearTimeout(closeTimerRef.current);
    openTimerRef.current = null;
    closeTimerRef.current = null;
  };

  useEffect(() => {
    return () => clearTimers();
  }, []);

  useEffect(() => {
    if (!menu?.open) return;
    const onDocPointerDown = (event: Event) => {
      const target = event.target as HTMLElement | null;
      if (
        menuRef.current &&
        !menuRef.current.contains(target) &&
        !target?.closest?.('[data-session-menu]')
      ) {
        clearTimers();
        props.onSessionMenuClose?.();
      }
    };
    document.addEventListener('pointerdown', onDocPointerDown);
    return () => document.removeEventListener('pointerdown', onDocPointerDown);
  }, [menu?.open, props.onSessionMenuClose]);

  if (!menu?.open) return null;

  const menuStyle = {
    '--menu-left': `${Math.max(0, menu.left)}px`,
    '--menu-top': `${Math.max(0, menu.top)}px`,
  } as React.CSSProperties;

  const moveStyle = menu.move
    ? ({
        '--menu-left': `${Math.max(0, menu.move.left)}px`,
        '--menu-top': `${Math.max(0, menu.move.top)}px`,
        '--project-menu-width': `${Math.min(232, Math.max(0, menu.move.width))}px`,
      } as React.CSSProperties)
    : undefined;

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement | null;
    if (menu.move && (event.key === 'Escape' || event.key === 'ArrowLeft')) {
      event.preventDefault();
      event.stopPropagation();
      clearTimers();
      props.onSessionMenuHoverMove?.(false);
      menuRef.current?.querySelector<HTMLElement>('[data-nav-move-menu]')?.focus({ preventScroll: true });
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      const menuMeta = menu as typeof menu & {
        sessionMenuTargetId?: string;
        returnFocusSelector?: string;
      };
      const targetId = menuMeta.sessionMenuTargetId || menu.sessionId;
      const fallbackSelectors: string[] = [];
      if (menuMeta.returnFocusSelector) fallbackSelectors.push(menuMeta.returnFocusSelector);
      if (targetId) {
        const menuTriggerSel = `[data-session-menu="${escapeAttrValue(targetId)}"]`;
        if (!fallbackSelectors.includes(menuTriggerSel)) fallbackSelectors.push(menuTriggerSel);
      }
      clearTimers();
      props.onSessionMenuClose?.();
      restoreCapturedFocus({ element: null, fallbackSelectors });
      return;
    }
    if (event.key === 'ArrowRight' && target?.matches?.('[data-nav-move-menu]')) {
      event.preventDefault();
      props.onSessionMenuHoverMove?.(true);
      return;
    }
    if (['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) {
      const activeContainer =
        target?.closest?.('.session-project-menu') || menuRef.current;
      if (!activeContainer) return;
      const items = Array.from(
        activeContainer.querySelectorAll<HTMLElement>(
          'button[role="menuitem"]:not(:disabled), button[role="menuitemradio"]:not(:disabled), a[role="menuitem"]',
        ),
      ).filter((node) => node.closest('[role="menu"]') === activeContainer);
      if (!items.length) return;
      event.preventDefault();
      const idx = items.indexOf(target?.closest('button, a') as HTMLElement);
      const nextIdx =
        event.key === 'Home'
          ? 0
          : event.key === 'End'
            ? items.length - 1
            : (idx + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      items[nextIdx]?.focus({ preventScroll: true });
    }
  };

  return (
    <div
      ref={menuRef}
      className="session-action-menu conversation-action-menu"
      role="menu"
      aria-label="会话操作"
      style={menuStyle}
      onKeyDown={handleKeyDown}
    >
      <div className="session-menu-items">
        <button
          type="button"
          role="menuitem"
          data-menu-rename={menu.sessionId}
          onClick={() => props.onSessionMenuAction?.('rename', { sessionId: menu.sessionId })}
        >
          <ShellIcon name="rename" />
          <span className="conversation-menu-label">重命名</span>
        </button>

        {menu.hasNavigation ? (
          <>
            <div className="conversation-menu-separator" role="separator" />
            <button
              type="button"
              role="menuitem"
              data-nav-pin="session"
              data-nav-id={menu.sessionId}
              disabled={Boolean(menu.disabled)}
              onClick={() => props.onSessionMenuAction?.('pin', { sessionId: menu.sessionId })}
            >
              <ShellIcon name="pin" />
              <span className="conversation-menu-label">
                {menu.pinned ? '取消置顶' : '置顶'}
              </span>
            </button>
            {menu.pinned ? (
              <>
                <button
                  type="button"
                  role="menuitem"
                  data-nav-order="-1"
                  data-nav-group="pinned"
                  data-nav-entity="session"
                  data-nav-id={menu.sessionId}
                  disabled={Boolean(menu.disabled)}
                  onClick={() =>
                    props.onSessionMenuAction?.('order', {
                      sessionId: menu.sessionId,
                      delta: '-1',
                    })
                  }
                >
                  <ShellIcon name="arrowUp" />
                  <span className="conversation-menu-label">上移</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  data-nav-order="1"
                  data-nav-group="pinned"
                  data-nav-entity="session"
                  data-nav-id={menu.sessionId}
                  disabled={Boolean(menu.disabled)}
                  onClick={() =>
                    props.onSessionMenuAction?.('order', {
                      sessionId: menu.sessionId,
                      delta: '1',
                    })
                  }
                >
                  <ShellIcon name="arrowDown" />
                  <span className="conversation-menu-label">下移</span>
                </button>
              </>
            ) : null}
            <button
              type="button"
              role="menuitem"
              className="conversation-menu-move"
              data-nav-move-menu={menu.sessionId}
              aria-haspopup="menu"
              aria-expanded={Boolean(menu.move)}
              disabled={Boolean(menu.disabled)}
              onMouseEnter={() => {
                if (menu.disabled) return;
                if (closeTimerRef.current) clearTimeout(closeTimerRef.current);
                if (!menu.move) {
                  openTimerRef.current = setTimeout(() => {
                    props.onSessionMenuHoverMove?.(true);
                  }, 120);
                }
              }}
              onMouseLeave={() => {
                if (openTimerRef.current) clearTimeout(openTimerRef.current);
                if (menu.move) {
                  closeTimerRef.current = setTimeout(() => {
                    props.onSessionMenuHoverMove?.(false);
                  }, 220);
                }
              }}
              onClick={() => props.onSessionMenuAction?.('open-move', { sessionId: menu.sessionId })}
            >
              <ShellIcon name="folder" />
              <span className="conversation-menu-label">移动到项目</span>
              <ShellIcon name="chevronRight" />
            </button>
          </>
        ) : null}

        <div className="conversation-menu-separator" role="separator" />
        <button
          type="button"
          role="menuitem"
          className="danger-item"
          data-menu-delete={menu.sessionId}
          disabled={Boolean(menu.running)}
          aria-describedby={menu.running ? 'session-delete-reason' : undefined}
          onClick={() => props.onSessionMenuAction?.('delete', { sessionId: menu.sessionId })}
        >
          <ShellIcon name="trash" />
          <span className="conversation-menu-label">删除</span>
        </button>
        {menu.running ? (
          <p id="session-delete-reason" className="menu-reason">
            任务运行或等待处理时不能删除
          </p>
        ) : null}
      </div>

      {menu.move ? (
        <div
          className="session-project-menu conversation-action-menu"
          role="menu"
          aria-label="选择项目"
          style={moveStyle}
          onMouseEnter={() => clearTimers()}
          onMouseLeave={() => {
            closeTimerRef.current = setTimeout(() => {
              props.onSessionMenuHoverMove?.(false);
            }, 220);
          }}
        >
          <div className="session-project-menu-list">
            {menu.move.projects.length ? (
              menu.move.projects.map((proj) => {
                const isCurrent = proj.id === menu.move?.currentProjectId;
                return (
                  <button
                    key={proj.id}
                    type="button"
                    role="menuitemradio"
                    aria-checked={isCurrent}
                    data-nav-move-target={proj.id}
                    data-nav-session={menu.sessionId}
                    title={proj.name}
                    disabled={Boolean(proj.disabled)}
                    onClick={() =>
                      props.onSessionMenuAction?.('move-target', {
                        sessionId: menu.sessionId,
                        projectId: proj.id,
                      })
                    }
                  >
                    <ShellIcon name="folder" />
                    <span className="conversation-menu-label">{proj.name}</span>
                    {isCurrent ? <ShellIcon name="check" /> : null}
                  </button>
                );
              })
            ) : (
              <p className="conversation-menu-empty" role="status">
                暂无可用项目
              </p>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ScenarioDrawerOverlay({ props }: { props: OverlaysHostProps }) {
  const scenario = props.scenarioPanel;
  const open = Boolean(scenario?.open);
  const drawerRef = useRef<HTMLElement>(null);
  const queryRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<CapturedFocusTarget | null>(null);
  const wasOpenRef = useRef(false);

  useLayoutEffect(() => {
    if (open && !wasOpenRef.current) {
      previousFocusRef.current = captureFocusTarget(document.activeElement);
      wasOpenRef.current = true;
      setShellInert(true);
      const target = queryRef.current && !queryRef.current.disabled ? queryRef.current : drawerRef.current;
      target?.focus({ preventScroll: true });
      return;
    }
    if (!open && wasOpenRef.current) {
      wasOpenRef.current = false;
      const prior = previousFocusRef.current;
      previousFocusRef.current = null;
      restoreCapturedFocus(prior);
    }
  }, [open]);

  useEffect(() => {
    return () => {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        const prior = previousFocusRef.current;
        previousFocusRef.current = null;
        restoreCapturedFocus(prior);
      }
    };
  }, []);

  if (!open || !scenario) return null;

  const locked = Boolean(scenario.busy || scenario.requestKey || scenario.resultState);
  const queryLower = scenario.query.toLowerCase();
  const options = scenario.items.filter((item) =>
    `${item.name} ${item.description || ''} ${item.coverage.join(' ')}`.toLowerCase().includes(queryLower),
  );
  const selectedItem = scenario.items.find((x) => x.id === scenario.selectedId) || null;
  const isOwnedCompanyOrPrep = ['owned-company-evidence', 'owned-research-prep'].includes(
    scenario.selectedId,
  );
  const isOwnedNewsOrPrep = ['owned-news-evidence', 'owned-research-prep'].includes(
    scenario.selectedId,
  );
  const hasPackOrOwned = Boolean(selectedItem?.packId);

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement | null;
    if (
      event.key === 'Enter' &&
      (target?.dataset?.scenarioField === 'query' ||
        target?.tagName === 'INPUT' ||
        target?.tagName === 'SELECT')
    ) {
      event.preventDefault();
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      props.onScenarioClose?.();
      return;
    }
    if (event.key === 'Tab') {
      trapContainerTabKey(event, drawerRef.current);
    }
  };

  return (
    <div
      className="d-drawer-backdrop scenario-panel"
      onKeyDown={handleKeyDown}
      onClick={(e) => {
        if (e.target === e.currentTarget) props.onScenarioClose?.();
      }}
    >
      <aside
        ref={drawerRef}
        className="d-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="研究场景"
        tabIndex={-1}
      >
        <header>
          <h2>研究场景</h2>
          <Button
            variant="ghost"
            size="sm"
            data-scenario-close=""
            data-scenario-action="close"
            onClick={() => props.onScenarioClose?.()}
          >
            关闭
          </Button>
        </header>

        <form
          data-scenario-form=""
          onSubmit={(e) => {
            e.preventDefault();
            props.onScenarioFreeze?.();
          }}
        >
          <div className="d-drawer-body" data-scenario-view={scenario.selectedId}>
            {scenario.error ? <StatusBanner tone="danger">{scenario.error}</StatusBanner> : null}
            {scenario.loading ? (
              <p role="status" className="muted small">
                正在读取当前场景与能力版本…
              </p>
            ) : null}

            <Field id="scenario-query" label="搜索场景">
              {(attrs) => (
                <div className="rwb-scenario-query-row">
                  <input
                    {...attrs}
                    ref={queryRef}
                    type="search"
                    data-scenario-field="query"
                    disabled={locked}
                    value={scenario.query}
                    onChange={(e) => props.onScenarioFieldChange?.('query', e.currentTarget.value)}
                  />
                  {scenario.query && !locked ? (
                    <button
                      type="button"
                      className="rwb-search-clear-btn"
                      data-scenario-clear-query=""
                      aria-label="清空场景搜索"
                      title="清空场景搜索"
                      onClick={() => {
                        props.onScenarioFieldChange?.('query', '');
                        queryRef.current?.focus({ preventScroll: true });
                      }}
                    >
                      <ShellIcon name="close" />
                    </button>
                  ) : null}
                </div>
              )}
            </Field>

            <Field id="scenario-scenario" label="场景">
              {(attrs) => (
                <Select
                  {...attrs}
                  data-scenario-field="scenario"
                  disabled={locked}
                  value={scenario.selectedId}
                  onChange={(e) => props.onScenarioFieldChange?.('scenario', e.currentTarget.value)}
                >
                  <option value="">选择一个场景</option>
                  {options.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                      {x.capabilities.some((c) => !c.available) ? ' · 能力不可用' : ''}
                    </option>
                  ))}
                </Select>
              )}
            </Field>

            {!options.length ? (
              <div className="rwb-scenario-empty">
                <p className="muted">没有匹配的场景。</p>
                {scenario.query && !locked ? (
                  <Button
                    size="sm"
                    onClick={() => {
                      props.onScenarioFieldChange?.('query', '');
                      queryRef.current?.focus({ preventScroll: true });
                    }}
                  >
                    清空搜索
                  </Button>
                ) : null}
              </div>
            ) : null}

            {selectedItem ? (
              <section className="rwb-scenario-overview">
                <h3>{selectedItem.name}</h3>
                <p>{selectedItem.coverage.join('；')}</p>
                <ol>
                  {selectedItem.steps.map((step, idx) => (
                    <li key={`step-${idx}`}>{step}</li>
                  ))}
                </ol>
                <p className="small">
                  当前能力：
                  {selectedItem.capabilities
                    .map((c) =>
                      c.available
                        ? `${c.id} v${c.version || ''} · ${c.executionStatus || '待核验'}`
                        : c.code || '不可用',
                    )
                    .join('；')}
                </p>
                {selectedItem.examples[0] ? (
                  <p className="small muted">示例：{selectedItem.examples[0].question}</p>
                ) : null}
                <p className="small muted">输出：{selectedItem.expectedArtifacts.join('；')}</p>
              </section>
            ) : null}

            {selectedItem?.subjectKinds &&
            !selectedItem.subjectKinds.includes(scenario.inputs.subjectKind) ? (
              <StatusBanner
                tone="warning"
                actions={
                  <Button
                    size="sm"
                    data-scenario-action="independent"
                    onClick={() => props.onScenarioIndependent?.()}
                  >
                    另行填写独立行业身份
                  </Button>
                }
              >
                当前证券不是行业身份，尚无可核验的行业关联。
              </StatusBanner>
            ) : null}

            <fieldset disabled={locked} className="rwb-overlay-fieldset">
              <legend>冻结研究输入</legend>

              {isOwnedCompanyOrPrep ? (
                <>
                  <Field id="scenario-question-preset" label="固定问题预置">
                    {(attrs) => (
                      <Select
                        {...attrs}
                        data-scenario-field="question_preset"
                        value={scenario.inputs.questionPreset || ''}
                        onChange={(e) =>
                          props.onScenarioFieldChange?.('question_preset', e.currentTarget.value)
                        }
                      >
                        <option value="">使用原研究问题</option>
                        {scenario.selectedId === 'owned-company-evidence' ? (
                          <>
                            <option value="company_one_pager">公司简报问题</option>
                            <option value="fundamental_analysis">基本面核验问题</option>
                          </>
                        ) : (
                          <option value="research_outline">调研提纲问题</option>
                        )}
                      </Select>
                    )}
                  </Field>
                  {scenario.inputs.questionPreset ? (
                    <Field id="scenario-preset-query" label="预置研究问题">
                      {(attrs) => (
                        <input
                          {...attrs}
                          type="text"
                          data-scenario-field="preset_query"
                          value={scenario.inputs.presetQuery || ''}
                          onChange={(e) =>
                            props.onScenarioFieldChange?.('preset_query', e.currentTarget.value)
                          }
                        />
                      )}
                    </Field>
                  ) : null}
                </>
              ) : null}

              {isOwnedNewsOrPrep ? (
                <Field id="scenario-cutoff-at" label="资料截止时刻（含时区）">
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="text"
                      data-scenario-field="cutoff_at"
                      placeholder="YYYY-MM-DDTHH:mm:ss+08:00"
                      value={scenario.inputs.cutoffAt || ''}
                      onChange={(e) =>
                        props.onScenarioFieldChange?.('cutoff_at', e.currentTarget.value)
                      }
                    />
                  )}
                </Field>
              ) : null}

              <Field id="scenario-kind" label="标的类型">
                {(attrs) => (
                  <Select
                    {...attrs}
                    data-scenario-field="kind"
                    disabled={locked || Boolean(scenario.observationLocked)}
                    value={scenario.inputs.subjectKind}
                    onChange={(e) => props.onScenarioFieldChange?.('kind', e.currentTarget.value)}
                  >
                    <option value="stock">证券</option>
                    <option value="industry">行业分类</option>
                    <option value="topic">独立主题</option>
                  </Select>
                )}
              </Field>

              <Field id="scenario-identity" label="规范身份">
                {(attrs) => (
                  <input
                    {...attrs}
                    data-scenario-field="identity"
                    placeholder="600600.SH / SW:801080 / 主题"
                    readOnly={Boolean(scenario.observationLocked)}
                    value={scenario.inputs.subjectIdentity}
                    onChange={(e) =>
                      props.onScenarioFieldChange?.('identity', e.currentTarget.value)
                    }
                  />
                )}
              </Field>

              <Field id="scenario-as_of" label="研究截止" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    type="date"
                    data-scenario-field="as_of"
                    required
                    value={scenario.inputs.asOf}
                    onChange={(e) => props.onScenarioFieldChange?.('as_of', e.currentTarget.value)}
                  />
                )}
              </Field>

              {selectedItem?.requiredInputs.includes('window_start') ? (
                <Field id="scenario-window_start" label="历史起点" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="date"
                      data-scenario-field="window_start"
                      required
                      value={scenario.inputs.windowStart || ''}
                      onChange={(e) =>
                        props.onScenarioFieldChange?.('window_start', e.currentTarget.value)
                      }
                    />
                  )}
                </Field>
              ) : null}

              <Field id="scenario-question" label="研究问题">
                {(attrs) => (
                  <textarea
                    {...attrs}
                    rows={4}
                    maxLength={6000}
                    data-scenario-field="question"
                    required={!scenario.inputs.questionPreset}
                    value={scenario.inputs.question}
                    onChange={(e) =>
                      props.onScenarioFieldChange?.('question', e.currentTarget.value)
                    }
                  />
                )}
              </Field>

              {scenario.materialSessions && scenario.materialSessions.length > 0 && !scenario.observationLocked ? (
                <Field id="scenario-source-session" label="选择本人已有材料的原会话">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      data-scenario-field="source_session"
                      value={scenario.sourceSession || ''}
                      onChange={(e) =>
                        props.onScenarioFieldChange?.('source_session', e.currentTarget.value)
                      }
                    >
                      <option value="">选择一个原会话</option>
                      {scenario.materialSessions?.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.title || m.id}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              ) : null}

              {scenario.datasets && scenario.datasets.length > 0 ? (
                <div className="rwb-scenario-materials">
                  <span className="small muted">已取得资料（仅勾选项）</span>
                  {scenario.datasets.map((ds) => {
                    const checked = scenario.inputs.materialIds.includes(ds.datasetId);
                    return (
                      <label key={ds.datasetId} className="check-label">
                        <input
                          type="checkbox"
                          name="scenario-material"
                          data-scenario-field="material_ids"
                          value={ds.datasetId}
                          checked={checked}
                          onChange={(e) => {
                            const next = e.currentTarget.checked
                              ? [...scenario.inputs.materialIds, ds.datasetId]
                              : scenario.inputs.materialIds.filter((id) => id !== ds.datasetId);
                            props.onScenarioFieldChange?.('material_ids', next);
                          }}
                        />
                        <span>
                          {ds.label} · {ds.asOf || '日期未提供'}
                        </span>
                      </label>
                    );
                  })}
                </div>
              ) : (
                <p className="muted small">
                  当前没有已选快照，将保留资料缺口。原输入附件仍保留在原草稿。
                </p>
              )}

              {scenario.materialMode === 'sources' && scenario.sourceItems ? (
                <div className="rwb-scenario-sources">
                  {scenario.sourceError ? (
                    <StatusBanner tone="danger">{scenario.sourceError}</StatusBanner>
                  ) : null}
                  {scenario.sourceItems.map((src) => {
                    const checked = (scenario.sourceIds || []).includes(src.key);
                    return (
                      <label key={src.key} className="check-label">
                        <input
                          type="checkbox"
                          name="scenario-source"
                          data-scenario-field="source_ids"
                          value={src.key}
                          checked={checked}
                          disabled={locked || (!src.selectable && !checked)}
                          onChange={(e) => {
                            const current = scenario.sourceIds || [];
                            const next = e.currentTarget.checked
                              ? [...current, src.key]
                              : current.filter((k) => k !== src.key);
                            props.onScenarioFieldChange?.('source_ids', next);
                          }}
                        />
                        <span>{src.label}</span>
                      </label>
                    );
                  })}
                </div>
              ) : null}
            </fieldset>

            {scenario.previewSummary ? (
              <StatusBanner tone={scenario.previewBlocked ? 'warning' : 'info'}>
                {scenario.previewSummary}
              </StatusBanner>
            ) : scenario.stale ? (
              <StatusBanner tone="warning">
                参数或材料已变化，资格预览失效；请重新预览。输入已保留。
              </StatusBanner>
            ) : null}

            {scenario.resultState ? (
              <section className="rwb-scenario-frozen">
                <h3>
                  {scenario.resultState === 'prepared' ? '已准备草稿' : '准备状态待确认'}
                </h3>
                {scenario.resultAsOf || scenario.resultIdentity ? (
                  <p className="small">
                    截止 {scenario.resultAsOf || '—'} · {scenario.resultIdentity || '—'}
                  </p>
                ) : null}
                {scenario.resultRequirements?.length ? (
                  <ul>
                    {scenario.resultRequirements.map((req, idx) => (
                      <li key={`req-${idx}`}>{req}</li>
                    ))}
                  </ul>
                ) : null}
              </section>
            ) : null}
          </div>

          <footer>
            {scenario.resultState === 'prepared' ? (
              <Button
                variant="primary"
                data-scenario-action="open"
                onClick={() => props.onScenarioOpen?.()}
              >
                确认冻结资料，进入研究草稿
              </Button>
            ) : scenario.requestKey ? (
              <div className="button-row">
                <Badge tone="warning">创建结果尚未确认；不自动重复创建</Badge>
                <Button
                  data-scenario-action="lookup"
                  disabled={Boolean(scenario.busy)}
                  onClick={() => props.onScenarioLookup?.()}
                >
                  查询原请求
                </Button>
              </div>
            ) : (
              <div className="button-row">
                {hasPackOrOwned ? (
                  <Button
                    data-scenario-action="preview"
                    disabled={Boolean(
                      scenario.loading ||
                        scenario.busy ||
                        scenario.previewing ||
                        scenario.materialLoading,
                    )}
                    onClick={() => props.onScenarioPreview?.()}
                  >
                    {scenario.previewing ? '正在核验资格…' : '只读资格预览'}
                  </Button>
                ) : null}
                <Button
                  type="submit"
                  variant="primary"
                  data-scenario-freeze=""
                  disabled={Boolean(
                    scenario.loading ||
                      scenario.busy ||
                      !selectedItem ||
                      selectedItem.capabilities.some((c) => !c.available) ||
                      (selectedItem.packId && (!scenario.previewSummary || scenario.previewBlocked)),
                  )}
                >
                  {selectedItem?.packId ? '明确准备研究草稿' : '冻结资料并准备草稿'}
                </Button>
              </div>
            )}
          </footer>
        </form>
      </aside>
    </div>
  );
}

type SessionDialogWithReturn = {
  open: boolean;
  sessionId?: string;
  sessionMenuTargetId?: string;
  returnFocusSelector?: string;
};

function useSessionDialogFocus({
  dialog,
  extraSelectors,
  initialFocusRef,
}: {
  dialog: SessionDialogWithReturn | null | undefined;
  extraSelectors: (sessionId: string) => string[];
  initialFocusRef?: React.RefObject<HTMLInputElement | null>;
}) {
  const open = Boolean(dialog?.open);
  const previousFocusRef = useRef<CapturedFocusTarget | null>(null);
  const wasOpenRef = useRef(false);

  useLayoutEffect(() => {
    if (open && !wasOpenRef.current) {
      const sid = dialog?.sessionId || dialog?.sessionMenuTargetId || '';
      const fallbacks = [
        dialog?.returnFocusSelector,
        ...(sid ? extraSelectors(sid) : []),
      ];
      previousFocusRef.current = captureSessionModalFocusTarget(
        document.activeElement,
        sid,
        fallbacks,
      );
      wasOpenRef.current = true;
      const input = initialFocusRef?.current;
      if (input && !input.disabled) {
        input.focus({ preventScroll: true });
      }
      return;
    }
    if (!open && wasOpenRef.current) {
      wasOpenRef.current = false;
      const prior = previousFocusRef.current;
      previousFocusRef.current = null;
      restoreCapturedFocus(prior);
    }
  }, [open, dialog?.sessionId, dialog?.sessionMenuTargetId, dialog?.returnFocusSelector]);

  useEffect(() => {
    return () => {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        const prior = previousFocusRef.current;
        previousFocusRef.current = null;
        restoreCapturedFocus(prior);
      }
    };
  }, []);
}

export function OverlaysHost(props: OverlaysHostProps) {
  const rename = props.renameDialog as
    | (NonNullable<OverlaysHostProps['renameDialog']> & SessionDialogWithReturn)
    | null
    | undefined;
  const del = props.deleteDialog as
    | (NonNullable<OverlaysHostProps['deleteDialog']> & SessionDialogWithReturn)
    | null
    | undefined;
  const purge = props.purgeDialog as
    | (NonNullable<OverlaysHostProps['purgeDialog']> & SessionDialogWithReturn)
    | null
    | undefined;

  const renameInputRef = useRef<HTMLInputElement>(null);

  useSessionDialogFocus({
    dialog: rename,
    extraSelectors: (sid) => [
      `[data-session-menu="${escapeAttrValue(sid)}"]`,
      `[data-rename-history="${escapeAttrValue(sid)}"]`,
    ],
    initialFocusRef: renameInputRef,
  });

  useSessionDialogFocus({
    dialog: del,
    extraSelectors: (sid) => [
      `[data-session-menu="${escapeAttrValue(sid)}"]`,
      `[data-delete-history="${escapeAttrValue(sid)}"]`,
    ],
  });

  useSessionDialogFocus({
    dialog: purge,
    extraSelectors: (sid) => [
      `[data-purge-session="${escapeAttrValue(sid)}"]`,
      `[data-session-menu="${escapeAttrValue(sid)}"]`,
    ],
  });

  const hasAnyOpenOverlay = Boolean(
    rename?.open ||
      del?.open ||
      purge?.open ||
      props.documentEditor?.open ||
      props.projectEditor?.open ||
      props.sessionMenu?.open ||
      props.scenarioPanel?.open,
  );

  const renameSid = rename?.sessionId || rename?.sessionMenuTargetId || '';
  const renameReturnSelector =
    rename?.returnFocusSelector ||
    (renameSid
      ? `[data-session-menu="${escapeAttrValue(renameSid)}"], [data-rename-history="${escapeAttrValue(renameSid)}"]`
      : undefined);
  const delSid = del?.sessionId || del?.sessionMenuTargetId || '';
  const delReturnSelector =
    del?.returnFocusSelector ||
    (delSid
      ? `[data-session-menu="${escapeAttrValue(delSid)}"], [data-delete-history="${escapeAttrValue(delSid)}"]`
      : undefined);
  const purgeSid = purge?.sessionId || purge?.sessionMenuTargetId || '';
  const purgeReturnSelector =
    purge?.returnFocusSelector ||
    (purgeSid
      ? `[data-purge-session="${escapeAttrValue(purgeSid)}"], [data-session-menu="${escapeAttrValue(purgeSid)}"]`
      : undefined);

  return (
    <div
      className="rwb-overlays-host"
      data-rwb-react-overlays="true"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && hasAnyOpenOverlay) {
          event.stopPropagation();
        }
      }}
    >
      <GlassModal
        title="重命名会话"
        open={Boolean(rename?.open)}
        size="sm"
        closeOnBackdrop={!rename?.busy}
        closeOnEscape={!rename?.busy}
        returnFocusSelector={renameReturnSelector}
        fallbackFocusSelector={
          renameSid ? `[data-rename-history="${escapeAttrValue(renameSid)}"]` : undefined
        }
        onClose={() => {
          if (!rename?.busy) props.onRenameCancel?.();
        }}
      >
        {rename?.open ? (
          <form
            id="rename-form"
            className="session-dialog rename-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!rename.busy) props.onRenameSubmit?.(rename.title);
            }}
          >
            <div className="eyebrow">会话管理</div>
            <Field id="rename-title" label="会话名称" required>
              {(attrs) => (
                <input
                  {...attrs}
                  ref={renameInputRef}
                  id="rename-title"
                  name="title"
                  autoFocus
                  data-autofocus="true"
                  value={rename.title}
                  required
                  maxLength={120}
                  autoComplete="off"
                  disabled={Boolean(rename.busy)}
                  onChange={(e) => props.onRenameChange?.(e.currentTarget.value)}
                />
              )}
            </Field>
            {rename.error ? <StatusBanner tone="danger">{rename.error}</StatusBanner> : null}
            <div className="button-row">
              <Button
                type="button"
                data-cancel-rename=""
                disabled={Boolean(rename.busy)}
                onClick={() => props.onRenameCancel?.()}
              >
                取消
              </Button>
              <Button type="submit" variant="primary" pending={Boolean(rename.busy)}>
                {rename.busy ? '正在保存…' : '保存名称'}
              </Button>
            </div>
          </form>
        ) : null}
      </GlassModal>

      <GlassModal
        title={del?.open ? `删除“${del.sessionTitle || '未命名会话'}”？` : '删除会话'}
        open={Boolean(del?.open)}
        size="sm"
        closeOnBackdrop={!del?.busy}
        closeOnEscape={!del?.busy}
        returnFocusSelector={delReturnSelector}
        fallbackFocusSelector={
          delSid ? `[data-delete-history="${escapeAttrValue(delSid)}"]` : undefined
        }
        onClose={() => {
          if (!del?.busy) props.onDeleteCancel?.();
        }}
      >
        {del?.open ? (
          <form
            id="delete-session-form"
            className="session-dialog"
            onSubmit={(e) => {
              e.preventDefault();
              if (!del.busy) props.onDeleteConfirm?.();
            }}
          >
            <div className="eyebrow">移至已删除</div>
            <p>
              会话将移至“已删除”并保留 30 天，期间可以恢复；研究记录和文件不会立即清除。
            </p>
            {del.error ? <StatusBanner tone="danger">{del.error}</StatusBanner> : null}
            <div className="button-row">
              <Button
                type="button"
                data-cancel-delete=""
                disabled={Boolean(del.busy)}
                onClick={() => props.onDeleteCancel?.()}
              >
                取消
              </Button>
              <Button type="submit" variant="danger" pending={Boolean(del.busy)}>
                {del.busy ? '正在删除…' : '移至已删除'}
              </Button>
            </div>
          </form>
        ) : null}
      </GlassModal>

      <GlassModal
        title={purge?.open ? `永久删除“${purge.sessionTitle || '未命名会话'}”？` : '永久删除会话'}
        open={Boolean(purge?.open)}
        size="sm"
        closeOnBackdrop={!purge?.busy}
        closeOnEscape={!purge?.busy}
        returnFocusSelector={purgeReturnSelector}
        fallbackFocusSelector={
          purgeSid ? `[data-purge-session="${escapeAttrValue(purgeSid)}"]` : undefined
        }
        onClose={() => {
          if (!purge?.busy) props.onPurgeCancel?.();
        }}
      >
        {purge?.open ? (
          <form
            id="purge-session-form"
            className="session-dialog"
            onSubmit={(e) => {
              e.preventDefault();
              if (!purge.busy) props.onPurgeConfirm?.();
            }}
          >
            <div className="eyebrow">永久删除</div>
            <p>
              此操作无法撤销。DSH 原生对话日志，以及 Workbench
              保存的本会话附件、数据集、产物和索引记录都会被清除。
            </p>
            {purge.error ? <StatusBanner tone="danger">{purge.error}</StatusBanner> : null}
            <div className="button-row">
              <Button
                type="button"
                data-cancel-purge=""
                disabled={Boolean(purge.busy)}
                onClick={() => props.onPurgeCancel?.()}
              >
                取消
              </Button>
              <Button type="submit" variant="danger" pending={Boolean(purge.busy)}>
                {purge.busy ? '正在永久删除…' : '永久删除'}
              </Button>
            </div>
          </form>
        ) : null}
      </GlassModal>

      <DocumentEditorModal props={props} />
      <ProjectEditorOverlay props={props} />
      <SessionMenuOverlay props={props} />
      <ScenarioDrawerOverlay props={props} />
      <GlobalInboxOverlayHost props={props} />
    </div>
  );
}

function GlobalInboxOverlayHost({ props }: { props: OverlaysHostProps }) {
  const [localOpen, setLocalOpen] = useState(false);
  const hasExternalEvents = Array.isArray(props.globalInbox?.events);
  const canAutoFetch = !hasExternalEvents && isLiveHttpRuntime();
  const [liveEvents, setLiveEvents] = useState<RawInboxEvent[]>([]);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [failedSources, setFailedSources] = useState<string[]>([]);
  const loadedOnceRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadFeed = async (force = false, signal?: AbortSignal) => {
    if (!canAutoFetch) return;
    if (!loadedOnceRef.current) setLoading(true);
    else setRefreshing(true);
    try {
      const snap = await fetchLiveWorkspaceFeed({ force, signal });
      if (signal?.aborted || !mountedRef.current) return;
      loadedOnceRef.current = true;
      setLiveEvents(snap.events);
      setFailedSources(snap.failedSources);
    } finally {
      if (!signal?.aborted && mountedRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  };

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onToggle = (event: Event) => {
      const detail = (event as CustomEvent<{ open?: boolean; toggle?: boolean }>).detail;
      if (typeof detail?.open === 'boolean') {
        setLocalOpen(detail.open);
      } else {
        setLocalOpen((prev) => !prev);
      }
    };
    window.addEventListener(GLOBAL_INBOX_TOGGLE_EVENT, onToggle);
    return () => window.removeEventListener(GLOBAL_INBOX_TOGGLE_EVENT, onToggle);
  }, []);

  useEffect(() => {
    if (!canAutoFetch) return;
    const controller = new AbortController();
    void loadFeed(false, controller.signal);
    return () => controller.abort();
  }, [canAutoFetch]);

  const controlledOpen = props.globalInbox?.open;
  const open = typeof controlledOpen === 'boolean' ? controlledOpen || localOpen : localOpen;

  useEffect(() => {
    if (!open || !canAutoFetch) return;
    const controller = new AbortController();
    void loadFeed(true, controller.signal);
    return () => controller.abort();
  }, [open, canAutoFetch]);

  return (
    <GlobalInboxDrawer
      open={open}
      events={hasExternalEvents ? props.globalInbox!.events! : liveEvents}
      loading={canAutoFetch && loading}
      refreshing={canAutoFetch && refreshing}
      failedSources={canAutoFetch ? failedSources : []}
      canAccessRoute={props.globalInbox?.canAccessRoute}
      onNavigate={props.globalInbox?.onNavigate}
      onRefresh={canAutoFetch ? () => { void loadFeed(true); } : undefined}
      onClose={() => {
        setLocalOpen(false);
        props.globalInbox?.onClose?.();
      }}
    />
  );
}
