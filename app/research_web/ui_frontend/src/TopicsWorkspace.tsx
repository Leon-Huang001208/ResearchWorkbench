import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassModal, StateView } from './components';
import { ShellIcon } from './icons';
import topicsCatalogData from './topics-frameworks.json';
import './styles/topics-workspace.css';

export type TopicSection = 'embeds' | 'methods';

export interface TopicsWorkspaceProps {
  section?: TopicSection;
  frameworkSlug?: string;
  accountNamespace?: string;
}

interface FwEmbed {
  slug: string;
  name: string;
  domain: string;
  question: string;
  stages: string[];
}

interface FwMetric {
  name: string;
  tool: string;
  note?: string;
}

interface MethodFramework {
  id: string;
  group: string;
  name: string;
  tagline: string;
  logic: string;
  steps: string[];
  metrics: FwMetric[];
  pitfalls: string[];
  example: string;
  references?: Array<{ title: string; url: string }>;
  custom?: boolean;
  updated?: number;
}

const CATALOG = topicsCatalogData as {
  groups: string[];
  frameworks: MethodFramework[];
  embeds: FwEmbed[];
};

const EMBED_GROUPS: ReadonlyArray<{ key: string; label: string; en: string; slugs: string[] }> = [
  { key: 'commodity', label: '大宗商品', en: 'COMMODITY', slugs: ['gold', 'gold-cycle'] },
  {
    key: 'industry',
    label: '行业产业',
    en: 'INDUSTRY',
    slugs: [
      'ainvest',
      'aisupply',
      'ai-economy',
      'model-hardware-chain',
      'inference-chips-42',
      'memory-chips-60',
    ],
  },
  {
    key: 'macro',
    label: '宏观流动性',
    en: 'MACRO · LIQUIDITY',
    slugs: ['dollar', 'bond-framework', 'elnino', 'jznc'],
  },
  { key: 'strategy', label: '策略配置', en: 'STRATEGY', slugs: ['fund-track-selection'] },
];

const TOOL_LABEL: Record<string, string> = {
  get_macro_data: '宏观数据库',
  get_realtime_quote: '实时行情',
  get_historical_k_data: '历史K线',
  get_technical_indicators: '技术指标',
  get_financial_data: '财务指标',
  get_stock_announcements: '公司公告',
  ifind_stock_query: 'iFinD 取数',
  search_news_notices: '新闻公告检索',
  get_index_valuation: '指数估值分位',
  get_index_sector_data: '指数板块',
  get_news_flash: '7x24快讯',
  info_search_finance_db: '研究洞察库',
};

const CUSTOM_KEY_PREFIX = 'rwb.topics.custom_frameworks.v1.';
const FINGPT_PREFILL_KEY = 'rwb.fingpt.prefill.v1';

function embedSrc(slug: string): string {
  if (slug === 'gold' || slug === 'dollar') {
    return `/frameworks-embed/${encodeURIComponent(slug)}/app.html`;
  }
  return `/frameworks-embed/${encodeURIComponent(slug)}/`;
}

function safeExternalHref(raw?: string): string | null {
  const s = String(raw || '').trim();
  if (!s) return null;
  try {
    const u = new URL(s);
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.href : null;
  } catch {
    return null;
  }
}

function readRwbTheme(): 'light' | 'dark' {
  if (typeof document === 'undefined') return 'light';
  const root = document.documentElement;
  if (root.dataset.theme === 'dark') return 'dark';
  if (root.dataset.theme === 'light') return 'light';
  try {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

/**
 * Same-origin stylesheet overrides injected into embedded dashboards that ship
 * their own internal left sidebar (Goldar & AInvest). Converts the internal left
 * rail into a single horizontal top tab bar to prevent double-left-sidebar split.
 */
function buildTopNavOverrideCss(slug: string): string {
  if (slug === 'gold') {
    return [
      '.shell { flex-direction: column !important; }',
      '.sidebar {',
      '  width: 100% !important;',
      '  height: auto !important;',
      '  max-height: none !important;',
      '  flex-direction: row !important;',
      '  flex-wrap: nowrap !important;',
      '  align-items: center !important;',
      '  overflow-x: auto !important;',
      '  overflow-y: hidden !important;',
      '  position: sticky !important;',
      '  top: var(--topbar-height, 48px) !important;',
      '  z-index: 20 !important;',
      '  border-right: none !important;',
      '  border-bottom: 1px solid color-mix(in srgb, var(--border) 80%, transparent) !important;',
      '  padding: 6px 18px !important;',
      '  gap: 4px !important;',
      '}',
      '.sidebar .nav-item {',
      '  flex: 0 0 auto !important;',
      '  white-space: nowrap !important;',
      '  border-left: none !important;',
      '  border-bottom: 2px solid transparent !important;',
      '  border-radius: 6px !important;',
      '  padding: 7px 12px !important;',
      '  transform: none !important;',
      '}',
      '.sidebar .nav-item:hover { transform: none !important; }',
      '.sidebar .nav-item.active {',
      '  border-left: none !important;',
      '  border-bottom-color: var(--gold) !important;',
      '}',
      '.content { padding: 18px 24px 48px !important; max-width: 100% !important; }',
    ].join('\n');
  }
  if (slug === 'ainvest') {
    return [
      '.layout { display: block !important; padding: 10px 18px 20px !important; }',
      '.sidebar {',
      '  display: flex !important;',
      '  flex-direction: row !important;',
      '  flex-wrap: nowrap !important;',
      '  align-items: center !important;',
      '  overflow-x: auto !important;',
      '  overflow-y: hidden !important;',
      '  gap: 6px !important;',
      '  width: 100% !important;',
      '  max-height: none !important;',
      '  position: sticky !important;',
      '  top: 56px !important;',
      '  z-index: 15 !important;',
      '  border-radius: 12px !important;',
      '  padding: 8px 12px !important;',
      '  margin-bottom: 14px !important;',
      '}',
      '.sidebar .l1 {',
      '  flex: 0 0 auto !important;',
      '  white-space: nowrap !important;',
      '  padding: 0 6px !important;',
      '  font-size: 11px !important;',
      '}',
      '.sidebar .l2 {',
      '  flex: 0 0 auto !important;',
      '  white-space: nowrap !important;',
      '  margin: 0 !important;',
      '  padding: 5px 10px !important;',
      '}',
      '.main { padding: 0 !important; }',
    ].join('\n');
  }
  return '';
}

function buildFrameworkPrompt(f: MethodFramework): string {
  const parts = [
    `核心逻辑：${f.logic}`,
    `分析步骤：\n${f.steps.map((s, i) => `${i + 1}. ${s}`).join('\n')}`,
    `关键指标与数据来源：\n${f.metrics
      .map((x) => `- ${x.name} → 工具 ${TOOL_LABEL[x.tool] || x.tool} (${x.tool})${x.note ? `（${x.note}）` : ''}`)
      .join('\n')}`,
    `常见误区（须规避）：\n${f.pitfalls.map((p) => `- ${p}`).join('\n')}`,
    '工具映射只表示取数方向。指标未返回时保留缺失，明确需补查的原始披露；不得用假设或新闻替代实际财务。',
  ];
  if (f.references?.length) {
    parts.push(`方法参考：${f.references.map((r) => `${r.title} ${r.url}`).join('；')}`);
  }
  return parts.join('\n\n');
}

function handoffMethodToFinGPT(framework: MethodFramework, question: string): void {
  const prompt = `${question.trim()}\n\n请按「${framework.name}」研究框架展开分析：\n\n${buildFrameworkPrompt(framework)}`;
  try {
    const payload = JSON.stringify({
      prompt,
      title: framework.name,
      source: '策略方法论',
      createdAt: Date.now(),
    });
    window.sessionStorage?.setItem(FINGPT_PREFILL_KEY, payload);
    window.dispatchEvent(new CustomEvent('rwb:fingpt-prefill', { detail: { prompt, title: framework.name } }));
  } catch {
    /* ignore storage errors */
  }
  window.location.hash = '#/fingpt?view=ask';
}

function loadCustomFrameworks(storageKey: string): MethodFramework[] {
  try {
    const raw = window.localStorage?.getItem(storageKey);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x) => x && typeof x.id === 'string' && typeof x.name === 'string') : [];
  } catch {
    return [];
  }
}

function saveCustomFrameworks(storageKey: string, list: MethodFramework[]): void {
  try {
    window.localStorage?.setItem(storageKey, JSON.stringify(list));
  } catch {
    /* ignore storage errors */
  }
}

function blankCustomFramework(): MethodFramework {
  return {
    id: `c_${Date.now().toString(36)}`,
    group: CATALOG.groups[0] || '宏观',
    name: '',
    tagline: '',
    logic: '',
    steps: [''],
    metrics: [{ name: '', tool: 'get_financial_data' }],
    pitfalls: [''],
    example: '',
    custom: true,
  };
}

function navigateTopics(sec: TopicSection, fw = ''): void {
  const params = new URLSearchParams();
  if (sec !== 'embeds') params.set('sec', sec);
  if (sec === 'embeds' && fw) params.set('fw', fw);
  const qs = params.toString();
  const nextHash = qs ? `#/topics?${qs}` : '#/topics';
  if (window.location.hash !== nextHash) {
    window.location.hash = nextHash;
  }
}

function EmbedDashboardView({
  embed,
  theme,
  onBack,
}: {
  embed: FwEmbed;
  theme: 'light' | 'dark';
  onBack: () => void;
}) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const src = embedSrc(embed.slug);

  useEffect(() => {
    try {
      window.localStorage?.setItem('pv-theme-mode', theme);
      window.localStorage?.setItem('fp-theme', theme);
      window.localStorage?.setItem('goldar-theme', theme);
    } catch {
      /* ignore storage errors */
    }
    try {
      frameRef.current?.contentWindow?.postMessage({ type: 'rwb:theme', theme }, window.location.origin);
    } catch {
      /* ignore cross-window errors */
    }
  }, [theme, embed.slug]);

  const handleLoad = useCallback(() => {
    const iframe = frameRef.current;
    if (!iframe) return;
    try {
      const win = iframe.contentWindow;
      const doc = iframe.contentDocument;
      if (win) {
        win.postMessage({ type: 'rwb:theme', theme }, window.location.origin);
      }
      const css = buildTopNavOverrideCss(embed.slug);
      if (css && doc?.head) {
        let styleEl = doc.getElementById('rwb-embed-top-nav-override') as HTMLStyleElement | null;
        if (!styleEl) {
          styleEl = doc.createElement('style');
          styleEl.id = 'rwb-embed-top-nav-override';
          doc.head.appendChild(styleEl);
        }
        styleEl.textContent = css;
        // Let embedded charts (ECharts / Recharts) reflow to full width after removing left sidebar.
        window.setTimeout(() => {
          try {
            win?.dispatchEvent(new Event('resize'));
          } catch {
            /* ignore resize errors */
          }
        }, 120);
      }
    } catch {
      /* ignore same-origin DOM errors */
    }
  }, [embed.slug, theme]);

  return (
    <div className="rwb-tp-embed-view" data-rwb-topic-embed={embed.slug}>
      <div className="rwb-tp-embed-bar">
        <Button variant="ghost" size="sm" onClick={onBack}>
          <ShellIcon name="arrowLeft" className="ui-icon" />
          返回看板
        </Button>
        <div className="rwb-tp-embed-meta">
          <Badge tone="info">{embed.domain}</Badge>
          <h1 className="rwb-tp-embed-title">{embed.name}</h1>
        </div>
        <div className="rwb-tp-embed-actions">
          <a href={src} target="_blank" rel="noopener noreferrer" className="rwb-tp-embed-link">
            在新标签页打开
            <ShellIcon name="externalLink" className="ui-icon" />
          </a>
        </div>
      </div>
      <div className="rwb-tp-embed-frame-wrap">
        <iframe
          ref={frameRef}
          key={`${embed.slug}:${theme}`}
          title={embed.name}
          src={src}
          className="rwb-tp-embed-frame"
          onLoad={handleLoad}
        />
      </div>
    </div>
  );
}

function EmbedsCatalogGrid({ onOpen }: { onOpen: (slug: string) => void }) {
  const grouped = useMemo(() => {
    const used = new Set(EMBED_GROUPS.flatMap((g) => g.slugs));
    const list = [
      ...EMBED_GROUPS.map((g) => ({
        ...g,
        items: g.slugs
          .map((slug) => CATALOG.embeds.find((e) => e.slug === slug))
          .filter((item): item is FwEmbed => Boolean(item)),
      })),
      {
        key: 'other',
        label: '其他',
        en: 'OTHER',
        slugs: [],
        items: CATALOG.embeds.filter((e) => !used.has(e.slug)),
      },
    ].filter((g) => g.items.length > 0);
    return list;
  }, []);

  let runningIndex = 0;

  return (
    <div className="rwb-tp-groups" data-rwb-topics-embeds="">
      {grouped.map((g) => (
        <section key={g.key} className="rwb-tp-group" aria-label={g.label}>
          <div className="rwb-tp-group-head">
            <h2 className="rwb-tp-group-title">{g.label}</h2>
            <span className="rwb-tp-group-en">{g.en}</span>
            <span className="rwb-tp-group-count">{g.items.length} 个看板</span>
          </div>
          <div className="rwb-tp-grid">
            {g.items.map((item) => {
              const idx = ++runningIndex;
              return (
                <button
                  key={item.slug}
                  type="button"
                  className="rwb-tp-card"
                  data-topic-embed-card={item.slug}
                  onClick={() => onOpen(item.slug)}
                >
                  <div className="rwb-tp-card-top">
                    <span className="rwb-tp-card-index">{String(idx).padStart(2, '0')}</span>
                    <span className="rwb-tp-card-domain">{item.domain}</span>
                    <span className="rwb-tp-card-status">可用</span>
                  </div>
                  <h3 className="rwb-tp-card-title">{item.name}</h3>
                  <p className="rwb-tp-card-desc">{item.question}</p>
                  <div className="rwb-tp-stages">
                    {(item.stages || []).map((st) => (
                      <span key={st} className="rwb-tp-stage">
                        {st}
                      </span>
                    ))}
                  </div>
                  <div className="rwb-tp-card-footer">
                    <span className="rwb-tp-card-meta">交互式专题看板</span>
                    <span className="rwb-tp-card-cta">
                      进入看板
                      <span className="rwb-tp-card-cta-icon" aria-hidden="true">
                        <ShellIcon name="arrowRight" className="ui-icon" />
                      </span>
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

function CustomFrameworkModal({
  open,
  initial,
  onSave,
  onClose,
}: {
  open: boolean;
  initial: MethodFramework | null;
  onSave: (fw: MethodFramework) => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState<MethodFramework>(() => initial || blankCustomFramework());

  useEffect(() => {
    if (initial) setDraft(initial);
  }, [initial]);

  const canSave = Boolean(draft.name.trim() && draft.logic.trim());

  const handleSave = () => {
    if (!canSave) return;
    onSave({
      ...draft,
      name: draft.name.trim(),
      tagline: draft.tagline.trim(),
      logic: draft.logic.trim(),
      steps: draft.steps.map((s) => s.trim()).filter(Boolean),
      pitfalls: draft.pitfalls.map((p) => p.trim()).filter(Boolean),
      metrics: draft.metrics.filter((m) => m.name.trim()),
      example: draft.example.trim() || `请使用「${draft.name.trim()}」框架进行分析`,
      custom: true,
      updated: Date.now(),
    });
  };

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title={initial?.name ? '编辑自定义方法论' : '新建自定义方法论'}
      size="lg"
    >
      <div className="rwb-tp-form">
        <div className="rwb-tp-form-row">
          <label className="rwb-tp-field-label">
            分类
            <select
              className="rwb-tp-select"
              value={draft.group}
              onChange={(e) => setDraft((prev) => ({ ...prev, group: e.target.value }))}
            >
              {CATALOG.groups.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          </label>
          <label className="rwb-tp-field-label">
            框架名称
            <input
              className="rwb-tp-input"
              placeholder="例如：半导体周期反转框架"
              value={draft.name}
              onChange={(e) => setDraft((prev) => ({ ...prev, name: e.target.value }))}
            />
          </label>
        </div>

        <label className="rwb-tp-field-label">
          一句话概述
          <input
            className="rwb-tp-input"
            placeholder="核心适用场景与目标"
            value={draft.tagline}
            onChange={(e) => setDraft((prev) => ({ ...prev, tagline: e.target.value }))}
          />
        </label>

        <label className="rwb-tp-field-label">
          核心逻辑
          <textarea
            className="rwb-tp-textarea"
            placeholder="阐述该框架的底层定价与推导机制"
            value={draft.logic}
            onChange={(e) => setDraft((prev) => ({ ...prev, logic: e.target.value }))}
          />
        </label>

        <div className="rwb-tp-field-label">
          分析步骤
          <div className="rwb-tp-list-edit">
            {draft.steps.map((step, i) => (
              <div key={i} className="rwb-tp-list-item">
                <input
                  className="rwb-tp-input"
                  value={step}
                  placeholder={`步骤 ${i + 1}`}
                  onChange={(e) =>
                    setDraft((prev) => ({
                      ...prev,
                      steps: prev.steps.map((s, j) => (j === i ? e.target.value : s)),
                    }))
                  }
                />
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      steps: prev.steps.filter((_, j) => j !== i),
                    }))
                  }
                >
                  删
                </Button>
              </div>
            ))}
            <div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setDraft((prev) => ({ ...prev, steps: [...prev.steps, ''] }))}
              >
                + 添加步骤
              </Button>
            </div>
          </div>
        </div>

        <div className="rwb-tp-field-label">
          关键指标与数据工具
          <div className="rwb-tp-list-edit">
            {draft.metrics.map((metric, i) => (
              <div key={i} className="rwb-tp-metric-row">
                <input
                  className="rwb-tp-input"
                  placeholder="指标名称"
                  value={metric.name}
                  onChange={(e) =>
                    setDraft((prev) => ({
                      ...prev,
                      metrics: prev.metrics.map((m, j) => (j === i ? { ...m, name: e.target.value } : m)),
                    }))
                  }
                />
                <select
                  className="rwb-tp-select"
                  value={metric.tool}
                  onChange={(e) =>
                    setDraft((prev) => ({
                      ...prev,
                      metrics: prev.metrics.map((m, j) => (j === i ? { ...m, tool: e.target.value } : m)),
                    }))
                  }
                >
                  {Object.entries(TOOL_LABEL).map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      metrics: prev.metrics.filter((_, j) => j !== i),
                    }))
                  }
                >
                  删
                </Button>
              </div>
            ))}
            <div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setDraft((prev) => ({
                    ...prev,
                    metrics: [...prev.metrics, { name: '', tool: 'get_financial_data' }],
                  }))
                }
              >
                + 添加指标
              </Button>
            </div>
          </div>
        </div>

        <div className="rwb-tp-field-label">
          常见误区
          <div className="rwb-tp-list-edit">
            {draft.pitfalls.map((pitfall, i) => (
              <div key={i} className="rwb-tp-list-item">
                <input
                  className="rwb-tp-input"
                  value={pitfall}
                  placeholder={`误区 ${i + 1}`}
                  onChange={(e) =>
                    setDraft((prev) => ({
                      ...prev,
                      pitfalls: prev.pitfalls.map((p, j) => (j === i ? e.target.value : p)),
                    }))
                  }
                />
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      pitfalls: prev.pitfalls.filter((_, j) => j !== i),
                    }))
                  }
                >
                  删
                </Button>
              </div>
            ))}
            <div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setDraft((prev) => ({ ...prev, pitfalls: [...prev.pitfalls, ''] }))}
              >
                + 添加误区
              </Button>
            </div>
          </div>
        </div>

        <label className="rwb-tp-field-label">
          示例问题
          <input
            className="rwb-tp-input"
            placeholder="点击「带入 FinGPT 研究」时默认预填的问题"
            value={draft.example}
            onChange={(e) => setDraft((prev) => ({ ...prev, example: e.target.value }))}
          />
        </label>

        <div className="rwb-tp-form-footer">
          <span className="rwb-tp-count">自定义框架仅保存在本机浏览器</span>
          <div className="rwb-tp-detail-actions">
            <Button variant="ghost" size="sm" onClick={onClose}>
              取消
            </Button>
            <Button variant="primary" size="sm" disabled={!canSave} onClick={handleSave}>
              保存到本地
            </Button>
          </div>
        </div>
      </div>
    </GlassModal>
  );
}

function MethodFrameworksSection({ accountNamespace }: { accountNamespace: string }) {
  const storageKey = `${CUSTOM_KEY_PREFIX}${accountNamespace || 'single-user'}`;
  const [customList, setCustomList] = useState<MethodFramework[]>(() => loadCustomFrameworks(storageKey));
  const [group, setGroup] = useState<string>('全部');
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editing, setEditing] = useState<MethodFramework | null>(null);
  const [question, setQuestion] = useState('');

  const allFrameworks = useMemo(() => [...CATALOG.frameworks, ...customList], [customList]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return allFrameworks.filter((f) => {
      if (group === '自定义') {
        if (!f.custom) return false;
      } else if (group !== '全部' && f.group !== group) {
        return false;
      }
      if (!q) return true;
      const haystack = `${f.name} ${f.tagline} ${f.logic} ${f.steps.join(' ')} ${f.metrics.map((m) => m.name).join(' ')}`.toLowerCase();
      return haystack.includes(q);
    });
  }, [allFrameworks, group, search]);

  const selected = useMemo(
    () => (selectedId ? allFrameworks.find((f) => f.id === selectedId) || null : null),
    [allFrameworks, selectedId],
  );

  useEffect(() => {
    if (selected) {
      setQuestion(selected.example || `请使用「${selected.name}」框架分析当前核心标的`);
    }
  }, [selected]);

  const persistCustom = useCallback(
    (next: MethodFramework[]) => {
      setCustomList(next);
      saveCustomFrameworks(storageKey, next);
    },
    [storageKey],
  );

  const handleSaveCustom = useCallback(
    (fw: MethodFramework) => {
      const exists = customList.some((x) => x.id === fw.id);
      const next = exists ? customList.map((x) => (x.id === fw.id ? fw : x)) : [...customList, fw];
      persistCustom(next);
      setEditing(null);
      setSelectedId(fw.id);
    },
    [customList, persistCustom],
  );

  const handleDeleteCustom = useCallback(
    (fw: MethodFramework) => {
      if (!window.confirm(`确认删除自定义框架「${fw.name}」？`)) return;
      persistCustom(customList.filter((x) => x.id !== fw.id));
      setSelectedId(null);
    },
    [customList, persistCustom],
  );

  if (selected) {
    return (
      <div className="rwb-tp-detail" data-rwb-topic-method-detail={selected.id}>
        <div className="rwb-tp-detail-nav">
          <Button variant="ghost" size="sm" onClick={() => setSelectedId(null)}>
            <ShellIcon name="arrowLeft" className="ui-icon" />
            返回全部方法论
          </Button>
          <div className="rwb-tp-detail-actions">
            {selected.custom ? (
              <>
                <Button variant="ghost" size="sm" onClick={() => setEditing(selected)}>
                  <ShellIcon name="edit" className="ui-icon" />
                  编辑
                </Button>
                <Button variant="ghost" size="sm" onClick={() => handleDeleteCustom(selected)}>
                  删除
                </Button>
              </>
            ) : (
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setEditing({
                    ...selected,
                    id: `c_${Date.now().toString(36)}`,
                    name: `${selected.name}（自定义）`,
                    custom: true,
                  })
                }
              >
                复制为自定义
              </Button>
            )}
          </div>
        </div>

        <article className="rwb-tp-detail-article">
          <header className="rwb-tp-detail-head">
            <div className="rwb-tp-card-top">
              <Badge tone="info">{selected.group} · 方法论</Badge>
              {selected.custom ? <Badge tone="neutral">自定义</Badge> : null}
            </div>
            <h2 className="rwb-tp-detail-title">{selected.name}</h2>
            <p className="rwb-tp-detail-tagline">{selected.tagline}</p>
          </header>

          <section className="rwb-tp-sec">
            <h3 className="rwb-tp-sec-label">核心逻辑</h3>
            <p className="rwb-tp-logic">{selected.logic}</p>
          </section>

          <section className="rwb-tp-sec">
            <h3 className="rwb-tp-sec-label">分析步骤</h3>
            <ol className="rwb-tp-steps">
              {selected.steps.map((step, i) => (
                <li key={i} className="rwb-tp-step">
                  <span className="rwb-tp-step-num">{String(i + 1).padStart(2, '0')}</span>
                  <span>{step}</span>
                </li>
              ))}
            </ol>
          </section>

          <section className="rwb-tp-sec">
            <h3 className="rwb-tp-sec-label">关键指标与数据映射</h3>
            <div className="rwb-tp-table-wrap">
              <table className="rwb-tp-table">
                <thead>
                  <tr>
                    <th>指标</th>
                    <th>数据工具</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.metrics.map((m, i) => (
                    <tr key={i}>
                      <td>{m.name}</td>
                      <td>
                        <Badge tone="neutral">{TOOL_LABEL[m.tool] || m.tool}</Badge>
                        <span className="rwb-tp-tool-code">{m.tool}</span>
                      </td>
                      <td>{m.note || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {selected.pitfalls.length > 0 ? (
            <section className="rwb-tp-sec">
              <h3 className="rwb-tp-sec-label">常见误区</h3>
              <ul className="rwb-tp-pitfalls">
                {selected.pitfalls.map((p, i) => (
                  <li key={i} className="rwb-tp-pitfall">
                    {p}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <section className="rwb-tp-launch">
            <h3 className="rwb-tp-sec-label">用此框架研究</h3>
            <div className="rwb-tp-launch-row">
              <input
                className="rwb-tp-launch-input"
                aria-label="研究问题"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="输入待研究标的或问题…"
              />
              <Button
                variant="primary"
                disabled={!question.trim()}
                onClick={() => handoffMethodToFinGPT(selected, question)}
              >
                <ShellIcon name="spark" className="ui-icon" />
                带入 FinGPT 研究
              </Button>
            </div>
            <p className="rwb-tp-launch-note">
              将自动跳转至 FinGPT 提问页并预填本框架的步骤、指标映射与误区（不会自动发送，可先核对或修改）。
            </p>
          </section>

          {selected.references?.length ? (
            <section className="rwb-tp-sec">
              <h3 className="rwb-tp-sec-label">方法参考</h3>
              <div className="rwb-tp-refs">
                {selected.references.map((ref) => {
                  const href = safeExternalHref(ref.url);
                  if (!href) return null;
                  return (
                    <a
                      key={href}
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rwb-tp-ref-link"
                    >
                      {ref.title} ↗
                    </a>
                  );
                })}
              </div>
            </section>
          ) : null}
        </article>

        <CustomFrameworkModal
          open={Boolean(editing)}
          initial={editing}
          onSave={handleSaveCustom}
          onClose={() => setEditing(null)}
        />
      </div>
    );
  }

  return (
    <>
      <div className="rwb-tp-toolbar">
        <div className="rwb-tp-filter-chips" role="tablist" aria-label="方法论分类">
          {['全部', ...CATALOG.groups, '自定义'].map((g) => (
            <button
              key={g}
              type="button"
              role="tab"
              aria-selected={group === g}
              className={`rwb-tp-chip${group === g ? ' is-active' : ''}`}
              onClick={() => setGroup(g)}
            >
              {g}
              {g === '自定义' && customList.length > 0 ? ` (${customList.length})` : ''}
            </button>
          ))}
        </div>
        <div className="rwb-tp-toolbar-right">
          <div className="rwb-tp-search">
            <span className="rwb-tp-search-icon" aria-hidden="true">
              <ShellIcon name="search" className="ui-icon" />
            </span>
            <input
              type="search"
              className="rwb-tp-search-input"
              aria-label="搜索方法论"
              placeholder="搜索方法、指标与场景"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <span className="rwb-tp-count">
            {filtered.length} / {allFrameworks.length}
          </span>
          <Button variant="ghost" size="sm" onClick={() => setEditing(blankCustomFramework())}>
            <ShellIcon name="plus" className="ui-icon" />
            新建方法论
          </Button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <StateView variant="empty" title="没有匹配的方法论">
          <p>可切换分类、清空搜索词，或新建一套自定义方法论。</p>
        </StateView>
      ) : (
        <div className="rwb-tp-method-grid" data-rwb-topics-methods="">
          {filtered.map((f, idx) => (
            <button
              key={f.id}
              type="button"
              className="rwb-tp-method-card"
              onClick={() => setSelectedId(f.id)}
            >
              <div className="rwb-tp-card-top">
                <span className="rwb-tp-card-index">{String(idx + 1).padStart(2, '0')}</span>
                <span className="rwb-tp-card-domain">{f.group}</span>
                {f.custom ? <Badge tone="neutral">自定义</Badge> : null}
              </div>
              <h3 className="rwb-tp-card-title">{f.name}</h3>
              <p className="rwb-tp-card-desc">{f.tagline}</p>
              <div className="rwb-tp-card-footer">
                <span className="rwb-tp-card-meta">
                  {f.steps.length} 步 · {f.metrics.length} 项指标
                </span>
                <span className="rwb-tp-card-cta">
                  查看方法论
                  <span className="rwb-tp-card-cta-icon" aria-hidden="true">
                    <ShellIcon name="arrowRight" className="ui-icon" />
                  </span>
                </span>
              </div>
            </button>
          ))}
        </div>
      )}

      <CustomFrameworkModal
        open={Boolean(editing)}
        initial={editing}
        onSave={handleSaveCustom}
        onClose={() => setEditing(null)}
      />
    </>
  );
}

export function TopicsWorkspace({
  section = 'embeds',
  frameworkSlug = '',
  accountNamespace = 'single-user',
}: TopicsWorkspaceProps) {
  const [theme, setTheme] = useState<'light' | 'dark'>(readRwbTheme);

  useEffect(() => {
    const sync = () => setTheme(readRwbTheme());
    const observer = new MutationObserver(sync);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);

  const activeEmbed = useMemo(
    () => (section === 'embeds' && frameworkSlug ? CATALOG.embeds.find((e) => e.slug === frameworkSlug) || null : null),
    [section, frameworkSlug],
  );

  if (activeEmbed) {
    return (
      <div className="rwb-tp-root is-embed-active" data-rwb-topics-root="1">
        <EmbedDashboardView
          embed={activeEmbed}
          theme={theme}
          onBack={() => navigateTopics('embeds', '')}
        />
      </div>
    );
  }

  return (
    <div className="rwb-tp-root" data-rwb-topics-root="1">
      <div className="rwb-tp-shell">
        <header className="rwb-tp-header">
          <div className="rwb-tp-tabs">
            <span className="rwb-tp-tab is-active">
              {section === 'embeds' ? '研究看板' : '方法论'}
              <span className="rwb-tp-tab-count">
                · {section === 'embeds' ? CATALOG.embeds.length : CATALOG.frameworks.length}
              </span>
            </span>
          </div>
          <p className="rwb-tp-hint">
            {section === 'embeds'
              ? '同源交互式研究看板，内嵌页侧栏自动收至顶部，告别双左栏'
              : '点击任一方法论查看完整步骤与指标映射，一键带入 FinGPT 研究'}
          </p>
        </header>

        {section === 'embeds' ? (
          <EmbedsCatalogGrid onOpen={(slug) => navigateTopics('embeds', slug)} />
        ) : (
          <MethodFrameworksSection accountNamespace={accountNamespace} />
        )}
      </div>
    </div>
  );
}
