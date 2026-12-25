import { Badge, Button, StateView, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import type { DataHubModuleId, ImpactOverviewSummary } from '../types';

export interface OverviewModuleProps {
  impact: ImpactOverviewSummary;
  onJumpModule: (moduleId: DataHubModuleId) => void;
}

export function OverviewModule({ impact, onJumpModule }: OverviewModuleProps) {
  const depBadgeTone =
    impact.dependencyGraphState === 'complete'
      ? 'success'
      : impact.dependencyGraphState === 'partial'
        ? 'warning'
        : 'neutral';

  return (
    <div className="rwb-dhc-section" data-datahub-module="overview">
      <div className="rwb-dhc-kpi-band" aria-label="数据就绪指标概览">
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">可调用数据源</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num is-success">
            {impact.callableSources} / {impact.totalSources}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">已就绪数据能力</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">
            {impact.readyCapabilities} / {impact.totalCapabilities}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">降级 / 不可用来源</span>
          <span
            className={`rwb-dhc-kpi-val rwb-dhc-num${impact.degradedOrUnavailableSources > 0 ? ' is-danger' : ''}`}
          >
            {impact.degradedOrUnavailableSources}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">待分诊数据缺口</span>
          <span className={`rwb-dhc-kpi-val rwb-dhc-num${impact.openGapsCount > 0 ? ' is-warning' : ''}`}>
            {impact.openGapsCount}
          </span>
        </div>
      </div>

      <StatusBanner
        tone={impact.dependencyGraphState === 'complete' ? 'success' : 'neutral'}
        title={`下游影响依赖图：${impact.dependencyGraphState}`}
        data-overview-dependency-state={impact.dependencyGraphState}
      >
        <span>{impact.dependencyGraphNote}</span>
      </StatusBanner>

      {impact.brokenModules.length > 0 ? (
        <section className="rwb-dhc-section" aria-label="异常模块直达">
          <div className="rwb-dhc-section-head">
            <h3 className="rwb-dhc-section-title">需要关注的异常模块</h3>
          </div>
          <div className="rwb-dhc-list">
            {impact.brokenModules.map((mod) => (
              <div key={mod.moduleId} className="rwb-dhc-list-row" data-broken-module={mod.moduleId}>
                <div className="rwb-dhc-list-copy">
                  <div className="rwb-dhc-list-head">
                    <Badge tone={mod.severity === 'critical' ? 'danger' : 'warning'} size="sm">
                      {mod.severity === 'critical' ? '阻断' : '待处理'}
                    </Badge>
                    <span className="rwb-dhc-list-title">{mod.label}</span>
                    <span className="rwb-dhc-section-meta rwb-dhc-num">{mod.count} 项</span>
                  </div>
                </div>
                <Button
                  variant="primary"
                  size="sm"
                  data-overview-jump={mod.moduleId}
                  onClick={() => onJumpModule(mod.moduleId)}
                >
                  <span>直达处理</span>
                  <ShellIcon name="chevronRight" className="ui-icon" />
                </Button>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <section className="rwb-dhc-section" aria-label="受影响下游任务与报告">
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">
            <span>受影响的下游任务 / 报告 / 能力</span>
            <Badge tone={depBadgeTone} size="sm">
              {impact.dependencyGraphState}
            </Badge>
          </h3>
          <a className="rwb-dhc-link" href="#/reports">
            查看报告中心
          </a>
        </div>
        {impact.affectedItems.length > 0 ? (
          <div className="rwb-dhc-list" data-overview-affected-list="">
            {impact.affectedItems.map((item) => (
              <div key={item.id} className="rwb-dhc-list-row" data-affected-item={item.id}>
                <div className="rwb-dhc-list-copy">
                  <div className="rwb-dhc-list-head">
                    <Badge tone={item.severity === 'critical' ? 'danger' : 'warning'} size="sm">
                      {item.kind === 'report_workflow'
                        ? '报告工作流'
                        : item.kind === 'sync_dataset'
                          ? '同步数据集'
                          : '数据能力'}
                    </Badge>
                    <span className="rwb-dhc-list-title">{item.name}</span>
                    <span className="rwb-dhc-mono">{item.affectedBySource}</span>
                  </div>
                  <span className="rwb-dhc-list-desc">{item.reason}</span>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onJumpModule(item.targetModule)}
                >
                  排查
                </Button>
              </div>
            ))}
          </div>
        ) : (
          <StateView variant="empty" title="当前未发现因数据源异常阻断的下游任务">
            {impact.dependencyGraphState === 'unknown'
              ? '当前下游任务依赖图为 unknown，仅展示已核验数据源与同步状态；未自动假设未登记任务无影响。'
              : '全部已绑定工作流与数据集的依赖来源均处于可用状态。'}
          </StateView>
        )}
      </section>
    </div>
  );
}
