import type { Tone } from '../../components';

export function isEditableTarget(target: EventTarget | null): boolean {
  if (!target || typeof target !== 'object') return false;
  const el = target as { tagName?: string; isContentEditable?: boolean };
  const tag = String(el.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(el.isContentEditable);
}

export function modalBlocksKey(doc: Document | undefined): boolean {
  if (!doc) return false;
  const selector = 'dialog[open], [aria-modal="true"]';
  const nodes =
    typeof doc.querySelectorAll === 'function'
      ? Array.from(doc.querySelectorAll(selector))
      : (() => {
          const one = doc.querySelector?.(selector);
          return one ? [one] : [];
        })();
  for (const modal of nodes) {
    const htmlEl = modal as HTMLElement & {
      open?: boolean;
      hidden?: boolean;
      checkVisibility?: (opts?: { visibilityProperty?: boolean }) => boolean;
    };
    if (htmlEl.tagName === 'DIALOG' && !htmlEl.hasAttribute?.('open') && !htmlEl.open) {
      continue;
    }
    if (htmlEl.hidden || htmlEl.hasAttribute?.('hidden') || htmlEl.closest?.('[hidden]')) {
      continue;
    }
    const visible =
      typeof htmlEl.checkVisibility === 'function'
        ? htmlEl.checkVisibility({ visibilityProperty: true })
        : typeof htmlEl.getClientRects === 'function'
          ? htmlEl.getClientRects().length > 0
          : true;
    if (visible) return true;
  }
  return false;
}

export function dispatchFinGPT(prompt: string, statusMessage: string): void {
  try {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    const EventCtor = typeof CustomEvent === 'function' ? CustomEvent : null;
    if (EventCtor) {
      window.dispatchEvent(
        new EventCtor('rwb:harness-open', {
          detail: { groupId: 'strategy', prompt, statusMessage },
        }),
      );
    }
  } catch {
    // Non-browser or synthetic test environment without CustomEvent
  }
}

export function pitToneToBadgeTone(tone?: string): Tone {
  if (tone === 'success') return 'success';
  if (tone === 'danger') return 'danger';
  if (tone === 'warning') return 'warning';
  return 'neutral';
}

export const INDEX_PROFILE_LABELS: Record<string, string> = {
  INDEX_CODE: '来源代码',
  SYMBOL_CODE: '指数代码',
  SYMBOL_NAME: '指数简称',
  COMP_NAME: '指数全称',
  INDEX_NAME_EN: '英文名称',
  LIST_DATE: '发布日',
  EXPIRE_DATE: '终止日期',
  PUBLISHER: '发布机构',
  INDEX_BASEPER: '基日',
  INDEX_BASEPT: '基点',
  WEIGHT_TYPE: '加权方式',
};
