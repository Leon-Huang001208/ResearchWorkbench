import { useEffect, useState } from 'react';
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
  formatBytes,
  formatDurationSeconds,
  formatSignedBytes,
  isRecoveryAssessment,
  isRetentionPreview,
  label,
  readSystemEndpoint,
  recoveryCheckLabels,
  recoveryCoverageLabels,
  recoveryLevels,
  recoverySchedulerLabels,
  retentionCategories,
  warehouseParts,
  type RecoveryAssessment,
  type RetentionPreview,
  type SystemEndpointResult,
} from '../system-diagnostics';

export interface SystemRetentionRecoveryPanelProps {
  userId: string;
  admin: boolean;
  onDeny: (reason: string) => void;
}

function checkTone(state: string): Tone {
  if (state === 'passed' || state === 'exclusive') return 'success';
  if (state === 'failed' || state === 'multiple_owners' || state === 'wrong_device' || state === 'previous_unfenced') {
    return 'danger';
  }
  if (state === 'inactive') return 'warning';
  return 'neutral';
}

function checkStateLabel(state: string): string {
  if (state === 'passed') return '通过';
  if (state === 'failed') return '未通过';
  return '未确认';
}

function RetentionSummaryView({ data, sourceLabel }: { data: RetentionPreview; sourceLabel: string }) {
  const opRows: DataTableRow[] = Object.entries(data.estimates.operations).map(([key, bytes]) => ({
    id: `op-${key}`,
    cells: {
      存储分类: label(retentionCategories, key),
      占用空间: formatBytes(bytes),
      策略说明:
        key === 'logs' || key === 'dsh_source'
          ? '可按周期复核与受控回收'
          : '业务原件或研究资产，默认受保护',
    },
  }));

  const warehouseRows: DataTableRow[] = data.estimates.warehouse
    ? Object.entries(data.estimates.warehouse).map(([key, bytes]) => ({
        id: `wh-${key}`,
        cells: {
          数据仓分项: label(warehouseParts, key),
          占用空间: formatBytes(bytes),
          保护等级: key === 'staging_bytes' ? '暂存可复核' : '受保护数据',
        },
      }))
    : [];

  const accountQuota = data.estimates.account;
  const growthDays = ['7', '30', '90'];

  return (
    <div className="rwb-mgmt-section" data-retention-summary="">
      <div className="rwb-mgmt-kpi-strip" aria-label="存储预算与保留概览">
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label" data-tooltip="当前授权盘点范围总占用空间">
            总盘点空间
          </span>
          <span className="rwb-mgmt-kpi-value">{formatBytes(data.inventory_bytes)}</span>
          <span className="rwb-mgmt-kpi-meta">{sourceLabel}</span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label" data-tooltip="满足归属核验、无引用、已结束且可重建的临时候选">
            临时可回收候选
          </span>
          <span className="rwb-mgmt-kpi-value">{formatBytes(data.temporary_candidate_bytes)}</span>
          <span className="rwb-mgmt-kpi-meta">只读预览</span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label" data-tooltip="需人工复核的索引或超额缓存">
            待人工复核
          </span>
          <span
            className="rwb-mgmt-kpi-value"
            data-tone={typeof data.review_bytes === 'number' && data.review_bytes > 0 ? 'warning' : undefined}
          >
            {formatBytes(data.review_bytes)}
          </span>
          <span className="rwb-mgmt-kpi-meta">
            缓存超限 {formatBytes(data.cache_excess_bytes)}
          </span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label" data-tooltip="不可自动删除的业务原件与受保护研究资产">
            受保护资产
          </span>
          <span className="rwb-mgmt-kpi-value" data-tone="success">
            {formatBytes(data.protected_bytes)}
          </span>
          <span className="rwb-mgmt-kpi-meta">严禁自动删改</span>
        </div>
      </div>

      {accountQuota ? (
        <div className="rwb-mgmt-meta-list" aria-label="账号配额估算">
          <div className="rwb-mgmt-meta-row">
            <span className="rwb-mgmt-meta-key">账号缓存已用空间</span>
            <span className="rwb-mgmt-meta-val">{formatBytes(accountQuota.storage_used_bytes)}</span>
          </div>
          <div className="rwb-mgmt-meta-row">
            <span className="rwb-mgmt-meta-key">账号服务端存储配额</span>
            <span className="rwb-mgmt-meta-val">{formatBytes(accountQuota.storage_quota_bytes)}</span>
          </div>
        </div>
      ) : null}

      <div className="rwb-mgmt-meta-list" aria-label="周期增长趋势">
        {growthDays.map(day => (
          <div key={day} className="rwb-mgmt-meta-row">
            <span className="rwb-mgmt-meta-key">近 {day} 天容量变化</span>
            <span className="rwb-mgmt-meta-val">{formatSignedBytes(data.growth_bytes[day])}</span>
          </div>
        ))}
      </div>

      {opRows.length > 0 ? (
        <DataTable
          ariaLabel="运维存储分类估算"
          caption="运维存储分类估算"
          rows={opRows}
          columns={[
            { key: '存储分类', label: '存储分类', sortable: false },
            { key: '占用空间', label: '占用空间', align: 'right', sortable: false },
            { key: '策略说明', label: '策略说明', sortable: false },
          ]}
        />
      ) : null}

      {warehouseRows.length > 0 ? (
        <DataTable
          ariaLabel="数据仓空间分项"
          caption="数据仓空间分项"
          rows={warehouseRows}
          columns={[
            { key: '数据仓分项', label: '数据仓分项', sortable: false },
            { key: '占用空间', label: '占用空间', align: 'right', sortable: false },
            { key: '保护等级', label: '保护等级', sortable: false },
          ]}
        />
      ) : null}
    </div>
  );
}

function RecoveryAssessmentView({ data }: { data: RecoveryAssessment }) {
  const checkRows: DataTableRow[] = Object.entries(data.checks).map(([key, state]) => ({
    id: `chk-${key}`,
    cells: {
      演练核验项: label(recoveryCheckLabels, key),
      结果: <Badge tone={checkTone(state)}>{checkStateLabel(state)}</Badge>,
      说明:
        state === 'passed'
          ? '独立隔离环境核验通过'
          : state === 'failed'
            ? '存在异常，需人工排查后再评估恢复就绪度'
            : '尚未获得对应演练证据，禁止视为通过',
    },
  }));

  return (
    <div className="rwb-mgmt-section" data-recovery-assessment="">
      {data.needs_review ? (
        <StatusBanner tone="warning" title="恢复演练需人工复核">
          存在未通过、未确认或超过目标窗口（RPO/RTO/调度独占/重新授权）的检查项；此面板仅提供只读评估，不会自动触发恢复或修改调度。
        </StatusBanner>
      ) : (
        <StatusBanner tone="success" title="只读恢复演练核验通过">
          全部独立隔离演练检查项、RPO/RTO 目标、重新授权核验及单宿主调度隔离均已确认通过。
        </StatusBanner>
      )}

      {data.reconciliation_required_at_backup === true ? (
        <StatusBanner tone="warning" title="备份时点存在待对账项">
          该事件清单快照在采集时标记了资格/状态待对账（reconciliation_required_at_backup），恢复前必须先核对原件与对账结论。
        </StatusBanner>
      ) : null}

      <div className="rwb-mgmt-kpi-strip" aria-label="备份与演练关键指标">
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label">恢复评估层级</span>
          <span className="rwb-mgmt-kpi-value">{label(recoveryLevels, data.level)}</span>
          <span className="rwb-mgmt-kpi-meta">{label(recoveryCoverageLabels, data.coverage)}</span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label">最近备份距今</span>
          <span className="rwb-mgmt-kpi-value">{formatDurationSeconds(data.backup_age_seconds)}</span>
          <span className="rwb-mgmt-kpi-meta">
            RPO <Badge tone={checkTone(data.rpo)}>{checkStateLabel(data.rpo)}</Badge>
          </span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label">最近隔离演练</span>
          <span className="rwb-mgmt-kpi-value">{formatDurationSeconds(data.drill_age_seconds)}</span>
          <span className="rwb-mgmt-kpi-meta">
            耗时 {formatDurationSeconds(data.drill_seconds)} · RTO{' '}
            <Badge tone={checkTone(data.drill_rto)}>{checkStateLabel(data.drill_rto)}</Badge>
          </span>
        </div>
        <div className="rwb-mgmt-kpi-item">
          <span className="rwb-mgmt-kpi-label">调度器归属</span>
          <span className="rwb-mgmt-kpi-value">
            <Badge tone={checkTone(data.scheduler)}>
              {label(recoverySchedulerLabels, data.scheduler)}
            </Badge>
          </span>
          <span className="rwb-mgmt-kpi-meta">
            重新授权 <Badge tone={checkTone(data.authorization)}>{checkStateLabel(data.authorization)}</Badge>
          </span>
        </div>
      </div>

      <DataTable
        ariaLabel="独立隔离恢复演练明细"
        caption="独立隔离恢复演练明细"
        rows={checkRows}
        emptyTitle="暂无演练检查明细"
        columns={[
          { key: '演练核验项', label: '演练核验项', sortable: false },
          { key: '结果', label: '结果', sortable: false },
          { key: '说明', label: '说明', sortable: false },
        ]}
      />
    </div>
  );
}

export function SystemRetentionRecoveryPanel({
  userId,
  admin,
  onDeny,
}: SystemRetentionRecoveryPanelProps) {
  const [storageSource, setStorageSource] = useState<'retention' | 'inventory'>('retention');
  const [storageRev, setStorageRev] = useState(0);
  const [storagePending, setStoragePending] = useState(true);
  const [storageResult, setStorageResult] = useState<SystemEndpointResult<RetentionPreview>>();

  const [recoveryRev, setRecoveryRev] = useState(0);
  const [recoveryPending, setRecoveryPending] = useState(true);
  const [recoveryResult, setRecoveryResult] = useState<SystemEndpointResult<RecoveryAssessment>>();

  useEffect(() => {
    if (!admin) return;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let active = true;
    setStoragePending(true);
    const endpoint = storageSource === 'inventory' ? '/api/server/system/inventory' : '/api/server/system/retention';
    void readSystemEndpoint(withBase(endpoint), userId, controller.signal, isRetentionPreview).then(
      res => {
        clearTimeout(timer);
        if (!active) return;
        if (res.denied && res.error) onDeny(res.error);
        else {
          setStorageResult(res);
          setStoragePending(false);
        }
      },
    );
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [userId, admin, storageSource, storageRev, onDeny]);

  useEffect(() => {
    if (!admin) return;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let active = true;
    setRecoveryPending(true);
    void readSystemEndpoint(
      withBase('/api/server/system/recovery'),
      userId,
      controller.signal,
      isRecoveryAssessment,
    ).then(res => {
      clearTimeout(timer);
      if (!active) return;
      if (res.denied && res.error) onDeny(res.error);
      else {
        setRecoveryResult(res);
        setRecoveryPending(false);
      }
    });
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [userId, admin, recoveryRev, onDeny]);

  if (!admin) {
    return (
      <StateView title="存储预算与恢复演练仅对管理员开放">
        普通成员可前往「影响概览」或「评测与待办」查看本人受影响任务与报告。
      </StateView>
    );
  }

  return (
    <section
      className="rwb-mgmt-section"
      aria-label="存储留存策略与只读恢复演练"
      data-panel="system-retention-recovery"
    >
      <div className="rwb-mgmt-block">
        <div className="rwb-mgmt-head">
          <div className="rwb-mgmt-head-copy">
            <h3 className="rwb-mgmt-title">存储留存与预算预览</h3>
            <p className="rwb-mgmt-subtitle">
              实时读取 /api/server/system/{storageSource} 只读估算；不会执行任何删除、清理或覆盖操作。
            </p>
          </div>
          <div className="rwb-mgmt-actions">
            <SegmentedControl
              label="存储盘点来源"
              hideLegend
              size="sm"
              value={storageSource}
              onChange={next => setStorageSource(next === 'inventory' ? 'inventory' : 'retention')}
              options={[
                { value: 'retention', label: '留存策略预览' },
                { value: 'inventory', label: '已发布资产盘点' },
              ]}
            />
            <RefreshButton
              loading={storagePending}
              onClick={() => setStorageRev(n => n + 1)}
            />
          </div>
        </div>

        {!storageResult && storagePending ? (
          <StateView variant="loading" title="正在读取存储与留存预览" layout="table" />
        ) : storageResult?.error ? (
          <StatusBanner tone={storageResult.unavailable ? 'neutral' : 'warning'} title="存储留存预览暂不可用">
            {storageResult.error}
          </StatusBanner>
        ) : storageResult?.data ? (
          <RetentionSummaryView
            data={storageResult.data}
            sourceLabel={storageSource === 'inventory' ? '已发布盘点快照' : '留存策略估算'}
          />
        ) : null}
      </div>

      <div className="rwb-mgmt-block">
        <div className="rwb-mgmt-head">
          <div className="rwb-mgmt-head-copy">
            <h3 className="rwb-mgmt-title">备份清单与只读恢复演练评估</h3>
            <p className="rwb-mgmt-subtitle">
              实时读取 /api/server/system/recovery 核验备份覆盖、隔离恢复演练、RPO/RTO 与调度独占状态（严格只读，不触发破坏性恢复）。
            </p>
          </div>
          <div className="rwb-mgmt-actions">
            <Button
              variant="secondary"
              size="sm"
              pending={recoveryPending}
              data-recovery-recheck=""
              onClick={() => setRecoveryRev(n => n + 1)}
            >
              重新核验演练状态
            </Button>
          </div>
        </div>

        {!recoveryResult && recoveryPending ? (
          <StateView variant="loading" title="正在读取只读恢复演练评估" layout="table" />
        ) : recoveryResult?.error ? (
          <StatusBanner tone={recoveryResult.unavailable ? 'neutral' : 'warning'} title="恢复演练数据源暂未配置">
            {recoveryResult.error}（未配置恢复证据源时系统绝不伪报通过。）
          </StatusBanner>
        ) : recoveryResult?.data ? (
          <RecoveryAssessmentView data={recoveryResult.data} />
        ) : null}
      </div>
    </section>
  );
}
