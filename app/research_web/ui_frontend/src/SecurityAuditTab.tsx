import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  SecretInput,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  ToggleSwitch,
  notifyToast,
  type Tone,
} from './components';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  SecurityAuditEventItem,
  SecurityOverviewResponse,
} from './workspace-types';

type EventFilterCategory = 'all' | 'login' | 'ban' | 'ratelimit';

interface PendingReleaseAction {
  kind: 'unban-ip' | 'unlock-account';
  target: string;
}

interface AdminAlertConfigState {
  enabled: boolean;
  provider: 'feishu' | 'wecom' | 'dingtalk' | 'webhook';
  webhook_configured: boolean;
  webhook_hint: string;
  cooldown_seconds: number;
  events: {
    ip_ban: boolean;
    high_frequency: boolean;
    capacity_or_runtime: boolean;
    quota_or_expiry: boolean;
  };
}

const ALERT_PROVIDER_LABELS: Record<AdminAlertConfigState['provider'], string> = {
  feishu: '飞书机器人',
  wecom: '企业微信机器人',
  dingtalk: '钉钉机器人',
  webhook: '通用 Webhook',
};

const EVENT_FILTER_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'login', label: '登录异常' },
  { value: 'ban', label: '封禁/拦截' },
  { value: 'ratelimit', label: '限流' },
] as const;

const LOGIN_EVENT_KINDS = new Set([
  'login_failed',
  'login_locked',
  'account_unlocked',
  'bearer_failed',
]);

const BAN_EVENT_KINDS = new Set([
  'ip_banned',
  'ip_unbanned',
  'scanner_blocked',
]);

const EVENT_KIND_META: Record<string, { label: string; tone: Tone }> = {
  login_failed: { label: '登录失败', tone: 'warning' },
  login_locked: { label: '账号锁定', tone: 'danger' },
  account_unlocked: { label: '解锁账号', tone: 'info' },
  bearer_failed: { label: '令牌失败', tone: 'warning' },
  ip_banned: { label: 'IP 封禁', tone: 'danger' },
  ip_unbanned: { label: '解除封禁', tone: 'info' },
  scanner_blocked: { label: '拦截扫描', tone: 'danger' },
  rate_limited: { label: '请求限流', tone: 'warning' },
};

const REASON_LABELS: Record<string, string> = {
  bearer_bruteforce: '令牌暴力尝试',
  bearer_rate_limited: '令牌认证限流',
  security_ip_temporarily_blocked: '触发安全封禁',
  login_temporarily_locked: '连续登录失败锁定',
  login_rate_limited: '登录频率过高',
  scanner_path: '扫描敏感路径',
  scanner_ua: '扫描器特征拦截',
  crawler_blocked: '爬虫拦截',
  invalid_credentials: '凭据错误',
  invalid_token: '无效令牌',
  admin_unban: '管理员解封',
  admin_unlock: '管理员解锁',
};

const ERROR_MESSAGES: Record<string, string> = {
  administrator_required: '仅管理员可访问安全与审计。',
  login_required: '登录状态已失效，请重新登录。',
  invalid_ip: 'IP 地址格式无效。',
  invalid_username: '用户名格式无效。',
};

function readBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

function resolveErrorMessage(payload: unknown, fallback: string): string {
  if (payload && typeof payload === 'object') {
    const err = (payload as { error?: { code?: string; message?: string } }).error;
    const code = err?.code || (payload as { code?: string }).code || '';
    if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code];
    if (err?.message) return err.message;
  }
  return fallback;
}

function parseEpochSec(ts?: number | string | null): number | null {
  if (ts === null || ts === undefined || ts === '') return null;
  const numeric = typeof ts === 'number' ? ts : Number(ts);
  if (!Number.isFinite(numeric) || numeric <= 0) return null;
  return numeric > 1e12 ? numeric / 1000 : numeric;
}

function formatRemainingDuration(seconds?: number | null): string {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds <= 0) {
    return '即将解除';
  }
  const total = Math.ceil(seconds);
  if (total < 60) return `${total}s`;
  const mins = Math.floor(total / 60);
  const remSec = total % 60;
  if (mins < 60) return remSec > 0 ? `${mins}m ${remSec}s` : `${mins}m`;
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? `${hours}h ${remMins}m` : `${hours}h`;
}

function formatEventTime(ts?: number | null): string {
  const sec = parseEpochSec(ts);
  if (sec === null) return '—';
  try {
    const d = new Date(sec * 1000);
    if (Number.isNaN(d.getTime())) return '—';
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    const hh = String(d.getHours()).padStart(2, '0');
    const mi = String(d.getMinutes()).padStart(2, '0');
    const ss = String(d.getSeconds()).padStart(2, '0');
    return `${mm}-${dd} ${hh}:${mi}:${ss}`;
  } catch {
    return '—';
  }
}

function formatFullTimestamp(ts?: number | string | null): string | undefined {
  const sec = parseEpochSec(ts);
  if (sec === null) return undefined;
  try {
    const d = new Date(sec * 1000);
    return Number.isNaN(d.getTime()) ? undefined : d.toLocaleString();
  } catch {
    return undefined;
  }
}

function formatReasonLabel(reason?: string | null): string {
  const code = String(reason || '').trim();
  if (!code) return '—';
  return REASON_LABELS[code] || code;
}

function formatNumber(val?: number | null): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '0';
  return val.toLocaleString('en-US');
}

export function SecurityAuditTab({
  currentAccount,
}: {
  currentAccount?: { username?: string; role?: string; primary?: boolean } | null;
}) {
  const isAdmin = currentAccount?.role === 'admin';

  const [overview, setOverview] = useState<SecurityOverviewResponse | null>(null);
  const [loading, setLoading] = useState(isAdmin);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [forbidden, setForbidden] = useState(false);
  const [actionError, setActionError] = useState('');
  const [alertOpen, setAlertOpen] = useState(false);
  const [alertConfig, setAlertConfig] = useState<AdminAlertConfigState | null>(null);
  const [alertWebhookDraft, setAlertWebhookDraft] = useState('');
  const [alertSaving, setAlertSaving] = useState(false);
  const [alertTesting, setAlertTesting] = useState(false);
  const [expiringSoon, setExpiringSoon] = useState<Array<{ username: string; expires_at: number }>>(
    [],
  );

  const loadAlertConfig = useCallback(async () => {
    if (!isAdmin || typeof fetch !== 'function') return;
    try {
      const res = await fetch(withBase('/api/server/security/alerts'), {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (!res.ok) return;
      const body = (await res.json()) as {
        config?: AdminAlertConfigState;
        expiring_soon?: Array<{ username: string; expires_at: number }>;
      };
      if (body.config) setAlertConfig(body.config);
      if (Array.isArray(body.expiring_soon)) setExpiringSoon(body.expiring_soon);
    } catch {
      /* optional panel */
    }
  }, [isAdmin]);

  useEffect(() => {
    void loadAlertConfig();
  }, [loadAlertConfig]);

  const handleSaveAlertConfig = async () => {
    if (!alertConfig || alertSaving) return;
    setAlertSaving(true);
    setActionError('');
    try {
      const res = await fetch(withBase('/api/server/security/alerts'), {
        method: 'PUT',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: alertConfig.enabled,
          provider: alertConfig.provider,
          ...(alertWebhookDraft.trim() ? { webhook_url: alertWebhookDraft.trim() } : {}),
          cooldown_seconds: alertConfig.cooldown_seconds,
          events: alertConfig.events,
        }),
      });
      const body = (await res.json().catch(() => ({}))) as {
        config?: AdminAlertConfigState;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        setActionError(body.error?.message || '保存告警配置失败，请检查 Webhook 地址格式。');
        return;
      }
      if (body.config) setAlertConfig(body.config);
      setAlertWebhookDraft('');
      notifyToast('管理员告警推送配置已保存', { tone: 'success' });
    } catch {
      setActionError('保存告警配置失败，请检查网络。');
    } finally {
      setAlertSaving(false);
    }
  };

  const handleTestAlert = async () => {
    if (alertTesting) return;
    setAlertTesting(true);
    setActionError('');
    try {
      const res = await fetch(withBase('/api/server/security/alerts/test'), {
        method: 'POST',
        credentials: 'same-origin',
      });
      const body = (await res.json().catch(() => ({}))) as {
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        setActionError(
          body.error?.code === 'webhook_not_configured'
            ? '请先填写并保存 Webhook 地址再测试。'
            : body.error?.message || '测试告警发送失败，请检查目标通道可达性。',
        );
        return;
      }
      notifyToast('测试告警已发送，请在对应群聊查看。', { tone: 'success' });
    } catch {
      setActionError('测试告警发送失败，请检查网络。');
    } finally {
      setAlertTesting(false);
    }
  };
  const [eventFilter, setEventFilter] = useState<EventFilterCategory>('all');
  const [pendingAction, setPendingAction] = useState<PendingReleaseAction | null>(null);
  const [actionBusy, setActionBusy] = useState(false);

  const overviewAbortRef = useRef<AbortController | null>(null);
  const overviewReqGenRef = useRef(0);

  const apiFetch = useCallback(async (path: string, init?: RequestInit) => {
    const res = await fetch(withBase(path), {
      credentials: 'same-origin',
      ...init,
    });
    if (res.status === 401) {
      globalThis.location?.assign?.(withBase('/auth'));
      throw new Error(ERROR_MESSAGES.login_required);
    }
    return res;
  }, []);

  const loadOverview = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (!isAdmin || typeof fetch !== 'function') {
        setLoading(false);
        return;
      }
      overviewAbortRef.current?.abort();
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      overviewAbortRef.current = controller;
      const reqGen = ++overviewReqGenRef.current;
      if (silent) setRefreshing(true);
      else setLoading((prev) => (overview === null ? true : prev));
      setActionError('');
      try {
        const res = await apiFetch('/api/server/security/overview', {
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        });
        const data = (await res.json().catch(() => null)) as SecurityOverviewResponse | null;
        if (reqGen !== overviewReqGenRef.current || controller?.signal.aborted) return;
        if (res.status === 403) {
          setForbidden(true);
          setError('');
          return;
        }
        if (!res.ok || !data || typeof data !== 'object' || !data.summary) {
          throw new Error(resolveErrorMessage(data, '读取安全与审计概览失败，请重试。'));
        }
        setForbidden(false);
        setOverview(data);
        setError('');
      } catch (err) {
        if (
          reqGen !== overviewReqGenRef.current ||
          controller?.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return;
        }
        const msg = err instanceof Error ? err.message : '读取安全与审计概览失败，请重试。';
        if (overview === null) setError(msg);
        else setActionError(msg);
      } finally {
        if (reqGen === overviewReqGenRef.current) {
          overviewAbortRef.current = null;
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [apiFetch, isAdmin, overview],
  );

  useEffect(() => {
    if (!isAdmin) {
      overviewAbortRef.current?.abort();
      overviewAbortRef.current = null;
      overviewReqGenRef.current += 1;
      setLoading(false);
      return;
    }
    void loadOverview();
    return () => {
      overviewAbortRef.current?.abort();
      overviewAbortRef.current = null;
      overviewReqGenRef.current += 1;
    };
    // Initial load when admin enters tab
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin]);

  const executeReleaseAction = async () => {
    if (!pendingAction || actionBusy) return;
    setActionBusy(true);
    setActionError('');
    try {
      const isUnban = pendingAction.kind === 'unban-ip';
      const endpoint = isUnban
        ? '/api/server/security/unban-ip'
        : '/api/server/security/unlock-account';
      const payload = isUnban
        ? { ip: pendingAction.target }
        : { username: pendingAction.target };

      const res = await apiFetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        const msg = resolveErrorMessage(data, isUnban ? '解除封禁失败，请重试。' : '解锁账号失败，请重试。');
        setActionError(msg);
        setPendingAction(null);
        return;
      }
      notifyToast(
        isUnban ? `已解封 IP ${pendingAction.target}` : `已解锁账号 ${pendingAction.target}`,
        { tone: 'success' },
      );
      setPendingAction(null);
      await loadOverview({ silent: true });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '操作失败，请重试。');
      setPendingAction(null);
    } finally {
      setActionBusy(false);
    }
  };

  const activeBans = overview?.active_bans ?? [];
  const lockedAccounts = overview?.locked_accounts ?? [];
  const userRanking = overview?.user_call_ranking_24h ?? [];
  const allEvents = overview?.events ?? [];

  const lockRows: DataTableRow[] = useMemo(() => {
    const banRows: DataTableRow[] = activeBans.map((item) => ({
      id: `ban:${item.ip}`,
      cells: {
        kind: <Badge size="sm" tone="danger">IP 封禁</Badge>,
        target: (
          <span className="rwb-security-mono rwb-security-ellipsis" data-tooltip={item.ip}>
            {item.ip}
          </span>
        ),
        reason: (
          <span
            className="rwb-security-ellipsis"
            data-tooltip={item.reason}
          >
            {formatReasonLabel(item.reason)}
          </span>
        ),
        remaining: (
          <span
            className="rwb-security-mono rwb-security-muted"
            data-tooltip={formatFullTimestamp(item.expires_at)}
          >
            {formatRemainingDuration(item.remaining_seconds)}
          </span>
        ),
        action: (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setPendingAction({ kind: 'unban-ip', target: item.ip })}
          >
            解封
          </Button>
        ),
      },
    }));

    const accountRows: DataTableRow[] = lockedAccounts.map((item) => {
      const reasonText = `连续失败 ${item.failures} 次`;
      return {
        id: `lock:${item.username}`,
        cells: {
          kind: <Badge size="sm" tone="warning">账号锁定</Badge>,
          target: (
            <span className="rwb-security-mono rwb-security-ellipsis" data-tooltip={item.username}>
              {item.username}
            </span>
          ),
          reason: (
            <span className="rwb-security-ellipsis" data-tooltip={reasonText}>
              {reasonText}
            </span>
          ),
          remaining: (
            <span
              className="rwb-security-mono rwb-security-muted"
              data-tooltip={formatFullTimestamp(item.expires_at)}
            >
              {formatRemainingDuration(item.remaining_seconds)}
            </span>
          ),
          action: (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setPendingAction({ kind: 'unlock-account', target: item.username })}
            >
              解锁
            </Button>
          ),
        },
      };
    });

    return [...banRows, ...accountRows];
  }, [activeBans, lockedAccounts]);

  const rankingRows: DataTableRow[] = useMemo(
    () =>
      userRanking.map((item) => ({
        id: `rank:${item.username}`,
        sortValues: {
          username: item.username,
          harness_calls: item.harness_calls,
          datahub_calls: item.datahub_calls,
          total: item.total,
        },
        cells: {
          username: (
            <span className="rwb-security-mono rwb-security-ellipsis" data-tooltip={item.username}>
              {item.username}
            </span>
          ),
          harness_calls: <span className="rwb-security-mono">{formatNumber(item.harness_calls)}</span>,
          datahub_calls: <span className="rwb-security-mono">{formatNumber(item.datahub_calls)}</span>,
          total: <strong className="rwb-security-mono">{formatNumber(item.total)}</strong>,
        },
      })),
    [userRanking],
  );

  const filteredEvents = useMemo(() => {
    if (eventFilter === 'all') return allEvents;
    return allEvents.filter((ev) => {
      if (eventFilter === 'login') return LOGIN_EVENT_KINDS.has(ev.kind);
      if (eventFilter === 'ban') return BAN_EVENT_KINDS.has(ev.kind);
      if (eventFilter === 'ratelimit') return ev.kind === 'rate_limited';
      return true;
    });
  }, [allEvents, eventFilter]);

  const eventRows: DataTableRow[] = useMemo(
    () =>
      filteredEvents.map((ev: SecurityAuditEventItem) => {
        const meta = EVENT_KIND_META[ev.kind] ?? { label: ev.kind, tone: 'neutral' as Tone };
        const sourceText = ev.username ? `${ev.ip} · ${ev.username}` : ev.ip || '—';
        const pathText = ev.path || '—';
        const reasonLabel = formatReasonLabel(ev.reason);
        const reasonTooltip = ev.detail ? `${reasonLabel} (${ev.detail})` : ev.reason || undefined;
        return {
          id: ev.id || `${ev.ts}-${ev.kind}-${ev.ip}`,
          cells: {
            time: (
              <span
                className="rwb-security-mono rwb-security-muted"
                data-tooltip={formatFullTimestamp(ev.ts)}
              >
                {formatEventTime(ev.ts)}
              </span>
            ),
            kind: (
              <Badge size="sm" tone={meta.tone}>
                {meta.label}
              </Badge>
            ),
            source: (
              <span className="rwb-security-mono rwb-security-ellipsis" data-tooltip={sourceText}>
                {sourceText}
              </span>
            ),
            path: (
              <span className="rwb-security-mono rwb-security-ellipsis rwb-security-muted" data-tooltip={ev.path || undefined}>
                {pathText}
              </span>
            ),
            reason: (
              <span className="rwb-security-ellipsis" data-tooltip={reasonTooltip}>
                {reasonLabel}
              </span>
            ),
          },
        };
      }),
    [filteredEvents],
  );

  if (!isAdmin || forbidden) {
    return <StateView variant="empty" title="仅管理员可访问安全与审计" />;
  }

  const summary = overview?.summary ?? {
    active_bans_count: 0,
    locked_accounts_count: 0,
    recent_failures_24h: 0,
    rate_limits_24h: 0,
    scanner_blocks_24h: 0,
  };

  const lockColumns: DataTableColumn[] = [
    { key: 'kind', label: '类型' },
    { key: 'target', label: '目标' },
    { key: 'reason', label: '原因' },
    { key: 'remaining', label: '剩余时间', align: 'right' },
    { key: 'action', label: '操作', align: 'right' },
  ];

  const rankingColumns: DataTableColumn[] = [
    { key: 'username', label: '用户' },
    { key: 'harness_calls', label: 'Harness 调用', align: 'right', sortable: true },
    { key: 'datahub_calls', label: 'DataHub 调用', align: 'right', sortable: true },
    { key: 'total', label: '合计', align: 'right', sortable: true },
  ];

  const eventColumns: DataTableColumn[] = [
    { key: 'time', label: '时间' },
    { key: 'kind', label: '事件' },
    { key: 'source', label: '来源 IP / 用户' },
    { key: 'path', label: '路径' },
    { key: 'reason', label: '原因' },
  ];

  return (
    <div className="rwb-security-console" data-security-console="">
      <header className="rwb-security-header">
        <div className="rwb-security-title-group">
          <h2 className="rwb-security-title">安全与审计</h2>
          <div className="rwb-security-metrics" aria-label="安全概览计数">
            <span className="rwb-security-metric-pill rwb-security-mono">
              当前封禁 {formatNumber(summary.active_bans_count)}
            </span>
            <span className="rwb-security-metric-pill rwb-security-mono">
              锁定账号 {formatNumber(summary.locked_accounts_count)}
            </span>
            <span className="rwb-security-metric-pill rwb-security-mono">
              24h 失败登录 {formatNumber(summary.recent_failures_24h)}
            </span>
            <span className="rwb-security-metric-pill rwb-security-mono">
              拦截扫描 {formatNumber(summary.scanner_blocks_24h)}
            </span>
          </div>
        </div>
        <div className="rwb-security-header-actions">
          <RefreshButton
            size="sm"
            loading={refreshing}
            disabled={loading && !overview}
            onClick={() => void loadOverview({ silent: true })}
          />
        </div>
      </header>

      {actionError ? (
        <StatusBanner tone="danger" onDismiss={() => setActionError('')}>
          {actionError}
        </StatusBanner>
      ) : null}

      {expiringSoon.length > 0 ? (
        <StatusBanner tone="warning">
          近 3 天内有 {expiringSoon.length} 个账号即将到期：
          {expiringSoon.map((u) => u.username).join('、')}。
        </StatusBanner>
      ) : null}

      {alertConfig ? (
        <section className="rwb-security-section" aria-label="管理员主动告警推送" data-admin-alerts="">
          <div className="rwb-sp-card">
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">
                  管理员告警推送{' '}
                  <Badge tone={alertConfig.enabled && alertConfig.webhook_configured ? 'info' : 'neutral'} size="sm">
                    {alertConfig.enabled && alertConfig.webhook_configured
                      ? `已开启 · ${ALERT_PROVIDER_LABELS[alertConfig.provider]}`
                      : alertConfig.webhook_configured
                        ? '已暂停'
                        : '未配置'}
                  </Badge>
                </span>
                <span className="rwb-sp-row-desc">
                  IP 封禁/暴破、高频异常调用、租户槽位满载、空间配额超限或账号临期时推送通知（冷却去重防刷屏）。
                </span>
              </div>
              <div className="rwb-sp-row-control">
                {alertConfig.webhook_configured ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    pending={alertTesting}
                    onClick={() => void handleTestAlert()}
                  >
                    发送测试
                  </Button>
                ) : null}
                <Button size="sm" variant="secondary" onClick={() => setAlertOpen((v) => !v)}>
                  {alertOpen ? '收起' : '配置'}
                </Button>
              </div>
            </div>

            {alertOpen ? (
              <div className="rwb-sp-subpanel">
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">启用告警推送</span>
                    <span className="rwb-sp-row-desc">
                      {alertConfig.webhook_configured
                        ? `当前通道：${alertConfig.webhook_hint}`
                        : '填写 Webhook 地址并保存后生效。'}
                    </span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      label="启用告警推送"
                      checked={alertConfig.enabled}
                      onChange={(e) =>
                        setAlertConfig((prev) =>
                          prev ? { ...prev, enabled: e.target.checked } : prev,
                        )
                      }
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">通知通道</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <Select
                      aria-label="通知通道"
                      value={alertConfig.provider}
                      onChange={(e) =>
                        setAlertConfig((prev) =>
                          prev
                            ? {
                                ...prev,
                                provider: e.target.value as AdminAlertConfigState['provider'],
                              }
                            : prev,
                        )
                      }
                    >
                      <option value="feishu">飞书机器人</option>
                      <option value="wecom">企业微信机器人</option>
                      <option value="dingtalk">钉钉机器人</option>
                      <option value="webhook">通用 Webhook</option>
                    </Select>
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">Webhook 地址</span>
                    <span className="rwb-sp-row-desc">仅存在服务器受限配置文件，不回显完整密钥。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <SecretInput
                      aria-label="Webhook 地址"
                      value={alertWebhookDraft}
                      onChange={(e) => setAlertWebhookDraft(e.target.value)}
                      placeholder={
                        alertConfig.webhook_configured
                          ? '保留已配置地址可留空'
                          : 'https://open.feishu.cn/open-apis/bot/v2/hook/...'
                      }
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">触发事件</span>
                  </div>
                  <div className="rwb-sp-row-control rwb-users-gov-toggles">
                    <ToggleSwitch
                      label="IP 封禁/暴破"
                      checked={alertConfig.events.ip_ban}
                      onChange={(e) =>
                        setAlertConfig((prev) =>
                          prev
                            ? { ...prev, events: { ...prev.events, ip_ban: e.target.checked } }
                            : prev,
                        )
                      }
                    />
                    <ToggleSwitch
                      label="异常高频"
                      checked={alertConfig.events.high_frequency}
                      onChange={(e) =>
                        setAlertConfig((prev) =>
                          prev
                            ? {
                                ...prev,
                                events: { ...prev.events, high_frequency: e.target.checked },
                              }
                            : prev,
                        )
                      }
                    />
                    <ToggleSwitch
                      label="槽位/启动异常"
                      checked={alertConfig.events.capacity_or_runtime}
                      onChange={(e) =>
                        setAlertConfig((prev) =>
                          prev
                            ? {
                                ...prev,
                                events: { ...prev.events, capacity_or_runtime: e.target.checked },
                              }
                            : prev,
                        )
                      }
                    />
                    <ToggleSwitch
                      label="配额/临期"
                      checked={alertConfig.events.quota_or_expiry}
                      onChange={(e) =>
                        setAlertConfig((prev) =>
                          prev
                            ? {
                                ...prev,
                                events: { ...prev.events, quota_or_expiry: e.target.checked },
                              }
                            : prev,
                        )
                      }
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-desc">同类事件默认 5 分钟冷却去重。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <Button
                      size="sm"
                      variant="primary"
                      pending={alertSaving}
                      onClick={() => void handleSaveAlertConfig()}
                    >
                      保存配置
                    </Button>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        </section>
      ) : null}

      {loading && !overview ? (
        <StateView variant="loading" layout="table" title="正在加载安全与审计数据…" />
      ) : error && !overview ? (
        <StateView
          variant="error"
          title="加载安全与审计数据失败"
          action={
            <Button variant="secondary" size="sm" onClick={() => void loadOverview()}>
              重试
            </Button>
          }
        >
          <p>{error}</p>
        </StateView>
      ) : (
        <>
          <section className="rwb-security-section" aria-label="活跃封禁与账号锁定">
            {lockRows.length > 0 ? (
              <>
                <div className="rwb-security-section-head">
                  <h3 className="rwb-security-section-title">当前封禁与账号锁定</h3>
                </div>
                <DataTable
                  dense
                  columns={lockColumns}
                  rows={lockRows}
                  ariaLabel="当前封禁与账号锁定"
                  className="rwb-security-table-wrap"
                />
              </>
            ) : (
              <StatusBanner tone="info">当前无活跃封禁或账号锁定</StatusBanner>
            )}
          </section>

          <section className="rwb-security-section" aria-label="近 24h 调用排行">
            <div className="rwb-security-section-head">
              <h3 className="rwb-security-section-title">近 24h 调用排行</h3>
            </div>
            {rankingRows.length > 0 ? (
              <DataTable
                dense
                columns={rankingColumns}
                rows={rankingRows}
                ariaLabel="近 24h 用户调用排行"
                className="rwb-security-table-wrap"
              />
            ) : (
              <p className="rwb-security-empty-note">近 24h 暂无 Harness 或 DataHub 调用记录。</p>
            )}
          </section>

          <section className="rwb-security-section" aria-label="安全审计事件">
            <div className="rwb-security-section-head">
              <h3 className="rwb-security-section-title">审计事件</h3>
              <SegmentedControl
                label="审计事件分类"
                hideLegend
                size="sm"
                value={eventFilter}
                options={EVENT_FILTER_OPTIONS}
                onChange={(val) => setEventFilter(val as EventFilterCategory)}
              />
            </div>
            {eventRows.length > 0 ? (
              <DataTable
                dense
                columns={eventColumns}
                rows={eventRows}
                ariaLabel="安全审计事件列表"
                className="rwb-security-table-wrap"
              />
            ) : (
              <StateView
                variant="empty"
                title={eventFilter === 'all' ? '暂无审计事件' : '当前分类下暂无审计事件'}
                action={
                  eventFilter !== 'all' ? (
                    <Button variant="secondary" size="sm" onClick={() => setEventFilter('all')}>
                      查看全部
                    </Button>
                  ) : undefined
                }
              />
            )}
          </section>
        </>
      )}

      <GlassModal
        title={pendingAction?.kind === 'unban-ip' ? '确认解除 IP 封禁' : '确认解锁账号'}
        open={Boolean(pendingAction)}
        size="sm"
        onClose={() => {
          if (!actionBusy) setPendingAction(null);
        }}
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              disabled={actionBusy}
              onClick={() => setPendingAction(null)}
            >
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={actionBusy}
              onClick={() => void executeReleaseAction()}
            >
              {pendingAction?.kind === 'unban-ip' ? '确认解封' : '确认解锁'}
            </Button>
          </>
        }
      >
        <p className="rwb-security-confirm-copy">
          {pendingAction?.kind === 'unban-ip'
            ? `确定立即解封 IP「${pendingAction.target}」并允许其重新访问吗？`
            : `确定立即解锁账号「${pendingAction?.target || ''}」并清零连续失败计数吗？`}
        </p>
      </GlassModal>
    </div>
  );
}
