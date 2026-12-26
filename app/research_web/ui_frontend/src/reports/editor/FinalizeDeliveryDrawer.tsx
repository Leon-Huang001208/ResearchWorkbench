import { useCallback, useEffect, useMemo, useState } from 'react';
import { Badge, Button, GlassModal, StatusBanner, notifyToast } from '../../components';
import { ShellIcon } from '../../icons';
import {
  fetchDeliveryChannels,
  previewDeliveryExecution,
  reportRequest,
  type ConfiguredDeliveryChannel,
  type DeliveryChannelType,
  type DeliveryPreviewResponse,
} from '../../report-editor-api';
import '../../styles/report-r4-flow.css';

export interface FinalizeComplianceBlocker {
  code: string;
  label: string;
  location?: string;
  object_id?: string;
  severity?: 'blocker' | 'warning';
}

export interface FinalizePreflightSummary {
  compliance_summary: {
    passed: boolean;
    unresolved_placeholders_count: number;
    forbidden_terms_count: number;
    date_consistency_ok: boolean;
    blocker_count: number;
    blockers: FinalizeComplianceBlocker[];
  };
  finalization_immutability: {
    is_finalized: boolean;
    in_place_overwrite_forbidden: boolean;
    correction_policy: string;
    correction_hold_active: boolean;
    pending_correction_notice_auto_sent: boolean;
  };
  human_confirm_gate: {
    default_outbound_checked: boolean;
    auto_send_allowed: boolean;
    require_explicit_confirm: boolean;
    modes: string[];
  };
  outbound_channels: Array<ConfiguredDeliveryChannel & { checked_by_default?: boolean }>;
}

interface ExtendedPreviewResponse extends DeliveryPreviewResponse {
  default_outbound_checked?: boolean;
  finalize_preflight?: FinalizePreflightSummary;
}

export interface FinalizeDeliveryDrawerProps {
  open: boolean;
  api: string;
  runId: string;
  runTitle: string;
  periodLabel?: string;
  isFinalized?: boolean;
  canFinalize?: boolean;
  onClose: () => void;
  onFinalizeOnly: () => Promise<unknown> | void;
  onFinalizeAndDeliver?: (payload: {
    selectedChannelIds: string[];
    preview: DeliveryPreviewResponse | null;
  }) => Promise<unknown> | void;
  onJumpToBlocker?: (blocker: FinalizeComplianceBlocker) => void;
  onAfterDelivered?: () => void;
}

export function createInitialFinalizeChannelSelection(): string[] {
  // Hard invariant (Spec 1.5): ALL outbound delivery channels MUST default unchecked.
  return [];
}

const CHANNEL_STATUS_META: Record<
  string,
  { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }
> = {
  ready: { label: 'dry_run 就绪', tone: 'success' },
  blocked_acl: { label: '权限拦截', tone: 'danger' },
  blocked_unfinalized: { label: '定稿后可发', tone: 'warning' },
  channel_unconfigured: { label: '渠道未配置', tone: 'warning' },
};

export function FinalizeDeliveryDrawer({
  open,
  api,
  runId,
  runTitle,
  periodLabel = '',
  isFinalized = false,
  canFinalize = true,
  onClose,
  onFinalizeOnly,
  onFinalizeAndDeliver,
  onJumpToBlocker,
  onAfterDelivered,
}: FinalizeDeliveryDrawerProps) {
  const [loadingPreflight, setLoadingPreflight] = useState(false);
  const [preflight, setPreflight] = useState<FinalizePreflightSummary | null>(null);
  const [channels, setChannels] = useState<ConfiguredDeliveryChannel[]>([]);
  const [selectedChannelIds, setSelectedChannelIds] = useState<string[]>(
    createInitialFinalizeChannelSelection,
  );
  const [dryRunLoading, setDryRunLoading] = useState(false);
  const [dryRunResult, setDryRunResult] = useState<ExtendedPreviewResponse | null>(null);
  const [submittingMode, setSubmittingMode] = useState<'only' | 'deliver' | null>(null);
  const [error, setError] = useState('');

  const loadPreflight = useCallback(async () => {
    if (!open || !runId) return;
    setLoadingPreflight(true);
    setError('');
    try {
      const [chResp, preflightResp] = await Promise.all([
        fetchDeliveryChannels(api).catch(() => ({ items: [], total: 0 })),
        reportRequest<ExtendedPreviewResponse>(
          `${api}/report-runs/${encodeURIComponent(runId)}/deliveries/preview`,
          {
            method: 'POST',
            body: JSON.stringify({ dry_run: true, preflight_only: true }),
          },
        ).catch(() => null),
      ]);
      const listed = preflightResp?.finalize_preflight?.outbound_channels?.length
        ? preflightResp.finalize_preflight.outbound_channels
        : chResp.items || [];
      setChannels(listed);
      setPreflight(preflightResp?.finalize_preflight || null);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载定稿自检与交付渠道失败');
    } finally {
      setLoadingPreflight(false);
    }
  }, [api, open, runId]);

  useEffect(() => {
    if (!open) return;
    // Always reset outbound channel selections to ALL UNCHECKED on every drawer open.
    setSelectedChannelIds(createInitialFinalizeChannelSelection());
    setDryRunResult(null);
    setError('');
    void loadPreflight();
  }, [open, runId, loadPreflight]);

  const selectedChannels = useMemo(
    () => channels.filter((ch) => selectedChannelIds.includes(ch.id)),
    [channels, selectedChannelIds],
  );

  const compliance = preflight?.compliance_summary;
  const compliancePassed = compliance ? compliance.passed : true;
  const blockers = compliance?.blockers || [];
  const immutability = preflight?.finalization_immutability;

  function toggleChannel(channelId: string) {
    setDryRunResult(null);
    setSelectedChannelIds((prev) =>
      prev.includes(channelId) ? prev.filter((id) => id !== channelId) : [...prev, channelId],
    );
  }

  function buildSelectedTargets() {
    return selectedChannels.map((ch) => ({
      id: `tgt_${ch.id}`,
      label: `${ch.name} 交付推送`,
      recipient: ch.name,
      channel: ch.delivery_channel as DeliveryChannelType,
      channel_id: ch.id,
      content_profile: 'executive_summary' as const,
      require_finalized: false,
    }));
  }

  async function handleDryRunPreview() {
    if (!selectedChannels.length || dryRunLoading) return;
    setDryRunLoading(true);
    setError('');
    try {
      const resp = (await previewDeliveryExecution(api, runId, {
        targets: buildSelectedTargets(),
        dry_run: true,
      })) as ExtendedPreviewResponse;
      setDryRunResult(resp);
      if (resp.finalize_preflight) {
        setPreflight(resp.finalize_preflight);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '执行 dry_run 推送预演失败');
    } finally {
      setDryRunLoading(false);
    }
  }

  async function handleFinalizeOnlyClick() {
    if (submittingMode || !compliancePassed) return;
    setSubmittingMode('only');
    setError('');
    try {
      await onFinalizeOnly();
      notifyToast('已完成定稿（未向任何外部渠道外发）', { tone: 'success' });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '定稿操作失败');
    } finally {
      setSubmittingMode(null);
    }
  }

  async function handleFinalizeAndDeliverClick() {
    if (submittingMode || !compliancePassed || !selectedChannels.length) return;
    setError('');
    // Step gate: require dry_run preflight preview before any real outbound send
    if (!dryRunResult) {
      await handleDryRunPreview();
      notifyToast('已生成 dry_run 预演结果，请核对后再次点击「定稿并推送」确认真实发送', {
        tone: 'info',
      });
      return;
    }
    if (!dryRunResult.can_execute) {
      setError('当前所选外发渠道未通过 dry_run 预演检查，请先修复权限或渠道配置');
      return;
    }

    setSubmittingMode('deliver');
    try {
      if (onFinalizeAndDeliver) {
        await onFinalizeAndDeliver({
          selectedChannelIds,
          preview: dryRunResult,
        });
      } else {
        if (!isFinalized) {
          await onFinalizeOnly();
        }
        await reportRequest(
          `${api}/report-runs/${encodeURIComponent(runId)}/deliveries/execute`,
          {
            method: 'POST',
            headers: { 'X-Research-User-Action': '?1' },
            body: JSON.stringify({
              targets: buildSelectedTargets(),
              dry_run: false,
              human_confirmed: true,
              auto_dispatch: false,
              note: '定稿并推送（人工显式确认）',
            }),
          },
        );
      }
      notifyToast(`已完成定稿并向 ${selectedChannels.length} 个已勾选渠道推送`, {
        tone: 'success',
      });
      onAfterDelivered?.();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '定稿并推送失败');
    } finally {
      setSubmittingMode(null);
    }
  }

  const previewTargetByChannelId = useMemo(() => {
    const map = new Map<string, ExtendedPreviewResponse['targets'][number]>();
    for (const item of dryRunResult?.targets || []) {
      if (item.channel_id) map.set(item.channel_id, item);
    }
    return map;
  }, [dryRunResult]);

  return (
    <GlassModal
      open={open}
      drawer
      size="lg"
      title={`定稿与交付 · ${runTitle}${periodLabel ? ` (${periodLabel})` : ''}`}
      onClose={() => {
        if (!submittingMode) onClose();
      }}
      footer={
        <div className="rwb-r4-finalize-footer" data-r4-finalize-footer="">
          <Button
            size="sm"
            variant="ghost"
            disabled={Boolean(submittingMode)}
            onClick={onClose}
          >
            取消
          </Button>
          <div className="rwb-r4-footer-equal-pair">
            <Button
              size="sm"
              variant="secondary"
              disabled={
                !compliancePassed ||
                !canFinalize ||
                isFinalized ||
                Boolean(submittingMode)
              }
              pending={submittingMode === 'only'}
              data-finalize-only-btn=""
              onClick={() => void handleFinalizeOnlyClick()}
            >
              <ShellIcon name="check" />
              <span>仅定稿</span>
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={
                !compliancePassed ||
                selectedChannels.length === 0 ||
                Boolean(submittingMode) ||
                dryRunLoading
              }
              pending={submittingMode === 'deliver'}
              data-finalize-and-deliver-btn=""
              onClick={() => void handleFinalizeAndDeliverClick()}
            >
              <ShellIcon name="send" />
              <span>
                {dryRunResult
                  ? isFinalized
                    ? `确认推送 (${selectedChannels.length})`
                    : `定稿并推送 (${selectedChannels.length})`
                  : '定稿并推送'}
              </span>
            </Button>
          </div>
        </div>
      }
    >
      <div className="rwb-r4-finalize-drawer" data-r4-finalize-drawer="">
        {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}

        {isFinalized || immutability?.is_finalized ? (
          <StatusBanner tone="info">
            本期已完成定稿，原稿与校验摘要已锁定不可原地覆写；如需根据来源更正修订，请派生新修订版。
          </StatusBanner>
        ) : null}

        {/* Step 1: Compliance, placeholder & date preflight summary */}
        <section className="rwb-r4-step-section" data-finalize-step="1">
          <header className="rwb-r4-step-head">
            <h3 className="rwb-r4-step-title">第一步 · 质量与合规自检</h3>
            <div className="rwb-action-row">
              {loadingPreflight ? (
                <span className="rwb-muted-sm">自检中…</span>
              ) : compliancePassed ? (
                <Badge size="sm" tone="success" data-finalize-compliance-pass="">
                  全部绿灯通过
                </Badge>
              ) : (
                <Badge size="sm" tone="danger" data-finalize-compliance-blocked="">
                  {compliance?.blocker_count || blockers.length} 项硬拦截
                </Badge>
              )}
              <Button
                size="sm"
                variant="ghost"
                disabled={loadingPreflight}
                onClick={() => void loadPreflight()}
              >
                <ShellIcon name="refresh" />
                <span>重检</span>
              </Button>
            </div>
          </header>

          <div className="rwb-r4-check-grid">
            <div className="rwb-r4-check-card">
              <span className="rwb-r4-check-label">占位符替换完整度</span>
              <span
                className={`rwb-r4-check-value ${
                  (compliance?.unresolved_placeholders_count || 0) === 0 ? 'is-pass' : 'is-block'
                }`}
              >
                {(compliance?.unresolved_placeholders_count || 0) === 0
                  ? '100%（0 残留）'
                  : `残留 ${compliance?.unresolved_placeholders_count} 处`}
              </span>
            </div>
            <div className="rwb-r4-check-card">
              <span className="rwb-r4-check-label">合规禁用词核验</span>
              <span
                className={`rwb-r4-check-value ${
                  (compliance?.forbidden_terms_count || 0) === 0 ? 'is-pass' : 'is-block'
                }`}
              >
                {(compliance?.forbidden_terms_count || 0) === 0
                  ? '0 命中'
                  : `命中 ${compliance?.forbidden_terms_count} 处`}
              </span>
            </div>
            <div className="rwb-r4-check-card">
              <span className="rwb-r4-check-label">日期与数值口径</span>
              <span
                className={`rwb-r4-check-value ${
                  compliance?.date_consistency_ok !== false ? 'is-pass' : 'is-block'
                }`}
              >
                {compliance?.date_consistency_ok !== false ? '一致' : '存在冲突'}
              </span>
            </div>
          </div>

          {blockers.length > 0 ? (
            <div className="rwb-r4-blocker-list" data-finalize-blockers="">
              {blockers.map((blocker, idx) => (
                <div key={`${blocker.code}-${idx}`} className="rwb-r4-blocker-row">
                  <div className="rwb-r4-blocker-copy">
                    <span className="rwb-r4-blocker-title" data-tooltip={blocker.label}>
                      {blocker.label}
                    </span>
                    {blocker.location ? (
                      <span className="rwb-r4-blocker-loc">{blocker.location}</span>
                    ) : null}
                  </div>
                  {onJumpToBlocker ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      data-finalize-blocker-jump={blocker.object_id || blocker.code}
                      onClick={() => {
                        onJumpToBlocker(blocker);
                        onClose();
                      }}
                    >
                      跳转定位
                    </Button>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}
        </section>

        {/* Step 2: Outbound channels — ALL UNCHECKED BY DEFAULT + dry_run preview */}
        <section className="rwb-r4-step-section" data-finalize-step="2">
          <header className="rwb-r4-step-head">
            <h3 className="rwb-r4-step-title">第二步 · 按需勾选外发渠道（默认全部不勾选）</h3>
            {selectedChannels.length > 0 ? (
              <Button
                size="sm"
                variant="secondary"
                pending={dryRunLoading}
                data-finalize-dry-run-btn=""
                onClick={() => void handleDryRunPreview()}
              >
                <ShellIcon name="eye" />
                <span>dry_run 预演</span>
              </Button>
            ) : null}
          </header>

          <p className="rwb-muted-sm">
            若只需本地下载 DOCX / PDF / PPTX 手动发送，可直接点击底部「仅定稿」；勾选外部渠道后将先执行 dry_run 预演，确认收件人与权限后再真实推送。
          </p>

          {channels.length > 0 ? (
            <div className="rwb-r4-channel-list" data-finalize-channel-list="">
              {channels.map((ch) => {
                const checked = selectedChannelIds.includes(ch.id);
                const previewItem = previewTargetByChannelId.get(ch.id);
                const previewMeta = previewItem
                  ? CHANNEL_STATUS_META[previewItem.status] || {
                      label: previewItem.status,
                      tone: 'neutral' as const,
                    }
                  : null;
                return (
                  <div
                    key={ch.id}
                    className={`rwb-r4-channel-row${checked ? ' is-selected' : ''}`}
                    data-finalize-channel-id={ch.id}
                  >
                    <div className="rwb-r4-channel-top">
                      <label className="rwb-r4-channel-check">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={!ch.enabled}
                          data-finalize-channel-checkbox={ch.id}
                          onChange={() => toggleChannel(ch.id)}
                        />
                        <span>{ch.name}</span>
                        <Badge size="sm" tone="neutral">
                          {ch.delivery_channel}
                        </Badge>
                      </label>
                      {previewMeta ? (
                        <Badge size="sm" tone={previewMeta.tone} data-finalize-channel-preview-status={previewItem?.status}>
                          {previewMeta.label}
                        </Badge>
                      ) : (
                        <Badge size="sm" tone={ch.configured && ch.enabled ? 'neutral' : 'warning'}>
                          {ch.configured && ch.enabled ? '未勾选' : '待配置'}
                        </Badge>
                      )}
                    </div>

                    {previewItem ? (
                      <>
                        <span className="rwb-muted-sm">
                          {previewItem.reason}
                          {previewItem.files?.length
                            ? ` · 附件 ${previewItem.files.map((f) => `${f.name} (${String(f.sha256 || '').slice(0, 8)})`).join(' / ')}`
                            : ''}
                        </span>
                        {previewItem.message_preview ? (
                          <pre className="rwb-r4-channel-preview">{previewItem.message_preview}</pre>
                        ) : null}
                      </>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="rwb-muted-sm">
              工作台暂未配置外部推送渠道（飞书 / 企微 / 钉钉 / 邮件 / Webhook），可直接使用「仅定稿」完成锁定并下载交付文件。
            </p>
          )}
        </section>
      </div>
    </GlassModal>
  );
}
