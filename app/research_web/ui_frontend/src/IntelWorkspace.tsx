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
  ToggleSwitch,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, SafeMarkdown, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  DiscoveryMaterialItem,
  DiscoveryThemeItem,
  DossierDetailModel,
  HotEventCardModel,
  HotEventDetailModel,
  HotInsightBriefing,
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
const LOGIC_INTAKE_HANDOFF_KEY = 'rwb.logic.intake_handoff.v1';

interface LogicIntakeHandoffPayload {
  title: string;
  text: string;
  source_label?: string;
  evidence_tier?: 'L0' | 'L1' | 'L2';
  doc_date?: string;
  target_symbol?: string;
  target_theme_slug?: string;
  origin_href?: string;
}

function normalizeLogicIntakeDate(raw?: string | null): string {
  const s = String(raw || '').trim();
  const matched = s.match(/(\d{4}-\d{2}-\d{2})/);
  return matched ? matched[1] : new Date().toISOString().slice(0, 10);
}

function handoffToLogicIntake(payload: LogicIntakeHandoffPayload): void {
  if (typeof window === 'undefined') return;
  const title = String(payload.title || '').trim();
  const text = String(payload.text || title || '').trim();
  const record = {
    title,
    text,
    source_label: String(payload.source_label || '').trim() || undefined,
    evidence_tier: payload.evidence_tier || 'L2',
    doc_date: normalizeLogicIntakeDate(payload.doc_date),
    target_symbol: String(payload.target_symbol || '').trim() || undefined,
    ...(payload.target_theme_slug ? { target_theme_slug: payload.target_theme_slug } : {}),
    origin_href: window.location.hash || '#/intel',
  };
  try {
    window.sessionStorage.setItem(LOGIC_INTAKE_HANDOFF_KEY, JSON.stringify(record));
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
  notifyToast(`已送入逻辑拆解：「${title.slice(0, 22) || '情报内容'}」`, { tone: 'info' });
  window.location.hash = '#/frameworks?intake=1';
}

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
  onSubmit,
}: {
  scope: IntelSearchScope;
  id?: string;
  value: string;
  placeholder: string;
  ariaLabel: string;
  dataDiscoveryQuery?: boolean;
  onChange: (nextValue: string) => void;
  onSubmit?: (term: string) => void;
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
    onSubmit?.(term);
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
              e.preventDefault();
              commitTerm(value);
              onSubmit?.(value);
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
            data-logic-intake-handoff={detail.id}
            onClick={() => {
              const bodyParts = [
                detail.summary,
                detail.explanation,
                detail.fullContentMarkdown,
                ...(detail.articles || []).slice(0, 3).map((a) => a.content || a.originalContent || ''),
              ]
                .map((p) => String(p || '').trim())
                .filter(Boolean);
              handoffToLogicIntake({
                title: detail.title,
                text: bodyParts.join('\n\n') || detail.title,
                source_label:
                  detail.sourceLabel ||
                  detail.metaTags?.[0] ||
                  (detail.kind === 'report' ? '研报详情' : '事件情报'),
                evidence_tier: 'L2',
                doc_date: detail.timeLabel,
              });
            }}
          >
            <ShellIcon name="layers" />
            <span>送入逻辑拆解</span>
          </Button>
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

const NEWS_SECTOR_SHORT_LABEL: Record<string, string> = {
  宏观经济: '宏观',
  地缘与政策: '地缘',
  策略研究: '策略',
  大科技: '科技',
  制造与新能源: '制造',
  大消费: '消费',
  医药保健: '医药',
  能源与基建: '能源',
  金融与地产: '金融',
};

const OPINION_NOISE_TAGS = new Set([
  '新媒体',
  '行业研究及资讯',
  '商业资讯',
  '行业资讯',
  '综合资讯',
  '其他',
]);

function shortSectorLabel(sec: string): string {
  return NEWS_SECTOR_SHORT_LABEL[sec] || sec;
}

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

interface OpinionThemeMatch {
  id: string;
  rank?: string;
  name: string;
  return_5d?: number | null;
}

interface OpinionItem {
  id: string;
  kind: string;
  kind_label: string;
  title: string;
  summary: string;
  author: string;
  broker?: string | null;
  source_tag?: string | null;
  doc_category?: string | null;
  industry?: string | null;
  stock_code?: string | null;
  stock_name?: string | null;
  asset_codes?: string[];
  pages?: number | null;
  has_pdf?: boolean;
  attach_obj_id?: string | null;
  sentiment?: string | null;
  tags?: string[];
  published_at?: string | null;
  sector: string;
  url?: string | null;
  matched_themes?: OpinionThemeMatch[];
  detail_kind?: string | null;
  detail_id?: string | null;
  has_detail?: boolean;
}

interface OpinionDetailSpeaker {
  speaker?: string;
  name?: string;
  role?: string;
  org?: string;
  summary?: string;
  content?: string;
}

interface OpinionDetailAnalyst {
  name?: string;
  broker?: string;
  industry?: string;
}

interface OpinionDetailAttachment {
  attach_obj_id?: string;
  filename?: string;
  file_type?: string;
  name?: string;
  title?: string;
  pages?: number | null;
  size_bytes?: number | null;
  size?: string | number | null;
  size_label?: string | null;
  created_at?: string | null;
}

function formatByteSize(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return '';
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

interface OpinionDetail {
  status: string;
  kind: string;
  id: string;
  title: string;
  original_title?: string | null;
  author?: string;
  broker?: string | null;
  industry?: string | null;
  stock_code?: string | null;
  stock_name?: string | null;
  rating?: string | null;
  has_read_right?: boolean | null;
  has_download_right?: boolean | null;
  published_at?: string | null;
  duration?: string | null;
  summary?: string | null;
  content?: string | null;
  speakers?: OpinionDetailSpeaker[];
  qa?: string | null;
  entities?: string[];
  analysts?: OpinionDetailAnalyst[];
  attachments?: OpinionDetailAttachment[];
  attach_obj_id?: string | null;
  has_pdf?: boolean;
  url?: string | null;
  note?: string;
}

function formatOpinionClock(raw?: string | null, fullDate = false): string {
  const trimmed = String(raw || '').trim();
  if (!trimmed) return '时间待核实';
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return trimmed;

  let candidate = trimmed;
  if (/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?$/.test(candidate)) {
    candidate = `${candidate.replace(' ', 'T')}+08:00`;
  }
  const parsed = Date.parse(candidate);
  if (!Number.isFinite(parsed)) return '时间待核实';

  const date = new Date(parsed);
  const fmtParts = (d: Date) => {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Shanghai',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(d);
    const get = (t: string) => parts.find((p) => p.type === t)?.value || '00';
    return {
      year: get('year'),
      month: get('month'),
      day: get('day'),
      hour: get('hour'),
      minute: get('minute'),
    };
  };

  const p = fmtParts(date);
  if (fullDate) {
    return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
  }
  const nowP = fmtParts(new Date());
  const sameDay = p.year === nowP.year && p.month === nowP.month && p.day === nowP.day;
  return sameDay ? `${p.hour}:${p.minute}` : `${p.month}-${p.day} ${p.hour}:${p.minute}`;
}

function matchOpinionWatchlist(
  op: OpinionItem,
  watchlistItems: Array<{ asset: string; name: string }>,
): Array<{ asset: string; name: string }> {
  if (!watchlistItems.length) return [];
  const assetSet = new Set((op.asset_codes || []).map((a) => a.toUpperCase()));
  if (op.stock_code) assetSet.add(op.stock_code.toUpperCase());
  const stockCodeUpper = String(op.stock_code || '').toUpperCase();
  const stockNameLower = String(op.stock_name || '').trim().toLowerCase();
  const text = `${op.title || ''} ${op.summary || ''} ${stockNameLower}`.toLowerCase();
  const matched: Array<{ asset: string; name: string }> = [];
  for (const w of watchlistItems) {
    const code = w.asset.toUpperCase();
    const baseDigits = code.split('.')[0];
    const name = (w.name || '').trim();
    const hit =
      assetSet.has(code) ||
      (baseDigits.length >= 4 && stockCodeUpper === baseDigits) ||
      (baseDigits.length >= 4 && text.includes(baseDigits.toLowerCase())) ||
      (name.length >= 2 &&
        name.toLowerCase() !== code.toLowerCase() &&
        (stockNameLower === name.toLowerCase() || text.includes(name.toLowerCase())));
    if (hit) matched.push(w);
  }
  return matched;
}

function buildOpinionHarnessPrompt(op: OpinionItem, detail?: OpinionDetail | null): string {
  const sourceParts = [op.author, op.broker && op.broker !== op.author ? op.broker : '']
    .filter(Boolean)
    .join(' · ');
  const excerptRaw = (detail?.content || detail?.summary || op.summary || '').trim();
  const excerpt = excerptRaw.length > 1500 ? `${excerptRaw.slice(0, 1500)}…` : excerptRaw;
  const stockHint =
    op.stock_name || op.stock_code
      ? `${op.stock_name || ''}${op.stock_code ? ` (${op.stock_code})` : ''}`.trim()
      : '';
  const lines = [
    `请对机构观点「${op.title}」（类型：${op.kind_label}，来源：${sourceParts || '投研机构'}）做买方增量拆解与证伪核验：`,
  ];
  if (stockHint) lines.push(`- 关联标的：${stockHint}`);
  if (op.industry || op.sector) lines.push(`- 行业/板块：${op.industry || op.sector}`);
  if (detail?.rating) lines.push(`- 机构评级：${detail.rating}`);
  if (excerpt) lines.push(`\n正文/摘要参考：\n${excerpt}`);
  return lines.join('\n');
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

const WIRE_LEAD_RE =
  /^(?:(?:财联社|格隆汇|界面新闻|智通财经|华尔街见闻|证券时报|中证报|上海证券报|第一财经|每经AI快讯|金十数据|新华财经|央视新闻)\s*(?:\d{1,2}月\d{1,2}日)?\s*(?:电|讯|消息)?[，,：:丨|\s]*)+/;

function stripLeadingDuplicateTitle(title?: string, body?: string): string {
  let cleanBody = (body || '').trim();
  if (!cleanBody) return '';
  const bracketMatch = cleanBody.match(/^【([^】]{1,140})】\s*/);
  if (bracketMatch) {
    const normalize = (s: string) =>
      s.replace(/[\s【】[\]「」『』""''，。！？、：；,.!?:;—\-·()（）]/g, '').toLowerCase();
    const nt = normalize(title || '');
    const nb = normalize(bracketMatch[1]);
    if (nt && nb && (nt === nb || nt.includes(nb) || nb.includes(nt))) {
      cleanBody = cleanBody.slice(bracketMatch[0].length).trim();
    }
  }
  cleanBody = cleanBody.replace(WIRE_LEAD_RE, '').trim();
  return cleanBody;
}

function cleanNewsExcerpt(title?: string, body?: string): string {
  const stripped = stripLeadingDuplicateTitle(title, body);
  if (!stripped || isRedundantNewsBody(title, stripped)) return '';
  return stripped;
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
  const [discoveryMode, setDiscoveryMode] = useState<'flash' | 'opinions'>('flash');
  const [opinionKindFilter, setOpinionKindFilter] = useState<'all' | 'wechat' | 'meeting' | 'report'>('all');
  const [opinionsLoading, setOpinionsLoading] = useState(false);
  const [opinionsError, setOpinionsError] = useState('');
  const [opinionsData, setOpinionsData] = useState<{
    status: string;
    quiet_hours: boolean;
    stale: boolean;
    status_message: string;
    retrieved_at?: string;
    count?: number;
    counts?: Record<string, number>;
    items: OpinionItem[];
  } | null>(null);
  const [selectedOpinion, setSelectedOpinion] = useState<OpinionItem | null>(null);
  const [opinionDetail, setOpinionDetail] = useState<OpinionDetail | null>(null);
  const [opinionDetailLoading, setOpinionDetailLoading] = useState(false);
  const [opinionDetailError, setOpinionDetailError] = useState('');
  const opinionDrawerRef = useRef<HTMLElement>(null);
  const opinionOpenerRef = useRef<HTMLElement | null>(null);
  const wasOpinionDrawerOpenRef = useRef(false);
  const opinionDetailAbortRef = useRef<AbortController | null>(null);
  const opinionDetailReqGenRef = useRef(0);
  const [readerOpen, setReaderOpen] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [visibleLimit, setVisibleLimit] = useState(30);
  const loadMoreRef = useRef<HTMLDivElement | null>(null);
  const isDrawerOpen = Boolean(discovery?.drawer);

  const loadOpinions = (forceRefresh = false) => {
    setOpinionsLoading(true);
    setOpinionsError('');
    void fetch(`/api/research/discovery/opinions?refresh=${forceRefresh ? 'true' : 'false'}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((json) => {
        setOpinionsData(json);
      })
      .catch(() => {
        setOpinionsError('机构观点加载失败，请稍后重试。');
      })
      .finally(() => {
        setOpinionsLoading(false);
      });
  };

  const closeOpinionDetail = () => {
    opinionDetailAbortRef.current?.abort();
    opinionDetailAbortRef.current = null;
    opinionDetailReqGenRef.current += 1;
    setSelectedOpinion(null);
    setOpinionDetail(null);
    setOpinionDetailLoading(false);
    setOpinionDetailError('');
  };

  const openOpinionDetail = (op: OpinionItem) => {
    opinionDetailAbortRef.current?.abort();
    const controller = new AbortController();
    opinionDetailAbortRef.current = controller;
    const reqGen = ++opinionDetailReqGenRef.current;

    setSelectedOpinion(op);
    setOpinionDetail(null);
    setOpinionDetailError('');

    if (op.has_detail === false) {
      setOpinionDetailLoading(false);
      return;
    }

    const detailId = op.detail_id || op.id;
    setOpinionDetailLoading(true);
    void fetch(
      `/api/research/discovery/opinions/detail?kind=${encodeURIComponent(op.kind)}&id=${encodeURIComponent(detailId)}`,
      {
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
        signal: controller.signal,
      },
    )
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((json: OpinionDetail) => {
        if (opinionDetailReqGenRef.current !== reqGen) return;
        setOpinionDetail(json);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || opinionDetailReqGenRef.current !== reqGen) return;
        const msg = err instanceof Error && err.message ? err.message : '读取失败';
        setOpinionDetailError(`详情读取失败（${msg}），可重试或直接打开原文链接。`);
      })
      .finally(() => {
        if (opinionDetailReqGenRef.current === reqGen) {
          setOpinionDetailLoading(false);
        }
      });
  };

  useEffect(() => {
    if (discoveryMode === 'opinions' && !opinionsData && !opinionsLoading) {
      loadOpinions(false);
    }
  }, [discoveryMode, opinionsData, opinionsLoading]);

  useEffect(() => {
    if (discoveryMode === 'opinions' && selectedGroup === '__priority__') {
      setSelectedGroup('全部');
    }
  }, [discoveryMode, selectedGroup]);

  useEffect(() => {
    if (isDrawerOpen) {
      setReaderOpen(false);
      closeOpinionDetail();
    }
  }, [isDrawerOpen]);

  useEffect(() => {
    if (discoveryMode !== 'opinions') {
      closeOpinionDetail();
    }
  }, [discoveryMode]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
      opinionDetailAbortRef.current?.abort();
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

  const isOpinionDrawerOpen = Boolean(selectedOpinion);

  useEffect(() => {
    const pageEl = pageRef.current;
    if (!isOpinionDrawerOpen) {
      if (wasOpinionDrawerOpenRef.current) {
        wasOpinionDrawerOpenRef.current = false;
        const prior = opinionOpenerRef.current;
        opinionOpenerRef.current = null;
        if (prior && prior.isConnected) {
          prior.focus({ preventScroll: true });
        }
      }
      return;
    }

    wasOpinionDrawerOpenRef.current = true;
    if (!opinionOpenerRef.current && document.activeElement instanceof HTMLElement) {
      opinionOpenerRef.current = document.activeElement;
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
        if (!child.classList.contains('rwb-opinion-reader-backdrop')) {
          setInert(child);
        }
      }
    }
    for (const chrome of Array.from(document.querySelectorAll('.navigation-column, .topbar'))) {
      setInert(chrome);
    }

    const drawerEl = opinionDrawerRef.current;
    const titleEl = document.getElementById('rwb-opinion-reader-title');
    if (titleEl) {
      titleEl.focus({ preventScroll: true });
    } else if (drawerEl) {
      const firstFocusable = drawerEl.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      firstFocusable?.focus({ preventScroll: true });
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeOpinionDetail();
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
  }, [isOpinionDrawerOpen]);

  const watchlistItems = useMemo(() => discovery?.watchlistItems || [], [discovery?.watchlistItems]);
  const allThemes = useMemo(() => discovery?.themes || [], [discovery?.themes]);
  const opinionItems = useMemo(() => opinionsData?.items || [], [opinionsData?.items]);

  const watchlistMatchesById = useMemo(() => {
    const map = new Map<string, Array<{ asset: string; name: string }>>();
    for (const item of allThemes) {
      map.set(item.id, matchThemeWatchlist(item, watchlistItems));
    }
    return map;
  }, [allThemes, watchlistItems]);

  const opinionWatchlistMatchesById = useMemo(() => {
    const map = new Map<string, Array<{ asset: string; name: string }>>();
    for (const op of opinionItems) {
      map.set(op.id, matchOpinionWatchlist(op, watchlistItems));
    }
    return map;
  }, [opinionItems, watchlistItems]);

  const sectorCounts = useMemo(() => {
    const counts = new Map<string, number>();
    if (discoveryMode === 'opinions') {
      counts.set('全部', opinionItems.length);
      for (const op of opinionItems) {
        const bucket = op.sector || '其他';
        counts.set(bucket, (counts.get(bucket) || 0) + 1);
      }
      return counts;
    }
    counts.set('全部', allThemes.length);
    for (const item of allThemes) {
      const bucket = item.sectorBucket || '其他';
      counts.set(bucket, (counts.get(bucket) || 0) + 1);
    }
    return counts;
  }, [allThemes, discoveryMode, opinionItems]);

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
  const watchlistHitCount =
    discoveryMode === 'opinions'
      ? opinionItems.filter((op) => (opinionWatchlistMatchesById.get(op.id)?.length || 0) > 0).length
      : allThemes.filter((t) => (watchlistMatchesById.get(t.id)?.length || 0) > 0).length;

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
    discoveryMode === 'flash' &&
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
          <div className="rwb-intel-mode-switch" role="group" aria-label="资讯流模式">
            <button
              type="button"
              className={`rwb-intel-mode-btn${discoveryMode === 'flash' ? ' is-active' : ''}`}
              aria-pressed={discoveryMode === 'flash'}
              onClick={() => setDiscoveryMode('flash')}
            >
              快讯电报
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${discoveryMode === 'opinions' ? ' is-active' : ''}`}
              aria-pressed={discoveryMode === 'opinions'}
              onClick={() => setDiscoveryMode('opinions')}
            >
              机构观点
              {opinionsData?.items?.length ? (
                <span className="rwb-wl-subnav-cnt">{opinionsData.items.length}</span>
              ) : null}
            </button>
          </div>
          <span className="rwb-news-sector-sep" aria-hidden="true" />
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
          {discoveryMode !== 'opinions' ? (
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
          ) : null}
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
              aria-label={sec}
              title={sec}
              data-sector={sec}
              className={`rwb-wl-subnav-tab${selectedGroup === sec ? ' is-active' : ''}`}
              onClick={() => setSelectedGroup(sec)}
            >
              {shortSectorLabel(sec)}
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
              aria-label={sec}
              title={sec}
              data-sector={sec}
              className={`rwb-wl-subnav-tab${selectedGroup === sec ? ' is-active' : ''}`}
              onClick={() => setSelectedGroup(sec)}
            >
              {shortSectorLabel(sec)}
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
            loading={discoveryMode === 'opinions' ? opinionsLoading : Boolean(props.loading)}
            data-discovery-action="refresh"
            aria-label={
              discoveryMode === 'opinions'
                ? opinionsLoading
                  ? '正在刷新机构观点'
                  : '刷新机构观点'
                : props.loading
                  ? '正在刷新实时资讯'
                  : '刷新实时资讯'
            }
            title={
              discoveryMode === 'opinions'
                ? '刷新知丘投研公众号与机构观点'
                : freshnessSummary || '刷新实时资讯'
            }
            onClick={() => {
              if (discoveryMode === 'opinions') {
                loadOpinions(true);
                return;
              }
              if (props.onDiscoveryAction) {
                props.onDiscoveryAction('refresh');
              } else {
                props.onRefresh?.();
              }
            }}
          />
        </div>
      </div>

      {discoveryMode === 'opinions' ? (
        <div className="rwb-opinions-panel" data-discovery-opinions="true">
          {(() => {
            const countOfKind = (k: string) => opinionItems.filter((item) => item.kind === k).length;
            const kindPills: Array<{
              id: 'all' | 'wechat' | 'meeting' | 'report';
              label: string;
              count: number;
            }> = [
              { id: 'all', label: '全部', count: opinionsData?.counts?.all ?? opinionItems.length },
              { id: 'wechat', label: '投研公众号', count: opinionsData?.counts?.wechat ?? countOfKind('wechat') },
              { id: 'meeting', label: '路演与纪要', count: opinionsData?.counts?.meeting ?? countOfKind('meeting') },
              { id: 'report', label: '卖方晨会/研报', count: opinionsData?.counts?.report ?? countOfKind('report') },
            ];
            return (
              <div className="rwb-opinions-toolbar" data-opinions-filter-bar="true">
                <div className="rwb-opinions-filter-pills" role="group" aria-label="机构观点类型筛选">
                  {kindPills.map((pill) => (
                    <button
                      key={pill.id}
                      type="button"
                      className={`rwb-opinions-filter-pill${opinionKindFilter === pill.id ? ' is-active' : ''}`}
                      aria-pressed={opinionKindFilter === pill.id}
                      data-opinions-kind={pill.id}
                      onClick={() => setOpinionKindFilter(pill.id)}
                    >
                      <span>{pill.label}</span>
                      <span className="rwb-opinions-filter-cnt">{pill.count}</span>
                    </button>
                  ))}
                </div>
                {opinionsData?.retrieved_at ? (
                  <span className="rwb-opinions-updated">
                    {formatOpinionClock(opinionsData.retrieved_at)} 北京时间
                  </span>
                ) : null}
              </div>
            );
          })()}

          {opinionsError ? <StatusBanner tone="danger">{opinionsError}</StatusBanner> : null}
          {opinionsData?.quiet_hours ? (
            <StatusBanner tone="info">{opinionsData.status_message}</StatusBanner>
          ) : opinionsData?.status === 'unavailable' ? (
            <StatusBanner tone="warning">{opinionsData.status_message}</StatusBanner>
          ) : opinionsData?.stale ? (
            <StatusBanner tone="warning">
              {opinionsData.status_message || '当前展示缓存快照，上游暂无最新更新，可点击右上角刷新重试。'}
            </StatusBanner>
          ) : null}

          {opinionsLoading && !opinionItems.length ? (
            <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载机构观点">
              {[0, 1, 2, 3].map((idx) => (
                <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                  <div className="rwb-skel rwb-skel-title is-w2" />
                  <div className="rwb-skel rwb-skel-line" />
                  <div className="rwb-skel rwb-skel-line is-short" />
                </div>
              ))}
            </div>
          ) : (() => {
            const q = (discovery.query || '').trim().toLowerCase();
            const filteredOpinions = opinionItems.filter((op) => {
              if (opinionKindFilter !== 'all' && op.kind !== opinionKindFilter) {
                return false;
              }
              if (selectedGroup === '__watchlist__') {
                if ((opinionWatchlistMatchesById.get(op.id)?.length || 0) === 0) return false;
              } else if (
                selectedGroup !== '全部' &&
                selectedGroup !== '__priority__' &&
                (op.sector || '其他') !== selectedGroup
              ) {
                return false;
              }
              if (q) {
                const hay = [
                  op.title,
                  op.summary,
                  op.author,
                  op.broker || '',
                  op.industry || '',
                  op.stock_name || '',
                  op.stock_code || '',
                  op.sector,
                  ...(op.tags || []),
                ]
                  .join(' ')
                  .toLowerCase();
                if (!hay.includes(q)) return false;
              }
              return true;
            });
            if (!filteredOpinions.length) {
              const hasActiveFilter =
                opinionKindFilter !== 'all' || selectedGroup !== '全部' || Boolean(q);
              return (
                <StateView
                  variant="empty"
                  title="暂无匹配的机构观点"
                  action={
                    hasActiveFilter ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setOpinionKindFilter('all');
                          setSelectedGroup('全部');
                          props.onDiscoveryAction?.('query', '');
                        }}
                      >
                        重置筛选
                      </Button>
                    ) : undefined
                  }
                >
                  <p>
                    {opinionsData?.quiet_hours
                      ? '知丘夜间静默窗口（22:30–07:30）暂停新拉取，07:30 后自动更新；可切回「快讯电报」继续看 24 小时电报流。'
                      : '当前筛选条件下暂无记录，可切换观点类型、板块分类或清空搜索词。'}
                  </p>
                </StateView>
              );
            }
            const featuredReportsAndMeetings = opinionItems
              .filter((op) => op.kind === 'report' || op.kind === 'meeting')
              .slice(0, 6);
            const opinionIndustryCounts = (() => {
              const m = new Map<string, number>();
              for (const op of opinionItems) {
                const ind = (op.industry || op.sector || '').trim();
                if (ind && ind !== '其他') m.set(ind, (m.get(ind) || 0) + 1);
              }
              return [...m.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
            })();
            return (
              <div className="rwb-news-layout rwb-opinions-layout">
                <div className="rwb-news-feed rwb-opinions-main">
                  {filteredOpinions.map((op) => {
                    const extUrl = sanitizeHref(op.url || undefined);
                    const wlMatches = opinionWatchlistMatchesById.get(op.id) || [];
                    const kindClass =
                      op.kind === 'meeting'
                        ? 'is-meeting'
                        : op.kind === 'report'
                          ? 'is-report'
                          : 'is-opinion';
                    const hasDetail = op.has_detail !== false;
                    const rawSubTag = (op.source_tag || op.doc_category || '').trim();
                    const extraSubTag =
                      rawSubTag && !OPINION_NOISE_TAGS.has(rawSubTag) && rawSubTag !== op.kind_label
                        ? rawSubTag
                        : '';
                    const seenCodes = new Set<string>();
                    const stockChips: Array<{ code: string; label: string; isWatch: boolean }> = [];
                    for (const w of wlMatches.slice(0, 2)) {
                      const up = w.asset.trim().toUpperCase();
                      const base = up.split('.')[0];
                      if (!seenCodes.has(up) && !seenCodes.has(base)) {
                        seenCodes.add(up);
                        seenCodes.add(base);
                        stockChips.push({
                          code: w.asset,
                          label: `${w.name} ${w.asset.split('.')[0]}`,
                          isWatch: true,
                        });
                      }
                    }
                    if (op.stock_code) {
                      const up = op.stock_code.trim().toUpperCase();
                      const base = up.split('.')[0];
                      if (!seenCodes.has(up) && !seenCodes.has(base)) {
                        seenCodes.add(up);
                        seenCodes.add(base);
                        stockChips.push({
                          code: op.stock_code,
                          label: op.stock_name ? `${op.stock_name} ${op.stock_code}` : op.stock_code,
                          isWatch: false,
                        });
                      }
                    }
                    for (const code of op.asset_codes || []) {
                      const up = code.trim().toUpperCase();
                      const base = up.split('.')[0];
                      if (!seenCodes.has(up) && !seenCodes.has(base) && stockChips.length < 4) {
                        seenCodes.add(up);
                        seenCodes.add(base);
                        stockChips.push({ code, label: code, isWatch: false });
                      }
                    }
                    const cleanTags = (op.tags || []).filter(
                      (t) =>
                        t &&
                        !OPINION_NOISE_TAGS.has(t) &&
                        t !== op.industry &&
                        t !== op.sector &&
                        t !== op.author &&
                        t !== op.broker,
                    );
                    const isActiveCard =
                      selectedOpinion?.id === op.id && selectedOpinion?.kind === op.kind;
                    return (
                      <article
                        key={`${op.kind}-${op.id}`}
                        className={`rwb-news-card rwb-opinion-card${isActiveCard ? ' is-selected' : ''}`}
                        onClick={() => {
                          if (hasDetail) openOpinionDetail(op);
                        }}
                      >
                        <div className="rwb-news-card-meta">
                          <time
                            className="rwb-news-clock"
                            data-tooltip={formatOpinionClock(op.published_at, true)}
                          >
                            {formatOpinionClock(op.published_at)}
                          </time>
                          <span className={`rwb-news-source-tag ${kindClass}`}>{op.kind_label}</span>
                          <span className="rwb-opinion-author">{op.author}</span>
                          {op.broker && op.broker !== op.author ? (
                            <span className="rwb-opinion-broker">{op.broker}</span>
                          ) : null}
                          {extraSubTag ? <span className="rwb-opinion-tag">{extraSubTag}</span> : null}
                          {op.industry || (op.sector && op.sector !== '其他') ? (
                            <span className="rwb-news-sector-tag">{op.industry || op.sector}</span>
                          ) : null}
                          {typeof op.pages === 'number' && op.pages > 0 ? (
                            <span className="rwb-opinion-tag">{op.pages}页</span>
                          ) : null}
                          {op.has_pdf ? <span className="rwb-opinion-tag is-pdf">PDF</span> : null}
                          {wlMatches.length ? <span className="rwb-news-watch-tag">自选</span> : null}
                        </div>
                        <h3 className="rwb-news-card-title">
                          {hasDetail ? (
                            <button
                              type="button"
                              className="rwb-opinion-card-title-btn"
                              data-opinion-open={op.id}
                              onClick={(e) => {
                                e.stopPropagation();
                                opinionOpenerRef.current = e.currentTarget;
                                openOpinionDetail(op);
                              }}
                            >
                              {op.title}
                            </button>
                          ) : (
                            op.title
                          )}
                        </h3>
                        {op.summary ? (
                          <p className="rwb-news-card-excerpt">{op.summary}</p>
                        ) : null}
                        {cleanTags.length ? (
                          <div className="rwb-opinion-cue-row">
                            {cleanTags.slice(0, 3).map((tag) => (
                              <span key={tag} className="rwb-opinion-tag">
                                {tag}
                              </span>
                            ))}
                          </div>
                        ) : null}
                        <div className="rwb-news-card-foot">
                          <div
                            className="rwb-news-stock-row"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {stockChips.map((chip) => (
                              <a
                                key={chip.code}
                                className={`rwb-news-stock-chip${chip.isWatch ? ' is-watch' : ''}`}
                                href={buildDiscoveryAssetHref(chip.code, 'stock', 'overview')}
                              >
                                {chip.label}
                              </a>
                            ))}
                            {(op.matched_themes || []).map((mt) => {
                              const r5 = formatPctChip(mt.return_5d);
                              return (
                                <a
                                  key={mt.id}
                                  className="rwb-news-theme-chip"
                                  href={`#/intel/hot?theme=${encodeURIComponent(mt.id)}`}
                                >
                                  {mt.rank ? `#${mt.rank} ` : ''}
                                  {mt.name}
                                  {r5 ? <b className={`is-${r5.tone}`}>{r5.text}</b> : null}
                                </a>
                              );
                            })}
                          </div>
                          <div
                            className="rwb-opinion-actions rwb-hover-actions"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {hasDetail ? (
                              <button
                                type="button"
                                className="d-text-button"
                                data-opinion-detail={op.id}
                                onClick={(e) => {
                                  opinionOpenerRef.current = e.currentTarget;
                                  openOpinionDetail(op);
                                }}
                              >
                                {op.kind === 'meeting' ? '纪要' : '全文'}
                              </button>
                            ) : null}
                            {extUrl ? (
                              <a
                                className="d-text-button"
                                href={extUrl}
                                {...safeExternalProps(extUrl)}
                              >
                                原文 ↗
                              </a>
                            ) : null}
                            <Button
                              variant="ghost"
                              size="sm"
                              data-logic-intake-handoff={op.id}
                              onClick={() =>
                                handoffToLogicIntake({
                                  title: op.title,
                                  text: [op.summary, op.title].filter(Boolean).join('\n\n'),
                                  source_label:
                                    [op.broker, op.author, op.kind_label].filter(Boolean).join(' · ') ||
                                    '机构观点',
                                  evidence_tier: 'L2',
                                  doc_date: op.published_at || undefined,
                                  target_symbol: op.stock_code || undefined,
                                })
                              }
                            >
                              <ShellIcon name="layers" />
                              <span>送入逻辑拆解</span>
                            </Button>
                            <button
                              type="button"
                              className="d-text-button is-accent"
                              onClick={() => {
                                if (typeof window === 'undefined') return;
                                window.dispatchEvent(
                                  new CustomEvent('rwb:harness-open', {
                                    detail: {
                                      groupId: mapDiscoveryCategoryToInstituteGroup(op.sector),
                                      prompt: buildOpinionHarnessPrompt(op),
                                      statusMessage: `已带入机构观点「${op.title}」到 Harness（未自动发送）`,
                                    },
                                  }),
                                );
                              }}
                            >
                              AI 解读
                            </button>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>

                <aside className="rwb-news-sidebar rwb-opinions-sidebar" aria-label="机构研报与行业聚焦">
                  {featuredReportsAndMeetings.length ? (
                    <section className="rwb-news-side-card">
                      <h2 className="rwb-news-side-title">研报与纪要速览</h2>
                      <ol className="rwb-news-rank-list">
                        {featuredReportsAndMeetings.map((op, idx) => (
                          <li key={`side-${op.kind}-${op.id}`}>
                            <button
                              type="button"
                              className="rwb-news-rank-btn rwb-opinion-side-btn"
                              onClick={(e) => {
                                opinionOpenerRef.current = e.currentTarget;
                                openOpinionDetail(op);
                              }}
                            >
                              <span className={`rwb-news-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                                {idx + 1}
                              </span>
                              <span className="rwb-opinion-side-content">
                                <span className="rwb-news-rank-text">{op.title}</span>
                                <span
                                  className="rwb-opinion-side-meta"
                                  data-tooltip={`${op.broker || op.author}${op.has_pdf ? ' · PDF' : ''}${op.pages ? ` · ${op.pages}页` : ''}`}
                                >
                                  {op.broker || op.author}
                                  {op.has_pdf ? ' · PDF' : ''}
                                  {op.pages ? ` · ${op.pages}页` : ''}
                                </span>
                              </span>
                            </button>
                          </li>
                        ))}
                      </ol>
                    </section>
                  ) : null}

                  {opinionIndustryCounts.length ? (
                    <section className="rwb-news-side-card">
                      <h2 className="rwb-news-side-title">机构覆盖热点</h2>
                      <div className="rwb-opinion-topic-cloud">
                        {opinionIndustryCounts.map(([ind, cnt]) => (
                          <button
                            key={ind}
                            type="button"
                            className={`rwb-opinion-topic-chip${discovery.query === ind ? ' is-active' : ''}`}
                            onClick={() =>
                              props.onDiscoveryFilterChange?.(
                                'query',
                                discovery.query === ind ? '' : ind,
                              )
                            }
                          >
                            <span>{ind}</span>
                            <b>{cnt}</b>
                          </button>
                        ))}
                      </div>
                    </section>
                  ) : null}
                </aside>
              </div>
            );
          })()}
        </div>
      ) : (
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
            const isBridgeOffline = emptyCode === 'bridge_offline';
            const isSourceError = emptyCode === 'source_error';
            const isSourceEmpty = emptyCode === 'source_empty';
            const emptyTitle = isBridgeOffline
              ? '尚未连接本机数据源'
              : isSourceError
                ? '实时资讯暂不可用'
                : isSourceEmpty
                  ? '暂无实时资讯'
                  : emptyCode === 'association_unknown'
                    ? discovery.emptyState?.title || '来源未提供可核验资产关联'
                    : '暂无匹配的资讯';
            const emptyDesc = isBridgeOffline
              ? '当前账号使用你电脑本地的数据源。运行启动包后，实时资讯、行情与 Wind / 天软将自动接入。'
              : isSourceError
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
                {isBridgeOffline ? (
                  <div className="d-empty-actions">
                    <a
                      className="rwb-button"
                      data-variant="primary"
                      data-size="sm"
                      href="#/settings/data"
                    >
                      前往账号与设备
                    </a>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={Boolean(props.loading)}
                      data-discovery-action="refresh"
                      onClick={triggerRefresh}
                    >
                      {props.loading ? '检测中…' : '重新检测'}
                    </Button>
                  </div>
                ) : isSourceError || isSourceEmpty ? (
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
                const cleanDesc = cleanNewsExcerpt(item.title || item.name, item.description);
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
                      {item.sectorBucket && item.sectorBucket !== '其他' ? (
                        <span className="rwb-news-sector-tag">
                          {shortSectorLabel(item.sectorBucket)}
                        </span>
                      ) : null}
                      {item.highPriority ? (
                        <span className="rwb-news-priority-tag">重点</span>
                      ) : null}
                      {wlMatches.length ? (
                        <span className="rwb-news-watch-tag">自选</span>
                      ) : null}
                    </div>
                    <h3 className="rwb-news-card-title">{item.title || item.name}</h3>
                    {cleanDesc ? (
                      <p className="rwb-news-card-excerpt">{cleanDesc}</p>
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
                        {(item.matchedThemes || []).slice(0, 2).map((mt) => {
                          const r5 = formatPctChip(mt.return5d);
                          return (
                            <a
                              key={mt.id}
                              className="rwb-news-theme-chip"
                              href={`#/intel/hot?theme=${encodeURIComponent(mt.id)}`}
                              title={`跳转热点洞察：${mt.name}${mt.stageLabel ? `（${mt.stageLabel}）` : ''}`}
                            >
                              {mt.rank ? `#${mt.rank} ` : ''}
                              {mt.name}
                              {r5 ? <b className={`is-${r5.tone}`}>{r5.text}</b> : null}
                            </a>
                          );
                        })}
                      </div>
                      <div
                        className="rwb-opinion-actions rwb-hover-actions"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          className="d-text-button"
                          onClick={() => openCardReader(item.id)}
                        >
                          全文
                        </button>
                        <Button
                          variant="ghost"
                          size="sm"
                          data-logic-intake-handoff={item.id}
                          onClick={() =>
                            handoffToLogicIntake({
                              title: item.title || item.name || '',
                              text:
                                [item.description, item.change, item.next, item.materials?.[0]?.note]
                                  .map((p) => String(p || '').trim())
                                  .filter(Boolean)
                                  .join('\n\n') ||
                                item.title ||
                                item.name ||
                                '',
                              source_label: item.publisher || item.sourceChannel || '实时资讯',
                              evidence_tier: 'L2',
                              doc_date: item.publishedAtRaw || item.publishedAt || item.judgmentAsOf,
                              target_symbol: item.assets?.[0],
                            })
                          }
                        >
                          <ShellIcon name="layers" />
                          <span>送入逻辑拆解</span>
                        </Button>
                        <button
                          type="button"
                          className="d-text-button is-accent"
                          onClick={() => {
                            if (typeof window === 'undefined') return;
                            window.dispatchEvent(
                              new CustomEvent('rwb:harness-open', {
                                detail: {
                                  groupId: mapDiscoveryCategoryToInstituteGroup(
                                    item.sectorBucket || item.category,
                                  ),
                                  prompt: buildNewsAiQuickPrompt(item),
                                  statusMessage: `已带入资讯「${(item.title || item.name || '').slice(0, 20)}」到 Harness（未自动发送）`,
                                },
                              }),
                            );
                          }}
                        >
                          AI 解读
                        </button>
                      </div>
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
                {[...watchlistStats]
                  .sort((a, b) => b.hits - a.hits)
                  .slice(0, 8)
                  .map((w) => (
                    <div
                      key={w.asset}
                      className={`rwb-news-watch-row${w.hits > 0 ? ' has-hits' : ''}`}
                      onClick={() =>
                        props.onDiscoveryFilterChange?.('query', w.name || w.asset.split('.')[0])
                      }
                    >
                      <a
                        className="rwb-news-watch-link"
                        href={buildDiscoveryAssetHref(w.asset, w.assetType || 'stock', 'overview')}
                        onClick={(e) => e.stopPropagation()}
                      >
                        <strong>{w.name}</strong>
                        <span>{w.asset.split('.')[0]}</span>
                      </a>
                      <button
                        type="button"
                        className={`rwb-news-watch-hit${w.hits > 0 ? ' has-hits' : ''}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          props.onDiscoveryFilterChange?.('query', w.name || w.asset.split('.')[0]);
                        }}
                        title={`按 ${w.name} 筛选资讯`}
                      >
                        {w.hits > 0 ? `${w.hits} 条` : '筛资讯'}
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
      )}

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
                <Button
                  variant="ghost"
                  size="sm"
                  data-logic-intake-handoff={current.id}
                  onClick={() => {
                    setReaderOpen(false);
                    handoffToLogicIntake({
                      title: current.title || current.name || '',
                      text:
                        [readerBodyRaw, current.next, current.counterPoints?.join('；')]
                          .map((p) => String(p || '').trim())
                          .filter(Boolean)
                          .join('\n\n') ||
                        current.title ||
                        '',
                      source_label: current.publisher || primaryMaterial?.publisher || '实时资讯',
                      evidence_tier: 'L2',
                      doc_date:
                        current.publishedAtRaw ||
                        current.publishedAt ||
                        primaryMaterial?.publishedAt,
                      target_symbol: currentExplicitAssets[0] || currentWlMatches[0]?.asset,
                    });
                  }}
                >
                  <ShellIcon name="layers" />
                  <span>送入逻辑拆解</span>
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

      {selectedOpinion && !drawer && discoveryMode === 'opinions' ? (() => {
        const detail = opinionDetail;
        const activeTitle = detail?.title || selectedOpinion.title;
        const activeAuthor = detail?.author || selectedOpinion.author;
        const activeBroker = detail?.broker ?? selectedOpinion.broker;
        const activeIndustry = detail?.industry || selectedOpinion.industry || selectedOpinion.sector;
        const activeStockCode = detail?.stock_code ?? selectedOpinion.stock_code;
        const activeStockName = detail?.stock_name ?? selectedOpinion.stock_name;
        const activeTime = formatOpinionClock(detail?.published_at || selectedOpinion.published_at, true);
        const activeUrl = sanitizeHref(detail?.url || selectedOpinion.url || undefined);
        const detailKindClass =
          selectedOpinion.kind === 'meeting'
            ? 'is-meeting'
            : selectedOpinion.kind === 'report'
              ? 'is-report'
              : 'is-opinion';
        const distinctSummary =
          (detail?.summary || selectedOpinion.summary || '').trim() &&
          (detail?.summary || selectedOpinion.summary || '').trim() !== (detail?.content || '').trim()
            ? (detail?.summary || selectedOpinion.summary || '').trim()
            : '';
        const contentParagraphs = (detail?.content || '')
          .split(/\r?\n+/)
          .map((p) => p.trim())
          .filter(Boolean);

        return (
          <div
            className="d-drawer-backdrop rwb-opinion-reader-backdrop"
            onClick={(e) => {
              if (e.target === e.currentTarget) closeOpinionDetail();
            }}
          >
            <aside
              ref={opinionDrawerRef}
              className="d-drawer rwb-news-reader-drawer rwb-opinion-reader-drawer"
              role="dialog"
              aria-modal="true"
              aria-labelledby="rwb-opinion-reader-title"
              data-opinion-reader="true"
            >
              <div className="rwb-reader-topbar">
                <div className="rwb-opinion-reader-meta">
                  <span className={`rwb-news-source-tag ${detailKindClass}`}>
                    {selectedOpinion.kind_label}
                  </span>
                  <span className="rwb-opinion-author">{activeAuthor}</span>
                  {activeBroker && activeBroker !== activeAuthor ? (
                    <span className="rwb-opinion-broker">{activeBroker}</span>
                  ) : null}
                  <time className="rwb-news-clock">{activeTime}</time>
                </div>

                <div className="rwb-reader-topbar-right">
                  {activeUrl ? (
                    <a
                      className="rwb-reader-ext-link"
                      href={activeUrl}
                      {...safeExternalProps(activeUrl)}
                    >
                      原文 ↗
                    </a>
                  ) : null}
                  <button
                    type="button"
                    className="d-close rwb-reader-close"
                    aria-label="关闭观点阅读抽屉"
                    onClick={closeOpinionDetail}
                  >
                    <ShellIcon name="close" />
                  </button>
                </div>
              </div>

              <div className="d-drawer-body rwb-reader-scroll">
                <article className="rwb-reader-article">
                  <div className="rwb-news-card-meta rwb-reader-badges">
                    {activeIndustry ? <span className="rwb-news-sector-tag">{activeIndustry}</span> : null}
                    {activeStockCode ? (
                      <a
                        className="rwb-news-stock-chip"
                        href={buildDiscoveryAssetHref(
                          activeStockCode,
                          'stock',
                          'overview',
                        )}
                      >
                        {[activeStockName, activeStockCode].filter(Boolean).join(' ')}
                      </a>
                    ) : activeStockName ? (
                      <span className="rwb-opinion-tag">{activeStockName}</span>
                    ) : null}
                    {detail?.rating ? <span className="rwb-opinion-tag">评级：{detail.rating}</span> : null}
                    {detail?.duration ? <span className="rwb-opinion-tag">时长：{detail.duration}</span> : null}
                    {typeof detail?.has_read_right === 'boolean' ? (
                      <span className="rwb-opinion-tag">
                        {detail.has_read_right ? '可读原文' : '仅元信息权限'}
                      </span>
                    ) : null}
                    {typeof detail?.has_download_right === 'boolean' && detail.has_download_right ? (
                      <span className="rwb-opinion-tag">可下载附件</span>
                    ) : null}
                  </div>

                  <h2 id="rwb-opinion-reader-title" className="rwb-reader-title" tabIndex={-1}>
                    {activeTitle}
                  </h2>

                  {detail?.original_title && detail.original_title !== activeTitle ? (
                    <p className="rwb-reader-flash-note">原标题：{detail.original_title}</p>
                  ) : null}

                  {opinionDetailLoading ? (
                    <div className="rwb-inline-skel-rows" role="status" aria-label="正在加载正文详情">
                      <div className="rwb-skel-bar is-hero-title" />
                      <div className="rwb-skel-bar is-line" />
                      <div className="rwb-skel-bar is-line" />
                      <div className="rwb-skel-bar is-line is-short" />
                    </div>
                  ) : null}

                  {opinionDetailError ? (
                    <StatusBanner
                      tone="danger"
                      actions={
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => openOpinionDetail(selectedOpinion)}
                        >
                          重试
                        </Button>
                      }
                    >
                      {opinionDetailError}
                    </StatusBanner>
                  ) : null}

                  {!opinionDetailLoading && detail && detail.status !== 'ready' && detail.note ? (
                    <StatusBanner
                      tone={detail.status === 'quiet_hours' ? 'info' : 'warning'}
                    >
                      {detail.note}
                    </StatusBanner>
                  ) : null}

                  {selectedOpinion.kind === 'meeting' ? (
                    <>
                      {detail?.content ? (
                        <div className="rwb-reader-body rwb-opinion-markdown">
                          <SafeMarkdown content={detail.content} />
                        </div>
                      ) : (
                        <>
                          {distinctSummary ? (
                            <div className="rwb-reader-callout">
                              <span className="rwb-reader-callout-label">纪要摘要</span>
                              <p>{distinctSummary}</p>
                            </div>
                          ) : null}
                          {detail?.speakers?.length ? (
                            <section className="rwb-opinion-detail-block">
                              <h4>发言人纪要</h4>
                              <div className="rwb-opinion-detail-list">
                                {detail.speakers.map((sp, idx) => (
                                  <div key={idx} className="rwb-opinion-detail-card">
                                    <strong>
                                      {[sp.speaker || sp.name, sp.role, sp.org].filter(Boolean).join(' · ') ||
                                        `发言人 ${idx + 1}`}
                                    </strong>
                                    {sp.summary || sp.content ? <p>{sp.summary || sp.content}</p> : null}
                                  </div>
                                ))}
                              </div>
                            </section>
                          ) : null}
                          {detail?.qa ? (
                            <section className="rwb-opinion-detail-block">
                              <h4>问答摘录</h4>
                              <div className="rwb-reader-body rwb-opinion-markdown">
                                <SafeMarkdown content={detail.qa} />
                              </div>
                            </section>
                          ) : null}
                        </>
                      )}
                    </>
                  ) : selectedOpinion.kind === 'report' ? (
                    <>
                      {detail?.content ? (
                        <div className="rwb-reader-body rwb-opinion-markdown">
                          <SafeMarkdown content={detail.content} />
                        </div>
                      ) : distinctSummary ? (
                        <div className="rwb-reader-callout">
                          <span className="rwb-reader-callout-label">研报摘要</span>
                          <p>{distinctSummary}</p>
                        </div>
                      ) : !opinionDetailLoading && !opinionDetailError ? (
                        <p className="rwb-reader-flash-note">
                          该研报暂无纯文本摘要，可查看附件元信息或带入 Harness 深度提炼
                        </p>
                      ) : null}

                      {detail?.analysts?.length ? (
                        <section className="rwb-opinion-detail-block">
                          <h4>研究团队</h4>
                          <div className="rwb-opinion-cue-row">
                            {detail.analysts.map((a, idx) => (
                              <span key={idx} className="rwb-opinion-tag">
                                {[a.name, a.broker, a.industry].filter(Boolean).join(' · ')}
                              </span>
                            ))}
                          </div>
                        </section>
                      ) : null}

                      {detail?.attachments?.length ? (
                        <section className="rwb-opinion-detail-block">
                          <h4>研报附件</h4>
                          <div className="rwb-opinion-detail-list">
                            {detail.attachments.map((att, idx) => (
                              <div key={att.attach_obj_id || idx} className="rwb-opinion-detail-card">
                                <strong>{att.filename || att.name || att.title || `附件 ${idx + 1}`}</strong>
                                <p>
                                  {[
                                    att.file_type ? att.file_type.toUpperCase() : '',
                                    typeof att.pages === 'number' && att.pages > 0 ? `${att.pages} 页` : '',
                                    formatByteSize(att.size_bytes) ||
                                      att.size_label ||
                                      (att.size ? String(att.size) : ''),
                                  ]
                                    .filter(Boolean)
                                    .join(' · ') || 'PDF 元信息'}
                                </p>
                              </div>
                            ))}
                          </div>
                        </section>
                      ) : null}
                    </>
                  ) : (
                    <>
                      {distinctSummary ? (
                        <div className="rwb-reader-callout">
                          <span className="rwb-reader-callout-label">核心摘要</span>
                          <p>{distinctSummary}</p>
                        </div>
                      ) : null}
                      {contentParagraphs.length ? (
                        <div className="rwb-reader-body">
                          {contentParagraphs.map((para, idx) => (
                            <p key={idx}>{para}</p>
                          ))}
                        </div>
                      ) : !opinionDetailLoading &&
                        !distinctSummary &&
                        !opinionDetailError &&
                        !(detail && detail.status !== 'ready' && detail.note) ? (
                        <p className="rwb-reader-flash-note">
                          {detail?.note || '当前来源未返回正文段落，可点击右上角跳转原文链接查看。'}
                        </p>
                      ) : null}
                    </>
                  )}

                  {detail?.entities?.length ? (
                    <div className="rwb-opinion-cue-row">
                      {detail.entities.map((ent) => (
                        <span key={ent} className="rwb-opinion-tag">
                          {ent}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </article>

                <section className="rwb-reader-actionbar" aria-label="机构观点操作">
                  <Button
                    variant="primary"
                    onClick={() => {
                      if (typeof window === 'undefined') return;
                      closeOpinionDetail();
                      window.dispatchEvent(
                        new CustomEvent('rwb:harness-open', {
                          detail: {
                            groupId: mapDiscoveryCategoryToInstituteGroup(selectedOpinion.sector),
                            prompt: buildOpinionHarnessPrompt(selectedOpinion, detail),
                            statusMessage: `已带入机构观点「${activeTitle}」到 Harness（未自动发送）`,
                          },
                        }),
                      );
                    }}
                  >
                    AI 解读 ›
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    data-logic-intake-handoff={selectedOpinion.id}
                    onClick={() => {
                      closeOpinionDetail();
                      handoffToLogicIntake({
                        title: activeTitle,
                        text:
                          [detail?.content, distinctSummary, detail?.qa]
                            .map((p) => String(p || '').trim())
                            .filter(Boolean)
                            .join('\n\n') || activeTitle,
                        source_label:
                          [activeBroker, activeAuthor, selectedOpinion.kind_label]
                            .filter(Boolean)
                            .join(' · ') || '机构观点',
                        evidence_tier: 'L2',
                        doc_date: detail?.published_at || selectedOpinion.published_at || undefined,
                        target_symbol: activeStockCode || undefined,
                      });
                    }}
                  >
                    <ShellIcon name="layers" />
                    <span>送入逻辑拆解</span>
                  </Button>
                  {activeUrl ? (
                    <a
                      className="button"
                      href={activeUrl}
                      {...safeExternalProps(activeUrl)}
                    >
                      原文 ↗
                    </a>
                  ) : null}
                </section>
              </div>
            </aside>
          </div>
        );
      })() : null}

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

interface HotThemeEnrichment {
  theme_id: string;
  theme_name: string;
  query_keyword?: string;
  retrieved_at?: string;
  stale?: boolean;
  zhiqiu_status?: { state: string; message: string };
  sell_side_reports?: Array<{
    id?: string;
    title: string;
    broker?: string;
    author?: string;
    published_at?: string;
    summary?: string;
    kind?: string;
  }>;
  wechat_articles?: Array<{
    id?: string;
    title: string;
    account?: string;
    published_at?: string;
    summary?: string;
    url?: string | null;
  }>;
  consensus?: Array<{
    symbol: string;
    name: string;
    broker?: string;
    rating?: string;
    target_price?: number | null;
    eps_fy1?: number | null;
    published_at?: string;
    title?: string;
  }>;
}

interface TrackedThemeItem {
  theme_id: string;
  name: string;
  added_at?: string;
  baseline_return_5d?: number | null;
  baseline_doc_count?: number;
  current_return_5d?: number | null;
  delta_return_5d?: number | null;
  delta_doc_count?: number;
}

interface RemoteAihotDigest {
  kind: 'daily' | 'weekly' | 'monthly';
  date?: string | null;
  retrieved_at?: string;
  aihot_url?: string;
  lead?: { title?: string; summary?: string };
  sections?: Array<{
    label: string;
    items: Array<{
      id?: string;
      title: string;
      summary?: string;
      source_name?: string;
      original_url?: string | null;
      aihot_url?: string | null;
    }>;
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

function buildHotClusterHarnessPrompt(
  cluster: HotInsightCluster,
  enrichment?: HotThemeEnrichment | null,
): string {
  const stage = cluster.tradingStage;
  const lines = [
    `请对热点主线「${cluster.name}」进行买方四维深度推演与预期差核验：`,
    `- 热点标题：${cluster.title}`,
    `- 催化热度：${cluster.heatScore} · 证据支撑：${cluster.supportLevel || '中'}${stage ? ` · 交易阶段：${stage.label}（${stage.reason || ''}）` : ''}`,
    `- 核心买方逻辑：${cluster.thesis}`,
  ];
  if (cluster.recentChange && cluster.recentChange !== cluster.thesis) {
    lines.push(`- 最新边际变化：${cluster.recentChange}`);
  }
  if (stage?.industryName) {
    const qParts = [
      `对应行业：${stage.industryName}`,
      stage.crowdingLabel ? `拥挤度：${stage.crowdingLabel}${stage.crowdingPct != null ? `(${stage.crowdingPct}%)` : ''}` : '',
      stage.trendLabel ? `趋势：${stage.trendLabel}` : '',
      stage.pe != null ? `PE：${stage.pe}` : '',
    ].filter(Boolean);
    lines.push(`- 量化温度：${qParts.join(' · ')}`);
  }
  if (cluster.chainRaw) lines.push(`- 产业链传导：${cluster.chainRaw}`);
  if (cluster.beneficiaries.length) {
    lines.push(
      `- 核心受益标的：${cluster.beneficiaries.slice(0, 5).map((b) => `${b.name}(${b.symbol})`).join('、')}`,
    );
  }
  if (enrichment?.consensus?.length) {
    lines.push(
      `- 卖方最新预期/评级：${enrichment.consensus
        .slice(0, 4)
        .map(
          (c) =>
            `${c.name}(${c.symbol}) ${c.broker || ''} ${c.rating || ''}${c.target_price != null ? ` 目标价${c.target_price}` : ''}`,
        )
        .join('；')}`,
    );
  }
  if (cluster.divergences.length) {
    lines.push(
      `- 核心分歧与反证：${cluster.divergences
        .slice(0, 3)
        .map((d) => `[${d.kind === 'counter' ? '反证' : d.kind === 'support' ? '支撑' : '待验'}] ${d.thesis}`)
        .join('；')}`,
    );
  }
  if (cluster.milestones.length) {
    lines.push(`- 关键验证里程碑：${cluster.milestones.slice(0, 3).map((m) => m.event).join('；')}`);
  }
  if (cluster.recentFlashes?.length) {
    lines.push(
      `- 近24h实时电报：${cluster.recentFlashes
        .slice(0, 3)
        .map((f) => `${f.title}（${f.source || '快讯'}）`)
        .join('；')}`,
    );
  }
  lines.push('请结合最新研报、一致预期变动、行业拥挤度与证伪条件，给出买卖赔率判断与受益标的弹性排序。');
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

function HotMicroSparkline({ points, tone }: { points?: number[]; tone?: string }) {
  if (!points || points.length < 2) return null;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = Math.max(0.5, max - min);
  const w = 48;
  const h = 16;
  const coords = points.map((v, idx) => {
    const x = 2 + (idx / (points.length - 1)) * (w - 4);
    const y = h - 2.5 - ((v - min) / span) * (h - 5);
    return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)) };
  });
  const d = coords.map((pt, i) => `${i === 0 ? 'M' : 'L'}${pt.x},${pt.y}`).join(' ');
  const last = coords[coords.length - 1];
  const colorClass = tone === 'up' ? 'is-up' : tone === 'down' ? 'is-down' : 'is-flat';
  return (
    <svg
      className={`rwb-hot-sparkline ${colorClass}`}
      viewBox={`0 0 ${w} ${h}`}
      aria-hidden="true"
    >
      <path d={d} />
      <circle cx={last.x} cy={last.y} r="1.6" />
    </svg>
  );
}

function buildHotMorningBriefPrompt(
  clusters: HotInsightCluster[],
  briefings: HotInsightBriefing[],
): string {
  const sweetSpots = clusters
    .filter(
      (c) =>
        c.tradingStage?.code === 'catalyst_start' ||
        ((c.tradingStage?.crowdingPct ?? 50) < 50 && (c.market?.return5d ?? 0) >= 0),
    )
    .slice(0, 5);
  const topActive = clusters.slice(0, 6);
  const pulseThemes = [...clusters]
    .filter((c) => (c.recentFlashCount || 0) > 0)
    .sort((a, b) => (b.recentFlashCount || 0) - (a.recentFlashCount || 0))
    .slice(0, 4);
  const daily = briefings.find((b) => b.id === 'daily_reading')?.items?.slice(0, 3) || [];

  const lines: string[] = [
    '请基于以下全市场 27 条主线全景数据、行业拥挤度与近 24h 实时电报，生成一份买方投研晨会纪要（含：今日资金格局判断、低拥挤甜点主线赔率排序、高位拥挤风险提示与核心受益标的观察清单）：',
  ];
  if (sweetSpots.length) {
    lines.push(
      `\n【低拥挤 / 催化启动甜点区】\n${sweetSpots
        .map(
          (c) =>
            `- ${c.name}（${c.tradingStage?.label || ''} · 5日 ${formatPctChip(c.market?.return5d)?.text || '—'} · ${c.tradingStage?.industryName || ''}拥挤${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'}）：${c.thesis}`,
        )
        .join('\n')}`,
    );
  }
  lines.push(
    `\n【全市场 Top 热点主线】\n${topActive
      .map(
        (c) =>
          `- #${c.rank} ${c.name}（${c.tradingStage?.label || ''} · 5日 ${formatPctChip(c.market?.return5d)?.text || '—'} · 20日 ${formatPctChip(c.market?.return20d)?.text || '—'} · 拥挤${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'} ${c.tradingStage?.crowdingDirection || ''}）`,
      )
      .join('\n')}`,
  );
  if (pulseThemes.length) {
    lines.push(
      `\n【24h 快讯异动脉冲】\n${pulseThemes
        .map((c) => `- ${c.name}（+${c.recentFlashCount} 条电报）：${c.recentFlashes?.[0]?.title || ''}`)
        .join('\n')}`,
    );
  }
  if (daily.length) {
    lines.push(
      `\n【全球精选研读】\n${daily.map((it) => `- ${it.title}${it.kind ? `（${it.kind}）` : ''}`).join('\n')}`,
    );
  }
  return lines.join('\n');
}

function buildHotComparePrompt(selected: HotInsightCluster[]): string {
  const lines = [
    `请作为买方策略与行业联合研究员，对以下 ${selected.length} 条主线做横向赔率、胜率、拥挤度与催化兑现节奏对比，并给出优先配置排序：`,
  ];
  for (const c of selected) {
    lines.push(
      `\n### ${c.name}（#${c.rank} · ${c.tradingStage?.label || ''}）`,
      `- 行情与拥挤度：5日 ${formatPctChip(c.market?.return5d)?.text || '—'} / 20日 ${formatPctChip(c.market?.return20d)?.text || '—'} / 超额 ${formatPctChip(c.market?.excess5d)?.text || '—'} / ${c.tradingStage?.industryName || ''}拥挤 ${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'}（${c.tradingStage?.crowdingDirection || ''}）`,
      `- 核心买方逻辑：${c.thesis}`,
      `- 核心标的：${c.beneficiaries.slice(0, 4).map((b) => `${b.name}(${b.symbol})`).join('、') || '无'}`,
      `- 关键反证/分歧：${c.divergences.slice(0, 2).map((d) => d.thesis).join('；') || '待补充'}`,
    );
  }
  return lines.join('\n');
}

function HotOverviewVisual({
  clusters,
  activeStageFilter,
  chartMode,
  onChartModeChange,
  metric,
  onMetricChange,
  onSelectCluster,
  onCollapse,
}: {
  clusters: HotInsightCluster[];
  activeStageFilter: string;
  chartMode: 'quadrant' | 'heatmap';
  onChartModeChange: (next: 'quadrant' | 'heatmap') => void;
  metric: 'return5d' | 'excess5d';
  onMetricChange: (next: 'return5d' | 'excess5d') => void;
  onSelectCluster: (cluster: HotInsightCluster) => void;
  onCollapse: () => void;
}) {
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const sorted = useMemo(() => {
    return [...clusters].sort((a, b) => {
      const av =
        metric === 'excess5d'
          ? (a.market?.excess5d ?? a.market?.return5d ?? -999)
          : (a.market?.return5d ?? -999);
      const bv =
        metric === 'excess5d'
          ? (b.market?.excess5d ?? b.market?.return5d ?? -999)
          : (b.market?.return5d ?? -999);
      return bv - av;
    });
  }, [clusters, metric]);

  const upCount = sorted.filter((c) => {
    const v = metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d) : c.market?.return5d;
    return typeof v === 'number' && v > 0;
  }).length;
  const downCount = sorted.filter((c) => {
    const v = metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d) : c.market?.return5d;
    return typeof v === 'number' && v < 0;
  }).length;

  // Compute full-width collision-free 4-quadrant bubble coordinates & non-overlapping label slots
  const quadrantData = useMemo(() => {
    const rawVals = clusters.map((c) =>
      metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d ?? 0) : (c.market?.return5d ?? 0),
    );
    const maxAbs = Math.max(8, ...rawVals.map((v) => Math.abs(v)));
    const yBound = Math.min(24, Math.ceil(maxAbs / 4) * 4);

    // Group by rounded crowding bucket so identical CITIC industries fan out cleanly inside their own quadrant
    const bucketMap = new Map<number, HotInsightCluster[]>();
    for (const c of clusters) {
      const b = Math.round((c.tradingStage?.crowdingPct ?? 48) / 4) * 4;
      const list = bucketMap.get(b) || [];
      list.push(c);
      bucketMap.set(b, list);
    }
    for (const list of bucketMap.values()) {
      list.sort((a, b) => (a.market?.return20d ?? 0) - (b.market?.return20d ?? 0));
    }

    type Node = {
      cluster: HotInsightCluster;
      x: number;
      y: number;
      minX: number;
      maxX: number;
      minY: number;
      maxY: number;
      size: number;
      val: number;
      crowd: number | null;
      tone: string;
      stageMatch: boolean;
      labelPos?: 'right' | 'left' | 'top' | 'bottom' | null;
    };

    const nodes: Node[] = clusters.map((c) => {
      const val =
        metric === 'excess5d'
          ? (c.market?.excess5d ?? c.market?.return5d ?? 0)
          : (c.market?.return5d ?? 0);
      const rawCrowd = c.tradingStage?.crowdingPct ?? null;
      const baseCrowd = rawCrowd ?? 48;
      const bucketKey = Math.round(baseCrowd / 4) * 4;
      const siblings = bucketMap.get(bucketKey) || [c];
      const sibIdx = siblings.indexOf(c);
      const sibSpan = Math.min(18, Math.max(0, (siblings.length - 1) * 3.8));
      const sibOffset =
        siblings.length > 1 ? -sibSpan / 2 + (sibIdx / (siblings.length - 1)) * sibSpan : 0;

      // Strictly lock each bubble to its true quadrant side so relaxation never lies about quadrant
      const isRightHalf = baseCrowd >= 50;
      const isTopHalf = val >= 0;
      const minX = isRightHalf ? 53 : 5;
      const maxX = isRightHalf ? 95 : 47;
      const minY = isTopHalf ? 12 : 55;
      const maxY = isTopHalf ? 45 : 88;

      const rawX = Math.max(minX, Math.min(maxX, baseCrowd + sibOffset));
      const clampedVal = Math.max(-yBound, Math.min(yBound, val));
      const normY = 50 - (clampedVal / yBound) * 38;
      const rawY = Math.max(minY, Math.min(maxY, normY));

      const size = Math.round(
        Math.max(
          9,
          Math.min(17, 8 + Math.log10((c.docCount || 0) + 1) * 3.2 + ((c.recentFlashCount || 0) > 0 ? 1.5 : 0)),
        ),
      );
      return {
        cluster: c,
        x: rawX,
        y: rawY,
        minX,
        maxX,
        minY,
        maxY,
        size,
        val,
        crowd: rawCrowd,
        tone: c.tradingStage?.tone || 'slate',
        stageMatch: activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter,
        labelPos: null,
      };
    });

    // 32 iterations of gentle deterministic 2D repulsion to guarantee zero stacked bubbles
    const minDx = 4.0;
    const minDy = 10.5;
    for (let iter = 0; iter < 32; iter++) {
      for (let i = 0; i < nodes.length; i++) {
        for (let j = i + 1; j < nodes.length; j++) {
          const a = nodes[i];
          const b = nodes[j];
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const nx = dx / minDx;
          const ny = dy / minDy;
          const dist2 = nx * nx + ny * ny;
          if (dist2 < 1.0) {
            const dist = Math.sqrt(dist2) || 0.01;
            const push = (1.0 - dist) * 0.42;
            const ux = dist2 < 0.0001 ? ((i % 2 === 0 ? 1 : -1) * 0.8) : nx / dist;
            const uy = dist2 < 0.0001 ? ((j % 2 === 0 ? 1 : -1) * 0.6) : ny / dist;
            a.x = Math.max(a.minX, Math.min(a.maxX, a.x - ux * minDx * push));
            b.x = Math.max(b.minX, Math.min(b.maxX, b.x + ux * minDx * push));
            a.y = Math.max(a.minY, Math.min(a.maxY, a.y - uy * minDy * push));
            b.y = Math.max(b.minY, Math.min(b.maxY, b.y + uy * minDy * push));
          }
        }
      }
    }

    // Reserve corner boxes for quadrant titles + place up to 11 crisp non-overlapping labels
    type Box = { x1: number; x2: number; y1: number; y2: number };
    const occupied: Box[] = [
      { x1: 0, x2: 20, y1: 0, y2: 14 }, // top-left corner label
      { x1: 80, x2: 100, y1: 0, y2: 14 }, // top-right corner label
      { x1: 0, x2: 20, y1: 86, y2: 100 }, // bottom-left corner label
      { x1: 80, x2: 100, y1: 86, y2: 100 }, // bottom-right corner label
    ];
    for (const n of nodes) {
      occupied.push({ x1: n.x - 1.6, x2: n.x + 1.6, y1: n.y - 4.2, y2: n.y + 4.2 });
    }
    const intersects = (a: Box, b: Box) => !(a.x2 < b.x1 || a.x1 > b.x2 || a.y2 < b.y1 || a.y1 > b.y2);

    // Balanced quadrant label quota: guarantee Sweet-Spot (TL) & Catalyst-Start get labeled first
    const scoreNode = (n: Node) =>
      (n.cluster.tradingStage?.code === 'catalyst_start' ? 28 : 0) +
      (n.cluster.isTradingActive ? 14 : 0) +
      n.cluster.heatScore +
      Math.abs(n.val) * 1.4;

    const tlNodes = nodes.filter((n) => n.stageMatch && n.x < 50 && n.y < 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const trNodes = nodes.filter((n) => n.stageMatch && n.x >= 50 && n.y < 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const blNodes = nodes.filter((n) => n.stageMatch && n.x < 50 && n.y >= 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const brNodes = nodes.filter((n) => n.stageMatch && n.x >= 50 && n.y >= 50).sort((a, b) => scoreNode(b) - scoreNode(a));

    const tryPlaceLabel = (n: Node): boolean => {
      if (n.labelPos) return false;
      const charCount = Math.min(8, n.cluster.name.length);
      const w = Math.max(6.2, charCount * 1.3 + 1.6);
      const h = 7.2;
      const candidates: { pos: 'right' | 'left' | 'top' | 'bottom'; box: Box }[] = [
        { pos: 'right', box: { x1: n.x + 1.9, x2: n.x + 1.9 + w, y1: n.y - h / 2, y2: n.y + h / 2 } },
        { pos: 'left', box: { x1: n.x - 1.9 - w, x2: n.x - 1.9, y1: n.y - h / 2, y2: n.y + h / 2 } },
        { pos: 'top', box: { x1: n.x - w / 2, x2: n.x + w / 2, y1: n.y - 4.6 - h, y2: n.y - 4.6 } },
        { pos: 'bottom', box: { x1: n.x - w / 2, x2: n.x + w / 2, y1: n.y + 4.6, y2: n.y + 4.6 + h } },
      ];
      for (const cand of candidates) {
        const b = cand.box;
        if (b.x1 < 1 || b.x2 > 99 || b.y1 < 2 || b.y2 > 96) continue;
        if (!occupied.some((o) => intersects(o, b))) {
          n.labelPos = cand.pos;
          occupied.push(b);
          return true;
        }
      }
      return false;
    };

    let placedCount = 0;
    const quadrantPlan: Array<{ list: Node[]; quota: number }> = [
      { list: tlNodes, quota: 4 },
      { list: trNodes, quota: 3 },
      { list: blNodes, quota: 2 },
      { list: brNodes, quota: 3 },
    ];
    for (const q of quadrantPlan) {
      let qPlaced = 0;
      for (const n of q.list) {
        if (qPlaced >= q.quota || placedCount >= 12) break;
        if (tryPlaceLabel(n)) {
          qPlaced += 1;
          placedCount += 1;
        }
      }
    }
    // Backfill remaining slots up to 12 across all remaining nodes
    if (placedCount < 12) {
      const rest = [...nodes].filter((n) => n.stageMatch && !n.labelPos).sort((a, b) => scoreNode(b) - scoreNode(a));
      for (const n of rest) {
        if (placedCount >= 12) break;
        if (tryPlaceLabel(n)) placedCount += 1;
      }
    }

    return { nodes, yBound };
  }, [clusters, metric, activeStageFilter]);

  const hoveredNode = hoveredId
    ? quadrantData.nodes.find((n) => n.cluster.id === hoveredId) || null
    : null;

  return (
    <section className="rwb-hot-heatmap-band" aria-label="全市场主线全景视图">
      <div className="rwb-hot-heatmap-head">
        <div className="rwb-hot-radar-title-group">
          <div className="rwb-intel-mode-switch" role="group" aria-label="全景图类型">
            <button
              type="button"
              className={`rwb-intel-mode-btn${chartMode === 'quadrant' ? ' is-active' : ''}`}
              aria-pressed={chartMode === 'quadrant'}
              onClick={() => onChartModeChange('quadrant')}
            >
              拥挤度四象限
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${chartMode === 'heatmap' ? ' is-active' : ''}`}
              aria-pressed={chartMode === 'heatmap'}
              onClick={() => onChartModeChange('heatmap')}
            >
              动量热力图
            </button>
          </div>
          <span className="rwb-hot-heatmap-breadth">
            <b className="is-up">{upCount} 涨</b>
            <span aria-hidden="true">/</span>
            <b className="is-down">{downCount} 跌</b>
          </span>
        </div>
        <div className="rwb-hot-radar-controls">
          <div className="rwb-intel-mode-switch" role="group" aria-label="纵轴指标">
            <button
              type="button"
              className={`rwb-intel-mode-btn${metric === 'return5d' ? ' is-active' : ''}`}
              aria-pressed={metric === 'return5d'}
              onClick={() => onMetricChange('return5d')}
            >
              5日涨跌
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${metric === 'excess5d' ? ' is-active' : ''}`}
              aria-pressed={metric === 'excess5d'}
              onClick={() => onMetricChange('excess5d')}
            >
              5日超额
            </button>
          </div>
          <button
            type="button"
            className="rwb-hot-radar-toggle"
            onClick={onCollapse}
            title="收起全景图"
          >
            收起
          </button>
        </div>
      </div>

      {chartMode === 'quadrant' ? (
        <div className="rwb-hot-quad-wrap">
          <div className="rwb-hot-quad-canvas" role="img" aria-label="主线拥挤度与动量四象限分布">
            <div className="rwb-hot-quad-bg-sweet" aria-hidden="true" />
            <div className="rwb-hot-quad-bg-caution" aria-hidden="true" />
            <div className="rwb-hot-quad-axis-x" aria-hidden="true" />
            <div className="rwb-hot-quad-axis-y" aria-hidden="true" />

            <span className="rwb-hot-quad-corner is-tl is-sweet">低拥挤 · 动量甜点区</span>
            <span className="rwb-hot-quad-corner is-tr">高拥挤 · 趋势 / 分歧</span>
            <span className="rwb-hot-quad-corner is-bl">低拥挤 · 左侧观察</span>
            <span className="rwb-hot-quad-corner is-br">高拥挤 · 拥挤回撤</span>

            <span className="rwb-hot-quad-tick is-y-top">+{quadrantData.yBound}%</span>
            <span className="rwb-hot-quad-tick is-y-mid">0%</span>
            <span className="rwb-hot-quad-tick is-y-bot">-{quadrantData.yBound}%</span>

            {quadrantData.nodes.map((n) => {
              const isHovered = hoveredId === n.cluster.id;
              const shortName =
                n.cluster.name.length > 8 ? `${n.cluster.name.slice(0, 7)}…` : n.cluster.name;
              const showLabel = isHovered || Boolean(n.labelPos);
              const labelDir = n.labelPos || (n.x > 75 ? 'left' : 'right');
              return (
                <button
                  key={n.cluster.id}
                  type="button"
                  className={`rwb-hot-qnode is-${n.tone}${n.stageMatch ? '' : ' is-dimmed'}${isHovered ? ' is-hovered' : ''}${n.cluster.isTradingActive ? ' is-active-signal' : ''}`}
                  style={{ left: `${n.x}%`, top: `${n.y}%` }}
                  aria-label={`${n.cluster.name} ${formatPctChip(n.val)?.text || ''}`}
                  onMouseEnter={() => setHoveredId(n.cluster.id)}
                  onMouseLeave={() => setHoveredId((prev) => (prev === n.cluster.id ? null : prev))}
                  onFocus={() => setHoveredId(n.cluster.id)}
                  onBlur={() => setHoveredId((prev) => (prev === n.cluster.id ? null : prev))}
                  onClick={() => onSelectCluster(n.cluster)}
                >
                  <span
                    className="rwb-hot-qnode-dot"
                    style={{ width: `${n.size / 16}rem`, height: `${n.size / 16}rem` }}
                  />
                  {showLabel ? (
                    <span className={`rwb-hot-qnode-label is-${labelDir}`}>{shortName}</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="rwb-hot-quad-footer">
            {hoveredNode ? (
              <div className="rwb-hot-quad-status" role="status">
                <strong>{hoveredNode.cluster.name}</strong>
                {hoveredNode.cluster.tradingStage ? (
                  <span className={`rwb-hot-stage-pill is-${hoveredNode.cluster.tradingStage.tone}`}>
                    {hoveredNode.cluster.tradingStage.label}
                  </span>
                ) : null}
                <span>
                  5日{' '}
                  <b className={`is-${(hoveredNode.cluster.market?.return5d ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {formatPctChip(hoveredNode.cluster.market?.return5d)?.text || '—'}
                  </b>
                </span>
                <span>
                  超额{' '}
                  <b className={`is-${(hoveredNode.cluster.market?.excess5d ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {formatPctChip(hoveredNode.cluster.market?.excess5d)?.text || '—'}
                  </b>
                </span>
                <span>
                  {hoveredNode.cluster.tradingStage?.industryName || '行业'}{' '}
                  <b>{hoveredNode.crowd != null ? `${Math.round(hoveredNode.crowd)}%` : '—'}</b>
                </span>
                {hoveredNode.cluster.beneficiaries.length ? (
                  <span className="rwb-hot-quad-stocks">
                    {hoveredNode.cluster.beneficiaries
                      .slice(0, 2)
                      .map((b) => b.name)
                      .join(' · ')}
                  </span>
                ) : null}
                <span className="rwb-hot-quad-cta">点击拆解</span>
              </div>
            ) : (
              <div className="rwb-hot-quad-axis-labels">
                <span>低拥挤 0%</span>
                <span>拥挤度分位 50%</span>
                <span>高拥挤 100%</span>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="rwb-hot-heatmap-grid">
          {sorted.map((c) => {
            const val =
              metric === 'excess5d'
                ? (c.market?.excess5d ?? c.market?.return5d ?? null)
                : (c.market?.return5d ?? null);
            const pct = formatPctChip(val);
            const absVal = typeof val === 'number' ? Math.abs(val) : 0;
            const level =
              typeof val !== 'number' || absVal < 0.05
                ? 'flat'
                : val > 0
                  ? absVal >= 5
                    ? 'up-3'
                    : absVal >= 2
                      ? 'up-2'
                      : 'up-1'
                  : absVal >= 8
                    ? 'down-3'
                    : absVal >= 3
                      ? 'down-2'
                      : 'down-1';
            const stageMatch =
              activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter;
            const crowdPct = c.tradingStage?.crowdingPct;
            const stageTone = c.tradingStage?.tone || 'slate';
            return (
              <button
                key={c.id}
                type="button"
                className={`rwb-hot-heat-tile is-${level}${stageMatch ? '' : ' is-dimmed'}`}
                title={`${c.name} · ${c.tradingStage?.label || ''} · ${c.tradingStage?.industryName || ''} ${crowdPct != null ? `拥挤度 ${Math.round(crowdPct)}%` : ''}`}
                onClick={() => onSelectCluster(c)}
              >
                <span className="rwb-hot-heat-tile-top">
                  <span className={`rwb-hot-stage-dot is-${stageTone}`} aria-hidden="true" />
                  <span className="rwb-hot-heat-tile-name">{c.name}</span>
                </span>
                <span className="rwb-hot-heat-tile-bottom">
                  <b className={pct ? `is-${pct.tone}` : undefined}>{pct?.text || '—'}</b>
                  {crowdPct != null ? (
                    <span className="rwb-hot-heat-tile-crowd">拥{Math.round(crowdPct)}%</span>
                  ) : null}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}

function HotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const hot = props.hot;
  const [engineMode, setEngineMode] = useState(() => Boolean(hot && hot.view !== 'events'));
  const [activeChannel, setActiveChannel] = useState<string>('全市场');
  const [activeStageFilter, setActiveStageFilter] = useState<string>('all');
  const [sortMode, setSortMode] = useState<'heat' | 'catalyst' | 'excess' | 'pulse'>('heat');
  const [viewMode, setViewMode] = useState<'cards' | 'table'>('cards');
  const [radarOpen, setRadarOpen] = useState<boolean>(true);
  const [chartMode, setChartMode] = useState<'quadrant' | 'heatmap'>('quadrant');
  const [radarMetric, setRadarMetric] = useState<'return5d' | 'excess5d'>('return5d');
  const [expandedFlashId, setExpandedFlashId] = useState<string | null>(null);
  const [sidebarTab, setSidebarTab] = useState<string>('daily_reading');
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareDrawerOpen, setCompareDrawerOpen] = useState<boolean>(false);
  const [clusterQuery, setClusterQuery] = useState<string>('');
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    const hash = window.location?.hash || '';
    const qIdx = hash.indexOf('?');
    if (qIdx < 0) return null;
    return new URLSearchParams(hash.slice(qIdx + 1)).get('theme');
  });
  const [refKindFilter, setRefKindFilter] = useState<string>('全部');
  const [detailRightTab, setDetailRightTab] = useState<'events' | 'reports' | 'wechat'>('events');
  const [trackedMap, setTrackedMap] = useState<Record<string, TrackedThemeItem>>({});
  const [trackingBusyId, setTrackingBusyId] = useState<string | null>(null);
  const [enrichmentMap, setEnrichmentMap] = useState<
    Record<string, { loading: boolean; data: HotThemeEnrichment | null; error: string }>
  >({});
  const [aihotDrawer, setAihotDrawer] = useState<{
    open: boolean;
    mode: 'digest' | 'story';
    kind: 'daily' | 'weekly' | 'monthly';
    loading: boolean;
    digest: RemoteAihotDigest | null;
    story: RemoteAihotStory | null;
    error: string;
  }>({
    open: false,
    mode: 'digest',
    kind: 'daily',
    loading: false,
    digest: null,
    story: null,
    error: '',
  });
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

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return undefined;
    const syncThemeFromHash = () => {
      const hash = window.location?.hash || '';
      const qIdx = hash.indexOf('?');
      if (qIdx < 0) return;
      const themeParam = new URLSearchParams(hash.slice(qIdx + 1)).get('theme');
      if (themeParam) {
        setEngineMode(false);
        setSelectedClusterId(themeParam);
      }
    };
    window.addEventListener('hashchange', syncThemeFromHash);
    return () => window.removeEventListener('hashchange', syncThemeFromHash);
  }, []);

  useEffect(() => {
    if (typeof fetch !== 'function') return undefined;
    let cancelled = false;
    void fetch('/api/research/hot/tracked', {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((json) => {
        if (cancelled || !json || !Array.isArray(json.items)) return;
        const map: Record<string, TrackedThemeItem> = {};
        for (const item of json.items as TrackedThemeItem[]) {
          if (item?.theme_id) map[item.theme_id] = item;
        }
        setTrackedMap(map);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [hot?.insights?.retrievedAt]);

  const loadThemeEnrichment = (themeId: string, forceRefresh = false) => {
    setEnrichmentMap((prev) => ({
      ...prev,
      [themeId]: {
        loading: true,
        data: prev[themeId]?.data || null,
        error: '',
      },
    }));
    void fetch(
      `/api/research/hot/insights/${encodeURIComponent(themeId)}/enrich?refresh=${forceRefresh ? 'true' : 'false'}`,
      { credentials: 'same-origin', headers: { Accept: 'application/json' } },
    )
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as HotThemeEnrichment;
      })
      .then((data) => {
        setEnrichmentMap((prev) => ({
          ...prev,
          [themeId]: { loading: false, data, error: '' },
        }));
      })
      .catch(() => {
        setEnrichmentMap((prev) => ({
          ...prev,
          [themeId]: {
            loading: false,
            data: prev[themeId]?.data || null,
            error: '卖方增强资料加载失败，可稍后重试。',
          },
        }));
      });
  };

  useEffect(() => {
    if (!selectedClusterId) return;
    const existing = enrichmentMap[selectedClusterId];
    if (!existing) {
      loadThemeEnrichment(selectedClusterId, false);
    }
  }, [selectedClusterId]);

  const toggleTrackCluster = (cluster: HotInsightCluster) => {
    const isTracked = Boolean(trackedMap[cluster.id]);
    setTrackingBusyId(cluster.id);
    if (isTracked) {
      void fetch(`/api/research/hot/tracked/${encodeURIComponent(cluster.id)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'X-Research-User-Action': '?1' },
      })
        .then((res) => {
          if (!res.ok) throw new Error();
          setTrackedMap((prev) => {
            const next = { ...prev };
            delete next[cluster.id];
            return next;
          });
        })
        .catch(() => {})
        .finally(() => setTrackingBusyId(null));
    } else {
      void fetch('/api/research/hot/tracked', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          theme_id: cluster.id,
          name: cluster.name,
          baseline_return_5d: cluster.market?.return5d ?? null,
          baseline_doc_count: cluster.docCount || 0,
          beneficiaries: cluster.beneficiaries.slice(0, 6).map((b) => ({
            symbol: b.symbol,
            name: b.name,
          })),
          milestones: cluster.milestones.slice(0, 4),
        }),
      })
        .then(async (res) => {
          if (!res.ok) throw new Error();
          const json = await res.json();
          if (json?.item?.theme_id) {
            setTrackedMap((prev) => ({ ...prev, [json.item.theme_id]: json.item }));
          }
        })
        .catch(() => {})
        .finally(() => setTrackingBusyId(null));
    }
  };

  const openAihotDigest = (kind: 'daily' | 'weekly' | 'monthly' = 'daily') => {
    setAihotDrawer({
      open: true,
      mode: 'digest',
      kind,
      loading: true,
      digest: null,
      story: null,
      error: '',
    });
    void fetch(`/api/research/hot/aihot/digest?kind=${kind}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotDigest;
      })
      .then((digest) => {
        setAihotDrawer((prev) => ({ ...prev, loading: false, digest, error: '' }));
      })
      .catch(() => {
        setAihotDrawer((prev) => ({
          ...prev,
          loading: false,
          error: 'AIHOT 远程简报加载失败，请稍后重试。',
        }));
      });
  };

  const openAihotStory = (storyId: string) => {
    setAihotDrawer((prev) => ({
      ...prev,
      open: true,
      mode: 'story',
      loading: true,
      story: null,
      error: '',
    }));
    void fetch(`/api/research/hot/aihot/story/${encodeURIComponent(storyId)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotStory;
      })
      .then((story) => {
        setAihotDrawer((prev) => ({ ...prev, loading: false, story, error: '' }));
      })
      .catch(() => {
        setAihotDrawer((prev) => ({
          ...prev,
          loading: false,
          error: 'AIHOT 故事时间线加载失败，请稍后重试。',
        }));
      });
  };

  if (!hot) return null;

  const insights = hot.insights;
  const watchlistItems = hot.watchlistItems || [];
  const allClusters = insights?.clusters || [];
  const watchlistExactMatch = (c: HotInsightCluster): boolean => {
    if (!watchlistItems.length) return false;
    const benCodes = new Set(c.beneficiaries.map((b) => b.symbol.toUpperCase()));
    const benBases = new Set(c.beneficiaries.map((b) => b.symbol.split('.')[0].toUpperCase()));
    return watchlistItems.some((w) => {
      const norm = w.asset.toUpperCase();
      const base = norm.split('.')[0];
      return benCodes.has(norm) || (base.length >= 5 && benBases.has(base));
    });
  };
  const watchlistMatchCluster = (c: HotInsightCluster): boolean => {
    if (trackedMap[c.id]) return true;
    if (watchlistExactMatch(c)) return true;
    if (!watchlistItems.length) return false;
    const text = `${c.name} ${c.title} ${c.thesis} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
    return watchlistItems.some((w) => w.name.length >= 2 && text.includes(w.name.toLowerCase()));
  };
  const watchlistClusterCount = allClusters.filter(watchlistMatchCluster).length;
  const channelFilteredClusters = allClusters.filter((c) => {
    if (activeChannel === '自选' && !watchlistMatchCluster(c)) return false;
    if (
      activeChannel !== '全市场' &&
      activeChannel !== '自选' &&
      !c.channelBuckets.includes(activeChannel)
    ) {
      return false;
    }
    const q = clusterQuery.trim().toLowerCase();
    if (q) {
      const hay = `${c.name} ${c.title} ${c.thesis} ${c.chainRaw || ''} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const stageCounts = {
    catalyst_start: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'catalyst_start').length,
    main_trend: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'main_trend').length,
    high_divergence: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'high_divergence').length,
    cooling: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'cooling').length,
  };
  const filteredClusters = channelFilteredClusters
    .filter((c) => activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter)
    .sort((a, b) => {
      if (activeChannel === '自选') {
        const aTracked = trackedMap[a.id] ? 1 : 0;
        const bTracked = trackedMap[b.id] ? 1 : 0;
        if (aTracked !== bTracked) return bTracked - aTracked;
      }
      if (sortMode === 'catalyst') {
        const diff = (b.catalystPriority ?? 50) - (a.catalystPriority ?? 50);
        if (diff !== 0) return diff;
      } else if (sortMode === 'excess') {
        const aEx = a.market?.excess5d ?? a.market?.return5d ?? -999;
        const bEx = b.market?.excess5d ?? b.market?.return5d ?? -999;
        if (bEx !== aEx) return bEx - aEx;
      } else if (sortMode === 'pulse') {
        const diff = (b.recentFlashCount || 0) - (a.recentFlashCount || 0);
        if (diff !== 0) return diff;
      }
      return b.heatScore - a.heatScore;
    });
  const selectedCluster = selectedClusterId
    ? allClusters.find((c) => c.id === selectedClusterId) || null
    : null;
  const selectedEnrichment = selectedCluster ? enrichmentMap[selectedCluster.id] : undefined;
  const activeBriefings = useMemo(
    () => (insights?.briefings || []).filter((b) => (b.items?.length || 0) > 0),
    [insights?.briefings],
  );
  const resolvedSidebarBriefing = useMemo(() => {
    if (!activeBriefings.length) return null;
    return activeBriefings.find((b) => b.id === sidebarTab) || activeBriefings[0];
  }, [activeBriefings, sidebarTab]);
  const triggerHotHarness = (cluster: HotInsightCluster) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    const enrichData = enrichmentMap[cluster.id]?.data || null;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(cluster.name || cluster.group),
          prompt: buildHotClusterHarnessPrompt(cluster, enrichData),
          statusMessage: `已带入热点主线「${cluster.name}」四维上下文到 Harness 深度推演（未自动发送）`,
        },
      }),
    );
  };
  const triggerQuickHarnessPrompt = (title: string, context: string, groupHint?: string) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(groupHint || title),
          prompt: `请基于以下投研线索做买方影响评估与受益/受损标的拆解：\n- 线索标题：${title}\n- 关键内容：${context}\n请给出产业链传导路径、预期差及后续验证指标。`,
          statusMessage: `已带入「${title.slice(0, 20)}」到 Harness 推演（未自动发送）`,
        },
      }),
    );
  };
  const toggleCompareCluster = (themeId: string) => {
    setCompareIds((prev) => {
      if (prev.includes(themeId)) return prev.filter((id) => id !== themeId);
      if (prev.length >= 3) return [...prev.slice(1), themeId];
      return [...prev, themeId];
    });
  };
  const compareClusters = useMemo(
    () =>
      compareIds
        .map((id) => allClusters.find((c) => c.id === id))
        .filter((c): c is HotInsightCluster => Boolean(c)),
    [compareIds, allClusters],
  );
  const triggerMorningBriefHarness = () => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: 'strategy',
          prompt: buildHotMorningBriefPrompt(allClusters, activeBriefings),
          statusMessage: '已打包今日全市场 27 条主线全景与甜点区到 Harness 晨会简报（未自动发送）',
        },
      }),
    );
  };
  const triggerCompareHarness = () => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function' || compareClusters.length < 2) return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: 'strategy',
          prompt: buildHotComparePrompt(compareClusters),
          statusMessage: `已带入 ${compareClusters.map((c) => c.name).join(' vs ')} 横向赔率对比到 Harness（未自动发送）`,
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
                自选 / 追踪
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
                  title={sec}
                  aria-label={sec}
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {shortSectorLabel(sec)}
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
                  title={sec}
                  aria-label={sec}
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {shortSectorLabel(sec)}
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
                <button
                  type="button"
                  className="rwb-wl-text-toggle rwb-hot-engine-more"
                  title="本地热点引擎管理（高级）"
                  aria-label="本地热点引擎管理"
                  onClick={() => setEngineMode(true)}
                >
                  ⋯
                </button>
              ) : null}
            </div>
          </div>

          {!selectedCluster ? (
            <div className="rwb-hot-split-layout">
              <section className="rwb-hot-main" aria-label="热点主线排行">
                {!hotInitialLoading && channelFilteredClusters.length > 0 ? (
                  <div className="rwb-hot-command-bar">
                    <div className="rwb-hot-stage-tabs" role="group" aria-label="交易阶段快筛">
                      {[
                        { id: 'all', label: '全部阶段', count: channelFilteredClusters.length, tone: 'neutral' },
                        { id: 'catalyst_start', label: '催化启动', count: stageCounts.catalyst_start, tone: 'emerald' },
                        { id: 'main_trend', label: '主升趋势', count: stageCounts.main_trend, tone: 'blue' },
                        { id: 'high_divergence', label: '高位分歧', count: stageCounts.high_divergence, tone: 'amber' },
                        { id: 'cooling', label: '回调观察', count: stageCounts.cooling, tone: 'slate' },
                      ]
                        .filter((item) => item.id === 'all' || item.count > 0)
                        .map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            className={`rwb-hot-stage-tab is-${item.tone}${activeStageFilter === item.id ? ' is-active' : ''}`}
                            aria-pressed={activeStageFilter === item.id}
                            onClick={() => setActiveStageFilter(item.id)}
                          >
                            {item.id !== 'all' ? (
                              <span className={`rwb-hot-stage-dot is-${item.tone}`} aria-hidden="true" />
                            ) : null}
                            <span>{item.label}</span>
                            <b>{item.count}</b>
                          </button>
                        ))}
                    </div>

                    <div className="rwb-hot-command-right">
                      <div className="rwb-intel-mode-switch" role="group" aria-label="买方排序切片">
                        {(
                          [
                            { id: 'heat', label: '热度' },
                            { id: 'catalyst', label: '甜点优先' },
                            { id: 'excess', label: '5日超额' },
                            { id: 'pulse', label: '24h异动' },
                          ] as const
                        ).map((opt) => (
                          <button
                            key={opt.id}
                            type="button"
                            className={`rwb-intel-mode-btn${sortMode === opt.id ? ' is-active' : ''}`}
                            aria-pressed={sortMode === opt.id}
                            onClick={() => setSortMode(opt.id)}
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>

                      <div className="rwb-intel-mode-switch" role="group" aria-label="视图切换">
                        <button
                          type="button"
                          className={`rwb-intel-mode-btn${viewMode === 'cards' ? ' is-active' : ''}`}
                          aria-pressed={viewMode === 'cards'}
                          onClick={() => setViewMode('cards')}
                        >
                          列表
                        </button>
                        <button
                          type="button"
                          className={`rwb-intel-mode-btn${viewMode === 'table' ? ' is-active' : ''}`}
                          aria-pressed={viewMode === 'table'}
                          onClick={() => setViewMode('table')}
                        >
                          数据表
                        </button>
                      </div>

                      {!radarOpen && channelFilteredClusters.length >= 2 ? (
                        <button
                          type="button"
                          className="rwb-hot-radar-toggle"
                          onClick={() => setRadarOpen(true)}
                        >
                          全景图
                        </button>
                      ) : null}

                      <button
                        type="button"
                        className="rwb-hot-morning-btn"
                        title="打包今日主线全景、甜点区与全球研读到 Harness 生成晨会简报"
                        onClick={triggerMorningBriefHarness}
                      >
                        今日晨报
                      </button>
                    </div>
                  </div>
                ) : null}

                {compareClusters.length > 0 ? (
                  <div className="rwb-hot-compare-bar" role="region" aria-label="主线横向对比栏">
                    <div className="rwb-hot-compare-chips">
                      <span className="rwb-hot-compare-label">对比栏 ({compareClusters.length}/3)</span>
                      {compareClusters.map((cc) => (
                        <span key={cc.id} className="rwb-hot-compare-chip">
                          {cc.name}
                          <button
                            type="button"
                            aria-label={`移除 ${cc.name}`}
                            onClick={() => toggleCompareCluster(cc.id)}
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                    <div className="rwb-hot-compare-actions">
                      <button
                        type="button"
                        className="rwb-hot-compare-go"
                        disabled={compareClusters.length < 2}
                        onClick={() => setCompareDrawerOpen(true)}
                      >
                        {compareClusters.length < 2 ? '再选 1 条对比' : '赔率对比'}
                      </button>
                      <button
                        type="button"
                        className="rwb-hot-inline-act"
                        onClick={() => {
                          setCompareIds([]);
                          setCompareDrawerOpen(false);
                        }}
                      >
                        清空
                      </button>
                    </div>
                  </div>
                ) : null}

                {!hotInitialLoading && radarOpen && channelFilteredClusters.length >= 2 ? (
                  <HotOverviewVisual
                    clusters={channelFilteredClusters}
                    activeStageFilter={activeStageFilter}
                    chartMode={chartMode}
                    onChartModeChange={setChartMode}
                    metric={radarMetric}
                    onMetricChange={setRadarMetric}
                    onSelectCluster={(cluster) => {
                      setSelectedClusterId(cluster.id);
                      setRefKindFilter('全部');
                      setDetailRightTab('events');
                    }}
                    onCollapse={() => setRadarOpen(false)}
                  />
                ) : null}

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
                    {activeChannel !== '全市场' || clusterQuery || activeStageFilter !== 'all' ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setActiveChannel('全市场');
                          setActiveStageFilter('all');
                          setClusterQuery('');
                        }}
                      >
                        查看全市场热点
                      </Button>
                    ) : null}
                  </div>
                ) : viewMode === 'table' ? (
                  <div className="rwb-hot-matrix-table-wrap">
                    <table className="rwb-hot-matrix-table">
                      <thead>
                        <tr>
                          <th>#</th>
                          <th>主线 / 核心催化</th>
                          <th>阶段</th>
                          <th className="is-num">5日</th>
                          <th className="is-num">1日</th>
                          <th className="is-num">20日</th>
                          <th className="is-num">5日超额</th>
                          <th>行业拥挤度</th>
                          <th>核心标的</th>
                          <th className="is-num">脉冲</th>
                          <th aria-label="操作" />
                        </tr>
                      </thead>
                      <tbody>
                        {filteredClusters.map((c, idx) => {
                          const ret5 = formatPctChip(c.market?.return5d);
                          const ret1 = formatPctChip(c.market?.return1d);
                          const ret20 = formatPctChip(c.market?.return20d);
                          const ex5 = formatPctChip(c.market?.excess5d);
                          const stage = c.tradingStage;
                          const cleanSubtitle = stripHotTitlePrefix(c.name, c.title);
                          const showSubtitle = cleanSubtitle && cleanSubtitle !== c.name;
                          const tracked = Boolean(trackedMap[c.id]);
                          const crowdPct = stage?.crowdingPct;
                          const crowdTone =
                            crowdPct == null
                              ? 'neutral'
                              : crowdPct >= 75
                                ? 'high'
                                : crowdPct >= 40
                                  ? 'mid'
                                  : 'low';
                          return (
                            <tr
                              key={c.id}
                              className={`rwb-hot-matrix-tr${stage ? ` is-stage-${stage.tone}` : ''}`}
                              onClick={() => {
                                setSelectedClusterId(c.id);
                                setRefKindFilter('全部');
                                setDetailRightTab('events');
                              }}
                            >
                              <td className="rwb-hot-td-rank">
                                <span className={idx < 3 ? 'is-top3' : undefined}>{c.rank}</span>
                              </td>
                              <td className="rwb-hot-td-theme">
                                <strong>{c.name}</strong>
                                {showSubtitle ? <span>{cleanSubtitle}</span> : null}
                              </td>
                              <td>
                                {stage ? (
                                  <span className={`rwb-hot-stage-pill is-${stage.tone}`}>
                                    {stage.label}
                                  </span>
                                ) : (
                                  '—'
                                )}
                              </td>
                              <td className={`is-num is-strong${ret5 ? ` is-${ret5.tone}` : ''}`}>
                                {ret5?.text || '—'}
                              </td>
                              <td className={`is-num${ret1 ? ` is-${ret1.tone}` : ''}`}>
                                {ret1?.text || '—'}
                              </td>
                              <td className={`is-num${ret20 ? ` is-${ret20.tone}` : ''}`}>
                                {ret20?.text || '—'}
                              </td>
                              <td className={`is-num${ex5 ? ` is-${ex5.tone}` : ''}`}>
                                {ex5?.text || '—'}
                              </td>
                              <td className="rwb-hot-td-crowd">
                                {stage?.industryName ? (
                                  <div className="rwb-hot-crowd-mini">
                                    <span>
                                      {stage.industryName}{' '}
                                      {crowdPct != null ? `${Math.round(crowdPct)}%` : ''}
                                    </span>
                                    {crowdPct != null ? (
                                      <i className={`rwb-hot-crowd-bar is-${crowdTone}`}>
                                        <b style={{ width: `${Math.max(8, Math.min(100, crowdPct))}%` }} />
                                      </i>
                                    ) : null}
                                  </div>
                                ) : (
                                  '—'
                                )}
                              </td>
                              <td className="rwb-hot-td-stocks" onClick={(e) => e.stopPropagation()}>
                                {c.beneficiaries.slice(0, 2).map((b) => (
                                  <a
                                    key={b.symbol}
                                    className="rwb-hot-td-stock-link"
                                    href={buildDiscoveryAssetHref(
                                      b.symbol,
                                      b.market === 'INDEX' ? 'index' : 'stock',
                                      'overview',
                                    )}
                                  >
                                    {b.name}
                                  </a>
                                ))}
                              </td>
                              <td className="is-num">
                                {(c.recentFlashCount || 0) > 0 ? (
                                  <span className="rwb-hot-flash-count">+{c.recentFlashCount}</span>
                                ) : (
                                  <span className="muted">{c.docCount}</span>
                                )}
                              </td>
                              <td className="rwb-hot-td-act" onClick={(e) => e.stopPropagation()}>
                                <button
                                  type="button"
                                  className={`rwb-hot-inline-act${compareIds.includes(c.id) ? ' is-compared' : ''}`}
                                  title="加入主线横向对比（最多3条）"
                                  onClick={() => toggleCompareCluster(c.id)}
                                >
                                  {compareIds.includes(c.id) ? '✓对比' : '+对比'}
                                </button>
                                <button
                                  type="button"
                                  className={`rwb-hot-icon-btn${tracked ? ' is-tracked' : ''}`}
                                  disabled={trackingBusyId === c.id}
                                  title={tracked ? '取消追踪主线' : '加入主线追踪'}
                                  onClick={() => toggleTrackCluster(c)}
                                >
                                  {tracked ? '★' : '☆'}
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="rwb-hot-cluster-list">
                    {filteredClusters.map((c, idx) => {
                      const ret5 = formatPctChip(c.market?.return5d);
                      const ret1 = formatPctChip(c.market?.return1d);
                      const ret20 = formatPctChip(c.market?.return20d);
                      const ex5 = formatPctChip(c.market?.excess5d);
                      const cleanSubtitle = stripHotTitlePrefix(c.name, c.title);
                      const showSubtitle = Boolean(cleanSubtitle && cleanSubtitle !== c.name);
                      const stage = c.tradingStage;
                      const tracked = trackedMap[c.id];
                      const exactWl = watchlistExactMatch(c);
                      const heatPct = Math.max(20, Math.min(100, c.heatScore));
                      const crowdPct = stage?.crowdingPct;
                      const crowdTone =
                        crowdPct == null
                          ? 'neutral'
                          : crowdPct >= 75
                            ? 'high'
                            : crowdPct >= 40
                              ? 'mid'
                              : 'low';
                      const flashExpanded = expandedFlashId === c.id;
                      return (
                        <article
                          key={c.id}
                          className={`rwb-hot-cluster-row is-matrix${stage ? ` is-stage-${stage.tone}` : ''}${idx < 3 ? ' is-top-tier' : ''}`}
                          onClick={() => {
                            setSelectedClusterId(c.id);
                            setRefKindFilter('全部');
                            setDetailRightTab('events');
                          }}
                        >
                          <div className="rwb-hot-rank-col">
                            <span className={`rwb-hot-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                              {c.rank}
                            </span>
                            <span className="rwb-hot-heat-tag">{c.heatScore}</span>
                            <span className="rwb-hot-heat-bar" aria-hidden="true">
                              <i style={{ width: `${heatPct}%` }} />
                            </span>
                          </div>

                          <div className="rwb-hot-cluster-body">
                            <div className="rwb-hot-card-headline-row">
                              <h3 className="rwb-hot-card-primary-name">{c.name}</h3>
                              {showSubtitle ? (
                                <span className="rwb-hot-card-catalyst">· {cleanSubtitle}</span>
                              ) : null}
                              <div className="rwb-hot-card-badges">
                                {stage ? (
                                  <span
                                    className={`rwb-hot-stage-pill is-${stage.tone}`}
                                    title={stage.reason || stage.label}
                                  >
                                    {stage.label}
                                  </span>
                                ) : null}
                                {tracked ? (
                                  <span className="rwb-hot-tracked-pill">
                                    已追踪
                                    {(tracked.delta_doc_count || 0) > 0
                                      ? ` +${tracked.delta_doc_count}`
                                      : ''}
                                  </span>
                                ) : exactWl ? (
                                  <span className="rwb-hot-watch-exact-pill">自选</span>
                                ) : null}
                              </div>
                            </div>

                            {c.thesis ? <p className="rwb-hot-cluster-thesis">{c.thesis}</p> : null}

                            {c.chainSteps.length >= 2 ? (
                              <div className="rwb-hot-inline-chain" aria-label="产业链传导">
                                {c.chainSteps.slice(0, 3).map((step, sIdx) => (
                                  <React.Fragment key={sIdx}>
                                    {sIdx > 0 ? <span className="rwb-hot-chain-arrow">→</span> : null}
                                    <span className="rwb-hot-chain-node">{step}</span>
                                  </React.Fragment>
                                ))}
                              </div>
                            ) : null}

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
                              <div
                                className="rwb-hot-card-actions"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {(c.recentFlashCount || 0) > 0 ? (
                                  <button
                                    type="button"
                                    className={`rwb-hot-flash-btn${flashExpanded ? ' is-open' : ''}`}
                                    aria-expanded={flashExpanded}
                                    onClick={() =>
                                      setExpandedFlashId((prev) => (prev === c.id ? null : c.id))
                                    }
                                  >
                                    24h +{c.recentFlashCount} 快讯
                                  </button>
                                ) : null}
                                <button
                                  type="button"
                                  className={`rwb-hot-inline-act${compareIds.includes(c.id) ? ' is-compared' : ''}`}
                                  title="加入主线横向对比（最多 3 条）"
                                  onClick={() => toggleCompareCluster(c.id)}
                                >
                                  {compareIds.includes(c.id) ? '✓ 对比中' : '+ 对比'}
                                </button>
                                <button
                                  type="button"
                                  className={`rwb-hot-inline-act${tracked ? ' is-tracked' : ''}`}
                                  disabled={trackingBusyId === c.id}
                                  title={tracked ? '取消追踪主线' : '加入主线追踪'}
                                  onClick={() => toggleTrackCluster(c)}
                                >
                                  {tracked ? '★ 已追踪' : '☆ 追踪'}
                                </button>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  data-logic-intake-handoff={c.id}
                                  onClick={() =>
                                    handoffToLogicIntake({
                                      title: c.title || c.name,
                                      text:
                                        [
                                          c.thesis,
                                          c.recentChange,
                                          c.chainSteps.length ? `产业链：${c.chainSteps.join(' → ')}` : '',
                                          ...c.divergences
                                            .slice(0, 3)
                                            .map((d) => `${d.thesis}${d.verify ? `（验证：${d.verify}）` : ''}`),
                                        ]
                                          .map((p) => String(p || '').trim())
                                          .filter(Boolean)
                                          .join('\n\n') || c.name,
                                      source_label: '热点洞察主线',
                                      evidence_tier: 'L2',
                                      doc_date: c.market?.asOf,
                                      target_symbol: c.beneficiaries[0]?.symbol,
                                    })
                                  }
                                >
                                  <ShellIcon name="layers" />
                                  <span>送入逻辑拆解</span>
                                </Button>
                                <button
                                  type="button"
                                  className="rwb-hot-inline-act is-accent"
                                  title="带入 Harness 深度推演"
                                  onClick={() => triggerHotHarness(c)}
                                >
                                  推演
                                </button>
                              </div>
                            </div>

                            {flashExpanded && c.recentFlashes?.length ? (
                              <div
                                className="rwb-hot-inline-flash-panel"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {c.recentFlashes.slice(0, 3).map((fl) => (
                                  <div key={fl.id} className="rwb-hot-inline-flash-item">
                                    <span className="rwb-hot-inline-flash-src">
                                      {fl.source || '快讯'}
                                    </span>
                                    <strong className="rwb-hot-inline-flash-title">{fl.title}</strong>
                                    {fl.publishedAt ? (
                                      <time>{fl.publishedAt.slice(11, 16) || fl.publishedAt}</time>
                                    ) : null}
                                  </div>
                                ))}
                              </div>
                            ) : null}
                          </div>

                          <div className="rwb-hot-telemetry-col" aria-label="行情与拥挤度指标">
                            <div className="rwb-hot-tele-hero">
                              <div className="rwb-hot-tele-hero-left">
                                <span className="rwb-hot-tele-k">5日</span>
                                <HotMicroSparkline
                                  points={c.market?.trendPoints}
                                  tone={ret5?.tone || ret20?.tone}
                                />
                              </div>
                              <strong className={`rwb-hot-tele-v${ret5 ? ` is-${ret5.tone}` : ''}`}>
                                {ret5?.text || '—'}
                              </strong>
                            </div>
                            <div className="rwb-hot-tele-subgrid">
                              <div>
                                <span>1日</span>
                                <b className={ret1 ? `is-${ret1.tone}` : undefined}>
                                  {ret1?.text || '—'}
                                </b>
                              </div>
                              <div>
                                <span>超额</span>
                                <b className={ex5 ? `is-${ex5.tone}` : undefined}>
                                  {ex5?.text || '—'}
                                </b>
                              </div>
                              <div>
                                <span>20日</span>
                                <b className={ret20 ? `is-${ret20.tone}` : undefined}>
                                  {ret20?.text || '—'}
                                </b>
                              </div>
                            </div>
                            {stage?.industryName ? (
                              <div
                                className="rwb-hot-tele-crowd"
                                title={`中信行业拥挤度：${stage.industryName} ${crowdPct != null ? `${Math.round(crowdPct)}%` : ''} (${stage.crowdingLabel || ''}${stage.crowdingDirection ? ` · ${stage.crowdingDirection}` : ''})`}
                              >
                                <div className="rwb-hot-tele-crowd-head">
                                  <span>
                                    {stage.industryName}
                                    {stage.crowdingDirection ? (
                                      <em className="rwb-hot-crowd-dir"> · {stage.crowdingDirection}</em>
                                    ) : null}
                                  </span>
                                  <b>
                                    {crowdPct != null ? `${Math.round(crowdPct)}%` : stage.crowdingLabel}
                                  </b>
                                </div>
                                {crowdPct != null ? (
                                  <span className={`rwb-hot-crowd-bar is-${crowdTone}`}>
                                    <b style={{ width: `${Math.max(8, Math.min(100, crowdPct))}%` }} />
                                  </span>
                                ) : null}
                              </div>
                            ) : null}
                            <div className="rwb-hot-tele-foot">
                              <span>
                                {c.docCount} 事件 · {c.divergences.length} 分歧
                              </span>
                              <span className="rwb-hot-tele-arrow">›</span>
                            </div>
                          </div>
                        </article>
                      );
                    })}
                  </div>
                )}
              </section>

              <aside className="rwb-hot-sidebar" aria-label="精选研读与科技情报">
                {hotInitialLoading ? (
                  <section className="rwb-news-side-card">
                    <h2 className="rwb-news-side-title">全球研读与科技榜</h2>
                    <div className="rwb-news-skeleton-side" aria-hidden="true">
                      {[0, 1, 2, 3].map((idx) => (
                        <div key={idx} className="rwb-news-skeleton-rank">
                          <span className={`rwb-skel rwb-skel-rank-bar is-w${(idx % 3) + 1}`} />
                        </div>
                      ))}
                    </div>
                  </section>
                ) : activeBriefings.length ? (
                  <section className="rwb-hot-side-deck">
                    <div className="rwb-hot-side-tabs" role="tablist" aria-label="右侧情报名单">
                      {activeBriefings.map((b) => {
                        const shortTitle =
                          b.id === 'daily_reading'
                            ? '全球研读'
                            : b.id === 'aihot'
                              ? 'AI 科技榜'
                              : '反证催化';
                        const isActive = resolvedSidebarBriefing?.id === b.id;
                        return (
                          <button
                            key={b.id}
                            type="button"
                            role="tab"
                            aria-selected={isActive}
                            className={`rwb-hot-side-tab${isActive ? ' is-active' : ''}`}
                            onClick={() => setSidebarTab(b.id)}
                          >
                            <span>{shortTitle}</span>
                            <b>{b.items?.length || 0}</b>
                          </button>
                        );
                      })}
                    </div>

                    {resolvedSidebarBriefing ? (
                      <div className="rwb-hot-side-pane">
                        {resolvedSidebarBriefing.id === 'aihot' &&
                        resolvedSidebarBriefing.mode === 'remote_mcp' ? (
                          <div className="rwb-hot-side-header">
                            <div className="rwb-hot-side-title-group">
                              <span className="rwb-hot-side-badge">
                                aihot.news · {resolvedSidebarBriefing.badge || '实时'}
                              </span>
                            </div>
                            <button
                              type="button"
                              className="rwb-hot-side-link"
                              onClick={() => openAihotDigest('daily')}
                            >
                              日报/周报 ›
                            </button>
                          </div>
                        ) : null}

                        <div className="rwb-hot-side-list">
                          {(resolvedSidebarBriefing.items || []).slice(0, 10).map((it, idx) => {
                            const isRemoteAihot =
                              resolvedSidebarBriefing.id === 'aihot' &&
                              resolvedSidebarBriefing.mode === 'remote_mcp';
                            const isDaily = resolvedSidebarBriefing.id === 'daily_reading';
                            return (
                              <div
                                key={it.eventId || idx}
                                className={`rwb-hot-side-item${isRemoteAihot && it.storyId ? ' is-clickable' : ''}`}
                                onClick={() => {
                                  if (isRemoteAihot && it.storyId) {
                                    openAihotStory(it.storyId);
                                  }
                                }}
                              >
                                <div className="rwb-hot-side-item-head">
                                  {typeof it.rank === 'number' ? (
                                    <span
                                      className={`rwb-hot-side-rank${it.rank <= 3 ? ' is-top3' : ''}`}
                                    >
                                      {String(it.rank).padStart(2, '0')}
                                    </span>
                                  ) : (
                                    <span className="rwb-hot-side-index">
                                      {String(idx + 1).padStart(2, '0')}
                                    </span>
                                  )}
                                  <strong className="rwb-hot-side-item-title">{it.title}</strong>
                                </div>

                                {isRemoteAihot ? (
                                  <div className="rwb-hot-side-aihot-meta">
                                    {it.quote ? <span>{it.quote}</span> : null}
                                    <span className="rwb-hot-side-open-hint">时间线</span>
                                  </div>
                                ) : (
                                  <>
                                    {it.reason ? (
                                      <p className="rwb-hot-side-reason">{it.reason}</p>
                                    ) : null}
                                    <div className="rwb-hot-side-item-foot">
                                      <div className="rwb-hot-side-foot-left" onClick={(e) => e.stopPropagation()}>
                                        {it.matchedThemes?.length ? (
                                          it.matchedThemes.map((mt) => {
                                            const mtRet = formatPctChip(mt.return5d);
                                            return (
                                              <button
                                                key={mt.id}
                                                type="button"
                                                className="rwb-hot-side-theme-pill"
                                                title={`打开关联主线「${mt.name}」`}
                                                onClick={() => {
                                                  setSelectedClusterId(mt.id);
                                                  setRefKindFilter('全部');
                                                  setDetailRightTab('events');
                                                }}
                                              >
                                                <span>{mt.name}</span>
                                                {mtRet ? (
                                                  <b className={`is-${mtRet.tone}`}>{mtRet.text}</b>
                                                ) : null}
                                              </button>
                                            );
                                          })
                                        ) : (
                                          <>
                                            {it.kind ? (
                                              <span className="rwb-hot-side-source-tag">{it.kind}</span>
                                            ) : null}
                                            {it.quote ? (
                                              <span className="rwb-hot-side-en-orig" data-tooltip={it.quote}>
                                                {it.quote}
                                              </span>
                                            ) : null}
                                          </>
                                        )}
                                      </div>
                                      {isDaily ? (
                                        <button
                                          type="button"
                                          className="rwb-hot-side-ask"
                                          onClick={(e) => {
                                            e.stopPropagation();
                                            triggerQuickHarnessPrompt(
                                              it.title,
                                              `${it.reason || ''} ${it.quote || ''}`.trim(),
                                              '宏观与地缘',
                                            );
                                          }}
                                        >
                                          推演
                                        </button>
                                      ) : null}
                                    </div>
                                  </>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}
                  </section>
                ) : null}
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
                    财经日历
                  </a>
                  <Button
                    variant={trackedMap[selectedCluster.id] ? 'secondary' : 'secondary'}
                    size="sm"
                    disabled={trackingBusyId === selectedCluster.id}
                    onClick={() => toggleTrackCluster(selectedCluster)}
                  >
                    {trackedMap[selectedCluster.id] ? '✓ 已追踪主线' : '+ 追踪主线'}
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    data-logic-intake-handoff={selectedCluster.id}
                    onClick={() =>
                      handoffToLogicIntake({
                        title: selectedCluster.title || selectedCluster.name,
                        text:
                          [
                            selectedCluster.thesis,
                            selectedCluster.recentChange,
                            selectedCluster.chainSteps.length
                              ? `产业链：${selectedCluster.chainSteps.join(' → ')}`
                              : '',
                            ...selectedCluster.divergences
                              .slice(0, 4)
                              .map((d) => `${d.thesis}${d.verify ? `（验证：${d.verify}）` : ''}`),
                          ]
                            .map((p) => String(p || '').trim())
                            .filter(Boolean)
                            .join('\n\n') || selectedCluster.name,
                        source_label: '热点洞察详情',
                        evidence_tier: 'L2',
                        doc_date: selectedCluster.market?.asOf,
                        target_symbol: selectedCluster.beneficiaries[0]?.symbol,
                      })
                    }
                  >
                    <ShellIcon name="layers" />
                    <span>送入逻辑拆解</span>
                  </Button>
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
                        #{selectedCluster.rank} · 催化热度 {selectedCluster.heatScore}
                      </span>
                      {selectedCluster.tradingStage ? (
                        <span
                          className={`rwb-hot-stage-pill is-${selectedCluster.tradingStage.tone}`}
                          title={selectedCluster.tradingStage.reason}
                        >
                          {selectedCluster.tradingStage.label}
                          {selectedCluster.tradingStage.crowdingLabel
                            ? ` · ${selectedCluster.tradingStage.crowdingLabel}`
                            : ''}
                        </span>
                      ) : null}
                      {(selectedCluster.recentFlashCount || 0) > 0 ? (
                        <span className="rwb-hot-flash-pill">
                          24h +{selectedCluster.recentFlashCount} 快讯
                        </span>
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
                    <div className="rwb-hot-detail-title-row">
                      <h2>{selectedCluster.name}</h2>
                      {stripHotTitlePrefix(selectedCluster.name, selectedCluster.title) !==
                      selectedCluster.name ? (
                        <span className="rwb-hot-detail-subtitle">
                          {stripHotTitlePrefix(selectedCluster.name, selectedCluster.title)}
                        </span>
                      ) : null}
                    </div>
                    {selectedCluster.tradingStage?.reason ? (
                      <p className="rwb-hot-stage-reason">
                        交易阶段研判：{selectedCluster.tradingStage.reason}
                      </p>
                    ) : null}
                  </header>

                  <div className="rwb-hot-kpi-ribbon" aria-label="行情与行业量化仪表带">
                    {(() => {
                      const d1 = formatPctChip(selectedCluster.market?.return1d);
                      const d5 = formatPctChip(selectedCluster.market?.return5d);
                      const ex5 = formatPctChip(selectedCluster.market?.excess5d);
                      const d20 = formatPctChip(selectedCluster.market?.return20d);
                      const st = selectedCluster.tradingStage;
                      const cp = st?.crowdingPct;
                      const cTone =
                        cp == null ? 'neutral' : cp >= 75 ? 'high' : cp >= 40 ? 'mid' : 'low';
                      return (
                        <>
                          <div className="rwb-hot-kpi-cell">
                            <span>1日涨跌</span>
                            <strong className={d1 ? `is-${d1.tone}` : undefined}>
                              {d1?.text || '—'}
                            </strong>
                          </div>
                          <div className="rwb-hot-kpi-cell">
                            <span>5日涨跌</span>
                            <strong className={d5 ? `is-${d5.tone}` : undefined}>
                              {d5?.text || '—'}
                            </strong>
                          </div>
                          <div className="rwb-hot-kpi-cell">
                            <span>5日相对超额</span>
                            <strong className={ex5 ? `is-${ex5.tone}` : undefined}>
                              {ex5?.text || '—'}
                            </strong>
                          </div>
                          <div className="rwb-hot-kpi-cell">
                            <span>20日涨跌</span>
                            <strong className={d20 ? `is-${d20.tone}` : undefined}>
                              {d20?.text || '—'}
                            </strong>
                          </div>
                          {st?.industryName ? (
                            <>
                              <div className="rwb-hot-kpi-cell">
                                <span>中信行业</span>
                                <strong>{st.industryName}</strong>
                              </div>
                              <div className="rwb-hot-kpi-cell">
                                <span>行业拥挤度</span>
                                <strong>
                                  {st.crowdingLabel || '—'}
                                  {cp != null ? ` · ${Math.round(cp)}%` : ''}
                                </strong>
                                {cp != null ? (
                                  <span className={`rwb-hot-crowd-bar is-${cTone}`}>
                                    <b style={{ width: `${Math.max(8, Math.min(100, cp))}%` }} />
                                  </span>
                                ) : null}
                              </div>
                              <div className="rwb-hot-kpi-cell">
                                <span>趋势信号</span>
                                <strong>{st.trendLabel || '—'}</strong>
                              </div>
                              <div className="rwb-hot-kpi-cell">
                                <span>景气 / PE</span>
                                <strong>
                                  {st.prosperityScore != null ? st.prosperityScore.toFixed(1) : '—'}
                                  {' / '}
                                  {st.pe != null ? `${st.pe.toFixed(1)}x` : '—'}
                                </strong>
                              </div>
                            </>
                          ) : null}
                        </>
                      );
                    })()}
                  </div>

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

                  <section className="rwb-hot-section">
                    <div className="rwb-news-side-head">
                      <h3>卖方一致预期与评级变动（知丘）</h3>
                      <button
                        type="button"
                        className="d-text-button"
                        disabled={Boolean(selectedEnrichment?.loading)}
                        onClick={() => loadThemeEnrichment(selectedCluster.id, true)}
                      >
                        {selectedEnrichment?.loading ? '同步中…' : '刷新卖方资料'}
                      </button>
                    </div>
                    {selectedEnrichment?.data?.zhiqiu_status?.state === 'quiet_hours' ? (
                      <p className="d-inline-note">
                        {selectedEnrichment.data.zhiqiu_status.message}
                      </p>
                    ) : null}
                    {selectedEnrichment?.loading && !selectedEnrichment?.data ? (
                      <p className="d-inline-note">正在按主线核心标的拉取卖方一致预期与评级…</p>
                    ) : selectedEnrichment?.data?.consensus?.length ? (
                      <div className="rwb-hot-table-wrap">
                        <table className="rwb-hot-table">
                          <thead>
                            <tr>
                              <th>标的</th>
                              <th>机构 / 评级</th>
                              <th>目标价 / EPS</th>
                              <th>日期</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedEnrichment.data.consensus.map((row, idx) => (
                              <tr key={`${row.symbol}-${idx}`}>
                                <td>
                                  <strong>{row.name}</strong>{' '}
                                  <span className="muted">{row.symbol}</span>
                                </td>
                                <td>
                                  {row.broker || '卖方'} {row.rating ? `· ${row.rating}` : ''}
                                </td>
                                <td>
                                  {row.target_price != null ? `目标 ${row.target_price}` : '—'}
                                  {row.eps_fy1 != null ? ` / EPS ${row.eps_fy1}` : ''}
                                </td>
                                <td>{row.published_at || '—'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="d-inline-note">
                        {selectedEnrichment?.error ||
                          '暂无近期卖方一致预期记录（白天 07:30–22:30 自动同步知丘数据）。'}
                      </p>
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
                      <h2 className="rwb-news-side-title">近 24h 实时电报增量</h2>
                      <span className="rwb-hot-side-badge">
                        {selectedCluster.recentFlashes?.length || 0} 条脉冲
                      </span>
                    </div>
                    {selectedCluster.recentFlashes?.length ? (
                      <div className="rwb-hot-ref-list">
                        {selectedCluster.recentFlashes.slice(0, 6).map((fl) => (
                          <div key={fl.id} className="rwb-hot-ref-item">
                            <div className="rwb-hot-ref-meta">
                              <span className={`rwb-hot-badge${fl.origin === 'cls' ? ' is-cls' : ''}`}>
                                {fl.source || '快讯'}
                              </span>
                              {fl.matchReason ? (
                                <span className="rwb-hot-sub-hint">{fl.matchReason}</span>
                              ) : null}
                              {fl.publishedAt ? <time>{fl.publishedAt}</time> : null}
                            </div>
                            <strong>{fl.title}</strong>
                            {fl.summary ? <p>{fl.summary}</p> : null}
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="d-inline-note">
                        近 24 小时财联社与实时雷达暂无新增直接命中电报。
                      </p>
                    )}
                  </section>

                  <section className="rwb-news-side-card">
                    <div className="rwb-news-side-head">
                      <h2 className="rwb-news-side-title">多源证据与研报</h2>
                      <a
                        className="d-text-button"
                        href={`#/intel/search?kind=research&q=${encodeURIComponent(selectedCluster.name)}`}
                      >
                        查研报 ↗
                      </a>
                    </div>
                    <div className="rwb-hot-ref-tabs" role="tablist" aria-label="证据来源切换">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={detailRightTab === 'events'}
                        className={detailRightTab === 'events' ? 'active' : undefined}
                        onClick={() => setDetailRightTab('events')}
                      >
                        关联事件 ({selectedCluster.relatedEvents.length})
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={detailRightTab === 'reports'}
                        className={detailRightTab === 'reports' ? 'active' : undefined}
                        onClick={() => setDetailRightTab('reports')}
                      >
                        研报 & 纪要 ({selectedEnrichment?.data?.sell_side_reports?.length || 0})
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={detailRightTab === 'wechat'}
                        className={detailRightTab === 'wechat' ? 'active' : undefined}
                        onClick={() => setDetailRightTab('wechat')}
                      >
                        公众号热议 ({selectedEnrichment?.data?.wechat_articles?.length || 0})
                      </button>
                    </div>

                    {detailRightTab === 'events' ? (
                      <>
                        <div className="rwb-hot-ref-tabs rwb-hot-ref-subtabs">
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
                      </>
                    ) : detailRightTab === 'reports' ? (
                      <div className="rwb-hot-ref-list">
                        {selectedEnrichment?.loading && !selectedEnrichment?.data ? (
                          <p className="d-inline-note">正在加载知丘卖方研报与纪要…</p>
                        ) : selectedEnrichment?.data?.sell_side_reports?.length ? (
                          selectedEnrichment.data.sell_side_reports.map((rep, idx) => (
                            <div key={rep.id || idx} className="rwb-hot-ref-item is-report-card">
                              <div className="rwb-hot-ref-meta">
                                <span className="rwb-hot-badge">{rep.kind || '卖方研报'}</span>
                                {rep.broker ? (
                                  <span className="rwb-hot-ref-broker">{rep.broker}</span>
                                ) : null}
                                {rep.published_at ? <time>{rep.published_at}</time> : null}
                                <button
                                  type="button"
                                  className="rwb-hot-side-ask"
                                  onClick={() =>
                                    triggerQuickHarnessPrompt(
                                      rep.title,
                                      `${rep.broker || '卖方研报'}：${rep.summary || selectedCluster.thesis}`,
                                      selectedCluster.name,
                                    )
                                  }
                                >
                                  追问 ↗
                                </button>
                              </div>
                              <strong>{rep.title}</strong>
                              {rep.summary ? <p>{rep.summary}</p> : null}
                            </div>
                          ))
                        ) : (
                          <p className="d-inline-note">
                            {selectedEnrichment?.data?.zhiqiu_status?.message ||
                              '当前暂无匹配的卖方研报或纪要。'}
                          </p>
                        )}
                      </div>
                    ) : (
                      <div className="rwb-hot-ref-list">
                        {selectedEnrichment?.loading && !selectedEnrichment?.data ? (
                          <p className="d-inline-note">正在加载投研公众号文章…</p>
                        ) : selectedEnrichment?.data?.wechat_articles?.length ? (
                          selectedEnrichment.data.wechat_articles.map((art, idx) => {
                            const wxUrl = sanitizeHref(art.url || undefined);
                            return (
                              <div key={art.id || idx} className="rwb-hot-ref-item is-report-card">
                                <div className="rwb-hot-ref-meta">
                                  <span className="rwb-hot-badge">{art.account || '投研公众号'}</span>
                                  {art.published_at ? <time>{art.published_at}</time> : null}
                                  <button
                                    type="button"
                                    className="rwb-hot-side-ask"
                                    onClick={() =>
                                      triggerQuickHarnessPrompt(
                                        art.title,
                                        `${art.account || '公众号'}：${art.summary || selectedCluster.thesis}`,
                                        selectedCluster.name,
                                      )
                                    }
                                  >
                                    追问 ↗
                                  </button>
                                </div>
                                {wxUrl ? (
                                  <a href={wxUrl} {...safeExternalProps(wxUrl)}>
                                    <strong>{art.title}</strong>
                                  </a>
                                ) : (
                                  <strong>{art.title}</strong>
                                )}
                                {art.summary ? <p>{art.summary}</p> : null}
                              </div>
                            );
                          })
                        ) : (
                          <p className="d-inline-note">
                            {selectedEnrichment?.data?.zhiqiu_status?.message ||
                              '当前暂无匹配的投研公众号热议文章。'}
                          </p>
                        )}
                      </div>
                    )}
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

          {compareDrawerOpen && compareClusters.length >= 2 ? (
            <div
              className="d-drawer-backdrop rwb-news-reader-backdrop"
              onClick={(e) => {
                if (e.target === e.currentTarget) setCompareDrawerOpen(false);
              }}
            >
              <aside className="d-drawer rwb-hot-compare-drawer" aria-label="主线横向赔率对比">
                <header className="rwb-aihot-drawer-head">
                  <div>
                    <h2>主线横向赔率对比（{compareClusters.length} 条）</h2>
                    <p className="muted small">
                      并排对比交易阶段、20日动量与超额、行业拥挤度及证伪锚点
                    </p>
                  </div>
                  <div className="rwb-hot-side-head-actions">
                    <Button variant="primary" size="sm" onClick={triggerCompareHarness}>
                      带入 Harness 对比决策 ↗
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setCompareDrawerOpen(false)}
                    >
                      关闭
                    </Button>
                  </div>
                </header>
                <div className="rwb-aihot-drawer-body">
                  <div
                    className="rwb-hot-compare-grid"
                    style={{ gridTemplateColumns: `repeat(${compareClusters.length}, minmax(0, 1fr))` }}
                  >
                    {compareClusters.map((c) => {
                      const r5 = formatPctChip(c.market?.return5d);
                      const r1 = formatPctChip(c.market?.return1d);
                      const r20 = formatPctChip(c.market?.return20d);
                      const ex5 = formatPctChip(c.market?.excess5d);
                      const cp = c.tradingStage?.crowdingPct;
                      const cTone =
                        cp == null ? 'neutral' : cp >= 75 ? 'high' : cp >= 40 ? 'mid' : 'low';
                      return (
                        <section key={c.id} className="rwb-hot-compare-col">
                          <div className="rwb-hot-compare-col-head">
                            <div>
                              <span className="rwb-hot-side-rank">#{c.rank}</span>{' '}
                              <strong>{c.name}</strong>
                            </div>
                            {c.tradingStage ? (
                              <span className={`rwb-hot-stage-pill is-${c.tradingStage.tone}`}>
                                {c.tradingStage.label}
                              </span>
                            ) : null}
                          </div>

                          <div className="rwb-hot-compare-nums">
                            <div>
                              <span>5日</span>
                              <b className={r5 ? `is-${r5.tone}` : undefined}>{r5?.text || '—'}</b>
                            </div>
                            <div>
                              <span>1日</span>
                              <b className={r1 ? `is-${r1.tone}` : undefined}>{r1?.text || '—'}</b>
                            </div>
                            <div>
                              <span>超额</span>
                              <b className={ex5 ? `is-${ex5.tone}` : undefined}>{ex5?.text || '—'}</b>
                            </div>
                            <div>
                              <span>20日</span>
                              <b className={r20 ? `is-${r20.tone}` : undefined}>{r20?.text || '—'}</b>
                            </div>
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>行业拥挤度</span>
                            <div className="rwb-hot-tele-crowd-head">
                              <span>
                                {c.tradingStage?.industryName || '行业'}
                                {c.tradingStage?.crowdingDirection
                                  ? ` · ${c.tradingStage.crowdingDirection}`
                                  : ''}
                              </span>
                              <b>{cp != null ? `${Math.round(cp)}%` : '—'}</b>
                            </div>
                            {cp != null ? (
                              <span className={`rwb-hot-crowd-bar is-${cTone}`}>
                                <b style={{ width: `${Math.max(8, Math.min(100, cp))}%` }} />
                              </span>
                            ) : null}
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>核心买方逻辑</span>
                            <p>{c.thesis}</p>
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>核心受益标的</span>
                            <div className="rwb-news-stock-row">
                              {c.beneficiaries.slice(0, 4).map((b) => (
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
                                </a>
                              ))}
                            </div>
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>关键反证 / 分歧</span>
                            {c.divergences.length ? (
                              <ul className="rwb-hot-compare-list">
                                {c.divergences.slice(0, 3).map((d, di) => (
                                  <li key={di}>{d.thesis}</li>
                                ))}
                              </ul>
                            ) : (
                              <p className="muted">暂无记录</p>
                            )}
                          </div>

                          <button
                            type="button"
                            className="rwb-hot-side-link"
                            onClick={() => {
                              setCompareDrawerOpen(false);
                              setSelectedClusterId(c.id);
                              setRefKindFilter('全部');
                              setDetailRightTab('events');
                            }}
                          >
                            打开主线深度拆解 ›
                          </button>
                        </section>
                      );
                    })}
                  </div>
                </div>
              </aside>
            </div>
          ) : null}

          {aihotDrawer.open ? (
            <div
              className="d-drawer-backdrop rwb-news-reader-backdrop"
              onClick={(e) => {
                if (e.target === e.currentTarget) {
                  setAihotDrawer((prev) => ({ ...prev, open: false }));
                }
              }}
            >
              <aside className="d-drawer rwb-aihot-remote-drawer" aria-label="AIHOT 远程专题阅读">
                <header className="rwb-aihot-drawer-head">
                  <div>
                    <h2>
                      {aihotDrawer.mode === 'story'
                        ? aihotDrawer.story?.title || 'AIHOT 热点故事'
                        : `AIHOT ${aihotDrawer.kind === 'weekly' ? '周报' : aihotDrawer.kind === 'monthly' ? '月报' : '日报'}${aihotDrawer.digest?.date ? ` · ${aihotDrawer.digest.date}` : ''}`}
                    </h2>
                    <p className="muted small">来源：aihot.news 官方远程接口（免本机部署）</p>
                  </div>
                  <div className="rwb-hot-side-head-actions">
                    <div className="rwb-intel-mode-switch" role="group" aria-label="AIHOT 周期">
                      {(['daily', 'weekly', 'monthly'] as const).map((k) => (
                        <button
                          key={k}
                          type="button"
                          className={`rwb-intel-mode-btn${aihotDrawer.mode === 'digest' && aihotDrawer.kind === k ? ' is-active' : ''}`}
                          onClick={() => openAihotDigest(k)}
                        >
                          {k === 'daily' ? '日报' : k === 'weekly' ? '周报' : '月报'}
                        </button>
                      ))}
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setAihotDrawer((prev) => ({ ...prev, open: false }))}
                    >
                      关闭
                    </Button>
                  </div>
                </header>
                <div className="rwb-aihot-drawer-body">
                  {aihotDrawer.loading ? (
                    <p className="d-inline-note">正在从 aihot.news 拉取最新内容…</p>
                  ) : aihotDrawer.error ? (
                    <StatusBanner tone="warning">{aihotDrawer.error}</StatusBanner>
                  ) : aihotDrawer.mode === 'story' && aihotDrawer.story ? (
                    <div className="rwb-aihot-drawer-content">
                      {aihotDrawer.story.why_hot ? (
                        <div className="rwb-hot-thesis-box">
                          <strong>热度动因：</strong>
                          <span>{aihotDrawer.story.why_hot}</span>
                        </div>
                      ) : null}
                      {aihotDrawer.story.digest ? (
                        <p className="rwb-aihot-lead">{aihotDrawer.story.digest}</p>
                      ) : null}
                      {aihotDrawer.story.timeline?.length ? (
                        <ol className="rwb-hot-trace-list">
                          {aihotDrawer.story.timeline.map((step, idx) => (
                            <li key={idx} className="rwb-hot-trace-item">
                              <time>
                                {step.published_at || '最新'} {step.source_name ? `· ${step.source_name}` : ''}
                              </time>
                              <p>
                                <strong>{step.title}</strong>
                              </p>
                              {step.summary ? <p className="muted">{step.summary}</p> : null}
                            </li>
                          ))}
                        </ol>
                      ) : null}
                    </div>
                  ) : aihotDrawer.digest ? (
                    <div className="rwb-aihot-drawer-content">
                      {aihotDrawer.digest.lead?.title ? (
                        <div className="rwb-hot-thesis-box">
                          <strong>头条导读 · {aihotDrawer.digest.lead.title}</strong>
                          {aihotDrawer.digest.lead.summary ? (
                            <p className="rwb-hot-recent-change">{aihotDrawer.digest.lead.summary}</p>
                          ) : null}
                        </div>
                      ) : null}
                      {(aihotDrawer.digest.sections || []).map((sec, sIdx) => (
                        <section key={sIdx} className="rwb-hot-section">
                          <h3>{sec.label}</h3>
                          <div className="rwb-hot-ref-list">
                            {sec.items.map((it, iIdx) => {
                              const href = sanitizeHref(it.original_url || it.aihot_url || undefined);
                              return (
                                <div key={it.id || iIdx} className="rwb-hot-ref-item">
                                  <div className="rwb-hot-ref-meta">
                                    {it.source_name ? (
                                      <span className="rwb-hot-badge">{it.source_name}</span>
                                    ) : null}
                                  </div>
                                  {href ? (
                                    <a href={href} {...safeExternalProps(href)}>
                                      <strong>{it.title}</strong>
                                    </a>
                                  ) : (
                                    <strong>{it.title}</strong>
                                  )}
                                  {it.summary ? <p>{it.summary}</p> : null}
                                </div>
                              );
                            })}
                          </div>
                        </section>
                      ))}
                    </div>
                  ) : null}
                </div>
              </aside>
            </div>
          ) : null}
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
            <a className="rwb-button" data-variant="secondary" href="#/frameworks/entities">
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
              const targetHref = `#/frameworks/entities/${encodeURIComponent(sig.dossierId)}`;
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
                const href = `#/frameworks/entities/${encodeURIComponent(item.id)}`;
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
  tab_key: 'report' | 'announcement' | 'transcript' | 'brief' | 'quant' | 'overseas' | 'local';
  source_channel?: string;
  source_label?: string;
  attach_obj_id?: string | null;
  title: string;
  source: string;
  broker?: string;
  industry?: string;
  stock_code: string;
  stock_name: string;
  published_at: string | null;
  pages: number | null;
  has_pdf?: boolean;
  is_deep: boolean;
  is_watchlist: boolean;
  status_label: string;
  summary: string;
  body_preview?: string;
  url: string | null;
  detail_kind: string;
  detail_id: string;
}

interface ResearchDocAttachment {
  attach_obj_id?: string | null;
  filename?: string;
  url?: string | null;
  download_url?: string | null;
  pages?: number | null;
  size_bytes?: number | null;
}

interface ResearchDocDetail {
  status: string;
  title?: string;
  body: string;
  sections: Array<{ title: string; text: string }>;
  attachments?: ResearchDocAttachment[];
  attach_obj_id?: string | null;
  analysts?: string[];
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
    brief?: number;
    local: number;
  };
  channel_counts?: Record<string, number>;
  query_text?: string;
  active_source?: string;
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  knowledge_status: { configured: boolean; enabled: boolean };
  watchlist_assets: Array<{ asset: string; name: string }>;
  retrieved_at?: string;
}

function formatDocDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso.slice(0, 10) || '—';
  const d = new Date(parsed);
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${d.getFullYear()}-${mm}-${dd} ${hh}:${mi}`;
}

function formatCompactDocDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso.slice(0, 10) || '—';
  const d = new Date(parsed);
  const now = new Date();
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  if (
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  ) {
    return `${hh}:${mi}`;
  }
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  if (d.getFullYear() === now.getFullYear()) {
    return `${mm}-${dd} ${hh}:${mi}`;
  }
  return `${d.getFullYear()}-${mm}-${dd}`;
}

function formatSyncClock(ts: number | null): string {
  if (!ts) return '';
  const d = new Date(ts);
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${mi}`;
}

interface ParsedQaItem {
  badge: string;
  question: string;
  answer: string;
}

function parseResearchQaContent(
  rawText: string,
): { preface: string; items: ParsedQaItem[] } | null {
  const text = String(rawText || '').trim();
  if (!text) return null;
  const qHeaderRe =
    /(?:^|[\s\n])(?:\*\*|__)?((?:问题|问|Q)\s*(\d{1,3}))\s*[：:.．]\s*/g;
  const matches: Array<{ index: number; end: number; num: string }> = [];
  let m: RegExpExecArray | null = null;
  while ((m = qHeaderRe.exec(text)) !== null) {
    matches.push({
      index: m.index,
      end: m.index + m[0].length,
      num: m[2],
    });
  }
  if (!matches.length) return null;
  const hasExplicitAnswer = /(?:\*\*|__)?(?:回答|答|A\d*)\s*[：:]/.test(text);
  if (matches.length < 2 && !hasExplicitAnswer) return null;

  const cleanMdEdge = (s: string) =>
    s
      .trim()
      .replace(/^(?:\*\*|__)+/, '')
      .replace(/(?:\*\*|__)+$/, '')
      .trim();

  const preface = text.slice(0, matches[0].index).trim();
  const items: ParsedQaItem[] = [];
  for (let i = 0; i < matches.length; i += 1) {
    const start = matches[i].end;
    const end = i + 1 < matches.length ? matches[i + 1].index : text.length;
    const chunk = text.slice(start, end).trim();
    if (!chunk) continue;
    const ansMatch = chunk.match(
      /(?:(?:\*\*|__)\s*)?(?:^|\s+)(?:\*\*|__)?(?:回答|答|A\d*)(?:\*\*|__)?\s*[：:]\s*(?:\*\*|__)?\s*/,
    );
    let question = chunk;
    let answer = '';
    if (ansMatch && typeof ansMatch.index === 'number') {
      question = chunk.slice(0, ansMatch.index);
      answer = chunk.slice(ansMatch.index + ansMatch[0].length).trim();
    }
    items.push({
      badge: `Q${matches[i].num}`,
      question: cleanMdEdge(question) || `问题 ${matches[i].num}`,
      answer: answer.replace(/^(?:\*\*|__)\s*/, '').trim(),
    });
  }
  if (!items.length) return null;
  return { preface, items };
}

function ResearchStructuredBody({
  text,
  className,
}: {
  text: string;
  className?: string;
}) {
  const parsed = useMemo(() => parseResearchQaContent(text), [text]);
  if (!parsed) {
    const inner = (
      <div className="rwb-res-reader-body">
        <SafeMarkdown content={text} />
      </div>
    );
    return className ? <div className={className}>{inner}</div> : inner;
  }
  return (
    <div className="rwb-res-reader-body rwb-res-qa-wrap">
      {parsed.preface ? (
        <div className="rwb-res-qa-preface">
          <SafeMarkdown content={parsed.preface} />
        </div>
      ) : null}
      <div className="rwb-res-qa-list">
        {parsed.items.map((item, idx) => (
          <div key={`${item.badge}-${idx}`} className="rwb-res-qa-card">
            <div className="rwb-res-qa-q">
              <span className="rwb-res-qa-badge rwb-res-mono">{item.badge}</span>
              <p className="rwb-res-qa-q-text">{item.question}</p>
            </div>
            {item.answer ? (
              <div className="rwb-res-qa-a">
                <SafeMarkdown content={item.answer} />
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}

const RESEARCH_DATE_RANGE_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: '7d', label: '7天' },
  { value: '30d', label: '30天' },
] as const;

const RESEARCH_CHANNEL_LABELS: Record<string, string> = {
  all: '全部来源',
  zhiqiu: '知丘',
  gangtise: '岗底斯',
  gjresearch: '国金',
  eastmoney: '东财',
  golddata: 'GoldData',
  public: '海外公开',
  huayuan_quant: '金工论文',
  guosheng_quant: '高频因子',
  sec_edgar: 'SEC EDGAR',
  fed_ecb: '美联储/欧央行',
  local: '本地',
};

const RESEARCH_QUANT_SORT_OPTIONS = [
  { value: 'date', label: '最新' },
  { value: 'citations', label: '高引' },
] as const;

const RESEARCH_QUANT_PRESETS = ['因子', '深度学习', '高频', '组合', '择时', '机器学习'];

const RESEARCH_OVERSEAS_TICKERS = [
  { asset: 'NVDA.US', label: 'NVDA' },
  { asset: 'AAPL.US', label: 'AAPL' },
  { asset: 'MSFT.US', label: 'MSFT' },
  { asset: 'TSLA.US', label: 'TSLA' },
  { asset: 'META.US', label: 'META' },
  { asset: 'BRK.US', label: 'BRK' },
] as const;

const RESEARCH_DOCQA_PRESETS = [
  '用3点总结核心观点与增量变化',
  '报告中的核心盈利预测、估值与目标价是什么？',
  '有哪些主要风险提示与潜在证伪条件？',
] as const;

const RESEARCH_CHART_PRESETS = ['AI算力', '光模块', '半导体', '储能', '白酒', '宏观利率'];

interface ResearchChartItem {
  chart_id: string;
  pic_id: string;
  source_doc_id: string | null;
  title: string;
  org: string;
  authors: string[];
  doc_category: string;
  published_at: string;
  preview_url: string;
  excel_download_url: string;
  source_channel?: string;
  source_label?: string;
}

interface ResearchChartsPayload {
  items: ResearchChartItem[];
  total: number;
  query: string;
  status: string;
  note?: string;
  retrieved_at?: string;
}

function buildResearchChartHarnessPrompt(chart: ResearchChartItem): string {
  const meta = [
    chart.org,
    chart.doc_category,
    chart.authors?.length ? `作者：${chart.authors.join('、')}` : '',
    formatDocDate(chart.published_at),
  ]
    .filter(Boolean)
    .join(' · ');
  return `【研报图表深度解读】\n图表标题：${chart.title}\n来源信息：${meta}\n图表编号：${chart.pic_id}${chart.source_doc_id ? `（所属研报 ID：${chart.source_doc_id}）` : ''}\n\n请结合相关行业与最新数据：\n1. 解读该图表反映的核心行业趋势或定量拐点\n2. 核验关键口径与同类数据是否一致\n3. 给出对应的投资逻辑推演与重点跟踪指标`;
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
    detail?.analysts?.length ? `分析师：${detail.analysts.join('、')}` : '',
    doc.published_at ? `发布时间：${formatDocDate(doc.published_at)}` : '',
    detail?.attach_obj_id
      ? `知丘原版 PDF 附件编号（attach_obj_id）：${detail.attach_obj_id}（可用 read_research_report(source='zhiqiu', view='docqa'/'pdf', report_id='${detail.attach_obj_id}') 读取全文）`
      : '',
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
  const [lastSyncedAt, setLastSyncedAt] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<
    | 'all'
    | 'watchlist'
    | 'report'
    | 'announcement'
    | 'transcript'
    | 'brief'
    | 'charts'
    | 'quant'
    | 'overseas'
    | 'local'
  >('all');
  const [keyword, setKeyword] = useState(search?.routeQuery || '');
  const [serverQuery, setServerQuery] = useState(
    search?.routeQuery && !isTickerLike(search.routeQuery) ? search.routeQuery.trim() : '',
  );
  const [activeAsset, setActiveAsset] = useState(
    search?.routeQuery && isTickerLike(search.routeQuery) ? search.routeQuery.trim().toUpperCase() : '',
  );
  const [sourceChannel, setSourceChannel] = useState<string>('all');
  const [dateRange, setDateRange] = useState<'all' | '7d' | '30d'>('all');
  const [deepOnly, setDeepOnly] = useState(false);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [syntheticDoc, setSyntheticDoc] = useState<ResearchDocItem | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [activeDetail, setActiveDetail] = useState<ResearchDocDetail | null>(null);
  const detailCacheRef = useRef<Map<string, ResearchDocDetail>>(new Map());
  const docsAbortRef = useRef<AbortController | null>(null);
  const chartsAbortRef = useRef<AbortController | null>(null);
  const quantAbortRef = useRef<AbortController | null>(null);
  const overseasAbortRef = useRef<AbortController | null>(null);
  const readerScrollRef = useRef<HTMLDivElement | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [copiedDocId, setCopiedDocId] = useState<string | null>(null);
  const [showAdvancedSnapshot, setShowAdvancedSnapshot] = useState(false);
  const [docqaOpen, setDocqaOpen] = useState(false);
  const [docqaInput, setDocqaInput] = useState('');
  const [docqaLoading, setDocqaLoading] = useState(false);
  const [docqaError, setDocqaError] = useState<string | null>(null);
  const [docqaHistory, setDocqaHistory] = useState<Array<{ question: string; answer: string }>>([]);
  // Phase 2: Research chart semantic search & gallery state
  const [chartQuery, setChartQuery] = useState('AI算力');
  const [chartsData, setChartsData] = useState<ResearchChartsPayload | null>(null);
  const [chartsLoading, setChartsLoading] = useState(false);
  const [chartsError, setChartsError] = useState<string | null>(null);
  const [selectedChartId, setSelectedChartId] = useState<string | null>(null);
  const [chartLightboxOpen, setChartLightboxOpen] = useState(false);
  const [excelDownloadingId, setExcelDownloadingId] = useState<string | null>(null);
  const [excelFeedback, setExcelFeedback] = useState<{
    picId: string;
    tone: 'info' | 'danger';
    text: string;
  } | null>(null);
  // Phase 3: Quant papers & Overseas official filings dedicated lazy state
  const [quantData, setQuantData] = useState<ResearchDocsPayload | null>(null);
  const [quantLoading, setQuantLoading] = useState(false);
  const [quantError, setQuantError] = useState<string | null>(null);
  const [quantQuery, setQuantQuery] = useState('');
  const [quantSortBy, setQuantSortBy] = useState<'date' | 'citations'>('date');
  const [quantChannel, setQuantChannel] = useState<string>('all');
  const [overseasData, setOverseasData] = useState<ResearchDocsPayload | null>(null);
  const [overseasLoading, setOverseasLoading] = useState(false);
  const [overseasError, setOverseasError] = useState<string | null>(null);
  const [overseasQuery, setOverseasQuery] = useState('');
  const [overseasAsset, setOverseasAsset] = useState('');
  const [overseasChannel, setOverseasChannel] = useState<string>('all');

  useEffect(() => {
    setDocqaOpen(false);
    setDocqaInput('');
    setDocqaError(null);
    setDocqaHistory([]);
    const el = readerScrollRef.current;
    if (!el) return;
    if (typeof el.scrollTo === 'function') {
      el.scrollTo({ top: 0 });
    } else {
      el.scrollTop = 0;
    }
  }, [selectedDocId]);

  useEffect(
    () => () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    },
    [],
  );

  const loadResearchDocs = async (opts?: {
    asset?: string;
    query?: string;
    tab?: string;
    refresh?: boolean;
  }) => {
    const targetAsset = opts?.asset !== undefined ? opts.asset : activeAsset;
    const targetQuery = opts?.query !== undefined ? opts.query : serverQuery;
    const targetTab = opts?.tab !== undefined ? opts.tab : activeTab;
    const qs = new URLSearchParams();
    if (targetAsset.trim()) qs.set('asset', targetAsset.trim());
    if (targetQuery.trim()) qs.set('q', targetQuery.trim());
    if (targetTab === 'brief' || targetTab === 'transcript') qs.set('tab', targetTab);
    if (opts?.refresh) qs.set('refresh', 'true');
    const url = `/api/research/discovery/research-docs${qs.toString() ? `?${qs.toString()}` : ''}`;
    docsAbortRef.current?.abort();
    const ctrl = new AbortController();
    docsAbortRef.current = ctrl;
    setDocsLoading(true);
    setDocsError(null);
    try {
      const resp = await fetch(url, { signal: ctrl.signal, headers: { Accept: 'application/json' } });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as ResearchDocsPayload;
      if (ctrl.signal.aborted) return;
      setDocsData(payload);
      setLastSyncedAt(Date.now());
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setDocsError(err instanceof Error ? err.message : '研究文档加载失败，请稍后重试。');
    } finally {
      if (docsAbortRef.current === ctrl) {
        setDocsLoading(false);
      }
    }
  };

  useEffect(
    () => () => {
      docsAbortRef.current?.abort();
      chartsAbortRef.current?.abort();
      quantAbortRef.current?.abort();
      overseasAbortRef.current?.abort();
    },
    [],
  );

  const loadQuantDocs = async (opts?: {
    query?: string;
    sortBy?: 'date' | 'citations';
    refresh?: boolean;
  }) => {
    const q = opts?.query !== undefined ? opts.query : quantQuery;
    const sortBy = opts?.sortBy !== undefined ? opts.sortBy : quantSortBy;
    const qs = new URLSearchParams({ tab: 'quant', sort_by: sortBy });
    if (q.trim()) qs.set('q', q.trim());
    if (opts?.refresh) qs.set('refresh', 'true');
    quantAbortRef.current?.abort();
    const ctrl = new AbortController();
    quantAbortRef.current = ctrl;
    setQuantLoading(true);
    setQuantError(null);
    try {
      const resp = await fetch(`/api/research/discovery/research-docs?${qs.toString()}`, {
        signal: ctrl.signal,
        headers: { Accept: 'application/json' },
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as ResearchDocsPayload;
      if (ctrl.signal.aborted) return;
      setQuantData(payload);
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setQuantError(err instanceof Error ? err.message : '金工量化论文加载失败，请稍后重试。');
    } finally {
      if (quantAbortRef.current === ctrl) {
        setQuantLoading(false);
      }
    }
  };

  const loadOverseasDocs = async (opts?: {
    asset?: string;
    query?: string;
    refresh?: boolean;
  }) => {
    const targetAsset = opts?.asset !== undefined ? opts.asset : overseasAsset;
    const q = opts?.query !== undefined ? opts.query : overseasQuery;
    const qs = new URLSearchParams({ tab: 'overseas' });
    if (targetAsset.trim()) qs.set('asset', targetAsset.trim());
    if (q.trim()) qs.set('q', q.trim());
    if (opts?.refresh) qs.set('refresh', 'true');
    overseasAbortRef.current?.abort();
    const ctrl = new AbortController();
    overseasAbortRef.current = ctrl;
    setOverseasLoading(true);
    setOverseasError(null);
    try {
      const resp = await fetch(`/api/research/discovery/research-docs?${qs.toString()}`, {
        signal: ctrl.signal,
        headers: { Accept: 'application/json' },
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as ResearchDocsPayload;
      if (ctrl.signal.aborted) return;
      setOverseasData(payload);
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setOverseasError(err instanceof Error ? err.message : '海外官方披露加载失败，请稍后重试。');
    } finally {
      if (overseasAbortRef.current === ctrl) {
        setOverseasLoading(false);
      }
    }
  };

  useEffect(() => {
    if (activeTab !== 'quant') return;
    void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, quantQuery, quantSortBy]);

  useEffect(() => {
    if (activeTab !== 'overseas') return;
    void loadOverseasDocs({ asset: overseasAsset, query: overseasQuery, refresh: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, overseasAsset, overseasQuery]);

  const loadResearchCharts = async (rawQ: string, refresh = false) => {
    const q = rawQ.trim() || 'AI算力';
    const qs = new URLSearchParams({ q, limit: '24' });
    if (refresh) qs.set('refresh', 'true');
    chartsAbortRef.current?.abort();
    const ctrl = new AbortController();
    chartsAbortRef.current = ctrl;
    setChartsLoading(true);
    setChartsError(null);
    setExcelFeedback(null);
    try {
      const resp = await fetch(`/api/research/discovery/research-charts?${qs.toString()}`, {
        signal: ctrl.signal,
        headers: { Accept: 'application/json' },
      });
      const payload = (await resp.json().catch(() => ({}))) as ResearchChartsPayload & {
        error?: { message?: string };
        detail?: string;
      };
      if (!resp.ok) {
        throw new Error(payload.error?.message || payload.detail || `HTTP ${resp.status}`);
      }
      if (ctrl.signal.aborted) return;
      setChartsData(payload);
      setSelectedChartId((prev) => {
        if (prev && payload.items?.some((c) => c.pic_id === prev)) return prev;
        return payload.items?.[0]?.pic_id || null;
      });
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') return;
      setChartsError(err instanceof Error ? err.message : '研报图表加载失败，请稍后重试。');
    } finally {
      if (chartsAbortRef.current === ctrl) {
        setChartsLoading(false);
      }
    }
  };

  useEffect(() => {
    if (activeTab !== 'charts') return;
    if (!chartsData || chartsData.query !== chartQuery) {
      void loadResearchCharts(chartQuery, false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, chartQuery]);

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
          setActiveAsset(upper);
          setServerQuery('');
        } else {
          setServerQuery(nextRouteQuery.trim());
          setActiveAsset('');
        }
      }
    } else {
      lastRouteKeyRef.current = '';
      setQueryText(search?.query || '');
    }
  }, [search?.kind, search?.selectedSource, search?.query, search?.limit, search?.routeQuery]);

  const fetchTabScope = activeTab === 'brief' || activeTab === 'transcript' ? activeTab : 'all';
  useEffect(() => {
    void loadResearchDocs({
      asset: activeAsset,
      query: serverQuery,
      tab: fetchTabScope,
      refresh: false,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeAsset, serverQuery, fetchTabScope]);

  const activeFeedData =
    activeTab === 'quant' ? quantData : activeTab === 'overseas' ? overseasData : docsData;
  const activeFeedLoading =
    activeTab === 'quant' ? quantLoading : activeTab === 'overseas' ? overseasLoading : docsLoading;
  const activeFeedError =
    activeTab === 'quant' ? quantError : activeTab === 'overseas' ? overseasError : docsError;
  const allItems = activeFeedData?.items || [];
  const selectedDoc = useMemo(() => {
    if (!selectedDocId) return null;
    for (const pool of [allItems, docsData?.items, quantData?.items, overseasData?.items]) {
      const found = pool?.find((d) => d.id === selectedDocId);
      if (found) return found;
    }
    if (syntheticDoc && syntheticDoc.id === selectedDocId) return syntheticDoc;
    return null;
  }, [allItems, docsData?.items, quantData?.items, overseasData?.items, selectedDocId, syntheticDoc]);

  const chartItems = chartsData?.items || [];
  const selectedChart = useMemo(
    () => (selectedChartId ? chartItems.find((c) => c.pic_id === selectedChartId) || chartItems[0] || null : chartItems[0] || null),
    [chartItems, selectedChartId],
  );
  const selectedChartIndex = useMemo(
    () => (selectedChart ? chartItems.findIndex((c) => c.pic_id === selectedChart.pic_id) : -1),
    [chartItems, selectedChart],
  );

  const stepSelectedChart = (delta: number) => {
    if (!chartItems.length) return;
    const base = selectedChartIndex < 0 ? 0 : selectedChartIndex;
    const nextIdx = (base + delta + chartItems.length) % chartItems.length;
    setSelectedChartId(chartItems[nextIdx].pic_id);
    setExcelFeedback(null);
  };

  const handleDownloadChartExcel = async (chart: ResearchChartItem) => {
    if (!chart.excel_download_url || excelDownloadingId) return;
    setExcelDownloadingId(chart.pic_id);
    setExcelFeedback(null);
    try {
      const resp = await fetch(chart.excel_download_url);
      if (!resp.ok) {
        const errJson = (await resp.json().catch(() => ({}))) as {
          error?: { message?: string };
          detail?: string;
        };
        throw new Error(
          errJson.error?.message || errJson.detail || '该图表暂未附带原始 Excel 数据表',
        );
      }
      const blob = await resp.blob();
      const cd = resp.headers.get('content-disposition') || '';
      const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
      const fallbackName = `${(chart.title || `chart_${chart.pic_id}`).replace(/[\\/:*?"<>|]+/g, '_').slice(0, 80)}.xlsx`;
      const downloadName = utf8Match?.[1] ? decodeURIComponent(utf8Match[1]) : fallbackName;
      const objUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = objUrl;
      link.download = downloadName;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objUrl), 2000);
      setExcelFeedback({
        picId: chart.pic_id,
        tone: 'info',
        text: `已开始下载原始数据表：${downloadName}`,
      });
    } catch (err) {
      setExcelFeedback({
        picId: chart.pic_id,
        tone: 'danger',
        text: err instanceof Error ? err.message : '原始 Excel 下载失败，请稍后重试。',
      });
    } finally {
      setExcelDownloadingId(null);
    }
  };

  const handleOpenChartSourceReport = (chart: ResearchChartItem) => {
    if (!chart.source_doc_id) return;
    const existing = allItems.find(
      (d) => d.detail_kind === 'zhiqiu_report' && d.detail_id === chart.source_doc_id,
    );
    if (existing) {
      setActiveTab('report');
      setSelectedDocId(existing.id);
      setChartLightboxOpen(false);
      return;
    }
    const synth: ResearchDocItem = {
      id: `zqrep:${chart.source_doc_id}`,
      doc_type: '卖方研报',
      tab_key: 'report',
      source_channel: 'zhiqiu',
      source_label: '知丘',
      title: chart.title,
      source: chart.org || '卖方研报',
      stock_code: '',
      stock_name: '',
      published_at: chart.published_at,
      pages: null,
      has_pdf: true,
      is_deep: true,
      is_watchlist: false,
      status_label: '图表溯源',
      summary: `来自研报图表「${chart.title}」的原研报溯源。`,
      url: null,
      detail_kind: 'zhiqiu_report',
      detail_id: chart.source_doc_id,
    };
    setSyntheticDoc(synth);
    setActiveTab('report');
    setSelectedDocId(synth.id);
    setChartLightboxOpen(false);
  };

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
    if (activeTab === 'quant') {
      const kw =
        quantQuery && keyword.trim().toLowerCase() === quantQuery.trim().toLowerCase()
          ? ''
          : keyword.trim().toLowerCase();
      return allItems.filter((doc) => {
        if (quantChannel !== 'all' && (doc.source_channel || '') !== quantChannel) return false;
        if (kw) {
          const hay = `${doc.title} ${doc.source} ${doc.source_label || ''} ${doc.summary} ${doc.doc_type}`.toLowerCase();
          if (!hay.includes(kw)) return false;
        }
        return true;
      });
    }
    if (activeTab === 'overseas') {
      const kw =
        overseasQuery && keyword.trim().toLowerCase() === overseasQuery.trim().toLowerCase()
          ? ''
          : keyword.trim().toLowerCase();
      return allItems.filter((doc) => {
        if (overseasChannel !== 'all' && (doc.source_channel || '') !== overseasChannel) return false;
        if (kw) {
          const hay = `${doc.title} ${doc.source} ${doc.source_label || ''} ${doc.stock_code} ${doc.stock_name} ${doc.summary} ${doc.doc_type}`.toLowerCase();
          if (!hay.includes(kw)) return false;
        }
        return true;
      });
    }
    // When serverQuery matches keyword, backend already performed full-library semantic/keyword search
    const kw =
      serverQuery && keyword.trim().toLowerCase() === serverQuery.trim().toLowerCase()
        ? ''
        : keyword.trim().toLowerCase();
    const nowMs = Date.now();
    const cutoffMs =
      dateRange === '7d'
        ? nowMs - 7 * 86400 * 1000
        : dateRange === '30d'
          ? nowMs - 30 * 86400 * 1000
          : 0;
    return allItems.filter((doc) => {
      if (sourceChannel !== 'all' && (doc.source_channel || '') !== sourceChannel) return false;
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
        const hay = `${doc.title} ${doc.source} ${doc.source_label || ''} ${doc.stock_code} ${doc.stock_name} ${doc.summary} ${doc.doc_type}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [
    allItems,
    activeTab,
    sourceChannel,
    quantChannel,
    overseasChannel,
    deepOnly,
    dateRange,
    keyword,
    serverQuery,
    quantQuery,
    overseasQuery,
  ]);

  const selectedIndex = useMemo(
    () => (selectedDocId ? filteredDocs.findIndex((d) => d.id === selectedDocId) : -1),
    [filteredDocs, selectedDocId],
  );

  const stepSelectedDoc = (delta: number) => {
    if (!filteredDocs.length) return;
    if (selectedIndex < 0) {
      setSelectedDocId(filteredDocs[0].id);
      return;
    }
    const nextIdx = (selectedIndex + delta + filteredDocs.length) % filteredDocs.length;
    setSelectedDocId(filteredDocs[nextIdx].id);
  };

  // Reader keyboard shortcuts: j/k (or ArrowDown/ArrowUp) to step docs/charts, Esc to return to featured
  useEffect(() => {
    if (showAdvancedSnapshot || chartLightboxOpen) return;
    if (activeTab === 'charts') {
      if (!chartItems.length) return;
      const onChartKey = (ev: KeyboardEvent) => {
        if (ev.isComposing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
        const target = ev.target as HTMLElement | null;
        const tag = String(target?.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return;
        if (document.querySelector('dialog[open]')) return;
        if (ev.key === 'j' || ev.key === 'ArrowDown' || ev.key === 'ArrowRight') {
          ev.preventDefault();
          stepSelectedChart(1);
        } else if (ev.key === 'k' || ev.key === 'ArrowUp' || ev.key === 'ArrowLeft') {
          ev.preventDefault();
          stepSelectedChart(-1);
        }
      };
      window.addEventListener('keydown', onChartKey);
      return () => window.removeEventListener('keydown', onChartKey);
    }
    if (!selectedDocId) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.isComposing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      const target = ev.target as HTMLElement | null;
      const tag = String(target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return;
      if (document.querySelector('dialog[open]')) return;
      if (ev.key === 'Escape') {
        ev.preventDefault();
        setSelectedDocId(null);
      } else if (ev.key === 'j' || ev.key === 'ArrowDown') {
        if (!filteredDocs.length) return;
        ev.preventDefault();
        const cur = filteredDocs.findIndex((d) => d.id === selectedDocId);
        const nextIdx = cur < 0 ? 0 : (cur + 1) % filteredDocs.length;
        setSelectedDocId(filteredDocs[nextIdx].id);
      } else if (ev.key === 'k' || ev.key === 'ArrowUp') {
        if (!filteredDocs.length) return;
        ev.preventDefault();
        const cur = filteredDocs.findIndex((d) => d.id === selectedDocId);
        const nextIdx = cur < 0 ? 0 : (cur - 1 + filteredDocs.length) % filteredDocs.length;
        setSelectedDocId(filteredDocs[nextIdx].id);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, selectedDocId, showAdvancedSnapshot, chartLightboxOpen, filteredDocs, chartItems, selectedChartIndex]);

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
    brief: 0,
    local: 0,
  };
  const channelCounts = docsData?.channel_counts || {};
  const availableChannels = Object.entries(channelCounts).filter(
    ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
  );

  const hasActiveFilters = Boolean(
    keyword.trim() ||
      serverQuery ||
      activeAsset ||
      sourceChannel !== 'all' ||
      dateRange !== 'all' ||
      deepOnly ||
      activeTab !== 'all',
  );

  const resetAllFilters = () => {
    setActiveTab('all');
    setActiveAsset('');
    setServerQuery('');
    setKeyword('');
    setSourceChannel('all');
    setDateRange('all');
    setDeepOnly(false);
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

  const handleUnifiedSearchCommit = (rawValue: string) => {
    const trimmed = rawValue.trim();
    if (activeTab === 'charts') {
      const nextChartQ = trimmed || 'AI算力';
      setChartQuery(nextChartQ);
      void loadResearchCharts(nextChartQ, false);
      return;
    }
    if (activeTab === 'quant') {
      setQuantQuery(trimmed);
      setQuantChannel('all');
      return;
    }
    if (activeTab === 'overseas') {
      const upper = trimmed.toUpperCase();
      if (!trimmed) {
        setOverseasAsset('');
        setOverseasQuery('');
        setOverseasChannel('all');
        return;
      }
      if (isTickerLike(upper) || /^[A-Z]{1,5}$/.test(upper)) {
        const usCode = upper.endsWith('.US') ? upper : `${upper}.US`;
        setOverseasAsset(usCode);
        setOverseasQuery('');
        setOverseasChannel('all');
        return;
      }
      setOverseasAsset('');
      setOverseasQuery(trimmed);
      setOverseasChannel('all');
      return;
    }
    if (!trimmed) {
      setServerQuery('');
      setActiveAsset('');
      return;
    }
    const upper = trimmed.toUpperCase();
    if (isTickerLike(upper)) {
      setActiveAsset(upper);
      setServerQuery('');
      setKeyword('');
      setSourceChannel('all');
      if (upper.endsWith('.US')) {
        setActiveTab('transcript');
      } else {
        setActiveTab('all');
      }
      return;
    }
    // Full-library multi-source backend keyword search
    setActiveAsset('');
    setServerQuery(trimmed);
    setSourceChannel('all');
    setActiveTab('all');
  };

  const triggerQuickAsset = (code: string, targetTab?: 'all' | 'announcement' | 'transcript') => {
    if (activeAsset === code) {
      setActiveAsset('');
      return;
    }
    setActiveAsset(code);
    setServerQuery('');
    setKeyword('');
    setSourceChannel('all');
    if (targetTab) setActiveTab(targetTab);
  };

  const handleAskDocqa = async (attachId: string, rawQuestion: string) => {
    const q = rawQuestion.trim();
    if (!attachId || !q || docqaLoading) return;
    setDocqaLoading(true);
    setDocqaError(null);
    setDocqaInput('');
    try {
      const resp = await fetch('/api/research/discovery/research-docs/docqa', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({ attach_id: attachId, question: q }),
      });
      const payload = (await resp.json().catch(() => ({}))) as {
        answer?: string;
        detail?: string;
        message?: string;
        error?: { message?: string };
      };
      if (!resp.ok) {
        throw new Error(
          payload.error?.message || payload.detail || payload.message || `HTTP ${resp.status}`,
        );
      }
      const answer = String(payload.answer || '').trim();
      if (!answer) throw new Error('暂未获取到有效回答，请稍后重试。');
      setDocqaHistory((prev) => [...prev, { question: q, answer }]);
    } catch (err) {
      setDocqaError(err instanceof Error ? err.message : '研报问答请求失败，请稍后重试。');
    } finally {
      setDocqaLoading(false);
    }
  };

  const docTabs: Array<{
    key:
      | 'all'
      | 'watchlist'
      | 'report'
      | 'announcement'
      | 'transcript'
      | 'brief'
      | 'charts'
      | 'quant'
      | 'overseas'
      | 'local';
    label: string;
    count: number | null;
  }> = [
    { key: 'all', label: '全部', count: counts.all },
    { key: 'watchlist', label: '自选', count: counts.watchlist },
    { key: 'report', label: '卖方研报', count: counts.report },
    { key: 'transcript', label: '调研与纪要', count: counts.transcript },
    { key: 'announcement', label: '公司公告', count: counts.announcement },
    { key: 'brief', label: '晨会与点评', count: counts.brief ?? 0 },
    { key: 'charts', label: '研报图表', count: chartsData ? chartsData.total : null },
    { key: 'quant', label: '量化论文', count: quantData ? quantData.items.length : null },
    { key: 'overseas', label: '海外官方', count: overseasData ? overseasData.items.length : null },
    { key: 'local', label: '本地库', count: counts.local },
  ];

  const featuredDocs = activeFeedData?.featured || [];
  const syncClockLabel = formatSyncClock(lastSyncedAt);
  const quickAssetCodes = new Set([
    ...(docsData?.watchlist_assets || []).slice(0, 6).map((w) => w.asset),
    'NVDA.US',
  ]);
  const showCustomAssetPill = Boolean(activeAsset && !quickAssetCodes.has(activeAsset));

  const handleCopyDocSummary = (doc: ResearchDocItem) => {
    const lines = [
      doc.title,
      `${doc.doc_type}${doc.source ? ` · ${doc.source}` : ''}${doc.stock_code ? ` · ${doc.stock_name ? `${doc.stock_name} ` : ''}${doc.stock_code}` : ''} · ${formatDocDate(doc.published_at)}`,
      doc.summary ? `\n${doc.summary}` : '',
    ]
      .filter(Boolean)
      .join('\n');
    const markCopied = () => {
      setCopiedDocId(doc.id);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        setCopiedDocId((prev) => (prev === doc.id ? null : prev));
        copyTimerRef.current = null;
      }, 1800);
    };
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(lines).then(markCopied).catch(() => {});
    }
  };

  return (
    <section className="intel-page workbench-search-page rwb-res-page" data-workbench-search="true">
      <IntelNavStrip tabs={props.navTabs} />

      <div className="rwb-wl-subnav rwb-res-subnav">
        <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll" role="tablist" aria-label="研究文档分类">
          {docTabs.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={activeTab === t.key}
              className={`rwb-wl-subnav-tab${activeTab === t.key ? ' is-active' : ''}`}
              onClick={() => {
                setActiveTab(t.key);
                if (t.key === 'charts' && serverQuery && chartQuery === 'AI算力') {
                  setChartQuery(serverQuery);
                }
                if (t.key === 'quant' || t.key === 'overseas') {
                  setSelectedDocId(null);
                }
              }}
            >
              <span>{t.label}</span>
              {t.count !== null ? <span className="rwb-wl-subnav-cnt">{t.count}</span> : null}
            </button>
          ))}
        </div>
        <div className="rwb-wl-subnav-right rwb-res-subnav-tools">
          <div className="rwb-res-search-shell">
            <svg
              className="rwb-res-search-icon"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <circle cx="7" cy="7" r="4.6" />
              <path d="M10.6 10.6L14 14" />
            </svg>
            <IntelSearchBox
              scope="research"
              id="workbench-query"
              value={keyword}
              ariaLabel={
                activeTab === 'charts'
                  ? '输入图表主题、指标或行业关键词回车语义搜图'
                  : activeTab === 'quant'
                    ? '输入金工论文关键词、因子或作者回车检索'
                    : activeTab === 'overseas'
                      ? '输入美股代码或关键词检索 SEC 官方申报与美联储原文'
                      : '输入主题关键词或证券代码回车全库检索'
              }
              placeholder={
                activeTab === 'charts'
                  ? '搜研报图表：AI算力 / 光模块 / 渗透率 回车…'
                  : activeTab === 'quant'
                    ? '搜金工论文 / 因子 / 作者 回车…'
                    : activeTab === 'overseas'
                      ? '搜 SEC 10-K / 美联储 / 美股代码 回车…'
                      : '搜全库主题 / 研报 / 代码回车…'
              }
              onChange={(next) => {
                setKeyword(next);
                if (!next.trim()) {
                  if (activeTab === 'quant' && quantQuery) setQuantQuery('');
                  else if (activeTab === 'overseas' && overseasQuery) setOverseasQuery('');
                  else if (activeTab !== 'charts' && serverQuery) setServerQuery('');
                }
              }}
              onSubmit={handleUnifiedSearchCommit}
            />
          </div>
          {activeTab === 'quant' ? (
            <SegmentedControl
              label="论文排序"
              hideLegend
              size="sm"
              className="rwb-res-date-seg"
              options={RESEARCH_QUANT_SORT_OPTIONS}
              value={quantSortBy}
              onChange={(val) => setQuantSortBy(val as 'date' | 'citations')}
            />
          ) : activeTab !== 'charts' && activeTab !== 'overseas' ? (
            <>
              <SegmentedControl
                label="时间范围"
                hideLegend
                size="sm"
                className="rwb-res-date-seg"
                options={RESEARCH_DATE_RANGE_OPTIONS}
                value={dateRange}
                onChange={(val) => setDateRange(val as 'all' | '7d' | '30d')}
              />
              <ToggleSwitch
                className="rwb-res-deep-toggle"
                label="仅深度"
                checked={deepOnly}
                onChange={(ev) => setDeepOnly(ev.currentTarget.checked)}
              />
            </>
          ) : null}
          <span className="rwb-res-tool-sep" aria-hidden="true" />
          <div className="rwb-res-icon-group">
            <RefreshButton
              iconOnly
              size="sm"
              loading={activeTab === 'charts' ? chartsLoading : activeFeedLoading}
              aria-label={
                activeTab === 'charts'
                  ? chartsLoading
                    ? '正在刷新研报图表'
                    : '刷新研报图表'
                  : activeTab === 'quant'
                    ? quantLoading
                      ? '正在刷新量化论文'
                      : '刷新量化论文'
                    : activeTab === 'overseas'
                      ? overseasLoading
                        ? '正在刷新海外官方披露'
                        : '刷新海外官方披露'
                      : docsLoading
                        ? '正在刷新研究洞察'
                        : '刷新研究洞察'
              }
              data-tooltip={
                activeTab === 'charts'
                  ? chartsLoading
                    ? '正在检索最新图表…'
                    : `刷新「${chartQuery}」研报图表`
                  : activeTab === 'quant'
                    ? '刷新金工量化论文与因子研报'
                    : activeTab === 'overseas'
                      ? '刷新 SEC EDGAR 与美联储/欧央行原文'
                      : docsLoading
                        ? '正在同步最新文档…'
                        : syncClockLabel
                          ? `刷新研究洞察（上次同步 ${syncClockLabel}）`
                          : '刷新研究洞察'
              }
              onClick={() => {
                if (activeTab === 'charts') {
                  void loadResearchCharts(chartQuery, true);
                } else if (activeTab === 'quant') {
                  void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: true });
                } else if (activeTab === 'overseas') {
                  void loadOverseasDocs({
                    asset: overseasAsset,
                    query: overseasQuery,
                    refresh: true,
                  });
                } else {
                  void loadResearchDocs({ asset: activeAsset, refresh: true });
                }
              }}
            />
            <Button
              variant="ghost"
              size="sm"
              pressed={showAdvancedSnapshot}
              className="rwb-intel-subtle-toggle rwb-res-snapshot-btn"
              data-res-snapshot-toggle=""
              data-tooltip="打开 DataHub 高级快照检索抽屉"
              onClick={() => setShowAdvancedSnapshot((v) => !v)}
            >
              <svg
                className="rwb-res-btn-ico"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <ellipse cx="8" cy="3.5" rx="5.2" ry="1.8" />
                <path d="M2.8 3.5v4.5c0 1 2.33 1.8 5.2 1.8s5.2-.8 5.2-1.8V3.5" />
                <path d="M2.8 8v4.5c0 1 2.33 1.8 5.2 1.8s5.2-.8 5.2-1.8V8" />
              </svg>
              <span>快照</span>
            </Button>
          </div>
        </div>
      </div>

      <div className="rwb-res-compact-bar">
        {activeTab === 'charts' ? (
          <>
            <div className="rwb-res-quick-row">
              {!RESEARCH_CHART_PRESETS.includes(chartQuery) ? (
                <span className="rwb-res-active-asset-pill">
                  <span>图表：{chartQuery}</span>
                  <button
                    type="button"
                    aria-label="重置图表检索词"
                    data-tooltip="恢复默认 AI算力 图表主题"
                    onClick={() => {
                      setChartQuery('AI算力');
                      setKeyword('');
                    }}
                  >
                    ×
                  </button>
                </span>
              ) : null}
              <span className="rwb-res-strip-label">图库主题</span>
              {RESEARCH_CHART_PRESETS.map((topic) => {
                const isPicked = chartQuery === topic;
                return (
                  <button
                    key={topic}
                    type="button"
                    aria-pressed={isPicked}
                    className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                    data-res-chart-preset={topic}
                    data-tooltip={`语义检索「${topic}」相关卖方研报图表`}
                    onClick={() => {
                      setChartQuery(topic);
                      setKeyword(topic);
                    }}
                  >
                    <span>{topic}</span>
                  </button>
                );
              })}
            </div>
            <div className="rwb-res-status-inline">
              {chartsLoading && !chartsData ? (
                <span className="rwb-skel rwb-skel-badge" aria-hidden="true" />
              ) : (
                <span className="rwb-res-list-count">
                  <strong className="rwb-res-mono">{chartItems.length}</strong> 张图表
                </span>
              )}
              {chartsLoading && chartsData ? (
                <span className="rwb-res-sync-pill is-syncing" role="status" aria-live="polite">
                  <i aria-hidden="true" />
                  检索中…
                </span>
              ) : null}
            </div>
          </>
        ) : activeTab === 'quant' ? (
          <>
            <div className="rwb-res-quick-row">
              {quantQuery ? (
                <span className="rwb-res-active-asset-pill">
                  <span>论文：{quantQuery}</span>
                  <button
                    type="button"
                    aria-label="清除论文检索词"
                    data-tooltip="清除关键词并返回默认金工论文流"
                    onClick={() => {
                      setQuantQuery('');
                      setKeyword('');
                    }}
                  >
                    ×
                  </button>
                </span>
              ) : null}
              <span className="rwb-res-strip-label">金工主题</span>
              {RESEARCH_QUANT_PRESETS.map((topic) => {
                const isPicked = quantQuery === topic;
                return (
                  <button
                    key={topic}
                    type="button"
                    aria-pressed={isPicked}
                    className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                    data-res-quant-preset={topic}
                    data-tooltip={`检索「${topic}」相关金工量化论文与因子研报`}
                    onClick={() => {
                      if (isPicked) {
                        setQuantQuery('');
                        setKeyword('');
                      } else {
                        setQuantQuery(topic);
                        setKeyword(topic);
                      }
                    }}
                  >
                    <span>{topic}</span>
                    {isPicked ? <span className="rwb-res-chip-x" aria-hidden="true">×</span> : null}
                  </button>
                );
              })}
              {Object.entries(quantData?.channel_counts || {}).filter(
                ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
              ).length > 1 ? (
                <>
                  <span className="rwb-res-chip-sep" aria-hidden="true" />
                  <span className="rwb-res-strip-label">来源</span>
                  {Object.entries(quantData?.channel_counts || {})
                    .filter(([ch, cnt]) => ch !== 'all' && Number(cnt) > 0)
                    .map(([ch, cnt]) => {
                      const isChActive = quantChannel === ch;
                      return (
                        <button
                          key={ch}
                          type="button"
                          aria-pressed={isChActive}
                          className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                          data-tooltip={`仅看${RESEARCH_CHANNEL_LABELS[ch] || ch}（${cnt} 篇）`}
                          onClick={() => setQuantChannel((prev) => (prev === ch ? 'all' : ch))}
                        >
                          <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                          <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                        </button>
                      );
                    })}
                </>
              ) : null}
            </div>
            <div className="rwb-res-status-inline">
              {quantLoading && !quantData ? (
                <span className="rwb-skel rwb-skel-badge" aria-hidden="true" />
              ) : (
                <span className="rwb-res-list-count">
                  <strong className="rwb-res-mono">{filteredDocs.length}</strong> 篇
                </span>
              )}
              {quantLoading && quantData ? (
                <span className="rwb-res-sync-pill is-syncing" role="status" aria-live="polite">
                  <i aria-hidden="true" />
                  检索中…
                </span>
              ) : null}
            </div>
          </>
        ) : activeTab === 'overseas' ? (
          <>
            <div className="rwb-res-quick-row">
              {overseasQuery ? (
                <span className="rwb-res-active-asset-pill">
                  <span>SEC全文：{overseasQuery}</span>
                  <button
                    type="button"
                    aria-label="清除海外全文检索"
                    data-tooltip="返回默认 SEC 与央行官方流"
                    onClick={() => {
                      setOverseasQuery('');
                      setKeyword('');
                    }}
                  >
                    ×
                  </button>
                </span>
              ) : null}
              {overseasAsset &&
              !RESEARCH_OVERSEAS_TICKERS.some((t) => t.asset === overseasAsset) ? (
                <span className="rwb-res-active-asset-pill">
                  <span className="rwb-res-mono">{overseasAsset}</span>
                  <button
                    type="button"
                    aria-label="清除美股 SEC 筛选"
                    data-tooltip="清除美股筛选"
                    onClick={() => setOverseasAsset('')}
                  >
                    ×
                  </button>
                </span>
              ) : null}
              <span className="rwb-res-strip-label">美股 SEC</span>
              {RESEARCH_OVERSEAS_TICKERS.map((tk) => {
                const isPicked = overseasAsset === tk.asset;
                return (
                  <button
                    key={tk.asset}
                    type="button"
                    aria-pressed={isPicked}
                    className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                    data-res-overseas-ticker={tk.asset}
                    data-tooltip={`查看 ${tk.asset} 官方 SEC 10-K / 10-Q / 8-K 申报`}
                    onClick={() => {
                      setOverseasQuery('');
                      setOverseasChannel('all');
                      setOverseasAsset((prev) => (prev === tk.asset ? '' : tk.asset));
                    }}
                  >
                    <span>{tk.label}</span>
                    {isPicked ? <span className="rwb-res-chip-x" aria-hidden="true">×</span> : null}
                  </button>
                );
              })}
              {Object.entries(overseasData?.channel_counts || {}).filter(
                ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
              ).length > 1 ? (
                <>
                  <span className="rwb-res-chip-sep" aria-hidden="true" />
                  <span className="rwb-res-strip-label">来源</span>
                  {Object.entries(overseasData?.channel_counts || {})
                    .filter(([ch, cnt]) => ch !== 'all' && Number(cnt) > 0)
                    .map(([ch, cnt]) => {
                      const isChActive = overseasChannel === ch;
                      return (
                        <button
                          key={ch}
                          type="button"
                          aria-pressed={isChActive}
                          className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                          data-tooltip={`仅看${RESEARCH_CHANNEL_LABELS[ch] || ch}（${cnt} 篇）`}
                          onClick={() => setOverseasChannel((prev) => (prev === ch ? 'all' : ch))}
                        >
                          <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                          <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                        </button>
                      );
                    })}
                </>
              ) : null}
            </div>
            <div className="rwb-res-status-inline">
              {overseasLoading && !overseasData ? (
                <span className="rwb-skel rwb-skel-badge" aria-hidden="true" />
              ) : (
                <span className="rwb-res-list-count">
                  <strong className="rwb-res-mono">{filteredDocs.length}</strong> 篇
                </span>
              )}
              {overseasLoading && overseasData ? (
                <span className="rwb-res-sync-pill is-syncing" role="status" aria-live="polite">
                  <i aria-hidden="true" />
                  同步中…
                </span>
              ) : null}
            </div>
          </>
        ) : (
          <>
            <div className="rwb-res-quick-row">
              {serverQuery ? (
                <span className="rwb-res-active-asset-pill">
                  <span>全库：{serverQuery}</span>
                  <button
                    type="button"
                    aria-label="清除全库检索"
                    data-tooltip="退出全库检索并返回默认流"
                    onClick={() => {
                      setServerQuery('');
                      setKeyword('');
                    }}
                  >
                    ×
                  </button>
                </span>
              ) : null}
              <span className="rwb-res-strip-label">标的</span>
              {showCustomAssetPill ? (
                <span className="rwb-res-active-asset-pill">
                  <span className="rwb-res-mono">{activeAsset}</span>
                  <button
                    type="button"
                    aria-label="清除标的筛选"
                    data-tooltip="清除标的筛选"
                    onClick={() => setActiveAsset('')}
                  >
                    ×
                  </button>
                </span>
              ) : null}
              {(docsData?.watchlist_assets || []).slice(0, 6).map((w) => {
                const isPicked = activeAsset === w.asset;
                return (
                  <button
                    key={w.asset}
                    type="button"
                    aria-pressed={isPicked}
                    className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                    data-tooltip={
                      isPicked
                        ? `点击取消筛选 ${w.name || w.asset}`
                        : `全源检索 ${w.name || w.asset}（${w.asset}）研报、公告与纪要`
                    }
                    onClick={() => triggerQuickAsset(w.asset, 'all')}
                  >
                    <span>{w.name || w.asset}</span>
                    {isPicked ? <span className="rwb-res-chip-x" aria-hidden="true">×</span> : null}
                  </button>
                );
              })}
              <span className="rwb-res-chip-sep" aria-hidden="true" />
              <button
                type="button"
                aria-pressed={activeAsset === 'NVDA.US'}
                className={`rwb-res-quick-chip is-special${activeAsset === 'NVDA.US' ? ' active' : ''}`}
                data-tooltip="快速检索 NVDA.US 业绩电话会纪要"
                onClick={() => triggerQuickAsset('NVDA.US', 'transcript')}
              >
                <span>NVDA 纪要</span>
                {activeAsset === 'NVDA.US' ? (
                  <span className="rwb-res-chip-x" aria-hidden="true">×</span>
                ) : null}
              </button>
              {availableChannels.length > 1 ? (
                <>
                  <span className="rwb-res-chip-sep" aria-hidden="true" />
                  <span className="rwb-res-strip-label">来源</span>
                  {availableChannels.map(([ch, cnt]) => {
                    const isChActive = sourceChannel === ch;
                    return (
                      <button
                        key={ch}
                        type="button"
                        aria-pressed={isChActive}
                        className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                        data-tooltip={`仅看${RESEARCH_CHANNEL_LABELS[ch] || ch}数据源（${cnt} 篇）`}
                        onClick={() => setSourceChannel((prev) => (prev === ch ? 'all' : ch))}
                      >
                        <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                        <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                      </button>
                    );
                  })}
                </>
              ) : null}
            </div>

            <div className="rwb-res-status-inline">
              {docsLoading && !docsData ? (
                <span className="rwb-skel rwb-skel-badge" aria-hidden="true" />
              ) : (
                <span className="rwb-res-list-count">
                  <strong className="rwb-res-mono">{filteredDocs.length}</strong>
                  {hasActiveFilters && allItems.length > 0 ? (
                    <span className="rwb-res-mono"> / {allItems.length}</span>
                  ) : null}{' '}
                  篇
                </span>
              )}
              {docsLoading && docsData ? (
                <span className="rwb-res-sync-pill is-syncing" role="status" aria-live="polite">
                  <i aria-hidden="true" />
                  同步中…
                </span>
              ) : syncClockLabel ? (
                <span className="rwb-res-sync-clock" data-tooltip="上次同步时间">
                  · {syncClockLabel}
                </span>
              ) : null}
              {hasActiveFilters ? (
                <button
                  type="button"
                  className="rwb-res-text-btn"
                  onClick={resetAllFilters}
                >
                  重置
                </button>
              ) : null}
            </div>
          </>
        )}
      </div>

      {activeFeedError && allItems.length > 0 ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                if (activeTab === 'quant') {
                  void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: true });
                } else if (activeTab === 'overseas') {
                  void loadOverseasDocs({
                    asset: overseasAsset,
                    query: overseasQuery,
                    refresh: true,
                  });
                } else {
                  void loadResearchDocs({ asset: activeAsset, refresh: true });
                }
              }}
            >
              重试
            </Button>
          }
        >
          研究文档刷新失败：{activeFeedError}（已保留上次缓存列表）
        </StatusBanner>
      ) : null}

      {activeTab === 'local' && docsData && !docsData.knowledge_status?.configured ? (
        <StatusBanner tone="info">
          当前仅展示本地研究档案；外部知识库（WeKnora）待配置，可在{' '}
          <a href="#/settings/knowledge">知识库与数据仓</a> 中接入。
        </StatusBanner>
      ) : null}

      {activeTab === 'charts' ? (
        <div className="rwb-res-split is-charts" data-res-charts-view="true">
          <div className="rwb-res-list-pane rwb-res-chart-gallery-pane">
            <div className="rwb-res-list-scroll">
              {chartsLoading && !chartItems.length ? (
                <div className="rwb-res-chart-grid" role="status" aria-label="正在语义检索研报图表">
                  {[0, 1, 2, 3, 4, 5].map((idx) => (
                    <div key={idx} className="rwb-res-chart-skel-card" aria-hidden="true">
                      <div className="rwb-skel rwb-res-chart-skel-img" />
                      <div className="rwb-skel rwb-skel-title is-w2" />
                      <div className="rwb-skel rwb-skel-line is-short" />
                    </div>
                  ))}
                </div>
              ) : chartsError ? (
                <StateView
                  variant="error"
                  title="研报图表检索失败"
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => void loadResearchCharts(chartQuery, true)}
                    >
                      重试
                    </Button>
                  }
                >
                  <p>{chartsError}</p>
                </StateView>
              ) : !chartItems.length ? (
                <StateView
                  variant="empty"
                  title="未找到匹配的研报图表"
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setChartQuery('AI算力');
                        setKeyword('');
                      }}
                    >
                      查看 AI算力 图集
                    </Button>
                  }
                >
                  <p>{chartsData?.note || '请在上方搜索框输入行业、指标或公司关键词回车检索。'}</p>
                </StateView>
              ) : (
                <ul className="rwb-res-chart-grid" aria-label="研报图表画廊">
                  {chartItems.map((chart) => {
                    const isSelected = selectedChart?.pic_id === chart.pic_id;
                    return (
                      <li
                        key={chart.pic_id}
                        className={`rwb-res-chart-card${isSelected ? ' is-selected' : ''}`}
                      >
                        <button
                          type="button"
                          className="rwb-res-chart-card-btn"
                          aria-pressed={isSelected}
                          onClick={() => {
                            setSelectedChartId(chart.pic_id);
                            setExcelFeedback(null);
                          }}
                        >
                          <div className="rwb-res-chart-thumb-wrap">
                            <img
                              src={chart.preview_url}
                              alt={chart.title}
                              loading="lazy"
                              className="rwb-res-chart-thumb"
                            />
                          </div>
                          <div className="rwb-res-chart-card-body">
                            <div className="rwb-res-chart-card-title">{chart.title}</div>
                            <div className="rwb-res-chart-card-meta">
                              <span>{chart.org}</span>
                              <span className="rwb-res-mono">{formatDocDate(chart.published_at)}</span>
                            </div>
                          </div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>

          <aside className="rwb-res-reader-pane" aria-label="研报图表高清精览区">
            {!selectedChart ? (
              <div className="rwb-res-reader-scroll">
                <StateView variant="empty" title="选择左侧研报图表查看高清原图">
                  <p>支持点击放大灯箱、一键下载原始 Excel 数据表，以及溯源打开原卖方研报 PDF。</p>
                </StateView>
              </div>
            ) : (
              <div className="rwb-res-reader-shell">
                <div className="rwb-res-reader-toolbar">
                  <div className="rwb-res-reader-nav-left">
                    {chartItems.length > 1 ? (
                      <div className="rwb-res-reader-stepper" role="group" aria-label="切换上下张图表">
                        <button
                          type="button"
                          className="rwb-res-step-btn"
                          aria-label="上一张图表"
                          data-tooltip="上一张（k / ←）"
                          onClick={() => stepSelectedChart(-1)}
                        >
                          <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M8.75 3.25L5 7l3.75 3.75" />
                          </svg>
                        </button>
                        <span className="rwb-res-stepper-val rwb-res-mono">
                          {selectedChartIndex + 1} / {chartItems.length}
                        </span>
                        <button
                          type="button"
                          className="rwb-res-step-btn"
                          aria-label="下一张图表"
                          data-tooltip="下一张（j / →）"
                          onClick={() => stepSelectedChart(1)}
                        >
                          <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M5.25 3.25L9 7l-3.75 3.75" />
                          </svg>
                        </button>
                      </div>
                    ) : null}
                  </div>
                  <div className="rwb-res-reader-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      className="rwb-res-cta-btn"
                      data-res-chart-lightbox=""
                      data-tooltip="全屏灯箱查看高清原图"
                      onClick={() => setChartLightboxOpen(true)}
                    >
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10" />
                      </svg>
                      <span>大图</span>
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      className="rwb-res-cta-btn"
                      data-res-chart-excel=""
                      disabled={excelDownloadingId === selectedChart.pic_id}
                      data-tooltip="下载该图表背后的原始 Excel 数据表"
                      onClick={() => void handleDownloadChartExcel(selectedChart)}
                    >
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M8 2.5v7.5M5 7.25L8 10.25l3-3M2.75 12.5h10.5" />
                      </svg>
                      <span>{excelDownloadingId === selectedChart.pic_id ? '下载中…' : '下载 Excel'}</span>
                    </Button>
                    {selectedChart.source_doc_id ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="rwb-res-cta-btn"
                        data-res-chart-source=""
                        data-tooltip="一键跳转到该图表所属的原卖方研报 PDF"
                        onClick={() => handleOpenChartSourceReport(selectedChart)}
                      >
                        <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M9.5 1.75H4.25A1.5 1.5 0 0 0 2.75 3.25v9.5a1.5 1.5 0 0 0 1.5 1.5h7.5a1.5 1.5 0 0 0 1.5-1.5V5.5L9.5 1.75z" />
                          <path d="M9.25 1.75V5.75h4" />
                        </svg>
                        <span>原研报</span>
                      </Button>
                    ) : null}
                    <Button
                      variant="primary"
                      size="sm"
                      className="rwb-res-cta-btn"
                      onClick={() =>
                        dispatchResearchHarness(
                          buildResearchChartHarnessPrompt(selectedChart),
                          `已带入图表「${selectedChart.title}」到 Harness 深度解读（未自动发送）`,
                          selectedChart.title,
                        )
                      }
                    >
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M8 2.2l1.25 3.55L12.8 7l-3.55 1.25L8 11.8 6.75 8.25 3.2 7l3.55-1.25L8 2.2z" />
                      </svg>
                      <span>AI 解读</span>
                    </Button>
                  </div>
                </div>

                <div className="rwb-res-reader-scroll">
                  <article className="rwb-res-reader rwb-res-reader-wide rwb-res-chart-reader">
                    <header className="rwb-res-reader-head">
                      <div className="rwb-res-reader-badges">
                        <span className="rwb-res-type-badge is-report">研报图表</span>
                        {selectedChart.doc_category ? (
                          <span className="rwb-res-pdf-tag">{selectedChart.doc_category}</span>
                        ) : null}
                        <span className="rwb-res-card-ch">知丘图库</span>
                      </div>
                      <h2 className="rwb-res-reader-title">{selectedChart.title}</h2>
                      <div className="rwb-res-reader-meta-line">
                        <span>{selectedChart.org}</span>
                        {selectedChart.authors?.length ? (
                          <>
                            <span className="rwb-res-dot" aria-hidden="true">·</span>
                            <span>{selectedChart.authors.join('、')}</span>
                          </>
                        ) : null}
                        <span className="rwb-res-dot" aria-hidden="true">·</span>
                        <span className="rwb-res-mono">{formatDocDate(selectedChart.published_at)}</span>
                      </div>
                    </header>

                    {excelFeedback && excelFeedback.picId === selectedChart.pic_id ? (
                      <StatusBanner tone={excelFeedback.tone}>{excelFeedback.text}</StatusBanner>
                    ) : null}

                    <figure className="rwb-res-chart-stage">
                      <button
                        type="button"
                        className="rwb-res-chart-stage-btn"
                        aria-label="点击全屏放大查看原图"
                        data-tooltip="点击在全屏灯箱中放大查看"
                        onClick={() => setChartLightboxOpen(true)}
                      >
                        <img
                          src={selectedChart.preview_url}
                          alt={selectedChart.title}
                          className="rwb-res-chart-hero-img"
                        />
                      </button>
                      <figcaption className="rwb-res-chart-caption">
                        <span>点击图表可全屏放大 · 图表编号 {selectedChart.pic_id}</span>
                        <a
                          href={selectedChart.preview_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="rwb-res-pdf-act-link"
                        >
                          新标签看原图 ↗
                        </a>
                      </figcaption>
                    </figure>
                  </article>
                </div>
              </div>
            )}
          </aside>
        </div>
      ) : (
      <div className="rwb-res-split">
        <div className="rwb-res-list-pane">
          <div className={`rwb-res-list-scroll${compareIds.length > 0 ? ' has-floating-bar' : ''}`}>
            {activeFeedLoading && !activeFeedData ? (
              <div className="rwb-news-skeleton-list rwb-res-skel-pad" role="status" aria-label="正在加载研究文档">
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
            ) : activeFeedError && allItems.length === 0 ? (
              <StateView
                variant="error"
                title="研究文档加载失败"
                action={
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      if (activeTab === 'quant') {
                        void loadQuantDocs({ query: quantQuery, sortBy: quantSortBy, refresh: true });
                      } else if (activeTab === 'overseas') {
                        void loadOverseasDocs({
                          asset: overseasAsset,
                          query: overseasQuery,
                          refresh: true,
                        });
                      } else {
                        void loadResearchDocs({ asset: activeAsset, refresh: true });
                      }
                    }}
                  >
                    重试
                  </Button>
                }
              >
                <p>{activeFeedError}</p>
              </StateView>
            ) : filteredDocs.length === 0 ? (
              <StateView
                variant="empty"
                title={activeTab === 'transcript' ? '暂无匹配业绩纪要' : '当前条件下暂无匹配文档'}
                action={
                  activeTab === 'transcript' ? (
                    <div className="button-row">
                      {['NVDA.US', 'AAPL.US', 'MSFT.US'].map((sym) => (
                        <Button
                          key={sym}
                          size="sm"
                          variant="secondary"
                          onClick={() => triggerQuickAsset(sym, 'transcript')}
                        >
                          查 {sym}
                        </Button>
                      ))}
                    </div>
                  ) : hasActiveFilters ? (
                    <Button size="sm" variant="secondary" onClick={resetAllFilters}>
                      重置筛选
                    </Button>
                  ) : undefined
                }
              >
                <p>
                  {activeTab === 'transcript'
                    ? '输入美股代码（如 NVDA.US / AAPL.US）回车即可检索业绩电话会纪要。'
                    : '可清空关键词、放宽时间范围或切换文档分类。'}
                </p>
              </StateView>
            ) : (
              <ul className={`rwb-res-list${compareIds.length > 0 ? ' is-comparing' : ''}`}>
                {filteredDocs.map((doc) => {
                  const isSelected = selectedDocId === doc.id;
                  const isChecked = compareIds.includes(doc.id);
                  const fullDate = formatDocDate(doc.published_at);
                  const shortDate = formatCompactDocDate(doc.published_at);
                  return (
                    <li
                      key={doc.id}
                      role="button"
                      tabIndex={0}
                      aria-current={isSelected ? 'true' : undefined}
                      className={`rwb-res-card${isSelected ? ' is-selected' : ''}${isChecked ? ' is-checked' : ''}`}
                      onClick={() => setSelectedDocId(doc.id)}
                      onKeyDown={(ev) => {
                        if (ev.target !== ev.currentTarget) return;
                        if (ev.key === 'Enter' || ev.key === ' ') {
                          ev.preventDefault();
                          setSelectedDocId(doc.id);
                        }
                      }}
                    >
                      <div className="rwb-res-card-top">
                        <label
                          className={`rwb-res-check${isChecked ? ' is-checked' : ''}`}
                          onClick={(e) => e.stopPropagation()}
                          data-tooltip={isChecked ? '移出多文档对比' : '加入对比（最多 5 份）'}
                        >
                          <input
                            type="checkbox"
                            aria-label={`勾选对比 ${doc.title}`}
                            checked={isChecked}
                            disabled={!isChecked && compareIds.length >= 5}
                            onChange={() => toggleCompare(doc.id)}
                          />
                          <span className="rwb-res-check-box" aria-hidden="true">
                            {isChecked ? (
                              <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
                                <path d="M2.5 6.2L5 8.7L9.5 3.5" />
                              </svg>
                            ) : null}
                          </span>
                        </label>
                        <span className={`rwb-res-type-badge is-${doc.tab_key}`}>{doc.doc_type}</span>
                        {doc.is_watchlist ? (
                          <span className="rwb-res-wl-star" data-tooltip="自选标的" aria-label="自选标的">
                            <svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true">
                              <path d="M7 1.4l1.68 3.4 3.76.55-2.72 2.65.64 3.74L7 9.97 3.64 11.74l.64-3.74L1.56 5.35l3.76-.55L7 1.4z" />
                            </svg>
                          </span>
                        ) : null}
                        {doc.has_pdf ? (
                          <span className="rwb-res-pdf-tag">
                            <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                              <path d="M8.5 1.75H4a1.25 1.25 0 0 0-1.25 1.25v8A1.25 1.25 0 0 0 4 12.25h6A1.25 1.25 0 0 0 11.25 11V4.5L8.5 1.75z" />
                              <path d="M8.25 1.75V4.75h3" />
                            </svg>
                            PDF
                          </span>
                        ) : null}
                        {doc.is_deep && !doc.has_pdf ? (
                          <span className="rwb-res-deep-badge">深度</span>
                        ) : null}
                        {doc.stock_code ? (
                          <a
                            href={`#/assets?asset=${encodeURIComponent(doc.stock_code)}`}
                            className="rwb-res-stock-link"
                            data-tooltip={`查看 ${doc.stock_name || doc.stock_code} 行情与 F9`}
                            onClick={(e) => e.stopPropagation()}
                          >
                            {doc.stock_name ? <span className="rwb-res-stock-name">{doc.stock_name}</span> : null}
                            <span className="rwb-res-mono rwb-res-stock-code">{doc.stock_code}</span>
                          </a>
                        ) : null}
                      </div>
                      <h3 className="rwb-res-card-title" data-tooltip={doc.title}>
                        {doc.title}
                      </h3>
                      {doc.summary ? <p className="rwb-res-card-summary">{doc.summary}</p> : null}
                      <div className="rwb-res-card-meta">
                        <span className="rwb-res-card-src" data-tooltip={doc.source || undefined}>
                          {doc.source || '—'}
                          {doc.source_label ? (
                            <span className="rwb-res-card-ch"> · {doc.source_label}</span>
                          ) : null}
                        </span>
                        <span className="rwb-res-mono rwb-res-card-time" data-tooltip={fullDate}>
                          {doc.pages ? `${doc.pages}${doc.tab_key === 'quant' ? '引用' : '页'} · ` : ''}
                          {shortDate}
                        </span>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {compareIds.length > 0 ? (
            <div className="rwb-res-batch-bar" role="region" aria-label="多文档批量对比">
              <span className="rwb-res-batch-text">
                已选 <strong className="rwb-res-mono">{compareIds.length}/5</strong> 份
              </span>
              <div className="rwb-res-batch-actions">
                <Button variant="primary" size="sm" onClick={handleBatchCompare}>
                  对比与分歧提炼
                </Button>
                <Button variant="ghost" size="sm" onClick={() => setCompareIds([])}>
                  清空
                </Button>
              </div>
            </div>
          ) : null}
        </div>

        <aside className="rwb-res-reader-pane" aria-label="研究文档精读区">
          {!selectedDoc ? (
            <div className="rwb-res-reader-scroll" ref={readerScrollRef}>
              <div className="rwb-res-featured">
                <div className="rwb-res-featured-head">
                  <div className="rwb-res-featured-head-left">
                    <span className="rwb-res-eyebrow">RESEARCH BRIEFING</span>
                    <div className="rwb-res-featured-title-row">
                      <h2>重点精选</h2>
                      <span className="rwb-res-mono rwb-res-featured-count">{featuredDocs.length} 篇</span>
                    </div>
                  </div>
                  <span className="rwb-res-featured-hint">点击左侧文档或以下精选进入精读 · 支持 j / k 切篇</span>
                </div>
                {activeFeedLoading && !activeFeedData ? (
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
                        role="button"
                        tabIndex={0}
                        className="rwb-res-featured-item"
                        onClick={() => setSelectedDocId(doc.id)}
                        onKeyDown={(ev) => {
                          if (ev.key === 'Enter' || ev.key === ' ') {
                            ev.preventDefault();
                            setSelectedDocId(doc.id);
                          }
                        }}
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
                              <span className="rwb-res-wl-star" data-tooltip="自选标的" aria-label="自选标的">
                                <svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true">
                                  <path d="M7 1.4l1.68 3.4 3.76.55-2.72 2.65.64 3.74L7 9.97 3.64 11.74l.64-3.74L1.56 5.35l3.76-.55L7 1.4z" />
                                </svg>
                              </span>
                            ) : null}
                            {doc.has_pdf ? <span className="rwb-res-pdf-tag">PDF</span> : null}
                            <span className="rwb-res-featured-src">{doc.source || '—'}</span>
                            {doc.stock_code ? (
                              <span className="rwb-res-mono rwb-res-featured-code">
                                {doc.stock_name ? `${doc.stock_name} ` : ''}
                                {doc.stock_code}
                              </span>
                            ) : null}
                          </div>
                          <h3 data-tooltip={doc.title}>{doc.title}</h3>
                          {doc.summary ? <p>{doc.summary}</p> : null}
                        </div>
                        <span className="rwb-res-featured-arrow" aria-hidden="true">
                          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M6 3.5L10.5 8L6 12.5" />
                          </svg>
                        </span>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <StateView variant="empty" title="暂无重点精选">
                    <p>可刷新数据或输入证券代码回车定向检索。</p>
                  </StateView>
                )}
              </div>
            </div>
          ) : (
            <div className="rwb-res-reader-shell">
              <div className="rwb-res-reader-toolbar">
                <div className="rwb-res-reader-nav-left">
                  <button
                    type="button"
                    className="rwb-res-back-pill"
                    data-tooltip="返回重点精选（Esc）"
                    onClick={() => setSelectedDocId(null)}
                  >
                    <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M10 3.5L5.5 8L10 12.5" />
                    </svg>
                    <span>精选</span>
                  </button>
                  {selectedIndex >= 0 && filteredDocs.length > 1 ? (
                    <div className="rwb-res-reader-stepper" role="group" aria-label="切换上下篇文档">
                      <button
                        type="button"
                        className="rwb-res-step-btn"
                        aria-label="上一篇文档"
                        data-tooltip="上一篇（k / ↑）"
                        onClick={() => stepSelectedDoc(-1)}
                      >
                        <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M8.75 3.25L5 7l3.75 3.75" />
                        </svg>
                      </button>
                      <span className="rwb-res-stepper-val rwb-res-mono">
                        {selectedIndex + 1} / {filteredDocs.length}
                      </span>
                      <button
                        type="button"
                        className="rwb-res-step-btn"
                        aria-label="下一篇文档"
                        data-tooltip="下一篇（j / ↓）"
                        onClick={() => stepSelectedDoc(1)}
                      >
                        <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M5.25 3.25L9 7l-3.75 3.75" />
                        </svg>
                      </button>
                    </div>
                  ) : null}
                </div>

                <div className="rwb-res-reader-actions">
                  {selectedDoc.detail_kind === 'zhiqiu_report' && activeDetail?.attach_obj_id ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      className="rwb-res-cta-btn rwb-res-docqa-toggle"
                      pressed={docqaOpen}
                      data-res-docqa-toggle=""
                      data-tooltip="直接针对当前 PDF 原件向知丘 DocQA 提问"
                      onClick={() => setDocqaOpen((v) => !v)}
                    >
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M2.5 3.75A1.75 1.75 0 0 1 4.25 2h7.5a1.75 1.75 0 0 1 1.75 1.75v6a1.75 1.75 0 0 1-1.75 1.75H6.5L3 14v-2.5h-.5" />
                        <path d="M5.75 6h4.5M5.75 8.5h3" />
                      </svg>
                      <span>问 PDF</span>
                    </Button>
                  ) : null}
                  <Button
                    variant="primary"
                    size="sm"
                    className="rwb-res-cta-btn"
                    onClick={() =>
                      dispatchResearchHarness(
                        buildResearchDocHarnessPrompt(selectedDoc, activeDetail, 'extract'),
                        `已带入「${selectedDoc.title}」到 Harness 提炼要点与分歧（未自动发送）`,
                        selectedDoc.title,
                      )
                    }
                  >
                    <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M8 2.2l1.25 3.55L12.8 7l-3.55 1.25L8 11.8 6.75 8.25 3.2 7l3.55-1.25L8 2.2z" />
                      <path d="M12.6 10.6l.55 1.45 1.45.55-1.45.55-.55 1.45-.55-1.45-1.45-.55 1.45-.55.55-1.45z" />
                    </svg>
                    <span>AI 提炼要点</span>
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    className="rwb-res-cta-btn"
                    onClick={() =>
                      dispatchResearchHarness(
                        buildResearchDocHarnessPrompt(selectedDoc, activeDetail, 'deep'),
                        `已带入「${selectedDoc.title}」到 Harness 深度研读（未自动发送）`,
                        selectedDoc.title,
                      )
                    }
                  >
                    <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M2.5 3.5h4.25A2.25 2.25 0 0 1 9 5.75v7.75a1.5 1.5 0 0 0-1.5-1.5H2.5V3.5z" />
                      <path d="M13.5 3.5H9.25A2.25 2.25 0 0 0 7 5.75v7.75a1.5 1.5 0 0 1 1.5-1.5h5V3.5z" />
                    </svg>
                    <span>深度研读</span>
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rwb-res-cta-btn"
                    data-logic-intake-handoff={selectedDoc.id}
                    onClick={() => {
                      const detailSections = (activeDetail?.sections || [])
                        .slice(0, 6)
                        .map((s) => `${s.title}\n${s.text}`)
                        .join('\n\n');
                      handoffToLogicIntake({
                        title: activeDetail?.title || selectedDoc.title,
                        text:
                          [
                            activeDetail?.body,
                            detailSections,
                            selectedDoc.summary,
                            selectedDoc.body_preview,
                          ]
                            .map((p) => String(p || '').trim())
                            .filter(Boolean)
                            .join('\n\n') || selectedDoc.title,
                        source_label:
                          [selectedDoc.broker || selectedDoc.source, selectedDoc.doc_type]
                            .filter(Boolean)
                            .join(' · ') || '研究洞察',
                        evidence_tier: 'L2',
                        doc_date: selectedDoc.published_at || undefined,
                        target_symbol: selectedDoc.stock_code || undefined,
                      });
                    }}
                  >
                    <ShellIcon name="layers" />
                    <span>送入逻辑拆解</span>
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rwb-res-cta-btn"
                    pressed={compareIds.includes(selectedDoc.id)}
                    onClick={() => toggleCompare(selectedDoc.id)}
                    disabled={!compareIds.includes(selectedDoc.id) && compareIds.length >= 5}
                    data-tooltip={compareIds.includes(selectedDoc.id) ? '移出多文档对比' : '加入多文档横向对比'}
                  >
                    {compareIds.includes(selectedDoc.id) ? (
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M3.5 8.2L6.5 11.2L12.5 4.8" />
                      </svg>
                    ) : (
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M8 3.5v9M3.5 8h9" />
                      </svg>
                    )}
                    <span>{compareIds.includes(selectedDoc.id) ? '对比中' : '对比'}</span>
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rwb-res-cta-btn"
                    pressed={copiedDocId === selectedDoc.id}
                    data-tooltip="复制标题与核心摘要"
                    onClick={() => handleCopyDocSummary(selectedDoc)}
                  >
                    {copiedDocId === selectedDoc.id ? (
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M3.5 8.2L6.5 11.2L12.5 4.8" />
                      </svg>
                    ) : (
                      <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <rect x="5.5" y="5.5" width="7.5" height="8" rx="1.5" />
                        <path d="M10.5 5.5V3.75A1.25 1.25 0 0 0 9.25 2.5H4.25A1.25 1.25 0 0 0 3 3.75v6.5A1.25 1.25 0 0 0 4.25 11.5H5.5" />
                      </svg>
                    )}
                    <span>{copiedDocId === selectedDoc.id ? '已复制' : '复制'}</span>
                  </Button>
                  {(() => {
                    const href = sanitizeHref(activeDetail?.pdf_url || selectedDoc.url || undefined);
                    return href ? (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rwb-res-ext-link"
                        data-tooltip="在新标签页打开原始文档"
                      >
                        <span>原文</span>
                        <svg className="rwb-res-btn-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M6.25 3.25H3.75A1.5 1.5 0 0 0 2.25 4.75v7.5a1.5 1.5 0 0 0 1.5 1.5h7.5a1.5 1.5 0 0 0 1.5-1.5v-2.5" />
                          <path d="M9.5 2.5h4v4" />
                          <path d="M13.5 2.5L7.75 8.25" />
                        </svg>
                      </a>
                    ) : null;
                  })()}
                </div>
              </div>

              <div className="rwb-res-reader-scroll" ref={readerScrollRef}>
                {(() => {
                  const primaryAtt = activeDetail?.attachments?.[0] || null;
                  const rawPdfHref = sanitizeHref(
                    primaryAtt?.url || activeDetail?.pdf_url || undefined,
                  );
                  const isInlinePdf = Boolean(
                    rawPdfHref &&
                      rawPdfHref.startsWith('/api/research/discovery/research-docs/pdf/preview'),
                  );
                  const downloadHref = sanitizeHref(
                    primaryAtt?.download_url ||
                      (isInlinePdf && rawPdfHref ? `${rawPdfHref}&download=1` : undefined),
                  );
                  const analystsText = activeDetail?.analysts?.length
                    ? activeDetail.analysts.join('、')
                    : '';
                  return (
                    <article
                      className={`rwb-res-reader${isInlinePdf ? ' is-pdf-mode' : ''}`}
                      key={selectedDoc.id}
                    >
                      <header className="rwb-res-reader-header">
                        <div className="rwb-res-reader-eyebrow">
                          <span className={`rwb-res-type-badge is-${selectedDoc.tab_key}`}>
                            {selectedDoc.doc_type}
                          </span>
                          {selectedDoc.is_watchlist ? (
                            <span className="rwb-res-wl-pill">
                              <svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true">
                                <path d="M7 1.4l1.68 3.4 3.76.55-2.72 2.65.64 3.74L7 9.97 3.64 11.74l.64-3.74L1.56 5.35l3.76-.55L7 1.4z" />
                              </svg>
                              自选
                            </span>
                          ) : null}
                          {selectedDoc.has_pdf ? <span className="rwb-res-pdf-tag">PDF</span> : null}
                          {selectedDoc.stock_code ? (
                            <a
                              href={`#/assets?asset=${encodeURIComponent(selectedDoc.stock_code)}`}
                              className="rwb-res-reader-stock-pill"
                              data-tooltip={`前往 ${selectedDoc.stock_name || selectedDoc.stock_code} 标的终端`}
                            >
                              {selectedDoc.stock_name ? <span>{selectedDoc.stock_name}</span> : null}
                              <span className="rwb-res-mono">{selectedDoc.stock_code}</span>
                              <span aria-hidden="true">↗</span>
                            </a>
                          ) : null}
                        </div>

                        <h2 className="rwb-res-reader-title">{selectedDoc.title}</h2>

                        <div className="rwb-res-reader-meta">
                          <span>{selectedDoc.source || '—'}</span>
                          {analystsText ? (
                            <>
                              <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                              <span>{analystsText}</span>
                            </>
                          ) : null}
                          {selectedDoc.status_label &&
                          selectedDoc.status_label !== selectedDoc.doc_type ? (
                            <>
                              <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                              <span>{selectedDoc.status_label}</span>
                            </>
                          ) : null}
                          {selectedDoc.pages ? (
                            <>
                              <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                              <span className="rwb-res-mono">
                                {selectedDoc.pages} {selectedDoc.tab_key === 'quant' ? '次引用' : '页'}
                              </span>
                            </>
                          ) : null}
                          <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                          <span className="rwb-res-mono">{formatDocDate(selectedDoc.published_at)}</span>
                        </div>
                      </header>

                      {selectedDoc.summary ? (
                        <div className="rwb-res-summary-box">
                          <div className="rwb-res-summary-head">
                            <span className="rwb-res-summary-label">核心摘要</span>
                          </div>
                          <p>{selectedDoc.summary}</p>
                        </div>
                      ) : null}

                      {docqaOpen &&
                      selectedDoc.detail_kind === 'zhiqiu_report' &&
                      activeDetail?.attach_obj_id ? (
                        <section className="rwb-res-docqa-panel" aria-label="问这篇研报 PDF">
                          <div className="rwb-res-docqa-head">
                            <span className="rwb-res-docqa-title">问这篇研报（DocQA）</span>
                            <div className="rwb-res-docqa-presets">
                              {RESEARCH_DOCQA_PRESETS.map((preset) => (
                                <button
                                  key={preset}
                                  type="button"
                                  className="rwb-res-docqa-chip"
                                  disabled={docqaLoading}
                                  onClick={() =>
                                    void handleAskDocqa(activeDetail.attach_obj_id || '', preset)
                                  }
                                >
                                  {preset}
                                </button>
                              ))}
                            </div>
                          </div>
                          <form
                            className="rwb-res-docqa-form"
                            onSubmit={(ev) => {
                              ev.preventDefault();
                              void handleAskDocqa(activeDetail.attach_obj_id || '', docqaInput);
                            }}
                          >
                            <input
                              type="text"
                              className="rwb-res-docqa-input"
                              value={docqaInput}
                              placeholder="直接询问这篇 PDF 的盈利预测、数据口径、结论或风险…"
                              aria-label="向当前研报 PDF 提问"
                              disabled={docqaLoading}
                              onChange={(ev) => setDocqaInput(ev.currentTarget.value)}
                            />
                            <Button
                              type="submit"
                              variant="primary"
                              size="sm"
                              disabled={docqaLoading || !docqaInput.trim()}
                            >
                              {docqaLoading ? '解析中…' : '提问'}
                            </Button>
                          </form>
                          {docqaError ? <StatusBanner tone="danger">{docqaError}</StatusBanner> : null}
                          {docqaLoading ? (
                            <div className="rwb-res-docqa-loading" role="status">
                              正在读取原版 PDF 并生成结构化回答…
                            </div>
                          ) : null}
                          {docqaHistory.length > 0 ? (
                            <div className="rwb-res-docqa-answers">
                              {docqaHistory.map((turn, idx) => (
                                <div key={idx} className="rwb-res-docqa-turn">
                                  <div className="rwb-res-docqa-q">
                                    <span className="rwb-res-qa-badge rwb-res-mono">Q</span>
                                    <span>{turn.question}</span>
                                  </div>
                                  <div className="rwb-res-docqa-a">
                                    <SafeMarkdown content={turn.answer} />
                                  </div>
                                </div>
                              ))}
                            </div>
                          ) : null}
                        </section>
                      ) : null}

                      {isInlinePdf && rawPdfHref ? (
                        <section className="rwb-res-pdf-viewer" aria-label="原版 PDF 在线阅读器">
                          <div className="rwb-res-pdf-bar">
                            <div className="rwb-res-pdf-info">
                              <svg
                                className="rwb-res-btn-ico"
                                viewBox="0 0 16 16"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="1.6"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                                aria-hidden="true"
                              >
                                <path d="M9.5 1.75H4.25A1.5 1.5 0 0 0 2.75 3.25v9.5a1.5 1.5 0 0 0 1.5 1.5h7.5a1.5 1.5 0 0 0 1.5-1.5V5.5L9.5 1.75z" />
                                <path d="M9.25 1.75V5.75h4" />
                              </svg>
                              <strong className="rwb-res-pdf-name">
                                {primaryAtt?.filename || `${selectedDoc.title}.pdf`}
                              </strong>
                              {primaryAtt?.size_bytes ? (
                                <span className="rwb-res-mono rwb-res-pdf-meta">
                                  {formatByteSize(primaryAtt.size_bytes)}
                                </span>
                              ) : null}
                              {(primaryAtt?.pages || selectedDoc.pages) ? (
                                <span className="rwb-res-mono rwb-res-pdf-meta">
                                  · {primaryAtt?.pages || selectedDoc.pages} 页
                                </span>
                              ) : null}
                            </div>
                            <div className="rwb-res-pdf-actions">
                              <a
                                href={rawPdfHref}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="rwb-res-pdf-act-link"
                                data-tooltip="在新标签页全屏阅读 PDF"
                              >
                                新标签打开 ↗
                              </a>
                              {downloadHref ? (
                                <a
                                  href={downloadHref}
                                  download={primaryAtt?.filename || undefined}
                                  className="rwb-res-pdf-act-link is-primary"
                                  data-tooltip="下载原版 PDF 到本地"
                                >
                                  下载 PDF
                                </a>
                              ) : null}
                            </div>
                          </div>
                          <iframe
                            src={`${rawPdfHref}#toolbar=1&navpanes=0&view=FitH`}
                            className="rwb-res-pdf-frame"
                            title={`${selectedDoc.title} 原版 PDF 预览`}
                          />
                        </section>
                      ) : activeDetail?.attachments?.length ? (
                        <div className="rwb-opinion-detail-list rwb-res-att-list">
                          {activeDetail.attachments.map((att, idx) => {
                            const attHref = sanitizeHref(att.url || undefined);
                            const attDownloadHref = sanitizeHref(att.download_url || undefined);
                            return (
                              <div key={idx} className="rwb-opinion-detail-card">
                                <strong>{att.filename || `研报附件 ${idx + 1}`}</strong>
                                <p>
                                  {formatByteSize(att.size_bytes) || 'PDF 附件'}
                                  {attHref ? (
                                    <>
                                      {' · '}
                                      <a href={attHref} target="_blank" rel="noopener noreferrer">
                                        打开 PDF ↗
                                      </a>
                                    </>
                                  ) : null}
                                  {attDownloadHref && attDownloadHref !== attHref ? (
                                    <>
                                      {' · '}
                                      <a href={attDownloadHref} download={att.filename || undefined}>
                                        下载
                                      </a>
                                    </>
                                  ) : null}
                                </p>
                              </div>
                            );
                          })}
                        </div>
                      ) : null}

                      {isInlinePdf &&
                      activeDetail?.attachments &&
                      activeDetail.attachments.length > 1 ? (
                        <div className="rwb-opinion-detail-list rwb-res-att-list">
                          {activeDetail.attachments.slice(1).map((att, idx) => {
                            const attHref = sanitizeHref(att.url || undefined);
                            return (
                              <div key={idx} className="rwb-opinion-detail-card">
                                <strong>{att.filename || `附加 PDF ${idx + 2}`}</strong>
                                <p>
                                  {formatByteSize(att.size_bytes) || 'PDF 附件'}
                                  {attHref ? (
                                    <>
                                      {' · '}
                                      <a href={attHref} target="_blank" rel="noopener noreferrer">
                                        打开 PDF ↗
                                      </a>
                                    </>
                                  ) : null}
                                </p>
                              </div>
                            );
                          })}
                        </div>
                      ) : null}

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
                                    <h4 className="rwb-res-section-title">{sec.title}</h4>
                                    {sec.text ? (
                                      <ResearchStructuredBody text={sec.text} />
                                    ) : (
                                      <p className="muted small">—</p>
                                    )}
                                  </section>
                                ))}
                              </div>
                            ) : null}
                            {activeDetail?.body ? (
                              <ResearchStructuredBody
                                text={activeDetail.body}
                                className="rwb-res-body-text"
                              />
                            ) : null}
                          </>
                        )}
                      </div>
                    </article>
                  );
                })()}
              </div>
            </div>
          )}
        </aside>
      </div>
      )}

      <GlassModal
        open={Boolean(chartLightboxOpen && selectedChart)}
        size="lg"
        title={selectedChart?.title || '研报图表原图预览'}
        returnFocusSelector="[data-res-chart-lightbox]"
        onClose={() => setChartLightboxOpen(false)}
      >
        {selectedChart ? (
          <div className="rwb-res-chart-lightbox">
            <div className="rwb-res-chart-lightbox-bar">
              <span className="muted small">
                {selectedChart.org}
                {selectedChart.authors?.length ? ` · ${selectedChart.authors.join('、')}` : ''}
                {selectedChart.published_at ? ` · ${formatDocDate(selectedChart.published_at)}` : ''}
              </span>
              <div className="rwb-res-pdf-actions">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={excelDownloadingId === selectedChart.pic_id}
                  onClick={() => void handleDownloadChartExcel(selectedChart)}
                >
                  {excelDownloadingId === selectedChart.pic_id ? '下载中…' : '下载原始 Excel'}
                </Button>
                {selectedChart.source_doc_id ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => handleOpenChartSourceReport(selectedChart)}
                  >
                    查看原研报
                  </Button>
                ) : null}
                <a
                  href={selectedChart.preview_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="rwb-res-pdf-act-link"
                >
                  新标签打开 ↗
                </a>
              </div>
            </div>
            <div className="rwb-res-chart-lightbox-stage">
              <img
                src={selectedChart.preview_url}
                alt={selectedChart.title}
                className="rwb-res-chart-lightbox-img"
              />
            </div>
          </div>
        ) : null}
      </GlassModal>

      <GlassModal
        open={showAdvancedSnapshot}
        drawer
        size="lg"
        title="高级 DataHub 快照检索"
        returnFocusSelector="[data-res-snapshot-toggle]"
        onClose={() => setShowAdvancedSnapshot(false)}
      >
        <div className="rwb-res-advanced-panel">
          <div className="rwb-res-advanced-head">
            <p className="muted small">
              按需发起显式查询并冻结来源与截止时点快照，可一键带入 Harness Agent。
            </p>
            <RefreshButton
              size="sm"
              loading={Boolean(props.loading)}
              label="刷新目录"
              loadingLabel="刷新中…"
              onClick={() => props.onRefresh?.()}
            />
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

          <GlassCard title={search.description} className="desk-hero" compact>
            <p className="muted">
              {search.capability
                ? `${search.capability.description || '按需查询并保存真实数据快照'} · ${search.capability.sourceCount ?? 0} 个登记来源，${search.capability.callableSourceCount ?? 0} 个当前可调用。`
                : '能力目录尚未提供此查询，刷新后重试；已有查询快照仍保留。'}
            </p>
            <div className="button-row">
              <Button
                variant="secondary"
                size="sm"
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
                size="sm"
                pending={Boolean(props.busy)}
                data-workbench-run=""
                disabled={!search.callable || Boolean(props.busy)}
              >
                {search.callable ? '查询并生成快照' : '当前无可用来源'}
              </Button>
              <span className="muted small">仅在提交后联网取数。</span>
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
                    <dd>{search.latestQuery.provider || '—'}</dd>
                  </div>
                  <div>
                    <dt>结果</dt>
                    <dd>{search.latestQuery.datasetStatus || '—'}</dd>
                  </div>
                  <div>
                    <dt>行数</dt>
                    <dd className="rwb-res-mono">{String(search.latestQuery.rowCount ?? '—')}</dd>
                  </div>
                  <div>
                    <dt>截止时间</dt>
                    <dd className="rwb-res-mono">{search.latestQuery.asOf || '—'}</dd>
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
                <p>选择参数生成数据快照后，可一键带入 Harness Agent 继续研究。</p>
              </StateView>
            )}
          </section>
        </div>
      </GlassModal>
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

interface CalendarDayHighlight {
  label: string;
  tone: 'holiday' | 'high' | 'watchlist' | 'event';
}

interface CalendarDaySummary {
  date: string;
  day_num?: number;
  label: string;
  weekday: string;
  in_month?: boolean;
  is_today: boolean;
  total: number;
  high_count: number;
  watchlist_count: number;
  holiday_badge?: string;
  highlights?: CalendarDayHighlight[];
}

interface CalendarFeedItem {
  id: string;
  date: string;
  end_date: string | null;
  time_label: string;
  title: string;
  original_title?: string | null;
  category: 'macro' | 'company' | 'events' | 'holidays' | 'exchange' | 'catalyst';
  category_label: string;
  sub_category?: string;
  kind_badge?: string;
  holiday_badge?: string;
  region: string;
  region_label: string;
  currency: string;
  importance: 'high' | 'medium' | 'low';
  previous: string | null;
  forecast: string | null;
  actual: string | null;
  surprise_direction?: 'up' | 'down' | 'flat' | 'pending';
  metric_primary?: string;
  metric_secondary?: string;
  imminent_label?: string;
  is_watchlist: boolean;
  bookmarked?: boolean;
  is_custom?: boolean;
  stock_code: string;
  stock_name: string;
  sector_tag?: string;
  source: string;
  source_url: string | null;
  summary: string;
  event_study_hint: string;
  days_until?: number;
}

interface CalendarFeedPayload {
  view?: 'week' | 'month';
  anchor_date: string;
  today: string;
  week_start: string;
  week_end: string;
  range_start?: string;
  range_end?: string;
  month_label?: string;
  days: CalendarDaySummary[];
  items: CalendarFeedItem[];
  upcoming_holidays?: CalendarFeedItem[];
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

function shiftIsoMonth(isoDate: string, deltaMonths: number): string {
  const parts = isoDate.split('-').map((n) => Number(n));
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return isoDate;
  const d = new Date(Date.UTC(parts[0], parts[1] - 1 + deltaMonths, 1));
  return d.toISOString().slice(0, 10);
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

const CAL_TABS: Array<{ id: 'all' | 'macro' | 'company' | 'events' | 'holidays'; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'macro', label: '宏观' },
  { id: 'company', label: '公司' },
  { id: 'events', label: '活动' },
  { id: 'holidays', label: '休市' },
];

const CAL_SUB_FILTERS: Record<string, Array<{ value: string; label: string }>> = {
  macro: [
    { value: 'all', label: '全部' },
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
    { value: '产业大会', label: '产业大会' },
    { value: '赛事活动', label: '赛事活动' },
    { value: '政策会议', label: '政策会议' },
    { value: '指数调样', label: '指数调样' },
  ],
  holidays: [
    { value: 'all', label: '全部' },
    { value: 'CN', label: '中国' },
    { value: 'HK', label: '香港' },
    { value: 'US', label: '美国' },
  ],
};

function CalendarWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const [feed, setFeed] = useState<CalendarFeedPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'week' | 'month'>('week');
  const [anchorDate, setAnchorDate] = useState<string>('');
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'all' | 'macro' | 'company' | 'events' | 'holidays'>('all');
  const [subFilter, setSubFilter] = useState<string>('all');
  const [unreleasedOnly, setUnreleasedOnly] = useState(false);
  const [highOnly, setHighOnly] = useState(false);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [railOpen, setRailOpen] = useState(true);
  const [expandedPastDays, setExpandedPastDays] = useState<Record<string, boolean>>({});
  const [bookmarkMap, setBookmarkMap] = useState<Record<string, boolean>>({});

  // Inline quick-add event form
  const [addOpen, setAddOpen] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newDate, setNewDate] = useState('');
  const [newCategory, setNewCategory] = useState<'events' | 'macro' | 'company' | 'holidays'>('events');
  const [newStockCode, setNewStockCode] = useState('');
  const [addBusy, setAddBusy] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const newTitleInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const loadCalendar = async (opts?: { anchor?: string; view?: 'week' | 'month'; refresh?: boolean }) => {
    const targetAnchor = opts?.anchor !== undefined ? opts.anchor : anchorDate;
    const targetView = opts?.view !== undefined ? opts.view : viewMode;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    const qs = new URLSearchParams();
    qs.set('view', targetView);
    if (targetAnchor) qs.set('anchor', targetAnchor);
    if (opts?.refresh) qs.set('refresh', 'true');
    const url = `/api/research/events/calendar-feed?${qs.toString()}`;
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(url, { headers: { Accept: 'application/json' }, signal: ctrl.signal });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = (await resp.json()) as CalendarFeedPayload;
      if (ctrl.signal.aborted) return;
      setFeed(payload);
      setBookmarkMap((prev) => {
        const next = { ...prev };
        for (const it of [...(payload.items || []), ...(payload.upcoming_holidays || [])]) {
          next[it.id] = Boolean(it.bookmarked);
        }
        return next;
      });
      if (!newDate && payload.today) {
        setNewDate(payload.today);
      }
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return;
      setError(err instanceof Error ? err.message : '财经日历加载失败，请稍后重试。');
    } finally {
      if (!ctrl.signal.aborted) setLoading(false);
    }
  };

  useEffect(() => {
    void loadCalendar({ anchor: anchorDate, view: viewMode, refresh: false });
    return () => {
      abortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [anchorDate, viewMode]);

  useEffect(() => {
    if (addOpen) {
      window.setTimeout(() => newTitleInputRef.current?.focus(), 20);
    }
  }, [addOpen]);

  const isBookmarked = (item: CalendarFeedItem): boolean => {
    if (Object.hasOwn(bookmarkMap, item.id)) return Boolean(bookmarkMap[item.id]);
    return Boolean(item.bookmarked);
  };

  const toggleBookmark = async (item: CalendarFeedItem) => {
    const nextVal = !isBookmarked(item);
    setBookmarkMap((prev) => ({ ...prev, [item.id]: nextVal }));
    try {
      const resp = await fetch('/api/research/events/calendar-bookmarks/toggle', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({ item_id: item.id, title: item.title, date: item.date }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      notifyToast(nextVal ? `已收藏：${item.title.slice(0, 22)}` : '已取消收藏', { tone: 'success' });
    } catch {
      setBookmarkMap((prev) => ({ ...prev, [item.id]: !nextVal }));
      notifyToast('收藏状态保存失败，请重试', { tone: 'error' });
    }
  };

  const handleCreateCustomEvent = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const title = newTitle.trim();
    const targetDate = (newDate || feed?.today || new Date().toISOString().slice(0, 10)).slice(0, 10);
    if (!title) {
      notifyToast('请先输入事件名称', { tone: 'warning' });
      return;
    }
    setAddBusy(true);
    try {
      const resp = await fetch('/api/research/events/calendar-custom', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          title,
          date: targetDate,
          category: newCategory,
          stock_code: newStockCode.trim().toUpperCase(),
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const created = (await resp.json()) as CalendarFeedItem;
      setNewTitle('');
      setNewStockCode('');
      setAddOpen(false);
      notifyToast(`已添加至日历：${created.title}`, { tone: 'success' });
      if (feed?.range_start && feed?.range_end && (targetDate < feed.range_start || targetDate > feed.range_end)) {
        setAnchorDate(targetDate);
      } else {
        await loadCalendar({ anchor: anchorDate, view: viewMode, refresh: false });
      }
      setSelectedItemId(created.id);
      if (!railOpen) setRailOpen(true);
    } catch {
      notifyToast('添加自定义事件失败，请检查日期格式后重试', { tone: 'error' });
    } finally {
      setAddBusy(false);
    }
  };

  const handleDeleteCustomEvent = async (item: CalendarFeedItem) => {
    try {
      const resp = await fetch(`/api/research/events/calendar-custom/${encodeURIComponent(item.id)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      setConfirmDeleteId(null);
      setSelectedItemId(null);
      notifyToast('已删除自建日程', { tone: 'success' });
      await loadCalendar({ anchor: anchorDate, view: viewMode, refresh: false });
    } catch {
      notifyToast('删除失败，请稍后重试', { tone: 'error' });
    }
  };

  const sourcePool = useMemo(() => {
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
  }, [feed?.items, feed?.upcoming_holidays, activeTab, selectedDay]);

  const filteredItems = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return sourcePool.filter((item) => {
      const normCat = item.category === 'exchange' ? 'holidays' : item.category;
      if (selectedDay && item.date !== selectedDay) return false;
      if (activeTab !== 'all' && normCat !== activeTab) return false;
      if (subFilter !== 'all') {
        if (activeTab === 'macro' || activeTab === 'holidays') {
          if (item.region !== subFilter) return false;
        } else {
          if ((item.sub_category || '') !== subFilter) return false;
        }
      }
      if (unreleasedOnly && activeTab === 'macro' && Boolean(item.actual)) return false;
      if (highOnly && item.importance !== 'high') return false;
      if (watchlistOnly && !item.is_watchlist && !isBookmarked(item)) return false;
      if (kw) {
        const hay = `${item.title} ${item.region_label} ${item.category_label} ${item.sub_category || ''} ${item.stock_code} ${item.stock_name} ${item.sector_tag || ''} ${item.source} ${item.summary}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourcePool, selectedDay, activeTab, subFilter, unreleasedOnly, highOnly, watchlistOnly, keyword, bookmarkMap]);

  const groupedByDate = useMemo(() => {
    const map = new Map<string, CalendarFeedItem[]>();
    for (const item of filteredItems) {
      const list = map.get(item.date) || [];
      list.push(item);
      map.set(item.date, list);
    }
    return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [filteredItems]);

  const visibleRowIds = useMemo(() => {
    const ids: string[] = [];
    for (const [dayIso, dayItems] of groupedByDate) {
      const isPastDay =
        !selectedDay &&
        !keyword.trim() &&
        activeTab !== 'holidays' &&
        Boolean(feed?.today) &&
        dayIso < (feed?.today || '');
      const isCollapsed = isPastDay && !expandedPastDays[dayIso];
      if (!isCollapsed) {
        for (const it of dayItems) ids.push(it.id);
      }
    }
    return ids;
  }, [groupedByDate, selectedDay, keyword, activeTab, feed?.today, expandedPastDays]);

  const dayMetaByDate = useMemo(() => {
    const m = new Map<string, CalendarDaySummary>();
    for (const d of feed?.days || []) m.set(d.date, d);
    return m;
  }, [feed?.days]);

  const selectedItem = useMemo(() => {
    if (!selectedItemId) return null;
    const all = [
      ...(feed?.items || []),
      ...(feed?.upcoming_holidays || []),
      ...(feed?.upcoming_highlights || []),
    ];
    return all.find((x) => x.id === selectedItemId) || null;
  }, [feed?.items, feed?.upcoming_holidays, feed?.upcoming_highlights, selectedItemId]);

  const shiftPeriod = (direction: -1 | 1) => {
    const base = feed?.anchor_date || anchorDate || new Date().toISOString().slice(0, 10);
    setSelectedDay(null);
    setSelectedItemId(null);
    setAnchorDate(viewMode === 'month' ? shiftIsoMonth(base, direction) : shiftIsoDate(base, direction * 7));
  };

  const resetToToday = () => {
    setSelectedDay(null);
    setSelectedItemId(null);
    setAnchorDate('');
  };

  const jumpToCountdownItem = (item: CalendarFeedItem) => {
    setSelectedItemId(item.id);
    setConfirmDeleteId(null);
    if (!railOpen) setRailOpen(true);
    if (feed?.range_start && feed?.range_end && (item.date < feed.range_start || item.date > feed.range_end)) {
      setSelectedDay(null);
      setAnchorDate(item.date);
    }
  };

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

  // Keyboard navigation (UI_STANDARDS §4.3: j/k/Arrows, [/], Esc — documented in page-guide-catalog.ts)
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.key === 'Escape') {
        if (addOpen) {
          setAddOpen(false);
        } else if (selectedItemId) {
          setSelectedItemId(null);
          setConfirmDeleteId(null);
        }
        return;
      }
      if (event.key === '[') {
        event.preventDefault();
        shiftPeriod(-1);
        return;
      }
      if (event.key === ']') {
        event.preventDefault();
        shiftPeriod(1);
        return;
      }
      if (event.key === 'j' || event.key === 'ArrowDown' || event.key === 'k' || event.key === 'ArrowUp') {
        if (!visibleRowIds.length) return;
        event.preventDefault();
        const curIdx = selectedItemId ? visibleRowIds.indexOf(selectedItemId) : -1;
        const nextIdx =
          event.key === 'j' || event.key === 'ArrowDown'
            ? curIdx < 0
              ? 0
              : Math.min(visibleRowIds.length - 1, curIdx + 1)
            : curIdx <= 0
              ? 0
              : curIdx - 1;
        setSelectedItemId(visibleRowIds[nextIdx]);
        setConfirmDeleteId(null);
        if (!railOpen) setRailOpen(true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visibleRowIds, selectedItemId, addOpen, railOpen, viewMode, anchorDate, feed?.anchor_date]);

  const periodRangeLabel = useMemo(() => {
    if (viewMode === 'month') {
      return feed?.month_label || (anchorDate ? `${anchorDate.slice(0, 4)} 年 ${Number(anchorDate.slice(5, 7))} 月` : '本月');
    }
    const span =
      feed?.week_start && feed?.week_end
        ? `${feed.week_start.slice(5).replace('-', '/')}–${feed.week_end.slice(5).replace('-', '/')}`
        : '';
    if (!span) return '本周';
    return anchorDate ? span : `本周 · ${span}`;
  }, [viewMode, feed?.month_label, feed?.week_start, feed?.week_end, anchorDate]);

  const subFilterOptions = CAL_SUB_FILTERS[activeTab] || null;
  const degradedSources = useMemo(
    () => (feed?.sources_status || []).filter((s) => s.status === 'unavailable'),
    [feed?.sources_status],
  );

  const renderMetricCell = (item: CalendarFeedItem) => {
    const normCat = item.category === 'exchange' ? 'holidays' : item.category;
    if (normCat === 'macro') {
      const dir = item.surprise_direction || 'pending';
      const toneCls =
        dir === 'up'
          ? 'is-up'
          : dir === 'down'
            ? 'is-down'
            : item.actual
              ? 'is-flat'
              : 'is-pending';
      const primaryText = item.actual || item.imminent_label || '待公布';
      const secondaryText = item.forecast
        ? `预期 ${item.forecast}`
        : item.previous
          ? `前值 ${item.previous}`
          : '';
      return (
        <div className="rwb-cal2-metric">
          <span className={`rwb-cal2-metric-main ${toneCls}${item.imminent_label ? ' is-imminent' : ''}`}>
            {primaryText}
          </span>
          {secondaryText ? <span className="rwb-cal2-metric-sub">{secondaryText}</span> : null}
        </div>
      );
    }
    if (normCat === 'holidays') {
      return (
        <div className="rwb-cal2-metric">
          <span className="rwb-cal2-metric-hol">{item.metric_primary || item.holiday_badge || item.time_label}</span>
          {item.metric_secondary ? <span className="rwb-cal2-metric-sub">{item.metric_secondary}</span> : null}
        </div>
      );
    }
    if (item.stock_code) {
      return (
        <div className="rwb-cal2-metric">
          <a
            href={`#/assets?asset=${encodeURIComponent(item.stock_code)}`}
            className="rwb-cal2-ticker-link"
            onClick={(e) => e.stopPropagation()}
            data-tooltip={`进入 ${item.stock_code} F9 深度终端`}
          >
            {item.stock_code}
          </a>
          {item.metric_secondary ? <span className="rwb-cal2-metric-sub">{item.metric_secondary}</span> : null}
        </div>
      );
    }
    return (
      <div className="rwb-cal2-metric">
        <span className="rwb-cal2-metric-tag">{item.sector_tag || item.metric_primary || ''}</span>
      </div>
    );
  };

  return (
    <section
      className="intel-page rwb-cal-page rwb-cal2-root"
      data-calendar-workspace="true"
      data-event-timeline="true"
    >
      <IntelNavStrip tabs={props.navTabs} />

      {/* 1. Single-Row Compact Header (strictly UI_STANDARDS components) */}
      <div className="rwb-cal2-header">
        <div className="rwb-cal2-head-left">
          <SegmentedControl
            label="周期视图"
            hideLegend
            size="sm"
            value={viewMode}
            options={[
              { value: 'week', label: '周' },
              { value: 'month', label: '月' },
            ]}
            onChange={(val) => {
              setViewMode(val as 'week' | 'month');
              setSelectedDay(null);
            }}
          />
          <div className="rwb-cal2-date-nav" role="group" aria-label="日期区间切换">
            <button
              type="button"
              className="rwb-cal2-nav-btn"
              aria-label={viewMode === 'month' ? '上一月' : '上一周'}
              data-tooltip={viewMode === 'month' ? '上一月 ([)' : '上一周 ([)'}
              onClick={() => shiftPeriod(-1)}
            >
              <ShellIcon name="chevronLeft" />
            </button>
            <span className="rwb-cal2-range-label">{periodRangeLabel}</span>
            <button
              type="button"
              className="rwb-cal2-nav-btn"
              aria-label={viewMode === 'month' ? '下一月' : '下一周'}
              data-tooltip={viewMode === 'month' ? '下一月 (])' : '下一周 (])'}
              onClick={() => shiftPeriod(1)}
            >
              <ShellIcon name="chevronRight" />
            </button>
          </div>
          {anchorDate ? (
            <Button variant="ghost" size="sm" onClick={resetToToday}>
              {viewMode === 'month' ? '回本月' : '回本周'}
            </Button>
          ) : null}
        </div>

        <div className="rwb-cal2-head-right">
          <IntelSearchBox
            scope="calendar"
            value={keyword}
            ariaLabel="搜索指标、活动或标的"
            placeholder="搜索指标 / 活动 / 标的..."
            onChange={(next) => setKeyword(next)}
          />
          <RefreshButton
            iconOnly
            size="sm"
            loading={loading}
            aria-label={loading ? '正在刷新财经日历' : '刷新财经日历'}
            title="静默刷新财经日历"
            onClick={() => void loadCalendar({ anchor: anchorDate, view: viewMode, refresh: true })}
          />
          <Button
            variant="primary"
            size="sm"
            onClick={() => setAddOpen((v) => !v)}
          >
            <ShellIcon name="plus" />
            <span>添加事件</span>
          </Button>
        </div>
      </div>

      {/* Inline Quick-Add Bar (flat hairline strip, zero heavy modal) */}
      {addOpen ? (
        <form className="rwb-cal2-quick-add" onSubmit={(e) => void handleCreateCustomEvent(e)}>
          <input
            ref={newTitleInputRef}
            type="text"
            className="rwb-cal2-input is-title"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="输入自定义事件名称（如：英伟达 GTC / 公司调研 / 政策窗口）"
            maxLength={180}
          />
          <input
            type="date"
            className="rwb-cal2-input is-date"
            value={newDate || feed?.today || ''}
            onChange={(e) => setNewDate(e.target.value)}
            aria-label="事件日期"
          />
          <Select
            value={newCategory}
            onChange={(e) => setNewCategory(e.target.value as 'events' | 'macro' | 'company' | 'holidays')}
            aria-label="事件类别"
            className="rwb-cal2-select"
          >
            <option value="events">活动与赛事</option>
            <option value="macro">宏观经济</option>
            <option value="company">公司与交易</option>
            <option value="holidays">节假与休市</option>
          </Select>
          <input
            type="text"
            className="rwb-cal2-input is-code"
            value={newStockCode}
            onChange={(e) => setNewStockCode(e.target.value)}
            placeholder="关联代码（可选）"
            maxLength={20}
          />
          <Button type="submit" variant="primary" size="sm" pending={addBusy}>
            保存
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={() => setAddOpen(false)}>
            取消
          </Button>
        </form>
      ) : null}

      {/* 2. Date Overview: Flat Borderless 8-Col Week Strip OR 7-Col Month Grid */}
      {viewMode === 'week' ? (
        <div className="rwb-cal2-week-strip" role="tablist" aria-label="本周7日分布">
          <button
            type="button"
            role="tab"
            aria-selected={selectedDay === null}
            className={`rwb-cal2-day-cell${selectedDay === null ? ' is-active' : ''}`}
            onClick={() => setSelectedDay(null)}
          >
            <div className="rwb-cal2-day-head">
              <span className="rwb-cal2-day-wk">整周</span>
            </div>
            {loading && !feed ? (
              <span className="rwb-skel-bar is-col-sm" aria-hidden="true" />
            ) : (
              <>
                <strong className="rwb-cal2-day-num">{feed?.summary.week_total ?? 0} 项</strong>
                <div className="rwb-cal2-day-labels">
                  {(feed?.summary.week_high ?? 0) > 0 ? (
                    <span className="is-imp">重磅 {feed?.summary.week_high}</span>
                  ) : null}
                  {(feed?.summary.week_watchlist ?? 0) > 0 ? (
                    <span className="is-wl">自选 {feed?.summary.week_watchlist}</span>
                  ) : null}
                </div>
              </>
            )}
          </button>

          {loading && !feed
            ? [0, 1, 2, 3, 4, 5, 6].map((idx) => (
                <div key={idx} className="rwb-cal2-day-cell is-skel" aria-hidden="true">
                  <span className="rwb-skel-bar is-col-sm" />
                  <span className="rwb-skel-bar is-col-md" />
                </div>
              ))
            : (feed?.days || []).slice(0, 7).map((d) => {
                const isActive = selectedDay === d.date;
                return (
                  <button
                    key={d.date}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    className={`rwb-cal2-day-cell${isActive ? ' is-active' : ''}${d.is_today ? ' is-today' : ''}`}
                    onClick={() => setSelectedDay(isActive ? null : d.date)}
                  >
                    <div className="rwb-cal2-day-head">
                      <span className="rwb-cal2-day-wk">{d.weekday}</span>
                      {d.is_today ? (
                        <span className="rwb-cal2-today-tag">今日</span>
                      ) : d.holiday_badge ? (
                        <span className="rwb-cal2-hol-tag">{d.holiday_badge}</span>
                      ) : (
                        <span className="rwb-cal2-day-cnt">{d.total}</span>
                      )}
                    </div>
                    <strong className="rwb-cal2-day-num">{d.label}</strong>
                    <div className="rwb-cal2-day-labels">
                      {d.high_count > 0 ? <span className="is-imp">重磅 {d.high_count}</span> : null}
                      {d.watchlist_count > 0 ? <span className="is-wl">自选 {d.watchlist_count}</span> : null}
                    </div>
                  </button>
                );
              })}
        </div>
      ) : (
        <div className="rwb-cal2-month-wrap" aria-label="月历视图">
          <div className="rwb-cal2-month-weekdays">
            {['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((wk) => (
              <span key={wk}>{wk}</span>
            ))}
          </div>
          <div className="rwb-cal2-month-grid">
            {(feed?.days || []).map((d) => {
              const isActive = selectedDay === d.date;
              const hasHol = Boolean(d.holiday_badge);
              return (
                <button
                  key={d.date}
                  type="button"
                  className={`rwb-cal2-mcell${d.in_month === false ? ' is-dim' : ''}${hasHol ? ' is-hol' : ''}${isActive ? ' is-active' : ''}`}
                  onClick={() => setSelectedDay(isActive ? null : d.date)}
                >
                  <div className="rwb-cal2-mcell-top">
                    <span className="rwb-cal2-mcell-day">{d.day_num ?? Number(d.date.slice(8))}</span>
                    {d.is_today ? (
                      <span className="rwb-cal2-today-tag">今</span>
                    ) : d.total > 0 ? (
                      <span className="rwb-cal2-day-cnt">{d.total}</span>
                    ) : null}
                  </div>
                  {(d.highlights || []).slice(0, 2).map((h, i) => (
                    <span key={i} className={`rwb-cal2-mtag is-${h.tone}`} data-tooltip={h.label}>
                      {h.label}
                    </span>
                  ))}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {error ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void loadCalendar({ anchor: anchorDate, view: viewMode, refresh: true })}
            >
              重试
            </Button>
          }
        >
          财经日历拉取失败：{error}
        </StatusBanner>
      ) : null}

      {!error && degradedSources.length >= 3 && feed ? (
        <StatusBanner tone="warning">
          部分外部日历源当前响应超时（{degradedSources.map((s) => s.label).join('、')}），已展示其余实时源与缓存结果。
        </StatusBanner>
      ) : null}

      {/* 3. Flat Split Workspace + Edge Divider Collapse Handle */}
      <div className={`rwb-cal2-body${railOpen ? '' : ' is-rail-collapsed'}`}>
        <div className="rwb-cal2-main">
          {/* Single Calm Tab + Quick-Toggle Row */}
          <div className="rwb-cal2-tabs-bar">
            <div className="rwb-cal2-tabs-list" role="tablist" aria-label="日历分类">
              {CAL_TABS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === t.id}
                  className={`rwb-cal2-tab${activeTab === t.id ? ' is-active' : ''}`}
                  onClick={() => {
                    setActiveTab(t.id);
                    setSubFilter('all');
                    if (t.id === 'holidays') setSelectedDay(null);
                  }}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div className="rwb-cal2-quick-toggles">
              <button
                type="button"
                className="rwb-cal2-toggle"
                aria-pressed={highOnly}
                onClick={() => setHighOnly((v) => !v)}
              >
                仅重磅
              </button>
              <button
                type="button"
                className="rwb-cal2-toggle"
                aria-pressed={watchlistOnly}
                onClick={() => setWatchlistOnly((v) => !v)}
              >
                <ShellIcon name={watchlistOnly ? 'bookmarkFilled' : 'bookmark'} />
                <span>自选</span>
              </button>
            </div>
          </div>

          {/* Contextual Sub-Filter Row (ONLY rendered inside specific tabs, zero clutter on '全部') */}
          {subFilterOptions ? (
            <div className="rwb-cal2-subfilter">
              <div className="rwb-cal2-subfilter-group">
                {subFilterOptions.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`rwb-cal2-chip${subFilter === opt.value ? ' is-active' : ''}`}
                    onClick={() => setSubFilter(opt.value)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              {activeTab === 'macro' ? (
                <button
                  type="button"
                  className="rwb-cal2-toggle"
                  aria-pressed={unreleasedOnly}
                  onClick={() => setUnreleasedOnly((v) => !v)}
                >
                  仅看未公布
                </button>
              ) : null}
            </div>
          ) : null}

          {/* Main Chronological Table */}
          {loading && !feed ? (
            <div className="rwb-cal2-skel" role="status" aria-label="正在加载财经日历">
              <div className="rwb-skel-table">
                {[0, 1, 2, 3, 4, 5].map((idx) => (
                  <div key={idx} className="rwb-skel-table-row">
                    <span className="rwb-skel-bar is-col-sm" />
                    <span className="rwb-skel-bar is-col-sm" />
                    <span className={`rwb-skel-bar is-col-lg is-w${(idx % 3) + 1}`} />
                    <span className="rwb-skel-bar is-col-md" />
                  </div>
                ))}
              </div>
            </div>
          ) : groupedByDate.length === 0 ? (
            <StateView
              variant="empty"
              title="当前筛选条件下暂无日程"
              action={
                selectedDay || activeTab !== 'all' || subFilter !== 'all' || highOnly || watchlistOnly || unreleasedOnly || Boolean(keyword.trim()) ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setSelectedDay(null);
                      setActiveTab('all');
                      setSubFilter('all');
                      setHighOnly(false);
                      setWatchlistOnly(false);
                      setUnreleasedOnly(false);
                      setKeyword('');
                    }}
                  >
                    重置筛选
                  </Button>
                ) : undefined
              }
            >
              <p>可切换「周 / 月」区间或重置筛选条件浏览更多财经与市场日程。</p>
            </StateView>
          ) : (
            <div className="rwb-cal2-table-scroll">
              <table className="rwb-cal-table rwb-cal2-table" data-no-sort="true">
                {activeTab === 'macro' ? (
                  <>
                    <colgroup>
                      <col className="col-time" />
                      <col className="col-region" />
                      <col />
                      <col className="col-num" />
                      <col className="col-num" />
                      <col className="col-num" />
                      <col className="col-bm" />
                    </colgroup>
                    <thead>
                      <tr>
                        <th>时间</th>
                        <th>地区</th>
                        <th>经济指标</th>
                        <th className="is-num">前值</th>
                        <th className="is-num">预期</th>
                        <th className="is-num">公布</th>
                        <th />
                      </tr>
                    </thead>
                  </>
                ) : (
                  <colgroup>
                    <col className="col-time" />
                    <col className="col-kind" />
                    <col />
                    <col className="col-metric" />
                    <col className="col-bm" />
                  </colgroup>
                )}
                <tbody>
                  {groupedByDate.map(([dayIso, dayItems]) => {
                    const meta = dayMetaByDate.get(dayIso);
                    const isPastDay =
                      !selectedDay &&
                      !keyword.trim() &&
                      activeTab !== 'holidays' &&
                      Boolean(feed?.today) &&
                      dayIso < (feed?.today || '');
                    const isToday = dayIso === feed?.today;
                    const isCollapsed = isPastDay && !expandedPastDays[dayIso];
                    const highInDay = dayItems.filter((x) => x.importance === 'high').length;
                    const colSpan = activeTab === 'macro' ? 7 : 5;
                    return (
                      <React.Fragment key={dayIso}>
                        {!selectedDay ? (
                          <tr
                            className={`rwb-cal2-dgrp${isPastDay ? ' is-collapsible' : ''}${isToday ? ' is-today' : ''}`}
                            onClick={
                              isPastDay
                                ? () =>
                                    setExpandedPastDays((prev) => ({
                                      ...prev,
                                      [dayIso]: !prev[dayIso],
                                    }))
                                : undefined
                            }
                          >
                            <td colSpan={colSpan}>
                              <div className="rwb-cal2-dgrp-inner">
                                <span className="rwb-cal2-dgrp-left">
                                  <span>
                                    {dayIso}
                                    {meta?.weekday ? ` · ${meta.weekday}` : ''}
                                    {isToday ? ' · 今日' : ''}
                                  </span>
                                  {isPastDay ? <span className="rwb-cal2-past-tag">已过</span> : null}
                                  {meta?.holiday_badge ? (
                                    <span className="rwb-cal2-hol-tag">{meta.holiday_badge}</span>
                                  ) : null}
                                </span>
                                <span className="rwb-cal2-dgrp-right">
                                  <span>
                                    {dayItems.length} 项{highInDay > 0 ? ` · 重磅 ${highInDay}` : ''}
                                  </span>
                                  {isPastDay ? (
                                    <span className="rwb-cal2-dgrp-act">{isCollapsed ? '展开' : '收起'}</span>
                                  ) : null}
                                </span>
                              </div>
                            </td>
                          </tr>
                        ) : null}

                        {!isCollapsed
                          ? dayItems.map((item) => {
                              const isSelected = selectedItemId === item.id;
                              const saved = isBookmarked(item);
                              const dir = item.surprise_direction || 'pending';
                              const actTone =
                                dir === 'up'
                                  ? 'is-up'
                                  : dir === 'down'
                                    ? 'is-down'
                                    : item.actual
                                      ? 'is-flat'
                                      : 'is-pending';
                              if (activeTab === 'macro') {
                                return (
                                  <tr
                                    key={item.id}
                                    className={`rwb-cal2-row${isSelected ? ' is-selected' : ''}`}
                                    onClick={() => {
                                      setSelectedItemId(isSelected ? null : item.id);
                                      setConfirmDeleteId(null);
                                      if (!isSelected && !railOpen) setRailOpen(true);
                                    }}
                                  >
                                    <td className="rwb-cal2-time">{item.time_label}</td>
                                    <td className="rwb-cal2-kind">{item.region_label}</td>
                                    <td className="rwb-cal2-title-cell">
                                      <div className="rwb-cal2-title" data-tooltip={item.title}>
                                        {item.title}
                                      </div>
                                    </td>
                                    <td className="is-num is-muted">{item.previous || '—'}</td>
                                    <td className="is-num is-muted">{item.forecast || '—'}</td>
                                    <td className={`is-num rwb-cal2-act ${actTone}`}>
                                      {item.actual || item.imminent_label || '—'}
                                    </td>
                                    <td className="rwb-cal2-bm-cell">
                                      <button
                                        type="button"
                                        className={`rwb-cal2-bm-btn${saved ? ' is-saved' : ''}`}
                                        aria-label={saved ? '取消收藏' : '加入收藏'}
                                        data-tooltip={saved ? '取消收藏' : '加入自选收藏'}
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          void toggleBookmark(item);
                                        }}
                                      >
                                        <ShellIcon name={saved ? 'bookmarkFilled' : 'bookmark'} />
                                      </button>
                                    </td>
                                  </tr>
                                );
                              }

                              const normCat = item.category === 'exchange' ? 'holidays' : item.category;
                              return (
                                <tr
                                  key={item.id}
                                  className={`rwb-cal2-row${isSelected ? ' is-selected' : ''}`}
                                  onClick={() => {
                                    setSelectedItemId(isSelected ? null : item.id);
                                    setConfirmDeleteId(null);
                                    if (!isSelected && !railOpen) setRailOpen(true);
                                  }}
                                >
                                  <td className="rwb-cal2-time">{item.time_label}</td>
                                  <td className="rwb-cal2-kind">{item.kind_badge || item.category_label}</td>
                                  <td className="rwb-cal2-title-cell">
                                    <div className="rwb-cal2-title" data-tooltip={item.title}>
                                      {item.title}
                                    </div>
                                    <div className="rwb-cal2-subline">
                                      <span>{item.region_label}</span>
                                      {item.is_watchlist ? <span className="is-wl">自选</span> : null}
                                      {item.importance === 'high' && normCat !== 'holidays' ? (
                                        <span className="is-imp">重磅</span>
                                      ) : null}
                                      {item.is_custom ? <span className="is-wl">自建</span> : null}
                                    </div>
                                  </td>
                                  <td className="rwb-cal2-metric-cell">{renderMetricCell(item)}</td>
                                  <td className="rwb-cal2-bm-cell">
                                    <button
                                      type="button"
                                      className={`rwb-cal2-bm-btn${saved ? ' is-saved' : ''}`}
                                      aria-label={saved ? '取消收藏' : '加入收藏'}
                                      data-tooltip={saved ? '取消收藏' : '加入自选收藏'}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        void toggleBookmark(item);
                                      }}
                                    >
                                      <ShellIcon name={saved ? 'bookmarkFilled' : 'bookmark'} />
                                    </button>
                                  </td>
                                </tr>
                              );
                            })
                          : null}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Edge Divider Collapse/Expand Handle (UI_STANDARDS §4.1.5 — zero top-bar button) */}
        <div className="rwb-cal2-divider">
          <button
            type="button"
            className="rwb-cal2-rail-handle"
            aria-label={railOpen ? '收起右侧栏' : '展开右侧栏'}
            data-tooltip={railOpen ? '收起右侧栏' : '展开右侧栏'}
            onClick={() => setRailOpen((v) => !v)}
          >
            <ShellIcon name={railOpen ? 'chevronRight' : 'chevronLeft'} />
          </button>
        </div>

        {/* Flat Borderless Right Rail: ONLY Countdown by default; swaps to Event Detail on click */}
        <aside className="rwb-cal2-rail" aria-label="重磅倒计时与事件详情">
          {!selectedItem ? (
            <div className="rwb-cal2-upcoming">
              <div className="rwb-cal2-rail-head">
                <h2>重磅倒计时</h2>
                <span>未来 60 天</span>
              </div>
              {loading && !feed ? (
                <div className="rwb-inline-skel-rows" aria-hidden="true">
                  <span className="rwb-skel-bar is-col-lg is-w1" />
                  <span className="rwb-skel-bar is-col-lg is-w2" />
                  <span className="rwb-skel-bar is-col-lg is-w3" />
                </div>
              ) : feed?.upcoming_highlights?.length ? (
                <div className="rwb-cal2-cd-list">
                  {feed.upcoming_highlights.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className="rwb-cal2-cd-item"
                      onClick={() => jumpToCountdownItem(item)}
                    >
                      <div className="rwb-cal2-cd-info">
                        <div className="rwb-cal2-cd-name" data-tooltip={item.title}>
                          {item.title}
                        </div>
                        <div className="rwb-cal2-cd-meta">
                          {item.date.slice(5)} · {item.region_label}
                        </div>
                      </div>
                      <span className="rwb-cal2-cd-days">
                        {item.days_until === 0 ? '今日' : `${item.days_until}天后`}
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <StateView variant="empty" title="暂无未来 60 天重磅日程" />
              )}
            </div>
          ) : (
            <article className="rwb-cal2-detail" key={selectedItem.id}>
              <button
                type="button"
                className="rwb-cal2-back-btn"
                onClick={() => {
                  setSelectedItemId(null);
                  setConfirmDeleteId(null);
                }}
              >
                <ShellIcon name="chevronLeft" />
                <span>返回倒计时</span>
              </button>
              <h2 className="rwb-cal2-detail-title">{selectedItem.title}</h2>
              {selectedItem.original_title ? (
                <p className="rwb-cal2-detail-orig">{selectedItem.original_title}</p>
              ) : null}
              <div className="rwb-cal2-detail-meta">
                <span>
                  {selectedItem.date}
                  {selectedItem.end_date ? ` 至 ${selectedItem.end_date}` : ''} {selectedItem.time_label}
                </span>
                <span>· {selectedItem.region_label}</span>
                <span>· {selectedItem.sub_category || selectedItem.category_label}</span>
              </div>

              {selectedItem.previous || selectedItem.forecast || selectedItem.actual ? (
                <dl className="rwb-cal2-detail-kv">
                  <div>
                    <dt>前值</dt>
                    <dd className="is-muted">{selectedItem.previous || '—'}</dd>
                  </div>
                  <div>
                    <dt>预期</dt>
                    <dd className="is-muted">{selectedItem.forecast || '—'}</dd>
                  </div>
                  <div>
                    <dt>公布</dt>
                    <dd
                      className={
                        selectedItem.surprise_direction === 'up'
                          ? 'is-up'
                          : selectedItem.surprise_direction === 'down'
                            ? 'is-down'
                            : ''
                      }
                    >
                      {selectedItem.actual || selectedItem.imminent_label || '待公布'}
                    </dd>
                  </div>
                </dl>
              ) : null}

              {selectedItem.summary ? <p className="rwb-cal2-detail-note">{selectedItem.summary}</p> : null}
              <div className="rwb-cal2-detail-source">来源：{selectedItem.source}</div>

              <div className="rwb-cal2-detail-actions">
                <Button variant="primary" size="sm" onClick={() => triggerCalendarHarness(selectedItem)}>
                  Harness 预演
                </Button>
                <a className="rwb-cal2-detail-link" href="#/simulation/events">
                  历史回测 ↗
                </a>
                {selectedItem.stock_code ? (
                  <a
                    className="rwb-cal2-detail-link"
                    href={`#/assets?asset=${encodeURIComponent(selectedItem.stock_code)}`}
                  >
                    {selectedItem.stock_code} F9 ↗
                  </a>
                ) : null}
                {(() => {
                  const href = sanitizeHref(selectedItem.source_url || undefined);
                  return href ? (
                    <a href={href} target="_blank" rel="noopener noreferrer" className="rwb-cal2-detail-link">
                      原站 ↗
                    </a>
                  ) : null;
                })()}
              </div>

              {selectedItem.is_custom ? (
                <div className="rwb-cal2-custom-delete">
                  {confirmDeleteId === selectedItem.id ? (
                    <>
                      <Button
                        variant="danger"
                        size="sm"
                        onClick={() => void handleDeleteCustomEvent(selectedItem)}
                      >
                        确认删除
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => setConfirmDeleteId(null)}>
                        取消
                      </Button>
                    </>
                  ) : (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rwb-cal2-del-trigger"
                      onClick={() => setConfirmDeleteId(selectedItem.id)}
                    >
                      <ShellIcon name="trash" />
                      <span>删除此自建日程</span>
                    </Button>
                  )}
                </div>
              ) : null}
            </article>
          )}
        </aside>
      </div>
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
