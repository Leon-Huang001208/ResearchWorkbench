import { Badge, Button, RefreshButton, StateView, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import { fmtPitNum, fmtPitPct, type F9PitInsights } from '../../asset-f9-model';
import { pitToneToBadgeTone } from './f9-helpers';
import { F9Table } from './F9Primitives';

export function F9PitTab({
  pitData,
  loading,
  error,
  symbol,
  onReload,
  onAiPit,
}: {
  pitData: F9PitInsights | null;
  loading: boolean;
  error: string;
  symbol: string;
  onReload: () => void;
  onAiPit: () => void;
}) {
  if (loading && !pitData) {
    return (
      <div className="rwb-f9-sub">
        <StateView variant="loading" layout="detail" title="正在加载严格 PIT 实证诊断与波段归因" />
      </div>
    );
  }
  if (error && !pitData) {
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>严格 PIT 实证诊断与波段归因</h3>
          <Button type="button" variant="ghost" size="sm" data-f9-pit-reload="1" onClick={onReload}>
            重试
          </Button>
        </div>
        <StatusBanner tone="danger">{error}</StatusBanner>
      </section>
    );
  }
  if (!pitData || pitData.available === false) {
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>严格 PIT 实证诊断与波段归因</h3>
          <RefreshButton
            size="sm"
            label="刷新"
            loading={loading}
            data-f9-pit-reload="1"
            onClick={onReload}
            aria-label="刷新 PIT 实证"
          />
        </div>
        <StatusBanner tone="info">
          未检测到本地外置盘 PIT 分析仓（可通过 RWB_PIT_LAKE_ROOT 指定路径后刷新查看）。
        </StatusBanner>
      </section>
    );
  }
  if (pitData.found === false) {
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>严格 PIT 实证诊断 · {symbol || pitData.symbol || ''}</h3>
        </div>
        <StateView variant="empty" title="当前标的尚未完成全历史同步">
          <p>可运行 sync_batch 扩容后自动呈现波段归因与形态概率。</p>
        </StateView>
      </section>
    );
  }

  const m = pitData.key_pit_metrics || {};
  const v = pitData.three_horizon_verdict || {};
  const plan = pitData.action_and_risk_plan || {};
  const ctx = pitData.market_context || {};
  const pats = Array.isArray(pitData.recent_patterns) ? pitData.recent_patterns : [];
  const trendWaves = Array.isArray(pitData.waves?.trend_waves) ? pitData.waves.trend_waves : [];
  const shortWaves = Array.isArray(pitData.waves?.short_impulse_waves) ? pitData.waves.short_impulse_waves : [];
  const allWaves = [...trendWaves.slice(0, 8), ...shortWaves.slice(0, 6)];
  const valHist = Array.isArray(pitData.valuation_history) ? pitData.valuation_history.slice(-12).reverse() : [];
  const hldHist = Array.isArray(pitData.holder_history) ? pitData.holder_history.slice(0, 8) : [];

  const kpiItems: Array<[string, string]> = [
    ['获利筹码', fmtPitPct(m.chip_profit_pct)],
    ['上方套牢压制', fmtPitPct(m.chip_overhead_pressure_pct)],
    ['90% 筹码集中度', fmtPitPct(m.chip_conc90_pct)],
    ['近 30 日龙虎榜', m.recent_30d_lhb_hits !== undefined && m.recent_30d_lhb_hits !== null ? `${m.recent_30d_lhb_hits} 次` : '—'],
    ['PIT 净利同比', fmtPitPct(m.latest_pit_yoy_ni_pct, { signed: true })],
    ['PIT ROE', fmtPitPct(m.latest_pit_roe_pct)],
    ['PE-TTM / PB', `${fmtPitNum(m.pe_ttm, 1)} / ${fmtPitNum(m.pb_mrq, 2)}`],
    ['MA20 / MA60', `${fmtPitNum(m.ma20, 2)} / ${fmtPitNum(m.ma60, 2)}`],
  ];

  return (
    <>
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <div className="rwb-f9-pit-head-main">
            <h3>
              严格 PIT 实证诊断{' '}
              <span className="rwb-f9-sec-meta">
                截至 {pitData.as_of_date || '—'} · 大盘 {ctx.regime || '—'} · 电风扇{' '}
                {fmtPitNum(ctx.fan_rotation_speed, 1)}
              </span>
            </h3>
            <Badge tone={pitToneToBadgeTone(pitData.headline_tone)}>
              {pitData.headline_status || '—'}
            </Badge>
          </div>
          <div className="rwb-f9-pit-actions">
            <RefreshButton
              size="sm"
              label="刷新"
              loading={loading}
              data-f9-pit-reload="1"
              onClick={onReload}
              aria-label="刷新 PIT 实证数据"
            />
            <Button
              type="button"
              variant="primary"
              size="sm"
              className="rwb-f9-deep-btn"
              data-f9-ai="pit"
              onClick={onAiPit}
            >
              <span>AI 结合实证深研</span>
              <ShellIcon name="externalLink" />
            </Button>
          </div>
        </div>

        <div className="rwb-f9-pit-horizons">
          <div className="rwb-f9-pit-card">
            <div className="rwb-f9-pit-k">短期（1–15日 · 量价情绪）</div>
            <div className="rwb-f9-pit-v">{v.short_term_1_15d || '—'}</div>
          </div>
          <div className="rwb-f9-pit-card">
            <div className="rwb-f9-pit-k">中期（1–6月 · 趋势筹码）</div>
            <div className="rwb-f9-pit-v">{v.medium_term_1_6m || '—'}</div>
          </div>
          <div className="rwb-f9-pit-card">
            <div className="rwb-f9-pit-k">长期（6月–2年 · 基本面估值）</div>
            <div className="rwb-f9-pit-v">{v.long_term_6m_2y || '—'}</div>
          </div>
        </div>

        <div className="rwb-f9-pit-plan">
          <div>
            <strong>操作与风控建议：</strong>
            {plan.suggested_action || '—'}
          </div>
          <span className="rwb-f9-pit-cap">仓位建议：{plan.position_cap || '—'}</span>
        </div>

        <div className="rwb-f9-pit-kpis">
          {kpiItems.map(([k, val]) => (
            <div key={k} className="rwb-f9-pit-kpi">
              <span>{k}</span>
              <strong className="is-num">{val}</strong>
            </div>
          ))}
        </div>
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>近 10 日触发技术形态与全历史概率</h3>
        </div>
        {pats.length ? (
          <div className="rwb-f9-pit-chips">
            {pats.map((p, idx) => {
              const cls = p.direction === 'warning' ? 'is-warn' : 'is-up';
              const tip = `${p.name || ''} (${p.trade_date || ''}) · 历史样本 ${p.sample_count || 0} · 60日胜率 ${fmtPitPct(p.hist_60d_win_pct)} · 触及成功 ${fmtPitPct(p.barrier_success_pct)} / 失败 ${fmtPitPct(p.barrier_fail_pct)}`;
              return (
                <div
                  key={`${p.pattern_id || p.name || 'pat'}-${idx}`}
                  className={`rwb-f9-pit-pat ${cls}`}
                  data-tooltip={tip}
                >
                  <div className="rwb-f9-pit-pat-name">{p.name || '—'}</div>
                  <div className="rwb-f9-pit-pat-meta">
                    <span className="is-num">60日胜率 {fmtPitPct(p.hist_60d_win_pct)}</span>
                    <span className="is-num">触及成功 {fmtPitPct(p.barrier_success_pct)}</span>
                    <span className="is-num">N={String(p.sample_count || 0)}</span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="rwb-f9-pit-note">近 10 个交易日未触发高显著技术形态信号。</p>
        )}
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>
            全历史双级别波段归因{' '}
            <span className="rwb-f9-sec-meta">
              共 {String(pitData.waves?.total_waves || 0)} 段（展示近期主干与短线）
            </span>
          </h3>
        </div>
        <F9Table
          ariaLabel="全历史双级别波段归因"
          columns={[
            { key: 'range', label: '波段区间' },
            { key: 'days', label: '天数', align: 'right' },
            { key: 'total', label: '总涨跌', align: 'right' },
            { key: 'alpha', label: '剥离β超额', align: 'right' },
            { key: 'capital', label: '主导资金' },
            { key: 'drivers', label: '严格 PIT 归因驱动' },
          ]}
          rows={allWaves.map((w) => {
            const retVal = w.ret_total_pct ?? 0;
            const alphaVal = w.ret_alpha_pct ?? 0;
            const driversText = Array.isArray(w.drivers) ? w.drivers.join(' · ') : '—';
            return {
              range: `${w.t_start || '—'} → ${w.t_end || '—'}`,
              days: `${String(w.trading_days || '—')}日`,
              total: {
                text: fmtPitPct(w.ret_total_pct, { signed: true }),
                tone: retVal > 0 ? 'up' : retVal < 0 ? 'down' : '',
              },
              alpha: {
                text: fmtPitPct(w.ret_alpha_pct, { signed: true }),
                tone: alphaVal > 0 ? 'up' : alphaVal < 0 ? 'down' : '',
              },
              capital: w.capital_type || '—',
              drivers: {
                text: driversText,
                tooltip: driversText,
                className: 'rwb-f9-pit-driver',
              },
            };
          })}
          emptyText="当前标的暂无已切分的波段记录。"
        />
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-pit-split">
          <div>
            <div className="rwb-f9-sec-head">
              <h3>历史 PIT 估值截面（PE / PB / PS）</h3>
            </div>
            <F9Table
              ariaLabel="历史 PIT 估值截面"
              columns={[
                { key: 'date', label: '截面日期' },
                { key: 'close', label: '收盘价', align: 'right' },
                { key: 'pe', label: 'PE-TTM', align: 'right' },
                { key: 'pb', label: 'PB-MRQ', align: 'right' },
                { key: 'ps', label: 'PS-TTM', align: 'right' },
              ]}
              rows={valHist.map((row) => ({
                date: row.trade_date || '—',
                close: fmtPitNum(row.close, 2),
                pe: fmtPitNum(row.pe_ttm, 1),
                pb: fmtPitNum(row.pb_mrq, 2),
                ps: fmtPitNum(row.ps_ttm, 2),
              }))}
              emptyText="暂无历史估值序列。"
            />
          </div>
          <div>
            <div className="rwb-f9-sec-head">
              <h3>股东户数 PIT 筹码集中轨迹</h3>
            </div>
            <F9Table
              ariaLabel="股东户数 PIT 筹码集中轨迹"
              columns={[
                { key: 'stat', label: '统计截止日' },
                { key: 'avail', label: '公告日(PIT)' },
                { key: 'count', label: '股东户数', align: 'right' },
                { key: 'chg', label: '较上期变动', align: 'right' },
              ]}
              rows={hldHist.map((row) => {
                const chgVal = row.holder_chg_pct ?? 0;
                return {
                  stat: row.stat_date || '—',
                  avail: row.available_at || '—',
                  count: row.holder_count != null ? Number(row.holder_count).toLocaleString('zh-CN') : '—',
                  chg: {
                    text: fmtPitPct(row.holder_chg_pct, { signed: true, digits: 2 }),
                    tone: chgVal < 0 ? 'up' : chgVal > 0 ? 'down' : '',
                  },
                };
              })}
              emptyText="暂无股东户数历史序列。"
            />
          </div>
        </div>
        {pitData.disclaimer ? <p className="rwb-f9-pit-note">{pitData.disclaimer}</p> : null}
      </section>
    </>
  );
}
