import { safeLog } from './core.mjs';
import { assetHref } from './asset-navigation.mjs';
import { assetTabs, intelTabs } from './navigation-catalog.mjs';
import {
  filterIntelEvents,
  filterIntelPosts,
  intelTime,
  intelURL,
} from './intel.mjs';
import {
  discoveryEmptyState,
  discoveryItems,
} from './discovery.mjs';
import { hotTime, hotURL } from './hot-workspace.mjs';
import {
  dossierHref,
  dossierQuality,
  dossierSessionHref,
  filterDossierSignals,
  isDossierRoute,
} from './dossiers.mjs';
import { archiveGroups, pagesOf } from './aihot-report.mjs';
import { articleMarkdown } from './aihot-reading.mjs';
import { kinds as aihotKinds, reportHash as aihotReportHash } from './aihot-common.mjs';
import { SECTIONS } from './workbench.mjs';

const asArray = (value) => (Array.isArray(value) ? value : []);
const safeText = (value, fallback = '') => {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  if (typeof value === 'boolean') return String(value);
  return fallback;
};

const CONTROL_CHARS_RE = /[\u0000-\u001f\u007f]/;
const SCHEME_RE = /^[a-zA-Z][a-zA-Z0-9+.-]*:/;

export function sanitizeIntelHref(raw) {
  if (typeof raw !== 'string') return undefined;
  const trimmed = raw.trim();
  if (!trimmed || CONTROL_CHARS_RE.test(trimmed)) return undefined;
  if (trimmed.startsWith('//') || trimmed.startsWith('\\\\') || trimmed.startsWith('/\\')) {
    return undefined;
  }
  if (trimmed.startsWith('#') || trimmed.startsWith('/')) return trimmed;
  if (SCHEME_RE.test(trimmed)) {
    const lower = trimmed.toLowerCase();
    if (lower.startsWith('http://') || lower.startsWith('https://')) {
      try {
        const parsed = new URL(trimmed);
        return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? trimmed : undefined;
      } catch {
        return undefined;
      }
    }
    return undefined;
  }
  const firstSlash = trimmed.search(/[/?#]/);
  const head = firstSlash >= 0 ? trimmed.slice(0, firstSlash) : trimmed;
  return head.includes(':') ? undefined : trimmed;
}

function sanitizeMarkdownLinks(markdown) {
  return safeText(markdown).replace(/(\[[^\]\n]*\])\(([^)\s]+)\)/g, (whole, label, url) => {
    const safe = intelURL(url) || sanitizeIntelHref(url);
    return safe ? `${label}(${safe})` : label;
  });
}

function factText(value) {
  if (typeof value === 'string' || typeof value === 'number') return String(value);
  if (!value || typeof value !== 'object') return '';
  return safeText(
    value.fact ??
      value.text ??
      value.summary ??
      value.content ??
      value.claim ??
      value.title ??
      value.quote,
  );
}

const PROCESSING_LABELS = {
  complete: '处理完成',
  completed: '处理完成',
  pending: '待处理',
  running: '处理中',
  processing: '处理中',
  partial: '部分完成',
  failed: '处理未完成',
  deferred: '等待处理',
  preface: '合集前言',
};

function processingLabel(status) {
  return (
    PROCESSING_LABELS[status] ||
    (status ? '处理状态待确认' : '原文已收录')
  );
}

const PLATFORM_LABELS = {
  x: 'X',
  twitter: 'X',
  xiaohongshu: '小红书',
  douyin: '抖音',
  wechat: '微信公众号',
};

const SEARCH_KIND_MAP = {
  news: 'market',
  research: 'industry',
  announcements: 'documents',
  market: 'market',
  industry: 'industry',
  documents: 'documents',
};

export function resolveIntelView(route = {}) {
  if (!route || typeof route !== 'object') return 'intel';
  if (route.page === 'aihot') return 'aihot';
  if (isDossierRoute(route)) return 'dossiers';
  if (route.page === 'workbench' && route.section === 'hot') return 'hot';
  if (route.page === 'intel') {
    if (route.intelTab === 'discovery') return 'discovery';
    if (route.intelTab === 'hot') return 'hot';
    if (route.intelTab === 'signals') return 'dossiers';
    if (route.intelTab === 'chain') return 'chain';
    if (route.intelTab === 'timeline') return 'timeline';
    if (route.intelTab === 'search') return 'search';
    return 'intel';
  }
  return 'intel';
}

export function intelNavTabs(view, route = {}) {
  if (view === 'aihot') return [];
  if (view === 'dossiers' && route?.page === 'assets') {
    return assetTabs.map(([id, label, href]) => ({
      id,
      label,
      href,
      active: id === 'dossiers' || assetTabs.length === 1,
    }));
  }
  const activeId =
    view === 'discovery'
      ? 'discovery'
      : view === 'hot'
        ? 'hot'
        : view === 'dossiers'
          ? 'signals'
          : view === 'search'
            ? 'search'
            : view === 'timeline'
              ? 'timeline'
              : route?.intelTab || 'discovery';
  const tabs = [
    ['discovery', '实时资讯', '#/intel/discovery'],
    ['hot', '热点洞察', '#/intel/hot'],
    ['search', '研究洞察', '#/intel/search'],
    ['chain', '产业图谱', '#/intel/chain'],
    ...intelTabs.map(([id, label]) => [id, label, `#/intel/${id}`]),
    ...(activeId === 'signals' ? [['signals', '机会与风险', '#/intel/signals']] : []),
  ];
  return tabs.map(([id, label, href]) => ({
    id,
    label,
    href,
    active: activeId === id,
  }));
}

function projectIntelDetail(s) {
  if (!s?.detailId) return null;
  const kind = s.detailKind === 'report' ? 'report' : 'event';
  const d = s.detail;
  if (!d || typeof d !== 'object') {
    return {
      id: safeText(s.detailId),
      kind,
      loading: Boolean(s.detailLoading),
      error: safeText(s.detailError) || undefined,
      title: kind === 'report' ? '研报阅读' : '事件与证据',
    };
  }

  if (kind === 'report') {
    const sections = asArray(d.processing?.sections).map((sec) => {
      const analysis = sec?.analysis;
      const structured = analysis && typeof analysis === 'object';
      return {
        title: safeText(sec?.title || sec?.name || '分析章节'),
        statusLabel: processingLabel(sec?.status),
        summary: structured ? safeText(analysis.summary) : undefined,
        topics: structured ? asArray(analysis.topics).map((t) => safeText(t)).filter(Boolean) : [],
        points: structured
          ? asArray(analysis.points).map((p) => ({
              text: factText(p),
              quote: safeText(p?.quote) || undefined,
            }))
          : [],
        risks: structured ? asArray(analysis.risks).map(factText).filter(Boolean) : [],
        markdown: !structured ? sanitizeMarkdownLinks(analysis || sec?.content || sec?.summary) : undefined,
        original: safeText(sec?.original) || undefined,
      };
    });
    return {
      id: safeText(s.detailId),
      kind: 'report',
      loading: Boolean(s.detailLoading),
      error: safeText(s.detailError) || undefined,
      title: safeText(d.title || '研究报告'),
      metaTags: [processingLabel(d.processing?.status)],
      timeLabel: intelTime(d.published_at),
      summary: safeText(d.summary) || undefined,
      sourceUrl: intelURL(d.source_url) || undefined,
      sourceLabel: safeText(d.source || '报告原文'),
      sections,
      fullContentMarkdown: sanitizeMarkdownLinks(d.content),
    };
  }

  const event = d.event || {};
  const extraction = event.extraction || {};
  const extractions = [
    ['新增事实', extraction.new_facts || extraction.facts],
    ['投资传导', extraction.market_chain || extraction.transmission],
    ['反证与不确定性', extraction.counter_evidence || extraction.uncertainties],
  ]
    .filter(([, value]) => Boolean(value))
    .map(([label, value]) => ({
      label,
      items: (Array.isArray(value) ? value : [value])
        .map((item) => ({
          text: factText(item),
          quote: safeText(item?.quote) || undefined,
        }))
        .filter((item) => item.text),
    }));

  const metaTags = [];
  if (event.impact) metaTags.push(`影响力：${safeText(event.impact)}`);
  if (event.credibility) metaTags.push(`可信度：${safeText(event.credibility)}`);

  return {
    id: safeText(s.detailId),
    kind: 'event',
    loading: Boolean(s.detailLoading),
    error: safeText(s.detailError) || undefined,
    title: safeText(event.title || '事件与证据'),
    metaTags,
    timeLabel: intelTime(event.first_public_at),
    summary: safeText(event.last_change || event.priority_reason || event.credibility_reason) || undefined,
    explanation: safeText(d.explanation?.text) || undefined,
    extractions,
    articles: asArray(d.articles).map((item) => ({
      source: safeText(item?.source || '原始来源'),
      receivedAt: intelTime(item?.received_at),
      url: intelURL(item?.url) || undefined,
      content: safeText(item?.content) || undefined,
      originalContent:
        item?.original_content && item.original_content !== item.content
          ? safeText(item.original_content)
          : undefined,
    })),
    revisions: asArray(d.revisions).map((rev) => ({
      revision: rev?.revision ?? rev?.version ?? '待核实',
      reason: safeText(rev?.change_reason || rev?.summary || rev?.title),
      updatedAt: intelTime(rev?.updated_at || rev?.created_at),
    })),
  };
}

export function projectIntelFeed(intelState = {}, route = {}) {
  const s = intelState || {};
  const knownTabs = new Set([
    ...intelTabs.map(([id]) => id),
    'overview',
    'research-reports',
    'investment-news',
    'wsc',
    'social',
    'events',
    'news',
    'filings',
  ]);
  const tab = knownTabs.has(s.tab)
    ? s.tab
    : knownTabs.has(route?.intelTab)
      ? route.intelTab
      : 'overview';
  const current = s.entries?.[tab] || { data: null, loading: false, error: '', offset: 0 };
  const d = current.data;

  const tabs = intelTabs.map(([id, label]) => ({
    id,
    label,
    href: `#/intel/${id}`,
    active: id === tab,
  }));

  const mapEvent = (item, challenges = []) => ({
    id: safeText(item?.id),
    title: safeText(item?.title || '未命名事件'),
    impact: safeText(item?.impact) || undefined,
    credibility: safeText(item?.credibility) || undefined,
    updatedAt: intelTime(item?.updated_at || item?.first_public_at),
    priorityReason: safeText(item?.priority_reason) || undefined,
    lastChange: safeText(item?.last_change) || undefined,
    groups: asArray(item?.groups)
      .map((g) => safeText(typeof g === 'object' ? g?.id || g?.name : g))
      .filter(Boolean),
    reportCount: Number.isFinite(Number(item?.report_count)) ? Number(item.report_count) : undefined,
    isCounter: Boolean(item?._counter || challenges.some((c) => c?.id === item?.id)),
  });

  const challenges = asArray(d?.challenges);
  const readingAll = asArray(d?.reading).map((item) => ({
    ...item,
    _counter: challenges.some((c) => c?.id === item?.id),
  }));
  const filteredEvents =
    tab === 'overview' ? filterIntelEvents(readingAll, s) : [];

  const storiesRaw = asArray(current.stories?.stories || d?.story_focus?.stories);
  const mapStory = (st) => ({
    id: safeText(st?.id) || undefined,
    title: safeText(st?.title || '持续线索'),
    focusLevel: safeText(st?.focus_level) || undefined,
    currentStage: safeText(st?.current_stage) || undefined,
    whyNow: safeText(st?.why_now) || undefined,
    marketChain: safeText(st?.market_chain) || undefined,
    nextWatch: safeText(st?.next_watch) || undefined,
    timeline: asArray(st?.timeline).map((step) => ({
      at: intelTime(step?.at || step?.date),
      eventId: safeText(step?.event_id) || undefined,
      title: safeText(step?.title) || undefined,
      newInformation: safeText(step?.new_information) || undefined,
    })),
  });

  const confidenceMap = { 低: 25, 中: 50, 高: 75 };
  const tradingFocus = asArray(d?.trading)
    .slice(0, 6)
    .map((item) => ({
      name: safeText(item?.name || '市场焦点'),
      confidenceScore:
        confidenceMap[item?.support_level] !== undefined
          ? confidenceMap[item.support_level]
          : null,
      asOf: safeText(item?.market?.as_of) || undefined,
      summary: safeText(
        item?.activity?.summary ||
          item?.market?.summary ||
          item?.summary ||
          item?.recent_change,
      ) || undefined,
      nextCheck: safeText(item?.next_check) || undefined,
      marketAssessment: safeText(item?.market_assessment) || undefined,
      counterIds: asArray(item?.counter_ids).slice(0, 3).map((id) => safeText(id)).filter(Boolean),
    }));

  const industriesRaw = asArray(d?.industries);
  const selectedIndustry =
    industriesRaw.find((item) => item?.key === s.industry) || industriesRaw[0];
  const radarKeyword = safeText(s.query).trim().toLocaleLowerCase();

  let articles = [];
  if (tab === 'investment-news') {
    articles = asArray(selectedIndustry?.items)
      .filter(
        (item) =>
          !radarKeyword ||
          `${item?.title || ''} ${item?.summary || ''} ${item?.source || ''}`
            .toLocaleLowerCase()
            .includes(radarKeyword),
      )
      .map((item, idx) => ({
        id: safeText(item?.id || `radar-${idx}`),
        title: safeText(item?.title),
        summary: safeText(item?.summary),
        content: safeText(item?.content),
        source: safeText(item?.source || '公开来源'),
        time: intelTime(item?.time),
        url: intelURL(item?.url) || undefined,
      }));
  } else if (tab === 'wsc') {
    articles = asArray(d?.items).map((item, idx) => ({
      id: safeText(item?.id || `wsc-${idx}`),
      title: safeText(item?.title),
      summary: safeText(item?.summary),
      content: safeText(item?.content),
      source: '华尔街见闻',
      time: intelTime(item?.time),
      url: intelURL(item?.url || item?.related_article_url) || undefined,
    }));
  } else if (tab === 'social') {
    articles = filterIntelPosts(d?.posts, s).map((item, idx) => ({
      id: safeText(item?.id || `social-${idx}`),
      title: safeText(item?.title),
      content: safeText(item?.text || item?.content),
      source: `${PLATFORM_LABELS[item?.platform] || safeText(item?.platform)} · ${safeText(item?.author || '公开账号')}`,
      time: intelTime(item?.time),
      url: intelURL(item?.url) || undefined,
    }));
  } else if (tab === 'news' || tab === 'filings') {
    articles = asArray(d).map((item, idx) => ({
      id: safeText(item?.id || `stock-${idx}`),
      title: safeText(item?.title || item?.['新闻标题']),
      content: safeText(item?.['新闻内容'] || item?.content),
      source: safeText(item?.type || item?.['文章来源'] || '公开来源'),
      time: intelTime(item?.date || item?.['发布时间']),
      url: intelURL(item?.url || item?.['新闻链接']) || undefined,
    }));
  }

  const allAccounts = asArray(d?.accounts);
  const platforms = [
    ...new Set(
      [...allAccounts, ...asArray(d?.posts)]
        .map((item) => item?.platform)
        .filter(Boolean),
    ),
  ];
  const filteredAccounts = allAccounts.filter(
    (item) => !s.platform || s.platform === 'all' || item?.platform === s.platform,
  );

  return {
    tab,
    tabs,
    query: safeText(s.query),
    impact: safeText(s.impact || 'medium_high'),
    group: safeText(s.group || 'all'),
    category: safeText(s.category || 'all'),
    platform: safeText(s.platform || 'all'),
    account: safeText(s.account || 'all'),
    industry: safeText(s.industry || selectedIndustry?.key || ''),
    code: safeText(s.code),
    stockError: safeText(s.stockError) || undefined,
    limit: Number(s.limit || 20),
    asOf: d?.as_of ? intelTime(d.as_of) : undefined,
    cacheStale: Boolean(d?.cache_stale),
    panelError: safeText(current.panelError) || undefined,
    totalCount:
      tab === 'research-reports'
        ? Number(d?.total ?? 0)
        : tab === 'overview'
          ? readingAll.length
          : articles.length,
    offset: Number(current.offset || 0),
    hasMoreWsc: Boolean(d?.has_more),
    logics: asArray(d?.logics).map((item) => ({
      value: safeText(item?.id),
      label: safeText(item?.name || item?.id),
    })),
    industries: industriesRaw.map((item) => ({
      key: safeText(item?.key),
      name: safeText(item?.name || item?.key),
      total: Number(item?.total || asArray(item?.items).length),
    })),
    accounts: filteredAccounts.map((item) => ({
      value: safeText(item?.id),
      label: safeText(item?.name || item?.id),
    })),
    platforms: platforms.map((id) => ({
      value: safeText(id),
      label: PLATFORM_LABELS[id] || safeText(id),
    })),
    stories: storiesRaw.map(mapStory),
    breakfastStories: asArray(current.breakfast?.stories).map(mapStory),
    tradingFocus,
    potentialEvents: asArray(d?.potential).slice(0, 3).map((item) => mapEvent(item, challenges)),
    challengeEvents: challenges.slice(0, 3).map((item) => mapEvent(item, challenges)),
    events: filteredEvents.map((item) => mapEvent(item, challenges)),
    reports:
      tab === 'research-reports'
        ? asArray(d?.items).map((item) => ({
            id: safeText(item?.id),
            title: safeText(item?.title || '未命名研报'),
            source: safeText(item?.source || '研究报告'),
            publishedAt: intelTime(item?.published_at || item?.received_at),
            summary: safeText(item?.summary) || undefined,
            statusLabel: processingLabel(item?.processing?.status),
          }))
        : [],
    articles,
    detail: projectIntelDetail(s),
  };
}

function mapDiscoveryMaterial(item) {
  return {
    id: safeText(item?.id),
    title: safeText(item?.title || '未命名资料'),
    label: safeText(item?.label || '事件资料包'),
    kind: safeText(item?.kind || '事件汇总'),
    note: safeText(item?.note) || undefined,
    publisher: safeText(item?.publisher) || undefined,
    publishedAt: intelTime(item?.published_at),
    acquiredAt: intelTime(item?.acquired_at),
    revision: item?.revision ?? null,
    contentSha256: safeText(item?.content_sha256) || undefined,
    url: sanitizeIntelHref(item?.url),
  };
}

function mapDiscoveryTheme(item, tracksList = []) {
  if (!item || typeof item !== 'object') return null;
  const rawAssets = [
    ...new Set(
      asArray(item.assets)
        .map((asset) =>
          typeof asset === 'string' ? asset : safeText(asset?.asset || asset?.code),
        )
        .map((code) => code.trim().toUpperCase())
        .filter(Boolean),
    ),
  ];
  const rawChains = asArray(item.chains || item.chain).map((c) => ({
    title: safeText(c?.title),
    summary: safeText(c?.summary || c?.reason),
    steps: asArray(c?.steps).map((s) => safeText(s)).filter(Boolean),
  }));
  const relatedEvents = asArray(item.related_events)
    .filter((row) => row && typeof row === 'object')
    .map((row) => ({
      eventId: safeText(row.event_id || row.id) || undefined,
      title: safeText(row.title || '已关联事件'),
      judgmentAsOf: row.judgment_as_of ? intelTime(row.judgment_as_of) : undefined,
      description:
        safeText(row.judgment?.description || row.judgment?.change || row.description) ||
        undefined,
      next: safeText(row.judgment?.next || row.next) || undefined,
      matchedUrl: sanitizeIntelHref(row.matched_url) || undefined,
      eventUpdatedAt: row.event_updated_at ? intelTime(row.event_updated_at) : undefined,
    }));
  const themeId = safeText(item.id);
  const matchedTrack =
    asArray(tracksList).find((t) => t && safeText(t.theme_id) === themeId) ||
    (item.track && typeof item.track === 'object' ? item.track : null);
  const trackSummary = matchedTrack
    ? {
        id: safeText(matchedTrack.id || matchedTrack.track_id || matchedTrack.automation_id),
        enabled: Boolean(matchedTrack.enabled === true || matchedTrack.status === 'enabled'),
        scheduleLabel: `${
          matchedTrack.schedule?.kind === 'weekly' || matchedTrack.frequency === 'weekly'
            ? '每周五'
            : '每天'
        } ${safeText(
          matchedTrack.time ||
            (matchedTrack.schedule
              ? `${String(matchedTrack.schedule.hour ?? 8).padStart(2, '0')}:${String(
                  matchedTrack.schedule.minute ?? 30,
                ).padStart(2, '0')}`
              : '08:30'),
        )}`.trim(),
        executionStatus: safeText(
          asArray(matchedTrack.runs)[0]?.execution_status ||
            asArray(matchedTrack.runs)[0]?.status ||
            matchedTrack.latest_run?.execution_status ||
            matchedTrack.latest_run?.status ||
            '未运行',
        ),
        qualityStatus: safeText(
          asArray(matchedTrack.runs)[0]?.quality_status ||
            matchedTrack.latest_run?.quality_status ||
            '未检查',
        ),
      }
    : undefined;
  return {
    id: themeId,
    name: safeText(item.name || item.title),
    title: safeText(item.title || item.name || '未命名主题'),
    category: safeText(item.category) || undefined,
    sectorBucket: safeText(item.sector_bucket || item.category || '综合') || '综合',
    sourceChannel: safeText(item.source_channel) || undefined,
    priorityScore: typeof item.priority_score === 'number' ? item.priority_score : undefined,
    highPriority: Boolean(item.high_priority),
    isGlobal: Boolean(item.is_global),
    description: safeText(item.description || item.change) || undefined,
    change: safeText(item.change) || undefined,
    state: safeText(item.state) || undefined,
    publisher: safeText(item.publisher || asArray(item.materials)[0]?.publisher) || undefined,
    publishedAt: intelTime(item.published_at || asArray(item.materials)[0]?.published_at),
    publishedAtRaw:
      safeText(item.published_at || asArray(item.materials)[0]?.published_at) || undefined,
    acquiredAt: item.acquired_at
      ? intelTime(item.acquired_at)
      : asArray(item.materials)[0]?.acquired_at
        ? intelTime(asArray(item.materials)[0].acquired_at)
        : undefined,
    judgmentAsOf: item.judgment_as_of ? intelTime(item.judgment_as_of) : undefined,
    priority: item.priority ?? item.importance ?? undefined,
    sourceKind: safeText(item.source_kind || item.sourceKind || 'event'),
    actionable: item.actionable !== false,
    next: safeText(item.next) || undefined,
    assets: rawAssets,
    chains: rawChains,
    counterPoints: asArray(item.counterPoints || item.counter).map((v) => safeText(v)).filter(Boolean),
    conditions: asArray(item.conditions || item.invalidation).map((v) => safeText(v)).filter(Boolean),
    materials: asArray(item.materials).map(mapDiscoveryMaterial),
    relatedEvents,
    trackSummary,
    matchedThemes: asArray(item.matched_themes).map((mt) => ({
      id: safeText(mt?.id),
      rank: safeText(mt?.rank) || undefined,
      name: safeText(mt?.name),
      return5d: typeof mt?.return_5d === 'number' ? mt.return_5d : null,
      stageCode: safeText(mt?.stage_code) || undefined,
      stageLabel: safeText(mt?.stage_label) || undefined,
    })).filter((mt) => mt.id && mt.name),
  };
}

export function projectDiscovery(discoveryState = {}) {
  const s = discoveryState || {};
  const tracksList = Array.isArray(s.tracks) ? s.tracks : asArray(s.tracks?.items);
  const lane = Array.isArray(s.feed?.news)
    ? s.view === 'events'
      ? asArray(s.feed.events)
      : asArray(s.feed.news)
    : asArray(s.feed?.themes);
  const filtered = discoveryItems(s);
  const selectedRaw =
    filtered.find((item) => item?.id === s.selected) || filtered[0] || null;
  const associatedTheme =
    selectedRaw && s.associatedFeeds?.[selectedRaw.id]?.themes?.[0]
      ? s.associatedFeeds[selectedRaw.id].themes[0]
      : selectedRaw;
  const themes = filtered
    .map((item) =>
      mapDiscoveryTheme(item?.id === selectedRaw?.id ? associatedTheme : item, tracksList),
    )
    .filter(Boolean);
  const associationCandidates = asArray(s.feed?.events)
    .filter((x) => x && x.source_kind !== 'news')
    .map((x) => ({
      id: safeText(x.id),
      name: safeText(x.name || x.title),
      title: safeText(x.title || x.name || '未命名事件'),
      judgmentAsOf: x.judgment_as_of ? intelTime(x.judgment_as_of) : undefined,
    }))
    .filter((x) => Boolean(x.id));
  const freshnessRaw = s.feed?.freshness;
  const freshness =
    freshnessRaw && typeof freshnessRaw === 'object'
      ? {
          news: freshnessRaw.news
            ? {
                status: safeText(freshnessRaw.news.status) || undefined,
                retrievedAt: freshnessRaw.news.retrieved_at
                  ? intelTime(freshnessRaw.news.retrieved_at)
                  : undefined,
                latestPublishedAt: freshnessRaw.news.latest_published_at
                  ? intelTime(freshnessRaw.news.latest_published_at)
                  : undefined,
                cacheStatus: safeText(freshnessRaw.news.cache_status) || undefined,
              }
            : undefined,
          events: freshnessRaw.events
            ? {
                status: safeText(freshnessRaw.events.status) || undefined,
                sourceAsOf: freshnessRaw.events.source_as_of
                  ? intelTime(freshnessRaw.events.source_as_of)
                  : undefined,
                cacheStatus: safeText(freshnessRaw.events.cache_status) || undefined,
              }
            : undefined,
          sources:
            freshnessRaw.sources && typeof freshnessRaw.sources === 'object'
              ? Object.entries(freshnessRaw.sources).map(([id, info]) => ({
                  id: safeText(id),
                  label: safeText(info?.label || id),
                  status: safeText(info?.status || 'unknown'),
                  count: Number(info?.count || 0),
                  retrievedAt: info?.retrieved_at ? intelTime(info.retrieved_at) : undefined,
                }))
              : undefined,
        }
      : undefined;

  const publishers = [
    ...new Set(
      lane
        .map((x) => x?.publisher || asArray(x?.materials)[0]?.publisher)
        .filter((x) => typeof x === 'string' && x),
    ),
  ].sort();
  const categories = [
    ...new Set(lane.map((x) => x?.category).filter((x) => typeof x === 'string' && x)),
  ];
  const importances = [
    ...new Set(
      lane
        .map((x) => x?.priority ?? x?.importance)
        .filter((x) => x !== undefined && x !== null && x !== '')
        .map(String),
    ),
  ];

  let drawer = null;
  if (s.drawer && typeof s.drawer === 'object') {
    const d = s.drawer;
    const kind =
      d.kind === 'tracking' ? 'tracking' : d.kind === 'source' ? 'source' : 'research';
    const rDraft = kind === 'research' ? s.researchDrafts?.[d.key] : null;
    const tDraft = kind === 'tracking' ? s.trackDrafts?.[d.key] : null;
    drawer = {
      kind,
      key: safeText(d.key) || undefined,
      theme: mapDiscoveryTheme(d.theme || associatedTheme, tracksList) || undefined,
      researchDraft: rDraft
        ? {
            key: safeText(rDraft.key || d.key),
            themeId: safeText(rDraft.theme_id),
            targetMode: rDraft.target_mode === 'claw' ? 'claw' : 'fingpt',
            question: safeText(rDraft.question),
            materialIds: asArray(rDraft.material_ids).map((id) => safeText(id)),
            requestId: safeText(rDraft.request_id),
            scenarioId: safeText(rDraft.scenario_id) || undefined,
            asOf: safeText(rDraft.as_of) || undefined,
            subjectKind: safeText(rDraft.subject_kind) || undefined,
            subjectIdentity: safeText(rDraft.subject_identity) || undefined,
            selectionLoading: Boolean(rDraft.selection_loading),
            selectionReady: Boolean(rDraft.selection_ready),
            selectionError: safeText(rDraft.selection_error) || undefined,
            staleArchive: Boolean(d.sourceFeed?.stale),
            cutoff: d.sourceFeed?.cutoff ? intelTime(d.sourceFeed.cutoff) : undefined,
            busy: Boolean(rDraft.busy),
            unknown: Boolean(rDraft.unknown),
            error: safeText(rDraft.error) || undefined,
            prepared: rDraft.prepared
              ? {
                  handoffId: safeText(rDraft.prepared.handoff_id) || undefined,
                  state: safeText(rDraft.prepared.state) || undefined,
                  cutoff: rDraft.prepared.cutoff
                    ? intelTime(rDraft.prepared.cutoff)
                    : undefined,
                  sessionId: safeText(rDraft.prepared.session_id) || undefined,
                  contextFile: safeText(rDraft.prepared.context_file) || undefined,
                  message: safeText(rDraft.prepared.message) || undefined,
                  materials: asArray(rDraft.prepared.materials).map(mapDiscoveryMaterial),
                  scenarioRequirements: asArray(
                    rDraft.prepared.scenario_context?.requirements,
                  ).map((req) => safeText(req)),
                  scenarioIncomplete:
                    rDraft.prepared.scenario_context?.scenario?.status === 'incomplete',
                }
              : null,
          }
        : undefined,
      trackDraft: tDraft
        ? {
            key: safeText(tDraft.key || d.key),
            themeId: safeText(tDraft.theme_id),
            condition: safeText(tDraft.condition),
            frequency: tDraft.frequency === 'weekly' ? 'weekly' : 'daily',
            time: safeText(tDraft.time || '08:30'),
            selectionLoading: Boolean(tDraft.selection_loading),
            selectionReady: Boolean(tDraft.selection_ready),
            selectionError: safeText(tDraft.selection_error) || undefined,
            busy: Boolean(tDraft.busy),
            unknown: Boolean(tDraft.unknown),
            error: safeText(tDraft.error) || undefined,
            saved: tDraft.saved
              ? {
                  id: safeText(
                    tDraft.saved.id || tDraft.saved.track_id || tDraft.saved.automation_id,
                  ),
                  enabled: Boolean(
                    tDraft.saved.enabled === true || tDraft.saved.status === 'enabled',
                  ),
                  version: tDraft.saved.version ?? tDraft.saved.definition_version,
                  modelLabel: `${safeText(tDraft.saved.model?.provider || '当前研究模型')} · ${safeText(tDraft.saved.model?.model || '以保存的定义为准')}`,
                  maxRunsPerDay: tDraft.saved.max_model_runs_per_day ?? 1,
                  scheduleLabel:
                    tDraft.saved.schedule?.kind === 'weekly' ? '每周五' : '每天',
                  schedulerState: safeText(
                    tDraft.saved.scheduler_state || s.schedulerState || '',
                  ) || undefined,
                  executionStatus: safeText(
                    asArray(tDraft.saved.runs)[0]?.execution_status ||
                      asArray(tDraft.saved.runs)[0]?.status ||
                      tDraft.saved.latest_run?.execution_status ||
                      tDraft.saved.latest_run?.status ||
                      '未运行',
                  ),
                  qualityStatus: safeText(
                    asArray(tDraft.saved.runs)[0]?.quality_status ||
                      tDraft.saved.latest_run?.quality_status ||
                      '未检查',
                  ),
                  enableError: safeText(tDraft.saved.enable_error) || undefined,
                }
              : null,
          }
        : undefined,
      sourceMaterial: d.material ? mapDiscoveryMaterial(d.material) : undefined,
    };
  }

  return {
    horizon: ['short', 'medium', 'long'].includes(s.horizon) ? s.horizon : 'medium',
    feedView: s.view === 'events' ? 'events' : 'news',
    query: safeText(s.query),
    publisher: safeText(s.publisher),
    publishers,
    filters: {
      category: safeText(s.filters?.category) || undefined,
      importance: safeText(s.filters?.importance) || undefined,
      from: safeText(s.filters?.from) || undefined,
      to: safeText(s.filters?.to) || undefined,
      watchlist: safeText(s.filters?.watchlist) || undefined,
    },
    categories,
    importances,
    watchlists: asArray(s.watchlists).map((w) => ({
      id: safeText(w?.id),
      name: safeText(w?.name || w?.id),
    })),
    watchlistItems: [
      ...new Map(
        asArray(s.watchlists)
          .flatMap((w) =>
            asArray(w?.items).map((entry) => ({
              asset: safeText(entry?.asset || entry?.code).trim().toUpperCase(),
              name: safeText(entry?.name || entry?.asset || entry?.code).trim(),
              assetType: safeText(entry?.asset_type || 'stock'),
              watchlistId: safeText(w?.id),
              watchlistName: safeText(w?.name || w?.id),
            })),
          )
          .filter((entry) => Boolean(entry.asset))
          .map((entry) => [entry.asset, entry]),
      ).values(),
    ],
    themes,
    selectedId: safeText(selectedRaw?.id || s.selected || ''),
    activeTab: ['evidence', 'counter', 'conditions', 'history'].includes(s.tab)
      ? s.tab
      : 'evidence',
    chainIndex: Number(s.chain || 0),
    emptyState: !themes.length ? discoveryEmptyState(s) : null,
    associationCandidates,
    freshness,
    associationEvent: safeText(s.associationEvent) || undefined,
    associationBusy: Boolean(s.associationBusy),
    associationError: safeText(s.associationError) || undefined,
    tracksAvailable: s.tracksAvailable ?? null,
    tracksError: safeText(s.tracksError) || undefined,
    schedulerState: safeText(s.schedulerState) || undefined,
    handoffs: asArray(s.handoffs).map((h) => {
      const targetMode = safeText(h?.target_mode || h?.targetMode || 'fingpt');
      const sessionId = safeText(h?.session_id || h?.sessionId);
      return {
        handoffId: safeText(h?.handoff_id || h?.handoffId),
        themeId: safeText(h?.theme_id || h?.themeId) || undefined,
        title: safeText(h?.question || h?.title || '研究交接'),
        state: safeText(h?.state),
        targetMode,
        updatedAt: h?.updated_at ? intelTime(h.updated_at) : undefined,
        ...(sessionId
          ? {
              sessionHref: `#/${targetMode === 'claw' ? 'claw' : 'fingpt'}?session=${encodeURIComponent(sessionId)}`,
            }
          : {}),
      };
    }),
    historyError: safeText(s.historyError) || undefined,
    scenarios: asArray(s.scenarios).map((sc) => ({
      id: safeText(sc?.id),
      name: safeText(sc?.name || sc?.id),
      unavailable: Boolean(asArray(sc?.capabilities).some((c) => !c?.available)),
    })),
    scenarioError: safeText(s.scenarioError) || undefined,
    drawer,
  };
}

function mapHotDetail(detail, timezone, channels = []) {
  if (!detail || typeof detail !== 'object') return null;
  return {
    canonicalId: safeText(detail.canonicalId || detail.id),
    requestedId: safeText(detail.requestedId || detail.canonicalId || detail.id),
    title: safeText(detail.title || '未命名事件'),
    revision: Number(detail.revision || 1),
    occurredAt: hotTime(detail.occurredAt, timezone),
    effectiveAt: hotTime(detail.effectiveAt, timezone),
    cutoff: detail.cutoff ? hotTime(detail.cutoff, timezone) : undefined,
    summary: safeText(detail.summary) || undefined,
    materialCount: Number(detail.materialCount ?? asArray(detail.reports).length),
    reportOffset: Number(detail.reportOffset || 0),
    judgments: asArray(detail.judgments).map((j) => {
      const chName =
        channels.find((c) => c?.channel_id === j?.channelId)?.config?.name ||
        j?.channelName ||
        j?.channelId;
      const body = j?.judgment || j || {};
      return {
        channelId: safeText(j?.channelId),
        channelName: safeText(chName),
        inherited: Boolean(j?.inherited),
        reason: safeText(body.reason) || undefined,
        limitations: asArray(body.limitations).map((l) => safeText(l)),
        relevance: typeof body.relevance === 'number' ? body.relevance : undefined,
        importance: typeof body.importance === 'number' ? body.importance : undefined,
        heat: typeof body.heat === 'number' ? body.heat : undefined,
        informationIncrement:
          typeof body.informationIncrement === 'number'
            ? body.informationIncrement
            : undefined,
      };
    }),
    dateEvidence: Object.entries(detail.dateEvidence || {})
      .filter(([, claim]) => Boolean(claim))
      .map(([kind, claim]) => ({
        kind,
        value: safeText(claim.value),
        precision: safeText(claim.precision),
        timezone: safeText(claim.timezone),
        evidenceId: safeText(claim.evidence?.id),
        evidenceRevision: Number(claim.evidence?.revision || 0),
        quote: safeText(claim.evidence?.quote),
      })),
    reports: asArray(detail.reports).map((rep) => ({
      materialId: safeText(rep?.materialId),
      title: safeText(rep?.title || '未命名报道'),
      url: hotURL(rep?.url) || undefined,
      excerpt: safeText(rep?.excerpt) || undefined,
      excerptIsPartial: Boolean(rep?.excerptIsPartial),
      publishedAt: hotTime(rep?.publishedAt, timezone),
      acquiredAt: hotTime(rep?.acquiredAt, timezone),
      revision: Number(rep?.revision || 0),
      state: safeText(rep?.state) || undefined,
      contentHash: safeText(rep?.contentHash) || undefined,
      operators: asArray(rep?.sources).map((src) => safeText(src?.operator)).filter(Boolean),
    })),
    history: asArray(detail.history).map((h) => ({
      revision: Number(h?.revision || 0),
      createdAt: hotTime(h?.created_at || h?.createdAt, timezone),
      title: safeText(h?.title),
    })),
    links: asArray(detail.links).map((lk) => ({
      id: safeText(lk?.id),
      relation: safeText(lk?.relation),
    })),
  };
}

function mapHotInsights(raw, timezone) {
  if (!raw || typeof raw !== 'object') return null;
  return {
    asOf: raw.as_of ? hotTime(raw.as_of, timezone) : undefined,
    retrievedAt: raw.retrieved_at ? hotTime(raw.retrieved_at, timezone) : undefined,
    cacheStale: Boolean(raw.cache_stale),
    sourceLabel: safeText(raw.source_label || 'Golddata 主线研判'),
    aihotAvailable: Boolean(raw.aihot_status?.available),
    aihotMode: safeText(raw.aihot_status?.mode) || undefined,
    quantEnrichmentReady: Boolean(raw.quant_enrichment_ready),
    channels: asArray(raw.channels).map((ch) => ({
      id: safeText(ch?.id),
      label: safeText(ch?.label || ch?.id),
      count: Number(ch?.count || 0),
    })),
    briefings: asArray(raw.briefings).map((b) => ({
      id: safeText(b?.id),
      title: safeText(b?.title),
      badge: safeText(b?.badge) || undefined,
      summary: safeText(b?.summary),
      mode: safeText(b?.mode) || undefined,
      dailyDate: safeText(b?.daily_date) || undefined,
      href: sanitizeIntelHref(b?.href),
      items: asArray(b?.items).map((it) => ({
        eventId: safeText(it?.event_id) || undefined,
        storyId: safeText(it?.story_id) || undefined,
        rank: typeof it?.rank === 'number' ? it.rank : undefined,
        title: safeText(it?.title),
        quote: safeText(it?.quote) || undefined,
        reason: safeText(it?.reason) || undefined,
        kind: safeText(it?.kind) || undefined,
        originalUrl: sanitizeIntelHref(it?.original_url),
        aihotUrl: sanitizeIntelHref(it?.aihot_url),
        matchedThemes: asArray(it?.matched_themes).map((mt) => ({
          id: safeText(mt?.id),
          name: safeText(mt?.name),
          rank: safeText(mt?.rank) || undefined,
          stageLabel: safeText(mt?.stage_label) || undefined,
          stageTone: safeText(mt?.stage_tone) || undefined,
          return5d: typeof mt?.return_5d === 'number' ? mt.return_5d : null,
        })).filter((mt) => Boolean(mt.id && mt.name)),
      })),
    })),
    clusters: asArray(raw.clusters).map((c) => ({
      id: safeText(c?.id),
      rank: safeText(c?.rank || '01'),
      name: safeText(c?.name),
      title: safeText(c?.title || c?.name),
      group: safeText(c?.group) || undefined,
      isTradingActive: Boolean(c?.is_trading_active),
      channelBuckets: asArray(c?.channel_buckets).map((x) => safeText(x)).filter(Boolean),
      heatScore: Number(c?.heat_score || 60),
      catalystPriority: typeof c?.catalyst_priority === 'number' ? c.catalyst_priority : undefined,
      tradingStage: c?.trading_stage && typeof c.trading_stage === 'object'
        ? {
            code: safeText(c.trading_stage.code || 'main_trend'),
            label: safeText(c.trading_stage.label || '主升趋势'),
            tone: safeText(c.trading_stage.tone || 'blue'),
            reason: safeText(c.trading_stage.reason) || undefined,
            crowdingLabel: safeText(c.trading_stage.crowding_label) || undefined,
            crowdingPct: typeof c.trading_stage.crowding_pct === 'number' ? c.trading_stage.crowding_pct : null,
            crowdingDirection: safeText(c.trading_stage.crowding_direction) || undefined,
            trendLabel: safeText(c.trading_stage.trend_label) || undefined,
            industryName: safeText(c.trading_stage.industry_name) || undefined,
            pe: typeof c.trading_stage.pe === 'number' ? c.trading_stage.pe : null,
            prosperityScore: typeof c.trading_stage.prosperity_score === 'number' ? c.trading_stage.prosperity_score : null,
            quantAsOf: safeText(c.trading_stage.quant_as_of) || undefined,
          }
        : undefined,
      status: safeText(c?.status) || undefined,
      supportLevel: safeText(c?.support_level) || undefined,
      activityLabel: safeText(c?.activity_label) || undefined,
      activitySummary: safeText(c?.activity_summary) || undefined,
      thesis: safeText(c?.thesis),
      recentChange: safeText(c?.recent_change) || undefined,
      chainRaw: safeText(c?.chain_raw) || undefined,
      chainSteps: asArray(c?.chain_steps).map((x) => safeText(x)).filter(Boolean),
      market: c?.market && typeof c.market === 'object'
        ? {
            asOf: safeText(c.market.as_of) || undefined,
            benchmark: safeText(c.market.benchmark) || undefined,
            proxyCode: safeText(c.market.proxy_code) || undefined,
            proxyName: safeText(c.market.proxy_name) || undefined,
            return1d: typeof c.market.return_1d === 'number' ? c.market.return_1d : null,
            return5d: typeof c.market.return_5d === 'number' ? c.market.return_5d : null,
            return20d: typeof c.market.return_20d === 'number' ? c.market.return_20d : null,
            excess1d: typeof c.market.excess_1d === 'number' ? c.market.excess_1d : null,
            excess5d: typeof c.market.excess_5d === 'number' ? c.market.excess_5d : null,
            excess20d: typeof c.market.excess_20d === 'number' ? c.market.excess_20d : null,
            trendPoints: asArray(c.market.trend_points)
              .map((v) => Number(v))
              .filter((v) => Number.isFinite(v)),
          }
        : undefined,
      beneficiaries: asArray(c?.beneficiaries).map((b) => ({
        symbol: safeText(b?.symbol),
        rawSymbol: safeText(b?.raw_symbol) || undefined,
        name: safeText(b?.name || b?.symbol),
        market: safeText(b?.market) || undefined,
        role: safeText(b?.role) || undefined,
        isCore: Boolean(b?.is_core),
        pct1d: typeof b?.pct_1d === 'number' ? b.pct_1d : null,
        pct5d: typeof b?.pct_5d === 'number' ? b.pct_5d : null,
        price: typeof b?.price === 'number' ? b.price : null,
        currency: safeText(b?.currency) || undefined,
        logic: safeText(b?.logic) || undefined,
        source: safeText(b?.source) || undefined,
      })),
      divergences: asArray(c?.divergences).map((d) => ({
        thesis: safeText(d?.thesis),
        verify: safeText(d?.verify),
        kind: safeText(d?.kind || 'neutral'),
      })),
      milestones: asArray(c?.milestones).map((m) => ({
        window: safeText(m?.window),
        event: safeText(m?.event),
        check: safeText(m?.check),
      })),
      relatedEvents: asArray(c?.related_events).map((ev) => ({
        id: safeText(ev?.id),
        title: safeText(ev?.title),
        publishedAt: ev?.published_at ? hotTime(ev.published_at, timezone) : undefined,
        impact: safeText(ev?.impact) || undefined,
        kind: safeText(ev?.kind || '动态'),
        summary: safeText(ev?.summary) || undefined,
        source: safeText(ev?.source) || undefined,
      })),
      recentFlashes: asArray(c?.recent_flashes).map((fl) => ({
        id: safeText(fl?.id),
        title: safeText(fl?.title),
        summary: safeText(fl?.summary) || undefined,
        publishedAt: fl?.published_at ? hotTime(fl.published_at, timezone) : undefined,
        source: safeText(fl?.source) || undefined,
        origin: safeText(fl?.origin) || undefined,
        matchReason: safeText(fl?.match_reason) || undefined,
        url: sanitizeIntelHref(fl?.url),
      })),
      recentFlashCount: Number(c?.recent_flash_count || 0),
      docCount: Number(c?.doc_count || 0),
      updatedAt: c?.updated_at ? hotTime(c.updated_at, timezone) : undefined,
    })),
  };
}

export function projectHot(hotState = {}) {
  const s = hotState || {};
  const timezone = safeText(s.config?.timezone || 'Asia/Shanghai');
  const channelsRaw = asArray(s.channels);
  const validViews = new Set([
    'events',
    'sources',
    'channels',
    'briefs',
    'research',
    'follows',
    'plans',
  ]);
  const view = validViews.has(s.view) ? s.view : 'events';

  return {
    view,
    statusState: safeText(s.status?.state) || undefined,
    modelBlocked: s.status?.model === 'blocked_model',
    timezone,
    cutoff: s.cutoff ? hotTime(s.cutoff, timezone) : undefined,
    hasMore: Boolean(s.hasMore),
    insights: mapHotInsights(s.insights, timezone),
    insightsLoading: Boolean(s.insightsLoading),
    insightsError: safeText(s.insightsError) || undefined,
    watchlistItems: [
      ...new Map(
        asArray(s.watchlists)
          .flatMap((w) =>
            asArray(w?.items).map((entry) => ({
              asset: safeText(entry?.asset || entry?.code).trim().toUpperCase(),
              name: safeText(entry?.name || entry?.asset || entry?.code).trim(),
            })),
          )
          .filter((entry) => Boolean(entry.asset))
          .map((entry) => [entry.asset, entry]),
      ).values(),
    ],
    filters: {
      channelId: safeText(s.filters?.channelId) || undefined,
      sort: safeText(s.filters?.sort || 'recent'),
      q: safeText(s.filters?.q) || undefined,
      topic: safeText(s.filters?.topic) || undefined,
      institution: safeText(s.filters?.institution) || undefined,
      asset: safeText(s.filters?.asset) || undefined,
      from: safeText(s.filters?.from) || undefined,
      to: safeText(s.filters?.to) || undefined,
    },
    channels: channelsRaw.map((ch) => ({
      channelId: safeText(ch?.channel_id || ch?.channelId),
      name: safeText(ch?.config?.name || ch?.name || ch?.channel_id),
      version: Number(ch?.version || 0),
      topics: asArray(ch?.config?.topics || ch?.topics).map((t) => safeText(t)),
      configJson: ch?.config ? JSON.stringify(ch.config, null, 2) : undefined,
    })),
    events: asArray(s.events).map((ev) => ({
      canonicalId: safeText(ev?.canonicalId || ev?.id),
      title: safeText(ev?.title || '未命名事件'),
      revision: Number(ev?.revision || 1),
      occurredAt: hotTime(ev?.occurredAt || ev?.observedAt, timezone),
      effectiveAt: ev?.effectiveAt ? hotTime(ev.effectiveAt, timezone) : undefined,
      summary: safeText(ev?.summary || ev?.judgment?.reason) || undefined,
      channelScores: ev?.judgment
        ? [
            {
              channelId: safeText(s.filters?.channelId || 'default'),
              importance: ev.judgment.importance,
              heat: ev.judgment.heat,
              relevance: ev.judgment.relevance,
              increment: ev.judgment.informationIncrement,
            },
          ]
        : [],
      materialCount: Number(
        ev?.ruleEvidence?.reportCount ?? ev?.materialCount ?? 0,
      ),
    })),
    detail: mapHotDetail(s.detail, timezone, channelsRaw),
    selectedMaterialIds: asArray(s.selectedMaterialIds).map((id) => safeText(id)),
    brief: s.brief?.payload
      ? {
          briefId: safeText(s.brief.briefId),
          version: Number(s.brief.version || 1),
          cutoff: hotTime(s.brief.payload.cutoff, timezone),
          channelId: safeText(s.brief.payload.channel?.channel_id),
          markdownUrl: `/api/research/hot/briefs/${encodeURIComponent(s.brief.briefId)}/markdown?version=${Number(s.brief.version || 1)}`,
          docxUrl: `/api/research/hot/briefs/${encodeURIComponent(s.brief.briefId)}/docx?version=${Number(s.brief.version || 1)}`,
          contentHash: safeText(s.brief.contentHash),
          limitations: asArray(s.brief.payload.limitations).map((v) => safeText(v)),
          events: asArray(s.brief.payload.events)
            .map((ev) => mapHotDetail(ev, timezone, channelsRaw))
            .filter(Boolean),
        }
      : null,
    briefs: asArray(s.briefs).map((b) => ({
      briefId: safeText(b?.briefId),
      version: Number(b?.version || 1),
      channelId: safeText(b?.channelId),
      cutoff: hotTime(b?.cutoff, timezone),
    })),
    briefHasMore: Boolean(s.briefHasMore),
    follows: asArray(s.follows).map((f) => ({
      followId: safeText(f?.followId),
      version: Number(f?.version || 0),
      kind: safeText(f?.config?.kind),
      target: safeText(f?.config?.target),
      name: safeText(f?.config?.name),
      enabled: Boolean(f?.config?.enabled),
    })),
    plans: asArray(s.plans).map((p) => ({
      planId: safeText(p?.planId),
      version: Number(p?.version || 0),
      name: safeText(p?.config?.name),
      enabled: Boolean(p?.config?.enabled),
      scheduleLabel: p?.nextDueAt
        ? `下次触发 ${hotTime(p.nextDueAt, p.config?.timezone || timezone)}`
        : undefined,
      channelId: safeText(p?.config?.channelId) || undefined,
      firstRunAt: safeText(p?.config?.firstRunAt) || undefined,
      intervalSeconds: Number.isFinite(Number(p?.config?.intervalSeconds))
        ? Number(p.config.intervalSeconds)
        : undefined,
      windowSeconds: Number.isFinite(Number(p?.config?.windowSeconds))
        ? Number(p.config.windowSeconds)
        : undefined,
      maxEvents: Number.isFinite(Number(p?.config?.maxEvents))
        ? Number(p.config.maxEvents)
        : undefined,
      timezone: safeText(p?.config?.timezone) || undefined,
      sort: safeText(p?.config?.sort) || undefined,
    })),
    selectedPlanId: safeText(s.selectedPlan) || undefined,
    editPlan: safeText(s.editPlan) || undefined,
    editPlanVersion: Number.isFinite(Number(s.editPlanVersion))
      ? Number(s.editPlanVersion)
      : undefined,
    planDraft:
      s.planDraft && typeof s.planDraft === 'object'
        ? {
            name: safeText(s.planDraft.name) || undefined,
            channelId: safeText(s.planDraft.channelId) || undefined,
            firstRunAt: safeText(s.planDraft.firstRunAt) || undefined,
            intervalSeconds: s.planDraft.intervalSeconds,
            windowSeconds: s.planDraft.windowSeconds,
            maxEvents: s.planDraft.maxEvents,
            timezone: safeText(s.planDraft.timezone) || undefined,
            sort: safeText(s.planDraft.sort) || undefined,
            enabled:
              typeof s.planDraft.enabled === 'boolean' ? s.planDraft.enabled : undefined,
          }
        : null,
    planRuns: asArray(s.planRuns).map((r) => ({
      runId: safeText(r?.runId),
      status: safeText(r?.state || r?.status || 'unknown'),
      createdAt: r?.dueAt ? hotTime(r.dueAt, timezone) : undefined,
      summary: safeText(r?.errorCode || r?.queueState) || undefined,
    })),
    sources: asArray(s.sources).map((src) => ({
      id: safeText(src?.id),
      name: safeText(src?.operator || src?.name || src?.id),
      enabled: Boolean(src?.enabled),
      coverage: safeText(src?.latest_snapshot?.coverage || src?.collection_state),
      parsedCount: src?.pending_items ?? undefined,
      frequencySeconds: Number(src?.frequency_seconds ?? src?.frequencySeconds ?? 0),
      catalogActivationAllowed:
        src?.catalog_activation_allowed !== undefined
          ? src.catalog_activation_allowed !== false
          : src?.catalogActivationAllowed !== false,
    })),
    researchRows: asArray(s.researchRows).map((row) => ({
      runId: safeText(row?.runId),
      title: safeText(row?.title || 'Hot 研究'),
      runState: safeText(row?.runState || 'unknown'),
      deliveryState: safeText(row?.deliveryState || 'not_generated'),
      stateVerified: Boolean(row?.stateVerified),
      errorCode: safeText(row?.errorCode) || undefined,
      updatedAt: row?.updatedAt
        ? hotTime(
            typeof row.updatedAt === 'number' ? row.updatedAt * 1000 : row.updatedAt,
            timezone,
          )
        : undefined,
      sessionId: safeText(row?.sessionId) || undefined,
      targetMode: row?.targetMode === 'claw' ? 'claw' : 'fingpt',
      manifestHash: safeText(row?.manifestHash) || undefined,
      artifacts: asArray(row?.artifacts).map((file) => ({
        id: safeText(file?.id),
        name: safeText(file?.name),
        url: sanitizeIntelHref(file?.url),
        format: safeText(file?.format) || undefined,
        verified: Boolean(file?.verified),
        changed: Boolean(file?.changed),
        sha256: safeText(file?.sha256) || undefined,
      })),
    })),
    researchHasMore: Boolean(s.researchHasMore),
    researchDraft: s.researchDraft
      ? {
          runId: safeText(s.researchDraft.runId),
          state: safeText(s.researchDraft.state),
        }
      : null,
    pendingRequestId: safeText(
      s.pending?.body?.requestId || s.pending?.body?.runId,
    ) || undefined,
    editChannel: safeText(s.editChannel) || undefined,
    editVersion: Number.isFinite(Number(s.editVersion)) ? Number(s.editVersion) : undefined,
    channelDraftJson: s.channelDraft
      ? JSON.stringify(s.channelDraft, null, 2)
      : undefined,
  };
}

function formatCoverageLabel(value) {
  if (value === 'evidence_only') return '仅本档案冻结证据';
  if (value?.status === 'frozen_evidence' && value.scope === 'personal') {
    return '当前账户已归档材料';
  }
  if (value === 'not_scanned' || value?.status === 'not_scanned') return '尚未扫描';
  if (
    Number.isSafeInteger(value?.accepted) &&
    Number.isSafeInteger(value?.evidence_total) &&
    value.accepted >= 0 &&
    value.evidence_total >= value.accepted
  ) {
    const cutoff =
      typeof value.as_of === 'string' ? `截止时点：${value.as_of}` : '截止时点未确认';
    const eligible =
      value.eligible === true
        ? '扫描资格已满足'
        : value.eligible === false
          ? '扫描资格不足'
          : '扫描资格未确认';
    return `已核验 ${value.accepted}/${value.evidence_total} · ${cutoff} · ${eligible}`;
  }
  return typeof value === 'string' ? value : '覆盖未确认';
}

export function projectDossiers(dossierState = {}, route = {}) {
  const s = dossierState || {};
  const mode =
    s.mode === 'signals' || (route?.page === 'intel' && route?.intelTab === 'signals')
      ? 'signals'
      : 'dossiers';
  const filteredSignals = filterDossierSignals(
    s.signals,
    s.query || '',
    s.signalKind || 'all',
  );
  const d = s.detail;
  return {
    mode,
    selectedId: safeText(s.id || route?.dossierId || ''),
    includeArchived: Boolean(s.includeArchived),
    query: safeText(s.query),
    signalKind: safeText(s.signalKind || 'all'),
    forbidden: Boolean(s.forbidden),
    detailLoading: Boolean(s.detailLoading),
    timelineError: safeText(s.timelineError) || undefined,
    nextCursor: s.nextCursor || null,
    timelineCursor: s.timelineCursor || null,
    items: asArray(s.items).map((item) => ({
      id: safeText(item?.id),
      title: safeText(item?.title || '未命名档案'),
      revision: Number(item?.revision || 1),
      archived: Boolean(item?.archived),
      updatedAt: safeText(item?.updated_at || item?.updatedAt) || undefined,
      subject: item?.subject
        ? {
            kind: safeText(item.subject.kind),
            key: safeText(item.subject.key),
            label: safeText(item.subject.label),
          }
        : undefined,
    })),
    detail: d
      ? {
          id: safeText(d.id),
          title: safeText(d.title || '未命名档案'),
          revision: Number(d.revision || 1),
          archived: Boolean(d.archived),
          updatedAt: safeText(d.updated_at || d.updatedAt) || undefined,
          subject: d.subject
            ? {
                kind: safeText(d.subject.kind),
                key: safeText(d.subject.key),
                label: safeText(d.subject.label),
              }
            : undefined,
          tracking: d.tracking
            ? {
                enabled: d.tracking.enabled === true,
                eligible: d.tracking.eligible === true,
                reason: safeText(d.tracking.reason) || undefined,
              }
            : undefined,
          records: asArray(d.records).map((rec) => ({
            id: safeText(rec?.record_id || rec?.id),
            kind: safeText(rec?.kind || 'opinion'),
            state: safeText(rec?.state || 'open'),
            title: safeText(rec?.title || '研究记录'),
            body: safeText(rec?.body),
            reason: safeText(rec?.reason) || undefined,
            revision: Number(rec?.revision || rec?.version || 1),
            updatedAt: safeText(rec?.updated_at || rec?.updatedAt) || undefined,
            createdAt: safeText(rec?.created_at || rec?.createdAt) || undefined,
            watchFrom: rec?.watch_from ?? null,
            watchUntil: rec?.watch_until ?? null,
            evidenceIds: asArray(rec?.evidence_ids).map((id) => safeText(id)),
          })),
          evidence: asArray(d.evidence).map((ev) => ({
            id: safeText(ev?.id),
            title: safeText(ev?.title || ev?.reference?.id || ev?.id),
            source: safeText(ev?.source || ev?.provider || ev?.source_session_id || '待核验'),
            publishedAt: safeText(ev?.published_at || ev?.first_public_at) || undefined,
            retrievedAt: safeText(ev?.retrieved_at || ev?.acquired_at) || undefined,
            sha256: safeText(ev?.sha256 || ev?.content_hash) || undefined,
            locator: safeText(ev?.locator) || undefined,
            state: safeText(ev?.state) || undefined,
            errorCode: safeText(ev?.error_code) || undefined,
          })),
          links: asArray(d.links).map((lk) => ({
            id: safeText(lk?.id),
            title: safeText(lk?.title || lk?.reference?.id || lk?.id || '研究成果'),
            type: safeText(lk?.type || lk?.kind || lk?.reference?.type) || undefined,
            quality: dossierQuality(lk),
            sourceSessionId: safeText(lk?.source_session_id || lk?.session_id) || undefined,
            sessionHref: sanitizeIntelHref(dossierSessionHref(lk)),
            state: safeText(lk?.state) || undefined,
            errorCode: safeText(lk?.error_code) || undefined,
          })),
        }
      : null,
    timeline: asArray(s.timeline).map((item) => ({
      title: safeText(item?.title || item?.kind || '档案更新'),
      body: safeText(item?.body) || undefined,
      reason: safeText(item?.reason || item?.action) || undefined,
      revision: item?.revision ?? item?.version ?? undefined,
      createdAt: safeText(item?.created_at || item?.updated_at) || undefined,
    })),
    signals: filteredSignals.map((sig) => ({
      id: safeText(sig?.id),
      dossierId: safeText(sig?.dossier_id || sig?.dossierId),
      title: safeText(sig?.title || '待核验信号'),
      kind: safeText(sig?.signal_type || sig?.kind || 'signal'),
      state: safeText(sig?.state || 'open'),
      body: safeText(sig?.body || sig?.reason) || undefined,
      asOf: safeText(sig?.as_of || sig?.created_at) || undefined,
      source: safeText(sig?.source) || undefined,
      coverage: sig?.coverage ? formatCoverageLabel(sig.coverage) : undefined,
      stale: Boolean(sig?.stale),
      missing: asArray(sig?.missing).map((m) => safeText(typeof m === 'object' ? m?.code : m)),
      evidenceIds: asArray(sig?.evidence_ids).map((id) => safeText(id)),
    })),
    coverageLabel: s.coverage ? formatCoverageLabel(s.coverage) : undefined,
    missingLabels: asArray(s.missing).map((m) => safeText(typeof m === 'object' ? m?.code : m)),
    scanCoverageLabel: s.scanCoverage ? formatCoverageLabel(s.scanCoverage) : undefined,
    scanMissingLabels: asArray(s.scanMissing).map((m) => safeText(typeof m === 'object' ? m?.code : m)),
    activeForm: ['create', 'record', 'evidence', 'link'].includes(s.form) ? s.form : '',
    formValues:
      s.form && s.forms?.[s.form]
        ? Object.fromEntries(
            Object.entries(s.forms[s.form]).map(([k, v]) => [k, safeText(v)]),
          )
        : {},
    review: s.review
      ? {
          name: safeText(s.review.name),
          revision: s.review.revision,
          values: Object.fromEntries(
            Object.entries(s.review.values || {}).map(([k, v]) => [k, safeText(v)]),
          ),
        }
      : null,
    preview: s.preview
      ? {
          state: safeText(s.preview.state || 'available'),
          linkQuality: s.preview.link ? dossierQuality(s.preview.link) : undefined,
          isSession: s.preview.link?.type === 'session',
          isBinary: s.preview.projection === 'binary_source',
          content:
            typeof s.preview.content === 'string'
              ? s.preview.content.slice(0, 30000)
              : undefined,
          truncated:
            s.preview.truncated === true ||
            (typeof s.preview.content === 'string' && s.preview.content.length > 30000),
        }
      : null,
    previewError: safeText(s.previewError) || undefined,
    handoffAction: safeText(s.forms?.handoff?.action || 'update_view'),
  };
}

export function projectTimelineEventLab(eventLabInput = {}, callbacks = {}) {
  const s = eventLabInput?.state || eventLabInput || {};
  const payloadOf = (rec) => rec?.payload || rec || {};
  const rows = asArray(s.data?.items || s.rows).map((rec) => {
    const val = payloadOf(rec);
    return {
      id: safeText(rec?.id),
      revision: rec?.revision,
      title: safeText(val.title || rec?.title || rec?.id || '未命名事件'),
      category: safeText(val.category || rec?.category) || undefined,
      occursAt: safeText(
        val.occurs_at || val.start_at || val.start_date || val.occurrence_start || rec?.occursAt,
      ) || undefined,
      occurrenceStart: safeText(val.occurrence_start || rec?.occurrenceStart) || undefined,
      occurrenceEnd: val.occurrence_end ?? rec?.occurrenceEnd ?? null,
      datePrecision: safeText(val.date_precision || rec?.datePrecision) || undefined,
      markets: asArray(val.markets || rec?.markets).map((m) => safeText(m)),
      lifecycle: safeText(val.lifecycle || rec?.lifecycle) || undefined,
      admission: safeText(val.admission || rec?.admission) || undefined,
      status: safeText(val.status || rec?.status) || undefined,
      supersededBy: val.superseded_by ?? rec?.supersededBy ?? null,
      description: safeText(val.description || rec?.description) || undefined,
      firstObserved: safeText(val.first_observed || rec?.firstObserved) || undefined,
      sourcePublishedAt: safeText(val.source_published_at || rec?.sourcePublishedAt) || undefined,
    };
  });

  const detailRaw = s.detail;
  let detail = null;
  if (detailRaw && typeof detailRaw === 'object') {
    const val = payloadOf(detailRaw);
    const cp = val.checkpoint;
    const canContinueSource =
      Boolean(
        val.state === 'completed' &&
          cp &&
          ((cp.next_page !== null && cp.next_page !== undefined) ||
            (cp.next_offset !== null && cp.next_offset !== undefined)),
      ) || Boolean(detailRaw.canContinueSource);
    detail = {
      id: safeText(detailRaw.id || s.detailEventId) || undefined,
      revision: detailRaw.revision,
      kind: s.detailKind || detailRaw.kind || 'event_detail',
      title: safeText(val.spec?.title || val.title || val.label || detailRaw.title || '研究证据与结果'),
      validationStatus: safeText(val.validation?.status) || undefined,
      calendarBasis: safeText(val.calendar_basis) || undefined,
      event: rows.find((r) => r.id === (detailRaw.id || s.detailEventId)) || {
        id: safeText(detailRaw.id || s.detailEventId),
        revision: detailRaw.revision,
        title: safeText(val.title || detailRaw.title || '未命名事件'),
        category: safeText(val.category) || undefined,
        occurrenceStart: safeText(val.occurrence_start) || undefined,
        occurrenceEnd: val.occurrence_end ?? null,
        datePrecision: safeText(val.date_precision) || undefined,
        markets: asArray(val.markets).map((m) => safeText(m)),
        lifecycle: safeText(val.lifecycle) || undefined,
        admission: safeText(val.admission) || undefined,
        supersededBy: val.superseded_by ?? null,
        description: safeText(val.description) || undefined,
        firstObserved: safeText(val.first_observed) || undefined,
        sourcePublishedAt: safeText(val.source_published_at) || undefined,
      },
      versions: asArray(detailRaw.items).map((v) => ({
        revision: Number(v?.revision || 0),
        title: safeText(payloadOf(v).title || v?.id || '版本'),
        revisionReason: safeText(payloadOf(v).revision_reason) || undefined,
      })),
      splitChildren: asArray(detailRaw.children).map((c) => ({
        id: safeText(c?.id),
        title: safeText(payloadOf(c).title || c?.id || '子事件'),
        revision: Number(c?.revision || 1),
      })),
      canContinueSource,
      rawJson: JSON.stringify(detailRaw, null, 2),
    };
  }

  const scheduleSources = asArray(s.sources);
  const selectedScheduleSource =
    safeText(s.scheduleSource) || safeText(scheduleSources[0]?.id);
  const matchedScheduleSource = scheduleSources.find(
    (src) => safeText(src?.id) === selectedScheduleSource,
  );
  const rawScheduleDraft =
    (selectedScheduleSource && s.scheduleDrafts?.[selectedScheduleSource]) ||
    s.scheduleDraft ||
    matchedScheduleSource?.schedule?.payload ||
    matchedScheduleSource?.schedule;
  const scheduleDraft =
    selectedScheduleSource || rawScheduleDraft || matchedScheduleSource
      ? {
          expectedRevision:
            rawScheduleDraft?.expected_revision ??
            rawScheduleDraft?.expectedRevision ??
            matchedScheduleSource?.schedule?.revision,
          enabled: Boolean(
            rawScheduleDraft?.enabled ?? matchedScheduleSource?.schedule?.enabled,
          ),
          intervalHours: Number(
            rawScheduleDraft?.interval_hours ??
              rawScheduleDraft?.intervalHours ??
              (['gdelt', 'ucdp'].includes(selectedScheduleSource) ? 1 : 24),
          ),
        }
      : undefined;

  return {
    view: 'timeline',
    title: '事件时间线',
    loading: Boolean(s.loading),
    busy: Boolean(s.busy),
    error: safeText(s.error) || null,
    filters: {
      period: safeText(s.filters?.period || 'future'),
      market: safeText(s.filters?.market),
      category: safeText(s.filters?.category),
      start: safeText(s.filters?.start),
      end: safeText(s.filters?.end),
      q: safeText(s.filters?.q),
    },
    rows,
    selectedIds: asArray(s.selected || s.selectedIds).map((id) => safeText(id)),
    hasMore: Boolean(s.data?.next_cursor || s.hasMore),
    sources: scheduleSources.map((src) => ({
      id: safeText(src?.id),
      name: safeText(src?.label || src?.name || src?.id),
      enabled: Boolean(src?.enabled),
      requiresCredentials: Boolean(src?.requires_credentials || src?.requires_token),
      coverageEnd: safeText(src?.coverage_end) || undefined,
    })),
    scheduleSource: selectedScheduleSource,
    scheduleDraft,
    detail,
    onFilterChange: callbacks.onEventFilterChange,
    onApplyFilters: callbacks.onEventApplyFilters,
    onSelectEvent: callbacks.onEventSelect,
    onOpenEventDetail: callbacks.onEventOpenDetail,
    onConfirmEvent: callbacks.onEventConfirm,
    onRejectEvent: callbacks.onEventReject,
    onFreezeEvent: callbacks.onEventFreeze,
    onOpenCoverage: callbacks.onEventOpenCoverage,
    onLoadMore: callbacks.onEventLoadMore,
    onCreateEvent: callbacks.onEventCreate,
    onMergeEvents: callbacks.onEventMerge,
    onReviseEvent: callbacks.onEventRevise,
    onSplitEvent: callbacks.onEventSplit,
    onViewEventVersions: callbacks.onEventViewVersions,
    onViewEventVersion: callbacks.onEventViewVersion,
    onViewLatestEvent: callbacks.onEventViewLatest,
    onRefreshSource: callbacks.onEventRefreshSource,
    onSelectScheduleSource: callbacks.onEventSelectScheduleSource,
    onSaveSchedule: callbacks.onEventSaveSchedule,
    onContinueSource: callbacks.onEventContinueSource,
    onCloseDetail: callbacks.onEventCloseDetail,
    onSubmitAction: callbacks.onEventSubmitAction,
  };
}

export function projectSearch({ route = {}, catalog = {}, workbench = {} } = {}) {
  const kind = SEARCH_KIND_MAP[route?.searchKind || route?.section] || 'market';
  const definition = SECTIONS.find((item) => item[0] === kind) || SECTIONS[0];
  const dataCatalog = catalog?.dataCatalog || {};
  const cap = asArray(dataCatalog.capabilities).find((c) => c?.id === definition[3]) || null;
  const sourceIds = new Set(
    asArray(dataCatalog.bindings)
      .filter((b) => b?.capability_id === cap?.id)
      .map((b) => b.source_id),
  );
  const bindings = asArray(dataCatalog.sources).filter(
    (src) => sourceIds.has(src?.id) && src?.readiness?.callable,
  );
  const draft = workbench?.queryDraft || {};
  const parameters = draft.parameters || {};
  const requestedSource = safeText(draft.source || 'auto');
  const selectedSource =
    requestedSource === 'auto' || bindings.some((b) => b.id === requestedSource)
      ? requestedSource
      : 'auto';

  const latest =
    workbench?.latestQuery ||
    asArray(workbench?.queries)
      .filter((q) => q?.section === kind)
      .sort((a, b) => (b?.created_at || 0) - (a?.created_at || 0))[0] ||
    null;

  const tabs = [
    { id: 'market', label: '新闻', href: '#/intel/search?kind=news', active: kind === 'market' },
    { id: 'industry', label: '研报', href: '#/intel/search?kind=research', active: kind === 'industry' },
    { id: 'documents', label: '公告', href: '#/intel/search?kind=announcements', active: kind === 'documents' },
  ];

  return {
    kind,
    tabs,
    description: safeText(definition[2]),
    capability: cap
      ? {
          id: safeText(cap.id),
          description: safeText(cap.description) || undefined,
          sourceCount: Number(cap.source_count ?? 0),
          callableSourceCount: Number(cap.callable_source_count ?? 0),
        }
      : null,
    callable: Number(cap?.callable_source_count ?? 0) > 0,
    sourceOptions: [
      { value: 'auto', label: '自动选择' },
      ...bindings.map((src) => ({
        value: safeText(src.id),
        label: safeText(src.name || src.id),
      })),
    ],
    selectedSource,
    sourceFallbackNotice: selectedSource !== requestedSource,
    routeQuery: safeText(route?.searchQuery || ''),
    query: safeText(parameters.query || ''),
    limit: Number(parameters.limit ?? 20),
    handoffSessionId: safeText(latest?.session_id) || undefined,
    handoffDatasetIds: latest?.dataset?.dataset_id
      ? [safeText(latest.dataset.dataset_id)]
      : [],
    latestQuery: latest
      ? {
          status: safeText(latest.status),
          failureCode: safeText(latest.failure_code) || undefined,
          provider: safeText(latest.dataset?.provider || latest.dataset?.source) || undefined,
          datasetStatus: safeText(latest.dataset?.status) || undefined,
          rowCount: latest.dataset?.row_count ?? undefined,
          asOf: safeText(
            latest.dataset?.as_of || latest.dataset?.actual_range?.end_date,
          ) || undefined,
          missing: asArray(latest.dataset?.missing).map((v) => safeText(v)),
          limitations: asArray(latest.dataset?.limitations).map((v) => safeText(v)),
        }
      : null,
  };
}

function flattenReadingTreeText(nodes, depth = 0) {
  if (depth > 32) return '';
  return asArray(nodes)
    .map((node) => {
      if (typeof node?.text === 'string') return node.text;
      const body = flattenReadingTreeText(node?.children, depth + 1);
      if (node?.tag === 'a') {
        const safe = sanitizeIntelHref(node?.attrs?.href);
        return safe ? `[${body}](${safe})` : body;
      }
      if (/^h[1-6]$/.test(node?.tag || '')) {
        return `\n${'#'.repeat(Number(node.tag[1]))} ${body}\n\n`;
      }
      if (node?.tag === 'li') return `- ${body}\n`;
      if (['p', 'div', 'blockquote', 'br'].includes(node?.tag)) return `${body}\n\n`;
      return body;
    })
    .join('');
}

export function projectAihot(aihotState = {}, route = {}) {
  const s = aihotState || {};
  const validTabs = new Set([
    'daily',
    'hot',
    'weekly',
    'monthly',
    'archive',
    'manage',
    'item',
    'story',
    'topic',
  ]);
  const tab = validTabs.has(s.tab)
    ? s.tab
    : validTabs.has(route?.aihotTab)
      ? route.aihotTab
      : 'daily';
  const kind = Object.hasOwn(aihotKinds, s.kind)
    ? s.kind
    : Object.hasOwn(aihotKinds, tab)
      ? tab
      : 'daily';
  const date = safeText(s.date || route?.aihotDate || '');
  const editions = asArray(s.editions).map((ed) => ({
    key: safeText(ed?.key),
    title: ed?.title !== undefined ? safeText(ed.title) : undefined,
    date: safeText(ed?.date || ed?.key) || undefined,
  }));
  const recentEditions = editions.slice(0, 3).map((ed, idx) => ({
    key: ed.key,
    label: idx === 0 ? '最新一期' : ed.key,
    href: aihotReportHash(kind, ed.key),
    active: ed.key === date,
  }));

  let report = null;
  if (s.report && typeof s.report === 'object') {
    const { pages } = pagesOf(s.report);
    report = {
      key: safeText(s.report.key || date),
      title: safeText(s.report.lead?.title || s.report.title || `AI ${aihotKinds[kind] || '日报'}`),
      summary: safeText(s.report.lead?.leadParagraph || s.report.overview) || undefined,
      pages: pages.map((p) => ({
        id: safeText(p.id),
        label: safeText(p.label),
        items: asArray(p.items).map((item, idx) => ({
          id: safeText(item?.itemId || item?.id || `item-${idx}`),
          title: safeText(item?.title || '未命名资讯'),
          summary: safeText(item?.summary) || undefined,
          source: safeText(item?.sourceName) || undefined,
          href:
            item?.available === false
              ? undefined
              : item?.itemId || item?.id
                ? `#/aihot/item/${encodeURIComponent(item.itemId || item.id)}`
                : sanitizeIntelHref(item?.sourceUrl),
        })),
      })),
      flashes: asArray(s.report.flashes).map((fl, idx) => ({
        id: safeText(fl?.itemId || fl?.id || `flash-${idx}`),
        title: safeText(fl?.title),
        time: safeText(fl?.sourceName) || undefined,
        summary: safeText(fl?.summary) || undefined,
      })),
    };
  }

  const hotEntries = asArray(s.hot?.entries)
    .filter((entry) => Number.isInteger(entry?.rank) && entry.rank > 0 && entry.rank <= 10)
    .map((entry) => ({
      id: safeText(entry.story?.publicId || entry.id || `rank-${entry.rank}`),
      rank: entry.rank,
      title: safeText(entry.story?.title || entry.title || '热点话题'),
      heat: Number.isFinite(entry.heat) ? String(Math.round(entry.heat)) : '—',
      summary: safeText(entry.summary) || undefined,
      href: entry.story?.publicId
        ? `#/aihot/story/${encodeURIComponent(entry.story.publicId)}`
        : undefined,
      tag: asArray(entry.badges)[0] ? safeText(entry.badges[0]) : undefined,
      participants: asArray(entry.participants).map((p) => ({
        name: safeText(p?.name),
        kind: safeText(p?.kind),
      })),
      participantCount: Number.isInteger(entry.participantCount)
        ? entry.participantCount
        : asArray(entry.participants).length,
      sourceCount: entry.sourceCount,
      trend: safeText(entry.trend) || undefined,
      trendPct: entry.trendPct ?? null,
      latest: safeText(entry.latest) || undefined,
      spark: asArray(entry.spark).filter((v) => typeof v === 'number' && Number.isFinite(v)),
    }));

  let detail = null;
  if (['item', 'story', 'topic'].includes(tab) && s.detail && typeof s.detail === 'object') {
    const d = s.detail;
    if (tab === 'item') {
      const md = d.body?.content?.length
        ? sanitizeMarkdownLinks(articleMarkdown(d))
        : safeText(d.summary);
      detail = {
        kind: 'item',
        id: safeText(d.id || route?.aihotId),
        title: safeText(d.title || 'AI 资讯正文'),
        markdown: md,
        meta: `${safeText(d.source?.name || '')}${d.author ? ` · ${safeText(d.author)}` : ''}`,
        actionNotice: safeText(d.actionNotice) || undefined,
        groupReports: asArray(d.groupReports).map((r) => ({
          title: safeText(r?.title),
          source: safeText(r?.source?.name || r?.sourceName) || undefined,
          url: sanitizeIntelHref(r?.sourceUrl || r?.url),
        })),
        groupLoading: Boolean(d.groupLoading),
        groupError: safeText(d.groupError) || undefined,
      };
    } else if (tab === 'story') {
      const filter = ['all', 'official', 'selected'].includes(s.filter) ? s.filter : 'all';
      const order = s.order === 'asc' ? 'asc' : 'desc';
      const timeline = [...asArray(d.timeline)]
        .filter((row) =>
          filter === 'official'
            ? row?.source?.firstParty
            : filter === 'selected'
              ? row?.selected
              : true,
        )
        .sort(
          (a, b) =>
            safeText(a?.publishedAt || a?.firstReportAt).localeCompare(
              safeText(b?.publishedAt || b?.firstReportAt),
            ) * (order === 'asc' ? 1 : -1),
        );
      detail = {
        kind: 'story',
        id: safeText(d.publicId || route?.aihotId),
        title: safeText(d.title || '事件专题'),
        markdown: sanitizeMarkdownLinks(d.digest || d.summary || d.excerpt?.text),
        meta: `${safeText(d.reportCount ?? asArray(d.timeline).length)} 篇报道 · ${safeText(d.sourceCount ?? '—')} 个来源`,
        items: timeline.map((row, idx) => ({
          id: safeText(row?.itemId || row?.id || `story-item-${idx}`),
          title: safeText(row?.title || '报道'),
          summary: safeText(row?.summary) || undefined,
          href:
            row?.available === false
              ? undefined
              : row?.itemId || row?.id
                ? `#/aihot/item/${encodeURIComponent(row.itemId || row.id)}`
                : sanitizeIntelHref(row?.sourceUrl),
          official: Boolean(row?.source?.firstParty),
        })),
      };
    } else {
      detail = {
        kind: 'topic',
        id: safeText(d.topic?.slug || route?.aihotId),
        title: safeText(d.topic?.name || '主题专题'),
        markdown: sanitizeMarkdownLinks(d.topic?.definition),
        meta: `${safeText(d.topic?.total ?? '—')} 篇精选`,
        items: asArray(d.items).map((row, idx) => ({
          id: safeText(row?.itemId || row?.id || `topic-item-${idx}`),
          title: safeText(row?.title || '报道'),
          summary: safeText(row?.summary) || undefined,
          href:
            row?.available === false
              ? undefined
              : row?.itemId || row?.id
                ? `#/aihot/item/${encodeURIComponent(row.itemId || row.id)}`
                : sanitizeIntelHref(row?.sourceUrl),
          official: Boolean(row?.source?.firstParty),
        })),
      };
    }
  }

  const openMonths = [];
  if (s.openMonths instanceof Map) {
    for (const [m, isOpen] of s.openMonths.entries()) {
      if (isOpen) openMonths.push(m);
    }
  } else if (Array.isArray(s.openMonths)) {
    openMonths.push(...s.openMonths.map((m) => safeText(m)));
  }

  const months = {};
  if (editions.length && (tab === 'daily' || tab === 'weekly' || tab === 'monthly' || tab === 'archive')) {
    for (const g of archiveGroups(kind, editions)) {
      months[g.id] = {
        items: g.items.map((item) => ({ key: item.key, title: item.title })),
      };
    }
  }
  if (s.months && typeof s.months === 'object') {
    for (const [key, val] of Object.entries(s.months)) {
      const existing = months[key] || {};
      months[key] = {
        loading: Boolean(val?.loading),
        error: safeText(val?.error) || undefined,
        items: val?.items
          ? asArray(val.items).map((item) => ({
              key: safeText(item?.key),
              title: item?.title !== undefined ? safeText(item.title) : undefined,
            }))
          : existing.items,
      };
    }
  }

  return {
    tab,
    kind,
    date,
    backHash: sanitizeIntelHref(s.backHash) || '#/aihot/daily',
    canManage: s.canManage !== false,
    editions,
    recentEditions,
    report,
    hotEntries,
    detail,
    filter: ['all', 'official', 'selected'].includes(s.filter) ? s.filter : 'all',
    order: s.order === 'asc' ? 'asc' : 'desc',
    outlineOpen: Boolean(s.outlineOpen),
    months,
    openMonths,
    management: s.management
      ? {
          accessDenied: Boolean(s.management.accessDenied),
          section: safeText(s.management.section || 'sources'),
          status: safeText(s.management.status?.state || s.management.status || ''),
          data:
            s.management.data && typeof s.management.data === 'object'
              ? JSON.parse(JSON.stringify(s.management.data))
              : null,
          selection:
            (s.management.draft || s.management.selection) &&
            typeof (s.management.draft || s.management.selection) === 'object'
              ? JSON.parse(JSON.stringify(s.management.draft || s.management.selection))
              : null,
          sourceDetail:
            s.management.sourceDetail && typeof s.management.sourceDetail === 'object'
              ? JSON.parse(JSON.stringify(s.management.sourceDetail))
              : null,
          preview:
            s.management.preview && typeof s.management.preview === 'object'
              ? JSON.parse(JSON.stringify(s.management.preview))
              : null,
        }
      : null,
  };
}

export function intelWorkspaceModel({
  route = {},
  state = {},
  catalog = {},
  intelController = null,
  discoveryController = null,
  dossierController = null,
  hotController = null,
  aihotState = null,
  eventResearch = null,
  workbench = null,
  notices = [],
  callbacks = {},
} = {}) {
  const view = resolveIntelView(route);
  const intelState = intelController?.state || intelController || {};
  const discoveryState = discoveryController?.state || discoveryController || {};
  const dossierState = dossierController?.state || dossierController || {};
  const hotState = hotController?.state || hotController || {};
  const resolvedAihot = aihotState?.state || aihotState || {};

  const titles = {
    intel: ['研究情报', '跨来源阅读资讯，追踪事件变化与原文证据。'],
    discovery: ['实时资讯', '研究情报 / 实时资讯 · 财联社 7×24 与 Golddata 多源实时聚合。'],
    hot: ['热点洞察', '研究情报 / 热点洞察 · 主线产业链拆解、预期差与验证节点。'],
    dossiers:
      route?.page === 'intel' && route?.intelTab === 'signals'
        ? ['机会与风险', '关注对象的证据变化与待验证信号；扫描不会自动改写观点。']
        : ['长期研究档案', '跨会话积累判断、原始证据与受控研究成果。'],
    chain: ['产业图谱', '按产业链与环节查看公司归属。'],
    timeline: ['财经日历', '研究情报 / 财经日历 · 全球宏观、公司交易、产业大会与中/美/港休市一站式工作台。'],
    search: ['研究洞察', '研究情报 / 研究洞察 · 卖方研报、公司公告、业绩纪要与本地知识库。'],
    aihot: ['AI 资讯', '本机自主资讯库 · 按日报、周报、月报与热点榜浏览。'],
  };
  const [title, subtitle] = titles[view] || titles.intel;

  const loading = Boolean(
    (view === 'intel' &&
      (intelState.entries?.[intelState.tab || route?.intelTab || 'overview']?.loading ||
        intelState.detailLoading)) ||
      (view === 'discovery' && discoveryState.loading) ||
      (view === 'hot' && hotState.loading) ||
      (view === 'dossiers' && (dossierState.loading || dossierState.detailLoading)) ||
      (view === 'timeline' && eventResearch?.state?.loading) ||
      (view === 'search' && workbench?.busy) ||
      (view === 'aihot' && (resolvedAihot.loading || resolvedAihot.management?.loading)),
  );

  const busy = Boolean(
    (view === 'hot' && hotState.busy) ||
      (view === 'dossiers' && Boolean(dossierState.busy)) ||
      (view === 'timeline' && eventResearch?.state?.busy) ||
      (view === 'search' && workbench?.busy),
  );

  const error =
    (view === 'intel' &&
      (intelState.entries?.[intelState.tab || route?.intelTab || 'overview']?.error || null)) ||
    (view === 'discovery' && (discoveryState.error || null)) ||
    (view === 'hot' && (hotState.error || null)) ||
    (view === 'dossiers' && (dossierState.error || null)) ||
    (view === 'timeline' && (eventResearch?.state?.error || null)) ||
    (view === 'aihot' && (resolvedAihot.error || resolvedAihot.management?.error || null)) ||
    (state?.error ? safeText(state.error) : null) ||
    null;

  const message =
    (view === 'hot' && (hotState.message || null)) ||
    (view === 'dossiers' && (dossierState.message || null)) ||
    (view === 'aihot' && (resolvedAihot.management?.notice || null)) ||
    null;

  const onRefresh =
    callbacks.onRefresh ||
    (() => {
      if (view === 'intel') return intelController?.load?.({ refresh: true });
      if (view === 'discovery') return discoveryController?.load?.(true);
      if (view === 'hot') return hotController?.activate?.(route);
      if (view === 'dossiers') return dossierController?.load?.();
      if (view === 'timeline') return eventResearch?.load?.();
      return undefined;
    });

  const onIntelFilterChange =
    callbacks.onIntelFilterChange ||
    ((patch = {}) => {
      if (!intelController?.state) return;
      Object.assign(intelController.state, patch);
      intelController.state.limit = 20;
      if ('platform' in patch) intelController.state.account = 'all';
      if ('impact' in patch) {
        intelController.cancel?.();
        intelController.closeDetail?.();
        const cur = intelController.state.entries?.[intelController.state.tab];
        if (cur) cur.data = null;
        void intelController.load?.();
      }
    });

  const onIntelAction =
    callbacks.onIntelAction ||
    ((action, id) => {
      if (action === 'refresh') return intelController?.load?.({ refresh: true });
      if (action === 'event' || action === 'report') return intelController?.openDetail?.(action, id);
      if (action === 'close') return intelController?.closeDetail?.();
      if (action === 'detail-retry') {
        return intelController?.openDetail?.(
          intelController.state?.detailKind,
          intelController.state?.detailId,
        );
      }
      if (action === 'more' && intelController?.state) {
        intelController.state.limit = Number(intelController.state.limit || 20) + 20;
      }
      if (action === 'wsc-more') return intelController?.load?.({ more: true });
      if (action === 'industry' && intelController?.state) {
        intelController.state.industry = id || '';
        intelController.state.limit = 20;
      }
      return undefined;
    });

  return {
    view,
    routeHash: safeText(route?.hash || ''),
    ...(view === 'chain' ? { onChainError: safeLog, chainAssetHref: assetHref } : {}),
    title,
    subtitle,
    notices: asArray(notices),
    loading,
    busy,
    error: error ? safeText(error) : null,
    message: message ? safeText(message) : null,
    navTabs: intelNavTabs(view, route),
    intel: view === 'intel' ? projectIntelFeed(intelState, route) : null,
    discovery: view === 'discovery' ? projectDiscovery(discoveryState) : null,
    hot: view === 'hot' ? projectHot(hotState) : null,
    dossiers: view === 'dossiers' ? projectDossiers(dossierState, route) : null,
    eventLab:
      view === 'timeline'
        ? projectTimelineEventLab(eventResearch, callbacks)
        : null,
    search: view === 'search' ? projectSearch({ route, catalog, workbench }) : null,
    aihot: view === 'aihot' ? projectAihot(resolvedAihot, route) : null,
    onRefresh,
    onIntelFilterChange,
    onIntelStockSubmit: callbacks.onIntelStockSubmit,
    onIntelAction,
    onDiscoveryAction: callbacks.onDiscoveryAction,
    onDiscoveryFilterChange: callbacks.onDiscoveryFilterChange,
    onDiscoveryDraftChange: callbacks.onDiscoveryDraftChange,
    onDiscoverySubmit: callbacks.onDiscoverySubmit,
    onHotAction: callbacks.onHotAction,
    onHotSubmit: callbacks.onHotSubmit,
    onHotSelectMaterial: callbacks.onHotSelectMaterial,
    onDossierAction: callbacks.onDossierAction,
    onDossierFilterChange: callbacks.onDossierFilterChange,
    onDossierSubmit: callbacks.onDossierSubmit,
    onSearchSubmit: callbacks.onSearchSubmit,
    onSearchHandoff: callbacks.onSearchHandoff,
    onAihotAction: callbacks.onAihotAction,
  };
}
