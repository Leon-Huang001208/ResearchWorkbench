import { Button } from '../../components';
import {
  fmtPct,
  fmtShares,
  fmtSigned,
  normalizeHoldingStockHref,
  pickHoldingField,
  type F9DataHubSnapshot,
} from '../../asset-f9-model';
import { F9Table } from './F9Primitives';

export function F9HoldersTab({
  dh,
  errors,
  onReloadTopic,
}: {
  dh: F9DataHubSnapshot;
  errors: Record<string, string>;
  onReloadTopic: (topic: string, options?: { refresh?: boolean }) => void;
}) {
  const details = (Array.isArray(dh.holdersDetails) ? dh.holdersDetails : []).slice(0, 20).map((r, i) => ({
    rank: String(r?.rank ?? i + 1),
    name: String(r?.shareholder_name || '--'),
    ratio: fmtPct(r?.share_ratio),
    qty: fmtShares(r?.holding_quantity),
    chg: r?.change_ratio != null ? fmtSigned(r.change_ratio, '%') : '--',
    cat: String(r?.holder_category || (r?.is_state_owned ? '国有法人' : '--')),
  }));
  const reportPeriod = dh.holdersDetails?.[0]?.report_period || dh.holdersSummary?.report_period || '';
  return (
    <section className="rwb-f9-sub">
      <div className="rwb-f9-sec-head">
        <h3>
          前十大股东明细
          {reportPeriod ? (
            <>
              {' '}
              <span className="rwb-f9-sec-meta">{String(reportPeriod).slice(0, 10)}</span>
            </>
          ) : null}
        </h3>
        {!details.length ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="rwb-f9-more-btn"
            data-f9-reload="holders"
            onClick={() => onReloadTopic('holders', { refresh: true })}
          >
            重新获取
          </Button>
        ) : null}
      </div>
      <F9Table
        ariaLabel="前十大股东明细"
        columns={[
          { key: 'rank', label: '排名' },
          { key: 'name', label: '股东名称' },
          { key: 'ratio', label: '持股比例', align: 'right' },
          { key: 'qty', label: '持股数量', align: 'right' },
          { key: 'chg', label: '较上期变动', align: 'right' },
          { key: 'cat', label: '性质' },
        ]}
        rows={details}
        emptyText={errors.holdersDetails || '暂无十大股东明细'}
      />
    </section>
  );
}

export function F9HoldingsTab({
  dh,
  errors,
  onReloadTopic,
}: {
  dh: F9DataHubSnapshot;
  errors: Record<string, string>;
  onReloadTopic: (topic: string, options?: { refresh?: boolean }) => void;
}) {
  const raw = Array.isArray(dh.fundHoldings) ? dh.fundHoldings : [];
  const byPeriod = new Map<string, Array<Record<string, any>>>();
  for (const row of raw) {
    const p = String(row?.report_period || '最新报告期');
    if (!byPeriod.has(p)) byPeriod.set(p, []);
    byPeriod.get(p)!.push(row);
  }
  const periods = [...byPeriod.keys()].slice(0, 2);
  if (!periods.length) {
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>基金季度重仓股明细</h3>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="rwb-f9-more-btn"
            data-f9-reload="holdings"
            onClick={() => onReloadTopic('holdings', { refresh: true })}
          >
            重新获取
          </Button>
        </div>
        <div className="rwb-f9-empty">{errors.fundHoldings || '暂无公开重仓股数据'}</div>
      </section>
    );
  }
  return (
    <>
      {periods.map((period) => {
        const rows = (byPeriod.get(period) || []).slice(0, 20).map((r, idx) => {
          const code = pickHoldingField(r, ['股票代码', 'code']);
          const name = pickHoldingField(r, ['股票名称', 'name']) || '--';
          return {
            idx: String(idx + 1),
            code: code || '--',
            name: { text: name, href: normalizeHoldingStockHref(code) },
            weight: pickHoldingField(r, ['占净值比例', '占净值 比例', 'weight']) || '--',
            shares: pickHoldingField(r, ['持股数 （万股）', '持股数（万股）', '持股数']) || '--',
            mv:
              pickHoldingField(r, [
                '持仓市值 （万元）',
                '持仓市值 （万元人民币）',
                '持仓市值（万元）',
                '持仓市值',
              ]) || '--',
          };
        });
        return (
          <section key={period} className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>
                季度股票重仓明细{' '}
                <span className="rwb-f9-sec-meta">{period} · 点击股票名称直达看盘</span>
              </h3>
            </div>
            <F9Table
              ariaLabel={`${period}季度股票重仓明细`}
              columns={[
                { key: 'idx', label: '序号' },
                { key: 'code', label: '股票代码' },
                { key: 'name', label: '股票名称' },
                { key: 'weight', label: '占净值比例', align: 'right' },
                { key: 'shares', label: '持股数（万股）', align: 'right' },
                { key: 'mv', label: '持仓市值（万元）', align: 'right' },
              ]}
              rows={rows}
              emptyText="暂无公开重仓股数据"
            />
          </section>
        );
      })}
    </>
  );
}

export function F9DistributionsTab({
  dh,
  errors,
}: {
  dh: F9DataHubSnapshot;
  errors: Record<string, string>;
}) {
  const raw = Array.isArray(dh.fundDistributions) ? dh.fundDistributions : [];
  const rows = raw.slice(0, 30).map((r) => ({
    year: String(r?.['年份'] || '--'),
    regDate: String(r?.['权益登记日'] || '--'),
    exDate: String(r?.['除息日'] || '--'),
    amount: String(r?.['每10份分红'] || r?.distribution || '--'),
    payDate: String(r?.['分红发放日'] || '--'),
  }));
  return (
    <section className="rwb-f9-sub">
      <div className="rwb-f9-sec-head">
        <h3>
          历年分红记录 <span className="rwb-f9-sec-meta">共 {rows.length} 次</span>
        </h3>
      </div>
      <F9Table
        ariaLabel="历年分红记录"
        columns={[
          { key: 'year', label: '年份' },
          { key: 'regDate', label: '权益登记日' },
          { key: 'exDate', label: '除息日' },
          { key: 'amount', label: '分红方案' },
          { key: 'payDate', label: '发放日' },
        ]}
        rows={rows}
        emptyText={errors.fundDistributions || '暂无历年分红记录'}
      />
    </section>
  );
}
