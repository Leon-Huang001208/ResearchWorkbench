import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  GlassModal,
  GlassSurface,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { EventLabSection } from './EventLabSection';
import { ShellIcon } from './icons';
import { DataTable, SafeMarkdown, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  DiscoveryMaterialItem,
  DiscoveryThemeItem,
  DossierDetailModel,
  HotEventCardModel,
  HotEventDetailModel,
  HotInsightCluster,
  IntelDetailDrawerModel,
  IntelEventItem,
  IntelWorkspaceProps,
  WorkspaceNoticeTone,
} from './workspace-types';
import './styles/phase3-intel.css';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

type IntelSearchScope = 'discovery' | 'hot' | 'research' | 'calendar';

const INTEL_SEARCH_HISTORY_STORAGE_KEY = 'rwb.intel.searchHistory.v1';
const INTEL_SEARCH_HISTORY_MAX = 8;

function readIntelSearchStore(): Partial<Record<IntelSearchScope, string[]>> {
  if (typeof window === 'undefined') return {};
  try {
    const raw = window.localStorage.getItem(INTEL_SEARCH_HISTORY_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? (parsed as Partial<Record<IntelSearchScope, string[]>>) : {};
  } catch {
    return {};
  }
}

function readIntelSearchHistory(scope: IntelSearchScope): string[] {
  const list = readIntelSearchStore()[scope];
  if (!Array.isArray(list)) return [];
  return list
    .filter((item): item is string => typeof item === 'string')
    .map((item) => item.trim())
    .filter((item) => item.length > 0 && item.length <= 64)
    .slice(0, INTEL_SEARCH_HISTORY_MAX);
}

function writeIntelSearchHistory(scope: IntelSearchScope, items: string[]): string[] {
  const next = items.slice(0, INTEL_SEARCH_HISTORY_MAX);
  if (typeof window !== 'undefined') {
    try {
      const store = readIntelSearchStore();
      store[scope] = next;
      window.localStorage.setItem(INTEL_SEARCH_HISTORY_STORAGE_KEY, JSON.stringify(store));
    } catch {
      // Ignore storage quota or private-mode restrictions.
    }
  }
  return next;
}

function pushIntelSearchHistory(scope: IntelSearchScope, rawTerm: string): string[] {
  const term = String(rawTerm || '').trim();
  if (!term || term.length > 64) return readIntelSearchHistory(scope);
  const lower = term.toLowerCase();
  const prev = readIntelSearchHistory(scope);
  const next = [term, ...prev.filter((item) => item.toLowerCase() !== lower)].slice(
    0,
    INTEL_SEARCH_HISTORY_MAX,
  );
  return writeIntelSearchHistory(scope, next);
}

function removeIntelSearchHistory(scope: IntelSearchScope, term: string): string[] {
  const lower = term.trim().toLowerCase();
  const next = readIntelSearchHistory(scope).filter((item) => item.toLowerCase() !== lower);
  return writeIntelSearchHistory(scope, next);
}

function clearIntelSearchHistory(scope: IntelSearchScope): string[] {
  return writeIntelSearchHistory(scope, []);
}

function IntelSearchBox({
  scope,
  id,
  value,
  placeholder,
  ariaLabel,
  dataDiscoveryQuery,
  onChange,
}: {
  scope: IntelSearchScope;
  id?: string;
  value: string;
  placeholder: string;
  ariaLabel: string;
  dataDiscoveryQuery?: boolean;
  onChange: (nextValue: string) => void;
}) {
  const [history, setHistory] = useState<string[]>(() => readIntelSearchHistory(scope));
  const [open, setOpen] = useState(false);
  const [activeIdx, setActiveIdx] = useState(-1);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const commitTimerRef = useRef<number | null>(null);
  const listboxId = useId();

  useEffect(() => {
    setHistory(readIntelSearchHistory(scope));
    setOpen(false);
    setActiveIdx(-1);
  }, [scope]);

  useEffect(() => {
    if (commitTimerRef.current !== null) {
      window.clearTimeout(commitTimerRef.current);
      commitTimerRef.current = null;
    }
    const trimmed = String(value || '').trim();
    if (trimmed.length >= 2) {
      commitTimerRef.current = window.setTimeout(() => {
        setHistory(pushIntelSearchHistory(scope, trimmed));
        commitTimerRef.current = null;
      }, 1200);
    }
    return () => {
      if (commitTimerRef.current !== null) {
        window.clearTimeout(commitTimerRef.current);
        commitTimerRef.current = null;
      }
    };
  }, [scope, value]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) {
        setOpen(false);
        setActiveIdx(-1);
      }
    };
    window.addEventListener('pointerdown', onPointerDown);
    return () => window.removeEventListener('pointerdown', onPointerDown);
  }, [open]);

  const trimmedQuery = String(value || '').trim().toLowerCase();
  const visibleHistory = useMemo(() => {
    if (!trimmedQuery) return history;
    return history.filter((item) => item.toLowerCase().includes(trimmedQuery));
  }, [history, trimmedQuery]);

  const showPopover = open && visibleHistory.length > 0;

  const commitTerm = (term: string) => {
    const trimmed = String(term || '').trim();
    if (!trimmed) return;
    setHistory(pushIntelSearchHistory(scope, trimmed));
  };

  const selectTerm = (term: string) => {
    commitTerm(term);
    onChange(term);
    setOpen(false);
    setActiveIdx(-1);
  };

  return (
    <div
      ref={wrapRef}
      className={`rwb-wl-subnav-search${value ? ' has-value' : ''}`}
      data-intel-search-scope={scope}
    >
      <input
        ref={inputRef}
        id={id}
        type="search"
        data-discovery-query={dataDiscoveryQuery ? '' : undefined}
        value={value}
        aria-label={ariaLabel}
        aria-expanded={showPopover}
        aria-controls={showPopover ? listboxId : undefined}
        aria-autocomplete="list"
        placeholder={placeholder}
        onFocus={() => {
          setHistory(readIntelSearchHistory(scope));
          setOpen(true);
          setActiveIdx(-1);
        }}
        onClick={() => {
          setHistory(readIntelSearchHistory(scope));
          setOpen(true);
        }}
        onBlur={() => {
          if (String(value || '').trim().length >= 2) {
            commitTerm(value);
          }
          setOpen(false);
          setActiveIdx(-1);
        }}
        onChange={(e) => {
          onChange(e.currentTarget.value);
          setOpen(true);
          setActiveIdx(-1);
        }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' && visibleHistory.length > 0) {
            e.preventDefault();
            setOpen(true);
            setActiveIdx((prev) => (prev + 1) % visibleHistory.length);
            return;
          }
          if (e.key === 'ArrowUp' && visibleHistory.length > 0) {
            e.preventDefault();
            setOpen(true);
            setActiveIdx((prev) => (prev <= 0 ? visibleHistory.length - 1 : prev - 1));
            return;
          }
          if (e.key === 'Enter') {
            if (showPopover && activeIdx >= 0 && visibleHistory[activeIdx]) {
              e.preventDefault();
              selectTerm(visibleHistory[activeIdx]);
            } else if (String(value || '').trim().length >= 1) {
              commitTerm(value);
              setOpen(false);
              setActiveIdx(-1);
            }
            return;
          }
          if (e.key === 'Escape' && open) {
            e.preventDefault();
            e.stopPropagation();
            setOpen(false);
            setActiveIdx(-1);
          }
        }}
      />
      <button
        type="button"
        className="rwb-search-clear-btn"
        aria-label="清空搜索"
        tabIndex={-1}
        hidden={!value}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => {
          onChange('');
          setHistory(readIntelSearchHistory(scope));
          setOpen(true);
          setActiveIdx(-1);
          inputRef.current?.focus({ preventScroll: true });
        }}
      >
        ×
      </button>
      {showPopover ? (
        <div
          id={listboxId}
          className="rwb-intel-search-history"
          role="listbox"
          aria-label="最近搜索"
          data-intel-search-history={scope}
          onMouseDown={(e) => e.preventDefault()}
        >
          <div className="rwb-intel-search-history-head">
            <span>最近搜索</span>
            <button
              type="button"
              className="rwb-intel-search-history-clear"
              data-intel-search-history-clear=""
              onClick={() => {
                setHistory(clearIntelSearchHistory(scope));
                setOpen(false);
                setActiveIdx(-1);
              }}
            >
              清空
            </button>
          </div>
          <div className="rwb-intel-search-history-list">
            {visibleHistory.map((term, idx) => (
              <div
                key={term}
                role="option"
                aria-selected={idx === activeIdx}
                className={`rwb-intel-search-history-item${idx === activeIdx ? ' is-active' : ''}`}
              >
                <button
                  type="button"
                  className="rwb-intel-search-history-pick"
                  onMouseEnter={() => setActiveIdx(idx)}
                  onClick={() => selectTerm(term)}
                >
                  <span className="rwb-intel-search-history-text">{term}</span>
                </button>
                <button
                  type="button"
                  className="rwb-intel-search-history-remove"
                  aria-label={`删除历史记录 ${term}`}
                  title="删除"
                  onClick={(e) => {
                    e.stopPropagation();
                    const next = removeIntelSearchHistory(scope, term);
                    setHistory(next);
                    if (next.length === 0) setOpen(false);
                    setActiveIdx(-1);
                  }}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function safeExternalProps(href: string | undefined) {
  if (!href || !/^https?:/i.test(href)) return {};
  return { target: '_blank', rel: 'noopener noreferrer' };
}

type ExtendedAihotHotEntry = NonNullable<
  NonNullable<IntelWorkspaceProps['aihot']>['hotEntries']
>[number] & {
  participants?: Array<{ name: string; kind?: string }>;
  participantCount?: number;
  sourceCount?: number;
  trend?: string;
  trendPct?: number | null;
  latest?: string;
  spark?: number[];
};

const DOSSIER_KIND_LABELS: Record<string, string> = {
  opinion: '观点',
  catalyst: '催化剂',
  risk: '风险',
  note: '研究笔记',
  signal: '信号',
};

const DOSSIER_STATE_LABELS: Record<string, string> = {
  open: '待验证',
  supported: '已获支持',
  refuted: '已被反证',
  resolved: '已解除',
  dismissed: '已排除',
};

const DOSSIER_METHOD_OPTIONS = [
  { value: 'company', label: '公司研究' },
  { value: 'industry', label: '行业研究' },
  { value: 'research_prep', label: '调研准备' },
  { value: 'update_view', label: '研报增量与观点修订' },
  { value: 'check_risk', label: '风险检查' },
  { value: 'earnings_gap', label: '预期差观察' },
];

const DISCOVERY_HORIZONS: Array<{ id: 'short' | 'medium' | 'long'; label: string; span: string }> = [
  { id: 'short', label: '短期', span: '近期变化' },
  { id: 'medium', label: '中期', span: '逻辑验证' },
  { id: 'long', label: '长期', span: '结构变化' },
];

const HOT_TABS: Array<{ id: NonNullable<IntelWorkspaceProps['hot']>['view']; label: string }> = [
  { id: 'events', label: '事件' },
  { id: 'sources', label: '来源覆盖' },
  { id: 'channels', label: '频道配置' },
  { id: 'briefs', label: '简报' },
  { id: 'research', label: '研究与报告' },
  { id: 'follows', label: '我的关注' },
  { id: 'plans', label: '周期简报' },
];

const AI_NEWS_SECTIONS: Array<{ id: string; label: string }> = [
  { id: 'sources', label: '信源' },
  { id: 'content', label: '采编内容' },
  { id: 'runs', label: '阶段与出刊' },
  { id: 'settings', label: '标准与预算' },
  { id: 'models', label: '模型配置' },
  { id: 'audit', label: '审计' },
  { id: 'evaluation', label: '模型评测' },
];

function IntelNavStrip({
  tabs,
  dataTabAttr = false,
}: {
  tabs?: Array<{ id: string; label: string; href: string; active?: boolean }>;
  dataTabAttr?: boolean;
}) {
  if (!tabs?.length) return null;
  return (
    <nav className="intel-tabs" aria-label="研究情报栏目">
      {tabs.map((tab) => {
        const safeHref = sanitizeHref(tab.href) || '#';
        return (
          <a
            key={tab.id}
            href={safeHref}
            className={tab.active ? 'active' : undefined}
            aria-current={tab.active ? 'page' : undefined}
            data-intel-tab={dataTabAttr ? tab.id : undefined}
          >
            {tab.label}
          </a>
        );
      })}
    </nav>
  );
}

function IntelDetailDrawer({
  detail,
  onClose,
  onRetry,
  onHandoff,
}: {
  detail: IntelDetailDrawerModel;
  onClose: () => void;
  onRetry: () => void;
  onHandoff?: (id: string) => void;
}) {
  const safeSourceUrl = sanitizeHref(detail.sourceUrl);
  return (
    <aside
      className="intel-detail"
      aria-label={detail.kind === 'report' ? '研报详情' : '事件详情'}
    >
      <header className="intel-detail-header">
        <strong id="intel-detail-title" tabIndex={-1}>
          {detail.kind === 'report' ? '研报阅读' : '事件与证据'}
        </strong>
        <div className="button-row">
          <Button
            variant="ghost"
            size="sm"
            data-intel-handoff={detail.id}
            onClick={() => onHandoff?.(detail.id)}
          >
            深入研究
          </Button>
          <Button
            variant="ghost"
            size="sm"
            data-intel-action="close"
            aria-label="关闭详情"
            onClick={onClose}
          >
            关闭 <ShellIcon name="close" />
          </Button>
        </div>
      </header>
      <div className="intel-detail-body">
        {detail.loading ? (
          <div className="rwb-inline-skel-rows" role="status" aria-label="正在读取详情与原文依据">
            <div className="rwb-skel-bar is-hero-title" />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line is-short" />
          </div>
        ) : null}
        {detail.error ? (
          <StatusBanner
            tone="danger"
            actions={
              <Button size="sm" variant="secondary" data-intel-action="detail-retry" onClick={onRetry}>
                重试详情
              </Button>
            }
          >
            {detail.error}
          </StatusBanner>
        ) : null}
        <div className="intel-item-meta">
          {(detail.metaTags || []).map((tagText, idx) => (
            <span key={`${tagText}-${idx}`} className="intel-tag">
              {tagText}
            </span>
          ))}
          {detail.timeLabel ? <time>{detail.timeLabel}</time> : null}
        </div>
        <h2>{detail.title}</h2>
        {detail.summary ? <p>{detail.summary}</p> : null}
        {safeSourceUrl ? (
          <a
            className="intel-source-link"
            href={safeSourceUrl}
            {...safeExternalProps(safeSourceUrl)}
          >
            {detail.sourceLabel || '查看原文'} ↗
          </a>
        ) : null}
        {detail.explanation ? (
          <section className="intel-detail-section">
            <h3>已有解读</h3>
            <p>{detail.explanation}</p>
          </section>
        ) : null}
        {(detail.extractions || []).map((ext, idx) => (
          <section key={`${ext.label}-${idx}`} className="intel-detail-section">
            <h3>{ext.label}</h3>
            {ext.items.map((item, i) => (
              <div key={i} className="intel-evidence">
                <p>{item.text}</p>
                {item.quote ? <blockquote>{item.quote}</blockquote> : null}
              </div>
            ))}
          </section>
        ))}
        {(detail.sections || []).map((sec, idx) => (
          <details key={`${sec.title}-${idx}`} className="intel-detail-section">
            <summary>
              <strong>{sec.title}</strong>{' '}
              {sec.statusLabel ? <span className="intel-tag">{sec.statusLabel}</span> : null}
            </summary>
            <div className="intel-document">
              {sec.summary ? <p>{sec.summary}</p> : null}
              {sec.topics?.length ? (
                <div className="intel-item-meta">
                  {sec.topics.map((topic, tIdx) => (
                    <span key={`${topic}-${tIdx}`} className="intel-tag">
                      {topic}
                    </span>
                  ))}
                </div>
              ) : null}
              {(sec.points || []).map((pt, pIdx) => (
                <div key={pIdx} className="intel-evidence">
                  <p>{pt.text}</p>
                  {pt.quote ? <blockquote>{pt.quote}</blockquote> : null}
                </div>
              ))}
              {sec.risks?.length ? (
                <div>
                  <h4>风险与不确定性</h4>
                  {sec.risks.map((risk, rIdx) => (
                    <p key={rIdx}>{risk}</p>
                  ))}
                </div>
              ) : null}
              {sec.markdown ? <SafeMarkdown content={sec.markdown} /> : null}
              {!sec.summary && !sec.points?.length && !sec.markdown ? (
                <p className="muted">本章节尚无分析结果。</p>
              ) : null}
            </div>
            {sec.original ? (
              <details>
                <summary>本章节原文</summary>
                <p>{sec.original}</p>
              </details>
            ) : null}
          </details>
        ))}
        {detail.kind === 'event' ? (
          <section className="intel-detail-section">
            <h3>原始报道 · {(detail.articles || []).length} 篇</h3>
            {detail.articles?.length ? (
              detail.articles.map((art, idx) => {
                const artHref = sanitizeHref(art.url);
                return (
                  <article key={idx} className="intel-evidence">
                    <div className="intel-item-meta">
                      <span>{art.source || '原始来源'}</span>
                      {art.receivedAt ? <time>{art.receivedAt}</time> : null}
                    </div>
                    {artHref ? (
                      <a className="intel-source-link" href={artHref} {...safeExternalProps(artHref)}>
                        查看原文 ↗
                      </a>
                    ) : null}
                    {art.content ? <p>{art.content}</p> : null}
                    {art.originalContent && art.originalContent !== art.content ? (
                      <details>
                        <summary>展开完整原文</summary>
                        <p>{art.originalContent}</p>
                      </details>
                    ) : null}
                  </article>
                );
              })
            ) : (
              <p className="muted">暂无原始报道。</p>
            )}
          </section>
        ) : null}
        {detail.revisions?.length ? (
          <details className="intel-detail-section">
            <summary>版本记录 · {detail.revisions.length}</summary>
            {detail.revisions.map((rev, idx) => (
              <div key={idx} className="intel-evidence">
                <span className="intel-tag">版本 {String(rev.revision ?? '待核实')}</span>
                {rev.reason ? <p>{rev.reason}</p> : null}
                {rev.updatedAt ? <span className="muted small">{rev.updatedAt}</span> : null}
              </div>
            ))}
          </details>
        ) : null}
        {detail.fullContentMarkdown ? (
          <details className="intel-detail-section" open={!detail.sections?.length}>
            <summary>完整报告原文</summary>
            <div className="intel-document">
              <SafeMarkdown content={detail.fullContentMarkdown} />
            </div>
          </details>
        ) : null}
      </div>
    </aside>
  );
}

function IntelFeedView({
  props,
}: {
  props: IntelWorkspaceProps;
}) {
  const intel = props.intel;
  const openerRef = useRef<HTMLElement | null>(null);
  const wasDetailOpenRef = useRef(false);
  const onIntelActionRef = useRef(props.onIntelAction);
  onIntelActionRef.current = props.onIntelAction;
  const [stockCodeDraft, setStockCodeDraft] = useState(intel?.code || '');

  useEffect(() => {
    setStockCodeDraft(intel?.code || '');
  }, [intel?.code]);

  const isDetailOpen = Boolean(intel?.detail);

  useEffect(() => {
    if (isDetailOpen && !wasDetailOpenRef.current) {
      if (document.activeElement instanceof HTMLElement) {
        openerRef.current = document.activeElement;
      }
      const titleEl = document.getElementById('intel-detail-title');
      titleEl?.focus({ preventScroll: true });
    } else if (!isDetailOpen && wasDetailOpenRef.current) {
      const prior = openerRef.current;
      openerRef.current = null;
      if (prior && prior.isConnected) {
        prior.focus({ preventScroll: true });
      }
    }
    wasDetailOpenRef.current = isDetailOpen;
  }, [isDetailOpen]);

  useEffect(() => {
    if (!isDetailOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onIntelActionRef.current?.('close');
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isDetailOpen]);

  if (!intel) return null;

  const renderEventRow = (item: IntelEventItem) => (
    <button
      key={item.id}
      type="button"
      className="intel-event-row"
      data-intel-action="event"
      data-id={item.id}
      onClick={(e) => {
        openerRef.current = e.currentTarget;
        props.onIntelAction?.('event', item.id);
      }}
    >
      <span className="intel-item-meta">
        {item.impact ? <span className="intel-tag">影响力：{item.impact}</span> : null}
        {item.credibility ? <span className="intel-tag">可信度：{item.credibility}</span> : null}
        {item.updatedAt ? <time>{item.updatedAt}</time> : null}
      </span>
      <strong>{item.title}</strong>
      {item.priorityReason || item.lastChange ? (
        <p>{item.priorityReason || item.lastChange}</p>
      ) : null}
      <span className="intel-item-meta">
        {(item.groups || []).join(' · ')}
        {item.reportCount ? ` · ${item.reportCount} 篇报道` : ''}
      </span>
    </button>
  );

  const visibleEvents = (intel.events || []).slice(0, intel.limit || 20);
  const visibleArticles = (intel.articles || []).slice(0, intel.limit || 20);

  return (
    <div className="intel-page hot-reader">
      <header className="intel-page-header rwb-sticky-page-head">
        <div>
          <span className="eyebrow">RESEARCH INTELLIGENCE</span>
          <h1>{props.title || '研究情报'}</h1>
          <p className="muted">{props.subtitle || '跨来源阅读资讯，追踪事件变化与原文证据。'}</p>
        </div>
        {intel.tab !== 'events' ? (
          <div className="button-row">
            <RefreshButton
              size="sm"
              label="刷新资讯"
              loadingLabel="读取中…"
              loading={Boolean(props.loading)}
              data-intel-refresh=""
              data-intel-action="refresh"
              onClick={() => (props.onIntelAction ? props.onIntelAction('refresh') : props.onRefresh?.())}
            />
            <Button
              variant="ghost"
              data-intel-handoff="overview"
              onClick={() => props.onIntelAction?.('handoff', intel.tab)}
            >
              带入研究会话
            </Button>
          </div>
        ) : null}
      </header>

      <IntelNavStrip tabs={props.navTabs} dataTabAttr />

      <div className={`intel-reading-layout ${intel.detail ? 'has-detail' : ''}`}>
        <div className="intel-main" aria-label={intel.tab}>
          {props.error ? (
            <StatusBanner
              tone="danger"
              actions={
                <Button size="sm" variant="ghost" onClick={() => props.onIntelAction?.('refresh')}>
                  重试
                </Button>
              }
            >
              {props.error}
            </StatusBanner>
          ) : null}
          {props.loading ? (
            <div className="rwb-news-skeleton-list" role="status" aria-label="正在读取资讯">
              {[0, 1, 2, 3].map((idx) => (
                <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                  <div className="rwb-news-skeleton-meta">
                    <span className="rwb-skel rwb-skel-clock" />
                    <span className="rwb-skel rwb-skel-badge" />
                  </div>
                  <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                  <div className="rwb-skel rwb-skel-line is-short" />
                </div>
              ))}
            </div>
          ) : null}

          {intel.tab === 'overview' ? (
            <>
              <div className="intel-overview-meta">
                <span className="intel-live-dot" aria-hidden="true" />
                <span>判断时点 {intel.asOf || '待核实'}</span>
                <span>{Number(intel.totalCount ?? visibleEvents.length).toLocaleString()} 条事件</span>
                {intel.cacheStale ? <span className="intel-tag">上次结果 · 等待上游更新</span> : null}
              </div>
              {intel.panelError ? <StatusBanner tone="warning">{intel.panelError}</StatusBanner> : null}

              <section className="intel-section">
                <div className="section-heading">
                  <h2>持续演进的事件焦点</h2>
                </div>
                {intel.stories?.length ? (
                  <div className="intel-story-grid">
                    {intel.stories.map((story, idx) => (
                      <article key={story.id || `story-${idx}`} className="intel-story">
                        <div className="intel-item-meta">
                          <span className="intel-tag">{story.focusLevel || '持续线索'}</span>
                          {story.currentStage ? <span className="intel-tag">{story.currentStage}</span> : null}
                        </div>
                        <h3>{story.title}</h3>
                        {story.whyNow ? <p>{story.whyNow}</p> : null}
                        {story.marketChain ? <p className="muted small">传导：{story.marketChain}</p> : null}
                        {story.nextWatch ? <p className="intel-next">下一观察：{story.nextWatch}</p> : null}
                        <details>
                          <summary>查看事件演变</summary>
                          {story.timeline?.length ? (
                            story.timeline.map((step, sIdx) => (
                              <div key={sIdx} className="intel-timeline-step">
                                <time>{step.at || '时间待核实'}</time>
                                {step.eventId ? (
                                  <button
                                    type="button"
                                    className="text-button"
                                    data-intel-action="event"
                                    data-id={step.eventId}
                                    onClick={() => props.onIntelAction?.('event', step.eventId)}
                                  >
                                    {step.title || '事件详情'}
                                  </button>
                                ) : step.title ? (
                                  <p>{step.title}</p>
                                ) : null}
                                {step.newInformation ? <p>{step.newInformation}</p> : null}
                              </div>
                            ))
                          ) : (
                            <p className="muted">暂无时间线。</p>
                          )}
                        </details>
                      </article>
                    ))}
                  </div>
                ) : (
                  <StateView variant="empty" title="暂无持续演进的事件焦点" />
                )}
              </section>

              <section className="intel-section">
                <div className="section-heading">
                  <h2>最近交易日行情焦点</h2>
                  <span className="muted small">已有行情与资讯判断，不代表实时行情</span>
                </div>
                {intel.tradingFocus?.length ? (
                  <div className="intel-market-grid">
                    {intel.tradingFocus.map((mk, idx) => (
                      <article key={`${mk.name}-${idx}`} className="intel-market">
                        <div className="intel-item-meta">
                          <span className="intel-tag">
                            {mk.confidenceScore == null
                              ? '置信分数：暂无分数'
                              : `置信分数：${mk.confidenceScore}/100`}
                          </span>
                          {mk.asOf ? <span>{mk.asOf}</span> : null}
                        </div>
                        <h3>{mk.name}</h3>
                        {mk.summary ? <p>{mk.summary}</p> : null}
                        <details>
                          <summary>查看观察依据</summary>
                          <p className="muted small">
                            置信分数由证据支持等级换算：低 25、中 50、高 75；不代表统计概率。
                          </p>
                          {mk.nextCheck || mk.marketAssessment ? (
                            <p>{mk.nextCheck || mk.marketAssessment}</p>
                          ) : null}
                          {(mk.counterIds || []).map((cid) => (
                            <button
                              key={cid}
                              type="button"
                              className="text-button"
                              data-intel-action="event"
                              data-id={cid}
                              onClick={() => props.onIntelAction?.('event', cid)}
                            >
                              查看反证事件
                            </button>
                          ))}
                        </details>
                      </article>
                    ))}
                  </div>
                ) : (
                  <StateView variant="empty" title="暂无行情焦点" />
                )}
              </section>

              <div className="intel-two-zones">
                <section className="intel-section">
                  <div className="section-heading">
                    <h2>潜在变化</h2>
                  </div>
                  <div className="intel-event-list">
                    {intel.potentialEvents?.length ? (
                      intel.potentialEvents.map(renderEventRow)
                    ) : (
                      <div className="intel-empty">
                        <p>暂无已识别的潜在变化。</p>
                      </div>
                    )}
                  </div>
                </section>
                <section className="intel-section">
                  <div className="section-heading">
                    <h2>反证与风险</h2>
                  </div>
                  <div className="intel-event-list">
                    {intel.challengeEvents?.length ? (
                      intel.challengeEvents.map(renderEventRow)
                    ) : (
                      <div className="intel-empty">
                        <p>暂无已识别反证，仍需持续核实。</p>
                      </div>
                    )}
                  </div>
                </section>
              </div>

              <section className="intel-section">
                <div className="section-heading">
                  <h2>哪些资讯值得看</h2>
                </div>
                <div className="intel-filters" role="search">
                  <label className="intel-search">
                    关键词
                    <input
                      id="intel-query"
                      data-intel-query=""
                      type="search"
                      value={intel.query}
                      placeholder="搜索标题、来源或内容"
                      onChange={(e) => props.onIntelFilterChange?.({ query: e.currentTarget.value })}
                    />
                  </label>
                  <label>
                    影响力
                    <Select
                      id="intel-impact"
                      data-intel-filter="impact"
                      value={intel.impact}
                      onChange={(e) => props.onIntelFilterChange?.({ impact: e.currentTarget.value })}
                    >
                      <option value="medium_high">中高影响</option>
                      <option value="high">高影响</option>
                      <option value="all">全部影响</option>
                    </Select>
                  </label>
                  <label>
                    行业
                    <Select
                      id="intel-group"
                      data-intel-filter="group"
                      value={intel.group}
                      onChange={(e) => props.onIntelFilterChange?.({ group: e.currentTarget.value })}
                    >
                      <option value="all">全部行业</option>
                      {(intel.logics || []).map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label>
                    线索
                    <Select
                      id="intel-category"
                      data-intel-filter="category"
                      value={intel.category}
                      onChange={(e) =>
                        props.onIntelFilterChange?.({ category: e.currentTarget.value })
                      }
                    >
                      <option value="all">全部线索</option>
                      <option value="counter">反证</option>
                      <option value="unnoticed">新焦点</option>
                      <option value="changed">新增进展</option>
                    </Select>
                  </label>
                </div>
                <div className="intel-result-meta">
                  {(intel.events || []).length.toLocaleString()} 条匹配事件
                </div>
                <div className="intel-event-list">
                  {visibleEvents.length ? (
                    visibleEvents.map(renderEventRow)
                  ) : (
                    <div className="intel-empty">
                      <ShellIcon name="search" />
                      <p>当前条件下暂无资讯。</p>
                    </div>
                  )}
                </div>
                {(intel.events || []).length > (intel.limit || 20) ? (
                  <Button
                    variant="secondary"
                    className="intel-more"
                    data-intel-action="more"
                    onClick={() => props.onIntelAction?.('more')}
                  >
                    加载更多 · 还有 {(intel.events || []).length - (intel.limit || 20)} 条
                  </Button>
                ) : null}
              </section>

              {intel.breakfastStories?.length ? (
                <section className="intel-section">
                  <div className="section-heading">
                    <h2>近七天早餐 · 持续要闻</h2>
                  </div>
                  <div className="intel-story-grid">
                    {intel.breakfastStories.map((st, idx) => (
                      <article key={st.id || `bf-${idx}`} className="intel-story">
                        <h3>{st.title}</h3>
                        {st.whyNow ? <p>{st.whyNow}</p> : null}
                        {st.marketChain ? <p>{st.marketChain}</p> : null}
                      </article>
                    ))}
                  </div>
                </section>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'research-reports' ? (
            <>
              <div className="intel-result-meta">
                共 {Number(intel.totalCount || 0).toLocaleString()} 篇研报 · 第{' '}
                {Math.floor((intel.offset || 0) / 20) + 1} 页
              </div>
              <div className="intel-event-list">
                {intel.reports?.length ? (
                  intel.reports.map((rep) => (
                    <button
                      key={rep.id}
                      type="button"
                      className="intel-event-row"
                      data-intel-action="report"
                      data-id={rep.id}
                      onClick={(e) => {
                        openerRef.current = e.currentTarget;
                        props.onIntelAction?.('report', rep.id);
                      }}
                    >
                      <span className="intel-item-meta">
                        <span>{rep.source || '研究报告'}</span>
                        {rep.publishedAt ? <time>{rep.publishedAt}</time> : null}
                        {rep.statusLabel ? <span className="intel-tag">{rep.statusLabel}</span> : null}
                      </span>
                      <strong>{rep.title}</strong>
                      {rep.summary ? <p>{rep.summary}</p> : null}
                    </button>
                  ))
                ) : (
                  <div className="intel-empty">
                    <p>暂无研究报告。</p>
                  </div>
                )}
              </div>
              <div className="intel-pagination">
                <Button
                  variant="secondary"
                  data-intel-action="report-prev"
                  disabled={!intel.offset || Boolean(props.loading)}
                  onClick={() => props.onIntelAction?.('report-prev')}
                >
                  上一页
                </Button>
                <Button
                  variant="secondary"
                  data-intel-action="report-next"
                  disabled={
                    (intel.offset || 0) + (intel.reports?.length || 0) >=
                      Number(intel.totalCount || 0) || Boolean(props.loading)
                  }
                  onClick={() => props.onIntelAction?.('report-next')}
                >
                  下一页
                </Button>
              </div>
            </>
          ) : null}

          {intel.tab === 'investment-news' ? (
            <>
              <div className="intel-result-meta">
                公开 RSS 资讯 · {(intel.industries || []).length} 个赛道
              </div>
              <div className="intel-industry-tabs" role="group" aria-label="资讯赛道">
                {(intel.industries || []).map((ind) => (
                  <Button
                    key={ind.key}
                    variant={ind.key === intel.industry ? 'primary' : 'secondary'}
                    size="sm"
                    className={ind.key === intel.industry ? 'active' : undefined}
                    pressed={ind.key === intel.industry}
                    data-intel-action="industry"
                    data-id={ind.key}
                    onClick={() => props.onIntelAction?.('industry', ind.key)}
                  >
                    {ind.name} <span>{ind.total}</span>
                  </Button>
                ))}
              </div>
              <div className="intel-filters">
                <label className="intel-search">
                  关键词
                  <input
                    id="intel-query"
                    data-intel-query=""
                    type="search"
                    value={intel.query}
                    placeholder="搜索标题、来源或内容"
                    onChange={(e) => props.onIntelFilterChange?.({ query: e.currentTarget.value })}
                  />
                </label>
              </div>
              <div className="intel-article-grid">
                {visibleArticles.length ? (
                  visibleArticles.map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `radar-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '公开来源'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.summary || art.content ? <p>{art.summary || art.content}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>当前条件下暂无资讯。</p>
                  </div>
                )}
              </div>
              {(intel.articles || []).length > (intel.limit || 20) ? (
                <Button
                  variant="secondary"
                  className="intel-more"
                  data-intel-action="more"
                  onClick={() => props.onIntelAction?.('more')}
                >
                  加载更多 · 还有 {(intel.articles || []).length - (intel.limit || 20)} 条
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'wsc' ? (
            <>
              <div className="intel-result-meta">
                华尔街见闻 · 重要快讯 · {(intel.articles || []).length} 条
              </div>
              <div className="intel-feed">
                {(intel.articles || []).length ? (
                  (intel.articles || []).map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `wsc-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '华尔街见闻'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.summary || art.content ? <p>{art.summary || art.content}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>暂无见闻快讯。</p>
                  </div>
                )}
              </div>
              {intel.hasMoreWsc ? (
                <Button
                  variant="secondary"
                  className="intel-more"
                  data-intel-action="wsc-more"
                  disabled={Boolean(props.loading)}
                  onClick={() => props.onIntelAction?.('wsc-more')}
                >
                  {props.loading ? '读取中…' : '加载更多快讯'}
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'social' ? (
            <>
              <div className="intel-result-meta">
                {(intel.accounts || []).length} 个已有账号 · {(intel.articles || []).length} 条公开内容
              </div>
              <div className="intel-filters">
                <label className="intel-search">
                  关键词
                  <input
                    id="intel-query"
                    data-intel-query=""
                    type="search"
                    value={intel.query}
                    placeholder="搜索标题、来源或内容"
                    onChange={(e) => props.onIntelFilterChange?.({ query: e.currentTarget.value })}
                  />
                </label>
                <label>
                  平台
                  <Select
                    id="intel-platform"
                    data-intel-filter="platform"
                    value={intel.platform}
                    onChange={(e) =>
                      props.onIntelFilterChange?.({ platform: e.currentTarget.value })
                    }
                  >
                    <option value="all">全部平台</option>
                    {(intel.platforms || []).map((p) => (
                      <option key={p.value} value={p.value}>
                        {p.label}
                      </option>
                    ))}
                  </Select>
                </label>
                <label>
                  账号
                  <Select
                    id="intel-account"
                    data-intel-filter="account"
                    value={intel.account}
                    onChange={(e) => props.onIntelFilterChange?.({ account: e.currentTarget.value })}
                  >
                    <option value="all">全部账号</option>
                    {(intel.accounts || []).map((a) => (
                      <option key={a.value} value={a.value}>
                        {a.label}
                      </option>
                    ))}
                  </Select>
                </label>
              </div>
              <div className="intel-feed">
                {visibleArticles.length ? (
                  visibleArticles.map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `social-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '公开来源'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.content || art.summary ? <p>{art.content || art.summary}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>当前条件下暂无资讯。</p>
                  </div>
                )}
              </div>
              {(intel.totalCount ?? intel.articles?.length ?? 0) > visibleArticles.length ? (
                <Button
                  variant="secondary"
                  size="sm"
                  data-intel-action="more"
                  onClick={() => props.onIntelAction?.('more')}
                >
                  加载更多
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'news' || intel.tab === 'filings' ? (
            <>
              <form
                className="intel-stock-form"
                data-intel-stock=""
                onSubmit={(e) => {
                  e.preventDefault();
                  props.onIntelStockSubmit?.(stockCodeDraft.trim());
                }}
              >
                <label htmlFor="intel-code">
                  A 股代码
                  <input
                    id="intel-code"
                    data-intel-code=""
                    name="code"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="例如 600519"
                    value={stockCodeDraft}
                    onChange={(e) => setStockCodeDraft(e.currentTarget.value)}
                  />
                </label>
                <Button type="submit" variant="primary" disabled={Boolean(props.loading)}>
                  查询{intel.tab === 'filings' ? '公告' : '新闻'}
                </Button>
              </form>
              {intel.stockError ? <StatusBanner tone="danger">{intel.stockError}</StatusBanner> : null}
              <div className="intel-feed">
                {visibleArticles.length ? (
                  visibleArticles.map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `stock-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '公开来源'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.content || art.summary ? <p>{art.content || art.summary}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>输入六位 A 股代码，读取该股票的公开资讯。</p>
                  </div>
                )}
              </div>
              {(intel.totalCount ?? intel.articles?.length ?? 0) > visibleArticles.length ? (
                <Button
                  variant="secondary"
                  size="sm"
                  data-intel-action="more"
                  onClick={() => props.onIntelAction?.('more')}
                >
                  加载更多
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'events' ? (
            <section className="intel-section">
              <div className="section-heading">
                <h2>事件概率</h2>
                <span className="muted small">全球宏观预期概率 · 后续接入</span>
              </div>
              <div className="intel-empty">
                <ShellIcon name="search" />
                <p>该数据源规划中，可先浏览事件总览或公开资讯。</p>
              </div>
            </section>
          ) : null}
        </div>

        {intel.detail ? (
          <IntelDetailDrawer
            detail={intel.detail}
            onClose={() => props.onIntelAction?.('close')}
            onRetry={() => props.onIntelAction?.('detail-retry')}
            onHandoff={(id) => props.onIntelAction?.('handoff', id)}
          />
        ) : null}
      </div>

      <footer className="intel-footer">
        数据来自 Golddata / Vibe-Research · 时间按北京时间显示 · 仅展示现有资讯与分析
      </footer>
    </div>
  );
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

function buildDiscoveryAssetHref(code: string, assetType = 'stock', view = 'overview'): string {
  const trimmed = String(code || '').trim().toUpperCase();
  const clean = /^[A-Z0-9][A-Z0-9._-]{1,31}$/.test(trimmed) ? trimmed : '';
  const params = new URLSearchParams({ view });
  if (clean) {
    params.set('asset', clean);
    params.set('asset_type', assetType);
  }
  return `#/assets?${params.toString()}`;
}

function mapDiscoveryCategoryToInstituteGroup(category?: string): string {
  const exact = String(category || '').trim();
  const exactMap: Record<string, string> = {
    宏观经济: 'macro',
    地缘与政策: 'geopolitics',
    策略研究: 'strategy',
    固定收益: 'fixed_income',
    金工量化: 'quant',
    大科技: 'tech',
    制造与新能源: 'manufacturing',
    大消费: 'consumer',
    医药保健: 'healthcare',
    能源与基建: 'energy_materials',
    金融与地产: 'financials',
  };
  if (exact && exactMap[exact]) return exactMap[exact];
  const raw = exact.toLowerCase();
  if (!raw) return 'strategy';
  if (/宏观|macro|央行|通胀|利率|gdp|货币|财政/.test(raw)) return 'macro';
  if (/地缘|政策|外交|关税|监管|policy|geopolit/.test(raw)) return 'geopolitics';
  if (/固收|债券|国债|信用债|fixed.?income|bond/.test(raw)) return 'fixed_income';
  if (/量化|因子|quant/.test(raw)) return 'quant';
  if (/大科技|科技|tmt|\bai\b|算力|芯片|半导体|互联网|软件|通信|电子|tech/.test(raw)) return 'tech';
  if (/制造|新能源|汽车|锂电|光伏|军工|机械|电网|机器人|manufactur/.test(raw)) return 'manufacturing';
  if (/消费|食品|白酒|零售|文旅|家电|consumer/.test(raw)) return 'consumer';
  if (/医药|医疗|生物|创新药|health/.test(raw)) return 'healthcare';
  if (/能源|石油|煤炭|有色|黄金|化工|材料|基建|公用|航运|energy|material/.test(raw)) return 'energy_materials';
  if (/金融|银行|保险|券商|地产|real.?estate|financ/.test(raw)) return 'financials';
  return 'strategy';
}

function buildDiscoveryHarnessPrompt(
  item: DiscoveryThemeItem,
  horizon: 'short' | 'medium' | 'long',
  primaryUrl?: string,
): string {
  const horizonLabel = DISCOVERY_HORIZONS.find((h) => h.id === horizon)?.label || '中期';
  const laneLabel = item.sourceKind === 'news' ? '最新资讯（未形成研判）' : '事件与已有研判';
  const lines = [
    `请对「${item.title}」进行深度投研核验与产业链分析：`,
    `- 来源状态：${laneLabel}${item.category ? ` · 分类：${item.category}` : ''}${item.publisher ? ` · 来源：${item.publisher}` : ''}`,
    `- 研究期限：${horizonLabel}`,
  ];
  if (item.assets?.length) {
    lines.push(`- 关联标的：${item.assets.join('、')}`);
  }
  if (item.description) {
    lines.push(`- 现有摘要：${item.description}`);
  }
  if (item.next) {
    lines.push(`- 待验证关键点：${item.next}`);
  }
  if (primaryUrl) {
    lines.push(`- 原始地址：${primaryUrl}`);
  }
  lines.push('请核查事实原件、核心驱动与反证条件，给出可跟踪的观察指标。');
  return lines.join('\n');
}

const NEWS_MACRO_SECTORS = ['宏观经济', '地缘与政策', '策略研究'] as const;
const NEWS_INDUSTRY_SECTORS = [
  '大科技',
  '制造与新能源',
  '大消费',
  '医药保健',
  '能源与基建',
  '金融与地产',
] as const;

const NEWS_SECTOR_ORDER = [
  '全部',
  ...NEWS_MACRO_SECTORS,
  ...NEWS_INDUSTRY_SECTORS,
  '其他',
] as const;

function formatNewsClock(raw?: string, fallback?: string): string {
  if (raw) {
    const parsed = Date.parse(raw);
    if (Number.isFinite(parsed)) {
      const date = new Date(parsed);
      const now = new Date();
      const fmtDay = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Shanghai',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
      });
      const sameDay = fmtDay.format(date) === fmtDay.format(now);
      if (sameDay) {
        return new Intl.DateTimeFormat('zh-CN', {
          timeZone: 'Asia/Shanghai',
          hour: '2-digit',
          minute: '2-digit',
          hourCycle: 'h23',
        }).format(date);
      }
      return new Intl.DateTimeFormat('zh-CN', {
        timeZone: 'Asia/Shanghai',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hourCycle: 'h23',
      })
        .format(date)
        .replace(/\//g, '-');
    }
  }
  return fallback || '时间待核实';
}

function matchThemeWatchlist(
  item: DiscoveryThemeItem,
  watchlistItems: Array<{ asset: string; name: string }>,
): Array<{ asset: string; name: string }> {
  if (!watchlistItems.length) return [];
  const assetSet = new Set((item.assets || []).map((a) => a.toUpperCase()));
  const text = `${item.title || ''} ${item.description || ''}`.toLowerCase();
  const matched: Array<{ asset: string; name: string }> = [];
  for (const w of watchlistItems) {
    const code = w.asset.toUpperCase();
    const baseDigits = code.split('.')[0];
    const name = (w.name || '').trim();
    const hit =
      assetSet.has(code) ||
      (baseDigits.length >= 4 && text.includes(baseDigits.toLowerCase())) ||
      (name.length >= 2 && name.toLowerCase() !== code.toLowerCase() && text.includes(name.toLowerCase()));
    if (hit) matched.push(w);
  }
  return matched;
}

function buildNewsAiQuickPrompt(item: DiscoveryThemeItem, primaryUrl?: string): string {
  const lines = [
    `请对下面这条实时财经资讯做「中文要点速览与投资影响拆解」（简洁、分点、区分事实与推断）：`,
    `- 标题：${item.title}`,
    `- 来源：${item.publisher || '公开来源'}${item.publishedAt ? ` · 发布：${item.publishedAt}` : ''}${item.sectorBucket ? ` · 板块：${item.sectorBucket}` : ''}`,
  ];
  if (item.description) lines.push(`- 正文摘要：${item.description}`);
  if (item.assets?.length) lines.push(`- 提及代码：${item.assets.join('、')}`);
  if (primaryUrl) lines.push(`- 原文链接：${primaryUrl}`);
  lines.push('请输出：1）核心事实（如为英文请准确翻译） 2）利好/利空传导与核心关注标的 3）下一步需要核验的数据或公告。');
  return lines.join('\n');
}

function isMostlyEnglish(text?: string): boolean {
  if (!text) return false;
  const latin = (text.match(/[A-Za-z]/g) || []).length;
  const cjk = (text.match(/[\u4e00-\u9fff]/g) || []).length;
  return latin >= 12 && latin > cjk * 3;
}

function stripLeadingDuplicateTitle(title?: string, body?: string): string {
  const cleanBody = (body || '').trim();
  if (!cleanBody) return '';
  const bracketMatch = cleanBody.match(/^【([^】]{1,120})】\s*/);
  if (!bracketMatch) return cleanBody;
  const normalize = (s: string) =>
    s.replace(/[\s【】[\]「」『』""''，。！？、：；,.!?:;—\-·()（）]/g, '').toLowerCase();
  const nt = normalize(title || '');
  const nb = normalize(bracketMatch[1]);
  if (nt && nb && (nt === nb || nt.includes(nb) || nb.includes(nt))) {
    return cleanBody.slice(bracketMatch[0].length).trim();
  }
  return cleanBody;
}

function isRedundantNewsBody(title?: string, body?: string): boolean {
  const cleanBody = (body || '').trim();
  if (!cleanBody) return true;
  const normalize = (s: string) =>
    s
      .replace(/^【[^】]{1,80}】\s*/, '')
      .replace(/[\s【】[\]「」『』""''，。！？、：；,.!?:;—\-·()（）]/g, '')
      .toLowerCase();
  const nt = normalize(title || '');
  const nb = normalize(cleanBody);
  if (!nb) return true;
  if (nt && nb === nt) return true;
  if (nt && nt.length >= 12 && nb.startsWith(nt) && nb.length - nt.length <= 4) return true;
  return false;
}

const NEWS_SEARCH_KEYWORD_PATTERNS: Array<[RegExp, string]> = [
  [/英伟达|nvidia|\bnvda\b/i, '英伟达'],
  [/openai|chatgpt/i, 'OpenAI'],
  [/anthropic|claude/i, 'AI'],
  [/苹果|\baapl\b|apple/i, '苹果'],
  [/微软|\bmsft\b|microsoft/i, '微软'],
  [/谷歌|google|\bgoog/i, '谷歌'],
  [/特斯拉|tesla|\btsla\b/i, '特斯拉'],
  [/华为|鸿蒙|昇腾/i, '华为'],
  [/台积电|\btsm\b|tsmc/i, '台积电'],
  [/茅台/i, '贵州茅台'],
  [/宁德时代/i, '宁德时代'],
  [/比亚迪/i, '比亚迪'],
  [/霍尔木兹|红海|航运|油轮|运价/i, '航运'],
  [/原油|油价|布伦特|\bwti\b|opec|石油/i, '原油'],
  [/黄金|金价|贵金属|白银/i, '黄金'],
  [/铜价|铜矿|有色|稀土|锂矿|碳酸锂/i, '有色'],
  [/煤炭|电力|电网|特高压|核电/i, '电力'],
  [/算力|智算|数据中心|光模块|液冷|\bgpu\b/i, '算力'],
  [/半导体|芯片|晶圆|存储|光刻|封测/i, '半导体'],
  [/人工智能|大模型|智能体|\bai\b|agent/i, 'AI'],
  [/人形机器人|具身智能|机器人/i, '机器人'],
  [/自动驾驶|智能驾驶|无人驾驶/i, '智驾'],
  [/固态电池|锂电|储能|光伏|风电|新能源/i, '新能源'],
  [/创新药|\badc\b|\bglp-1\b|生物医药|临床|药监/i, '创新药'],
  [/美联储|鲍威尔|\bfomc\b|降息|加息/i, '美联储'],
  [/央行|降准|mlf|lpr|货币政策|社融/i, '货币政策'],
  [/通胀|\bcpi\b|\bppi\b|非农|\bgdp\b|pmi/i, '宏观'],
  [/关税|出口管制|制裁|贸易战/i, '关税'],
  [/政治局|国常会|财政|赤字|特别国债/i, '政策'],
  [/房地产|楼市|地产|房企|按揭/i, '地产'],
  [/银行|券商|保险|并购重组/i, '金融'],
  [/白酒|消费|免税|家电|零售/i, '消费'],
];

const SECTOR_FALLBACK_KEYWORD: Record<string, string> = {
  宏观经济: '宏观',
  地缘与政策: '政策',
  策略研究: '策略',
  大科技: 'AI',
  制造与新能源: '新能源',
  大消费: '消费',
  医药保健: '医药',
  能源与基建: '能源',
  金融与地产: '金融',
};

function extractNewsSearchKeyword(
  item: DiscoveryThemeItem,
  wlMatches: Array<{ asset: string; name: string }>,
): string {
  if (wlMatches.length) return wlMatches[0].asset;
  if (item.assets?.length) return item.assets[0];
  const combined = `${item.title || ''} ${item.description || ''}`;
  for (const [pattern, keyword] of NEWS_SEARCH_KEYWORD_PATTERNS) {
    if (pattern.test(combined)) return keyword;
  }
  const sector = item.sectorBucket || item.category || '';
  if (sector && SECTOR_FALLBACK_KEYWORD[sector]) {
    return SECTOR_FALLBACK_KEYWORD[sector];
  }
  return '';
}

function DiscoveryWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const discovery = props.discovery;
  const pageRef = useRef<HTMLDivElement>(null);
  const drawerRef = useRef<HTMLElement>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const wasDrawerOpenRef = useRef(false);
  const onDiscoveryActionRef = useRef(props.onDiscoveryAction);
  onDiscoveryActionRef.current = props.onDiscoveryAction;

  const secondaryFilterItems: Array<{
    key: 'publisher' | 'category' | 'importance' | 'from' | 'to' | 'watchlist';
    label: string;
    value: string;
    displayValue: string;
  }> = [];
  if (discovery?.publisher) {
    secondaryFilterItems.push({
      key: 'publisher',
      label: '来源',
      value: discovery.publisher,
      displayValue: discovery.publisher,
    });
  }
  if (discovery?.filters?.category) {
    secondaryFilterItems.push({
      key: 'category',
      label: '分类',
      value: discovery.filters.category,
      displayValue: discovery.filters.category,
    });
  }
  if (discovery?.filters?.importance) {
    secondaryFilterItems.push({
      key: 'importance',
      label: '重要度',
      value: discovery.filters.importance,
      displayValue: discovery.filters.importance,
    });
  }
  if (discovery?.filters?.from) {
    secondaryFilterItems.push({
      key: 'from',
      label: '起始',
      value: discovery.filters.from,
      displayValue: discovery.filters.from,
    });
  }
  if (discovery?.filters?.to) {
    secondaryFilterItems.push({
      key: 'to',
      label: '截止',
      value: discovery.filters.to,
      displayValue: discovery.filters.to,
    });
  }
  if (discovery?.filters?.watchlist) {
    const wlName =
      discovery.watchlists?.find((w) => w.id === discovery.filters.watchlist)?.name ||
      discovery.filters.watchlist;
    secondaryFilterItems.push({
      key: 'watchlist',
      label: '自选',
      value: discovery.filters.watchlist,
      displayValue: wlName,
    });
  }

  const [selectedGroup, setSelectedGroup] = useState<string>('全部');
  const [readerOpen, setReaderOpen] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [visibleLimit, setVisibleLimit] = useState(30);
  const loadMoreRef = useRef<HTMLDivElement | null>(null);
  const isDrawerOpen = Boolean(discovery?.drawer);

  useEffect(() => {
    if (isDrawerOpen) {
      setReaderOpen(false);
    }
  }, [isDrawerOpen]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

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

  const watchlistItems = useMemo(() => discovery?.watchlistItems || [], [discovery?.watchlistItems]);
  const allThemes = useMemo(() => discovery?.themes || [], [discovery?.themes]);

  const watchlistMatchesById = useMemo(() => {
    const map = new Map<string, Array<{ asset: string; name: string }>>();
    for (const item of allThemes) {
      map.set(item.id, matchThemeWatchlist(item, watchlistItems));
    }
    return map;
  }, [allThemes, watchlistItems]);

  const sectorCounts = useMemo(() => {
    const counts = new Map<string, number>();
    counts.set('全部', allThemes.length);
    for (const item of allThemes) {
      const bucket = item.sectorBucket || '其他';
      counts.set(bucket, (counts.get(bucket) || 0) + 1);
    }
    return counts;
  }, [allThemes]);

  const displayedThemes = useMemo(() => {
    return allThemes.filter((item) => {
      if (selectedGroup === '__priority__' && !item.highPriority) return false;
      if (selectedGroup === '__watchlist__' && (watchlistMatchesById.get(item.id)?.length || 0) === 0) {
        return false;
      }
      if (
        selectedGroup !== '全部' &&
        selectedGroup !== '__priority__' &&
        selectedGroup !== '__watchlist__' &&
        (item.sectorBucket || '其他') !== selectedGroup
      ) {
        return false;
      }
      return true;
    });
  }, [allThemes, selectedGroup, watchlistMatchesById]);

  const topHotItems = useMemo(() => {
    return [...allThemes]
      .sort((a, b) => (b.priorityScore ?? 50) - (a.priorityScore ?? 50))
      .slice(0, 8);
  }, [allThemes]);

  const watchlistStats = useMemo(() => {
    return watchlistItems.map((entry) => {
      let hits = 0;
      for (const matches of watchlistMatchesById.values()) {
        if (matches.some((m) => m.asset === entry.asset)) hits += 1;
      }
      return { ...entry, hits };
    });
  }, [watchlistItems, watchlistMatchesById]);

  useEffect(() => {
    setVisibleLimit(30);
  }, [selectedGroup, discovery?.query]);

  useEffect(() => {
    if (displayedThemes.length <= visibleLimit) return;
    const sentinel = loadMoreRef.current;
    if (!sentinel || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisibleLimit((n) => Math.min(displayedThemes.length, n + 30));
        }
      },
      { root: null, rootMargin: '400px 0px' },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [displayedThemes.length, visibleLimit]);

  const currentSelectedId = discovery?.selectedId;
  const readerCurrentIndex = useMemo(() => {
    if (!currentSelectedId) return displayedThemes.length ? 0 : -1;
    return displayedThemes.findIndex((t) => t.id === currentSelectedId);
  }, [displayedThemes, currentSelectedId]);

  useEffect(() => {
    if (!readerOpen) return;
    const onKey = (event: KeyboardEvent) => {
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
        setReaderOpen(false);
        return;
      }
      if (inEditable || readerCurrentIndex < 0) return;
      if ((event.key === 'ArrowUp' || event.key === 'k') && readerCurrentIndex > 0) {
        event.preventDefault();
        onDiscoveryActionRef.current?.('theme', displayedThemes[readerCurrentIndex - 1].id);
      } else if (
        (event.key === 'ArrowDown' || event.key === 'j') &&
        readerCurrentIndex < displayedThemes.length - 1
      ) {
        event.preventDefault();
        const nextIdx = readerCurrentIndex + 1;
        if (nextIdx >= visibleLimit) setVisibleLimit((n) => n + 30);
        onDiscoveryActionRef.current?.('theme', displayedThemes[nextIdx].id);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [readerOpen, readerCurrentIndex, displayedThemes, visibleLimit]);

  if (!discovery) return null;

  const current: DiscoveryThemeItem | undefined =
    allThemes.find((t) => t.id === discovery.selectedId) || displayedThemes[0] || allThemes[0];
  const rawNews = current?.sourceKind === 'news';
  const primaryMaterial = current?.materials?.[0];
  const primaryUrl = sanitizeHref(primaryMaterial?.url);
  const hasAnyFilter =
    Boolean(discovery.query) ||
    secondaryFilterItems.length > 0 ||
    selectedGroup !== '全部';
  const prevTheme = readerCurrentIndex > 0 ? displayedThemes[readerCurrentIndex - 1] : null;
  const nextTheme =
    readerCurrentIndex >= 0 && readerCurrentIndex < displayedThemes.length - 1
      ? displayedThemes[readerCurrentIndex + 1]
      : null;
  const currentWlMatches = current ? watchlistMatchesById.get(current.id) || [] : [];
  const currentExplicitAssets = current
    ? (current.assets || []).filter((code) => !currentWlMatches.some((w) => w.asset === code))
    : [];
  const topicQuery = current ? extractNewsSearchKeyword(current, currentWlMatches) : '';
  const researchSearchHref = topicQuery
    ? `#/intel/search?kind=research&q=${encodeURIComponent(topicQuery)}`
    : '#/intel/search?kind=research';
  const readerBodyRaw = current
    ? stripLeadingDuplicateTitle(current.title, current.description || current.change || '')
    : '';
  const showReaderBody = current ? !isRedundantNewsBody(current.title, readerBodyRaw) : false;
  const currentIsEnglish = current
    ? isMostlyEnglish(`${current.title || ''} ${readerBodyRaw}`)
    : false;

  const handleCopyCurrent = () => {
    if (!current || typeof navigator === 'undefined' || !navigator.clipboard?.writeText) return;
    const parts = [current.title];
    if (showReaderBody && readerBodyRaw.trim()) parts.push(readerBodyRaw.trim());
    const meta = [current.publisher, current.publishedAt].filter(Boolean).join(' · ');
    if (meta) parts.push(meta);
    if (primaryUrl) parts.push(primaryUrl);
    void navigator.clipboard.writeText(parts.join('\n\n')).then(() => {
      setCopiedId(current.id);
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopiedId(null), 1800);
    });
  };

  const handleResetAllFilters = () => {
    setSelectedGroup('全部');
    if (discovery.query) props.onDiscoveryFilterChange?.('query', '');
    for (const item of secondaryFilterItems) {
      props.onDiscoveryFilterChange?.(item.key, '');
    }
  };

  const handleHarnessAnalyze = () => {
    if (!current || typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    setReaderOpen(false);
    const groupId = mapDiscoveryCategoryToInstituteGroup(current.sectorBucket || current.category);
    const prompt = buildNewsAiQuickPrompt(current, primaryUrl);
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId,
          prompt,
          statusMessage: `已带入「${current.title}」到 Harness 做 AI 解读（未自动发送）`,
        },
      }),
    );
  };

  const freshness = discovery.freshness;
  const freshnessParts: string[] = [];
  if (freshness?.news?.status === 'unavailable') {
    freshnessParts.push('原始资讯读取失败，保留上次资料');
  } else if (freshness?.news?.status === 'empty') {
    freshnessParts.push('原始资讯来源返回空列表');
  } else if (freshness?.news?.cacheStatus === 'expired') {
    freshnessParts.push('上游原始资讯缓存已过期（保留原始发布时间）');
  }
  if (freshness?.events?.status === 'unavailable') {
    freshnessParts.push('事件与研判读取失败，原始资讯单独更新');
  } else if (freshness?.events?.cacheStatus === 'expired') {
    freshnessParts.push('上游事件汇总缓存已过期（不代表原始资讯无更新）');
  }
  if (!freshnessParts.length && freshness) {
    if (freshness.news?.retrievedAt) {
      freshnessParts.push(`资讯读取 ${freshness.news.retrievedAt}`);
    }
    if (freshness.news?.latestPublishedAt) {
      freshnessParts.push(`最新发布 ${freshness.news.latestPublishedAt}`);
    }
    if (!freshness.news?.retrievedAt && freshness.events?.sourceAsOf) {
      freshnessParts.push(`事件汇总 ${freshness.events.sourceAsOf}`);
    }
  }
  const freshnessSummary = freshnessParts.join(' · ');

  const highPriorityCount = allThemes.filter((t) => t.highPriority).length;
  const watchlistHitCount = allThemes.filter(
    (t) => (watchlistMatchesById.get(t.id)?.length || 0) > 0,
  ).length;

  const drawer = discovery.drawer;
  const rDraft = drawer?.researchDraft;
  const tDraft = drawer?.trackDraft;

  const openCardReader = (id: string) => {
    props.onDiscoveryAction?.('theme', id);
    setReaderOpen(true);
  };

  const availableMacroSectors = NEWS_MACRO_SECTORS.filter(
    (sec) => (sectorCounts.get(sec) || 0) > 0,
  );
  const availableIndustrySectors = NEWS_INDUSTRY_SECTORS.filter(
    (sec) => (sectorCounts.get(sec) || 0) > 0,
  );
  const otherSectorCount = sectorCounts.get('其他') || 0;
  const isInitialLoading =
    allThemes.length === 0 &&
    (Boolean(props.loading) || discovery.emptyState?.code === 'loading');

  return (
    <div
      ref={pageRef}
      className="intel-page discovery-page d-page rwb-news-page"
      data-discovery-feed={discovery.feedView}
    >
      <IntelNavStrip tabs={props.navTabs} />

      {props.error && allThemes.length > 0 ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}

      <div className="rwb-wl-subnav rwb-news-topstrip">
        <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll" role="tablist" aria-label="资讯研究所分类">
          <button
            type="button"
            role="tab"
            aria-selected={selectedGroup === '全部'}
            className={`rwb-wl-subnav-tab${selectedGroup === '全部' ? ' is-active' : ''}`}
            data-discovery-action="view"
            data-id="news"
            onClick={() => setSelectedGroup('全部')}
          >
            全部
            {!isInitialLoading ? (
              <span className="rwb-wl-subnav-cnt">{sectorCounts.get('全部') || 0}</span>
            ) : null}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={selectedGroup === '__priority__'}
            className={`rwb-wl-subnav-tab${selectedGroup === '__priority__' ? ' is-active' : ''}`}
            onClick={() => setSelectedGroup('__priority__')}
          >
            重点
            {highPriorityCount > 0 ? <span className="rwb-wl-subnav-cnt is-accent">{highPriorityCount}</span> : null}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={selectedGroup === '__watchlist__'}
            className={`rwb-wl-subnav-tab${selectedGroup === '__watchlist__' ? ' is-active' : ''}`}
            onClick={() => setSelectedGroup('__watchlist__')}
          >
            自选
            {watchlistHitCount > 0 ? <span className="rwb-wl-subnav-cnt">{watchlistHitCount}</span> : null}
          </button>

          {availableMacroSectors.length > 0 ? <span className="rwb-news-sector-sep" aria-hidden="true" /> : null}

          {availableMacroSectors.map((sec) => (
            <button
              key={sec}
              type="button"
              role="tab"
              aria-selected={selectedGroup === sec}
              className={`rwb-wl-subnav-tab${selectedGroup === sec ? ' is-active' : ''}`}
              onClick={() => setSelectedGroup(sec)}
            >
              {sec}
              <span className="rwb-wl-subnav-cnt">{sectorCounts.get(sec) || 0}</span>
            </button>
          ))}

          {availableIndustrySectors.length > 0 ? <span className="rwb-news-sector-sep" aria-hidden="true" /> : null}

          {availableIndustrySectors.map((sec) => (
            <button
              key={sec}
              type="button"
              role="tab"
              aria-selected={selectedGroup === sec}
              className={`rwb-wl-subnav-tab${selectedGroup === sec ? ' is-active' : ''}`}
              onClick={() => setSelectedGroup(sec)}
            >
              {sec}
              <span className="rwb-wl-subnav-cnt">{sectorCounts.get(sec) || 0}</span>
            </button>
          ))}

          {isInitialLoading ? (
            <>
              <span className="rwb-news-sector-sep" aria-hidden="true" />
              <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
              <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
              <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
              <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
              <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
            </>
          ) : null}

          {otherSectorCount > 0 ? (
            <button
              type="button"
              role="tab"
              aria-selected={selectedGroup === '其他'}
              className={`rwb-wl-subnav-tab${selectedGroup === '其他' ? ' is-active' : ''}`}
              onClick={() => setSelectedGroup('其他')}
            >
              其他
              <span className="rwb-wl-subnav-cnt">{otherSectorCount}</span>
            </button>
          ) : null}
        </div>

        <div className="rwb-wl-subnav-right">
          <IntelSearchBox
            scope="discovery"
            id="discovery-query"
            dataDiscoveryQuery
            value={discovery.query}
            ariaLabel="筛选资讯"
            placeholder="搜索标题 / 标的 / 来源…"
            onChange={(next) => props.onDiscoveryFilterChange?.('query', next)}
          />
          <span className="sr-only" data-discovery-freshness="">
            {freshnessSummary || '多源实时聚合'}
          </span>
          <RefreshButton
            id="discovery-refresh-button"
            iconOnly
            size="md"
            loading={Boolean(props.loading)}
            data-discovery-action="refresh"
            aria-label={props.loading ? '正在刷新实时资讯' : '刷新实时资讯'}
            title={freshnessSummary || '刷新实时资讯'}
            onClick={() => (props.onDiscoveryAction ? props.onDiscoveryAction('refresh') : props.onRefresh?.())}
          />
        </div>
      </div>

      <div className="rwb-news-layout">
        <section className="rwb-news-main" aria-label="实时资讯流">
          {isInitialLoading ? (
            <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载实时资讯">
              {[0, 1, 2, 3, 4, 5, 6].map((idx) => (
                <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                  <div className="rwb-news-skeleton-meta">
                    <span className="rwb-skel rwb-skel-clock" />
                    <span className="rwb-skel rwb-skel-badge" />
                    <span className="rwb-skel rwb-skel-badge is-short" />
                  </div>
                  <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                  <div className="rwb-skel rwb-skel-line" />
                  <div className={`rwb-skel rwb-skel-line is-short`} />
                </div>
              ))}
            </div>
          ) : !displayedThemes.length ? (() => {
            const emptyCode = discovery.emptyState?.code || (props.error && !allThemes.length ? 'source_error' : 'filtered_empty');
            const isSourceError = emptyCode === 'source_error';
            const isSourceEmpty = emptyCode === 'source_empty';
            const emptyTitle = isSourceError
              ? '实时资讯暂不可用'
              : isSourceEmpty
                ? '暂无实时资讯'
                : emptyCode === 'association_unknown'
                  ? discovery.emptyState?.title || '来源未提供可核验资产关联'
                  : '暂无匹配的资讯';
            const emptyDesc = isSourceError
              ? props.error || '上游资讯源响应超时或暂时不可达，可稍后手动重试。'
              : isSourceEmpty
                ? '当前来源暂未返回最新内容，可稍后刷新查看。'
                : emptyCode === 'association_unknown'
                  ? '无法据此判断是否涉及自选。可取消自选筛选阅读原始资讯，不把缺关联解释为没有自选资讯。'
                  : '尝试更换关键词，或切换分类查看全部实时资讯。';
            const triggerRefresh = () =>
              props.onDiscoveryAction ? props.onDiscoveryAction('refresh') : props.onRefresh?.();
            return (
              <section className="d-empty" role={isSourceError ? 'alert' : 'status'}>
                <h2>{emptyTitle}</h2>
                <p>{emptyDesc}</p>
                {isSourceError || isSourceEmpty ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={Boolean(props.loading)}
                    data-discovery-action="refresh"
                    onClick={triggerRefresh}
                  >
                    {props.loading ? '刷新中…' : '重新加载'}
                  </Button>
                ) : hasAnyFilter ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    data-discovery-filter-reset=""
                    onClick={handleResetAllFilters}
                  >
                    重置筛选
                  </Button>
                ) : null}
              </section>
            );
          })() : (
            <div className="rwb-news-feed">
              {displayedThemes.slice(0, visibleLimit).map((item) => {
                const selected = readerOpen && current?.id === item.id;
                const wlMatches = watchlistMatchesById.get(item.id) || [];
                const explicitAssets = (item.assets || []).filter(
                  (code) => !wlMatches.some((w) => w.asset === code),
                );
                const isCls = item.sourceChannel === 'cls';
                return (
                  <article
                    key={item.id}
                    className={`rwb-news-card${selected ? ' is-selected' : ''}`}
                    data-discovery-action="theme"
                    data-id={item.id}
                    onClick={() => openCardReader(item.id)}
                  >
                    <div className="rwb-news-card-meta">
                      <time className="rwb-news-clock">
                        {formatNewsClock(item.publishedAtRaw, item.publishedAt)}
                      </time>
                      <span className={`rwb-news-source-tag${isCls ? ' is-cls' : ''}`}>
                        {item.publisher || '公开来源'}
                      </span>
                      <span className="rwb-news-sector-tag">
                        {item.sectorBucket || item.category || '综合'}
                      </span>
                      {item.highPriority ? (
                        <span className="rwb-news-priority-tag">高优先</span>
                      ) : null}
                      {wlMatches.length ? (
                        <span className="rwb-news-watch-tag">自选相关</span>
                      ) : null}
                    </div>
                    <h3 className="rwb-news-card-title">{item.title || item.name}</h3>
                    {item.description ? (
                      <p className="rwb-news-card-excerpt">{item.description}</p>
                    ) : null}
                    <div className="rwb-news-card-foot">
                      <div
                        className="rwb-news-stock-row"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {wlMatches.slice(0, 3).map((w) => (
                          <a
                            key={w.asset}
                            className="rwb-news-stock-chip is-watch"
                            href={buildDiscoveryAssetHref(w.asset, 'stock', 'overview')}
                          >
                            {w.name} {w.asset.split('.')[0]}
                          </a>
                        ))}
                        {explicitAssets.slice(0, 3).map((code) => (
                          <a
                            key={code}
                            className="rwb-news-stock-chip"
                            href={buildDiscoveryAssetHref(code, 'stock', 'overview')}
                          >
                            {code}
                          </a>
                        ))}
                      </div>
                      <span className="rwb-news-card-cta">读全文 / AI速览 ›</span>
                    </div>
                  </article>
                );
              })}

              {displayedThemes.length > visibleLimit ? (
                <div
                  ref={loadMoreRef}
                  className="rwb-news-load-more"
                  role="status"
                  aria-live="polite"
                >
                  正在加载更多资讯…
                </div>
              ) : null}
            </div>
          )}
        </section>

        <aside className="rwb-news-sidebar" aria-label="重点排行与自选动态">
          <section className="rwb-news-side-card">
            <h2 className="rwb-news-side-title">重点高热 Top 8</h2>
            {isInitialLoading ? (
              <div className="rwb-news-skeleton-side" aria-hidden="true">
                {[0, 1, 2, 3, 4, 5].map((idx) => (
                  <div key={idx} className="rwb-news-skeleton-rank">
                    <span className="rwb-skel rwb-skel-num" />
                    <span className={`rwb-skel rwb-skel-rank-bar is-w${(idx % 3) + 1}`} />
                  </div>
                ))}
              </div>
            ) : topHotItems.length ? (
              <ol className="rwb-news-rank-list">
                {topHotItems.map((item, idx) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      className="rwb-news-rank-btn"
                      onClick={() => openCardReader(item.id)}
                    >
                      <span className={`rwb-news-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                        {idx + 1}
                      </span>
                      <span className="rwb-news-rank-text">{item.title || item.name}</span>
                    </button>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="d-inline-note">暂无高热资讯。</p>
            )}
          </section>

          <section className="rwb-news-side-card">
            <div className="rwb-news-side-head">
              <h2 className="rwb-news-side-title">自选股动态</h2>
              <a className="d-text-button" href="#/assets">
                管理自选
              </a>
            </div>
            {isInitialLoading ? (
              <div className="rwb-news-skeleton-side" aria-hidden="true">
                {[0, 1, 2, 3].map((idx) => (
                  <div key={idx} className="rwb-news-skeleton-watch">
                    <span className="rwb-skel rwb-skel-watch-name" />
                    <span className="rwb-skel rwb-skel-watch-btn" />
                  </div>
                ))}
              </div>
            ) : watchlistStats.length ? (
              <div className="rwb-news-watch-list">
                {watchlistStats.slice(0, 8).map((w) => (
                  <div key={w.asset} className="rwb-news-watch-row">
                    <a
                      className="rwb-news-watch-link"
                      href={buildDiscoveryAssetHref(w.asset, w.assetType || 'stock', 'overview')}
                    >
                      <strong>{w.name}</strong>
                      <span>{w.asset}</span>
                    </a>
                    <button
                      type="button"
                      className={`rwb-news-watch-hit${w.hits > 0 ? ' has-hits' : ''}`}
                      onClick={() =>
                        props.onDiscoveryFilterChange?.('query', w.name || w.asset.split('.')[0])
                      }
                      title={`按 ${w.name} 筛选资讯`}
                    >
                      {w.hits > 0 ? `${w.hits} 条动态` : '搜资讯'}
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="d-inline-note">暂未添加自选股，前往资产页添加后自动联动监测。</p>
            )}
          </section>
        </aside>
      </div>

      {readerOpen && !drawer && current ? (
        <div
          className="d-drawer-backdrop rwb-news-reader-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) setReaderOpen(false);
          }}
        >
          <aside
            className="d-drawer rwb-news-reader-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="rwb-news-reader-title"
          >
            <div className="rwb-reader-topbar">
              <div className="rwb-reader-pager">
                <button
                  type="button"
                  className="rwb-reader-nav-btn"
                  disabled={!prevTheme}
                  title="上一条（↑）"
                  onClick={() => prevTheme && props.onDiscoveryAction?.('theme', prevTheme.id)}
                >
                  ‹ 上一条
                </button>
                <button
                  type="button"
                  className="rwb-reader-nav-btn"
                  disabled={!nextTheme}
                  title="下一条（↓）"
                  onClick={() => {
                    if (!nextTheme) return;
                    if (readerCurrentIndex + 1 >= visibleLimit) setVisibleLimit((n) => n + 30);
                    props.onDiscoveryAction?.('theme', nextTheme.id);
                  }}
                >
                  下一条 ›
                </button>
                {readerCurrentIndex >= 0 ? (
                  <span className="rwb-reader-counter">
                    {readerCurrentIndex + 1} / {displayedThemes.length}
                  </span>
                ) : null}
              </div>

              <div className="rwb-reader-topbar-right">
                <button
                  type="button"
                  className="rwb-reader-nav-btn"
                  onClick={handleCopyCurrent}
                >
                  {copiedId === current.id ? '已复制' : '复制'}
                </button>
                {primaryUrl ? (
                  <a
                    className="rwb-reader-ext-link"
                    href={primaryUrl}
                    {...safeExternalProps(primaryUrl)}
                  >
                    原文 ↗
                  </a>
                ) : null}
                <button
                  type="button"
                  className="d-close rwb-reader-close"
                  aria-label="关闭阅读抽屉"
                  onClick={() => setReaderOpen(false)}
                >
                  <ShellIcon name="close" />
                </button>
              </div>
            </div>

            <div className="d-drawer-body rwb-reader-scroll">
              <article className="rwb-reader-article">
                <div className="rwb-news-card-meta rwb-reader-badges">
                  <span className={`rwb-news-source-tag${current.sourceChannel === 'cls' ? ' is-cls' : ''}`}>
                    {current.publisher || primaryMaterial?.publisher || '公开来源'}
                  </span>
                  <span className="rwb-news-sector-tag">
                    {current.sectorBucket || current.category || '其他'}
                  </span>
                  {current.highPriority ? (
                    <span className="rwb-news-priority-tag">高优先</span>
                  ) : null}
                  <time className="rwb-news-clock">
                    {current.publishedAt || primaryMaterial?.publishedAt || '时间待核实'}
                  </time>
                </div>

                <h2 id="rwb-news-reader-title" className="rwb-reader-title" tabIndex={-1}>
                  {current.title}
                </h2>

                {showReaderBody ? (
                  <div className="rwb-reader-body">
                    <p>{readerBodyRaw}</p>
                  </div>
                ) : (
                  <p className="rwb-reader-flash-note">快讯短电报 · 标题已含完整内容</p>
                )}

                {current.next && !rawNews ? (
                  <div className="rwb-reader-callout">
                    <span className="rwb-reader-callout-label">下一验证点</span>
                    <p>{current.next}</p>
                  </div>
                ) : null}

                {current.counterPoints?.length ? (
                  <div className="rwb-reader-callout is-warn">
                    <span className="rwb-reader-callout-label">反方与边界</span>
                    <p>{current.counterPoints.join('；')}</p>
                  </div>
                ) : null}

                {currentWlMatches.length || currentExplicitAssets.length ? (
                  <div className="rwb-reader-assets" aria-label="关联标的">
                    {currentWlMatches.map((w) => (
                      <a
                        key={`wl-${w.asset}`}
                        className="rwb-news-watch-chip"
                        href={buildDiscoveryAssetHref(w.asset, 'stock', 'overview')}
                      >
                        自选 · {w.name} {w.asset.split('.')[0]}
                      </a>
                    ))}
                    {currentExplicitAssets.map((code) => (
                      <a
                        key={code}
                        className="rwb-news-stock-chip"
                        href={buildDiscoveryAssetHref(code, 'stock', 'overview')}
                      >
                        {code}
                      </a>
                    ))}
                  </div>
                ) : null}
              </article>

              <section className="rwb-reader-actionbar" aria-label="研究操作">
                <Button
                  variant="primary"
                  data-discovery-action="harness-analyze"
                  onClick={handleHarnessAnalyze}
                >
                  {currentIsEnglish ? 'AI 翻译与解读' : 'AI 解读'}
                </Button>
                <a
                  className="button"
                  href={researchSearchHref}
                  onClick={() => setReaderOpen(false)}
                >
                  {topicQuery ? `查「${topicQuery}」研报` : '查相关研报'}
                </a>
              </section>
            </div>
          </aside>
        </div>
      ) : null}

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

function toLocalDatetimeInput(value?: string): string {
  if (!value) return '';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value.slice(0, 23);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, -1);
}

function formatPctChip(pct?: number | null): { text: string; tone: 'up' | 'down' | 'flat' } | null {
  if (typeof pct !== 'number' || !Number.isFinite(pct)) return null;
  const sign = pct > 0 ? '+' : '';
  return {
    text: `${sign}${pct.toFixed(2)}%`,
    tone: pct > 0 ? 'up' : pct < 0 ? 'down' : 'flat',
  };
}

function buildHotClusterHarnessPrompt(cluster: HotInsightCluster): string {
  const lines = [
    `请对热点主线「${cluster.name}」进行买方深度推演与预期差核验：`,
    `- 热点标题：${cluster.title}`,
    `- 热度评分：${cluster.heatScore} · 证据支撑：${cluster.supportLevel || '中'}${cluster.activityLabel ? ` · 市场表现：${cluster.activityLabel}` : ''}`,
    `- 核心逻辑：${cluster.thesis}`,
  ];
  if (cluster.chainRaw) lines.push(`- 产业链传导：${cluster.chainRaw}`);
  if (cluster.beneficiaries.length) {
    lines.push(
      `- 关注标的：${cluster.beneficiaries.slice(0, 5).map((b) => `${b.name}(${b.symbol})`).join('、')}`,
    );
  }
  if (cluster.milestones.length) {
    lines.push(`- 关键验证节点：${cluster.milestones.slice(0, 3).map((m) => m.event).join('；')}`);
  }
  lines.push('请结合最新研报与公告，拆解核心预期差、证伪条件以及具体受益标的的弹性排序。');
  return lines.join('\n');
}

function stripHotTitlePrefix(name?: string, title?: string): string {
  const cleanTitle = (title || '').trim();
  const cleanName = (name || '').trim();
  if (!cleanTitle || !cleanName) return cleanTitle;
  const prefixes = [`${cleanName}：`, `${cleanName}:`, `${cleanName} - `, `${cleanName}—`];
  for (const prefix of prefixes) {
    if (cleanTitle.startsWith(prefix)) {
      return cleanTitle.slice(prefix.length).trim() || cleanTitle;
    }
  }
  return cleanTitle;
}

function HotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const hot = props.hot;
  const [engineMode, setEngineMode] = useState(() => Boolean(hot && hot.view !== 'events'));
  const [activeChannel, setActiveChannel] = useState<string>('全市场');
  const [clusterQuery, setClusterQuery] = useState<string>('');
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(null);
  const [refKindFilter, setRefKindFilter] = useState<string>('全部');
  const [filterDraft, setFilterDraft] = useState({
    channelId: hot?.filters.channelId || '',
    sort: hot?.filters.sort || 'recent',
    q: hot?.filters.q || '',
    topic: hot?.filters.topic || '',
    institution: hot?.filters.institution || '',
    asset: hot?.filters.asset || '',
    from: hot?.filters.from || '',
    to: hot?.filters.to || '',
  });
  const [briefChannelId, setBriefChannelId] = useState(
    hot?.filters.channelId || hot?.channels[0]?.channelId || '',
  );
  const [researchQuestion, setResearchQuestion] = useState('');
  const [researchMode, setResearchMode] = useState<'fingpt' | 'claw'>('fingpt');
  const [selectedBriefMaterials, setSelectedBriefMaterials] = useState<string[]>([]);
  const [followForm, setFollowForm] = useState({
    kind: 'channel',
    target: '',
    name: '',
    reason: '',
  });
  const [channelForm, setChannelForm] = useState({
    channelId: hot?.editChannel || '',
    config: hot?.channelDraftJson || '{\n  "name": "新频道",\n  "topics": [],\n  "sourceIds": []\n}',
  });
  const [planForm, setPlanForm] = useState({
    name: '频道周期简报',
    channelId: hot?.filters.channelId || hot?.channels[0]?.channelId || '',
    firstRunAt: '',
    intervalSeconds: '86400',
    windowSeconds: '86400',
    maxEvents: '10',
    timezone: hot?.timezone || 'Asia/Shanghai',
    sort: 'importance',
    enabled: false,
    reason: '',
  });
  const [correctionForm, setCorrectionForm] = useState<{
    type: string;
    title: string;
    target: string;
    targetExpected: string;
    channelIds: string[];
    dates: string;
    reason: string;
  }>({
    type: 'title',
    title: hot?.detail?.title || '',
    target: '',
    targetExpected: '',
    channelIds: [],
    dates: '{"occurred":"","effective":""}',
    reason: '',
  });
  const [sourceDrafts, setSourceDrafts] = useState<
    Record<string, { enabled: string; frequencySeconds: string; useCatalog: boolean; reason: string }>
  >({});

  useEffect(() => {
    setBriefChannelId((prev) =>
      hot?.channels.some((c) => c.channelId === prev)
        ? prev
        : hot?.filters.channelId || hot?.channels[0]?.channelId || '',
    );
  }, [hot?.filters.channelId, hot?.channels]);

  useEffect(() => {
    const defaultChannel = hot?.filters.channelId || hot?.channels[0]?.channelId || '';
    const defaultTimezone = hot?.timezone || 'Asia/Shanghai';
    const matchedPlan = hot?.editPlan
      ? (hot.plans || []).find((p) => p.planId === hot.editPlan)
      : undefined;
    const draft = hot?.planDraft || matchedPlan;
    if (draft || hot?.editPlan) {
      setPlanForm({
        name: String(draft?.name || '频道周期简报'),
        channelId: String(draft?.channelId || defaultChannel),
        firstRunAt: toLocalDatetimeInput(draft?.firstRunAt),
        intervalSeconds: String(draft?.intervalSeconds ?? 86400),
        windowSeconds: String(draft?.windowSeconds ?? 86400),
        maxEvents: String(draft?.maxEvents ?? 10),
        timezone: String(draft?.timezone || defaultTimezone),
        sort: String(draft?.sort || 'importance'),
        enabled: Boolean(draft?.enabled),
        reason: '',
      });
    } else {
      setPlanForm({
        name: '频道周期简报',
        channelId: defaultChannel,
        firstRunAt: '',
        intervalSeconds: '86400',
        windowSeconds: '86400',
        maxEvents: '10',
        timezone: defaultTimezone,
        sort: 'importance',
        enabled: false,
        reason: '',
      });
    }
  }, [hot?.editPlan, hot?.planDraft, hot?.plans, hot?.filters.channelId, hot?.channels, hot?.timezone]);

  useEffect(() => {
    setFilterDraft({
      channelId: hot?.filters.channelId || '',
      sort: hot?.filters.sort || 'recent',
      q: hot?.filters.q || '',
      topic: hot?.filters.topic || '',
      institution: hot?.filters.institution || '',
      asset: hot?.filters.asset || '',
      from: hot?.filters.from || '',
      to: hot?.filters.to || '',
    });
  }, [
    hot?.filters.channelId,
    hot?.filters.sort,
    hot?.filters.q,
    hot?.filters.topic,
    hot?.filters.institution,
    hot?.filters.asset,
    hot?.filters.from,
    hot?.filters.to,
  ]);

  useEffect(() => {
    setChannelForm({
      channelId: hot?.editChannel || '',
      config:
        hot?.channelDraftJson || '{\n  "name": "新频道",\n  "topics": [],\n  "sourceIds": []\n}',
    });
  }, [hot?.editChannel, hot?.channelDraftJson]);

  useEffect(() => {
    if (hot && hot.view !== 'events') {
      setEngineMode(true);
    }
  }, [hot?.view]);

  if (!hot) return null;

  const insights = hot.insights;
  const watchlistItems = hot.watchlistItems || [];
  const allClusters = insights?.clusters || [];
  const watchlistMatchCluster = (c: HotInsightCluster): boolean => {
    if (!watchlistItems.length) return false;
    const text = `${c.name} ${c.title} ${c.thesis} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
    return watchlistItems.some((w) => {
      const code = w.asset.toLowerCase();
      const base = code.split('.')[0];
      return (
        text.includes(code) ||
        (base.length >= 4 && text.includes(base)) ||
        (w.name.length >= 2 && text.includes(w.name.toLowerCase()))
      );
    });
  };
  const watchlistClusterCount = allClusters.filter(watchlistMatchCluster).length;
  const filteredClusters = allClusters.filter((c) => {
    if (activeChannel === '自选' && !watchlistMatchCluster(c)) return false;
    if (activeChannel !== '全市场' && activeChannel !== '自选' && !c.channelBuckets.includes(activeChannel)) {
      return false;
    }
    const q = clusterQuery.trim().toLowerCase();
    if (q) {
      const hay = `${c.name} ${c.title} ${c.thesis} ${c.chainRaw || ''} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const selectedCluster = selectedClusterId
    ? allClusters.find((c) => c.id === selectedClusterId) || null
    : null;
  const activeBriefings = useMemo(
    () => (insights?.briefings || []).filter((b) => (b.items?.length || 0) > 0),
    [insights?.briefings],
  );
  const triggerHotHarness = (cluster: HotInsightCluster) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(cluster.name || cluster.group),
          prompt: buildHotClusterHarnessPrompt(cluster),
          statusMessage: `已带入热点主线「${cluster.name}」到 Harness 深度推演（未自动发送）`,
        },
      }),
    );
  };

  const disabled = Boolean(props.busy || hot.pendingRequestId);
  const statusLabel =
    hot.statusState === 'initialized'
      ? '运行中'
      : hot.statusState === 'stopped'
        ? '已停止'
        : '尚未配置';

  const briefMaterials = (hot.brief?.events || []).flatMap((ev) => ev.reports || []);

  const renderDetailSection = (detail: HotEventDetailModel) => (
    <aside className="hot-detail">
      <header>
        <h2>{detail.title}</h2>
        <Button
          variant="ghost"
          size="sm"
          data-hot-action="close-detail"
          onClick={() => props.onHotAction?.('close-detail')}
        >
          关闭详情
        </Button>
      </header>
      <p className="small muted">
        观察截止 {detail.cutoff || '未知'} · 事件版本 {detail.revision}
      </p>
      <p>
        发生时间 {detail.occurredAt || '未知'} · 生效时间 {detail.effectiveAt || '未知'}
      </p>
      {detail.judgments.map((j, idx) => (
        <section key={`${j.channelId}-${idx}`}>
          <h3>{j.channelName || j.channelId}</h3>
          <dl className="hot-metrics">
            <div>
              <dt>相关性</dt>
              <dd>{j.relevance ?? '—'}</dd>
            </div>
            <div>
              <dt>研究重要性</dt>
              <dd>{j.importance ?? '—'}</dd>
            </div>
            <div>
              <dt>传播热度</dt>
              <dd>{j.heat ?? '—'}</dd>
            </div>
            <div>
              <dt>信息增量</dt>
              <dd>{j.informationIncrement ?? '—'}</dd>
            </div>
          </dl>
          {j.reason ? <p>{j.reason}</p> : null}
        </section>
      ))}
      <h3>来源报道</h3>
      {detail.reports.map((rep) => {
        const repUrl = sanitizeHref(rep.url);
        const checked = (hot.selectedMaterialIds || []).includes(rep.materialId);
        return (
          <article key={rep.materialId} className="hot-report">
            <h3>
              {repUrl ? (
                <a href={repUrl} {...safeExternalProps(repUrl)}>
                  {rep.title}
                </a>
              ) : (
                rep.title
              )}
            </h3>
            <p>{rep.excerpt || '来源未提供摘要。'}</p>
            <p className="muted small">
              发布 {rep.publishedAt || '未知'} · 取得 {rep.acquiredAt || '未知'}
            </p>
            <label className="small">
              <input
                type="checkbox"
                name="materialIds"
                data-hot-material={rep.materialId}
                value={rep.materialId}
                checked={checked}
                onChange={(e) =>
                  props.onHotSelectMaterial?.(rep.materialId, e.currentTarget.checked)
                }
              />{' '}
              选择此材料用于拆分或重新归属
            </label>
          </article>
        );
      })}
      {detail.reportOffset + detail.reports.length < (detail.materialCount ?? 0) ? (
        <Button
          size="sm"
          variant="secondary"
          data-hot-action="more-reports"
          disabled={Boolean(props.loading)}
          onClick={() => props.onHotAction?.('more-reports')}
        >
          更多来源报道
        </Button>
      ) : null}
      <form
        data-hot-form="brief"
        data-hot-brief="true"
        onSubmit={(e) => {
          e.preventDefault();
          props.onHotSubmit?.('brief', { channelId: briefChannelId });
        }}
      >
        <label>
          简报频道
          <Select
            name="channelId"
            value={briefChannelId}
            onChange={(e) => setBriefChannelId(e.currentTarget.value)}
          >
            {hot.channels.map((c) => (
              <option key={c.channelId} value={c.channelId}>
                {c.name}
              </option>
            ))}
          </Select>
        </label>
        <Button type="submit" variant="primary" disabled={disabled}>
          生成此事件简报
        </Button>
      </form>
      <Button
        variant="secondary"
        data-hot-action="follow-event"
        data-hot-follow="event"
        disabled={disabled}
        onClick={() => props.onHotAction?.('follow-event', { eventId: detail.canonicalId })}
      >
        加入跟踪
      </Button>
      <details className="hot-correction">
        <summary>人工纠错</summary>
        <form
          id="hot-correction"
          data-hot-form="correction"
          onSubmit={(e) => {
            e.preventDefault();
            props.onHotSubmit?.('correction', correctionForm);
          }}
        >
          <label>
            纠错类型
            <Select
              name="type"
              value={correctionForm.type}
              onChange={(e) =>
                setCorrectionForm({ ...correctionForm, type: e.currentTarget.value })
              }
            >
              <option value="title">修改标题</option>
              <option value="merge">合并到目标事件</option>
              <option value="split">拆分已选材料为新事件</option>
              <option value="reassign">将已选材料改归目标事件</option>
              <option value="times">调整发生与生效时间</option>
              <option value="channels">重新指定频道关联</option>
            </Select>
          </label>
          {['title', 'split'].includes(correctionForm.type) ? (
            <label>
              事件标题
              <input
                name="title"
                required
                value={correctionForm.title}
                onChange={(e) =>
                  setCorrectionForm({ ...correctionForm, title: e.currentTarget.value })
                }
              />
            </label>
          ) : null}
          {['merge', 'reassign'].includes(correctionForm.type) ? (
            <>
              <label>
                目标事件 ID
                <input
                  name="target"
                  required
                  value={correctionForm.target}
                  onChange={(e) =>
                    setCorrectionForm({ ...correctionForm, target: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                目标事件预期版本
                <input
                  name="targetExpected"
                  type="number"
                  min="1"
                  required
                  value={correctionForm.targetExpected}
                  onChange={(e) =>
                    setCorrectionForm({
                      ...correctionForm,
                      targetExpected: e.currentTarget.value,
                    })
                  }
                />
              </label>
            </>
          ) : null}
          {correctionForm.type === 'times' ? (
            <label>
              时间 JSON（occurred 与 effective）
              <input
                name="dates"
                required
                value={correctionForm.dates}
                onChange={(e) =>
                  setCorrectionForm({ ...correctionForm, dates: e.currentTarget.value })
                }
              />
            </label>
          ) : null}
          {correctionForm.type === 'channels' ? (
            <label>
              目标频道（多选）
              <select
                name="channelIds"
                multiple
                value={correctionForm.channelIds}
                onChange={(e) =>
                  setCorrectionForm({
                    ...correctionForm,
                    channelIds: Array.from(e.currentTarget.selectedOptions).map((o) => o.value),
                  })
                }
              >
                {hot.channels.map((ch) => (
                  <option key={ch.channelId} value={ch.channelId}>
                    {ch.name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label>
            纠错原因
            <textarea
              name="reason"
              required
              rows={2}
              value={correctionForm.reason}
              onChange={(e) =>
                setCorrectionForm({ ...correctionForm, reason: e.currentTarget.value })
              }
            />
          </label>
          <Button type="submit" variant="secondary" disabled={disabled}>
            保存纠错
          </Button>
        </form>
      </details>
    </aside>
  );

  const hotInitialLoading = Boolean(hot.insightsLoading || props.loading) && !allClusters.length;
  const hotChannelCountMap = useMemo(() => {
    const map = new Map<string, number>();
    for (const ch of insights?.channels || []) {
      map.set(ch.id, ch.count);
    }
    return map;
  }, [insights?.channels]);
  const hotMacroChannels = NEWS_MACRO_SECTORS.filter(
    (sec) => (hotChannelCountMap.get(sec) || 0) > 0,
  );
  const hotIndustryChannels = NEWS_INDUSTRY_SECTORS.filter(
    (sec) => (hotChannelCountMap.get(sec) || 0) > 0,
  );
  const hotOtherCount = hotChannelCountMap.get('其他') || 0;

  return (
    <section
      className={engineMode || hot.view !== 'events' ? 'hot-reader rwb-hot-page' : 'rwb-hot-page'}
      data-hot-workspace="true"
      aria-busy={Boolean(props.loading || hot.insightsLoading)}
    >
      {engineMode || hot.view !== 'events' ? (
        <div className="rwb-sticky-page-head">
          <header className="page-header">
            <div>
              <h1>本地热点与事件引擎</h1>
              <p className="muted">共享事实与原文，按研究方向判断重要性。</p>
            </div>
            <div className="rwb-hot-header-actions">
              <Button
                variant="secondary"
                size="sm"
                data-hot-action="refresh-insights"
                disabled={Boolean(hot.insightsLoading || props.loading)}
                onClick={() =>
                  props.onHotAction ? props.onHotAction('refresh') : props.onRefresh?.()
                }
              >
                <ShellIcon name="restore" />
                刷新
              </Button>
              <Button variant="primary" size="sm" onClick={() => setEngineMode(false)}>
                返回热点洞察
              </Button>
            </div>
          </header>
        </div>
      ) : null}

      <IntelNavStrip tabs={props.navTabs} />

      {!engineMode && hot.view === 'events' ? (
        <div className="rwb-hot-insights-root" data-hot-insights="true">
          {hot.insightsError ? <StatusBanner tone="warning">{hot.insightsError}</StatusBanner> : null}

          <div className="rwb-wl-subnav" role="group" aria-label="热点研究所分类">
            <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll">
              <button
                type="button"
                className={`rwb-wl-subnav-tab${activeChannel === '全市场' ? ' is-active' : ''}`}
                aria-pressed={activeChannel === '全市场'}
                onClick={() => {
                  setActiveChannel('全市场');
                  setSelectedClusterId(null);
                }}
              >
                全部
                {!hotInitialLoading ? (
                  <span className="rwb-wl-subnav-cnt">{allClusters.length}</span>
                ) : null}
              </button>
              <button
                type="button"
                className={`rwb-wl-subnav-tab${activeChannel === '自选' ? ' is-active' : ''}`}
                aria-pressed={activeChannel === '自选'}
                onClick={() => {
                  setActiveChannel('自选');
                  setSelectedClusterId(null);
                }}
              >
                自选
                {!hotInitialLoading && watchlistClusterCount > 0 ? (
                  <span className="rwb-wl-subnav-cnt">{watchlistClusterCount}</span>
                ) : null}
              </button>

              {hotMacroChannels.length > 0 ? (
                <span className="rwb-news-sector-sep" aria-hidden="true" />
              ) : null}
              {hotMacroChannels.map((sec) => (
                <button
                  key={sec}
                  type="button"
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {sec}
                  <span className="rwb-wl-subnav-cnt">{hotChannelCountMap.get(sec) || 0}</span>
                </button>
              ))}

              {hotIndustryChannels.length > 0 ? (
                <span className="rwb-news-sector-sep" aria-hidden="true" />
              ) : null}
              {hotIndustryChannels.map((sec) => (
                <button
                  key={sec}
                  type="button"
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {sec}
                  <span className="rwb-wl-subnav-cnt">{hotChannelCountMap.get(sec) || 0}</span>
                </button>
              ))}

              {hotOtherCount > 0 ? (
                <button
                  type="button"
                  className={`rwb-wl-subnav-tab${activeChannel === '其他' ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === '其他'}
                  onClick={() => {
                    setActiveChannel('其他');
                    setSelectedClusterId(null);
                  }}
                >
                  其他
                  <span className="rwb-wl-subnav-cnt">{hotOtherCount}</span>
                </button>
              ) : null}

              {hotInitialLoading ? (
                <>
                  <span className="rwb-news-sector-sep" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
                </>
              ) : null}
            </div>
            <div className="rwb-wl-subnav-right">
              <IntelSearchBox
                scope="hot"
                value={clusterQuery}
                ariaLabel="筛选热点主线"
                placeholder="搜索主线 / 产业链 / 标的…"
                onChange={(next) => setClusterQuery(next)}
              />
              <RefreshButton
                iconOnly
                size="md"
                loading={Boolean(hot.insightsLoading || props.loading)}
                data-hot-action="refresh-insights"
                aria-label={hot.insightsLoading ? '正在刷新热点洞察' : '刷新热点洞察'}
                title="刷新热点洞察"
                onClick={() =>
                  props.onHotAction ? props.onHotAction('refresh-insights') : props.onRefresh?.()
                }
              />
              {hot.statusState === 'ready' ? (
                <button type="button" className="rwb-wl-text-toggle" onClick={() => setEngineMode(true)}>
                  本地引擎
                </button>
              ) : null}
            </div>
          </div>

          {!selectedCluster ? (
            <div className="rwb-hot-split-layout">
              <section className="rwb-hot-main" aria-label="热点主线排行">
                {hotInitialLoading ? (
                  <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载全市场热点主线">
                    {[0, 1, 2, 3, 4, 5].map((idx) => (
                      <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                        <div className="rwb-news-skeleton-meta">
                          <span className="rwb-skel rwb-skel-num" />
                          <span className="rwb-skel rwb-skel-badge" />
                          <span className="rwb-skel rwb-skel-badge is-short" />
                        </div>
                        <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                        <div className="rwb-skel rwb-skel-line" />
                        <div className="rwb-skel rwb-skel-line is-short" />
                      </div>
                    ))}
                  </div>
                ) : !filteredClusters.length ? (
                  <div className="d-empty" role="status">
                    <h2>当前频道暂无匹配热点</h2>
                    <p>可切换回「全市场」或清空搜索关键词查看全部主线热点。</p>
                    {activeChannel !== '全市场' || clusterQuery ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setActiveChannel('全市场');
                          setClusterQuery('');
                        }}
                      >
                        查看全市场热点
                      </Button>
                    ) : null}
                  </div>
                ) : (
                  <div className="rwb-hot-cluster-list">
                    {filteredClusters.map((c, idx) => {
                      const ret5 = formatPctChip(c.market?.return5d);
                      const cleanHeadline = stripHotTitlePrefix(c.name, c.title);
                      return (
                        <article
                          key={c.id}
                          className="rwb-hot-cluster-row"
                          onClick={() => {
                            setSelectedClusterId(c.id);
                            setRefKindFilter('全部');
                          }}
                        >
                          <div className="rwb-hot-rank-col">
                            <span className={`rwb-hot-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                              {c.rank}
                            </span>
                            <span className="rwb-hot-heat-tag">{c.heatScore}</span>
                          </div>
                          <div className="rwb-hot-cluster-body">
                            <div className="rwb-hot-cluster-meta">
                              <strong className="rwb-hot-theme-name">{c.name}</strong>
                              {ret5 ? (
                                <span className={`rwb-hot-pct is-${ret5.tone}`}>
                                  5日 {ret5.text}
                                </span>
                              ) : null}
                            </div>
                            <h3 className="rwb-hot-cluster-title">{cleanHeadline}</h3>
                            <p className="rwb-hot-cluster-thesis">{c.thesis}</p>
                            <div className="rwb-hot-cluster-foot">
                              <div
                                className="rwb-news-stock-row"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {c.beneficiaries.slice(0, 4).map((b) => {
                                  const chipPct = formatPctChip(b.pct1d ?? b.pct5d);
                                  return (
                                    <a
                                      key={b.symbol}
                                      className="rwb-hot-stock-chip"
                                      href={buildDiscoveryAssetHref(
                                        b.symbol,
                                        b.market === 'INDEX' ? 'index' : 'stock',
                                        'overview',
                                      )}
                                    >
                                      <span>{b.name}</span>
                                      {chipPct ? (
                                        <b className={`is-${chipPct.tone}`}>{chipPct.text}</b>
                                      ) : null}
                                    </a>
                                  );
                                })}
                              </div>
                              <span className="rwb-hot-open-cta">
                                {c.docCount} 条事件 · {c.divergences.length} 组预期差 ›
                              </span>
                            </div>
                          </div>
                        </article>
                      );
                    })}
                  </div>
                )}
              </section>

              <aside className="rwb-hot-sidebar" aria-label="精选研读与反证催化">
                {hotInitialLoading ? (
                  <>
                    <section className="rwb-news-side-card">
                      <h2 className="rwb-news-side-title">每日精选研读</h2>
                      <div className="rwb-news-skeleton-side" aria-hidden="true">
                        {[0, 1, 2].map((idx) => (
                          <div key={idx} className="rwb-news-skeleton-rank">
                            <span className={`rwb-skel rwb-skel-rank-bar is-w${(idx % 3) + 1}`} />
                          </div>
                        ))}
                      </div>
                    </section>
                    <section className="rwb-news-side-card">
                      <h2 className="rwb-news-side-title">反证与潜在催化</h2>
                      <div className="rwb-news-skeleton-side" aria-hidden="true">
                        {[0, 1, 2, 3].map((idx) => (
                          <div key={idx} className="rwb-news-skeleton-rank">
                            <span className={`rwb-skel rwb-skel-rank-bar is-w${(idx % 3) + 1}`} />
                          </div>
                        ))}
                      </div>
                    </section>
                  </>
                ) : (
                  activeBriefings.map((b) => (
                    <section key={b.id} className="rwb-news-side-card">
                      <div className="rwb-news-side-head">
                        <h2 className="rwb-news-side-title">{b.title}</h2>
                        {b.badge ? <span className="rwb-hot-side-badge">{b.badge}</span> : null}
                      </div>
                      <div className="rwb-hot-side-list">
                        {(b.items || []).slice(0, 6).map((it, idx) => (
                          <div key={it.eventId || idx} className="rwb-hot-side-item">
                            <div className="rwb-hot-side-item-head">
                              {it.kind ? <span className="rwb-hot-side-kind">{it.kind}</span> : null}
                              <strong>{it.title}</strong>
                            </div>
                            {it.reason ? <p>{it.reason}</p> : null}
                          </div>
                        ))}
                      </div>
                    </section>
                  ))
                )}
              </aside>
            </div>
          ) : (
            <div className="rwb-hot-detail-view" data-hot-detail-3col="true">
              <div className="rwb-hot-detail-topbar">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setSelectedClusterId(null)}
                >
                  ← 返回热点列表
                </Button>
                <div className="rwb-hot-detail-actions">
                  <a
                    className="rwb-button"
                    data-variant="secondary"
                    data-size="sm"
                    href={`#/intel/search?kind=research&q=${encodeURIComponent(selectedCluster.name)}`}
                  >
                    查相关研报
                  </a>
                  <a
                    className="rwb-button"
                    data-variant="secondary"
                    data-size="sm"
                    href="#/intel/timeline"
                  >
                    事件日历
                  </a>
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => triggerHotHarness(selectedCluster)}
                  >
                    带入 Harness 深度推演
                  </Button>
                </div>
              </div>

              <div className="rwb-hot-detail-grid">
                <aside className="rwb-hot-switcher" aria-label="今日热点快速切换">
                  <h2 className="rwb-news-side-title">今日热点 ({allClusters.length})</h2>
                  <div className="rwb-hot-switcher-list">
                    {allClusters.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        className={`rwb-hot-switch-item${c.id === selectedCluster.id ? ' active' : ''}`}
                        onClick={() => {
                          setSelectedClusterId(c.id);
                          setRefKindFilter('全部');
                        }}
                      >
                        <span className="rwb-hot-switch-rank">{c.rank}</span>
                        <span className="rwb-hot-switch-name">{c.name}</span>
                        <span className="rwb-hot-switch-heat">{c.heatScore}</span>
                      </button>
                    ))}
                  </div>
                </aside>

                <article className="rwb-hot-detail-main">
                  <header className="rwb-hot-detail-head">
                    <div className="rwb-hot-cluster-meta">
                      <span className="rwb-hot-heat-tag">
                        #{selectedCluster.rank} · 热度 {selectedCluster.heatScore}
                      </span>
                      {selectedCluster.activityLabel ? (
                        <span className="rwb-hot-activity-tag">{selectedCluster.activityLabel}</span>
                      ) : null}
                      <span className="rwb-hot-badge">
                        证据支撑：{selectedCluster.supportLevel || '中'}
                      </span>
                      {selectedCluster.market?.asOf ? (
                        <span className="rwb-hot-sub-hint">
                          行情截至 {selectedCluster.market.asOf}
                        </span>
                      ) : null}
                    </div>
                    <h2>{selectedCluster.title}</h2>
                  </header>

                  <div className="rwb-hot-thesis-box">
                    <strong>核心买方逻辑：</strong>
                    <span>{selectedCluster.thesis}</span>
                    {selectedCluster.recentChange &&
                    selectedCluster.recentChange !== selectedCluster.thesis ? (
                      <p className="rwb-hot-recent-change">
                        <strong>最新边际变化：</strong>
                        {selectedCluster.recentChange}
                      </p>
                    ) : null}
                  </div>

                  {selectedCluster.market &&
                  (selectedCluster.market.return1d !== null ||
                    selectedCluster.market.return5d !== null ||
                    selectedCluster.market.return20d !== null) ? (
                    <div className="rwb-hot-market-strip">
                      <div>
                        <span>1日涨跌</span>
                        <strong>{formatPctChip(selectedCluster.market.return1d)?.text || '—'}</strong>
                      </div>
                      <div>
                        <span>5日涨跌</span>
                        <strong>{formatPctChip(selectedCluster.market.return5d)?.text || '—'}</strong>
                      </div>
                      <div>
                        <span>5日相对沪深300超额</span>
                        <strong>{formatPctChip(selectedCluster.market.excess5d)?.text || '—'}</strong>
                      </div>
                      <div>
                        <span>20日涨跌</span>
                        <strong>{formatPctChip(selectedCluster.market.return20d)?.text || '—'}</strong>
                      </div>
                    </div>
                  ) : null}

                  <section className="rwb-hot-section">
                    <h3>核心受益标的与行情代理</h3>
                    {selectedCluster.beneficiaries.length ? (
                      <div className="rwb-hot-ben-grid">
                        {selectedCluster.beneficiaries.map((b) => {
                          const p1 = formatPctChip(b.pct1d);
                          const p5 = formatPctChip(b.pct5d);
                          return (
                            <div key={b.symbol} className="rwb-hot-ben-card">
                              <div className="rwb-hot-ben-top">
                                <a
                                  href={buildDiscoveryAssetHref(
                                    b.symbol,
                                    b.market === 'INDEX' ? 'index' : 'stock',
                                    'overview',
                                  )}
                                >
                                  <strong>{b.name}</strong>
                                  <span>{b.symbol}</span>
                                </a>
                                <div className="rwb-hot-ben-badges">
                                  {b.isCore ? <span className="rwb-hot-priority-pill">核心</span> : null}
                                  {p1 ? (
                                    <span className={`rwb-hot-pct is-${p1.tone}`}>{p1.text}</span>
                                  ) : p5 ? (
                                    <span className={`rwb-hot-pct is-${p5.tone}`}>5日 {p5.text}</span>
                                  ) : null}
                                </div>
                              </div>
                              <p>{b.logic || b.role || '主线关联标的'}</p>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="d-inline-note">当前主线尚未映射个股，可带入 Harness 补齐受益标的清单。</p>
                    )}
                  </section>

                  {selectedCluster.chainSteps.length ? (
                    <section className="rwb-hot-section">
                      <h3>产业链传导链条</h3>
                      <div className="rwb-hot-chain-flow">
                        {selectedCluster.chainSteps.map((step, idx) => (
                          <div key={idx} className="rwb-hot-chain-step">
                            <span>环节 {idx + 1}</span>
                            <strong>{step}</strong>
                          </div>
                        ))}
                      </div>
                    </section>
                  ) : null}

                  <section className="rwb-hot-section">
                    <h3>市场共识、预期差与反方分歧</h3>
                    {selectedCluster.divergences.length ? (
                      <div className="rwb-hot-table-wrap">
                        <table className="rwb-hot-table">
                          <thead>
                            <tr>
                              <th>立场</th>
                              <th>核心论点与分歧</th>
                              <th>证伪 / 验证口径</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedCluster.divergences.map((d, idx) => (
                              <tr key={idx}>
                                <td>
                                  <span className={`rwb-hot-stance is-${d.kind}`}>
                                    {d.kind === 'support'
                                      ? '支撑'
                                      : d.kind === 'counter'
                                        ? '反证'
                                        : '待验'}
                                  </span>
                                </td>
                                <td>{d.thesis}</td>
                                <td>{d.verify}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="d-inline-note">暂无结构化分歧拆解，可点击右上角带入 Harness 生成预期差分析。</p>
                    )}
                  </section>

                  <section className="rwb-hot-section">
                    <h3>未来验证里程碑</h3>
                    {selectedCluster.milestones.length ? (
                      <div className="rwb-hot-table-wrap">
                        <table className="rwb-hot-table">
                          <thead>
                            <tr>
                              <th>阶段</th>
                              <th>关键事件 / 观测项</th>
                              <th>验证口径</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedCluster.milestones.map((m, idx) => (
                              <tr key={idx}>
                                <td>
                                  <span className="rwb-hot-badge">{m.window}</span>
                                </td>
                                <td>{m.event}</td>
                                <td>{m.check}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="d-inline-note">暂无明确验证节点。</p>
                    )}
                  </section>
                </article>

                <aside className="rwb-hot-detail-right" aria-label="相关资料与热点追溯">
                  <section className="rwb-news-side-card">
                    <div className="rwb-news-side-head">
                      <h2 className="rwb-news-side-title">相关资料</h2>
                      <a
                        className="d-text-button"
                        href={`#/intel/search?kind=research&q=${encodeURIComponent(selectedCluster.name)}`}
                      >
                        查研报 ↗
                      </a>
                    </div>
                    <div className="rwb-hot-ref-tabs">
                      {['全部', '支撑', '反证', '动态'].map((k) => (
                        <button
                          key={k}
                          type="button"
                          className={refKindFilter === k ? 'active' : undefined}
                          onClick={() => setRefKindFilter(k)}
                        >
                          {k}
                        </button>
                      ))}
                    </div>
                    <div className="rwb-hot-ref-list">
                      {selectedCluster.relatedEvents
                        .filter((ev) => refKindFilter === '全部' || ev.kind === refKindFilter)
                        .map((ev) => (
                          <div key={ev.id} className="rwb-hot-ref-item">
                            <div className="rwb-hot-ref-meta">
                              <span className="rwb-hot-badge">{ev.kind}</span>
                              {ev.publishedAt ? <time>{ev.publishedAt}</time> : null}
                            </div>
                            <strong>{ev.title}</strong>
                            {ev.summary ? <p>{ev.summary}</p> : null}
                          </div>
                        ))}
                      {!selectedCluster.relatedEvents.filter(
                        (ev) => refKindFilter === '全部' || ev.kind === refKindFilter,
                      ).length ? (
                        <p className="d-inline-note">该分类下暂无关联事件。</p>
                      ) : null}
                    </div>
                  </section>

                  <section className="rwb-news-side-card">
                    <h2 className="rwb-news-side-title">热点演变追溯</h2>
                    {selectedCluster.relatedEvents.length ? (
                      <ol className="rwb-hot-trace-list">
                        {selectedCluster.relatedEvents.slice(0, 6).map((ev) => (
                          <li key={ev.id} className="rwb-hot-trace-item">
                            <time>{ev.publishedAt || '时间待核实'}</time>
                            <p>{ev.title}</p>
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p className="d-inline-note">暂无演变时间线记录。</p>
                    )}
                  </section>
                </aside>
              </div>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="hot-status">
            <span>{hot.view === 'research' ? '已保存研究与报告' : statusLabel}</span>
            <span className="muted">显示时区：{hot.timezone}</span>
            {hot.modelBlocked ? <span className="muted">模型未就绪，保留待处理资料</span> : null}
            <a className="d-text-button" href="#/settings/hot">
              运行配置
            </a>
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="refresh"
              disabled={Boolean(props.loading)}
              onClick={() => (props.onHotAction ? props.onHotAction('refresh') : props.onRefresh?.())}
            >
              刷新读取
            </Button>
          </div>

          {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
          {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}
          {hot.pendingRequestId ? (
            <StatusBanner
              tone="warning"
              title="操作结果尚不确定"
              actions={
                <Button
                  size="sm"
                  variant="secondary"
                  data-hot-action="retry"
                  disabled={Boolean(props.busy)}
                  onClick={() => props.onHotAction?.('retry')}
                >
                  核对并重试原请求
                </Button>
              }
            >
              请求 {hot.pendingRequestId} 已保留。重试使用完全相同参数。
            </StatusBanner>
          ) : null}

          <nav className="hot-tabs" aria-label="热点视图">
            {HOT_TABS.map((t) => (
              <a
                key={t.id}
                href={`#/intel/hot?view=${t.id}`}
                className={hot.view === t.id ? 'active' : undefined}
                aria-current={hot.view === t.id ? 'page' : undefined}
              >
                {t.label}
              </a>
            ))}
          </nav>

      {hot.view === 'events' ? (
        <div data-hot-reader="true">
          <div className="hot-reader-toolbar">
            <nav className="hot-reader-channels" aria-label="研究频道">
              {[{ channelId: '', name: '全部频道' }, ...hot.channels].map((ch) => (
                <Button
                  key={ch.channelId || 'all'}
                  size="sm"
                  variant={hot.filters.channelId === ch.channelId ? 'primary' : 'ghost'}
                  pressed={(hot.filters.channelId || '') === ch.channelId}
                  data-hot-action="feed-channel"
                  data-channel={ch.channelId}
                  onClick={() =>
                    props.onHotAction?.('feed-channel', { channelId: ch.channelId })
                  }
                >
                  {ch.name}
                </Button>
              ))}
            </nav>
            <nav className="hot-reader-sorts" aria-label="排序方式">
              {(
                [
                  ['recent', '最近观察'],
                  ['importance', '研究重要性'],
                  ['heat', '传播热度'],
                ] as const
              ).map(([sortKey, sortLabel]) => {
                const sortDisabled = !hot.filters.channelId && sortKey !== 'recent';
                return (
                  <Button
                    key={sortKey}
                    size="sm"
                    variant={(hot.filters.sort || 'recent') === sortKey ? 'primary' : 'ghost'}
                    pressed={(hot.filters.sort || 'recent') === sortKey}
                    data-hot-action="feed-sort"
                    data-sort={sortKey}
                    disabled={sortDisabled}
                    onClick={() => props.onHotAction?.('feed-sort', { sort: sortKey })}
                  >
                    {sortLabel}
                  </Button>
                );
              })}
            </nav>
          </div>

          <details className="hot-reader-filter-panel">
            <summary>搜索、机构、资产与时间筛选</summary>
            <form
              className="hot-filters"
              data-hot-form="filters"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('filters', filterDraft);
              }}
            >
              <label>
                频道
                <Select
                  name="channelId"
                  value={filterDraft.channelId}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, channelId: e.currentTarget.value })
                  }
                >
                  <option value="">全部频道</option>
                  {hot.channels.map((ch) => (
                    <option key={ch.channelId} value={ch.channelId}>
                      {ch.name}
                    </option>
                  ))}
                </Select>
              </label>
              <label>
                排序
                <Select
                  name="sort"
                  value={filterDraft.sort}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, sort: e.currentTarget.value })
                  }
                >
                  <option value="recent">最近观察</option>
                  <option value="importance">研究重要性</option>
                  <option value="heat">传播热度</option>
                </Select>
              </label>
              <label>
                开始日期
                <input
                  name="from"
                  type="date"
                  value={filterDraft.from}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, from: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                结束日期
                <input
                  name="to"
                  type="date"
                  value={filterDraft.to}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, to: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                关键词
                <input
                  name="q"
                  value={filterDraft.q}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, q: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                主题
                <input
                  name="topic"
                  value={filterDraft.topic}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, topic: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                机构
                <input
                  name="institution"
                  value={filterDraft.institution}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, institution: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                资产
                <input
                  name="asset"
                  value={filterDraft.asset}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, asset: e.currentTarget.value })
                  }
                />
              </label>
              <Button type="submit" variant="primary" disabled={Boolean(props.loading)}>
                筛选
              </Button>
            </form>
          </details>

          <div className="hot-layout">
            <div>
              {hot.events.length ? (
                hot.events.map((ev: HotEventCardModel) => {
                  const score = ev.channelScores?.[0];
                  return (
                    <article key={ev.canonicalId} className="hot-card">
                      <h2>
                        <button
                          type="button"
                          className="hot-event-title"
                          data-hot-action="detail"
                          data-event={ev.canonicalId}
                          onClick={() =>
                            props.onHotAction?.('detail', { eventId: ev.canonicalId })
                          }
                        >
                          {ev.title}
                        </button>
                      </h2>
                      {ev.summary ? <p>{ev.summary}</p> : null}
                      <dl className="hot-reader-scores">
                        <div>
                          <dt>传播热度</dt>
                          <dd>{score?.heat ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>研究重要性</dt>
                          <dd>{score?.importance ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>信息增量</dt>
                          <dd>{score?.increment ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>相关性</dt>
                          <dd>{score?.relevance ?? '—'}</dd>
                        </div>
                      </dl>
                      <footer className="button-row">
                        <span className="muted small">
                          {ev.materialCount ?? 0} 份报道 · {ev.occurredAt || '时间未知'}
                        </span>
                        <Button
                          size="sm"
                          variant="ghost"
                          data-hot-action="detail"
                          onClick={() =>
                            props.onHotAction?.('detail', { eventId: ev.canonicalId })
                          }
                        >
                          查看来源与进展 →
                        </Button>
                      </footer>
                    </article>
                  );
                })
              ) : (
                <StateView
                  variant={props.loading ? 'loading' : 'empty'}
                  title={props.loading ? '正在读取资料…' : '此范围暂无事件'}
                >
                  <p>
                    {hot.modelBlocked
                      ? '资料可以继续采集，模型条件满足后再处理。'
                      : '配置 Hot 后，真实事件会显示在这里。'}
                  </p>
                </StateView>
              )}
              {hot.hasMore ? (
                <Button
                  variant="secondary"
                  data-hot-action="more"
                  onClick={() => props.onHotAction?.('more')}
                >
                  下一页事件
                </Button>
              ) : null}
            </div>
            {hot.detail ? renderDetailSection(hot.detail) : null}
          </div>
        </div>
      ) : null}

      {hot.view === 'follows' ? (
        <div data-hot-follow="list">
          <div className="hot-source-grid">
            {(hot.follows || []).length ? (
              (hot.follows || []).map((f) => (
                <article key={f.followId} className="hot-card" data-hot-follow={f.followId}>
                  <h2>{f.name}</h2>
                  <p>
                    {f.kind} · {f.target}
                  </p>
                  <p className="small muted">
                    版本 {f.version} · {f.enabled ? '已关注' : '已暂停'}
                  </p>
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="secondary"
                      data-hot-action="open-follow"
                      onClick={() =>
                        props.onHotAction?.('open-follow', { followId: f.followId })
                      }
                    >
                      查看已有事件
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="toggle-follow"
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('toggle-follow', { followId: f.followId })
                      }
                    >
                      {f.enabled ? '暂停关注' : '恢复关注'}
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无关注。</p>
            )}
          </div>
          <form
            data-hot-form="follow"
            onSubmit={(e) => {
              e.preventDefault();
              props.onHotSubmit?.('follow', followForm);
            }}
          >
            <h2>新增关注</h2>
            <label>
              关注类型
              <Select
                name="kind"
                value={followForm.kind}
                onChange={(e) =>
                  setFollowForm({ ...followForm, kind: e.currentTarget.value })
                }
              >
                <option value="channel">频道</option>
                <option value="event">事件</option>
                <option value="keyword">关键词</option>
                <option value="institution">机构</option>
                <option value="asset">资产</option>
              </Select>
            </label>
            <label>
              目标
              <input
                name="target"
                required
                value={followForm.target}
                onChange={(e) =>
                  setFollowForm({ ...followForm, target: e.currentTarget.value })
                }
              />
            </label>
            <label>
              关注名称
              <input
                name="name"
                required
                value={followForm.name}
                onChange={(e) =>
                  setFollowForm({ ...followForm, name: e.currentTarget.value })
                }
              />
            </label>
            <label>
              关注理由
              <textarea
                name="reason"
                required
                rows={2}
                value={followForm.reason}
                onChange={(e) =>
                  setFollowForm({ ...followForm, reason: e.currentTarget.value })
                }
              />
            </label>
            <Button type="submit" variant="primary" disabled={disabled}>
              保存关注
            </Button>
          </form>
        </div>
      ) : null}

      {hot.view === 'briefs' ? (
        <div data-hot-brief="list">
          <div className="hot-source-grid">
            {(hot.briefs || []).length ? (
              (hot.briefs || []).map((b) => (
                <article
                  key={`${b.briefId}-${b.version}`}
                  className="hot-card"
                  data-hot-brief={b.briefId}
                >
                  <h2>
                    {b.channelId} · 简报版本 {b.version}
                  </h2>
                  <p>选材截止 {b.cutoff}</p>
                  <Button
                    variant="secondary"
                    size="sm"
                    data-hot-action="open-brief"
                    onClick={() =>
                      props.onHotAction?.('open-brief', {
                        briefId: b.briefId,
                        version: String(b.version),
                      })
                    }
                  >
                    查看冻结简报
                  </Button>
                </article>
              ))
            ) : (
              <p className="muted">暂无已保存简报。打开事件详情可显式生成。</p>
            )}
          </div>
          {hot.briefHasMore ? (
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="more-briefs"
              disabled={Boolean(props.loading)}
              onClick={() => props.onHotAction?.('more-briefs')}
            >
              更多已保存简报
            </Button>
          ) : null}
        </div>
      ) : null}

      {hot.view === 'research' ? (
        <div data-hot-research="list">
          <div className="hot-source-grid">
            {(hot.researchRows || []).length ? (
              (hot.researchRows || []).map((row) => (
                <article key={row.runId} className="hot-card" data-hot-research={row.runId}>
                  <h2>{row.title}</h2>
                  <p>
                    <strong>{row.runState}</strong> · {row.deliveryState}
                  </p>
                  <div className="button-row">
                    {(row.artifacts || []).map((file) => {
                      const safeUrl = sanitizeHref(file.url);
                      return safeUrl ? (
                        <a
                          key={file.id}
                          className="rwb-button"
                          data-variant="secondary"
                          href={safeUrl}
                          download
                        >
                          下载 {file.name}
                        </a>
                      ) : (
                        <span key={file.id}>{file.name}</span>
                      );
                    })}
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="refresh-run"
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('refresh-run', { runId: row.runId })
                      }
                    >
                      核对运行状态
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无已保存的 Hot 研究。冻结简报后可继续研究。</p>
            )}
          </div>
          {hot.researchHasMore ? (
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="more-research"
              disabled={Boolean(props.loading)}
              onClick={() => props.onHotAction?.('more-research')}
            >
              更多研究记录
            </Button>
          ) : null}
          {hot.researchDraft?.state === 'snapshot_ready' ? (
            <form
              data-hot-form="research-execute"
              data-hot-research="execute"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('research-execute', {
                  runId: hot.researchDraft!.runId,
                  question: researchQuestion,
                });
              }}
            >
              <h3>提交研究问题</h3>
              <label>
                研究问题
                <textarea
                  name="question"
                  required
                  rows={3}
                  value={researchQuestion}
                  onChange={(e) => setResearchQuestion(e.currentTarget.value)}
                />
              </label>
              <Button type="submit" variant="primary" disabled={disabled}>
                开始研究（使用现有额度）
              </Button>
            </form>
          ) : null}
        </div>
      ) : null}

      {hot.view === 'sources' ? (
        <div className="hot-source-grid">
          {(hot.sources || []).map((src) => {
            const catalogAllowed = src.catalogActivationAllowed !== false;
            const draft = sourceDrafts[src.id] || {
              enabled: src.enabled ? 'true' : 'false',
              frequencySeconds: String(src.frequencySeconds ?? 0),
              useCatalog: false,
              reason: '',
            };
            return (
              <article key={src.id} className="hot-card">
                <h2>{src.name || src.id}</h2>
                <p>
                  {src.enabled ? '启用' : '暂停'} · {src.coverage || '状态未核验'}
                </p>
                <Button
                  size="sm"
                  variant="secondary"
                  data-hot-action="source-toggle"
                  disabled={disabled}
                  onClick={() =>
                    props.onHotAction?.('source-toggle', { sourceId: src.id })
                  }
                >
                  {src.enabled ? '暂停来源' : '启用来源'}
                </Button>
                <form
                  data-hot-form="source"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const allowCatalog = catalogAllowed && draft.useCatalog;
                    props.onHotSubmit?.('source', {
                      sourceId: src.id,
                      enabled: draft.enabled,
                      frequencySeconds: draft.frequencySeconds,
                      useCatalog: allowCatalog ? 'true' : 'false',
                      reason: draft.reason,
                    });
                  }}
                >
                  <input type="hidden" name="sourceId" value={src.id} />
                  <label>
                    来源开关
                    <Select
                      name="enabled"
                      value={draft.enabled}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, enabled: e.currentTarget.value },
                        })
                      }
                    >
                      <option value="true">启用</option>
                      <option value="false">暂停</option>
                    </Select>
                  </label>
                  <label>
                    采集间隔（秒，0 使用默认值）
                    <input
                      name="frequencySeconds"
                      type="number"
                      min="0"
                      max="86400"
                      step="1"
                      required
                      value={draft.frequencySeconds}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, frequencySeconds: e.currentTarget.value },
                        })
                      }
                    />
                  </label>
                  <label className="small">
                    <input
                      type="checkbox"
                      name="useCatalog"
                      disabled={!catalogAllowed}
                      checked={Boolean(catalogAllowed && draft.useCatalog)}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, useCatalog: e.currentTarget.checked },
                        })
                      }
                    />{' '}
                    按目录授权启用采集
                  </label>
                  <label>
                    目录激活理由
                    <textarea
                      name="reason"
                      rows={2}
                      maxLength={1000}
                      required={Boolean(catalogAllowed && draft.useCatalog)}
                      value={draft.reason}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, reason: e.currentTarget.value },
                        })
                      }
                    />
                  </label>
                  <Button type="submit" size="sm" variant="primary" disabled={disabled}>
                    保存来源配置
                  </Button>
                </form>
              </article>
            );
          })}
        </div>
      ) : null}

      {hot.view === 'channels' ? (
        <div>
          <div className="hot-source-grid">
            {hot.channels.map((ch) => (
              <article key={ch.channelId} className="hot-card">
                <h2>{ch.name}</h2>
                <p>
                  版本 {ch.version} · {ch.channelId}
                </p>
                <p>{ch.topics.join('、')}</p>
                <Button
                  size="sm"
                  variant="secondary"
                  data-hot-action="edit-channel"
                  disabled={disabled}
                  onClick={() =>
                    props.onHotAction?.('edit-channel', { channelId: ch.channelId })
                  }
                >
                  编辑频道
                </Button>
              </article>
            ))}
          </div>
          <form
            data-hot-form="channel"
            onSubmit={(e) => {
              e.preventDefault();
              props.onHotSubmit?.('channel', channelForm);
            }}
          >
            <h2>{hot.editChannel ? '修改频道' : '新增频道'}</h2>
            <label>
              频道 ID
              <input
                name="channelId"
                required
                value={channelForm.channelId}
                readOnly={Boolean(hot.editChannel)}
                onChange={(e) =>
                  setChannelForm({ ...channelForm, channelId: e.currentTarget.value })
                }
              />
            </label>
            <label>
              版本化配置
              <textarea
                name="config"
                rows={8}
                value={channelForm.config}
                onChange={(e) =>
                  setChannelForm({ ...channelForm, config: e.currentTarget.value })
                }
              />
            </label>
            <Button type="submit" variant="primary" disabled={disabled}>
              保存频道
            </Button>
          </form>
        </div>
      ) : null}

      {hot.view === 'plans' ? (
        <div className="hot-plans-section">
          <div className="hot-source-grid">
            {(hot.plans || []).length ? (
              (hot.plans || []).map((plan) => (
                <article key={plan.planId} className="hot-card">
                  <h2>{plan.name}</h2>
                  <p>
                    {plan.enabled ? '已启用' : '已停用'} · 版本 {plan.version}
                  </p>
                  {plan.scheduleLabel ? <p>{plan.scheduleLabel}</p> : null}
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="secondary"
                      data-hot-action="toggle-plan"
                      data-plan={plan.planId}
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('toggle-plan', { planId: plan.planId })
                      }
                    >
                      {plan.enabled ? '停用计划' : '启用计划'}
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      data-hot-action="edit-plan"
                      data-plan={plan.planId}
                      disabled={disabled}
                      onClick={() => {
                        setPlanForm({
                          name: plan.name,
                          channelId:
                            plan.channelId ||
                            hot.filters.channelId ||
                            hot.channels[0]?.channelId ||
                            '',
                          firstRunAt: toLocalDatetimeInput(plan.firstRunAt),
                          intervalSeconds: String(plan.intervalSeconds ?? 86400),
                          windowSeconds: String(plan.windowSeconds ?? 86400),
                          maxEvents: String(plan.maxEvents ?? 10),
                          timezone: plan.timezone || hot.timezone || 'Asia/Shanghai',
                          sort: plan.sort || 'importance',
                          enabled: Boolean(plan.enabled),
                          reason: '',
                        });
                        props.onHotAction?.('edit-plan', { planId: plan.planId });
                      }}
                    >
                      编辑计划
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="plan-runs"
                      data-plan={plan.planId}
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('plan-runs', { planId: plan.planId })
                      }
                    >
                      查看周期运行
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无周期简报。</p>
            )}
          </div>
          <form
            data-hot-form="brief-plan"
            onSubmit={(e) => {
              e.preventDefault();
              props.onHotSubmit?.('brief-plan', {
                ...planForm,
                enabled: planForm.enabled ? 'true' : 'false',
              });
            }}
          >
            <h2>{hot.editPlan ? '编辑周期简报' : '新建周期简报'}</h2>
            <label>
              名称
              <input
                name="name"
                required
                maxLength={120}
                value={planForm.name}
                onChange={(e) => setPlanForm({ ...planForm, name: e.currentTarget.value })}
              />
            </label>
            <label>
              频道
              <Select
                name="channelId"
                required
                value={planForm.channelId}
                onChange={(e) =>
                  setPlanForm({ ...planForm, channelId: e.currentTarget.value })
                }
              >
                {hot.channels.map((ch) => (
                  <option key={ch.channelId} value={ch.channelId}>
                    {ch.name}
                  </option>
                ))}
              </Select>
            </label>
            <label>
              首次触发时间
              <input
                name="firstRunAt"
                type="datetime-local"
                step="1"
                required
                value={planForm.firstRunAt}
                onChange={(e) =>
                  setPlanForm({ ...planForm, firstRunAt: e.currentTarget.value })
                }
              />
            </label>
            <label>
              执行间隔（秒）
              <input
                name="intervalSeconds"
                type="number"
                min="60"
                max="604800"
                required
                value={planForm.intervalSeconds}
                onChange={(e) =>
                  setPlanForm({ ...planForm, intervalSeconds: e.currentTarget.value })
                }
              />
            </label>
            <label>
              选材窗口（秒）
              <input
                name="windowSeconds"
                type="number"
                min="60"
                max="31622400"
                required
                value={planForm.windowSeconds}
                onChange={(e) =>
                  setPlanForm({ ...planForm, windowSeconds: e.currentTarget.value })
                }
              />
            </label>
            <label>
              事件上限
              <input
                name="maxEvents"
                type="number"
                min="1"
                max="20"
                required
                value={planForm.maxEvents}
                onChange={(e) =>
                  setPlanForm({ ...planForm, maxEvents: e.currentTarget.value })
                }
              />
            </label>
            <label>
              显示时区
              <input
                name="timezone"
                required
                maxLength={80}
                value={planForm.timezone}
                onChange={(e) =>
                  setPlanForm({ ...planForm, timezone: e.currentTarget.value })
                }
              />
            </label>
            <label>
              选材排序
              <Select
                name="sort"
                value={planForm.sort}
                onChange={(e) => setPlanForm({ ...planForm, sort: e.currentTarget.value })}
              >
                <option value="importance">研究重要性</option>
                <option value="heat">传播热度</option>
                <option value="recent">最近观察记录</option>
              </Select>
            </label>
            <label>
              修改理由
              <textarea
                name="reason"
                rows={2}
                required
                maxLength={1000}
                value={planForm.reason}
                onChange={(e) => setPlanForm({ ...planForm, reason: e.currentTarget.value })}
              />
            </label>
            <div className="button-row">
              <Button type="submit" variant="primary" disabled={disabled}>
                {hot.editPlan ? '保存计划' : '保存为停用计划'}
              </Button>
              <Button
                type="button"
                variant="ghost"
                data-hot-action="new-plan"
                disabled={disabled}
                onClick={() => {
                  setPlanForm({
                    name: '频道周期简报',
                    channelId: hot.filters.channelId || hot.channels[0]?.channelId || '',
                    firstRunAt: '',
                    intervalSeconds: '86400',
                    windowSeconds: '86400',
                    maxEvents: '10',
                    timezone: hot.timezone || 'Asia/Shanghai',
                    sort: 'importance',
                    enabled: false,
                    reason: '',
                  });
                  props.onHotAction?.('new-plan');
                }}
              >
                新建另一计划
              </Button>
            </div>
          </form>
          {hot.selectedPlanId ? (
            <section className="hot-plan-runs">
              <h3>周期运行 · {hot.selectedPlanId}</h3>
              {(hot.planRuns || []).length ? (
                <div className="hot-source-grid">
                  {(hot.planRuns || []).map((run) => (
                    <article key={run.runId} className="hot-card">
                      <h4>{run.status}</h4>
                      <p className="small muted">
                        运行 {run.runId}
                        {run.createdAt ? ` · ${run.createdAt}` : ''}
                      </p>
                      {run.summary ? <p className="small">{run.summary}</p> : null}
                    </article>
                  ))}
                </div>
              ) : (
                <p className="muted small">暂无保存的运行；读取页面不会触发计划。</p>
              )}
            </section>
          ) : null}
        </div>
      ) : null}

      {hot.brief ? (
        <aside className="hot-detail" data-hot-brief={hot.brief.briefId}>
          <header>
            <h2>冻结简报 · 版本 {hot.brief.version}</h2>
            <Button
              size="sm"
              variant="ghost"
              data-hot-action="close-brief"
              onClick={() => props.onHotAction?.('close-brief')}
            >
              关闭简报
            </Button>
          </header>
          <p>
            截止 {hot.brief.cutoff} · 频道 {hot.brief.channelId}
          </p>
          <div className="button-row">
            {sanitizeHref(hot.brief.markdownUrl) ? (
              <a
                className="rwb-button"
                data-variant="secondary"
                href={sanitizeHref(hot.brief.markdownUrl)}
                download
              >
                下载 Markdown
              </a>
            ) : null}
            {sanitizeHref(hot.brief.docxUrl) ? (
              <a
                className="rwb-button"
                data-variant="secondary"
                href={sanitizeHref(hot.brief.docxUrl)}
                download
              >
                下载 DOCX
              </a>
            ) : null}
          </div>
          {briefMaterials.length ? (
            <form
              data-hot-form="research-prepare"
              data-hot-research="prepare"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('research-prepare', {
                  materialIds: selectedBriefMaterials,
                  targetMode: researchMode,
                });
              }}
            >
              <h3>继续研究</h3>
              {briefMaterials.map((item) => (
                <label key={item.materialId}>
                  <input
                    type="checkbox"
                    name="materialIds"
                    data-hot-material={item.materialId}
                    checked={selectedBriefMaterials.includes(item.materialId)}
                    onChange={(e) => {
                      const checked = e.currentTarget.checked;
                      setSelectedBriefMaterials((prev) =>
                        checked
                          ? [...new Set([...prev, item.materialId])]
                          : prev.filter((id) => id !== item.materialId),
                      );
                    }}
                  />{' '}
                  {item.title} · 版本 {item.revision}
                </label>
              ))}
              <label>
                研究模式
                <Select
                  name="targetMode"
                  value={researchMode}
                  onChange={(e) =>
                    setResearchMode(e.currentTarget.value === 'claw' ? 'claw' : 'fingpt')
                  }
                >
                  <option value="fingpt">FinGPT</option>
                  <option value="claw">Claw</option>
                </Select>
              </label>
              <Button type="submit" variant="primary" disabled={disabled}>
                冻结所选资料并准备研究
              </Button>
            </form>
          ) : null}
        </aside>
      ) : null}
        </>
      )}
    </section>
  );
}

function DossierWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const dossiers = props.dossiers;
  const [formState, setFormState] = useState<Record<string, string>>(
    dossiers?.formValues || {},
  );
  const [handoffMethod, setHandoffMethod] = useState(
    dossiers?.handoffAction || 'update_view',
  );

  useEffect(() => {
    setFormState(dossiers?.formValues || {});
  }, [dossiers?.activeForm, dossiers?.selectedId]);

  if (!dossiers) return null;

  const detail: DossierDetailModel | null | undefined = dossiers.detail;
  const busy = Boolean(props.busy || detail?.archived);

  const jumpToSection = (secId: string) => {
    props.onDossierAction?.('section', { section: secId });
    const el = document.getElementById(`dossier-${secId}`);
    el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const renderForm = () => {
    const formName = dossiers.activeForm;
    if (!formName) return null;
    if (dossiers.review?.name === formName) {
      return (
        <section className="dossier-editor" aria-label="归档预览">
          <h3>归档预览</h3>
          <p>
            归入档案：{detail?.title} · 当前预览版本 {dossiers.review.revision ?? '—'}
          </p>
          <p>来源会话：{dossiers.review.values.source_session_id}</p>
          <p>
            类型／引用：{dossiers.review.values.type} ·{' '}
            {dossiers.review.values.reference_id || '由 Host 解析'}
          </p>
          <div className="button-row">
            <Button
              variant="primary"
              size="sm"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('confirm-import')}
            >
              确认写入新版本
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('edit-import')}
            >
              返回编辑
            </Button>
          </div>
        </section>
      );
    }

    return (
      <form
        className="dossier-editor"
        data-dossier-form={formName}
        onSubmit={(e) => {
          e.preventDefault();
          props.onDossierSubmit?.(formName, formState);
        }}
      >
        <h3>
          {formName === 'create'
            ? '新建长期研究档案'
            : formName === 'record'
              ? '新增或修订研究记录'
              : formName === 'evidence'
                ? '从原会话归入证据'
                : '关联已有研究成果'}
        </h3>
        <div className="dossier-form-grid">
          {formName === 'create' ? (
            <>
              <label>
                档案名称
                <input
                  name="title"
                  required
                  value={formState.title || ''}
                  onChange={(e) => setFormState({ ...formState, title: e.currentTarget.value })}
                />
              </label>
              <label>
                研究对象
                <Select
                  name="kind"
                  value={formState.kind || 'company'}
                  onChange={(e) => setFormState({ ...formState, kind: e.currentTarget.value })}
                >
                  <option value="company">公司</option>
                  <option value="industry">行业</option>
                  <option value="theme">主题</option>
                </Select>
              </label>
              <label>
                规范身份／分类代码
                <input
                  name="key"
                  required
                  value={formState.key || ''}
                  onChange={(e) => setFormState({ ...formState, key: e.currentTarget.value })}
                />
              </label>
              <label>
                对象名称
                <input
                  name="label"
                  required
                  value={formState.label || ''}
                  onChange={(e) => setFormState({ ...formState, label: e.currentTarget.value })}
                />
              </label>
            </>
          ) : null}
          {formName === 'record' ? (
            <>
              <label>
                记录类型
                <Select
                  name="kind"
                  value={formState.kind || 'opinion'}
                  onChange={(e) => setFormState({ ...formState, kind: e.currentTarget.value })}
                >
                  <option value="opinion">观点</option>
                  <option value="catalyst">催化剂</option>
                  <option value="risk">风险</option>
                  <option value="note">研究笔记</option>
                </Select>
              </label>
              <label>
                验证状态
                <Select
                  name="state"
                  value={formState.state || 'open'}
                  onChange={(e) => setFormState({ ...formState, state: e.currentTarget.value })}
                >
                  {Object.entries(DOSSIER_STATE_LABELS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </Select>
              </label>
              <label>
                标题
                <input
                  name="title"
                  required
                  value={formState.title || ''}
                  onChange={(e) => setFormState({ ...formState, title: e.currentTarget.value })}
                />
              </label>
              <label className="dossier-wide">
                判断与待验证假设
                <textarea
                  name="body"
                  rows={3}
                  required
                  value={formState.body || ''}
                  onChange={(e) => setFormState({ ...formState, body: e.currentTarget.value })}
                />
              </label>
              <label className="dossier-wide">
                本次记录／修订原因
                <textarea
                  name="reason"
                  rows={2}
                  required
                  value={formState.reason || ''}
                  onChange={(e) => setFormState({ ...formState, reason: e.currentTarget.value })}
                />
              </label>
            </>
          ) : null}
          {formName === 'evidence' || formName === 'link' ? (
            <>
              <label>
                来源会话 ID
                <input
                  name="source_session_id"
                  required
                  value={formState.source_session_id || ''}
                  onChange={(e) =>
                    setFormState({ ...formState, source_session_id: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                材料类型
                <Select
                  name="type"
                  value={formState.type || (formName === 'evidence' ? 'dataset' : 'report')}
                  onChange={(e) => setFormState({ ...formState, type: e.currentTarget.value })}
                >
                  {formName === 'evidence' ? (
                    <>
                      <option value="dataset">数据快照</option>
                      <option value="file">文件</option>
                      <option value="source">网页来源</option>
                    </>
                  ) : (
                    <>
                      <option value="report">报告</option>
                      <option value="file">计算底稿／附件</option>
                      <option value="session">研究会话</option>
                    </>
                  )}
                </Select>
              </label>
              <label className="dossier-wide">
                来源 ID／会话内文件路径
                <input
                  name="reference_id"
                  value={formState.reference_id || ''}
                  onChange={(e) =>
                    setFormState({ ...formState, reference_id: e.currentTarget.value })
                  }
                />
              </label>
            </>
          ) : null}
        </div>
        <div className="button-row">
          <Button type="submit" variant="primary" size="sm" disabled={Boolean(props.busy)}>
            {props.busy
              ? '保存中…'
              : formName === 'evidence' || formName === 'link'
                ? '预览归档'
                : '保存新版本'}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => props.onDossierAction?.('form', { form: formName })}
          >
            收起（保留输入）
          </Button>
        </div>
      </form>
    );
  };

  return (
    <div
      className="dossier-workspace"
      data-dossier-workspace="true"
      aria-busy={Boolean(props.loading || props.busy)}
    >
      <IntelNavStrip tabs={props.navTabs} />

      <div className="dossier-status" aria-live="polite">
        {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
        {props.message ? <StatusBanner tone="success">{props.message}</StatusBanner> : null}
      </div>

      <div className="button-row">
        <Button
          variant="secondary"
          size="sm"
          data-dossier-refresh=""
          data-dossier-action="refresh"
          disabled={Boolean(props.loading || props.busy)}
          onClick={() =>
            props.onDossierAction ? props.onDossierAction('refresh') : props.onRefresh?.()
          }
        >
          刷新档案与状态
        </Button>
      </div>

      {dossiers.forbidden ? (
        <StateView
          variant="error"
          title="没有权限读取这部分档案"
        >
          <p>请重新登录或核对来源授权。</p>
        </StateView>
      ) : dossiers.mode === 'signals' ? (
        <>
          <div className="rwb-sticky-page-head">
            <header className="page-header">
              <div>
                <span className="eyebrow">RESEARCH INTELLIGENCE</span>
                <h1>机会与风险</h1>
                <p className="muted">关注对象的证据变化与待验证信号；扫描不会自动改写观点。</p>
              </div>
            </header>
          </div>
          <div className="dossier-signal-filters">
            <label>
              关键词
              <input
                id="dossier-signal-query"
                type="search"
                data-dossier-filter="query"
                value={dossiers.query}
                onChange={(e) => props.onDossierFilterChange?.('query', e.currentTarget.value)}
              />
            </label>
            <label>
              信号类型
              <Select
                id="dossier-signal-kind"
                data-dossier-filter="signalKind"
                value={dossiers.signalKind}
                onChange={(e) =>
                  props.onDossierFilterChange?.('signalKind', e.currentTarget.value)
                }
              >
                <option value="all">全部</option>
                <option value="review">待研究</option>
                <option value="signal">研究线索</option>
                <option value="opportunity">机会</option>
                <option value="risk">风险</option>
                <option value="catalyst">催化剂</option>
              </Select>
            </label>
            <a className="rwb-button" data-variant="secondary" href="#/assets?view=dossiers">
              管理研究档案与手动扫描
            </a>
          </div>
          {dossiers.coverageLabel ? (
            <p className="dossier-body">数据覆盖：{dossiers.coverageLabel}</p>
          ) : (
            <StatusBanner tone="warning">
              当前未提供完整数据覆盖，不能把没有信号解释为没有机会或风险。
            </StatusBanner>
          )}
          {dossiers.missingLabels?.length ? (
            <StatusBanner tone="warning">
              信号覆盖缺口：{dossiers.missingLabels.join('、')}
            </StatusBanner>
          ) : null}
          {(dossiers.signals || []).length ? (
            (dossiers.signals || []).map((sig) => {
              const targetHref = `#/assets?view=dossiers&dossier=${encodeURIComponent(sig.dossierId)}`;
              return (
                <article key={sig.id} className="dossier-record">
                  <header>
                    <h2>{sig.title}</h2>
                    <div className="button-row">
                      <Badge>{sig.kind}</Badge>
                      <Badge tone={sig.state === 'supported' ? 'success' : 'neutral'}>
                        {DOSSIER_STATE_LABELS[sig.state] || sig.state}
                      </Badge>
                    </div>
                  </header>
                  {sig.body ? <p className="dossier-body">{sig.body}</p> : null}
                  <p className="small muted">
                    时点：{sig.asOf || '未知'} · 来源：{sig.source || '待核验'}
                  </p>
                  <a
                    className="rwb-button"
                    data-variant="secondary"
                    href={targetHref}
                    data-dossier-select={sig.dossierId}
                    onClick={(e) => {
                      if (props.onDossierAction) {
                        e.preventDefault();
                        props.onDossierAction('select', { dossierId: sig.dossierId });
                      }
                    }}
                  >
                    查看证据与原观点
                  </a>
                </article>
              );
            })
          ) : (
            <p className="dossier-empty">
              {props.loading ? '正在读取信号…' : '当前筛选下没有已记录信号。'}
            </p>
          )}
        </>
      ) : (
        <div className="dossier-layout">
          <aside className="dossier-list" aria-label="长期研究档案">
            <h2>研究档案</h2>
            <Button
              variant="secondary"
              size="sm"
              data-dossier-create=""
              data-dossier-action="form"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('form', { form: 'create' })}
            >
              新建档案
            </Button>
            <label className="dossier-archived">
              <input
                type="checkbox"
                data-dossier-filter="includeArchived"
                checked={dossiers.includeArchived}
                onChange={(e) =>
                  props.onDossierFilterChange?.('includeArchived', e.currentTarget.checked)
                }
              />
              包含已归档
            </label>
            {dossiers.items.length ? (
              dossiers.items.map((item) => {
                const href = `#/assets?view=dossiers&dossier=${encodeURIComponent(item.id)}`;
                const active = item.id === dossiers.selectedId;
                return (
                  <a
                    key={item.id}
                    href={href}
                    className={`dossier-list-item ${active ? 'active' : ''}`}
                    aria-current={active ? 'page' : undefined}
                    data-dossier-select={item.id}
                    onClick={(e) => {
                      if (props.onDossierAction) {
                        e.preventDefault();
                        props.onDossierAction('select', { dossierId: item.id });
                      }
                    }}
                  >
                    <strong>{item.title}</strong>
                    <span>
                      {item.subject?.label || ''} · v{item.revision || 1}
                      {item.archived ? ' · 已归档' : ''}
                    </span>
                  </a>
                );
              })
            ) : (
              <p className="dossier-empty">尚无研究档案，先创建研究对象。</p>
            )}
            {dossiers.nextCursor ? (
              <Button
                size="sm"
                variant="secondary"
                data-dossier-action="more"
                disabled={Boolean(props.loading)}
                onClick={() => props.onDossierAction?.('more')}
              >
                加载更多档案
              </Button>
            ) : null}
          </aside>

          <div className="dossier-detail" role="region" aria-label="档案详情">
            {dossiers.activeForm === 'create' ? renderForm() : null}
            {!detail && dossiers.activeForm !== 'create' ? (
              <p className="dossier-empty">
                {dossiers.detailLoading
                  ? '正在读取档案与历史版本…'
                  : '选择一份档案，查看跨会话积累的判断与证据。'}
              </p>
            ) : null}
            {detail ? (
              <>
                <header className="dossier-detail-heading">
                  <div>
                    <span className="eyebrow">
                      {detail.subject?.label || ''} · {detail.subject?.key || ''}
                    </span>
                    <h1>{detail.title}</h1>
                    <p className="muted small">
                      档案版本 {detail.revision} · {detail.updatedAt || '更新时间未知'}
                      {detail.archived ? ' · 已归档' : ''}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={Boolean(props.busy)}
                    onClick={() => props.onDossierAction?.('archive')}
                  >
                    {detail.archived ? '恢复档案' : '归档'}
                  </Button>
                </header>

                <div className="button-row">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'record' })}
                  >
                    新增研究记录
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'evidence' })}
                  >
                    归入证据
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'link' })}
                  >
                    关联成果
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('scan')}
                  >
                    手动扫描
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={
                      busy ||
                      (detail.tracking?.eligible !== true && detail.tracking?.enabled !== true)
                    }
                    onClick={() => props.onDossierAction?.('tracking')}
                  >
                    {detail.tracking?.enabled === true ? '关闭持续跟踪' : '开启持续跟踪'}
                  </Button>
                </div>

                {dossiers.scanCoverageLabel ? (
                  <p className="small muted">扫描覆盖：{dossiers.scanCoverageLabel}</p>
                ) : null}
                {dossiers.scanMissingLabels?.length ? (
                  <StatusBanner tone="warning">
                    扫描覆盖缺口：{dossiers.scanMissingLabels.join('、')}
                  </StatusBanner>
                ) : null}

                {dossiers.activeForm !== 'create' ? renderForm() : null}

                <nav className="dossier-anchor-nav" aria-label="档案内容">
                  {[
                    ['current', '当前判断'],
                    ['timeline', '观点时间线'],
                    ['evidence', '证据'],
                    ['risks', '催化剂与风险'],
                    ['results', '研究成果'],
                  ].map(([secId, label]) => (
                    <Button
                      key={secId}
                      size="sm"
                      variant="ghost"
                      data-dossier-tab={secId}
                      onClick={() => jumpToSection(secId)}
                    >
                      {label}
                    </Button>
                  ))}
                </nav>

                <section className="dossier-section" id="dossier-current">
                  <h2>当前判断</h2>
                  {detail.records
                    .filter((r) => ['opinion', 'note'].includes(r.kind))
                    .map((rec) => (
                      <article key={rec.id} className="dossier-record">
                        <header>
                          <h3>{rec.title}</h3>
                          <Badge>{DOSSIER_STATE_LABELS[rec.state] || rec.state}</Badge>
                        </header>
                        <p className="dossier-body">{rec.body}</p>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={busy}
                          onClick={() =>
                            props.onDossierAction?.('revise', { recordId: rec.id })
                          }
                        >
                          修订记录
                        </Button>
                      </article>
                    ))}
                </section>

                <section className="dossier-section" id="dossier-timeline">
                  <h2>观点时间线</h2>
                  {(dossiers.timeline || []).map((t, idx) => (
                    <article key={idx} className="dossier-timeline-item">
                      <p className="muted small">
                        {t.createdAt || ''} · 版本 {t.revision ?? ''}
                      </p>
                      <strong>{t.title}</strong>
                      {t.body || t.reason ? <p className="dossier-body">{t.body || t.reason}</p> : null}
                    </article>
                  ))}
                  {dossiers.timelineCursor ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      data-dossier-action="timeline-more"
                      disabled={Boolean(props.loading)}
                      onClick={() => props.onDossierAction?.('timeline-more')}
                    >
                      加载更早版本
                    </Button>
                  ) : null}
                </section>

                <section className="dossier-section" id="dossier-evidence">
                  <h2>证据</h2>
                  {detail.evidence.map((ev) => (
                    <article key={ev.id} className="dossier-evidence">
                      <strong>{ev.title}</strong>
                      <p className="small">
                        来源：{ev.source || '待核验'} · 公开时间：{ev.publishedAt || '未知'}
                      </p>
                      {ev.sha256 ? <p className="small mono">{ev.sha256}</p> : null}
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={Boolean(props.busy)}
                        onClick={() =>
                          props.onDossierAction?.('evidence', { evidenceId: ev.id })
                        }
                      >
                        重新鉴权并读取
                      </Button>
                    </article>
                  ))}
                </section>

                <section className="dossier-section" id="dossier-risks">
                  <h2>催化剂与风险</h2>
                  {detail.records
                    .filter((r) => ['catalyst', 'risk', 'signal'].includes(r.kind))
                    .map((rec) => (
                      <article key={rec.id} className="dossier-record">
                        <header>
                          <h3>{rec.title}</h3>
                          <Badge>{DOSSIER_KIND_LABELS[rec.kind] || rec.kind}</Badge>
                        </header>
                        <p className="dossier-body">{rec.body}</p>
                        <Button
                          size="sm"
                          variant="ghost"
                          data-dossier-action="revise"
                          disabled={busy}
                          onClick={() =>
                            props.onDossierAction?.('revise', { recordId: rec.id })
                          }
                        >
                          {rec.kind === 'signal' ? '核验／处置信号' : '修订记录'}
                        </Button>
                      </article>
                    ))}
                </section>

                <section className="dossier-section" id="dossier-results">
                  <h2>研究成果</h2>
                  {detail.links.map((lk) => {
                    const sessionHref = sanitizeHref(lk.sessionHref);
                    return (
                      <article key={lk.id} className="dossier-result">
                        <strong>{lk.title}</strong>
                        <p className="small">
                          {lk.type || ''} · 质量状态：{lk.quality || '未核验'}
                        </p>
                        <div className="button-row">
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={lk.state !== 'available' || Boolean(props.busy)}
                            onClick={() =>
                              props.onDossierAction?.('link-preview', { linkId: lk.id })
                            }
                          >
                            受控原件预览
                          </Button>
                          {lk.state === 'available' && sessionHref ? (
                            <a className="rwb-button" data-variant="ghost" href={sessionHref}>
                              查看来源会话
                            </a>
                          ) : null}
                        </div>
                      </article>
                    );
                  })}
                </section>

                <section className="dossier-section">
                  <h2>继续研究</h2>
                  <label>
                    研究方法
                    <Select
                      name="action"
                      value={handoffMethod}
                      onChange={(e) => {
                        setHandoffMethod(e.currentTarget.value);
                        props.onDossierFilterChange?.('handoffAction', e.currentTarget.value);
                      }}
                    >
                      {DOSSIER_METHOD_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="primary"
                      data-dossier-handoff="harness"
                      disabled={busy}
                      onClick={() =>
                        props.onDossierAction?.('handoff', {
                          mode: 'fingpt',
                          action: handoffMethod,
                        })
                      }
                    >
                      带入 Harness Agent
                    </Button>
                  </div>
                </section>
              </>
            ) : null}
          </div>
        </div>
      )}

      {dossiers.preview || dossiers.previewError ? (
        <aside className="dossier-preview" aria-label="证据读取结果">
          <div className="section-heading">
            <h2>原始证据预览</h2>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => props.onDossierAction?.('close-preview')}
            >
              关闭证据
            </Button>
          </div>
          {dossiers.previewError ? (
            <StatusBanner tone="danger">{dossiers.previewError}</StatusBanner>
          ) : dossiers.preview?.content ? (
            <pre>{dossiers.preview.content}</pre>
          ) : (
            <p className="muted">当前材料无可展示文本正文。</p>
          )}
        </aside>
      ) : null}
    </div>
  );
}

interface ResearchDocItem {
  id: string;
  doc_type: string;
  tab_key: 'report' | 'announcement' | 'transcript' | 'local';
  title: string;
  source: string;
  stock_code: string;
  stock_name: string;
  published_at: string | null;
  pages: number | null;
  is_deep: boolean;
  is_watchlist: boolean;
  status_label: string;
  summary: string;
  body_preview?: string;
  url: string | null;
  detail_kind: string;
  detail_id: string;
}

interface ResearchDocDetail {
  status: string;
  title?: string;
  body: string;
  sections: Array<{ title: string; text: string }>;
  pdf_url?: string | null;
  note?: string;
}

interface ResearchDocsPayload {
  items: ResearchDocItem[];
  featured: ResearchDocItem[];
  counts: {
    all: number;
    watchlist: number;
    report: number;
    announcement: number;
    transcript: number;
    local: number;
  };
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  knowledge_status: { configured: boolean; enabled: boolean };
  watchlist_assets: Array<{ asset: string; name: string }>;
  retrieved_at?: string;
}

function formatDocDate(iso: string | null | undefined): string {
  if (!iso) return '时间待补';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso.slice(0, 10);
  const d = new Date(parsed);
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${d.getFullYear()}-${mm}-${dd} ${hh}:${mi}`;
}

function isTickerLike(raw: string): boolean {
  const s = raw.trim().toUpperCase();
  return /^(\d{6}(\.(SH|SZ|BJ))?|[A-Z]{1,6}\.US)$/.test(s);
}

function buildResearchDocHarnessPrompt(
  doc: ResearchDocItem,
  detail: ResearchDocDetail | null,
  mode: 'extract' | 'deep',
): string {
  const excerpt = (
    detail?.body ||
    detail?.sections?.map((s) => `${s.title}：${s.text}`).join('\n') ||
    doc.body_preview ||
    doc.summary
  ).slice(0, 2600);
  const header = [
    `请基于以下【${doc.doc_type}】进行${mode === 'extract' ? '要点与分歧快速提炼' : '机构级深度研读'}：`,
    `标题：${doc.title}`,
    `来源：${doc.source}${doc.stock_code ? ` · 标的：${doc.stock_name || ''} ${doc.stock_code}` : ''}`,
    doc.published_at ? `发布时间：${formatDocDate(doc.published_at)}` : '',
    doc.url ? `原文链接：${doc.url}` : '',
    excerpt ? `\n文档摘录/正文：\n${excerpt}` : '',
  ]
    .filter(Boolean)
    .join('\n');
  if (mode === 'extract') {
    return `${header}\n\n请用简洁结构输出：\n1. 核心增量事实（3 条以内，标注具体数据/口径）\n2. 预期差与多空分歧点\n3. 对相关标的/产业链的实质影响与下一步核验项`;
  }
  return `${header}\n\n请展开深度研究：\n1. 拆解核心驱动逻辑、财务或行业口径影响\n2. 交叉检索最新行情、财务或同业公告验证该结论\n3. 给出关键跟踪指标、时间窗口与潜在证伪条件`;
}

function buildBatchCompareHarnessPrompt(docs: ResearchDocItem[]): string {
  const lines = docs.map(
    (d, i) =>
      `${i + 1}. [${d.doc_type}] ${d.title}（${d.source}${d.stock_code ? ` · ${d.stock_code}` : ''} · ${formatDocDate(d.published_at)}）\n   摘要：${d.summary}`,
  );
  return `请对以下 ${docs.length} 份研究文档进行横向对比分析：\n\n${lines.join('\n\n')}\n\n请按买方研究框架输出：\n1. 核心共识点（多份文档一致印证的事实或趋势）\n2. 关键分歧点与口径差异（各文档在假设、增速、节奏或风险判断上的不同）\n3. 综合投资启示与最值得优先核验的 2~3 个关键变量`;
}

function SearchWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const search = props.search;
  const [selectedSource, setSelectedSource] = useState(search?.selectedSource || 'auto');
  const [queryText, setQueryText] = useState(search?.routeQuery || search?.query || '');
  const [limitValue, setLimitValue] = useState(String(search?.limit ?? 20));
  const lastRouteKeyRef = useRef(
    search?.routeQuery ? `${search?.kind || ''}:${search.routeQuery}` : '',
  );

  // Page 3 Research Insights state
  const [docsData, setDocsData] = useState<ResearchDocsPayload | null>(null);
  const [docsLoading, setDocsLoading] = useState(false);
  const [docsError, setDocsError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<
    'all' | 'watchlist' | 'report' | 'announcement' | 'transcript' | 'local'
  >('all');
  const [keyword, setKeyword] = useState(search?.routeQuery || '');
  const [assetInput, setAssetInput] = useState(
    search?.routeQuery && isTickerLike(search.routeQuery) ? search.routeQuery.trim().toUpperCase() : '',
  );
  const [activeAsset, setActiveAsset] = useState(
    search?.routeQuery && isTickerLike(search.routeQuery) ? search.routeQuery.trim().toUpperCase() : '',
  );
  const [dateRange, setDateRange] = useState<'all' | '7d' | '30d'>('all');
  const [deepOnly, setDeepOnly] = useState(false);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [activeDetail, setActiveDetail] = useState<ResearchDocDetail | null>(null);
  const detailCacheRef = useRef<Map<string, ResearchDocDetail>>(new Map());
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [showAdvancedSnapshot, setShowAdvancedSnapshot] = useState(false);

  const loadResearchDocs = async (opts?: { asset?: string; refresh?: boolean }) => {
    const targetAsset = opts?.asset !== undefined ? opts.asset : activeAsset;
    const qs = new URLSearchParams();
    if (targetAsset.trim()) qs.set('asset', targetAsset.trim());
    if (opts?.refresh) qs.set('refresh', 'true');
    const url = `/api/research/discovery/research-docs${qs.toString() ? `?${qs.toString()}` : ''}`;
    setDocsLoading(true);
    setDocsError(null);
    try {
      const resp = await fetch(url, { headers: { Accept: 'application/json' } });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as ResearchDocsPayload;
      setDocsData(payload);
    } catch (err) {
      setDocsError(err instanceof Error ? err.message : '研究文档加载失败，请稍后重试。');
    } finally {
      setDocsLoading(false);
    }
  };

  useEffect(() => {
    setSelectedSource(search?.selectedSource || 'auto');
    setLimitValue(String(search?.limit ?? 20));
    const nextRouteQuery = search?.routeQuery || '';
    if (nextRouteQuery) {
      const nextRouteKey = `${search?.kind || ''}:${nextRouteQuery}`;
      if (nextRouteKey !== lastRouteKeyRef.current) {
        lastRouteKeyRef.current = nextRouteKey;
        setQueryText(nextRouteQuery);
        setKeyword(nextRouteQuery);
        if (isTickerLike(nextRouteQuery)) {
          const upper = nextRouteQuery.trim().toUpperCase();
          setAssetInput(upper);
          setActiveAsset(upper);
        }
      }
    } else {
      lastRouteKeyRef.current = '';
      setQueryText(search?.query || '');
    }
  }, [search?.kind, search?.selectedSource, search?.query, search?.limit, search?.routeQuery]);

  useEffect(() => {
    void loadResearchDocs({ asset: activeAsset, refresh: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeAsset]);

  const allItems = docsData?.items || [];
  const selectedDoc = useMemo(
    () => (selectedDocId ? allItems.find((d) => d.id === selectedDocId) || null : null),
    [allItems, selectedDocId],
  );

  useEffect(() => {
    if (!selectedDoc) {
      setActiveDetail(null);
      setDetailLoading(false);
      return;
    }
    if (selectedDoc.detail_kind === 'inline') {
      setActiveDetail({
        status: selectedDoc.body_preview ? 'ready' : 'empty',
        title: selectedDoc.title,
        body: selectedDoc.body_preview || selectedDoc.summary,
        sections: [],
        pdf_url: selectedDoc.url,
        note: '',
      });
      setDetailLoading(false);
      return;
    }
    const cacheKey = `${selectedDoc.detail_kind}:${selectedDoc.detail_id}`;
    const cached = detailCacheRef.current.get(cacheKey);
    if (cached) {
      setActiveDetail(cached);
      setDetailLoading(false);
      return;
    }
    const ctrl = new AbortController();
    setDetailLoading(true);
    setActiveDetail(null);
    const qs = new URLSearchParams({
      kind: selectedDoc.detail_kind,
      id: selectedDoc.detail_id,
    });
    fetch(`/api/research/discovery/research-docs/detail?${qs.toString()}`, {
      signal: ctrl.signal,
      headers: { Accept: 'application/json' },
    })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((detail: ResearchDocDetail) => {
        detailCacheRef.current.set(cacheKey, detail);
        setActiveDetail(detail);
      })
      .catch((err) => {
        if (err?.name === 'AbortError') return;
        setActiveDetail({
          status: 'unavailable',
          body: '',
          sections: [],
          note: '文档正文读取失败，可点击原文链接核验或直接带入 Harness 检索。',
        });
      })
      .finally(() => setDetailLoading(false));
    return () => ctrl.abort();
  }, [selectedDoc]);

  const filteredDocs = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    const nowMs = Date.now();
    const cutoffMs =
      dateRange === '7d'
        ? nowMs - 7 * 86400 * 1000
        : dateRange === '30d'
          ? nowMs - 30 * 86400 * 1000
          : 0;
    return allItems.filter((doc) => {
      if (activeTab === 'watchlist' && !doc.is_watchlist) return false;
      if (
        activeTab !== 'all' &&
        activeTab !== 'watchlist' &&
        doc.tab_key !== activeTab
      ) {
        return false;
      }
      if (deepOnly && !doc.is_deep) return false;
      if (cutoffMs && doc.published_at) {
        const ts = Date.parse(doc.published_at);
        if (!Number.isNaN(ts) && ts < cutoffMs) return false;
      }
      if (kw) {
        const hay = `${doc.title} ${doc.source} ${doc.stock_code} ${doc.stock_name} ${doc.summary} ${doc.doc_type}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [allItems, activeTab, deepOnly, dateRange, keyword]);

  if (!search) return null;

  const canHandoff = Boolean(
    search.handoffSessionId && search.handoffDatasetIds?.length && !props.busy,
  );

  const counts = docsData?.counts || {
    all: 0,
    watchlist: 0,
    report: 0,
    announcement: 0,
    transcript: 0,
    local: 0,
  };

  const toggleCompare = (docId: string) => {
    setCompareIds((prev) => {
      if (prev.includes(docId)) return prev.filter((id) => id !== docId);
      if (prev.length >= 5) return prev;
      return [...prev, docId];
    });
  };

  const dispatchResearchHarness = (prompt: string, statusMessage: string, topicHint: string) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(topicHint),
          prompt,
          statusMessage,
        },
      }),
    );
  };

  const handleBatchCompare = () => {
    const picked = allItems.filter((d) => compareIds.includes(d.id));
    if (!picked.length) return;
    dispatchResearchHarness(
      buildBatchCompareHarnessPrompt(picked),
      `已带入 ${picked.length} 份研究文档到 Harness 进行横向对比（未自动发送）`,
      picked[0].title,
    );
  };

  const handleAssetLookupSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const cleaned = assetInput.trim().toUpperCase();
    setActiveAsset(cleaned);
    if (cleaned.endsWith('.US')) {
      setActiveTab('transcript');
    } else if (/^\d{6}/.test(cleaned)) {
      setActiveTab('all');
    }
  };

  const triggerQuickAsset = (code: string, targetTab?: 'all' | 'announcement' | 'transcript') => {
    setAssetInput(code);
    setActiveAsset(code);
    setKeyword('');
    if (targetTab) setActiveTab(targetTab);
  };

  const docTabs: Array<{
    key: 'all' | 'watchlist' | 'report' | 'announcement' | 'transcript' | 'local';
    label: string;
    count: number;
  }> = [
    { key: 'all', label: '全部文档', count: counts.all },
    { key: 'watchlist', label: '★ 自选相关', count: counts.watchlist },
    { key: 'report', label: '卖方研报', count: counts.report },
    { key: 'announcement', label: '公司公告', count: counts.announcement },
    { key: 'transcript', label: '业绩纪要', count: counts.transcript },
    { key: 'local', label: '本地知识库', count: counts.local },
  ];

  const featuredDocs = docsData?.featured || [];

  return (
    <section className="intel-page workbench-search-page rwb-res-page" data-workbench-search="true">
      <IntelNavStrip tabs={props.navTabs} />

      <div className="rwb-wl-subnav">
        <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll" role="tablist" aria-label="研究文档分类">
          {docTabs.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={activeTab === t.key}
              className={`rwb-wl-subnav-tab${activeTab === t.key ? ' is-active' : ''}`}
              onClick={() => setActiveTab(t.key)}
            >
              <span>{t.label}</span>
              <span className="rwb-wl-subnav-cnt">{t.count}</span>
            </button>
          ))}
        </div>
        <div className="rwb-wl-subnav-right">
          <IntelSearchBox
            scope="research"
            id="workbench-query"
            value={keyword}
            ariaLabel="关键词过滤文档"
            placeholder="搜索研报 / 公告 / 机构 / 标的…"
            onChange={(next) => setKeyword(next)}
          />
          <RefreshButton
            iconOnly
            size="md"
            loading={docsLoading}
            aria-label={docsLoading ? '正在刷新研究洞察' : '刷新研究洞察'}
            title="刷新研究洞察"
            onClick={() => void loadResearchDocs({ asset: activeAsset, refresh: true })}
          />
          <button
            type="button"
            className={`rwb-wl-text-toggle${showAdvancedSnapshot ? ' is-active' : ''}`}
            onClick={() => setShowAdvancedSnapshot((v) => !v)}
          >
            {showAdvancedSnapshot ? '收起快照检索' : '快照检索'}
          </button>
        </div>
      </div>

      <div className="rwb-res-filters">
        <form className="rwb-res-asset-form" onSubmit={handleAssetLookupSubmit}>
          <input
            type="text"
            className="rwb-res-asset-input"
            aria-label="按证券代码拉取公告或业绩纪要"
            placeholder="查标的公告/纪要（如 600519.SH / NVDA.US）"
            value={assetInput}
            onChange={(e) => setAssetInput(e.currentTarget.value)}
          />
          <Button type="submit" variant="secondary" disabled={docsLoading}>
            查标的
          </Button>
          {activeAsset ? (
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setAssetInput('');
                setActiveAsset('');
              }}
            >
              重置
            </Button>
          ) : null}
        </form>
        <div className="rwb-res-filter-pills">
          <SegmentedControl
            label="时间筛选"
            size="sm"
            className="rwb-toolbar-segments"
            value={dateRange}
            options={[
              { value: 'all', label: '全部时间' },
              { value: '7d', label: '近7天' },
              { value: '30d', label: '近30天' },
            ]}
            onChange={(val) => setDateRange(val as 'all' | '7d' | '30d')}
          />
          <button
            type="button"
            className={`rwb-intel-tab${deepOnly ? ' is-active' : ''}`}
            onClick={() => setDeepOnly((v) => !v)}
          >
            仅看深度
          </button>
        </div>
      </div>

      {docsData?.watchlist_assets?.length ? (
        <div className="rwb-res-quick-row">
          <span className="muted small">快捷查标的：</span>
          {docsData.watchlist_assets.slice(0, 6).map((w) => (
            <button
              key={w.asset}
              type="button"
              className={`rwb-res-quick-chip${activeAsset === w.asset ? ' active' : ''}`}
              onClick={() => triggerQuickAsset(w.asset, 'announcement')}
            >
              {w.name ? `${w.name} ${w.asset}` : w.asset}
            </button>
          ))}
          <button
            type="button"
            className={`rwb-res-quick-chip${activeAsset === 'NVDA.US' ? ' active' : ''}`}
            onClick={() => triggerQuickAsset('NVDA.US', 'transcript')}
          >
            NVDA.US 业绩纪要
          </button>
        </div>
      ) : null}

      {compareIds.length > 0 ? (
        <div className="rwb-res-batch-bar" role="region" aria-label="多文档批量对比">
          <span className="rwb-res-batch-text">
            已勾选 <strong>{compareIds.length}</strong> / 5 份文档进行横向对比
          </span>
          <div className="button-row">
            <Button variant="primary" onClick={handleBatchCompare}>
              ✨ 多文档对比与分歧提炼（Harness）
            </Button>
            <Button variant="ghost" onClick={() => setCompareIds([])}>
              清空勾选
            </Button>
          </div>
        </div>
      ) : null}

      {docsError ? <StatusBanner tone="danger">研究文档拉取失败：{docsError}</StatusBanner> : null}

      {activeTab === 'local' && docsData && !docsData.knowledge_status?.configured ? (
        <StatusBanner tone="info">
          当前已展示本地研究档案；外部知识库（WeKnora）尚未配置，可在{' '}
          <a href="#/settings/connections">连接与工具</a> 中接入自有文档库。
        </StatusBanner>
      ) : null}

      <div className="rwb-res-split">
        <div className="rwb-res-list-pane">
          <div className="rwb-res-list-head">
            {docsLoading && !docsData ? (
              <span className="rwb-skel rwb-skel-badge" aria-hidden="true" />
            ) : (
              <span className="muted small">
                共 {filteredDocs.length} 份匹配文档
                {activeAsset ? ` · 当前标的 ${activeAsset}` : ''}
              </span>
            )}
            {selectedDocId ? (
              <button
                type="button"
                className="rwb-res-text-btn"
                onClick={() => setSelectedDocId(null)}
              >
                返回重点精选
              </button>
            ) : null}
          </div>

          {docsLoading && !docsData ? (
            <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载卖方研报与公司公告">
              {[0, 1, 2, 3, 4, 5].map((idx) => (
                <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                  <div className="rwb-news-skeleton-meta">
                    <span className="rwb-skel rwb-skel-badge is-short" />
                    <span className="rwb-skel rwb-skel-badge" />
                  </div>
                  <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                  <div className="rwb-skel rwb-skel-line" />
                  <div className="rwb-skel rwb-skel-line is-short" />
                </div>
              ))}
            </div>
          ) : filteredDocs.length === 0 ? (
            <div className="rwb-res-empty">
              {activeTab === 'transcript' ? (
                <>
                  <p>输入美股代码（如 NVDA.US / AAPL.US）即可拉取真实业绩电话会纪要索引。</p>
                  <div className="button-row">
                    {['NVDA.US', 'AAPL.US', 'MSFT.US'].map((sym) => (
                      <Button
                        key={sym}
                        variant="secondary"
                        onClick={() => triggerQuickAsset(sym, 'transcript')}
                      >
                        查 {sym} 纪要
                      </Button>
                    ))}
                  </div>
                </>
              ) : (
                <p>当前筛选条件下暂无匹配文档，可清空关键词或切换文档分类。</p>
              )}
            </div>
          ) : (
            <ul className="rwb-res-list">
              {filteredDocs.map((doc) => {
                const isSelected = selectedDocId === doc.id;
                const isChecked = compareIds.includes(doc.id);
                return (
                  <li
                    key={doc.id}
                    className={`rwb-res-card${isSelected ? ' is-selected' : ''}`}
                    onClick={() => setSelectedDocId(doc.id)}
                  >
                    <div className="rwb-res-card-top">
                      <label
                        className="rwb-res-check"
                        onClick={(e) => e.stopPropagation()}
                        title="勾选加入多文档对比（最多 5 份）"
                      >
                        <input
                          type="checkbox"
                          checked={isChecked}
                          disabled={!isChecked && compareIds.length >= 5}
                          onChange={() => toggleCompare(doc.id)}
                        />
                      </label>
                      <span className={`rwb-res-type-badge is-${doc.tab_key}`}>{doc.doc_type}</span>
                      {doc.is_watchlist ? (
                        <span className="rwb-res-wl-badge">⭐ 自选</span>
                      ) : null}
                      {doc.is_deep ? <span className="rwb-res-deep-badge">深度</span> : null}
                      {doc.stock_code ? (
                        <a
                          href={`#/assets?asset=${encodeURIComponent(doc.stock_code)}`}
                          className="rwb-res-stock-link"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {doc.stock_name ? `${doc.stock_name} ${doc.stock_code}` : doc.stock_code}
                        </a>
                      ) : null}
                    </div>
                    <h3 className="rwb-res-card-title">{doc.title}</h3>
                    <p className="rwb-res-card-summary">{doc.summary}</p>
                    <div className="rwb-res-card-meta">
                      <span>{doc.source}</span>
                      <span>
                        {doc.pages ? `${doc.pages} 节/页 · ` : ''}
                        {formatDocDate(doc.published_at)}
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <aside className="rwb-res-reader-pane" aria-label="研究文档精读区">
          {!selectedDoc ? (
            <div className="rwb-res-featured">
              <div className="rwb-res-featured-head">
                <div>
                  <span className="eyebrow">CURATED BRIEFING</span>
                  <h2>近期重点精选</h2>
                </div>
                <span className="muted small">点击任意条目立即展开正文精读</span>
              </div>
              {docsLoading && !docsData ? (
                <div className="rwb-news-skeleton-list" aria-hidden="true">
                  {[0, 1, 2, 3, 4].map((idx) => (
                    <div key={idx} className="rwb-news-skeleton-card">
                      <div className="rwb-news-skeleton-meta">
                        <span className="rwb-skel rwb-skel-num" />
                        <span className="rwb-skel rwb-skel-badge is-short" />
                      </div>
                      <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                      <div className="rwb-skel rwb-skel-line is-short" />
                    </div>
                  ))}
                </div>
              ) : featuredDocs.length ? (
                <ol className="rwb-res-featured-list">
                  {featuredDocs.map((doc, idx) => (
                    <li
                      key={doc.id}
                      className="rwb-res-featured-item"
                      onClick={() => setSelectedDocId(doc.id)}
                    >
                      <span className="rwb-res-featured-num">
                        {String(idx + 1).padStart(2, '0')}
                      </span>
                      <div className="rwb-res-featured-body">
                        <div className="rwb-res-featured-tags">
                          <span className={`rwb-res-type-badge is-${doc.tab_key}`}>
                            {doc.doc_type}
                          </span>
                          {doc.is_watchlist ? (
                            <span className="rwb-res-wl-badge">⭐ 自选</span>
                          ) : null}
                          <span className="muted small">{doc.source}</span>
                        </div>
                        <h3>{doc.title}</h3>
                        <p className="muted small">{doc.summary}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              ) : (
                <div className="rwb-res-empty">暂无重点精选文档，可刷新或输入标的查询。</div>
              )}
              <div className="rwb-res-featured-tip">
                <strong>零后台 Token 消耗：</strong>
                右侧正文按需实时读取；点击「AI 提炼要点」或勾选 2~5 份文档点击「多文档对比」才会显式带入
                Harness。
              </div>
            </div>
          ) : (
            <article className="rwb-res-reader">
              <div className="rwb-res-reader-nav">
                <button
                  type="button"
                  className="rwb-res-text-btn"
                  onClick={() => setSelectedDocId(null)}
                >
                  ← 返回重点精选
                </button>
                <div className="rwb-res-featured-tags">
                  <span className={`rwb-res-type-badge is-${selectedDoc.tab_key}`}>
                    {selectedDoc.doc_type}
                  </span>
                  {selectedDoc.is_watchlist ? (
                    <span className="rwb-res-wl-badge">⭐ 自选</span>
                  ) : null}
                  {selectedDoc.stock_code ? (
                    <a
                      href={`#/assets?asset=${encodeURIComponent(selectedDoc.stock_code)}`}
                      className="rwb-res-stock-link"
                    >
                      打开标的页 {selectedDoc.stock_code} ↗
                    </a>
                  ) : null}
                </div>
              </div>

              <h2 className="rwb-res-reader-title">{selectedDoc.title}</h2>
              <div className="rwb-res-reader-meta">
                <span>{selectedDoc.source}</span>
                <span>{selectedDoc.status_label}</span>
                {selectedDoc.pages ? <span>共 {selectedDoc.pages} 节/页</span> : null}
                <span>{formatDocDate(selectedDoc.published_at)}</span>
              </div>

              <div className="rwb-res-reader-actions">
                <Button
                  variant="primary"
                  onClick={() =>
                    dispatchResearchHarness(
                      buildResearchDocHarnessPrompt(selectedDoc, activeDetail, 'extract'),
                      `已带入「${selectedDoc.title}」到 Harness 提炼要点与分歧（未自动发送）`,
                      selectedDoc.title,
                    )
                  }
                >
                  ✨ AI 提炼要点与分歧
                </Button>
                <Button
                  variant="secondary"
                  onClick={() =>
                    dispatchResearchHarness(
                      buildResearchDocHarnessPrompt(selectedDoc, activeDetail, 'deep'),
                      `已带入「${selectedDoc.title}」到 Harness 深度研读（未自动发送）`,
                      selectedDoc.title,
                    )
                  }
                >
                  带入 Harness 深度研读
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => toggleCompare(selectedDoc.id)}
                  disabled={!compareIds.includes(selectedDoc.id) && compareIds.length >= 5}
                >
                  {compareIds.includes(selectedDoc.id) ? '已加入对比' : '+ 加入对比'}
                </Button>
                {(() => {
                  const href = sanitizeHref(activeDetail?.pdf_url || selectedDoc.url || undefined);
                  return href ? (
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rwb-res-ext-link"
                    >
                      查看原文 ↗
                    </a>
                  ) : null;
                })()}
              </div>

              <div className="rwb-res-summary-box">
                <span className="rwb-res-summary-label">文档概览</span>
                <p>{selectedDoc.summary}</p>
              </div>

              <div className="rwb-res-reader-content">
                {detailLoading ? (
                  <div className="rwb-inline-skel-rows" role="status" aria-label="正在读取文档正文与解析章节">
                    <div className="rwb-skel-bar is-title is-w2" />
                    <div className="rwb-skel-bar is-line" />
                    <div className="rwb-skel-bar is-line" />
                    <div className="rwb-skel-bar is-line is-short" />
                    <div className="rwb-skel-detail-block">
                      <div className="rwb-skel-bar is-title is-w1" />
                      <div className="rwb-skel-bar is-line" />
                      <div className="rwb-skel-bar is-line is-short" />
                    </div>
                  </div>
                ) : (
                  <>
                    {activeDetail?.note ? (
                      <StatusBanner tone="info">{activeDetail.note}</StatusBanner>
                    ) : null}
                    {activeDetail?.sections?.length ? (
                      <div className="rwb-res-sections">
                        {activeDetail.sections.map((sec, idx) => (
                          <section key={`${sec.title}-${idx}`} className="rwb-res-section-card">
                            <h4>{sec.title}</h4>
                            <p>{sec.text || '（该章节暂无摘要文本）'}</p>
                          </section>
                        ))}
                      </div>
                    ) : null}
                    {activeDetail?.body ? (
                      <div className="rwb-res-body-text">{activeDetail.body}</div>
                    ) : null}
                  </>
                )}
              </div>
            </article>
          )}
        </aside>
      </div>

      {showAdvancedSnapshot ? (
        <div className="rwb-res-advanced-panel">
          <div className="rwb-res-advanced-head">
            <div>
              <h2>高级 DataHub 快照检索</h2>
              <p className="muted small">
                按需向 DataHub 发起一次显式查询并冻结快照，保存来源与截止时间后带入 Harness Agent。
              </p>
            </div>
            <Button
              variant="secondary"
              disabled={Boolean(props.loading)}
              onClick={() => props.onRefresh?.()}
            >
              刷新目录与查询状态
            </Button>
          </div>

          <nav className="workbench-tabs" aria-label="主题检索类型">
            {search.tabs.map((tab) => {
              const safeHref = sanitizeHref(tab.href) || '#';
              return (
                <a
                  key={tab.id}
                  href={safeHref}
                  className={tab.active ? 'active' : undefined}
                  aria-current={tab.active ? 'page' : undefined}
                  data-workbench-kind={tab.id}
                >
                  {tab.label}
                </a>
              );
            })}
          </nav>

          <GlassCard title={search.description} className="desk-hero">
            <p className="muted">
              {search.capability
                ? `${search.capability.description || '按需查询并保存真实数据快照'} · ${search.capability.sourceCount ?? 0} 个登记来源，${search.capability.callableSourceCount ?? 0} 个当前可调用。`
                : '能力目录尚未提供此查询，刷新后重试；已有查询快照仍保留。'}
            </p>
            <div className="button-row">
              <Button
                variant="primary"
                disabled={!canHandoff}
                onClick={() => props.onSearchHandoff?.('fingpt')}
              >
                带入 Harness Agent
              </Button>
            </div>
          </GlassCard>

          <form
            className="workbench-query-form"
            data-workbench-query=""
            onSubmit={(e) => {
              e.preventDefault();
              props.onSearchSubmit?.({
                source: selectedSource,
                query: queryText,
                limit: Number(limitValue) || 20,
              });
            }}
          >
            <div className="workbench-form-grid">
              <label>
                数据来源
                <Select
                  name="source"
                  value={selectedSource}
                  onChange={(e) => setSelectedSource(e.currentTarget.value)}
                >
                  {search.sourceOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </label>
              <label htmlFor="workbench-snapshot-query">
                {search.kind === 'market'
                  ? '资讯关键词'
                  : search.kind === 'industry'
                    ? '行业、主题或公司'
                    : '证券或关键词'}
                <input
                  id="workbench-snapshot-query"
                  name="query"
                  maxLength={120}
                  required={search.kind !== 'market'}
                  placeholder={
                    search.kind === 'market'
                      ? '留空读取最新公开电报'
                      : search.kind === 'industry'
                        ? '例如 光模块产业链'
                        : '输入证券或关键词'
                  }
                  value={queryText}
                  onChange={(e) => setQueryText(e.currentTarget.value)}
                />
              </label>
              {search.kind !== 'documents' ? (
                <label>
                  条数
                  <input
                    name="limit"
                    type="number"
                    min={1}
                    max={100}
                    value={limitValue}
                    onChange={(e) => setLimitValue(e.currentTarget.value)}
                  />
                </label>
              ) : null}
            </div>
            {search.sourceFallbackNotice ? (
              <StatusBanner tone="warning">
                此前选择的来源当前不可调用，已回到自动选择；请核对来源后再提交。
              </StatusBanner>
            ) : null}
            <div className="button-row">
              <Button
                type="submit"
                variant="primary"
                data-workbench-run=""
                disabled={!search.callable || Boolean(props.busy)}
              >
                {search.callable ? '查询并生成快照' : '当前没有可调用来源'}
              </Button>
              <span className="muted small">查询只在提交后联网；页面打开不会取数或产生费用。</span>
            </div>
          </form>

          <section className="desk-result">
            {search.latestQuery ? (
              <>
                <div className="section-heading">
                  <h2>最近查询</h2>
                  <Badge
                    tone={
                      search.latestQuery.status === 'completed'
                        ? 'success'
                        : search.latestQuery.status === 'failed'
                          ? 'danger'
                          : 'neutral'
                    }
                  >
                    {search.latestQuery.status}
                  </Badge>
                </div>
                <dl className="desk-metrics">
                  <div>
                    <dt>来源</dt>
                    <dd>{search.latestQuery.provider || '未知'}</dd>
                  </div>
                  <div>
                    <dt>结果</dt>
                    <dd>{search.latestQuery.datasetStatus || '未知'}</dd>
                  </div>
                  <div>
                    <dt>行数</dt>
                    <dd>{String(search.latestQuery.rowCount ?? '未知')}</dd>
                  </div>
                  <div>
                    <dt>截止时间</dt>
                    <dd>{search.latestQuery.asOf || '来源未提供'}</dd>
                  </div>
                </dl>
                {search.latestQuery.failureCode ? (
                  <StatusBanner tone="danger">
                    查询失败原因：{search.latestQuery.failureCode}
                  </StatusBanner>
                ) : null}
                {search.latestQuery.missing?.length ? (
                  <StatusBanner tone="warning">
                    字段或样本缺口：{search.latestQuery.missing.join('、')}
                  </StatusBanner>
                ) : null}
                {search.latestQuery.limitations?.length ? (
                  <StatusBanner tone="info">
                    使用边界与限制：{search.latestQuery.limitations.join('；')}
                  </StatusBanner>
                ) : null}
              </>
            ) : (
              <StateView variant="empty" title="尚未查询">
                <p>选择参数后生成数据快照，再带入 Harness Agent 继续研究。</p>
              </StateView>
            )}
          </section>
        </div>
      ) : null}
    </section>
  );
}

function AihotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const aihot = props.aihot;
  const pageRef = useRef<HTMLElement>(null);
  const [outlineOpen, setOutlineOpen] = useState(Boolean(aihot?.outlineOpen));
  const [newsSourceForm, setNewsSourceForm] = useState({
    id: '',
    name: '',
    kind: 'rss',
    tier: 'T2',
    interval: '30',
    mode: 'editorial',
    config: '{\n  "feedUrl": ""\n}',
    fulltext: false,
    enabled: true,
    reason: '',
    editing: false,
  });
  const [newsReceiptForm, setNewsReceiptForm] = useState({
    id: '',
    billed: 'false',
    note: '',
  });
  const [newsRequeueForm, setNewsRequeueForm] = useState({
    group: '',
    reason: '',
  });
  const [newsBudgetForm, setNewsBudgetForm] = useState({
    service: '',
    minute: '0',
    hour: '0',
    day: '0',
    reason: '',
  });
  const [newsModelForm, setNewsModelForm] = useState({
    capability: '',
    model: '',
    reason: '',
  });

  useEffect(() => {
    setOutlineOpen(Boolean(aihot?.outlineOpen));
  }, [aihot?.outlineOpen]);

  const mgmtSelection = aihot?.management?.selection || null;
  useEffect(() => {
    if (!mgmtSelection) return;
    const rawCfg =
      mgmtSelection.configText ??
      (mgmtSelection.config ? JSON.stringify(mgmtSelection.config, null, 2) : '{\n  "feedUrl": ""\n}');
    setNewsSourceForm({
      id: String(mgmtSelection.id || ''),
      name: String(mgmtSelection.name || ''),
      kind: String(mgmtSelection.kind || 'rss'),
      tier: String(mgmtSelection.tier || 'T2'),
      interval: String(mgmtSelection.interval_minutes ?? 30),
      mode: String(mgmtSelection.participation_mode || 'editorial'),
      config: typeof rawCfg === 'string' ? rawCfg : JSON.stringify(rawCfg, null, 2),
      fulltext: Boolean(mgmtSelection.site_fulltext),
      enabled: Boolean(mgmtSelection.enabled),
      reason: String(mgmtSelection.reason || ''),
      editing: Boolean(mgmtSelection.id),
    });
  }, [mgmtSelection]);

  useEffect(() => {
    const closeOpenFaces = () => {
      if (!pageRef.current) return;
      pageRef.current
        .querySelectorAll<HTMLDetailsElement>('.aihot-faces[open]')
        .forEach((el) => {
          el.open = false;
        });
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        closeOpenFaces();
      }
    };
    const onOutsidePointer = (event: Event) => {
      if (!pageRef.current) return;
      const target = event.target;
      pageRef.current
        .querySelectorAll<HTMLDetailsElement>('.aihot-faces[open]')
        .forEach((el) => {
          if (!(target instanceof Node) || !el.contains(target)) {
            el.open = false;
          }
        });
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('pointerdown', onOutsidePointer);
    document.addEventListener('click', onOutsidePointer);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('pointerdown', onOutsidePointer);
      document.removeEventListener('click', onOutsidePointer);
    };
  }, []);

  if (!aihot) return null;

  const isReadingDetail = ['item', 'story', 'topic'].includes(aihot.tab);
  const isHot = aihot.tab === 'hot';
  const isArchive = aihot.tab === 'archive';
  const outlinePages = aihot.report?.pages || [];
  const hotEntries = (aihot.hotEntries || []) as ExtendedAihotHotEntry[];

  if (aihot.tab === 'manage') {
    const mgmt = aihot.management;
    const rows = Array.isArray((mgmt?.data as { rows?: unknown[] } | null)?.rows)
      ? ((mgmt?.data as { rows: Array<Record<string, unknown>> }).rows)
      : [];
    const tableCols: DataTableColumn[] = [
      { key: 'name', label: '信源' },
      { key: 'kind', label: '类型' },
      { key: 'health', label: '状态' },
      { key: 'items_7d', label: '近7日', align: 'right' },
    ];
    const tableRows: DataTableRow[] = rows.map((r, idx) => ({
      id: String(r.id || `src-${idx}`),
      cells: {
        name: String(r.name || ''),
        kind: String(r.kind || ''),
        health: `${String(r.health || 'unknown')} · ${r.enabled ? '启用' : '暂停'}`,
        items_7d: String(r.items_7d ?? '—'),
      },
    }));

    return (
      <section
        ref={pageRef}
        className="aihot-page ai-news-manage"
        data-aihot-page="manage"
        data-ai-news-manage="true"
        aria-busy={Boolean(props.loading)}
      >
        <nav className="aihot-module-bar" aria-label="AI 资讯管理">
          <a href="#/aihot/daily" data-aihot-tab="daily">
            ← 阅读资讯
          </a>
          <strong>自主采编管理</strong>
          <Button
            size="sm"
            variant="ghost"
            disabled={Boolean(props.loading)}
            onClick={() => props.onAihotAction?.('refresh')}
          >
            刷新
          </Button>
        </nav>

        {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
        {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}

        {mgmt?.accessDenied ? (
          <StateView variant="error" title="采编管理">
            <p>仅管理员可以配置全局信源、模型与预算。你可以在本模块阅读已发布资讯。</p>
          </StateView>
        ) : (
          <>
            <nav className="aihot-reading-actions" aria-label="采编管理栏目">
              {AI_NEWS_SECTIONS.map((sec) => (
                <a
                  key={sec.id}
                  href={`#/aihot/manage?section=${sec.id}`}
                  aria-current={mgmt?.section === sec.id ? 'page' : undefined}
                >
                  {sec.label}
                </a>
              ))}
            </nav>
            <GlassCard title={AI_NEWS_SECTIONS.find((s) => s.id === mgmt?.section)?.label || '采编管理'}>
              <p>本机原版引擎 · {mgmt?.status || '正在检查'} · 模型验收 NOT_RUN</p>
              {mgmt?.section === 'sources' ? (
                <>
                  <DataTable columns={tableCols} rows={tableRows} emptyTitle="暂无信源记录" />
                  {rows.length ? (
                    <div className="ai-news-source-actions button-row">
                      {rows.map((r, idx) => {
                        const rowId = String(r.id || `src-${idx}`);
                        return (
                          <Button
                            key={rowId}
                            size="sm"
                            variant="secondary"
                            data-news-source={rowId}
                            onClick={() => {
                              const rawCfg =
                                r.configText ??
                                (r.config && typeof r.config === 'object'
                                  ? JSON.stringify(r.config, null, 2)
                                  : undefined);
                              setNewsSourceForm((prev) => ({
                                ...prev,
                                id: rowId,
                                name: String(r.name || ''),
                                kind: String(r.kind || 'rss'),
                                tier: String(r.tier || prev.tier || 'T2'),
                                interval: String(r.interval_minutes ?? prev.interval ?? '30'),
                                mode: String(r.participation_mode || prev.mode || 'editorial'),
                                config: typeof rawCfg === 'string' ? rawCfg : prev.config,
                                fulltext:
                                  r.site_fulltext !== undefined
                                    ? Boolean(r.site_fulltext)
                                    : prev.fulltext,
                                enabled: Boolean(r.enabled),
                                editing: true,
                              }));
                              props.onAihotAction?.('news-source', { id: rowId });
                            }}
                          >
                            编辑与记录 · {String(r.name || rowId)}
                          </Button>
                        );
                      })}
                    </div>
                  ) : null}
                  <form
                    data-news-form="source"
                    className="aihot-panel"
                    onSubmit={(e) => {
                      e.preventDefault();
                      const submitter = (e.nativeEvent as SubmitEvent).submitter as
                        | HTMLButtonElement
                        | undefined;
                      const operation = submitter?.value || 'save';
                      props.onAihotAction?.('news-submit', {
                        form: 'source',
                        operation,
                        id: newsSourceForm.id,
                        name: newsSourceForm.name,
                        kind: newsSourceForm.kind,
                        tier: newsSourceForm.tier,
                        interval: newsSourceForm.interval,
                        mode: newsSourceForm.mode,
                        config: newsSourceForm.config,
                        fulltext: newsSourceForm.fulltext ? 'on' : '',
                        enabled: newsSourceForm.enabled ? 'on' : '',
                        reason: newsSourceForm.reason,
                      });
                    }}
                  >
                    <h3>{newsSourceForm.editing ? '编辑信源' : '添加信源'}</h3>
                    <div className="ai-news-fields">
                      <label>
                        标识
                        <input
                          name="id"
                          required
                          pattern="[a-z0-9][a-z0-9-]{2,79}"
                          readOnly={newsSourceForm.editing}
                          value={newsSourceForm.id}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, id: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        名称
                        <input
                          name="name"
                          required
                          maxLength={200}
                          value={newsSourceForm.name}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, name: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        类型
                        <Select
                          name="kind"
                          disabled={newsSourceForm.editing}
                          value={newsSourceForm.kind}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, kind: e.currentTarget.value })
                          }
                        >
                          <option value="rss">RSS</option>
                          <option value="web_list">网页</option>
                          <option value="json_list">JSON</option>
                          <option value="x_search">X（待凭据与预算）</option>
                          <option value="mp_account">微信公众号（待凭据与预算）</option>
                          <option value="external">外部推送（待接入密钥）</option>
                        </Select>
                      </label>
                      <label>
                        等级
                        <Select
                          name="tier"
                          value={newsSourceForm.tier}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, tier: e.currentTarget.value })
                          }
                        >
                          <option value="T1">T1</option>
                          <option value="T1_5">T1_5</option>
                          <option value="T2">T2</option>
                          <option value="EXCLUDE_MP">EXCLUDE_MP</option>
                        </Select>
                      </label>
                      <label>
                        间隔（分钟）
                        <input
                          name="interval"
                          type="number"
                          min="1"
                          max="1440"
                          required
                          value={newsSourceForm.interval}
                          onChange={(e) =>
                            setNewsSourceForm({
                              ...newsSourceForm,
                              interval: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                      <label>
                        参与方式
                        <Select
                          name="mode"
                          value={newsSourceForm.mode}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, mode: e.currentTarget.value })
                          }
                        >
                          <option value="editorial">editorial</option>
                          <option value="hot_signal">hot_signal</option>
                          <option value="isolated">isolated</option>
                        </Select>
                      </label>
                    </div>
                    <label>
                      采集规则（原引擎 JSON；请勿填写秘密）
                      <textarea
                        name="config"
                        rows={6}
                        required
                        value={newsSourceForm.config}
                        onChange={(e) =>
                          setNewsSourceForm({ ...newsSourceForm, config: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      <input
                        type="checkbox"
                        name="fulltext"
                        checked={newsSourceForm.fulltext}
                        onChange={(e) =>
                          setNewsSourceForm({
                            ...newsSourceForm,
                            fulltext: e.currentTarget.checked,
                          })
                        }
                      />{' '}
                      允许站内全文（须有来源许可）
                    </label>
                    {newsSourceForm.editing ? (
                      <>
                        <label>
                          <input
                            type="checkbox"
                            name="enabled"
                            checked={newsSourceForm.enabled}
                            onChange={(e) =>
                              setNewsSourceForm({
                                ...newsSourceForm,
                                enabled: e.currentTarget.checked,
                              })
                            }
                          />{' '}
                          启用信源（仍受全局采集授权门控制）
                        </label>
                        <label>
                          修改原因
                          <input
                            name="reason"
                            required
                            value={newsSourceForm.reason}
                            onChange={(e) =>
                              setNewsSourceForm({
                                ...newsSourceForm,
                                reason: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                      </>
                    ) : null}
                    <div className="aihot-reading-actions">
                      <Button type="submit" variant="primary" name="operation" value="save">
                        保存配置
                      </Button>
                      <Button type="submit" variant="secondary" name="operation" value="preview">
                        免费试抓
                      </Button>
                      {newsSourceForm.editing ? (
                        <Button
                          type="button"
                          variant="ghost"
                          data-news-new=""
                          onClick={() => {
                            setNewsSourceForm({
                              id: '',
                              name: '',
                              kind: 'rss',
                              tier: 'T2',
                              interval: '30',
                              mode: 'editorial',
                              config: '{\n  "feedUrl": ""\n}',
                              fulltext: false,
                              enabled: true,
                              reason: '',
                              editing: false,
                            });
                            props.onAihotAction?.('news-new');
                          }}
                        >
                          新建另一个信源
                        </Button>
                      ) : null}
                    </div>
                  </form>
                  {mgmt.sourceDetail ? (
                    <details className="aihot-panel" open>
                      <summary>采集运行、内容、统计与审计历史</summary>
                      <pre className="ai-news-json">
                        {JSON.stringify(mgmt.sourceDetail, null, 2)}
                      </pre>
                    </details>
                  ) : null}
                  {mgmt.preview ? (
                    <details className="aihot-panel" open>
                      <summary>本次免费试抓结果</summary>
                      <pre className="ai-news-json">
                        {JSON.stringify(mgmt.preview, null, 2)}
                      </pre>
                    </details>
                  ) : null}
                </>
              ) : (
                <>
                  <pre className="ai-news-json">{JSON.stringify(mgmt?.data || {}, null, 2)}</pre>
                  {mgmt?.section === 'runs' ? (
                    <>
                      <form
                        data-news-form="receipt"
                        className="aihot-panel"
                        onSubmit={(e) => {
                          e.preventDefault();
                          props.onAihotAction?.('news-submit', {
                            form: 'receipt',
                            ...newsReceiptForm,
                          });
                        }}
                      >
                        <h3>人工核账后释放未知回执</h3>
                        <label>
                          回执编号
                          <input
                            name="id"
                            type="number"
                            min="1"
                            required
                            value={newsReceiptForm.id}
                            onChange={(e) =>
                              setNewsReceiptForm({ ...newsReceiptForm, id: e.currentTarget.value })
                            }
                          />
                        </label>
                        <label>
                          账单结论
                          <Select
                            name="billed"
                            value={newsReceiptForm.billed}
                            onChange={(e) =>
                              setNewsReceiptForm({
                                ...newsReceiptForm,
                                billed: e.currentTarget.value,
                              })
                            }
                          >
                            <option value="true">已确认计费</option>
                            <option value="false">已确认未计费</option>
                          </Select>
                        </label>
                        <label>
                          核账依据
                          <textarea
                            name="note"
                            required
                            value={newsReceiptForm.note}
                            onChange={(e) =>
                              setNewsReceiptForm({
                                ...newsReceiptForm,
                                note: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                        <Button type="submit" variant="primary">
                          记录核账并释放
                        </Button>
                      </form>
                      <form
                        data-news-form="requeue"
                        className="aihot-panel"
                        onSubmit={(e) => {
                          e.preventDefault();
                          props.onAihotAction?.('news-submit', {
                            form: 'requeue',
                            ...newsRequeueForm,
                          });
                        }}
                      >
                        <h3>重排失败处理</h3>
                        <label>
                          失败分组（空白为近30天全部失败）
                          <input
                            name="group"
                            value={newsRequeueForm.group}
                            onChange={(e) =>
                              setNewsRequeueForm({
                                ...newsRequeueForm,
                                group: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                        <label>
                          恢复原因
                          <input
                            name="reason"
                            required
                            value={newsRequeueForm.reason}
                            onChange={(e) =>
                              setNewsRequeueForm({
                                ...newsRequeueForm,
                                reason: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                        <Button type="submit" variant="secondary">
                          按当前授权重排
                        </Button>
                      </form>
                    </>
                  ) : null}
                  {mgmt?.section === 'settings' ? (
                    <form
                      data-news-form="budget"
                      className="aihot-panel"
                      onSubmit={(e) => {
                        e.preventDefault();
                        props.onAihotAction?.('news-submit', {
                          form: 'budget',
                          ...newsBudgetForm,
                        });
                      }}
                    >
                      <h3>调整持久预算</h3>
                      <label>
                        服务标识
                        <input
                          name="service"
                          required
                          value={newsBudgetForm.service}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, service: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        每分钟
                        <input
                          name="minute"
                          type="number"
                          min="0"
                          required
                          value={newsBudgetForm.minute}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, minute: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        每小时
                        <input
                          name="hour"
                          type="number"
                          min="0"
                          required
                          value={newsBudgetForm.hour}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, hour: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        每天
                        <input
                          name="day"
                          type="number"
                          min="0"
                          required
                          value={newsBudgetForm.day}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, day: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        原因
                        <input
                          name="reason"
                          required
                          value={newsBudgetForm.reason}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, reason: e.currentTarget.value })
                          }
                        />
                      </label>
                      <Button type="submit" variant="primary">
                        保存预算
                      </Button>
                    </form>
                  ) : null}
                  {mgmt?.section === 'models' ? (
                    <form
                      data-news-form="model"
                      className="aihot-panel"
                      onSubmit={(e) => {
                        e.preventDefault();
                        props.onAihotAction?.('news-submit', {
                          form: 'model',
                          ...newsModelForm,
                        });
                      }}
                    >
                      <h3>任务模型映射</h3>
                      <label>
                        任务 capability
                        <input
                          name="capability"
                          required
                          value={newsModelForm.capability}
                          onChange={(e) =>
                            setNewsModelForm({
                              ...newsModelForm,
                              capability: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                      <label>
                        已注册模型标识（留空使用原默认）
                        <input
                          name="model"
                          value={newsModelForm.model}
                          onChange={(e) =>
                            setNewsModelForm({ ...newsModelForm, model: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        原因
                        <input
                          name="reason"
                          required
                          value={newsModelForm.reason}
                          onChange={(e) =>
                            setNewsModelForm({ ...newsModelForm, reason: e.currentTarget.value })
                          }
                        />
                      </label>
                      <Button type="submit" variant="primary">
                        保存映射
                      </Button>
                    </form>
                  ) : null}
                </>
              )}
            </GlassCard>
          </>
        )}
      </section>
    );
  }

  return (
    <section
      ref={pageRef}
      className={`aihot-page ${isHot ? 'aihot-hot' : isReadingDetail ? 'aihot-full-reading' : 'aihot-reports'}`}
      data-aihot-page={aihot.tab}
      aria-busy={Boolean(props.loading)}
    >
      <div className="aihot-module-bar">
        <nav aria-label="AIHOT 栏目">
          <a
            href="#/aihot/daily"
            data-aihot-tab="daily"
            aria-current={aihot.tab === 'daily' ? 'page' : undefined}
          >
            日报
          </a>
          <a
            href="#/aihot/weekly"
            data-aihot-tab="weekly"
            aria-current={aihot.tab === 'weekly' ? 'page' : undefined}
          >
            周报
          </a>
          <a
            href="#/aihot/monthly"
            data-aihot-tab="monthly"
            aria-current={aihot.tab === 'monthly' ? 'page' : undefined}
          >
            月报
          </a>
          <a
            href="#/aihot/hot"
            data-aihot-tab="hot"
            aria-current={isHot ? 'page' : undefined}
          >
            热点榜
          </a>
          <a
            href="#/aihot/archive"
            data-aihot-tab="archive"
            aria-current={aihot.tab === 'archive' ? 'page' : undefined}
          >
            归档
          </a>
        </nav>
        <div className="button-row">
          {aihot.canManage ? (
            <a href="#/aihot/manage" data-aihot-tab="manage">
              采编管理
            </a>
          ) : null}
          <Button
            size="sm"
            variant="ghost"
            data-aihot-refresh=""
            disabled={Boolean(props.loading)}
            onClick={() => props.onAihotAction?.('refresh')}
          >
            刷新
          </Button>
        </div>
      </div>

      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
      {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}

      {isReadingDetail && aihot.detail ? (
        <article className="aihot-detail">
          <header>
            <div className="aihot-detail-meta">
              <a href={sanitizeHref(aihot.backHash) || '#/aihot/daily'}>← 返回</a>
              {aihot.detail.meta ? <span>{aihot.detail.meta}</span> : null}
            </div>
            <h1>{aihot.detail.title}</h1>
            <div className="aihot-reading-actions">
              <Button
                size="sm"
                variant="secondary"
                data-aihot-brief={aihot.detail.id}
                onClick={() => props.onAihotAction?.('brief', { id: aihot.detail!.id })}
              >
                生成简报
              </Button>
              <Button
                size="sm"
                variant="primary"
                data-aihot-handoff={aihot.detail.id}
                onClick={() => props.onAihotAction?.('handoff', { id: aihot.detail!.id })}
              >
                交给研究会话
              </Button>
              {aihot.detail.kind === 'item' ? (
                <>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-aihot-copy="link"
                    onClick={() => props.onAihotAction?.('copy', { kind: 'link' })}
                  >
                    复制链接
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-aihot-copy="markdown"
                    onClick={() => props.onAihotAction?.('copy', { kind: 'markdown' })}
                  >
                    复制 Markdown
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-aihot-download=""
                    onClick={() => props.onAihotAction?.('download')}
                  >
                    导出 Markdown
                  </Button>
                </>
              ) : null}
            </div>
            {aihot.detail.actionNotice ? (
              <p role="status" className="muted small">
                {aihot.detail.actionNotice}
              </p>
            ) : null}
          </header>

          {aihot.detail.markdown ? (
            <section className="aihot-panel">
              <SafeMarkdown content={aihot.detail.markdown} />
            </section>
          ) : null}

          {aihot.detail.kind === 'item' ? (
            <section className="aihot-panel">
              <h2>继续了解事件</h2>
              <Button
                size="sm"
                variant="secondary"
                data-aihot-group=""
                disabled={Boolean(aihot.detail.groupLoading)}
                onClick={() => props.onAihotAction?.('load-group')}
              >
                {aihot.detail.groupLoading ? '正在读取…' : '查看同一新闻的全部来源'}
              </Button>
              {aihot.detail.groupError ? (
                <p role="alert" className="small">
                  {aihot.detail.groupError}
                </p>
              ) : null}
              {aihot.detail.groupReports?.length ? (
                <div className="aihot-group-reports">
                  {aihot.detail.groupReports.map((rep, idx) => {
                    const repUrl = sanitizeHref(rep.url);
                    return (
                      <article key={`${rep.title}-${idx}`} className="aihot-reading-row">
                        {rep.source ? <div className="aihot-detail-meta">{rep.source}</div> : null}
                        <h3>
                          {repUrl ? (
                            <a href={repUrl} {...safeExternalProps(repUrl)}>
                              {rep.title}
                            </a>
                          ) : (
                            rep.title
                          )}
                        </h3>
                      </article>
                    );
                  })}
                </div>
              ) : null}
            </section>
          ) : null}

          {aihot.detail.kind === 'story' ? (
            <section className="aihot-panel" id="aihot-story-reports">
              <h2>报道时间线</h2>
              <div className="aihot-reading-actions" aria-label="报道筛选">
                {(
                  [
                    ['all', '全部报道'],
                    ['official', '官方一手'],
                    ['selected', '精选报道'],
                  ] as const
                ).map(([filterKey, label]) => {
                  const active = (aihot.filter || 'all') === filterKey;
                  return (
                    <Button
                      key={filterKey}
                      size="sm"
                      variant={active ? 'primary' : 'ghost'}
                      pressed={active}
                      data-aihot-filter={filterKey}
                      onClick={() =>
                        props.onAihotAction?.('story-view', { filter: filterKey })
                      }
                    >
                      {label}
                    </Button>
                  );
                })}
                <Button
                  size="sm"
                  variant="ghost"
                  data-aihot-order={(aihot.order || 'desc') === 'desc' ? 'asc' : 'desc'}
                  onClick={() =>
                    props.onAihotAction?.('story-view', {
                      order: (aihot.order || 'desc') === 'desc' ? 'asc' : 'desc',
                    })
                  }
                >
                  {(aihot.order || 'desc') === 'desc' ? '最新在前 ↓' : '最早在前 ↑'}
                </Button>
              </div>
              {aihot.detail.items?.length ? (
                aihot.detail.items.map((row) => {
                  const itemHref = sanitizeHref(row.href);
                  return (
                    <article key={row.id} className="aihot-reading-row" data-aihot-item={row.id}>
                      <h3>
                        {itemHref ? (
                          <a href={itemHref} {...safeExternalProps(itemHref)}>
                            {row.title}
                          </a>
                        ) : (
                          row.title
                        )}
                      </h3>
                      {row.summary ? <p>{row.summary}</p> : null}
                    </article>
                  );
                })
              ) : (
                <p>这个筛选下没有报道。</p>
              )}
            </section>
          ) : aihot.detail.items?.length ? (
            <section className="aihot-panel">
              <h2>关联报道</h2>
              {aihot.detail.items.map((row) => {
                const itemHref = sanitizeHref(row.href);
                return (
                  <article key={row.id} className="aihot-reading-row" data-aihot-item={row.id}>
                    <h3>
                      {itemHref ? (
                        <a href={itemHref} {...safeExternalProps(itemHref)}>
                          {row.title}
                        </a>
                      ) : (
                        row.title
                      )}
                    </h3>
                    {row.summary ? <p>{row.summary}</p> : null}
                  </article>
                );
              })}
            </section>
          ) : null}
        </article>
      ) : null}

      {isHot ? (
        <div className="aihot-hot-page">
          <header className="aihot-hot-header">
            <div>
              <span className="aihot-live">● 实时热度</span>
              <h1>AI 热点榜</h1>
              <p>AI 圈讨论最多的 {hotEntries.length || 10} 件事</p>
            </div>
            <div className="button-row">
              <Button
                size="sm"
                variant="secondary"
                data-aihot-brief="hot"
                onClick={() => props.onAihotAction?.('brief', { id: 'hot' })}
              >
                生成热点简报
              </Button>
              <Button
                size="sm"
                variant="primary"
                data-aihot-handoff="hot"
                onClick={() => props.onAihotAction?.('handoff', { id: 'hot' })}
              >
                交给研究会话
              </Button>
            </div>
          </header>

          {hotEntries.length ? (
            <ol className="aihot-hot-list">
              {hotEntries.map((entry) => {
                const href = sanitizeHref(entry.href);
                const people = entry.participants || [];
                const total = entry.participantCount ?? people.length;
                return (
                  <li key={entry.id} className="aihot-hot-row" data-aihot-item={entry.id}>
                    <b className={`aihot-rank rank-${entry.rank}`}>
                      {String(entry.rank ?? 0).padStart(2, '0')}
                    </b>
                    <div>
                      <h3>
                        {href ? (
                          <a href={href} className="aihot-story-link">
                            {entry.title}
                          </a>
                        ) : (
                          entry.title
                        )}
                      </h3>
                      {entry.summary ? <p className="aihot-hot-summary">{entry.summary}</p> : null}
                    </div>
                    <details className="aihot-faces">
                      <summary aria-label={`${total}位参与者，查看名单`}>
                        {people.slice(0, 5).map((p, idx) => (
                          <span key={idx} className="aihot-face">
                            <b>{p.name.slice(0, 1) || '·'}</b>
                          </span>
                        ))}
                        {total > 5 ? <span className="aihot-face-more">+{total - 5}</span> : null}
                      </summary>
                      <div className="aihot-participants" role="region" aria-label={`第${entry.rank}名参与者名单`}>
                        <h4>参与者名单</h4>
                        <ul>
                          {people.map((p, idx) => (
                            <li key={idx}>
                              <span>{p.name}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    </details>
                    <div className="aihot-row-heat">
                      <strong>{entry.heat || '—'}</strong>
                    </div>
                  </li>
                );
              })}
            </ol>
          ) : (
            <StateView variant="empty" title="暂时没有热点" />
          )}
        </div>
      ) : null}

      {!isHot && !isReadingDetail ? (
        <div className="aihot-layout">
          <aside className="aihot-archive">
            <h2>往期</h2>
            <nav className="aihot-archive-scroll" aria-label="历史期次">
              {Object.entries(aihot.months || {}).map(([monthId, monthState]) => {
                const isMonthOpen = (aihot.openMonths || []).includes(monthId);
                return (
                  <details
                    key={monthId}
                    data-aihot-month={monthId}
                    open={isMonthOpen}
                    onToggle={(e) => {
                      const nextOpen = e.currentTarget.open;
                      if (nextOpen !== isMonthOpen) {
                        props.onAihotAction?.('toggle-month', {
                          month: monthId,
                          open: String(nextOpen),
                        });
                      }
                    }}
                  >
                    <summary>{monthId}</summary>
                    <ul>
                      {(monthState.items || []).map((ed) => (
                        <li key={ed.key}>
                          <a
                            href={`#/aihot/${aihot.kind}?date=${encodeURIComponent(ed.key)}`}
                            data-aihot-date={ed.key}
                            aria-current={ed.key === aihot.date ? 'date' : undefined}
                          >
                            {ed.title || ed.key}
                          </a>
                        </li>
                      ))}
                    </ul>
                    {monthState.loading ? (
                      <p role="status" className="small muted">
                        读取中…
                      </p>
                    ) : null}
                    {monthState.error ? (
                      <p role="alert" className="small">
                        {monthState.error}{' '}
                        <Button
                          size="sm"
                          variant="ghost"
                          data-aihot-month-retry={monthId}
                          onClick={() =>
                            props.onAihotAction?.('load-month', { month: monthId })
                          }
                        >
                          重试
                        </Button>
                      </p>
                    ) : null}
                  </details>
                );
              })}
            </nav>
          </aside>

          <div className="aihot-reading">
            {!isArchive ? (
              <div className="aihot-phone-bar">
                <Button
                  size="sm"
                  variant="secondary"
                  data-aihot-outline=""
                  onClick={() => setOutlineOpen(true)}
                >
                  ☷ 本期目录
                </Button>
              </div>
            ) : null}
            <nav className="aihot-recent" aria-label="最近期次">
              {(aihot.recentEditions || []).map((ed) => (
                <a
                  key={ed.key}
                  href={sanitizeHref(ed.href) || '#'}
                  data-aihot-date={ed.key}
                  aria-current={ed.active ? 'date' : undefined}
                >
                  {ed.label}
                </a>
              ))}
            </nav>

            {isArchive ? (
              <article className="aihot-paper aihot-archive-book">
                <div className="aihot-dateline">
                  <span>AIHOT · AI {aihot.kind === 'weekly' ? '周报' : aihot.kind === 'monthly' ? '月报' : '日报'}</span>
                  <span>共 {(aihot.editions || []).length} 期</span>
                </div>
                <h1>往期归档合订本</h1>
                {Object.keys(aihot.months || {}).length ? (
                  Object.entries(aihot.months || {}).map(([monthId, monthState]) => (
                    <section key={monthId} className="aihot-section" data-aihot-month={monthId}>
                      <h2>{monthId}</h2>
                      {monthState.loading ? (
                        <p role="status" className="small muted">
                          读取中…
                        </p>
                      ) : null}
                      {monthState.error ? (
                        <p role="alert" className="small">
                          {monthState.error}{' '}
                          <Button
                            size="sm"
                            variant="ghost"
                            data-aihot-month-retry={monthId}
                            onClick={() =>
                              props.onAihotAction?.('load-month', { month: monthId })
                            }
                          >
                            重试
                          </Button>
                        </p>
                      ) : null}
                      <ul className="aihot-book-grid">
                        {(monthState.items || []).map((ed) => (
                          <li key={ed.key}>
                            <a
                              href={`#/aihot/${aihot.kind}?date=${encodeURIComponent(ed.key)}`}
                              data-aihot-date={ed.key}
                              aria-current={ed.key === aihot.date ? 'date' : undefined}
                            >
                              <span className="aihot-day-mark">
                                <b>{ed.key}</b>
                              </span>
                              <span>{ed.title || ed.key}</span>
                            </a>
                          </li>
                        ))}
                      </ul>
                    </section>
                  ))
                ) : (aihot.editions || []).length ? (
                  <section className="aihot-section">
                    <h2>全部已发布期次</h2>
                    <ul className="aihot-book-grid">
                      {(aihot.editions || []).map((ed) => (
                        <li key={ed.key}>
                          <a
                            href={`#/aihot/${aihot.kind}?date=${encodeURIComponent(ed.key)}`}
                            data-aihot-date={ed.key}
                            aria-current={ed.key === aihot.date ? 'date' : undefined}
                          >
                            <span className="aihot-day-mark">
                              <b>{ed.key}</b>
                            </span>
                            <span>{ed.title || ed.key}</span>
                          </a>
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : (
                  <StateView variant="empty" title="暂无往期归档" />
                )}
              </article>
            ) : aihot.report ? (
              <article className="aihot-paper">
                <header className="aihot-masthead">
                  <div className="aihot-dateline">
                    <span>{aihot.report.key}</span>
                    <div className="button-row">
                      <Button
                        size="sm"
                        variant="secondary"
                        data-aihot-brief={aihot.report.key}
                        onClick={() =>
                          props.onAihotAction?.('brief', { id: aihot.report!.key })
                        }
                      >
                        生成期报简报
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        data-aihot-handoff={aihot.report.key}
                        onClick={() =>
                          props.onAihotAction?.('handoff', { id: aihot.report!.key })
                        }
                      >
                        交给研究会话
                      </Button>
                    </div>
                  </div>
                  <h1 id="aihot-report-start">{aihot.report.title}</h1>
                  {aihot.report.summary ? <p>{aihot.report.summary}</p> : null}
                </header>

                {outlinePages.map((page, pIdx) => (
                  <section key={page.id} id={page.id} className="aihot-section">
                    <div className="aihot-section-title">
                      <b>{String(pIdx + 1).padStart(2, '0')}</b>
                      <h2>{page.label}</h2>
                    </div>
                    <div className="aihot-story-grid">
                      {page.items.map((item) => {
                        const safeItemHref = sanitizeHref(item.href);
                        return (
                          <article key={item.id} className="aihot-story" data-aihot-item={item.id}>
                            <div className="aihot-story-meta">
                              <span>{item.source || 'AIHOT'}</span>
                            </div>
                            <h3>
                              {safeItemHref ? (
                                <a href={safeItemHref} {...safeExternalProps(safeItemHref)}>
                                  {item.title}
                                </a>
                              ) : (
                                item.title
                              )}
                            </h3>
                            {item.summary ? <p>{item.summary}</p> : null}
                          </article>
                        );
                      })}
                    </div>
                  </section>
                ))}

                {aihot.report.flashes?.length ? (
                  <section className="aihot-section" id="aihot-s-flash">
                    <div className="aihot-section-title">
                      <b>{String(outlinePages.length + 1).padStart(2, '0')}</b>
                      <h2>快讯</h2>
                    </div>
                    <ul className="aihot-flashes">
                      {aihot.report.flashes.map((fl) => (
                        <li key={fl.id} data-aihot-item={fl.id}>
                          <strong>{fl.title}</strong>
                          {fl.summary ? <p>{fl.summary}</p> : null}
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : null}
              </article>
            ) : (
              <StateView
                variant={props.loading ? 'loading' : 'empty'}
                title={props.loading ? '正在读取 AIHOT…' : '当前暂无可用期报'}
              />
            )}
          </div>
        </div>
      ) : null}

      <GlassModal
        title="本期目录"
        open={outlineOpen}
        onClose={() => setOutlineOpen(false)}
        className="aihot-outline-dialog"
      >
        <div className="aihot-outline-list">
          <button
            type="button"
            className="aihot-jump"
            onClick={() => {
              setOutlineOpen(false);
              document.getElementById('aihot-report-start')?.scrollIntoView({ behavior: 'smooth' });
            }}
          >
            头版
          </button>
          {outlinePages.map((p, idx) => (
            <button
              key={p.id}
              type="button"
              className="aihot-jump"
              onClick={() => {
                setOutlineOpen(false);
                document.getElementById(p.id)?.scrollIntoView({ behavior: 'smooth' });
              }}
            >
              {String(idx + 1).padStart(2, '0')} {p.label}
            </button>
          ))}
        </div>
      </GlassModal>

      <footer className="aihot-footer">
        <span>本机自主资讯库</span>
        <span>时间按北京时间显示 · 从自主材料重新起刊</span>
      </footer>
    </section>
  );
}

interface CalendarDaySummary {
  date: string;
  label: string;
  weekday: string;
  is_today: boolean;
  total: number;
  high_count: number;
  watchlist_count: number;
}

interface CalendarFeedItem {
  id: string;
  date: string;
  end_date: string | null;
  time_label: string;
  title: string;
  category: 'macro' | 'company' | 'exchange' | 'catalyst';
  category_label: string;
  region: string;
  region_label: string;
  currency: string;
  importance: 'high' | 'medium' | 'low';
  previous: string | null;
  forecast: string | null;
  actual: string | null;
  is_watchlist: boolean;
  stock_code: string;
  stock_name: string;
  source: string;
  source_url: string | null;
  summary: string;
  event_study_hint: string;
  days_until?: number;
}

interface CalendarFeedPayload {
  anchor_date: string;
  today: string;
  week_start: string;
  week_end: string;
  days: CalendarDaySummary[];
  items: CalendarFeedItem[];
  upcoming_highlights: CalendarFeedItem[];
  summary: {
    week_total: number;
    week_high: number;
    week_watchlist: number;
    total_loaded: number;
  };
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  retrieved_at?: string;
}

function shiftIsoDate(isoDate: string, deltaDays: number): string {
  const parsed = Date.parse(`${isoDate}T00:00:00Z`);
  if (Number.isNaN(parsed)) return isoDate;
  const next = new Date(parsed + deltaDays * 86400 * 1000);
  return next.toISOString().slice(0, 10);
}

function importanceStars(level: 'high' | 'medium' | 'low'): string {
  if (level === 'high') return '★★★';
  if (level === 'medium') return '★★';
  return '★';
}

function buildCalendarHarnessPrompt(item: CalendarFeedItem): string {
  const nums = [
    item.previous ? `前值 ${item.previous}` : '',
    item.forecast ? `预期 ${item.forecast}` : '',
    item.actual ? `公布值 ${item.actual}` : '',
  ]
    .filter(Boolean)
    .join(' / ');
  return [
    `请针对以下财经/公司日程事件开展事件研究预演（T-5 ~ T+20）：`,
    `事件名称：${item.title}`,
    `发生时间：${item.date}${item.end_date ? ` 至 ${item.end_date}` : ''} ${item.time_label}`,
    `地区与类别：${item.region_label} · ${item.category_label}（重要度：${item.importance}）`,
    nums ? `关键数值口径：${nums}` : '',
    item.stock_code ? `关联标的：${item.stock_name || ''} ${item.stock_code}` : '',
    `来源：${item.source}`,
    `\n请按机构买方事件研究框架输出：`,
    `1. 本次事件的核心预期差与可能情景（超预期 / 符合预期 / 不及预期）`,
    `2. 历史同类事件在 T-5 ~ T+20 窗口期对核心资产（权益/利率/汇率/对应个股）的典型传导路径与胜率规律`,
    `3. 事件前后最需要盯盘验证的 2~3 个领先信号与仓位风控建议`,
  ]
    .filter(Boolean)
    .join('\n');
}

function CalendarWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const [feed, setFeed] = useState<CalendarFeedPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [anchorDate, setAnchorDate] = useState<string>('');
  const [selectedDay, setSelectedDay] = useState<string>('week');
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [regionFilter, setRegionFilter] = useState<string>('all');
  const [highOnly, setHighOnly] = useState(false);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [showAdminLab, setShowAdminLab] = useState(false);

  const loadCalendar = async (opts?: { anchor?: string; refresh?: boolean }) => {
    const targetAnchor = opts?.anchor !== undefined ? opts.anchor : anchorDate;
    const qs = new URLSearchParams();
    if (targetAnchor) qs.set('anchor', targetAnchor);
    if (opts?.refresh) qs.set('refresh', 'true');
    const url = `/api/research/events/calendar-feed${qs.toString() ? `?${qs.toString()}` : ''}`;
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(url, { headers: { Accept: 'application/json' } });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as CalendarFeedPayload;
      setFeed(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : '事件日历加载失败，请稍后重试。');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadCalendar({ anchor: anchorDate, refresh: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [anchorDate]);

  const filteredItems = useMemo(() => {
    const raw = feed?.items || [];
    const kw = keyword.trim().toLowerCase();
    return raw.filter((item) => {
      if (selectedDay !== 'week' && item.date !== selectedDay) return false;
      if (categoryFilter !== 'all' && item.category !== categoryFilter) return false;
      if (regionFilter !== 'all' && item.region !== regionFilter) return false;
      if (highOnly && item.importance !== 'high') return false;
      if (watchlistOnly && !item.is_watchlist) return false;
      if (kw) {
        const hay = `${item.title} ${item.region_label} ${item.category_label} ${item.stock_code} ${item.stock_name} ${item.source} ${item.summary}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [feed?.items, selectedDay, categoryFilter, regionFilter, highOnly, watchlistOnly, keyword]);

  const groupedByDate = useMemo(() => {
    const map = new Map<string, CalendarFeedItem[]>();
    for (const item of filteredItems) {
      const list = map.get(item.date) || [];
      list.push(item);
      map.set(item.date, list);
    }
    return [...map.entries()];
  }, [filteredItems]);

  const dayMetaByDate = useMemo(() => {
    const m = new Map<string, CalendarDaySummary>();
    for (const d of feed?.days || []) m.set(d.date, d);
    return m;
  }, [feed?.days]);

  const selectedItem = useMemo(() => {
    if (!selectedItemId) return null;
    const all = [...(feed?.items || []), ...(feed?.upcoming_highlights || [])];
    return all.find((x) => x.id === selectedItemId) || null;
  }, [feed?.items, feed?.upcoming_highlights, selectedItemId]);

  const triggerCalendarHarness = (item: CalendarFeedItem) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(item.category === 'macro' ? '宏观' : item.title),
          prompt: buildCalendarHarnessPrompt(item),
          statusMessage: `已带入日程事件「${item.title}」到 Harness 预演事件影响（未自动发送）`,
        },
      }),
    );
  };

  const shiftWeek = (deltaDays: number) => {
    const base = feed?.anchor_date || anchorDate || new Date().toISOString().slice(0, 10);
    setSelectedDay('week');
    setSelectedItemId(null);
    setAnchorDate(shiftIsoDate(base, deltaDays));
  };

  const resetToToday = () => {
    setSelectedDay('week');
    setSelectedItemId(null);
    setAnchorDate('');
  };

  const regionPills = [
    ['all', '全部地区'],
    ['US', '美国'],
    ['CN', '中国'],
    ['EU', '欧元区'],
    ['JP', '日本'],
    ['GB', '英国'],
    ['HK', '中国香港'],
  ] as const;

  const categoryPills = [
    ['all', '全部事件'],
    ['macro', '宏观与央行'],
    ['company', '公司大事'],
    ['exchange', '交易日历'],
  ] as const;

  return (
    <section className="intel-page rwb-cal-page" data-calendar-workspace="true" data-event-timeline="true">
      <IntelNavStrip tabs={props.navTabs} />

      <div className="rwb-wl-subnav">
        <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll">
          <button type="button" className="rwb-wl-text-toggle" onClick={() => shiftWeek(-7)}>
            ← 上一周
          </button>
          <button type="button" className="rwb-wl-subnav-tab is-active" onClick={resetToToday}>
            本周
          </button>
          <button type="button" className="rwb-wl-text-toggle" onClick={() => shiftWeek(7)}>
            下一周 →
          </button>
          {feed ? (
            <span className="rwb-cal-week-range">
              {feed.week_start} 至 {feed.week_end} · {feed.summary.week_total} 项（高重要度{' '}
              {feed.summary.week_high}）
            </span>
          ) : null}
        </div>
        <div className="rwb-wl-subnav-right">
          <IntelSearchBox
            scope="calendar"
            value={keyword}
            ariaLabel="搜索事件名称或标的"
            placeholder="搜索宏观指标 / 央行会议 / 标的…"
            onChange={(next) => setKeyword(next)}
          />
          <RefreshButton
            iconOnly
            size="md"
            loading={loading}
            aria-label={loading ? '正在刷新事件日历' : '刷新事件日历'}
            title="刷新事件日历"
            onClick={() => void loadCalendar({ anchor: anchorDate, refresh: true })}
          />
          <button
            type="button"
            className={`rwb-wl-text-toggle${showAdminLab ? ' is-active' : ''}`}
            onClick={() => setShowAdminLab((v) => !v)}
          >
            {showAdminLab ? '收起治理台' : '治理台'}
          </button>
        </div>
      </div>

      <div className="rwb-cal-week-strip" role="tablist" aria-label="本周7日事件分布">
        <button
          type="button"
          role="tab"
          aria-selected={selectedDay === 'week'}
          className={`rwb-cal-day-card is-week-all${selectedDay === 'week' ? ' active' : ''}`}
          onClick={() => setSelectedDay('week')}
        >
          <span className="rwb-cal-day-wk">整周视图</span>
          {loading && !feed ? (
            <>
              <span className="rwb-skel rwb-skel-badge is-short" aria-hidden="true" />
              <span className="rwb-skel rwb-skel-clock" aria-hidden="true" />
            </>
          ) : (
            <>
              <strong className="rwb-cal-day-num">{feed?.summary.week_total ?? 0}</strong>
              <span className="rwb-cal-day-sub">
                高重要度 {feed?.summary.week_high ?? 0}
              </span>
            </>
          )}
        </button>
        {loading && !feed
          ? [0, 1, 2, 3, 4, 5, 6].map((idx) => (
              <div key={idx} className="rwb-cal-day-card is-skel" aria-hidden="true">
                <span className="rwb-skel rwb-skel-clock" />
                <span className="rwb-skel rwb-skel-badge is-short" />
                <span className="rwb-skel rwb-skel-clock" />
              </div>
            ))
          : (feed?.days || []).map((d) => (
          <button
            key={d.date}
            type="button"
            role="tab"
            aria-selected={selectedDay === d.date}
            className={`rwb-cal-day-card${selectedDay === d.date ? ' active' : ''}${d.is_today ? ' is-today' : ''}`}
            onClick={() => setSelectedDay(d.date)}
          >
            <div className="rwb-cal-day-top">
              <span className="rwb-cal-day-wk">{d.weekday}</span>
              {d.is_today ? <span className="rwb-cal-today-tag">今日</span> : null}
            </div>
            <strong className="rwb-cal-day-date">{d.label}</strong>
            <div className="rwb-cal-day-badges">
              <span className="rwb-cal-count-pill">{d.total} 项</span>
              {d.high_count > 0 ? (
                <span className="rwb-cal-high-dot" title={`高重要度 ${d.high_count} 项`}>
                  ★{d.high_count}
                </span>
              ) : null}
              {d.watchlist_count > 0 ? (
                <span className="rwb-cal-wl-dot" title={`自选相关 ${d.watchlist_count} 项`}>
                  自选{d.watchlist_count}
                </span>
              ) : null}
            </div>
          </button>
        ))}
      </div>

      <div className="rwb-cal-filters">
        <div className="rwb-res-filter-pills" role="group" aria-label="事件类型">
          {categoryPills.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`rwb-res-pill${categoryFilter === key ? ' active' : ''}`}
              onClick={() => setCategoryFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="rwb-res-filter-pills" role="group" aria-label="国家地区">
          {regionPills.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`rwb-res-pill${regionFilter === key ? ' active' : ''}`}
              onClick={() => setRegionFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="rwb-cal-filter-right">
          <button
            type="button"
            className={`rwb-intel-tab${highOnly ? ' is-active' : ''}`}
            onClick={() => setHighOnly((v) => !v)}
          >
            ★★★ 高重要度
          </button>
          <button
            type="button"
            className={`rwb-wl-subnav-tab${watchlistOnly ? ' is-active' : ''}`}
            onClick={() => setWatchlistOnly((v) => !v)}
          >
            自选相关
          </button>
        </div>
      </div>

      {error ? <StatusBanner tone="danger">事件日历拉取失败：{error}</StatusBanner> : null}

      <div className="rwb-cal-split">
        <div className="rwb-cal-agenda">
          {loading && !feed ? (
            <div className="rwb-cal-skel-wrap" role="status" aria-label="正在加载事件日历">
              {[0, 1].map((g) => (
                <div key={g} className="rwb-cal-skel-group" aria-hidden="true">
                  <div className="rwb-cal-day-group-head">
                    <span className="rwb-skel rwb-skel-badge" />
                    <span className="rwb-skel rwb-skel-clock" />
                  </div>
                  <div className="rwb-skel-table">
                    {[0, 1, 2, 3].map((row) => (
                      <div key={row} className="rwb-skel-table-row">
                        <span className="rwb-skel-bar is-col-sm" />
                        <span className="rwb-skel-bar is-col-md" />
                        <span className={`rwb-skel-bar is-col-lg is-w${(row % 3) + 1}`} />
                        <span className="rwb-skel-bar is-col-sm" />
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : groupedByDate.length === 0 ? (
            <div className="rwb-res-empty">
              <p>当前日期与筛选条件下暂无日程事件；可切换「整周视图」或前后周浏览。</p>
              {selectedDay !== 'week' || highOnly || watchlistOnly || regionFilter !== 'all' ? (
                <Button
                  variant="secondary"
                  onClick={() => {
                    setSelectedDay('week');
                    setCategoryFilter('all');
                    setRegionFilter('all');
                    setHighOnly(false);
                    setWatchlistOnly(false);
                    setKeyword('');
                  }}
                >
                  重置筛选
                </Button>
              ) : null}
            </div>
          ) : (
            groupedByDate.map(([dayIso, dayItems]) => {
              const meta = dayMetaByDate.get(dayIso);
              return (
                <section key={dayIso} className="rwb-cal-day-group">
                  <header className="rwb-cal-day-group-head">
                    <h3>
                      {dayIso} {meta?.weekday || ''}
                      {meta?.is_today ? <span className="rwb-cal-today-tag">今日</span> : null}
                    </h3>
                    <span className="muted small">{dayItems.length} 项日程</span>
                  </header>
                  <div className="rwb-cal-table-wrap">
                    <table className="rwb-cal-table">
                      <thead>
                        <tr>
                          <th>时间(北京)</th>
                          <th>地区</th>
                          <th>重要度</th>
                          <th>事件与标的</th>
                          <th className="is-num">前值</th>
                          <th className="is-num">预期</th>
                          <th className="is-num">公布值</th>
                        </tr>
                      </thead>
                      <tbody>
                        {dayItems.map((item) => {
                          const isSelected = selectedItemId === item.id;
                          return (
                            <tr
                              key={item.id}
                              className={`rwb-cal-row${isSelected ? ' is-selected' : ''}`}
                              onClick={() => setSelectedItemId(item.id)}
                            >
                              <td className="rwb-cal-cell-time">{item.time_label}</td>
                              <td className="rwb-cal-cell-region">
                                <span className="rwb-cal-region-tag">{item.region_label}</span>
                              </td>
                              <td>
                                <span className={`rwb-cal-imp is-${item.importance}`}>
                                  {importanceStars(item.importance)}
                                </span>
                              </td>
                              <td className="rwb-cal-cell-title">
                                <div className="rwb-cal-title-main">{item.title}</div>
                                <div className="rwb-cal-title-sub">
                                  <span>{item.category_label}</span>
                                  {item.is_watchlist ? (
                                    <span className="rwb-res-wl-badge">⭐ 自选</span>
                                  ) : null}
                                  {item.stock_code ? (
                                    <a
                                      href={`#/assets?asset=${encodeURIComponent(item.stock_code)}`}
                                      className="rwb-res-stock-link"
                                      onClick={(e) => e.stopPropagation()}
                                    >
                                      {item.stock_code}
                                    </a>
                                  ) : null}
                                </div>
                              </td>
                              <td className="is-num">{item.previous || '—'}</td>
                              <td className="is-num">{item.forecast || '—'}</td>
                              <td className="is-num">{item.actual || '—'}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              );
            })
          )}
        </div>

        <aside className="rwb-cal-detail-pane" aria-label="事件影响与历史回测联动">
          {!selectedItem ? (
            <div className="rwb-cal-upcoming">
              <div className="rwb-res-featured-head">
                <div>
                  <span className="eyebrow">UPCOMING CATALYSTS</span>
                  <h2>未来 60 天重磅日程</h2>
                </div>
                <span className="muted small">点击任意行查看影响与回测</span>
              </div>
              {loading && !feed ? (
                <div className="rwb-news-skeleton-list" aria-hidden="true">
                  {[0, 1, 2, 3, 4].map((idx) => (
                    <div key={idx} className="rwb-news-skeleton-card">
                      <div className="rwb-news-skeleton-meta">
                        <span className="rwb-skel rwb-skel-badge is-short" />
                        <span className="rwb-skel rwb-skel-clock" />
                      </div>
                      <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                      <div className="rwb-skel rwb-skel-line is-short" />
                    </div>
                  ))}
                </div>
              ) : feed?.upcoming_highlights?.length ? (
                <ul className="rwb-cal-upcoming-list">
                  {feed.upcoming_highlights.map((item) => (
                    <li
                      key={item.id}
                      className="rwb-cal-upcoming-item"
                      onClick={() => setSelectedItemId(item.id)}
                    >
                      <div className="rwb-cal-upcoming-top">
                        <span className={`rwb-cal-imp is-${item.importance}`}>
                          {importanceStars(item.importance)}
                        </span>
                        <span className="rwb-cal-region-tag">{item.region_label}</span>
                        <span className="rwb-cal-countdown">
                          {item.days_until === 0 ? '今日' : `${item.days_until} 天后`}
                        </span>
                      </div>
                      <h4>{item.title}</h4>
                      <span className="muted small">
                        {item.date} · {item.time_label} · {item.source}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="rwb-res-empty">暂无未来 60 天高重要度日程。</div>
              )}
              <div className="rwb-cal-study-box">
                <h4>事件研究实验室（T-5 ~ T+20）</h4>
                <p className="muted small">
                  需要将宏观议息、CPI 或公司公告冻结为样本并检验历史窗口胜率与异常收益，可直接前往事件回测实验室。
                </p>
                <a className="rwb-res-ext-link" href="#/simulation/events">
                  打开事件与日历研究 ↗
                </a>
              </div>
            </div>
          ) : (
            <article className="rwb-cal-detail">
              <div className="rwb-res-reader-nav">
                <button
                  type="button"
                  className="rwb-res-text-btn"
                  onClick={() => setSelectedItemId(null)}
                >
                  ← 返回重磅日程倒计时
                </button>
                <span className={`rwb-cal-imp is-${selectedItem.importance}`}>
                  {importanceStars(selectedItem.importance)}
                </span>
              </div>
              <h2 className="rwb-res-reader-title">{selectedItem.title}</h2>
              <div className="rwb-res-reader-meta">
                <span>
                  {selectedItem.date}
                  {selectedItem.end_date ? ` 至 ${selectedItem.end_date}` : ''} {selectedItem.time_label}
                </span>
                <span>{selectedItem.region_label}</span>
                <span>{selectedItem.category_label}</span>
              </div>

              {selectedItem.previous || selectedItem.forecast || selectedItem.actual ? (
                <dl className="rwb-cal-num-grid">
                  <div>
                    <dt>前值</dt>
                    <dd>{selectedItem.previous || '—'}</dd>
                  </div>
                  <div>
                    <dt>市场预期</dt>
                    <dd>{selectedItem.forecast || '—'}</dd>
                  </div>
                  <div>
                    <dt>公布值</dt>
                    <dd>{selectedItem.actual || '待公布'}</dd>
                  </div>
                </dl>
              ) : null}

              <div className="rwb-res-summary-box">
                <span className="rwb-res-summary-label">事件摘要与来源</span>
                <p>{selectedItem.summary}</p>
                <p className="muted small">来源：{selectedItem.source}</p>
              </div>

              <div className="rwb-cal-study-box">
                <h4>历史事件回测与预演（T-5 ~ T+20）</h4>
                <p className="muted small">{selectedItem.event_study_hint}</p>
                <div className="rwb-cal-detail-actions">
                  <Button
                    variant="primary"
                    onClick={() => triggerCalendarHarness(selectedItem)}
                  >
                    ✨ 带入 Harness 预演事件影响
                  </Button>
                  <a className="rwb-res-ext-link" href="#/simulation/events">
                    进入事件回测实验室 ↗
                  </a>
                  {selectedItem.stock_code ? (
                    <a
                      className="rwb-res-ext-link"
                      href={`#/assets?asset=${encodeURIComponent(selectedItem.stock_code)}`}
                    >
                      查看 {selectedItem.stock_code} 资产页 ↗
                    </a>
                  ) : null}
                  {(() => {
                    const href = sanitizeHref(selectedItem.source_url || undefined);
                    return href ? (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rwb-res-ext-link"
                      >
                        官方/原始日程 ↗
                      </a>
                    ) : null;
                  })()}
                </div>
              </div>
            </article>
          )}
        </aside>
      </div>

      {showAdminLab ? (
        <div className="rwb-res-advanced-panel">
          <div className="rwb-res-advanced-head">
            <div>
              <h2>事件治理、源同步与冻结研究台（EventLab）</h2>
              <p className="muted small">
                用于导入交易所休市安排、管理官方抓取计划、人工确认候选事件并冻结正式回测样本。
              </p>
            </div>
          </div>
          <GlassSurface elevation="base" className="rwb-intel-timeline-host">
            {props.eventLab ? (
              <EventLabSection {...props.eventLab} />
            ) : (
              <StateView variant="loading" layout="table" title="事件时间线加载中" />
            )}
          </GlassSurface>
        </div>
      ) : null}
    </section>
  );
}

export function IntelWorkspace(props: IntelWorkspaceProps) {
  const headingId = useId();
  const topNotices = useMemo(() => props.notices || [], [props.notices]);

  return (
    <div className="rwb-intel-workspace" data-rwb-react-intel="true" aria-labelledby={headingId}>
      <span id={headingId} className="sr-only">
        {props.title || '研究情报'}
      </span>

      {topNotices.length ? (
        <div className="rwb-intel-notices">
          {topNotices.map((n, idx) => (
            <StatusBanner key={n.id || `intel-notice-${idx}`} tone={toTone(n.tone)}>
              {n.text}
            </StatusBanner>
          ))}
        </div>
      ) : null}

      {props.view === 'intel' ? <IntelFeedView props={props} /> : null}
      {props.view === 'discovery' ? <DiscoveryWorkspaceView props={props} /> : null}
      {props.view === 'hot' ? <HotWorkspaceView props={props} /> : null}
      {props.view === 'dossiers' ? <DossierWorkspaceView props={props} /> : null}
      {props.view === 'timeline' ? <CalendarWorkspaceView props={props} /> : null}
      {props.view === 'search' ? <SearchWorkspaceView props={props} /> : null}
      {props.view === 'aihot' ? <AihotWorkspaceView props={props} /> : null}
    </div>
  );
}
