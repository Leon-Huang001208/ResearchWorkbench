import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, Select, StatusBanner } from './components';
import {
  reportRequest,
  type CostBasisType,
  type ModelPolicyPresetType,
  type ProductionControlPolicy,
  type RecoveryModeType,
  type RunBudgetControlResponse,
  type TriggerConditionKind,
  type WorkflowProductionControlResponse,
} from './report-editor-api';

const COST_BASIS_LABEL: Record<CostBasisType, string> = {
  actual: '实际回传',
  estimated: '估算',
  unknown: '未知',
};

const COST_BASIS_TONE: Record<CostBasisType, 'success' | 'info' | 'warning'> = {
  actual: 'success',
  estimated: 'info',
  unknown: 'warning',
};

function readApiBase(): string {
  const raw = (globalThis as { __RWB_API_BASE__?: string }).__RWB_API_BASE__;
  return typeof raw === 'string' && raw.trim() ? raw.replace(/\/+$/, '') : '';
}

export function WorkflowProductionControlSection({ workflowId }: { workflowId: string }) {
  const [data, setData] = useState<WorkflowProductionControlResponse | null>(null);
  const [policy, setPolicy] = useState<ProductionControlPolicy | null>(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

  const [newCondKind, setNewCondKind] = useState<TriggerConditionKind>('file_arrived');
  const [newCondLabel, setNewCondLabel] = useState('');
  const [newCondTarget, setNewCondTarget] = useState('');

  const [newFbExec, setNewFbExec] = useState('');
  const [newFbModel, setNewFbModel] = useState('');

  const load = useCallback(async () => {
    try {
      const resp = await reportRequest<WorkflowProductionControlResponse>(
        `${readApiBase()}/api/research/report-workflows/${encodeURIComponent(workflowId)}/production-control`,
      );
      setData(resp);
      setPolicy(resp.policy);
    } catch (err) {
      setNotice({ tone: 'danger', text: (err as Error).message || '加载调度与预算策略失败' });
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async () => {
    if (!policy) return;
    setSaving(true);
    setNotice(null);
    try {
      const updated = await reportRequest<WorkflowProductionControlResponse>(
        `${readApiBase()}/api/research/report-workflows/${encodeURIComponent(workflowId)}/production-control`,
        {
          method: 'PUT',
          body: JSON.stringify({
            combine_mode: policy.combine_mode,
            trigger_conditions: policy.trigger_conditions,
            recovery_policy: policy.recovery_policy,
            model_policy: policy.model_policy,
            budget_policy: policy.budget_policy,
          }),
        },
      );
      setData(updated);
      setPolicy(updated.policy);
      setNotice({ tone: 'success', text: '条件触发、断点恢复与预算策略已保存。' });
    } catch (err) {
      setNotice({ tone: 'danger', text: (err as Error).message || '保存失败' });
    } finally {
      setSaving(false);
    }
  };

  if (!policy || !data) return null;

  return (
    <div className="rwb-rep-subblock rwb-stack-md">
      <header className="rwb-rep-pane-head">
        <div>
          <h3>条件触发去重、断点恢复与预算策略</h3>
          <p className="rwb-muted-sm">
            支持组合条件启动（同周期重复就绪通知自动去重只更新一次）、中断自动诊断切换备选执行者，以及费用/时间上限硬熔断。
          </p>
        </div>
        <Button size="sm" variant="primary" pending={saving} onClick={() => void handleSave()}>
          保存策略
        </Button>
      </header>

      {notice ? (
        <StatusBanner tone={notice.tone} title={notice.tone === 'success' ? '已保存' : '策略提示'}>
          {notice.text}
        </StatusBanner>
      ) : null}

      <div className="rwb-grid-2">
        <label className="rwb-field">
          <span>组合条件触发方式</span>
          <Select
            aria-label="组合条件方式"
            value={policy.combine_mode}
            onChange={(e) =>
              setPolicy({ ...policy, combine_mode: e.target.value as 'all' | 'any' })
            }
          >
            <option value="all">全部必选条件就绪后更新（固定报告推荐）</option>
            <option value="any">任一条件满足即触发</option>
          </Select>
        </label>

        <label className="rwb-field">
          <span>中断自动诊断与恢复模式</span>
          <Select
            aria-label="中断恢复模式"
            value={policy.recovery_policy.mode}
            onChange={(e) =>
              setPolicy({
                ...policy,
                recovery_policy: {
                  ...policy.recovery_policy,
                  mode: e.target.value as RecoveryModeType,
                },
              })
            }
          >
            {data.recovery_modes.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </Select>
        </label>
      </div>

      <div className="rwb-grid-2">
        <label className="rwb-field">
          <span>模型策略预设</span>
          <Select
            aria-label="模型策略预设"
            value={policy.model_policy.preset}
            onChange={(e) =>
              setPolicy({
                ...policy,
                model_policy: {
                  ...policy.model_policy,
                  preset: e.target.value as ModelPolicyPresetType,
                },
              })
            }
          >
            {data.model_presets.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </Select>
        </label>

        <label className="rwb-field">
          <span>报告费用上限（USD）与时间上限（秒）</span>
          <div className="rwb-action-row">
            <input
              className="rwb-input"
              type="number"
              step="0.1"
              min="0"
              aria-label="费用上限 USD"
              placeholder="不限费用"
              value={policy.budget_policy.max_cost_usd ?? ''}
              onChange={(e) =>
                setPolicy({
                  ...policy,
                  budget_policy: {
                    ...policy.budget_policy,
                    max_cost_usd: e.target.value ? Number(e.target.value) : null,
                  },
                })
              }
            />
            <input
              className="rwb-input"
              type="number"
              min="10"
              aria-label="时间上限秒"
              placeholder="不限时（秒）"
              value={policy.budget_policy.max_duration_seconds ?? ''}
              onChange={(e) =>
                setPolicy({
                  ...policy,
                  budget_policy: {
                    ...policy.budget_policy,
                    max_duration_seconds: e.target.value ? Number(e.target.value) : null,
                  },
                })
              }
            />
          </div>
        </label>
      </div>

      <div className="rwb-stack-xs">
        <strong className="rwb-muted-sm">触发条件清单</strong>
        <div className="rwb-action-row">
          <Select
            aria-label="新增条件类型"
            value={newCondKind}
            onChange={(e) => setNewCondKind(e.target.value as TriggerConditionKind)}
          >
            {data.condition_kinds.map((k) => (
              <option key={k.id} value={k.id}>
                {k.label}
              </option>
            ))}
          </Select>
          <input
            className="rwb-input"
            aria-label="条件名称"
            placeholder="例如 周报数据底稿到齐"
            value={newCondLabel}
            onChange={(e) => setNewCondLabel(e.target.value)}
          />
          <input
            className="rwb-input"
            aria-label="条件目标对象"
            placeholder="可选文件或任务 ID"
            value={newCondTarget}
            onChange={(e) => setNewCondTarget(e.target.value)}
          />
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              if (!newCondLabel.trim()) return;
              setPolicy({
                ...policy,
                trigger_conditions: [
                  ...policy.trigger_conditions,
                  {
                    id: `cond_${Date.now().toString(36)}`,
                    kind: newCondKind,
                    label: newCondLabel.trim(),
                    required: true,
                    target_ref: newCondTarget.trim(),
                    dedup_window_seconds: 1800,
                  },
                ],
              });
              setNewCondLabel('');
              setNewCondTarget('');
            }}
          >
            添加条件
          </Button>
        </div>
        {policy.trigger_conditions.map((c, idx) => (
          <div key={c.id} className="rwb-list-row rwb-report-hairline-row">
            <span>
              <Badge tone={c.required ? 'info' : 'neutral'}>{c.kind}</Badge> {c.label}
              {c.target_ref ? ` · ${c.target_ref}` : ''}
            </span>
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                setPolicy({
                  ...policy,
                  trigger_conditions: policy.trigger_conditions.filter((_, i) => i !== idx),
                })
              }
            >
              移除
            </Button>
          </div>
        ))}
      </div>

      <div className="rwb-stack-xs">
        <strong className="rwb-muted-sm">备选接力执行者（断点切换顺序）</strong>
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="备选执行者"
            placeholder="例如 claude-code-backup"
            value={newFbExec}
            onChange={(e) => setNewFbExec(e.target.value)}
          />
          <input
            className="rwb-input"
            aria-label="备选模型"
            placeholder="例如 claude-sonnet"
            value={newFbModel}
            onChange={(e) => setNewFbModel(e.target.value)}
          />
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              if (!newFbExec.trim()) return;
              setPolicy({
                ...policy,
                recovery_policy: {
                  ...policy.recovery_policy,
                  fallback_executors: [
                    ...policy.recovery_policy.fallback_executors,
                    {
                      executor: newFbExec.trim(),
                      model: newFbModel.trim(),
                      tools_override: [],
                      note: '',
                    },
                  ],
                },
              });
              setNewFbExec('');
              setNewFbModel('');
            }}
          >
            添加备选
          </Button>
        </div>
        {policy.recovery_policy.fallback_executors.map((fb, idx) => (
          <div key={`${fb.executor}-${idx}`} className="rwb-list-row rwb-report-hairline-row">
            <span>
              {idx + 1}. {fb.executor}
              {fb.model ? ` · ${fb.model}` : ''}
            </span>
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                setPolicy({
                  ...policy,
                  recovery_policy: {
                    ...policy.recovery_policy,
                    fallback_executors: policy.recovery_policy.fallback_executors.filter(
                      (_, i) => i !== idx,
                    ),
                  },
                })
              }
            >
              移除
            </Button>
          </div>
        ))}
      </div>
    </div>
  );
}

export function RunProductionControlSection({ runId }: { runId: string }) {
  const [data, setData] = useState<RunBudgetControlResponse | null>(null);

  const load = useCallback(async () => {
    try {
      const resp = await reportRequest<RunBudgetControlResponse>(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/budget`,
      );
      setData(resp);
    } catch {
      // Legacy run without control data
    }
  }, [runId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!data) return null;
  const { budget } = data;
  const hasAny =
    data.signals.length > 0 ||
    data.recovery_events.length > 0 ||
    data.usage_entries.length > 0 ||
    budget.max_cost_usd !== null ||
    budget.max_duration_seconds !== null;

  return (
    <section className="rwb-stack-sm">
      <div className="rwb-list-row">
        <h3>调度去重、断点恢复与预算账本</h3>
        <div className="rwb-action-row">
          <Badge tone={budget.paid_calls_paused ? 'danger' : 'neutral'}>
            累计 ${budget.total_cost_usd.toFixed(4)}
            {budget.max_cost_usd !== null ? ` / $${budget.max_cost_usd}` : ''}
          </Badge>
          <Badge tone="neutral">
            耗时 {budget.total_duration_seconds.toFixed(1)}s
            {budget.max_duration_seconds !== null ? ` / ${budget.max_duration_seconds}s` : ''}
          </Badge>
          {data.dedup_count > 0 ? (
            <Badge tone="info">已去重 {data.dedup_count} 次</Badge>
          ) : null}
        </div>
      </div>

      {budget.paid_calls_paused ? (
        <StatusBanner tone="danger" title="已触达预算上限，暂停新增付费调用">
          {budget.budget_pause_reason || '已保留当前草稿与已完成步骤，需人工调整预算后继续。'}
        </StatusBanner>
      ) : null}

      {data.deferred_steps.length > 0 ? (
        <StatusBanner tone="warning" title="等待条件就绪">
          {data.deferred_steps.join('；')}（已准备模板与上期观点，依赖底稿的步骤暂挂起）
        </StatusBanner>
      ) : null}

      {!hasAny ? (
        <small className="rwb-muted-sm">
          暂无条件信号、中断接力或费用账本记录；可在「规范与日程」配置触发条件、备选执行者与预算上限。
        </small>
      ) : null}

      {data.recovery_events.length > 0 ? (
        <div className="rwb-stack-xs">
          <strong className="rwb-muted-sm">断点诊断与接力记录</strong>
          {data.recovery_events.map((ev) => (
            <div key={ev.id} className="rwb-report-hairline-row rwb-stack-xs">
              <div className="rwb-list-row">
                <span>
                  步骤 `{ev.step_id}` · 错误 `{ev.error_code}`
                </span>
                <Badge tone={ev.action === 'switched_and_resumed' ? 'success' : 'warning'}>
                  {ev.action}
                </Badge>
              </div>
              <small className="rwb-muted-sm">{ev.diagnosis}</small>
            </div>
          ))}
        </div>
      ) : null}

      {data.usage_entries.length > 0 ? (
        <div className="rwb-stack-xs">
          <strong className="rwb-muted-sm">
            用量明细（实际 ${budget.actual_cost_usd.toFixed(4)} · 估算 $
            {budget.estimated_cost_usd.toFixed(4)}
            {budget.unknown_cost_entries ? ` · 未知 ${budget.unknown_cost_entries} 笔` : ''}
            {budget.retry_cost_usd > 0 ? ` · 含重试 $${budget.retry_cost_usd.toFixed(4)}` : ''}）
          </strong>
          {data.usage_entries.map((entry) => (
            <div key={entry.id} className="rwb-list-row rwb-report-hairline-row">
              <span>
                {entry.executor} · {entry.model}
                {entry.tool ? ` / ${entry.tool}` : ''}
                {entry.is_retry ? '（重试）' : ''}
              </span>
              <span className="rwb-mono-num">
                <Badge tone={COST_BASIS_TONE[entry.cost_basis]}>
                  {COST_BASIS_LABEL[entry.cost_basis]}
                </Badge>{' '}
                {entry.cost_usd !== null ? `$${entry.cost_usd.toFixed(4)}` : '--'} ·{' '}
                {entry.duration_seconds.toFixed(1)}s
              </span>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
