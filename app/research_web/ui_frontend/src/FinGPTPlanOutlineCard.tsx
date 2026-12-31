import React, { useEffect, useRef, useState } from 'react';
import { Button } from './components';
import type {
  ConfirmedOutlineChapterSpec,
  ConfirmedOutlineInput,
  FinGPTSkillItem,
} from './fingpt-m2-types';
import { ShellIcon } from './icons';
import { PlanOutlineItemRow } from './fingpt_plan_parts/PlanOutlineItemRow';
import { PlanQuestionStepper } from './fingpt_plan_parts/PlanQuestionStepper';
import { PlanTemplateMenu } from './fingpt_plan_parts/PlanTemplateMenu';
import { parsePlanOutline } from './fingpt_plan_parts/planParser';
import {
  loadSavedPlanTemplates,
  saveCustomPlanTemplates,
  type EditablePlanItem,
  type EditablePlanSubtask,
  type ParsedPlanOutline,
  type PlanOutlineTemplate,
} from './fingpt_plan_parts/planTypes';

export {
  PLAN_OUTLINE_STARTER_TEMPLATES,
  type EditablePlanItem,
  type EditablePlanSubtask,
  type ParsedPlanOutline,
  type PlanOutlineTemplate,
  type PlanOutlineTemplateItem,
} from './fingpt_plan_parts/planTypes';
export {
  extractPlanMarkdownLead,
  parsePlanOutline,
  parsePlanOutlineItems,
} from './fingpt_plan_parts/planParser';

export function FinGPTPlanOutlineCard({
  sourceKey,
  sourceTurnId,
  markdown,
  defaultDeepResearch,
  busy,
  onConfirmRun,
  onReviseOutline,
}: {
  sourceKey: string;
  sourceTurnId?: string;
  markdown: string;
  defaultDeepResearch: boolean;
  busy: boolean;
  availableSkills?: FinGPTSkillItem[];
  onEnsureSkills?: () => void;
  onConfirmRun: (
    prompt: string,
    opts: { deepResearch: boolean; confirmedOutline?: ConfirmedOutlineInput },
  ) => Promise<boolean> | void;
  onReviseOutline?: (
    prompt: string,
    opts: { deepResearch: boolean },
  ) => Promise<boolean> | void;
}) {
  const isDeepOrigin = Boolean(defaultDeepResearch);
  const [parsed, setParsed] = useState<ParsedPlanOutline>(() => parsePlanOutline(markdown));
  const [items, setItems] = useState<EditablePlanItem[]>(() => parsed.items);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState('');
  const [expandedChapters, setExpandedChapters] = useState<Record<string, boolean>>({});
  const [editingSubtask, setEditingSubtask] = useState<{ itemId: string; subId: string } | null>(null);
  const [subEditDraft, setSubEditDraft] = useState('');
  const [addingSubForId, setAddingSubForId] = useState<string | null>(null);
  const [newSubText, setNewSubText] = useState('');
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [customTemplates, setCustomTemplates] = useState<PlanOutlineTemplate[]>(() => loadSavedPlanTemplates());
  const [saveTplOpen, setSaveTplOpen] = useState(false);
  const [saveTplName, setSaveTplName] = useState('');
  const [addingOpen, setAddingOpen] = useState(false);
  const [newItemText, setNewItemText] = useState('');
  const [questionsOpen, setQuestionsOpen] = useState(false);
  const [activeQuestionIdx, setActiveQuestionIdx] = useState(0);
  const [questionAnswers, setQuestionAnswers] = useState<Record<number, string>>({});
  const [supplementNote, setSupplementNote] = useState('');
  const [useDeep, setUseDeep] = useState(isDeepOrigin);
  const [submitting, setSubmitting] = useState(false);
  const [submittedCount, setSubmittedCount] = useState<number | null>(null);
  const [submittedKind, setSubmittedKind] = useState<'run' | 'revise'>('run');
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [dragOverId, setDragOverId] = useState<string | null>(null);
  const cardRef = useRef<HTMLElement | null>(null);
  const addInputRef = useRef<HTMLInputElement | null>(null);
  const addSubInputRef = useRef<HTMLInputElement | null>(null);
  const questionInputRef = useRef<HTMLTextAreaElement | null>(null);
  const noteInputRef = useRef<HTMLTextAreaElement | null>(null);
  const saveTplInputRef = useRef<HTMLInputElement | null>(null);
  const rowBtnRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    const next = parsePlanOutline(markdown);
    setParsed(next);
    setItems(next.items);
    setEditingId(null);
    setEditDraft('');
    setExpandedChapters({});
    setEditingSubtask(null);
    setSubEditDraft('');
    setAddingSubForId(null);
    setNewSubText('');
    setTemplatesOpen(false);
    setSaveTplOpen(false);
    setSaveTplName('');
    setAddingOpen(false);
    setNewItemText('');
    setQuestionsOpen(false);
    setActiveQuestionIdx(0);
    setQuestionAnswers({});
    setSupplementNote('');
    setSubmitting(false);
    setSubmittedCount(null);
    setSubmittedKind('run');
    setDraggedId(null);
    setDragOverId(null);
  }, [sourceKey, markdown]);

  useEffect(() => {
    if (!questionsOpen) return;
    queueMicrotask(() => {
      const el = questionInputRef.current;
      if (!el) return;
      el.focus();
      const len = el.value.length;
      el.setSelectionRange?.(len, len);
    });
  }, [questionsOpen, activeQuestionIdx]);

  useEffect(() => {
    setUseDeep(Boolean(defaultDeepResearch));
  }, [defaultDeepResearch]);

  useEffect(() => {
    if (addingOpen) addInputRef.current?.focus();
  }, [addingOpen]);

  useEffect(() => {
    if (addingSubForId) addSubInputRef.current?.focus();
  }, [addingSubForId]);

  useEffect(() => {
    if (saveTplOpen) saveTplInputRef.current?.focus();
  }, [saveTplOpen]);

  useEffect(() => {
    if (!templatesOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      const target = ev.target as Node | null;
      if (!target) return;
      if (!cardRef.current?.querySelector('.fg-plan-outline-tpl-anchor')?.contains(target)) {
        setTemplatesOpen(false);
        setSaveTplOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key !== 'Escape') return;
      if (saveTplOpen) {
        setSaveTplOpen(false);
      } else if (templatesOpen) {
        setTemplatesOpen(false);
      }
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [templatesOpen, saveTplOpen]);

  if (submittedCount !== null) {
    if (submittedKind === 'revise') {
      return (
        <div className="fg-plan-outline-confirmed" data-plan-outline-confirmed="true" role="status">
          <ShellIcon name="refresh" />
          <span>已提交修改意见，正在生成新版研究提纲…</span>
        </div>
      );
    }
    const effectiveDeep = isDeepOrigin && useDeep;
    const isParallel = effectiveDeep && submittedCount >= 2;
    return (
      <div className="fg-plan-outline-confirmed" data-plan-outline-confirmed="true" role="status">
        <ShellIcon name="checkCircle" />
        <span>
          已按 {submittedCount} 项研究提纲启动{isParallel ? '分章并行深度研究' : effectiveDeep ? '深度研究' : '研究'}
        </span>
      </div>
    );
  }

  if (parsed.items.length < 2) return null;

  const checkedItems = items.filter((it) => it.checked && it.text.trim().length > 0);
  const isDirty =
    items.length !== parsed.items.length ||
    items.some((it, idx) => {
      const orig = parsed.items[idx];
      if (!orig || it.text !== orig.text || it.checked !== orig.checked) return true;
      const curSubs = it.subtasks || [];
      const origSubs = orig.subtasks || [];
      if (curSubs.length !== origSubs.length) return true;
      return curSubs.some(
        (sub, sIdx) =>
          sub.text !== origSubs[sIdx]?.text || sub.checked !== origSubs[sIdx]?.checked,
      );
    });

  const startEdit = (it: EditablePlanItem) => {
    setEditingSubtask(null);
    setSubEditDraft('');
    setEditingId(it.id);
    setEditDraft(it.text);
  };

  const toggleChapterExpanded = (itemId: string) => {
    setExpandedChapters((prev) => ({ ...prev, [itemId]: !prev[itemId] }));
  };

  const startSubtaskEdit = (itemId: string, sub: EditablePlanSubtask) => {
    setEditingId(null);
    setEditDraft('');
    setEditingSubtask({ itemId, subId: sub.id });
    setSubEditDraft(sub.text);
  };

  const commitSubtaskEdit = (itemId: string, subId: string) => {
    const clean = subEditDraft.trim();
    if (clean) {
      setItems((prev) =>
        prev.map((x) =>
          x.id === itemId
            ? {
                ...x,
                subtasks: (x.subtasks || []).map((s) =>
                  s.id === subId ? { ...s, text: clean } : s,
                ),
              }
            : x,
        ),
      );
    }
    setEditingSubtask(null);
    setSubEditDraft('');
  };

  const cancelSubtaskEdit = () => {
    setEditingSubtask(null);
    setSubEditDraft('');
  };

  const handleToggleSubtask = (itemId: string, subId: string, checked: boolean) => {
    setItems((prev) =>
      prev.map((x) =>
        x.id === itemId
          ? {
              ...x,
              subtasks: (x.subtasks || []).map((s) =>
                s.id === subId ? { ...s, checked } : s,
              ),
            }
          : x,
      ),
    );
  };

  const handleRemoveSubtask = (itemId: string, subId: string) => {
    setItems((prev) =>
      prev.map((x) => {
        if (x.id !== itemId) return x;
        const remaining = (x.subtasks || []).filter((s) => s.id !== subId);
        return { ...x, subtasks: remaining.length ? remaining : undefined };
      }),
    );
    if (editingSubtask?.itemId === itemId && editingSubtask?.subId === subId) {
      cancelSubtaskEdit();
    }
  };

  const closeAddSubtask = () => {
    setAddingSubForId(null);
    setNewSubText('');
  };

  const handleAddSubtask = (itemId: string) => {
    const clean = newSubText.trim();
    if (!clean) {
      closeAddSubtask();
      return;
    }
    setItems((prev) =>
      prev.map((x) => {
        if (x.id !== itemId) return x;
        const cur = x.subtasks || [];
        if (cur.length >= 12) return x;
        return {
          ...x,
          subtasks: [
            ...cur,
            {
              id: `plan-sub-${Date.now()}-${cur.length + 1}`,
              text: clean.slice(0, 240),
              checked: true,
            },
          ],
        };
      }),
    );
    closeAddSubtask();
  };

  const applyTemplate = (tpl: PlanOutlineTemplate) => {
    setItems(
      tpl.items.map((it, idx) => ({
        id: `tpl-${tpl.id}-${Date.now()}-${idx + 1}`,
        text: it.text,
        checked: true,
        ...(it.subtasks?.length
          ? {
              subtasks: it.subtasks.map((st, sIdx) => ({
                id: `tpl-sub-${tpl.id}-${Date.now()}-${idx + 1}-${sIdx + 1}`,
                text: st,
                checked: true,
              })),
            }
          : {}),
      })),
    );
    setEditingId(null);
    setEditingSubtask(null);
    setExpandedChapters({});
    setTemplatesOpen(false);
    setSaveTplOpen(false);
  };

  const handleSaveCurrentTemplate = () => {
    const name = saveTplName.trim();
    const active = items.filter((it) => it.text.trim().length > 0);
    if (!name || !active.length) return;
    const nextTpl: PlanOutlineTemplate = {
      id: `custom-${Date.now()}`,
      name: name.slice(0, 32),
      items: active.map((it) => {
        const subs = (it.subtasks || [])
          .filter((s) => s.checked && s.text.trim())
          .map((s) => s.text.trim());
        return {
          text: it.text.trim(),
          ...(isDeepOrigin && subs.length ? { subtasks: subs } : {}),
        };
      }),
    };
    const nextList = [nextTpl, ...customTemplates.filter((t) => t.name !== nextTpl.name)].slice(0, 20);
    setCustomTemplates(nextList);
    saveCustomPlanTemplates(nextList);
    setSaveTplName('');
    setSaveTplOpen(false);
  };

  const handleDeleteTemplate = (id: string) => {
    const nextList = customTemplates.filter((t) => t.id !== id);
    setCustomTemplates(nextList);
    saveCustomPlanTemplates(nextList);
  };

  const commitEdit = (id: string) => {
    const clean = editDraft.trim();
    if (clean) {
      setItems((prev) => prev.map((x) => (x.id === id ? { ...x, text: clean } : x)));
    }
    setEditingId(null);
    setEditDraft('');
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditDraft('');
  };

  const moveItem = (index: number, delta: -1 | 1) => {
    const nextIndex = index + delta;
    if (nextIndex < 0 || nextIndex >= items.length) return;
    setItems((prev) => {
      const next = [...prev];
      const [moved] = next.splice(index, 1);
      next.splice(nextIndex, 0, moved);
      return next;
    });
  };

  const reorderById = (fromId: string, toId: string) => {
    if (!fromId || !toId || fromId === toId) return;
    setItems((prev) => {
      const fromIdx = prev.findIndex((x) => x.id === fromId);
      const toIdx = prev.findIndex((x) => x.id === toId);
      if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return prev;
      const next = [...prev];
      const [moved] = next.splice(fromIdx, 1);
      next.splice(toIdx, 0, moved);
      return next;
    });
  };

  const handleReset = () => {
    setItems(
      parsed.items.map((it) => ({
        ...it,
        ...(it.subtasks ? { subtasks: it.subtasks.map((s) => ({ ...s })) } : {}),
      })),
    );
    setEditingId(null);
    setEditDraft('');
    setEditingSubtask(null);
    setSubEditDraft('');
    setAddingSubForId(null);
    setNewSubText('');
  };

  const handleToggleAll = () => {
    const allChecked = items.length > 0 && checkedItems.length === items.length;
    setItems((prev) => prev.map((x) => ({ ...x, checked: !allChecked })));
  };

  const safeQuestionIdx = parsed.questions.length
    ? Math.min(Math.max(activeQuestionIdx, 0), parsed.questions.length - 1)
    : 0;
  const isLastQuestion = safeQuestionIdx >= parsed.questions.length - 1;
  const answeredQuestionCount = parsed.questions.reduce(
    (acc, _, idx) => acc + ((questionAnswers[idx] || '').trim() ? 1 : 0),
    0,
  );

  const handleQuestionAnswerChange = (value: string) => {
    setQuestionAnswers((prev) => ({ ...prev, [safeQuestionIdx]: value }));
  };

  const handleQuestionAdvance = () => {
    if (!isLastQuestion) {
      setActiveQuestionIdx(safeQuestionIdx + 1);
    } else {
      setQuestionsOpen(false);
    }
  };

  const buildCombinedSupplementNote = (): string => {
    const qaLines = parsed.questions
      .map((q, idx) => {
        const ans = (questionAnswers[idx] || '').trim();
        if (!ans) return '';
        return `问题${idx + 1}（${q}）：${ans}`;
      })
      .filter(Boolean);
    const freeNote = supplementNote.trim();
    return [...qaLines, ...(freeNote ? [freeNote] : [])].join('\n');
  };

  const closeAdd = () => {
    setAddingOpen(false);
    setNewItemText('');
    queueMicrotask(() => {
      cardRef.current?.querySelector<HTMLButtonElement>('[data-plan-outline-add-trigger="true"]')?.focus();
    });
  };

  const handleAdd = () => {
    const clean = newItemText.trim();
    if (!clean) {
      closeAdd();
      return;
    }
    setItems((prev) => [
      ...prev,
      { id: `plan-item-${Date.now()}-${prev.length + 1}`, text: clean, checked: true },
    ]);
    closeAdd();
  };

  const resolveEffectiveItems = (): EditablePlanItem[] => {
    let resolved = items;
    if (editingId) {
      const cleanEdit = editDraft.trim();
      if (cleanEdit) {
        resolved = resolved.map((x) => (x.id === editingId ? { ...x, text: cleanEdit } : x));
      }
    }
    if (editingSubtask) {
      const cleanSubEdit = subEditDraft.trim();
      if (cleanSubEdit) {
        resolved = resolved.map((x) =>
          x.id === editingSubtask.itemId
            ? {
                ...x,
                subtasks: (x.subtasks || []).map((s) =>
                  s.id === editingSubtask.subId ? { ...s, text: cleanSubEdit } : s,
                ),
              }
            : x,
        );
      }
    }
    if (addingSubForId) {
      const cleanNewSub = newSubText.trim();
      if (cleanNewSub) {
        resolved = resolved.map((x) =>
          x.id === addingSubForId
            ? {
                ...x,
                subtasks: [
                  ...(x.subtasks || []),
                  { id: `plan-sub-pending-${Date.now()}`, text: cleanNewSub.slice(0, 240), checked: true },
                ].slice(0, 12),
              }
            : x,
        );
      }
    }
    if (addingOpen) {
      const cleanNew = newItemText.trim();
      if (cleanNew) {
        resolved = [
          ...resolved,
          { id: `plan-item-pending-${Date.now()}`, text: cleanNew, checked: true },
        ];
      }
    }
    return resolved;
  };

  const handleRun = async () => {
    const effective = resolveEffectiveItems().filter((it) => it.checked && it.text.trim().length > 0);
    if (!effective.length || busy || submitting) return;
    const chapters = effective.map((it) => it.text.trim()).filter(Boolean);
    const chapterSpecs: ConfirmedOutlineChapterSpec[] = isDeepOrigin
      ? effective
          .map((it): ConfirmedOutlineChapterSpec | null => {
            const checkedSubs = (it.subtasks || [])
              .filter((s) => s.checked && s.text.trim().length > 0)
              .map((s) => s.text.trim());
            if (!checkedSubs.length) return null;
            return {
              title: it.text.trim(),
              subtasks: checkedSubs,
            };
          })
          .filter((x): x is ConfirmedOutlineChapterSpec => x !== null)
      : [];
    const extra = buildCombinedSupplementNote();
    const effectiveUseDeep = isDeepOrigin ? useDeep : false;
    const isParallel = effectiveUseDeep && chapters.length >= 2;
    const header = isParallel
      ? `按已确认的 ${chapters.length} 项研究提纲启动分章并行深度研究`
      : `按已确认的 ${chapters.length} 项研究提纲开始研究`;
    const prompt = extra ? `${header}\n补充要求：${extra}` : header;
    const confirmedOutline: ConfirmedOutlineInput = {
      chapters,
      ...(extra ? { supplementNote: extra } : {}),
      ...(sourceTurnId ? { sourceTurnId } : {}),
      ...(chapterSpecs.length ? { chapterSpecs } : {}),
    };
    setSubmitting(true);
    try {
      const ok = await onConfirmRun(prompt, { deepResearch: effectiveUseDeep, confirmedOutline });
      if (ok !== false) {
        setSubmittedKind('run');
        setSubmittedCount(chapters.length);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevise = async () => {
    const effective = resolveEffectiveItems().filter((it) => it.checked && it.text.trim().length > 0);
    if (!onReviseOutline || !effective.length || busy || submitting) return;
    const chapterLines = effective.flatMap((it, idx) => {
      const head = `${idx + 1}. ${it.text.trim()}`;
      if (!isDeepOrigin) return [head];
      const subs = (it.subtasks || [])
        .filter((s) => s.checked && s.text.trim().length > 0)
        .map((s, sIdx) => `  ${idx + 1}.${sIdx + 1} ${s.text.trim()}`);
      return [head, ...subs];
    });
    const extra = buildCombinedSupplementNote();
    const prompt = [
      '请结合我调整后的章节结构与补充说明，重新优化一版研究提纲（仍保持只读确认，暂不启动正式执行）：',
      ...chapterLines,
      ...(extra ? ['', `补充意见与待确认问题回复：${extra}`] : []),
    ].join('\n');
    const effectiveUseDeep = isDeepOrigin ? useDeep : false;
    setSubmitting(true);
    try {
      const ok = await onReviseOutline(prompt, { deepResearch: effectiveUseDeep });
      if (ok !== false) {
        setSubmittedKind('revise');
        setSubmittedCount(effective.length);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const notePlaceholder =
    parsed.questions.length > 0 && answeredQuestionCount > 0
      ? '其他补充要求（选填）…'
      : parsed.questions.length > 0
        ? `其他补充要求（选填，上方 ${parsed.questions.length} 项待确认问题可展开逐题回复）…`
        : '补充额外关注点、口径偏好或输出要求（选填）…';
  const noteRows = supplementNote.includes('\n') || supplementNote.length > 52 ? 2 : 1;
  const headerTitle = isDeepOrigin ? '深度研究' : '提纲规划';
  const parallelBadge = !isDeepOrigin
    ? '单轮直出'
    : useDeep && checkedItems.length >= 2
      ? `分章并行 · ${Math.min(checkedItems.length, 5)} 路`
      : useDeep
        ? '深度研究'
        : '单轮执行';
  const primaryCtaLabel = isDeepOrigin ? '开始研究' : '开始执行';
  const canRevise = Boolean(isDirty || supplementNote.trim() || answeredQuestionCount > 0);

  return (
    <section
      ref={cardRef}
      className="fg-plan-outline-card"
      aria-label="研究提纲确认"
      data-plan-outline-card="true"
      data-outline-origin={isDeepOrigin ? 'deep' : 'plan'}
    >
      <div className="fg-plan-outline-head">
        <div className="fg-plan-outline-head-left">
          <ShellIcon name="listChecks" />
          <span className="fg-plan-outline-title">{headerTitle}</span>
          <span className="fg-plan-outline-pill">{parallelBadge}</span>
        </div>
        <div className="fg-plan-outline-head-right">
          {isDirty && (
            <button
              type="button"
              className="fg-plan-outline-head-btn"
              data-plan-outline-reset="true"
              onClick={handleReset}
            >
              <ShellIcon name="undo" />
              <span>重置</span>
            </button>
          )}
          {isDeepOrigin && (
            <PlanTemplateMenu
              templatesOpen={templatesOpen}
              customTemplates={customTemplates}
              saveTplOpen={saveTplOpen}
              saveTplName={saveTplName}
              saveTplInputRef={saveTplInputRef}
              onToggleOpen={() => {
                setTemplatesOpen((v) => !v);
                setSaveTplOpen(false);
              }}
              onApplyTemplate={applyTemplate}
              onDeleteTemplate={handleDeleteTemplate}
              onOpenSaveForm={() => setSaveTplOpen(true)}
              onCloseSaveForm={() => setSaveTplOpen(false)}
              onSaveTplNameChange={setSaveTplName}
              onSaveCurrentTemplate={handleSaveCurrentTemplate}
            />
          )}
          <button
            type="button"
            className="fg-plan-outline-count is-num"
            aria-label="切换全选研究章节"
            data-tooltip={checkedItems.length === items.length ? '点击取消全选' : '点击全选全部章节'}
            onClick={handleToggleAll}
          >
            已选 {checkedItems.length} / {items.length}
          </button>
        </div>
      </div>

      <ul className="fg-plan-outline-list">
        {items.map((item, idx) => {
          const subtasks = isDeepOrigin ? item.subtasks || [] : [];
          const isExpanded =
            isDeepOrigin &&
            Boolean(expandedChapters[item.id]) &&
            (subtasks.length > 0 || addingSubForId === item.id);
          return (
            <PlanOutlineItemRow
              key={item.id}
              item={item}
              idx={idx}
              totalCount={items.length}
              isDeepOrigin={isDeepOrigin}
              isEditing={editingId === item.id}
              editDraft={editDraft}
              isExpanded={isExpanded}
              editingSubtask={editingSubtask}
              subEditDraft={subEditDraft}
              addingSubForId={addingSubForId}
              newSubText={newSubText}
              addSubInputRef={addSubInputRef}
              draggedId={draggedId}
              dragOverId={dragOverId}
              rowBtnRef={(el) => {
                rowBtnRefs.current[item.id] = el;
              }}
              onDragStart={(id, e) => {
                setDraggedId(id);
                e.dataTransfer.effectAllowed = 'move';
                e.dataTransfer.setData('text/plain', id);
              }}
              onDragOver={(id, e) => {
                if (!draggedId || draggedId === id) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                if (dragOverId !== id) setDragOverId(id);
              }}
              onDragLeave={(id) => {
                if (dragOverId === id) setDragOverId(null);
              }}
              onDrop={(id, e) => {
                e.preventDefault();
                const fromId = draggedId || e.dataTransfer.getData('text/plain');
                reorderById(fromId, id);
                setDraggedId(null);
                setDragOverId(null);
              }}
              onDragEnd={() => {
                setDraggedId(null);
                setDragOverId(null);
              }}
              onToggleChecked={(id, checked) =>
                setItems((prev) => prev.map((x) => (x.id === id ? { ...x, checked } : x)))
              }
              onEditDraftChange={setEditDraft}
              onCommitEdit={commitEdit}
              onCancelEdit={cancelEdit}
              onStartEdit={startEdit}
              onToggleExpanded={toggleChapterExpanded}
              onMoveItem={moveItem}
              onRemoveItem={(id) => setItems((prev) => prev.filter((x) => x.id !== id))}
              onToggleSubtask={handleToggleSubtask}
              onStartSubtaskEdit={startSubtaskEdit}
              onSubEditDraftChange={setSubEditDraft}
              onCommitSubtaskEdit={commitSubtaskEdit}
              onCancelSubtaskEdit={cancelSubtaskEdit}
              onRemoveSubtask={handleRemoveSubtask}
              onOpenAddSubtask={(id) => {
                setAddingSubForId(id);
                setNewSubText('');
              }}
              onNewSubTextChange={setNewSubText}
              onAddSubtask={handleAddSubtask}
              onCloseAddSubtask={closeAddSubtask}
            />
          );
        })}

        <li className="fg-plan-outline-add-row">
          {addingOpen ? (
            <div className="fg-plan-outline-add">
              <input
                ref={addInputRef}
                type="text"
                className="fg-plan-outline-add-input"
                aria-label="新增研究章节"
                placeholder="输入新增章节标题（可用括号附研究范围），按 Enter 确认…"
                value={newItemText}
                onChange={(e) => setNewItemText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    handleAdd();
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    closeAdd();
                  }
                }}
              />
              <button
                type="button"
                className="fg-plan-outline-editor-btn is-primary"
                onClick={handleAdd}
                disabled={!newItemText.trim()}
              >
                添加
              </button>
              <button type="button" className="fg-plan-outline-editor-btn" onClick={closeAdd}>
                取消
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="fg-plan-outline-add-trigger"
              data-plan-outline-add-trigger="true"
              onClick={() => setAddingOpen(true)}
            >
              <ShellIcon name="plus" />
              <span>添加章节</span>
            </button>
          )}
        </li>
      </ul>

      <PlanQuestionStepper
        questions={parsed.questions}
        questionsOpen={questionsOpen}
        activeQuestionIdx={safeQuestionIdx}
        questionAnswers={questionAnswers}
        answeredQuestionCount={answeredQuestionCount}
        questionInputRef={questionInputRef}
        onToggleOpen={() => setQuestionsOpen((v) => !v)}
        onSelectQuestion={setActiveQuestionIdx}
        onAnswerChange={handleQuestionAnswerChange}
        onAdvance={handleQuestionAdvance}
        onClose={() => setQuestionsOpen(false)}
        onRun={() => {
          void handleRun();
        }}
      />

      <div className="fg-plan-outline-bottom">
        <div className="fg-plan-outline-note-wrap">
          <textarea
            ref={noteInputRef}
            className="fg-plan-outline-note"
            data-plan-outline-note="true"
            aria-label="补充要求与确认说明"
            rows={noteRows}
            placeholder={notePlaceholder}
            value={supplementNote}
            onChange={(e) => setSupplementNote(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void handleRun();
              }
            }}
          />
        </div>

        <div className="fg-plan-outline-foot">
          {isDeepOrigin && (
            <div className="fg-plan-outline-foot-left">
              <div className="fg-plan-outline-mode-seg" role="group" aria-label="执行方式">
                <input
                  type="checkbox"
                  role="switch"
                  tabIndex={-1}
                  aria-hidden="true"
                  aria-label="深度研究"
                  className="fg-plan-outline-mode-native"
                  checked={useDeep}
                  onChange={(e) => setUseDeep(e.target.checked)}
                />
                <button
                  type="button"
                  className={`fg-plan-outline-mode-opt${!useDeep ? ' is-active' : ''}`}
                  aria-pressed={!useDeep}
                  onClick={() => setUseDeep(false)}
                >
                  单轮执行
                </button>
                <button
                  type="button"
                  className={`fg-plan-outline-mode-opt${useDeep ? ' is-active' : ''}`}
                  aria-pressed={useDeep}
                  onClick={() => setUseDeep(true)}
                >
                  深度并行
                </button>
              </div>
            </div>
          )}
          <div className="fg-plan-outline-foot-right">
            {onReviseOutline && (
              <button
                type="button"
                className="fg-plan-outline-revise"
                data-plan-outline-revise="true"
                data-tooltip={!canRevise ? '先修改章节或在上方填写补充要求' : undefined}
                disabled={busy || submitting || checkedItems.length === 0 || !canRevise}
                onClick={() => {
                  void handleRevise();
                }}
              >
                <ShellIcon name="refresh" />
                <span>再改一版</span>
              </button>
            )}
            <Button
              size="sm"
              variant="primary"
              className="fg-plan-outline-run"
              data-plan-outline-run="true"
              disabled={busy || submitting || checkedItems.length === 0}
              onClick={() => {
                void handleRun();
              }}
            >
              <span>{primaryCtaLabel}</span>
              <kbd className="fg-plan-outline-run-kbd" aria-hidden="true">⌘↵</kbd>
              <ShellIcon name="arrowRight" />
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}
