import { Button } from '../../components';
import {
  fmtAmount,
  fmtDate,
  fmtShares,
  fmtSigned,
  toNum,
  type F9DataHubSnapshot,
} from '../../asset-f9-model';
import { F9EChartsCanvas } from './F9Charts';
import { F9Table } from './F9Primitives';

export function F9CapitalTab({
  dh,
  errors,
  onLoadMore,
}: {
  dh: F9DataHubSnapshot;
  errors: Record<string, string>;
  onLoadMore?: (topic: string) => Promise<unknown> | void;
}) {
  const rawMargin = Array.isArray(dh.margin) ? dh.margin : [];
  const marginRows = [...rawMargin]
    .reverse()
    .slice(0, 60)
    .map((r) => {
      const buy = toNum(r?.financing_buy);
      const repay = toNum(r?.financing_repay);
      const net = buy !== null && repay !== null ? buy - repay : null;
      return {
        date: fmtDate(r?.date),
        balance: fmtAmount(r?.financing_balance),
        net: net !== null ? fmtAmount(net, true) : '--',
        buy: fmtAmount(buy),
        repay: fmtAmount(repay),
        lending: fmtShares(r?.securities_lending_volume),
      };
    });
  const loadingMoreMargin = Boolean(dh.marginLoadingMore);
  const canLoadMoreMargin = rawMargin.length > 0 && (dh.marginDaysLoaded || 58) < 365;

  const flowRows = (Array.isArray(dh.fundFlow) ? dh.fundFlow : []).slice(0, 20);
  const flowKeys = flowRows.length ? Object.keys(flowRows[0]).filter((k) => k !== 'asset').slice(0, 6) : [];
  const flowLabels: Record<string, string> = {
    date: '交易日',
    main_force_inflow: '主力净流入',
    main_net_inflow: '主力净流入',
    super_large_inflow: '超大单净流入',
    large_inflow: '大单净流入',
    medium_inflow: '中单净流入',
    small_inflow: '小单净流入',
  };

  const billboardRows = (Array.isArray(dh.billboard) ? dh.billboard : []).slice(0, 20).map((r) => ({
    date: fmtDate(r?.TRADE_DATE || r?.trade_date || r?.date),
    chg: toNum(r?.CHANGE_RATE ?? r?.change_pct) !== null ? fmtSigned(toNum(r?.CHANGE_RATE ?? r?.change_pct), '%') : '--',
    net: toNum(r?.BILLBOARD_NET_AMT ?? r?.net_amt) !== null ? fmtAmount(toNum(r?.BILLBOARD_NET_AMT ?? r?.net_amt), true) : '--',
    freeMv: toNum(r?.FREE_MARKET_CAP) !== null ? fmtAmount(toNum(r?.FREE_MARKET_CAP)) : '--',
    reason: String(r?.EXPLANATION || r?.reason || '--'),
  }));

  return (
    <>
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>融资融券走势与明细</h3>
          {canLoadMoreMargin ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="rwb-f9-more-btn"
              data-f9-more="margin"
              pending={loadingMoreMargin}
              onClick={() => void onLoadMore?.('margin')}
            >
              {loadingMoreMargin ? '正在加载更早两融…' : '加载更早 60 日'}
            </Button>
          ) : null}
        </div>
        {rawMargin.length ? (
          <>
            <div className="rwb-f9-chart-legend">
              <span>
                <i className="is-lend" />
                融券余量(左轴)
              </span>
              <span>
                <i className="is-fin" />
                融资余额(右轴)
              </span>
              <span className="rwb-f9-sec-meta">共 {rawMargin.length} 个交易日</span>
            </div>
            <F9EChartsCanvas kind="margin" rows={rawMargin} ariaLabel="融资融券趋势图" />
          </>
        ) : null}
        <F9Table
          ariaLabel="融资融券明细"
          columns={[
            { key: 'date', label: '交易日' },
            { key: 'balance', label: '融资余额', align: 'right' },
            { key: 'net', label: '融资净买入', align: 'right' },
            { key: 'buy', label: '当日融资买入', align: 'right' },
            { key: 'repay', label: '融资偿还', align: 'right' },
            { key: 'lending', label: '融券余量', align: 'right' },
          ]}
          rows={marginRows}
          emptyText={errors.margin || '暂无融资融券数据'}
        />
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>
            历史龙虎榜异动
            {billboardRows.length ? (
              <>
                {' '}
                <span className="rwb-f9-sec-meta">近 {billboardRows.length} 次上榜 · 东财</span>
              </>
            ) : null}
          </h3>
        </div>
        <F9Table
          ariaLabel="历史龙虎榜异动"
          columns={[
            { key: 'date', label: '上榜日期' },
            { key: 'chg', label: '当日涨跌幅', align: 'right' },
            { key: 'net', label: '龙虎榜净买额', align: 'right' },
            { key: 'freeMv', label: '流通市值', align: 'right' },
            { key: 'reason', label: '上榜原因' },
          ]}
          rows={billboardRows}
          emptyText={errors.billboard || '近期无龙虎榜上榜记录'}
        />
      </section>

      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>主力资金流向</h3>
        </div>
        {flowKeys.length ? (
          <F9Table
            ariaLabel="主力资金流向"
            columns={flowKeys.map((k) => ({
              key: k,
              label: flowLabels[k] || k,
              align: k === 'date' ? undefined : 'right',
            }))}
            rows={flowRows.map((r) =>
              Object.fromEntries(
                flowKeys.map((k) => [
                  k,
                  k === 'date'
                    ? fmtDate(r?.[k])
                    : toNum(r?.[k]) !== null
                      ? fmtAmount(r?.[k], true)
                      : String(r?.[k] ?? '--'),
                ]),
              ),
            )}
            emptyText=""
          />
        ) : (
          <div className="rwb-f9-empty">{errors.fundFlow || '上游主力资金流向暂不可用'}</div>
        )}
      </section>
    </>
  );
}
