import type {
  FocusSelection,
  InlineTokenKind,
  InlineTokenPayload,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
} from '../../fingpt-m2-types';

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
  clear: () => void;
}

export type TickerAssetIconKind = 'stock' | 'etf' | 'fund' | 'index' | 'bond' | 'commodity' | 'futures';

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

export function isDraftSegmentsEmpty(segs: ComposerSegment[] | null | undefined): boolean {
  if (!Array.isArray(segs) || segs.length === 0) return true;
  return segs.every((s) => !s || (s.kind === 'text' && !(s.text || '').trim()));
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

  if (
    trigger &&
    trigger.segmentIndex >= 0 &&
    trigger.segmentIndex < working.length &&
    working[trigger.segmentIndex].kind === 'text'
  ) {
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

  dedupeSingleton(token.kind);
  if (token.kind === 'plan') {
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

export function segmentsSignature(segments: ComposerSegment[]): string {
  return JSON.stringify(normalizeSegments(segments));
}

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
