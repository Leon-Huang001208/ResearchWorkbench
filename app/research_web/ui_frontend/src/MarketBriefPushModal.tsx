import React, { memo, useEffect, useMemo, useState } from 'react';
import { Button, GlassModal, StatusBanner } from './components';
import { SafeMarkdown, sanitizeHref } from './workspace-utils';

export interface MarketBriefPushChannelItem {
  id: string;
  name: string;
  kind?: string;
  enabled?: boolean;
}

export interface MarketBriefPushPreviewData {
  pushed?: boolean;
  dry_run?: boolean;
  title?: string;
  markdown?: string;
  channel_id?: string | null;
  channels?: MarketBriefPushChannelItem[];
  reason?: string;
  message?: string;
}

export interface MarketBriefPushModalProps {
  open: boolean;
  loading?: boolean;
  sending?: boolean;
  preview?: MarketBriefPushPreviewData | null;
  error?: string;
  onClose: () => void;
  onSend: (channelId?: string | null) => Promise<void> | void;
}

const CHANNEL_KIND_LABELS: Record<string, string> = {
  feishu: '飞书',
  wecom: '企微',
  dingtalk: '钉钉',
  webhook: 'Webhook',
  email: '邮件',
};

export const MarketBriefPushModal = memo(function MarketBriefPushModal({
  open,
  loading = false,
  sending = false,
  preview = null,
  error = '',
  onClose,
  onSend,
}: MarketBriefPushModalProps) {
  const enabledChannels = useMemo(() => {
    const raw = Array.isArray(preview?.channels) ? preview.channels : [];
    return raw.filter((c): c is MarketBriefPushChannelItem => Boolean(c && c.id && c.enabled !== false));
  }, [preview]);

  const [selectedChannelId, setSelectedChannelId] = useState<string>('');

  useEffect(() => {
    if (!open) return;
    const preferred = String(preview?.channel_id || '').trim();
    if (preferred && enabledChannels.some((c) => c.id === preferred)) {
      setSelectedChannelId(preferred);
      return;
    }
    if (enabledChannels.length > 0) {
      setSelectedChannelId((prev) =>
        prev && enabledChannels.some((c) => c.id === prev) ? prev : enabledChannels[0].id,
      );
      return;
    }
    setSelectedChannelId('');
  }, [open, preview?.channel_id, enabledChannels]);

  const canSend = Boolean(!loading && !sending && enabledChannels.length > 0 && selectedChannelId);
  const settingsChannelsHref = sanitizeHref('#/settings/channels') || '#/settings/channels';
  const showSentSuccess = Boolean(preview?.pushed && preview?.dry_run === false);

  return (
    <GlassModal
      open={Boolean(open)}
      onClose={onClose}
      title={preview?.title || '推送盘后市场速报'}
      size="lg"
      className="rwb-mkt-brief-modal"
      footer={
        <div className="rwb-mkt-brief-footer">
          <Button variant="secondary" size="md" onClick={onClose} disabled={sending}>
            取消
          </Button>
          <Button
            variant="primary"
            size="md"
            pending={sending}
            disabled={!canSend}
            data-mkt-action="confirm-brief-push"
            onClick={() => {
              if (!canSend) return;
              void onSend(selectedChannelId);
            }}
          >
            发送
          </Button>
        </div>
      }
    >
      <div className="rwb-mkt-brief-body" data-mkt-brief-modal="">
        {error ? (
          <StatusBanner tone="danger">{error}</StatusBanner>
        ) : null}

        {showSentSuccess ? (
          <StatusBanner tone="success">
            {preview?.message || '盘后市场速报已发送至所选渠道'}
          </StatusBanner>
        ) : null}

        {loading && !preview ? (
          <div className="rwb-inline-skel-rows rwb-mkt-brief-skel" role="status" aria-label="速报预览生成中">
            <span className="rwb-skel-bar" style={{ width: '42%', height: '1rem' }} />
            <span className="rwb-skel-bar" style={{ width: '96%', height: '0.875rem' }} />
            <span className="rwb-skel-bar" style={{ width: '88%', height: '0.875rem' }} />
            <span className="rwb-skel-bar" style={{ width: '92%', height: '0.875rem' }} />
            <span className="rwb-skel-bar" style={{ width: '74%', height: '0.875rem' }} />
          </div>
        ) : (
          <>
            <div className="rwb-mkt-brief-channels">
              <div className="rwb-mkt-brief-sec-lbl">推送渠道</div>
              {enabledChannels.length > 0 ? (
                <div className="rwb-mkt-brief-channel-list" role="radiogroup" aria-label="选择通知推送渠道">
                  {enabledChannels.map((ch) => {
                    const selected = selectedChannelId === ch.id;
                    const kindText = CHANNEL_KIND_LABELS[String(ch.kind || '').toLowerCase()] || ch.kind || '';
                    return (
                      <button
                        key={ch.id}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        className={`rwb-mkt-brief-channel-btn${selected ? ' is-active' : ''}`}
                        data-mkt-brief-channel={ch.id}
                        onClick={() => setSelectedChannelId(ch.id)}
                      >
                        <span className="rwb-mkt-brief-channel-name">{ch.name}</span>
                        {kindText ? <span className="rwb-mkt-brief-channel-kind">{kindText}</span> : null}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <StatusBanner
                  tone="warning"
                  actions={
                    <a className="rwb-mkt-sec-link" href={settingsChannelsHref} onClick={onClose}>
                      去配置渠道 →
                    </a>
                  }
                >
                  尚未启用任何外部通知渠道，请先在设置中配置并启用渠道后再推送。
                </StatusBanner>
              )}
            </div>

            <div className="rwb-mkt-brief-preview-block">
              <div className="rwb-mkt-brief-sec-head">
                <span className="rwb-mkt-brief-sec-lbl">速报内容预览（确认发送前不会外发）</span>
                <span className="rwb-mkt-meta">已脱敏 · 不含持仓金额</span>
              </div>
              {preview?.markdown ? (
                <div className="rwb-mkt-brief-preview" tabIndex={0} role="region" aria-label="盘后速报 Markdown 预览">
                  <SafeMarkdown markdown={preview.markdown} />
                </div>
              ) : (
                <div className="rwb-mkt-empty">暂无速报预览内容</div>
              )}
            </div>
          </>
        )}
      </div>
    </GlassModal>
  );
});
