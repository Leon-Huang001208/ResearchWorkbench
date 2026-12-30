import React, { useLayoutEffect, useMemo, useRef, useState } from 'react';

export interface TurnRailItem {
  id?: string;
  question: string;
  answer?: string;
}

function cleanInlineMarkdown(input: string): string {
  return input
    // Remove HTML comments and simple tags without eating math inequalities like "< 5%"
    .replace(/<!--[\s\S]*?-->/g, ' ')
    .replace(/<\/?[a-zA-Z][^>]*>/g, ' ')
    // Remove inline citations like [S1], [dataset:foo], [file:bar]
    .replace(/\[(?:S\d+|(?:dataset|file):[^\]\s]+)\]/g, '')
    // Images -> alt text or empty
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    // Links -> link label
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    // Heading prefixes, blockquotes, list bullets
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s*>\s?/gm, '')
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/gm, '')
    // Horizontal rules
    .replace(/^\s*(?:[-*_]\s*){3,}$/gm, ' ')
    // Inline code, bold, italic, strikethrough
    .replace(/`([^`]*)`/g, '$1')
    .replace(/(\*\*|__)(.*?)\1/g, '$2')
    .replace(/~~(.*?)~~/g, '$1')
    .replace(/(^|[^\w])([*_])([^\s*_](?:.*?[^\s*_])?)\2(?=[^\w]|$)/g, '$1$3')
    .replace(/[*_`~]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export function cleanTurnQuestionText(raw: string): string {
  const cleaned = cleanInlineMarkdown(raw || '');
  return cleaned || (raw || '').trim().replace(/\s+/g, ' ');
}

export function stripMarkdownToPlainSnippet(markdown: string, maxChars = 240): string {
  const raw = (markdown || '').trim();
  if (!raw) return '';

  // Primary pass: strip fenced code blocks and markdown tables so prose leads cleanly
  const withoutCodeAndTables = raw
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$/gm, ' ')
    .replace(/^\s*\|.*\|\s*$/gm, ' ');

  let plain = cleanInlineMarkdown(withoutCodeAndTables);

  // Fallback pass: if reply was purely a table or code block, extract readable text
  if (!plain) {
    const fallback = raw
      .replace(/```[^\n]*\n?([\s\S]*?)```/g, '$1')
      .replace(/^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$/gm, ' ')
      .replace(/\|/g, ' ');
    plain = cleanInlineMarkdown(fallback);
  }

  if (!plain) return '';
  if (plain.length <= maxChars) return plain;
  return `${plain.slice(0, maxChars).trimEnd()}…`;
}

export function FinGPTTurnRail({
  turns,
  activeIndex,
  onJump,
}: {
  turns: TurnRailItem[];
  activeIndex: number;
  onJump: (index: number) => void;
}) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const [cardTop, setCardTop] = useState<number>(0);
  const navRef = useRef<HTMLElement>(null);
  const tickRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const cardRef = useRef<HTMLDivElement>(null);

  const normalizedTurns = useMemo(
    () =>
      turns.map((turn, idx) => ({
        key: turn.id || `turn-${idx}`,
        question: cleanTurnQuestionText(turn.question),
        answerPreview: turn.answer ? stripMarkdownToPlainSnippet(turn.answer) : '',
      })),
    [turns],
  );

  const activeHoverIdx =
    hoveredIdx !== null && hoveredIdx >= 0 && hoveredIdx < normalizedTurns.length ? hoveredIdx : null;

  useLayoutEffect(() => {
    if (activeHoverIdx === null) return;
    const navEl = navRef.current;
    const tickEl = tickRefs.current[activeHoverIdx];
    if (!navEl || !tickEl) return;

    const navRect = navEl.getBoundingClientRect?.();
    const tickRect = tickEl.getBoundingClientRect?.();
    const cardRect = cardRef.current?.getBoundingClientRect?.();

    if (navRect && tickRect && (navRect.height > 0 || tickRect.height > 0)) {
      const cardHeight = cardRect && cardRect.height > 0 ? cardRect.height : 88;
      const readerRect = navEl.closest('.fg-reader')?.getBoundingClientRect?.();
      const viewportH = typeof window !== 'undefined' ? window.innerHeight : 0;

      const minClientTop = Math.max(8, readerRect && readerRect.height > 0 ? readerRect.top + 8 : 8);
      const maxClientBottom = Math.min(
        viewportH > 0 ? viewportH - 8 : Number.POSITIVE_INFINITY,
        readerRect && readerRect.height > 0 ? readerRect.bottom - 8 : Number.POSITIVE_INFINITY,
      );
      const maxClientTop = Number.isFinite(maxClientBottom)
        ? maxClientBottom - cardHeight
        : Number.POSITIVE_INFINITY;

      const desiredClientTop = tickRect.top + tickRect.height / 2 - cardHeight / 2;
      const clampedClientTop =
        maxClientTop >= minClientTop
          ? Math.max(minClientTop, Math.min(desiredClientTop, maxClientTop))
          : minClientTop;

      setCardTop(Math.round(clampedClientTop - navRect.top));
      return;
    }

    const fallbackOffset = typeof tickEl.offsetTop === 'number' ? tickEl.offsetTop : activeHoverIdx * 20;
    setCardTop(Math.max(0, Math.round(fallbackOffset - 8)));
  }, [activeHoverIdx, normalizedTurns.length]);

  if (!normalizedTurns.length) return null;

  const hoveredTurn = activeHoverIdx !== null ? normalizedTurns[activeHoverIdx] : null;

  return (
    <nav
      ref={navRef}
      className="fg-turn-rail fg-rail"
      aria-label="本次会话提问"
      onPointerLeave={() => setHoveredIdx(null)}
      onMouseLeave={() => setHoveredIdx(null)}
      onBlur={(e) => {
        if (!navRef.current?.contains(e.relatedTarget as Node | null)) {
          setHoveredIdx(null);
        }
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && hoveredIdx !== null) {
          e.stopPropagation();
          setHoveredIdx(null);
        }
      }}
    >
      {normalizedTurns.map((turn, index) => {
        const isActive = index === activeIndex;
        const dist = activeHoverIdx !== null ? Math.abs(index - activeHoverIdx) : null;
        const waveDist = dist !== null && dist <= 3 ? String(dist) : undefined;
        const label = `第 ${index + 1} 轮 · ${turn.question.slice(0, 80)}`;
        return (
          <button
            key={turn.key}
            ref={(el) => {
              tickRefs.current[index] = el;
            }}
            type="button"
            className="fg-rail-tick"
            aria-label={label}
            aria-current={isActive ? 'location' : undefined}
            data-active={isActive ? 'true' : undefined}
            data-wave-dist={waveDist}
            onPointerEnter={() => setHoveredIdx(index)}
            onPointerMove={() => {
              if (hoveredIdx !== index) setHoveredIdx(index);
            }}
            onMouseEnter={() => setHoveredIdx(index)}
            onFocus={() => setHoveredIdx(index)}
            onClick={() => onJump(index)}
          />
        );
      })}
      {hoveredTurn && (
        <div
          ref={cardRef}
          className="fg-rail-card"
          role="tooltip"
          data-rail-card="true"
          style={{ top: `${cardTop}px` }}
        >
          <p className="fg-rail-card-q">{hoveredTurn.question}</p>
          {hoveredTurn.answerPreview && <p className="fg-rail-card-a">{hoveredTurn.answerPreview}</p>}
        </div>
      )}
    </nav>
  );
}
