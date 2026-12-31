import {
  detectActiveTriggerInText,
  type ActiveTrigger,
  type ComposerSegment,
} from './composerSegments';
import { parseDomToSegments } from './tokenDom';

export function placeCaretAtEnd(el: HTMLDivElement): void {
  if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return;
  const sel = window.getSelection();
  if (!sel || typeof sel.removeAllRanges !== 'function' || typeof sel.addRange !== 'function') return;
  const doc = el.ownerDocument;
  if (typeof doc.createRange !== 'function') return;
  const range = doc.createRange();
  range.selectNodeContents(el);
  range.collapse(false);
  sel.removeAllRanges();
  sel.addRange(range);
}

export function placeCaretAfterSegment(el: HTMLDivElement, segIndex: number): void {
  if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return;
  const sel = window.getSelection();
  const doc = el.ownerDocument;
  if (
    !sel ||
    typeof sel.removeAllRanges !== 'function' ||
    typeof sel.addRange !== 'function' ||
    typeof doc.createRange !== 'function'
  ) {
    return;
  }
  const children = Array.from(el.childNodes);
  const targetNode = children[segIndex];
  const range = doc.createRange();
  if (targetNode && targetNode.nodeType === 3) {
    const len = (targetNode.nodeValue || '').length;
    range.setStart(targetNode, Math.min(1, len));
    range.collapse(true);
  } else if (targetNode) {
    range.setStartAfter(targetNode);
    range.collapse(true);
  } else {
    range.selectNodeContents(el);
    range.collapse(false);
  }
  sel.removeAllRanges();
  sel.addRange(range);
}

export function detectTriggerFromCaret(
  el: HTMLDivElement | null,
  segs: ComposerSegment[],
): ActiveTrigger | null {
  if (el && typeof window !== 'undefined' && typeof window.getSelection === 'function') {
    const sel = window.getSelection();
    if (sel && sel.rangeCount > 0 && sel.isCollapsed) {
      const anchor = sel.anchorNode;
      if (anchor && anchor.nodeType === 3 && el.contains(anchor)) {
        const textBefore = (anchor.nodeValue || '').slice(0, sel.anchorOffset);
        let segIdx = -1;
        const children = Array.from(el.childNodes);
        const directIdx = children.indexOf(anchor as ChildNode);
        if (directIdx >= 0) {
          segIdx = directIdx;
        } else {
          for (let i = segs.length - 1; i >= 0; i -= 1) {
            if (segs[i].kind === 'text') {
              segIdx = i;
              break;
            }
          }
        }
        const isFirst = segIdx <= 0 || segs.slice(0, segIdx).every((s) => s.kind === 'plan');
        const found = detectActiveTriggerInText(textBefore, Math.max(0, segIdx), isFirst);
        if (found) return found;
      }
    }
  }
  for (let i = segs.length - 1; i >= 0; i -= 1) {
    if (segs[i].kind === 'text') {
      const isFirst =
        i === 0 ||
        segs
          .slice(0, i)
          .every((s) => s.kind === 'plan' || (s.kind === 'text' && !(s.text || '').trim()));
      return detectActiveTriggerInText(
        segs[i].text || '',
        i,
        isFirst || segs[i].text?.trimStart().startsWith('/') === true,
      );
    }
  }
  return null;
}

export function detectLiveComposingTrigger(el: HTMLDivElement | null): ActiveTrigger | null {
  if (!el) return null;
  const domSegs = parseDomToSegments(el);
  let textBefore = '';
  let segIdx = -1;
  if (typeof window !== 'undefined' && typeof window.getSelection === 'function') {
    const sel = window.getSelection();
    if (sel && sel.rangeCount > 0 && sel.isCollapsed && sel.anchorNode?.nodeType === 3 && el.contains(sel.anchorNode)) {
      textBefore = (sel.anchorNode.nodeValue || '').slice(0, sel.anchorOffset);
      segIdx = Array.from(el.childNodes).indexOf(sel.anchorNode as ChildNode);
    }
  }
  if (segIdx < 0) {
    for (let i = domSegs.length - 1; i >= 0; i -= 1) {
      if (domSegs[i].kind === 'text') {
        segIdx = i;
        textBefore = domSegs[i].text || '';
        break;
      }
    }
  }
  if (segIdx < 0 || !textBefore) return null;
  // macOS Chinese IME inserts spaces/apostrophes inside raw pinyin (e.g. `@g z m t` or `@gz'mt`)
  const imeAtMatch = textBefore.match(/(^|[^A-Za-z0-9._-])(@([A-Za-z0-9\s'\u2019]{1,24}))$/);
  if (imeAtMatch) {
    const rawMatch = imeAtMatch[2];
    const compactQuery = (imeAtMatch[3] || '').replace(/[\s'\u2019]+/g, '');
    if (compactQuery) {
      return {
        kind: 'mention',
        query: compactQuery,
        rawMatch,
        startIndex: textBefore.length - rawMatch.length,
        segmentIndex: segIdx,
      };
    }
  }
  const imeDollarMatch = textBefore.match(/(^|[^A-Za-z0-9._-])(\$([A-Za-z0-9\s'\u2019]{1,24}))$/);
  if (imeDollarMatch) {
    const rawMatch = imeDollarMatch[2];
    const compactQuery = (imeDollarMatch[3] || '').replace(/[\s'\u2019]+/g, '');
    if (compactQuery) {
      return {
        kind: 'skill',
        query: compactQuery,
        rawMatch,
        startIndex: textBefore.length - rawMatch.length,
        segmentIndex: segIdx,
      };
    }
  }
  return detectActiveTriggerInText(textBefore, segIdx, segIdx === 0);
}

function cleanupSurroundingWhitespaceAfterTokenRemoval(
  el: HTMLDivElement,
  prevSib: ChildNode | null,
  nextSib: ChildNode | null,
) {
  if (nextSib && nextSib.nodeType === 3) {
    const nv = nextSib.nodeValue || '';
    if (nv.startsWith(' ') && (!prevSib || (prevSib.nodeType === 3 && !(prevSib.nodeValue || '').trim()))) {
      nextSib.nodeValue = nv.replace(/^ +/, '');
      if (!nextSib.nodeValue) nextSib.parentNode?.removeChild(nextSib);
    }
  }
  if (el.firstChild && el.firstChild.nodeType === 3 && !(el.firstChild.nodeValue || '').trim()) {
    const nextAfterSpace = el.firstChild.nextSibling;
    if (!nextAfterSpace || (nextAfterSpace.nodeType === 1 && (nextAfterSpace as HTMLElement).hasAttribute('data-inline-token'))) {
      el.removeChild(el.firstChild);
    }
  }
}

export function tryRemoveAdjacentDomToken(
  el: HTMLDivElement,
  key: 'Backspace' | 'Delete',
): boolean {
  if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return false;
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || !sel.isCollapsed) return false;
  const anchor = sel.anchorNode;
  const offset = sel.anchorOffset;

  let tokenToRemove: HTMLElement | null = null;
  if (key === 'Backspace') {
    if (anchor === el && offset > 0) {
      const prev = el.childNodes[offset - 1];
      if (prev && prev.nodeType === 1 && (prev as HTMLElement).hasAttribute('data-inline-token')) {
        tokenToRemove = prev as HTMLElement;
      }
    } else if (anchor && anchor.nodeType === 3 && el.contains(anchor)) {
      const val = anchor.nodeValue || '';
      const prev = anchor.previousSibling;
      if (
        prev &&
        prev.nodeType === 1 &&
        (prev as HTMLElement).hasAttribute('data-inline-token') &&
        (offset === 0 || (offset === 1 && val[0] === ' ' && val.length === 1))
      ) {
        tokenToRemove = prev as HTMLElement;
        if (offset === 1 && val === ' ') {
          anchor.nodeValue = '';
        }
      }
    }
  } else if (key === 'Delete') {
    if (anchor === el && offset < el.childNodes.length) {
      const next = el.childNodes[offset];
      if (next && next.nodeType === 1 && (next as HTMLElement).hasAttribute('data-inline-token')) {
        tokenToRemove = next as HTMLElement;
      }
    } else if (anchor && anchor.nodeType === 3 && offset === (anchor.nodeValue || '').length) {
      const next = anchor.nextSibling;
      if (next && next.nodeType === 1 && (next as HTMLElement).hasAttribute('data-inline-token')) {
        tokenToRemove = next as HTMLElement;
      }
    }
  }

  if (!tokenToRemove) return false;
  const nextSib = tokenToRemove.nextSibling;
  const prevSib = tokenToRemove.previousSibling;
  tokenToRemove.parentNode?.removeChild(tokenToRemove);
  cleanupSurroundingWhitespaceAfterTokenRemoval(el, prevSib, nextSib);
  return true;
}

export function insertPlainTextAtSelection(el: HTMLDivElement, plain: string): boolean {
  if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return false;
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || !el.contains(sel.anchorNode)) return false;
  const range = sel.getRangeAt(0);
  range.deleteContents();
  const textNode = el.ownerDocument.createTextNode(plain);
  range.insertNode(textNode);
  range.setStartAfter(textNode);
  range.collapse(true);
  sel.removeAllRanges();
  sel.addRange(range);
  return true;
}
