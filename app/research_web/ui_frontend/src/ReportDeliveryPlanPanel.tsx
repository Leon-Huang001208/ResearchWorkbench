import { useCallback, useEffect, useRef, useState } from 'react';
import { Badge, Button, GlassModal, Select, StatusBanner, notifyToast } from './components';
import {
  fetchDeliveryChannels,
  previewDeliveryExecution,
  reportRequest,
  syncRunViewpointsToLogic,
  type ConfiguredDeliveryChannel,
  type DeliveryChannelType,
  type DeliveryContentProfileType,
  type DeliveryPlanRecord,
  type DeliveryPreviewResponse,
  type RunDeliveriesResponse,
  type SyncViewpointsToLogicResponse,
  type WorkflowDeliveryPlansResponse,
} from './report-editor-api';
import './styles/report-r4-flow.css';

function apiBase(): string {
  const path = window.location.pathname || '';
  const idx = path.indexOf('/reports');
  return (idx > 0 ? path.slice(0, idx) : '') + '/api/research';
}

const PREVIEW_STATUS_META: Record<
  string,
  { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }
> = {
  ready: { label: '就绪', tone: 'success' },
  blocked_acl: { label: '权限拦截', tone: 'danger' },
  blocked_unfinalized: { label: '未定稿', tone: 'warning' },
  channel_unconfigured: { label: '渠道未配置', tone: 'warning' },
};

const OUTBOUND_CHANNELS = new Set<string>(['feishu', 'wecom', 'dingtalk', 'webhook', 'email']);

export function WorkflowDeliveryPlansSection({ workflowId }: { workflowId: string }) {
  return <WorkflowDeliveryPlans key={workflowId} workflowId={workflowId} />;
}

function WorkflowDeliveryPlans({ workflowId }: { workflowId: string }) {
  const generation = useRef(0);
  const [data, setData] = useState<WorkflowDeliveryPlansResponse | null>(null);
  const [configuredChannels, setConfiguredChannels] = useState<ConfiguredDeliveryChannel[]>([]);
  const [together, setTogether] = useState(false);
  const [planName, setPlanName] = useState('周五周报标准多目标交付方案');
  const [targetLabel, setTargetLabel] = useState('客户定稿版 PDF 邮件');
  const [recipient, setRecipient] = useState('机构客户组');
  const [channel, setChannel] = useState<DeliveryChannelType>('email');
  const [selectedChannelId, setSelectedChannelId] = useState('');
  const [profile, setProfile] = useState<DeliveryContentProfileType>('customer_final_pdf');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    const request = ++generation.current;
    setData(null);
    if (!workflowId) return;
    setError('');
    try {
      const [resp, chResp] = await Promise.all([
        reportRequest<WorkflowDeliveryPlansResponse>(
          `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/delivery-plans`,
        ),
        fetchDeliveryChannels(apiBase()).catch(() => ({ items: [], total: 0 })),
      ]);
      if (request !== generation.current) return;
      setData(resp);
      setConfiguredChannels(chResp.items || []);
    } catch (err) {
      if (request !== generation.current) return;
      setError(err instanceof Error ? err.message : '加载交付方案失败');
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
    return () => { generation.current += 1; };
  }, [load]);

  const matchingChannels = configuredChannels.filter(
    (c) => c.delivery_channel === channel && c.enabled,
  );

  async function createStandardPreset() {
    setBusy(true);
    setError('');
    try {
      const feishuCh = configuredChannels.find(
        (c) => c.delivery_channel === 'feishu' && c.enabled && c.configured,
      );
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
                channel_id: feishuCh?.id || undefined,
                content_profile: 'executive_summary',
                formats: ['md', 'html'],
              },
              {
                group_id: together ? 'all' : '',
                id: 'tgt_client_pdf',
                label: targetLabel.trim() || '客户定稿版 PDF',
                recipient: recipient.trim() || '客户组',
                channel,
                channel_id: selectedChannelId || undefined,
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
            onChange={(e) => {
              setChannel(e.target.value as DeliveryChannelType);
              setSelectedChannelId('');
            }}
          >
            {(data?.channels || []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </Select>
          {OUTBOUND_CHANNELS.has(channel) && matchingChannels.length > 0 ? (
            <Select
              aria-label="已配置推送渠道"
              value={selectedChannelId}
              onChange={(e) => setSelectedChannelId(e.target.value)}
            >
              <option value="">自动匹配渠道</option>
              {matchingChannels.map((ch) => (
                <option key={ch.id} value={ch.id}>
                  {ch.name}
                  {ch.configured ? '' : '（未完善）'}
                </option>
              ))}
            </Select>
          ) : null}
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
  const [configuredChannels, setConfiguredChannels] = useState<ConfiguredDeliveryChannel[]>([]);
  const [selectedPlanId, setSelectedPlanId] = useState('');
  // Spec 1.5: Outbound channels MUST default unchecked until user explicitly opts in.
  const [selectedOutboundIds, setSelectedOutboundIds] = useState<string[]>([]);
  const [data, setData] = useState<RunDeliveriesResponse | null>(null);
  const [preview, setPreview] = useState<DeliveryPreviewResponse | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [syncingLogic, setSyncingLogic] = useState(false);
  const [logicSyncResult, setLogicSyncResult] = useState<SyncViewpointsToLogicResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const generation = useRef(0);
  const load = useCallback(async () => {
    const current = ++generation.current;
    setData(null);
    setError('');
    if (!runId || !workflowId) return;
    try {
      const [plansResp, delivResp, chResp] = await Promise.all([
        reportRequest<WorkflowDeliveryPlansResponse>(
          `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/delivery-plans`,
        ),
        reportRequest<RunDeliveriesResponse>(
          `${apiBase()}/report-runs/${encodeURIComponent(runId)}/deliveries`,
        ),
        fetchDeliveryChannels(apiBase()).catch(() => ({ items: [], total: 0 })),
      ]);
      if (generation.current !== current || delivResp.run_id !== runId || delivResp.workflow_id !== workflowId) return;
      setPlans(plansResp.plans);
      setConfiguredChannels(chResp.items || []);
      setSelectedPlanId((id) =>
        plansResp.plans.some((p) => p.id === id) ? id : plansResp.plans[0]?.id ?? '',
      );
      setData(delivResp);
    } catch (err) {
      if (generation.current !== current) return;
      setPlans([]);
      setError(err instanceof Error ? err.message : '加载交付执行记录失败');
    }
  }, [runId, workflowId]);

  useEffect(() => {
    setPlans([]);
    setSelectedOutboundIds([]);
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

  function toggleOutboundChannel(channelId: string) {
    setSelectedOutboundIds((prev) =>
      prev.includes(channelId) ? prev.filter((id) => id !== channelId) : [...prev, channelId],
    );
  }

  function buildExecutionPayload() {
    if (selectedPlanId) return { plan_id: selectedPlanId };
    const chosenOutbound = configuredChannels.filter(
      (c) => selectedOutboundIds.includes(c.id) && c.enabled,
    );
    return {
      targets: [
        {
          id: 'tgt_default_archive',
          label: '个人报告库归档',
          recipient: '当前账号',
          channel: 'personal_library' as DeliveryChannelType,
          content_profile: 'report_only' as DeliveryContentProfileType,
        },
        ...chosenOutbound.map((ch) => ({
          id: `tgt_${ch.id}`,
          label: `${ch.name} 摘要推送`,
          recipient: ch.name,
          channel: ch.delivery_channel as DeliveryChannelType,
          channel_id: ch.id,
          content_profile: 'executive_summary' as DeliveryContentProfileType,
        })),
      ],
    };
  }

  async function handlePreviewDelivery() {
    setPreviewLoading(true);
    setError('');
    try {
      const resp = await previewDeliveryExecution(apiBase(), runId, {
        ...buildExecutionPayload(),
        dry_run: true,
      });
      setPreview(resp);
      setPreviewOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '生成交付预览失败');
    } finally {
      setPreviewLoading(false);
    }
  }

  async function executeDelivery() {
    const current = generation.current;
    setBusy(true);
    setError('');
    try {
      await reportRequest(`${apiBase()}/report-runs/${encodeURIComponent(runId)}/deliveries/execute`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          ...buildExecutionPayload(),
          dry_run: false,
          human_confirmed: true,
          auto_dispatch: false,
        }),
      });
      if (current !== generation.current) return;
      setPreviewOpen(false);
      notifyToast('已完成目标核验并执行交付，请查看各项结果', { tone: 'success' });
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
          headers: {
            'Content-Type': 'application/json',
            'X-Research-User-Action': '?1',
          },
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

  async function handleSyncLogic() {
    setSyncingLogic(true);
    setError('');
    try {
      const res = await syncRunViewpointsToLogic(apiBase(), runId);
      setLogicSyncResult(res);
      notifyToast(
        res.logic_available
          ? `已同步 ${res.synced_count} 条观点至 Logic OS`
          : res.message || 'Logic OS 暂未挂载，已记录同步清单',
        { tone: res.logic_available ? 'success' : 'info' },
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : '同步观点至 Logic OS 失败');
    } finally {
      setSyncingLogic(false);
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
          <Button
            size="sm"
            variant="primary"
            pending={previewLoading}
            disabled={busy || data?.run_id !== runId}
            data-delivery-preview-btn=""
            onClick={() => void handlePreviewDelivery()}
          >
            预览推送
          </Button>
        </div>
      </header>
      {configuredChannels.length > 0 && !selectedPlanId ? (
        <div className="rwb-r4-outbound-picker" data-delivery-outbound-picker="">
          <span className="rwb-muted-sm">
            按需勾选外部推送渠道（默认全部不勾选，须经 dry_run 预演与人工确认）：
          </span>
          {configuredChannels.map((ch) => (
            <div key={ch.id} className="rwb-r4-outbound-item">
              <label className="rwb-r4-outbound-label">
                <input
                  type="checkbox"
                  checked={selectedOutboundIds.includes(ch.id)}
                  disabled={!ch.enabled}
                  data-delivery-outbound-checkbox={ch.id}
                  onChange={() => toggleOutboundChannel(ch.id)}
                />
                <span>{ch.name}</span>
                <Badge size="sm" tone="neutral">
                  {ch.delivery_channel}
                </Badge>
              </label>
              <Badge size="sm" tone={ch.configured && ch.enabled ? 'neutral' : 'warning'}>
                {selectedOutboundIds.includes(ch.id)
                  ? '已勾选'
                  : ch.configured && ch.enabled
                    ? '未勾选'
                    : '待配置'}
              </Badge>
            </div>
          ))}
        </div>
      ) : configuredChannels.length > 0 ? (
        <p className="rwb-muted-sm">
          可用推送渠道：{configuredChannels.map((c) => c.name).join(' · ')}（推送前将先执行 dry_run 预演）
        </p>
      ) : null}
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
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={busy}
                      data-delivery-retry-failed=""
                      onClick={() => void retryFailed(ex.id)}
                    >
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
          先预览逐目标权限、定稿状态与 SHA-256 摘要，确认无误后再核验登记或真实推送；部分失败支持一键重新核验可恢复目标。
        </p>
      )}

      <div className="rwb-deliv-logic-row">
        <span className="rwb-muted-sm">
          {logicSyncResult
            ? `Logic OS 已同步 ${logicSyncResult.synced_count} 条观点${logicSyncResult.skipped_count ? `（跳过 ${logicSyncResult.skipped_count}）` : ''}`
            : '定稿观点沉淀至 Logic OS 投资逻辑库'}
        </span>
        <Button
          size="sm"
          variant="ghost"
          pending={syncingLogic}
          data-sync-viewpoints-logic=""
          onClick={() => void handleSyncLogic()}
        >
          同步观点至 Logic OS
        </Button>
      </div>

      <GlassModal
        open={previewOpen && Boolean(preview)}
        title="交付推送预览（dry_run）"
        size="md"
        onClose={() => setPreviewOpen(false)}
        footer={
          <div className="rwb-action-row">
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setPreviewOpen(false)}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              pending={busy}
              disabled={!preview?.can_execute || busy}
              data-delivery-confirm-push=""
              onClick={() => void executeDelivery()}
            >
              确认推送
            </Button>
          </div>
        }
      >
        {preview ? (
          <div className="rwb-stack-md" data-delivery-preview-modal="">
            <div className="rwb-deliv-preview-summary">
              <span>
                方案 · <strong>{preview.plan_name}</strong> · 定稿状态 {preview.finalization_status}
              </span>
              <span>
                就绪 {preview.counts.ready}/{preview.counts.total}
                {preview.counts.blocked_acl ? ` · 权限拦截 ${preview.counts.blocked_acl}` : ''}
                {preview.counts.blocked_unfinalized
                  ? ` · 未定稿 ${preview.counts.blocked_unfinalized}`
                  : ''}
                {preview.counts.channel_unconfigured
                  ? ` · 未配置渠道 ${preview.counts.channel_unconfigured}`
                  : ''}
              </span>
            </div>

            {!preview.can_execute ? (
              <StatusBanner tone="warning">
                当前无可执行的就绪目标，请先完成定稿或检查权限与推送渠道配置。
              </StatusBanner>
            ) : null}

            <div className="rwb-deliv-preview-list">
              {preview.targets.map((tgt) => {
                const meta = PREVIEW_STATUS_META[tgt.status] || {
                  label: tgt.status,
                  tone: 'neutral' as const,
                };
                return (
                  <div key={tgt.target_id} className="rwb-deliv-preview-row">
                    <div className="rwb-list-row">
                      <strong>
                        {tgt.label}（{tgt.channel_name || tgt.channel} · {tgt.recipient}）
                      </strong>
                      <Badge size="sm" tone={meta.tone}>
                        {meta.label}
                      </Badge>
                    </div>
                    <span className="rwb-muted-sm">
                      内容子集：{tgt.content_profile_label || tgt.content_profile}
                      {tgt.reason ? ` · ${tgt.reason}` : ''}
                    </span>
                    {tgt.files.length > 0 ? (
                      <span className="rwb-muted-sm rwb-mono-num">
                        文件校验：
                        {tgt.files
                          .map((f) => `${f.name} (${String(f.sha256 || '').slice(0, 10)})`)
                          .join(' · ')}
                      </span>
                    ) : null}
                    {tgt.message_preview ? (
                      <pre className="rwb-deliv-preview-msg">{tgt.message_preview}</pre>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}
      </GlassModal>
    </section>
  );
}
