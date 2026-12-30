import { memo } from 'react';
import { Badge, CopyableCode, StateView, StatusBanner } from '../../components';
import { formatBytesCompact } from '../model';
import type { LocalStoreStatusData, WarehouseStatusData } from '../types';

export interface WarehouseModuleProps {
  warehouse: WarehouseStatusData | null;
  localStore: LocalStoreStatusData | null;
}

const COMPACT_CATEGORY_LABELS: Record<string, string> = {
  stock_data: '股票',
  market: '行情',
  index_data: '指数',
  etf_data: 'ETF',
  fund_data: '基金',
  bond_data: '债券',
  macro: '宏观',
  macro_data: '宏观',
  economic_data: '宏观',
  financial_data: '财务',
  quant_factor_data: '因子',
  derivatives_data: '衍生品',
  industry_alt_data: '另类',
  alternative: '另类',
  analytics_data: '分析',
  ops: '运维',
  metadata: '元数据',
};

const COMPACT_FREQ_LABELS: Record<string, string> = {
  daily: '日',
  weekly: '周',
  monthly: '月',
  quarterly: '季',
  yearly: '年',
  minute: '分',
  tick: '笔',
  event: '事件',
};

const COMPACT_ADJ_LABELS: Record<string, string> = {
  dynamic_qfq: '动态前复权',
  qfq: '前复权',
  hfq: '后复权',
};

function formatCompactCategory(category: string): string {
  return COMPACT_CATEGORY_LABELS[category.toLowerCase()] || category;
}

function formatCompactFreq(frequency: string): string {
  return COMPACT_FREQ_LABELS[frequency.toLowerCase()] || frequency;
}

function formatCompactSource(source: string): string {
  if (!source) return '--';
  return source.replace(/^unified_lake\//i, 'lake/');
}

function WarehouseModuleImpl({ warehouse, localStore }: WarehouseModuleProps) {
  const datasets = localStore?.datasets || [];
  const watermarks = localStore?.watermarks || [];
  const disk = localStore?.disk_usage || {};
  const originals = localStore?.originals || {};
  const workdisk = localStore?.workdisk || {};
  const recordedFacts = warehouse?.recorded_facts || null;
  const assetCoverage = Array.isArray(localStore?.asset_coverage_summary)
    ? localStore.asset_coverage_summary.filter((item) => item && typeof item.count === 'number' && item.count > 0)
    : [];

  const isUnifiedLake = localStore?.storage_backend === 'option_a_unified_lake';

  const watermarkMap = new Map<
    string,
    { count: number; hasWildcard: boolean; start: string; end: string; status: string }
  >();
  for (const wm of watermarks) {
    const prev = watermarkMap.get(wm.dataset_id);
    const isWildcard = wm.scope_key === '*';
    const count = isWildcard
      ? wm.record_count || 0
      : prev?.hasWildcard
        ? prev.count
        : (prev?.count || 0) + (wm.record_count || 0);
    const hasWildcard = isWildcard || Boolean(prev?.hasWildcard);
    const start =
      prev?.start && wm.coverage_start
        ? prev.start < wm.coverage_start
          ? prev.start
          : wm.coverage_start
        : wm.coverage_start || prev?.start || '--';
    const end =
      prev?.end && (wm.coverage_end || wm.watermark_date)
        ? prev.end > (wm.coverage_end || wm.watermark_date || '')
          ? prev.end
          : wm.coverage_end || wm.watermark_date || prev.end
        : wm.coverage_end || wm.watermark_date || prev?.end || '--';
    const status = wm.last_status === 'failed' ? 'failed' : prev?.status === 'failed' ? 'failed' : wm.last_status;
    watermarkMap.set(wm.dataset_id, { count, hasWildcard, start, end, status });
  }

  return (
    <div className="rwb-dhc-section" data-datahub-module="warehouse">
      <div className="rwb-dhc-kpi-band" aria-label="本地仓库存储占用与快照指标">
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">本地数据湖状态</span>
          <span className={`rwb-dhc-kpi-val${localStore?.initialized ? ' is-success' : ' is-warning'}`}>
            {localStore?.initialized ? '已初始化' : '未初始化'}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">个人研究仓（PG）</span>
          <span className={`rwb-dhc-kpi-val${warehouse?.enabled ? ' is-success' : ''}`}>
            {warehouse?.enabled ? '已启用' : warehouse?.configured ? '已配置未启用' : '未配置'}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">总存储占用</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{formatBytesCompact(disk.total_bytes)}</span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">归档原件数</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{originals.count ?? 0}</span>
        </div>
      </div>

      {/* Borderless Asset Coverage Strip (renders gracefully only when present & non-empty) */}
      {assetCoverage.length > 0 ? (
        <section
          className="rwb-dhc-coverage-section"
          data-warehouse-asset-coverage=""
          aria-label="资产维度覆盖摘要"
        >
          <div className="rwb-dhc-coverage-head">
            <span className="rwb-dhc-section-meta">资产维度覆盖</span>
            <span className="rwb-dhc-section-meta rwb-dhc-num">
              {assetCoverage.length} 类 · 合计{' '}
              {assetCoverage.reduce((sum, item) => sum + item.count, 0).toLocaleString()} 只
            </span>
          </div>
          <div className="rwb-dhc-coverage-strip">
            {assetCoverage.map((item) => {
              const range =
                item.min_date && item.max_date
                  ? `${item.min_date} ~ ${item.max_date}`
                  : item.max_date || item.min_date || '--';
              const tooltip = `${item.label} (${item.asset_type}) · ${item.count.toLocaleString()} 只 · ${range}`;
              return (
                <div
                  key={item.key}
                  className="rwb-dhc-coverage-item"
                  data-asset-coverage-key={item.key}
                  data-tooltip={tooltip}
                >
                  <div className="rwb-dhc-coverage-row">
                    <span className="rwb-dhc-coverage-label rwb-dhc-ellipsis">{item.label}</span>
                    <span className="rwb-dhc-coverage-count rwb-dhc-num">
                      {item.count.toLocaleString()}
                    </span>
                  </div>
                  <span className="rwb-dhc-coverage-dates rwb-dhc-num rwb-dhc-ellipsis">
                    {range}
                  </span>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {/* recorded_facts provenance metadata wired in P1 */}
      <section className="rwb-dhc-section" data-warehouse-recorded-facts="" aria-label="recorded_facts 血缘与版本元数据">
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">
            <span>recorded_facts 血缘与快照摘要</span>
            <Badge tone={recordedFacts ? 'success' : 'neutral'} size="sm">
              {recordedFacts?.engine || 'recorded_facts_v1'}
            </Badge>
          </h3>
          <a className="rwb-dhc-link" href="#/settings/knowledge">
            管理研究仓配置
          </a>
        </div>

        <dl className="rwb-dhc-kv-grid">
          <div className="rwb-dhc-kv">
            <dt>排序与可见性契约</dt>
            <dd
              className="rwb-dhc-mono rwb-dhc-ellipsis"
              data-tooltip={recordedFacts?.revision_order || 'available_at_desc_ingested_at_desc'}
            >
              {recordedFacts?.revision_order || 'available_at_desc_ingested_at_desc'}
            </dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>数据集版本 / 核验事实数</dt>
            <dd className="rwb-dhc-num">
              {recordedFacts?.dataset_version || '--'} ·{' '}
              {typeof recordedFacts?.verified_fact_count === 'number'
                ? `${recordedFacts.verified_fact_count} 条已核验`
                : '待单期回放核验'}
            </dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>最新可得时间 (available_at)</dt>
            <dd className="rwb-dhc-num">{recordedFacts?.latest_available_at || '--'}</dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>最新入库时间 (ingested_at)</dt>
            <dd className="rwb-dhc-num">{recordedFacts?.latest_ingested_at || '--'}</dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>冻结快照 SHA-256</dt>
            <dd>
              {warehouse?.snapshot_sha256 ? (
                <CopyableCode value={warehouse.snapshot_sha256} label="复制快照摘要" />
              ) : originals.latest_raw_hash ? (
                <CopyableCode value={originals.latest_raw_hash} label="复制最新原件哈希" />
              ) : (
                <span className="rwb-dhc-subtitle">尚无冻结快照（触发有界验证或查询入仓后生成）</span>
              )}
            </dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>来源版本集合 / 交易日历</dt>
            <dd>
              {recordedFacts?.source_versions?.length
                ? recordedFacts.source_versions.join(', ')
                : '--'}{' '}
              · {warehouse?.calendar_ready ? '交易日历已就绪' : '日历按需加载'}
            </dd>
          </div>
        </dl>
      </section>

      {/* Storage footprint & read-only diagnostics */}
      <section className="rwb-dhc-section" data-warehouse-diagnostics="" aria-label="存储占用与只读诊断">
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">
            <span>存储占用与只读诊断</span>
            {isUnifiedLake ? (
              <Badge tone="neutral" size="sm">
                Option-A 统一湖
              </Badge>
            ) : null}
          </h3>
          <Badge tone={workdisk.verified ? 'success' : 'warning'} size="sm">
            {workdisk.verified ? 'WorkDisk 已验签' : 'WorkDisk 未验签/未挂载'}
          </Badge>
        </div>

        {workdisk.error_code ? (
          <StatusBanner tone="warning" title={`只读诊断提示：${workdisk.error_code}`}>
            <span>{workdisk.error_message || '本地存储根目录暂不可访问，仅保持只读降级展示。'}</span>
          </StatusBanner>
        ) : null}

        <dl className="rwb-dhc-kv-grid">
          <div className="rwb-dhc-kv">
            <dt>分区表占用</dt>
            <dd className="rwb-dhc-num">{formatBytesCompact(disk.partitions_bytes)}</dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>压缩原件占用</dt>
            <dd className="rwb-dhc-num">
              {formatBytesCompact(disk.originals_bytes)}（原始 {formatBytesCompact(originals.raw_bytes)}）
            </dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>目录库 / 暂存区</dt>
            <dd className="rwb-dhc-num">
              {formatBytesCompact(disk.catalog_bytes)} / {formatBytesCompact(disk.staging_bytes)}
            </dd>
          </div>
          <div className="rwb-dhc-kv">
            <dt>作用域与隔离边界</dt>
            <dd>
              {warehouse?.scope === 'personal' ? '个人仓' : warehouse?.scope || '个人仓'} ·{' '}
              {warehouse?.shared_supported ? '支持共享仓' : '共享仓未启用（严格按账号隔离）'}
            </dd>
          </div>
        </dl>
      </section>

      {/* Stored datasets table */}
      <section className="rwb-dhc-section" aria-label="已落库数据集清单">
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">
            <span>已存数据集</span>
            <span className="rwb-dhc-section-meta rwb-dhc-num">{datasets.length}</span>
          </h3>
        </div>
        {datasets.length === 0 ? (
          <StateView variant="empty" title="当前未检测到已落库数据集">
            WorkDisk 尚未初始化或尚未执行首次同步；可前往「同步任务」查看同步计划。
          </StateView>
        ) : (
          <div className="rwb-dhc-table-scroll">
            <table
              className="rwb-dhc-table rwb-dhc-warehouse-table"
              data-warehouse-datasets-table=""
            >
              <colgroup>
                <col className="rwb-dhc-wh-col-id" />
                <col className="rwb-dhc-wh-col-spec" />
                <col className="rwb-dhc-wh-col-source" />
                <col className="rwb-dhc-wh-col-range" />
                <col className="rwb-dhc-wh-col-count" />
                <col className="rwb-dhc-wh-col-status" />
              </colgroup>
              <thead>
                <tr>
                  <th>数据集 ID</th>
                  <th>分类 / 规格</th>
                  <th>来源</th>
                  <th>覆盖区间</th>
                  <th className="is-num">记录数</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                {datasets.map((ds) => {
                  const wm = watermarkMap.get(ds.dataset_id);
                  const rawSpec = `${ds.category} · ${ds.frequency} · ${ds.adjustment}`;
                  const compactAdj = COMPACT_ADJ_LABELS[ds.adjustment.toLowerCase()];
                  const rangeText =
                    wm && (wm.start !== '--' || wm.end !== '--') ? `${wm.start} ~ ${wm.end}` : '--';
                  const countText = wm && wm.count > 0 ? wm.count.toLocaleString() : '--';
                  return (
                    <tr key={ds.dataset_id} data-warehouse-dataset={ds.dataset_id}>
                      <td className="rwb-dhc-mono rwb-dhc-ellipsis" data-tooltip={ds.dataset_id}>
                        {ds.dataset_id}
                      </td>
                      <td className="rwb-dhc-wh-spec-cell" data-tooltip={rawSpec}>
                        <span className="rwb-dhc-wh-tag">{formatCompactCategory(ds.category)}</span>
                        <span className="rwb-dhc-wh-tag is-muted">{formatCompactFreq(ds.frequency)}</span>
                        {compactAdj ? (
                          <span className="rwb-dhc-wh-tag is-muted">{compactAdj}</span>
                        ) : null}
                      </td>
                      <td
                        className="rwb-dhc-mono rwb-dhc-ellipsis"
                        data-tooltip={ds.default_source}
                      >
                        {formatCompactSource(ds.default_source)}
                      </td>
                      <td
                        className="rwb-dhc-num rwb-dhc-ellipsis rwb-dhc-wh-range-cell"
                        data-tooltip={rangeText !== '--' ? rangeText : undefined}
                      >
                        {rangeText}
                      </td>
                      <td className="is-num rwb-dhc-nowrap" data-tooltip={countText !== '--' ? countText : undefined}>
                        {countText}
                      </td>
                      <td className="rwb-dhc-nowrap">
                        <Badge
                          tone={
                            wm?.status === 'failed'
                              ? 'danger'
                              : wm?.status === 'ok' || wm?.status === 'complete'
                                ? 'success'
                                : 'neutral'
                          }
                          size="sm"
                        >
                          {wm?.status || 'registered'}
                        </Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export const WarehouseModule = memo(WarehouseModuleImpl);
