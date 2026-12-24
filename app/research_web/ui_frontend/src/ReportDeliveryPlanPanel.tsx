import { useCallback, useEffect, useRef, useState } from 'react';
import { Badge, Button, Select, StatusBanner, notifyToast } from './components';
import {
  reportRequest,
  type DeliveryChannelType,
  type DeliveryContentProfileType,
  type DeliveryPlanRecord,
  type RunDeliveriesResponse,
  type WorkflowDeliveryPlansResponse,
} from './report-editor-api';

function apiBase(): string {
  const path = window.location.pathname || '';
  const idx = path.indexOf('/reports');
  return (idx > 0 ? path.slice(0, idx) : '') + '/api/research';
}

export function WorkflowDeliveryPlansSection({ workflowId }: { workflowId: string }) {
  return <WorkflowDeliveryPlans key={workflowId} workflowId={workflowId} />;
}

function WorkflowDeliveryPlans({ workflowId }: { workflowId: string }) {
  const generation = useRef(0);
  const [data, setData] = useState<WorkflowDeliveryPlansResponse | null>(null);
  const [together, setTogether] = useState(false);
  const [planName, setPlanName] = useState('周五周报标准多目标交付方案');
  const [targetLabel, setTargetLabel] = useState('客户定稿版 PDF 邮件');
  const [recipient, setRecipient] = useState('机构客户组');
  const [channel, setChannel] = useState<DeliveryChannelType>('email');
  const [profile, setProfile] = useState<DeliveryContentProfileType>('customer_final_pdf');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    const request = ++generation.current;
    setData(null);
    if (!workflowId) return;
    setError('');
    try {
      const resp = await reportRequest<WorkflowDeliveryPlansResponse>(
        `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/delivery-plans`,
      );
      if (request === generation.current) setData(resp);
    } catch (err) {
      if (request !== generation.current) return;
      setError(err instanceof Error ? err.message : '加载交付方案失败');
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
    return () => { generation.current += 1; };
  }, [load]);

  async function createStandardPreset() {
    setBusy(true);
    setError('');
    try {
      await reportRequest(
        `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/delivery-plans`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: planName.trim() || '标准多目标交付方案',
            description: '个人留存完整版与底稿、管理层飞书一页摘要、客户邮件定稿 PDF',
            schedule_hint: '定稿后按目标分发',
            targets: [
              {
                group_id: together ? 'all' : '',
                id: 'tgt_personal_full',
                label: '个人完整报告 + 底稿归档',
                recipient: '本人报告库',
                channel: 'personal_library',
                content_profile: 'full_with_workbook',
                formats: ['docx', 'xlsx'],
              },
              {
                group_id: together ? 'all' : '',
                id: 'tgt_exec_summary',
                label: '管理层飞书一页摘要',
                recipient: '管理层群',
                channel: 'feishu',
                content_profile: 'executive_summary',
                formats: ['md', 'html'],
              },
              {
                group_id: together ? 'all' : '',
                id: 'tgt_client_pdf',
                label: targetLabel.trim() || '客户定稿版 PDF',
                recipient: recipient.trim() || '客户组',
                channel,
                content_profile: profile,
                formats: data?.content_profiles.find((p) => p.id === profile)?.default_formats ?? [],
                require_finalized: true,
              },
            ],
          }),
        },
      );
      notifyToast('可复用多目标交付方案已保存', { tone: 'success' });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存交付方案失败');
    } finally {
      setBusy(false);
    }
  }

  async function removePlan(planId: string) {
    setBusy(true);
    setError('');
    try {
      await reportRequest(
        `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/delivery-plans/${encodeURIComponent(planId)}`,
        { method: 'DELETE' },
      );
      notifyToast('已删除交付方案', { tone: 'info' });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除交付方案失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rwb-rep-subblock rwb-stack-sm" data-report-delivery-plans="">
      <header className="rwb-rep-pane-head">
        <h3>可复用多目标交付方案</h3>
        <Button size="sm" variant="primary" pending={busy} onClick={() => void createStandardPreset()}>
          保存三目标方案
        </Button>
      </header>
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      <div className="rwb-stack-xs">
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="交付方案名称"
            placeholder="方案名称"
            value={planName}
            onChange={(e) => setPlanName(e.target.value)}
          />
          <input
            className="rwb-input"
            aria-label="客户目标名称"
            placeholder="第三目标名称"
            value={targetLabel}
            onChange={(e) => setTargetLabel(e.target.value)}
          />
        </div>
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="接收人"
            placeholder="接收人/群组"
            value={recipient}
            onChange={(e) => setRecipient(e.target.value)}
          />
          <Select
            aria-label="交付渠道"
            value={channel}
            onChange={(e) => setChannel(e.target.value as DeliveryChannelType)}
          >
            {(data?.channels || []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </Select>
          <Select
            aria-label="交付内容子集"
            value={profile}
            onChange={(e) => setProfile(e.target.value as DeliveryContentProfileType)}
          >
            {(data?.content_profiles || []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </Select>
        </div>
      </div>
      <label className="rwb-action-row">
        <input type="checkbox" checked={together} onChange={(e) => setTogether(e.target.checked)} />
        全部目标核验通过后再一起登记
      </label>
      {(data?.plans || []).length ? (
        <div className="rwb-stack-xs">
          {data!.plans.map((p: DeliveryPlanRecord) => (
            <div key={p.id} className="rwb-list-row rwb-report-hairline-row">
              <div className="rwb-stack-xs">
                <strong>
                  {p.name} <Badge tone="neutral">{p.targets.length} 个目标</Badge>
                </strong>
                <span className="rwb-muted-sm">
                  {p.targets.map((t) => `${t.label}（${t.channel}）`).join(' · ')}
                </span>
              </div>
              <Button size="sm" disabled={busy} onClick={() => void removePlan(p.id)}>
                删除
              </Button>
            </div>
          ))}
        </div>
      ) : (
        <p className="rwb-muted-sm">
          尚未保存交付方案。可一键建立「个人完整+底稿 / 管理层摘要 / 客户定稿 PDF」三目标模板供历期复用。
        </p>
      )}
    </div>
  );
}

const targetStatus = {
  registered: '已登记', failed: '登记失败', blocked_acl: '权限不足',
  blocked_not_finalized: '待定稿', missing: '待补件', changed: '版本变化',
  expired: '已过期', reapproval: '待复审', paused: '整组暂停',
  delivered: '已送达', accepted: '渠道已受理', unknown: '待核实',
};

export function RunDeliveryExecutionSection({
  runId,
  workflowId,
}: {
  runId: string;
  workflowId: string;
}) {
  const [plans, setPlans] = useState<DeliveryPlanRecord[]>([]);
  const [selectedPlanId, setSelectedPlanId] = useState('');
  const [data, setData] = useState<RunDeliveriesResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const generation = useRef(0);
  const load = useCallback(async () => {
    const current = ++generation.current;
    setData(null);
    setError('');
    if (!runId || !workflowId) return;
    try {
      const [plansResp, delivResp] = await Promise.all([
        reportRequest<WorkflowDeliveryPlansResponse>(
          `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/delivery-plans`,
        ),
        reportRequest<RunDeliveriesResponse>(
          `${apiBase()}/report-runs/${encodeURIComponent(runId)}/deliveries`,
        ),
      ]);
      if (generation.current !== current || delivResp.run_id !== runId || delivResp.workflow_id !== workflowId) return;
      setPlans(plansResp.plans);
      setSelectedPlanId((id) => plansResp.plans.some((p) => p.id === id) ? id : plansResp.plans[0]?.id ?? '');
      setData(delivResp);
    } catch (err) {
      if (generation.current !== current) return;
      setPlans([]);
      setError(err instanceof Error ? err.message : '加载交付执行记录失败');
    }
  }, [runId, workflowId]);

  useEffect(() => {
    setPlans([]);
    void load();
    const refresh = () => {
      if (document.hidden) {
        generation.current++;
        setData(null);
        setPlans([]);
      } else void load();
    };
    document.addEventListener('visibilitychange', refresh);
    return () => {
      generation.current++;
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [load]);

  async function executeDelivery() {
    const current = generation.current;
    setBusy(true);
    setError('');
    try {
      const payload = selectedPlanId
        ? { plan_id: selectedPlanId }
        : {
            targets: [
              {
                id: 'tgt_default_archive',
                label: '个人报告库归档',
                recipient: '当前账号',
                channel: 'personal_library',
                content_profile: 'report_only',
              },
            ],
          };
      await reportRequest(`${apiBase()}/report-runs/${encodeURIComponent(runId)}/deliveries/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (current !== generation.current) return;
      notifyToast('已完成目标核验，请查看各项结果', { tone: 'info' });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '执行交付失败');
    } finally {
      setBusy(false);
    }
  }

  async function retryFailed(deliveryId: string) {
    const current = generation.current;
    setBusy(true);
    setError('');
    try {
      await reportRequest(
        `${apiBase()}/report-runs/${encodeURIComponent(runId)}/deliveries/${encodeURIComponent(deliveryId)}/retry-failed`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ note: '用户触发重新核验可恢复目标' }),
        },
      );
      if (current !== generation.current) return;
      notifyToast('已重新核验可恢复目标', { tone: 'info' });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '局部重试失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rwb-rep-subblock rwb-stack-sm" data-report-delivery-execution="">
      <header className="rwb-rep-pane-head">
        <h3>多目标交付追踪与局部重试</h3>
        <div className="rwb-action-row">
          {plans.length ? (
            <Select
              aria-label="选择交付方案"
              value={selectedPlanId}
              onChange={(e) => setSelectedPlanId(e.target.value)}
            >
              {plans.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          ) : null}
          <Button size="sm" variant="primary" pending={busy} disabled={data?.run_id !== runId} onClick={() => void executeDelivery()}>
            核验并登记
          </Button>
        </div>
      </header>
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      {data?.run_id === runId && data.latest_finalized_run_id && (
        <a href={`#/reports/${encodeURIComponent(workflowId)}?tab=history&run=${encodeURIComponent(data.latest_finalized_run_id)}`}>
          查看本期最新已批准版{data.latest_finalized_run_id === runId ? '（当前版本）' : ''}
        </a>
      )}
      {data?.run_id === runId && data.executions.length ? (
        <div className="rwb-stack-sm">
          {data.executions.map((ex) => {
            const hasIncomplete = ex.results.some((r) => r.attempts && ['failed', 'paused', 'missing', 'blocked_not_finalized'].includes(r.status));
            return (
              <div key={ex.id} className="rwb-stack-xs rwb-report-hairline-row">
                <div className="rwb-action-row">
                  <strong>
                    {ex.plan_name}{' '}
                    <Badge
                      tone={
                        ex.status === 'complete'
                          ? 'success'
                          : ex.status === 'partial' || ex.status === 'registered'
                            ? 'warning'
                            : 'danger'
                      }
                    >
                      {ex.counts.registered}/{ex.counts.total} 已登记 · {ex.counts.delivered} 已送达
                    </Badge>
                  </strong>
                  {hasIncomplete ? (
                    <Button size="sm" disabled={busy} onClick={() => void retryFailed(ex.id)}>
                      重新核验可恢复目标
                    </Button>
                  ) : null}
                </div>
                {ex.results.map((r) => (
                  <div key={r.target_id} className="rwb-list-row">
                    <span className="rwb-muted-sm">
                      {r.label}（{r.recipient}）· {r.message} · 尝试 {r.attempt_count} 次
                    </span>
                    {r.manifest && (
                      <details>
                        <summary>{r.manifest.finalized ? '定稿' : '草稿'} · 版本与核验记录</summary>
                        {r.manifest.files.map((file) => (
                          <div key={file.name}>{file.name} · <wbr /><code>{file.sha256.slice(0, 16)}…</code></div>
                        ))}
                        {r.attempts?.map((attempt, i) => <div key={attempt.id}>第 {i + 1} 次 · {attempt.message}</div>)}
                      </details>
                    )}
                    <Badge
                      tone={
                        r.status === 'delivered'
                          ? 'success'
                          : r.status === 'failed'
                            ? 'danger'
                            : 'warning'
                      }
                    >
                      {targetStatus[r.status]}
                    </Badge>
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      ) : (
        <p className="rwb-muted-sm">
          执行交付时将逐目标校验权限与定稿版本 SHA-256；若部分渠道失败，可一键重新核验可恢复目标。
        </p>
      )}
    </section>
  );
}
