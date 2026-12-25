import { useCallback, useEffect, useState } from 'react';
import { withBase } from '../AccountHistoryWorkspace';
import {
  Badge,
  Button,
  Field,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  type Tone,
} from '../components';
import { DataTable, type DataTableRow } from '../workspace-utils';

export const ANALYTICS_MAX_PAYLOAD_BYTES = 64 * 1024;
export const ANALYTICS_USER_ACTION_HEADER = 'X-Research-User-Action';
export const ANALYTICS_USER_ACTION_VALUE = '?1';

export interface MetricContract {
  metric_id: string;
  version: string;
  name: string;
  category: string;
  subjects: string[];
  scenarios: string[];
  unit: string;
  inputs: string[];
  formula: string;
  window: string;
  limitations: string;
}

export interface AnalyticsCallResult {
  ok: boolean;
  status: number;
  data?: Record<string, unknown>;
  error?: string;
}

export type AnalyticsToolKey =
  | 'splits'
  | 'compare'
  | 'series-changes'
  | 'factors/review'
  | 'impact'
  | 'scores/trace'
  | 'scores/replay'
  | 'nav-history/drawdown'
  | 'trials/audit'
  | 'roe/trace';

export interface AnalyticsToolSpec {
  key: AnalyticsToolKey;
  group: 'comparison' | 'factors_splits' | 'scores_impact' | 'nav_trials_roe';
  title: string;
  endpoint: string;
  description: string;
  template: Record<string, unknown>;
}

export const ANALYTICS_TOOLS: readonly AnalyticsToolSpec[] = [
  {
    key: 'compare',
    group: 'comparison',
    title: '跨源口径对照',
    endpoint: '/api/research/analytics/compare',
    description: '在统一作用域下核验两条观测值的来源/口径兼容性并计算精确差值 (right - left)。',
    template: {
      scope: 'workspace:research',
      left: {
        key: {
          scope: 'workspace:research',
          subject: '600519.SH',
          metric: 'roe',
          source_kind: 'disclosed',
          source: 'cninfo',
          formula_version: null,
        },
        period: '2025Q4',
        definition: 'weighted_roe',
        unit: 'ratio',
        value: '0.3470',
        evidence: {
          revision: 'rev-1',
          published_at: '2026-04-02T00:00:00Z',
          known_at: '2026-04-02T08:00:00Z',
        },
        historical_vintage: true,
      },
      right: {
        key: {
          scope: 'workspace:research',
          subject: '600519.SH',
          metric: 'roe',
          source_kind: 'computed',
          source: 'analytics',
          formula_version: 'v1',
        },
        period: '2025Q4',
        definition: 'weighted_roe',
        unit: 'ratio',
        value: '0.3452',
        evidence: {
          revision: 'rev-1',
          published_at: '2026-04-02T00:00:00Z',
          known_at: '2026-04-02T08:00:00Z',
        },
        historical_vintage: true,
      },
    },
  },
  {
    key: 'series-changes',
    group: 'comparison',
    title: '时间序列口径变更检测',
    endpoint: '/api/research/analytics/series-changes',
    description: '检测同一标的指标时间序列中来源、定义、单位或公式版本切换点，避免口径静默漂移。',
    template: {
      scope: 'workspace:research',
      rows: [
        {
          key: {
            scope: 'workspace:research',
            subject: '600519.SH',
            metric: 'roe',
            source_kind: 'vendor',
            source: 'vendor_a',
            formula_version: 'v1',
          },
          period: '2024Q4',
          definition: 'avg_roe',
          unit: 'ratio',
          value: '0.3310',
          evidence: {
            revision: 'rev-2024',
            published_at: '2025-04-01T00:00:00Z',
            known_at: '2025-04-01T08:00:00Z',
          },
          historical_vintage: true,
        },
        {
          key: {
            scope: 'workspace:research',
            subject: '600519.SH',
            metric: 'roe',
            source_kind: 'computed',
            source: 'analytics',
            formula_version: 'v2',
          },
          period: '2025Q4',
          definition: 'ttm_roe',
          unit: 'ratio',
          value: '0.3452',
          evidence: {
            revision: 'rev-2025',
            published_at: '2026-04-01T00:00:00Z',
            known_at: '2026-04-01T08:00:00Z',
          },
          historical_vintage: true,
        },
      ],
    },
  },
  {
    key: 'splits',
    group: 'factors_splits',
    title: '样本切分与防泄漏校验',
    endpoint: '/api/research/analytics/splits',
    description: '按信号时点与结果可得时钟切分训练/验证/留出集，显式剔除存在未来信息泄漏的样本。',
    template: {
      validation_at: '2025-06-01T00:00:00Z',
      holdout_at: '2025-10-01T00:00:00Z',
      as_of: '2026-01-15T00:00:00Z',
      rows: [
        {
          reference: 'sample-train-1',
          signal_at: '2025-02-01T00:00:00Z',
          latest_input_at: '2025-01-31T00:00:00Z',
          outcome_end: '2025-04-01T00:00:00Z',
          outcome_known_at: '2025-04-02T00:00:00Z',
        },
        {
          reference: 'sample-val-1',
          signal_at: '2025-07-01T00:00:00Z',
          latest_input_at: '2025-06-30T00:00:00Z',
          outcome_end: '2025-08-15T00:00:00Z',
          outcome_known_at: '2025-08-16T00:00:00Z',
        },
        {
          reference: 'sample-holdout-1',
          signal_at: '2025-11-01T00:00:00Z',
          latest_input_at: '2025-10-31T00:00:00Z',
          outcome_end: '2025-12-15T00:00:00Z',
          outcome_known_at: '2025-12-16T00:00:00Z',
        },
      ],
    },
  },
  {
    key: 'factors/review',
    group: 'factors_splits',
    title: '单期截面因子检验',
    endpoint: '/api/research/analytics/factors/review',
    description: '在统一信号时点与评估时点检验截面因子 IC、Rank IC、样本覆盖率与剔除原因。',
    template: {
      definition: {
        factor_id: 'quality.roe_ttm',
        name: '滚动 ROE',
        category: 'quality',
        direction: 'positive',
        version: 'v1',
        horizon_days: 20,
      },
      purpose: 'forward_return',
      sample_version: 'csi300-2026-01',
      signal_at: '2026-01-05T00:00:00Z',
      evaluated_at: '2026-02-10T00:00:00Z',
      rows: [
        {
          subject: '600519.SH',
          value: 0.34,
          available_at: '2026-01-04T00:00:00Z',
          target: 0.06,
          target_start: '2026-01-06T00:00:00Z',
          target_end: '2026-02-05T00:00:00Z',
          target_known_at: '2026-02-06T00:00:00Z',
        },
        {
          subject: '000858.SZ',
          value: 0.24,
          available_at: '2026-01-04T00:00:00Z',
          target: 0.03,
          target_start: '2026-01-06T00:00:00Z',
          target_end: '2026-02-05T00:00:00Z',
          target_known_at: '2026-02-06T00:00:00Z',
        },
        {
          subject: '601318.SH',
          value: 0.14,
          available_at: '2026-01-04T00:00:00Z',
          target: -0.01,
          target_start: '2026-01-06T00:00:00Z',
          target_end: '2026-02-05T00:00:00Z',
          target_known_at: '2026-02-06T00:00:00Z',
        },
      ],
    },
  },
  {
    key: 'scores/trace',
    group: 'scores_impact',
    title: '评分冻结与追踪 (ScoreTrace)',
    endpoint: '/api/research/analytics/scores/trace',
    description: '冻结评分方法、权重与观测输入，输出可确定性验签重放的 ScoreTrace 指纹。',
    template: {
      scope: 'workspace:research',
      preview: {
        subject: '600519.SH',
        subject_type: 'company',
        method_id: 'quality_core',
        version: 'v1',
        methods: [
          {
            method_id: 'quality_core',
            version: 'v1',
            dimension: '盈利质量',
            applies_to: 'company',
            missing: 'require_all',
            limitations: '仅用于单期请求内试算，不构成样本外收益证明',
            components: [
              {
                metric_id: 'parent_net_profit_ttm_over_mean_parent_equity',
                metric_version: 'v1',
                unit: 'ratio',
                weight: 1.0,
                lower: 0.0,
                upper: 0.5,
                direction: 'higher',
              },
            ],
          },
        ],
        current: {
          period: '2025Q4',
          observations: [
            {
              metric_id: 'parent_net_profit_ttm_over_mean_parent_equity',
              metric_version: 'v1',
              unit: 'ratio',
              value: 0.34,
              source_ref: 'filing:2025Q4',
              input_version: 'rev-1',
            },
          ],
        },
      },
    },
  },
  {
    key: 'scores/replay',
    group: 'scores_impact',
    title: '评分确定性重放验签',
    endpoint: '/api/research/analytics/scores/replay',
    description: '校验冻结 ScoreTrace 摘要、实现哈希与授权作用域，确认重放结果与原始评分严格一致。',
    template: {
      scope: 'workspace:research',
      trace_scope: 'workspace:research',
      request: '{}',
      result: '{}',
      implementation: '0000000000000000000000000000000000000000000000000000000000000000',
      digest: '0000000000000000000000000000000000000000000000000000000000000000',
    },
  },
  {
    key: 'impact',
    group: 'scores_impact',
    title: '修订影响与重算拓扑规划',
    endpoint: '/api/research/analytics/impact',
    description: '根据显式指标依赖 DAG 规划数据修订后的最小重算顺序（只读规划，不落盘改数）。',
    template: {
      context: {
        scope: 'workspace:research',
        as_of: '2026-04-10T00:00:00Z',
        universe: 'cn_a_all',
        snapshot: 'snap-2026-04-10',
      },
      graph: [
        {
          node: {
            context: {
              scope: 'workspace:research',
              as_of: '2026-04-10T00:00:00Z',
              universe: 'cn_a_all',
              snapshot: 'snap-2026-04-10',
            },
            key: {
              subject: '600519.SH',
              period: '2025Q4',
              operation: 'quality_score',
              version: 'v1',
              basis: 'consolidated',
              parameters: {},
            },
          },
          depends_on: [
            {
              context: {
                scope: 'workspace:research',
                as_of: '2026-04-10T00:00:00Z',
                universe: 'cn_a_all',
                snapshot: 'snap-2026-04-10',
              },
              key: {
                subject: '600519.SH',
                period: '2025Q4',
                operation: 'roe_ttm',
                version: 'v1',
                basis: 'consolidated',
                parameters: {},
              },
            },
          ],
        },
        {
          node: {
            context: {
              scope: 'workspace:research',
              as_of: '2026-04-10T00:00:00Z',
              universe: 'cn_a_all',
              snapshot: 'snap-2026-04-10',
            },
            key: {
              subject: '600519.SH',
              period: '2025Q4',
              operation: 'roe_ttm',
              version: 'v1',
              basis: 'consolidated',
              parameters: {},
            },
          },
          depends_on: [],
        },
      ],
      changed: [
        {
          context: {
            scope: 'workspace:research',
            as_of: '2026-04-10T00:00:00Z',
            universe: 'cn_a_all',
            snapshot: 'snap-2026-04-10',
          },
          key: {
            subject: '600519.SH',
            period: '2025Q4',
            operation: 'roe_ttm',
            version: 'v1',
            basis: 'consolidated',
            parameters: {},
          },
        },
      ],
    },
  },
  {
    key: 'nav-history/drawdown',
    group: 'nav_trials_roe',
    title: '历史净值最大回撤追踪',
    endpoint: '/api/research/analytics/nav-history/drawdown',
    description: '按系统可得时钟筛选历史净值版本，区分负回撤比率 (signed_ratio) 与正损失幅度 (loss_ratio)。',
    template: {
      scope: 'workspace:research',
      key: {
        scope: 'workspace:research',
        subject: 'PORTFOLIO_A',
        metric: 'nav',
        source_kind: 'computed',
        source: 'analytics',
        formula_version: 'v1',
      },
      basis: 'net_of_fee',
      currency: 'CNY',
      window: ['2026-01-02T00:00:00Z', '2026-01-03T00:00:00Z'],
      prior: '2026-01-01T00:00:00Z',
      as_of: '2026-01-10T00:00:00Z',
      version: '1.0.0',
      rows: [
        {
          key: {
            scope: 'workspace:research',
            subject: 'PORTFOLIO_A',
            metric: 'nav',
            source_kind: 'computed',
            source: 'analytics',
            formula_version: 'v1',
          },
          period: '2026-01-01T00:00:00Z',
          definition: 'net_of_fee',
          unit: 'CNY',
          value: '100',
          evidence: {
            revision: 'r1',
            published_at: '2026-01-01T16:00:00Z',
            known_at: '2026-01-01T16:00:00Z',
          },
          historical_vintage: true,
        },
        {
          key: {
            scope: 'workspace:research',
            subject: 'PORTFOLIO_A',
            metric: 'nav',
            source_kind: 'computed',
            source: 'analytics',
            formula_version: 'v1',
          },
          period: '2026-01-02T00:00:00Z',
          definition: 'net_of_fee',
          unit: 'CNY',
          value: '80',
          evidence: {
            revision: 'r1',
            published_at: '2026-01-02T16:00:00Z',
            known_at: '2026-01-02T16:00:00Z',
          },
          historical_vintage: true,
        },
        {
          key: {
            scope: 'workspace:research',
            subject: 'PORTFOLIO_A',
            metric: 'nav',
            source_kind: 'computed',
            source: 'analytics',
            formula_version: 'v1',
          },
          period: '2026-01-03T00:00:00Z',
          definition: 'net_of_fee',
          unit: 'CNY',
          value: '90',
          evidence: {
            revision: 'r1',
            published_at: '2026-01-03T16:00:00Z',
            known_at: '2026-01-03T16:00:00Z',
          },
          historical_vintage: true,
        },
      ],
    },
  },
  {
    key: 'trials/audit',
    group: 'nav_trials_roe',
    title: '试验族与留出集复用审计',
    endpoint: '/api/research/analytics/trials/audit',
    description: '对照冻结试验族清单核查遗漏试验、计划外尝试与留出集重复消耗（防数据窥探）。',
    template: {
      scope: 'workspace:research',
      family: 'quality_v1_sweep',
      expected: ['trial-1', 'trial-2'],
      records: [
        {
          scope: 'workspace:research',
          family: 'quality_v1_sweep',
          reference: 'trial-1',
          parameters: { lookback: '5y' },
          benchmark: '000300.SH',
          cost_model: 'cn_a_15bps',
          outcome: 'selected',
          summary: '样本内与验证集夏普达标',
          reason: '验证通过',
          holdout_uses: ['holdout-2025'],
        },
        {
          scope: 'workspace:research',
          family: 'quality_v1_sweep',
          reference: 'trial-2',
          parameters: { lookback: '3y' },
          benchmark: '000300.SH',
          cost_model: 'cn_a_15bps',
          outcome: 'eliminated',
          summary: '换手偏高被淘汰',
          reason: '成本后回撤偏大',
          holdout_uses: [],
        },
      ],
    },
  },
  {
    key: 'roe/trace',
    group: 'nav_trials_roe',
    title: '合并归母滚动 TTM ROE 追踪',
    endpoint: '/api/research/analytics/roe/trace',
    description: '按合并报表修订窗口运行滚动归母 TTM ROE 计算并返回可重放输入指纹。',
    template: {
      definition: 'parent_net_profit_ttm_over_mean_parent_equity.v1',
      period: '2025-12-31',
      as_of: '2026-04-30T00:00:00Z',
      rows: [
        {
          scope: 'workspace:research',
          subject: '600519.SH',
          source: 'cninfo',
          version_id: 'v-2024-annual',
          business_date: '2024-12-31',
          metric_key: 'parent_equity',
          value_num: '220000000000',
          currency: 'CNY',
          unit_scale: '1',
          statement_basis: 'consolidated',
          published_at: '2025-04-02T00:00:00Z',
          known_at: '2025-04-02T08:00:00Z',
        },
        {
          scope: 'workspace:research',
          subject: '600519.SH',
          source: 'cninfo',
          version_id: 'v-2025-annual',
          business_date: '2025-12-31',
          metric_key: 'parent_equity',
          value_num: '250000000000',
          currency: 'CNY',
          unit_scale: '1',
          statement_basis: 'consolidated',
          published_at: '2026-04-02T00:00:00Z',
          known_at: '2026-04-02T08:00:00Z',
        },
        {
          scope: 'workspace:research',
          subject: '600519.SH',
          source: 'cninfo',
          version_id: 'v-2025-annual',
          business_date: '2025-12-31',
          metric_key: 'parent_net_profit_ytd',
          value_num: '86000000000',
          currency: 'CNY',
          unit_scale: '1',
          statement_basis: 'consolidated',
          published_at: '2026-04-02T00:00:00Z',
          known_at: '2026-04-02T08:00:00Z',
        },
      ],
    },
  },
];

export async function postAnalyticsEndpoint(
  endpoint: string,
  payloadText: string,
  userId: string,
): Promise<AnalyticsCallResult> {
  if (!/^\/api\/research\/analytics\/[a-z0-9/_-]+$/.test(endpoint)) {
    return { ok: false, status: 400, error: '分析接口路径无效' };
  }
  const encodedLength = new TextEncoder().encode(payloadText).length;
  if (encodedLength > ANALYTICS_MAX_PAYLOAD_BYTES) {
    return {
      ok: false,
      status: 413,
      error: `请求体 (${encodedLength} B) 超出 64 KiB 上限，请精简样本数量后再执行。`,
    };
  }
  try {
    JSON.parse(payloadText);
  } catch {
    return { ok: false, status: 400, error: '请求 JSON 格式无效，请检查语法后再执行。' };
  }
  try {
    const response = await fetch(withBase(endpoint), {
      method: 'POST',
      credentials: 'same-origin',
      redirect: 'error',
      cache: 'no-store',
      headers: {
        'Content-Type': 'application/json',
        [ANALYTICS_USER_ACTION_HEADER]: ANALYTICS_USER_ACTION_VALUE,
        'X-RWB-Page-User': userId,
      },
      body: payloadText,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const msg =
        typeof data?.error?.message === 'string'
          ? `${data.error.message} (${data.error.code || response.status})`
          : `请求返回 HTTP ${response.status}`;
      return { ok: false, status: response.status, error: msg, data };
    }
    return { ok: true, status: response.status, data };
  } catch {
    return { ok: false, status: 0, error: '分析接口请求失败，请检查服务端运行状态后重试。' };
  }
}

export interface AnalyticsManagementPanelProps {
  userId: string;
}

export function AnalyticsManagementPanel({ userId }: AnalyticsManagementPanelProps) {
  const [subTab, setSubTab] = useState<
    'catalog' | 'comparison' | 'factors_splits' | 'scores_impact' | 'nav_trials_roe'
  >('catalog');

  // Built-in metric catalog & exact version resolution
  const [metrics, setMetrics] = useState<MetricContract[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [lookupId, setLookupId] = useState('risk.max_drawdown');
  const [lookupVersion, setLookupVersion] = useState('1.0.0');
  const [lookupPending, setLookupPending] = useState(false);
  const [lookupResult, setLookupResult] = useState<MetricContract | null>(null);
  const [lookupError, setLookupError] = useState('');

  // Interactive POST workbench states keyed by tool key
  const [payloadDrafts, setPayloadDrafts] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const tool of ANALYTICS_TOOLS) {
      initial[tool.key] = JSON.stringify(tool.template, null, 2);
    }
    return initial;
  });
  const [toolPending, setToolPending] = useState<Record<string, boolean>>({});
  const [toolResults, setToolResults] = useState<Record<string, AnalyticsCallResult>>({});

  const loadCatalog = useCallback(async () => {
    setCatalogLoading(true);
    setCatalogError('');
    try {
      const response = await fetch(withBase('/api/research/analytics/metrics'), {
        method: 'GET',
        credentials: 'same-origin',
        redirect: 'error',
        cache: 'no-store',
        headers: { 'X-RWB-Page-User': userId },
      });
      if (!response.ok) {
        setCatalogError(`指标目录读取失败 (HTTP ${response.status})`);
        setMetrics([]);
        return;
      }
      const data = await response.json();
      setMetrics(Array.isArray(data) ? (data as MetricContract[]) : []);
    } catch {
      setCatalogError('指标目录请求失败，请稍后重试');
      setMetrics([]);
    } finally {
      setCatalogLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  const inspectMetricVersion = async (metricId = lookupId, version = lookupVersion) => {
    const id = metricId.trim();
    const ver = version.trim();
    if (!id || !ver) {
      setLookupError('必须同时提供指标标识 (metric_id) 与显式版本号 (version)，绝不隐式推断最新版。');
      return;
    }
    setLookupPending(true);
    setLookupError('');
    try {
      const url = withBase(
        `/api/research/analytics/metrics/${encodeURIComponent(id)}?version=${encodeURIComponent(ver)}`,
      );
      const response = await fetch(url, {
        method: 'GET',
        credentials: 'same-origin',
        redirect: 'error',
        cache: 'no-store',
        headers: { 'X-RWB-Page-User': userId },
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setLookupResult(null);
        setLookupError(
          typeof data?.error?.message === 'string'
            ? `${data.error.message} (${data.error.code || response.status})`
            : `未找到指定版本 (${response.status})`,
        );
        return;
      }
      setLookupResult(data as MetricContract);
    } catch {
      setLookupResult(null);
      setLookupError('查询指标精确版本契约失败');
    } finally {
      setLookupPending(false);
    }
  };

  const executeTool = async (spec: AnalyticsToolSpec) => {
    const raw = payloadDrafts[spec.key] ?? JSON.stringify(spec.template, null, 2);
    setToolPending(prev => ({ ...prev, [spec.key]: true }));
    const result = await postAnalyticsEndpoint(spec.endpoint, raw, userId);
    setToolPending(prev => ({ ...prev, [spec.key]: false }));
    setToolResults(prev => ({ ...prev, [spec.key]: result }));

    // Convenience lineage bridge: when /scores/trace succeeds, prefill /scores/replay payload
    if (spec.key === 'scores/trace' && result.ok && result.data) {
      const trace = result.data;
      if (
        typeof trace.scope === 'string' &&
        typeof trace.request === 'string' &&
        typeof trace.result === 'string' &&
        typeof trace.implementation === 'string' &&
        typeof trace.digest === 'string'
      ) {
        setPayloadDrafts(prev => ({
          ...prev,
          'scores/replay': JSON.stringify(
            {
              scope: trace.scope,
              trace_scope: trace.scope,
              request: trace.request,
              result: trace.result,
              implementation: trace.implementation,
              digest: trace.digest,
            },
            null,
            2,
          ),
        }));
      }
    }
  };

  const catalogRows: DataTableRow[] = metrics.map(m => ({
    id: `${m.metric_id}@${m.version}`,
    cells: {
      指标标识: (
        <div className="rwb-mgmt-head-copy">
          <strong className="rwb-mgmt-num">{m.metric_id}</strong>
          <span className="rwb-mgmt-note">{m.name}</span>
        </div>
      ),
      版本与单位: `${m.version} · ${m.unit}`,
      分类与场景: `${m.category} · ${m.scenarios.join(' / ')}`,
      公式定义: m.formula,
      操作: (
        <Button
          size="sm"
          variant="secondary"
          data-inspect-metric={`${m.metric_id}@${m.version}`}
          onClick={() => {
            setLookupId(m.metric_id);
            setLookupVersion(m.version);
            void inspectMetricVersion(m.metric_id, m.version);
          }}
        >
          查契约
        </Button>
      ),
    },
  }));

  const visibleTools = ANALYTICS_TOOLS.filter(t => t.group === subTab);

  return (
    <section
      className="rwb-mgmt-section"
      aria-label="Analytics 指标契约、公式与试验审计中心"
      data-panel="analytics-management"
    >
      <div className="rwb-mgmt-head">
        <div className="rwb-mgmt-head-copy">
          <h3 className="rwb-mgmt-title">Analytics 指标契约与计算审计（R22 / R22.5）</h3>
          <p className="rwb-mgmt-subtitle">
            直连 /api/research/analytics/* 全量 12 项生产接口；所有 POST 试算与审计均需用户显式点击执行，自动携带 X-Research-User-Action: ?1 并守卫 64 KiB 上限。
          </p>
        </div>
        <div className="rwb-mgmt-actions">
          <RefreshButton loading={catalogLoading} onClick={() => void loadCatalog()} />
        </div>
      </div>

      <SegmentedControl
        label="Analytics 工作区模块"
        hideLegend
        size="sm"
        value={subTab}
        onChange={next =>
          setSubTab(
            next as
              | 'catalog'
              | 'comparison'
              | 'factors_splits'
              | 'scores_impact'
              | 'nav_trials_roe',
          )
        }
        options={[
          { value: 'catalog', label: '指标契约目录', badge: metrics.length },
          { value: 'comparison', label: '口径对照 / 序列变更' },
          { value: 'factors_splits', label: '样本切分 / 因子检验' },
          { value: 'scores_impact', label: '评分重放 / 依赖影响' },
          { value: 'nav_trials_roe', label: '回撤 / 试验审计 / ROE' },
        ]}
      />

      {subTab === 'catalog' ? (
        <div className="rwb-mgmt-section" data-analytics-subtab="catalog">
          {catalogError ? <StatusBanner tone="warning">{catalogError}</StatusBanner> : null}
          {catalogLoading && metrics.length === 0 ? (
            <StateView variant="loading" title="正在读取已注册指标契约" layout="table" />
          ) : (
            <DataTable
              ariaLabel="内置指标契约目录"
              caption="内置指标契约目录 (GET /api/research/analytics/metrics)"
              rows={catalogRows}
              emptyTitle="暂无已注册指标契约"
              columns={[
                { key: '指标标识', label: '指标标识', sortable: false },
                { key: '版本与单位', label: '版本 / 单位', sortable: false },
                { key: '分类与场景', label: '主分类 / 场景', sortable: false },
                { key: '公式定义', label: '公式说明', sortable: false },
                { key: '操作', label: '精确查版', sortable: false },
              ]}
            />
          )}

          <div className="rwb-mgmt-block" data-metric-version-lookup="">
            <div className="rwb-mgmt-block-head">
              <h4 className="rwb-mgmt-block-title">
                显式版本契约查询 (GET /api/research/analytics/metrics/{'{metric_id}'})
              </h4>
              <Badge tone="neutral">禁止隐式推断最新版</Badge>
            </div>
            <div className="rwb-mgmt-form-grid">
              <Field label="指标标识 (metric_id)">
                {attrs => (
                  <input
                    {...attrs}
                    className="rwb-mgmt-input"
                    value={lookupId}
                    onChange={e => setLookupId(e.target.value)}
                  />
                )}
              </Field>
              <Field label="显式版本号 (version)">
                {attrs => (
                  <input
                    {...attrs}
                    className="rwb-mgmt-input"
                    value={lookupVersion}
                    onChange={e => setLookupVersion(e.target.value)}
                  />
                )}
              </Field>
            </div>
            <div className="rwb-mgmt-actions">
              <Button
                variant="primary"
                size="sm"
                pending={lookupPending}
                data-metric-lookup-submit=""
                onClick={() => void inspectMetricVersion()}
              >
                查询契约
              </Button>
            </div>

            {lookupError ? <StatusBanner tone="warning">{lookupError}</StatusBanner> : null}

            {lookupResult ? (
              <div className="rwb-mgmt-meta-list" data-metric-lookup-result="">
                <div className="rwb-mgmt-meta-row">
                  <span className="rwb-mgmt-meta-key">指标与版本</span>
                  <span className="rwb-mgmt-meta-val">
                    {lookupResult.metric_id} @ {lookupResult.version}（{lookupResult.name}）
                  </span>
                </div>
                <div className="rwb-mgmt-meta-row">
                  <span className="rwb-mgmt-meta-key">必需输入字段</span>
                  <span className="rwb-mgmt-meta-val">{lookupResult.inputs.join(', ')}</span>
                </div>
                <div className="rwb-mgmt-meta-row">
                  <span className="rwb-mgmt-meta-key">计算公式</span>
                  <span className="rwb-mgmt-meta-val">{lookupResult.formula}</span>
                </div>
                <div className="rwb-mgmt-meta-row">
                  <span className="rwb-mgmt-meta-key">窗口与口径约束</span>
                  <span className="rwb-mgmt-meta-val">{lookupResult.window}</span>
                </div>
                <div className="rwb-mgmt-meta-row">
                  <span className="rwb-mgmt-meta-key">已知限制</span>
                  <span className="rwb-mgmt-meta-val">{lookupResult.limitations}</span>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="rwb-mgmt-section" data-analytics-subtab={subTab}>
          <StatusBanner tone="neutral" title="显式用户操作试算区">
            下方请求体为符合后端严格契约的请求模板，仅在您点击「执行检验」后发送 POST 请求（附带 X-Research-User-Action: ?1），不会自动触发计算或改写策略。
          </StatusBanner>
          {visibleTools.map(spec => {
            const pending = Boolean(toolPending[spec.key]);
            const result = toolResults[spec.key];
            const resultTone: Tone = result?.ok ? 'success' : 'danger';
            return (
              <div key={spec.key} className="rwb-mgmt-block" data-analytics-tool={spec.key}>
                <div className="rwb-mgmt-head">
                  <div className="rwb-mgmt-head-copy">
                    <h4 className="rwb-mgmt-block-title">{spec.title}</h4>
                    <p className="rwb-mgmt-subtitle">
                      <code>POST {spec.endpoint}</code> · {spec.description}
                    </p>
                  </div>
                  <div className="rwb-mgmt-actions">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() =>
                        setPayloadDrafts(prev => ({
                          ...prev,
                          [spec.key]: JSON.stringify(spec.template, null, 2),
                        }))
                      }
                    >
                      重置模板
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      pending={pending}
                      data-analytics-run={spec.key}
                      onClick={() => void executeTool(spec)}
                    >
                      执行检验
                    </Button>
                  </div>
                </div>

                <Field label={`${spec.title} JSON 请求体`}>
                  {attrs => (
                    <textarea
                      {...attrs}
                      className="rwb-mgmt-textarea"
                      value={payloadDrafts[spec.key] ?? ''}
                      onChange={e =>
                        setPayloadDrafts(prev => ({ ...prev, [spec.key]: e.target.value }))
                      }
                      spellCheck={false}
                    />
                  )}
                </Field>

                {result ? (
                  <div className="rwb-mgmt-section" data-analytics-result={spec.key}>
                    <div className="rwb-mgmt-head">
                      <Badge tone={resultTone}>
                        {result.ok ? `校验完成 (HTTP ${result.status})` : `执行失败 (${result.status || '网络错误'})`}
                      </Badge>
                      {spec.key === 'scores/trace' && result.ok ? (
                        <span className="rwb-mgmt-note">
                          已自动同步冻结 ScoreTrace 到下方「评分确定性重放验签」请求体。
                        </span>
                      ) : null}
                    </div>
                    {result.error ? (
                      <StatusBanner tone="danger">{result.error}</StatusBanner>
                    ) : null}
                    {result.data ? (
                      <pre className="rwb-mgmt-pre">
                        <code>{JSON.stringify(result.data, null, 2)}</code>
                      </pre>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
