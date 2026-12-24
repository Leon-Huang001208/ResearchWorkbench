import type { FinGPTWorkspaceProps } from './workspace-types';
import type { ResearchPanelTabId } from './fingpt-m2-types';
import { useId, useLayoutEffect, useRef, useState } from 'react';
import { Badge } from './components';
import { ProviderIcon, ShellIcon } from './icons';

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
  const [wide, setWide] = useState(false);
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
  }, [selectedTab, opened, referenceHost, spaceOpen, wide]);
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
      setWide(false);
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
      data-wide={Boolean(referenceHost && wide)}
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
        {referenceHost && <button type="button" className="fg-space-wide"
          data-tooltip={wide ? '恢复分栏' : '放大面板'} aria-label={wide ? '恢复分栏' : '放大面板'} onClick={() => setWide(!wide)}>
          <ShellIcon name={wide ? 'minimize' : 'panelExpand'}/>
        </button>}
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
        <button type="button" className="rwb-topbar-nav-btn" aria-label="会话概览" data-tooltip="会话概览"
          popoverTarget={summaryId}><ShellIcon name="panelSummary"/></button>
        {m2FinGPT ? (() => {
          const lastMeta = terminal.desk?.turnMeta || terminal.messages.filter(m => m.role === 'assistant').at(-1)?.turnMeta;
          const pickerActive = study?.harnessPickerData?.active;
          const activeHarnessId = lastMeta?.harnessId || (pickerActive?.kind === 'external_harness' ? pickerActive.harnessId : '') || '';
          const activeHarnessName = lastMeta?.harnessName || (pickerActive?.kind === 'external_harness' ? pickerActive.harnessName : '') || (terminal.sessionFamily === 'builtin' ? '过渡内置' : '');
          const activeModelLabel = lastMeta?.model || (pickerActive?.kind === 'external_harness' ? pickerActive.modelLabel : '') || study?.sessionModel || terminal.model || '未选择';
          const activeEffort = lastMeta?.reasoningEffort || (pickerActive?.kind === 'external_harness' ? pickerActive.reasoningLabel : '') || '';
          const activeTransport = lastMeta?.transportUsed ? lastMeta.transportUsed.toUpperCase() : '';
          const durationLabel = typeof lastMeta?.durationMs === 'number' && Number.isFinite(lastMeta.durationMs)
            ? (lastMeta.durationMs < 1000 ? `${Math.round(lastMeta.durationMs)}ms` : `${(lastMeta.durationMs / 1000).toFixed(1)}s`)
            : '';
          const usage = lastMeta?.tokenUsage;
          const tokenLabel = usage && (typeof usage.inputTokens === 'number' || typeof usage.outputTokens === 'number')
            ? `${typeof usage.inputTokens === 'number' ? usage.inputTokens.toLocaleString('en-US') : '--'} / ${typeof usage.outputTokens === 'number' ? usage.outputTokens.toLocaleString('en-US') : '--'}`
            : usage && typeof usage.totalTokens === 'number'
              ? usage.totalTokens.toLocaleString('en-US')
              : '';
          const statusTone = terminal.runError || terminal.errorReading ? 'danger'
            : terminal.running ? 'info'
              : terminal.status === 'completed' ? 'success'
                : terminal.status === 'cancelled' ? 'warning'
                  : 'neutral';
          const inputCount = terminal.inputFiles?.length || 0;
          const artifactCount = terminal.artifactFiles?.length || 0;
          const fileTotal = (inputCount + artifactCount) || (terminal.workspaceFiles?.length || 0) || terminal.files.length;
          const activityTotal = (terminal.plan?.length || 0) + terminal.steps.length;
          const hasUserNote = Boolean(terminal.userNotes?.content?.trim());
          const aiNoteTotal = terminal.aiNotes?.length || 0;
          const noteBadge = hasUserNote && aiNoteTotal > 0 ? `已记 · ${aiNoteTotal}`
            : hasUserNote ? '已记'
              : aiNoteTotal > 0 ? String(aiNoteTotal) : '0';
          const quickTabs: ReadonlyArray<{ id: ResearchPanelTabId; label: string; icon: string; count: string }> = [
            { id: 'sources', label: '来源', icon: 'globe', count: String(terminal.sources.length) },
            { id: 'activity', label: '活动', icon: 'activity', count: String(activityTotal) },
            { id: 'files', label: '文件', icon: 'folder', count: String(fileTotal) },
            { id: 'notes', label: '笔记', icon: 'pencil', count: noteBadge },
          ];
          const jumpToTab = (tabId: ResearchPanelTabId) => {
            summary.current?.hidePopover?.();
            onOpenResearchTab?.(tabId);
            if (!spaceOpen) {
              summary.current?.parentElement?.querySelector<HTMLButtonElement>('.fg-space-toggle')?.click();
            }
          };
          return (
            <section popover="auto" ref={summary} id={summaryId} className="fg-overview fg-overview-m2" aria-label="会话概览">
              <div className="fg-overview-head">
                <strong>{study?.sessionTitle || terminal.messages.find(m => m.role === 'user')?.text || '新研究'}</strong>
                <Badge size="sm" tone={statusTone}>{status}</Badge>
              </div>
              <div className="fg-overview-harness">
                <div className="fg-overview-model-row">
                  <ProviderIcon id={activeHarnessId || '__builtin__'} size={16} />
                  <div className="fg-overview-model-copy">
                    <span className="fg-overview-model-name">
                      {[activeHarnessName, activeModelLabel].filter(Boolean).join(' · ')}
                    </span>
                    {(activeEffort || activeTransport) && (
                      <small className="fg-overview-model-sub">
                        {[activeEffort, activeTransport].filter(Boolean).join(' · ')}
                      </small>
                    )}
                  </div>
                </div>
                {(durationLabel || tokenLabel) && (
                  <div className="fg-overview-metrics">
                    {durationLabel && <span>耗时 <strong className="is-num">{durationLabel}</strong></span>}
                    {tokenLabel && <span>Token <strong className="is-num">{tokenLabel}</strong></span>}
                  </div>
                )}
              </div>
              <div className="fg-overview-tabs-block">
                <small className="fg-overview-section-label">研究空间</small>
                <div className="fg-overview-grid" role="group" aria-label="快速跳转研究空间">
                  {quickTabs.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className="fg-overview-tab-btn"
                      data-overview-tab={item.id}
                      onClick={() => jumpToTab(item.id)}
                    >
                      <ShellIcon name={item.icon} />
                      <span>{item.label}</span>
                      <small className="is-num">{item.count}</small>
                    </button>
                  ))}
                </div>
              </div>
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
        <button type="button" className="rwb-topbar-nav-btn fg-space-toggle" data-toggle-context=""
          aria-label="研究空间" data-tooltip="研究空间" aria-expanded={!!spaceOpen}><ShellIcon name="panelRight"/></button>
      </div>}
    </>
  );
}
