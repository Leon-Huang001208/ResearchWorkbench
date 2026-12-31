import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi-wave11-evolution.css';

export type EvolutionKind = 'rule' | 'factor' | 'template_preset' | 'risk_guard';
export type EvolutionKindFilter = 'all' | EvolutionKind;
export type EvolutionLifecycle = 'candidate' | 'verified' | 'adopted' | 'retired';
export type MaturityStatus = 'insufficient_history' | 'building' | 'compounding';

export interface EvolutionComponent {
  component_id: string;
  owner?: string;
  kind: EvolutionKind;
  title: string;
  summary: string;
  source_draft_id: string;
  source_version?: string;
  template_id?: string | null;
  parameters?: Record<string, unknown>;
  evidence_refs?: string[];
  tags?: string[];
  lifecycle: EvolutionLifecycle;
  version?: number;
  adoption_count: number;
  lifecycle_note?: string;
  created_at?: string;
  updated_at?: string;
}

export interface MonthlyTrendBucket {
  month: string;
  drafts_touched: number;
  reproductions_run: number;
  approvals: number;
  components_distilled: number;
}

export interface ResearchProgress {
  owner?: string;
  total_drafts: number;
  verified_drafts: number;
  reproduced_drafts: number;
  approved_drafts: number;
  improved_drafts: number;
  verification_rate: number | null;
  reproduction_pass_rate: number | null;
  approval_rate: number | null;
  improvement_adoption_rate: number | null;
  reusable_components_total: number;
  verified_components_count: number;
  total_adoptions: number;
  monthly_trend: MonthlyTrendBucket[];
  maturity_status: MaturityStatus;
}

export interface EvolutionSummaryData {
  progress: ResearchProgress;
  components: EvolutionComponent[];
  countsByKind: Record<EvolutionKind, number>;
}

export interface EvolutionKpiItem {
  key: 'verified_drafts' | 'reproduction_pass_rate' | 'reusable_components_total' | 'total_adoptions';
  label: string;
  value: string;
  unit?: string;
  sub: string;
}

export interface TrendDisplayRow extends MonthlyTrendBucket {
  activityTotal: number;
  barScale: number;
}

export interface LifecycleActionSpec {
  key: 'verify' | 'adopt' | 'retire';
  label: string;
  targetLifecycle: EvolutionLifecycle;
  passTargetDraft: boolean;
}

export interface RsiEvolutionCenterPanelProps {
  currentDraftId?: string;
  accountId?: string;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const EVOLUTION_API_SUMMARY = '/api/research-drafts/rsi/evolution/summary';
export const EVOLUTION_API_DISTILL = '/api/research-drafts/rsi/evolution/distill';
export const EVOLUTION_API_COMPONENTS = '/api/research-drafts/rsi/evolution/components';

export const EVOLUTION_KIND_TABS: readonly { key: EvolutionKindFilter; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'rule', label: '规则' },
  { key: 'factor', label: '因子' },
  { key: 'template_preset', label: '模板预设' },
  { key: 'risk_guard', label: '风控护栏' },
];

export const EVOLUTION_KIND_LABELS: Record<EvolutionKind, string> = {
  rule: '规则',
  factor: '因子',
  template_preset: '模板预设',
  risk_guard: '风控护栏',
};

export const LIFECYCLE_LABELS: Record<EvolutionLifecycle, string> = {
  candidate: '候选',
  verified: '已验',
  adopted: '已采纳',
  retired: '已退役',
};

export const LIFECYCLE_TONES: Record<EvolutionLifecycle, Tone> = {
  candidate: 'neutral',
  verified: 'success',
  adopted: 'info',
  retired: 'warning',
};

export const MATURITY_LABELS: Record<MaturityStatus, string> = {
  insufficient_history: '样本积累中',
  building: '体系建设中',
  compounding: '复利沉淀中',
};

export const MATURITY_TONES: Record<MaturityStatus, Tone> = {
  insufficient_history: 'neutral',
  building: 'info',
  compounding: 'success',
};

export function formatRatePct(rate: number | null | undefined): string {
  if (typeof rate !== 'number' || !Number.isFinite(rate)) return '--';
  return `${(rate * 100).toFixed(1)}%`;
}

export function formatCount(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return Math.trunc(value).toLocaleString('en-US');
}

function emptyCountsByKind(): Record<EvolutionKind, number> {
  return { rule: 0, factor: 0, template_preset: 0, risk_guard: 0 };
}

export function emptyResearchProgress(): ResearchProgress {
  return {
    total_drafts: 0,
    verified_drafts: 0,
    reproduced_drafts: 0,
    approved_drafts: 0,
    improved_drafts: 0,
    verification_rate: null,
    reproduction_pass_rate: null,
    approval_rate: null,
    improvement_adoption_rate: null,
    reusable_components_total: 0,
    verified_components_count: 0,
    total_adoptions: 0,
    monthly_trend: [],
    maturity_status: 'insufficient_history',
  };
}

export function normalizeSummaryPayload(raw: unknown): EvolutionSummaryData {
  const payload = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  const rawProgress = (
    payload.progress && typeof payload.progress === 'object' ? payload.progress : {}
  ) as Partial<ResearchProgress>;

  const progress: ResearchProgress = {
    ...emptyResearchProgress(),
    ...rawProgress,
    monthly_trend: Array.isArray(rawProgress.monthly_trend) ? rawProgress.monthly_trend : [],
    maturity_status:
      rawProgress.maturity_status === 'building' || rawProgress.maturity_status === 'compounding'
        ? rawProgress.maturity_status
        : 'insufficient_history',
  };

  let components: EvolutionComponent[] = [];
  const rawComp = payload.components;
  if (Array.isArray(rawComp)) {
    components = rawComp as EvolutionComponent[];
  } else if (rawComp && typeof rawComp === 'object' && Array.isArray((rawComp as Record<string, unknown>).items)) {
    components = (rawComp as { items: EvolutionComponent[] }).items;
  }

  const countsByKind = emptyCountsByKind();
  for (const item of components) {
    if (item && item.kind in countsByKind) {
      countsByKind[item.kind] += 1;
    }
  }

  return { progress, components, countsByKind };
}

export function filterEvolutionComponents(
  items: readonly EvolutionComponent[],
  kind: EvolutionKindFilter,
): EvolutionComponent[] {
  if (kind === 'all') return [...items];
  return items.filter((item) => item.kind === kind);
}

export function buildEvolutionKpis(progress: ResearchProgress | null): EvolutionKpiItem[] {
  const p = progress ?? emptyResearchProgress();
  return [
    {
      key: 'verified_drafts',
      label: '已复核草稿',
      value: formatCount(p.verified_drafts),
      unit: p.total_drafts > 0 ? `/ ${formatCount(p.total_drafts)}` : undefined,
      sub: `复核率 ${formatRatePct(p.verification_rate)}`,
    },
    {
      key: 'reproduction_pass_rate',
      label: '复现通过率',
      value: formatRatePct(p.reproduction_pass_rate),
      sub: `已复现 ${formatCount(p.reproduced_drafts)} · 已批准 ${formatCount(p.approved_drafts)}`,
    },
    {
      key: 'reusable_components_total',
      label: '沉淀组件',
      value: formatCount(p.reusable_components_total),
      unit: '项',
      sub: `已验证 ${formatCount(p.verified_components_count)} 项`,
    },
    {
      key: 'total_adoptions',
      label: '复用次数',
      value: formatCount(p.total_adoptions),
      unit: '次',
      sub: `改进采纳率 ${formatRatePct(p.improvement_adoption_rate)}`,
    },
  ];
}

export function buildTrendRows(
  trend: readonly MonthlyTrendBucket[] | null | undefined,
): TrendDisplayRow[] {
  if (!Array.isArray(trend) || trend.length === 0) return [];
  const totals = trend.map(
    (b) =>
      Math.max(0, b.drafts_touched || 0) +
      Math.max(0, b.reproductions_run || 0) +
      Math.max(0, b.approvals || 0) +
      Math.max(0, b.components_distilled || 0),
  );
  const maxTotal = Math.max(...totals, 1);
  return trend.map((bucket, idx) => ({
    ...bucket,
    activityTotal: totals[idx],
    barScale: totals[idx] > 0 ? Math.max(0.08, Math.min(1, totals[idx] / maxTotal)) : 0,
  }));
}

export function nextLifecycleActions(
  component: EvolutionComponent,
  currentDraftId?: string,
): LifecycleActionSpec[] {
  const actions: LifecycleActionSpec[] = [];
  if (component.lifecycle === 'candidate') {
    actions.push({
      key: 'verify',
      label: '标记已验',
      targetLifecycle: 'verified',
      passTargetDraft: false,
    });
  }
  if (component.lifecycle !== 'retired') {
    actions.push({
      key: 'adopt',
      label: '采纳复用',
      targetLifecycle: 'adopted',
      passTargetDraft: Boolean(currentDraftId),
    });
    actions.push({
      key: 'retire',
      label: '退役',
      targetLifecycle: 'retired',
      passTargetDraft: false,
    });
  }
  return actions;
}

export function componentPatchPath(componentId: string): string {
  return `${EVOLUTION_API_COMPONENTS}/${encodeURIComponent(componentId)}`;
}

async function defaultFetchJson<T>(
  path: string,
  init: RequestInit | undefined,
  accountId: string | undefined,
): Promise<T> {
  const headers = new Headers(init?.headers);
  if (!headers.has('Content-Type') && init?.body !== undefined) {
    headers.set('Content-Type', 'application/json');
  }
  if (accountId && !headers.has('X-Research-Account')) {
    headers.set('X-Research-Account', accountId);
  }
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers,
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { detail: text };
    }
  }
  if (!response.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `请求失败 (${response.status})`;
    throw new Error(detail);
  }
  return parsed as T;
}

export function RsiEvolutionCenterPanel({
  currentDraftId,
  accountId,
  fetchJson,
}: RsiEvolutionCenterPanelProps) {
  const [summary, setSummary] = useState<EvolutionSummaryData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [distilling, setDistilling] = useState<boolean>(false);
  const [mutatingId, setMutatingId] = useState<string | null>(null);
  const [activeKind, setActiveKind] = useState<EvolutionKindFilter>('all');
  const [error, setError] = useState<string>('');
  const [notice, setNotice] = useState<string>('');
  const [showRegister, setShowRegister] = useState<boolean>(false);
  const [regKind, setRegKind] = useState<EvolutionKind>('rule');
  const [regTitle, setRegTitle] = useState<string>('');
  const [regSummary, setRegSummary] = useState<string>('');
  const [regTemplateId, setRegTemplateId] = useState<string>('');
  const [submittingReg, setSubmittingReg] = useState<boolean>(false);
  const abortRef = useRef<AbortController | null>(null);

  const requestJson = useCallback(
    <T,>(path: string, init?: RequestInit): Promise<T> => {
      if (fetchJson) return fetchJson<T>(path, init);
      return defaultFetchJson<T>(path, init, accountId);
    },
    [fetchJson, accountId],
  );

  const loadSummary = useCallback(
    async (silent = false) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setError('');
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      try {
        const raw = await requestJson<unknown>(EVOLUTION_API_SUMMARY, {
          method: 'GET',
          signal: controller.signal,
        });
        if (!controller.signal.aborted) {
          setSummary(normalizeSummaryPayload(raw));
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          const msg = err instanceof Error ? err.message : '加载研究进化中心失败';
          setError(msg);
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [requestJson],
  );

  useEffect(() => {
    void loadSummary(false);
    return () => abortRef.current?.abort();
  }, [loadSummary]);

  const handleDistill = useCallback(async () => {
    if (!currentDraftId || distilling) return;
    setDistilling(true);
    setError('');
    setNotice('');
    try {
      const res = await requestJson<{ distilled_count?: number; created_count?: number }>(
        EVOLUTION_API_DISTILL,
        {
          method: 'POST',
          body: JSON.stringify({ draft_id: currentDraftId }),
        },
      );
      const count = typeof res?.distilled_count === 'number' ? res.distilled_count : 0;
      setNotice(`已从草稿 ${currentDraftId} 沉淀 ${count} 项研究资产。`);
      await loadSummary(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '从当前草稿沉淀失败');
    } finally {
      setDistilling(false);
    }
  }, [currentDraftId, distilling, requestJson, loadSummary]);

  const handleLifecycleAction = useCallback(
    async (component: EvolutionComponent, spec: LifecycleActionSpec) => {
      if (mutatingId) return;
      setMutatingId(component.component_id);
      setError('');
      setNotice('');
      try {
        const body: Record<string, unknown> = {
          lifecycle: spec.targetLifecycle,
        };
        if (spec.passTargetDraft && currentDraftId) {
          body.target_draft_id = currentDraftId;
        }
        await requestJson<EvolutionComponent>(componentPatchPath(component.component_id), {
          method: 'PATCH',
          body: JSON.stringify(body),
        });
        await loadSummary(true);
      } catch (err) {
        setError(err instanceof Error ? err.message : '更新组件状态失败');
      } finally {
        setMutatingId(null);
      }
    },
    [mutatingId, currentDraftId, requestJson, loadSummary],
  );

  const handleManualRegister = useCallback(
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (submittingReg) return;
      const trimmedTitle = regTitle.trim();
      const draftRef = (currentDraftId || '').trim();
      if (!trimmedTitle || !draftRef) {
        setError('请填写组件标题并确保存在来源草稿编号。');
        return;
      }
      setSubmittingReg(true);
      setError('');
      setNotice('');
      try {
        await requestJson<EvolutionComponent>(EVOLUTION_API_COMPONENTS, {
          method: 'POST',
          body: JSON.stringify({
            kind: regKind,
            title: trimmedTitle,
            summary: regSummary.trim() || trimmedTitle,
            source_draft_id: draftRef,
            template_id: regTemplateId.trim() || null,
          }),
        });
        setRegTitle('');
        setRegSummary('');
        setRegTemplateId('');
        setShowRegister(false);
        setNotice(`已登记研究组件「${trimmedTitle}」。`);
        await loadSummary(true);
      } catch (err) {
        setError(err instanceof Error ? err.message : '手动登记组件失败');
      } finally {
        setSubmittingReg(false);
      }
    },
    [submittingReg, regTitle, regSummary, regKind, regTemplateId, currentDraftId, requestJson, loadSummary],
  );

  const progress = summary?.progress ?? null;
  const allComponents = summary?.components ?? [];
  const filteredComponents = useMemo(
    () => filterEvolutionComponents(allComponents, activeKind),
    [allComponents, activeKind],
  );
  const kpis = useMemo(() => buildEvolutionKpis(progress), [progress]);
  const trendRows = useMemo(() => buildTrendRows(progress?.monthly_trend), [progress]);
  const maturity: MaturityStatus = progress?.maturity_status ?? 'insufficient_history';

  return (
    <section
      className="rsi-evo-panel"
      aria-label="L2/L3 研究进化中心"
      data-rsi-evolution-center=""
      data-maturity={maturity}
    >
      {/* Quiet Editorial Header */}
      <div className="rsi-evo-head">
        <div className="rsi-evo-title-group">
          <ShellIcon name="layers" className="ui-icon" />
          <h2 className="rsi-evo-title">研究进化中心</h2>
          <Badge tone={MATURITY_TONES[maturity]} size="sm" data-rsi-evo-maturity-badge="">
            {MATURITY_LABELS[maturity]}
          </Badge>
        </div>

        <div className="rsi-evo-actions">
          <RefreshButton
            loading={refreshing}
            onClick={() => {
              void loadSummary(Boolean(summary));
            }}
            aria-label="刷新研究进化中心"
          />
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setShowRegister((prev) => !prev)}
            disabled={!currentDraftId}
            data-rsi-evo-register-toggle=""
          >
            {showRegister ? '收起登记' : '登记组件'}
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={!currentDraftId || distilling}
            pending={distilling}
            onClick={() => {
              void handleDistill();
            }}
            data-rsi-evo-distill-btn=""
          >
            从当前草稿沉淀
          </Button>
        </div>
      </div>

      {error ? (
        <StatusBanner
          tone="warning"
          title="进化中心请求未完成"
          actions={
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                void loadSummary(Boolean(summary));
              }}
            >
              重试
            </Button>
          }
        >
          {error}
        </StatusBanner>
      ) : null}

      {notice ? (
        <StatusBanner tone="info" title="沉淀记录已更新" onDismiss={() => setNotice('')}>
          {notice}
        </StatusBanner>
      ) : null}

      {/* Optional Inline Manual Register Drawer */}
      {showRegister ? (
        <form
          className="rsi-evo-register-form"
          onSubmit={(e) => {
            void handleManualRegister(e);
          }}
          data-rsi-evo-register-form=""
        >
          <div className="rsi-evo-register-grid">
            <label className="rsi-evo-field">
              <span className="rsi-evo-field-label">组件类型</span>
              <select
                className="rsi-evo-input"
                value={regKind}
                onChange={(e) => setRegKind(e.target.value as EvolutionKind)}
              >
                <option value="rule">规则</option>
                <option value="factor">因子</option>
                <option value="template_preset">模板预设</option>
                <option value="risk_guard">风控护栏</option>
              </select>
            </label>
            <label className="rsi-evo-field">
              <span className="rsi-evo-field-label">组件标题</span>
              <input
                className="rsi-evo-input"
                type="text"
                value={regTitle}
                onChange={(e) => setRegTitle(e.target.value)}
                placeholder="例如：PB(LF) 60M 80% 分位减仓规则"
                required
              />
            </label>
            <label className="rsi-evo-field">
              <span className="rsi-evo-field-label">模板标识（可选）</span>
              <input
                className="rsi-evo-input"
                type="text"
                value={regTemplateId}
                onChange={(e) => setRegTemplateId(e.target.value)}
                placeholder="pb_lf_60_inclusive_full"
              />
            </label>
          </div>
          <label className="rsi-evo-field">
            <span className="rsi-evo-field-label">摘要与出处说明</span>
            <input
              className="rsi-evo-input"
              type="text"
              value={regSummary}
              onChange={(e) => setRegSummary(e.target.value)}
              placeholder="简述验证依据、适用边界或参数口径"
            />
          </label>
          <div className="rsi-evo-register-foot">
            <Button variant="ghost" size="sm" type="button" onClick={() => setShowRegister(false)}>
              取消
            </Button>
            <Button variant="primary" size="sm" type="submit" disabled={submittingReg} pending={submittingReg}>
              保存
            </Button>
          </div>
        </form>
      ) : null}

      {/* Initial Loading Skeleton (strictly when no summary yet) */}
      {loading && !summary ? (
        <StateView variant="loading" layout="table" title="正在加载研究进化中心" />
      ) : (
        <>
          {/* L3 4-KPI Horizontal Progress Strip */}
          <div className="rsi-evo-kpi-grid" data-rsi-evo-kpi-strip="">
            {kpis.map((item) => (
              <div className="rsi-evo-kpi" key={item.key} data-rsi-evo-kpi={item.key}>
                <span className="rsi-evo-kpi-label">{item.label}</span>
                <div className="rsi-evo-kpi-value">
                  <span>{item.value}</span>
                  {item.unit ? <span className="rsi-evo-kpi-unit">{item.unit}</span> : null}
                </div>
                <span className="rsi-evo-kpi-sub rsi-evo-ellipsis" data-tooltip={item.sub}>
                  {item.sub}
                </span>
              </div>
            ))}
          </div>

          {/* Quiet 6-Month Longitudinal Trend */}
          <div className="rsi-evo-section" data-rsi-evo-trend-section="">
            <div className="rsi-evo-subhead">
              <h3>近 6 个月研究演进趋势</h3>
              <span className="rsi-evo-meta rsi-evo-num-inline">
                批准率 {formatRatePct(progress?.approval_rate)} · 改进草稿 {formatCount(progress?.improved_drafts)}
              </span>
            </div>

            {maturity === 'insufficient_history' || trendRows.length === 0 ? (
              <p className="rsi-evo-honest-note" data-rsi-evo-insufficient-note="">
                样本积累中：完成至少 2 份研究草稿或沉淀 1 项可复用资产后展示纵向趋势，分母为零的指标保持 -- 不伪造。
              </p>
            ) : (
              <div className="rsi-evo-table-scroll">
                <table className="rsi-evo-table" data-rsi-evo-trend-table="">
                  <thead>
                    <tr>
                      <th>月份</th>
                      <th className="rsi-evo-num">触达草稿</th>
                      <th className="rsi-evo-num">复现运行</th>
                      <th className="rsi-evo-num">批准</th>
                      <th className="rsi-evo-num">沉淀组件</th>
                      <th>活跃度</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trendRows.map((row) => (
                      <tr key={row.month}>
                        <td className="rsi-evo-num-inline">{row.month}</td>
                        <td className="rsi-evo-num">{formatCount(row.drafts_touched)}</td>
                        <td className="rsi-evo-num">{formatCount(row.reproductions_run)}</td>
                        <td className="rsi-evo-num">{formatCount(row.approvals)}</td>
                        <td className="rsi-evo-num">{formatCount(row.components_distilled)}</td>
                        <td>
                          <div
                            className="rsi-evo-trend-bar-track"
                            aria-label={`${row.month} 活跃 ${row.activityTotal}`}
                          >
                            <span
                              className="rsi-evo-trend-bar-fill"
                              style={{ transform: `scaleX(${row.barScale})` }}
                            />
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Pure-Text Underline Filter Tabs (T2) */}
          <div className="rsi-evo-section" data-rsi-evo-catalog-section="">
            <div className="rsi-evo-tabs" role="tablist" aria-label="组件类型筛选">
              {EVOLUTION_KIND_TABS.map((tab) => {
                const count =
                  tab.key === 'all'
                    ? allComponents.length
                    : (summary?.countsByKind[tab.key] ?? 0);
                return (
                  <button
                    key={tab.key}
                    type="button"
                    role="tab"
                    className="rsi-evo-tab"
                    aria-selected={activeKind === tab.key}
                    data-rsi-evo-tab={tab.key}
                    onClick={() => setActiveKind(tab.key)}
                  >
                    <span>{tab.label}</span>
                    <span className="rsi-evo-tab-count">{count}</span>
                  </button>
                );
              })}
            </div>

            {/* Borderless L2 Component Catalog Table */}
            {filteredComponents.length === 0 ? (
              <StateView
                variant="empty"
                title={activeKind === 'all' ? '暂无沉淀的研究资产' : '该分类下暂无组件'}
              >
                完成草稿的原文核验、策略复现或单因子改进后，点击「从当前草稿沉淀」即可提取带溯源的可复用资产。
              </StateView>
            ) : (
              <div className="rsi-evo-table-scroll">
                <table className="rsi-evo-table" data-rsi-evo-catalog-table="">
                  <thead>
                    <tr>
                      <th>组件</th>
                      <th>类型</th>
                      <th>状态</th>
                      <th>来源与模板</th>
                      <th className="rsi-evo-num">复用</th>
                      <th className="rsi-evo-actions-col">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredComponents.map((comp) => {
                      const rowActions = nextLifecycleActions(comp, currentDraftId);
                      const busy = mutatingId === comp.component_id;
                      return (
                        <tr key={comp.component_id} data-rsi-evo-row={comp.component_id}>
                          <td>
                            <div className="rsi-evo-comp-cell">
                              <span
                                className="rsi-evo-comp-title"
                                data-tooltip={comp.title}
                              >
                                {comp.title}
                              </span>
                              <span
                                className="rsi-evo-comp-summary"
                                data-tooltip={comp.summary}
                              >
                                {comp.summary}
                              </span>
                            </div>
                          </td>
                          <td>{EVOLUTION_KIND_LABELS[comp.kind] || comp.kind}</td>
                          <td>
                            <Badge tone={LIFECYCLE_TONES[comp.lifecycle]} size="sm">
                              {LIFECYCLE_LABELS[comp.lifecycle] || comp.lifecycle}
                            </Badge>
                          </td>
                          <td>
                            <div className="rsi-evo-provenance">
                              <span
                                className="rsi-evo-mono rsi-evo-ellipsis"
                                data-tooltip={comp.source_draft_id}
                              >
                                {comp.source_draft_id}
                              </span>
                              <span
                                className="rsi-evo-mono rsi-evo-ellipsis"
                                data-tooltip={comp.template_id || '--'}
                              >
                                {comp.template_id || '--'}
                              </span>
                            </div>
                          </td>
                          <td className="rsi-evo-num">{formatCount(comp.adoption_count)}</td>
                          <td className="rsi-evo-actions-col">
                            <div className="rsi-evo-row-actions">
                              {rowActions.length === 0 ? (
                                <span className="rsi-evo-meta">--</span>
                              ) : (
                                rowActions.map((spec) => (
                                  <Button
                                    key={spec.key}
                                    variant={spec.key === 'retire' ? 'danger' : 'ghost'}
                                    size="sm"
                                    disabled={busy}
                                    pending={busy}
                                    data-rsi-evo-action={`${comp.component_id}:${spec.key}`}
                                    onClick={() => {
                                      void handleLifecycleAction(comp, spec);
                                    }}
                                  >
                                    {spec.label}
                                  </Button>
                                ))
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
