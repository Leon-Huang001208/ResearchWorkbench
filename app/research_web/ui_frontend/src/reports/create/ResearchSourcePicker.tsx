import { useMemo } from 'react';
import {
  Badge,
  Button,
  Field,
  SegmentedControl,
  StateView,
  StatusBanner,
} from '../../components';
import type { ResearchSourceItem } from '../../report-editor-api';

export const RESEARCH_SOURCE_FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'fingpt', label: 'FinGPT' },
  { value: 'logic', label: '逻辑' },
  { value: 'market', label: '市场' },
  { value: 'intel', label: '情报' },
  { value: 'strategy', label: '策略' },
  { value: 'dossier', label: '档案' },
  { value: 'strategy_run', label: '回测' },
  { value: 'framework', label: '框架' },
  { value: 'observation', label: '观察' },
] as const;

const SOURCE_MODULE_LABELS: Record<string, string> = {
  fingpt: 'FinGPT',
  logic: 'Logic OS',
  market: '市场',
  intel: '情报',
  strategy: '策略',
  asset_workspace: '资产',
  dossiers: '档案',
  strategy_validation: '回测',
  frameworks: '框架',
};

export interface ResearchSourcePickerProps {
  items: ResearchSourceItem[];
  counts?: Record<string, number>;
  loading: boolean;
  error: string;
  kindFilter: string;
  query: string;
  selectedKeys: string[];
  maxSelected?: number;
  title: string;
  period: string;
  prompt: string;
  onKindFilterChange: (kind: string) => void;
  onQueryChange: (query: string) => void;
  onToggleSource: (item: ResearchSourceItem) => void;
  onClearSelected?: () => void;
  onTitleChange: (value: string) => void;
  onPeriodChange: (value: string) => void;
  onPromptChange: (value: string) => void;
}

function resolveSourceEvidenceTag(
  item: ResearchSourceItem,
): { label: string; tone: 'success' | 'warning' } | null {
  const rawKind =
    (typeof item.meta?.source_kind === 'string' && item.meta.source_kind) ||
    item.source_kind ||
    '';
  if (rawKind === 'knowledge_original') {
    return { label: '知识原件', tone: 'success' };
  }
  if (rawKind === 'capture_snapshot' || rawKind === 'datahub_capture') {
    return { label: '抓取快照', tone: 'warning' };
  }
  return null;
}

export function ResearchSourcePicker({
  items,
  counts,
  loading,
  error,
  kindFilter,
  query,
  selectedKeys,
  maxSelected = 20,
  title,
  period,
  prompt,
  onKindFilterChange,
  onQueryChange,
  onToggleSource,
  onClearSelected,
  onTitleChange,
  onPeriodChange,
  onPromptChange,
}: ResearchSourcePickerProps) {
  const filterOptions = useMemo(() => {
    const totalCount = items.length;
    return RESEARCH_SOURCE_FILTERS.filter((opt) => {
      if (opt.value !== 'observation') return true;
      return Boolean(
        kindFilter === 'observation' ||
          (counts && (counts.observation || 0) > 0) ||
          items.some((item) => item.kind === 'observation'),
      );
    }).map((opt) => {
      const n = opt.value === 'all' ? totalCount : counts?.[opt.value] ?? 0;
      return {
        value: opt.value,
        label: n > 0 ? `${opt.label} (${n})` : opt.label,
      };
    });
  }, [items, counts, kindFilter]);

  const visibleItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((item) => {
      if (kindFilter !== 'all' && item.kind !== kindFilter) return false;
      if (!q) return true;
      const hint =
        typeof item.citation_hint === 'string' ? item.citation_hint : '';
      const moduleName = item.source_module || '';
      return `${item.title} ${item.kind_label} ${item.summary} ${moduleName} ${hint}`
        .toLowerCase()
        .includes(q);
    });
  }, [items, kindFilter, query]);

  return (
    <div className="rwb-stack-sm" data-research-source-picker="">
      <div className="rwb-rd-bar">
        <SegmentedControl
          label="成果类型"
          hideLegend
          size="sm"
          value={kindFilter}
          options={filterOptions}
          onChange={onKindFilterChange}
        />
        <input
          type="search"
          className="rwb-rd-search-input"
          aria-label="搜索研究成果"
          placeholder="搜索 FinGPT、逻辑、市场、情报、策略、档案…"
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
        />
      </div>

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      {loading && !items.length ? (
        <StateView variant="loading" layout="feed" title="正在汇总全站研究成果" />
      ) : !visibleItems.length ? (
        <StateView
          variant="empty"
          title={
            query || kindFilter !== 'all'
              ? '没有匹配的研究成果'
              : '暂无可引用的研究成果'
          }
          action={
            query || kindFilter !== 'all' ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  onKindFilterChange('all');
                  onQueryChange('');
                }}
              >
                重置筛选
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div
          className="rwb-report-source-list"
          role="listbox"
          aria-label="研究成果清单"
          aria-multiselectable="true"
        >
          {visibleItems.map((item) => {
            const key = `${item.kind}:${item.id}`;
            const checked = selectedKeys.includes(key);
            const atLimit = !checked && selectedKeys.length >= maxSelected;
            const moduleLabel = item.source_module
              ? SOURCE_MODULE_LABELS[item.source_module] || item.source_module
              : '';
            const evidenceTag = resolveSourceEvidenceTag(item);
            const citationHint =
              typeof item.citation_hint === 'string' ? item.citation_hint.trim() : '';

            return (
              <label
                key={key}
                className={`rwb-report-source-item${checked ? ' is-selected' : ''}`}
                data-source-kind={item.kind}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={atLimit}
                  onChange={() => onToggleSource(item)}
                />
                <span className="rwb-report-source-copy">
                  <strong>
                    <span className="rwb-ellipsis" data-tooltip={item.title}>
                      {item.title}
                    </span>
                    <Badge size="sm" tone="neutral">
                      {item.kind_label}
                    </Badge>
                    {moduleLabel && moduleLabel !== item.kind_label ? (
                      <Badge size="sm" tone="neutral">
                        {moduleLabel}
                      </Badge>
                    ) : null}
                    {evidenceTag ? (
                      <Badge size="sm" tone={evidenceTag.tone}>
                        {evidenceTag.label}
                      </Badge>
                    ) : null}
                  </strong>
                  <small data-tooltip={item.summary || citationHint}>
                    {item.summary || citationHint || '无摘要'}
                  </small>
                </span>
              </label>
            );
          })}
        </div>
      )}

      {selectedKeys.length > 0 && onClearSelected ? (
        <div className="rwb-rd-bar">
          <span className="rwb-muted-sm rwb-mono-num">
            已选 {selectedKeys.length} / {maxSelected} 项素材
          </span>
          <Button size="sm" variant="ghost" onClick={onClearSelected}>
            清空已选
          </Button>
        </div>
      ) : null}

      <div className="rwb-report-form-grid">
        <Field label="报告标题">
          {(attrs) => (
            <input
              {...attrs}
              placeholder="留空按首条成果命名"
              maxLength={160}
              value={title}
              onChange={(e) => onTitleChange(e.target.value)}
            />
          )}
        </Field>
        <Field label="报告期" required>
          {(attrs) => (
            <input
              {...attrs}
              value={period}
              maxLength={80}
              onChange={(e) => onPeriodChange(e.target.value)}
            />
          )}
        </Field>
      </div>
      <Field label={`整理要求（已选 ${selectedKeys.length} 项）`}>
        {(attrs) => (
          <textarea
            {...attrs}
            className="rwb-re-well-area"
            rows={2}
            maxLength={4000}
            placeholder="可选"
            value={prompt}
            onChange={(e) => onPromptChange(e.target.value)}
          />
        )}
      </Field>
    </div>
  );
}
