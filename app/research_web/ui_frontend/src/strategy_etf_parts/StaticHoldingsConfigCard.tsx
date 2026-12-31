import { Badge, Button, Field, GlassCard, SegmentedControl, Select } from '../components';
import { ShellIcon } from '../icons';
import { returnTierMeta } from './etfSimHelpers';
import {
  BENCHMARK_OPTIONS,
  type AnyRow,
  type LookbackOption,
  type RebalanceFreqOption,
  type StrategyEtfSimHoldingDraft,
} from './etfSimTypes';

export interface StaticHoldingsConfigCardProps {
  holdings: StrategyEtfSimHoldingDraft[];
  weightSum: number;
  weightSumValid: boolean;
  holdingsValid: boolean;
  universeBySym: Map<string, AnyRow>;
  etfSearch: string;
  searchCandidates: AnyRow[];
  lookback: LookbackOption;
  customStart: string;
  customEnd: string;
  rebalanceFreq: RebalanceFreqOption;
  benchmark: string;
  feeBps: string;
  running: boolean;
  onEqualize: () => void;
  onNormalize: () => void;
  onApplyPitPreset: (cashSymbol: 'CASH_CN' | '511360.SH', label: string) => void;
  onApplyGsPreset: () => void;
  onApplyStaticPreset: (label: string, presetHoldings: StrategyEtfSimHoldingDraft[]) => void;
  onWeightChange: (symbol: string, nextVal: string) => void;
  onRemoveHolding: (symbol: string) => void;
  onEtfSearchChange: (val: string) => void;
  onAddHolding: (symbol: string, name?: string) => void;
  onLookbackChange: (next: LookbackOption) => void;
  onCustomStartChange: (val: string) => void;
  onCustomEndChange: (val: string) => void;
  onRebalanceFreqChange: (next: RebalanceFreqOption) => void;
  onBenchmarkChange: (val: string) => void;
  onFeeBpsChange: (val: string) => void;
  onRun: () => void;
  onOpenAsset?: (symbol: string) => void;
}

export function StaticHoldingsConfigCard({
  holdings,
  weightSum,
  weightSumValid,
  holdingsValid,
  universeBySym,
  etfSearch,
  searchCandidates,
  lookback,
  customStart,
  customEnd,
  rebalanceFreq,
  benchmark,
  feeBps,
  running,
  onEqualize,
  onNormalize,
  onApplyPitPreset,
  onApplyGsPreset,
  onApplyStaticPreset,
  onWeightChange,
  onRemoveHolding,
  onEtfSearchChange,
  onAddHolding,
  onLookbackChange,
  onCustomStartChange,
  onCustomEndChange,
  onRebalanceFreqChange,
  onBenchmarkChange,
  onFeeBpsChange,
  onRun,
  onOpenAsset,
}: StaticHoldingsConfigCardProps) {
  return (
    <GlassCard
      title="1. 组合权重配置器"
      subtitle="支持 2–8 只 ETF / 虚拟现金(中债1Y)，严格内连接对齐历史区间，绝不前向填充伪造收益"
      actions={
        <div className="rwb-strat-toolbar-group">
          <Button size="sm" variant="ghost" onClick={onEqualize}>
            等权
          </Button>
          <Button size="sm" variant="ghost" onClick={onNormalize}>
            归一化至100%
          </Button>
          <Badge tone={weightSumValid ? 'success' : 'warning'} size="sm">
            权重和 <span className="rwb-strat-num">{weightSum.toFixed(1)}%</span>
          </Badge>
        </div>
      }
    >
      <div className="rwb-strat-preset-bar" role="group" aria-label="快捷配置模板">
        <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>快捷模板：</span>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => onApplyPitPreset('CASH_CN', 'PIT当前配置(含现金1Y)')}
        >
          PIT当前配置(含现金1Y)
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => onApplyPitPreset('511360.SH', 'PIT纯场内ETF')}
        >
          PIT纯场内ETF
        </Button>
        <Button size="sm" variant="secondary" onClick={onApplyGsPreset}>
          国盛多资产权重
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() =>
            onApplyStaticPreset('股债60/40', [
              { symbol: '510300.SH', name: '沪深300ETF', weight_pct: 60 },
              { symbol: '511260.SH', name: '十年国债ETF', weight_pct: 40 },
            ])
          }
        >
          股债60/40
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() =>
            onApplyStaticPreset('全天候均衡', [
              { symbol: '510300.SH', name: '沪深300ETF', weight_pct: 25 },
              { symbol: '510880.SH', name: '红利ETF', weight_pct: 15 },
              { symbol: '511260.SH', name: '十年国债ETF', weight_pct: 35 },
              { symbol: '518880.SH', name: '黄金ETF', weight_pct: 15 },
              { symbol: 'CASH_CN', name: '现金(中债1Y)', weight_pct: 10 },
            ])
          }
        >
          全天候均衡
        </Button>
      </div>

      <div className="rwb-strat-holding-list">
        {holdings.map((h) => {
          const meta = universeBySym.get(h.symbol.toUpperCase());
          const tier = returnTierMeta(meta?.return_tier || (h.symbol === 'CASH_CN' ? 'cash_1y' : undefined));
          const isCash = h.symbol.toUpperCase() === 'CASH_CN';
          return (
            <div className="rwb-strat-holding-row" key={h.symbol}>
              <div className="rwb-strat-holding-info">
                {onOpenAsset && !isCash ? (
                  <button
                    type="button"
                    className="rwb-strat-sym-btn"
                    onClick={() => onOpenAsset(h.symbol)}
                  >
                    <span>{meta?.name || h.name || h.symbol}</span>
                    <span className="rwb-strat-muted rwb-strat-num">{h.symbol}</span>
                  </button>
                ) : (
                  <span>
                    <strong>{meta?.name || h.name || h.symbol}</strong>{' '}
                    <span className="rwb-strat-muted rwb-strat-num">{h.symbol}</span>
                  </span>
                )}
                <div className="rwb-strat-pill-row">
                  <Badge tone={tier.tone} size="sm">{tier.label}</Badge>
                  {meta?.earliest_date ? (
                    <span className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
                      起 {meta.earliest_date}
                    </span>
                  ) : null}
                </div>
              </div>
              <div className="rwb-strat-holding-weight">
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  max="100"
                  aria-label={`${h.symbol} 权重占比`}
                  className="rwb-strat-input rwb-strat-num"
                  value={h.weight_pct}
                  onChange={(e) => onWeightChange(h.symbol, e.target.value)}
                />
                <span className="rwb-strat-muted">%</span>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={holdings.length <= 2}
                  aria-label={`移除 ${h.symbol}`}
                  data-tooltip="移除标的"
                  onClick={() => onRemoveHolding(h.symbol)}
                >
                  <ShellIcon name="trash" />
                </Button>
              </div>
            </div>
          );
        })}
      </div>

      {holdings.length < 8 ? (
        <div className="rwb-strat-etf-adder">
          <input
            type="search"
            className="rwb-strat-input"
            aria-label="搜索并添加 ETF"
            placeholder="搜索代码或名称添加 ETF（如 510500 / 红利 / 纳指 / 30年国债 / CASH_CN）…"
            value={etfSearch}
            onChange={(e) => onEtfSearchChange(e.target.value)}
          />
          {etfSearch.trim() ? (
            <div className="rwb-strat-etf-results" role="listbox" aria-label="ETF 搜索候选">
              {searchCandidates.length > 0 ? (
                searchCandidates.map((item) => {
                  const tier = returnTierMeta(item.return_tier);
                  return (
                    <button
                      key={item.symbol}
                      type="button"
                      className="rwb-strat-etf-option"
                      onClick={() => onAddHolding(item.symbol, item.name)}
                    >
                      <span>
                        <strong>{item.name || item.symbol}</strong>{' '}
                        <span className="rwb-strat-muted rwb-strat-num">{item.symbol}</span>
                      </span>
                      <span className="rwb-strat-pill-row">
                        <Badge tone={tier.tone} size="sm">{tier.label}</Badge>
                        {item.earliest_date ? (
                          <span className="rwb-strat-muted rwb-strat-num">{item.earliest_date}</span>
                        ) : null}
                      </span>
                    </button>
                  );
                })
              ) : (
                <div className="rwb-strat-hint-row" style={{ padding: 'var(--space-2)' }}>
                  <span>未在目录中匹配到「{etfSearch.trim()}」</span>
                  <Button size="sm" variant="ghost" onClick={() => onAddHolding(etfSearch.trim())}>
                    直接添加代码
                  </Button>
                </div>
              )}
            </div>
          ) : null}
        </div>
      ) : null}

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
            aria-label="再平衡频率"
            value={rebalanceFreq}
            onChange={(e) => onRebalanceFreqChange(e.target.value as RebalanceFreqOption)}
          >
            <option value="monthly">月度再平衡</option>
            <option value="quarterly">季度再平衡</option>
            <option value="none">不调仓（买入持有）</option>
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
            disabled={running || !holdingsValid || !weightSumValid}
            data-etf-sim-run=""
            onClick={onRun}
          >
            <ShellIcon name="play" />
            <span>{running ? '回测中…' : '运行回测'}</span>
          </Button>
        </div>
      </div>
    </GlassCard>
  );
}
