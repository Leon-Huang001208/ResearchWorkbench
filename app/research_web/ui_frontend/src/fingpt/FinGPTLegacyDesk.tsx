import React from 'react';
import { Button, Select } from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import { labels, researchModes, sourceNumber, studyStatus, timeOf } from './fingpt-helpers';
import { FinGPTMarkdown, NoteFile, SourceCard, WorkspaceFileRow } from './FinGPTMarkdown';
import type { Answer, Note, ResearchRound, Source, Step, Study, TerminalModel, WorkspaceFile } from './fingpt-types';

export function FinGPTLegacyHistory({
  studies,
  historyLoading,
  currentSessionId,
  historyQuery,
  historyFilter,
  activeCollapsed,
  onChangeQuery,
  onChangeFilter,
  onToggleActiveCollapsed,
  onStartNew,
  onSelectStudy,
  onManageStudy,
}: {
  studies: Study[];
  historyLoading: boolean;
  currentSessionId?: string;
  historyQuery: string;
  historyFilter: string;
  activeCollapsed: boolean;
  onChangeQuery: (q: string) => void;
  onChangeFilter: (f: string) => void;
  onToggleActiveCollapsed: () => void;
  onStartNew: () => void;
  onSelectStudy: () => void;
  onManageStudy: (item: Study) => void;
}) {
  const historyTerm = historyQuery.trim().toLowerCase();
  const visibleStudies = studies.filter(
    (x) =>
      (historyFilter === 'all' || x.running === (historyFilter === 'active')) &&
      (x.title || '未命名研究').toLowerCase().includes(historyTerm),
  );

  return (
    <div className="fg-tasks">
      <div className="fg-create">
        <label className="fg-search">
          <ShellIcon name="search" />
          <input
            type="search"
            aria-label="搜索研究标题"
            placeholder="搜索"
            value={historyQuery}
            onChange={(e) => onChangeQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape' && historyQuery) {
                e.stopPropagation();
                onChangeQuery('');
              }
            }}
          />
        </label>
        <div
          className="fg-history-filter"
          data-active={historyFilter !== 'all'}
          data-tooltip={historyFilter === 'all' ? '筛选研究' : historyFilter === 'active' ? '正在研究' : '历史研究'}
        >
          <ShellIcon name="listFilter" />
          <Select aria-label="筛选研究" value={historyFilter} onChange={(e) => onChangeFilter(e.target.value)}>
            <option value="all">全部研究</option>
            <option value="active">正在研究</option>
            <option value="past">历史研究</option>
          </Select>
        </div>
        <Button variant="ghost" aria-label="新建研究" data-tooltip="新建研究" onClick={onStartNew}>
          <ShellIcon name="edit" />
        </Button>
      </div>
      <div className="fg-history-list">
        {!visibleStudies.length &&
          (historyLoading ? (
            <p role="status">正在加载…</p>
          ) : (
            <p>{historyTerm || historyFilter !== 'all' ? '无匹配记录' : '暂无研究记录'}</p>
          ))}
        {[true, false].map((runningGroup) => {
          const group = runningGroup ? 'active' : 'past';
          const items = visibleStudies.filter((x) => x.running === runningGroup);
          if (!items.length) return null;
          const expanded = !runningGroup || !!historyTerm || !activeCollapsed;
          return (
            <section key={group}>
              {runningGroup && (
                <header>
                  <button
                    type="button"
                    aria-expanded={expanded}
                    disabled={!!historyTerm}
                    onClick={onToggleActiveCollapsed}
                  >
                    正在研究<span className="is-num">{items.length}</span>
                  </button>
                </header>
              )}
              {expanded &&
                items.map((item) => (
                  <div className="fg-study" key={item.id} data-selected={item.id === currentSessionId}>
                    <a
                      href={item.href}
                      aria-current={item.id === currentSessionId ? 'page' : undefined}
                      data-tooltip={item.title}
                      onClick={onSelectStudy}
                    >
                      <span className="fg-history-title">
                        <strong>{item.title || '未命名研究'}</strong>
                        {item.running ? (
                          <small>{item.progress !== undefined ? item.progress + '%' : studyStatus(item.status) || '运行中'}</small>
                        ) : (
                          <time>{timeOf(item.time)}</time>
                        )}
                      </span>
                      <small className="fg-history-meta">
                        <span>{researchModes.find((x) => x.value === item.mode)?.label}</span>
                        {item.model && (
                          <span className="fg-history-model" data-tooltip={item.model}>
                            {item.model}
                          </span>
                        )}
                        {item.running ? <time>{timeOf(item.time)}</time> : <span>{studyStatus(item.status)}</span>}
                      </small>
                    </a>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label="管理研究"
                      data-tooltip="管理研究"
                      onClick={() => onManageStudy(item)}
                    >
                      <ShellIcon name="more" />
                    </Button>
                  </div>
                ))}
            </section>
          );
        })}
      </div>
    </div>
  );
}

export function FinGPTLegacyDesk({
  t,
  sessionId,
  record,
  currentRound,
  sharedDesk,
  agent,
  workspace,
  running,
  refs,
  sourceDetails,
  referenceGroups,
  workspaceFiles,
  fileItems,
  notes,
  tasks,
  deskSteps,
  visibleNotes,
  hasWorkNotes,
  taskText,
  noteReport,
  showWriting,
  focus,
  pinned,
  deskAway,
  deskScrollRef,
  deskTouchStartYRef,
  onClose,
  onSwitchWorkspace,
  onReleaseAutoFollow,
  onDeskScroll,
  onScrollToBottom,
  onOpenSource,
}: {
  t: TerminalModel;
  sessionId?: string;
  record?: Answer;
  currentRound?: ResearchRound;
  sharedDesk: boolean;
  agent: boolean;
  workspace: string;
  running: boolean;
  refs: Source[];
  sourceDetails: Map<number, string>;
  referenceGroups: { name: string; kind: string; items: Source[] }[];
  workspaceFiles: WorkspaceFile[];
  fileItems: { url: string; name: string }[];
  notes: Note[];
  tasks: Step[];
  deskSteps: Step[];
  visibleNotes: number;
  hasWorkNotes: boolean;
  taskText: string;
  noteReport: string;
  showWriting: boolean;
  focus: number;
  pinned?: number;
  deskAway: boolean;
  deskScrollRef: React.RefObject<HTMLDivElement | null>;
  deskTouchStartYRef: React.MutableRefObject<number>;
  onClose: () => void;
  onSwitchWorkspace: (next: string) => void;
  onReleaseAutoFollow: () => void;
  onDeskScroll: (el: HTMLDivElement) => void;
  onScrollToBottom: () => void;
  onOpenSource: (n: number, turnId?: number) => void;
}) {
  return (
    <div className="fg-desk-content" key={[sessionId, record?.sessionId, record?.question, currentRound?.id].join(':')}>
      {!sharedDesk && (
        <div className="fg-row fg-desk-title">
          <strong>{agent ? 'Agent 工作空间' : '参考文件'}</strong>
          <Button size="sm" variant="ghost" aria-label="关闭工作台" data-tooltip="关闭工作台" onClick={onClose}>
            <ShellIcon name="close" />
          </Button>
        </div>
      )}
      {(hasWorkNotes || sharedDesk) && (
        <div className="fg-row fg-ref-tools">
          <span>
            {workspace === 'refs' ? '引用来源' : '工作笔记'}{' '}
            <span className="count">{workspace === 'refs' ? refs.length : visibleNotes}</span>
          </span>
          {!sharedDesk && hasWorkNotes && (
            <Button size="sm" variant="ghost" onClick={() => onSwitchWorkspace(workspace === 'refs' ? 'notes' : 'refs')}>
              {workspace === 'refs' ? '工作笔记' : '返回来源'}
            </Button>
          )}
        </div>
      )}
      <div
        className="fg-desk-scroll"
        key={workspace}
        ref={deskScrollRef}
        onWheel={(e) => {
          if (e.deltaY < 0) onReleaseAutoFollow();
        }}
        onTouchStart={(e) => {
          deskTouchStartYRef.current = e.touches?.[0]?.clientY ?? 0;
        }}
        onTouchMove={(e) => {
          const curY = e.touches?.[0]?.clientY;
          if (curY === undefined || curY > deskTouchStartYRef.current) onReleaseAutoFollow();
        }}
        onScroll={(e) => onDeskScroll(e.currentTarget)}
      >
        {workspace === 'refs' || (!sharedDesk && !hasWorkNotes) ? (
          <>
            {refs.length === 0 && !fileItems.length && !workspaceFiles.length && (
              <p className="fg-empty">{running ? '正在收集资料…' : '本轮暂无参考文件'}</p>
            )}
            {referenceGroups
              .filter((group) => group.items.length)
              .map((group, i) => (
                <div key={i} className="fg-group">
                  <div className="fg-query">
                    <ShellIcon name="search" />
                    <span>{group.name}</span>
                    {group.kind && <b>{group.kind}</b>}
                  </div>
                  <ol className="fg-sources">
                    {group.items.map((item) => {
                      const n = sourceNumber(item, refs.indexOf(item));
                      return (
                        <SourceCard
                          key={[record?.sessionId || sessionId, record?.question, currentRound?.id, item.datasetId, item.id].join('/')}
                          detail={sourceDetails.get(n)}
                          historyId={record?.sessionId}
                          item={item}
                          n={n}
                          focused={focus === n}
                          t={t}
                        />
                      );
                    })}
                  </ol>
                </div>
              ))}
            {!!workspaceFiles.length && (
              <section className="fg-workspace-files" aria-label="会话工作区文件">
                <div className="fg-query">
                  <ShellIcon name="folder" />
                  <span>工作区文件</span>
                  <span className="count">{workspaceFiles.length}</span>
                </div>
                <ul>
                  {workspaceFiles.map((f) => (
                    <WorkspaceFileRow key={f.path} file={f} />
                  ))}
                </ul>
              </section>
            )}
            {!!fileItems.length && (
              <details className="fg-source-detail">
                <summary>会话文件 {fileItems.length}</summary>
                {fileItems.map((f) => (
                  <a className="fg-row fg-file" key={f.url} href={sanitizeHref(f.url)} download>
                    {f.name}
                  </a>
                ))}
              </details>
            )}
          </>
        ) : (
          <>
            {!hasWorkNotes && <p className="fg-empty">本轮暂无工作笔记</p>}
            {tasks.map((item, i) => {
              const id = item.subId || String(i + 1);
              const files = deskSteps.filter((s) => s.kind === 'file' && s.subId === id && /^新建 /.test(s.title));
              const fileNames = files.map((file) => file.title.slice(3));
              const taskNotes = notes.filter((n) => n.subId === id);
              const noteTitle = fileNames.find((name) => name !== '最终报告.md' && name !== 'todo.md' && name.endsWith('.md'));
              return (
                <div key={id} className="fg-group">
                  <div className="fg-query" data-tooltip={item.title}>
                    {i + 1}. {item.title.slice(0, 40)}
                  </div>
                  {agent && item.status !== 'pending' && deskSteps.some((s) => s.kind === 'file' && s.title.endsWith('todo.md')) && (
                    <NoteFile name="todo.md" body={taskText} refs={refs} open={(n) => onOpenSource(n, pinned)} />
                  )}
                  {taskNotes.map((n, j) => (
                    <NoteFile
                      key={j}
                      name={j === 0 && noteTitle ? noteTitle : n.title}
                      body={n.body}
                      refs={refs}
                      open={(idx) => onOpenSource(idx, pinned)}
                    />
                  ))}
                  {fileNames.includes('最终报告.md') && noteReport && !showWriting && (
                    <NoteFile name="最终报告.md" body={noteReport} refs={refs} open={(n) => onOpenSource(n, pinned)} />
                  )}
                </div>
              );
            })}
            {notes
              .filter((n) => !tasks.some((item, i) => n.subId === (item.subId || String(i + 1))))
              .map((n, i) => (
                <NoteFile key={i} name={n.title} body={n.body} refs={refs} open={(idx) => onOpenSource(idx, pinned)} />
              ))}
            {!record && t.quality && <p className="fg-file">{labels[t.quality] || t.quality}</p>}
            {!record && t.issues.map((item, i) => <p key={i}>{item}</p>)}
            {!record && t.report && <FinGPTMarkdown text={t.report} sources={refs} open={(n) => onOpenSource(n)} />}
          </>
        )}
      </div>
      <Button
        size="sm"
        variant="ghost"
        className="fg-bottom"
        data-scroll-bottom-pill="desk"
        data-visible={deskAway ? 'true' : 'false'}
        aria-label="滚动到底部"
        data-tooltip="滚动到底部"
        aria-hidden={!deskAway}
        tabIndex={deskAway ? 0 : -1}
        onClick={onScrollToBottom}
      >
        <ShellIcon name="chevronDown" />
      </Button>
    </div>
  );
}
