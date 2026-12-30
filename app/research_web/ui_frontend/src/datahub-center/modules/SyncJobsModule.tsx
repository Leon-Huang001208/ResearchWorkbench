import { memo, useState } from 'react';
import { Badge, Button, StateView, StatusBanner, ToggleSwitch } from '../../components';
import { formatShanghaiTimestamp } from '../model';
import type { AggregatedSyncJob, LocalStoreStatusData } from '../types';

export interface SyncJobsModuleProps {
  localStore: LocalStoreStatusData | null;
  jobs: AggregatedSyncJob[];
  onTogglePauseJob: (datasetId: string, paused: boolean) => void;
  onTriggerSync?: (options: { datasetId?: string; dryRun: boolean }) => Promise<string>;
}

function SyncJobsModuleImpl({
  localStore,
  jobs,
  onTogglePauseJob,
  onTriggerSync,
}: SyncJobsModuleProps) {
  const [syncPendingId, setSyncPendingId] = useState<string | null>(null);
  const [syncNotice, setSyncNotice] = useState<{ tone: 'success' | 'warning'; text: string } | null>(null);

  const scheduler = localStore?.scheduler;
  const recentRuns = localStore?.recent_runs || [];
  const inFlightTasks = scheduler?.in_flight_tasks ?? 0;
  const isUnifiedLake = localStore?.storage_backend === 'option_a_unified_lake';

  const handleRun = async (datasetId?: string, dryRun = true) => {
    if (!onTriggerSync || syncPendingId) return;
    const key = `${datasetId || 'all'}:${dryRun ? 'dry' : 'sync'}`;
    setSyncPendingId(key);
    setSyncNotice(null);
    try {
      const msg = await onTriggerSync({ datasetId, dryRun });
      setSyncNotice({ tone: 'success', text: msg });
    } catch (err) {
      setSyncNotice({
        tone: 'warning',
        text: err instanceof Error ? err.message : '同步请求未完成',
      });
    } finally {
      setSyncPendingId(null);
    }
  };

  return (
    <div className="rwb-dhc-section" data-datahub-module="sync">
      <StatusBanner
        tone="neutral"
        title={
          isUnifiedLake
            ? 'Option-A 统一数据湖定时管道托管（只读观测）'
            : '安全暂停 / 恢复策略（不中断运行中任务）'
        }
        data-sync-pause-disclosure=""
      >
        <span>
          {isUnifiedLake
            ? `${scheduler?.schedule_label || '盘前 08:30 · 盘后 17:15（pit_lake_schedule.py）'} 自动增量维护 WorkDisk SQLite + Parquet/DuckDB；当前在途任务：${inFlightTasks}，本页保持只读观测，绝不强行中断正在执行中的同步任务。`
            : `暂停或恢复同步计划仅影响后续定时调度触发，绝不强行中断正在执行中的同步任务（当前在途任务：${inFlightTasks}）。手动补数与干跑校验均要求显式用户操作（X-Research-User-Action）。`}
        </span>
      </StatusBanner>

      {syncNotice ? (
        <StatusBanner tone={syncNotice.tone} onDismiss={() => setSyncNotice(null)}>
          {syncNotice.text}
        </StatusBanner>
      ) : null}

      <div className="rwb-dhc-kpi-band" aria-label="同步调度状态">
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">后台调度器</span>
          <span className={`rwb-dhc-kpi-val${scheduler?.active ? ' is-success' : ''}`}>
            {scheduler?.active ? '运行中' : '未激活'}
          </span>
          {isUnifiedLake && scheduler?.launchd_jobs?.length ? (
            <span className="rwb-dhc-subtitle rwb-dhc-num">
              {scheduler.launchd_jobs.length} 个 launchd 作业
            </span>
          ) : null}
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">在途运行任务</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{inFlightTasks}</span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">已登记同步作业</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{jobs.length}</span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">最近心跳时间</span>
          <span
            className="rwb-dhc-kpi-val rwb-dhc-num rwb-dhc-nowrap"
            data-sync-last-tick=""
            data-tooltip={scheduler?.last_tick_at || undefined}
          >
            {formatShanghaiTimestamp(scheduler?.last_tick_at)}
          </span>
        </div>
      </div>

      <section className="rwb-dhc-section" aria-label="同步作业计划与重试聚合">
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">同步作业列表（重试次数已聚合）</h3>
          {isUnifiedLake ? (
            <Badge tone="neutral" size="sm" data-sync-unified-managed="">
              定时管道托管
            </Badge>
          ) : onTriggerSync ? (
            <div className="rwb-dhc-toolbar-group">
              <Button
                variant="secondary"
                size="sm"
                pending={syncPendingId === 'all:dry'}
                data-sync-dry-run-all=""
                onClick={() => void handleRun(undefined, true)}
              >
                预检计划
              </Button>
            </div>
          ) : null}
        </div>

        {jobs.length === 0 ? (
          <StateView variant="empty" title="暂无已登记的同步作业">
            初始化本地存储或执行首次增量同步后，将在此展示各数据集的调度周期、上次状态与聚合重试统计。
          </StateView>
        ) : (
          <div className="rwb-dhc-table-scroll">
            <table className="rwb-dhc-table" data-sync-jobs-table="">
              <thead>
                <tr>
                  <th>数据集 / 调度周期</th>
                  <th>上次运行状态</th>
                  <th className="is-num">聚合重试次数</th>
                  <th>最近成功时间</th>
                  <th>计划开关</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.jobId} data-sync-job-row={job.datasetId}>
                    <td>
                      <div className="rwb-dhc-mono">{job.datasetId}</div>
                      <div className="rwb-dhc-subtitle">
                        {job.cadence} · 默认源 {job.defaultSource} · {job.coverageWindow}
                      </div>
                    </td>
                    <td>
                      <Badge
                        tone={
                          job.lastStatus === 'failed'
                            ? 'danger'
                            : job.lastStatus === 'degraded'
                              ? 'warning'
                              : 'success'
                        }
                        size="sm"
                      >
                        {job.lastStatus}
                      </Badge>
                      {job.inFlight ? (
                        <div className="rwb-dhc-subtitle">在途运行中（暂停不中断当前批次）</div>
                      ) : null}
                      {job.lastErrorCode ? (
                        <div className="rwb-dhc-subtitle rwb-dhc-mono">{job.lastErrorCode}</div>
                      ) : null}
                    </td>
                    <td className="is-num" data-sync-retry-count={job.datasetId}>
                      {job.retryCount}
                    </td>
                    <td
                      className="rwb-dhc-num rwb-dhc-nowrap"
                      data-sync-last-success={job.datasetId}
                      data-tooltip={job.lastSuccessAt || undefined}
                    >
                      {formatShanghaiTimestamp(job.lastSuccessAt)}
                    </td>
                    <td>
                      {isUnifiedLake ? (
                        <Badge tone="neutral" size="sm">
                          自动调度
                        </Badge>
                      ) : (
                        <ToggleSwitch
                          label={job.paused ? '已暂停' : '计划启用'}
                          checked={!job.paused}
                          data-sync-pause-toggle={job.datasetId}
                          onChange={(event) => onTogglePauseJob(job.datasetId, !event.currentTarget.checked)}
                        />
                      )}
                    </td>
                    <td>
                      {isUnifiedLake ? (
                        <span className="rwb-dhc-subtitle rwb-dhc-nowrap">只读观测</span>
                      ) : onTriggerSync ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          pending={syncPendingId === `${job.datasetId}:dry`}
                          onClick={() => void handleRun(job.datasetId, true)}
                        >
                          预检
                        </Button>
                      ) : (
                        <span className="rwb-dhc-subtitle">--</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {recentRuns.length > 0 ? (
        <section className="rwb-dhc-section" aria-label="最近同步批次记录">
          <div className="rwb-dhc-section-head">
            <h3 className="rwb-dhc-section-title">最近执行批次（只读）</h3>
          </div>
          <div className="rwb-dhc-list">
            {recentRuns.slice(0, 6).map((run) => (
              <div key={run.run_id} className="rwb-dhc-list-row">
                <div className="rwb-dhc-list-copy">
                  <div className="rwb-dhc-list-head">
                    <code className="rwb-dhc-mono">{run.run_id}</code>
                    <Badge
                      tone={run.status === 'failed' ? 'danger' : run.status === 'degraded' ? 'warning' : 'success'}
                      size="sm"
                    >
                      {run.status}
                    </Badge>
                    <span className="rwb-dhc-subtitle">{run.mode}</span>
                  </div>
                  <span className="rwb-dhc-subtitle rwb-dhc-num" data-tooltip={run.started_at || undefined}>
                    开始：{formatShanghaiTimestamp(run.started_at)} · 成功 {run.datasets_succeeded ?? 0}/
                    {run.datasets_attempted ?? 0} · 新增 {run.records_inserted ?? 0} 条
                  </span>
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}

export const SyncJobsModule = memo(SyncJobsModuleImpl);
