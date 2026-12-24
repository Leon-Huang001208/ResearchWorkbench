import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type {
  DiscoveryMaterialItem,
  IntelWorkspaceProps,
} from './workspace-types';
import {
  AlphaDeskNewsCenter,
  type FlashFeedSummary,
  type NewsCenterAssetStat,
  type NewsCenterLogicTheme,
  type NewsCenterMatchedAsset,
} from './AlphaDeskNewsCenter';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { handoffToFinGPT, handoffToLogicIntake } from './intel/intel-handoffs';
import {
  FOCUSABLE_SELECTOR,
  IntelNavStrip,
  buildDiscoveryAssetHref,
  safeExternalProps,
} from './intel/intel-shared';

// Re-export handoff helper so downstream consumers keep a clean import surface during Phase 1 migration.
export { handoffToFinGPT };

type NewsWorkspaceMode = 'flash' | 'aihot';
type AihotDigestKind = 'daily' | 'weekly' | 'monthly';

interface RemoteAihotTopic {
  rank: number;
  id: string;
  story_id: string;
  title: string;
  source_name: string;
  source_count: number;
  signal_count: number;
  participant_count?: number;
  source_names?: string[];
  latest_at?: string | null;
  original_url?: string | null;
  aihot_url?: string | null;
  story_url?: string | null;
}

interface RemoteAihotSummary {
  available?: boolean;
  stale?: boolean;
  retrieved_at?: string;
  daily_date?: string | null;
  daily_lead?: { title?: string; summary?: string };
  summary?: string;
  hot_topics?: RemoteAihotTopic[];
  badge?: string;
}

interface RemoteAihotDigestItem {
  id?: string;
  title: string;
  summary?: string;
  source_name?: string;
  original_url?: string | null;
  aihot_url?: string | null;
}

interface RemoteAihotDigest {
  kind: AihotDigestKind;
  date?: string | null;
  stale?: boolean;
  retrieved_at?: string;
  aihot_url?: string;
  lead?: { title?: string; summary?: string };
  sections?: Array<{
    label: string;
    items: RemoteAihotDigestItem[];
  }>;
  flashes?: Array<{
    id?: string;
    title: string;
    summary?: string;
    original_url?: string | null;
    aihot_url?: string | null;
  }>;
}

interface RemoteAihotStory {
  story_id: string;
  title: string;
  digest?: string;
  why_hot?: string;
  latest_at?: string | null;
  aihot_url?: string;
  timeline?: Array<{
    title: string;
    summary?: string;
    published_at?: string | null;
    source_name?: string;
    original_url?: string | null;
  }>;
}

interface LogicThemeRecord {
  slug: string;
  name: string;
  archived?: boolean;
  sw1_industries?: string[];
  chain?: string[];
  nodes?: Array<{ label?: string; name?: string }>;
}

interface AihotCardItem {
  key: string;
  title: string;
  summary: string;
  sourceName: string;
  sourceTooltip?: string;
  sectionLabel: string;
  externalUrl?: string;
  compactUrlHint?: string;
  storyId?: string;
  sourceCount?: number;
  signalCount?: number;
  matchedHoldings: NewsCenterMatchedAsset[];
  matchedWatchlist: NewsCenterMatchedAsset[];
  matchedThemes: NewsCenterLogicTheme[];
  compact: boolean;
  date?: string;
}

const BARE_URL_RE = /^https?:\/\/\S+$/i;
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

function extractSocialHandle(raw?: string | null): string {
  const s = String(raw || '').trim();
  if (!s) return '';
  const atMatch = s.match(/@([A-Za-z0-9_]{2,30})/);
  if (atMatch) return atMatch[1].toLowerCase();
  const xMatch = s.match(/https?:\/\/(?:www\.)?(?:x\.com|twitter\.com)\/([A-Za-z0-9_]{2,30})/i);
  if (xMatch) return xMatch[1].toLowerCase();
  return '';
}

function formatAihotSource(raw?: string | null): { display: string; tooltip?: string } {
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

function cleanSourceLabel(raw?: string | null): string {
  return formatAihotSource(raw).display;
}

function deriveCompactUrlHint(url?: string): string {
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

function shortSymbolCode(symbol: string): string {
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

function matchAihotEntities(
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

function normalizeDedupeKey(raw?: string | null): string {
  return String(raw || '')
    .trim()
    .replace(/[\s【】[\]「」『』""''，。！？、：；,.!?:;—\-·()（）]/g, '')
    .toLowerCase();
}

function normalizeUrlKey(raw?: string | null): string {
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
  if (BARE_URL_RE.test(cleanSummary) || (externalUrl && normalizeUrlKey(cleanSummary) === normalizeUrlKey(externalUrl))) {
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

function buildAihotFinGPTPrompt(title: string, summary?: string, source?: string, url?: string | null): string {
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

function DiscoveryMaterialList({
  materials,
  selectedIds,
  disabled,
  onToggle,
  onOpenSource,
}: {
  materials: DiscoveryMaterialItem[];
  selectedIds?: string[];
  disabled?: boolean;
  onToggle?: (next: string[]) => void;
  onOpenSource?: (materialId: string) => void;
}) {
  return (
    <>
      {materials.map((item) => {
        const safeUrl = sanitizeHref(item.url);
        const isChecked = selectedIds ? selectedIds.includes(item.id) : false;
        return (
          <article key={item.id} className="d-evidence">
            <div className="d-source-label">
              {selectedIds ? (
                <input
                  type="checkbox"
                  name="material_ids"
                  data-discovery-field="material_ids"
                  value={item.id}
                  aria-label={`选择 ${item.title}`}
                  checked={isChecked}
                  disabled={disabled}
                  onChange={(e) => {
                    const checked = e.currentTarget.checked;
                    const next = checked
                      ? [...new Set([...selectedIds, item.id])]
                      : selectedIds.filter((id) => id !== item.id);
                    onToggle?.(next);
                  }}
                />
              ) : (
                <span>{item.label || '事件资料包'}</span>
              )}
              <span>{item.kind || '事件汇总'}</span>
            </div>
            <div>
              <strong>{item.title || '未命名资料'}</strong>
              <p>{item.note || '选材时将核对归档原件；此处是现有事件摘要。'}</p>
              <small>
                {item.publisher || '来源待核实'} · 发布 {item.publishedAt || '时间待核实'} · 采集{' '}
                {item.acquiredAt || '时间待核实'} · 版本{' '}
                {item.revision ?? '待核实'}
              </small>
              <details>
                <summary>完整资料身份与内容版本</summary>
                <p>{item.id || '未提供'}</p>
                <p>{item.contentSha256 || '内容哈希待核对'}</p>
              </details>
              {safeUrl ? (
                <a className="d-text-button" href={safeUrl} {...safeExternalProps(safeUrl)}>
                  打开来源入口 ↗
                </a>
              ) : null}
            </div>
            {!selectedIds && onOpenSource ? (
              <button
                type="button"
                className="d-text-button"
                data-discovery-open="source"
                data-discovery-action="source"
                data-id={item.id}
                onClick={() => onOpenSource(item.id)}
              >
                {item.revision == null ? '版本待核实' : `版本 ${item.revision}`}
              </button>
            ) : null}
          </article>
        );
      })}
    </>
  );
}

function DiscoveryWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const discovery = props.discovery;
  const pageRef = useRef<HTMLDivElement>(null);
  const drawerRef = useRef<HTMLElement>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const wasDrawerOpenRef = useRef(false);
  const onDiscoveryActionRef = useRef(props.onDiscoveryAction);
  onDiscoveryActionRef.current = props.onDiscoveryAction;

  // Shared ultra-clean top bar state across 实时快讯 | AI 资讯
  const [discoveryMode, setDiscoveryMode] = useState<NewsWorkspaceMode>('flash');
  const [selectedFlashGroup, setSelectedFlashGroup] = useState<string>('全部');
  const [sharedQuery, setSharedQuery] = useState<string>(discovery?.query || '');
  const [flashRefreshSignal, setFlashRefreshSignal] = useState(0);
  const [flashRefreshing, setFlashRefreshing] = useState(false);
  const [knownHoldings, setKnownHoldings] = useState<NewsCenterAssetStat[]>([]);
  const [knownWatchlist, setKnownWatchlist] = useState<NewsCenterAssetStat[]>([]);
  const [logicThemes, setLogicThemes] = useState<LogicThemeRecord[]>([]);
  const logicThemesLoadedRef = useRef(false);

  // AI 资讯 (migrated AIHOT) state
  const [aihotKind, setAihotKind] = useState<AihotDigestKind>('daily');
  const [selectedAihotSection, setSelectedAihotSection] = useState<string>('全部');
  const [aihotLoading, setAihotLoading] = useState(false);
  const [aihotRefreshing, setAihotRefreshing] = useState(false);
  const [aihotError, setAihotError] = useState('');
  const [aihotSummary, setAihotSummary] = useState<RemoteAihotSummary | null>(null);
  const [aihotDigests, setAihotDigests] = useState<Partial<Record<AihotDigestKind, RemoteAihotDigest>>>({});
  const [aihotDrawerOpen, setAihotDrawerOpen] = useState(false);
  const [aihotStoryLoading, setAihotStoryLoading] = useState(false);
  const [aihotStoryError, setAihotStoryError] = useState('');
  const [aihotStory, setAihotStory] = useState<RemoteAihotStory | null>(null);
  const [aihotFallbackItem, setAihotFallbackItem] = useState<AihotCardItem | null>(null);
  const aihotAbortRef = useRef<AbortController | null>(null);
  const aihotStoryAbortRef = useRef<AbortController | null>(null);
  const logicThemesAbortRef = useRef<AbortController | null>(null);

  const isDrawerOpen = Boolean(discovery?.drawer);

  const handleFlashSummary = useCallback((summary: FlashFeedSummary) => {
    setKnownHoldings(summary.holdings || []);
    setKnownWatchlist(summary.watchlist || []);
  }, []);

  useEffect(() => {
    if (typeof discovery?.query === 'string' && discovery.query !== sharedQuery) {
      setSharedQuery(discovery.query);
    }
  }, [discovery?.query]);

  const handleQueryChange = useCallback(
    (next: string) => {
      setSharedQuery(next);
      props.onDiscoveryFilterChange?.('query', next);
    },
    [props.onDiscoveryFilterChange],
  );

  const loadAihot = useCallback(
    (kind: AihotDigestKind, forceRefresh = false) => {
      aihotAbortRef.current?.abort();
      const controller = new AbortController();
      aihotAbortRef.current = controller;
      if (forceRefresh) {
        setAihotRefreshing(true);
      } else {
        setAihotLoading(true);
      }
      setAihotError('');
      const refreshQ = forceRefresh ? 'true' : 'false';
      const summaryPromise =
        forceRefresh || !aihotSummary
          ? fetch(`/api/research/hot/aihot/summary?refresh=${refreshQ}`, {
              credentials: 'same-origin',
              headers: { Accept: 'application/json' },
              signal: controller.signal,
            }).then(async (res) => {
              if (!res.ok) throw new Error(`HTTP ${res.status}`);
              return (await res.json()) as RemoteAihotSummary;
            })
          : Promise.resolve(aihotSummary);
      const digestPromise = fetch(
        `/api/research/hot/aihot/digest?kind=${encodeURIComponent(kind)}&refresh=${refreshQ}`,
        {
          credentials: 'same-origin',
          headers: { Accept: 'application/json' },
          signal: controller.signal,
        },
      ).then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotDigest;
      });

      void Promise.allSettled([summaryPromise, digestPromise])
        .then(([sumRes, digRes]) => {
          if (controller.signal.aborted) return;
          let gotAny = false;
          if (sumRes.status === 'fulfilled' && sumRes.value) {
            setAihotSummary(sumRes.value);
            gotAny = true;
          }
          if (digRes.status === 'fulfilled' && digRes.value) {
            setAihotDigests((prev) => ({ ...prev, [kind]: digRes.value }));
            gotAny = true;
          }
          if (!gotAny) {
            setAihotError('AI 资讯加载失败，请稍后点击刷新重试。');
          }
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setAihotLoading(false);
            setAihotRefreshing(false);
          }
        });
    },
    [aihotSummary],
  );

  const openAihotStory = useCallback((storyId: string, fallback?: AihotCardItem) => {
    aihotStoryAbortRef.current?.abort();
    setAihotDrawerOpen(true);
    setAihotStoryError('');
    setAihotStory(null);
    setAihotFallbackItem(fallback || null);

    if (!storyId) {
      setAihotStoryLoading(false);
      return;
    }

    const controller = new AbortController();
    aihotStoryAbortRef.current = controller;
    setAihotStoryLoading(true);
    void fetch(`/api/research/hot/aihot/story/${encodeURIComponent(storyId)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotStory;
      })
      .then((story) => {
        if (controller.signal.aborted) return;
        setAihotStory(story);
      })
      .catch((err: unknown) => {
        if ((err as Error)?.name === 'AbortError') return;
        setAihotStoryError('AI 资讯专题时间线加载失败，请稍后重试。');
      })
      .finally(() => {
        if (!controller.signal.aborted) setAihotStoryLoading(false);
      });
  }, []);

  useEffect(() => {
    if (discoveryMode === 'aihot' && !aihotDigests[aihotKind] && !aihotLoading) {
      loadAihot(aihotKind, false);
    }
  }, [discoveryMode, aihotKind, aihotDigests, aihotLoading, loadAihot]);

  // Read-only fetch of Logic OS active themes when AI 资讯 is active (graceful empty fallback)
  useEffect(() => {
    if (discoveryMode !== 'aihot' || logicThemesLoadedRef.current) return;
    logicThemesLoadedRef.current = true;
    logicThemesAbortRef.current?.abort();
    const controller = new AbortController();
    logicThemesAbortRef.current = controller;
    void fetch('/api/research/logic/themes', {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) return null;
        return (await res.json()) as { items?: LogicThemeRecord[]; themes?: LogicThemeRecord[] };
      })
      .then((json) => {
        if (!json || controller.signal.aborted) return;
        const list = (json.items || json.themes || []).filter((t) => !t.archived && t.slug && t.name);
        setLogicThemes(list);
      })
      .catch(() => {
        // Graceful empty fallback if Logic OS themes endpoint unavailable
      });
  }, [discoveryMode]);

  useEffect(() => {
    if (isDrawerOpen) {
      setAihotDrawerOpen(false);
    }
  }, [isDrawerOpen]);

  useEffect(() => {
    if (discoveryMode !== 'aihot') {
      setAihotDrawerOpen(false);
    }
  }, [discoveryMode]);

  useEffect(() => {
    return () => {
      aihotAbortRef.current?.abort();
      aihotStoryAbortRef.current?.abort();
      logicThemesAbortRef.current?.abort();
    };
  }, []);

  // Legacy discovery drawer inert & focus management (keeps contract tests green when discovery.drawer is used)
  useEffect(() => {
    const pageEl = pageRef.current;
    if (!isDrawerOpen) {
      if (wasDrawerOpenRef.current) {
        wasDrawerOpenRef.current = false;
        const prior = openerRef.current;
        openerRef.current = null;
        if (prior && prior.isConnected) {
          prior.focus({ preventScroll: true });
        }
      }
      return;
    }

    wasDrawerOpenRef.current = true;
    if (!openerRef.current && document.activeElement instanceof HTMLElement) {
      openerRef.current = document.activeElement;
    }

    const modifiedInert: HTMLElement[] = [];
    const setInert = (el: Element | null) => {
      if (!(el instanceof HTMLElement)) return;
      if (el.inert) return;
      el.inert = true;
      modifiedInert.push(el);
    };

    if (pageEl) {
      for (const child of Array.from(pageEl.children)) {
        if (!child.classList.contains('d-drawer-backdrop')) {
          setInert(child);
        }
      }
    }
    for (const chrome of Array.from(document.querySelectorAll('.navigation-column, .topbar'))) {
      setInert(chrome);
    }

    const drawerEl = drawerRef.current;
    const titleEl = document.getElementById('discovery-drawer-title');
    if (titleEl) {
      titleEl.focus({ preventScroll: true });
    } else if (drawerEl) {
      const firstFocusable = drawerEl.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      firstFocusable?.focus({ preventScroll: true });
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onDiscoveryActionRef.current?.('close');
        return;
      }
      if (event.key === 'Tab' && drawerEl) {
        const focusables = Array.from(
          drawerEl.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        ).filter((node) => !node.hasAttribute('disabled') && !node.closest('[hidden], [inert]'));
        if (!focusables.length) {
          event.preventDefault();
          drawerEl.focus({ preventScroll: true });
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;
        if (event.shiftKey) {
          if (active === first || active === drawerEl || !drawerEl.contains(active)) {
            event.preventDefault();
            last.focus({ preventScroll: true });
          }
        } else if (active === last || !drawerEl.contains(active)) {
          event.preventDefault();
          first.focus({ preventScroll: true });
        }
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      for (const el of modifiedInert) {
        el.inert = false;
      }
    };
  }, [isDrawerOpen]);

  const activeAihotDigest = aihotDigests[aihotKind] || null;
  const aihotQuery = sharedQuery.trim().toLowerCase();

  // Index hot_topics by normalized title, URL, and social handle so digest items inherit rich title/signals/story_id
  const hotTopicLookup = useMemo(() => {
    const byTitle = new Map<string, RemoteAihotTopic>();
    const byUrl = new Map<string, RemoteAihotTopic>();
    const byHandle = new Map<string, RemoteAihotTopic>();
    for (const t of aihotSummary?.hot_topics || []) {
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
  }, [aihotSummary]);

  const aihotLead = useMemo(() => {
    const rawLead = activeAihotDigest?.lead?.title
      ? activeAihotDigest.lead
      : aihotKind === 'daily'
        ? aihotSummary?.daily_lead
        : undefined;
    if (!rawLead?.title) return null;
    const sanitized = sanitizeAihotItemDisplay({
      title: rawLead.title,
      summary: rawLead.summary,
      source_name: 'AI 资讯',
    });
    const titleKey = normalizeDedupeKey(rawLead.title);
    const matchedTopic = hotTopicLookup.byTitle.get(titleKey);
    return {
      title: sanitized.title,
      summary: sanitized.summary,
      rawTitleKey: titleKey,
      displayTitleKey: normalizeDedupeKey(sanitized.title),
      storyId: matchedTopic?.story_id,
      sourceCount: matchedTopic?.source_count,
      signalCount: matchedTopic?.signal_count,
    };
  }, [activeAihotDigest, aihotSummary, aihotKind, hotTopicLookup]);

  const mergedHoldings = useMemo<NewsCenterMatchedAsset[]>(
    () => knownHoldings.map((h) => ({ symbol: h.symbol, name: h.name })),
    [knownHoldings],
  );

  const mergedWatchlist = useMemo<NewsCenterMatchedAsset[]>(() => {
    const map = new Map<string, NewsCenterMatchedAsset>();
    for (const w of knownWatchlist) {
      const k = w.symbol.trim().toUpperCase();
      if (k) map.set(k, { symbol: w.symbol, name: w.name });
    }
    for (const w of discovery?.watchlistItems || []) {
      const k = w.asset.trim().toUpperCase();
      if (k && !map.has(k)) map.set(k, { symbol: w.asset, name: w.name });
    }
    return [...map.values()];
  }, [knownWatchlist, discovery?.watchlistItems]);

  // Build deduplicated, sanitized sections for AI 资讯 (hero lead NEVER repeated; bare-URL items enriched or rendered compact)
  const aihotPreparedSections = useMemo(() => {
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

    const sectionsOut: Array<{ label: string; items: AihotCardItem[] }> = [];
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
  }, [
    activeAihotDigest,
    aihotSummary,
    aihotLead,
    selectedAihotSection,
    aihotQuery,
    hotTopicLookup,
    mergedHoldings,
    mergedWatchlist,
    logicThemes,
  ]);

  const aihotTotalCount = useMemo(
    () => aihotPreparedSections.reduce((acc, s) => acc + s.items.length, 0),
    [aihotPreparedSections],
  );

  const visibleAihotSections = useMemo(() => {
    return aihotPreparedSections
      .filter((sec) => selectedAihotSection === '全部' || sec.label === selectedAihotSection)
      .map((sec) => ({
        ...sec,
        items: sec.items.filter((it) => {
          if (!aihotQuery) return true;
          const hay = `${it.title} ${it.summary} ${it.sourceName} ${it.sectionLabel}`.toLowerCase();
          return hay.includes(aihotQuery);
        }),
      }))
      .filter((sec) => sec.items.length > 0);
  }, [aihotPreparedSections, selectedAihotSection, aihotQuery]);

  const aihotHotTopics = useMemo(() => {
    return (aihotSummary?.hot_topics || []).filter((t) => {
      const text = `${t.title} ${t.source_name} ${(t.source_names || []).join(' ')}`;
      return !aihotQuery || text.toLowerCase().includes(aihotQuery);
    });
  }, [aihotSummary, aihotQuery]);

  if (!discovery) return null;

  const freshness = discovery.freshness;
  const drawer = discovery.drawer;
  const rDraft = drawer?.researchDraft;
  const tDraft = drawer?.trackDraft;

  const activeRefreshing =
    discoveryMode === 'flash' ? flashRefreshing : aihotRefreshing || aihotLoading;

  const handleUnifiedRefresh = () => {
    if (discoveryMode === 'flash') {
      setFlashRefreshSignal((n) => n + 1);
    } else {
      loadAihot(aihotKind, true);
    }
  };

  const showAihotHero = selectedAihotSection === '全部' && !aihotQuery && Boolean(aihotLead);

  return (
    <div
      ref={pageRef}
      className="intel-page discovery-page d-page rwb-news-page"
      data-discovery-feed={discovery.feedView}
      data-news-mode={discoveryMode}
    >
      <IntelNavStrip tabs={props.navTabs} />

      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}

      {/* Ultra-Clean Single-Row Top Bar: ONLY [实时快讯 | AI 资讯] on Left, [Search + Refresh] on Right */}
      <div className="rwb-wl-subnav rwb-news-topstrip" data-news-unified-toolbar="true">
        <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll" role="tablist" aria-label="实时资讯模式">
          <div className="rwb-intel-mode-switch" role="group" aria-label="资讯流模式">
            <button
              type="button"
              className={`rwb-intel-mode-btn${discoveryMode === 'flash' ? ' is-active' : ''}`}
              aria-pressed={discoveryMode === 'flash'}
              data-news-mode-btn="flash"
              onClick={() => setDiscoveryMode('flash')}
            >
              实时快讯
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${discoveryMode === 'aihot' ? ' is-active' : ''}`}
              aria-pressed={discoveryMode === 'aihot'}
              data-news-mode-btn="aihot"
              onClick={() => setDiscoveryMode('aihot')}
            >
              AI 资讯
              {aihotSummary?.hot_topics?.length ? (
                <span className="rwb-wl-subnav-cnt">{aihotSummary.hot_topics.length}</span>
              ) : null}
            </button>
          </div>
        </div>

        <div className="rwb-wl-subnav-right">
          <IntelSearchBox
            scope="discovery"
            id="discovery-query"
            dataDiscoveryQuery
            value={sharedQuery}
            ariaLabel="搜索标题、正文、标的或信源"
            placeholder="搜索标题 / 标的 / 来源…"
            onChange={handleQueryChange}
          />
          {freshness?.news?.retrievedAt ? (
            <span className="sr-only" data-discovery-freshness="">
              {freshness.news.retrievedAt}
            </span>
          ) : null}
          <RefreshButton
            id="discovery-refresh-button"
            iconOnly
            size="md"
            loading={activeRefreshing}
            data-discovery-action="refresh"
            aria-label={
              activeRefreshing
                ? '正在刷新当前资讯'
                : discoveryMode === 'flash'
                  ? '刷新实时快讯'
                  : '刷新 AI 资讯'
            }
            onClick={handleUnifiedRefresh}
          />
        </div>
      </div>

      {/* Mode 1: 实时快讯 (Lightweight 13-Category Institute Left Rail + rwb-news-main + rwb-news-sidebar) */}
      {discoveryMode === 'flash' ? (
        <AlphaDeskNewsCenter
          onSendLogic={handoffToLogicIntake}
          query={sharedQuery}
          onQueryChange={handleQueryChange}
          selectedGroup={selectedFlashGroup}
          onSelectedGroupChange={setSelectedFlashGroup}
          refreshSignal={flashRefreshSignal}
          onRefreshingChange={setFlashRefreshing}
          onFeedSummary={handleFlashSummary}
        />
      ) : null}

      {/* Mode 2: AI 资讯 (Same Clean 3-Pane rwb-nc-shell Skeleton as 实时快讯) */}
      {discoveryMode === 'aihot' ? (
        <div className="rwb-aihot-mode" data-discovery-aihot="true">
          {aihotError && !activeAihotDigest && !aihotSummary ? (
            <StateView
              variant="error"
              title="AI 资讯暂不可用"
              action={
                <Button variant="primary" size="sm" onClick={() => loadAihot(aihotKind, true)}>
                  重试
                </Button>
              }
            >
              <p>{aihotError}</p>
            </StateView>
          ) : (
            <>
              {aihotError ? <StatusBanner tone="warning">{aihotError}</StatusBanner> : null}
              {activeAihotDigest?.stale || aihotSummary?.stale ? (
                <StatusBanner tone="warning">
                  AIHOT 远端更新延迟，当前展示缓存快照；可点击右上角刷新重试。
                </StatusBanner>
              ) : null}

              <div className="rwb-nc-shell">
                {/* Left Rail: Period Switcher (日报/周报/月报) + Dynamic Digest Sections */}
                <nav className="rwb-nc-rail" aria-label="AI 资讯周期与栏目" data-aihot-rail="true">
                  <div className="rwb-nc-rail-group is-first">周期</div>
                  {(['daily', 'weekly', 'monthly'] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      aria-pressed={aihotKind === k}
                      data-aihot-period={k}
                      className={`rwb-nc-rail-item${aihotKind === k ? ' is-active' : ''}`}
                      onClick={() => {
                        setAihotKind(k);
                        setSelectedAihotSection('全部');
                        if (!aihotDigests[k]) loadAihot(k, false);
                      }}
                    >
                      <span>{k === 'daily' ? '日报' : k === 'weekly' ? '周报' : '月报'}</span>
                    </button>
                  ))}

                  <div className="rwb-nc-rail-group">栏目</div>
                  <button
                    type="button"
                    aria-pressed={selectedAihotSection === '全部'}
                    className={`rwb-nc-rail-item${selectedAihotSection === '全部' ? ' is-active' : ''}`}
                    onClick={() => setSelectedAihotSection('全部')}
                  >
                    <span>全部</span>
                    <span className="rwb-nc-rail-cnt">{aihotTotalCount}</span>
                  </button>
                  {aihotPreparedSections.map((sec) => (
                    <button
                      key={sec.label}
                      type="button"
                      aria-pressed={selectedAihotSection === sec.label}
                      className={`rwb-nc-rail-item${selectedAihotSection === sec.label ? ' is-active' : ''}`}
                      onClick={() => setSelectedAihotSection(sec.label)}
                    >
                      <span className="rwb-nc-rail-label" data-tooltip={sec.label}>
                        {sec.label}
                      </span>
                      <span className="rwb-nc-rail-cnt">{sec.items.length}</span>
                    </button>
                  ))}
                </nav>

                {/* Center Main Feed */}
                <section className="rwb-news-main" aria-label="AI 资讯精选">
                  {aihotLoading && !activeAihotDigest && !aihotSummary ? (
                    <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载 AI 资讯">
                      {[0, 1, 2, 3].map((idx) => (
                        <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                          <div className="rwb-skel rwb-skel-title is-w2" />
                          <div className="rwb-skel rwb-skel-line" />
                          <div className="rwb-skel rwb-skel-line is-short" />
                        </div>
                      ))}
                    </div>
                  ) : (
                    <>
                      {showAihotHero && aihotLead ? (
                        <section
                          className="rwb-aihot-lead-card"
                          data-aihot-hero="true"
                          onClick={() =>
                            openAihotStory(aihotLead.storyId || '', {
                              key: 'lead',
                              title: aihotLead.title,
                              summary: aihotLead.summary,
                              sourceName: 'AI 资讯',
                              sectionLabel: '今日聚焦',
                              matchedHoldings: [],
                              matchedWatchlist: [],
                              matchedThemes: [],
                              compact: false,
                              date: activeAihotDigest?.date || aihotSummary?.daily_date || undefined,
                            })
                          }
                        >
                          <div className="rwb-aihot-lead-head">
                            <div className="rwb-aihot-lead-meta">
                              <span className="rwb-aihot-lead-kicker">
                                {aihotKind === 'weekly'
                                  ? '本周聚焦'
                                  : aihotKind === 'monthly'
                                    ? '本月聚焦'
                                    : '今日聚焦'}
                              </span>
                              <span className="rwb-nc-section-meta">
                                {activeAihotDigest?.date || aihotSummary?.daily_date || '最新'} · aihot.news
                              </span>
                            </div>
                            <div
                              className="rwb-nc-card-actions"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <button
                                type="button"
                                className="d-text-button"
                                data-nc-action="logic"
                                data-logic-intake-handoff="aihot-lead"
                                aria-label="送入逻辑拆解（Logic OS）"
                                data-tooltip="送入逻辑拆解（Logic OS）"
                                onClick={() =>
                                  handoffToLogicIntake({
                                    title: aihotLead.title,
                                    text: aihotLead.summary || aihotLead.title,
                                    source_label: 'AI 资讯 · 今日聚焦',
                                    evidence_tier: 'L2',
                                    doc_date: activeAihotDigest?.date || aihotSummary?.daily_date || undefined,
                                  })
                                }
                              >
                                入逻辑库
                              </button>
                              <button
                                type="button"
                                className="d-text-button is-primary-text"
                                data-nc-action="fingpt"
                                onClick={() =>
                                  handoffToFinGPT({
                                    prompt: buildAihotFinGPTPrompt(
                                      aihotLead.title,
                                      aihotLead.summary,
                                      'AI 资讯 · 今日聚焦',
                                    ),
                                    title: aihotLead.title,
                                    toastPrefix: '已带入 AI 资讯到 FinGPT',
                                  })
                                }
                              >
                                AI 解读
                              </button>
                            </div>
                          </div>
                          <h2 className="rwb-aihot-lead-title">{aihotLead.title}</h2>
                          {aihotLead.summary ? (
                            <p className="rwb-aihot-lead-summary">{aihotLead.summary}</p>
                          ) : null}
                        </section>
                      ) : null}

                      {visibleAihotSections.length > 0 ? (
                        visibleAihotSections.map((sec) => (
                          <section key={sec.label} className="rwb-aihot-section">
                            {selectedAihotSection === '全部' ? (
                              <div className="rwb-aihot-section-head">
                                <h3 className="rwb-aihot-section-title">{sec.label}</h3>
                                <span className="rwb-nc-section-meta">{sec.items.length} 条</span>
                              </div>
                            ) : null}
                            <div className="rwb-news-feed">
                              {sec.items.map((item) => {
                                const hasChips =
                                  item.matchedHoldings.length > 0 ||
                                  item.matchedWatchlist.length > 0 ||
                                  item.matchedThemes.length > 0;
                                const primarySymbol =
                                  item.matchedHoldings[0]?.symbol ||
                                  item.matchedWatchlist[0]?.symbol ||
                                  undefined;
                                const primaryThemeSlug = item.matchedThemes[0]?.slug || undefined;
                                const aiActionsEl = (
                                  <div
                                    className="rwb-nc-card-actions rwb-opinion-actions rwb-hover-actions"
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    <button
                                      type="button"
                                      className="d-text-button"
                                      data-nc-action="logic"
                                      data-logic-intake-handoff={item.key}
                                      aria-label="送入逻辑拆解（Logic OS）"
                                      data-tooltip="送入逻辑拆解（Logic OS）"
                                      onClick={() =>
                                        handoffToLogicIntake({
                                          title: item.title,
                                          text:
                                            [
                                              item.summary,
                                              item.externalUrl ? `原文：${item.externalUrl}` : '',
                                            ]
                                              .filter(Boolean)
                                              .join('\n\n') || item.title,
                                          source_label: item.sourceName || 'AI 资讯',
                                          evidence_tier: 'L2',
                                          doc_date: item.date,
                                          target_symbol: primarySymbol,
                                          target_theme_slug: primaryThemeSlug,
                                        })
                                      }
                                    >
                                      入逻辑库
                                    </button>
                                    <button
                                      type="button"
                                      className="d-text-button is-primary-text"
                                      data-nc-action="fingpt"
                                      onClick={() =>
                                        handoffToFinGPT({
                                          prompt: buildAihotFinGPTPrompt(
                                            item.title,
                                            item.summary,
                                            item.sourceName,
                                            item.externalUrl,
                                          ),
                                          title: item.title,
                                          toastPrefix: '已带入 AI 资讯到 FinGPT',
                                        })
                                      }
                                    >
                                      AI 解读
                                    </button>
                                  </div>
                                );

                                if (item.compact) {
                                  const hintText = item.compactUrlHint || deriveCompactUrlHint(item.externalUrl);
                                  return (
                                    <article
                                      key={item.key}
                                      className="rwb-aihot-compact-row"
                                      data-aihot-card={item.key}
                                      data-aihot-compact="true"
                                      onClick={() => openAihotStory(item.storyId || '', item)}
                                    >
                                      <span
                                        className="rwb-news-source-tag"
                                        data-tooltip={item.sourceTooltip || undefined}
                                      >
                                        {item.sourceName}
                                      </span>
                                      {item.externalUrl ? (
                                        <a
                                          href={item.externalUrl}
                                          {...safeExternalProps(item.externalUrl)}
                                          className="rwb-aihot-compact-title rwb-aihot-ext-link"
                                          data-tooltip={item.externalUrl}
                                          onClick={(e) => e.stopPropagation()}
                                        >
                                          {hintText} ↗
                                        </a>
                                      ) : (
                                        <span className="rwb-aihot-compact-title" data-tooltip={hintText}>
                                          {hintText}
                                        </span>
                                      )}
                                      {aiActionsEl}
                                    </article>
                                  );
                                }

                                return (
                                  <article
                                    key={item.key}
                                    className={`rwb-news-card${item.matchedHoldings.length > 0 ? ' is-holding-hit' : ''}${hasChips ? '' : ' is-chipless'}`}
                                    data-aihot-card={item.key}
                                    onClick={() => openAihotStory(item.storyId || '', item)}
                                  >
                                    <div className="rwb-news-card-meta">
                                      <span
                                        className="rwb-news-source-tag"
                                        data-tooltip={item.sourceTooltip || undefined}
                                      >
                                        {item.sourceName}
                                      </span>
                                      <span className="rwb-aihot-meta-sep" aria-hidden="true">·</span>
                                      <span className="rwb-news-sector-tag">{item.sectionLabel}</span>
                                      {item.sourceCount || item.signalCount ? (
                                        <>
                                          <span className="rwb-aihot-meta-sep" aria-hidden="true">·</span>
                                          <span className="rwb-aihot-signal-tag">
                                            {item.sourceCount ? `${item.sourceCount} 源` : ''}
                                            {item.sourceCount && item.signalCount ? ' · ' : ''}
                                            {item.signalCount ? `${item.signalCount} 信号` : ''}
                                          </span>
                                        </>
                                      ) : null}
                                      {item.externalUrl ? (
                                        <>
                                          <span className="rwb-aihot-meta-sep" aria-hidden="true">·</span>
                                          <a
                                            href={item.externalUrl}
                                            {...safeExternalProps(item.externalUrl)}
                                            className="rwb-aihot-ext-link"
                                            onClick={(e) => e.stopPropagation()}
                                          >
                                            原文 ↗
                                          </a>
                                        </>
                                      ) : null}
                                      {!hasChips ? aiActionsEl : null}
                                    </div>
                                    <h4 className="rwb-news-card-title">{item.title}</h4>
                                    {item.summary ? (
                                      <p className="rwb-news-card-excerpt">{item.summary}</p>
                                    ) : null}
                                    {hasChips ? (
                                      <div className="rwb-news-card-foot">
                                        <div
                                          className="rwb-news-stock-row"
                                          onClick={(e) => e.stopPropagation()}
                                        >
                                          {item.matchedHoldings.map((h) => (
                                            <a
                                              key={`ai-hold-${h.symbol}`}
                                              href={buildDiscoveryAssetHref(h.symbol, 'stock', 'overview')}
                                              className="rwb-news-stock-chip is-holding"
                                              data-nc-chip="holding"
                                              data-tooltip={`当前持仓 · 点击进入 ${h.symbol} F9`}
                                            >
                                              <span>持仓 · {h.name}</span>
                                              <span className="rwb-nc-entity-code">{shortSymbolCode(h.symbol)}</span>
                                            </a>
                                          ))}
                                          {item.matchedWatchlist.map((w) => (
                                            <a
                                              key={`ai-wl-${w.symbol}`}
                                              href={buildDiscoveryAssetHref(w.symbol, 'stock', 'overview')}
                                              className="rwb-news-stock-chip is-watch"
                                              data-nc-chip="watchlist"
                                              data-tooltip={`自选股 · 点击进入 ${w.symbol} F9`}
                                            >
                                              <span>自选 · {w.name}</span>
                                              <span className="rwb-nc-entity-code">{shortSymbolCode(w.symbol)}</span>
                                            </a>
                                          ))}
                                          {item.matchedThemes.map((t) => (
                                            <a
                                              key={`ai-theme-${t.slug}`}
                                              href={`#/frameworks/themes?theme=${encodeURIComponent(t.slug)}`}
                                              className="rwb-news-theme-chip"
                                              data-nc-chip="logic-theme"
                                              data-tooltip={`Logic OS 活跃主线：${t.name}`}
                                            >
                                              <span>主线 · {t.name}</span>
                                            </a>
                                          ))}
                                        </div>
                                        {aiActionsEl}
                                      </div>
                                    ) : null}
                                  </article>
                                );
                              })}
                            </div>
                          </section>
                        ))
                      ) : (
                        <StateView
                          variant="empty"
                          title="暂无匹配的 AI 资讯"
                          action={
                            aihotQuery || selectedAihotSection !== '全部' ? (
                              <Button
                                size="sm"
                                variant="secondary"
                                data-discovery-filter-reset=""
                                onClick={() => {
                                  setSelectedAihotSection('全部');
                                  handleQueryChange('');
                                }}
                              >
                                重置筛选
                              </Button>
                            ) : undefined
                          }
                        >
                          <p>可切换栏目或清空搜索词查看完整 AI 资讯。</p>
                        </StateView>
                      )}
                    </>
                  )}
                </section>

                {/* Right Sidebar: Crisp Neutral Numbered AI 热点 Top 10 */}
                <aside className="rwb-news-sidebar" aria-label="AI 热点 Top 10">
                  <section className="rwb-news-side-card">
                    <div className="rwb-news-side-head">
                      <h2 className="rwb-news-side-title">AI 热点 Top 10</h2>
                      <span className="rwb-nc-section-meta">{aihotHotTopics.length} 条</span>
                    </div>
                    {aihotHotTopics.length > 0 ? (
                      <ol className="rwb-news-rank-list">
                        {aihotHotTopics.slice(0, 10).map((topic, idx) => {
                          const clean = sanitizeAihotItemDisplay({
                            title: topic.title,
                            source_name: topic.source_name,
                            original_url: topic.original_url,
                            aihot_url: topic.story_url || topic.aihot_url,
                          });
                          return (
                            <li key={topic.id || `topic-${idx}`}>
                              <button
                                type="button"
                                className="rwb-news-rank-btn rwb-opinion-side-btn"
                                data-aihot-story-open={topic.story_id || topic.id}
                                onClick={() =>
                                  openAihotStory(topic.story_id, {
                                    key: topic.id || `topic-${idx}`,
                                    title: clean.title,
                                    summary: `${cleanSourceLabel(topic.source_name)} · ${topic.source_count} 源 · ${topic.signal_count} 信号`,
                                    sourceName: cleanSourceLabel(topic.source_name),
                                    sectionLabel: 'AI 热点',
                                    externalUrl: clean.externalUrl,
                                    storyId: topic.story_id,
                                    sourceCount: topic.source_count,
                                    signalCount: topic.signal_count,
                                    matchedHoldings: [],
                                    matchedWatchlist: [],
                                    matchedThemes: [],
                                    compact: false,
                                  })
                                }
                              >
                                <span className={`rwb-news-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                                  {topic.rank || idx + 1}
                                </span>
                                <span className="rwb-opinion-side-content">
                                  <span
                                    className="rwb-news-rank-text rwb-nc-rank-single"
                                    data-tooltip={clean.title}
                                  >
                                    {clean.title}
                                  </span>
                                  <span className="rwb-aihot-side-meta">
                                    {cleanSourceLabel(topic.source_name)} · {topic.source_count} 源 · {topic.signal_count} 信号
                                  </span>
                                </span>
                              </button>
                            </li>
                          );
                        })}
                      </ol>
                    ) : (
                      <p className="d-inline-note">暂无匹配的 AI 热点条目。</p>
                    )}
                  </section>
                </aside>
              </div>
            </>
          )}
        </div>
      ) : null}

      {/* AI 资讯 Story / Detail Drawer (Escape closes via GlassModal) */}
      <GlassModal
        open={aihotDrawerOpen}
        onClose={() => {
          aihotStoryAbortRef.current?.abort();
          setAihotDrawerOpen(false);
        }}
        drawer
        size="lg"
        title={aihotStory?.title || aihotFallbackItem?.title || 'AI 资讯详情'}
        footer={
          aihotStory || aihotFallbackItem ? (() => {
            const title = aihotStory?.title || aihotFallbackItem?.title || 'AI 资讯';
            const summary = aihotStory
              ? [aihotStory.why_hot, aihotStory.digest].filter(Boolean).join('\n\n')
              : aihotFallbackItem?.summary || '';
            const extHref = sanitizeHref(aihotStory?.aihot_url || aihotFallbackItem?.externalUrl);
            const sourceLabel = aihotStory ? 'AI 资讯 · AIHOT' : aihotFallbackItem?.sourceName || 'AI 资讯';
            const docDate = aihotStory?.latest_at || aihotFallbackItem?.date || undefined;
            return (
              <div className="rwb-nc-reader-actions">
                <div className="rwb-nc-reader-actions-right">
                  {extHref ? (
                    <a
                      href={extHref}
                      {...safeExternalProps(extHref)}
                      className="rwb-nc-action-btn"
                    >
                      <span>原文</span>
                      <ShellIcon name="externalLink" />
                    </a>
                  ) : null}
                  <Button
                    variant="secondary"
                    size="sm"
                    data-logic-intake-handoff={aihotStory?.story_id || aihotFallbackItem?.key || 'aihot-drawer'}
                    aria-label="送入逻辑拆解（Logic OS）"
                    data-tooltip="送入逻辑拆解（Logic OS）"
                    onClick={() => {
                      setAihotDrawerOpen(false);
                      handoffToLogicIntake({
                        title,
                        text: [summary, extHref ? `原文：${extHref}` : ''].filter(Boolean).join('\n\n') || title,
                        source_label: sourceLabel,
                        evidence_tier: 'L2',
                        doc_date: docDate,
                      });
                    }}
                  >
                    <ShellIcon name="layers" />
                    入逻辑库
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    data-discovery-action="harness-analyze"
                    onClick={() => {
                      setAihotDrawerOpen(false);
                      handoffToFinGPT({
                        prompt: buildAihotFinGPTPrompt(title, summary, sourceLabel, extHref),
                        title,
                        toastPrefix: '已带入 AI 资讯到 FinGPT',
                      });
                    }}
                  >
                    <ShellIcon name="spark" />
                    AI 解读
                  </Button>
                </div>
              </div>
            );
          })() : null
        }
      >
        {aihotStoryLoading ? (
          <StateView variant="loading" layout="detail" title="正在加载 AI 资讯演进时间线…" />
        ) : aihotStoryError ? (
          <div className="rwb-nc-reader">
            <StatusBanner tone="warning">{aihotStoryError}</StatusBanner>
            {aihotFallbackItem?.summary ? (
              <p className="rwb-nc-reader-body">{aihotFallbackItem.summary}</p>
            ) : null}
          </div>
        ) : aihotStory ? (
          <div className="rwb-nc-reader">
            {aihotStory.why_hot ? (
              <div className="rwb-aihot-lead-card">
                <span className="rwb-aihot-lead-kicker">热度动因</span>
                <p className="rwb-aihot-lead-summary">{aihotStory.why_hot}</p>
              </div>
            ) : null}
            {aihotStory.digest ? <p className="rwb-nc-reader-body">{aihotStory.digest}</p> : null}
            {aihotStory.timeline?.length ? (
              <div className="rwb-nc-reader-reports">
                <h4 className="rwb-nc-reader-subhead">事件演进时间线</h4>
                <ol className="rwb-aihot-story-timeline">
                  {aihotStory.timeline.map((step, idx) => {
                    const safeUrl = sanitizeHref(step.original_url || undefined);
                    return (
                      <li key={idx} className="rwb-aihot-story-step">
                        <time>
                          {step.published_at || '最新'}
                          {step.source_name ? ` · ${step.source_name}` : ''}
                        </time>
                        {safeUrl ? (
                          <a href={safeUrl} {...safeExternalProps(safeUrl)}>
                            <strong>{step.title}</strong>
                          </a>
                        ) : (
                          <strong>{step.title}</strong>
                        )}
                        {step.summary ? <p className="rwb-nc-rule-note">{step.summary}</p> : null}
                      </li>
                    );
                  })}
                </ol>
              </div>
            ) : null}
          </div>
        ) : aihotFallbackItem ? (
          <div className="rwb-nc-reader">
            <div className="rwb-nc-reader-meta">
              <span className="rwb-news-source-tag">{aihotFallbackItem.sourceName}</span>
              <span className="rwb-news-sector-tag">{aihotFallbackItem.sectionLabel}</span>
              {aihotFallbackItem.date ? <span>{aihotFallbackItem.date}</span> : null}
            </div>
            <p className="rwb-nc-reader-body">
              {aihotFallbackItem.summary || aihotFallbackItem.title}
            </p>
          </div>
        ) : null}
      </GlassModal>

      {/* Legacy Discovery Research/Tracking/Source Drawer (only mounted when discovery.drawer is explicitly opened) */}
      {drawer ? (
        <div
          className="d-drawer-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              props.onDiscoveryAction?.('close');
            }
          }}
        >
          <aside
            ref={drawerRef}
            className="d-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="discovery-drawer-title"
          >
            <header>
              <div>
                <span className="d-mini-label">实时资讯</span>
                <h2 id="discovery-drawer-title" tabIndex={-1}>
                  {drawer.kind === 'research'
                    ? '手动发起研究'
                    : drawer.kind === 'tracking'
                      ? '设置持续跟踪'
                      : '资料与版本'}
                </h2>
                <p>
                  {drawer.kind === 'research'
                    ? '先核对问题与资料，再明确提交。'
                    : drawer.kind === 'tracking'
                      ? '让下一次核查有明确的问题与条件。'
                      : '研究绑定选定版本，新增证据另记。'}
                </p>
              </div>
              <button
                type="button"
                className="d-close"
                data-discovery-close=""
                data-discovery-action="close"
                aria-label="关闭面板"
                onClick={() => props.onDiscoveryAction?.('close')}
              >
                <ShellIcon name="close" />
              </button>
            </header>

            <form
              data-discovery-form={drawer.kind}
              onSubmit={(e) => {
                e.preventDefault();
                if (drawer.kind === 'research' || drawer.kind === 'tracking') {
                  props.onDiscoverySubmit?.(drawer.kind);
                }
              }}
            >
              <div className="d-drawer-body">
                {rDraft?.error || tDraft?.error ? (
                  <StatusBanner tone="danger">{rDraft?.error || tDraft?.error}</StatusBanner>
                ) : null}

                {drawer.kind === 'source' && drawer.sourceMaterial ? (
                  <>
                    <h3>{drawer.sourceMaterial.title}</h3>
                    <p>{drawer.sourceMaterial.note}</p>
                    <dl className="d-review">
                      <div>
                        <dt>资料类型</dt>
                        <dd>{drawer.sourceMaterial.kind || '事件资料包'}</dd>
                      </div>
                      <div>
                        <dt>发布者</dt>
                        <dd>{drawer.sourceMaterial.publisher || '待核实'}</dd>
                      </div>
                      <div>
                        <dt>版本</dt>
                        <dd>{drawer.sourceMaterial.revision ?? '待核实'}</dd>
                      </div>
                      <div>
                        <dt>发布时间</dt>
                        <dd>{drawer.sourceMaterial.publishedAt || '待核实'}</dd>
                      </div>
                      <div>
                        <dt>采集时间</dt>
                        <dd>{drawer.sourceMaterial.acquiredAt || '待核实'}</dd>
                      </div>
                    </dl>
                  </>
                ) : null}

                {drawer.kind === 'research' && rDraft ? (
                  rDraft.prepared || rDraft.unknown ? (
                    <>
                      <div className="d-steps">
                        <span className="active">1 固定资料</span>
                        <span className={rDraft.prepared?.state === 'snapshot_ready' ? 'active' : ''}>
                          2 确认研究
                        </span>
                      </div>
                      <div className="d-confirm-notice">
                        <strong>
                          {rDraft.unknown
                            ? '操作结果尚未确认'
                            : rDraft.prepared?.state === 'snapshot_ready'
                              ? '资料已冻结 · 研究尚未提交'
                              : '研究准备状态'}
                        </strong>
                        <p>{rDraft.prepared?.state || '结果未知'}</p>
                      </div>
                      <dl className="d-review">
                        <div>
                          <dt>研究方式</dt>
                          <dd>{rDraft.targetMode === 'claw' ? 'Claw' : 'FinGPT'}</dd>
                        </div>
                        <div>
                          <dt>资料截止</dt>
                          <dd>{rDraft.prepared?.cutoff || rDraft.cutoff || '待核实'}</dd>
                        </div>
                        <div>
                          <dt>选定资料</dt>
                          <dd>{rDraft.materialIds.length} 份 · 以冻结原件为准</dd>
                        </div>
                      </dl>
                      <section className="d-review-question">
                        <h3>研究问题</h3>
                        <p>{rDraft.question}</p>
                      </section>
                      {rDraft.prepared?.scenarioRequirements?.length ? (
                        <details className="d-frozen-materials" open={Boolean(rDraft.prepared.scenarioIncomplete)}>
                          <summary>
                            场景要求 · {rDraft.prepared.scenarioRequirements.length} 项
                            {rDraft.prepared.scenarioIncomplete ? '（证据不完整）' : ''}
                          </summary>
                          <ul>
                            {rDraft.prepared.scenarioRequirements.map((req, rIdx) => (
                              <li key={`${req}-${rIdx}`}>{req}</li>
                            ))}
                          </ul>
                        </details>
                      ) : null}
                      {rDraft.prepared?.materials?.length ? (
                        <details className="d-frozen-materials">
                          <summary>
                            本次实际冻结的资料 · {rDraft.prepared.materials.length} 项
                          </summary>
                          <DiscoveryMaterialList materials={rDraft.prepared.materials} />
                        </details>
                      ) : null}
                    </>
                  ) : (
                    <>
                      {rDraft.selectionLoading ? (
                        <p className="d-inline-note" role="status">
                          正在核对当前资料…此步骤只读取资料。
                        </p>
                      ) : null}
                      {rDraft.selectionError ? (
                        <StatusBanner
                          tone="danger"
                          actions={
                            <Button
                              size="sm"
                              variant="secondary"
                              data-discovery-action="selection-refresh"
                              onClick={() => props.onDiscoveryAction?.('selection-refresh')}
                            >
                              重新读取当前资料
                            </Button>
                          }
                        >
                          {rDraft.selectionError}
                        </StatusBanner>
                      ) : null}
                      {discovery.scenarioError ? (
                        <StatusBanner tone="warning">{discovery.scenarioError}</StatusBanner>
                      ) : null}
                      <label className="d-field">
                        研究方式
                        <Select
                          id="discovery-research-mode"
                          name="target_mode"
                          data-discovery-field="target_mode"
                          value={rDraft.targetMode}
                          disabled={Boolean(rDraft.busy)}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('target_mode', e.currentTarget.value)
                          }
                        >
                          <option value="fingpt">FinGPT</option>
                          <option value="claw">Claw</option>
                        </Select>
                      </label>
                      <section className="d-scenario-fields">
                        <label className="d-field">
                          研究场景（可选）
                          <Select
                            id="discovery-scenario"
                            name="scenario_id"
                            data-discovery-field="scenario_id"
                            value={rDraft.scenarioId || ''}
                            disabled={Boolean(rDraft.busy)}
                            onChange={(e) =>
                              props.onDiscoveryDraftChange?.('scenario_id', e.currentTarget.value)
                            }
                          >
                            <option value="">自由主题交接（无固定场景）</option>
                            {(discovery.scenarios || []).map((sc) => (
                              <option key={sc.id} value={sc.id}>
                                {sc.name}
                                {sc.unavailable ? '（部分能力不可用）' : ''}
                              </option>
                            ))}
                          </Select>
                        </label>
                        {rDraft.scenarioId ? (
                          <div className="d-scenario-grid">
                            <label className="d-field">
                              截止时点
                              <input
                                id="discovery-as-of"
                                name="as_of"
                                type="date"
                                data-discovery-field="as_of"
                                disabled={Boolean(rDraft.busy)}
                                value={rDraft.asOf || ''}
                                onChange={(e) =>
                                  props.onDiscoveryDraftChange?.('as_of', e.currentTarget.value)
                                }
                              />
                            </label>
                            <label className="d-field">
                              对象类型
                              <Select
                                id="discovery-subject-kind"
                                name="subject_kind"
                                data-discovery-field="subject_kind"
                                disabled={Boolean(rDraft.busy)}
                                value={rDraft.subjectKind || 'topic'}
                                onChange={(e) =>
                                  props.onDiscoveryDraftChange?.('subject_kind', e.currentTarget.value)
                                }
                              >
                                <option value="topic">主题</option>
                                <option value="stock">个股</option>
                                <option value="industry">行业</option>
                              </Select>
                            </label>
                            <label className="d-field">
                              对象标识
                              <input
                                id="discovery-subject-identity"
                                name="subject_identity"
                                type="text"
                                data-discovery-field="subject_identity"
                                placeholder="例如 600519 或 AI 算力"
                                disabled={Boolean(rDraft.busy)}
                                value={rDraft.subjectIdentity || ''}
                                onChange={(e) =>
                                  props.onDiscoveryDraftChange?.('subject_identity', e.currentTarget.value)
                                }
                              />
                            </label>
                          </div>
                        ) : null}
                      </section>
                      <label className="d-field">
                        研究问题
                        <textarea
                          id="discovery-research-question"
                          name="question"
                          data-discovery-field="question"
                          rows={5}
                          required
                          maxLength={6000}
                          disabled={Boolean(rDraft.busy)}
                          value={rDraft.question}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('question', e.currentTarget.value)
                          }
                        />
                      </label>
                      <fieldset
                        className="d-material-selection"
                        disabled={Boolean(rDraft.busy || !rDraft.selectionReady)}
                      >
                        <legend className="sr-only">选择研究资料</legend>
                        {rDraft.selectionReady && drawer.theme?.materials?.length ? (
                          <DiscoveryMaterialList
                            materials={drawer.theme.materials}
                            selectedIds={rDraft.materialIds}
                            disabled={Boolean(rDraft.busy)}
                            onToggle={(next) =>
                              props.onDiscoveryDraftChange?.('material_ids', next)
                            }
                          />
                        ) : (
                          <p className="d-inline-note">当前资料核对完成后再选择研究依据。</p>
                        )}
                      </fieldset>
                    </>
                  )
                ) : null}

                {drawer.kind === 'tracking' && tDraft ? (
                  <>
                    <div className="d-tracking-status">
                      <Badge tone={tDraft.saved?.enabled ? 'success' : 'neutral'}>
                        {tDraft.unknown
                          ? '操作结果尚未确认'
                          : tDraft.saved?.enabled
                            ? '已开启'
                            : tDraft.saved
                              ? '已保存 · 未开启'
                              : '尚未开启'}
                      </Badge>
                      <p>保存草稿与开启跟踪是两个独立动作，创建不会立即执行。</p>
                    </div>
                    <label className="d-field">
                      核查条件
                      <textarea
                        id="discovery-track-condition"
                        name="condition"
                        data-discovery-field="condition"
                        rows={4}
                        maxLength={4000}
                        required
                        disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                        value={tDraft.condition}
                        onChange={(e) =>
                          props.onDiscoveryDraftChange?.('condition', e.currentTarget.value)
                        }
                      />
                    </label>
                    <div className="d-form-row">
                      <label className="d-field">
                        研究日程
                        <Select
                          id="discovery-track-frequency"
                          name="frequency"
                          data-discovery-field="frequency"
                          disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                          value={tDraft.frequency}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('frequency', e.currentTarget.value)
                          }
                        >
                          <option value="daily">每天</option>
                          <option value="weekly">每周五</option>
                        </Select>
                      </label>
                      <label className="d-field">
                        核查时间
                        <input
                          id="discovery-track-time"
                          type="time"
                          name="time"
                          data-discovery-field="time"
                          required
                          disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                          value={tDraft.time}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('time', e.currentTarget.value)
                          }
                        />
                      </label>
                    </div>
                  </>
                ) : null}
              </div>

              <footer>
                {drawer.kind === 'research' && rDraft ? (
                  rDraft.prepared?.state === 'snapshot_ready' && !rDraft.unknown ? (
                    <>
                      <Button
                        variant="secondary"
                        data-discovery-action="research-new"
                        disabled={Boolean(rDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('research-new')}
                      >
                        返回修改
                      </Button>
                      <span className="d-footer-note">提交可能产生模型费用</span>
                      <Button
                        variant="primary"
                        data-discovery-action="execute"
                        disabled={Boolean(rDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('execute')}
                      >
                        {rDraft.busy ? '正在受理…' : '确认并开始研究'}
                      </Button>
                    </>
                  ) : rDraft.prepared || rDraft.unknown ? (
                    <>
                      {rDraft.prepared?.state === 'session_configuration_required' &&
                      !rDraft.unknown ? (
                        <Button
                          variant="primary"
                          data-discovery-action="prepare-resume"
                          disabled={Boolean(rDraft.busy)}
                          onClick={() => props.onDiscoveryAction?.('prepare-resume')}
                        >
                          继续完成准备
                        </Button>
                      ) : null}
                      <Button
                        variant="secondary"
                        data-discovery-action="handoff-status"
                        disabled={Boolean(rDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('handoff-status')}
                      >
                        查询原交接状态
                      </Button>
                    </>
                  ) : (
                    <>
                      <span className="d-footer-note">这一步不调用模型</span>
                      <Button
                        type="submit"
                        variant="primary"
                        disabled={Boolean(
                          rDraft.busy || !rDraft.selectionReady || rDraft.selectionLoading,
                        )}
                      >
                        {rDraft.busy ? '核对并冻结中…' : '冻结资料，准备研究'}
                      </Button>
                    </>
                  )
                ) : drawer.kind === 'tracking' && tDraft ? (
                  tDraft.unknown ? (
                    <Button
                      variant="secondary"
                      data-discovery-action="track-status"
                      disabled={Boolean(tDraft.busy)}
                      onClick={() => props.onDiscoveryAction?.('track-status')}
                    >
                      查询跟踪状态
                    </Button>
                  ) : tDraft.saved ? (
                    <>
                      <Button
                        variant="secondary"
                        data-discovery-action="tracking-new"
                        disabled={Boolean(tDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('tracking-new')}
                      >
                        另建草稿
                      </Button>
                      <Button
                        variant={tDraft.saved.enabled ? 'secondary' : 'primary'}
                        data-discovery-action={
                          tDraft.saved.enabled ? 'track-disable' : 'track-enable'
                        }
                        disabled={Boolean(tDraft.busy)}
                        onClick={() =>
                          props.onDiscoveryAction?.(
                            tDraft.saved?.enabled ? 'track-disable' : 'track-enable',
                          )
                        }
                      >
                        {tDraft.saved.enabled ? '暂停跟踪' : '单独开启跟踪'}
                      </Button>
                    </>
                  ) : (
                    <>
                      <span className="d-footer-note">保存后仍为未开启</span>
                      <Button
                        type="submit"
                        variant="primary"
                        disabled={Boolean(
                          tDraft.busy ||
                            discovery.tracksAvailable === false ||
                            !tDraft.selectionReady ||
                            tDraft.selectionLoading,
                        )}
                      >
                        {tDraft.busy ? '保存中…' : '保存跟踪草稿'}
                      </Button>
                    </>
                  )
                ) : (
                  <Button
                    variant="secondary"
                    data-discovery-close=""
                    data-discovery-action="close"
                    onClick={() => props.onDiscoveryAction?.('close')}
                  >
                    关闭
                  </Button>
                )}
              </footer>
            </form>
          </aside>
        </div>
      ) : null}
    </div>
  );
}

export function IntelNewsWorkspace({ props }: { props: IntelWorkspaceProps }) {
  return <DiscoveryWorkspaceView props={props} />;
}
