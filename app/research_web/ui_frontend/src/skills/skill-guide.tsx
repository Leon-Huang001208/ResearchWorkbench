import React, { type ReactNode } from 'react';
import { Button } from '../components';
import type { CapabilityWorkspaceEntry } from '../workspace-types';

export function renderInlineGuideText(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith('`') && token.endsWith('`')) {
      parts.push(
        <code key={`code-${idx++}`} className="rwb-tool-doc-chip">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith('**') && token.endsWith('**')) {
      parts.push(<strong key={`strong-${idx++}`}>{token.slice(2, -2)}</strong>);
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}

export function renderSkillGuideContent(markdown: string): ReactNode {
  const lines = markdown.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let listItems: Array<{ ordered: boolean; num?: string; text: string }> = [];
  let keyIdx = 0;

  const flushList = () => {
    if (!listItems.length) return;
    const isOrdered = listItems[0].ordered;
    const items = listItems;
    listItems = [];
    blocks.push(
      isOrdered ? (
        <ol key={`ol-${keyIdx++}`} className="rwb-skill-guide-list is-ordered">
          {items.map((it, i) => (
            <li key={`li-${i}`}>{renderInlineGuideText(it.text)}</li>
          ))}
        </ol>
      ) : (
        <ul key={`ul-${keyIdx++}`} className="rwb-skill-guide-list">
          {items.map((it, i) => (
            <li key={`li-${i}`}>{renderInlineGuideText(it.text)}</li>
          ))}
        </ul>
      ),
    );
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushList();
      continue;
    }
    if (/^#\s+/.test(line)) {
      flushList();
      // Skip duplicating the top H1 title already shown in modal header
      continue;
    }
    if (/^#{2,3}\s+/.test(line)) {
      flushList();
      blocks.push(
        <h4 key={`h-${keyIdx++}`} className="rwb-skill-guide-heading">
          {line.replace(/^#{2,3}\s+/, '')}
        </h4>,
      );
      continue;
    }
    const orderedMatch = line.match(/^(\d+)[.、]\s+(.*)$/);
    if (orderedMatch) {
      if (listItems.length && !listItems[0].ordered) flushList();
      listItems.push({ ordered: true, num: orderedMatch[1], text: orderedMatch[2] });
      continue;
    }
    const bulletMatch = line.match(/^[-*•]\s+(.*)$/);
    if (bulletMatch) {
      if (listItems.length && listItems[0].ordered) flushList();
      listItems.push({ ordered: false, text: bulletMatch[1] });
      continue;
    }
    flushList();
    blocks.push(
      <p key={`p-${keyIdx++}`} className="rwb-skill-guide-para">
        {renderInlineGuideText(line)}
      </p>,
    );
  }
  flushList();
  return blocks;
}

export function investorActions(
  item: CapabilityWorkspaceEntry,
  busy: boolean | undefined,
  open: (item: CapabilityWorkspaceEntry, compare: boolean) => void,
) {
  if (item.kind !== 'skill' || item.instituteGroup !== 'investors') return null;
  return (
    <div
      className="rwb-investor-actions"
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
    >
      <Button size="sm" disabled={busy || !item.available} onClick={() => open(item, false)}>
        面对面
      </Button>
      <Button size="sm" disabled={busy || !item.available} onClick={() => open(item, true)}>
        加入对比
      </Button>
    </div>
  );
}
