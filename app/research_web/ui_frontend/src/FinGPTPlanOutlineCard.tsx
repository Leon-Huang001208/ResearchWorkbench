import React, { useEffect, useRef, useState } from 'react';
import { Button } from './components';
import type {
  ConfirmedOutlineChapterSpec,
  ConfirmedOutlineInput,
  FinGPTSkillItem,
} from './fingpt-m2-types';
import { ShellIcon } from './icons';

export interface EditablePlanSubtask {
  id: string;
  text: string;
  checked: boolean;
}

export interface EditablePlanItem {
  id: string;
  text: string;
  checked: boolean;
  subtasks?: EditablePlanSubtask[];
}

export interface PlanOutlineTemplateItem {
  text: string;
  subtasks?: string[];
}

export interface PlanOutlineTemplate {
  id: string;
  name: string;
  builtin?: boolean;
  items: PlanOutlineTemplateItem[];
}

const PLAN_TEMPLATES_STORAGE_KEY = 'rwb.fingpt.plan_templates.v1';

export const PLAN_OUTLINE_STARTER_TEMPLATES: ReadonlyArray<PlanOutlineTemplate> = [
  {
    id: 'builtin-equity-deep',
    name: '个股深度框架',
    builtin: true,
    items: [
      { text: '行业景气与竞争壁垒（空间增速、格局演变与护城河边界）' },
      { text: '财务质量与自由现金流拆解（盈利能力、资本开支与股东回报）' },
      { text: '估值锚与情景测算（历史分位、可比估值与三情景目标区间）' },
      { text: '核心风险与关键跟踪催化（下行边界、业绩验证节点与证伪指标）' },
    ],
  },
  {
    id: 'builtin-industry-cycle',
    name: '行业周期复盘',
    builtin: true,
    items: [
      { text: '供需格局与价格周期（产能投放节奏、库存水位与价格弹性）' },
      { text: '产业链利润分配与成本曲线（上中下游议价权与边际成本锚）' },
      { text: '龙头横向对比与份额演变（技术路线、海外扩张与盈利分化）' },
      { text: '周期拐点信号与配置建议（高频领先指标与标的筛选排序）' },
    ],
  },
  {
    id: 'builtin-earnings-event',
    name: '财报 / 事件速评',
    builtin: true,
    items: [
      { text: '业绩核心超预期与低于预期（收入/利润拆解及与一致预期偏差）' },
      { text: '分业务经营质量与前瞻指标（毛利率、订单/合同负债与现金流）' },
      { text: '管理层指引与盈利预测调整（全年节奏修正与关键假设变化）' },
      { text: '市场定价与交易应对（估值消化程度、赔率评估与风控位）' },
    ],
  },
];

function loadSavedPlanTemplates(): PlanOutlineTemplate[] {
  try {
    const raw = globalThis.localStorage?.getItem(PLAN_TEMPLATES_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out: PlanOutlineTemplate[] = [];
    for (const entry of parsed) {
      if (!entry || typeof entry.id !== 'string' || typeof entry.name !== 'string' || !Array.isArray(entry.items)) {
        continue;
      }
      const cleanName = entry.name.trim().slice(0, 32);
      const validItems: PlanOutlineTemplateItem[] = [];
      for (const it of entry.items.slice(0, 12)) {
        if (!it || typeof it.text !== 'string' || !it.text.trim()) continue;
        const cleanSubs = Array.isArray(it.subtasks)
          ? it.subtasks
              .map((s: unknown) => (typeof s === 'string' ? s.trim().slice(0, 240) : ''))
              .filter(Boolean)
              .slice(0, 12)
          : [];
        validItems.push({
          text: it.text.trim().slice(0, 240),
          ...(cleanSubs.length ? { subtasks: cleanSubs } : {}),
        });
      }
      if (cleanName && validItems.length >= 1) {
        out.push({ id: entry.id.slice(0, 64), name: cleanName, items: validItems });
      }
      if (out.length >= 20) break;
    }
    return out;
  } catch {
    return [];
  }
}

function saveCustomPlanTemplates(templates: PlanOutlineTemplate[]): void {
  try {
    globalThis.localStorage?.setItem(PLAN_TEMPLATES_STORAGE_KEY, JSON.stringify(templates.slice(0, 20)));
  } catch {
    // Ignore storage quota or sandbox restrictions
  }
}

export interface ParsedPlanOutline {
  items: EditablePlanItem[];
  questions: string[];
}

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

/**
 * Identify pure top-level section titles even when numbered (e.g. `1. 研究提纲`,
 * `2. 待您确认的问题`) without misclassifying numbered chapters that happen to
 * contain keywords like `3. 风险提示与下行边界`.
 */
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
  // Skip DataHub / MCP tool lists or pure methodology/convention specs
  const toolTokens = text.match(/`[a-z][a-z0-9_]{3,}`/g);
  if (toolTokens && toolTokens.length >= 2) return true;
  if (/^(?:优先调用\s*DataHub|公开资料用于|主口径采用|数据口径|盈利必须区分|资金行为以|所有事件数据按|注[：:])/i.test(text)) {
    return true;
  }
  return false;
}

/**
 * Extract editable research outline items & optional confirmation questions
 * from a `/plan` assistant response using section-aware semantics.
 */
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

    // Detect Markdown headings (`#{1,6}`), standalone bold section titles (`**...**`),
    // plain standalone section titles, or pure numbered section titles (`1. 研究提纲`).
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
          // Non-numbered unrecognised heading ends the outline section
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

    // Normalize optional heading prefix (`#{1,6}`) & full-line bold wrapper (`**1. ...**`)
    const normalizedItemLine = trimmed
      .replace(/^#{1,6}\s+/, '')
      .replace(/^\*\*([^*]+)\*\*$/, '$1')
      .trim();

    // Extract structured list entry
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

    // Capture sub-numbered detail items (e.g. `1.1 ...`, `- 1.1 ...`, `- **1.1 ...**`) as subtasks
    // attached to the current top-level chapter (NEVER promoting them or their nested bullets to chapters).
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

    // In untitled responses, trailing questions (`...？`) go into questions rather than outline checkboxes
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

  const items = sawExplicitOutlineSection && outlineItems.length >= 2 ? outlineItems : fallbackItems.length >= 2 ? fallbackItems : outlineItems;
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

/**
 * Split a `/plan` response into its concise opening checkup/framing (`lead`)
 * and whether the duplicate outline/questions body should be collapsed into a
 * disclosure above the interactive blueprint card.
 */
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
    // Untitled outline: cut right before the first numbered chapter if there is an intro line above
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

interface ChapterDisplayParts {
  title: string;
  openDelim: string;
  scope: string;
  closeDelim: string;
}

function splitChapterDisplay(text: string): ChapterDisplayParts {
  const raw = String(text || '');
  // Match trailing parenthetical scope: e.g. `行业景气与市占率格局（动力/储能出货增速…）`
  const parenMatch = raw.match(/^(.{2,36}?)([（(])([^）)]{4,})([）)])$/);
  if (parenMatch) {
    return {
      title: parenMatch[1],
      openDelim: parenMatch[2],
      scope: parenMatch[3],
      closeDelim: parenMatch[4],
    };
  }
  // Match colon scope: e.g. `事实层：复盘区间涨跌幅与成交量`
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

export function FinGPTPlanOutlineCard({
  sourceKey,
  sourceTurnId,
  markdown,
  defaultDeepResearch,
  busy,
  onConfirmRun,
  onReviseOutline,
}: {
  sourceKey: string;
  sourceTurnId?: string;
  markdown: string;
  defaultDeepResearch: boolean;
  busy: boolean;
  availableSkills?: FinGPTSkillItem[];
  onEnsureSkills?: () => void;
  onConfirmRun: (
    prompt: string,
    opts: { deepResearch: boolean; confirmedOutline?: ConfirmedOutlineInput },
  ) => Promise<boolean> | void;
  onReviseOutline?: (
    prompt: string,
    opts: { deepResearch: boolean },
  ) => Promise<boolean> | void;
}) {
  const isDeepOrigin = Boolean(defaultDeepResearch);
  const [parsed, setParsed] = useState<ParsedPlanOutline>(() => parsePlanOutline(markdown));
  const [items, setItems] = useState<EditablePlanItem[]>(() => parsed.items);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState('');
  const [expandedChapters, setExpandedChapters] = useState<Record<string, boolean>>({});
  const [editingSubtask, setEditingSubtask] = useState<{ itemId: string; subId: string } | null>(null);
  const [subEditDraft, setSubEditDraft] = useState('');
  const [addingSubForId, setAddingSubForId] = useState<string | null>(null);
  const [newSubText, setNewSubText] = useState('');
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [customTemplates, setCustomTemplates] = useState<PlanOutlineTemplate[]>(() => loadSavedPlanTemplates());
  const [saveTplOpen, setSaveTplOpen] = useState(false);
  const [saveTplName, setSaveTplName] = useState('');
  const [addingOpen, setAddingOpen] = useState(false);
  const [newItemText, setNewItemText] = useState('');
  const [questionsOpen, setQuestionsOpen] = useState(false);
  const [activeQuestionIdx, setActiveQuestionIdx] = useState(0);
  const [questionAnswers, setQuestionAnswers] = useState<Record<number, string>>({});
  const [supplementNote, setSupplementNote] = useState('');
  const [useDeep, setUseDeep] = useState(isDeepOrigin);
  const [submitting, setSubmitting] = useState(false);
  const [submittedCount, setSubmittedCount] = useState<number | null>(null);
  const [submittedKind, setSubmittedKind] = useState<'run' | 'revise'>('run');
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [dragOverId, setDragOverId] = useState<string | null>(null);
  const cardRef = useRef<HTMLElement | null>(null);
  const addInputRef = useRef<HTMLInputElement | null>(null);
  const addSubInputRef = useRef<HTMLInputElement | null>(null);
  const questionInputRef = useRef<HTMLTextAreaElement | null>(null);
  const noteInputRef = useRef<HTMLTextAreaElement | null>(null);
  const saveTplInputRef = useRef<HTMLInputElement | null>(null);
  const rowBtnRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    const next = parsePlanOutline(markdown);
    setParsed(next);
    setItems(next.items);
    setEditingId(null);
    setEditDraft('');
    setExpandedChapters({});
    setEditingSubtask(null);
    setSubEditDraft('');
    setAddingSubForId(null);
    setNewSubText('');
    setTemplatesOpen(false);
    setSaveTplOpen(false);
    setSaveTplName('');
    setAddingOpen(false);
    setNewItemText('');
    setQuestionsOpen(false);
    setActiveQuestionIdx(0);
    setQuestionAnswers({});
    setSupplementNote('');
    setSubmitting(false);
    setSubmittedCount(null);
    setSubmittedKind('run');
    setDraggedId(null);
    setDragOverId(null);
  }, [sourceKey, markdown]);

  useEffect(() => {
    if (!questionsOpen) return;
    queueMicrotask(() => {
      const el = questionInputRef.current;
      if (!el) return;
      el.focus();
      const len = el.value.length;
      el.setSelectionRange?.(len, len);
    });
  }, [questionsOpen, activeQuestionIdx]);

  useEffect(() => {
    setUseDeep(Boolean(defaultDeepResearch));
  }, [defaultDeepResearch]);

  useEffect(() => {
    if (addingOpen) addInputRef.current?.focus();
  }, [addingOpen]);

  useEffect(() => {
    if (addingSubForId) addSubInputRef.current?.focus();
  }, [addingSubForId]);

  useEffect(() => {
    if (saveTplOpen) saveTplInputRef.current?.focus();
  }, [saveTplOpen]);

  useEffect(() => {
    if (!templatesOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      const target = ev.target as Node | null;
      if (!target) return;
      if (!cardRef.current?.querySelector('.fg-plan-outline-tpl-anchor')?.contains(target)) {
        setTemplatesOpen(false);
        setSaveTplOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key !== 'Escape') return;
      if (saveTplOpen) {
        setSaveTplOpen(false);
      } else if (templatesOpen) {
        setTemplatesOpen(false);
      }
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [templatesOpen, saveTplOpen]);

  if (submittedCount !== null) {
    if (submittedKind === 'revise') {
      return (
        <div className="fg-plan-outline-confirmed" data-plan-outline-confirmed="true" role="status">
          <ShellIcon name="refresh" />
          <span>已提交修改意见，正在生成新版研究提纲…</span>
        </div>
      );
    }
    const effectiveDeep = isDeepOrigin && useDeep;
    const isParallel = effectiveDeep && submittedCount >= 2;
    return (
      <div className="fg-plan-outline-confirmed" data-plan-outline-confirmed="true" role="status">
        <ShellIcon name="checkCircle" />
        <span>
          已按 {submittedCount} 项研究提纲启动{isParallel ? '分章并行深度研究' : effectiveDeep ? '深度研究' : '研究'}
        </span>
      </div>
    );
  }

  // Gate card visibility on parsed source outline so removing chapters down to 1
  // never unmounts the card or discards the user's supplemental note.
  if (parsed.items.length < 2) return null;

  const checkedItems = items.filter((it) => it.checked && it.text.trim().length > 0);
  const isDirty =
    items.length !== parsed.items.length ||
    items.some((it, idx) => {
      const orig = parsed.items[idx];
      if (!orig || it.text !== orig.text || it.checked !== orig.checked) return true;
      const curSubs = it.subtasks || [];
      const origSubs = orig.subtasks || [];
      if (curSubs.length !== origSubs.length) return true;
      return curSubs.some(
        (sub, sIdx) =>
          sub.text !== origSubs[sIdx]?.text || sub.checked !== origSubs[sIdx]?.checked,
      );
    });

  const startEdit = (it: EditablePlanItem) => {
    setEditingSubtask(null);
    setSubEditDraft('');
    setEditingId(it.id);
    setEditDraft(it.text);
  };

  const toggleChapterExpanded = (itemId: string) => {
    setExpandedChapters((prev) => ({ ...prev, [itemId]: !prev[itemId] }));
  };

  const startSubtaskEdit = (itemId: string, sub: EditablePlanSubtask) => {
    setEditingId(null);
    setEditDraft('');
    setEditingSubtask({ itemId, subId: sub.id });
    setSubEditDraft(sub.text);
  };

  const commitSubtaskEdit = (itemId: string, subId: string) => {
    const clean = subEditDraft.trim();
    if (clean) {
      setItems((prev) =>
        prev.map((x) =>
          x.id === itemId
            ? {
                ...x,
                subtasks: (x.subtasks || []).map((s) =>
                  s.id === subId ? { ...s, text: clean } : s,
                ),
              }
            : x,
        ),
      );
    }
    setEditingSubtask(null);
    setSubEditDraft('');
  };

  const cancelSubtaskEdit = () => {
    setEditingSubtask(null);
    setSubEditDraft('');
  };

  const handleToggleSubtask = (itemId: string, subId: string, checked: boolean) => {
    setItems((prev) =>
      prev.map((x) =>
        x.id === itemId
          ? {
              ...x,
              subtasks: (x.subtasks || []).map((s) =>
                s.id === subId ? { ...s, checked } : s,
              ),
            }
          : x,
      ),
    );
  };

  const handleRemoveSubtask = (itemId: string, subId: string) => {
    setItems((prev) =>
      prev.map((x) => {
        if (x.id !== itemId) return x;
        const remaining = (x.subtasks || []).filter((s) => s.id !== subId);
        return { ...x, subtasks: remaining.length ? remaining : undefined };
      }),
    );
    if (editingSubtask?.itemId === itemId && editingSubtask?.subId === subId) {
      cancelSubtaskEdit();
    }
  };

  const closeAddSubtask = () => {
    setAddingSubForId(null);
    setNewSubText('');
  };

  const handleAddSubtask = (itemId: string) => {
    const clean = newSubText.trim();
    if (!clean) {
      closeAddSubtask();
      return;
    }
    setItems((prev) =>
      prev.map((x) => {
        if (x.id !== itemId) return x;
        const cur = x.subtasks || [];
        if (cur.length >= 12) return x;
        return {
          ...x,
          subtasks: [
            ...cur,
            {
              id: `plan-sub-${Date.now()}-${cur.length + 1}`,
              text: clean.slice(0, 240),
              checked: true,
            },
          ],
        };
      }),
    );
    closeAddSubtask();
  };

  const applyTemplate = (tpl: PlanOutlineTemplate) => {
    setItems(
      tpl.items.map((it, idx) => ({
        id: `tpl-${tpl.id}-${Date.now()}-${idx + 1}`,
        text: it.text,
        checked: true,
        ...(it.subtasks?.length
          ? {
              subtasks: it.subtasks.map((st, sIdx) => ({
                id: `tpl-sub-${tpl.id}-${Date.now()}-${idx + 1}-${sIdx + 1}`,
                text: st,
                checked: true,
              })),
            }
          : {}),
      })),
    );
    setEditingId(null);
    setEditingSubtask(null);
    setExpandedChapters({});
    setTemplatesOpen(false);
    setSaveTplOpen(false);
  };

  const handleSaveCurrentTemplate = () => {
    const name = saveTplName.trim();
    const active = items.filter((it) => it.text.trim().length > 0);
    if (!name || !active.length) return;
    const nextTpl: PlanOutlineTemplate = {
      id: `custom-${Date.now()}`,
      name: name.slice(0, 32),
      items: active.map((it) => {
        const subs = (it.subtasks || [])
          .filter((s) => s.checked && s.text.trim())
          .map((s) => s.text.trim());
        return {
          text: it.text.trim(),
          ...(isDeepOrigin && subs.length ? { subtasks: subs } : {}),
        };
      }),
    };
    const nextList = [nextTpl, ...customTemplates.filter((t) => t.name !== nextTpl.name)].slice(0, 20);
    setCustomTemplates(nextList);
    saveCustomPlanTemplates(nextList);
    setSaveTplName('');
    setSaveTplOpen(false);
  };

  const handleDeleteTemplate = (id: string) => {
    const nextList = customTemplates.filter((t) => t.id !== id);
    setCustomTemplates(nextList);
    saveCustomPlanTemplates(nextList);
  };

  const commitEdit = (id: string) => {
    const clean = editDraft.trim();
    if (clean) {
      setItems((prev) => prev.map((x) => (x.id === id ? { ...x, text: clean } : x)));
    }
    setEditingId(null);
    setEditDraft('');
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditDraft('');
  };

  const moveItem = (index: number, delta: -1 | 1) => {
    const nextIndex = index + delta;
    if (nextIndex < 0 || nextIndex >= items.length) return;
    setItems((prev) => {
      const next = [...prev];
      const [moved] = next.splice(index, 1);
      next.splice(nextIndex, 0, moved);
      return next;
    });
  };

  const reorderById = (fromId: string, toId: string) => {
    if (!fromId || !toId || fromId === toId) return;
    setItems((prev) => {
      const fromIdx = prev.findIndex((x) => x.id === fromId);
      const toIdx = prev.findIndex((x) => x.id === toId);
      if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return prev;
      const next = [...prev];
      const [moved] = next.splice(fromIdx, 1);
      next.splice(toIdx, 0, moved);
      return next;
    });
  };

  const handleReset = () => {
    setItems(
      parsed.items.map((it) => ({
        ...it,
        ...(it.subtasks ? { subtasks: it.subtasks.map((s) => ({ ...s })) } : {}),
      })),
    );
    setEditingId(null);
    setEditDraft('');
    setEditingSubtask(null);
    setSubEditDraft('');
    setAddingSubForId(null);
    setNewSubText('');
  };

  const handleToggleAll = () => {
    const allChecked = items.length > 0 && checkedItems.length === items.length;
    setItems((prev) => prev.map((x) => ({ ...x, checked: !allChecked })));
  };

  const safeQuestionIdx = parsed.questions.length
    ? Math.min(Math.max(activeQuestionIdx, 0), parsed.questions.length - 1)
    : 0;
  const currentQuestion = parsed.questions[safeQuestionIdx] || '';
  const currentQuestionAnswer = questionAnswers[safeQuestionIdx] || '';
  const isLastQuestion = safeQuestionIdx >= parsed.questions.length - 1;
  const answeredQuestionCount = parsed.questions.reduce(
    (acc, _, idx) => acc + ((questionAnswers[idx] || '').trim() ? 1 : 0),
    0,
  );

  const handleQuestionAnswerChange = (value: string) => {
    setQuestionAnswers((prev) => ({ ...prev, [safeQuestionIdx]: value }));
  };

  const handleQuestionAdvance = () => {
    if (!isLastQuestion) {
      setActiveQuestionIdx(safeQuestionIdx + 1);
    } else {
      setQuestionsOpen(false);
    }
  };

  const handleQuestionSkip = () => {
    setQuestionAnswers((prev) => {
      if (!(safeQuestionIdx in prev)) return prev;
      const next = { ...prev };
      delete next[safeQuestionIdx];
      return next;
    });
    handleQuestionAdvance();
  };

  const handleQuestionStep = (delta: -1 | 1) => {
    const nextIdx = safeQuestionIdx + delta;
    if (nextIdx < 0 || nextIdx >= parsed.questions.length) return;
    setActiveQuestionIdx(nextIdx);
  };

  const buildCombinedSupplementNote = (): string => {
    const qaLines = parsed.questions
      .map((q, idx) => {
        const ans = (questionAnswers[idx] || '').trim();
        if (!ans) return '';
        return `问题${idx + 1}（${q}）：${ans}`;
      })
      .filter(Boolean);
    const freeNote = supplementNote.trim();
    return [...qaLines, ...(freeNote ? [freeNote] : [])].join('\n');
  };

  const closeAdd = () => {
    setAddingOpen(false);
    setNewItemText('');
    queueMicrotask(() => {
      cardRef.current?.querySelector<HTMLButtonElement>('[data-plan-outline-add-trigger="true"]')?.focus();
    });
  };

  const handleAdd = () => {
    const clean = newItemText.trim();
    if (!clean) {
      closeAdd();
      return;
    }
    setItems((prev) => [
      ...prev,
      { id: `plan-item-${Date.now()}-${prev.length + 1}`, text: clean, checked: true },
    ]);
    closeAdd();
  };

  const resolveEffectiveItems = (): EditablePlanItem[] => {
    let resolved = items;
    if (editingId) {
      const cleanEdit = editDraft.trim();
      if (cleanEdit) {
        resolved = resolved.map((x) => (x.id === editingId ? { ...x, text: cleanEdit } : x));
      }
    }
    if (editingSubtask) {
      const cleanSubEdit = subEditDraft.trim();
      if (cleanSubEdit) {
        resolved = resolved.map((x) =>
          x.id === editingSubtask.itemId
            ? {
                ...x,
                subtasks: (x.subtasks || []).map((s) =>
                  s.id === editingSubtask.subId ? { ...s, text: cleanSubEdit } : s,
                ),
              }
            : x,
        );
      }
    }
    if (addingSubForId) {
      const cleanNewSub = newSubText.trim();
      if (cleanNewSub) {
        resolved = resolved.map((x) =>
          x.id === addingSubForId
            ? {
                ...x,
                subtasks: [
                  ...(x.subtasks || []),
                  { id: `plan-sub-pending-${Date.now()}`, text: cleanNewSub.slice(0, 240), checked: true },
                ].slice(0, 12),
              }
            : x,
        );
      }
    }
    if (addingOpen) {
      const cleanNew = newItemText.trim();
      if (cleanNew) {
        resolved = [
          ...resolved,
          { id: `plan-item-pending-${Date.now()}`, text: cleanNew, checked: true },
        ];
      }
    }
    return resolved;
  };

  const handleRun = async () => {
    const effective = resolveEffectiveItems().filter((it) => it.checked && it.text.trim().length > 0);
    if (!effective.length || busy || submitting) return;
    const chapters = effective.map((it) => it.text.trim()).filter(Boolean);
    const chapterSpecs: ConfirmedOutlineChapterSpec[] = isDeepOrigin
      ? effective
          .map((it): ConfirmedOutlineChapterSpec | null => {
            const checkedSubs = (it.subtasks || [])
              .filter((s) => s.checked && s.text.trim().length > 0)
              .map((s) => s.text.trim());
            if (!checkedSubs.length) return null;
            return {
              title: it.text.trim(),
              subtasks: checkedSubs,
            };
          })
          .filter((x): x is ConfirmedOutlineChapterSpec => x !== null)
      : [];
    const extra = buildCombinedSupplementNote();
    const effectiveUseDeep = isDeepOrigin ? useDeep : false;
    const isParallel = effectiveUseDeep && chapters.length >= 2;
    const header = isParallel
      ? `按已确认的 ${chapters.length} 项研究提纲启动分章并行深度研究`
      : `按已确认的 ${chapters.length} 项研究提纲开始研究`;
    const prompt = extra ? `${header}\n补充要求：${extra}` : header;
    const confirmedOutline: ConfirmedOutlineInput = {
      chapters,
      ...(extra ? { supplementNote: extra } : {}),
      ...(sourceTurnId ? { sourceTurnId } : {}),
      ...(chapterSpecs.length ? { chapterSpecs } : {}),
    };
    setSubmitting(true);
    try {
      const ok = await onConfirmRun(prompt, { deepResearch: effectiveUseDeep, confirmedOutline });
      if (ok !== false) {
        setSubmittedKind('run');
        setSubmittedCount(chapters.length);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevise = async () => {
    const effective = resolveEffectiveItems().filter((it) => it.checked && it.text.trim().length > 0);
    if (!onReviseOutline || !effective.length || busy || submitting) return;
    const chapterLines = effective.flatMap((it, idx) => {
      const head = `${idx + 1}. ${it.text.trim()}`;
      if (!isDeepOrigin) return [head];
      const subs = (it.subtasks || [])
        .filter((s) => s.checked && s.text.trim().length > 0)
        .map((s, sIdx) => `  ${idx + 1}.${sIdx + 1} ${s.text.trim()}`);
      return [head, ...subs];
    });
    const extra = buildCombinedSupplementNote();
    const prompt = [
      '请结合我调整后的章节结构与补充说明，重新优化一版研究提纲（仍保持只读确认，暂不启动正式执行）：',
      ...chapterLines,
      ...(extra ? ['', `补充意见与待确认问题回复：${extra}`] : []),
    ].join('\n');
    const effectiveUseDeep = isDeepOrigin ? useDeep : false;
    setSubmitting(true);
    try {
      const ok = await onReviseOutline(prompt, { deepResearch: effectiveUseDeep });
      if (ok !== false) {
        setSubmittedKind('revise');
        setSubmittedCount(effective.length);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const notePlaceholder =
    parsed.questions.length > 0 && answeredQuestionCount > 0
      ? `已逐题补充 ${answeredQuestionCount}/${parsed.questions.length} 项；如需其他要求可在此补充（选填）…`
      : parsed.questions.length > 0
        ? `其他补充要求（选填，上方 ${parsed.questions.length} 项待确认问题可展开逐题回复）…`
        : '补充额外关注点、口径偏好或输出要求（选填）…';
  const noteRows = supplementNote.includes('\n') || supplementNote.length > 52 ? 2 : 1;
  const headerTitle = isDeepOrigin ? '深度研究' : '提纲规划';
  const parallelBadge = !isDeepOrigin
    ? '单轮直出'
    : useDeep && checkedItems.length >= 2
      ? `分章并行 · ${Math.min(checkedItems.length, 5)} 路`
      : useDeep
        ? '深度研究'
        : '单轮执行';
  const primaryCtaLabel = isDeepOrigin ? '开始研究' : '开始执行';
  const canRevise = Boolean(isDirty || supplementNote.trim() || answeredQuestionCount > 0);

  return (
    <section
      ref={cardRef}
      className="fg-plan-outline-card"
      aria-label="研究提纲确认"
      data-plan-outline-card="true"
      data-outline-origin={isDeepOrigin ? 'deep' : 'plan'}
    >
      <div className="fg-plan-outline-head">
        <div className="fg-plan-outline-head-left">
          <ShellIcon name="listChecks" />
          <span className="fg-plan-outline-title">{headerTitle}</span>
          <span className="fg-plan-outline-pill">{parallelBadge}</span>
        </div>
        <div className="fg-plan-outline-head-right">
          {isDirty && (
            <button
              type="button"
              className="fg-plan-outline-head-btn"
              data-plan-outline-reset="true"
              onClick={handleReset}
            >
              <ShellIcon name="undo" />
              <span>重置</span>
            </button>
          )}
          {isDeepOrigin && (
            <div className="fg-plan-outline-tpl-anchor">
              <button
                type="button"
                className={`fg-plan-outline-head-btn${templatesOpen ? ' is-open' : ''}`}
                data-plan-outline-templates-trigger="true"
                aria-expanded={templatesOpen}
                onClick={() => {
                  setTemplatesOpen((v) => !v);
                  setSaveTplOpen(false);
                }}
              >
                <ShellIcon name="bookmark" />
                <span>模板</span>
                <ShellIcon name="chevronDown" />
              </button>
              {templatesOpen && (
                <div className="fg-plan-outline-tpl-menu" data-plan-outline-templates-menu="true" role="menu">
                  {customTemplates.length > 0 && (
                    <div className="fg-plan-outline-tpl-group">
                      <span className="fg-plan-outline-tpl-group-label">我的模板</span>
                      {customTemplates.map((tpl) => (
                        <div key={tpl.id} className="fg-plan-outline-tpl-row">
                          <button
                            type="button"
                            className="fg-plan-outline-tpl-apply"
                            data-plan-outline-template={tpl.id}
                            onClick={() => applyTemplate(tpl)}
                          >
                            <span className="fg-plan-outline-tpl-name">{tpl.name}</span>
                            <span className="fg-plan-outline-tpl-meta is-num">{tpl.items.length} 章</span>
                          </button>
                          <button
                            type="button"
                            className="fg-plan-outline-tpl-del"
                            aria-label={`删除模板 ${tpl.name}`}
                            onClick={() => handleDeleteTemplate(tpl.id)}
                          >
                            <ShellIcon name="close" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="fg-plan-outline-tpl-group">
                    <span className="fg-plan-outline-tpl-group-label">机构经典模板</span>
                    {PLAN_OUTLINE_STARTER_TEMPLATES.map((tpl) => (
                      <div key={tpl.id} className="fg-plan-outline-tpl-row">
                        <button
                          type="button"
                          className="fg-plan-outline-tpl-apply"
                          data-plan-outline-template={tpl.id}
                          onClick={() => applyTemplate(tpl)}
                        >
                          <span className="fg-plan-outline-tpl-name">{tpl.name}</span>
                          <span className="fg-plan-outline-tpl-meta is-num">{tpl.items.length} 章</span>
                        </button>
                      </div>
                    ))}
                  </div>
                  <div className="fg-plan-outline-tpl-foot">
                    {saveTplOpen ? (
                      <div className="fg-plan-outline-tpl-save-form">
                        <input
                          ref={saveTplInputRef}
                          type="text"
                          className="fg-plan-outline-tpl-input"
                          data-plan-outline-save-template-input="true"
                          placeholder="模板名称（如：新能源个股深度）"
                          value={saveTplName}
                          onChange={(e) => setSaveTplName(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                              e.preventDefault();
                              handleSaveCurrentTemplate();
                            } else if (e.key === 'Escape') {
                              e.preventDefault();
                              setSaveTplOpen(false);
                            }
                          }}
                        />
                        <button
                          type="button"
                          className="fg-plan-outline-editor-btn is-primary"
                          data-plan-outline-save-template-confirm="true"
                          disabled={!saveTplName.trim()}
                          onClick={handleSaveCurrentTemplate}
                        >
                          保存
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="fg-plan-outline-tpl-save-trigger"
                        data-plan-outline-save-template-trigger="true"
                        onClick={() => setSaveTplOpen(true)}
                      >
                        <ShellIcon name="plus" />
                        <span>将当前提纲存为模板</span>
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
          <button
            type="button"
            className="fg-plan-outline-count is-num"
            aria-label="切换全选研究章节"
            data-tooltip={checkedItems.length === items.length ? '点击取消全选' : '点击全选全部章节'}
            onClick={handleToggleAll}
          >
            已选 {checkedItems.length} / {items.length}
          </button>
        </div>
      </div>

      <ul className="fg-plan-outline-list">
        {items.map((item, idx) => {
          const isEditing = editingId === item.id;
          const parts = splitChapterDisplay(item.text);
          const isDragOver = dragOverId === item.id && draggedId !== item.id;
          const editRows = editDraft.includes('\n') || editDraft.length > 48 ? 2 : 1;
          const subtasks = isDeepOrigin ? item.subtasks || [] : [];
          const hasSubtasks = subtasks.length > 0;
          const checkedSubCount = subtasks.filter((s) => s.checked && s.text.trim().length > 0).length;
          const isExpanded = isDeepOrigin && Boolean(expandedChapters[item.id]) && (hasSubtasks || addingSubForId === item.id);
          const subCountLabel =
            checkedSubCount === subtasks.length
              ? `${subtasks.length} 项`
              : `${checkedSubCount}/${subtasks.length} 项`;
          return (
            <li
              key={item.id}
              draggable={!isEditing && editingSubtask?.itemId !== item.id && addingSubForId !== item.id}
              className={`fg-plan-outline-row${item.checked ? '' : ' is-unchecked'}${isEditing ? ' is-editing' : ''}${draggedId === item.id ? ' is-dragging' : ''}${isDragOver ? ' is-drag-over' : ''}`}
              data-plan-outline-row={item.id}
              onDragStart={(e) => {
                if (isEditing || editingSubtask?.itemId === item.id || addingSubForId === item.id) return;
                setDraggedId(item.id);
                e.dataTransfer.effectAllowed = 'move';
                e.dataTransfer.setData('text/plain', item.id);
              }}
              onDragOver={(e) => {
                if (!draggedId || draggedId === item.id) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                if (dragOverId !== item.id) setDragOverId(item.id);
              }}
              onDragLeave={() => {
                if (dragOverId === item.id) setDragOverId(null);
              }}
              onDrop={(e) => {
                e.preventDefault();
                const fromId = draggedId || e.dataTransfer.getData('text/plain');
                reorderById(fromId, item.id);
                setDraggedId(null);
                setDragOverId(null);
              }}
              onDragEnd={() => {
                setDraggedId(null);
                setDragOverId(null);
              }}
            >
              <div className="fg-plan-outline-row-head">
                <label className={`fg-plan-outline-checkbox${item.checked ? ' is-checked' : ''}`}>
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
                  <span className="fg-plan-outline-box" aria-hidden="true">
                    {item.checked ? <ShellIcon name="check" /> : null}
                  </span>
                </label>
                <span className="fg-plan-outline-num is-num" aria-hidden="true">
                  {String(idx + 1).padStart(2, '0')}
                </span>
                {isEditing ? (
                  <div className="fg-plan-outline-editor-wrap">
                    <textarea
                      className="fg-plan-outline-editor"
                      aria-label="编辑研究提纲条目"
                      rows={editRows}
                      autoFocus
                      value={editDraft}
                      onChange={(e) => setEditDraft(e.target.value)}
                      onBlur={() => commitEdit(item.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                          e.preventDefault();
                          commitEdit(item.id);
                        } else if (e.key === 'Escape') {
                          e.preventDefault();
                          cancelEdit();
                        }
                      }}
                    />
                    <div className="fg-plan-outline-editor-bar">
                      <span className="fg-plan-outline-editor-tip">Enter 保存 · Esc 取消</span>
                      <div className="fg-plan-outline-editor-btns">
                        <button
                          type="button"
                          className="fg-plan-outline-editor-btn"
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={() => cancelEdit()}
                        >
                          取消
                        </button>
                        <button
                          type="button"
                          className="fg-plan-outline-editor-btn is-primary"
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={() => commitEdit(item.id)}
                        >
                          保存
                        </button>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="fg-plan-outline-item-main">
                    <button
                      ref={(el) => {
                        rowBtnRefs.current[item.id] = el;
                      }}
                      type="button"
                      className="fg-plan-outline-text"
                      data-plan-outline-edit={item.id}
                      title="点击修改该章节，拖拽可调整顺序"
                      onClick={() => startEdit(item)}
                    >
                      <span className="fg-plan-outline-item-title">{parts.title}</span>
                      {parts.scope && (
                        <>
                          <span className="fg-plan-outline-item-delim">{parts.openDelim}</span>
                          <span className="fg-plan-outline-item-scope">{parts.scope}</span>
                          {parts.closeDelim && (
                            <span className="fg-plan-outline-item-delim">{parts.closeDelim}</span>
                          )}
                        </>
                      )}
                    </button>
                  </div>
                )}
                {!isEditing && (
                  <div className="fg-plan-outline-row-actions">
                    {isDeepOrigin && hasSubtasks && (
                      <button
                        type="button"
                        className={`fg-plan-outline-sub-toggle is-num${isExpanded ? ' is-open' : ''}`}
                        data-plan-outline-subtasks-toggle={item.id}
                        aria-expanded={isExpanded}
                        aria-label={`${isExpanded ? '收起' : '展开'}第 ${idx + 1} 章 ${subtasks.length} 项子任务`}
                        onClick={() => toggleChapterExpanded(item.id)}
                      >
                        <span>{subCountLabel}</span>
                        <ShellIcon name="chevronDown" />
                      </button>
                    )}
                    {items.length > 1 && (
                      <>
                        <button
                          type="button"
                          className="fg-plan-outline-move-btn"
                          data-plan-outline-move-up={item.id}
                          aria-label="上移该章节"
                          data-tooltip="上移"
                          disabled={idx === 0}
                          onClick={() => moveItem(idx, -1)}
                        >
                          <ShellIcon name="chevronUp" />
                        </button>
                        <button
                          type="button"
                          className="fg-plan-outline-move-btn"
                          data-plan-outline-move-down={item.id}
                          aria-label="下移该章节"
                          data-tooltip="下移"
                          disabled={idx === items.length - 1}
                          onClick={() => moveItem(idx, 1)}
                        >
                          <ShellIcon name="chevronDown" />
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      className="fg-plan-outline-edit-btn"
                      data-plan-outline-edit-trigger={item.id}
                      aria-label={`修改章节 ${item.text}`}
                      data-tooltip="修改"
                      onClick={() => startEdit(item)}
                    >
                      <ShellIcon name="pencil" />
                    </button>
                    <button
                      type="button"
                      className="fg-plan-outline-remove"
                      aria-label="移除该提纲项"
                      data-tooltip="移除"
                      onClick={() => {
                        setItems((prev) => prev.filter((x) => x.id !== item.id));
                      }}
                    >
                      <ShellIcon name="close" />
                    </button>
                  </div>
                )}
              </div>
              {isExpanded && (
                <div
                  className="fg-plan-outline-subtasks"
                  data-plan-outline-subtasks={item.id}
                  role="group"
                  aria-label={`第 ${idx + 1} 章二级子任务`}
                >
                  {subtasks.map((sub, sIdx) => {
                    const isSubEditing =
                      editingSubtask?.itemId === item.id && editingSubtask?.subId === sub.id;
                    return (
                      <div
                        key={sub.id}
                        className={`fg-plan-subtask-row${sub.checked ? '' : ' is-unchecked'}${isSubEditing ? ' is-editing' : ''}`}
                        data-plan-subtask-row={sub.id}
                      >
                        <label
                          className={`fg-plan-outline-checkbox is-sub${sub.checked ? ' is-checked' : ''}`}
                        >
                          <input
                            type="checkbox"
                            className="fg-plan-outline-check"
                            data-plan-subtask-check={sub.id}
                            aria-label={`勾选子任务 ${idx + 1}.${sIdx + 1} ${sub.text}`}
                            checked={sub.checked}
                            onChange={(e) => handleToggleSubtask(item.id, sub.id, e.target.checked)}
                          />
                          <span className="fg-plan-outline-box" aria-hidden="true">
                            {sub.checked ? <ShellIcon name="check" /> : null}
                          </span>
                        </label>
                        <span className="fg-plan-subtask-num is-num" aria-hidden="true">
                          {idx + 1}.{sIdx + 1}
                        </span>
                        {isSubEditing ? (
                          <input
                            type="text"
                            className="fg-plan-subtask-input"
                            data-plan-subtask-input={sub.id}
                            aria-label={`编辑子任务 ${idx + 1}.${sIdx + 1}`}
                            autoFocus
                            value={subEditDraft}
                            onChange={(e) => setSubEditDraft(e.target.value)}
                            onBlur={() => commitSubtaskEdit(item.id, sub.id)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                                e.preventDefault();
                                commitSubtaskEdit(item.id, sub.id);
                              } else if (e.key === 'Escape') {
                                e.preventDefault();
                                cancelSubtaskEdit();
                              }
                            }}
                          />
                        ) : (
                          <button
                            type="button"
                            className="fg-plan-subtask-text"
                            data-plan-subtask-edit={sub.id}
                            title="点击修改该子任务"
                            onClick={() => startSubtaskEdit(item.id, sub)}
                          >
                            {sub.text}
                          </button>
                        )}
                        {!isSubEditing && (
                          <button
                            type="button"
                            className="fg-plan-subtask-remove"
                            data-plan-subtask-remove={sub.id}
                            aria-label={`移除子任务 ${idx + 1}.${sIdx + 1}`}
                            data-tooltip="移除"
                            onClick={() => handleRemoveSubtask(item.id, sub.id)}
                          >
                            <ShellIcon name="close" />
                          </button>
                        )}
                      </div>
                    );
                  })}
                  {addingSubForId === item.id ? (
                    <div className="fg-plan-subtask-add">
                      <input
                        ref={addSubInputRef}
                        type="text"
                        className="fg-plan-subtask-add-input"
                        data-plan-subtask-add-input={item.id}
                        aria-label={`新增第 ${idx + 1} 章子任务`}
                        placeholder="输入二级子任务，按 Enter 确认…"
                        value={newSubText}
                        onChange={(e) => setNewSubText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                            e.preventDefault();
                            handleAddSubtask(item.id);
                          } else if (e.key === 'Escape') {
                            e.preventDefault();
                            closeAddSubtask();
                          }
                        }}
                      />
                      <button
                        type="button"
                        className="fg-plan-outline-editor-btn is-primary"
                        data-plan-subtask-add-confirm={item.id}
                        disabled={!newSubText.trim()}
                        onClick={() => handleAddSubtask(item.id)}
                      >
                        添加
                      </button>
                      <button
                        type="button"
                        className="fg-plan-outline-editor-btn"
                        onClick={closeAddSubtask}
                      >
                        取消
                      </button>
                    </div>
                  ) : (
                    subtasks.length < 12 && (
                      <button
                        type="button"
                        className="fg-plan-subtask-add-trigger"
                        data-plan-subtask-add-trigger={item.id}
                        onClick={() => {
                          setAddingSubForId(item.id);
                          setNewSubText('');
                        }}
                      >
                        <ShellIcon name="plus" />
                        <span>添加子任务</span>
                      </button>
                    )
                  )}
                </div>
              )}
            </li>
          );
        })}

        <li className="fg-plan-outline-add-row">
          {addingOpen ? (
            <div className="fg-plan-outline-add">
              <input
                ref={addInputRef}
                type="text"
                className="fg-plan-outline-add-input"
                aria-label="新增研究章节"
                placeholder="输入新增章节标题（可用括号附研究范围），按 Enter 确认…"
                value={newItemText}
                onChange={(e) => setNewItemText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    handleAdd();
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    closeAdd();
                  }
                }}
              />
              <button
                type="button"
                className="fg-plan-outline-editor-btn is-primary"
                onClick={handleAdd}
                disabled={!newItemText.trim()}
              >
                添加
              </button>
              <button type="button" className="fg-plan-outline-editor-btn" onClick={closeAdd}>
                取消
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="fg-plan-outline-add-trigger"
              data-plan-outline-add-trigger="true"
              onClick={() => setAddingOpen(true)}
            >
              <ShellIcon name="plus" />
              <span>添加章节</span>
            </button>
          )}
        </li>
      </ul>

      {parsed.questions.length > 0 && (
        <div
          className="fg-plan-outline-questions"
          data-plan-outline-questions="true"
          data-open={questionsOpen ? 'true' : 'false'}
        >
          <button
            type="button"
            className={`fg-plan-outline-questions-toggle${questionsOpen ? ' is-open' : ''}${answeredQuestionCount > 0 ? ' has-answers' : ''}`}
            data-plan-outline-questions-toggle="true"
            aria-expanded={questionsOpen}
            onClick={() => setQuestionsOpen((v) => !v)}
          >
            <span className="fg-plan-outline-questions-label">
              {answeredQuestionCount > 0
                ? `可选口径补充 · 已答 ${answeredQuestionCount} / ${parsed.questions.length} 项`
                : `可选口径补充 · ${parsed.questions.length} 项（不填将按默认执行）`}
            </span>
            <ShellIcon name="chevronDown" />
          </button>
          {questionsOpen && (
            <div className="fg-plan-q-stepper" data-plan-outline-stepper="true">
              <div className="fg-plan-q-stepper-head">
                <div className="fg-plan-q-tabs" role="tablist" aria-label="待确认问题列表">
                  {parsed.questions.map((q, qIdx) => {
                    const isAns = Boolean((questionAnswers[qIdx] || '').trim());
                    const isCur = qIdx === safeQuestionIdx;
                    return (
                      <button
                        key={qIdx}
                        type="button"
                        role="tab"
                        className={`fg-plan-q-tab${isCur ? ' is-active' : ''}${isAns ? ' is-answered' : ''}`}
                        data-plan-outline-question={qIdx + 1}
                        data-answered={isAns ? 'true' : undefined}
                        aria-selected={isCur}
                        aria-label={`问题 ${qIdx + 1}：${q}`}
                        onClick={() => setActiveQuestionIdx(qIdx)}
                      >
                        {isAns && <ShellIcon name="check" />}
                        <span className="is-num">Q{qIdx + 1}</span>
                      </button>
                    );
                  })}
                </div>
                <div className="fg-plan-q-nav">
                  <span className="fg-plan-q-progress is-num">
                    {safeQuestionIdx + 1} / {parsed.questions.length}
                  </span>
                  <button
                    type="button"
                    className="fg-plan-q-nav-btn"
                    data-plan-outline-question-prev="true"
                    aria-label="上一题"
                    disabled={safeQuestionIdx === 0}
                    onClick={() => handleQuestionStep(-1)}
                  >
                    <ShellIcon name="chevronLeft" />
                  </button>
                  <button
                    type="button"
                    className="fg-plan-q-nav-btn"
                    data-plan-outline-question-next-arrow="true"
                    aria-label="下一题"
                    disabled={isLastQuestion}
                    onClick={() => handleQuestionStep(1)}
                  >
                    <ShellIcon name="chevronRight" />
                  </button>
                </div>
              </div>

              <div
                className="fg-plan-q-prompt"
                data-plan-outline-question-prompt={safeQuestionIdx + 1}
              >
                {currentQuestion}
              </div>

              <div className="fg-plan-q-input-wrap">
                <textarea
                  ref={questionInputRef}
                  className="fg-plan-q-input"
                  data-plan-outline-question-input={safeQuestionIdx + 1}
                  aria-label={`回答问题 ${safeQuestionIdx + 1}`}
                  rows={
                    currentQuestionAnswer.includes('\n') || currentQuestionAnswer.length > 48
                      ? 2
                      : 1
                  }
                  placeholder={
                    isLastQuestion
                      ? '输入你的口径，按 Enter 完成（留空按默认）…'
                      : '输入你的口径，按 Enter 下一题（留空按默认）…'
                  }
                  value={currentQuestionAnswer}
                  onChange={(e) => handleQuestionAnswerChange(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.nativeEvent.isComposing) return;
                    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                      e.preventDefault();
                      void handleRun();
                    } else if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      handleQuestionAdvance();
                    } else if (e.key === 'Escape') {
                      e.preventDefault();
                      setQuestionsOpen(false);
                    }
                  }}
                />
              </div>

              <div className="fg-plan-q-stepper-foot">
                <span className="fg-plan-q-hint">
                  {isLastQuestion
                    ? 'Enter 完成 · Shift+Enter 换行'
                    : 'Enter 下一题 · Shift+Enter 换行'}
                </span>
                <div className="fg-plan-q-actions">
                  {currentQuestionAnswer.trim().length > 0 && (
                    <button
                      type="button"
                      className="fg-plan-q-action-btn"
                      data-plan-outline-question-clear="true"
                      onClick={() => handleQuestionAnswerChange('')}
                    >
                      清空
                    </button>
                  )}
                  <button
                    type="button"
                    className="fg-plan-q-action-btn"
                    data-plan-outline-question-skip="true"
                    onClick={handleQuestionSkip}
                  >
                    跳过
                  </button>
                  <button
                    type="button"
                    className="fg-plan-q-action-btn is-next"
                    data-plan-outline-question-next="true"
                    onClick={handleQuestionAdvance}
                  >
                    <span>{isLastQuestion ? '完成' : '下一题'}</span>
                    {!isLastQuestion && <ShellIcon name="arrowRight" />}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      <div className="fg-plan-outline-bottom">
        <div className="fg-plan-outline-note-wrap">
          <textarea
            ref={noteInputRef}
            className="fg-plan-outline-note"
            data-plan-outline-note="true"
            aria-label="补充要求与确认说明"
            rows={noteRows}
            placeholder={notePlaceholder}
            value={supplementNote}
            onChange={(e) => setSupplementNote(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault();
                handleRun();
              }
            }}
          />
        </div>

        <div className="fg-plan-outline-foot">
          {isDeepOrigin && (
            <div className="fg-plan-outline-foot-left">
              <div className="fg-plan-outline-mode-seg" role="group" aria-label="执行方式">
                <input
                  type="checkbox"
                  role="switch"
                  tabIndex={-1}
                  aria-hidden="true"
                  aria-label="深度研究"
                  className="fg-plan-outline-mode-native"
                  checked={useDeep}
                  onChange={(e) => setUseDeep(e.target.checked)}
                />
                <button
                  type="button"
                  className={`fg-plan-outline-mode-opt${!useDeep ? ' is-active' : ''}`}
                  aria-pressed={!useDeep}
                  onClick={() => setUseDeep(false)}
                >
                  单轮执行
                </button>
                <button
                  type="button"
                  className={`fg-plan-outline-mode-opt${useDeep ? ' is-active' : ''}`}
                  aria-pressed={useDeep}
                  onClick={() => setUseDeep(true)}
                >
                  深度并行
                </button>
              </div>
            </div>
          )}
          <div className="fg-plan-outline-foot-right">
            {onReviseOutline && (
              <button
                type="button"
                className="fg-plan-outline-revise"
                data-plan-outline-revise="true"
                data-tooltip={!canRevise ? '先修改章节或在上方填写补充要求' : undefined}
                disabled={busy || submitting || checkedItems.length === 0 || !canRevise}
                onClick={() => {
                  void handleRevise();
                }}
              >
                <ShellIcon name="refresh" />
                <span>再改一版</span>
              </button>
            )}
            <Button
              size="sm"
              variant="primary"
              className="fg-plan-outline-run"
              data-plan-outline-run="true"
              disabled={busy || submitting || checkedItems.length === 0}
              onClick={() => {
                void handleRun();
              }}
            >
              <span>{primaryCtaLabel}</span>
              <kbd className="fg-plan-outline-run-kbd" aria-hidden="true">⌘↵</kbd>
              <ShellIcon name="arrowRight" />
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}
