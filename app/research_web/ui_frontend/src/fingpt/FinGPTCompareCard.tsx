import React, { useEffect, useMemo, useRef, useState } from 'react';
import { notifyToast } from '../components';
import { FinGPTInteractiveChart, parseInteractiveChartSpec } from '../FinGPTInteractiveChart';
import { ShellIcon } from '../icons';
import type {
  CompareBundle,
  CompareBundleAsset,
  CompareBundleMetricRow,
  CompareDimensionId,
  CompareWindowId,
  ReferencedTickerPayload,
  WorkspaceFileItem,
} from '../fingpt-m2-types';

const DIMENSION_LABELS: Record<string, string> = {
  performance: '行情表现',
  risk: '风险特征',
  valuation: '估值与规模',
  profitability: '盈利与成长',
};

const WINDOW_TABS: ReadonlyArray<{ id: Exclude<CompareWindowId, 'custom'>; label: string }> = [
  { id: '1m', label: '近1月' },
  { id: '3m', label: '近3月' },
  { id: '6m', label: '近6月' },
  { id: 'ytd', label: '今年' },
  { id: '1y', label: '近1年' },
  { id: '3y', label: '近3年' },
  { id: '5y', label: '近5年' },
];

function todayIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function buildWindowCacheKey(windowId: CompareWindowId, startDate?: string, endDate?: string): string {
  if (windowId === 'custom') return `custom:${startDate || ''}:${endDate || ''}`;
  return windowId;
}

function formatSignedPct(val: number | null | undefined): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(2)}%`;
}

function formatMetricValue(val: number | null | undefined, row: CompareBundleMetricRow): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  if (row.format === 'signed_pct') return formatSignedPct(val);
  if (row.format === 'pct') return `${val.toFixed(2)}%`;
  if (row.format === 'ratio') return `${val.toFixed(2)}${row.unit || 'x'}`;
  if (row.format === 'number_yi') return `${val.toFixed(2)}${row.unit || '亿'}`;
  if (row.format === 'corr') return val.toFixed(2);
  return `${val.toFixed(2)}${row.unit || ''}`;
}

function directionalTone(val: number | null | undefined, key: string): 'up' | 'down' | 'flat' {
  if (typeof val !== 'number' || !Number.isFinite(val) || Math.abs(val) < 1e-6) return 'flat';
  if (
    key === 'period_return_pct' ||
    key === 'change_pct' ||
    key === 'revenue_yoy_pct' ||
    key === 'net_profit_yoy_pct'
  ) {
    return val > 0 ? 'up' : 'down';
  }
  return 'flat';
}

function buildMatrixMarkdown(bundle: CompareBundle): string {
  const assets = bundle.assets || [];
  const metrics = bundle.metrics || [];
  if (!assets.length) return '';
  const header = `| 指标 | ${assets.map((a) => `${a.name}(${a.symbol})`).join(' | ')} |`;
  const sep = `| --- | ${assets.map(() => '---:').join(' | ')} |`;
  const priceRow = `| 最新价 | ${assets
    .map((a) => (typeof a.latest_price === 'number' && Number.isFinite(a.latest_price) ? a.latest_price.toFixed(2) : '--'))
    .join(' | ')} |`;
  const dataRows = metrics.map((row) => {
    const cells = assets.map((a) => formatMetricValue(row.values?.[a.symbol], row));
    return `| ${row.label} | ${cells.join(' | ')} |`;
  });
  return [header, sep, priceRow, ...dataRows].join('\n');
}

function csvEscape(cell: string): string {
  if (/[",\n\r]/.test(cell)) return `"${cell.replace(/"/g, '""')}"`;
  return cell;
}

export function buildCompareCsv(bundle: CompareBundle): string {
  const assets = bundle.assets || [];
  const metrics = bundle.metrics || [];
  const lines: string[] = [];
  lines.push(['指标', ...assets.map((a) => `${a.name}(${a.symbol})`)].map(csvEscape).join(','));
  lines.push(
    [
      '最新价',
      ...assets.map((a) =>
        typeof a.latest_price === 'number' && Number.isFinite(a.latest_price) ? a.latest_price.toFixed(2) : '',
      ),
    ]
      .map(csvEscape)
      .join(','),
  );
  for (const row of metrics) {
    lines.push(
      [row.label, ...assets.map((a) => formatMetricValue(row.values?.[a.symbol], row))]
        .map((c) => csvEscape(c === '--' ? '' : c))
        .join(','),
    );
  }
  const navView = bundle.chart_spec?.views?.find((v) => v.id === 'nav') || bundle.chart_spec;
  const dates = navView?.x_axis?.categories || [];
  const series = navView?.series || [];
  if (dates.length > 0 && series.length > 0) {
    lines.push('');
    lines.push(['日期 (基期=100)', ...series.map((s) => s.name)].map(csvEscape).join(','));
    for (let i = 0; i < dates.length; i += 1) {
      const vals = series.map((s) => {
        const pt = s.data[i];
        return typeof pt === 'number' && Number.isFinite(pt) ? pt.toFixed(2) : '';
      });
      lines.push([String(dates[i]), ...vals].map(csvEscape).join(','));
    }
  }
  return `\uFEFF${lines.join('\n')}`;
}

function formatPriceText(asset: CompareBundleAsset): string {
  if (typeof asset.latest_price !== 'number' || !Number.isFinite(asset.latest_price)) return '--';
  return asset.latest_price.toFixed(2);
}

export function FinGPTCompareCard({
  bundle,
  onOpenAuditFile,
  onPreviewCompare,
}: {
  bundle: CompareBundle;
  onOpenAuditFile?: (relPath: string) => void;
  onPreviewCompare?: (
    payload: {
      tickers: ReferencedTickerPayload[];
      window: CompareWindowId;
      dimensions?: CompareDimensionId[];
      startDate?: string;
      endDate?: string;
      asOf?: string;
    },
    opts?: { signal?: AbortSignal },
  ) => Promise<CompareBundle>;
}) {
  const initialWindow = (bundle?.window as CompareWindowId) || '1y';
  const initialKey = buildWindowCacheKey(initialWindow, bundle?.start_date || undefined, bundle?.end_date || undefined);
  const [bundleCache, setBundleCache] = useState<Record<string, CompareBundle>>(() => ({
    [initialKey]: bundle,
  }));
  const [selectedKey, setSelectedKey] = useState<string>(initialKey);
  const [switchingKey, setSwitchingKey] = useState<string | null>(null);
  const [customOpen, setCustomOpen] = useState(false);
  const [draftStart, setDraftStart] = useState(() => bundle?.start_date || bundle?.date_range?.start || '');
  const [draftEnd, setDraftEnd] = useState(() => bundle?.end_date || bundle?.date_range?.end || '');
  const [dateError, setDateError] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const customWrapRef = useRef<HTMLDivElement | null>(null);

  const activeBundle = bundleCache[selectedKey] || bundle;
  const selectedWindow = (activeBundle?.window as CompareWindowId) || initialWindow;
  const maxIso = todayIsoDate();

  useEffect(() => {
    if (!customOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (customWrapRef.current && !customWrapRef.current.contains(ev.target as Node)) {
        setCustomOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.stopPropagation();
        setCustomOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [customOpen]);
  const assets = useMemo(() => (Array.isArray(activeBundle?.assets) ? activeBundle.assets : []), [activeBundle]);
  const metrics = useMemo(() => (Array.isArray(activeBundle?.metrics) ? activeBundle.metrics : []), [activeBundle]);
  const parsedChartSpec = useMemo(
    () => (activeBundle?.chart_spec ? parseInteractiveChartSpec(activeBundle.chart_spec) : null),
    [activeBundle?.chart_spec],
  );
  const [activeTab, setActiveTab] = useState<'chart' | 'matrix'>(() => (parsedChartSpec ? 'chart' : 'matrix'));
  const [copied, setCopied] = useState(false);

  if (assets.length < 2) return null;

  const effectiveTab: 'chart' | 'matrix' = activeTab === 'chart' && !parsedChartSpec ? 'matrix' : activeTab;
  const dr = activeBundle.date_range || {};
  const rangeText = dr.start && dr.end ? `${dr.start} — ${dr.end}` : '';
  const windowLabel = activeBundle.window_label || activeBundle.window || '';
  const providersText =
    Array.isArray(activeBundle.providers) && activeBundle.providers.length
      ? activeBundle.providers.slice(0, 3).join(' / ')
      : 'DataHub';
  const reportDates = Array.from(
    new Set(assets.map((a) => a.report_date).filter((d): d is string => Boolean(d && d.trim()))),
  );
  const gaps = Array.isArray(activeBundle.gaps) ? activeBundle.gaps.filter(Boolean) : [];
  const pairwiseCorr =
    typeof activeBundle.pairwise_correlation === 'number' && Number.isFinite(activeBundle.pairwise_correlation)
      ? activeBundle.pairwise_correlation
      : null;

  const groupedMetrics = useMemo(() => {
    const groups: Array<{ dim: string; label: string; rows: CompareBundleMetricRow[] }> = [];
    for (const row of metrics) {
      const dim = row.dimension || 'other';
      let existing = groups.find((g) => g.dim === dim);
      if (!existing) {
        existing = { dim, label: DIMENSION_LABELS[dim] || dim, rows: [] };
        groups.push(existing);
      }
      existing.rows.push(row);
    }
    return groups;
  }, [metrics]);

  const chartLineageFile: WorkspaceFileItem | undefined = activeBundle.chart_path
    ? {
        path: activeBundle.chart_path,
        name: activeBundle.chart_path.split('/').pop() || 'compare_nav.chart.json',
        category: 'artifacts',
      }
    : undefined;

  const handleSelectWindow = async (
    nextWin: CompareWindowId,
    customRange?: { startDate: string; endDate?: string },
  ) => {
    const cacheKey = buildWindowCacheKey(nextWin, customRange?.startDate, customRange?.endDate);
    if (cacheKey === selectedKey && !switchingKey) return;
    if (bundleCache[cacheKey]) {
      setSelectedKey(cacheKey);
      return;
    }
    if (!onPreviewCompare) return;
    abortRef.current?.abort();
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    abortRef.current = ctrl;
    setSwitchingKey(cacheKey);
    try {
      const tickers: ReferencedTickerPayload[] = assets.map((a) => ({
        symbol: a.symbol,
        name: a.name,
        market: a.market,
        asset_type: a.asset_type,
      }));
      const dims = Array.isArray(activeBundle.dimensions)
        ? (activeBundle.dimensions as CompareDimensionId[])
        : undefined;
      const fresh = await onPreviewCompare(
        {
          tickers,
          window: nextWin,
          dimensions: dims,
          startDate: nextWin === 'custom' ? customRange?.startDate : undefined,
          endDate: nextWin === 'custom' ? customRange?.endDate : undefined,
          asOf: activeBundle.as_of || undefined,
        },
        { signal: ctrl?.signal },
      );
      if (ctrl?.signal.aborted) return;
      setBundleCache((prev) => ({ ...prev, [cacheKey]: fresh }));
      setSelectedKey(cacheKey);
    } catch (err) {
      if (ctrl?.signal.aborted) return;
      notifyToast(err instanceof Error ? err.message : '切换时间窗口失败');
    } finally {
      if (!ctrl?.signal.aborted) setSwitchingKey(null);
    }
  };

  const applyCardCustomDates = () => {
    const s = draftStart.trim();
    const e = draftEnd.trim();
    if (!s) {
      setDateError('请选择开始日期');
      return;
    }
    if (s > maxIso) {
      setDateError('开始日期不能晚于今天');
      return;
    }
    if (e && e > maxIso) {
      setDateError('截止日期不能晚于今天');
      return;
    }
    if (e && s >= e) {
      setDateError('开始日期必须早于截止日期');
      return;
    }
    setDateError('');
    setCustomOpen(false);
    void handleSelectWindow('custom', { startDate: s, endDate: e || undefined });
  };

  const handleCopyMatrix = async () => {
    const md = buildMatrixMarkdown(activeBundle);
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      setCopied(true);
      notifyToast('已复制同口径对比矩阵');
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      notifyToast('复制失败，请检查浏览器剪贴板权限');
    }
  };

  const handleExportCsv = () => {
    const csv = buildCompareCsv(activeBundle);
    if (!csv) return;
    try {
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      const codes = assets
        .slice(0, 3)
        .map((item) => item.symbol.replace(/[^A-Za-z0-9]/g, ''))
        .join('_');
      a.href = url;
      a.download = `compare_${codes || 'assets'}_${selectedWindow}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      notifyToast('已导出同口径对比 CSV');
    } catch {
      notifyToast('导出 CSV 失败');
    }
  };

  return (
    <section
      className={`fg-compare-studio${switchingKey ? ' is-loading' : ''}`}
      data-compare-studio="true"
      data-compare-active-window={selectedWindow}
      aria-label="多标的同口径对比看板"
    >
      <header className="fg-compare-studio-head">
        <div className="fg-compare-studio-meta">
          <span className="fg-compare-studio-title">同口径对比</span>
          {onPreviewCompare ? (
            <div className="fg-compare-studio-win-bar" role="tablist" aria-label="切换对比时间窗口" data-compare-card-windows="true">
              {WINDOW_TABS.map((wt) => {
                const isActive = (switchingKey ? switchingKey === wt.id : selectedWindow === wt.id);
                return (
                  <button
                    key={wt.id}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    disabled={Boolean(switchingKey)}
                    className={`fg-compare-studio-win-btn${isActive ? ' is-active' : ''}`}
                    data-compare-card-window={wt.id}
                    onClick={() => void handleSelectWindow(wt.id)}
                  >
                    {wt.label}
                  </button>
                );
              })}
            </div>
          ) : (
            windowLabel && (
              <>
                <span className="fg-compare-studio-sep" aria-hidden="true">·</span>
                <span className="fg-compare-studio-window">{windowLabel}</span>
              </>
            )
          )}
          {switchingKey ? (
            <span className="fg-compare-studio-range" role="status">
              刷新中…
            </span>
          ) : onPreviewCompare ? (
            <div className="fg-compare-card-custom-wrap" ref={customWrapRef}>
              <button
                type="button"
                className={`fg-compare-studio-range fg-compare-studio-range-btn is-num${selectedWindow === 'custom' ? ' is-active' : ''}`}
                data-compare-card-custom-trigger="true"
                aria-haspopup="dialog"
                aria-expanded={customOpen}
                aria-label="自定义对比起止日期"
                onClick={() => {
                  setDraftStart(activeBundle.start_date || dr.start || '');
                  setDraftEnd(activeBundle.end_date || dr.end || '');
                  setDateError('');
                  setCustomOpen((v) => !v);
                }}
              >
                <span>
                  {rangeText || '自定义日期'}
                  {typeof dr.trading_days === 'number' && dr.trading_days > 0 ? `（${dr.trading_days} 日）` : ''}
                </span>
                <ShellIcon name="chevronDown" className="ui-icon fg-compare-range-chev" />
              </button>
              {customOpen && (
                <div className="fg-compare-card-date-pop" role="dialog" aria-label="自定义对比起止日期" data-compare-card-date-pop="true">
                  <div className="fg-compare-date-panel">
                    <label className="fg-compare-date-field">
                      <span className="fg-compare-date-label">起始</span>
                      <input
                        type="date"
                        className="fg-compare-date-input is-num"
                        data-compare-card-date-start="true"
                        value={draftStart}
                        max={draftEnd || maxIso}
                        onChange={(e) => {
                          setDraftStart(e.target.value);
                          setDateError('');
                        }}
                      />
                    </label>
                    <label className="fg-compare-date-field">
                      <span className="fg-compare-date-label">截止</span>
                      <input
                        type="date"
                        className="fg-compare-date-input is-num"
                        data-compare-card-date-end="true"
                        value={draftEnd}
                        min={draftStart || undefined}
                        max={maxIso}
                        onChange={(e) => {
                          setDraftEnd(e.target.value);
                          setDateError('');
                        }}
                      />
                    </label>
                    {dateError && (
                      <div className="fg-compare-date-error" role="alert">
                        {dateError}
                      </div>
                    )}
                    <div className="fg-compare-date-actions">
                      {draftEnd ? (
                        <button
                          type="button"
                          className="fg-compare-date-clear"
                          onClick={() => {
                            setDraftEnd('');
                            setDateError('');
                          }}
                        >
                          设至今日
                        </button>
                      ) : (
                        <span className="fg-compare-date-note">留空即至今</span>
                      )}
                      <button
                        type="button"
                        className="fg-compare-date-apply"
                        data-compare-card-date-apply="true"
                        onClick={applyCardCustomDates}
                      >
                        应用
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            rangeText && (
              <span className="fg-compare-studio-range is-num">
                {rangeText}
                {typeof dr.trading_days === 'number' && dr.trading_days > 0 ? `（${dr.trading_days} 日）` : ''}
              </span>
            )
          )}
        </div>
        <div className="fg-compare-studio-controls">
          <div className="fg-compare-studio-tabs" role="tablist" aria-label="对比视图切换">
            {parsedChartSpec && (
              <button
                type="button"
                role="tab"
                aria-selected={effectiveTab === 'chart'}
                className={`fg-compare-studio-tab${effectiveTab === 'chart' ? ' is-active' : ''}`}
                data-compare-tab="chart"
                onClick={() => setActiveTab('chart')}
              >
                走势对比
              </button>
            )}
            <button
              type="button"
              role="tab"
              aria-selected={effectiveTab === 'matrix'}
              className={`fg-compare-studio-tab${effectiveTab === 'matrix' ? ' is-active' : ''}`}
              data-compare-tab="matrix"
              onClick={() => setActiveTab('matrix')}
            >
              核心矩阵
            </button>
          </div>
          <div className="fg-compare-studio-actions">
            <button
              type="button"
              className="fg-compare-studio-action"
              data-compare-copy="true"
              onClick={() => void handleCopyMatrix()}
            >
              <ShellIcon name={copied ? 'check' : 'copy'} />
              <span>{copied ? '已复制' : '复制表'}</span>
            </button>
            <button
              type="button"
              className="fg-compare-studio-action"
              data-compare-export-csv="true"
              onClick={handleExportCsv}
            >
              <ShellIcon name="download" />
              <span>CSV</span>
            </button>
            {activeBundle.bundle_path && onOpenAuditFile && (
              <button
                type="button"
                className="fg-compare-studio-action"
                data-compare-open-bundle="true"
                onClick={() => onOpenAuditFile(activeBundle.bundle_path!)}
              >
                <ShellIcon name="table" />
                <span>底表</span>
              </button>
            )}
          </div>
        </div>
      </header>

      <div
        className="fg-compare-kpi-strip"
        data-compare-kpi-strip="true"
        style={{ '--fg-cmp-cols': String(Math.min(assets.length, 4)) } as React.CSSProperties}
      >
        {assets.map((asset) => {
          const retTone = directionalTone(asset.period_return_pct, 'period_return_pct');
          const subBits: string[] = [];
          if (typeof asset.market_cap_yi === 'number') {
            subBits.push(`市值 ${asset.market_cap_yi.toFixed(0)}亿`);
          }
          if (typeof asset.pe_ttm === 'number') {
            subBits.push(`PE ${asset.pe_ttm.toFixed(1)}x`);
          } else if (subBits.length === 0 && typeof asset.annualized_vol_pct === 'number') {
            subBits.push(`波动 ${asset.annualized_vol_pct.toFixed(1)}%`);
          }
          subBits.push(
            `回撤 ${typeof asset.max_drawdown_pct === 'number' ? `${asset.max_drawdown_pct.toFixed(1)}%` : '--'}`,
          );
          return (
            <div key={asset.symbol} className="fg-compare-kpi-cell" data-compare-kpi={asset.symbol}>
              <div className="fg-compare-kpi-head">
                <strong className="fg-compare-kpi-name" title={asset.name}>
                  {asset.name}
                </strong>
                <span className="fg-compare-kpi-code is-num">{asset.symbol}</span>
              </div>
              <div className="fg-compare-kpi-values">
                <span className="fg-compare-kpi-price is-num">{formatPriceText(asset)}</span>
                <span className={`fg-compare-kpi-ret is-num is-${retTone}`} data-compare-return={asset.symbol}>
                  {formatSignedPct(asset.period_return_pct)}
                </span>
              </div>
              <div className="fg-compare-kpi-sub is-num">
                {subBits.map((bit, bIdx) => (
                  <React.Fragment key={bit}>
                    {bIdx > 0 && <span aria-hidden="true">·</span>}
                    <span>{bit}</span>
                  </React.Fragment>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      {effectiveTab === 'chart' && parsedChartSpec ? (
        <div className="fg-compare-chart-pane" data-compare-pane="chart">
          <FinGPTInteractiveChart
            spec={parsedChartSpec}
            embedded
            lineageFile={chartLineageFile}
            onOpenLineageFile={onOpenAuditFile}
          />
        </div>
      ) : (
        <div className="fg-compare-matrix-pane" data-compare-pane="matrix">
          <div className="fg-compare-matrix-scroll">
            <table className="fg-compare-matrix-table" data-compare-matrix-table="true">
              <thead>
                <tr>
                  <th scope="col" className="fg-compare-col-dim">
                    指标
                  </th>
                  {assets.map((asset) => (
                    <th key={asset.symbol} scope="col" className="fg-compare-col-asset">
                      <span className="fg-compare-th-name">{asset.name}</span>
                      <span className="fg-compare-th-code is-num">{asset.symbol}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {groupedMetrics.map((group) => (
                  <React.Fragment key={group.dim}>
                    <tr className="fg-compare-group-row">
                      <th scope="rowgroup" colSpan={assets.length + 1}>
                        {group.label}
                      </th>
                    </tr>
                    {group.rows.map((row) => {
                      const bestSet = new Set(row.best_symbols || []);
                      return (
                        <tr key={row.key} data-compare-metric={row.key}>
                          <th scope="row" className="fg-compare-row-label">
                            {row.label}
                          </th>
                          {assets.map((asset) => {
                            const rawVal = row.values?.[asset.symbol];
                            const isBest = bestSet.has(asset.symbol);
                            const isMissing = rawVal === null || rawVal === undefined;
                            const tone = directionalTone(rawVal, row.key);
                            return (
                              <td
                                key={asset.symbol}
                                className={`fg-compare-val-cell is-num${isBest ? ' is-best' : ''}${isMissing ? ' is-missing' : ''}${tone !== 'flat' ? ` is-${tone}` : ''}`}
                                data-compare-best={isBest ? 'true' : undefined}
                              >
                                {formatMetricValue(rawVal, row)}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <footer className="fg-compare-studio-foot">
        <span className="is-num">
          来源：{providersText}
          {reportDates.length > 0 ? ` · 财报期 ${reportDates.slice(0, 2).join(' / ')}` : ''}
          {pairwiseCorr !== null ? ` · 日收益相关系数 ${pairwiseCorr.toFixed(2)}` : ''}
        </span>
        {gaps.length > 0 && (
          <span className="fg-compare-studio-gaps" data-compare-gaps="true">
            缺口：{gaps.join('；')}
          </span>
        )}
      </footer>
    </section>
  );
}
