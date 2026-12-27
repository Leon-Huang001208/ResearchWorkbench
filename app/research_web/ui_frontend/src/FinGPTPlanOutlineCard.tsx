import React, { useEffect, useRef, useState } from 'react';
import { Button, ToggleSwitch } from './components';
import type { ConfirmedOutlineInput } from './fingpt-m2-types';
import { ShellIcon } from './icons';

export interface EditablePlanItem {
  id: string;
  text: string;
  checked: boolean;
}

export interface ParsedPlanOutline {
  items: EditablePlanItem[];
  questions: string[];
}

type PlanSectionKind = 'unknown' | 'outline' | 'questions' | 'ignore';

const OUTLINE_SECTION_RE =
  /研究提纲|研究框架|分析框架|研究路径|研究大纲|研究计划|核心问题|核心分析|执行步骤|拆解维度|研究章节|研究结构|调研提纲|核查框架|主专题|研究专题|分章专题|专题拆解|拟拆解|二级(?:具体)?小问|分析维度|研究议题|outline|research\s+plan/i;
const QUESTIONS_SECTION_RE =
  /待确认|请确认|需要确认|待您确认|确认问题|确认事项|确认范围|补充确认|先确认|open\s+questions|questions\s+to\s+confirm/i;
const IGNORE_SECTION_RE =
  /只读预检|数据预检|轻量核查|初步核查|背景概览|现状速览|数据源|数据来源|取数方案|取数计划|工具调用|口径|边界|约束|关键假设|研究假设|方法论|风险提示|局限|交付形式|输出形式|注意事项|排除范围|参考来源|data\s+sources|methodology/i;

function classifySectionTitle(raw: string): PlanSectionKind | null {
  const clean = raw
    .replace(/^#{1,6}\s+/, '')
    .replace(/^\*\*|\*\*$/g, '')
    .replace(/^[一二三四五六七八九十\d]+[、.．)）\s]+/, '')
    .replace(/[：:]\s*$/, '')
    .trim();
  if (!clean || clean.length > 48) return null;
  if (QUESTIONS_SECTION_RE.test(clean)) return 'questions';
  if (OUTLINE_SECTION_RE.test(clean)) return 'outline';
  if (IGNORE_SECTION_RE.test(clean)) return 'ignore';
  return null;
}

/**
 * Identify pure top-level section titles even when numbered (e.g. `1. 研究提纲`,
 * `2. 待您确认的问题`) without misclassifying numbered chapters that happen to
 * contain keywords like `3. 风险提示与下行边界`.
 */
function classifyPureSectionTitle(raw: string): PlanSectionKind | null {
  const clean = raw
    .replace(/^#{1,6}\s+/, '')
    .replace(/^\*\*|\*\*$/g, '')
    .replace(/^[一二三四五六七八九十\d]+[、.．)）\s]+/, '')
    .replace(/[：:]\s*$/, '')
    .trim();
  if (!clean || clean.length > 20 || /[：:？?，,。]/.test(clean)) return null;
  if (
    /^(?:待您?确认的问题|待确认事项|请确认的问题|确认问题|确认范围|需要确认|补充确认|open\s+questions)$/i.test(
      clean,
    )
  ) {
    return 'questions';
  }
  if (/^(?:研究提纲|研究框架|分析框架|研究路径|研究大纲|研究计划|调研提纲|outline|research\s+plan)$/i.test(clean)) {
    return 'outline';
  }
  if (
    /^(?:轻量核查|初步核查|背景概览|数据来源|数据来源与取数方案|取数方案|取数计划|关键口径|关键口径与(?:边界)?约束|边界与约束|参考来源|data\s+sources|methodology)$/i.test(
      clean,
    )
  ) {
    return 'ignore';
  }
  return null;
}

function cleanOutlineText(raw: string): string {
  return raw
    .replace(/^\*\*(.+?)\*\*(?=[：:\s]|$)/, '$1')
    .replace(/\*\*/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function isTechnicalNoiseLine(text: string): boolean {
  // Skip DataHub / MCP tool lists or pure methodology/convention specs
  const toolTokens = text.match(/`[a-z][a-z0-9_]{3,}`/g);
  if (toolTokens && toolTokens.length >= 2) return true;
  if (/^(?:优先调用\s*DataHub|公开资料用于|主口径采用|数据口径|盈利必须区分|资金行为以|所有事件数据按|注[：:])/i.test(text)) {
    return true;
  }
  return false;
}

/**
 * Extract editable research outline items & optional confirmation questions
 * from a `/plan` assistant response using section-aware semantics.
 */
export function parsePlanOutline(markdown: string): ParsedPlanOutline {
  const lines = String(markdown || '').split(/\r?\n/);
  let fenceMarker: string | null = null;
  let section: PlanSectionKind = 'unknown';
  let sawExplicitOutlineSection = false;

  const outlineItems: EditablePlanItem[] = [];
  const fallbackItems: EditablePlanItem[] = [];
  const questions: string[] = [];

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    const fenceMatch = trimmed.match(/^(`{3,}|~{3,})/);
    if (fenceMatch) {
      const markerChar = fenceMatch[1][0];
      if (!fenceMarker) {
        fenceMarker = markerChar;
      } else if (fenceMarker === markerChar) {
        fenceMarker = null;
      }
      continue;
    }
    if (fenceMarker || !trimmed) continue;

    // Detect Markdown headings (`#{1,6}`), standalone bold section titles (`**...**`),
    // plain standalone section titles, or pure numbered section titles (`1. 研究提纲`).
    const headingMatch = trimmed.match(/^#{1,6}\s+(.+)$/);
    const boldTitleMatch = !headingMatch ? trimmed.match(/^\*\*([^*]{2,80})\*\*[：:]?$/) : null;
    const unwrappedHeading = (headingMatch ? headingMatch[1] : boldTitleMatch ? boldTitleMatch[1] : '')
      .replace(/^\*\*|\*\*$/g, '')
      .trim();
    const isNumberedHeading = /^\d+(?:\.\d+)*[.．、)）]\s*/.test(unwrappedHeading);

    if (unwrappedHeading) {
      if (isNumberedHeading) {
        const pureKind = classifyPureSectionTitle(unwrappedHeading);
        if (pureKind) {
          section = pureKind;
          if (pureKind === 'outline') sawExplicitOutlineSection = true;
          continue;
        }
      } else {
        const detected = classifySectionTitle(unwrappedHeading);
        if (detected) {
          section = detected;
          if (detected === 'outline') sawExplicitOutlineSection = true;
          continue;
        }
        if (section === 'outline' && outlineItems.length >= 2) {
          // Non-numbered unrecognised heading ends the outline section
          section = 'ignore';
        }
        continue;
      }
    } else if (/^\d+[.．、)）]\s*/.test(trimmed)) {
      const pureKind = classifyPureSectionTitle(trimmed);
      if (pureKind) {
        section = pureKind;
        if (pureKind === 'outline') sawExplicitOutlineSection = true;
        continue;
      }
    } else if (trimmed.length <= 28 && !/^[-*+\d]/.test(trimmed) && !/[。！？!?；;]/.test(trimmed)) {
      const plainDetected = classifySectionTitle(trimmed);
      if (plainDetected) {
        section = plainDetected;
        if (plainDetected === 'outline') sawExplicitOutlineSection = true;
        continue;
      }
    }

    if (section === 'ignore') continue;

    // Normalize optional heading prefix (`#{1,6}`) & full-line bold wrapper (`**1. ...**`)
    const normalizedItemLine = trimmed
      .replace(/^#{1,6}\s+/, '')
      .replace(/^\*\*([^*]+)\*\*$/, '$1')
      .trim();

    // Extract structured list entry
    const checkMatch = normalizedItemLine.match(/^[-*+]\s+\[[ xX]\]\s+(.+)$/);
    const subNumMatch = normalizedItemLine.match(/^\d+\.\d+(?:\.\d+)*[.．、)）]?\s*(.+)$/);
    const topNumMatch = !subNumMatch
      ? normalizedItemLine.match(/^\d+(?:[.．]\s+|[、)）]\s*)(.+)$/)
      : null;
    const bulletMatch = !checkMatch ? normalizedItemLine.match(/^[-*+]\s+(.+)$/) : null;

    if (section === 'questions') {
      const qRaw = checkMatch?.[1] || topNumMatch?.[1] || bulletMatch?.[1] || '';
      if (qRaw) {
        const cleanQ = cleanOutlineText(qRaw);
        if (cleanQ.length >= 4 && cleanQ.length <= 220 && questions.length < 6) {
          questions.push(cleanQ);
        }
      }
      continue;
    }

    // Ignore sub-numbered detail paragraphs (e.g. `1.1 分别测算...`) so only chapter-level outline items appear
    if (subNumMatch) continue;

    let extracted = '';
    if (checkMatch) {
      extracted = checkMatch[1];
    } else if (topNumMatch) {
      extracted = topNumMatch[1];
    } else if (bulletMatch && section === 'outline') {
      extracted = bulletMatch[1];
    }

    if (!extracted) continue;
    const clean = cleanOutlineText(extracted);
    if (clean.length < 3 || clean.length > 180) continue;
    if (/^(?:请确认|如需调整|是否确认|确认后|回复|提示|说明)[：:，,]?/.test(clean)) continue;
    if (isTechnicalNoiseLine(clean)) continue;

    // In untitled responses, trailing questions (`...？`) go into questions rather than outline checkboxes
    if (section === 'unknown' && /[？?]$/.test(clean) && fallbackItems.length >= 2) {
      if (questions.length < 6) questions.push(clean);
      continue;
    }

    const bucket = section === 'outline' ? outlineItems : fallbackItems;
    if (bucket.length < 12) {
      bucket.push({
        id: `plan-item-${bucket.length + 1}`,
        text: clean,
        checked: true,
      });
    }
  }

  const items = sawExplicitOutlineSection && outlineItems.length >= 2 ? outlineItems : fallbackItems.length >= 2 ? fallbackItems : outlineItems;
  return {
    items: items.map((item, idx) => ({ ...item, id: `plan-item-${idx + 1}` })),
    questions,
  };
}

export function parsePlanOutlineItems(markdown: string): EditablePlanItem[] {
  return parsePlanOutline(markdown).items;
}

export function FinGPTPlanOutlineCard({
  sourceKey,
  sourceTurnId,
  markdown,
  defaultDeepResearch,
  busy,
  onConfirmRun,
}: {
  sourceKey: string;
  sourceTurnId?: string;
  markdown: string;
  defaultDeepResearch: boolean;
  busy: boolean;
  onConfirmRun: (
    prompt: string,
    opts: { deepResearch: boolean; confirmedOutline?: ConfirmedOutlineInput },
  ) => Promise<boolean> | void;
}) {
  const [parsed, setParsed] = useState<ParsedPlanOutline>(() => parsePlanOutline(markdown));
  const [items, setItems] = useState<EditablePlanItem[]>(() => parsed.items);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState('');
  const [addingOpen, setAddingOpen] = useState(false);
  const [newItemText, setNewItemText] = useState('');
  const [supplementNote, setSupplementNote] = useState('');
  const [useDeep, setUseDeep] = useState(defaultDeepResearch);
  const [submitting, setSubmitting] = useState(false);
  const [submittedCount, setSubmittedCount] = useState<number | null>(null);
  const cardRef = useRef<HTMLElement | null>(null);
  const addInputRef = useRef<HTMLInputElement | null>(null);
  const rowBtnRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    const next = parsePlanOutline(markdown);
    setParsed(next);
    setItems(next.items);
    setEditingId(null);
    setEditDraft('');
    setAddingOpen(false);
    setNewItemText('');
    setSupplementNote('');
    setSubmitting(false);
    setSubmittedCount(null);
  }, [sourceKey, markdown]);

  useEffect(() => {
    setUseDeep(defaultDeepResearch);
  }, [defaultDeepResearch]);

  useEffect(() => {
    if (addingOpen) addInputRef.current?.focus();
  }, [addingOpen]);

  if (submittedCount !== null) {
    const isParallel = useDeep && submittedCount >= 2;
    return (
      <div className="fg-plan-outline-confirmed" data-plan-outline-confirmed="true" role="status">
        <ShellIcon name="checkCircle" />
        <span>
          已按 {submittedCount} 项研究提纲启动{isParallel ? '分章并行深度研究' : useDeep ? '深度研究' : '研究'}
        </span>
      </div>
    );
  }

  // Gate card visibility on parsed source outline so removing chapters down to 1
  // never unmounts the card or discards the user's supplemental note.
  if (parsed.items.length < 2) return null;

  const checkedItems = items.filter((it) => it.checked && it.text.trim().length > 0);

  const startEdit = (it: EditablePlanItem) => {
    setEditingId(it.id);
    setEditDraft(it.text);
  };

  const commitEdit = (id: string) => {
    const clean = editDraft.trim();
    if (clean) {
      setItems((prev) => prev.map((x) => (x.id === id ? { ...x, text: clean } : x)));
    }
    setEditingId(null);
    setEditDraft('');
    queueMicrotask(() => rowBtnRefs.current[id]?.focus());
  };

  const cancelEdit = (id: string) => {
    setEditingId(null);
    setEditDraft('');
    queueMicrotask(() => rowBtnRefs.current[id]?.focus());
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

  const handleRun = async () => {
    if (!checkedItems.length || busy || submitting) return;
    const chapters = checkedItems.map((it) => it.text.trim()).filter(Boolean);
    const extra = supplementNote.trim();
    const isParallel = useDeep && chapters.length >= 2;
    const header = isParallel
      ? `按已确认的 ${chapters.length} 项研究提纲启动分章并行深度研究`
      : `按已确认的 ${chapters.length} 项研究提纲开始研究`;
    const prompt = extra ? `${header}\n补充要求：${extra}` : header;
    const confirmedOutline: ConfirmedOutlineInput = {
      chapters,
      ...(extra ? { supplementNote: extra } : {}),
      ...(sourceTurnId ? { sourceTurnId } : {}),
    };
    setSubmitting(true);
    try {
      const ok = await onConfirmRun(prompt, { deepResearch: useDeep, confirmedOutline });
      if (ok !== false) {
        setSubmittedCount(chapters.length);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const notePlaceholder =
    parsed.questions.length > 0
      ? `回复上方 ${parsed.questions.length} 项待确认问题，或补充口径与交付要求（选填）…`
      : '补充额外关注点、口径偏好或输出要求（选填）…';

  return (
    <section
      ref={cardRef}
      className="fg-plan-outline-card"
      aria-label="研究提纲确认"
      data-plan-outline-card="true"
    >
      <div className="fg-plan-outline-head">
        <span className="fg-plan-outline-title">确认研究提纲</span>
        <span className="fg-plan-outline-count is-num">
          已选 {checkedItems.length} / {items.length}
        </span>
      </div>

      <ul className="fg-plan-outline-list">
        {items.map((item, idx) => {
          const isEditing = editingId === item.id;
          return (
            <li
              key={item.id}
              className={`fg-plan-outline-row${item.checked ? '' : ' is-unchecked'}`}
              data-plan-outline-row={item.id}
            >
              <label className={`fg-plan-outline-checkbox${item.checked ? ' is-checked' : ''}`}>
                <input
                  type="checkbox"
                  className="fg-plan-outline-check"
                  aria-label={`勾选提纲项 ${item.text}`}
                  checked={item.checked}
                  onChange={(e) =>
                    setItems((prev) =>
                      prev.map((x) => (x.id === item.id ? { ...x, checked: e.target.checked } : x)),
                    )
                  }
                />
                <span className="fg-plan-outline-box" aria-hidden="true">
                  {item.checked ? <ShellIcon name="check" /> : null}
                </span>
              </label>
              <span className="fg-plan-outline-num is-num" aria-hidden="true">
                {String(idx + 1).padStart(2, '0')}
              </span>
              {isEditing ? (
                <textarea
                  className="fg-plan-outline-editor"
                  aria-label="编辑研究提纲条目"
                  rows={2}
                  autoFocus
                  value={editDraft}
                  onChange={(e) => setEditDraft(e.target.value)}
                  onBlur={() => commitEdit(item.id)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      commitEdit(item.id);
                    } else if (e.key === 'Escape') {
                      e.preventDefault();
                      cancelEdit(item.id);
                    }
                  }}
                />
              ) : (
                <button
                  ref={(el) => {
                    rowBtnRefs.current[item.id] = el;
                  }}
                  type="button"
                  className="fg-plan-outline-text"
                  data-plan-outline-edit={item.id}
                  title="点击修改该章节"
                  onClick={() => startEdit(item)}
                >
                  {item.text}
                </button>
              )}
              <button
                type="button"
                className="fg-plan-outline-remove"
                aria-label="移除该提纲项"
                data-tooltip="移除"
                onClick={() => setItems((prev) => prev.filter((x) => x.id !== item.id))}
              >
                <ShellIcon name="close" />
              </button>
            </li>
          );
        })}
      </ul>

      {addingOpen && (
        <div className="fg-plan-outline-add">
          <input
            ref={addInputRef}
            type="text"
            className="fg-plan-outline-add-input"
            aria-label="新增研究章节"
            placeholder="输入新增章节标题，按 Enter 确认…"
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
          <Button size="sm" variant="ghost" onClick={handleAdd} disabled={!newItemText.trim()}>
            添加
          </Button>
          <Button size="sm" variant="ghost" onClick={closeAdd}>
            取消
          </Button>
        </div>
      )}

      <div className="fg-plan-outline-note-wrap">
        <textarea
          className="fg-plan-outline-note"
          data-plan-outline-note="true"
          aria-label="补充要求与确认说明"
          rows={2}
          placeholder={notePlaceholder}
          value={supplementNote}
          onChange={(e) => setSupplementNote(e.target.value)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !e.nativeEvent.isComposing) {
              e.preventDefault();
              handleRun();
            }
          }}
        />
      </div>

      <div className="fg-plan-outline-foot">
        <div className="fg-plan-outline-foot-left">
          <ToggleSwitch
            label="深度研究"
            checked={useDeep}
            onChange={(e) => setUseDeep(e.target.checked)}
          />
          {!addingOpen && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-plan-outline-add-trigger"
              data-plan-outline-add-trigger="true"
              onClick={() => setAddingOpen(true)}
            >
              <ShellIcon name="plus" />
              <span>添加章节</span>
            </Button>
          )}
        </div>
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
          <ShellIcon name="play" />
          <span>开始研究</span>
        </Button>
      </div>
    </section>
  );
}
