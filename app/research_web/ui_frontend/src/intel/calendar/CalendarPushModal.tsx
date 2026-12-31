import { Button, GlassModal, Select, StateView, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import { SafeMarkdown } from '../../workspace-utils';
import type { CalendarDeliveryChannel, CalendarPushResponse } from './types';

export interface CalendarPushModalProps {
  open: boolean;
  pushPreviewLoading: boolean;
  pushSending: boolean;
  pushError: string | null;
  pushPreview: CalendarPushResponse | null;
  pushChannelId: string;
  pushChannels: CalendarDeliveryChannel[];
  onClose: () => void;
  onSelectChannel: (channelId: string) => void;
  onCopyMarkdown: () => void;
  onConfirmPush: () => void;
}

export function CalendarPushModal({
  open,
  pushPreviewLoading,
  pushSending,
  pushError,
  pushPreview,
  pushChannelId,
  pushChannels,
  onClose,
  onSelectChannel,
  onCopyMarkdown,
  onConfirmPush,
}: CalendarPushModalProps) {
  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="推送未来 7 日日程"
      size="md"
      className="rwb-cal2-push-modal"
      footer={
        <div className="rwb-cal2-push-footer">
          <Button
            variant="ghost"
            size="sm"
            disabled={!pushPreview?.markdown}
            onClick={onCopyMarkdown}
          >
            <ShellIcon name="copy" />
            <span>复制摘要</span>
          </Button>
          <div className="rwb-cal2-push-footer-right">
            <Button variant="ghost" size="sm" onClick={onClose}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              data-cal-push-confirm="true"
              pending={pushSending}
              disabled={pushPreviewLoading || pushChannels.length === 0 || !pushPreview?.markdown}
              onClick={onConfirmPush}
            >
              <ShellIcon name="send" />
              <span>推送</span>
            </Button>
          </div>
        </div>
      }
    >
      <div className="rwb-cal2-push-body" data-cal-push-modal="true">
        {pushPreview?.title ? (
          <p className="rwb-cal2-push-subtitle" data-cal-push-subtitle="true">
            {pushPreview.title}
          </p>
        ) : null}
        {pushError ? <StatusBanner tone="danger">{pushError}</StatusBanner> : null}

        {!pushPreviewLoading && pushChannels.length === 0 ? (
          <StatusBanner tone="warning">
            当前暂无已启用的通知渠道，可先在「设置 → 通知与推送」配置飞书、企微、钉钉或 Webhook；下方仍支持预览与复制 7 日摘要。
          </StatusBanner>
        ) : null}

        <div className="rwb-cal2-push-controls">
          {pushChannels.length > 0 ? (
            <div className="rwb-cal2-push-channel-field">
              <label htmlFor="rwb-cal2-push-channel" className="rwb-cal2-push-channel-label">
                推送渠道
              </label>
              <Select
                id="rwb-cal2-push-channel"
                className="rwb-cal2-push-select"
                value={pushChannelId}
                onChange={(e) => onSelectChannel(e.target.value)}
              >
                {pushChannels.map((ch) => (
                  <option key={ch.id} value={ch.id}>
                    {ch.name}（{ch.kind}）
                  </option>
                ))}
              </Select>
            </div>
          ) : null}
          {pushPreview ? (
            <span className="rwb-cal2-push-count">未来 7 日 · 共 {pushPreview.item_count} 项</span>
          ) : null}
        </div>

        {pushPreviewLoading ? (
          <div className="rwb-inline-skel-rows" role="status" aria-label="正在生成 7 日日程预览">
            <span className="rwb-skel-bar is-col-lg is-w1" />
            <span className="rwb-skel-bar is-col-lg is-w2" />
            <span className="rwb-skel-bar is-col-md is-w3" />
          </div>
        ) : pushPreview?.markdown ? (
          <div className="rwb-cal2-push-preview" data-cal-push-preview="true">
            <SafeMarkdown content={pushPreview.markdown} />
          </div>
        ) : (
          <StateView variant="empty" title="未来 7 日暂无重点推送日程" />
        )}
      </div>
    </GlassModal>
  );
}
