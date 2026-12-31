import type {
  FinGPTWorkspaceProps,
} from '../../workspace-types';
import type {
  MentionsResponse,
  ResearchTurnActivity,
} from '../../fingpt-m2-types';
import type {
  Answer,
  HandoffRecord,
  Source,
  Step,
  Turn,
  TurnMeta,
  WorkspaceFile,
} from '../fingpt-types';
import type { TurnRailItem } from '../FinGPTTurnRail';
import { cleanHarnessDisplayName } from '../../icons';
import { parsePlanOutline } from '../../FinGPTPlanOutlineCard';
import { stripLegacyCompareText } from '../FinGPTMessageRow';

export type CrossReviewTargetState = {
  turnId?: string;
  harnessId?: string;
  harnessName?: string;
  model?: string;
};

export type RequestedPanelFileState = {
  file: WorkspaceFile;
  nonce: number;
};

export type RequestedActivityState = {
  turnId?: string;
  step?: Step;
  branchId?: string;
  nonce: number;
};

export type PendingTurnImage = {
  path: string;
  name: string;
  src: string;
};

export function buildActivityTurns(
  record: Answer | undefined,
  messages: Turn[],
): ResearchTurnActivity[] {
  if (record) return [];
  const seen = new Map<string, ResearchTurnActivity>();
  let idx = 0;
  for (const msg of messages) {
    const round = msg.turn;
    if (!round) continue;
    const key = String(round.turnId || round.id);
    const existing = seen.get(key);
    if (existing) {
      if (!existing.question && msg.role === 'user' && msg.text) existing.question = msg.text;
      if (!existing.turnMeta && (msg.turnMeta || round.turnMeta)) {
        existing.turnMeta = msg.turnMeta || round.turnMeta;
      }
      continue;
    }
    idx += 1;
    seen.set(key, {
      id: round.id,
      turnId: round.turnId,
      roundNumber: round.roundNumber || idx,
      question: round.question || (msg.role === 'user' ? msg.text : ''),
      mode: round.mode,
      status: round.status,
      plan: round.plan || [],
      steps: round.steps || [],
      turnMeta: round.turnMeta || msg.turnMeta,
    });
  }
  return [...seen.values()];
}

export function buildRailTurns(
  record: Answer | undefined,
  messages: Turn[],
  pendingQuestion: boolean,
  currentQuestion: string,
): TurnRailItem[] {
  if (record) return [];
  const items: TurnRailItem[] = [];
  for (let i = 0; i < messages.length; i += 1) {
    const msg = messages[i];
    if (msg.role !== 'user' || msg.intermediate || !msg.text) continue;
    let answerText = '';
    for (let j = i + 1; j < messages.length; j += 1) {
      const candidate = messages[j];
      if (candidate.role === 'user' && !candidate.intermediate && candidate.text) break;
      if (candidate.role !== 'assistant' || candidate.intermediate || !candidate.text) continue;
      const isCrossReview =
        (candidate.turnKind || candidate.turnMeta?.turnKind || candidate.turn?.turnMeta?.turnKind) === 'cross_review' ||
        Boolean(candidate.crossReviewMeta || candidate.turnMeta?.crossReviewMeta);
      if (!isCrossReview || !answerText) answerText = candidate.text;
    }
    if (!answerText && msg.turn?.answer) answerText = msg.turn.answer;
    items.push({
      id: msg.id || `turn-${items.length}`,
      question: stripLegacyCompareText(msg.text),
      answer: answerText || undefined,
    });
  }
  if (pendingQuestion) {
    items.push({
      id: `pending-${items.length}`,
      question: stripLegacyCompareText(currentQuestion),
    });
  }
  return items;
}

export function buildLocalFallbackMentions(
  workspaceFiles: WorkspaceFile[] | undefined,
  query: string,
): MentionsResponse {
  const q = query.trim().toLowerCase();
  const files = (workspaceFiles || [])
    .filter((f) => !q || (f.name + f.path + (f.title || '')).toLowerCase().includes(q))
    .slice(0, 8);
  return {
    query,
    tickers: [],
    sessionFiles: files.map((f) => ({
      kind: 'session_file',
      id: f.path,
      path: f.path,
      name: f.name,
      title: f.title || f.name,
      category: f.category,
      sizeBytes: f.sizeBytes,
      subtitle: f.path,
    })),
    knowledge: [],
    reports: [],
  };
}

type HarnessPickerData = FinGPTWorkspaceProps['harnessPickerData'];
type HarnessProviders = NonNullable<HarnessPickerData>['providers'];

export function resolveTurnModelLabel(
  providers: HarnessProviders | undefined,
  meta?: TurnMeta,
): string {
  if (!meta?.harnessId) return '';
  const list = providers || [];
  const prov = list.find((provItem) => provItem.id === meta.harnessId);
  const modelLabel = prov?.models?.find((mItem) => mItem.id === meta.model)?.label;
  return modelLabel || meta.model || cleanHarnessDisplayName(meta.harnessName || meta.harnessId);
}

export function computeHandoffBetweenMetas(
  providers: HarnessProviders | undefined,
  prevMeta?: TurnMeta,
  nextMeta?: TurnMeta,
): HandoffRecord | null {
  if (!prevMeta?.harnessId || !nextMeta?.harnessId) return null;
  const harnessChanged = nextMeta.harnessId !== prevMeta.harnessId;
  const modelChanged = Boolean(nextMeta.model && prevMeta.model && nextMeta.model !== prevMeta.model);
  if (!harnessChanged && !modelChanged) return null;
  return {
    fromHarnessId: prevMeta.harnessId,
    fromLabel: resolveTurnModelLabel(providers, prevMeta),
    toHarnessId: nextMeta.harnessId,
    toLabel: resolveTurnModelLabel(providers, nextMeta),
  };
}

export function computePendingHandoff(args: {
  running: boolean;
  local: boolean;
  sessionFamily?: 'external_harness' | 'builtin' | null;
  sessionId?: string;
  harnessPickerData?: HarnessPickerData;
  turns?: Array<{ turnMeta?: TurnMeta }>;
}): HandoffRecord | null {
  const { running, local, sessionFamily, sessionId, harnessPickerData, turns } = args;
  if (running || local || sessionFamily !== 'external_harness' || !sessionId) return null;
  const active = harnessPickerData?.active;
  if (!active?.harnessId) return null;
  const priorTurns = Array.isArray(turns) ? turns : [];
  let lastMeta: TurnMeta | undefined;
  for (let i = priorTurns.length - 1; i >= 0; i -= 1) {
    const tm = priorTurns[i]?.turnMeta;
    if (tm?.harnessId && (tm.status === 'completed' || tm.status === 'cancelled')) {
      lastMeta = tm;
      break;
    }
  }
  if (!lastMeta) {
    for (let i = priorTurns.length - 1; i >= 0; i -= 1) {
      if (priorTurns[i]?.turnMeta?.harnessId) {
        lastMeta = priorTurns[i].turnMeta;
        break;
      }
    }
  }
  if (!lastMeta?.harnessId) return null;
  const harnessChanged = active.harnessId !== lastMeta.harnessId;
  const modelChanged = Boolean(active.modelId && lastMeta.model && active.modelId !== lastMeta.model);
  if (!harnessChanged && !modelChanged) return null;
  const fromLabel = resolveTurnModelLabel(harnessPickerData?.providers, lastMeta);
  const toLabel =
    active.modelLabel || active.modelId || cleanHarnessDisplayName(active.harnessName || active.harnessId);
  return {
    fromHarnessId: lastMeta.harnessId,
    fromLabel,
    toHarnessId: active.harnessId,
    toLabel,
  };
}

export function computePendingPlanOrigin(
  running: boolean,
  messages: Turn[],
): 'deep' | 'plan' | null {
  const lastMessage = messages[messages.length - 1];
  if (running || !lastMessage || lastMessage.role !== 'assistant' || lastMessage.streaming) return null;
  if (lastMessage.turn?.status !== 'completed') return null;
  const prevUser = messages
    .slice(0, -1)
    .reverse()
    .find((msg) => msg.role === 'user');
  const turnMeta = lastMessage.turnMeta || lastMessage.turn?.turnMeta;
  const wasPlanTurn = Boolean(
    turnMeta?.planFirst ||
      lastMessage.turn?.turnMeta?.planFirst ||
      prevUser?.inlineTokens?.some((tk) => tk.kind === 'plan') ||
      /(?:^|\s)\/plan(?:\s|$)/i.test(prevUser?.text || ''),
  );
  if (!wasPlanTurn) return null;
  if (parsePlanOutline(lastMessage.text).items.length < 2) return null;
  const isDeepPlan =
    typeof turnMeta?.deepResearch === 'boolean'
      ? turnMeta.deepResearch
      : typeof lastMessage.turn?.turnMeta?.deepResearch === 'boolean'
        ? lastMessage.turn.turnMeta.deepResearch
        : /(?:^|\s)\/deep(?:\s|$)/i.test(prevUser?.text || '');
  return isDeepPlan ? 'deep' : 'plan';
}

export function computeComposerPlaceholder(args: {
  canSteer: boolean;
  local: boolean;
  compareMode: boolean;
  pendingPlanOrigin: 'deep' | 'plan' | null;
}): string {
  const { canSteer, local, compareMode, pendingPlanOrigin } = args;
  if (canSteer) return '运行中，可输入补充要求随时纠偏…';
  if (local) return '输入资产名称、股票代码，或试试「什么是 ETF？」';
  if (compareMode) return '输入关注的问题，或直接发送对比…';
  if (pendingPlanOrigin === 'deep') return '可直接调整上方提纲并点「开始研究」，或在此补充要求…';
  if (pendingPlanOrigin === 'plan') return '可直接调整上方提纲并点「开始执行」，或在此补充要求…';
  return '想问什么都可以。@ 标的或文件，$ 使用技能，/ 输入命令';
}

export function resolveAnswerSourcesList(
  refs: Source[],
  m2Enabled: boolean,
  roundSources?: Source[],
): Source[] {
  if (refs.length > 0 && (m2Enabled || !roundSources?.length)) return refs;
  if (!roundSources?.length) return refs;
  if (!refs.length) return roundSources;
  const seen = new Set(roundSources.map((s) => s.id || s.datasetId || ''));
  return [...roundSources, ...refs.filter((s) => !seen.has(s.id || s.datasetId || ''))];
}
