import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { notifyToast } from '../../../components';
import type {
  ActiveTrigger,
  ComposerSegment,
  FinGPTRichComposerHandle,
} from '../../../FinGPTRichComposer';
import {
  clearOfficeThread,
  reportRequest,
  runDeterministicRulesCheck,
  type DeterministicRulesIssue,
  type OfficeCompanionTurn,
  type OfficeOperation,
  type Period,
  type Revision,
} from '../../../report-editor-api';
import {
  buildLocalMentionItems,
  fetchRemoteMentions,
  fetchRemoteSkills,
  filterReportSlashCommands,
  type CompanionTurnV3,
  type ReportAutocompleteItem,
} from '../report-companion-tokens';
import { STARTER_ACTIONS, type LiveStreamState } from './sidebarHelpers';

export function useSidebarActions({
  api,
  run,
  docKey,
  filename,
  workbook,
  activeSectionLabel,
  books,
  history,
  streaming,
  segments,
  setSegments,
  activeTrigger,
  setActiveTrigger,
  composerRef,
  onTurnsChange,
  setLive,
  setError,
}: {
  api: string;
  run: Period;
  docKey: string;
  filename: string;
  workbook: string;
  activeSectionLabel: string;
  books: string[];
  history: Revision[];
  streaming: boolean;
  segments: ComposerSegment[];
  setSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
  activeTrigger: ActiveTrigger | null;
  setActiveTrigger: React.Dispatch<React.SetStateAction<ActiveTrigger | null>>;
  composerRef: React.RefObject<FinGPTRichComposerHandle | null>;
  onTurnsChange: (updater: (prev: OfficeCompanionTurn[]) => OfficeCompanionTurn[]) => void;
  setLive: React.Dispatch<React.SetStateAction<LiveStreamState | null>>;
  setError: React.Dispatch<React.SetStateAction<string>>;
}) {
  const [acIndex, setAcIndex] = useState(0);
  const [remoteMentions, setRemoteMentions] = useState<ReportAutocompleteItem[]>([]);
  const [remoteTickers, setRemoteTickers] = useState<ReportAutocompleteItem[]>([]);
  const [remoteSkills, setRemoteSkills] = useState<ReportAutocompleteItem[]>([]);
  const [plusMenuOpen, setPlusMenuOpen] = useState(false);
  const [savingRuleTurnId, setSavingRuleTurnId] = useState<string | null>(null);
  const [quickChecking, setQuickChecking] = useState(false);
  const [quickCheckDone, setQuickCheckDone] = useState(false);
  const [quickIssues, setQuickIssues] = useState<DeterministicRulesIssue[]>([]);
  const [clearing, setClearing] = useState(false);
  const plusMenuRef = useRef<HTMLDivElement>(null);

  const handleQuickCheck = useCallback(async () => {
    if (quickChecking) return;
    setQuickChecking(true);
    try {
      const res = await runDeterministicRulesCheck(api, run.id, {
        filename: filename || undefined,
        workbook: workbook || undefined,
      });
      setQuickIssues(res.issues || []);
      setQuickCheckDone(true);
      notifyToast(
        (res.issues || []).length
          ? `检查完成，发现 ${res.issues.length} 处需核对项`
          : '检查通过，暂未发现数据或口径问题',
        { tone: (res.issues || []).length ? 'warning' : 'success' },
      );
    } catch (err) {
      notifyToast((err as Error).message || '全文检查失败', { tone: 'error' });
    } finally {
      setQuickChecking(false);
    }
  }, [api, run.id, filename, workbook, quickChecking]);

  const handleCopyTurn = useCallback(async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      notifyToast('已复制 FinGPT 回复', { tone: 'success' });
    } catch {
      notifyToast('复制失败，请手动选中复制', { tone: 'info' });
    }
  }, []);

  const handleSaveTurnAsRule = useCallback(
    async (turn: CompanionTurnV3) => {
      if (savingRuleTurnId) return;
      setSavingRuleTurnId(turn.turn_id);
      try {
        const replaceOp = (turn.operations || []).find(
          (o): o is Extract<OfficeOperation, { kind: 'word_replace_paragraph' }> =>
            o.kind === 'word_replace_paragraph' && Boolean(o.original_text && o.new_text),
        );
        if (replaceOp) {
          await reportRequest(`${api}/report-style-rules`, {
            method: 'POST',
            body: JSON.stringify({
              mode: 'propose_from_diff',
              title: (replaceOp.reason || `${run.period || '报告'}修订偏好`).slice(0, 60),
              category: 'writing',
              section_scope: activeSectionLabel || '全部章节',
              before_text: replaceOp.original_text,
              after_text: replaceOp.new_text,
              source_kind: 'manual_edit',
              status: 'proposed',
            }),
          });
        } else {
          await reportRequest(`${api}/report-style-rules`, {
            method: 'POST',
            body: JSON.stringify({
              mode: 'create',
              title: `${activeSectionLabel || '报告'}写作偏好`.slice(0, 60),
              category: 'writing',
              section_scope: activeSectionLabel || '全部章节',
              rule_text: (turn.content || '').trim().slice(0, 600),
              source_kind: 'custom',
              status: 'proposed',
            }),
          });
        }
        notifyToast('已沉淀为待确认写作规则，可在「写作规则」中确认生效', { tone: 'success' });
      } catch (err) {
        notifyToast((err as Error).message || '沉淀写作规则失败', { tone: 'error' });
      } finally {
        setSavingRuleTurnId(null);
      }
    },
    [api, run.period, activeSectionLabel, savingRuleTurnId],
  );

  useEffect(() => {
    if (!plusMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (plusMenuRef.current && !plusMenuRef.current.contains(e.target as Node)) {
        setPlusMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPlusMenuOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [plusMenuOpen]);

  useEffect(() => {
    if (!activeTrigger || (activeTrigger.kind !== 'mention' && activeTrigger.kind !== 'skill')) {
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      if (activeTrigger.kind === 'mention') {
        void fetchRemoteMentions(api, activeTrigger.query, controller.signal).then((res) => {
          setRemoteMentions(res.mentionItems);
        });
      } else if (activeTrigger.kind === 'skill') {
        void Promise.all([
          fetchRemoteSkills(api, activeTrigger.query, controller.signal),
          fetchRemoteMentions(api, activeTrigger.query, controller.signal),
        ]).then(([skills, mentions]) => {
          setRemoteSkills(skills);
          setRemoteTickers(mentions.tickerItems);
        });
      }
    }, 120);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [api, activeTrigger?.kind, activeTrigger?.query]);

  const autocompleteItems = useMemo<ReportAutocompleteItem[]>(() => {
    if (!activeTrigger) return [];
    if (activeTrigger.kind === 'slash') {
      return filterReportSlashCommands(activeTrigger.query);
    }
    if (activeTrigger.kind === 'mention') {
      const local = buildLocalMentionItems({
        query: activeTrigger.query,
        books,
        artifacts: run.artifacts || [],
        history,
        currentPeriod: run.period,
      });
      return [...local, ...remoteMentions].slice(0, 12);
    }
    if (activeTrigger.kind === 'skill') {
      return [...remoteTickers, ...remoteSkills].slice(0, 12);
    }
    return [];
  }, [
    activeTrigger,
    books,
    run.artifacts,
    run.period,
    history,
    remoteMentions,
    remoteTickers,
    remoteSkills,
  ]);

  useEffect(() => {
    setAcIndex(0);
  }, [activeTrigger?.kind, activeTrigger?.query, autocompleteItems.length]);

  const stageCommandToken = useCallback(
    (command: string, label: string, stripTrigger?: ActiveTrigger | null) => {
      setSegments((prev) => {
        const cleaned = prev
          .map((seg, idx) => {
            if (
              stripTrigger &&
              idx === stripTrigger.segmentIndex &&
              seg.kind === 'text' &&
              typeof seg.text === 'string'
            ) {
              const before = seg.text.slice(0, stripTrigger.startIndex);
              const after = seg.text.slice(
                stripTrigger.startIndex + stripTrigger.rawMatch.length,
              );
              return { ...seg, text: `${before}${after}` };
            }
            return seg;
          })
          .filter(
            (seg) =>
              seg.kind !== 'plan' &&
              (seg.kind !== 'text' || Boolean((seg.text || '').trim())),
          );
        return cleaned.length > 0
          ? [{ kind: 'plan', id: command, label }, { kind: 'text', text: ' ' }, ...cleaned]
          : [{ kind: 'plan', id: command, label }, { kind: 'text', text: ' ' }];
      });
      setActiveTrigger(null);
      window.requestAnimationFrame(() => composerRef.current?.focus());
    },
    [setSegments, setActiveTrigger, composerRef],
  );

  const selectAutocompleteItem = useCallback(
    (item: ReportAutocompleteItem) => {
      if (item.triggerKind === 'slash' && item.slashCommand) {
        const starter = STARTER_ACTIONS.find(
          (a) => a.command.toLowerCase() === item.slashCommand!.command.toLowerCase(),
        );
        const chipLabel =
          starter?.title ||
          (item.slashCommand.command === '/compliance' ? '合规自检' : item.slashCommand.label);
        stageCommandToken(item.slashCommand.command, chipLabel, activeTrigger);
        return;
      }
      if (item.token) {
        composerRef.current?.insertToken(item.token, activeTrigger);
        setActiveTrigger(null);
      }
    },
    [activeTrigger, stageCommandToken, composerRef, setActiveTrigger],
  );

  const handleClear = useCallback(async () => {
    if (streaming || clearing) return;
    setClearing(true);
    setError('');
    try {
      await clearOfficeThread(api, docKey);
      onTurnsChange(() => []);
      setLive(null);
      notifyToast('已开启新对话', { tone: 'info' });
    } catch (err) {
      setError((err as Error).message || '清空对话失败');
    } finally {
      setClearing(false);
    }
  }, [api, docKey, streaming, clearing, onTurnsChange, setLive, setError]);

  const openMentionTrigger = useCallback(() => {
    setPlusMenuOpen(false);
    const hasPrev = segments.length > 0;
    const nextSegIdx = segments.length;
    const nextText = hasPrev ? ' @' : '@';
    setSegments((prev) => [...prev, { kind: 'text', text: prev.length ? ' @' : '@' }]);
    setActiveTrigger({
      kind: 'mention',
      query: '',
      rawMatch: '@',
      startIndex: nextText.indexOf('@'),
      segmentIndex: nextSegIdx,
    });
    composerRef.current?.focus();
  }, [segments.length, setSegments, setActiveTrigger, composerRef]);

  return {
    acIndex,
    setAcIndex,
    autocompleteItems,
    plusMenuOpen,
    setPlusMenuOpen,
    plusMenuRef,
    savingRuleTurnId,
    quickChecking,
    quickCheckDone,
    quickIssues,
    clearing,
    handleQuickCheck,
    handleCopyTurn,
    handleSaveTurnAsRule,
    stageCommandToken,
    selectAutocompleteItem,
    handleClear,
    openMentionTrigger,
  };
}
