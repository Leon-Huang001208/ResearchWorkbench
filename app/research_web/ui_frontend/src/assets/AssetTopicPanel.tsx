import React from 'react';
import { Badge, GlassCard, StateView } from '../components';
import type { AssetTopicBlock, AssetWorkspaceProps } from '../workspace-types';
import { AssetTable } from './AssetTable';
import { CapitalFlowChart } from './CapitalFlowChart';
import { sanitizeHref } from './asset-workspace-helpers';

export function AssetTopicPanel({
  activeTopic,
  topicTabs,
  topicBlocks = [],
  topicLoading = false,
  topicError = null,
  themeVersion,
  onSelectTopic,
}: {
  activeTopic: string;
  topicTabs: AssetWorkspaceProps['topicTabs'];
  topicBlocks?: AssetTopicBlock[];
  topicLoading?: boolean;
  topicError?: string | null;
  themeVersion: number;
  onSelectTopic?: AssetWorkspaceProps['onSelectTopic'];
}) {
  return (
    <>
      <nav className="asset-topic-tabs" role="tablist" aria-label="标的专题视角">
        {topicTabs.map((tab) => {
          const isActive = tab.active || tab.id === activeTopic;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              className={`asset-topic-tab${isActive ? ' is-active' : ''}`}
              data-asset-tab={tab.id}
              aria-selected={isActive}
              onClick={() => {
                if (onSelectTopic) {
                  onSelectTopic(tab.id);
                } else if (tab.href && globalThis.location) {
                  globalThis.location.hash = tab.href;
                }
              }}
            >
              <span>{tab.label}</span>
              {tab.badge ? <Badge>{tab.badge}</Badge> : null}
            </button>
          );
        })}
      </nav>

      <div className="asset-topic-slot" data-asset-topic-slot="">
        {activeTopic === 'news' ? <div className="asset-news-slot" data-asset-news-slot="" /> : null}
        {activeTopic === 'capital' && !topicBlocks.some((b) => b.chart) ? (
          <div className="asset-capital-canvas-wrap">
            <canvas data-capital-flow-canvas="" />
          </div>
        ) : null}
        {topicError ? (
          <StateView variant="error" title="专题数据加载异常">
            <p>{topicError}</p>
          </StateView>
        ) : topicLoading ? (
          <StateView variant="loading" layout="cards" title="正在加载专题视图">
            <p>正在同步财务、资金或公告数据。</p>
          </StateView>
        ) : topicBlocks.length > 0 ? (
          <div className="asset-topic-blocks">
            {topicBlocks.map((block) => {
              const isWide = Boolean(
                topicBlocks.length === 1 ||
                  block.chart ||
                  ((block.columns?.length || 0) >= 5 && block.rows?.length),
              );
              return (
                <GlassCard
                  key={block.id}
                  title={block.title}
                  className={`asset-topic-block${isWide ? ' is-wide' : ''}`}
                  data-topic-block={block.id}
                >
                  {block.metrics?.length ? (
                    <div className="asset-block-metrics">
                      {block.metrics.map((m) => (
                        <div key={m.label} className="asset-block-metric">
                          <span className="asset-kpi-label">{m.label}</span>
                          <strong
                            className={`asset-mono-val${m.tone && m.tone !== 'default' ? ` tone-${m.tone}` : ''}`}
                          >
                            {m.value}
                          </strong>
                        </div>
                      ))}
                    </div>
                  ) : null}
                  {block.chart ? <CapitalFlowChart block={block} themeVersion={themeVersion} /> : null}
                  {block.columns?.length && block.rows?.length ? (
                    <AssetTable
                      columns={block.columns}
                      rows={block.rows}
                      ariaLabel={block.title || '资产专题数据表格'}
                    />
                  ) : null}
                  {block.items?.length ? (
                    <div className="asset-topic-list">
                      {block.items.map((item, idx) => {
                        const safeItemHref = sanitizeHref(item.href);
                        return (
                          <div key={item.id || `${block.id}-item-${idx}`} className="asset-topic-item">
                            <div className="asset-topic-item-head">
                              {safeItemHref ? (
                                <a
                                  href={safeItemHref}
                                  target={/^https?:/i.test(safeItemHref) ? '_blank' : undefined}
                                  rel={/^https?:/i.test(safeItemHref) ? 'noopener noreferrer' : undefined}
                                >
                                  {item.title}
                                </a>
                              ) : (
                                <strong>{item.title}</strong>
                              )}
                              {item.meta ? <span className="asset-item-meta">{item.meta}</span> : null}
                            </div>
                            {item.summary ? <p className="asset-item-summary">{item.summary}</p> : null}
                          </div>
                        );
                      })}
                    </div>
                  ) : null}
                  {!block.metrics?.length &&
                  !block.chart &&
                  !(block.columns?.length && block.rows?.length) &&
                  !block.items?.length ? (
                    <div className="asset-empty-inline">{block.emptyText || '暂无数据'}</div>
                  ) : null}
                </GlassCard>
              );
            })}
          </div>
        ) : (
          <StateView variant="empty" title="暂无专题内容">
            <p>切换其他专题标签或刷新当前标的。</p>
          </StateView>
        )}
      </div>
    </>
  );
}
