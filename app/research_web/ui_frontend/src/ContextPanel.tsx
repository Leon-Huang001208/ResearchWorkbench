import { useLayoutEffect, useRef, useState } from 'react';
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
  spaceOpen?: boolean;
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
  spaceOpen, showingNotes, onShowSources, referenceHost,
  terminalTabs,
  mobileOpen,
  badgeLabel,
  selectedTab,
  panelHtml,
}: ContextPanelProps) {
  const [choosing, setChoosing] = useState(false);
  const [bottom, setBottom] = useState(false);
  const [wide, setWide] = useState(false);
  const [opened, setOpened] = useState<ContextTabId[]>(['references']);
  const strip = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!referenceHost) return;
    if (!opened.includes(selectedTab)) {
      setOpened(previous => [...previous, selectedTab]);
      return;
    }
    const row = strip.current;
    const active = row?.querySelector<HTMLElement>('.fg-current-panel');
    if (!row || !active) return;
    if (active.offsetLeft < row.scrollLeft) row.scrollLeft = active.offsetLeft;
    else if (active.offsetLeft + active.offsetWidth > row.scrollLeft + row.clientWidth)
      row.scrollLeft = active.offsetLeft + active.offsetWidth - row.clientWidth;
  }, [selectedTab, opened, referenceHost, spaceOpen, wide]);
  const picker = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (!spaceOpen) {
      setChoosing(false);
      setWide(false);
      setBottom(false);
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
      data-bottom={Boolean(referenceHost && bottom && !wide)}
      data-wide={Boolean(referenceHost && wide)}
      aria-label="研究活动、资料与文件"
    >
      <header className="context-header">
        {referenceHost ? <div className="fg-space-nav">
          <div className="fg-open-panels" ref={strip} role="group" aria-label="已打开的面板">
            {opened.map(id => {
              const tab = tabs.find(([key]) => key === id);
              if (!tab) return null;
              return <button key={id} type="button" data-context-tab={id}
                className={id === selectedTab ? 'fg-current-panel' : undefined}
                aria-pressed={id === selectedTab} onClick={onShowSources}>
                {id === 'references' && showingNotes ? '工作笔记' : tab[1]}
              </button>;
            })}
          </div>
          <div className="fg-panel-switch" ref={picker} onKeyDown={event => {
            if (event.key === 'Escape' && choosing) {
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
              {tabs.map(([id,label]) => <button key={id} type="button" data-context-tab={id}
                aria-pressed={id === selectedTab} onClick={() => {
                  setChoosing(false);
                  onShowSources?.();
                  trigger.current?.focus();
                }}>{label}</button>)}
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
        {referenceHost && <button type="button" className="fg-space-bottom" aria-pressed={bottom && !wide}
          aria-label={bottom && !wide ? '移回右侧' : '移到底部'} data-tooltip={bottom && !wide ? '移回右侧' : '移到底部'}
          onClick={() => { setBottom(wide || !bottom); setWide(false); }}>
          <ShellIcon name="panelBottom"/>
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
      {references ? <div key="references" className="fg-reference-host" ref={referenceHost} />
        : <div key="context" className="context-tab-panel" ref={panelRef} />}
    </aside>
  );
}
