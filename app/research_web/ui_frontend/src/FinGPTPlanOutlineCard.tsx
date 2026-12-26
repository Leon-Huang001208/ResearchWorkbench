import React, { useEffect, useState } from 'react';
import { Button } from './components';
import { ShellIcon } from './icons';

export interface EditablePlanItem {
  id: string;
  text: string;
  checked: boolean;
}

/**
 * Extract editable outline items from a `/plan` assistant response.
 * Supports numbered items (`1. ...`, `1.1 ...`), Markdown checkboxes (`- [ ] ...`),
 * bulleted items (`- ...`, `* ...`), and numbered headings (`### 1. ...`).
 */
export function parsePlanOutlineItems(markdown: string): EditablePlanItem[] {
  const lines = String(markdown || '').split(/\r?\n/);
  const items: EditablePlanItem[] = [];
  let inFence = false;

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (/^(```|~~~)/.test(trimmed)) {
      inFence = !inFence;
      continue;
    }
    if (inFence || !trimmed) continue;

    let extracted = '';
    const checkMatch = trimmed.match(/^[-*+]\s+\[[ xX]\]\s+(.+)$/);
    const numMatch = trimmed.match(/^(?:(?:#{1,4}\s+)?(?:\d+(?:\.\d+)*)[.、)）]\s+)(.+)$/);
    const bulletMatch = trimmed.match(/^[-*+]\s+(.+)$/);
    if (checkMatch) extracted = checkMatch[1];
    else if (numMatch) extracted = numMatch[1];
    else if (bulletMatch && items.length > 0) extracted = bulletMatch[1];

    if (!extracted) continue;
    const clean = extracted
      .replace(/^\*\*(.+?)\*\*(?=[：:\s]|$)/, '$1')
      .replace(/\*\*/g, '')
      .trim();
    if (clean.length < 3 || clean.length > 180) continue;
    if (/^(?:请确认|如需调整|是否确认|确认后|回复|提示|说明)[：:，,]?/.test(clean)) continue;
    items.push({
      id: `plan-item-${items.length + 1}`,
      text: clean,
      checked: true,
    });
    if (items.length >= 16) break;
  }
  return items;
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
  const [items, setItems] = useState<EditablePlanItem[]>(() => parsePlanOutlineItems(markdown));
  const [newItemText, setNewItemText] = useState('');
  const [useDeep, setUseDeep] = useState(defaultDeepResearch);
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    setItems(parsePlanOutlineItems(markdown));
    setNewItemText('');
    setSubmitted(false);
  }, [sourceKey, markdown]);

  useEffect(() => {
    setUseDeep(defaultDeepResearch);
  }, [defaultDeepResearch]);

  if (items.length < 2 || submitted) return null;

  const checkedItems = items.filter((it) => it.checked && it.text.trim().length > 0);

  const handleAdd = () => {
    const clean = newItemText.trim();
    if (!clean) return;
    setItems((prev) => [
      ...prev,
      { id: `plan-item-${Date.now()}-${prev.length + 1}`, text: clean, checked: true },
    ]);
    setNewItemText('');
  };

  const handleRun = () => {
    if (!checkedItems.length || busy) return;
    const numbered = checkedItems.map((it, idx) => `${idx + 1}. ${it.text.trim()}`).join('\n');
    const prompt = `请严格按以下确认后的研究提纲逐项展开完整研究：\n${numbered}`;
    setSubmitted(true);
    onConfirmRun(prompt, { deepResearch: useDeep });
  };

  return (
    <section
      className="fg-plan-outline-card"
      aria-label="研究提纲确认"
      data-plan-outline-card="true"
    >
      <div className="fg-plan-outline-head">
        <span className="fg-plan-outline-title">
          <ShellIcon name="list" />
          <strong>确认研究提纲</strong>
        </span>
        <span className="fg-plan-outline-count is-num">
          已选 {checkedItems.length} / {items.length} 项
        </span>
      </div>
      <ul className="fg-plan-outline-list">
        {items.map((item) => (
          <li
            key={item.id}
            className={`fg-plan-outline-row ${item.checked ? '' : 'is-unchecked'}`.trim()}
            data-plan-outline-row={item.id}
          >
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
            <input
              type="text"
              className="fg-plan-outline-input"
              aria-label="编辑研究提纲条目"
              value={item.text}
              onChange={(e) =>
                setItems((prev) =>
                  prev.map((x) => (x.id === item.id ? { ...x, text: e.target.value } : x)),
                )
              }
            />
            <button
              type="button"
              className="fg-plan-outline-remove"
              aria-label="移除该提纲项"
              onClick={() => setItems((prev) => prev.filter((x) => x.id !== item.id))}
            >
              <ShellIcon name="close" />
            </button>
          </li>
        ))}
      </ul>
      <div className="fg-plan-outline-add">
        <input
          type="text"
          className="rwb-input fg-plan-outline-add-input"
          placeholder="补充一条想重点查证的子问题，按 Enter 添加…"
          value={newItemText}
          onChange={(e) => setNewItemText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              handleAdd();
            }
          }}
        />
        <Button size="sm" variant="ghost" disabled={!newItemText.trim()} onClick={handleAdd}>
          添加
        </Button>
      </div>
      <div className="fg-plan-outline-foot">
        <label className="fg-plan-outline-deep">
          <input
            type="checkbox"
            checked={useDeep}
            onChange={(e) => setUseDeep(e.target.checked)}
          />
          <span>按深度研究树状执行</span>
        </label>
        <Button
          size="sm"
          variant="primary"
          data-plan-outline-run="true"
          disabled={busy || checkedItems.length === 0}
          onClick={handleRun}
        >
          <ShellIcon name="play" />
          <span>按此提纲开跑研究</span>
        </Button>
      </div>
    </section>
  );
}
