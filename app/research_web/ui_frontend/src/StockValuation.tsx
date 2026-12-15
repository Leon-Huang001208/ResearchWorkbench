import React, { useSyncExternalStore } from 'react';
import { Button, GlassCard, StatusBanner } from './components';
import type { AssetTopicTab } from './workspace-types';

type Snapshot = {
  symbol: string;
  mode: 'shared' | 'personal';
  pending?: boolean;
  blocked?: boolean;
  message?: string;
  result?: {
    source: string;
    status: string;
    date: string;
    collected: string;
    rows: { label: string; value: number | null; status: string }[];
  };
};

export interface ValuationController {
  subscribe(listener: () => void): () => void;
  getSnapshot(): Snapshot | null;
  shared(symbol: string): Promise<void>;
  personal(symbol: string): Promise<void> | undefined;
  cancel(): void;
}

export function StockValuation({ symbol, tabs, controller }: {
  symbol: string;
  tabs: AssetTopicTab[];
  controller: ValuationController;
}) {
  const current = useSyncExternalStore(controller.subscribe, controller.getSnapshot, () => null);
  const view = current?.symbol === symbol ? current : null;
  const personal = view?.mode === 'personal';
  const result = view?.result;
  return (
    <section className="asset-observation-page" data-rwb-react-asset="true" data-asset-view="overview">
      <div className="rwb-sticky-page-head">
        <header className="asset-page-head">
          <div className="asset-title-group">
            <div className="asset-title-row">
              <a className="asset-back-link" href="#/assets">← 自选</a>
              <h1>个股估值</h1><span className="asset-code-chip">{symbol}</span>
            </div>
          </div>
        </header>
        <nav className="asset-topic-tabs" aria-label="个股专题">
          {tabs.map(tab => (
            <a key={tab.id} href={tab.href} aria-current={tab.active ? 'page' : undefined}
              className={`asset-topic-tab${tab.active ? ' is-active' : ''}`}>{tab.label}</a>
          ))}
        </nav>
      </div>
      <GlassCard title={personal ? '个人查询 · Wind' : '共享估值 · 只读'}
        actions={<>
          <Button disabled={view?.pending} onClick={() => void controller.shared(symbol)}>
            {personal ? '返回共享估值' : '刷新共享估值'}
          </Button>
          <Button variant="primary" disabled={!view || view.pending || view.blocked} aria-describedby="valuation-cost"
            onKeyDown={event => {
              if (event.repeat && (event.key === 'Enter' || event.key === ' ')) event.preventDefault();
            }}
            onClick={event => {
              if (event.detail <= 1) void controller.personal(symbol);
            }}>用本人 Wind 查询</Button>
        </>}>
        <p id="valuation-cost">
          请在本人电脑上运行助手并登录 Wind。<a href="#/settings/data">查看连接状态</a>。连接后仍需试点授权。
          个人查询使用本人额度，取消或超时仍可能扣费，重试可能重复扣费。网站不保存个人结果。
        </p>
        {!view && <StatusBanner>请刷新共享估值以验证当前会话。</StatusBanner>}
        {view?.pending && <StatusBanner actions={<Button onClick={controller.cancel}>取消查询</Button>}>{personal ? '正在等待本人电脑上的助手响应…' : '正在读取共享估值…'}</StatusBanner>}
        {view?.message && <StatusBanner>{view.message}</StatusBanner>}
        {result && <>
          <StatusBanner title={result.status}>
            来源 {result.source} · 数据日期 {result.date} · 采集时间 {result.collected}
          </StatusBanner>
          <div className="market-table-scroll" role="region" tabIndex={0} aria-label="估值指标">
            <table data-no-enhance="true" className="market-table" aria-label={`${symbol} ${personal ? '个人' : '共享'}估值`}>
              <thead><tr><th scope="col">指标</th><th scope="col" className="is-num">数值</th><th scope="col">状态</th></tr></thead>
              <tbody>{result.rows.map(row => (
                <tr key={row.label}>
                  <th scope="row">{row.label}</th><td className="is-num">{row.value ?? '—'}</td><td>{row.status}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </>}
      </GlassCard>
    </section>
  );
}
