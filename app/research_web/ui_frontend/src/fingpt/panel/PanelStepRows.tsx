import React, { useState } from 'react';
import { ProviderIcon, ShellIcon } from '../../icons';
import type { ResearchStep } from '../../fingpt-m2-types';
import { classifyStepVisual, compactAgentBadgeLabel, humanizeActivityStep } from './activity-helpers';
import { formatDuration } from './source-formatters';

export function AgentAttributionBadge({
  agentLabel,
  harnessId,
  collabBranchId,
}: {
  agentLabel?: string;
  harnessId?: string;
  collabBranchId?: string;
}) {
  const { display, full } = compactAgentBadgeLabel(agentLabel, harnessId, collabBranchId);
  if (!display) return null;
  return (
    <span
      className="fg-agent-attr-badge"
      data-agent-attribution={full}
      data-collab-branch-id={collabBranchId || undefined}
      title={full}
    >
      {harnessId && <ProviderIcon id={harnessId} size={12} className="fg-agent-attr-icon" />}
      <span>{display}</span>
    </span>
  );
}

export function PanelStepRow({
  step,
  recoveredRetry = false,
  hideBranchBadge = false,
  onSelect,
}: {
  step: ResearchStep;
  recoveredRetry?: boolean;
  hideBranchBadge?: boolean;
  onSelect?: (step: ResearchStep, label: string) => void;
}) {
  const visual = classifyStepVisual(step);
  const info = humanizeActivityStep(step, visual);
  const isRunning = step.status === 'running' || step.status === 'in_progress';
  const isFailed = step.status === 'failed' || step.status === 'error';
  const hasArgs = Boolean(step.args && step.args !== '{}');
  const hasDetail = Boolean(step.detail && step.detail.trim());
  const hasReason = Boolean(step.reason && step.reason.trim());
  const expandable = hasArgs || hasDetail || hasReason;
  const isMutedNoise = !expandable && Boolean(info.noiseKey);
  const iconName = isRunning ? 'loaderDashed' : visual.icon;
  const iconTone = isFailed && !recoveredRetry ? 'failed' : isRunning ? 'running' : info.isThinking ? 'thinking' : 'done';

  const rowInner = (
    <>
      <span className="fg-step-icon" data-tone={iconTone} aria-hidden="true">
        <ShellIcon name={iconName} />
      </span>
      <span className="fg-panel-step-title" title={info.label.length > 36 ? info.label : undefined}>
        {info.label}
      </span>
      {!hideBranchBadge && (
        <AgentAttributionBadge agentLabel={step.agentLabel} harnessId={step.harnessId} collabBranchId={step.collabBranchId} />
      )}
      {isFailed && (
        recoveredRetry ? (
          <span className="fg-step-retry-tag">已重试</span>
        ) : (
          <span className="fg-step-fail-tag">失败</span>
        )
      )}
      {step.ms !== undefined && !isFailed && <span className="fg-panel-step-ms is-num">{formatDuration(step.ms)}</span>}
      {expandable && (
        <span className="fg-step-chevron" aria-hidden="true">
          <ShellIcon name="chevronRight" />
        </span>
      )}
    </>
  );

  return (
    <div
      className="fg-panel-step"
      data-status={step.status}
      data-kind={step.kind || 'tool'}
      data-thinking={info.isThinking ? 'true' : undefined}
      data-muted={isMutedNoise ? 'true' : undefined}
      data-retry-failure={recoveredRetry ? 'true' : undefined}
      data-step-icon={iconName}
    >
      {expandable ? (
        <button
          type="button"
          className="fg-panel-step-trigger"
          data-activity-step-open="true"
          onClick={() => onSelect?.(step, info.label)}
        >
          {rowInner}
        </button>
      ) : (
        <div className="fg-panel-step-trigger fg-panel-step-static">{rowInner}</div>
      )}
    </div>
  );
}

export function PanelStepGroupRow({
  label,
  steps,
  hideBranchBadge = false,
  onSelect,
}: {
  label: string;
  steps: ResearchStep[];
  hideBranchBadge?: boolean;
  onSelect?: (step: ResearchStep, label: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const groupIcon = steps.length > 0 ? classifyStepVisual(steps[0]).icon : 'hammer';
  return (
    <div className="fg-panel-step-group" data-open={open ? 'true' : undefined}>
      <button
        type="button"
        className="fg-panel-step-trigger fg-panel-step-group-trigger"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="fg-step-icon" data-tone="thinking" aria-hidden="true">
          <ShellIcon name={groupIcon} />
        </span>
        <span className="fg-panel-step-title">{label}</span>
        <span className="fg-panel-step-group-count is-num">× {steps.length}</span>
        <span className="fg-step-chevron" aria-hidden="true">
          <ShellIcon name={open ? 'chevronDown' : 'chevronRight'} />
        </span>
      </button>
      {open && (
        <div className="fg-panel-step-group-items">
          {steps.map((st, idx) => (
            <PanelStepRow key={st.callId || st.seq || idx} step={st} hideBranchBadge={hideBranchBadge} onSelect={onSelect} />
          ))}
        </div>
      )}
    </div>
  );
}
