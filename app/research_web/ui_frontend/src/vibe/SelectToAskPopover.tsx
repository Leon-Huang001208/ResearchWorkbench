import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ShellIcon } from '../icons';
import {
  SELECT_TO_ASK_POPOVER_PRESETS,
  SOURCE_MODULE_LABELS,
  emitSelectToAsk,
  sanitizeInlineText,
  type SelectToAskDetail,
  type SelectToAskPayload,
  type SelectToAskPresetIntent,
} from './selectToAskBus';
import '../styles/vibe-select-to-ask.css';

export interface SelectToAskAnchor {
  top: number;
  left: number;
}

export type SelectToAskTarget = Omit<SelectToAskPayload, 'presetIntent' | 'customQuestion'>;

export interface SelectToAskPopoverProps {
  open: boolean;
  target: SelectToAskTarget | null;
  anchor?: SelectToAskAnchor | null;
  navigateToFinGPT?: boolean;
  onClose: () => void;
  onSubmit?: (detail: SelectToAskDetail) => void;
  className?: string;
}

const VIEWPORT_MARGIN = 12;
const POPOVER_ESTIMATED_WIDTH = 416;
const POPOVER_ESTIMATED_HEIGHT = 156;

function computeAnchorStyle(anchor: SelectToAskAnchor | null | undefined): React.CSSProperties | undefined {
  if (!anchor || !Number.isFinite(anchor.top) || !Number.isFinite(anchor.left)) {
    return undefined;
  }
  const viewportWidth = typeof window !== 'undefined' && Number.isFinite(window.innerWidth) ? window.innerWidth : 1280;
  const viewportHeight = typeof window !== 'undefined' && Number.isFinite(window.innerHeight) ? window.innerHeight : 800;

  const maxLeft = Math.max(VIEWPORT_MARGIN, viewportWidth - POPOVER_ESTIMATED_WIDTH - VIEWPORT_MARGIN);
  const maxTop = Math.max(VIEWPORT_MARGIN, viewportHeight - POPOVER_ESTIMATED_HEIGHT - VIEWPORT_MARGIN);
  const clampedLeft = Math.min(Math.max(VIEWPORT_MARGIN, Math.round(anchor.left)), maxLeft);
  const clampedTop = Math.min(Math.max(VIEWPORT_MARGIN, Math.round(anchor.top)), maxTop);

  return {
    top: `${clampedTop}px`,
    left: `${clampedLeft}px`,
  };
}

function summarizeTargetMeta(target: SelectToAskTarget): string {
  const parts: string[] = [];
  const moduleLabel = SOURCE_MODULE_LABELS[target.sourceModule];
  if (moduleLabel) parts.push(moduleLabel);
  if (target.symbol) {
    const sym = sanitizeInlineText(target.symbol, 32);
    if (sym) parts.push(sym);
  }
  if (target.dateRange) {
    const start = sanitizeInlineText(target.dateRange.start, 24);
    const end = sanitizeInlineText(target.dateRange.end, 24);
    if (start && end) parts.push(`${start} ~ ${end}`);
    else if (start || end) parts.push(start || end);
  }
  if (target.asOf) {
    const asOf = sanitizeInlineText(target.asOf, 32);
    if (asOf) parts.push(`截至 ${asOf}`);
  }
  return parts.join(' · ');
}

export function SelectToAskPopover({
  open,
  target,
  anchor = null,
  navigateToFinGPT = true,
  onClose,
  onSubmit,
  className = '',
}: SelectToAskPopoverProps) {
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [customQuestion, setCustomQuestion] = useState('');

  // Reset custom input when target changes or popover closes.
  useEffect(() => {
    if (!open) {
      setCustomQuestion('');
    }
  }, [open, target?.label, target?.symbol]);

  // Escape & outside-click close listeners.
  useEffect(() => {
    if (!open || typeof document === 'undefined') return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    };

    const handlePointerDown = (event: MouseEvent | PointerEvent) => {
      const root = popoverRef.current;
      const node = event.target as Node | null;
      if (root && node && !root.contains(node)) {
        onClose();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    document.addEventListener('mousedown', handlePointerDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('mousedown', handlePointerDown);
    };
  }, [open, onClose]);

  const dispatchWithIntent = useCallback(
    (presetIntent: SelectToAskPresetIntent, questionText?: string) => {
      if (!target) return;
      const cleanedQuestion = sanitizeInlineText(questionText, 400);
      const payload: SelectToAskPayload = {
        ...target,
        presetIntent,
        ...(cleanedQuestion ? { customQuestion: cleanedQuestion } : {}),
      };
      const detail = emitSelectToAsk(payload, { navigateToFinGPT });
      onSubmit?.(detail);
      setCustomQuestion('');
      onClose();
    },
    [target, navigateToFinGPT, onSubmit, onClose],
  );

  const handleCustomSubmit = useCallback(
    (event?: React.FormEvent) => {
      event?.preventDefault();
      const trimmed = sanitizeInlineText(customQuestion, 400);
      if (trimmed) {
        dispatchWithIntent('custom', trimmed);
      } else {
        dispatchWithIntent('explain_drawdown');
      }
    },
    [customQuestion, dispatchWithIntent],
  );

  if (!open || !target) {
    return null;
  }

  const labelText = sanitizeInlineText(target.label, 180) || '当前选区';
  const metaText = summarizeTargetMeta(target);
  const anchorStyle = computeAnchorStyle(anchor);
  const rootClassName = [
    'vibe-s2a-popover',
    anchorStyle ? 'is-floating' : 'is-inline',
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div
      ref={popoverRef}
      className={rootClassName}
      role="dialog"
      aria-modal="false"
      aria-label="划选即问 FinGPT"
      data-vibe-select-to-ask="true"
      data-source-module={target.sourceModule}
      data-selection-kind={target.selectionKind}
      style={anchorStyle}
    >
      <div className="vibe-s2a-head">
        <div className="vibe-s2a-target">
          <ShellIcon name="spark" className="ui-icon vibe-s2a-lead-icon" />
          <div className="vibe-s2a-target-copy">
            <span className="vibe-s2a-label" data-tooltip={labelText}>
              {labelText}
            </span>
            {metaText && (
              <span className="vibe-s2a-meta" data-tooltip={metaText}>
                {metaText}
              </span>
            )}
          </div>
        </div>
        <button
          type="button"
          className="vibe-s2a-close"
          aria-label="关闭划选提问"
          data-tooltip="关闭 (Esc)"
          data-s2a-close="true"
          onClick={onClose}
        >
          <ShellIcon name="close" className="ui-icon" />
        </button>
      </div>

      <div className="vibe-s2a-presets" role="group" aria-label="快捷提问预设">
        {SELECT_TO_ASK_POPOVER_PRESETS.map((preset) => (
          <button
            key={preset.intent}
            type="button"
            className="vibe-s2a-preset-btn"
            data-s2a-preset={preset.intent}
            onClick={() => dispatchWithIntent(preset.intent, customQuestion)}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <form className="vibe-s2a-compose" onSubmit={handleCustomSubmit}>
        <input
          ref={inputRef}
          type="text"
          className="vibe-s2a-input"
          data-s2a-input="true"
          aria-label="自定义提问（可选）"
          placeholder="补充一行问题（可选），回车直发 FinGPT…"
          value={customQuestion}
          onChange={(e) => setCustomQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.preventDefault();
              onClose();
            } else if (e.key === 'Enter' && !(e.nativeEvent as KeyboardEvent).isComposing) {
              e.preventDefault();
              handleCustomSubmit();
            }
          }}
        />
        <button
          type="submit"
          className="vibe-s2a-submit"
          data-s2a-submit="true"
        >
          <ShellIcon name="send" className="ui-icon" />
          <span>发往 FinGPT</span>
        </button>
      </form>
    </div>
  );
}

export default SelectToAskPopover;
