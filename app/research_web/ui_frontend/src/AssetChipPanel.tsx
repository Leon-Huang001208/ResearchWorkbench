import React from 'react';
import type { AssetChartChipModel } from './workspace-types';

export interface AssetChipPanelProps {
  chip: AssetChartChipModel;
  hidden?: boolean;
  chartLoadingEmpty?: boolean;
  panelRef?: React.RefObject<HTMLElement | null>;
  canvasRef?: React.RefObject<HTMLDivElement | null>;
  onSelectTab: (tab: 'statistics' | 'age') => void;
  onOpenSettings: () => void;
  onLoadChipInputs: () => void;
}

const AGE_DEFINITION =
  '按当前残存筹码概率加权的日线期数。不是已验证的 Wind 均龄公式；停牌缺失日期不补交易日。';

function ChipStatRow({ label, value, title }: { label: string; value: string; title?: string }) {
  return (
    <div className="chip-stat-row">
      <span title={title || undefined}>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

export function AssetChipPanel({
  chip,
  hidden = false,
  chartLoadingEmpty = false,
  panelRef,
  canvasRef,
  onSelectTab,
  onOpenSettings,
  onLoadChipInputs,
}: AssetChipPanelProps) {
  const stats = chip.stats;
  const isReady = chip.status === 'ready' && Boolean(stats);

  return (
    <aside ref={panelRef} className="asset-chip-panel" hidden={hidden}>
      <div className="asset-chip-heading">
        普通筹码{' '}
        <small title="逐日换手衰减与同复权价格估算，非实际持仓">估算</small>
      </div>
      <div
        className="asset-chip-loading-skel"
        data-asset-chip-skel=""
        role="status"
        aria-label="正在加载筹码分布"
        hidden={!chartLoadingEmpty}
      >
        <div className="asset-chip-skel-plot">
          <span className="rwb-skel-bar asset-kline-skel-bar" />
        </div>
        <div className="rwb-inline-skel-rows">
          <span className="rwb-skel-bar rwb-chip-skel-w88" />
          <span className="rwb-skel-bar rwb-chip-skel-w72" />
          <span className="rwb-skel-bar rwb-chip-skel-w80" />
          <span className="rwb-skel-bar rwb-chip-skel-w64" />
        </div>
      </div>
      <div
        ref={canvasRef}
        className="asset-chip-chart"
        data-asset-chip-chart=""
        role="img"
        aria-label="同版本日线与逐日换手率估算筹码分布"
      />
      <div className="chip-window-label" data-asset-chip-window="">
        {chip.windowLabel || '尚未取得完整输入'}
      </div>
      <div className="chip-tabs" data-asset-chip-tabs="">
        <button
          type="button"
          className="chip-tab"
          data-asset-chart-action="chip-tab-statistics"
          aria-pressed={chip.tab === 'statistics'}
          onClick={() => onSelectTab('statistics')}
        >
          筹码统计
        </button>
        <button
          type="button"
          className="chip-tab"
          data-asset-chart-action="chip-tab-age"
          aria-pressed={chip.tab === 'age'}
          onClick={() => onSelectTab('age')}
        >
          筹码龄分析
        </button>
        <button
          type="button"
          className="chip-tab"
          data-asset-chart-action="chip-settings-open"
          onClick={onOpenSettings}
        >
          设置
        </button>
      </div>
      <div className="asset-chip-stats" data-asset-chip-stats="">
        {!isReady || !stats ? (
          <>
            <p className="asset-chip-empty">{chip.reasonText || '筹码估算输入尚未完整取得。'}</p>
            <button
              type="button"
              className="kline-btn"
              data-asset-chart-action="chip-load"
              disabled={chip.chipLoadDisabled}
              title={chip.chipLoadTitle}
              onClick={onLoadChipInputs}
            >
              加载筹码输入
            </button>
          </>
        ) : chip.tab === 'age' ? (
          <>
            <section className="chip-stat-group">
              <h4>全部筹码</h4>
              <ChipStatRow label="筹码均龄（估算）" value={stats.meanAge} title={AGE_DEFINITION} />
              <div className="chip-age-composition" aria-label="全部筹码构成">
                {chip.agesMeta.map((age, idx) => (
                  <span
                    key={age.id}
                    style={{
                      width: `${Math.max(0, stats.ageFractions[idx] || 0) * 100}%`,
                      background: age.color,
                    }}
                    title={`${age.name} ${stats.ageFractionLabels[idx] || '—'}`}
                  />
                ))}
              </div>
              {chip.agesMeta.map((age, idx) => (
                <div key={age.id} className="chip-age-row">
                  <span>
                    <i style={{ background: age.color }} />
                    {age.name}占比
                  </span>
                  <strong>{stats.ageFractionLabels[idx] || '—'}</strong>
                </div>
              ))}
            </section>
            <section className="chip-stat-group">
              <h4>筹码峰区域</h4>
              <ChipStatRow label="筹码峰龄（估算）" value={stats.peakMeanAge} title={AGE_DEFINITION} />
              <div className="chip-age-composition" aria-label="峰区筹码构成">
                {chip.agesMeta.map((age, idx) => (
                  <span
                    key={age.id}
                    style={{
                      width: `${Math.max(0, stats.peakAgeFractions[idx] || 0) * 100}%`,
                      background: age.color,
                    }}
                    title={`${age.name} ${stats.peakAgeFractionLabels[idx] || '—'}`}
                  />
                ))}
              </div>
              {chip.agesMeta.map((age, idx) => (
                <div key={age.id} className="chip-age-row">
                  <span>
                    <i style={{ background: age.color }} />
                    {age.name}占比
                  </span>
                  <strong>{stats.peakAgeFractionLabels[idx] || '—'}</strong>
                </div>
              ))}
            </section>
          </>
        ) : (
          <>
            <section className="chip-stat-group">
              <ChipStatRow label="日期" value={stats.endDate} />
              <ChipStatRow
                label="获利比率"
                value={stats.profitFraction}
                title="成本严格低于所选收盘价；平价筹码另计。"
              />
              <ChipStatRow label="平均成本" value={stats.averageCost} />
              <ChipStatRow label="90%成本" value={stats.cost90} />
              <ChipStatRow
                label="集中度"
                value={stats.concentration90}
                title="集中度：(上界−下界)/(上界＋下界)"
              />
              <ChipStatRow label="70%成本" value={stats.cost70} />
              <ChipStatRow
                label="集中度"
                value={stats.concentration70}
                title="集中度：(上界−下界)/(上界＋下界)"
              />
              {stats.atCostFraction ? <ChipStatRow label="平价筹码" value={stats.atCostFraction} /> : null}
            </section>
            <section className="chip-stat-group">
              <ChipStatRow label="筹码峰" value={stats.peak} />
              <ChipStatRow label="峰区均价" value={stats.peakAverageCost} />
              <ChipStatRow label="上界" value={stats.peakUpper} />
              <ChipStatRow label="下界" value={stats.peakLower} />
              <ChipStatRow
                label="峰区成本权重占比"
                value={stats.peakCapitalFraction}
                title="峰区的一阶成本矩／全部平均成本；不是持股数量占比。"
              />
            </section>
          </>
        )}
      </div>
      <p className="asset-chip-note">
        {chip.note || '首条已取得日线至所选日的估算；不代表实际持仓。'}
      </p>
    </aside>
  );
}
