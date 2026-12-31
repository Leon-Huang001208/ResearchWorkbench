import { fmtMoney, toNum } from '../market-metrics';

export interface BreadthBin {
  label: string;
  count: number;
  tone: string;
}

export function formatCapitalAnchorMoney(
  rawVal: unknown,
  unit: string | null | undefined,
  { signed = false } = {},
): string | null {
  const n = toNum(rawVal);
  if (n === null) return null;
  const u = String(unit || '').trim();
  if (u.includes('万亿')) {
    const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
    return `${sign}${Math.abs(n).toFixed(2)}万亿`;
  }
  if (u.includes('亿')) {
    return fmtMoney(n * 1e8, { signed });
  }
  if (u.includes('万')) {
    return fmtMoney(n * 1e4, { signed });
  }
  if (Math.abs(n) >= 1e5) {
    return fmtMoney(n, { signed });
  }
  return fmtMoney(n * 1e8, { signed });
}

export function BreadthHistogram({
  up,
  flat,
  down,
  totalValid,
  bins,
}: {
  up: number;
  flat: number;
  down: number;
  totalValid: number;
  bins: BreadthBin[];
}) {
  const totalV = Math.max(1, totalValid);
  const upPct = ((up / totalV) * 100).toFixed(1);
  const flatPct = ((flat / totalV) * 100).toFixed(1);
  const downPct = ((down / totalV) * 100).toFixed(1);
  const maxBin = Math.max(1, ...bins.map((b) => b.count));

  return (
    <>
      {totalValid > 0 ? (
        <div className="rwb-mkt-breadth-bar" role="img" aria-label={`上涨 ${up} 平盘 ${flat} 下跌 ${down}`}>
          <span className="is-up" style={{ width: `${upPct}%` }} />
          <span className="is-flat" style={{ width: `${flatPct}%` }} />
          <span className="is-down" style={{ width: `${downPct}%` }} />
        </div>
      ) : null}
      <div className="rwb-mkt-hist" role="img" aria-label="全市场涨跌幅分布直方图">
        {bins.map((bin, idx) => {
          const hPct = bin.count > 0 ? Math.max(5, Math.round((bin.count / maxBin) * 100)) : 0;
          const sharePct = totalValid > 0 ? ((bin.count / totalValid) * 100).toFixed(1) : '0.0';
          const dispLabel = idx === 0 ? '≤-10' : idx === bins.length - 1 ? '≥+10' : bin.label;
          const tipLabel =
            idx === 0
              ? `跌幅 ≥ 9.85%（含主板跌停与双创大跌）：${bin.count} 只（占 ${sharePct}%）`
              : idx === bins.length - 1
                ? `涨幅 ≥ 9.85%（含主板涨停与双创大涨）：${bin.count} 只（占 ${sharePct}%）`
                : `${bin.label}%：${bin.count} 只（占 ${sharePct}%）`;
          return (
            <div key={bin.label} className="rwb-mkt-hist-col" data-tooltip={tipLabel}>
              <span className="rwb-mkt-hist-cnt">{bin.count || ''}</span>
              <div className="rwb-mkt-hist-track">
                <span className={`rwb-mkt-hist-bar is-${bin.tone}`} style={{ height: `${hPct}%` }} />
              </div>
              <span className="rwb-mkt-hist-lbl">{dispLabel}</span>
            </div>
          );
        })}
      </div>
    </>
  );
}
