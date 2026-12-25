import type { FinGPTWorkspaceProps } from './workspace-types';
import type {
  CollaborationBranchState,
  DeliveryChannelTarget,
  ResearchPanelTabId,
  ResearchTurnMeta,
  SessionFolderItem,
} from './fingpt-m2-types';
import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Badge, notifyToast, Select, ToggleSwitch } from './components';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';

export type ContextTabId =
  | 'references'
  | 'workNotes'
  | 'activity'
  | 'plan'
  | 'evidence'
  | 'notes'
  | 'report'
  | 'datasets'
  | 'files';

const panelTools: Record<ContextTabId, [string, string]> = {
  references: ['globe', 'S'], activity: ['activity', 'A'], datasets: ['database', 'D'],
  files: ['folder', 'F'], evidence: ['listChecks', 'E'], plan: ['milestones', 'P'],
  workNotes: ['pencil', 'N'], notes: ['book', 'B'], report: ['document', 'R'],
};

export interface ContextPanelProps {
  study?: FinGPTWorkspaceProps;
  terminalTabs?: ContextTabId[];
  spaceOpen?: boolean;
  showLauncher?: boolean;
  referenceHost?: (node: HTMLDivElement | null) => void;
  onOpenResearchTab?: (tab: ResearchPanelTabId) => void;
  mobileOpen: boolean;
  badgeLabel: string;
  selectedTab: ContextTabId;
  panelHtml: string;
}

export const CONTEXT_TABS: ReadonlyArray<readonly [ContextTabId, string]> = [
  ['activity', '活动'],
  ['plan', '计划'],
  ['evidence', '证据'],
  ['notes', '笔记'],
  ['report', '报告'],
  ['datasets', '资料'],
  ['files', '文件'],
];

const MODE_LABELS: Record<string, string> = {
  quick: '快速问答',
  deep: '研究模式',
  agent: 'Agent 模式',
};

const COLLAB_BRANCH_STATUS_LABELS: Record<string, string> = {
  running: '工作中',
  in_progress: '工作中',
  pending: '等待中',
  queued: '等待中',
  completed: '已完成',
  done: '已完成',
  failed: '失败',
  cancelled: '已停止',
};

function collabStatusLabel(status?: string): string {
  const key = (status || 'pending').toLowerCase();
  return COLLAB_BRANCH_STATUS_LABELS[key] || status || '等待中';
}

function formatCollabBranchTrail(branch: CollaborationBranchState): string {
  const st = (branch.status || 'pending').toLowerCase();
  const stateLabel = collabStatusLabel(st);
  if (st === 'running' || st === 'in_progress' || st === 'pending' || st === 'queued') {
    return stateLabel;
  }
  const dur = formatInspectorDuration(branch.elapsedMs);
  return dur ? `${stateLabel} · ${dur}` : stateLabel;
}

function formatInspectorDuration(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const sec = ms / 1000;
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const m = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  return rem > 0 ? `${m}m ${rem}s` : `${m}m`;
}

function formatInspectorTokens(usage?: ResearchTurnMeta['tokenUsage']): { main: string; cacheRate: string } {
  if (!usage) return { main: '', cacheRate: '' };
  const input = typeof usage.inputTokens === 'number' && Number.isFinite(usage.inputTokens) ? usage.inputTokens : null;
  const output = typeof usage.outputTokens === 'number' && Number.isFinite(usage.outputTokens) ? usage.outputTokens : null;
  const total = typeof usage.totalTokens === 'number' && Number.isFinite(usage.totalTokens) ? usage.totalTokens : null;
  const cache = typeof usage.cacheReadTokens === 'number' && Number.isFinite(usage.cacheReadTokens) ? usage.cacheReadTokens : null;
  const fmt = (n: number) => n.toLocaleString('en-US');
  let main = '';
  if (input !== null || output !== null) {
    main = `${input !== null ? fmt(input) : '--'} / ${output !== null ? fmt(output) : '--'}`;
  } else if (total !== null) {
    main = fmt(total);
  }
  const cacheRate =
    cache !== null && cache > 0 && input !== null && input > 0
      ? `${Math.min(100, Math.round((cache / (input + cache)) * 100))}%`
      : cache !== null && cache > 0
        ? fmt(cache)
        : '';
  return { main, cacheRate };
}

export function ContextPanel({
  spaceOpen, referenceHost, onOpenResearchTab: _onOpenResearchTab, showLauncher,
  study, terminalTabs,
  mobileOpen,
  badgeLabel,
  selectedTab,
  panelHtml,
}: ContextPanelProps) {
  const summaryId = useId();
  const summary = useRef<HTMLElement>(null);
  const terminal = study?.terminal;
  const status = study?.loading ? '读取中' : terminal?.errorReading ? '读取失败' : terminal?.running ? '研究中' :
    terminal?.runError ? '研究失败' : terminal?.status === 'cancelled' ? '已停止' :
    terminal?.status === 'completed' ? '已完成' : study?.sessionId ? '已保存' : '新研究';
  const [choosing, setChoosing] = useState(false);
  const [editingAsOf, setEditingAsOf] = useState(false);
  const [inspectorFolders, setInspectorFolders] = useState<SessionFolderItem[]>([]);
  const [deliveryChannels, setDeliveryChannels] = useState<DeliveryChannelTarget[]>([]);
  const [channelsLoaded, setChannelsLoaded] = useState(false);
  const [notifyEnabled, setNotifyEnabled] = useState(Boolean(terminal?.notifyOnComplete));
  const [notifyChannelIds, setNotifyChannelIds] = useState<string[]>(terminal?.notifyChannelIds || []);
  const [orgBusy, setOrgBusy] = useState(false);
  const foldersLoadedSessionRef = useRef<string>('');
  const notifyKey = `${study?.sessionId || ''}:${Boolean(terminal?.notifyOnComplete)}:${(terminal?.notifyChannelIds || []).join(',')}`;
  useEffect(() => {
    setNotifyEnabled(Boolean(terminal?.notifyOnComplete));
    setNotifyChannelIds(terminal?.notifyChannelIds || []);
  }, [notifyKey]);
  const hasActiveSession = Boolean(
    terminal &&
      (study?.sessionId ||
        terminal.messages.length ||
        terminal.running ||
        terminal.steps.length ||
        terminal.runError ||
        terminal.errorReading ||
        terminal.status === 'cancelled'),
  );
  const launcher = referenceHost && showLauncher;
  const [opened, setOpened] = useState<ContextTabId[]>(['references']);
  const strip = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (launcher) {
      setOpened(previous => previous.length ? [] : previous);
      if (spaceOpen) trigger.current?.focus();
      return;
    }
    if (!referenceHost || spaceOpen === false) return;
    setOpened(previous => previous.includes(selectedTab) ? previous : [...previous, selectedTab]);
  }, [selectedTab, referenceHost, spaceOpen, launcher]);
  useLayoutEffect(() => {
    const row = strip.current;
    const active = row?.querySelector<HTMLElement>('.fg-current-panel')?.parentElement;
    if (!row || !active) return;
    if (active.offsetLeft < row.scrollLeft) row.scrollLeft = active.offsetLeft;
    else if (active.offsetLeft + active.offsetWidth > row.scrollLeft + row.clientWidth)
      row.scrollLeft = active.offsetLeft + active.offsetWidth - row.clientWidth;
  }, [selectedTab, opened, referenceHost, spaceOpen]);
  const picker = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const anchor = picker.current;
    const menu = anchor?.querySelector<HTMLElement>('.fg-panel-picker');
    const header = anchor?.closest?.('header');
    if (!choosing || !anchor || !menu || !header) return;
    const align = () => {
      const edge = header.getBoundingClientRect().right - anchor.getBoundingClientRect().left;
      menu.style.left = `${Math.min(0, edge - menu.offsetWidth - 8)}px`;
    };
    align();
    const observer = new ResizeObserver(align);
    observer.observe(header);
    return () => observer.disconnect();
  }, [choosing]);
  useLayoutEffect(() => {
    if (!spaceOpen) {
      setChoosing(false);
    }
  }, [spaceOpen]);
  useLayoutEffect(() => {
    if (!choosing) return;
    const dismiss = (event: Event) => {
      if (!picker.current?.contains(event.target as Node)) setChoosing(false);
    };
    document.addEventListener('pointerdown', dismiss, true);
    document.addEventListener('focusin', dismiss, true);
    return () => {
      document.removeEventListener('pointerdown', dismiss, true);
      document.removeEventListener('focusin', dismiss, true);
    };
  }, [choosing]);
  const m2FinGPT = Boolean(referenceHost && (study?.harnessesAllowed || terminal?.sessionFamily === 'external_harness'));
  const references = m2FinGPT || (!launcher && referenceHost && (selectedTab === 'references' || selectedTab === 'workNotes'));
  const tabs: typeof CONTEXT_TABS = referenceHost ? [
    ['references', '来源'],
    ...CONTEXT_TABS.filter(([id]) => !terminalTabs || terminalTabs.includes(id))
      .map(([id,label]) => [id, id === 'notes' ? '报告笔记' : label] as const),
    ...(terminalTabs?.includes('workNotes') ? [['workNotes', '工作笔记'] as const] : []),
  ] : CONTEXT_TABS;
  function selectTool() {
    setChoosing(false);
    trigger.current?.focus();
  }
  function toolButtons() {
    return tabs.map(([id,label]) => <button key={id} type="button" data-context-tab={id}
      data-key={panelTools[id][1]} aria-pressed={!launcher && id === selectedTab} onClick={selectTool}>
      <ShellIcon name={panelTools[id][0]}/>{label}
    </button>);
  }
  const visible = opened.filter(key => tabs.some(([tab]) => tab === key));
  function closePanel(id: ContextTabId) {
    const index = visible.indexOf(id);
    const next = visible[index + 1] ?? visible[index - 1];
    if (!next) return;
    const target = strip.current?.querySelector<HTMLButtonElement>(`[data-context-tab="${next}"]`);
    if (id === selectedTab) target?.click();
    setOpened(visible.filter(key => key !== id));
    target?.focus();
  }
  const panelRef = useRef<HTMLDivElement>(null);
  const lastHtml = useRef<{ node: HTMLDivElement; html: string } | null>(null);

  useLayoutEffect(() => {
    const node = panelRef.current;
    if (!node) return;
    if (lastHtml.current?.node !== node || lastHtml.current.html !== panelHtml) {
      node.innerHTML = panelHtml;
      lastHtml.current = { node, html: panelHtml };
    }
  }, [panelHtml, references, selectedTab, launcher]);

  return (
    <>
    <aside
      className={`context-panel ${mobileOpen ? 'mobile-open' : ''}`.trim()}
      data-wide={referenceHost ? 'false' : undefined}
      onKeyDown={event => {
        if ((!choosing && !launcher) || event.ctrlKey || event.altKey || event.metaKey || event.nativeEvent.isComposing) return;
        const match = tabs.find(([id]) => panelTools[id][1] === event.key.toUpperCase());
        if (match) {
          event.preventDefault();
          event.stopPropagation();
          picker.current?.querySelector<HTMLButtonElement>(`[data-context-tab="${match[0]}"]`)?.click();
        }
      }}
      aria-label="研究活动、资料与文件"
    >
      <header className="context-header">
        {m2FinGPT ? (
          <div className="fg-space-nav fg-space-nav-m2">
            <h2 className="fg-space-heading">研究空间</h2>
          </div>
        ) : referenceHost ? <div className="fg-space-nav">
          <div className="fg-open-panels" ref={strip} role="group" aria-label="已打开的面板">
            {!launcher && opened.map(id => {
              const tab = tabs.find(([key]) => key === id);
              if (!tab) return null;
              const label = tab[1];
              return <span key={id} className="fg-panel-tab">
                <button type="button" data-context-tab={id}
                  className={id === selectedTab ? 'fg-current-panel' : undefined}
                  aria-pressed={id === selectedTab}><ShellIcon name={panelTools[id][0]}/>{label}</button>
                <button type="button" data-close-panel={id} aria-label={`关闭${label}`}
                  data-toggle-context={visible.length === 1 ? 'empty' : undefined}
                  onClick={() => closePanel(id)}><ShellIcon name="close"/></button>
              </span>;
            })}
          </div>
          <div className="fg-panel-switch" ref={picker} onKeyDownCapture={event => {
            if (event.key === 'Escape' && choosing) {
              event.preventDefault();
              event.stopPropagation();
              setChoosing(false);
              trigger.current?.focus();
            }
            if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
            event.preventDefault();
            setChoosing(true);
            const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[data-context-tab]'));
            const index = buttons.indexOf(event.target as HTMLButtonElement);
            const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 :
              (index + (event.key === 'ArrowUp' ? (index < 0 ? 0 : -1) : 1) + buttons.length) % buttons.length;
            requestAnimationFrame(() => buttons[next]?.focus());
          }}>
            <button ref={trigger} type="button" aria-label="打开面板" title="打开面板"
              aria-expanded={choosing} onClick={() => setChoosing(!choosing)}><ShellIcon name="plus"/></button>
            {/* Keep targets mounted until the shell's delegated click handler has run. */}
            <section hidden={!choosing} className="fg-panel-picker" aria-label="打开面板">
              {toolButtons()}
            </section>
          </div>
        </div> : <div>
          <h2>研究空间</h2>
          {!referenceHost && <Badge size="sm" className="badge">
            {badgeLabel}
          </Badge>}
        </div>}
        <button
          type="button"
          className={referenceHost ? "context-close fg-space-close" : "icon-button context-close"}
          data-toggle-context=""
          data-tooltip="关闭研究空间" aria-label="关闭研究空间"
        >
          <ShellIcon name={referenceHost ? "panelRight" : "close"}/>
        </button>
      </header>
      {!referenceHost && tabs.length > 1 && <div className="context-tabs" role="tablist">
        {tabs.map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            className={`context-tab ${selectedTab === id ? 'active' : ''}`.trim()}
            aria-selected={selectedTab === id}
            data-context-tab={id}
          >
            {label}
          </button>
        ))}
      </div>}
      {!m2FinGPT && launcher ? <section className="fg-panel-launcher" aria-label="打开面板">
        <div><h3>打开面板</h3>{toolButtons()}</div>
      </section> : references ? <div key="references" className="fg-reference-host" ref={referenceHost} />
        : <div key={selectedTab} className="context-tab-panel" data-fg-view={referenceHost ? selectedTab : undefined} ref={panelRef} />}
    </aside>
      {terminal && <div className="fg-top-tools">
        {hasActiveSession && (
          <>
            <button type="button" className="rwb-topbar-nav-btn" aria-label="会话概览" data-tooltip="会话概览"
              popoverTarget={summaryId}
              onClick={() => {
                const sid = study?.sessionId || '';
                if (m2FinGPT && terminal.m2 && foldersLoadedSessionRef.current !== `${sid}:loaded`) {
                  foldersLoadedSessionRef.current = `${sid}:loaded`;
                  void terminal.m2.listFolders().then((items) => setInspectorFolders(items)).catch(() => {});
                }
              }}><ShellIcon name="panelSummary"/></button>
            {m2FinGPT ? (() => {
          const allTurnMetas: Array<{ round: number; meta: ResearchTurnMeta }> = [];
          const seenTurn = new Set<string>();
          for (const round of terminal.turns || []) {
            const key = String(round.turnId || round.id);
            if (round.turnMeta && !seenTurn.has(key)) {
              seenTurn.add(key);
              allTurnMetas.push({ round: round.roundNumber || allTurnMetas.length + 1, meta: round.turnMeta });
            }
          }
          if (!allTurnMetas.length) {
            for (const msg of terminal.messages) {
              if (msg.role === 'assistant' && msg.turnMeta) {
                const key = String(msg.turnMeta.turnId || msg.id);
                if (!seenTurn.has(key)) {
                  seenTurn.add(key);
                  allTurnMetas.push({ round: allTurnMetas.length + 1, meta: msg.turnMeta });
                }
              }
            }
          }
          const lastMeta = terminal.desk?.turnMeta || allTurnMetas.at(-1)?.meta;
          const pickerActive = study?.harnessPickerData?.active;
          const activeHarnessId = lastMeta?.harnessId || (pickerActive?.kind === 'external_harness' ? pickerActive.harnessId : '') || '';
          const activeHarnessName = cleanHarnessDisplayName(
            lastMeta?.harnessName || (pickerActive?.kind === 'external_harness' ? pickerActive.harnessName : '') || (terminal.sessionFamily === 'builtin' ? '过渡内置' : ''),
          );
          const activeModelLabel = lastMeta?.model || (pickerActive?.kind === 'external_harness' ? pickerActive.modelLabel : '') || study?.sessionModel || cleanHarnessDisplayName(terminal.model) || '未选择';
          const activeEffort = lastMeta?.reasoningEffort || (pickerActive?.kind === 'external_harness' ? pickerActive.reasoningLabel : '') || '';
          const activeTransport = lastMeta?.transportUsed ? lastMeta.transportUsed.toUpperCase() : '';
          const durationLabel = !terminal.running ? formatInspectorDuration(lastMeta?.durationMs) : '';
          const tokenInfo = !terminal.running ? formatInspectorTokens(lastMeta?.tokenUsage) : { main: '', cacheRate: '' };

          const modeKey = study?.researchDepth || terminal.lastMode || terminal.desk?.mode || 'quick';
          const modeLabel = MODE_LABELS[modeKey] || modeKey;
          const asOfValue = study?.researchAsOf || terminal.mountedCapabilities?.asOf || '';
          const mcpModules = terminal.mountedCapabilities?.mcpModules?.length
            ? terminal.mountedCapabilities.mcpModules.filter((m) => m.enabled)
            : [
                { id: 'datahub', label: 'DataHub', enabled: true },
                { id: 'pit', label: 'PIT', enabled: true },
                { id: 'knowledge', label: '知识库', enabled: true },
                { id: 'intel', label: '情报', enabled: true },
              ];
          const mountedSkills = [
            ...(terminal.mountedCapabilities?.pinnedSkills || []),
            ...(terminal.mountedCapabilities?.activeSkills || []),
          ].filter((item, idx, arr) => arr.findIndex((x) => x.id === item.id) === idx);

          const qs = terminal.qualitySummary;
          const datahubCount = qs?.datahubCount ?? terminal.sources.filter((s) => s.sourceKind === 'datahub').length;
          const webCount = qs?.webCount ?? terminal.sources.filter((s) => s.sourceKind === 'web').length;
          const docCount = qs?.documentCount ?? terminal.sources.filter((s) => s.sourceKind === 'document').length;
          const caliberParts = [
            datahubCount > 0 ? `DataHub ${datahubCount}` : '',
            webCount > 0 ? `网页 ${webCount}` : '',
            docCount > 0 ? `文档 ${docCount}` : '',
          ].filter(Boolean);
          const gaps = qs?.gaps || [];
          const org = terminal.organization || { pinned: false, archived: false, folderId: null };
          const sid = study?.sessionId || '';

          async function handleFolderChange(nextFolderId: string) {
            if (!terminal?.m2 || !sid || orgBusy) return;
            setOrgBusy(true);
            try {
              await terminal.m2.updateOrganization(sid, { folderId: nextFolderId || '' });
              notifyToast(nextFolderId ? '已更新专题归类' : '已移出专题');
            } finally {
              setOrgBusy(false);
            }
          }

          async function handleArchiveToggle() {
            if (!terminal?.m2 || !sid || orgBusy) return;
            setOrgBusy(true);
            try {
              await terminal.m2.updateOrganization(sid, { archived: !org.archived });
              notifyToast(org.archived ? '已恢复会话' : '已归档会话');
              summary.current?.hidePopover?.();
            } finally {
              setOrgBusy(false);
            }
          }

          async function handleAsOfUpdate(nextAsOf: string) {
            study?.onResearchAsOfChange?.(nextAsOf);
            if (terminal?.m2?.updateContext && sid) {
              setOrgBusy(true);
              try {
                await terminal.m2.updateContext(nextAsOf ? { asOf: nextAsOf } : { clearAsOf: true });
              } finally {
                setOrgBusy(false);
              }
            }
            setEditingAsOf(false);
          }

          async function ensureChannelsLoaded(): Promise<DeliveryChannelTarget[]> {
            if (channelsLoaded) return deliveryChannels;
            if (!terminal?.m3?.listLinkageTargets) return [];
            try {
              const res = await terminal.m3.listLinkageTargets();
              const enabledChs = (res.deliveryChannels || []).filter((ch) => ch.enabled !== false);
              setDeliveryChannels(enabledChs);
              setChannelsLoaded(true);
              return enabledChs;
            } catch {
              setChannelsLoaded(true);
              return [];
            }
          }

          async function handleNotifyToggle(nextEnabled: boolean) {
            if (!terminal?.m2?.updateContext || !sid || orgBusy) return;
            setOrgBusy(true);
            const prevEnabled = notifyEnabled;
            const prevChannels = notifyChannelIds;
            let nextChannels = notifyChannelIds;
            try {
              if (nextEnabled) {
                const available = await ensureChannelsLoaded();
                if (!nextChannels.length && available.length > 0) {
                  nextChannels = [available[0].id];
                }
              }
              setNotifyEnabled(nextEnabled);
              setNotifyChannelIds(nextChannels);
              await terminal.m2.updateContext({
                notifyOnComplete: nextEnabled,
                notifyChannelIds: nextEnabled ? nextChannels : [],
              });
              notifyToast(nextEnabled ? '已开启完成后推送通知' : '已关闭完成后推送通知');
            } catch {
              setNotifyEnabled(prevEnabled);
              setNotifyChannelIds(prevChannels);
            } finally {
              setOrgBusy(false);
            }
          }

          async function handleNotifyChannelSelect(channelId: string) {
            if (!terminal?.m2?.updateContext || !sid || orgBusy) return;
            const nextChannels = channelId ? [channelId] : [];
            setOrgBusy(true);
            setNotifyChannelIds(nextChannels);
            try {
              await terminal.m2.updateContext({
                notifyOnComplete: notifyEnabled,
                notifyChannelIds: nextChannels,
              });
            } finally {
              setOrgBusy(false);
            }
          }

          const turnRosterRows = allTurnMetas.length > 0
            ? allTurnMetas
            : activeHarnessName
              ? [{
                  round: 1,
                  meta: {
                    harnessId: activeHarnessId,
                    harnessName: activeHarnessName,
                    model: activeModelLabel,
                    status: terminal.running ? 'running' : terminal.status || 'completed',
                    durationMs: lastMeta?.durationMs ?? null,
                  } as ResearchTurnMeta,
                }]
              : [];

          const runtimeUsageText = terminal.running
            ? '工作中'
            : [
                durationLabel ? `耗时 ${durationLabel}` : '',
                tokenInfo.main ? `Token ${tokenInfo.main}` : '',
                tokenInfo.cacheRate ? `缓存 ${tokenInfo.cacheRate}` : '',
              ].filter(Boolean).join(' · ');

          return (
            <section popover="auto" ref={summary} id={summaryId} className="fg-overview fg-overview-m2 fg-session-inspector" aria-label="会话概览" data-session-inspector="true">
              {/* Section 1: Runtime & Session Controls (T3 Code flat icon rows) */}
              <div className="fg-inspector-section" data-inspector-block="engine">
                <div className="fg-inspector-row fg-inspector-row-head">
                  <ProviderIcon id={activeHarnessId || '__builtin__'} size={16} className="fg-inspector-icon" />
                  <span className="fg-inspector-row-main">
                    {[activeHarnessName, activeModelLabel].filter(Boolean).join(' · ')}
                  </span>
                  <span className="fg-inspector-row-trail">
                    {[activeEffort, activeTransport].filter(Boolean).join(' · ') || status}
                  </span>
                </div>

                {runtimeUsageText && (
                  <div className="fg-inspector-row" data-inspector-usage="true">
                    <ShellIcon name="clock" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main is-num">{runtimeUsageText}</span>
                    {modeLabel && <span className="fg-inspector-row-trail">{modeLabel}</span>}
                  </div>
                )}

                {editingAsOf ? (
                  <div className="fg-inspector-row fg-inspector-row-edit" data-inspector-asof-editor="true">
                    <ShellIcon name="calendar" className="ui-icon fg-inspector-icon" />
                    <input
                      type="date"
                      className="fg-inspector-date-input"
                      aria-label="设定研究时点"
                      value={asOfValue}
                      disabled={orgBusy}
                      onChange={(e) => void handleAsOfUpdate(e.target.value)}
                    />
                    {asOfValue && (
                      <button
                        type="button"
                        className="fg-inspector-inline-btn"
                        disabled={orgBusy}
                        onClick={() => void handleAsOfUpdate('')}
                      >
                        清除
                      </button>
                    )}
                    <button
                      type="button"
                      className="fg-inspector-inline-btn"
                      onClick={() => setEditingAsOf(false)}
                    >
                      完成
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="fg-inspector-row fg-inspector-row-action"
                    data-inspector-asof="true"
                    onClick={() => setEditingAsOf(true)}
                  >
                    <ShellIcon name="calendar" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main">
                      研究时点 · <span className="is-num">{asOfValue || '实时'}</span>
                    </span>
                    <span className="fg-inspector-row-trail">修改</span>
                  </button>
                )}

                {terminal.m2 && sid && (
                  <>
                    <label className="fg-inspector-row fg-inspector-row-select">
                      <ShellIcon name="folder" className="ui-icon fg-inspector-icon" />
                      <span className="fg-inspector-row-prefix">所属专题</span>
                      <Select
                        aria-label="专题归类"
                        className="fg-inspector-folder-select"
                        value={org.folderId || ''}
                        disabled={orgBusy}
                        onChange={(e) => void handleFolderChange(e.target.value)}
                      >
                        <option value="">未归类</option>
                        {inspectorFolders.map((f) => (
                          <option key={f.id} value={f.id}>{f.name}</option>
                        ))}
                      </Select>
                    </label>
                    <div className="fg-inspector-row fg-inspector-row-notify" data-inspector-notify="true">
                      <ShellIcon name="bell" className="ui-icon fg-inspector-icon" />
                      <span className="fg-inspector-row-main">完成通知</span>
                      <ToggleSwitch
                        label=""
                        aria-label="完成后推送通知"
                        checked={notifyEnabled}
                        disabled={orgBusy}
                        onChange={(e) => void handleNotifyToggle(e.target.checked)}
                      />
                    </div>
                    {notifyEnabled && (
                      <div className="fg-inspector-row fg-inspector-row-sub" data-inspector-notify-channel="true">
                        {deliveryChannels.length > 0 ? (
                          <Select
                            aria-label="选择完成通知渠道"
                            className="fg-inspector-folder-select"
                            value={notifyChannelIds[0] || ''}
                            disabled={orgBusy}
                            onChange={(e) => void handleNotifyChannelSelect(e.target.value)}
                          >
                            <option value="">请选择交付渠道…</option>
                            {deliveryChannels.map((ch) => (
                              <option key={ch.id} value={ch.id}>{ch.name}</option>
                            ))}
                          </Select>
                        ) : (
                          <span className="fg-inspector-row-trail">
                            暂无可用渠道，<a href="#/settings/channels">去配置</a>
                          </span>
                        )}
                      </div>
                    )}
                    <button
                      type="button"
                      className="fg-inspector-row fg-inspector-row-action"
                      disabled={orgBusy}
                      data-inspector-archive="true"
                      onClick={() => void handleArchiveToggle()}
                    >
                      <ShellIcon name="archive" className="ui-icon fg-inspector-icon" />
                      <span className="fg-inspector-row-main">{org.archived ? '取消归档会话' : '归档会话'}</span>
                    </button>
                  </>
                )}
              </div>

              {/* Section 2: Mounted Capabilities & Skills */}
              <div className="fg-inspector-section" data-inspector-block="context">
                {mcpModules.length > 0 && (
                  <div className="fg-inspector-row" data-inspector-mcp="true">
                    <ShellIcon name="database" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main">
                      工作台 MCP · {mcpModules.map((m) => m.label).join(' · ')}
                    </span>
                  </div>
                )}

                {mountedSkills.length > 0 ? (
                  <button
                    type="button"
                    className="fg-inspector-row fg-inspector-row-action"
                    data-inspector-skills="true"
                    onClick={() => {
                      summary.current?.hidePopover?.();
                      window.dispatchEvent(new CustomEvent('rwb:fingpt-open-skill-picker'));
                    }}
                  >
                    <ShellIcon name="zap" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main">
                      生效技能 · {mountedSkills.map((sk) => sk.name).join('、')}
                    </span>
                  </button>
                ) : (
                  <button
                    type="button"
                    className="fg-inspector-row fg-inspector-row-action"
                    data-inspector-add-skill="true"
                    onClick={() => {
                      summary.current?.hidePopover?.();
                      window.dispatchEvent(new CustomEvent('rwb:fingpt-open-skill-picker'));
                    }}
                  >
                    <ShellIcon name="zap" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main">+ 挂载投研技能</span>
                  </button>
                )}

                {caliberParts.length > 0 && (
                  <div className="fg-inspector-row" data-inspector-caliber="true">
                    <ShellIcon name="globe" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main is-num">
                      来源口径 · {caliberParts.join(' · ')}
                    </span>
                  </div>
                )}

                {gaps.length > 0 && (
                  <div className="fg-inspector-row fg-inspector-row-warn" role="status">
                    <ShellIcon name="warning" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main">{gaps.join('；')}</span>
                  </div>
                )}
              </div>

              {/* Section 3: Turns & Multi-Harness Collaborator Roster (T3 Code 会话关系 list) */}
              {turnRosterRows.length > 0 && (() => {
                const totalCollaborators = turnRosterRows.reduce(
                  (acc, row) => acc + (row.meta.collaborationMeta?.branches?.length || 0),
                  0,
                );
                return (
                <div className="fg-inspector-section" data-inspector-block="turns">
                  <div className="fg-inspector-section-title">
                    <span>轮次与协作</span>
                    <span className="is-num">
                      共 {turnRosterRows.length} 轮{totalCollaborators > 0 ? ` · ${totalCollaborators} 协作者` : ''}
                    </span>
                  </div>
                  <div className="fg-inspector-turn-roster" data-inspector-turns="true">
                    {turnRosterRows.map(({ round, meta }) => {
                      const isTurnRunning = meta.status === 'running' || meta.status === 'in_progress';
                      const dur = !isTurnRunning ? formatInspectorDuration(meta.durationMs) : '';
                      const turnKind = meta.turnKind || (meta.crossReviewMeta ? 'cross_review' : meta.collaborationMeta?.enabled ? 'collaboration' : 'standard');
                      const isCrossReview = turnKind === 'cross_review';
                      const isCollab = turnKind === 'collaboration' && Boolean(meta.collaborationMeta?.branches?.length);
                      const trailText = isTurnRunning
                        ? '工作中'
                        : dur || (meta.status === 'cancelled' ? '已停止' : meta.status === 'failed' ? '失败' : '已完成');
                      const hName = cleanHarnessDisplayName(
                        (isCrossReview ? meta.crossReviewMeta?.reviewerHarnessName : '') ||
                          meta.harnessName ||
                          meta.harnessId ||
                          '',
                      ) || '外置 Harness';
                      const hId = (isCrossReview ? meta.crossReviewMeta?.reviewerHarnessId : '') || meta.harnessId || '__builtin__';
                      const perspectiveShort = isCrossReview
                        ? meta.crossReviewMeta?.perspectiveLabel || '独立复核'
                        : '';
                      const branches = meta.collaborationMeta?.branches || [];
                      return (
                        <React.Fragment key={meta.turnId || round}>
                          <div
                            className="fg-inspector-row fg-inspector-turn-row"
                            data-inspector-turn-kind={turnKind}
                            data-inspector-turn-id={meta.turnId || String(round)}
                          >
                            <ProviderIcon id={hId} size={16} className="fg-inspector-icon" />
                            <span className="fg-inspector-row-main">
                              {isCrossReview
                                ? `独立复核 · ${hName}`
                                : isCollab
                                  ? `第 ${round} 轮 · ${hName}（主底座）`
                                  : `第 ${round} 轮 · ${hName}`}
                              {perspectiveShort && <small className="fg-inspector-turn-sub"> · {perspectiveShort}</small>}
                            </span>
                            <span className="fg-inspector-row-trail is-num" data-turn-status={meta.status || 'completed'}>
                              {trailText}
                            </span>
                          </div>
                          {branches.map((branch) => {
                            const bName = cleanHarnessDisplayName(branch.harnessName || branch.agentLabel || branch.harnessId) || '协作者';
                            const bRole = branch.role || branch.taskTitle || '';
                            return (
                              <div
                                key={`${meta.turnId || round}-${branch.collabBranchId}`}
                                className="fg-inspector-row fg-inspector-collab-row"
                                data-inspector-collaborator={branch.collabBranchId}
                                data-collab-status={branch.status}
                              >
                                <ProviderIcon id={branch.harnessId || '__builtin__'} size={14} className="fg-inspector-icon" />
                                <span className="fg-inspector-row-main">
                                  {bName}
                                  {bRole && <small className="fg-inspector-turn-sub"> · {bRole}</small>}
                                </span>
                                <span
                                  className={`fg-inspector-row-trail is-num ${branch.status === 'failed' ? 'fg-inspector-trail-danger' : ''}`.trim()}
                                  data-collab-trail-status={branch.status}
                                >
                                  {formatCollabBranchTrail(branch)}
                                </span>
                              </div>
                            );
                          })}
                        </React.Fragment>
                      );
                    })}
                  </div>
                </div>
                );
              })()}
            </section>
          );
        })() : (
          <section popover="auto" ref={summary} id={summaryId} className="fg-overview" aria-label="会话概览">
            <div>
              <strong>{study?.sessionTitle || terminal.messages.find(m => m.role === 'user')?.text || '新研究'}</strong>
              <span>研究状态<small>{status}</small></span>
              <span>模型<small>{study?.sessionModel || terminal.model || '未选择'}</small></span>
              {terminal.skillName && <span>技能<small>{terminal.skillName}</small></span>}
            </div>
            <div>
              <small>研究空间</small>
              {tabs.map(([id,label]) => <button key={id} type="button" data-context-tab={id}
                onClick={() => summary.current?.hidePopover()}>
                {label}{id === 'references' && <small>{terminal.sources.length}</small>}
                {id === 'files' && <small>{terminal.files.length}</small>}
              </button>)}
            </div>
          </section>
        )}
          </>
        )}
        <button type="button" className="rwb-topbar-nav-btn fg-space-toggle" data-toggle-context=""
          aria-label="研究空间" data-tooltip="研究空间" aria-expanded={!!spaceOpen}><ShellIcon name="panelRight"/></button>
      </div>}
    </>
  );
}
