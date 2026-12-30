import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Button, SecretInput, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { AccessTerminalsPanel, LocalDataBridgeSection, withBase } from '../AccountHistoryWorkspace';
import type { SettingsWorkbenchProps } from './types';

export function AccountSettingsTab({
  account,
}: {
  account: NonNullable<SettingsWorkbenchProps['account']>;
}) {
  const basePath = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
  const [signingOut, setSigningOut] = useState(false);
  const [actionError, setActionError] = useState('');
  const [actionNotice, setActionNotice] = useState('');
  const [pwOpen, setPwOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [pwBusy, setPwBusy] = useState(false);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const [sessionsRefreshTick, setSessionsRefreshTick] = useState(0);
  const [mcpEnabled, setMcpEnabled] = useState(account.mcp_readonly_enabled === true);
  const [stats, setStats] = useState<{
    loading: boolean;
    activeSessions: number | null;
  }>({
    loading: true,
    activeSessions: null,
  });

  const initial = Array.from(String(account.username || 'A'))[0]?.toLocaleUpperCase() || 'A';
  const roleLabel = account.role === 'admin' ? '管理员' : '普通用户';

  useEffect(() => {
    let alive = true;
    const loadStats = async () => {
      try {
        const res = await fetch(`${basePath}/api/server/me`, { credentials: 'same-origin' });
        const meData = res.ok ? await res.json() : null;
        if (!alive) return;
        if (typeof meData?.mcp_readonly_enabled === 'boolean') {
          setMcpEnabled(meData.mcp_readonly_enabled);
        }
        setStats({
          loading: false,
          activeSessions:
            typeof meData?.active_sessions === 'number' ? meData.active_sessions : 1,
        });
      } catch {
        if (!alive) return;
        setStats({ loading: false, activeSessions: 1 });
      }
    };
    void loadStats();
    return () => {
      alive = false;
    };
  }, [basePath]);

  const handleLogout = async () => {
    if (signingOut) return;
    setSigningOut(true);
    setActionError('');
    try {
      const res = await fetch(`${basePath}/api/server/logout`, {
        method: 'POST',
        credentials: 'same-origin',
      });
      if (!res.ok && res.status !== 401) throw new Error('退出登录失败，请重试。');
      try {
        sessionStorage.removeItem('rwb.bridge-landing.v1');
      } catch {
        // Ignore storage restrictions.
      }
      globalThis.location?.assign?.(`${basePath}/auth`);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '退出登录失败，请重试。');
      setSigningOut(false);
    }
  };

  const handlePasswordSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (pwBusy) return;
    setActionError('');
    setActionNotice('');
    if (!currentPassword) {
      setActionError('请输入当前密码。');
      return;
    }
    if (newPassword.length < 8) {
      setActionError('新密码至少需要 8 个字符。');
      return;
    }
    if (newPassword !== confirmPassword) {
      setActionError('两次输入的新密码不一致。');
      return;
    }
    setPwBusy(true);
    try {
      const res = await fetch(`${basePath}/api/server/me/password`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const code = data?.error?.code || data?.code || '';
        throw new Error(
          code === 'invalid_credentials'
            ? '当前密码不正确。'
            : data?.error?.message || '修改密码失败，请重试。',
        );
      }
      setPwOpen(false);
      const revoked = Number(data?.revoked_sessions || 0);
      setActionNotice(
        revoked > 0
          ? `密码已更新，并已撤销 ${revoked} 个其他设备的登录会话。`
          : '密码已更新，当前设备保持登录状态。',
      );
      setStats((prev) => ({ ...prev, activeSessions: 1 }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '修改密码失败，请重试。');
    } finally {
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setPwBusy(false);
    }
  };

  const handleRevokeOthers = async () => {
    if (revokeBusy) return;
    setRevokeBusy(true);
    setActionError('');
    setActionNotice('');
    try {
      const res = await fetch(`${basePath}/api/server/me/sessions/revoke-others`, {
        method: 'POST',
        credentials: 'same-origin',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.error?.message || '撤销其他会话失败，请重试。');
      const revoked = Number(data?.revoked || 0);
      setStats((prev) => ({
        ...prev,
        activeSessions: typeof data?.active_sessions === 'number' ? data.active_sessions : 1,
      }));
      setSessionsRefreshTick((n) => n + 1);
      setActionNotice(
        revoked > 0 ? `已撤销 ${revoked} 个其他设备的登录会话。` : '当前仅有本设备在线，无需撤销其他会话。',
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '撤销其他会话失败，请重试。');
    } finally {
      setRevokeBusy(false);
    }
  };

  const handleTerminalCountChange = useCallback((count: number) => {
    setStats((prev) =>
      prev.loading === false && prev.activeSessions === count
        ? prev
        : { ...prev, loading: false, activeSessions: count },
    );
  }, []);

  return (
    <div className="rwb-settings-stack" data-settings-account-tab="true">
      {actionError ? (
        <StatusBanner tone="danger" title="操作未完成">
          {actionError}
        </StatusBanner>
      ) : null}
      {actionNotice ? (
        <StatusBanner tone="success" title="已完成">
          {actionNotice}
        </StatusBanner>
      ) : null}

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">账号与安全</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-account-identity">
              <span className="rwb-sp-account-avatar" aria-hidden="true">
                {initial}
              </span>
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title rwb-sp-account-name-line">
                  <span>{account.username}</span>
                  <span className="rwb-sp-status-pill is-configured">{roleLabel}</span>
                </span>
                <span className="rwb-sp-row-desc">
                  当前登录账号{account.primary ? ' · 原常驻实例主账号' : ''}
                </span>
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn is-danger"
                disabled={signingOut}
                onClick={() => void handleLogout()}
              >
                {signingOut ? '退出中…' : '退出登录'}
              </button>
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">登录密码</span>
              <span className="rwb-sp-row-desc">
                支持自助修改当前账号密码（至少 8 位），保存后自动撤销其他设备登录。
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                onClick={() => {
                  setPwOpen((prev) => !prev);
                  setActionError('');
                  setActionNotice('');
                }}
              >
                {pwOpen ? '收起' : '修改密码'}
              </button>
            </div>
          </div>

          {pwOpen ? (
            <form
              className="rwb-sp-subpanel rwb-sp-account-pw-form"
              onSubmit={(e) => void handlePasswordSubmit(e)}
            >
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">当前密码</span>
                  <span className="rwb-sp-row-desc">验证当前账号身份后才允许更新。</span>
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    type="password"
                    className="rwb-sp-input rwb-sp-account-pw-input"
                    aria-label="当前密码"
                    autoComplete="current-password"
                    value={currentPassword}
                    disabled={pwBusy}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                    placeholder="输入当前密码"
                    required
                  />
                </div>
              </div>
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">新密码</span>
                  <span className="rwb-sp-row-desc">至少 8 个字符，保存后仅本地哈希存储。</span>
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    type="password"
                    className="rwb-sp-input rwb-sp-account-pw-input"
                    aria-label="新密码"
                    autoComplete="new-password"
                    minLength={8}
                    maxLength={1024}
                    value={newPassword}
                    disabled={pwBusy}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="输入至少 8 位新密码"
                    required
                  />
                </div>
              </div>
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">确认新密码</span>
                  <span className="rwb-sp-row-desc">再次输入新密码以避免拼写错误。</span>
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    type="password"
                    className="rwb-sp-input rwb-sp-account-pw-input"
                    aria-label="确认新密码"
                    autoComplete="new-password"
                    minLength={8}
                    maxLength={1024}
                    value={confirmPassword}
                    disabled={pwBusy}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="再次输入新密码"
                    required
                  />
                </div>
              </div>
              <div className="rwb-sp-row rwb-sp-account-pw-footer">
                <div className="rwb-sp-account-pw-actions">
                  <button
                    type="button"
                    className="rwb-sp-btn"
                    disabled={pwBusy}
                    onClick={() => {
                      setPwOpen(false);
                      setCurrentPassword('');
                      setNewPassword('');
                      setConfirmPassword('');
                    }}
                  >
                    取消
                  </button>
                  <button type="submit" className="rwb-sp-btn is-primary" disabled={pwBusy}>
                    {pwBusy ? '保存中…' : '保存新密码'}
                  </button>
                </div>
              </div>
            </form>
          ) : null}

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">登录设备</span>
              <span className="rwb-sp-row-desc">
                {stats.loading
                  ? '正在读取在线设备数…'
                  : `当前在线 ${stats.activeSessions ?? 1} 台设备 · 支持随时撤销其他设备的登录会话。`}
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                disabled={revokeBusy}
                onClick={() => void handleRevokeOthers()}
              >
                {revokeBusy ? '处理中…' : '撤销其他设备'}
              </button>
            </div>
          </div>

          {account.role === 'admin' ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">成员与权限管理</span>
                <span className="rwb-sp-row-desc">
                  邀请新成员、停用账号或重置其他用户的登录密码。
                </span>
              </div>
              <div className="rwb-sp-row-control">
                <a className="rwb-sp-btn" href="#/settings/users">
                  前往用户管理
                </a>
              </div>
            </div>
          ) : null}
        </div>
      </div>

      <AccessTerminalsPanel
        refreshTick={sessionsRefreshTick}
        onCountChange={handleTerminalCountChange}
      />

      <LocalDataBridgeSection
        mcpEnabled={mcpEnabled}
        allowMcpHarness={account.permissions?.allow_mcp_harness}
        refreshTick={0}
        showRefreshButton
        compactBridgeLink={!account.primary}
      />
    </div>
  );
}

