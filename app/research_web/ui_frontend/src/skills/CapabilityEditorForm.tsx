import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Button, GlassCard, Select } from '../components';
import { ShellIcon } from '../icons';
import type { CapabilityEditorDraftModel, CapabilityWorkspaceEntry } from '../workspace-types';
import { INSTITUTE_GROUPS_CATALOG, STEP_TYPES } from './skills-constants';

export function CapabilityEditorForm({
  draft,
  items,
  tools,
  busy,
  onSave,
  onCancel,
  onImportFile,
  onEditorAction,
}: {
  draft: CapabilityEditorDraftModel;
  items: CapabilityWorkspaceEntry[];
  tools: Array<{ id: string; name: string; description?: string; selectable?: boolean }>;
  busy?: boolean;
  onSave?: (draft: CapabilityEditorDraftModel) => void;
  onCancel?: () => void;
  onImportFile?: (file: File) => void;
  onEditorAction?: (action: string, payload?: Record<string, unknown>) => void;
}) {
  const [local, setLocal] = useState<CapabilityEditorDraftModel>(draft);
  const [announcement, setAnnouncement] = useState(draft.announcement || '');
  const [closing, setClosing] = useState(false);
  const [slugTouched, setSlugTouched] = useState(Boolean(draft.id || draft.slug));
  const closeTimerRef = useRef<number | null>(null);
  const formId = useId();
  const editorCardRef = useRef<HTMLDivElement | null>(null);
  const editorImportInputRef = useRef<HTMLInputElement | null>(null);
  const draftIdentity = `${draft.id || 'new'}:${draft.kind}`;
  const categoryOptions = useMemo(
    () => [
      ...INSTITUTE_GROUPS_CATALOG.map((g) => g.name),
      '通用研究',
    ],
    [],
  );

  const suggestSlug = (nameText: string): string =>
    nameText
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 48);

  const buildSkillTemplate = () => {
    const slugVal = local.slug.trim() || 'your-skill-slug';
    const descVal = local.description.trim() || '一句话说明该技能的核心职责';
    return [
      '---',
      `name: ${slugVal}`,
      `description: ${descVal}`,
      '---',
      '',
      '## 研究目标',
      '- 明确核心研究问题、观察口径与时间范围。',
      '',
      '## 执行步骤',
      '1. 收集并核验关键数据与原始公告/文献证据。',
      '2. 提炼核心驱动逻辑、反证与不确定性边界。',
      '3. 按结论先行的结构输出清晰交付物。',
      '',
      '## 交付要求',
      '- 区分事实、推论与未知项，注明数据时点与来源。',
      '',
    ].join('\n');
  };

  const requestClose = useCallback(() => {
    if (busy || closing || !onCancel) return;
    if (typeof window === 'undefined' || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) {
      onCancel();
      return;
    }
    setClosing(true);
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      onCancel();
    }, 170);
  }, [busy, closing, onCancel]);

  useEffect(() => () => {
    if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
  }, []);
  const inputsSig = JSON.stringify(
    draft.inputs.map((item) => `${item.name}|${item.label}|${item.type}|${Boolean(item.required)}`),
  );
  const stepsSig = JSON.stringify(draft.steps.map((item) => item.clientKey));
  const filesSig = JSON.stringify(
    draft.files.map((item) => `${item.path}|${item.sha256 || ''}|${Boolean(item.reviewed)}`),
  );
  const prevSyncRef = useRef({
    identity: draftIdentity,
    inputsSig,
    stepsSig,
    filesSig,
  });

  useEffect(() => {
    const prevSync = prevSyncRef.current;
    if (prevSync.identity !== draftIdentity) {
      setLocal(draft);
      setSlugTouched(Boolean(draft.id || draft.slug));
      setAnnouncement(draft.announcement || '');
      prevSyncRef.current = { identity: draftIdentity, inputsSig, stepsSig, filesSig };
      return;
    }
    const inputsChanged = prevSync.inputsSig !== inputsSig;
    const stepsChanged = prevSync.stepsSig !== stepsSig;
    const filesChanged = prevSync.filesSig !== filesSig;
    if (inputsChanged || stepsChanged || filesChanged) {
      setLocal((prev) => ({
        ...prev,
        ...(inputsChanged ? { inputs: draft.inputs } : {}),
        ...(stepsChanged ? { steps: draft.steps } : {}),
        ...(filesChanged ? { files: draft.files } : {}),
      }));
      prevSyncRef.current = { identity: draftIdentity, inputsSig, stepsSig, filesSig };
    }
    if (draft.announcement) setAnnouncement(draft.announcement);
  }, [draft, draftIdentity, inputsSig, stepsSig, filesSig]);

  const allToolIds = useMemo(() => {
    const knownIds = new Set(tools.map((t) => t.id));
    const extras = local.requiredTools
      .filter((id) => !knownIds.has(id))
      .map((id) => ({ id, name: `${id}（目录未声明）` }));
    return [...tools, ...extras];
  }, [tools, local.requiredTools]);

  const moveLocalStep = (index: number, dir: -1 | 1) => {
    const target = index + dir;
    if (target < 0 || target >= local.steps.length) return;
    const next = [...local.steps];
    const [moved] = next.splice(index, 1);
    next.splice(target, 0, moved);
    const nextLocal: CapabilityEditorDraftModel = { ...local, steps: next };
    setLocal(nextLocal);
    setAnnouncement(`${moved.title || `步骤 ${index + 1}`}已移动到第 ${target + 1} 步，共 ${next.length} 步`);
    onEditorAction?.('stepMove', { index, direction: dir, draft: nextLocal });
  };

  const advancedSummaryCount =
    local.requiredTools.length +
    local.files.length +
    (local.dependenciesText.trim() ? 1 : 0) +
    (local.methodRequiredText.trim() ||
    local.methodRecommendedText.trim() ||
    local.methodExcludedText.trim()
      ? 1
      : 0);
  const hasAdvancedConfig = advancedSummaryCount > 0;
  const instructionStats = useMemo(() => {
    const text = local.instructions || '';
    const chars = text.length;
    const lines = text ? text.split('\n').length : 0;
    return { chars, lines };
  }, [local.instructions]);

  useEffect(() => {
    if (busy || !onCancel) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      if (document.querySelector('.rwb-harness-drawer, .rwb-cmdk-dialog:not([hidden])')) return;
      event.preventDefault();
      requestClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [busy, onCancel, requestClose]);

  const modalContent = (
    <div
      className={`rwb-editor-backdrop${closing ? ' is-closing' : ''}`}
      data-rwb-react-skills="true"
      onPointerDown={(event) => {
        if (event.button === 0 && event.target === event.currentTarget) {
          requestClose();
        }
      }}
    >
      <div className="rwb-editor-stage" onPointerDown={(event) => {
        if (event.button === 0 && event.target === event.currentTarget) {
          requestClose();
        }
      }}>
        <div ref={editorCardRef} className={`rwb-editor-card-wrap${closing ? ' is-closing' : ''}`}>
          <GlassCard
            className="capability-editor"
            title={`${local.id ? '编辑' : '新建'}${local.kind === 'workflow' ? '工作流' : '技能'}`}
            actions={
              <div className="rwb-editor-head-actions">
                {!local.id && onImportFile ? (
                  <>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rwb-editor-import-btn"
                      disabled={busy}
                      onClick={() => editorImportInputRef.current?.click()}
                    >
                      <ShellIcon name="download" />
                      <span>导入 .md / .zip</span>
                    </Button>
                    <input
                      ref={editorImportInputRef}
                      type="file"
                      accept=".md,.zip"
                      hidden
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) onImportFile(file);
                        e.currentTarget.value = '';
                      }}
                    />
                  </>
                ) : null}
                <Button
                  variant="ghost"
                  size="sm"
                  className="rwb-editor-close-btn"
                  disabled={busy}
                  data-cap-cancel-edit=""
                  aria-label="关闭"
                  title="关闭 (Esc)"
                  onClick={requestClose}
                >
                  <ShellIcon name="close" />
                </Button>
              </div>
            }
          >
        <form
          id="cap-editor-form"
          className="rwb-editor-form"
          onSubmit={(event) => {
            event.preventDefault();
            onSave?.(local);
          }}
        >
          <fieldset disabled={busy} className="rwb-editor-body">
            <div className="rwb-editor-scroll">
              <div className="rwb-editor-group">
                <div className="rwb-editor-grid rwb-editor-grid-3">
                  <label className="rwb-field" htmlFor={`${formId}-name`}>
                    <span>名称</span>
                    <input
                      id={`${formId}-name`}
                      name="name"
                      required
                      placeholder="例如：宏观流动性周报"
                      value={local.name}
                      onChange={(e) => {
                        const nextName = e.target.value;
                        const autoSlug = !local.id && !slugTouched ? suggestSlug(nextName) : '';
                        setLocal((prev) => ({
                          ...prev,
                          name: nextName,
                          ...(autoSlug ? { slug: autoSlug } : {}),
                        }));
                      }}
                    />
                  </label>
                  <label className="rwb-field" htmlFor={`${formId}-slug`}>
                    <span>标识符 (slug)</span>
                    <input
                      id={`${formId}-slug`}
                      className="rwb-editor-mono-input"
                      name="slug"
                      required
                      placeholder="macro-liquidity-weekly"
                      value={local.slug}
                      onChange={(e) => {
                        setSlugTouched(true);
                        setLocal({ ...local, slug: e.target.value });
                      }}
                    />
                  </label>
                  <label className="rwb-field" htmlFor={`${formId}-category`}>
                    <span>分类</span>
                    <input
                      id={`${formId}-category`}
                      name="category"
                      list={`${formId}-category-list`}
                      required
                      placeholder="选择或输入分类"
                      value={local.category}
                      onChange={(e) => setLocal({ ...local, category: e.target.value })}
                    />
                    <datalist id={`${formId}-category-list`}>
                      {categoryOptions.map((cat) => (
                        <option key={cat} value={cat} />
                      ))}
                    </datalist>
                  </label>
                </div>

                <div className="rwb-editor-grid rwb-editor-grid-2">
                  <label className="rwb-field" htmlFor={`${formId}-desc`}>
                    <span>简介</span>
                    <textarea
                      id={`${formId}-desc`}
                      className="rwb-editor-compact-textarea"
                      name="description"
                      rows={2}
                      required
                      placeholder="一句话说明该技能的核心职责与适用边界"
                      value={local.description}
                      onChange={(e) => setLocal({ ...local, description: e.target.value })}
                    />
                  </label>

                  <label className="rwb-field" htmlFor={`${formId}-scenarios`}>
                    <span>适用场景</span>
                    <textarea
                      id={`${formId}-scenarios`}
                      className="rwb-editor-compact-textarea"
                      name="scenarios"
                      rows={2}
                      required
                      placeholder="每行填写一个典型研究场景"
                      value={local.scenariosText}
                      onChange={(e) => setLocal({ ...local, scenariosText: e.target.value })}
                    />
                  </label>
                </div>
              </div>

              <div className="rwb-editor-section">
                <div className="rwb-section-head">
                  <div className="rwb-editor-section-title">
                    <h3>输入参数</h3>
                    {local.inputs.length ? (
                      <span className="rwb-editor-count-badge">{local.inputs.length}</span>
                    ) : null}
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="rwb-editor-inline-add"
                    data-input-add=""
                    onClick={() => {
                      const nextLocal: CapabilityEditorDraftModel = {
                        ...local,
                        inputs: [...local.inputs, { name: '', label: '', type: 'text', required: true }],
                      };
                      setLocal(nextLocal);
                      onEditorAction?.('inputAdd', { draft: nextLocal });
                    }}
                  >
                    <ShellIcon name="plus" />
                    <span>添加输入</span>
                  </Button>
                </div>
                {local.inputs.length ? (
                  <div className="rwb-editor-input-table">
                    <div className="rwb-editor-input-head" aria-hidden="true">
                      <span>参数名</span>
                      <span>显示标签</span>
                      <span>类型</span>
                      <span>约束</span>
                      <span />
                    </div>
                    {local.inputs.map((input, idx) => (
                      <div key={`input-${idx}`} className="rwb-editor-input-row">
                        <label className="rwb-field">
                          <span className="sr-only">参数名</span>
                          <input
                            className="rwb-editor-mono-input"
                            name={`input-${idx}-name`}
                            required
                            placeholder="question"
                            value={input.name}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], name: e.target.value };
                              setLocal({ ...local, inputs: next });
                            }}
                          />
                        </label>
                        <label className="rwb-field">
                          <span className="sr-only">显示标签</span>
                          <input
                            name={`input-${idx}-label`}
                            required
                            placeholder="研究问题"
                            value={input.label}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], label: e.target.value };
                              setLocal({ ...local, inputs: next });
                            }}
                          />
                        </label>
                        <label className="rwb-field">
                          <span className="sr-only">类型</span>
                          <Select
                            name={`input-${idx}-type`}
                            value={input.type}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], type: e.target.value };
                              setLocal({ ...local, inputs: next });
                            }}
                          >
                            {['text', 'file', 'date', 'number'].map((t) => (
                              <option key={t} value={t}>
                                {t}
                              </option>
                            ))}
                          </Select>
                        </label>
                        <label className="rwb-check-label rwb-editor-required-toggle">
                          <input
                            type="checkbox"
                            name={`input-${idx}-required`}
                            checked={input.required}
                            onChange={(e) => {
                              const next = [...local.inputs];
                              next[idx] = { ...next[idx], required: e.target.checked };
                              setLocal({ ...local, inputs: next });
                            }}
                          />
                          <span>{input.required ? '必填' : '可选'}</span>
                        </label>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="rwb-editor-row-remove"
                          data-input-remove={String(idx)}
                          title="移除此输入"
                          aria-label="移除此输入"
                          onClick={() => {
                            const nextLocal: CapabilityEditorDraftModel = {
                              ...local,
                              inputs: local.inputs.filter((_, i) => i !== idx),
                            };
                            setLocal(nextLocal);
                            onEditorAction?.('inputRemove', { index: idx, draft: nextLocal });
                          }}
                        >
                          <ShellIcon name="close" />
                        </Button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="rwb-editor-empty-hint">无额外输入参数，调用时直接使用对话问题。</p>
                )}
              </div>

              <div className="rwb-editor-section rwb-editor-formats-row">
                <div className="rwb-editor-section-title">
                  <h3>默认输出格式</h3>
                </div>
                <div className="rwb-check-group rwb-chip-group">
                  {['md', 'html', 'docx', 'xlsx', 'png'].map((fmt) => (
                    <label key={fmt} className="rwb-check-label rwb-check-chip">
                      <input
                        type="checkbox"
                        name="default_formats"
                        value={fmt}
                        checked={local.defaultFormats.includes(fmt)}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...local.defaultFormats, fmt]
                            : local.defaultFormats.filter((v) => v !== fmt);
                          setLocal({ ...local, defaultFormats: next });
                        }}
                      />
                      <span>{fmt.toUpperCase()}</span>
                    </label>
                  ))}
                </div>
              </div>

            {local.kind === 'workflow' ? (
              <section className="rwb-editor-section" aria-label="结构化 Workflow 步骤">
                <div className="rwb-section-head">
                  <h3>结构化步骤</h3>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-step-add=""
                    onClick={() => {
                      const key = `step-${Date.now().toString(36)}-${local.steps.length}`;
                      const nextLocal: CapabilityEditorDraftModel = {
                        ...local,
                        steps: [
                          ...local.steps,
                          { clientKey: key, type: '分析', title: '', instruction: '', skillId: '', tools: [] },
                        ],
                      };
                      setLocal(nextLocal);
                      onEditorAction?.('stepAdd', { draft: nextLocal });
                    }}
                  >
                    <ShellIcon name="plus" />
                    <span>添加步骤</span>
                  </Button>
                </div>
                {local.steps.map((step, idx) => (
                  <div key={step.clientKey} className="rwb-editor-row" data-step-key={step.clientKey}>
                    <div className="rwb-section-head">
                      <strong>步骤 {idx + 1}</strong>
                      <code className="rwb-mono-sm">{step.clientKey}</code>
                    </div>
                    <div className="rwb-editor-grid rwb-editor-grid-3">
                      <label className="rwb-field">
                        <span>步骤类型</span>
                        <Select
                          name={`step-${idx}-type`}
                          value={step.type}
                          onChange={(e) => {
                            const next = [...local.steps];
                            next[idx] = { ...next[idx], type: e.target.value };
                            setLocal({ ...local, steps: next });
                          }}
                        >
                          {STEP_TYPES.map((t) => (
                            <option key={t} value={t}>
                              {t}
                            </option>
                          ))}
                        </Select>
                      </label>
                      <label className="rwb-field">
                        <span>步骤名称</span>
                        <input
                          name={`step-${idx}-title`}
                          required
                          value={step.title}
                          onChange={(e) => {
                            const next = [...local.steps];
                            next[idx] = { ...next[idx], title: e.target.value };
                            setLocal({ ...local, steps: next });
                          }}
                        />
                      </label>
                      <label className="rwb-field">
                        <span>关联技能</span>
                        <Select
                          name={`step-${idx}-skill`}
                          value={step.skillId}
                          onChange={(e) => {
                            const next = [...local.steps];
                            next[idx] = { ...next[idx], skillId: e.target.value };
                            setLocal({ ...local, steps: next });
                          }}
                        >
                          <option value="">不关联</option>
                          {items
                            .filter((item) => item.kind === 'skill')
                            .map((item) => (
                              <option key={item.id} value={item.id}>
                                {item.name}
                                {item.version ? ` · v${item.version}` : ''}
                              </option>
                            ))}
                        </Select>
                      </label>
                    </div>
                    <label className="rwb-field">
                      <span>步骤要求</span>
                      <textarea
                        name={`step-${idx}-instruction`}
                        rows={3}
                        required
                        value={step.instruction}
                        onChange={(e) => {
                          const next = [...local.steps];
                          next[idx] = { ...next[idx], instruction: e.target.value };
                          setLocal({ ...local, steps: next });
                        }}
                      />
                    </label>
                    <div className="rwb-editor-section">
                      <span className="rwb-muted-sm">步骤工具</span>
                      <div className="rwb-check-grid rwb-chip-group">
                        {[
                          ...tools,
                          ...step.tools
                            .filter((id) => !tools.some((tool) => tool.id === id))
                            .map((id) => ({ id, name: `${id}（未声明）` })),
                        ].map((tool) => (
                          <label key={`${step.clientKey}-tool-${tool.id}`} className="rwb-check-label rwb-check-chip">
                            <input
                              type="checkbox"
                              name={`step-${idx}-tools`}
                              value={tool.id}
                              checked={step.tools.includes(tool.id)}
                              onChange={(e) => {
                                const nextTools = e.target.checked
                                  ? Array.from(new Set([...step.tools, tool.id]))
                                  : step.tools.filter((id) => id !== tool.id);
                                const next = [...local.steps];
                                next[idx] = { ...next[idx], tools: nextTools };
                                setLocal({ ...local, steps: next });
                              }}
                            />
                            <span>{tool.name}</span>
                          </label>
                        ))}
                      </div>
                    </div>
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        disabled={idx === 0}
                        data-step-move={String(idx)}
                        data-direction="-1"
                        onClick={() => moveLocalStep(idx, -1)}
                      >
                        上移
                      </Button>
                      <Button
                        size="sm"
                        disabled={idx === local.steps.length - 1}
                        data-step-move={String(idx)}
                        data-direction="1"
                        onClick={() => moveLocalStep(idx, 1)}
                      >
                        下移
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        data-step-remove={String(idx)}
                        onClick={() => {
                          const nextLocal: CapabilityEditorDraftModel = {
                            ...local,
                            steps: local.steps.filter((_, i) => i !== idx),
                          };
                          setLocal(nextLocal);
                          onEditorAction?.('stepRemove', { index: idx, draft: nextLocal });
                        }}
                      >
                        移除步骤
                      </Button>
                    </div>
                  </div>
                ))}
                <p className="sr-only" aria-live="polite" aria-atomic="true">
                  {announcement || `当前 ${local.steps.length} 个步骤`}
                </p>
              </section>
            ) : null}

            <div className="rwb-editor-section rwb-editor-code-section">
              <div className="rwb-section-head">
                <div className="rwb-editor-section-title">
                  <label htmlFor={`${formId}-instructions`} className="rwb-editor-code-label">
                    {local.kind === 'workflow' ? '补充指令' : '技能指令'}
                  </label>
                  {local.kind !== 'workflow' ? (
                    <code className="rwb-editor-file-pill">SKILL.md</code>
                  ) : null}
                </div>
                <div className="rwb-editor-code-tools">
                  {instructionStats.chars > 0 ? (
                    <span className="rwb-editor-code-meta">
                      {instructionStats.lines} 行 · {instructionStats.chars} 字
                    </span>
                  ) : null}
                  {local.kind !== 'workflow' && !local.instructions.trim() ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="rwb-editor-inline-add"
                      onClick={() => setLocal({ ...local, instructions: buildSkillTemplate() })}
                    >
                      插入模板
                    </Button>
                  ) : null}
                </div>
              </div>
              <textarea
                id={`${formId}-instructions`}
                className="rwb-editor-code"
                name="instructions"
                rows={8}
                required={local.kind !== 'workflow'}
                placeholder={'---\nname: your-skill-slug\ndescription: 一句话描述\n---\n\n在这里编写技能执行规范、核验口径与交付结构…'}
                value={local.instructions}
                onChange={(e) => setLocal({ ...local, instructions: e.target.value })}
              />
            </div>

            <details className="rwb-editor-advanced" open={hasAdvancedConfig || undefined}>
              <summary className="rwb-editor-advanced-summary">
                <div className="rwb-editor-section-title">
                  <span>高级配置</span>
                  {advancedSummaryCount > 0 ? (
                    <span className="rwb-editor-count-badge">{advancedSummaryCount}</span>
                  ) : null}
                </div>
                <div className="rwb-editor-advanced-right">
                  <span className="rwb-editor-advanced-hint">工具、依赖、方法策略与附带文件</span>
                  <ShellIcon name="chevronDown" className="ui-icon rwb-editor-advanced-chevron" />
                </div>
              </summary>
              <div className="rwb-editor-advanced-body">
                {allToolIds.length ? (
                  <div className="rwb-editor-section">
                    <h3>所需工具</h3>
                    <div className="rwb-check-group rwb-chip-group">
                      {allToolIds.map((tool) => (
                        <label key={tool.id} className="rwb-check-label rwb-check-chip">
                          <input
                            type="checkbox"
                            name="required_tools"
                            value={tool.id}
                            checked={local.requiredTools.includes(tool.id)}
                            onChange={(e) => {
                              const next = e.target.checked
                                ? [...local.requiredTools, tool.id]
                                : local.requiredTools.filter((v) => v !== tool.id);
                              setLocal({ ...local, requiredTools: next });
                            }}
                          />
                          <span>{tool.name}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                ) : null}

                <label className="rwb-field" htmlFor={`${formId}-deps`}>
                  <span>依赖项</span>
                  <textarea
                    id={`${formId}-deps`}
                    name="dependencies"
                    rows={2}
                    placeholder="每行一项（不会自动安装）"
                    value={local.dependenciesText}
                    onChange={(e) => setLocal({ ...local, dependenciesText: e.target.value })}
                  />
                </label>

                <div className="rwb-editor-section">
                  <h3>推理方法策略</h3>
                  <div className="rwb-editor-grid rwb-editor-grid-3">
                    <label className="rwb-field">
                      <span>必需方法</span>
                      <textarea
                        name="method-required"
                        rows={2}
                        value={local.methodRequiredText}
                        onChange={(e) => setLocal({ ...local, methodRequiredText: e.target.value })}
                      />
                    </label>
                    <label className="rwb-field">
                      <span>推荐方法</span>
                      <textarea
                        name="method-recommended"
                        rows={2}
                        value={local.methodRecommendedText}
                        onChange={(e) => setLocal({ ...local, methodRecommendedText: e.target.value })}
                      />
                    </label>
                    <label className="rwb-field">
                      <span>排除方法</span>
                      <textarea
                        name="method-excluded"
                        rows={2}
                        value={local.methodExcludedText}
                        onChange={(e) => setLocal({ ...local, methodExcludedText: e.target.value })}
                      />
                    </label>
                  </div>
                </div>

                <div className="rwb-editor-section">
                  <div className="rwb-section-head">
                    <h3>附带文件</h3>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-package-file-add=""
                      onClick={() => {
                        const nextLocal: CapabilityEditorDraftModel = {
                          ...local,
                          files: [...local.files, { path: '', content: '' }],
                        };
                        setLocal(nextLocal);
                        onEditorAction?.('packageFileAdd', { draft: nextLocal });
                      }}
                    >
                      <ShellIcon name="plus" />
                      <span>添加文本文件</span>
                    </Button>
                  </div>
                  {local.files.map((file, idx) => (
                    <div key={`file-${idx}`} className="rwb-editor-row">
                      <div className="rwb-section-head">
                        <label className="rwb-field rwb-editor-file-path">
                          <span>相对路径</span>
                          <input
                            name={`file-${idx}-path`}
                            required
                            placeholder="references/guide.md"
                            value={file.path}
                            onChange={(e) => {
                              const next = [...local.files];
                              next[idx] = { ...next[idx], path: e.target.value };
                              setLocal({ ...local, files: next });
                            }}
                          />
                        </label>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="rwb-editor-row-remove"
                          data-package-file-remove={String(idx)}
                          title="移除此文件"
                          aria-label="移除此文件"
                          onClick={() => {
                            const nextLocal: CapabilityEditorDraftModel = {
                              ...local,
                              files: local.files.filter((_, i) => i !== idx),
                            };
                            setLocal(nextLocal);
                            onEditorAction?.('packageFileRemove', { index: idx, draft: nextLocal });
                          }}
                        >
                          <ShellIcon name="close" />
                        </Button>
                      </div>
                      {typeof file.content === 'string' ? (
                        <label className="rwb-field">
                          <span>文件内容</span>
                          <textarea
                            className="rwb-editor-code"
                            name={`file-${idx}-content`}
                            rows={4}
                            value={file.content}
                            onChange={(e) => {
                              const next = [...local.files];
                              next[idx] = { ...next[idx], content: e.target.value, reviewed: false };
                              setLocal({ ...local, files: next });
                            }}
                          />
                        </label>
                      ) : (
                        <p className="rwb-muted-sm">二进制资源（仅原字节保留，不渲染不执行）。</p>
                      )}
                      {/^scripts\/.*\.py$/.test(file.path) ? (
                        <div className="rwb-action-row">
                          <span className="rwb-muted-sm">
                            脚本 SHA256：{file.sha256 || '点击审查后计算'}
                          </span>
                          <Button
                            size="sm"
                            data-review-script={String(idx)}
                            onClick={() => onEditorAction?.('reviewScript', { index: idx, draft: local })}
                          >
                            {file.reviewed ? '已确认审查' : '确认已审查脚本'}
                          </Button>
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            </details>
            </div>

            <div className="rwb-editor-footer">
              <span className="rwb-editor-footer-note">保存为草稿，发布前不影响当前启用版本</span>
              <div className="rwb-editor-footer-actions">
                <Button variant="ghost" disabled={busy} onClick={requestClose}>
                  取消
                </Button>
                <Button type="submit" variant="primary" disabled={busy}>
                  {busy ? '保存中…' : '保存草稿'}
                </Button>
              </div>
            </div>
          </fieldset>
        </form>
          </GlassCard>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalContent, document.body) : modalContent;
}
