import React, { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  SecretInput,
  SegmentedControl,
  StateView,
  StatusBanner,
  TightSelect,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import type {
  ServerMCPTokenItem,
  ServerUserItem,
  ServerUserPoolSummary,
  ServerUsersResponse,
} from './workspace-types';

type UserFilterStatus = 'all' | 'running' | 'disabled';

const FILTER_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'running', label: '运行中' },
  { value: 'disabled', label: '已禁用' },
] as const;

const ERROR_MESSAGES: Record<string, string> = {
  administrator_required: '需要管理员权限才能执行此操作。',
  login_required: '登录状态已失效，请重新登录。',
  username_exists: '用户名已存在。',
  invalid_username: '用户名需为 3–64 位字母、数字、点、下划线或短横线，且以字母开头。',
  invalid_password: '密码至少需要 8 个字符。',
  invalid_email: '邮箱格式不正确。',
  invalid_request: '请求参数无效，请检查输入。',
  last_active_admin: '不能禁用最后一个活跃管理员。',
  primary_account_protected: '主控账号受保护，不能限制或删除。',
  cannot_delete_self: '不能删除当前登录账号。',
  cannot_delete_primary: '不能删除主控账号。',
  cannot_force_logout_self: '不能强退当前登录会话。',
  user_not_found: '目标用户不存在或已被删除。',
  account_expired: '账号已过期，请联系管理员续期。',
  mcp_disabled: '当前环境未启用 MCP 令牌服务。',
  runtime_busy: '该用户有进行中的请求，暂无法休眠。',
  invalid_quota: '空间配额须在 50 至 51200 MB 之间。',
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

function generateRandomPassword(length = 14): string {
  const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789!@#$%';
  const out: string[] = [];
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    const buf = new Uint32Array(length);
    crypto.getRandomValues(buf);
    for (let i = 0; i < length; i += 1) {
      out.push(alphabet[buf[i] % alphabet.length]);
    }
    return out.join('');
  }
  for (let i = 0; i < length; i += 1) {
    out.push(alphabet[Math.floor(Math.random() * alphabet.length)]);
  }
  return out.join('');
}

function parseEpochSec(ts?: number | string | null): number | null {
  if (ts === null || ts === undefined || ts === '') return null;
  if (typeof ts === 'number') {
    if (!Number.isFinite(ts) || ts <= 0) return null;
    return ts > 1e12 ? ts / 1000 : ts;
  }
  const numeric = Number(ts);
  if (Number.isFinite(numeric) && numeric > 0) {
    return numeric > 1e12 ? numeric / 1000 : numeric;
  }
  const parsed = Date.parse(String(ts));
  return Number.isFinite(parsed) && parsed > 0 ? parsed / 1000 : null;
}

function formatStorageCompact(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  const mb = bytes / (1024 * 1024);
  if (mb >= 1024) return `${(mb / 1024).toFixed(2)} GB`;
  if (mb >= 100) return `${mb.toFixed(0)} MB`;
  if (mb >= 1) return `${mb.toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function formatQuotaMbValue(bytes?: number | null): number {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return 500;
  return Math.max(50, Math.min(51200, Math.round(bytes / (1024 * 1024))));
}

function formatShortRelativeTime(ts?: number | string | null, emptyText = '从未活跃'): string {
  const sec = parseEpochSec(ts);
  if (sec === null) return emptyText;
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - sec));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m 前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h 前`;
  if (diffSec < 86400 * 30) return `${Math.floor(diffSec / 86400)}d 前`;
  try {
    const d = new Date(sec * 1000);
    if (Number.isNaN(d.getTime())) return '—';
    return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  } catch {
    return '—';
  }
}

async function copyToClipboard(text: string, label = '已复制到剪贴板'): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    notifyToast(label, { tone: 'success' });
  } catch {
    notifyToast('剪贴板不可用，请手动复制。', { tone: 'warning' });
  }
}

export interface UsersManagementTabProps {
  currentAccount?: {
    id?: string;
    username?: string;
    role?: string;
    primary?: boolean;
  } | null;
}

export function UsersManagementTab({ currentAccount }: UsersManagementTabProps) {
  const [users, setUsers] = useState<ServerUserItem[]>([]);
  const [primaryUserId, setPrimaryUserId] = useState<string | null>(null);
  const [poolSummary, setPoolSummary] = useState<ServerUserPoolSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<UserFilterStatus>('all');

  // Create user modal
  const [createOpen, setCreateOpen] = useState(false);
  const [createUsername, setCreateUsername] = useState('');
  const [createEmail, setCreateEmail] = useState('');
  const [createRole, setCreateRole] = useState<'user' | 'admin'>('user');
  const [createPassword, setCreatePassword] = useState('');
  const [createMustChange, setCreateMustChange] = useState(true);
  const [createBusy, setCreateBusy] = useState(false);
  const [createError, setCreateError] = useState('');
  const [createdCredential, setCreatedCredential] = useState<{
    username: string;
    password: string;
    email?: string | null;
  } | null>(null);

  // Unified compact Member Management Drawer
  const [drawerUserId, setDrawerUserId] = useState<string | null>(null);
  const [drawerEmail, setDrawerEmail] = useState('');
  const [drawerQuotaMb, setDrawerQuotaMb] = useState('500');
  const [drawerAllowMcp, setDrawerAllowMcp] = useState(true);
  const [drawerAllowCustomModels, setDrawerAllowCustomModels] = useState(true);
  const [drawerSaving, setDrawerSaving] = useState(false);
  const [drawerError, setDrawerError] = useState('');

  // Collapsible password reset inside drawer
  const [pwExpanded, setPwExpanded] = useState(false);
  const [drawerPassword, setDrawerPassword] = useState('');
  const [drawerMustChange, setDrawerMustChange] = useState(true);
  const [drawerPasswordBusy, setDrawerPasswordBusy] = useState(false);

  // Tokens inside drawer (only shown when > 0)
  const [tokensItems, setTokensItems] = useState<ServerMCPTokenItem[]>([]);
  const [confirmAction, setConfirmAction] = useState<
    null | 'revoke-all-tokens' | 'force-logout' | 'hibernate' | 'toggle' | 'delete'
  >(null);
  const [actionBusy, setActionBusy] = useState(false);

  const usersAbortRef = useRef<AbortController | null>(null);
  const usersReqGenRef = useRef(0);
  const tokensAbortRef = useRef<AbortController | null>(null);
  const tokensReqGenRef = useRef(0);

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

  const loadUsers = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (typeof fetch !== 'function') {
        setLoading(false);
        return;
      }
      usersAbortRef.current?.abort();
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      usersAbortRef.current = controller;
      const reqGen = ++usersReqGenRef.current;

      if (silent) setRefreshing(true);
      else setLoading(true);
      setError('');
      try {
        const res = await apiFetch('/api/server/users', {
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        });
        const data = (await res.json().catch(() => null)) as ServerUsersResponse | null;
        if (reqGen !== usersReqGenRef.current || controller?.signal.aborted) return;
        if (!res.ok || !data || !Array.isArray(data.items)) {
          throw new Error(resolveErrorMessage(data, '无法加载用户列表，请稍后重试。'));
        }
        setUsers(data.items);
        setPrimaryUserId(data.primary_user_id ?? null);
        setPoolSummary(data.pool ?? null);
      } catch (err) {
        if (
          reqGen !== usersReqGenRef.current ||
          controller?.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return;
        }
        setError(err instanceof Error ? err.message : '无法加载用户列表，请稍后重试。');
      } finally {
        if (reqGen === usersReqGenRef.current) {
          usersAbortRef.current = null;
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [apiFetch],
  );

  useEffect(() => {
    void loadUsers();
    return () => {
      usersAbortRef.current?.abort();
      tokensAbortRef.current?.abort();
      usersReqGenRef.current += 1;
      tokensReqGenRef.current += 1;
    };
  }, [loadUsers]);

  const loadUserTokens = useCallback(
    async (userId: string) => {
      tokensAbortRef.current?.abort();
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      tokensAbortRef.current = controller;
      const reqGen = ++tokensReqGenRef.current;
      try {
        const res = await apiFetch(`/api/server/users/${encodeURIComponent(userId)}/mcp-tokens`, {
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        });
        const data = (await res.json().catch(() => null)) as { items?: ServerMCPTokenItem[] } | null;
        if (reqGen !== tokensReqGenRef.current || controller?.signal.aborted) return;
        setTokensItems(res.ok && Array.isArray(data?.items) ? data.items : []);
      } catch {
        if (reqGen === tokensReqGenRef.current) setTokensItems([]);
      } finally {
        if (reqGen === tokensReqGenRef.current) tokensAbortRef.current = null;
      }
    },
    [apiFetch],
  );

  const drawerUser = useMemo(
    () => (drawerUserId ? users.find((u) => u.id === drawerUserId) || null : null),
    [drawerUserId, users],
  );

  const openManageDrawer = (user: ServerUserItem) => {
    setDrawerUserId(user.id);
    setDrawerEmail(user.email || '');
    setDrawerQuotaMb(String(formatQuotaMbValue(user.quota_bytes)));
    setDrawerAllowMcp(user.allow_mcp_harness !== false);
    setDrawerAllowCustomModels(user.allow_custom_models !== false);
    setDrawerError('');
    setPwExpanded(false);
    setDrawerPassword('');
    setDrawerMustChange(true);
    setConfirmAction(null);
    setTokensItems([]);
    void loadUserTokens(user.id);
  };

  const closeManageDrawer = () => {
    tokensAbortRef.current?.abort();
    tokensReqGenRef.current += 1;
    setDrawerUserId(null);
    setConfirmAction(null);
    setPwExpanded(false);
  };

  const currentUserId = useMemo(() => {
    if (currentAccount?.id) return currentAccount.id;
    if (currentAccount?.username) {
      const match = users.find((u) => u.username === currentAccount.username);
      if (match) return match.id;
    }
    return null;
  }, [currentAccount, users]);

  const filteredUsers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return users.filter((u) => {
      if (statusFilter === 'running' && (!u.enabled || u.runtime_status !== 'running')) return false;
      if (statusFilter === 'disabled' && u.enabled) return false;
      if (!q) return true;
      return u.username.toLowerCase().includes(q) || (u.email || '').toLowerCase().includes(q);
    });
  }, [users, searchQuery, statusFilter]);

  const runningCount =
    poolSummary?.running_count ?? users.filter((u) => u.enabled && u.runtime_status === 'running').length;
  const maxInstances = poolSummary?.max_instances ?? 10;
  const nearSlotLimit = runningCount >= Math.max(1, maxInstances - 1);

  const openCreateModal = () => {
    setCreateUsername('');
    setCreateEmail('');
    setCreateRole('user');
    setCreatePassword('');
    setCreateMustChange(true);
    setCreateError('');
    setCreatedCredential(null);
    setCreateOpen(true);
  };

  const closeCreateModal = () => {
    setCreateOpen(false);
    setCreatePassword('');
    setCreatedCredential(null);
    setCreateError('');
  };

  const handleCreateSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (createBusy) return;
    setCreateError('');
    const username = createUsername.trim();
    const email = createEmail.trim();
    if (!username) {
      setCreateError('请输入用户名。');
      return;
    }
    if (createPassword.length < 8) {
      setCreateError('初始密码至少需要 8 个字符。');
      return;
    }
    setCreateBusy(true);
    try {
      const res = await apiFetch('/api/server/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username,
          password: createPassword,
          role: createRole,
          must_change_password: createMustChange,
          ...(email ? { email } : {}),
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setCreateError(resolveErrorMessage(data, '创建用户失败，请检查输入。'));
        return;
      }
      setCreatedCredential({ username, password: createPassword, email: email || null });
      setCreatePassword('');
      notifyToast(`已创建用户 ${username}`, { tone: 'success' });
      await loadUsers({ silent: true });
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : '创建用户失败，请重试。');
    } finally {
      setCreateBusy(false);
    }
  };

  const handleSaveDrawer = async (event: FormEvent) => {
    event.preventDefault();
    if (!drawerUser || drawerSaving) return;
    setDrawerError('');
    const isPrimary = Boolean(drawerUser.primary || (primaryUserId && drawerUser.id === primaryUserId));
    const parsedQuota = Number(drawerQuotaMb.trim());
    if (!isPrimary) {
      if (!Number.isInteger(parsedQuota) || parsedQuota < 50 || parsedQuota > 51200) {
        setDrawerError(ERROR_MESSAGES.invalid_quota);
        return;
      }
    }
    const govBody: Record<string, unknown> = {
      allow_custom_models: drawerAllowCustomModels,
    };
    if (!isPrimary) {
      govBody.allow_mcp_harness = drawerAllowMcp;
      govBody.quota_mb = parsedQuota;
    }

    setDrawerSaving(true);
    try {
      const nextEmail = drawerEmail.trim() || null;
      if ((drawerUser.email || null) !== nextEmail) {
        const resEmail = await apiFetch(`/api/server/users/${encodeURIComponent(drawerUser.id)}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: nextEmail }),
        });
        const emailData = await resEmail.json().catch(() => null);
        if (!resEmail.ok) {
          setDrawerError(resolveErrorMessage(emailData, '更新邮箱失败。'));
          return;
        }
      }
      const resGov = await apiFetch(
        `/api/server/users/${encodeURIComponent(drawerUser.id)}/governance`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(govBody),
        },
      );
      const govData = await resGov.json().catch(() => null);
      if (!resGov.ok) {
        setDrawerError(resolveErrorMessage(govData, '保存配置失败。'));
        return;
      }
      notifyToast(`已保存 ${drawerUser.username}`, { tone: 'success' });
      await loadUsers({ silent: true });
      closeManageDrawer();
    } catch (err) {
      setDrawerError(err instanceof Error ? err.message : '保存失败，请重试。');
    } finally {
      setDrawerSaving(false);
    }
  };

  const handleResetPassword = async () => {
    if (!drawerUser || drawerPasswordBusy) return;
    setDrawerError('');
    if (drawerPassword.length < 8) {
      setDrawerError('新密码至少需要 8 个字符。');
      return;
    }
    setDrawerPasswordBusy(true);
    try {
      const res = await apiFetch(
        `/api/server/users/${encodeURIComponent(drawerUser.id)}/password`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            password: drawerPassword,
            must_change_password: drawerMustChange,
          }),
        },
      );
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setDrawerError(resolveErrorMessage(data, '重置密码失败。'));
        return;
      }
      const isSelf =
        drawerUser.id === currentUserId ||
        (currentAccount?.username && drawerUser.username === currentAccount.username);
      setDrawerPassword('');
      setPwExpanded(false);
      if (isSelf) {
        globalThis.location?.assign?.(withBase('/auth'));
        return;
      }
      notifyToast(`已重置 ${drawerUser.username} 密码`, { tone: 'success' });
      await loadUsers({ silent: true });
    } catch (err) {
      setDrawerError(err instanceof Error ? err.message : '重置密码失败。');
    } finally {
      setDrawerPasswordBusy(false);
    }
  };

  const handleConfirmDrawerAction = async () => {
    if (!drawerUser || !confirmAction || actionBusy) return;
    setActionBusy(true);
    try {
      if (confirmAction === 'revoke-all-tokens') {
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(drawerUser.id)}/mcp-tokens/revoke-all`,
          { method: 'POST' },
        );
        if (!res.ok) {
          notifyToast('吊销令牌失败', { tone: 'error' });
          return;
        }
        notifyToast(`已吊销全部令牌`, { tone: 'success' });
        await Promise.all([loadUserTokens(drawerUser.id), loadUsers({ silent: true })]);
      } else if (confirmAction === 'force-logout') {
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(drawerUser.id)}/force-logout`,
          { method: 'POST' },
        );
        if (!res.ok) {
          notifyToast('强退失败', { tone: 'error' });
          return;
        }
        notifyToast(`已强退 ${drawerUser.username}`, { tone: 'success' });
        await loadUsers({ silent: true });
      } else if (confirmAction === 'hibernate') {
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(drawerUser.id)}/hibernate`,
          { method: 'POST' },
        );
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          notifyToast(resolveErrorMessage(data, '休眠失败'), { tone: 'error' });
          return;
        }
        notifyToast(`已休眠 ${drawerUser.username}`, { tone: 'success' });
        await loadUsers({ silent: true });
      } else if (confirmAction === 'toggle') {
        const nextEnabled = !drawerUser.enabled;
        const res = await apiFetch(`/api/server/users/${encodeURIComponent(drawerUser.id)}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: nextEnabled }),
        });
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          notifyToast(resolveErrorMessage(data, '更新状态失败'), { tone: 'error' });
          return;
        }
        notifyToast(nextEnabled ? `已启用 ${drawerUser.username}` : `已禁用 ${drawerUser.username}`, {
          tone: 'success',
        });
        await loadUsers({ silent: true });
      } else if (confirmAction === 'delete') {
        const res = await apiFetch(`/api/server/users/${encodeURIComponent(drawerUser.id)}`, {
          method: 'DELETE',
        });
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          notifyToast(resolveErrorMessage(data, '删除失败'), { tone: 'error' });
          return;
        }
        notifyToast(`已删除 ${drawerUser.username}`, { tone: 'success' });
        closeManageDrawer();
        await loadUsers({ silent: true });
      }
    } finally {
      setActionBusy(false);
      setConfirmAction(null);
    }
  };

  const drawerIsPrimary = Boolean(
    drawerUser && (drawerUser.primary || (primaryUserId && drawerUser.id === primaryUserId)),
  );
  const drawerIsSelf = Boolean(
    drawerUser &&
      (drawerUser.id === currentUserId ||
        (currentAccount?.username && drawerUser.username === currentAccount.username)),
  );

  return (
    <div className="rwb-settings-stack" data-users-console="">
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-users-title-group">
            <h2 className="rwb-sp-group-title">成员列表</h2>
            <span
              className="rwb-users-slot-pill"
              data-tooltip={
                poolSummary?.primary_resident && poolSummary?.additional_max_instances
                  ? `同时在内存运行独立后端进程的活跃人数上限（主账号常驻 + ${poolSummary.additional_max_instances} 个额外成员槽位），闲置 30 分钟自动休眠释放，不限制总账号数。`
                  : '同时在内存运行独立后端进程的活跃人数上限，闲置自动休眠释放，不限制总账号数。'
              }
            >
              <Badge size="sm" tone={nearSlotLimit ? 'warning' : 'neutral'}>
                并发槽位 {runningCount} / {maxInstances}
              </Badge>
            </span>
          </div>
          <div className="rwb-action-row">
            <RefreshButton
              size="sm"
              iconOnly
              label="刷新成员列表"
              loading={refreshing}
              disabled={loading && users.length === 0}
              onClick={() => void loadUsers({ silent: true })}
            />
            <Button
              size="sm"
              variant="primary"
              data-users-create-btn=""
              onClick={openCreateModal}
            >
              <ShellIcon name="plus" />
              <span>新建用户</span>
            </Button>
          </div>
        </div>

        {users.length > 0 || searchQuery || statusFilter !== 'all' ? (
          <div className="rwb-users-toolbar">
            <div className={`rwb-search-box rwb-users-search${searchQuery ? ' has-value' : ''}`}>
              <ShellIcon name="search" />
              <input
                type="search"
                aria-label="搜索用户名或邮箱"
                placeholder="搜索用户名或邮箱…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.currentTarget.value)}
              />
            </div>
            <div className="rwb-sp-row-control">
              <SegmentedControl
                label="状态筛选"
                hideLegend
                gliding
                size="sm"
                value={statusFilter}
                options={FILTER_OPTIONS}
                onChange={(val) => setStatusFilter(val as UserFilterStatus)}
              />
            </div>
          </div>
        ) : null}

        {loading && users.length === 0 ? (
          <StateView variant="loading" layout="feed" title="正在加载成员列表…" />
        ) : error && users.length === 0 ? (
          <StateView
            variant="error"
            title="加载成员列表失败"
            action={
              <Button size="sm" variant="secondary" onClick={() => void loadUsers()}>
                重试
              </Button>
            }
          >
            <p>{error}</p>
          </StateView>
        ) : filteredUsers.length === 0 ? (
          <StateView
            variant="empty"
            title={searchQuery || statusFilter !== 'all' ? '没有匹配的成员' : '暂无成员账号'}
            action={
              searchQuery || statusFilter !== 'all' ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setSearchQuery('');
                    setStatusFilter('all');
                  }}
                >
                  重置筛选
                </Button>
              ) : (
                <Button size="sm" variant="primary" onClick={openCreateModal}>
                  新建用户
                </Button>
              )
            }
          />
        ) : (
          <div className="rwb-sp-card" data-users-card-list="">
            {filteredUsers.map((user) => {
              const initial = Array.from(user.username || 'U')[0]?.toLocaleUpperCase() || 'U';
              const online = user.enabled && user.runtime_status === 'running';
              const statusLabel = !user.enabled
                ? '已停用'
                : user.runtime_status === 'running'
                  ? '运行中'
                  : user.runtime_status === 'hibernated'
                    ? '休眠'
                    : '未启动';
              const bridgeOnline = Boolean(user.data_bridge?.online);
              const bridgeDevices =
                typeof user.data_bridge?.device_count === 'number'
                  ? user.data_bridge.device_count
                  : bridgeOnline
                    ? 1
                    : 0;
              const activeSessions = typeof user.active_sessions === 'number' ? user.active_sessions : 0;
              const isPrimaryUser = Boolean(
                user.primary || (primaryUserId && user.id === primaryUserId),
              );
              const quotaExceeded = !isPrimaryUser && user.quota_status === 'exceeded';
              const quotaWarning = !isPrimaryUser && user.quota_status === 'warning';
              const storageLabel = isPrimaryUser
                ? `主存储 ${formatStorageCompact(user.storage_bytes)}`
                : `${formatStorageCompact(user.storage_bytes)} / ${formatQuotaMbValue(user.quota_bytes)} MB`;
              const metaParts = [
                user.email || '未绑定邮箱',
                formatShortRelativeTime(user.last_active_at),
              ].filter(Boolean);

              return (
                <div key={user.id} className="rwb-sp-row rwb-users-member-row" data-user-row={user.username}>
                  <div className="rwb-sp-account-identity">
                    <span className="rwb-sp-account-avatar" aria-hidden="true">
                      {initial}
                    </span>
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title rwb-sp-account-name-line">
                        <span>{user.username}</span>
                        {user.role === 'admin' ? (
                          <Badge size="sm" tone="info">管理员</Badge>
                        ) : (
                          <Badge size="sm" tone="neutral">用户</Badge>
                        )}
                        {isPrimaryUser ? (
                          <Badge size="sm" tone="neutral">主账号</Badge>
                        ) : null}
                        {user.must_change_password ? (
                          <Badge size="sm" tone="warning">待改密</Badge>
                        ) : null}
                      </span>
                      <span className="rwb-sp-row-desc">{metaParts.join(' · ')}</span>
                      <span className="rwb-users-telemetry">
                        <span
                          className={`rwb-users-telemetry-item${quotaExceeded ? ' is-danger' : quotaWarning ? ' is-warning' : ''}`}
                        >
                          {storageLabel}
                        </span>
                        <span className="rwb-users-telemetry-sep" aria-hidden="true">·</span>
                        <span className="rwb-users-telemetry-item">
                          {activeSessions > 0 ? `${activeSessions} 台终端在线` : '无在线终端'}
                        </span>
                        <span className="rwb-users-telemetry-sep" aria-hidden="true">·</span>
                        <span
                          className={`rwb-users-telemetry-item${bridgeOnline ? ' is-online' : ''}`}
                        >
                          {bridgeDevices > 0
                            ? `${bridgeDevices} 台数据节点`
                            : '未接数据节点'}
                        </span>
                      </span>
                    </div>
                  </div>
                  <div className="rwb-sp-row-control">
                    <Badge size="sm" tone={online ? 'success' : 'neutral'}>
                      {statusLabel}
                    </Badge>
                    <Button
                      size="sm"
                      variant="secondary"
                      data-manage-user={user.username}
                      onClick={() => openManageDrawer(user)}
                    >
                      管理
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Create User Modal */}
      <GlassModal
        title="新建用户"
        open={createOpen}
        size="sm"
        onClose={closeCreateModal}
        footer={
          createdCredential ? (
            <Button size="sm" variant="primary" onClick={closeCreateModal}>
              完成
            </Button>
          ) : (
            <div className="rwb-action-row">
              <Button variant="ghost" size="sm" onClick={closeCreateModal}>
                取消
              </Button>
              <Button
                type="submit"
                form="rwb-users-create-form"
                variant="primary"
                size="sm"
                pending={createBusy}
              >
                创建
              </Button>
            </div>
          )
        }
      >
        {createdCredential ? (
          <div className="rwb-settings-stack">
            <StatusBanner tone="success">初始密码仅展示这一次，请及时复制交付。</StatusBanner>
            <div className="rwb-sp-card">
              <div className="rwb-sp-row">
                <span className="rwb-sp-row-desc">用户名</span>
                <strong className="rwb-users-mono">{createdCredential.username}</strong>
              </div>
              {createdCredential.email ? (
                <div className="rwb-sp-row">
                  <span className="rwb-sp-row-desc">邮箱</span>
                  <span className="rwb-users-mono">{createdCredential.email}</span>
                </div>
              ) : null}
              <div className="rwb-sp-row">
                <span className="rwb-sp-row-desc">初始密码</span>
                <code className="rwb-users-mono">{createdCredential.password}</code>
              </div>
            </div>
            <Button
              variant="secondary"
              size="sm"
              onClick={() =>
                void copyToClipboard(
                  `账号: ${createdCredential.username}\n密码: ${createdCredential.password}`,
                  '已复制账号与初始密码',
                )
              }
            >
              复制凭据
            </Button>
          </div>
        ) : (
          <form id="rwb-users-create-form" className="rwb-users-modal-form" onSubmit={handleCreateSubmit}>
            {createError ? <StatusBanner tone="danger">{createError}</StatusBanner> : null}
            <Field label="用户名" required>
              {(attrs) => (
                <input
                  {...attrs}
                  type="text"
                  autoComplete="off"
                  placeholder="例如：alice"
                  value={createUsername}
                  onChange={(e) => setCreateUsername(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="邮箱">
              {(attrs) => (
                <input
                  {...attrs}
                  type="email"
                  autoComplete="off"
                  placeholder="可选"
                  value={createEmail}
                  onChange={(e) => setCreateEmail(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="角色">
              {(attrs) => (
                <TightSelect
                  id={attrs.id}
                  label="角色"
                  value={createRole}
                  options={[
                    ['user', '用户'],
                    ['admin', '管理员'],
                  ]}
                  onChange={(val) => setCreateRole(val === 'admin' ? 'admin' : 'user')}
                />
              )}
            </Field>
            <Field label="初始密码" required>
              {(attrs) => (
                <div className="rwb-users-pw-field">
                  <SecretInput
                    {...attrs}
                    placeholder="至少 8 位"
                    value={createPassword}
                    onChange={(e) => setCreatePassword(e.currentTarget.value)}
                  />
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setCreatePassword(generateRandomPassword())}
                  >
                    随机
                  </Button>
                </div>
              )}
            </Field>
            <div className="rwb-sp-card">
              <div className="rwb-sp-row">
                <span className="rwb-sp-row-title">首次登录强制改密</span>
                <div className="rwb-sp-row-control">
                  <ToggleSwitch
                    label=""
                    aria-label="首次登录强制改密"
                    checked={createMustChange}
                    onChange={(e) => setCreateMustChange(e.currentTarget.checked)}
                  />
                </div>
              </div>
            </div>
          </form>
        )}
      </GlassModal>

      {/* Ultra-compact Single-Screen Member Management Drawer */}
      <GlassModal
        title={drawerUser ? `管理 · ${drawerUser.username}` : '成员管理'}
        open={Boolean(drawerUser)}
        drawer
        size="md"
        onClose={closeManageDrawer}
        footer={
          drawerUser ? (
            <div className="rwb-action-row">
              <Button variant="ghost" size="sm" onClick={closeManageDrawer}>
                取消
              </Button>
              <Button
                type="submit"
                form="rwb-user-drawer-form"
                variant="primary"
                size="sm"
                pending={drawerSaving}
              >
                保存
              </Button>
            </div>
          ) : null
        }
      >
        {drawerUser ? (
          <form
            id="rwb-user-drawer-form"
            className="rwb-settings-stack"
            onSubmit={handleSaveDrawer}
          >
            {drawerError ? <StatusBanner tone="danger">{drawerError}</StatusBanner> : null}

            <div className="rwb-users-overview-grid" data-user-drawer-overview="">
              <div className="rwb-users-overview-cell">
                <span className="rwb-users-overview-label">服务端存储</span>
                <span className="rwb-users-overview-val">
                  {formatStorageCompact(drawerUser.storage_bytes)}
                </span>
                <span className="rwb-users-overview-sub">
                  {drawerIsPrimary
                    ? '主账号 · 不限写入'
                    : `配额 ${formatQuotaMbValue(drawerUser.quota_bytes)} MB`}
                </span>
              </div>
              <div className="rwb-users-overview-cell">
                <span className="rwb-users-overview-label">访问终端</span>
                <span className="rwb-users-overview-val">
                  {typeof drawerUser.active_sessions === 'number' ? drawerUser.active_sessions : 0}{' '}
                  台
                </span>
                <span className="rwb-users-overview-sub">
                  {formatShortRelativeTime(drawerUser.last_active_at)}
                </span>
              </div>
              <div className="rwb-users-overview-cell">
                <span className="rwb-users-overview-label">数据节点</span>
                <span className="rwb-users-overview-val">
                  {typeof drawerUser.data_bridge?.device_count === 'number'
                    ? `${drawerUser.data_bridge.device_count} 台`
                    : drawerUser.data_bridge?.online
                      ? '1 台'
                      : '离线'}
                </span>
                <span className="rwb-users-overview-sub">
                  {drawerUser.data_bridge?.online
                    ? `${drawerUser.data_bridge.sources_count || 0} 源${drawerUser.data_bridge.reports_mounted ? ' · 已挂研报' : ''}`
                    : '未接入助手'}
                </span>
              </div>
            </div>

            <div className="rwb-sp-card rwb-users-drawer-group">
              <div className="rwb-sp-row rwb-users-drawer-field-row">
                <span className="rwb-sp-row-title">邮箱</span>
                <div className="rwb-sp-row-control rwb-users-drawer-input-wrap">
                  <input
                    className="rwb-input rwb-users-email-input"
                    type="email"
                    autoComplete="off"
                    placeholder="未绑定"
                    value={drawerEmail}
                    onChange={(e) => setDrawerEmail(e.currentTarget.value)}
                  />
                </div>
              </div>

              <div className="rwb-sp-row rwb-users-drawer-field-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">空间配额</span>
                  {drawerIsPrimary ? (
                    <span className="rwb-sp-row-desc">宿主常驻主账号不受 507 写配额限制</span>
                  ) : null}
                </div>
                <div className="rwb-sp-row-control rwb-users-quota-input-wrap">
                  {drawerIsPrimary ? (
                    <Badge size="sm" tone="neutral">不限写入</Badge>
                  ) : (
                    <>
                      <input
                        className="rwb-input rwb-users-quota-input"
                        type="number"
                        min={50}
                        max={51200}
                        step={50}
                        aria-label="空间配额（MB）"
                        value={drawerQuotaMb}
                        onChange={(e) => setDrawerQuotaMb(e.currentTarget.value)}
                      />
                      <span className="rwb-users-quota-unit">MB</span>
                    </>
                  )}
                </div>
              </div>

              <div className="rwb-sp-row">
                <span className="rwb-sp-row-title">外部 MCP 接入</span>
                <div className="rwb-sp-row-control">
                  <ToggleSwitch
                    label=""
                    aria-label="外部 MCP 接入"
                    checked={drawerAllowMcp}
                    disabled={drawerIsPrimary}
                    onChange={(e) => setDrawerAllowMcp(e.currentTarget.checked)}
                  />
                </div>
              </div>

              <div className="rwb-sp-row">
                <span className="rwb-sp-row-title">自定义模型</span>
                <div className="rwb-sp-row-control">
                  <ToggleSwitch
                    label=""
                    aria-label="自定义模型"
                    checked={drawerAllowCustomModels}
                    onChange={(e) => setDrawerAllowCustomModels(e.currentTarget.checked)}
                  />
                </div>
              </div>
            </div>

            <div className="rwb-sp-card rwb-users-drawer-group">
              <div className="rwb-sp-row">
                <span className="rwb-sp-row-title">重置密码</span>
                <div className="rwb-sp-row-control">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setPwExpanded((v) => !v)}
                  >
                    {pwExpanded ? '收起' : '设置新密码'}
                  </Button>
                </div>
              </div>
              {pwExpanded ? (
                <>
                  <div className="rwb-sp-row">
                    <div className="rwb-users-pw-field">
                      <SecretInput
                        placeholder="新密码（至少 8 位）"
                        value={drawerPassword}
                        onChange={(e) => setDrawerPassword(e.currentTarget.value)}
                      />
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => setDrawerPassword(generateRandomPassword())}
                      >
                        随机
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        pending={drawerPasswordBusy}
                        onClick={() => void handleResetPassword()}
                      >
                        确定
                      </Button>
                    </div>
                  </div>
                  <div className="rwb-sp-row">
                    <span className="rwb-sp-row-desc">下次登录强制改密</span>
                    <div className="rwb-sp-row-control">
                      <ToggleSwitch
                        label=""
                        aria-label="下次登录强制改密"
                        checked={drawerMustChange}
                        onChange={(e) => setDrawerMustChange(e.currentTarget.checked)}
                      />
                    </div>
                  </div>
                </>
              ) : null}

              {tokensItems.length > 0 ? (
                <div className="rwb-sp-row">
                  <span className="rwb-sp-row-title">个人令牌（{tokensItems.length}）</span>
                  <div className="rwb-sp-row-control">
                    {confirmAction === 'revoke-all-tokens' ? (
                      <>
                        <Button size="sm" variant="ghost" onClick={() => setConfirmAction(null)}>
                          取消
                        </Button>
                        <Button
                          size="sm"
                          variant="danger"
                          pending={actionBusy}
                          onClick={() => void handleConfirmDrawerAction()}
                        >
                          确认吊销
                        </Button>
                      </>
                    ) : (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => setConfirmAction('revoke-all-tokens')}
                      >
                        全部吊销
                      </Button>
                    )}
                  </div>
                </div>
              ) : null}

              {!drawerIsPrimary && !drawerIsSelf ? (
                <div className="rwb-sp-row">
                  <span className="rwb-sp-row-title">账号操作</span>
                  <div className="rwb-sp-row-control">
                    {confirmAction && confirmAction !== 'revoke-all-tokens' ? (
                      <>
                        <Button size="sm" variant="ghost" onClick={() => setConfirmAction(null)}>
                          取消
                        </Button>
                        <Button
                          size="sm"
                          variant="danger"
                          pending={actionBusy}
                          onClick={() => void handleConfirmDrawerAction()}
                        >
                          确认
                          {confirmAction === 'delete'
                            ? '删除'
                            : confirmAction === 'toggle'
                              ? drawerUser.enabled
                                ? '禁用'
                                : '启用'
                              : confirmAction === 'hibernate'
                                ? '休眠'
                                : '强退'}
                        </Button>
                      </>
                    ) : (
                      <>
                        {drawerUser.enabled && drawerUser.runtime_status === 'running' ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setConfirmAction('hibernate')}
                          >
                            休眠
                          </Button>
                        ) : null}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setConfirmAction('force-logout')}
                        >
                          强退
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setConfirmAction('toggle')}
                        >
                          {drawerUser.enabled ? '禁用' : '启用'}
                        </Button>
                        <Button
                          size="sm"
                          variant="danger"
                          onClick={() => setConfirmAction('delete')}
                        >
                          删除
                        </Button>
                      </>
                    )}
                  </div>
                </div>
              ) : null}
            </div>
          </form>
        ) : null}
      </GlassModal>
    </div>
  );
}
