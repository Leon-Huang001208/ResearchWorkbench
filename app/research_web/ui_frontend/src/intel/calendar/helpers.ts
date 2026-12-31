import type { CalendarFeedItem, CalendarFeedPayload, CalendarTabId } from './types';

export function shiftIsoDate(isoDate: string, deltaDays: number): string {
  const parsed = Date.parse(`${isoDate}T00:00:00Z`);
  if (Number.isNaN(parsed)) return isoDate;
  const next = new Date(parsed + deltaDays * 86400 * 1000);
  return next.toISOString().slice(0, 10);
}

export function shiftIsoMonth(isoDate: string, deltaMonths: number): string {
  const parts = isoDate.split('-').map((n) => Number(n));
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return isoDate;
  const d = new Date(Date.UTC(parts[0], parts[1] - 1 + deltaMonths, 1));
  return d.toISOString().slice(0, 10);
}

export function buildCalendarFinGPTPrompt(item: CalendarFeedItem): string {
  const nums = [
    item.previous ? `前值 ${item.previous}` : '',
    item.forecast ? `预期 ${item.forecast}` : '',
    item.actual ? `公布值 ${item.actual}` : '',
  ]
    .filter(Boolean)
    .join(' / ');
  const symbol = item.stock_code || item.logic_entity_symbol || '';
  return [
    `请针对以下财经/公司日程事件开展事件研究预演（T-5 ~ T+20）：`,
    `事件名称：${item.title}`,
    `发生时间：${item.date}${item.end_date ? ` 至 ${item.end_date}` : ''} ${item.time_label}`,
    `地区与类别：${item.region_label} · ${item.sub_category || item.category_label}（重要度：${item.importance}）`,
    item.is_holding ? `组合属性：当前策略持仓股（防踩雷高优先级）` : '',
    item.is_logic_node && item.logic_theme_name ? `Logic OS 验证主线：${item.logic_theme_name}` : '',
    nums ? `关键数值口径：${nums}` : '',
    symbol ? `关联标的：${item.stock_name ? `${item.stock_name} ` : ''}${symbol}` : '',
    item.summary ? `事件摘要：${item.summary}` : '',
    `来源：${item.source}`,
    ``,
    `请按机构买方事件研究框架输出：`,
    `1. 本次事件的核心预期差与情景推演（超预期 / 符合预期 / 不及预期）`,
    `2. 历史同类事件在 T-5 ~ T+20 窗口期对核心资产（权益/利率/汇率/对应标的）的典型传导路径`,
    `3. 事件前后最需要盯盘验证的 2~3 个领先信号与仓位风控建议`,
  ]
    .filter(Boolean)
    .join('\n');
}

export function buildCalendarLogicIntakeText(item: CalendarFeedItem): string {
  const nums = [
    item.previous ? `前值 ${item.previous}` : '',
    item.forecast ? `预期 ${item.forecast}` : '',
    item.actual ? `公布值 ${item.actual}` : '',
  ]
    .filter(Boolean)
    .join(' / ');
  const symbol = item.stock_code || item.logic_entity_symbol || '';
  return [
    `日程事件：${item.title}`,
    `时间：${item.date}${item.end_date ? ` 至 ${item.end_date}` : ''} ${item.time_label}`,
    `地区与类别：${item.region_label} · ${item.sub_category || item.category_label}`,
    symbol ? `关联标的：${item.stock_name ? `${item.stock_name} ` : ''}${symbol}` : '',
    nums ? `数值口径：${nums}` : '',
    item.summary ? `摘要：${item.summary}` : '',
    `来源：${item.source}`,
  ]
    .filter(Boolean)
    .join('\n');
}

export function buildCalendarRelatedQuery(item: CalendarFeedItem): string {
  const candidate =
    String(item.stock_name || '').trim() ||
    String(item.logic_theme_name || '').trim() ||
    String(item.title || '').trim();
  return candidate.slice(0, 48);
}

export function buildCalendarResearchHref(item: CalendarFeedItem): string {
  const params = new URLSearchParams();
  const q = buildCalendarRelatedQuery(item);
  if (q) params.set('q', q);
  const symbol = String(item.stock_code || item.logic_entity_symbol || '').trim();
  if (symbol) params.set('asset', symbol);
  return `#/intel/search?${params.toString()}`;
}

export function formatTrendNumber(val: number | null | undefined, unit?: string): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  const abs = Math.abs(val);
  const formatted = abs >= 1000 ? val.toFixed(0) : abs >= 100 ? val.toFixed(1) : val.toFixed(2);
  const clean = formatted.replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
  if (!unit) return clean;
  return unit === '%' ? `${clean}%` : `${clean} ${unit}`;
}

export function formatTrendDelta(delta: number | null | undefined, unit?: string): { text: string; cls: string } | null {
  if (typeof delta !== 'number' || !Number.isFinite(delta)) return null;
  if (Math.abs(delta) < 1e-9) return { text: '持平', cls: '' };
  const sign = delta > 0 ? '+' : '';
  const abs = Math.abs(delta);
  const num = abs >= 100 ? delta.toFixed(1) : delta.toFixed(2);
  const clean = num.replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
  const suffix = unit === '%' ? 'pp' : unit ? ` ${unit}` : '';
  return {
    text: `${sign}${clean}${suffix}`,
    cls: delta > 0 ? 'is-up' : 'is-down',
  };
}

export function formatShortPeriodDate(iso: string): string {
  const s = String(iso || '').trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return `${s.slice(2, 4)}/${s.slice(5, 7)}`;
  return s.slice(0, 7);
}

export function formatFlashTimestamp(ts?: number): string {
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return '--';
  const ms = ts > 1e12 ? ts : ts * 1000;
  try {
    const d = new Date(ms);
    const parts = new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(d);
    const pick = (t: string) => parts.find((p) => p.type === t)?.value || '00';
    return `${pick('month')}-${pick('day')} ${pick('hour')}:${pick('minute')}`;
  } catch {
    return '--';
  }
}

export function itemPriorityRank(item: CalendarFeedItem): number {
  if (item.is_holding) return 0;
  if (item.is_logic_node) return 1;
  if (item.is_watchlist) return 2;
  if (item.importance === 'high') return 3;
  return 4;
}

export const CAL_TABS: Array<{ id: CalendarTabId; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'macro', label: '宏观' },
  { id: 'company', label: '公司' },
  { id: 'events', label: '活动' },
  { id: 'holidays', label: '休市' },
];

export const CAL_SUB_FILTERS: Record<string, Array<{ value: string; label: string }>> = {
  macro: [
    { value: 'all', label: '全部' },
    { value: '央行与流动性', label: '央行与流动性' },
    { value: '宏观数据', label: '宏观数据' },
    { value: 'CN', label: '中国' },
    { value: 'US', label: '美国' },
    { value: 'EU', label: '欧元区' },
    { value: 'JP', label: '日本' },
    { value: 'GB', label: '英国' },
  ],
  company: [
    { value: 'all', label: '全部' },
    { value: '财报', label: '财报与预告' },
    { value: '新股', label: '新股' },
    { value: '交易提醒', label: '分红/解禁' },
  ],
  events: [
    { value: 'all', label: '全部' },
    { value: '交易机制', label: '交易机制' },
    { value: '逻辑验证', label: '逻辑节点' },
    { value: '指数调样', label: '指数调样' },
    { value: '政策会议', label: '政策会议' },
    { value: '产业大会', label: '产业大会' },
    { value: '赛事活动', label: '赛事活动' },
  ],
  holidays: [
    { value: 'all', label: '全部' },
    { value: '南向休市', label: '南向休市' },
    { value: 'CN', label: '中国' },
    { value: 'HK', label: '香港' },
    { value: 'US', label: '美国' },
  ],
};

export const NOTABLE_SUB_CATEGORIES = new Set(['交易机制', '央行与流动性', '南向休市', '指数调样']);

export function buildCalendarSourcePool(
  feed: CalendarFeedPayload | null,
  activeTab: CalendarTabId,
  selectedDay: string | null,
): CalendarFeedItem[] {
  if (activeTab === 'holidays' && !selectedDay && (feed?.upcoming_holidays?.length || 0) > 0) {
    const merged = new Map<string, CalendarFeedItem>();
    for (const it of feed?.items || []) {
      if (it.category === 'holidays' || it.category === 'exchange') merged.set(it.id, it);
    }
    for (const it of feed?.upcoming_holidays || []) {
      if (!merged.has(it.id)) merged.set(it.id, it);
    }
    return [...merged.values()].sort((a, b) => a.date.localeCompare(b.date));
  }
  return feed?.items || [];
}

export function filterCalendarItems(opts: {
  sourcePool: CalendarFeedItem[];
  selectedDay: string | null;
  activeTab: CalendarTabId;
  subFilter: string;
  unreleasedOnly: boolean;
  highOnly: boolean;
  watchlistOnly: boolean;
  keyword: string;
  isBookmarked: (item: CalendarFeedItem) => boolean;
}): CalendarFeedItem[] {
  const {
    sourcePool,
    selectedDay,
    activeTab,
    subFilter,
    unreleasedOnly,
    highOnly,
    watchlistOnly,
    keyword,
    isBookmarked,
  } = opts;
  const kw = keyword.trim().toLowerCase();
  return sourcePool.filter((item) => {
    const normCat = item.category === 'exchange' ? 'holidays' : item.category;
    if (selectedDay && item.date !== selectedDay) return false;
    if (activeTab !== 'all' && normCat !== activeTab) return false;
    if (subFilter !== 'all') {
      if (activeTab === 'macro') {
        if (subFilter === '央行与流动性' || subFilter === '宏观数据') {
          if ((item.sub_category || '') !== subFilter) return false;
        } else if (item.region !== subFilter) {
          return false;
        }
      } else if (activeTab === 'holidays') {
        if (subFilter === '南向休市') {
          const isSouthbound =
            item.sub_category === '南向休市' ||
            item.holiday_badge === '南向休' ||
            item.kind_badge === '南向休';
          if (!isSouthbound) return false;
        } else if (item.region !== subFilter) {
          return false;
        }
      } else if (activeTab === 'events') {
        if (subFilter === '逻辑验证') {
          if (!item.is_logic_node && item.sub_category !== '逻辑验证') return false;
        } else if ((item.sub_category || '') !== subFilter) {
          return false;
        }
      } else if ((item.sub_category || '') !== subFilter) {
        return false;
      }
    }
    if (unreleasedOnly && activeTab === 'macro' && Boolean(item.actual)) return false;
    if (highOnly && item.importance !== 'high') return false;
    if (watchlistOnly && !item.is_holding && !item.is_watchlist && !isBookmarked(item)) return false;
    if (kw) {
      const hay = `${item.title} ${item.region_label} ${item.category_label} ${item.sub_category || ''} ${item.kind_badge || ''} ${item.stock_code} ${item.stock_name} ${item.logic_theme_name || ''} ${item.logic_entity_symbol || ''} ${item.sector_tag || ''} ${item.source} ${item.summary}`.toLowerCase();
      if (!hay.includes(kw)) return false;
    }
    return true;
  });
}

export function groupCalendarItemsByDate(filteredItems: CalendarFeedItem[]): Array<[string, CalendarFeedItem[]]> {
  const map = new Map<string, CalendarFeedItem[]>();
  for (const item of filteredItems) {
    const list = map.get(item.date) || [];
    list.push(item);
    map.set(item.date, list);
  }
  return [...map.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([dateIso, items]) => {
      const sorted = [...items].sort((a, b) => itemPriorityRank(a) - itemPriorityRank(b));
      return [dateIso, sorted] as [string, CalendarFeedItem[]];
    });
}

export function sortCountdownItems(items: CalendarFeedItem[] | undefined): CalendarFeedItem[] {
  const raw = items || [];
  return [...raw].sort((a, b) => {
    const holdDiff = (b.is_holding ? 1 : 0) - (a.is_holding ? 1 : 0);
    if (holdDiff !== 0) return holdDiff;
    return 0;
  });
}
