import { Fragment, useEffect, useState } from 'react';
import { StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import type { OperationsMetricsData } from '../workspace-types';
import {
  formatCleanupTime,
  formatQuotaMb,
  formatSharePct,
  parseSnapshotCount,
  parseStorageBytes,
  readAccountQuotaFromGlobal,
  withBaseOpsPath,
  type AccountQuotaSnapshot,
} from './storage-utils';

export function OperationsServicesStrip({
  services,
}: {
  services: OperationsMetricsData['services'];
}) {
  if (!services.length) {
    return <h2 className="rwb-sp-ops-sec-title">运行与用量</h2>;
  }
  return (
    <div className="rwb-sp-ops-status-strip" aria-label="服务状态">
      {services.map((svc, idx) => (
        <Fragment key={svc.id}>
          {idx > 0 ? <span className="rwb-sp-ops-sep" aria-hidden="true" /> : null}
          <span className={`rwb-sp-ops-svc${svc.healthPassed ? '' : ' is-danger'}`}>
            {!svc.healthPassed ? (
              <span className="rwb-sp-dot is-danger" aria-hidden="true" />
            ) : null}
            <span className="rwb-sp-ops-svc-name">{svc.label}</span>
            <span className="rwb-sp-ops-svc-port">:{svc.port}</span>
            <span className="rwb-sp-ops-svc-state">
              {!svc.healthPassed ? '异常' : svc.processRunning ? '运行中' : '健康 · 进程未确认'}
            </span>
          </span>
        </Fragment>
      ))}
    </div>
  );
}

export function OperationsDataHubBody({
  datahub,
}: {
  datahub: OperationsMetricsData['datahub'];
}) {
  const [errorsExpanded, setErrorsExpanded] = useState(false);

  const sourceItems = (datahub.sources || []).map((item, idx) => ({
    ...item,
    count: parseSnapshotCount(item.snapshots),
    toneIndex: idx % 4,
  }));
  const totalSourceSnapshots = sourceItems.reduce((sum, item) => sum + item.count, 0);

  return (
    <>
      <div className="rwb-sp-ops-stats">
        <div className="rwb-sp-ops-stat">
          <span className="rwb-sp-ops-stat-label">查询调用</span>
          <strong className="rwb-sp-ops-stat-val">{datahub.calls}</strong>
        </div>
        <div className="rwb-sp-ops-stat">
          <span className="rwb-sp-ops-stat-label">快照数</span>
          <strong className="rwb-sp-ops-stat-val">{datahub.snapshotsCount}</strong>
        </div>
        <div className="rwb-sp-ops-stat">
          <span className="rwb-sp-ops-stat-label">返回行数</span>
          <strong className="rwb-sp-ops-stat-val">{datahub.snapshotRows}</strong>
        </div>
        <div className="rwb-sp-ops-stat">
          <span className="rwb-sp-ops-stat-label">快照体积</span>
          <strong className="rwb-sp-ops-stat-val">{datahub.snapshotBytes}</strong>
        </div>
      </div>

      {sourceItems.length > 0 ? (
        <div className="rwb-sp-ops-dist-block">
          {totalSourceSnapshots > 0 ? (
            <div className="rwb-sp-ops-dist-bar" aria-hidden="true">
              {sourceItems.map((item) => {
                const pct = Math.max(
                  2,
                  Math.round((item.count / totalSourceSnapshots) * 1000) / 10,
                );
                return (
                  <div
                    key={item.source}
                    className={`rwb-sp-ops-dist-seg is-tone-${item.toneIndex}`}
                    style={{ width: `${pct}%` }}
                  />
                );
              })}
            </div>
          ) : null}
          <div className="rwb-sp-ops-legend">
            {sourceItems.map((item) => (
              <span key={item.source} className="rwb-sp-ops-legend-item">
                <span
                  className={`rwb-sp-ops-legend-dot is-tone-${item.toneIndex}`}
                  aria-hidden="true"
                />
                <span className="rwb-sp-ops-legend-name">{item.source}</span>
                <span className="rwb-sp-ops-legend-meta">
                  {totalSourceSnapshots > 0 && item.count > 0
                    ? `${item.count} · ${formatSharePct(item.count, totalSourceSnapshots)}`
                    : item.snapshots}
                </span>
              </span>
            ))}
          </div>
        </div>
      ) : null}

      {datahub.recentErrors.length > 0 ? (
        <div className="rwb-sp-ops-err-block">
          <button
            type="button"
            className="rwb-sp-ops-err-trigger"
            aria-expanded={errorsExpanded}
            onClick={() => setErrorsExpanded((prev) => !prev)}
          >
            <span className="rwb-sp-ops-err-left">
              <span className="rwb-sp-dot is-danger" aria-hidden="true" />
              <span className="rwb-sp-ops-err-title">最近失败记录</span>
              <span className="rwb-sp-ops-err-sub">
                {datahub.recentErrors.length} 条 · 脱敏错误码
              </span>
            </span>
            <span className="rwb-sp-ops-err-toggle">
              <span>{errorsExpanded ? '收起' : '展开'}</span>
              <ShellIcon
                name="chevronDown"
                className={`rwb-sp-collapsible-chevron${errorsExpanded ? ' is-rotated' : ''}`}
              />
            </span>
          </button>
          {errorsExpanded ? (
            <div className="rwb-sp-ops-err-list">
              {datahub.recentErrors.map((errItem, idx) => (
                <div key={`${errItem.capability}-${idx}`} className="rwb-sp-ops-err-row">
                  <span className="rwb-sp-ops-err-cap">
                    {errItem.capability}
                    <span className="rwb-sp-ops-err-src">
                      {' '}
                      · {errItem.source || '未知来源'}
                    </span>
                  </span>
                  <span className="rwb-sp-ops-err-right">
                    {errItem.at ? (
                      <span className="rwb-sp-ops-err-time">{formatCleanupTime(errItem.at)}</span>
                    ) : null}
                    <span className="rwb-sp-ops-err-code">{errItem.failureCode}</span>
                  </span>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </>
  );
}

export function OperationsPersonalQuota({
  accountProp,
  data,
}: {
  accountProp: unknown;
  data: OperationsMetricsData | null;
}) {
  const [personalQuota, setPersonalQuota] = useState<AccountQuotaSnapshot | null>(() =>
    readAccountQuotaFromGlobal(accountProp),
  );

  useEffect(() => {
    const syncSnapshot = readAccountQuotaFromGlobal(accountProp);
    if (syncSnapshot) {
      setPersonalQuota(syncSnapshot);
    }
    const hasMultiuserContext = Boolean(
      (globalThis as { __RWB_ACCOUNT__?: unknown }).__RWB_ACCOUNT__,
    );
    if (!hasMultiuserContext || typeof fetch !== 'function') return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    fetch(withBaseOpsPath('/api/server/me'), {
      credentials: 'same-origin',
      cache: 'no-store',
      ...(controller ? { signal: controller.signal } : {}),
    })
      .then((res) => (res.ok ? res.json().catch(() => null) : null))
      .then((payload) => {
        const next = readAccountQuotaFromGlobal(payload);
        if (next) setPersonalQuota(next);
      })
      .catch(() => {
        // Silent fallback to synchronous __RWB_ACCOUNT__ snapshot
      });
    return () => {
      controller?.abort();
    };
  }, [accountProp, data]);

  if (!personalQuota) return null;

  if (personalQuota.isPrimary) {
    return (
      <div className="rwb-ops-quota-row" data-ops-personal-quota="primary">
        <div className="rwb-ops-quota-head">
          <span className="rwb-ops-quota-label">宿主常驻存储（主账号）</span>
          <span className="rwb-ops-quota-value">
            已用 {formatQuotaMb(personalQuota.usedBytes)} MB · 不受租户写配额限制
          </span>
        </div>
      </div>
    );
  }

  return (
    <>
      {personalQuota.status === 'warning' ? (
        <StatusBanner tone="warning">
          个人空间配额接近上限（已用 {formatQuotaMb(personalQuota.usedBytes)} MB / 上限{' '}
          {formatQuotaMb(personalQuota.quotaBytes)} MB），可点击上方「选择清理」释放旧缓存或历史产物。
        </StatusBanner>
      ) : personalQuota.status === 'exceeded' ? (
        <StatusBanner tone="danger">
          个人空间配额已满（已用 {formatQuotaMb(personalQuota.usedBytes)} MB / 上限{' '}
          {formatQuotaMb(personalQuota.quotaBytes)} MB），新文件写入将受限，请点击「选择清理」或联系管理员扩容。
        </StatusBanner>
      ) : null}
      <div className="rwb-ops-quota-row" data-ops-personal-quota="">
        <div className="rwb-ops-quota-head">
          <span className="rwb-ops-quota-label">个人空间配额</span>
          <span className="rwb-ops-quota-value">
            已用 {formatQuotaMb(personalQuota.usedBytes)} MB / 上限{' '}
            {formatQuotaMb(personalQuota.quotaBytes)} MB
          </span>
        </div>
        <div className="rwb-ops-quota-track" aria-hidden="true">
          <div
            className="rwb-ops-quota-fill"
            data-tone={
              personalQuota.status === 'exceeded'
                ? 'danger'
                : personalQuota.status === 'warning'
                  ? 'warning'
                  : 'normal'
            }
            style={{
              width: `${Math.min(
                100,
                Math.max(
                  0,
                  Math.round((personalQuota.usedBytes / personalQuota.quotaBytes) * 100),
                ),
              )}%`,
            }}
          />
        </div>
      </div>
    </>
  );
}

export function OperationsStorageList({
  totalStorageBytes,
  nonEmptyStorage,
  visibleStorage,
}: {
  totalStorageBytes: number;
  nonEmptyStorage: OperationsMetricsData['storage'];
  visibleStorage: OperationsMetricsData['storage'];
}) {
  return (
    <>
      {totalStorageBytes > 0 && nonEmptyStorage.length > 0 ? (
        <div className="rwb-sp-ops-dist-bar" aria-hidden="true">
          {nonEmptyStorage.map((item, idx) => {
            const bytes = parseStorageBytes(item.sizeLabel);
            const pct = Math.max(1.5, Math.round((bytes / totalStorageBytes) * 1000) / 10);
            return (
              <div
                key={item.name}
                className={`rwb-sp-ops-dist-seg is-tone-${idx % 4}`}
                style={{ width: `${pct}%` }}
              />
            );
          })}
        </div>
      ) : null}

      {visibleStorage.length ? (
        <div className="rwb-sp-ops-storage-list">
          {visibleStorage.map((item, idx) => {
            const bytes = parseStorageBytes(item.sizeLabel);
            const toneIndex = bytes > 0 ? idx % 4 : 3;
            return (
              <div key={item.name} className="rwb-sp-ops-storage-row">
                <div className="rwb-sp-ops-storage-left">
                  <span
                    className={`rwb-sp-ops-legend-dot is-tone-${toneIndex}`}
                    aria-hidden="true"
                  />
                  <div className="rwb-sp-ops-storage-copy">
                    <span className="rwb-sp-ops-storage-name">{item.name}</span>
                    <span className="rwb-sp-ops-storage-meta">
                      · {item.files} · 最近 24h {item.last24hLabel}
                    </span>
                  </div>
                </div>
                <div className="rwb-sp-ops-storage-right">
                  <span className="rwb-sp-ops-storage-pct">
                    {formatSharePct(bytes, totalStorageBytes)}
                  </span>
                  <span className="rwb-sp-ops-size">{item.sizeLabel}</span>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <p className="rwb-sp-ops-empty-desc">暂无本地存储数据。</p>
      )}
    </>
  );
}
