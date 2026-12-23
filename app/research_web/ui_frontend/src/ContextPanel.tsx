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

export function ContextPanel({
  showingNotes, onShowSources, referenceHost,
  terminalTabs,
  mobileOpen,
  badgeLabel,
  selectedTab,
  panelHtml,
}: ContextPanelProps) {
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
  }, [panelHtml, references]);

  return (
    <aside
      className={`context-panel ${mobileOpen ? 'mobile-open' : ''}`.trim()}
      aria-label="研究活动、资料与文件"
    >
      <header className="context-header">
        {referenceHost ? <div className="fg-space-nav">
          <button type="button" data-context-tab="references" aria-pressed={references && !showingNotes} onClick={onShowSources}>来源</button>
          {tabs.length>1 && <details key={selectedTab} onBlur={event=>{
            if(!event.currentTarget.contains(event.relatedTarget))event.currentTarget.open=false;
          }} onKeyDown={event=>{
            if(event.key==='Escape'){
              event.currentTarget.open=false;
              event.currentTarget.querySelector('summary')?.focus();
            }
          }}>
            <summary aria-label="切换研究面板">{references?'更多':tabs.find(([id])=>id===selectedTab)?.[1]}<ShellIcon name="chevronDown"/></summary>
            <div>{tabs.slice(1).map(([id,label])=><button type="button" key={id} data-context-tab={id}
              aria-pressed={selectedTab===id} onClick={event=>event.currentTarget.closest('details')?.removeAttribute('open')}>{label}</button>)}</div>
          </details>}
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
      {references ? <div key="references" className="fg-reference-host" ref={referenceHost} />
        : <div key="context" className="context-tab-panel" ref={panelRef} />}
    </aside>
  );
}
