import { useMemo } from 'react';
import { Badge, GlassCard } from '../../components';
import { DataTable, type DataTableColumn, type DataTableRow } from '../../workspace-utils';
import { fmtNum, fmtPct, pctToneClass, toNum } from './helpers';
import type { AnyRow, PortfolioSummary } from './types';

const ATTR_COLS: DataTableColumn[] = [
  { key: 'group', label: '框架 / 逻辑主线', align: 'left' },
  { key: 'count', label: '总笔数', align: 'right' },
  { key: 'closed', label: '已平仓', align: 'right' },
  { key: 'winRate', label: '胜率', align: 'right' },
  { key: 'avgPnl', label: '均盈亏', align: 'right' },
  { key: 'avgAlpha', label: '平均超额 α', align: 'right' },
];

export interface JournalReviewTabProps {
  entries: AnyRow[];
  closedEntries: AnyRow[];
  stats: AnyRow;
  portfolioSummary: PortfolioSummary;
}

export function JournalReviewTab({
  entries,
  closedEntries,
  stats,
  portfolioSummary,
}: JournalReviewTabProps) {
  const closedWinRatePct = useMemo(() => {
    const withPnl = closedEntries.filter((e) => toNum(e.realized_pnl_pct) !== null);
    if (!withPnl.length) return null;
    const wins = withPnl.filter((e) => (toNum(e.realized_pnl_pct) ?? 0) > 0).length;
    return Number(((wins / withPnl.length) * 100).toFixed(1));
  }, [closedEntries]);

  const missingStopViolations = useMemo(
    () => entries.filter((e) => e.action === 'buy' && e.stop_loss_price == null).length,
    [entries],
  );

  const attrRows: DataTableRow[] = useMemo(() => {
    const fwRows: DataTableRow[] = portfolioSummary.frameworkAttribution.map((item, idx) => ({
      id: `fw-${item.framework_id || idx}`,
      cells: {
        group: (
          <span>
            <Badge tone="neutral" size="sm">框架</Badge> <strong>{item.framework_id || '未归类'}</strong>
          </span>
        ),
        count: <span className="rwb-strat-num">{item.count ?? 0}</span>,
        closed: <span className="rwb-strat-num">{item.closed_count ?? 0}</span>,
        winRate: <span className="rwb-strat-num">{fmtPct(item.win_rate_pct, 1, false)}</span>,
        avgPnl: <span className={pctToneClass(item.avg_pnl_pct)}>{fmtPct(item.avg_pnl_pct)}</span>,
        avgAlpha: <span className={pctToneClass(item.avg_alpha_pct)}>{fmtPct(item.avg_alpha_pct)}</span>,
      },
    }));

    const themeMap = new Map<
      string,
      { slug: string; name: string; count: number; closed: number; wins: number; pnlSum: number; pnlCnt: number; alphaSum: number; alphaCnt: number }
    >();
    for (const e of entries) {
      const slug = String(e.logic_link?.theme_slug || '').trim();
      if (!slug) continue;
      const prev = themeMap.get(slug) || {
        slug,
        name: String(e.logic_link?.theme_name || slug),
        count: 0,
        closed: 0,
        wins: 0,
        pnlSum: 0,
        pnlCnt: 0,
        alphaSum: 0,
        alphaCnt: 0,
      };
      prev.count += 1;
      const pnl = toNum(e.realized_pnl_pct);
      if (e.status === 'CLOSED') {
        prev.closed += 1;
        if (pnl !== null) {
          prev.pnlSum += pnl;
          prev.pnlCnt += 1;
          if (pnl > 0) prev.wins += 1;
        }
      }
      const alpha = toNum(e.beta_alpha?.alpha_return_pct);
      if (alpha !== null) {
        prev.alphaSum += alpha;
        prev.alphaCnt += 1;
      }
      themeMap.set(slug, prev);
    }

    const themeRows: DataTableRow[] = [...themeMap.values()].map((t) => {
      const wr = t.pnlCnt > 0 ? Number(((t.wins / t.pnlCnt) * 100).toFixed(1)) : null;
      const avgPnl = t.pnlCnt > 0 ? Number((t.pnlSum / t.pnlCnt).toFixed(2)) : null;
      const avgAlpha = t.alphaCnt > 0 ? Number((t.alphaSum / t.alphaCnt).toFixed(2)) : null;
      return {
        id: `theme-${t.slug}`,
        cells: {
          group: (
            <span>
              <Badge tone="info" size="sm">主线</Badge> <strong>{t.name}</strong>
            </span>
          ),
          count: <span className="rwb-strat-num">{t.count}</span>,
          closed: <span className="rwb-strat-num">{t.closed}</span>,
          winRate: <span className="rwb-strat-num">{fmtPct(wr, 1, false)}</span>,
          avgPnl: <span className={pctToneClass(avgPnl)}>{fmtPct(avgPnl)}</span>,
          avgAlpha: <span className={pctToneClass(avgAlpha)}>{fmtPct(avgAlpha)}</span>,
        },
      };
    });

    return [...fwRows, ...themeRows];
  }, [portfolioSummary.frameworkAttribution, entries]);

  const ba = portfolioSummary.behaviorAudit;

  return (
    <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-4)' }}>
      {/* Performance & 4 Discipline Violation Counts */}
      <div className="rwb-strat-grid-4">
        <div className="rwb-strat-kpi-tile">
          <span className="rwb-strat-kpi-label">已平仓胜率</span>
          <span className="rwb-strat-kpi-value rwb-strat-num">{fmtPct(closedWinRatePct, 1, false)}</span>
          <span className="rwb-strat-kpi-sub rwb-strat-num">已平仓 {stats.closed_count ?? closedEntries.length} 笔</span>
        </div>
        <div className="rwb-strat-kpi-tile">
          <span className="rwb-strat-kpi-label">已平仓均盈亏</span>
          <span className={`rwb-strat-kpi-value ${pctToneClass(stats.avg_closed_pnl_pct)}`}>
            {fmtPct(stats.avg_closed_pnl_pct)}
          </span>
          <span className="rwb-strat-kpi-sub">真实平仓收益均值</span>
        </div>
        <div className="rwb-strat-kpi-tile">
          <span className="rwb-strat-kpi-label">逻辑胜率</span>
          <span className="rwb-strat-kpi-value rwb-strat-num">{fmtPct(stats.logic_accuracy_pct, 1, false)}</span>
          <span className="rwb-strat-kpi-sub">Logic OS 逻辑验证准确率</span>
        </div>
        <div className="rwb-strat-kpi-tile">
          <span className="rwb-strat-kpi-label">平均执行滑点</span>
          <span className="rwb-strat-kpi-value rwb-strat-num">
            {stats.avg_slippage_bps != null ? `${fmtNum(stats.avg_slippage_bps, 1)} bps` : '--'}
          </span>
          <span className="rwb-strat-kpi-sub">成交价 vs 计划价偏差</span>
        </div>
      </div>

      <GlassCard title="四类纪律违约统计" subtitle="所有例外交易自动留痕，复盘时强制回溯纠正">
        <div className="rwb-strat-grid-4">
          <div className="rwb-strat-kpi-tile">
            <span className="rwb-strat-kpi-label">总纪律违约</span>
            <span className={`rwb-strat-kpi-value rwb-strat-num${(stats.discipline_violation_count ?? 0) > 0 ? ' rwb-strat-warn' : ''}`}>
              {stats.discipline_violation_count ?? 0}
            </span>
          </div>
          <div className="rwb-strat-kpi-tile">
            <span className="rwb-strat-kpi-label">排雷红线违约</span>
            <span className={`rwb-strat-kpi-value rwb-strat-num${(stats.veto_violation_count ?? 0) > 0 ? ' rwb-strat-danger' : ''}`}>
              {stats.veto_violation_count ?? 0}
            </span>
          </div>
          <div className="rwb-strat-kpi-tile">
            <span className="rwb-strat-kpi-label">红灯框架违约</span>
            <span className={`rwb-strat-kpi-value rwb-strat-num${(stats.framework_red_violation_count ?? 0) > 0 ? ' rwb-strat-danger' : ''}`}>
              {stats.framework_red_violation_count ?? 0}
            </span>
          </div>
          <div className="rwb-strat-kpi-tile">
            <span className="rwb-strat-kpi-label">未设止损买入</span>
            <span className={`rwb-strat-kpi-value rwb-strat-num${missingStopViolations > 0 ? ' rwb-strat-warn' : ''}`}>
              {missingStopViolations}
            </span>
          </div>
        </div>
      </GlassCard>

      {/* Behavior Mind-Trap Audit Cards */}
      <GlassCard title="行为心魔复盘审计" subtitle="基于本地 PIT 日线确定性复算：卖飞代价 · 扛单代价 · 排雷放弃正反馈">
        <div className="rwb-strat-grid-3">
          <article className="rwb-strat-mindtrap-card">
            <span className="rwb-strat-kpi-label">卖飞追踪（平仓后 20D 均涨跌）</span>
            <span className={`rwb-strat-mindtrap-val ${pctToneClass(ba.avg_post_exit_20d_pct)}`}>
              {fmtPct(ba.avg_post_exit_20d_pct)}
            </span>
            <span className="rwb-strat-kpi-sub rwb-strat-num">
              卖飞样本 {ba.missed_gain_count ?? 0} 笔（平仓后继续大涨）
            </span>
          </article>
          <article className="rwb-strat-mindtrap-card">
            <span className="rwb-strat-kpi-label">扛单代价（破止损额外回撤）</span>
            <span className={`rwb-strat-mindtrap-val ${pctToneClass(ba.avg_stop_breach_extra_dd_pct)}`}>
              {fmtPct(ba.avg_stop_breach_extra_dd_pct)}
            </span>
            <span className="rwb-strat-kpi-sub rwb-strat-num">
              击穿止损未走样本 {ba.stop_breach_count ?? 0} 笔
            </span>
          </article>
          <article className="rwb-strat-mindtrap-card">
            <span className="rwb-strat-kpi-label">排雷放弃验证（skip 后 20D 表现）</span>
            <span className={`rwb-strat-mindtrap-val ${pctToneClass(ba.skip_avg_20d_ret_pct)}`}>
              {fmtPct(ba.skip_avg_20d_ret_pct)}
            </span>
            <span className="rwb-strat-kpi-sub rwb-strat-num">
              放弃记录 {ba.skip_count ?? 0} 笔（负值代表成功避坑）
            </span>
          </article>
        </div>
      </GlassCard>

      {/* Framework / Theme Attribution Breakdown */}
      <GlassCard title="框架与逻辑主线归因拆解" subtitle="按常胜框架与 Logic OS 主线汇总胜率、平均盈亏与超额 α">
        <DataTable
          ariaLabel="框架与逻辑主线归因表"
          columns={ATTR_COLS}
          rows={attrRows}
          dense
          emptyTitle="暂无归因统计数据"
          emptyText="记录交易并关联框架或 Logic OS 档案后自动汇总。"
        />
      </GlassCard>
    </div>
  );
}
