import React, { useEffect, useRef, useState } from 'react';
import { Button, ToggleSwitch } from './components';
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
  /研究提纲|研究框架|分析框架|研究路径|研究大纲|研究计划|核心问题|核心分析|执行步骤|拆解维度|研究章节|研究结构|调研提纲|核查框架|outline|research\s+plan/i;
const QUESTIONS_SECTION_RE =
  /待确认|请确认|需要确认|待您确认|确认问题|确认事项|确认范围|补充确认|先确认|open\s+questions|questions\s+to\s+confirm/i;
const IGNORE_SECTION_RE =
  /轻量核查|初步核查|背景概览|现状速览|数据来源|取数方案|取数计划|工具调用|口径|边界|约束|关键假设|研究假设|方法论|风险提示|局限|交付形式|输出形式|注意事项|排除范围|参考来源|data\s+sources|methodology/i;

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
  let inFence = false;
  let section: PlanSectionKind = 'unknown';
  let sawExplicitOutlineSection = false;

  const outlineItems: EditablePlanItem[] = [];
  const fallbackItems: EditablePlanItem[] = [];
  const questions: string[] = [];

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (/^(```|~~~)/.test(trimmed)) {
      inFence = !inFence;
      continue;
    }
    if (inFence || !trimmed) continue;

    // Detect Markdown headings (`### 研究提纲`), standalone bold section titles (`**研究提纲**`),
    // or plain standalone section titles (`研究提纲` / `数据来源与取数方案` / `待您确认的问题`).
    const headingMatch = trimmed.match(/^#{1,6}\s+(.+)$/);
    const boldTitleMatch = !headingMatch ? trimmed.match(/^\*\*([^*]{2,48})\*\*[：:]?$/) : null;
    const candidateHeading = headingMatch ? headingMatch[1] : boldTitleMatch ? boldTitleMatch[1] : '';
    if (candidateHeading) {
      const detected = classifySectionTitle(candidateHeading);
      if (detected) {
        section = detected;
        if (detected === 'outline') sawExplicitOutlineSection = true;
        continue;
      }
      // Numbered heading inside outline (e.g. `### 1. 事实层：...`) falls through to item extraction below
      if (!/^\d+[.、)）]\s+/.test(candidateHeading)) {
        if (section === 'outline' && outlineItems.length >= 2) {
          // Non-numbered unrecognised heading ends the outline section
          section = 'ignore';
        }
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

    // Extract structured list entry
    const checkMatch = trimmed.match(/^[-*+]\s+\[[ xX]\]\s+(.+)$/);
    const subNumMatch = trimmed.match(/^(?:(?:#{1,4}\s+)?\d+\.\d+(?:\.\d+)*[.、)）]?\s+)(.+)$/);
    const topNumMatch = !subNumMatch ? trimmed.match(/^(?:(?:#{1,4}\s+)?\d+[.、)）]\s+)(.+)$/) : null;
    const bulletMatch = !checkMatch ? trimmed.match(/^[-*+]\s+(.+)$/) : null;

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
  markdown,
  defaultDeepResearch,
  busy,
  onConfirmRun,
}: {
  sourceKey: string;
  markdown: string;
  defaultDeepResearch: boolean;
  busy: boolean;
  onConfirmRun: (prompt: string, opts: { deepResearch: boolean }) => void;
}) {
  const [parsed, setParsed] = useState<ParsedPlanOutline>(() => parsePlanOutline(markdown));
  const [items, setItems] = useState<EditablePlanItem[]>(() => parsed.items);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [addingOpen, setAddingOpen] = useState(false);
  const [newItemText, setNewItemText] = useState('');
  const [supplementNote, setSupplementNote] = useState('');
  const [useDeep, setUseDeep] = useState(defaultDeepResearch);
  const [submittedCount, setSubmittedCount] = useState<number | null>(null);
  const addInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const next = parsePlanOutline(markdown);
    setParsed(next);
    setItems(next.items);
    setEditingId(null);
    setAddingOpen(false);
    setNewItemText('');
    setSupplementNote('');
    setSubmittedCount(null);
  }, [sourceKey, markdown]);

  useEffect(() => {
    setUseDeep(defaultDeepResearch);
  }, [defaultDeepResearch]);

  useEffect(() => {
    if (addingOpen) addInputRef.current?.focus();
  }, [addingOpen]);

  if (submittedCount !== null) {
    return (
      <div className="fg-plan-outline-confirmed" data-plan-outline-confirmed="true" role="status">
        <ShellIcon name="checkCircle" />
        <span>已按 {submittedCount} 项研究提纲启动{useDeep ? '深度研究' : '研究'}</span>
      </div>
    );
  }

  if (items.length < 2) return null;

  const checkedItems = items.filter((it) => it.checked && it.text.trim().length > 0);

  const handleAdd = () => {
    const clean = newItemText.trim();
    if (!clean) {
      setAddingOpen(false);
      return;
    }
    setItems((prev) => [
      ...prev,
      { id: `plan-item-${Date.now()}-${prev.length + 1}`, text: clean, checked: true },
    ]);
    setNewItemText('');
    setAddingOpen(false);
  };

  const handleRun = () => {
    if (!checkedItems.length || busy) return;
    const numbered = checkedItems.map((it, idx) => `${idx + 1}. ${it.text.trim()}`).join('\n');
    const extra = supplementNote.trim();
    const prompt = extra
      ? `请严格按以下确认后的研究提纲逐项展开完整研究：\n${numbered}\n\n补充要求与确认说明：\n${extra}`
      : `请严格按以下确认后的研究提纲逐项展开完整研究：\n${numbered}`;
    setSubmittedCount(checkedItems.length);
    onConfirmRun(prompt, { deepResearch: useDeep });
  };

  const notePlaceholder =
    parsed.questions.length > 0
      ? `回复上方 ${parsed.questions.length} 项待确认问题，或补充口径与交付要求（选填）…`
      : '补充额外关注点、口径偏好或输出要求（选填）…';

  return (
    <section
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
                  value={item.text}
                  onChange={(e) =>
                    setItems((prev) =>
                      prev.map((x) => (x.id === item.id ? { ...x, text: e.target.value } : x)),
                    )
                  }
                  onBlur={() => setEditingId(null)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      setEditingId(null);
                    } else if (e.key === 'Escape') {
                      e.preventDefault();
                      setEditingId(null);
                    }
                  }}
                />
              ) : (
                <button
                  type="button"
                  className="fg-plan-outline-text"
                  data-plan-outline-edit={item.id}
                  title="点击修改该章节"
                  onClick={() => setEditingId(item.id)}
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
            placeholder="输入新增章节标题，按 Enter 确认…"
            value={newItemText}
            onChange={(e) => setNewItemText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault();
                handleAdd();
              } else if (e.key === 'Escape') {
                e.preventDefault();
                setAddingOpen(false);
                setNewItemText('');
              }
            }}
          />
          <Button size="sm" variant="ghost" onClick={handleAdd} disabled={!newItemText.trim()}>
            添加
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setAddingOpen(false);
              setNewItemText('');
            }}
          >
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
          disabled={busy || checkedItems.length === 0}
          onClick={handleRun}
        >
          <ShellIcon name="play" />
          <span>开始研究</span>
        </Button>
      </div>
    </section>
  );
}
