import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  type Tone,
} from '../components';
import { withBase } from '../AccountHistoryWorkspace';

export interface RsiFrictionToolItem {
  tool_name: string;
  calls: number;
  violations: number;
  normalized: number;
  runtime_errors: number;
  empty_count: number;
  top_error_codes: string[];
}

export interface RsiAuditEntry {
  audit_id?: string;
  proposal_id?: string;
  action?: string;
  actor?: string;
  rationale?: string;
  created_at?: string;
  [key: string]: unknown;
}

export interface RsiStatusData {
  total_events: number;
  ok_count: number;
  normalized_count: number;
  violation_count: number;
  runtime_error_count: number;
  empty_count: number;
  friction_rate: number;
  active_rules_count: number;
  pending_proposals_count: number;
  rolled_back_count: number;
  top_friction_tools: RsiFrictionToolItem[];
  recent_audits?: RsiAuditEntry[];
}

export interface RsiVerificationSummary {
  passed: boolean;
  summary?: string;
  replayed_samples?: number;
  passed_samples?: number;
  checked_at?: string;
  checks?: Array<Record<string, unknown>>;
}

export interface RsiProposal {
  proposal_id: string;
  fingerprint: string;
  tool_name: string;
  kind:
    | 'alias_mapping'
    | 'drop_unknown_field'
    | 'instruction_note'
    | 'fallback_guidance'
    | 'source_route_hint'
    | string;
  risk_level: 'low' | 'medium' | 'high' | string;
  auto_eligible: boolean;
  status: 'pending' | 'verified' | 'active' | 'rejected' | 'rolled_back' | string;
  title: string;
  summary: string;
  patch: Record<string, unknown>;
  evidence_count: number;
  verification?: RsiVerificationSummary | null;
  created_at: string;
  updated_at: string;
  decided_by?: string;
  decided_at?: string;
  rationale?: string;
}

export interface RsiEvolutionPanelProps {
  /** Pre-seeded status snapshot for deterministic hydration or tests. */
  initialStatus?: RsiStatusData | null;
  /** Pre-seeded proposal list for deterministic hydration or tests. */
  initialProposals?: RsiProposal[];
  /** Current actor username used for evaluate/approve/reject/rollback requests. */
  actor?: string;
  /** Disable automatic fetch on mount (for deterministic unit tests). */
  disableAutoFetch?: boolean;
  /** Optional custom fetch implementation. */
  fetcher?: typeof fetch;
  /** Optional close callback when embedded inside DataHubCenterWorkspace. */
  onClose?: () => void;
  /** Optional callback whenever RSI status updates (e.g. to refresh header badge). */
  onStatusChange?: (status: RsiStatusData) => void;
}

type RsiProposalFilter = 'all' | 'pending' | 'active' | 'closed';

const EMPTY_STATUS: RsiStatusData = {
  total_events: 0,
  ok_count: 0,
  normalized_count: 0,
  violation_count: 0,
  runtime_error_count: 0,
  empty_count: 0,
  friction_rate: 0,
  active_rules_count: 0,
  pending_proposals_count: 0,
  rolled_back_count: 0,
  top_friction_tools: [],
  recent_audits: [],
};

const KIND_LABELS: Record<string, string> = {
  alias_mapping: '参数别名',
  drop_unknown_field: '忽略冗余字段',
  instruction_note: 'MCP 指令增补',
  fallback_guidance: '降级提示',
  source_route_hint: '路由建议',
};

const RISK_META: Record<string, { label: string; tone: Tone }> = {
  low: { label: '低风险·可自动', tone: 'info' },
  medium: { label: '中风险·需确认', tone: 'warning' },
  high: { label: '高风险·人工审', tone: 'danger' },
};

const STATUS_META: Record<string, { label: string; tone: Tone }> = {
  pending: { label: '待审批', tone: 'warning' },
  verified: { label: '待审批', tone: 'warning' },
  active: { label: '已生效', tone: 'success' },
  rolled_back: { label: '已回滚', tone: 'neutral' },
  rejected: { label: '已拒绝', tone: 'danger' },
};

function isPendingStatus(status: string): boolean {
  return status === 'pending' || status === 'verified';
}

function isClosedStatus(status: string): boolean {
  return status === 'rolled_back' || status === 'rejected';
}

function formatFrictionRate(rate: number | undefined): string {
  if (typeof rate !== 'number' || !Number.isFinite(rate)) return '0.0%';
  return `${(rate * 100).toFixed(1)}%`;
}

function formatPatchPreview(proposal: RsiProposal): string {
  const patch = proposal.patch || {};
  if (proposal.kind === 'alias_mapping' && patch.from_field && patch.to_field) {
    return `${String(patch.from_field)} → ${String(patch.to_field)}`;
  }
  if (proposal.kind === 'drop_unknown_field' && patch.field) {
    return `忽略字段：${String(patch.field)}`;
  }
  if (proposal.kind === 'instruction_note' && patch.note) {
    return String(patch.note);
  }
  if (proposal.kind === 'fallback_guidance' && patch.guidance) {
    return String(patch.guidance);
  }
  if (proposal.kind === 'source_route_hint' && patch.recommendation) {
    return String(patch.recommendation);
  }
  const keys = Object.keys(patch);
  if (keys.length === 0) return '';
  return keys.map((k) => `${k}=${String(patch[k])}`).join(' · ');
}

function buildVerificationText(verification?: RsiVerificationSummary | null): {
  text: string;
  state: 'passed' | 'failed' | 'pending';
} {
  if (!verification) {
    return { text: '沙箱验证：待回放验证', state: 'pending' };
  }
  const passedSamples =
    typeof verification.passed_samples === 'number' ? verification.passed_samples : 0;
  const replayedSamples =
    typeof verification.replayed_samples === 'number' ? verification.replayed_samples : 0;
  const suffix = verification.summary ? ` · ${verification.summary}` : '';
  if (verification.passed) {
    return {
      text: `沙箱验证通过：回放 ${passedSamples}/${replayedSamples} 条样本${suffix}`,
      state: 'passed',
    };
  }
  return {
    text: `沙箱验证未通过：回放 ${passedSamples}/${replayedSamples} 条样本${suffix}`,
    state: 'failed',
  };
}

function recomputeStatusCounts(
  current: RsiStatusData,
  nextProposals: RsiProposal[],
): RsiStatusData {
  return {
    ...current,
    active_rules_count: nextProposals.filter((p) => p.status === 'active').length,
    pending_proposals_count: nextProposals.filter((p) => isPendingStatus(p.status)).length,
    rolled_back_count: nextProposals.filter((p) => p.status === 'rolled_back').length,
  };
}

export function RsiEvolutionPanel({
  initialStatus,
  initialProposals,
  actor = 'user',
  disableAutoFetch = false,
  fetcher,
  onClose,
  onStatusChange,
}: RsiEvolutionPanelProps) {
  const [status, setStatus] = useState<RsiStatusData>(() => initialStatus ?? EMPTY_STATUS);
  const [proposals, setProposals] = useState<RsiProposal[]>(() => initialProposals ?? []);
  const [filter, setFilter] = useState<RsiProposalFilter>('all');
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const hasLoadedOnceRef = useRef(
    Boolean(initialStatus || (initialProposals && initialProposals.length > 0)),
  );
  const mountedRef = useRef(true);
  const statusRef = useRef(status);
  statusRef.current = status;
  const proposalsRef = useRef(proposals);
  proposalsRef.current = proposals;
  const onStatusChangeRef = useRef(onStatusChange);
  onStatusChangeRef.current = onStatusChange;
  const [busyAction, setBusyAction] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [noticeMsg, setNoticeMsg] = useState('');

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const getFetch = useCallback(() => {
    return (
      fetcher ||
      (typeof globalThis.fetch === 'function' ? globalThis.fetch.bind(globalThis) : null)
    );
  }, [fetcher]);

  const loadData = useCallback(
    async (isManualRefresh = false, signal?: AbortSignal) => {
      const fetchFn = getFetch();
      if (!fetchFn) return;
      if (hasLoadedOnceRef.current || isManualRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setErrorMsg('');
      try {
        const [statusRes, proposalsRes] = await Promise.all([
          fetchFn(withBase('/api/research/datahub/rsi/status'), {
            credentials: 'same-origin',
            cache: 'no-store',
            headers: { Accept: 'application/json' },
            signal,
          }),
          fetchFn(withBase('/api/research/datahub/rsi/proposals?limit=100'), {
            credentials: 'same-origin',
            cache: 'no-store',
            headers: { Accept: 'application/json' },
            signal,
          }),
        ]);
        if (!mountedRef.current || signal?.aborted) return;

        if (!statusRes.ok && !proposalsRes.ok) {
          setErrorMsg(`加载契约自进化状态失败（HTTP ${statusRes.status}）`);
          return;
        }

        if (statusRes.ok) {
          const statusPayload = (await statusRes.json().catch(() => null)) as RsiStatusData | null;
          if (!mountedRef.current || signal?.aborted) return;
          if (statusPayload && typeof statusPayload.total_events === 'number') {
            statusRef.current = statusPayload;
            setStatus(statusPayload);
            onStatusChangeRef.current?.(statusPayload);
          }
        }
        if (proposalsRes.ok) {
          const proposalsPayload = (await proposalsRes.json().catch(() => null)) as {
            items?: RsiProposal[];
          } | null;
          if (!mountedRef.current || signal?.aborted) return;
          if (proposalsPayload && Array.isArray(proposalsPayload.items)) {
            proposalsRef.current = proposalsPayload.items;
            setProposals(proposalsPayload.items);
          }
        }
        hasLoadedOnceRef.current = true;
      } catch (err) {
        if (!mountedRef.current || signal?.aborted) return;
        setErrorMsg(err instanceof Error ? err.message : '加载契约自进化数据失败');
      } finally {
        if (mountedRef.current && !signal?.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [getFetch],
  );

  useEffect(() => {
    if (disableAutoFetch) return;
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    void loadData(false, ctrl?.signal);
    return () => {
      ctrl?.abort();
    };
  }, [disableAutoFetch, loadData]);

  const postWrite = useCallback(
    async (
      path: string,
      bodyObj: Record<string, unknown>,
    ): Promise<Record<string, unknown> | null> => {
      const fetchFn = getFetch();
      if (!fetchFn) {
        setErrorMsg('当前环境不支持网络请求');
        return null;
      }
      try {
        const res = await fetchFn(withBase(path), {
          method: 'POST',
          credentials: 'same-origin',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'application/json',
            'X-Research-User-Action': '?1',
          },
          body: JSON.stringify(bodyObj),
        });
        const payload = (await res.json().catch(() => ({}))) as Record<string, unknown> & {
          error?: { code?: string; message?: string };
          detail?: string;
        };
        if (!mountedRef.current) return null;
        if (!res.ok) {
          const msg =
            payload.error?.message ||
            (typeof payload.detail === 'string' ? payload.detail : '') ||
            `操作未通过（HTTP ${res.status}）`;
          setErrorMsg(msg);
          return null;
        }
        return payload;
      } catch (err) {
        if (mountedRef.current) {
          setErrorMsg(err instanceof Error ? err.message : '网络请求失败，请稍后重试');
        }
        return null;
      }
    },
    [getFetch],
  );

  const handleEvaluate = useCallback(async () => {
    setBusyAction('evaluate');
    setErrorMsg('');
    setNoticeMsg('');
    try {
      const payload = await postWrite('/api/research/datahub/rsi/evaluate', {
        auto_apply_low_risk: true,
        min_occurrences: 2,
        actor: actor || 'user',
      });
      if (!payload || !mountedRef.current) return;
      const created =
        typeof payload.created_count === 'number'
          ? payload.created_count
          : Array.isArray(payload.created)
            ? payload.created.length
            : null;
      const activated =
        typeof payload.auto_activated_count === 'number'
          ? payload.auto_activated_count
          : Array.isArray(payload.auto_activated)
            ? payload.auto_activated.length
            : typeof payload.activated_count === 'number'
              ? payload.activated_count
              : Array.isArray(payload.activated)
                ? payload.activated.length
                : null;
      if (created !== null || activated !== null) {
        setNoticeMsg(
          `自进化诊断完成：新生成 ${created ?? 0} 条提案，自动生效 ${activated ?? 0} 条低风险规则。`,
        );
      } else {
        setNoticeMsg('已完成契约自进化诊断，正在同步最新状态与提案。');
      }
      if (!disableAutoFetch) {
        await loadData(true);
      } else {
        const nextStatus = payload.status as RsiStatusData | undefined;
        if (nextStatus && typeof nextStatus.total_events === 'number') {
          statusRef.current = nextStatus;
          setStatus(nextStatus);
          onStatusChange?.(nextStatus);
        }
        if (Array.isArray(payload.proposals)) {
          proposalsRef.current = payload.proposals as RsiProposal[];
          setProposals(payload.proposals as RsiProposal[]);
        }
      }
    } finally {
      if (mountedRef.current) {
        setBusyAction('');
      }
    }
  }, [actor, disableAutoFetch, loadData, onStatusChange, postWrite]);

  const handleProposalAction = useCallback(
    async (proposal: RsiProposal, action: 'approve' | 'reject' | 'rollback') => {
      const actionKey = `${action}:${proposal.proposal_id}`;
      setBusyAction(actionKey);
      setErrorMsg('');
      setNoticeMsg('');
      const rationaleMap: Record<'approve' | 'reject' | 'rollback', string> = {
        approve: '用户在 DataHub 契约自进化面板批准生效',
        reject: '用户在 DataHub 契约自进化面板拒绝该提案',
        rollback: '用户在 DataHub 契约自进化面板执行一键回滚',
      };
      const expectedStatusMap: Record<'approve' | 'reject' | 'rollback', string> = {
        approve: 'active',
        reject: 'rejected',
        rollback: 'rolled_back',
      };
      const verbMap: Record<'approve' | 'reject' | 'rollback', string> = {
        approve: '已批准生效',
        reject: '已拒绝',
        rollback: '已回滚失效',
      };
      try {
        const payload = await postWrite(
          `/api/research/datahub/rsi/proposals/${encodeURIComponent(proposal.proposal_id)}/${action}`,
          {
            actor: actor || 'user',
            rationale: rationaleMap[action],
          },
        );
        if (!payload || !mountedRef.current) return;
        const returnedProposal = (
          payload.proposal && typeof payload.proposal === 'object'
            ? payload.proposal
            : payload.proposal_id
              ? payload
              : null
        ) as RsiProposal | null;

        const nextProposal: RsiProposal = returnedProposal ?? {
          ...proposal,
          status: expectedStatusMap[action],
          decided_by: actor || 'user',
          rationale: rationaleMap[action],
        };

        const updatedList = proposalsRef.current.map((item) =>
          item.proposal_id === proposal.proposal_id ? nextProposal : item,
        );
        const nextStatus = recomputeStatusCounts(statusRef.current, updatedList);
        proposalsRef.current = updatedList;
        statusRef.current = nextStatus;
        setProposals(updatedList);
        setStatus(nextStatus);
        onStatusChange?.(nextStatus);

        setNoticeMsg(`提案 ${proposal.proposal_id}（${proposal.tool_name}）${verbMap[action]}。`);
        if (!disableAutoFetch) {
          await loadData(true);
        }
      } finally {
        if (mountedRef.current) {
          setBusyAction('');
        }
      }
    },
    [actor, disableAutoFetch, loadData, onStatusChange, postWrite],
  );

  const pendingCount = useMemo(
    () => proposals.filter((p) => isPendingStatus(p.status)).length,
    [proposals],
  );
  const activeCount = useMemo(
    () => proposals.filter((p) => p.status === 'active').length,
    [proposals],
  );
  const closedCount = useMemo(
    () => proposals.filter((p) => isClosedStatus(p.status)).length,
    [proposals],
  );

  const filteredProposals = useMemo(() => {
    if (filter === 'pending') return proposals.filter((p) => isPendingStatus(p.status));
    if (filter === 'active') return proposals.filter((p) => p.status === 'active');
    if (filter === 'closed') return proposals.filter((p) => isClosedStatus(p.status));
    return proposals;
  }, [filter, proposals]);

  const topFrictionTools = status.top_friction_tools || [];
  const frictionToneClass =
    status.friction_rate >= 0.2
      ? ' is-danger'
      : status.friction_rate >= 0.05
        ? ' is-warning'
        : '';

  return (
    <section
      className="rwb-dhc-section rwb-rsi-root"
      data-rsi-panel=""
      aria-label="契约自进化（RSI）"
    >
      <div className="rwb-dhc-section-head">
        <div className="rwb-dhc-head-copy">
          <p className="rwb-dhc-eyebrow">TOOL-CONTRACT SELF-EVOLUTION · RSI</p>
          <h3 className="rwb-dhc-title">契约自进化（RSI）</h3>
          <p className="rwb-dhc-subtitle">
            基于真实调用摩擦自动诊断、沙箱验证与热更新工具契约
          </p>
        </div>
        <div className="rwb-dhc-head-actions">
          <Button
            variant="primary"
            size="sm"
            pending={busyAction === 'evaluate'}
            onClick={() => void handleEvaluate()}
            data-rsi-evaluate=""
          >
            运行自进化诊断
          </Button>
          <RefreshButton
            size="sm"
            label="刷新"
            loadingLabel="刷新中…"
            loading={loading || refreshing}
            onClick={() => void loadData(true)}
            data-rsi-refresh=""
          />
          {onClose ? (
            <Button variant="ghost" size="sm" onClick={onClose} data-rsi-close="">
              收起
            </Button>
          ) : null}
        </div>
      </div>

      {errorMsg ? (
        <StatusBanner tone="danger" onDismiss={() => setErrorMsg('')} data-rsi-error="">
          {errorMsg}
        </StatusBanner>
      ) : null}

      {noticeMsg ? (
        <StatusBanner tone="success" onDismiss={() => setNoticeMsg('')} data-rsi-notice="">
          {noticeMsg}
        </StatusBanner>
      ) : null}

      {/* Flat 5-metric KPI band (zero vertical dividers per UI_STANDARDS) */}
      <div className="rwb-dhc-kpi-band rwb-rsi-kpi-band" data-rsi-kpis="">
        <div className="rwb-dhc-kpi" data-rsi-kpi="total_events">
          <span className="rwb-dhc-kpi-label">累计调用</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{status.total_events}</span>
        </div>
        <div className="rwb-dhc-kpi" data-rsi-kpi="normalized_count">
          <span className="rwb-dhc-kpi-label">自动归一化</span>
          <span
            className={`rwb-dhc-kpi-val rwb-dhc-num${status.normalized_count > 0 ? ' is-success' : ''}`}
          >
            {status.normalized_count}
          </span>
        </div>
        <div className="rwb-dhc-kpi" data-rsi-kpi="friction_rate">
          <span className="rwb-dhc-kpi-label">契约摩擦率</span>
          <span className={`rwb-dhc-kpi-val rwb-dhc-num${frictionToneClass}`}>
            {formatFrictionRate(status.friction_rate)}
          </span>
        </div>
        <div className="rwb-dhc-kpi" data-rsi-kpi="active_rules_count">
          <span className="rwb-dhc-kpi-label">生效自进化规则</span>
          <span
            className={`rwb-dhc-kpi-val rwb-dhc-num${status.active_rules_count > 0 ? ' is-success' : ''}`}
          >
            {status.active_rules_count}
          </span>
        </div>
        <div className="rwb-dhc-kpi" data-rsi-kpi="pending_proposals_count">
          <span className="rwb-dhc-kpi-label">待审批提案</span>
          <span
            className={`rwb-dhc-kpi-val rwb-dhc-num${status.pending_proposals_count > 0 ? ' is-warning' : ''}`}
          >
            {status.pending_proposals_count}
          </span>
        </div>
      </div>

      {loading && !hasLoadedOnceRef.current ? (
        <StateView variant="loading" layout="table" title="正在加载契约自进化状态…" />
      ) : (
        <div className="rwb-rsi-sections">
          {/* Section 1: High-friction tool leaderboard */}
          <section
            className="rwb-dhc-section"
            data-rsi-friction-section=""
            aria-label="高频摩擦工具榜"
          >
            <div className="rwb-dhc-section-head">
              <h4 className="rwb-dhc-section-title">
                <span>高频摩擦工具榜</span>
                <span className="rwb-dhc-section-meta rwb-dhc-num">
                  {topFrictionTools.length} 项
                </span>
              </h4>
            </div>

            {topFrictionTools.length === 0 ? (
              <StateView variant="empty" title="暂无工具调用摩擦记录" data-rsi-friction-empty="">
                暂无工具调用摩擦记录，FinGPT 或外部 MCP 调用 DataHub 后将自动汇总
              </StateView>
            ) : (
              <div className="rwb-dhc-table-scroll">
                <table className="rwb-dhc-table" data-rsi-friction-table="">
                  <thead>
                    <tr>
                      <th>工具</th>
                      <th className="is-num">调用</th>
                      <th className="is-num">自动修正</th>
                      <th className="is-num">违约/报错</th>
                      <th>高频错误码</th>
                    </tr>
                  </thead>
                  <tbody>
                    {topFrictionTools.map((tool) => {
                      const errTotal = (tool.violations || 0) + (tool.runtime_errors || 0);
                      const errTooltip = `违约 ${tool.violations || 0} · 报错 ${tool.runtime_errors || 0} · 空结果 ${tool.empty_count || 0}`;
                      return (
                        <tr key={tool.tool_name} data-rsi-friction-row={tool.tool_name}>
                          <td className="rwb-dhc-mono">{tool.tool_name}</td>
                          <td className="is-num">{tool.calls}</td>
                          <td className="is-num">{tool.normalized}</td>
                          <td
                            className={`is-num${errTotal > 0 ? ' rwb-rsi-num-warn' : ''}`}
                            data-tooltip={errTooltip}
                          >
                            {tool.violations} / {tool.runtime_errors}
                          </td>
                          <td>
                            {tool.top_error_codes && tool.top_error_codes.length > 0 ? (
                              <div className="rwb-rsi-code-list">
                                {tool.top_error_codes.map((code) => (
                                  <span key={code} className="rwb-rsi-code-chip">
                                    {code}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span className="rwb-dhc-subtitle">--</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Section 2: Self-evolution proposals & active rules */}
          <section
            className="rwb-dhc-section"
            data-rsi-proposals-section=""
            aria-label="自进化提案与规则"
          >
            <div className="rwb-dhc-section-head">
              <h4 className="rwb-dhc-section-title">
                <span>自进化提案与规则</span>
                <span className="rwb-dhc-section-meta rwb-dhc-num">
                  {filteredProposals.length} 条
                </span>
              </h4>
              <SegmentedControl
                label="筛选自进化提案"
                hideLegend
                size="sm"
                value={filter}
                onChange={(val) => setFilter(val as RsiProposalFilter)}
                options={[
                  { value: 'all', label: '全部', badge: proposals.length },
                  { value: 'pending', label: '待审批', badge: pendingCount },
                  { value: 'active', label: '已生效', badge: activeCount },
                  { value: 'closed', label: '已回滚或拒绝', badge: closedCount },
                ]}
              />
            </div>

            {filteredProposals.length === 0 ? (
              <StateView
                variant="empty"
                title={proposals.length === 0 ? '暂无自进化提案或规则' : '当前筛选下无匹配提案'}
                data-rsi-proposals-empty=""
              >
                {proposals.length === 0
                  ? '当工具调用累计出现重复摩擦后，点击「运行自进化诊断」即可自动合成并沙箱验证候选契约规则。'
                  : '切换上方状态筛选以查看其他自进化提案。'}
              </StateView>
            ) : (
              <div className="rwb-dhc-list" data-rsi-proposal-list="">
                {filteredProposals.map((proposal) => {
                  const kindLabel = KIND_LABELS[proposal.kind] || proposal.kind;
                  const riskMeta = RISK_META[proposal.risk_level] || {
                    label: proposal.risk_level,
                    tone: 'neutral' as Tone,
                  };
                  const statusMeta = STATUS_META[proposal.status] || {
                    label: proposal.status,
                    tone: 'neutral' as Tone,
                  };
                  const patchPreview = formatPatchPreview(proposal);
                  const verificationInfo = buildVerificationText(proposal.verification);
                  const canApproveOrReject = isPendingStatus(proposal.status);
                  const canRollback = proposal.status === 'active';

                  return (
                    <article
                      key={proposal.proposal_id}
                      className="rwb-dhc-list-row rwb-rsi-proposal-row"
                      data-rsi-proposal={proposal.proposal_id}
                      data-rsi-status={proposal.status}
                    >
                      <div className="rwb-dhc-list-copy">
                        <div className="rwb-dhc-list-head">
                          <span className="rwb-dhc-mono">{proposal.tool_name}</span>
                          <Badge tone="neutral" size="sm">
                            {kindLabel}
                          </Badge>
                          <Badge tone={riskMeta.tone} size="sm">
                            {riskMeta.label}
                          </Badge>
                          <Badge tone={statusMeta.tone} size="sm">
                            {statusMeta.label}
                          </Badge>
                          <span className="rwb-dhc-section-meta rwb-dhc-num">
                            命中 {proposal.evidence_count} 次
                          </span>
                        </div>

                        <div className="rwb-dhc-list-title">{proposal.title}</div>
                        <p className="rwb-dhc-list-desc">{proposal.summary}</p>

                        {patchPreview ? (
                          <div className="rwb-rsi-patch-preview" data-tooltip={patchPreview}>
                            {patchPreview}
                          </div>
                        ) : null}

                        <div
                          className={`rwb-rsi-verify-line${
                            verificationInfo.state === 'passed'
                              ? ' is-passed'
                              : verificationInfo.state === 'failed'
                                ? ' is-failed'
                                : ''
                          }`}
                          data-rsi-verification={proposal.proposal_id}
                        >
                          {verificationInfo.text}
                        </div>

                        {proposal.decided_by || proposal.rationale ? (
                          <div className="rwb-dhc-subtitle">
                            {proposal.decided_by ? `处置人：${proposal.decided_by}` : ''}
                            {proposal.decided_by && proposal.rationale ? ' · ' : ''}
                            {proposal.rationale || ''}
                          </div>
                        ) : null}
                      </div>

                      <div className="rwb-dhc-list-actions">
                        {canApproveOrReject ? (
                          <>
                            <Button
                              variant="primary"
                              size="sm"
                              pending={busyAction === `approve:${proposal.proposal_id}`}
                              disabled={Boolean(busyAction)}
                              onClick={() => void handleProposalAction(proposal, 'approve')}
                              data-rsi-approve={proposal.proposal_id}
                            >
                              批准生效
                            </Button>
                            <Button
                              variant="danger"
                              size="sm"
                              pending={busyAction === `reject:${proposal.proposal_id}`}
                              disabled={Boolean(busyAction)}
                              onClick={() => void handleProposalAction(proposal, 'reject')}
                              data-rsi-reject={proposal.proposal_id}
                            >
                              拒绝
                            </Button>
                          </>
                        ) : null}
                        {canRollback ? (
                          <Button
                            variant="danger"
                            size="sm"
                            pending={busyAction === `rollback:${proposal.proposal_id}`}
                            disabled={Boolean(busyAction)}
                            onClick={() => void handleProposalAction(proposal, 'rollback')}
                            data-rsi-rollback={proposal.proposal_id}
                          >
                            一键回滚
                          </Button>
                        ) : null}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      )}
    </section>
  );
}
