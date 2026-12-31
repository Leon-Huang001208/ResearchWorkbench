import type React from 'react';
import { useEffect, useRef, useState } from 'react';
import { notifyToast } from '../../components';
import {
  findInvalidAsOfError,
  serializeComposerSegments,
  type ComposerSegment,
} from '../../FinGPTRichComposer';
import { resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import type { FinGPTCrossReviewSubmitPayload } from '../../FinGPTCrossReviewModal';
import type { FinGPTM3Api, InlineTokenPayload } from '../../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../../workspace-types';
import type { PendingSteerState, WorkspaceFile } from '../fingpt-types';
import {
  consumeStreamBody,
  errorText,
  safeImagePreviewSrc,
  synthesizePromptFromQuotes,
} from '../fingpt-helpers';
import type { CrossReviewTargetState } from './terminal-helpers';

export interface UseTerminalHarnessActionsArgs {
  sessionId?: string;
  sessionFamily?: 'external_harness' | 'builtin' | null;
  running: boolean;
  terminalRunning: boolean;
  canSteer: boolean;
  readMode: string;
  deepResearch: boolean;
  researchAsOf?: string;
  activePicker?: NonNullable<FinGPTWorkspaceProps['harnessPickerData']>['active'];
  m3?: FinGPTM3Api;
  reopen?: () => Promise<void>;
  composerSegments: ComposerSegment[];
  serializedComposer: ReturnType<typeof serializeComposerSegments>;
  draft: string;
  composerImageInputs: WorkspaceFile[];
  imageAttachments: Array<{ id: string; name: string }>;
  localImagePreviews: Record<string, string>;
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
  syncDraftToHost: (nextPlainText: string) => void;
  setPendingSentImagePaths: React.Dispatch<React.SetStateAction<string[]>>;
  setProblem: React.Dispatch<React.SetStateAction<string>>;
  setAsOfError: React.Dispatch<React.SetStateAction<string>>;
  failed: (err: unknown) => void;
}

export function useTerminalHarnessActions({
  sessionId,
  sessionFamily,
  running,
  terminalRunning,
  canSteer,
  readMode,
  deepResearch,
  researchAsOf,
  activePicker,
  m3,
  reopen,
  composerSegments,
  serializedComposer,
  draft,
  composerImageInputs,
  imageAttachments,
  localImagePreviews,
  setComposerSegments,
  syncDraftToHost,
  setPendingSentImagePaths,
  setProblem,
  setAsOfError,
  failed,
}: UseTerminalHarnessActionsArgs) {
  const [steering, setSteering] = useState(false);
  const [pendingSteer, setPendingSteer] = useState<PendingSteerState | null>(null);
  const [resuming, setResuming] = useState(false);
  const [crossReviewTarget, setCrossReviewTarget] = useState<CrossReviewTargetState | null>(null);
  const [crossReviewing, setCrossReviewing] = useState(false);
  const [crossReviewError, setCrossReviewError] = useState('');
  const [rerunningBranchId, setRerunningBranchId] = useState('');

  const lastEventSeqRef = useRef<Map<string, number>>(new Map());
  const m3Ref = useRef(m3);
  m3Ref.current = m3;
  const reopenRef = useRef(reopen);
  reopenRef.current = reopen;

  useEffect(() => {
    setPendingSteer(null);
    setCrossReviewTarget(null);
    setCrossReviewError('');
  }, [sessionId]);

  // Auto-reconnect & resume live SSE stream when reloading/opening a running external-harness session
  useEffect(() => {
    const sid = sessionId;
    if (!sid || sessionFamily !== 'external_harness' || !terminalRunning) return;
    const afterSeq = lastEventSeqRef.current.get(sid) || 0;
    const abort = typeof AbortController !== 'undefined' ? new AbortController() : null;
    let activeHandle: { close: () => void; getLastSeq: () => number } | null = null;
    let closed = false;

    const handleEvent = (_eventType: string, payload: Record<string, unknown>, seq: number) => {
      if (seq > 0) {
        const prev = lastEventSeqRef.current.get(sid) || 0;
        if (seq > prev) lastEventSeqRef.current.set(sid, seq);
      }
      if (_eventType === 'steered' && typeof payload.instruction === 'string') {
        notifyToast('已收到纠偏指令，正在续写…');
      }
    };
    const handleDone = (finalEvt?: { lastSeq?: number }) => {
      if (finalEvt?.lastSeq) {
        const prev = lastEventSeqRef.current.get(sid) || 0;
        if (finalEvt.lastSeq > prev) lastEventSeqRef.current.set(sid, finalEvt.lastSeq);
      }
      if (!closed) void reopenRef.current?.();
    };

    if (m3Ref.current?.resumeStream) {
      activeHandle = m3Ref.current.resumeStream({
        afterSeq,
        onEvent: handleEvent,
        onDone: handleDone,
        signal: abort?.signal,
      });
    } else if (typeof globalThis.fetch === 'function') {
      const connectDirect = async (attempt = 0) => {
        if (closed || abort?.signal.aborted) return;
        const seqNow = lastEventSeqRef.current.get(sid) || 0;
        try {
          const res = await globalThis.fetch(
            `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/stream?after_seq=${seqNow}`,
            {
              method: 'GET',
              credentials: 'same-origin',
              headers: { Accept: 'text/event-stream' },
              ...(abort ? { signal: abort.signal } : {}),
            },
          );
          if (!res.ok) return;
          const out = await consumeStreamBody(res, {
            lastSeq: seqNow,
            onEvent: handleEvent,
            signal: abort?.signal,
          });
          if (out.lastSeq > seqNow) lastEventSeqRef.current.set(sid, out.lastSeq);
          if (closed || abort?.signal.aborted) return;
          if (out.terminal) {
            handleDone(out.terminal);
          } else if (attempt < 3) {
            window.setTimeout(() => void connectDirect(attempt + 1), 800 * (attempt + 1));
          }
        } catch {
          if (!closed && !abort?.signal.aborted && attempt < 3) {
            window.setTimeout(() => void connectDirect(attempt + 1), 800 * (attempt + 1));
          }
        }
      };
      void connectDirect(0);
    }

    return () => {
      closed = true;
      abort?.abort();
      activeHandle?.close();
    };
  }, [sessionId, sessionFamily, terminalRunning]);

  async function submitResume(opts?: { harnessId?: string; model?: string; reasoningEffort?: string }) {
    const sid = sessionId;
    if (!sid || resuming || running || sessionFamily !== 'external_harness') return;
    setResuming(true);
    setProblem('');
    notifyToast(opts?.harnessId ? '正在切换底座并从断点续跑…' : '正在从断点续跑…');
    try {
      const onEvent = (_eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
      };
      const activeSkillIds = serializedComposer.selectedSkills;
      if (m3Ref.current?.resumeTurn) {
        await m3Ref.current.resumeTurn({
          harnessId: opts?.harnessId,
          model: opts?.model,
          reasoningEffort: opts?.reasoningEffort,
          mode: readMode,
          ...(activeSkillIds.length ? { selectedSkills: activeSkillIds } : {}),
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/resume`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              ...(opts?.harnessId ? { harness_id: opts.harnessId } : {}),
              ...(opts?.model ? { model: opts.model } : {}),
              ...(opts?.reasoningEffort ? { reasoning_effort: opts.reasoningEffort } : {}),
              ...(readMode ? { mode: readMode } : {}),
              ...(activeSkillIds.length ? { selected_skills: activeSkillIds } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `断点续跑请求失败（HTTP ${res.status}）`;
          try {
            const payload = await res.json();
            if (typeof payload?.detail === 'string') errMsg = payload.detail;
            else if (typeof payload?.message === 'string') errMsg = payload.message;
          } catch {
            /* ignore */
          }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
    } catch (err) {
      failed(err);
    } finally {
      setResuming(false);
    }
  }

  async function submitCrossReview(payload: FinGPTCrossReviewSubmitPayload) {
    const sid = sessionId;
    if (!sid || crossReviewing || running || sessionFamily !== 'external_harness') return;
    setCrossReviewing(true);
    setCrossReviewError('');
    setProblem('');
    try {
      const onEvent = (_eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
      };
      setCrossReviewTarget(null);
      notifyToast('已发起独立交叉复核…');
      if (m3Ref.current?.startCrossReviewStream) {
        await m3Ref.current.startCrossReviewStream({
          targetTurnId: payload.targetTurnId,
          reviewerHarnessId: payload.reviewerHarnessId,
          reviewerModel: payload.reviewerModel,
          reviewerReasoningEffort: payload.reviewerReasoningEffort,
          perspective: payload.perspective,
          instructions: payload.instructions,
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/cross-review`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              reviewer_harness_id: payload.reviewerHarnessId,
              perspective: payload.perspective,
              ...(payload.targetTurnId ? { target_turn_id: payload.targetTurnId } : {}),
              ...(payload.reviewerModel ? { reviewer_model: payload.reviewerModel } : {}),
              ...(payload.reviewerReasoningEffort ? { reviewer_reasoning_effort: payload.reviewerReasoningEffort } : {}),
              ...(payload.instructions ? { instructions: payload.instructions } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `交叉复核请求失败（HTTP ${res.status}）`;
          try {
            const errPayload = await res.json();
            if (typeof errPayload?.detail === 'string') errMsg = errPayload.detail;
            else if (typeof errPayload?.message === 'string') errMsg = errPayload.message;
          } catch {
            /* ignore */
          }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      notifyToast('独立交叉复核已完成');
    } catch (err) {
      const msg = errorText(err);
      setCrossReviewError(msg);
      failed(err);
    } finally {
      setCrossReviewing(false);
    }
  }

  async function submitRerunBranch(payload: {
    branchId: string;
    turnId?: string;
    instruction?: string;
    refreshSynthesis?: boolean;
  }) {
    const sid = sessionId;
    if (!sid || running || crossReviewing || rerunningBranchId || sessionFamily !== 'external_harness') return;
    setRerunningBranchId(payload.branchId);
    setProblem('');
    let terminalStatus = '';
    let streamError = '';
    try {
      const onEvent = (eventType: string, evPayload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
        if (eventType === 'error' || eventType === 'collab_branch_failed') {
          const msg =
            typeof evPayload?.message === 'string'
              ? evPayload.message
              : typeof evPayload?.error === 'string'
                ? evPayload.error
                : '';
          if (msg) streamError = msg;
          terminalStatus = 'failed';
        } else if (eventType === 'done' || eventType === 'turn_end' || eventType === 'cancelled') {
          const st =
            typeof evPayload?.status === 'string'
              ? evPayload.status.toLowerCase()
              : eventType === 'cancelled'
                ? 'cancelled'
                : '';
          if (st) terminalStatus = st;
          if (typeof evPayload?.error === 'string' && evPayload.error) {
            streamError = evPayload.error;
          }
        }
      };
      notifyToast(payload.refreshSynthesis === false ? '已开始重跑本章…' : '已开始重跑本章并将在完成后刷新终稿…');
      if (m3Ref.current?.rerunBranch) {
        const res = await m3Ref.current.rerunBranch(payload.branchId, {
          turnId: payload.turnId,
          instruction: payload.instruction,
          refreshSynthesis: payload.refreshSynthesis,
          onEvent,
        });
        if (!terminalStatus && res?.status) {
          terminalStatus = String(res.status).toLowerCase();
        }
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/branches/${encodeURIComponent(payload.branchId)}/rerun`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              ...(payload.turnId ? { turn_id: payload.turnId } : {}),
              ...(payload.instruction ? { instruction: payload.instruction } : {}),
              refresh_synthesis: payload.refreshSynthesis !== false,
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `单章重跑请求失败（HTTP ${res.status}）`;
          try {
            const errPayload = await res.json();
            if (typeof errPayload?.error?.message === 'string') errMsg = errPayload.error.message;
            else if (typeof errPayload?.detail === 'string') errMsg = errPayload.detail;
            else if (typeof errPayload?.message === 'string') errMsg = errPayload.message;
          } catch {
            /* ignore */
          }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      if (terminalStatus === 'failed' || terminalStatus === 'error' || streamError) {
        const errMsg = streamError || '单章重跑失败';
        setProblem(errMsg);
        notifyToast(errMsg, { tone: 'error' });
      } else if (terminalStatus === 'stopped' || terminalStatus === 'cancelled') {
        notifyToast('已停止单章重跑');
      } else {
        notifyToast(payload.refreshSynthesis === false ? '单章重跑已完成' : '单章重跑与终稿刷新已完成');
      }
    } catch (err) {
      failed(err);
    } finally {
      setRerunningBranchId('');
    }
  }

  async function submitSteer(instructionText?: string, overrideSegments?: ComposerSegment[]): Promise<boolean> {
    const fromQueued = overrideSegments !== undefined;
    const sourceSegments = fromQueued ? overrideSegments : composerSegments;
    const sourceSerialized = fromQueued ? serializeComposerSegments(sourceSegments) : serializedComposer;
    const prevFocusList = sourceSerialized.focusSelections;
    const steerImageFiles = fromQueued ? [] : composerImageInputs;
    const steerImageAtts = fromQueued ? [] : imageAttachments;
    const clean =
      (instructionText ?? (sourceSerialized.prompt || draft)).trim() ||
      (prevFocusList.length > 0 ? synthesizePromptFromQuotes(prevFocusList) : '') ||
      (steerImageFiles.length > 0 || steerImageAtts.length > 0 ? '请结合新上传的图片调整当前研究。' : '');
    const sid = sessionId;
    if (!canSteer || !clean || steering || !sid) return false;
    const invalidErr = findInvalidAsOfError(sourceSegments);
    if (invalidErr) {
      setAsOfError(invalidErr);
      return false;
    }
    setSteering(true);
    setProblem('');
    setAsOfError('');
    const prevSegments = composerSegments;
    const prevFocus = prevFocusList[0] || null;
    const steerImageTokens: InlineTokenPayload[] = [
      ...steerImageFiles.map((f) => ({
        kind: 'file' as const,
        id: f.path,
        path: f.path,
        label: f.title || f.name,
        source_type: 'image_attachment',
      })),
      ...steerImageAtts.map((a) => ({
        kind: 'file' as const,
        id: a.id,
        path: a.id,
        label: a.name,
        source_type: 'image_attachment',
      })),
    ];
    const combinedInlineTokens = [...steerImageTokens, ...sourceSerialized.inlineTokens];
    const prevInlineTokens = combinedInlineTokens.length ? combinedInlineTokens : undefined;
    const prevPendingImages = [
      ...steerImageFiles.map((f) => ({
        path: f.path,
        name: f.title || f.name,
        src: safeImagePreviewSrc(
          localImagePreviews[f.name] || f.previewUrl || resolveFinGPTWorkspaceHref(f.path, sid) || '',
        ),
      })),
      ...steerImageAtts.map((a) => ({
        path: a.id,
        name: a.name,
        src: safeImagePreviewSrc(localImagePreviews[a.name] || ''),
      })),
    ];
    setPendingSteer({
      text: clean,
      tokens: prevInlineTokens,
      images: prevPendingImages.length ? prevPendingImages : undefined,
      status: 'pending',
    });
    if (steerImageFiles.length) {
      const sentPaths = steerImageFiles.map((f) => f.path);
      setPendingSentImagePaths((prev) => Array.from(new Set([...prev, ...sentPaths])));
    }
    if (!fromQueued) {
      setComposerSegments([]);
      syncDraftToHost('');
    }
    try {
      const onEvent = (eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
        if (
          eventType === 'steered' ||
          eventType === 'turn_started' ||
          eventType === 'thinking' ||
          eventType === 'step' ||
          eventType === 'tool_call' ||
          eventType === 'token' ||
          eventType === 'done'
        ) {
          setPendingSteer((cur) => (cur && cur.status === 'pending' ? { ...cur, status: 'read' } : cur));
        }
      };
      const activeSkillIds = sourceSerialized.selectedSkills;
      const effectiveAsOf = sourceSerialized.asOfDate || researchAsOf || undefined;
      const activeHarnessId = activePicker?.harnessId || undefined;
      const activeModelId = activePicker?.modelId || undefined;
      const activeReasoning = activePicker?.reasoningEffort || undefined;
      if (m3Ref.current?.steerTurn) {
        await m3Ref.current.steerTurn({
          instruction: clean,
          mode: deepResearch ? 'agent' : 'quick',
          ...(activeHarnessId ? { harnessId: activeHarnessId } : {}),
          ...(activeModelId ? { model: activeModelId } : {}),
          ...(activeReasoning ? { reasoningEffort: activeReasoning } : {}),
          asOf: effectiveAsOf,
          ...(activeSkillIds.length ? { selectedSkills: activeSkillIds } : {}),
          ...(prevFocus ? { focusSelection: prevFocus } : {}),
          ...(prevFocusList.length ? { focusSelections: prevFocusList } : {}),
          ...(prevInlineTokens ? { inlineTokens: prevInlineTokens } : {}),
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/steer`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              instruction: clean,
              mode: deepResearch ? 'agent' : 'quick',
              ...(activeHarnessId ? { harness_id: activeHarnessId } : {}),
              ...(activeModelId ? { model: activeModelId } : {}),
              ...(activeReasoning ? { reasoning_effort: activeReasoning } : {}),
              ...(effectiveAsOf ? { as_of: effectiveAsOf } : {}),
              ...(activeSkillIds.length ? { selected_skills: activeSkillIds } : {}),
              ...(prevFocus
                ? {
                    focus_selection: {
                      text: prevFocus.text,
                      ...(prevFocus.note ? { note: prevFocus.note } : {}),
                      ...(prevFocus.heading ? { heading: prevFocus.heading } : {}),
                      ...(prevFocus.turnId ? { turn_id: prevFocus.turnId } : {}),
                    },
                  }
                : {}),
              ...(prevFocusList.length
                ? {
                    focus_selections: prevFocusList.map((fc) => ({
                      text: fc.text,
                      ...(fc.note ? { note: fc.note } : {}),
                      ...(fc.heading ? { heading: fc.heading } : {}),
                      ...(fc.turnId ? { turn_id: fc.turnId } : {}),
                    })),
                  }
                : {}),
              ...(prevInlineTokens ? { inline_tokens: prevInlineTokens } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `纠偏请求失败（HTTP ${res.status}）`;
          try {
            const payload = await res.json();
            if (typeof payload?.detail === 'string') errMsg = payload.detail;
            else if (typeof payload?.message === 'string') errMsg = payload.message;
          } catch {
            /* ignore */
          }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      return true;
    } catch (err) {
      setPendingSteer(null);
      if (steerImageFiles.length) {
        const sentSet = new Set(steerImageFiles.map((f) => f.path));
        setPendingSentImagePaths((prev) => prev.filter((item) => !sentSet.has(item)));
      }
      if (!fromQueued) {
        setComposerSegments(prevSegments);
        syncDraftToHost(serializeComposerSegments(prevSegments).plainText);
      }
      failed(err);
      return false;
    } finally {
      setSteering(false);
      setPendingSteer(null);
    }
  }

  return {
    steering,
    pendingSteer,
    setPendingSteer,
    resuming,
    crossReviewTarget,
    setCrossReviewTarget,
    crossReviewing,
    crossReviewError,
    setCrossReviewError,
    rerunningBranchId,
    submitResume,
    submitCrossReview,
    submitRerunBranch,
    submitSteer,
  };
}
