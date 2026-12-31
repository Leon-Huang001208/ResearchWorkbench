import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  SecretInput,
  SegmentedControl,
  StateView,
  StatusBanner,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import {
  CHANNEL_KIND_OPTIONS,
  CHIP_AGE_LABELS,
  FEISHU_RECEIVE_ID_TYPE_OPTIONS,
  FieldResetButton,
  INDICATOR_DEFS,
  normalizeChartPreferencesDraft,
  SettingsSelect,
} from './shared';
import type {
  ChartPreferencesData,
  DeliveryChannelItem,
  DeliveryChannelSavePayload,
  SettingsWorkbenchProps,
} from './types';

function validateSafeEndpoint(raw: string): string {
  const value = raw.trim();
  if (!value) return '请填写交付地址';
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    return '交付地址不是合法 URL';
  }
  if (parsed.username || parsed.password || parsed.hash) {
    return '交付地址不允许包含账号密码或 # 片段';
  }
  const host = parsed.hostname.replace(/^\[|\]$/g, '');
  const isLoopback = host === '127.0.0.1' || host === '::1';
  if (parsed.protocol !== 'https:' && !(parsed.protocol === 'http:' && isLoopback)) {
    return '交付地址必须使用 HTTPS 或字面 loopback IP（127.0.0.1 / [::1]）';
  }
  return '';
}

function validatePlainMailbox(value: string): boolean {
  const trimmed = value.trim();
  if (!trimmed || /[\s<>(),;:"'\\]/.test(trimmed)) return false;
  const parts = trimmed.split('@');
  return parts.length === 2 && parts[0].length > 0 && parts[1].includes('.');
}

const CHANNEL_KIND_META: Record<string, { label: string; icon?: string; svgIcon?: string; tone: string }> = {
  feishu: { label: '飞书机器人', icon: '/static/icons/sources/channel_feishu.png', tone: 'blue' },
  feishu_app: { label: '飞书自建应用（单聊）', icon: '/static/icons/sources/channel_feishu.png', tone: 'blue' },
  wecom: { label: '企业微信机器人', icon: '/static/icons/sources/channel_wecom.png', tone: 'blue' },
  dingtalk: { label: '钉钉机器人', icon: '/static/icons/sources/channel_dingtalk.png', tone: 'blue' },
  smtp: { label: 'SMTP 邮件', svgIcon: 'send', tone: 'teal' },
  webhook: { label: '签名 Webhook', svgIcon: 'network', tone: 'violet' },
};

const CHIP_ALGO_OPTIONS = [
  ['triangle', '三角分布'],
  ['uniform', '均匀分布'],
] as const;

export function NotificationChannelsTab({
  deliveryChannels,
  onSaveDeliveryChannel,
  onDeleteDeliveryChannel,
  onTestDeliveryChannel,
}: {
  deliveryChannels: SettingsWorkbenchProps['deliveryChannels'];
  onSaveDeliveryChannel?: SettingsWorkbenchProps['onSaveDeliveryChannel'];
  onDeleteDeliveryChannel?: SettingsWorkbenchProps['onDeleteDeliveryChannel'];
  onTestDeliveryChannel?: SettingsWorkbenchProps['onTestDeliveryChannel'];
}) {
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingId, setEditingId] = useState<string>('');
  const [channelName, setChannelName] = useState('');
  const [channelKind, setChannelKind] = useState<DeliveryChannelItem['kind']>('feishu');
  const [channelEnabled, setChannelEnabled] = useState(true);
  const [endpoint, setEndpoint] = useState('');
  const [feishuAppId, setFeishuAppId] = useState('');
  const [feishuReceiveId, setFeishuReceiveId] = useState('');
  const [feishuReceiveIdType, setFeishuReceiveIdType] = useState<'open_id' | 'user_id' | 'chat_id'>('open_id');
  const [smtpHost, setSmtpHost] = useState('');
  const [smtpPort, setSmtpPort] = useState('587');
  const [smtpUsername, setSmtpUsername] = useState('');
  const [sender, setSender] = useState('');
  const [recipients, setRecipients] = useState('');
  const [secret, setSecret] = useState('');
  const [channelFeedback, setChannelFeedback] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);
  const [channelFieldErrors, setChannelFieldErrors] = useState<Record<string, string>>({});
  const [testingChannelId, setTestingChannelId] = useState<string | null>(null);
  const [channelTestResults, setChannelTestResults] = useState<
    Record<string, { tone: 'success' | 'danger'; text: string }>
  >({});
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingChannelId, setDeletingChannelId] = useState<string | null>(null);

  const resetChannelEditor = (close = true) => {
    setEditingId('');
    setChannelName('');
    setChannelKind('feishu');
    setChannelEnabled(true);
    setEndpoint('');
    setFeishuAppId('');
    setFeishuReceiveId('');
    setFeishuReceiveIdType('open_id');
    setSmtpHost('');
    setSmtpPort('587');
    setSmtpUsername('');
    setSender('');
    setRecipients('');
    setSecret('');
    setChannelFieldErrors({});
    if (close) setEditorOpen(false);
  };

  const startEditChannel = (item: DeliveryChannelItem) => {
    setEditingId(item.id);
    setChannelName(item.name);
    setChannelKind(item.kind);
    setChannelEnabled(Boolean(item.enabled));
    setEndpoint('');
    setFeishuAppId('');
    setFeishuReceiveId('');
    setFeishuReceiveIdType('open_id');
    setSmtpHost('');
    setSmtpPort('587');
    setSmtpUsername('');
    setSender('');
    setRecipients('');
    setSecret('');
    setChannelFieldErrors({});
    setChannelFeedback(null);
    setEditorOpen(true);
  };

  const handleChannelSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const submittedSecret = secret;
    setSecret('');
    setChannelFeedback(null);

    const errors: Record<string, string> = {};
    const trimmedName = channelName.trim();
    if (!trimmedName) errors.name = '请填写渠道名称';

    if (channelKind === 'smtp') {
      const host = smtpHost.trim();
      const port = Number(smtpPort);
      const senderEmail = sender.trim();
      const recipientList = recipients
        .split(',')
        .map((r) => r.trim())
        .filter(Boolean);
      if (!host || host.includes('/') || host.includes('@')) errors.smtp_host = '请填写有效的 SMTP 主机名';
      if (!Number.isInteger(port) || port < 1 || port > 65535) errors.smtp_port = '端口须为 1–65535 整数';
      if (smtpUsername.trim() && !validatePlainMailbox(smtpUsername)) errors.smtp_username = 'SMTP 用户名须为纯邮箱地址';
      if (!validatePlainMailbox(senderEmail)) errors.sender = '请填写有效的纯发件人邮箱';
      if (!recipientList.length || recipientList.length > 32 || recipientList.some((r) => !validatePlainMailbox(r))) {
        errors.recipients = '请填写 1–32 个逗号分隔的有效纯邮箱地址';
      }
      if (Object.keys(errors).length) {
        setChannelFieldErrors(errors);
        return;
      }
      const payload: DeliveryChannelSavePayload = {
        ...(editingId ? { id: editingId } : {}),
        name: trimmedName,
        kind: 'smtp',
        enabled: channelEnabled,
        smtp_host: host,
        smtp_port: port,
        smtp_username: smtpUsername.trim() || null,
        sender: senderEmail,
        recipients: recipientList,
        ...(submittedSecret ? { secret: submittedSecret } : {}),
      };
      setChannelFieldErrors({});
      const result = await onSaveDeliveryChannel?.(payload);
      if (result?.ok) {
        setChannelFeedback({ tone: 'success', text: editingId ? '通知渠道已更新。' : '通知渠道已创建并保存到本机凭据库。' });
        resetChannelEditor(true);
      } else {
        setChannelFeedback({ tone: 'danger', text: result?.error || '保存通知渠道失败，请核对参数。' });
      }
      return;
    }

    if (channelKind === 'feishu_app') {
      const trimmedAppId = feishuAppId.trim();
      const trimmedReceiveId = feishuReceiveId.trim();
      if (!trimmedAppId || /\s/.test(trimmedAppId)) errors.app_id = '请填写有效的飞书应用 App ID（如 cli_...）';
      if (!trimmedReceiveId || /\s/.test(trimmedReceiveId)) errors.receive_id = '请填写有效的接收者 ID（如个人 ou_...）';
      if (!editingId && !submittedSecret) errors.secret = '新建飞书自建应用渠道必须提供 App Secret';
      if (Object.keys(errors).length) {
        setChannelFieldErrors(errors);
        return;
      }
      const payload: DeliveryChannelSavePayload = {
        ...(editingId ? { id: editingId } : {}),
        name: trimmedName,
        kind: 'feishu_app',
        enabled: channelEnabled,
        app_id: trimmedAppId,
        receive_id: trimmedReceiveId,
        receive_id_type: feishuReceiveIdType,
        ...(submittedSecret ? { secret: submittedSecret } : {}),
      };
      setChannelFieldErrors({});
      const result = await onSaveDeliveryChannel?.(payload);
      if (result?.ok) {
        setChannelFeedback({ tone: 'success', text: editingId ? '通知渠道已更新。' : '通知渠道已创建并保存到本机凭据库。' });
        resetChannelEditor(true);
      } else {
        setChannelFeedback({ tone: 'danger', text: result?.error || '保存通知渠道失败，请核对参数。' });
      }
      return;
    }

    const endpointError = validateSafeEndpoint(endpoint);
    if (endpointError) errors.endpoint = endpointError;
    if (channelKind === 'webhook' && !editingId && !submittedSecret) {
      errors.secret = '新建签名 Webhook 必须提供签名密钥';
    }
    if (Object.keys(errors).length) {
      setChannelFieldErrors(errors);
      return;
    }
    const payload: DeliveryChannelSavePayload = {
      ...(editingId ? { id: editingId } : {}),
      name: trimmedName,
      kind: channelKind,
      enabled: channelEnabled,
      endpoint: endpoint.trim(),
      ...(submittedSecret ? { secret: submittedSecret } : {}),
    };
    setChannelFieldErrors({});
    const result = await onSaveDeliveryChannel?.(payload);
    if (result?.ok) {
      setChannelFeedback({ tone: 'success', text: editingId ? '通知渠道已更新。' : '通知渠道已创建并保存到本机凭据库。' });
      resetChannelEditor(true);
    } else {
      setChannelFeedback({ tone: 'danger', text: result?.error || '保存通知渠道失败，请核对参数。' });
    }
  };

  const handleTestChannel = async (item: DeliveryChannelItem) => {
    if (testingChannelId || deletingChannelId) return;
    setTestingChannelId(item.id);
    setChannelFeedback(null);
    const res = await onTestDeliveryChannel?.(item.id);
    setTestingChannelId(null);
    if (res?.ok) {
      const status = res.data?.status || 'sent';
      const latency = res.data?.latency_ms;
      const latencyText = typeof latency === 'number' ? ` · ${latency} ms` : '';
      setChannelTestResults((prev) => ({
        ...prev,
        [item.id]: { tone: 'success', text: `测试发送成功（${status}${latencyText}）` },
      }));
      return;
    }
    const errMsg =
      res?.status === 422 || res?.code === 'delivery_channel_unsafe_target'
        ? res?.error || '目标地址未通过安全校验（422），已拦截。'
        : res?.status === 429 || res?.code === 'delivery_channel_test_rate_limited'
          ? res?.error || '测试发送过于频繁（429），请稍后再试。'
          : res?.error || '测试发送失败。';
    setChannelTestResults((prev) => ({
      ...prev,
      [item.id]: { tone: 'danger', text: errMsg },
    }));
  };

  const handleConfirmDeleteChannel = async (item: DeliveryChannelItem) => {
    if (deletingChannelId || testingChannelId) return;
    setDeletingChannelId(item.id);
    setChannelFeedback(null);
    const res = await onDeleteDeliveryChannel?.(item.id);
    setDeletingChannelId(null);
    setConfirmDeleteId(null);
    if (res?.ok) {
      if (editingId === item.id) resetChannelEditor(true);
      setChannelTestResults((prev) => {
        const next = { ...prev };
        delete next[item.id];
        return next;
      });
      setChannelFeedback({ tone: 'success', text: `已删除通知渠道「${item.name}」。` });
      return;
    }
    const errMsg =
      res?.status === 409 || res?.code === 'delivery_channel_in_use'
        ? res?.error || '该渠道正被自动化任务引用，请先解除关联后再删除。'
        : res?.status === 404 || res?.code === 'delivery_channel_not_found'
          ? res?.error || '该渠道不存在或已被删除，已刷新列表。'
          : res?.error || '删除通知渠道失败。';
    setChannelFeedback({ tone: 'danger', text: errMsg });
  };

  const isAutomationDisabled = deliveryChannels.errorStatus === 404 || deliveryChannels.errorCode === 'automation_disabled';
  const isTenantBlocked = deliveryChannels.errorStatus === 403 || deliveryChannels.errorCode === 'server_capability_disabled';

  return (
    <div className="rwb-settings-stack">
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-count">
            <h2 className="rwb-sp-group-title">外发通知渠道</h2>
            <span className="rwb-sp-group-count">{deliveryChannels.items.length}</span>
          </div>
          {!isAutomationDisabled && !isTenantBlocked ? (
            <button
              type="button"
              className="rwb-sp-btn is-primary"
              onClick={() => {
                if (editorOpen && !editingId) {
                  setEditorOpen(false);
                } else {
                  resetChannelEditor(false);
                  setEditorOpen(true);
                }
              }}
            >
              {editorOpen && !editingId ? (
                '收起表单'
              ) : (
                <>
                  <ShellIcon name="plus" />
                  <span>新建渠道</span>
                </>
              )}
            </button>
          ) : null}
        </div>

        <div className="rwb-sp-card">
          {isAutomationDisabled ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">外发通知未启用</span>
                <span className="rwb-sp-row-desc">当前服务关闭了自动化外发功能，暂不开放渠道配置。</span>
              </div>
            </div>
          ) : isTenantBlocked ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">当前账号无权修改渠道</span>
                <span className="rwb-sp-row-desc">多用户租户模式暂不允许独立修改外发渠道，请联系管理员。</span>
              </div>
            </div>
          ) : (
            <>
              {deliveryChannels.error ? (
                <div className="rwb-sp-substatus is-danger">
                  <span className="rwb-sp-dot is-danger" aria-hidden="true" />
                  <span>{deliveryChannels.error}</span>
                </div>
              ) : null}
              {channelFeedback ? (
                <div className={`rwb-sp-substatus ${channelFeedback.tone === 'success' ? 'is-live' : 'is-danger'}`}>
                  <span className={`rwb-sp-dot ${channelFeedback.tone === 'success' ? 'is-live' : 'is-danger'}`} aria-hidden="true" />
                  <span>{channelFeedback.text}</span>
                </div>
              ) : null}

              {deliveryChannels.items.length ? (
                <div role="list" aria-label="已配置通知渠道">
                  {deliveryChannels.items.map((item) => {
                    const meta = CHANNEL_KIND_META[item.kind] || CHANNEL_KIND_META.webhook;
                    const testResult = channelTestResults[item.id];
                    const isConfirmingDelete = confirmDeleteId === item.id;
                    const isTesting = testingChannelId === item.id;
                    const isDeleting = deletingChannelId === item.id;
                    return (
                      <div key={item.id} className="rwb-sp-ds-item" role="listitem">
                        <div className="rwb-sp-row">
                          <div className="rwb-sp-ds-left">
                            <span className={`rwb-sp-ds-avatar${meta.icon ? ' has-icon' : ` is-${meta.tone}`}`} aria-hidden="true">
                              {meta.icon ? (
                                <img src={meta.icon} alt="" className="rwb-sp-ds-avatar-img" loading="lazy" />
                              ) : (
                                <ShellIcon name={meta.svgIcon || 'send'} className="rwb-sp-ds-svg-icon" />
                              )}
                            </span>
                            <div className="rwb-sp-row-copy">
                              <span className="rwb-sp-row-title">{item.name}</span>
                              <span className="rwb-sp-row-desc">{meta.label} · 凭据已存本机凭据库</span>
                            </div>
                          </div>
                          <div className="rwb-sp-channel-actions">
                            <span className={`rwb-sp-status-pill ${item.enabled ? 'is-live' : ''}`}>
                              <span className={`rwb-sp-dot ${item.enabled ? 'is-live' : ''}`} aria-hidden="true" />
                              <span>{item.enabled ? '已启用' : '已停用'}</span>
                            </span>
                            <button
                              type="button"
                              className="rwb-sp-btn is-icon"
                              aria-label={isTesting ? '测试中…' : '测试连接'}
                              data-tooltip={isTesting ? '测试中…' : '测试连接'}
                              data-channel-test={item.id}
                              disabled={Boolean(testingChannelId) || isDeleting}
                              onClick={() => void handleTestChannel(item)}
                            >
                              <ShellIcon name={isTesting ? 'spinner' : 'share'} />
                            </button>
                            <button
                              type="button"
                              className="rwb-sp-btn is-icon"
                              aria-label="编辑"
                              data-tooltip="编辑"
                              data-channel-edit={item.id}
                              disabled={isTesting || isDeleting}
                              onClick={() => startEditChannel(item)}
                            >
                              <ShellIcon name="edit" />
                            </button>
                            {isConfirmingDelete ? (
                              <>
                                <button
                                  type="button"
                                  className="rwb-sp-btn is-danger-solid"
                                  data-channel-delete-confirm={item.id}
                                  disabled={isTesting || isDeleting}
                                  onClick={() => void handleConfirmDeleteChannel(item)}
                                >
                                  删除
                                </button>
                                <button
                                  type="button"
                                  className="rwb-sp-btn is-icon"
                                  aria-label="取消"
                                  data-tooltip="取消"
                                  data-channel-delete-cancel={item.id}
                                  disabled={isDeleting}
                                  onClick={() => setConfirmDeleteId(null)}
                                >
                                  <ShellIcon name="close" />
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                className="rwb-sp-btn is-icon is-danger"
                                aria-label="删除"
                                data-tooltip="删除"
                                data-channel-delete={item.id}
                                disabled={Boolean(deletingChannelId) || isTesting}
                                onClick={() => {
                                  setChannelFeedback(null);
                                  setConfirmDeleteId(item.id);
                                }}
                              >
                                <ShellIcon name="trash" />
                              </button>
                            )}
                          </div>
                        </div>
                        {testResult ? (
                          <div
                            className={`rwb-sp-substatus ${testResult.tone === 'success' ? 'is-live' : 'is-danger'}`}
                            data-channel-test-result={item.id}
                            data-tone={testResult.tone}
                            role={testResult.tone === 'danger' ? 'alert' : 'status'}
                          >
                            <span className={`rwb-sp-dot ${testResult.tone === 'success' ? 'is-live' : 'is-danger'}`} aria-hidden="true" />
                            <span>{testResult.text}</span>
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="rwb-sp-chip-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">暂未配置通知渠道</span>
                    <span className="rwb-sp-row-desc">选择一种渠道快速新建，用于推送研究简报与自动化告警。</span>
                  </div>
                  <div className="rwb-sp-channel-quick-bar">
                    {CHANNEL_KIND_OPTIONS.map(([kindId, kindLabel]) => {
                      const meta = CHANNEL_KIND_META[kindId] || CHANNEL_KIND_META.webhook;
                      return (
                        <button
                          key={kindId}
                          type="button"
                          className="rwb-sp-channel-quick-btn"
                          onClick={() => {
                            resetChannelEditor(false);
                            setChannelKind(kindId);
                            setEditorOpen(true);
                          }}
                        >
                          {meta.icon ? (
                            <img src={meta.icon} alt="" className="rwb-sp-channel-quick-icon" />
                          ) : (
                            <ShellIcon name={meta.svgIcon || 'send'} className="rwb-sp-channel-quick-icon" />
                          )}
                          <span>+ {kindLabel}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {!isAutomationDisabled && !isTenantBlocked && (editorOpen || editingId) ? (
        <div className="rwb-sp-group">
          <div className="rwb-sp-group-header">
            <h2 className="rwb-sp-group-title">{editingId ? '编辑通知渠道' : '新建通知渠道'}</h2>
          </div>
          <form className="rwb-sp-card" data-settings-delivery-channel-form="" onSubmit={handleChannelSubmit}>
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <label className="rwb-sp-row-title" htmlFor="dc-name">渠道名称</label>
                {channelFieldErrors.name ? (
                  <span className="rwb-sp-field-error">{channelFieldErrors.name}</span>
                ) : (
                  <span className="rwb-sp-row-desc">用于自动化任务中选择投递目标。</span>
                )}
              </div>
              <div className="rwb-sp-row-control">
                <input
                  id="dc-name"
                  name="name"
                  className="rwb-sp-secret-input"
                  value={channelName}
                  placeholder="例如：投研早报飞书群"
                  onChange={(e) => setChannelName(e.target.value)}
                />
              </div>
            </div>

            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">渠道类型</span>
                <span className="rwb-sp-row-desc">选择机器人、邮件或自定义 Webhook。</span>
              </div>
              <div className="rwb-sp-row-control">
                <SettingsSelect
                  id="dc-kind"
                  name="kind"
                  label="渠道类型"
                  value={channelKind}
                  options={CHANNEL_KIND_OPTIONS}
                  onChange={(val) => {
                    setChannelKind(val as DeliveryChannelItem['kind']);
                    setChannelFieldErrors({});
                  }}
                />
              </div>
            </div>

            {channelKind === 'smtp' ? (
              <>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-smtp-host">SMTP 服务器与端口</label>
                    {channelFieldErrors.smtp_host || channelFieldErrors.smtp_port ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.smtp_host || channelFieldErrors.smtp_port}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">例如 smtp.exmail.qq.com 与端口 587。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      id="dc-smtp-host"
                      name="smtp_host"
                      className="rwb-sp-compact-input"
                      value={smtpHost}
                      placeholder="smtp.example.com"
                      onChange={(e) => setSmtpHost(e.target.value)}
                    />
                    <input
                      name="smtp_port"
                      type="number"
                      className="rwb-sp-compact-input is-port"
                      value={smtpPort}
                      placeholder="587"
                      onChange={(e) => setSmtpPort(e.target.value)}
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-sender">发件人与登录账号</label>
                    {channelFieldErrors.sender || channelFieldErrors.smtp_username ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.sender || channelFieldErrors.smtp_username}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">登录账号可留空（默认同发件人）。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      id="dc-sender"
                      name="sender"
                      className="rwb-sp-compact-input"
                      value={sender}
                      placeholder="发件人邮箱"
                      onChange={(e) => setSender(e.target.value)}
                    />
                    <input
                      name="smtp_username"
                      className="rwb-sp-compact-input"
                      value={smtpUsername}
                      placeholder="SMTP 账号（可选）"
                      onChange={(e) => setSmtpUsername(e.target.value)}
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-recipients">收件人列表</label>
                    {channelFieldErrors.recipients ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.recipients}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">多个邮箱用英文逗号分隔，最多 32 个。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control">
                    <input
                      id="dc-recipients"
                      name="recipients"
                      className="rwb-sp-secret-input"
                      value={recipients}
                      placeholder="a@example.com, b@example.com"
                      onChange={(e) => setRecipients(e.target.value)}
                    />
                  </div>
                </div>
              </>
            ) : channelKind === 'feishu_app' ? (
              <>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-feishu-app-id">飞书应用 App ID</label>
                    {channelFieldErrors.app_id ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.app_id}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">飞书开放平台自建应用的 App ID（以 cli_ 开头）。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control">
                    <input
                      id="dc-feishu-app-id"
                      name="app_id"
                      className="rwb-sp-secret-input"
                      value={feishuAppId}
                      placeholder="cli_a1b2c3d4..."
                      onChange={(e) => setFeishuAppId(e.target.value)}
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-feishu-receive-id">接收人 ID 与类型</label>
                    {channelFieldErrors.receive_id ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.receive_id}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">个人单聊推荐使用 open_id（ou_ 开头），无需建群。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      id="dc-feishu-receive-id"
                      name="receive_id"
                      className="rwb-sp-compact-input"
                      value={feishuReceiveId}
                      placeholder="ou_..."
                      onChange={(e) => setFeishuReceiveId(e.target.value)}
                    />
                    <SettingsSelect
                      id="dc-feishu-receive-id-type"
                      name="receive_id_type"
                      label="接收者类型"
                      value={feishuReceiveIdType}
                      options={FEISHU_RECEIVE_ID_TYPE_OPTIONS}
                      onChange={(val) =>
                        setFeishuReceiveIdType(val as 'open_id' | 'user_id' | 'chat_id')
                      }
                    />
                  </div>
                </div>
              </>
            ) : (
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <label className="rwb-sp-row-title" htmlFor="dc-endpoint">Webhook 地址</label>
                  {channelFieldErrors.endpoint ? (
                    <span className="rwb-sp-field-error">{channelFieldErrors.endpoint}</span>
                  ) : (
                    <span className="rwb-sp-row-desc">支持 https:// 机器人地址或本机 127.0.0.1 调试地址。</span>
                  )}
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    id="dc-endpoint"
                    name="endpoint"
                    className="rwb-sp-secret-input"
                    value={endpoint}
                    placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                    onChange={(e) => setEndpoint(e.target.value)}
                  />
                </div>
              </div>
            )}

            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <label className="rwb-sp-row-title" htmlFor="dc-secret">
                  {channelKind === 'smtp'
                    ? 'SMTP 密码 / 授权码'
                    : channelKind === 'feishu_app'
                      ? '飞书应用 App Secret'
                      : '签名密钥'}
                </label>
                {channelFieldErrors.secret ? (
                  <span className="rwb-sp-field-error">{channelFieldErrors.secret}</span>
                ) : (
                  <span className="rwb-sp-row-desc">
                    {editingId
                      ? '留空保留原密钥，仅存本机凭据库。'
                      : channelKind === 'webhook' || channelKind === 'feishu_app'
                        ? '必填，仅存本机凭据库。'
                        : '可选，仅存本机凭据库。'}
                  </span>
                )}
              </div>
              <div className="rwb-sp-row-control">
                <input
                  id="dc-secret"
                  name="secret"
                  type="password"
                  autoComplete="new-password"
                  className="rwb-sp-secret-input"
                  value={secret}
                  placeholder={editingId ? '••••••••（留空不修改）' : '输入密码或签名密钥'}
                  onChange={(e) => setSecret(e.target.value)}
                />
              </div>
            </div>

            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">启用此渠道</span>
                <span className="rwb-sp-row-desc">关闭后定时简报将跳过该渠道。</span>
              </div>
              <div className="rwb-sp-row-control">
                <ToggleSwitch
                  id="dc-enabled"
                  label="启用此渠道"
                  checked={channelEnabled}
                  onChange={(e) => setChannelEnabled(e.target.checked)}
                />
              </div>
            </div>

            <div className="rwb-sp-form-footer">
              <div className="rwb-sp-subactions-left">
                <button
                  type="button"
                  className="rwb-sp-btn is-icon"
                  aria-label="取消"
                  data-tooltip="取消"
                  onClick={() => resetChannelEditor(true)}
                >
                  <ShellIcon name="close" />
                </button>
                <button
                  type="submit"
                  className="rwb-sp-btn is-icon is-primary"
                  aria-label={deliveryChannels.saving ? '保存中…' : editingId ? '保存修改' : '创建渠道'}
                  data-tooltip={deliveryChannels.saving ? '保存中…' : editingId ? '保存修改' : '创建渠道'}
                  disabled={deliveryChannels.saving}
                >
                  <ShellIcon name={deliveryChannels.saving ? 'spinner' : 'save'} />
                </button>
              </div>
            </div>
          </form>
        </div>
      ) : null}
    </div>
  );
}

interface ChartPresetRecord {
  id: string;
  name: string;
  config: ChartPreferencesData;
}

const CHART_PRESETS_STORAGE_KEY = 'rwb-chart-presets-v1';

function readStoredChartPresets(): ChartPresetRecord[] {
  try {
    const raw = globalThis.localStorage?.getItem(CHART_PRESETS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item) => item && typeof item.id === 'string' && typeof item.name === 'string' && item.config)
      .slice(0, 8)
      .map((item) => ({
        id: item.id,
        name: item.name.trim().slice(0, 20),
        config: normalizeChartPreferencesDraft(item.config),
      }))
      .filter((item) => item.name.length > 0);
  } catch {
    return [];
  }
}

function writeStoredChartPresets(presets: ChartPresetRecord[]): void {
  try {
    globalThis.localStorage?.setItem(CHART_PRESETS_STORAGE_KEY, JSON.stringify(presets.slice(0, 8)));
  } catch {
    // Ignore storage quota / privacy mode errors.
  }
}

export function ChartPreferencesTab({
  chartPreferences,
  onSaveChartPreferences,
}: {
  chartPreferences: SettingsWorkbenchProps['chartPreferences'];
  onSaveChartPreferences?: SettingsWorkbenchProps['onSaveChartPreferences'];
}) {
  const [chartDraft, setChartDraft] = useState<ChartPreferencesData>(() =>
    normalizeChartPreferencesDraft(chartPreferences.data),
  );
  const [numericTextDrafts, setNumericTextDrafts] = useState<Record<string, string>>({});
  const [chartFeedback, setChartFeedback] = useState<{ tone: 'danger'; text: string } | null>(null);
  const [activeIndicatorId, setActiveIndicatorId] = useState<string>('macd');
  const [customPresets, setCustomPresets] = useState<ChartPresetRecord[]>(readStoredChartPresets);
  const [editingPresetId, setEditingPresetId] = useState<string | null>(null);
  const [addingPreset, setAddingPreset] = useState(false);
  const [presetNameDraft, setPresetNameDraft] = useState('');
  const saveTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current !== null) window.clearTimeout(saveTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (chartPreferences.data) {
      setChartDraft(normalizeChartPreferencesDraft(chartPreferences.data));
      setNumericTextDrafts({});
    }
  }, [chartPreferences.data]);

  const commitChartPrefs = async (nextDraft: ChartPreferencesData) => {
    const error = validateChartDraft(nextDraft);
    if (error) {
      setChartFeedback({ tone: 'danger', text: error });
      return;
    }
    setChartFeedback(null);
    const result = await onSaveChartPreferences?.({
      panels: nextDraft.panels,
      favorites: nextDraft.favorites,
      indicator_settings: nextDraft.indicator_settings,
      chip_settings: nextDraft.chip_settings,
    });
    if (!result?.ok) {
      setChartFeedback({ tone: 'danger', text: result?.error || '保存图表偏好失败。' });
    }
  };

  const scheduleChartSave = (nextDraft: ChartPreferencesData, delayMs = 0) => {
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    if (delayMs <= 0) {
      void commitChartPrefs(nextDraft);
      return;
    }
    saveTimerRef.current = window.setTimeout(() => {
      saveTimerRef.current = null;
      void commitChartPrefs(nextDraft);
    }, delayMs);
  };

  const updateChartDraft = (updater: (prev: ChartPreferencesData) => ChartPreferencesData, delayMs = 0) => {
    setChartDraft((prev) => {
      const next = updater(prev);
      scheduleChartSave(next, delayMs);
      return next;
    });
  };

  const toggleChartIndicator = (listKey: 'panels' | 'favorites', id: string) => {
    setChartFeedback(null);
    updateChartDraft((prev) => {
      const exists = prev[listKey].includes(id);
      const next = exists ? prev[listKey].filter((item) => item !== id) : [...prev[listKey], id];
      return { ...prev, [listKey]: next };
    }, 0);
  };

  const numericInputValue = (draftKey: string, current: number) =>
    Object.hasOwn(numericTextDrafts, draftKey) ? numericTextDrafts[draftKey] : String(current);

  const handleIndicatorInputChange = (id: string, key: string, raw: string) => {
    const draftKey = `ind:${id}.${key}`;
    setChartFeedback(null);
    setNumericTextDrafts((prev) => ({ ...prev, [draftKey]: raw }));
    if (raw.trim() === '') return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    updateChartDraft(
      (prev) => ({
        ...prev,
        indicator_settings: {
          ...prev.indicator_settings,
          [id]: { ...(prev.indicator_settings[id] || {}), [key]: parsed },
        },
      }),
      400,
    );
  };

  const handleChipNumericChange = (
    chipKey: 'decay' | 'overlayDays' | 'ageShort' | 'ageMiddle' | 'ageLong',
    raw: string,
  ) => {
    const draftKey = `chip:${chipKey}`;
    setChartFeedback(null);
    setNumericTextDrafts((prev) => ({ ...prev, [draftKey]: raw }));
    if (raw.trim() === '') return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    updateChartDraft(
      (prev) => ({
        ...prev,
        chip_settings: { ...prev.chip_settings, [chipKey]: parsed },
      }),
      400,
    );
  };

  const handleNumericInputBlur = (draftKey: string) => {
    setNumericTextDrafts((prev) => {
      if (!Object.hasOwn(prev, draftKey)) return prev;
      const raw = prev[draftKey];
      if (raw.trim() === '' || !Number.isFinite(Number(raw))) return prev;
      const next = { ...prev };
      delete next[draftKey];
      return next;
    });
  };

  const validateChartDraft = (draft: ChartPreferencesData): string => {
    const ind = draft.indicator_settings;
    for (const def of INDICATOR_DEFS) {
      for (const field of def.fields) {
        const val = ind[def.id]?.[field.key];
        if (!Number.isFinite(val) || val < field.min || val > field.max || (field.integer && !Number.isInteger(val))) {
          return `${def.name} · ${field.label} 参数须在 ${field.min}–${field.max} 之间${field.integer ? '（整数）' : ''}`;
        }
      }
    }
    if (ind.volume.short >= ind.volume.long) return '成交量短期周期必须小于长期周期';
    if (ind.wr.short >= ind.wr.long) return 'W&R 短期周期必须小于长期周期';
    if (ind.macd.fast >= ind.macd.slow) return 'MACD 快线周期必须小于慢线周期';
    if (!(ind.bias.short < ind.bias.middle && ind.bias.middle < ind.bias.long)) {
      return 'BIAS 周期必须满足 短 < 中 < 长';
    }
    if (!(ind.rsi.short < ind.rsi.middle && ind.rsi.middle < ind.rsi.long)) {
      return 'RSI 周期必须满足 短 < 中 < 长';
    }
    if (ind.sar.step > ind.sar.maximum) return 'SAR 步长不能超过极值';
    const c = draft.chip_settings;
    if (!Number.isFinite(c.ageShort) || !Number.isFinite(c.ageMiddle) || !Number.isFinite(c.ageLong) || !(c.ageShort < c.ageMiddle && c.ageMiddle < c.ageLong)) {
      return '筹码峰时间分段必须满足 短线 < 中线 < 长线';
    }
    if (!Number.isFinite(c.decay) || c.decay < 0 || c.decay > 10) return '筹码衰减系数必须在 0–10 之间';
    if (!Number.isFinite(c.overlayDays) || c.overlayDays < 1 || c.overlayDays > 10000 || !Number.isInteger(c.overlayDays)) {
      return '叠加天数必须为 1–10000 整数';
    }
    return '';
  };

  const handleSaveChartPrefs = async (event: FormEvent) => {
    event.preventDefault();
    const hasIncompleteNumeric = Object.values(numericTextDrafts).some(
      (val) => val.trim() === '' || !Number.isFinite(Number(val)),
    );
    if (hasIncompleteNumeric) {
      setChartFeedback({ tone: 'danger', text: '请填写完整的指标与筹码数值参数' });
      return;
    }
    await commitChartPrefs(chartDraft);
  };

  const defaultChartSnapshot = normalizeChartPreferencesDraft(null);
  const currentDraftKey = JSON.stringify(chartDraft);
  const isChartCustomized = currentDraftKey !== JSON.stringify(defaultChartSnapshot);
  const activePresetId = !isChartCustomized
    ? 'default'
    : customPresets.find((p) => JSON.stringify(p.config) === currentDraftKey)?.id || '';

  const saveCurrentAsPreset = () => {
    const trimmed = presetNameDraft.trim().slice(0, 20);
    if (!trimmed) return;
    const error = validateChartDraft(chartDraft);
    if (error) {
      setChartFeedback({ tone: 'danger', text: error });
      return;
    }
    const snapshot = normalizeChartPreferencesDraft(chartDraft);
    const existing = customPresets.find((p) => p.name === trimmed);
    const targetId = existing ? existing.id : `preset-${Date.now()}`;
    const nextPresets = existing
      ? customPresets.map((p) => (p.id === existing.id ? { ...p, config: snapshot } : p))
      : [...customPresets, { id: targetId, name: trimmed, config: snapshot }].slice(0, 8);
    setCustomPresets(nextPresets);
    writeStoredChartPresets(nextPresets);
    setEditingPresetId(targetId);
    setPresetNameDraft('');
    setAddingPreset(false);
    setChartFeedback(null);
  };

  const selectedCustomPreset =
    customPresets.find(
      (p) => p.id === (activePresetId && activePresetId !== 'default' ? activePresetId : editingPresetId),
    ) || null;
  const effectivePresetId = selectedCustomPreset ? selectedCustomPreset.id : 'default';
  const presetDirty = Boolean(selectedCustomPreset && activePresetId !== selectedCustomPreset.id);

  const updateSelectedPreset = () => {
    if (!selectedCustomPreset) return;
    const snapshot = normalizeChartPreferencesDraft(chartDraft);
    const nextPresets = customPresets.map((p) =>
      p.id === selectedCustomPreset.id ? { ...p, config: snapshot } : p,
    );
    setCustomPresets(nextPresets);
    writeStoredChartPresets(nextPresets);
    setChartFeedback(null);
  };

  const applyPresetConfig = (config: ChartPreferencesData, presetId: string | null = null) => {
    const normalized = normalizeChartPreferencesDraft(config);
    setEditingPresetId(presetId);
    setChartDraft(normalized);
    setNumericTextDrafts({});
    setChartFeedback(null);
    scheduleChartSave(normalized, 0);
  };

  const deleteCustomPreset = (presetId: string) => {
    const nextPresets = customPresets.filter((p) => p.id !== presetId);
    if (editingPresetId === presetId) setEditingPresetId(null);
    setCustomPresets(nextPresets);
    writeStoredChartPresets(nextPresets);
  };

  if (chartPreferences.loading && !chartPreferences.data) {
    return (
      <div className="rwb-settings-stack">
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <span className="rwb-sp-row-desc">正在读取图表默认偏好…</span>
          </div>
        </div>
      </div>
    );
  }

  return (
    <form className="rwb-settings-stack" data-chart-preferences-form="" onSubmit={handleSaveChartPrefs}>
      {chartPreferences.error ? (
        <div className="rwb-sp-card">
          <div className="rwb-sp-substatus is-danger">
            <span className="rwb-sp-dot is-danger" aria-hidden="true" />
            <span>{chartPreferences.error}</span>
          </div>
        </div>
      ) : null}

      {chartFeedback ? (
        <div className="rwb-sp-card">
          <div className="rwb-sp-substatus is-danger">
            <span className="rwb-sp-dot is-danger" aria-hidden="true" />
            <span>{chartFeedback.text}</span>
          </div>
        </div>
      ) : null}

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">配置方案</h2>
          <button
            type="button"
            className="rwb-sp-reset-all-btn"
            disabled={chartPreferences.saving || !isChartCustomized}
            onClick={() => applyPresetConfig(defaultChartSnapshot)}
          >
            <ShellIcon name="undo" className="rwb-sp-inline-reset-icon" />
            <span>恢复默认图表偏好</span>
          </button>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-preset-row">
            <div className="rwb-sp-preset-list" role="group" aria-label="图表配置方案">
              <div className={`rwb-sp-preset-pill${effectivePresetId === 'default' ? ' is-active' : ''}`}>
                <button
                  type="button"
                  className="rwb-sp-preset-select"
                  aria-pressed={effectivePresetId === 'default'}
                  onClick={() => applyPresetConfig(defaultChartSnapshot)}
                >
                  默认配置
                </button>
              </div>
              {customPresets.map((preset) => (
                <div
                  key={preset.id}
                  className={`rwb-sp-preset-pill${effectivePresetId === preset.id ? ' is-active' : ''}`}
                >
                  <button
                    type="button"
                    className="rwb-sp-preset-select"
                    aria-pressed={effectivePresetId === preset.id}
                    onClick={() => applyPresetConfig(preset.config, preset.id)}
                  >
                    {preset.name}
                  </button>
                  <button
                    type="button"
                    className="rwb-sp-preset-del"
                    aria-label={`删除方案 ${preset.name}`}
                    title="删除方案"
                    onClick={() => deleteCustomPreset(preset.id)}
                  >
                    <ShellIcon name="close" />
                  </button>
                </div>
              ))}
            </div>

            {addingPreset ? (
              <div className="rwb-sp-preset-create">
                <input
                  type="text"
                  className="rwb-sp-preset-input"
                  value={presetNameDraft}
                  placeholder="输入方案名称…"
                  maxLength={20}
                  autoFocus
                  onChange={(e) => setPresetNameDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      saveCurrentAsPreset();
                    } else if (e.key === 'Escape') {
                      setAddingPreset(false);
                      setPresetNameDraft('');
                    }
                  }}
                />
                <button
                  type="button"
                  className="rwb-sp-btn is-primary is-icon"
                  aria-label="保存"
                  data-tooltip="保存"
                  disabled={!presetNameDraft.trim()}
                  onClick={saveCurrentAsPreset}
                >
                  <ShellIcon name="save" />
                </button>
                <button
                  type="button"
                  className="rwb-sp-btn is-icon"
                  aria-label="取消"
                  data-tooltip="取消"
                  onClick={() => {
                    setAddingPreset(false);
                    setPresetNameDraft('');
                  }}
                >
                  <ShellIcon name="close" />
                </button>
              </div>
            ) : (
              <div className="rwb-sp-channel-actions">
                {presetDirty && selectedCustomPreset ? (
                  <button
                    type="button"
                    className="rwb-sp-btn is-primary"
                    onClick={updateSelectedPreset}
                  >
                    <ShellIcon name="save" />
                    <span>更新「{selectedCustomPreset.name}」</span>
                  </button>
                ) : null}
                {customPresets.length < 8 ? (
                  <button
                    type="button"
                    className="rwb-sp-btn is-primary"
                    onClick={() => setAddingPreset(true)}
                  >
                    <ShellIcon name="plus" />
                    <span>存为新方案</span>
                  </button>
                ) : null}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">技术指标</h2>
          <div className="rwb-sp-ind-legend" aria-hidden="true">
            <span className="rwb-sp-ind-legend-item">
              <ShellIcon name="check" className="rwb-sp-ind-check" />
              <span>默认展开副图</span>
            </span>
          </div>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-chip-row">
            {(() => {
              const favoriteDefs = INDICATOR_DEFS.filter((def) => chartDraft.favorites.includes(def.id));
              const otherDefs = INDICATOR_DEFS.filter((def) => !chartDraft.favorites.includes(def.id));
              const renderChip = (def: (typeof INDICATOR_DEFS)[number], isFavorite: boolean) => {
                const active = activeIndicatorId === def.id;
                const inPanels = chartDraft.panels.includes(def.id);
                return (
                  <button
                    key={def.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    aria-label={inPanels ? `${def.name}（默认展开副图）` : def.name}
                    className={`rwb-sp-chip-toggle rwb-sp-ind-chip${isFavorite ? ' is-fav' : ' is-other'}${active ? ' is-checked' : ''}`}
                    onClick={() => setActiveIndicatorId(def.id)}
                  >
                    {inPanels ? <ShellIcon name="check" className="rwb-sp-ind-check" /> : null}
                    <span>{def.name}</span>
                  </button>
                );
              };
              return (
                <div className="rwb-sp-ind-groups" role="tablist" aria-label="选择要配置的技术指标">
                  {favoriteDefs.length > 0 ? (
                    <div className="rwb-sp-ind-group-row">
                      <span className="rwb-sp-ind-group-label">常用</span>
                      <div className="rwb-sp-chip-grid">
                        {favoriteDefs.map((def) => renderChip(def, true))}
                      </div>
                    </div>
                  ) : null}
                  {otherDefs.length > 0 ? (
                    <div className="rwb-sp-ind-group-row">
                      <span className="rwb-sp-ind-group-label">其他</span>
                      <div className="rwb-sp-chip-grid">
                        {otherDefs.map((def) => renderChip(def, false))}
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            })()}
          </div>

          {(() => {
            const activeDef = INDICATOR_DEFS.find((d) => d.id === activeIndicatorId) || INDICATOR_DEFS[0];
            const inPanels = chartDraft.panels.includes(activeDef.id);
            const defaultInPanels = defaultChartSnapshot.panels.includes(activeDef.id);
            const inFavorites = chartDraft.favorites.includes(activeDef.id);
            const defaultInFavorites = defaultChartSnapshot.favorites.includes(activeDef.id);
            const activeModified = activeDef.fields.some(
              (f) => (chartDraft.indicator_settings[activeDef.id]?.[f.key] ?? f.def) !== f.def,
            );
            return (
              <div className="rwb-sp-ind-detail-panel">
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <div className="rwb-sp-title-with-reset">
                      <span className="rwb-sp-row-title">{activeDef.name} · 默认展开副图</span>
                      <FieldResetButton
                        visible={inPanels !== defaultInPanels}
                        label={`${activeDef.name} 默认展开`}
                        onClick={() => toggleChartIndicator('panels', activeDef.id)}
                      />
                    </div>
                    <span className="rwb-sp-row-desc">打开个股或指数 K 线时自动展开此副图。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      id={`chart-panel-${activeDef.id}`}
                      data-chart-panel={activeDef.id}
                      label={`${activeDef.name} 默认展开副图`}
                      checked={inPanels}
                      onChange={() => toggleChartIndicator('panels', activeDef.id)}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <div className="rwb-sp-title-with-reset">
                      <span className="rwb-sp-row-title">{activeDef.name} · 加入常用收藏</span>
                      <FieldResetButton
                        visible={inFavorites !== defaultInFavorites}
                        label={`${activeDef.name} 常用收藏`}
                        onClick={() => toggleChartIndicator('favorites', activeDef.id)}
                      />
                    </div>
                    <span className="rwb-sp-row-desc">固定显示在图表工具栏快捷切换区。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      id={`chart-fav-${activeDef.id}`}
                      data-chart-favorite={activeDef.id}
                      label={`${activeDef.name} 加入常用收藏`}
                      checked={inFavorites}
                      onChange={() => toggleChartIndicator('favorites', activeDef.id)}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <div className="rwb-sp-title-with-reset">
                      <span className="rwb-sp-row-title">{activeDef.name} · 计算参数</span>
                      <FieldResetButton
                        visible={activeModified}
                        label={`${activeDef.name} 参数`}
                        onClick={() => {
                          const defaults = Object.fromEntries(activeDef.fields.map((f) => [f.key, f.def]));
                          setNumericTextDrafts((prev) => {
                            const next = { ...prev };
                            for (const f of activeDef.fields) delete next[`ind:${activeDef.id}.${f.key}`];
                            return next;
                          });
                          updateChartDraft(
                            (prev) => ({
                              ...prev,
                              indicator_settings: { ...prev.indicator_settings, [activeDef.id]: defaults },
                            }),
                            0,
                          );
                        }}
                      />
                    </div>
                    <span className="rwb-sp-row-desc">修改后自动保存，默认周期随时可一键还原。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <div className="rwb-sp-indicator-fields">
                      {activeDef.fields.map((field) => {
                        const draftKey = `ind:${activeDef.id}.${field.key}`;
                        return (
                          <label key={field.key} className="rwb-sp-mini-num">
                            <span>{field.label}</span>
                            <input
                              type="number"
                              data-indicator-param={`${activeDef.id}.${field.key}`}
                              min={field.min}
                              max={field.max}
                              step={field.step}
                              value={numericInputValue(
                                draftKey,
                                chartDraft.indicator_settings[activeDef.id]?.[field.key] ?? field.def,
                              )}
                              onChange={(e) => handleIndicatorInputChange(activeDef.id, field.key, e.target.value)}
                              onBlur={() => handleNumericInputBlur(draftKey)}
                            />
                          </label>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>
            );
          })()}
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">筹码分布</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">分布核算法</span>
                <FieldResetButton
                  visible={chartDraft.chip_settings.algorithm !== defaultChartSnapshot.chip_settings.algorithm}
                  label="分布核算法"
                  onClick={() =>
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: { ...prev.chip_settings, algorithm: defaultChartSnapshot.chip_settings.algorithm },
                      }),
                      0,
                    )
                  }
                />
              </div>
              <span className="rwb-sp-row-desc">估算单日成交筹码的价格分布形态。</span>
            </div>
            <div className="rwb-sp-row-control">
              <div className="rwb-sp-seg-group" role="radiogroup" aria-label="分布核算法">
                {CHIP_ALGO_OPTIONS.map(([val, label]) => {
                  const active = chartDraft.chip_settings.algorithm === val;
                  return (
                    <button
                      key={val}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      className={`rwb-sp-seg-btn${active ? ' is-active' : ''}`}
                      onClick={() =>
                        updateChartDraft(
                          (prev) => ({
                            ...prev,
                            chip_settings: { ...prev.chip_settings, algorithm: val },
                          }),
                          0,
                        )
                      }
                    >
                      {label}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">默认在 K 线主图叠加筹码</span>
                <FieldResetButton
                  visible={chartDraft.chip_settings.overlayEnabled !== defaultChartSnapshot.chip_settings.overlayEnabled}
                  label="默认在 K 线主图叠加筹码"
                  onClick={() =>
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: { ...prev.chip_settings, overlayEnabled: defaultChartSnapshot.chip_settings.overlayEnabled },
                      }),
                      0,
                    )
                  }
                />
              </div>
              <span className="rwb-sp-row-desc">打开行情图时自动开启筹码峰叠加层。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="chip-overlay-enabled"
                label="默认在 K 线主图叠加筹码"
                checked={chartDraft.chip_settings.overlayEnabled}
                onChange={(e) =>
                  updateChartDraft(
                    (prev) => ({
                      ...prev,
                      chip_settings: { ...prev.chip_settings, overlayEnabled: e.target.checked },
                    }),
                    0,
                  )
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">显示筹码主峰价格线</span>
                <FieldResetButton
                  visible={chartDraft.chip_settings.showPeak !== defaultChartSnapshot.chip_settings.showPeak}
                  label="显示筹码主峰价格线"
                  onClick={() =>
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: { ...prev.chip_settings, showPeak: defaultChartSnapshot.chip_settings.showPeak },
                      }),
                      0,
                    )
                  }
                />
              </div>
              <span className="rwb-sp-row-desc">在右侧筹码图高亮最密集持仓成本位。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="chip-show-peak"
                label="显示筹码主峰价格线"
                checked={chartDraft.chip_settings.showPeak}
                onChange={(e) =>
                  updateChartDraft(
                    (prev) => ({
                      ...prev,
                      chip_settings: { ...prev.chip_settings, showPeak: e.target.checked },
                    }),
                    0,
                  )
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">衰减系数与回溯天数</span>
                <FieldResetButton
                  visible={
                    chartDraft.chip_settings.decay !== defaultChartSnapshot.chip_settings.decay ||
                    chartDraft.chip_settings.overlayDays !== defaultChartSnapshot.chip_settings.overlayDays
                  }
                  label="衰减系数与回溯天数"
                  onClick={() => {
                    setNumericTextDrafts((prev) => {
                      const next = { ...prev };
                      delete next['chip:decay'];
                      delete next['chip:overlayDays'];
                      return next;
                    });
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: {
                          ...prev.chip_settings,
                          decay: defaultChartSnapshot.chip_settings.decay,
                          overlayDays: defaultChartSnapshot.chip_settings.overlayDays,
                        },
                      }),
                      0,
                    );
                  }}
                />
              </div>
              <span className="rwb-sp-row-desc">换手衰减（0–10）与主图叠加回溯天数。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <label className="rwb-sp-mini-num">
                <span>衰减</span>
                <input
                  name="chip_decay"
                  type="number"
                  min={0}
                  max={10}
                  step={0.1}
                  value={numericInputValue('chip:decay', chartDraft.chip_settings.decay)}
                  onChange={(e) => handleChipNumericChange('decay', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:decay')}
                />
              </label>
              <label className="rwb-sp-mini-num">
                <span>回溯</span>
                <input
                  name="chip_overlay_days"
                  type="number"
                  min={1}
                  max={10000}
                  step={1}
                  value={numericInputValue('chip:overlayDays', chartDraft.chip_settings.overlayDays)}
                  onChange={(e) => handleChipNumericChange('overlayDays', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:overlayDays')}
                />
              </label>
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">筹码周期分段（天）</span>
                <FieldResetButton
                  visible={
                    chartDraft.chip_settings.ageShort !== defaultChartSnapshot.chip_settings.ageShort ||
                    chartDraft.chip_settings.ageMiddle !== defaultChartSnapshot.chip_settings.ageMiddle ||
                    chartDraft.chip_settings.ageLong !== defaultChartSnapshot.chip_settings.ageLong
                  }
                  label="筹码周期分段"
                  onClick={() => {
                    setNumericTextDrafts((prev) => {
                      const next = { ...prev };
                      delete next['chip:ageShort'];
                      delete next['chip:ageMiddle'];
                      delete next['chip:ageLong'];
                      return next;
                    });
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: {
                          ...prev.chip_settings,
                          ageShort: defaultChartSnapshot.chip_settings.ageShort,
                          ageMiddle: defaultChartSnapshot.chip_settings.ageMiddle,
                          ageLong: defaultChartSnapshot.chip_settings.ageLong,
                        },
                      }),
                      0,
                    );
                  }}
                />
              </div>
              <span className="rwb-sp-row-desc">短线 &lt; 中线 &lt; 长线天数上限。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <label className="rwb-sp-mini-num">
                <span>短</span>
                <input
                  name="chip_age_short"
                  type="number"
                  min={1}
                  max={9998}
                  step={1}
                  value={numericInputValue('chip:ageShort', chartDraft.chip_settings.ageShort)}
                  onChange={(e) => handleChipNumericChange('ageShort', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:ageShort')}
                />
              </label>
              <label className="rwb-sp-mini-num">
                <span>中</span>
                <input
                  name="chip_age_middle"
                  type="number"
                  min={2}
                  max={9999}
                  step={1}
                  value={numericInputValue('chip:ageMiddle', chartDraft.chip_settings.ageMiddle)}
                  onChange={(e) => handleChipNumericChange('ageMiddle', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:ageMiddle')}
                />
              </label>
              <label className="rwb-sp-mini-num">
                <span>长</span>
                <input
                  name="chip_age_long"
                  type="number"
                  min={3}
                  max={10000}
                  step={1}
                  value={numericInputValue('chip:ageLong', chartDraft.chip_settings.ageLong)}
                  onChange={(e) => handleChipNumericChange('ageLong', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:ageLong')}
                />
              </label>
            </div>
          </div>

          <div className="rwb-sp-chip-row">
            <div className="rwb-sp-title-with-reset">
              <span className="rwb-sp-row-title">显示筹码分段</span>
              <FieldResetButton
                visible={
                  JSON.stringify(chartDraft.chip_settings.visibleAges) !==
                  JSON.stringify(defaultChartSnapshot.chip_settings.visibleAges)
                }
                label="显示筹码分段"
                onClick={() =>
                  updateChartDraft(
                    (prev) => ({
                      ...prev,
                      chip_settings: {
                        ...prev.chip_settings,
                        visibleAges: [...defaultChartSnapshot.chip_settings.visibleAges],
                      },
                    }),
                    0,
                  )
                }
              />
            </div>
            <div className="rwb-sp-chip-grid">
              {CHIP_AGE_LABELS.map(([ageId, ageLabel]) => {
                const checked = chartDraft.chip_settings.visibleAges.includes(ageId);
                return (
                  <label key={ageId} className={`rwb-sp-chip-toggle${checked ? ' is-checked' : ''}`}>
                    <input
                      type="checkbox"
                      data-chip-age={ageId}
                      checked={checked}
                      onChange={() =>
                        updateChartDraft(
                          (prev) => {
                            const exists = prev.chip_settings.visibleAges.includes(ageId);
                            const nextAges = exists
                              ? prev.chip_settings.visibleAges.filter((a) => a !== ageId)
                              : [...prev.chip_settings.visibleAges, ageId];
                            return {
                              ...prev,
                              chip_settings: { ...prev.chip_settings, visibleAges: nextAges },
                            };
                          },
                          0,
                        )
                      }
                    />
                    <span>{ageLabel}</span>
                  </label>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </form>
  );
}

