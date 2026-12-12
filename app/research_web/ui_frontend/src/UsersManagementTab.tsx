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
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  ServerBatchCreateResponse,
  ServerMCPTokenItem,
  ServerUserItem,
  ServerUserPoolSummary,
  ServerUsersResponse,
} from './workspace-types';

type UserFilterStatus = 'all' | 'running' | 'disabled';
type ExpiryPreset = 'forever' | '7d' | '30d' | '90d' | 'custom';

interface ConfirmPendingAction {
  kind: 'force-logout' | 'toggle' | 'delete' | 'hibernate';
  user: ServerUserItem;
}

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

function formatShortRelativeTime(ts?: number | string | null, emptyText = '从未'): string {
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

function formatPlatformLabel(platform?: string | null): string {
  if (!platform) return '本机';
  const low = platform.toLowerCase();
  if (low === 'darwin' || low === 'macos') return 'macOS';
  if (low === 'windows' || low === 'win32') return 'Windows';
  if (low === 'linux') return 'Linux';
  return platform;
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

async function copyToClipboard(text: string, successMessage: string): Promise<boolean> {
  if (typeof navigator === 'undefined' || !navigator.clipboard?.writeText) {
    notifyToast('当前浏览器不支持自动复制，请手动复制。', { tone: 'warning' });
    return false;
  }
  try {
    await navigator.clipboard.writeText(text);
    notifyToast(successMessage, { tone: 'success', duration: 2200, dedupeKey: 'rwb-users-copy' });
    return true;
  } catch {
    notifyToast('自动复制失败，请手动复制。', { tone: 'warning' });
    return false;
  }
}

export function UsersManagementTab({
  currentAccount,
}: {
  currentAccount?: { username?: string; role?: string; primary?: boolean } | null;
}) {
  const currentUserId =
    (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__ || '';

  const [users, setUsers] = useState<ServerUserItem[]>([]);
  const [primaryUserId, setPrimaryUserId] = useState<string | null>(null);
  const [poolSummary, setPoolSummary] = useState<ServerUserPoolSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [actionError, setActionError] = useState('');

  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<UserFilterStatus>('all');
  const [rowBusyId, setRowBusyId] = useState<string | null>(null);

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
    role: string;
  } | null>(null);

  // Batch import modal
  const [batchOpen, setBatchOpen] = useState(false);
  const [batchText, setBatchText] = useState('');
  const [batchMustChange, setBatchMustChange] = useState(true);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchError, setBatchError] = useState('');
  const [batchResult, setBatchResult] = useState<ServerBatchCreateResponse | null>(null);

  // Edit email modal
  const [emailTarget, setEmailTarget] = useState<ServerUserItem | null>(null);
  const [emailInput, setEmailInput] = useState('');
  const [emailBusy, setEmailBusy] = useState(false);
  const [emailError, setEmailError] = useState('');

  // Reset password modal
  const [passwordTarget, setPasswordTarget] = useState<ServerUserItem | null>(null);
  const [passwordInput, setPasswordInput] = useState('');
  const [passwordMustChange, setPasswordMustChange] = useState(true);
  const [passwordBusy, setPasswordBusy] = useState(false);
  const [passwordError, setPasswordError] = useState('');

  // Quota & Governance modal (M2 + M4)
  const [govTarget, setGovTarget] = useState<ServerUserItem | null>(null);
  const [quotaMbInput, setQuotaMbInput] = useState('500');
  const [govAllowMcp, setGovAllowMcp] = useState(true);
  const [govAllowCustomModels, setGovAllowCustomModels] = useState(true);
  const [govExpiryPreset, setGovExpiryPreset] = useState<ExpiryPreset>('forever');
  const [govCustomDate, setGovCustomDate] = useState('');
  const [govOriginalExpiresAt, setGovOriginalExpiresAt] = useState<number | null>(null);
  const [govUserGroup, setGovUserGroup] = useState('');
  const [govBusy, setGovBusy] = useState(false);
  const [govError, setGovError] = useState('');

  // MCP Tokens modal
  const [tokensTarget, setTokensTarget] = useState<ServerUserItem | null>(null);
  const [tokensLoading, setTokensLoading] = useState(false);
  const [tokensError, setTokensError] = useState('');
  const [tokensItems, setTokensItems] = useState<ServerMCPTokenItem[]>([]);
  const [tokensRevokingAll, setTokensRevokingAll] = useState(false);
  const [tokensConfirmRevokeAll, setTokensConfirmRevokeAll] = useState(false);

  // Confirm destructive action modal
  const [confirmPending, setConfirmPending] = useState<ConfirmPendingAction | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);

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
      if (typeof fetch !== 'function') return;
      usersAbortRef.current?.abort();
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      usersAbortRef.current = controller;
      const reqGen = ++usersReqGenRef.current;
      if (silent) setRefreshing(true);
      else setLoading((prev) => (users.length === 0 ? true : prev));
      setActionError('');
      try {
        const res = await apiFetch('/api/server/users', {
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        });
        const data = (await res.json().catch(() => null)) as ServerUsersResponse | null;
        if (reqGen !== usersReqGenRef.current || controller?.signal.aborted) return;
        if (!res.ok || !data || !Array.isArray(data.items)) {
          throw new Error(resolveErrorMessage(data, '读取用户列表失败，请重试。'));
        }
        setUsers(data.items);
        setPrimaryUserId(data.primary_user_id ?? null);
        setPoolSummary(data.pool ?? null);
        setError('');
      } catch (err) {
        if (
          reqGen !== usersReqGenRef.current ||
          controller?.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return;
        }
        const msg = err instanceof Error ? err.message : '读取用户列表失败，请重试。';
        if (users.length === 0) setError(msg);
        else setActionError(msg);
      } finally {
        if (reqGen === usersReqGenRef.current) {
          usersAbortRef.current = null;
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [apiFetch, users.length],
  );

  useEffect(() => {
    void loadUsers();
    return () => {
      usersAbortRef.current?.abort();
      usersAbortRef.current = null;
      usersReqGenRef.current += 1;
      tokensAbortRef.current?.abort();
      tokensAbortRef.current = null;
      tokensReqGenRef.current += 1;
    };
    // Initial mount load only; subsequent reloads triggered explicitly
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const summary = useMemo(() => {
    const runningCount =
      poolSummary?.running_count ??
      users.filter((u) => u.enabled && u.runtime_status === 'running').length;
    const maxInstances = poolSummary?.max_instances ?? 10;
    const bridgeOnlineCount =
      poolSummary?.bridge_online_count ??
      users.filter((u) => u.data_bridge?.online).length;
    const idleTimeoutSec = (poolSummary as { idle_timeout_seconds?: number | null } | null)
      ?.idle_timeout_seconds;
    const idleTimeoutLabel =
      typeof idleTimeoutSec === 'number' && Number.isFinite(idleTimeoutSec) && idleTimeoutSec > 0
        ? idleTimeoutSec >= 60
          ? `${Math.round(idleTimeoutSec / 60)}m`
          : `${Math.round(idleTimeoutSec)}s`
        : null;
    return {
      runningCount,
      maxInstances,
      bridgeOnlineCount,
      totalCount: users.length,
      idleTimeoutLabel,
    };
  }, [poolSummary, users]);

  const filteredUsers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return users.filter((u) => {
      if (statusFilter === 'running' && (!u.enabled || u.runtime_status !== 'running')) {
        return false;
      }
      if (statusFilter === 'disabled' && u.enabled) {
        return false;
      }
      if (q) {
        const nameMatch = u.username.toLowerCase().includes(q);
        const emailMatch = (u.email || '').toLowerCase().includes(q);
        const groupMatch = (u.user_group || '').toLowerCase().includes(q);
        if (!nameMatch && !emailMatch && !groupMatch) return false;
      }
      return true;
    });
  }, [users, searchQuery, statusFilter]);

  const openCreateModal = () => {
    setCreateUsername('');
    setCreateEmail('');
    setCreateRole('user');
    setCreatePassword('');
    setCreateError('');
    setCreatedCredential(null);
    setCreateOpen(true);
  };

  const closeCreateModal = () => {
    setCreatePassword('');
    setCreatedCredential(null);
    setCreateError('');
    setCreateOpen(false);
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
        role: createRole,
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

  const openBatchModal = () => {
    setBatchText('');
    setBatchError('');
    setBatchResult(null);
    setBatchOpen(true);
  };

  const closeBatchModal = () => {
    setBatchText('');
    setBatchResult(null);
    setBatchError('');
    setBatchOpen(false);
  };

  const handleBatchSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (batchBusy) return;
    setBatchError('');
    const trimmed = batchText.trim();
    if (!trimmed) {
      setBatchError('请输入至少一行账号记录。');
      return;
    }
    const lineCount = trimmed.split(/\r?\n/).filter((l) => l.trim()).length;
    if (lineCount > 100) {
      setBatchError('单次最多导入 100 行，请分批提交。');
      return;
    }
    setBatchBusy(true);
    try {
      const res = await apiFetch('/api/server/users/batch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          csv_text: trimmed,
          must_change_password: batchMustChange,
        }),
      });
      const data = (await res.json().catch(() => null)) as ServerBatchCreateResponse | null;
      if (!res.ok || !data) {
        setBatchError(resolveErrorMessage(data, '批量导入失败，请检查格式。'));
        return;
      }
      setBatchResult(data);
      const createdCount = Array.isArray(data.created) ? data.created.length : 0;
      if (createdCount > 0) {
        notifyToast(`已批量创建 ${createdCount} 个账号`, { tone: 'success' });
        await loadUsers({ silent: true });
      }
    } catch (err) {
      setBatchError(err instanceof Error ? err.message : '批量导入失败，请重试。');
    } finally {
      setBatchBusy(false);
    }
  };

  const openEmailModal = (user: ServerUserItem) => {
    setEmailTarget(user);
    setEmailInput(user.email || '');
    setEmailError('');
  };

  const handleEmailSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!emailTarget || emailBusy) return;
    setEmailError('');
    setEmailBusy(true);
    try {
      const nextEmail = emailInput.trim() || null;
      const res = await apiFetch(`/api/server/users/${encodeURIComponent(emailTarget.id)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: nextEmail }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setEmailError(resolveErrorMessage(data, '更新邮箱失败，请检查格式。'));
        return;
      }
      notifyToast(`已更新 ${emailTarget.username} 的邮箱`, { tone: 'success' });
      setEmailTarget(null);
      await loadUsers({ silent: true });
    } catch (err) {
      setEmailError(err instanceof Error ? err.message : '更新邮箱失败，请重试。');
    } finally {
      setEmailBusy(false);
    }
  };

  const openGovernanceModal = (user: ServerUserItem) => {
    const defaultMb =
      typeof user.quota_bytes === 'number' && Number.isFinite(user.quota_bytes) && user.quota_bytes > 0
        ? Math.max(50, Math.round(user.quota_bytes / (1024 * 1024)))
        : 500;
    const expSec = parseEpochSec(user.expires_at ?? null);
    setGovTarget(user);
    setQuotaMbInput(String(defaultMb));
    setGovAllowMcp(user.allow_mcp_harness !== false);
    setGovAllowCustomModels(user.allow_custom_models !== false);
    setGovUserGroup(user.user_group || '');
    setGovOriginalExpiresAt(expSec);
    if (expSec !== null) {
      setGovExpiryPreset('custom');
      setGovCustomDate(formatDateInputValue(expSec));
    } else {
      setGovExpiryPreset('forever');
      setGovCustomDate('');
    }
    setGovError('');
  };

  const handleGovernanceSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!govTarget || govBusy) return;
    setGovError('');
    const parsedQuota = Number(quotaMbInput.trim());
    if (!Number.isInteger(parsedQuota) || parsedQuota < 50 || parsedQuota > 51200) {
      setGovError('请输入 50 至 51200 之间的整数配额（MB）。');
      return;
    }

    const govIsPrimary = Boolean(
      govTarget.primary || (primaryUserId && govTarget.id === primaryUserId),
    );
    const body: Record<string, unknown> = {
      quota_mb: parsedQuota,
      allow_custom_models: govAllowCustomModels,
      user_group: govUserGroup.trim() || null,
    };

    if (!govIsPrimary) {
      body.allow_mcp_harness = govAllowMcp;
      if (govExpiryPreset === 'forever') {
        body.expires_at = null;
      } else if (govExpiryPreset === '7d' || govExpiryPreset === '30d' || govExpiryPreset === '90d') {
        const days = govExpiryPreset === '7d' ? 7 : govExpiryPreset === '30d' ? 30 : 90;
        body.expires_at = Math.floor(Date.now() / 1000) + days * 86400;
      } else {
        const trimmedDate = govCustomDate.trim();
        if (!trimmedDate) {
          setGovError('请选择有效的账号到期日期。');
          return;
        }
        if (
          govOriginalExpiresAt !== null &&
          trimmedDate === formatDateInputValue(govOriginalExpiresAt)
        ) {
          body.expires_at = govOriginalExpiresAt;
        } else {
          const parsedMs = Date.parse(`${trimmedDate}T23:59:59`);
          if (!Number.isFinite(parsedMs) || parsedMs <= 0) {
            setGovError('日期格式无效，请重新选择。');
            return;
          }
          body.expires_at = Math.floor(parsedMs / 1000);
        }
      }
    }

    setGovBusy(true);
    try {
      const res = await apiFetch(
        `/api/server/users/${encodeURIComponent(govTarget.id)}/governance`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        },
      );
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setGovError(resolveErrorMessage(data, '保存配额与权限失败，请重试。'));
        return;
      }
      notifyToast(`已更新 ${govTarget.username} 的配额与权限`, {
        tone: 'success',
      });
      setGovTarget(null);
      await loadUsers({ silent: true });
    } catch (err) {
      setGovError(err instanceof Error ? err.message : '保存配额与权限失败，请重试。');
    } finally {
      setGovBusy(false);
    }
  };

  const openPasswordModal = (user: ServerUserItem) => {
    setPasswordTarget(user);
    setPasswordInput('');
    setPasswordMustChange(true);
    setPasswordError('');
  };

  const handlePasswordSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!passwordTarget || passwordBusy) return;
    setPasswordError('');
    if (passwordInput.length < 8) {
      setPasswordError('新密码至少需要 8 个字符。');
      return;
    }
    setPasswordBusy(true);
    try {
      const res = await apiFetch(`/api/server/users/${encodeURIComponent(passwordTarget.id)}/password`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          password: passwordInput,
          must_change_password: passwordMustChange,
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setPasswordError(resolveErrorMessage(data, '重置密码失败，请重试。'));
        return;
      }
      const isSelf =
        passwordTarget.id === currentUserId ||
        (currentAccount?.username && passwordTarget.username === currentAccount.username);
      setPasswordInput('');
      setPasswordTarget(null);
      if (isSelf) {
        globalThis.location?.assign?.(withBase('/auth'));
        return;
      }
      notifyToast(`已重置 ${passwordTarget.username} 的密码并撤销旧会话`, { tone: 'success' });
      await loadUsers({ silent: true });
    } catch (err) {
      setPasswordError(err instanceof Error ? err.message : '重置密码失败，请重试。');
    } finally {
      setPasswordBusy(false);
    }
  };

  const loadUserTokens = useCallback(
    async (user: ServerUserItem) => {
      tokensAbortRef.current?.abort();
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      tokensAbortRef.current = controller;
      const reqGen = ++tokensReqGenRef.current;
      setTokensLoading(true);
      setTokensError('');
      try {
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(user.id)}/mcp-tokens`,
          {
            cache: 'no-store',
            ...(controller ? { signal: controller.signal } : {}),
          },
        );
        const data = (await res.json().catch(() => null)) as { items?: ServerMCPTokenItem[] } | null;
        if (reqGen !== tokensReqGenRef.current || controller?.signal.aborted) return;
        if (!res.ok || !data) {
          throw new Error(resolveErrorMessage(data, '读取令牌列表失败，请重试。'));
        }
        setTokensItems(Array.isArray(data.items) ? data.items.filter((t) => !t.revoked) : []);
      } catch (err) {
        if (
          reqGen !== tokensReqGenRef.current ||
          controller?.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return;
        }
        setTokensError(err instanceof Error ? err.message : '读取令牌列表失败，请重试。');
        setTokensItems([]);
      } finally {
        if (reqGen === tokensReqGenRef.current) {
          tokensAbortRef.current = null;
          setTokensLoading(false);
        }
      }
    },
    [apiFetch],
  );

  const closeTokensModal = useCallback(() => {
    tokensAbortRef.current?.abort();
    tokensAbortRef.current = null;
    tokensReqGenRef.current += 1;
    setTokensLoading(false);
    setTokensTarget(null);
    setTokensItems([]);
    setTokensError('');
    setTokensConfirmRevokeAll(false);
  }, []);

  const openTokensModal = (user: ServerUserItem) => {
    setTokensTarget(user);
    setTokensItems([]);
    setTokensError('');
    setTokensConfirmRevokeAll(false);
    void loadUserTokens(user);
  };

  const handleRevokeAllTokens = async () => {
    if (!tokensTarget || tokensRevokingAll) return;
    setTokensRevokingAll(true);
    setTokensError('');
    try {
      const res = await apiFetch(
        `/api/server/users/${encodeURIComponent(tokensTarget.id)}/mcp-tokens/revoke-all`,
        { method: 'POST' },
      );
      const data = (await res.json().catch(() => null)) as { revoked?: number } | null;
      if (!res.ok) {
        setTokensError(resolveErrorMessage(data, '吊销令牌失败，请重试。'));
        return;
      }
      setTokensConfirmRevokeAll(false);
      notifyToast(`已吊销 ${tokensTarget.username} 的全部令牌（${data?.revoked ?? 0} 条）`, {
        tone: 'info',
      });
      await Promise.all([loadUserTokens(tokensTarget), loadUsers({ silent: true })]);
    } catch (err) {
      setTokensError(err instanceof Error ? err.message : '吊销令牌失败，请重试。');
    } finally {
      setTokensRevokingAll(false);
    }
  };

  const handleToggleUser = async (user: ServerUserItem) => {
    setRowBusyId(user.id);
    setActionError('');
    try {
      const res = await apiFetch(`/api/server/users/${encodeURIComponent(user.id)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: !user.enabled }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setActionError(resolveErrorMessage(data, '更新账号状态失败，请重试。'));
        return;
      }
      notifyToast(user.enabled ? `已禁用 ${user.username}` : `已启用 ${user.username}`, {
        tone: user.enabled ? 'info' : 'success',
      });
      await loadUsers({ silent: true });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '更新账号状态失败，请重试。');
    } finally {
      setRowBusyId(null);
    }
  };

  const executeConfirmedAction = async () => {
    if (!confirmPending || confirmBusy) return;
    const { kind, user } = confirmPending;
    setConfirmBusy(true);
    setActionError('');
    try {
      if (kind === 'toggle') {
        await handleToggleUser(user);
        setConfirmPending(null);
        return;
      }
      if (kind === 'force-logout') {
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(user.id)}/force-logout`,
          { method: 'POST' },
        );
        const data = (await res.json().catch(() => null)) as { revoked_sessions?: number } | null;
        if (!res.ok) {
          setActionError(resolveErrorMessage(data, '强制下线失败，请重试。'));
          setConfirmPending(null);
          return;
        }
        notifyToast(
          `已强制 ${user.username} 下线（撤销 ${data?.revoked_sessions ?? 0} 个会话）`,
          { tone: 'info' },
        );
        setConfirmPending(null);
        await loadUsers({ silent: true });
        return;
      }
      if (kind === 'hibernate') {
        const res = await apiFetch(
          `/api/server/users/${encodeURIComponent(user.id)}/hibernate`,
          { method: 'POST' },
        );
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const msg = resolveErrorMessage(data, '休眠实例失败，请重试。');
          setActionError(msg);
          notifyToast(msg, { tone: 'error' });
          setConfirmPending(null);
          return;
        }
        notifyToast(`已休眠 ${user.username} 的运行实例`, { tone: 'info' });
        setConfirmPending(null);
        await loadUsers({ silent: true });
        return;
      }
      if (kind === 'delete') {
        const res = await apiFetch(`/api/server/users/${encodeURIComponent(user.id)}`, {
          method: 'DELETE',
        });
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          setActionError(resolveErrorMessage(data, '删除账号失败，请重试。'));
          setConfirmPending(null);
          return;
        }
        notifyToast(`已删除用户 ${user.username}`, { tone: 'info' });
        setConfirmPending(null);
        await loadUsers({ silent: true });
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '操作失败，请重试。');
      setConfirmPending(null);
    } finally {
      setConfirmBusy(false);
    }
  };

  const columns: DataTableColumn[] = [
    { key: 'user', label: '用户 / 邮箱' },
    { key: 'status', label: '状态' },
    { key: 'bridge', label: '本机数据源' },
    { key: 'last_active', label: '最近活跃', sortable: true },
    { key: 'sessions_mcp', label: '会话 / MCP', align: 'right' },
    { key: 'storage', label: '空间', align: 'right' },
    { key: 'actions', label: '操作', align: 'right' },
  ];

  const rows: DataTableRow[] = filteredUsers.map((user) => {
    const isPrimary = Boolean(user.primary || (primaryUserId && user.id === primaryUserId));
    const isSelf =
      (Boolean(currentUserId) && user.id === currentUserId) ||
      (Boolean(currentAccount?.username) && user.username === currentAccount?.username);
    const expired = isAccountExpired(user);
    const busyRow = rowBusyId === user.id;

    let statusBadge: React.ReactNode;
    if (!user.enabled) {
      statusBadge = <Badge size="sm" tone="neutral">已禁用</Badge>;
    } else if (expired) {
      statusBadge = <Badge size="sm" tone="danger">已过期</Badge>;
    } else if (user.runtime_status === 'running') {
      statusBadge = <Badge size="sm" tone="info">运行中</Badge>;
    } else if (user.runtime_status === 'hibernated') {
      statusBadge = <Badge size="sm" tone="neutral">已休眠</Badge>;
    } else {
      statusBadge = <Badge size="sm" tone="neutral">已停止</Badge>;
    }

    const bridgeOnline = Boolean(user.data_bridge?.online);
    const bridgeSources = Array.isArray(user.data_bridge?.sources)
      ? user.data_bridge.sources
      : [];
    const bridgeTooltip = bridgeOnline
      ? bridgeSources.length > 0
        ? `已连数据源：${bridgeSources.join(', ')}`
        : '本机数据源已连接'
      : '未连接本机数据源';

    const usedBytes = typeof user.storage_bytes === 'number' ? user.storage_bytes : null;
    const quotaBytes = typeof user.quota_bytes === 'number' && user.quota_bytes > 0 ? user.quota_bytes : null;
    const ratio = usedBytes !== null && quotaBytes !== null ? Math.min(1, usedBytes / quotaBytes) : 0;
    const rawRatio = usedBytes !== null && quotaBytes !== null ? usedBytes / quotaBytes : 0;
    const storageTone = rawRatio >= 1 ? 'danger' : rawRatio >= 0.8 ? 'warning' : 'normal';

    const activeSessions = user.active_sessions ?? 0;
    const mcpTokensCount = user.mcp_tokens_count ?? 0;
    const lastActiveFull = formatFullTimestamp(user.last_active_at);
    const expSec = parseEpochSec(user.expires_at ?? null);
    const mcpDisabled = user.allow_mcp_harness === false;
    const customModelsDisabled = user.allow_custom_models === false;
    const hasPolicyCue = mcpDisabled || customModelsDisabled || expSec !== null;

    return {
      id: user.id,
      sortValues: {
        last_active: parseEpochSec(user.last_active_at) ?? 0,
      },
      cells: {
        user: (
          <div className="rwb-users-identity">
            <div className="rwb-users-name-line">
              <strong className="rwb-users-username" data-tooltip={user.username}>
                {user.username}
              </strong>
              {isPrimary ? (
                <Badge size="sm" tone="info">主控</Badge>
              ) : user.role === 'admin' ? (
                <Badge size="sm" tone="neutral">管理员</Badge>
              ) : null}
              {user.user_group ? (
                <Badge size="sm" tone="neutral">{user.user_group}</Badge>
              ) : null}
              {user.must_change_password ? (
                <Badge size="sm" tone="warning" data-tooltip="下次登录须修改初始密码">
                  待改密
                </Badge>
              ) : null}
            </div>
            <div className="rwb-users-email-line">
              <span
                className="rwb-users-email"
                data-tooltip={user.email || undefined}
              >
                {user.email || '—'}
              </span>
              <button
                type="button"
                className="rwb-users-inline-edit"
                data-tooltip="编辑邮箱"
                aria-label={`编辑 ${user.username} 的邮箱`}
                disabled={busyRow}
                onClick={() => openEmailModal(user)}
              >
                <ShellIcon name="pencil" />
              </button>
            </div>
            {hasPolicyCue ? (
              <div className="rwb-users-policy-cues">
                {mcpDisabled ? (
                  <Badge size="sm" tone="warning" data-tooltip="已关闭外部 Harness / MCP 接入">
                    MCP 关
                  </Badge>
                ) : null}
                {customModelsDisabled ? (
                  <Badge size="sm" tone="warning" data-tooltip="已禁用自定义模型修改">
                    禁自定模型
                  </Badge>
                ) : null}
                {expSec !== null ? (
                  <Badge
                    size="sm"
                    tone={expired ? 'danger' : 'neutral'}
                    data-tooltip={`账号有效期至 ${formatFullTimestamp(expSec) || formatShortDate(expSec)}`}
                  >
                    {expired ? '已过期' : `至 ${formatShortDate(expSec)}`}
                  </Badge>
                ) : null}
              </div>
            ) : null}
          </div>
        ),
        status: statusBadge,
        bridge: (
          <span className="rwb-users-bridge" data-tooltip={bridgeTooltip}>
            <span
              className={`rwb-users-dot${bridgeOnline ? ' is-online' : ''}`}
              aria-hidden="true"
            />
            <span>
              {bridgeOnline
                ? `已连 ${formatPlatformLabel(user.data_bridge?.platform)} · ${user.data_bridge?.sources_count ?? bridgeSources.length} 源`
                : '离线'}
            </span>
          </span>
        ),
        last_active: (
          <span className="rwb-users-mono rwb-users-muted" data-tooltip={lastActiveFull}>
            {formatShortRelativeTime(user.last_active_at)}
          </span>
        ),
        sessions_mcp: (
          <button
            type="button"
            className="rwb-users-link-btn rwb-users-mono"
            data-tooltip="查看并管理 MCP 令牌"
            aria-label={`管理 ${user.username} 的 MCP 令牌`}
            disabled={busyRow}
            onClick={() => openTokensModal(user)}
          >
            {activeSessions} · {mcpTokensCount}
          </button>
        ),
        storage:
          usedBytes !== null && quotaBytes !== null ? (
            <div className="rwb-users-storage" data-tooltip={`已用 ${formatMbValue(usedBytes)} MB / 配额 ${formatMbValue(quotaBytes)} MB`}>
              <span className="rwb-users-mono">
                {formatMbValue(usedBytes)} / {formatMbValue(quotaBytes)} MB
              </span>
              <span className="rwb-users-quota-track" aria-hidden="true">
                <span
                  className="rwb-users-quota-fill"
                  data-tone={storageTone}
                  style={{ width: `${Math.round(ratio * 100)}%` }}
                />
              </span>
            </div>
          ) : (
            <span className="rwb-users-muted">—</span>
          ),
        actions: (
          <div className="rwb-users-row-actions">
            {user.enabled && user.runtime_status === 'running' ? (
              <Button
                variant="ghost"
                size="sm"
                disabled={busyRow || isPrimary || isSelf}
                data-tooltip={
                  isPrimary
                    ? '主控账号不可休眠'
                    : isSelf
                      ? '不能休眠当前账号'
                      : '休眠实例以释放内存'
                }
                onClick={() => setConfirmPending({ kind: 'hibernate', user })}
              >
                休眠
              </Button>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              disabled={busyRow}
              data-tooltip="配置空间配额、MCP/模型权限与有效期"
              onClick={() => openGovernanceModal(user)}
            >
              配额与权限
            </Button>
            {activeSessions > 0 && !isSelf ? (
              <Button
                variant="ghost"
                size="sm"
                disabled={busyRow}
                data-tooltip="清除全部设备登录会话"
                onClick={() => setConfirmPending({ kind: 'force-logout', user })}
              >
                强退
              </Button>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              disabled={busyRow}
              onClick={() => openPasswordModal(user)}
            >
              重置密码
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={busyRow || isPrimary || isSelf}
              data-tooltip={isPrimary ? '主控账号不可禁用' : isSelf ? '不能禁用当前账号' : undefined}
              onClick={() => {
                if (user.enabled) {
                  setConfirmPending({ kind: 'toggle', user });
                } else {
                  void handleToggleUser(user);
                }
              }}
            >
              {user.enabled ? '禁用' : '启用'}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="rwb-users-danger-btn"
              disabled={busyRow || isPrimary || isSelf}
              data-tooltip={isPrimary ? '主控账号不可删除' : isSelf ? '不能删除当前账号' : undefined}
              onClick={() => setConfirmPending({ kind: 'delete', user })}
            >
              删除
            </Button>
          </div>
        ),
      },
    };
  });

  const hasActiveFilter = Boolean(searchQuery.trim()) || statusFilter !== 'all';

  return (
    <div className="rwb-users-console" data-users-console="">
      <header className="rwb-users-header">
        <div className="rwb-users-title-group">
          <h2 className="rwb-users-title">用户管理</h2>
          <span className="rwb-users-summary-pill rwb-users-mono">
            活跃租户 {summary.runningCount} / {summary.maxInstances} · 本机数据源在线 {summary.bridgeOnlineCount} · 共 {summary.totalCount} 人
            {summary.idleTimeoutLabel ? ` · 空闲休眠 ${summary.idleTimeoutLabel}` : ''}
          </span>
        </div>
        <div className="rwb-users-header-actions">
          <RefreshButton
            size="sm"
            loading={refreshing}
            disabled={loading && users.length === 0}
            onClick={() => void loadUsers({ silent: true })}
          />
          <Button variant="secondary" size="sm" onClick={openBatchModal}>
            批量导入
          </Button>
          <Button variant="primary" size="sm" onClick={openCreateModal}>
            新建用户
          </Button>
        </div>
      </header>

      <div className="rwb-users-toolbar">
        <label className="rwb-users-search">
          <ShellIcon name="search" />
          <input
            type="search"
            value={searchQuery}
            placeholder="搜索用户名或邮箱…"
            aria-label="搜索用户名或邮箱"
            onChange={(e) => setSearchQuery(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape' && searchQuery) {
                e.preventDefault();
                e.stopPropagation();
                setSearchQuery('');
              }
            }}
          />
          {searchQuery ? (
            <button
              type="button"
              className="rwb-users-search-clear"
              aria-label="清空搜索"
              data-tooltip="清空搜索"
              onClick={() => setSearchQuery('')}
            >
              ×
            </button>
          ) : null}
        </label>
        <SegmentedControl
          label="状态筛选"
          hideLegend
          size="sm"
          value={statusFilter}
          options={FILTER_OPTIONS}
          onChange={(val) => setStatusFilter(val as UserFilterStatus)}
        />
      </div>

      {actionError ? (
        <StatusBanner tone="danger" onDismiss={() => setActionError('')}>
          {actionError}
        </StatusBanner>
      ) : null}

      {loading && users.length === 0 ? (
        <StateView variant="loading" layout="table" title="正在加载用户列表…" />
      ) : error && users.length === 0 ? (
        <StateView
          variant="error"
          title="加载用户列表失败"
          action={
            <Button variant="secondary" size="sm" onClick={() => void loadUsers()}>
              重试
            </Button>
          }
        >
          <p>{error}</p>
        </StateView>
      ) : filteredUsers.length === 0 ? (
        <StateView
          variant="empty"
          title={hasActiveFilter ? '没有匹配当前筛选条件的用户' : '暂无用户'}
          action={
            hasActiveFilter ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setSearchQuery('');
                  setStatusFilter('all');
                }}
              >
                清空筛选
              </Button>
            ) : undefined
          }
        >
          <p>{hasActiveFilter ? '调整搜索关键词或状态筛选后重试。' : '点击右上角「新建用户」创建团队成员账号。'}</p>
        </StateView>
      ) : (
        <DataTable
          columns={columns}
          rows={rows}
          ariaLabel="团队用户管理列表"
          dense
          className="rwb-users-table-wrap"
        />
      )}

      {/* Create User Modal */}
      <GlassModal
        title="新建用户"
        open={createOpen}
        size="sm"
        onClose={closeCreateModal}
        footer={
          createdCredential ? (
            <Button variant="primary" size="sm" onClick={closeCreateModal}>
              完成
            </Button>
          ) : (
            <>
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
            </>
          )
        }
      >
        {createdCredential ? (
          <div className="rwb-users-modal-stack">
            <StatusBanner tone="success">账号已创建，初始密码仅展示这一次，请及时复制交付。</StatusBanner>
            <div className="rwb-users-cred-box">
              <div className="rwb-users-cred-row">
                <span className="rwb-users-muted">用户名</span>
                <strong className="rwb-users-mono">{createdCredential.username}</strong>
              </div>
              {createdCredential.email ? (
                <div className="rwb-users-cred-row">
                  <span className="rwb-users-muted">邮箱</span>
                  <span className="rwb-users-mono">{createdCredential.email}</span>
                </div>
              ) : null}
              <div className="rwb-users-cred-row">
                <span className="rwb-users-muted">初始密码</span>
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
            <div className="rwb-users-gov-toggles">
              <ToggleSwitch
                checked={createMustChange}
                onChange={(e) => setCreateMustChange(e.currentTarget.checked)}
                label="首次登录强制修改密码"
              />
            </div>
          </form>
        )}
      </GlassModal>

      {/* Batch Import Modal */}
      <GlassModal
        title="批量导入用户"
        open={batchOpen}
        size="md"
        onClose={closeBatchModal}
        footer={
          batchResult ? (
            <Button variant="primary" size="sm" onClick={closeBatchModal}>
              完成
            </Button>
          ) : (
            <>
              <Button variant="ghost" size="sm" onClick={closeBatchModal}>
                取消
              </Button>
              <Button
                type="submit"
                form="rwb-users-batch-form"
                variant="primary"
                size="sm"
                pending={batchBusy}
              >
                开始导入
              </Button>
            </>
          )
        }
      >
        {batchResult ? (
          <div className="rwb-users-modal-stack">
            <div className="rwb-users-batch-head">
              <span className="rwb-users-muted">
                成功 {batchResult.created.length} 条 · 失败 {batchResult.errors.length} 条
              </span>
              {batchResult.created.length > 0 ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    const lines = batchResult.created.map(
                      (item) =>
                        `${item.username}\t${item.temporary_password || ''}\t${item.email || ''}\t${item.role}`,
                    );
                    void copyToClipboard(lines.join('\n'), '已复制全部初始凭据');
                  }}
                >
                  复制全部
                </Button>
              ) : null}
            </div>
            {batchResult.created.length > 0 ? (
              <DataTable
                dense
                ariaLabel="批量导入结果"
                columns={[
                  { key: 'username', label: '用户名' },
                  { key: 'email', label: '邮箱' },
                  { key: 'role', label: '角色' },
                  { key: 'password', label: '一次性密码' },
                ]}
                rows={batchResult.created.map((item) => ({
                  id: item.id || item.username,
                  cells: {
                    username: <strong className="rwb-users-mono">{item.username}</strong>,
                    email: <span className="rwb-users-muted">{item.email || '—'}</span>,
                    role: item.role === 'admin' ? '管理员' : '普通用户',
                    password: <code className="rwb-users-mono">{item.temporary_password || '—'}</code>,
                  },
                }))}
              />
            ) : null}
            {batchResult.errors.length > 0 ? (
              <StatusBanner tone="warning">
                {batchResult.errors
                  .map((item) => `第 ${item.line ?? '?'} 行${item.username ? ` (${item.username})` : ''}: ${item.error}`)
                  .join('；')}
              </StatusBanner>
            ) : null}
          </div>
        ) : (
          <form id="rwb-users-batch-form" className="rwb-users-modal-form" onSubmit={handleBatchSubmit}>
            {batchError ? <StatusBanner tone="danger">{batchError}</StatusBanner> : null}
            <Field
              label="导入清单（每行一条，最多 100 行）"
              description="格式：username,email,role[,password]（留空密码将自动生成随机密码）"
              required
            >
              {(attrs) => (
                <textarea
                  {...attrs}
                  rows={6}
                  spellCheck={false}
                  className="rwb-users-textarea"
                  placeholder={'alice,alice@example.com,user\nbob,bob@example.com,admin'}
                  value={batchText}
                  onChange={(e) => setBatchText(e.currentTarget.value)}
                />
              )}
            </Field>
            <div className="rwb-users-gov-toggles">
              <ToggleSwitch
                checked={batchMustChange}
                onChange={(e) => setBatchMustChange(e.currentTarget.checked)}
                label="首次登录强制修改密码"
              />
            </div>
          </form>
        )}
      </GlassModal>

      {/* Edit Email Modal */}
      <GlassModal
        title={emailTarget ? `编辑邮箱 · ${emailTarget.username}` : '编辑邮箱'}
        open={Boolean(emailTarget)}
        size="sm"
        onClose={() => {
          setEmailTarget(null);
          setEmailError('');
        }}
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setEmailTarget(null);
                setEmailError('');
              }}
            >
              取消
            </Button>
            <Button
              type="submit"
              form="rwb-users-email-form"
              variant="primary"
              size="sm"
              pending={emailBusy}
            >
              保存
            </Button>
          </>
        }
      >
        <form id="rwb-users-email-form" className="rwb-users-modal-form" onSubmit={handleEmailSubmit}>
          {emailError ? <StatusBanner tone="danger">{emailError}</StatusBanner> : null}
          <Field label="绑定邮箱" description="留空保存可清除绑定邮箱。">
            {(attrs) => (
              <input
                {...attrs}
                type="email"
                autoComplete="off"
                placeholder="name@example.com"
                value={emailInput}
                onChange={(e) => setEmailInput(e.currentTarget.value)}
              />
            )}
          </Field>
        </form>
      </GlassModal>

      {/* Reset Password Modal */}
      <GlassModal
        title={passwordTarget ? `重置密码 · ${passwordTarget.username}` : '重置密码'}
        open={Boolean(passwordTarget)}
        size="sm"
        onClose={() => {
          setPasswordTarget(null);
          setPasswordInput('');
          setPasswordError('');
        }}
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setPasswordTarget(null);
                setPasswordInput('');
                setPasswordError('');
              }}
            >
              取消
            </Button>
            <Button
              type="submit"
              form="rwb-users-pw-form"
              variant="primary"
              size="sm"
              pending={passwordBusy}
            >
              保存密码
            </Button>
          </>
        }
      >
        <form id="rwb-users-pw-form" className="rwb-users-modal-form" onSubmit={handlePasswordSubmit}>
          {passwordError ? <StatusBanner tone="danger">{passwordError}</StatusBanner> : null}
          <Field label="新密码" description="保存后将立即撤销该用户全部现有会话。" required>
            {(attrs) => (
              <div className="rwb-users-pw-field">
                <SecretInput
                  {...attrs}
                  placeholder="至少 8 个字符"
                  value={passwordInput}
                  onChange={(e) => setPasswordInput(e.currentTarget.value)}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setPasswordInput(generateRandomPassword())}
                >
                  随机生成
                </Button>
              </div>
            )}
          </Field>
          <div className="rwb-users-gov-toggles">
            <ToggleSwitch
              checked={passwordMustChange}
              onChange={(e) => setPasswordMustChange(e.currentTarget.checked)}
              label="下次登录强制修改密码"
            />
          </div>
        </form>
      </GlassModal>

      {/* MCP Tokens Modal */}
      <GlassModal
        title={tokensTarget ? `MCP 令牌 · ${tokensTarget.username}` : 'MCP 令牌'}
        open={Boolean(tokensTarget)}
        size="md"
        onClose={closeTokensModal}
        footer={
          <>
            {tokensItems.length > 0 ? (
              tokensConfirmRevokeAll ? (
                <div className="rwb-users-confirm-inline">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={tokensRevokingAll}
                    onClick={() => setTokensConfirmRevokeAll(false)}
                  >
                    取消
                  </Button>
                  <Button
                    variant="danger"
                    size="sm"
                    pending={tokensRevokingAll}
                    onClick={() => void handleRevokeAllTokens()}
                  >
                    确认吊销 ({tokensItems.length})
                  </Button>
                </div>
              ) : (
                <Button
                  variant="danger"
                  size="sm"
                  onClick={() => setTokensConfirmRevokeAll(true)}
                >
                  一键吊销全部令牌
                </Button>
              )
            ) : null}
            <Button
              variant="secondary"
              size="sm"
              onClick={closeTokensModal}
            >
              关闭
            </Button>
          </>
        }
      >
        <div className="rwb-users-modal-stack">
          {tokensError ? <StatusBanner tone="danger">{tokensError}</StatusBanner> : null}
          {tokensLoading ? (
            <StateView variant="loading" layout="table" title="正在读取令牌…" />
          ) : tokensItems.length === 0 ? (
            <StateView variant="empty" title="暂无有效 MCP 令牌">
              <p>该用户当前没有活跃的个人访问令牌。</p>
            </StateView>
          ) : (
            <DataTable
              dense
              ariaLabel="用户 MCP 令牌列表"
              columns={[
                { key: 'label', label: '名称' },
                { key: 'prefix', label: '前缀' },
                { key: 'created', label: '创建' },
                { key: 'last_used', label: '最近使用' },
              ]}
              rows={tokensItems.map((tok) => ({
                id: tok.id,
                cells: {
                  label: <span>{tok.label || '未命名'}</span>,
                  prefix: <code className="rwb-users-mono">{tok.token_prefix}…</code>,
                  created: (
                    <span className="rwb-users-mono rwb-users-muted" data-tooltip={formatFullTimestamp(tok.created_at)}>
                      {formatShortRelativeTime(tok.created_at, '—')}
                    </span>
                  ),
                  last_used: (
                    <span className="rwb-users-mono rwb-users-muted" data-tooltip={formatFullTimestamp(tok.last_used_at)}>
                      {formatShortRelativeTime(tok.last_used_at, '未使用')}
                    </span>
                  ),
                },
              }))}
            />
          )}
        </div>
      </GlassModal>

      {/* Governance & Quota Modal */}
      {(() => {
        const govIsPrimary = Boolean(
          govTarget && (govTarget.primary || (primaryUserId && govTarget.id === primaryUserId)),
        );
        return (
          <GlassModal
            title={govTarget ? `配额与权限 · ${govTarget.username}` : '配额与权限'}
            open={Boolean(govTarget)}
            size="sm"
            onClose={() => {
              if (!govBusy) {
                setGovTarget(null);
                setGovError('');
              }
            }}
            footer={
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={govBusy}
                  onClick={() => {
                    setGovTarget(null);
                    setGovError('');
                  }}
                >
                  取消
                </Button>
                <Button
                  type="submit"
                  form="rwb-users-gov-form"
                  variant="primary"
                  size="sm"
                  pending={govBusy}
                >
                  保存配置
                </Button>
              </>
            }
          >
            <form id="rwb-users-gov-form" className="rwb-users-modal-form" onSubmit={handleGovernanceSubmit}>
              {govError ? <StatusBanner tone="danger">{govError}</StatusBanner> : null}
              <Field label="空间配额 (MB)" description="范围 50 – 51200 MB（50 GB），默认 500 MB。" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    type="number"
                    min={50}
                    max={51200}
                    step={1}
                    disabled={govBusy}
                    value={quotaMbInput}
                    onChange={(e) => setQuotaMbInput(e.currentTarget.value)}
                  />
                )}
              </Field>
              <div className="rwb-users-quota-presets" role="group" aria-label="快捷配额预设">
                {[500, 1024, 2048].map((presetMb) => {
                  const active = Number(quotaMbInput) === presetMb;
                  return (
                    <Button
                      key={presetMb}
                      size="sm"
                      variant={active ? 'secondary' : 'ghost'}
                      pressed={active}
                      disabled={govBusy}
                      onClick={() => setQuotaMbInput(String(presetMb))}
                    >
                      {presetMb} MB
                    </Button>
                  );
                })}
              </div>

              <div className="rwb-users-gov-toggles">
                <ToggleSwitch
                  label="允许外部 Harness / MCP 接入"
                  description={
                    govIsPrimary
                      ? '主控账号始终保留外部 MCP 接入权限。'
                      : '关闭后禁止调用 /mcp/harness，本机数据源 PAT 仍可用。'
                  }
                  checked={govIsPrimary ? true : govAllowMcp}
                  disabled={govBusy || govIsPrimary}
                  onChange={(e) => setGovAllowMcp(e.currentTarget.checked)}
                />
                <ToggleSwitch
                  label="允许自定义模型服务"
                  description="关闭后仅可使用默认模型，禁止新增或修改模型服务商。"
                  checked={govAllowCustomModels}
                  disabled={govBusy}
                  onChange={(e) => setGovAllowCustomModels(e.currentTarget.checked)}
                />
              </div>

              <Field label="所属分组" description="可选（如：权益组、固收组、量化组），用于按组分发团队模板与标的池。">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="text"
                    maxLength={32}
                    placeholder="留空表示未分组"
                    disabled={govBusy}
                    value={govUserGroup}
                    onChange={(e) => setGovUserGroup(e.currentTarget.value)}
                  />
                )}
              </Field>

              <Field
                label="账号有效期"
                description={govIsPrimary ? '主控账号永久有效。' : undefined}
              >
                {(attrs) => (
                  <div className="rwb-users-expiry-row">
                    <Select
                      {...attrs}
                      value={govIsPrimary ? 'forever' : govExpiryPreset}
                      disabled={govBusy || govIsPrimary}
                      onChange={(e) => {
                        const next = e.currentTarget.value as ExpiryPreset;
                        setGovExpiryPreset(next);
                        if (next === 'custom' && !govCustomDate) {
                          setGovCustomDate(
                            formatDateInputValue(Math.floor(Date.now() / 1000) + 30 * 86400),
                          );
                        }
                      }}
                    >
                      <option value="forever">永久有效</option>
                      <option value="7d">7 天</option>
                      <option value="30d">30 天</option>
                      <option value="90d">90 天</option>
                      <option value="custom">自定义日期</option>
                    </Select>
                    {!govIsPrimary && govExpiryPreset === 'custom' ? (
                      <input
                        type="date"
                        className="rwb-users-date-input"
                        aria-label="自定义到期日期"
                        value={govCustomDate}
                        disabled={govBusy}
                        onChange={(e) => setGovCustomDate(e.currentTarget.value)}
                      />
                    ) : null}
                  </div>
                )}
              </Field>
            </form>
          </GlassModal>
        );
      })()}

      {/* Confirm Destructive Action Modal */}
      <GlassModal
        title={
          confirmPending?.kind === 'delete'
            ? '确认删除用户'
            : confirmPending?.kind === 'force-logout'
              ? '确认强制下线'
              : confirmPending?.kind === 'hibernate'
                ? '确认休眠实例'
                : '确认禁用账号'
        }
        open={Boolean(confirmPending)}
        size="sm"
        onClose={() => {
          if (!confirmBusy) setConfirmPending(null);
        }}
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              disabled={confirmBusy}
              onClick={() => setConfirmPending(null)}
            >
              取消
            </Button>
            <Button
              variant={confirmPending?.kind === 'hibernate' ? 'primary' : 'danger'}
              size="sm"
              pending={confirmBusy}
              onClick={() => void executeConfirmedAction()}
            >
              {confirmPending?.kind === 'delete'
                ? '确认删除'
                : confirmPending?.kind === 'force-logout'
                  ? '确认强退'
                  : confirmPending?.kind === 'hibernate'
                    ? '确认休眠'
                    : '确认禁用'}
            </Button>
          </>
        }
      >
        <p className="rwb-users-confirm-copy">
          {confirmPending?.kind === 'delete'
            ? `确定永久删除用户「${confirmPending.user.username}」？其全部会话与 MCP 令牌将被立即撤销。`
            : confirmPending?.kind === 'force-logout'
              ? `确定强制「${confirmPending.user.username}」下线？将撤销其全部 ${confirmPending.user.active_sessions ?? 0} 个登录会话。`
              : confirmPending?.kind === 'hibernate'
                ? `确定休眠「${confirmPending.user.username}」的运行实例？内存将被释放，用户下次访问时自动拉起。`
                : `确定禁用「${confirmPending?.user.username ?? ''}」？禁用后将撤销其登录并停止运行实例。`}
        </p>
      </GlassModal>
    </div>
  );
}
