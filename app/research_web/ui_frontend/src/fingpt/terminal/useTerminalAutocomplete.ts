import type React from 'react';
import { useEffect, useRef, useState } from 'react';
import { notifyToast } from '../../components';
import {
  findInvalidAsOfError,
  getAsOfPresets,
  normalizeSegments,
  parseAsOfDate,
  serializeComposerSegments,
  type ActiveTrigger,
  type AsOfPreset,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../../FinGPTRichComposer';
import type {
  FinGPTM2Api,
  FinGPTSkillItem,
  MentionsResponse,
  MountedCapabilities,
  ReferencedTickerPayload,
} from '../../fingpt-m2-types';
import type { MentionRowItem, RecentMentionTicker, WorkspaceFile } from '../fingpt-types';
import {
  buildOrderedMentionRows,
  loadRecentMentionTickers,
  saveRecentMentionTicker,
  SLASH_COMMANDS,
} from '../fingpt-helpers';
import { buildLocalFallbackMentions } from './terminal-helpers';

export interface UseTerminalAutocompleteArgs {
  sessionId?: string;
  m2Enabled: boolean;
  local: boolean;
  planMode: boolean;
  setPlanMode: React.Dispatch<React.SetStateAction<boolean>>;
  deepResearch: boolean;
  toggleDeepResearch: (next?: boolean) => void;
  compareMode: boolean;
  toggleCompareMode: (next: boolean) => void;
  setCompareTickers: React.Dispatch<React.SetStateAction<ReferencedTickerPayload[]>>;
  mountedCapabilities?: MountedCapabilities;
  workspaceFiles?: WorkspaceFile[];
  m2ApiRef: React.MutableRefObject<FinGPTM2Api | undefined>;
  composerRef: React.RefObject<FinGPTRichComposerHandle | null>;
  composerAnchorRef: React.RefObject<HTMLDivElement | null>;
  attachRef: React.RefObject<HTMLInputElement | null>;
  composerSegments: ComposerSegment[];
  selectedSkills: string[];
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
  syncDraftToHost: (nextPlainText: string) => void;
  asOfError: string;
  setAsOfError: React.Dispatch<React.SetStateAction<string>>;
  onResearchAsOfChange?: (nextDate: string) => void;
  onPruneAttachedMemories: (nextMemIds: Set<string>) => void;
  setCollabPickerOpen: React.Dispatch<React.SetStateAction<boolean>>;
  setMaterialModalOpen: React.Dispatch<React.SetStateAction<boolean>>;
  openExportLatest: () => void;
  startNew: () => void;
  run: (action: () => void | Promise<void>) => Promise<void>;
}

export function useTerminalAutocomplete({
  sessionId,
  m2Enabled,
  local,
  planMode,
  setPlanMode,
  deepResearch,
  toggleDeepResearch,
  compareMode,
  toggleCompareMode,
  setCompareTickers,
  mountedCapabilities,
  workspaceFiles,
  m2ApiRef,
  composerRef,
  composerAnchorRef,
  attachRef,
  composerSegments,
  selectedSkills,
  setComposerSegments,
  syncDraftToHost,
  asOfError,
  setAsOfError,
  onResearchAsOfChange,
  onPruneAttachedMemories,
  setCollabPickerOpen,
  setMaterialModalOpen,
  openExportLatest,
  startNew,
  run,
}: UseTerminalAutocompleteArgs) {
  const [pinnedSkillIds, setPinnedSkillIds] = useState<string[]>([]);
  const [acMode, setAcMode] = useState<'mention' | 'skill' | 'slash' | 'asof' | null>(null);
  const [acQuery, setAcQuery] = useState('');
  const [acIndex, setAcIndex] = useState(0);
  const [activeTrigger, setActiveTrigger] = useState<ActiveTrigger | null>(null);
  const [skillCatalog, setSkillCatalog] = useState<FinGPTSkillItem[]>([]);
  const [skillCatalogLoading, setSkillCatalogLoading] = useState(false);
  const [mentionData, setMentionData] = useState<MentionsResponse | null>(null);
  const [mentionLoading, setMentionLoading] = useState(false);
  const [mentionCategory, setMentionCategory] = useState('全部');
  const [recentMentionTickers, setRecentMentionTickers] = useState<RecentMentionTicker[]>(() =>
    loadRecentMentionTickers(),
  );
  const mentionAbortRef = useRef<AbortController | null>(null);
  const mentionTimerRef = useRef<number | null>(null);
  const [asOfPickerOpen, setAsOfPickerOpen] = useState(false);

  const mountedPinnedKey = (mountedCapabilities?.pinnedSkills || []).map((s) => s.id).join(',');
  useEffect(() => {
    if (!mountedPinnedKey) {
      setPinnedSkillIds([]);
      return;
    }
    const items = mountedCapabilities?.pinnedSkills || [];
    setPinnedSkillIds(items.map((s) => s.id));
  }, [sessionId, mountedPinnedKey]);

  const ensureSkillCatalogLoaded = () => {
    const api = m2ApiRef.current;
    if (!api?.listSkills || skillCatalog.length > 0) return;
    setSkillCatalogLoading(true);
    void api
      .listSkills('')
      .then((items) => setSkillCatalog(items))
      .catch(() => {})
      .finally(() => setSkillCatalogLoading(false));
  };

  const fetchMentionsDebounced = (query: string) => {
    if (mentionTimerRef.current) {
      window.clearTimeout(mentionTimerRef.current);
      mentionTimerRef.current = null;
    }
    mentionAbortRef.current?.abort();
    const api = m2ApiRef.current;
    if (!api?.searchMentions) {
      setMentionData(buildLocalFallbackMentions(workspaceFiles, query));
      setMentionLoading(false);
      return;
    }
    setMentionLoading(true);
    const runFetch = () => {
      const abort = typeof AbortController !== 'undefined' ? new AbortController() : null;
      mentionAbortRef.current = abort;
      void api
        .searchMentions!(query, { sessionId, limit: 16, signal: abort?.signal })
        .then((res) => {
          if (!abort?.signal.aborted) setMentionData(res);
        })
        .catch(() => {
          if (!abort?.signal.aborted) setMentionData(buildLocalFallbackMentions(workspaceFiles, query));
        })
        .finally(() => {
          if (!abort?.signal.aborted) setMentionLoading(false);
        });
    };
    mentionTimerRef.current = window.setTimeout(runFetch, 120);
  };

  useEffect(
    () => () => {
      if (mentionTimerRef.current) window.clearTimeout(mentionTimerRef.current);
      mentionAbortRef.current?.abort();
    },
    [],
  );

  useEffect(() => {
    const handler = () => {
      setComposerSegments((prev) => {
        const next = normalizeSegments([...prev, { kind: 'text', text: prev.length ? ' $' : '$' }]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      setAsOfPickerOpen(false);
      setAcMode('skill');
      setAcQuery('');
      setAcIndex(0);
      ensureSkillCatalogLoaded();
      requestAnimationFrame(() => composerRef.current?.focus());
    };
    window.addEventListener('rwb:fingpt-open-skill-picker', handler);
    return () => window.removeEventListener('rwb:fingpt-open-skill-picker', handler);
  }, [skillCatalog.length]);

  const handleAsOfPick = (nextDate: string) => {
    if (nextDate) {
      const parsed = parseAsOfDate(nextDate);
      if (!parsed.ok) {
        setAsOfError(parsed.error);
        return;
      }
      nextDate = parsed.date;
      setAsOfError('');
    }
    onResearchAsOfChange?.(nextDate);
    if (m2ApiRef.current?.updateContext && sessionId) {
      void run(async () => {
        await m2ApiRef.current!.updateContext!(nextDate ? { asOf: nextDate } : { clearAsOf: true });
      });
    }
    if (nextDate) setAsOfPickerOpen(false);
  };

  const handlePickMention = (item: MentionRowItem) => {
    if (item.rowKind === 'ticker' && item.token.symbol) {
      setRecentMentionTickers(
        saveRecentMentionTicker({
          symbol: item.token.symbol,
          name: item.title,
          market: item.token.market,
          assetType: item.token.asset_type,
          subtitle: item.subtitle,
        }),
      );
      if (compareMode) {
        const nextSym = item.token.symbol.trim().toUpperCase();
        setCompareTickers((prev) => {
          if (prev.some((t) => t.symbol.trim().toUpperCase() === nextSym) || prev.length >= 6) return prev;
          return [
            ...prev,
            {
              symbol: item.token.symbol!,
              name: item.title || item.token.symbol!,
              market: item.token.market,
              asset_type: item.token.asset_type,
            },
          ];
        });
        if (activeTrigger?.kind === 'mention' && activeTrigger.rawMatch) {
          setComposerSegments((prev) => {
            const next = normalizeSegments(
              prev.map((seg, idx) => {
                if (idx !== activeTrigger.segmentIndex || seg.kind !== 'text') return seg;
                const raw = seg.text || '';
                const before = raw.slice(0, activeTrigger.startIndex);
                const after = raw.slice(activeTrigger.startIndex + activeTrigger.rawMatch.length);
                return { ...seg, text: `${before}${after}` };
              }),
            );
            syncDraftToHost(serializeComposerSegments(next).plainText);
            return next;
          });
        }
        setAcMode(null);
        setActiveTrigger(null);
        setAcQuery('');
        setAcIndex(0);
        setMentionCategory('全部');
        return;
      }
    }
    composerRef.current?.insertToken(item.token, activeTrigger);
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    setMentionCategory('全部');
  };

  const handlePickSkill = (skill: FinGPTSkillItem) => {
    composerRef.current?.insertToken({ kind: 'skill', id: skill.id, label: skill.name || skill.id }, activeTrigger);
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
  };

  const handlePickAsOfPreset = (preset: AsOfPreset) => {
    composerRef.current?.insertToken({ kind: 'asof', id: preset.date, date: preset.date, label: preset.label }, activeTrigger);
    setAsOfError('');
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    handleAsOfPick(preset.date);
  };

  const handleRunSlashCommand = (cmdId: string) => {
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    if (cmdId === 'plan') {
      setComposerSegments((prev) => {
        const next = normalizeSegments(
          prev.map((seg) => (seg.kind === 'text' ? { ...seg, text: (seg.text || '').replace(/(?:^|\s)\/[^\s]*$/, '') } : seg)),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next = !planMode;
      if (next) {
        if (deepResearch) toggleDeepResearch(false);
        toggleCompareMode(false);
      }
      setPlanMode(next);
      notifyToast(next ? '已开启「Plan」模式（先确认研究提纲，再单轮执行）' : '已关闭「Plan」模式');
      requestAnimationFrame(() => composerRef.current?.focus());
      return;
    }
    if (cmdId === 'compare') {
      setComposerSegments((prev) => {
        const next = normalizeSegments(
          prev.map((seg) => (seg.kind === 'text' ? { ...seg, text: (seg.text || '').replace(/(?:^|\s)\/[^\s]*$/, '') } : seg)),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      toggleCompareMode(!compareMode);
      requestAnimationFrame(() => composerRef.current?.focus());
      return;
    }
    if (cmdId === 'asof') {
      setComposerSegments((prev) => {
        const cleaned = prev.map((seg) =>
          seg.kind === 'text' ? { ...seg, text: (seg.text || '').replace(/^\s*\/[^\s]*$/, '') } : seg,
        );
        const next = normalizeSegments([...cleaned, { kind: 'text', text: '/asof ' }]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      setAsOfPickerOpen(false);
      setAcMode('asof');
      setAcQuery('');
      setAcIndex(0);
      requestAnimationFrame(() => composerRef.current?.focus());
      return;
    }
    if (cmdId === 'deep') {
      setComposerSegments((prev) => {
        const next = normalizeSegments(
          prev.map((seg) => (seg.kind === 'text' ? { ...seg, text: (seg.text || '').replace(/(?:^|\s)\/[^\s]*$/, '') } : seg)),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next = !deepResearch;
      toggleDeepResearch(next);
      notifyToast(next ? '已开启「深度研究」（首轮先确认研究提纲，再分章并行深研）' : '已关闭「深度研究」，恢复常规对话');
      requestAnimationFrame(() => composerRef.current?.focus());
      return;
    }
    setComposerSegments([]);
    syncDraftToHost('');
    if (cmdId === 'collab') {
      setCollabPickerOpen(true);
      return;
    }
    if (cmdId === 'model') {
      const trigger = composerAnchorRef.current?.querySelector<HTMLButtonElement>('.fg-picker-trigger');
      if (trigger) trigger.click();
      else composerAnchorRef.current?.querySelector<HTMLSelectElement>('.fg-model')?.focus();
      return;
    }
    if (cmdId === 'attach') {
      if (m2Enabled) setMaterialModalOpen(true);
      else attachRef.current?.click();
      return;
    }
    if (cmdId === 'export') {
      openExportLatest();
      return;
    }
    if (cmdId === 'clear') {
      startNew();
    }
  };

  const normalizedAcQuery = acQuery.trim().toLowerCase();
  const allMentionRows = buildOrderedMentionRows(mentionData, acQuery, recentMentionTickers);
  const mentionCategories = Array.from(new Set(allMentionRows.map((r) => r.groupLabel)));
  const activeMentionCategory =
    mentionCategory === '全部' || mentionCategories.includes(mentionCategory) ? mentionCategory : '全部';
  const orderedMentionRows =
    activeMentionCategory === '全部' ? allMentionRows : allMentionRows.filter((r) => r.groupLabel === activeMentionCategory);
  const asOfPresets = getAsOfPresets();
  const filteredSkills = skillCatalog.filter(
    (sk) =>
      !normalizedAcQuery ||
      sk.name.toLowerCase().includes(normalizedAcQuery) ||
      sk.id.toLowerCase().includes(normalizedAcQuery) ||
      (sk.description || '').toLowerCase().includes(normalizedAcQuery) ||
      (sk.category || '').toLowerCase().includes(normalizedAcQuery) ||
      (sk.instituteGroupName || '').toLowerCase().includes(normalizedAcQuery),
  );
  const filteredSlashCommands = SLASH_COMMANDS.filter(
    (cmd) =>
      !normalizedAcQuery ||
      cmd.id.includes(normalizedAcQuery) ||
      cmd.command.includes(normalizedAcQuery) ||
      cmd.description.toLowerCase().includes(normalizedAcQuery),
  );
  const selectedSkillIdSet = new Set(selectedSkills);
  const activeAcCount =
    acMode === 'mention'
      ? orderedMentionRows.length
      : acMode === 'skill'
        ? filteredSkills.length
        : acMode === 'asof'
          ? asOfPresets.length
          : acMode === 'slash'
            ? filteredSlashCommands.length
            : 0;
  const clampedAcIndex = activeAcCount > 0 ? Math.min(acIndex, activeAcCount - 1) : 0;

  const handleSegmentsChange = (
    nextSegs: ComposerSegment[],
    meta: { convertedAsOfDate?: string; liveAsOfError?: string; trigger?: ActiveTrigger | null },
    _removedAttachmentIds: string[],
    nextMemIds: Set<string>,
  ) => {
    const prevMemCount = composerSegments.filter((s) => s.source_type === 'memory').length;
    if (prevMemCount > nextMemIds.size) {
      onPruneAttachedMemories(nextMemIds);
    }
    setComposerSegments(nextSegs);
    syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
    if (meta.convertedAsOfDate) {
      setAsOfError('');
      setAcMode(null);
      setActiveTrigger(null);
      handleAsOfPick(meta.convertedAsOfDate);
      return;
    }
    if (meta.liveAsOfError) {
      setAsOfError(meta.liveAsOfError);
    } else if (asOfError && !findInvalidAsOfError(nextSegs)) {
      setAsOfError('');
    }
    if (!m2Enabled || local) {
      if (acMode) {
        setAcMode(null);
        setActiveTrigger(null);
        setAcQuery('');
      }
      return;
    }
    if (meta.trigger) {
      setAsOfPickerOpen(false);
      setActiveTrigger(meta.trigger);
      setAcMode(meta.trigger.kind);
      setAcQuery(meta.trigger.query);
      setAcIndex(0);
      if (meta.trigger.kind === 'skill') ensureSkillCatalogLoaded();
      else if (meta.trigger.kind === 'mention') fetchMentionsDebounced(meta.trigger.query);
    } else if (acMode) {
      setAcMode(null);
      setActiveTrigger(null);
      setAcQuery('');
    }
  };

  const handleLiveTriggerChange = (liveTrigger: ActiveTrigger | null) => {
    if (!m2Enabled || local || !liveTrigger) return;
    setAsOfPickerOpen(false);
    setActiveTrigger(liveTrigger);
    setAcMode(liveTrigger.kind);
    setAcQuery(liveTrigger.query);
    setAcIndex(0);
    if (liveTrigger.kind === 'skill') ensureSkillCatalogLoaded();
    else if (liveTrigger.kind === 'mention') fetchMentionsDebounced(liveTrigger.query);
  };

  const handleComposerKeyDown = (event: React.KeyboardEvent, collabPickerOpen: boolean) => {
    if (acMode && activeAcCount > 0) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        event.stopPropagation();
        setAcIndex((prev) => (prev + 1) % activeAcCount);
        return;
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault();
        event.stopPropagation();
        setAcIndex((prev) => (prev - 1 + activeAcCount) % activeAcCount);
        return;
      }
      if ((event.key === 'Enter' || event.key === 'Tab') && !event.shiftKey) {
        event.preventDefault();
        event.stopPropagation();
        if (acMode === 'mention' && orderedMentionRows[clampedAcIndex]) {
          handlePickMention(orderedMentionRows[clampedAcIndex]);
        } else if (acMode === 'skill' && filteredSkills[clampedAcIndex]) {
          handlePickSkill(filteredSkills[clampedAcIndex]);
        } else if (acMode === 'asof' && asOfPresets[clampedAcIndex]) {
          handlePickAsOfPreset(asOfPresets[clampedAcIndex]);
        } else if (acMode === 'slash' && filteredSlashCommands[clampedAcIndex]) {
          handleRunSlashCommand(filteredSlashCommands[clampedAcIndex].id);
        }
        return;
      }
    }
    if (event.key === 'Escape' && (acMode || asOfPickerOpen || collabPickerOpen)) {
      event.preventDefault();
      event.stopPropagation();
      setAcMode(null);
      setActiveTrigger(null);
      setAsOfPickerOpen(false);
      setCollabPickerOpen(false);
    }
  };

  return {
    pinnedSkillIds,
    acMode,
    setAcMode,
    acQuery,
    acIndex,
    setAcIndex,
    setActiveTrigger,
    skillCatalog,
    skillCatalogLoading,
    mentionLoading,
    mentionCategory,
    setMentionCategory,
    asOfPickerOpen,
    setAsOfPickerOpen,
    ensureSkillCatalogLoaded,
    orderedMentionRows,
    mentionCategories,
    activeMentionCategory,
    asOfPresets,
    filteredSkills,
    filteredSlashCommands,
    selectedSkillIdSet,
    clampedAcIndex,
    handlePickMention,
    handlePickSkill,
    handlePickAsOfPreset,
    handleRunSlashCommand,
    handleAsOfPick,
    handleSegmentsChange,
    handleLiveTriggerChange,
    handleComposerKeyDown,
  };
}
