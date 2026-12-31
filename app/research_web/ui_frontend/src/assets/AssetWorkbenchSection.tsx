import React, { useEffect, useRef, useState } from 'react';
import { Badge, Button, GlassCard, GlassSurface, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import type { AssetWorkspaceProps } from '../workspace-types';
import { AssetTable } from './AssetTable';
import { sanitizeHref, toTone } from './asset-workspace-helpers';

export function AssetWorkbenchSection({
  section,
  title,
  symbol,
  notices = [],
  loading = false,
  error = null,
  searchPlaceholder = '筛选指数、基金或债券代码/名称',
  workbenchQuery = '',
  workbenchHandoffHref = '#/fingpt',
  workbenchRows = [],
  workbenchColumns = [],
  workbenchSummaryCards = [],
  workbenchCapabilities = [],
  workbenchDatasetIds = [],
  workbenchSourceSession = '',
  workbenchResult = null,
  onWorkbenchSearch,
  onHandoffToFinGPT,
  onRefresh,
}: Pick<
  AssetWorkspaceProps,
  | 'section'
  | 'title'
  | 'symbol'
  | 'notices'
  | 'loading'
  | 'error'
  | 'searchPlaceholder'
  | 'workbenchQuery'
  | 'workbenchHandoffHref'
  | 'workbenchRows'
  | 'workbenchColumns'
  | 'workbenchSummaryCards'
  | 'workbenchCapabilities'
  | 'workbenchDatasetIds'
  | 'workbenchSourceSession'
  | 'workbenchResult'
  | 'onWorkbenchSearch'
  | 'onHandoffToFinGPT'
  | 'onRefresh'
>) {
  const [wbQuery, setWbQuery] = useState(workbenchQuery);
  const wbSearchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setWbQuery(workbenchQuery);
  }, [workbenchQuery]);

  return (
    <section
      className="asset-workbench-page"
      data-rwb-react-asset="true"
      data-asset-section={section}
    >
      <div className="rwb-sticky-page-head">
        <header className="asset-page-head">
          <div className="asset-title-group">
            <div className="asset-title-row">
              <h1>{title}</h1>
            </div>
          </div>
          <div className="asset-head-actions">
            <RefreshButton
              size="sm"
              label="刷新"
              data-refresh=""
              onClick={onRefresh ? () => onRefresh() : undefined}
            />
            <a
              className="rwb-btn rwb-btn-primary"
              href={sanitizeHref(workbenchHandoffHref) || '#/fingpt'}
              data-workbench-handoff="fingpt"
              data-source-session={workbenchSourceSession}
              data-dataset-ids={JSON.stringify(workbenchDatasetIds)}
              onClick={
                onHandoffToFinGPT
                  ? (e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      onHandoffToFinGPT(section);
                    }
                  : undefined
              }
            >
              <ShellIcon name="chat" />
              <span>深度研究</span>
            </a>
          </div>
        </header>

        <nav className="asset-topic-tabs" aria-label="资产工作台子视图">
          <a href="#/assets" className="asset-topic-tab">自选</a>
          <a href="#/assets/indexes" className={`asset-topic-tab${section === 'indexes' ? ' is-active' : ''}`}>指数</a>
          <a href="#/assets/funds" className={`asset-topic-tab${section === 'funds' ? ' is-active' : ''}`}>基金</a>
          <a href="#/assets/bonds" className={`asset-topic-tab${section === 'bonds' ? ' is-active' : ''}`}>债券</a>
        </nav>
      </div>

      <div className="asset-notices" data-asset-workspace-notices="">
        {notices.map((n, idx) => (
          <StatusBanner key={n.id || `aw-notice-${idx}`} tone={toTone(n.tone)}>
            {n.text}
          </StatusBanner>
        ))}
      </div>

      <GlassSurface className="rwb-card asset-workbench-toolbar">
        <div className="market-filter-controls">
          <div className="market-search-input-wrap">
            <input
              ref={wbSearchInputRef}
              type="search"
              className="rwb-input"
              aria-label={searchPlaceholder}
              placeholder={searchPlaceholder}
              value={wbQuery}
              onChange={(e) => {
                const next = e.currentTarget.value;
                setWbQuery(next);
                onWorkbenchSearch?.(next);
              }}
            />
            {wbQuery ? (
              <button
                type="button"
                className="market-search-clear"
                data-workbench-search-clear=""
                aria-label="清空筛选"
                onClick={() => {
                  setWbQuery('');
                  onWorkbenchSearch?.('');
                  wbSearchInputRef.current?.focus?.({ preventScroll: true });
                }}
              >
                ×
              </button>
            ) : null}
          </div>
        </div>
        {section === 'bonds' ? (
          <p className="asset-inline-note">债券数据源待接入，后续按已核验来源开放。</p>
        ) : null}
        {workbenchCapabilities.length > 0 ? (
          <div className="workbench-query-list">
            {workbenchCapabilities.map((cap) => (
              <form
                key={cap.id}
                className="workbench-query-form"
                data-workbench-query=""
                data-capability={cap.id}
              >
                <div className="workbench-form-grid">
                  <strong className="workbench-cap-name">{cap.name}</strong>
                  <label className="workbench-field">
                    <span>来源</span>
                    <select name="source" className="rwb-select" defaultValue="auto">
                      {(cap.sources?.length ? cap.sources : [{ value: 'auto', label: '自动选择' }]).map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  {section === 'funds' ? (
                    <>
                      <label className="workbench-field">
                        <span>代码</span>
                        <input name="code" className="rwb-input" pattern="[0-9]{6}" defaultValue="000001" required />
                      </label>
                      <label className="workbench-field">
                        <span>数据集</span>
                        <select name="dataset" className="rwb-select" defaultValue="nav">
                          <option value="nav">历史净值</option>
                          <option value="profile">基本资料</option>
                          <option value="distributions">分红</option>
                          <option value="holdings">披露持仓</option>
                        </select>
                      </label>
                    </>
                  ) : (
                    <label className="workbench-field">
                      <span>代码</span>
                      <input
                        name={cap.id === 'market_bars' ? 'asset' : 'index'}
                        className="rwb-input"
                        defaultValue={symbol || '000300.SH'}
                        placeholder="000300.SH"
                        required
                      />
                    </label>
                  )}
                  {cap.id === 'market_bars' || section === 'funds' ? (
                    <>
                      {cap.id === 'market_bars' ? (
                        <>
                          <input type="hidden" name="asset_type" value="index" />
                          <input type="hidden" name="frequency" value="daily" />
                          <input type="hidden" name="adjustment" value="none" />
                        </>
                      ) : null}
                      <label className="workbench-field">
                        <span>起日</span>
                        <input name="start_date" type="date" className="rwb-input" />
                      </label>
                      <label className="workbench-field">
                        <span>止日</span>
                        <input name="end_date" type="date" className="rwb-input" />
                      </label>
                    </>
                  ) : (
                    <input type="hidden" name="dataset" value="quotes" />
                  )}
                </div>
                <div className="workbench-form-actions">
                  <Button type="submit" variant="primary" size="sm" disabled={cap.callable === false}>
                    {cap.callable === false ? '暂无可用源' : '查询快照'}
                  </Button>
                </div>
              </form>
            ))}
          </div>
        ) : (
          <form
            className="workbench-query-form"
            data-workbench-query=""
            data-capability={section === 'funds' ? 'fund_data' : 'index_data'}
          >
            <input
              type="hidden"
              name={section === 'funds' ? 'code' : 'index'}
              value={wbQuery || (section === 'funds' ? '000001' : '000300.SH')}
            />
            <Button type="submit" variant="primary" size="sm">
              查询快照
            </Button>
          </form>
        )}
      </GlassSurface>

      {workbenchResult ? (
        <GlassCard title="最近查询" actions={workbenchResult.status ? <Badge>{workbenchResult.status}</Badge> : undefined}>
          <div className="asset-block-metrics">
            {workbenchResult.provider ? (
              <div className="asset-block-metric">
                <span className="rwb-muted">来源</span>
                <strong>{workbenchResult.provider}</strong>
              </div>
            ) : null}
            {workbenchResult.resultStatus ? (
              <div className="asset-block-metric">
                <span className="rwb-muted">结果</span>
                <strong>{workbenchResult.resultStatus}</strong>
              </div>
            ) : null}
            {workbenchResult.rowCount != null ? (
              <div className="asset-block-metric">
                <span className="rwb-muted">行数</span>
                <strong>{String(workbenchResult.rowCount)}</strong>
              </div>
            ) : null}
            {workbenchResult.asOf ? (
              <div className="asset-block-metric">
                <span className="rwb-muted">截止时间</span>
                <strong>{workbenchResult.asOf}</strong>
              </div>
            ) : null}
          </div>
        </GlassCard>
      ) : null}

      {workbenchSummaryCards.length > 0 ? (
        <div className="market-metrics-grid">
          {workbenchSummaryCards.map((card) => (
            <GlassSurface key={card.label} className="rwb-card market-metric-card">
              <span className="rwb-muted">{card.label}</span>
              <strong>{card.value}</strong>
              {card.change ? <span className="rwb-muted">{card.change}</span> : null}
            </GlassSurface>
          ))}
        </div>
      ) : null}

      {error ? (
        <StateView variant="error" title="资产列表加载失败">
          <p>{error}</p>
        </StateView>
      ) : loading ? (
        <StateView variant="loading" layout="table" title="正在加载资产研究工作台">
          <p>正在同步行情与研究清单。</p>
        </StateView>
      ) : workbenchColumns.length > 0 && workbenchRows.length > 0 ? (
        <GlassCard title={title}>
          <AssetTable
            columns={workbenchColumns}
            rows={workbenchRows}
            ariaLabel={title || '资产研究工作台表格'}
          />
        </GlassCard>
      ) : (
        <StateView
          variant="empty"
          title="暂无匹配资产"
          action={
            wbQuery.trim() ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                data-workbench-search-clear=""
                onClick={() => {
                  setWbQuery('');
                  onWorkbenchSearch?.('');
                  wbSearchInputRef.current?.focus?.({ preventScroll: true });
                }}
              >
                清空筛选
              </Button>
            ) : undefined
          }
        >
          <p>请调整搜索关键字或使用右下角 Harness Agent 发起检索。</p>
        </StateView>
      )}
    </section>
  );
}
