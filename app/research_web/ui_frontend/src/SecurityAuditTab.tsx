import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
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
