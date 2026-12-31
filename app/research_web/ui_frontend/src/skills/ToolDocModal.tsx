import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Button,
  CopyableCode,
  GlassModal,
  SegmentedControl,
  Tabs,
  notifyToast,
  type Tone,
} from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import {
  DATAHUB_DOMAIN_BY_ID,
  DATAHUB_TOOL_TITLES,
  RUNTIME_TOOL_META,
  type ToolLiveDebugResult,
  type ToolLiveTelemetry,
  buildSchemaExampleJson,
  classifyProviderAccess,
  coerceDebugFieldValue,
  formatRelativeAge,
  parseExampleArguments,
  parseFieldChips,
  parseParamRequirement,
  resolveDataToolAvailability,
  resolveDataToolTitle,
  resolveSourceDisplayName,
} from './skills-constants';
import type { SkillsWorkspaceComponentProps } from './types';

export interface ToolDocModalProps {
  activeDataToolId: string | null;
  tools: SkillsWorkspaceComponentProps['tools'];
  busy?: boolean;
  onClose: () => void;
  onUseEntry?: SkillsWorkspaceComponentProps['onUseEntry'];
}

export function ToolDocModal({
  activeDataToolId,
  tools,
  busy,
  onClose,
  onUseEntry,
}: ToolDocModalProps) {
  const [toolDocTab, setToolDocTab] = useState<'overview' | 'params' | 'example'>('params');
  const [copiedExampleId, setCopiedExampleId] = useState<string | null>(null);
  const [copiedDebugResultId, setCopiedDebugResultId] = useState<string | null>(null);
  const [expandedProviderKeys, setExpandedProviderKeys] = useState<Record<string, boolean>>({});
  const [debugInputMode, setDebugInputMode] = useState<'form' | 'json'>('form');
  const [debugFormValues, setDebugFormValues] = useState<Record<string, string>>({});
  const [debugJsonText, setDebugJsonText] = useState<string>('{}');
  const [debugRefresh, setDebugRefresh] = useState<boolean>(false);
  const [debugBusy, setDebugBusy] = useState<boolean>(false);
  const [debugResult, setDebugResult] = useState<ToolLiveDebugResult | null>(null);
  const [debugResultView, setDebugResultView] = useState<'table' | 'json'>('table');
  const [liveTelemetryMap, setLiveTelemetryMap] = useState<Record<string, ToolLiveTelemetry>>({});
  const copyTimerRef = useRef<number | null>(null);

  const triggerTransientCopy = useCallback(
    (setter: React.Dispatch<React.SetStateAction<string | null>>, id: string) => {
      setter(id);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        copyTimerRef.current = null;
        setter((prev) => (prev === id ? null : prev));
      }, 1800);
    },
    [],
  );

  useEffect(() => () => {
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
  }, []);

  useEffect(() => {
    if (!activeDataToolId) {
      setDebugResult(null);
      setDebugBusy(false);
      return;
    }
    setToolDocTab('params');
    setCopiedExampleId(null);
    const found = (tools || []).find((t) => t.id === activeDataToolId);
    const parsedExample = parseExampleArguments(found?.doc?.example || '');
    const initialForm: Record<string, string> = {};
    for (const p of found?.doc?.parameters || []) {
      if (p.name === 'request_id') continue;
      const val = parsedExample[p.name];
      initialForm[p.name] =
        val === undefined || val === null
          ? ''
          : typeof val === 'string'
            ? val
            : JSON.stringify(val);
    }
    setDebugFormValues(initialForm);
    setDebugJsonText(
      Object.keys(parsedExample).length
        ? JSON.stringify(parsedExample, null, 2)
        : buildSchemaExampleJson(found?.parameters),
    );
    setDebugInputMode('form');
    setDebugRefresh(false);
    setDebugResult(null);
    setDebugResultView('table');
    setDebugBusy(false);
    setExpandedProviderKeys({});
    setCopiedDebugResultId(null);
  }, [activeDataToolId]);

  if (!activeDataToolId) return null;
  const catalogTool = (tools || []).find((t) => t.id === activeDataToolId) || null;
  const runtimeMeta = RUNTIME_TOOL_META[activeDataToolId] || null;
  if (!catalogTool && !runtimeMeta) return null;

  const activeDataTool = catalogTool || {
    id: activeDataToolId,
    name: runtimeMeta!.name,
    description: runtimeMeta!.summary,
    selectable: false,
    availability: 'available',
  };
  const isDataHubTool = Boolean(activeDataTool.doc || DATAHUB_TOOL_TITLES[activeDataTool.id]);
  const isExternalMcpTool = !isDataHubTool && !runtimeMeta;
  const activeDataToolAvail = isDataHubTool
    ? resolveDataToolAvailability(activeDataTool.availability)
    : isExternalMcpTool
      ? { tone: 'success' as Tone, label: '外部 MCP 工具' }
      : { tone: 'success' as Tone, label: runtimeMeta?.access || '内置' };
  const doc = activeDataTool.doc || null;
  const rawSchemaProps =
    !doc && catalogTool && typeof (catalogTool as { parameters?: { properties?: Record<string, { type?: string; description?: string }>; required?: string[] } }).parameters?.properties === 'object'
      ? (catalogTool as { parameters?: { properties?: Record<string, { type?: string; description?: string }>; required?: string[] } }).parameters!
      : null;
  const fallbackParams = rawSchemaProps?.properties
    ? Object.entries(rawSchemaProps.properties).map(([pName, pDef]) => ({
        name: pName,
        type: pDef?.type || 'string',
        required: (rawSchemaProps.required || []).includes(pName) ? '必填' : '可选',
        description: pDef?.description || (isExternalMcpTool ? '外部 MCP 工具参数' : '运行时工具参数'),
        constraint: '',
      }))
    : [];
  const visibleParams = doc
    ? (doc.parameters || []).filter((p) => p.name !== 'request_id')
    : fallbackParams;
  const providers = doc?.providers || [];
  const liveBindings = activeDataTool.sourceBindings || [];
  const bindingBySource = new Map(liveBindings.map((b) => [b.sourceId, b]));
  const orderedProviders = providers.length
    ? [...providers].sort((a, b) => {
        const pa = bindingBySource.get(a.sourceId)?.priority ?? (Number(a.priority.match(/^\d+/)?.[0]) || 99);
        const pb = bindingBySource.get(b.sourceId)?.priority ?? (Number(b.priority.match(/^\d+/)?.[0]) || 99);
        return pa - pb;
      })
    : [];
  const liveLastRun = liveTelemetryMap[activeDataTool.id] || activeDataTool.lastRun || null;
  const returns = doc?.returns || [];
  const domainName = isDataHubTool
    ? DATAHUB_DOMAIN_BY_ID.get(activeDataTool.domain || '')?.name || activeDataTool.domain || '数据接口'
    : isExternalMcpTool
      ? activeDataTool.source || '外部 MCP 服务器'
      : runtimeMeta?.domain || '内置能力';
  const exampleText =
    doc?.example ||
    runtimeMeta?.example ||
    (isExternalMcpTool ? buildSchemaExampleJson(activeDataTool.parameters) : '');

  const collectDebugArguments = (): { ok: true; args: Record<string, unknown> } | { ok: false; error: string } => {
    if (debugInputMode === 'json') {
      try {
        const parsed = JSON.parse(debugJsonText || '{}');
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          return { ok: false, error: 'JSON 根节点必须是对象（{ ... }）' };
        }
        return { ok: true, args: parsed as Record<string, unknown> };
      } catch (err) {
        return { ok: false, error: `JSON 语法错误：${err instanceof Error ? err.message : '解析失败'}` };
      }
    }
    const built: Record<string, unknown> = {};
    for (const param of visibleParams) {
      const rawVal = debugFormValues[param.name] ?? '';
      if (rawVal.trim() === '') continue;
      built[param.name] = coerceDebugFieldValue(rawVal, param.type);
    }
    return { ok: true, args: built };
  };

  const runToolLiveTest = async () => {
    if (!isDataHubTool || debugBusy) return;
    const collected = collectDebugArguments();
    if (!collected.ok) {
      setDebugResult({
        ok: false,
        source: '',
        latencyMs: 0,
        cacheHit: false,
        rowCount: 0,
        rows: [],
        raw: null,
        limitations: [],
        exportUrl: null,
        errorMessage: collected.error,
        at: new Date().toISOString(),
      });
      return;
    }
    setDebugBusy(true);
    const t0 = typeof performance !== 'undefined' ? performance.now() : Date.now();
    try {
      const resp = await fetch(`/api/research/data/tools/${encodeURIComponent(activeDataTool.id)}/execute`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          arguments: collected.args,
          refresh: debugRefresh,
        }),
      });
      const latencyMs = Math.max(
        1,
        Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0),
      );
      const data = await resp.json().catch(() => ({}));
      const nowIso = new Date().toISOString();
      if (!resp.ok) {
        const errMsg =
          data?.error?.message || data?.detail || data?.message || `HTTP ${resp.status}`;
        setDebugResult({
          ok: false,
          source: '',
          latencyMs,
          cacheHit: false,
          rowCount: 0,
          rows: [],
          raw: data,
          limitations: [],
          exportUrl: null,
          errorMessage: String(errMsg),
          at: nowIso,
        });
        setLiveTelemetryMap((prev) => ({
          ...prev,
          [activeDataTool.id]: {
            lastSource: '',
            lastStatus: 'error',
            lastLatencyMs: latencyMs,
            lastCacheHit: false,
            lastAt: nowIso,
          },
        }));
        return;
      }
      const rows: Array<Record<string, unknown>> = Array.isArray(data.rows) ? data.rows : [];
      const hitSource = String(data.source || data.provider || '');
      const cacheHit = Boolean(data.cache_hit);
      const okStatus = Boolean(data.data_success);
      setDebugResult({
        ok: okStatus,
        source: hitSource,
        latencyMs,
        cacheHit,
        rowCount: Number(data.row_count ?? rows.length),
        rows,
        raw: data,
        limitations: Array.isArray(data.limitations) ? data.limitations.map(String) : [],
        exportUrl: typeof data.export_url === 'string' ? data.export_url : null,
        errorMessage: okStatus ? '' : String(data.status || '数据返回为空或受限'),
        at: nowIso,
      });
      setLiveTelemetryMap((prev) => ({
        ...prev,
        [activeDataTool.id]: {
          lastSource: hitSource,
          lastStatus: okStatus ? 'ok' : 'degraded',
          lastLatencyMs: latencyMs,
          lastCacheHit: cacheHit,
          lastAt: nowIso,
        },
      }));
    } catch (err) {
      const latencyMs = Math.max(
        1,
        Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0),
      );
      setDebugResult({
        ok: false,
        source: '',
        latencyMs,
        cacheHit: false,
        rowCount: 0,
        rows: [],
        raw: null,
        limitations: [],
        exportUrl: null,
        errorMessage: err instanceof Error ? err.message : '网络请求失败',
        at: new Date().toISOString(),
      });
    } finally {
      setDebugBusy(false);
    }
  };

  const freeProviderCount = orderedProviders.filter((prov) => {
    const binding = bindingBySource.get(prov.sourceId);
    return binding ? Boolean(binding.callable) : classifyProviderAccess(prov.credential).isFree;
  }).length;
  const sortedVisibleParams = [...visibleParams].sort((a, b) => {
    const rank = (raw: string) => {
      const p = parseParamRequirement(raw);
      return p.tone === 'required' ? 0 : p.tone === 'cond' ? 1 : 2;
    };
    return rank(a.required) - rank(b.required);
  });

  return (
    <GlassModal
      open={true}
      className="capability-preview-dialog rwb-tool-doc-dialog"
      title={
        <span className="rwb-tool-doc-title-inline">
          <span>{resolveDataToolTitle(activeDataTool)}</span>
          <CopyableCode value={activeDataTool.id} toastMessage="已复制接口标识" className="rwb-tool-doc-title-id" />
        </span>
      }
      closeLabel="×"
      onClose={onClose}
      footer={
        <div className="rwb-tool-doc-footer">
          {isDataHubTool ? (
            <a
              className="rwb-button"
              href={sanitizeHref('#/settings/data')}
              onClick={onClose}
            >
              配置数据源
            </a>
          ) : (
            <Button onClick={onClose}>关闭</Button>
          )}
          <Button
            variant="primary"
            disabled={busy || !activeDataTool.selectable}
            onClick={(e) => {
              e.stopPropagation();
              const target = activeDataTool;
              const collected = isDataHubTool ? collectDebugArguments() : null;
              onClose();
              onUseEntry?.({
                id: target.id,
                kind: 'tool',
                name: resolveDataToolTitle(target),
                description: target.doc?.summary || runtimeMeta?.summary || target.description || '',
                source: isDataHubTool ? 'DataHub' : isExternalMcpTool ? '外部 MCP' : '运行时内置',
                sourceKey: 'builtin',
                category: domainName,
                status: target.availability || 'available',
                statusLabel: activeDataToolAvail.label,
                available: Boolean(target.selectable),
                formats: [],
                toolId: target.id,
                ...(collected && collected.ok && Object.keys(collected.args).length > 0
                  ? { sampleParams: collected.args }
                  : {}),
              });
            }}
          >
            带入 Harness Agent
          </Button>
        </div>
      }
    >
      <div className="rwb-tool-doc-body">
        <div className="rwb-tool-doc-hero">
          <div className="rwb-tool-doc-meta">
            <span className={`rwb-tool-doc-status is-${activeDataToolAvail.tone}`}>
              <span className={`rwb-cap-status-dot is-${activeDataToolAvail.tone}`} aria-hidden="true" />
              <span>{activeDataToolAvail.label}</span>
            </span>
            <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
            <span className="rwb-tool-doc-domain">{domainName}</span>
            {isDataHubTool && orderedProviders.length ? (
              <>
                <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                <span className="rwb-tool-doc-domain">{orderedProviders.length} 个数据源</span>
              </>
            ) : null}
          </div>
          <p className="rwb-tool-doc-summary">
            {doc?.summary || runtimeMeta?.summary || activeDataTool.description || '暂无说明'}
          </p>
        </div>

        <Tabs
          label="接口详情视图"
          gliding
          className="rwb-tool-doc-tabs"
          value={toolDocTab}
          onChange={(next) => setToolDocTab(next as 'params' | 'overview' | 'example')}
          items={[
            {
              value: 'params',
              label: '输入参数',
              badge: visibleParams.length || undefined,
            },
            {
              value: 'overview',
              label: isDataHubTool ? '数据源' : isExternalMcpTool ? '来源' : '能力与约束',
              badge: isDataHubTool && orderedProviders.length ? orderedProviders.length : undefined,
            },
            {
              value: 'example',
              label: isDataHubTool ? '在线调试' : '调用示例',
            },
          ]}
        />

        {toolDocTab === 'overview' ? (
          <div key="tool-tab-overview" className="rwb-tool-doc-section rwb-tab-panel-animated">
            {isDataHubTool && liveLastRun ? (
              <div className="rwb-tool-telemetry-line" role="status">
                <span
                  className={`rwb-cap-status-dot is-${liveLastRun.lastStatus === 'ok' ? 'success' : liveLastRun.lastStatus === 'degraded' ? 'neutral' : 'danger'}`}
                  aria-hidden="true"
                />
                <span>
                  最近调用：
                  {liveLastRun.lastSource ? `命中 ${resolveSourceDisplayName(liveLastRun.lastSource)}` : '执行异常'}
                  {liveLastRun.lastLatencyMs ? ` · ${liveLastRun.lastLatencyMs}ms` : ''}
                  {liveLastRun.lastCacheHit ? ' · 缓存命中' : ' · 实时拉取'}
                  {liveLastRun.lastAt ? ` · ${formatRelativeAge(liveLastRun.lastAt)}` : ''}
                </span>
              </div>
            ) : null}
            {orderedProviders.length ? (
              <>
                <p className="rwb-tool-doc-route-summary">
                  按优先级自动路由 · 共 {orderedProviders.length} 源
                  {freeProviderCount ? `（${freeProviderCount} 个当前可调）` : '（需配置凭据后调用）'}
                </p>
                <div className="rwb-tool-doc-provider-list">
                  {orderedProviders.map((prov, idx) => {
                    const displayName = resolveSourceDisplayName(prov.sourceId);
                    const access = classifyProviderAccess(prov.credential);
                    const chips = parseFieldChips(prov.fields);
                    const binding = bindingBySource.get(prov.sourceId);
                    const rankNum = binding ? String(binding.priority) : prov.priority.match(/^\d+/)?.[0] || String(idx + 1);
                    const rankLabel = idx === 0 ? '首选' : idx === 1 ? '备选' : '兜底';
                    const isPrimary = Boolean(binding?.isPrimary);
                    const needsConfig = binding ? !binding.callable : !access.isFree;
                    const provKey = `${activeDataTool.id}:${prov.sourceId}:${idx}`;
                    const chipsExpanded = Boolean(expandedProviderKeys[provKey]);
                    const shownChips = chipsExpanded ? chips : chips.slice(0, 10);
                    return (
                      <article key={`${prov.sourceId}-${idx}`} className="rwb-tool-doc-provider-card">
                        <div className="rwb-tool-doc-provider-head">
                          <div className="rwb-tool-doc-provider-ident">
                            <span className="rwb-tool-doc-rank">#{rankNum}</span>
                            <strong className="rwb-tool-doc-provider-name">{displayName}</strong>
                            <span className="rwb-tool-doc-priority-note">{rankLabel}</span>
                            {isPrimary ? (
                              <span className="rwb-tool-primary-pill">当前主源</span>
                            ) : null}
                          </div>
                          <div className="rwb-action-row">
                            {needsConfig ? (
                              <a
                                className="rwb-tool-config-link"
                                href={sanitizeHref(`#/settings/data?connection=${encodeURIComponent(prov.sourceId)}`)}
                                onClick={onClose}
                              >
                                去配置此源
                              </a>
                            ) : null}
                            <span className={`rwb-tool-doc-access-pill${access.isFree ? ' is-free' : ''}`}>
                              {access.label}
                            </span>
                          </div>
                        </div>

                        {prov.coverage ? (
                          <p className="rwb-tool-doc-provider-coverage">{prov.coverage}</p>
                        ) : null}

                        {chips.length ? (
                          <div className="rwb-tool-doc-chips">
                            {shownChips.map((field) => (
                              <code key={field} className="rwb-tool-doc-chip">
                                {field}
                              </code>
                            ))}
                            {chips.length > 10 ? (
                              <button
                                type="button"
                                className="rwb-tool-doc-chip-more"
                                aria-expanded={chipsExpanded}
                                onClick={() =>
                                  setExpandedProviderKeys((prev) => ({
                                    ...prev,
                                    [provKey]: !prev[provKey],
                                  }))
                                }
                              >
                                {chipsExpanded ? '收起' : `+${chips.length - 10}`}
                              </button>
                            ) : null}
                          </div>
                        ) : prov.fields ? (
                          <p className="rwb-tool-doc-provider-note">返回字段：{prov.fields}</p>
                        ) : null}

                        {prov.limitations && prov.limitations !== '—' ? (
                          <p className="rwb-tool-doc-provider-limit">{prov.limitations}</p>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              </>
            ) : isExternalMcpTool ? (
              <div className="rwb-tool-doc-provider-list">
                <article className="rwb-tool-doc-provider-card">
                  <div className="rwb-tool-doc-provider-head">
                    <div className="rwb-tool-doc-provider-ident">
                      <span className="rwb-tool-doc-rank">MCP</span>
                      <strong className="rwb-tool-doc-provider-name">{domainName}</strong>
                    </div>
                    <span className="rwb-tool-doc-access-pill is-free">外部 MCP 已接入</span>
                  </div>
                  <p className="rwb-tool-doc-provider-coverage">
                    此工具由已安装的外部 MCP 服务器提供，带入 Harness Agent 后按当前 MCP 审批策略执行。
                  </p>
                </article>
              </div>
            ) : runtimeMeta?.capabilities.length ? (
              <div className="rwb-tool-doc-provider-list">
                {runtimeMeta.capabilities.map((cap, idx) => (
                  <article key={`rt-cap-${idx}`} className="rwb-tool-doc-provider-card">
                    <div className="rwb-tool-doc-provider-head">
                      <div className="rwb-tool-doc-provider-ident">
                        <span className="rwb-tool-doc-rank">{idx + 1}</span>
                        <strong className="rwb-tool-doc-provider-name">{cap.title}</strong>
                      </div>
                      <span className="rwb-tool-doc-access-pill is-builtin">{runtimeMeta.access}</span>
                    </div>
                    <p className="rwb-tool-doc-provider-coverage">{cap.coverage}</p>
                    {cap.limits ? <p className="rwb-tool-doc-provider-limit">{cap.limits}</p> : null}
                  </article>
                ))}
              </div>
            ) : (
              <dl className="rwb-detail-facts">
                <div>
                  <dt>公开可用来源</dt>
                  <dd>
                    {activeDataTool.publicSources?.length
                      ? activeDataTool.publicSources.map(resolveSourceDisplayName).join('、')
                      : '无免密钥公开源'}
                  </dd>
                </div>
                <div>
                  <dt>需配置来源</dt>
                  <dd>
                    {activeDataTool.credentialSources?.length
                      ? activeDataTool.credentialSources.map(resolveSourceDisplayName).join('、')
                      : '无'}
                  </dd>
                </div>
              </dl>
            )}
          </div>
        ) : null}

        {toolDocTab === 'params' ? (
          <div key="tool-tab-params" className="rwb-tool-doc-section rwb-tab-panel-animated">
            {sortedVisibleParams.length ? (
              <div className="rwb-tool-doc-param-list">
                {sortedVisibleParams.map((param) => {
                  const parsed = parseParamRequirement(param.required);
                  return (
                    <div key={param.name} className="rwb-tool-doc-param-row">
                      <div className="rwb-tool-doc-param-head">
                        <code className="rwb-tool-doc-param-name">{param.name}</code>
                        <span className="rwb-tool-doc-param-type">{param.type}</span>
                        {parsed.defaultVal ? (
                          <span className="rwb-tool-doc-default-chip">默认 {parsed.defaultVal}</span>
                        ) : null}
                        <span
                          className={`rwb-tool-doc-req-badge${parsed.tone === 'required' ? ' is-required' : parsed.tone === 'cond' ? ' is-cond' : ''}`}
                        >
                          {parsed.badge}
                        </span>
                      </div>
                      <p className="rwb-tool-doc-param-desc">{param.description}</p>
                      {param.constraint ? (
                        <p className="rwb-tool-doc-param-constraint">{param.constraint}</p>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="rwb-tool-doc-muted">该工具由 Agent 运行时按会话策略自动装配参数。</p>
            )}

            {returns.length ? (
              <div className="rwb-tool-doc-block">
                <h3>返回结构</h3>
                <div className="rwb-tool-doc-param-list">
                  {returns.map((ret) => (
                    <div key={ret.name} className="rwb-tool-doc-param-row">
                      <div className="rwb-tool-doc-param-head">
                        <code className="rwb-tool-doc-param-name">{ret.name}</code>
                        <span className="rwb-tool-doc-param-type">{ret.type}</span>
                        {ret.unit ? <span className="rwb-tool-doc-req-badge">{ret.unit}</span> : null}
                      </div>
                      <p className="rwb-tool-doc-param-desc">{ret.description}</p>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        {toolDocTab === 'example' ? (
          <div key="tool-tab-example" className="rwb-tool-doc-section rwb-tab-panel-animated">
            {isDataHubTool ? (
              <>
                <div className="rwb-tool-doc-code-card rwb-tool-debug-card">
                  <div className="rwb-tool-debug-head">
                    <SegmentedControl
                      label="参数编辑模式"
                      hideLegend
                      gliding
                      size="sm"
                      className="rwb-skills-seg-compact"
                      value={debugInputMode}
                      onChange={(next) => {
                        if (next === 'json') {
                          const current = collectDebugArguments();
                          if (current.ok && Object.keys(current.args).length > 0) {
                            setDebugJsonText(JSON.stringify(current.args, null, 2));
                          }
                        }
                        setDebugInputMode(next as 'form' | 'json');
                      }}
                      options={[
                        { value: 'form', label: '表单' },
                        { value: 'json', label: 'JSON' },
                      ]}
                    />
                    <div className="rwb-tool-debug-actions">
                      <label className="rwb-tool-debug-refresh">
                        <input
                          type="checkbox"
                          checked={debugRefresh}
                          onChange={(e) => setDebugRefresh(e.target.checked)}
                        />
                        <span>跳过缓存</span>
                      </label>
                      <Button
                        size="sm"
                        onClick={() => {
                          const current = collectDebugArguments();
                          const text = current.ok
                            ? JSON.stringify(current.args, null, 2)
                            : exampleText;
                          if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                            void navigator.clipboard.writeText(text);
                            triggerTransientCopy(setCopiedExampleId, activeDataTool.id);
                            notifyToast('已复制调试参数', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-params' });
                          }
                        }}
                      >
                        <ShellIcon name={copiedExampleId === activeDataTool.id ? 'check' : 'copy'} />
                        <span>{copiedExampleId === activeDataTool.id ? '已复制' : '复制参数'}</span>
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        pending={debugBusy}
                        disabled={!activeDataTool.selectable}
                        onClick={() => void runToolLiveTest()}
                      >
                        {debugBusy ? '试跑中…' : '试跑一次'}
                      </Button>
                    </div>
                  </div>

                  <div className="rwb-tool-debug-body">
                    {debugInputMode === 'form' ? (
                      sortedVisibleParams.length ? (() => {
                        const prioritizedParams = [...sortedVisibleParams].sort((a, b) => {
                          const aParsed = parseParamRequirement(a.required);
                          const bParsed = parseParamRequirement(b.required);
                          const aScore = aParsed.tone === 'required' ? 0 : aParsed.tone === 'cond' ? 1 : (debugFormValues[a.name] ?? '').trim() !== '' ? 2 : 3;
                          const bScore = bParsed.tone === 'required' ? 0 : bParsed.tone === 'cond' ? 1 : (debugFormValues[b.name] ?? '').trim() !== '' ? 2 : 3;
                          return aScore - bScore;
                        });
                        const coreParams: typeof prioritizedParams = [];
                        const extraOptionalParams: typeof prioritizedParams = [];
                        for (const param of prioritizedParams) {
                          const parsed = parseParamRequirement(param.required);
                          const hasVal = (debugFormValues[param.name] ?? '').trim() !== '';
                          if (parsed.tone !== 'optional' || hasVal || coreParams.length < 4) {
                            coreParams.push(param);
                          } else {
                            extraOptionalParams.push(param);
                          }
                        }
                        const renderDebugField = (param: (typeof prioritizedParams)[number]) => {
                          const parsed = parseParamRequirement(param.required);
                          const cleanType = (param.type || 'string')
                            .replace(/\s*\|\s*(?:null|none)\b/gi, '')
                            .trim();
                          const isWide = /^(question|query|prompt|keywords|filter|expression)$/i.test(param.name);
                          const currentVal = debugFormValues[param.name] ?? '';
                          return (
                            <label
                              key={`dbg-${param.name}`}
                              className={`rwb-tool-debug-field${isWide ? ' is-wide' : ''}`}
                            >
                              <span className="rwb-tool-debug-field-head">
                                <code>{param.name}</code>
                                {parsed.tone === 'required' ? (
                                  <span className="rwb-tool-doc-req-badge is-required">必填</span>
                                ) : parsed.tone === 'cond' ? (
                                  <span className="rwb-tool-doc-req-badge is-cond">条件</span>
                                ) : null}
                                <span className="rwb-tool-debug-type">{cleanType}</span>
                              </span>
                              <input
                                type="text"
                                className={currentVal.trim() ? 'is-filled' : undefined}
                                value={currentVal}
                                placeholder={param.description || param.name}
                                onChange={(e) =>
                                  setDebugFormValues((prev) => ({
                                    ...prev,
                                    [param.name]: e.target.value,
                                  }))
                                }
                              />
                            </label>
                          );
                        };
                        return (
                          <div className="rwb-tool-debug-form-stack">
                            <div className="rwb-tool-debug-form">
                              {coreParams.map(renderDebugField)}
                            </div>
                            {extraOptionalParams.length ? (
                              <details className="rwb-tool-debug-more">
                                <summary>
                                  <span>展开其余 {extraOptionalParams.length} 个可选参数</span>
                                </summary>
                                <div className="rwb-tool-debug-form rwb-tool-debug-form-extra">
                                  {extraOptionalParams.map(renderDebugField)}
                                </div>
                              </details>
                            ) : null}
                          </div>
                        );
                      })() : (
                        <p className="rwb-tool-doc-muted">此接口无需额外参数，直接点击「试跑一次」即可。</p>
                      )
                    ) : (
                      <textarea
                        className="rwb-tool-debug-json"
                        rows={7}
                        value={debugJsonText}
                        onChange={(e) => setDebugJsonText(e.target.value)}
                        aria-label="JSON 调试参数"
                      />
                    )}
                  </div>
                </div>

                {debugResult ? (
                  <div className="rwb-tool-debug-result">
                    <div className="rwb-tool-debug-receipt">
                      <span className={`rwb-cap-status-dot is-${debugResult.ok ? 'success' : 'danger'}`} aria-hidden="true" />
                      <span>
                        {debugResult.ok
                          ? `命中 ${resolveSourceDisplayName(debugResult.source) || 'DataHub'}`
                          : debugResult.errorMessage || '调用受限'}
                      </span>
                      <span>· {debugResult.latencyMs}ms</span>
                      {debugResult.source ? (
                        <span>· {debugResult.cacheHit ? '缓存命中' : '实时拉取'}</span>
                      ) : null}
                      <span>· 共 {debugResult.rowCount} 行</span>
                      <div className="rwb-tool-debug-receipt-actions">
                        <button
                          type="button"
                          className="rwb-tool-config-link"
                          onClick={() => {
                            const payload = JSON.stringify(
                              debugResult.rows.length > 0 ? debugResult.rows.slice(0, 20) : debugResult.raw,
                              null,
                              2,
                            );
                            if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                              void navigator.clipboard.writeText(payload);
                              triggerTransientCopy(setCopiedDebugResultId, activeDataTool.id);
                              notifyToast('已复制调试结果 JSON', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-json' });
                            }
                          }}
                        >
                          {copiedDebugResultId === activeDataTool.id ? '已复制 JSON' : '复制 JSON'}
                        </button>
                        {debugResult.exportUrl ? (
                          <a
                            className="rwb-tool-config-link"
                            href={sanitizeHref(debugResult.exportUrl)}
                            download
                          >
                            导出 CSV
                          </a>
                        ) : null}
                        <button
                          type="button"
                          className="rwb-tool-config-link"
                          onClick={() =>
                            setDebugResultView((prev) => (prev === 'table' ? 'json' : 'table'))
                          }
                        >
                          {debugResultView === 'table' ? '看 JSON' : '看表格'}
                        </button>
                      </div>
                    </div>

                    {debugResult.limitations.length ? (
                      <p className="rwb-tool-doc-provider-limit">
                        口径说明：{debugResult.limitations.join('；')}
                      </p>
                    ) : null}

                    {debugResultView === 'table' && debugResult.rows.length > 0 ? (() => {
                      const sampleRows = debugResult.rows.slice(0, 20);
                      const cols = Object.keys(sampleRows[0] || {}).slice(0, 10);
                      return (
                        <div className="rwb-tool-debug-table-wrap">
                          <table className="rwb-tool-debug-table">
                            <thead>
                              <tr>
                                {cols.map((col) => (
                                  <th key={col}>{col}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {sampleRows.map((row, rIdx) => (
                                <tr key={`row-${rIdx}`}>
                                  {cols.map((col) => {
                                    const v = row[col];
                                    const isNumeric = typeof v === 'number';
                                    const text =
                                      v === null || v === undefined
                                        ? '—'
                                        : typeof v === 'object'
                                          ? JSON.stringify(v)
                                          : String(v);
                                    return (
                                      <td key={col} className={isNumeric ? 'is-num' : undefined}>
                                        {text}
                                      </td>
                                    );
                                  })}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      );
                    })() : (
                      <pre className="rwb-tool-doc-code">
                        <code>
                          {JSON.stringify(
                            debugResult.rows.length > 0 ? debugResult.rows.slice(0, 20) : debugResult.raw,
                            null,
                            2,
                          )}
                        </code>
                      </pre>
                    )}
                  </div>
                ) : null}
              </>
            ) : exampleText ? (
              <div className="rwb-tool-doc-code-card">
                <div className="rwb-tool-doc-example-head">
                  <span>JSON 请求示例</span>
                  <Button
                    size="sm"
                    onClick={() => {
                      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                        void navigator.clipboard.writeText(exampleText);
                        triggerTransientCopy(setCopiedExampleId, activeDataTool.id);
                        notifyToast('已复制调用示例', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-example' });
                      }
                    }}
                  >
                    <ShellIcon name={copiedExampleId === activeDataTool.id ? 'check' : 'copy'} />
                    <span>{copiedExampleId === activeDataTool.id ? '已复制' : '复制'}</span>
                  </Button>
                </div>
                <pre className="rwb-tool-doc-code">
                  <code>{exampleText}</code>
                </pre>
              </div>
            ) : (
              <p className="rwb-tool-doc-muted">暂无调用示例。</p>
            )}
          </div>
        ) : null}
      </div>
    </GlassModal>
  );
}
