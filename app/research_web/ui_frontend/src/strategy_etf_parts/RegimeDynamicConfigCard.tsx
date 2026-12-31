import { Badge, Button, Field, GlassCard, SegmentedControl, Select } from '../components';
import { ShellIcon } from '../icons';
import {
  BENCHMARK_OPTIONS,
  CANONICAL_REGIMES,
  DEFAULT_REGIME_MATRICES,
  REGIME_BUCKET_OPTIONS,
  type LookbackOption,
  type RebalanceFreqOption,
  type StrategyEtfRegimeAssets,
  type StrategyRegimeBucketWeights,
  type StrategyRegimeWeightsMatrix,
} from './etfSimTypes';

export interface RegimeDynamicConfigCardProps {
  regimeProfile: 'aggressive' | 'balanced';
  regimeAssets: StrategyEtfRegimeAssets;
  regimeMatrix: StrategyRegimeWeightsMatrix;
  matrixRowSums: Record<string, number>;
  matrixAllValid: boolean;
  isMatrixCustomized: boolean;
  lookback: LookbackOption;
  customStart: string;
  customEnd: string;
  rebalanceFreq: RebalanceFreqOption;
  benchmark: string;
  feeBps: string;
  running: boolean;
  onRegimeProfileChange: (next: 'aggressive' | 'balanced') => void;
  onRegimeAssetChange: (bucket: keyof StrategyEtfRegimeAssets, value: string) => void;
  onMatrixCellChange: (regimeKey: string, bucket: keyof StrategyRegimeBucketWeights, rawVal: string) => void;
  onResetMatrix: () => void;
  onLookbackChange: (next: LookbackOption) => void;
  onCustomStartChange: (val: string) => void;
  onCustomEndChange: (val: string) => void;
  onRebalanceFreqChange: (next: RebalanceFreqOption) => void;
  onBenchmarkChange: (val: string) => void;
  onFeeBpsChange: (val: string) => void;
  onRun: () => void;
}

export function RegimeDynamicConfigCard({
  regimeProfile,
  regimeAssets,
  regimeMatrix,
  matrixRowSums,
  matrixAllValid,
  isMatrixCustomized,
  lookback,
  customStart,
  customEnd,
  rebalanceFreq,
  benchmark,
  feeBps,
  running,
  onRegimeProfileChange,
  onRegimeAssetChange,
  onMatrixCellChange,
  onResetMatrix,
  onLookbackChange,
  onCustomStartChange,
  onCustomEndChange,
  onRebalanceFreqChange,
  onBenchmarkChange,
  onFeeBpsChange,
  onRun,
}: RegimeDynamicConfigCardProps) {
  return (
    <GlassCard
      title="1. PIT 土壤动态择时配置器"
      subtitle="严格因果（t 日使用 t-1 日土壤状态，零未来函数），四类资产按五态矩阵动态切换并扣除真实换手费率"
      actions={
        <div className="rwb-strat-toolbar-group">
          <SegmentedControl
            label="动态配置档位"
            hideLegend
            size="sm"
            value={regimeProfile}
            options={[
              { value: 'aggressive', label: '进攻配置' },
              { value: 'balanced', label: '均衡配置' },
            ]}
            onChange={(next) => onRegimeProfileChange(next as 'aggressive' | 'balanced')}
          />
          <Badge tone={matrixAllValid ? 'success' : 'warning'} size="sm">
            {matrixAllValid ? '矩阵校验 100%' : '存在行合计 ≠ 100%'}
          </Badge>
        </div>
      }
    >
      <div className="rwb-strat-preset-bar" role="group" aria-label="现金桶切换">
        <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>现金桶快捷切换：</span>
        <Button
          size="sm"
          variant={regimeAssets.cash === 'CASH_CN' ? 'primary' : 'secondary'}
          onClick={() => onRegimeAssetChange('cash', 'CASH_CN')}
        >
          含现金1Y
        </Button>
        <Button
          size="sm"
          variant={regimeAssets.cash !== 'CASH_CN' ? 'primary' : 'secondary'}
          onClick={() => onRegimeAssetChange('cash', '511360.SH')}
        >
          纯场内ETF
        </Button>
      </div>

      <div className="rwb-strat-regime-assets" data-regime-assets-picker="">
        {(
          [
            ['equity', '权益桶 (equity)'],
            ['bond', '国债桶 (bond)'],
            ['gold', '黄金桶 (gold)'],
            ['cash', '现金桶 (cash)'],
          ] as const
        ).map(([bucketKey, label]) => (
          <Field key={bucketKey} label={label}>
            {(attrs) => (
              <Select
                {...attrs}
                aria-label={label}
                value={regimeAssets[bucketKey]}
                onChange={(e) => onRegimeAssetChange(bucketKey, e.target.value)}
              >
                {REGIME_BUCKET_OPTIONS[bucketKey].map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        ))}
      </div>

      <details className="rwb-strat-details" data-regime-matrix-editor="">
        <summary>
          <span>五态土壤权重矩阵编辑（5 状态 × 4 资产）</span>
          <span className="rwb-strat-pill-row">
            {isMatrixCustomized ? <Badge tone="info" size="sm">已自定义</Badge> : null}
            <Badge tone={matrixAllValid ? 'success' : 'warning'} size="sm">
              {matrixAllValid ? '全行 = 100%' : '请调整至 100%'}
            </Badge>
          </span>
        </summary>
        <div className="rwb-strat-details-body">
          <div className="rwb-strat-hint-row">
            <span>每行代表该土壤状态下的目标仓位（%），须精确合计为 100%。</span>
            <Button size="sm" variant="ghost" data-regime-matrix-reset="" onClick={onResetMatrix}>
              恢复默认矩阵
            </Button>
          </div>
          <div className="rwb-strat-matrix-scroll">
            <table className="rwb-strat-matrix-table" aria-label="五态土壤权重矩阵">
              <thead>
                <tr>
                  <th>土壤状态</th>
                  <th>权益 %</th>
                  <th>国债 %</th>
                  <th>黄金 %</th>
                  <th>现金 %</th>
                  <th>行合计</th>
                </tr>
              </thead>
              <tbody>
                {CANONICAL_REGIMES.map((reg) => {
                  const row = regimeMatrix[reg.key] || DEFAULT_REGIME_MATRICES[regimeProfile][reg.key];
                  const sum = matrixRowSums[reg.key] ?? 0;
                  const rowOk = Math.abs(sum - 100) <= 0.1;
                  return (
                    <tr key={reg.key}>
                      <td>
                        <strong>{reg.label}</strong>
                        <div className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-2xs)' }}>
                          {reg.key}
                        </div>
                      </td>
                      {(['equity', 'bond', 'gold', 'cash'] as const).map((bucket) => (
                        <td key={bucket}>
                          <input
                            type="number"
                            min="0"
                            max="100"
                            step="1"
                            aria-label={`${reg.label} ${bucket} 权重`}
                            className="rwb-strat-input rwb-strat-matrix-input rwb-strat-num"
                            value={row[bucket]}
                            onChange={(e) => onMatrixCellChange(reg.key, bucket, e.target.value)}
                          />
                        </td>
                      ))}
                      <td className="rwb-strat-num">
                        <Badge tone={rowOk ? 'success' : 'danger'} size="sm">
                          {sum.toFixed(1)}%
                        </Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </details>

      <div className="rwb-strat-params-bar">
        <div className="rwb-strat-toolbar-group">
          <SegmentedControl
            label="回测时间窗口"
            hideLegend
            size="sm"
            value={lookback}
            options={[
              { value: '1Y', label: '1Y' },
              { value: '3Y', label: '3Y' },
              { value: '5Y', label: '5Y' },
              { value: 'MAX', label: '全样本' },
              { value: 'CUSTOM', label: '自定义' },
            ]}
            onChange={(next) => onLookbackChange(next as LookbackOption)}
          />
          {lookback === 'CUSTOM' ? (
            <>
              <input
                type="date"
                aria-label="起始日期"
                className="rwb-strat-input rwb-strat-date-input"
                value={customStart}
                onChange={(e) => onCustomStartChange(e.target.value)}
              />
              <span className="rwb-strat-muted">~</span>
              <input
                type="date"
                aria-label="截止日期"
                className="rwb-strat-input rwb-strat-date-input"
                value={customEnd}
                onChange={(e) => onCustomEndChange(e.target.value)}
              />
            </>
          ) : null}
        </div>

        <div className="rwb-strat-toolbar-group">
          <Select
            aria-label="定期再平衡频率"
            value={rebalanceFreq}
            onChange={(e) => onRebalanceFreqChange(e.target.value as RebalanceFreqOption)}
          >
            <option value="monthly">月度再平衡</option>
            <option value="quarterly">季度再平衡</option>
            <option value="none">仅土壤切换调仓</option>
          </Select>
          <Select
            aria-label="对比基准"
            value={benchmark}
            onChange={(e) => onBenchmarkChange(e.target.value)}
          >
            {BENCHMARK_OPTIONS.map((b) => (
              <option key={b.value} value={b.value}>{b.label}</option>
            ))}
          </Select>
          <Field label="交易费率 (bps)" className="rwb-strat-fee-field">
            {(attrs) => (
              <input
                {...attrs}
                type="number"
                min="0"
                max="100"
                step="1"
                className="rwb-strat-input rwb-strat-num"
                value={feeBps}
                onChange={(e) => onFeeBpsChange(e.target.value)}
              />
            )}
          </Field>
          <Button
            variant="primary"
            size="md"
            pending={running}
            disabled={running || !matrixAllValid}
            data-etf-sim-run=""
            onClick={onRun}
          >
            <ShellIcon name="play" />
            <span>{running ? '回测中…' : '运行动态择时回测'}</span>
          </Button>
        </div>
      </div>
    </GlassCard>
  );
}
