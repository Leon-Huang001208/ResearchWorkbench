import { useEffect, useRef, useState } from 'react';
import { notifyToast, type Tone } from '../components';
import {
  formatStorageBytes,
  withBaseOpsPath,
  type CleanableCategoryId,
  type CleanupGroupEntry,
  type LogRetentionHours,
} from './storage-utils';

export function useStorageCleanup(onRefresh?: () => void) {
  const [cleanupConfirming, setCleanupConfirming] = useState(false);
  const [cleanupLoading, setCleanupLoading] = useState(false);
  const [cleanupBusy, setCleanupBusy] = useState(false);
  const [cleanupLoadError, setCleanupLoadError] = useState<string | null>(null);
  const [cleanupFeedback, setCleanupFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const [logRetentionHours, setLogRetentionHours] = useState<LogRetentionHours>(24);
  const [cleanupGroups, setCleanupGroups] = useState<CleanupGroupEntry[]>([]);
  const [selectedCategories, setSelectedCategories] = useState<Record<string, boolean>>({});
  const [selectedItemsByGroup, setSelectedItemsByGroup] = useState<
    Record<string, Record<string, boolean>>
  >({});
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});
  const [groupFilters, setGroupFilters] = useState<Record<string, string>>({});
  const cleanupPreviewAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      cleanupPreviewAbortRef.current?.abort();
      cleanupPreviewAbortRef.current = null;
    };
  }, []);

  const loadCleanupCatalog = async (
    retentionHours: LogRetentionHours,
    options?: { preserveNonLogSelection?: boolean },
  ) => {
    if (typeof fetch !== 'function') return;
    cleanupPreviewAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    cleanupPreviewAbortRef.current = controller;
    setCleanupLoading(true);
    setCleanupLoadError(null);
    try {
      const url = withBaseOpsPath(
        `/api/research/operations/storage?include_items=true&min_log_age_hours=${retentionHours}`,
      );
      const res = await fetch(url, {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (controller?.signal.aborted) return;
      if (!res.ok) {
        setCleanupLoadError(`加载可清理清单失败（HTTP ${res.status}）`);
        return;
      }
      const body = (await res.json().catch(() => null)) as {
        cleanup_groups?: CleanupGroupEntry[];
      } | null;
      if (controller?.signal.aborted) return;
      const groups = Array.isArray(body?.cleanup_groups) ? body.cleanup_groups : [];
      setCleanupGroups(groups);
      if (options?.preserveNonLogSelection) {
        const validIdsByGroup = new Map(
          groups.map((g) => [g.id, new Set(g.items.map((entry) => entry.id))]),
        );
        setSelectedCategories((prev) => {
          const next = { ...prev };
          for (const g of groups) {
            if (g.item_count <= 0) {
              next[g.id] = false;
            }
          }
          const oldLogsGroup = groups.find((g) => g.id === 'old_logs');
          if (oldLogsGroup) {
            next.old_logs = Boolean(oldLogsGroup.default_selected && oldLogsGroup.item_count > 0);
          }
          return next;
        });
        setSelectedItemsByGroup((prev) => {
          const next: Record<string, Record<string, boolean>> = {};
          for (const [gid, pickedMap] of Object.entries(prev)) {
            if (gid === 'old_logs') continue;
            const validIds = validIdsByGroup.get(gid as CleanableCategoryId);
            if (!validIds) continue;
            const pruned: Record<string, boolean> = {};
            for (const [itemId, checked] of Object.entries(pickedMap)) {
              if (checked && validIds.has(itemId)) {
                pruned[itemId] = true;
              }
            }
            if (Object.keys(pruned).length > 0) {
              next[gid] = pruned;
            }
          }
          return next;
        });
      } else {
        const nextCats: Record<string, boolean> = {};
        for (const group of groups) {
          nextCats[group.id] = Boolean(group.default_selected && group.item_count > 0);
        }
        setSelectedCategories(nextCats);
        setSelectedItemsByGroup({});
      }
    } catch {
      if (!controller?.signal.aborted) {
        setCleanupLoadError('加载可清理清单失败，请稍后重试。');
      }
    } finally {
      if (cleanupPreviewAbortRef.current === controller) {
        cleanupPreviewAbortRef.current = null;
      }
      if (!controller?.signal.aborted) {
        setCleanupLoading(false);
      }
    }
  };

  const handleCloseCleanupConfirm = () => {
    cleanupPreviewAbortRef.current?.abort();
    cleanupPreviewAbortRef.current = null;
    setCleanupLoading(false);
    setCleanupConfirming(false);
  };

  const handleOpenCleanupConfirm = async () => {
    if (cleanupConfirming) {
      handleCloseCleanupConfirm();
      return;
    }
    setCleanupFeedback(null);
    setCleanupConfirming(true);
    await loadCleanupCatalog(logRetentionHours, { preserveNonLogSelection: false });
  };

  const handleRetentionChange = async (hours: LogRetentionHours) => {
    if (hours === logRetentionHours && cleanupGroups.length > 0) return;
    setLogRetentionHours(hours);
    await loadCleanupCatalog(hours, { preserveNonLogSelection: true });
  };

  const getGroupSelection = (group: CleanupGroupEntry) => {
    if (group.item_count <= 0) {
      return { mode: 'none' as const, items: 0, files: 0, bytes: 0 };
    }
    if (selectedCategories[group.id]) {
      return {
        mode: 'all' as const,
        items: group.item_count,
        files: group.files,
        bytes: group.bytes,
      };
    }
    const picked = selectedItemsByGroup[group.id] || {};
    let items = 0;
    let files = 0;
    let bytes = 0;
    for (const entry of group.items) {
      if (picked[entry.id]) {
        items += 1;
        files += entry.files;
        bytes += entry.bytes;
      }
    }
    if (items === 0) {
      return { mode: 'none' as const, items: 0, files: 0, bytes: 0 };
    }
    if (items === group.items.length && group.truncated_count === 0) {
      return {
        mode: 'all' as const,
        items: group.item_count,
        files: group.files,
        bytes: group.bytes,
      };
    }
    return { mode: 'partial' as const, items, files, bytes };
  };

  const handleToggleGroup = (group: CleanupGroupEntry) => {
    const state = getGroupSelection(group);
    const selectAll = state.mode !== 'all';
    setSelectedCategories((prev) => ({ ...prev, [group.id]: selectAll }));
    setSelectedItemsByGroup((prev) => {
      const next = { ...prev };
      delete next[group.id];
      return next;
    });
  };

  const handleSelectGroupAll = (groupId: CleanableCategoryId) => {
    setSelectedCategories((prev) => ({ ...prev, [groupId]: true }));
    setSelectedItemsByGroup((prev) => {
      const next = { ...prev };
      delete next[groupId];
      return next;
    });
  };

  const handleClearGroup = (groupId: CleanableCategoryId) => {
    setSelectedCategories((prev) => ({ ...prev, [groupId]: false }));
    setSelectedItemsByGroup((prev) => {
      const next = { ...prev };
      delete next[groupId];
      return next;
    });
  };

  const handleToggleItem = (group: CleanupGroupEntry, itemId: string) => {
    if (selectedCategories[group.id]) {
      const nextMap: Record<string, boolean> = {};
      for (const entry of group.items) {
        if (entry.id !== itemId) nextMap[entry.id] = true;
      }
      setSelectedCategories((prev) => ({ ...prev, [group.id]: false }));
      setSelectedItemsByGroup((prev) => ({ ...prev, [group.id]: nextMap }));
      return;
    }
    const current = { ...(selectedItemsByGroup[group.id] || {}) };
    if (current[itemId]) {
      delete current[itemId];
    } else {
      current[itemId] = true;
    }
    const checkedCount = group.items.filter((entry) => current[entry.id]).length;
    if (checkedCount === group.items.length && group.truncated_count === 0) {
      setSelectedCategories((cats) => ({ ...cats, [group.id]: true }));
      setSelectedItemsByGroup((prev) => {
        const cleaned = { ...prev };
        delete cleaned[group.id];
        return cleaned;
      });
      return;
    }
    setSelectedItemsByGroup((prev) => ({ ...prev, [group.id]: current }));
  };

  const selectionSummary = cleanupGroups.reduce(
    (acc, group) => {
      const sel = getGroupSelection(group);
      acc.items += sel.items;
      acc.files += sel.files;
      acc.bytes += sel.bytes;
      acc.totalBytes += group.bytes;
      return acc;
    },
    { items: 0, files: 0, bytes: 0, totalBytes: 0 },
  );

  const handleApplyCleanupPreset = (preset: 'safe' | 'all' | 'none') => {
    const nextCats: Record<string, boolean> = {};
    for (const group of cleanupGroups) {
      if (group.item_count <= 0) {
        nextCats[group.id] = false;
      } else if (preset === 'all') {
        nextCats[group.id] = true;
      } else if (preset === 'safe') {
        nextCats[group.id] = Boolean(group.default_selected);
      } else {
        nextCats[group.id] = false;
      }
    }
    setSelectedCategories(nextCats);
    setSelectedItemsByGroup({});
  };

  const handleRunStorageCleanup = async () => {
    if (cleanupBusy || typeof fetch !== 'function') return;
    const categoriesToClean: CleanableCategoryId[] = [];
    const itemIdsToClean: string[] = [];
    for (const group of cleanupGroups) {
      if (group.item_count <= 0) continue;
      if (selectedCategories[group.id]) {
        categoriesToClean.push(group.id);
      } else {
        const picked = selectedItemsByGroup[group.id] || {};
        for (const entry of group.items) {
          if (picked[entry.id]) itemIdsToClean.push(entry.id);
        }
      }
    }
    if (categoriesToClean.length === 0 && itemIdsToClean.length === 0) {
      setCleanupFeedback({ tone: 'warning', text: '请先勾选至少一项要清理的内容。' });
      return;
    }
    setCleanupBusy(true);
    setCleanupFeedback(null);
    try {
      const res = await fetch(withBaseOpsPath('/api/research/operations/storage/cleanup'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          categories: categoriesToClean,
          item_ids: itemIdsToClean,
          min_log_age_hours: logRetentionHours,
          dry_run: false,
        }),
      });
      const body = (await res.json().catch(() => null)) as {
        ok?: boolean;
        reclaimed_bytes?: number;
        removed_files?: number;
        removed_items?: number;
        error?: { message?: string } | string;
        message?: string;
      } | null;
      if (!res.ok || !body?.ok) {
        const errMsg =
          (typeof body?.error === 'object' && body?.error?.message) ||
          (typeof body?.message === 'string' && body.message) ||
          `清理失败（HTTP ${res.status}）`;
        setCleanupFeedback({ tone: 'danger', text: errMsg });
        return;
      }
      const reclaimed = Number(body.reclaimed_bytes || 0);
      const removedFiles = Number(body.removed_files || 0);
      const summary =
        removedFiles > 0
          ? `已清理 ${removedFiles} 个文件，释放 ${formatStorageBytes(reclaimed)}。`
          : '所选项目均已不存在或受保护，未删除任何文件。';
      setCleanupFeedback({ tone: 'success', text: summary });
      notifyToast(summary, { tone: 'success' });
      setCleanupConfirming(false);
      setCleanupGroups([]);
      setSelectedCategories({});
      setSelectedItemsByGroup({});
      onRefresh?.();
    } catch (err) {
      setCleanupFeedback({
        tone: 'danger',
        text: err instanceof Error ? err.message : '清理请求失败，请稍后重试。',
      });
    } finally {
      setCleanupBusy(false);
    }
  };

  return {
    cleanupConfirming,
    cleanupLoading,
    cleanupBusy,
    cleanupLoadError,
    cleanupFeedback,
    setCleanupFeedback,
    logRetentionHours,
    cleanupGroups,
    selectedCategories,
    selectedItemsByGroup,
    expandedGroups,
    setExpandedGroups,
    groupFilters,
    setGroupFilters,
    selectionSummary,
    loadCleanupCatalog,
    handleOpenCleanupConfirm,
    handleCloseCleanupConfirm,
    handleRetentionChange,
    getGroupSelection,
    handleToggleGroup,
    handleSelectGroupAll,
    handleClearGroup,
    handleToggleItem,
    handleApplyCleanupPreset,
    handleRunStorageCleanup,
  };
}

export type StorageCleanupController = ReturnType<typeof useStorageCleanup>;
