import { useCallback, useEffect, useMemo, useState } from 'react';
import { withBase } from './AccountHistoryWorkspace';
import { Badge, RefreshButton, StateView, StatusBanner, Tabs, type Tone } from './components';
import { DataTable, type DataTableRow } from './workspace-utils';
import {
  capacity,
  impactActions,
  impactReasonDisplay,
  impactStates,
  isBusinessSnapshot,
  isDiagnostics,
  isImpact,
  isRow,
  kinds,
  label,
  readSystem,
  readSystemEndpoint,
  reference,
  unknown,
  unknownCausality,
  validCount,
  zones,
  type BusinessSnapshot,
  type Diagnostics,
  type Row,
  type SystemEndpointResult,
} from './system-diagnostics';
import { SystemRetentionRecoveryPanel } from './management/SystemRetentionRecoveryPanel';
import { SystemVersionsRoutingPanel } from './management/SystemVersionsRoutingPanel';
import { TeamHandoffPanel } from './management/TeamHandoffPanel';
import { EvaluationCenterPanel } from './management/EvaluationCenterPanel';
import { AnalyticsManagementPanel } from './management/AnalyticsManagementPanel';
import './styles/management-panels.css';

const connection: Record<string, string> = { online: '在线', offline: '离线' };
const grant: Record<string, string> = { approved: '已授权', revoked: '已撤销', pending: '待授权' };
const deviceStates: Record<string, string> = {
  ...grant,
  offline: '离线',
  available: '可用',
  restricted: '受限',
  busy: '忙碌',
  maintenance: '维护中',
};
const storageStates: Record<string, string> = {
  verified: '身份已核验',
  low_space: '低于保留量',
  mismatch: '身份不符',
  offline: '离线',
};
const suggestions: Record<string, string> = {
  mismatch: '暂停写入并核对卷身份',
  offline: '检查挂载，避免新建空库',
  low_space: '保留必要空间，先核对原件和引用',
  verified: '按所在卷核对剩余空间',
};
const observations: Record<string, string> = {
  current: '最新',
  delayed: '延迟',
  failed: '失败',
  waiting: '等待',
  accessible: '可访问',
  unavailable: '不可用',
};
const envLabels: Record<string, string> = {
  development: '开发预览',
  testing: '自动化测试',
  production: '正式研究',
  sandbox: '个人实验',
};

function Table({ title, headings, rows }: { title: string; headings: string[]; rows: DataTableRow[] }) {
  return (
    <DataTable
      ariaLabel={title}
      caption={title}
      rows={rows}
      emptyTitle={`暂无${title}记录`}
      emptyText="当前账号尚无可展示的观测结果"
      columns={headings.map(key => ({
        key,
        label: key,
        align: key === '剩余空间' || key === '数量' ? 'right' : 'left',
        sortable: false,
      }))}
    />
  );
}

function impactStatusTone(status: unknown): Tone {
  if (status === 'failed' || status === 'invalid' || status === 'disconnected') return 'danger';
  if (
    status === 'action_required' ||
    status === 'blocked' ||
    status === 'blocked_version' ||
    status === 'interrupted' ||
    status === 'incomplete'
  ) {
    return 'warning';
  }
  return 'neutral';
}

export function SystemReport({
  data,
  businessSnapshot,
}: {
  data: Diagnostics;
  businessSnapshot?: BusinessSnapshot | null;
}) {
  const refs = (values: unknown) =>
    Array.isArray(values) && values.length
      ? values.map(value => reference(value, data.devices.length)).join('、')
      : '—';
  const environment = label(envLabels, data.facts.environment);
  const issue = data.health === 'attention' || data.check_first.length > 0;
  const healthy =
    data.health === 'healthy' &&
    !issue &&
    !data.unknown.length &&
    environment !== unknown &&
    data.impact.length > 0 &&
    Object.keys(zones).some(k => isRow(data.storage[k])) &&
    data.facts.bridge === 'online' &&
    data.facts['service.web'] === 'ready' &&
    data.facts['service.runtime'] === 'ready';

  const unknownSet = new Set(data.unknown.filter((item): item is string => typeof item === 'string'));

  const businessProbeRows: DataTableRow[] = businessSnapshot
    ? Object.entries(businessSnapshot.business).map(([kindKey, raw]) => {
        const row = isRow(raw) ? raw : {};
        return {
          id: `biz-probe-${kindKey}`,
          cells: {
            业务类别: label(kinds, kindKey),
            观测状态: label(observations, row.state),
            受影响数量: validCount(row.count) ? row.count : unknown,
            因果依赖说明: Array.isArray(row.depends_on) && row.depends_on.length > 0
              ? refs(row.depends_on)
              : unknownCausality,
          },
        };
      })
    : [];

  return (
    <section aria-label="系统诊断" className="rwb-settings-stack rwb-mgmt-section">
      <div className="rwb-sp-row">
        <div className="rwb-sp-row-copy">
          <strong className="rwb-sp-row-title">环境 · {environment}</strong>
          <span className="rwb-sp-row-desc">设备桥 · {label(connection, data.facts.bridge)}</span>
        </div>
        <Badge tone={issue ? 'warning' : healthy ? 'success' : 'neutral'}>
          {issue ? '需要关注' : healthy ? '观测正常' : '状态未确认'}
        </Badge>
      </div>
      {data.check_first.length > 0 && (
        <StatusBanner tone="warning" title="建议优先检查">
          {refs(data.check_first)}
        </StatusBanner>
      )}
      {data.unknown.length > 0 && (
        <p className="muted small">尚未确认 · {refs(data.unknown)}</p>
      )}
      <Table
        title="业务观测"
        headings={['业务', '实际观测', '数量', '可能关联（不把时间相关当因果）']}
        rows={data.impact.map((r, i) => {
          const kindKey = typeof r.kind === 'string' ? r.kind : '';
          const blockers = Array.isArray(r.possible_blockers) ? r.possible_blockers : [];
          const hasIncompleteDep = unknownSet.has(`business.${kindKey}`);
          const causalityText =
            blockers.length > 0
              ? `${refs(blockers)}${hasIncompleteDep ? ` · ${unknownCausality}` : ''}`
              : hasIncompleteDep
                ? unknownCausality
                : '—';
          return {
            id: String(i),
            cells: {
              业务: label(kinds, r.kind),
              实际观测: label(observations, r.observed),
              数量: validCount(r.count) ? r.count : unknown,
              '可能关联（不把时间相关当因果）': causalityText,
            },
          };
        })}
      />
      {businessProbeRows.length > 0 ? (
        <DataTable
          ariaLabel="实时业务聚合快照"
          caption="实时业务聚合快照 (/api/server/system/business)"
          rows={businessProbeRows}
          columns={[
            { key: '业务类别', label: '业务类别', sortable: false },
            { key: '观测状态', label: '观测状态', sortable: false },
            { key: '受影响数量', label: '受影响数量', align: 'right', sortable: false },
            { key: '因果依赖说明', label: '因果依赖说明', sortable: false },
          ]}
        />
      ) : null}
      <Table
        title="设备状态"
        headings={['设备', '平台', '连接', '授权', '状态', '报告目录', '剩余空间']}
        rows={data.devices.map((r, i) => ({
          id: String(i),
          cells: {
            设备: `设备 ${i + 1}`,
            平台: label({ darwin: 'macOS', windows: 'Windows', linux: 'Linux' }, r.platform),
            连接: label(connection, r.connection),
            授权: label(grant, r.grant),
            状态: label(deviceStates, r.state),
            报告目录:
              r.connection === 'online'
                ? label({ mounted: '已挂载', unmounted: '未挂载' }, r.reports)
                : unknown,
            剩余空间: capacity(r.free_bytes, r.connection === 'online' ? 'online' : null),
          },
        }))}
      />
      <Table
        title="存储分区"
        headings={['逻辑区', '卷状态', '剩余空间', '建议']}
        rows={Object.entries(zones).flatMap(([id, name]) => {
          const r = data.storage[id];
          if (!isRow(r)) return [];
          return [
            {
              id,
              cells: {
                逻辑区: name,
                卷状态: label(storageStates, r.state),
                剩余空间: capacity(r.free_bytes, r.state === 'online' ? null : r.state),
                建议: label(suggestions, r.state),
              },
            },
          ];
        })}
      />
      <p className="muted small">多个逻辑区可能共用同一卷，剩余空间不可相加。此页只读。</p>
      <Table
        title="服务状态"
        headings={['服务', '就绪情况']}
        rows={Object.entries(data.facts).flatMap(([id, value]) => {
          const name = reference(id, data.devices.length);
          return id.startsWith('service.') && name !== unknown
            ? [{ id, cells: { 服务: name, 就绪情况: label({ ready: '就绪', not_ready: '未就绪' }, value) } }]
            : [];
        })}
      />
    </section>
  );
}

export function ImpactReport({ tasks, admin }: { tasks: Row[]; admin: boolean }) {
  const summary = useMemo(() => {
    let provenCount = 0;
    let unknownCauseCount = 0;
    let actionableCount = 0;
    for (const row of tasks) {
      const info = impactReasonDisplay(row.reason);
      if (info.proven) provenCount += 1;
      else unknownCauseCount += 1;
      if (Array.isArray(row.actions) && row.actions.length > 0) actionableCount += 1;
    }
    return { provenCount, unknownCauseCount, actionableCount };
  }, [tasks]);

  if (!tasks.length) {
    return (
      <StateView title="未发现受影响的业务任务或报告" layout="table">
        当前所有已授权研究与交付运行均无异常阻断；若需核查底层服务、设备与存储，管理员可在下方展开技术诊断。
      </StateView>
    );
  }

  return (
    <div className="rwb-mgmt-section" data-impact-first-report="">
      <div className="rwb-mgmt-kpi-strip" aria-label="业务影响优先概览">
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label">受影响任务 / 报告</span>
          <span className="rwb-mgmt-kpi-value" data-tone="warning">
            {tasks.length}
          </span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label">已确认原因</span>
          <span className="rwb-mgmt-kpi-value">{summary.provenCount}</span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label" data-tooltip="依赖链不完整时绝不把时间相关性冒充为因果">
            因果未知项
          </span>
          <span
            className="rwb-mgmt-kpi-value"
            data-tone={summary.unknownCauseCount > 0 ? 'warning' : undefined}
          >
            {summary.unknownCauseCount}
          </span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label">可立即处理</span>
          <span className="rwb-mgmt-kpi-value">{summary.actionableCount}</span>
        </div>
      </div>

      {summary.unknownCauseCount > 0 ? (
        <StatusBanner tone="neutral" title="因果依赖诚实标注">
          有 {summary.unknownCauseCount} 项受影响任务缺少完整上游依赖证据，系统已显式标注为「{unknownCausality}」，不将时间相关性等同于根因。
        </StatusBanner>
      ) : null}

      <Table
        title="受影响任务"
        headings={['任务运行', '阶段', '状态', '责任人', '原因与依赖结论', '获准处理动作']}
        rows={tasks.map((r, i) => {
          const tech = admin && isRow(r.technical) ? r.technical : null;
          const actions = Array.isArray(r.actions)
            ? r.actions.map(a => label(impactActions, a)).filter(a => a !== unknown)
            : [];
          const key =
            typeof r.run_id === 'string' && /^automation-run-[a-f0-9]{32,64}$/.test(r.run_id)
              ? r.run_id.slice(-10)
              : `任务 ${i + 1}`;
          const reasonInfo = impactReasonDisplay(r.reason);
          return {
            id: String(i),
            cells: {
              任务运行: tech ? (
                <details className="rwb-ops-details">
                  <summary>{key}</summary>
                  <div>报告关联 · {tech.report_link_verified === true ? '已核验' : unknown}</div>
                  <div>交付尝试 · {validCount(tech.delivery_attempts) ? tech.delivery_attempts : unknown}</div>
                </details>
              ) : (
                key
              ),
              阶段: label({ research: '研究', delivery: '交付' }, r.stage),
              状态: <Badge tone={impactStatusTone(r.status)}>{label(impactStates, r.status)}</Badge>,
              责任人:
                typeof r.responsible === 'string' && /^[\p{L}\p{N}_. -]{1,64}$/u.test(r.responsible)
                  ? r.responsible
                  : unknown,
              原因与依赖结论: (
                <Badge tone={reasonInfo.proven ? 'warning' : 'neutral'}>{reasonInfo.text}</Badge>
              ),
              获准处理动作: actions.join('、') || '只读核对（待人工排查）',
            },
          };
        })}
      />
    </div>
  );
}

type Props = { userId: string; admin?: boolean };

function Readout({
  userId,
  admin,
  diagnostics = false,
  deny,
}: Props & { diagnostics?: boolean; deny: (reason: string) => void }) {
  const [revision, refresh] = useState(0);
  const [pending, setPending] = useState(true);
  const [result, setResult] = useState<Awaited<ReturnType<typeof readSystem>>>();
  const [bizResult, setBizResult] = useState<SystemEndpointResult<BusinessSnapshot>>();

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let active = true;
    const path = withBase(`/api/server/system/${diagnostics ? 'diagnostics' : 'impact'}`);

    const load = async () => {
      const response = await readSystem(path, userId, controller.signal);
      if (!active) return;
      if (response.denied && response.error) {
        deny(response.error);
        return;
      }
      setResult(response);
      if (diagnostics && admin) {
        const biz = await readSystemEndpoint(
          withBase('/api/server/system/business'),
          userId,
          controller.signal,
          isBusinessSnapshot,
        );
        if (!active) return;
        if (biz.denied && biz.error) {
          deny(biz.error);
          return;
        }
        setBizResult(biz);
      }
      setPending(false);
    };

    void load().finally(() => clearTimeout(timer));
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [userId, admin, diagnostics, revision, deny]);

  return (
    <section className="rwb-settings-stack rwb-mgmt-section">
      <div className="rwb-sp-row">
        <div className="rwb-sp-row-copy">
          <strong className="rwb-sp-row-title">
            {diagnostics ? 'ServiceProbe 技术诊断 · 环境、设备与存储' : '业务影响优先概览（R30.4B）'}
          </strong>
          <span className="rwb-sp-row-desc">
            {diagnostics
              ? '按需下钻读取 /api/server/system/diagnostics 与 /api/server/system/business 实时观测。'
              : '优先展示受影响任务/报告、责任人与获准处理动作；依赖链不完整时标为未知。'}
          </span>
        </div>
        <RefreshButton
          loading={pending}
          onClick={() => {
            setPending(true);
            refresh(n => n + 1);
          }}
        />
      </div>
      {!result ? (
        <StateView variant="loading" title="正在读取" layout="table" />
      ) : result.error ? (
        <StateView variant="error" title={result.error} layout="table" />
      ) : diagnostics && isDiagnostics(result.data) ? (
        <SystemReport data={result.data} businessSnapshot={bizResult?.data ?? null} />
      ) : !diagnostics && isImpact(result.data) ? (
        <ImpactReport tasks={result.data.tasks} admin={!!admin} />
      ) : null}
    </section>
  );
}

type ManagementTabId =
  | 'overview'
  | 'retention'
  | 'versions'
  | 'handoff'
  | 'evaluation'
  | 'analytics';

function AccountView(props: Props) {
  const [activeTab, setActiveTab] = useState<ManagementTabId>('overview');
  const [diagOpen, setDiagOpen] = useState(false);
  const [denied, setDenied] = useState('');
  const deny = useCallback((reason: string) => setDenied(reason), []);

  useEffect(() => {
    const invalidate = () => deny('账号已变更，请重新登录');
    window.addEventListener('rwb-session-invalidated', invalidate);
    return () => window.removeEventListener('rwb-session-invalidated', invalidate);
  }, [deny]);

  if (denied) {
    return (
      <StateView
        variant="error"
        title={denied}
        action={
          <RefreshButton
            onClick={() => {
              setDiagOpen(false);
              setDenied('');
            }}
          />
        }
      />
    );
  }

  const isAdmin = Boolean(props.admin);

  return (
    <div className="rwb-settings-stack rwb-mgmt-workspace" data-system-workspace="">
      <Tabs
        label="系统管理中心分区"
        className="rwb-mgmt-tabs"
        gliding
        value={activeTab}
        onChange={next => setActiveTab(next as ManagementTabId)}
        items={[
          {
            value: 'overview',
            label: '影响概览',
            dataAttrs: { 'data-system-tab': 'overview' },
            panel: (
              <div className="rwb-mgmt-section">
                <Readout {...props} deny={deny} />
                {isAdmin ? (
                  <details
                    className="rwb-ops-details rwb-mgmt-details"
                    onToggle={e => setDiagOpen(e.currentTarget.open)}
                    data-system-diagnostics-drilldown=""
                  >
                    <summary>
                      <span>技术诊断（按需下钻 ServiceProbe / 业务聚合 / 设备与存储）</span>
                      <Badge tone="neutral">只读</Badge>
                    </summary>
                    {diagOpen ? (
                      <div className="rwb-mgmt-details-body">
                        <Readout {...props} deny={deny} diagnostics />
                      </div>
                    ) : null}
                  </details>
                ) : null}
              </div>
            ),
          },
          {
            value: 'retention',
            label: '存储与恢复',
            dataAttrs: { 'data-system-tab': 'retention' },
            panel:
              activeTab === 'retention' ? (
                <SystemRetentionRecoveryPanel userId={props.userId} admin={isAdmin} onDeny={deny} />
              ) : null,
          },
          {
            value: 'versions',
            label: '版本与路由',
            dataAttrs: { 'data-system-tab': 'versions' },
            panel:
              activeTab === 'versions' ? (
                <SystemVersionsRoutingPanel userId={props.userId} admin={isAdmin} onDeny={deny} />
              ) : null,
          },
          {
            value: 'handoff',
            label: '团队交接',
            dataAttrs: { 'data-system-tab': 'handoff' },
            panel:
              activeTab === 'handoff' ? (
                <TeamHandoffPanel userId={props.userId} admin={isAdmin} onDeny={deny} />
              ) : null,
          },
          {
            value: 'evaluation',
            label: '评测与待办',
            dataAttrs: { 'data-system-tab': 'evaluation' },
            panel:
              activeTab === 'evaluation' ? (
                <EvaluationCenterPanel userId={props.userId} admin={isAdmin} onDeny={deny} />
              ) : null,
          },
          {
            value: 'analytics',
            label: '指标与公式',
            dataAttrs: { 'data-system-tab': 'analytics' },
            panel:
              activeTab === 'analytics' ? (
                <AnalyticsManagementPanel userId={props.userId} />
              ) : null,
          },
        ]}
      />
    </div>
  );
}

export function SystemWorkspace(props: Props) {
  return props.userId.trim() ? (
    <AccountView key={`${props.userId}:${!!props.admin}`} {...props} />
  ) : (
    <StateView title="请先登录" />
  );
}
