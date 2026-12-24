import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  GlassModal,
  StateView,
  StatusBanner,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import { handoffToFinGPT } from './intel/intel-handoffs';
import { buildDiscoveryAssetHref, safeExternalProps } from './intel/intel-shared';
import './styles/news-center.css';

export interface NewsCenterReport {
  src: string;
  ts: number;
  title: string;
  url: string;
}

export interface NewsCenterMatchedAsset {
  symbol: string;
  name: string;
}

export interface NewsCenterLogicTheme {
  slug: string;
  name: string;
}

export interface NewsCenterAssetStat {
  symbol: string;
  name: string;
  hits: number;
}

export interface NewsCenterEvent {
  id: string;
  ts: number;
  first: number;
  title: string;
  titleEn?: string;
  text: string;
  url: string;
  src: string;
  datahubSource?: string;
  cats: string[];
  cat: string;
  score: number;
  important: boolean;
  flag: number;
  notes: string[];
  sources: string[];
  n: number;
  heat: number;
  rising: boolean;
  isNew: boolean;
  reports: NewsCenterReport[];
  matched_holdings?: NewsCenterMatchedAsset[];
  matched_watchlist?: NewsCenterMatchedAsset[];
  matched_assets?: string[];
  matched_asset_names?: Record<string, string>;
  matched_logic_themes?: NewsCenterLogicTheme[];
}

export interface NewsCenterDigestItem {
  id: string;
  title: string;
  ts: number;
  sources: string[];
  url: string;
}

export interface NewsCenterSourceStatus {
  id: string;
  name: string;
  tier: number;
  ok: boolean | null;
  count: number;
  error: string;
  every: number;
  datahubSource?: string;
  datahubDataset?: string;
}

export interface NewsCenterFeed {
  asOf: string;
  total: number;
  raw: number;
  today: number;
  todayImportant: number;
  cats: Array<{ cat: string; n: number }>;
  events: NewsCenterEvent[];
  hot: NewsCenterEvent[];
  trend: Array<{ cat: string; n: number; prev: number }>;
  words: Array<{ w: string; v: number }>;
  digest: Record<string, NewsCenterDigestItem[]>;
  sources: NewsCenterSourceStatus[];
  holdings_stats?: NewsCenterAssetStat[];
  watchlist_stats?: NewsCenterAssetStat[];
}

export interface LogicHandoffInput {
  title: string;
  text: string;
  source_label?: string;
  evidence_tier?: 'L0' | 'L1' | 'L2';
  doc_date?: string;
  target_symbol?: string;
  target_theme_slug?: string;
}

export interface TranslationResult {
  translated_title: string;
  translated_text: string;
  status: 'ok' | 'unconfigured' | 'rate_limited' | 'unavailable';
}

export const INSTITUTE_MACRO_BUCKETS = ['宏观', '地缘政策', '策略市场'] as const;
export const INSTITUTE_INDUSTRY_BUCKETS = [
  '大科技',
  '制造新能源',
  '医药',
  '能源基建',
  '大消费',
  '金融地产',
] as const;
export const INSTITUTE_GLOBAL_BUCKETS = ['海外'] as const;

export const INSTITUTE_BUCKET_GROUPS: ReadonlyArray<{
  label: string;
  items: ReadonlyArray<InstituteBucket>;
}> = [
  { label: '总量', items: INSTITUTE_MACRO_BUCKETS },
  { label: '产业', items: INSTITUTE_INDUSTRY_BUCKETS },
  { label: '全球', items: INSTITUTE_GLOBAL_BUCKETS },
];

export const INSTITUTE_BUCKET_ORDER = [
  ...INSTITUTE_MACRO_BUCKETS,
  ...INSTITUTE_INDUSTRY_BUCKETS,
  ...INSTITUTE_GLOBAL_BUCKETS,
] as const;

export type InstituteBucket = (typeof INSTITUTE_BUCKET_ORDER)[number];

const FINE_CAT_TO_INSTITUTE_BUCKET: Record<string, InstituteBucket> = {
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

export function mapNewsEventToBuckets(ev: Pick<NewsCenterEvent, 'cats' | 'cat'>): InstituteBucket[] {
  const buckets: InstituteBucket[] = [];
  const seen = new Set<InstituteBucket>();
  const rawCats = ev.cats?.length ? ev.cats : ev.cat ? [ev.cat] : [];
  for (const c of rawCats) {
    const mapped = FINE_CAT_TO_INSTITUTE_BUCKET[c];
    if (mapped && !seen.has(mapped)) {
      seen.add(mapped);
      buckets.push(mapped);
    }
  }
  if (!buckets.length) buckets.push('策略市场');
  return buckets;
}

export interface FlashFeedSummary {
  total: number;
  importantCount: number;
  portfolioCount: number;
  bucketCounts: Record<string, number>;
  holdings: NewsCenterAssetStat[];
  watchlist: NewsCenterAssetStat[];
  asOf: string;
}

function formatHM(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '--:--';
  return new Date(ts).toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Shanghai',
  });
}

function formatDateTime(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '--';
  return new Date(ts).toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Shanghai',
  });
}

function formatMD(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '--';
  return new Date(ts).toLocaleDateString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    timeZone: 'Asia/Shanghai',
  });
}

function dayKey(ts: number): string {
  if (!Number.isFinite(ts) || ts <= 0) return '';
  return new Date(ts).toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' });
}

function shortAssetCode(symbol: string): string {
  const up = String(symbol || '').trim().toUpperCase();
  if (!up) return '';
  return up.split('.')[0] || up;
}

function isPortfolioHit(ev: NewsCenterEvent): boolean {
  return (ev.matched_holdings?.length || 0) > 0 || (ev.matched_watchlist?.length || 0) > 0;
}

function primaryTargetSymbol(ev: NewsCenterEvent): string | undefined {
  return (
    ev.matched_holdings?.[0]?.symbol ||
    ev.matched_watchlist?.[0]?.symbol ||
    ev.matched_assets?.[0] ||
    undefined
  );
}

function isOverseasEnglishEvent(ev: NewsCenterEvent): boolean {
  if (ev.titleEn && ev.titleEn.trim().length > 0) return true;
  const sample = `${ev.title || ''} ${ev.text || ''}`;
  const latin = (sample.match(/[A-Za-z]/g) || []).length;
  const cjk = (sample.match(/[\u4e00-\u9fff]/g) || []).length;
  return latin >= 16 && latin > cjk * 3;
}

function isRedundantExcerpt(title: string, text: string): boolean {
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

function buildFinGPTNewsPrompt(ev: NewsCenterEvent): string {
  const holdings = (ev.matched_holdings || []).map((h) => `${h.name}(${h.symbol})`);
  const watchlist = (ev.matched_watchlist || []).map((w) => `${w.name}(${w.symbol})`);
  const themes = (ev.matched_logic_themes || []).map((t) => t.name);
  const meta = [
    ev.sources.length ? `来源：${ev.sources.join('、')}` : ev.src ? `来源：${ev.src}` : '',
    ev.ts ? `时间：${formatDateTime(ev.ts)}` : '',
    ev.cats.length ? `分类：${ev.cats.slice(0, 3).join(' / ')}` : '',
  ]
    .filter(Boolean)
    .join(' | ');
  const parts = [
    '请基于最新市场与基本面证据，对以下实时资讯做买方投研解读（核心增量事实、影响传导链、受益与承压方向、证伪点与后续跟踪指标）：',
    `标题：${ev.title}`,
  ];
  if (ev.titleEn && ev.titleEn !== ev.title) {
    parts.push(`英文原题：${ev.titleEn}`);
  }
  if (ev.text && ev.text !== ev.title) {
    parts.push(`正文摘要：${ev.text}`);
  }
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

export function handoffNewsToFinGPT(ev: NewsCenterEvent): void {
  handoffToFinGPT({
    prompt: buildFinGPTNewsPrompt(ev),
    title: ev.title || '实时资讯',
    toastPrefix: '准备带入 FinGPT',
  });
}

function buildLogicPayload(ev: NewsCenterEvent): LogicHandoffInput {
  return {
    title: ev.title,
    text:
      [
        ev.text && ev.text !== ev.title ? ev.text : '',
        ev.titleEn && ev.titleEn !== ev.title ? `英文原题：${ev.titleEn}` : '',
        ev.sources.length ? `多源出处：${ev.sources.join(' · ')}` : '',
        ev.url ? `原文：${ev.url}` : '',
      ]
        .filter(Boolean)
        .join('\n\n') || ev.title,
    source_label: ev.sources.join(' · ') || ev.src || '实时资讯',
    evidence_tier: 'L2',
    doc_date: dayKey(ev.ts),
    target_symbol: primaryTargetSymbol(ev),
    target_theme_slug: ev.matched_logic_themes?.[0]?.slug || undefined,
  };
}

function buildRelatedResearchHref(ev: NewsCenterEvent): string {
  const symbol = primaryTargetSymbol(ev);
  const keyword =
    ev.matched_holdings?.[0]?.name ||
    ev.matched_watchlist?.[0]?.name ||
    symbol ||
    ev.matched_logic_themes?.[0]?.name ||
    ev.cat ||
    '';
  if (!keyword) return '#/intel/search?kind=research';
  return `#/intel/search?kind=research&q=${encodeURIComponent(keyword)}`;
}

function translationStatusMessage(status: TranslationResult['status']): string {
  if (status === 'unconfigured') {
    return '尚未配置页面轻量辅助模型（可前往 设置 → 模型服务 配置），当前保留英文原文。';
  }
  if (status === 'rate_limited') {
    return '翻译模型暂遇限流，请稍后再试，当前保留英文原文。';
  }
  return '翻译服务暂不可用，当前保留英文原文。';
}

function resolveExplicitAssetName(
  sym: string,
  event: Pick<NewsCenterEvent, 'matched_asset_names' | 'title' | 'text'>,
): string {
  const up = sym.trim().toUpperCase();
  const base = shortAssetCode(up);
  const direct =
    event.matched_asset_names?.[sym] ||
    event.matched_asset_names?.[up] ||
    event.matched_asset_names?.[base];
  if (direct && direct.trim()) return direct.trim();
  if (base.length >= 4 && /^\d+$/.test(base)) {
    const hay = `${event.title || ''} ${event.text || ''}`;
    const re = new RegExp(`([\\u4e00-\\u9fffA-Za-z]{2,8})\\s*[（(]\\s*${base}(?:\\.[A-Z]{2})?\\s*[）)]`);
    const m = hay.match(re);
    if (m?.[1]) {
      const cleaned = m[1].replace(/^(?:公司|公告|证券|股份|集团|称|获|向|对|为|与|及|等)+/, '').trim();
      if (cleaned.length >= 2) return cleaned;
    }
  }
  return '';
}

function hasEventEntityChips(event: NewsCenterEvent): boolean {
  return (
    (event.matched_holdings?.length || 0) > 0 ||
    (event.matched_watchlist?.length || 0) > 0 ||
    (event.matched_assets?.length || 0) > 0 ||
    (event.matched_logic_themes?.length || 0) > 0
  );
}

function EventEntityChips({
  event,
  compact = false,
}: {
  event: NewsCenterEvent;
  compact?: boolean;
}) {
  const holdings = event.matched_holdings || [];
  const watchlist = event.matched_watchlist || [];
  const themes = event.matched_logic_themes || [];
  const seen = new Set<string>();
  for (const h of holdings) {
    seen.add(h.symbol.toUpperCase());
    seen.add(shortAssetCode(h.symbol));
  }
  for (const w of watchlist) {
    seen.add(w.symbol.toUpperCase());
    seen.add(shortAssetCode(w.symbol));
  }
  const extraAssets = (event.matched_assets || []).filter((sym) => {
    const up = sym.trim().toUpperCase();
    const base = shortAssetCode(up);
    if (!up || seen.has(up) || seen.has(base)) return false;
    seen.add(up);
    seen.add(base);
    return true;
  });

  if (!holdings.length && !watchlist.length && !extraAssets.length && !themes.length) {
    return null;
  }

  return (
    <div
      className="rwb-news-stock-row"
      data-nc-entities={event.id}
      onClick={(e) => e.stopPropagation()}
    >
      {holdings.map((h) => (
        <a
          key={`hold-${h.symbol}`}
          href={buildDiscoveryAssetHref(h.symbol, 'stock', 'overview')}
          className="rwb-news-stock-chip is-holding"
          data-nc-chip="holding"
          data-tooltip={`当前持仓 · 点击进入 ${h.symbol} F9`}
        >
          <span>持仓 · {h.name}</span>
          <span className="rwb-nc-entity-code">{shortAssetCode(h.symbol)}</span>
        </a>
      ))}
      {watchlist.map((w) => (
        <a
          key={`wl-${w.symbol}`}
          href={buildDiscoveryAssetHref(w.symbol, 'stock', 'overview')}
          className="rwb-news-stock-chip is-watch"
          data-nc-chip="watchlist"
          data-tooltip={`自选股 · 点击进入 ${w.symbol} F9`}
        >
          <span>自选 · {w.name}</span>
          <span className="rwb-nc-entity-code">{shortAssetCode(w.symbol)}</span>
        </a>
      ))}
      {extraAssets.slice(0, compact ? 3 : 6).map((sym) => {
        const assetName = resolveExplicitAssetName(sym, event);
        const codeLabel = shortAssetCode(sym);
        return (
          <a
            key={`asset-${sym}`}
            href={buildDiscoveryAssetHref(sym, 'stock', 'overview')}
            className="rwb-news-stock-chip is-asset"
            data-nc-chip="asset"
            data-tooltip={assetName ? `${assetName} (${sym}) · 点击进入 F9` : `点击进入 ${sym} 资产 F9`}
          >
            {assetName ? (
              <>
                <span>{assetName}</span>
                <span className="rwb-nc-entity-code">{codeLabel}</span>
              </>
            ) : (
              <span className="rwb-nc-entity-code">{sym}</span>
            )}
          </a>
        );
      })}
      {themes.slice(0, compact ? 2 : 4).map((t) => (
        <a
          key={`theme-${t.slug}`}
          href={`#/frameworks/themes?theme=${encodeURIComponent(t.slug)}`}
          className="rwb-news-theme-chip"
          data-nc-chip="logic-theme"
          data-tooltip={`Logic OS 活跃主线：${t.name}`}
        >
          <span>主线 · {t.name}</span>
        </a>
      ))}
    </div>
  );
}

function NewsFeedCard({
  event,
  selected,
  onSelectBucket,
  onOpenReader,
  onSendLogic,
}: {
  event: NewsCenterEvent;
  selected: boolean;
  onSelectBucket: (bucket: string) => void;
  onOpenReader: (ev: NewsCenterEvent) => void;
  onSendLogic: (payload: LogicHandoffInput) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const buckets = mapNewsEventToBuckets(event);
  const primaryBucket = buckets[0];
  const primarySource = event.sources[0] || event.src || '快讯';
  const isCls = primarySource.includes('财联社');
  const hasHolding = (event.matched_holdings?.length || 0) > 0;
  const isTranslated = Boolean(event.titleEn && event.titleEn.trim() && event.titleEn !== event.title);
  const showExcerpt = !isRedundantExcerpt(event.title, event.text);
  const hasChips = hasEventEntityChips(event);

  const actionsEl = (
    <div
      className="rwb-nc-card-actions rwb-opinion-actions rwb-hover-actions"
      onClick={(e) => e.stopPropagation()}
    >
      <button
        type="button"
        className="d-text-button"
        data-nc-action="logic"
        data-logic-intake-handoff={event.id}
        aria-label="送入逻辑拆解（Logic OS）"
        data-tooltip="送入逻辑拆解（Logic OS）"
        onClick={() => onSendLogic(buildLogicPayload(event))}
      >
        入逻辑库
      </button>
      <button
        type="button"
        className="d-text-button is-primary-text"
        data-nc-action="fingpt"
        onClick={() => handoffNewsToFinGPT(event)}
      >
        AI 解读
      </button>
    </div>
  );

  return (
    <article
      className={`rwb-news-card${selected ? ' is-selected' : ''}${hasHolding ? ' is-holding-hit' : ''}${hasChips ? '' : ' is-chipless'}`}
      data-nc-event-id={event.id}
      onClick={() => onOpenReader(event)}
    >
      <div className="rwb-news-card-meta">
        <time className="rwb-news-clock" data-tooltip={formatDateTime(event.ts)}>
          {formatHM(event.ts)}
        </time>
        <span className={`rwb-news-source-tag${isCls ? ' is-cls' : ''}`}>
          {primarySource}
        </span>
        <button
          type="button"
          className="rwb-news-sector-tag rwb-nc-bucket-btn"
          onClick={(e) => {
            e.stopPropagation();
            onSelectBucket(primaryBucket);
          }}
        >
          {primaryBucket}
        </button>
        {event.important ? <span className="rwb-news-priority-tag">重点</span> : null}
        {event.rising ? <span className="rwb-nc-tag is-rising">上升</span> : null}
        {event.sources.length > 1 ? (
          <span
            className="rwb-nc-tag is-src-count"
            data-tooltip={event.sources.join(' · ')}
          >
            {event.sources.length} 源
          </span>
        ) : null}
        {isTranslated ? (
          <span className="rwb-nc-tag is-translated" data-tooltip={`英文原题：${event.titleEn}`}>
            译
          </span>
        ) : null}
        {event.reports.length > 0 ? (
          <button
            type="button"
            className="d-text-button rwb-nc-cluster-toggle"
            onClick={(e) => {
              e.stopPropagation();
              setExpanded((v) => !v);
            }}
          >
            {expanded ? '收起报道' : `另有 ${event.reports.length} 条报道`}
          </button>
        ) : null}
        {!hasChips ? actionsEl : null}
      </div>

      <h3
        className="rwb-news-card-title"
        data-tooltip={event.titleEn || undefined}
      >
        {event.title}
      </h3>

      {showExcerpt ? <p className="rwb-news-card-excerpt">{event.text}</p> : null}

      {hasChips ? (
        <div className="rwb-news-card-foot">
          <EventEntityChips event={event} compact />
          {actionsEl}
        </div>
      ) : null}

      {expanded && event.reports.length > 0 ? (
        <div
          className="rwb-nc-more-reports"
          onClick={(e) => e.stopPropagation()}
        >
          {event.reports.map((rep, idx) => {
            const safe = sanitizeHref(rep.url);
            return safe ? (
              <a
                key={`${event.id}-rep-${idx}`}
                href={safe}
                {...safeExternalProps(safe)}
                className="rwb-nc-more-report-link"
              >
                <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                <span className="rwb-nc-more-report-src">{rep.src}</span>
                <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
                  {rep.title}
                </span>
              </a>
            ) : (
              <div key={`${event.id}-rep-${idx}`} className="rwb-nc-more-report-link">
                <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                <span className="rwb-nc-more-report-src">{rep.src}</span>
                <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
                  {rep.title}
                </span>
              </div>
            );
          })}
        </div>
      ) : null}
    </article>
  );
}

export interface AlphaDeskNewsCenterProps {
  onSendLogic: (payload: LogicHandoffInput) => void;
  initialQuery?: string;
  query?: string;
  onQueryChange?: (next: string) => void;
  selectedGroup?: string;
  onSelectedGroupChange?: (next: string) => void;
  refreshSignal?: number;
  onRefreshingChange?: (refreshing: boolean) => void;
  onFeedSummary?: (summary: FlashFeedSummary) => void;
}

export function AlphaDeskNewsCenter({
  onSendLogic,
  initialQuery = '',
  query: controlledQuery,
  onQueryChange,
  selectedGroup: controlledGroup,
  onSelectedGroupChange,
  refreshSignal = 0,
  onRefreshingChange,
  onFeedSummary,
}: AlphaDeskNewsCenterProps) {
  const [feed, setFeed] = useState<NewsCenterFeed | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [uncontrolledGroup, setUncontrolledGroup] = useState('全部');
  const [uncontrolledQuery, setUncontrolledQuery] = useState(initialQuery);
  const [rightCardTab, setRightCardTab] = useState<'hot' | 'digest'>('hot');
  const [visibleLimit, setVisibleLimit] = useState(60);
  const [readerEvent, setReaderEvent] = useState<NewsCenterEvent | null>(null);
  const [copied, setCopied] = useState(false);
  const [translatingId, setTranslatingId] = useState<string | null>(null);
  const [translations, setTranslations] = useState<Record<string, TranslationResult>>({});
  const abortRef = useRef<AbortController | null>(null);
  const translateAbortRef = useRef<AbortController | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const lastRefreshSignalRef = useRef(refreshSignal);

  const selectedGroup = controlledGroup !== undefined ? controlledGroup : uncontrolledGroup;
  const setSelectedGroup = useCallback(
    (next: string) => {
      if (controlledGroup === undefined) setUncontrolledGroup(next);
      onSelectedGroupChange?.(next);
      setVisibleLimit(60);
    },
    [controlledGroup, onSelectedGroupChange],
  );

  const query = controlledQuery !== undefined ? controlledQuery : uncontrolledQuery;
  const setQuery = useCallback(
    (next: string) => {
      if (controlledQuery === undefined) setUncontrolledQuery(next);
      onQueryChange?.(next);
      setVisibleLimit(60);
    },
    [controlledQuery, onQueryChange],
  );

  useEffect(() => {
    onRefreshingChange?.(refreshing);
  }, [refreshing, onRefreshingChange]);

  const loadFeed = useCallback(
    async (forceRefresh = false, silent = false) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      if (forceRefresh) {
        setRefreshing(true);
      } else if (!silent) {
        setLoading(true);
      }
      try {
        const resp = await fetch(
          `/api/research/discovery/news-center?refresh=${forceRefresh ? 'true' : 'false'}`,
          {
            credentials: 'same-origin',
            signal: controller.signal,
          },
        );
        if (!resp.ok) {
          let msg = `HTTP ${resp.status}`;
          try {
            const errJson = await resp.json();
            if (errJson?.detail?.message) msg = String(errJson.detail.message);
            else if (typeof errJson?.detail === 'string') msg = errJson.detail;
          } catch {
            // keep HTTP status message
          }
          throw new Error(msg);
        }
        const data = (await resp.json()) as NewsCenterFeed;
        if (controller.signal.aborted) return;
        setFeed(data);
        setError('');
        const bucketCounts: Record<string, number> = {};
        let importantCount = 0;
        let portfolioCount = 0;
        for (const ev of data.events || []) {
          if (ev.important) importantCount += 1;
          if (isPortfolioHit(ev)) portfolioCount += 1;
          for (const b of mapNewsEventToBuckets(ev)) {
            bucketCounts[b] = (bucketCounts[b] || 0) + 1;
          }
        }
        onFeedSummary?.({
          total: (data.events || []).length,
          importantCount,
          portfolioCount,
          bucketCounts,
          holdings: data.holdings_stats || [],
          watchlist: data.watchlist_stats || [],
          asOf: data.asOf || '',
        });
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') return;
        setError((err as Error)?.message || '实时资讯加载失败，请稍后重试');
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [onFeedSummary],
  );

  useEffect(() => {
    void loadFeed(false, false);
    const timer = window.setInterval(() => {
      void loadFeed(false, true);
    }, 60_000);
    return () => {
      window.clearInterval(timer);
      abortRef.current?.abort();
      translateAbortRef.current?.abort();
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, [loadFeed]);

  useEffect(() => {
    if (refreshSignal !== lastRefreshSignalRef.current) {
      lastRefreshSignalRef.current = refreshSignal;
      void loadFeed(true, true);
    }
  }, [refreshSignal, loadFeed]);

  const eventsById = useMemo(() => {
    const map = new Map<string, NewsCenterEvent>();
    for (const ev of feed?.events || []) map.set(ev.id, ev);
    for (const ev of feed?.hot || []) if (!map.has(ev.id)) map.set(ev.id, ev);
    return map;
  }, [feed]);

  const { bucketCounts, importantCount, portfolioCount } = useMemo(() => {
    const counts: Record<string, number> = {};
    let imp = 0;
    let port = 0;
    for (const ev of feed?.events || []) {
      if (ev.important) imp += 1;
      if (isPortfolioHit(ev)) port += 1;
      for (const b of mapNewsEventToBuckets(ev)) {
        counts[b] = (counts[b] || 0) + 1;
      }
    }
    return { bucketCounts: counts, importantCount: imp, portfolioCount: port };
  }, [feed]);

  const filteredEvents = useMemo(() => {
    const kw = query.trim().toLowerCase();
    return (feed?.events || []).filter((ev) => {
      if (selectedGroup === '__priority__') {
        if (!ev.important) return false;
      } else if (selectedGroup === '__portfolio__') {
        if (!isPortfolioHit(ev)) return false;
      } else if (selectedGroup !== '全部') {
        const buckets = mapNewsEventToBuckets(ev);
        if (!buckets.includes(selectedGroup as InstituteBucket) && !ev.cats.includes(selectedGroup)) {
          return false;
        }
      }
      if (kw) {
        const assetHay = [
          ...(ev.matched_holdings || []).map((h) => `${h.name} ${h.symbol}`),
          ...(ev.matched_watchlist || []).map((w) => `${w.name} ${w.symbol}`),
          ...(ev.matched_assets || []),
          ...(ev.matched_logic_themes || []).map((t) => t.name),
        ].join(' ');
        const hay = `${ev.title} ${ev.titleEn || ''} ${ev.text} ${ev.sources.join(' ')} ${assetHay}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [feed, selectedGroup, query]);

  const groupedByDay = useMemo(() => {
    const groups: Array<[string, NewsCenterEvent[]]> = [];
    for (const ev of filteredEvents.slice(0, visibleLimit)) {
      const key = dayKey(ev.ts);
      const last = groups[groups.length - 1];
      if (last && last[0] === key) {
        last[1].push(ev);
      } else {
        groups.push([key, [ev]]);
      }
    }
    return groups;
  }, [filteredEvents, visibleLimit]);

  const readerIdx = useMemo(() => {
    if (!readerEvent) return -1;
    return filteredEvents.findIndex((e) => e.id === readerEvent.id);
  }, [filteredEvents, readerEvent]);

  const prevReaderEvent = readerIdx > 0 ? filteredEvents[readerIdx - 1] : null;
  const nextReaderEvent =
    readerIdx >= 0 && readerIdx + 1 < filteredEvents.length
      ? filteredEvents[readerIdx + 1]
      : null;

  // Keyboard ArrowUp / ArrowDown prev/next navigation + Escape close in Reader Drawer
  useEffect(() => {
    if (!readerEvent) return;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const inEditable = Boolean(
        target &&
          (target.tagName === 'INPUT' ||
            target.tagName === 'TEXTAREA' ||
            target.tagName === 'SELECT' ||
            target.isContentEditable),
      );
      if (event.key === 'Escape') {
        event.preventDefault();
        setReaderEvent(null);
        setCopied(false);
        return;
      }
      if (inEditable) return;
      if (event.key === 'ArrowUp' && prevReaderEvent) {
        event.preventDefault();
        setReaderEvent(prevReaderEvent);
        setCopied(false);
      } else if (event.key === 'ArrowDown' && nextReaderEvent) {
        event.preventDefault();
        if (readerIdx + 1 >= visibleLimit) {
          setVisibleLimit((n) => n + 60);
        }
        setReaderEvent(nextReaderEvent);
        setCopied(false);
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [readerEvent, prevReaderEvent, nextReaderEvent, readerIdx, visibleLimit]);

  const handleResetFilters = () => {
    setSelectedGroup('全部');
    setQuery('');
    setVisibleLimit(60);
  };

  const handleOpenDigestItem = (item: NewsCenterDigestItem) => {
    const found = eventsById.get(item.id);
    if (found) {
      setReaderEvent(found);
      return;
    }
    setReaderEvent({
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
    });
  };

  const handleCopyReader = () => {
    if (!readerEvent || typeof navigator === 'undefined' || !navigator.clipboard) return;
    const translated = translations[readerEvent.id];
    const titleOut =
      translated?.status === 'ok' && translated.translated_title
        ? translated.translated_title
        : readerEvent.title;
    const bodyOut =
      translated?.status === 'ok' && translated.translated_text
        ? translated.translated_text
        : readerEvent.text && readerEvent.text !== readerEvent.title
          ? readerEvent.text
          : '';
    const parts = [titleOut];
    if (bodyOut) parts.push(bodyOut);
    const meta = [readerEvent.sources.join(' · '), formatDateTime(readerEvent.ts)]
      .filter(Boolean)
      .join(' · ');
    if (meta) parts.push(meta);
    const url = sanitizeHref(readerEvent.url);
    if (url) parts.push(url);
    void navigator.clipboard.writeText(parts.join('\n\n')).then(() => {
      setCopied(true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopied(false), 1400);
    });
  };

  const handleTranslateReader = async (ev: NewsCenterEvent) => {
    if (translatingId === ev.id) return;
    translateAbortRef.current?.abort();
    const controller = new AbortController();
    translateAbortRef.current = controller;
    setTranslatingId(ev.id);
    try {
      const resp = await fetch('/api/research/discovery/news-center/translate', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          title: (ev.titleEn || ev.title || '').slice(0, 500),
          text: (ev.text || '').slice(0, 6000),
        }),
        signal: controller.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = (await resp.json()) as TranslationResult;
      if (controller.signal.aborted) return;
      setTranslations((prev) => ({ ...prev, [ev.id]: data }));
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return;
      setTranslations((prev) => ({
        ...prev,
        [ev.id]: {
          translated_title: '',
          translated_text: '',
          status: 'unavailable',
        },
      }));
    } finally {
      if (!controller.signal.aborted) setTranslatingId(null);
    }
  };

  if (loading && !feed) {
    return (
      <div className="rwb-nc-shell" data-news-center="true" data-nc-layout="institute-rail">
        <nav className="rwb-nc-rail" aria-label="实时资讯分类" aria-hidden="true">
          {[0, 1, 2, 3, 4, 5, 6].map((idx) => (
            <span key={idx} className="rwb-skel rwb-skel-tab is-wide" />
          ))}
        </nav>
        <section className="rwb-news-main" aria-label="实时资讯流">
          <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载实时资讯">
            {[0, 1, 2, 3, 4].map((idx) => (
              <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                <div className="rwb-news-skeleton-meta">
                  <span className="rwb-skel rwb-skel-clock" />
                  <span className="rwb-skel rwb-skel-badge" />
                  <span className="rwb-skel rwb-skel-badge is-short" />
                </div>
                <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                <div className="rwb-skel rwb-skel-line" />
              </div>
            ))}
          </div>
        </section>
        <aside className="rwb-news-sidebar" aria-label="重点排行与持仓自选">
          <section className="rwb-news-side-card">
            <h2 className="rwb-news-side-title">重点高热 Top 8</h2>
            <div className="rwb-news-skeleton-side" aria-hidden="true">
              {[0, 1, 2, 3, 4, 5].map((idx) => (
                <div key={idx} className="rwb-news-skeleton-rank">
                  <span className="rwb-skel rwb-skel-num" />
                  <span className={`rwb-skel rwb-skel-rank-bar is-w${(idx % 3) + 1}`} />
                </div>
              ))}
            </div>
          </section>
        </aside>
      </div>
    );
  }

  if (error && !feed) {
    return (
      <div className="rwb-nc" data-news-center="true" data-nc-layout="institute-rail">
        <StateView
          variant="error"
          title="实时资讯暂不可用"
          action={
            <Button variant="primary" onClick={() => void loadFeed(true, false)}>
              重试
            </Button>
          }
        >
          <p>{error}</p>
        </StateView>
      </div>
    );
  }

  if (!feed) return null;

  const todayStr = dayKey(Date.now());
  const allSourcesFailed =
    feed.sources.length > 0 && feed.sources.every((s) => s.ok === false);
  const holdingsStats = feed.holdings_stats || [];
  const watchlistStats = feed.watchlist_stats || [];
  const hasPortfolioStats = holdingsStats.length > 0 || watchlistStats.length > 0;
  const digestFlat: Array<NewsCenterDigestItem & { catName: string }> = [];
  for (const [catName, items] of Object.entries(feed.digest || {})) {
    for (const item of items) {
      if (digestFlat.length < 10) digestFlat.push({ ...item, catName });
    }
  }

  const readerUrl = readerEvent ? sanitizeHref(readerEvent.url) : undefined;
  const readerTranslation = readerEvent ? translations[readerEvent.id] : undefined;
  const readerIsEnglish = readerEvent ? isOverseasEnglishEvent(readerEvent) : false;

  return (
    <div className="rwb-nc" data-news-center="true" data-nc-layout="institute-rail">
      {error ? (
        <StatusBanner tone="warning">
          后台刷新失败（{error}），当前展示最近一次有效聚合快照。
        </StatusBanner>
      ) : allSourcesFailed ? (
        <StatusBanner tone="warning">
          上游实时源本轮均未返回新数据，当前展示缓存快照；可点击右上角刷新重试。
        </StatusBanner>
      ) : null}

      <span className="sr-only" data-discovery-freshness="">
        更新 {formatHM(Date.parse(feed.asOf))}
      </span>

      {/* Lightweight Narrow 13-Category Institute Rail + Wide Main Feed + Sleek Right Sidebar */}
      <div className="rwb-nc-shell">
        <nav className="rwb-nc-rail" aria-label="实时资讯分类" data-nc-institute-rail="true">
          <button
            type="button"
            aria-pressed={selectedGroup === '全部'}
            data-discovery-action="view"
            data-id="news"
            className={`rwb-nc-rail-item${selectedGroup === '全部' ? ' is-active' : ''}`}
            onClick={() => setSelectedGroup('全部')}
          >
            <span>全部</span>
            <span className="rwb-nc-rail-cnt">{feed.events.length}</span>
          </button>
          <button
            type="button"
            aria-pressed={selectedGroup === '__portfolio__'}
            data-nc-cat="portfolio"
            className={`rwb-nc-rail-item${selectedGroup === '__portfolio__' ? ' is-active' : ''}`}
            onClick={() => setSelectedGroup('__portfolio__')}
          >
            <span>持仓与自选</span>
            <span className="rwb-nc-rail-cnt">{portfolioCount}</span>
          </button>
          <button
            type="button"
            aria-pressed={selectedGroup === '__priority__'}
            data-nc-cat="priority"
            className={`rwb-nc-rail-item${selectedGroup === '__priority__' ? ' is-active' : ''}`}
            onClick={() => setSelectedGroup('__priority__')}
          >
            <span>重点</span>
            <span className="rwb-nc-rail-cnt is-important">{importantCount}</span>
          </button>

          {INSTITUTE_BUCKET_GROUPS.map((group) => (
            <React.Fragment key={group.label}>
              <div className="rwb-nc-rail-group">{group.label}</div>
              {group.items.map((bucket) => (
                <button
                  key={bucket}
                  type="button"
                  aria-pressed={selectedGroup === bucket}
                  data-sector={bucket}
                  className={`rwb-nc-rail-item${selectedGroup === bucket ? ' is-active' : ''}`}
                  onClick={() => setSelectedGroup(bucket)}
                >
                  <span>{bucket}</span>
                  <span className="rwb-nc-rail-cnt">{bucketCounts[bucket] || 0}</span>
                </button>
              ))}
            </React.Fragment>
          ))}
        </nav>

        <section className="rwb-news-main" aria-label="实时资讯流">
          {groupedByDay.length > 0 ? (
            <div className="rwb-news-feed">
              {groupedByDay.map(([day, list], gIdx) => (
                <React.Fragment key={day}>
                  {gIdx > 0 || day !== todayStr ? (
                    <div className="rwb-nc-day-divider">
                      {day === todayStr ? '今天' : formatMD(Date.parse(`${day}T12:00:00+08:00`))} ·{' '}
                      {day}
                    </div>
                  ) : null}
                  {list.map((ev) => (
                    <NewsFeedCard
                      key={ev.id}
                      event={ev}
                      selected={readerEvent?.id === ev.id}
                      onSelectBucket={setSelectedGroup}
                      onOpenReader={setReaderEvent}
                      onSendLogic={onSendLogic}
                    />
                  ))}
                </React.Fragment>
              ))}

              {filteredEvents.length > visibleLimit ? (
                <button
                  type="button"
                  className="rwb-nc-load-more"
                  onClick={() => setVisibleLimit((n) => n + 60)}
                >
                  加载更多（剩 {filteredEvents.length - visibleLimit} 条）
                </button>
              ) : null}
            </div>
          ) : (
            <StateView
              variant="empty"
              title="暂无匹配的资讯"
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  data-discovery-filter-reset=""
                  onClick={handleResetFilters}
                >
                  重置筛选
                </Button>
              }
            >
              <p>尝试更换关键词，或切换分类查看全部实时资讯。</p>
            </StateView>
          )}
        </section>

        {/* Sleek Right Buy-Side Sidebar (strictly 3 clean cards, natural spacing) */}
        <aside className="rwb-news-sidebar" aria-label="重点排行与持仓自选动态">
          {/* Card 1: 重点高热 Top 8 / 今日要闻 (2-tab toggle, crisp single-line numbered list) */}
          <section className="rwb-news-side-card" data-nc-card="hot-digest">
            <div className="rwb-news-side-head">
              <div className="rwb-nc-side-tabs" role="tablist" aria-label="重点高热与今日要闻">
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightCardTab === 'hot'}
                  className={`rwb-nc-side-tab${rightCardTab === 'hot' ? ' is-active' : ''}`}
                  onClick={() => setRightCardTab('hot')}
                >
                  重点高热 Top 8
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightCardTab === 'digest'}
                  className={`rwb-nc-side-tab${rightCardTab === 'digest' ? ' is-active' : ''}`}
                  onClick={() => setRightCardTab('digest')}
                >
                  今日要闻
                </button>
              </div>
            </div>

            {rightCardTab === 'hot' ? (
              feed.hot.length > 0 ? (
                <ol className="rwb-news-rank-list">
                  {feed.hot.slice(0, 8).map((ev, idx) => (
                    <li key={ev.id} data-nc-hot-rank={idx + 1}>
                      <button
                        type="button"
                        className="rwb-news-rank-btn"
                        onClick={() => setReaderEvent(ev)}
                      >
                        <span className={`rwb-news-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                          {idx + 1}
                        </span>
                        <span
                          className="rwb-news-rank-text rwb-nc-rank-single"
                          data-tooltip={ev.titleEn || ev.title}
                        >
                          {ev.title}
                        </span>
                      </button>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="d-inline-note">暂无高热资讯。</p>
              )
            ) : digestFlat.length > 0 ? (
              <ol className="rwb-news-rank-list">
                {digestFlat.map((item, idx) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      className="rwb-news-rank-btn"
                      onClick={() => handleOpenDigestItem(item)}
                    >
                      <span className={`rwb-news-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                        {idx + 1}
                      </span>
                      <span
                        className="rwb-news-rank-text rwb-nc-rank-single"
                        data-tooltip={`${item.catName} · ${item.title}`}
                      >
                        {item.title}
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="d-inline-note">今日暂无重点要闻。</p>
            )}
          </section>

          {/* Card 2: 持仓与自选动态 (Holdings pinned first, click company to filter, click code for F9) */}
          <section className="rwb-news-side-card" data-nc-card="portfolio">
            <div className="rwb-news-side-head">
              <h2 className="rwb-news-side-title">持仓与自选动态</h2>
              <a className="d-text-button" href="#/assets">
                管理自选
              </a>
            </div>
            {hasPortfolioStats ? (
              <div className="rwb-news-watch-list">
                {holdingsStats.map((h) => {
                  const active = query.trim().toLowerCase() === h.name.toLowerCase();
                  return (
                    <div
                      key={`hold-${h.symbol}`}
                      className={`rwb-news-watch-row has-hits${active ? ' is-active' : ''}`}
                      data-nc-filter-asset={h.symbol}
                      onClick={() => {
                        setQuery(active ? '' : h.name);
                        setSelectedGroup('全部');
                      }}
                    >
                      <div className="rwb-news-watch-link">
                        <span className="rwb-nc-role-holding">持仓</span>
                        <strong>{h.name}</strong>
                        <a
                          href={buildDiscoveryAssetHref(h.symbol, 'stock', 'overview')}
                          className="rwb-nc-watch-code"
                          data-tooltip={`跳转 ${h.symbol} 资产 F9`}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {shortAssetCode(h.symbol)}
                        </a>
                      </div>
                      <button
                        type="button"
                        className="rwb-news-watch-hit has-hits"
                        data-tooltip={`按 ${h.name} 筛选资讯`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setQuery(active ? '' : h.name);
                          setSelectedGroup('全部');
                        }}
                      >
                        {h.hits} 条
                      </button>
                    </div>
                  );
                })}
                {watchlistStats.slice(0, 8).map((w) => {
                  const active = query.trim().toLowerCase() === w.name.toLowerCase();
                  return (
                    <div
                      key={`wl-${w.symbol}`}
                      className={`rwb-news-watch-row${w.hits > 0 ? ' has-hits' : ''}${active ? ' is-active' : ''}`}
                      data-nc-filter-asset={w.symbol}
                      onClick={() => {
                        setQuery(active ? '' : w.name);
                        setSelectedGroup('全部');
                      }}
                    >
                      <div className="rwb-news-watch-link">
                        <span className="rwb-nc-role-watch">自选</span>
                        <strong>{w.name}</strong>
                        <a
                          href={buildDiscoveryAssetHref(w.symbol, 'stock', 'overview')}
                          className="rwb-nc-watch-code"
                          data-tooltip={`跳转 ${w.symbol} 资产 F9`}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {shortAssetCode(w.symbol)}
                        </a>
                      </div>
                      <button
                        type="button"
                        className={`rwb-news-watch-hit${w.hits > 0 ? ' has-hits' : ''}`}
                        data-tooltip={`按 ${w.name} 筛选资讯`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setQuery(active ? '' : w.name);
                          setSelectedGroup('全部');
                        }}
                      >
                        {w.hits > 0 ? `${w.hits} 条` : '筛资讯'}
                      </button>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="d-inline-note">近 48H 暂未命中当前持仓或自选股，前往资产页添加后自动联动。</p>
            )}
          </section>

          {/* Card 3: 24H 热词 (compact clickable chips matching rwb-opinion-topic-cloud) */}
          {feed.words.length > 0 ? (
            <section className="rwb-news-side-card" data-nc-card="words">
              <div className="rwb-news-side-head">
                <h2 className="rwb-news-side-title">24H 热词</h2>
                <span className="rwb-nc-section-meta">点击筛选</span>
              </div>
              <div className="rwb-opinion-topic-cloud">
                {feed.words.slice(0, 12).map((item) => {
                  const active = query.trim().toLowerCase() === item.w.toLowerCase();
                  return (
                    <button
                      key={item.w}
                      type="button"
                      className={`rwb-opinion-topic-chip${active ? ' is-active' : ''}`}
                      onClick={() => {
                        setQuery(active ? '' : item.w);
                        setSelectedGroup('全部');
                      }}
                    >
                      <span>{item.w}</span>
                      <b>{item.v}</b>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : null}
        </aside>
      </div>

      {/* In-App Fulltext Reader Drawer */}
      <GlassModal
        open={Boolean(readerEvent)}
        onClose={() => {
          setReaderEvent(null);
          setCopied(false);
        }}
        drawer
        size="lg"
        title={
          readerTranslation?.status === 'ok' && readerTranslation.translated_title
            ? readerTranslation.translated_title
            : readerEvent?.title || '资讯全文'
        }
        footer={
          readerEvent ? (
            <div className="rwb-nc-reader-actions">
              <div className="rwb-nc-reader-pager">
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={!prevReaderEvent}
                  data-tooltip="上一条 (↑)"
                  onClick={() => {
                    if (prevReaderEvent) {
                      setReaderEvent(prevReaderEvent);
                      setCopied(false);
                    }
                  }}
                >
                  <ShellIcon name="chevronLeft" />
                  上一条
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={!nextReaderEvent}
                  data-tooltip="下一条 (↓)"
                  onClick={() => {
                    if (nextReaderEvent) {
                      setReaderEvent(nextReaderEvent);
                      setCopied(false);
                    }
                  }}
                >
                  下一条
                  <ShellIcon name="chevronRight" />
                </Button>
                {readerIdx >= 0 ? (
                  <span className="rwb-nc-reader-counter">
                    {readerIdx + 1} / {filteredEvents.length}
                  </span>
                ) : null}
              </div>

              <div className="rwb-nc-reader-actions-right">
                <Button variant="ghost" size="sm" onClick={handleCopyReader}>
                  <ShellIcon name={copied ? 'check' : 'copy'} />
                  {copied ? '已复制' : '复制'}
                </Button>
                {readerUrl ? (
                  <a
                    href={readerUrl}
                    {...safeExternalProps(readerUrl)}
                    className="rwb-nc-action-btn"
                  >
                    <span>原文</span>
                    <ShellIcon name="externalLink" />
                  </a>
                ) : null}
                <a
                  href={buildRelatedResearchHref(readerEvent)}
                  className="rwb-nc-action-btn"
                  onClick={() => setReaderEvent(null)}
                >
                  <span>查研报</span>
                </a>
                {readerIsEnglish ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    pending={translatingId === readerEvent.id}
                    data-nc-action="translate"
                    onClick={() => void handleTranslateReader(readerEvent)}
                  >
                    <ShellIcon name="globe" />
                    {translatingId === readerEvent.id
                      ? '翻译中'
                      : readerTranslation?.status === 'ok'
                        ? '已译中文'
                        : '翻译正文'}
                  </Button>
                ) : null}
                <Button
                  variant="secondary"
                  size="sm"
                  data-logic-intake-handoff={readerEvent.id}
                  aria-label="送入逻辑拆解（Logic OS）"
                  data-tooltip="送入逻辑拆解（Logic OS）"
                  onClick={() => {
                    const target = readerEvent;
                    setReaderEvent(null);
                    onSendLogic(buildLogicPayload(target));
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
                    const target = readerEvent;
                    setReaderEvent(null);
                    handoffNewsToFinGPT(target);
                  }}
                >
                  <ShellIcon name="spark" />
                  AI 解读
                </Button>
              </div>
            </div>
          ) : null
        }
      >
        {readerEvent ? (
          <div className="rwb-nc-reader">
            <div className="rwb-nc-reader-meta">
              {readerEvent.important ? <span className="rwb-news-priority-tag">重点</span> : null}
              <span>{formatDateTime(readerEvent.ts)}</span>
              <span>{readerEvent.sources.join(' · ') || readerEvent.src}</span>
              {readerEvent.notes.length > 0 ? (
                <span className="rwb-nc-item-notes">{readerEvent.notes.join(' / ')}</span>
              ) : null}
            </div>

            <EventEntityChips event={readerEvent} />

            {readerEvent.titleEn ? (
              <p className="rwb-nc-reader-en" data-nc-title-en="true">
                英文原题：{readerEvent.titleEn}
              </p>
            ) : null}

            {readerTranslation && readerTranslation.status !== 'ok' ? (
              <StatusBanner tone="info">
                {translationStatusMessage(readerTranslation.status)}
              </StatusBanner>
            ) : null}

            {readerTranslation?.status === 'ok' && readerTranslation.translated_text ? (
              <div className="rwb-nc-reader-translated" data-nc-translated-body="true">
                <span className="rwb-nc-reader-label">中文译文</span>
                <p className="rwb-nc-reader-body">{readerTranslation.translated_text}</p>
              </div>
            ) : null}

            <div className="rwb-nc-reader-original">
              {readerTranslation?.status === 'ok' && readerTranslation.translated_text ? (
                <span className="rwb-nc-reader-label">原文对照</span>
              ) : null}
              <p className="rwb-nc-reader-body">
                {readerEvent.text && readerEvent.text !== readerEvent.title
                  ? readerEvent.text
                  : readerEvent.title}
              </p>
            </div>

            {readerEvent.reports.length > 0 ? (
              <div className="rwb-nc-reader-reports">
                <h4 className="rwb-nc-reader-subhead">
                  多源合并报道（另有 {readerEvent.reports.length} 条）
                </h4>
                {readerEvent.reports.map((rep, idx) => {
                  const safe = sanitizeHref(rep.url);
                  return safe ? (
                    <a
                      key={`drawer-rep-${idx}`}
                      href={safe}
                      {...safeExternalProps(safe)}
                      className="rwb-nc-more-report-link"
                    >
                      <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                      <span className="rwb-nc-more-report-src">{rep.src}</span>
                      <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
                        {rep.title}
                      </span>
                    </a>
                  ) : (
                    <div key={`drawer-rep-${idx}`} className="rwb-nc-more-report-link">
                      <span className="rwb-nc-more-report-time">{formatHM(rep.ts)}</span>
                      <span className="rwb-nc-more-report-src">{rep.src}</span>
                      <span className="rwb-nc-more-report-title" data-tooltip={rep.title}>
                        {rep.title}
                      </span>
                    </div>
                  );
                })}
              </div>
            ) : null}
          </div>
        ) : null}
      </GlassModal>
    </div>
  );
}
