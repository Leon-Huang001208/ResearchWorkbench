import { useMemo, useState } from 'react';
import { Badge, Button, SegmentedControl, StateView } from '../../components';
import { ShellIcon } from '../../icons';
import { MultiSourceComparePanel } from '../MultiSourceComparePanel';
import { AVAILABILITY_LABELS } from '../model';
import type {
  AvailabilityStatus,
  CatalogPerspective,
  CatalogResponseData,
  DataHubModuleId,
  LocalStoreStatusData,
  ResearchObjectEntry,
  SourceCatalogEntry,
} from '../types';

export interface CatalogModuleProps {
  catalog: CatalogResponseData | null;
  localStore: LocalStoreStatusData | null;
  researchObjects: ResearchObjectEntry[];
  sourceEntries: SourceCatalogEntry[];
  onRunSampleProbe?: (sourceIds: string[]) => Promise<Record<string, { summary: string; retrievedAt?: string | null }>>;
  onJumpModule: (moduleId: DataHubModuleId) => void;
}

const PERSPECTIVE_OPTIONS = [
  { value: 'research_object', label: '研究对象视角' },
  { value: 'source', label: '数据来源视角' },
] as const;

const AVAILABILITY_FILTERS: ReadonlyArray<{ id: 'all' | AvailabilityStatus; label: string }> = [
  { id: 'all', label: '全部状态' },
  { id: 'available', label: '可直接调用' },
  { id: 'credential_required', label: '需凭据授权' },
  { id: 'qa_only', label: '仅问答可用' },
  { id: 'planned', label: '规划中' },
];

export function CatalogModule({
  catalog,
  localStore,
  researchObjects,
  sourceEntries,
  onRunSampleProbe,
  onJumpModule,
}: CatalogModuleProps) {
  // Default tab MUST be Research Object View per R8 requirement
  const [perspective, setPerspective] = useState<CatalogPerspective>('research_object');
  const [query, setQuery] = useState('');
  const [availabilityFilter, setAvailabilityFilter] = useState<'all' | AvailabilityStatus>('all');
  const [compareSourceIds, setCompareSourceIds] = useState<string[] | undefined>(undefined);
  const [compareOpen, setCompareOpen] = useState(true);

  const q = query.trim().toLowerCase();

  const filteredResearchObjects = useMemo(() => {
    return researchObjects
      .map((group) => ({
        ...group,
        items: group.items.filter((item) => {
          if (availabilityFilter !== 'all' && item.availability !== availabilityFilter) return false;
          if (!q) return true;
          const hay = [
            group.label,
            item.name,
            item.id,
            item.toolId,
            item.description,
            ...item.providers.map((p) => `${p.name} ${p.id}`),
            ...item.markets,
            ...item.fields,
          ]
            .filter(Boolean)
            .join(' ')
            .toLowerCase();
          return hay.includes(q);
        }),
      }))
      .filter((group) => group.items.length > 0 || !q);
  }, [researchObjects, availabilityFilter, q]);

  const filteredSources = useMemo(() => {
    return sourceEntries.filter((src) => {
      if (!q) return true;
      const hay = [
        src.name,
        src.id,
        src.family,
        ...src.markets,
        ...src.supportedDomains,
        ...src.capabilities.map((c) => `${c.name} ${c.id} ${c.datasets.join(' ')}`),
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [sourceEntries, q]);

  const jumpToSourceInCatalog = (sourceId: string) => {
    setPerspective('source');
    setQuery(sourceId);
  };

  const openCompareForProviders = (providerIds: string[]) => {
    if (providerIds.length >= 2) {
      setCompareSourceIds(providerIds.slice(0, 4));
      setCompareOpen(true);
    }
  };

  return (
    <div className="rwb-dhc-section" data-datahub-module="catalog" data-catalog-perspective={perspective}>
      <div className="rwb-dhc-toolbar">
        <SegmentedControl
          label="数据目录视角切换"
          hideLegend
          size="sm"
          options={PERSPECTIVE_OPTIONS}
          value={perspective}
          onChange={(val) => setPerspective(val as CatalogPerspective)}
        />
        <div className="rwb-dhc-search">
          <ShellIcon name="search" className="ui-icon" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索研究对象、工具名、字段或供应商…"
            aria-label="搜索数据目录"
          />
          {q ? (
            <Button
              variant="ghost"
              size="sm"
              aria-label="清空目录搜索"
              onClick={() => setQuery('')}
            >
              ×
            </Button>
          ) : null}
        </div>
        <Button
          variant="secondary"
          size="sm"
          pressed={compareOpen}
          data-catalog-toggle-compare=""
          onClick={() => setCompareOpen((prev) => !prev)}
        >
          {compareOpen ? '收起多源对比' : '展开多源对比'}
        </Button>
      </div>

      {perspective === 'research_object' ? (
        <div className="rwb-dhc-section" data-catalog-view="research_object">
          <div className="rwb-dhc-triage-chips" role="group" aria-label="四态可用性筛选">
            {AVAILABILITY_FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                className={`rwb-dhc-chip${availabilityFilter === f.id ? ' is-active' : ''}`}
                aria-pressed={availabilityFilter === f.id}
                data-availability-filter={f.id}
                onClick={() => setAvailabilityFilter(f.id)}
              >
                {f.label}
              </button>
            ))}
          </div>

          {filteredResearchObjects.every((g) => g.items.length === 0) ? (
            <StateView
              variant="empty"
              title="未找到匹配的研究对象数据项"
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setQuery('');
                    setAvailabilityFilter('all');
                  }}
                >
                  重置筛选
                </Button>
              }
            >
              调整关键词或四态筛选条件后重试。
            </StateView>
          ) : (
            filteredResearchObjects.map((group) => (
              <section
                key={group.categoryId}
                className="rwb-dhc-section"
                data-research-object-group={group.categoryId}
              >
                <div className="rwb-dhc-section-head">
                  <h3 className="rwb-dhc-section-title">
                    <span>{group.label}</span>
                    <span className="rwb-dhc-section-meta rwb-dhc-num">{group.items.length}</span>
                  </h3>
                  <span className="rwb-dhc-section-meta">{group.description}</span>
                </div>

                {group.items.length === 0 ? (
                  <p className="rwb-dhc-subtitle">当前筛选下该研究对象无登记项。</p>
                ) : (
                  <div className="rwb-dhc-list">
                    {group.items.map((item) => {
                      const avail = AVAILABILITY_LABELS[item.availability];
                      return (
                        <div key={item.id} className="rwb-dhc-list-row" data-catalog-capability={item.id}>
                          <div className="rwb-dhc-list-copy">
                            <div className="rwb-dhc-list-head">
                              <span className="rwb-dhc-list-title">{item.name}</span>
                              <Badge tone={avail.tone} size="sm" data-availability-state={item.availability}>
                                {avail.label}
                              </Badge>
                              {item.toolId ? <code className="rwb-dhc-mono">{item.toolId}</code> : null}
                            </div>
                            <span className="rwb-dhc-list-desc">{item.description}</span>
                            <div className="rwb-dhc-list-head">
                              <span className="rwb-dhc-subtitle">覆盖：{item.coverage}</span>
                              <span className="rwb-dhc-subtitle">新鲜度：{item.freshness}</span>
                            </div>
                            <div className="rwb-dhc-toolbar-group">
                              {item.providers.length > 0 ? (
                                item.providers.map((p) => (
                                  <button
                                    key={p.id}
                                    type="button"
                                    className="rwb-dhc-chip"
                                    data-jump-source-view={p.id}
                                    onClick={() => jumpToSourceInCatalog(p.id)}
                                  >
                                    <span>{p.name}</span>
                                    <span className="rwb-dhc-chip-count">
                                      P{p.priority} · {p.callable ? '可调' : '未就绪'}
                                    </span>
                                  </button>
                                ))
                              ) : (
                                <span className="rwb-dhc-subtitle">暂无已绑定供应商</span>
                              )}
                            </div>
                          </div>
                          {item.providers.length >= 2 ? (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => openCompareForProviders(item.providers.map((p) => p.id))}
                            >
                              对比来源
                            </Button>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>
            ))
          )}
        </div>
      ) : (
        <div className="rwb-dhc-section" data-catalog-view="source">
          {filteredSources.length === 0 ? (
            <StateView
              variant="empty"
              title="未找到匹配的数据来源"
              action={
                <Button variant="secondary" size="sm" onClick={() => setQuery('')}>
                  清空搜索
                </Button>
              }
            >
              可切换回研究对象视角或清空搜索词。
            </StateView>
          ) : (
            <div className="rwb-dhc-list">
              {filteredSources.map((src) => (
                <div key={src.id} className="rwb-dhc-list-row" data-source-catalog-card={src.id}>
                  <div className="rwb-dhc-list-copy">
                    <div className="rwb-dhc-list-head">
                      <span className="rwb-dhc-list-title">{src.name}</span>
                      <code className="rwb-dhc-mono">{src.id}</code>
                      <Badge tone={src.callable ? 'success' : 'warning'} size="sm">
                        {src.callable ? '可调用' : '待配置/受限'}
                      </Badge>
                    </div>
                    <span className="rwb-dhc-list-desc">
                      支持域：{src.supportedDomains.join('、') || '--'} · 市场：{src.markets.join('、') || '--'}
                    </span>
                    <span className="rwb-dhc-subtitle">{src.storageLicenseNote}</span>
                    {src.capabilities.length > 0 ? (
                      <div className="rwb-dhc-toolbar-group">
                        {src.capabilities.map((cap) => (
                          <Badge key={`${src.id}-${cap.id}`} tone="neutral" size="sm">
                            {cap.name} (P{cap.priority})
                          </Badge>
                        ))}
                      </div>
                    ) : null}
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setPerspective('research_object')}
                  >
                    按对象看
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {compareOpen ? (
        <MultiSourceComparePanel
          catalog={catalog}
          localStore={localStore}
          initialSourceIds={compareSourceIds}
          onRunSampleProbe={onRunSampleProbe}
          onJumpRouting={onJumpModule}
        />
      ) : null}
    </div>
  );
}
