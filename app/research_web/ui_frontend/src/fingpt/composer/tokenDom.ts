import { createFileTypeIconDom } from '../../FileTypeIcon';
import type { InlineTokenKind, InlineTokenPayload } from '../../fingpt-m2-types';
import {
  normalizeSegments,
  resolveTickerAssetType,
  type ComposerSegment,
} from './composerSegments';

const SVG_NS = 'http://www.w3.org/2000/svg';

function makeSvg(doc: Document, viewBox: string, size: number, cls: string): SVGElement {
  const svg =
    typeof doc.createElementNS === 'function'
      ? doc.createElementNS(SVG_NS, 'svg')
      : (doc.createElement('svg') as unknown as SVGElement);
  svg.setAttribute('viewBox', viewBox);
  svg.setAttribute('width', String(size));
  svg.setAttribute('height', String(size));
  svg.setAttribute('fill', 'none');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('class', cls);
  return svg;
}

function addSvgChild(doc: Document, parent: SVGElement, tag: string, attrs: Record<string, string>) {
  const el =
    typeof doc.createElementNS === 'function'
      ? doc.createElementNS(SVG_NS, tag)
      : (doc.createElement(tag) as unknown as SVGElement);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  parent.appendChild(el);
}

function createTokenIconDom(doc: Document, token: InlineTokenPayload): SVGElement {
  if (token.kind === 'skill') {
    const svg = makeSvg(doc, '0 0 16 16', 14, 'fg-token-icon fg-token-icon--skill');
    addSvgChild(doc, svg, 'path', {
      d: 'M8 1.6 13.4 4.7v6.6L8 14.4 2.6 11.3V4.7L8 1.6Z',
      stroke: 'currentColor',
      'stroke-width': '1.35',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    addSvgChild(doc, svg, 'path', {
      d: 'M2.8 4.9 8 7.9l5.2-3M8 7.9v6.3',
      stroke: 'currentColor',
      'stroke-width': '1.25',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    return svg;
  }
  if (token.kind === 'ticker') {
    const assetType = resolveTickerAssetType(token);
    const svg = makeSvg(doc, '0 0 16 16', 14, `fg-token-icon fg-token-icon--ticker fg-token-icon--${assetType}`);
    svg.setAttribute('data-ticker-asset-type', assetType);
    if (assetType === 'etf') {
      addSvgChild(doc, svg, 'path', {
        d: 'M8 2.2 13.6 5.2 8 8.2 2.4 5.2 8 2.2Z',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M2.4 8.2 8 11.2l5.6-3',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M2.4 11 8 14l5.6-3',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
    } else if (assetType === 'fund') {
      addSvgChild(doc, svg, 'path', {
        d: 'M7.4 3.1a5.3 5.3 0 1 0 5.5 5.5H7.4V3.1Z',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M9.4 2.2v4.4h4.4A4.4 4.4 0 0 0 9.4 2.2Z',
        fill: 'currentColor',
      });
    } else if (assetType === 'index') {
      addSvgChild(doc, svg, 'path', {
        d: 'M2.6 11.8a5.8 5.8 0 1 1 10.8 0',
        stroke: 'currentColor',
        'stroke-width': '1.4',
        'stroke-linecap': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M8 10.6 10.8 6.4',
        stroke: 'currentColor',
        'stroke-width': '1.45',
        'stroke-linecap': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'circle', { cx: '8', cy: '10.8', r: '1.4', fill: 'currentColor' });
    } else if (assetType === 'bond') {
      addSvgChild(doc, svg, 'path', {
        d: 'M2.2 4.5a1.2 1.2 0 0 1 1.2-1.2h9.2a1.2 1.2 0 0 1 1.2 1.2v1.8a1.7 1.7 0 0 0 0 3.4v1.8a1.2 1.2 0 0 1-1.2 1.2H3.4a1.2 1.2 0 0 1-1.2-1.2V9.7a1.7 1.7 0 0 0 0-3.4V4.5Z',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M6.2 6.1v3.8M9.8 6.4l-1.8 3.2',
        stroke: 'currentColor',
        'stroke-width': '1.25',
        'stroke-linecap': 'round',
        fill: 'none',
      });
    } else if (assetType === 'commodity') {
      addSvgChild(doc, svg, 'path', {
        d: 'M5.2 4.2h5.6l1.3 3.4H3.9l1.3-3.4Z',
        fill: 'currentColor',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M2.2 9.4h4.6l.9 2.8H1.3l.9-2.8ZM9.2 9.4h4.6l.9 2.8H8.3l.9-2.8Z',
        stroke: 'currentColor',
        'stroke-width': '1.25',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
    } else if (assetType === 'futures') {
      addSvgChild(doc, svg, 'path', {
        d: 'M5.2 13V3m0 0L2.8 5.4M5.2 3l2.4 2.4',
        stroke: 'currentColor',
        'stroke-width': '1.4',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M10.8 3v10m0 0-2.4-2.4m2.4 2.4 2.4-2.4',
        stroke: 'currentColor',
        'stroke-width': '1.4',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
    } else {
      addSvgChild(doc, svg, 'path', {
        d: 'M5 2.5v2.2M5 10.3v2.7',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'rect', {
        x: '3.2',
        y: '4.7',
        width: '3.6',
        height: '5.6',
        rx: '0.9',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M11 2v2M11 11.2v2.3',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'rect', {
        x: '9.2',
        y: '4',
        width: '3.6',
        height: '7.2',
        rx: '0.9',
        fill: 'currentColor',
      });
    }
    return svg;
  }
  if (token.kind === 'asof') {
    const svg = makeSvg(doc, '0 0 16 16', 14, 'fg-token-icon fg-token-icon--asof');
    addSvgChild(doc, svg, 'rect', {
      x: '2.2',
      y: '3.2',
      width: '11.6',
      height: '10.6',
      rx: '2',
      stroke: 'currentColor',
      'stroke-width': '1.35',
      fill: 'none',
    });
    addSvgChild(doc, svg, 'path', {
      d: 'M5.2 1.8v2.6M10.8 1.8v2.6M2.4 6.6h11.2',
      stroke: 'currentColor',
      'stroke-width': '1.35',
      'stroke-linecap': 'round',
    });
    return svg;
  }
  if (token.kind === 'plan') {
    const svg = makeSvg(doc, '0 0 16 16', 14, 'fg-token-icon fg-token-icon--plan');
    const cmdId = (token.id || '').toLowerCase();
    if (cmdId === '/polish') {
      addSvgChild(doc, svg, 'path', {
        d: 'M3 4.5h10M3 8h7M3 11.5h9',
        stroke: 'currentColor',
        'stroke-width': '1.4',
        'stroke-linecap': 'round',
        fill: 'none',
      });
    } else if (cmdId === '/check') {
      addSvgChild(doc, svg, 'circle', {
        cx: '8',
        cy: '8',
        r: '5.5',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M5.6 8.1l1.6 1.6 3.2-3.4',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
    } else if (cmdId === '/rerun') {
      addSvgChild(doc, svg, 'rect', {
        x: '2.4',
        y: '2.8',
        width: '11.2',
        height: '10.4',
        rx: '1.8',
        stroke: 'currentColor',
        'stroke-width': '1.35',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M2.6 6.4h10.8M6.6 6.4v6.6',
        stroke: 'currentColor',
        'stroke-width': '1.3',
        fill: 'none',
      });
    } else if (cmdId === '/summary') {
      addSvgChild(doc, svg, 'path', {
        d: 'M4 2.5h5.2L12.5 5.8V13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V3.5a1 1 0 0 1 1-1Z',
        stroke: 'currentColor',
        'stroke-width': '1.3',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
      addSvgChild(doc, svg, 'path', {
        d: 'M5.5 8h5M5.5 10.6h3.5',
        stroke: 'currentColor',
        'stroke-width': '1.3',
        'stroke-linecap': 'round',
        fill: 'none',
      });
    } else if (cmdId === '/compliance') {
      addSvgChild(doc, svg, 'path', {
        d: 'M8 2.2 13 4.2v3.6c0 3.1-2.1 5.2-5 6.1-2.9-.9-5-3-5-6.1V4.2L8 2.2Z',
        stroke: 'currentColor',
        'stroke-width': '1.3',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
    } else {
      addSvgChild(doc, svg, 'path', {
        d: 'M3 4.5h10M3 8h7M3 11.5h5M11.2 10.6l1.3 1.3 2.3-2.6',
        stroke: 'currentColor',
        'stroke-width': '1.4',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      });
    }
    return svg;
  }
  if (token.kind === 'quote') {
    const svg = makeSvg(doc, '0 0 24 24', 14, 'fg-token-icon fg-token-icon--quote');
    addSvgChild(doc, svg, 'path', {
      d: 'M16 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z',
      stroke: 'currentColor',
      'stroke-width': '1.8',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    addSvgChild(doc, svg, 'path', {
      d: 'M5 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z',
      stroke: 'currentColor',
      'stroke-width': '1.8',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    return svg;
  }
  if (token.source_type === 'attachment') {
    const svg = makeSvg(doc, '0 0 24 24', 14, 'fg-token-icon fg-token-icon--attachment');
    addSvgChild(doc, svg, 'path', {
      d: 'm21.44 11.05-8.49 8.49a6 6 0 0 1-8.49-8.49l8.49-8.49a4 4 0 1 1 5.66 5.66l-8.5 8.49a2 2 0 1 1-2.82-2.83l7.78-7.78',
      stroke: 'currentColor',
      'stroke-width': '1.8',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    return svg;
  }
  if (token.source_type === 'memory') {
    const svg = makeSvg(doc, '0 0 24 24', 14, 'fg-token-icon fg-token-icon--memory');
    addSvgChild(doc, svg, 'path', {
      d: 'M3 12a9 9 0 1 0 3-6.7L3 8',
      stroke: 'currentColor',
      'stroke-width': '1.8',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    addSvgChild(doc, svg, 'path', {
      d: 'M3 3v5h5M12 7v5l3 2',
      stroke: 'currentColor',
      'stroke-width': '1.8',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    return svg;
  }
  return createFileTypeIconDom(doc, token.path || token.label || token.id, {
    format: token.ext,
    sourceType:
      token.source_type ||
      (token.kind === 'knowledge' ? 'knowledge' : token.kind === 'report' ? 'report' : undefined),
    size: 14,
    className: 'fg-file-type-icon fg-token-icon',
  });
}

export function buildTokenDomElement(
  doc: Document,
  token: InlineTokenPayload,
  editingQuoteId?: string | null,
): HTMLSpanElement {
  const span = doc.createElement('span');
  const extraVariant =
    token.source_type === 'attachment'
      ? ' fg-inline-token--attachment'
      : token.source_type === 'memory'
        ? ' fg-inline-token--memory'
        : '';
  span.className = `fg-inline-token fg-inline-token--${token.kind}${extraVariant}`;
  span.setAttribute('contenteditable', 'false');
  span.setAttribute('data-inline-token', token.kind);
  if (token.id) span.setAttribute('data-token-id', token.id);
  if (token.symbol) span.setAttribute('data-token-symbol', token.symbol);
  if (token.date) span.setAttribute('data-token-date', token.date);
  if (token.source_type === 'attachment' && (token.path || token.id)) {
    span.setAttribute('data-input-chip', token.path || token.id || '');
    span.setAttribute('data-tooltip', `${token.label || token.path || token.id} · 按退格键移除`);
  }
  if (token.source_type === 'memory' && token.id) {
    span.setAttribute('data-memory-chip', token.id);
    span.setAttribute('data-tooltip', `${token.label || token.id} · 按退格键移除`);
  }
  if (token.kind === 'quote') {
    span.setAttribute('data-focus-selection-chip', 'true');
    if (token.id) span.setAttribute('data-quote-edit', token.id);
    if (editingQuoteId && token.id === editingQuoteId) {
      span.setAttribute('data-editing', 'true');
    }
    const qTip = token.note
      ? `${token.heading ? `${token.heading} · ` : ''}引用原文：${token.text || ''}`
      : `${token.heading ? `${token.heading} · ` : ''}${token.text || token.label || ''}`;
    if (qTip) span.setAttribute('data-tooltip', qTip);
  }
  span.setAttribute('data-token-json', JSON.stringify(token));

  span.appendChild(createTokenIconDom(doc, token));

  const textWrap = doc.createElement('span');
  textWrap.className = 'fg-inline-token-text';
  const labelEl = doc.createElement('span');
  labelEl.className = 'fg-inline-token-label';
  labelEl.textContent =
    token.kind === 'quote'
      ? (token.note || token.text || token.label || '').trim()
      : token.kind === 'asof'
        ? token.label || (token.date ? `截至 ${token.date}` : '历史时点')
        : token.kind === 'plan'
          ? !token.label || /^\/?plan$/i.test(token.label.trim())
            ? 'Plan'
            : token.label.replace(/^\/+/, '')
          : token.label || token.symbol || token.id || '';
  textWrap.appendChild(labelEl);

  if (token.kind === 'ticker' && token.symbol && token.label && token.label !== token.symbol) {
    textWrap.appendChild(doc.createTextNode(' '));
    const codeEl = doc.createElement('span');
    codeEl.className = 'fg-inline-token-code';
    codeEl.textContent = token.symbol;
    textWrap.appendChild(codeEl);
  }
  span.appendChild(textWrap);

  if (token.kind === 'quote') {
    const pencil = makeSvg(doc, '0 0 24 24', 13, 'fg-token-icon fg-inline-token-pencil');
    addSvgChild(doc, pencil, 'path', {
      d: 'M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z',
      stroke: 'currentColor',
      'stroke-width': '1.8',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    addSvgChild(doc, pencil, 'path', {
      d: 'm15 5 4 4',
      stroke: 'currentColor',
      'stroke-width': '1.8',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });
    span.appendChild(pencil);
  }
  return span;
}

export function parseDomToSegments(editor: HTMLElement): ComposerSegment[] {
  const out: ComposerSegment[] = [];
  const walk = (node: Node) => {
    if (node.nodeType === 3) {
      const txt = node.nodeValue || '';
      if (txt) out.push({ kind: 'text', text: txt.replace(/\u200B/g, '') });
      return;
    }
    if (node.nodeType !== 1) return;
    const el = node as HTMLElement;
    const tokenKind = el.getAttribute('data-inline-token');
    if (tokenKind) {
      const rawJson = el.getAttribute('data-token-json');
      if (rawJson) {
        try {
          const parsed = JSON.parse(rawJson);
          if (parsed && typeof parsed === 'object' && parsed.kind) {
            out.push(parsed as InlineTokenPayload);
            return;
          }
        } catch {
          // fallback below
        }
      }
      out.push({
        kind: tokenKind as InlineTokenKind,
        id: el.getAttribute('data-token-id') || undefined,
        symbol: el.getAttribute('data-token-symbol') || undefined,
        date: el.getAttribute('data-token-date') || undefined,
        label: el.textContent || undefined,
      });
      return;
    }
    if (el.tagName === 'BR') {
      out.push({ kind: 'text', text: '\n' });
      return;
    }
    const isBlock = el.tagName === 'DIV' || el.tagName === 'P';
    if (isBlock && out.length > 0) {
      const prev = out.at(-1);
      if (!(prev?.kind === 'text' && prev.text?.endsWith('\n'))) {
        out.push({ kind: 'text', text: '\n' });
      }
    }
    for (const child of Array.from(el.childNodes)) {
      walk(child);
    }
  };
  for (const child of Array.from(editor.childNodes)) {
    walk(child);
  }
  const normalized = normalizeSegments(out);
  if (normalized.length === 1 && normalized[0].kind === 'text' && normalized[0].text === '\n') {
    return [];
  }
  return normalized;
}
