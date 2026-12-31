import { useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  GlassCard,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import { EtfBacktestResultsSection } from './strategy_etf_parts/EtfBacktestResultsSection';
import { RegimeDynamicConfigCard } from './strategy_etf_parts/RegimeDynamicConfigCard';
import { StaticHoldingsConfigCard } from './strategy_etf_parts/StaticHoldingsConfigCard';
import {
  cloneMatrix,
  fmtNum,
  fmtPct,
  formatWarningText,
  mapGsMultiAssetToHoldings,
  normalizeWeightsTo100,
  pctToneClass,
  readSavedPlans,
  toNum,
  writeSavedPlans,
} from './strategy_etf_parts/etfSimHelpers';
import {
  BACKTEST_UNAVAILABLE_REASONS,
  BENCHMARK_OPTIONS,
  CANONICAL_REGIMES,
  DEFAULT_HOLDINGS,
  DEFAULT_REGIME_ASSETS,
  DEFAULT_REGIME_MATRICES,
  MAX_SAVED_PLANS,
  NOOP,
  type AnyRow,
  type LookbackOption,
  type RebalanceFreqOption,
  type SavedEtfPlan,
  type StrategyEtfRegimeAssets,
  type StrategyEtfSimDraft,
  type StrategyEtfSimHoldingDraft,
  type StrategyEtfSimMode,
  type StrategyEtfSimRunPayload,
  type StrategyEtfSimWorkspaceProps,
  type StrategyRegimeBucketWeights,
  type StrategyRegimeWeightsMatrix,
} from './strategy_etf_parts/etfSimTypes';
import './styles/strategy-workspace.css';

export type {
  StrategyEtfRegimeAssets,
  StrategyEtfSimDraft,
  StrategyEtfSimHoldingDraft,
  StrategyEtfSimMode,
  StrategyEtfSimRunPayload,
  StrategyEtfSimWorkspaceProps,
  StrategyRegimeBucketWeights,
  StrategyRegimeWeightsMatrix,
};

export function StrategyEtfSimWorkspace({
  loading = false,
  running = false,
  creatingDraft = false,
  error = '',
  universe = null,
  result = null,
  overview = null,
  macroMultiAsset = [],
  initialDraft = null,
  onRunBacktest,
  onRefreshUniverse = NOOP,
  onCreateReportDraft,
  onOpenAsset,
}: StrategyEtfSimWorkspaceProps) {
  const [simMode, setSimMode] = useState<StrategyEtfSimMode>('static');
  const [regimeProfile, setRegimeProfile] = useState<'aggressive' | 'balanced'>('aggressive');
  const [regimeAssets, setRegimeAssets] = useState<StrategyEtfRegimeAssets>(DEFAULT_REGIME_ASSETS);
  const [regimeMatrix, setRegimeMatrix] = useState<StrategyRegimeWeightsMatrix>(() => cloneMatrix('aggressive'));
  const [isMatrixCustomized, setIsMatrixCustomized] = useState(false);
  const [draftPending, setDraftPending] = useState(false);

  const [planName, setPlanName] = useState('PIT 当前配置模拟');
  const [holdings, setHoldings] = useState<StrategyEtfSimHoldingDraft[]>(DEFAULT_HOLDINGS);
  const [etfSearch, setEtfSearch] = useState('');
  const [lookback, setLookback] = useState<LookbackOption>('5Y');
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [rebalanceFreq, setRebalanceFreq] = useState<RebalanceFreqOption>('quarterly');
  const [benchmark, setBenchmark] = useState<string>('000300.SH');
  const [feeBps, setFeeBps] = useState<string>('5');
  const [savedPlans, setSavedPlans] = useState<SavedEtfPlan[]>(() => readSavedPlans());
  const [localError, setLocalError] = useState('');

  const universeItems: AnyRow[] = useMemo(() => {
    if (Array.isArray(universe?.items)) return universe.items;
    if (Array.isArray(universe?.etfs)) return universe.etfs;
    if (Array.isArray(universe)) return universe;
    return [];
  }, [universe]);

  const universeBySym = useMemo(() => {
    const map = new Map<string, AnyRow>();
    for (const item of universeItems) {
      const sym = String(item?.symbol || '').trim().toUpperCase();
      if (sym) map.set(sym, item);
    }
    return map;
  }, [universeItems]);

  useEffect(() => {
    if (!initialDraft || !Array.isArray(initialDraft.holdings) || initialDraft.holdings.length < 2) return;
    setHoldings(normalizeWeightsTo100(initialDraft.holdings.slice(0, 8)));
    if (initialDraft.name) setPlanName(initialDraft.name);
    setLocalError('');
  }, [initialDraft]);

  const weightSum = useMemo(
    () => Number(holdings.reduce((acc, h) => acc + (Number(h.weight_pct) || 0), 0).toFixed(1)),
    [holdings],
  );
  const weightSumValid = Math.abs(weightSum - 100) <= 0.15;
  const holdingsValid = holdings.length >= 2 && holdings.length <= 8 && holdings.every((h) => Number(h.weight_pct) > 0);

  const matrixRowSums = useMemo(() => {
    const out: Record<string, number> = {};
    for (const r of CANONICAL_REGIMES) {
      const row = regimeMatrix[r.key] || DEFAULT_REGIME_MATRICES[regimeProfile][r.key];
      out[r.key] = Number(
        ((Number(row.equity) || 0) + (Number(row.bond) || 0) + (Number(row.gold) || 0) + (Number(row.cash) || 0)).toFixed(1),
      );
    }
    return out;
  }, [regimeMatrix, regimeProfile]);

  const matrixAllValid = useMemo(
    () => CANONICAL_REGIMES.every((r) => Math.abs((matrixRowSums[r.key] ?? 0) - 100) <= 0.1),
    [matrixRowSums],
  );

  const handleRegimeProfileChange = (next: 'aggressive' | 'balanced') => {
    setRegimeProfile(next);
    setRegimeMatrix(cloneMatrix(next));
    setIsMatrixCustomized(false);
    setLocalError('');
  };

  const handleMatrixCellChange = (
    regimeKey: string,
    bucket: keyof StrategyRegimeBucketWeights,
    rawVal: string,
  ) => {
    const parsed = rawVal === '' ? 0 : Math.max(0, Math.min(100, Number(rawVal)));
    setRegimeMatrix((prev) => ({
      ...prev,
      [regimeKey]: {
        ...(prev[regimeKey] || DEFAULT_REGIME_MATRICES[regimeProfile][regimeKey]),
        [bucket]: Number.isFinite(parsed) ? parsed : 0,
      },
    }));
    setIsMatrixCustomized(true);
  };

  const handleResetMatrix = () => {
    setRegimeMatrix(cloneMatrix(regimeProfile));
    setIsMatrixCustomized(false);
    setLocalError('');
  };

  const handleCreateWeeklyDraft = async () => {
    if (!onCreateReportDraft || !result?.available) return;
    setDraftPending(true);
    try {
      await onCreateReportDraft({
        profile: simMode === 'regime_dynamic' ? regimeProfile : (overview?.profile === 'balanced' ? 'balanced' : 'aggressive'),
        etf_backtest_snapshot: result,
      });
    } catch (err: any) {
      notifyToast(String(err?.message || '生成周报草稿失败'), { tone: 'error' });
    } finally {
      setDraftPending(false);
    }
  };

  const searchCandidates = useMemo(() => {
    const existing = new Set(holdings.map((h) => h.symbol.toUpperCase()));
    const q = etfSearch.trim().toLowerCase();
    const filtered = universeItems.filter((item) => {
      const sym = String(item?.symbol || '').toUpperCase();
      if (!sym || existing.has(sym)) return false;
      if (!q) return true;
      const hay = `${sym} ${item?.name || ''} ${item?.category || ''}`.toLowerCase();
      return hay.includes(q);
    });
    return filtered.slice(0, 10);
  }, [universeItems, holdings, etfSearch]);

  const applyPitPreset = (cashSymbol: 'CASH_CN' | '511360.SH', label: string) => {
    const bar = overview?.allocation?.asset_bar;
    const eq = toNum(bar?.equity_pct) ?? 35;
    const bd = toNum(bar?.bond_pct) ?? 37;
    const gd = toNum(bar?.gold_pct) ?? 19;
    const cs = toNum(bar?.cash_pct) ?? 9;
    const raw: StrategyEtfSimHoldingDraft[] = [
      { symbol: '510300.SH', name: universeBySym.get('510300.SH')?.name || '沪深300ETF', weight_pct: eq },
      { symbol: '511260.SH', name: universeBySym.get('511260.SH')?.name || '十年国债ETF', weight_pct: bd },
      { symbol: '518880.SH', name: universeBySym.get('518880.SH')?.name || '黄金ETF', weight_pct: gd },
      {
        symbol: cashSymbol,
        name: universeBySym.get(cashSymbol)?.name || (cashSymbol === 'CASH_CN' ? '现金(中债1Y)' : '短融ETF'),
        weight_pct: cs,
      },
    ].filter((item) => item.weight_pct > 0);
    setHoldings(normalizeWeightsTo100(raw));
    setPlanName(label);
    setLocalError('');
  };

  const applyGsPreset = () => {
    const mapped = mapGsMultiAssetToHoldings(macroMultiAsset, universeBySym);
    if (mapped.length < 2) {
      notifyToast('当前未获取到足够的国盛多资产权重，已保留当前组合', { tone: 'warning' });
      return;
    }
    setHoldings(mapped);
    setPlanName('国盛多资产权重配置');
    setLocalError('');
  };

  const applyStaticPreset = (label: string, presetHoldings: StrategyEtfSimHoldingDraft[]) => {
    setHoldings(
      presetHoldings.map((h) => ({
        ...h,
        name: universeBySym.get(h.symbol)?.name || h.name,
      })),
    );
    setPlanName(label);
    setLocalError('');
  };

  const handleAddHolding = (symbol: string, name?: string) => {
    const norm = symbol.trim().toUpperCase();
    if (!norm) return;
    if (holdings.length >= 8) {
      notifyToast('组合最多支持 8 只 ETF 标的', { tone: 'warning' });
      return;
    }
    if (holdings.some((h) => h.symbol.toUpperCase() === norm)) {
      notifyToast(`${norm} 已在组合中`, { tone: 'info' });
      return;
    }
    const remaining = Math.max(5, Number((100 - weightSum).toFixed(1)));
    setHoldings((prev) => [
      ...prev,
      { symbol: norm, name: name || universeBySym.get(norm)?.name || norm, weight_pct: remaining },
    ]);
    setEtfSearch('');
  };

  const handleRemoveHolding = (symbol: string) => {
    if (holdings.length <= 2) {
      notifyToast('组合至少需要 2 只标的', { tone: 'warning' });
      return;
    }
    setHoldings((prev) => prev.filter((h) => h.symbol !== symbol));
  };

  const handleWeightChange = (symbol: string, nextVal: string) => {
    const parsed = nextVal === '' ? 0 : Math.max(0, Math.min(100, Number(nextVal)));
    setHoldings((prev) =>
      prev.map((h) => (h.symbol === symbol ? { ...h, weight_pct: Number.isFinite(parsed) ? parsed : 0 } : h)),
    );
  };

  const handleEqualize = () => {
    const eq = Number((100 / holdings.length).toFixed(1));
    setHoldings((prev) =>
      prev.map((h, idx) => ({
        ...h,
        weight_pct: idx === prev.length - 1 ? Number((100 - eq * (prev.length - 1)).toFixed(1)) : eq,
      })),
    );
  };

  const handleRun = async () => {
    setLocalError('');
    const fee = Math.max(0, Math.min(100, toNum(feeBps) ?? 5));
    let payload: StrategyEtfSimRunPayload;

    if (simMode === 'regime_dynamic') {
      if (!matrixAllValid) {
        setLocalError('五态土壤权重矩阵中存在行合计不等于 100% 的状态，请修正后再运行动态回测。');
        return;
      }
      payload = {
        mode: 'regime_dynamic',
        regime_profile: regimeProfile,
        regime_assets: { ...regimeAssets },
        ...(isMatrixCustomized ? { regime_weights_override: regimeMatrix } : {}),
        rebalance_freq: rebalanceFreq,
        benchmark,
        fee_bps: fee,
      };
    } else {
      if (!holdingsValid) {
        setLocalError('请保持 2–8 只标的且每只权重 > 0%。');
        return;
      }
      if (!weightSumValid) {
        setLocalError(`当前权重合计 ${weightSum.toFixed(1)}%，请点击「归一化至100%」后再运行回测。`);
        return;
      }
      payload = {
        mode: 'static',
        holdings: holdings.map((h) => ({ symbol: h.symbol, weight_pct: Number(h.weight_pct) })),
        rebalance_freq: rebalanceFreq,
        benchmark,
        fee_bps: fee,
      };
    }

    if (lookback === 'CUSTOM') {
      if (customStart && customEnd && customStart >= customEnd) {
        setLocalError('自定义回测起始日期必须早于截止日期。');
        return;
      }
      if (customStart) payload.start_date = customStart;
      if (customEnd) payload.end_date = customEnd;
    } else {
      payload.lookback = lookback;
    }
    try {
      await onRunBacktest?.(payload);
    } catch (err: any) {
      setLocalError(String(err?.message || '组合回测请求失败'));
    }
  };

  const handleSaveSnapshot = () => {
    if (!result?.metrics) return;
    const m = result.metrics;
    const isDynamicResult = result.mode === 'regime_dynamic';
    const snapshotHoldings: StrategyEtfSimHoldingDraft[] =
      isDynamicResult && Array.isArray(result.holding_contributions) && result.holding_contributions.length > 0
        ? result.holding_contributions.map((h: AnyRow) => ({
            symbol: String(h.symbol || ''),
            name: String(h.name || h.symbol || ''),
            weight_pct: Number(h.weight_pct) || 0,
          }))
        : holdings.map((h) => ({ ...h }));
    const snap: SavedEtfPlan = {
      id: `${Date.now()}`,
      name:
        planName.trim() ||
        (isDynamicResult
          ? `动态择时(${regimeProfile === 'balanced' ? '均衡' : '进攻'})`
          : `方案 ${savedPlans.length + 1}`),
      savedAt: new Date().toISOString().slice(0, 16).replace('T', ' '),
      holdings: snapshotHoldings,
      rebalance_freq: result.rebalance_freq || rebalanceFreq,
      benchmark: result.benchmark || benchmark,
      fee_bps: toNum(result.fee_bps) ?? (toNum(feeBps) ?? 5),
      effectiveRange: `${result.effective_start_date || '--'} ~ ${result.effective_end_date || '--'}`,
      metrics: {
        total_return_pct: toNum(m.total_return_pct),
        cagr_pct: toNum(m.cagr_pct),
        sharpe: toNum(m.sharpe),
        calmar: toNum(m.calmar),
        max_drawdown_pct: toNum(m.max_drawdown_pct),
        excess_return_pct: toNum(m.excess_return_pct),
      },
    };
    const next = [snap, ...savedPlans].slice(0, MAX_SAVED_PLANS);
    setSavedPlans(next);
    writeSavedPlans(next);
    notifyToast(`已保存对比方案「${snap.name}」（最多保留 ${MAX_SAVED_PLANS} 套）`, { tone: 'success' });
  };

  const handleDeleteSavedPlan = (id: string) => {
    const next = savedPlans.filter((p) => p.id !== id);
    setSavedPlans(next);
    writeSavedPlans(next);
  };

  const handleLoadSavedPlan = (plan: SavedEtfPlan) => {
    setPlanName(plan.name);
    setHoldings(plan.holdings.map((h) => ({ ...h })));
    setRebalanceFreq((plan.rebalance_freq as RebalanceFreqOption) || 'quarterly');
    setBenchmark(plan.benchmark || '000300.SH');
    setFeeBps(String(plan.fee_bps ?? 5));
    notifyToast(`已载入方案「${plan.name}」`, { tone: 'info' });
  };

  const lakeUnavailable = Boolean(universe && universe.available === false);
  const metrics = result?.metrics || null;
  const dataWarnings: string[] = Array.isArray(result?.data_warnings) ? result.data_warnings : [];
  const activeResultBenchmark = result?.benchmark || benchmark;
  const benchmarkLabel =
    BENCHMARK_OPTIONS.find((b) => b.value === activeResultBenchmark)?.label || activeResultBenchmark;

  const savedPlanCols: DataTableColumn[] = [
    { key: 'name', label: '方案名称', align: 'left' },
    { key: 'range', label: '区间 / 调仓', align: 'left' },
    { key: 'cagr', label: '年化 CAGR', align: 'right' },
    { key: 'sharpe', label: '夏普', align: 'right' },
    { key: 'calmar', label: '卡玛', align: 'right' },
    { key: 'dd', label: '最大回撤', align: 'right' },
    { key: 'excess', label: '相对基准超额', align: 'right' },
    { key: 'ops', label: '操作', align: 'right' },
  ];

  const savedPlanRows: DataTableRow[] = savedPlans.map((p) => ({
    id: p.id,
    cells: {
      name: (
        <div data-tooltip={p.holdings.map((h) => `${h.symbol} ${h.weight_pct}%`).join(' · ')}>
          <strong>{p.name}</strong>
          <div className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
            {p.holdings.map((h) => `${h.symbol.replace(/\.(SH|SZ)$/, '')} ${h.weight_pct}%`).join(' / ')}
          </div>
        </div>
      ),
      range: (
        <div className="rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
          <div>{p.effectiveRange}</div>
          <div className="rwb-strat-muted">{p.rebalance_freq} · {p.fee_bps}bps</div>
        </div>
      ),
      cagr: <span className={pctToneClass(p.metrics.cagr_pct)}>{fmtPct(p.metrics.cagr_pct)}</span>,
      sharpe: <span className="rwb-strat-num">{fmtNum(p.metrics.sharpe, 2)}</span>,
      calmar: <span className="rwb-strat-num">{fmtNum(p.metrics.calmar, 2)}</span>,
      dd: <span className="rwb-strat-num">{fmtPct(p.metrics.max_drawdown_pct, 2, false)}</span>,
      excess: <span className={pctToneClass(p.metrics.excess_return_pct)}>{fmtPct(p.metrics.excess_return_pct)}</span>,
      ops: (
        <div className="rwb-strat-row-actions">
          <Button size="sm" variant="ghost" onClick={() => handleLoadSavedPlan(p)}>
            载入
          </Button>
          <Button
            size="sm"
            variant="ghost"
            aria-label={`删除方案 ${p.name}`}
            onClick={() => handleDeleteSavedPlan(p.id)}
          >
            <ShellIcon name="trash" />
          </Button>
        </div>
      ),
    },
  }));

  return (
    <div className="rwb-strat-root" data-strategy-etf-sim-workspace="true">
      <header className="rwb-strat-header rwb-sticky-page-head">
        <div className="rwb-strat-title-group">
          <p className="rwb-strat-eyebrow">STRATEGY · ETF PORTFOLIO SIMULATION</p>
          <div className="rwb-strat-title-row">
            <ShellIcon name="pieChart" />
            <h1>ETF 组合模拟</h1>
            <Badge tone="neutral" size="sm">
              PIT 湖实盘日线 · <span className="rwb-strat-num">{universe?.total ?? (universeItems.length || '--')}</span> 只 ETF
            </Badge>
          </div>
        </div>
        <div className="rwb-strat-header-actions">
          <SegmentedControl
            label="回测模式"
            hideLegend
            size="sm"
            value={simMode}
            options={[
              { value: 'static', label: '固定权重再平衡' },
              { value: 'regime_dynamic', label: 'PIT 土壤动态择时' },
            ]}
            onChange={(next) => {
              setSimMode(next as StrategyEtfSimMode);
              setLocalError('');
            }}
          />
          {result?.available && onCreateReportDraft ? (
            <Button
              size="sm"
              variant="secondary"
              pending={draftPending || creatingDraft}
              disabled={draftPending || creatingDraft}
              data-etf-report-draft=""
              onClick={() => { void handleCreateWeeklyDraft(); }}
            >
              <ShellIcon name="document" />
              <span>送入报告起草周报 →</span>
            </Button>
          ) : null}
          <RefreshButton label="刷新标的池" loading={loading} onClick={() => onRefreshUniverse()} />
        </div>
      </header>

      {error || localError ? (
        <StatusBanner tone="danger" title="回测异常" onDismiss={localError ? () => setLocalError('') : undefined}>
          {error || localError}
        </StatusBanner>
      ) : null}

      {loading && !universe ? (
        <StateView variant="loading" layout="cards" title="正在加载 PIT 湖 ETF 标的目录" />
      ) : lakeUnavailable ? (
        <StateView
          variant="empty"
          title="尚未检测到本地 PIT 研究湖"
          action={<Button variant="primary" onClick={() => onRefreshUniverse()}>重新检测</Button>}
        >
          ETF 组合模拟直连 WorkDisk PIT 湖日线与 NAV 总回报序列，请确认磁盘已挂载。
        </StateView>
      ) : (
        <>
          {simMode === 'regime_dynamic' ? (
            <RegimeDynamicConfigCard
              regimeProfile={regimeProfile}
              regimeAssets={regimeAssets}
              regimeMatrix={regimeMatrix}
              matrixRowSums={matrixRowSums}
              matrixAllValid={matrixAllValid}
              isMatrixCustomized={isMatrixCustomized}
              lookback={lookback}
              customStart={customStart}
              customEnd={customEnd}
              rebalanceFreq={rebalanceFreq}
              benchmark={benchmark}
              feeBps={feeBps}
              running={running}
              onRegimeProfileChange={handleRegimeProfileChange}
              onRegimeAssetChange={(bucketKey, value) =>
                setRegimeAssets((prev) => ({ ...prev, [bucketKey]: value }))
              }
              onMatrixCellChange={handleMatrixCellChange}
              onResetMatrix={handleResetMatrix}
              onLookbackChange={setLookback}
              onCustomStartChange={setCustomStart}
              onCustomEndChange={setCustomEnd}
              onRebalanceFreqChange={setRebalanceFreq}
              onBenchmarkChange={setBenchmark}
              onFeeBpsChange={setFeeBps}
              onRun={() => { void handleRun(); }}
            />
          ) : (
            <StaticHoldingsConfigCard
              holdings={holdings}
              weightSum={weightSum}
              weightSumValid={weightSumValid}
              holdingsValid={holdingsValid}
              universeBySym={universeBySym}
              etfSearch={etfSearch}
              searchCandidates={searchCandidates}
              lookback={lookback}
              customStart={customStart}
              customEnd={customEnd}
              rebalanceFreq={rebalanceFreq}
              benchmark={benchmark}
              feeBps={feeBps}
              running={running}
              onEqualize={handleEqualize}
              onNormalize={() => setHoldings((prev) => normalizeWeightsTo100(prev))}
              onApplyPitPreset={applyPitPreset}
              onApplyGsPreset={applyGsPreset}
              onApplyStaticPreset={applyStaticPreset}
              onWeightChange={handleWeightChange}
              onRemoveHolding={handleRemoveHolding}
              onEtfSearchChange={setEtfSearch}
              onAddHolding={handleAddHolding}
              onLookbackChange={setLookback}
              onCustomStartChange={setCustomStart}
              onCustomEndChange={setCustomEnd}
              onRebalanceFreqChange={setRebalanceFreq}
              onBenchmarkChange={setBenchmark}
              onFeeBpsChange={setFeeBps}
              onRun={() => { void handleRun(); }}
              onOpenAsset={onOpenAsset}
            />
          )}

          {running && !result ? (
            <StateView variant="loading" layout="detail" title="正在基于 PIT 湖实盘数据计算组合回测" />
          ) : result && result.available === false ? (
            <StatusBanner tone="warning" title="本次组合回测未能生成结果">
              <div>
                {BACKTEST_UNAVAILABLE_REASONS[String(result.reason || '')] ||
                  `回测未返回有效区间（${result.reason || 'unknown'}）。`}
                {Array.isArray(result.missing_symbols) && result.missing_symbols.length > 0 ? (
                  <> 缺失标的：<strong className="rwb-strat-num">{result.missing_symbols.join('、')}</strong>。</>
                ) : null}
                {result.limiting_symbol ? (
                  <> 受限标的：<strong className="rwb-strat-num">{result.limiting_symbol}</strong>。</>
                ) : null}
                {dataWarnings.length > 0 ? (
                  <> 数据提示：{dataWarnings.map(formatWarningText).join('；')}</>
                ) : null}
              </div>
            </StatusBanner>
          ) : result && metrics ? (
            <EtfBacktestResultsSection
              result={result}
              metrics={metrics}
              benchmarkLabel={benchmarkLabel}
              planName={planName}
              onPlanNameChange={setPlanName}
              onSaveSnapshot={handleSaveSnapshot}
              onOpenAsset={onOpenAsset}
            />
          ) : null}

          {savedPlans.length > 0 ? (
            <GlassCard
              title={`已保存方案横向对比（${savedPlans.length}/${MAX_SAVED_PLANS}）`}
              subtitle="保存在本地浏览器，便于并排对比 2–3 套配置权重与风控表现"
            >
              <DataTable
                ariaLabel="本地保存 ETF 模拟方案对比表"
                columns={savedPlanCols}
                rows={savedPlanRows}
                dense
              />
            </GlassCard>
          ) : null}
        </>
      )}
    </div>
  );
}
