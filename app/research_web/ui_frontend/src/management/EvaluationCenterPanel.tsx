import { useEffect, useMemo, useState } from 'react';
import { withBase } from '../AccountHistoryWorkspace';
import {
  Badge,
  Button,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  type Tone,
} from '../components';
import { DataTable, type DataTableRow } from '../workspace-utils';
import {
  impactActions,
  impactReasonDisplay,
  impactStates,
  isDiagnostics,
  isImpact,
  isRow,
  isVersionsImpact,
  label,
  readSystemEndpoint,
  reference,
  unknown,
  unknownCausality,
  validCount,
  versionKinds,
  versionLockLabels,
  type Diagnostics,
  type Row,
  type VersionsImpact,
} from '../system-diagnostics';

export type EvaluationRole = 'researcher' | 'team_lead' | 'maintainer';

export interface ResearcherReviewItem {
  runId: string;
  stage: string;
  statusLabel: string;
  reasonText: string;
  causalityProven: boolean;
  originalDraftReadable: true;
  reviewNotice: string;
  actions: string[];
}

export interface RootCauseTodoGroup {
  rootCauseKey: string;
  rootCauseLabel: string;
  causalityProven: boolean;
  items: Array<{
    runId: string;
    stage: string;
    statusLabel: string;
    responsible: string;
    verified: boolean;
  }>;
  unresolvedCount: number;
}

export interface MaintainerEvidenceView {
  environment: string;
  serviceHealth: string;
  checkFirst: string[];
  unconfirmed: string[];
  failedSteps: Array<{
    runId: string;
    stage: string;
    status: string;
    reason: string;
    reportLinkVerified: string;
    deliveryAttempts: string;
  }>;
  suiteVersions: Array<{
    automationId: string;
    kind: string;
    lockedVersion: string;
    lock: string;
  }>;
}

export function resolveEffectiveEvaluationRole(
  requested: EvaluationRole,
  admin: boolean,
): { role: EvaluationRole; downgraded: boolean } {
  if (requested === 'maintainer' && !admin) {
    return { role: 'researcher', downgraded: true };
  }
  return { role: requested, downgraded: false };
}

export function projectEvaluationByRole(params: {
  tasks: Row[];
  verifiedMap: Record<string, boolean>;
  diagnostics?: Diagnostics | null;
  versions?: VersionsImpact | null;
  admin: boolean;
}): {
  researcherItems: ResearcherReviewItem[];
  leadGroups: RootCauseTodoGroup[];
  unresolvedReportCount: number;
  serviceRecovered: boolean;
  maintainerView: MaintainerEvidenceView | null;
} {
  const { tasks, verifiedMap, diagnostics, versions, admin } = params;

  const researcherItems: ResearcherReviewItem[] = tasks.map((row, idx) => {
    const runId = typeof row.run_id === 'string' && row.run_id ? row.run_id : `task-${idx + 1}`;
    const reasonInfo = impactReasonDisplay(row.reason);
    const stageLabel = label({ research: '研究', delivery: '交付' }, row.stage);
    const statusLabel = label(impactStates, row.status);
    const actions = Array.isArray(row.actions)
      ? row.actions.map(a => label(impactActions, a)).filter(a => a !== unknown)
      : [];
    return {
      runId,
      stage: stageLabel,
      statusLabel,
      reasonText: reasonInfo.text,
      causalityProven: reasonInfo.proven,
      originalDraftReadable: true,
      reviewNotice:
        row.stage === 'delivery'
          ? '该报告交付关联环节存在异常，请复核引用与交付版本；原稿仍可查看。'
          : '该研究或报告引用链路存在异常待复核；原稿保持只读可查看，不会被自动覆盖。',
      actions,
    };
  });

  // Team Lead: group N affected reports/tasks sharing 1 root cause into 1 expandable todo item.
  const groupMap = new Map<string, RootCauseTodoGroup>();
  for (let idx = 0; idx < tasks.length; idx += 1) {
    const row = tasks[idx];
    const runId = typeof row.run_id === 'string' && row.run_id ? row.run_id : `task-${idx + 1}`;
    const reasonInfo = impactReasonDisplay(row.reason);
    const rootCauseKey = reasonInfo.proven ? String(row.reason) : '__unknown_causality__';
    const existing = groupMap.get(rootCauseKey) ?? {
      rootCauseKey,
      rootCauseLabel: reasonInfo.proven ? reasonInfo.text : unknownCausality,
      causalityProven: reasonInfo.proven,
      items: [],
      unresolvedCount: 0,
    };
    const verified = verifiedMap[runId] === true;
    existing.items.push({
      runId,
      stage: label({ research: '研究', delivery: '交付' }, row.stage),
      statusLabel: label(impactStates, row.status),
      responsible:
        typeof row.responsible === 'string' && row.responsible.trim() ? row.responsible : unknown,
      verified,
    });
    if (!verified) existing.unresolvedCount += 1;
    groupMap.set(rootCauseKey, existing);
  }
  const leadGroups = Array.from(groupMap.values());
  const unresolvedReportCount = leadGroups.reduce((sum, g) => sum + g.unresolvedCount, 0);
  const serviceRecovered = Boolean(diagnostics && diagnostics.health === 'healthy');

  let maintainerView: MaintainerEvidenceView | null = null;
  if (admin) {
    const deviceCount = diagnostics?.devices.length ?? 0;
    const envLabel = diagnostics
      ? label(
          { development: '开发预览', testing: '自动化测试', production: '正式研究', sandbox: '个人实验' },
          diagnostics.facts.environment,
        )
      : unknown;
    const failedSteps = tasks.map((row, idx) => {
      const runId = typeof row.run_id === 'string' && row.run_id ? row.run_id : `task-${idx + 1}`;
      const tech = isRow(row.technical) ? row.technical : null;
      const reasonInfo = impactReasonDisplay(row.reason);
      return {
        runId,
        stage: label({ research: '研究', delivery: '交付' }, row.stage),
        status: label(impactStates, row.status),
        reason: reasonInfo.text,
        reportLinkVerified: tech
          ? tech.report_link_verified === true
            ? '已核验'
            : '未核验'
          : unknown,
        deliveryAttempts:
          tech && validCount(tech.delivery_attempts) ? String(tech.delivery_attempts) : unknown,
      };
    });
    const suiteVersions = (versions?.items ?? []).map(item => ({
      automationId: item.automation_id,
      kind: label(versionKinds, item.kind),
      lockedVersion: typeof item.locked_version === 'number' ? `v${item.locked_version}` : unknown,
      lock: label(versionLockLabels, item.lock),
    }));
    maintainerView = {
      environment: envLabel,
      serviceHealth: diagnostics ? diagnostics.health : unknown,
      checkFirst: (diagnostics?.check_first ?? []).map(v => reference(v, deviceCount)),
      unconfirmed: (diagnostics?.unknown ?? []).map(v => reference(v, deviceCount)),
      failedSteps,
      suiteVersions,
    };
  }

  return {
    researcherItems,
    leadGroups,
    unresolvedReportCount,
    serviceRecovered,
    maintainerView,
  };
}

export interface EvaluationCenterPanelProps {
  userId: string;
  admin: boolean;
  onDeny: (reason: string) => void;
}

export function EvaluationCenterPanel({ userId, admin, onDeny }: EvaluationCenterPanelProps) {
  const [requestedRole, setRequestedRole] = useState<EvaluationRole>(
    admin ? 'team_lead' : 'researcher',
  );
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [tasks, setTasks] = useState<Row[]>([]);
  const [diagnostics, setDiagnostics] = useState<Diagnostics | null>(null);
  const [versions, setVersions] = useState<VersionsImpact | null>(null);
  const [error, setError] = useState('');
  const [verifiedMap, setVerifiedMap] = useState<Record<string, boolean>>({});

  const { role: effectiveRole, downgraded } = resolveEffectiveEvaluationRole(requestedRole, admin);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let active = true;
    setLoading(true);
    setError('');

    const load = async () => {
      const impactRes = await readSystemEndpoint(
        withBase('/api/server/system/impact'),
        userId,
        controller.signal,
        isImpact,
      );
      if (!active) return;
      if (impactRes.denied && impactRes.error) {
        onDeny(impactRes.error);
        return;
      }
      if (impactRes.error) {
        setError(impactRes.error);
        setTasks([]);
      } else {
        setTasks(impactRes.data?.tasks ?? []);
      }

      if (admin) {
        const [diagRes, verRes] = await Promise.all([
          readSystemEndpoint(
            withBase('/api/server/system/diagnostics'),
            userId,
            controller.signal,
            isDiagnostics,
          ),
          readSystemEndpoint(
            withBase('/api/server/system/versions'),
            userId,
            controller.signal,
            isVersionsImpact,
          ),
        ]);
        if (!active) return;
        if (diagRes.denied && diagRes.error) {
          onDeny(diagRes.error);
          return;
        }
        setDiagnostics(diagRes.data ?? null);
        setVersions(verRes.data ?? null);
      } else {
        setDiagnostics(null);
        setVersions(null);
      }
      setLoading(false);
    };

    void load().finally(() => clearTimeout(timer));
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [userId, admin, revision, onDeny]);

  const projection = useMemo(
    () =>
      projectEvaluationByRole({
        tasks,
        verifiedMap,
        diagnostics,
        versions,
        admin,
      }),
    [tasks, verifiedMap, diagnostics, versions, admin],
  );

  const toggleReportVerified = (runId: string) => {
    setVerifiedMap(prev => ({ ...prev, [runId]: !prev[runId] }));
  };

  return (
    <section
      className="rwb-mgmt-section"
      aria-label="分角色持续评测与业务待办"
      data-panel="evaluation-center"
      data-effective-role={effectiveRole}
    >
      <div className="rwb-mgmt-head">
        <div className="rwb-mgmt-head-copy">
          <h3 className="rwb-mgmt-title">持续评测与分角色业务待办（R31.8）</h3>
          <p className="rwb-mgmt-subtitle">
            按当前身份重新核验权限后投影：研究员看引用待复核与可读原稿，负责人看按根因归并的可展开业务待办，维护者看样本版本与运行证据。
          </p>
        </div>
        <div className="rwb-mgmt-actions">
          <SegmentedControl
            label="评测视角选择"
            hideLegend
            size="sm"
            value={requestedRole}
            onChange={next => setRequestedRole(next as EvaluationRole)}
            options={[
              { value: 'researcher', label: '研究员' },
              { value: 'team_lead', label: '团队负责人', badge: projection.leadGroups.length },
              { value: 'maintainer', label: '系统维护者', disabled: !admin },
            ]}
          />
          <RefreshButton loading={loading} onClick={() => setRevision(n => n + 1)} />
        </div>
      </div>

      {downgraded ? (
        <StatusBanner tone="neutral" title="维护者视图需要管理员权限">
          维护者评测明细（样本套件版本、失败步骤与运行环境证据）仅对管理员开放，当前已按权限自动切换为研究员视图。
        </StatusBanner>
      ) : null}

      {error ? <StatusBanner tone="warning">{error}</StatusBanner> : null}

      {loading && tasks.length === 0 ? (
        <StateView variant="loading" title="正在加载角色评测投影" layout="table" />
      ) : null}

      {/* Role 1: Researcher View */}
      {!loading && effectiveRole === 'researcher' ? (
        <div className="rwb-mgmt-section" data-eval-role="researcher">
          <StatusBanner tone="neutral" title="研究员保护视图">
            涉及受影响引用或交付异常的报告会在此标明待复核项；您的原始草稿始终保持只读可查看，不会被后台修复自动覆盖。
          </StatusBanner>
          <DataTable
            ariaLabel="研究员待复核报告与引用"
            caption="研究员待复核报告与引用"
            rows={projection.researcherItems.map(item => ({
              id: item.runId,
              cells: {
                报告或任务: <span className="rwb-mgmt-num">{item.runId}</span>,
                影响环节: `${item.stage} · ${item.statusLabel}`,
                复核原因: (
                  <Badge tone={item.causalityProven ? 'warning' : 'neutral'}>
                    {item.reasonText}
                  </Badge>
                ),
                原稿状态: <Badge tone="success">原稿仍可查看</Badge>,
                说明与操作: (
                  <div className="rwb-mgmt-head-copy">
                    <span>{item.reviewNotice}</span>
                    {item.actions.length > 0 ? (
                      <span className="rwb-mgmt-note">获准操作：{item.actions.join('、')}</span>
                    ) : null}
                  </div>
                ),
              },
            }))}
            emptyTitle="当前工作未发现待复核报告或引用异常"
            emptyText="所有已授权运行的报告和引用均处于可读稳定状态。"
            columns={[
              { key: '报告或任务', label: '报告 / 任务', sortable: false },
              { key: '影响环节', label: '影响环节', sortable: false },
              { key: '复核原因', label: '待复核原因', sortable: false },
              { key: '原稿状态', label: '原稿可读性', sortable: false },
              { key: '说明与操作', label: '说明与获准操作', sortable: false },
            ]}
          />
        </div>
      ) : null}

      {/* Role 2: Team Lead View */}
      {!loading && effectiveRole === 'team_lead' ? (
        <div className="rwb-mgmt-section" data-eval-role="team_lead">
          {projection.serviceRecovered && projection.unresolvedReportCount > 0 ? (
            <StatusBanner
              tone="warning"
              title="服务已恢复，但业务待办不会自动关闭"
              data-service-recovery-guard=""
            >
              系统服务观测已恢复正常，但仍有 {projection.unresolvedReportCount} 份受影响报告/任务待逐份核对更正；系统严禁因服务恢复自动关闭未核对的业务待办。
            </StatusBanner>
          ) : (
            <StatusBanner tone="neutral" title="根因归并待办规则">
              同一根因影响多份报告时自动归并为 1 条可展开待办；每份受影响报告的更正核对进度独立跟踪，服务恢复不会自动关闭待办。
            </StatusBanner>
          )}

          <div className="rwb-mgmt-kpi-strip" aria-label="负责人业务待办汇总">
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">归并根因待办</span>
              <span className="rwb-mgmt-kpi-value">{projection.leadGroups.length}</span>
            </div>
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">受影响报告/任务总数</span>
              <span className="rwb-mgmt-kpi-value">{tasks.length}</span>
            </div>
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">待逐份核对项</span>
              <span
                className="rwb-mgmt-kpi-value"
                data-tone={projection.unresolvedReportCount > 0 ? 'warning' : 'success'}
              >
                {projection.unresolvedReportCount}
              </span>
            </div>
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">底层服务观测</span>
              <span className="rwb-mgmt-kpi-value">
                <Badge tone={projection.serviceRecovered ? 'success' : 'neutral'}>
                  {projection.serviceRecovered ? '观测正常（待办独立）' : diagnostics?.health || '未确认'}
                </Badge>
              </span>
            </div>
          </div>

          {projection.leadGroups.length === 0 ? (
            <StateView title="当前无归并业务待办" layout="table">
              未发现受影响的报告或自动化运行需要负责人跟进。
            </StateView>
          ) : (
            <div className="rwb-mgmt-section" data-lead-todo-groups="">
              {projection.leadGroups.map(group => {
                const groupDone = group.unresolvedCount === 0;
                const badgeTone: Tone = groupDone
                  ? 'success'
                  : group.causalityProven
                    ? 'warning'
                    : 'neutral';
                return (
                  <details
                    key={group.rootCauseKey}
                    className="rwb-mgmt-details"
                    open={!groupDone}
                    data-root-cause-group={group.rootCauseKey}
                  >
                    <summary>
                      <span className="rwb-mgmt-summary-left">
                        <strong>根因：{group.rootCauseLabel}</strong>
                        <span className="rwb-mgmt-note">
                          影响 {group.items.length} 份报告/任务 · 待核对 {group.unresolvedCount} 项
                        </span>
                      </span>
                      <span className="rwb-mgmt-summary-right">
                        <Badge tone={badgeTone}>
                          {groupDone ? '全部报告已逐份核对' : `待逐份核对 (${group.unresolvedCount}/${group.items.length})`}
                        </Badge>
                      </span>
                    </summary>
                    <div className="rwb-mgmt-details-body">
                      <DataTable
                        ariaLabel={`${group.rootCauseLabel} 受影响明细`}
                        rows={group.items.map(item => ({
                          id: item.runId,
                          cells: {
                            受影响报告或任务: <span className="rwb-mgmt-num">{item.runId}</span>,
                            阶段与状态: `${item.stage} · ${item.statusLabel}`,
                            责任人: item.responsible,
                            逐份核对状态: (
                              <Badge tone={item.verified ? 'success' : 'warning'}>
                                {item.verified ? '已逐份复核' : '待复核更正'}
                              </Badge>
                            ),
                            操作: (
                              <Button
                                size="sm"
                                variant={item.verified ? 'ghost' : 'secondary'}
                                data-toggle-report-verify={item.runId}
                                onClick={() => toggleReportVerified(item.runId)}
                              >
                                {item.verified ? '标为待核对' : '标记已核对'}
                              </Button>
                            ),
                          },
                        }))}
                        columns={[
                          { key: '受影响报告或任务', label: '受影响报告 / 任务', sortable: false },
                          { key: '阶段与状态', label: '阶段 / 状态', sortable: false },
                          { key: '责任人', label: '责任人', sortable: false },
                          { key: '逐份核对状态', label: '核对状态', sortable: false },
                          { key: '操作', label: '独立核对', sortable: false },
                        ]}
                      />
                    </div>
                  </details>
                );
              })}
            </div>
          )}
        </div>
      ) : null}

      {/* Role 3: Maintainer View (Admin Only) */}
      {!loading && effectiveRole === 'maintainer' && projection.maintainerView ? (
        <div className="rwb-mgmt-section" data-eval-role="maintainer">
          <StatusBanner tone="neutral" title="红线拦截与证据来源约定">
            越权读取、未来数据泄漏、伪造引用与重复外发均按硬红线逐项拦截；未运行或缺少运行机器的评测保留 NOT_RUN / 未确认，绝不计作通过。
          </StatusBanner>

          <div className="rwb-mgmt-kpi-strip" aria-label="维护者运行环境与证据">
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">运行环境</span>
              <span className="rwb-mgmt-kpi-value">{projection.maintainerView.environment}</span>
            </div>
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">服务健康态</span>
              <span className="rwb-mgmt-kpi-value">{projection.maintainerView.serviceHealth}</span>
            </div>
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">失败步骤数</span>
              <span className="rwb-mgmt-kpi-value">
                {projection.maintainerView.failedSteps.length}
              </span>
            </div>
            <div className="rwb-mgmt-kpi-item">
              <span className="rwb-mgmt-kpi-label">受检样本/目录版本</span>
              <span className="rwb-mgmt-kpi-value">
                {projection.maintainerView.suiteVersions.length}
              </span>
            </div>
          </div>

          <div className="rwb-mgmt-meta-list" aria-label="证据核验摘要">
            <div className="rwb-mgmt-meta-row">
              <span className="rwb-mgmt-meta-key">建议优先排查项</span>
              <span className="rwb-mgmt-meta-val">
                {projection.maintainerView.checkFirst.join('、') || '—'}
              </span>
            </div>
            <div className="rwb-mgmt-meta-row">
              <span className="rwb-mgmt-meta-key">尚未确认证据来源</span>
              <span className="rwb-mgmt-meta-val">
                {projection.maintainerView.unconfirmed.join('、') || '—'}
              </span>
            </div>
          </div>

          <DataTable
            ariaLabel="失败步骤与技术证据明细"
            caption="失败步骤与技术证据明细"
            rows={projection.maintainerView.failedSteps.map(step => ({
              id: `step-${step.runId}`,
              cells: {
                运行标识: <span className="rwb-mgmt-num">{step.runId}</span>,
                失败阶段: step.stage,
                状态: step.status,
                根因证据: step.reason,
                报告链接核验: step.reportLinkVerified,
                交付尝试次数: step.deliveryAttempts,
              },
            }))}
            emptyTitle="当前无失败步骤技术记录"
            columns={[
              { key: '运行标识', label: '运行标识', sortable: false },
              { key: '失败阶段', label: '阶段', sortable: false },
              { key: '状态', label: '状态', sortable: false },
              { key: '根因证据', label: '根因证据', sortable: false },
              { key: '报告链接核验', label: '报告关联', sortable: false },
              { key: '交付尝试次数', label: '交付尝试', align: 'right', sortable: false },
            ]}
          />

          <DataTable
            ariaLabel="样本与目录锁定版本"
            caption="样本与目录锁定版本"
            rows={projection.maintainerView.suiteVersions.map(ver => ({
              id: `ver-${ver.automationId}`,
              cells: {
                计划或套件: <span className="rwb-mgmt-num">{ver.automationId}</span>,
                类别: ver.kind,
                锁定版本: ver.lockedVersion,
                一致性校验: ver.lock,
              },
            }))}
            emptyTitle="暂无目录或样本套件版本记录"
            emptyText="若版本数据源未配置，保持空态不伪造通过。"
            columns={[
              { key: '计划或套件', label: '计划 / 套件', sortable: false },
              { key: '类别', label: '类别', sortable: false },
              { key: '锁定版本', label: '锁定版本', align: 'right', sortable: false },
              { key: '一致性校验', label: '一致性状态', sortable: false },
            ]}
          />
        </div>
      ) : null}
    </section>
  );
}
