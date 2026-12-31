import React, { useState } from 'react';
import {
  type AssetWorkspaceExtendedProps,
  reorderListByTarget,
} from './asset-workspace-helpers';

export function WatchlistSidebar({
  watchlists,
  groupCounts,
  isRecentTab,
  activeWatchlistId,
  recentCount,
  teamPoolsCount,
  onSelectGroup,
  onOpenManager,
  onOpenTeamPools,
  onRequestDeleteGroup,
  onCreateWatchlist,
  onRenameWatchlist,
  onDeleteWatchlist,
  onReorderWatchlists,
}: {
  watchlists: Array<{ id: string; name: string }>;
  groupCounts: Map<string, number>;
  isRecentTab: boolean;
  activeWatchlistId?: string;
  recentCount: number;
  teamPoolsCount: number;
  onSelectGroup: (groupId: string) => void;
  onOpenManager: () => void;
  onOpenTeamPools: () => void;
  onRequestDeleteGroup: (target: { id: string; name: string; count: number }) => void;
  onCreateWatchlist?: AssetWorkspaceExtendedProps['onCreateWatchlist'];
  onRenameWatchlist?: AssetWorkspaceExtendedProps['onRenameWatchlist'];
  onDeleteWatchlist?: AssetWorkspaceExtendedProps['onDeleteWatchlist'];
  onReorderWatchlists?: AssetWorkspaceExtendedProps['onReorderWatchlists'];
}) {
  const [creatingGroup, setCreatingGroup] = useState(false);
  const [newGroupName, setNewGroupName] = useState('');
  const [renamingGroupId, setRenamingGroupId] = useState('');
  const [renameGroupDraft, setRenameGroupDraft] = useState('');
  const [dragGroupId, setDragGroupId] = useState('');
  const [dragOverGroup, setDragOverGroup] = useState<{ id: string; pos: 'before' | 'after' } | null>(null);

  return (
    <aside className="asset-wl-sidebar" aria-label="自选分组">
      <div className="asset-wl-side-head">
        <span>自定义板块</span>
        <div className="asset-wl-side-actions">
          <button
            type="button"
            className="asset-wl-side-add is-muted"
            title="打开板块管理"
            onClick={onOpenManager}
          >
            管理
          </button>
          <button
            type="button"
            className={`asset-wl-side-add${creatingGroup ? ' is-open' : ''}`}
            title={creatingGroup ? '取消新建' : '新建自选板块'}
            onClick={() => {
              setCreatingGroup((v) => !v);
              setNewGroupName('');
            }}
          >
            {creatingGroup ? '取消' : '+ 新建'}
          </button>
        </div>
      </div>
      {creatingGroup ? (
        <form
          className="asset-wl-create-capsule"
          data-asset-watchlist-create={onCreateWatchlist ? undefined : ''}
          onSubmit={(e) => {
            if (onCreateWatchlist) {
              e.preventDefault();
              const clean = newGroupName.trim();
              if (!clean) return;
              setCreatingGroup(false);
              setNewGroupName('');
              void onCreateWatchlist(clean).then((res) => {
                if (res && res.ok !== false && res.id) onSelectGroup(res.id);
              });
              return;
            }
            globalThis.setTimeout(() => {
              setCreatingGroup(false);
              setNewGroupName('');
            }, 0);
          }}
        >
          <input
            name="name"
            type="text"
            className="asset-wl-create-input"
            value={newGroupName}
            onChange={(e) => setNewGroupName(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                setCreatingGroup(false);
                setNewGroupName('');
              }
            }}
            required
            maxLength={80}
            placeholder="板块名称，回车创建"
            aria-label="新建自选分组名称"
            autoFocus
          />
        </form>
      ) : null}
      <nav className="asset-wl-group-list">
        {watchlists.map((wl) => {
          const isActive = !isRecentTab && activeWatchlistId === wl.id;
          const count = groupCounts.get(wl.id) ?? groupCounts.get(wl.name) ?? 0;
          const isRenaming = renamingGroupId === wl.id;
          const canDragGroup = Boolean(onReorderWatchlists) && watchlists.length > 1 && !isRenaming;
          const groupDropCls =
            dragOverGroup?.id === wl.id && dragGroupId && dragGroupId !== wl.id
              ? ` is-drop-${dragOverGroup.pos}`
              : '';
          const commitSidebarRename = () => {
            const clean = renameGroupDraft.trim();
            setRenamingGroupId('');
            setRenameGroupDraft('');
            if (clean && clean !== wl.name) void onRenameWatchlist?.(wl.id, clean);
          };
          return (
            <div
              key={wl.id}
              className={`asset-wl-group-item${isActive ? ' is-active' : ''}${dragGroupId === wl.id ? ' is-dragging' : ''}${groupDropCls}`}
              draggable={canDragGroup}
              onDragStart={(e) => {
                if (!canDragGroup) return;
                setDragGroupId(wl.id);
                e.dataTransfer.effectAllowed = 'move';
                e.dataTransfer.setData('text/plain', wl.id);
              }}
              onDragOver={(e) => {
                if (!canDragGroup || !dragGroupId || dragGroupId === wl.id) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                const rect = e.currentTarget.getBoundingClientRect();
                const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                setDragOverGroup((prev) => (prev?.id === wl.id && prev.pos === pos ? prev : { id: wl.id, pos }));
              }}
              onDragLeave={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                  setDragOverGroup((prev) => (prev?.id === wl.id ? null : prev));
                }
              }}
              onDrop={(e) => {
                if (!canDragGroup || !dragGroupId) return;
                e.preventDefault();
                const pos = dragOverGroup?.id === wl.id ? dragOverGroup.pos : 'before';
                const nextIds = reorderListByTarget(
                  watchlists.map((w) => w.id),
                  dragGroupId,
                  wl.id,
                  pos,
                );
                setDragGroupId('');
                setDragOverGroup(null);
                if (nextIds) void onReorderWatchlists?.(nextIds);
              }}
              onDragEnd={() => {
                setDragGroupId('');
                setDragOverGroup(null);
              }}
            >
              {isRenaming ? (
                <div className="asset-wl-group-btn">
                  <input
                    type="text"
                    className="asset-wl-rename-input"
                    value={renameGroupDraft}
                    maxLength={80}
                    autoFocus
                    onFocus={(e) => e.currentTarget.select()}
                    onChange={(e) => setRenameGroupDraft(e.currentTarget.value)}
                    onBlur={commitSidebarRename}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        commitSidebarRename();
                      } else if (e.key === 'Escape') {
                        setRenamingGroupId('');
                        setRenameGroupDraft('');
                      }
                    }}
                  />
                </div>
              ) : (
                <div
                  role="button"
                  tabIndex={0}
                  className={`asset-wl-group-btn${isActive ? ' is-active' : ''}`}
                  title={onRenameWatchlist ? '单击切换，双击改名，拖动调整顺序' : '单击切换，拖动调整顺序'}
                  onClick={() => onSelectGroup(wl.id)}
                  onDoubleClick={() => {
                    if (!onRenameWatchlist) return;
                    setRenamingGroupId(wl.id);
                    setRenameGroupDraft(wl.name);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onSelectGroup(wl.id);
                    }
                  }}
                >
                  <span className="asset-wl-group-label">{wl.name}</span>
                  <span className="asset-wl-group-count">{count}</span>
                </div>
              )}
              {onDeleteWatchlist && !isRenaming ? (
                <button
                  type="button"
                  className="asset-wl-group-del"
                  data-watchlist-delete={wl.id}
                  draggable={false}
                  title={`删除板块「${wl.name}」`}
                  aria-label={`删除板块 ${wl.name}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onRequestDeleteGroup({ id: wl.id, name: wl.name, count });
                  }}
                >
                  ×
                </button>
              ) : null}
            </div>
          );
        })}
        <button
          type="button"
          className={`asset-wl-group-btn asset-wl-group-recent${isRecentTab ? ' is-active' : ''}`}
          onClick={() => onSelectGroup('__recent__')}
        >
          <span>最近浏览</span>
          <span className="asset-wl-group-count">{recentCount}</span>
        </button>
        <button
          type="button"
          className="asset-wl-group-btn asset-wl-group-recent"
          data-team-watchlists-open=""
          title="查看团队共享只读标的池"
          onClick={onOpenTeamPools}
        >
          <span>团队共享池</span>
          <span className="asset-wl-group-count">{teamPoolsCount || '只读'}</span>
        </button>
      </nav>
    </aside>
  );
}
