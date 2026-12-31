import { sanitizeHref } from '../workspace-utils';
import type { NewsCenterDigestItem, NewsCenterEvent } from './newsTypes';

export const INSTITUTE_BUCKET_MAP: Record<string, string> = {
  央行与利率: '宏观',
  '宏观·数据': '宏观',
  '政策·监管': '地缘政策',
  地缘政治: '地缘政策',
  A股: '策略市场',
  港股: '策略市场',
  美股: '策略市场',
  欧日及全球: '策略市场',
  '债券·信用': '策略市场',
  汇率: '策略市场',
  '基金·ETF': '策略市场',
  资金流向: '策略市场',
  '公司·财报': '策略市场',
  '公司·公告': '策略市场',
  'IPO·融资': '策略市场',
  '策略·观点': '策略市场',
  '科技·AI': '大科技',
  半导体: '大科技',
  新能源: '制造新能源',
  '军工·航天': '制造新能源',
  医药: '医药',
  大宗商品: '能源基建',
  '周期·资源': '能源基建',
  消费: '大消费',
  金融业: '金融地产',
  地产: '金融地产',
  海外: '海外',
};

export function formatMD(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '--';
  return new Date(ts).toLocaleDateString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    timeZone: 'Asia/Shanghai',
  });
}

export function dayKey(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '';
  return new Date(ts).toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' });
}

export function shortAssetCode(symbol: string): string {
  const up = String(symbol || '').trim().toUpperCase();
  if (!up) return '';
  return up.split('.')[0] || up;
}

export function isPortfolioHit(ev: NewsCenterEvent): boolean {
  return (ev.matched_holdings?.length || 0) > 0 || (ev.matched_watchlist?.length || 0) > 0;
}

export function isOverseasEnglishEvent(ev: NewsCenterEvent): boolean {
  if (ev.titleEn && ev.titleEn.trim().length > 0) return true;
  const sample = `${ev.title || ''} ${ev.text || ''}`;
  const latin = (sample.match(/[A-Za-z]/g) || []).length;
  const cjk = (sample.match(/[\u4e00-\u9fff]/g) || []).length;
  return latin >= 16 && latin > cjk * 3;
}

export function isRedundantExcerpt(title: string, text: string): boolean {
  const cleanBody = (text || '').trim();
  if (!cleanBody) return true;
  const norm = (s: string) =>
    s
      .replace(/^【[^】]{1,80}】\s*/, '')
      .replace(/[\s【】[\]「」『』""''，。！？、：；,.!?:;—\-·()（）]/g, '')
      .toLowerCase();
  const nt = norm(title || '');
  const nb = norm(cleanBody);
  if (!nb) return true;
  if (nt && (nb === nt || (nt.length >= 12 && nb.startsWith(nt) && nb.length - nt.length <= 4))) {
    return true;
  }
  return false;
}

export function buildFinGPTNewsPrompt(ev: NewsCenterEvent, formattedTime: string): string {
  const holdings = (ev.matched_holdings || []).map((h) => `${h.name}(${h.symbol})`);
  const watchlist = (ev.matched_watchlist || []).map((w) => `${w.name}(${w.symbol})`);
  const themes = (ev.matched_logic_themes || []).map((t) => t.name);
  const meta = [
    ev.sources.length ? `来源：${ev.sources.join('、')}` : ev.src ? `来源：${ev.src}` : '',
    ev.ts ? `时间：${formattedTime}` : '',
    ev.cats.length ? `分类：${ev.cats.slice(0, 3).join(' / ')}` : '',
  ]
    .filter(Boolean)
    .join(' | ');
  const parts = [
    '请基于最新市场与基本面证据，对以下实时资讯做买方投研解读（核心增量事实、影响传导链、受益与承压方向、证伪点与后续跟踪指标）：',
    `标题：${ev.title}`,
  ];
  if (ev.titleEn && ev.titleEn !== ev.title) parts.push(`英文原题：${ev.titleEn}`);
  if (ev.text && ev.text !== ev.title) parts.push(`正文摘要：${ev.text}`);
  if (holdings.length) parts.push(`命中当前持仓：${holdings.join('、')}`);
  if (watchlist.length) parts.push(`命中自选股：${watchlist.join('、')}`);
  if (!holdings.length && !watchlist.length && ev.matched_assets?.length) {
    parts.push(`关联标的：${ev.matched_assets.join('、')}`);
  }
  if (themes.length) parts.push(`关联 Logic OS 主线：${themes.join('、')}`);
  if (meta) parts.push(meta);
  const url = sanitizeHref(ev.url);
  if (url) parts.push(`原文链接：${url}`);
  return parts.join('\n');
}

export function buildRelatedResearchHref(ev: NewsCenterEvent, primarySymbol?: string): string {
  const keyword =
    ev.matched_holdings?.[0]?.name ||
    ev.matched_watchlist?.[0]?.name ||
    primarySymbol ||
    ev.matched_logic_themes?.[0]?.name ||
    ev.cat ||
    '';
  if (!keyword) return '#/intel/search?kind=research';
  return `#/intel/search?kind=research&q=${encodeURIComponent(keyword)}`;
}

export function digestItemToFallbackEvent(item: NewsCenterDigestItem): NewsCenterEvent {
  return {
    id: item.id,
    ts: item.ts,
    first: item.ts,
    title: item.title,
    text: '',
    url: item.url,
    src: item.sources[0] || '',
    cats: [],
    cat: '今日要闻',
    score: 10,
    important: true,
    flag: 2,
    notes: [],
    sources: item.sources,
    n: item.sources.length,
    heat: item.sources.length,
    rising: false,
    isNew: false,
    reports: [],
  };
}

export type NewsFeedVirtualRow =
  | { kind: 'divider'; key: string; label: string }
  | { kind: 'event'; key: string; event: NewsCenterEvent };

export function flattenNewsGroupsForVirtualList(
  groupedByDay: ReadonlyArray<[string, NewsCenterEvent[]]>,
  todayStr: string,
): NewsFeedVirtualRow[] {
  const rows: NewsFeedVirtualRow[] = [];
  groupedByDay.forEach(([day, list], gIdx) => {
    if (gIdx > 0 || day !== todayStr) {
      const prefix = day === todayStr ? '今天' : formatMD(Date.parse(`${day}T12:00:00+08:00`));
      rows.push({ kind: 'divider', key: `day-${day}`, label: `${prefix} · ${day}` });
    }
    for (const ev of list) {
      rows.push({ kind: 'event', key: ev.id, event: ev });
    }
  });
  return rows;
}
