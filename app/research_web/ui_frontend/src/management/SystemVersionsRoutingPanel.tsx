import { useEffect, useMemo, useState } from 'react';
import { withBase } from '../AccountHistoryWorkspace';
import {
  Badge,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  type Tone,
} from '../components';
import { DataTable, type DataTableRow } from '../workspace-utils';
import {
  capacity,
  isDiagnostics,
  isVersionsImpact,
  label,
  readSystemEndpoint,
  unknown,
  versionKinds,
  versionLockLabels,
  type Diagnostics,
  type SystemEndpointResult,
  type VersionsImpact,
} from '../system-diagnostics';

export interface SystemVersionsRoutingPanelProps {
  userId: string;
  admin: boolean;
  onDeny: (reason: string) => void;
}

const connectionLabels: Record<string, string> = { online: '在线', offline: '离线' };
const grantLabels: Record<string, string> = { approved: '已授权', revoked: '已撤销', pending: '待授权' };
const deviceStateLabels: Record<string, string> = {
  ...grantLabels,
  offline: '离线',
  available: '可用',
  restricted: '受限',
  busy: '忙碌',
  maintenance: '维护中',
};
const platformLabels: Record<string, string> = {
  darwin: 'macOS (Mac mini / Mac)',
  windows: 'Windows 终端',
  linux: 'Linux 节点',
};
const platformRoleNotes: Record<string, string> = {
  darwin: '主开发、工作空间协调与常驻服务（依实际部署与授权）',
  windows: '专业金融终端与本机受限数据执行环境',
  linux: '隔离计算与专项执行节点',
};

function lockTone(lock: string): Tone {
  if (lock === 'unchanged') return 'success';
  if (lock === 'content_changed') return 'warning';
  if (lock === 'removed') return 'danger';
  return 'neutral';
}

function upgradeGuidance(lock: string): string {
  if (lock === 'unchanged') return '当前锁定版本与候选快照一致，可保持现行锁定运行';
  if (lock === 'content_changed') return '目录内容已变动，须比对差异后再决定升级或保留回滚锁定';
  if (lock === 'removed') return '锁定目标已在候选目录移除，须暂停计划并重新绑定或回滚';
  return '缺少完整候选目录证据，暂不判定可升级，维持现状复核';
}

function deviceTone(state: unknown): Tone {
  if (state === 'available') return 'success';
  if (state === 'busy' || state === 'pending' || state === 'maintenance') return 'warning';
  if (state === 'revoked' || state === 'restricted' || state === 'offline') return 'danger';
  return 'neutral';
}

export function SystemVersionsRoutingPanel({
  userId,
  admin,
  onDeny,
}: SystemVersionsRoutingPanelProps) {
  const [lockFilter, setLockFilter] = useState<'all' | 'unchanged' | 'content_changed' | 'removed' | 'unknown'>('all');
  const [versionsRev, setVersionsRev] = useState(0);
  const [versionsPending, setVersionsPending] = useState(true);
  const [versionsResult, setVersionsResult] = useState<SystemEndpointResult<VersionsImpact>>();

  const [diagRev, setDiagRev] = useState(0);
  const [diagPending, setDiagPending] = useState(true);
  const [diagResult, setDiagResult] = useState<SystemEndpointResult<Diagnostics>>();

  useEffect(() => {
    if (!admin) return;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let active = true;
    setVersionsPending(true);
    void readSystemEndpoint(
      withBase('/api/server/system/versions'),
      userId,
      controller.signal,
      isVersionsImpact,
    ).then(res => {
      clearTimeout(timer);
      if (!active) return;
      if (res.denied && res.error) onDeny(res.error);
      else {
        setVersionsResult(res);
        setVersionsPending(false);
      }
    });
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [userId, admin, versionsRev, onDeny]);

  useEffect(() => {
    if (!admin) return;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let active = true;
    setDiagPending(true);
    void readSystemEndpoint(
      withBase('/api/server/system/diagnostics'),
      userId,
      controller.signal,
      isDiagnostics,
    ).then(res => {
      clearTimeout(timer);
      if (!active) return;
      if (res.denied && res.error) onDeny(res.error);
      else {
        setDiagResult(res);
        setDiagPending(false);
      }
    });
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [userId, admin, diagRev, onDeny]);

  const versionItems = versionsResult?.data?.items ?? [];
  const counts = useMemo(() => {
    const out = { unchanged: 0, content_changed: 0, removed: 0, unknown: 0 };
    for (const item of versionItems) {
      if (item.lock === 'unchanged') out.unchanged += 1;
      else if (item.lock === 'content_changed') out.content_changed += 1;
      else if (item.lock === 'removed') out.removed += 1;
      else out.unknown += 1;
    }
    return out;
  }, [versionItems]);

  const filteredVersionRows: DataTableRow[] = useMemo(() => {
    const list =
      lockFilter === 'all' ? versionItems : versionItems.filter(item => item.lock === lockFilter);
    return list.map(item => ({
      id: item.automation_id,
      cells: {
        定时计划: <span className="rwb-mgmt-num">{item.automation_id}</span>,
        目录类型: label(versionKinds, item.kind),
        锁定版本: typeof item.locked_version === 'number' ? `v${item.locked_version}` : unknown,
        计划状态: item.enabled === true ? '启用' : item.enabled === false ? '停用' : unknown,
        版本校验: (
          <Badge tone={lockTone(item.lock)}>{label(versionLockLabels, item.lock)}</Badge>
        ),
        升级与回滚准入建议: upgradeGuidance(item.lock),
      },
    }));
  }, [versionItems, lockFilter]);

  const devices = diagResult?.data?.devices ?? [];
  const deviceRows: DataTableRow[] = useMemo(
    () =>
      devices.map((row, idx) => {
        const platform = typeof row.platform === 'string' ? row.platform : '';
        return {
          id: `dev-route-${idx}`,
          cells: {
            设备: `设备 ${idx + 1}`,
            宿主平台: label(platformLabels, platform),
            连接与授权: `${label(connectionLabels, row.connection)} · ${label(grantLabels, row.grant)}`,
            路由状态: (
              <Badge tone={deviceTone(row.state)}>{label(deviceStateLabels, row.state)}</Badge>
            ),
            报告目录:
              row.connection === 'online'
                ? label({ mounted: '已挂载', unmounted: '未挂载' }, row.reports)
                : unknown,
            剩余空间: capacity(row.free_bytes, row.connection === 'online' ? 'online' : null),
            能力边界说明:
              Object.hasOwn(platformRoleNotes, platform) ? platformRoleNotes[platform] : '待核验宿主能力',
          },
        };
      }),
    [devices],
  );

  if (!admin) {
    return (
      <StateView title="版本锁定与跨设备能力路由仅对管理员开放">
        普通成员无需操作版本升级或宿主路由；请在「影响概览」查看受版本阻断的个人任务。
      </StateView>
    );
  }

  return (
    <section
      className="rwb-mgmt-section"
      aria-label="版本锁定与设备能力路由"
      data-panel="system-versions-routing"
    >
      <div className="rwb-mgmt-block">
        <div className="rwb-mgmt-head">
          <div className="rwb-mgmt-head-copy">
            <h3 className="rwb-mgmt-title">运行版本、锁定影响与升级/回滚准入</h3>
            <p className="rwb-mgmt-subtitle">
              读取 /api/server/system/versions 对照候选目录快照与当前锁定计划（只读预检，不自动切换或重启运行中任务）。
            </p>
          </div>
          <div className="rwb-mgmt-actions">
            <RefreshButton loading={versionsPending} onClick={() => setVersionsRev(n => n + 1)} />
          </div>
        </div>

        {!versionsResult && versionsPending ? (
          <StateView variant="loading" title="正在检查版本锁定与升级准入" layout="table" />
        ) : versionsResult?.error ? (
          <StatusBanner tone={versionsResult.unavailable ? 'neutral' : 'warning'} title="版本检查数据源暂不可用">
            {versionsResult.error}
          </StatusBanner>
        ) : versionsResult?.data ? (
          <div className="rwb-mgmt-section" data-versions-report="">
            <div className="rwb-mgmt-kpi-strip" aria-label="版本锁定汇总">
              <div className="rwb-mgmt-kpi-item">
                <span className="rwb-mgmt-kpi-label">受检锁定计划</span>
                <span className="rwb-mgmt-kpi-value">{versionItems.length}</span>
                <span className="rwb-mgmt-kpi-meta">{versionsResult.data.scope}</span>
              </div>
              <div className="rwb-mgmt-kpi-item">
                <span className="rwb-mgmt-kpi-label">锁定未变更</span>
                <span className="rwb-mgmt-kpi-value" data-tone="success">
                  {counts.unchanged}
                </span>
              </div>
              <div className="rwb-mgmt-kpi-item">
                <span className="rwb-mgmt-kpi-label">内容已变更</span>
                <span
                  className="rwb-mgmt-kpi-value"
                  data-tone={counts.content_changed > 0 ? 'warning' : undefined}
                >
                  {counts.content_changed}
                </span>
              </div>
              <div className="rwb-mgmt-kpi-item">
                <span className="rwb-mgmt-kpi-label">已移除 / 未知</span>
                <span
                  className="rwb-mgmt-kpi-value"
                  data-tone={counts.removed > 0 ? 'danger' : undefined}
                >
                  {counts.removed} / {counts.unknown}
                </span>
              </div>
            </div>

            <SegmentedControl
              label="按锁定状态筛选"
              hideLegend
              size="sm"
              value={lockFilter}
              onChange={next =>
                setLockFilter(
                  next as 'all' | 'unchanged' | 'content_changed' | 'removed' | 'unknown',
                )
              }
              options={[
                { value: 'all', label: '全部', badge: versionItems.length },
                { value: 'unchanged', label: '未变更', badge: counts.unchanged },
                { value: 'content_changed', label: '内容变更', badge: counts.content_changed },
                { value: 'removed', label: '已移除', badge: counts.removed },
                { value: 'unknown', label: '未知', badge: counts.unknown },
              ]}
            />

            <DataTable
              ariaLabel="目录版本锁定明细"
              caption="目录版本锁定明细"
              rows={filteredVersionRows}
              emptyTitle="当前筛选下无受检锁定计划"
              emptyText="仅展示当前研究空间中具备目录绑定且已获读权的自动化计划。"
              columns={[
                { key: '定时计划', label: '定时计划', sortable: false },
                { key: '目录类型', label: '目录类型', sortable: false },
                { key: '锁定版本', label: '锁定版本', align: 'right', sortable: false },
                { key: '计划状态', label: '计划状态', sortable: false },
                { key: '版本校验', label: '版本校验', sortable: false },
                { key: '升级与回滚准入建议', label: '升级与回滚准入建议', sortable: false },
              ]}
            />
          </div>
        ) : null}
      </div>

      <div className="rwb-mgmt-block">
        <div className="rwb-mgmt-head">
          <div className="rwb-mgmt-head-copy">
            <h3 className="rwb-mgmt-title">跨平台设备与能力路由视图</h3>
            <p className="rwb-mgmt-subtitle">
              展示 macOS / Windows / Linux 已接入宿主的实时授权与路由就绪度；受限数据严格留在授权设备，不随任务自动迁移。
            </p>
          </div>
          <div className="rwb-mgmt-actions">
            <RefreshButton loading={diagPending} onClick={() => setDiagRev(n => n + 1)} />
          </div>
        </div>

        {!diagResult && diagPending ? (
          <StateView variant="loading" title="正在读取设备能力与路由状态" layout="table" />
        ) : diagResult?.error ? (
          <StatusBanner tone={diagResult.unavailable ? 'neutral' : 'warning'} title="设备诊断数据暂不可用">
            {diagResult.error}
          </StatusBanner>
        ) : diagResult?.data ? (
          <div className="rwb-mgmt-section" data-device-routing="">
            <DataTable
              ariaLabel="宿主设备与能力路由表"
              caption="宿主设备与能力路由表"
              rows={deviceRows}
              emptyTitle="当前未观测到在线或已登记宿主设备"
              emptyText="跨平台原生能力以对应宿主真机接入与授权状态为准，无在线设备时不冒充可用。"
              columns={[
                { key: '设备', label: '设备', sortable: false },
                { key: '宿主平台', label: '宿主平台', sortable: false },
                { key: '连接与授权', label: '连接与授权', sortable: false },
                { key: '路由状态', label: '路由状态', sortable: false },
                { key: '报告目录', label: '报告目录', sortable: false },
                { key: '剩余空间', label: '剩余空间', align: 'right', sortable: false },
                { key: '能力边界说明', label: '能力边界说明', sortable: false },
              ]}
            />
            <p className="rwb-mgmt-note">
              多台设备与逻辑存储卷可能各自独立或共享挂载，剩余空间不可相加；未接入平台保持未确认，不代表已通过跨平台验收。
            </p>
          </div>
        ) : null}
      </div>
    </section>
  );
}
