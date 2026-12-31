import { Badge, type Tone } from '../../components';
import { fmtPct } from './helpers';
import type { PortfolioSummary } from './types';

export interface PortfolioBudgetStripProps {
  portfolioSummary: PortfolioSummary;
  budgetStatus: { tone: Tone; label: string };
}

export function PortfolioBudgetStrip({
  portfolioSummary,
  budgetStatus,
}: PortfolioBudgetStripProps) {
  return (
    <section className="rwb-strat-tier" aria-label="组合预算与双集中度对账栏">
      <div className="rwb-strat-summary-strip">
        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">总仓位 vs 权益建议上限</span>
          <span className="rwb-strat-summary-value rwb-strat-num">
            <span>{fmtPct(portfolioSummary.openTotalPos, 1, false)}</span>
            <span className="rwb-strat-muted">/</span>
            <span>{fmtPct(portfolioSummary.targetEquity, 1, false)}</span>
            <Badge tone={budgetStatus.tone} size="sm">{budgetStatus.label}</Badge>
          </span>
          <span className="rwb-strat-summary-sub rwb-strat-num">
            预算差额 {fmtPct(portfolioSummary.budgetGap, 1, true)}
          </span>
        </div>

        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">组合总潜在止损风险</span>
          <span className="rwb-strat-summary-value rwb-strat-num">
            <span
              className={
                portfolioSummary.totalStopRisk > 6
                  ? 'rwb-strat-danger'
                  : portfolioSummary.totalStopRisk > 4
                    ? 'rwb-strat-warn'
                    : ''
              }
            >
              {fmtPct(portfolioSummary.totalStopRisk, 2, false)}
            </span>
          </span>
          <span className="rwb-strat-summary-sub">全部持仓单笔风险敞口合计</span>
        </div>

        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">盘中红线预警计数</span>
          <span className="rwb-strat-summary-value rwb-strat-num">
            <Badge tone={portfolioSummary.nearStopCount > 0 ? 'warning' : 'neutral'} size="sm">
              近止损 {portfolioSummary.nearStopCount}
            </Badge>
            <Badge tone={portfolioSummary.logicAlertCount > 0 ? 'danger' : 'neutral'} size="sm">
              逻辑告警 {portfolioSummary.logicAlertCount}
            </Badge>
            <Badge tone={portfolioSummary.vetoOpenCount > 0 ? 'danger' : 'neutral'} size="sm">
              排雷 {portfolioSummary.vetoOpenCount}
            </Badge>
          </span>
        </div>

        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">单标的最高仓位</span>
          <span className="rwb-strat-summary-value rwb-strat-num">
            {fmtPct(portfolioSummary.maxSinglePos, 1, false)}
          </span>
          <span className="rwb-strat-summary-sub">单票集中度监控</span>
        </div>
      </div>

      <div className="rwb-strat-grid-2">
        <div className="rwb-strat-conc-card">
          <div className="rwb-strat-conc-head">
            <span>申万一级行业集中度 Top 3</span>
            <span className="rwb-strat-muted">按 OPEN 仓位合并</span>
          </div>
          {portfolioSummary.topIndustries.length > 0 ? (
            <div className="rwb-strat-bar-list">
              {portfolioSummary.topIndustries.map((ind) => (
                <div className="rwb-strat-bar-row" key={ind.name}>
                  <span className="rwb-strat-bar-label">
                    <strong>{ind.name}</strong>
                    <span className="rwb-strat-muted rwb-strat-num">({ind.count})</span>
                  </span>
                  <span className="rwb-strat-bar-track">
                    <span
                      className={`rwb-strat-bar-fill${ind.weight_pct > 30 ? ' tone-warning' : ''}`}
                      style={{ width: `${Math.min(100, Math.max(2, ind.weight_pct))}%` }}
                    />
                  </span>
                  <span className="rwb-strat-bar-val rwb-strat-num">{ind.weight_pct.toFixed(1)}%</span>
                </div>
              ))}
            </div>
          ) : (
            <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
              暂无持仓行业分布数据。
            </span>
          )}
        </div>

        <div className="rwb-strat-conc-card">
          <div className="rwb-strat-conc-head">
            <span>Logic OS 同逻辑主线合并敞口</span>
            <a className="rwb-strat-inline-link" href="#/frameworks/themes">主线图谱 ↗</a>
          </div>
          {portfolioSummary.topThemes.length > 0 ? (
            <div className="rwb-strat-bar-list">
              {portfolioSummary.topThemes.map((th) => {
                const warned = Boolean(th.alert || th.weight_pct > 30 || th.stop_risk_pct > 4);
                return (
                  <div className="rwb-strat-bar-row" key={th.theme_slug}>
                    <span className="rwb-strat-bar-label">
                      <strong>{th.theme_name || th.theme_slug}</strong>
                      {warned ? (
                        <Badge tone="warning" size="sm" data-tooltip="同主线仓位>30%或合并止损风险>4%，警惕伪分散">
                          集中预警
                        </Badge>
                      ) : null}
                    </span>
                    <span className="rwb-strat-bar-track">
                      <span
                        className={`rwb-strat-bar-fill${warned ? ' tone-danger' : ''}`}
                        style={{ width: `${Math.min(100, Math.max(2, th.weight_pct))}%` }}
                      />
                    </span>
                    <span className="rwb-strat-bar-val rwb-strat-num" data-tooltip={`合并止损风险 ${th.stop_risk_pct.toFixed(2)}%`}>
                      {th.weight_pct.toFixed(1)}% / 损{th.stop_risk_pct.toFixed(1)}%
                    </span>
                  </div>
                );
              })}
            </div>
          ) : (
            <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
              关联逻辑档案后，自动穿透统计同主线合并仓位与止损风险（防伪分散）。
            </span>
          )}
        </div>
      </div>
    </section>
  );
}
