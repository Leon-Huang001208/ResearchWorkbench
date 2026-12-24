import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassModal, notifyToast, Select } from './components';
import { ShellIcon } from './icons';
import type { FinGPTM2Api, ResearchStudyItem, SessionFolderItem } from './fingpt-m2-types';

const MODE_LABELS: Record<string, string> = {
  quick: '快速',
  deep: '研究',
  agent: 'Agent',
};

const MATCH_FIELD_LABELS: Record<string, string> = {
  title: '标题',
  messages: '正文',
  content: '正文',
  notes: '笔记',
  user_notes: '笔记',
  sources: '来源',
};

function studyStatusLabel(status: string): string {
  const names: Record<string, string> = {
    queued: '排队中',
    running: '运行中',
    completed: '已完成',
    failed: '失败',
    interrupted: '已中断',
    cancelled: '已停止',
    blocked: '受限',
    waiting_input: '待确认',
  };
  return names[status] || '';
}

function formatStudyTime(seconds: number): string {
  const d = new Date(seconds > 1e12 ? seconds : seconds * 1000);
  if (Number.isNaN(d.valueOf())) return '';
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
}

function timeBucket(seconds: number): 'today' | 'week' | 'older' {
  const ms = seconds > 1e12 ? seconds : seconds * 1000;
  if (!ms || Number.isNaN(ms)) return 'older';
  const now = new Date();
  const d = new Date(ms);
  if (d.toDateString() === now.toDateString()) return 'today';
  const diffDays = (now.getTime() - ms) / 86400000;
  if (diffDays <= 7) return 'week';
  return 'older';
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : '操作未完成，请重试。';
}

function HighlightSnippet({ text, query }: { text: string; query: string }) {
  const q = query.trim();
  if (!q) return <>{text}</>;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="fg-search-mark">{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  );
}

export interface FinGPTHistorySidebarProps {
  history: ResearchStudyItem[];
  currentSessionId?: string;
  m2?: FinGPTM2Api;
  onStartNew: () => void;
  onSelectStudy: () => void;
  onRename: (id: string, title: string) => Promise<void>;
  onTrash: (id: string) => Promise<void>;
  onRefreshHistory?: () => Promise<void>;
}

export function FinGPTHistorySidebar({
  history,
  currentSessionId,
  m2,
  onStartNew,
  onSelectStudy,
  onRename,
  onTrash,
  onRefreshHistory,
}: FinGPTHistorySidebarProps) {
  const [query, setQuery] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [folders, setFolders] = useState<SessionFolderItem[]>([]);
  const [collapsedFolders, setCollapsedFolders] = useState<Record<string, boolean>>({});
  const [searchResults, setSearchResults] = useState<ResearchStudyItem[] | null>(null);
  const [searching, setSearching] = useState(false);

  // Inline folder create / rename / delete modal state
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [editingFolder, setEditingFolder] = useState<SessionFolderItem | null>(null);
  const [folderRenameText, setFolderRenameText] = useState('');
  const [folderError, setFolderError] = useState('');

  // Per-session management modal state
  const [managing, setManaging] = useState<ResearchStudyItem | null>(null);
  const [manageTitle, setManageTitle] = useState('');
  const [confirmTrash, setConfirmTrash] = useState(false);
  const [manageBusy, setManageBusy] = useState(false);
  const [manageError, setManageError] = useState('');

  const m2Ref = useRef(m2);
  m2Ref.current = m2;
  const hasM2 = Boolean(m2);

  // Load folders once when m2 becomes available (never re-fetch on parent re-render with fresh m2 object)
  useEffect(() => {
    if (!hasM2) return;
    const api = m2Ref.current;
    if (!api) return;
    let cancelled = false;
    void api
      .listFolders()
      .then((items) => {
        if (!cancelled) setFolders(items);
      })
      .catch(() => {
        /* graceful fallback when folders endpoint unavailable */
      });
    return () => {
      cancelled = true;
    };
  }, [hasM2]);

  // Backend search when query or archived toggle is active
  useEffect(() => {
    const q = query.trim();
    const needsBackendSearch = Boolean(hasM2 && (q || showArchived));
    if (!needsBackendSearch) {
      setSearchResults(null);
      setSearching(false);
      return;
    }
    let cancelled = false;
    setSearching(true);
    const timer = window.setTimeout(() => {
      const api = m2Ref.current;
      if (!api) {
        if (!cancelled) setSearching(false);
        return;
      }
      void api
        .searchSessions({ q, status: showArchived ? 'archived' : 'active', mode: 'all', limit: 50 })
        .then((res) => {
          if (!cancelled) setSearchResults(res.items);
        })
        .catch(() => {
          if (!cancelled) setSearchResults(null);
        })
        .finally(() => {
          if (!cancelled) setSearching(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, showArchived, hasM2]);

  const effectiveItems = useMemo(() => {
    if (searchResults !== null) return searchResults;
    const term = query.trim().toLowerCase();
    return history.filter((item) => {
      if (showArchived && !item.archived) return false;
      if (!showArchived && item.archived) return false;
      if (term) {
        const hay = `${item.title || ''} ${item.model || ''} ${item.harnessName || ''}`.toLowerCase();
        if (!hay.includes(term)) return false;
      }
      return true;
    });
  }, [searchResults, history, query, showArchived]);

  const isFlatSearchMode = Boolean(query.trim()) || showArchived;

  const grouped = useMemo(() => {
    if (isFlatSearchMode) return null;
    const runningItems = effectiveItems.filter((x) => x.running);
    const runningIds = new Set(runningItems.map((x) => x.id));
    const rest = effectiveItems.filter((x) => !runningIds.has(x.id));
    const pinnedItems = rest.filter((x) => x.pinned);
    const pinnedIds = new Set(pinnedItems.map((x) => x.id));
    const folderIds = new Set(folders.map((f) => f.id));
    const byFolder = new Map<string, ResearchStudyItem[]>();
    const unfoldered: ResearchStudyItem[] = [];
    for (const item of rest) {
      if (item.folderId && folderIds.has(item.folderId)) {
        if (!byFolder.has(item.folderId)) byFolder.set(item.folderId, []);
        byFolder.get(item.folderId)!.push(item);
      } else if (!pinnedIds.has(item.id)) {
        unfoldered.push(item);
      }
    }
    const today = unfoldered.filter((x) => timeBucket(x.time) === 'today');
    const week = unfoldered.filter((x) => timeBucket(x.time) === 'week');
    const older = unfoldered.filter((x) => timeBucket(x.time) === 'older');
    return { runningItems, pinnedItems, byFolder, today, week, older };
  }, [effectiveItems, folders, isFlatSearchMode]);

  async function handleCreateFolder(e: React.FormEvent) {
    e.preventDefault();
    const name = newFolderName.trim();
    if (!name || !m2) return;
    setFolderError('');
    try {
      const res = await m2.createFolder(name);
      setFolders(res.items);
      setNewFolderName('');
      setCreatingFolder(false);
      notifyToast(`已创建专题文件夹「${name}」`);
    } catch (err) {
      setFolderError(errorText(err));
    }
  }

  async function handleRenameFolder() {
    if (!editingFolder || !folderRenameText.trim() || !m2) return;
    setFolderError('');
    try {
      const res = await m2.renameFolder(editingFolder.id, folderRenameText.trim());
      setFolders(res.items);
      setEditingFolder(null);
      notifyToast('已重命名专题文件夹');
    } catch (err) {
      setFolderError(errorText(err));
    }
  }

  async function handleDeleteFolder(folder: SessionFolderItem) {
    if (!m2) return;
    setFolderError('');
    try {
      const res = await m2.deleteFolder(folder.id);
      setFolders(res.items);
      setEditingFolder(null);
      notifyToast(`已删除文件夹「${folder.name}」（关联会话已解绑保留）`);
      await onRefreshHistory?.();
    } catch (err) {
      setFolderError(errorText(err));
    }
  }

  async function updateOrg(item: ResearchStudyItem, patch: { title?: string; pinned?: boolean; archived?: boolean; folderId?: string | null }) {
    if (!m2) return;
    setManageBusy(true);
    setManageError('');
    try {
      await m2.updateOrganization(item.id, patch);
      if (patch.pinned !== undefined) notifyToast(patch.pinned ? '已置顶研究' : '已取消置顶');
      if (patch.archived !== undefined) notifyToast(patch.archived ? '已归档研究' : '已恢复到活跃列表');
      if (patch.folderId !== undefined) notifyToast(patch.folderId ? '已移入专题文件夹' : '已移出专题文件夹');
      if (searchResults !== null) {
        const refreshed = await m2.searchSessions({ q: query.trim(), status: showArchived ? 'archived' : 'active', mode: 'all', limit: 50 });
        setSearchResults(refreshed.items);
      }
      setManaging(null);
    } catch (err) {
      setManageError(errorText(err));
    } finally {
      setManageBusy(false);
    }
  }

  function renderStudyRow(item: ResearchStudyItem) {
    const isExternal = item.sessionFamily === 'external_harness';
    return (
      <div className="fg-study" key={item.id} data-selected={item.id === currentSessionId} data-session-family={item.sessionFamily || 'builtin'}>
        <a
          href={item.href}
          aria-current={item.id === currentSessionId ? 'page' : undefined}
          data-tooltip={item.title}
          onClick={onSelectStudy}
        >
          <span className="fg-history-title">
            <strong>
              {item.pinned && <ShellIcon name="pin" className="fg-pin-icon" />}
              {item.title || '未命名研究'}
            </strong>
            {item.running ? (
              <small>{item.progress !== undefined ? `${item.progress}%` : studyStatusLabel(item.status) || '运行中'}</small>
            ) : (
              <time>{formatStudyTime(item.time)}</time>
            )}
          </span>
          <small className="fg-history-meta">
            <span>{MODE_LABELS[item.mode] || item.mode}</span>
            <span className="fg-family-tag" data-family={isExternal ? 'external' : 'builtin'}>
              {isExternal ? '外置' : '过渡内置'}
            </span>
            {item.model && <span className="fg-history-model" data-tooltip={item.model}>{item.model}</span>}
          </small>
          {item.snippet && (
            <small className="fg-history-snippet">
              <HighlightSnippet text={item.snippet} query={query} />
              {item.matchFields && item.matchFields.length > 0 && (
                <span className="fg-match-tags">
                  {item.matchFields.slice(0, 2).map((field) => (
                    <Badge key={field} size="sm" tone="neutral">{MATCH_FIELD_LABELS[field] || field}</Badge>
                  ))}
                </span>
              )}
            </small>
          )}
          {item.running && <progress aria-label={`${item.title}进度`} max={100} value={item.progress} />}
        </a>
        <Button
          size="sm"
          variant="ghost"
          aria-label={`管理 ${item.title || '研究'}`}
          data-tooltip="管理研究"
          onClick={() => {
            setManaging(item);
            setManageTitle(item.title || '');
            setConfirmTrash(false);
            setManageError('');
          }}
        >
          <ShellIcon name="more" />
        </Button>
      </div>
    );
  }

  return (
    <div className="fg-tasks fg-m2-history">
      <div className="fg-create">
        <label className="fg-search">
          <ShellIcon name="search" />
          <input
            type="search"
            aria-label="搜索研究标题"
            placeholder="搜索标题、正文或代码"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape' && query) {
                e.stopPropagation();
                setQuery('');
              }
            }}
          />
        </label>
        {m2 && (
          <>
            <Button
              variant="ghost"
              size="sm"
              className="fg-archive-toggle"
              aria-label={showArchived ? '返回活跃研究' : '查看已归档'}
              pressed={showArchived}
              data-tooltip={showArchived ? '返回活跃研究' : '查看已归档'}
              data-archive-toggle="true"
              onClick={() => setShowArchived((v) => !v)}
            >
              <ShellIcon name="archive" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              aria-label="新建专题文件夹"
              data-tooltip="新建专题文件夹"
              onClick={() => {
                setCreatingFolder((v) => !v);
                setFolderError('');
              }}
            >
              <ShellIcon name="folder" />
            </Button>
          </>
        )}
        <Button variant="ghost" aria-label="新建研究" data-tooltip="新建研究" onClick={onStartNew}>
          <ShellIcon name="edit" />
        </Button>
      </div>

      {showArchived && (
        <div className="fg-archive-banner" role="status">
          <span>已归档研究</span>
          <Button size="sm" variant="ghost" onClick={() => setShowArchived(false)}>返回活跃</Button>
        </div>
      )}

      {creatingFolder && (
        <form className="fg-folder-create-form" onSubmit={(e) => void handleCreateFolder(e)}>
          <input
            className="rwb-input"
            aria-label="专题文件夹名称"
            placeholder="输入专题名称（如 白酒深度）"
            maxLength={40}
            value={newFolderName}
            onChange={(e) => setNewFolderName(e.target.value)}
          />
          <Button type="submit" size="sm" variant="primary" disabled={!newFolderName.trim()}>创建</Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setCreatingFolder(false)}>取消</Button>
        </form>
      )}
      {folderError && <small role="alert" className="fg-error">{folderError}</small>}

      <div className="fg-history-list">
        {searching && <p role="status">正在检索…</p>}
        {!searching && effectiveItems.length === 0 && (
          <p>{query.trim() || showArchived ? '无匹配研究记录' : '暂无研究记录'}</p>
        )}

        {isFlatSearchMode && effectiveItems.map(renderStudyRow)}

        {!isFlatSearchMode && grouped && (
          <>
            {grouped.runningItems.length > 0 && (
              <section className="fg-history-group" data-group="running">
                <header>
                  <span>运行中</span>
                  <span className="is-num">{grouped.runningItems.length}</span>
                </header>
                {grouped.runningItems.map(renderStudyRow)}
              </section>
            )}

            {grouped.pinnedItems.length > 0 && (
              <section className="fg-history-group" data-group="pinned">
                <header>
                  <span>置顶</span>
                  <span className="is-num">{grouped.pinnedItems.length}</span>
                </header>
                {grouped.pinnedItems.map(renderStudyRow)}
              </section>
            )}

            {folders.length > 0 && (
              <section className="fg-history-group" data-group="folders">
                <header>
                  <span>专题文件夹</span>
                  <span className="is-num">{folders.length}</span>
                </header>
                {folders.map((folder) => {
                  const items = grouped.byFolder.get(folder.id) || [];
                  const collapsed = Boolean(collapsedFolders[folder.id]);
                  return (
                    <div key={folder.id} className="fg-folder-group" data-folder-id={folder.id}>
                      <div className="fg-folder-row">
                        <button
                          type="button"
                          className="fg-folder-toggle"
                          aria-expanded={!collapsed}
                          onClick={() => setCollapsedFolders((prev) => ({ ...prev, [folder.id]: !prev[folder.id] }))}
                        >
                          <ShellIcon name={collapsed ? 'chevronRight' : 'chevronDown'} />
                          <ShellIcon name="folder" />
                          <span>{folder.name}</span>
                          <span className="is-num">{items.length}</span>
                        </button>
                        <div className="fg-folder-actions fg-hover-actions">
                          <Button
                            size="sm"
                            variant="ghost"
                            className="fg-icon-action"
                            aria-label={`重命名文件夹 ${folder.name}`}
                            data-tooltip="重命名文件夹"
                            onClick={() => {
                              setEditingFolder(folder);
                              setFolderRenameText(folder.name);
                              setFolderError('');
                            }}
                          >
                            <ShellIcon name="pencil" />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="fg-icon-action"
                            aria-label={`删除文件夹 ${folder.name}`}
                            data-tooltip="删除文件夹"
                            onClick={() => void handleDeleteFolder(folder)}
                          >
                            <ShellIcon name="trash" />
                          </Button>
                        </div>
                      </div>
                      {!collapsed && items.length > 0 && <div className="fg-folder-children">{items.map(renderStudyRow)}</div>}
                    </div>
                  );
                })}
              </section>
            )}

            {grouped.today.length > 0 && (
              <section className="fg-history-group" data-group="today">
                <header><span>今天</span></header>
                {grouped.today.map(renderStudyRow)}
              </section>
            )}
            {grouped.week.length > 0 && (
              <section className="fg-history-group" data-group="week">
                <header><span>近 7 天</span></header>
                {grouped.week.map(renderStudyRow)}
              </section>
            )}
            {grouped.older.length > 0 && (
              <section className="fg-history-group" data-group="older">
                <header><span>更早</span></header>
                {grouped.older.map(renderStudyRow)}
              </section>
            )}
          </>
        )}
      </div>

      {/* Session Management Modal */}
      <GlassModal
        open={Boolean(managing)}
        size="sm"
        title={confirmTrash ? '删除研究' : '管理研究'}
        onClose={() => setManaging(null)}
      >
        {managing && (
          <div className="fg-dialog fg-manage-dialog">
            {manageError && <p role="alert" className="fg-error">{manageError}</p>}
            {confirmTrash ? (
              <>
                <p>将「{managing.title || '未命名研究'}」移到回收站？</p>
                <div className="fg-row">
                  <Button onClick={() => setConfirmTrash(false)}>取消</Button>
                  <Button
                    variant="danger"
                    pending={manageBusy}
                    onClick={() => {
                      setManageBusy(true);
                      void onTrash(managing.id)
                        .then(() => setManaging(null))
                        .catch((err) => setManageError(errorText(err)))
                        .finally(() => setManageBusy(false));
                    }}
                  >
                    确认删除
                  </Button>
                </div>
              </>
            ) : (
              <>
                <label className="fg-manage-field">
                  <span>研究标题</span>
                  <input
                    className="rwb-input"
                    aria-label="研究标题"
                    maxLength={80}
                    value={manageTitle}
                    onChange={(e) => setManageTitle(e.target.value)}
                  />
                </label>

                {m2 && (
                  <>
                    <label className="fg-manage-field">
                      <span>专题文件夹</span>
                      <Select
                        aria-label="选择专题文件夹"
                        value={managing.folderId || ''}
                        disabled={manageBusy}
                        onChange={(e) => void updateOrg(managing, { folderId: e.target.value || '' })}
                      >
                        <option value="">未归类</option>
                        {folders.map((f) => (
                          <option key={f.id} value={f.id}>{f.name}</option>
                        ))}
                      </Select>
                    </label>

                    <div className="fg-manage-quick-actions">
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={manageBusy}
                        onClick={() => void updateOrg(managing, { pinned: !managing.pinned })}
                      >
                        <ShellIcon name="pin" />
                        {managing.pinned ? '取消置顶' : '置顶研究'}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={manageBusy}
                        onClick={() => void updateOrg(managing, { archived: !managing.archived })}
                      >
                        <ShellIcon name="archive" />
                        {managing.archived ? '恢复归档' : '归档研究'}
                      </Button>
                    </div>
                  </>
                )}

                <div className="fg-row">
                  <Button
                    variant="primary"
                    disabled={!manageTitle.trim() || manageBusy}
                    pending={manageBusy}
                    onClick={() => {
                      const next = manageTitle.trim();
                      if (!next) return;
                      if (m2) {
                        void updateOrg(managing, { title: next });
                      } else {
                        setManageBusy(true);
                        void onRename(managing.id, next)
                          .then(() => setManaging(null))
                          .catch((err) => setManageError(errorText(err)))
                          .finally(() => setManageBusy(false));
                      }
                    }}
                  >
                    保存重命名
                  </Button>
                  <Button disabled={managing.running || manageBusy} variant="danger" onClick={() => setConfirmTrash(true)}>
                    删除
                  </Button>
                </div>
              </>
            )}
          </div>
        )}
      </GlassModal>

      {/* Folder Rename / Delete Modal */}
      <GlassModal
        open={Boolean(editingFolder)}
        size="sm"
        title="管理专题文件夹"
        onClose={() => setEditingFolder(null)}
      >
        {editingFolder && (
          <div className="fg-dialog fg-manage-dialog">
            <label className="fg-manage-field">
              <span>文件夹名称</span>
              <input
                className="rwb-input"
                aria-label="编辑专题文件夹名称"
                maxLength={40}
                value={folderRenameText}
                onChange={(e) => setFolderRenameText(e.target.value)}
              />
            </label>
            <small>删除文件夹仅解绑其下的研究会话，不会删除任何研究记录。</small>
            <div className="fg-row">
              <Button variant="primary" disabled={!folderRenameText.trim()} onClick={() => void handleRenameFolder()}>
                保存名称
              </Button>
              <Button variant="danger" onClick={() => void handleDeleteFolder(editingFolder)}>
                删除文件夹
              </Button>
            </div>
          </div>
        )}
      </GlassModal>
    </div>
  );
}
