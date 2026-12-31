import type React from 'react';
import {
  findInvalidAsOfError,
  serializeComposerSegments,
  type ComposerSegment,
} from '../../FinGPTRichComposer';
import { resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import type {
  CollaborationConfig,
  CollaborationWorkerSelection,
  CompareWindowId,
  FocusSelection,
  InlineTokenPayload,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
} from '../../fingpt-m2-types';
import { DEFAULT_COMPARE_DIMENSIONS } from '../FinGPTCompareBar';
import {
  buildMemoryContextBlock,
  safeImagePreviewSrc,
  synthesizePromptFromQuotes,
} from '../fingpt-helpers';
import type {
  Answer,
  DataResult,
  MemoryRecallItem,
  TerminalModel,
  WorkspaceFile,
} from '../fingpt-types';
import type { PendingTurnImage } from './terminal-helpers';

export interface UseTerminalSubmitArgs {
  t: TerminalModel;
  sessionId?: string;
  researchAsOf?: string;
  m2Enabled: boolean;
  enabled: boolean;
  local: boolean;
  deepResearch: boolean;
  planMode: boolean;
  setPlanMode: React.Dispatch<React.SetStateAction<boolean>>;
  compareMode: boolean;
  setCompareMode: React.Dispatch<React.SetStateAction<boolean>>;
  compareTickers: ReferencedTickerPayload[];
  setCompareTickers: React.Dispatch<React.SetStateAction<ReferencedTickerPayload[]>>;
  compareWindow: CompareWindowId;
  compareStartDate: string;
  compareEndDate: string;
  pinnedSkillIds: string[];
  collabEnabled: boolean;
  collabWorkers: CollaborationWorkerSelection[];
  composerSegments: ComposerSegment[];
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
  syncDraftToHost: (nextPlainText: string) => void;
  composerImageInputs: WorkspaceFile[];
  imageAttachments: Array<{ id: string; name: string }>;
  hasUploadedImages: boolean;
  localImagePreviews: Record<string, string>;
  attachedMemories: MemoryRecallItem[];
  clearMemoriesAfterSubmit: () => void;
  asOfError: string;
  setAsOfError: React.Dispatch<React.SetStateAction<string>>;
  setPending: React.Dispatch<React.SetStateAction<string>>;
  setHideDesk: React.Dispatch<React.SetStateAction<boolean>>;
  setWorkspace: React.Dispatch<React.SetStateAction<string>>;
  setPinned: React.Dispatch<React.SetStateAction<number | undefined>>;
  setOutput: React.Dispatch<React.SetStateAction<DataResult | undefined>>;
  setPanel: React.Dispatch<React.SetStateAction<string>>;
  setRecord: React.Dispatch<React.SetStateAction<Answer | undefined>>;
  setAway: React.Dispatch<React.SetStateAction<boolean>>;
  followRef: React.MutableRefObject<boolean>;
  setPendingSentImagePaths: React.Dispatch<React.SetStateAction<string[]>>;
  setPendingTurnImages: React.Dispatch<React.SetStateAction<PendingTurnImage[]>>;
  setPendingInlineTokens: React.Dispatch<React.SetStateAction<InlineTokenPayload[]>>;
  fetchFor: (name: string, task: (signal: AbortSignal) => Promise<void>) => Promise<void>;
  run: (action: () => void | Promise<void>) => Promise<void>;
}

export function useTerminalSubmit({
  t,
  sessionId,
  researchAsOf,
  m2Enabled,
  enabled,
  local,
  deepResearch,
  planMode,
  setPlanMode,
  compareMode,
  setCompareMode,
  compareTickers,
  setCompareTickers,
  compareWindow,
  compareStartDate,
  compareEndDate,
  pinnedSkillIds,
  collabEnabled,
  collabWorkers,
  composerSegments,
  setComposerSegments,
  syncDraftToHost,
  composerImageInputs,
  imageAttachments,
  hasUploadedImages,
  localImagePreviews,
  attachedMemories,
  clearMemoriesAfterSubmit,
  asOfError,
  setAsOfError,
  setPending,
  setHideDesk,
  setWorkspace,
  setPinned,
  setOutput,
  setPanel,
  setRecord,
  setAway,
  followRef,
  setPendingSentImagePaths,
  setPendingTurnImages,
  setPendingInlineTokens,
  fetchFor,
  run,
}: UseTerminalSubmitArgs) {
  function submit(
    overrideQuestion?: string,
    overrideSegments?: ComposerSegment[],
    submitOpts?: { preserveComposer?: boolean },
  ) {
    const preserveComposer = Boolean(submitOpts?.preserveComposer);
    const currentSegs =
      overrideQuestion !== undefined
        ? [{ kind: 'text' as const, text: overrideQuestion }]
        : overrideSegments !== undefined
          ? overrideSegments
          : composerSegments;
    const serialized = serializeComposerSegments(currentSegs);
    const activeQuotes = serialized.focusSelections;
    const trimmedPrompt = (overrideQuestion !== undefined ? overrideQuestion : serialized.prompt).trim();
    const rawQuestion =
      trimmedPrompt ||
      (overrideQuestion === undefined && activeQuotes.length > 0 ? synthesizePromptFromQuotes(activeQuotes) : '') ||
      (overrideQuestion === undefined && !preserveComposer && hasUploadedImages ? '请分析已上传的图片。' : '');
    const useCompareWorkflow = overrideQuestion === undefined && !preserveComposer && compareMode;
    const mergedReferencedTickers: ReferencedTickerPayload[] = (() => {
      const base = useCompareWorkflow ? [...compareTickers, ...serialized.referencedTickers] : serialized.referencedTickers;
      const seen = new Set<string>();
      const out: ReferencedTickerPayload[] = [];
      for (const item of base) {
        const key = String(item.symbol || '').trim().toUpperCase();
        if (!key || seen.has(key)) continue;
        seen.add(key);
        out.push(item);
      }
      return out;
    })();
    const hasProseText =
      overrideQuestion !== undefined ? Boolean(overrideQuestion.trim()) : serialized.plainText.trim().length > 0;
    let baseQuestion = rawQuestion;
    if (useCompareWorkflow && !hasProseText && mergedReferencedTickers.length >= 2) {
      const tickerList = mergedReferencedTickers
        .map((item) => (item.name && item.name !== item.symbol ? `${item.name}(${item.symbol})` : item.symbol))
        .filter(Boolean);
      baseQuestion = `对 ${tickerList.join('、')} 进行横向对比分析`;
    }
    const memoryBlock = overrideQuestion === undefined && !preserveComposer ? buildMemoryContextBlock(attachedMemories) : '';
    const question = memoryBlock && baseQuestion ? `${baseQuestion}\n\n${memoryBlock}` : baseQuestion;
    if (overrideQuestion === undefined) {
      const invalidErr = findInvalidAsOfError(currentSegs);
      if (invalidErr) {
        setAsOfError(invalidErr);
        return;
      }
      if (!preserveComposer && asOfError) return;
    }
    if (!enabled || t.errorReading || !question) return;
    if (!preserveComposer) setAsOfError('');
    if (local) {
      void fetchFor('lookup', async (signal) => {
        const result = await t.lookup(question, signal);
        if (signal.aborted) return;
        const answer = t.summarize(question, result);
        setOutput(result);
        setWorkspace('refs');
        setHideDesk(false);
        setPanel('');
        setRecord(answer);
        followRef.current = true;
        setAway(false);
      });
      return;
    }
    followRef.current = true;
    void run(async () => {
      if (!t.ready) throw new Error('请先配置工作台模型，或选择「本地检索」直接查 DataHub。');
      setPending(question);
      setHideDesk(false);
      setWorkspace('refs');
      setPinned(undefined);
      const sendSkillIds = Array.from(new Set([...serialized.selectedSkills, ...pinnedSkillIds]));
      const currentFocusList: FocusSelection[] = activeQuotes;
      const currentFocus = currentFocusList[0] || null;
      const effectiveAsOf = serialized.asOfDate || researchAsOf || undefined;
      const activeCollab: CollaborationConfig | undefined =
        m2Enabled && !local && collabEnabled && collabWorkers.length > 0
          ? { enabled: true, workers: collabWorkers.slice(0, 2) }
          : undefined;
      const isFirstTurnInSession = t.messages.length === 0;
      const autoPlanForDeep = Boolean(
        m2Enabled && !local && deepResearch && !useCompareWorkflow && isFirstTurnInSession && !activeCollab,
      );
      const effectivePlanFirst = Boolean((!preserveComposer && planMode) || serialized.planFirst || autoPlanForDeep);
      const turnImageFiles = overrideQuestion === undefined && !preserveComposer ? composerImageInputs : [];
      const turnImageAtts = overrideQuestion === undefined && !preserveComposer ? imageAttachments : [];
      const imageInlineTokens: InlineTokenPayload[] = [
        ...turnImageFiles.map((f) => ({
          kind: 'file' as const,
          id: f.path,
          path: f.path,
          label: f.title || f.name,
          source_type: 'image_attachment',
        })),
        ...turnImageAtts.map((a) => ({
          kind: 'file' as const,
          id: a.id,
          path: a.id,
          label: a.name,
          source_type: 'image_attachment',
        })),
      ];
      const baseInlineTokens = serialized.inlineTokens;
      const effectiveInlineTokens = imageInlineTokens.length
        ? [...imageInlineTokens, ...baseInlineTokens]
        : baseInlineTokens;
      const hasRichTokens = effectiveInlineTokens.some((tok) => tok.kind !== 'text');
      const sentImagePathsThisTurn = turnImageFiles.map((f) => f.path);
      const optimisticImagesThisTurn: PendingTurnImage[] = [
        ...turnImageFiles.map((f) => ({
          path: f.path,
          name: f.title || f.name,
          src: safeImagePreviewSrc(
            localImagePreviews[f.name] ||
              f.previewUrl ||
              (sessionId ? resolveFinGPTWorkspaceHref(f.path, sessionId) : '') ||
              '',
          ),
        })),
        ...turnImageAtts.map((a) => ({
          path: a.id,
          name: a.name,
          src: safeImagePreviewSrc(localImagePreviews[a.name] || ''),
        })),
      ];
      if (sentImagePathsThisTurn.length) {
        setPendingSentImagePaths((prev) => Array.from(new Set([...prev, ...sentImagePathsThisTurn])));
      }
      if (optimisticImagesThisTurn.length) {
        setPendingTurnImages(optimisticImagesThisTurn);
      }
      setPendingInlineTokens(baseInlineTokens);
      const memoryMaterials: ReferencedMaterialPayload[] =
        overrideQuestion === undefined && !preserveComposer
          ? attachedMemories
              .filter((m): m is MemoryRecallItem & { kind: 'report' | 'knowledge' } => m.kind === 'report' || m.kind === 'knowledge')
              .map((m) => ({ source_type: m.kind, id: m.id, title: m.title, ...(m.version ? { version: m.version } : {}) }))
          : [];
      const mergedReferencedMaterials = [
        ...serialized.referencedMaterials,
        ...memoryMaterials.filter(
          (mm) => !serialized.referencedMaterials.some((ex) => ex.source_type === mm.source_type && ex.id === mm.id),
        ),
      ];
      try {
        if (m2Enabled) {
          await t.send(question, {
            deepResearch,
            ...(effectivePlanFirst ? { planFirst: true } : {}),
            ...(useCompareWorkflow
              ? {
                  compareMode: true,
                  compareOptions: {
                    window: compareWindow,
                    dimensions: DEFAULT_COMPARE_DIMENSIONS,
                    ...(compareWindow === 'custom' && compareStartDate ? { start_date: compareStartDate } : {}),
                    ...(compareWindow === 'custom' && compareEndDate ? { end_date: compareEndDate } : {}),
                  },
                }
              : {}),
            ...(sendSkillIds.length ? { selectedSkills: sendSkillIds } : {}),
            ...(pinnedSkillIds.length ? { pinnedSkills: pinnedSkillIds } : {}),
            ...(mergedReferencedTickers.length ? { referencedTickers: mergedReferencedTickers } : {}),
            ...(mergedReferencedMaterials.length ? { referencedMaterials: mergedReferencedMaterials } : {}),
            ...(hasRichTokens ? { inlineTokens: effectiveInlineTokens } : {}),
            ...(effectiveAsOf ? { asOf: effectiveAsOf } : {}),
            ...(currentFocus ? { focusSelection: currentFocus } : {}),
            ...(currentFocusList.length ? { focusSelections: currentFocusList } : {}),
            ...(activeCollab ? { collaboration: activeCollab } : {}),
          });
        } else {
          await t.send(question);
        }
        if (!preserveComposer) {
          setComposerSegments([]);
          syncDraftToHost('');
          setPlanMode(false);
          setCompareMode(false);
          setCompareTickers([]);
          clearMemoriesAfterSubmit();
        }
      } catch (err) {
        if (sentImagePathsThisTurn.length) {
          const rollback = new Set(sentImagePathsThisTurn);
          setPendingSentImagePaths((prev) => prev.filter((path) => !rollback.has(path)));
        }
        throw err;
      } finally {
        setPending('');
        setPendingTurnImages([]);
        setPendingInlineTokens([]);
      }
    });
  }

  return { submit };
}
