import { memo, useMemo, useState } from 'react';
import { Badge, StateView, StatusBanner } from '../../components';
import { formatShanghaiTimestamp } from '../model';
import type { CorrectionRegistryEvent, QualityIssueItem, QualityIssueKind } from '../types';

export interface QualityModuleProps {
  issues: QualityIssueItem[];
  corrections: CorrectionRegistryEvent[];
}

type QualityFilterKind = 'all' | QualityIssueKind;

const QUALITY_FILTER_TABS: ReadonlyArray<{ id: QualityFilterKind; label: string }> = [
  { id: 'all', label: '需关注质量项' },
  { id: 'true_error', label: '真实错误' },
  { id: 'freshness_lag', label: '高频滞后' },
  { id: 'market_anomaly', label: '市场异动' },
  { id: 'low_priority', label: '低频/未配置' },
];

const KIND_BADGE_META: Record<
  QualityIssueKind,
  { label: string; tone: 'danger' | 'warning' | 'info' | 'neutral' }
> = {
  true_error: { label: '真实错误', tone: 'danger' },
  freshness_lag: { label: '高频滞后', tone: 'warning' },
  market_anomaly: { label: '市场异动', tone: 'info' },
  low_priority: { label: '低频/未配置', tone: 'neutral' },
};

function QualityModuleImpl({ issues, corrections }: QualityModuleProps) {
  const [filterKind, setFilterKind] = useState<QualityFilterKind>('all');

  const counts = useMemo(() => {
    const out: Record<QualityFilterKind, number> = {
      all: 0,
      true_error: 0,
      market_anomaly: 0,
      freshness_lag: 0,
      low_priority: 0,
    };
    for (const item of issues) {
      out[item.kind] += 1;
      if (item.kind !== 'low_priority') out.all += 1;
    }
    return out;
  }, [issues]);

  const lowPriorityIssues = useMemo(
    () => issues.filter((item) => item.kind === 'low_priority'),
    [issues],
  );

  const filteredIssues = useMemo(() => {
    if (filterKind === 'all') {
      return issues.filter((item) => item.kind !== 'low_priority');
    }
    return issues.filter((item) => item.kind === filterKind);
  }, [issues, filterKind]);

  return (
    <div className="rwb-dhc-section" data-datahub-module="quality">
      <div className="rwb-dhc-kpi-band" aria-label="数据质量分诊统计">
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">真实错误（阻断/缺口）</span>
          <span className={`rwb-dhc-kpi-val rwb-dhc-num${counts.true_error > 0 ? ' is-danger' : ''}`}>
            {counts.true_error}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">高频新鲜度滞后</span>
          <span className={`rwb-dhc-kpi-val rwb-dhc-num${counts.freshness_lag > 0 ? ' is-warning' : ''}`}>
            {counts.freshness_lag}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">市场异动（停牌/非交易）</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{counts.market_anomaly}</span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">低频/未配置（非告警）</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num" data-quality-low-priority-count="">
            {counts.low_priority}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">更正登记事件</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{corrections.length}</span>
        </div>
      </div>

      {/* Gap & Anomaly Triage */}
      <section className="rwb-dhc-section" aria-label="缺口与异常分诊">
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">缺口与异常分诊（严格区分真实错误、市场异动与低频噪声）</h3>
          <div className="rwb-dhc-triage-chips" role="group" aria-label="质量问题类型筛选">
            {QUALITY_FILTER_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={`rwb-dhc-chip${filterKind === tab.id ? ' is-active' : ''}`}
                aria-pressed={filterKind === tab.id}
                data-quality-filter={tab.id}
                onClick={() => setFilterKind(tab.id)}
              >
                <span>{tab.label}</span>
                <span className="rwb-dhc-chip-count">{counts[tab.id]}</span>
              </button>
            ))}
          </div>
        </div>

        {filteredIssues.length === 0 ? (
          <StateView variant="empty" title="当前分类下无质量告警">
            已将停牌/非交易日市场异动、低频/元数据表与未配置源从阻断告警中分流，避免误报干扰研究。
          </StateView>
        ) : (
          <div className="rwb-dhc-list" data-quality-issues-list="">
            {filteredIssues.map((item) => {
              const badge = KIND_BADGE_META[item.kind];
              return (
                <div key={item.id} className="rwb-dhc-list-row" data-quality-issue-kind={item.kind}>
                  <div className="rwb-dhc-list-copy">
                    <div className="rwb-dhc-list-head">
                      <Badge tone={badge.tone} size="sm">
                        {badge.label}
                      </Badge>
                      <span className="rwb-dhc-list-title">{item.title}</span>
                      <code className="rwb-dhc-mono">{item.sourceId}</code>
                    </div>
                    <span className="rwb-dhc-list-desc">{item.detail}</span>
                  </div>
                  <span
                    className="rwb-dhc-subtitle rwb-dhc-num rwb-dhc-nowrap"
                    data-tooltip={item.detectedAt || undefined}
                  >
                    {formatShanghaiTimestamp(item.detectedAt)}
                  </span>
                </div>
              );
            })}
          </div>
        )}

        {filterKind === 'all' && lowPriorityIssues.length > 0 ? (
          <details className="rwb-dhc-details" data-quality-low-priority-group="">
            <summary>
              <span>低频/元数据与未配置项（不计入标签告警）</span>
              <span className="rwb-dhc-section-meta rwb-dhc-num">{lowPriorityIssues.length} 项</span>
            </summary>
            <div className="rwb-dhc-details-body">
              <div className="rwb-dhc-list">
                {lowPriorityIssues.map((item) => (
                  <div key={item.id} className="rwb-dhc-list-row" data-quality-issue-kind={item.kind}>
                    <div className="rwb-dhc-list-copy">
                      <div className="rwb-dhc-list-head">
                        <Badge tone="neutral" size="sm">
                          低频/未配置
                        </Badge>
                        <span className="rwb-dhc-list-title">{item.title}</span>
                        <code className="rwb-dhc-mono">{item.sourceId}</code>
                      </div>
                      <span className="rwb-dhc-list-desc">{item.detail}</span>
                    </div>
                    <span
                      className="rwb-dhc-subtitle rwb-dhc-num rwb-dhc-nowrap"
                      data-tooltip={item.detectedAt || undefined}
                    >
                      {formatShanghaiTimestamp(item.detectedAt)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </details>
        ) : null}
      </section>

      {/* datahub/correction_registry events */}
      <section
        className="rwb-dhc-section"
        data-quality-correction-registry=""
        aria-label="更正登记事件 (datahub/correction_registry)"
      >
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">
            <span>更正登记事件</span>
            <code className="rwb-dhc-mono">datahub/correction_registry</code>
          </h3>
        </div>

        <StatusBanner tone="neutral">
          <span>
            更正登记遵循首次可见时间（visible_at）与终态撤回（terminal withdrawal）保护；验证结果为{' '}
            <code>unknown</code> 时绝不视作排除，需每次决策重新核验。
          </span>
        </StatusBanner>

        {corrections.length === 0 ? (
          <StateView variant="empty" title="暂无待核验的更正登记事件">
            当前宿主 <code>CorrectionRegistry</code> 观测表中未发现新增受信任更正记录。
          </StateView>
        ) : (
          <div className="rwb-dhc-table-scroll">
            <table className="rwb-dhc-table" data-correction-registry-table="">
              <thead>
                <tr>
                  <th>更正 ID</th>
                  <th>数据集 / 标的</th>
                  <th>状态</th>
                  <th>首次可见时间</th>
                  <th>说明</th>
                </tr>
              </thead>
              <tbody>
                {corrections.map((ev) => (
                  <tr key={ev.correction_id} data-correction-event={ev.correction_id}>
                    <td className="rwb-dhc-mono">{ev.correction_id}</td>
                    <td>
                      <div className="rwb-dhc-mono">{ev.dataset_key}</div>
                      {ev.security ? <div className="rwb-dhc-subtitle">{ev.security}</div> : null}
                    </td>
                    <td>
                      <Badge
                        tone={
                          ev.status === 'matched'
                            ? 'warning'
                            : ev.status === 'withdrawn'
                              ? 'neutral'
                              : ev.status === 'unrelated'
                                ? 'info'
                                : 'danger'
                        }
                        size="sm"
                      >
                        {ev.status}
                      </Badge>
                    </td>
                    <td className="rwb-dhc-num">{ev.visible_at || ev.recorded_at || '--'}</td>
                    <td className="rwb-dhc-list-desc">{ev.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export const QualityModule = memo(QualityModuleImpl);
