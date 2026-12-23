import { useLayoutEffect, useRef } from 'react';
import { Badge } from './components';
import { ShellIcon } from './icons';

export type ContextTabId =
  | 'references'
  | 'activity'
  | 'plan'
  | 'evidence'
  | 'notes'
  | 'report'
  | 'datasets'
  | 'files';

export interface ContextPanelProps {
  terminalTabs?: ContextTabId[];
  choosingPanel?: boolean;
  onChoosePanel?: () => void;
  showingNotes?: boolean;
  onShowSources?: () => void;
  referenceHost?: (node: HTMLDivElement | null) => void;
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

const panelIcons: Record<ContextTabId, string> = {
  references: 'book', activity: 'activity', plan: 'listChecks', evidence: 'bookmark',
  notes: 'pencil', report: 'document', datasets: 'database', files: 'folder',
};

export function ContextPanel({
  choosingPanel, onChoosePanel, showingNotes, onShowSources, referenceHost,
  terminalTabs,
  mobileOpen,
  badgeLabel,
  selectedTab,
  panelHtml,
}: ContextPanelProps) {
  const choosing = Boolean(referenceHost && choosingPanel);
  const references = referenceHost && selectedTab === 'references';
  const tabs: typeof CONTEXT_TABS = referenceHost ? [
    ['references', '来源'],
    ...CONTEXT_TABS.filter(([id]) => !terminalTabs || terminalTabs.includes(id)),
  ] : CONTEXT_TABS;
  const panelRef = useRef<HTMLDivElement>(null);
  const lastHtml = useRef<{ node: HTMLDivElement; html: string } | null>(null);

  useLayoutEffect(() => {
    const node = panelRef.current;
    if (!node) return;
    if (lastHtml.current?.node !== node || lastHtml.current.html !== panelHtml) {
      node.innerHTML = panelHtml;
      lastHtml.current = { node, html: panelHtml };
    }
  }, [panelHtml, references, choosing]);

  return (
    <aside
      className={`context-panel ${mobileOpen ? 'mobile-open' : ''}`.trim()}
      aria-label="研究活动、资料与文件"
    >
      <header className="context-header">
        {referenceHost ? <div className="fg-space-nav">
          {!choosing && <>
            <button type="button" data-context-tab="references" aria-pressed={references && !showingNotes} onClick={onShowSources}><ShellIcon name="book"/>来源</button>
            {!references && <span>{tabs.find(([id])=>id===selectedTab)?.[1]}</span>}
            <button type="button" aria-label="打开面板" title="打开面板" onClick={onChoosePanel}><ShellIcon name="plus"/></button>
          </>}
        </div> : <div>
          <h2>研究空间</h2>
          {!referenceHost && <Badge size="sm" className="badge">
            {badgeLabel}
          </Badge>}
        </div>}
        <button
          type="button"
          className="icon-button context-close"
          data-toggle-context=""
          aria-label="关闭研究空间"
        >
          <ShellIcon name="close" />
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
      {/* Keep the clicked button mounted through the shell’s delegated click handler. */}
      {referenceHost && <section hidden={!choosing} className="fg-panel-picker" aria-label="打开面板">
        <h2>打开面板</h2>
        {tabs.map(([id,label]) => <button key={id} type="button" data-context-tab={id} onClick={onShowSources}>
          <ShellIcon name={panelIcons[id]}/>{label}
        </button>)}
      </section>}
      {choosing ? null : references ? <div key="references" className="fg-reference-host" ref={referenceHost} />
        : <div key="context" className="context-tab-panel" ref={panelRef} />}
    </aside>
  );
}
