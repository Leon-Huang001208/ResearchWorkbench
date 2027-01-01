import React, { lazy, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  Badge,
  Button,
  Field,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { EventLabSection } from './EventLabSection';
import { ShellIcon } from './icons';
import { ThesisSandboxPanel } from './ThesisSandboxPanel';
import {
  DomainExtensionMount,
  DomainLazyPane,
  DomainModuleShell,
  domainFetchJson,
} from './vibe/DomainModuleShell';
import './styles/phase3-simulation.css';
import { DataTable, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  EtfPaperResultModel,
  FrameworkBotModel,
  FrameworkCatalogCard,
  SimulationWorkspaceProps,
  StrategyValidationRuleSummary,
  WorkspaceNoticeTone,
} from './workspace-types';

const LazyPortfolioDecisionCenter = lazy(() => import('./rsi600/PortfolioDecisionCenter'));

export type SimulationWorkspaceComponentProps = SimulationWorkspaceProps & {
  onBindFrameworkIframe?: (
    el: HTMLIFrameElement | null,
    slug: string,
    revision: string,
  ) => void;
  renderShadowAccount?: () => ReactNode;
};

const STRATEGY_RULE_OPTIONS: ReadonlyArray<{ id: string; label: string }> = [
  { id: 'volume_stall', label: '放量滞涨' },
  { id: 'sma5_close', label: '跌破 5 日线' },
  { id: 'sma10_close', label: '跌破 10 日线' },
  { id: 'sma20_close', label: '跌破 20 日线' },
];

const STRATEGY_NUMERIC_FIELDS: ReadonlyArray<{
  id: 'volume_ratio' | 'near_high_pct' | 'ma_previous_gap_pct' | 'ma_close_gap_pct' | 'sell_cost_bps';
  label: string;
  min: number;
  max: number;
  step: number;
}> = [
  { id: 'volume_ratio', label: '放量倍数', min: 1, max: 5, step: 0.01 },
  { id: 'near_high_pct', label: '距前高上限（%）', min: 0.1, max: 20, step: 0.1 },
  { id: 'ma_previous_gap_pct', label: '对照前日距均线上限（%）', min: 0.1, max: 20, step: 0.1 },
  { id: 'ma_close_gap_pct', label: '对照当日距均线上限（%）', min: 0.1, max: 20, step: 0.1 },
  { id: 'sell_cost_bps', label: '每次卖出摩擦（基点）', min: 0, max: 100, step: 1 },
];

const STRATEGY_HORIZONS = [1, 5, 10] as const;
const STRATEGY_HIGH_WINDOWS = [20, 60] as const;
const STRATEGY_PAGE_SIZE = 50;

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function metricToneClass(tone?: 'default' | 'up' | 'down' | 'warn'): string | undefined {
  if (!tone || tone === 'default') return undefined;
  return `sim-tone-${tone}`;
}

function sanitizeIframeSrc(url?: string | null): string | undefined {
  const safe = sanitizeHref(url);
  if (!safe || /^mailto:/i.test(safe) || safe.startsWith('#')) return undefined;
  if (!/^(\/(?!\/)|https?:\/\/)/i.test(safe)) return undefined;
  return safe;
}

const FRAMEWORK_DOMAIN_LABELS: Record<string, string> = {
  COMMODITY: '大宗商品',
  LIQUIDITY: '流动性',
  INDUSTRY: '产业研究',
  MACRO: '宏观',
  STRATEGY: '策略',
};

function formatDomainLabel(domain: string): string {
  const key = domain.trim().toUpperCase();
  return FRAMEWORK_DOMAIN_LABELS[key] || domain;
}

function FrameworkHubView({
  title,
  subtitle,
  items,
}: {
  title: string;
  subtitle?: string;
  items: FrameworkCatalogCard[];
}) {
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedDomain, setSelectedDomain] = useState<string>('ALL');

  const domains = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of items) {
      const domain = (item.domain || '').trim();
      if (!domain) continue;
      counts.set(domain, (counts.get(domain) || 0) + 1);
    }
    return Array.from(counts.entries()).map(([id, count]) => ({
      id,
      label: formatDomainLabel(id),
      count,
    }));
  }, [items]);

  const activeDomain =
    selectedDomain === 'ALL' || domains.some((d) => d.id === selectedDomain)
      ? selectedDomain
      : 'ALL';
  const normalizedQuery = searchQuery.trim().toLocaleLowerCase();

  const filteredItems = useMemo(
    () =>
      items.filter((item) => {
        if (activeDomain !== 'ALL' && (item.domain || '').trim() !== activeDomain) {
          return false;
        }
        if (!normalizedQuery) return true;
        const haystack = [
          item.name,
          item.question,
          item.domain,
          formatDomainLabel(item.domain || ''),
          item.symbol,
          item.slug,
          ...(item.chain || []),
        ]
          .join(' ')
          .toLocaleLowerCase();
        return haystack.includes(normalizedQuery);
      }),
    [items, activeDomain, normalizedQuery],
  );

  const hasFilter = Boolean(normalizedQuery) || activeDomain !== 'ALL';
  const clearFilters = () => {
    setSearchQuery('');
    setSelectedDomain('ALL');
  };

  return (
    <section className="framework-hub" data-frameworks-hub="">
      <div className="rwb-sticky-page-head">
        <header className="framework-hub-header">
          <div>
            <span className="eyebrow">RESEARCH SYSTEMS</span>
            <h1>{title || '研究框架'}</h1>
            <p>
              {subtitle ||
                '把核心问题、因果链、支持与反证、数据缺口组织成可重复验证的研究工作区。'}
            </p>
          </div>
          <div className="framework-hub-count">
            <strong className="mono">{String(filteredItems.length).padStart(2, '0')}</strong>
            <span>{hasFilter ? `匹配 / 共 ${items.length}` : '已注册框架'}</span>
          </div>
        </header>
      </div>
      <ThesisSandboxPanel />
      <div className="framework-hub-toolbar" data-framework-hub-filters="">
        <label className="rwb-search-box framework-search-box">
          <ShellIcon name="search" />
          <input
            type="search"
            name="framework_q"
            maxLength={120}
            aria-label="搜索研究框架"
            placeholder="搜索框架名称、核心问题、领域或传导链…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.currentTarget.value)}
          />
          {searchQuery ? (
            <button
              type="button"
              className="rwb-search-clear"
              aria-label="清空研究框架搜索"
              data-framework-search-clear=""
              onClick={() => setSearchQuery('')}
            >
              <ShellIcon name="close" />
            </button>
          ) : null}
        </label>
        {domains.length > 0 ? (
          <div className="framework-filter-pills" role="group" aria-label="研究框架领域筛选">
            <button
              type="button"
              className={`framework-filter-pill${activeDomain === 'ALL' ? ' is-active' : ''}`}
              aria-pressed={activeDomain === 'ALL'}
              data-framework-domain="ALL"
              onClick={() => setSelectedDomain('ALL')}
            >
              <span>全部</span>
              <span className="framework-filter-count">{items.length}</span>
            </button>
            {domains.map((dom) => {
              const active = activeDomain === dom.id;
              return (
                <button
                  key={dom.id}
                  type="button"
                  className={`framework-filter-pill${active ? ' is-active' : ''}`}
                  aria-pressed={active}
                  data-framework-domain={dom.id}
                  onClick={() => setSelectedDomain(active ? 'ALL' : dom.id)}
                >
                  <span>{dom.label}</span>
                  <span className="framework-filter-count">{dom.count}</span>
                </button>
              );
            })}
          </div>
        ) : null}
      </div>
      {filteredItems.length > 0 ? (
        <div className="framework-card-grid">
          {filteredItems.map((item) => {
            const href =
              sanitizeHref(`#/frameworks/${encodeURIComponent(item.slug)}`) || '#/frameworks';
            return (
              <a
                key={item.slug}
                className="framework-card"
                href={href}
                data-framework-card={item.slug}
              >
                <div className="framework-card-top">
                  <span className="framework-symbol">{item.symbol}</span>
                  <Badge size="sm">{`V${item.version || '—'}`}</Badge>
                </div>
                <div className="framework-card-body">
                  <span className="eyebrow">{item.domain}</span>
                  <h2>{item.name}</h2>
                  <p>{item.question}</p>
                </div>
                <div className="framework-card-chain">
                  {item.chain.map((part) => (
                    <span key={`${item.slug}-${part}`}>{part}</span>
                  ))}
                </div>
                <footer>
                  <span>
                    状态 <strong>{item.status || '等待服务'}</strong>
                  </span>
                  <span>
                    覆盖{' '}
                    <strong className="mono">
                      {item.coverage == null ? '—' : `${item.coverage}%`}
                    </strong>
                  </span>
                  <span>
                    更新 <strong className="mono">{item.updatedAt || '—'}</strong>
                  </span>
                  <span className="framework-card-arrow" aria-hidden="true">
                    →
                  </span>
                </footer>
              </a>
            );
          })}
        </div>
      ) : (
        <StateView
          variant="empty"
          title={hasFilter ? '未找到匹配的研究框架' : '暂无已注册研究框架'}
          action={
            hasFilter ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                data-framework-clear-filters=""
                onClick={clearFilters}
              >
                清空筛选
              </Button>
            ) : undefined
          }
        >
          <p>
            {hasFilter
              ? '当前搜索关键词或领域筛选无匹配结果，可清空筛选条件查看全部框架。'
              : '服务端注册研究框架后将在此列出。'}
          </p>
        </StateView>
      )}
    </section>
  );
}

function FrameworkBotPanel({
  snapshotRevision,
  bot,
  onOpen,
  onClose,
  onDraftChange,
  onSubmit,
  onVerify,
}: {
  snapshotRevision: string;
  bot: FrameworkBotModel;
  onOpen?: () => void;
  onClose?: () => void;
  onDraftChange?: (value: string) => void;
  onSubmit?: (question: string) => void;
  onVerify?: () => void;
}) {
  const boundRevision = bot.revision || snapshotRevision;
  const stale =
    bot.errorCode === 'framework_snapshot_changed' ||
    Boolean(bot.sessionId && snapshotRevision && boundRevision !== snapshotRevision);
  const blocked = Boolean(bot.busy || stale || !bot.bridgeReady);
  const messages = bot.messages || [];

  if (!bot.open) {
    return (
      <button
        className="framework-bot-launch"
        type="button"
        data-framework-bot-open=""
        aria-label="问当前框架"
        disabled={!bot.bridgeReady}
        onClick={() => onOpen?.()}
      >
        <span aria-hidden="true">✦</span>
        <strong>问框架</strong>
        <small>基于当前快照解释</small>
      </button>
    );
  }

  return (
    <aside className="framework-bot" aria-label="框架对话" data-revision={boundRevision}>
      <header>
        <div>
          <span className="eyebrow">
            DSH · {bot.mode === 'verify' ? 'DEEP VERIFY' : 'EXPLAIN'}
          </span>
          <h2>{bot.mode === 'verify' ? '深度验证' : '问当前框架'}</h2>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          data-framework-bot-close=""
          aria-label="关闭框架对话"
          onClick={() => onClose?.()}
        >
          <ShellIcon name="close" />
        </Button>
      </header>
      <div className="framework-bot-context">
        <span>绑定快照</span>
        <strong className="mono">{boundRevision.slice(0, 8)}</strong>
        <small>
          {bot.mode === 'verify'
            ? '只读检索已启用；不会改写框架状态'
            : '无工具解释；不会自行补造数据'}
        </small>
      </div>
      <div className="framework-bot-thread" aria-live="polite">
        {messages.length > 0 ? (
          messages.map((item, idx) => (
            <article
              key={item.id || `bot-msg-${idx}`}
              className={`framework-bot-message ${item.role === 'user' ? 'user' : 'assistant'}`}
            >
              <span>
                {item.role === 'user' ? '你' : bot.mode === 'verify' ? '验证' : '框架'}
              </span>
              <p>{item.text}</p>
            </article>
          ))
        ) : (
          <div className="framework-bot-empty">
            <strong>可以从结论、反证或数据缺口开始。</strong>
            <p>例如：为什么当前状态仍然是“待核验”？</p>
          </div>
        )}
        {bot.busy ? (
          <div className="framework-bot-thinking" role="status">
            DSH 正在处理…
          </div>
        ) : null}
      </div>
      {stale ? (
        <div className="framework-bot-stale" role="alert">
          数据已更新。为避免证据漂移，请关闭后基于新快照重新开始。
        </div>
      ) : bot.error ? (
        <div className="framework-bot-error" role="alert">
          {bot.error}
        </div>
      ) : null}
      <form
        className="framework-bot-form"
        data-framework-bot-form=""
        onSubmit={(e) => {
          e.preventDefault();
          if (!blocked) onSubmit?.(bot.draft ?? '');
        }}
      >
        <label htmlFor="framework-bot-input">问题</label>
        <textarea
          id="framework-bot-input"
          name="question"
          rows={3}
          placeholder="围绕当前结论、图表或缺口提问…"
          value={bot.draft ?? ''}
          disabled={Boolean(bot.busy || stale)}
          onChange={(e) => onDraftChange?.(e.currentTarget.value)}
        />
        <div className="framework-bot-actions">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            data-framework-verify=""
            disabled={!bot.sessionId || blocked}
            onClick={() => onVerify?.()}
          >
            深度验证
          </Button>
          <Button type="submit" variant="primary" size="sm" disabled={blocked}>
            发送
          </Button>
        </div>
      </form>
    </aside>
  );
}

function FrameworkDetailView({
  frameworks,
  onRetry,
  onAnchor,
  onBindIframe,
  onBotOpen,
  onBotClose,
  onBotDraftChange,
  onBotSubmit,
  onBotVerify,
}: {
  frameworks: NonNullable<SimulationWorkspaceProps['frameworks']>;
  onRetry?: () => void;
  onAnchor?: (anchor: string) => void;
  onBindIframe?: SimulationWorkspaceComponentProps['onBindFrameworkIframe'];
  onBotOpen?: () => void;
  onBotClose?: () => void;
  onBotDraftChange?: (value: string) => void;
  onBotSubmit?: (question: string) => void;
  onBotVerify?: () => void;
}) {
  const slug = frameworks.slug || '';
  const matchedItem = frameworks.items.find((item) => item.slug === slug);
  const detail =
    frameworks.detail && frameworks.detail.slug === slug ? frameworks.detail : null;
  const anchor =
    frameworks.anchor && /^[a-z0-9-]+$/i.test(frameworks.anchor)
      ? frameworks.anchor
      : undefined;

  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const onBindRef = useRef(onBindIframe);
  onBindRef.current = onBindIframe;
  const onAnchorRef = useRef(onAnchor);
  onAnchorRef.current = onAnchor;
  const lastAnchoredRef = useRef<{ slug?: string; anchor?: string }>({});

  useEffect(() => {
    const el = iframeRef.current;
    if (!el || !detail?.native) return;
    onBindRef.current?.(el, detail.slug, detail.revision);
    return () => {
      onBindRef.current?.(null, detail.slug, detail.revision);
    };
  }, [detail?.slug, detail?.revision, detail?.native]);

  useEffect(() => {
    if (!anchor || !detail) {
      if (!detail) lastAnchoredRef.current = {};
      return;
    }
    if (
      detail.slug === lastAnchoredRef.current.slug &&
      anchor === lastAnchoredRef.current.anchor
    ) {
      return;
    }
    lastAnchoredRef.current = { slug: detail.slug, anchor };
    onAnchorRef.current?.(anchor);
    if (typeof document === 'undefined') return;
    const target = document.getElementById(`framework-${anchor}`);
    if (target && typeof target.scrollIntoView === 'function') {
      const reduced = Boolean(
        globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches,
      );
      target.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
    }
  }, [anchor, detail?.slug]);

  if (!matchedItem && !detail && frameworks.status !== 'loading') {
    return (
      <section className="framework-not-found">
        <div className="rwb-sticky-page-head">
          <nav className="embedded-toolbar" aria-label="框架导航">
            <a className="framework-back" href="#/frameworks">
              ← 研究框架
            </a>
            <span className="rwb-muted">研究框架不存在</span>
          </nav>
        </div>
        <StateView
          variant="empty"
          title="研究框架不存在"
          action={
            <a className="rwb-button" data-variant="secondary" href="#/frameworks">
              返回研究框架
            </a>
          }
        >
          <p>当前注册的研究框架未包含该标识。</p>
        </StateView>
      </section>
    );
  }

  if (frameworks.status === 'loading' && !detail) {
    return (
      <section className="framework-loading" role="status">
        <div className="rwb-sticky-page-head">
          <nav className="embedded-toolbar" aria-label="框架导航">
            <a className="framework-back" href="#/frameworks">
              ← 研究框架
            </a>
            <span className="rwb-muted">{matchedItem?.name || '读取框架'}</span>
          </nav>
        </div>
        <StateView variant="loading" layout="detail" title={`正在读取${matchedItem?.name || '框架详情'}…`} busy>
          <p>正在校验最新研究快照与交互协议。</p>
        </StateView>
      </section>
    );
  }

  if (frameworks.status === 'error' && !detail) {
    return (
      <section className="framework-not-found" role="alert">
        <div className="rwb-sticky-page-head">
          <nav className="embedded-toolbar" aria-label="框架导航">
            <a className="framework-back" href="#/frameworks">
              ← 研究框架
            </a>
            <span className="rwb-muted">{matchedItem?.name || '框架详情'}</span>
          </nav>
        </div>
        <StateView
          variant="error"
          title="框架数据暂时不可用"
          action={
            <div className="sim-actions-row">
              <Button type="button" variant="secondary" data-framework-retry="" onClick={onRetry}>
                重新读取
              </Button>
              <a className="rwb-button" data-variant="ghost" href="#/frameworks">
                返回研究框架
              </a>
            </div>
          }
        >
          <p>{frameworks.error || '请稍后刷新。'}</p>
        </StateView>
      </section>
    );
  }

  if (!detail) {
    return (
      <section className="framework-not-found" role="status">
        <div className="rwb-sticky-page-head">
          <nav className="embedded-toolbar" aria-label="框架导航">
            <a className="framework-back" href="#/frameworks">
              ← 研究框架
            </a>
            <span className="rwb-muted">{matchedItem?.name || '框架详情'}</span>
          </nav>
        </div>
        <StateView
          variant="empty"
          title="框架快照尚未生成"
          action={
            <a className="rwb-button" data-variant="secondary" href="#/frameworks">
              返回研究框架
            </a>
          }
        >
          <p>服务端完成首次采集后再显示数据，不使用浏览器样例冒充实时结果。</p>
        </StateView>
      </section>
    );
  }

  const safeEmbedUrl = sanitizeIframeSrc(detail.embedUrl);
  const safeOpenHref =
    sanitizeHref(`#/frameworks/${encodeURIComponent(detail.slug)}`) || '#/frameworks';

  return (
    <article
      className="framework-detail embedded-framework"
      data-framework={detail.slug}
      data-framework-revision={detail.revision}
    >
      {anchor ? (
        <span id={`framework-${anchor}`} className="sr-only" aria-hidden="true" />
      ) : null}

      <div className="rwb-sticky-page-head">
        <nav className="embedded-toolbar" aria-label="框架导航">
          <a className="framework-back" href="#/frameworks">
            ← 研究框架
          </a>
          <span className="rwb-muted">
            {detail.native
              ? `原生数据快照 · ${detail.asOf || '尚无观测'} · ${detail.revision.slice(0, 8)}`
              : `静态导入 · ${detail.importedAt || '2026-10-14'}`}
          </span>
          {detail.native ? (
            <RefreshButton
              size="sm"
              label="刷新快照"
              data-framework-retry=""
              onClick={onRetry}
            />
          ) : null}
          <a
            className="embedded-open-link"
            href={safeOpenHref}
            target="_blank"
            rel="noreferrer"
            aria-label={`在新标签页打开${detail.name}`}
          >
            ↗ 打开
          </a>
        </nav>
      </div>

      {frameworks.status === 'error' && frameworks.error ? (
        <StatusBanner tone="warning" title="刷新失败，保留上次快照">
          {frameworks.error}
        </StatusBanner>
      ) : null}

      <div className="embedded-native-layout">
        <div className="embedded-iframe-wrap" key={detail.slug}>
          {safeEmbedUrl ? (
            <iframe
              ref={iframeRef}
              key={detail.slug}
              data-native-framework={detail.native ? '' : undefined}
              data-slug={detail.slug}
              data-revision={detail.revision}
              src={safeEmbedUrl}
              title={detail.name}
              loading="eager"
              allow="fullscreen"
              onLoad={() => {
                const theme = document.documentElement.dataset.theme || 'light';
                iframeRef.current?.contentWindow?.postMessage(
                  { type: 'rwb:theme', theme },
                  window.location.origin,
                );
              }}
            />
          ) : (
            <StateView variant="error" title="框架嵌入地址无效">
              <p>该框架的嵌入地址未通过安全校验。</p>
            </StateView>
          )}
        </div>
        {detail.native && frameworks.bot ? (
          <div className="framework-bot-slot" data-framework-bot-slot="">
            <FrameworkBotPanel
              snapshotRevision={detail.revision}
              bot={frameworks.bot}
              onOpen={onBotOpen}
              onClose={onBotClose}
              onDraftChange={onBotDraftChange}
              onSubmit={onBotSubmit}
              onVerify={onBotVerify}
            />
          </div>
        ) : null}
      </div>
    </article>
  );
}

function EtfPaperView({
  title,
  subtitle,
  busy,
  etfPaper,
  onReplaySubmit,
  onSelectRun,
}: {
  title: string;
  subtitle?: string;
  busy: boolean;
  etfPaper: NonNullable<SimulationWorkspaceProps['etfPaper']>;
  onReplaySubmit?: (file: File | null) => void;
  onSelectRun?: (runId: string) => void;
}) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const result: EtfPaperResultModel | null | undefined = etfPaper.result;

  const positionColumns: DataTableColumn[] = [
    { key: 'symbol', label: '证券' },
    { key: 'shares', label: '持有份额', align: 'right' },
    { key: 'targetWeight', label: '目标权重', align: 'right' },
    { key: 'reason', label: '约束与原因' },
  ];
  const positionRows: DataTableRow[] = (result?.positions || []).map((pos, idx) => ({
    id: `${pos.symbol}-${idx}`,
    cells: {
      symbol: pos.symbol,
      shares: String(pos.shares),
      targetWeight: pos.targetWeight,
      reason: pos.reason,
    },
  }));

  const orderColumns: DataTableColumn[] = [
    { key: 'symbol', label: '证券' },
    { key: 'side', label: '方向' },
    { key: 'quantity', label: '计划份额', align: 'right' },
    { key: 'remaining', label: '未成交份额', align: 'right' },
    { key: 'status', label: '状态' },
    { key: 'reason', label: '原因' },
  ];
  const orderRows: DataTableRow[] = (result?.orders || []).map((order, idx) => ({
    id: `${order.symbol}-${order.side}-${idx}`,
    cells: {
      symbol: order.symbol,
      side: order.side === 'buy' ? '买入' : '卖出',
      quantity: String(order.quantity),
      remaining: String(order.remaining),
      status: order.status,
      reason: order.reason,
    },
  }));

  return (
    <section className="etf-paper-workspace" data-etf-workspace="">
      <div className="rwb-sticky-page-head">
        <header className="sim-page-header">
          <div>
            <span className="eyebrow">ETF PAPER RESEARCH</span>
            <h1>{title || 'ETF 策略模拟'}</h1>
            <p className="rwb-muted">
              {subtitle || '固定 63 交易日正动量、周频调仓、最多 3 个标的。规则待研究验证。'}
            </p>
          </div>
        </header>
      </div>

      <StatusBanner tone="warning" title="真实链路：BLOCKED">
        <p>当前只接受工程验证输入，上传资料不会授予真实数据或计算能力准入。</p>
        {etfPaper.readinessGaps.length > 0 ? (
          <ul className="sim-gap-list">
            {etfPaper.readinessGaps.map((gap, idx) => (
              <li key={`etf-gap-${idx}`}>{gap}</li>
            ))}
          </ul>
        ) : null}
      </StatusBanner>

      <section className="sim-ops-section">
        <div className="sim-ops-section-head">
          <h2>运行工程验证回放</h2>
        </div>
        <form
          data-etf-replay=""
          className="sim-etf-form"
          onSubmit={(e) => {
            e.preventDefault();
            onReplaySubmit?.(selectedFile);
          }}
        >
          <Field
            label="工程模拟输入 JSON"
            description="须明确资产历史资格、交易日历、二级市场原价、总回报、公司行动、来源与可知时间，以及风险上限、费用、基准与成交假设。文件上限 8 MiB，参数由输入明确提供。"
            required
          >
            {(attrs) => (
              <input
                {...attrs}
                name="snapshot"
                type="file"
                accept=".json,application/json"
                required
                disabled={busy}
                onChange={(e) => setSelectedFile(e.currentTarget.files?.[0] ?? null)}
              />
            )}
          </Field>
          <div className="sim-actions-row">
            <Button type="submit" variant="primary" disabled={busy}>
              {busy ? '正在计算…' : '运行并保存工程模拟'}
            </Button>
          </div>
        </form>

        {etfPaper.runs.length > 0 ? (
          <div className="sim-etf-run-select">
            <Field label="已保存的模拟">
              {(attrs) => (
                <Select
                  {...attrs}
                  data-etf-run=""
                  value={etfPaper.selectedRunId ?? ''}
                  disabled={busy}
                  onChange={(e) => {
                    if (e.currentTarget.value) onSelectRun?.(e.currentTarget.value);
                  }}
                >
                  <option value="">选择运行</option>
                  {etfPaper.runs.map((run) => (
                    <option key={run.id} value={run.id}>
                      {run.label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          </div>
        ) : null}
      </section>

      {result ? (
        <section className="sim-ops-section desk-result">
          <div className="sim-ops-section-head">
            <h2>{`模拟结果 · ${result.version}`}</h2>
            <p className="rwb-muted">{`数据来源：${result.dataSource} · 截止：${result.dataCutoff} · 工程输入`}</p>
          </div>
          <div className="sim-result-stack">
            {result.ledgerGapDay ? (
              <StatusBanner tone="warning">
                账本区间不完整：{result.ledgerGapDay} 公司行动资料尚不可知。持仓与现金保留在上一个已确认交易日，收益未能确认。
              </StatusBanner>
            ) : null}
            {result.missing?.length ? (
              <StatusBanner tone="warning">
                数据缺口：{result.missing.join('、')}
              </StatusBanner>
            ) : null}

            <dl className="sim-metrics-grid">
              {result.metrics.map((m) => (
                <div key={m.label} className="sim-metric-card">
                  <dt>{m.label}</dt>
                  <dd className={metricToneClass(m.tone)}>{m.value}</dd>
                  {m.meta ? <small className="rwb-muted">{m.meta}</small> : null}
                </div>
              ))}
            </dl>

            <div className="sim-subsection">
              <h3>当前与目标仓位</h3>
              <DataTable
                columns={positionColumns}
                rows={positionRows}
                ariaLabel="当前与目标仓位"
                emptyTitle="尚无目标仓位"
                emptyText="当前输入未生成有效目标组合。"
              />
            </div>

            <div className="sim-subsection">
              <h3>模拟委托与成交</h3>
              <DataTable
                columns={orderColumns}
                rows={orderRows}
                ariaLabel="模拟委托与成交"
                emptyTitle="暂无模拟委托"
                emptyText="本次调仓未生成委托记录。"
              />
              <p className="rwb-muted">
                模拟成交 {result.fillsCount} 笔；委托不等于成交。无法成交的剩余持仓与风险继续保留。
              </p>
            </div>

            {result.reconciliationJson ? (
              <details className="sim-disclosure">
                <summary>
                  <ShellIcon name="chevronDown" className="sim-disclosure-chevron" />
                  <span>信号、裁决、成交与资金对账</span>
                </summary>
                <pre className="rwb-md-pre">{result.reconciliationJson}</pre>
              </details>
            ) : null}

            {result.limitations.length > 0 ? (
              <div className="sim-subsection">
                <h3>复盘范围</h3>
                <ul className="sim-limitations-list">
                  {result.limitations.map((item, idx) => (
                    <li key={`etf-lim-${idx}`}>{item}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            {result.mechanicalShadowReturn ? (
              <p className="rwb-muted">
                机械影子费用后收益：{result.mechanicalShadowReturn}；人工结果单独保存。
              </p>
            ) : null}
          </div>
        </section>
      ) : (
        <StateView variant="empty" title="尚无模拟结果">
          <p>输入校验、计算和账本保存完成后显示结果。页面打开不会联网取数或执行策略。</p>
        </StateView>
      )}
    </section>
  );
}

function StrategyValidationView({
  title,
  subtitle,
  loading,
  busy,
  strategies,
  onSelectFile,
  onImport,
  onDraftChange,
  onRun,
  onReload,
  onSelectRun,
  onSelectRule,
  onEventsPage,
}: {
  title: string;
  subtitle?: string;
  loading: boolean;
  busy: boolean;
  strategies: NonNullable<SimulationWorkspaceProps['strategies']>;
  onSelectFile?: (file: File | null) => void;
  onImport?: () => void;
  onDraftChange?: (patch: Record<string, unknown>) => void;
  onRun?: () => void;
  onReload?: () => void;
  onSelectRun?: (runId: string) => void;
  onSelectRule?: (ruleId: string) => void;
  onEventsPage?: (offset: number) => void;
}) {
  const disabled = Boolean(busy || loading);
  const draft = strategies.draft;
  const selectedDataset = strategies.datasets.find((d) => d.id === draft.dataset_id);
  const detail = strategies.detail;
  const eventsPage = strategies.events;

  const historyColumns: DataTableColumn[] = [
    { key: 'datasetName', label: '数据集' },
    { key: 'horizon', label: '期限' },
    { key: 'createdAt', label: '运行时间' },
    { key: 'action', label: '结果' },
  ];
  const historyRows: DataTableRow[] = strategies.runs.map((run) => ({
    id: run.id,
    cells: {
      datasetName: run.datasetName,
      horizon: `${run.horizon} 日`,
      createdAt: run.createdAt,
      action: (
        <Button
          type="button"
          variant="secondary"
          size="sm"
          data-strategy-run={run.id}
          disabled={disabled}
          aria-current={detail?.id === run.id ? 'true' : undefined}
          onClick={() => onSelectRun?.(run.id)}
        >
          查看结果
        </Button>
      ),
    },
  }));

  const summaryColumns: DataTableColumn[] = [
    { key: 'rule', label: '策略' },
    { key: 'signalCount', label: '触发数', align: 'right' },
    { key: 'downsideRate', label: '后续下跌率' },
    { key: 'saleRate', label: '次日卖出胜率' },
    { key: 'saleMeanPts', label: '卖出减持有（百分点）', align: 'right' },
    { key: 'matchedCount', label: '配对数', align: 'right' },
    { key: 'triggerMean', label: '配对触发均值', align: 'right' },
    { key: 'controlMean', label: '相似对照均值', align: 'right' },
    { key: 'matchedDiffPts', label: '触发减对照（百分点）', align: 'right' },
  ];
  const summaryRows: DataTableRow[] = (detail?.rules || []).map(
    (row: StrategyValidationRuleSummary) => ({
      id: row.id,
      cells: {
        rule: row.label,
        signalCount: row.signalCount,
        downsideRate: (
          <div>
            <span>{row.downsideRate}</span>
            {row.downsideCi95 ? <div className="rwb-muted">{row.downsideCi95}</div> : null}
          </div>
        ),
        saleRate: (
          <div>
            <span>{row.saleRate}</span>
            {row.saleCi95 ? <div className="rwb-muted">{row.saleCi95}</div> : null}
          </div>
        ),
        saleMeanPts: (
          <div>
            <span>{row.saleMeanPts}</span>
            {row.saleCiEffect ? <div className="rwb-muted">{row.saleCiEffect}</div> : null}
          </div>
        ),
        matchedCount: row.matchedCount,
        triggerMean: row.triggerMean,
        controlMean: row.controlMean,
        matchedDiffPts: (
          <div>
            <span>{row.matchedDiffPts}</span>
            {row.matchedCi95 ? <div className="rwb-muted">{row.matchedCi95}</div> : null}
          </div>
        ),
      },
    }),
  );

  const eventColumns: DataTableColumn[] = [
    { key: 'date', label: '信号日期' },
    { key: 'ticker', label: '股票' },
    { key: 'holdReturn', label: '继续持有收益', align: 'right' },
    { key: 'sellAdvantage', label: '卖出减持有（百分点）', align: 'right' },
    { key: 'openExecutable', label: '次日开盘成交' },
    { key: 'controlTicker', label: '相似对照股票' },
    { key: 'controlReturn', label: '对照持有收益', align: 'right' },
  ];
  const eventRows: DataTableRow[] = (eventsPage?.items || []).map((row, idx) => ({
    id: `${row.date}-${row.ticker}-${idx}`,
    cells: {
      date: row.date,
      ticker: row.ticker,
      holdReturn: row.holdReturn,
      sellAdvantage: row.sellAdvantage,
      openExecutable: row.openExecutable,
      controlTicker: row.controlTicker,
      controlReturn: row.controlReturn,
    },
  }));

  return (
    <section
      className="strategy-validation"
      data-strategy-validation=""
      aria-busy={Boolean(disabled || strategies.detailLoading || strategies.eventsLoading)}
    >
      <div className="rwb-sticky-page-head">
        <header className="sim-page-header">
          <div>
            <span className="eyebrow">STRATEGY VALIDATION</span>
            <h1>{title || '策略验证'}</h1>
            <p className="rwb-muted">
              {subtitle || '用冻结行情研究卖出规则及相似对照。研究结果仅用于历史分析。'}
            </p>
          </div>
          <RefreshButton
            size="sm"
            id="strategy-refresh"
            label="刷新历史"
            data-strategy-action="reload"
            disabled={disabled}
            onClick={() => onReload?.()}
          />
        </header>
      </div>

      <section className="sim-ops-section">
        <div className="sim-ops-section-head">
          <h2>冻结行情</h2>
        </div>
        <form
          data-strategy-import=""
          className="sim-inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            onImport?.();
          }}
        >
          <Field label="行情 ZIP" required={!strategies.selectedFileName}>
            {(attrs) => (
              <input
                {...attrs}
                id="strategy-archive"
                name="archive"
                type="file"
                accept=".zip,application/zip"
                required={!strategies.selectedFileName}
                disabled={disabled}
                onChange={(e) => onSelectFile?.(e.currentTarget.files?.[0] ?? null)}
              />
            )}
          </Field>
          <Button type="submit" variant="secondary" disabled={disabled}>
            导入冻结行情
          </Button>
        </form>
        {strategies.selectedFileName ? (
          <p className="rwb-muted">选定 {strategies.selectedFileName}</p>
        ) : null}
      </section>

      <section className="sim-ops-section">
        <div className="sim-ops-section-head">
          <h2>配置验证</h2>
        </div>
        <form
          data-strategy-config=""
          className="sim-strategy-form"
          onSubmit={(e) => {
            e.preventDefault();
            onRun?.();
          }}
        >
          <fieldset className="sim-fieldset" disabled={disabled}>
            <legend>数据集和规则</legend>
            <div className="sim-form-grid">
              <Field label="数据集" id="strategy-dataset" required>
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="dataset_id"
                    required
                    value={draft.dataset_id}
                    onChange={(e) =>
                      onDraftChange?.({ dataset_id: e.currentTarget.value })
                    }
                  >
                    <option value="">请选择已导入行情</option>
                    {strategies.datasets.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="观察期限" id="strategy-horizon">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="horizon"
                    value={String(draft.horizon)}
                    onChange={(e) =>
                      onDraftChange?.({ horizon: Number(e.currentTarget.value) })
                    }
                  >
                    {STRATEGY_HORIZONS.map((h) => (
                      <option key={h} value={String(h)}>
                        {`第 ${h} 个交易日`}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            </div>
            {selectedDataset?.sha256 ? (
              <p className="rwb-muted">
                冻结档案 SHA-256 <code className="mono">{selectedDataset.sha256}</code>
              </p>
            ) : null}
            <div className="sim-checks-row">
              {STRATEGY_RULE_OPTIONS.map((rule) => {
                const checked = draft.rules.includes(rule.id);
                return (
                  <label key={rule.id} className="sim-check-chip">
                    <input
                      type="checkbox"
                      id={`strategy-rule-${rule.id}`}
                      name="rules"
                      value={rule.id}
                      checked={checked}
                      onChange={(e) => {
                        const isChecked = e.currentTarget.checked;
                        const nextRules = isChecked
                          ? [...new Set([...draft.rules, rule.id])]
                          : draft.rules.filter((r) => r !== rule.id);
                        onDraftChange?.({ rules: nextRules });
                      }}
                    />
                    <span>{rule.label}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>

          <fieldset className="sim-fieldset" disabled={disabled}>
            <legend>研究参数</legend>
            <div className="sim-form-grid">
              <Field label="前高观察期" id="strategy-high-window">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="high_window"
                    value={String(draft.high_window)}
                    onChange={(e) =>
                      onDraftChange?.({ high_window: Number(e.currentTarget.value) })
                    }
                  >
                    {STRATEGY_HIGH_WINDOWS.map((w) => (
                      <option key={w} value={String(w)}>
                        {`${w} 个交易日`}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              {STRATEGY_NUMERIC_FIELDS.map((field) => (
                <Field key={field.id} label={field.label} id={`strategy-${field.id}`} required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name={field.id}
                      type="number"
                      min={field.min}
                      max={field.max}
                      step={field.step}
                      required
                      value={String(draft[field.id] ?? '')}
                      onChange={(e) => {
                        const raw = e.currentTarget.value;
                        onDraftChange?.({
                          [field.id]: raw === '' ? '' : Number(raw),
                        });
                      }}
                    />
                  )}
                </Field>
              ))}
            </div>
          </fieldset>

          <div className="sim-actions-row">
            <Button type="submit" variant="primary" disabled={disabled || !selectedDataset}>
              运行策略验证
            </Button>
          </div>
        </form>
      </section>

      <section className="sim-ops-section" data-strategy-history="">
        <div className="sim-ops-section-head">
          <h2>验证历史</h2>
        </div>
        <DataTable
          columns={historyColumns}
          rows={historyRows}
          ariaLabel="历史结果"
          emptyTitle="暂无验证历史"
          emptyText="还没有保存的验证结果。"
        />
        {strategies.detailLoading ? (
          <p role="status" className="rwb-muted">
            正在读取验证结果…
          </p>
        ) : null}
      </section>

      {detail ? (
        <>
          <section className="sim-ops-section" data-strategy-result="">
            <div className="sim-ops-section-head">
              <h2>验证结果</h2>
              <p className="rwb-muted">{`${detail.datasetName} · 第 ${detail.horizon} 个交易日 · ${detail.createdAt}`}</p>
            </div>
            <div className="sim-result-stack">
              <p className="rwb-muted">
                下跌率以有完整后续行情的事件为分母。卖出胜率比较同一事件次日开盘卖出与持有至指定期限收盘卖出，平局计入分母。相似对照只使用信号当日及之前的数据配对。
              </p>
              <DataTable
                columns={summaryColumns}
                rows={summaryRows}
                ariaLabel="策略汇总"
                emptyTitle="暂无规则汇总"
                emptyText="本次验证未生成规则对比统计。"
              />
              {detail.coverageSummary ? (
                <p className="rwb-muted">{detail.coverageSummary}</p>
              ) : null}
              {detail.configurationRows?.length ? (
                <details className="sim-disclosure" data-strategy-run-configuration="">
                  <summary>
                    <ShellIcon name="chevronDown" className="sim-disclosure-chevron" />
                    <span>本次运行参数</span>
                  </summary>
                  <dl className="sim-metrics-grid">
                    {detail.configurationRows.map((row) => (
                      <div key={row.label} className="sim-metric-card">
                        <dt>{row.label}</dt>
                        <dd>{row.value}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              ) : null}
            </div>
          </section>

          <section className="sim-ops-section" data-strategy-events="">
            <div className="sim-ops-section-head">
              <h2>逐笔验证结果</h2>
            </div>
            <div className="sim-result-stack">
              <Field label="筛选策略" id="strategy-event-rule">
                {(attrs) => (
                  <Select
                    {...attrs}
                    data-strategy-event-rule=""
                    value={strategies.selectedRule ?? detail.rules[0]?.id ?? ''}
                    disabled={Boolean(strategies.eventsLoading)}
                    onChange={(e) => onSelectRule?.(e.currentTarget.value)}
                  >
                    {detail.rules.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              {strategies.eventsLoading ? (
                <p role="status" className="rwb-muted">
                  正在读取逐笔结果…
                </p>
              ) : null}
              <DataTable
                columns={eventColumns}
                rows={eventRows}
                ariaLabel="逐笔结果"
                emptyTitle="无触发事件"
                emptyText="所选策略没有触发事件。"
              />
              {eventsPage && eventsPage.total > 0 ? (
                <div className="sim-pagination" aria-label="逐笔结果分页">
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    id="strategy-events-prev"
                    data-strategy-offset={String(Math.max(0, eventsPage.offset - STRATEGY_PAGE_SIZE))}
                    disabled={Boolean(strategies.eventsLoading || eventsPage.offset === 0)}
                    onClick={() =>
                      onEventsPage?.(Math.max(0, eventsPage.offset - STRATEGY_PAGE_SIZE))
                    }
                  >
                    上一页
                  </Button>
                  <span className="rwb-muted" role="status">
                    {`第 ${eventsPage.offset + 1}–${eventsPage.offset + eventsPage.items.length} 笔，共 ${eventsPage.total} 笔`}
                  </span>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    id="strategy-events-next"
                    data-strategy-offset={String(eventsPage.offset + STRATEGY_PAGE_SIZE)}
                    disabled={Boolean(
                      strategies.eventsLoading ||
                        eventsPage.offset + STRATEGY_PAGE_SIZE >= eventsPage.total,
                    )}
                    onClick={() => onEventsPage?.(eventsPage.offset + STRATEGY_PAGE_SIZE)}
                  >
                    下一页
                  </Button>
                </div>
              ) : null}
            </div>
          </section>
        </>
      ) : null}
    </section>
  );
}

export function SimulationWorkspace(props: SimulationWorkspaceComponentProps) {
  const {
    mode,
    title,
    subtitle,
    notices = [],
    loading = false,
    busy = false,
    error = null,
    message = null,
    frameworks,
    etfPaper,
    strategies,
    eventLab,
    onFrameworkRetry,
    onFrameworkAnchor,
    onBindFrameworkIframe,
    onFrameworkBotOpen,
    onFrameworkBotClose,
    onFrameworkBotDraftChange,
    onFrameworkBotSubmit,
    onFrameworkBotVerify,
    onEtfReplaySubmit,
    onEtfSelectRun,
    onStrategySelectFile,
    onStrategyImport,
    onStrategyDraftChange,
    onStrategyRun,
    onStrategyReload,
    onStrategySelectRun,
    onStrategySelectRule,
    onStrategyEventsPage,
    renderShadowAccount,
  } = props;

  const isEventMode = mode === 'events' || mode === 'scores';

  return (
    <div
      className="rwb-simulation-workspace"
      data-rwb-react-simulation="true"
      data-simulation-mode={mode}
    >
      <DomainModuleShell
        domain="simulation"
        ariaLabel="模拟与组合工作区模块切换"
        hashParam="vibe_tab"
        tabs={[
          {
            id: 'simulation',
            label: title || '模拟验证',
            render: () => (
              <>
                {notices.map((notice, idx) => (
                  <StatusBanner key={notice.id || `sim-notice-${idx}`} tone={toTone(notice.tone)}>
                    {notice.text}
                  </StatusBanner>
                ))}

                {!isEventMode && error ? (
                  <StatusBanner tone="danger">{error}</StatusBanner>
                ) : null}

                {!isEventMode && message ? (
                  <StatusBanner tone="success">{message}</StatusBanner>
                ) : null}

                {mode === 'frameworks' && frameworks ? (
                  frameworks.slug ? (
                    <FrameworkDetailView
                      frameworks={frameworks}
                      onRetry={onFrameworkRetry}
                      onAnchor={onFrameworkAnchor}
                      onBindIframe={onBindFrameworkIframe}
                      onBotOpen={onFrameworkBotOpen}
                      onBotClose={onFrameworkBotClose}
                      onBotDraftChange={onFrameworkBotDraftChange}
                      onBotSubmit={onFrameworkBotSubmit}
                      onBotVerify={onFrameworkBotVerify}
                    />
                  ) : (
                    <FrameworkHubView title={title} subtitle={subtitle} items={frameworks.items} />
                  )
                ) : null}

                {mode === 'etf-paper' ? (
                  <EtfPaperView
                    title={title}
                    subtitle={subtitle}
                    busy={busy}
                    etfPaper={etfPaper || { readinessGaps: [], runs: [], result: null }}
                    onReplaySubmit={onEtfReplaySubmit}
                    onSelectRun={onEtfSelectRun}
                  />
                ) : null}

                {mode === 'strategies' && strategies ? (
                  <StrategyValidationView
                    title={title}
                    subtitle={subtitle}
                    loading={loading}
                    busy={busy}
                    strategies={strategies}
                    onSelectFile={onStrategySelectFile}
                    onImport={onStrategyImport}
                    onDraftChange={onStrategyDraftChange}
                    onRun={onStrategyRun}
                    onReload={onStrategyReload}
                    onSelectRun={onStrategySelectRun}
                    onSelectRule={onStrategySelectRule}
                    onEventsPage={onStrategyEventsPage}
                  />
                ) : null}

                {isEventMode ? (
                  <EventLabSection
                    {...(eventLab || { view: mode === 'scores' ? 'scores' : 'studies' })}
                    view={mode === 'scores' ? 'scores' : 'studies'}
                  />
                ) : null}
              </>
            ),
          },
          {
            id: 'portfolio',
            label: '统一组合与决策书',
            subtitle: '组合账本 · 持仓风险暴露 · 投资决策书与复盘',
            render: () => (
              <DomainLazyPane loadingTitle="加载统一组合与决策书">
                <LazyPortfolioDecisionCenter fetchJson={domainFetchJson} />
              </DomainLazyPane>
            ),
          },
          {
            id: 'shadow',
            label: '影子账户与现金日历',
            subtitle: '交割单偏差首现 · 单变量规则反事实 · 30/90 天现金日历',
            render: () =>
              renderShadowAccount ? (
                renderShadowAccount()
              ) : (
                <DomainExtensionMount
                  slot="portfolio.shadow"
                  title="影子账户与现金日历"
                  description="交割单偏差首现定位、单变量反事实回放与 30/90 天现金日历"
                  loadingTitle="加载影子账户与现金日历"
                  extensionProps={{
                    domain: 'simulation',
                    fetchJson: domainFetchJson,
                  }}
                />
              ),
          },
        ]}
      />
    </div>
  );
}
