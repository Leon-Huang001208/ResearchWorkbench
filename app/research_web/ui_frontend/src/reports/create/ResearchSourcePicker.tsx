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
  hideCoreFields?: boolean;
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
  hideCoreFields,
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
    const populated = RESEARCH_SOURCE_FILTERS.filter((opt) => {
      if (opt.value === 'all' || opt.value === kindFilter) return true;
      const count = counts?.[opt.value] ?? items.filter((i) => i.kind === opt.value).length;
      return count > 0;
    });
    return populated.map((opt) => {
      const n =
        opt.value === 'all'
          ? totalCount
          : counts?.[opt.value] ?? items.filter((i) => i.kind === opt.value).length;
      return {
        value: opt.value,
        label: n > 0 ? `${opt.label} ${n}` : opt.label,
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
      <div className="rwb-rsp-controls">
        <input
          type="search"
          className="rwb-rsp-search"
          aria-label="搜索研究成果"
          placeholder="搜索全站研究成果（FinGPT、逻辑、市场、情报、策略、档案）…"
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
        />
        <SegmentedControl
          label="成果类型"
          hideLegend
          size="sm"
          value={kindFilter}
          options={filterOptions}
          onChange={onKindFilterChange}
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
            const evidenceTag = resolveSourceEvidenceTag(item);
            const citationHint =
              typeof item.citation_hint === 'string' ? item.citation_hint.trim() : '';
            const summaryText = item.summary || citationHint || '无摘要';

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
                  <span className="rwb-report-source-head">
                    <span className="rwb-report-source-title" data-tooltip={item.title}>
                      {item.title}
                    </span>
                    <Badge size="sm" tone="neutral">
                      {item.kind_label}
                    </Badge>
                    {evidenceTag ? (
                      <Badge size="sm" tone={evidenceTag.tone}>
                        {evidenceTag.label}
                      </Badge>
                    ) : null}
                  </span>
                  <small data-tooltip={summaryText}>{summaryText}</small>
                </span>
              </label>
            );
          })}
        </div>
      )}

      {selectedKeys.length > 0 && onClearSelected ? (
        <div className="rwb-rsp-selected-bar">
          <span className="rwb-mono-num">
            已选 {selectedKeys.length} / {maxSelected} 项
          </span>
          <Button size="sm" variant="ghost" onClick={onClearSelected}>
            清空
          </Button>
        </div>
      ) : null}

      {!hideCoreFields ? (
        <>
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
          <Field label="整理要求">
            {(attrs) => (
              <input
                {...attrs}
                maxLength={4000}
                placeholder="可选，如按核心结论、数据拆解与风险提示组织"
                value={prompt}
                onChange={(e) => onPromptChange(e.target.value)}
              />
            )}
          </Field>
        </>
      ) : null}
    </div>
  );
}
