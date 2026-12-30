import React, { useMemo, useState } from 'react';
import { notifyToast } from '../components';
import { FinGPTInteractiveChart, parseInteractiveChartSpec } from '../FinGPTInteractiveChart';
import { ShellIcon } from '../icons';
import type {
  CompareBundle,
  CompareBundleAsset,
  CompareBundleMetricRow,
  WorkspaceFileItem,
} from '../fingpt-m2-types';

const DIMENSION_LABELS: Record<string, string> = {
  performance: '行情表现',
  risk: '风险特征',
  valuation: '估值与规模',
  profitability: '盈利与成长',
};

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

function formatPriceText(asset: CompareBundleAsset): string {
  if (typeof asset.latest_price !== 'number' || !Number.isFinite(asset.latest_price)) return '--';
  return asset.latest_price.toFixed(2);
}

export function FinGPTCompareCard({
  bundle,
  onOpenAuditFile,
}: {
  bundle: CompareBundle;
  onOpenAuditFile?: (relPath: string) => void;
}) {
  const assets = useMemo(() => (Array.isArray(bundle?.assets) ? bundle.assets : []), [bundle]);
  const metrics = useMemo(() => (Array.isArray(bundle?.metrics) ? bundle.metrics : []), [bundle]);
  const parsedChartSpec = useMemo(
    () => (bundle?.chart_spec ? parseInteractiveChartSpec(bundle.chart_spec) : null),
    [bundle?.chart_spec],
  );
  const [activeTab, setActiveTab] = useState<'chart' | 'matrix'>(() => (parsedChartSpec ? 'chart' : 'matrix'));
  const [copied, setCopied] = useState(false);

  if (assets.length < 2) return null;

  const effectiveTab: 'chart' | 'matrix' = activeTab === 'chart' && !parsedChartSpec ? 'matrix' : activeTab;
  const dr = bundle.date_range || {};
  const rangeText = dr.start && dr.end ? `${dr.start} — ${dr.end}` : '';
  const windowLabel = bundle.window_label || bundle.window || '';
  const providersText = Array.isArray(bundle.providers) && bundle.providers.length
    ? bundle.providers.slice(0, 3).join(' / ')
    : 'DataHub';
  const reportDates = Array.from(
    new Set(assets.map((a) => a.report_date).filter((d): d is string => Boolean(d && d.trim()))),
  );
  const gaps = Array.isArray(bundle.gaps) ? bundle.gaps.filter(Boolean) : [];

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

  const chartLineageFile: WorkspaceFileItem | undefined = bundle.chart_path
    ? {
        path: bundle.chart_path,
        name: bundle.chart_path.split('/').pop() || 'compare_nav.chart.json',
        category: 'artifacts',
      }
    : undefined;

  const handleCopyMatrix = async () => {
    const md = buildMatrixMarkdown(bundle);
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

  return (
    <section className="fg-compare-studio" data-compare-studio="true" aria-label="多标的同口径对比看板">
      <header className="fg-compare-studio-head">
        <div className="fg-compare-studio-meta">
          <span className="fg-compare-studio-title">同口径对比</span>
          {windowLabel && (
            <>
              <span className="fg-compare-studio-sep" aria-hidden="true">·</span>
              <span className="fg-compare-studio-window">{windowLabel}</span>
            </>
          )}
          {rangeText && (
            <>
              <span className="fg-compare-studio-sep" aria-hidden="true">·</span>
              <span className="fg-compare-studio-range is-num">
                {rangeText}
                {typeof dr.trading_days === 'number' && dr.trading_days > 0 ? `（${dr.trading_days} 日）` : ''}
              </span>
            </>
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
            {bundle.bundle_path && onOpenAuditFile && (
              <button
                type="button"
                className="fg-compare-studio-action"
                data-compare-open-bundle="true"
                onClick={() => onOpenAuditFile(bundle.bundle_path!)}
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
                {typeof asset.market_cap_yi === 'number' ? (
                  <span>市值 {asset.market_cap_yi.toFixed(0)}亿</span>
                ) : (
                  <span>
                    年化波动 {typeof asset.annualized_vol_pct === 'number' ? `${asset.annualized_vol_pct.toFixed(1)}%` : '--'}
                  </span>
                )}
                <span aria-hidden="true">·</span>
                <span>
                  回撤 {typeof asset.max_drawdown_pct === 'number' ? `${asset.max_drawdown_pct.toFixed(1)}%` : '--'}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {effectiveTab === 'chart' && parsedChartSpec ? (
        <div className="fg-compare-chart-pane" data-compare-pane="chart">
          <FinGPTInteractiveChart
            spec={parsedChartSpec}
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
        <span>
          来源：{providersText}
          {reportDates.length > 0 ? ` · 财报期 ${reportDates.slice(0, 2).join(' / ')}` : ''}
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
