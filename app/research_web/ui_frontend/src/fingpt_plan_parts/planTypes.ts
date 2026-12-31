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

export interface ParsedPlanOutline {
  items: EditablePlanItem[];
  questions: string[];
}

export interface ChapterDisplayParts {
  title: string;
  openDelim: string;
  scope: string;
  closeDelim: string;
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

export function loadSavedPlanTemplates(): PlanOutlineTemplate[] {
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

export function saveCustomPlanTemplates(templates: PlanOutlineTemplate[]): void {
  try {
    globalThis.localStorage?.setItem(PLAN_TEMPLATES_STORAGE_KEY, JSON.stringify(templates.slice(0, 20)));
  } catch {
    // Ignore storage quota or sandbox restrictions
  }
}
