/**
 * R30.7C Shared Config Diff Preview & Lifecycle Status Modal.
 *
 * Personal reversible preferences apply immediately (in AvatarPrefsPopover).
 * Shared / team / system configurations MUST preview before/after diffs,
 * affected scope, explicit lifecycle state (`saved` / `pending` / `active` / `failed`),
 * and guarantee that in-flight tasks are NEVER forcibly restarted.
 */

import { Badge, Button, GlassModal, StatusBanner, type Tone } from './components';
import { ShellIcon } from './icons';

export type ConfigLifecycleState = 'saved' | 'pending' | 'active' | 'failed';

export interface ConfigDiffEntry {
  field: string;
  label: string;
  before: string;
  after: string;
  scope?: 'team' | 'system' | 'channel';
  risk?: 'low' | 'medium' | 'high';
}

export interface ConfigApplyPolicyPlan {
  applyImmediately: boolean;
  requiresDiffPreview: boolean;
  requiresApproval: boolean;
  restartInFlightTasks: false;
  effectivePolicy: 'immediate_personal' | 'next_run_only';
  initialLifecycleState: ConfigLifecycleState;
}

export interface SharedConfigDiffModalProps {
  open: boolean;
  title?: string;
  scopeLabel?: string;
  diffs: ConfigDiffEntry[];
  affectedScope: string[];
  inFlightTaskCount?: number;
  lifecycleState: ConfigLifecycleState;
  requiresApproval?: boolean;
  errorMessage?: string;
  busy?: boolean;
  onConfirm: () => void | Promise<void>;
  onCancel: () => void;
}

export const CONFIG_LIFECYCLE_META: Record<
  ConfigLifecycleState,
  { label: string; tone: Tone; description: string }
> = {
  saved: {
    label: '已保存',
    tone: 'neutral',
    description: '配置变更已落盘保存，等待发布或下一次任务读取。',
  },
  pending: {
    label: '待生效',
    tone: 'warning',
    description: '配置已提交，将对后续新任务生效，不会中断当前在途任务。',
  },
  active: {
    label: '已生效',
    tone: 'success',
    description: '新配置已正式生效并应用于共享作用域。',
  },
  failed: {
    label: '生效失败',
    tone: 'danger',
    description: '配置校验或应用失败，线上仍维持上一有效版本。',
  },
};

export function planConfigApplyPolicy(options: {
  scope: 'personal' | 'team' | 'system' | 'channel';
  inFlightTaskCount?: number;
  highRisk?: boolean;
}): ConfigApplyPolicyPlan {
  if (options.scope === 'personal') {
    return {
      applyImmediately: true,
      requiresDiffPreview: false,
      requiresApproval: false,
      restartInFlightTasks: false,
      effectivePolicy: 'immediate_personal',
      initialLifecycleState: 'active',
    };
  }
  const hasInFlight = (options.inFlightTaskCount || 0) > 0;
  return {
    applyImmediately: false,
    requiresDiffPreview: true,
    requiresApproval: Boolean(options.highRisk),
    restartInFlightTasks: false,
    effectivePolicy: 'next_run_only',
    initialLifecycleState: options.highRisk ? 'saved' : hasInFlight ? 'pending' : 'active',
  };
}

export function computeConfigDiffs(
  beforeObj: Record<string, unknown>,
  afterObj: Record<string, unknown>,
  fieldLabels: Record<string, string> = {},
  options: { scope?: 'team' | 'system' | 'channel'; highRiskFields?: Iterable<string> } = {},
): ConfigDiffEntry[] {
  const keys = Array.from(new Set([...Object.keys(beforeObj || {}), ...Object.keys(afterObj || {})]));
  const highRiskSet = new Set(options.highRiskFields || []);
  const diffs: ConfigDiffEntry[] = [];
  for (const key of keys) {
    const prev = beforeObj?.[key];
    const next = afterObj?.[key];
    const prevStr = prev === undefined || prev === null || prev === '' ? '--' : String(prev);
    const nextStr = next === undefined || next === null || next === '' ? '--' : String(next);
    if (prevStr === nextStr) continue;
    diffs.push({
      field: key,
      label: fieldLabels[key] || key,
      before: prevStr,
      after: nextStr,
      scope: options.scope || 'system',
      risk: highRiskSet.has(key) ? 'high' : 'low',
    });
  }
  return diffs;
}

export function SharedConfigDiffModal({
  open,
  title = '预览共享配置变更',
  scopeLabel = '团队与系统共享配置',
  diffs,
  affectedScope,
  inFlightTaskCount = 0,
  lifecycleState,
  requiresApproval = false,
  errorMessage = '',
  busy = false,
  onConfirm,
  onCancel,
}: SharedConfigDiffModalProps) {
  const lifecycle = CONFIG_LIFECYCLE_META[lifecycleState] || CONFIG_LIFECYCLE_META.saved;
  const hasHighRisk = requiresApproval || diffs.some((d) => d.risk === 'high');

  return (
    <GlassModal
      open={open}
      onClose={() => {
        if (!busy) onCancel();
      }}
      size="md"
      className="rwb-shared-diff-modal"
      title={(
        <span className="rwb-shared-diff-title-row">
          <span>{title}</span>
          <Badge tone={lifecycle.tone} data-config-lifecycle={lifecycleState}>
            {lifecycle.label}
          </Badge>
        </span>
      )}
      footer={(
        <div className="rwb-action-row" data-shared-diff-footer="">
          <Button size="sm" variant="ghost" disabled={busy} onClick={onCancel}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            pending={busy}
            disabled={diffs.length === 0}
            data-shared-diff-confirm=""
            onClick={() => void onConfirm()}
          >
            {hasHighRisk ? '送审' : '提交'}
          </Button>
        </div>
      )}
    >
      <div className="rwb-shared-diff-body" data-shared-config-diff="">
        <div className="rwb-shared-diff-meta">
          <Badge tone="neutral">{scopeLabel}</Badge>
          <span className="rwb-muted-sm">{lifecycle.description}</span>
        </div>

        {errorMessage ? (
          <StatusBanner tone="danger" title="配置生效失败">
            {errorMessage}
          </StatusBanner>
        ) : null}

        <StatusBanner tone="info" title="运行中任务保护">
          {inFlightTaskCount > 0
            ? `当前有 ${inFlightTaskCount} 项正在运行的任务；系统不会强制重启在途任务，新配置仅对后续新触发的任务生效。`
            : '正在运行的任务不会被强制重启，新配置仅对后续新触发的任务生效。'}
        </StatusBanner>

        {hasHighRisk ? (
          <StatusBanner tone="warning" title="高风险变更提示">
            本次包含高风险共享配置项，提交后将按既有权限规则进入审批流，审批通过前状态保持为「已保存 / 待生效」。
          </StatusBanner>
        ) : null}

        <section className="rwb-shared-diff-section" aria-label="变更前后差异">
          <h3 className="rwb-shared-diff-heading">变更差异（{diffs.length}）</h3>
          {diffs.length === 0 ? (
            <p className="rwb-muted-sm">当前无待提交的字段差异。</p>
          ) : (
            <div className="rwb-shared-diff-table-wrap">
              <table className="rwb-shared-diff-table">
                <thead>
                  <tr>
                    <th>配置项</th>
                    <th>修改前</th>
                    <th>修改后</th>
                  </tr>
                </thead>
                <tbody>
                  {diffs.map((entry) => (
                    <tr key={entry.field} data-diff-field={entry.field}>
                      <td>
                        <span className="rwb-shared-diff-field-label">{entry.label}</span>
                        {entry.risk === 'high' ? (
                          <Badge tone="warning">高风险</Badge>
                        ) : null}
                      </td>
                      <td className="rwb-shared-diff-before">{entry.before}</td>
                      <td className="rwb-shared-diff-after">{entry.after}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="rwb-shared-diff-section" aria-label="影响范围">
          <h3 className="rwb-shared-diff-heading">影响范围</h3>
          {affectedScope.length > 0 ? (
            <ul className="rwb-shared-diff-scope-list">
              {affectedScope.map((item) => (
                <li key={item}>
                  <ShellIcon name="layers" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="rwb-muted-sm">影响范围待评估（暂未绑定下游模板或任务）。</p>
          )}
        </section>
      </div>
    </GlassModal>
  );
}
