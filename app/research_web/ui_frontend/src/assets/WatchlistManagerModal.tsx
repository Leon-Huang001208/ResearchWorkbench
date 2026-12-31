import React, { useEffect, useRef, useState } from 'react';
import { marketLabel as candidateMarketLabel } from '../asset-candidates';
import { Button, GlassModal } from '../components';
import {
  type AssetSearchCandidate,
  type AssetWorkspaceExtendedProps,
  type WatchlistLiveItem,
  reorderListByTarget,
} from './asset-workspace-helpers';

export function WatchlistManagerModal({
  open,
  onClose,
  watchlists,
  liveWatchlist,
  initialGroupId,
  queryAssetCandidates,
  onCreateWatchlist,
  onRenameWatchlist,
  onDeleteWatchlist,
  onReorderWatchlists,
  onAddWatchlistSymbol,
  onRemoveWatchlistItem,
  onReorderWatchlistItems,
}: {
  open: boolean;
  onClose: () => void;
  watchlists: Array<{ id: string; name: string }>;
  liveWatchlist: WatchlistLiveItem[];
  initialGroupId: string;
  queryAssetCandidates: (q: string) => Promise<AssetSearchCandidate[]>;
  onCreateWatchlist?: AssetWorkspaceExtendedProps['onCreateWatchlist'];
  onRenameWatchlist?: AssetWorkspaceExtendedProps['onRenameWatchlist'];
  onDeleteWatchlist?: AssetWorkspaceExtendedProps['onDeleteWatchlist'];
  onReorderWatchlists?: AssetWorkspaceExtendedProps['onReorderWatchlists'];
  onAddWatchlistSymbol?: AssetWorkspaceExtendedProps['onAddWatchlistSymbol'];
  onRemoveWatchlistItem?: AssetWorkspaceExtendedProps['onRemoveWatchlistItem'];
  onReorderWatchlistItems?: AssetWorkspaceExtendedProps['onReorderWatchlistItems'];
}) {
  const [activeGroupId, setActiveGroupId] = useState(initialGroupId || watchlists[0]?.id || '');
  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const [creating, setCreating] = useState(false);
  const [createName, setCreateName] = useState('');
  const [renamingId, setRenamingId] = useState('');
  const [renameText, setRenameText] = useState('');
  const [quickQuery, setQuickQuery] = useState('');
  const [quickSuggestions, setQuickSuggestions] = useState<AssetSearchCandidate[]>([]);
  const [quickActiveIdx, setQuickActiveIdx] = useState(0);
  const [quickOpen, setQuickOpen] = useState(false);
  const [quickError, setQuickError] = useState('');
  const [pendingConfirm, setPendingConfirm] = useState<
    | { kind: 'delete_group'; id: string; name: string; count: number }
    | { kind: 'clear_group'; id: string; name: string; count: number }
    | null
  >(null);
  const [busy, setBusy] = useState(false);
  const [dragGrpId, setDragGrpId] = useState('');
  const [dragOverGrp, setDragOverGrp] = useState<{ id: string; pos: 'before' | 'after' } | null>(null);
  const [dragSym, setDragSym] = useState('');
  const [dragOverSym, setDragOverSym] = useState<{ symbol: string; pos: 'before' | 'after' } | null>(null);
  const quickReqRef = useRef(0);

  useEffect(() => {
    if (!open) return;
    setActiveGroupId(initialGroupId || watchlists[0]?.id || '');
    setSelectedSyms([]);
    setCreating(false);
    setCreateName('');
    setRenamingId('');
    setRenameText('');
    setQuickQuery('');
    setQuickSuggestions([]);
    setQuickOpen(false);
    setQuickError('');
    setPendingConfirm(null);
  }, [open, initialGroupId]);

  useEffect(() => {
    if (!open || !pendingConfirm) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        setPendingConfirm(null);
      }
    };
    globalThis.addEventListener?.('keydown', onKey, true);
    return () => globalThis.removeEventListener?.('keydown', onKey, true);
  }, [open, pendingConfirm]);

  useEffect(() => {
    if (!open) return;
    const q = quickQuery.trim();
    if (!q) {
      setQuickSuggestions([]);
      setQuickOpen(false);
      setQuickActiveIdx(0);
      return;
    }
    const reqId = ++quickReqRef.current;
    const timer = globalThis.setTimeout(() => {
      void queryAssetCandidates(q)
        .then((items) => {
          if (reqId !== quickReqRef.current) return;
          setQuickError('');
          setQuickSuggestions(items);
          setQuickActiveIdx(0);
          setQuickOpen(true);
        })
        .catch(() => {
          if (reqId !== quickReqRef.current) return;
          setQuickSuggestions([]);
          setQuickError('证券目录读取失败，请重试。');
          setQuickOpen(false);
        });
    }, 120);
    return () => {
      globalThis.clearTimeout(timer);
      quickReqRef.current += 1;
    };
  }, [open, quickQuery, activeGroupId]);

  const activeGroup = watchlists.find((w) => w.id === activeGroupId) || watchlists[0] || null;
  const activeGroupIdx = activeGroup ? watchlists.findIndex((w) => w.id === activeGroup.id) : -1;
  const groupItems = activeGroup
    ? liveWatchlist
        .filter((item) => (item.listId ? item.listId === activeGroup.id : item.listName === activeGroup.name))
        .map((item) => (item.storedSymbol ? { ...item, symbol: item.storedSymbol } : item))
    : [];
  const validSelected = selectedSyms.filter((s) => groupItems.some((item) => item.symbol === s));

  const moveGroup = (delta: -1 | 1) => {
    if (!activeGroup || activeGroupIdx < 0 || !onReorderWatchlists) return;
    const nextIdx = activeGroupIdx + delta;
    if (nextIdx < 0 || nextIdx >= watchlists.length) return;
    const ids = watchlists.map((w) => w.id);
    const [moved] = ids.splice(activeGroupIdx, 1);
    ids.splice(nextIdx, 0, moved);
    void onReorderWatchlists(ids);
  };

  const commitCreateGroup = async () => {
    const clean = createName.trim();
    if (!clean || busy) return;
    setBusy(true);
    try {
      const res = await onCreateWatchlist?.(clean);
      if (res && res.ok !== false && res.id) {
        setActiveGroupId(res.id);
        setSelectedSyms([]);
      }
      setCreating(false);
      setCreateName('');
    } finally {
      setBusy(false);
    }
  };

  const commitRenameGroup = async (id: string, prevName: string) => {
    const clean = renameText.trim();
    setRenamingId('');
    setRenameText('');
    if (!clean || clean === prevName || !onRenameWatchlist) return;
    await onRenameWatchlist(id, clean);
  };

  const handleDeleteGroup = async () => {
    if (!activeGroup || !onDeleteWatchlist || busy) return;
    const nextGroup = watchlists.find((w) => w.id !== activeGroup.id);
    setActiveGroupId(nextGroup?.id || '');
    setSelectedSyms([]);
    await onDeleteWatchlist(activeGroup.id);
  };

  const moveSelectedItems = (mode: 'top' | 'up' | 'down' | 'bottom') => {
    if (!activeGroup || !validSelected.length || !onReorderWatchlistItems) return;
    const sel = new Set(validSelected);
    const symbols = groupItems.map((i) => i.symbol);
    let next: string[];
    if (mode === 'top') {
      next = [...symbols.filter((s) => sel.has(s)), ...symbols.filter((s) => !sel.has(s))];
    } else if (mode === 'bottom') {
      next = [...symbols.filter((s) => !sel.has(s)), ...symbols.filter((s) => sel.has(s))];
    } else if (mode === 'up') {
      next = [...symbols];
      for (let i = 1; i < next.length; i += 1) {
        if (sel.has(next[i]) && !sel.has(next[i - 1])) {
          const tmp = next[i - 1];
          next[i - 1] = next[i];
          next[i] = tmp;
        }
      }
    } else {
      next = [...symbols];
      for (let i = next.length - 2; i >= 0; i -= 1) {
        if (sel.has(next[i]) && !sel.has(next[i + 1])) {
          const tmp = next[i + 1];
          next[i + 1] = next[i];
          next[i] = tmp;
        }
      }
    }
    if (next.some((s, i) => s !== symbols[i])) {
      void onReorderWatchlistItems(activeGroup.id, next);
    }
  };

  const handleDeleteSelectedItems = async () => {
    if (!activeGroup || !validSelected.length || !onRemoveWatchlistItem || busy) return;
    setBusy(true);
    try {
      for (const sym of validSelected) {
        await onRemoveWatchlistItem(activeGroup.id, sym);
      }
      setSelectedSyms([]);
    } finally {
      setBusy(false);
    }
  };

  const handleClearGroupItems = async () => {
    if (!activeGroup || !groupItems.length || !onRemoveWatchlistItem || busy) return;
    setBusy(true);
    try {
      for (const item of groupItems) {
        await onRemoveWatchlistItem(activeGroup.id, item.symbol);
      }
      setSelectedSyms([]);
    } finally {
      setBusy(false);
    }
  };

  const commitQuickAdd = async (candidate: AssetSearchCandidate) => {
    if (!candidate?.asset || !onAddWatchlistSymbol || busy) return;
    setBusy(true);
    setQuickError('');
    try {
      const res = await onAddWatchlistSymbol({
        watchlistId: activeGroup?.id || '',
        asset: candidate.asset,
        asset_type: candidate.asset_type,
        name: candidate.name || candidate.asset,
      });
      if (res && res.ok === false) {
        setQuickError(res.error || '添加失败');
        return;
      }
      setQuickQuery('');
      setQuickSuggestions([]);
      setQuickOpen(false);
      setQuickActiveIdx(0);
    } catch (err) {
      setQuickError(err instanceof Error ? err.message : '添加失败');
    } finally {
      setBusy(false);
    }
  };

  const handleQuickAddEnter = async () => {
    if (busy) return;
    if (quickOpen && quickSuggestions[quickActiveIdx]) {
      await commitQuickAdd(quickSuggestions[quickActiveIdx]);
      return;
    }
    if (quickQuery.trim()) {
      setQuickOpen(true);
      if (!quickSuggestions.length) setQuickError('请从匹配结果中选择证券。');
    }
  };

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="板块管理"
      size="lg"
      closeOnEscape={!creating && !renamingId && !quickOpen && !pendingConfirm}
      className="asset-wl-mgr-dialog"
    >
      <div className="asset-wl-mgr-modal">
        <div className="asset-wl-mgr-toolbar">
          <div className="asset-wl-mgr-tools-left">
            <Button
              variant={creating ? 'ghost' : 'secondary'}
              size="sm"
              onClick={() => {
                setCreating((v) => !v);
                setCreateName('');
              }}
            >
              {creating ? '取消' : '新建'}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!activeGroup || activeGroupIdx <= 0}
              onClick={() => moveGroup(-1)}
            >
              上移
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!activeGroup || activeGroupIdx < 0 || activeGroupIdx >= watchlists.length - 1}
              onClick={() => moveGroup(1)}
            >
              下移
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!activeGroup || !onRenameWatchlist}
              onClick={() => {
                if (!activeGroup) return;
                setRenamingId(activeGroup.id);
                setRenameText(activeGroup.name);
              }}
            >
              更名
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={!activeGroup || !onDeleteWatchlist || busy}
              onClick={() => {
                if (!activeGroup) return;
                setPendingConfirm({
                  kind: 'delete_group',
                  id: activeGroup.id,
                  name: activeGroup.name,
                  count: groupItems.length,
                });
              }}
            >
              删除
            </Button>
          </div>
          <div className="asset-wl-mgr-tools-right">
            <Button
              variant="danger"
              size="sm"
              disabled={!validSelected.length || !onRemoveWatchlistItem || busy}
              onClick={() => void handleDeleteSelectedItems()}
            >
              删除品种{validSelected.length > 0 ? ` (${validSelected.length})` : ''}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="is-danger-ghost"
              disabled={!groupItems.length || !onRemoveWatchlistItem || busy}
              onClick={() => {
                if (!activeGroup) return;
                setPendingConfirm({
                  kind: 'clear_group',
                  id: activeGroup.id,
                  name: activeGroup.name,
                  count: groupItems.length,
                });
              }}
            >
              清空板块
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!groupItems.length}
              onClick={() => {
                const sel = new Set(validSelected);
                setSelectedSyms(groupItems.filter((i) => !sel.has(i.symbol)).map((i) => i.symbol));
              }}
            >
              反选
            </Button>
          </div>
        </div>

        {pendingConfirm ? (
          <div className="asset-wl-mgr-confirm" role="alertdialog" aria-label="确认操作">
            <span className="asset-wl-mgr-confirm-text">
              {pendingConfirm.kind === 'delete_group'
                ? `确认删除板块「${pendingConfirm.name}」？${pendingConfirm.count > 0 ? `内含 ${pendingConfirm.count} 只自选股将一并移除。` : '删除后无法恢复。'}`
                : `确认清空板块「${pendingConfirm.name}」内的全部 ${pendingConfirm.count} 只自选股？`}
            </span>
            <div className="asset-wl-mgr-confirm-actions">
              <Button
                variant="secondary"
                size="sm"
                disabled={busy}
                autoFocus
                onClick={() => setPendingConfirm(null)}
              >
                取消
              </Button>
              <Button
                variant="danger"
                size="sm"
                pending={busy}
                onClick={() => {
                  const target = pendingConfirm;
                  setPendingConfirm(null);
                  if (target.kind === 'delete_group') void handleDeleteGroup();
                  else void handleClearGroupItems();
                }}
              >
                {pendingConfirm.kind === 'delete_group' ? '确认删除' : '确认清空'}
              </Button>
            </div>
          </div>
        ) : null}

        <div className="asset-wl-mgr-body">
          <div className="asset-wl-mgr-left">
            <div className="asset-wl-mgr-colhead">自定义板块 ({watchlists.length})</div>
            {creating ? (
              <form
                className="asset-wl-create-capsule"
                onSubmit={(e) => {
                  e.preventDefault();
                  void commitCreateGroup();
                }}
              >
                <input
                  type="text"
                  className="asset-wl-create-input"
                  value={createName}
                  onChange={(e) => setCreateName(e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') {
                      setCreating(false);
                      setCreateName('');
                    }
                  }}
                  maxLength={80}
                  placeholder="板块名称，回车创建"
                  autoFocus
                />
              </form>
            ) : null}
            <div className="asset-wl-mgr-list">
              {watchlists.map((wl) => {
                const isActive = activeGroup?.id === wl.id;
                const isRenaming = renamingId === wl.id;
                const canDrag = Boolean(onReorderWatchlists) && watchlists.length > 1 && !isRenaming;
                const dropCls =
                  dragOverGrp?.id === wl.id && dragGrpId && dragGrpId !== wl.id ? ` is-drop-${dragOverGrp.pos}` : '';
                const count = liveWatchlist.filter((item) =>
                  item.listId ? item.listId === wl.id : item.listName === wl.name,
                ).length;
                return (
                  <div
                    key={wl.id}
                    role="button"
                    tabIndex={0}
                    className={`asset-wl-mgr-row${isActive ? ' is-active' : ''}${dragGrpId === wl.id ? ' is-dragging' : ''}${dropCls}`}
                    draggable={canDrag}
                    onClick={() => {
                      if (isRenaming) return;
                      setActiveGroupId(wl.id);
                      setSelectedSyms([]);
                      setQuickError('');
                      setPendingConfirm(null);
                    }}
                    onDoubleClick={() => {
                      if (!onRenameWatchlist) return;
                      setRenamingId(wl.id);
                      setRenameText(wl.name);
                    }}
                    onDragStart={(e) => {
                      if (!canDrag) return;
                      setDragGrpId(wl.id);
                      e.dataTransfer.effectAllowed = 'move';
                      e.dataTransfer.setData('text/plain', wl.id);
                    }}
                    onDragOver={(e) => {
                      if (!canDrag || !dragGrpId || dragGrpId === wl.id) return;
                      e.preventDefault();
                      const rect = e.currentTarget.getBoundingClientRect();
                      const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                      setDragOverGrp((prev) => (prev?.id === wl.id && prev.pos === pos ? prev : { id: wl.id, pos }));
                    }}
                    onDragLeave={(e) => {
                      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                        setDragOverGrp((prev) => (prev?.id === wl.id ? null : prev));
                      }
                    }}
                    onDrop={(e) => {
                      if (!canDrag || !dragGrpId) return;
                      e.preventDefault();
                      const pos = dragOverGrp?.id === wl.id ? dragOverGrp.pos : 'before';
                      const nextIds = reorderListByTarget(watchlists.map((w) => w.id), dragGrpId, wl.id, pos);
                      setDragGrpId('');
                      setDragOverGrp(null);
                      if (nextIds) void onReorderWatchlists?.(nextIds);
                    }}
                    onDragEnd={() => {
                      setDragGrpId('');
                      setDragOverGrp(null);
                    }}
                  >
                    {isRenaming ? (
                      <input
                        type="text"
                        className="asset-wl-rename-input"
                        value={renameText}
                        maxLength={80}
                        autoFocus
                        onClick={(e) => e.stopPropagation()}
                        onFocus={(e) => e.currentTarget.select()}
                        onChange={(e) => setRenameText(e.currentTarget.value)}
                        onBlur={() => void commitRenameGroup(wl.id, wl.name)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault();
                            void commitRenameGroup(wl.id, wl.name);
                          } else if (e.key === 'Escape') {
                            e.stopPropagation();
                            setRenamingId('');
                            setRenameText('');
                          }
                        }}
                      />
                    ) : (
                      <>
                        <span className="asset-wl-group-label">{wl.name}</span>
                        <span className="asset-wl-group-count">{count}</span>
                      </>
                    )}
                  </div>
                );
              })}
              {!watchlists.length ? <div className="asset-wl-mgr-empty">暂无板块，点击上方「新建」创建。</div> : null}
            </div>
          </div>

          <div className="asset-wl-mgr-right">
            <div className="asset-wl-mgr-colhead">
              {activeGroup ? `${activeGroup.name} (${groupItems.length})` : '板块成份'}
            </div>
            <div className="asset-wl-mgr-right-split">
              <div className="asset-wl-mgr-list">
                {groupItems.map((item) => {
                  const checked = validSelected.includes(item.symbol);
                  const canDrag = Boolean(onReorderWatchlistItems) && groupItems.length > 1;
                  const dropCls =
                    dragOverSym?.symbol === item.symbol && dragSym && dragSym !== item.symbol
                      ? ` is-drop-${dragOverSym.pos}`
                      : '';
                  return (
                    <div
                      key={item.symbol}
                      role="option"
                      aria-selected={checked}
                      className={`asset-wl-mgr-row asset-wl-mgr-stock${checked ? ' is-active' : ''}${dragSym === item.symbol ? ' is-dragging' : ''}${dropCls}`}
                      draggable={canDrag}
                      onClick={() => {
                        setSelectedSyms((prev) =>
                          prev.includes(item.symbol) ? prev.filter((s) => s !== item.symbol) : [...prev, item.symbol],
                        );
                      }}
                      onDragStart={(e) => {
                        if (!canDrag) return;
                        setDragSym(item.symbol);
                        e.dataTransfer.effectAllowed = 'move';
                        e.dataTransfer.setData('text/plain', item.symbol);
                      }}
                      onDragOver={(e) => {
                        if (!canDrag || !dragSym || dragSym === item.symbol) return;
                        e.preventDefault();
                        const rect = e.currentTarget.getBoundingClientRect();
                        const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                        setDragOverSym((prev) =>
                          prev?.symbol === item.symbol && prev.pos === pos ? prev : { symbol: item.symbol, pos },
                        );
                      }}
                      onDragLeave={(e) => {
                        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                          setDragOverSym((prev) => (prev?.symbol === item.symbol ? null : prev));
                        }
                      }}
                      onDrop={(e) => {
                        if (!canDrag || !dragSym || !activeGroup) return;
                        e.preventDefault();
                        const pos = dragOverSym?.symbol === item.symbol ? dragOverSym.pos : 'before';
                        const next = reorderListByTarget(groupItems.map((i) => i.symbol), dragSym, item.symbol, pos);
                        setDragSym('');
                        setDragOverSym(null);
                        if (next) void onReorderWatchlistItems?.(activeGroup.id, next);
                      }}
                      onDragEnd={() => {
                        setDragSym('');
                        setDragOverSym(null);
                      }}
                    >
                      <span className="asset-wl-mgr-code">{item.symbol}</span>
                      <span className="asset-wl-mgr-name">[{item.name}]</span>
                    </div>
                  );
                })}
                {!groupItems.length ? <div className="asset-wl-mgr-empty">当前板块暂无成份股，在下方快速添加。</div> : null}
              </div>

              <div className="asset-wl-mgr-rail" aria-label="排序控制">
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="置顶"
                  aria-label="置顶所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('top')}
                >
                  ⤒
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="上移"
                  aria-label="上移所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('up')}
                >
                  ↑
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="下移"
                  aria-label="下移所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('down')}
                >
                  ↓
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="asset-wl-mgr-rail-btn"
                  data-tooltip="置底"
                  aria-label="置底所选品种"
                  disabled={!validSelected.length || !onReorderWatchlistItems}
                  onClick={() => moveSelectedItems('bottom')}
                >
                  ⤓
                </Button>
              </div>
            </div>

            <div className="asset-wl-mgr-footer">
              <span className="asset-wl-mgr-foot-lbl">快速添加</span>
              <div className="asset-wl-mgr-quick-wrap">
                <input
                  type="text"
                  className="asset-wl-mgr-quick-input"
                  value={quickQuery}
                  onChange={(e) => {
                    quickReqRef.current += 1;
                    setQuickSuggestions([]);
                    setQuickOpen(false);
                    setQuickQuery(e.currentTarget.value);
                    if (quickError) setQuickError('');
                  }}
                  onFocus={() => {
                    if (quickSuggestions.length > 0) setQuickOpen(true);
                  }}
                  onBlur={() => {
                    globalThis.setTimeout(() => setQuickOpen(false), 120);
                  }}
                  onKeyDown={(e) => {
                    if (e.nativeEvent?.isComposing) return;
                    if (e.key === 'ArrowDown') {
                      if (!quickSuggestions.length) return;
                      e.preventDefault();
                      setQuickOpen(true);
                      setQuickActiveIdx((prev) => (prev + 1) % quickSuggestions.length);
                    } else if (e.key === 'ArrowUp') {
                      if (!quickSuggestions.length) return;
                      e.preventDefault();
                      setQuickOpen(true);
                      setQuickActiveIdx((prev) => (prev - 1 + quickSuggestions.length) % quickSuggestions.length);
                    } else if (e.key === 'Escape') {
                      e.stopPropagation();
                      setQuickOpen(false);
                    } else if (e.key === 'Enter') {
                      e.preventDefault();
                      void handleQuickAddEnter();
                    }
                  }}
                  placeholder="代码 / 简称 / 简拼，回车加入"
                  disabled={busy}
                  autoComplete="off"
                />
                {quickError ? <span className="asset-wl-add-err" role="alert">{quickError}</span> : null}
                {quickOpen ? (
                  <div className="asset-wl-suggest-popup is-upward" role="listbox" aria-label="快速添加候选">
                    {quickSuggestions.length > 0 ? (
                      quickSuggestions.map((cand, idx) => (
                        <button
                          key={cand.asset}
                          type="button"
                          role="option"
                          aria-selected={idx === quickActiveIdx}
                          className={`asset-wl-suggest-item${idx === quickActiveIdx ? ' is-active' : ''}`}
                          onMouseEnter={() => setQuickActiveIdx(idx)}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            void commitQuickAdd(cand);
                          }}
                        >
                          <span className="asset-wl-suggest-name">{cand.name || cand.asset}</span>
                          <span className="asset-wl-suggest-code">{cand.asset}</span>
                          <span className="asset-wl-suggest-ex">{candidateMarketLabel(cand) || cand.exchange}</span>
                        </button>
                      ))
                    ) : (
                      <div className="asset-wl-suggest-empty">未找到匹配标的</div>
                    )}
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      </div>
    </GlassModal>
  );
}
