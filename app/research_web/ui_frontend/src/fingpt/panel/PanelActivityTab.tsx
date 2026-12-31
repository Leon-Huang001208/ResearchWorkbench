import React, { useEffect, useRef, useState } from 'react';
import { Button, Select } from '../../components';
import { ProviderIcon, ShellIcon } from '../../icons';
import { SafeMarkdown } from '../../workspace-utils';
import { resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import type {
  CollaborationBranchState,
  ResearchPanelTabId,
  ResearchStep,
  ResearchTurnActivity,
  ResearchTurnMeta,
  WorkspaceFileItem,
} from '../../fingpt-m2-types';
import {
  classifyActivityFailures,
  groupActivityEntries,
  unwrapStepDisplay,
} from './activity-helpers';
import {
  ACTIVITY_WINDOW_SIZE,
  formatDuration,
  formatJsonPretty,
  formatTokens,
  formatTokensCompact,
  shortEngineLabel,
  shortHarnessLabel,
  STATUS_LABELS,
} from './source-formatters';
import { PanelStepGroupRow, PanelStepRow } from './PanelStepRows';
import {
  SubagentDetailView,
  SubagentListSection,
  type SubagentRerunEditorState,
} from './PanelSubagentView';

export function PanelActivityTab({
  hidden,
  running,
  sessionId,
  plan,
  steps,
  turnMeta,
  activityTurns,
  newestFirstTurns,
  isMultiTurnActivity,
  workspaceFiles,
  showAgentAttribution,
  selectedActivityTurn,
  activityOnlyFailed,
  selectedActivityDetail,
  selectedSubagentRef,
  collapsedRounds,
  rerunningBranchId,
  onSelectedActivityTurnChange,
  onActivityOnlyFailedChange,
  onSelectActivityDetail,
  onSelectSubagentRef,
  onToggleCollapsedRound,
  onExpandRound,
  onTabChange,
  onOpenDrillFile,
  onRerunBranch,
}: {
  hidden: boolean;
  running: boolean;
  sessionId?: string;
  plan: ResearchStep[];
  steps: ResearchStep[];
  turnMeta?: ResearchTurnMeta;
  activityTurns: ResearchTurnActivity[];
  newestFirstTurns: ResearchTurnActivity[];
  isMultiTurnActivity: boolean;
  workspaceFiles: WorkspaceFileItem[];
  showAgentAttribution: boolean;
  selectedActivityTurn: string;
  activityOnlyFailed: boolean;
  selectedActivityDetail: { step: ResearchStep; label: string } | null;
  selectedSubagentRef: { branchId: string; turnId?: string } | null;
  collapsedRounds: Record<string, boolean>;
  rerunningBranchId?: string;
  onSelectedActivityTurnChange: (next: string) => void;
  onActivityOnlyFailedChange: (next: boolean) => void;
  onSelectActivityDetail: (next: { step: ResearchStep; label: string } | null) => void;
  onSelectSubagentRef: (next: { branchId: string; turnId?: string } | null) => void;
  onToggleCollapsedRound: (key: string) => void;
  onExpandRound: (key: string) => void;
  onTabChange: (tab: ResearchPanelTabId) => void;
  onOpenDrillFile: (file: WorkspaceFileItem) => void;
  onRerunBranch?: (payload: {
    branchId: string;
    turnId?: string;
    instruction?: string;
    refreshSynthesis?: boolean;
  }) => Promise<void> | void;
}) {
  const [streamLimits, setStreamLimits] = useState<Record<string, number>>({});
  const [showRecoveredRetries, setShowRecoveredRetries] = useState(false);
  const [expandedThinkingStreams, setExpandedThinkingStreams] = useState<Record<string, boolean>>({});
  const [expandedSubagentArtifacts, setExpandedSubagentArtifacts] = useState<Record<string, boolean>>({});
  const [rerunEditor, setRerunEditor] = useState<SubagentRerunEditorState | null>(null);
  const [rerunInstruction, setRerunInstruction] = useState('');
  const [rerunRefreshSynthesis, setRerunRefreshSynthesis] = useState(true);
  const [activityCopied, setActivityCopied] = useState(false);
  const activityCopyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (running) setRerunEditor(null);
  }, [running]);

  useEffect(() => {
    setStreamLimits({});
    setShowRecoveredRetries(false);
    setExpandedThinkingStreams({});
    setExpandedSubagentArtifacts({});
    setRerunEditor(null);
    setRerunInstruction('');
    setRerunRefreshSynthesis(true);
    setActivityCopied(false);
  }, [sessionId]);

  useEffect(() => {
    setActivityCopied(false);
  }, [selectedActivityDetail]);

  useEffect(() => () => {
    if (activityCopyTimerRef.current !== null) {
      globalThis.clearTimeout(activityCopyTimerRef.current);
    }
  }, []);

  const scopedTurns = isMultiTurnActivity
    ? (selectedActivityTurn === 'all'
      ? newestFirstTurns
      : newestFirstTurns.filter((t) => String(t.turnId || t.id) === selectedActivityTurn))
    : [];
  const scopedRawSteps = isMultiTurnActivity
    ? scopedTurns.flatMap((t) => t.steps)
    : steps;
  const failureInfo = classifyActivityFailures(scopedRawSteps);
  const terminalFailedCount = failureInfo.terminalCount;
  const recoveredFailedCount = failureInfo.recoveredCount;
  const effectiveOnlyFailed = activityOnlyFailed && terminalFailedCount > 0;

  const openStepDetail = (step: ResearchStep, label: string) => {
    setActivityCopied(false);
    onSelectActivityDetail({ step, label });
  };
  const openSubagentTrace = (branchId: string, turnId?: string) => {
    onSelectActivityDetail(null);
    onSelectSubagentRef({ branchId, turnId });
  };

  const findSubagentEntry = (
    ref: { branchId: string; turnId?: string } | null,
  ): { branch: CollaborationBranchState; turnSteps: ResearchStep[]; roundNumber?: number; turnId?: string } | null => {
    if (!ref) return null;
    if (isMultiTurnActivity) {
      for (const turn of newestFirstTurns) {
        const key = String(turn.turnId || turn.id);
        if (ref.turnId && key !== ref.turnId) continue;
        const found = turn.turnMeta?.collaborationMeta?.branches?.find(
          (b) => b.collabBranchId === ref.branchId,
        );
        if (found) {
          return {
            branch: found,
            turnSteps: turn.steps,
            roundNumber: turn.roundNumber,
            turnId: turn.turnId || key,
          };
        }
      }
      for (const turn of newestFirstTurns) {
        const key = String(turn.turnId || turn.id);
        const found = turn.turnMeta?.collaborationMeta?.branches?.find(
          (b) => b.collabBranchId === ref.branchId,
        );
        if (found) {
          return {
            branch: found,
            turnSteps: turn.steps,
            roundNumber: turn.roundNumber,
            turnId: turn.turnId || key,
          };
        }
      }
    }
    const singleFound = turnMeta?.collaborationMeta?.branches?.find(
      (b) => b.collabBranchId === ref.branchId,
    );
    if (singleFound) {
      return { branch: singleFound, turnSteps: steps, turnId: ref.turnId || turnMeta?.turnId };
    }
    return null;
  };

  const rerunDisabled = Boolean(running || rerunningBranchId);
  const openRerunEditor = (branchId: string, turnId: string | undefined, scope: 'row' | 'detail') => {
    if (rerunDisabled) return;
    if (
      rerunEditor &&
      rerunEditor.branchId === branchId &&
      (rerunEditor.turnId || '') === (turnId || '') &&
      rerunEditor.scope === scope
    ) {
      setRerunEditor(null);
      return;
    }
    setRerunEditor({ branchId, turnId, scope });
    setRerunInstruction('');
    setRerunRefreshSynthesis(true);
  };
  const triggerBranchRerun = (branchId: string, turnId?: string) => {
    if (!onRerunBranch || rerunDisabled) return;
    const cleanInstruction = rerunInstruction.trim();
    const shouldRefresh = rerunRefreshSynthesis;
    setRerunEditor(null);
    setRerunInstruction('');
    void Promise.resolve(
      onRerunBranch({
        branchId,
        turnId,
        ...(cleanInstruction ? { instruction: cleanInstruction } : {}),
        refreshSynthesis: shouldRefresh,
      }),
    ).catch(() => {
      // Error surface is handled by the parent terminal toast/banner.
    });
  };

  const renderStepStream = (rawSteps: ResearchStep[], opts?: { hideBranchBadge?: boolean; streamKey?: string }) => {
    const streamKey = opts?.streamKey || 'default';
    const filtered = effectiveOnlyFailed
      ? rawSteps.filter((st) =>
          failureInfo.terminalFailed.has(st) ||
          (showRecoveredRetries && failureInfo.recoveredFailed.has(st)),
        )
      : rawSteps.filter((st) => showRecoveredRetries || !failureInfo.recoveredFailed.has(st));

    if (filtered.length === 0) {
      if (effectiveOnlyFailed) {
        return <p className="fg-empty-inline">该轮无未解决失败步骤</p>;
      }
      if (rawSteps.length > 0 && rawSteps.every((st) => failureInfo.recoveredFailed.has(st))) {
        return <p className="fg-empty-inline">该轮仅有 {rawSteps.length} 次已恢复重试，点击上方可展开查看</p>;
      }
      return <p className="fg-empty-inline">该轮暂无工具调用步骤</p>;
    }

    const thinkingSteps = effectiveOnlyFailed
      ? []
      : filtered.filter((st) => (st.kind || '').toLowerCase() === 'thinking');
    const actionSteps = effectiveOnlyFailed
      ? filtered
      : filtered.filter((st) => (st.kind || '').toLowerCase() !== 'thinking');

    const hideBranchBadge = Boolean(opts?.hideBranchBadge);
    const grouped = groupActivityEntries(actionSteps);
    const entries = grouped.length > 0
      ? grouped
      : actionSteps.map((st, idx) => ({ type: 'single' as const, key: String(st.callId || st.seq || idx), step: st }));
    const limit = streamLimits[streamKey] ?? ACTIVITY_WINDOW_SIZE;
    const visible = entries.length > ACTIVITY_WINDOW_SIZE ? entries.slice(0, limit) : entries;
    const remaining = Math.max(0, entries.length - visible.length);
    const thinkingExpanded = Boolean(expandedThinkingStreams[streamKey]);
    const thinkingKey = `${streamKey}:thinking`;
    const thinkingLimit = streamLimits[thinkingKey] ?? ACTIVITY_WINDOW_SIZE;
    const visibleThinking = thinkingSteps.length > ACTIVITY_WINDOW_SIZE ? thinkingSteps.slice(0, thinkingLimit) : thinkingSteps;
    const remainingThinking = Math.max(0, thinkingSteps.length - visibleThinking.length);
    const effectiveHideBadge = hideBranchBadge || !showAgentAttribution;

    return (
      <div className="fg-panel-steps">
        {visible.map((entry) =>
          entry.type === 'group' ? (
            <PanelStepGroupRow
              key={entry.key}
              label={entry.label}
              steps={entry.steps}
              hideBranchBadge={effectiveHideBadge}
              onSelect={openStepDetail}
            />
          ) : (
            <PanelStepRow
              key={entry.key}
              step={entry.step}
              recoveredRetry={failureInfo.recoveredFailed.has(entry.step)}
              hideBranchBadge={effectiveHideBadge}
              onSelect={openStepDetail}
            />
          ),
        )}
        {remaining > 0 && (
          <div className="fg-batch-more">
            <Button
              size="sm"
              variant="ghost"
              data-activity-window-more=""
              data-expand-batch="steps"
              onClick={() =>
                setStreamLimits((prev) => ({
                  ...prev,
                  [streamKey]: (prev[streamKey] ?? ACTIVITY_WINDOW_SIZE) + ACTIVITY_WINDOW_SIZE,
                }))
              }
            >
              {remaining > ACTIVITY_WINDOW_SIZE
                ? `显示更多（+${ACTIVITY_WINDOW_SIZE}，剩余 ${remaining}）`
                : `显示更多（剩余 ${remaining}）`}
            </Button>
            {remaining > ACTIVITY_WINDOW_SIZE && (
              <Button
                size="sm"
                variant="ghost"
                data-activity-window-all=""
                onClick={() =>
                  setStreamLimits((prev) => ({
                    ...prev,
                    [streamKey]: entries.length,
                  }))
                }
              >
                展开全部
              </Button>
            )}
          </div>
        )}
        {thinkingSteps.length > 0 && (
          <div
            className="fg-activity-thinking-collapse"
            data-thinking-collapse="true"
            data-expanded={thinkingExpanded ? 'true' : undefined}
          >
            <button
              type="button"
              className="fg-activity-thinking-toggle"
              data-thinking-toggle="true"
              data-thinking-count={thinkingSteps.length}
              aria-expanded={thinkingExpanded}
              onClick={() =>
                setExpandedThinkingStreams((prev) => ({
                  ...prev,
                  [streamKey]: !prev[streamKey],
                }))
              }
            >
              <ShellIcon name={thinkingExpanded ? 'chevronDown' : 'chevronRight'} />
              <span>
                {thinkingExpanded
                  ? `收起 ${thinkingSteps.length} 条思考记录`
                  : `展开 ${thinkingSteps.length} 条思考记录`}
              </span>
            </button>
            {thinkingExpanded && (
              <div className="fg-activity-thinking-list" data-thinking-list="true">
                {visibleThinking.map((st, idx) => (
                  <PanelStepRow
                    key={st.callId || st.seq || `th-${idx}`}
                    step={st}
                    recoveredRetry={failureInfo.recoveredFailed.has(st)}
                    hideBranchBadge={effectiveHideBadge}
                    onSelect={openStepDetail}
                  />
                ))}
                {remainingThinking > 0 && (
                  <div className="fg-batch-more">
                    <Button
                      size="sm"
                      variant="ghost"
                      data-activity-window-more=""
                      onClick={() =>
                        setStreamLimits((prev) => ({
                          ...prev,
                          [thinkingKey]: (prev[thinkingKey] ?? ACTIVITY_WINDOW_SIZE) + ACTIVITY_WINDOW_SIZE,
                        }))
                      }
                    >
                      {remainingThinking > ACTIVITY_WINDOW_SIZE
                        ? `显示更多（+${ACTIVITY_WINDOW_SIZE}，剩余 ${remainingThinking}）`
                        : `显示更多（剩余 ${remainingThinking}）`}
                    </Button>
                    {remainingThinking > ACTIVITY_WINDOW_SIZE && (
                      <Button
                        size="sm"
                        variant="ghost"
                        data-activity-window-all=""
                        onClick={() =>
                          setStreamLimits((prev) => ({
                            ...prev,
                            [thinkingKey]: thinkingSteps.length,
                          }))
                        }
                      >
                        展开全部
                      </Button>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  const formatRoundHeadlineMeta = (meta?: ResearchTurnMeta | null) => {
    if (!meta) return { summary: '', tokenTitle: undefined };
    const dur = formatDuration(meta.durationMs);
    const tok = formatTokensCompact(meta.tokenUsage);
    const parts = [
      dur !== '--' ? dur : '',
      tok,
    ].filter(Boolean);
    return {
      summary: parts.join(' · '),
      tokenTitle: meta.tokenUsage ? `Token: ${formatTokens(meta.tokenUsage)}` : undefined,
    };
  };

  const activityToolsBar = (terminalFailedCount > 0 || recoveredFailedCount > 0) ? (
    <div className="fg-activity-subhead-actions">
      {recoveredFailedCount > 0 && (
        <button
          type="button"
          className="fg-activity-retry-toggle"
          data-activity-retry-toggle="true"
          data-recovered-failure-count={recoveredFailedCount}
          aria-pressed={showRecoveredRetries}
          onClick={() => setShowRecoveredRetries((v) => !v)}
        >
          <span className="is-num">
            {showRecoveredRetries ? '隐藏重试' : `显示 ${recoveredFailedCount} 次重试`}
          </span>
        </button>
      )}
      {terminalFailedCount > 0 && (
        <button
          type="button"
          className="fg-sources-gap-trigger fg-activity-fail-filter"
          data-activity-terminal-failures={terminalFailedCount}
          aria-pressed={effectiveOnlyFailed}
          onClick={() => onActivityOnlyFailedChange(!activityOnlyFailed)}
        >
          <ShellIcon name="warning" />
          <span className="is-num">{effectiveOnlyFailed ? '查看全部' : `${terminalFailedCount} 项失败`}</span>
        </button>
      )}
    </div>
  ) : null;

  const renderPlanBlock = (planItems: ResearchStep[]) => (
    <div className="fg-panel-block fg-activity-plan-block">
      <div className="fg-activity-section-label">
        <span>执行计划</span>
        <span className="is-num">
          {planItems.filter((p) => p.status === 'completed' || p.status === 'done').length}/{planItems.length}
        </span>
      </div>
      <ul className="fg-plan-list">
        {planItems.map((item, idx) => (
          <li key={item.subId || idx} className="fg-plan-item" data-status={item.status}>
            <ShellIcon
              name={
                item.status === 'completed' || item.status === 'done'
                  ? 'check'
                  : item.status === 'failed'
                    ? 'errorCircle'
                    : item.status === 'in_progress' || item.status === 'running'
                      ? 'spinner'
                      : item.status === 'cancelled' || item.status === 'interrupted'
                        ? 'stop'
                        : 'clock'
              }
            />
            <span>{item.title}</span>
          </li>
        ))}
      </ul>
    </div>
  );

  return (
    <section
      role="tabpanel"
      aria-label="活动"
      data-panel-view="activity"
      hidden={hidden}
    >
      {selectedActivityDetail ? (() => {
        const { step, label } = selectedActivityDetail;
        const isFailed = step.status === 'failed' || step.status === 'error';
        const isRunning = step.status === 'running' || step.status === 'in_progress';
        const isThinking = (step.kind || '').toLowerCase() === 'thinking';
        const statusText = STATUS_LABELS[step.status] || (isFailed ? '失败' : isRunning ? '进行中' : '已完成');
        const prettyArgs = step.args && step.args !== '{}' ? formatJsonPretty(step.args) : '';
        const detailText = (step.detail || '').trim();
        const reasonText = (step.reason || '').trim();
        const unwrapped = unwrapStepDisplay(step);
        const rawToolId = unwrapped.realToolName || step.name || '';
        const copyPayload = [label, reasonText, prettyArgs, detailText].filter(Boolean).join('\n\n');
        return (
          <div className="fg-source-detail-view fg-activity-detail-view" data-activity-detail-view="true">
            <div className="fg-source-detail-nav">
              <button
                type="button"
                className="fg-source-detail-back"
                data-activity-detail-back="true"
                onClick={() => {
                  onSelectActivityDetail(null);
                  setActivityCopied(false);
                }}
              >
                <ShellIcon name="chevronLeft" />
                <span>{selectedSubagentRef ? '子智能体' : '活动'}</span>
              </button>
              <div className="fg-source-detail-actions">
                {copyPayload && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-source-detail-action-btn"
                    onClick={() => {
                      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                        void navigator.clipboard.writeText(copyPayload).catch(() => {});
                      }
                      setActivityCopied(true);
                      if (activityCopyTimerRef.current !== null) {
                        globalThis.clearTimeout(activityCopyTimerRef.current);
                      }
                      activityCopyTimerRef.current = globalThis.setTimeout(() => {
                        setActivityCopied(false);
                        activityCopyTimerRef.current = null;
                      }, 1400) as unknown as number;
                    }}
                  >
                    <ShellIcon name={activityCopied ? 'check' : 'copy'} />
                    <span>{activityCopied ? '已复制' : '复制'}</span>
                  </Button>
                )}
              </div>
            </div>

            <h3 className="fg-source-detail-title">{isThinking ? '模型思考过程' : label}</h3>
            {(!isThinking || isFailed || isRunning || step.ms !== undefined) && (
              <dl className="fg-source-detail-kv">
                <div className="fg-source-detail-kv-row">
                  <dt>执行状态</dt>
                  <dd className={isFailed ? 'fg-activity-kv-failed' : undefined}>
                    {[statusText, step.ms !== undefined ? formatDuration(step.ms) : ''].filter(Boolean).join(' · ')}
                  </dd>
                </div>
                {!isThinking && rawToolId && (
                  <div className="fg-source-detail-kv-row">
                    <dt>工具接口</dt>
                    <dd className="fg-activity-kv-mono">{rawToolId}</dd>
                  </div>
                )}
              </dl>
            )}

            {reasonText && (
              <div className="fg-activity-detail-section">
                <div className="fg-activity-detail-label">异常原因</div>
                <p className="fg-activity-detail-error">{reasonText}</p>
              </div>
            )}

            {prettyArgs && (
              <div className="fg-activity-detail-section">
                <div className="fg-activity-detail-label">调用参数</div>
                <pre className="fg-activity-detail-pre">{prettyArgs}</pre>
              </div>
            )}

            {detailText && (
              isThinking ? (
                <div className="fg-activity-detail-md fg-body">
                  <SafeMarkdown
                    content={detailText}
                    resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                    resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                  />
                </div>
              ) : (
                <div className="fg-activity-detail-section">
                  <div className="fg-activity-detail-label">返回详情</div>
                  <div className="fg-activity-detail-body">{detailText}</div>
                </div>
              )
            )}
          </div>
        );
      })() : (() => {
        const activeSubagentEntry = findSubagentEntry(selectedSubagentRef);
        if (activeSubagentEntry) {
          return (
            <SubagentDetailView
              branch={activeSubagentEntry.branch}
              turnSteps={activeSubagentEntry.turnSteps}
              roundNumber={activeSubagentEntry.roundNumber}
              branchTurnId={activeSubagentEntry.turnId}
              sessionId={sessionId}
              workspaceFiles={workspaceFiles}
              expandedSubagentArtifacts={expandedSubagentArtifacts}
              rerunDisabled={rerunDisabled}
              hasOnRerunBranch={Boolean(onRerunBranch)}
              rerunEditor={rerunEditor}
              rerunInstruction={rerunInstruction}
              rerunRefreshSynthesis={rerunRefreshSynthesis}
              renderStepStream={renderStepStream}
              onBack={() => {
                setRerunEditor(null);
                onSelectSubagentRef(null);
              }}
              onToggleExpandArtifacts={(branchId, expanded) =>
                setExpandedSubagentArtifacts((prev) => ({ ...prev, [branchId]: expanded }))
              }
              onTabChange={onTabChange}
              onOpenDrillFile={onOpenDrillFile}
              onOpenRerunEditor={openRerunEditor}
              onInstructionChange={setRerunInstruction}
              onRefreshSynthesisChange={setRerunRefreshSynthesis}
              onCancelRerun={() => setRerunEditor(null)}
              onSubmitRerun={triggerBranchRerun}
            />
          );
        }

        if (isMultiTurnActivity) {
          return (
            <>
              <div className="fg-activity-subhead">
                <Select
                  className="fg-activity-turn-select"
                  data-activity-turn-select="true"
                  aria-label="按轮次筛选活动"
                  value={selectedActivityTurn}
                  onChange={(e) => {
                    const next = e.target.value;
                    onSelectedActivityTurnChange(next);
                    const nextSteps = next === 'all'
                      ? newestFirstTurns.flatMap((t) => t.steps)
                      : newestFirstTurns
                          .filter((t) => String(t.turnId || t.id) === next)
                          .flatMap((t) => t.steps);
                    if (classifyActivityFailures(nextSteps).terminalCount === 0) {
                      onActivityOnlyFailedChange(false);
                    }
                    if (next !== 'all') {
                      onExpandRound(next);
                    }
                  }}
                >
                  <option value="all" data-activity-turn="all">
                    全部 {activityTurns.length} 轮
                  </option>
                  {newestFirstTurns.map((turn) => {
                    const key = String(turn.turnId || turn.id);
                    const count = turn.plan.length + turn.steps.length;
                    return (
                      <option key={key} value={key} data-activity-turn={key}>
                        第 {turn.roundNumber} 轮 · {shortHarnessLabel(turn.turnMeta)}
                        {count > 0 ? ` · ${count}` : ''}
                      </option>
                    );
                  })}
                </Select>
                {activityToolsBar}
              </div>

              <div className="fg-activity-rounds">
                {newestFirstTurns
                  .filter((turn) => selectedActivityTurn === 'all' || String(turn.turnId || turn.id) === selectedActivityTurn)
                  .map((turn) => {
                    const key = String(turn.turnId || turn.id);
                    const collapsed = selectedActivityTurn === 'all' && Boolean(collapsedRounds[key]);
                    const meta = turn.turnMeta;
                    const metaInfo = formatRoundHeadlineMeta(meta);
                    const harnessLabel = shortEngineLabel(meta?.harnessName || meta?.harnessId || '') || '外置引擎';
                    const providerId =
                      (meta?.turnKind === 'cross_review' ? meta?.crossReviewMeta?.reviewerHarnessId : '') ||
                      meta?.harnessId ||
                      'custom';
                    const collabMeta = meta?.collaborationMeta;
                    const dispatchMode = collabMeta?.dispatchMode || 'multi_harness';
                    const isSubagentCollab = Boolean(
                      collabMeta?.enabled &&
                      (dispatchMode === 'outline_parallel' || dispatchMode === 'dynamic_subagents'),
                    );
                    const roundTag =
                      meta?.turnKind === 'cross_review'
                        ? meta.crossReviewMeta?.perspectiveLabel || '交叉复核'
                        : isSubagentCollab
                          ? `${dispatchMode === 'outline_parallel' ? '分章并行' : '子智能体'}${collabMeta?.maxConcurrency ? ` · 并发 ${collabMeta.maxConcurrency}` : ''}`
                          : meta?.turnKind === 'collaboration'
                            ? '多底座协同'
                            : '';
                    return (
                      <section
                        key={key}
                        className="fg-activity-round"
                        data-activity-round={turn.roundNumber}
                        data-turn-id={key}
                      >
                        <button
                          type="button"
                          className="fg-activity-round-head"
                          aria-expanded={!collapsed}
                          onClick={() => onToggleCollapsedRound(key)}
                        >
                          <div className="fg-activity-round-title">
                            <ShellIcon name={collapsed ? 'chevronRight' : 'chevronDown'} className="ui-icon fg-activity-round-chev" />
                            <ProviderIcon id={providerId} size={15} className="fg-activity-round-provider" />
                            <strong>
                              {meta?.turnKind === 'cross_review'
                                ? `独立复核 · ${harnessLabel}`
                                : `第 ${turn.roundNumber} 轮 · ${harnessLabel}`}
                            </strong>
                            {roundTag && <span className="fg-activity-round-tag">· {roundTag}</span>}
                            {metaInfo.summary && (
                              <span className="fg-activity-round-count is-num" title={metaInfo.tokenTitle}>
                                {metaInfo.summary}
                              </span>
                            )}
                          </div>
                        </button>

                        {!collapsed && (
                          <div className="fg-activity-round-body">
                            {!effectiveOnlyFailed && (
                              <SubagentListSection
                                branches={collabMeta?.branches}
                                turnSteps={turn.steps}
                                turnId={key}
                                collabMeta={collabMeta}
                                rerunDisabled={rerunDisabled}
                                hasOnRerunBranch={Boolean(onRerunBranch)}
                                rerunEditor={rerunEditor}
                                rerunInstruction={rerunInstruction}
                                rerunRefreshSynthesis={rerunRefreshSynthesis}
                                onOpenSubagentTrace={openSubagentTrace}
                                onOpenRerunEditor={openRerunEditor}
                                onInstructionChange={setRerunInstruction}
                                onRefreshSynthesisChange={setRerunRefreshSynthesis}
                                onCancelRerun={() => setRerunEditor(null)}
                                onSubmitRerun={triggerBranchRerun}
                              />
                            )}
                            {turn.plan.length > 0 && !effectiveOnlyFailed && renderPlanBlock(turn.plan)}

                            {(() => {
                              const hasBranches = Boolean(meta?.collaborationMeta?.branches?.length);
                              const displaySteps =
                                hasBranches && !effectiveOnlyFailed
                                  ? turn.steps.filter((st) => !st.collabBranchId)
                                  : turn.steps;
                              if (displaySteps.length > 0) {
                                return (
                                  <>
                                    {hasBranches && !effectiveOnlyFailed && (
                                      <div className="fg-activity-section-label">
                                        <span>主智能体轨迹</span>
                                        <span className="is-num">{displaySteps.length}</span>
                                      </div>
                                    )}
                                    {renderStepStream(displaySteps, { streamKey: `turn:${key}` })}
                                  </>
                                );
                              }
                              if (!hasBranches && turn.plan.length === 0) {
                                return <p className="fg-empty-inline">该轮暂无记录执行轨迹</p>;
                              }
                              return null;
                            })()}
                          </div>
                        )}
                      </section>
                    );
                  })}
              </div>
            </>
          );
        }

        const singleMeta = formatRoundHeadlineMeta(turnMeta);
        const singleEngine = shortEngineLabel(turnMeta?.harnessName || turnMeta?.harnessId || '');
        const singleHeadline = [singleEngine, singleMeta.summary].filter(Boolean).join(' · ');
        return (
          <>
            {(singleHeadline || terminalFailedCount > 0 || recoveredFailedCount > 0) && (
              <div className="fg-activity-subhead fg-activity-summary">
                <span className="fg-activity-subhead-title is-num" title={singleMeta.tokenTitle}>
                  {singleHeadline || `${steps.length} 项执行步骤`}
                </span>
                {activityToolsBar}
              </div>
            )}

            {!effectiveOnlyFailed && (
              <SubagentListSection
                branches={turnMeta?.collaborationMeta?.branches}
                turnSteps={steps}
                turnId={turnMeta?.turnId}
                collabMeta={turnMeta?.collaborationMeta}
                rerunDisabled={rerunDisabled}
                hasOnRerunBranch={Boolean(onRerunBranch)}
                rerunEditor={rerunEditor}
                rerunInstruction={rerunInstruction}
                rerunRefreshSynthesis={rerunRefreshSynthesis}
                onOpenSubagentTrace={openSubagentTrace}
                onOpenRerunEditor={openRerunEditor}
                onInstructionChange={setRerunInstruction}
                onRefreshSynthesisChange={setRerunRefreshSynthesis}
                onCancelRerun={() => setRerunEditor(null)}
                onSubmitRerun={triggerBranchRerun}
              />
            )}

            {plan.length > 0 && !effectiveOnlyFailed && renderPlanBlock(plan)}

            {(() => {
              const hasBranches = Boolean(turnMeta?.collaborationMeta?.branches?.length);
              const displaySteps =
                hasBranches && !effectiveOnlyFailed
                  ? steps.filter((st) => !st.collabBranchId)
                  : steps;
              if (displaySteps.length > 0) {
                return (
                  <>
                    {hasBranches && !effectiveOnlyFailed && (
                      <div className="fg-activity-section-label">
                        <span>主智能体轨迹</span>
                        <span className="is-num">{displaySteps.length}</span>
                      </div>
                    )}
                    {renderStepStream(displaySteps)}
                  </>
                );
              }
              if (!hasBranches && plan.length === 0) {
                return <p className="fg-empty">{running ? '正在执行研究任务…' : '本轮暂无执行轨迹'}</p>;
              }
              return null;
            })()}
          </>
        );
      })()}
    </section>
  );
}
