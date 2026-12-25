import { useMemo, useState } from 'react';
import { Badge, Button, StateView } from '../components';
import { buildSourceComparisonSnapshots } from './model';
import type { CatalogResponseData, DataHubModuleId, LocalStoreStatusData } from './types';

export interface MultiSourceComparePanelProps {
  catalog: CatalogResponseData | null;
  localStore: LocalStoreStatusData | null;
  initialSourceIds?: string[];
  onRunSampleProbe?: (sourceIds: string[]) => Promise<Record<string, { summary: string; retrievedAt?: string | null }>>;
  onJumpRouting?: (moduleId: DataHubModuleId) => void;
}

export function MultiSourceComparePanel({
  catalog,
  localStore,
  initialSourceIds,
  onRunSampleProbe,
  onJumpRouting,
}: MultiSourceComparePanelProps) {
  const allSources = useMemo(() => catalog?.sources || [], [catalog]);

  const defaultSelected = useMemo(() => {
    if (initialSourceIds && initialSourceIds.length >= 2) {
      return initialSourceIds.slice(0, 4);
    }
    const callable = allSources.filter((s) => s.readiness?.callable ?? s.callable).map((s) => s.id);
    const pool = callable.length >= 2 ? callable : allSources.map((s) => s.id);
    return pool.slice(0, Math.min(3, pool.length));
  }, [allSources, initialSourceIds]);

  const [selectedIds, setSelectedIds] = useState<string[]>(defaultSelected);
  const [liveSamples, setLiveSamples] = useState<
    Record<string, { summary: string; retrievedAt?: string | null }>
  >({});
  const [probing, setProbing] = useState(false);
  const [probeError, setProbeError] = useState('');

  const effectiveSelected = useMemo(() => {
    const existing = new Set(allSources.map((s) => s.id));
    const valid = selectedIds.filter((id) => existing.has(id));
    if (valid.length >= 2) return valid;
    return defaultSelected;
  }, [allSources, selectedIds, defaultSelected]);

  const snapshots = useMemo(
    () => buildSourceComparisonSnapshots(effectiveSelected, catalog, localStore, liveSamples),
    [effectiveSelected, catalog, localStore, liveSamples],
  );

  const toggleSource = (sourceId: string) => {
    setSelectedIds((prev) => {
      const base = prev.length ? prev : effectiveSelected;
      if (base.includes(sourceId)) {
        if (base.length <= 2) return base;
        return base.filter((id) => id !== sourceId);
      }
      return [...base.slice(0, 3), sourceId];
    });
  };

  const handleSampleProbe = async () => {
    if (!onRunSampleProbe || probing || effectiveSelected.length < 2) return;
    setProbing(true);
    setProbeError('');
    try {
      const result = await onRunSampleProbe(effectiveSelected);
      setLiveSamples((prev) => ({ ...prev, ...result }));
    } catch (err) {
      setProbeError(err instanceof Error ? err.message : '样本对比探测未完成');
    } finally {
      setProbing(false);
    }
  };

  if (allSources.length < 2) {
    return (
      <StateView variant="empty" title="多源对比预览需要至少 2 个已登记来源">
        当前目录来源不足 2 项，待加载完整目录后即可进行跨源字段、覆盖、延迟与存储许可并排对照。
      </StateView>
    );
  }

  return (
    <section className="rwb-dhc-section" data-datahub-compare-panel="" aria-label="多源并排对比预览">
      <div className="rwb-dhc-section-head">
        <h3 className="rwb-dhc-section-title">
          <span>多源并排对比预览</span>
          <span className="rwb-dhc-section-meta">
            已选 {snapshots.length} 个来源（最少 2 个，最多 4 个）
          </span>
        </h3>
        <div className="rwb-dhc-toolbar-group">
          {onRunSampleProbe ? (
            <Button
              variant="secondary"
              size="sm"
              pending={probing}
              disabled={effectiveSelected.length < 2}
              data-compare-sample-trigger=""
              onClick={() => void handleSampleProbe()}
            >
              {probing ? '抽样中…' : '抽样预览'}
            </Button>
          ) : null}
          {onJumpRouting ? (
            <Button
              variant="ghost"
              size="sm"
              data-compare-jump-routing=""
              onClick={() => onJumpRouting('routing')}
            >
              去调整路由
            </Button>
          ) : null}
        </div>
      </div>

      <div className="rwb-dhc-source-picker" role="group" aria-label="选择对比数据源">
        {allSources.slice(0, 12).map((src) => {
          const selected = effectiveSelected.includes(src.id);
          return (
            <button
              key={src.id}
              type="button"
              className={`rwb-dhc-source-toggle${selected ? ' is-selected' : ''}`}
              aria-pressed={selected}
              data-compare-source-toggle={src.id}
              onClick={() => toggleSource(src.id)}
            >
              <span>{src.name || src.id}</span>
            </button>
          );
        })}
      </div>

      {probeError ? (
        <p className="rwb-dhc-subtitle" role="alert">
          {probeError}
        </p>
      ) : null}

      <div className="rwb-dhc-table-scroll">
        <table className="rwb-dhc-table" data-compare-matrix="">
          <thead>
            <tr>
              <th>对比维度</th>
              {snapshots.map((snap) => (
                <th key={snap.sourceId} data-compare-col={snap.sourceId}>
                  <div>{snap.sourceName}</div>
                  <Badge tone={snap.callable ? 'success' : 'warning'} size="sm">
                    {snap.callable ? '可调用' : '待配置/不可用'}
                  </Badge>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr data-compare-row="schema">
              <td>字段与数据结构</td>
              {snapshots.map((snap) => (
                <td key={snap.sourceId}>{snap.schemaSummary}</td>
              ))}
            </tr>
            <tr data-compare-row="coverage">
              <td>市场与历史覆盖</td>
              {snapshots.map((snap) => (
                <td key={snap.sourceId}>{snap.coverageSummary}</td>
              ))}
            </tr>
            <tr data-compare-row="latency">
              <td>延迟与新鲜度</td>
              {snapshots.map((snap) => (
                <td key={snap.sourceId} className="rwb-dhc-num">
                  {snap.latencyFreshness}
                </td>
              ))}
            </tr>
            <tr data-compare-row="license">
              <td>许可、计费与存储权限</td>
              {snapshots.map((snap) => (
                <td key={snap.sourceId}>{snap.licenseStorage}</td>
              ))}
            </tr>
            <tr data-compare-row="sample">
              <td>样本值 / 最近取数证据</td>
              {snapshots.map((snap) => (
                <td key={snap.sourceId}>
                  <div>{snap.sampleValues}</div>
                  {snap.liveSampleNote ? (
                    <div className="rwb-dhc-subtitle">{snap.liveSampleNote}</div>
                  ) : null}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}
