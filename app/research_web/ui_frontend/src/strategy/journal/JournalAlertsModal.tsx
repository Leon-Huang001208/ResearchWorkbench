import { useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
  type Tone,
} from '../../components';
import { ShellIcon } from '../../icons';
import { SafeMarkdown, sanitizeHref } from '../../workspace-utils';
import type { AlertCounts, AlertPreviewState, AnyRow } from './types';

export interface JournalAlertsModalProps {
  open: boolean;
  alertsLoading: boolean;
  pushingAlerts: boolean;
  alerts: any | null;
  alertItems: AnyRow[];
  alertCounts: AlertCounts;
  onClose: () => void;
  onOpenAsset?: (symbol: string) => void;
  onPushAlerts?: (payload: {
    channel_id?: string | null;
    min_severity: 'critical' | 'warning' | 'info';
    dry_run: boolean;
  }) => Promise<any> | void;
}

export function JournalAlertsModal({
  open,
  alertsLoading,
  pushingAlerts,
  alerts,
  alertItems,
  alertCounts,
  onClose,
  onOpenAsset,
  onPushAlerts,
}: JournalAlertsModalProps) {
  const [minSeverity, setMinSeverity] = useState<'critical' | 'warning' | 'info'>('warning');
  const [selectedChannelId, setSelectedChannelId] = useState('');
  const [alertPreview, setAlertPreview] = useState<AlertPreviewState | null>(null);
  const [pushFeedback, setPushFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const [localPushBusy, setLocalPushBusy] = useState(false);

  const alertChannels: AnyRow[] = useMemo(
    () => (Array.isArray(alerts?.channels) ? alerts.channels : []),
    [alerts?.channels],
  );
  const enabledAlertChannels = useMemo(
    () => alertChannels.filter((c) => c && c.enabled !== false),
    [alertChannels],
  );

  useEffect(() => {
    if (open) {
      setPushFeedback(null);
    }
  }, [open]);

  useEffect(() => {
    if (!enabledAlertChannels.length) {
      setSelectedChannelId('');
      return;
    }
    if (!selectedChannelId || !enabledAlertChannels.some((c) => String(c.id) === selectedChannelId)) {
      setSelectedChannelId(String(enabledAlertChannels[0].id || ''));
    }
  }, [enabledAlertChannels, selectedChannelId]);

  const filteredAlerts = useMemo(() => {
    const rank: Record<string, number> = { critical: 3, warning: 2, info: 1 };
    const threshold = rank[minSeverity] ?? 2;
    return alertItems.filter((item) => (rank[String(item?.severity || 'info')] ?? 1) >= threshold);
  }, [alertItems, minSeverity]);

  const handleAlertsPushAction = async (dryRun: boolean) => {
    if (!onPushAlerts) return;
    setLocalPushBusy(true);
    setPushFeedback(null);
    try {
      const res = await onPushAlerts({
        ...(selectedChannelId ? { channel_id: selectedChannelId } : {}),
        min_severity: minSeverity,
        dry_run: dryRun,
      });
      if (dryRun) {
        setAlertPreview({
          title: String(res?.title || '风控预警通知预览'),
          markdown: String(res?.markdown || '当前筛选级别下暂无可推送预警。'),
          alert_count: typeof res?.alert_count === 'number' ? res.alert_count : filteredAlerts.length,
        });
      } else if (res?.pushed === true) {
        const msg = `已推送风控预警通知（共 ${res?.alert_count ?? filteredAlerts.length} 条）`;
        setPushFeedback({ tone: 'success', text: msg });
        notifyToast(msg, { tone: 'success' });
      } else {
        const isUnconfigured = res?.reason === 'channel_not_configured';
        const msg = String(
          res?.message ||
            (isUnconfigured
              ? '尚未配置可用的通知推送通道，请前往设置页完成配置。'
              : `推送未完成（${res?.reason || 'unknown'}）`),
        );
        setPushFeedback({ tone: 'warning', text: msg });
        notifyToast(msg, { tone: 'warning' });
      }
    } catch (err: any) {
      const msg = String(err?.message || (dryRun ? '预览预警卡片失败' : '推送预警通知失败'));
      setPushFeedback({ tone: 'danger', text: msg });
      notifyToast(msg, { tone: 'error' });
    } finally {
      setLocalPushBusy(false);
    }
  };

  return (
    <GlassModal
      title="风控预警 & 通知推送"
      open={open}
      size="lg"
      onClose={onClose}
    >
      <div className="rwb-strat-tier" data-journal-alerts-modal="">
        <div className="rwb-strat-toolbar">
          <div className="rwb-strat-pill-row">
            <Badge tone={alertCounts.critical > 0 ? 'danger' : 'neutral'} size="sm">
              严重 <span className="rwb-strat-num">{alertCounts.critical}</span>
            </Badge>
            <Badge tone={alertCounts.warning > 0 ? 'warning' : 'neutral'} size="sm">
              警告 <span className="rwb-strat-num">{alertCounts.warning}</span>
            </Badge>
            <Badge tone="neutral" size="sm">
              提示 <span className="rwb-strat-num">{alertCounts.info}</span>
            </Badge>
            {alerts?.as_of_date ? (
              <span className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
                基准日 {alerts.as_of_date}
              </span>
            ) : null}
          </div>
          <SegmentedControl
            label="预警最低严重级别"
            hideLegend
            size="sm"
            value={minSeverity}
            options={[
              { value: 'critical', label: '仅严重' },
              { value: 'warning', label: '警告及以上' },
              { value: 'info', label: '全部预警' },
            ]}
            onChange={(next) => {
              setMinSeverity(next as 'critical' | 'warning' | 'info');
              setAlertPreview(null);
            }}
          />
        </div>

        {alertsLoading && !alerts ? (
          <StateView variant="loading" layout="feed" title="正在扫描持仓止损、排雷与土壤切换预警" />
        ) : filteredAlerts.length > 0 ? (
          <div className="rwb-strat-alerts-list" role="list" aria-label="实时风控预警列表">
            {filteredAlerts.map((item, idx) => {
              const sev = String(item.severity || 'info');
              const sevTone: Tone = sev === 'critical' ? 'danger' : sev === 'warning' ? 'warning' : 'neutral';
              const sevLabel = sev === 'critical' ? '严重' : sev === 'warning' ? '警告' : '提示';
              const safeActionHref = sanitizeHref(item.action_href);
              return (
                <article
                  key={String(item.id || idx)}
                  className="rwb-strat-alert-row"
                  role="listitem"
                  data-alert-severity={sev}
                >
                  <div className="rwb-strat-alert-head">
                    <div className="rwb-strat-pill-row">
                      <Badge tone={sevTone} size="sm">{sevLabel}</Badge>
                      <strong>{item.title || item.kind || '风控预警'}</strong>
                    </div>
                    <div className="rwb-strat-pill-row">
                      {item.symbol && onOpenAsset ? (
                        <button
                          type="button"
                          className="rwb-strat-sym-btn rwb-strat-num"
                          onClick={() => {
                            onClose();
                            onOpenAsset(String(item.symbol));
                          }}
                        >
                          {item.symbol}
                        </button>
                      ) : item.symbol ? (
                        <span className="rwb-strat-muted rwb-strat-num">{item.symbol}</span>
                      ) : null}
                      {safeActionHref ? (
                        <a
                          className="rwb-strat-inline-link"
                          href={safeActionHref}
                          onClick={onClose}
                        >
                          查看 →
                        </a>
                      ) : null}
                    </div>
                  </div>
                  {item.detail ? <p className="rwb-strat-alert-detail">{item.detail}</p> : null}
                  {item.trade_date ? (
                    <div className="rwb-strat-alert-meta rwb-strat-num">触发日期 {item.trade_date}</div>
                  ) : null}
                </article>
              );
            })}
          </div>
        ) : (
          <div className="rwb-strat-hint-row">
            <span>当前筛选级别下暂无触发的风控预警，持仓纪律良好。</span>
          </div>
        )}

        {/* Channel Selector & Actions */}
        <div className="rwb-strat-alert-push-box">
          {enabledAlertChannels.length > 0 ? (
            <Field label="通知推送通道">
              {(attrs) => (
                <Select
                  {...attrs}
                  aria-label="通知推送通道"
                  value={selectedChannelId}
                  onChange={(e) => setSelectedChannelId(e.target.value)}
                >
                  {enabledAlertChannels.map((ch) => (
                    <option key={String(ch.id)} value={String(ch.id)}>
                      {ch.name || ch.id}{ch.kind ? ` (${ch.kind})` : ''}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          ) : (
            <StatusBanner
              tone="warning"
              title="尚未配置可用的通知推送通道"
              actions={
                <a
                  className="rwb-strat-inline-link"
                  href="#/settings/channels"
                  onClick={onClose}
                >
                  前往通道设置 →
                </a>
              }
            >
              仍可点击下方「预览飞书/通知卡片」检查 Markdown 内容；实际推送前需先在设置中启用飞书或 Webhook 通道。
            </StatusBanner>
          )}

          {pushFeedback ? (
            <StatusBanner
              tone={pushFeedback.tone}
              onDismiss={() => setPushFeedback(null)}
              actions={
                pushFeedback.tone !== 'success' ? (
                  <a
                    className="rwb-strat-inline-link"
                    href="#/settings/channels"
                    onClick={onClose}
                  >
                    检查通道设置 →
                  </a>
                ) : undefined
              }
            >
              {pushFeedback.text}
            </StatusBanner>
          ) : null}

          <div className="rwb-strat-row-actions">
            <Button
              size="sm"
              variant="secondary"
              pending={localPushBusy || pushingAlerts}
              disabled={localPushBusy || pushingAlerts || !onPushAlerts}
              data-alerts-preview-btn=""
              onClick={() => { void handleAlertsPushAction(true); }}
            >
              <ShellIcon name="eye" />
              <span>预览飞书/通知卡片</span>
            </Button>
            <Button
              size="sm"
              variant="primary"
              pending={localPushBusy || pushingAlerts}
              disabled={localPushBusy || pushingAlerts || !onPushAlerts}
              data-alerts-push-btn=""
              onClick={() => { void handleAlertsPushAction(false); }}
            >
              <ShellIcon name="send" />
              <span>立即推送通知</span>
            </Button>
          </div>
        </div>

        {alertPreview ? (
          <div className="rwb-strat-alert-preview" data-alerts-markdown-preview="">
            <div className="rwb-strat-hint-row">
              <strong>{alertPreview.title || '通知卡片 Markdown 预览'}</strong>
              <span className="rwb-strat-num">包含 {alertPreview.alert_count ?? 0} 条预警</span>
            </div>
            <SafeMarkdown content={alertPreview.markdown || ''} />
          </div>
        ) : null}
      </div>
    </GlassModal>
  );
}
