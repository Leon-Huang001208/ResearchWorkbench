import type { ChapterDisplayParts, EditablePlanItem, ParsedPlanOutline } from './planTypes';

type PlanSectionKind = 'unknown' | 'outline' | 'questions' | 'ignore';

const OUTLINE_SECTION_RE =
  /研究提纲|研究框架|分析框架|研究路径|研究大纲|研究计划|核心问题|核心分析|执行步骤|拆解维度|研究章节|研究结构|调研提纲|核查框架|主专题|研究专题|分章专题|专题拆解|拟拆解|二级(?:具体)?小问|分析维度|研究议题|outline|research\s+plan/i;
const QUESTIONS_SECTION_RE =
  /待[你您]?确认|请[你您]?确认|需要[你您]?确认|确认问题|确认事项|确认范围|补充确认|先确认|open\s+questions|questions\s+to\s+confirm/i;
const EXPLICIT_QUESTIONS_HEADING_RE =
  /问题|事项|open\s+questions|questions\s+to\s+confirm/i;
const IGNORE_SECTION_RE =
  /只读预检|数据预检|轻量核查|初步核查|背景概览|现状速览|数据源|数据来源|取数方案|取数计划|工具调用|口径|边界|约束|关键假设|研究假设|方法论|风险提示|局限|交付形式|输出形式|注意事项|排除范围|参考来源|data\s+sources|methodology/i;

function classifySectionTitle(raw: string): PlanSectionKind | null {
  const clean = raw
    .replace(/^#{1,6}\s+/, '')
    .replace(/^\*\*|\*\*$/g, '')
    .replace(/^[一二三四五六七八九十\d]+[、.．)）\s]+/, '')
    .replace(/[：:]\s*$/, '')
    .trim();
  if (!clean || clean.length > 48) return null;
  if (OUTLINE_SECTION_RE.test(clean) && !EXPLICIT_QUESTIONS_HEADING_RE.test(clean)) return 'outline';
  if (QUESTIONS_SECTION_RE.test(clean)) return 'questions';
  if (OUTLINE_SECTION_RE.test(clean)) return 'outline';
  if (IGNORE_SECTION_RE.test(clean)) return 'ignore';
  return null;
}

function classifyPureSectionTitle(raw: string): PlanSectionKind | null {
  const clean = raw
    .replace(/^#{1,6}\s+/, '')
    .replace(/^\*\*|\*\*$/g, '')
    .replace(/^[一二三四五六七八九十\d]+[、.．)）\s]+/, '')
    .replace(/[：:]\s*$/, '')
    .trim();
  if (!clean || clean.length > 20 || /[：:？?，,。]/.test(clean)) return null;
  if (
    /^(?:待您?确认的问题|待确认事项|请确认的问题|确认问题|确认范围|需要确认|补充确认|open\s+questions)$/i.test(
      clean,
    )
  ) {
    return 'questions';
  }
  if (/^(?:研究提纲|研究框架|分析框架|研究路径|研究大纲|研究计划|调研提纲|outline|research\s+plan)$/i.test(clean)) {
    return 'outline';
  }
  if (
    /^(?:轻量核查|初步核查|背景概览|数据来源|数据来源与取数方案|取数方案|取数计划|关键口径|关键口径与(?:边界)?约束|边界与约束|参考来源|data\s+sources|methodology)$/i.test(
      clean,
    )
  ) {
    return 'ignore';
  }
  return null;
}

function cleanOutlineText(raw: string): string {
  return raw
    .replace(/^\*\*(.+?)\*\*(?=[：:\s]|$)/, '$1')
    .replace(/\*\*/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function cleanQuestionText(raw: string): string {
  return cleanOutlineText(raw).replace(/`([^`\n]+)`/g, '$1').trim();
}

function isTechnicalNoiseLine(text: string): boolean {
  const toolTokens = text.match(/`[a-z][a-z0-9_]{3,}`/g);
  if (toolTokens && toolTokens.length >= 2) return true;
  if (/^(?:优先调用\s*DataHub|公开资料用于|主口径采用|数据口径|盈利必须区分|资金行为以|所有事件数据按|注[：:])/i.test(text)) {
    return true;
  }
  return false;
}

export function parsePlanOutline(markdown: string): ParsedPlanOutline {
  const lines = String(markdown || '').split(/\r?\n/);
  let fenceMarker: string | null = null;
  let section: PlanSectionKind = 'unknown';
  let sawExplicitOutlineSection = false;
  let inSubNumberDetail = false;

  const outlineItems: EditablePlanItem[] = [];
  const fallbackItems: EditablePlanItem[] = [];
  const questions: string[] = [];

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    const fenceMatch = trimmed.match(/^(`{3,}|~{3,})/);
    if (fenceMatch) {
      const markerChar = fenceMatch[1][0];
      if (!fenceMarker) {
        fenceMarker = markerChar;
      } else if (fenceMarker === markerChar) {
        fenceMarker = null;
      }
      continue;
    }
    if (fenceMarker || !trimmed) continue;

    const headingMatch = trimmed.match(/^#{1,6}\s+(.+)$/);
    const boldTitleMatch = !headingMatch ? trimmed.match(/^\*\*([^*]{2,80})\*\*[：:]?$/) : null;
    const unwrappedHeading = (headingMatch ? headingMatch[1] : boldTitleMatch ? boldTitleMatch[1] : '')
      .replace(/^\*\*|\*\*$/g, '')
      .trim();
    const isNumberedHeading = /^\d+(?:\.\d+)*[.．、)）]\s*/.test(unwrappedHeading);
    const isTopLevelNumberedHeading =
      Boolean(headingMatch) &&
      /^\d+[.．、)）]\s+/.test(unwrappedHeading) &&
      !/^\d+\.\d+/.test(unwrappedHeading);

    if (unwrappedHeading) {
      inSubNumberDetail = false;
      if (isNumberedHeading) {
        const pureKind = classifyPureSectionTitle(unwrappedHeading);
        if (pureKind) {
          section = pureKind;
          if (pureKind === 'outline') sawExplicitOutlineSection = true;
          continue;
        }
        if (isTopLevelNumberedHeading && section === 'ignore') {
          section = 'outline';
        }
      } else {
        const detected = classifySectionTitle(unwrappedHeading);
        if (detected) {
          section = detected;
          if (detected === 'outline') sawExplicitOutlineSection = true;
          continue;
        }
        if (section === 'outline' && outlineItems.length >= 2) {
          section = 'ignore';
        }
        continue;
      }
    } else if (/^\d+[.．、)）]\s*/.test(trimmed)) {
      const pureKind = classifyPureSectionTitle(trimmed);
      if (pureKind) {
        inSubNumberDetail = false;
        section = pureKind;
        if (pureKind === 'outline') sawExplicitOutlineSection = true;
        continue;
      }
    } else if (trimmed.length <= 28 && !/^[-*+\d]/.test(trimmed) && !/[。！？!?；;]/.test(trimmed)) {
      const plainDetected = classifySectionTitle(trimmed);
      if (plainDetected) {
        inSubNumberDetail = false;
        section = plainDetected;
        if (plainDetected === 'outline') sawExplicitOutlineSection = true;
        continue;
      }
    }

    if (section === 'ignore') continue;

    const normalizedItemLine = trimmed
      .replace(/^#{1,6}\s+/, '')
      .replace(/^\*\*([^*]+)\*\*$/, '$1')
      .trim();

    const checkMatch = normalizedItemLine.match(/^[-*+]\s+\[[ xX]\]\s+(.+)$/);
    const subNumMatch = normalizedItemLine.match(/^\d+\.\d+(?:\.\d+)*[.．、)）]?\s*(.+)$/);
    const topNumMatch = !subNumMatch
      ? normalizedItemLine.match(/^\d+(?:[.．]\s+|[、)）]\s*)(.+)$/)
      : null;
    const bulletMatch = !checkMatch ? normalizedItemLine.match(/^[-*+]\s+(.+)$/) : null;

    if (section === 'questions') {
      const qRaw = checkMatch?.[1] || topNumMatch?.[1] || bulletMatch?.[1] || '';
      if (qRaw) {
        const cleanQ = cleanQuestionText(qRaw);
        if (cleanQ.length >= 4 && cleanQ.length <= 220 && questions.length < 6) {
          questions.push(cleanQ);
        }
      }
      continue;
    }

    const bulletInner = bulletMatch ? bulletMatch[1].replace(/^\*\*(.+?)\*\*/, '$1').trim() : '';
    const bulletSubMatch = bulletInner
      ? bulletInner.match(/^\d+\.\d+(?:\.\d+)*[.．、)）]?\s*(.+)$/)
      : null;
    const rawSubText = subNumMatch?.[1] || bulletSubMatch?.[1] || '';
    if (subNumMatch || bulletSubMatch) {
      inSubNumberDetail = true;
      const cleanSub = cleanOutlineText(rawSubText).replace(/[：:]\s*$/, '').trim();
      if (cleanSub.length >= 2 && cleanSub.length <= 180 && !isTechnicalNoiseLine(cleanSub)) {
        const parentBucket = section === 'outline' ? outlineItems : fallbackItems;
        const parentItem = parentBucket[parentBucket.length - 1];
        if (parentItem) {
          if (!parentItem.subtasks) parentItem.subtasks = [];
          if (parentItem.subtasks.length < 12) {
            parentItem.subtasks.push({
              id: `${parentItem.id}-sub-${parentItem.subtasks.length + 1}`,
              text: cleanSub,
              checked: true,
            });
          }
        }
      }
      continue;
    }

    let extracted = '';
    if (checkMatch) {
      inSubNumberDetail = false;
      extracted = checkMatch[1];
    } else if (topNumMatch) {
      inSubNumberDetail = false;
      extracted = topNumMatch[1];
    } else if (bulletMatch && section === 'outline') {
      if (inSubNumberDetail) continue;
      extracted = bulletMatch[1];
    }

    if (!extracted) continue;
    const clean = cleanOutlineText(extracted);
    if (clean.length < 3 || clean.length > 180) continue;
    if (/^(?:请确认|如需调整|是否确认|确认后|回复|提示|说明)[：:，,]?/.test(clean)) continue;
    if (isTechnicalNoiseLine(clean)) continue;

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

  const items =
    sawExplicitOutlineSection && outlineItems.length >= 2
      ? outlineItems
      : fallbackItems.length >= 2
        ? fallbackItems
        : outlineItems;
  return {
    items: items.map((item, idx) => ({
      ...item,
      id: `plan-item-${idx + 1}`,
      ...(item.subtasks?.length
        ? {
            subtasks: item.subtasks.map((sub, sIdx) => ({
              ...sub,
              id: `plan-sub-${idx + 1}-${sIdx + 1}`,
            })),
          }
        : {}),
    })),
    questions,
  };
}

export function parsePlanOutlineItems(markdown: string): EditablePlanItem[] {
  return parsePlanOutline(markdown).items;
}

export function extractPlanMarkdownLead(markdown: string): { lead: string; hasCollapsedBody: boolean } {
  const raw = String(markdown || '').trim();
  if (!raw) return { lead: '', hasCollapsedBody: false };
  const lines = raw.split(/\r?\n/);
  let fenceMarker: string | null = null;
  let cutIndex = -1;
  let sawTopOutlineTitle = false;
  const firstNonEmptyIdx = lines.findIndex((line) => line.trim().length > 0);

  for (let i = 0; i < lines.length; i += 1) {
    const trimmed = lines[i].trim();
    const fenceMatch = trimmed.match(/^(`{3,}|~{3,})/);
    if (fenceMatch) {
      const ch = fenceMatch[1][0];
      if (!fenceMarker) fenceMarker = ch;
      else if (fenceMarker === ch) fenceMarker = null;
      continue;
    }
    if (fenceMarker || !trimmed) continue;

    if (sawTopOutlineTitle && /^(?:#{1,6}\s+)?(?:\*\*)?1(?:[.．]\s+|[、)）]\s*)/.test(trimmed)) {
      cutIndex = i;
      break;
    }

    const headingMatch = trimmed.match(/^#{1,6}\s+(.+)$/);
    const boldTitleMatch = !headingMatch ? trimmed.match(/^\*\*([^*]{2,80})\*\*[：:]?$/) : null;
    const unwrappedHeading = (headingMatch ? headingMatch[1] : boldTitleMatch ? boldTitleMatch[1] : '')
      .replace(/^\*\*|\*\*$/g, '')
      .trim();
    const isNumberedHeading = /^\d+(?:\.\d+)*[.．、)）]\s*/.test(unwrappedHeading);

    if (unwrappedHeading) {
      const kind = isNumberedHeading
        ? classifyPureSectionTitle(unwrappedHeading)
        : classifySectionTitle(unwrappedHeading);
      if (kind === 'outline' || kind === 'questions') {
        if (kind === 'outline' && i === firstNonEmptyIdx && /^#{1,2}\s+/.test(trimmed)) {
          const nextNonEmpty = lines.slice(i + 1).find((line) => line.trim().length > 0)?.trim() || '';
          const startsOutlineImmediately =
            /^(?:#{1,6}\s+)?(?:\*\*)?(?:[-*+]\s+|\d+(?:[.．]\s+|[、)）]\s*))/.test(nextNonEmpty);
          if (!startsOutlineImmediately) {
            sawTopOutlineTitle = true;
            continue;
          }
        }
        cutIndex = i;
        break;
      }
    } else if (/^\d+[.．、)）]\s*/.test(trimmed)) {
      const pureKind = classifyPureSectionTitle(trimmed);
      if (pureKind === 'outline' || pureKind === 'questions') {
        cutIndex = i;
        break;
      }
    } else if (trimmed.length <= 28 && !/^[-*+\d]/.test(trimmed) && !/[。！？!?；;]/.test(trimmed)) {
      const plainKind = classifySectionTitle(trimmed);
      if (plainKind === 'outline' || plainKind === 'questions') {
        cutIndex = i;
        break;
      }
    }
  }

  if (cutIndex === -1) {
    for (let i = 0; i < lines.length; i += 1) {
      if (/^\s*(?:#{1,6}\s+)?(?:\*\*)?1(?:[.．]\s+|[、)）]\s*)/.test(lines[i])) {
        cutIndex = i;
        break;
      }
    }
  }

  if (cutIndex < 0) return { lead: raw, hasCollapsedBody: false };
  const lead = lines.slice(0, cutIndex).join('\n').trim();
  const rest = lines.slice(cutIndex).join('\n').trim();
  return { lead, hasCollapsedBody: rest.length > 0 };
}

export function splitChapterDisplay(text: string): ChapterDisplayParts {
  const raw = String(text || '');
  const parenMatch = raw.match(/^(.{2,36}?)([（(])([^）)]{4,})([）)])$/);
  if (parenMatch) {
    return {
      title: parenMatch[1],
      openDelim: parenMatch[2],
      scope: parenMatch[3],
      closeDelim: parenMatch[4],
    };
  }
  const colonMatch = raw.match(/^(.{2,24}?)([：:])(.{4,})$/);
  if (colonMatch) {
    return {
      title: colonMatch[1],
      openDelim: colonMatch[2],
      scope: colonMatch[3],
      closeDelim: '',
    };
  }
  return { title: raw, openDelim: '', scope: '', closeDelim: '' };
}
