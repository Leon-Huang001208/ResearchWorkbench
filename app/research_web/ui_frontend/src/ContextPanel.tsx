import type { FinGPTWorkspaceProps } from './workspace-types';
import type {
  CollaborationBranchState,
  DeliveryChannelTarget,
  ResearchPanelTabId,
  ResearchTurnMeta,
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
  onOpenResearchTab?: (tab: ResearchPanelTabId, opts?: { turnId?: string; branchId?: string }) => void;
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

function formatCollabBranchMetrics(branch: CollaborationBranchState): string {
  const parts: string[] = [];
  if (typeof branch.stepCount === 'number' && branch.stepCount > 0) {
    parts.push(`${branch.stepCount} 步`);
  }
  const dur = formatInspectorDuration(branch.elapsedMs);
  if (dur) parts.push(dur);
  const tok = formatCompactTokens(extractUsageTotalTokens(branch.usage));
  if (tok) parts.push(tok);
  return parts.join(' · ');
}

function formatCollabBranchCompactTrail(branch: CollaborationBranchState): string {
  const st = (branch.status || 'pending').toLowerCase();
  if (st === 'running' || st === 'in_progress') return '工作中';
  if (st === 'pending' || st === 'queued') return '等待中';
  if (st === 'failed') return '失败';
  if (st === 'cancelled') return '已停止';
  return formatInspectorDuration(branch.elapsedMs) || '已完成';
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
  const totalSec = Math.round(sec);
  const m = Math.floor(totalSec / 60);
  const rem = totalSec % 60;
  return rem > 0 ? `${m}m ${rem}s` : `${m}m`;
}

function formatCompactTokens(totalTokens?: number | null): string {
  if (typeof totalTokens !== 'number' || !Number.isFinite(totalTokens) || totalTokens <= 0) return '';
  if (totalTokens >= 1_000_000) {
    const val = totalTokens >= 10_000_000 ? Math.round(totalTokens / 1_000_000) : Number((totalTokens / 1_000_000).toFixed(1));
    return `${val}M tok`;
  }
  if (totalTokens >= 1_000) {
    const val = totalTokens >= 100_000 ? Math.round(totalTokens / 1_000) : Number((totalTokens / 1_000).toFixed(1));
    return `${val}K tok`;
  }
  return `${Math.round(totalTokens)} tok`;
}

function extractUsageTotalTokens(usage?: ResearchTurnMeta['tokenUsage']): number {
  if (!usage) return 0;
  if (typeof usage.totalTokens === 'number' && Number.isFinite(usage.totalTokens) && usage.totalTokens > 0) {
    return usage.totalTokens;
  }
  const input = typeof usage.inputTokens === 'number' && Number.isFinite(usage.inputTokens) && usage.inputTokens > 0 ? usage.inputTokens : 0;
  const output = typeof usage.outputTokens === 'number' && Number.isFinite(usage.outputTokens) && usage.outputTokens > 0 ? usage.outputTokens : 0;
  return input + output;
}

function aggregateInspectorMetrics(rows: Array<{ round: number; meta: ResearchTurnMeta }>, running: boolean): string {
  if (running) return '工作中';
  let totalDurationMs = 0;
  let hasDuration = false;
  let totalTokens = 0;
  for (const { meta } of rows) {
    if (typeof meta.durationMs === 'number' && Number.isFinite(meta.durationMs) && meta.durationMs >= 0) {
      totalDurationMs += meta.durationMs;
      hasDuration = true;
    }
    const turnTok = extractUsageTotalTokens(meta.tokenUsage);
    if (turnTok > 0) {
      totalTokens += turnTok;
    } else if (meta.collaborationMeta?.branches?.length) {
      for (const b of meta.collaborationMeta.branches) {
        totalTokens += extractUsageTotalTokens(b.usage);
      }
    }
  }
  const parts = [
    hasDuration ? formatInspectorDuration(totalDurationMs) : '',
    totalTokens > 0 ? formatCompactTokens(totalTokens) : '',
  ].filter(Boolean);
  return parts.join(' · ');
}

function clearPanelNode(node: HTMLElement) {
  if (typeof node.replaceChildren === 'function') {
    node.replaceChildren();
    return;
  }
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

function mountParsedPanelHtml(node: HTMLElement, html: string) {
  clearPanelNode(node);
  if (!html || typeof document === 'undefined') return;
  if (typeof DOMParser !== 'undefined') {
    const parsed = new DOMParser().parseFromString(html, 'text/html');
    for (const child of Array.from(parsed.body.childNodes)) {
      node.appendChild(document.importNode ? document.importNode(child, true) : child);
    }
    return;
  }
  const range = typeof document.createRange === 'function' ? document.createRange() : null;
  if (range && typeof range.createContextualFragment === 'function') {
    node.appendChild(range.createContextualFragment(html));
    return;
  }
  const plain = html.replace(/<[^>]+>/g, '').trim();
  if (plain) node.appendChild(document.createTextNode(plain));
}

export function ContextPanel({
  spaceOpen, referenceHost, onOpenResearchTab, showLauncher,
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
  const [draftAsOf, setDraftAsOf] = useState('');
  const [deliveryChannels, setDeliveryChannels] = useState<DeliveryChannelTarget[]>([]);
  const [channelsLoaded, setChannelsLoaded] = useState(false);
  const [notifyEnabled, setNotifyEnabled] = useState(Boolean(terminal?.notifyOnComplete));
  const [notifyChannelIds, setNotifyChannelIds] = useState<string[]>(terminal?.notifyChannelIds || []);
  const [orgBusy, setOrgBusy] = useState(false);
  const [showAllSubagents, setShowAllSubagents] = useState(false);
  useEffect(() => {
    setShowAllSubagents(false);
  }, [study?.sessionId]);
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
  const [spaceWide, setSpaceWide] = useState(false);

  useEffect(() => {
    if (!spaceOpen && spaceWide) setSpaceWide(false);
  }, [spaceOpen, spaceWide]);

  useLayoutEffect(() => {
    const node = panelRef.current;
    if (!node) return;
    if (lastHtml.current?.node !== node || lastHtml.current.html !== panelHtml) {
      mountParsedPanelHtml(node, panelHtml);
      lastHtml.current = { node, html: panelHtml };
    }
  }, [panelHtml, references, selectedTab, launcher]);

  return (
    <>
    <aside
      className={`context-panel ${mobileOpen ? 'mobile-open' : ''}`.trim()}
      data-wide={referenceHost ? (spaceWide ? 'true' : 'false') : undefined}
      data-m2-space={m2FinGPT ? 'true' : undefined}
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
      {!m2FinGPT && <header className="context-header">
        {referenceHost ? <div className="fg-space-nav">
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
      </header>}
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
        <button type="button" className="rwb-topbar-nav-btn" aria-label="会话概览" data-tooltip="会话概览"
          popoverTarget={summaryId}
          onClick={() => {
            if (m2FinGPT && study?.sessionId && terminal.m3?.listLinkageTargets) {
              void terminal.m3
                .listLinkageTargets()
                .then((res) => {
                  const usable = (res.deliveryChannels || []).filter(
                    (ch) => ch.enabled !== false && ch.configured !== false,
                  );
                  setDeliveryChannels(usable);
                  setChannelsLoaded(true);
                })
                .catch(() => {
                  setChannelsLoaded(true);
                });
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
            lastMeta?.harnessName || (pickerActive?.kind === 'external_harness' ? pickerActive.harnessName : '') || '',
          );
          const activeModelLabel = lastMeta?.model || (pickerActive?.kind === 'external_harness' ? pickerActive.modelLabel : '') || study?.sessionModel || cleanHarnessDisplayName(terminal.model) || '未选择';

          const asOfValue = study?.researchAsOf || terminal.mountedCapabilities?.asOf || '';
          const pinnedSkills = (terminal.mountedCapabilities?.pinnedSkills || []).filter(
            (item, idx, arr) => arr.findIndex((x) => x.id === item.id) === idx,
          );
          const sid = study?.sessionId || '';
          const usableChannels = deliveryChannels.filter((ch) => ch.enabled !== false && ch.configured !== false);
          const showNotifyRow = Boolean(
            terminal.m2 &&
              sid &&
              (notifyEnabled ||
                (channelsLoaded
                  ? usableChannels.length > 0
                  : terminal.hasConfiguredDeliveryChannels === true)),
          );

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

          async function handleRemovePinnedSkill(skillId: string) {
            if (!terminal?.m2?.updateContext || !sid || orgBusy) return;
            const remaining = pinnedSkills.filter((sk) => sk.id !== skillId).map((sk) => sk.id);
            setOrgBusy(true);
            try {
              await terminal.m2.updateContext({ pinnedSkills: remaining });
              notifyToast('已移除固定技能');
            } finally {
              setOrgBusy(false);
            }
          }

          async function ensureChannelsLoaded(): Promise<DeliveryChannelTarget[]> {
            if (channelsLoaded) return usableChannels;
            if (!terminal?.m3?.listLinkageTargets) return [];
            try {
              const res = await terminal.m3.listLinkageTargets();
              const usable = (res.deliveryChannels || []).filter(
                (ch) => ch.enabled !== false && ch.configured !== false,
              );
              setDeliveryChannels(usable);
              setChannelsLoaded(true);
              return usable;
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
            : hasActiveSession && activeHarnessName
              ? [{
                  round: 1,
                  meta: {
                    harnessId: activeHarnessId,
                    harnessName: activeHarnessName,
                    model: activeModelLabel,
                    status: terminal.running ? 'running' : terminal.status || 'completed',
                    durationMs: lastMeta?.durationMs ?? null,
                    tokenUsage: lastMeta?.tokenUsage ?? null,
                  } as ResearchTurnMeta,
                }]
              : [];

          const summaryMetricsText = aggregateInspectorMetrics(turnRosterRows, Boolean(terminal.running));

          return (
            <section
              popover="auto"
              ref={summary}
              id={summaryId}
              className="fg-overview fg-overview-m2 fg-session-inspector"
              aria-label="会话概览"
              data-session-inspector="true"
              onToggle={(e) => {
                const state = (e as unknown as { newState?: string }).newState;
                if (state === 'closed' && editingAsOf) {
                  if (draftAsOf !== asOfValue) {
                    void handleAsOfUpdate(draftAsOf);
                  } else {
                    setEditingAsOf(false);
                  }
                }
              }}
            >
              {/* Section 1: Minimalist Core Config (Research As-Of + Conditional Complete Notification + Dynamic Pinned Skills) */}
              <div className="fg-inspector-section" data-inspector-block="config">
                {editingAsOf ? (
                  <div className="fg-inspector-row fg-inspector-row-edit" data-inspector-asof-editor="true">
                    <ShellIcon name="calendar" className="ui-icon fg-inspector-icon" />
                    <input
                      type="date"
                      className="fg-inspector-date-input"
                      aria-label="设定研究时点"
                      value={draftAsOf}
                      disabled={orgBusy}
                      onChange={(e) => setDraftAsOf(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          void handleAsOfUpdate(draftAsOf);
                        } else if (e.key === 'Escape') {
                          e.preventDefault();
                          setEditingAsOf(false);
                        }
                      }}
                    />
                    {(draftAsOf || asOfValue) && (
                      <button
                        type="button"
                        className="fg-inspector-inline-btn"
                        disabled={orgBusy}
                        onClick={() => {
                          setDraftAsOf('');
                          void handleAsOfUpdate('');
                        }}
                      >
                        清除
                      </button>
                    )}
                    <button
                      type="button"
                      className="fg-inspector-inline-btn"
                      disabled={orgBusy}
                      onClick={() => void handleAsOfUpdate(draftAsOf)}
                    >
                      完成
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="fg-inspector-row fg-inspector-row-action"
                    data-inspector-asof="true"
                    onClick={() => {
                      setDraftAsOf(asOfValue);
                      setEditingAsOf(true);
                    }}
                  >
                    <ShellIcon name="calendar" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main">
                      研究时点 · <span className="is-num">{asOfValue || '实时'}</span>
                    </span>
                    <span className="fg-inspector-row-trail">修改</span>
                  </button>
                )}

                {showNotifyRow && (
                  <>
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
                        {usableChannels.length > 0 ? (
                          <Select
                            aria-label="选择完成通知渠道"
                            className="fg-inspector-folder-select"
                            value={notifyChannelIds[0] || ''}
                            disabled={orgBusy}
                            onChange={(e) => void handleNotifyChannelSelect(e.target.value)}
                          >
                            <option value="">请选择交付渠道…</option>
                            {usableChannels.map((ch) => (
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
                  </>
                )}

                {pinnedSkills.length > 0 && (
                  <div className="fg-inspector-row fg-inspector-row-pinned-skills" data-inspector-pinned-skills="true">
                    <ShellIcon name="zap" className="ui-icon fg-inspector-icon" />
                    <span className="fg-inspector-row-main fg-inspector-pinned-list">
                      {pinnedSkills.map((sk) => (
                        <span key={sk.id} className="fg-inspector-pinned-pill" data-pinned-skill={sk.id}>
                          <span>{sk.name}</span>
                          {terminal.m2?.updateContext && sid && (
                            <button
                              type="button"
                              className="fg-inspector-pinned-remove"
                              aria-label={`移除固定技能 ${sk.name}`}
                              data-remove-pinned-skill={sk.id}
                              disabled={orgBusy}
                              onClick={() => void handleRemovePinnedSkill(sk.id)}
                            >
                              <ShellIcon name="close" />
                            </button>
                          )}
                        </span>
                      ))}
                    </span>
                  </div>
                )}
              </div>

              {/* Section 2: Turns & Multi-Harness Collaborator Roster (T3 Code 会话关系) */}
              {turnRosterRows.length > 0 && (() => {
                const totalCollaborators = turnRosterRows.reduce(
                  (acc, row) => acc + (row.meta.collaborationMeta?.branches?.length || 0),
                  0,
                );
                return (
                <div className="fg-inspector-section" data-inspector-block="turns">
                  <div className="fg-inspector-section-title">
                    <span className="fg-inspector-section-heading">
                      轮次与协作 · 共 {turnRosterRows.length} 轮{totalCollaborators > 0 ? ` · ${totalCollaborators} 协作者` : ''}
                    </span>
                    {summaryMetricsText && (
                      <span className="fg-inspector-section-metrics is-num" data-inspector-summary-metrics="true">
                        {summaryMetricsText}
                      </span>
                    )}
                  </div>
                  <div className="fg-inspector-turn-roster" data-inspector-turns="true">
                    {turnRosterRows.map(({ round, meta }) => {
                      const isTurnRunning = meta.status === 'running' || meta.status === 'in_progress';
                      const dur = !isTurnRunning ? formatInspectorDuration(meta.durationMs) : '';
                      const turnKind = meta.turnKind || (meta.crossReviewMeta ? 'cross_review' : meta.collaborationMeta?.enabled ? 'collaboration' : 'standard');
                      const isCrossReview = turnKind === 'cross_review';
                      const collabMeta = meta.collaborationMeta;
                      const dispatchMode = collabMeta?.dispatchMode || 'multi_harness';
                      const isSubagentCollab = Boolean(
                        collabMeta?.enabled &&
                        (dispatchMode === 'outline_parallel' || dispatchMode === 'dynamic_subagents'),
                      );
                      const isCollab = turnKind === 'collaboration' && Boolean(collabMeta?.branches?.length);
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
                      const branches = collabMeta?.branches || [];
                      const subagentTag = isSubagentCollab
                        ? `${dispatchMode === 'outline_parallel' ? '分章并行' : '子智能体'}${collabMeta?.maxConcurrency ? ` · 并发 ${collabMeta.maxConcurrency}` : ''}`
                        : '';
                      const showSynthInInspector = Boolean(
                        isSubagentCollab &&
                        (collabMeta?.stage === 'synthesis' || collabMeta?.stage === 'completed' || collabMeta?.synthesisStatus),
                      );
                      const synthStatus = (collabMeta?.synthesisStatus || (collabMeta?.stage === 'completed' ? 'completed' : 'running')).toLowerCase();
                      const synthDur = formatInspectorDuration(collabMeta?.lead?.elapsedMs);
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
                                : isSubagentCollab
                                  ? `第 ${round} 轮 · ${hName}`
                                  : isCollab
                                    ? `第 ${round} 轮 · ${hName}（主底座）`
                                    : `第 ${round} 轮 · ${hName}`}
                              {perspectiveShort && <small className="fg-inspector-turn-sub"> · {perspectiveShort}</small>}
                              {subagentTag && <small className="fg-inspector-turn-sub"> · {subagentTag}</small>}
                            </span>
                            <span className="fg-inspector-row-trail is-num" data-turn-status={meta.status || 'completed'}>
                              {trailText}
                            </span>
                          </div>
                          {branches.length > 0 && (() => {
                            const visibleBranches =
                              isSubagentCollab && !showAllSubagents && branches.length > 6
                                ? branches.slice(0, 6)
                                : branches;
                            const hiddenCount = branches.length - visibleBranches.length;
                            return (
                              <div className={isSubagentCollab ? 'fg-inspector-collab-roster' : 'fg-inspector-collab-group'} data-inspector-collab-track={isSubagentCollab ? 'true' : undefined}>
                                {visibleBranches.map((branch) => {
                                  const bName = cleanHarnessDisplayName(branch.harnessName || branch.agentLabel || branch.harnessId) || '协作者';
                                  const bRole = branch.role || branch.taskTitle || '';
                                  const bTitle = isSubagentCollab
                                    ? (branch.taskTitle || branch.agentLabel || bName)
                                    : bName;
                                  const metricsTip = isSubagentCollab ? formatCollabBranchMetrics(branch) : '';
                                  const fullTooltip = isSubagentCollab
                                    ? [bTitle, metricsTip, branch.status === 'failed' && branch.error ? `失败：${branch.error}` : ''].filter(Boolean).join(' · ')
                                    : undefined;
                                  const canInspect = Boolean(onOpenResearchTab && branch.collabBranchId);
                                  const handleInspectBranch = () => {
                                    if (!canInspect) return;
                                    summary.current?.hidePopover();
                                    onOpenResearchTab?.('activity', {
                                      turnId: meta.turnId,
                                      branchId: branch.collabBranchId,
                                    });
                                  };
                                  if (isSubagentCollab) {
                                    return (
                                      <button
                                        key={`${meta.turnId || round}-${branch.collabBranchId}`}
                                        type="button"
                                        className="fg-inspector-row fg-inspector-row-action fg-inspector-subagent-row"
                                        data-inspector-collaborator={branch.collabBranchId}
                                        data-collab-status={branch.status}
                                        data-tooltip={fullTooltip}
                                        disabled={!canInspect}
                                        onClick={handleInspectBranch}
                                      >
                                        <ProviderIcon id={branch.harnessId || hId} size={14} className="fg-inspector-icon" />
                                        <span className="fg-inspector-row-main">{bTitle}</span>
                                        <span
                                          className={`fg-inspector-row-trail is-num ${branch.status === 'failed' ? 'fg-inspector-trail-danger' : ''}`.trim()}
                                          data-collab-trail-status={branch.status}
                                        >
                                          {formatCollabBranchCompactTrail(branch)}
                                        </span>
                                      </button>
                                    );
                                  }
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
                                {hiddenCount > 0 && (
                                  <button
                                    type="button"
                                    className="fg-inspector-row fg-inspector-row-action fg-inspector-more-btn"
                                    onClick={() => setShowAllSubagents(true)}
                                  >
                                    <ShellIcon name="plus" className="ui-icon fg-inspector-icon" />
                                    <span className="fg-inspector-row-main">再显示 {hiddenCount} 个</span>
                                  </button>
                                )}
                                {showSynthInInspector && (
                                  <div className="fg-inspector-row fg-inspector-subagent-row is-synthesis" data-inspector-synthesis={synthStatus}>
                                    <ShellIcon name="layers" className="ui-icon fg-inspector-icon" />
                                    <span className="fg-inspector-row-main">
                                      {synthStatus === 'completed' ? '总智能体汇总' : synthStatus === 'failed' ? '汇总失败' : '总智能体汇总中'}
                                    </span>
                                    <span className="fg-inspector-row-trail is-num">
                                      {synthDur || (synthStatus === 'completed' ? '已完成' : '工作中')}
                                    </span>
                                  </div>
                                )}
                              </div>
                            );
                          })()}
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
        {spaceOpen && (
          <button
            type="button"
            className="rwb-topbar-nav-btn fg-space-maximize"
            data-space-maximize="true"
            aria-label={spaceWide ? '还原研究空间' : '最大化研究空间'}
            data-tooltip={spaceWide ? '还原研究空间' : '最大化研究空间'}
            aria-pressed={spaceWide}
            onClick={() => setSpaceWide((v) => !v)}
          >
            <ShellIcon name={spaceWide ? 'minimize' : 'maximize'} />
          </button>
        )}
        <button type="button" className="rwb-topbar-nav-btn fg-space-toggle" data-toggle-context=""
          aria-label="研究空间" data-tooltip="研究空间" aria-expanded={!!spaceOpen}><ShellIcon name="panelRight"/></button>
      </div>}
    </>
  );
}
