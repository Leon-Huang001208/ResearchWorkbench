import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Badge, Button } from '../components';
import { FileTypeIcon } from '../FileTypeIcon';
import { classifyStepVisual, compactAgentBadgeLabel } from '../FinGPTResearchPanel';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from '../icons';
import { SafeMarkdown } from '../workspace-utils';
import type {
  CollaborationBranchState,
  CollaborationMeta,
  ResearchTimelineItem,
  TodoTreeTopic,
} from '../fingpt-m2-types';
import {
  collabBranchStateBadge,
  durationLabel,
  formatCompletedClock,
  formatLiveTimer,
  formatMetaDuration,
  formatMetaTokensSummary,
  formatWorkedDuration,
  groupTimelineBlocks,
  labels,
  stepToTimelineItem,
  summarizeActionGroup,
  timelineItemToStep,
  toolGroup,
  toolQuery,
} from './fingpt-helpers';
import type { Step, TimelineGroupCategory } from './fingpt-types';

export function StepLine({
  step: s,
  m2Mode = false,
  onInspectInActivity,
}: {
  step: Step;
  m2Mode?: boolean;
  onInspectInActivity?: (step: Step) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const query = toolQuery(s);
  const visual = classifyStepVisual(s, { legacyAlphaDesk: !m2Mode });
  const isRunning = s.status === 'running' || s.status === 'in_progress';
  const iconName = isRunning ? 'loaderDashed' : visual.icon;
  if (s.kind === 'summary' || s.kind === 'note') return <div className="fg-intro">{s.detail || s.title}</div>;
  const special = s.name && /^(research_|skill|subagent|ask_user|rwb_record)/.test(s.name);
  const displayQuery =
    s.kind === 'file' && !m2Mode
      ? '完成' + s.title.replace(/^新建 /, '创建文件 ').replace(/^更新 /, '修改文件 ')
      : visual.cleanTitle && visual.cleanTitle !== s.title
        ? visual.cleanTitle
        : query;
  const canJumpToActivity = Boolean(m2Mode && onInspectInActivity && s.kind !== 'thinking');

  return (
    <div className="fg-step" data-status={s.status} data-kind={s.kind || 'tool'} data-step-icon={iconName}>
      <Button
        variant="ghost"
        size="sm"
        aria-expanded={canJumpToActivity ? undefined : expanded}
        onClick={() => {
          if (canJumpToActivity) {
            onInspectInActivity?.(s);
          } else {
            setExpanded(!expanded);
          }
        }}
        data-tooltip={
          canJumpToActivity
            ? '在右侧活动面板查看详情'
            : [s.kind === 'thinking' ? '思考过程' : toolGroup(s), s.name, query, s.reason].filter(Boolean).join(' · ')
        }
      >
        <ShellIcon name={iconName} />
        {s.kind === 'thinking' ? (
          <span className="fg-step-query">{s.title || '思考过程'}</span>
        ) : s.kind === 'tool' && !special ? (
          <>
            {visual.verb && <span>{visual.verb}</span>}
            <span className="fg-step-query">{displayQuery}</span>
          </>
        ) : (
          <>
            {m2Mode && visual.verb && <span>{visual.verb}</span>}
            <span className="fg-step-query">{displayQuery}</span>
          </>
        )}
        {s.reason && s.reason !== '未确认完成' && <span className="fg-reason">{s.reason}</span>}
        {(s.agentLabel || s.collabBranchId) &&
          (() => {
            const { display, full } = compactAgentBadgeLabel(s.agentLabel, s.harnessId, s.collabBranchId);
            return display ? (
              <span className="fg-branch-badge" data-branch-badge={full} title={full}>
                {s.harnessId && <ProviderIcon id={s.harnessId} size={12} />}
                <span>{display}</span>
              </span>
            ) : null;
          })()}
        {(s.kind === 'tool' || s.kind === 'step') && durationLabel(s.ms) && (
          <span className="fg-elapsed">{durationLabel(s.ms)}</span>
        )}
      </Button>
      {expanded && (
        <div className="fg-detail">
          <strong>{s.name || s.title}</strong> · {labels[s.status] || s.status}
          {s.kind === 'tool' && <> · {toolGroup(s)}</>}
          {s.args && s.args !== '{}' && <pre>{s.args}</pre>}
          {s.detail && <div className="fg-step-body">{s.detail}</div>}
        </div>
      )}
    </div>
  );
}

export function Activity({ steps, m2Mode = false }: { steps: Step[]; m2Mode?: boolean }) {
  return (
    <div className="fg-steps">
      {steps.map((s, i) => (
        <StepLine key={s.callId || s.seq || i} step={s} m2Mode={m2Mode} />
      ))}
    </div>
  );
}

export function TimelineActionGroup({
  category,
  items,
  onInspectInActivity,
}: {
  category: TimelineGroupCategory;
  items: ResearchTimelineItem[];
  onInspectInActivity?: (step: Step) => void;
}) {
  const [open, setOpen] = useState(false);
  const { icon, label } = summarizeActionGroup(category, items);
  const failedCount = items.filter((it) => it.status === 'failed').length;
  const groupClock = formatCompletedClock(items.at(-1)?.createdAt);
  return (
    <div className="fg-tl-group" data-tl-group={category} data-open={open || undefined}>
      <button
        type="button"
        className="fg-tl-group-trigger"
        aria-expanded={open}
        data-step-icon={icon}
        onClick={() => setOpen((v) => !v)}
      >
        <ShellIcon name={icon} />
        <span className="fg-tl-group-label">{label}</span>
        {failedCount > 0 && <span className="fg-tl-group-fail is-num">{failedCount} 项失败</span>}
        {groupClock && <time className="fg-tl-group-ts is-num">{groupClock}</time>}
      </button>
      {open && (
        <div className="fg-tl-group-items">
          {items.map((item, idx) => (
            <StepLine key={item.id || idx} step={timelineItemToStep(item)} m2Mode onInspectInActivity={onInspectInActivity} />
          ))}
        </div>
      )}
    </div>
  );
}

export function CollaborationTimelineTrack({
  meta,
  onOpenBranch,
  onOpenNotes,
}: {
  meta: CollaborationMeta;
  onOpenBranch?: (branchId: string) => void;
  onOpenNotes?: () => void;
}) {
  const [listOpen, setListOpen] = useState(true);
  const leadName = cleanHarnessDisplayName(meta.lead?.harnessName || meta.lead?.harnessId || '') || '主底座';
  const leadId = meta.lead?.harnessId || 'custom';
  const branches: CollaborationBranchState[] = meta.branches || [];
  const failedBranches = branches.filter((b) => b.status === 'failed');
  const failedIds = meta.failedBranches?.length ? meta.failedBranches : failedBranches.map((b) => b.collabBranchId);
  const doneCount = branches.filter((b) => b.status === 'completed').length;
  const runningCount = branches.filter((b) => b.status === 'running' || b.status === 'in_progress').length;
  const dispatchMode = meta.dispatchMode || 'multi_harness';
  const isSubagentSwarm = dispatchMode === 'outline_parallel' || dispatchMode === 'dynamic_subagents';
  const showSynthesis = Boolean(meta.stage === 'synthesis' || meta.stage === 'completed' || meta.synthesisStatus);
  const synthStatus = (meta.synthesisStatus || (meta.stage === 'completed' ? 'completed' : 'running')).toLowerCase();
  const synthLabel =
    synthStatus === 'completed'
      ? failedIds.length > 0
        ? `已完成汇总（已披露 ${failedIds.length} 路失败降级）`
        : '已完成总智能体汇总'
      : synthStatus === 'failed'
        ? '汇总失败'
        : synthStatus === 'cancelled'
          ? '汇总已停止'
          : '总智能体正在汇总各分支结论…';

  if (isSubagentSwarm) {
    const swarmTitle = dispatchMode === 'outline_parallel' ? '分章协作' : '子智能体协作';
    const activeBranch = branches.find((b) => b.status === 'running' || b.status === 'in_progress');
    const swarmHint =
      runningCount > 1
        ? `${runningCount} 路并行推进中`
        : runningCount === 1 && activeBranch
          ? activeBranch.taskTitle || activeBranch.agentLabel || '推进中'
          : showSynthesis && synthStatus === 'running'
            ? '正在汇总结论'
            : '';
    return (
      <div
        className="fg-collab-track fg-collab-swarm"
        data-collab-timeline="true"
        data-collab-mode={dispatchMode}
        data-collab-stage={meta.stage || 'plan'}
        data-expanded={listOpen ? 'true' : 'false'}
      >
        <div className="fg-stream-todo-bar" data-collab-milestone="plan">
          <button
            type="button"
            className="fg-stream-todo-toggle"
            aria-expanded={listOpen}
            onClick={() => setListOpen((prev) => !prev)}
          >
            <ShellIcon name="network" className="ui-icon fg-stream-todo-lead-icon" />
            <span className="fg-stream-todo-title">{swarmTitle}</span>
            <span className="fg-stream-todo-count is-num">
              {doneCount}/{branches.length}
            </span>
            {swarmHint && (
              <span className="fg-stream-todo-current" data-tooltip={swarmHint}>
                <span className="fg-stream-todo-dot" aria-hidden="true">
                  ·
                </span>
                <span className="fg-stream-todo-current-text">{swarmHint}</span>
              </span>
            )}
            <ShellIcon
              name={listOpen ? 'chevronDown' : 'chevronRight'}
              className="ui-icon fg-stream-todo-chev fg-stream-todo-head-chev"
            />
          </button>
          {onOpenNotes && (
            <button
              type="button"
              className="fg-stream-todo-open"
              onClick={onOpenNotes}
              data-tooltip="在右侧笔记面板查看研究清单与专题笔记"
            >
              笔记
            </button>
          )}
        </div>

        {listOpen && branches.length > 0 && (
          <ul className="fg-collab-swarm-list">
            {branches.map((branch) => {
              const isDone = branch.status === 'completed';
              const isRunning = branch.status === 'running' || branch.status === 'in_progress';
              const isFailed = branch.status === 'failed';
              const cleanName = cleanHarnessDisplayName(branch.harnessName || branch.agentLabel || branch.harnessId) || '子智能体';
              const displayTitle = branch.taskTitle || branch.agentLabel || cleanName;
              const liveAction = isRunning && branch.currentAction ? branch.currentAction : '';
              return (
                <li
                  key={branch.collabBranchId}
                  className="fg-collab-swarm-item"
                  data-collab-branch={branch.collabBranchId}
                  data-branch-status={branch.status}
                  data-done={isDone ? 'true' : 'false'}
                  data-active={isRunning ? 'true' : undefined}
                >
                  <button
                    type="button"
                    className="fg-collab-swarm-btn"
                    disabled={!onOpenBranch}
                    title={onOpenBranch ? '点击查看该子智能体完整执行记录' : undefined}
                    onClick={() => onOpenBranch?.(branch.collabBranchId)}
                  >
                    <span className="fg-stream-todo-state" aria-hidden="true">
                      {isDone ? (
                        <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                      ) : isFailed ? (
                        <ShellIcon name="warning" className="ui-icon fg-inspector-trail-danger" />
                      ) : isRunning ? (
                        <svg className="fg-stream-todo-state-active" viewBox="0 0 16 16" aria-hidden="true">
                          <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                          <circle className="fg-stream-todo-circle-core" cx="8" cy="8" r="2.3" />
                        </svg>
                      ) : (
                        <svg className="fg-stream-todo-state-idle" viewBox="0 0 16 16" aria-hidden="true">
                          <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                        </svg>
                      )}
                    </span>
                    <span className="fg-collab-swarm-title">{displayTitle}</span>
                    {liveAction && (
                      <span className="fg-collab-swarm-live" data-branch-live-action="true">
                        · {liveAction}
                      </span>
                    )}
                    {isFailed && (
                      <span className="fg-collab-swarm-fail" data-branch-state-badge="failed">
                        失败降级
                      </span>
                    )}
                    {onOpenBranch && <ShellIcon name="chevronRight" className="ui-icon fg-collab-swarm-chev" />}
                  </button>
                  {isFailed && branch.error && (
                    <div className="fg-collab-branch-error" role="status" data-branch-error="true">
                      <ShellIcon name="warning" />
                      <span>分支失败降级：{branch.error}</span>
                    </div>
                  )}
                </li>
              );
            })}
            {showSynthesis && (
              <li
                className="fg-collab-swarm-item is-synthesis"
                data-collab-milestone="synthesis"
                data-synthesis-status={synthStatus}
                data-done={synthStatus === 'completed' ? 'true' : 'false'}
                data-active={synthStatus === 'running' ? 'true' : undefined}
              >
                <div className="fg-collab-swarm-btn is-static">
                  <span className="fg-stream-todo-state" aria-hidden="true">
                    {synthStatus === 'completed' ? (
                      <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                    ) : synthStatus === 'failed' ? (
                      <ShellIcon name="warning" className="ui-icon fg-inspector-trail-danger" />
                    ) : (
                      <svg className="fg-stream-todo-state-active" viewBox="0 0 16 16" aria-hidden="true">
                        <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                        <circle className="fg-stream-todo-circle-core" cx="8" cy="8" r="2.3" />
                      </svg>
                    )}
                  </span>
                  <span className="fg-collab-swarm-title">{synthLabel}</span>
                </div>
              </li>
            )}
          </ul>
        )}
      </div>
    );
  }

  const stageTitle = `主底座拆解 · ${leadName}`;
  const stageMeta = branches.length > 0 ? `派发 ${branches.length} 路并行` : '';
  return (
    <div
      className="fg-collab-track"
      data-collab-timeline="true"
      data-collab-mode={dispatchMode}
      data-collab-stage={meta.stage || 'plan'}
    >
      <div className="fg-collab-stage-row" data-collab-milestone="plan">
        <ShellIcon name="network" className="ui-icon fg-collab-stage-icon" />
        <ProviderIcon id={leadId} size={14} />
        <span className="fg-collab-stage-title">{stageTitle}</span>
        {(stageMeta || onOpenNotes) && (
          <span className="fg-collab-stage-right">
            {stageMeta && <span className="fg-collab-stage-meta is-num">{stageMeta}</span>}
            {onOpenNotes && (
              <button
                type="button"
                className="fg-stream-todo-open"
                onClick={onOpenNotes}
                data-tooltip="在右侧笔记面板查看研究清单与专题笔记"
              >
                笔记
              </button>
            )}
          </span>
        )}
      </div>

      {branches.length > 0 && (
        <div className="fg-collab-branches">
          {branches.map((branch) => {
            const st = collabBranchStateBadge(branch.status);
            const cleanName = cleanHarnessDisplayName(branch.harnessName || branch.agentLabel || branch.harnessId) || '子智能体';
            const durText =
              typeof branch.elapsedMs === 'number' && Number.isFinite(branch.elapsedMs) ? formatMetaDuration(branch.elapsedMs) : '';
            const totalTok =
              typeof branch.usage?.totalTokens === 'number' && branch.usage.totalTokens > 0
                ? branch.usage.totalTokens >= 1000
                  ? `${(branch.usage.totalTokens / 1000).toFixed(1).replace(/\.0$/, '')}K`
                  : `${branch.usage.totalTokens}`
                : '';
            const tokText = dispatchMode === 'multi_harness' ? formatMetaTokensSummary(branch.usage) : totalTok;
            const stepText = typeof branch.stepCount === 'number' && branch.stepCount > 0 ? `${branch.stepCount} 步` : '';
            const isRunning = branch.status === 'running' || branch.status === 'in_progress';
            const isPending = branch.status === 'pending' || branch.status === 'queued';
            const displayTitle = branch.taskTitle || branch.agentLabel || cleanName;
            const liveAction = (isRunning || isPending) && branch.currentAction ? branch.currentAction : '';
            const showSubtitle = Boolean(branch.role && branch.role !== displayTitle && dispatchMode === 'multi_harness');
            return (
              <div
                key={branch.collabBranchId}
                className={`fg-collab-branch-row${onOpenBranch ? ' is-interactive' : ''}`}
                data-collab-branch={branch.collabBranchId}
                data-branch-status={branch.status}
              >
                <button
                  type="button"
                  className="fg-collab-branch-main fg-collab-branch-btn"
                  disabled={!onOpenBranch}
                  title={onOpenBranch ? '点击查看该子智能体完整执行记录' : undefined}
                  onClick={() => onOpenBranch?.(branch.collabBranchId)}
                >
                  <ProviderIcon id={branch.harnessId || 'custom'} size={14} className="fg-collab-branch-icon" />
                  <span className="fg-collab-branch-text">
                    <span className="fg-collab-branch-name">{displayTitle}</span>
                    {liveAction && (
                      <span className="fg-collab-branch-live" data-branch-live-action="true">
                        {liveAction}
                      </span>
                    )}
                    {!liveAction && showSubtitle && <span className="fg-collab-branch-task">{branch.role}</span>}
                  </span>
                  <span className="fg-collab-branch-right">
                    {isRunning && <ShellIcon name="loaderDashed" className="ui-icon fg-collab-spin" />}
                    {stepText && <span className="fg-collab-branch-metric is-num">{stepText}</span>}
                    <Badge size="sm" tone={st.tone} data-branch-state-badge={branch.status}>
                      {st.label}
                    </Badge>
                    {durText && <span className="fg-collab-branch-metric is-num">{durText}</span>}
                    {tokText && <span className="fg-collab-branch-metric is-num">{tokText}</span>}
                    {onOpenBranch && <ShellIcon name="externalLink" className="ui-icon fg-collab-branch-open" />}
                  </span>
                </button>
                {branch.status === 'failed' && branch.error && (
                  <div className="fg-collab-branch-error" role="status" data-branch-error="true">
                    <ShellIcon name="warning" />
                    <span>分支失败降级：{branch.error}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {showSynthesis && (
        <div
          className="fg-collab-stage-row fg-collab-synthesis-row"
          data-collab-milestone="synthesis"
          data-synthesis-status={synthStatus}
        >
          <ShellIcon name={synthStatus === 'running' ? 'loaderDashed' : 'layers'} className="ui-icon fg-collab-stage-icon" />
          <ProviderIcon id={leadId} size={14} />
          <span className="fg-collab-stage-title">{synthLabel}</span>
          {typeof meta.lead?.elapsedMs === 'number' && Number.isFinite(meta.lead.elapsedMs) && (
            <span className="fg-collab-stage-meta is-num">{formatMetaDuration(meta.lead.elapsedMs)}</span>
          )}
        </div>
      )}
    </div>
  );
}

export function TodoTreeStreamCard({
  tree,
  running,
  onOpenNotes,
}: {
  tree: TodoTreeTopic[];
  running: boolean;
  onOpenNotes?: () => void;
}) {
  const [treeOpen, setTreeOpen] = useState(true);
  const [topicOverrides, setTopicOverrides] = useState<Record<string, boolean>>({});
  if (!tree.length) return null;
  const totalCount = tree.reduce((acc, topic) => acc + (topic.totalCount || topic.children.length || 1), 0);
  const completedCount = tree.reduce((acc, topic) => acc + (topic.completedCount || 0), 0);
  const allDone = totalCount > 0 && completedCount >= totalCount;
  const activeTopic =
    tree.find((topic) => !topic.done && topic.completedCount > 0) || tree.find((topic) => !topic.done) || null;
  const activeSummary = allDone ? '' : activeTopic ? activeTopic.title : '';

  return (
    <div
      className="fg-stream-todo-tree"
      data-todo-tree-stream="true"
      data-expanded={treeOpen ? 'true' : 'false'}
      data-complete={allDone ? 'true' : 'false'}
    >
      <div className="fg-stream-todo-bar">
        <button
          type="button"
          className="fg-stream-todo-toggle"
          data-todo-stream-toggle="true"
          aria-expanded={treeOpen}
          onClick={() => setTreeOpen((prev) => !prev)}
        >
          <ShellIcon name="listChecks" className="ui-icon fg-stream-todo-lead-icon" />
          <span className="fg-stream-todo-title">任务</span>
          <span className="fg-stream-todo-count is-num">
            {completedCount}/{totalCount}
          </span>
          {activeSummary && (
            <span className="fg-stream-todo-current" data-tooltip={activeSummary}>
              <span className="fg-stream-todo-dot" aria-hidden="true">
                ·
              </span>
              <span className="fg-stream-todo-current-text">{activeSummary}</span>
            </span>
          )}
          <ShellIcon
            name={treeOpen ? 'chevronDown' : 'chevronRight'}
            className="ui-icon fg-stream-todo-chev fg-stream-todo-head-chev"
          />
        </button>
      </div>
      {treeOpen && (
        <ul className="fg-stream-todo-topics">
          {tree.map((topic) => {
            const isActiveTopic = Boolean(activeTopic && topic.id === activeTopic.id);
            const hasChildren = topic.children.length > 0;
            const isExpanded = Boolean(hasChildren && topicOverrides[topic.id]);
            const inProgress = !topic.done && running && isActiveTopic;
            return (
              <li
                key={topic.id}
                className="fg-stream-todo-topic"
                data-todo-topic={topic.id}
                data-done={topic.done ? 'true' : 'false'}
                data-active={inProgress ? 'true' : undefined}
              >
                <button
                  type="button"
                  className="fg-stream-todo-topic-btn"
                  aria-expanded={hasChildren ? isExpanded : undefined}
                  disabled={!hasChildren}
                  onClick={() => {
                    if (!hasChildren) return;
                    setTopicOverrides((prev) => ({ ...prev, [topic.id]: !isExpanded }));
                  }}
                >
                  <span className="fg-stream-todo-state" aria-hidden="true">
                    {topic.done ? (
                      <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                    ) : inProgress ? (
                      <svg className="fg-stream-todo-state-active" viewBox="0 0 16 16" aria-hidden="true">
                        <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                        <circle className="fg-stream-todo-circle-core" cx="8" cy="8" r="2.3" />
                      </svg>
                    ) : (
                      <svg className="fg-stream-todo-state-idle" viewBox="0 0 16 16" aria-hidden="true">
                        <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                      </svg>
                    )}
                  </span>
                  <span className="fg-stream-todo-topic-title">{topic.title}</span>
                </button>
                {isExpanded && hasChildren && (
                  <ul className="fg-stream-todo-children">
                    {topic.children.map((child) => (
                      <li
                        key={child.id}
                        className="fg-stream-todo-child"
                        data-todo-subitem={child.id}
                        data-done={child.done ? 'true' : 'false'}
                      >
                        <span className="fg-stream-todo-state" aria-hidden="true">
                          {child.done ? (
                            <ShellIcon name="check" className="ui-icon fg-stream-todo-state-done" />
                          ) : (
                            <svg className="fg-stream-todo-state-idle" viewBox="0 0 16 16" aria-hidden="true">
                              <circle className="fg-stream-todo-circle-ring" cx="8" cy="8" r="4.8" />
                            </svg>
                          )}
                        </span>
                        <span className="fg-todo-tree-num is-num">{child.number}</span>
                        <span className="fg-stream-todo-child-title">{child.title}</span>
                        {child.notePath && onOpenNotes && (
                          <button
                            type="button"
                            className="fg-todo-note-link"
                            data-stream-subnote={child.notePath}
                            onClick={onOpenNotes}
                          >
                            <FileTypeIcon name={child.notePath} size={12} />
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function ResearchTrail({
  steps,
  plan,
  timeline,
  todoTree,
  collaborationMeta,
  running,
  agent,
  stage,
  startedAt,
  m2Mode = false,
  durationMs,
  turnId,
  onOpenNotes,
  onOpenActivity,
}: {
  steps: Step[];
  plan: Step[];
  timeline?: ResearchTimelineItem[];
  todoTree?: TodoTreeTopic[];
  collaborationMeta?: CollaborationMeta;
  running: boolean;
  agent: boolean;
  stage?: string;
  startedAt?: string;
  completedAt?: string;
  m2Mode?: boolean;
  durationMs?: number;
  turnId?: string;
  onOpenNotes?: () => void;
  onOpenActivity?: (opts?: { turnId?: string; step?: Step; branchId?: string }) => void;
}) {
  const [expand, setExpand] = useState<boolean | null>(null);
  const hasCollab = Boolean(collaborationMeta?.enabled);
  const collabDispatchMode = collaborationMeta?.dispatchMode || 'multi_harness';
  const isSubagentCollab = hasCollab && (collabDispatchMode === 'outline_parallel' || collabDispatchMode === 'dynamic_subagents');
  const hasCollabBranches = hasCollab && Boolean(collaborationMeta?.branches?.length);
  const hasTodoTree = Boolean(todoTree && todoTree.length > 0);
  const expanded = expand ?? (m2Mode ? running || (hasCollab && !isSubagentCollab) : agent || running);
  const [elapsedSec, setElapsedSec] = useState<number>(() => {
    if (startedAt) {
      const startMs = Date.parse(startedAt);
      if (!Number.isNaN(startMs)) return Math.max(0, Math.floor((Date.now() - startMs) / 1000));
    }
    return 0;
  });
  useEffect(() => {
    if (!m2Mode || !running) return;
    const baseMs = startedAt && !Number.isNaN(Date.parse(startedAt)) ? Date.parse(startedAt) : Date.now();
    const tick = () => setElapsedSec(Math.max(0, Math.floor((Date.now() - baseMs) / 1000)));
    tick();
    const timer = globalThis.setInterval(tick, 1000);
    return () => globalThis.clearInterval(timer);
  }, [m2Mode, running, startedAt]);

  const body = useRef<HTMLDivElement>(null);
  const end = useRef(true);
  const rawTimeline = m2Mode
    ? timeline && timeline.length
      ? timeline
      : steps.filter((s) => s.kind !== 'plan' && s.title !== '研究完成').map(stepToTimelineItem)
    : [];
  const hideChildStepsInMain = isSubagentCollab && Boolean(collaborationMeta?.branches?.length);
  const visibleMainTimeline = hideChildStepsInMain ? rawTimeline.filter((item) => !item.collabBranchId) : rawTimeline;
  const tlBlocks = m2Mode ? groupTimelineBlocks(visibleMainTimeline) : [];

  useLayoutEffect(() => {
    const el = body.current;
    if (el && end.current) el.scrollTop = el.scrollHeight;
  }, [steps.length, visibleMainTimeline.length, expanded]);

  if (!steps.length && !running && !plan.length && !tlBlocks.length && !hasCollab && !hasTodoTree) return null;

  if (m2Mode) {
    const workedText = formatWorkedDuration(durationMs);
    const branchCount = collaborationMeta?.branches?.length || 0;
    const subagentCountSuffix = isSubagentCollab && branchCount > 0 && !expanded ? ` · ${branchCount} 个子智能体` : '';
    const collabPrefix =
      collabDispatchMode === 'outline_parallel'
        ? '分章并行研究'
        : collabDispatchMode === 'dynamic_subagents'
          ? '子智能体协作'
          : '多底座协同';
    const collabRunningLabel =
      collabDispatchMode === 'outline_parallel'
        ? '分章并行研究中'
        : collabDispatchMode === 'dynamic_subagents'
          ? '子智能体协作中'
          : '多底座协同工作中';
    const headerText = running
      ? `${hasCollab ? collabRunningLabel : '正在工作'} · ${formatLiveTimer(elapsedSec)}`
      : workedText
        ? `${hasCollab ? `${collabPrefix} · ` : ''}工作了 ${workedText}${subagentCountSuffix}`
        : rawTimeline.length > 0
          ? `已执行 ${rawTimeline.length} 项操作${subagentCountSuffix}`
          : hasCollab
            ? `${collabPrefix}过程${subagentCountSuffix}`
            : '执行过程';
    const inspectStepInActivity = onOpenActivity
      ? (step: Step) => onOpenActivity({ turnId: step.turnId || turnId, step })
      : undefined;

    return (
      <section
        className="fg-trail fg-trail-v2"
        aria-label="研究过程"
        data-agent={agent}
        data-active={running}
        data-collab={hasCollab ? 'true' : undefined}
      >
        <div className="fg-tl-header-row">
          <Button
            variant="ghost"
            className="fg-think fg-tl-header"
            size="sm"
            aria-expanded={expanded}
            onClick={() => setExpand(!expanded)}
          >
            {(running || hasCollab) && <ShellIcon name={running ? 'loaderDashed' : 'network'} />}
            <span className="is-num">{headerText}</span>
            <ShellIcon name={expanded ? 'chevronDown' : 'chevronRight'} className="ui-icon fg-tl-header-chevron" />
          </Button>
        </div>
        {expanded && (
          <div className="fg-think-body fg-tl-body" ref={body}>
            {hasTodoTree && todoTree && !hasCollabBranches && (
              <TodoTreeStreamCard tree={todoTree} running={running} onOpenNotes={onOpenNotes} />
            )}
            {hasCollab && collaborationMeta && (
              <CollaborationTimelineTrack
                meta={collaborationMeta}
                onOpenBranch={onOpenActivity ? (branchId) => onOpenActivity({ turnId, branchId }) : undefined}
                onOpenNotes={hasTodoTree ? onOpenNotes : undefined}
              />
            )}
            {!tlBlocks.length && !plan.length && !hasCollab && !hasTodoTree && running && (
              <div className="fg-tl-narration">{stage || '正在理解研究需求并准备工具…'}</div>
            )}
            {plan.length > 0 && (
              <div className="fg-tl-plan">
                {plan.map((p, i) => (
                  <div className="fg-task-q" key={p.subId || i} data-status={p.status}>
                    <span>
                      {p.status === 'completed' ? (
                        <ShellIcon name="check" />
                      ) : p.status === 'failed' ? (
                        <ShellIcon name="errorCircle" />
                      ) : p.status === 'interrupted' || p.status === 'cancelled' ? (
                        <ShellIcon name="stop" />
                      ) : p.status === 'in_progress' ? (
                        <ShellIcon name="loaderDashed" />
                      ) : (
                        <ShellIcon name="clock" />
                      )}
                    </span>
                    <strong>{p.title}</strong>
                  </div>
                ))}
              </div>
            )}
            {tlBlocks.map((block) => {
              if (block.type === 'narration') {
                return (
                  <div key={block.key} className="fg-tl-narration" data-timeline-kind="narration">
                    <SafeMarkdown content={block.item.summary} />
                  </div>
                );
              }
              if (block.type === 'milestone') {
                const kind = (block.item.kind || '').toLowerCase();
                const mIcon =
                  kind === 'compaction'
                    ? 'arrowUpDown'
                    : kind === 'collab_plan'
                      ? 'network'
                      : kind === 'collab_synthesis'
                        ? 'layers'
                        : 'refresh';
                const mLabel =
                  block.item.summary ||
                  (kind === 'compaction'
                    ? '上下文已压缩'
                    : kind === 'handoff'
                      ? '已跨底座接续'
                      : kind === 'collab_plan'
                        ? '主底座已拆解协同子任务'
                        : kind === 'collab_synthesis'
                          ? '主底座正在汇总协同结论'
                          : '已收到纠偏指令');
                return (
                  <div key={block.key} className="fg-tl-milestone" data-timeline-kind={kind || 'milestone'}>
                    <ShellIcon name={mIcon} />
                    <span>{mLabel}</span>
                  </div>
                );
              }
              if (block.type === 'group') {
                return (
                  <TimelineActionGroup
                    key={block.key}
                    category={block.category}
                    items={block.items}
                    onInspectInActivity={inspectStepInActivity}
                  />
                );
              }
              return (
                <StepLine
                  key={block.key}
                  step={timelineItemToStep(block.item)}
                  m2Mode
                  onInspectInActivity={inspectStepInActivity}
                />
              );
            })}
          </div>
        )}
      </section>
    );
  }

  // Legacy / non-M2 ResearchTrail fallback (e.g. local DataHub lookup feed)
  const tools = steps.filter((s) => s.kind === 'tool');
  const succeeded = tools.filter((s) => s.status === 'completed').length;
  const failed = tools.filter((s) => s.status === 'failed' && s.reason !== '未确认完成').length;
  const unresolved = tools.length - succeeded - failed;
  const hasIssue = failed > 0 || (!running && unresolved > 0);
  const grouped = new Set(plan.map((p, i) => p.subId || String(i + 1)));
  const items = steps.filter((s) => s.kind !== 'plan' && s.title !== '研究完成');
  const loose = items.filter((s) => !s.subId || !grouped.has(s.subId));
  const intro = loose.filter((s) => s.kind === 'summary' && s.title !== '研究小结');
  const other = loose.filter((s) => !intro.includes(s));
  const opCount = items.length || plan.length;
  const durText = typeof durationMs === 'number' && Number.isFinite(durationMs) && durationMs > 0 ? formatMetaDuration(durationMs) : '';

  return (
    <section className="fg-trail" aria-label="研究过程" data-agent={agent} data-active={running}>
      <Button variant="ghost" className="fg-think" size="sm" aria-expanded={expanded} onClick={() => setExpand(!expanded)}>
        <ShellIcon name={running ? 'loaderDashed' : agent ? 'hammer' : hasIssue ? 'search' : 'checkCircle'} />
        {agent ? (
          <>
            {running ? '正在执行研究' : opCount > 0 ? `已执行 ${opCount} 项操作` : '执行过程'}
            {durText && <span className="is-num">· {durText}</span>}
          </>
        ) : (
          <>
            {running ? '分析中' : tools.length ? '检索记录' : '分析过程'}
            {succeeded > 0 && <span>{succeeded} 次成功</span>}
            {failed > 0 && <span className={failed === tools.length ? 'fg-reason' : 'fg-partial'}>{failed} 次失败</span>}
            {unresolved > 0 && <span>{unresolved} 次{running ? '进行中' : '未确认'}</span>}
          </>
        )}
        <ShellIcon name={expanded ? 'chevronUp' : 'chevronDown'} />
      </Button>
      {expanded && (
        <div
          className="fg-think-body"
          ref={body}
          onScroll={(e) => {
            const el = e.currentTarget;
            end.current = el.scrollTop + el.clientHeight >= el.scrollHeight - 36;
          }}
        >
          {agent && !steps.length && !plan.length && running && <div className="fg-intro">正在理解您的需求并规划任务…</div>}
          {!agent && !steps.length && running && <div className="fg-intro">{stage || '资料搜集中…'}</div>}
          {agent && <Activity steps={intro} m2Mode={false} />}
          {plan.map((p, i) => {
            const matched = items.filter((s) => s.subId === (p.subId || String(i + 1)));
            const note = matched.find((s) => s.kind === 'note');
            return (
              <section className="fg-task" key={i}>
                <div className="fg-task-q" data-status={p.status}>
                  <span>
                    {p.status === 'completed' ? (
                      <ShellIcon name="check" />
                    ) : p.status === 'failed' ? (
                      <ShellIcon name="errorCircle" />
                    ) : p.status === 'interrupted' || p.status === 'cancelled' ? (
                      <ShellIcon name="stop" />
                    ) : p.status === 'in_progress' ? (
                      <ShellIcon name="loaderDashed" />
                    ) : (
                      <ShellIcon name="clock" />
                    )}
                  </span>
                  <strong>
                    {!agent && i + 1 + '. '}
                    {p.title}
                  </strong>
                </div>
                <div className="fg-task-steps">
                  <Activity steps={matched.filter((s) => s.kind !== 'note')} m2Mode={false} />
                  {note?.detail && <p>{note.detail.replace(/\[S\d+\]|[*#|>]/g, '').replace(/\s+/g, ' ').slice(0, 90)}…</p>}
                </div>
              </section>
            );
          })}
          <Activity steps={agent ? other : loose} m2Mode={false} />
        </div>
      )}
    </section>
  );
}
