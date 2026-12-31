import { useCallback, useEffect, useMemo, useState } from 'react';
import { notifyToast } from '../../../components';
import {
  fetchExternalAgents,
  fetchOfficeBootstrap,
  fetchOfficeThread,
  type applyWebCompanionOperations,
} from '../../../report-editor-api';
import type { ReaderTrackChangeOp } from '../ReportReaderCanvas';
import {
  getDefaultReasoningForHarness,
  getHarnessModels,
  type CompanionHarnessOption,
  type CompanionTurnV3,
  type ReportReasoningEffort,
} from '../report-companion-tokens';
import type { OpDecision, UseClaudeCompanionStateParams } from './sidebarHelpers';

export function useClaudeCompanionStateCore({
  api,
  run,
  docKey,
  filename,
  fileRevision,
  locked,
  onRunChange,
  onReloadOffice,
  onError,
  applyOperations,
}: UseClaudeCompanionStateParams & {
  applyOperations: typeof applyWebCompanionOperations;
}) {
  const [harnesses, setHarnesses] = useState<CompanionHarnessOption[]>([]);
  const [selectedHarnessId, setSelectedHarnessId] = useState('');
  const [selectedModel, setSelectedModel] = useState('');
  const [reasoningEffort, setReasoningEffort] = useState<ReportReasoningEffort>('medium');
  const [turns, setTurns] = useState<CompanionTurnV3[]>([]);
  const [opDecisions, setOpDecisions] = useState<Record<string, OpDecision>>({});
  const [applyingOpId, setApplyingOpId] = useState<string | null>(null);
  const [pulsedOpId, setPulsedOpId] = useState<string | null>(null);

  useEffect(() => {
    fetchOfficeBootstrap(api)
      .then((res) => {
        const list = (res.harnesses || []) as CompanionHarnessOption[];
        setHarnesses(list);
        const nextId =
          res.default_harness_id || list.find((h) => h.available)?.id || list[0]?.id || '';
        setSelectedHarnessId((prev) => (prev && list.some((h) => h.id === prev) ? prev : nextId));
        const activeH = list.find((h) => h.id === nextId) || list[0];
        if (activeH) {
          const defaultModel = getHarnessModels(activeH)[0] || activeH.model || '';
          setSelectedModel((prev) => prev || defaultModel);
          setReasoningEffort(getDefaultReasoningForHarness(activeH, defaultModel));
        }
      })
      .catch(() => {
        fetchExternalAgents(api, run.workflow)
          .then((res) => {
            const mapped: CompanionHarnessOption[] = res.items
              .filter((a) => a.kind !== 'desktop_app')
              .map((a) => ({
                id: a.id,
                name: a.name,
                kind: a.kind,
                model: a.model || '',
                default_model: a.model || '',
                available_models: a.model ? [a.model] : [],
                default_reasoning_effort: 'medium',
                available: a.available,
                enabled: Boolean(a.enabled ?? true),
                is_default: a.id === res.effective_default_agent_id,
              }));
            setHarnesses(mapped);
            const nextId = res.effective_default_agent_id || mapped[0]?.id || '';
            setSelectedHarnessId(nextId);
            const activeH = mapped.find((h) => h.id === nextId) || mapped[0];
            if (activeH) {
              setSelectedModel(activeH.model || '');
              setReasoningEffort('medium');
            }
          })
          .catch(() => {});
      });

    fetchOfficeThread(api, docKey)
      .then((res) => setTurns((res.turns || []) as CompanionTurnV3[]))
      .catch(() => {});
  }, [api, run.workflow, docKey]);

  const pendingOps = useMemo<ReaderTrackChangeOp[]>(() => {
    const list: ReaderTrackChangeOp[] = [];
    for (const turn of turns) {
      for (const op of turn.operations || []) {
        if ((opDecisions[op.op_id] || 'pending') === 'pending') {
          list.push(op as ReaderTrackChangeOp);
        }
      }
    }
    return list;
  }, [turns, opDecisions]);

  const pendingEditableOps = useMemo(
    () =>
      pendingOps.filter(
        (op) =>
          op.kind === 'word_replace_paragraph' ||
          op.kind === 'word_insert_after' ||
          op.kind === 'ppt_replace_text',
      ),
    [pendingOps],
  );

  const acceptOps = useCallback(
    async (ops: ReaderTrackChangeOp[], turnId?: string) => {
      const editable = ops.filter(
        (
          o,
        ): o is ReaderTrackChangeOp & {
          kind: 'word_replace_paragraph' | 'word_insert_after' | 'ppt_replace_text';
        } =>
          o.kind === 'word_replace_paragraph' ||
          o.kind === 'word_insert_after' ||
          o.kind === 'ppt_replace_text',
      );
      if (!editable.length || locked) return;
      setApplyingOpId(editable.length === 1 ? editable[0].op_id : '__ALL__');
      onError('');
      try {
        const res = await applyOperations(api, run.id, {
          filename: filename || null,
          expected_revision: fileRevision || null,
          doc_key: docKey,
          turn_id: turnId || null,
          operations: editable.map((op) => ({
            op_id: op.op_id,
            kind: op.kind,
            object_id: op.object_id ?? null,
            target_index: typeof op.target_index === 'number' ? op.target_index : null,
            new_text: op.new_text || '',
          })),
        });
        onRunChange(res.run);
        setOpDecisions((prev) => {
          const next = { ...prev };
          for (const op of editable) next[op.op_id] = 'accepted';
          return next;
        });
        await onReloadOffice();
        notifyToast(`已接受 ${res.applied_count || editable.length} 处修订并写入文档`, {
          tone: 'success',
        });
      } catch (err) {
        onError((err as Error).message || '应用修订失败');
      } finally {
        setApplyingOpId(null);
      }
    },
    [
      api,
      run.id,
      locked,
      filename,
      fileRevision,
      docKey,
      onRunChange,
      onReloadOffice,
      onError,
      applyOperations,
    ],
  );

  const rejectOps = useCallback((opIds: string[]) => {
    setOpDecisions((prev) => {
      const next = { ...prev };
      for (const id of opIds) next[id] = 'rejected';
      return next;
    });
  }, []);

  const locateOp = useCallback((opId: string) => {
    setPulsedOpId(null);
    window.requestAnimationFrame(() => setPulsedOpId(opId));
  }, []);

  return {
    harnesses,
    selectedHarnessId,
    setSelectedHarnessId,
    selectedModel,
    setSelectedModel,
    reasoningEffort,
    setReasoningEffort,
    turns,
    setTurns,
    opDecisions,
    pendingOps,
    pendingEditableOps,
    applyingOpId,
    pulsedOpId,
    acceptOps,
    rejectOps,
    locateOp,
  };
}
