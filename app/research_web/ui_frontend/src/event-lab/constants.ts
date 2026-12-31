import type { Tone } from '../components';
import type { EventLabViewKind, WorkspaceNoticeTone } from '../workspace-types';

export const DEFAULT_VIEWS: Array<{ id: EventLabViewKind; label: string; href: string; active?: boolean }> = [
  { id: 'timeline', label: '事件时间线', href: '#/intel/timeline' },
  { id: 'studies', label: '事件与日历研究', href: '#/simulation/events' },
  { id: 'scores', label: '六维评分', href: '#/simulation/scores' },
];

export const MARKETS: Record<string, string> = {
  CN: 'A股',
  US: '美股',
  HK: '港股',
};

export const FAMILY_LABELS: Record<string, string> = {
  holiday: '节假日',
  weekday: '星期效应',
  month_end: '月末',
  month_start: '月初',
  quarter_end: '季末',
  quarter_start: '季初',
  year_end: '年末',
  year_start: '年初',
  macro: '宏观',
  policy: '政策',
  geopolitics: '地缘冲突',
  war: '战争',
  sports: '赛事',
  disaster: '灾害',
  unexpected: '突发事件',
  other: '其他重大事件',
};

export const STATUS_LABELS: Record<string, string> = {
  candidate: '待确认',
  confirmed: '已确认',
  rejected: '已拒绝',
  announced: '已公布日程',
  scheduled: '已公布日程',
  occurred: '已发生',
  ongoing: '持续中',
  postponed: '已延期',
  cancelled: '已取消',
  scenario: '风险情景',
  DATA_INELIGIBLE: '数据不具备资格',
  INSUFFICIENT_SAMPLE: '样本不足',
  VALIDATION_FAILED: '验证未通过',
  VALIDATED: '冻结版本验证通过',
};

export const EVENT_CATEGORIES: Record<string, string> = {
  macro: '宏观',
  policy: '政策',
  geopolitics: '地缘冲突',
  war: '战争',
  sports: '赛事',
  disaster: '灾害',
  unexpected: '突发事件',
  calendar: '日历效应',
  other: '其他',
};

export const EVENT_LIFECYCLES: Record<string, string> = {
  announced: '已公布日程',
  occurred: '已发生',
  ongoing: '持续中',
  postponed: '已延期',
  cancelled: '已取消',
  scenario: '风险情景',
};

export const EVENT_PRECISIONS: Record<string, string> = {
  month: '月份',
  day: '日期',
  minute: '含时区的时刻',
  interval: '日期区间',
  unknown: '时间精度待核实',
};

export function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

export function admissionTone(status?: string): Tone {
  if (status === 'confirmed' || status === 'VALIDATED') return 'success';
  if (status === 'rejected' || status === 'VALIDATION_FAILED' || status === 'DATA_INELIGIBLE') {
    return 'danger';
  }
  if (status === 'INSUFFICIENT_SAMPLE') return 'warning';
  return 'neutral';
}

export function formatRuleLabel(rule: string): string {
  if (rule === 'holiday_episode') return '完整休市段';
  if (rule === 'reopening_gap') return '复市跳空';
  if (rule === 'event_during') return '事件期间';
  const weekday = /^weekday_(\d)_(\d+)$/.exec(rule);
  if (weekday) return `星期${'一二三四五'[Number(weekday[1])] || ''} · ${weekday[2]}交易日窗口`;
  const match = /^(holiday|event|month|quarter|year)_(pre|post|start|end)_(\d+)$/.exec(rule);
  if (!match) return rule;
  const prefixMap: Record<string, string> = {
    holiday: '节假日',
    event: '事件',
    month: '月',
    quarter: '季',
    year: '年',
  };
  const dirMap: Record<string, string> = {
    pre: '前',
    post: '后',
    start: '初',
    end: '末',
  };
  return `${prefixMap[match[1]] || match[1]}${dirMap[match[2]] || match[2]}${match[3]}交易日窗口`;
}

export function formatPercent(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${(100 * value).toFixed(2)}%` : '待验证';
}

export function calendarBasisText(basis?: string): string {
  const map: Record<string, string> = {
    verified_sessions: '已核验的交易时段',
    observed_price_dates_only: '仅已有行情日期，完整交易日历待核验',
    provider_declared_days_standard_hours_unverified: '已登记来源日期，特殊时段与历史公告待核验',
  };
  return (basis && map[basis]) || '按资料来源合同计算';
}
