import React from 'react';
import {
  Badge,
  Button,
  GlassCard,
  GlassSurface,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from '../components';
import type { DataCatalogCapabilityCard, DataCatalogSourceCard } from '../workspace-types';
import { DATA_LABELS } from './skills-constants';
import type { SkillsWorkspaceComponentProps } from './types';

export function DataCatalogSection({
  props,
  embedded,
}: {
  props: SkillsWorkspaceComponentProps;
  embedded?: boolean;
}) {
  const dc = props.dataCatalog;
  if (!dc) return null;
  const dataView = props.filters.dataView === 'sources' ? 'sources' : 'capabilities';

  return (
    <section className="rwb-data-catalog" aria-label="DataHub 来源与能力">
      <GlassSurface className="rwb-data-summary" elevation="base">
        <div className="rwb-summary-metric">
          <strong>{dc.summary.capabilities}</strong>
          <span>数据能力</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.sources}</strong>
          <span>数据来源</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.callableSources}</strong>
          <span>当前可调用</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.needsConfiguration}</strong>
          <span>需要配置</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.unavailable}</strong>
          <span>检测不可用</span>
        </div>
      </GlassSurface>

      <div className="rwb-data-toolbar">
        <div className="rwb-subnav" role="tablist" aria-label="数据目录视图">
          <button
            type="button"
            role="tab"
            className="rwb-subnav-tab"
            aria-selected={dataView === 'capabilities'}
            data-data-view="capabilities"
            onClick={() => props.onFilterChange?.({ dataView: 'capabilities' })}
          >
            按数据能力
          </button>
          <button
            type="button"
            role="tab"
            className="rwb-subnav-tab"
            aria-selected={dataView === 'sources'}
            data-data-view="sources"
            onClick={() => props.onFilterChange?.({ dataView: 'sources' })}
          >
            按数据来源
          </button>
        </div>

        <div className="capability-workspace-filters">
          <label className="rwb-filter-field">
            <span>数据类型</span>
            <Select
              data-data-category=""
              aria-label="数据类型"
              value={props.filters.category}
              onChange={(e) => props.onFilterChange?.({ category: e.target.value })}
            >
              <option value="">全部类型</option>
              {dc.categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>鉴权</span>
            <Select
              data-data-auth=""
              aria-label="鉴权方式"
              value={props.filters.dataAuth || ''}
              onChange={(e) => props.onFilterChange?.({ dataAuth: e.target.value })}
            >
              <option value="">全部</option>
              <option value="none">无需鉴权</option>
              <option value="api_key">API Key</option>
              <option value="account">账号授权</option>
              <option value="terminal">本机终端</option>
              <option value="local">本地数据</option>
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>市场</span>
            <Select
              data-data-market=""
              aria-label="市场范围"
              value={props.filters.dataMarket || ''}
              onChange={(e) => props.onFilterChange?.({ dataMarket: e.target.value })}
            >
              <option value="">全部市场</option>
              {dc.markets.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>状态</span>
            <Select
              data-data-status=""
              aria-label="接入状态"
              value={props.filters.dataStatus || ''}
              onChange={(e) => props.onFilterChange?.({ dataStatus: e.target.value })}
            >
              <option value="">全部状态</option>
              <option value="ready">可调用 / 已接入</option>
              <option value="disabled">未接入</option>
              <option value="blocked_config">待配置</option>
              <option value="healthy">健康</option>
              <option value="unavailable">不可用</option>
            </Select>
          </label>
        </div>
      </div>

      {!embedded ? (
        <StatusBanner tone="warning">
          目录读取不会联网或启动专业终端。“有代码”不等于“已适配”，只有“当前可调用”的来源才能被 DSH 选中。
        </StatusBanner>
      ) : null}

      {props.probe ? (
        <StatusBanner
          tone={
            props.probe.health === 'healthy'
              ? 'success'
              : props.probe.health === 'checking'
                ? 'warning'
                : 'danger'
          }
        >
          {props.probe.sourceId}：{props.probe.healthLabel}
          {props.probe.durationMs != null ? ` · ${props.probe.durationMs}ms` : ''}
          {props.probe.failureCode ? ` · ${props.probe.failureCode}` : ''}
        </StatusBanner>
      ) : null}

      {dataView === 'sources' ? (
        dc.sources.length ? (
          <div className="rwb-skills-grid">
            {dc.sources.map((src: DataCatalogSourceCard) => {
              const feeWarning = src.fee === 'possibly_metered' || src.fee === 'account';
              const tone: Tone = src.callable
                ? 'success'
                : src.health === 'unavailable'
                  ? 'danger'
                  : 'neutral';
              return (
                <GlassCard
                  key={src.id}
                  compact
                  title={src.name}
                  subtitle={`${DATA_LABELS[src.family] || src.family} · ${src.sourceType}`}
                  footer={
                    <div className="rwb-cap-card-footer">
                      <Badge tone={tone} size="sm">
                        {`${DATA_LABELS[src.integrationState] || src.integrationState} · ${
                          DATA_LABELS[src.health] || src.health
                        }`}
                      </Badge>
                      <div className="rwb-action-row">
                        <Button
                          size="sm"
                          data-data-source-detail={src.id}
                          onClick={() => props.onManageEntry?.(src.id)}
                        >
                          查看详情
                        </Button>
                        <Button
                          size="sm"
                          disabled={props.busy || src.health === 'checking'}
                          data-probe-source={src.id}
                          onClick={() => props.onProbeSource?.(src.id)}
                        >
                          {src.health === 'checking'
                            ? '检测中…'
                            : feeWarning
                              ? '检测连接 · 可能计费'
                              : '检测连接'}
                        </Button>
                      </div>
                    </div>
                  }
                >
                  <p className="rwb-cap-desc">{src.description}</p>
                  <div className="rwb-truth-strip" aria-label="来源就绪状态">
                    <Badge tone={src.codeExists ? 'success' : 'neutral'} size="sm">
                      {src.codeExists ? '● 有代码' : '○ 有代码'}
                    </Badge>
                    <Badge tone={src.integrationCompleted ? 'success' : 'neutral'} size="sm">
                      {src.integrationCompleted ? '● 已适配' : '○ 已适配'}
                    </Badge>
                    <Badge tone={src.configured ? 'success' : 'neutral'} size="sm">
                      {src.configured ? '● 已配置' : '○ 已配置'}
                    </Badge>
                    <Badge tone={src.allowed ? 'success' : 'neutral'} size="sm">
                      {src.allowed ? '● 允许' : '○ 允许'}
                    </Badge>
                  </div>
                  <div className="capability-card-meta">
                    <Badge size="sm">{DATA_LABELS[src.authType] || src.authType}</Badge>
                    <Badge size="sm">{src.markets.join('、') || '覆盖未声明'}</Badge>
                  </div>
                </GlassCard>
              );
            })}
          </div>
        ) : (
          <StateView title="没有匹配的数据来源">
            <p>调整视图或筛选；目录不会把未接入来源伪装成可用。</p>
          </StateView>
        )
      ) : dc.capabilities.length ? (
        <div className="rwb-skills-grid">
          {dc.capabilities.map((capItem: DataCatalogCapabilityCard) => {
            const ready = capItem.callableSourceCount > 0;
            return (
              <GlassCard
                key={capItem.id}
                compact
                title={capItem.name}
                subtitle={capItem.category}
                footer={
                  <div className="rwb-cap-card-footer">
                    <Badge tone={ready ? 'success' : 'danger'} size="sm">
                      {ready ? '可通过 DataHub 调用' : '暂无已适配来源'}
                    </Badge>
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        data-data-capability-detail={capItem.id}
                        data-cap-preview-trigger={`data:${capItem.id}`}
                        onClick={() =>
                          props.onPreviewEntry?.({
                            id: capItem.id,
                            kind: 'data',
                            name: capItem.name,
                            description: capItem.description,
                            category: capItem.category,
                            source: `${capItem.sourceCount} 个候选来源`,
                            sourceKey: 'builtin',
                            status: ready ? 'callable' : 'unavailable',
                            statusLabel: ready ? '当前可调用' : '暂无可调用来源',
                            available: ready,
                            toolId: capItem.toolId,
                          })
                        }
                      >
                        查看来源矩阵
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        disabled={props.busy || !ready}
                        data-use-data-tool={capItem.toolId}
                        onClick={(e) => {
                          e.stopPropagation();
                          props.onUseEntry?.({
                            id: capItem.id,
                            kind: 'data',
                            name: capItem.name,
                            description: capItem.description,
                            category: capItem.category,
                            source: `${capItem.sourceCount} 个候选来源`,
                            sourceKey: 'builtin',
                            status: ready ? 'callable' : 'unavailable',
                            statusLabel: ready ? '当前可调用' : '暂无可调用来源',
                            available: ready,
                            toolId: capItem.toolId,
                          });
                        }}
                      >
                        带入 Harness Agent
                      </Button>
                    </div>
                  </div>
                }
              >
                <p className="rwb-cap-desc">{capItem.description}</p>
                <div className="capability-card-meta">
                  <Badge size="sm">{capItem.sourceCount} 个候选来源</Badge>
                  <Badge size="sm">{capItem.callableSourceCount} 个可调用</Badge>
                </div>
              </GlassCard>
            );
          })}
        </div>
      ) : (
        <StateView title="没有匹配的数据能力">
          <p>调整视图或筛选；目录不会把未接入来源伪装成可用。</p>
        </StateView>
      )}
    </section>
  );
}
