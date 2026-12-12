import React, { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  SecretInput,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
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
type ExpiryPreset = 'forever' | '7d' | '30d' | '90d' | 'custom';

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

function formatMbValue(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '0';
  const mb = bytes / (1024 * 1024);
  if (mb >= 100) return mb.toFixed(0);
  if (mb >= 10) return mb.toFixed(1);
  return mb > 0 ? mb.toFixed(1) : '0';
}

function isAccountExpired(user: ServerUserItem): boolean {
  const exp = parseEpochSec(user.expires_at ?? null);
  return exp !== null && Date.now() / 1000 >= exp;
}

function formatShortDate(sec: number): string {
  try {
    const d = new Date(sec * 1000);
    if (Number.isNaN(d.getTime())) return '—';
    return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  } catch {
    return '—';
  }
}

function formatDateInputValue(sec: number): string {
  try {
    const d = new Date(sec * 1000);
    if (Number.isNaN(d.getTime())) return '';
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  } catch {
    return '';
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

  // Unified Member Management Drawer
  const [drawerUserId, setDrawerUserId] = useState<string | null>(null);
  const [drawerEmail, setDrawerEmail] = useState('');
  const [drawerGroup, setDrawerGroup] = useState('');
  const [drawerQuotaMb, setDrawerQuotaMb] = useState('500');
  const [drawerAllowMcp, setDrawerAllowMcp] = useState(true);
  const [drawerAllowCustomModels, setDrawerAllowCustomModels] = useState(true);
  const [drawerExpiryPreset, setDrawerExpiryPreset] = useState<ExpiryPreset>('forever');
  const [drawerCustomDate, setDrawerCustomDate] = useState('');
  const [drawerOriginalExp, setDrawerOriginalExp] = useState<number | null>(null);
  const [drawerSavingProfile, setDrawerSavingProfile] = useState(false);
  const [drawerProfileErr, setDrawerProfileErr] = useState('');

  // Password reset inside drawer
  const [drawerPassword, setDrawerPassword] = useState('');
  const [drawerMustChange, setDrawerMustChange] = useState(true);
  const [drawerPasswordBusy, setDrawerPasswordBusy] = useState(false);
  const [drawerPasswordErr, setDrawerPasswordErr] = useState('');

  // MCP tokens inside drawer
  const [tokensLoading, setTokensLoading] = useState(false);
  const [tokensItems, setTokensItems] = useState<ServerMCPTokenItem[]>([]);
  const [tokensError, setTokensError] = useState('');
  const [tokensRevokingAll, setTokensRevokingAll] = useState(false);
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
      setTokensLoading(true);
      setTokensError('');
      try {
        const res = await apiFetch(`/api/server/users/${encodeURIComponent(userId)}/mcp-tokens`, {
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        });
        const data = (await res.json().catch(() => null)) as { items?: ServerMCPTokenItem[] } | null;
        if (reqGen !== tokensReqGenRef.current || controller?.signal.aborted) return;
        if (!res.ok) {
          setTokensItems([]);
          setTokensError(resolveErrorMessage(data, '读取令牌失败。'));
          return;
        }
        setTokensItems(Array.isArray(data?.items) ? data.items : []);
      } catch (err) {
        if (
          reqGen !== tokensReqGenRef.current ||
          controller?.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return;
        }
        setTokensError('读取令牌失败。');
      } finally {
        if (reqGen === tokensReqGenRef.current) {
          tokensAbortRef.current = null;
          setTokensLoading(false);
        }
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
    setDrawerGroup(user.user_group || '');
    const quotaMb =
      typeof user.quota_bytes === 'number' && user.quota_bytes > 0
        ? Math.max(50, Math.round(user.quota_bytes / (1024 * 1024)))
        : 500;
    setDrawerQuotaMb(String(quotaMb));
    setDrawerAllowMcp(user.allow_mcp_harness !== false);
    setDrawerAllowCustomModels(user.allow_custom_models !== false);
    const expSec = parseEpochSec(user.expires_at ?? null);
    setDrawerOriginalExp(expSec);
    if (expSec === null) {
      setDrawerExpiryPreset('forever');
      setDrawerCustomDate('');
    } else {
      setDrawerExpiryPreset('custom');
      setDrawerCustomDate(formatDateInputValue(expSec));
    }
    setDrawerProfileErr('');
    setDrawerPassword('');
    setDrawerMustChange(true);
    setDrawerPasswordErr('');
    setConfirmAction(null);
    setTokensItems([]);
    void loadUserTokens(user.id);
  };

  const closeManageDrawer = () => {
    tokensAbortRef.current?.abort();
    tokensReqGenRef.current += 1;
    setDrawerUserId(null);
    setConfirmAction(null);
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
      return (
        u.username.toLowerCase().includes(q) ||
        (u.email || '').toLowerCase().includes(q) ||
        (u.user_group || '').toLowerCase().includes(q)
      );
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
      setCreatedCredential({
        username,
        password: createPassword,
        email: email || null,
      });
      setCreatePassword('');
      notifyToast(`已创建用户 ${username}`, { tone: 'success' });
      await loadUsers({ silent: true });
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : '创建用户失败，请重试。');
    } finally {
      setCreateBusy(false);
    }
  };

  const handleSaveDrawerProfile = async (event: FormEvent) => {
    event.preventDefault();
    if (!drawerUser || drawerSavingProfile) return;
    setDrawerProfileErr('');
    const parsedQuota = Number(drawerQuotaMb.trim());
    if (!Number.isInteger(parsedQuota) || parsedQuota < 50 || parsedQuota > 51200) {
      setDrawerProfileErr('空间配额须为 50 – 51200 MB 之间的整数。');
      return;
    }
    const isPrimary = Boolean(drawerUser.primary || (primaryUserId && drawerUser.id === primaryUserId));
    const govBody: Record<string, unknown> = {
      quota_mb: parsedQuota,
      allow_custom_models: drawerAllowCustomModels,
      user_group: drawerGroup.trim() || null,
    };
    if (!isPrimary) {
      govBody.allow_mcp_harness = drawerAllowMcp;
      if (drawerExpiryPreset === 'forever') {
        govBody.expires_at = null;
      } else if (drawerExpiryPreset === '7d' || drawerExpiryPreset === '30d' || drawerExpiryPreset === '90d') {
        const days = drawerExpiryPreset === '7d' ? 7 : drawerExpiryPreset === '30d' ? 30 : 90;
        govBody.expires_at = Math.floor(Date.now() / 1000) + days * 86400;
      } else {
        const trimmedDate = drawerCustomDate.trim();
        if (!trimmedDate) {
          setDrawerProfileErr('请选择有效的到期日期。');
          return;
        }
        if (drawerOriginalExp !== null && trimmedDate === formatDateInputValue(drawerOriginalExp)) {
          govBody.expires_at = drawerOriginalExp;
        } else {
          const parsedMs = Date.parse(`${trimmedDate}T23:59:59`);
          if (!Number.isFinite(parsedMs) || parsedMs <= 0) {
            setDrawerProfileErr('到期日期格式无效。');
            return;
          }
          govBody.expires_at = Math.floor(parsedMs / 1000);
        }
      }
    }

    setDrawerSavingProfile(true);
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
          setDrawerProfileErr(resolveErrorMessage(emailData, '更新邮箱失败。'));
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
        setDrawerProfileErr(resolveErrorMessage(govData, '保存权限与配额失败。'));
        return;
      }
      notifyToast(`已保存 ${drawerUser.username} 的配置`, { tone: 'success' });
      await loadUsers({ silent: true });
    } catch (err) {
      setDrawerProfileErr(err instanceof Error ? err.message : '保存失败，请重试。');
    } finally {
      setDrawerSavingProfile(false);
    }
  };

  const handleDrawerPasswordSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!drawerUser || drawerPasswordBusy) return;
    setDrawerPasswordErr('');
    if (drawerPassword.length < 8) {
      setDrawerPasswordErr('新密码至少需要 8 个字符。');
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
        setDrawerPasswordErr(resolveErrorMessage(data, '重置密码失败。'));
        return;
      }
      const isSelf =
        drawerUser.id === currentUserId ||
        (currentAccount?.username && drawerUser.username === currentAccount.username);
      setDrawerPassword('');
      if (isSelf) {
        globalThis.location?.assign?.(withBase('/auth'));
        return;
      }
      notifyToast(`已重置 ${drawerUser.username} 的密码并撤销旧会话`, { tone: 'success' });
      await loadUsers({ silent: true });
    } catch (err) {
      setDrawerPasswordErr(err instanceof Error ? err.message : '重置密码失败。');
    } finally {
      setDrawerPasswordBusy(false);
    }
  };

  const handleRevokeSingleToken = async (tokenId: string) => {
    if (!drawerUser) return;
    try {
      const res = await apiFetch(
        `/api/server/users/${encodeURIComponent(drawerUser.id)}/mcp-tokens/${encodeURIComponent(tokenId)}`,
        { method: 'DELETE' },
      );
      if (!res.ok) {
        notifyToast('吊销令牌失败', { tone: 'error' });
        return;
      }
      notifyToast('已吊销令牌', { tone: 'success' });
      await Promise.all([loadUserTokens(drawerUser.id), loadUsers({ silent: true })]);
    } catch {
      notifyToast('吊销令牌失败', { tone: 'error' });
    }
  };

  const handleConfirmDrawerAction = async () => {
    if (!drawerUser || !confirmAction || actionBusy) return;
    setActionBusy(true);
    try {
      if (confirmAction === 'revoke-all-tokens') {
        setTokensRevokingAll(true);
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(drawerUser.id)}/mcp-tokens/revoke-all`,
          { method: 'POST' },
        );
        if (!res.ok) {
          notifyToast('批量吊销令牌失败', { tone: 'error' });
          return;
        }
        notifyToast(`已吊销 ${drawerUser.username} 的全部令牌`, { tone: 'success' });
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
        notifyToast(`已强制退出 ${drawerUser.username} 的会话`, { tone: 'success' });
        await loadUsers({ silent: true });
      } else if (confirmAction === 'hibernate') {
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(drawerUser.id)}/hibernate`,
          { method: 'POST' },
        );
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          notifyToast(resolveErrorMessage(data, '休眠实例失败'), { tone: 'error' });
          return;
        }
        notifyToast(`已休眠 ${drawerUser.username} 的实例`, { tone: 'success' });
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
          notifyToast(resolveErrorMessage(data, '更新账号状态失败'), { tone: 'error' });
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
          notifyToast(resolveErrorMessage(data, '删除账号失败'), { tone: 'error' });
          return;
        }
        notifyToast(`已删除账号 ${drawerUser.username}`, { tone: 'success' });
        closeManageDrawer();
        await loadUsers({ silent: true });
      }
    } finally {
      setActionBusy(false);
      setTokensRevokingAll(false);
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
            <span className="rwb-sp-row-desc">
              共 {users.length} 人 · {runningCount} 运行中
            </span>
            {nearSlotLimit ? (
              <Badge size="sm" tone="warning">
                槽位 {runningCount} / {maxInstances}
              </Badge>
            ) : null}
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
              新建用户
            </Button>
          </div>
        </div>

        {users.length > 0 || searchQuery || statusFilter !== 'all' ? (
          <div className="rwb-users-toolbar">
            <div className={`rwb-search-box rwb-users-search${searchQuery ? ' has-value' : ''}`}>
              <ShellIcon name="search" />
              <input
                type="search"
                aria-label="搜索用户名、邮箱或分组"
                placeholder="搜索用户名、邮箱或分组…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.currentTarget.value)}
              />
            </div>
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
              const isPrimary = Boolean(
                user.primary || (primaryUserId && user.id === primaryUserId),
              );
              const expired = isAccountExpired(user);
              const initial = Array.from(user.username || 'U')[0]?.toLocaleUpperCase() || 'U';
              const usedBytes = typeof user.storage_bytes === 'number' ? user.storage_bytes : null;
              const quotaBytes = typeof user.quota_bytes === 'number' ? user.quota_bytes : null;
              const storageText =
                usedBytes !== null && quotaBytes !== null
                  ? `${formatMbValue(usedBytes)} / ${formatMbValue(quotaBytes)} MB`
                  : null;
              const highStorage =
                usedBytes !== null && quotaBytes !== null && quotaBytes > 0
                  ? usedBytes / quotaBytes >= 0.85
                  : false;
              const online = user.enabled && user.runtime_status === 'running';
              const statusLabel = !user.enabled
                ? '已停用'
                : user.runtime_status === 'running'
                  ? '运行中'
                  : user.runtime_status === 'hibernated'
                    ? '休眠'
                    : '未启动';
              const bridgeOnline = Boolean(user.data_bridge?.online);
              const metaParts = [
                user.email || '未绑定邮箱',
                formatShortRelativeTime(user.last_active_at),
                storageText,
              ].filter(Boolean);

              return (
                <div key={user.id} className="rwb-sp-row" data-user-row={user.username}>
                  <div className="rwb-sp-account-identity">
                    <span className="rwb-sp-account-avatar" aria-hidden="true">
                      {initial}
                    </span>
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title rwb-sp-account-name-line">
                        <span>{user.username}</span>
                        {isPrimary ? (
                          <Badge size="sm" tone="info">主控</Badge>
                        ) : user.role === 'admin' ? (
                          <Badge size="sm" tone="neutral">管理员</Badge>
                        ) : null}
                        {user.user_group ? (
                          <Badge size="sm" tone="neutral">{user.user_group}</Badge>
                        ) : null}
                        {user.must_change_password ? (
                          <Badge size="sm" tone="warning">待改密</Badge>
                        ) : null}
                        {expired ? (
                          <Badge size="sm" tone="danger">已过期</Badge>
                        ) : null}
                        {highStorage ? (
                          <Badge size="sm" tone="warning">配额紧张</Badge>
                        ) : null}
                      </span>
                      <span className="rwb-sp-row-desc">{metaParts.join(' · ')}</span>
                    </div>
                  </div>
                  <div className="rwb-sp-row-control">
                    <span className="rwb-sp-row-desc rwb-action-row">
                      <span className={`rwb-acct-dot${online ? ' is-online' : ''}`} aria-hidden="true" />
                      <span>
                        {statusLabel}
                        {bridgeOnline ? ' · 数据源' : ''}
                      </span>
                    </span>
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
                创建用户
              </Button>
            </div>
          )
        }
      >
        {createdCredential ? (
          <div className="rwb-settings-stack">
            <StatusBanner tone="success">账号已创建，初始密码仅展示这一次，请及时复制交付。</StatusBanner>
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
            <Field label="绑定邮箱">
              {(attrs) => (
                <input
                  {...attrs}
                  type="email"
                  autoComplete="off"
                  placeholder="可选，例如：alice@example.com"
                  value={createEmail}
                  onChange={(e) => setCreateEmail(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="角色">
              {(attrs) => (
                <Select
                  {...attrs}
                  value={createRole}
                  onChange={(e) => setCreateRole(e.currentTarget.value === 'admin' ? 'admin' : 'user')}
                >
                  <option value="user">普通用户</option>
                  <option value="admin">管理员</option>
                </Select>
              )}
            </Field>
            <Field label="初始密码" required>
              {(attrs) => (
                <div className="rwb-users-pw-field">
                  <SecretInput
                    {...attrs}
                    placeholder="至少 8 个字符"
                    value={createPassword}
                    onChange={(e) => setCreatePassword(e.currentTarget.value)}
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setCreatePassword(generateRandomPassword())}
                  >
                    随机生成
                  </Button>
                </div>
              )}
            </Field>
            <div className="rwb-sp-card">
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">首次登录强制修改密码</span>
                  <span className="rwb-sp-row-desc">新成员登录后须先更换初始密码。</span>
                </div>
                <div className="rwb-sp-row-control">
                  <ToggleSwitch
                    label=""
                    aria-label="首次登录强制修改密码"
                    checked={createMustChange}
                    onChange={(e) => setCreateMustChange(e.currentTarget.checked)}
                  />
                </div>
              </div>
            </div>
          </form>
        )}
      </GlassModal>

      {/* Unified Member Management Drawer */}
      <GlassModal
        title={drawerUser ? `管理 · ${drawerUser.username}` : '成员管理'}
        open={Boolean(drawerUser)}
        drawer
        size="md"
        onClose={closeManageDrawer}
      >
        {drawerUser ? (
          <div className="rwb-settings-stack">
            {/* Section 1: Basic Profile & Governance */}
            <form className="rwb-sp-group" onSubmit={handleSaveDrawerProfile}>
              <div className="rwb-sp-group-header">
                <h3 className="rwb-sp-group-title">资料、分组与权限</h3>
                <Button size="sm" variant="primary" type="submit" pending={drawerSavingProfile}>
                  保存更改
                </Button>
              </div>
              {drawerProfileErr ? <StatusBanner tone="danger">{drawerProfileErr}</StatusBanner> : null}
              <div className="rwb-sp-card">
                <div className="rwb-sp-row">
                  <div className="rwb-users-modal-form">
                    <Field label="绑定邮箱">
                      {(attrs) => (
                        <input
                          {...attrs}
                          type="email"
                          autoComplete="off"
                          placeholder="留空可清除绑定"
                          value={drawerEmail}
                          onChange={(e) => setDrawerEmail(e.currentTarget.value)}
                        />
                      )}
                    </Field>
                    <Field label="成员分组" description="决定可见的团队模板、团队股票池与分组研报。">
                      {(attrs) => (
                        <input
                          {...attrs}
                          type="text"
                          maxLength={32}
                          placeholder="例如：大科技、大消费、量化组"
                          value={drawerGroup}
                          onChange={(e) => setDrawerGroup(e.currentTarget.value)}
                        />
                      )}
                    </Field>
                    <Field label="空间配额 (MB)" description="50 – 51200 MB，默认 500 MB。">
                      {(attrs) => (
                        <div className="rwb-action-row">
                          <input
                            {...attrs}
                            type="number"
                            min={50}
                            max={51200}
                            value={drawerQuotaMb}
                            onChange={(e) => setDrawerQuotaMb(e.currentTarget.value)}
                          />
                          {[500, 1024, 2048].map((mb) => (
                            <Button
                              key={mb}
                              size="sm"
                              variant={Number(drawerQuotaMb) === mb ? 'secondary' : 'ghost'}
                              onClick={() => setDrawerQuotaMb(String(mb))}
                            >
                              {mb}M
                            </Button>
                          ))}
                        </div>
                      )}
                    </Field>
                    {!drawerIsPrimary ? (
                      <Field label="账号有效期">
                        {(attrs) => (
                          <div className="rwb-action-row">
                            <Select
                              {...attrs}
                              value={drawerExpiryPreset}
                              onChange={(e) => setDrawerExpiryPreset(e.currentTarget.value as ExpiryPreset)}
                            >
                              <option value="forever">永久有效</option>
                              <option value="7d">7 天</option>
                              <option value="30d">30 天</option>
                              <option value="90d">90 天</option>
                              <option value="custom">自定义日期</option>
                            </Select>
                            {drawerExpiryPreset === 'custom' ? (
                              <input
                                type="date"
                                value={drawerCustomDate}
                                onChange={(e) => setDrawerCustomDate(e.currentTarget.value)}
                              />
                            ) : null}
                          </div>
                        )}
                      </Field>
                    ) : null}
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">允许外部 Harness / MCP 接入</span>
                    <span className="rwb-sp-row-desc">
                      {drawerIsPrimary
                        ? '主控账号始终保留外部 MCP 接入权限。'
                        : '关闭后仅保留本机数据源桥接，阻断 /mcp/harness。'}
                    </span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      label=""
                      aria-label="允许外部 Harness / MCP 接入"
                      checked={drawerAllowMcp}
                      disabled={drawerIsPrimary}
                      onChange={(e) => setDrawerAllowMcp(e.currentTarget.checked)}
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">允许自定义模型配置</span>
                    <span className="rwb-sp-row-desc">允许该成员在隔离空间配置个人模型接口。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      label=""
                      aria-label="允许自定义模型配置"
                      checked={drawerAllowCustomModels}
                      onChange={(e) => setDrawerAllowCustomModels(e.currentTarget.checked)}
                    />
                  </div>
                </div>
              </div>
            </form>

            {/* Section 2: Password Reset */}
            <form className="rwb-sp-group" onSubmit={handleDrawerPasswordSubmit}>
              <div className="rwb-sp-group-header">
                <h3 className="rwb-sp-group-title">重置密码</h3>
                <Button size="sm" variant="secondary" type="submit" pending={drawerPasswordBusy}>
                  保存新密码
                </Button>
              </div>
              {drawerPasswordErr ? <StatusBanner tone="danger">{drawerPasswordErr}</StatusBanner> : null}
              <div className="rwb-sp-card">
                <div className="rwb-sp-row">
                  <div className="rwb-users-modal-form">
                    <Field label="新密码（至少 8 位，保存后撤销旧会话）">
                      {(attrs) => (
                        <div className="rwb-users-pw-field">
                          <SecretInput
                            {...attrs}
                            placeholder="输入或随机生成新密码"
                            value={drawerPassword}
                            onChange={(e) => setDrawerPassword(e.currentTarget.value)}
                          />
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => setDrawerPassword(generateRandomPassword())}
                          >
                            随机生成
                          </Button>
                        </div>
                      )}
                    </Field>
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">下次登录强制修改密码</span>
                    <span className="rwb-sp-row-desc">重置为临时密码时建议开启。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      label=""
                      aria-label="下次登录强制修改密码"
                      checked={drawerMustChange}
                      onChange={(e) => setDrawerMustChange(e.currentTarget.checked)}
                    />
                  </div>
                </div>
              </div>
            </form>

            {/* Section 3: Personal Tokens */}
            <section className="rwb-sp-group" aria-label="个人令牌">
              <div className="rwb-sp-group-header">
                <h3 className="rwb-sp-group-title">个人令牌（{tokensItems.length}）</h3>
                {tokensItems.length > 0 ? (
                  confirmAction === 'revoke-all-tokens' ? (
                    <div className="rwb-action-row">
                      <Button size="sm" variant="ghost" onClick={() => setConfirmAction(null)}>
                        取消
                      </Button>
                      <Button
                        size="sm"
                        variant="danger"
                        pending={tokensRevokingAll}
                        onClick={() => void handleConfirmDrawerAction()}
                      >
                        确认全部吊销
                      </Button>
                    </div>
                  ) : (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setConfirmAction('revoke-all-tokens')}
                    >
                      全部吊销
                    </Button>
                  )
                ) : null}
              </div>
              <div className="rwb-sp-card">
                {tokensLoading ? (
                  <div className="rwb-sp-row">
                    <span className="rwb-sp-row-desc">正在读取令牌…</span>
                  </div>
                ) : tokensError ? (
                  <div className="rwb-sp-row">
                    <span className="rwb-sp-row-desc">{tokensError}</span>
                  </div>
                ) : tokensItems.length === 0 ? (
                  <div className="rwb-sp-row">
                    <span className="rwb-sp-row-desc">暂无活跃个人令牌。</span>
                  </div>
                ) : (
                  tokensItems.map((tok) => (
                    <div key={tok.id} className="rwb-sp-row">
                      <div className="rwb-sp-row-copy">
                        <span className="rwb-sp-row-title rwb-sp-account-name-line">
                          <span>{tok.label}</span>
                          <span className="rwb-sp-row-desc rwb-users-mono">{tok.token_prefix}</span>
                        </span>
                        <span className="rwb-sp-row-desc">
                          最近使用：{formatShortRelativeTime(tok.last_used_at, '未使用')}
                          {tok.expires_at ? ` · 至 ${formatShortDate(parseEpochSec(tok.expires_at) || 0)}` : ' · 永久'}
                        </span>
                      </div>
                      <div className="rwb-sp-row-control">
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void handleRevokeSingleToken(tok.id)}
                        >
                          吊销
                        </Button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </section>

            {/* Section 4: Session & Account Lifecycle */}
            {!drawerIsPrimary && !drawerIsSelf ? (
              <section className="rwb-sp-group" aria-label="会话与账号状态">
                <div className="rwb-sp-group-header">
                  <h3 className="rwb-sp-group-title">会话与账号状态</h3>
                </div>
                <div className="rwb-sp-card">
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">会话与实例</span>
                      <span className="rwb-sp-row-desc">
                        在线会话 {drawerUser.active_sessions ?? 0} 个 · 实例{' '}
                        {drawerUser.runtime_status === 'running' ? '运行中' : '未运行'}
                      </span>
                    </div>
                    <div className="rwb-sp-row-control">
                      {drawerUser.enabled && drawerUser.runtime_status === 'running' ? (
                        confirmAction === 'hibernate' ? (
                          <Button
                            size="sm"
                            variant="danger"
                            pending={actionBusy}
                            onClick={() => void handleConfirmDrawerAction()}
                          >
                            确认休眠
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => setConfirmAction('hibernate')}
                          >
                            休眠实例
                          </Button>
                        )
                      ) : null}
                      {confirmAction === 'force-logout' ? (
                        <Button
                          size="sm"
                          variant="danger"
                          pending={actionBusy}
                          onClick={() => void handleConfirmDrawerAction()}
                        >
                          确认强退
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => setConfirmAction('force-logout')}
                        >
                          强制下线
                        </Button>
                      )}
                    </div>
                  </div>
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">
                        {drawerUser.enabled ? '停用或删除账号' : '启用或删除账号'}
                      </span>
                      <span className="rwb-sp-row-desc">
                        停用会撤销登录并保留数据；删除不可撤销。
                      </span>
                    </div>
                    <div className="rwb-sp-row-control">
                      {confirmAction === 'toggle' ? (
                        <Button
                          size="sm"
                          variant="danger"
                          pending={actionBusy}
                          onClick={() => void handleConfirmDrawerAction()}
                        >
                          确认{drawerUser.enabled ? '禁用' : '启用'}
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => setConfirmAction('toggle')}
                        >
                          {drawerUser.enabled ? '禁用账号' : '启用账号'}
                        </Button>
                      )}
                      {confirmAction === 'delete' ? (
                        <Button
                          size="sm"
                          variant="danger"
                          pending={actionBusy}
                          onClick={() => void handleConfirmDrawerAction()}
                        >
                          确认删除
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="danger"
                          onClick={() => setConfirmAction('delete')}
                        >
                          删除
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              </section>
            ) : null}
          </div>
        ) : null}
      </GlassModal>
    </div>
  );
}
