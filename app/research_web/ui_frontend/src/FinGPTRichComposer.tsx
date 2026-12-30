import React, { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef } from 'react';
import { createFileTypeIconDom, FileTypeIcon } from './FileTypeIcon';
import { InteractiveTickerToken } from './FinGPTTickerCard';
import type {
  FocusSelection,
  InlineTokenKind,
  InlineTokenPayload,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
} from './fingpt-m2-types';

export const ASOF_INVALID_ERROR = '请输入有效的历史研究时点（YYYY-MM-DD，不能晚于今天）';

export type ComposerSegment = InlineTokenPayload;

export interface AsOfPreset {
  id: string;
  name: string;
  date: string;
  label: string;
}

export interface ActiveTrigger {
  kind: 'mention' | 'skill' | 'slash' | 'asof';
  query: string;
  rawMatch: string;
  startIndex: number;
  segmentIndex: number;
}

export interface SerializedComposer {
  prompt: string;
  plainText: string;
  hasContent: boolean;
  selectedSkills: string[];
  referencedTickers: ReferencedTickerPayload[];
  referencedMaterials: ReferencedMaterialPayload[];
  focusSelections: FocusSelection[];
  asOfDate: string;
  planFirst: boolean;
  inlineTokens: InlineTokenPayload[];
}

export interface FinGPTRichComposerHandle {
  focus: () => void;
  insertToken: (token: InlineTokenPayload, trigger?: ActiveTrigger | null) => void;
  getElement: () => HTMLDivElement | null;
}

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function formatLocalIsoDate(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

export function parseAsOfDate(
  raw: string,
  now: Date = new Date(),
): { ok: true; date: string; label: string } | { ok: false; error: string } {
  const text = String(raw || '').trim();
  if (!text) return { ok: false, error: ASOF_INVALID_ERROR };
  let year = 0;
  let month = 0;
  let day = 0;
  let m = text.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
  if (m) {
    year = Number(m[1]);
    month = Number(m[2]);
    day = Number(m[3]);
  } else {
    m = text.match(/^(\d{4})(\d{2})(\d{2})$/);
    if (!m) return { ok: false, error: ASOF_INVALID_ERROR };
    year = Number(m[1]);
    month = Number(m[2]);
    day = Number(m[3]);
  }
  if (year < 1900 || year > 2100 || month < 1 || month > 12 || day < 1 || day > 31) {
    return { ok: false, error: ASOF_INVALID_ERROR };
  }
  const dt = new Date(year, month - 1, day);
  if (dt.getFullYear() !== year || dt.getMonth() !== month - 1 || dt.getDate() !== day) {
    return { ok: false, error: ASOF_INVALID_ERROR };
  }
  const normalized = `${String(year).padStart(4, '0')}-${pad2(month)}-${pad2(day)}`;
  const todayStr = formatLocalIsoDate(now instanceof Date && !Number.isNaN(now.valueOf()) ? now : new Date());
  if (normalized > todayStr) {
    return { ok: false, error: ASOF_INVALID_ERROR };
  }
  return { ok: true, date: normalized, label: `截至 ${normalized}` };
}

export function getAsOfPresets(now: Date = new Date()): AsOfPreset[] {
  const base = now instanceof Date && !Number.isNaN(now.valueOf()) ? now : new Date();
  const y = base.getFullYear();
  const m = base.getMonth();
  const prevMonthEnd = new Date(y, m, 0);
  const qStart = Math.floor(m / 3) * 3;
  const prevQuarterEnd = new Date(y, qStart, 0);
  const prevYearEnd = new Date(y - 1, 11, 31);
  return [
    { id: 'prev-month-end', name: '上月末', date: formatLocalIsoDate(prevMonthEnd), label: `截至 ${formatLocalIsoDate(prevMonthEnd)}` },
    { id: 'prev-quarter-end', name: '上季末', date: formatLocalIsoDate(prevQuarterEnd), label: `截至 ${formatLocalIsoDate(prevQuarterEnd)}` },
    { id: 'prev-year-end', name: '去年底', date: formatLocalIsoDate(prevYearEnd), label: `截至 ${formatLocalIsoDate(prevYearEnd)}` },
  ];
}

function isCompleteDateCandidate(arg: string): boolean {
  const s = arg.trim();
  return /^\d{4}[-/]\d{2}[-/]\d{2}$/.test(s) || /^\d{8}$/.test(s);
}

/**
 * Normalize and merge adjacent text segments; drop empty text segments.
 */
export function normalizeSegments(raw: ComposerSegment[]): ComposerSegment[] {
  const out: ComposerSegment[] = [];
  for (const seg of raw) {
    if (!seg || !seg.kind) continue;
    if (seg.kind === 'text') {
      const txt = seg.text ?? '';
      if (!txt) continue;
      const prev = out.at(-1);
      if (prev && prev.kind === 'text') {
        prev.text = `${prev.text || ''}${txt}`;
      } else {
        out.push({ kind: 'text', text: txt });
      }
    } else {
      out.push({ ...seg });
    }
  }
  return out;
}

/**
 * Auto-convert valid complete `/asof <date>` text into an inline amber `asof` token,
 * and surface an inline error for invalid/future complete dates without converting them.
 */
export function processLiveAsOfInSegments(
  rawSegments: ComposerSegment[],
  now: Date = new Date(),
): {
  segments: ComposerSegment[];
  convertedDate: string;
  liveError: string;
} {
  let convertedDate = '';
  let liveError = '';
  const out: ComposerSegment[] = [];
  const asofRe = /(^|\s)\/asof\s+([^\s]+)(\s?)/gi;

  for (const seg of rawSegments) {
    if (seg.kind !== 'text') {
      out.push(seg);
      continue;
    }
    const text = seg.text || '';
    let lastIdx = 0;
    asofRe.lastIndex = 0;
    let match: RegExpExecArray | null;
    while ((match = asofRe.exec(text)) !== null) {
      const fullStart = match.index;
      const leadSpace = match[1] || '';
      const candidate = match[2] || '';
      const trailSpace = match[3] || '';
      const completeOrTerminated = isCompleteDateCandidate(candidate) || trailSpace.length > 0;
      if (!completeOrTerminated) continue;
      const parsed = parseAsOfDate(candidate, now);
      if (parsed.ok) {
        const before = text.slice(lastIdx, fullStart) + leadSpace;
        if (before) out.push({ kind: 'text', text: before });
        // Remove any prior asof token so only the latest date stands
        for (let i = out.length - 1; i >= 0; i -= 1) {
          if (out[i].kind === 'asof') out.splice(i, 1);
        }
        out.push({
          kind: 'asof',
          id: parsed.date,
          date: parsed.date,
          label: parsed.label,
        });
        out.push({ kind: 'text', text: trailSpace || ' ' });
        convertedDate = parsed.date;
        lastIdx = fullStart + match[0].length;
      } else {
        liveError = parsed.error;
      }
    }
    const tail = text.slice(lastIdx);
    if (tail) out.push({ kind: 'text', text: tail });
  }
  return {
    segments: normalizeSegments(out),
    convertedDate,
    liveError,
  };
}

/**
 * Check if any text segment still contains an invalid/incomplete `/asof <arg>` command
 * that MUST block sending (never silently fall back to real-time).
 */
export function findInvalidAsOfError(segments: ComposerSegment[], now: Date = new Date()): string {
  for (const seg of segments) {
    if (seg.kind !== 'text') continue;
    const text = seg.text || '';
    const matches = text.matchAll(/(?:^|\s)\/asof(?:\s+([^\s]+))?(?=$|\s)/gi);
    for (const m of matches) {
      const arg = (m[1] || '').trim();
      if (!arg) return ASOF_INVALID_ERROR;
      const res = parseAsOfDate(arg, now);
      if (!res.ok) return res.error;
    }
  }
  return '';
}

export function detectActiveTriggerInText(
  textBeforeCaret: string,
  segmentIndex: number,
  isFirstTextPosition: boolean,
): ActiveTrigger | null {
  if (!textBeforeCaret) return null;

  // 1. `/asof` or `/asof <partial>`
  const asofMatch = textBeforeCaret.match(/(^|\s)(\/asof(?:\s+([^\s]*))?)$/i);
  if (asofMatch && (asofMatch[2].includes(' ') || textBeforeCaret.trim().toLowerCase() === '/asof')) {
    if (asofMatch[2].includes(' ')) {
      const rawMatch = asofMatch[2];
      return {
        kind: 'asof',
        query: (asofMatch[3] || '').trim(),
        rawMatch,
        startIndex: textBeforeCaret.length - rawMatch.length,
        segmentIndex,
      };
    }
  }

  // 2. `@` mentions (ticker / file / knowledge / report)
  // Allow trigger after Chinese text/punctuation while still ignoring email addresses (`foo@bar.com`).
  const atMatch = textBeforeCaret.match(/(^|[^A-Za-z0-9._-])(@([^\s@]*))$/);
  if (atMatch) {
    const rawMatch = atMatch[2];
    return {
      kind: 'mention',
      query: atMatch[3] || '',
      rawMatch,
      startIndex: textBeforeCaret.length - rawMatch.length,
      segmentIndex,
    };
  }

  // 3. `$` skills (also allow directly after Chinese text/punctuation)
  const dollarMatch = textBeforeCaret.match(/(^|[^A-Za-z0-9._-])(\$([^\s$]*))$/);
  if (dollarMatch) {
    const rawMatch = dollarMatch[2];
    return {
      kind: 'skill',
      query: dollarMatch[3] || '',
      rawMatch,
      startIndex: textBeforeCaret.length - rawMatch.length,
      segmentIndex,
    };
  }

  // 4. `/` slash commands (at beginning of text)
  if (isFirstTextPosition) {
    const slashMatch = textBeforeCaret.match(/^\s*(\/([^\s]*))$/);
    if (slashMatch) {
      const rawMatch = slashMatch[1];
      return {
        kind: 'slash',
        query: slashMatch[2] || '',
        rawMatch,
        startIndex: textBeforeCaret.length - rawMatch.length,
        segmentIndex,
      };
    }
  }

  return null;
}

export function replaceTriggerWithToken(
  segments: ComposerSegment[],
  token: InlineTokenPayload,
  trigger?: ActiveTrigger | null,
): ComposerSegment[] {
  const working = segments.map((s) => ({ ...s }));
  const dedupeSingleton = (kind: InlineTokenKind) => {
    if (kind !== 'asof' && kind !== 'plan') return;
    for (let i = working.length - 1; i >= 0; i -= 1) {
      if (working[i].kind === kind) working.splice(i, 1);
    }
  };

  if (trigger && trigger.segmentIndex >= 0 && trigger.segmentIndex < working.length && working[trigger.segmentIndex].kind === 'text') {
    const seg = working[trigger.segmentIndex];
    const txt = seg.text || '';
    const start = Math.max(0, Math.min(trigger.startIndex, txt.length));
    const end = Math.min(txt.length, start + trigger.rawMatch.length);
    const before = txt.slice(0, start);
    const after = txt.slice(end);
    const replacement: ComposerSegment[] = [];
    const hasPrecedingContent = trigger.segmentIndex > 0;
    const cleanBefore = !hasPrecedingContent && !before.trim() ? '' : before;
    if (cleanBefore) replacement.push({ kind: 'text', text: cleanBefore });
    replacement.push({ ...token });
    replacement.push({ kind: 'text', text: after.startsWith(' ') ? after : ` ${after}` });
    working.splice(trigger.segmentIndex, 1, ...replacement);
    if (token.kind === 'asof' || token.kind === 'plan') {
      // Keep only the newly inserted singleton token
      let kept = false;
      for (let i = working.length - 1; i >= 0; i -= 1) {
        if (working[i].kind === token.kind) {
          if (!kept) kept = true;
          else working.splice(i, 1);
        }
      }
    }
    return normalizeSegments(working);
  }

  // Fallback: replace trailing trigger in last text segment or append/prepend
  dedupeSingleton(token.kind);
  if (token.kind === 'plan') {
    // Strip leading `/plan` if present
    if (working[0]?.kind === 'text') {
      working[0].text = (working[0].text || '').replace(/^\s*\/[^\s]*\s*/, '');
    }
    return normalizeSegments([{ ...token }, { kind: 'text', text: ' ' }, ...working]);
  }
  if (token.kind === 'quote') {
    working.push({ ...token });
    working.push({ kind: 'text', text: ' ' });
    return normalizeSegments(working);
  }
  const lastIdx = working.length - 1;
  if (lastIdx >= 0 && working[lastIdx].kind === 'text') {
    const cleaned = (working[lastIdx].text || '').replace(
      /(^|[^A-Za-z0-9._-])(?:@[^\s@]*|\$[^\s$]*|\/asof(?:\s+[^\s]*)?|\/[^\s]*)$/i,
      '$1',
    );
    working[lastIdx] = { kind: 'text', text: cleaned };
  }
  working.push({ ...token });
  working.push({ kind: 'text', text: ' ' });
  return normalizeSegments(working);
}

export function serializeComposerSegments(segments: ComposerSegment[]): SerializedComposer {
  const normalized = normalizeSegments(segments);
  const promptParts: string[] = [];
  const plainParts: string[] = [];
  const skillSet = new Set<string>();
  const tickerMap = new Map<string, ReferencedTickerPayload>();
  const materialMap = new Map<string, ReferencedMaterialPayload>();
  const focusSelections: FocusSelection[] = [];
  let asOfDate = '';
  let planFirst = false;

  for (const seg of normalized) {
    if (seg.kind === 'text') {
      const txt = seg.text || '';
      promptParts.push(txt);
      plainParts.push(txt);
    } else if (seg.kind === 'skill') {
      const id = String(seg.id || '').trim();
      const label = String(seg.label || id).trim();
      if (id) skillSet.add(id);
      if (label) promptParts.push(`$${label}`);
    } else if (seg.kind === 'ticker') {
      const symbol = String(seg.symbol || seg.id || '').trim();
      const name = String(seg.label || '').trim();
      if (symbol && !tickerMap.has(symbol)) {
        tickerMap.set(symbol, {
          symbol,
          ...(name ? { name } : {}),
          ...(seg.market ? { market: seg.market } : {}),
        });
      }
      promptParts.push(name && name !== symbol ? `${name} (${symbol})` : symbol);
    } else if (seg.kind === 'file' || seg.kind === 'knowledge' || seg.kind === 'report') {
      if (seg.source_type === 'memory') continue;
      if (seg.source_type === 'attachment') {
        const id = String(seg.id || seg.path || '').trim();
        const title = String(seg.label || seg.path || id).trim();
        const key = `session_file:${id}`;
        if (id && !materialMap.has(key)) {
          materialMap.set(key, {
            source_type: 'session_file',
            id,
            ...(title ? { title } : {}),
            ...(seg.path ? { path: seg.path } : {}),
          });
        }
        continue;
      }
      const sourceType: 'session_file' | 'knowledge' | 'report' =
        seg.kind === 'file' ? 'session_file' : seg.kind;
      const id = String(seg.id || seg.path || '').trim();
      const title = String(seg.label || seg.path || id).trim();
      const key = `${sourceType}:${id}`;
      if (id && !materialMap.has(key)) {
        materialMap.set(key, {
          source_type: sourceType,
          id,
          ...(title ? { title } : {}),
          ...(seg.path ? { path: seg.path } : {}),
          ...(seg.version ? { version: seg.version } : {}),
        });
      }
      if (title) promptParts.push(`@${title}`);
    } else if (seg.kind === 'asof') {
      if (seg.date) asOfDate = seg.date;
    } else if (seg.kind === 'plan') {
      planFirst = true;
    } else if (seg.kind === 'quote') {
      const qText = String(seg.text || seg.label || '').trim();
      if (qText && focusSelections.length < 12) {
        const cleanNote = String(seg.note || '').trim();
        const cleanHeading = String(seg.heading || '').trim();
        const cleanTurnId = String(seg.turn_id || '').trim();
        focusSelections.push({
          text: qText.slice(0, 8000),
          ...(cleanNote ? { note: cleanNote.slice(0, 2000) } : {}),
          ...(cleanHeading ? { heading: cleanHeading.slice(0, 240) } : {}),
          ...(cleanTurnId ? { turnId: cleanTurnId.slice(0, 120) } : {}),
        });
      }
    }
  }

  const prompt = promptParts.join('').replace(/\s+/g, ' ').trim();
  const plainText = plainParts.join('');
  const hasContent = Boolean(prompt.length > 0 || focusSelections.length > 0);
  const inlineTokens: InlineTokenPayload[] = normalized
    .filter((seg) => seg.kind !== 'text' || Boolean(seg.text))
    .slice(0, 120);

  return {
    prompt,
    plainText,
    hasContent,
    selectedSkills: [...skillSet],
    referencedTickers: [...tickerMap.values()].slice(0, 20),
    referencedMaterials: [...materialMap.values()].slice(0, 20),
    focusSelections,
    asOfDate,
    planFirst,
    inlineTokens,
  };
}

function segmentsSignature(segments: ComposerSegment[]): string {
  return JSON.stringify(normalizeSegments(segments));
}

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

type TickerAssetIconKind = 'stock' | 'etf' | 'fund' | 'index' | 'bond' | 'commodity' | 'futures';

export function resolveTickerAssetType(token: InlineTokenPayload): TickerAssetIconKind {
  const explicit = String(token.asset_type || '').trim().toLowerCase();
  if (
    explicit === 'stock' ||
    explicit === 'etf' ||
    explicit === 'fund' ||
    explicit === 'index' ||
    explicit === 'bond' ||
    explicit === 'commodity' ||
    explicit === 'futures'
  ) {
    return explicit;
  }
  const sym = String(token.symbol || token.id || '').trim().toUpperCase();
  if (!sym) return 'stock';
  if (sym.endsWith('.OF')) return 'fund';
  if (/^(?:51[0-8]\d{3}|56\d{4}|58\d{4})\.SH$|^159\d{3}\.SZ$/.test(sym)) return 'etf';
  if (/^(?:110|111|113|118)\d{3}\.SH$|^(?:123|127|128)\d{3}\.SZ$|\.IB$/.test(sym)) return 'bond';
  if (
    /^(?:000001|000016|000300|000688|000852|000905)\.SH$|^399\d{3}\.SZ$|^899\d{3}\.BJ$|\.(?:HI|GI|HSID)$|^(?:HSI|HSTECH|HSCEI|DJI|NASDAQ|SP500)$/.test(
      sym,
    )
  ) {
    return 'index';
  }
  if (/^(?:XAUUSD|XAGUSD|WTI|BRENT|LMECU|COMEXGC|COMEXSI|COMEXHG|AU9999|AUTD|SHAU|PT9995|IAU9999)$/.test(sym)) {
    return 'commodity';
  }
  if (/^(?:AU|AG|CU|SC|RB|I|M|LC|IF|IH|IC|IM|TL|T|TF|TS)0$/.test(sym)) return 'futures';
  return 'stock';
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
      // 堆叠篮子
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
      // 抽离扇区饼图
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
      // 大盘晴雨表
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
      // 息票券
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
      // 堆叠金锭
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
      // 双向多空箭头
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
      // 股票：迷你 K 线（两根蜡烛）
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
    sourceType: token.source_type || (token.kind === 'knowledge' ? 'knowledge' : token.kind === 'report' ? 'report' : undefined),
    size: 14,
    className: 'fg-file-type-icon fg-token-icon',
  });
}

function buildTokenDomElement(doc: Document, token: InlineTokenPayload, editingQuoteId?: string | null): HTMLSpanElement {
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

function parseDomToSegments(editor: HTMLElement): ComposerSegment[] {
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

/**
 * Reusable React glyph for inline tokens in User Message Bubbles (`.fg-user`) & popups.
 */
export function InlineTokenGlyph({ token, size = 14 }: { token: InlineTokenPayload; size?: number }) {
  if (token.kind === 'skill') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--skill"
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M8 1.6 13.4 4.7v6.6L8 14.4 2.6 11.3V4.7L8 1.6Z"
          stroke="currentColor"
          strokeWidth="1.35"
          strokeLinejoin="round"
        />
        <path
          d="M2.8 4.9 8 7.9l5.2-3M8 7.9v6.3"
          stroke="currentColor"
          strokeWidth="1.25"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (token.kind === 'ticker') {
    const assetType = resolveTickerAssetType(token);
    return (
      <svg
        className={`fg-token-icon fg-token-icon--ticker fg-token-icon--${assetType}`}
        data-ticker-asset-type={assetType}
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        {assetType === 'etf' ? (
          <>
            <path d="M8 2.2 13.6 5.2 8 8.2 2.4 5.2 8 2.2Z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
            <path d="M2.4 8.2 8 11.2l5.6-3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M2.4 11 8 14l5.6-3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" strokeLinejoin="round" />
          </>
        ) : assetType === 'fund' ? (
          <>
            <path d="M7.4 3.1a5.3 5.3 0 1 0 5.5 5.5H7.4V3.1Z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
            <path d="M9.4 2.2v4.4h4.4A4.4 4.4 0 0 0 9.4 2.2Z" fill="currentColor" />
          </>
        ) : assetType === 'index' ? (
          <>
            <path d="M2.6 11.8a5.8 5.8 0 1 1 10.8 0" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            <path d="M8 10.6 10.8 6.4" stroke="currentColor" strokeWidth="1.45" strokeLinecap="round" />
            <circle cx="8" cy="10.8" r="1.4" fill="currentColor" />
          </>
        ) : assetType === 'bond' ? (
          <>
            <path
              d="M2.2 4.5a1.2 1.2 0 0 1 1.2-1.2h9.2a1.2 1.2 0 0 1 1.2 1.2v1.8a1.7 1.7 0 0 0 0 3.4v1.8a1.2 1.2 0 0 1-1.2 1.2H3.4a1.2 1.2 0 0 1-1.2-1.2V9.7a1.7 1.7 0 0 0 0-3.4V4.5Z"
              stroke="currentColor"
              strokeWidth="1.35"
              strokeLinejoin="round"
            />
            <path d="M6.2 6.1v3.8M9.8 6.4l-1.8 3.2" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" />
          </>
        ) : assetType === 'commodity' ? (
          <>
            <path d="M5.2 4.2h5.6l1.3 3.4H3.9l1.3-3.4Z" fill="currentColor" />
            <path
              d="M2.2 9.4h4.6l.9 2.8H1.3l.9-2.8ZM9.2 9.4h4.6l.9 2.8H8.3l.9-2.8Z"
              stroke="currentColor"
              strokeWidth="1.25"
              strokeLinejoin="round"
            />
          </>
        ) : assetType === 'futures' ? (
          <>
            <path d="M5.2 13V3m0 0L2.8 5.4M5.2 3l2.4 2.4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M10.8 3v10m0 0-2.4-2.4m2.4 2.4 2.4-2.4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          </>
        ) : (
          <>
            <path d="M5 2.5v2.2M5 10.3v2.7" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
            <rect x="3.2" y="4.7" width="3.6" height="5.6" rx="0.9" stroke="currentColor" strokeWidth="1.35" />
            <path d="M11 2v2M11 11.2v2.3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
            <rect x="9.2" y="4" width="3.6" height="7.2" rx="0.9" fill="currentColor" />
          </>
        )}
      </svg>
    );
  }
  if (token.kind === 'asof') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--asof"
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        <rect x="2.2" y="3.2" width="11.6" height="10.6" rx="2" stroke="currentColor" strokeWidth="1.35" />
        <path d="M5.2 1.8v2.6M10.8 1.8v2.6M2.4 6.6h11.2" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
      </svg>
    );
  }
  if (token.kind === 'plan') {
    const cmdId = (token.id || '').toLowerCase();
    return (
      <svg
        className="fg-token-icon fg-token-icon--plan"
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        {cmdId === '/polish' ? (
          <path d="M3 4.5h10M3 8h7M3 11.5h9" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        ) : cmdId === '/check' ? (
          <>
            <circle cx="8" cy="8" r="5.5" stroke="currentColor" strokeWidth="1.35" />
            <path
              d="M5.6 8.1l1.6 1.6 3.2-3.4"
              stroke="currentColor"
              strokeWidth="1.35"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </>
        ) : cmdId === '/rerun' ? (
          <>
            <rect x="2.4" y="2.8" width="11.2" height="10.4" rx="1.8" stroke="currentColor" strokeWidth="1.35" />
            <path d="M2.6 6.4h10.8M6.6 6.4v6.6" stroke="currentColor" strokeWidth="1.3" />
          </>
        ) : cmdId === '/summary' ? (
          <>
            <path
              d="M4 2.5h5.2L12.5 5.8V13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V3.5a1 1 0 0 1 1-1Z"
              stroke="currentColor"
              strokeWidth="1.3"
              strokeLinejoin="round"
            />
            <path d="M5.5 8h5M5.5 10.6h3.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
          </>
        ) : cmdId === '/compliance' ? (
          <path
            d="M8 2.2 13 4.2v3.6c0 3.1-2.1 5.2-5 6.1-2.9-.9-5-3-5-6.1V4.2L8 2.2Z"
            stroke="currentColor"
            strokeWidth="1.3"
            strokeLinejoin="round"
          />
        ) : (
          <path
            d="M3 4.5h10M3 8h7M3 11.5h5M11.2 10.6l1.3 1.3 2.3-2.6"
            stroke="currentColor"
            strokeWidth="1.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}
      </svg>
    );
  }
  if (token.kind === 'quote') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--quote"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M16 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M5 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (token.source_type === 'attachment') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--attachment"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="m21.44 11.05-8.49 8.49a6 6 0 0 1-8.49-8.49l8.49-8.49a4 4 0 1 1 5.66 5.66l-8.5 8.49a2 2 0 1 1-2.82-2.83l7.78-7.78"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (token.source_type === 'memory') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--memory"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M3 12a9 9 0 1 0 3-6.7L3 8"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M3 3v5h5M12 7v5l3 2"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  return (
    <FileTypeIcon
      name={token.path || token.label || token.id}
      format={token.ext}
      sourceType={
        token.source_type ||
        (token.kind === 'knowledge' ? 'knowledge' : token.kind === 'report' ? 'report' : undefined)
      }
      size={size}
      className="fg-file-type-icon fg-token-icon"
    />
  );
}

export function InlineTokenPill({ token }: { token: InlineTokenPayload }) {
  const labelText =
    token.kind === 'quote'
      ? (token.note || token.text || token.label || '').trim()
      : token.kind === 'asof'
        ? token.label || (token.date ? `截至 ${token.date}` : '历史时点')
        : token.kind === 'plan'
          ? !token.label || /^\/?plan$/i.test(token.label.trim())
            ? 'Plan'
            : token.label.replace(/^\/+/, '')
          : token.label || token.symbol || token.id || '';
  if (token.kind === 'ticker' && (token.symbol || token.id)) {
    return (
      <InteractiveTickerToken
        token={token}
        assetType={resolveTickerAssetType(token)}
        labelText={labelText}
        glyph={<InlineTokenGlyph token={token} size={14} />}
      />
    );
  }
  const extraVariant =
    token.source_type === 'attachment'
      ? ' fg-inline-token--attachment'
      : token.source_type === 'memory'
        ? ' fg-inline-token--memory'
        : '';
  return (
    <span
      className={`fg-inline-token fg-inline-token--${token.kind}${extraVariant}`}
      data-inline-token={token.kind}
      data-token-id={token.id || undefined}
      data-token-symbol={token.symbol || undefined}
      data-token-date={token.date || undefined}
    >
      <InlineTokenGlyph token={token} size={14} />
      <span className="fg-inline-token-text">
        <span className="fg-inline-token-label">{labelText}</span>
        {token.kind === 'ticker' && token.symbol && token.label && token.label !== token.symbol && (
          <>
            {' '}
            <span className="fg-inline-token-code">{token.symbol}</span>
          </>
        )}
      </span>
    </span>
  );
}

export function InlineTokenFlow({
  tokens,
  fallbackText,
  onClickQuoteCard,
}: {
  tokens?: InlineTokenPayload[];
  fallbackText: string;
  onClickQuoteCard?: (token: InlineTokenPayload) => void;
}) {
  if (!tokens || tokens.length === 0) return <>{fallbackText}</>;
  const hasQuoteTokens = tokens.some((seg) => seg.kind === 'quote');
  if (!hasQuoteTokens) {
    return (
      <span className="fg-inline-token-flow" data-user-inline-tokens="true">
        {tokens.map((seg, idx) =>
          seg.kind === 'text' ? (
            <React.Fragment key={`t-${idx}`}>{seg.text || ''}</React.Fragment>
          ) : (
            <InlineTokenPill key={`${seg.kind}-${seg.id || idx}-${idx}`} token={seg} />
          ),
        )}
      </span>
    );
  }

  const blocks: React.ReactNode[] = [];
  let inlineBuf: InlineTokenPayload[] = [];
  const flushInlineBuf = (keyPrefix: string) => {
    if (!inlineBuf.length) return;
    const hasMeaningful = inlineBuf.some((s) => s.kind !== 'text' || Boolean((s.text || '').trim()));
    if (hasMeaningful) {
      // Trim outer leading/trailing whitespace on boundary text segments so quote cards stack tightly.
      const trimmed = inlineBuf.map((seg, idx) => {
        if (seg.kind !== 'text') return seg;
        let nextText = seg.text || '';
        if (idx === 0) nextText = nextText.replace(/^\s+/, '');
        if (idx === inlineBuf.length - 1) nextText = nextText.replace(/\s+$/, '');
        return { ...seg, text: nextText };
      });
      blocks.push(
        <div key={keyPrefix} className="fg-user-quote-text" data-user-quote-text="true">
          {trimmed.map((seg, idx) =>
            seg.kind === 'text' ? (
              <React.Fragment key={`${keyPrefix}-t-${idx}`}>{seg.text || ''}</React.Fragment>
            ) : (
              <InlineTokenPill key={`${keyPrefix}-${seg.kind}-${seg.id || idx}-${idx}`} token={seg} />
            ),
          )}
        </div>,
      );
    }
    inlineBuf = [];
  };

  tokens.forEach((seg, idx) => {
    if (seg.kind !== 'quote') {
      inlineBuf.push(seg);
      return;
    }
    flushInlineBuf(`pre-${idx}`);
    const quoteBody = (seg.text || seg.label || '').replace(/\s+/g, ' ').trim();
    const prefix = typeof seg.prefix === 'string' && seg.prefix.trim() ? seg.prefix : '';
    const suffix = typeof seg.suffix === 'string' && seg.suffix.trim() ? seg.suffix : '';
    const hasContext = Boolean(prefix || suffix);
    const noteText = (seg.note || '').trim();
    const fileHeading = seg.path && seg.heading ? seg.heading : '';
    blocks.push(
      <button
        key={`quote-${seg.id || idx}-${idx}`}
        type="button"
        className="fg-user-quote-card"
        data-user-quote-card="true"
        data-inline-token="quote"
        data-quote-turn-id={seg.turn_id || undefined}
        data-quote-file-path={seg.path || undefined}
        aria-label={seg.heading ? `引用自 ${seg.heading}：${quoteBody}` : `引用原文：${quoteBody}`}
        data-tooltip={
          seg.path
            ? `引用自「${seg.heading || seg.path}」· 点击打开文件`
            : seg.heading
              ? `引用自「${seg.heading}」· 点击定位原文`
              : '点击定位原文'
        }
        onClick={() => onClickQuoteCard?.(seg)}
      >
        {fileHeading ? <span className="fg-user-quote-file-ref is-num">{fileHeading}</span> : null}
        <span className="fg-user-quote-card-inner">
          {prefix ? <span className="fg-user-quote-ctx">{prefix}</span> : null}
          {hasContext ? (
            <mark className="fg-user-quote-mark">{quoteBody}</mark>
          ) : (
            <span className="fg-user-quote-plain">{quoteBody}</span>
          )}
          {suffix ? <span className="fg-user-quote-ctx">{suffix}</span> : null}
        </span>
      </button>,
    );
    if (noteText) {
      blocks.push(
        <div key={`quote-note-${seg.id || idx}-${idx}`} className="fg-user-quote-note" data-user-quote-note="true">
          {noteText}
        </div>,
      );
    }
  });
  flushInlineBuf('post');

  return (
    <div className="fg-inline-token-flow fg-user-quote-flow" data-user-inline-tokens="true" data-has-quotes="true">
      {blocks}
    </div>
  );
}

export interface FinGPTRichComposerProps {
  segments: ComposerSegment[];
  placeholder: string;
  disabled?: boolean;
  onSegmentsChange: (
    next: ComposerSegment[],
    meta: {
      trigger: ActiveTrigger | null;
      convertedAsOfDate?: string;
      liveAsOfError?: string;
    },
  ) => void;
  onLiveTriggerChange?: (trigger: ActiveTrigger | null) => void;
  onPasteFiles?: (files: File[]) => void;
  onKeyDown?: (event: React.KeyboardEvent<HTMLDivElement>) => void;
  onSubmit?: () => void;
  onAsOfTokenRemoved?: () => void;
  editingQuoteId?: string | null;
  onClickQuoteToken?: (token: InlineTokenPayload, el: HTMLElement) => void;
}

export const FinGPTRichComposer = forwardRef<FinGPTRichComposerHandle, FinGPTRichComposerProps>(
  function FinGPTRichComposer(
    {
      segments,
      placeholder,
      disabled = false,
      onSegmentsChange,
      onLiveTriggerChange,
      onPasteFiles,
      onKeyDown,
      onSubmit,
      onAsOfTokenRemoved,
      editingQuoteId,
      onClickQuoteToken,
    },
    ref,
  ) {
    const editorRef = useRef<HTMLDivElement>(null);
    const composingRef = useRef(false);
    const lastDomSigRef = useRef('');
    const lastShimValueRef = useRef('');
    const pendingCaretAfterIndexRef = useRef<number | null>(null);
    const segmentsRef = useRef<ComposerSegment[]>(segments);
    segmentsRef.current = segments;

    const placeCaretAtEnd = (el: HTMLDivElement) => {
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
    };

    const placeCaretAfterSegment = (el: HTMLDivElement, segIndex: number) => {
      if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return;
      const sel = window.getSelection();
      const doc = el.ownerDocument;
      if (!sel || typeof sel.removeAllRanges !== 'function' || typeof sel.addRange !== 'function' || typeof doc.createRange !== 'function') return;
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
    };

    const syncDomFromSegments = (nextSegs: ComposerSegment[], caretAfterIdx: number | null = null) => {
      const el = editorRef.current;
      if (!el || composingRef.current) return;
      const normalized = normalizeSegments(nextSegs);
      const sig = segmentsSignature(normalized);
      const serialized = serializeComposerSegments(normalized);
      (el as unknown as { _value?: string })._value = serialized.plainText;
      lastShimValueRef.current = serialized.plainText;

      if (sig === lastDomSigRef.current && caretAfterIdx === null) return;
      const doc = el.ownerDocument;
      while (el.firstChild) {
        el.removeChild(el.firstChild);
      }
      for (const seg of normalized) {
        if (seg.kind === 'text') {
          el.appendChild(doc.createTextNode(seg.text || ''));
        } else {
          el.appendChild(buildTokenDomElement(doc, seg, editingQuoteId));
        }
      }
      lastDomSigRef.current = sig;

      if (caretAfterIdx !== null) {
        placeCaretAfterSegment(el, caretAfterIdx);
      }
    };

    useLayoutEffect(() => {
      const targetIdx = pendingCaretAfterIndexRef.current;
      pendingCaretAfterIndexRef.current = null;
      syncDomFromSegments(segments, targetIdx);
    }, [segments]);

    useEffect(() => {
      const el = editorRef.current;
      if (!el) return;
      const quoteEls = el.querySelectorAll('[data-inline-token="quote"]');
      quoteEls.forEach((node) => {
        const htmlEl = node as HTMLElement;
        const tid = htmlEl.getAttribute('data-token-id');
        if (editingQuoteId && tid === editingQuoteId) {
          htmlEl.setAttribute('data-editing', 'true');
        } else {
          htmlEl.removeAttribute('data-editing');
        }
      });
    }, [editingQuoteId, segments]);

    const detectTriggerFromCaret = (segs: ComposerSegment[]): ActiveTrigger | null => {
      const el = editorRef.current;
      if (el && typeof window !== 'undefined' && typeof window.getSelection === 'function') {
        const sel = window.getSelection();
        if (sel && sel.rangeCount > 0 && sel.isCollapsed) {
          const anchor = sel.anchorNode;
          if (anchor && anchor.nodeType === 3 && el.contains(anchor)) {
            const textBefore = (anchor.nodeValue || '').slice(0, sel.anchorOffset);
            // Map DOM text node to its segment index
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
      // Fallback: inspect trailing text segment (works in both browser end-of-line & DOM test shim)
      for (let i = segs.length - 1; i >= 0; i -= 1) {
        if (segs[i].kind === 'text') {
          const isFirst = i === 0 || segs.slice(0, i).every((s) => s.kind === 'plan' || (s.kind === 'text' && !(s.text || '').trim()));
          return detectActiveTriggerInText(segs[i].text || '', i, isFirst || segs[i].text?.trimStart().startsWith('/') === true);
        }
      }
      return null;
    };

    const emitUpdatedSegments = (rawSegs: ComposerSegment[], hadAsOfBefore: boolean) => {
      const processed = processLiveAsOfInSegments(rawSegs);
      const hasAsOfNow = processed.segments.some((s) => s.kind === 'asof');
      if (hadAsOfBefore && !hasAsOfNow) {
        onAsOfTokenRemoved?.();
      }
      if (processed.convertedDate) {
        // Move caret after the newly converted asof token + space
        const idx = processed.segments.findIndex((s) => s.kind === 'asof');
        if (idx >= 0) pendingCaretAfterIndexRef.current = idx + 1;
      }
      const trigger = processed.convertedDate ? null : detectTriggerFromCaret(processed.segments);
      onSegmentsChange(processed.segments, {
        trigger,
        ...(processed.convertedDate ? { convertedAsOfDate: processed.convertedDate } : {}),
        ...(processed.liveError ? { liveAsOfError: processed.liveError } : {}),
      });
    };

    const readDomAndEmit = () => {
      const el = editorRef.current;
      if (!el) return;
      const hadAsOfBefore = segmentsRef.current.some((s) => s.kind === 'asof');
      const domSegs = parseDomToSegments(el);
      if (domSegs.length === 0 && el.childNodes.length > 0) {
        while (el.firstChild) el.removeChild(el.firstChild);
      }
      const domSig = segmentsSignature(domSegs);
      const shimVal = (el as unknown as { _value?: string })._value;
      const shimChanged =
        typeof shimVal === 'string' &&
        shimVal !== lastShimValueRef.current &&
        domSig === lastDomSigRef.current;

      if (shimChanged) {
        lastShimValueRef.current = shimVal;
        const existingTokens = segmentsRef.current.filter((s) => s.kind !== 'text');
        const nextSegs = normalizeSegments([
          ...existingTokens,
          ...(shimVal ? [{ kind: 'text' as const, text: shimVal }] : []),
        ]);
        emitUpdatedSegments(nextSegs, hadAsOfBefore);
        return;
      }

      if (domSig === lastDomSigRef.current) return;

      lastDomSigRef.current = domSig;
      const serialized = serializeComposerSegments(domSegs);
      (el as unknown as { _value?: string })._value = serialized.plainText;
      lastShimValueRef.current = serialized.plainText;
      emitUpdatedSegments(domSegs, hadAsOfBefore);
    };

    const detectLiveComposingTrigger = (): ActiveTrigger | null => {
      const el = editorRef.current;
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
    };

    useImperativeHandle(ref, () => ({
      focus: () => {
        const el = editorRef.current;
        if (!el) return;
        el.focus();
        placeCaretAtEnd(el);
      },
      insertToken: (token, trigger) => {
        const wasComposing = composingRef.current;
        const baseSegs =
          wasComposing && editorRef.current ? parseDomToSegments(editorRef.current) : segmentsRef.current;
        composingRef.current = false;
        editorRef.current?.removeAttribute?.('data-composing');
        if (wasComposing) lastDomSigRef.current = '';
        const nextSegs = replaceTriggerWithToken(baseSegs, token, trigger);
        const insertedIdx = nextSegs.findIndex(
          (s) => s.kind === token.kind && (token.id ? s.id === token.id : true),
        );
        pendingCaretAfterIndexRef.current = insertedIdx >= 0 ? insertedIdx + 1 : nextSegs.length;
        onSegmentsChange(nextSegs, { trigger: null });
        requestAnimationFrame(() => {
          editorRef.current?.focus();
        });
      },
      getElement: () => editorRef.current,
    }));

    const handleBackspaceOrDelete = (event: React.KeyboardEvent<HTMLDivElement>): boolean => {
      const el = editorRef.current;
      if (!el) return false;
      const hadAsOfBefore = segmentsRef.current.some((s) => s.kind === 'asof');

      if (typeof window !== 'undefined' && typeof window.getSelection === 'function') {
        const sel = window.getSelection();
        if (sel && sel.rangeCount > 0 && sel.isCollapsed) {
          const anchor = sel.anchorNode;
          const offset = sel.anchorOffset;
          if (event.key === 'Backspace') {
            let tokenToRemove: HTMLElement | null = null;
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
            if (tokenToRemove) {
              event.preventDefault();
              const nextSib = tokenToRemove.nextSibling;
              const prevSib = tokenToRemove.previousSibling;
              tokenToRemove.parentNode?.removeChild(tokenToRemove);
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
              readDomAndEmit();
              return true;
            }
          } else if (event.key === 'Delete') {
            let tokenToRemove: HTMLElement | null = null;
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
            if (tokenToRemove) {
              event.preventDefault();
              const nextSib = tokenToRemove.nextSibling;
              const prevSib = tokenToRemove.previousSibling;
              tokenToRemove.parentNode?.removeChild(tokenToRemove);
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
              readDomAndEmit();
              return true;
            }
          }
          return false;
        }
      }

      // Shim fallback (no Selection API): single Backspace removes trailing atomic token
      if (event.key === 'Backspace') {
        const cur = [...segmentsRef.current];
        while (cur.length > 0 && cur.at(-1)?.kind === 'text' && !(cur.at(-1)?.text || '').trim()) {
          cur.pop();
        }
        if (cur.length > 0 && cur.at(-1)?.kind !== 'text') {
          event.preventDefault();
          cur.pop();
          emitUpdatedSegments(cur, hadAsOfBefore);
          return true;
        }
      }
      return false;
    };

    const handlePaste = (event: React.ClipboardEvent<HTMLDivElement>) => {
      const items = Array.from(event.clipboardData?.items || []);
      const pastedFiles: File[] = [];
      for (const item of items) {
        if (item.kind === 'file') {
          const f = item.getAsFile();
          if (f) pastedFiles.push(f);
        }
      }
      if (!pastedFiles.length && event.clipboardData?.files?.length) {
        pastedFiles.push(...Array.from(event.clipboardData.files));
      }
      if (pastedFiles.length) {
        event.preventDefault();
        event.stopPropagation();
        onPasteFiles?.(pastedFiles);
        return;
      }

      const plain = event.clipboardData?.getData?.('text/plain');
      if (typeof plain !== 'string') return;
      event.preventDefault();
      const el = editorRef.current;
      if (!el) return;
      if (typeof window !== 'undefined' && typeof window.getSelection === 'function') {
        const sel = window.getSelection();
        if (sel && sel.rangeCount > 0 && el.contains(sel.anchorNode)) {
          const range = sel.getRangeAt(0);
          range.deleteContents();
          const textNode = el.ownerDocument.createTextNode(plain);
          range.insertNode(textNode);
          range.setStartAfter(textNode);
          range.collapse(true);
          sel.removeAllRanges();
          sel.addRange(range);
          readDomAndEmit();
          return;
        }
      }
      // Shim fallback
      const next = normalizeSegments([...segmentsRef.current, { kind: 'text', text: plain }]);
      emitUpdatedSegments(next, segmentsRef.current.some((s) => s.kind === 'asof'));
    };

    const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
      const isIme = Boolean(composingRef.current || event.nativeEvent?.isComposing || event.keyCode === 229);
      if (isIme) return;

      onKeyDown?.(event);
      if (event.defaultPrevented) return;

      if (event.key === 'Backspace' || event.key === 'Delete') {
        if (handleBackspaceOrDelete(event)) return;
      }

      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        event.stopPropagation();
        onSubmit?.();
      }
    };

    // Keep native DOM listeners for `change` and `compositionstart`/`compositionend`
    // so both real browsers and minimal unit-test DOM shims behave identically.
    useEffect(() => {
      const el = editorRef.current;
      if (!el) return;
      const onNativeChange = () => {
        if (!composingRef.current) readDomAndEmit();
      };
      const onNativeCompStart = () => {
        composingRef.current = true;
        el.setAttribute?.('data-composing', 'true');
      };
      const onNativeCompUpdate = () => {
        if (composingRef.current) {
          el.setAttribute?.('data-composing', 'true');
          const live = detectLiveComposingTrigger();
          if (live) onLiveTriggerChange?.(live);
        }
      };
      const onNativeCompEnd = () => {
        composingRef.current = false;
        el.removeAttribute?.('data-composing');
        readDomAndEmit();
      };
      el.addEventListener('change', onNativeChange);
      el.addEventListener('compositionstart', onNativeCompStart);
      el.addEventListener('compositionupdate', onNativeCompUpdate);
      el.addEventListener('compositionend', onNativeCompEnd);
      return () => {
        el.removeEventListener('change', onNativeChange);
        el.removeEventListener('compositionstart', onNativeCompStart);
        el.removeEventListener('compositionupdate', onNativeCompUpdate);
        el.removeEventListener('compositionend', onNativeCompEnd);
      };
    });

    const isEmpty = segments.length === 0 || (segments.length === 1 && segments[0].kind === 'text' && !(segments[0].text || ''));

    return (
      <div
        ref={editorRef}
        id="fingpt-question"
        className="fg-rich-editor"
        role="textbox"
        aria-multiline="true"
        aria-label="输入问题"
        contentEditable={!disabled}
        suppressContentEditableWarning
        data-rich-composer="true"
        data-placeholder={placeholder}
        data-empty={isEmpty ? 'true' : undefined}
        onCompositionStart={() => {
          composingRef.current = true;
          editorRef.current?.setAttribute?.('data-composing', 'true');
        }}
        onCompositionUpdate={() => {
          if (composingRef.current) {
            editorRef.current?.setAttribute?.('data-composing', 'true');
            const live = detectLiveComposingTrigger();
            if (live) onLiveTriggerChange?.(live);
          }
        }}
        onCompositionEnd={() => {
          composingRef.current = false;
          editorRef.current?.removeAttribute?.('data-composing');
          readDomAndEmit();
        }}
        onInput={(e) => {
          const nativeComposing = Boolean((e?.nativeEvent as InputEvent | undefined)?.isComposing);
          if (composingRef.current || nativeComposing) {
            if (nativeComposing) composingRef.current = true;
            editorRef.current?.setAttribute?.('data-composing', 'true');
            const live = detectLiveComposingTrigger();
            if (live) onLiveTriggerChange?.(live);
            return;
          }
          editorRef.current?.removeAttribute?.('data-composing');
          readDomAndEmit();
        }}
        onPaste={handlePaste}
        onKeyDown={handleKeyDown}
        onClick={(e) => {
          if (!onClickQuoteToken) return;
          const target = e.target as HTMLElement | null;
          const quoteEl = target?.closest?.('[data-inline-token="quote"]') as HTMLElement | null;
          if (!quoteEl) return;
          e.preventDefault();
          e.stopPropagation();
          const rawJson = quoteEl.getAttribute('data-token-json');
          if (rawJson) {
            try {
              const parsed = JSON.parse(rawJson) as InlineTokenPayload;
              if (parsed && parsed.kind === 'quote') {
                onClickQuoteToken(parsed, quoteEl);
                return;
              }
            } catch {
              /* ignore */
            }
          }
          const tid = quoteEl.getAttribute('data-token-id') || '';
          const matched = segmentsRef.current.find((s) => s.kind === 'quote' && s.id === tid);
          if (matched) onClickQuoteToken(matched, quoteEl);
        }}
      />
    );
  },
);
