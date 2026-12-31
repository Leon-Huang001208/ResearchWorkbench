import { sanitizeHref } from '../../workspace-utils';
import type {
  NewsCenterLogicTheme,
  NewsCenterMatchedAsset,
} from '../../AlphaDeskNewsCenter';
import type {
  AihotCardItem,
  AihotLeadModel,
  AihotSectionGroup,
  HotTopicLookup,
  LogicThemeRecord,
  RemoteAihotDigest,
  RemoteAihotSummary,
  RemoteAihotTopic,
} from './aihot-types';

export const BARE_URL_RE = /^https?:\/\/\S+$/i;
const INLINE_URL_RE = /https?:\/\/\S+/gi;
const AIHOT_THEME_STOPWORDS = new Set([
  '中国',
  '市场',
  '全球',
  '行业',
  '公司',
  '问题',
  '发展',
  '经济',
  '科技',
  '研究',
  '策略',
  '动态',
  '热点',
  '机会',
  '风险',
  '新闻',
  '资讯',
  '模型',
  '系统',
  '技术',
  '产业',
  '周期',
  '宏观',
  '政策',
  '数据',
  '企业',
  '产品',
  '服务',
  '平台',
  '应用',
  '更新',
  '发布',
]);

export function extractSocialHandle(raw?: string | null): string {
  const s = String(raw || '').trim();
  if (!s) return '';
  const atMatch = s.match(/@([A-Za-z0-9_]{2,30})/);
  if (atMatch) return atMatch[1].toLowerCase();
  const xMatch = s.match(/https?:\/\/(?:www\.)?(?:x\.com|twitter\.com)\/([A-Za-z0-9_]{2,30})/i);
  if (xMatch) return xMatch[1].toLowerCase();
  return '';
}

export function formatAihotSource(raw?: string | null): { display: string; tooltip?: string } {
  const original = String(raw || '').trim();
  if (!original) return { display: 'AIHOT' };
  const normalizedPrefix = original.replace(/^X[：:]\s*/i, 'X · ').trim();
  // Strip redundant (@handle) when a human display name already precedes it (e.g. "X · Arena (@arena)" -> "X · Arena")
  const stripped = normalizedPrefix.replace(/\s*[（(]@[A-Za-z0-9_]{2,30}[）)]\s*$/g, '').trim();
  const display = stripped && stripped !== 'X ·' ? stripped : normalizedPrefix;
  return {
    display,
    tooltip: display !== original ? original : undefined,
  };
}

export function cleanSourceLabel(raw?: string | null): string {
  return formatAihotSource(raw).display;
}

export function deriveCompactUrlHint(url?: string): string {
  if (!url) return '查看原文动态';
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\./i, '').toLowerCase();
    const parts = u.pathname.split('/').filter(Boolean);
    if ((host === 'x.com' || host === 'twitter.com') && parts.length >= 2) {
      return `${host}/${parts[0]}/${parts[1]}/…`;
    }
    if (parts.length > 0) {
      const pathPreview = parts.slice(0, 2).join('/');
      return `${host}/${pathPreview.length > 28 ? `${pathPreview.slice(0, 28)}…` : pathPreview}`;
    }
    return host;
  } catch {
    return '查看原文动态';
  }
}

export function shortSymbolCode(symbol: string): string {
  return String(symbol || '').trim().toUpperCase().split('.')[0] || symbol;
}

function containsUnambiguousTerm(hayLower: string, term: string): boolean {
  const clean = term.trim();
  if (clean.length < 2 || AIHOT_THEME_STOPWORDS.has(clean)) return false;
  const lower = clean.toLowerCase();
  if (/^[a-z0-9._-]+$/i.test(clean)) {
    if (clean.length < 3) return false;
    const escaped = lower.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return new RegExp(`(?<![a-z0-9])${escaped}(?![a-z0-9])`, 'i').test(hayLower);
  }
  return hayLower.includes(lower);
}

export function matchAihotEntities(
  text: string,
  holdings: NewsCenterMatchedAsset[],
  watchlist: NewsCenterMatchedAsset[],
  logicThemes: LogicThemeRecord[],
): {
  matchedHoldings: NewsCenterMatchedAsset[];
  matchedWatchlist: NewsCenterMatchedAsset[];
  matchedThemes: NewsCenterLogicTheme[];
} {
  const hayLower = text.toLowerCase();
  const matchedHoldings: NewsCenterMatchedAsset[] = [];
  const matchedWatchlist: NewsCenterMatchedAsset[] = [];
  const seenSymbols = new Set<string>();

  const matchesAsset = (item: NewsCenterMatchedAsset): boolean => {
    const sym = item.symbol.trim().toUpperCase();
    const base = shortSymbolCode(sym);
    const name = item.name.trim();
    if (base.length >= 4 && /^\d+$/.test(base) && hayLower.includes(base.toLowerCase())) {
      return true;
    }
    if (/^[A-Z]{3,6}$/.test(base) && containsUnambiguousTerm(hayLower, base)) {
      return true;
    }
    if (name.length >= 2 && name.toUpperCase() !== sym && containsUnambiguousTerm(hayLower, name)) {
      return true;
    }
    return false;
  };

  for (const h of holdings) {
    const key = h.symbol.trim().toUpperCase();
    if (!key || seenSymbols.has(key)) continue;
    if (matchesAsset(h)) {
      seenSymbols.add(key);
      matchedHoldings.push(h);
    }
  }

  for (const w of watchlist) {
    const key = w.symbol.trim().toUpperCase();
    if (!key || seenSymbols.has(key)) continue;
    if (matchesAsset(w)) {
      seenSymbols.add(key);
      matchedWatchlist.push(w);
    }
  }

  const matchedThemes: NewsCenterLogicTheme[] = [];
  for (const th of logicThemes) {
    if (th.archived || !th.slug || !th.name) continue;
    const candidates: string[] = [th.name];
    for (const part of th.name.split(/[\s/·・\-—()（）:：]+/)) {
      if (part.trim().length >= 3) candidates.push(part.trim());
    }
    for (const c of th.chain || []) {
      if (c && c.trim().length >= 3) candidates.push(c.trim());
    }
    for (const n of th.nodes || []) {
      const label = (n.label || n.name || '').trim();
      if (label.length >= 3) candidates.push(label);
    }
    const hit = candidates.some((kw) => containsUnambiguousTerm(hayLower, kw));
    if (hit) {
      matchedThemes.push({ slug: th.slug, name: th.name });
      if (matchedThemes.length >= 2) break;
    }
  }

  return { matchedHoldings, matchedWatchlist, matchedThemes };
}

export function normalizeDedupeKey(raw?: string | null): string {
  return String(raw || '')
    .trim()
    .replace(/[\s【】[\]「」『』""''，。！？、：；,.!?:;—\-·()（）]/g, '')
    .toLowerCase();
}

export function normalizeUrlKey(raw?: string | null): string {
  const s = String(raw || '').trim().toLowerCase();
  if (!s) return '';
  return s.replace(/\/+$/, '');
}

function deriveHandleFromUrl(url: string): string {
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\./i, '').toLowerCase();
    const parts = u.pathname.split('/').filter(Boolean);
    if ((host === 'x.com' || host === 'twitter.com') && parts[0]) {
      return `${parts[0]} · X 动态`;
    }
    if (host === 'github.com' && parts.length >= 2) {
      return `${parts[0]}/${parts[1]} · GitHub 动态`;
    }
    return `${host} · 原文动态`;
  } catch {
    return '原文动态';
  }
}

export function sanitizeAihotItemDisplay(item: {
  title?: string | null;
  summary?: string | null;
  source_name?: string | null;
  original_url?: string | null;
  aihot_url?: string | null;
}): { title: string; summary: string; externalUrl?: string; isBareFallback: boolean } {
  const rawTitle = String(item.title || '').trim();
  const rawSummary = String(item.summary || '').trim();
  const sourceName = cleanSourceLabel(item.source_name);
  const titleIsUrl = BARE_URL_RE.test(rawTitle);
  const externalUrl = sanitizeHref(
    item.original_url || (titleIsUrl ? rawTitle : undefined) || item.aihot_url || undefined,
  );

  let cleanSummary = rawSummary;
  if (
    BARE_URL_RE.test(cleanSummary) ||
    (externalUrl && normalizeUrlKey(cleanSummary) === normalizeUrlKey(externalUrl))
  ) {
    cleanSummary = '';
  }

  let displayTitle = rawTitle;
  let isBareFallback = false;
  if (titleIsUrl || !displayTitle) {
    const strippedSummary = cleanSummary.replace(INLINE_URL_RE, '').replace(/\s+/g, ' ').trim();
    if (strippedSummary) {
      const firstClause = strippedSummary.split(/(?<=[。！？.!?\n])\s*/)[0]?.trim() || strippedSummary;
      displayTitle = firstClause.length > 72 ? `${firstClause.slice(0, 72)}…` : firstClause;
      if (normalizeDedupeKey(strippedSummary) === normalizeDedupeKey(displayTitle)) {
        cleanSummary = '';
      }
    } else {
      isBareFallback = true;
      if (item.source_name && String(item.source_name).trim()) {
        displayTitle = `${sourceName} · 原文动态`;
      } else if (titleIsUrl) {
        displayTitle = deriveHandleFromUrl(rawTitle);
      } else {
        displayTitle = 'AI 资讯动态';
      }
    }
  }

  if (
    cleanSummary &&
    (normalizeDedupeKey(cleanSummary) === normalizeDedupeKey(displayTitle) ||
      (titleIsUrl && normalizeUrlKey(cleanSummary) === normalizeUrlKey(rawTitle)))
  ) {
    cleanSummary = '';
  }

  return { title: displayTitle, summary: cleanSummary, externalUrl, isBareFallback };
}

export function buildAihotFinGPTPrompt(
  title: string,
  summary?: string,
  source?: string,
  url?: string | null,
): string {
  const lines = [
    '请从买方科技与产业链投资视角，对以下 AI 资讯要点做深度解读（核心技术/产品增量、产业链受益与替代方向、后续验证指标）：',
    `标题：${title}`,
  ];
  if (summary) lines.push(`摘要：${summary}`);
  if (source) lines.push(`来源：${source}`);
  const safe = sanitizeHref(url || undefined);
  if (safe) lines.push(`原文链接：${safe}`);
  return lines.join('\n');
}

export function buildHotTopicLookup(hotTopics?: RemoteAihotTopic[]): HotTopicLookup {
  const byTitle = new Map<string, RemoteAihotTopic>();
  const byUrl = new Map<string, RemoteAihotTopic>();
  const byHandle = new Map<string, RemoteAihotTopic>();
  for (const t of hotTopics || []) {
    const tk = normalizeDedupeKey(t.title);
    if (tk && !byTitle.has(tk)) byTitle.set(tk, t);
    for (const u of [t.original_url, t.aihot_url, t.story_url]) {
      const uk = normalizeUrlKey(u);
      if (uk && !byUrl.has(uk)) byUrl.set(uk, t);
    }
    const handle =
      extractSocialHandle(t.original_url) ||
      extractSocialHandle(t.source_name) ||
      extractSocialHandle(t.title);
    if (handle && !byHandle.has(handle)) byHandle.set(handle, t);
  }
  return { byTitle, byUrl, byHandle };
}

export function prepareAihotSections(params: {
  activeAihotDigest: RemoteAihotDigest | null;
  aihotSummary: RemoteAihotSummary | null;
  aihotLead: AihotLeadModel | null;
  selectedAihotSection: string;
  aihotQuery: string;
  hotTopicLookup: HotTopicLookup;
  mergedHoldings: NewsCenterMatchedAsset[];
  mergedWatchlist: NewsCenterMatchedAsset[];
  logicThemes: LogicThemeRecord[];
}): AihotSectionGroup[] {
  const {
    activeAihotDigest,
    aihotSummary,
    aihotLead,
    selectedAihotSection,
    aihotQuery,
    hotTopicLookup,
    mergedHoldings,
    mergedWatchlist,
    logicThemes,
  } = params;

  const seenTitleKeys = new Set<string>();
  const seenUrlKeys = new Set<string>();
  const showLeadHero = selectedAihotSection === '全部' && !aihotQuery && Boolean(aihotLead);
  if (showLeadHero && aihotLead) {
    if (aihotLead.rawTitleKey) seenTitleKeys.add(aihotLead.rawTitleKey);
    if (aihotLead.displayTitleKey) seenTitleKeys.add(aihotLead.displayTitleKey);
  }

  const matchHotTopic = (
    raw: { title?: string; source_name?: string; original_url?: string | null; aihot_url?: string | null },
    cleanTitle: string,
    extUrl?: string,
  ): RemoteAihotTopic | undefined => {
    const tkRaw = normalizeDedupeKey(raw.title);
    const tkClean = normalizeDedupeKey(cleanTitle);
    const ukOrig = normalizeUrlKey(raw.original_url);
    const ukExt = normalizeUrlKey(extUrl);
    const handle =
      extractSocialHandle(raw.original_url) ||
      extractSocialHandle(raw.title) ||
      extractSocialHandle(raw.source_name);
    return (
      (ukOrig ? hotTopicLookup.byUrl.get(ukOrig) : undefined) ||
      (ukExt ? hotTopicLookup.byUrl.get(ukExt) : undefined) ||
      hotTopicLookup.byTitle.get(tkRaw) ||
      hotTopicLookup.byTitle.get(tkClean) ||
      (handle ? hotTopicLookup.byHandle.get(handle) : undefined)
    );
  };

  const sectionsOut: AihotSectionGroup[] = [];
  const digestDate = activeAihotDigest?.date || aihotSummary?.daily_date || undefined;

  for (const sec of activeAihotDigest?.sections || []) {
    const label = sec.label || '精选';
    const cards: AihotCardItem[] = [];
    for (let i = 0; i < sec.items.length; i += 1) {
      const raw = sec.items[i];
      const clean = sanitizeAihotItemDisplay(raw);
      const matched = matchHotTopic(raw, clean.title, clean.externalUrl);
      const enrichedTitle =
        clean.isBareFallback && matched?.title && !BARE_URL_RE.test(matched.title)
          ? matched.title
          : clean.title;
      const tkRaw = normalizeDedupeKey(raw.title);
      const tkClean = normalizeDedupeKey(enrichedTitle);
      const ukOrig = normalizeUrlKey(raw.original_url);
      const ukExt = normalizeUrlKey(clean.externalUrl);
      if (
        (tkRaw && seenTitleKeys.has(tkRaw)) ||
        (tkClean && seenTitleKeys.has(tkClean)) ||
        (ukOrig && seenUrlKeys.has(ukOrig)) ||
        (ukExt && seenUrlKeys.has(ukExt))
      ) {
        continue;
      }
      if (tkRaw) seenTitleKeys.add(tkRaw);
      if (tkClean) seenTitleKeys.add(tkClean);
      if (ukOrig) seenUrlKeys.add(ukOrig);
      if (ukExt) seenUrlKeys.add(ukExt);

      const compact = !clean.summary && clean.isBareFallback && enrichedTitle === clean.title;
      const srcFmt = formatAihotSource(raw.source_name);
      const entityMatches = matchAihotEntities(
        `${enrichedTitle} ${clean.summary}`,
        mergedHoldings,
        mergedWatchlist,
        logicThemes,
      );
      cards.push({
        key: raw.id || `${label}-${i}`,
        title: enrichedTitle,
        summary: clean.summary,
        sourceName: srcFmt.display,
        sourceTooltip: srcFmt.tooltip,
        sectionLabel: label,
        externalUrl: clean.externalUrl,
        compactUrlHint: compact ? deriveCompactUrlHint(clean.externalUrl) : undefined,
        storyId: matched?.story_id,
        sourceCount: matched?.source_count,
        signalCount: matched?.signal_count,
        ...entityMatches,
        compact,
        date: digestDate,
      });
    }
    if (cards.length > 0) sectionsOut.push({ label, items: cards });
  }

  const flashCards: AihotCardItem[] = [];
  for (let i = 0; i < (activeAihotDigest?.flashes || []).length; i += 1) {
    const fl = activeAihotDigest!.flashes![i];
    const clean = sanitizeAihotItemDisplay(fl);
    const matched = matchHotTopic(fl, clean.title, clean.externalUrl);
    const enrichedTitle =
      clean.isBareFallback && matched?.title && !BARE_URL_RE.test(matched.title)
        ? matched.title
        : clean.title;
    const tkRaw = normalizeDedupeKey(fl.title);
    const tkClean = normalizeDedupeKey(enrichedTitle);
    const ukOrig = normalizeUrlKey(fl.original_url);
    if (
      (tkRaw && seenTitleKeys.has(tkRaw)) ||
      (tkClean && seenTitleKeys.has(tkClean)) ||
      (ukOrig && seenUrlKeys.has(ukOrig))
    ) {
      continue;
    }
    if (tkRaw) seenTitleKeys.add(tkRaw);
    if (tkClean) seenTitleKeys.add(tkClean);
    if (ukOrig) seenUrlKeys.add(ukOrig);

    const compact = !clean.summary && clean.isBareFallback && enrichedTitle === clean.title;
    const entityMatches = matchAihotEntities(
      `${enrichedTitle} ${clean.summary}`,
      mergedHoldings,
      mergedWatchlist,
      logicThemes,
    );
    flashCards.push({
      key: fl.id || `flash-${i}`,
      title: enrichedTitle,
      summary: clean.summary,
      sourceName: 'AI 速览',
      sectionLabel: 'AI 速览',
      externalUrl: clean.externalUrl,
      compactUrlHint: compact ? deriveCompactUrlHint(clean.externalUrl) : undefined,
      storyId: matched?.story_id,
      sourceCount: matched?.source_count,
      signalCount: matched?.signal_count,
      ...entityMatches,
      compact,
      date: digestDate,
    });
  }
  if (flashCards.length > 0) {
    sectionsOut.push({ label: 'AI 速览', items: flashCards });
  }

  return sectionsOut;
}
