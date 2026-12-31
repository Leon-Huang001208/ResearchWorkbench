import { Badge, Button, GlassCard, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { DataTable, type DataTableColumn, type DataTableRow } from '../workspace-utils';
import { DualTrackBacktestChart } from './DualTrackBacktestChart';
import {
  fmtNum,
  fmtPct,
  formatWarningText,
  pctToneClass,
  regimeDisplayLabel,
  returnTierMeta,
} from './etfSimHelpers';
import { REGIME_LABELS, type AnyRow } from './etfSimTypes';

export interface EtfBacktestResultsSectionProps {
  result: AnyRow;
  metrics: AnyRow;
  benchmarkLabel: string;
  planName: string;
  onPlanNameChange: (val: string) => void;
  onSaveSnapshot: () => void;
  onOpenAsset?: (symbol: string) => void;
}

export function EtfBacktestResultsSection({
  result,
  metrics,
  benchmarkLabel,
  planName,
  onPlanNameChange,
  onSaveSnapshot,
  onOpenAsset,
}: EtfBacktestResultsSectionProps) {
  const regimeSummary = result?.regime_summary || null;
  const staticComparison = regimeSummary?.static_comparison || null;
  const dataWarnings: string[] = Array.isArray(result?.data_warnings) ? result.data_warnings : [];

  const regimeBreakdownCols: DataTableColumn[] = [
    { key: 'regime', label: '土壤状态', align: 'left' },
    { key: 'days', label: '持续交易日', align: 'right' },
    { key: 'share', label: '时间占比', align: 'right' },
    { key: 'cumRet', label: '状态内累计收益', align: 'right' },
  ];

  const regimeBreakdownRows: DataTableRow[] = (
    Array.isArray(regimeSummary?.regime_breakdown) ? regimeSummary.regime_breakdown : []
  ).map((item: AnyRow, idx: number) => ({
    id: String(item.regime || idx),
    cells: {
      regime: (
        <span>
          <strong>{item.label || REGIME_LABELS[item.regime] || item.regime || '--'}</strong>{' '}
          <span className="rwb-strat-muted rwb-strat-num">{item.regime || ''}</span>
        </span>
      ),
      days: <span className="rwb-strat-num">{item.days ?? '--'}</span>,
      share: <span className="rwb-strat-num">{fmtPct(item.share_pct, 1, false)}</span>,
      cumRet: <span className={pctToneClass(item.cumulative_return_pct)}>{fmtPct(item.cumulative_return_pct)}</span>,
    },
  }));

  const regimeSwitchCols: DataTableColumn[] = [
    { key: 'date', label: '切换日期', align: 'left' },
    { key: 'transition', label: '土壤切换路径', align: 'left' },
  ];

  const regimeSwitchRows: DataTableRow[] = (
    Array.isArray(regimeSummary?.switches) ? regimeSummary.switches : []
  ).map((sw: AnyRow, idx: number) => ({
    id: `${sw.date || 'sw'}-${idx}`,
    cells: {
      date: <strong className="rwb-strat-num">{sw.date || '--'}</strong>,
      transition: (
        <span className="rwb-strat-pill-row">
          <Badge tone="neutral" size="sm">{regimeDisplayLabel(sw.from_regime)}</Badge>
          <span className="rwb-strat-muted" aria-hidden="true">→</span>
          <Badge tone="info" size="sm">{regimeDisplayLabel(sw.to_regime)}</Badge>
        </span>
      ),
    },
  }));

  const annualCols: DataTableColumn[] = [
    { key: 'year', label: '年度', align: 'left' },
    { key: 'port', label: '组合收益', align: 'right' },
    { key: 'bench', label: '基准收益', align: 'right' },
    { key: 'excess', label: '超额收益', align: 'right' },
  ];

  const annualRows: DataTableRow[] = (Array.isArray(result?.annual_returns) ? result.annual_returns : []).map(
    (row: AnyRow, idx: number) => ({
      id: String(row.year ?? idx),
      cells: {
        year: <strong className="rwb-strat-num">{row.year}</strong>,
        port: <span className={pctToneClass(row.portfolio_pct)}>{fmtPct(row.portfolio_pct)}</span>,
        bench: <span className={pctToneClass(row.benchmark_pct)}>{fmtPct(row.benchmark_pct)}</span>,
        excess: <span className={pctToneClass(row.excess_pct)}>{fmtPct(row.excess_pct)}</span>,
      },
    }),
  );

  const contribCols: DataTableColumn[] = [
    { key: 'symbol', label: 'ETF 标的', align: 'left' },
    { key: 'tier', label: '复权层级', align: 'left' },
    { key: 'weight', label: result?.mode === 'regime_dynamic' ? '平均权重' : '目标权重', align: 'right' },
    { key: 'ret', label: '区间回报', align: 'right' },
    { key: 'contrib', label: '组合贡献', align: 'right' },
    { key: 'warnings', label: '数据提示', align: 'left' },
  ];

  const contribRows: DataTableRow[] = (
    Array.isArray(result?.holding_contributions) ? result.holding_contributions : []
  ).map((h: AnyRow, idx: number) => {
    const sym = String(h.symbol || '');
    const isCash = sym.toUpperCase() === 'CASH_CN';
    const tier = returnTierMeta(h.return_tier);
    const warns: string[] = Array.isArray(h.warnings) ? h.warnings : [];
    return {
      id: `${sym}-${idx}`,
      cells: {
        symbol:
          onOpenAsset && sym && !isCash ? (
            <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(sym)}>
              <span>{h.name || sym}</span>
              <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
            </button>
          ) : (
            <span>
              <strong>{h.name || sym}</strong> <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
            </span>
          ),
        tier: <Badge tone={tier.tone} size="sm">{tier.label}</Badge>,
        weight: <span className="rwb-strat-num">{fmtPct(h.weight_pct, 1, false)}</span>,
        ret: <span className={pctToneClass(h.total_return_pct)}>{fmtPct(h.total_return_pct)}</span>,
        contrib: <span className={pctToneClass(h.contribution_pct)}>{fmtPct(h.contribution_pct)}</span>,
        warnings: warns.length ? (
          <div className="rwb-strat-pill-row">
            {warns.map((w) => (
              <Badge key={w} tone="warning" size="sm" data-tooltip={formatWarningText(w)}>
                {formatWarningText(w)}
              </Badge>
            ))}
          </div>
        ) : (
          <span className="rwb-strat-muted">正常</span>
        ),
      },
    };
  });

  const stressCols: DataTableColumn[] = [
    { key: 'label', label: '危机压力窗口', align: 'left' },
    { key: 'dates', label: '区间日期', align: 'left' },
    { key: 'port', label: '组合表现', align: 'right' },
    { key: 'bench', label: '基准表现', align: 'right' },
    { key: 'excess', label: '危机超额', align: 'right' },
    { key: 'dd', label: '窗口回撤', align: 'right' },
    { key: 'status', label: '评估状态', align: 'left' },
  ];

  const stressRows: DataTableRow[] = (Array.isArray(result?.stress_windows) ? result.stress_windows : []).map(
    (w: AnyRow, idx: number) => {
      const isBeforeInception = w.status === 'unavailable_before_inception';
      const isOutsideLookback = w.status === 'outside_selected_lookback';
      const unavail = isBeforeInception || isOutsideLookback;
      return {
        id: String(w.window_id || w.id || idx),
        cells: {
          label: <strong>{w.label || w.window_id}</strong>,
          dates: <span className="rwb-strat-muted rwb-strat-num">{w.start_date || '--'} ~ {w.end_date || '--'}</span>,
          port: unavail ? '--' : <span className={pctToneClass(w.portfolio_return_pct)}>{fmtPct(w.portfolio_return_pct)}</span>,
          bench: unavail ? '--' : <span className={pctToneClass(w.benchmark_return_pct)}>{fmtPct(w.benchmark_return_pct)}</span>,
          excess: unavail ? '--' : <span className={pctToneClass(w.excess_return_pct)}>{fmtPct(w.excess_return_pct)}</span>,
          dd: unavail ? '--' : (
            <span className="rwb-strat-num">
              {fmtPct(w.portfolio_max_dd_pct ?? w.max_drawdown_pct, 2, false)}
            </span>
          ),
          status: isBeforeInception ? (
            <Badge tone="neutral" size="sm">
              早于起始日（受限于 {w.limiting_symbol || result?.limiting_symbol || '--'}）
            </Badge>
          ) : isOutsideLookback ? (
            <Badge tone="neutral" size="sm">超出当前回测窗口</Badge>
          ) : (
            <Badge tone="success" size="sm">已实测</Badge>
          ),
        },
      };
    },
  );

  return (
    <section className="rwb-strat-tier" aria-label="回测结果分析">
      <StatusBanner
        tone={dataWarnings.length > 0 ? 'warning' : 'info'}
        title={`实测有效区间 ${result.effective_start_date || '--'} ~ ${result.effective_end_date || '--'}`}
        actions={
          <div className="rwb-strat-toolbar-group">
            <input
              type="text"
              className="rwb-strat-input rwb-strat-plan-input"
              aria-label="保存方案名称"
              placeholder="输入方案名称…"
              value={planName}
              onChange={(e) => onPlanNameChange(e.target.value)}
            />
            <Button size="sm" variant="secondary" onClick={onSaveSnapshot}>
              <ShellIcon name="save" />
              保存对比
            </Button>
          </div>
        }
      >
        <div>
          起始日受限于 <strong className="rwb-strat-num">{result.limiting_symbol || '--'}</strong>
          {result.missing_dates_dropped != null ? (
            <> · 严格内连接剔除缺失交易日 <strong className="rwb-strat-num">{result.missing_dates_dropped}</strong> 天</>
          ) : null}
          {dataWarnings.length > 0 ? (
            <> · 数据提示：{dataWarnings.map(formatWarningText).join('；')}</>
          ) : null}
        </div>
      </StatusBanner>

      <div className="rwb-strat-summary-strip">
        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">累计总回报</span>
          <span className={`rwb-strat-summary-value ${pctToneClass(metrics.total_return_pct)}`}>
            {fmtPct(metrics.total_return_pct)}
          </span>
          <span className="rwb-strat-summary-sub rwb-strat-num">
            基准 {fmtPct(metrics.benchmark_total_return_pct)}
          </span>
        </div>
        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">年化收益 CAGR</span>
          <span className={`rwb-strat-summary-value ${pctToneClass(metrics.cagr_pct)}`}>
            {fmtPct(metrics.cagr_pct)}
          </span>
          <span className="rwb-strat-summary-sub rwb-strat-num">
            年化波动 {fmtPct(metrics.annualized_vol_pct, 2, false)}
          </span>
        </div>
        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">夏普 / 卡玛比率</span>
          <span className="rwb-strat-summary-value rwb-strat-num">
            {fmtNum(metrics.sharpe, 2)} / {fmtNum(metrics.calmar, 2)}
          </span>
          <span className="rwb-strat-summary-sub">风险调整后收益效率</span>
        </div>
        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">最大回撤</span>
          <span className="rwb-strat-summary-value rwb-strat-num rwb-strat-danger">
            {fmtPct(metrics.max_drawdown_pct, 2, false)}
          </span>
          <span className="rwb-strat-summary-sub rwb-strat-num">
            {metrics.max_dd_peak_date && metrics.max_dd_trough_date
              ? `${metrics.max_dd_peak_date.slice(2)}→${metrics.max_dd_trough_date.slice(2)}`
              : '--'}
            {metrics.max_dd_recovery_days != null ? ` · 修复 ${metrics.max_dd_recovery_days}D` : ' · 尚未修复'}
          </span>
        </div>
        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">相对基准超额</span>
          <span className={`rwb-strat-summary-value ${pctToneClass(metrics.excess_return_pct)}`}>
            {fmtPct(metrics.excess_return_pct)}
          </span>
          <span className="rwb-strat-summary-sub rwb-strat-num">
            基准最大回撤 {fmtPct(metrics.benchmark_max_drawdown_pct, 2, false)}
          </span>
        </div>
        <div className="rwb-strat-summary-cell">
          <span className="rwb-strat-summary-label">累计换手 / 费率拖累</span>
          <span className="rwb-strat-summary-value rwb-strat-num">
            {fmtPct(metrics.total_turnover_pct, 0, false)}
          </span>
          <span className="rwb-strat-summary-sub rwb-strat-num">
            费率拖累 {fmtPct(metrics.total_fee_drag_pct, 2, false)}
          </span>
        </div>
      </div>

      {regimeSummary ? (
        <section className="rwb-strat-tier" aria-label="土壤动态择时对比与状态拆解">
          {staticComparison ? (
            <div className="rwb-strat-compare-strip" data-regime-comparison-strip="">
              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">动态 vs 静态年化 CAGR</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  <span className={pctToneClass(metrics.cagr_pct)}>{fmtPct(metrics.cagr_pct)}</span>
                  <span className="rwb-strat-muted">vs</span>
                  <span>{fmtPct(staticComparison.cagr_pct)}</span>
                </span>
                <span className="rwb-strat-summary-sub rwb-strat-num">
                  超额 CAGR{' '}
                  <strong className={pctToneClass(staticComparison.excess_cagr_pct)}>
                    {fmtPct(staticComparison.excess_cagr_pct)}
                  </strong>
                </span>
              </div>
              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">动态 vs 静态夏普比率</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  <span>{fmtNum(metrics.sharpe, 2)}</span>
                  <span className="rwb-strat-muted">vs</span>
                  <span>{fmtNum(staticComparison.sharpe, 2)}</span>
                </span>
                <span className="rwb-strat-summary-sub">
                  静态基线：{staticComparison.label || '静态配置'}
                </span>
              </div>
              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">动态 vs 静态最大回撤</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  <span className="rwb-strat-danger">{fmtPct(metrics.max_drawdown_pct, 2, false)}</span>
                  <span className="rwb-strat-muted">vs</span>
                  <span>{fmtPct(staticComparison.max_drawdown_pct, 2, false)}</span>
                </span>
                <span className="rwb-strat-summary-sub rwb-strat-num">
                  回撤改善{' '}
                  <strong className={pctToneClass(staticComparison.max_dd_improvement_pct)}>
                    {fmtPct(staticComparison.max_dd_improvement_pct)}
                  </strong>
                </span>
              </div>
              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">土壤切换次数 / 档位</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  <span>{regimeSummary.switch_count ?? 0} 次</span>
                  <Badge tone="neutral" size="sm">
                    {regimeSummary.profile === 'balanced' ? '均衡配置' : '进攻配置'}
                  </Badge>
                </span>
                <span className="rwb-strat-summary-sub">严格 T-1 滞后因果切换</span>
              </div>
            </div>
          ) : null}

          <GlassCard
            title="2A. 五态土壤分状态归因表"
            subtitle="统计各 PIT 土壤状态下的持续天数、占比与区间累计收益"
            data-regime-breakdown=""
          >
            <DataTable
              ariaLabel="五态土壤分状态归因表"
              columns={regimeBreakdownCols}
              rows={regimeBreakdownRows}
              dense
              emptyTitle="暂无土壤状态拆解数据"
            />
          </GlassCard>

          <details className="rwb-strat-details" data-regime-switches="">
            <summary>
              <span>土壤择时切换时间线（共 {regimeSummary.switch_count ?? regimeSwitchRows.length} 次）</span>
              <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                展示最近 {regimeSwitchRows.length} 次切换
              </span>
            </summary>
            <div className="rwb-strat-details-body">
              <DataTable
                ariaLabel="土壤择时切换时间线表"
                columns={regimeSwitchCols}
                rows={regimeSwitchRows}
                dense
                emptyTitle="回测区间内未发生土壤状态切换"
              />
            </div>
          </details>
        </section>
      ) : null}

      <GlassCard title="2. 组合净值与动态回撤曲线" subtitle={`对比基准：${benchmarkLabel}`}>
        <DualTrackBacktestChart
          curve={Array.isArray(result.curve) ? result.curve : []}
          benchmarkLabel={benchmarkLabel}
        />
      </GlassCard>

      <div className="rwb-strat-grid-2">
        <GlassCard title="3A. 分年度收益对照" subtitle="组合 vs 基准逐年收益与超额表现">
          <DataTable
            ariaLabel="分年度收益对照表"
            columns={annualCols}
            rows={annualRows}
            dense
            emptyTitle="暂无分年度数据"
          />
        </GlassCard>

        <GlassCard title="3B. 成分收益贡献拆解" subtitle="标注每只 ETF 的总回报复权层级与数据警示">
          <DataTable
            ariaLabel="成分收益贡献表"
            columns={contribCols}
            rows={contribRows}
            dense
            emptyTitle="暂无成分贡献数据"
          />
        </GlassCard>
      </div>

      <GlassCard
        title="4. 历史危机期专项压力测试（6 大极端场景）"
        subtitle="仅对完整覆盖的危机窗口实测评估，早于成分上市日或超出当前回测窗口的区间如实标注"
      >
        <DataTable
          ariaLabel="历史危机期专项压力测试表"
          columns={stressCols}
          rows={stressRows}
          dense
          emptyTitle="暂无压力测试结果"
        />
      </GlassCard>
    </section>
  );
}
