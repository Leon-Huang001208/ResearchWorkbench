import {
  Badge,
  Button,
  GlassCard,
  GlassModal,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
} from '../../components';
import { sanitizeHref } from '../../workspace-utils';
import type { IntelWorkspaceProps } from '../../workspace-types';

type SearchProps = NonNullable<IntelWorkspaceProps['search']>;

export interface ResearchSnapshotModalProps {
  open: boolean;
  search: SearchProps;
  loading?: boolean;
  busy?: boolean;
  canHandoff: boolean;
  selectedSource: string;
  queryText: string;
  limitValue: string;
  onClose: () => void;
  onRefresh?: () => void;
  onHandoff: () => void;
  onSourceChange: (next: string) => void;
  onQueryChange: (next: string) => void;
  onLimitChange: (next: string) => void;
  onSubmit: () => void;
}

export function ResearchSnapshotModal({
  open,
  search,
  loading,
  busy,
  canHandoff,
  selectedSource,
  queryText,
  limitValue,
  onClose,
  onRefresh,
  onHandoff,
  onSourceChange,
  onQueryChange,
  onLimitChange,
  onSubmit,
}: ResearchSnapshotModalProps) {
  return (
    <GlassModal
      open={open}
      drawer
      size="lg"
      title="高级 DataHub 快照检索"
      returnFocusSelector="[data-res-snapshot-toggle]"
      onClose={onClose}
    >
      <div className="rwb-res-advanced-panel">
        <div className="rwb-res-advanced-head">
          <p className="muted small">
            按需发起显式查询并冻结来源与截止时点快照，可一键带入 Harness Agent。
          </p>
          <RefreshButton
            size="sm"
            loading={Boolean(loading)}
            label="刷新目录"
            loadingLabel="刷新中…"
            onClick={() => onRefresh?.()}
          />
        </div>

        <nav className="workbench-tabs" aria-label="主题检索类型">
          {search.tabs.map((tab) => {
            const safeHref = sanitizeHref(tab.href) || '#';
            return (
              <a
                key={tab.id}
                href={safeHref}
                className={tab.active ? 'active' : undefined}
                aria-current={tab.active ? 'page' : undefined}
                data-workbench-kind={tab.id}
              >
                {tab.label}
              </a>
            );
          })}
        </nav>

        <GlassCard title={search.description} className="desk-hero" compact>
          <p className="muted">
            {search.capability
              ? `${search.capability.description || '按需查询并保存真实数据快照'} · ${search.capability.sourceCount ?? 0} 个登记来源，${search.capability.callableSourceCount ?? 0} 个当前可调用。`
              : '能力目录尚未提供此查询，刷新后重试；已有查询快照仍保留。'}
          </p>
          <div className="button-row">
            <Button variant="secondary" size="sm" disabled={!canHandoff} onClick={onHandoff}>
              带入 Harness Agent
            </Button>
          </div>
        </GlassCard>

        <form
          className="workbench-query-form"
          data-workbench-query=""
          onSubmit={(e) => {
            e.preventDefault();
            onSubmit();
          }}
        >
          <div className="workbench-form-grid">
            <label>
              数据来源
              <Select
                name="source"
                value={selectedSource}
                onChange={(e) => onSourceChange(e.currentTarget.value)}
              >
                {search.sourceOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
            </label>
            <label htmlFor="workbench-snapshot-query">
              {search.kind === 'market'
                ? '资讯关键词'
                : search.kind === 'industry'
                  ? '行业、主题或公司'
                  : '证券或关键词'}
              <input
                id="workbench-snapshot-query"
                name="query"
                maxLength={120}
                required={search.kind !== 'market'}
                placeholder={
                  search.kind === 'market'
                    ? '留空读取最新公开电报'
                    : search.kind === 'industry'
                      ? '例如 光模块产业链'
                      : '输入证券或关键词'
                }
                value={queryText}
                onChange={(e) => onQueryChange(e.currentTarget.value)}
              />
            </label>
            {search.kind !== 'documents' ? (
              <label>
                条数
                <input
                  name="limit"
                  type="number"
                  min={1}
                  max={100}
                  value={limitValue}
                  onChange={(e) => onLimitChange(e.currentTarget.value)}
                />
              </label>
            ) : null}
          </div>
          {search.sourceFallbackNotice ? (
            <StatusBanner tone="warning">
              此前选择的来源当前不可调用，已回到自动选择；请核对来源后再提交。
            </StatusBanner>
          ) : null}
          <div className="button-row">
            <Button
              type="submit"
              variant="primary"
              size="sm"
              pending={Boolean(busy)}
              data-workbench-run=""
              disabled={!search.callable || Boolean(busy)}
            >
              {search.callable ? '查询并生成快照' : '当前无可用来源'}
            </Button>
            <span className="muted small">仅在提交后联网取数。</span>
          </div>
        </form>

        <section className="desk-result">
          {search.latestQuery ? (
            <>
              <div className="section-heading">
                <h2>最近查询</h2>
                <Badge
                  tone={
                    search.latestQuery.status === 'completed'
                      ? 'success'
                      : search.latestQuery.status === 'failed'
                        ? 'danger'
                        : 'neutral'
                  }
                >
                  {search.latestQuery.status}
                </Badge>
              </div>
              <dl className="desk-metrics">
                <div>
                  <dt>来源</dt>
                  <dd>{search.latestQuery.provider || '—'}</dd>
                </div>
                <div>
                  <dt>结果</dt>
                  <dd>{search.latestQuery.datasetStatus || '—'}</dd>
                </div>
                <div>
                  <dt>行数</dt>
                  <dd className="rwb-res-mono">{String(search.latestQuery.rowCount ?? '—')}</dd>
                </div>
                <div>
                  <dt>截止时间</dt>
                  <dd className="rwb-res-mono">{search.latestQuery.asOf || '—'}</dd>
                </div>
              </dl>
              {search.latestQuery.failureCode ? (
                <StatusBanner tone="danger">
                  查询失败原因：{search.latestQuery.failureCode}
                </StatusBanner>
              ) : null}
              {search.latestQuery.missing?.length ? (
                <StatusBanner tone="warning">
                  字段或样本缺口：{search.latestQuery.missing.join('、')}
                </StatusBanner>
              ) : null}
              {search.latestQuery.limitations?.length ? (
                <StatusBanner tone="info">
                  使用边界与限制：{search.latestQuery.limitations.join('；')}
                </StatusBanner>
              ) : null}
            </>
          ) : (
            <StateView variant="empty" title="尚未查询">
              <p>选择参数生成数据快照后，可一键带入 Harness Agent 继续研究。</p>
            </StateView>
          )}
        </section>
      </div>
    </GlassModal>
  );
}
