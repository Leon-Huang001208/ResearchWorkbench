import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassModal, notifyToast, Select } from './components';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';
import type { FinGPTM2Api, ResearchStudyItem, SessionFolderItem } from './fingpt-m2-types';

const HISTORY_BATCH_SIZE = 30;
const UNREAD_DONE_STORAGE_KEY = 'rwb_fingpt_unread_done_v2';

export function shouldUseReducedMotion(): boolean {
  if (typeof document !== 'undefined' && document.documentElement?.getAttribute('data-motion') === 'reduced') {
    return true;
  }
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    try {
      return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch {
      return false;
    }
  }
  return false;
}

export function smoothScrollToBottom(el: HTMLElement | null): ScrollBehavior {
  const behavior: ScrollBehavior = shouldUseReducedMotion() ? 'auto' : 'smooth';
  if (!el) return behavior;
  if (typeof el.scrollTo === 'function') {
    el.scrollTo({ top: el.scrollHeight, behavior });
  } else {
    el.scrollTop = el.scrollHeight;
  }
  return behavior;
}

export function syncScrollEdgeFade(el: HTMLElement | null, threshold = 4): { top: boolean; bottom: boolean } {
  if (!el) return { top: false, bottom: false };
  const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
  const canScroll = maxScroll > threshold;
  const fadeTop = canScroll && el.scrollTop > threshold;
  const fadeBottom = canScroll && maxScroll - el.scrollTop > threshold;
  if (fadeTop) {
    if (el.getAttribute('data-fade-top') !== 'true') el.setAttribute('data-fade-top', 'true');
  } else if (el.hasAttribute('data-fade-top')) {
    el.removeAttribute('data-fade-top');
  }
  if (fadeBottom) {
    if (el.getAttribute('data-fade-bottom') !== 'true') el.setAttribute('data-fade-bottom', 'true');
  } else if (el.hasAttribute('data-fade-bottom')) {
    el.removeAttribute('data-fade-bottom');
  }
  return { top: fadeTop, bottom: fadeBottom };
}

function loadUnreadDoneIds(): string[] {
  try {
    const raw = globalThis.sessionStorage?.getItem(UNREAD_DONE_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map(String) : [];
  } catch {
    return [];
  }
}

function saveUnreadDoneIds(ids: string[]) {
  try {
    globalThis.sessionStorage?.setItem(UNREAD_DONE_STORAGE_KEY, JSON.stringify(ids.slice(0, 50)));
  } catch {
    /* ignore storage quota errors */
  }
}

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

export function formatStudyTime(seconds: number, nowMs: number = Date.now()): string {
  const ms = seconds > 1e12 ? seconds : seconds * 1000;
  if (!ms || Number.isNaN(ms)) return '';
  const diffSec = Math.max(0, Math.floor((nowMs - ms) / 1000));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时`;
  const days = Math.floor(diffSec / 86400);
  if (days < 30) return `${days} 天`;
  if (days < 365) return `${Math.min(11, Math.floor(days / 30))} 个月`;
  return `${Math.floor(days / 365)} 年`;
}

function formatExactStudyTime(seconds: number): string {
  const d = new Date(seconds > 1e12 ? seconds : seconds * 1000);
  if (Number.isNaN(d.valueOf())) return '';
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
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

const SYSTEM_SEEDED_TITLE_RE = /^(?:研究台(?:交接)?(?:\s*[·•:\-]\s*\S+.*)?|workbench\s*[·•:\-]\s*\S+.*)$/i;
const PLACEHOLDER_STUDY_TITLE_RE = /^(?:新研究|新研究会话|未命名研究|外置研究|快速查询|新建研究)$/;

export function isLightweightQuickSession(item: ResearchStudyItem): boolean {
  if (!item || item.running || item.pinned || item.archived || item.folderId) {
    return false;
  }
  const title = (item.title || '').trim();
  const mode = (item.mode || '').trim().toLowerCase();
  const status = (item.status || '').trim().toLowerCase();
  const isDeepMode = Boolean(item.deepResearch) || mode === 'deep' || mode === 'agent';
  const turnCount = typeof item.turnCount === 'number' && Number.isFinite(item.turnCount) ? item.turnCount : null;

  if (turnCount !== null && turnCount >= 2) {
    return false;
  }
  if (SYSTEM_SEEDED_TITLE_RE.test(title)) {
    return !(isDeepMode && turnCount !== null && turnCount >= 1);
  }
  if (turnCount === 0 || (status === 'idle' && (turnCount === null || turnCount === 0))) {
    return true;
  }
  if ((!title || PLACEHOLDER_STUDY_TITLE_RE.test(title)) && !isDeepMode) {
    return true;
  }
  return false;
}

function conciseModelLabel(item: ResearchStudyItem): string {
  const raw = (item.model || '').trim();
  if (!raw) return cleanHarnessDisplayName(item.harnessName || '');
  return raw
    .replace(/\s*\((?:agy|dsh)\)/gi, '')
    .replace(/^Codex CLI\s*·\s*/i, 'Codex · ')
    .replace(/^DeepSeek Harness\s*·\s*/i, 'DSH · ');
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
  const [selectedFolderId, setSelectedFolderId] = useState<string>('');
  const [folders, setFolders] = useState<SessionFolderItem[]>([]);
  const [searchResults, setSearchResults] = useState<ResearchStudyItem[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [historyLimit, setHistoryLimit] = useState(HISTORY_BATCH_SIZE);
  const [quickExpanded, setQuickExpanded] = useState(false);
  const [unreadDoneIds, setUnreadDoneIds] = useState<string[]>(() => loadUnreadDoneIds());
  const [bgCompletedBanner, setBgCompletedBanner] = useState<ResearchStudyItem | null>(null);
  const prevRunningIdsRef = useRef<Set<string>>(new Set());
  const historyListRef = useRef<HTMLDivElement>(null);

  // Clear unread-done state when opening that session
  useEffect(() => {
    if (!currentSessionId) return;
    setUnreadDoneIds((prev) => {
      if (!prev.includes(currentSessionId)) return prev;
      const next = prev.filter((id) => id !== currentSessionId);
      saveUnreadDoneIds(next);
      return next;
    });
    setBgCompletedBanner((prev) => (prev?.id === currentSessionId ? null : prev));
  }, [currentSessionId]);

  // Detect background running -> finished transitions across concurrent sessions
  useEffect(() => {
    const prevRunning = prevRunningIdsRef.current;
    const nowRunning = new Set<string>();
    const newlyFinished: ResearchStudyItem[] = [];
    for (const item of history) {
      if (item.running) {
        nowRunning.add(item.id);
      } else if (prevRunning.has(item.id) && item.id !== currentSessionId) {
        newlyFinished.push(item);
      }
    }
    prevRunningIdsRef.current = nowRunning;
    if (newlyFinished.length > 0) {
      setUnreadDoneIds((prev) => {
        const merged = Array.from(new Set([...newlyFinished.map((x) => x.id), ...prev]));
        saveUnreadDoneIds(merged);
        return merged;
      });
      const first = newlyFinished[0];
      setBgCompletedBanner(first);
      const isFailed = first.status === 'failed' || first.status === 'interrupted';
      notifyToast(
        isFailed
          ? `「${first.title || '研究任务'}」执行中断，可点击查看或断点续跑`
          : `「${first.title || '研究任务'}」研究已完成`,
        { tone: isFailed ? 'warning' : 'success', dedupeKey: `bg-done:${first.id}` },
      );
    }
  }, [history, currentSessionId]);

  // T3-style floating filter & topic folder popover
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [folderQuery, setFolderQuery] = useState('');
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [editingFolder, setEditingFolder] = useState<SessionFolderItem | null>(null);
  const [folderRenameText, setFolderRenameText] = useState('');
  const [folderError, setFolderError] = useState('');
  const filterAnchorRef = useRef<HTMLDivElement>(null);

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

  // Dismiss floating filter popover on outside click or Escape
  useEffect(() => {
    if (!popoverOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (filterAnchorRef.current && !filterAnchorRef.current.contains(event.target as Node)) {
        setPopoverOpen(false);
        setCreatingFolder(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setPopoverOpen(false);
        setCreatingFolder(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [popoverOpen]);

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
        .searchSessions({
          q,
          status: showArchived ? 'archived' : 'active',
          mode: 'all',
          ...(selectedFolderId ? { folderId: selectedFolderId } : {}),
          limit: 50,
        })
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
  }, [query, showArchived, selectedFolderId, hasM2]);

  const folderNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const f of folders) map.set(f.id, f.name);
    return map;
  }, [folders]);

  const folderCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of history) {
      if (item.archived || !item.folderId) continue;
      counts.set(item.folderId, (counts.get(item.folderId) || 0) + 1);
    }
    return counts;
  }, [history]);

  const filteredFolders = useMemo(() => {
    const term = folderQuery.trim().toLowerCase();
    if (!term) return folders;
    return folders.filter((f) => f.name.toLowerCase().includes(term));
  }, [folders, folderQuery]);

  const effectiveItems = useMemo(() => {
    const base = searchResults !== null ? searchResults : history;
    const term = query.trim().toLowerCase();
    return base.filter((item) => {
      if (searchResults === null) {
        if (showArchived && !item.archived) return false;
        if (!showArchived && item.archived) return false;
        if (term) {
          const hay = `${item.title || ''} ${item.model || ''} ${item.harnessName || ''}`.toLowerCase();
          if (!hay.includes(term)) return false;
        }
      }
      if (selectedFolderId && item.folderId !== selectedFolderId) return false;
      return true;
    });
  }, [searchResults, history, query, showArchived, selectedFolderId]);

  const isFlatMode = Boolean(query.trim()) || showArchived || Boolean(selectedFolderId);
  const hasActiveFilter = Boolean(showArchived || selectedFolderId);
  const activeFolder = selectedFolderId ? folders.find((f) => f.id === selectedFolderId) || null : null;

  const grouped = useMemo(() => {
    if (isFlatMode) return null;
    const runningItems = effectiveItems.filter((x) => x.running);
    const runningIds = new Set(runningItems.map((x) => x.id));
    const rest = effectiveItems.filter((x) => !runningIds.has(x.id));
    const pinnedItems = rest.filter((x) => x.pinned);
    const pinnedIds = new Set(pinnedItems.map((x) => x.id));
    const regular = rest.filter((x) => !pinnedIds.has(x.id));
    const quickStubs: ResearchStudyItem[] = [];
    const mainRegular: ResearchStudyItem[] = [];
    for (const item of regular) {
      if (isLightweightQuickSession(item)) quickStubs.push(item);
      else mainRegular.push(item);
    }
    const today = mainRegular.filter((x) => timeBucket(x.time) === 'today');
    const week = mainRegular.filter((x) => timeBucket(x.time) === 'week');
    const older = mainRegular.filter((x) => timeBucket(x.time) === 'older');
    const mainTotal = runningItems.length + pinnedItems.length + mainRegular.length;
    return { runningItems, pinnedItems, today, week, older, quickStubs, mainTotal };
  }, [effectiveItems, isFlatMode]);

  useEffect(() => {
    if (currentSessionId && grouped?.quickStubs.some((item) => item.id === currentSessionId)) {
      setQuickExpanded(true);
    }
  }, [currentSessionId, grouped]);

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
      notifyToast(`已创建专题「${name}」`);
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
      notifyToast('已重命名专题');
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
      if (selectedFolderId === folder.id) setSelectedFolderId('');
      setEditingFolder(null);
      notifyToast(`已删除专题「${folder.name}」（关联会话已解绑保留）`);
      await onRefreshHistory?.();
    } catch (err) {
      setFolderError(errorText(err));
    }
  }

  async function updateOrg(
    item: ResearchStudyItem,
    patch: { title?: string; pinned?: boolean; archived?: boolean; folderId?: string | null },
  ) {
    if (!m2) return;
    setManageBusy(true);
    setManageError('');
    try {
      await m2.updateOrganization(item.id, patch);
      if (patch.pinned !== undefined) notifyToast(patch.pinned ? '已置顶研究' : '已取消置顶');
      if (patch.archived !== undefined) notifyToast(patch.archived ? '已归档研究' : '已恢复到活跃列表');
      if (patch.folderId !== undefined) notifyToast(patch.folderId ? '已移入专题' : '已移出专题');
      if (searchResults !== null) {
        const refreshed = await m2.searchSessions({
          q: query.trim(),
          status: showArchived ? 'archived' : 'active',
          mode: 'all',
          ...(selectedFolderId ? { folderId: selectedFolderId } : {}),
          limit: 50,
        });
        setSearchResults(refreshed.items);
      }
      setManaging(null);
    } catch (err) {
      setManageError(errorText(err));
    } finally {
      setManageBusy(false);
    }
  }

  const unreadDoneSet = useMemo(() => new Set(unreadDoneIds), [unreadDoneIds]);

  useLayoutEffect(() => {
    const el = historyListRef.current;
    if (!el) return;
    syncScrollEdgeFade(el);
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => syncScrollEdgeFade(el));
    observer.observe(el);
    return () => observer.disconnect();
  }, [effectiveItems.length, query, showArchived, selectedFolderId, historyLimit]);

  function renderStudyRow(item: ResearchStudyItem) {
    const modelText = conciseModelLabel(item);
    const folderLabel = !selectedFolderId && item.folderId ? folderNameById.get(item.folderId) : undefined;
    const isUnreadDone = !item.running && item.id !== currentSessionId && unreadDoneSet.has(item.id);
    return (
      <div
        className="fg-study"
        key={item.id}
        data-selected={item.id === currentSessionId}
        data-session-family={item.sessionFamily || 'external_harness'}
        data-running={item.running ? 'true' : undefined}
        data-unread-done={isUnreadDone ? 'true' : undefined}
      >
        <a
          href={item.href}
          aria-current={item.id === currentSessionId ? 'page' : undefined}
          data-tooltip={item.title}
          onClick={() => {
            if (isUnreadDone) {
              setUnreadDoneIds((prev) => {
                const next = prev.filter((id) => id !== item.id);
                saveUnreadDoneIds(next);
                return next;
              });
            }
            setBgCompletedBanner((prev) => (prev?.id === item.id ? null : prev));
            onSelectStudy();
          }}
        >
          <span className="fg-history-title">
            <strong>
              {item.pinned && <ShellIcon name="pin" className="fg-pin-icon" />}
              {item.title || '未命名研究'}
            </strong>
            {item.running ? (
              <small className="fg-history-working" data-history-working="true">
                <ShellIcon name="loaderDashed" className="ui-icon fg-history-spin" />
                <span>{item.progress !== undefined ? `${item.progress}%` : '工作中'}</span>
              </small>
            ) : isUnreadDone ? (
              <small className="fg-history-unread-done" data-unread-done-label="true">
                {item.status === 'failed' || item.status === 'interrupted' ? '待续跑' : '已完成'}
              </small>
            ) : (
              <time data-tooltip={formatExactStudyTime(item.time) || undefined}>
                {formatStudyTime(item.time)}
              </time>
            )}
          </span>
          <small className="fg-history-meta">
            <ProviderIcon
              id={item.harnessId || item.harnessName || 'custom'}
              size={12}
              className="fg-history-provider-icon"
            />
            {modelText && <span className="fg-history-model" data-tooltip={modelText}>{modelText}</span>}
            {folderLabel && <span className="fg-history-folder-pill">{folderLabel}</span>}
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
      <div className="fg-create" ref={filterAnchorRef}>
        <label className="fg-search">
          <ShellIcon name="search" />
          <input
            type="search"
            aria-label="搜索研究标题"
            placeholder="搜索"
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
          <Button
            variant="ghost"
            size="sm"
            className="fg-filter-trigger"
            aria-label="筛选与专题"
            aria-expanded={popoverOpen}
            pressed={hasActiveFilter}
            data-active={hasActiveFilter ? 'true' : undefined}
            data-tooltip={activeFolder ? `专题：${activeFolder.name}` : showArchived ? '已归档研究' : '筛选与专题'}
            data-folder-filter-trigger="true"
            onClick={() => {
              setPopoverOpen((v) => !v);
              setFolderError('');
            }}
          >
            <ShellIcon name="listFilter" />
          </Button>
        )}
        <Button variant="ghost" aria-label="新建研究" data-tooltip="新建研究" onClick={onStartNew}>
          <ShellIcon name="edit" />
        </Button>

        {m2 && popoverOpen && (
          <div className="fg-folder-popover" role="dialog" aria-label="筛选与专题文件夹" data-folder-popover="true">
            <div className="fg-folder-popover-search">
              <ShellIcon name="search" />
              <input
                type="search"
                aria-label="搜索专题"
                placeholder="搜索专题…"
                value={folderQuery}
                onChange={(e) => setFolderQuery(e.target.value)}
              />
            </div>

            {creatingFolder ? (
              <form className="fg-folder-create-form" onSubmit={(e) => void handleCreateFolder(e)}>
                <input
                  className="rwb-input"
                  aria-label="专题文件夹名称"
                  placeholder="输入专题名称"
                  maxLength={40}
                  value={newFolderName}
                  onChange={(e) => setNewFolderName(e.target.value)}
                />
                <Button type="submit" size="sm" variant="primary" disabled={!newFolderName.trim()}>创建</Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => setCreatingFolder(false)}>取消</Button>
              </form>
            ) : (
              <button
                type="button"
                className="fg-folder-popover-row fg-folder-create-row"
                data-folder-create-trigger="true"
                onClick={() => {
                  setCreatingFolder(true);
                  setFolderError('');
                }}
              >
                <ShellIcon name="plus" />
                <span>新建专题</span>
              </button>
            )}

            {folderError && <small role="alert" className="fg-error">{folderError}</small>}

            <div className="fg-folder-popover-list">
              <button
                type="button"
                className="fg-folder-popover-row"
                data-folder-option="all"
                aria-pressed={!selectedFolderId && !showArchived}
                onClick={() => {
                  setSelectedFolderId('');
                  setShowArchived(false);
                  setPopoverOpen(false);
                }}
              >
                <ShellIcon name="layers" />
                <span>全部专题</span>
                {!selectedFolderId && !showArchived && <ShellIcon name="check" className="ui-icon fg-folder-check" />}
              </button>

              {filteredFolders.map((folder) => {
                const count = folderCounts.get(folder.id) ?? 0;
                const active = selectedFolderId === folder.id && !showArchived;
                return (
                  <div key={folder.id} className="fg-folder-row" data-folder-id={folder.id}>
                    <button
                      type="button"
                      className="fg-folder-popover-row fg-folder-toggle"
                      aria-pressed={active}
                      onClick={() => {
                        setSelectedFolderId(active ? '' : folder.id);
                        setShowArchived(false);
                        setPopoverOpen(false);
                      }}
                    >
                      <ShellIcon name="folder" />
                      <span>{folder.name}</span>
                      <span className="fg-folder-count is-num">{count}</span>
                    </button>
                    <div className="fg-folder-actions fg-hover-actions">
                      <Button
                        size="sm"
                        variant="ghost"
                        className="fg-icon-action"
                        aria-label={`重命名文件夹 ${folder.name}`}
                        data-tooltip="重命名"
                        onClick={() => {
                          setEditingFolder(folder);
                          setFolderRenameText(folder.name);
                          setFolderError('');
                          setPopoverOpen(false);
                        }}
                      >
                        <ShellIcon name="pencil" />
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="fg-icon-action"
                        aria-label={`删除文件夹 ${folder.name}`}
                        data-tooltip="删除"
                        onClick={() => void handleDeleteFolder(folder)}
                      >
                        <ShellIcon name="trash" />
                      </Button>
                    </div>
                  </div>
                );
              })}

              {folders.length > 0 && filteredFolders.length === 0 && (
                <p className="fg-folder-popover-empty">无匹配专题</p>
              )}
            </div>

            <div className="fg-folder-popover-footer">
              <button
                type="button"
                className="fg-folder-popover-row fg-archive-toggle"
                data-archive-toggle="true"
                aria-pressed={showArchived}
                onClick={() => {
                  setShowArchived((v) => !v);
                  setPopoverOpen(false);
                }}
              >
                <ShellIcon name="archive" />
                <span>{showArchived ? '返回活跃会话' : '查看已归档'}</span>
                {showArchived && <ShellIcon name="check" className="ui-icon fg-folder-check" />}
              </button>
            </div>
          </div>
        )}
      </div>

      {hasActiveFilter && (
        <div className="fg-active-filter-bar" role="status" data-active-filter-bar="true">
          <span className="fg-active-filter-label">
            <ShellIcon name={showArchived ? 'archive' : 'folder'} />
            <span>{showArchived ? '已归档研究' : activeFolder?.name || '专题筛选'}</span>
          </span>
          <Button
            size="sm"
            variant="ghost"
            className="fg-icon-action"
            aria-label="清除筛选"
            onClick={() => {
              setSelectedFolderId('');
              setShowArchived(false);
            }}
          >
            <ShellIcon name="close" />
          </Button>
        </div>
      )}

      {bgCompletedBanner && (
        <div className="fg-bg-complete-banner" role="status" data-bg-complete-banner="true">
          <ShellIcon name="checkCircle" />
          <a
            href={bgCompletedBanner.href}
            className="fg-bg-complete-link"
            onClick={() => {
              setBgCompletedBanner(null);
              onSelectStudy();
            }}
          >
            <span>「{bgCompletedBanner.title || '研究任务'}」已完成</span>
            <strong>查看</strong>
          </a>
          <Button
            size="sm"
            variant="ghost"
            className="fg-icon-action"
            aria-label="关闭完成提示"
            onClick={() => setBgCompletedBanner(null)}
          >
            <ShellIcon name="close" />
          </Button>
        </div>
      )}

      <div
        className="fg-history-list"
        ref={historyListRef}
        onScroll={(e) => syncScrollEdgeFade(e.currentTarget)}
      >
        {searching && <p role="status">正在检索…</p>}
        {!searching && effectiveItems.length === 0 && (
          <p>{query.trim() || hasActiveFilter ? '无匹配研究记录' : '暂无研究记录'}</p>
        )}

        {isFlatMode && (
          <>
            {effectiveItems.slice(0, historyLimit).map(renderStudyRow)}
            {effectiveItems.length > historyLimit && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-batch-more"
                data-expand-batch="history"
                onClick={() => setHistoryLimit((prev) => prev + HISTORY_BATCH_SIZE)}
              >
                展开剩余 {effectiveItems.length - historyLimit} 条研究
              </Button>
            )}
          </>
        )}

        {!isFlatMode && grouped && (() => {
          let budget = historyLimit;
          const take = (arr: ResearchStudyItem[]) => {
            if (budget <= 0) return [];
            const slice = arr.slice(0, budget);
            budget -= slice.length;
            return slice;
          };
          const runningSlice = take(grouped.runningItems);
          const pinnedSlice = take(grouped.pinnedItems);
          const todaySlice = take(grouped.today);
          const weekSlice = take(grouped.week);
          const olderSlice = take(grouped.older);
          const remaining = Math.max(0, grouped.mainTotal - historyLimit);
          return (
          <>
            {runningSlice.length > 0 && (
              <section className="fg-history-group" data-group="running">
                <header>
                  <span>运行中</span>
                  <span className="is-num">{grouped.runningItems.length}</span>
                </header>
                {runningSlice.map(renderStudyRow)}
              </section>
            )}

            {pinnedSlice.length > 0 && (
              <section className="fg-history-group" data-group="pinned">
                <header>
                  <span>置顶</span>
                  <span className="is-num">{grouped.pinnedItems.length}</span>
                </header>
                {pinnedSlice.map(renderStudyRow)}
              </section>
            )}

            {todaySlice.length > 0 && (
              <section className="fg-history-group" data-group="today">
                <header><span>今天</span></header>
                {todaySlice.map(renderStudyRow)}
              </section>
            )}
            {weekSlice.length > 0 && (
              <section className="fg-history-group" data-group="week">
                <header><span>近 7 天</span></header>
                {weekSlice.map(renderStudyRow)}
              </section>
            )}
            {olderSlice.length > 0 && (
              <section className="fg-history-group" data-group="older">
                <header><span>更早</span></header>
                {olderSlice.map(renderStudyRow)}
              </section>
            )}
            {remaining > 0 && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-batch-more"
                data-expand-batch="history"
                onClick={() => setHistoryLimit((prev) => prev + HISTORY_BATCH_SIZE)}
              >
                展开剩余 {remaining} 条研究
              </Button>
            )}
            {grouped.quickStubs.length > 0 && (
              <section className="fg-history-group fg-history-quick-group" data-group="quick-stubs">
                <button
                  type="button"
                  className="fg-history-quick-toggle"
                  data-quick-sessions-toggle="true"
                  data-quick-count={grouped.quickStubs.length}
                  aria-expanded={quickExpanded}
                  onClick={() => setQuickExpanded((v) => !v)}
                >
                  <ShellIcon name={quickExpanded ? 'chevronDown' : 'chevronRight'} />
                  <span>快速查询 · {grouped.quickStubs.length} 条</span>
                </button>
                {quickExpanded && (
                  <div className="fg-history-quick-list" data-quick-sessions-list="true">
                    {grouped.quickStubs.map(renderStudyRow)}
                  </div>
                )}
              </section>
            )}
          </>
          );
        })()}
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
                    <label className="fg-manage-field" data-sidebar-manage-folder="true">
                      <span>所属专题</span>
                      <Select
                        aria-label="选择所属专题"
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
                        data-sidebar-manage-archive="true"
                        disabled={manageBusy}
                        onClick={() => void updateOrg(managing, { archived: !managing.archived })}
                      >
                        <ShellIcon name="archive" />
                        {managing.archived ? '恢复归档' : '归档会话'}
                      </Button>
                    </div>
                  </>
                )}

                <div className="fg-row">
                  <Button
                    variant="primary"
                    disabled={!manageTitle.trim() || manageBusy}
                    onClick={() => {
                      setManageBusy(true);
                      void onRename(managing.id, manageTitle.trim())
                        .then(() => setManaging(null))
                        .catch((err) => setManageError(errorText(err)))
                        .finally(() => setManageBusy(false));
                    }}
                  >
                    保存标题
                  </Button>
                  <Button variant="danger" disabled={managing.running || manageBusy} onClick={() => setConfirmTrash(true)}>
                    删除
                  </Button>
                </div>
              </>
            )}
          </div>
        )}
      </GlassModal>

      {/* Folder Rename Modal */}
      <GlassModal
        open={Boolean(editingFolder)}
        size="sm"
        title="管理专题"
        onClose={() => setEditingFolder(null)}
      >
        {editingFolder && (
          <div className="fg-dialog fg-manage-dialog">
            {folderError && <p role="alert" className="fg-error">{folderError}</p>}
            <label className="fg-manage-field">
              <span>专题名称</span>
              <input
                className="rwb-input"
                aria-label="专题名称"
                maxLength={40}
                value={folderRenameText}
                onChange={(e) => setFolderRenameText(e.target.value)}
              />
            </label>
            <div className="fg-row">
              <Button variant="primary" disabled={!folderRenameText.trim()} onClick={() => void handleRenameFolder()}>
                重命名
              </Button>
              <Button variant="danger" onClick={() => void handleDeleteFolder(editingFolder)}>
                删除专题
              </Button>
            </div>
          </div>
        )}
      </GlassModal>
    </div>
  );
}
