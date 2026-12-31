import React from 'react';
import { ProviderIcon, ShellIcon } from '../../icons';
import { FileTypeIcon } from '../../FileTypeIcon';
import { SafeMarkdown } from '../../workspace-utils';
import { resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import type {
  CollaborationBranchState,
  ResearchPanelTabId,
  ResearchStep,
  ResearchTurnMeta,
  WorkspaceFileItem,
} from '../../fingpt-m2-types';
import { formatDuration, formatTokensCompact, shortEngineLabel } from './source-formatters';

export interface SubagentRerunEditorState {
  branchId: string;
  turnId?: string;
  scope: 'row' | 'detail';
}

export function formatSubagentStatusText(status: string): string {
  const s = (status || '').toLowerCase();
  if (s === 'completed' || s === 'done') return '已完成';
  if (s === 'failed' || s === 'error') return '失败';
  if (s === 'cancelled' || s === 'stopped') return '已取消';
  if (s === 'running' || s === 'in_progress') return '运行中';
  return '排队中';
}

export function SubagentRerunBar({
  branchId,
  turnId,
  scope,
  rerunDisabled,
  hasOnRerunBranch,
  rerunEditor,
  rerunInstruction,
  rerunRefreshSynthesis,
  onInstructionChange,
  onRefreshSynthesisChange,
  onCancel,
  onSubmit,
}: {
  branchId: string;
  turnId?: string;
  scope: 'row' | 'detail';
  rerunDisabled: boolean;
  hasOnRerunBranch: boolean;
  rerunEditor: SubagentRerunEditorState | null;
  rerunInstruction: string;
  rerunRefreshSynthesis: boolean;
  onInstructionChange: (next: string) => void;
  onRefreshSynthesisChange: (next: boolean) => void;
  onCancel: () => void;
  onSubmit: (branchId: string, turnId?: string) => void;
}) {
  if (
    rerunDisabled ||
    !hasOnRerunBranch ||
    !rerunEditor ||
    rerunEditor.branchId !== branchId ||
    (rerunEditor.turnId || '') !== (turnId || '') ||
    rerunEditor.scope !== scope
  ) {
    return null;
  }
  return (
    <div
      className="fg-subagent-rerun-bar"
      data-subagent-rerun-bar={branchId}
      onClick={(e) => e.stopPropagation()}
    >
      <input
        type="text"
        className="fg-subagent-rerun-input"
        data-subagent-rerun-input={branchId}
        value={rerunInstruction}
        placeholder="可选：补充修订要求（留空直接重跑）"
        aria-label="单章重跑修订说明"
        maxLength={4000}
        autoFocus
        onChange={(e) => onInstructionChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.stopPropagation();
            onCancel();
          } else if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
            e.preventDefault();
            onSubmit(branchId, turnId);
          }
        }}
      />
      <div className="fg-subagent-rerun-bar-foot">
        <label className="fg-subagent-rerun-check">
          <input
            type="checkbox"
            checked={rerunRefreshSynthesis}
            onChange={(e) => onRefreshSynthesisChange(e.target.checked)}
          />
          <span>同步刷新终稿</span>
        </label>
        <div className="fg-subagent-rerun-bar-actions">
          <button
            type="button"
            className="fg-subagent-rerun-cancel"
            onClick={onCancel}
          >
            取消
          </button>
          <button
            type="button"
            className="fg-subagent-rerun-submit"
            data-subagent-rerun-submit={branchId}
            disabled={rerunDisabled}
            onClick={() => onSubmit(branchId, turnId)}
          >
            重跑
          </button>
        </div>
      </div>
    </div>
  );
}

export function SubagentListSection({
  branches,
  turnSteps,
  turnId,
  collabMeta,
  rerunDisabled,
  hasOnRerunBranch,
  rerunEditor,
  rerunInstruction,
  rerunRefreshSynthesis,
  onOpenSubagentTrace,
  onOpenRerunEditor,
  onInstructionChange,
  onRefreshSynthesisChange,
  onCancelRerun,
  onSubmitRerun,
}: {
  branches?: CollaborationBranchState[];
  turnSteps: ResearchStep[];
  turnId?: string;
  collabMeta?: ResearchTurnMeta['collaborationMeta'];
  rerunDisabled: boolean;
  hasOnRerunBranch: boolean;
  rerunEditor: SubagentRerunEditorState | null;
  rerunInstruction: string;
  rerunRefreshSynthesis: boolean;
  onOpenSubagentTrace: (branchId: string, turnId?: string) => void;
  onOpenRerunEditor: (branchId: string, turnId: string | undefined, scope: 'row' | 'detail') => void;
  onInstructionChange: (next: string) => void;
  onRefreshSynthesisChange: (next: boolean) => void;
  onCancelRerun: () => void;
  onSubmitRerun: (branchId: string, turnId?: string) => void;
}) {
  if (!branches || branches.length === 0) return null;
  const dispatchMode = collabMeta?.dispatchMode || 'multi_harness';
  const isSubagentCollab = Boolean(
    collabMeta?.enabled &&
    (dispatchMode === 'outline_parallel' || dispatchMode === 'dynamic_subagents'),
  );
  const showSynth = Boolean(
    isSubagentCollab &&
    (collabMeta?.stage === 'synthesis' || collabMeta?.stage === 'completed' || collabMeta?.synthesisStatus),
  );
  const synthStatus = (collabMeta?.synthesisStatus || (collabMeta?.stage === 'completed' ? 'completed' : 'running')).toLowerCase();
  const synthDur =
    typeof collabMeta?.lead?.elapsedMs === 'number' && Number.isFinite(collabMeta.lead.elapsedMs)
      ? formatDuration(collabMeta.lead.elapsedMs)
      : '';
  return (
    <div className="fg-subagent-section" data-subagent-list="true">
      <div className="fg-activity-section-label">
        <span>子智能体</span>
        <span className="is-num">
          {branches.filter((b) => b.status === 'completed').length}/{branches.length}
        </span>
      </div>
      <div className="fg-subagent-list">
        {branches.map((br) => {
          const bSteps = turnSteps.filter((st) => st.collabBranchId === br.collabBranchId);
          const count = bSteps.length || br.stepCount || 0;
          const isRunning = br.status === 'running' || br.status === 'in_progress';
          const isPending = br.status === 'pending' || br.status === 'queued';
          const isFailed = br.status === 'failed' || br.status === 'error';
          const modelLabel = shortEngineLabel(br.modelId || br.harnessName || br.harnessId || '');
          const liveOrSummary = (isRunning || isPending) && br.currentAction
            ? br.currentAction
            : (br.summaryExcerpt || br.error || br.role || '');
          const subSummary = liveOrSummary
            .replace(/(?:^|\s)#+\s*/g, ' ')
            .replace(/\*\*/g, '')
            .replace(/`/g, '')
            .replace(/\s+/g, ' ')
            .trim();
          const dur = typeof br.elapsedMs === 'number' && Number.isFinite(br.elapsedMs)
            ? formatDuration(br.elapsedMs)
            : '';
          const isRowEditorOpen = Boolean(
            rerunEditor &&
            rerunEditor.branchId === br.collabBranchId &&
            (rerunEditor.turnId || '') === (turnId || '') &&
            rerunEditor.scope === 'row',
          );
          return (
            <div
              key={br.collabBranchId}
              className={`fg-subagent-row-item${isRowEditorOpen ? ' is-rerun-open' : ''}`}
            >
              <div className="fg-subagent-row-line">
                <button
                  type="button"
                  className="fg-subagent-row"
                  data-subagent-row={br.collabBranchId}
                  data-status={br.status}
                  onClick={() => onOpenSubagentTrace(br.collabBranchId, turnId)}
                >
                  <span className="fg-subagent-row-icon">
                    <ProviderIcon id={br.harnessId || 'custom'} size={15} />
                  </span>
                  <span className="fg-subagent-row-body">
                    <span
                      className="fg-subagent-row-title"
                      data-agent-attribution={br.collabBranchId}
                      title={br.agentLabel || br.taskTitle || br.collabBranchId}
                    >
                      {br.taskTitle || br.agentLabel || br.collabBranchId}
                    </span>
                    <span className="fg-subagent-row-sub">
                      {[modelLabel, subSummary].filter(Boolean).join(' · ')}
                    </span>
                  </span>
                  <span className="fg-subagent-row-meta is-num">
                    <span className={`fg-subagent-row-status${isFailed ? ' is-failed' : isRunning ? ' is-running' : ''}`}>
                      {isRunning ? '运行中' : dur && dur !== '--' ? dur : formatSubagentStatusText(br.status)}
                    </span>
                    {count > 0 && <span className="fg-subagent-row-steps">{count} 步</span>}
                  </span>
                  <ShellIcon name="chevronRight" className="ui-icon fg-subagent-row-open" />
                </button>
                {hasOnRerunBranch && (
                  <button
                    type="button"
                    className="fg-subagent-rerun-btn"
                    data-subagent-rerun={br.collabBranchId}
                    disabled={rerunDisabled}
                    aria-label={`重跑本章：${br.taskTitle || br.agentLabel || br.collabBranchId}`}
                    data-tooltip={rerunDisabled ? '会话运行中，暂不可重跑' : '重跑本章'}
                    onClick={(e) => {
                      e.stopPropagation();
                      onOpenRerunEditor(br.collabBranchId, turnId, 'row');
                    }}
                  >
                    <ShellIcon name="refresh" className="ui-icon" />
                  </button>
                )}
              </div>
              <SubagentRerunBar
                branchId={br.collabBranchId}
                turnId={turnId}
                scope="row"
                rerunDisabled={rerunDisabled}
                hasOnRerunBranch={hasOnRerunBranch}
                rerunEditor={rerunEditor}
                rerunInstruction={rerunInstruction}
                rerunRefreshSynthesis={rerunRefreshSynthesis}
                onInstructionChange={onInstructionChange}
                onRefreshSynthesisChange={onRefreshSynthesisChange}
                onCancel={onCancelRerun}
                onSubmit={onSubmitRerun}
              />
            </div>
          );
        })}
        {showSynth && (
          <div className="fg-subagent-synthesis-row" data-activity-synthesis={synthStatus}>
            <span className="fg-subagent-row-icon">
              <ShellIcon name="layers" className="ui-icon" />
            </span>
            <span className="fg-subagent-synthesis-title">
              {synthStatus === 'completed' ? '总智能体汇总' : synthStatus === 'failed' ? '汇总失败' : '总智能体汇总中'}
            </span>
            <span className="fg-subagent-row-meta is-num">
              <span>{synthDur && synthDur !== '--' ? synthDur : synthStatus === 'completed' ? '已完成' : '工作中'}</span>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

export function SubagentDetailView({
  branch,
  turnSteps,
  roundNumber,
  branchTurnId,
  sessionId,
  workspaceFiles,
  expandedSubagentArtifacts,
  rerunDisabled,
  hasOnRerunBranch,
  rerunEditor,
  rerunInstruction,
  rerunRefreshSynthesis,
  renderStepStream,
  onBack,
  onToggleExpandArtifacts,
  onTabChange,
  onOpenDrillFile,
  onOpenRerunEditor,
  onInstructionChange,
  onRefreshSynthesisChange,
  onCancelRerun,
  onSubmitRerun,
}: {
  branch: CollaborationBranchState;
  turnSteps: ResearchStep[];
  roundNumber?: number;
  branchTurnId?: string;
  sessionId?: string;
  workspaceFiles: WorkspaceFileItem[];
  expandedSubagentArtifacts: Record<string, boolean>;
  rerunDisabled: boolean;
  hasOnRerunBranch: boolean;
  rerunEditor: SubagentRerunEditorState | null;
  rerunInstruction: string;
  rerunRefreshSynthesis: boolean;
  renderStepStream: (rawSteps: ResearchStep[], opts?: { hideBranchBadge?: boolean; streamKey?: string }) => React.ReactNode;
  onBack: () => void;
  onToggleExpandArtifacts: (branchId: string, expanded: boolean) => void;
  onTabChange: (tab: ResearchPanelTabId) => void;
  onOpenDrillFile: (file: WorkspaceFileItem) => void;
  onOpenRerunEditor: (branchId: string, turnId: string | undefined, scope: 'row' | 'detail') => void;
  onInstructionChange: (next: string) => void;
  onRefreshSynthesisChange: (next: boolean) => void;
  onCancelRerun: () => void;
  onSubmitRerun: (branchId: string, turnId?: string) => void;
}) {
  const branchSteps = turnSteps.filter((st) => st.collabBranchId === branch.collabBranchId);
  const isFailed = branch.status === 'failed' || branch.status === 'error';
  const isRunning = branch.status === 'running' || branch.status === 'in_progress';
  const dur = typeof branch.elapsedMs === 'number' && Number.isFinite(branch.elapsedMs)
    ? formatDuration(branch.elapsedMs)
    : '';
  const tok = formatTokensCompact(branch.usage);
  const metaBits = [
    formatSubagentStatusText(branch.status),
    dur && dur !== '--' ? dur : '',
    tok,
  ].filter(Boolean);
  const artifactPriority = (relPath: string): number => {
    const low = relPath.toLowerCase();
    if (/(?:^|\/)summary\.md$/.test(low)) return 0;
    if (low.endsWith('.chart.json')) return 1;
    if (/\.(?:xlsx?|csv|tsv)$/.test(low)) return 2;
    if (/\.(?:md|pdf|docx?|pptx?)$/.test(low)) return 3;
    if (low.endsWith('.py')) return 4;
    if (/\.rows\.json$/.test(low) || low.includes('/data/')) return 9;
    return 5;
  };
  const artifacts = [...(branch.artifactPaths || []).filter(Boolean)].sort(
    (a, b) => artifactPriority(a) - artifactPriority(b),
  );
  const artExpanded = Boolean(expandedSubagentArtifacts[branch.collabBranchId]);
  const visibleArtifacts = artExpanded ? artifacts : artifacts.slice(0, 6);
  const hiddenArtifactCount = Math.max(0, artifacts.length - visibleArtifacts.length);
  const openSubagentArtifact = (relPath: string) => {
    const matchedFile = workspaceFiles.find((f) => f.path === relPath) || {
      path: relPath,
      name: relPath.split('/').pop() || relPath,
      category: 'artifacts' as const,
    };
    onTabChange('files');
    onOpenDrillFile(matchedFile);
  };

  return (
    <div className="fg-source-detail-view fg-subagent-detail-view" data-subagent-detail="true" data-subagent-id={branch.collabBranchId}>
      <div className="fg-source-detail-nav">
        <button
          type="button"
          className="fg-source-detail-back"
          data-subagent-back="true"
          onClick={onBack}
        >
          <ShellIcon name="chevronLeft" />
          <ProviderIcon id={branch.harnessId || 'custom'} size={14} />
          <span className="fg-subagent-nav-title">{branch.taskTitle || branch.agentLabel || branch.collabBranchId}</span>
        </button>
        <div className="fg-subagent-nav-right">
          <span className={`fg-subagent-nav-meta is-num${isFailed ? ' is-failed' : isRunning ? ' is-running' : ''}`}>
            {metaBits.join(' · ')}
          </span>
          {hasOnRerunBranch && (
            <button
              type="button"
              className="fg-subagent-detail-rerun-btn"
              data-subagent-detail-rerun={branch.collabBranchId}
              disabled={rerunDisabled}
              data-tooltip={rerunDisabled ? '会话运行中，暂不可重跑' : '重跑本章并刷新终稿'}
              onClick={() => onOpenRerunEditor(branch.collabBranchId, branchTurnId, 'detail')}
            >
              <ShellIcon name="refresh" className="ui-icon" />
              <span>重跑本章</span>
            </button>
          )}
        </div>
      </div>
      <SubagentRerunBar
        branchId={branch.collabBranchId}
        turnId={branchTurnId}
        scope="detail"
        rerunDisabled={rerunDisabled}
        hasOnRerunBranch={hasOnRerunBranch}
        rerunEditor={rerunEditor}
        rerunInstruction={rerunInstruction}
        rerunRefreshSynthesis={rerunRefreshSynthesis}
        onInstructionChange={onInstructionChange}
        onRefreshSynthesisChange={onRefreshSynthesisChange}
        onCancel={onCancelRerun}
        onSubmit={onSubmitRerun}
      />

      <div className="fg-subagent-overview">
        <div className="fg-subagent-meta-line">
          <span>{roundNumber ? `隶属于第 ${roundNumber} 轮研究` : '隶属于当前会话'}</span>
          <span className="is-num">· 已执行 {branchSteps.length || branch.stepCount || 0} 步</span>
          {artifacts.length > 0 && <span className="is-num">· 产出 {artifacts.length} 份文件</span>}
        </div>
        {artifacts.length > 0 && (
          <div className="fg-subagent-artifacts">
            {visibleArtifacts.map((relPath) => (
              <button
                key={relPath}
                type="button"
                className="fg-subagent-artifact-chip"
                onClick={() => openSubagentArtifact(relPath)}
              >
                <FileTypeIcon name={relPath} size={13} />
                <span>{relPath.split('/').pop() || relPath}</span>
              </button>
            ))}
            {hiddenArtifactCount > 0 && (
              <button
                type="button"
                className="fg-subagent-artifact-chip fg-subagent-artifact-more is-num"
                onClick={() => onToggleExpandArtifacts(branch.collabBranchId, true)}
              >
                +{hiddenArtifactCount} 份文件
              </button>
            )}
            {artExpanded && artifacts.length > 6 && (
              <button
                type="button"
                className="fg-subagent-artifact-chip fg-subagent-artifact-more"
                onClick={() => onToggleExpandArtifacts(branch.collabBranchId, false)}
              >
                收起
              </button>
            )}
          </div>
        )}
        {branch.taskPrompt && (
          <details className="fg-subagent-task">
            <summary>
              <ShellIcon name="chevronRight" className="ui-icon fg-subagent-task-chev" />
              <span>派发任务说明</span>
            </summary>
            <pre className="fg-subagent-task-pre">{branch.taskPrompt}</pre>
          </details>
        )}
      </div>

      {isFailed && branch.error && (
        <div className="fg-activity-detail-section">
          <div className="fg-activity-detail-label">异常原因</div>
          <p className="fg-activity-detail-error">{branch.error}</p>
        </div>
      )}

      {isRunning && branch.currentAction && (
        <div className="fg-subagent-live-banner" data-subagent-live-action="true">
          <ShellIcon name="loaderDashed" className="ui-icon fg-collab-spin" />
          <span>{branch.currentAction}</span>
        </div>
      )}

      <div className="fg-subagent-trace-stream">
        {branchSteps.length > 0 ? (
          renderStepStream(branchSteps, { hideBranchBadge: true, streamKey: `sub:${branch.collabBranchId}` })
        ) : (
          <p className="fg-empty-inline">
            {isRunning ? '子智能体正在执行取证与验算…' : '暂无逐条工具执行记录'}
          </p>
        )}
      </div>

      {branch.summaryExcerpt && (() => {
        const summaryPath = branch.summaryFile || artifacts.find((p) => /(?:^|\/)summary\.md$/i.test(p)) || '';
        const displaySummary = branch.summaryTruncated && !branch.summaryExcerpt.endsWith('…')
          ? `${branch.summaryExcerpt}\n\n…`
          : branch.summaryExcerpt;
        return (
          <div className="fg-activity-detail-section fg-subagent-summary">
            <div className="fg-subagent-summary-head">
              <div className="fg-activity-detail-label">分支阶段结论</div>
              {summaryPath && (
                <button
                  type="button"
                  className="fg-subagent-summary-open"
                  data-open-full-summary={summaryPath}
                  onClick={() => openSubagentArtifact(summaryPath)}
                >
                  <span>查看完整 summary.md</span>
                  <ShellIcon name="externalLink" />
                </button>
              )}
            </div>
            <div className="fg-activity-detail-md fg-body">
              <SafeMarkdown
                content={displaySummary}
                resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
              />
            </div>
          </div>
        );
      })()}
    </div>
  );
}
