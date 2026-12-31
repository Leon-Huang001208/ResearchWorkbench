import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Badge,
  Button,
  GlassCard,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
} from './components';
import { InvestorDialog } from './InvestorDialog';
import { ShellIcon } from './icons';
import { PluginsSettingsTab } from './PluginsSettingsTab';
import { sanitizeHref } from './workspace-utils';
import type { CapabilityWorkspaceEntry } from './workspace-types';
import { CapabilityCard } from './skills/CapabilityCard';
import { CapabilityEditorForm } from './skills/CapabilityEditorForm';
import { MCPMarketSection } from './skills/MCPMarketSection';
import { MCPServerModal } from './skills/MCPServerModal';
import { ManageDetailView } from './skills/ManageDetailView';
import { PlansSection } from './skills/PlansSection';
import { SkillPreviewModal } from './skills/SkillPreviewModal';
import { ToolDocModal } from './skills/ToolDocModal';
import { renderSkillGuideContent } from './skills/skill-guide';
import {
  DATAHUB_DOMAINS_CATALOG,
  DATAHUB_DOMAIN_BY_ID,
  INSTITUTE_GROUPS_CATALOG,
  INSTITUTE_GROUP_BY_ID,
  KIND_LABELS,
  KIND_TABS,
  RUNTIME_TOOL_META,
  SUBVIEWS,
  type DataDomainMeta,
  type InstituteGroupMeta,
  type SkillUsageRecord,
  primaryKind,
  readSkillUsageMap,
  resolveDataToolAvailability,
  resolveDataToolTitle,
  resolveEntryInstituteGroup,
  resolveSourceDisplayName,
  skillHash,
  summarizeSkillCardDesc,
  toTone,
  writeSkillUsageMap,
} from './skills/skills-constants';
import type { SkillsWorkspaceComponentProps } from './skills/types';
import './styles/phase3-skills-reports.css';

export type { SkillsWorkspaceComponentProps } from './skills/types';
export { DataCatalogSection } from './skills/DataCatalogSection';

export function SkillsWorkspace(props: SkillsWorkspaceComponentProps) {
  const [investor, setInvestor] = useState<{ entry: CapabilityWorkspaceEntry; compare: boolean }>();
  const openInvestor = (entry: CapabilityWorkspaceEntry, compare: boolean) => {
    if (props.previewDialog) props.onClosePreview?.();
    setInvestor({ entry, compare });
  };
  const baseKind = primaryKind(props.kind);
  const subviews = SUBVIEWS[baseKind] || [];
  const kindTabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [creationGoal, setCreationGoal] = useState(props.creationDraft?.goal || '');
  const [copyName, setCopyName] = useState(props.copyDraft?.name || '');
  const initialInstituteGroup =
    props.filters.group && INSTITUTE_GROUP_BY_ID.has(props.filters.group)
      ? props.filters.group
      : 'all';
  const [selectedInstituteGroup, setSelectedInstituteGroup] = useState<string>(initialInstituteGroup);
  useEffect(() => {
    const synced =
      props.filters.group && INSTITUTE_GROUP_BY_ID.has(props.filters.group)
        ? props.filters.group
        : 'all';
    setSelectedInstituteGroup((prev) => (prev === synced ? prev : synced));
  }, [props.filters.group]);
  const selectInstituteGroup = (nextGroup: string) => {
    const normalized = INSTITUTE_GROUP_BY_ID.has(nextGroup) ? nextGroup : 'all';
    setSelectedInstituteGroup(normalized);
    props.onFilterChange?.({ group: normalized, source: 'all' });
  };
  const [selectedConnectorSection, setSelectedConnectorSection] = useState<string>('all');
  const [connectorStatusFilter, setConnectorStatusFilter] = useState<'all' | 'ready' | 'pending'>('all');
  const [activeDataToolId, setActiveDataToolId] = useState<string | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const [skillUsageMap, setSkillUsageMap] = useState<Record<string, SkillUsageRecord>>(() =>
    readSkillUsageMap(),
  );
  const [harnessHasPrimarySkill, setHarnessHasPrimarySkill] = useState<boolean>(() =>
    typeof window !== 'undefined'
      ? Boolean((window as unknown as Record<string, unknown>).__RWB_HARNESS_HAS_PRIMARY_SKILL__)
      : false,
  );
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onUsageUpdated = () => setSkillUsageMap(readSkillUsageMap());
    const onHarnessState = (e: Event) => {
      const detail = (e as CustomEvent<{ hasPrimarySkill?: boolean }>).detail || {};
      setHarnessHasPrimarySkill(Boolean(detail.hasPrimarySkill));
    };
    window.addEventListener('rwb:skill-usage-updated', onUsageUpdated);
    window.addEventListener('rwb:harness-state', onHarnessState);
    return () => {
      window.removeEventListener('rwb:skill-usage-updated', onUsageUpdated);
      window.removeEventListener('rwb:harness-state', onHarnessState);
    };
  }, []);

  const toggleSkillPin = (skillId: string) => {
    setSkillUsageMap((prev) => {
      const current = prev[skillId] || {};
      const next = {
        ...prev,
        [skillId]: {
          ...current,
          pinned: !current.pinned,
        },
      };
      writeSkillUsageMap(next);
      return next;
    });
  };
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [importClosing, setImportClosing] = useState(false);
  const [importDragActive, setImportDragActive] = useState(false);
  const [importModalError, setImportModalError] = useState('');
  const importCloseTimerRef = useRef<number | null>(null);
  const [queryDraft, setQueryDraft] = useState(props.filters.query || '');
  const queryComposingRef = useRef(false);

  const requestCloseImportModal = useCallback(() => {
    if (!importModalOpen || importClosing) return;
    setImportDragActive(false);
    setImportModalError('');
    if (
      typeof window === 'undefined' ||
      typeof window.matchMedia !== 'function' ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      document.documentElement?.dataset?.motion === 'reduced'
    ) {
      setImportModalOpen(false);
      return;
    }
    setImportClosing(true);
    importCloseTimerRef.current = window.setTimeout(() => {
      importCloseTimerRef.current = null;
      setImportClosing(false);
      setImportModalOpen(false);
    }, 170);
  }, [importModalOpen, importClosing]);

  useEffect(() => () => {
    if (importCloseTimerRef.current !== null) window.clearTimeout(importCloseTimerRef.current);
  }, []);

  const handleImportSelectedFile = useCallback(
    (file: File | null | undefined) => {
      if (!file) return;
      const lower = (file.name || '').toLowerCase();
      if (!lower.endsWith('.md') && !lower.endsWith('.zip')) {
        setImportModalError('仅支持 .md 或 .zip 格式的技能文件。');
        return;
      }
      setImportModalError('');
      setImportDragActive(false);
      setImportClosing(false);
      setImportModalOpen(false);
      props.onImportCapabilityFile?.(file);
    },
    [props.onImportCapabilityFile],
  );

  useEffect(() => {
    if (!importModalOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        requestCloseImportModal();
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => {
      window.removeEventListener('keydown', onKeyDown, true);
    };
  }, [importModalOpen, requestCloseImportModal]);

  useEffect(() => {
    if (!queryComposingRef.current) {
      setQueryDraft(props.filters.query || '');
    }
  }, [props.filters.query]);

  const handleQueryChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const next = event.target.value;
    setQueryDraft(next);
    if (!queryComposingRef.current) {
      props.onFilterChange?.({ query: next });
    }
  };

  const handleQueryCompositionStart = () => {
    queryComposingRef.current = true;
  };

  const handleQueryCompositionEnd = (event: React.CompositionEvent<HTMLInputElement>) => {
    queryComposingRef.current = false;
    const next = event.currentTarget.value;
    setQueryDraft(next);
    props.onFilterChange?.({ query: next });
  };

  useEffect(() => {
    setCreationGoal(props.creationDraft?.goal || '');
  }, [props.creationDraft?.goal]);

  useEffect(() => {
    if (props.formMode === 'copy' && props.copyDraft) {
      setCopyName(
        props.copyDraft.name ||
          (props.copyDraft.sourceName ? `${props.copyDraft.sourceName}（自定义）` : ''),
      );
    }
  }, [props.formMode, props.copyDraft?.id, props.copyDraft?.name, props.copyDraft?.sourceName]);

  const isPluginView = baseKind === 'plugin' && !props.formMode;

  const handleKindTabKeyDown = (event: React.KeyboardEvent, idx: number) => {
    let nextIdx = -1;
    if (event.key === 'ArrowRight') nextIdx = (idx + 1) % KIND_TABS.length;
    else if (event.key === 'ArrowLeft') nextIdx = (idx - 1 + KIND_TABS.length) % KIND_TABS.length;
    else if (event.key === 'Home') nextIdx = 0;
    else if (event.key === 'End') nextIdx = KIND_TABS.length - 1;
    if (nextIdx < 0) return;
    event.preventDefault();
    const targetKind = KIND_TABS[nextIdx].id;
    kindTabRefs.current[nextIdx]?.focus();
    props.onKindChange?.(targetKind);
  };

  const openToolDoc = useCallback((toolId: string) => {
    setActiveDataToolId(toolId);
  }, []);

  const rawFormOverlay =
    props.formMode === 'editor' && props.editorDraft ? (
      <CapabilityEditorForm
        draft={props.editorDraft}
        items={props.entries}
        tools={props.tools || []}
        busy={props.busy}
        onSave={props.onSaveEditorDraft}
        onCancel={props.onCancelForm}
        onImportFile={props.onImportCapabilityFile}
        onEditorAction={props.onEditorAction}
      />
    ) : props.formMode === 'conversation' && props.creationDraft ? (
      <div
        className="rwb-editor-backdrop"
        data-rwb-react-skills="true"
        onPointerDown={(e) => {
          if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
        }}
      >
        <div
          className="rwb-editor-stage"
          onPointerDown={(e) => {
            if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
          }}
        >
          <div className="rwb-editor-card-wrap">
            <GlassCard
              className="capability-editor"
              title={`对话创建 ${props.creationDraft.kind === 'workflow' ? 'Workflow' : 'Skill'}`}
            >
              <form
                id="cap-creation-form"
                className="rwb-stack-sm"
                onSubmit={(e) => {
                  e.preventDefault();
                  props.onSubmitCreation?.(creationGoal);
                }}
              >
                <label className="rwb-field" htmlFor="cap-goal">
                  <span>描述目标、输入和希望的交付</span>
                  <textarea
                    id="cap-goal"
                    name="goal"
                    rows={4}
                    required
                    value={creationGoal}
                    onChange={(e) => setCreationGoal(e.target.value)}
                  />
                </label>
                <div className="rwb-action-row">
                  <Button type="submit" variant="primary" disabled={props.busy}>
                    创建会话并准备草稿
                  </Button>
                  <Button data-cap-cancel-edit="" disabled={props.busy} onClick={props.onCancelForm}>
                    取消
                  </Button>
                </div>
              </form>
            </GlassCard>
          </div>
        </div>
      </div>
    ) : props.formMode === 'copy' && props.copyDraft ? (
      <div
        className="rwb-editor-backdrop"
        data-rwb-react-skills="true"
        onPointerDown={(e) => {
          if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
        }}
      >
        <div
          className="rwb-editor-stage"
          onPointerDown={(e) => {
            if (e.button === 0 && e.target === e.currentTarget && !props.busy) props.onCancelForm?.();
          }}
        >
          <div className="rwb-editor-card-wrap">
            <GlassCard className="capability-editor" title={`复制并定制 · ${props.copyDraft.sourceName}`}>
              <form
                id="cap-copy-form"
                className="rwb-stack-sm"
                onSubmit={(e) => {
                  e.preventDefault();
                  const trimmed = copyName.trim();
                  if (!trimmed) return;
                  props.onSubmitCopy?.({ name: trimmed, slug: '' });
                }}
              >
                <p className="rwb-muted-sm">
                  将基于「{props.copyDraft.sourceName}」创建一份属于你的独立副本，创建后立即进入编辑器自由修改指令与绑定工具。
                </p>
                {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
                <label className="rwb-field">
                  <span>新技能名称</span>
                  <input
                    name="copy-name"
                    required
                    maxLength={120}
                    placeholder="输入自定义技能名称"
                    value={copyName}
                    onChange={(e) => setCopyName(e.target.value)}
                  />
                </label>
                <div className="rwb-action-row">
                  <Button data-cap-cancel-edit="" disabled={props.busy} onClick={props.onCancelForm}>
                    取消
                  </Button>
                  <Button type="submit" variant="primary" disabled={props.busy || !copyName.trim()}>
                    {props.busy ? '创建中…' : '创建并开始编辑'}
                  </Button>
                </div>
              </form>
            </GlassCard>
          </div>
        </div>
      </div>
    ) : null;

  const formOverlay =
    rawFormOverlay && props.formMode !== 'editor' && typeof document !== 'undefined'
      ? createPortal(rawFormOverlay, document.body)
      : rawFormOverlay;

  if (props.formMode === 'manage' && props.manageDetail) {
    return <ManageDetailView props={props} onOpenToolDoc={openToolDoc} />;
  }

  const isPlans = props.view === 'plans' || props.routeMode === 'automations';
  const showSkillCatalog = baseKind === 'skill' && !isPlans;
  const showConnectorMarket = baseKind === 'connector' && props.view === 'market';
  const showConnectorInventory = baseKind === 'connector';

  return (
    <section
      className="capability-workspace rwb-skills-workspace"
      data-rwb-react-skills="true"
      aria-label={props.title}
    >
      {investor && <InvestorDialog renderGuide={renderSkillGuideContent} {...investor} onClose={() => setInvestor(undefined)} />}
      {(props.notices || []).map((notice, idx) => (
        <StatusBanner key={notice.id || `sk-notice-${idx}`} tone={toTone(notice.tone)}>
          {notice.text}
        </StatusBanner>
      ))}
      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
      {props.message ? <StatusBanner tone="success">{props.message}</StatusBanner> : null}

      {!showSkillCatalog && !showConnectorInventory && !showConnectorMarket && !isPluginView ? (
        isPlans ? (
          <header className="capability-workspace-header">
            <div>
              <h1>{props.title}</h1>
              {props.subtitle ? <p className="rwb-muted-sm">{props.subtitle}</p> : null}
            </div>
            <div className="rwb-action-row">
              <a className="rwb-button" href={sanitizeHref('#/skills')}>
                能力中心
              </a>
            </div>
          </header>
        ) : (
          <>
            <div className="rwb-sticky-page-head">
              <header className="capability-workspace-header">
                <div>
                  <h1>{props.title}</h1>
                  {props.subtitle ? <p className="rwb-muted-sm">{props.subtitle}</p> : null}
                </div>
                <div className="rwb-action-row">
                  <a className="rwb-button" href={sanitizeHref('#/automations')}>
                    <ShellIcon name="activity" />
                    <span>定时任务</span>
                  </a>
                  <RefreshButton
                    size="sm"
                    label="刷新状态"
                    loading={Boolean(props.loading)}
                    disabled={props.busy || props.loading}
                    data-cap-refresh=""
                    onClick={props.onRefresh}
                  />
                </div>
              </header>
              {subviews.length ? (
                <nav
                  className="capability-workspace-subnav"
                  role="tablist"
                  aria-label={`${KIND_LABELS[baseKind]} 视图`}
                >
                  {subviews.map((sub) => {
                    const active = props.view === sub.id;
                    return (
                      <a
                        key={sub.id}
                        id={(baseKind as string) === 'connector' ? `capability-tool-tab-${sub.id}` : undefined}
                        role="tab"
                        aria-selected={active}
                        aria-current={active ? 'page' : undefined}
                        href={sanitizeHref(skillHash(props.kind, sub.id))}
                        className={`rwb-subnav-tab${active ? ' is-active' : ''}`}
                        data-mcp-market-tab={(baseKind as string) === 'connector' ? sub.id : undefined}
                        onClick={(e) => {
                          if (props.onViewChange) {
                            e.preventDefault();
                            props.onViewChange(sub.id);
                          }
                        }}
                      >
                        {sub.label}
                      </a>
                    );
                  })}
                </nav>
              ) : null}
            </div>
            <nav className="capability-workspace-nav" role="tablist" aria-label="能力类型">
              {KIND_TABS.map((tab, idx) => {
                const selected = baseKind === tab.id;
                return (
                  <button
                    key={tab.id}
                    ref={(el) => {
                      kindTabRefs.current[idx] = el;
                    }}
                    type="button"
                    id={`capability-kind-${tab.id}`}
                    role="tab"
                    tabIndex={selected ? 0 : -1}
                    aria-selected={selected}
                    aria-controls="capability-workspace-panel"
                    data-cap-kind-nav={tab.id}
                    className={`rwb-kind-tab${selected ? ' is-active' : ''}`}
                    onClick={() => props.onKindChange?.(tab.id)}
                    onKeyDown={(e) => handleKindTabKeyDown(e, idx)}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </nav>
          </>
        )
      ) : null}

      <div
        id="capability-workspace-panel"
        role={isPlans ? undefined : 'tabpanel'}
        aria-labelledby={isPlans ? undefined : `capability-kind-${baseKind}`}
        tabIndex={0}
      >
        {isPlans ? (
          <PlansSection key="skills-plans" props={props} />
        ) : isPluginView ? (
          <div key="skills-plugin-host" className="rwb-plugin-stage">
            <div className="rwb-sticky-page-head">
              <header className="rwb-plugin-stage-head">
                <h1>插件与沙箱</h1>
                <a
                  className="rwb-button"
                  data-variant="secondary"
                  data-size="sm"
                  href={sanitizeHref('#/settings/plugins')}
                >
                  在设置中打开
                </a>
              </header>
            </div>
            <div className="rwb-sp-plugins-host" data-settings-plugins-group="">
              <PluginsSettingsTab currentAccount={null} />
            </div>
          </div>
        ) : showConnectorInventory ? (() => {
          const allDataTools = (props.tools || []).filter(
            (tool) => Boolean(tool.domain) && DATAHUB_DOMAIN_BY_ID.has(tool.domain || ''),
          );
          const externalMcpTools = (props.tools || []).filter(
            (tool) =>
              !tool.domain &&
              Boolean(tool.selectable) &&
              !RUNTIME_TOOL_META[tool.id] &&
              tool.executionSurface !== 'workflow_backend',
          );
          const isToolCallableNow = (tool: (typeof allDataTools)[number]) => {
            if (Array.isArray(tool.sourceBindings) && tool.sourceBindings.length > 0) {
              return tool.sourceBindings.some((b) => b.callable);
            }
            return (
              tool.availability === 'public_ready' ||
              tool.availability === 'ready' ||
              tool.availability === 'available'
            );
          };
          const normQuery = (queryDraft || props.filters.query || '').trim().toLowerCase();
          const queryMatchedDataTools = normQuery
            ? allDataTools.filter((tool) => {
                const title = resolveDataToolTitle(tool).toLowerCase();
                const domName = (DATAHUB_DOMAIN_BY_ID.get(tool.domain || '')?.name || '').toLowerCase();
                const docSummary = (tool.doc?.summary || '').toLowerCase();
                const docOverview = (tool.doc?.overview || '').toLowerCase();
                return (
                  title.includes(normQuery) ||
                  tool.id.toLowerCase().includes(normQuery) ||
                  docSummary.includes(normQuery) ||
                  docOverview.includes(normQuery) ||
                  (tool.description || '').toLowerCase().includes(normQuery) ||
                  domName.includes(normQuery)
                );
              })
            : allDataTools;
          const pendingDataTools = queryMatchedDataTools.filter((t) => !isToolCallableNow(t));
          const pendingDataToolCount = pendingDataTools.length;
          const filteredDataTools =
            connectorStatusFilter === 'ready'
              ? queryMatchedDataTools.filter(isToolCallableNow)
              : connectorStatusFilter === 'pending'
                ? pendingDataTools
                : queryMatchedDataTools;
          const unlockBySource = (() => {
            const counts = new Map<string, { id: string; name: string; count: number }>();
            for (const tool of pendingDataTools) {
              const sources = tool.sourceBindings?.length
                ? tool.sourceBindings.filter((b) => b.implemented && !b.callable)
                : (tool.credentialSources || []).map((sid) => ({
                    sourceId: sid,
                    sourceName: resolveSourceDisplayName(sid),
                  }));
              const seen = new Set<string>();
              for (const s of sources) {
                if (!s.sourceId || seen.has(s.sourceId)) continue;
                seen.add(s.sourceId);
                const prev = counts.get(s.sourceId);
                counts.set(s.sourceId, {
                  id: s.sourceId,
                  name: resolveSourceDisplayName(s.sourceId) || s.sourceName || s.sourceId,
                  count: (prev?.count || 0) + 1,
                });
              }
            }
            return [...counts.values()].sort((a, b) => b.count - a.count).slice(0, 6);
          })();
          const filteredExternalMcpTools = normQuery
            ? externalMcpTools.filter(
                (tool) =>
                  tool.id.toLowerCase().includes(normQuery) ||
                  tool.name.toLowerCase().includes(normQuery) ||
                  (tool.description || '').toLowerCase().includes(normQuery),
              )
            : externalMcpTools;

          const domainCounts = new Map<string, number>();
          const toolsByDomain = new Map<string, typeof filteredDataTools>();
          for (const dom of DATAHUB_DOMAINS_CATALOG) {
            domainCounts.set(dom.id, 0);
            toolsByDomain.set(dom.id, []);
          }
          for (const tool of queryMatchedDataTools) {
            const domId = tool.domain || '';
            domainCounts.set(domId, (domainCounts.get(domId) || 0) + 1);
          }
          for (const tool of filteredDataTools) {
            const domId = tool.domain || '';
            toolsByDomain.get(domId)?.push(tool);
          }

          const installedMcp = props.mcpMarketplace?.installations || [];
          const filteredMcp = normQuery
            ? installedMcp.filter(
                (inst) =>
                  inst.serverName.toLowerCase().includes(normQuery) ||
                  (inst.serverVersion || '').toLowerCase().includes(normQuery),
              )
            : installedMcp;

          const isMcpTab = selectedConnectorSection === 'mcp';
          const isPendingTab = selectedConnectorSection === 'all' && connectorStatusFilter === 'pending';
          const isAllConnectorsTab = selectedConnectorSection === 'all' && connectorStatusFilter === 'all';
          const activeDomainMeta =
            !isMcpTab && selectedConnectorSection !== 'all'
              ? DATAHUB_DOMAIN_BY_ID.get(selectedConnectorSection) || null
              : null;
          const visibleDataTools =
            selectedConnectorSection === 'all' || Boolean(normQuery)
              ? filteredDataTools
              : toolsByDomain.get(selectedConnectorSection) || [];
          const showGroupedDomains = selectedConnectorSection === 'all' && !normQuery;

          const domainDivisions: Array<{ key: DataDomainMeta['division']; label: string }> = [
            { key: 'assets', label: '资产与行情' },
            { key: 'research', label: '宏观、文档与另类' },
          ];

          const renderDataToolCard = (tool: (typeof allDataTools)[number]) => {
            const avail = resolveDataToolAvailability(tool.availability);
            const title = resolveDataToolTitle(tool);
            const desc = tool.doc?.summary || summarizeSkillCardDesc(tool.description);
            const callableNow = isToolCallableNow(tool);
            const primaryBinding =
              tool.sourceBindings?.find((b) => b.isPrimary) ||
              tool.sourceBindings?.find((b) => b.callable) ||
              tool.sourceBindings?.[0] ||
              null;
            const primarySourceName = primaryBinding
              ? resolveSourceDisplayName(primaryBinding.sourceId) || primaryBinding.sourceName
              : tool.doc?.providers?.[0]?.sourceId
                ? resolveSourceDisplayName(tool.doc.providers[0].sourceId)
                : '';
            const paramCount = (tool.doc?.parameters || []).filter((p) => p.name !== 'request_id').length;
            const openDetail = () => {
              if (props.busy) return;
              openToolDoc(tool.id);
            };
            return (
              <article
                key={tool.id}
                role="button"
                tabIndex={props.busy ? -1 : 0}
                className="capability-workspace-card rwb-skill-card"
                data-cap-tone={avail.tone}
                data-tool-detail={tool.id}
                onClick={openDetail}
                onKeyDown={(e) => {
                  if (!props.busy && (e.key === 'Enter' || e.key === ' ')) {
                    e.preventDefault();
                    openDetail();
                  }
                }}
              >
                <div className="rwb-skill-card-head">
                  <div className="rwb-skill-card-ident">
                    <h3 className="rwb-skill-card-title" data-tooltip={`${title} (${tool.id})`}>
                      {title}
                    </h3>
                  </div>
                  <div className="rwb-skill-card-status">
                    {!callableNow ? (
                      <span
                        className={`rwb-cap-status-dot is-${avail.tone}`}
                        data-tooltip={avail.label}
                        aria-label={avail.label}
                      />
                    ) : null}
                    <span className="rwb-skill-card-arrow" aria-hidden="true">
                      <ShellIcon name="arrowRight" />
                    </span>
                  </div>
                </div>
                <p className="rwb-skill-card-desc" data-tooltip={desc || undefined}>
                  {desc}
                </p>
                <div className="rwb-skill-card-meta">
                  <span className={`rwb-skill-card-meta-dot is-${callableNow ? 'success' : avail.tone}`} aria-hidden="true" />
                  <span>{callableNow ? '公开可调' : avail.label}</span>
                  {primarySourceName ? (
                    <>
                      <span className="rwb-skill-card-meta-sep" aria-hidden="true">/</span>
                      <span className="rwb-skill-card-meta-source">{primarySourceName}</span>
                    </>
                  ) : null}
                  {paramCount > 0 ? (
                    <>
                      <span className="rwb-skill-card-meta-sep" aria-hidden="true">/</span>
                      <span>{paramCount} 参</span>
                    </>
                  ) : null}
                </div>
              </article>
            );
          };

          const connectorActiveCount = isMcpTab ? filteredMcp.length : visibleDataTools.length;
          const connectorTotalCount = isMcpTab ? installedMcp.length : allDataTools.length;

          return (
            <div key="skills-connector-inventory" className="rwb-skills-split">
              <aside className="rwb-skills-rail" aria-label="数据接口与连接器分类">
                <div className="rwb-skills-rail-inner">
                  <div className="rwb-skills-rail-top">
                    <button
                      type="button"
                      className={`rwb-skills-rail-item rwb-skills-rail-all${isAllConnectorsTab ? ' is-active' : ''}`}
                      aria-pressed={isAllConnectorsTab}
                      data-rail-status="all"
                      onClick={() => {
                        setSelectedConnectorSection('all');
                        setConnectorStatusFilter('all');
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-label">全部数据接口</span>
                      </span>
                      <span className="rwb-skills-rail-count">{queryMatchedDataTools.length}</span>
                    </button>
                    <button
                      type="button"
                      className={`rwb-skills-rail-item${isPendingTab ? ' is-active' : ''}${pendingDataToolCount === 0 ? ' is-empty' : ''}`}
                      aria-pressed={isPendingTab}
                      data-rail-status="pending"
                      onClick={() => {
                        setSelectedConnectorSection('all');
                        setConnectorStatusFilter('pending');
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-label">待配置接口</span>
                      </span>
                      <span className="rwb-skills-rail-count">{pendingDataToolCount}</span>
                    </button>
                  </div>

                  <div className="rwb-skills-rail-divider" aria-hidden="true" />

                  {domainDivisions.map((sec) => {
                    const rowDomains = DATAHUB_DOMAINS_CATALOG.filter((d) => d.division === sec.key);
                    return (
                      <div key={sec.key} className="rwb-skills-rail-group">
                        <div className="rwb-skills-rail-head">{sec.label}</div>
                        {rowDomains.map((dom) => {
                          const count = domainCounts.get(dom.id) || 0;
                          const active = selectedConnectorSection === dom.id;
                          return (
                            <button
                              key={dom.id}
                              type="button"
                              className={`rwb-skills-rail-item${active ? ' is-active' : ''}${count === 0 ? ' is-empty' : ''}`}
                              aria-pressed={active}
                              onClick={() => {
                                setSelectedConnectorSection(dom.id);
                                setConnectorStatusFilter('all');
                              }}
                            >
                              <span className="rwb-skills-rail-item-main">
                                <span className="rwb-skills-rail-label">{dom.name}</span>
                              </span>
                              <span className="rwb-skills-rail-count">{count}</span>
                            </button>
                          );
                        })}
                      </div>
                    );
                  })}

                  <div className="rwb-skills-rail-divider" aria-hidden="true" />

                  <div className="rwb-skills-rail-group">
                    <div className="rwb-skills-rail-head">外部扩展</div>
                    <button
                      type="button"
                      className={`rwb-skills-rail-item${isMcpTab ? ' is-active' : ''}`}
                      aria-pressed={isMcpTab}
                      onClick={() => {
                        setSelectedConnectorSection('mcp');
                        setConnectorStatusFilter('all');
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-label">MCP 连接器</span>
                      </span>
                      <span className="rwb-skills-rail-count">{installedMcp.length}</span>
                    </button>
                  </div>
                </div>
              </aside>

              <div className="rwb-skills-main">
                <div className="rwb-skills-stage">
                  <div className="rwb-skills-pinned-head">
                    <header className="rwb-skills-hero">
                      <div className="rwb-skills-hero-copy">
                        <div className="rwb-skills-hero-heading">
                          <h1>
                            {isMcpTab
                              ? 'MCP 连接器'
                              : isPendingTab
                                ? '待配置接口'
                                : activeDomainMeta
                                  ? activeDomainMeta.name
                                  : '全部数据接口'}
                          </h1>
                          <span className="rwb-skills-hero-count" aria-label={`共 ${connectorActiveCount} 项`}>
                            {normQuery && connectorActiveCount !== connectorTotalCount
                              ? `${connectorActiveCount} / ${connectorTotalCount}`
                              : connectorActiveCount}
                          </span>
                        </div>
                      </div>

                      <div className="rwb-skills-hero-controls">
                        <div className="rwb-search-box rwb-skills-search">
                          <label className="sr-only" htmlFor="cap-search">
                            搜索数据接口或连接器
                          </label>
                          <ShellIcon name="search" />
                          <input
                            ref={searchInputRef}
                            id="cap-search"
                            data-cap-query=""
                            type="search"
                            aria-label="搜索数据接口或连接器"
                            value={queryDraft}
                            placeholder={isMcpTab ? '搜索 MCP…' : '搜索数据接口…'}
                            onCompositionStart={handleQueryCompositionStart}
                            onCompositionEnd={handleQueryCompositionEnd}
                            onChange={handleQueryChange}
                          />
                          {queryDraft ? (
                            <button
                              type="button"
                              className="rwb-skills-search-clear"
                              aria-label="清空搜索"
                              data-tooltip="清空"
                              onClick={() => {
                                setQueryDraft('');
                                props.onFilterChange?.({ query: '' });
                                searchInputRef.current?.focus();
                              }}
                            >
                              <ShellIcon name="close" />
                            </button>
                          ) : null}
                        </div>
                      </div>
                    </header>

                    {!isMcpTab &&
                    !(props.loading && !allDataTools.length) &&
                    visibleDataTools.length > 0 &&
                    connectorStatusFilter === 'pending' &&
                    unlockBySource.length > 0 ? (
                      <div className="rwb-connector-unlock-strip" role="status">
                        <span className="rwb-connector-unlock-label">补齐凭据解锁</span>
                        <div className="rwb-connector-unlock-items">
                          {unlockBySource.map((src) => (
                            <a
                              key={src.id}
                              className="rwb-connector-unlock-link"
                              href={sanitizeHref(`#/settings/data?connection=${encodeURIComponent(src.id)}`)}
                            >
                              {src.name} +{src.count}
                            </a>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>

                  {isMcpTab ? (
                    <section key="connector-stage-mcp" className="rwb-stage-animated" data-mcp-workbench="" aria-label="MCP 连接器">
                      {props.mcpMarketplace?.runtimeError ? (
                        <p className="rwb-muted-sm" role="status">
                          {props.mcpMarketplace.runtimeError}
                        </p>
                      ) : null}
                      {filteredMcp.length ? (
                        <div className="rwb-stack-sm">
                          {filteredMcp.map((inst) => (
                            <div key={inst.id} className="rwb-list-row">
                              <div>
                                <strong>{inst.serverName}</strong>
                                <p className="rwb-muted-sm">MCP · {inst.serverVersion}</p>
                              </div>
                              <div className="rwb-action-row">
                                <Badge tone={inst.active ? 'success' : 'neutral'} size="sm">
                                  {inst.runtimeStatus}
                                  {inst.active ? ' · 已启用' : ''}
                                </Badge>
                                <Button
                                  size="sm"
                                  data-mcp-server-detail=""
                                  data-registry-id={inst.registryId}
                                  data-server-name={inst.serverName}
                                  data-server-version={inst.serverVersion}
                                  onClick={() =>
                                    props.onOpenMCPServer?.({
                                      registryId: inst.registryId,
                                      serverName: inst.serverName,
                                      serverVersion: inst.serverVersion,
                                    })
                                  }
                                >
                                  管理
                                </Button>
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="rwb-connector-empty">
                          <p>{normQuery ? '未找到匹配的已安装 MCP' : '尚未安装外部 MCP 连接器'}</p>
                          <a
                            className="rwb-button rwb-skills-btn-primary"
                            data-variant="primary"
                            href={sanitizeHref('#/skills?kind=connector&view=market')}
                            onClick={(e) => {
                              if (props.onViewChange) {
                                e.preventDefault();
                                props.onViewChange('market');
                              }
                            }}
                          >
                            <ShellIcon name="plus" />
                            <span>浏览 MCP 市场</span>
                          </a>
                        </div>
                      )}
                    </section>
                  ) : props.loading && !allDataTools.length ? (
                    <StateView variant="loading" layout="cards" title="正在读取数据接口目录…" />
                  ) : visibleDataTools.length || (!isMcpTab && filteredExternalMcpTools.length && connectorStatusFilter !== 'pending') ? (
                    <div
                      key={`connector-stage-${selectedConnectorSection}-${connectorStatusFilter}`}
                      className="rwb-stage-animated"
                    >
                      {showGroupedDomains ? (
                        <div className="rwb-skills-section-list" data-mcp-workbench="">
                          {DATAHUB_DOMAINS_CATALOG.map((dom) => {
                            const items = toolsByDomain.get(dom.id) || [];
                            if (!items.length) return null;
                            return (
                              <section key={dom.id} className="rwb-skills-group-block">
                                <header className="rwb-skills-group-head">
                                  <div className="rwb-skills-group-title">
                                    <h2>{dom.name}</h2>
                                  </div>
                                  <span className="rwb-skills-group-count">{items.length}</span>
                                </header>
                                <div className="rwb-skills-grid rwb-skills-card-grid">
                                  {items.map((tool) => renderDataToolCard(tool))}
                                </div>
                              </section>
                            );
                          })}
                          {filteredExternalMcpTools.length > 0 && connectorStatusFilter !== 'pending' ? (
                            <section className="rwb-skills-group-block">
                              <header className="rwb-skills-group-head">
                                <div className="rwb-skills-group-title">
                                  <h2>外部 MCP 工具</h2>
                                </div>
                                <span className="rwb-skills-group-count">{filteredExternalMcpTools.length}</span>
                              </header>
                              <div className="rwb-skills-grid rwb-skills-card-grid">
                                {filteredExternalMcpTools.map((tool) => (
                                  <article
                                    key={tool.id}
                                    role="button"
                                    tabIndex={props.busy ? -1 : 0}
                                    className="capability-workspace-card rwb-skill-card"
                                    data-cap-tone="success"
                                    data-tool-detail={tool.id}
                                    onClick={() => {
                                      if (props.busy) return;
                                      openToolDoc(tool.id);
                                    }}
                                    onKeyDown={(e) => {
                                      if (!props.busy && (e.key === 'Enter' || e.key === ' ')) {
                                        e.preventDefault();
                                        openToolDoc(tool.id);
                                      }
                                    }}
                                  >
                                    <div className="rwb-skill-card-head">
                                      <div className="rwb-skill-card-ident">
                                        <h3 className="rwb-skill-card-title" data-tooltip={`${tool.name} (${tool.id})`}>
                                          {tool.name}
                                        </h3>
                                      </div>
                                      <div className="rwb-skill-card-status">
                                        <span className="rwb-skill-card-arrow" aria-hidden="true">
                                          <ShellIcon name="arrowRight" />
                                        </span>
                                      </div>
                                    </div>
                                    <p className="rwb-skill-card-desc" data-tooltip={tool.description || undefined}>
                                      {summarizeSkillCardDesc(tool.description || '外部 MCP 服务器提供的扩展工具')}
                                    </p>
                                    <div className="rwb-skill-card-meta">
                                      <span className="rwb-skill-card-meta-dot is-success" aria-hidden="true" />
                                      <span>外部 MCP</span>
                                    </div>
                                  </article>
                                ))}
                              </div>
                            </section>
                          ) : null}
                        </div>
                      ) : (
                        <div className="rwb-skills-grid rwb-skills-card-grid" data-mcp-workbench="">
                          {visibleDataTools.map((tool) => renderDataToolCard(tool))}
                        </div>
                      )}
                    </div>
                  ) : isPendingTab && !normQuery ? (
                    <StateView
                      title="全部数据接口均已就绪"
                      action={
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setSelectedConnectorSection('all');
                            setConnectorStatusFilter('all');
                          }}
                        >
                          查看全部数据接口
                        </Button>
                      }
                    >
                      <p>当前所有内置数据接口均已完成配置并可直接调用。</p>
                    </StateView>
                  ) : (
                    <StateView
                      title="暂无匹配的数据接口"
                      action={
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setQueryDraft('');
                            setSelectedConnectorSection('all');
                            setConnectorStatusFilter('all');
                            props.onFilterChange?.({ query: '' });
                          }}
                        >
                          重置筛选
                        </Button>
                      }
                    >
                      <p>换个关键词，或重置业务域与状态筛选查看全部接口。</p>
                    </StateView>
                  )}
                </div>
              </div>
            </div>
          );
        })() : showSkillCatalog ? (() => {
          const railEntries = props.catalogEntries || props.entries;
          const allSkillCount = railEntries.length;
          const mineSkillCount = railEntries.filter((entry) => entry.sourceKey === 'mine').length;
          const groupCounts = new Map<string, number>();
          const entriesByGroup = new Map<string, CapabilityWorkspaceEntry[]>();
          for (const g of INSTITUTE_GROUPS_CATALOG) {
            groupCounts.set(g.id, 0);
            entriesByGroup.set(g.id, []);
          }
          for (const entry of railEntries) {
            const gid = resolveEntryInstituteGroup(entry);
            groupCounts.set(gid, (groupCounts.get(gid) || 0) + 1);
          }
          for (const entry of props.entries) {
            const gid = resolveEntryInstituteGroup(entry);
            const bucket = entriesByGroup.get(gid);
            if (bucket) bucket.push(entry);
          }

          const isMineView = selectedInstituteGroup === 'all' && props.filters.source === 'mine';
          const isAllSkillsView = selectedInstituteGroup === 'all' && props.filters.source !== 'mine';
          const activeGroupMeta =
            selectedInstituteGroup !== 'all'
              ? INSTITUTE_GROUP_BY_ID.get(selectedInstituteGroup) || null
              : null;
          const activeQuery = (queryDraft || props.filters.query || '').trim();
          const hasSearchFilter = Boolean(
            activeQuery ||
              props.filters.category ||
              props.filters.source !== 'all' ||
              props.filters.status !== 'all',
          );
          const visibleEntries =
            selectedInstituteGroup === 'all' || Boolean(activeQuery)
              ? props.entries
              : entriesByGroup.get(selectedInstituteGroup) || [];
          const showGroupedSections = selectedInstituteGroup === 'all' && !hasSearchFilter;

          const divisionSections: Array<{ key: InstituteGroupMeta['division']; label: string }> = [
            { key: 'macro_5', label: '总量研究' },
            { key: 'industry_6', label: '产业研究' },
            { key: 'foundation', label: '底座与视角' },
          ];

          return (
            <div key="skills-catalog" className="rwb-skills-split">
              <aside className="rwb-skills-rail" aria-label="研究所 Agent 能力架构">
                <div className="rwb-skills-rail-inner">
                  <div className="rwb-skills-rail-top">
                    <button
                      type="button"
                      className={`rwb-skills-rail-item rwb-skills-rail-all${isAllSkillsView ? ' is-active' : ''}`}
                      aria-pressed={isAllSkillsView}
                      data-rail-source="all"
                      onClick={() => selectInstituteGroup('all')}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="grid" />
                        </span>
                        <span className="rwb-skills-rail-label">全部技能</span>
                      </span>
                      <span className="rwb-skills-rail-count">{allSkillCount}</span>
                    </button>
                    <button
                      type="button"
                      className={`rwb-skills-rail-item${isMineView ? ' is-active' : ''}${mineSkillCount === 0 ? ' is-empty' : ''}`}
                      aria-pressed={isMineView}
                      data-rail-source="mine"
                      onClick={() => {
                        setSelectedInstituteGroup('all');
                        props.onFilterChange?.({ source: 'mine', group: 'all' });
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="user" />
                        </span>
                        <span className="rwb-skills-rail-label">我的技能</span>
                      </span>
                      <span className="rwb-skills-rail-count">{mineSkillCount}</span>
                    </button>
                  </div>

                  <div className="rwb-skills-rail-divider" aria-hidden="true" />

                  {divisionSections.map((sec) => {
                    const rowGroups = INSTITUTE_GROUPS_CATALOG.filter((g) => g.division === sec.key);
                    return (
                      <div key={sec.key} className="rwb-skills-rail-group">
                        <div className="rwb-skills-rail-head">{sec.label}</div>
                        {rowGroups.map((group) => {
                          const count = groupCounts.get(group.id) || 0;
                          const active = selectedInstituteGroup === group.id;
                          return (
                            <button
                              key={group.id}
                              type="button"
                              className={`rwb-skills-rail-item${active ? ' is-active' : ''}${count === 0 ? ' is-empty' : ''}`}
                              aria-pressed={active}
                              title={group.description}
                              onClick={() => selectInstituteGroup(group.id)}
                            >
                              <span className="rwb-skills-rail-item-main">
                                <span className="rwb-skills-rail-label">{group.shortName}</span>
                              </span>
                              <span className="rwb-skills-rail-count">{count}</span>
                            </button>
                          );
                        })}
                      </div>
                    );
                  })}

                  <div className="rwb-skills-rail-foot">
                    <button
                      type="button"
                      className="rwb-skills-rail-item rwb-skills-rail-import"
                      data-cap-import=""
                      disabled={props.busy}
                      onClick={() => {
                        setImportModalError('');
                        setImportDragActive(false);
                        setImportClosing(false);
                        setImportModalOpen(true);
                      }}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="download" />
                        </span>
                        <span className="rwb-skills-rail-label">导入技能</span>
                      </span>
                    </button>
                  </div>
                </div>
              </aside>

              <div className="rwb-skills-main">
                <div className="rwb-skills-stage">
                  <div className="rwb-skills-pinned-head">
                    <header className="rwb-skills-hero">
                      <div className="rwb-skills-hero-copy">
                        <div className="rwb-skills-hero-heading">
                          <h1>
                            {isMineView ? '我的技能' : activeGroupMeta?.name ?? '全部技能'}
                          </h1>
                          <span
                            className="rwb-skills-hero-count"
                            aria-label={`共 ${visibleEntries.length} 项`}
                          >
                            {activeQuery && visibleEntries.length !== allSkillCount
                              ? `${visibleEntries.length} / ${allSkillCount}`
                              : visibleEntries.length}
                          </span>
                        </div>
                        {activeGroupMeta ? (
                          <p className="rwb-skills-hero-sub" data-tooltip={activeGroupMeta.description}>
                            {activeGroupMeta.description}
                          </p>
                        ) : null}
                      </div>

                      <div className="rwb-skills-hero-controls">
                        <div className="rwb-search-box rwb-skills-search">
                          <label className="sr-only" htmlFor="cap-search">
                            搜索 {KIND_LABELS[props.kind]}
                          </label>
                          <ShellIcon name="search" />
                          <input
                            ref={searchInputRef}
                            id="cap-search"
                            data-cap-query=""
                            type="search"
                            aria-label={`搜索 ${KIND_LABELS[props.kind]}`}
                            value={queryDraft}
                            placeholder="搜索技能…"
                            onCompositionStart={handleQueryCompositionStart}
                            onCompositionEnd={handleQueryCompositionEnd}
                            onChange={handleQueryChange}
                          />
                          {queryDraft ? (
                            <button
                              type="button"
                              className="rwb-skills-search-clear"
                              aria-label="清空搜索"
                              data-tooltip="清空"
                              onClick={() => {
                                setQueryDraft('');
                                props.onFilterChange?.({ query: '' });
                                searchInputRef.current?.focus();
                              }}
                            >
                              <ShellIcon name="close" />
                            </button>
                          ) : null}
                        </div>

                        <div className="rwb-skills-hero-actions">
                          <input
                            ref={fileInputRef}
                            id="cap-import-file"
                            type="file"
                            accept=".md,.zip"
                            hidden
                            onChange={(e) => {
                              handleImportSelectedFile(e.target.files?.[0]);
                              e.currentTarget.value = '';
                            }}
                          />
                        </div>

                        <div className="sr-only" aria-hidden="true">
                          <Select
                            data-cap-source=""
                            aria-label="来源"
                            value={props.filters.source}
                            onChange={(e) => props.onFilterChange?.({ source: e.target.value })}
                          >
                            <option value="all">全部来源</option>
                            <option value="builtin">内置</option>
                            <option value="mine">我的</option>
                          </Select>
                          <Select
                            data-cap-category=""
                            aria-label="分类"
                            value={props.filters.category}
                            onChange={(e) => props.onFilterChange?.({ category: e.target.value })}
                          >
                            <option value="">全部分类</option>
                            {(props.categories || []).map((cat) => (
                              <option key={cat} value={cat}>
                                {cat}
                              </option>
                            ))}
                          </Select>
                          <Select
                            data-cap-status=""
                            aria-label="状态"
                            value={props.filters.status}
                            onChange={(e) => props.onFilterChange?.({ status: e.target.value })}
                          >
                            <option value="all">全部状态</option>
                            <option value="published">已有发布版本</option>
                            <option value="available">当前可用</option>
                            <option value="unavailable">暂不可选</option>
                          </Select>
                        </div>
                      </div>
                    </header>

                    {showGroupedSections ? (() => {
                      const quickAccessSkills = props.entries
                        .filter((entry) => {
                          const rec = skillUsageMap[entry.id];
                          return Boolean(rec && (rec.pinned || Number(rec.lastUsedAt || 0) > 0));
                        })
                        .sort((a, b) => {
                          const ra = skillUsageMap[a.id] || {};
                          const rb = skillUsageMap[b.id] || {};
                          if (Boolean(ra.pinned) !== Boolean(rb.pinned)) return ra.pinned ? -1 : 1;
                          return Number(rb.lastUsedAt || 0) - Number(ra.lastUsedAt || 0);
                        })
                        .slice(0, 6);
                      if (!quickAccessSkills.length) return null;
                      return (
                        <div className="rwb-skill-quick-strip" aria-label="最近与常用技能">
                          <span className="rwb-skill-quick-label">常用</span>
                          <div className="rwb-skill-quick-list">
                            {quickAccessSkills.map((entry) => {
                              const pinned = Boolean(skillUsageMap[entry.id]?.pinned);
                              return (
                                <button
                                  key={`quick-${entry.id}`}
                                  type="button"
                                  className={`rwb-skill-quick-pill${pinned ? ' is-pinned' : ''}`}
                                  data-tooltip={pinned ? '已收藏' : undefined}
                                  onClick={() => !props.busy && props.onPreviewEntry?.(entry)}
                                >
                                  {pinned ? <span className="sr-only">已收藏</span> : null}
                                  <span>{entry.name.replace(/（.*）/, '')}</span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })() : null}
                  </div>

                  {props.loading && !props.entries.length ? (
                    <StateView variant="loading" layout="cards" title="正在读取技能目录…" />
                  ) : visibleEntries.length ? (
                    <div
                      key={`skill-stage-${selectedInstituteGroup}-${props.filters.source}`}
                      className="rwb-stage-animated"
                    >
                      {showGroupedSections ? (
                        <div className="rwb-skills-section-list">
                          {INSTITUTE_GROUPS_CATALOG.map((group) => {
                            const items = entriesByGroup.get(group.id) || [];
                            if (!items.length) return null;
                            return (
                              <section key={group.id} className="rwb-skills-group-block">
                                <header className="rwb-skills-group-head">
                                  <div className="rwb-skills-group-title">
                                    <h2>{group.name}</h2>
                                  </div>
                                  <span className="rwb-skills-group-count">{items.length}</span>
                                </header>
                                <div className="rwb-skills-grid rwb-skills-card-grid">
                                  {items.map((entry) => (
                                    <CapabilityCard
                                      onInvestor={openInvestor}
                                      key={`${entry.kind}:${entry.id}`}
                                      item={entry}
                                      busy={props.busy}
                                      pinned={Boolean(skillUsageMap[entry.id]?.pinned)}
                                      onTogglePin={toggleSkillPin}
                                      onPreview={props.onPreviewEntry}
                                      onUse={props.onUseEntry}
                                    />
                                  ))}
                                </div>
                              </section>
                            );
                          })}
                        </div>
                      ) : (
                        <div className="rwb-skills-grid rwb-skills-card-grid">
                          {visibleEntries.map((entry) => (
                            <CapabilityCard
                              onInvestor={openInvestor}
                              key={`${entry.kind}:${entry.id}`}
                              item={entry}
                              busy={props.busy}
                              pinned={Boolean(skillUsageMap[entry.id]?.pinned)}
                              onTogglePin={toggleSkillPin}
                              onPreview={props.onPreviewEntry}
                              onUse={props.onUseEntry}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (() => {
                    const isMineEmpty =
                      !activeGroupMeta && !activeQuery && props.filters.source === 'mine';
                    const emptyTitle = activeGroupMeta
                      ? `「${activeGroupMeta.name}」暂无专属技能`
                      : isMineEmpty
                        ? '还没有自定义技能'
                        : `暂无匹配的${KIND_LABELS[props.kind]}`;
                    const emptyCopy = activeGroupMeta?.division === 'industry_6'
                      ? '该组默认共用研究底座与大师视角，可在右上角导入行业专属技能包。'
                      : activeGroupMeta
                        ? '可在右上角导入专属技能包，或浏览公共研究底座。'
                        : isMineEmpty
                          ? '在右上角导入 .md 或 .zip 技能包，或在内置技能「管理」页复制定制。'
                          : '换个关键词，或重置筛选查看全部技能。';
                    const emptyAction = isMineEmpty ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={props.busy}
                        onClick={() => props.onFilterChange?.({ source: 'all' })}
                      >
                        查看全部技能
                      </Button>
                    ) : activeGroupMeta ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={props.busy}
                        onClick={() => selectInstituteGroup('all')}
                      >
                        查看全部技能
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={props.busy}
                        onClick={() => {
                          setQueryDraft('');
                          setSelectedInstituteGroup('all');
                          props.onFilterChange?.({
                            query: '',
                            source: 'all',
                            group: 'all',
                            category: '',
                            status: 'all',
                          });
                        }}
                      >
                        重置筛选
                      </Button>
                    );
                    return (
                      <StateView title={emptyTitle} action={emptyAction}>
                        <p>{emptyCopy}</p>
                      </StateView>
                    );
                  })()}
                </div>
              </div>
            </div>
          );
        })() : null}
      </div>

      {importModalOpen && typeof document !== 'undefined'
        ? createPortal(
            <div
              className={`rwb-editor-backdrop rwb-import-backdrop${importClosing ? ' is-closing' : ''}`}
              data-rwb-react-skills="true"
              onPointerDown={(event) => {
                if (event.button === 0 && event.target === event.currentTarget) {
                  requestCloseImportModal();
                }
              }}
            >
              <section
                className={`rwb-import-modal${importClosing ? ' is-closing' : ''}`}
                role="dialog"
                aria-modal="true"
                aria-labelledby="rwb-import-modal-title"
              >
                <header className="rwb-import-modal-head">
                  <h2 id="rwb-import-modal-title">导入技能</h2>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rwb-editor-close-btn"
                    data-cap-import-close=""
                    aria-label="关闭"
                    title="关闭 (Esc)"
                    onClick={requestCloseImportModal}
                  >
                    <ShellIcon name="close" />
                  </Button>
                </header>
                <div className="rwb-import-modal-body">
                  <div
                    role="button"
                    tabIndex={0}
                    className={`rwb-import-dropzone${importDragActive ? ' is-dragging' : ''}`}
                    onClick={() => fileInputRef.current?.click()}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        fileInputRef.current?.click();
                      }
                    }}
                    onDragEnter={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      setImportDragActive(true);
                    }}
                    onDragOver={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      if (!importDragActive) setImportDragActive(true);
                    }}
                    onDragLeave={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      if (event.currentTarget === event.target) {
                        setImportDragActive(false);
                      }
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      setImportDragActive(false);
                      const file = event.dataTransfer?.files?.[0];
                      handleImportSelectedFile(file);
                    }}
                  >
                    <span className="rwb-import-drop-icon" aria-hidden="true">
                      <ShellIcon name="shareUp" />
                    </span>
                    <strong className="rwb-import-drop-title">
                      {importDragActive ? '松开即可导入' : '拖入技能文件，或点击选择'}
                    </strong>
                    <p className="rwb-import-drop-desc">
                      支持 <code>SKILL.md</code> 单文件，或含 <code>SKILL.md</code> 的 <code>.zip</code> 包
                    </p>
                  </div>
                  {importModalError ? (
                    <p className="rwb-import-modal-error" role="alert">
                      {importModalError}
                    </p>
                  ) : null}
                  <p className="rwb-import-modal-foot">
                    导入后存为草稿，可在详情中检查并发布。
                  </p>
                </div>
              </section>
            </div>,
            document.body,
          )
        : null}

      {props.previewDialog ? (
        <SkillPreviewModal
          previewDialog={props.previewDialog}
          entries={props.entries}
          tools={props.tools}
          busy={props.busy}
          pinned={Boolean(skillUsageMap[props.previewDialog.id]?.pinned)}
          harnessHasPrimarySkill={harnessHasPrimarySkill}
          onClosePreview={props.onClosePreview}
          onUseEntry={props.onUseEntry}
          onPreviewEntry={props.onPreviewEntry}
          onManageEntry={props.onManageEntry}
          onCapabilityAction={props.onCapabilityAction}
          onCapabilityVersionAction={props.onCapabilityVersionAction}
          onTogglePin={toggleSkillPin}
          onOpenInvestor={openInvestor}
          onOpenToolDoc={openToolDoc}
        />
      ) : null}

      <ToolDocModal
        activeDataToolId={activeDataToolId}
        tools={props.tools}
        busy={props.busy}
        onClose={() => setActiveDataToolId(null)}
        onUseEntry={props.onUseEntry}
      />

      {props.mcpServerDialog ? (
        <MCPServerModal
          dialog={props.mcpServerDialog}
          onClose={() => props.onCloseMCPServer?.()}
          onInstallAction={props.onMCPInstallAction}
          onToolPolicySubmit={props.onMCPToolPolicySubmit}
        />
      ) : null}

      {showConnectorMarket ? <MCPMarketSection key="skills-connector-market" props={props} /> : null}

      {formOverlay}
    </section>
  );
}
