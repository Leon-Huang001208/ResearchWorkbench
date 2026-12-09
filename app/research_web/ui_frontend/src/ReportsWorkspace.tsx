import React, { useEffect, useState } from 'react';
import {
  Badge,
  Button,
  GlassCard,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, sanitizeHref } from './workspace-utils';
import type {
  ReportProjectDetailModel,
  ReportRunDetailModel,
  ReportsWorkspaceProps,
  WorkspaceNoticeTone,
} from './workspace-types';
import './styles/phase3-skills-reports.css';

export interface ReportsWorkspaceComponentProps extends ReportsWorkspaceProps {
  onReportAction?: (
    action: 'prepareWeeklyProduction' | 'publishWeeklyProduction',
    payload?: { projectId?: string; version?: number },
  ) => void;
}

type WeeklyProductionExtras = {
  enabled?: boolean;
  dataSource?: string;
  preparedVersion?: number | null;
};

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function reportHref(id = '', tab: 'production' | 'configuration' | 'history' = 'production', runId = ''): string {
  if (!id) return '#/reports';
  const params = new URLSearchParams({ tab });
  if (runId) params.set('run', runId);
  return `#/reports/${encodeURIComponent(id)}?${params.toString()}`;
}

function selectRun(detail: ReportProjectDetailModel, selectedRunId?: string): ReportRunDetailModel | null {
  if (selectedRunId) {
    return detail.runs.find((r) => r.id === selectedRunId) || null;
  }
  return detail.runs[0] || null;
}

function ReportDirectory({ props }: { props: ReportsWorkspaceProps }) {
  const [query, setQuery] = useState(props.directoryFilters.query || '');
  const [status, setStatus] = useState(props.directoryFilters.status || 'all');

  useEffect(() => {
    setQuery(props.directoryFilters.query || '');
    setStatus(props.directoryFilters.status || 'all');
  }, [props.directoryFilters.query, props.directoryFilters.status]);

  const queryLower = query.trim().toLocaleLowerCase();
  const visibleItems = props.items.filter(
    (item) =>
      (!queryLower ||
        `${item.name} ${item.description || ''}`.toLocaleLowerCase().includes(queryLower)) &&
      (!status || status === 'all' || item.status === status),
  );

  return (
    <div className="rwb-stack-md">
      <div className="rwb-sticky-page-head">
        <header className="rwb-section-head">
          <div>
            <span className="eyebrow">REPORTS</span>
            <h1>报告项目</h1>
            <p className="rwb-muted-sm">固定模板、每期生产与交付文件，在这里集中管理。</p>
          </div>
          <RefreshButton
            size="sm"
            label="刷新状态"
            loading={Boolean(props.loading)}
            disabled={props.busy || props.loading}
            data-refresh-report-workspace=""
            onClick={props.onRefresh}
          />
        </header>

        <form
          className="report-directory-filters"
          data-report-directory-filter=""
          onSubmit={(e) => {
            e.preventDefault();
            props.onDirectoryFilterChange?.({ query, status });
          }}
        >
          <label className="rwb-search-box">
            <ShellIcon name="search" />
            <input
              type="search"
              name="q"
              maxLength={120}
              aria-label="搜索报告项目"
              placeholder="搜索报告项目"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <label className="rwb-filter-field">
            <span className="sr-only">项目状态</span>
            <Select
              name="status"
              aria-label="项目状态"
              value={status}
              onChange={(e) => {
                const nextStatus = e.target.value;
                setStatus(nextStatus);
                props.onDirectoryFilterChange?.({ query, status: nextStatus });
              }}
            >
              <option value="all">全部状态</option>
              <option value="enabled">已启用</option>
              <option value="needs_attention">待补齐</option>
              <option value="draft">未发布</option>
              <option value="disabled">已停用</option>
            </Select>
          </label>
          <Button type="submit">筛选</Button>
          <span className="rwb-muted-sm" role="status">
            {visibleItems.length} 个报告项目
          </span>
        </form>
      </div>

      {props.loading && !visibleItems.length ? (
        <StateView variant="loading" layout="table" title="正在读取报告项目…" />
      ) : visibleItems.length ? (
        <DataTable
          ariaLabel="报告项目目录"
          columns={[
            { key: 'name', label: '报告项目', sortable: true },
            { key: 'status', label: '项目状态', sortable: true },
            { key: 'version', label: '当前版本' },
            { key: 'latestRun', label: '最近生产' },
            { key: 'finalization', label: '定稿状态' },
            { key: 'action', label: '操作', align: 'right' },
          ]}
          rows={visibleItems.map((item) => ({
            id: item.id,
            href: sanitizeHref(reportHref(item.id)),
            cells: {
              name: (
                <div className="rwb-stack-xs">
                  <strong>{item.name}</strong>
                  <span className="rwb-muted-sm">
                    {item.deliveryFormats.join(' · ') || '未声明交付格式'}
                  </span>
                </div>
              ),
              status: (
                <Badge
                  tone={
                    item.status === 'enabled'
                      ? 'success'
                      : item.status === 'needs_attention'
                        ? 'warning'
                        : 'neutral'
                  }
                  size="sm"
                >
                  {item.statusLabel}
                </Badge>
              ),
              version: item.currentVersion ? `v${item.currentVersion}` : '—',
              latestRun: item.latestRun
                ? `${item.latestRun.statusLabel} · ${item.latestRun.updatedAtLabel}`
                : '尚未运行',
              finalization: item.latestRun?.finalizationLabel || '未确认',
              action: (
                <a
                  className="rwb-button"
                  data-report-workflow-detail={item.id}
                  href={sanitizeHref(reportHref(item.id))}
                >
                  进入
                </a>
              ),
            },
          }))}
        />
      ) : (
        <StateView title="没有匹配的报告项目">
          <p>请调整筛选；此处只展示真实项目。</p>
        </StateView>
      )}

      <p className="rwb-muted-sm">
        项目已启用不代表本期已通过质量检查。历史验收稿与正式稿分别保留。
      </p>
    </div>
  );
}

function ProductionTab({
  detail,
  selectedRunId,
  busy,
  onSelectRun,
  onCancelRun,
  onRetryRun,
}: {
  detail: ReportProjectDetailModel;
  selectedRunId?: string;
  busy?: boolean;
  onSelectRun?: (runId: string) => void;
  onCancelRun?: (runId: string) => void;
  onRetryRun?: (runId: string) => void;
}) {
  const run = selectRun(detail, selectedRunId);
  if (selectedRunId && !run) {
    return (
      <StatusBanner tone="warning">
        生产记录不存在或不属于此项目。没有改用其他记录。
      </StatusBanner>
    );
  }

  const historical = run?.executionPurpose === 'historical_acceptance';
  const isInvalid = Boolean(run?.invalid);
  const clawSessionHref = run?.sessionId
    ? sanitizeHref(`#/claw?session=${encodeURIComponent(run.sessionId)}`)
    : undefined;

  return (
    <div className="rwb-stack-md">
      <div className="report-period">
        <div className="rwb-action-row">
          <h2>{run ? run.periodLabel : '尚无生产记录'}</h2>
          <Badge tone={historical ? 'warning' : 'neutral'} size="sm">
            {historical
              ? '历史验收稿 · 不得正式定稿'
              : run?.executionPurpose === 'production'
                ? '正式生产'
                : '用途未记录'}
          </Badge>
        </div>

        {detail.runs.length ? (
          <label className="report-record-select">
            <span>查看记录</span>
            <Select
              data-report-run-select=""
              aria-label="选择生产记录"
              value={run?.id || ''}
              onChange={(e) => onSelectRun?.(e.target.value)}
            >
              {detail.runs.map((item) => (
                <option key={item.id} value={item.id}>
                  {`v${item.version} · ${item.createdAtLabel || ''} · ${item.statusLabel}`}
                </option>
              ))}
            </Select>
          </label>
        ) : null}
      </div>

      {run && (run.version !== detail.currentVersion || historical) ? (
        <StatusBanner tone="warning">
          正在查看{historical ? '历史验收' : '历史版本'}记录 v{run.version}；下列检查仅属于这次生产，不代表当前版本已验收。
        </StatusBanner>
      ) : null}

      <dl className="report-quality-strip" aria-label="所选记录质量与交付状态">
        <div>
          <dt>01 数据就绪</dt>
          <dd>{run?.dataStatusLabel || '未确认'}</dd>
        </div>
        <div>
          <dt>02 内容质量</dt>
          <dd>{run?.qualityStatusLabel || '未确认'}</dd>
        </div>
        <div>
          <dt>03 文件交付</dt>
          <dd>{run?.deliveryStatusLabel || '未确认'}</dd>
        </div>
        <div>
          <dt>04 正式定稿</dt>
          <dd>{run?.finalizationStatusLabel || '未确认'}</dd>
        </div>
      </dl>

      <div className="report-production-grid">
        <GlassCard
          compact
          title="本次交付"
          actions={
            run ? (
              <Badge tone={!historical && !isInvalid ? 'info' : 'warning'} size="sm">
                {run.finalizationStatusLabel === '正式定稿' && !historical
                  ? '正式稿'
                  : historical
                    ? '历史验收稿'
                    : '未正式定稿'}
              </Badge>
            ) : null
          }
          footer={
            <a
              className="rwb-button"
              href={sanitizeHref(reportHref(detail.id, 'history'))}
            >
              查看全部历史记录
            </a>
          }
        >
          {run?.artifacts?.length ? (
            <ul className="report-output-files">
              {run.artifacts.map((file, idx) => {
                const safeDownloadHref =
                  !isInvalid && file.valid ? sanitizeHref(file.url) : undefined;
                const safePreviewHref =
                  !isInvalid && file.valid ? sanitizeHref(file.previewUrl) : undefined;
                const downloadAllowed = Boolean(safeDownloadHref);
                return (
                  <li key={`${file.name}-${idx}`}>
                    <span>{file.name}</span>
                    <div className="rwb-action-row">
                      {downloadAllowed && safePreviewHref ? (
                        <a
                          className="rwb-button"
                          target="_blank"
                          rel="noopener noreferrer"
                          href={safePreviewHref}
                        >
                          预览报告
                        </a>
                      ) : null}
                      {downloadAllowed && safeDownloadHref ? (
                        <a className="rwb-button" href={safeDownloadHref}>
                          <ShellIcon name="download" />
                          <span>下载文件</span>
                        </a>
                      ) : (
                        <span className="rwb-muted-sm">暂不可下载</span>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <StateView title="尚无本次交付文件">
              <p>文件生成后在此查看；旧文件不计作本次通过。</p>
            </StateView>
          )}
          {isInvalid ? (
            <StatusBanner tone="warning">
              所选记录的完整性检查未通过或已失效，下载已暂停。
            </StatusBanner>
          ) : null}
        </GlassCard>

        <GlassCard
          compact
          title="生产信息"
          actions={run ? <Badge size="sm">{run.statusLabel}</Badge> : null}
          footer={
            <div className="rwb-action-row">
              {clawSessionHref ? (
                <a className="rwb-button" href={clawSessionHref}>
                  查看 Claw 执行过程
                </a>
              ) : (
                <span className="rwb-muted-sm">尚未创建执行会话</span>
              )}
              {run?.canCancel ? (
                <Button
                  size="sm"
                  disabled={busy}
                  data-cancel-report-run={run.id}
                  onClick={() => onCancelRun?.(run.id)}
                >
                  取消运行
                </Button>
              ) : null}
              {run?.canRetry ? (
                <Button
                  size="sm"
                  disabled={busy}
                  data-retry-report-run={run.id}
                  onClick={() => onRetryRun?.(run.id)}
                >
                  {run.retryLabel || '手动重试'}
                </Button>
              ) : null}
            </div>
          }
        >
          <dl className="rwb-detail-facts">
            <div>
              <dt>配置版本</dt>
              <dd>{run?.version ? `v${run.version}` : '未记录'}</dd>
            </div>
            <div>
              <dt>数据来源</dt>
              <dd>{run?.weeklyDataSourceLabel || '未记录'}</dd>
            </div>
            <div>
              <dt>市场截止</dt>
              <dd>{run?.weeklyCutoff || '未记录'}</dd>
            </div>
            <div>
              <dt>实际冻结</dt>
              <dd>{run?.frozenAt || '未确认'}</dd>
            </div>
            <div>
              <dt>最近更新</dt>
              <dd>{run?.updatedAtLabel || '未记录'}</dd>
            </div>
          </dl>
        </GlassCard>
      </div>

      {run?.missing?.length ? (
        <StatusBanner tone="warning" title="当前缺口">
          <ul>
            {run.missing.map((gap, idx) => (
              <li key={`gap-${idx}`}>{gap}</li>
            ))}
          </ul>
        </StatusBanner>
      ) : null}

      {run ? (
        <details className="report-original-evidence">
          <summary>原始检查与失败信息</summary>
          <div className="rwb-stack-sm">
            <p className="rwb-muted-sm">{run.failureCode || '没有已记录的失败代码'}</p>
            <dl className="rwb-detail-facts">
              <div>
                <dt>运行用途</dt>
                <dd>
                  {historical ? '历史验收稿（不得作为正式定稿）' : '正式生产'}
                </dd>
              </div>
              <div>
                <dt>内容质量</dt>
                <dd>{run.qualityStatusLabel}</dd>
              </div>
              <div>
                <dt>正式定稿</dt>
                <dd>{run.finalizationStatusLabel}</dd>
              </div>
              <div>
                <dt>Excel 刷新</dt>
                <dd>刷新清单 {run.evidenceSummary?.refreshManifestCount ?? 0}</dd>
              </div>
              <div>
                <dt>子代理协作</dt>
                <dd>
                  {Array.isArray(run.evidenceSummary?.subagents)
                    ? run.evidenceSummary.subagents
                        .map((s) => `${s.name}（${s.status}）`)
                        .join('、') || 0
                    : (run.evidenceSummary?.subagents ?? 0)}
                </dd>
              </div>
              <div>
                <dt>共享快照</dt>
                <dd>
                  {run.evidenceSummary?.datasetSnapshotSha256
                    ? `${run.evidenceSummary.datasetSnapshotSha256.slice(0, 16)}…`
                    : '尚未生成'}
                </dd>
              </div>
            </dl>
          </div>
        </details>
      ) : null}
    </div>
  );
}

function ConfigurationTab({
  detail,
  busy,
  onProbeProvider,
  onSaveSchedule,
  onReportAction,
}: {
  detail: ReportProjectDetailModel;
  busy?: boolean;
  onProbeProvider?: (providerId: string) => void;
  onSaveSchedule?: ReportsWorkspaceProps['onSaveSchedule'];
  onReportAction?: ReportsWorkspaceComponentProps['onReportAction'];
}) {
  const weekly = (
    detail as ReportProjectDetailModel & { weeklyProduction?: WeeklyProductionExtras }
  ).weeklyProduction;
  const [kind, setKind] = useState<'manual' | 'once' | 'weekly'>(detail.schedule.kind);
  const [onceAt, setOnceAt] = useState(detail.schedule.onceAt);
  const [weekday, setWeekday] = useState(detail.schedule.weekday);
  const [hour, setHour] = useState(detail.schedule.hour);
  const [minute, setMinute] = useState(detail.schedule.minute);
  const [enabled, setEnabled] = useState(detail.schedule.enabled);

  useEffect(() => {
    setKind(detail.schedule.kind);
    setOnceAt(detail.schedule.onceAt);
    setWeekday(detail.schedule.weekday);
    setHour(detail.schedule.hour);
    setMinute(detail.schedule.minute);
    setEnabled(detail.schedule.enabled);
  }, [detail.id, detail.schedule]);

  return (
    <div className="rwb-stack-md">
      {detail.weeklyProductionSummary ? (
        <GlassCard compact title="周报自动生产合同" data-weekly-current-acceptance="">
          <p>{detail.weeklyProductionSummary}</p>
          <div className="rwb-action-row">
            {!weekly?.enabled || weekly?.dataSource !== 'wind_excel' ? (
              <Button
                size="sm"
                data-prepare-weekly-production={detail.id}
                disabled={busy}
                onClick={() =>
                  onReportAction?.('prepareWeeklyProduction', { projectId: detail.id })
                }
              >
                准备自动生产版本
              </Button>
            ) : null}
            {typeof weekly?.preparedVersion === 'number' &&
            Number.isInteger(weekly.preparedVersion) ? (
              <Button
                size="sm"
                variant="primary"
                data-publish-weekly-production={String(weekly.preparedVersion)}
                disabled={busy}
                onClick={() =>
                  onReportAction?.('publishWeeklyProduction', {
                    projectId: detail.id,
                    version: weekly.preparedVersion as number,
                  })
                }
              >
                发布生产合同 v{weekly.preparedVersion}
              </Button>
            ) : null}
          </div>
        </GlassCard>
      ) : null}

      <div className="report-workflow-detail-grid">
        <GlassCard compact title="模板与底稿">
          {detail.resources.length ? (
            <ul className="rwb-resource-list">
              {detail.resources.map((res, idx) => (
                <li key={`${res.path}-${idx}`} className={res.excluded ? 'resource-excluded' : ''}>
                  <Badge size="sm">{res.roleLabel}</Badge>
                  <strong>{res.path}</strong>
                  <span className="rwb-muted-sm">{res.sizeLabel}</span>
                </li>
              ))}
            </ul>
          ) : (
            <StatusBanner tone="warning">当前版本没有资源清单。</StatusBanner>
          )}
        </GlassCard>

        <GlassCard compact title="数据与插件要求">
          {detail.providers.length ? (
            <ul className="rwb-resource-list">
              {detail.providers.map((prov) => (
                <li key={prov.id}>
                  <div>
                    <strong>{prov.name}</strong>
                    <p className="rwb-muted-sm">
                      {prov.ready ? '依赖已就绪' : '依赖不可用'} · {prov.health}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    disabled={busy || !prov.ready}
                    data-probe-report-provider={prov.id}
                    onClick={() => onProbeProvider?.(prov.id)}
                  >
                    检测 {prov.name}
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="rwb-muted-sm">该报告不需要 Excel Provider。</p>
          )}
          {detail.workbookPolicies?.length ? (
            <div className="rwb-editor-section">
              <h3>工作簿策略</h3>
              <ul className="rwb-resource-list">
                {detail.workbookPolicies.map((policy, idx) => (
                  <li key={`wb-policy-${idx}`}>
                    <strong>{policy.workbook}</strong>
                    <span className="rwb-muted-sm">{policy.providersText}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </GlassCard>

        <GlassCard compact title="报告结构">
          {detail.blocks.length ? (
            <ol className="rwb-block-list">
              {detail.blocks.map((blk, idx) => (
                <li key={`${blk.title}-${idx}`}>
                  <span>{blk.kind}</span> · <strong>{blk.title}</strong> ·{' '}
                  <small>{blk.required ? '必需' : '可选'}</small>
                </li>
              ))}
            </ol>
          ) : (
            <StatusBanner tone="warning">尚未解析出可组装的报告区块。</StatusBanner>
          )}
        </GlassCard>

        <GlassCard compact title="一次 / 每周日程">
          <p className="rwb-muted-sm">
            {detail.schedule.enabled
              ? `${detail.schedule.kind} · ${detail.schedule.timezone}`
              : '未启用；仅手动运行'}
          </p>
          <form
            className="report-schedule-form"
            data-report-schedule-form={detail.id}
            onSubmit={(e) => {
              e.preventDefault();
              onSaveSchedule?.(detail.id, {
                kind,
                onceAt: kind === 'once' ? onceAt : undefined,
                weekday: kind === 'weekly' ? weekday : undefined,
                hour: kind === 'weekly' ? hour : undefined,
                minute: kind === 'weekly' ? minute : undefined,
                enabled: kind !== 'manual' && enabled,
              });
            }}
          >
            <label className="rwb-field">
              <span>方式</span>
              <Select
                name="kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as 'manual' | 'once' | 'weekly')}
              >
                <option value="manual">仅手动</option>
                <option value="once">一次性</option>
                <option value="weekly">每周</option>
              </Select>
            </label>
            <label className="rwb-field">
              <span>一次执行时间</span>
              <input
                type="datetime-local"
                name="once_at"
                value={onceAt}
                onChange={(e) => setOnceAt(e.target.value)}
              />
            </label>
            <label className="rwb-field">
              <span>星期</span>
              <Select
                name="weekday"
                value={String(weekday)}
                onChange={(e) => setWeekday(Number(e.target.value))}
              >
                {['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((lbl, idx) => (
                  <option key={lbl} value={String(idx)}>
                    {lbl}
                  </option>
                ))}
              </Select>
            </label>
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>小时</span>
                <input
                  type="number"
                  name="hour"
                  min={0}
                  max={23}
                  value={hour}
                  onChange={(e) => setHour(Number(e.target.value))}
                />
              </label>
              <label className="rwb-field">
                <span>分钟</span>
                <input
                  type="number"
                  name="minute"
                  min={0}
                  max={59}
                  value={minute}
                  onChange={(e) => setMinute(Number(e.target.value))}
                />
              </label>
            </div>
            <label className="rwb-check-label">
              <input
                type="checkbox"
                name="enabled"
                checked={enabled}
                disabled={!detail.schedule.canEnable}
                onChange={(e) => setEnabled(e.target.checked)}
              />
              <span>启用自动运行</span>
            </label>
            <Button type="submit" size="sm" disabled={busy}>
              保存日程
            </Button>
          </form>
          <p className="rwb-muted-sm">
            {detail.schedule.canEnable
              ? '已通过手动完整运行，可配置项目日程。'
              : '手动完整运行通过后才能启用日程。'}
          </p>
        </GlassCard>

        <GlassCard compact title="不可变版本">
          {detail.versions.length ? (
            <div className="rwb-stack-sm">
              {detail.versions.map((v) => (
                <div key={v.version} className="rwb-list-row">
                  <strong>v{v.version}</strong>
                  <span className="rwb-muted-sm">
                    {v.current ? '当前' : ''}
                    {v.published ? ' · 已发布' : ' · 未发布'}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="rwb-muted-sm">尚无版本。</p>
          )}
        </GlassCard>
      </div>
    </div>
  );
}

function HistoryTab({
  detail,
  busy,
  onSelectRun,
  onCancelRun,
  onRetryRun,
}: {
  detail: ReportProjectDetailModel;
  busy?: boolean;
  onSelectRun?: (runId: string) => void;
  onCancelRun?: (runId: string) => void;
  onRetryRun?: (runId: string) => void;
}) {
  return (
    <div className="report-workflow-detail-grid">
      <GlassCard compact title="运行与交付">
        {detail.runs.length ? (
          <div className="rwb-stack-sm">
            {detail.runs.map((run) => (
              <div key={run.id} className="rwb-list-row">
                <div>
                  <strong>{run.id}</strong>
                  <p className="rwb-muted-sm">
                    {`v${run.version} · ${run.trigger} · ${
                      run.executionPurpose === 'historical_acceptance'
                        ? '历史验收稿（不得作为正式定稿）'
                        : '正式生产'
                    } · ${run.statusLabel}`}
                  </p>
                </div>
                <div className="rwb-action-row">
                  <Badge
                    tone={
                      run.status === 'completed'
                        ? 'success'
                        : run.canCancel
                          ? 'info'
                          : 'danger'
                    }
                    size="sm"
                  >
                    {run.deliveryStatusLabel}
                  </Badge>
                  {run.canCancel ? (
                    <Button
                      size="sm"
                      disabled={busy}
                      data-cancel-report-run={run.id}
                      onClick={() => onCancelRun?.(run.id)}
                    >
                      取消运行
                    </Button>
                  ) : null}
                  {run.canRetry ? (
                    <Button
                      size="sm"
                      disabled={busy}
                      data-retry-report-run={run.id}
                      onClick={() => onRetryRun?.(run.id)}
                    >
                      {run.retryLabel || '失败重试'}
                    </Button>
                  ) : null}
                  <a
                    className="rwb-button"
                    data-report-workflow-detail={detail.id}
                    href={sanitizeHref(reportHref(detail.id, 'production', run.id))}
                    onClick={() => onSelectRun?.(run.id)}
                  >
                    查看本次生产
                  </a>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">尚无真实运行。旧历史产物不会计入本次交付。</p>
        )}
      </GlassCard>

      <GlassCard compact title="历史产物">
        {detail.historicalArtifacts.length ? (
          <div className="rwb-stack-sm">
            {detail.historicalArtifacts.map((art, idx) => (
              <div key={`${art.name}-${idx}`} className="rwb-list-row">
                <strong>{art.name}</strong>
                <span className="rwb-muted-sm">{art.sizeLabel} · 只读历史</span>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">尚无历史产物索引。</p>
        )}
      </GlassCard>
    </div>
  );
}

export function ReportsWorkspace(props: ReportsWorkspaceComponentProps) {
  if (!props.allowed) {
    return (
      <section className="report-workspace rwb-reports-workspace" data-rwb-react-reports="true" data-report-workspace="">
        <h1>报告生产</h1>
        <StatusBanner tone="warning">当前账户没有报告生产管理权限。</StatusBanner>
      </section>
    );
  }

  if (props.invalid) {
    return (
      <section className="report-workspace rwb-reports-workspace" data-rwb-react-reports="true" data-report-workspace="">
        <h1>报告地址无效</h1>
        <a className="rwb-button" href={sanitizeHref('#/reports')}>
          返回报告项目
        </a>
      </section>
    );
  }

  const noticeNodes = (
    <>
      {(props.notices || []).map((n, idx) => (
        <StatusBanner key={n.id || `rep-notice-${idx}`} tone={toTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}
      {props.error ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button size="sm" data-refresh-report-workspace="" onClick={props.onRefresh}>
              重试读取
            </Button>
          }
        >
          {props.error}
        </StatusBanner>
      ) : null}
    </>
  );

  if (!props.projectId) {
    return (
      <section
        className="report-workspace rwb-reports-workspace"
        data-rwb-react-reports="true"
        data-report-workspace=""
        aria-label="报告项目目录"
      >
        {noticeNodes}
        <ReportDirectory props={props} />
      </section>
    );
  }

  const detail = props.detail;
  if (!detail || detail.id !== props.projectId) {
    return (
      <section
        className="report-workspace rwb-reports-workspace"
        data-rwb-react-reports="true"
        data-report-workspace=""
      >
        {noticeNodes}
        {props.loading ? (
          <StateView variant="loading" layout="detail" title="正在读取报告项目…" />
        ) : (
          <StateView title="报告项目不存在或不可访问。">
            <a className="rwb-button" href={sanitizeHref('#/reports')}>
              返回报告项目
            </a>
          </StateView>
        )}
      </section>
    );
  }

  const tab = props.activeTab;

  return (
    <section
      className="report-workspace rwb-reports-workspace"
      data-rwb-react-reports="true"
      data-report-workspace=""
      aria-label="报告项目详情"
    >
      <div className="rwb-sticky-page-head">
        <a className="rwb-button" href={sanitizeHref('#/reports')}>
          <ShellIcon name="chevronLeft" />
          <span>报告项目</span>
        </a>

        <header className="rwb-section-head">
          <div>
            <span className="eyebrow">REPORT PROJECT</span>
            <h1>{detail.name}</h1>
            <p className="rwb-muted-sm">
              固定模板与底稿，每期独立生产、核验和交付。{' '}
              <Badge size="sm">
                {detail.currentVersion ? `v${detail.currentVersion}` : '未发布'}
              </Badge>
            </p>
          </div>
          <div className="rwb-action-row">
            <RefreshButton
              size="sm"
              label="刷新状态"
              loading={Boolean(props.loading)}
              disabled={props.busy || props.loading}
              data-refresh-report-workspace=""
              onClick={props.onRefresh}
            />
            <Button
              variant="primary"
              data-report-trigger=""
              data-run-historical-report-workflow={detail.isWeeklyExcel ? detail.id : undefined}
              data-run-report-workflow={detail.isWeeklyExcel ? undefined : detail.id}
              disabled={props.busy || props.loading || !detail.ready}
              onClick={() => props.onTriggerRun?.(detail.id, detail.isWeeklyExcel)}
            >
              {detail.isWeeklyExcel ? '生成历史验收稿' : '生产新一期'}
            </Button>
          </div>
        </header>

        <nav className="report-workspace-tabs" role="tablist" aria-label="报告项目栏目">
          {(
            [
              ['production', '生产与交付'],
              ['configuration', '模板与配置'],
              ['history', '历史记录'],
            ] as const
          ).map(([key, label]) => {
            const active = tab === key;
            return (
              <a
                key={key}
                role="tab"
                aria-selected={active}
                aria-current={active ? 'page' : undefined}
                href={sanitizeHref(reportHref(detail.id, key, props.selectedRunId))}
                className={`rwb-subnav-tab${active ? ' is-active' : ''}`}
                onClick={(e) => {
                  if (props.onTabChange) {
                    e.preventDefault();
                    props.onTabChange(key);
                  }
                }}
              >
                {label}
              </a>
            );
          })}
        </nav>
      </div>

      {noticeNodes}

      {props.loading ? (
        <p className="rwb-muted-sm" role="status">
          正在刷新状态…
        </p>
      ) : null}

      {tab === 'production' ? (
        <ProductionTab
          detail={detail}
          selectedRunId={props.selectedRunId}
          busy={props.busy}
          onSelectRun={props.onSelectRun}
          onCancelRun={props.onCancelRun}
          onRetryRun={props.onRetryRun}
        />
      ) : tab === 'configuration' ? (
        <ConfigurationTab
          detail={detail}
          busy={props.busy}
          onProbeProvider={props.onProbeProvider}
          onSaveSchedule={props.onSaveSchedule}
          onReportAction={props.onReportAction}
        />
      ) : (
        <HistoryTab
          detail={detail}
          busy={props.busy}
          onSelectRun={props.onSelectRun}
          onCancelRun={props.onCancelRun}
          onRetryRun={props.onRetryRun}
        />
      )}
    </section>
  );
}
